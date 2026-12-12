"""Unassigned case previews never reserve work or bypass assignment controls."""

from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from html.parser import HTMLParser
from types import SimpleNamespace
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest

from app import db, main
from app.policy import evaluate_document
from app.settings import Settings


PASSWORD = "case-preview-http-test-password-2026"
SOURCE = 'PREVIEW-SOURCE-MARKER <script>sourceMarker()</script>\nOmega Ω and 😀 are classroom text.'
HIDDEN_RECOMMENDATION = "UNREVEALED-PREVIEW-RECOMMENDATION-MARKER"


class Page(HTMLParser):
    def __init__(self, value):
        super().__init__(convert_charrefs=True)
        self.elements = []
        self.forms = []
        self.text = []
        self.current_form = None
        self.feed(value)

    def handle_starttag(self, tag, attributes):
        attrs = dict(attributes)
        self.elements.append((tag, attrs))
        if tag == "form":
            self.current_form = {"attrs": attrs, "fields": []}
            self.forms.append(self.current_form)
        elif tag == "input" and self.current_form is not None:
            self.current_form["fields"].append(attrs)

    def handle_endtag(self, tag):
        if tag == "form":
            self.current_form = None

    def handle_data(self, value):
        self.text.append(value)

    def csrf(self):
        return next(attrs["value"] for tag, attrs in self.elements
                    if tag == "input" and attrs.get("name") == "csrf_token")

    def has_id(self, element_id):
        return any(attrs.get("id") == element_id for _, attrs in self.elements)

    def links(self):
        return [attrs.get("href", "") for tag, attrs in self.elements if tag == "a"]


@pytest.fixture
def workspace(tmp_path, monkeypatch):
    config = Settings(environment="cloud", demo_mode=False, secure_cookies=False,
                      database_path=tmp_path / "runtime" / "case-preview.db")
    monkeypatch.setattr(db, "settings", config)
    monkeypatch.setattr(main, "settings", config)
    db.init_database()
    admin = db.create_admin("preview-admin", PASSWORD)
    alpha = db.create_regular_user(admin["id"], "preview-alpha", PASSWORD)
    beta = db.create_regular_user(admin["id"], "preview-beta", PASSWORD)
    admin_token = db.create_session(admin["id"])[0]
    year = datetime.now(UTC).year - 25
    for document_id, day, body in (("PREVIEW-OLDER", 1, "OLDER ASSIGNED SOURCE"),
                                   ("PREVIEW-TARGET", 2, SOURCE),
                                   ("PREVIEW-SECOND", 3, "SECOND UNASSIGNED SOURCE"),
                                   ("PREVIEW-PRIVATE", 4, "OTHER ANALYST PRIVATE SOURCE")):
        db.insert_document({"id": document_id, "title": "Classroom " + document_id,
                            "body": body, "document_date": f"{year}-01-{day:02d}",
                            "source_type": "synthetic", "synthetic": True})
        result = evaluate_document(db.get_document(document_id)).to_dict()
        result["rationale"] = HIDDEN_RECOMMENDATION
        db.save_recommendation(document_id, result)
    db.assign_document("PREVIEW-OLDER", alpha["id"], admin["id"], admin_token)
    db.assign_document("PREVIEW-PRIVATE", beta["id"], admin["id"], admin_token)
    return SimpleNamespace(config=config, admin=admin, alpha=alpha, beta=beta, admin_token=admin_token)


@asynccontextmanager
async def browser():
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app),
                                 base_url="http://testserver", follow_redirects=False) as client:
        yield client


async def login(client, username="preview-alpha"):
    page = await client.get("/login")
    response = await client.post("/login", data={"username": username, "password": PASSWORD,
                                                 "csrf_token": Page(page.text).csrf()})
    assert response.status_code == 303


def claims():
    return [event for event in db.list_audit_events(limit=1000) if event["event_type"] == "CASE_CLAIMED"]


def assert_unclaimed(workspace):
    record = db.get_document("PREVIEW-TARGET")
    assert record["assigned_to"] is None and record["status"] == "new"
    assert db.get_latest_assessment("PREVIEW-TARGET") is None
    assert db.get_latest_decision("PREVIEW-TARGET") is None
    assert not db.recommendation_was_presented("PREVIEW-TARGET", workspace.alpha["id"])
    assert not db.recommendation_was_presented("PREVIEW-TARGET", workspace.beta["id"])
    assert claims() == []


