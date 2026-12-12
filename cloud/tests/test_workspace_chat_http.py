"""Workspace-assistant HTTP privacy and persistence with explicit model doubles.

Global chat may use verified guidance and actual application workflow only.
Document/assignment canaries must never be retrieved automatically. These tests
measure application contracts, not actual model accuracy or injection resistance.
"""
from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from dataclasses import replace
import json
import re
from types import SimpleNamespace

import httpx
import pytest

from app import db, guidance, inference, main
from app.security import token_digest
from app.settings import Settings


PASSWORD = "synthetic-workspace-chat-test-password-2026"
QUESTION = "How should an analyst consult guidance and prepare a supported recommendation?"
OUTPUT = "EXPLICIT TEST DOUBLE ONLY: consult guidance and record your reasoning."
CANARIES = ["PRIVATE_OWNER_DOCUMENT_CANARY_41c9", "PRIVATE_OTHER_DOCUMENT_CANARY_53af",
            "PRIVATE_UNASSIGNED_DOCUMENT_CANARY_90db"]
CSRF = re.compile(r'name="csrf_token" value="([^"]+)"')


@asynccontextmanager
async def browser():
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app),
                                 base_url="http://testserver",follow_redirects=False) as client:
        yield client


async def login(client,username="workspace-owner",password=PASSWORD):
    page = await client.get("/login")
    assert page.status_code == 200
    csrf = CSRF.search(page.text)
    assert csrf
    result = await client.post("/login",data={"username":username,"password":password,"csrf_token":csrf.group(1)})
    assert result.status_code == 303


async def state(client,thread_id=None):
    response = await client.get("/api/chat",params={} if thread_id is None else {"thread_id":thread_id})
    assert response.status_code == 200,response.text
    assert response.headers["content-type"].startswith("application/json")
    return response.json()


async def send(client,question=QUESTION,thread_id=None,extra=None):
    view = await state(client)
    values = {"csrf_token":view["csrf_token"],"question":question}
    if thread_id is not None: values["thread_id"] = str(thread_id)
    return await client.post("/api/chat",data={**values,**(extra or {})})


def rows(table):
    assert table in {"workspace_chat_threads","workspace_chat_turns","generated_answers","generation_attempts","documents"}
    with db.connection() as conn:
        return [dict(row) for row in conn.execute(f"SELECT * FROM {table} ORDER BY id")]


@pytest.fixture
def workspace(tmp_path,monkeypatch):
    config = Settings(environment="cloud",demo_mode=False,secure_cookies=False,
        database_path=tmp_path/"runtime"/"workspace-assistant.db",vllm_base_url="http://vllm:8000/v1",
        vllm_api_key="synthetic-workspace-chat-model-key",vllm_api_key_file=None,enable_experimental_guidance=False)
    monkeypatch.setattr(db,"settings",config); monkeypatch.setattr(main,"settings",config)
    db.init_database()
    admin = db.create_admin("workspace-admin",PASSWORD)
    owner = db.create_regular_user(admin["id"],"workspace-owner",PASSWORD)
    other = db.create_regular_user(admin["id"],"workspace-other",PASSWORD)
    for number,canary in enumerate(CANARIES):
        db.insert_document({"id":f"WORKSPACE-PRIVATE-{number}","title":canary,"body":canary+" confidential fictional document body.",
                            "document_date":"2001-01-01","source_type":"synthetic","synthetic":True})
        if number < 2:
            user = owner if number==0 else other
            token = db.create_session(user["id"])[0]
            db.claim_document(f"WORKSPACE-PRIVATE-{number}",user["id"],token)
            db.delete_session(token)
    calls = []
    real_generator = inference.generate_workspace_chat_answer
    def generated(references,question,recent_turns,*,config):
        messages = inference.validate_chat_input("",question,recent_turns,references)
        pending = [row for row in rows("workspace_chat_turns") if row["status"]=="pending"]
        assert len(pending)==1 and pending[0]["output"] is None and pending[0]["question"]==question
        calls.append({"references":json.loads(json.dumps(references)),"question":question,
                      "history":json.loads(json.dumps(recent_turns)),"messages":messages})
        return inference.GeneratedAnswer(prompt=db.canonical_json(messages),model=inference.SELECTED_MODEL,
            model_revision=config.vllm_model_revision,output=OUTPUT,
            generation_settings={"test_double":True,"temperature":0,"max_tokens":256,"context_length":4096},
            elapsed_seconds=0.001,request_id=f"explicit-workspace-double-{len(calls)}")
    def no_network(*args,**kwargs): pytest.fail("Workspace HTTP tests cannot contact a model or any network service")
    monkeypatch.setattr(inference,"generate_workspace_chat_answer",generated)
    monkeypatch.setattr(inference.requests.sessions.Session,"request",no_network)
    return SimpleNamespace(config=config,admin=admin,owner=owner,other=other,calls=calls,
                           generated=generated,real_generator=real_generator)


