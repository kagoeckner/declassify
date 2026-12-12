"""HTTP workflow checks; model responses here are explicit test doubles only."""

from __future__ import annotations

import asyncio
import json
import os
import re
import subprocess
import sys
from contextlib import asynccontextmanager
from dataclasses import replace
from datetime import UTC, datetime
from types import SimpleNamespace

import httpx
import pytest

from app import db, inference, main
from app.settings import Settings


PASSWORD = "test-only-answer-password-2026"
EXCERPT = "The fictional office assigned Jordan Lee to prepare a one-page agenda."
QUESTION = "What was Jordan Lee assigned to prepare?"
ANSWER = "Jordan Lee was assigned to prepare a one-page agenda."
DOCUMENT_ID = "TEST-ANSWER-SOURCE"
CSRF_PATTERN = re.compile(r'name="csrf_token" value="([^"]+)"')


def _csrf(response):
    found = CSRF_PATTERN.search(response.text)
    assert found, "Expected a CSRF-protected form"
    return found.group(1)


@pytest.fixture
def answer_workspace(tmp_path, monkeypatch):
    configured = Settings(
        environment="cloud",
        demo_mode=False,
        secure_cookies=False,
        database_path=tmp_path / "answers.db",
        vllm_base_url="http://127.0.0.1:8001/v1",
        vllm_api_key="test-only-inference-key",
    )
    monkeypatch.setattr(db, "settings", configured)
    monkeypatch.setattr(main, "settings", configured)
    db.init_database()
    admin = db.create_admin("owner-admin", PASSWORD)
    first = db.create_regular_user(admin["id"], "first-user", PASSWORD)
    second = db.create_regular_user(admin["id"], "second-user", PASSWORD)
    db.insert_document({
        "id": DOCUMENT_ID,
        "title": "Synthetic meeting assignment",
        "body": EXCERPT + " This record is synthetic training data only.",
        "document_date": f"{datetime.now(UTC).year - 25}-01-01",
        "source_type": "synthetic",
        "synthetic": True,
    })
    token, _ = db.create_session(first["id"])
    db.claim_document(DOCUMENT_ID, first["id"], token)
    db.delete_session(token)
    return SimpleNamespace(config=configured, admin=admin, first=first, second=second)


def _generated(output=ANSWER, *, excerpt=EXCERPT, question=QUESTION):
    return SimpleNamespace(
        prompt=db.canonical_json(inference.validate_model_input(excerpt, question)),
        model="Qwen/Qwen2.5-0.5B-Instruct",
        model_revision="7ae557604adf67be50417f59c2c2f167def9a775",
        output=output,
        generation_settings={"temperature": 0, "max_tokens": 64, "test_double": True},
        elapsed_seconds=0.01,
        request_id="test-request-only",
    )


@asynccontextmanager
async def _client():
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=main.app),
        base_url="http://testserver",
        follow_redirects=False,
    ) as client:
        yield client


async def _login(client, username="first-user"):
    page = await client.get("/login")
    response = await client.post("/login", data={
        "username": username, "password": PASSWORD, "csrf_token": _csrf(page),
    })
    assert response.status_code == 303


async def _ask(client):
    page = await client.get(f"/documents/{DOCUMENT_ID}/ask")
    assert page.status_code == 200
    return await client.post(f"/documents/{DOCUMENT_ID}/ask", data={
        "excerpt": EXCERPT, "question": QUESTION, "csrf_token": _csrf(page),
    })


