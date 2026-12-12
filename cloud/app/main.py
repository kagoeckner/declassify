"""FastAPI entry point for the declassify demonstration portal."""

from __future__ import annotations

import hashlib
import io
import json
import re
import sqlite3
from contextlib import asynccontextmanager
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from fastapi import Depends, FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.exception_handlers import http_exception_handler
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from pypdf import PdfReader
from starlette.exceptions import HTTPException as StarletteHTTPException

from . import __version__, ai_dispositions, db, guidance as guidance_data
from .declassification import assessment_block_reason, eligible_for_review, normalize_review_type, review_packet, timeline_for, work_admissible
from .answers import make_answers_router
from .demo_reset import make_demo_reset_router
from .policy import evaluate_document
from .request_limits import RequestBodyLimitMiddleware
from .security import DUMMY_PASSWORD_HASH, LOGIN_VERIFICATION_GATE, new_token, secure_compare, verify_password_and_update
from .settings import PROJECT_ROOT, settings


TEMPLATES = Jinja2Templates(directory=PROJECT_ROOT / "app" / "templates")


def _agency_names(value: Any) -> str:
    if not value:
        return ""
    names: list[str] = []
    for item in value if isinstance(value, list) else [value]:
        if isinstance(item, dict):
            name = item.get("agency") or item.get("name")
        else:
            name = str(item)
        if name:
            names.append(str(name))
    return ", ".join(names)


def _confidence_label(value: Any) -> str:
    labels = {
        "DETERMINISTIC_MATCH_WITH_COMPLETE_METADATA": "Inputs complete",
        "DETERMINISTIC_MATCH_WITH_INCOMPLETE_METADATA": "Inputs incomplete",
        "NO_DETERMINISTIC_MATCH": "No rule match",
    }
    return labels.get(str(value), str(value).replace("_", " ").title())


def _workflow_status_label(value: Any) -> str:
    if str(value) == "awaiting_equity_review":
        return "Awaiting External Agency"
    if str(value) == "archived_training":
        return "Archived training edition"
    if str(value) == "completed":
        return "Workflow action recorded"
    if str(value) == "awaiting_access_review":
        return "Awaiting separate access review"
    if str(value) == "awaiting_status_verification":
        return "Awaiting status/authority verification"
    return str(value).replace("_", " ").title()


def _utc_timestamp(value: Any) -> str:
    try:
        moment = datetime.fromisoformat(str(value))
        moment = moment.replace(tzinfo=UTC) if moment.tzinfo is None else moment.astimezone(UTC)
        return moment.strftime("%Y-%m-%d %H:%M:%S UTC")
    except (ValueError, TypeError, OverflowError):
        return "Time unavailable"


def _reader_page_url(value: Any, page: Any = None) -> str:
    """Keep citation page queries inside the local guidance reader."""
    try:
        parsed = urlsplit(str(value))
    except ValueError:
        return guidance_data.DESK_GUIDE_URL
    if parsed.scheme or parsed.netloc or not parsed.path.startswith("/guidance/"):
        return guidance_data.DESK_GUIDE_URL
    if page is None or page == "":
        return str(value)
    try:
        number = min(1000, max(1, int(page)))
    except (TypeError, ValueError, OverflowError):
        number = 1
    query = [(key, value) for key, value in parse_qsl(parsed.query) if key != "page"]
    query.append(("page", str(number)))
    return urlunsplit(parsed._replace(query=urlencode(query)))


TEMPLATES.env.filters["agency_names"] = _agency_names
TEMPLATES.env.filters["confidence_label"] = _confidence_label
TEMPLATES.env.filters["workflow_status_label"] = _workflow_status_label
TEMPLATES.env.filters["reader_page_url"] = _reader_page_url
TEMPLATES.env.filters["utc_timestamp"] = _utc_timestamp
ALLOWED_ASSESSMENTS = {
    "declassify_without_redactions",
    "declassify_with_redactions",
    "retain_classification",
    "specialist_review",
    "human_review",
}
ASSESSMENT_LABELS = {
    "declassify_without_redactions": "Declassify without redactions",
    "declassify_with_redactions": "Declassify with redactions",
    "retain_classification": "Retain classification",
    "specialist_review": "Specialist review",
    "human_review": "Insufficient information",
}
def _assessment_label(value: Any, document: dict[str, Any] | None = None) -> str:
    process = normalize_review_type((document or {}).get("review_type"))
    if value == "human_review" and process == "RELEASE":
        return "Forward for access/release review"
    if value == "human_review" and process == "STATUS_VERIFICATION":
        return "Request status/authority verification"
    return ASSESSMENT_LABELS.get(str(value), "Recorded recommendation")


TEMPLATES.env.filters["assessment_label"] = _assessment_label
ALLOWED_DECISIONS = {
    "declassify_candidate",
    "redact_then_release_candidate",
    "continue_withholding",
    "refer",
    "specialist_review",
    "human_review",
}
QUEUE_STATUSES = {
    "new", "in_review", "awaiting_reviewer", "awaiting_supervisor", "awaiting_specialist",
    "awaiting_equity_review", "reviewer_action_recorded", "completed", "archived_training",
    "awaiting_access_review", "awaiting_status_verification",
}
DOCUMENT_ID_PATTERN = re.compile(r"^[A-Za-z0-9._-]{1,80}$")
ALLOWED_CONTENT_SIGNALS = {
    "state_confidential_source",
    "state_protect_marking",
    "state_strictly_protect_marking",
    "royal_family_discussion",
    "candid_foreign_official_long_term",
    "nuclear_nonproliferation_policy_negotiation",
    "scc_arms_control_policy",
    "start_inf_policy_delegation",
    "nuclear_space_arms_talks_policy",
    "non_proliferation_talks_policy",
    "nuclear_nonproliferation_technical",
    "treaty_or_agreement_in_force",
    "nato_policy_diplomatic",
    "nato_military_defense",
    "nuclear_weapon_placement_policy",
    "nuclear_weapon_movement_policy",
    "restricted_data",
    "formerly_restricted_data",
    "potential_unmarked_rd_frd",
}


def _eligibility_date(value: str) -> date:
    origin = date.fromisoformat(value)
    return date(origin.year + 25, 12, 31)


def _is_eligible(value: dict[str, Any] | str | None, *, as_of: date | None = None) -> bool:
    """Admissible review work, not an age-based declassification determination."""
    document = value if isinstance(value, dict) else {"document_date": value, "review_type": "AUTOMATIC"}
    return eligible_for_review(document, as_of or datetime.now(UTC).date())


def _suggested_redactions(body: str) -> list[dict[str, Any]]:
    pattern = re.compile(r"ID SYN-\d{4}; birth month [A-Za-z]+; home field 555-\d{4}")
    return [
        {
            "start": match.start(),
            "end": match.end(),
            "text": match.group(0),
            "reason": "Synthetic employee identifier, birth month, and home contact field",
        }
        for match in pattern.finditer(body)
    ]


def _saved_redaction_view(body: str, decision: dict[str, Any] | None) -> tuple[list[dict[str, Any]], bool]:
    """Display compatible saved annotations without rewriting historical data."""
    recorded = (decision or {}).get("redactions", [])
    if not isinstance(recorded, list):
        return [], True
    candidates: list[dict[str, Any]] = []
    invalid = False
    for item in recorded:
        if not isinstance(item, dict):
            invalid = True
            continue
        start, end, reason = item.get("start"), item.get("end"), item.get("reason")
        if (type(start) is not int or type(end) is not int or not 0 <= start < end <= len(body)
                or not isinstance(reason, str) or not 1 <= len(reason.strip()) <= 300 or "\0" in reason):
            invalid = True
            continue
        candidates.append({"start": start, "end": end, "reason": reason, "text": body[start:end]})
    valid = []
    for item in sorted(candidates, key=lambda span: (span["start"], span["end"])):
        if valid and item["start"] < valid[-1]["end"]:
            invalid = True
            continue
        valid.append(item)
    return valid, invalid


