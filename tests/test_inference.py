"""Private inference protocol and failure tests; no model/network calls."""

from __future__ import annotations

import copy
import json
import threading
import unicodedata
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

import pytest
import requests

from app import inference


MODEL = "Qwen/Qwen2.5-0.5B-Instruct"
REVISION = "7ae557604adf67be50417f59c2c2f167def9a775"
API_KEY = "test-only-private-key-never-for-a-live-service"
EXCERPT = "The fictional office assigned Jordan Lee to prepare a one-page agenda."
QUESTION = "What was Jordan Lee assigned to prepare?"
OUTPUT = "Jordan Lee was assigned to prepare a one-page agenda."


def _result():
    return {
        "model": MODEL,
        "choices": [{
            "index": 0,
            "message": {"role": "assistant", "content": OUTPUT},
            "finish_reason": "stop",
        }],
    }


class FakeResponse:
    def __init__(self, result=None, *, body=None, status=200, headers=None):
        self.status_code = status
        self.headers = {"Content-Type": "application/json; charset=utf-8"} if headers is None else headers
        self.body = json.dumps(_result() if result is None else result).encode() if body is None else body
        self.closed = False
        self.iterated = False

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.closed = True

    def iter_content(self, chunk_size):
        self.iterated = True
        for offset in range(0, len(self.body), chunk_size):
            yield self.body[offset:offset + chunk_size]


@pytest.fixture
def config():
    return SimpleNamespace(
        vllm_base_url="http://vllm:8000/v1",
        vllm_api_key=API_KEY,
        vllm_model=MODEL,
        vllm_model_revision=REVISION,
        vllm_timeout_seconds=120,
    )


@pytest.fixture
def transport(monkeypatch):
    state = SimpleNamespace(response=FakeResponse(), error=None, calls=[], sessions=[], post_hook=None)

    class FakeSession:
        def __init__(self):
            self.trust_env = True
            self.closed = False
            state.sessions.append(self)

        def __enter__(self):
            return self

        def __exit__(self, *_):
            self.closed = True

        def post(self, endpoint, **kwargs):
            state.calls.append((endpoint, kwargs))
            if state.post_hook:
                state.post_hook()
            if state.error:
                raise state.error
            return state.response

    monkeypatch.setattr(inference.requests, "Session", FakeSession)
    return state


def test_request_uses_private_fixed_endpoint_and_bounded_protocol(config, transport):
    answer = inference.generate_answer(EXCERPT, QUESTION, config=config)
    assert answer.output == OUTPUT
    assert answer.model == MODEL
    assert answer.model_revision == REVISION
    assert answer.elapsed_seconds >= 0
    assert len(answer.request_id) == 32
    endpoint, request = transport.calls[0]
    assert endpoint == "http://vllm:8000/v1/chat/completions"
    assert request["headers"]["Authorization"] == f"Bearer {API_KEY}"
    assert request["headers"]["X-Request-ID"] == answer.request_id
    assert request["timeout"] == (5.0, 120.0)
    assert request["allow_redirects"] is False
    assert request["stream"] is True  # HTTP response-size enforcement, not streamed model tokens.
    assert request["json"] == {
        "model": MODEL,
        "messages": inference.validate_model_input(EXCERPT, QUESTION),
        "temperature": 0.0,
        "max_tokens": 64,
        "stream": False,
    }
    assert json.loads(answer.prompt) == request["json"]["messages"]
    assert EXCERPT in answer.prompt
    assert QUESTION in answer.prompt
    assert API_KEY not in repr(answer)
    assert answer.generation_settings["prompt_byte_limit"] == 860
    assert answer.generation_settings["context_length"] == 1024
    assert answer.generation_settings["chat_template_reserve_tokens"] == 100
    assert answer.generation_settings["prompt_utf8_bytes"] <= 860
    assert all(session.trust_env is False and session.closed for session in transport.sessions)
    assert transport.response.closed


@pytest.mark.parametrize("endpoint", [
    "http://127.0.0.1:8000", "https://localhost:8443/", "http://model:8000/v1/",
    "http://172.18.0.2:8000", "http://10.0.0.2:8000/v1", "http://192.168.1.2:8000",
    "http://[::1]:8000", "http://[fd00::1]:8000", "http://[::ffff:127.0.0.1]:8000",
])
def test_configured_private_endpoints_are_accepted_without_network(endpoint, config, transport):
    config.vllm_base_url = endpoint
    assert inference.is_configured(config)
    assert transport.calls == []


