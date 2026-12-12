"""Incomplete analyst forms stay editable without writing a partial disposition."""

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


PASSWORD = "form-validation-test-password-2026"
SOURCE = "Jordan prepared an agenda. FORM-ALPHA-PRIVATE-CONTENT"
OTHER_SOURCE = "Another assigned record. FORM-BETA-PRIVATE-CONTENT"
RATIONALE = "The source and applicable guidance support this analyst recommendation."
FINDING_ID = "FORM-FINDING"
VALID_SPAN = {"start": 0, "end": 6, "reason": "Check the selected personal identifier against the guidance."}


class FormPage(HTMLParser):
    """Read visible errors and form state without depending on message wording."""

    VOID_ELEMENTS = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "param", "source", "track", "wbr"}

    def __init__(self, value: str):
        super().__init__(convert_charrefs=True)
        self.inputs: list[dict[str, str | None]] = []
        self.textareas: dict[str, str] = {}
        self.has_assessment_form = False
        self.alert_text: list[str] = []
        self._stack: list[tuple[str, bool]] = []
        self._textarea: str | None = None
        self.feed(value)

    def handle_starttag(self, tag, attributes):
        attrs = dict(attributes)
        if tag == "form" and attrs.get("id") == "assessment-form":
            self.has_assessment_form = True
        if tag == "input":
            self.inputs.append(attrs)
        if tag == "textarea":
            self._textarea = attrs.get("name")
            if self._textarea:
                self.textareas[self._textarea] = ""
        if tag not in self.VOID_ELEMENTS:
            in_alert = attrs.get("role") == "alert" or any(item[1] for item in self._stack)
            self._stack.append((tag, in_alert))

    def handle_endtag(self, tag):
        if tag == "textarea":
            self._textarea = None
        for index in range(len(self._stack) - 1, -1, -1):
            if self._stack[index][0] == tag:
                del self._stack[index:]
                break

    def handle_data(self, value):
        if self._textarea:
            self.textareas[self._textarea] += value
        if any(item[1] for item in self._stack) and value.strip():
            self.alert_text.append(value.strip())

    def value(self, name):
        return next(item.get("value", "") for item in self.inputs if item.get("name") == name)

    def checked(self, name):
        return {item.get("value") for item in self.inputs if item.get("name") == name and "checked" in item}


@pytest.fixture
def workspace(tmp_path, monkeypatch):
    config = Settings(
        environment="cloud", demo_mode=False, secure_cookies=False,
        database_path=tmp_path / "runtime" / "form-validation.db",
    )
    monkeypatch.setattr(db, "settings", config)
    monkeypatch.setattr(main, "settings", config)
    db.init_database()
    admin = db.create_admin("form-admin", PASSWORD)
    alpha = db.create_regular_user(admin["id"], "form-alpha", PASSWORD)
    beta = db.create_regular_user(admin["id"], "form-beta", PASSWORD)
    admin_token = db.create_session(admin["id"])[0]
    for document_id, source, analyst in (("FORM-A", SOURCE, alpha), ("FORM-B", OTHER_SOURCE, beta)):
        db.insert_document({
            "id": document_id, "title": f"Training {document_id}", "body": source,
            "document_date": f"{datetime.now(UTC).year - 25}-01-01",
            "classification": "SECRET", "permanent_historical_value": True,
            "source_type": "synthetic", "synthetic": True,
        })
        result = evaluate_document(db.get_document(document_id)).to_dict()
        result["findings"] = [{
            "finding_id": FINDING_ID, "title": "Stored contact-detail finding",
            "explanation": "Confirm that the selected detail needs protection.",
        }]
        db.save_recommendation(document_id, result)
        db.assign_document(document_id, analyst["id"], admin["id"], admin_token)
    return SimpleNamespace(config=config, admin=admin, alpha=alpha, beta=beta)


@asynccontextmanager
async def client():
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=main.app),
        base_url="http://testserver", follow_redirects=False,
    ) as browser:
        yield browser


async def login(browser, username="form-alpha"):
    page = await browser.get("/login")
    token = FormPage(page.text).value("csrf_token")
    response = await browser.post("/login", data={"username": username, "password": PASSWORD, "csrf_token": token})
    assert response.status_code == 303


async def initial_form(browser, *, reveal=False):
    await login(browser)
    page = await browser.get("/documents/FORM-A" + ("?show_recommendation=1" if reveal else ""))
    assert page.status_code == 200
    return FormPage(page.text)