def _disposition_scores(
    result: dict[str, Any] | None,
    redactions: list[dict[str, Any]],
    equity_agencies: list[str] | None = None,
    retention_recommended: bool = False,
    retention_rationale: str | None = None,
    document: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """Qualitative ordering only; privacy patterns never establish classification."""
    if not result:
        return []
    options = [
        ("CANDIDATE_FULL_RELEASE", "declassify_without_redactions", "Review the classification question against applicable authority. Separate access restrictions still apply."),
        ("CANDIDATE_RELEASE_WITH_REDACTIONS", "declassify_with_redactions", "Identify the specific classified portions and applicable retention authority; privacy alone is not a classification exemption."),
        ("CONTINUE_CLASSIFICATION", "retain_classification", "Current harm must be supported by applicable authority and any required approved exception/date; it does not extend a deadline by itself."),
        ("SPECIALIST_REVIEW", "specialist_review", "Coordinate the statutory, special-control or subject-matter issue with the proper authority."),
        ("HUMAN_REVIEW_REQUIRED", "human_review", "Resolve missing authority, status or external equities before a classification or release determination."),
    ]
    recommendation = result.get("recommendation")
    primary = "SPECIALIST_REVIEW" if recommendation == "SPECIALIST_REVIEW" else "HUMAN_REVIEW_REQUIRED"
    if recommendation == "REVIEW_FOR_DECLASSIFICATION":
        primary = "CANDIDATE_FULL_RELEASE"
    if retention_recommended and not (document and assessment_block_reason(document, "retain_classification")):
        primary = "CONTINUE_CLASSIFICATION"
    scores = []
    for key, assessment, rationale in options:
        restriction = assessment_block_reason(document, assessment) if document else None
        rank = 0 if restriction else 100 if key == primary else 1
        if key == primary and recommendation == "REFER":
            rationale = "Identified agency equities require coordinated review under applicable guidance. A prototype routing sequence is not authority to clear another agency's information."
        if key == primary and redactions:
            rationale += " Detected personal-data patterns are separate access-review leads, not proof of classified information."
        scores.append({"key": key, "label": _assessment_label(assessment, document), "score": rank,
                       "rationale": restriction or rationale})
    return scores


SECURITY_CONCERN_PATTERNS = (
    ("Security vulnerabilities", r"vulnerab|failure point|entry.control|access control|warning time", "Could help an adversary bypass protection or disrupt an installation."),
    ("Weapons and detection capabilities", r"weapon|warhead|missile|munition|stockpile|detection threshold|failure mode|effective envelope", "Could reveal capability limits, shortages, or ways to avoid detection."),
    ("Military operations and readiness", r"troop movement|force posture|readiness|deployment|operating pattern|order of battle", "Could expose how forces move, prepare, or respond."),
    ("Intelligence sources and methods", r"human source|liaison method|source relationship|sigint|collection method|identifying pattern", "Could identify a source or show how intelligence is collected."),
    ("Protected communications", r"authentication|encryption|communications security|compromise indicator|fallback mode", "Could help an adversary disrupt or imitate protected communications."),
    ("Command and continuity systems", r"command site|command network|continuity|recovery sequence|shared dependency", "Could expose how command functions can be interrupted."),
)


def _security_review(document: dict[str, Any], result: dict[str, Any] | None) -> dict[str, Any]:
    text = document.get("body", "")
    concerns = [
        {"label": label, "impact": impact}
        for label, pattern, impact in SECURITY_CONCERN_PATTERNS
        if re.search(pattern, text, re.IGNORECASE)
    ][:3]
    if document.get("retention_recommended") is True:
        return {
            "headline": "The review packet records a current-sensitivity concern",
            "explanation": document.get("retention_rationale")
            or "A reviewer-applied metadata flag records a potential current-sensitivity issue. This screen has not established whether the information remains classified.",
            "action": "Verify the recorded concern against the source, current facts and applicable authority. A current-harm assertion alone does not extend classification or establish an approved exemption.",
            "concerns": concerns,
        }
    if result and result.get("recommendation") == "SPECIALIST_REVIEW":
        return {
            "headline": "This document needs a specialist before an ordinary disposition",
            "explanation": "A special control marking was found. The analyst should pause the normal review and send the document to the appropriate specialist.",
            "action": "Confirm the marking and route the document through the required specialist channel.",
            "concerns": concerns,
        }
    checked = ", ".join(item["label"].lower() for item in concerns)
    explanation = (
        f"Keyword matches identify {checked} as subjects to examine. They do not establish current sensitivity, an exemption or the absence of harm."
        if checked
        else "This limited metadata and keyword screen does not determine whether the record contains information that remains sensitive today."
    )
    return {
        "headline": "Current sensitivity requires an authorized source review",
        "explanation": explanation,
        "action": "Review the actual passages, originating-agency equities and applicable current guidance. Record the facts and authority supporting your proposed disposition; absence of a keyword match is not clearance.",
        "concerns": concerns,
    }


def _policy_input(document: dict[str, Any]) -> dict[str, Any]:
    return {**document, "text": document.get("body", "")}


def _run_recommendation(document: dict[str, Any]) -> dict[str, Any]:
    result = evaluate_document(_policy_input(document))
    value = result.to_dict() if hasattr(result, "to_dict") else dict(result)
    value["policy_evaluation_digest"] = value.get("evaluation_digest")
    value["ai_review"] = ai_dispositions.load_review(document)
    value["recommendation_provenance"] = {
        "primary_suggestion":"Precomputed ChatGPT-session source review" if value["ai_review"]["status"] == "available" else "AI suggestion unavailable",
        "process_checks":"Deterministic public-source rules",
        "model_called_during_this_request":False,
        "ai_batch_id":value["ai_review"].get("batch_id"),
        "ai_bundle_sha256":value["ai_review"].get("bundle_sha256"),
    }
    # Bind the authored review and deterministic checks in the saved advisory.
    # Viewed/worked snapshots retain this payload rather than loading newer text.
    value["evaluation_digest"] = hashlib.sha256(db.canonical_json(
        {key:item for key,item in value.items() if key != "evaluation_digest"}
    ).encode("utf-8")).hexdigest()
    return value


def _review_checks(result: dict[str, Any] | None) -> list[dict[str, str]]:
    """Turn recorded gaps and review gates into specific human actions."""
    if not result:
        return []
    checks: list[dict[str, str]] = []
    seen: set[str] = set()

    def add(text: Any, kind: str) -> None:
        if isinstance(text, str) and text.strip() and text.strip() not in seen:
            seen.add(text.strip())
            checks.append({"text": text.strip(), "kind": kind})

    for question in result.get("unresolved_questions") or []:
        add(question, "missing_information")
    for warning in result.get("warnings") or []:
        add(warning, "warning")
    for gate in result.get("gates") or []:
        if isinstance(gate, dict):
            add(gate.get("description"), str(gate.get("action", "review")).lower())
    for finding in result.get("findings") or []:
        if isinstance(finding, dict) and "SPECIALIST" in str(finding.get("outcome", "")):
            add(finding.get("explanation") or finding.get("title"), "specialist")
    add("Confirm that the cited guidance version applies to this document and that the reviewer has the required authority.", "authority")
    return checks


def _suggestion_context(document: dict[str, Any], result: dict[str, Any] | None) -> dict[str, Any]:
    redactions = _suggested_redactions(document["body"])
    evidence = guidance_data.get_finding_evidence(result, document) if result else []
    checks = _review_checks(result)
    known_checks = {check["text"] for check in checks}
    for finding in evidence:
        for warning in finding.get("warnings", []):
            text = f"Check the supporting source for {finding['id']}: {warning}"
            if text not in known_checks:
                checks.append({"text": text, "kind": "source_warning"})
                known_checks.add(text)
    return {
        "recommendation": result, "finding_evidence": evidence, "review_checks": checks,
        "ai_review": ai_dispositions.validate_saved_review(document, result.get("ai_review") if result else None),
        "suggested_redactions": redactions,
        "disposition_scores": _disposition_scores(
            result, redactions, document.get("equity_agencies"),
            document.get("retention_recommended") is True, document.get("retention_rationale"), document=document,
        ),
        "security_review": _security_review(document, result),
    }


def _bootstrap() -> None:
    settings.validate()
    db.init_database()
    if not settings.local_demo:
        db.require_cloud_database()
    db.seed_demo_users()
    db.seed_demo_documents()
    for document in db.list_documents():
        stored = db.get_recommendation(document["id"])
        candidate = _run_recommendation(document)
        if not stored:
            db.save_recommendation(document["id"], candidate)
            continue
        prior = stored["result"]
        policy_changed = prior.get("ruleset_digest") != candidate.get("ruleset_digest")
        evaluation_date_changed = prior.get("evaluated_as_of") != candidate.get("evaluated_as_of")
        input_changed = prior.get("input_digest") != candidate.get("input_digest")
        previous_ai = prior.get("ai_review") if isinstance(prior.get("ai_review"),dict) else {}
        candidate_ai = candidate.get("ai_review") if isinstance(candidate.get("ai_review"),dict) else {}
        ai_review_changed = any(previous_ai.get(key) != candidate_ai.get(key) for key in ("status","batch_id","bundle_sha256"))
        # Never silently change the support already revealed on an active/completed case.
        if document["status"] == "new" and not db.recommendation_in_use(document["id"]) and (policy_changed or evaluation_date_changed or input_changed or ai_review_changed):
            db.save_recommendation(document["id"], candidate)


@asynccontextmanager
async def lifespan(_: FastAPI):
    _bootstrap()
    yield


app = FastAPI(
    title="declassify",
    version=__version__,
    description="UNCLASSIFIED training-data-only declassification disposition-support prototype",
    docs_url="/api/docs" if settings.local_demo else None,
    redoc_url=None,
    lifespan=lifespan,
)
app.add_middleware(RequestBodyLimitMiddleware)
app.mount("/static", StaticFiles(directory=PROJECT_ROOT / "app" / "static"), name="static")


@app.exception_handler(StarletteHTTPException)
async def unavailable_page(request: Request, exc: StarletteHTTPException):
    wants_html = any(part.split(";", 1)[0].strip().lower() == "text/html"
                     for part in request.headers.get("accept", "").split(","))
    if exc.status_code not in {403, 404} or request.url.path.startswith("/api/") or not wants_html:
        return await http_exception_handler(request, exc)
    user, csrf = _auth(request)
    return TEMPLATES.TemplateResponse(
        request=request, name="forbidden.html" if exc.status_code == 403 else "unavailable.html",
        status_code=exc.status_code,
        context=_context(request, user, csrf),
    )


@app.middleware("http")
async def security_headers(request: Request, call_next):
    if settings.is_production and request.url.path != "/healthz":
        try:
            expected = urlsplit(settings.public_origin)
            valid_host = (request.url.hostname or "").lower() == (expected.hostname or "").lower()
            request_port = request.url.port if request.url.port is not None else 443
            expected_port = expected.port if expected.port is not None else 443
            valid_host = valid_host and request_port == expected_port
        except ValueError:
            valid_host = False
        if request.url.scheme != "https" or not valid_host:
            response = JSONResponse({"detail": "Use the configured HTTPS service address"}, status_code=400)
        else:
            response = await call_next(request)
    else:
        response = await call_next(request)
    # Only fixed, authenticated original PDF responses may be embedded in the
    # application's reader. Every HTML page remains protected from framing.
    filename = request.url.path.removeprefix("/guidance/files/")
    embeddable_pdf = (
        request.url.path.startswith("/guidance/files/")
        and filename.endswith(".pdf")
        and guidance_data.source_id_for_file(filename) is not None
        and response.status_code == 200
        and response.headers.get("content-type", "").startswith("application/pdf")
    )
    ancestors = "'self'" if embeddable_pdf else "'none'"
    # Chromium's native PDF viewer needs its internal PDF object. This exception
    # applies only to verified PDF responses, never to application HTML.
    objects = "'self'" if embeddable_pdf else "'none'"
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; style-src 'self'; script-src 'self'; img-src 'self' data:; "
        f"font-src 'self'; object-src {objects}; frame-src 'self'; base-uri 'self'; frame-ancestors {ancestors}; form-action 'self'"
    )
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "SAMEORIGIN" if embeddable_pdf else "DENY"
    response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
    response.headers["Cache-Control"] = "no-store"
    response.headers["Cross-Origin-Resource-Policy"] = "same-origin"
    if settings.is_production and request.url.scheme == "https":
        response.headers["Strict-Transport-Security"] = "max-age=31536000"
    return response


def _auth(request: Request) -> tuple[dict[str, Any] | None, str | None]:
    return db.get_session_user(request.cookies.get("aegis_session"))


def _accessible_document(document_id: str, user: dict[str, Any]) -> dict[str, Any]:
    document = db.get_document(document_id)
    if not document or not db.can_access_document(document, user):
        if document:
            db.append_audit(actor=user["username"], event_type="CASE_ACCESS_DENIED",
                            object_type="document", object_id=document_id,
                            details={"operation": "read_or_change"})
        raise HTTPException(status_code=404, detail="Document not found")
    return document


