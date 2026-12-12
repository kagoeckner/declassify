"""Guidance UI, provenance, owned snapshots and advisory-only HTTP integration."""

from __future__ import annotations

import asyncio
import re
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from types import SimpleNamespace

import httpx
import pytest

from app import db, guidance, inference, main
from app.policy import evaluate_document
from app.settings import Settings


PASSWORD = "guidance-tests-only-password-2026"
EXCERPT = "The record contains a private home contact field."
QUESTION = "How might this guidance apply?"
DOCUMENT_ID = "GUIDANCE-HTTP"
CSRF = re.compile(r'name="csrf_token" value="([^"]+)"')


def csrf(response):
    match = CSRF.search(response.text)
    assert match
    return match.group(1)


@pytest.fixture
def workspace(tmp_path, monkeypatch):
    config = Settings(
        environment="cloud", demo_mode=False, secure_cookies=False,
        database_path=tmp_path / "guidance.db",
        vllm_base_url="http://127.0.0.1:8001/v1", vllm_api_key="test-only-model-key",
        enable_experimental_guidance=True,
    )
    monkeypatch.setattr(db, "settings", config)
    monkeypatch.setattr(main, "settings", config)
    db.init_database()
    admin = db.create_admin("admin-owner", PASSWORD)
    user = db.create_regular_user(admin["id"], "analyst-one", PASSWORD)
    db.create_regular_user(admin["id"], "analyst-two", PASSWORD)
    db.insert_document({
        "id": DOCUMENT_ID, "title": "Synthetic privacy training record", "body": EXCERPT,
        "document_date": f"{datetime.now(UTC).year - 25}-01-01",
        "classification": "CONFIDENTIAL", "permanent_historical_value": True,
        "source_type": "synthetic", "synthetic": True,
    })
    token, _ = db.create_session(user["id"])
    db.claim_document(DOCUMENT_ID, user["id"], token)
    db.delete_session(token)
    document = db.get_document(DOCUMENT_ID)
    db.save_recommendation(DOCUMENT_ID, evaluate_document(document).to_dict())
    return SimpleNamespace(config=config, admin=admin, user=user)


@asynccontextmanager
async def client():
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app), base_url="http://testserver", follow_redirects=False) as browser:
        yield browser


async def login(browser, username="analyst-one"):
    page = await browser.get("/login")
    assert (await browser.post("/login", data={"username": username, "password": PASSWORD, "csrf_token": csrf(page)})).status_code == 303


def result(passage, *, status="supported"):
    return SimpleNamespace(
        prompt=db.canonical_json(inference.validate_guidance_input(EXCERPT, QUESTION, passage)),
        model="Qwen/Qwen2.5-0.5B-Instruct", model_revision="7ae557604adf67be50417f59c2c2f167def9a775",
        output="The contact field may require a separate access review." if status == "supported" else "The excerpt does not establish the required facts.",
        generation_settings={
            "mode": "guidance", "guidance": passage,
            "support": {"status": status, "record_quote": "private home contact field" if status == "supported" else "", "guidance_quote": passage["text"][:40] if status == "supported" else ""},
            "test_double": True,
        }, elapsed_seconds=0.02, request_id="guidance-http-test",
    )


async def submit(browser, **changes):
    page = await browser.get(f"/documents/{DOCUMENT_ID}/ask")
    assert page.status_code == 200
    return await browser.post(f"/documents/{DOCUMENT_ID}/ask", data={
        "excerpt": EXCERPT, "question": QUESTION, "mode": "guidance",
        "guidance_id": "syn-redaction", "csrf_token": csrf(page), **changes,
    })


def test_library_separates_source_provenance_and_supports_search(workspace):
    async def scenario():
        async with client() as browser:
            assert (await browser.get("/guidance")).status_code == 303
            await login(browser)
            page = await browser.get("/guidance")
            assert page.status_code == 200
            for label in ("Download original PDF", "Read publication", "Synthetic training aid", "Local copy checked", "Agency approval", "Unknown"):
                assert label in page.text
            assert "/guidance/files/dodm_5200_01_volume_1_change_3.pdf" in page.text
            assert "test-only-model-key" not in page.text
            filtered = await browser.get("/guidance?q=5230.30")
            assert "DoD Mandatory Declassification Review Program" in filtered.text
            assert "Historical Declassification Analyst Desk Guide" in filtered.text
            assert "DoD Information Security Program: Overview, Classification, and Declassification" not in filtered.text
            assert "No reference publications match" in (await browser.get("/guidance?q=not-a-real-publication")).text
    asyncio.run(scenario())


