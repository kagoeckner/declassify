"""Next-case navigation claims work only after an authorized explicit action."""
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


PASSWORD = "synthetic-navigation-test-password-2026"
RATIONALE = "The required authority is missing, so this synthetic record needs additional review."


class Page(HTMLParser):
    def __init__(self, value):
        super().__init__(convert_charrefs=True)
        self.elements = []
        self.forms = []
        self.current_form = None
        self.feed(value)

    def handle_starttag(self, tag, attributes):
        attrs = dict(attributes)
        self.elements.append((tag, attrs))
        if tag == "form":
            self.current_form = {"attrs": attrs, "inputs": []}
            self.forms.append(self.current_form)
        elif tag == "input" and self.current_form is not None:
            self.current_form["inputs"].append(attrs)

    def handle_endtag(self, tag):
        if tag == "form":
            self.current_form = None

    def csrf(self):
        return next(attrs["value"] for tag, attrs in self.elements
                    if tag == "input" and attrs.get("name") == "csrf_token")

    def next_forms(self):
        return [form for form in self.forms if form["attrs"].get("action") == "/queue/next"]


@pytest.fixture
def workspace(tmp_path, monkeypatch):
    config = Settings(environment="cloud", demo_mode=False, secure_cookies=False,
                      database_path=tmp_path / "runtime" / "navigation.db")
    monkeypatch.setattr(db, "settings", config)
    monkeypatch.setattr(main, "settings", config)
    db.init_database()
    admin = db.create_admin("nav-admin", PASSWORD)
    alpha = db.create_regular_user(admin["id"], "nav-alpha", PASSWORD)
    beta = db.create_regular_user(admin["id"], "nav-beta", PASSWORD)
    admin_token = db.create_session(admin["id"])[0]
    year = datetime.now(UTC).year - 25
    for document_id, day in (("NAV-A", 1), ("NAV-B", 2), ("NAV-C", 3), ("NAV-PRIVATE", 4)):
        db.insert_document({"id": document_id, "title": "Synthetic " + document_id,
                            "body": f"PRIVATE BODY FOR {document_id}. Historical office record.",
                            "document_date": f"{year}-01-{day:02d}",
                            "source_type": "synthetic", "synthetic": True})
        db.save_recommendation(document_id, evaluate_document(db.get_document(document_id)).to_dict())
    db.assign_document("NAV-A", alpha["id"], admin["id"], admin_token)
    db.assign_document("NAV-PRIVATE", beta["id"], admin["id"], admin_token)
    return SimpleNamespace(config=config, admin=admin, alpha=alpha, beta=beta, admin_token=admin_token)


@asynccontextmanager
async def browser():
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app),
                                 base_url="http://testserver", follow_redirects=False) as client:
        yield client


async def login(client, username="nav-alpha"):
    page = await client.get("/login")
    response = await client.post("/login", data={"username": username, "password": PASSWORD,
                                                 "csrf_token": Page(page.text).csrf()})
    assert response.status_code == 303
    return client


def claimed():
    return [event for event in db.list_audit_events(limit=1000) if event["event_type"] == "CASE_CLAIMED"]


def assign(workspace, document_id, user):
    db.assign_document(document_id, user["id"], workspace.admin["id"], workspace.admin_token)


def test_review_get_shows_safe_next_action_without_claiming_or_disclosing(workspace):
    async def scenario():
        async with browser() as client:
            await login(client)
            before = db.verify_audit_chain()
            response = await client.get("/documents/NAV-A")
            assert response.status_code == 200
            forms = Page(response.text).next_forms()
            assert len(forms) == 1 and forms[0]["attrs"].get("method", "").lower() == "post"
            values = {item.get("name"): item.get("value") for item in forms[0]["inputs"]}
            assert values["current_document_id"] == "NAV-A" and values["csrf_token"]
            assert "PRIVATE BODY FOR NAV-B" not in response.text
            assert "PRIVATE BODY FOR NAV-PRIVATE" not in response.text
            assert db.get_document("NAV-B")["assigned_to"] is None
            assert db.verify_audit_chain() == before and claimed() == []
            assert (await client.get("/queue/next")).status_code in {404, 405}
            assert db.get_document("NAV-B")["assigned_to"] is None
    asyncio.run(scenario())