def test_generate_review_save_logout_and_owned_retrieval(answer_workspace, monkeypatch):
    calls = []

    def test_model(excerpt, question, *, config):
        calls.append((excerpt, question))
        assert config.vllm_base_url == answer_workspace.config.vllm_base_url
        assert config.vllm_model == answer_workspace.config.vllm_model
        with db.connection() as conn:
            pending = conn.execute("SELECT * FROM generation_attempts").fetchall()
        assert len(pending) == 1
        assert pending[0]["status"] == "pending"
        assert pending[0]["answer_id"] is None
        assert pending[0]["prompt"] == db.canonical_json(inference.validate_model_input(excerpt, question))
        return _generated(excerpt=excerpt, question=question)

    monkeypatch.setattr(inference, "generate_answer", test_model)

    async def scenario():
        async with _client() as owner, _client() as other:
            await _login(owner)
            generated = await _ask(owner)
            assert generated.status_code == 303
            answer_url = generated.headers["location"]
            assert answer_url.startswith("/answers/")
            answer_id = int(answer_url.rsplit("/", 1)[1])
            attempts = db.list_generation_attempts(owner.cookies.get("aegis_session"))
            assert len(attempts) == 1
            assert attempts[0]["status"] == "completed"
            assert attempts[0]["answer_id"] == answer_id
            assert attempts[0]["finished_at"]
            assert attempts[0]["error_code"] is None
            assert attempts[0]["excerpt"] == EXCERPT and attempts[0]["question"] == QUESTION
            assert attempts[0]["model_revision"] == answer_workspace.config.vllm_model_revision
            assert json.loads(attempts[0]["prompt"]) == inference.validate_model_input(EXCERPT, QUESTION)
            assert "request_session_digest" not in attempts[0]
            preview = await owner.get(answer_url)
            assert preview.status_code == 200
            assert ANSWER in preview.text and QUESTION in preview.text
            assert QUESTION in (await owner.get("/answers")).text
            assert db.list_saved_answers(owner.cookies.get("aegis_session")) == []
            assert len(db.list_draft_answers(owner.cookies.get("aegis_session"))) == 1

            saved = await owner.post(answer_url + "/save", data={
                "csrf_token": _csrf(preview), "output": "FORGED CLIENT OUTPUT",
            })
            assert saved.status_code == 303
            stored = db.get_owned_answer(owner.cookies.get("aegis_session"), answer_id)
            assert stored["output"] == ANSWER and stored["saved_at"]
            assert stored["model_revision"] == answer_workspace.config.vllm_model_revision
            assert QUESTION in (await owner.get("/answers")).text

            await _login(other, "second-user")
            assert db.list_generation_attempts(other.cookies.get("aegis_session")) == []
            assert (await other.get(answer_url)).status_code == 404
            other_page = await other.get("/")
            denied = await other.post(answer_url + "/save", data={"csrf_token": _csrf(other_page)})
            assert denied.status_code == 404
            assert QUESTION not in (await other.get("/answers")).text

            logged_out = await owner.post("/logout", data={"csrf_token": _csrf(preview)})
            assert logged_out.status_code == 303
            assert (await owner.get(answer_url)).status_code == 303
            assert (await owner.post(f"/documents/{DOCUMENT_ID}/ask", data={
                "excerpt": EXCERPT, "question": QUESTION, "csrf_token": _csrf(preview),
            })).status_code == 303
            await _login(owner)
            assert ANSWER in (await owner.get(answer_url)).text

            # A cold Python process reopens the same database and enforces the same
            # authenticated owner lookup; no app instance state supplies this answer.
            process_env = dict(os.environ)
            process_env.update({
                "AEGIS_ENV": "cloud", "AEGIS_DEMO_MODE": "false",
                "AEGIS_DATABASE_PATH": str(answer_workspace.config.database_path),
                "ANSWER_TEST_SESSION": owner.cookies.get("aegis_session"),
                "ANSWER_TEST_ID": str(answer_id),
            })
            checked = subprocess.run([
                sys.executable, "-c",
                "import os; from app import db; db.init_database(); "
                "a=db.get_owned_answer(os.environ['ANSWER_TEST_SESSION'],int(os.environ['ANSWER_TEST_ID'])); "
                "assert a and a['saved_at']; print(a['output'])",
            ], env=process_env, capture_output=True, text=True, timeout=15, check=True)
            assert checked.stdout.strip() == ANSWER
            assert db.verify_audit_chain()["valid"]

    asyncio.run(scenario())
    assert calls == [(EXCERPT, QUESTION)]


@pytest.mark.parametrize("revocation", ["logout", "delete"])
def test_revocation_during_generation_never_returns_or_stores_output(answer_workspace, monkeypatch, revocation):
    async def scenario():
        async with _client() as owner:
            await _login(owner)
            token = owner.cookies.get("aegis_session")

            def model_revokes_session(excerpt, question, *, config):
                if revocation == "logout":
                    db.delete_session(token)
                else:
                    db.deactivate_regular_user(answer_workspace.admin["id"], answer_workspace.first["id"])
                return _generated("MUST NOT BE RETURNED OR STORED")

            monkeypatch.setattr(inference, "generate_answer", model_revokes_session)
            response = await _ask(owner)
            assert response.status_code == 303
            assert response.headers["location"] == "/login"
            assert "MUST NOT BE RETURNED" not in response.text
            with db.connection() as conn:
                assert conn.execute("SELECT COUNT(*) FROM generated_answers").fetchone()[0] == 0
                attempt = dict(conn.execute("SELECT * FROM generation_attempts").fetchone())
            assert attempt["status"] == "cancelled"
            assert attempt["answer_id"] is None and attempt["error_code"] is None
            assert "MUST NOT BE RETURNED OR STORED" not in json.dumps(attempt)
            with pytest.raises(PermissionError):
                db.list_generation_attempts(token)

    asyncio.run(scenario())


