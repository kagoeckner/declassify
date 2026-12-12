"""Account recovery and activity navigation through authenticated local HTTP."""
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
from app.settings import Settings

PASSWORD = "synthetic-hcd-admin-password-2026"


class Page(HTMLParser):
    def __init__(self, value):
        super().__init__(convert_charrefs=True)
        self.elements = []
        self.text = []
        self.feed(value)

    def handle_starttag(self, tag, attributes):
        self.elements.append((tag, dict(attributes)))

    def handle_data(self, data):
        self.text.append(data)

    def csrf(self):
        return next(attrs["value"] for tag, attrs in self.elements
                    if tag == "input" and attrs.get("name") == "csrf_token")

    def visible(self):
        return " ".join(" ".join(self.text).split())

    def links(self):
        return [attrs.get("href", "") for tag, attrs in self.elements if tag == "a"]


@pytest.fixture
def workspace(tmp_path, monkeypatch):
    configured = Settings(environment="cloud", demo_mode=False, secure_cookies=False,
                          database_path=tmp_path / "hcd-admin.db")
    monkeypatch.setattr(main, "settings", configured)
    monkeypatch.setattr(db, "settings", configured)
    db.init_database()
    admin = db.create_admin("hcd-admin", PASSWORD, "HCD Administrator")
    alice = db.create_regular_user(admin["id"], "alice", PASSWORD, "Alice Reviewer")
    bob = db.create_regular_user(admin["id"], "bob", PASSWORD, "Bob Reviewer")
    retired = db.create_regular_user(admin["id"], "retired", PASSWORD, "Retired Reviewer")
    tokens = {person["id"]: db.create_session(person["id"])[0] for person in (admin, alice, bob, retired)}
    for record_id, owner, archive in (("HCD-A", alice, False), ("HCD-B", alice, False),
                                       ("HCD-OLD", alice, True), ("HCD-RETIRED", retired, False)):
        db.insert_document({"id": record_id, "title": "Synthetic " + record_id, "body": "Synthetic source evidence.",
                            "document_date": f"{datetime.now(UTC).year - 25}-01-01", "classification": "SECRET",
                            "permanent_historical_value": True, "archived_training_edition": archive,
                            "source_type": "synthetic", "synthetic": True})
        # The archived assignment reproduces ownership retained from an earlier edition.
        with db.connection() as conn:
            conn.execute("UPDATE documents SET assigned_to=? WHERE id=?", (owner["id"], record_id))
    db.deactivate_regular_user(admin["id"], retired["id"])
    return SimpleNamespace(admin=admin, alice=alice, bob=bob, retired=retired, tokens=tokens)


@asynccontextmanager
async def client(username="hcd-admin"):
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app),
                                 base_url="http://testserver", follow_redirects=False) as browser:
        if username:
            first = await browser.get("/login")
            result = await browser.post("/login", data={"username": username, "password": PASSWORD,
                                                         "csrf_token": Page(first.text).csrf()})
            assert result.status_code == 303
        yield browser


def test_roster_filters_display_names_and_access_without_losing_global_scope(workspace):
    async def scenario():
        async with client() as browser:
            found = await browser.get("/admin/users", params={"q": "ALICE REVIEW", "access": "active"})
            assert found.status_code == 200
            page = Page(found.text)
            assert "1 matching accounts out of 4 total" in page.visible()
            assert "alice" in found.text and "Retired Reviewer" not in found.text
            assert "2 assigned · 2 pending" in page.visible()
            assert "1 archived source · read-only" in page.visible()
            assert f"/?view=archive&assignee={workspace.alice['id']}#review-queue" in page.links()
            revoke = next(url for url in page.links() if "/revoke" in url)
            assert parse_qs(urlsplit(revoke).query) == {"q": ["ALICE REVIEW"], "access": ["active"]}
            assert not any(tag == "form" and attrs.get("action", "").endswith("/delete") for tag, attrs in page.elements)
            revoked = await browser.get("/admin/users", params={"access": "revoked"})
            assert "1 matching accounts out of 4 total" in Page(revoked.text).visible()
            assert "Retired Reviewer" in revoked.text and "Alice Reviewer" not in revoked.text
            empty = await browser.get("/admin/users", params={"q": "no such account"})
            assert "No accounts match these filters" in empty.text
            assert "/admin/users#account-roster-title" in Page(empty.text).links()
    asyncio.run(scenario())


