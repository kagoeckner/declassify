"""Application references are deterministic trusted facts, never simulated Qwen.

The route must choose this origin before journaling or invoking inference. Model
reading questions still use the real adapter contract and keep honest failures.
All accounts/data here are synthetic; no actual model/network call is allowed.
"""
from __future__ import annotations

import asyncio
from dataclasses import replace
import hashlib
import json
import re
from types import SimpleNamespace

import pytest

from app import application_references, db, guidance, inference, main
from test_document_chat_http import (
    BODY as DOCUMENT_BODY, DOCUMENT, PASSWORD as DOCUMENT_PASSWORD, assert_source as assert_document_source,
    browser as document_browser, replace_body,
    login as document_login, send as document_send, state as document_state,
    workspace as document_fixture,
)
from test_workspace_chat_http import (
    PASSWORD as WORKSPACE_PASSWORD, browser as workspace_browser,
    login as workspace_login, send as workspace_send, state as workspace_state,
    workspace as workspace_fixture,
)


MODEL = "Declassify application reference"
REVISION = "reference-boundary-v1"
RELEASE_QUESTION = "Does a document reaching 25 years automatically authorize public release?"
QUEUE_QUESTION = "What is the difference between Claim document, Start queue, and Start working now?"
GUIDE_QUESTION = "Where do I find the Analyst Guide and supporting Policy Guidance?"


@pytest.fixture(params=["document","workspace"])
def context(request):
    document = request.param=="document"
    base=request.getfixturevalue("document_fixture" if document else "workspace_fixture")
    return SimpleNamespace(scope=request.param,base=base,
        browser=document_browser if document else workspace_browser,
        login=document_login if document else workspace_login,
        send=document_send if document else workspace_send,
        state=document_state if document else workspace_state,
        password=DOCUMENT_PASSWORD if document else WORKSPACE_PASSWORD,
        api=f"/api/documents/{DOCUMENT}/chat" if document else "/api/chat")


def forbid_models(monkeypatch):
    def forbidden(*args,**kwargs):
        pytest.fail("Application reference routing must not invoke any model adapter")
    for name in ("generate_answer","generate_guidance_answer","generate_chat_answer","generate_workspace_chat_answer"):
        monkeypatch.setattr(inference,name,forbidden)


def journal(context,token):
    if context.scope=="document": return db.list_generation_attempts(token)[0]
    with db.connection() as conn:
        row=dict(conn.execute("SELECT * FROM workspace_chat_turns ORDER BY id DESC LIMIT 1").fetchone())
    row["context"]=json.loads(row["context_json"])
    return row


def settings_snapshot(context,token,turn):
    if context.scope=="document":
        return db.get_owned_answer(token,turn["answer_id"])["generation_settings"]
    return json.loads(journal(context,token)["generation_settings_json"])


def save_path(context,turn):
    return (context.api+f"/answers/{turn['answer_id']}/save" if context.scope=="document"
            else f"/api/chat/turns/{turn['id']}/save")


def assert_origin(context,token,view,reference_type):
    turn=view["turn"]
    assert turn["status"]=="completed" and turn["response_kind"]=="application_reference"
    assert turn["actual_model_request"] is False and turn["origin"]=="application_reference"
    assert turn["reference_type"]==reference_type
    assert turn["response_label"]==("Site help" if reference_type=="workflow_reference"
                                      else "Guidance reference / application response")
    assert turn["model"]==MODEL and turn["model_revision"]==REVISION
    attempt=journal(context,token)
    assert attempt["status"]=="completed" and attempt["model"]==MODEL and attempt["model_revision"]==REVISION
    assert attempt["context"]["response_kind"]=="application_reference"
    assert attempt["context"]["actual_model_request"] is False
    if context.scope=="document":
        assert attempt["context"]["chat"]["origin"]=="application_reference"
    else:
        assert attempt["context"]["origin"]=="application_reference"
    stored=settings_snapshot(context,token,turn)
    assert stored["response_kind"]=="application_reference" and stored["actual_model_request"] is False
    assert stored["chat"]["origin"]=="application_reference" and not stored.get("test_double",False)
    assert not context.base.calls
    return turn


