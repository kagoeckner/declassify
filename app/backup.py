"""Consistent private backups, cautious new-path restoration and audit anchors.

Restore requires a separately retained CURRENT account authority. It is not safe
to use the old backup as its own revocation authority. Stop the app before
reconciliation/cutover; an offline tool cannot prove an authority is the newest
copy or prevent later changes after it returns. Nothing here overwrites the live
DB, source backup, or a trusted external checkpoint.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import sqlite3
import time
from contextlib import closing, contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from .storage import create_private_file, read_trusted_checkpoint, validate_private_file


class BackupError(ValueError):
    pass


USER_FIELDS = ("id", "username", "display_name", "role", "password_hash", "active", "created_at")
CHECKPOINT_FORMAT = "declassify-audit-checkpoint-v1"
GENESIS_HASH = "0" * 64


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


@contextmanager
def _read_database(path: Path | str):
    # Even URI mode=ro may create WAL coordination files. Use the DB owner's
    # identity, then let a separate root job copy the exported checkpoint.
    path = validate_private_file(path)
    conn = sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=5)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA query_only=ON")
    try:
        yield conn
    finally:
        conn.close()


def _head(conn: sqlite3.Connection) -> dict[str, Any]:
    row = conn.execute("SELECT sequence,event_hash FROM audit_events ORDER BY sequence DESC LIMIT 1").fetchone()
    if row is None:
        return {"sequence": 0, "event_hash": GENESIS_HASH}
    if type(row["sequence"]) is not int or row["sequence"] < 1 or not isinstance(row["event_hash"], str) or not re.fullmatch(r"[0-9a-f]{64}", row["event_hash"]):
        raise BackupError("The database audit head is malformed")
    return {"sequence": row["sequence"], "event_hash": row["event_hash"]}


def _assert_audit_chain(conn: sqlite3.Connection) -> None:
    """Reuse the existing audit format; this is not a signature or new trust root."""
    from .db import canonical_json
    previous = GENESIS_HASH
    try:
        for sequence, row in enumerate(conn.execute("SELECT * FROM audit_events ORDER BY sequence"), start=1):
            event = {
                "sequence": row["sequence"], "timestamp": row["timestamp"], "actor": row["actor"],
                "event_type": row["event_type"], "object_type": row["object_type"], "object_id": row["object_id"],
                "details": json.loads(row["details_json"]), "previous_hash": row["previous_hash"],
            }
            calculated = hashlib.sha256(canonical_json(event).encode("utf-8")).hexdigest()
            if row["sequence"] != sequence or row["previous_hash"] != previous or row["event_hash"] != calculated:
                raise BackupError("The database audit chain failed its internal consistency check")
            previous = row["event_hash"]
    except (ValueError, TypeError, KeyError):
        raise BackupError("The database audit chain failed its internal consistency check") from None


def _matches(conn: sqlite3.Connection, checkpoint: dict[str, Any]) -> bool:
    sequence, event_hash = checkpoint.get("sequence"), checkpoint.get("event_hash")
    if type(sequence) is not int or sequence < 0 or not isinstance(event_hash, str) or not re.fullmatch(r"[0-9a-f]{64}", event_hash):
        raise BackupError("The audit checkpoint is malformed")
    if sequence == 0:
        return event_hash == GENESIS_HASH
    row = conn.execute("SELECT event_hash FROM audit_events WHERE sequence=?", (sequence,)).fetchone()
    return bool(row and row["event_hash"] == event_hash)


def _json_file(path: Path | str, value: dict[str, Any]) -> Path:
    path = create_private_file(path)
    descriptor = os.open(path, os.O_WRONLY | os.O_NOFOLLOW | os.O_CLOEXEC)
    with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
        json.dump(value, handle, indent=2, ensure_ascii=False, allow_nan=False)
        handle.write("\n")
        handle.flush()
        os.fsync(handle.fileno())
    return path


def _hash(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(131072), b""):
            digest.update(block)
    return digest.hexdigest()


def _new_target(path: Path | str) -> Path:
    path = Path(path)
    if any(Path(str(path) + suffix).exists() or Path(str(path) + suffix).is_symlink() for suffix in ("-wal", "-shm", "-journal")):
        raise BackupError("The new target has existing SQLite sidecars; choose another path")
    return create_private_file(path)


def _copy(source: sqlite3.Connection, target: sqlite3.Connection, maximum_seconds: float = 30) -> None:
    deadline = time.monotonic() + maximum_seconds
    def progress(status, remaining, total):
        if time.monotonic() >= deadline:
            raise BackupError("The database snapshot exceeded its time limit")
    source.backup(target, pages=128, progress=progress, sleep=0.02)
    target.execute("PRAGMA journal_mode=DELETE")
    checked = target.execute("PRAGMA quick_check").fetchall()
    if len(checked) != 1 or checked[0][0] != "ok":
        raise BackupError("The copied database failed its integrity check")


def create_backup(database: Path | str, output: Path | str) -> dict[str, Any]:
    """Use SQLite's online backup API, including committed open-WAL content."""
    with _read_database(database) as source:
        output = _new_target(output)
        try:
            with closing(sqlite3.connect(output)) as target:
                target.row_factory = sqlite3.Row
                _copy(source, target)
                _assert_audit_chain(target)
                checkpoint = _head(target)
            manifest = {
                "format": "declassify-sqlite-backup-v1", "created_at_utc": _now(),
                "backup_sha256": _hash(output), "audit_checkpoint": checkpoint,
                "contains_plaintext_application_content": True,
                "integrity_scope": "Snapshot checksum and audit head; not a signature or proof against a host administrator.",
            }
            _json_file(str(output) + ".manifest.json", manifest)
        except Exception:
            output.unlink(missing_ok=True)
            raise
    return {"output": str(output), "manifest": str(output) + ".manifest.json", **manifest}


