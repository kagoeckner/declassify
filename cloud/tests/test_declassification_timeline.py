"""Public-authority scheduling boundaries and initial-review guardrails."""
from copy import deepcopy

import pytest

from app.declassification import (
    assessment_block_reason, eligible_for_review, statutory_controls,
    timeline_for, work_admissible,
)
from app.policy import evaluate_document

AS_OF = "2026-12-10"


@pytest.mark.parametrize("changes",[
    {"classification":"CUI"}, {"classification":"UNCLASSIFIED"},
    {"prior_declassification":{"status":"FULL"}}, {"review_type":"RELEASE"},
    {"markings":["SECRET","RD"]},
])
def test_nonclassification_release_and_statutory_tracks_have_no_ordinary_age_references(changes):
    value=record(**changes)
    assert timeline_for(value,AS_OF)["age_references_applicable"] is False
    assert evaluate_document(value,as_of=AS_OF).automatic_declassification_date is None


def record(**changes):
    value = {"id": "TIMELINE-SYNTHETIC", "document_date": "2001-12-20", "review_type": "AUTOMATIC",
             "classification": "SECRET", "original_classification": "SECRET", "markings": ["SECRET"],
             "permanent_historical_value": True, "prior_declassification": {"status": "NONE"},
             "review_packet": {"route": "AUTOMATIC", "received": "2026-09-01"}}
    value.update(changes)
    return value


def exception(code="25X1", until="2051-12-31", **changes):
    value = {"status": "recorded", "category": code, "approval_reference": "TRAINING STIPULATION ONLY, not an agency approval",
             "approved_on": "2025-01-15", "next_review_date": until, "verified": False, "simulation": True}
    value.update(changes)
    return value


def test_current_automatic_cohort_is_preparation_not_an_already_elapsed_anniversary():
    result = timeline_for(record(), AS_OF)
    assert result["age_years"] == 24
    assert eligible_for_review(record(), AS_OF)
    assert result["basic_25_date"] == "2026-12-31"
    assert result["fifty_year_date"] == "2051-12-31"
    assert result["seventy_five_year_date"] == "2076-12-31"
    assert result["status"] == "UPCOMING_AUTOMATIC_REVIEW"
    assert result["authority_verified"] is False and not result["exception_applicable"]
    policy = evaluate_document(record(), as_of=AS_OF)
    assert policy.age_screen_status == "ACTIVE_AUTOMATIC_REVIEW_COHORT"
    assert policy.recommendation != "NOT_YET_ELIGIBLE"


def test_future_automatic_year_does_not_prohibit_authorized_early_review():
    value = record(document_date="2018-02-14", equity_review_complete=True)
    policy = evaluate_document(value, as_of=AS_OF)
    assert policy.age_screen_status == "NOT_YET_DUE"
    assert policy.recommendation == "REVIEW_FOR_DECLASSIFICATION"
    assert any("early review may proceed" in finding.title for finding in policy.findings)


@pytest.mark.parametrize("process", ["MDR", "MANDATORY_DECLASSIFICATION_REVIEW", "FOIA", "SPECIALIST", "RELEASE", "STATUS_VERIFICATION"])
def test_request_and_special_tracks_are_not_restricted_to_25_year_old_records(process):
    value = record(document_date="2016-05-01", review_type=process)
    assert eligible_for_review(value, AS_OF)
    assert work_admissible(value, AS_OF)


def test_mdr_receipt_gets_calendar_year_tracking_not_a_25_year_wait_or_release_promise():
    value = record(document_date="2016-05-01", review_type="MDR",
                   review_packet={"received": "2026-08-01", "request_clock": {"perfected_receipt_date": "2026-08-31"}})
    result = timeline_for(value, AS_OF)
    assert result["review_type"] == "MANDATORY_DECLASSIFICATION_REVIEW"
    assert result["due_date"] == "2027-08-31"
    assert result["due_kind"] == "mdr_determination_target"
    assert "not a promise of release" in " ".join(result["warnings"])
    assert result["request_perfected_receipt_date"] == "2026-08-31"
    assert result["request_determination_date"] == "2027-08-31"
    assert result["request_clock_verified"] is False


def test_general_mdr_packet_receipt_and_acknowledgment_never_create_a_legal_clock():
    value = record(review_type="MDR", review_packet={"received": "2026-08-01",
                   "request_clock": {"acknowledged": "2026-08-05", "perfected_receipt_date": None}})
    result = timeline_for(value, AS_OF)
    assert result["due_date"] is result["request_determination_date"] is None
    assert "no one-year deadline is derived" in " ".join(result["warnings"])