def _next_review_response(
    request: Request, user: dict[str, Any], current_document_id: str | None = None,
    *, queue_filters: dict[str, str] | None = None, submitted_document_id: str | None = None,
) -> RedirectResponse:
    """Advance only after an explicit POST, with current authorization in the DB."""
    try:
        target = db.next_review_document(
            user["id"], request.cookies.get("aegis_session"), excluding=current_document_id,
        )
    except PermissionError:
        return _login_redirect()
    except LookupError as exc:
        raise HTTPException(status_code=404, detail="Document not found") from exc
    parameters = dict(queue_filters or {})
    if submitted_document_id:
        parameters["submitted"] = submitted_document_id
    if target is not None:
        return RedirectResponse(_review_url(target, parameters), status_code=303)
    fallback = f"/documents/{current_document_id}" if current_document_id else "/"
    parameters["navigation"] = "empty"
    return RedirectResponse(f"{fallback}?{urlencode(parameters)}", status_code=303)


def _navigation_message(request: Request) -> str:
    if request.query_params.get("navigation") == "empty":
        return "No additional document was available. Check the review queue for new assignments or unassigned documents."
    return ""


def _queue_message(request: Request, user: dict[str, Any], documents: list[dict[str, Any]]) -> str:
    if request.query_params.get("queue") == "empty":
        return "Your queue has no unreviewed documents ready. Choose Available documents to build it, then Start queue."
    if request.query_params.get("queue") == "added" and user["role"] == "analyst":
        document_id = request.query_params.get("case", "")
        if any(item["id"] == document_id and item.get("assigned_to") == user["id"] for item in documents):
            return f"{document_id} is in your review queue. Keep choosing available documents, or select Start queue when ready."
    return ""


def _queue_filter_parameters(q: str, status: str) -> dict[str, str]:
    parameters = {}
    if q.strip():
        parameters["q"] = q.strip()[:200]
    if status in QUEUE_STATUSES:
        parameters["status"] = status
    return parameters


def _review_queue_filters(user: dict[str, Any], q: str = "", status: str = "", assignee: str = "", view: str = "") -> dict[str, str]:
    parameters = _queue_filter_parameters(q, status)
    if user["role"] in {"admin", "supervisor"} and (
        assignee == "unassigned" or len(assignee) <= 20 and any(str(account["id"]) == assignee for account in db.list_users())
    ):
        parameters["assignee"] = assignee
    if user["role"] == "analyst" and view in {"pending", "available", "history"}:
        parameters["view"] = view
    if user["role"] in {"admin", "supervisor"} and view == "archive":
        parameters["view"] = view
    return parameters


def _review_url(document_id: str, filters: dict[str, str]) -> str:
    return f"/documents/{document_id}" + (f"?{urlencode(filters)}" if filters else "")


def _queue_url(filters: dict[str, str]) -> str:
    anchor = "unassigned-cases" if filters.get("view") == "available" else "review-queue"
    return (f"/?{urlencode(filters)}" if filters else "/") + f"#{anchor}"


def _case_preview_response(
    request: Request, user: dict[str, Any], csrf: str | None,
    *, document: dict[str, Any] | None = None, q: str = "", status: str = "",
    error: str = "", status_code: int = 200, view: str = "available",
):
    filters = _review_queue_filters(user, q, status, view=view)
    query = urlencode(filters)
    return TEMPLATES.TemplateResponse(
        request=request, name="case_preview.html", status_code=status_code,
        context=_context(
            request, user, csrf, document=document,
            query=filters.get("q", ""), selected_status=filters.get("status", ""),
            back_to_queue_url=(f"/?{query}" if query else "/") + "#unassigned-cases",
            queue_filters=filters, active_view=filters.get("view", "available"),
            preview_unavailable=document is None, claim_error=error,
        ),
    )


def _login_redirect() -> RedirectResponse:
    return RedirectResponse("/login", status_code=303)


def _check_csrf(submitted: str, expected: str | None) -> None:
    if not expected or not submitted or not secure_compare(submitted, expected):
        raise HTTPException(status_code=403, detail="CSRF validation failed")


def _context(
    request: Request,
    user: dict[str, Any] | None,
    csrf: str | None,
    **values: Any,
) -> dict[str, Any]:
    document = values.get("document")
    if isinstance(document, dict):
        timeline = timeline_for(document, datetime.now(UTC).date())
        restrictions = {value: reason for value in ASSESSMENT_LABELS
                        if (reason := assessment_block_reason(document, value, datetime.now(UTC).date()))}
        values.setdefault("case_timeline", timeline)
        values.setdefault("case_read_only", document.get("archived_training_edition") is True)
        values.setdefault("permitted_assessments", [value for value in ASSESSMENT_LABELS if value not in restrictions])
        values.setdefault("assessment_restrictions", restrictions)
        hints = {"declassify_without_redactions": "Classification recommendation only; separate access review still applies",
                 "declassify_with_redactions": "Identify information proposed for continued protection and its specific authority",
                 "retain_classification": "Identify current harm, applicable approved exemption and next date/event where required",
                 "specialist_review": "Coordinate with the relevant statutory, special-control or equity authority",
                 "human_review": "Resolve missing authority, source provenance or processing status"}
        values.setdefault("assessment_options", [{"value": value, "label": _assessment_label(value, document),
                          "hint": hints[value], "allowed": value not in restrictions, "reason": restrictions.get(value, "")}
                         for value in ASSESSMENT_LABELS])
    return {
        "request": request,
        "user": user,
        "csrf_token": csrf,
        "app_name": settings.app_name,
        "demo_mode": settings.local_demo,
        "demo_reset_enabled": getattr(settings, "enable_demo_reset", False) is True,
        "upload_enabled": settings.local_demo,
        "version": __version__,
        "analyst_guide_url": guidance_data.DESK_GUIDE_URL,
        "submitted_confirmation": _submission_confirmation(request, user),
        "daily_quota": db.daily_quota_progress(
            user["id"], target=settings.daily_review_quota
        )
        if user
        else None,
        **values,
    }


def _submission_confirmation(request: Request, user: dict[str, Any] | None) -> dict[str, str] | None:
    document_id = request.query_params.get("submitted", "")
    if not user or not DOCUMENT_ID_PATTERN.fullmatch(document_id):
        return None
    document = db.get_document(document_id)
    if not document or not db.can_access_document(document, user) or not _is_eligible(document):
        return None
    assessment = db.get_assessment(document_id, user["id"])
    if not assessment:
        return None
    return {"id": document_id, "title": document["title"],
            "label": _assessment_label(assessment["assessment"], document),
            "url": _review_url(document_id, {"view": "history"} if user["role"] == "analyst" else {}),
            "routing": _workflow_status_label(document["status"])}


@app.get("/healthz")
def health() -> JSONResponse:
    try:
        audit_valid = db.verify_audit_chain().get("valid") is True
    except (OSError, sqlite3.Error, ValueError, TypeError, KeyError):
        # Storage failures and malformed audit data must fail the health contract
        # without disclosing the path, recorded content or verification details.
        audit_valid = False
    return JSONResponse({
        "status": "ok" if audit_valid else "degraded",
        "version": __version__,
        "mode": "demo" if settings.local_demo else "configured",
        "audit_chain_valid": audit_valid,
        "external_ai": False,
    }, status_code=200 if audit_valid else 503)


def _login_form(request: Request, *, error: str | None = None, username: str = "", status_code: int = 200):
    login_csrf = new_token(24)
    response = TEMPLATES.TemplateResponse(
        request=request,
        name="login.html",
        context=_context(request, None, login_csrf, error=error, username=username),
        status_code=status_code,
    )
    response.set_cookie(
        "aegis_login_csrf",
        login_csrf,
        httponly=True,
        secure=settings.secure_cookies,
        samesite="strict",
        max_age=600,
    )
    return response


@app.get("/login", response_class=HTMLResponse)
def login_page(request: Request):
    user, _ = _auth(request)
    if user:
        return RedirectResponse("/", status_code=303)
    return _login_form(request)


@app.post("/login", response_class=HTMLResponse)
def login(
    request: Request,
    username: str = Form(""),
    password: str = Form(""),
    csrf_token: str = Form(""),
):
    cookie_csrf = request.cookies.get("aegis_login_csrf")
    try:
        _check_csrf(csrf_token, cookie_csrf)
    except HTTPException:
        return _login_form(
            request, username=username,
            error="This sign-in form expired or was replaced in another tab. Enter your password and try again.",
            status_code=403,
        )
    if not username.strip() or len(username) > 64 or not password or len(password) > 256:
        return _login_form(
            request, username=username,
            error="Enter a username of 1–64 characters and a password of 1–256 characters.", status_code=400,
        )
    if not LOGIN_VERIFICATION_GATE.acquire(blocking=False):
        response = _login_form(
            request, username=username,
            error="Sign-in is busy. Wait briefly and try again.", status_code=429,
        )
        response.headers["Retry-After"] = "2"
        return response
    try:
        user = db.get_user(username.strip())
        session_token = None
        valid, replacement_hash = verify_password_and_update(
            password, user["password_hash"] if user else DUMMY_PASSWORD_HASH,
        )
        if user is None:
            # Even a successful dummy verification must never identify an account
            # or create/upgrade credentials. Existing account races remain checked
            # in upgrade_password_hash/create_session below.
            valid, replacement_hash = False, None
        if valid and replacement_hash is not None:
            valid = db.upgrade_password_hash(user["id"], user["password_hash"], replacement_hash)
        if valid:
            try:
                session_token, _ = db.create_session(
                    user["id"], expected_password_hash=replacement_hash or user["password_hash"],
                )
            except PermissionError:
                # Revocation or password rotation can race proof; never restore access.
                pass
        if session_token is None:
            db.append_audit(
                actor=username.strip() or "anonymous",
                event_type="LOGIN_FAILED",
                object_type="session",
                object_id="login",
                details={"reason": "invalid_credentials"},
            )
            return _login_form(request, username=username, error="Invalid username or password.", status_code=401)
        db.append_audit(
            actor=user["username"],
            event_type="LOGIN_SUCCEEDED",
            object_type="session",
            object_id=str(user["id"]),
            details={"role": user["role"]},
        )
        response = RedirectResponse("/", status_code=303)
        response.set_cookie(
            "aegis_session",
            session_token,
            httponly=True,
            secure=settings.secure_cookies,
            samesite="strict",
            max_age=settings.session_hours * 3600,
        )
        response.delete_cookie("aegis_login_csrf")
        return response
    finally:
        LOGIN_VERIFICATION_GATE.release()


@app.post("/logout")
def logout(request: Request, csrf_token: str = Form(...)):
    user, expected_csrf = _auth(request)
    if not user:
        return _login_redirect()
    _check_csrf(csrf_token, expected_csrf)
    token = request.cookies.get("aegis_session")
    db.delete_session(token)
    db.append_audit(
        actor=user["username"],
        event_type="LOGOUT",
        object_type="session",
        object_id=str(user["id"]),
    )
    response = _login_redirect()
    response.delete_cookie("aegis_session")
    return response


