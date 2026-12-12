"""Training reset fixtures only; never touch the running demo database."""

from dataclasses import replace
import hashlib
import json
import sqlite3
import stat

import pytest

from app import db, demo_reset
from app.security import hash_password, verify_password


PASSWORD = "private-reset-fixture-password"


@pytest.fixture
def populated(tmp_path):
    path = tmp_path / "database" / "demo.db"
    db.init_database(path)
    original = db.create_admin("old-admin", PASSWORD, path=path)
    with db.connection(path) as conn:
        conn.execute("INSERT INTO users(username,display_name,role,password_hash,created_at) VALUES (?,?,?,?,?)",
                     ("kyle", "Kyle", "admin", hash_password(PASSWORD), db.utc_now()))
    admin = db.get_user("kyle", path)
    analyst = db.create_regular_user(admin["id"], "testuser", PASSWORD, path=path)
    token, _ = db.create_session(admin["id"], path)
    analyst_token, _ = db.create_session(analyst["id"], path)
    for identifier, archived in (("CURRENT", False), ("ARCHIVE", True)):
        db.insert_document({"id": identifier, "body": "Entirely fictional training source.", "synthetic": True,
                            "document_date": "2001-01-01", "source_type": "synthetic",
                            "archived_training_edition": archived,
                            "status": "archived_training" if archived else "new"}, path=path)
    with db.connection(path) as conn:
        conn.execute("UPDATE documents SET assigned_to=? WHERE id IN ('CURRENT','ARCHIVE')", (analyst["id"],))
    db.save_assessment("CURRENT", analyst, "human_review", "Fixture recommendation.", path=path)
    db.append_audit(actor=analyst["username"], event_type="CASE_PREVIEWED", object_type="document", object_id="CURRENT", path=path)
    return path, admin, analyst, token, analyst_token, original


def snapshot(path):
    with db.connection(path) as conn:
        return "\n".join(conn.iterdump())


def test_reset_keeps_acting_admin_and_sources_audit_backup_and_monotonic_ids(populated):
    path, admin, analyst, token, analyst_token, original = populated
    with db.connection(path) as conn:
        before_admin = dict(conn.execute("SELECT * FROM users WHERE id=?", (admin["id"],)).fetchone())
        before_docs = {row["id"]: dict(row) for row in conn.execute("SELECT * FROM documents")}
        before_events = [dict(row) for row in conn.execute("SELECT * FROM audit_events ORDER BY sequence")]
        old_max_user = conn.execute("SELECT MAX(id) FROM users").fetchone()[0]
    result = demo_reset.reset_demo(token, PASSWORD, "RESET DEMO", enabled=True, path=path)
    assert [row["username"] for row in db.list_users(path)] == ["kyle"]
    assert verify_password(PASSWORD, db.get_user("kyle", path)["password_hash"])
    with db.connection(path) as conn:
        assert dict(conn.execute("SELECT * FROM users").fetchone()) == before_admin
        for table in demo_reset.CLEAR_TABLES:
            assert conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] == 0
        after_events = [dict(row) for row in conn.execute("SELECT * FROM audit_events ORDER BY sequence")]
        assert after_events[:-1] == before_events and after_events[-1]["event_type"] == "DEMO_RESET"
        for row in conn.execute("SELECT * FROM documents"):
            before = before_docs[row["id"]]
            assert row["assigned_to"] is None
            unchanged = set(before) - ({"assigned_to"} if row["id"] == "ARCHIVE" else {"assigned_to", "status", "updated_at"})
            assert all(row[key] == before[key] for key in unchanged)
            assert row["status"] == ("archived_training" if row["id"] == "ARCHIVE" else "new")
    assert db.get_session_user(token, path) == db.get_session_user(analyst_token, path) == (None, None)
    assert db.verify_audit_chain(path)["valid"]
    assert db.list_audit_events(object_id="CURRENT", since_reset=True, path=path) == []
    assert any(event["event_type"] == "CASE_PREVIEWED" for event in db.list_audit_events(path=path))
    target = path.parent / "demo-reset-backups" / result["backup_id"] / "pre-reset.sqlite"
    assert stat.S_IMODE(target.stat().st_mode) == 0o600
    assert stat.S_IMODE(target.parent.stat().st_mode) == stat.S_IMODE(target.parent.parent.stat().st_mode) == 0o700
    assert hashlib.sha256(target.read_bytes()).hexdigest() == result["backup_sha256"]
    with sqlite3.connect(target.as_uri() + "?mode=ro", uri=True) as conn:
        assert conn.execute("SELECT COUNT(*) FROM users").fetchone()[0] == 3
        assert conn.execute("SELECT COUNT(*) FROM assessments").fetchone()[0] == 1
        assert conn.execute("SELECT COUNT(*) FROM sessions").fetchone()[0] == 2
    recreated = db.create_regular_user(admin["id"], "testuser", PASSWORD, path=path)
    assert recreated["id"] > old_max_user