@pytest.mark.parametrize("process,kind,label", [("MDR", "internal_mdr_target", "Internal MDR processing target"),
                                               ("FOIA", "internal_foia_target", "Internal FOIA processing target")])
def test_request_workload_target_is_not_labeled_a_statutory_determination_deadline(process, kind, label):
    value = record(review_type=process, review_packet={"received": "2026-12-02", "target_date": "2026-12-18",
                   "target_basis": "Internal training workload target; not a legal deadline.",
                   "request_clock": {"perfected_receipt_date": None, "deadline": None}})
    result = timeline_for(value, AS_OF)
    assert result["due_date"] == "2026-12-18"
    assert result["due_kind"] == kind and result["due_label"] == label
    assert result["request_determination_date"] is None and not result["request_clock_verified"]


def test_foia_uses_the_recorded_processing_target_and_warns_about_legal_clock_conditions():
    value = record(document_date="2016-05-01", review_type="FOIA",
                   review_packet={"received": "2026-12-01", "target_date": "2026-12-30"})
    result = timeline_for(value, AS_OF)
    assert result["due_date"] == "2026-12-30" and result["due_kind"] == "internal_foia_target"
    assert "20-working-day determination" in result["explanation"]
    assert "holidays, tolling" in " ".join(result["warnings"])
    value["review_packet"].pop("target_date")
    assert timeline_for(value, AS_OF)["due_date"] is None


def test_valid_integral_file_block_postpones_25_year_milestone_only():
    value = record(document_date="1999-06-01", review_packet={"file_block": {"id": "SIM-BLOCK", "integral": True, "latest_record_date": "2001-05-31"}})
    result = timeline_for(value, AS_OF)
    assert result["basic_25_date"] == "2024-12-31" and result["effective_25_date"] == "2026-12-31"
    assert result["due_date"] == "2026-12-31" and result["fifty_year_date"] == "2049-12-31"
    assert result["status"] == "UPCOMING_AUTOMATIC_REVIEW"


def test_policy_operative_automatic_date_matches_effective_block_timing_not_basic_reference():
    value = record(document_date="2001-06-01", equity_review_complete=True,
                   review_packet={"file_block": {"id": "SIM-BLOCK", "integral": True, "latest_record_date": "2002-05-31"}})
    timeline = timeline_for(value, AS_OF)
    policy = evaluate_document(value, as_of=AS_OF)
    assert timeline["basic_25_date"] == "2026-12-31"
    assert timeline["effective_25_date"] == policy.automatic_declassification_date == "2027-12-31"
    assert policy.age_screen_status == "NOT_YET_DUE"
    assert any("automatic date = 2027-12-31" in finding.evidence for finding in policy.findings)


@pytest.mark.parametrize("end", ["2010-06-02", "unknown", "1998-01-01"])
def test_invalid_or_overlong_file_block_cannot_invent_a_postponement(end):
    value = record(document_date="2000-06-01", review_packet={"file_block": {"integral": True, "latest_record_date": end}})
    result = timeline_for(value, AS_OF)
    assert result["effective_25_date"] == "2025-12-31"
    assert "no file-block postponement" in " ".join(result["warnings"])


@pytest.mark.parametrize("bad", ["2001", "2001-02-30", "2001-01-01T00:00:00", "2099-01-01", [], {}])
def test_invalid_legacy_or_future_dates_do_not_become_work_by_coercion(bad):
    assert not eligible_for_review(record(document_date=bad), AS_OF)


def test_missing_date_can_only_enter_an_explicit_documented_status_intake_track():
    assert not eligible_for_review(record(document_date=None), AS_OF)
    value = record(document_date=None, review_type="STATUS_VERIFICATION", review_packet={"intake_reason": "Missing original enclosure/date; verify before ordinary review."})
    assert eligible_for_review(value, AS_OF)
    assert timeline_for(value, AS_OF)["basic_25_date"] is None
    assert assessment_block_reason(value, "declassify_without_redactions", AS_OF)
    value["review_packet"].clear()
    assert not eligible_for_review(value, AS_OF)
    value["review_packet"]["intake_reason"] = []
    assert not eligible_for_review(value, AS_OF)


