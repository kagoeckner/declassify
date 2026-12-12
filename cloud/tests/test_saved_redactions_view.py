"""Saved candidate annotations remain readable, immutable and case-authorized."""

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


PASSWORD = "saved-candidate-view-test-password"
SOURCE = ('Before 😀 <script>sourceMarker()</script>\n'
          'Sensitive Ω line one\n第二行 café\n'
          'After <img src=x onerror=sourceMarker()>.')
RATIONALE = "The selected synthetic passages require the minimum necessary candidate annotation."
REASON = '</script><img src=x onerror=reasonMarker()> & "quoted authority"'
PHRASE = "Sensitive Ω line one\n第二行 café"
SPANS = [
    {"start": SOURCE.index("😀"), "end": SOURCE.index("😀") + 1, "reason": "Review this single Unicode character."},
    {"start": SOURCE.index(PHRASE), "end": SOURCE.index(PHRASE) + len(PHRASE), "reason": REASON},
]


class Page(HTMLParser):
    VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "param", "source", "track", "wbr"}

    def __init__(self, value):
        super().__init__(convert_charrefs=True)
        self.elements = []
        self.contents = {}
        self.contained = {}
        self.stack = []
        self.feed(value)

    def handle_starttag(self, tag, attributes):
        attrs = dict(attributes)
        self.elements.append((tag, attrs, tuple(item[0] for item in self.stack)))
        for _, ancestor_id in self.stack:
            if ancestor_id:
                self.contained[ancestor_id].append((tag, attrs))
        element_id = attrs.get("id")
        if element_id:
            self.contents.setdefault(element_id, [])
            self.contained.setdefault(element_id, [])
        if tag not in self.VOID:
            self.stack.append((tag, element_id))

    def handle_endtag(self, tag):
        for index in range(len(self.stack) - 1, -1, -1):
            if self.stack[index][0] == tag:
                del self.stack[index:]
                break

    def handle_data(self, value):
        for _, element_id in self.stack:
            if element_id:
                self.contents[element_id].append(value)

    def text(self, element_id):
        return "".join(self.contents[element_id])

    def by_id(self, element_id):
        return next(item for item in self.elements if item[1].get("id") == element_id)

    def has_id(self, element_id):
        return any(attrs.get("id") == element_id for _, attrs, _ in self.elements)

    def value(self, name):
        return next(attrs.get("value", "") for tag, attrs, _ in self.elements
                    if tag == "input" and attrs.get("name") == name)


@pytest.fixture
def workspace(tmp_path, monkeypatch):
    config = Settings(environment="cloud", demo_mode=False, secure_cookies=False,
                      database_path=tmp_path / "runtime" / "saved-redactions.db")
    monkeypatch.setattr(db, "settings", config)
    monkeypatch.setattr(main, "settings", config)
    db.init_database()
    admin = db.create_admin("saved-admin", PASSWORD)
    analyst = db.create_regular_user(admin["id"], "saved-analyst", PASSWORD)
    other = db.create_regular_user(admin["id"], "saved-other", PASSWORD)
    supervisor = db.create_regular_user(admin["id"], "saved-supervisor", PASSWORD)
    with db.connection() as conn:
        conn.execute("UPDATE users SET role='supervisor' WHERE id=?", (supervisor["id"],))
    db.insert_document({"id": "SAVED-A", "title": "Synthetic candidate annotation record", "body": SOURCE,
                        "document_date": f"{datetime.now(UTC).year - 25}-01-01",
                        "classification": "SECRET", "original_classification": "SECRET",
                        "permanent_historical_value": True, "equity_review_complete": True,
                        "source_type": "synthetic", "synthetic": True})
    db.save_recommendation("SAVED-A", evaluate_document(db.get_document("SAVED-A")).to_dict())
    db.assign_document("SAVED-A", analyst["id"], admin["id"], db.create_session(admin["id"])[0])
    return SimpleNamespace(admin=admin, analyst=analyst, other=other, supervisor=supervisor)


@asynccontextmanager
async def browser():
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app),
                                 base_url="http://testserver", follow_redirects=False) as client:
        yield client


async def login(client, username="saved-analyst"):
    page = await client.get("/login")
    response = await client.post("/login", data={"username": username, "password": PASSWORD,
                                                 "csrf_token": Page(page.text).value("csrf_token")})
    assert response.status_code == 303


async def submit(client):
    await login(client)
    page = await client.get("/documents/SAVED-A")
    response = await client.post("/documents/SAVED-A/assessment", data={
        "assessment": "declassify_with_redactions", "rationale": RATIONALE,
        "redactions_json": json.dumps(SPANS), "csrf_token": Page(page.text).value("csrf_token")})
    assert response.status_code == 303 and response.headers["location"] != "/login"
    assert db.get_latest_decision("SAVED-A")["redactions"] == SPANS


def assert_source_is_inert(page):
    assert page.text("document-text") == SOURCE
    assert not any("onerror" in attrs for _, attrs, _ in page.elements)
    assert not any(tag == "script" and attrs.get("type") != "application/json" and not attrs.get("src")
                   for tag, attrs, _ in page.elements)


