"""HTTP workflow checks; model responses here are explicit test doubles only."""

from __future__ import annotations

import asyncio
import os
import re
import subprocess
import sys
from contextlib import asynccontextmanager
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
    return SimpleNamespace(config=configured, admin=admin, first=first, second=second)


def _generated(output=ANSWER):
    return SimpleNamespace(
        prompt='[{"role":"user","content":"Explicit test double; no real inference."}]',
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
        return _generated()

    monkeypatch.setattr(inference, "generate_answer", test_model)

    async def scenario():
        async with _client() as owner, _client() as other:
            await _login(owner)
            generated = await _ask(owner)
            assert generated.status_code == 303
            answer_url = generated.headers["location"]
            assert answer_url.startswith("/answers/")
            answer_id = int(answer_url.rsplit("/", 1)[1])
            preview = await owner.get(answer_url)
            assert preview.status_code == 200
            assert ANSWER in preview.text and QUESTION in preview.text
            assert QUESTION not in (await owner.get("/answers")).text

            saved = await owner.post(answer_url + "/save", data={
                "csrf_token": _csrf(preview), "output": "FORGED CLIENT OUTPUT",
            })
            assert saved.status_code == 303
            stored = db.get_owned_answer(owner.cookies.get("aegis_session"), answer_id)
            assert stored["output"] == ANSWER and stored["saved_at"]
            assert stored["model_revision"] == answer_workspace.config.vllm_model_revision
            assert QUESTION in (await owner.get("/answers")).text

            await _login(other, "second-user")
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
            assert QUESTION not in (await owner.get("/answers")).text

    asyncio.run(scenario())


@pytest.mark.parametrize("exception_name,status", [
    ("InferenceUnavailable", 503), ("InferenceBusy", 429), ("InferenceTimeout", 504),
])
def test_model_failures_are_honest_and_do_not_create_answers(answer_workspace, monkeypatch, exception_name, status):
    def failing_model(*args, **kwargs):
        raise getattr(inference, exception_name)("Model request could not complete.")

    monkeypatch.setattr(inference, "generate_answer", failing_model)

    async def scenario():
        async with _client() as owner:
            await _login(owner)
            response = await _ask(owner)
            assert response.status_code == status
            assert ANSWER not in response.text
            with db.connection() as conn:
                assert conn.execute("SELECT COUNT(*) FROM generated_answers").fetchone()[0] == 0

    asyncio.run(scenario())


def test_multiline_browser_excerpt_is_stored_as_exact_source(answer_workspace, monkeypatch):
    source_excerpt = "The fictional office met on Monday.\nJordan Lee prepared an agenda."
    with db.connection() as conn:
        conn.execute("UPDATE documents SET body = ? WHERE id = ?", (source_excerpt, DOCUMENT_ID))
    received = []

    def test_model(excerpt, question, *, config):
        received.append(excerpt)
        return _generated()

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

    asyncio.run(scenario())