@pytest.mark.parametrize("location", ["record", "packet"])
def test_explicit_original_classification_date_fallback_sets_all_age_milestones(location):
    value = record(document_date=None)
    target = value if location == "record" else value["review_packet"]
    target["original_classification_date"] = "2001-04-02"
    result = timeline_for(value, AS_OF)
    assert eligible_for_review(value, AS_OF)
    assert result["origin_basis"] == "original_classification_date"
    assert result["original_classification_date"] == result["record_date"] == "2001-04-02"
    assert result["basic_25_date"] == "2026-12-31"
    assert result["fifty_year_date"] == "2051-12-31"
    assert result["seventy_five_year_date"] == "2076-12-31"
    assert "confirm this fallback" in " ".join(result["warnings"])
    assert evaluate_document(value, as_of=AS_OF).automatic_declassification_date == "2026-12-31"


@pytest.mark.parametrize("bad", ["2001", "invalid", "2001-02-30", []])
def test_malformed_origin_is_not_silently_replaced_by_original_classification_date(bad):
    value = record(document_date=bad, original_classification_date="2001-04-02")
    assert not eligible_for_review(value, AS_OF)
    assert timeline_for(value, AS_OF)["origin_basis"] == "unresolved"


def test_guide_publication_date_is_never_inferred_as_original_classification_date():
    value = record(document_date=None, review_packet={"original_classification_instruction": {"source_date": "2001-04-02"}})
    assert not eligible_for_review(value, AS_OF)
    assert timeline_for(value, AS_OF)["basic_25_date"] is None


@pytest.mark.parametrize("permanent", [None, False, "true"])
def test_unverified_automatic_scope_displays_age_references_without_an_operative_deadline(permanent):
    result = timeline_for(record(permanent_historical_value=permanent), AS_OF)
    assert result["basic_25_date"] == "2026-12-31"
    assert result["due_date"] is None
    assert result["due_kind"] == "scope_verification"
    assert result["status"] == "AUTOMATIC_SCOPE_UNVERIFIED"


def test_archived_training_edition_is_read_admissible_but_not_new_work():
    value = record(archived_training_edition=True)
    assert eligible_for_review(value, AS_OF) and not work_admissible(value, AS_OF)
    assert "archived" in assessment_block_reason(value, "human_review", AS_OF)


@pytest.mark.parametrize("control", ["RD", "FRD", "TFNI"])
@pytest.mark.parametrize("assessment", ["declassify_without_redactions", "declassify_with_redactions", "retain_classification"])
def test_statutory_controls_cannot_be_cleared_by_ordinary_nsi_recommendations(control, assessment):
    value = record(review_type="SPECIALIST", review_packet={"statutory_control": control})
    assert statutory_controls(value) == {control}
    assert "statutory specialist" in assessment_block_reason(value, assessment, AS_OF)
    assert assessment_block_reason(value, "specialist_review", AS_OF) is None
    assert assessment_block_reason(value, "human_review", AS_OF) is None
    assert evaluate_document(value, as_of=AS_OF).recommendation == "SPECIALIST_REVIEW"


def test_potential_unmarked_nuclear_signal_routes_without_claiming_a_definitive_tag():
    value = record(content_signals=["potential_unmarked_rd_frd"])
    assert statutory_controls(value) == {"RD", "FRD"}
    assert assessment_block_reason(value, "declassify_without_redactions", AS_OF)
    assert "not a confirmed RD/FRD designation" in " ".join(timeline_for(value, AS_OF)["warnings"])


@pytest.mark.parametrize("changes", [{"review_type": "SPECIALIST"}, {"classification": "UNKNOWN"},
                                    {"classification": "CUI"}, {"review_type": "RELEASE"},
                                    {"review_type": "STATUS_VERIFICATION"}])
def test_specialist_status_release_and_unverified_levels_cannot_be_regular_dispositions(changes):
    value = record(**changes)
    for assessment in ("declassify_without_redactions", "declassify_with_redactions", "retain_classification"):
        assert assessment_block_reason(value, assessment, AS_OF)
    assert assessment_block_reason(value, "human_review", AS_OF) is None


@pytest.mark.parametrize("number", range(91, 97))
def test_ordinary_source_accountability_specialist_reason_does_not_invent_a_special_control(number):
    import json
    from pathlib import Path

    profiles = json.loads((Path(__file__).resolve().parents[1] / "data/demo_documents/pdfs/upload_profiles.json").read_text())
    value = profiles[f"trn_v20261212_{number:03d}.pdf"]
    assert value["review_type"] == "SPECIALIST"
    assert value["classification"] in {"SECRET", "TOP SECRET"}
    assert statutory_controls(value) == set()
    reason = assessment_block_reason(value, "declassify_without_redactions", "2026-12-12")
    assert "specialist/authority review" in reason
    assert "source, annex, equity" in reason
    assert "does not itself establish a statutory or special-access control" in reason
    assert assessment_block_reason(value, "specialist_review", "2026-12-12") is None
    assert assessment_block_reason(value, "human_review", "2026-12-12") is None


