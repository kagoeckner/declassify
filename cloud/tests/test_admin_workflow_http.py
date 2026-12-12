"""Administrator assignments and queue context stay explicit and recoverable."""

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


PASSWORD = "admin-workflow-test-password-2026"
RATIONALE = "The synthetic record needs an independent authority review before any final disposition."


class Page(HTMLParser):
    def __init__(self, value):
        super().__init__(convert_charrefs=True)
        self.elements = []
        self.selects = []
        self.current_select = None
        self.feed(value)

    def handle_starttag(self, tag, attributes):
        attrs = dict(attributes)
        self.elements.append((tag, attrs))
        if tag == "select":
            self.current_select = {"attrs": attrs, "options": []}
            self.selects.append(self.current_select)
        elif tag == "option" and self.current_select is not None:
            self.current_select["options"].append(attrs)

    def handle_endtag(self, tag):
        if tag == "select":
            self.current_select = None

    def csrf(self):
        return next(attrs["value"] for tag, attrs in self.elements
                    if tag == "input" and attrs.get("name") == "csrf_token")

    def links(self):
        return [attrs.get("href", "") for tag, attrs in self.elements if tag == "a"]

    def assignment(self):
        return next(select for select in self.selects if select["attrs"].get("name") == "analyst_id")


@pytest.fixture
def workspace(tmp_path, monkeypatch):
    config = Settings(environment="cloud", demo_mode=False, secure_cookies=False,
                      database_path=tmp_path / "runtime" / "admin-workflow.db")
    monkeypatch.setattr(db, "settings", config)
    monkeypatch.setattr(main, "settings", config)
    db.init_database()
    admin = db.create_admin("admin-review-owner", PASSWORD)
    alpha = db.create_regular_user(admin["id"], "admin-review-alpha", PASSWORD, "Alpha Analyst")
    beta = db.create_regular_user(admin["id"], "admin-review-beta", PASSWORD, "Beta Analyst")
    deleted = db.create_regular_user(admin["id"], "admin-review-deleted", PASSWORD, "Former Analyst")
    tokens = {user["id"]: db.create_session(user["id"])[0] for user in (admin, alpha, beta, deleted)}
    year = datetime.now(UTC).year - 25
    for name, day, owner in (("ADMIN-A", 1, alpha), ("ADMIN-B", 2, alpha), ("ADMIN-C", 3, None),
                              ("ADMIN-D", 4, deleted), ("ADMIN-E", 5, beta), ("ADMIN-F", 6, beta)):
        db.insert_document({"id": name, "title": "Case " + name, "body": "Synthetic source for " + name,
                            "document_date": f"{year}-01-{day:02d}", "source_type": "synthetic", "synthetic": True,
                            "classification": "SECRET", "permanent_historical_value": True})
        db.save_recommendation(name, evaluate_document(db.get_document(name)).to_dict())
        if owner:
            db.assign_document(name, owner["id"], admin["id"], tokens[admin["id"]])
    db.submit_policy_assessment("ADMIN-B", alpha["id"], tokens[alpha["id"]], "retain_classification",
                                RATIONALE, "continue_withholding", [], [])
    db.submit_policy_assessment("ADMIN-F", beta["id"], tokens[beta["id"]], "human_review",
                                RATIONALE, "human_review", [], [])
    db.deactivate_regular_user(admin["id"], deleted["id"])
    contexts = []
    render = main.TEMPLATES.TemplateResponse
    def capture_render(*args, **kwargs):
        response = render(*args, **kwargs)
        contexts.append(kwargs["context"])
        return response
    monkeypatch.setattr(main.TEMPLATES, "TemplateResponse", capture_render)
    return SimpleNamespace(admin=admin, alpha=alpha, beta=beta, deleted=deleted, tokens=tokens, contexts=contexts)


@asynccontextmanager
async def browser():
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app),
                                 base_url="http://testserver", follow_redirects=False) as client:
        yield client


async def login(client, username="admin-review-owner"):
    initial = await client.get("/login")
    response = await client.post("/login", data={"username": username, "password": PASSWORD,
                                                 "csrf_token": Page(initial.text).csrf()})
    assert response.status_code == 303


def context(workspace):
    return workspace.contexts[-1]


def assert_local_filters(url, expected, *, path=None, fragment=""):
    parsed = urlsplit(url)
    assert not parsed.scheme and not parsed.netloc and parsed.path.startswith("/")
    if path is not None:
        assert parsed.path == path
    assert parsed.fragment == fragment
    assert parse_qs(parsed.query) == {key: [value] for key, value in expected.items()}


