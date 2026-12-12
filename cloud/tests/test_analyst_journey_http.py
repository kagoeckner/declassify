"""Analysts can follow the worklist, claim races and submission receipts safely."""
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from html.parser import HTMLParser
from types import SimpleNamespace
from urllib.parse import parse_qs, urlsplit
import asyncio
import json
import re

import httpx
import pytest

from app import db, main
from app.policy import evaluate_document
from app.settings import Settings

PASSWORD = "analyst-journey-test-password-2026"
RATIONALE = "The source and synthetic guidance support this recommendation for independent review."


class Page(HTMLParser):
    def __init__(self, source):
        super().__init__(convert_charrefs=True)
        self.elements = []
        self.feed(source)

    def handle_starttag(self, tag, attrs):
        self.elements.append((tag, dict(attrs)))

    def csrf(self):
        return next(a["value"] for tag, a in self.elements if tag == "input" and a.get("name") == "csrf_token")

    def href(self, element_id):
        return next(a["href"] for tag, a in self.elements if tag == "a" and a.get("id") == element_id)

    def back_href(self):
        return next(a["href"] for tag, a in self.elements if tag == "a" and "back-link" in a.get("class", "").split())


@pytest.fixture
def workspace(tmp_path, monkeypatch):
    settings = Settings(environment="cloud", demo_mode=False, secure_cookies=False,
                        database_path=tmp_path / "runtime" / "journey.db")
    monkeypatch.setattr(main, "settings", settings)
    monkeypatch.setattr(db, "settings", settings)
    db.init_database()
    admin = db.create_admin("journey-admin", PASSWORD)
    analyst = db.create_regular_user(admin["id"], "journey-analyst", PASSWORD)
    other = db.create_regular_user(admin["id"], "journey-other", PASSWORD)
    tokens = {person["id"]: db.create_session(person["id"])[0] for person in (admin, analyst, other)}
    year = datetime.now(UTC).year - 25
    for index, owner in enumerate((analyst, analyst, analyst, None, other), 1):
        record_id = f"JOURNEY-{index}"
        db.insert_document({"id": record_id, "title": "Journey record " + str(index),
                            "body": "SOURCE-MARKER-" + record_id,
                            "document_date": f"{year}-01-{index:02d}", "source_type": "synthetic", "synthetic": True})
        db.save_recommendation(record_id, evaluate_document(db.get_document(record_id)).to_dict())
        if owner:
            db.assign_document(record_id, owner["id"], admin["id"], tokens[admin["id"]])
    db.submit_policy_assessment("JOURNEY-3", analyst["id"], tokens[analyst["id"]], "human_review",
                                RATIONALE, "human_review", [], [])
    contexts = []
    render = main.TEMPLATES.TemplateResponse
    def capture(*args, **kwargs):
        response = render(*args, **kwargs)
        contexts.append(kwargs["context"])
        return response
    monkeypatch.setattr(main.TEMPLATES, "TemplateResponse", capture)
    return SimpleNamespace(admin=admin, analyst=analyst, other=other, tokens=tokens, contexts=contexts)


@asynccontextmanager
async def browser(username="journey-analyst"):
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app), base_url="http://testserver") as client:
        login = await client.get("/login")
        response = await client.post("/login", data={"username": username, "password": PASSWORD,
                                                     "csrf_token": Page(login.text).csrf()})
        assert response.status_code == 303
        yield client