def test_revoke_review_is_read_only_and_cancel_keeps_filter_and_workload(workspace):
    async def scenario():
        async with client() as browser:
            before_user = db.get_user("alice")
            before_chain = db.verify_audit_chain()
            before_docs = [db.get_document(key) for key in ("HCD-A", "HCD-B", "HCD-OLD")]
            result = await browser.get(f"/admin/users/{workspace.alice['id']}/revoke", params={"q": "Alice & Reviewer", "access": "active", "return": "https://invalid.example"})
            assert result.status_code == 200
            page = Page(result.text)
            assert "Revoke access for alice?" in page.visible()
            assert "2 active-edition documents remain assigned, including 2 awaiting a recommendation" in page.visible()
            assert "1 archived source" in page.visible()
            assert "cannot restore this account through this interface" in page.visible()
            cancel = next(url for url in page.links() if url.startswith("/admin/users?"))
            assert parse_qs(urlsplit(cancel).query) == {"q": ["Alice & Reviewer"], "access": ["active"]}
            assert "https://invalid.example" not in result.text
            assert db.get_user("alice") == before_user
            assert db.get_session_user(workspace.tokens[workspace.alice["id"]])[0]
            assert before_docs == [db.get_document(key) for key in ("HCD-A", "HCD-B", "HCD-OLD")]
            assert db.verify_audit_chain() == before_chain
    asyncio.run(scenario())


@pytest.mark.parametrize("username,status", [(None, 303), ("alice", 403)])
def test_revoke_review_requires_an_active_administrator(workspace, username, status):
    async def scenario():
        async with client(username) as browser:
            before = db.verify_audit_chain()
            result = await browser.get(f"/admin/users/{workspace.bob['id']}/revoke")
            assert result.status_code == status
            assert "Bob Reviewer" not in result.text
            assert db.get_user("bob")["active"] == 1
            assert db.verify_audit_chain() == before
    asyncio.run(scenario())


@pytest.mark.parametrize("target,status", [("admin", 403), ("missing", 404), ("huge", 404)])
def test_revoke_review_rejects_protected_or_unknown_accounts(workspace, target, status):
    value = workspace.admin["id"] if target == "admin" else 99999 if target == "missing" else 2**100
    async def scenario():
        async with client() as browser:
            before = db.verify_audit_chain()
            assert (await browser.get(f"/admin/users/{value}/revoke")).status_code == status
            assert db.verify_audit_chain() == before
    asyncio.run(scenario())


def test_revoke_final_post_keeps_csrf_checks_revokes_sessions_and_preserves_sources(workspace):
    async def scenario():
        async with client() as browser:
            confirmation = await browser.get(f"/admin/users/{workspace.alice['id']}/revoke", params={"q": "Alice", "access": "active"})
            docs = [db.get_document(key) for key in ("HCD-A", "HCD-B", "HCD-OLD")]
            before = db.verify_audit_chain()
            denied = await browser.post(f"/admin/users/{workspace.alice['id']}/delete", data={"csrf_token": "invalid"})
            assert denied.status_code == 403 and db.verify_audit_chain() == before
            assert db.get_user("alice")["active"] == 1
            result = await browser.post(f"/admin/users/{workspace.alice['id']}/delete", data={"csrf_token": Page(confirmation.text).csrf(), "q": "Alice", "access": "active"})
            assert result.status_code == 303
            assert parse_qs(urlsplit(result.headers["location"]).query) == {"q": ["Alice"], "access": ["active"], "completed": ["deleted"], "account": [str(workspace.alice["id"])]}
            assert db.get_user("alice") is None  # Sign-in lookup excludes revoked accounts.
            assert next(account for account in db.list_users() if account["id"] == workspace.alice["id"])["active"] == 0
            assert db.get_session_user(workspace.tokens[workspace.alice["id"]])[0] is None
            assert docs == [db.get_document(key) for key in ("HCD-A", "HCD-B", "HCD-OLD")]
            after = await browser.get(result.headers["location"])
            assert "alice no longer has access" in Page(after.text).visible()
            assert "2 accessible documents remain assigned" in Page(after.text).visible()
            assert f"/?assignee={workspace.alice['id']}#review-queue" in Page(after.text).links()
            assert db.verify_audit_chain()["valid"] is True
    asyncio.run(scenario())