def test_supervisor_waiting_filter_keeps_global_admin_counts_distinct_from_results(workspace):
    filters = {"q": "Case", "status": "awaiting_supervisor", "assignee": str(workspace.alpha["id"])}
    async def scenario():
        async with browser() as client:
            await login(client)
            response = await client.get("/", params=filters)
            assert response.status_code == 200
            state = context(workspace)
            assert [document["id"] for document in state["documents"]] == ["ADMIN-B"]
            assert state["admin_counts"] == {"unassigned": 1, "assigned_pending": 3, "awaiting_authority": 2}
            assert state["metrics"]["total"] == 6 and state["filtered_result_count"] == 1
            assert "Alpha Analyst" in state["selected_assignee_label"]
            assert state["queue_filters"] == filters
            url = state["documents"][0]["review_url"]
            assert_local_filters(url, filters, path="/documents/ADMIN-B")
            assert url in Page(response.text).links()
            assert any(tag == "option" and attrs.get("value") == "awaiting_supervisor" and "selected" in attrs
                       for tag, attrs in Page(response.text).elements)
            reviewed = await client.get(url)
            assert reviewed.status_code == 200
            state = context(workspace)
            assert_local_filters(state["queue_url"], filters, path="/", fragment="review-queue")
            assert state["queue_url"] in Page(reviewed.text).links()
            for key in ("previous_review_url", "next_review_url"):
                assert state[key] and state[key] in Page(reviewed.text).links()
                assert_local_filters(state[key], filters)
    asyncio.run(scenario())


@pytest.mark.parametrize("case", ["ADMIN-C", "ADMIN-D", "ADMIN-A"])
def test_assignment_choice_reflects_current_owner_without_selecting_a_replacement_implicitly(workspace, case):
    async def scenario():
        async with browser() as client:
            await login(client)
            response = await client.get(f"/documents/{case}")
            assert response.status_code == 200
            state = context(workspace)
            expected = str(workspace.alpha["id"]) if case == "ADMIN-A" else ""
            assert state["selected_analyst_id"] == expected
            selected = [option.get("value") for option in Page(response.text).assignment()["options"] if "selected" in option]
            assert selected == [expected]
            assert all(option.get("value") != str(workspace.deleted["id"]) for option in Page(response.text).assignment()["options"])
            if case == "ADMIN-C":
                assert state["assignment_owner"] is None
            elif case == "ADMIN-D":
                assert state["assignment_owner"]["id"] == workspace.deleted["id"]
                assert state["assignment_owner"]["active"] == 0
                assert "admin-review-deleted" in response.text
            else:
                assert state["assignment_owner"]["id"] == workspace.alpha["id"]
    asyncio.run(scenario())


@pytest.mark.parametrize("value", ["", "not-an-id", "0", "9" * 30])
def test_invalid_assignment_is_a_same_case_correction_with_no_mutation(workspace, value):
    filters = {"q": "Case & context", "status": "new", "assignee": str(workspace.deleted["id"])}
    async def scenario():
        async with browser() as client:
            await login(client)
            initial = await client.get("/documents/ADMIN-D", params=filters)
            before = db.verify_audit_chain()
            response = await client.post("/documents/ADMIN-D/assign", data={
                "analyst_id": value, "csrf_token": Page(initial.text).csrf(), **filters})
            assert response.status_code == 400 and response.headers["content-type"].startswith("text/html")
            state = context(workspace)
            assert state["document"]["id"] == "ADMIN-D" and state["assignment_error"]
            assert state["assignment_error"] in response.text and state["queue_filters"] == filters
            assert_local_filters(state["queue_url"], filters, path="/", fragment="review-queue")
            assert db.get_document("ADMIN-D")["assigned_to"] == workspace.deleted["id"]
            assert db.verify_audit_chain() == before
    asyncio.run(scenario())


def test_stale_deleted_assignment_target_returns_a_refreshed_form_and_preserves_owner(workspace):
    async def scenario():
        async with browser() as client:
            await login(client)
            initial = await client.get("/documents/ADMIN-A")
            before = db.verify_audit_chain()
            response = await client.post("/documents/ADMIN-A/assign", data={
                "analyst_id": str(workspace.deleted["id"]), "csrf_token": Page(initial.text).csrf()})
            assert response.status_code == 409 and response.headers["content-type"].startswith("text/html")
            state = context(workspace)
            assert state["assignment_error"] in response.text
            assert state["assignment_owner"]["id"] == workspace.alpha["id"]
            assert state["selected_analyst_id"] == str(workspace.alpha["id"])
            assert workspace.deleted["id"] not in {account["id"] for account in state["assignable_users"]}
            assert db.get_document("ADMIN-A")["assigned_to"] == workspace.alpha["id"]
            assert db.verify_audit_chain() == before
    asyncio.run(scenario())


def test_assignment_success_keeps_recovery_filters_and_reports_the_actual_current_owner(workspace):
    filters = {"q": "Case & review", "status": "new", "assignee": str(workspace.deleted["id"])}
    async def scenario():
        async with browser() as client:
            await login(client)
            initial = await client.get("/documents/ADMIN-D", params=filters)
            response = await client.post("/documents/ADMIN-D/assign", data={
                "analyst_id": str(workspace.beta["id"]), "csrf_token": Page(initial.text).csrf(), **filters,
                "return_to": "https://example.invalid/redirect"})
            assert response.status_code == 303
            assert_local_filters(response.headers["location"], {**filters, "assigned": "1"}, path="/documents/ADMIN-D")
            assert db.get_document("ADMIN-D")["assigned_to"] == workspace.beta["id"]
            returned = await client.get(response.headers["location"])
            assert returned.status_code == 200
            state = context(workspace)
            assert state["assignment_owner"]["id"] == workspace.beta["id"]
            assert state["assignment_message"].startswith("Assignment saved.")
            assert "Beta Analyst" in state["assignment_message"] and state["assignment_message"] in returned.text
            assert_local_filters(state["queue_url"], filters, path="/", fragment="review-queue")
            assert not db.recommendation_was_presented("ADMIN-D", workspace.admin["id"])
    asyncio.run(scenario())