def assert_unsubmitted():
    assert db.get_latest_assessment("FORM-A") is None
    assert db.get_latest_decision("FORM-A") is None
    assert db.get_document("FORM-A")["status"] == "new"


def assert_editable_error(response):
    assert response.status_code == 400
    assert response.headers["content-type"].startswith("text/html")
    page = FormPage(response.text)
    assert page.has_assessment_form
    assert len(page.alert_text) >= 2
    assert not response.text.lstrip().startswith('{"detail"')
    return page


@pytest.mark.parametrize("changes,omit", [
    ({}, "assessment"),
    ({"assessment": "refer"}, None),
    ({}, "rationale"),
    ({"rationale": " \t\n "}, None),
    ({"rationale": "         Too short         "}, None),
    ({"rationale": "x" * 4001}, None),
    ({"assessment": "retain_classification", "rationale": "x" * 39}, None),
])
def test_incomplete_or_invalid_required_fields_return_editable_form(workspace, changes, omit):
    async def scenario():
        async with client() as browser:
            initial = await initial_form(browser)
            values = {"assessment": "human_review", "rationale": RATIONALE, "csrf_token": initial.value("csrf_token"), **changes}
            if omit:
                values.pop(omit)
            before = db.verify_audit_chain()
            page = assert_editable_error(await browser.post("/documents/FORM-A/assessment", data=values))
            assert page.textareas["rationale"] == values.get("rationale", "")
            if values.get("assessment") in main.ALLOWED_ASSESSMENTS:
                assert page.checked("assessment") == {values["assessment"]}
            assert_unsubmitted()
            assert db.verify_audit_chain() == before
    asyncio.run(scenario())


@pytest.mark.parametrize("extra", [
    {},
    {"redactions_json": "["},
    {"redactions_json": "{}"},
    {"redactions_json": "[null]"},
    {"redactions_json": json.dumps([{**VALID_SPAN, "start": True}])},
    {"redactions_json": json.dumps([{**VALID_SPAN, "end": len(SOURCE) + 1}])},
    {"redactions_json": json.dumps([VALID_SPAN, {"start": 4, "end": 10, "reason": "Overlapping span."}])},
    {"redactions_json": json.dumps([{"start": 0, "end": 6}])},
    {"redactions_json": json.dumps([{**VALID_SPAN, "reason": " \t "}])},
    {"redactions_json": json.dumps([{**VALID_SPAN, "reason": 123}])},
    {"redactions_json": json.dumps([{**VALID_SPAN, "reason": "x" * 301}])},
    {"finding_ids": ["UNAVAILABLE-FINDING"]},
    {"finding_ids": [FINDING_ID, FINDING_ID]},
])
def test_redaction_requirements_are_server_enforced_without_partial_policy_write(workspace, extra):
    async def scenario():
        async with client() as browser:
            initial = await initial_form(browser)
            values = {"assessment": "declassify_with_redactions", "rationale": RATIONALE, "csrf_token": initial.value("csrf_token"), **extra}
            before = db.verify_audit_chain()
            page = assert_editable_error(await browser.post("/documents/FORM-A/assessment", data=values))
            assert page.checked("assessment") == {"declassify_with_redactions"}
            assert page.textareas["rationale"] == RATIONALE
            assert_unsubmitted()
            assert db.verify_audit_chain() == before
    asyncio.run(scenario())


def test_missing_redaction_evidence_keeps_rationale_escaped_and_recommendation_hidden(workspace):
    rationale = '  Explain the source: <script>alert("form-only")</script> & preserve my wording.  '
    async def scenario():
        async with client() as browser:
            initial = await initial_form(browser)
            response = await browser.post("/documents/FORM-A/assessment", data={
                "assessment": "declassify_with_redactions", "rationale": rationale,
                "csrf_token": initial.value("csrf_token"),
            })
            page = assert_editable_error(response)
            assert page.textareas["rationale"] == rationale
            assert '<script>alert("form-only")</script>' not in response.text
            assert "suggested-redactions-data" not in response.text
            assert "Stored contact-detail finding" not in response.text
            events = db.list_audit_events(object_id="FORM-A")
            assert not any(item["event_type"] == "RECOMMENDATION_PRESENTED" for item in events)
            assert_unsubmitted()
    asyncio.run(scenario())