def test_next_post_claims_oldest_available_case_before_opening_it(workspace):
    async def scenario():
        async with browser() as client, browser() as other:
            await login(client)
            page = await client.get("/documents/NAV-A")
            response = await client.post("/queue/next", data={"current_document_id": "NAV-A", "csrf_token": Page(page.text).csrf()})
            assert response.status_code == 303 and response.headers["location"] == "/documents/NAV-B"
            assert db.get_document("NAV-B")["assigned_to"] == workspace.alpha["id"]
            assert db.get_document("NAV-C")["assigned_to"] is None
            assert db.get_document("NAV-PRIVATE")["assigned_to"] == workspace.beta["id"]
            assert len(claimed()) == 1 and claimed()[0]["object_id"] == "NAV-B"
            opened = await client.get(response.headers["location"])
            assert opened.status_code == 200 and "PRIVATE BODY FOR NAV-B" in opened.text
            assert any(tag == "a" and attrs.get("href") == "/documents/NAV-A" for tag, attrs in Page(opened.text).elements)
            await login(other, "nav-beta")
            denied = await other.get("/documents/NAV-B")
            assert denied.status_code == 404 and "PRIVATE BODY FOR NAV-B" not in denied.text
    asyncio.run(scenario())


def test_next_uses_pending_assigned_work_before_unassigned_case(workspace):
    assign(workspace, "NAV-C", workspace.alpha)
    async def scenario():
        async with browser() as client:
            await login(client)
            page = await client.get("/documents/NAV-A")
            response = await client.post("/queue/next", data={"current_document_id": "NAV-A", "csrf_token": Page(page.text).csrf()})
            assert response.status_code == 303 and response.headers["location"] == "/documents/NAV-C"
            assert db.get_document("NAV-B")["assigned_to"] is None
            assert claimed() == []
    asyncio.run(scenario())


def test_queue_can_open_pending_work_without_claiming_an_extra_case(workspace):
    async def scenario():
        async with browser() as client:
            await login(client)
            queue = await client.get("/")
            response = await client.post("/queue/next", data={"csrf_token": Page(queue.text).csrf()})
            assert response.status_code == 303 and response.headers["location"] == "/documents/NAV-A"
            assert claimed() == [] and db.get_document("NAV-B")["assigned_to"] is None
    asyncio.run(scenario())


def test_successful_assessment_advances_to_an_unassigned_case(workspace):
    async def scenario():
        async with browser() as client:
            await login(client)
            page = await client.get("/documents/NAV-A")
            response = await client.post("/documents/NAV-A/assessment", data={
                "assessment": "human_review", "rationale": RATIONALE, "csrf_token": Page(page.text).csrf()})
            assert response.status_code == 303 and response.headers["location"] == "/documents/NAV-B"
            assert db.get_latest_assessment("NAV-A") and db.get_latest_decision("NAV-A")
            assert db.get_document("NAV-A")["status"] == "awaiting_reviewer"
            assert db.get_document("NAV-B")["assigned_to"] == workspace.alpha["id"]
            assert len(claimed()) == 1
    asyncio.run(scenario())


def test_invalid_assessment_does_not_advance_or_claim(workspace):
    async def scenario():
        async with browser() as client:
            await login(client)
            page = await client.get("/documents/NAV-A")
            response = await client.post("/documents/NAV-A/assessment", data={
                "assessment": "declassify_with_redactions", "rationale": RATIONALE, "csrf_token": Page(page.text).csrf()})
            assert response.status_code == 400 and response.headers["content-type"].startswith("text/html")
            assert db.get_latest_assessment("NAV-A") is None and db.get_latest_decision("NAV-A") is None
            assert db.get_document("NAV-B")["assigned_to"] is None
            assert claimed() == []
    asyncio.run(scenario())


@pytest.mark.parametrize("kind", ["anonymous", "missing_csrf", "bad_csrf", "revoked_session"])
def test_next_rechecks_session_and_csrf_without_claiming(workspace, kind):
    async def scenario():
        async with browser() as client:
            if kind == "anonymous":
                response = await client.post("/queue/next", data={"current_document_id": "NAV-A"})
                assert response.status_code == 303 and response.headers["location"] == "/login"
            else:
                await login(client)
                page = await client.get("/documents/NAV-A")
                data = {"current_document_id": "NAV-A", "csrf_token": Page(page.text).csrf()}
                if kind == "missing_csrf":data.pop("csrf_token")
                elif kind == "bad_csrf":data["csrf_token"] = "incorrect"
                else:db.delete_session(client.cookies.get("aegis_session"))
                response = await client.post("/queue/next", data=data)
                if kind == "revoked_session":
                    assert response.status_code == 303 and response.headers["location"] == "/login"
                else:assert response.status_code == 403
            assert claimed() == [] and db.get_document("NAV-B")["assigned_to"] is None
    asyncio.run(scenario())


