"""Load source-bound, precomputed ChatGPT reviews without making model calls.

The review text is authored by a model during the recorded ChatGPT session. This
module checks its shape, document binding, quotations and permitted review track;
it never creates a suggested disposition or substitutes rules for an AI review.
"""
from __future__ import annotations

from collections.abc import Mapping
from copy import deepcopy
from datetime import datetime
from functools import lru_cache
from hashlib import sha256
import json
from pathlib import Path
import re
from typing import Any
from urllib.parse import urlsplit

from .declassification import assessment_block_reason


DEFAULT_REVIEW_PATH = Path(__file__).resolve().parents[1] / "data/ai_disposition_reviews.json"
METHOD = "ChatGPT-session source review"
LABELS = {
    "declassify_without_redactions": "Declassify without redactions",
    "declassify_with_redactions": "Declassify with redactions",
    "retain_classification": "Retain classification",
    "specialist_review": "Specialist review",
    "human_review": "Human review required",
}
INPUT_FIELDS = (
    "id", "document_date", "original_classification_date", "classification",
    "original_classification", "originating_agency", "reviewing_agency",
    "equity_agencies", "equities", "markings", "permanent_historical_value",
    "review_type", "prior_declassification", "content_signals", "release_review",
    "state_equity", "equity_review_complete", "other_agency_record", "referral_required",
    "approved_guide_exemption", "retention_recommended", "retention_rationale",
    "classification_basis", "record_category", "review_due_date", "review_window_years",
    "active_review_cohort", "synthetic", "corpus_edition", "review_packet",
)
BOOLEAN_FIELDS = {
    "permanent_historical_value", "state_equity", "equity_review_complete",
    "other_agency_record", "referral_required", "retention_recommended",
    "active_review_cohort", "synthetic",
}
AUTHORITY_HOSTS = {
    "www.archives.gov", "archives.gov", "www.dni.gov", "dni.gov", "archive.dni.gov",
    "www.ecfr.gov", "www.govinfo.gov", "www.esd.whs.mil", "www.justice.gov",
    "www.foia.gov", "www.cia.gov", "www.nsa.gov", "www.dia.mil", "www.nga.mil",
}


class ReviewValidationError(ValueError):
    pass


def _body(document: Mapping[str, Any]) -> str:
    value = document.get("body", document.get("text", ""))
    if not isinstance(value, str):
        raise ReviewValidationError("The source text is unavailable.")
    return value


def review_input(document: Mapping[str, Any]) -> dict[str, Any]:
    """Stable decision metadata, excluding assignments, accounts and work status.

    The authoring coordinator uses this same mechanical binding after the actual
    model review. SQLite's exact 0/1 encodings normalize to the source booleans.
    """
    result = {key: document.get(key) for key in INPUT_FIELDS}
    for key in BOOLEAN_FIELDS:
        if type(result[key]) is int and result[key] in (0, 1):
            result[key] = bool(result[key])
    result["body_sha256"] = sha256(_body(document).encode("utf-8")).hexdigest()
    return result


def review_input_sha256(document: Mapping[str, Any]) -> str:
    payload = json.dumps(review_input(document), sort_keys=True, ensure_ascii=False,
                         separators=(",", ":"), allow_nan=False)
    return sha256(payload.encode("utf-8")).hexdigest()


def _text(value: Any, maximum: int, name: str) -> str:
    if not isinstance(value, str) or not value.strip() or len(value) > maximum or "\x00" in value:
        raise ReviewValidationError(f"The recorded {name} is invalid.")
    return value


def _timestamp(value: Any) -> str:
    value = _text(value, 50, "review timestamp")
    try:
        moment = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        raise ReviewValidationError("The recorded review timestamp is invalid.") from None
    if moment.tzinfo is None:
        raise ReviewValidationError("The recorded review timestamp has no timezone.")
    return value


