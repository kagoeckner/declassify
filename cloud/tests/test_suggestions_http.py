"""Suggestion disclosure requires an explicit, authorized and audited request."""

from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from html.parser import HTMLParser
import json
from types import SimpleNamespace

import httpx
import pytest

from app import db, main
from app.policy import evaluate_document
from app.settings import Settings


PASSWORD = "suggestions-http-test-password-2026"
CANDIDATE_TEXT = "ID SYN-1234; birth month March; home field 555-1234"
SOURCE = "Intro 😀 <script>sourceMarker()</script>\n" + CANDIDATE_TEXT + "\nEnd of the synthetic record."
MARKER = "HIDDEN-SUGGESTION-MARKER"
TITLE = MARKER + ' <img src=x onerror="findingMarker()">'
RATIONALE = "The synthetic record needs additional authority and context before a supported disposition."


class Page(HTMLParser):
    def __init__(self, value):
        super().__init__(convert_charrefs=True)
        self.elements = []
        self.text = []
        self.feed(value)

    def handle_starttag(self, tag, attributes):
        self.elements.append((tag, dict(attributes)))

    def handle_data(self, value):
        self.text.append(value)

    def csrf(self):
        return next(attrs["value"] for tag, attrs in self.elements
                    if tag == "input" and attrs.get("name") == "csrf_token")

    def has_id(self, element_id):
        return any(attrs.get("id") == element_id for _, attrs in self.elements)


@pytest.fixture
def workspace(tmp_path, monkeypatch):
    config = Settings(environment="cloud", demo_mode=False, secure_cookies=False,
                      database_path=tmp_path / "runtime" / "suggestions.db")
    monkeypatch.setattr(db, "settings", config)
    monkeypatch.setattr(main, "settings", config)
    db.init_database()
    admin = db.create_admin("suggestion-admin", PASSWORD)
    analyst = db.create_regular_user(admin["id"], "suggestion-analyst", PASSWORD)
    other = db.create_regular_user(admin["id"], "suggestion-other", PASSWORD)
    token = db.create_session(admin["id"])[0]
    db.insert_document({"id": "SUGGESTION-A", "title": "Synthetic suggestion disclosure record", "body": SOURCE,
                        "document_date": f"{datetime.now(UTC).year - 25}-01-01", "classification": "CONFIDENTIAL",
                        "source_type": "synthetic", "synthetic": True})
    result = evaluate_document(db.get_document("SUGGESTION-A")).to_dict()
    result["findings"] = [
        {"finding_id": "F-<&>", "title": TITLE, "explanation": '<script>findingMarker()</script> & check the source.'},
        {"rule_id": "RULE-2", "title": "Rule alias", "explanation": "Check the rule evidence."},
        {"id": "LOCAL-3", "title": "Record alias", "explanation": "Check the record evidence."},
        {"title": "Fourth finding", "explanation": "Check the fourth recorded finding."},
    ]
    db.save_recommendation("SUGGESTION-A", result)
    db.assign_document("SUGGESTION-A", analyst["id"], admin["id"], token)
    return SimpleNamespace(config=config, admin=admin, analyst=analyst, other=other, token=token)


@asynccontextmanager
async def browser():
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app),
                                 base_url="http://testserver", follow_redirects=False) as client:
        yield client


async def login(client, username="suggestion-analyst"):
    initial = await client.get("/login")
    response = await client.post("/login", data={"username": username, "password": PASSWORD,
                                                 "csrf_token": Page(initial.text).csrf()})
    assert response.status_code == 303


def presented():
    return [event for event in db.list_audit_events(object_id="SUGGESTION-A")
            if event["event_type"] == "RECOMMENDATION_PRESENTED"]


def assert_unsubmitted():
    assert db.get_latest_assessment("SUGGESTION-A") is None
    assert db.get_latest_decision("SUGGESTION-A") is None
    assert db.get_document("SUGGESTION-A")["status"] == "new"