@pytest.mark.parametrize("field,value", [
    ("vllm_base_url", ""),
    ("vllm_base_url", "http://8.8.8.8:8000"),
    ("vllm_base_url", "http://public.example:8000"),
    ("vllm_base_url", "http://169.254.169.254/latest"),
    ("vllm_base_url", "http://169.254.169.254:8000"),
    ("vllm_base_url", "http://0.0.0.0:8000"),
    ("vllm_base_url", "http://224.0.0.1:8000"),
    ("vllm_base_url", "http://[::ffff:8.8.8.8]:8000"),
    ("vllm_base_url", "file:///tmp/model"),
    ("vllm_base_url", "http://user:secret@vllm:8000"),
    ("vllm_base_url", "http://vllm:8000/v1?key=secret"),
    ("vllm_base_url", "http://vllm:8000/#secret"),
    ("vllm_base_url", "http://vllm:8000/another/path"),
    ("vllm_base_url", "http://vllm:0"),
    ("vllm_base_url", "http://vllm:70000"),
    ("vllm_base_url", "http://vllm:broken"),
    ("vllm_base_url", "http://vllm:8000\n"),
    ("vllm_api_key", ""),
    ("vllm_api_key", "key\r\nInjected: secret"),
    ("vllm_model", ""),
    ("vllm_model", "another-model"),
    ("vllm_model_revision", "main"),
    ("vllm_timeout_seconds", 0),
    ("vllm_timeout_seconds", 121),
    ("vllm_timeout_seconds", float("nan")),
    ("vllm_timeout_seconds", True),
])
def test_bad_configuration_is_unavailable_and_never_calls_service(field, value, config, transport):
    setattr(config, field, value)
    assert not inference.is_configured(config)
    with pytest.raises(inference.InferenceUnavailable) as error:
        inference.generate_answer(EXCERPT, QUESTION, config=config)
    assert error.value.status_code == 503
    assert "secret" not in str(error.value)
    assert API_KEY not in str(error.value)
    assert transport.calls == []


@pytest.mark.parametrize("excerpt,question,error_type", [
    ("", QUESTION, inference.InvalidModelInput),
    (EXCERPT, " \n", inference.InvalidModelInput),
    (None, QUESTION, inference.InvalidModelInput),
    ("a" * 1201, QUESTION, inference.InputTooLong),
    (EXCERPT, "q" * 201, inference.InputTooLong),
    ("é" * 350, QUESTION, inference.InputTooLong),
    ("a" * 900, QUESTION, inference.InputTooLong),
    ("\ud800", QUESTION, inference.InvalidModelInput),
    ("record\x00text", QUESTION, inference.InvalidModelInput),
])
def test_invalid_and_overlong_inputs_fail_before_service_call(excerpt, question, error_type, config, transport):
    with pytest.raises(error_type) as error:
        inference.generate_answer(excerpt, question, config=config)
    assert error.value.status_code == 400
    assert transport.calls == []


def test_shared_byte_budget_accepts_exact_boundary_then_rejects_one_more_byte():
    messages = inference.validate_model_input("x", "q")
    overhead = sum(len(message["content"].encode()) for message in messages) - 2
    excerpt = "x" * (inference.MAX_PROMPT_BYTES - overhead - 1)
    assert inference.validate_model_input(excerpt, "q")
    with pytest.raises(inference.InputTooLong, match="Shorten"):
        inference.validate_model_input(excerpt + "x", "q")


@pytest.mark.parametrize("cluster", ["\u0344", "e\u0301"])
def test_byte_budget_uses_larger_raw_or_nfc_size_and_preserves_prompt(cluster, config, transport):
    # U+0344 expands from two UTF-8 bytes to four under NFC; e + U+0301
    # contracts from three bytes to two. Both need the larger size for a bound.
    baseline = inference.validate_model_input("x", "q")
    overhead = sum(len(message["content"].encode("utf-8")) for message in baseline) - 2
    available = inference.MAX_PROMPT_BYTES - overhead - 1
    cluster_size = max(len(cluster.encode("utf-8")), len(unicodedata.normalize("NFC", cluster).encode("utf-8")))
    count, remainder = divmod(available, cluster_size)
    excerpt = cluster * count + "x" * remainder
    messages = inference.validate_model_input(excerpt, "q")
    raw_bytes = sum(len(message["content"].encode("utf-8")) for message in messages)
    budget_bytes = sum(max(
        len(message["content"].encode("utf-8")),
        len(unicodedata.normalize("NFC", message["content"]).encode("utf-8")),
    ) for message in messages)
    assert budget_bytes == inference.MAX_PROMPT_BYTES
    answer = inference.generate_answer(excerpt, "q", config=config)
    assert json.loads(answer.prompt) == messages
    assert excerpt in json.loads(answer.prompt)[1]["content"]
    assert answer.generation_settings["prompt_utf8_bytes"] == raw_bytes
    assert answer.generation_settings["prompt_budget_bytes"] == budget_bytes
    if cluster == "\u0344":
        assert raw_bytes < budget_bytes
    with pytest.raises(inference.InputTooLong, match="Shorten"):
        inference.generate_answer(excerpt + "x", "q", config=config)
    assert len(transport.calls) == 1