def _hash(value: Any) -> str:
    if not isinstance(value, str) or not re.fullmatch(r"[0-9a-f]{64}", value):
        raise ReviewValidationError("The recorded source fingerprint is invalid.")
    return value


def _official_url(value: Any) -> str:
    value = _text(value,1500,"authority URL")
    parsed = urlsplit(value)
    if (parsed.scheme != "https" or parsed.hostname not in AUTHORITY_HOSTS
            or parsed.username or parsed.password or parsed.port not in (None,443)):
        raise ReviewValidationError("The recorded public-authority URL is invalid.")
    return value


def _quote(value: Any, body: str, *, redaction: bool = False,
           page_ranges: Any = None) -> dict[str, Any]:
    if not isinstance(value, Mapping):
        raise ReviewValidationError("A source quotation is invalid.")
    start, end = value.get("start"), value.get("end")
    quote = _text(value.get("quote"), 6000, "source quotation")
    page = value.get("source_page")
    if (type(start) is not int or type(end) is not int or not 0 <= start < end <= len(body)
            or body[start:end] != quote or type(page) is not int or not 1 <= page <= 1000):
        raise ReviewValidationError("A quoted passage no longer matches the source text.")
    result = {"start":start, "end":end, "quote":quote, "source_page":page}
    role = value.get("source_role")
    if role is not None and role not in {"historical_source","review_packet"}:
        raise ReviewValidationError("A source quotation has an invalid document role.")
    if page_ranges is not None:
        if not isinstance(page_ranges,list):
            raise ReviewValidationError("The recorded source page boundaries are invalid.")
        matches = [item for item in page_ranges if isinstance(item,dict) and item.get("page")==page
                   and type(item.get("start")) is int and type(item.get("end")) is int
                   and 0 <= item["start"] <= start < end <= item["end"] <= len(body)
                   and item.get("source_role") in {"historical_source","review_packet"}]
        if len(matches) != 1 or role is not None and role != matches[0]["source_role"]:
            raise ReviewValidationError("A source quotation does not match its recorded document page and role.")
        role = matches[0]["source_role"]
    if role is not None:
        result["source_role"] = role
    if redaction:
        if role == "review_packet":
            raise ReviewValidationError("A redaction candidate points to review notes rather than the historical source.")
        result["reason"] = _text(value.get("reason"), 1200, "redaction reason")
    return result


@lru_cache(maxsize=4)
def _bundle(path: str, mtime_ns: int, size: int) -> tuple[dict[str, Any], str]:
    source = Path(path)
    if source.is_symlink() or not 0 < size <= 5_000_000:
        raise ReviewValidationError("The recorded AI review collection is unavailable.")
    raw = source.read_bytes()
    if len(raw) != size:
        raise ReviewValidationError("The recorded AI review collection changed while reading.")
    value = json.loads(raw)
    if not isinstance(value, dict) or value.get("schema_version") != 1:
        raise ReviewValidationError("The recorded AI review format is unsupported.")
    _text(value.get("batch_id"), 160, "review batch")
    _timestamp(value.get("generated_at_utc"))
    producer = value.get("producer")
    if (not isinstance(producer, dict) or producer.get("service") != "ChatGPT"
            or producer.get("method") != METHOD or producer.get("api_request_id") is not None):
        raise ReviewValidationError("The recorded ChatGPT review provenance is invalid.")
    _text(producer.get("model_label"), 200, "model label")
    reviews = value.get("reviews")
    authorities = value.get("authorities")
    if not isinstance(reviews, list) or len(reviews) > 1000 or not isinstance(authorities, list):
        raise ReviewValidationError("The recorded AI review collection is invalid.")
    identifiers = [item.get("document_id") for item in reviews if isinstance(item, dict)]
    if (len(identifiers) != len(reviews) or any(not isinstance(item, str) or not item for item in identifiers)
            or len(set(identifiers)) != len(identifiers)):
        raise ReviewValidationError("The recorded AI review identifiers are invalid.")
    return value, sha256(raw).hexdigest()