def test_analyst_views_separate_pending_history_and_available_without_exposing_others(workspace):
    async def scenario():
        async with browser() as client:
            before = db.verify_audit_chain()
            for view, expected in (("pending", {"JOURNEY-1", "JOURNEY-2"}),
                                   ("history", {"JOURNEY-3"}), ("available", set())):
                response = await client.get("/", params={"view": view})
                assert response.status_code == 200
                context = workspace.contexts[-1]
                assert context["active_view"] == view
                assert {item["id"] for item in context["documents"]} == expected
                assert context["pending_case_count"] == 2 and context["history_case_count"] == 1
                assert context["claimable_count"] == 1
                assert "JOURNEY-5" not in response.text
                assert {item["id"] for item in context["claimable_documents"]} == {"JOURNEY-4"}
                if view == "available":
                    assert context["filtered_result_count"] == 1
                    assert "SOURCE-MARKER-JOURNEY-4" not in response.text
            assert db.verify_audit_chain() == before
            await client.get("/")
            assert workspace.contexts[-1]["active_view"] == "pending"
            await client.get("/", params={"status": "awaiting_reviewer"})
            assert workspace.contexts[-1]["active_view"] == "history"
    asyncio.run(scenario())


def test_tabs_keep_search_but_clear_incompatible_status_and_untrusted_view(workspace):
    async def scenario():
        async with browser() as client:
            await client.get("/", params={"q": "Journey", "status": "awaiting_reviewer", "view": "https://invalid.example/"})
            context = workspace.contexts[-1]
            assert context["active_view"] == "history"
            for link in context["analyst_view_links"]:
                parsed = urlsplit(link["url"])
                assert not parsed.netloc and parsed.path == "/"
                query = parse_qs(parsed.query)
                assert query == {"q": ["Journey"], "view": [link["value"]]}
                assert link["count"] in {1, 2}
    asyncio.run(scenario())


def test_preview_start_keeps_selection_context_and_claims_exact_case(workspace):
    async def scenario():
        async with browser() as client:
            query = "Journey & ?next=https://invalid.example"
            response = await client.get("/documents/JOURNEY-4/preview", params={"q": query, "status": "new", "view": "available"})
            result = await client.post("/documents/JOURNEY-4/claim", data={"csrf_token": Page(response.text).csrf(),
                                       "q": query, "status": "new", "view": "available", "intent": "start", "from_preview": "1"})
            target = urlsplit(result.headers["location"])
            assert result.status_code == 303 and target.path == "/documents/JOURNEY-4" and not target.netloc
            assert parse_qs(target.query) == {"q": [query], "status": ["new"], "view": ["available"]}
            assert db.get_document("JOURNEY-4")["assigned_to"] == workspace.analyst["id"]
            opened = await client.get(result.headers["location"])
            back = urlsplit(Page(opened.text).back_href())
            assert parse_qs(back.query)["view"] == ["available"] and back.fragment == "unassigned-cases"
    asyncio.run(scenario())


def test_stale_inline_claim_returns_localized_recovery_without_source_or_reassignment(workspace):
    async def scenario():
        async with browser() as client:
            page = await client.get("/", params={"view": "available"})
            db.claim_document("JOURNEY-4", workspace.other["id"], workspace.tokens[workspace.other["id"]])
            before = db.verify_audit_chain()
            response = await client.post("/documents/JOURNEY-4/claim", data={"csrf_token": Page(page.text).csrf(),
                                         "q": "Journey", "view": "available", "intent": "queue"})
            assert response.status_code in {404, 409}
            assert "text/html" in response.headers["content-type"]
            assert "Another analyst may have claimed it" in response.text
            assert "SOURCE-MARKER-JOURNEY-4" not in response.text
            recovery = urlsplit(Page(response.text).href("preview-back"))
            assert recovery.path == "/" and parse_qs(recovery.query) == {"q": ["Journey"], "view": ["available"]}
            assert db.get_document("JOURNEY-4")["assigned_to"] == workspace.other["id"]
            assert db.verify_audit_chain() == before
    asyncio.run(scenario())


