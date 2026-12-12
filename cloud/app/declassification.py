"""Public-source scheduling and intake checks, never declassification authority.

Dates identify a review track and points that need authorized verification. A
training packet may stipulate an approval for an exercise; it never establishes
that a real agency or ISCAP approved an exemption.
"""
from __future__ import annotations

from collections.abc import Mapping
from datetime import date, datetime, timedelta
import re
from typing import Any


REVIEW_TYPES = {
    "AUTOMATIC", "SYSTEMATIC", "MANDATORY_DECLASSIFICATION_REVIEW", "FOIA",
    "SPECIALIST", "STATUS_VERIFICATION", "RELEASE",
}
PROCESS_LABELS = {
    "AUTOMATIC": "Automatic declassification review",
    "SYSTEMATIC": "Systematic declassification review",
    "MANDATORY_DECLASSIFICATION_REVIEW": "Mandatory declassification review (MDR)",
    "FOIA": "FOIA processing / classification consultation",
    "SPECIALIST": "Special-control review",
    "STATUS_VERIFICATION": "Classification-status verification",
    "RELEASE": "Separate access / release review",
}
STATUTORY_CONTROLS = {"RD", "FRD", "TFNI"}


def normalize_review_type(value: Any) -> str:
    key = re.sub(r"[^A-Z0-9]+", "_", str(value or "").upper()).strip("_")
    return {"AUTO": "AUTOMATIC", "AUTOMATIC_DECLASSIFICATION": "AUTOMATIC",
            "MDR": "MANDATORY_DECLASSIFICATION_REVIEW", "MANDATORY_REVIEW": "MANDATORY_DECLASSIFICATION_REVIEW",
            "SYSTEMATIC_DECLASSIFICATION_REVIEW": "SYSTEMATIC", "FREEDOM_OF_INFORMATION_ACT": "FOIA",
            "CLASSIFICATION_STATUS_VERIFICATION": "STATUS_VERIFICATION", "RELEASE_REVIEW": "RELEASE"}.get(key, key)