def test_unassigned_preview_is_escaped_and_has_no_reservation_or_recommendation_presentation(workspace):
    async def scenario():
        async with browser() as client:
            await login(client)
            queue = await client.get("/?view=available")
            assert "PREVIEW-SOURCE-MARKER" not in queue.text
            assert "/documents/PREVIEW-TARGET/preview?view=available" in Page(queue.text).links()
            for path in ("/documents/PREVIEW-TARGET", "/documents/PREVIEW-TARGET/ask"):
                assert (await client.get(path)).status_code == 404
            original = db.get_document("PREVIEW-TARGET")
            before = db.verify_audit_chain()["events"]
            response = await client.get("/documents/PREVIEW-TARGET/preview?show_recommendation=1")
            assert response.status_code == 200 and response.headers["content-type"].startswith("text/html")
            page = Page(response.text)
            assert page.has_id("preview-record-text") and SOURCE in "".join(page.text)
            assert "&lt;script&gt;sourceMarker()&lt;/script&gt;" in response.text
            assert not any(tag == "script" and not attrs.get("src") for tag, attrs in page.elements)
            assert HIDDEN_RECOMMENDATION not in response.text and not page.has_id("assessment-form")
            assert not page.has_id("add-redaction") and not page.has_id("reveal-recommendation")
            assert not any(link == "/documents/PREVIEW-TARGET/ask" for link in page.links())
            assert response.headers["x-frame-options"] == "DENY"
            assert db.get_document("PREVIEW-TARGET") == original
            added_events = [event for event in db.list_audit_events(limit=1000) if event["sequence"] > before]
            assert len(added_events) == 1 and added_events[0]["event_type"] == "CASE_PREVIEWED"
            assert added_events[0]["details"] == {"assignment_changed": False}
            assert SOURCE not in str(added_events)
            assert_unclaimed(workspace)
    asyncio.run(scenario())


def test_preview_and_claim_forms_preserve_local_filter_navigation(workspace):
    query = "Classroom & source?#next=https://example.invalid"
    async def scenario():
        async with browser() as client:
            await login(client)
            queue = await client.get("/", params={"q": "Classroom", "status": "new", "view": "available"})
            preview_link = next(link for link in Page(queue.text).links()
                                if urlsplit(link).path == "/documents/PREVIEW-TARGET/preview")
            assert parse_qs(urlsplit(preview_link).query) == {"q": ["Classroom"], "status": ["new"], "view": ["available"]}
            preview = await client.get("/documents/PREVIEW-TARGET/preview", params={"q": query, "status": "new"})
            page = Page(preview.text)
            back = next(attrs["href"] for tag, attrs in page.elements if tag == "a" and attrs.get("id") == "preview-back")
            parsed = urlsplit(back)
            assert parsed.path == "/" and not parsed.scheme and not parsed.netloc and parsed.fragment == "unassigned-cases"
            assert parse_qs(parsed.query) == {"q": [query], "status": ["new"], "view": ["available"]}
            forms = [form for form in page.forms if form["attrs"].get("action") == "/documents/PREVIEW-TARGET/claim"]
            assert len(forms) == 2
            values = [{field.get("name"): field.get("value") for field in form["fields"]} for form in forms]
            assert {item["intent"] for item in values} == {"queue", "start"}
            assert all(item["q"] == query and item["status"] == "new" and item["from_preview"] == "1" and item["csrf_token"]
                       for item in values)
            assert all(form["attrs"].get("method", "").lower() == "post" for form in forms)
            assert_unclaimed(workspace)
    asyncio.run(scenario())


def test_start_claim_opens_this_case_before_an_older_assignment_and_is_idempotent(workspace):
    async def scenario():
        async with browser() as client:
            await login(client)
            preview = await client.get("/documents/PREVIEW-TARGET/preview")
            token = Page(preview.text).csrf()
            response = await client.post("/documents/PREVIEW-TARGET/claim", data={
                "csrf_token": token, "intent": "start", "from_preview": "1"})
            assert response.status_code == 303 and response.headers["location"] == "/documents/PREVIEW-TARGET?view=available"
            assert db.get_document("PREVIEW-TARGET")["assigned_to"] == workspace.alpha["id"]
            assert db.get_document("PREVIEW-OLDER")["assigned_to"] == workspace.alpha["id"]
            assert db.get_document("PREVIEW-SECOND")["assigned_to"] is None
            assert len(claims()) == 1
            before = db.verify_audit_chain()
            repeat = await client.post("/documents/PREVIEW-TARGET/claim", data={"csrf_token": token, "intent": "start"})
            assert repeat.status_code == 303 and repeat.headers["location"] == "/documents/PREVIEW-TARGET?view=available"
            already_owned = await client.get("/documents/PREVIEW-TARGET/preview")
            assert already_owned.status_code == 303 and already_owned.headers["location"] == "/documents/PREVIEW-TARGET?view=available"
            assert db.verify_audit_chain() == before and len(claims()) == 1
            assert not db.recommendation_was_presented("PREVIEW-TARGET", workspace.alpha["id"])
            opened = await client.get(response.headers["location"])
            assert opened.status_code == 200 and "PREVIEW-SOURCE-MARKER" in opened.text
    asyncio.run(scenario())