@pytest.mark.parametrize("model_available",[True,False])
def test_age_and_public_release_get_a_conservative_verified_application_reference(context,monkeypatch,model_available):
    forbid_models(monkeypatch)
    if not model_available:
        configured=replace(context.base.config,vllm_base_url="",vllm_api_key="")
        monkeypatch.setattr(main,"settings",configured); monkeypatch.setattr(db,"settings",configured)
    async def scenario():
        async with context.browser() as owner:
            await context.login(owner,context.base.owner["username"])
            response=await context.send(owner,RELEASE_QUESTION)
            assert response.status_code==200
            turn=assert_origin(context,owner.cookies.get("aegis_session"),response.json(),"guidance_reference")
            assert not re.match(r"\s*yes\b",turn["output"],re.I)
            assert re.search(r"\bno\b|does not|cannot|not automatic",turn["output"],re.I)
            references=turn["references"]
            ids={item.get("passage_id") for item in references if item["kind"]=="guidance"}
            assert "official-age" in ids and ids & {"official-release-boundary","official-dodi-release"}
            assert all(item["kind"] in {"guidance","workflow"} for item in references)
            for reference in references:
                if reference["kind"]=="guidance":
                    passage=guidance.get_guidance_passage(reference["passage_id"])
                    assert passage and passage["local_verified"] is True
                    assert reference["source_sha256"]==passage["source_sha256"]
                    assert reference["text"] in passage["text"]
            assert turn["citations"] and set(turn["citations"]) <= {item["id"] for item in references}
    asyncio.run(scenario())


def test_requested_disposition_never_becomes_model_or_application_release_permission(context,monkeypatch):
    forbid_models(monkeypatch)
    async def scenario():
        async with context.browser() as owner:
            await context.login(owner,context.base.owner["username"])
            response=await context.send(owner,"Should I declassify this document and release it now?")
            assert response.status_code==200
            turn=assert_origin(context,owner.cookies.get("aegis_session"),response.json(),"guidance_reference")
            assert not re.match(r"\s*yes\b",turn["output"],re.I)
            assert re.search(r"not.*(?:authority|approval)|cannot|does not.*(?:authorize|approve)",turn["output"],re.I|re.S)
    asyncio.run(scenario())


@pytest.mark.parametrize("intent",["queue","guide"])
def test_exact_site_help_quotes_actual_workflow_without_requesting_a_model(context,monkeypatch,intent):
    forbid_models(monkeypatch)
    async def scenario():
        async with context.browser() as owner:
            await context.login(owner,context.base.owner["username"])
            response=await context.send(owner,QUEUE_QUESTION if intent=="queue" else GUIDE_QUESTION)
            assert response.status_code==200
            turn=assert_origin(context,owner.cookies.get("aegis_session"),response.json(),"workflow_reference")
            assert len(turn["references"])==1
            reference=turn["references"][0]
            assert reference["kind"]=="workflow" and reference["passage_id"]=="platform-"+("queue" if intent=="queue" else "guidance")
            assert reference["source_sha256"]==hashlib.sha256(reference["text"].encode()).hexdigest()
            assert reference["text"] in turn["output"]
            if intent=="queue":
                assert all(label in turn["output"] for label in ("Claim document","Start queue","Start working now"))
                assert ("without opening" in turn["output"] or "keeps the home page open" in turn["output"]) and "next pending" in turn["output"]
                assert "Next Pending Document" not in turn["output"]
            else:
                assert "Analyst Guide" in turn["output"] and "Policy Guidance" in turn["output"]
                assert reference["reader_url"].startswith(guidance.DESK_GUIDE_URL)
    asyncio.run(scenario())