def _account_filters(q: str = "", access: str = "") -> dict[str, str]:
    filters = {}
    if q.strip():
        filters["q"] = q.strip()[:200]
    if access in {"active", "revoked"}:
        filters["access"] = access
    return filters


def _account_inventory(user: dict[str, Any]) -> list[dict[str, Any]]:
    accounts = db.list_users()
    visible = [item for item in db.list_accessible_documents(user) if _is_eligible(item)]
    for account in accounts:
        owned = [item for item in visible if item.get("assigned_to") == account["id"]]
        assigned = [item for item in owned if work_admissible(item)]
        account["assigned_count"] = len(assigned)
        account["pending_count"] = sum(item["status"] == "new" and not item.get("latest_action")
                                       and not item.get("assessment_count") for item in assigned)
        account["archived_count"] = sum(bool(item.get("archived_training_edition")) for item in owned)
        account["assignment_url"] = f"/?assignee={account['id']}#review-queue"
        account["archive_url"] = f"/?view=archive&assignee={account['id']}#review-queue"
    return accounts


def _accounts_page(
    request: Request,
    user: dict[str, Any],
    csrf: str | None,
    *,
    error: str | None = None,
    message: str | None = None,
    status_code: int = 200,
    account_form: dict[str, str] | None = None,
    deleted_account_id: str = "",
    created_account_id: str = "",
    q: str = "",
    access: str = "",
):
    accounts = _account_inventory(user)
    deleted_account = next((account for account in accounts
                            if str(account["id"]) == deleted_account_id and not account["active"]), None)
    created_account = next((account for account in accounts
                            if str(account["id"]) == created_account_id and account["role"] == "analyst"), None)
    filters = _account_filters(q, access)
    for account in accounts:
        account["revoke_url"] = f"/admin/users/{account['id']}/revoke" + ("?" + urlencode(filters) if filters else "")
    query = filters.get("q", "").casefold()
    matching = [account for account in accounts
                if (not query or query in f"{account['username']} {account['display_name']}".casefold())
                and (not filters.get("access") or bool(account["active"]) == (filters["access"] == "active"))]
    return TEMPLATES.TemplateResponse(
        request=request,
        name="accounts.html",
        context=_context(request, user, csrf, accounts=matching, error=error, message=message,
                         account_form=account_form or {}, deleted_account=deleted_account,
                         created_account=created_account, account_filters=filters,
                         account_query=filters.get("q", ""), account_access=filters.get("access", ""),
                         account_total_count=len(accounts), account_matching_count=len(matching),
                         account_active_count=sum(bool(account["active"]) for account in accounts)),
        status_code=status_code,
    )


@app.get("/admin/users", response_class=HTMLResponse)
def accounts_page(request: Request, completed: str | None = None, account: str = "", q: str = "", access: str = ""):
    user, csrf = _auth(request)
    if not user:
        return _login_redirect()
    if user["role"] != "admin":
        raise HTTPException(status_code=403, detail="Administrator role required")
    messages = {"created": "Regular account created.", "deleted": "Account access revoked and its sessions ended."}
    return _accounts_page(request, user, csrf, message=messages.get(completed),
                          deleted_account_id=account if completed == "deleted" else "",
                          created_account_id=account if completed == "created" else "", q=q, access=access)


@app.post("/admin/users", response_class=HTMLResponse)
def create_regular_account(
    request: Request,
    username: str = Form(""),
    password: str = Form(""),
    display_name: str = Form(""),
    csrf_token: str = Form(""),
    q: str = Form(""),
    access: str = Form(""),
):
    user, expected_csrf = _auth(request)
    if not user:
        return _login_redirect()
    if user["role"] != "admin":
        raise HTTPException(status_code=403, detail="Administrator role required")
    _check_csrf(csrf_token, expected_csrf)
    try:
        created = db.create_regular_user(user["id"], username, password, display_name.strip() or None)
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail="Administrator role required") from exc
    except ValueError as exc:
        return _accounts_page(request, user, expected_csrf, error=str(exc), status_code=400,
                              account_form={"username": username, "display_name": display_name}, q=q, access=access)
    return RedirectResponse(f"/admin/users?completed=created&account={created['id']}#account-roster-title", status_code=303)


@app.get("/admin/users/{user_id}/revoke", response_class=HTMLResponse)
def confirm_account_revocation(request: Request, user_id: int, q: str = "", access: str = ""):
    user, csrf = _auth(request)
    if not user:
        return _login_redirect()
    if user["role"] != "admin":
        raise HTTPException(status_code=403, detail="Administrator role required")
    target = next((account for account in _account_inventory(user) if account["id"] == user_id), None)
    if target is None:
        raise HTTPException(status_code=404, detail="Account not found")
    if target["role"] != "analyst":
        raise HTTPException(status_code=403, detail="Only regular accounts can have access revoked here")
    filters = _account_filters(q, access)
    return_url = "/admin/users" + ("?" + urlencode(filters) if filters else "") + "#account-roster-title"
    return TEMPLATES.TemplateResponse(
        request=request, name="account_revoke.html",
        context=_context(request, user, csrf, target_account=target,
                         account_filters=filters, account_return_url=return_url),
    )


@app.post("/admin/users/{user_id}/delete", response_class=HTMLResponse)
def delete_regular_account(request: Request, user_id: int, csrf_token: str = Form(""),
                           q: str = Form(""), access: str = Form("")):
    user, expected_csrf = _auth(request)
    if not user:
        return _login_redirect()
    if user["role"] != "admin":
        raise HTTPException(status_code=403, detail="Administrator role required")
    _check_csrf(csrf_token, expected_csrf)
    try:
        db.deactivate_regular_user(user["id"], user_id)
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail="Only regular accounts can be deleted by an active administrator") from exc
    except LookupError as exc:
        raise HTTPException(status_code=404, detail="Account not found") from exc
    except ValueError as exc:
        return _accounts_page(request, user, expected_csrf, error=str(exc), status_code=400, q=q, access=access)
    parameters = {**_account_filters(q, access), "completed": "deleted", "account": str(user_id)}
    return RedirectResponse("/admin/users?" + urlencode(parameters) + "#account-roster-title", status_code=303)


@app.get("/", response_class=HTMLResponse)
def queue(request: Request, status: str | None = None, q: str | None = None, assignee: str = "", view: str = ""):
    user, csrf = _auth(request)
    if not user:
        return _login_redirect()
    filters = _review_queue_filters(user, q or "", status or "", assignee, view)
    active_view = ""
    if user["role"] == "analyst":
        active_view = filters.get("view", "history" if status in QUEUE_STATUSES - {"new"} else "pending")
        filters["view"] = active_view
    status_filter = filters.get("status")
    q = filters.get("q", "")
    documents = [item for item in db.list_accessible_documents(
        user, status=status_filter, query=(q or "").strip() or None,
    ) if _is_eligible(item)]
    visible = [item for item in db.list_accessible_documents(user) if _is_eligible(item)]
    archived_case_count = sum(bool(item.get("archived_training_edition")) for item in visible)
    archived_view = user["role"] in {"admin", "supervisor"} and filters.get("view") == "archive"
    if user["role"] in {"admin", "supervisor"}:
        visible = [item for item in visible if bool(item.get("archived_training_edition")) == archived_view]
        documents = [item for item in documents if bool(item.get("archived_training_edition")) == archived_view]
    selected_assignee = ""
    assignment_options = []
    if user["role"] in {"admin", "supervisor"}:
        assignment_options = [{"value": "unassigned", "label": "Unassigned"}] + [
            {"value": str(account["id"]),
             "label": f"{account['display_name']} ({account['username']})" + (" · deleted" if not account["active"] else "")}
            for account in db.list_users()
        ]
        if assignee in {option["value"] for option in assignment_options}:
            selected_assignee = assignee
            documents = [item for item in documents if
                         (item.get("assigned_to") is None if assignee == "unassigned"
                          else str(item.get("assigned_to")) == assignee)]
    claimable = db.list_claimable_documents(user)
    claimable_count = len(claimable)
    pending_case_count = sum(
        item["status"] == "new" and work_admissible(item)
        and not item.get("latest_action") and not item.get("assessment_count")
        for item in visible
    )
    history_case_count = len(visible) - pending_case_count
    if user["role"] == "analyst":
        documents = [item for item in documents if
                     ((item["status"] == "new" and work_admissible(item) and not item.get("latest_action") and not item.get("assessment_count"))
                      == (active_view == "pending"))] if active_view != "available" else []
    if q:
        claimable = db.list_claimable_documents(user, query=q.strip())
    preview_filters = urlencode(_review_queue_filters(user, q or "", status_filter or "", view="available"))
    for item in claimable:
        item["preview_url"] = f"/documents/{item['id']}/preview" + (f"?{preview_filters}" if preview_filters else "")
    metrics = {"total": len(visible), "new": sum(item["status"] == "new" for item in visible)}
    disposition_metrics = {key: 0 for key in ALLOWED_ASSESSMENTS}
    action_to_assessment = {"declassify_candidate": "declassify_without_redactions",
                            "redact_then_release_candidate": "declassify_with_redactions",
                            "continue_withholding": "retain_classification",
                            "specialist_review": "specialist_review", "human_review": "human_review"}
    for item in visible:
        action = item.get("latest_action")
        if action in action_to_assessment:
            disposition_metrics[action_to_assessment[action]] += 1
    profile_path = PROJECT_ROOT / "data" / "demo_documents" / "pdfs" / "upload_profiles.json"
    profiles = json.loads(profile_path.read_text(encoding="utf-8")) if profile_path.exists() else {}
    summaries = {
        profile.get("record_id"): profile.get("summary")
        for profile in profiles.values()
        if profile.get("record_id") and profile.get("summary")
    }
    for document in documents:
        document["review_url"] = _review_url(document["id"], filters)
        document["summary"] = document.get("summary") or summaries.get(
            document["id"],
            f"A {document.get('classification', 'marked')} Department of Defense document concerning {document['title']}.",
        )
        document["case_timeline"] = timeline_for(document, datetime.now(UTC).date())
        document["processing_target"] = db._work_target(document)
        document["review_due_date"] = document["case_timeline"].get("due_date")
    documents.sort(key=db._work_sort_key)
    return TEMPLATES.TemplateResponse(
        request=request,
        name="queue.html",
        context=_context(
            request,
            user,
            csrf,
            documents=documents,
            metrics=metrics,
            disposition_metrics=disposition_metrics,
            claimable_documents=claimable,
            claimable_count=claimable_count,
            pending_case_count=pending_case_count,
            history_case_count=history_case_count,
            active_view=active_view,
            archived_view=archived_view,
            archived_case_count=archived_case_count,
            analyst_view_links=[
                {"value": tab, "label": label, "count": count,
                 "url": _queue_url({**({"q": q} if q else {}), "view": tab})}
                for tab, label, count in (("pending", "To review", pending_case_count),
                                          ("available", "Available documents", claimable_count),
                                          ("history", "Document history", history_case_count))
            ] if user["role"] == "analyst" else [],
            queue_message=_queue_message(request, user, visible),
            navigation_message=_navigation_message(request),
            selected_status=status_filter,
            selected_assignee=selected_assignee,
            assignment_options=assignment_options,
            selected_assignee_label=next((option["label"] for option in assignment_options
                                          if option["value"] == selected_assignee), "All assignments"),
            filtered_result_count=len(claimable) if active_view == "available" else len(documents),
            admin_counts={
                "unassigned": sum(item.get("assigned_to") is None for item in visible),
                "assigned_pending": sum(item.get("assigned_to") is not None and item["status"] == "new"
                                        and not item.get("latest_action") and not item.get("assessment_count") for item in visible),
                "awaiting_authority": sum(item["status"].startswith("awaiting_") for item in visible),
            },
            queue_filters=filters,
            queue_url=_queue_url(filters),
            query=q or "",
        ),
    )


