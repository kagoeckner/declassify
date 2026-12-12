"""Pre-parser body framing and memory bounds, without databases or network."""
from __future__ import annotations

import asyncio

import httpx
import pytest
from starlette.responses import JSONResponse

from app import main
from app.request_limits import MAX_REQUEST_BODY_BYTES, RequestBodyLimitMiddleware


def exchange(chunks, headers=(), *, maximum=16, disconnect=False):
    observed = {"handler_calls": 0, "receive_calls": 0, "body": b"", "messages": []}

    async def handler(scope, receive, send):
        observed["handler_calls"] += 1
        while True:
            message = await receive()
            observed["body"] += message.get("body", b"")
            if not message.get("more_body", False):
                break
        await JSONResponse({"ok": True})(scope, receive, send)

    source = [{"type": "http.request", "body": value, "more_body": index + 1 < len(chunks)}
              for index, value in enumerate(chunks)]
    if disconnect:
        source[-1]["more_body"] = True
    source.append({"type": "http.disconnect"})

    async def receive():
        observed["receive_calls"] += 1
        return source.pop(0)

    async def send(message):
        observed["messages"].append(message)

    scope = {"type": "http", "http_version": "1.1", "method": "POST", "path": "/fixture",
             "headers": list(headers)}
    asyncio.run(RequestBodyLimitMiddleware(handler, max_body_bytes=maximum)(scope, receive, send))
    starts = [message for message in observed["messages"] if message["type"] == "http.response.start"]
    observed["status"] = starts[0]["status"] if starts else None
    return observed


@pytest.mark.parametrize("headers", [[], [(b"content-length", b"16")],
                                    [(b"Content-Length", b" 00016\t")],
                                    [(b"transfer-encoding", b"chunked")]])
def test_exact_limit_reaches_handler_with_original_body(headers):
    observed = exchange([b"first---", b"second--"], headers)
    assert observed["status"] == 200 and observed["handler_calls"] == 1
    assert observed["body"] == b"first---second--"


@pytest.mark.parametrize("length", [b"17", b"99999999999999999999999999999999999999"])
def test_announced_oversize_is_rejected_before_reading_body(length):
    observed = exchange([b"not-read"], [(b"content-length", length)])
    assert observed["status"] == 413
    assert observed["handler_calls"] == observed["receive_calls"] == 0


@pytest.mark.parametrize("headers", [[], [(b"transfer-encoding", b"chunked")],
                                    [(b"content-length", b"2")]])
def test_streamed_or_falsely_small_length_cannot_bypass_actual_limit(headers):
    observed = exchange([b"12345678", b"abcdefgh", b"!", b"not-read"], headers)
    assert observed["status"] == 413 and observed["handler_calls"] == 0
    assert observed["receive_calls"] == 3


@pytest.mark.parametrize("headers", [
    [(b"content-length", b"-1")], [(b"content-length", b"+1")],
    [(b"content-length", b"")], [(b"content-length", b"1.0")],
    [(b"content-length", b"1, 1")], [(b"content-length", b"1\n")],
    [(b"content-length", b"1"), (b"content-length", b"1")],
    [(b"content-length", b"1"), (b"transfer-encoding", b"chunked")],
])
def test_malformed_or_ambiguous_framing_never_reaches_handler(headers):
    observed = exchange([b"x"], headers)
    assert observed["status"] == 400
    assert observed["handler_calls"] == observed["receive_calls"] == 0


@pytest.mark.parametrize("length", [b"1", b"3"])
def test_length_mismatch_within_limit_is_rejected(length):
    observed = exchange([b"xx"], [(b"content-length", length)])
    assert observed["status"] == 400 and observed["handler_calls"] == 0


def test_unknown_content_type_is_left_to_application_without_body_changes():
    observed = exchange([b"opaque"], [(b"content-type", b"application/x-fixture")])
    assert observed["status"] == 200 and observed["body"] == b"opaque"


def test_disconnect_before_body_completion_has_no_application_side_effects():
    observed = exchange([b"partial"], disconnect=True)
    assert observed["handler_calls"] == 0 and observed["status"] is None


def test_non_http_scope_passes_through_without_receiving():
    called = []

    async def handler(scope, receive, send):
        called.append(scope["type"])

    async def unexpected():
        pytest.fail("Non-HTTP middleware received a request body")

    asyncio.run(RequestBodyLimitMiddleware(handler)({"type": "lifespan"}, unexpected, unexpected))
    assert called == ["lifespan"]


def test_application_rejection_keeps_security_headers_and_skips_login_work(monkeypatch):
    def unexpected(*args, **kwargs):
        pytest.fail("Oversized request reached credential/form work")

    monkeypatch.setattr(main, "_login_form", unexpected)

    async def scenario():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app),
                                     base_url="http://testserver") as client:
            response = await client.post("/login", content=b"", headers={
                "content-length": str(MAX_REQUEST_BODY_BYTES + 1),
                "content-type": "application/x-www-form-urlencoded",
            })
            assert response.status_code == 413
            assert response.headers["cache-control"] == "no-store"
            assert response.headers["x-content-type-options"] == "nosniff"
            assert response.json()["detail"] == "Request body exceeds the configured limit."

    asyncio.run(scenario())