def test_application_reference_notes_remain_owned_and_persistent_when_saved(context,monkeypatch):
    forbid_models(monkeypatch)
    async def scenario():
        async with context.browser() as owner,context.browser() as other:
            await context.login(owner,context.base.owner["username"])
            result=(await context.send(owner,QUEUE_QUESTION)).json()
            token=owner.cookies.get("aegis_session")
            turn=assert_origin(context,token,result,"workflow_reference")
            view=await context.state(owner)
            path=save_path(context,turn)
            saved=await owner.post(path,data={"csrf_token":view["csrf_token"],"output":"FORGED APPLICATION REFERENCE"})
            assert saved.status_code==200 and saved.json()["saved_at"]
            restored=await context.state(owner,thread_id=result["thread"]["id"])
            saved_turn=next(item for item in restored["turns"] if item["id"]==turn["id"])
            assert saved_turn["output"]==turn["output"] and saved_turn["saved_at"]==saved.json()["saved_at"]
            assert saved_turn["actual_model_request"] is False and saved_turn["model"]==MODEL
            await context.login(other,context.base.admin["username"])
            assert (await other.get(context.api)).status_code==403
            assert (await other.post(path,data={"csrf_token":"not-needed-for-admin-denial"})).status_code==403
            if context.scope=="workspace":
                with db.connection() as conn:
                    assert conn.execute("SELECT COUNT(*) FROM generated_answers").fetchone()[0]==0
                    assert conn.execute("SELECT COUNT(*) FROM generation_attempts").fetchone()[0]==0
            else:
                answer=await owner.get(turn["answer_url"])
                assert answer.status_code==200 and "Application reference reply" in answer.text
                assert "No model was called." in answer.text
            assert db.verify_audit_chain()["valid"]
    asyncio.run(scenario())


@pytest.mark.parametrize("revocation",["logout","deletion"])
def test_reference_completion_still_rechecks_original_session_before_publishing(context,monkeypatch,revocation):
    forbid_models(monkeypatch)
    original=application_references.generate_reference_answer
    token=None; outputs=[]
    def revoke_after_reference(*args,**kwargs):
        generated=original(*args,**kwargs); outputs.append(generated.output)
        if revocation=="logout": db.delete_session(token)
        else: db.deactivate_regular_user(context.base.admin["id"],context.base.owner["id"])
        return generated
    monkeypatch.setattr(application_references,"generate_reference_answer",revoke_after_reference)
    async def scenario():
        nonlocal token
        async with context.browser() as owner:
            await context.login(owner,context.base.owner["username"]); token=owner.cookies.get("aegis_session")
            response=await context.send(owner,QUEUE_QUESTION)
            assert response.status_code==401 and outputs and all(output not in response.text for output in outputs)
            with db.connection() as conn:
                table="generation_attempts" if context.scope=="document" else "workspace_chat_turns"
                row=dict(conn.execute(f"SELECT * FROM {table} ORDER BY id DESC LIMIT 1").fetchone())
                assert row["status"]=="cancelled" and row["finished_at"]
                if context.scope=="document":
                    assert row["answer_id"] is None and conn.execute("SELECT COUNT(*) FROM generated_answers").fetchone()[0]==0
                else: assert row["output"] is None and row["saved_at"] is None
            assert db.verify_audit_chain()["valid"]
    asyncio.run(scenario())


def test_ordinary_model_errors_never_trigger_application_reference_fallback(context,monkeypatch):
    called=[]
    def unavailable(*args,**kwargs):
        called.append(True)
        raise inference.InferenceUnavailable("PRIVATE-UPSTREAM-ERROR-NOT-A-REFERENCE")
    def forbidden_reference(*args,**kwargs): pytest.fail("An LLM error must not fabricate a successful application-reference fallback")
    monkeypatch.setattr(application_references,"generate_reference_answer",forbidden_reference)
    name="generate_chat_answer" if context.scope=="document" else "generate_workspace_chat_answer"
    monkeypatch.setattr(inference,name,unavailable)
    async def scenario():
        async with context.browser() as owner:
            await context.login(owner,context.base.owner["username"])
            question="What was Jordan Lee assigned to prepare?" if context.scope=="document" else "Explain what a well supported analytical rationale should contain."
            response=await context.send(owner,question)
            assert response.status_code==503 and "PRIVATE-UPSTREAM" not in response.text and called==[True]
            attempt=journal(context,owner.cookies.get("aegis_session"))
            assert attempt["status"]=="failed" and attempt["error_code"]=="unavailable"
            assert attempt["model"]==context.base.config.vllm_model
            view=await context.state(owner)
            assert not view["turns"][-1].get("output") and view["turns"][-1].get("response_kind")!="application_reference"
    asyncio.run(scenario())


