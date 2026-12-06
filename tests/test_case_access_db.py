from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from threading import Barrier
from types import SimpleNamespace

import pytest

from app import db


@pytest.fixture
def cases(tmp_path):
    path = tmp_path / "case-access.db"
    db.init_database(path)
    admin = db.create_admin("owner", "synthetic-admin-password", path=path)
    alice = db.create_regular_user(admin["id"], "alice", "synthetic-analyst-password", path=path)
    bob = db.create_regular_user(admin["id"], "bob", "synthetic-analyst-password", path=path)
    supervisor = db.create_regular_user(admin["id"], "supervisor", "synthetic-reviewer-password", path=path)
    with db.connection(path) as conn:
        conn.execute("UPDATE users SET role = 'supervisor' WHERE id = ?", (supervisor["id"],))
    tokens = {user["id"]: db.create_session(user["id"], path)[0] for user in (admin, alice, bob, supervisor)}
    for name in ("ONE", "TWO"):
        db.insert_document({"id": name, "title": f"Synthetic catalog entry {name}", "body": "BODY MUST NOT APPEAR BEFORE CLAIM.",
                            "document_date": f"{datetime.now(UTC).year - 25}-01-01", "classification": "SECRET",
                            "equity_agencies": ["SYNTHETIC"], "private_metadata": "PRIVATE-METADATA"}, path=path)
    return SimpleNamespace(path=path, admin=admin, alice=alice, bob=bob, supervisor=supervisor, tokens=tokens)


def generation(case, token):
    return db.record_generated_answer(token, document_id="ONE", excerpt="BODY", question="What is shown?", prompt="Synthetic source prompt",
                                      model="Qwen/Qwen2.5-0.5B-Instruct", model_revision="a" * 40, output="A synthetic body.",
                                      generation_settings={"max_tokens": 64}, elapsed_seconds=0.1, request_id="test-request", path=case.path)


def begin(case, token):
    return db.begin_generation_attempt(token, document_id="ONE", excerpt="BODY", question="What is shown?", prompt="Synthetic source prompt",
                                       model="Qwen/Qwen2.5-0.5B-Instruct", model_revision="a" * 40, path=case.path)


def assign(case, user):
    return db.assign_document("ONE", user["id"], case.admin["id"], case.tokens[case.admin["id"]], path=case.path)


def test_unassigned_catalog_has_metadata_only_and_no_analyst_body_access(cases):
    case = cases
    public = db.list_claimable_documents(case.alice, path=case.path)
    assert len(public) == 2
    assert all(set(item) == {"id", "title", "document_date"} for item in public)
    assert db.list_accessible_documents(case.alice, path=case.path) == []
    assert not db.can_access_document(db.get_document("ONE", case.path), case.alice, path=case.path)
    with pytest.raises(LookupError):
        generation(case, case.tokens[case.alice["id"]])
    with pytest.raises(LookupError):
        begin(case, case.tokens[case.alice["id"]])


def test_claim_grants_only_selected_case_and_does_not_accept_forged_identity(cases):
    case = cases
    with pytest.raises(PermissionError):
        db.claim_document("ONE", case.bob["id"], case.tokens[case.alice["id"]], path=case.path)
    claimed = db.claim_document("ONE", case.alice["id"], case.tokens[case.alice["id"]], path=case.path)
    assert claimed["assigned_to"] == case.alice["id"]
    assert db.can_access_document(claimed, case.alice, path=case.path)
    assert not db.can_access_document(claimed, case.bob, path=case.path)
    assert [item["id"] for item in db.list_accessible_documents(case.alice, path=case.path)] == ["ONE"]
    assert [item["id"] for item in db.list_claimable_documents(case.bob, path=case.path)] == ["TWO"]
    with pytest.raises(LookupError):
        db.claim_document("ONE", case.bob["id"], case.tokens[case.bob["id"]], path=case.path)