def test_successful_submit_confirms_previous_case_while_opening_next_pending(workspace):
    async def scenario():
        async with browser() as client:
            opened = await client.get("/documents/JOURNEY-1", params={"q": "Journey", "view": "pending"})
            response = await client.post("/documents/JOURNEY-1/assessment", data={"csrf_token": Page(opened.text).csrf(),
                                         "assessment": "human_review", "rationale": RATIONALE,
                                         "q": "Journey", "view": "pending"})
            target = urlsplit(response.headers["location"])
            assert response.status_code == 303 and target.path == "/documents/JOURNEY-2"
            assert parse_qs(target.query) == {"q": ["Journey"], "view": ["pending"], "submitted": ["JOURNEY-1"]}
            await client.get(response.headers["location"])
            confirmation = workspace.contexts[-1]["submitted_confirmation"]
            assert confirmation["id"] == "JOURNEY-1" and confirmation["label"] == "Insufficient information"
            assert parse_qs(urlsplit(confirmation["url"]).query) == {"view": ["history"]}
            await client.get("/?view=history&submitted=JOURNEY-1")
            assert {item["id"] for item in workspace.contexts[-1]["documents"]} == {"JOURNEY-1", "JOURNEY-3"}
    asyncio.run(scenario())


@pytest.mark.parametrize("submitted", ["JOURNEY-2", "JOURNEY-5", "missing", "//invalid.example/"])
def test_receipt_is_derived_only_from_a_real_owned_accessible_assessment(workspace, submitted):
    async def scenario():
        async with browser() as client:
            response = await client.get("/documents/JOURNEY-1", params={"submitted": submitted})
            assert response.status_code == 200
            assert workspace.contexts[-1]["submitted_confirmation"] is None
    asyncio.run(scenario())


def test_admin_list_keeps_full_case_scope_without_analyst_tabs(workspace):
    async def scenario():
        async with browser("journey-admin") as client:
            response = await client.get("/", params={"view": "available"})
            assert response.status_code == 200
            context = workspace.contexts[-1]
            assert context["active_view"] == "" and context["analyst_view_links"] == []
            assert len(context["documents"]) == 5
    asyncio.run(scenario())


def test_preflight_refreshes_only_a_live_authorized_workspace_without_exposing_source(workspace):
    async def scenario():
        async with browser() as client:
            before = db.verify_audit_chain()
            for record_id, can_submit in (("JOURNEY-1", True), ("JOURNEY-3", False)):
                response = await client.get(f"/documents/{record_id}/review-session", headers={"Accept": "application/json"})
                assert response.status_code == 200
                assert response.json() == {"csrf_token": db.get_session_user(client.cookies["aegis_session"])[1],
                                           "user_id": workspace.analyst["id"], "can_submit": can_submit}
                assert response.headers["cache-control"] == "no-store"
                assert "SOURCE-MARKER" not in response.text and RATIONALE not in response.text
            assert db.verify_audit_chain() == before
    asyncio.run(scenario())


@pytest.mark.parametrize("record_id", ["JOURNEY-4", "JOURNEY-5", "MISSING"])
def test_preflight_cannot_release_csrf_or_record_content_for_unavailable_cases(workspace, record_id):
    async def scenario():
        async with browser() as client:
            response = await client.get(f"/documents/{record_id}/review-session", headers={"Accept": "application/json"})
            assert response.status_code == 404
            assert "csrf_token" not in response.text and "SOURCE-MARKER" not in response.text
    asyncio.run(scenario())


def test_expired_workspace_can_reauthenticate_without_weakening_submit_csrf(workspace):
    async def scenario():
        async with browser() as client:
            initial = await client.get("/documents/JOURNEY-1/review-session")
            old_csrf = initial.json()["csrf_token"]
            db.delete_session(client.cookies["aegis_session"])
            expired = await client.get("/documents/JOURNEY-1/review-session")
            assert expired.status_code == 401 and "csrf_token" not in expired.text
            login = await client.get("/login")
            assert (await client.post("/login", data={"username": "journey-analyst", "password": PASSWORD,
                    "csrf_token": Page(login.text).csrf()})).status_code == 303
            refreshed = await client.get("/documents/JOURNEY-1/review-session")
            assert refreshed.json()["user_id"] == workspace.analyst["id"]
            assert refreshed.json()["csrf_token"] != old_csrf
            invalid = await client.post("/documents/JOURNEY-1/assessment", data={"assessment": "human_review",
                                       "rationale": RATIONALE, "csrf_token": old_csrf})
            assert invalid.status_code == 403 and db.get_latest_assessment("JOURNEY-1") is None
            valid = await client.post("/documents/JOURNEY-1/assessment", data={"assessment": "human_review",
                                     "rationale": RATIONALE, "csrf_token": refreshed.json()["csrf_token"]})
            assert valid.status_code == 303 and db.get_latest_assessment("JOURNEY-1")
    asyncio.run(scenario())


