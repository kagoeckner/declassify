"""Integration failures found while reviewing the analyst and administrator flows."""

from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from html.parser import HTMLParser
import json
from types import SimpleNamespace
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest

from app import db, main
from app.policy import evaluate_document
from app.settings import Settings


PASSWORD = "usability-review-test-password-2026"
SOURCE = "😀 Header\nSynthetic contact information for review.\nEnd of the training record."
RATIONALE = "The record and applicable guidance support this synthetic analyst recommendation."
SPAN = {"start": SOURCE.index("contact"), "end": SOURCE.index("contact") + len("contact"),
        "reason": 'Consult the <authority> & "reason" before deciding.'}


class Page(HTMLParser):
    def __init__(self, value):
        super().__init__(convert_charrefs=True)
        self.elements = []
        self.text = []
        self.textareas = {}
        self._textarea = None
        self.feed(value)

    def handle_starttag(self, tag, attributes):
        attrs = dict(attributes)
        self.elements.append((tag, attrs))
        if tag == "textarea":
            self._textarea = attrs.get("name")
            if self._textarea:
                self.textareas[self._textarea] = ""

    def handle_endtag(self, tag):
        if tag == "textarea":
            self._textarea = None

    def handle_data(self, value):
        self.text.append(value)
        if self._textarea:
            self.textareas[self._textarea] += value

    def value(self, name):
        return next(attrs.get("value", "") for tag, attrs in self.elements
                    if tag == "input" and attrs.get("name") == name)

    def checked(self, name):
        return {attrs.get("value") for tag, attrs in self.elements
                if tag == "input" and attrs.get("name") == name and "checked" in attrs}

    def has_id(self, element_id):
        return any(attrs.get("id") == element_id for _, attrs in self.elements)

    def visible_text(self):
        return " ".join(" ".join(self.text).split())


@pytest.fixture
def workspace(tmp_path, monkeypatch):
    config = Settings(environment="cloud", demo_mode=False, secure_cookies=False,
                      database_path=tmp_path / "runtime" / "usability-review.db")
    monkeypatch.setattr(db, "settings", config)
    monkeypatch.setattr(main, "settings", config)
    db.init_database()
    admin = db.create_admin("usability-admin", PASSWORD)
    analyst = db.create_regular_user(admin["id"], "usability-analyst", PASSWORD)
    token = db.create_session(admin["id"])[0]
    db.insert_document({"id": "USABILITY-VALID", "title": "Openable synthetic training record", "body": SOURCE,
                        "document_date": f"{datetime.now(UTC).year - 25}-01-01",
                        "originating_agency": "AGENCY-TARGET",
                        "classification": "SECRET", "permanent_historical_value": True,
                        "source_type": "synthetic", "synthetic": True})
    db.save_recommendation("USABILITY-VALID", evaluate_document(db.get_document("USABILITY-VALID")).to_dict())
    db.assign_document("USABILITY-VALID", analyst["id"], admin["id"], token)
    return SimpleNamespace(admin=admin, analyst=analyst, token=token)


@asynccontextmanager
async def browser():
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app, raise_app_exceptions=False),
                                 base_url="http://testserver", follow_redirects=False) as client:
        yield client


async def login(client, username="usability-analyst"):
    initial = await client.get("/login")
    response = await client.post("/login", data={"username": username, "password": PASSWORD,
                                                 "csrf_token": Page(initial.text).value("csrf_token")})
    assert response.status_code == 303


@pytest.mark.parametrize("bad_date", ["01-01T12:30:00", "02-30"])
@pytest.mark.parametrize("username", ["usability-admin", "usability-analyst"])
def test_queue_omits_unopenable_legacy_dates_and_counts_only_openable_work(workspace, bad_date, username):
    db.insert_document({"id": "USABILITY-BAD-DATE", "title": "Unopenable legacy date record", "body": "PRIVATE LEGACY SOURCE",
                        "document_date": f"{datetime.now(UTC).year - 25}-{bad_date}"})
    # Simulate an invalid assignment retained from an earlier application version.
    # The current assignment boundary correctly rejects this intake.
    with db.connection() as conn:
        conn.execute("UPDATE documents SET assigned_to=? WHERE id='USABILITY-BAD-DATE'", (workspace.analyst["id"],))
    async def scenario():
        async with browser() as client:
            await login(client, username)
            before = db.verify_audit_chain()
            response = await client.get("/")
            assert response.status_code == 200
            text = Page(response.text).visible_text()
            assert "Openable synthetic training record" in text
            assert "USABILITY-BAD-DATE" not in text and "Unopenable legacy date record" not in text
            if username == "usability-analyst":
                assert "1 document in To review" in text and "1 pending assignment" in text
                assert "Start queue · 1 pending" in text
            else:
                assert "1 Total documents" in text and "1 Unreviewed" in text
            assert db.verify_audit_chain() == before
            assert db.get_document("USABILITY-BAD-DATE")["assigned_to"] == workspace.analyst["id"]
    asyncio.run(scenario())


