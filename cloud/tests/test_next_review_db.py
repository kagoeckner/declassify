"""Atomic assigned-first navigation without widening analyst case access."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from threading import Barrier
from types import SimpleNamespace

import pytest

from app import db


YEAR = datetime.now(UTC).year - 25
PASSWORD = "synthetic-navigation-password"


@pytest.fixture
def workspace(tmp_path):
    path = tmp_path / "navigation.db"
    db.init_database(path)
    admin = db.create_admin("owner", PASSWORD, path=path)
    alice = db.create_regular_user(admin["id"], "alice", PASSWORD, path=path)
    bob = db.create_regular_user(admin["id"], "bob", PASSWORD, path=path)
    supervisor = db.create_regular_user(admin["id"], "reviewer", PASSWORD, path=path)
    with db.connection(path) as conn:
        conn.execute("UPDATE users SET role='supervisor' WHERE id=?", (supervisor["id"],))
    tokens = {user["id"]: db.create_session(user["id"], path)[0]
              for user in (admin, alice, bob, supervisor)}
    return SimpleNamespace(path=path, admin=admin, alice=alice, bob=bob,
                           supervisor=supervisor, tokens=tokens)


def add(case, name, *, date=None, status="new", owner=None, legacy_assignment=False):
    db.insert_document({"id": name, "title": f"Synthetic {name}",
                        "body": "PRIVATE SYNTHETIC CONTENT",
                        "document_date": date or f"{YEAR}-01-01",
                        "status": status}, path=case.path)
    if owner is not None:
        if legacy_assignment:
            # Reproduce malformed/future assignments from an earlier version;
            # the current assignment API must reject creating such assignments.
            with db.connection(case.path) as conn:
                conn.execute("UPDATE documents SET assigned_to=? WHERE id=?", (owner["id"], name))
        else:
            db.assign_document(name, owner["id"], case.admin["id"],
                               case.tokens[case.admin["id"]], path=case.path)


def advance(case, user=None, *, excluding=None):
    user = user or case.alice
    return db.next_review_document(user["id"], case.tokens[user["id"]],
                                   excluding=excluding, path=case.path)


def claims(case):
    return [event for event in db.list_audit_events(path=case.path)
            if event["event_type"] == "CASE_CLAIMED"]


def test_pending_assigned_work_precedes_older_unassigned_work(workspace):
    case = workspace
    add(case, "UNASSIGNED", date=f"{YEAR}-01-01")
    add(case, "ASSIGNED", date=f"{YEAR}-12-01", owner=case.alice)
    before = db.verify_audit_chain(case.path)

    assert advance(case) == "ASSIGNED"
    assert db.get_document("UNASSIGNED", case.path)["assigned_to"] is None
    assert db.verify_audit_chain(case.path) == before
    assert claims(case) == []


def test_oldest_pending_assigned_case_then_identifier_wins(workspace):
    case = workspace
    add(case, "Z-RECENT", date=f"{YEAR}-03-01", owner=case.alice)
    add(case, "B-EARLY", date=f"{YEAR}-01-01", owner=case.alice)
    add(case, "A-EARLY", date=f"{YEAR}-01-01", owner=case.alice)
    assert advance(case) == "A-EARLY"
    assert advance(case, excluding="A-EARLY") == "B-EARLY"


def test_completed_current_case_claims_only_next_unassigned_case(workspace):
    case = workspace
    add(case, "CURRENT", status="awaiting_reviewer", owner=case.alice)
    add(case, "B-LATER", date=f"{YEAR}-03-01")
    add(case, "B-EARLY", date=f"{YEAR}-02-01")
    add(case, "A-EARLY", date=f"{YEAR}-02-01")

    assert advance(case, excluding="CURRENT") == "A-EARLY"
    assert db.get_document("A-EARLY", case.path)["assigned_to"] == case.alice["id"]
    assert db.get_document("B-EARLY", case.path)["assigned_to"] is None
    assert db.get_document("B-LATER", case.path)["assigned_to"] is None
    assert db.get_document("CURRENT", case.path)["status"] == "awaiting_reviewer"
    assert len(claims(case)) == 1
    assert claims(case)[0]["object_id"] == "A-EARLY"
    assert db.can_access_document(db.get_document("A-EARLY", case.path), case.alice, path=case.path)
    assert not db.can_access_document(db.get_document("A-EARLY", case.path), case.bob, path=case.path)


def test_duplicate_requests_reuse_newly_assigned_case(workspace):
    case = workspace
    add(case, "CURRENT", status="awaiting_reviewer", owner=case.alice)
    add(case, "FIRST")
    add(case, "SECOND")
    assert advance(case, excluding="CURRENT") == "FIRST"
    assert advance(case, excluding="CURRENT") == "FIRST"
    assert db.get_document("SECOND", case.path)["assigned_to"] is None
    assert len(claims(case)) == 1


def test_ineligible_or_previously_reviewed_cases_are_never_selected(workspace):
    case = workspace
    add(case, "FUTURE", date=f"{datetime.now(UTC).year + 1}-01-01")
    add(case, "BAD-DATE", date=f"{YEAR}-02-30")
    add(case, "QUARANTINED", status="restored_unverified")
    add(case, "REVIEWED", status="awaiting_reviewer")
    add(case, "HAS-ASSESSMENT")
    db.save_assessment("HAS-ASSESSMENT", case.alice, "human_review",
                       "Synthetic previous assessment should not be selected.", path=case.path)
    add(case, "HAS-DECISION")
    with db.connection(case.path) as conn:
        # Simulate retained history with stale new/unassigned metadata.
        conn.execute("UPDATE documents SET status='new', assigned_to=NULL WHERE id='HAS-ASSESSMENT'")
        conn.execute("""INSERT INTO decisions
            (document_id,user_id,action,rationale,disposition,created_at)
            VALUES (?,?,?,?,?,?)""", ("HAS-DECISION", case.alice["id"],
            "human_review", "Synthetic retained decision.", "final_candidate", db.utc_now()))
    add(case, "VALID", date=f"{YEAR}-12-31")

    assert advance(case) == "VALID"
    assert [event["object_id"] for event in claims(case)] == ["VALID"]
    for name in ["FUTURE", "BAD-DATE", "QUARANTINED", "REVIEWED",
                 "HAS-ASSESSMENT", "HAS-DECISION"]:
        assert db.get_document(name, case.path)["assigned_to"] is None


def test_another_analysts_case_is_never_selected_or_reassigned(workspace):
    case = workspace
    add(case, "BOB-PRIVATE", owner=case.bob)
    add(case, "OPEN", date=f"{YEAR}-02-01")
    assert advance(case) == "OPEN"
    assert db.get_document("BOB-PRIVATE", case.path)["assigned_to"] == case.bob["id"]
    assert not db.can_access_document(db.get_document("BOB-PRIVATE", case.path), case.alice, path=case.path)


@pytest.mark.parametrize("already_assigned", [False, True])
def test_full_timestamp_is_not_selected_when_review_route_requires_a_date(workspace, already_assigned):
    case = workspace
    add(case, "TIMESTAMP", date=f"{YEAR}-01-01T12:30:00",
        owner=case.alice if already_assigned else None, legacy_assignment=already_assigned)
    add(case, "OPENABLE", date=f"{YEAR}-02-01")
    assert advance(case) == "OPENABLE"
    assert db.get_document("TIMESTAMP", case.path)["assigned_to"] == (case.alice["id"] if already_assigned else None)
    assert [event["object_id"] for event in claims(case)] == ["OPENABLE"]


@pytest.mark.parametrize("role", ["admin", "supervisor"])
def test_privileged_roles_can_navigate_but_never_claim(workspace, role):
    case = workspace
    actor = getattr(case, role)
    add(case, "OPEN", date=f"{YEAR}-01-01")
    add(case, "ALICE", date=f"{YEAR}-02-01", owner=case.alice)
    before = db.verify_audit_chain(case.path)
    assert advance(case, actor) == "OPEN"
    assert advance(case, actor, excluding="OPEN") == "ALICE"
    assert db.get_document("OPEN", case.path)["assigned_to"] is None
    assert db.get_document("ALICE", case.path)["assigned_to"] == case.alice["id"]
    assert db.verify_audit_chain(case.path) == before
    assert claims(case) == []


def test_exhausted_queue_returns_none_without_writing(workspace):
    case = workspace
    add(case, "DONE", status="awaiting_reviewer", owner=case.alice)
    add(case, "PRIVATE", owner=case.bob)
    before = db.verify_audit_chain(case.path)
    assert advance(case, excluding="DONE") is None
    assert db.verify_audit_chain(case.path) == before
    assert claims(case) == []


@pytest.mark.parametrize("current", ["PRIVATE", "FUTURE", "TIMESTAMP", "MISSING"])
def test_invalid_current_case_cannot_be_used_to_claim_another(workspace, current):
    case = workspace
    add(case, "PRIVATE", owner=case.bob)
    add(case, "FUTURE", date=f"{datetime.now(UTC).year + 1}-01-01", owner=case.alice, legacy_assignment=True)
    add(case, "TIMESTAMP", date=f"{YEAR}-01-01T12:30:00", owner=case.alice, legacy_assignment=True)
    add(case, "AVAILABLE")
    before = db.verify_audit_chain(case.path)
    with pytest.raises(LookupError):
        advance(case, excluding=current)
    assert db.get_document("AVAILABLE", case.path)["assigned_to"] is None
    assert db.verify_audit_chain(case.path) == before


@pytest.mark.parametrize("revocation", ["logout", "delete", "expire"])
def test_navigation_requires_current_active_session(workspace, revocation):
    case = workspace
    add(case, "AVAILABLE")
    token = case.tokens[case.alice["id"]]
    if revocation == "logout":
        db.delete_session(token, case.path)
    elif revocation == "delete":
        db.deactivate_regular_user(case.admin["id"], case.alice["id"], path=case.path)
    else:
        with db.connection(case.path) as conn:
            conn.execute("UPDATE sessions SET expires_at='2000-01-01' WHERE user_id=?", (case.alice["id"],))
    with pytest.raises(PermissionError):
        advance(case)
    assert db.get_document("AVAILABLE", case.path)["assigned_to"] is None
    assert claims(case) == []


def test_actor_id_cannot_be_forged(workspace):
    case = workspace
    add(case, "AVAILABLE")
    with pytest.raises(PermissionError):
        db.next_review_document(case.bob["id"], case.tokens[case.alice["id"]], path=case.path)
    assert db.get_document("AVAILABLE", case.path)["assigned_to"] is None


def test_role_downgrade_is_resolved_from_current_session(workspace):
    case = workspace
    add(case, "PRIVATE", owner=case.bob)
    with db.connection(case.path) as conn:
        conn.execute("UPDATE users SET role='analyst' WHERE id=?", (case.supervisor["id"],))
    assert advance(case, case.supervisor) is None
    assert db.get_document("PRIVATE", case.path)["assigned_to"] == case.bob["id"]


@pytest.mark.parametrize("same_actor", [True, False])
def test_concurrent_navigation_does_not_duplicate_or_steal_claims(workspace, same_actor):
    case = workspace
    add(case, "FIRST")
    add(case, "SECOND")
    ready = Barrier(2)

    def choose(actor):
        ready.wait(timeout=10)
        return advance(case, actor)

    actors = [case.alice, case.alice if same_actor else case.bob]
    with ThreadPoolExecutor(max_workers=2) as pool:
        selected = list(pool.map(choose, actors))
    if same_actor:
        assert selected == ["FIRST", "FIRST"]
        assert db.get_document("SECOND", case.path)["assigned_to"] is None
        assert len(claims(case)) == 1
    else:
        assert set(selected) == {"FIRST", "SECOND"}
        assert db.get_document(selected[0], case.path)["assigned_to"] == case.alice["id"]
        assert db.get_document(selected[1], case.path)["assigned_to"] == case.bob["id"]
        assert len(claims(case)) == 2
    assert db.verify_audit_chain(case.path)["valid"]


def test_last_unassigned_case_has_only_one_winner(workspace):
    case = workspace
    add(case, "ONLY")
    ready = Barrier(2)

    def choose(actor):
        ready.wait(timeout=10)
        return advance(case, actor)

    with ThreadPoolExecutor(max_workers=2) as pool:
        selected = list(pool.map(choose, [case.alice, case.bob]))
    assert selected.count("ONLY") == 1 and selected.count(None) == 1
    assert len(claims(case)) == 1


def test_failed_audit_append_rolls_back_assignment(workspace, monkeypatch):
    case = workspace
    add(case, "AVAILABLE")
    before = db.verify_audit_chain(case.path)

    def fail_audit(*args, **kwargs):
        raise RuntimeError("Injected audit failure")

    monkeypatch.setattr(db, "_append_audit", fail_audit)
    with pytest.raises(RuntimeError, match="Injected audit failure"):
        advance(case)
    assert db.get_document("AVAILABLE", case.path)["assigned_to"] is None
    assert db.verify_audit_chain(case.path) == before


def test_assigned_only_selection_never_claims_available_work(workspace):
    case = workspace
    add(case, "UNASSIGNED")
    add(case, "PRIVATE", owner=case.bob)
    before = db.verify_audit_chain(case.path)
    assert db.next_review_document(case.alice["id"], case.tokens[case.alice["id"]],
                                   claim_unassigned=False, path=case.path) is None
    assert db.get_document("UNASSIGNED", case.path)["assigned_to"] is None
    assert db.get_document("PRIVATE", case.path)["assigned_to"] == case.bob["id"]
    assert db.verify_audit_chain(case.path) == before and claims(case) == []


def test_assigned_only_selection_uses_oldest_unreviewed_owned_case(workspace):
    case = workspace
    add(case, "UNASSIGNED", date=f"{YEAR}-01-01")
    add(case, "DONE", date=f"{YEAR}-01-01", owner=case.alice)
    db.save_assessment("DONE", case.alice, "human_review", "A synthetic review already exists.", path=case.path)
    with db.connection(case.path) as conn:
        conn.execute("UPDATE documents SET status='new' WHERE id='DONE'")
    add(case, "LATER", date=f"{YEAR}-03-01", owner=case.alice)
    add(case, "EARLIER", date=f"{YEAR}-02-01", owner=case.alice)
    before = db.verify_audit_chain(case.path)
    assert db.next_review_document(case.alice["id"], case.tokens[case.alice["id"]],
                                   claim_unassigned=False, path=case.path) == "EARLIER"
    assert db.get_document("UNASSIGNED", case.path)["assigned_to"] is None
    assert db.verify_audit_chain(case.path) == before and claims(case) == []