@pytest.mark.parametrize("raw, expected", [("2026-12-10T03:00:00+00:00", "2026-12-10 03:00:00 UTC"),
                                          ("2026-12-09T22:00:00-05:00", "2026-12-10 03:00:00 UTC"),
                                          ("broken", "Time unavailable")])
def test_readable_timestamp_labels_have_an_explicit_accurate_timezone(raw, expected):
    assert main._utc_timestamp(raw) == expected


def test_case_navigation_distinguishes_pending_work_from_assigned_history(workspace):
    with db.connection() as conn:
        row = conn.execute("SELECT metadata_json FROM documents WHERE id='JOURNEY-2'").fetchone()
        metadata = {**json.loads(row[0]), "archived_training_edition": True, "corpus_active": False}
        conn.execute("UPDATE documents SET metadata_json=?, status='archived_training' WHERE id='JOURNEY-2'",
                     (db.canonical_json(metadata),))
    async def scenario():
        async with browser() as client:
            for filters in ({}, {"view": "history", "q": "No matching title"}):
                response = await client.get("/documents/JOURNEY-1", params=filters)
                assert response.status_code == 200
                context = workspace.contexts[-1]
                assert context["assigned_case_count"] == 3
                assert context["pending_case_count"] == 1 and context["history_case_count"] == 2
                assert "1 document awaiting your recommendation" in response.text
                assert "2 in Document history" in response.text
                assert "SOURCE-MARKER-JOURNEY-5" not in response.text
    asyncio.run(scenario())


@pytest.mark.parametrize("username", ["journey-analyst", "journey-admin"])
def test_archived_case_has_active_work_recovery_without_dead_question_instructions(workspace, username):
    with db.connection() as conn:
        row = conn.execute("SELECT metadata_json FROM documents WHERE id='JOURNEY-2'").fetchone()
        metadata = {**json.loads(row[0]), "archived_training_edition": True, "corpus_active": False}
        conn.execute("UPDATE documents SET metadata_json=?, status='archived_training' WHERE id='JOURNEY-2'",
                     (db.canonical_json(metadata),))
    before = db.get_document("JOURNEY-2")
    async def scenario():
        async with browser(username) as client:
            audit = db.verify_audit_chain()
            response = await client.get("/documents/JOURNEY-2")
            assert response.status_code == 200 and "SOURCE-MARKER-JOURNEY-2" in response.text
            support = re.search(r'<p class="case-support-help">(.*?)</p>', response.text, re.S).group(1)
            assert "Ask about this record" not in support
            assert "active document inventory" in support
            if username == "journey-admin":
                assert 'id="review-ask-link"' not in response.text
                assert 'id="document-chat-panel"' not in response.text
                assert '/static/chat.js' not in response.text
            else:
                assert any(tag == "a" and attrs.get("href") == "/?view=available#unassigned-cases"
                           for tag, attrs in Page(response.text).elements)
                assert 'id="review-ask-link"' in response.text
                chat = next(attrs for _, attrs in Page(response.text).elements if attrs.get("id") == "document-chat-panel")
                assert chat["data-chat-url"] == "/api/chat" and chat["data-scope"] == "workspace"
                assert chat["data-document-id"] == ""  # Archived source is never silently supplied to workspace help.
            assert 'id="assessment-form"' not in response.text
            assert db.verify_audit_chain() == audit
    asyncio.run(scenario())
    assert db.get_document("JOURNEY-2") == before