@pytest.mark.parametrize("upstream,status_code", [
    (requests.Timeout("secret response with " + API_KEY), 504),
    (requests.ConnectionError("private endpoint and " + API_KEY), 503),
])
def test_transport_failures_are_safe_and_release_gate(upstream, status_code, config, transport):
    transport.error = upstream
    with pytest.raises(inference.InferenceError) as error:
        inference.generate_answer(EXCERPT, QUESTION, config=config)
    assert error.value.status_code == status_code
    assert API_KEY not in str(error.value)
    assert EXCERPT not in str(error.value)
    assert error.value.__suppress_context__
    assert transport.sessions[-1].closed
    transport.error = None
    assert inference.generate_answer(EXCERPT, QUESTION, config=config).output == OUTPUT


def test_busy_is_nonblocking_while_another_request_is_in_flight(config, transport):
    entered = threading.Event()
    release = threading.Event()

    def wait_for_release():
        entered.set()
        assert release.wait(timeout=5), "Test did not release its simulated model request"

    transport.post_hook = wait_for_release
    with ThreadPoolExecutor(max_workers=1) as executor:
        pending = executor.submit(inference.generate_answer, EXCERPT, QUESTION, config=config)
        assert entered.wait(timeout=5)
        try:
            with pytest.raises(inference.InferenceBusy) as error:
                inference.generate_answer(EXCERPT, QUESTION, config=config)
            assert error.value.status_code == 429
            assert len(transport.calls) == 1
        finally:
            release.set()
        assert pending.result(timeout=5).output == OUTPUT
    transport.post_hook = None
    assert inference.generate_answer(EXCERPT, QUESTION, config=config).output == OUTPUT


@pytest.mark.parametrize("status", [302, 400, 401, 429, 500, 503])
def test_unsuccessful_upstream_response_does_not_echo_its_body(status, config, transport):
    transport.response = FakeResponse(status=status, body=("secret upstream body " + API_KEY).encode())
    with pytest.raises(inference.InferenceError) as error:
        inference.generate_answer(EXCERPT, QUESTION, config=config)
    assert error.value.status_code == 502
    assert API_KEY not in str(error.value)
    assert not transport.response.iterated
    assert transport.response.closed


def _bad_answers():
    original = _result()
    yield []
    yield {"model": MODEL, "choices": []}
    yield {"model": "unexpected-model", "choices": original["choices"]}
    yield {"model": MODEL, "choices": original["choices"] * 2}
    yield {"model": MODEL, "choices": ["not-an-object"]}
    for finish in ("length", "tool_calls", None):
        result = copy.deepcopy(original)
        result["choices"][0]["finish_reason"] = finish
        yield result
    for content in ("", " \n", None, [], "x" * 6001, "invalid\x00text", "\ud800"):
        result = copy.deepcopy(original)
        result["choices"][0]["message"]["content"] = content
        yield result
    result = copy.deepcopy(original)
    result["choices"][0]["message"]["tool_calls"] = [{"name": "not-supported"}]
    yield result


@pytest.mark.parametrize("result", list(_bad_answers()))
def test_malformed_empty_truncated_or_tool_answers_are_rejected(result, config, transport):
    transport.response = FakeResponse(result)
    with pytest.raises(inference.InferenceError):
        inference.generate_answer(EXCERPT, QUESTION, config=config)
    assert transport.response.closed


@pytest.mark.parametrize("body,headers", [
    (b"not json", {"Content-Type": "application/json"}),
    (b"\xff", {"Content-Type": "application/json"}),
    (b"{}", {"Content-Type": "text/html"}),
    (b"{}", {"Content-Type": "application/json; charset=latin-1"}),
    (b"{}", {}),
    (b"x" * (inference.MAX_RESPONSE_BYTES + 1), {"Content-Type": "application/json"}),
    (b"{}", {"Content-Type": "application/json", "Content-Length": str(inference.MAX_RESPONSE_BYTES + 1)}),
    (b"{}", {"Content-Type": "application/json", "Content-Length": "invalid"}),
])
def test_response_format_and_size_are_bounded(body, headers, config, transport):
    transport.response = FakeResponse(body=body, headers=headers)
    with pytest.raises(inference.InferenceError):
        inference.generate_answer(EXCERPT, QUESTION, config=config)
    assert transport.response.closed