@pytest.mark.parametrize("kind", ["flag", "password", "confirmation", "real_source", "uploaded_source"])
def test_fail_closed_conditions_do_not_change_live_data_or_make_backups(populated, kind):
    path, _, _, token, _, _ = populated
    if kind == "real_source":
        with db.connection(path) as conn:
            conn.execute("UPDATE documents SET metadata_json='{}' WHERE id='CURRENT'")
    elif kind == "uploaded_source":
        with db.connection(path) as conn:
            conn.execute("UPDATE documents SET source_type='uploaded_text' WHERE id='CURRENT'")
    before = snapshot(path)
    with pytest.raises(demo_reset.ResetError):
        demo_reset.reset_demo(token, "wrong-password" if kind == "password" else PASSWORD,
                             "wrong" if kind == "confirmation" else "RESET DEMO", enabled=kind != "flag", path=path)
    assert snapshot(path) == before
    assert not (path.parent / "demo-reset-backups").exists()


def test_backup_failure_and_audit_append_failure_leave_work_unchanged(populated, monkeypatch):
    path, _, _, token, _, _ = populated
    before = snapshot(path)
    original = demo_reset._create_protected_backup

    def fail_backup(*args):
        raise OSError("fixture backup failure")

    monkeypatch.setattr(demo_reset, "_create_protected_backup", fail_backup)
    with pytest.raises(demo_reset.ResetError, match="backup"):
        demo_reset.reset_demo(token, PASSWORD, "RESET DEMO", enabled=True, path=path)
    assert snapshot(path) == before
    monkeypatch.setattr(demo_reset, "_create_protected_backup", original)

    def fail_audit(*args, **kwargs):
        raise RuntimeError("fixture audit failure")

    monkeypatch.setattr(db, "_append_audit", fail_audit)
    with pytest.raises(RuntimeError, match="fixture audit"):
        demo_reset.reset_demo(token, PASSWORD, "RESET DEMO", enabled=True, path=path)
    assert snapshot(path) == before


def test_post_backup_state_change_is_detected_before_destructive_writes(populated, monkeypatch):
    path, admin, _, token, _, _ = populated
    original = demo_reset._create_protected_backup

    def backup_then_new_session(database):
        value = original(database)
        db.create_session(admin["id"], path)
        return value

    monkeypatch.setattr(demo_reset, "_create_protected_backup", backup_then_new_session)
    with pytest.raises(demo_reset.ResetConflict, match="changed"):
        demo_reset.reset_demo(token, PASSWORD, "RESET DEMO", enabled=True, path=path)
    assert len(db.list_users(path)) == 3
    assert db.get_assessment("CURRENT", populated[2]["id"], path)["rationale"] == "Fixture recommendation."
    assert not any(event["event_type"] == "DEMO_RESET" for event in db.list_audit_events(path=path))


def test_demo_bootstrap_does_not_resurrect_accounts_after_explicit_reset(populated, monkeypatch):
    path, _, _, token, _, _ = populated
    demo_reset.reset_demo(token, PASSWORD, "RESET DEMO", enabled=True, path=path)
    monkeypatch.setattr(db, "settings", replace(db.settings, environment="demo", demo_mode=True))
    db.seed_demo_users(path)
    assert [user["username"] for user in db.list_users(path)] == ["kyle"]