def test_without_redactions_rejects_preserved_candidates_before_writing_and_can_be_corrected(workspace):
    async def scenario():
        async with browser() as client:
            await login(client)
            initial = await client.get("/documents/USABILITY-VALID")
            token = Page(initial.text).value("csrf_token")
            before = db.verify_audit_chain()
            response = await client.post("/documents/USABILITY-VALID/assessment", data={
                "assessment": "declassify_without_redactions", "rationale": RATIONALE,
                "redactions_json": json.dumps([SPAN]), "csrf_token": token})
            assert response.status_code == 400
            page = Page(response.text)
            assert page.has_id("assessment-form") and page.has_id("redaction-error")
            assert page.checked("assessment") == {"declassify_without_redactions"}
            assert page.textareas["rationale"] == RATIONALE
            assert json.loads(page.value("redactions_json")) == [SPAN]
            assert "candidate blackouts" in page.visible_text()
            assert "<authority>" not in response.text
            assert db.get_latest_assessment("USABILITY-VALID") is None
            assert db.get_latest_decision("USABILITY-VALID") is None
            assert db.get_document("USABILITY-VALID")["status"] == "new"
            assert db.verify_audit_chain() == before
            corrected = await client.post("/documents/USABILITY-VALID/assessment", data={
                "assessment": "declassify_without_redactions", "rationale": RATIONALE,
                "redactions_json": "[]", "csrf_token": page.value("csrf_token")})
            assert corrected.status_code == 303 and corrected.headers["location"] != "/login"
            decision = db.get_latest_decision("USABILITY-VALID")
            assert decision["action"] == "declassify_candidate" and decision["redactions"] == []
    asyncio.run(scenario())


@pytest.mark.parametrize("assessment", ["declassify_with_redactions", "human_review"])
def test_candidate_annotations_remain_allowed_for_other_dispositions(workspace, assessment):
    async def scenario():
        async with browser() as client:
            await login(client)
            initial = await client.get("/documents/USABILITY-VALID")
            response = await client.post("/documents/USABILITY-VALID/assessment", data={
                "assessment": assessment, "rationale": RATIONALE,
                "redactions_json": json.dumps([SPAN]), "csrf_token": Page(initial.text).value("csrf_token")})
            assert response.status_code == 303 and response.headers["location"] != "/login"
            assert db.get_latest_assessment("USABILITY-VALID")["assessment"] == assessment
            assert db.get_latest_decision("USABILITY-VALID")["redactions"] == [SPAN]
    asyncio.run(scenario())


@pytest.mark.parametrize("changes", [{"username": "u" * 65}, {"password": "SECRET" * 43}])
def test_forced_login_lengths_return_fresh_usable_html_without_password(workspace, changes):
    async def scenario():
        async with browser() as client:
            initial = await client.get("/login")
            page = Page(initial.text)
            fields = {attrs.get("name"): attrs for tag, attrs in page.elements if tag == "input"}
            assert fields["username"].get("maxlength") == "64"
            assert fields["password"].get("maxlength") == "256"
            old_token = page.value("csrf_token")
            response = await client.post("/login", data={
                "username": "usability-analyst", "password": PASSWORD, "csrf_token": old_token, **changes})
            assert response.status_code == 400 and response.headers["content-type"].startswith("text/html")
            fresh = Page(response.text)
            assert fresh.value("csrf_token") == client.cookies.get("aegis_login_csrf") != old_token
            assert fresh.value("password") == ""
            assert PASSWORD not in response.text and changes.get("password", PASSWORD) not in response.text
            assert not client.cookies.get("aegis_session")
            retry = await client.post("/login", data={"username": "usability-analyst", "password": PASSWORD,
                                                       "csrf_token": fresh.value("csrf_token")})
            assert retry.status_code == 303 and retry.headers["location"] == "/"
    asyncio.run(scenario())