def test_omitted_claim_intent_keeps_the_queue_building_redirect(workspace):
    async def scenario():
        async with browser() as client:
            await login(client)
            preview = await client.get("/documents/PREVIEW-TARGET/preview")
            response = await client.post("/documents/PREVIEW-TARGET/claim", data={
                "csrf_token": Page(preview.text).csrf(), "q": "Classroom & records", "status": "new", "from_preview": "1"})
            assert response.status_code == 303
            location = urlsplit(response.headers["location"])
            assert location.path == "/" and location.fragment == "unassigned-cases"
            assert parse_qs(location.query) == {"queue": ["added"], "case": ["PREVIEW-TARGET"],
                                               "q": ["Classroom & records"], "status": ["new"], "view": ["available"]}
            assert len(claims()) == 1
    asyncio.run(scenario())


def test_two_previews_do_not_reserve_and_losing_claim_never_redisplays_source(workspace):
    async def scenario():
        async with browser() as alpha, browser() as beta:
            await login(alpha)
            await login(beta, "preview-beta")
            first = await alpha.get("/documents/PREVIEW-TARGET/preview")
            second = await beta.get("/documents/PREVIEW-TARGET/preview")
            assert first.status_code == second.status_code == 200
            assert "PREVIEW-SOURCE-MARKER" in first.text and "PREVIEW-SOURCE-MARKER" in second.text
            assert_unclaimed(workspace)
            won = await alpha.post("/documents/PREVIEW-TARGET/claim", data={
                "csrf_token": Page(first.text).csrf(), "intent": "start", "from_preview": "1"})
            assert won.status_code == 303
            lost = await beta.post("/documents/PREVIEW-TARGET/claim", data={
                "csrf_token": Page(second.text).csrf(), "intent": "start", "from_preview": "1", "q": "Classroom", "status": "new"})
            assert lost.status_code == 409 and lost.headers["content-type"].startswith("text/html")
            page = Page(lost.text)
            assert page.has_id("preview-unavailable") and not page.has_id("preview-record-text")
            assert "PREVIEW-SOURCE-MARKER" not in lost.text and HIDDEN_RECOMMENDATION not in lost.text
            assert not page.has_id("case-preview-claim") and not page.has_id("case-preview-start")
            back = next(attrs["href"] for tag, attrs in page.elements if tag == "a" and attrs.get("id") == "preview-back")
            assert parse_qs(urlsplit(back).query) == {"q": ["Classroom"], "status": ["new"], "view": ["available"]}
            assert urlsplit(back).fragment == "unassigned-cases"
            assert (await beta.get("/documents/PREVIEW-TARGET/preview")).status_code == 404
            assert (await beta.get("/documents/PREVIEW-TARGET")).status_code == 404
            default_loser = await beta.post("/documents/PREVIEW-TARGET/claim", data={"csrf_token": Page(second.text).csrf()})
            assert default_loser.status_code == 404
            assert db.get_document("PREVIEW-TARGET")["assigned_to"] == workspace.alpha["id"] and len(claims()) == 1
    asyncio.run(scenario())


@pytest.mark.parametrize("state", ["assigned_other", "not_new", "assessment_history", "decision_history", "timestamp", "invalid_day", "future_date", "missing"])
def test_preview_requires_current_unassigned_new_strict_date_without_history(workspace, state):
    year = datetime.now(UTC).year - 25
    with db.connection() as conn:
        if state == "assigned_other":
            conn.execute("UPDATE documents SET assigned_to=? WHERE id='PREVIEW-TARGET'", (workspace.beta["id"],))
        elif state == "not_new":
            conn.execute("UPDATE documents SET status='awaiting_reviewer' WHERE id='PREVIEW-TARGET'")
        elif state == "assessment_history":
            conn.execute("INSERT INTO assessments (document_id,user_id,assessment,rationale,created_at) VALUES (?,?,?,?,?)",
                         ("PREVIEW-TARGET", workspace.alpha["id"], "human_review", "Synthetic prior assessment.", db.utc_now()))
        elif state == "decision_history":
            conn.execute("INSERT INTO decisions (document_id,user_id,action,rationale,disposition,created_at) VALUES (?,?,?,?,?,?)",
                         ("PREVIEW-TARGET", workspace.alpha["id"], "human_review", "Synthetic prior decision.", "final_candidate", db.utc_now()))
        elif state in {"timestamp", "invalid_day", "future_date"}:
            value = f"{year}-01-02T12:00:00" if state == "timestamp" else f"{year}-02-30" if state == "invalid_day" else f"{datetime.now(UTC).year + 1}-01-02"
            conn.execute("UPDATE documents SET document_date=? WHERE id='PREVIEW-TARGET'", (value,))
    async def scenario():
        async with browser() as client:
            await login(client)
            document_id = "MISSING" if state == "missing" else "PREVIEW-TARGET"
            before = db.verify_audit_chain()
            response = await client.get(f"/documents/{document_id}/preview", headers={"Accept": "text/html"})
            assert response.status_code == 404 and "PREVIEW-SOURCE-MARKER" not in response.text
            assert not Page(response.text).has_id("case-preview-start")
            assert db.verify_audit_chain() == before and claims() == []
    asyncio.run(scenario())


