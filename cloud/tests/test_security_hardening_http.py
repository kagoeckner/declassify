"""Case permissions and policy integrity through the real authenticated routes."""
from __future__ import annotations

import asyncio
import re
from contextlib import asynccontextmanager
from dataclasses import replace
from datetime import UTC, datetime
from types import SimpleNamespace

import httpx
import pytest

from app import db, inference, main
from app.policy import evaluate_document
from app.settings import Settings


PASSWORD = "security-http-test-password-2026"
SOURCE = "Jordan prepared an agenda for an open meeting."
QUESTION = "What did Jordan prepare?"


def csrf(response):
    found = re.search(r'name="csrf_token" value="([^"]+)"', response.text)
    assert found, response.text[:200]
    return found.group(1)


@pytest.fixture
def workspace(tmp_path, monkeypatch):
    config = Settings(environment="cloud", demo_mode=False, secure_cookies=False,
                      database_path=tmp_path / "runtime" / "security.db",
                      vllm_base_url="http://127.0.0.1:8001/v1", vllm_api_key="test-only-model-key")
    monkeypatch.setattr(db, "settings", config)
    monkeypatch.setattr(main, "settings", config)
    db.init_database()
    admin = db.create_admin("security-admin", PASSWORD)
    alpha = db.create_regular_user(admin["id"], "alpha", PASSWORD)
    beta = db.create_regular_user(admin["id"], "beta", PASSWORD)
    for document_id in ("SECURITY-A", "SECURITY-B"):
        db.insert_document({"id": document_id, "title": f"Training {document_id}",
                            "body": SOURCE, "document_date": f"{datetime.now(UTC).year - 25}-01-01",
                            "source_type": "synthetic", "synthetic": True})
        db.save_recommendation(document_id, evaluate_document(db.get_document(document_id)).to_dict())
    return SimpleNamespace(config=config, admin=admin, alpha=alpha, beta=beta)


@asynccontextmanager
async def client():
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app),
                                 base_url="http://testserver", follow_redirects=False) as browser:
        yield browser


async def login(browser, username):
    page = await browser.get("/login")
    response = await browser.post("/login", data={"username": username, "password": PASSWORD,
                                                  "csrf_token": csrf(page)})
    assert response.status_code == 303


async def claim(browser, document_id="SECURITY-A"):
    queue = await browser.get("/")
    return await browser.post(f"/documents/{document_id}/claim", data={"csrf_token": csrf(queue)})


async def assign(browser, analyst_id, document_id="SECURITY-A"):
    page = await browser.get(f"/documents/{document_id}")
    return await browser.post(f"/documents/{document_id}/assign",
                              data={"analyst_id": analyst_id, "csrf_token": csrf(page)})


def generated(*args, **kwargs):
    return SimpleNamespace(prompt=db.canonical_json(inference.validate_model_input(SOURCE, QUESTION)),
                           model="Qwen/Qwen2.5-0.5B-Instruct",
                           model_revision="7ae557604adf67be50417f59c2c2f167def9a775",
                           output="An agenda.", generation_settings={"test_double": True},
                           elapsed_seconds=0.01, request_id="security-double")


def test_claim_and_assignment_protect_case_content_and_all_analyst_routes(workspace):
    async def scenario():
        async with client() as alpha, client() as beta, client() as admin:
            await login(alpha, "alpha")
            await login(beta, "beta")
            await login(admin, "security-admin")
            queue = await alpha.get("/")
            assert "Claim document" in queue.text and SOURCE not in queue.text
            assert (await alpha.get("/documents/SECURITY-A")).status_code == 404
            assert (await claim(alpha)).status_code == 303
            assert (await claim(beta)).status_code == 404
            assert (await alpha.get("/documents/SECURITY-A/ask")).status_code == 200
            assert "Training SECURITY-A" not in (await beta.get("/")).text
            for path in ("/documents/SECURITY-A", "/documents/SECURITY-A/ask"):
                denied = await beta.get(path)
                assert denied.status_code == 404 and SOURCE not in denied.text
            token = csrf(await beta.get("/"))
            for path, data in (("assessment", {"assessment": "human_review"}),
                               ("decision", {"action": "human_review"}),
                               ("ask", {"excerpt": SOURCE, "question": QUESTION})):
                response = await beta.post(f"/documents/SECURITY-A/{path}", data={
                    "csrf_token": token, "rationale": "A sufficiently detailed synthetic rationale.", **data})
                assert response.status_code == 404
            assert (await beta.post("/documents/SECURITY-A/assign", data={"analyst_id": workspace.beta["id"], "csrf_token": token})).status_code == 403
            assert (await assign(admin, workspace.beta["id"])).status_code == 303
            assert (await alpha.get("/documents/SECURITY-A")).status_code == 404
            assert SOURCE in (await beta.get("/documents/SECURITY-A")).text
    asyncio.run(scenario())


