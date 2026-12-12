"""Optional AI-note preparation/recovery remains private and correction-friendly.

Generation below is an explicit in-process test double, not inference evidence.
"""
from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from html.parser import HTMLParser
from types import SimpleNamespace
from urllib.parse import parse_qs, urlencode, urlsplit

import httpx
import pytest

from app import db, inference, main
from app.settings import Settings

PASSWORD = "analyst-support-tests-only-2026"
EXCERPT = "The fictional office asked José to prepare the meeting agenda."
QUESTION = "What was José asked to prepare?"
MARKER = "EXPLICIT-NO-LLM-SUPPORT-TEST"


class Page(HTMLParser):
    def __init__(self, value):
        super().__init__(convert_charrefs=True)
        self.elements = []
        self.textareas = {}
        self.current = None
        self.feed(value)

    def handle_starttag(self, tag, attributes):
        attributes = dict(attributes)
        self.elements.append((tag, attributes))
        if tag == "textarea":
            self.current = attributes.get("name")
            self.textareas[self.current] = ""

    def handle_endtag(self, tag):
        if tag == "textarea":
            self.current = None

    def handle_data(self, value):
        if self.current:
            self.textareas[self.current] += value

    def value(self, name):
        return next(attrs.get("value", "") for tag, attrs in self.elements
                    if tag == "input" and attrs.get("name") == name)

    def links(self):
        return [attrs["href"] for tag, attrs in self.elements if tag == "a" and "href" in attrs]


@pytest.fixture
def workspace(tmp_path, monkeypatch):
    config = Settings(environment="cloud", demo_mode=False, secure_cookies=False,
                      database_path=tmp_path / "runtime" / "analyst-support.db",
                      vllm_base_url="http://127.0.0.1:8001/v1", vllm_api_key="test-only-never-used")
    monkeypatch.setattr(db, "settings", config)
    monkeypatch.setattr(main, "settings", config)
    db.init_database()
    admin = db.create_admin("support-admin", PASSWORD)
    analyst = db.create_regular_user(admin["id"], "support-analyst", PASSWORD)
    other = db.create_regular_user(admin["id"], "support-other", PASSWORD)
    tokens = {u["id"]: db.create_session(u["id"])[0] for u in (admin, analyst, other)}
    for identifier, owner in (("SUPPORT-A", analyst), ("SUPPORT-B", analyst), ("SUPPORT-OTHER", other)):
        db.insert_document({"id": identifier, "title": "Synthetic support source " + identifier,
                            "body": EXCERPT + "\n" + "Synthetic routine archival details. " * 40,
                            "document_date": f"{datetime.now(UTC).year - 25}-01-01",
                            "source_type": "synthetic", "synthetic": True})
        db.assign_document(identifier, owner["id"], admin["id"], tokens[admin["id"]])
    def seed(document_id="SUPPORT-A", owner=analyst, saved=False, question=QUESTION, settings=None):
        answer = db.record_generated_answer(tokens[owner["id"]], document_id=document_id,
                    excerpt=EXCERPT, question=question, prompt=MARKER, model=MARKER,
                    model_revision="not-a-model-result", output=MARKER + " synthetic note",
                    generation_settings=settings or {"mode": "factual"}, elapsed_seconds=0, request_id=MARKER)
        return db.save_answer(tokens[owner["id"]], answer["id"]) if saved else answer
    return SimpleNamespace(admin=admin, analyst=analyst, other=other, tokens=tokens, seed=seed, config=config)


@asynccontextmanager
async def browser():
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app), base_url="http://testserver",
                                 follow_redirects=False) as client:
        yield client


async def login(client, username="support-analyst"):
    page = await client.get("/login")
    response = await client.post("/login", data={"username": username, "password": PASSWORD,
                                                 "csrf_token": Page(page.text).value("csrf_token")})
    assert response.status_code == 303


