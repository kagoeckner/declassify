from __future__ import annotations

import json
import os
import sqlite3
import subprocess
import sys
from datetime import UTC, datetime

import pytest

from app import backup, db, storage
from app.security import verify_password
from app.settings import PROJECT_ROOT


PASSWORD = "test-only-backup-password-2026"


@pytest.fixture
def source(tmp_path):
    path = tmp_path / "runtime" / "authority.db"
    db.init_database(path)
    admin = db.create_admin("admin", PASSWORD, path=path)
    regular = db.create_regular_user(admin["id"], "regular", PASSWORD, path=path)
    token, _ = db.create_session(regular["id"], path=path)
    return path, admin, regular, token


def test_online_snapshot_copies_committed_open_wal_consistently(source, tmp_path):
    path, admin, regular, token = source
    with db.connection(path) as writer:
        assert writer.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
        writer.execute("CREATE TABLE snapshot_test (value TEXT)")
        writer.execute("INSERT INTO snapshot_test VALUES ('committed WAL value')")
        writer.commit()
        output = tmp_path / "backups" / "snapshot.sqlite3"
        result = backup.create_backup(path, output)
        with sqlite3.connect(output) as restored:
            assert restored.execute("SELECT value FROM snapshot_test").fetchone()[0] == "committed WAL value"
            assert restored.execute("PRAGMA quick_check").fetchone()[0] == "ok"
    assert output.stat().st_mode & 0o777 == 0o600
    assert output.parent.stat().st_mode & 0o777 == 0o700
    assert (output.parent / (output.name + ".manifest.json")).stat().st_mode & 0o777 == 0o600
    assert result["contains_plaintext_application_content"] is True


def test_restore_uses_current_tombstones_passwords_and_roles_and_clears_sessions(source, tmp_path):
    path, admin, regular, old_token = source
    saved = tmp_path / "backups" / "before-deletion.sqlite3"
    backup.create_backup(path, saved)
    original_backup = saved.read_bytes()
    db.deactivate_regular_user(admin["id"], regular["id"], path=path)
    new_user = db.create_regular_user(admin["id"], "new-user", PASSWORD, path=path)
    from app.security import hash_password
    replacement = hash_password("replacement-admin-password-2026")
    with db.connection(path) as conn:
        conn.execute("UPDATE users SET password_hash=? WHERE id=?", (replacement, admin["id"]))
    before_authority = path.read_bytes()
    checkpoint = tmp_path / "external" / "current.json"
    backup.export_audit_checkpoint(path, checkpoint)
    output = tmp_path / "restore" / "reconciled.sqlite3"
    result = backup.restore_backup(saved, output, authority_database=path, authority_checkpoint=checkpoint)
    assert db.get_user("regular", path=output) is None
    assert db.get_session_user(old_token, path=output) == (None, None)
    assert db.get_user("new-user", path=output)["id"] == new_user["id"]
    restored_admin = db.get_user("admin", path=output)
    assert verify_password("replacement-admin-password-2026", restored_admin["password_hash"])
    assert not verify_password(PASSWORD, restored_admin["password_hash"])
    with db.connection(output) as conn:
        assert conn.execute("SELECT COUNT(*) FROM sessions").fetchone()[0] == 0
        assert conn.execute("SELECT active,password_hash FROM users WHERE id=?", (regular["id"],)).fetchone()["password_hash"] == ""
        assert conn.execute("SELECT event_type FROM audit_events ORDER BY sequence DESC LIMIT 1").fetchone()[0] == "DATABASE_RESTORED"
    assert db.verify_audit_chain(output)["valid"]
    assert result["audit_checkpoint_requires_operator_review"]
    assert not backup.verify_audit_checkpoint(output, checkpoint)["matches"]
    assert saved.read_bytes() == original_backup
    assert path.read_bytes() == before_authority