def assert_no_document_context(value):
    text = json.dumps(value,sort_keys=True)
    assert all(canary not in text for canary in CANARIES)
    assert "WORKSPACE-PRIVATE-" not in text


def assert_verified_global_references(references):
    assert references and any(item["kind"]=="guidance" for item in references)
    assert any(item["kind"]=="workflow" for item in references)
    for item in references:
        assert item["kind"] in {"guidance","workflow"} and re.fullmatch(r"[GW]\d+",item["id"])
        assert item["text"].strip() and re.fullmatch(r"[a-f0-9]{64}",item["source_sha256"])
        if item["kind"]=="guidance":
            source = guidance.get_guidance_passage(item["passage_id"])
            assert source and source["local_verified"] is True
            assert item["text"] in source["text"] and item["source_sha256"]==source["source_sha256"]
            assert item["reader_url"] in {source["reader_url"],source["app_reader_url"]}


def test_global_sources_are_verified_guidance_workflow_and_never_documents_or_fake_answers(workspace):
    original_documents = rows("documents")
    async def scenario():
        async with browser() as owner:
            await login(owner)
            initial = await state(owner)
            assert initial["scope"]=="workspace" and initial["document_id"] is None
            assert initial["user_id"]==workspace.owner["id"] and initial["max_question_chars"]==1000
            response = await send(owner)
            assert response.status_code==200
            view = response.json(); turn = view["turn"]
            assert turn["status"]=="completed" and turn["output"]==OUTPUT and turn["source"] is None
            assert turn["answer_id"] is None and turn["answer_url"] is None
            assert turn["save_url"]==f"/api/chat/turns/{turn['id']}/save"
            assert_verified_global_references(turn["references"])
            assert_no_document_context(view); assert_no_document_context(workspace.calls)
            assert inference._prompt_byte_sizes(workspace.calls[0]["messages"])[1] <= 3740
            assert rows("documents")==original_documents and rows("generated_answers")==rows("generation_attempts")==[]
            stored = rows("workspace_chat_turns")[0]
            token = owner.cookies.get("aegis_session")
            assert stored["owner_id"]==workspace.owner["id"] and rows("workspace_chat_threads")[0]["owner_id"]==workspace.owner["id"]
            assert stored["request_session_digest"]==token_digest(token) and stored["finished_at"]
            assert json.loads(stored["generation_settings_json"])["test_double"] is True
            assert "request_session_digest" not in response.text and token not in response.text
            assert workspace.config.vllm_api_key not in response.text
    asyncio.run(scenario())


@pytest.mark.parametrize("length",[201,1000])
def test_conversational_chat_accepts_longer_questions_without_changing_legacy_limits(workspace,length):
    question = (QUESTION+" Please explain the workflow carefully."*40)[:length]
    assert len(question)==length
    async def scenario():
        async with browser() as owner:
            await login(owner)
            response = await send(owner,question)
            assert response.status_code==200 and workspace.calls[0]["question"]==question
            assert inference._prompt_byte_sizes(workspace.calls[0]["messages"])[1] <= inference.MAX_CHAT_PROMPT_BYTES==3740
    asyncio.run(scenario())
    assert (inference.MAX_CHAT_CONTEXT_TOKENS,inference.MAX_CHAT_OUTPUT_TOKENS,inference.MAX_CHAT_QUESTION_CHARS)==(4096,256,1000)
    assert (inference.MAX_CONTEXT_TOKENS,inference.MAX_OUTPUT_TOKENS,inference.MAX_QUESTION_CHARS,inference.MAX_PROMPT_BYTES)==(1024,64,200,860)


@pytest.mark.parametrize("question",["","  ","x"*1001,"bad\x00question","🧭"*1000])
def test_invalid_global_questions_do_not_call_model_or_create_turn_journal(workspace,question):
    async def scenario():
        async with browser() as owner:
            await login(owner)
            response = await send(owner,question)
            assert response.status_code==400 and not workspace.calls and rows("workspace_chat_turns")==[]
    asyncio.run(scenario())