def test_late_response_is_rejected_and_gate_recovers(config, transport, monkeypatch):
    clock = [0.0]
    monkeypatch.setattr(inference.time, "perf_counter", lambda: clock[0])
    transport.post_hook = lambda: clock.__setitem__(0, 121.0)
    with pytest.raises(inference.InferenceTimeout):
        inference.generate_answer(EXCERPT, QUESTION, config=config)
    assert transport.response.closed
    transport.post_hook = None
    assert inference.generate_answer(EXCERPT, QUESTION, config=config).output == OUTPUT


def test_deadline_also_rejects_slow_response_body(config, transport, monkeypatch):
    clock = [0.0]
    monkeypatch.setattr(inference.time, "perf_counter", lambda: clock[0])

    class SlowBody(FakeResponse):
        def iter_content(self, chunk_size):
            clock[0] = 121.0
            yield self.body

    transport.response = SlowBody()
    with pytest.raises(inference.InferenceTimeout):
        inference.generate_answer(EXCERPT, QUESTION, config=config)
    assert transport.response.closed
    transport.response = FakeResponse()
    assert inference.generate_answer(EXCERPT, QUESTION, config=config).output == OUTPUT


def test_body_read_timeout_closes_response_and_releases_gate(config, transport):
    class FailingBody(FakeResponse):
        def iter_content(self, chunk_size):
            raise requests.Timeout("private diagnostics " + API_KEY)
            yield b""  # Keep this a generator like requests.iter_content.

    transport.response = FailingBody()
    with pytest.raises(inference.InferenceTimeout) as error:
        inference.generate_answer(EXCERPT, QUESTION, config=config)
    assert API_KEY not in str(error.value)
    assert transport.response.closed
    transport.response = FakeResponse()
    assert inference.generate_answer(EXCERPT, QUESTION, config=config).output == OUTPUT


@pytest.fixture
def guidance_passage():
    return {
        "id": "test-draft", "source_id": "SYNTHETIC-TEST-GUIDE", "kind": "synthetic_aid",
        "text": "Any memo marked DRAFT needs reviewer sign-off.", "title": "Synthetic test guide",
        "section": "Draft check", "page": None, "version_label": "Test fixture v1",
        "source_sha256": "a" * 64, "local_verified": True,
    }


def _guidance_model_result(**changes):
    content = {
        "status": "supported", "explanation": "The DRAFT marking suggests reviewer sign-off.",
        "record_quote": "marked DRAFT", "guidance_quote": "needs reviewer sign-off",
        **changes,
    }
    result = _result()
    result["choices"][0]["message"]["content"] = json.dumps(content)
    return result


def test_guidance_request_preserves_sources_and_validates_exact_quotes(config, transport, guidance_passage):
    excerpt = "The memo is marked DRAFT."
    question = "Which check may apply?"
    transport.response = FakeResponse(_guidance_model_result())
    answer = inference.generate_guidance_answer(excerpt, question, guidance_passage, config=config)
    assert answer.output == "The DRAFT marking suggests reviewer sign-off."
    assert answer.generation_settings["mode"] == "guidance"
    assert answer.generation_settings["guidance"] == guidance_passage
    assert answer.generation_settings["support"]["record_quote"] in excerpt
    assert answer.generation_settings["support"]["guidance_quote"] in guidance_passage["text"]
    assert answer.generation_settings["support"]["quotes_validated"] is True
    assert answer.generation_settings["human_review_required"] is True
    assert answer.generation_settings["prompt_byte_limit"] == 796
    assert answer.generation_settings["prompt_budget_bytes"] <= 796
    assert answer.generation_settings["max_tokens"] == 128
    endpoint, request = transport.calls[0]
    assert endpoint == "http://vllm:8000/v1/chat/completions"
    assert request["json"]["max_tokens"] == 128
    assert request["json"]["messages"] == inference.validate_guidance_input(excerpt, question, guidance_passage)
    assert json.loads(answer.prompt) == request["json"]["messages"]
    assert API_KEY not in repr(answer)


def test_guidance_insufficient_evidence_has_no_claimed_quotes(config, transport, guidance_passage):
    transport.response = FakeResponse(_guidance_model_result(
        status="insufficient_evidence", explanation="Cannot determine from these sources.",
        record_quote="", guidance_quote="",
    ))
    answer = inference.generate_guidance_answer("The memo marking is missing.", "Does this rule apply?", guidance_passage, config=config)
    assert answer.generation_settings["support"]["status"] == "insufficient_evidence"
    assert answer.generation_settings["support"]["quotes_validated"] is False