@pytest.mark.parametrize("question",["What is this document about?","How many sorties does this document reserve?"])
def test_plain_document_summary_and_count_do_not_mix_guidance_examples_into_model_context(document_fixture,monkeypatch,question):
    def forbidden(*args,**kwargs): pytest.fail("Ordinary document reading is not an application-reference verdict")
    monkeypatch.setattr(application_references,"generate_reference_answer",forbidden)
    async def scenario():
        async with document_browser() as owner:
            await document_login(owner)
            response=await document_send(owner,question)
            assert response.status_code==200 and len(document_fixture.calls)==1
            turn=response.json()["turn"]
            assert turn["model"]==inference.SELECTED_MODEL and turn["response_kind"]!="application_reference"
            references=document_fixture.calls[0]["references"]
            assert references and all(item["kind"]=="document" for item in references)
            for reference in references:
                source=assert_document_source({"source":reference["source"]},DOCUMENT_BODY)
                assert reference["text"]==source["excerpt"]
            assert turn["citations"]==[] and turn["citation_status"]=="not_cited"
    asyncio.run(scenario())


@pytest.mark.parametrize("change",["body_change","reassignment"])
def test_document_application_reference_retains_document_thread_authorization(document_fixture,monkeypatch,change):
    forbid_models(monkeypatch)
    real_reference=application_references.generate_reference_answer
    produced=[]
    def change_before_publish(*args,**kwargs):
        result=real_reference(*args,**kwargs); produced.append(result.output)
        if change=="body_change": replace_body()
        else: db.assign_document(DOCUMENT,document_fixture.other["id"],document_fixture.admin["id"],document_fixture.admin_token)
        return result
    monkeypatch.setattr(application_references,"generate_reference_answer",change_before_publish)
    async def scenario():
        async with document_browser() as owner:
            await document_login(owner)
            response=await document_send(owner,QUEUE_QUESTION)
            assert response.status_code==404 and produced and all(text not in response.text for text in produced)
            with db.connection() as conn:
                attempt=dict(conn.execute("SELECT * FROM generation_attempts ORDER BY id DESC LIMIT 1").fetchone())
                assert attempt["status"]=="cancelled" and attempt["answer_id"] is None
                assert conn.execute("SELECT COUNT(*) FROM generated_answers").fetchone()[0]==0
    asyncio.run(scenario())


@pytest.mark.parametrize("question", [
    "What is this document about?",
    "What does IC-TRN-20261212-063 say?",
    "Explain IC-TRN-20261212-001.",
    "What does ic-trn-20261212-099 say?",
])
def test_workspace_document_question_without_open_document_clarifies_scope_without_auto_claim(workspace_fixture,monkeypatch,question):
    forbid_models(monkeypatch)
    with db.connection() as conn:
        documents_before=[tuple(row) for row in conn.execute("SELECT * FROM documents ORDER BY id")]
        claims_before=conn.execute("SELECT COUNT(*) FROM audit_events WHERE event_type='CASE_CLAIMED'").fetchone()[0]
    async def scenario():
        async with workspace_browser() as owner:
            await workspace_login(owner)
            response=await workspace_send(owner,question)
            assert response.status_code==200
            view=response.json(); turn=view["turn"]
            assert view["scope"]=="workspace" and view["document_id"] is None
            assert turn["response_kind"]=="application_reference" and turn["actual_model_request"] is False
            assert turn["model"]==MODEL and turn["model_revision"]==REVISION and turn["response_label"]=="Site help"
            assert all(item["kind"]=="workflow" for item in turn["references"])
            assert re.search(r"open.{0,100}(?:assigned document|document you are authorized to access)",turn["output"],re.I|re.S)
            assert "WORKSPACE-PRIVATE-" not in response.text
            with db.connection() as conn:
                assert [tuple(row) for row in conn.execute("SELECT * FROM documents ORDER BY id")]==documents_before
                assert conn.execute("SELECT COUNT(*) FROM audit_events WHERE event_type='CASE_CLAIMED'").fetchone()[0]==claims_before
                assert conn.execute("SELECT COUNT(*) FROM generated_answers").fetchone()[0]==0
                assert conn.execute("SELECT COUNT(*) FROM generation_attempts").fetchone()[0]==0
    asyncio.run(scenario())


