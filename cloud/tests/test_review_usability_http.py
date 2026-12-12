"""The analyst can inspect a saved recommendation without confusing its state."""
from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from html.parser import HTMLParser
from types import SimpleNamespace

import httpx
import pytest

from app import db, main
from app.policy import evaluate_document
from app.settings import Settings


PASSWORD = "review-usability-tests-2026-only"
SOURCE = "😀 Synthetic record\nAn exact source passage needs an independent authority review."
RATIONALE = "The synthetic record and applicable guidance support this recommendation after independent review."
DISPOSITIONS = [
    ("declassify_without_redactions", "declassify_candidate", "Declassify without redactions", "awaiting_reviewer"),
    ("declassify_with_redactions", "redact_then_release_candidate", "Declassify with redactions", "awaiting_reviewer"),
    ("retain_classification", "continue_withholding", "Retain classification", "awaiting_supervisor"),
    ("specialist_review", "specialist_review", "Specialist review", "awaiting_specialist"),
    ("human_review", "human_review", "Insufficient information", "awaiting_reviewer"),
]


class Page(HTMLParser):
    def __init__(self, value):
        super().__init__(convert_charrefs=True)
        self.elements = []
        self.feed(value)

    def handle_starttag(self, tag, attributes):
        self.elements.append((tag, dict(attributes)))

    def attrs(self, element_id):
        return next(attributes for _, attributes in self.elements if attributes.get("id") == element_id)

    def csrf(self):
        return next(attributes["value"] for tag, attributes in self.elements
                    if tag == "input" and attributes.get("name") == "csrf_token")


@pytest.fixture
def workspace(tmp_path, monkeypatch):
    config = Settings(environment="cloud", demo_mode=False, secure_cookies=False,
                      database_path=tmp_path / "runtime" / "review-usability.db")
    monkeypatch.setattr(db, "settings", config)
    monkeypatch.setattr(main, "settings", config)
    db.init_database()
    admin = db.create_admin("review-usability-admin", PASSWORD)
    analyst = db.create_regular_user(admin["id"], "review-usability-analyst", PASSWORD)
    admin_token = db.create_session(admin["id"])[0]
    analyst_token = db.create_session(analyst["id"])[0]
    for index, (assessment, action, _, _) in enumerate(DISPOSITIONS, 1):
        identifier = f"REVIEW-UX-{index}"
        db.insert_document({"id": identifier, "title": "Synthetic saved recommendation " + str(index),
                            "body": SOURCE, "document_date": f"{datetime.now(UTC).year - 25}-01-01",
                            "classification": "SECRET", "original_classification": "SECRET",
                            "permanent_historical_value": True, "equity_review_complete": True,
                            "source_type": "synthetic", "synthetic": True})
        db.save_recommendation(identifier, evaluate_document(db.get_document(identifier)).to_dict())
        db.assign_document(identifier, analyst["id"], admin["id"], admin_token)
        redactions = [{"start": 2, "end": 11, "reason": "Synthetic training authority review."}] if index == 2 else []
        db.submit_policy_assessment(identifier, analyst["id"], analyst_token, assessment,
                                    RATIONALE, action, redactions, [])
    db.insert_document({"id": "REVIEW-UX-PENDING", "title": "Synthetic pending recommendation", "body": SOURCE,
                        "classification": "SECRET", "original_classification": "SECRET",
                        "permanent_historical_value": True, "equity_review_complete": True,
                        "document_date": f"{datetime.now(UTC).year - 25}-01-02", "source_type": "synthetic", "synthetic": True})
    db.save_recommendation("REVIEW-UX-PENDING", evaluate_document(db.get_document("REVIEW-UX-PENDING")).to_dict())
    db.assign_document("REVIEW-UX-PENDING", analyst["id"], admin["id"], admin_token)
    return SimpleNamespace(analyst=analyst)


@asynccontextmanager
async def browser():
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app),
                                 base_url="http://testserver", follow_redirects=False) as client:
        initial = await client.get("/login")
        response = await client.post("/login", data={"username": "review-usability-analyst", "password": PASSWORD,
                                                   "csrf_token": Page(initial.text).csrf()})
        assert response.status_code == 303
        yield client