@pytest.mark.parametrize("kind", ["anonymous", "analyst", "missing_csrf", "bad_csrf", "revoked"])
def test_friendly_assignment_validation_preserves_existing_auth_role_and_csrf_checks(workspace, kind):
    async def scenario():
        async with browser() as client:
            data = {"analyst_id": str(workspace.beta["id"])}
            if kind != "anonymous":
                await login(client, "admin-review-alpha" if kind == "analyst" else "admin-review-owner")
                queue = await client.get("/")
                data["csrf_token"] = Page(queue.text).csrf()
                if kind == "missing_csrf":
                    data.pop("csrf_token")
                elif kind == "bad_csrf":
                    data["csrf_token"] = "bad"
                elif kind == "revoked":
                    db.delete_session(client.cookies.get("aegis_session"))
            response = await client.post("/documents/ADMIN-A/assign", data=data)
            if kind in {"anonymous", "revoked"}:
                assert response.status_code == 303 and response.headers["location"] == "/login"
            else:
                assert response.status_code == 403
            assert db.get_document("ADMIN-A")["assigned_to"] == workspace.alpha["id"]
    asyncio.run(scenario())


def test_queue_context_ignores_untrusted_return_targets_and_bounds_search(workspace):
    query = " search & return=https://example.invalid/ " + "x" * 220
    async def scenario():
        async with browser() as client:
            await login(client)
            response = await client.get("/documents/ADMIN-A", params={"q": query, "status": "//invalid", "assignee": "//example.invalid",
                                                                       "return_to": "https://example.invalid"})
            assert response.status_code == 200
            state = context(workspace)
            expected = {"q": query.strip()[:200]}
            assert state["queue_filters"] == expected
            assert_local_filters(state["queue_url"], expected, path="/", fragment="review-queue")
            await client.post("/logout", data={"csrf_token": Page(response.text).csrf()})
            await login(client, "admin-review-alpha")
            own = await client.get("/documents/ADMIN-A", params={"q": "Case", "status": "new", "assignee": str(workspace.beta["id"])})
            assert own.status_code == 200 and context(workspace)["queue_filters"] == {"q": "Case", "status": "new"}
    asyncio.run(scenario())


def test_assessment_correction_and_global_next_keep_valid_return_context(workspace):
    filters = {"q": "Case", "status": "new", "assignee": str(workspace.alpha["id"])}
    async def scenario():
        async with browser() as client:
            await login(client)
            initial = await client.get("/documents/ADMIN-A", params=filters)
            token = Page(initial.text).csrf()
            failed = await client.post("/documents/ADMIN-A/assessment", data={
                "assessment": "human_review", "rationale": "Too short", "csrf_token": token, **filters})
            assert failed.status_code == 400 and context(workspace)["queue_filters"] == filters
            assert context(workspace)["form_state"]["rationale"] == "Too short"
            assert db.get_latest_assessment("ADMIN-A") is None
            next_case = await client.post("/queue/next", data={"current_document_id": "ADMIN-A", "csrf_token": token, **filters})
            assert next_case.status_code == 303
            assert_local_filters(next_case.headers["location"], filters, path="/documents/ADMIN-C")
            assert db.get_document("ADMIN-C")["assigned_to"] is None
            submitted = await client.post("/documents/ADMIN-A/assessment", data={
                "assessment": "human_review", "rationale": RATIONALE, "csrf_token": token, **filters})
            assert submitted.status_code == 303
            assert_local_filters(submitted.headers["location"], {**filters, "submitted": "ADMIN-A"}, path="/documents/ADMIN-C")
    asyncio.run(scenario())


def test_audit_search_accepts_the_displayed_event_name_and_raw_event_code(workspace):
    async def scenario():
        async with browser() as client:
            await login(client)
            displayed = await client.get("/audit", params={"q": "Document assigned"})
            assert displayed.status_code == 200 and "Document assigned" in displayed.text
            count = context(workspace)["audit_filtered_count"]
            assert count > 0
            coded = await client.get("/audit", params={"q": "CASE_ASSIGNED"})
            assert coded.status_code == 200 and context(workspace)["audit_filtered_count"] == count
    asyncio.run(scenario())


def test_whitespace_optional_display_name_uses_the_documented_username_default(workspace):
    async def scenario():
        async with browser() as client:
            await login(client)
            accounts = await client.get("/admin/users")
            response = await client.post("/admin/users", data={"username": "whitespace-default", "display_name": " \t ",
                "password": PASSWORD, "csrf_token": Page(accounts.text).csrf()})
            assert response.status_code == 303
            assert db.get_user("whitespace-default")["display_name"] == "whitespace-default"
    asyncio.run(scenario())