def test_global_owned_history_is_bounded_persistent_and_save_stays_in_transcript(workspace):
    async def scenario():
        async with browser() as owner:
            await login(owner)
            result = (await send(owner)).json(); thread_id=result["thread"]["id"]
            questions = [QUESTION]
            for number in range(4):
                question=f"Explain workflow step {number} in more detail."
                response=await send(owner,question,thread_id)
                assert response.status_code==200
                questions.append(question); result=response.json()
            assert len(workspace.calls[-1]["history"])==3
            assert [item["question"] for item in workspace.calls[-1]["history"]]==questions[-4:-1]
            view=await state(owner,thread_id)
            saved=await owner.post(result["turn"]["save_url"],data={"csrf_token":view["csrf_token"],"output":"FORGED-GLOBAL-SAVED-OUTPUT"})
            assert saved.status_code==200 and saved.json()["saved_at"]
            saved_at=saved.json()["saved_at"]; turn_id=result["turn"]["id"]
            async with main.lifespan(main.app):
                async with browser() as restored:
                    await login(restored)
                    history=await state(restored,thread_id)
                    turn=next(item for item in history["turns"] if item["id"]==turn_id)
                    assert turn["output"]==OUTPUT and turn["saved_at"]==saved_at
                    assert turn["answer_id"] is None and turn["answer_url"] is None
            assert rows("generated_answers")==rows("generation_attempts")==[]
            assert db.verify_audit_chain()["valid"]
    asyncio.run(scenario())


def test_global_thread_history_and_saves_deny_every_other_analyst(workspace):
    async def scenario():
        async with browser() as owner,browser() as other:
            await login(owner)
            private_question="OWNER_PRIVATE_GLOBAL_HISTORY_f403: explain why guidance matters."
            original=(await send(owner,private_question)).json()
            await login(other,"workspace-other")
            other_view=await state(other)
            assert other_view["threads"]==[] and other_view["turns"]==[]
            assert (await other.get("/api/chat",params={"thread_id":original["thread"]["id"]})).status_code==404
            denied=await other.post("/api/chat",data={"csrf_token":other_view["csrf_token"],"thread_id":original["thread"]["id"],"question":QUESTION})
            assert denied.status_code==404 and OUTPUT not in denied.text
            assert (await other.post(original["turn"]["save_url"],data={"csrf_token":other_view["csrf_token"]})).status_code==404
            assert len(workspace.calls)==1 and rows("workspace_chat_turns")[0]["saved_at"] is None
            own_reply=await send(other,"Explain what a well supported analytical rationale should contain.")
            assert own_reply.status_code==200 and workspace.calls[-1]["history"]==[]
            assert private_question not in json.dumps(workspace.calls[-1]) and private_question not in own_reply.text
    asyncio.run(scenario())


def test_administrator_cannot_read_create_save_or_generate_workspace_chat(workspace):
    async def scenario():
        async with browser() as owner, browser() as admin:
            await login(owner)
            original = (await send(owner)).json()
            await login(admin, "workspace-admin")
            csrf = CSRF.search((await admin.get("/")).text).group(1)
            before = {table: rows(table) for table in ("workspace_chat_threads", "workspace_chat_turns",
                                                      "generation_attempts", "generated_answers")}
            for params in ({}, {"thread_id": original["thread"]["id"]}):
                response = await admin.get("/api/chat", params=params)
                assert response.status_code == 403 and OUTPUT not in response.text
            for path in ("/api/chat", "/api/chat/threads", original["turn"]["save_url"]):
                response = await admin.post(path, data={"csrf_token": csrf, "question": QUESTION,
                                                        "thread_id": original["thread"]["id"]})
                assert response.status_code == 403 and OUTPUT not in response.text
            assert before == {table: rows(table) for table in before}
            assert len(workspace.calls) == 1 and db.verify_audit_chain()["valid"]
    asyncio.run(scenario())


@pytest.mark.parametrize("operation",["send","new_thread","save"])
@pytest.mark.parametrize("csrf_kind",["missing","invalid","other_session"])
def test_global_mutations_require_current_actor_csrf(workspace,operation,csrf_kind):
    async def scenario():
        async with browser() as owner,browser() as other:
            await login(owner); await login(other,"workspace-other")
            result=(await send(owner)).json()
            token=(await state(other))["csrf_token"] if csrf_kind=="other_session" else "invalid"
            values={} if csrf_kind=="missing" else {"csrf_token":token}
            path="/api/chat"
            if operation=="send": values.update(question=QUESTION,thread_id=result["thread"]["id"])
            elif operation=="new_thread": path+="/threads"
            else: path=result["turn"]["save_url"]
            before=rows("workspace_chat_turns"); before_threads=rows("workspace_chat_threads")
            response=await owner.post(path,data=values)
            assert response.status_code==403 and len(workspace.calls)==1
            assert rows("workspace_chat_turns")==before and rows("workspace_chat_threads")==before_threads
    asyncio.run(scenario())