@pytest.mark.parametrize("current", ["NAV-PRIVATE", "MISSING", "../NAV-A"])
def test_forged_current_case_cannot_trigger_claim(workspace, current):
    async def scenario():
        async with browser() as client:
            await login(client)
            page = await client.get("/documents/NAV-A")
            response = await client.post("/queue/next", data={"current_document_id": current, "csrf_token": Page(page.text).csrf()})
            assert response.status_code == 404
            assert "PRIVATE BODY FOR NAV-PRIVATE" not in response.text
            assert claimed() == [] and db.get_document("NAV-B")["assigned_to"] is None
    asyncio.run(scenario())


def test_exhausted_pool_returns_explanation_without_new_claim(workspace):
    assign(workspace, "NAV-B", workspace.beta)
    assign(workspace, "NAV-C", workspace.beta)
    async def scenario():
        async with browser() as client:
            await login(client)
            page = await client.get("/documents/NAV-A")
            response = await client.post("/queue/next", data={"current_document_id": "NAV-A", "csrf_token": Page(page.text).csrf()})
            assert response.status_code == 303
            assert response.headers["location"] == "/documents/NAV-A?navigation=empty"
            returned = await client.get(response.headers["location"])
            assert returned.status_code == 200
            assert "no" in returned.text.lower() and "available" in returned.text.lower()
            assert Page(returned.text).next_forms() == []
            assert claimed() == []
    asyncio.run(scenario())


def test_queue_with_no_assignments_can_claim_first_case(workspace):
    assign(workspace, "NAV-A", workspace.beta)
    async def scenario():
        async with browser() as client:
            await login(client)
            page = await client.get("/")
            response = await client.post("/queue/next", data={"csrf_token": Page(page.text).csrf()})
            assert response.status_code == 303 and response.headers["location"] == "/documents/NAV-B"
            assert db.get_document("NAV-B")["assigned_to"] == workspace.alpha["id"]
            assert len(claimed()) == 1
    asyncio.run(scenario())


def test_next_link_skips_already_reviewed_assigned_records(workspace):
    assign(workspace, "NAV-B", workspace.alpha)
    assign(workspace, "NAV-C", workspace.alpha)
    token = db.create_session(workspace.alpha["id"])[0]
    db.submit_policy_assessment("NAV-B", workspace.alpha["id"], token,
                                "human_review", RATIONALE, "human_review", [], [])
    async def scenario():
        async with browser() as client:
            await login(client)
            response = await client.get("/documents/NAV-A")
            assert response.status_code == 200
            links = {attrs.get("href") for tag, attrs in Page(response.text).elements if tag == "a"}
            assert "/documents/NAV-C" in links
            assert "/documents/NAV-B" not in links
            assert Page(response.text).next_forms() == []
            assert db.get_document("NAV-B")["status"] == "awaiting_reviewer"
            assert claimed() == []
    asyncio.run(scenario())


def test_session_revocation_between_route_auth_and_selection_blocks_claim(workspace, monkeypatch):
    original = db.next_review_document
    def revoke_then_select(*args, **kwargs):
        db.deactivate_regular_user(workspace.admin["id"], workspace.alpha["id"])
        return original(*args, **kwargs)
    monkeypatch.setattr(db, "next_review_document", revoke_then_select)
    async def scenario():
        async with browser() as client:
            await login(client)
            page = await client.get("/documents/NAV-A")
            response = await client.post("/queue/next", data={"current_document_id": "NAV-A", "csrf_token": Page(page.text).csrf()})
            assert response.status_code == 303 and response.headers["location"] == "/login"
            assert claimed() == [] and db.get_document("NAV-B")["assigned_to"] is None
    asyncio.run(scenario())


def test_empty_queue_and_exhausted_pool_return_queue_notice(workspace):
    for document_id in ("NAV-A", "NAV-B", "NAV-C"):
        assign(workspace, document_id, workspace.beta)
    async def scenario():
        async with browser() as client:
            await login(client)
            queue = await client.get("/")
            response = await client.post("/queue/next", data={"csrf_token": Page(queue.text).csrf()})
            assert response.status_code == 303 and response.headers["location"] == "/?navigation=empty"
            returned = await client.get(response.headers["location"])
            assert returned.status_code == 200
            assert "PRIVATE BODY FOR NAV-PRIVATE" not in returned.text
            assert "no" in returned.text.lower() and "available" in returned.text.lower()
            assert claimed() == []
    asyncio.run(scenario())


def test_queue_search_filter_does_not_disable_global_next_work(workspace):
    async def scenario():
        async with browser() as client:
            await login(client)
            queue = await client.get("/?q=no-match-for-navigation")
            assert queue.status_code == 200
            assert len(Page(queue.text).next_forms()) == 1
            response = await client.post("/queue/next", data={"csrf_token": Page(queue.text).csrf()})
            assert response.status_code == 303 and response.headers["location"] == "/documents/NAV-A"
            assert db.get_document("NAV-B")["assigned_to"] is None and claimed() == []
    asyncio.run(scenario())