def test_question_validation_authentication_and_csrf_precede_inference(answer_workspace, monkeypatch):
    def unexpected_model(*args, **kwargs):
        pytest.fail("Invalid or unauthorized input reached inference")

    monkeypatch.setattr(inference, "generate_answer", unexpected_model)

    async def scenario():
        async with _client() as owner:
            assert (await owner.post(f"/documents/{DOCUMENT_ID}/ask")).status_code == 303
            await _login(owner)
            page = await owner.get(f"/documents/{DOCUMENT_ID}/ask")
            denied = await owner.post(f"/documents/{DOCUMENT_ID}/ask", data={
                "excerpt": EXCERPT, "question": QUESTION, "csrf_token": "bad",
            })
            assert denied.status_code == 403
            for excerpt, question in [("Not in the source", QUESTION), (EXCERPT, ""), ("x" * 1201, QUESTION), (EXCERPT, "x" * 201)]:
                invalid = await owner.post(f"/documents/{DOCUMENT_ID}/ask", data={
                    "excerpt": excerpt, "question": question, "csrf_token": _csrf(page),
                })
                assert invalid.status_code in {400, 422}
            assert (await owner.get("/documents/missing/ask")).status_code == 404
            assert db.list_generation_attempts(owner.cookies.get("aegis_session")) == []

    asyncio.run(scenario())


def test_administrator_cannot_open_or_generate_legacy_questions_but_keeps_owned_history(answer_workspace, monkeypatch):
    def unexpected_model(*args, **kwargs):
        pytest.fail("Administrator access reached inference")
    monkeypatch.setattr(inference, "generate_answer", unexpected_model)
    monkeypatch.setattr(inference, "generate_guidance_answer", unexpected_model)

    async def scenario():
        async with _client() as admin:
            await _login(admin, "owner-admin")
            token = admin.cookies.get("aegis_session")
            generated = _generated()
            earlier = db.record_generated_answer(token, document_id=DOCUMENT_ID, excerpt=EXCERPT,
                question=QUESTION, prompt=generated.prompt, model=generated.model,
                model_revision=generated.model_revision, output=ANSWER,
                generation_settings={"test_double":True,"mode":"factual"},
                elapsed_seconds=generated.elapsed_seconds, request_id="earlier-admin-answer-fixture")
            page = await admin.get(f"/answers/{earlier['id']}")
            assert page.status_code == 200 and ANSWER in page.text
            assert "Ask another question" not in page.text and "Revise this question" not in page.text
            before = db.list_generation_attempts(token)
            for document_id in (DOCUMENT_ID, "missing"):
                assert (await admin.get(f"/documents/{document_id}/ask")).status_code == 403
                for mode in ("factual", "guidance"):
                    denied = await admin.post(f"/documents/{document_id}/ask", data={
                        "csrf_token":_csrf(page),"excerpt":EXCERPT,"question":QUESTION,"mode":mode})
                    assert denied.status_code == 403 and ANSWER not in denied.text
            assert db.list_generation_attempts(token) == before
            assert db.get_owned_answer(token, earlier["id"])["output"] == ANSWER
            assert db.verify_audit_chain()["valid"]
    asyncio.run(scenario())


def test_output_is_escaped_and_save_requires_csrf(answer_workspace, monkeypatch):
    monkeypatch.setattr(inference, "generate_answer", lambda *args, **kwargs: _generated("<script>alert('model')</script>"))

    async def scenario():
        async with _client() as owner:
            await _login(owner)
            generated = await _ask(owner)
            preview = await owner.get(generated.headers["location"])
            assert "&lt;script&gt;" in preview.text
            assert "<script>alert('model')</script>" not in preview.text
            assert (await owner.post(generated.headers["location"] + "/save", data={"csrf_token": "bad"})).status_code == 403
            assert QUESTION in (await owner.get("/answers")).text
            assert db.list_saved_answers(owner.cookies.get("aegis_session")) == []

    asyncio.run(scenario())