def test_review_reveal_shows_sources_record_inputs_and_actionable_checks(workspace):
    async def scenario():
        async with client() as browser:
            await login(browser)
            hidden = await browser.get(f"/documents/{DOCUMENT_ID}")
            assert 'id="reveal-recommendation"' in hidden.text
            assert "Guidance and recorded evidence" not in hidden.text
            assert hidden.text.index('id="review-guide-link"') < hidden.text.index('id="reveal-recommendation"')
            shown = await browser.get(f"/documents/{DOCUMENT_ID}?show_recommendation=1")
            for label in ("Guidance and recorded evidence", "Recorded inputs", "What still needs checking", "Download original PDF"):
                assert label in shown.text
            assert "% confidence" not in shown.text
            assert "not measure certainty" in shown.text
            assert db.get_latest_decision(DOCUMENT_ID) is None
    asyncio.run(scenario())


def test_guidance_answer_preserves_owned_sources_through_save_and_relogin(workspace, monkeypatch):
    def actual_test_double(excerpt, question, passage, *, config):
        assert excerpt == EXCERPT and question == QUESTION
        assert passage == guidance.get_guidance_passage("syn-redaction")
        pending = db.list_generation_attempts(token[0])[0]
        assert pending["status"] == "pending"
        assert pending["context"]["mode"] == "guidance"
        assert pending["context"]["guidance"]["source_sha256"] == passage["source_sha256"]
        return result(passage)

    monkeypatch.setattr(inference, "generate_guidance_answer", actual_test_double)
    token = []
    async def scenario():
        async with client() as owner, client() as other:
            await login(owner)
            token.append(owner.cookies.get("aegis_session"))
            response = await submit(owner, guidance_text="FORGED BROWSER GUIDANCE")
            assert response.status_code == 303
            url = response.headers["location"]
            preview = await owner.get(url)
            assert "Supporting quotations" in preview.text and "private home contact field" in preview.text
            assert "FORGED BROWSER GUIDANCE" not in preview.text
            assert "does not verify the model" in preview.text
            assert (await owner.post(url + "/save", data={"csrf_token": csrf(preview)})).status_code == 303
            stored = db.get_owned_answer(token[0], int(url.rsplit("/", 1)[1]))
            snapshot = stored["generation_settings"]["guidance"]
            assert snapshot["id"] == "syn-redaction" and snapshot["source_sha256"]
            assert db.get_latest_decision(DOCUMENT_ID) is None
            assert db.get_document(DOCUMENT_ID)["status"] == "new"
            assert (await owner.post("/logout", data={"csrf_token": csrf(preview)})).status_code == 303
            assert (await owner.get(url)).status_code == 303
            await login(owner)
            db.init_database()
            assert snapshot["text"] in (await owner.get(url)).text
            await login(other, "analyst-two")
            assert (await other.get(url)).status_code == 404
            assert db.list_generation_attempts(other.cookies.get("aegis_session")) == []
            assert db.verify_audit_chain()["valid"]
    asyncio.run(scenario())


@pytest.mark.parametrize("mode,identifier", [("guidance", "../../secret"), ("guidance", ""), ("arbitrary", "syn-redaction")])
def test_bad_guidance_selection_never_reaches_model(workspace, monkeypatch, mode, identifier):
    def unexpected(*args, **kwargs):
        pytest.fail("Invalid selection reached the model")
    monkeypatch.setattr(inference, "generate_guidance_answer", unexpected)
    async def scenario():
        async with client() as browser:
            await login(browser)
            response = await submit(browser, mode=mode, guidance_id=identifier)
            assert response.status_code == 400
            assert db.list_generation_attempts(browser.cookies.get("aegis_session")) == []
    asyncio.run(scenario())


def test_guidance_timeout_retains_prompt_and_version_without_an_answer(workspace, monkeypatch):
    def failing(*args, **kwargs):
        raise inference.InferenceTimeout("Private upstream detail")
    monkeypatch.setattr(inference, "generate_guidance_answer", failing)
    async def scenario():
        async with client() as browser:
            await login(browser)
            response = await submit(browser)
            assert response.status_code == 504 and "Private upstream detail" not in response.text
            attempt = db.list_generation_attempts(browser.cookies.get("aegis_session"))[0]
            assert attempt["error_code"] == "timeout" and attempt["context"]["guidance"]["version_label"]
            assert db.list_saved_answers(browser.cookies.get("aegis_session")) == []
    asyncio.run(scenario())


def test_revocation_during_guidance_discards_the_answer(workspace, monkeypatch):
    token = []
    def revoked(excerpt, question, passage, *, config):
        db.delete_session(token[0])
        return result(passage)
    monkeypatch.setattr(inference, "generate_guidance_answer", revoked)
    async def scenario():
        async with client() as browser:
            await login(browser)
            token.append(browser.cookies.get("aegis_session"))
            response = await submit(browser)
            assert response.status_code == 303 and response.headers["location"] == "/login"
            with db.connection() as conn:
                attempt = conn.execute("SELECT status, answer_id FROM generation_attempts").fetchone()
                assert attempt["status"] == "cancelled" and attempt["answer_id"] is None
                assert conn.execute("SELECT COUNT(*) FROM generated_answers").fetchone()[0] == 0
    asyncio.run(scenario())