def export_audit_checkpoint(database: Path | str, output: Path | str) -> dict[str, Any]:
    """Export a new anchor; place it under independent custody to trust it later."""
    with _read_database(database) as source:
        _assert_audit_chain(source)
        checkpoint = {"format": CHECKPOINT_FORMAT, "created_at_utc": _now(), **_head(source)}
    _json_file(output, checkpoint)
    return checkpoint


def _load_checkpoint(path: Path | str) -> dict[str, Any]:
    try:
        value = json.loads(read_trusted_checkpoint(path))
    except (UnicodeError, ValueError):
        raise BackupError("The trusted checkpoint is not valid JSON") from None
    if not isinstance(value, dict) or value.get("format") != CHECKPOINT_FORMAT:
        raise BackupError("The trusted checkpoint format is unknown")
    return value


def verify_audit_checkpoint(database: Path | str, checkpoint_file: Path | str) -> dict[str, Any]:
    """Check only the external anchor; this does not replace full chain checks."""
    checkpoint = _load_checkpoint(checkpoint_file)
    with _read_database(database) as source:
        _assert_audit_chain(source)
        matches = _matches(source, checkpoint)
        current = _head(source)
    return {
        "matches": matches, "checkpoint_sequence": checkpoint["sequence"],
        "current_sequence": current["sequence"],
        "verified_through_sequence": checkpoint["sequence"] if matches else None,
        "later_events_not_independently_anchored": max(0, current["sequence"] - checkpoint["sequence"]) if matches else None,
        "chain_valid": True,
        "scope": "Internal chain consistency plus an operator-designated external anchor; no claim of immutable storage or database-content integrity.",
    }