def test_claim_and_assignment_require_session_and_csrf(workspace):
    async def scenario():
        async with client() as browser:
            assert (await browser.post("/documents/SECURITY-A/claim")).status_code == 303
            await login(browser, "alpha")
            assert (await browser.post("/documents/SECURITY-A/claim", data={"csrf_token": "bad"})).status_code == 403
            assert db.get_document("SECURITY-A")["assigned_to"] is None
    asyncio.run(scenario())


def test_production_enforces_https_host_and_does_not_trust_forwarded_headers(workspace, monkeypatch):
    monkeypatch.setattr(main, "settings", replace(workspace.config, environment="production",
                                               secure_cookies=True, public_origin="https://testserver"))
    async def scenario():
        async with client() as browser:
            assert (await browser.get("/login")).status_code == 400
            assert (await browser.get("/login", headers={"X-Forwarded-Proto": "https", "X-Forwarded-Host": "testserver"})).status_code == 400
            secure = await browser.get("https://testserver/login")
            assert secure.status_code == 200
            assert "Secure" in secure.headers["set-cookie"]
            assert secure.headers["strict-transport-security"] == "max-age=31536000"
            assert (await browser.get("https://untrusted.example/login")).status_code == 400
            assert (await browser.get("https://testserver:0/login")).status_code == 400
            assert (await browser.get("/healthz")).status_code == 200
    asyncio.run(scenario())


def test_reassignment_hides_previously_owned_answers_and_history(workspace, monkeypatch):
    monkeypatch.setattr(inference, "generate_answer", generated)
    async def scenario():
        async with client() as alpha, client() as admin, client() as beta:
            await login(alpha, "alpha")
            await claim(alpha)
            page = await alpha.get("/documents/SECURITY-A/ask")
            response = await alpha.post("/documents/SECURITY-A/ask", data={"excerpt": SOURCE, "question": QUESTION, "csrf_token": csrf(page)})
            assert response.status_code == 303
            location = response.headers["location"]
            answer = await alpha.get(location)
            assert (await alpha.post(location + "/save", data={"csrf_token": csrf(answer)})).status_code == 303
            assert QUESTION in (await alpha.get("/answers")).text
            await login(admin, "security-admin")
            assert (await assign(admin, workspace.beta["id"])).status_code == 303
            assert (await alpha.get(location)).status_code == 404
            assert QUESTION not in (await alpha.get("/answers")).text
            assert db.list_generation_attempts(alpha.cookies.get("aegis_session")) == []
            await login(beta, "beta")
            assert (await beta.get(location)).status_code == 404
            assert (await admin.get(location)).status_code == 404
    asyncio.run(scenario())


def test_case_access_is_rechecked_after_model_returns(workspace, monkeypatch):
    async def scenario():
        async with client() as alpha, client() as admin:
            await login(alpha, "alpha")
            await login(admin, "security-admin")
            await claim(alpha)
            def reassign_during_inference(*args, **kwargs):
                db.assign_document("SECURITY-A", workspace.beta["id"], workspace.admin["id"], admin.cookies.get("aegis_session"))
                return generated()
            monkeypatch.setattr(inference, "generate_answer", reassign_during_inference)
            page = await alpha.get("/documents/SECURITY-A/ask")
            response = await alpha.post("/documents/SECURITY-A/ask", data={"excerpt": SOURCE, "question": QUESTION, "csrf_token": csrf(page)})
            assert response.status_code == 404 and "An agenda." not in response.text
            with db.connection() as conn:
                assert conn.execute("SELECT COUNT(*) FROM generated_answers").fetchone()[0] == 0
    asyncio.run(scenario())