def test_initial_page_does_not_embed_or_record_hidden_suggestions(workspace):
    async def scenario():
        async with browser() as client:
            await login(client)
            before = db.verify_audit_chain()
            response = await client.get("/documents/SUGGESTION-A")
            assert response.status_code == 200
            page = Page(response.text)
            assert page.has_id("assessment-form")
            assert MARKER not in response.text and "F-&lt;&amp;&gt;" not in response.text
            assert not page.has_id("suggested-redactions-data")
            assert not db.recommendation_was_presented("SUGGESTION-A", workspace.analyst["id"])
            assert presented() == [] and db.verify_audit_chain() == before
            assert_unsubmitted()
    asyncio.run(scenario())


def test_explicit_suggestions_request_has_escaped_fragment_correct_ids_and_codepoint_spans(workspace):
    async def scenario():
        async with browser() as client:
            await login(client)
            initial = await client.get("/documents/SUGGESTION-A")
            original = db.get_document("SUGGESTION-A")
            response = await client.post("/documents/SUGGESTION-A/suggestions", data={
                "csrf_token": Page(initial.text).csrf(),
                "assessment": "retain_classification", "rationale": "Unsubmitted draft must remain local.",
                "redactions_json": json.dumps([{"start": 0, "end": 5, "reason": "Client-side draft"}])})
            assert response.status_code == 200 and response.headers["content-type"].startswith("application/json")
            payload = response.json()
            assert set(payload) == {"html", "findings", "suggested_redactions"}
            assert payload["findings"] == [
                {"id": "F-<&>", "title": TITLE}, {"id": "RULE-2", "title": "Rule alias"},
                {"id": "LOCAL-3", "title": "Record alias"}, {"id": "4", "title": "Fourth finding"}]
            fragment = Page(payload["html"])
            assert MARKER in "".join(fragment.text)
            assert '<script>findingMarker()</script>' not in payload["html"]
            assert not any("onerror" in attrs for _, attrs in fragment.elements)
            assert not any(tag in {"html", "body", "form"} for tag, _ in fragment.elements)
            assert not any(tag == "script" and attrs.get("type") != "application/json" for tag, attrs in fragment.elements)
            candidates = payload["suggested_redactions"]
            assert len(candidates) == 1 and candidates[0]["text"] == CANDIDATE_TEXT
            assert candidates[0]["start"] == SOURCE.index(CANDIDATE_TEXT)
            assert candidates[0]["end"] == SOURCE.index(CANDIDATE_TEXT) + len(CANDIDATE_TEXT)
            assert SOURCE[candidates[0]["start"]:candidates[0]["end"]] == CANDIDATE_TEXT
            assert candidates[0]["reason"]
            assert response.headers["x-frame-options"] == "DENY"
            assert db.get_document("SUGGESTION-A") == original
            assert_unsubmitted()
            assert len(presented()) == 1 and presented()[0]["actor"] == "suggestion-analyst"
            assert presented()[0]["details"]["user_id"] == workspace.analyst["id"]
    asyncio.run(scenario())


def test_repeated_modal_requests_track_once_and_submission_uses_server_reveal_history(workspace):
    async def scenario():
        async with browser() as client:
            await login(client)
            initial = await client.get("/documents/SUGGESTION-A")
            token = Page(initial.text).csrf()
            for _ in range(2):
                response = await client.post("/documents/SUGGESTION-A/suggestions", data={"csrf_token": token})
                assert response.status_code == 200
            assert len(presented()) == 1
            assert db.recommendation_was_presented("SUGGESTION-A", workspace.analyst["id"])
            assert_unsubmitted()
            response = await client.post("/documents/SUGGESTION-A/assessment", data={
                "assessment": "human_review", "rationale": RATIONALE,
                "recommendation_was_hidden": "true", "csrf_token": token})
            assert response.status_code == 303 and response.headers["location"] != "/login"
            event = next(event for event in db.list_audit_events(object_id="SUGGESTION-A")
                         if event["event_type"] == "ANALYST_INITIAL_RECOMMENDATION_SUBMITTED")
            assert event["details"]["recommendation_was_hidden"] is False
            assert db.get_latest_decision("SUGGESTION-A")["redactions"] == []
    asyncio.run(scenario())


