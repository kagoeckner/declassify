"""Authenticated question answering and owner-scoped draft/save views."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any
import unicodedata
from urllib.parse import urlencode

from fastapi import APIRouter, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from . import chat_sources, db, guidance as guidance_data, inference
from .chat import make_chat_router
from .declassification import work_admissible


def _journal_model_setting(value: Any) -> str:
    """Keep declared metadata bounded even when operator configuration is invalid."""
    if not isinstance(value, str) or not value.strip() or len(value) > 256 or "\x00" in value:
        return "[invalid configuration]"
    try:
        value.encode("utf-8")
    except UnicodeEncodeError:
        return "[invalid configuration]"
    return value


def make_answers_router(
    *,
    auth: Callable,
    check_csrf: Callable,
    context: Callable,
    login_redirect: Callable,
    is_eligible: Callable,
    templates: Any,
    get_settings: Callable,
    review_queue_filters: Callable,
    review_url: Callable,
    queue_url: Callable,
) -> APIRouter:
    """Reuse the application's session/CSRF controls without importing its entry point."""
    router = APIRouter()

    def return_filters(request, user, values=None):
        values = request.query_params if values is None else values
        return review_queue_filters(user, values.get("q", ""), values.get("status", ""),
                                    values.get("assignee", ""), values.get("view", ""))

    def answer_url(answer_id, filters):
        return f"/answers/{answer_id}" + ("?" + urlencode(filters) if filters else "")

    def ask_url(document_id, filters, answer_id=None):
        parameters = {**filters, **({"from_answer": str(answer_id)} if answer_id else {})}
        return f"/documents/{document_id}/ask" + ("?" + urlencode(parameters) if parameters else "")

    def preparation_data(passages):
        def system_size(text):
            return max(len(text.encode("utf-8")), len(unicodedata.normalize("NFC", text).encode("utf-8")))
        return {
            "factual": {"limit": inference.MAX_PROMPT_BYTES,
                        "system": system_size(inference.SYSTEM_PROMPT)},
            "guidance": {"limit": inference.MAX_GUIDANCE_PROMPT_BYTES,
                         "system": system_size(inference.GUIDANCE_SYSTEM_PROMPT)},
            "passages": {passage["id"]: passage["text"] for passage in passages},
        }

    def source_document(document_id: str, user: dict[str, Any]) -> dict[str, Any]:
        document = db.get_document(document_id)
        if (
            not document
            or not db.can_access_document(document, user)
            or document.get("source_type") not in {"synthetic", "bundled_text_pdf"}
            or not is_eligible(document)
            or not work_admissible(document)
        ):
            raise HTTPException(status_code=404, detail="Training document not found")
        return document

    def ask_form(
        request: Request,
        user: dict[str, Any],
        csrf: str | None,
        document: dict[str, Any],
        *,
        excerpt: str = "",
        question: str = "",
        mode: str = "factual",
        guidance_id: str = "",
        error: str | None = None,
        status_code: int = 200,
        filters: dict[str, str] | None = None,
        form_errors: dict[str, str] | None = None,
    ):
        config = get_settings()
        configured = inference.is_configured(config)
        filters = return_filters(request, user) if filters is None else filters
        passages = guidance_data.available_guidance_passages(document)
        return templates.TemplateResponse(
            request=request,
            name="ask.html",
            context=context(
                request,
                user,
                csrf,
                document=document,
                excerpt=excerpt[: inference.MAX_EXCERPT_CHARS],
                question=question[: inference.MAX_QUESTION_CHARS],
                mode=mode,
                guidance_id=guidance_id,
                guidance_passages=passages,
                ask_preparation=preparation_data(passages),
                queue_filters=filters,
                queue_url=queue_url(filters),
                record_url=review_url(document["id"], filters),
                form_errors=form_errors or {},
                error=error,
                model_available=configured,
                guidance_enabled=config.enable_experimental_guidance is True,
                factual_ask_url=ask_url(document["id"], filters),
                max_excerpt_chars=inference.MAX_EXCERPT_CHARS,
                max_question_chars=inference.MAX_QUESTION_CHARS,
            ),
            status_code=status_code,
        )

    @router.get("/documents/{document_id}/ask", response_class=HTMLResponse)
    def ask_page(request: Request, document_id: str):
        user, csrf = auth(request)
        if not user:
            return login_redirect()
        if user["role"] == "admin":
            raise HTTPException(status_code=403, detail="Question answering is not available for administrator accounts.")
        document = source_document(document_id, user)
        previous_id = request.query_params.get("from_answer", "")
        if previous_id:
            if not previous_id.isascii() or not previous_id.isdecimal() or len(previous_id) > 19:
                raise HTTPException(status_code=404, detail="Answer not found")
            try:
                answer = db.get_owned_answer(request.cookies.get("aegis_session"), int(previous_id))
            except PermissionError:
                return login_redirect()
            if answer is None or answer["document_id"] != document_id:
                raise HTTPException(status_code=404, detail="Answer not found")
            mode = answer["generation_settings"].get("mode", "factual")
            snapshot = answer["generation_settings"].get("guidance", {})
            return ask_form(request, user, csrf, document, excerpt=answer["excerpt"],
                            question=answer["question"], mode=mode if isinstance(mode, str) and mode in {"factual", "guidance"} else "factual",
                            guidance_id=snapshot.get("id", "") if isinstance(snapshot, dict) else "")
        return ask_form(request, user, csrf, document)

    @router.post("/documents/{document_id}/ask", response_class=HTMLResponse)
    def generate(
        request: Request,
        document_id: str,
        excerpt: str = Form(""),
        question: str = Form(""),
        mode: str = Form("factual"),
        guidance_id: str = Form(""),
        csrf_token: str = Form(""),
        q: str = Form(""), status: str = Form(""), assignee: str = Form(""), view: str = Form(""),
    ):
        user, csrf = auth(request)
        if not user:
            return login_redirect()
        if user["role"] == "admin":
            raise HTTPException(status_code=403, detail="Question answering is not available for administrator accounts.")
        check_csrf(csrf_token, csrf)
        document = source_document(document_id, user)
        filters = return_filters(request, user, {"q": q, "status": status, "assignee": assignee, "view": view})
        if mode not in {"factual", "guidance"}:
            return ask_form(request, user, csrf, document, excerpt=excerpt, question=question,
                            error="Choose a question type before continuing.", status_code=400, filters=filters,
                            form_errors={"mode": "Choose a supported question type."})
        if mode == "guidance" and get_settings().enable_experimental_guidance is not True:
            return ask_form(
                request, user, csrf, document, excerpt=excerpt, question=question,
                mode=mode, guidance_id=guidance_id, status_code=400, filters=filters,
                error="New guidance comparisons are currently disabled. Choose Find a fact in the document, or consult the guidance directly.",
                form_errors={"mode": "Guidance comparison is disabled; choose a factual question to continue."},
            )
        passage = None
        if mode == "guidance":
            passage = guidance_data.get_guidance_passage(guidance_id)
            if passage is None:
                return ask_form(
                    request, user, csrf, document, excerpt=excerpt, question=question,
                    mode=mode, guidance_id=guidance_id,
                    error="Choose a verified guidance passage from the available list.", status_code=400,
                    filters=filters, form_errors={"guidance_id": "Choose an available verified guidance passage."},
                )
        # Browsers submit textarea line endings as CRLF; keep the stored excerpt
        # identical to the source even when its line endings are LF.
        if excerpt not in document["body"]:
            normalized_excerpt = excerpt.replace("\r\n", "\n")
            if normalized_excerpt in document["body"]:
                excerpt = normalized_excerpt
        question = question.strip()
        if not excerpt.strip() and question and mode == "factual":
            try:
                excerpt = chat_sources.prepare_source(document, question, [], conversation=False)["source"]["excerpt"]
            except inference.InvalidModelInput:
                pass
        errors = {}
        if not excerpt.strip():
            errors["excerpt"] = "Select or copy an exact passage from the document text."
        elif len(excerpt) > inference.MAX_EXCERPT_CHARS:
            errors["excerpt"] = "Choose a shorter source passage (at most 1,200 characters)."
        elif excerpt not in document["body"]:
            errors["excerpt"] = "The excerpt does not match the document text. Select the passage in the source and choose Use selected text."
        if not question:
            errors["question"] = "Enter one focused question about this excerpt."
        elif len(question) > inference.MAX_QUESTION_CHARS:
            errors["question"] = "Shorten the question to at most 200 characters."
        if (
            not excerpt.strip()
            or len(excerpt) > inference.MAX_EXCERPT_CHARS
            or excerpt not in document["body"]
            or not question
            or len(question) > inference.MAX_QUESTION_CHARS
        ):
            return ask_form(
                request,
                user,
                csrf,
                document,
                excerpt=excerpt,
                question=question,
                mode=mode,
                guidance_id=guidance_id,
                error="Copy an exact excerpt of 1–1,200 characters from this document and ask a question of 1–200 characters.",
                status_code=400,
                filters=filters, form_errors=errors,
            )

        try:
            messages = (
                inference.validate_guidance_input(excerpt, question, passage)
                if mode == "guidance" else inference.validate_model_input(excerpt, question)
            )
        except inference.InvalidModelInput:
            return ask_form(
                request,
                user,
                csrf,
                document,
                excerpt=excerpt,
                question=question,
                mode=mode,
                guidance_id=guidance_id,
                error="The excerpt and question exceed the model's input limit. Select a shorter excerpt and try again.",
                status_code=400,
                filters=filters, form_errors={"budget": "The sources and question are too long together. Shorten the excerpt or question."},
            )

        config = get_settings()
        session_token = request.cookies.get("aegis_session")
        try:
            attempt = db.begin_generation_attempt(
                session_token,
                document_id=document_id,
                excerpt=excerpt,
                question=question,
                prompt=db.canonical_json(messages),
                model=_journal_model_setting(config.vllm_model),
                model_revision=_journal_model_setting(config.vllm_model_revision),
                context={"mode": mode, **({"guidance": passage} if passage else {})},
            )
        except PermissionError:
            return login_redirect()
        except LookupError as exc:
            raise HTTPException(status_code=404, detail="Training document not found") from exc

        # No SQLite transaction remains open while the private model is working.
        try:
            generated = (
                inference.generate_guidance_answer(excerpt, question, passage, config=config)
                if mode == "guidance" else inference.generate_answer(excerpt, question, config=config)
            )
        except inference.InvalidModelInput:
            error = "The excerpt and question exceed the model's input limit. Select a shorter excerpt and try again."
            status_code = 400
            failure_code = "invalid_response"
        except inference.InferenceError as exc:
            status_code = getattr(exc, "status_code", 502)
            if isinstance(exc, inference.InferenceBusy):
                error = "Question answering is busy. Wait for the current answer to finish and try again."
                status_code = 429
                failure_code = "busy"
            elif status_code == 504:
                error = "The answer took too long. Try a shorter excerpt or try again later."
                failure_code = "timeout"
            else:
                error = "Question answering is currently unavailable. Please try again later."
                failure_code = "unavailable" if isinstance(exc, inference.InferenceUnavailable) else "invalid_response"
        else:
            try:
                answer = db.record_generated_answer(
                    session_token,
                    document_id=document_id,
                    excerpt=excerpt,
                    question=question,
                    prompt=generated.prompt,
                    model=generated.model,
                    model_revision=generated.model_revision,
                    output=generated.output,
                    generation_settings={**generated.generation_settings, "mode": mode, **({"guidance": passage} if passage else {})},
                    elapsed_seconds=generated.elapsed_seconds,
                    request_id=generated.request_id,
                )
            except PermissionError:
                # Logout/deletion while inference runs must prevent any output disclosure.
                db.finish_generation_attempt(session_token, attempt["id"], error_code="unavailable")
                return login_redirect()
            except LookupError as exc:
                db.finish_generation_attempt(session_token, attempt["id"], error_code="invalid_response")
                if not auth(request)[0]:
                    return login_redirect()
                raise HTTPException(status_code=404, detail="Training document not found") from exc
            except ValueError:
                error = "The answer could not be completed. Please try again later."
                status_code = 502
                failure_code = "invalid_response"
            else:
                db.finish_generation_attempt(session_token, attempt["id"], answer_id=answer["id"])
                if not auth(request)[0]:
                    return login_redirect()
                return RedirectResponse(answer_url(answer["id"], filters), status_code=303)

        db.finish_generation_attempt(session_token, attempt["id"], error_code=failure_code)
        # Failure pages must also respect revocation during the model call.
        user, csrf = auth(request)
        if not user:
            return login_redirect()
        document = source_document(document_id, user)
        return ask_form(
            request,
            user,
            csrf,
            document,
            excerpt=excerpt,
            question=question,
            mode=mode,
            guidance_id=guidance_id,
            error=error,
            status_code=status_code,
            filters=filters,
        )

    @router.get("/answers", response_class=HTMLResponse)
    def saved_answers(request: Request):
        user, csrf = auth(request)
        if not user:
            return login_redirect()
        try:
            answers = db.list_saved_answers(request.cookies.get("aegis_session"))
            drafts = db.list_draft_answers(request.cookies.get("aegis_session"))
        except PermissionError:
            return login_redirect()
        return templates.TemplateResponse(
            request=request,
            name="answers.html",
            context=context(request, user, csrf, answers=answers, drafts=drafts,
                            queue_filters=return_filters(request, user)),
        )

    @router.get("/answers/{answer_id}", response_class=HTMLResponse)
    def answer_page(request: Request, answer_id: int):
        user, csrf = auth(request)
        if not user:
            return login_redirect()
        try:
            answer = db.get_owned_answer(request.cookies.get("aegis_session"), answer_id)
        except PermissionError:
            return login_redirect()
        if answer is None:
            raise HTTPException(status_code=404, detail="Answer not found")
        filters = return_filters(request, user)
        return templates.TemplateResponse(
            request=request,
            name="answer.html",
            context=context(request, user, csrf, answer=answer, queue_filters=filters,
                            answer_read_only=not work_admissible(db.get_document(answer["document_id"]) or {}),
                            record_url=review_url(answer["document_id"], filters), queue_url=queue_url(filters),
                            ask_url=ask_url(answer["document_id"], filters),
                            revise_url=ask_url(answer["document_id"], filters, answer["id"]),
                            answer_list_url="/answers" + ("?" + urlencode(filters) if filters else "")),
        )

    @router.post("/answers/{answer_id}/save")
    def save_answer(request: Request, answer_id: int, csrf_token: str = Form(""),
                    q: str = Form(""), status: str = Form(""), assignee: str = Form(""), view: str = Form("")):
        user, csrf = auth(request)
        if not user:
            return login_redirect()
        check_csrf(csrf_token, csrf)
        try:
            db.save_answer(request.cookies.get("aegis_session"), answer_id)
        except PermissionError:
            return login_redirect()
        except LookupError as exc:
            raise HTTPException(status_code=404, detail="Answer not found") from exc
        filters = return_filters(request, user, {"q": q, "status": status, "assignee": assignee, "view": view})
        return RedirectResponse(answer_url(answer_id, filters), status_code=303)

    router.include_router(make_chat_router(auth=auth, check_csrf=check_csrf, get_settings=get_settings))
    return router
