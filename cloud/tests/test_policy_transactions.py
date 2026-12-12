from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from threading import Barrier
from types import SimpleNamespace

import pytest

from app import db


RATIONALE = "This is a specific synthetic rationale for a classroom policy recommendation."


@pytest.fixture
def policy_case(tmp_path):
    path = tmp_path / "policy.db"
    db.init_database(path)
    admin = db.create_admin("owner", "synthetic-admin-password", path=path)
    analyst = db.create_regular_user(admin["id"], "analyst-one", "synthetic-analyst-password", path=path)
    other = db.create_regular_user(admin["id"], "analyst-two", "synthetic-analyst-password", path=path)
    supervisor = db.create_regular_user(admin["id"], "reviewer", "synthetic-reviewer-password", path=path)
    with db.connection(path) as conn:
        conn.execute("UPDATE users SET role = 'supervisor' WHERE id = ?", (supervisor["id"],))
    tokens = {user["id"]: db.create_session(user["id"], path)[0] for user in (admin, analyst, other, supervisor)}
    db.insert_document({"id": "CASE", "body": "Synthetic text for span validation.",
                        "document_date": f"{datetime.now(UTC).year - 25}-01-01", "classification": "SECRET",
                        "permanent_historical_value": True}, path=path)
    db.save_recommendation("CASE", {"findings": [{"finding_id": "F-1"}, {"rule_id": "F-2"}, {"id": "F-3"}, {"title": "Fourth finding"}]}, path=path)
    db.assign_document("CASE", analyst["id"], admin["id"], tokens[admin["id"]], path=path)
    return SimpleNamespace(path=path, admin=admin, analyst=analyst, other=other, supervisor=supervisor, tokens=tokens)


def submit(case, user=None, **overrides):
    user = user or case.analyst
    fields = {"assessment": "declassify_without_redactions", "rationale": RATIONALE,
              "action": "declassify_candidate", "redactions": [], "finding_ids": [],
              "recommendation_was_hidden": False, **overrides}
    return db.submit_policy_assessment("CASE", user["id"], case.tokens[user["id"]], **fields, path=case.path)


def assert_unsubmitted(case):
    assert db.get_latest_assessment("CASE", case.path) is None
    assert db.get_latest_decision("CASE", case.path) is None
    assert db.get_document("CASE", case.path)["status"] == "new"


def test_atomic_submission_records_both_states_and_ignores_client_hidden_flag(policy_case):
    case = policy_case
    decision_id = submit(case)
    assert db.get_assessment("CASE", case.analyst["id"], case.path)
    assert db.get_latest_decision("CASE", case.path)["id"] == decision_id
    assert db.get_document("CASE", case.path)["status"] == "awaiting_reviewer"
    audit = next(item for item in db.list_audit_events(path=case.path) if item["event_type"] == "ANALYST_INITIAL_RECOMMENDATION_SUBMITTED")
    assert audit["details"]["recommendation_was_hidden"] is True
    assert audit["details"]["hidden_status_scope"] == "since_tracking_started"
    assert db.verify_audit_chain(case.path)["valid"]


def test_failure_after_assessment_rolls_back_state_and_audit_together(policy_case, monkeypatch):
    case = policy_case
    before = db.verify_audit_chain(case.path)

    def fail_decision(*args, **kwargs):
        raise ValueError("Synthetic second-write failure")

    monkeypatch.setattr(db, "save_decision", fail_decision)
    with pytest.raises(ValueError, match="second-write"):
        submit(case)
    assert_unsubmitted(case)
    assert db.verify_audit_chain(case.path) == before
    assert db.get_document("CASE", case.path)["assigned_to"] == case.analyst["id"]


def test_concurrent_initial_submissions_have_one_complete_winner(policy_case):
    case = policy_case
    ready = Barrier(2)

    def send(_):
        ready.wait(timeout=10)
        try:
            return submit(case)
        except ValueError as error:
            return error

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(send, range(2)))
    assert sum(type(result) is int for result in results) == 1
    assert sum(isinstance(result, ValueError) for result in results) == 1
    with db.connection(case.path) as conn:
        assert conn.execute("SELECT COUNT(*) FROM assessments").fetchone()[0] == 1
        assert conn.execute("SELECT COUNT(*) FROM decisions").fetchone()[0] == 1
    assert db.verify_audit_chain(case.path)["valid"]