@pytest.mark.parametrize("role", ["admin", "supervisor"])
def test_authorized_privileged_reader_disclosure_is_tracked_for_that_actor_only(workspace, role):
    actor = workspace.admin
    username = "suggestion-admin"
    if role == "supervisor":
        actor = db.create_regular_user(workspace.admin["id"], "suggestion-supervisor", PASSWORD)
        with db.connection() as conn:
            conn.execute("UPDATE users SET role='supervisor' WHERE id=?", (actor["id"],))
        username = "suggestion-supervisor"
    async def scenario():
        async with browser() as client:
            await login(client, username)
            initial = await client.get("/documents/SUGGESTION-A")
            response = await client.post("/documents/SUGGESTION-A/suggestions", data={"csrf_token": Page(initial.text).csrf()})
            assert response.status_code == 200 and MARKER in response.json()["html"]
            assert db.recommendation_was_presented("SUGGESTION-A", actor["id"])
            assert not db.recommendation_was_presented("SUGGESTION-A", workspace.analyst["id"])
            assert len(presented()) == 1 and presented()[0]["actor"] == username
            assert presented()[0]["details"]["user_id"] == actor["id"]
            assert_unsubmitted()
    asyncio.run(scenario())


@pytest.mark.parametrize("kind", ["anonymous", "missing_csrf", "bad_csrf", "revoked_session", "other_owner"])
def test_suggestions_denies_unauthed_csrf_and_other_ownership_without_disclosure(workspace, kind):
    async def scenario():
        async with browser() as client:
            data = {}
            if kind != "anonymous":
                await login(client, "suggestion-other" if kind == "other_owner" else "suggestion-analyst")
                queue = await client.get("/")
                data["csrf_token"] = Page(queue.text).csrf()
                if kind == "missing_csrf":
                    data.pop("csrf_token")
                elif kind == "bad_csrf":
                    data["csrf_token"] = "invalid"
                elif kind == "revoked_session":
                    db.delete_session(client.cookies.get("aegis_session"))
            response = await client.post("/documents/SUGGESTION-A/suggestions", data=data)
            expected = 401 if kind in {"anonymous", "revoked_session"} else 404 if kind == "other_owner" else 403
            assert response.status_code == expected and response.headers["content-type"].startswith("application/json")
            assert "html" not in response.json() and MARKER not in response.text and CANDIDATE_TEXT not in response.text
            assert presented() == []
            assert not db.recommendation_was_presented("SUGGESTION-A", workspace.analyst["id"])
            assert_unsubmitted()
    asyncio.run(scenario())


@pytest.mark.parametrize("date_value", ["01-01T12:30:00", "02-30", "future"])
def test_suggestions_uses_the_same_strict_admissible_dates_as_review(workspace, date_value):
    year = datetime.now(UTC).year - 25
    value = f"{datetime.now(UTC).year + 1}-01-01" if date_value == "future" else f"{year}-{date_value}"
    with db.connection() as conn:
        conn.execute("UPDATE documents SET document_date=? WHERE id='SUGGESTION-A'", (value,))
    async def scenario():
        async with browser() as client:
            await login(client)
            queue = await client.get("/")
            response = await client.post("/documents/SUGGESTION-A/suggestions", data={"csrf_token": Page(queue.text).csrf()})
            assert response.status_code == 404 and MARKER not in response.text
            assert presented() == []
            assert_unsubmitted()
    asyncio.run(scenario())


def test_missing_recommendation_is_unavailable_before_presentation_tracking(workspace):
    with db.connection() as conn:
        conn.execute("DELETE FROM recommendations WHERE document_id='SUGGESTION-A'")
    async def scenario():
        async with browser() as client:
            await login(client)
            initial = await client.get("/documents/SUGGESTION-A")
            response = await client.post("/documents/SUGGESTION-A/suggestions", data={"csrf_token": Page(initial.text).csrf()})
            assert response.status_code == 503 and response.headers["content-type"].startswith("application/json")
            assert MARKER not in response.text and "html" not in response.json()
            assert presented() == []
            assert_unsubmitted()
    asyncio.run(scenario())