def test_owned_drafts_are_findable_but_remain_separate_from_explicit_saves(workspace):
    draft = workspace.seed(question="A draft that needs a source check")
    saved = workspace.seed(saved=True, question="An explicitly saved note")
    private = workspace.seed("SUPPORT-OTHER", workspace.other, question="OTHER ACCOUNT PRIVATE QUESTION")
    async def scenario():
        async with browser() as client:
            await login(client)
            response = await client.get("/answers")
            assert response.status_code == 200
            page = Page(response.text)
            assert f"/answers/{draft['id']}" in page.links() and f"/answers/{saved['id']}" in page.links()
            assert "A draft that needs a source check" in response.text
            assert "An explicitly saved note" in response.text
            assert "OTHER ACCOUNT PRIVATE QUESTION" not in response.text
            assert "Submitted recommendations" in response.text
            session = client.cookies.get("aegis_session")
            assert [a["id"] for a in db.list_draft_answers(session)] == [draft["id"]]
            assert [a["id"] for a in db.list_saved_answers(session)] == [saved["id"]]
            detail = await client.get(f"/answers/{draft['id']}")
            assert (await client.post(f"/answers/{draft['id']}/save", data={"csrf_token": Page(detail.text).value("csrf_token")})).status_code == 303
            assert db.list_draft_answers(session) == []
            assert {a["id"] for a in db.list_saved_answers(session)} == {draft["id"], saved["id"]}
            assert (await client.get(f"/answers/{private['id']}")).status_code == 404
    asyncio.run(scenario())


def test_draft_recovery_obeys_reassignment_and_session_revocation(workspace):
    draft = workspace.seed()
    async def scenario():
        async with browser() as client:
            await login(client)
            session = client.cookies.get("aegis_session")
            assert db.list_draft_answers(session)[0]["id"] == draft["id"]
            db.assign_document("SUPPORT-A", workspace.other["id"], workspace.admin["id"], workspace.tokens[workspace.admin["id"]])
            assert db.list_draft_answers(session) == []
            assert QUESTION not in (await client.get("/answers")).text
            assert (await client.get(f"/answers/{draft['id']}")).status_code == 404
            db.delete_session(session)
            assert (await client.get("/answers")).headers["location"] == "/login"
            with pytest.raises(PermissionError):
                db.list_draft_answers(session)
    asyncio.run(scenario())


def test_revise_question_prefills_only_the_owners_matching_record_and_escapes_entries(workspace):
    question = 'What does <script>alert("x")</script> mean in this synthetic note?'
    draft = workspace.seed(question=question)
    private = workspace.seed("SUPPORT-OTHER", workspace.other)
    async def scenario():
        async with browser() as client:
            await login(client)
            response = await client.get(f"/documents/SUPPORT-A/ask?from_answer={draft['id']}&view=pending&q=agenda")
            assert response.status_code == 200
            page = Page(response.text)
            assert page.textareas["excerpt"] == EXCERPT and page.value("question") == question
            assert '<script>alert("x")</script>' not in response.text
            assert "/documents/SUPPORT-A?q=agenda&view=pending" in page.links()
            for path in (f"/documents/SUPPORT-B/ask?from_answer={draft['id']}",
                         f"/documents/SUPPORT-OTHER/ask?from_answer={private['id']}",
                         "/documents/SUPPORT-A/ask?from_answer=not-a-number",
                         "/documents/SUPPORT-A/ask?from_answer=" + "9" * 90):
                invalid = await client.get(path)
                assert invalid.status_code == 404
                assert question not in invalid.text
    asyncio.run(scenario())