def test_stale_signin_tab_rejects_csrf_but_provides_a_fresh_retry_form(workspace):
    async def scenario():
        async with browser() as client:
            first = Page((await client.get("/login")).text).value("csrf_token")
            second = Page((await client.get("/login")).text).value("csrf_token")
            assert first != second
            response = await client.post("/login", data={"username": "usability-analyst", "password": PASSWORD,
                                                          "csrf_token": first})
            assert response.status_code == 403 and response.headers["content-type"].startswith("text/html")
            fresh = Page(response.text)
            assert "another tab" in fresh.visible_text()
            assert fresh.value("username") == "usability-analyst" and fresh.value("password") == ""
            assert fresh.value("csrf_token") == client.cookies.get("aegis_login_csrf")
            assert fresh.value("csrf_token") not in {first, second}
            assert not client.cookies.get("aegis_session") and PASSWORD not in response.text
            retry = await client.post("/login", data={"username": "usability-analyst", "password": PASSWORD,
                                                       "csrf_token": fresh.value("csrf_token")})
            assert retry.status_code == 303 and client.cookies.get("aegis_session")
    asyncio.run(scenario())


@pytest.mark.parametrize("reason", ["duplicate", "bad_password", "bad_username"])
def test_failed_account_creation_preserves_only_escaped_nonsecret_fields(workspace, reason):
    username = "usability-analyst" if reason == "duplicate" else "bad user" if reason == "bad_username" else "new-analyst"
    password = "SECRET-123" if reason == "bad_password" else "NeverRenderThisPassword2026"
    display_name = '<img src=x onerror="alert(1)"> & analyst'
    async def scenario():
        async with browser() as client:
            await login(client, "usability-admin")
            initial = await client.get("/admin/users")
            before = db.verify_audit_chain()
            response = await client.post("/admin/users", data={"username": username, "password": password,
                "display_name": display_name, "csrf_token": Page(initial.text).value("csrf_token")})
            assert response.status_code == 400
            page = Page(response.text)
            assert page.value("username") == username and page.value("display_name") == display_name
            assert page.value("password") == "" and password not in response.text
            assert display_name not in response.text and not any("onerror" in attrs for _, attrs in page.elements)
            assert len(db.list_users()) == 2 and db.verify_audit_chain() == before
    asyncio.run(scenario())


def test_reassigned_case_html_unavailable_view_is_private_and_api_stays_json(workspace):
    other = db.create_regular_user(workspace.admin["id"], "usability-other", PASSWORD)
    async def scenario():
        async with browser() as client, browser() as admin:
            await login(client)
            assert SOURCE in (await client.get("/documents/USABILITY-VALID")).text
            db.assign_document("USABILITY-VALID", other["id"], workspace.admin["id"], workspace.token)
            denied = await client.get("/documents/USABILITY-VALID", headers={"Accept": "text/html"})
            missing = await client.get("/documents/NO-SUCH-CASE", headers={"Accept": "text/html"})
            assert denied.status_code == missing.status_code == 404
            assert denied.headers["content-type"].startswith("text/html")
            assert denied.text == missing.text
            assert "site-header" in denied.text and 'href="/"' in denied.text
            assert SOURCE not in denied.text and "USABILITY-VALID" not in denied.text
            assert "usability-other" not in denied.text
            assert denied.headers["x-frame-options"] == "DENY"
            for headers in ({}, {"Accept": "application/json"}):
                response = await client.get("/documents/USABILITY-VALID", headers=headers)
                assert response.status_code == 404 and response.headers["content-type"].startswith("application/json")
            await login(admin, "usability-admin")
            api = await admin.get("/api/documents/NO-SUCH-CASE", headers={"Accept": "text/html"})
            assert api.status_code == 404 and api.headers["content-type"].startswith("application/json")
    asyncio.run(scenario())