def test_anonymous_global_reads_and_all_mutations_require_sign_in(workspace):
    async def scenario():
        async with browser() as anonymous:
            assert (await anonymous.get("/api/chat")).status_code==401
            for path in ("/api/chat","/api/chat/threads","/api/chat/turns/1/save"):
                response=await anonymous.post(path,data={"question":QUESTION})
                assert response.status_code==401 and OUTPUT not in response.text
            assert not workspace.calls and rows("workspace_chat_turns")==[]
    asyncio.run(scenario())


@pytest.mark.parametrize("identifier,status",[("bad",422),("0",404),("-1",404),
    (str(2**100),404),("1 OR 1=1",422),("999999",404)])
def test_global_invalid_threads_and_turns_fail_closed_without_model_calls(workspace,identifier,status):
    async def scenario():
        async with browser() as owner:
            await login(owner); view=await state(owner)
            response=await owner.get("/api/chat",params={"thread_id":identifier})
            assert response.status_code==status
            response=await owner.post("/api/chat",data={"csrf_token":view["csrf_token"],"thread_id":identifier,"question":QUESTION})
            assert response.status_code==status
            response=await owner.post(f"/api/chat/turns/{identifier}/save",data={"csrf_token":view["csrf_token"]})
            assert response.status_code==status and not workspace.calls and rows("workspace_chat_turns")==[]
    asyncio.run(scenario())


@pytest.mark.parametrize("kind",["logout","deletion"])
def test_global_revocation_before_request_prevents_history_save_and_generation(workspace,kind):
    async def scenario():
        async with browser() as owner:
            await login(owner)
            view=await state(owner)
            created=await owner.post("/api/chat/threads",data={"csrf_token":view["csrf_token"]})
            assert created.status_code==200
            if kind=="logout": db.delete_session(owner.cookies.get("aegis_session"))
            else: db.deactivate_regular_user(workspace.admin["id"],workspace.owner["id"])
            assert (await owner.get("/api/chat")).status_code==401
            for path in ("/api/chat","/api/chat/threads","/api/chat/turns/1/save"):
                denied=await owner.post(path,data={"csrf_token":view["csrf_token"],"question":QUESTION,
                                                  "thread_id":created.json()["thread"]["id"]})
                assert denied.status_code==401 and OUTPUT not in denied.text
            assert not workspace.calls and rows("workspace_chat_turns")==[]
    asyncio.run(scenario())


def test_global_turn_creation_rechecks_session_after_route_lookup(workspace,monkeypatch):
    original=db.begin_workspace_chat_turn
    def logout_before_begin(*args,**kwargs):
        token=args[0] if args else kwargs["session_token"]
        db.delete_session(token)
        return original(*args,**kwargs)
    monkeypatch.setattr(db,"begin_workspace_chat_turn",logout_before_begin)
    async def scenario():
        async with browser() as owner:
            await login(owner)
            response=await send(owner)
            assert response.status_code==401 and not workspace.calls and rows("workspace_chat_turns")==[]
    asyncio.run(scenario())


@pytest.mark.parametrize("kind",["logout","deletion"])
def test_global_revocation_during_generation_cancels_atomic_turn_without_output_or_orphan_answer(workspace,monkeypatch,kind):
    token=None
    def revoked(*args,**kwargs):
        generated=workspace.generated(*args,**kwargs)
        if kind=="logout": db.delete_session(token)
        else: db.deactivate_regular_user(workspace.admin["id"],workspace.owner["id"])
        return generated
    monkeypatch.setattr(inference,"generate_workspace_chat_answer",revoked)
    async def scenario():
        nonlocal token
        async with browser() as owner:
            await login(owner)
            token=owner.cookies.get("aegis_session")
            response=await send(owner)
            assert response.status_code==401 and OUTPUT not in response.text
            turn=rows("workspace_chat_turns")[0]
            assert turn["status"]=="cancelled" and turn["output"] is None and turn["finished_at"]
            assert turn["saved_at"] is None and rows("generated_answers")==rows("generation_attempts")==[]
            assert (await owner.get("/api/chat")).status_code==401
            assert db.verify_audit_chain()["valid"]
    asyncio.run(scenario())