@pytest.mark.parametrize("case", ["missing", "invalid_id", "unassigned"])
def test_nonreviewable_case_cannot_disclose_suggestions_even_when_preview_is_allowed(workspace, case):
    if case == "unassigned":
        with db.connection() as conn:
            conn.execute("UPDATE documents SET assigned_to=NULL WHERE id='SUGGESTION-A'")
    document_id = "MISSING" if case == "missing" else "invalid$id" if case == "invalid_id" else "SUGGESTION-A"
    async def scenario():
        async with browser() as client:
            await login(client)
            queue = await client.get("/")
            response = await client.post(f"/documents/{document_id}/suggestions", data={"csrf_token": Page(queue.text).csrf()})
            assert response.status_code == 404 and response.headers["content-type"].startswith("application/json")
            assert MARKER not in response.text and "html" not in response.json()
            assert presented() == []
            assert_unsubmitted()
    asyncio.run(scenario())


@pytest.mark.parametrize("change", ["revoked", "reassigned"])
def test_suggestion_disclosure_rechecks_current_authorization_before_tracking(workspace, monkeypatch, change):
    original = db.record_recommendation_view
    def change_then_track(*args, **kwargs):
        if change == "revoked":
            db.deactivate_regular_user(workspace.admin["id"], workspace.analyst["id"])
        else:
            db.assign_document("SUGGESTION-A", workspace.other["id"], workspace.admin["id"], workspace.token)
        return original(*args, **kwargs)
    async def scenario():
        async with browser() as client:
            await login(client)
            initial = await client.get("/documents/SUGGESTION-A")
            monkeypatch.setattr(db, "record_recommendation_view", change_then_track)
            response = await client.post("/documents/SUGGESTION-A/suggestions", data={"csrf_token": Page(initial.text).csrf()})
            assert response.status_code == (401 if change == "revoked" else 404)
            assert response.headers["content-type"].startswith("application/json")
            assert MARKER not in response.text and CANDIDATE_TEXT not in response.text
            assert "html" not in response.json() and presented() == []
            assert_unsubmitted()
    asyncio.run(scenario())


def test_suggestions_reference_has_an_explicit_nonmodal_region_beside_case_work(workspace):
    async def scenario():
        async with browser() as client:
            await login(client)
            response = await client.get("/documents/SUGGESTION-A")
            page = Page(response.text)
            by_id = {attrs["id"]: (tag, attrs) for tag, attrs in page.elements if attrs.get("id")}
            tag, panel = by_id["suggestions-panel"]
            assert tag == "aside" and "hidden" in panel
            assert panel["aria-labelledby"] == "suggestions-title"
            assert "aria-modal" not in panel and "inert" not in panel
            trigger = by_id["reveal-recommendation"][1]
            assert trigger["aria-expanded"] == "false" and trigger["aria-controls"] == "suggestions-panel"
            assert "aria-haspopup" not in trigger
            assert by_id["case-primary-work"][0] == "div"
            assert by_id["document-text"][0] == "pre" and by_id["assessment-form"][0] == "form"
            assert not any("inert" in attrs for _, attrs in page.elements)
            assert not any(tag == "dialog" and attrs.get("id", "").startswith("suggestions")
                           for tag, attrs in page.elements)
            assert MARKER not in response.text and presented() == []
            assert_unsubmitted()
    asyncio.run(scenario())


def test_explicit_no_javascript_fallback_renders_one_visible_reference_and_tracks_once(workspace):
    async def scenario():
        async with browser() as client:
            await login(client)
            for _ in range(2):
                response = await client.get("/documents/SUGGESTION-A?show_recommendation=1")
                assert response.status_code == 200
                page = Page(response.text)
                panels = [(tag, attrs) for tag, attrs in page.elements if attrs.get("id") == "suggestions-panel"]
                assert len(panels) == 1 and panels[0][0] == "aside" and "hidden" not in panels[0][1]
                trigger = next(attrs for _, attrs in page.elements if attrs.get("id") == "reveal-recommendation")
                assert trigger["aria-expanded"] == "true"
                assert MARKER in response.text and page.has_id("suggested-redactions-data")
                assert not page.has_id("legacy-suggestions")
                assert page.has_id("assessment-form") and page.has_id("document-text")
                assert not any("inert" in attrs for _, attrs in page.elements)
            assert len(presented()) == 1
            assert_unsubmitted()
    asyncio.run(scenario())