@pytest.mark.parametrize("revocation", ["logout", "delete", "reassign", "expiry"])
def test_cached_authentication_cannot_authorize_a_revoked_policy_write(policy_case, revocation):
    case = policy_case
    token = case.tokens[case.analyst["id"]]
    cached, _ = db.get_session_user(token, case.path)
    assert cached["id"] == case.analyst["id"]
    if revocation == "logout":
        db.delete_session(token, case.path)
    elif revocation == "delete":
        db.deactivate_regular_user(case.admin["id"], case.analyst["id"], path=case.path)
    elif revocation == "reassign":
        db.assign_document("CASE", case.other["id"], case.admin["id"], case.tokens[case.admin["id"]], path=case.path)
    else:
        with db.connection(case.path) as conn:
            conn.execute("UPDATE sessions SET expires_at = '2000-01-01T00:00:00+00:00' WHERE user_id = ?", (case.analyst["id"],))
    before = db.verify_audit_chain(case.path)
    with pytest.raises(LookupError if revocation == "reassign" else PermissionError):
        submit(case)
    assert_unsubmitted(case)
    assert db.verify_audit_chain(case.path) == before


@pytest.mark.parametrize("overrides", [
    {"finding_ids": ["NONEXISTENT"]}, {"finding_ids": ["F-1", "F-1"]},
    {"redactions": [{"start": 0, "end": 9999}]}, {"redactions": [{"start": True, "end": 3}]},
    {"redactions": [{"start": -1, "end": 3}]},
    {"redactions": [{"start": 0, "end": 5}, {"start": 4, "end": 7}]},
    {"redactions": [{"start": 0, "end": 3, "reason": ""}]},
    {"redactions": [{"start": 0, "end": 3, "reason": "x" * 301}]},
])
def test_evidence_and_span_validation_is_inside_the_atomic_write(policy_case, overrides):
    case = policy_case
    before = db.verify_audit_chain(case.path)
    with pytest.raises(ValueError):
        submit(case, assessment="declassify_with_redactions", action="redact_then_release_candidate", **overrides)
    assert_unsubmitted(case)
    assert db.verify_audit_chain(case.path) == before


def test_finding_validation_uses_current_stored_recommendation(policy_case):
    case = policy_case
    # This was valid in the earlier page, but the stored recommendation changed.
    db.save_recommendation("CASE", {"findings": [{"finding_id": "NEW-FINDING"}]}, path=case.path)
    with pytest.raises(ValueError, match="available"):
        submit(case, assessment="declassify_with_redactions", action="redact_then_release_candidate", finding_ids=["F-1"])
    assert_unsubmitted(case)


def test_supported_finding_id_aliases_are_accepted(policy_case):
    case = policy_case
    submit(case, assessment="declassify_with_redactions", action="redact_then_release_candidate", finding_ids=["F-1", "F-2", "F-3", "4"])
    assert db.get_latest_decision("CASE", case.path)["finding_ids"] == ["F-1", "F-2", "F-3", "4"]


def test_empty_redaction_and_mismatched_assessment_are_rejected(policy_case):
    case = policy_case
    with pytest.raises(ValueError, match="at least one"):
        submit(case, assessment="declassify_with_redactions", action="redact_then_release_candidate")
    with pytest.raises(ValueError, match="do not match"):
        submit(case, assessment="retain_classification", action="declassify_candidate")
    assert_unsubmitted(case)


def test_without_redactions_cannot_atomically_save_candidate_spans(policy_case):
    case = policy_case
    before = db.verify_audit_chain(case.path)
    with pytest.raises(ValueError, match="candidate blackouts"):
        submit(case, redactions=[{"start": 0, "end": 9, "reason": "This candidate requires a compatible disposition."}])
    assert_unsubmitted(case)
    assert db.get_document("CASE", case.path)["assigned_to"] == case.analyst["id"]
    assert db.verify_audit_chain(case.path) == before


def test_server_presentation_tracking_overrides_claim_of_hidden_support(policy_case):
    case = policy_case
    token = case.tokens[case.analyst["id"]]
    db.record_recommendation_view("CASE", case.analyst["id"], token, path=case.path)
    db.record_recommendation_view("CASE", case.analyst["id"], token, path=case.path)
    submit(case, recommendation_was_hidden=True)
    events = db.list_audit_events(path=case.path)
    assert len([event for event in events if event["event_type"] == "RECOMMENDATION_PRESENTED"]) == 1
    assessment = next(event for event in events if event["event_type"] == "ANALYST_INITIAL_RECOMMENDATION_SUBMITTED")
    assert assessment["details"]["recommendation_was_hidden"] is False