def test_claimable_agency_search_matches_assigned_search_without_exposing_record_content(workspace):
    for name, agency in (("USABILITY-FIELD", "AGENCY-TARGET"), ("USABILITY-OTHER-AGENCY", "Different agency")):
        db.insert_document({"id": name, "title": "Field office training record", "body": "CLAIMABLE-PRIVATE-SOURCE",
                            "document_date": f"{datetime.now(UTC).year - 25}-02-01", "originating_agency": agency})
    async def scenario():
        async with browser() as client:
            await login(client)
            response = await client.get("/", params={"q": "AGENCY-TARGET"})
            assert response.status_code == 200
            assert "USABILITY-VALID" in response.text and "USABILITY-FIELD" not in response.text
            response = await client.get("/", params={"q": "AGENCY-TARGET", "view": "available"})
            assert response.status_code == 200
            assert "USABILITY-FIELD" in response.text and "USABILITY-VALID" not in response.text
            assert "USABILITY-OTHER-AGENCY" not in response.text
            assert "CLAIMABLE-PRIVATE-SOURCE" not in response.text
            rows = db.list_claimable_documents(workspace.analyst, query="AGENCY-TARGET")
            assert [row["id"] for row in rows] == ["USABILITY-FIELD"]
            assert all(set(row) == {"id", "title", "document_date", "review_type", "case_timeline", "processing_target"} for row in rows)
            assert "CLAIMABLE-PRIVATE-SOURCE" not in str(rows)
    asyncio.run(scenario())


@pytest.mark.parametrize("role", ["admin", "supervisor"])
def test_privileged_assignment_filter_supports_unassigned_and_combines_with_search(workspace, role):
    other = db.create_regular_user(workspace.admin["id"], "usability-other", PASSWORD)
    if role == "supervisor":
        manager = db.create_regular_user(workspace.admin["id"], "usability-supervisor", PASSWORD)
        with db.connection() as conn:
            conn.execute("UPDATE users SET role='supervisor' WHERE id=?", (manager["id"],))
        username = "usability-supervisor"
    else:
        username = "usability-admin"
    for name in ("USABILITY-OTHER", "USABILITY-OPEN"):
        db.insert_document({"id": name, "title": name, "body": "OTHER SYNTHETIC SOURCE",
                            "document_date": f"{datetime.now(UTC).year - 25}-02-01"})
    db.assign_document("USABILITY-OTHER", other["id"], workspace.admin["id"], workspace.token)
    async def scenario():
        async with browser() as client:
            await login(client, username)
            filtered = await client.get("/", params={"assignee": str(workspace.analyst["id"]), "q": "Openable", "status": "new"})
            assert filtered.status_code == 200 and "USABILITY-VALID" in filtered.text
            assert "USABILITY-OTHER" not in filtered.text and "USABILITY-OPEN" not in filtered.text
            page = Page(filtered.text)
            assert page.has_id("queue-assignee")
            assert any(tag == "option" and attrs.get("value") == str(workspace.analyst["id"]) and "selected" in attrs
                       for tag, attrs in page.elements)
            unassigned = await client.get("/", params={"assignee": "unassigned"})
            assert "USABILITY-OPEN" in unassigned.text and "USABILITY-VALID" not in unassigned.text
            invalid = await client.get("/", params={"assignee": "not-a-user"})
            assert "USABILITY-OPEN" in invalid.text and "USABILITY-VALID" in invalid.text
    asyncio.run(scenario())


def test_analyst_cannot_use_assignment_filter_to_discover_other_accounts_or_cases(workspace):
    other = db.create_regular_user(workspace.admin["id"], "usability-private-account", PASSWORD)
    db.insert_document({"id": "USABILITY-PRIVATE", "title": "PRIVATE CASE TITLE", "body": "PRIVATE CASE SOURCE",
                        "document_date": f"{datetime.now(UTC).year - 25}-02-01"})
    db.assign_document("USABILITY-PRIVATE", other["id"], workspace.admin["id"], workspace.token)
    async def scenario():
        async with browser() as client:
            await login(client)
            response = await client.get("/", params={"assignee": str(other["id"])})
            assert response.status_code == 200 and "USABILITY-VALID" in response.text
            assert "USABILITY-PRIVATE" not in response.text and "PRIVATE CASE TITLE" not in response.text
            assert "usability-private-account" not in response.text and not Page(response.text).has_id("queue-assignee")
    asyncio.run(scenario())