@app.post("/queue/start")
def start_queue(request: Request, csrf_token: str = Form(""), q: str = Form(""), status: str = Form(""), view: str = Form("")):
    user, csrf = _auth(request)
    if not user:
        return _login_redirect()
    if user["role"] != "analyst":
        raise HTTPException(status_code=403, detail="Analyst role required")
    _check_csrf(csrf_token, csrf)
    filters = _review_queue_filters(user, q, status, view=view)
    try:
        target = db.next_review_document(
            user["id"], request.cookies.get("aegis_session"), claim_unassigned=False,
        )
    except PermissionError:
        return _login_redirect()
    if target is None:
        return RedirectResponse(_queue_url({**filters, "queue": "empty"}), status_code=303)
    return RedirectResponse(_review_url(target, filters), status_code=303)


@app.post("/queue/next")
def open_next_case(
    request: Request,
    current_document_id: str = Form(""),
    csrf_token: str = Form(""),
    q: str = Form(""), status: str = Form(""), assignee: str = Form(""), view: str = Form(""),
):
    user, csrf = _auth(request)
    if not user:
        return _login_redirect()
    _check_csrf(csrf_token, csrf)
    if current_document_id and not DOCUMENT_ID_PATTERN.fullmatch(current_document_id):
        raise HTTPException(status_code=404, detail="Document not found")
    return _next_review_response(request, user, current_document_id or None,
                                 queue_filters=_review_queue_filters(user, q, status, assignee, view))


@app.get("/documents/{document_id}/preview", response_class=HTMLResponse)
def preview_case(request: Request, document_id: str, q: str = "", status: str = "", view: str = "available"):
    user, csrf = _auth(request)
    if not user:
        return _login_redirect()
    if user["role"] != "analyst":
        raise HTTPException(status_code=403, detail="Analyst role required")
    if not DOCUMENT_ID_PATTERN.fullmatch(document_id):
        raise HTTPException(status_code=404, detail="Document not available")
    try:
        preview = db.get_case_preview(document_id, user["id"], request.cookies.get("aegis_session"))
    except PermissionError:
        return _login_redirect()
    except LookupError as exc:
        raise HTTPException(status_code=404, detail="Document not available") from exc
    if preview["already_claimed"]:
        return RedirectResponse(_review_url(document_id, _review_queue_filters(user, q, status, view=view)), status_code=303)
    return _case_preview_response(request, user, csrf, document=preview["document"], q=q, status=status, view=view)


@app.get("/documents/{document_id}", response_class=HTMLResponse)
def review_document(request: Request, document_id: str):
    user, csrf = _auth(request)
    if not user:
        return _login_redirect()
    return _render_review_page(
        request, document_id, user, csrf,
        reveal_requested=request.query_params.get("show_recommendation") == "1",
    )


@app.post("/documents/{document_id}/suggestions")
def show_suggestions(request: Request, document_id: str, csrf_token: str = Form("")):
    user, csrf = _auth(request)
    if not user:
        return JSONResponse({"detail": "Your session has expired. Sign in again before opening suggestions."}, status_code=401)
    _check_csrf(csrf_token, csrf)
    if not DOCUMENT_ID_PATTERN.fullmatch(document_id):
        raise HTTPException(status_code=404, detail="Document not found")
    document = _accessible_document(document_id, user)
    if not _is_eligible(document):
        raise HTTPException(status_code=404, detail="Document not found")
    stored = db.get_recommendation(document_id)
    if not stored:
        return JSONResponse({"detail": "Suggestions are temporarily unavailable for this document. Try again later."}, status_code=503)
    result = stored["result"]
    context = _suggestion_context(document, result)
    content = TEMPLATES.get_template("partials/suggestion_content.html").render(**context)
    findings = [
        {"id": str(finding.get("finding_id", finding.get("rule_id", finding.get("id", index)))),
         "title": str(finding.get("title", finding.get("label", "Finding")))}
        for index, finding in enumerate(result.get("findings", []), 1) if isinstance(finding, dict)
    ]
    try:
        # Track prepared delivery only after rendering succeeds, and recheck the
        # current identity and assignment before releasing the response.
        db.record_recommendation_view(document_id, user["id"], request.cookies.get("aegis_session"))
    except PermissionError:
        return JSONResponse({"detail": "Your session has expired. Sign in again before opening suggestions."}, status_code=401)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail="Document not found") from exc
    return JSONResponse({"html": content, "findings": findings, "suggested_redactions": context["suggested_redactions"]})


@app.get("/documents/{document_id}/review-session")
def review_session(request: Request, document_id: str):
    """Check a live workspace before leaving an edited form; never persist a draft."""
    user, csrf = _auth(request)
    if not user:
        return JSONResponse({"detail": "Sign in again to continue. Your entries are still on this page."}, status_code=401)
    if not DOCUMENT_ID_PATTERN.fullmatch(document_id):
        raise HTTPException(status_code=404, detail="Document not available")
    document = _accessible_document(document_id, user)
    if not _is_eligible(document):
        raise HTTPException(status_code=404, detail="Document not available")
    payload = {"csrf_token": csrf, "user_id": user["id"],
               "can_submit": work_admissible(document) and db.get_latest_assessment(document_id) is None}
    if document.get("archived_training_edition"):
        payload["detail"] = "This archived training edition is retained for reference and cannot receive new recommendations."
    return JSONResponse(payload)


def _render_review_page(
    request: Request,
    document_id: str,
    user: dict[str, Any],
    csrf: str | None,
    *,
    reveal_requested: bool = False,
    form_state: dict[str, Any] | None = None,
    form_errors: dict[str, str] | None = None,
    status_code: int = 200,
    queue_filters: dict[str, str] | None = None,
    assignment_error: str = "",
):
    """Render the same authorized case for initial review and correctable errors."""
    if not DOCUMENT_ID_PATTERN.fullmatch(document_id):
        raise HTTPException(status_code=404)
    document = _accessible_document(document_id, user)
    if not _is_eligible(document):
        raise HTTPException(status_code=404, detail="Document not found")
    filters = queue_filters if queue_filters is not None else _review_queue_filters(
        user, request.query_params.get("q", ""), request.query_params.get("status", ""),
        request.query_params.get("assignee", ""), request.query_params.get("view", ""),
    )
    accounts = db.list_users() if user["role"] in {"admin", "supervisor"} else [user]
    owner = next((account for account in accounts if account["id"] == document.get("assigned_to")), None)
    selected_analyst_id = str(owner["id"]) if owner and owner["active"] and owner["role"] == "analyst" else ""
    assignment_message = ""
    if user["role"] == "admin" and request.query_params.get("assigned") == "1":
        assignment_message = (f"Assignment saved. Current assignment: {owner['display_name']} ({owner['username']})."
                              if owner else "This document is currently unassigned.")
    decision = db.get_latest_decision(document_id)
    own_assessment = db.get_assessment(document_id, user["id"])
    assessment = own_assessment or (db.get_latest_assessment(document_id) if decision else None)
    saved_redactions, saved_redactions_invalid = _saved_redaction_view(document["body"], decision)
    if reveal_requested and db.get_recommendation(document_id):
        try:
            db.record_recommendation_view(document_id, user["id"], request.cookies.get("aegis_session"))
        except PermissionError:
            return _login_redirect()
        except LookupError as exc:
            raise HTTPException(status_code=404, detail="Document not found") from exc
    recommendation = db.get_recommendation(document_id) if assessment or reveal_requested else None
    recommendation_result = recommendation["result"] if recommendation else None
    queue_documents = sorted(
        [item for item in db.list_accessible_documents(user) if _is_eligible(item)],
        key=db._work_sort_key,
    )
    queue_index = next(
        (index for index, item in enumerate(queue_documents) if item["id"] == document_id), 0
    )
    previous_document = queue_documents[queue_index - 1] if queue_index > 0 else None
    pending_documents = [
        item for item in queue_documents
        if item["id"] != document_id and item["status"] == "new" and work_admissible(item)
        and not item.get("latest_action") and not item.get("assessment_count")
    ]
    pending_case_count = sum(
        item["status"] == "new" and work_admissible(item)
        and not item.get("latest_action") and not item.get("assessment_count")
        for item in queue_documents
    )
    next_document = pending_documents[0] if pending_documents else None
    claimable_count = len(db.list_claimable_documents(user))
    can_claim_next = user["role"] == "analyst" and next_document is None and claimable_count > 0
    if user["role"] == "analyst":
        previous_reason = (
            "This is the only document in your assigned history."
            if len(queue_documents) == 1 else "This is the first document in your assigned history."
        )
        next_reason = "No other unreviewed assigned documents or unassigned training documents are available right now."
    else:
        previous_reason = "This is the first document in the history available to you."
        next_reason = "There are no other unreviewed documents available in this queue."
    suggestions = _suggestion_context(document, recommendation_result)
    return TEMPLATES.TemplateResponse(
        request=request,
        name="review.html",
        status_code=status_code,
        context=_context(
            request,
            user,
            csrf,
            document=document,
            assessment=assessment,
            saved_redactions=saved_redactions,
            saved_redactions_invalid=saved_redactions_invalid,
            form_state=form_state or {"assessment": "", "rationale": "", "redactions": [], "finding_ids": []},
            form_errors=form_errors or {},
            **suggestions,
            decision=decision,
            eligible_on=timeline_for(document).get("effective_25_date"),
            events=db.list_audit_events(object_id=document_id, limit=25, since_reset=True),
            actions=ALLOWED_DECISIONS,
            previous_document=previous_document,
            next_document=next_document,
            previous_review_url=_review_url(previous_document["id"], filters) if previous_document else "",
            next_review_url=_review_url(next_document["id"], filters) if next_document else "",
            queue_filters=filters,
            queue_url=_queue_url(filters),
            assignment_owner=owner,
            selected_analyst_id=selected_analyst_id,
            assignment_error=assignment_error,
            assignment_message=assignment_message,
            next_document_is_pending=next_document is not None,
            assigned_case_count=len(queue_documents),
            pending_case_count=pending_case_count,
            history_case_count=len(queue_documents) - pending_case_count,
            claimable_count=claimable_count,
            can_claim_next=can_claim_next,
            previous_unavailable_reason=previous_reason,
            next_unavailable_reason=next_reason,
            navigation_message=_navigation_message(request),
            assignable_users=[item for item in accounts if item["active"] and item["role"] == "analyst"] if user["role"] == "admin" else [],
        ),
    )