def test_legacy_record_without_presentation_history_is_not_claimed_blind(policy_case):
    case = policy_case
    with db.connection(case.path) as conn:
        conn.execute("DROP TABLE recommendation_tracking_baseline")
    db.init_database(case.path)
    submit(case)
    event = next(event for event in db.list_audit_events(path=case.path) if event["event_type"] == "ANALYST_INITIAL_RECOMMENDATION_SUBMITTED")
    assert event["details"]["recommendation_was_hidden"] is None
    assert event["details"]["hidden_status_scope"] == "historical_exposure_unknown"


@pytest.mark.parametrize("role", ["admin", "supervisor"])
def test_trusted_initial_work_does_not_overwrite_analyst_assignment(policy_case, role):
    case = policy_case
    actor = getattr(case, role)
    submit(case, user=actor)
    assert db.get_document("CASE", case.path)["assigned_to"] == case.analyst["id"]


def test_supervisor_rechecks_session_role_and_separation_of_duties(policy_case):
    case = policy_case
    decision = submit(case, assessment="retain_classification", action="continue_withholding")
    with pytest.raises(PermissionError):
        db.review_policy_decision(decision, case.analyst["id"], case.tokens[case.analyst["id"]], "concur", RATIONALE, path=case.path)
    db.delete_session(case.tokens[case.supervisor["id"]], case.path)
    with pytest.raises(PermissionError):
        db.review_policy_decision(decision, case.supervisor["id"], case.tokens[case.supervisor["id"]], "concur", RATIONALE, path=case.path)
    result = db.review_policy_decision(decision, case.admin["id"], case.tokens[case.admin["id"]], "concur", RATIONALE, path=case.path)
    assert result == "supervisor_concurred"
    with pytest.raises(ValueError, match="not awaiting"):
        db.review_policy_decision(decision, case.admin["id"], case.tokens[case.admin["id"]], "concur", RATIONALE, path=case.path)


def test_trusted_author_cannot_concur_on_own_decision(policy_case):
    case = policy_case
    decision = submit(case, user=case.admin, assessment="retain_classification", action="continue_withholding")
    with pytest.raises(ValueError, match="different person"):
        db.review_policy_decision(decision, case.admin["id"], case.tokens[case.admin["id"]], "concur", RATIONALE, path=case.path)


def test_returned_decision_update_rechecks_session_and_case_then_locks(policy_case):
    case = policy_case
    decision = submit(case, assessment="retain_classification", action="continue_withholding")
    db.review_policy_decision(decision, case.admin["id"], case.tokens[case.admin["id"]], "return", RATIONALE, path=case.path)
    token = case.tokens[case.analyst["id"]]
    db.delete_session(token, case.path)
    with pytest.raises(PermissionError):
        db.save_policy_decision("CASE", case.analyst["id"], token, "human_review", RATIONALE, [], [], path=case.path)
    replacement, _ = db.create_session(case.analyst["id"], case.path)
    with pytest.raises(ValueError, match="available"):
        db.save_policy_decision("CASE", case.analyst["id"], replacement, "human_review", RATIONALE, [], ["UNKNOWN"], path=case.path)
    assert db.get_latest_decision("CASE", case.path)["id"] == decision
    updated = db.save_policy_decision("CASE", case.analyst["id"], replacement, "human_review", RATIONALE, [], [], path=case.path)
    assert updated != decision
    with pytest.raises(ValueError, match="not open"):
        db.save_policy_decision("CASE", case.analyst["id"], replacement, "human_review", RATIONALE, [], [], path=case.path)


def test_unsanitized_export_is_explicit(policy_case):
    case = policy_case
    submit(case, assessment="declassify_with_redactions", action="redact_then_release_candidate",
           redactions=[{"start": 0, "end": 9, "reason": "Synthetic annotation"}])
    record = db.export_record("CASE", case.path)
    assert record["export_purpose"] == "unsanitized_decision_record"
    assert record["contains_original_unredacted_text"] is True
    assert "not a sanitized release copy" in record["export_warning"]
    assert record["document"]["body"].startswith("Synthetic")