def test_invalid_rationale_preserves_valid_span_and_visible_evidence_selection(workspace):
    span = {**VALID_SPAN, "reason": 'Keep the exact <authority> & "reason" text.'}
    async def scenario():
        async with client() as browser:
            initial = await initial_form(browser, reveal=True)
            before = db.verify_audit_chain()
            response = await browser.post("/documents/FORM-A/assessment", data={
                "assessment": "declassify_with_redactions", "rationale": "Incomplete",
                "redactions_json": json.dumps([span]), "finding_ids": [FINDING_ID],
                "csrf_token": initial.value("csrf_token"),
            })
            page = assert_editable_error(response)
            assert page.textareas["rationale"] == "Incomplete"
            assert page.checked("assessment") == {"declassify_with_redactions"}
            assert page.checked("finding_ids") == {FINDING_ID}
            assert json.loads(page.value("redactions_json")) == [span]
            assert "Stored contact-detail finding" in response.text
            assert_unsubmitted()
            assert db.verify_audit_chain() == before
    asyncio.run(scenario())


@pytest.mark.parametrize("assessment,rationale,extra", [
    ("declassify_without_redactions", RATIONALE, {}),
    ("human_review", RATIONALE, {}),
    ("retain_classification", "  " + "x" * 40 + "  ", {}),
    ("declassify_with_redactions", RATIONALE, {"redactions_json": json.dumps([VALID_SPAN])}),
    ("declassify_with_redactions", RATIONALE, {"finding_ids": [FINDING_ID]}),
])
def test_complete_form_submits_with_evidence_only_when_required(workspace, assessment, rationale, extra):
    async def scenario():
        async with client() as browser:
            initial = await initial_form(browser, reveal=bool(extra.get("finding_ids")))
            response = await browser.post("/documents/FORM-A/assessment", data={
                "assessment": assessment, "rationale": rationale,
                "csrf_token": initial.value("csrf_token"), **extra,
            })
            assert response.status_code == 303
            assert response.headers["location"] != "/login"
            stored = db.get_latest_assessment("FORM-A")
            assert stored["assessment"] == assessment
            assert stored["rationale"] == rationale.strip()
            assert db.get_latest_decision("FORM-A") is not None
            assert db.verify_audit_chain()["valid"]
    asyncio.run(scenario())


def test_failed_submission_can_be_corrected_without_a_partial_conflict(workspace):
    async def scenario():
        async with client() as browser:
            initial = await initial_form(browser)
            fields = {"assessment": "declassify_with_redactions", "rationale": RATIONALE,
                      "csrf_token": initial.value("csrf_token")}
            failed = assert_editable_error(await browser.post("/documents/FORM-A/assessment", data=fields))
            assert_unsubmitted()
            response = await browser.post("/documents/FORM-A/assessment", data={
                **fields, "csrf_token": failed.value("csrf_token"),
                "redactions_json": json.dumps([VALID_SPAN]),
            })
            assert response.status_code == 303
            with db.connection() as conn:
                assert conn.execute("SELECT COUNT(*) FROM assessments WHERE document_id='FORM-A'").fetchone()[0] == 1
                assert conn.execute("SELECT COUNT(*) FROM decisions WHERE document_id='FORM-A'").fetchone()[0] == 1
    asyncio.run(scenario())


def test_validation_does_not_replace_authentication_csrf_or_case_access_checks(workspace):
    async def scenario():
        async with client() as browser:
            anonymous = await browser.post("/documents/FORM-A/assessment", data={})
            assert anonymous.status_code == 303 and anonymous.headers["location"] == "/login"
            initial = await initial_form(browser)
            bad_csrf = await browser.post("/documents/FORM-A/assessment", data={"csrf_token": "wrong"})
            assert bad_csrf.status_code == 403 and SOURCE not in bad_csrf.text
            for document_id in ("FORM-B", "MISSING-CASE"):
                denied = await browser.post(f"/documents/{document_id}/assessment", data={"csrf_token": initial.value("csrf_token")})
                assert denied.status_code == 404
                assert SOURCE not in denied.text and OTHER_SOURCE not in denied.text
            db.deactivate_regular_user(workspace.admin["id"], workspace.alpha["id"])
            revoked = await browser.post("/documents/FORM-A/assessment", data={"csrf_token": initial.value("csrf_token")})
            assert revoked.status_code == 303 and revoked.headers["location"] == "/login"
            assert SOURCE not in revoked.text
            assert_unsubmitted()
    asyncio.run(scenario())