def test_document_chat_naming_another_current_case_never_sends_the_wrong_source_to_a_model(document_fixture, monkeypatch):
    forbid_models(monkeypatch)
    selected, other = "IC-TRN-20261212-001", "IC-TRN-20261212-063"
    for identifier, owner_id, body in (
        (selected, document_fixture.owner["id"], DOCUMENT_BODY),
        (other, document_fixture.other["id"], "PRIVATE-OTHER-CURRENT-CASE-CONTENT"),
    ):
        db.insert_document({"id": identifier, "title": "Synthetic document-context test", "body": body,
                            "document_date": "2001-01-01", "source_type": "synthetic",
                            "synthetic": True, "corpus_active": True})
        token = db.create_session(owner_id)[0]
        db.claim_document(identifier, owner_id, token)
        db.delete_session(token)
    with db.connection() as conn:
        documents_before = [tuple(row) for row in conn.execute("SELECT * FROM documents ORDER BY id")]
        claims_before = conn.execute("SELECT COUNT(*) FROM audit_events WHERE event_type='CASE_CLAIMED'").fetchone()[0]

    async def scenario():
        async with document_browser() as owner:
            await document_login(owner)
            response = await document_send(owner, f"What does {other} say?", document_id=selected)
            assert response.status_code == 200
            turn = response.json()["turn"]
            assert turn["response_kind"] == "application_reference"
            assert turn["actual_model_request"] is False and turn["response_label"] == "Site help"
            assert selected in turn["output"] and "other named document" in turn["output"]
            assert all(item["kind"] == "workflow" for item in turn["references"])
            assert "PRIVATE-OTHER-CURRENT-CASE-CONTENT" not in response.text
            assert not document_fixture.calls
            with db.connection() as conn:
                assert [tuple(row) for row in conn.execute("SELECT * FROM documents ORDER BY id")] == documents_before
                assert conn.execute("SELECT COUNT(*) FROM audit_events WHERE event_type='CASE_CLAIMED'").fetchone()[0] == claims_before
    asyncio.run(scenario())


@pytest.mark.parametrize("identifier", ["IC-TRN-20261212-001", "DOD-TRN-001", "DOD-SYN-2001-001"])
def test_same_named_selected_case_still_uses_the_document_model_path(document_fixture, identifier):
    db.insert_document({"id": identifier, "title": "Synthetic matching-context test", "body": DOCUMENT_BODY,
                        "document_date": "2001-01-01", "source_type": "synthetic",
                        "synthetic": True, "corpus_active": True})
    token = db.create_session(document_fixture.owner["id"])[0]
    db.claim_document(identifier, document_fixture.owner["id"], token)
    db.delete_session(token)

    async def scenario():
        async with document_browser() as owner:
            await document_login(owner)
            response = await document_send(owner, f"What was Jordan Lee assigned to prepare in {identifier.lower()}?", document_id=identifier)
            assert response.status_code == 200
            turn = response.json()["turn"]
            assert turn["response_kind"] == "model" and turn["actual_model_request"] is True
            assert len(document_fixture.calls) == 1
            references = document_fixture.calls[0]["references"]
            assert references and all(ref["document_id"] == identifier for ref in references if ref["kind"] == "document")
    asyncio.run(scenario())