def test_concurrent_claim_has_exactly_one_winner(cases):
    case = cases
    ready = Barrier(2)

    def claim(user):
        ready.wait(timeout=10)
        try:
            return db.claim_document("ONE", user["id"], case.tokens[user["id"]], path=case.path)
        except LookupError as error:
            return error

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(claim, (case.alice, case.bob)))
    assert sum(isinstance(result, dict) for result in results) == 1
    assert sum(isinstance(result, LookupError) for result in results) == 1
    assert len([event for event in db.list_audit_events(path=case.path) if event["event_type"] == "CASE_CLAIMED"]) == 1


def test_assignment_requires_current_admin_session_and_active_analyst(cases):
    case = cases
    for actor in (case.alice, case.supervisor):
        with pytest.raises(PermissionError):
            db.assign_document("ONE", case.bob["id"], actor["id"], case.tokens[actor["id"]], path=case.path)
    with pytest.raises(PermissionError):
        db.assign_document("ONE", case.bob["id"], case.admin["id"], case.tokens[case.alice["id"]], path=case.path)
    for target in (case.admin["id"], case.supervisor["id"], 99999, 2**100):
        with pytest.raises(ValueError):
            db.assign_document("ONE", target, case.admin["id"], case.tokens[case.admin["id"]], path=case.path)
    db.deactivate_regular_user(case.admin["id"], case.bob["id"], path=case.path)
    with pytest.raises(ValueError):
        assign(case, case.bob)
    db.delete_session(case.tokens[case.admin["id"]], case.path)
    with pytest.raises(PermissionError):
        assign(case, case.alice)


def test_current_roles_override_forged_or_stale_role_fields(cases):
    case = cases
    forged = {**case.alice, "role": "admin"}
    assert not db.can_access_document(db.get_document("ONE", case.path), forged, path=case.path)
    assert db.list_accessible_documents(forged, path=case.path) == []
    assert len(db.list_accessible_documents(case.admin, path=case.path)) == 2
    assert len(db.list_accessible_documents(case.supervisor, path=case.path)) == 2
    db.deactivate_regular_user(case.admin["id"], case.alice["id"], path=case.path)
    assert not db.can_access_document(db.get_document("ONE", case.path), forged, path=case.path)
    with pytest.raises(PermissionError):
        db.list_accessible_documents(forged, path=case.path)


def test_reassignment_revokes_case_and_owned_answer_access_without_widening_admin_access(cases):
    case = cases
    assign(case, case.alice)
    token = case.tokens[case.alice["id"]]
    answer = generation(case, token)
    db.save_answer(token, answer["id"], path=case.path)
    attempt = begin(case, token)
    assign(case, case.bob)
    assert db.get_session_user(token, case.path)[0]
    assert db.get_owned_answer(token, answer["id"], path=case.path) is None
    assert db.list_saved_answers(token, path=case.path) == []
    assert db.list_generation_attempts(token, case.path) == []
    with pytest.raises(LookupError):
        db.save_answer(token, answer["id"], path=case.path)
    with pytest.raises(LookupError):
        generation(case, token)
    db.finish_generation_attempt(token, attempt["id"], error_code="timeout", path=case.path)
    with db.connection(case.path) as conn:
        cancelled = conn.execute("SELECT status, answer_id FROM generation_attempts WHERE id = ?", (attempt["id"],)).fetchone()
        assert conn.execute("SELECT COUNT(*) FROM generated_answers").fetchone()[0] == 1
    assert cancelled["status"] == "cancelled" and cancelled["answer_id"] is None
    for actor in (case.bob, case.admin, case.supervisor):
        assert db.get_owned_answer(case.tokens[actor["id"]], answer["id"], path=case.path) is None
    assert db.verify_audit_chain(case.path)["valid"]


def test_assignment_and_access_survive_reopen(cases):
    case = cases
    assign(case, case.alice)
    db.init_database(case.path)
    assert db.can_access_document(db.get_document("ONE", case.path), case.alice, path=case.path)
    assert not db.can_access_document(db.get_document("ONE", case.path), case.bob, path=case.path)


def test_old_cohort_is_not_claimable_by_guessed_identifier(cases):
    case = cases
    db.insert_document({"id": "OLD", "body": "Older synthetic record", "document_date": "1980-01-01"}, path=case.path)
    with pytest.raises(LookupError):
        db.claim_document("OLD", case.alice["id"], case.tokens[case.alice["id"]], path=case.path)