def _assessment_error_response(
    request: Request,
    document_id: str,
    form_state: dict[str, Any],
    form_errors: dict[str, str],
    *,
    status_code: int = 400,
    queue_filters: dict[str, str] | None = None,
):
    # Recheck current authorization before redisplaying a failed submission.
    user, csrf = _auth(request)
    if not user:
        return _login_redirect()
    return _render_review_page(
        request, document_id, user, csrf,
        reveal_requested=db.recommendation_was_presented(document_id, user["id"]),
        form_state=form_state, form_errors=form_errors, status_code=status_code,
        queue_filters=queue_filters,
    )


@app.post("/documents/{document_id}/claim")
def claim_case(
    request: Request,
    document_id: str,
    csrf_token: str = Form(""),
    q: str = Form(""),
    status: str = Form(""),
    intent: str = Form("queue"),
    from_preview: str = Form(""),
    view: str = Form("available"),
):
    user, csrf = _auth(request)
    if not user:
        return _login_redirect()
    _check_csrf(csrf_token, csrf)
    if intent not in {"queue", "start"}:
        return _case_preview_response(
            request, user, csrf, q=q, status=status, view=view, status_code=400,
            error="Choose whether to add this document to your queue or start working now.",
        )
    try:
        document = db.get_document(document_id)
        if not document or not _is_eligible(document):
            raise LookupError("Document not found")
        db.claim_document(document_id, user["id"], request.cookies.get("aegis_session"))
    except PermissionError:
        return _login_redirect()
    except LookupError as exc:
        return _case_preview_response(
            request, user, csrf, q=q, status=status, view=view,
            status_code=409 if from_preview == "1" else 404,
            error="This document is no longer available to claim. Another analyst may have claimed it. Return to available documents and choose another document.",
        )
    except ValueError as exc:
        return _case_preview_response(
            request, user, csrf, q=q, status=status, view=view, status_code=409,
            error="This document is no longer available to claim. Another analyst may have claimed it. Return to available documents and choose another document.",
        )
    if intent == "start":
        return RedirectResponse(_review_url(document_id, _review_queue_filters(user, q, status, view=view)), status_code=303)
    parameters = {"queue": "added", "case": document_id}
    parameters.update(_review_queue_filters(user, q, status, view=view))
    return RedirectResponse(_queue_url(parameters), status_code=303)


@app.post("/documents/{document_id}/assign")
def assign_case(
    request: Request, document_id: str, analyst_id: str = Form(""), csrf_token: str = Form(""),
    q: str = Form(""), status: str = Form(""), assignee: str = Form(""),
):
    user, csrf = _auth(request)
    if not user:
        return _login_redirect()
    if user["role"] != "admin":
        raise HTTPException(status_code=403, detail="Administrator role required")
    _check_csrf(csrf_token, csrf)
    filters = _review_queue_filters(user, q, status, assignee)
    _accessible_document(document_id, user)
    if not analyst_id.isascii() or not analyst_id.isdecimal() or len(analyst_id) > 19 or not 1 <= int(analyst_id) <= 2**63 - 1:
        return _render_review_page(request, document_id, user, csrf, queue_filters=filters,
                                   assignment_error="Choose an active analyst before assigning this document.", status_code=400)
    try:
        db.assign_document(document_id, int(analyst_id), user["id"], request.cookies.get("aegis_session"))
    except PermissionError:
        return _login_redirect()
    except LookupError as exc:
        raise HTTPException(status_code=404, detail="Document or active analyst not found") from exc
    except ValueError as exc:
        return _render_review_page(request, document_id, user, csrf, queue_filters=filters,
                                   assignment_error=str(exc), status_code=409)
    parameters = {**filters, "assigned": "1"}
    return RedirectResponse(_review_url(document_id, parameters), status_code=303)


@app.post("/documents/{document_id}/assessment")
def submit_assessment(
    request: Request,
    document_id: str,
    assessment: str = Form(""),
    rationale: str = Form(""),
    redactions_json: str = Form("[]"),
    finding_ids: list[str] = Form(default=[]),
    csrf_token: str = Form(""),
    q: str = Form(""), status: str = Form(""), assignee: str = Form(""), view: str = Form(""),
):
    user, expected_csrf = _auth(request)
    if not user:
        return _login_redirect()
    _check_csrf(csrf_token, expected_csrf)
    document = _accessible_document(document_id, user)
    filters = _review_queue_filters(user, q, status, assignee, view)
    if not _is_eligible(document):
        raise HTTPException(status_code=404, detail="Document not found")
    existing_assessment = db.get_latest_assessment(document_id)
    form_state = {"assessment": assessment, "rationale": rationale, "redactions": [], "finding_ids": finding_ids}
    if existing_assessment:
        return _assessment_error_response(
            request, document_id, form_state,
            {"form": "This document already has a submitted assessment. Review the recorded disposition below."},
            status_code=409,
            queue_filters=filters,
        )
    errors: dict[str, str] = {}
    if assessment not in ALLOWED_ASSESSMENTS:
        errors["assessment"] = "Choose one recommended disposition."
    elif restriction := assessment_block_reason(document, assessment, datetime.now(UTC).date()):
        errors["assessment"] = restriction
    minimum = 40 if assessment == "retain_classification" else 20
    if len(rationale.strip()) < minimum:
        errors["rationale"] = (
            "Explain the specific reason for retaining classification in at least 40 characters."
            if minimum == 40 else "Explain your recommendation in at least 20 characters."
        )
    elif len(rationale) > 4000:
        errors["rationale"] = "Shorten your rationale to 4,000 characters or fewer."
    elif "\x00" in rationale:
        errors["rationale"] = "Remove the unsupported control character from your rationale."
    redactions = []
    try:
        redactions = _parse_redactions(redactions_json, len(document["body"]))
        form_state["redactions"] = redactions
    except HTTPException as exc:
        errors["redactions"] = str(exc.detail)
    try:
        _validate_evidence_ids(document_id, finding_ids)
    except HTTPException as exc:
        errors["evidence"] = str(exc.detail)
    if assessment == "declassify_without_redactions" and redactions:
        errors["redactions"] = (
            "Remove the candidate blackouts before recommending declassification without redactions, "
            "or choose Declassify with redactions."
        )
    if assessment == "declassify_with_redactions" and not redactions and not finding_ids and "redactions" not in errors:
        errors["redactions"] = (
            "For declassification with redactions, select at least one evidence finding "
            "or mark a passage in the document and give a reason for its redaction."
        )
    if errors:
        return _assessment_error_response(request, document_id, form_state, errors, queue_filters=filters)
    action = {
        "declassify_without_redactions": "declassify_candidate",
        "declassify_with_redactions": "redact_then_release_candidate",
        "retain_classification": "continue_withholding",
        "specialist_review": "specialist_review",
        "human_review": "human_review",
    }[assessment]
    try:
        db.submit_policy_assessment(
            document_id,
            user["id"], request.cookies.get("aegis_session"), assessment, rationale.strip(),
            action, redactions, finding_ids, recommendation_was_hidden=False,
        )
    except PermissionError:
        return _login_redirect()
    except LookupError as exc:
        raise HTTPException(status_code=404, detail="Document not found") from exc
    except sqlite3.IntegrityError as exc:
        return _assessment_error_response(
            request, document_id, form_state,
            {"form": "This document was already submitted. Review the recorded disposition below."},
            status_code=409,
            queue_filters=filters,
        )
    except ValueError as exc:
        return _assessment_error_response(
            request, document_id, form_state, {"form": str(exc)}, status_code=409, queue_filters=filters,
        )
    return _next_review_response(request, user, document_id, queue_filters=filters, submitted_document_id=document_id)


def _parse_redactions(raw: str, body_length: int) -> list[dict[str, Any]]:
    if not raw.strip():
        return []
    try:
        redactions = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise HTTPException(status_code=400, detail="Invalid redaction data") from exc
    if not isinstance(redactions, list) or len(redactions) > 100:
        raise HTTPException(status_code=400, detail="Invalid redaction list")
    cleaned: list[dict[str, Any]] = []
    occupied: list[tuple[int, int]] = []
    for item in redactions:
        if not isinstance(item, dict):
            raise HTTPException(status_code=400, detail="Invalid redaction item")
        start, end = item.get("start"), item.get("end")
        reason = item.get("reason")
        if isinstance(start, bool) or isinstance(end, bool) or not isinstance(start, int) or not isinstance(end, int) or start < 0 or end <= start or end > body_length:
            raise HTTPException(status_code=400, detail="Redaction offsets are outside the document text")
        if not isinstance(reason, str) or not 1 <= len(reason.strip()) <= 300 or "\x00" in reason:
            raise HTTPException(status_code=400, detail="Give each candidate redaction a reason of 1–300 characters.")
        if any(start < prior_end and end > prior_start for prior_start, prior_end in occupied):
            raise HTTPException(status_code=400, detail="Redaction spans may not overlap")
        occupied.append((start, end))
        cleaned.append({"start": start, "end": end, "reason": reason.strip()})
    return sorted(cleaned, key=lambda item: item["start"])


def _validate_evidence_ids(document_id: str, finding_ids: list[str]) -> None:
    stored = db.get_recommendation(document_id)
    findings = stored["result"].get("findings", []) if stored else []
    allowed = {str(item.get("finding_id", item.get("rule_id", item.get("id", index))))
               for index, item in enumerate(findings, start=1) if isinstance(item, dict)}
    if len(finding_ids) > 100 or len(set(finding_ids)) != len(finding_ids) or any(identifier not in allowed for identifier in finding_ids):
        raise HTTPException(status_code=400, detail="Select evidence findings available for this document")