def test_missing_authority_self_authority_and_existing_target_are_refused(source, tmp_path):
    path, *_ = source
    saved = tmp_path / "backups" / "snapshot.sqlite3"
    backup.create_backup(path, saved)
    with pytest.raises(backup.BackupError, match="authority"):
        backup.restore_backup(saved, tmp_path / "bad.sqlite3", authority_database=None)
    with pytest.raises(backup.BackupError, match="own"):
        backup.restore_backup(saved, tmp_path / "bad.sqlite3", authority_database=saved)
    with pytest.raises((storage.StorageError, backup.BackupError)):
        backup.restore_backup(saved, path, authority_database=path)
    with pytest.raises(storage.StorageError):
        backup.create_backup(path, saved)


def test_identity_conflicts_and_backup_tampering_are_refused(source, tmp_path):
    path, admin, regular, _ = source
    saved = tmp_path / "backups" / "snapshot.sqlite3"
    backup.create_backup(path, saved)
    with db.connection(path) as conn:
        conn.execute("UPDATE users SET username='different-identity' WHERE id=?", (regular["id"],))
    output = tmp_path / "restore" / "conflict.sqlite3"
    with pytest.raises(backup.BackupError, match="identity"):
        backup.restore_backup(saved, output, authority_database=path)
    assert not output.exists()
    with saved.open("ab") as handle:
        handle.write(b"changed")
    with pytest.raises(backup.BackupError, match="checksum"):
        backup.restore_backup(saved, output, authority_database=path)


def test_external_checkpoint_detects_tail_deletion_despite_valid_remaining_chain(source, tmp_path):
    path, *_ = source
    checkpoint = tmp_path / "external" / "checkpoint.json"
    exported = backup.export_audit_checkpoint(path, checkpoint)
    assert backup.verify_audit_checkpoint(path, checkpoint)["matches"]
    with db.connection(path) as conn:
        conn.execute("DELETE FROM audit_events WHERE sequence=?", (exported["sequence"],))
    assert db.verify_audit_chain(path)["valid"]
    assert backup.verify_audit_checkpoint(path, checkpoint)["matches"] is False
    assert json.loads(checkpoint.read_text())["sequence"] == exported["sequence"]
    with pytest.raises(storage.StorageError):
        backup.export_audit_checkpoint(path, checkpoint)


def test_checkpoint_accepts_later_appends_and_refuses_corrupt_chain(source, tmp_path):
    path, *_ = source
    checkpoint = tmp_path / "external" / "checkpoint.json"
    backup.export_audit_checkpoint(path, checkpoint)
    db.append_audit(actor="test", event_type="LATER", object_type="test", object_id="1", path=path)
    assert backup.verify_audit_checkpoint(path, checkpoint)["matches"]
    with db.connection(path) as conn:
        conn.execute("UPDATE audit_events SET actor='tampered' WHERE sequence=1")
    with pytest.raises(backup.BackupError, match="consistency"):
        backup.verify_audit_checkpoint(path, checkpoint)


def test_cli_requires_current_authority_and_verifies_external_anchor(source, tmp_path):
    path, *_ = source
    checkpoint = tmp_path / "external" / "checkpoint.json"
    environment = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
    result = subprocess.run([sys.executable, "scripts/backup_database.py", "checkpoint-export", "--database", str(path), "--output", str(checkpoint)], cwd=PROJECT_ROOT, env=environment, capture_output=True, text=True, timeout=15)
    assert result.returncode == 0
    checked = subprocess.run([sys.executable, "scripts/backup_database.py", "checkpoint-verify", "--database", str(path), "--checkpoint", str(checkpoint)], cwd=PROJECT_ROOT, env=environment, capture_output=True, text=True, timeout=15)
    assert checked.returncode == 0 and json.loads(checked.stdout)["matches"]
    refused = subprocess.run([sys.executable, "scripts/backup_database.py", "restore", "--backup", str(path), "--output", str(tmp_path / "unsafe.sqlite3")], cwd=PROJECT_ROOT, env=environment, capture_output=True, text=True, timeout=15)
    assert refused.returncode != 0 and "authority-database" in refused.stderr