@pytest.mark.parametrize("username", ["saved-analyst", "saved-admin", "saved-supervisor"])
def test_saved_unicode_candidates_survive_revisit_as_readonly_for_authorized_roles(workspace, username):
    async def scenario():
        async with browser() as author:
            await submit(author)
        async with browser() as client:
            await login(client, username)
            before = db.verify_audit_chain()
            response = await client.get("/documents/SAVED-A")
            assert response.status_code == 200
            page = Page(response.text)
            expected = [{**span, "text": SOURCE[span["start"]:span["end"]]} for span in SPANS]
            assert json.loads(page.text("saved-redactions-data")) == expected
            recorded = page.text("recorded-redactions")
            assert all(item["text"] in recorded and item["reason"] in recorded for item in expected)
            assert not any(tag in {"button", "form", "input", "textarea"}
                           for tag, _ in page.contained["recorded-redactions"])
            assert not page.has_id("saved-redactions-warning")
            assert not page.has_id("assessment-form")
            assert not page.has_id("redactions-json") and not page.has_id("add-redaction")
            assert not page.has_id("use-suggested-redactions")
            assert_source_is_inert(page)
            assert "&lt;script&gt;sourceMarker()&lt;/script&gt;" in response.text
            assert "&lt;img" in response.text
            assert db.get_document("SAVED-A")["body"] == SOURCE
            assert db.get_latest_decision("SAVED-A")["redactions"] == SPANS
            assert db.verify_audit_chain() == before
    asyncio.run(scenario())


def test_saved_candidate_payload_and_reasons_are_not_disclosed_to_another_analyst(workspace):
    async def scenario():
        async with browser() as author:
            await submit(author)
        async with browser() as client:
            anonymous = await client.get("/documents/SAVED-A")
            assert anonymous.status_code == 303 and anonymous.headers["location"] == "/login"
            await login(client, "saved-other")
            response = await client.get("/documents/SAVED-A")
            assert response.status_code == 404
            assert not Page(response.text).has_id("saved-redactions-data")
            assert "Sensitive Ω" not in response.text and "reasonMarker" not in response.text
            assert db.get_latest_decision("SAVED-A")["redactions"] == SPANS
    asyncio.run(scenario())


@pytest.mark.parametrize("legacy_kind", ["invalid_container", "mixed_spans"])
def test_malformed_legacy_candidates_are_omitted_with_a_readonly_warning(workspace, legacy_kind):
    valid = SPANS[0]
    payload = {"start": 0, "end": 1, "reason": "Wrong top-level shape"} if legacy_kind == "invalid_container" else [
        valid, {"start": True, "end": 3, "reason": "Boolean offset"},
        {"start": 0, "end": len(SOURCE) + 1, "reason": "Outside the source"},
        {**valid, "reason": "Overlapping legacy entry"},
        {"start": 0, "end": 1, "reason": "Invalid\x00reason"},
    ]
    expected = [] if legacy_kind == "invalid_container" else [{**valid, "text": "😀"}]
    async def scenario():
        async with browser() as client:
            await submit(client)
            with db.connection() as conn:
                conn.execute("UPDATE decisions SET redactions_json=? WHERE document_id='SAVED-A'", (json.dumps(payload),))
            response = await client.get("/documents/SAVED-A")
            assert response.status_code == 200
            page = Page(response.text)
            assert json.loads(page.text("saved-redactions-data")) == expected
            _, warning, _ = page.by_id("saved-redactions-warning")
            assert warning.get("role") == "status" and page.text("saved-redactions-warning").strip()
            assert not page.has_id("assessment-form")
            assert_source_is_inert(page)
            assert db.get_latest_decision("SAVED-A")["redactions"] == payload
    asyncio.run(scenario())


def test_invalid_rationale_keeps_escaped_candidate_draft_in_the_external_workbench(workspace):
    async def scenario():
        async with browser() as client:
            await login(client)
            initial = await client.get("/documents/SAVED-A")
            before = db.verify_audit_chain()
            response = await client.post("/documents/SAVED-A/assessment", data={
                "assessment": "declassify_with_redactions", "rationale": "Too short",
                "redactions_json": json.dumps(SPANS), "csrf_token": Page(initial.text).value("csrf_token")})
            assert response.status_code == 400
            page = Page(response.text)
            assert page.has_id("assessment-form") and not page.has_id("saved-redactions-data")
            assert json.loads(page.value("redactions_json")) == SPANS
            _, attrs, ancestors = page.by_id("analyst-redaction-tools")
            assert "hidden" not in attrs and "form" not in ancestors
            assert page.has_id("redaction-list")
            assert_source_is_inert(page)
            assert db.get_latest_assessment("SAVED-A") is None
            assert db.get_latest_decision("SAVED-A") is None
            assert db.verify_audit_chain() == before
    asyncio.run(scenario())