def _users(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    return [dict(row) for row in conn.execute("SELECT " + ",".join(USER_FIELDS) + " FROM users").fetchall()]


def restore_backup(
    backup: Path | str,
    output: Path | str,
    *,
    authority_database: Path | str,
    authority_checkpoint: Path | str | None = None,
) -> dict[str, Any]:
    """Restore into a NEW path with current authentication state and no sessions.

    The designated current authority must remain quiescent through operator
    cutover. A data_version change during this operation causes refusal. Its
    absence is not proof of freshness; independently held audit anchors help
    detect rollback of that authority. Without the authority, restore refuses.
    """
    if not authority_database:
        raise BackupError("A current authority database is required for revocation reconciliation")
    backup_path = validate_private_file(backup)
    authority_path = validate_private_file(authority_database)
    if backup_path == authority_path:
        raise BackupError("An old backup cannot serve as its own current account authority")
    manifest_path = validate_private_file(str(backup_path) + ".manifest.json")
    manifest = json.loads(read_trusted_checkpoint(manifest_path))
    if not isinstance(manifest, dict) or manifest.get("format") != "declassify-sqlite-backup-v1" or manifest.get("backup_sha256") != _hash(backup_path):
        raise BackupError("The backup does not match its recorded snapshot checksum")
    with _read_database(backup_path) as saved, _read_database(authority_path) as authority:
        version = authority.execute("PRAGMA data_version").fetchone()[0]
        authority.execute("BEGIN")
        _assert_audit_chain(saved)
        _assert_audit_chain(authority)
        current_head = _head(authority)
        if authority_checkpoint is not None and not _matches(authority, _load_checkpoint(authority_checkpoint)):
            raise BackupError("The current authority does not match its trusted external audit checkpoint")
        saved_head = _head(saved)
        if saved_head != manifest.get("audit_checkpoint") or not _matches(authority, saved_head):
            raise BackupError("The backup audit history is not a prefix of the current authority")
        current_users = _users(authority)
        saved_users = _users(saved)
        current_documents = {row["id"]: dict(row) for row in authority.execute("SELECT id,assigned_to,status FROM documents")}
        authority_tables = {row["name"] for row in authority.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        current_views = list(authority.execute("SELECT document_id,user_id,viewed_at FROM recommendation_views")) if "recommendation_views" in authority_tables else []
        current_baseline = {row[0] for row in authority.execute("SELECT document_id FROM recommendation_tracking_baseline")} if "recommendation_tracking_baseline" in authority_tables else set()
        by_id = {user["id"]: user for user in current_users}
        by_name = {user["username"].casefold(): user for user in current_users}
        for user in saved_users:
            current_id = by_id.get(user["id"])
            current_name = by_name.get(user["username"].casefold())
            if current_id and current_id["username"] != user["username"] or current_name and current_name["id"] != user["id"]:
                raise BackupError("User identity IDs or names conflict; offline reconciliation is required")
        output = _new_target(output)
        try:
            with closing(sqlite3.connect(output)) as target:
                target.row_factory = sqlite3.Row
                _copy(saved, target)
                target.execute("PRAGMA foreign_keys=ON")
                target.execute("BEGIN IMMEDIATE")
                target.execute("UPDATE users SET active=0,password_hash=''")
                for user in current_users:
                    existing = target.execute("SELECT 1 FROM users WHERE id=?", (user["id"],)).fetchone()
                    if existing:
                        target.execute("UPDATE users SET " + ",".join(name + "=?" for name in USER_FIELDS[1:]) + " WHERE id=?", tuple(user[name] for name in USER_FIELDS[1:]) + (user["id"],))
                    else:
                        target.execute("INSERT INTO users (" + ",".join(USER_FIELDS) + ") VALUES (" + ",".join("?" for _ in USER_FIELDS) + ")", tuple(user[name] for name in USER_FIELDS))
                restored_document_ids = {row[0] for row in target.execute("SELECT id FROM documents")}
                quarantined = set()
                for document_id in restored_document_ids:
                    current_document = current_documents.get(document_id)
                    assignee = by_id.get(current_document["assigned_to"]) if current_document else None
                    if not assignee or not assignee["active"] or assignee["role"] != "analyst":
                        target.execute("UPDATE documents SET assigned_to=NULL,status='restored_unverified' WHERE id=?", (document_id,))
                        quarantined.add(document_id)
                    else:
                        target.execute("UPDATE documents SET assigned_to=? WHERE id=?", (assignee["id"], document_id))
                target.execute("""CREATE TABLE IF NOT EXISTS recommendation_views (
                    document_id TEXT NOT NULL REFERENCES documents(id), user_id INTEGER NOT NULL REFERENCES users(id),
                    viewed_at TEXT NOT NULL, PRIMARY KEY(document_id,user_id))""")
                target.execute("""CREATE TABLE IF NOT EXISTS recommendation_tracking_baseline (
                    document_id TEXT PRIMARY KEY REFERENCES documents(id) ON DELETE CASCADE)""")
                for view in current_views:
                    if view["document_id"] in restored_document_ids:
                        target.execute("""INSERT INTO recommendation_views (document_id,user_id,viewed_at) VALUES (?,?,?)
                            ON CONFLICT(document_id,user_id) DO UPDATE SET viewed_at=MIN(viewed_at,excluded.viewed_at)""",
                            (view["document_id"], view["user_id"], view["viewed_at"]))
                baseline = current_baseline | quarantined
                if not {"recommendation_views", "recommendation_tracking_baseline"}.issubset(authority_tables):
                    baseline |= restored_document_ids
                target.executemany("INSERT OR IGNORE INTO recommendation_tracking_baseline (document_id) VALUES (?)",
                                   ((document_id,) for document_id in baseline & restored_document_ids))
                sessions = target.execute("DELETE FROM sessions").rowcount
                from .db import _append_audit
                _append_audit(
                    target, actor="operator", event_type="DATABASE_RESTORED", object_type="system", object_id="restore",
                    details={"backup_sha256": manifest["backup_sha256"], "authority_audit_head": current_head,
                             "sessions_invalidated": sessions, "current_identities_reconciled": len(current_users),
                             "current_case_assignments_reconciled": len(restored_document_ids), "quarantined_cases": len(quarantined),
                             "external_checkpoint_not_reissued": True},
                )
                if target.execute("PRAGMA foreign_key_check").fetchone() is not None:
                    raise BackupError("Restored references failed their consistency check")
                target.commit()
            authority.rollback()
            if authority.execute("PRAGMA data_version").fetchone()[0] != version:
                raise BackupError("The current authority changed during restore; stop the app and retry")
        except Exception:
            output.unlink(missing_ok=True)
            raise
    return {
        "output": str(output), "sessions_invalidated": sessions, "current_identities_reconciled": len(current_users),
        "current_case_assignments_reconciled": len(restored_document_ids), "quarantined_cases": len(quarantined),
        "authority_audit_head": current_head, "audit_checkpoint_requires_operator_review": True,
        "notice": "Restored data is an older snapshot. Current authentication state was reconciled; review external audit rollback flags before cutover. No trusted checkpoint was replaced.",
    }