@pytest.mark.parametrize("exception_name,status,error_code", [
    ("InferenceUnavailable", 503, "unavailable"),
    ("InferenceBusy", 429, "busy"),
    ("InferenceTimeout", 504, "timeout"),
    ("InferenceError", 502, "invalid_response"),
])
def test_model_failures_are_honest_and_do_not_create_answers(answer_workspace, monkeypatch, exception_name, status, error_code):
    def failing_model(*args, **kwargs):
        raise getattr(inference, exception_name)("Private upstream diagnostic " + answer_workspace.config.vllm_api_key)

    monkeypatch.setattr(inference, "generate_answer", failing_model)

    async def scenario():
        async with _client() as owner:
            await _login(owner)
            response = await _ask(owner)
            assert response.status_code == status
            assert ANSWER not in response.text
            assert "Private upstream diagnostic" not in response.text
            assert answer_workspace.config.vllm_api_key not in response.text
            with db.connection() as conn:
                assert conn.execute("SELECT COUNT(*) FROM generated_answers").fetchone()[0] == 0
            attempts = db.list_generation_attempts(owner.cookies.get("aegis_session"))
            assert len(attempts) == 1
            assert attempts[0]["status"] == "failed"
            assert attempts[0]["error_code"] == error_code
            assert attempts[0]["answer_id"] is None
            assert attempts[0]["finished_at"]
            assert attempts[0]["prompt"] == db.canonical_json(inference.validate_model_input(EXCERPT, QUESTION))
            assert "Private upstream diagnostic" not in json.dumps(attempts)
            assert answer_workspace.config.vllm_api_key not in json.dumps(attempts)

    asyncio.run(scenario())


def test_multiline_browser_excerpt_is_stored_as_exact_source(answer_workspace, monkeypatch):
    source_excerpt = "The fictional office met on Monday.\nJordan Lee prepared an agenda."
    with db.connection() as conn:
        conn.execute("UPDATE documents SET body = ? WHERE id = ?", (source_excerpt, DOCUMENT_ID))
    received = []

    def test_model(excerpt, question, *, config):
        received.append(excerpt)
        return _generated(excerpt=excerpt, question=question)

    monkeypatch.setattr(inference, "generate_answer", test_model)

    async def scenario():
        async with _client() as owner:
            await _login(owner)
            page = await owner.get(f"/documents/{DOCUMENT_ID}/ask")
            generated = await owner.post(f"/documents/{DOCUMENT_ID}/ask", data={
                "excerpt": source_excerpt.replace("\n", "\r\n"),
                "question": QUESTION, "csrf_token": _csrf(page),
            })
            assert generated.status_code == 303
            answer_id = int(generated.headers["location"].rsplit("/", 1)[1])
            stored = db.get_owned_answer(owner.cookies.get("aegis_session"), answer_id)
            assert stored["excerpt"] == source_excerpt

    asyncio.run(scenario())
    assert received == [source_excerpt]


def test_invalid_upstream_result_is_safe_and_not_stored(answer_workspace, monkeypatch):
    monkeypatch.setattr(inference, "generate_answer", lambda *args, **kwargs: _generated("bad\x00output"))

    async def scenario():
        async with _client() as owner:
            await _login(owner)
            response = await _ask(owner)
            assert response.status_code == 502
            assert "bad\x00output" not in response.text
            with db.connection() as conn:
                assert conn.execute("SELECT COUNT(*) FROM generated_answers").fetchone()[0] == 0
            attempts = db.list_generation_attempts(owner.cookies.get("aegis_session"))
            assert attempts[0]["status"] == "failed"
            assert attempts[0]["error_code"] == "invalid_response"
            assert attempts[0]["answer_id"] is None

    asyncio.run(scenario())


def test_deleted_owner_loses_saved_result_and_fresh_login(answer_workspace, monkeypatch):
    monkeypatch.setattr(inference, "generate_answer", lambda *args, **kwargs: _generated())

    async def scenario():
        async with _client() as owner, _client() as admin:
            await _login(owner)
            generated = await _ask(owner)
            answer_url = generated.headers["location"]
            preview = await owner.get(answer_url)
            assert (await owner.post(answer_url + "/save", data={"csrf_token": _csrf(preview)})).status_code == 303
            await _login(admin, "owner-admin")
            accounts = await admin.get("/admin/users")
            deleted = await admin.post(f"/admin/users/{answer_workspace.first['id']}/delete", data={"csrf_token": _csrf(accounts)})
            assert deleted.status_code == 303
            for path in (answer_url, "/answers"):
                response = await owner.get(path)
                assert response.status_code == 303
                assert response.headers["location"] == "/login"
                assert ANSWER not in response.text
            login_page = await owner.get("/login")
            login = await owner.post("/login", data={
                "username": "first-user", "password": PASSWORD, "csrf_token": _csrf(login_page),
            })
            assert login.status_code == 401
            with db.connection() as conn:
                assert conn.execute("SELECT COUNT(*) FROM generated_answers WHERE saved_at IS NOT NULL").fetchone()[0] == 1

    asyncio.run(scenario())