def unavailable(reason: str) -> dict[str, Any]:
    return {"status":"unavailable", "reason":reason, "label":"AI review unavailable",
            "method":METHOD, "model_label":None, "reviewed_at_utc":None,
            "suggested_disposition":None, "rationale":None, "record_evidence":[],
            "authority_references":[], "required_checks":[], "redaction_candidates":[],
            "validation_warnings":[reason], "batch_id":None, "bundle_sha256":None}


def _validate_review(document: Mapping[str, Any], review: dict[str, Any],
                     bundle: dict[str, Any], fingerprint: str) -> dict[str, Any]:
    body = _body(document)
    if _hash(review.get("body_sha256")) != sha256(body.encode("utf-8")).hexdigest():
        raise ReviewValidationError("The document text changed after this AI review; a new model review is required.")
    if _hash(review.get("input_sha256")) != review_input_sha256(document):
        raise ReviewValidationError("The decision metadata changed after this AI review; a new model review is required.")
    action = review.get("suggested_disposition")
    if action not in LABELS:
        raise ReviewValidationError("The recorded AI suggestion is not a supported review disposition.")
    restriction = assessment_block_reason(document, action)
    if restriction:
        raise ReviewValidationError("The AI suggestion conflicts with the recorded review track: " + restriction)
    evidence = review.get("record_evidence")
    redactions = review.get("redaction_candidates", [])
    checks = review.get("required_checks")
    references = review.get("authority_references")
    if (not isinstance(evidence, list) or not 1 <= len(evidence) <= 30
            or not isinstance(redactions, list) or len(redactions) > 30
            or not isinstance(checks, list) or not 1 <= len(checks) <= 30
            or not isinstance(references, list) or not 1 <= len(references) <= 30):
        raise ReviewValidationError("The AI review lacks its required source evidence, authority references or review checks.")
    packet = document.get("review_packet",{})
    page_ranges = packet.get("source_page_ranges") if isinstance(packet,Mapping) else None
    evidence = [_quote(item, body, page_ranges=page_ranges) for item in evidence]
    redactions = sorted((_quote(item, body, redaction=True, page_ranges=page_ranges) for item in redactions), key=lambda item:item["start"])
    if any(right["start"] < left["end"] for left, right in zip(redactions, redactions[1:])):
        raise ReviewValidationError("The AI redaction candidates overlap.")
    if action == "declassify_with_redactions" and not redactions:
        raise ReviewValidationError("The AI redaction suggestion has no source-bound candidate passages.")
    if action != "declassify_with_redactions" and redactions:
        raise ReviewValidationError("The AI candidate passages do not match its suggested disposition.")
    authority_map = {}
    for item in bundle["authorities"]:
        if not isinstance(item, dict):
            raise ReviewValidationError("The recorded public-authority catalogue is invalid.")
        identifier = _text(item.get("id"), 100, "authority identifier")
        url = _official_url(item.get("url"))
        if identifier in authority_map:
            raise ReviewValidationError("The recorded public-authority URL is invalid.")
        authority_map[identifier] = {"title":_text(item.get("title"), 500, "authority title"), "url":url}
    resolved = []
    for item in references:
        if not isinstance(item, dict) or item.get("authority_id") not in authority_map:
            raise ReviewValidationError("An AI authority reference is missing from the reviewed catalogue.")
        resolved.append({**authority_map[item["authority_id"]], "authority_id":item["authority_id"],
                         "section":_text(item.get("section"), 300, "authority section"),
                         "application":_text(item.get("application"), 2000, "authority application")})
    return {"status":"available", "reason":None, "label":LABELS[action],
            "suggested_disposition":action, "rationale":_text(review.get("rationale"), 12000, "AI rationale"),
            "method":bundle["producer"]["method"], "model_label":bundle["producer"]["model_label"],
            "reviewed_at_utc":_timestamp(review.get("reviewed_at_utc")), "record_evidence":evidence,
            "authority_references":resolved, "required_checks":[_text(item,2000,"review check") for item in checks],
            "redaction_candidates":redactions, "validation_warnings":[], "batch_id":bundle["batch_id"],
            "bundle_sha256":fingerprint, "body_sha256":review["body_sha256"], "input_sha256":review["input_sha256"]}