@pytest.mark.parametrize("role", ["admin", "supervisor"])
def test_unassigned_preview_and_claim_actions_are_analyst_only(workspace, role):
    if role == "supervisor":
        actor = db.create_regular_user(workspace.admin["id"], "preview-supervisor", PASSWORD)
        with db.connection() as conn:
            conn.execute("UPDATE users SET role='supervisor' WHERE id=?", (actor["id"],))
    async def scenario():
        async with browser() as client:
            await login(client, "preview-admin" if role == "admin" else "preview-supervisor")
            queue = await client.get("/")
            denied = await client.get("/documents/PREVIEW-TARGET/preview")
            assert denied.status_code == 403 and "PREVIEW-SOURCE-MARKER" not in denied.text
            response = await client.post("/documents/PREVIEW-TARGET/claim", data={
                "csrf_token": Page(queue.text).csrf(), "intent": "start", "from_preview": "1"})
            assert response.status_code == 303 and response.headers["location"] == "/login"
            assert_unclaimed(workspace)
    asyncio.run(scenario())


@pytest.mark.parametrize("kind", ["anonymous", "missing_csrf", "bad_csrf", "revoked_session"])
def test_preview_claim_keeps_session_and_csrf_protection(workspace, kind):
    async def scenario():
        async with browser() as client:
            data = {"intent": "start", "from_preview": "1"}
            if kind != "anonymous":
                await login(client)
                preview = await client.get("/documents/PREVIEW-TARGET/preview")
                data["csrf_token"] = Page(preview.text).csrf()
                if kind == "missing_csrf":
                    data.pop("csrf_token")
                elif kind == "bad_csrf":
                    data["csrf_token"] = "incorrect"
                else:
                    db.delete_session(client.cookies.get("aegis_session"))
            else:
                preview = await client.get("/documents/PREVIEW-TARGET/preview")
                assert preview.status_code == 303 and preview.headers["location"] == "/login"
            response = await client.post("/documents/PREVIEW-TARGET/claim", data=data)
            if kind in {"anonymous", "revoked_session"}:
                assert response.status_code == 303 and response.headers["location"] == "/login"
                denied = await client.get("/documents/PREVIEW-TARGET/preview")
                assert denied.status_code == 303 and denied.headers["location"] == "/login"
            else:
                assert response.status_code == 403
            assert "PREVIEW-SOURCE-MARKER" not in response.text
            assert_unclaimed(workspace)
    asyncio.run(scenario())


@pytest.mark.parametrize("operation", ["preview", "claim"])
def test_fresh_db_authorization_blocks_revocation_between_route_auth_and_operation(workspace, monkeypatch, operation):
    original = db.get_case_preview if operation == "preview" else db.claim_document
    def revoke_then_operate(*args, **kwargs):
        db.deactivate_regular_user(workspace.admin["id"], workspace.alpha["id"])
        return original(*args, **kwargs)
    async def scenario():
        async with browser() as client:
            await login(client)
            queue = await client.get("/")
            monkeypatch.setattr(db, "get_case_preview" if operation == "preview" else "claim_document", revoke_then_operate)
            if operation == "preview":
                response = await client.get("/documents/PREVIEW-TARGET/preview")
            else:
                response = await client.post("/documents/PREVIEW-TARGET/claim", data={
                    "csrf_token": Page(queue.text).csrf(), "intent": "start", "from_preview": "1"})
            assert response.status_code == 303 and response.headers["location"] == "/login"
            assert "PREVIEW-SOURCE-MARKER" not in response.text
            assert_unclaimed(workspace)
    asyncio.run(scenario())


def test_unknown_claim_intent_cannot_reserve_or_expose_a_case(workspace):
    async def scenario():
        async with browser() as client:
            await login(client)
            queue = await client.get("/")
            before = db.verify_audit_chain()
            response = await client.post("/documents/PREVIEW-TARGET/claim", data={
                "csrf_token": Page(queue.text).csrf(), "intent": "https://example.invalid/start", "from_preview": "1"})
            assert response.status_code == 400 and response.headers["content-type"].startswith("text/html")
            assert "PREVIEW-SOURCE-MARKER" not in response.text and Page(response.text).has_id("preview-unavailable")
            assert db.verify_audit_chain() == before
            assert_unclaimed(workspace)
    asyncio.run(scenario())