def test_old_nonpermanent_mdr_is_not_falsely_subject_to_the_automatic_permanent_record_rule():
    value = record(document_date="1990-01-01", review_type="MDR", permanent_historical_value=False)
    assert assessment_block_reason(value, "retain_classification", AS_OF) is None
    value["review_type"] = "AUTOMATIC"
    assert "records schedule" in assessment_block_reason(value, "retain_classification", AS_OF)


def test_expired_permanent_record_needs_an_applicable_recorded_exception_not_a_harm_sentence():
    value = record(document_date="2000-01-01", retention_rationale="A current harm is asserted.", approved_guide_exemption="25X1")
    assert "milestone has passed" in assessment_block_reason(value, "retain_classification", AS_OF)
    assert not timeline_for(value, AS_OF)["exception_applicable"]
    value["review_packet"]["exemption"] = exception(until="2050-12-31")
    result = timeline_for(value, AS_OF)
    assert result["exception_applicable"] and result["due_date"] == "2050-12-31"
    assert result["training_stipulation"] and not result["authority_verified"]
    assert "TRAINING STIPULATION ONLY" in " ".join(result["warnings"])
    assert assessment_block_reason(value, "retain_classification", AS_OF) is None


@pytest.mark.parametrize("code,until", [("25X-FAKE", "2051-12-31"), ("25X1", "2099-12-31"),
                                       ("50X1-HUM", "2099-12-31"), ("50X9-HUM", "2076-12-31"),
                                       ("75X1", "2099-12-31")])
def test_pre25_exception_metadata_cannot_project_unknown_or_overlong_extensions(code, until):
    value = record(review_packet={"exemption": exception(code, until)})
    result = timeline_for(value, AS_OF)
    assert not result["exception_applicable"]
    assert result["due_date"] == "2026-12-31"


def test_50_year_boundary_requires_a_50_year_category_and_respects_the_75_year_ceiling():
    value = record(document_date="1976-01-01", review_type="SYSTEMATIC",
                   review_packet={"exemption": exception("25X1", "2051-12-31")})
    assert not timeline_for(value, "2027-01-01")["exception_applicable"]
    value["review_packet"]["exemption"] = exception("50X1-HUM", "2051-12-31")
    result = timeline_for(value, "2027-01-01")
    assert result["exception_applicable"] and result["due_date"] == "2051-12-31"
    value["review_packet"]["exemption"]["next_review_date"] = "2052-01-01"
    assert not timeline_for(value, "2027-01-01")["exception_applicable"]


def test_75_year_approval_is_specific_and_can_be_recorded_in_the_five_year_window():
    value = record(document_date="1951-01-01", review_type="SYSTEMATIC",
                   review_packet={"exemption": exception("50X1-HUM", "2026-12-31")})
    assert not timeline_for(value, "2027-01-01")["exception_applicable"]
    value["review_packet"]["exemption"] = exception("75X1", "2036-12-31")
    assert timeline_for(value, AS_OF)["exception_applicable"]
    assert not timeline_for(value, AS_OF)["authority_verified"]


@pytest.mark.parametrize("changes", [{"verified": "true", "simulation": False}, {"approval_reference": []},
                                    {"approved_on": "2027-01-01"}, {"next_review_date": "2026-12-10"},
                                    {"status": "proposed"}])
def test_nonboolean_unverified_or_incomplete_exemption_metadata_is_not_authority(changes):
    value = record(document_date="2000-01-01", review_packet={"exemption": exception(until="2050-12-31", **changes)})
    assert not timeline_for(value, AS_OF)["exception_applicable"]


@pytest.mark.parametrize("origin,code,approved,next_date", [
    ("2000-01-01", "25X1", "2026-01-01", "2050-12-31"),
    ("1970-01-01", "50X1-HUM", "2025-01-01", "2045-12-31"),
    ("1940-01-01", "75X1", "2025-01-01", "2035-12-31"),
])
def test_approval_after_its_age_milestone_does_not_create_a_retroactive_exception(origin, code, approved, next_date):
    value = record(document_date=origin, review_packet={"exemption": exception(code, next_date, approved_on=approved)})
    assert not timeline_for(value, AS_OF)["exception_applicable"]