def test_revoked_inflight_assessment_cannot_leave_a_partial_decision(workspace, monkeypatch):
    original = db.submit_policy_assessment
    def revoke_then_save(*args, **kwargs):
        db.deactivate_regular_user(workspace.admin["id"], workspace.alpha["id"])
        return original(*args, **kwargs)
    monkeypatch.setattr(db, "submit_policy_assessment", revoke_then_save)
    async def scenario():
        async with client() as alpha:
            await login(alpha, "alpha")
            await claim(alpha)
            page = await alpha.get("/documents/SECURITY-A")
            response = await alpha.post("/documents/SECURITY-A/assessment", data={
                "assessment": "human_review", "rationale": "Synthetic authority requires additional human review.", "csrf_token": csrf(page)})
            assert response.status_code == 303 and response.headers["location"] == "/login"
            assert db.get_latest_assessment("SECURITY-A") is None
            assert db.get_latest_decision("SECURITY-A") is None
            assert db.get_document("SECURITY-A")["status"] == "new"
    asyncio.run(scenario())


def test_bad_evidence_and_boolean_redaction_offsets_are_rejected(workspace):
    async def scenario():
        async with client() as alpha:
            await login(alpha, "alpha")
            await claim(alpha)
            page = await alpha.get("/documents/SECURITY-A")
            base = {"assessment": "declassify_with_redactions", "rationale": "A synthetic candidate needs valid supporting evidence.", "csrf_token": csrf(page)}
            response = await alpha.post("/documents/SECURITY-A/assessment", data={**base, "finding_ids": ["NONEXISTENT-POLICY-FINDING"]})
            assert response.status_code == 400
            response = await alpha.post("/documents/SECURITY-A/assessment", data={**base, "redactions_json": '[{"start":true,"end":4}]'})
            assert response.status_code == 400
            assert db.get_latest_assessment("SECURITY-A") is None
            assert db.get_latest_decision("SECURITY-A") is None
    asyncio.run(scenario())


@pytest.mark.parametrize("revealed", [True, False])
def test_audit_records_actual_guidance_reveal_and_export_warning(workspace, revealed):
    async def scenario():
        async with client() as alpha, client() as admin:
            await login(alpha, "alpha")
            await claim(alpha)
            url = "/documents/SECURITY-A" + ("?show_recommendation=1" if revealed else "")
            page = await alpha.get(url)
            response = await alpha.post("/documents/SECURITY-A/assessment", data={"assessment": "human_review", "rationale": "The synthetic record needs additional authority review.", "csrf_token": csrf(page), "recommendation_was_hidden": "true"})
            assert response.status_code == 303
            events = db.list_audit_events(object_id="SECURITY-A")
            event = next(item for item in events if item["event_type"] == "ANALYST_INITIAL_RECOMMENDATION_SUBMITTED")
            assert event["details"]["recommendation_was_hidden"] is (not revealed)
            await login(admin, "security-admin")
            exported = await admin.get("/documents/SECURITY-A/export")
            assert exported.status_code == 200
            assert exported.json()["contains_original_unredacted_text"] is True
            assert "not a sanitized release copy" in exported.json()["export_warning"]
            assert (await alpha.get("/documents/SECURITY-A/export")).status_code == 403
    asyncio.run(scenario())


@pytest.mark.parametrize("support_path", ["/api/documents/SECURITY-A", "/documents/SECURITY-A/export"])
def test_admin_export_presentation_counts_before_initial_assessment(workspace, support_path):
    async def scenario():
        async with client() as admin:
            await login(admin, "security-admin")
            assert (await admin.get(support_path)).status_code == 200
            page = await admin.get("/documents/SECURITY-A")
            response = await admin.post("/documents/SECURITY-A/assessment", data={
                "assessment": "human_review", "rationale": "The administrator already received the supporting findings through export.",
                "csrf_token": csrf(page)})
            assert response.status_code == 303
            event = next(item for item in db.list_audit_events(object_id="SECURITY-A")
                         if item["event_type"] == "ANALYST_INITIAL_RECOMMENDATION_SUBMITTED")
            assert event["details"]["recommendation_was_hidden"] is False
    asyncio.run(scenario())