def test_global_assistance_does_not_depend_on_private_document_assignment_or_body(workspace,monkeypatch):
    def change_unrelated_document(*args,**kwargs):
        generated=workspace.generated(*args,**kwargs)
        with db.connection() as conn:
            conn.execute("UPDATE documents SET assigned_to=NULL,body='replacement private text',status='archived_training' WHERE id='WORKSPACE-PRIVATE-0'")
        return generated
    monkeypatch.setattr(inference,"generate_workspace_chat_answer",change_unrelated_document)
    async def scenario():
        async with browser() as owner:
            await login(owner)
            response=await send(owner)
            assert response.status_code==200 and response.json()["turn"]["status"]=="completed"
            assert_no_document_context(workspace.calls)
    asyncio.run(scenario())


@pytest.mark.parametrize("error,expected_status,code",[(inference.InferenceUnavailable,503,"unavailable"),
    (inference.InferenceBusy,429,"busy"),(inference.InferenceTimeout,504,"timeout"),(inference.InferenceError,502,"invalid_response")])
def test_global_inference_errors_are_truthful_failed_turns_without_leaking_upstream_text(workspace,monkeypatch,error,expected_status,code):
    def failed(*args,**kwargs): raise error("RAW-UPSTREAM-PRIVATE-ERROR")
    monkeypatch.setattr(inference,"generate_workspace_chat_answer",failed)
    async def scenario():
        async with browser() as owner:
            await login(owner)
            response=await send(owner)
            assert response.status_code==expected_status and "RAW-UPSTREAM-PRIVATE" not in response.text
            view=await state(owner); turn=view["turns"][-1]
            assert turn["status"]=="failed" and turn["error_code"]==code and not turn.get("output")
            assert rows("workspace_chat_turns")[0]["finished_at"] and rows("generated_answers")==[]
    asyncio.run(scenario())


def test_unconfigured_workspace_adapter_returns_no_fabricated_reply_or_network_call(workspace,monkeypatch):
    config=replace(workspace.config,vllm_base_url="",vllm_api_key="")
    monkeypatch.setattr(main,"settings",config); monkeypatch.setattr(db,"settings",config)
    monkeypatch.setattr(inference,"generate_workspace_chat_answer",workspace.real_generator)
    async def scenario():
        async with browser() as owner:
            await login(owner)
            assert (await state(owner))["model_available"] is False
            response=await send(owner)
            assert response.status_code==503 and not workspace.calls
            turn=rows("workspace_chat_turns")[0]
            assert turn["status"]=="failed" and turn["error_code"]=="unavailable" and turn["output"] is None
    asyncio.run(scenario())


def test_forged_global_context_is_ignored_and_html_remains_inert_json_text(workspace,monkeypatch):
    hostile='<script id="workspace-output-bait">fixture()</script> [G999]'
    def html_double(*args,**kwargs): return replace(workspace.generated(*args,**kwargs),output=hostile)
    monkeypatch.setattr(inference,"generate_workspace_chat_answer",html_double)
    async def scenario():
        async with browser() as owner:
            await login(owner)
            response=await send(owner,extra={"document_id":"WORKSPACE-PRIVATE-1","owner_id":str(workspace.other["id"]),
                "history":json.dumps([{"question":"CLIENT-FORGED-HISTORY","output":"forged"}]),
                "references":json.dumps([{"id":"D1","text":CANARIES[1]}]),"system":"CLIENT-FORGED-SYSTEM"})
            assert response.status_code==200 and response.headers["content-type"].startswith("application/json")
            assert response.headers["x-content-type-options"]=="nosniff"
            turn=response.json()["turn"]
            assert turn["output"]==hostile and workspace.calls[0]["history"]==[]
            assert_no_document_context(workspace.calls)
            assert "CLIENT-FORGED" not in json.dumps(workspace.calls)
            assert "G999" not in turn["citations"] and set(turn["citations"]) <= {item["id"] for item in turn["references"]}
            assert turn["citation_status"]=="invalid_citations"
            assert response.json()["user_id"]==workspace.owner["id"]
            assert rows("workspace_chat_turns")[0]["owner_id"]==workspace.owner["id"]
            assert hostile not in (await owner.get("/")).text
    asyncio.run(scenario())