def load_review(document: Mapping[str, Any], *, path: Path | None = None) -> dict[str, Any]:
    """Return a checked authored review or an explicit unavailable state."""
    source = Path(path or DEFAULT_REVIEW_PATH)
    try:
        details = source.stat()
        collection, fingerprint = _bundle(str(source),details.st_mtime_ns,details.st_size)
        review = next((item for item in collection["reviews"] if item["document_id"] == document.get("id")),None)
        if review is None:
            return unavailable("No ChatGPT-authored disposition review is recorded for this document.")
        return _validate_review(document,deepcopy(review),collection,fingerprint)
    except FileNotFoundError:
        return unavailable("No ChatGPT-authored disposition review collection is installed.")
    except (OSError, ValueError, TypeError, KeyError, OverflowError) as error:
        reason = str(error) if isinstance(error,ReviewValidationError) else "The recorded AI review could not be validated."
        return unavailable(reason)


def validate_saved_review(document: Mapping[str, Any], value: Any) -> dict[str, Any]:
    """Keep frozen model text while refusing to bind it to changed source facts."""
    if not isinstance(value,dict) or value.get("status") != "available":
        return unavailable(value.get("reason") if isinstance(value,dict) and isinstance(value.get("reason"),str)
                           else "No ChatGPT-authored disposition review was recorded with this advisory.")
    try:
        if (_hash(value.get("body_sha256")) != sha256(_body(document).encode("utf-8")).hexdigest()
                or _hash(value.get("input_sha256")) != review_input_sha256(document)):
            raise ReviewValidationError("This recorded AI review belongs to an earlier source or metadata version.")
        # Archived records keep their prior authored suggestion as historical text;
        # no new action is enabled by rendering that frozen snapshot.
        packet = document.get("review_packet",{})
        page_ranges = packet.get("source_page_ranges") if isinstance(packet,Mapping) else None
        if value.get("suggested_disposition") not in LABELS or value.get("method") != METHOD:
            raise ReviewValidationError("The recorded AI review provenance is invalid.")
        _hash(value.get("bundle_sha256")); _text(value.get("batch_id"),160,"review batch")
        _timestamp(value.get("reviewed_at_utc")); _text(value.get("model_label"),200,"model label")
        _text(value.get("rationale"),12000,"AI rationale")
        if not isinstance(value.get("record_evidence"),list) or not 1 <= len(value["record_evidence"]) <= 30:
            raise ReviewValidationError("The recorded AI evidence is unavailable.")
        for item in value.get("record_evidence",[]): _quote(item,_body(document),page_ranges=page_ranges)
        references = value.get("authority_references")
        checks = value.get("required_checks")
        if not isinstance(references,list) or not 1 <= len(references) <= 30 or not isinstance(checks,list) or not 1 <= len(checks) <= 30:
            raise ReviewValidationError("The recorded AI authority or checks are unavailable.")
        for item in references:
            if not isinstance(item,dict): raise ReviewValidationError("The recorded AI authority is unavailable.")
            _official_url(item.get("url")); _text(item.get("title"),500,"authority title")
            _text(item.get("section"),300,"authority section"); _text(item.get("application"),2000,"authority application")
        for item in checks: _text(item,2000,"review check")
        redactions = value.get("redaction_candidates",[])
        if not isinstance(redactions,list) or len(redactions) > 30:
            raise ReviewValidationError("The recorded AI candidate passages are invalid.")
        for item in redactions: _quote(item,_body(document),page_ranges=page_ranges,redaction=True)
        return deepcopy(value)
    except (ValueError,TypeError,KeyError):
        return unavailable("This recorded AI review could not be matched to the document version.")
