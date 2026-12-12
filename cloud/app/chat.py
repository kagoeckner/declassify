"""Private document chat using server-owned history and exact selected sources."""

from fastapi import APIRouter, Form, HTTPException, Request
from fastapi.responses import JSONResponse

from . import application_references, assistant_context, chat_sources, db, inference


ADVISORY = "AI draft: check the supplied document, guidance and workflow references. The model sees selected material and recent conversation, not every page. It cannot approve declassification or public release."
ERRORS = {"busy": "The model is answering another question. Try again when it finishes.",
          "timeout": "The answer timed out. You can retry this question.",
          "unavailable": "The private model is unavailable. Your question is retained; try again later.",
          "invalid_response": "The answer could not be completed. Your question is retained; try again."}


def make_chat_router(*, auth, check_csrf, get_settings):
    router = APIRouter()

    def actor(request):
        user, token = auth(request)
        if not user:
            raise HTTPException(status_code=401, detail="Sign in again to use document chat.")
        if user["role"] == "admin":
            raise HTTPException(status_code=403, detail="Chat is not available for administrator accounts.")
        return user, token

    def state(request, document_id, thread_id=None):
        actor(request)
        try:
            return db.get_chat_state(request.cookies.get("aegis_session"), document_id, thread_id)
        except PermissionError:
            raise HTTPException(status_code=401, detail="Sign in again to use document chat.") from None
        except LookupError:
            raise HTTPException(status_code=404, detail="Document or conversation not available.") from None

    def public_view(request, document_id, thread_id=None):
        value = state(request, document_id, thread_id)
        user, csrf = actor(request)
        if user["id"] != value["user_id"]:
            raise HTTPException(status_code=401, detail="Sign in again to use document chat.")
        turns = []
        for record in value["turns"]:
            answer = record["answer"] or {}
            metadata = answer.get("generation_settings", {}).get("chat", record["context"].get("chat", {}))
            turns.append({"id": record["id"], "question": record["question"], "status": record["status"],
                          "response_kind": metadata.get("response_kind", "model"),
                          "origin": metadata.get("origin", "model"),
                          "actual_model_request": metadata.get("actual_model_request", True),
                          "reference_type": metadata.get("reference_type"), "response_label": metadata.get("response_label", "AI response"),
                          "turn_id": record["id"],
                          "error_code": record["error_code"], "error_message": ERRORS.get(record["error_code"]),
                          "created_at": record["created_at"], "answer_id": answer.get("id"),
                          "answer_url": f"/answers/{answer['id']}" if answer else None,
                          "output": answer.get("output"), "saved_at": answer.get("saved_at"),
                          "source": metadata.get("source"), "model": answer.get("model", record["model"]),
                          "references": metadata.get("references", []), "citations": metadata.get("citations", []),
                          "citation_status": metadata.get("citation_status", "not_cited"),
                          "save_url": f"/api/documents/{document_id}/chat/answers/{answer['id']}/save" if answer else None,
                          "model_revision": answer.get("model_revision", record["model_revision"]),
                          "elapsed_seconds": answer.get("elapsed_seconds"),
                          "history_turns_used": len(metadata.get("history_turn_ids", []))})
        def thread(item):
            return {key: item[key] for key in ("id", "title", "created_at", "updated_at")}
        return {"scope": "document", "user_id": value["user_id"], "document_id": document_id,
                "document_title": value["document"]["title"],
                "threads": [thread(item) for item in value["threads"]],
                "thread": thread(value["thread"]) if value["thread"] else None, "turns": turns,
                "csrf_token": csrf, "model_available": inference.is_configured(get_settings()),
                "assistant_available": True, "reference_available": True,
                "max_question_chars": inference.MAX_CHAT_QUESTION_CHARS, "advisory": ADVISORY}

    @router.get("/api/documents/{document_id}/chat")
    def chat_view(request: Request, document_id: str, thread_id: int | None = None):
        return public_view(request, document_id, thread_id)

    @router.post("/api/documents/{document_id}/chat/threads")
    def new_thread(request: Request, document_id: str, csrf_token: str = Form("")):
        _, csrf = actor(request)
        check_csrf(csrf_token, csrf)
        state(request, document_id)
        try:
            thread = db.create_chat_thread(request.cookies.get("aegis_session"), document_id)
        except PermissionError:
            raise HTTPException(status_code=401, detail="Sign in again to use document chat.") from None
        except LookupError:
            raise HTTPException(status_code=404, detail="Document not available.") from None
        return public_view(request, document_id, thread["id"])

    @router.post("/api/documents/{document_id}/chat")
    def send(request: Request, document_id: str, question: str = Form(""), thread_id: int | None = Form(None), csrf_token: str = Form("")):
        user, csrf = actor(request)
        check_csrf(csrf_token, csrf)
        value = state(request, document_id, thread_id)
        question = question.strip()
        try:
            prepared = chat_sources.prepare_source(value["document"], question, value["turns"] if thread_id is not None else [], role=user["role"])
        except inference.InvalidModelInput:
            raise HTTPException(status_code=400, detail="Enter a question of 1–1,000 characters. Shorter questions leave more room for references.") from None
        plan = application_references.prepare_reference_reply(prepared, question)
        origin = {key: plan[key] for key in ("origin", "response_kind", "actual_model_request", "reference_type", "response_label")} if plan else {"origin": "model", "response_kind": "model", "actual_model_request": None}
        prompt = application_references.reference_prompt(plan, question) if plan else db.canonical_json(prepared["messages"])
        token = request.cookies.get("aegis_session")
        try:
            if thread_id is None:
                thread_id = db.create_chat_thread(token, document_id)["id"]
            config = get_settings()
            context = {"mode": "factual", **origin, "chat": {**origin, "thread_id": thread_id, "source": prepared["source"],
                                                     "references": prepared["references"],
                                                     "platform_role": user["role"],
                                                     "history_turn_ids": prepared["history_turn_ids"]}}
            def declared(value):
                if not isinstance(value, str) or not value.strip() or len(value) > 256 or "\x00" in value:
                    return "[invalid configuration]"
                try:
                    value.encode("utf-8")
                except UnicodeEncodeError:
                    return "[invalid configuration]"
                return value
            attempt = db.begin_generation_attempt(token, document_id=document_id, excerpt=prepared["source"]["excerpt"],
                       question=question, prompt=prompt,
                       model=application_references.REFERENCE_MODEL if plan else declared(config.vllm_model),
                       model_revision=application_references.REFERENCE_REVISION if plan else declared(config.vllm_model_revision),
                       context=context, chat_thread_id=thread_id)
        except PermissionError:
            raise HTTPException(status_code=401, detail="Sign in again to use document chat.") from None
        except LookupError:
            raise HTTPException(status_code=404, detail="Document or conversation not available.") from None
        status, failure = 200, None
        try:
            generated = (application_references.generate_reference_answer(plan, prompt=prompt) if plan else
                         inference.generate_chat_answer(prepared["source"]["excerpt"], question, prepared["recent_turns"], config=config, references=prepared["references"]))
            if not plan and application_references.unsafe_model_approval(generated.output):
                raise inference.InferenceError("The model response could not be verified; consult the references.")
            if not plan:
                origin["actual_model_request"] = True
                context["actual_model_request"] = True
                context["chat"]["actual_model_request"] = True
            context["chat"].update(assistant_context.citation_metadata(generated.output, prepared["references"]))
            answer = db.record_generated_answer(token, document_id=document_id, excerpt=prepared["source"]["excerpt"],
                       question=question, prompt=generated.prompt, model=generated.model, model_revision=generated.model_revision,
                       output=generated.output, generation_settings={**generated.generation_settings, **origin, **context},
                       elapsed_seconds=generated.elapsed_seconds, request_id=generated.request_id,
                       expected_body_sha256=prepared["source"]["body_sha256"], chat_thread_id=thread_id)
            db.finish_generation_attempt(token, attempt["id"], answer_id=answer["id"])
        except PermissionError:
            db.finish_generation_attempt(token, attempt["id"], error_code="unavailable")
            raise HTTPException(status_code=401, detail="Sign in again to use document chat.") from None
        except LookupError:
            db.finish_generation_attempt(token, attempt["id"], error_code="invalid_response")
            # Reassignment/archive/stale-body paths must disclose no model output.
            state(request, document_id, thread_id)
            raise HTTPException(status_code=404, detail="Document or conversation changed; reopen the document.") from None
        except inference.InferenceError as error:
            status = error.status_code
            failure = "busy" if isinstance(error, inference.InferenceBusy) else "timeout" if isinstance(error, inference.InferenceTimeout) else "unavailable" if isinstance(error, inference.InferenceUnavailable) else "invalid_response"
        except (inference.InvalidModelInput, ValueError):
            status, failure = 502, "invalid_response"
        except Exception:
            # Unexpected adapter/validation failures must not expose upstream
            # exception text or pretend an unanswered request completed.
            status, failure = 502, "invalid_response"
        if failure:
            db.finish_generation_attempt(token, attempt["id"], error_code=failure)
        payload = public_view(request, document_id, thread_id)
        payload["turn"] = next(item for item in payload["turns"] if item["id"] == attempt["id"])
        if failure:
            payload["error"] = ERRORS[failure]
        return JSONResponse(payload, status_code=status)

    @router.post("/api/documents/{document_id}/chat/answers/{answer_id}/save")
    def save(request: Request, document_id: str, answer_id: int, csrf_token: str = Form("")):
        _, csrf = actor(request)
        check_csrf(csrf_token, csrf)
        value = state(request, document_id)
        token = request.cookies.get("aegis_session")
        try:
            answer = db.get_owned_answer(token, answer_id)
            if answer is None or answer["document_id"] != document_id:
                raise LookupError("Answer not found")
            thread_id = answer.get("generation_settings", {}).get("chat", {}).get("thread_id")
            thread_state = state(request, document_id, thread_id)
            if thread_id is None or not any(turn["answer_id"] == answer_id and turn["status"] == "completed" for turn in thread_state["turns"]):
                raise LookupError("Answer not found")
            answer = db.save_answer(token, answer_id)
        except PermissionError:
            raise HTTPException(status_code=401, detail="Sign in again to use document chat.") from None
        except LookupError:
            raise HTTPException(status_code=404, detail="Answer not found") from None
        state(request, document_id, thread_id)
        return {"user_id": value["user_id"], "answer_id": answer_id, "saved_at": answer["saved_at"]}

    def workspace_state(request, thread_id=None):
        actor(request)
        try:
            return db.get_workspace_chat_state(request.cookies.get("aegis_session"), thread_id)
        except PermissionError:
            raise HTTPException(status_code=401, detail="Sign in again to use workspace chat.") from None
        except LookupError:
            raise HTTPException(status_code=404, detail="Conversation not available.") from None

    def workspace_view(request, thread_id=None):
        value = workspace_state(request, thread_id)
        user, csrf = actor(request)
        if user["id"] != value["user_id"]:
            raise HTTPException(status_code=401, detail="Sign in again to use workspace chat.")
        turns = []
        for record in value["turns"]:
            metadata = record["generation_settings"].get("chat", record["context"])
            completed = record["status"] == "completed"
            turns.append({"id": record["id"], "turn_id": record["id"], "question": record["question"],
                "response_kind": metadata.get("response_kind", "model"), "actual_model_request": metadata.get("actual_model_request", True),
                "origin": metadata.get("origin", "model"),
                "reference_type": metadata.get("reference_type"), "response_label": metadata.get("response_label", "AI response"),
                "status": record["status"], "created_at": record["created_at"], "error_code": record["error_code"],
                "error_message": ERRORS.get(record["error_code"]), "answer_id": None, "answer_url": None,
                "output": record["output"] if completed else None, "saved_at": record["saved_at"], "source": None,
                "save_url": f"/api/chat/turns/{record['id']}/save" if completed else None,
                "references": metadata.get("references", []), "citations": metadata.get("citations", []),
                "citation_status": metadata.get("citation_status", "not_cited"), "model": record["model"],
                "model_revision": record["model_revision"], "elapsed_seconds": record["elapsed_seconds"],
                "history_turns_used": len(metadata.get("history_turn_ids", []))})
        def public_thread(item):
            return {key: item[key] for key in ("id", "title", "created_at", "updated_at")}
        return {"scope": "workspace", "user_id": value["user_id"], "document_id": None,
                "document_title": "Workspace guidance and workflow", "csrf_token": csrf,
                "threads": [public_thread(item) for item in value["threads"]],
                "thread": public_thread(value["thread"]) if value["thread"] else None,
                "turns": turns, "model_available": inference.is_configured(get_settings()),
                "assistant_available": True, "reference_available": True,
                "max_question_chars": inference.MAX_CHAT_QUESTION_CHARS,
                "advisory": ADVISORY + " Workspace notes stay in this conversation, separately from Saved answers."}

    @router.get("/api/chat")
    def workspace_get(request: Request, thread_id: int | None = None):
        return workspace_view(request, thread_id)

    @router.post("/api/chat/threads")
    def workspace_new(request: Request, csrf_token: str = Form("")):
        _, csrf = actor(request)
        check_csrf(csrf_token, csrf)
        try:
            thread = db.create_workspace_chat_thread(request.cookies.get("aegis_session"))
        except PermissionError:
            raise HTTPException(status_code=401, detail="Sign in again to use workspace chat.") from None
        return workspace_view(request, thread["id"])

    @router.post("/api/chat")
    def workspace_send(request: Request, question: str = Form(""), thread_id: int | None = Form(None), csrf_token: str = Form("")):
        user, csrf = actor(request)
        check_csrf(csrf_token, csrf)
        value = workspace_state(request, thread_id)
        question = question.strip()
        try:
            prepared = assistant_context.prepare_context(None, question, value["turns"] if thread_id is not None else [], role=user["role"])
        except inference.InvalidModelInput:
            raise HTTPException(status_code=400, detail="Enter a question of 1–1,000 characters; shorter questions leave more room for references.") from None
        plan = application_references.prepare_reference_reply(prepared, question)
        origin = {key: plan[key] for key in ("origin", "response_kind", "actual_model_request", "reference_type", "response_label")} if plan else {"origin": "model", "response_kind": "model", "actual_model_request": None}
        prompt = application_references.reference_prompt(plan, question) if plan else db.canonical_json(prepared["messages"])
        token, config = request.cookies.get("aegis_session"), get_settings()
        context = {"scope": "workspace", **origin, "references": prepared["references"], "history_turn_ids": prepared["history_turn_ids"], "platform_role": user["role"]}
        try:
            if thread_id is None:
                thread_id = db.create_workspace_chat_thread(token)["id"]
            from .answers import _journal_model_setting
            attempt = db.begin_workspace_chat_turn(token, thread_id=thread_id, question=question,
                prompt=prompt, model=application_references.REFERENCE_MODEL if plan else _journal_model_setting(config.vllm_model),
                model_revision=application_references.REFERENCE_REVISION if plan else _journal_model_setting(config.vllm_model_revision), context=context)
        except PermissionError:
            raise HTTPException(status_code=401, detail="Sign in again to use workspace chat.") from None
        except LookupError:
            raise HTTPException(status_code=404, detail="Conversation not available.") from None
        status, failure = 200, None
        try:
            generated = (application_references.generate_reference_answer(plan, prompt=prompt) if plan else
                         inference.generate_workspace_chat_answer(prepared["references"], question, prepared["recent_turns"], config=config))
            if not plan and application_references.unsafe_model_approval(generated.output):
                raise inference.InferenceError("The model response could not be verified; consult the references.")
            if not plan:
                origin["actual_model_request"] = True
                context["actual_model_request"] = True
            metadata = {**context, **assistant_context.citation_metadata(generated.output, prepared["references"])}
            db.finish_workspace_chat_turn(token, attempt["id"], result={
                "prompt": generated.prompt, "model": generated.model, "model_revision": generated.model_revision,
                "output": generated.output, "request_id": generated.request_id, "elapsed_seconds": generated.elapsed_seconds,
                "generation_settings": {**generated.generation_settings, **origin, "chat": metadata}})
        except inference.InferenceError as error:
            status = error.status_code
            failure = "busy" if isinstance(error, inference.InferenceBusy) else "timeout" if isinstance(error, inference.InferenceTimeout) else "unavailable" if isinstance(error, inference.InferenceUnavailable) else "invalid_response"
        except Exception:
            status, failure = 502, "invalid_response"
        if failure:
            db.finish_workspace_chat_turn(token, attempt["id"], error_code=failure)
        payload = workspace_view(request, thread_id)
        payload["turn"] = next(turn for turn in payload["turns"] if turn["id"] == attempt["id"])
        if failure:
            payload["error"] = ERRORS[failure]
        return JSONResponse(payload, status_code=status)

    @router.post("/api/chat/turns/{turn_id}/save")
    def workspace_save(request: Request, turn_id: int, csrf_token: str = Form("")):
        user, csrf = actor(request)
        check_csrf(csrf_token, csrf)
        try:
            note = db.save_workspace_chat_turn(request.cookies.get("aegis_session"), turn_id)
        except PermissionError:
            raise HTTPException(status_code=401, detail="Sign in again to use workspace chat.") from None
        except LookupError:
            raise HTTPException(status_code=404, detail="Workspace note not found") from None
        workspace_state(request, note["thread_id"])
        return {"user_id": user["id"], "turn_id": turn_id, "saved_at": note["saved_at"]}

    return router