def test_already_revoked_review_has_recovery_without_a_second_action(workspace):
    async def scenario():
        async with client() as browser:
            before = db.verify_audit_chain()
            result = await browser.get(f"/admin/users/{workspace.retired['id']}/revoke")
            assert result.status_code == 200 and "Access already revoked" in result.text
            assert not any(tag == "form" and attrs.get("action", "").endswith("/delete") for tag, attrs in Page(result.text).elements)
            assert db.verify_audit_chain() == before
    asyncio.run(scenario())


def test_account_creation_error_preserves_roster_context_but_never_password(workspace):
    async def scenario():
        async with client() as browser:
            first = await browser.get("/admin/users")
            result = await browser.post("/admin/users", data={"csrf_token": Page(first.text).csrf(), "username": "alice", "display_name": "New name", "password": PASSWORD, "q": "Alice", "access": "active"})
            assert result.status_code == 400
            assert 'name="q" value="Alice"' in result.text and 'name="access" value="active"' in result.text
            assert PASSWORD not in result.text and db.get_user("alice")["password_hash"] not in result.text
            created = await browser.post("/admin/users", data={"csrf_token": Page(result.text).csrf(), "username": "new-colleague", "password": PASSWORD})
            assert created.status_code == 303
            page = await browser.get(created.headers["location"])
            assert "new-colleague is ready to sign in" in Page(page.text).visible()
            assert db.get_user("new-colleague")["role"] == "analyst"
    asyncio.run(scenario())


def test_audit_presents_readable_account_case_activity_and_preserves_raw_evidence(workspace):
    db.append_audit(actor="alice", event_type="CASE_ASSIGNED", object_type="document", object_id="HCD-A",
                    details={"assigned_to": workspace.bob["id"], "untrusted": "<script>audit()</script>"})
    db.append_audit(actor="alice", event_type="CASE_ASSIGNED", object_type="document", object_id="//invalid.example",
                    details={"assigned_to": ["invalid legacy shape"]})
    async def scenario():
        async with client() as browser:
            before = db.verify_audit_chain()
            result = await browser.get("/audit", params={"q": "Alice Reviewer"})
            assert result.status_code == 200
            page = Page(result.text)
            assert "Review account and document activity" in page.visible()
            assert "Bob Reviewer (bob)" in page.visible()
            assert "/documents/HCD-A" in page.links()
            assert not any(url.startswith("//") or url.startswith("/documents//") for url in page.links())
            assert "UTC" in page.visible()
            assert any(tag == "time" and attrs.get("datetime", "").endswith("+00:00") for tag, attrs in page.elements)
            assert any(tag == "details" and attrs.get("class") == "audit-event-details" and "open" not in attrs for tag, attrs in page.elements)
            assert '"untrusted"' in result.text and "<script>audit()</script>" not in result.text
            assert "Previous hash" in page.visible() and "Event hash" in page.visible()
            assert "does not establish completeness" in page.visible()
            assert any(tag == "div" and attrs.get("aria-label") == "Audit activity results" and attrs.get("tabindex") == "0" for tag, attrs in page.elements)
            assert db.verify_audit_chain() == before
            title_search = await browser.get("/audit", params={"q": "Account access revoked"})
            assert "retired" in title_search.text and "Account access revoked" in title_search.text
    asyncio.run(scenario())
