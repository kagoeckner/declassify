"""Authenticated question answering and owner-scoped draft/save views."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from fastapi import APIRouter, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from . import db, inference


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

    def source_document(document_id: str) -> dict[str, Any]:
        document = db.get_document(document_id)
        if (
            not document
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
        return ask_form(request, user, csrf, source_document(document_id))

    @router.post("/documents/{document_id}/ask", response_class=HTMLResponse)
    def generate(
        request: Request,
        document_id: str,
        excerpt: str = Form(""),
        question: str = Form(""),
        csrf_token: str = Form(""),
    ):
        user, csrf = auth(request)
        if not user:
            return login_redirect()
        check_csrf(csrf_token, csrf)
        document = source_document(document_id)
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
                error="Copy an exact excerpt of 1–1,200 characters from this record and ask a question of 1–200 characters.",
                status_code=400,
            )

        # No SQLite transaction remains open while the private model is working.
        try:
            generated = inference.generate_answer(excerpt, question, config=get_settings())
        except (inference.InvalidModelInput, inference.InputTooLong):
            error = "The excerpt and question exceed the model's input limit. Select a shorter excerpt and try again."
            status_code = 400
        except inference.InferenceError as exc:
            status_code = getattr(exc, "status_code", 502)
            if isinstance(exc, inference.InferenceBusy):
                error = "Question answering is busy. Wait for the current answer to finish and try again."
                status_code = 429
            elif status_code == 504:
                error = "The answer took too long. Try a shorter excerpt or try again later."
            else:
                error = "Question answering is currently unavailable. Please try again later."
        else:
            try:
                answer = db.record_generated_answer(
                    request.cookies.get("aegis_session"),
                    document_id=document_id,
                    excerpt=excerpt,
                    question=question,
                    prompt=generated.prompt,
                    model=generated.model,
                    model_revision=generated.model_revision,
                    output=generated.output,
                    generation_settings=generated.generation_settings,
                    elapsed_seconds=generated.elapsed_seconds,
                    request_id=generated.request_id,
                )
            except PermissionError:
                # Logout/deletion while inference runs must prevent any output disclosure.
                return login_redirect()
            except LookupError as exc:
                if not auth(request)[0]:
                    return login_redirect()
                raise HTTPException(status_code=404, detail="Training document not found") from exc
            except ValueError:
                error = "The answer could not be completed. Please try again later."
                status_code = 502
            else:
                return RedirectResponse(f"/answers/{answer['id']}", status_code=303)

        # Failure pages must also respect revocation during the model call.
        user, csrf = auth(request)
        if not user:
            return login_redirect()
        return ask_form(
            request,
            user,
            csrf,
            document,
            excerpt=excerpt,
            question=question,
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