@pytest.mark.parametrize("index,disposition", list(enumerate(DISPOSITIONS, 1)))
def test_saved_recommendation_uses_the_chosen_label_and_real_receiving_authority_without_inline_advice(workspace, index, disposition):
    _, _, label, expected_status = disposition
    async def scenario():
        async with browser() as client:
            identifier = f"REVIEW-UX-{index}"
            before = db.verify_audit_chain()
            response = await client.get("/documents/" + identifier)
            assert response.status_code == 200
            page = Page(response.text)
            assert page.attrs("submitted-assessment-title")
            assert label in response.text
            assert db.get_document(identifier)["status"] == expected_status
            assert "assessment-form" not in response.text
            assert 'class="legacy-suggestions"' not in response.text
            assert 'id="suggested-redactions-data"' not in response.text
            assert response.text.index('id="submitted-assessment"') < response.text.index('id="review-reference"')
            assert any(tag == "time" and attributes.get("datetime") for tag, attributes in page.elements)
            assert " UTC</time>" in response.text
            if expected_status == "awaiting_supervisor":
                assert "Awaiting supervisor review" in response.text
                assert "Sent to internal DoD reviewer" not in response.text
            if expected_status == "awaiting_specialist":
                assert "Awaiting specialist review" in response.text
            assert db.verify_audit_chain() == before
    asyncio.run(scenario())


def test_pending_work_keeps_optional_chat_in_flow_with_the_same_worklist_context(workspace):
    async def scenario():
        async with browser() as client:
            response = await client.get("/documents/REVIEW-UX-PENDING?q=synthetic&status=new&view=pending")
            assert response.status_code == 200
            page = Page(response.text)
            question = page.attrs("review-ask-link")
            assert any(tag == "button" and attrs.get("id") == "review-ask-link" for tag, attrs in page.elements)
            assert question["aria-expanded"] == "false" and question["aria-controls"] == "document-chat-panel"
            assert "href" not in question and "target" not in question
            panel = page.attrs("document-chat-panel")
            assert "hidden" in panel and panel["data-chat-url"] == "/api/documents/REVIEW-UX-PENDING/chat"
            assert "aria-modal" not in panel and "inert" not in panel
            fields = {attrs.get("name"): attrs.get("value") for tag, attrs in page.elements if tag == "input"}
            assert {name: fields.get(name) for name in ("q", "status", "view")} == {"q": "synthetic", "status": "new", "view": "pending"}
            assert response.text.index('id="review-guide-link"') < response.text.index('id="reveal-recommendation"')
            assert response.text.index('id="assessment-form"') < response.text.index('id="review-reference"')
            assert 'id="assessment-session-message"' in response.text
            assert db.get_latest_assessment("REVIEW-UX-PENDING") is None
    asyncio.run(scenario())


def test_explicit_fallback_reveal_renders_reference_panel_and_records_presentation_once(workspace):
    async def scenario():
        async with browser() as client:
            path = "/documents/REVIEW-UX-PENDING?show_recommendation=1"
            response = await client.get(path)
            assert response.status_code == 200
            assert 'class="suggestions-panel" id="suggestions-panel"' in response.text
            assert 'class="legacy-suggestions"' not in response.text
            assert "Guidance and recorded evidence" in response.text
            assert db.recommendation_was_presented("REVIEW-UX-PENDING", workspace.analyst["id"])
            presented = [event for event in db.list_audit_events(object_id="REVIEW-UX-PENDING")
                         if event["event_type"] == "RECOMMENDATION_PRESENTED"]
            assert len(presented) == 1
            assert (await client.get(path)).status_code == 200
            presented = [event for event in db.list_audit_events(object_id="REVIEW-UX-PENDING")
                         if event["event_type"] == "RECOMMENDATION_PRESENTED"]
            assert len(presented) == 1
            assert db.get_latest_assessment("REVIEW-UX-PENDING") is None
    asyncio.run(scenario())