def test_deleted_account_retains_ownership_and_has_actionable_current_assignment_recovery(workspace):
    db.insert_document({"id": "USABILITY-REVIEWED", "title": "Previously reviewed case", "body": "Historical review source",
                        "document_date": f"{datetime.now(UTC).year - 25}-02-01"})
    db.assign_document("USABILITY-REVIEWED", workspace.analyst["id"], workspace.admin["id"], workspace.token)
    db.submit_policy_assessment("USABILITY-REVIEWED", workspace.analyst["id"], db.create_session(workspace.analyst["id"])[0],
                                "human_review", RATIONALE, "human_review", [], [])
    async def scenario():
        async with browser() as client, browser() as analyst:
            await login(client, "usability-admin")
            await login(analyst)
            accounts = await client.get("/admin/users")
            assert "2 assigned · 1 pending" in Page(accounts.text).visible_text()
            response = await client.post(f"/admin/users/{workspace.analyst['id']}/delete",
                data={"csrf_token": Page(accounts.text).value("csrf_token")})
            assert response.status_code == 303
            confirmation = await client.get(response.headers["location"])
            assert "2 accessible documents remain assigned" in Page(confirmation.text).visible_text()
            assert "1 awaiting a recommendation" in Page(confirmation.text).visible_text()
            recovery_url = f"/?assignee={workspace.analyst['id']}#review-queue"
            assert any(tag == "a" and attrs.get("href") == recovery_url for tag, attrs in Page(confirmation.text).elements)
            retained = await client.get(recovery_url)
            assert "USABILITY-VALID" in retained.text and "USABILITY-REVIEWED" in retained.text
            assert "deleted" in retained.text
            assert (await analyst.get("/")).status_code == 303
            assert db.get_document("USABILITY-VALID")["assigned_to"] == workspace.analyst["id"]
            assert db.get_latest_assessment("USABILITY-REVIEWED") is not None
    asyncio.run(scenario())


def test_audit_search_pages_recent_window_and_still_verifies_the_entire_ledger(workspace):
    async def scenario():
        async with browser() as client:
            await login(client, "usability-admin")
            for index in range(550):
                db.append_audit(actor="Audit & reviewer", event_type="USABILITY_AUDIT_EVENT", object_type="record",
                                object_id=f"AUDIT-{index:04d}", details={"note": "OUTSIDE-RECENT-WINDOW" if index == 0 else "Recent review"})
            first = await client.get("/audit", params={"q": "Audit & reviewer"})
            assert first.status_code == 200
            page = Page(first.text)
            assert sum(tag == "tr" for tag, _ in page.elements) == 51
            assert "AUDIT-0549" in first.text and "AUDIT-0499" not in first.text
            next_url = next(attrs["href"] for tag, attrs in page.elements
                            if tag == "a" and attrs.get("href", "").startswith("/audit?") and parse_qs(urlsplit(attrs["href"]).query).get("page") == ["2"])
            assert parse_qs(urlsplit(next_url).query)["q"] == ["Audit & reviewer"]
            second = await client.get(next_url)
            assert "AUDIT-0499" in second.text and "AUDIT-0549" not in second.text
            assert sum(tag == "tr" for tag, _ in Page(second.text).elements) == 51
            for value in ("invalid", "0", "-1", "100000"):
                fallback = await client.get("/audit", params={"q": "Audit & reviewer", "page": value})
                assert fallback.status_code == 200 and "AUDIT-0549" in fallback.text
            outside = await client.get("/audit", params={"q": "OUTSIDE-RECENT-WINDOW"})
            assert "AUDIT-0000" not in outside.text
            assert "No events match this search within the latest 500 events" in Page(outside.text).visible_text()
            total = db.verify_audit_chain()["events"]
            assert total > 500 and str(total) in first.text and "500" in first.text
            with db.connection() as conn:
                conn.execute("UPDATE audit_events SET actor='tampered outside window' WHERE sequence=1")
            verification = await client.get("/audit", params={"q": "Audit & reviewer", "page": "2"})
            assert "Integrity failure" in verification.text
    asyncio.run(scenario())


def test_audit_search_and_paging_keep_role_and_session_checks(workspace):
    async def scenario():
        async with browser() as client:
            response = await client.get("/audit?q=private&page=2")
            assert response.status_code == 303 and response.headers["location"] == "/login"
            await login(client)
            assert (await client.get("/audit?q=private&page=2")).status_code == 403
    asyncio.run(scenario())