def test_restore_preserves_current_case_grants_and_presentation_tracking(source, tmp_path):
    path, admin, alice, _ = source
    bob = db.create_regular_user(admin["id"], "bob", PASSWORD, path=path)
    admin_token, _ = db.create_session(admin["id"], path=path)
    bob_token, _ = db.create_session(bob["id"], path=path)
    for document_id in ("REASSIGNED", "MISSING-CURRENT"):
        db.insert_document({
            "id": document_id, "body": "Synthetic restore authorization check.",
            "document_date": f"{datetime.now(UTC).year - 25}-01-01", "source_type": "synthetic",
        }, path=path)
        db.assign_document(document_id, alice["id"], admin["id"], admin_token, path=path)
    db.save_recommendation("REASSIGNED", {"engine_version": "synthetic-test"}, path=path)
    saved = tmp_path / "backups" / "alice-assigned.sqlite3"
    backup.create_backup(path, saved)
    db.assign_document("REASSIGNED", bob["id"], admin["id"], admin_token, path=path)
    db.record_recommendation_view("REASSIGNED", bob["id"], bob_token, path=path)
    with db.connection(path) as conn:
        conn.execute("INSERT INTO recommendation_tracking_baseline (document_id) VALUES ('REASSIGNED')")
        conn.execute("DELETE FROM documents WHERE id='MISSING-CURRENT'")
    output = tmp_path / "restore" / "current-grants.sqlite3"
    result = backup.restore_backup(saved, output, authority_database=path)
    reassigned = db.get_document("REASSIGNED", path=output)
    assert reassigned["assigned_to"] == bob["id"]
    assert not db.can_access_document(reassigned, alice, path=output)
    assert db.can_access_document(reassigned, bob, path=output)
    quarantined = db.get_document("MISSING-CURRENT", path=output)
    assert quarantined["assigned_to"] is None and quarantined["status"] == "restored_unverified"
    assert not db.can_access_document(quarantined, alice, path=output)
    assert not any(item["id"] == "MISSING-CURRENT" for item in db.list_claimable_documents(alice, path=output))
    with db.connection(output) as conn:
        assert conn.execute("SELECT 1 FROM recommendation_views WHERE document_id='REASSIGNED' AND user_id=?", (bob["id"],)).fetchone()
        assert conn.execute("SELECT 1 FROM recommendation_tracking_baseline WHERE document_id='REASSIGNED'").fetchone()
        assert conn.execute("SELECT 1 FROM recommendation_tracking_baseline WHERE document_id='MISSING-CURRENT'").fetchone()
    assert result["current_case_assignments_reconciled"] == 2
    assert result["quarantined_cases"] == 1


def test_restore_quarantines_current_inactive_assignee(source, tmp_path):
    path, admin, alice, _ = source
    token, _ = db.create_session(admin["id"], path=path)
    db.insert_document({"id": "INACTIVE", "body": "Synthetic inactive owner example.", "document_date": f"{datetime.now(UTC).year-25}-01-01"}, path=path)
    db.assign_document("INACTIVE", alice["id"], admin["id"], token, path=path)
    saved = tmp_path / "backups" / "before-revocation.sqlite3"
    backup.create_backup(path, saved)
    db.deactivate_regular_user(admin["id"], alice["id"], path=path)
    output = tmp_path / "restore" / "inactive.sqlite3"
    backup.restore_backup(saved, output, authority_database=path)
    document = db.get_document("INACTIVE", path=output)
    assert document["assigned_to"] is None and document["status"] == "restored_unverified"
    assert not db.can_access_document(document, alice, path=output)


def test_cross_uid_database_reads_are_refused_before_sqlite_open(source, monkeypatch, tmp_path):
    path, *_ = source
    monkeypatch.setattr(storage.os, "getuid", lambda: 999999)
    def unexpected_connect(*args, **kwargs):
        pytest.fail("A foreign-identity read could create incorrectly owned WAL sidecars")
    monkeypatch.setattr(backup.sqlite3, "connect", unexpected_connect)
    with pytest.raises(storage.StorageError, match="account"):
        backup.export_audit_checkpoint(path, tmp_path / "external" / "unsafe.json")