@app.post("/documents/{document_id}/decision")
def submit_decision(
    request: Request,
    document_id: str,
    action: str = Form(...),
    rationale: str = Form(..., min_length=20, max_length=6000),
    redactions_json: str = Form("[]"),
    finding_ids: list[str] = Form(default=[]),
    csrf_token: str = Form(...),
):
    user, expected_csrf = _auth(request)
    if not user:
        return _login_redirect()
    _check_csrf(csrf_token, expected_csrf)
    if action not in ALLOWED_DECISIONS:
        raise HTTPException(status_code=400, detail="Unsupported decision")
    document = _accessible_document(document_id, user)
    if not _is_eligible(document):
        raise HTTPException(status_code=404, detail="Document not found")
    if not db.get_assessment(document_id, user["id"]):
        raise HTTPException(status_code=409, detail="Submit an independent assessment before a decision")
    if action == "continue_withholding" and len(rationale.strip()) < 40:
        raise HTTPException(status_code=400, detail="Continued withholding requires a specific rationale (40+ characters)")
    redactions = _parse_redactions(redactions_json, len(document["body"]))
    _validate_evidence_ids(document_id, finding_ids)
    if action == "redact_then_release_candidate" and not redactions and not finding_ids:
        raise HTTPException(status_code=400, detail="Select at least one evidence finding or text span for redaction")
    try:
        decision_id = db.save_policy_decision(
            document_id,
            user["id"], request.cookies.get("aegis_session"),
            action,
            rationale.strip(),
            redactions,
            finding_ids,
        )
    except PermissionError:
        return _login_redirect()
    except LookupError as exc:
        raise HTTPException(status_code=404, detail="Document not found") from exc
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    stored = db.get_recommendation(document_id)
    engine_recommendation = stored["result"].get("recommendation") if stored else None
    normalized_action = {
        "declassify_candidate": "REVIEW_FOR_DECLASSIFICATION",
        "redact_then_release_candidate": "REVIEW_FOR_DECLASSIFICATION",
        "continue_withholding": "HUMAN_REVIEW_REQUIRED",
        "refer": "REFER",
        "specialist_review": "SPECIALIST_REVIEW",
        "human_review": "HUMAN_REVIEW_REQUIRED",
    }[action]
    if engine_recommendation and normalized_action != engine_recommendation:
        db.append_audit(
            actor=user["username"],
            event_type="RECOMMENDATION_OVERRIDDEN",
            object_type="document",
            object_id=document_id,
            details={
                "decision_id": decision_id,
                "engine_recommendation": engine_recommendation,
                "analyst_action": action,
                "rationale_recorded": True,
            },
        )
    return _next_review_response(request, user, document_id)


@app.post("/decisions/{decision_id}/supervisor-review")
def supervisor_review(
    request: Request,
    decision_id: int,
    outcome: str = Form(...),
    rationale: str = Form(..., min_length=20, max_length=4000),
    csrf_token: str = Form(...),
):
    user, expected_csrf = _auth(request)
    if not user:
        return _login_redirect()
    _check_csrf(csrf_token, expected_csrf)
    if user["role"] not in {"supervisor", "admin"}:
        raise HTTPException(status_code=403, detail="Supervisor role required")
    raise HTTPException(status_code=403, detail="Agency declassification, exemption and public-release approvals are outside this initial-review prototype. A platform account role is not an agency delegation of authority.")


def _require_upload_enabled() -> None:
    if not settings.local_demo:
        raise HTTPException(status_code=403, detail="Uploads are disabled; use the bundled synthetic documents")


@app.get("/upload", response_class=HTMLResponse, dependencies=[Depends(_require_upload_enabled)])
def upload_page(request: Request):
    user, csrf = _auth(request)
    if not user:
        return _login_redirect()
    return TEMPLATES.TemplateResponse(
        request=request,
        name="upload.html",
        context=_context(request, user, csrf, max_mb=settings.max_upload_bytes // (1024 * 1024)),
    )


def _extract_upload(payload: bytes, filename: str) -> tuple[str, str]:
    suffix = Path(filename).suffix.lower()
    if suffix == ".txt":
        if b"\x00" in payload:
            raise HTTPException(status_code=400, detail="Binary content is not accepted as text")
        try:
            return payload.decode("utf-8"), "uploaded_text"
        except UnicodeDecodeError as exc:
            raise HTTPException(status_code=400, detail="Text files must use UTF-8") from exc
    if suffix == ".pdf":
        if not payload.startswith(b"%PDF"):
            raise HTTPException(status_code=400, detail="The uploaded file is not a valid PDF")
        try:
            reader = PdfReader(io.BytesIO(payload))
            if reader.is_encrypted:
                raise HTTPException(status_code=400, detail="Encrypted PDFs are not supported")
            if len(reader.pages) > settings.max_pdf_pages:
                raise HTTPException(status_code=413, detail="PDF page limit exceeded")
            text = "\n\n".join((page.extract_text() or "") for page in reader.pages)
        except HTTPException:
            raise
        except Exception as exc:
            raise HTTPException(status_code=400, detail="PDF text extraction failed") from exc
        if not text.strip():
            raise HTTPException(status_code=400, detail="No embedded text found; OCR is outside this prototype")
        return text, "uploaded_pdf_text_extraction"
    raise HTTPException(status_code=415, detail="Only UTF-8 .txt and text-based .pdf files are accepted")


@app.post("/upload", dependencies=[Depends(_require_upload_enabled)])
async def upload_document(
    request: Request,
    file: UploadFile = File(...),
    title: str = Form(..., min_length=3, max_length=200),
    document_date: str = Form(...),
    handling_status: str = Form("SANITIZED-SYNTHETIC"),
    classification: str = Form("CONFIDENTIAL"),
    original_classification: str = Form("CONFIDENTIAL"),
    originating_agency: str = Form("STATE", max_length=80),
    reviewing_agency: str = Form("STATE", max_length=80),
    equity_agencies: str = Form("STATE", max_length=300),
    review_type: str = Form("AUTOMATIC"),
    permanent_historical_value: str = Form("unknown"),
    prior_declassification_status: str = Form("NONE"),
    state_equity: str | None = Form(None),
    equity_review_complete: str | None = Form(None),
    other_agency_record: str | None = Form(None),
    referral_required: str | None = Form(None),
    release_review_completed: str | None = Form(None),
    release_withholding_authorities: str = Form("", max_length=1000),
    release_segregable: str = Form("unknown"),
    content_signals: list[str] = Form(default=[]),
    attestation: str | None = Form(None),
    csrf_token: str = Form(...),
):
    user, expected_csrf = _auth(request)
    if not user:
        return _login_redirect()
    _check_csrf(csrf_token, expected_csrf)
    if attestation != "accepted":
        raise HTTPException(status_code=400, detail="Training-data attestation is required")
    try:
        parsed_date = datetime.strptime(document_date, "%Y-%m-%d").date()
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="Source date must be YYYY-MM-DD") from exc
    if not _is_eligible({"document_date": parsed_date.isoformat(), "review_type": review_type}):
        raise HTTPException(
            status_code=400,
            detail="A supported review track and valid non-future source date are required; 25 years is not a universal intake restriction",
        )
    handling_status = handling_status.upper().strip()
    if handling_status not in {"UNCLASSIFIED", "DECLASSIFIED", "SANITIZED-SYNTHETIC"}:
        raise HTTPException(status_code=400, detail="Unsupported input handling status")
    classification = classification.upper().strip()
    original_classification = original_classification.upper().strip()
    allowed_markings = {"UNCLASSIFIED", "DECLASSIFIED", "SBU", "CUI", "CONFIDENTIAL", "SECRET", "TOP SECRET", "TS/SCI"}
    if classification not in allowed_markings or original_classification not in allowed_markings:
        raise HTTPException(status_code=400, detail="Unsupported simulated classification marking")
    if handling_status != "SANITIZED-SYNTHETIC" and classification not in {"UNCLASSIFIED", "DECLASSIFIED"}:
        raise HTTPException(
            status_code=400,
            detail="Classified markings may be simulated only on an attested synthetic/sanitized input",
        )
    review_type = review_type.upper().strip()
    if normalize_review_type(review_type) not in {"AUTOMATIC", "SYSTEMATIC", "MANDATORY_DECLASSIFICATION_REVIEW", "FOIA", "SPECIALIST", "STATUS_VERIFICATION", "RELEASE"}:
        raise HTTPException(status_code=400, detail="Unsupported review type")
    permanent_historical_value = permanent_historical_value.lower().strip()
    prior_declassification_status = prior_declassification_status.upper().strip()
    if permanent_historical_value not in {"true", "false", "unknown"}:
        raise HTTPException(status_code=400, detail="Invalid permanent-record value")
    if prior_declassification_status not in {"NONE", "FULL", "PARTIAL"}:
        raise HTTPException(status_code=400, detail="Invalid prior declassification status")
    release_segregable = release_segregable.lower().strip()
    if release_segregable not in {"true", "false", "unknown"}:
        raise HTTPException(status_code=400, detail="Invalid release segregability value")
    release_authorities = [
        value.strip()
        for value in release_withholding_authorities.split(";")
        if value.strip()
    ]
    unknown_signals = sorted(set(content_signals) - ALLOWED_CONTENT_SIGNALS)
    if unknown_signals:
        raise HTTPException(status_code=400, detail=f"Unsupported controlled signal: {unknown_signals[0]}")
    payload = await file.read(settings.max_upload_bytes + 1)
    if len(payload) > settings.max_upload_bytes:
        raise HTTPException(status_code=413, detail="Upload size limit exceeded")
    text, source_type = _extract_upload(payload, file.filename or "upload")
    digest = hashlib.sha256(text.encode("utf-8")).hexdigest()
    timestamp = datetime.now(UTC).strftime("%Y%m%d%H%M%S")
    document_id = f"UPL-{timestamp}-{digest[:8].upper()}"
    equities = sorted({value.strip().upper() for value in equity_agencies.split(",") if value.strip()})
    equity_records = [
        {
            "agency": agency,
            "equity_present": True,
            "referral_required": referral_required == "true",
        }
        for agency in equities
    ]
    permanent_value = {"true": True, "false": False, "unknown": None}[permanent_historical_value]
    document = {
        "id": document_id,
        "title": title.strip(),
        "text": text,
        "document_date": document_date,
        "classification": classification,
        "original_classification": original_classification,
        "originating_agency": originating_agency.strip().upper(),
        "reviewing_agency": reviewing_agency.strip().upper(),
        "equity_agencies": equity_records,
        "markings": [classification],
        "permanent_historical_value": permanent_value,
        "review_type": review_type,
        "prior_declassification": {"status": prior_declassification_status},
        "content_signals": sorted(set(content_signals)),
        "release_review": {
            "completed": release_review_completed == "true",
            "has_nonclassification_withholdings": bool(release_authorities),
            "nonclassification_withholdings": release_authorities,
            "segregable": {"true": True, "false": False, "unknown": None}[
                release_segregable
            ],
        },
        "state_equity": state_equity == "true",
        "equity_review_complete": equity_review_complete == "true",
        "other_agency_record": other_agency_record == "true",
        "active_review_cohort": True,
        "handling_notice": "UNCLASSIFIED // SYNTHETIC TRAINING DATA ONLY" if handling_status == "SANITIZED-SYNTHETIC" else f"{handling_status} INPUT",
        "source_handling_status": handling_status,
        "synthetic": handling_status == "SANITIZED-SYNTHETIC",
        "source_type": source_type,
        "guide_profile": settings.guidance_profile,
    }
    if not db.insert_document(document, actor=user["username"]):
        raise HTTPException(status_code=409, detail="This content has already been ingested")
    stored = db.get_document(document_id)
    assert stored is not None
    db.save_recommendation(document_id, _run_recommendation(stored), actor=user["username"])
    db.append_audit(
        actor=user["username"],
        event_type="TRAINING_DATA_ATTESTED",
        object_type="document",
        object_id=document_id,
        details={
            "input_handling_status": handling_status,
            "simulated_classification": classification,
            "controlled_signals": sorted(set(content_signals)),
            "original_file_retained": False,
        },
    )
    return RedirectResponse(f"/documents/{document_id}", status_code=303)


