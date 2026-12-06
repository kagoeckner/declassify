"""Authenticated question answering and owner-scoped draft/save views."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from fastapi import APIRouter, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from . import db, guidance as guidance_data, inference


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
) -> APIRouter:
    """Reuse the application's session/CSRF controls without importing its entry point."""
    router = APIRouter()

    def source_document(document_id: str, user: dict[str, Any]) -> dict[str, Any]:
        document = db.get_document(document_id)
        if (
            not document
            or not db.can_access_document(document, user)
            or document.get("source_type") not in {"synthetic", "bundled_text_pdf"}
            or not is_eligible(document.get("document_date"))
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
    ):
        configured = inference.is_configured(get_settings())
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
                guidance_passages=guidance_data.available_guidance_passages(document),
                error=error,
                model_available=configured,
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
        return ask_form(request, user, csrf, source_document(document_id, user))

    @router.post("/documents/{document_id}/ask", response_class=HTMLResponse)
    def generate(
        request: Request,
        document_id: str,
        excerpt: str = Form(""),
        question: str = Form(""),
        mode: str = Form("factual"),
        guidance_id: str = Form(""),
        csrf_token: str = Form(""),
    ):
        user, csrf = auth(request)
        if not user:
            return login_redirect()
        check_csrf(csrf_token, csrf)
        document = source_document(document_id, user)
        if mode not in {"factual", "guidance"}:
            raise HTTPException(status_code=400, detail="Unknown question type")
        passage = None
        if mode == "guidance":
            passage = guidance_data.get_guidance_passage(guidance_id)
            if passage is None:
                return ask_form(
                    request, user, csrf, document, excerpt=excerpt, question=question,
                    mode=mode, guidance_id=guidance_id,
                    error="Choose a verified guidance passage from the available list.", status_code=400,
                )
        # Browsers submit textarea line endings as CRLF; keep the stored excerpt
        # identical to the source even when its line endings are LF.
        if excerpt not in document["body"]:
            normalized_excerpt = excerpt.replace("\r\n", "\n")
            if normalized_excerpt in document["body"]:
                excerpt = normalized_excerpt
        question = question.strip()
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
                error="Copy an exact excerpt of 1–1,200 characters from this record and ask a question of 1–200 characters.",
                status_code=400,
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
                return RedirectResponse(f"/answers/{answer['id']}", status_code=303)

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
        )

    @router.get("/answers", response_class=HTMLResponse)
    def saved_answers(request: Request):
        user, csrf = auth(request)
        if not user:
            return login_redirect()
        try:
            answers = db.list_saved_answers(request.cookies.get("aegis_session"))
        except PermissionError:
            return login_redirect()
        return templates.TemplateResponse(
            request=request,
            name="answers.html",
            context=context(request, user, csrf, answers=answers),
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
        return templates.TemplateResponse(
            request=request,
            name="answer.html",
            context=context(request, user, csrf, answer=answer),
        )

    @router.post("/answers/{answer_id}/save")
    def save_answer(request: Request, answer_id: int, csrf_token: str = Form("")):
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
        return RedirectResponse(f"/answers/{answer_id}", status_code=303)

    return router