def strict_record_date(value: Any) -> date | None:
    """Do not silently turn a timestamp/year-only legacy value into a legal date."""
    if isinstance(value, datetime):
        return None
    if isinstance(value, date):
        return value
    if not isinstance(value, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:
        return None


def _today(as_of: date | datetime | str | None) -> date:
    if isinstance(as_of, datetime):
        return as_of.date()
    if isinstance(as_of, date):
        return as_of
    return date.fromisoformat(as_of) if as_of is not None else date.today()


def review_packet(document: Mapping[str, Any]) -> dict[str, Any]:
    value = document.get("review_packet", document.get("review_context", {}))
    return dict(value) if isinstance(value, Mapping) else {}


def record_origin_date(document: Mapping[str, Any]) -> date | None:
    """Use EO 3.3(a)'s explicit original-classification-date fallback only.

    A malformed source date needs correction, not replacement. A guide's issue
    date is never evidence of when this record was originally classified.
    """
    raw = document.get("document_date")
    if raw is not None and raw != "":
        return strict_record_date(raw)
    classification = str(document.get("classification", "")).upper().strip()
    if not (re.search(r"\b(?:CONFIDENTIAL|SECRET)\b", classification) or re.match(r"^TS(?:[/\s]|$)", classification)):
        return None
    return strict_record_date(document.get("original_classification_date") or review_packet(document).get("original_classification_date"))


def _anniversary(value: date, years: int) -> date:
    if value.year + years > 9999:
        return date.max
    try:
        return value.replace(year=value.year + years)
    except ValueError:
        # A tracking target only; the processing office verifies its legal clock.
        return value.replace(year=value.year + years, day=28)


def _milestone(value: date | None, years: int) -> date | None:
    if value is None or value.year + years > 9999:
        return None
    return date(value.year + years, 12, 31)


def _prior_full(document: Mapping[str, Any]) -> bool:
    value = document.get("prior_declassification", {})
    return isinstance(value, Mapping) and str(value.get("status", "")).upper() == "FULL"


def statutory_controls(document: Mapping[str, Any]) -> set[str]:
    packet = review_packet(document)
    raw = packet.get("statutory_control", "")
    values = [raw] if isinstance(raw, str) else raw if isinstance(raw, list) else []
    other = packet.get("special_controls", document.get("special_controls", []))
    values += [other] if isinstance(other, str) else other if isinstance(other, list) else []
    markings = document.get("markings", [])
    values += [markings] if isinstance(markings, str) else markings if isinstance(markings, list) else []
    values += [document.get("classification", "")]
    text = " | ".join(str(value).upper() for value in values)
    controls = set()
    if re.search(r"\bFRD\b|\bFORMERLY RESTRICTED DATA\b", text):
        controls.add("FRD")
    if re.search(r"\bTFNI\b|\bTRANSCLASSIFIED FOREIGN NUCLEAR INFORMATION\b", text):
        controls.add("TFNI")
    # Do not accidentally classify FORMERLY RESTRICTED DATA as a second RD tag.
    remainder = text.replace("FORMERLY RESTRICTED DATA", "")
    if re.search(r"\bRD\b|\bRESTRICTED DATA\b", remainder):
        controls.add("RD")
    signals = document.get("content_signals", [])
    if isinstance(signals, list):
        if "restricted_data" in signals or "potential_restricted_data" in signals:
            controls.add("RD")
        if "formerly_restricted_data" in signals:
            controls.add("FRD")
        if "transclassified_foreign_nuclear_information" in signals:
            controls.add("TFNI")
        if "potential_unmarked_rd_frd" in signals:
            controls.update({"RD", "FRD"})
    return controls


def eligible_for_review(document: Mapping[str, Any], as_of: date | datetime | str | None = None) -> bool:
    """Known review track and valid date; MDR/FOIA are not 25-year-only processes."""
    packet = review_packet(document)
    process = normalize_review_type(document.get("review_type") or packet.get("route", "AUTOMATIC"))
    if process not in REVIEW_TYPES:
        return False
    raw = document.get("document_date")
    origin = record_origin_date(document)
    if origin is None:
        reason = packet.get("intake_reason", "")
        return (process == "STATUS_VERIFICATION" and (raw is None or raw == "")
                and isinstance(reason, str) and bool(reason.strip()))
    return origin <= _today(as_of)


def work_admissible(document: Mapping[str, Any], as_of: date | datetime | str | None = None) -> bool:
    """Archived editions remain readable but must not be claimed/submitted anew."""
    packet = review_packet(document)
    archived = document.get("archived_training_edition") is True or packet.get("archived_training_edition") is True
    return not archived and eligible_for_review(document, as_of)


def _exception_state(document: Mapping[str, Any], today: date) -> dict[str, Any]:
    packet = review_packet(document)
    value = packet.get("exemption", {})
    entry = dict(value) if isinstance(value, Mapping) else {}
    category = str(entry.get("category", entry.get("code", "")) or "").upper().strip()
    next_date = strict_record_date(entry.get("next_review_date", entry.get("approved_until")))
    approved_on = strict_record_date(entry.get("approved_on", entry.get("guide_date")))
    raw_reference = entry.get("approval_reference", entry.get("guide_id", ""))
    reference = raw_reference.strip() if isinstance(raw_reference, str) else ""
    recorded = str(entry.get("status", "")).lower() in {"recorded", "approved", "stipulated"}
    verified = entry.get("verified") is True and entry.get("simulation") is not True
    simulated = entry.get("simulation") is True
    documented = recorded and bool(reference) and approved_on is not None and approved_on <= today and next_date is not None
    return {"category": category, "next_date": next_date, "approved_on": approved_on,
            "reference": reference, "documented": documented,
            "authority_verified": bool(documented and verified),
            "training_stipulation": bool(documented and simulated)}


def _exception_applicable(document: Mapping[str, Any], today: date, effective_25: date | None) -> bool:
    origin = record_origin_date(document)
    state = _exception_state(document, today)
    if not origin or not state["documented"] or not (state["authority_verified"] or state["training_stipulation"]):
        return False
    next_date = state["next_date"]
    if next_date <= today:
        return False
    code = state["category"]
    fifty, seventy_five = _milestone(origin, 50), _milestone(origin, 75)
    if not fifty or not seventy_five:
        return False
    if re.fullmatch(r"75X[1-9]", code):
        # A recorded 75-year approval may precede that milestone; it must not
        # masquerade as a general 25/50-year exception approved decades early.
        return _anniversary(seventy_five, -5) <= state["approved_on"] <= seventy_five
    if today >= seventy_five:
        return False
    if today >= fifty:
        return (bool(re.fullmatch(r"50X[1-9]|50X1-HUM|50X2-WMD", code))
                and state["approved_on"] <= fifty and next_date <= seventy_five)
    if re.fullmatch(r"25X[1-9]", code):
        return bool(effective_25) and state["approved_on"] <= effective_25 and next_date <= fifty
    if re.fullmatch(r"50X(?:1-HUM|2-WMD)", code):
        return state["approved_on"] <= fifty and next_date <= seventy_five
    # Additional 50-year information categories need a recorded approval in the
    # five-year proposal window rather than an invented early blanket extension.
    return (bool(re.fullmatch(r"50X[1-9]", code)) and _anniversary(fifty, -5) <= state["approved_on"] <= fifty
            and next_date <= seventy_five)


def _instruction_state(document: Mapping[str, Any], today: date) -> dict[str, Any]:
    raw = review_packet(document).get("original_classification_instruction", {})
    instruction = dict(raw) if isinstance(raw, Mapping) else {}
    raw_date = instruction.get("declassify_on_date")
    dated = strict_record_date(raw_date)
    raw_event = instruction.get("declassify_on_event")
    event = raw_event.strip() if isinstance(raw_event, str) else ""
    event_on = strict_record_date(instruction.get("event_occurred_on"))
    raw_evidence = instruction.get("event_evidence_reference", "")
    evidence = raw_evidence.strip() if isinstance(raw_evidence, str) else ""
    status = "NOT_RECORDED"
    if raw_date is not None and raw_date != "":
        status = "MATURED_DATE" if dated and dated <= today else "PENDING_DATE" if dated else "INVALID_DATE"
    elif event:
        status = ("MATURED_EVENT" if event_on and event_on <= today and evidence else
                  "EVENT_NOT_OCCURRED" if instruction.get("event_status") == "not_occurred" and evidence else "EVENT_UNVERIFIED")
    matured_on = dated if status == "MATURED_DATE" else event_on if status == "MATURED_EVENT" else None
    raw_extension = instruction.get("extension", {})
    extension = dict(raw_extension) if isinstance(raw_extension, Mapping) else {}
    extended = strict_record_date(extension.get("extended_until", extension.get("next_review_date")))
    approved = strict_record_date(extension.get("approved_on"))
    raw_reference = extension.get("approval_reference", "")
    reference = raw_reference.strip() if isinstance(raw_reference, str) else ""
    origin = record_origin_date(document)
    authority_recorded = extension.get("verified") is True and extension.get("simulation") is not True
    simulation = extension.get("simulation") is True
    valid_extension = bool(
        str(extension.get("status", "")).lower() in {"recorded", "approved", "stipulated"}
        and status in {"MATURED_DATE", "MATURED_EVENT", "PENDING_DATE", "EVENT_NOT_OCCURRED"}
        and origin and approved and extended and reference and (authority_recorded or simulation)
        and approved <= today and (matured_on is None or approved <= matured_on)
        and today < extended <= _anniversary(origin, 25)
    )
    return {"status": status, "date": dated.isoformat() if dated else None, "event": event or None,
            "event_occurred_on": event_on.isoformat() if event_on else None,
            "extension_applicable": valid_extension,
            "extension_training_stipulation": bool(valid_extension and simulation)}


def timeline_for(document: Mapping[str, Any], as_of: date | datetime | str | None = None) -> dict[str, Any]:
    today = _today(as_of)
    packet = review_packet(document)
    process = normalize_review_type(document.get("review_type") or packet.get("route", "AUTOMATIC"))
    origin = record_origin_date(document)
    fallback_used = origin is not None and (document.get("document_date") is None or document.get("document_date") == "")
    base25, fifty, seventy_five = (_milestone(origin, years) for years in (25, 50, 75))
    effective25 = base25
    warnings: list[str] = []
    if fallback_used:
        warnings.append("The source-origin date is missing. Milestones use the explicitly recorded original classification date under EO 13526 section 3.3(a); the responsible authority must confirm this fallback and its provenance.")
    file_block = packet.get("file_block", {})
    block = dict(file_block) if isinstance(file_block, Mapping) else {}
    end = strict_record_date(block.get("latest_record_date", block.get("end_date")))
    if block.get("integral") is True:
        if origin and end and origin <= end <= min(today, _anniversary(origin, 10)):
            effective25 = _milestone(end, 25)
            warnings.append("Integral-file-block timing is a recorded document assumption; verify the block boundary and applicable postponement before relying on it.")
        else:
            warnings.append("The recorded integral file block lacks a valid boundary within ten years; no file-block postponement has been inferred.")
    state = _exception_state(document, today)
    instruction = _instruction_state(document, today)
    applicable = _exception_applicable(document, today, effective25)
    target = strict_record_date(packet.get("target_date", packet.get("internal_due_date")))
    received = strict_record_date(packet.get("received", packet.get("received_date")))
    if received and received > today:
        received = None
        warnings.append("The recorded receipt date is in the future; no request clock has been inferred from it.")
    raw_clock = packet.get("request_clock", {})
    clock = dict(raw_clock) if isinstance(raw_clock, Mapping) else {}
    perfected = strict_record_date(clock.get("perfected_receipt_date"))
    if perfected and perfected > today:
        perfected = None
        warnings.append("The recorded perfected request receipt is in the future; it cannot establish a determination clock.")
    request_deadline = strict_record_date(clock.get("deadline"))
    if process == "MANDATORY_DECLASSIFICATION_REVIEW" and not request_deadline and perfected and perfected.year < 9999:
        request_deadline = _anniversary(perfected, 1)
    due, label, kind = target, "Internal processing target", "internal_target"
    status = "REVIEW_TRACKING"
    explanation = "The target organizes work; it is not a declassification or release decision."
    controls = statutory_controls(document)
    signals = document.get("content_signals", [])
    if isinstance(signals, list) and any(value in signals for value in ("potential_unmarked_rd_frd", "potential_restricted_data")):
        warnings.append("Possible unmarked nuclear information is a reviewer-applied screening signal, not a confirmed RD/FRD designation. Preserve handling and obtain authorized statutory screening before ordinary action.")
    classification = str(document.get("classification", "")).upper()
    nonclassified = classification in {"UNCLASSIFIED", "DECLASSIFIED", "CUI", "SBU"} or _prior_full(document)
    age_references_applicable = (not nonclassified and not controls and process != "RELEASE"
        and bool(re.search(r"\b(?:CONFIDENTIAL|SECRET)\b",classification) or re.match(r"^TS(?:[/\s]|$)",classification)))
    permanent = document.get("permanent_historical_value")
    if (permanent is False or type(permanent) is int and permanent == 0) and base25 and today >= base25 and not nonclassified and not controls:
        warnings.append("Nonpermanent records are outside the basic automatic population, but EO 13526 section 3.3(k) ties duration beyond 25 years to the records-schedule disposition/continued business retention. Verify that authority separately; this is not indefinite classification.")

    if controls:
        status, kind, label = "STATUTORY_SPECIALIST", "specialist_target", "Specialist coordination target"
        explanation = "RD, FRD and TFNI do not automatically declassify under Executive Order 13526. Use the authorized DOE / DOE-DoD process as applicable."
    elif process == "STATUS_VERIFICATION":
        status = "STATUS_VERIFICATION_REQUIRED"
        explanation = "Resolve the original classification instruction, dates and prior actions before selecting a classification disposition."
    elif process == "RELEASE" or nonclassified:
        status = "SEPARATE_RELEASE_REVIEW"
        explanation = "No new declassification follows merely from release processing; privacy, statutory and other access restrictions require their own review."
    elif process == "MANDATORY_DECLASSIFICATION_REVIEW":
        due, status = target or request_deadline, "MDR_REQUEST"
        label, kind = (("Internal MDR processing target", "internal_mdr_target") if target else
                       ("MDR determination tracking target — verify clock", "mdr_determination_target"))
        explanation = "MDR is request-driven and is not restricted to 25-year-old records. Verify a valid receipt date and the applicable agency/appeal procedures."
        if perfected:
            warnings.append("A one-year initial-determination clock is not a promise of release; agency inaction and appeal rights require separate tracking.")
        else:
            warnings.append("Perfected MDR request receipt is unverified. General packet receipt and acknowledgment do not establish the legal clock; no one-year deadline is derived from them.")
    elif process == "FOIA":
        due, status = target or request_deadline, "FOIA_REQUEST"
        label, kind = (("Internal FOIA processing target", "internal_foia_target") if target else
                       ("FOIA determination tracking target — verify clock", "foia_determination_target"))
        explanation = "FOIA generally has a 20-working-day determination clock, not a guaranteed production or declassification date."
        warnings.append("The processing office must verify proper receipt, holidays, tolling, consultation and any unusual-circumstances notice; this display does not adjudicate that clock.")
        if not perfected:
            warnings.append("Perfected FOIA receipt is unverified. An internal workload target, general packet receipt or acknowledgment is not a verified statutory determination deadline.")
    elif process == "SPECIALIST":
        status, kind, label = "SPECIALIST_COORDINATION", "specialist_target", "Specialist coordination target"
        explanation = "Use the appropriate special-control or equity authority; ordinary assignment does not delegate declassification authority."
    elif process in {"AUTOMATIC", "SYSTEMATIC"}:
        due, label, kind = effective25, "25-year automatic-declassification milestone", "automatic_milestone"
        if applicable:
            due = state["next_date"]
            label = "Recorded exemption date / event tracking"
            kind = "exemption_tracking"
            status = "RECORDED_EXCEPTION_REQUIRES_AUTHORITY_CHECK"
            explanation = "A specific exception is recorded. Verify its scope, approval and next date; a training stipulation is not an actual approved exemption."
        elif effective25 and today >= effective25:
            status = "AUTOMATIC_DEADLINE_AUTHORITY_CHECK"
            explanation = "The basic automatic date has passed. Identify any valid exemption or postponement; review backlog and a current-harm assertion do not themselves extend classification."
            warnings.append("Do not treat an unreviewed backlog as continuing classification or a 50/75-year blanket extension.")
        else:
            status = "UPCOMING_AUTOMATIC_REVIEW"
            explanation = "Review before the recorded automatic date. This is a scheduling milestone, not evidence that the record is already declassified."
        if process == "SYSTEMATIC":
            explanation += " Systematic review revisits permanently valuable information exempted from automatic declassification."
        permanent = document.get("permanent_historical_value")
        if permanent is not True and not (type(permanent) is int and permanent == 1):
            due, label, kind, status = target, "Records-schedule / review-track verification target", "scope_verification", "AUTOMATIC_SCOPE_UNVERIFIED"
            explanation = "Permanent historical value is unverified or not established. The age dates are reference milestones only; establish the records schedule and correct process before treating a 25-year date as operative."
            warnings.append("Permanent historical value must be established from the records schedule before relying on automatic-declassification rules.")
    else:
        status = "UNKNOWN_REVIEW_TRACK"
        warnings.append("The review process is not recognized; intake must identify the appropriate track.")
    if state["training_stipulation"]:
        warnings.append("TRAINING STIPULATION ONLY: the recorded approval reference is fictional and supplies no real declassification authority.")
    elif state["category"] and not state["authority_verified"]:
        warnings.append("An exemption code or guide reference alone is not proof of an applicable approved exemption.")
    if state["category"].startswith(("50X", "75X")):
        warnings.append("A later-age approval does not prove uninterrupted lawful protection: verify the earlier 25/50-year approval history and any original-instruction extension; no retroactive extension is inferred.")
    if instruction["status"] in {"MATURED_DATE", "MATURED_EVENT"} and not instruction["extension_applicable"]:
        warnings.append("The original declassification date/event has matured. An automatic-review exception does not itself extend an earlier instruction; obtain authorized status verification and a separately documented lawful instruction extension, if any.")
        if process in {"AUTOMATIC", "SYSTEMATIC"} and not controls:
            status = "ORIGINAL_INSTRUCTION_AUTHORITY_CHECK"
            explanation = "The original dated/event instruction has matured; verify status and any lawful instruction extension before a retention recommendation. The 25-year automatic schedule does not replace an earlier instruction."
            if instruction["date"]:
                due = date.fromisoformat(instruction["date"])
                label, kind = "Original declassification instruction — authority verification", "original_instruction_milestone"
    elif instruction["status"] == "EVENT_UNVERIFIED":
        warnings.append("The source has a declassification event whose occurrence is unverified. Resolve that event and its evidence; do not replace it with an assumed 25-year date.")
    elif instruction["status"] == "INVALID_DATE":
        warnings.append("The explicitly recorded original declassification date is malformed; verify the source instruction before relying on a classification duration.")
    elif instruction["status"] == "PENDING_DATE" and process in {"AUTOMATIC", "SYSTEMATIC"} and not controls:
        instruction_date = date.fromisoformat(instruction["date"])
        if due is None or instruction_date < due:
            due, label, kind = instruction_date, "Original declassification instruction date", "original_instruction_milestone"
    if instruction["extension_training_stipulation"]:
        warnings.append("TRAINING STIPULATION ONLY: the original-instruction extension is fictional and establishes no actual approval or status determination.")
    delay = packet.get("delay", {})
    if isinstance(delay, Mapping) and delay.get("status") not in {None, "", "none"}:
        warnings.append("A postponement/referral is recorded; verify its legal conditions, transmission/availability dates and applicable deadline separately.")
    if origin is None:
        warnings.append("A reliable record-origin date is unresolved; no age milestone has been inferred.")
    elif origin > today:
        warnings.append("The record date is in the future and is not admissible as an existing source record.")
    return {"review_type": process, "process_label": PROCESS_LABELS.get(process, "Unresolved review track"),
            "age_references_applicable":age_references_applicable,
            "record_date": origin.isoformat() if origin else None,
            "origin_basis": "original_classification_date" if fallback_used else "record_origin" if origin else "unresolved",
            "original_classification_date": origin.isoformat() if fallback_used else None,
            "age_years": today.year - origin.year - ((today.month, today.day) < (origin.month, origin.day)) if origin else None,
            "basic_25_date": base25.isoformat() if base25 else None,
            "effective_25_date": effective25.isoformat() if effective25 else None,
            "fifty_year_date": fifty.isoformat() if fifty else None,
            "seventy_five_year_date": seventy_five.isoformat() if seventy_five else None,
            "due_date": due.isoformat() if due else None, "due_label": label, "due_kind": kind,
            "status": status, "explanation": explanation, "warnings": warnings,
            "authority_verified": state["authority_verified"], "training_stipulation": state["training_stipulation"],
            "exception_applicable": applicable, "statutory_controls": sorted(controls),
            "original_instruction_date": instruction["date"], "original_instruction_event": instruction["event"],
            "original_instruction_status": instruction["status"],
            "instruction_extension_applicable": instruction["extension_applicable"],
            "request_perfected_receipt_date": perfected.isoformat() if perfected else None,
            "request_determination_date": request_deadline.isoformat() if request_deadline else None,
            "request_clock_verified": False,
            "target_basis": str(packet.get("target_basis", "")), "eligible": eligible_for_review(document, today)}


def assessment_block_reason(document: Mapping[str, Any], assessment: str,
                            as_of: date | datetime | str | None = None) -> str | None:
    """Keep initial recommendations within their recorded review/authority track."""
    if not work_admissible(document, as_of):
        return "This record is archived or its intake/date/track is unresolved; it cannot receive a new initial recommendation."
    process = normalize_review_type(document.get("review_type") or review_packet(document).get("route", "AUTOMATIC"))
    ordinary = {"declassify_without_redactions", "declassify_with_redactions", "retain_classification"}
    if statutory_controls(document) and assessment in ordinary:
        return "RD, FRD or TFNI requires the authorized statutory specialist process. Choose Specialist review or Insufficient information; an ordinary NSI recommendation cannot clear this control."
    if process == "SPECIALIST" and assessment in ordinary:
        return "This packet requires designated specialist/authority review of its source, annex, equity or other unresolved scope. Choose Specialist review or Insufficient information; this assignment does not itself establish a statutory or special-access control."
    nonclassified = str(document.get("classification", "")).upper() in {"UNCLASSIFIED", "DECLASSIFIED", "CUI", "SBU"} or _prior_full(document)
    if (process in {"RELEASE", "STATUS_VERIFICATION"} or nonclassified) and assessment in ordinary:
        return "This is release/status-verification work, not authority to classify or declassify again. Route the unresolved issue to the appropriate authority."
    classification = str(document.get("classification", "")).upper().strip()
    classified = bool(re.search(r"\b(?:CONFIDENTIAL|SECRET)\b", classification) or re.match(r"^TS(?:[/\s]|$)", classification))
    if not classified and assessment in ordinary:
        return "The classification level is unverified. Resolve the original markings and authority before recommending an ordinary classification disposition."
    permanent = document.get("permanent_historical_value")
    permanent_known = permanent is True or type(permanent) is int and permanent == 1
    if process in {"AUTOMATIC", "SYSTEMATIC"} and not permanent_known and assessment in ordinary:
        return "Permanent historical value or the review track is unresolved. Verify the records schedule and appropriate process before making a classification recommendation."
    if assessment == "retain_classification":
        instruction = _instruction_state(document, _today(as_of))
        if instruction["status"] in {"MATURED_DATE", "MATURED_EVENT", "EVENT_UNVERIFIED", "INVALID_DATE"} and not instruction["extension_applicable"]:
            return "The original declassification instruction has matured or its event/date is unresolved. A separately documented lawful instruction extension/status review is required; an automatic-review exemption or a 25-year date cannot override that instruction."
        timeline = timeline_for(document, as_of)
        if (permanent_known or process in {"AUTOMATIC", "SYSTEMATIC"}) and timeline["basic_25_date"] and _today(as_of) >= date.fromisoformat(timeline["effective_25_date"]) and not timeline["exception_applicable"]:
            return "The automatic milestone has passed without a documented applicable exception. Current harm or a guide code alone cannot extend classification; route for authority verification."
    return None