def test_revoked_session_is_not_shown_model_failure_page(answer_workspace, monkeypatch):
    async def scenario():
        async with _client() as owner:
            await _login(owner)
            token = owner.cookies.get("aegis_session")

            def revoked_failure(*args, **kwargs):
                db.delete_session(token)
                raise inference.InferenceTimeout("Private diagnostic text must not leak")

            monkeypatch.setattr(inference, "generate_answer", revoked_failure)
            response = await _ask(owner)
            assert response.status_code == 303
            assert response.headers["location"] == "/login"
            assert "Private diagnostic" not in response.text
            with db.connection() as conn:
                attempt = dict(conn.execute("SELECT * FROM generation_attempts").fetchone())
            assert attempt["status"] == "cancelled"
            assert attempt["answer_id"] is None and attempt["error_code"] is None
            assert "Private diagnostic" not in json.dumps(attempt)

    asyncio.run(scenario())


def test_context_limit_validation_creates_no_generation_attempt(answer_workspace, monkeypatch):
    excerpt = "x" * 900
    with db.connection() as conn:
        conn.execute("UPDATE documents SET body = ? WHERE id = ?", (excerpt, DOCUMENT_ID))

    def unexpected_model(*args, **kwargs):
        pytest.fail("An over-budget prompt reached inference")

    monkeypatch.setattr(inference, "generate_answer", unexpected_model)

    async def scenario():
        async with _client() as owner:
            await _login(owner)
            page = await owner.get(f"/documents/{DOCUMENT_ID}/ask")
            response = await owner.post(f"/documents/{DOCUMENT_ID}/ask", data={
                "excerpt": excerpt, "question": QUESTION, "csrf_token": _csrf(page),
            })
            assert response.status_code == 400
            assert db.list_generation_attempts(owner.cookies.get("aegis_session")) == []

    asyncio.run(scenario())


def test_unconfigured_service_failure_is_journaled_without_network(answer_workspace, monkeypatch):
    configured = replace(answer_workspace.config, vllm_api_key="")
    monkeypatch.setattr(main, "settings", configured)

    def unexpected_session():
        pytest.fail("An unconfigured service must not make a network request")

    monkeypatch.setattr(inference.requests, "Session", unexpected_session)

    async def scenario():
        async with _client() as owner:
            await _login(owner)
            response = await _ask(owner)
            assert response.status_code == 503
            attempts = db.list_generation_attempts(owner.cookies.get("aegis_session"))
            assert len(attempts) == 1
            assert attempts[0]["status"] == "failed" and attempts[0]["error_code"] == "unavailable"
            assert attempts[0]["answer_id"] is None

    asyncio.run(scenario())


@pytest.mark.parametrize("field,value", [
    ("vllm_model", ""), ("vllm_model_revision", ""),
    ("vllm_model", "x" * 257), ("vllm_model_revision", "x" * 257),
    ("vllm_model", "invalid\x00model"), ("vllm_model_revision", "invalid\x00revision"),
])
def test_invalid_model_configuration_is_journaled_as_unavailable(answer_workspace, monkeypatch, field, value):
    configured = replace(answer_workspace.config, **{field: value})
    monkeypatch.setattr(main, "settings", configured)

    def unexpected_session():
        pytest.fail("Invalid operator model settings must not make a network request")

    monkeypatch.setattr(inference.requests, "Session", unexpected_session)

    async def scenario():
        async with _client() as owner:
            await _login(owner)
            response = await _ask(owner)
            assert response.status_code == 503
            attempts = db.list_generation_attempts(owner.cookies.get("aegis_session"))
            assert len(attempts) == 1
            assert attempts[0]["status"] == "failed" and attempts[0]["error_code"] == "unavailable"
            metadata_field = "model" if field == "vllm_model" else "model_revision"
            assert attempts[0][metadata_field] == "[invalid configuration]"
            assert attempts[0]["answer_id"] is None

    asyncio.run(scenario())