def test_earlier_original_date_controls_retention_before_the_25_year_milestone():
    value = record(document_date="2015-05-20", review_type="FOIA", permanent_historical_value=False,
                   review_packet={"received": "2026-12-01", "target_date": "2026-12-30",
                                  "original_classification_instruction": {"declassify_on_date": "2025-05-20"}})
    result = timeline_for(value, AS_OF)
    assert result["basic_25_date"] == "2040-12-31"
    assert result["original_instruction_date"] == "2025-05-20"
    assert result["original_instruction_status"] == "MATURED_DATE"
    assert result["due_kind"] == "internal_foia_target" and result["due_date"] == "2026-12-30"
    assert "original declassification instruction" in assessment_block_reason(value, "retain_classification", AS_OF)
    assert evaluate_document(value, as_of=AS_OF).recommendation == "HUMAN_REVIEW_REQUIRED"
    value["review_packet"]["exemption"] = exception("25X1", "2040-12-31", approved_on="2024-01-01")
    assert timeline_for(value, AS_OF)["exception_applicable"]
    assert assessment_block_reason(value, "retain_classification", AS_OF), "An automatic exception cannot override an earlier dated instruction."


@pytest.mark.parametrize("changes,allowed", [({}, True), ({"approved_on": "2026-01-01"}, False),
                                          ({"extended_until": "2041-01-01"}, False), ({"verified": "true", "simulation": False}, False)])
def test_original_instruction_extension_is_separate_explicit_and_chronologically_bounded(changes, allowed):
    extension = {"status": "stipulated", "approved_on": "2024-01-01", "extended_until": "2030-05-20",
                 "approval_reference": "TRAINING ONLY — fictional instruction extension", "simulation": True, "verified": False}
    extension.update(changes)
    value = record(document_date="2015-05-20", review_type="MDR", permanent_historical_value=False,
                   review_packet={"original_classification_instruction": {"declassify_on_date": "2025-05-20", "extension": extension}})
    result = timeline_for(value, AS_OF)
    assert result["instruction_extension_applicable"] is allowed
    assert (assessment_block_reason(value, "retain_classification", AS_OF) is None) is allowed
    if allowed:
        assert "original-instruction extension is fictional" in " ".join(result["warnings"])


def test_pending_original_date_is_displayed_without_being_replaced_by_later_automatic_timing():
    value = record(document_date="2018-02-14", review_packet={"original_classification_instruction": {"declassify_on_date": "2028-02-14"}})
    result = timeline_for(value, AS_OF)
    assert result["basic_25_date"] == "2043-12-31"
    assert result["due_date"] == "2028-02-14" and result["due_kind"] == "original_instruction_milestone"
    assert result["original_instruction_status"] == "PENDING_DATE"


def test_event_instruction_requires_explicit_occurrence_evidence_not_a_guessed_25_year_date():
    instruction = {"declassify_on_event": "End of named training operation"}
    value = record(document_date="2018-02-14", review_type="MDR", review_packet={"original_classification_instruction": instruction})
    assert timeline_for(value, AS_OF)["original_instruction_status"] == "EVENT_UNVERIFIED"
    assert assessment_block_reason(value, "retain_classification", AS_OF)
    instruction.update(event_status="not_occurred", event_evidence_reference="TRAINING ONLY: exercise controller status, December 2026")
    assert timeline_for(value, AS_OF)["original_instruction_status"] == "EVENT_NOT_OCCURRED"
    assert assessment_block_reason(value, "retain_classification", AS_OF) is None
    instruction.update(event_occurred_on="2025-06-01")
    assert timeline_for(value, AS_OF)["original_instruction_status"] == "MATURED_EVENT"
    assert assessment_block_reason(value, "retain_classification", AS_OF)


@pytest.mark.parametrize("process, expected", [("SPECIALIST", "SPECIALIST_REVIEW"),
                                             ("STATUS_VERIFICATION", "HUMAN_REVIEW_REQUIRED"),
                                             ("RELEASE", "HUMAN_REVIEW_REQUIRED")])
def test_policy_result_respects_new_intake_tracks_and_carries_timeline(process, expected):
    result = evaluate_document(record(review_type=process), as_of=AS_OF)
    assert result.recommendation == expected
    assert result.to_dict()["review_timeline"]["review_type"] == process


def test_helper_has_no_input_mutations_and_policy_preserves_explicit_source_metadata():
    value = record(review_packet={"exemption": exception()})
    before = deepcopy(value)
    first = timeline_for(value, AS_OF)
    assert timeline_for(value, AS_OF) == first
    assert value == before