@pytest.mark.parametrize("changes", [
    {"record_quote": "invented record quote"}, {"guidance_quote": "invented guidance quote"},
    {"record_quote": ""}, {"guidance_quote": " "}, {"status": "approve_release"}, {"status": []},
    {"status": "insufficient_evidence"}, {"explanation": ""}, {"explanation": None},
    {"explanation": "x" * 1201}, {"explanation": "invalid\x00text"}, {"explanation": "\ud800"},
])
def test_guidance_rejects_fabricated_or_invalid_structured_support(changes, config, transport, guidance_passage):
    transport.response = FakeResponse(_guidance_model_result(**changes))
    with pytest.raises(inference.InferenceError):
        inference.generate_guidance_answer("The memo is marked DRAFT.", "Which check?", guidance_passage, config=config)
    assert transport.response.closed
    transport.response = FakeResponse()
    assert inference.generate_answer(EXCERPT, QUESTION, config=config).output == OUTPUT


@pytest.mark.parametrize("raw", [
    "not JSON", "```json\n{}\n```", "[]", "{}", '{"status":"supported","status":"supported"}',
    '{"status":"insufficient_evidence","explanation":"Unknown","record_quote":"","guidance_quote":"","action":"release"}',
])
def test_guidance_requires_one_complete_json_object(raw, config, transport, guidance_passage):
    result = _result()
    result["choices"][0]["message"]["content"] = raw
    transport.response = FakeResponse(result)
    with pytest.raises(inference.InferenceError):
        inference.generate_guidance_answer("The memo is marked DRAFT.", "Which check?", guidance_passage, config=config)


def test_guidance_quote_membership_does_not_validate_reasoning(config, transport, guidance_passage):
    transport.response = FakeResponse(_guidance_model_result(explanation="This unrelated conclusion is not logically justified."))
    answer = inference.generate_guidance_answer("The memo is marked DRAFT.", "Which check?", guidance_passage, config=config)
    assert "unrelated conclusion" in answer.output
    assert answer.generation_settings["support"]["quotes_validated"] is True
    assert "reasoning still requires human review" in answer.generation_settings["support"]["validation_scope"]
    assert answer.generation_settings["human_review_required"] is True


def test_guidance_budget_counts_nfc_expansion_without_changing_source(guidance_passage):
    baseline = inference.validate_guidance_input("x", "q", guidance_passage)
    overhead = sum(len(message["content"].encode()) for message in baseline) - 2
    available = inference.MAX_GUIDANCE_PROMPT_BYTES - overhead - 1
    count, remainder = divmod(available, 4)
    excerpt = "\u0344" * count + "x" * remainder
    messages = inference.validate_guidance_input(excerpt, "q", guidance_passage)
    assert excerpt in messages[1]["content"]
    with pytest.raises(inference.InputTooLong):
        inference.validate_guidance_input(excerpt + "x", "q", guidance_passage)


def test_guidance_and_factual_requests_share_the_same_gate(config, transport, guidance_passage):
    entered, release = threading.Event(), threading.Event()
    def blocking_post():
        entered.set()
        assert release.wait(timeout=5)
    transport.post_hook = blocking_post
    with ThreadPoolExecutor(max_workers=1) as executor:
        pending = executor.submit(inference.generate_answer, EXCERPT, QUESTION, config=config)
        assert entered.wait(timeout=5)
        try:
            with pytest.raises(inference.InferenceBusy):
                inference.generate_guidance_answer("The memo is marked DRAFT.", "Which check?", guidance_passage, config=config)
            assert len(transport.calls) == 1
        finally:
            release.set()
        assert pending.result(timeout=5).output == OUTPUT


@pytest.mark.parametrize("change", [
    {"text": ""}, {"text": "x" * 1201}, {"text": "invalid\x00text"},
    {"local_verified": False}, {"id": ""}, {"page": object()},
])
def test_invalid_guidance_never_reaches_private_service(change, config, transport, guidance_passage):
    with pytest.raises(inference.InvalidModelInput):
        inference.generate_guidance_answer("The memo is marked DRAFT.", "Which check?", {**guidance_passage, **change}, config=config)
    assert transport.calls == []


def test_guidance_truncated_json_is_rejected_even_if_its_text_parses(config, transport, guidance_passage):
    result = _guidance_model_result()
    result["choices"][0]["finish_reason"] = "length"
    transport.response = FakeResponse(result)
    with pytest.raises(inference.InferenceError, match="cut off"):
        inference.generate_guidance_answer("The memo is marked DRAFT.", "Which check?", guidance_passage, config=config)
    assert transport.response.closed