def test_question_answer_save_roundtrip_retains_only_safe_list_context(workspace, monkeypatch):
    monkeypatch.setattr(inference, "generate_answer", lambda excerpt, question, **_: SimpleNamespace(
        prompt=db.canonical_json(inference.validate_model_input(excerpt, question)),
        model=workspace.config.vllm_model, model_revision=workspace.config.vllm_model_revision, output=MARKER,
        generation_settings={"fixture": MARKER}, elapsed_seconds=0, request_id=MARKER))
    async def scenario():
        async with browser() as client:
            await login(client)
            filters = {"q": "agenda", "status": "new", "view": "pending"}
            page = await client.get("/documents/SUPPORT-A/ask?" + urlencode({**filters, "assignee": "unassigned", "return_to": "https://outside.invalid"}))
            parsed = Page(page.text)
            for key, value in filters.items():
                assert parsed.value(key) == value
            result = await client.post("/documents/SUPPORT-A/ask", data={**filters, "excerpt": EXCERPT,
                "question": QUESTION, "csrf_token": parsed.value("csrf_token"), "assignee": "unassigned", "return_to": "https://outside.invalid"})
            assert result.status_code == 303
            destination = result.headers["location"]
            assert parse_qs(urlsplit(destination).query) == {k: [v] for k, v in filters.items()}
            detail = await client.get(destination)
            detail_page = Page(detail.text)
            revision = next(link for link in detail_page.links() if "from_answer=" in link)
            assert {key: parse_qs(urlsplit(revision).query)[key] for key in filters} == {k: [v] for k, v in filters.items()}
            saved = await client.post(urlsplit(destination).path + "/save", data={**filters, "csrf_token": detail_page.value("csrf_token")})
            assert saved.status_code == 303
            assert parse_qs(urlsplit(saved.headers["location"]).query) == {k: [v] for k, v in filters.items()}
    asyncio.run(scenario())


@pytest.mark.parametrize("fields,error_field", [
    ({"excerpt": "not in the record", "question": QUESTION}, "excerpt"),
    ({"excerpt": EXCERPT, "question": "   "}, "question"),
    ({"excerpt": EXCERPT, "question": QUESTION, "mode": "guidance"}, "guidance"),
    ({"excerpt": EXCERPT, "question": QUESTION, "mode": "unsupported"}, "mode"),
    ({"excerpt": EXCERPT + "\n" + "Synthetic routine archival details. " * 20, "question": QUESTION}, "excerpt"),
])
def test_preparation_errors_are_correctable_without_model_attempt_or_disposition(workspace, fields, error_field, monkeypatch):
    def unexpected(*args, **kwargs):
        pytest.fail("Preparation errors must never reach inference")
    monkeypatch.setattr(inference, "generate_answer", unexpected)
    async def scenario():
        async with browser() as client:
            await login(client)
            initial = await client.get("/documents/SUPPORT-A/ask")
            before = db.verify_audit_chain()
            result = await client.post("/documents/SUPPORT-A/ask", data={**fields,
                "csrf_token": Page(initial.text).value("csrf_token"), "q": "agenda", "view": "pending"})
            assert result.status_code == 400 and result.headers["content-type"].startswith("text/html")
            page = Page(result.text)
            assert page.textareas["excerpt"] == fields["excerpt"]
            assert page.value("q") == "agenda" and page.value("view") == "pending"
            assert 'id="ask-error-summary"' in result.text
            assert f'id="ask-{error_field}' in result.text
            assert db.list_generation_attempts(client.cookies.get("aegis_session")) == []
            assert db.get_latest_assessment("SUPPORT-A") is None
            assert db.verify_audit_chain() == before
    asyncio.run(scenario())


@pytest.mark.parametrize("identity", ["support-admin", "support-other"])
def test_answer_drafts_and_revise_links_never_grant_other_users_access(workspace, identity):
    draft = workspace.seed()
    async def scenario():
        async with browser() as client:
            await login(client, identity)
            assert QUESTION not in (await client.get("/answers")).text
            response = await client.get(f"/documents/SUPPORT-A/ask?from_answer={draft['id']}")
            # Administrators cannot use Ask at all; another analyst still gets
            # the non-disclosing response for someone else's saved draft.
            assert response.status_code == (403 if identity == "support-admin" else 404)
    asyncio.run(scenario())
