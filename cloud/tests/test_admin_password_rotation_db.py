"""Credential rotation on isolated databases, including races and rollback."""

from concurrent.futures import ThreadPoolExecutor
import json
from threading import Barrier

import pytest

from app import db
from app.security import verify_password


CURRENT = "rotation-fixture-current-password"
NEW = "rotation-fixture-new-password"


@pytest.fixture
def accounts(tmp_path):
    path = tmp_path / "accounts.db"
    db.init_database(path)
    admin = db.create_admin("owner", CURRENT, path=path)
    analyst = db.create_regular_user(admin["id"], "reviewer", CURRENT, path=path)
    return path, admin, analyst


def snapshot(path):
    with db.connection(path) as connection:
        return {table: [dict(row) for row in connection.execute(f"SELECT * FROM {table} ORDER BY rowid")]
                for table in ("users", "sessions", "audit_events", "documents", "assessments")}


def test_rotation_updates_only_proved_admin_and_revokes_every_admin_session(accounts):
    path, admin, analyst = accounts
    first, _ = db.create_session(admin["id"], path)
    second, _ = db.create_session(admin["id"], path)
    other, _ = db.create_session(analyst["id"], path)
    db.insert_document({"id": "ROTATION", "body": "Synthetic credential rotation history."}, path=path)
    db.save_assessment("ROTATION", analyst, "human_review", "Retain this history.", path=path)
    before = snapshot(path)
    result = db.rotate_admin_password("owner", CURRENT, NEW, path=path)
    assert result == {**admin, "revoked_sessions": 2}
    assert "password_hash" not in result
    stored = db.get_user("owner", path)
    assert verify_password(NEW, stored["password_hash"])
    assert not verify_password(CURRENT, stored["password_hash"])
    assert db.get_session_user(first, path) == (None, None)
    assert db.get_session_user(second, path) == (None, None)
    assert db.get_session_user(other, path)[0]["id"] == analyst["id"]
    after = snapshot(path)
    assert after["documents"] == before["documents"]
    assert after["assessments"] == before["assessments"]
    assert after["users"][1] == before["users"][1]
    event = db.list_audit_events(path=path)[0]
    assert event["event_type"] == "ADMIN_PASSWORD_CHANGED"
    assert event["actor"] == "owner" and event["object_id"] == str(admin["id"])
    assert event["details"] == {"username": "owner", "sessions_revoked": 2}
    serialized = json.dumps(event)
    assert all(secret not in serialized for secret in (CURRENT, NEW, stored["password_hash"]))
    assert db.verify_audit_chain(path)["valid"]
    assert len(after["users"]) == 2


@pytest.mark.parametrize("username,current", [("owner", "incorrect-current-password"),
                                               ("reviewer", CURRENT), ("missing", CURRENT)])
def test_invalid_admin_proof_has_no_partial_changes(accounts, username, current):
    path, admin, _ = accounts
    db.create_session(admin["id"], path)
    before = snapshot(path)
    with pytest.raises(PermissionError):
        db.rotate_admin_password(username, current, NEW, path=path)
    assert snapshot(path) == before


def test_inactive_admin_proof_is_rejected_without_bootstrap(accounts):
    path, admin, _ = accounts
    with db.connection(path) as connection:
        connection.execute("UPDATE users SET active=0 WHERE id=?", (admin["id"],))
    before = snapshot(path)
    with pytest.raises(PermissionError):
        db.rotate_admin_password("owner", CURRENT, NEW, path=path)
    assert snapshot(path) == before


@pytest.mark.parametrize("new", [CURRENT, "short", " " * 16, "x" * 257])
def test_same_or_invalid_new_password_does_not_revoke_sessions(accounts, new):
    path, admin, _ = accounts
    db.create_session(admin["id"], path)
    before = snapshot(path)
    with pytest.raises(ValueError):
        db.rotate_admin_password("owner", CURRENT, new, path=path)
    assert snapshot(path) == before


def test_missing_database_is_not_created(tmp_path):
    path = tmp_path / "absent" / "accounts.db"
    with pytest.raises(ValueError):
        db.rotate_admin_password("owner", CURRENT, NEW, path=path)
    assert not path.exists() and not path.parent.exists()


def test_audit_write_failure_rolls_back_password_and_session_deletion(accounts, monkeypatch):
    path, admin, _ = accounts
    db.create_session(admin["id"], path)
    before = snapshot(path)

    def unavailable_audit(*args, **kwargs):
        raise RuntimeError("fixture audit write failure")

    monkeypatch.setattr(db, "_append_audit", unavailable_audit)
    with pytest.raises(RuntimeError, match="fixture audit"):
        db.rotate_admin_password("owner", CURRENT, NEW, path=path)
    assert snapshot(path) == before


def test_concurrent_rotations_cannot_reuse_stale_proof(accounts, monkeypatch):
    path, _, _ = accounts
    barrier = Barrier(2)
    original_hash = db.hash_password

    def synchronized_hash(password):
        barrier.wait(timeout=10)
        return original_hash(password)

    monkeypatch.setattr(db, "hash_password", synchronized_hash)

    def rotate(new_password):
        try:
            return db.rotate_admin_password("owner", CURRENT, new_password, path=path)
        except PermissionError as error:
            return error

    with ThreadPoolExecutor(max_workers=2) as pool:
        outcomes = list(pool.map(rotate, (NEW, NEW + "-other")))
    assert sum(isinstance(outcome, dict) for outcome in outcomes) == 1
    assert sum(isinstance(outcome, PermissionError) for outcome in outcomes) == 1
    assert sum(event["event_type"] == "ADMIN_PASSWORD_CHANGED"
               for event in db.list_audit_events(path=path)) == 1
    assert db.verify_audit_chain(path)["valid"]


@pytest.mark.parametrize("changed_column,changed_value", [("active", 0), ("role", "analyst")])
def test_role_and_active_state_are_rechecked_after_current_proof(accounts, monkeypatch, changed_column, changed_value):
    path, admin, _ = accounts
    original_hash = db.hash_password

    def change_identity_then_hash(password):
        with db.connection(path) as connection:
            connection.execute(f"UPDATE users SET {changed_column}=? WHERE id=?", (changed_value, admin["id"]))
        return original_hash(password)

    monkeypatch.setattr(db, "hash_password", change_identity_then_hash)
    original_password_hash = db.get_user("owner", path)["password_hash"]
    with pytest.raises(PermissionError):
        db.rotate_admin_password("owner", CURRENT, NEW, path=path)
    with db.connection(path) as connection:
        assert connection.execute("SELECT password_hash FROM users WHERE id=?", (admin["id"],)).fetchone()[0] == original_password_hash
    assert not any(event["event_type"] == "ADMIN_PASSWORD_CHANGED"
                   for event in db.list_audit_events(path=path))


def test_session_creation_requires_the_exact_verified_credential(accounts):
    path, admin, _ = accounts
    stale_hash = db.get_user("owner", path)["password_hash"]
    db.rotate_admin_password("owner", CURRENT, NEW, path=path)
    before = snapshot(path)
    with pytest.raises(PermissionError, match="credentials changed"):
        db.create_session(admin["id"], path, expected_password_hash=stale_hash)
    assert snapshot(path) == before
    token, _ = db.create_session(admin["id"], path, expected_password_hash=db.get_user("owner", path)["password_hash"])
    assert db.get_session_user(token, path)[0]["id"] == admin["id"]