@app.get("/guidance", response_class=HTMLResponse)
def guidance(request: Request, q: str = ""):
    user, csrf = _auth(request)
    if not user:
        return _login_redirect()
    manifest_path = PROJECT_ROOT / "data" / "guidance" / "guidance_manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8")) if manifest_path.exists() else {"sources": []}
    query = q.strip()[:200]
    sources = guidance_data.get_guidance_catalog()
    primary_guide = next((source for source in sources if source["kind"] == "synthetic_aid"), None)
    catalog = [source for source in sources if source["kind"] != "synthetic_aid"]
    if query:
        terms = query.casefold().split()
        catalog = [source for source in catalog if all(
            term in " ".join(str(source.get(key, "")) for key in ("title", "role", "id", "version_label", "kind")).casefold()
            for term in terms
        )]
    return TEMPLATES.TemplateResponse(
        request=request,
        name="guidance.html",
        context=_context(request, user, csrf, manifest=manifest, primary_guide=primary_guide,
                         guidance_catalog=catalog, guidance_query=query),
    )


def _guidance_reader_response(request: Request, user: dict[str, Any], csrf: str | None, source_id: str):
    source = next((item for item in guidance_data.get_guidance_catalog() if item["id"] == source_id), None)
    if source is None:
        raise HTTPException(status_code=404, detail="Guidance reader not found")
    if source["kind"] == "synthetic_aid":
        view = guidance_data.get_desk_guide_view(source_id)
        return TEMPLATES.TemplateResponse(
            request=request,
            name="desk_guide.html",
            status_code=200 if view else 503,
            context=_context(
                request, user, csrf,
                guide_source=view["source"] if view else None,
                guide_content=view["content"] if view else "",
                guide_unavailable=view is None,
            ),
        )
    view = guidance_data.get_reference_reader(source_id)
    page_count = view["pdf_page_count"] if view else 1
    try:
        page = min(page_count, max(1, int(request.query_params.get("page", "1"))))
    except ValueError:
        page = 1
    return TEMPLATES.TemplateResponse(
        request=request,
        name="publication_reader.html",
        status_code=200 if view else 503,
        context=_context(
            request, user, csrf,
            publication=view["source"] if view else None,
            publication_unavailable=view is None,
            pdf_page=page, pdf_page_count=page_count,
        ),
    )


@app.get("/guidance/read/{source_id}", response_class=HTMLResponse)
def guidance_reader(request: Request, source_id: str):
    user, csrf = _auth(request)
    if not user:
        return _login_redirect()
    return _guidance_reader_response(request, user, csrf, source_id)


@app.get("/guidance/files/{filename}")
def guidance_file(request: Request, filename: str):
    user, csrf = _auth(request)
    if not user:
        return _login_redirect()
    source_id = guidance_data.source_id_for_file(filename)
    if source_id is None:
        raise HTTPException(status_code=404, detail="Guidance file not found")
    if filename.endswith(".html"):
        return _guidance_reader_response(request, user, csrf, source_id)
    view = guidance_data.get_reference_reader(source_id)
    if view is None:
        return _guidance_reader_response(request, user, csrf, source_id)
    return Response(content=view["content"], media_type="application/pdf")


def _audit_activity_summary(event: dict[str, Any], accounts: dict[int, dict[str, Any]]) -> str:
    details = event.get("details") if isinstance(event.get("details"), dict) else {}
    if event["event_type"] == "CASE_ASSIGNED":
        target_id = details.get("assigned_to")
        target = accounts.get(target_id) if type(target_id) is int else None
        return f"Assigned to {target['display_name']} ({target['username']})." if target else "Document assignment recorded."
    if event["event_type"] == "USER_CREATED":
        return f"Regular account created for {details.get('username', 'the recorded user')}."
    if event["event_type"] == "USER_DEACTIVATED":
        return f"Access revoked for {details.get('username', 'the recorded user')}; attribution and document history retained."
    if event["event_type"] == "INITIAL_RECOMMENDATION_ROUTED":
        return "Recommendation recorded; " + _workflow_status_label(details.get("route_status", "")).lower() + "."
    if event["event_type"] == "ANALYST_INITIAL_RECOMMENDATION_SUBMITTED":
        return "An analyst's initial recommendation was saved; this is not an official release decision."
    if event["event_type"] == "DECISION_RECORD_EXPORTED":
        return "The source and saved review evidence were exported as JSON, not as a sanitized release copy."
    return ""


@app.get("/audit", response_class=HTMLResponse)
def audit_log(request: Request, q: str = "", page: str = "1"):
    user, csrf = _auth(request)
    if not user:
        return _login_redirect()
    if user["role"] not in {"supervisor", "admin"}:
        raise HTTPException(status_code=403, detail="Supervisor or administrator role required")
    recent = db.list_audit_events(limit=500)
    verification = db.verify_audit_chain()
    query = q.strip()[:200]
    accounts = {account["id"]: account for account in db.list_users()}
    actor_names = {account["username"]: account["display_name"] for account in accounts.values()}
    matching = []
    for event in recent:
        event["activity_summary"] = _audit_activity_summary(event, accounts)
        event["actor_display"] = actor_names.get(event["actor"], event["actor"])
        event["activity_title"] = {"USER_DEACTIVATED": "Account access revoked", "CASE_ASSIGNED": "Document assigned", "CASE_CLAIMED": "Document claimed", "CASE_PREVIEWED": "Document previewed", "CASE_ACCESS_DENIED": "Document access denied", "DECISION_RECORD_EXPORTED": "Document exported", "DOCUMENT_INGESTED": "Document ingested", "BUNDLED_DEMO_DOCUMENT_REFRESHED": "Training document source refreshed"}.get(
            event["event_type"], event["event_type"].replace("_", " ").title())
        text = " ".join(str(event.get(key, ""))
                        for key in ("actor", "actor_display", "event_type", "activity_title", "activity_summary", "object_type", "object_id", "details")).casefold()
        if not query or query.casefold() in text or query.casefold() in text.replace("_", " "):
            matching.append(event)
    page_count = max(1, (len(matching) + 49) // 50)
    try:
        page_number = int(page)
    except ValueError:
        page_number = 1
    if not 1 <= page_number <= page_count:
        page_number = 1
    documents = {document["id"] for document in db.list_accessible_documents(user)}
    for event in matching:
        event["case_url"] = (f"/documents/{event['object_id']}"
                             if event["object_type"] == "document" and event["object_id"] in documents
                             and DOCUMENT_ID_PATTERN.fullmatch(event["object_id"]) else None)
        target = accounts.get(int(event["object_id"])) if event["object_type"] == "user" and str(event["object_id"]).isascii() and str(event["object_id"]).isdecimal() and len(str(event["object_id"])) <= 19 else None
        event["object_display"] = target["username"] if target else event["object_id"]
    def page_url(number: int) -> str:
        return "/audit?" + urlencode({"q": query, "page": number}) + "#audit-events-title"
    return TEMPLATES.TemplateResponse(
        request=request,
        name="audit.html",
        context=_context(
            request,
            user,
            csrf,
            events=matching[(page_number - 1) * 50:page_number * 50],
            verification=verification,
            audit_query=query, audit_page=page_number, audit_page_count=page_count,
            audit_filtered_count=len(matching), audit_recent_count=len(recent),
            audit_total_count=verification["events"],
            audit_previous_url=page_url(page_number - 1) if page_number > 1 else None,
            audit_next_url=page_url(page_number + 1) if page_number < page_count else None,
        ),
    )


def _record_export_response(request: Request, document_id: str, *, download: bool):
    """Use the same current-session authorization and atomic receipt for both APIs."""
    user, _ = _auth(request)
    if not user:
        return _login_redirect() if download else JSONResponse({"detail": "Authentication required"}, status_code=401)
    if user["role"] != "admin":
        raise HTTPException(status_code=403, detail="Administrator role required for document export")
    if not DOCUMENT_ID_PATTERN.fullmatch(document_id):
        raise HTTPException(status_code=404, detail="Document not found")
    try:
        record = db.export_record_for_session(document_id, user["id"], request.cookies.get("aegis_session"))
    except PermissionError as exc:
        current, _ = _auth(request)
        if not current:
            return _login_redirect() if download else JSONResponse({"detail": "Authentication required"}, status_code=401)
        raise HTTPException(status_code=403, detail="Administrator role required for document export") from exc
    except LookupError as exc:
        raise HTTPException(status_code=404, detail="Document not found") from exc
    if record is None:
        raise HTTPException(status_code=404, detail="Document not found")
    if not download:
        return record
    payload = json.dumps(record, indent=2, ensure_ascii=False) + "\n"
    return Response(
        payload, media_type="application/json",
        headers={"Content-Disposition": f'attachment; filename="{document_id}-decision-record.json"'},
    )


@app.get("/documents/{document_id}/export")
def export_document(request: Request, document_id: str):
    return _record_export_response(request, document_id, download=True)


@app.get("/api/documents/{document_id}")
def document_api(request: Request, document_id: str):
    return _record_export_response(request, document_id, download=False)


app.include_router(
    make_answers_router(
        auth=_auth,
        check_csrf=_check_csrf,
        context=_context,
        login_redirect=_login_redirect,
        is_eligible=_is_eligible,
        templates=TEMPLATES,
        get_settings=lambda: settings,
        review_queue_filters=_review_queue_filters,
        review_url=_review_url,
        queue_url=_queue_url,
    )
)

app.include_router(make_demo_reset_router(auth=_auth, check_csrf=_check_csrf, context=_context,
    templates=TEMPLATES, get_settings=lambda: settings, login_redirect=_login_redirect))
