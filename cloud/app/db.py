"""SQLite persistence and tamper-evident audit events.

The database is intentionally small enough to inspect during a class demonstration,
while preserving the workflow invariants that matter in a production design.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
import sqlite3
import unicodedata
from contextlib import contextmanager
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any, Iterator

from . import storage
from .declassification import assessment_block_reason, eligible_for_review, review_packet, strict_record_date, timeline_for, work_admissible
from .security import hash_password, new_token, secure_compare, token_digest, verify_password
from .settings import PROJECT_ROOT, settings


GENESIS_HASH = "0" * 64
USER_PUBLIC_COLUMNS = "id, username, display_name, role, active, created_at"
GENERATION_TEXT_LIMITS = {
    "document_id": 256, "excerpt": 1200, "question": 200, "prompt": 6000,
    "model": 256, "model_revision": 256, "output": 6000, "request_id": 128,
}
GENERATION_ERROR_CODES = frozenset({"busy", "unavailable", "timeout", "invalid_response"})
JSON_FIELDS = {
    "equity_agencies",
    "markings",
    "content_signals",
    "release_review",
    "prior_declassification",
}


def utc_now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def canonical_json(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


@contextmanager
def connection(path: Path | str | None = None) -> Iterator[sqlite3.Connection]:
    db_path = storage.prepare_database_path(Path(path or settings.database_path))
    conn = sqlite3.connect(db_path, timeout=10)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode = WAL")
    try:
        storage.prepare_database_path(db_path)
        yield conn
        storage.prepare_database_path(db_path)
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT NOT NULL UNIQUE,
    display_name TEXT NOT NULL,
    role TEXT NOT NULL CHECK (role IN ('analyst', 'supervisor', 'admin')),
    password_hash TEXT NOT NULL,
    active INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS sessions (
    token_hash TEXT PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    csrf_token TEXT NOT NULL,
    created_at TEXT NOT NULL,
    expires_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS documents (
    id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    body TEXT NOT NULL,
    document_date TEXT,
    classification TEXT NOT NULL DEFAULT 'UNKNOWN',
    originating_agency TEXT,
    equity_agencies TEXT NOT NULL DEFAULT '[]',
    markings TEXT NOT NULL DEFAULT '[]',
    permanent_historical_value INTEGER,
    review_type TEXT NOT NULL DEFAULT 'systematic',
    prior_declassification TEXT,
    content_signals TEXT NOT NULL DEFAULT '[]',
    release_review TEXT NOT NULL DEFAULT '{}',
    metadata_json TEXT NOT NULL DEFAULT '{}',
    source_type TEXT NOT NULL,
    content_sha256 TEXT NOT NULL,
    guide_profile TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'new',
    assigned_to INTEGER REFERENCES users(id),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS recommendations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    document_id TEXT NOT NULL UNIQUE REFERENCES documents(id) ON DELETE CASCADE,
    engine_version TEXT NOT NULL,
    result_json TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS recommendation_views (
    document_id TEXT NOT NULL REFERENCES documents(id),
    user_id INTEGER NOT NULL REFERENCES users(id),
    viewed_at TEXT NOT NULL,
    PRIMARY KEY (document_id, user_id)
);

CREATE TABLE IF NOT EXISTS recommendation_tracking_baseline (
    document_id TEXT PRIMARY KEY REFERENCES documents(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS assessments (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    document_id TEXT NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    user_id INTEGER NOT NULL REFERENCES users(id),
    assessment TEXT NOT NULL,
    rationale TEXT NOT NULL,
    created_at TEXT NOT NULL,
    UNIQUE(document_id, user_id)
);

CREATE TABLE IF NOT EXISTS decisions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    document_id TEXT NOT NULL REFERENCES documents(id),
    user_id INTEGER NOT NULL REFERENCES users(id),
    action TEXT NOT NULL,
    rationale TEXT NOT NULL,
    redactions_json TEXT NOT NULL DEFAULT '[]',
    finding_ids_json TEXT NOT NULL DEFAULT '[]',
    disposition TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS supervisor_reviews (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    decision_id INTEGER NOT NULL UNIQUE REFERENCES decisions(id),
    supervisor_id INTEGER NOT NULL REFERENCES users(id),
    outcome TEXT NOT NULL CHECK (outcome IN ('concur', 'return')),
    rationale TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS generated_answers (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    owner_id INTEGER NOT NULL REFERENCES users(id),
    document_id TEXT NOT NULL REFERENCES documents(id),
    excerpt TEXT NOT NULL,
    question TEXT NOT NULL,
    prompt TEXT NOT NULL,
    model TEXT NOT NULL,
    model_revision TEXT NOT NULL,
    output TEXT NOT NULL,
    generation_settings_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    elapsed_seconds REAL NOT NULL CHECK (elapsed_seconds >= 0),
    request_id TEXT NOT NULL,
    saved_at TEXT
);

CREATE TABLE IF NOT EXISTS generation_attempts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    owner_id INTEGER NOT NULL REFERENCES users(id),
    document_id TEXT NOT NULL REFERENCES documents(id),
    excerpt TEXT NOT NULL,
    question TEXT NOT NULL,
    prompt TEXT NOT NULL,
    model TEXT NOT NULL,
    model_revision TEXT NOT NULL,
    request_session_digest TEXT NOT NULL,
    context_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL,
    finished_at TEXT,
    status TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'completed', 'failed', 'cancelled')),
    answer_id INTEGER REFERENCES generated_answers(id),
    error_code TEXT CHECK (error_code IN ('busy', 'unavailable', 'timeout', 'invalid_response'))
);

CREATE TABLE IF NOT EXISTS audit_events (
    sequence INTEGER PRIMARY KEY,
    timestamp TEXT NOT NULL,
    actor TEXT NOT NULL,
    event_type TEXT NOT NULL,
    object_type TEXT NOT NULL,
    object_id TEXT NOT NULL,
    details_json TEXT NOT NULL,
    previous_hash TEXT NOT NULL,
    event_hash TEXT NOT NULL UNIQUE
);

CREATE TABLE IF NOT EXISTS chat_threads (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    owner_id INTEGER NOT NULL REFERENCES users(id),
    document_id TEXT NOT NULL REFERENCES documents(id),
    body_sha256 TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS chat_turns (
    attempt_id INTEGER PRIMARY KEY REFERENCES generation_attempts(id),
    thread_id INTEGER NOT NULL REFERENCES chat_threads(id)
);

CREATE TABLE IF NOT EXISTS workspace_chat_threads (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    owner_id INTEGER NOT NULL REFERENCES users(id),
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS workspace_chat_turns (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    thread_id INTEGER NOT NULL REFERENCES workspace_chat_threads(id),
    owner_id INTEGER NOT NULL REFERENCES users(id),
    question TEXT NOT NULL,
    prompt TEXT NOT NULL,
    model TEXT NOT NULL,
    model_revision TEXT NOT NULL,
    context_json TEXT NOT NULL,
    request_session_digest TEXT NOT NULL,
    created_at TEXT NOT NULL,
    finished_at TEXT,
    status TEXT NOT NULL DEFAULT 'pending' CHECK(status IN ('pending','completed','failed','cancelled')),
    error_code TEXT,
    output TEXT,
    generation_settings_json TEXT,
    elapsed_seconds REAL,
    request_id TEXT,
    saved_at TEXT
);

CREATE INDEX IF NOT EXISTS idx_documents_status ON documents(status);
CREATE INDEX IF NOT EXISTS idx_documents_assigned_status ON documents(assigned_to, status);
CREATE INDEX IF NOT EXISTS idx_decisions_document ON decisions(document_id);
CREATE INDEX IF NOT EXISTS idx_audit_object ON audit_events(object_type, object_id);
CREATE INDEX IF NOT EXISTS idx_generated_answers_owner_saved ON generated_answers(owner_id, saved_at, id);
CREATE INDEX IF NOT EXISTS idx_generation_attempts_owner_created ON generation_attempts(owner_id, created_at, id);
CREATE INDEX IF NOT EXISTS idx_chat_threads_owner_document ON chat_threads(owner_id, document_id, id);
CREATE INDEX IF NOT EXISTS idx_chat_turns_thread ON chat_turns(thread_id, attempt_id);
CREATE INDEX IF NOT EXISTS idx_workspace_threads_owner ON workspace_chat_threads(owner_id,id);
CREATE INDEX IF NOT EXISTS idx_workspace_turns_thread ON workspace_chat_turns(thread_id,id);
"""


def init_database(path: Path | str | None = None) -> None:
    with connection(path) as conn:
        had_tracking_baseline = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'recommendation_tracking_baseline'"
        ).fetchone() is not None
        conn.executescript(SCHEMA)
        if not had_tracking_baseline:
            # Existing records may have been revealed before tracking existed.
            conn.execute("INSERT OR IGNORE INTO recommendation_tracking_baseline (document_id) SELECT id FROM documents")
        columns = {row["name"] for row in conn.execute("PRAGMA table_info(documents)").fetchall()}
        if "metadata_json" not in columns:
            conn.execute("ALTER TABLE documents ADD COLUMN metadata_json TEXT NOT NULL DEFAULT '{}'")
        attempt_columns = {row["name"] for row in conn.execute("PRAGMA table_info(generation_attempts)").fetchall()}
        if "context_json" not in attempt_columns:
            conn.execute("ALTER TABLE generation_attempts ADD COLUMN context_json TEXT NOT NULL DEFAULT '{}'")


def _append_audit(
    conn: sqlite3.Connection,
    *,
    actor: str,
    event_type: str,
    object_type: str,
    object_id: str,
    details: dict[str, Any] | None = None,
) -> dict[str, Any]:
    last = conn.execute(
        "SELECT sequence, event_hash FROM audit_events ORDER BY sequence DESC LIMIT 1"
    ).fetchone()
    sequence = (last["sequence"] + 1) if last else 1
    previous_hash = last["event_hash"] if last else GENESIS_HASH
    timestamp = utc_now()
    event = {
        "sequence": sequence,
        "timestamp": timestamp,
        "actor": actor,
        "event_type": event_type,
        "object_type": object_type,
        "object_id": str(object_id),
        "details": details or {},
        "previous_hash": previous_hash,
    }
    event_hash = hashlib.sha256(canonical_json(event).encode("utf-8")).hexdigest()
    conn.execute(
        """INSERT INTO audit_events
        (sequence, timestamp, actor, event_type, object_type, object_id,
         details_json, previous_hash, event_hash)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (
            sequence,
            timestamp,
            actor,
            event_type,
            object_type,
            str(object_id),
            canonical_json(details or {}),
            previous_hash,
            event_hash,
        ),
    )
    return {**event, "event_hash": event_hash}


def append_audit(
    *,
    actor: str,
    event_type: str,
    object_type: str,
    object_id: str,
    details: dict[str, Any] | None = None,
    path: Path | str | None = None,
) -> dict[str, Any]:
    with connection(path) as conn:
        conn.execute("BEGIN IMMEDIATE")
        return _append_audit(
            conn,
            actor=actor,
            event_type=event_type,
            object_type=object_type,
            object_id=object_id,
            details=details,
        )


def verify_audit_chain(path: Path | str | None = None) -> dict[str, Any]:
    with connection(path) as conn:
        rows = conn.execute("SELECT * FROM audit_events ORDER BY sequence").fetchall()
    return _verify_audit_rows(rows)


def _verify_audit_rows(rows: list[sqlite3.Row]) -> dict[str, Any]:
    """Verify already-read rows, including rows from an export's single snapshot."""
    previous_hash = GENESIS_HASH
    for expected_sequence, row in enumerate(rows, start=1):
        details = json.loads(row["details_json"])
        event = {
            "sequence": row["sequence"],
            "timestamp": row["timestamp"],
            "actor": row["actor"],
            "event_type": row["event_type"],
            "object_type": row["object_type"],
            "object_id": row["object_id"],
            "details": details,
            "previous_hash": row["previous_hash"],
        }
        calculated = hashlib.sha256(canonical_json(event).encode("utf-8")).hexdigest()
        if row["sequence"] != expected_sequence:
            return {"valid": False, "events": len(rows), "error": "sequence gap", "at": row["sequence"]}
        if row["previous_hash"] != previous_hash:
            return {"valid": False, "events": len(rows), "error": "previous hash mismatch", "at": row["sequence"]}
        if row["event_hash"] != calculated:
            return {"valid": False, "events": len(rows), "error": "event hash mismatch", "at": row["sequence"]}
        previous_hash = row["event_hash"]
    return {"valid": True, "events": len(rows), "head": previous_hash}


def _row_dict(row: sqlite3.Row | None) -> dict[str, Any] | None:
    if row is None:
        return None
    value = dict(row)
    metadata = json.loads(value.pop("metadata_json", "{}") or "{}")
    for field in JSON_FIELDS:
        if field in value:
            try:
                value[field] = json.loads(value[field] or "null")
            except (json.JSONDecodeError, TypeError):
                # Compatibility with early demo databases that stored this as plain text.
                pass
    for field in ("redactions_json", "finding_ids_json", "result_json", "details_json"):
        if field in value:
            value[field.removesuffix("_json") if field.endswith("_json") else field] = json.loads(value.pop(field))
    return {**metadata, **value}


def seed_demo_users(path: Path | str | None = None) -> None:
    if not settings.local_demo:
        return
    demo_users = [
        ("analyst", "Avery Analyst", "analyst", os.getenv("AEGIS_ANALYST_PASSWORD", "analyst-demo-2026")),
        ("supervisor", "Sam Supervisor", "supervisor", os.getenv("AEGIS_SUPERVISOR_PASSWORD", "supervisor-demo-2026")),
        ("admin", "Morgan Administrator", "admin", os.getenv("AEGIS_ADMIN_PASSWORD", "admin-demo-2026")),
    ]
    with connection(path) as conn:
        if conn.execute("SELECT 1 FROM audit_events WHERE event_type='DEMO_RESET' LIMIT 1").fetchone():
            return
        created: list[str] = []
        for username, display_name, role, password in demo_users:
            exists = conn.execute("SELECT 1 FROM users WHERE username = ?", (username,)).fetchone()
            if exists:
                continue
            conn.execute(
                "INSERT INTO users (username, display_name, role, password_hash, created_at) VALUES (?, ?, ?, ?, ?)",
                (username, display_name, role, hash_password(password), utc_now()),
            )
            created.append(username)
        if created:
            _append_audit(
                conn,
                actor="system",
                event_type="DEMO_USERS_SEEDED",
                object_type="system",
                object_id="bootstrap",
                details={"usernames": created, "demo_only": True},
            )


def require_cloud_database(path: Path | str | None = None) -> None:
    """Refuse legacy demo credentials rather than silently reuse or erase them."""
    with connection(path) as conn:
        if conn.execute(
            "SELECT 1 FROM audit_events WHERE event_type = 'DEMO_USERS_SEEDED' LIMIT 1"
        ).fetchone():
            raise ValueError("Cloud mode requires a fresh database; this database contains local demo accounts.")


def _validate_account(
    username: str, password: str, display_name: str | None
) -> tuple[str, str]:
    if not isinstance(username, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,63}", username):
        raise ValueError("Username must contain 1–64 ASCII letters, numbers, underscores, dots or hyphens and start with a letter or number")
    if not isinstance(password, str) or not 12 <= len(password) <= 256 or password.isspace():
        raise ValueError("Password must contain 12–256 characters and cannot be only whitespace")
    if display_name is None:
        display_name = username
    if not isinstance(display_name, str):
        raise ValueError("Display name must be text")
    display_name = display_name.strip()
    if not 1 <= len(display_name) <= 120 or any(
        unicodedata.category(character).startswith("C") for character in display_name
    ):
        raise ValueError("Display name must contain 1–120 characters without control characters")
    return username, display_name


def _require_account_admin(conn: sqlite3.Connection, actor_id: int) -> sqlite3.Row:
    actor = conn.execute(
        "SELECT id, username FROM users WHERE id = ? AND active = 1 AND role = 'admin'",
        (actor_id,),
    ).fetchone()
    if actor is None:
        raise PermissionError("An active administrator account is required")
    return actor


def _insert_account(
    conn: sqlite3.Connection,
    username: str,
    display_name: str,
    role: str,
    password_hash: str,
) -> dict[str, Any]:
    # Keep deleted names reserved so retained workflow/audit identities remain unambiguous.
    if conn.execute(
        "SELECT 1 FROM users WHERE username = ? COLLATE NOCASE", (username,)
    ).fetchone():
        raise ValueError("Username already exists, including deleted accounts")
    cursor = conn.execute(
        "INSERT INTO users (username, display_name, role, password_hash, created_at) VALUES (?, ?, ?, ?, ?)",
        (username, display_name, role, password_hash, utc_now()),
    )
    return dict(conn.execute(
        f"SELECT {USER_PUBLIC_COLUMNS} FROM users WHERE id = ?", (cursor.lastrowid,)
    ).fetchone())


def admin_exists(path: Path | str | None = None) -> bool:
    """An existing administrator, including an inactive one, closes bootstrap."""
    with connection(path) as conn:
        return conn.execute("SELECT 1 FROM users WHERE role = 'admin' LIMIT 1").fetchone() is not None


def create_admin(
    username: str,
    password: str,
    display_name: str | None = None,
    *,
    path: Path | str | None = None,
) -> dict[str, Any]:
    """Bootstrap exactly one administrator, serialized with all account writes."""
    username, display_name = _validate_account(username, password, display_name)
    password_hash = hash_password(password)
    with connection(path) as conn:
        conn.execute("BEGIN IMMEDIATE")
        if conn.execute("SELECT 1 FROM users WHERE role = 'admin' LIMIT 1").fetchone():
            raise ValueError("An administrator already exists; bootstrap is closed")
        user = _insert_account(conn, username, display_name, "admin", password_hash)
        _append_audit(
            conn,
            actor="system",
            event_type="ADMIN_BOOTSTRAPPED",
            object_type="user",
            object_id=str(user["id"]),
            details={"username": username, "role": "admin"},
        )
        return user


def list_users(path: Path | str | None = None) -> list[dict[str, Any]]:
    """List active accounts and retained inactive identities without password hashes."""
    with connection(path) as conn:
        return [dict(row) for row in conn.execute(
            f"SELECT {USER_PUBLIC_COLUMNS} FROM users ORDER BY username COLLATE NOCASE, id"
        ).fetchall()]


def create_regular_user(
    actor_id: int,
    username: str,
    password: str,
    display_name: str | None = None,
    *,
    path: Path | str | None = None,
) -> dict[str, Any]:
    username, display_name = _validate_account(username, password, display_name)
    password_hash = hash_password(password)
    with connection(path) as conn:
        conn.execute("BEGIN IMMEDIATE")
        actor = _require_account_admin(conn, actor_id)
        user = _insert_account(conn, username, display_name, "analyst", password_hash)
        _append_audit(
            conn,
            actor=actor["username"],
            event_type="USER_CREATED",
            object_type="user",
            object_id=str(user["id"]),
            details={"username": username, "role": "analyst"},
        )
        return user


def deactivate_regular_user(
    actor_id: int, user_id: int, *, path: Path | str | None = None
) -> None:
    """Revoke credentials/sessions while retaining workflow and audit attribution."""
    with connection(path) as conn:
        conn.execute("BEGIN IMMEDIATE")
        actor = _require_account_admin(conn, actor_id)
        user = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
        if user is None:
            raise LookupError("Account does not exist")
        if user["role"] != "analyst":
            raise PermissionError("Only regular accounts can be deleted")
        if not user["active"]:
            return
        revoked = conn.execute("DELETE FROM sessions WHERE user_id = ?", (user_id,)).rowcount
        conn.execute("UPDATE users SET active = 0, password_hash = '' WHERE id = ?", (user_id,))
        _append_audit(
            conn,
            actor=actor["username"],
            event_type="USER_DEACTIVATED",
            object_type="user",
            object_id=str(user_id),
            details={"username": user["username"], "sessions_revoked": revoked, "history_retained": True},
        )


def upgrade_password_hash(
    user_id: int,
    expected_hash: str,
    replacement_hash: str,
    *,
    path: Path | str | None = None,
) -> bool:
    """Upgrade a verified hash only while the exact original account is active."""
    if not all(isinstance(value, str) and 1 <= len(value) <= 4096 and "\x00" not in value
               for value in (expected_hash, replacement_hash)):
        raise ValueError("Password hashes must be nonempty encoded strings")
    if expected_hash == replacement_hash:
        return False
    with connection(path) as conn:
        conn.execute("BEGIN IMMEDIATE")
        changed = conn.execute(
            """UPDATE users SET password_hash = ?
            WHERE id = ? AND active = 1 AND password_hash = ?""",
            (replacement_hash, user_id, expected_hash),
        ).rowcount
        if not changed:
            return False
        _append_audit(
            conn,
            actor="system",
            event_type="PASSWORD_HASH_UPGRADED",
            object_type="user",
            object_id=str(user_id),
            details={"user_id": user_id},
        )
        return True


def rotate_admin_password(
    username: str,
    current_password: str,
    new_password: str,
    *,
    path: Path | str | None = None,
) -> dict[str, Any]:
    """Change an existing administrator's proved credential and revoke sessions."""
    _validate_account(username, new_password, None)
    # A password change must never initialize storage or reopen bootstrap.
    database_path = storage.prepare_database_path(Path(path or settings.database_path), create=False)
    with connection(database_path) as conn:
        account = conn.execute(
            "SELECT * FROM users WHERE username = ? AND active = 1 AND role = 'admin'",
            (username,),
        ).fetchone()
    if account is None or not verify_password(current_password, account["password_hash"]):
        raise PermissionError("Current active administrator credentials are required")
    expected_hash = account["password_hash"]
    if verify_password(new_password, expected_hash):
        raise ValueError("Choose a different new password")
    replacement_hash = hash_password(new_password)
    with connection(database_path) as conn:
        conn.execute("BEGIN IMMEDIATE")
        changed = conn.execute(
            """UPDATE users SET password_hash = ?
            WHERE id = ? AND username = ? AND active = 1 AND role = 'admin' AND password_hash = ?""",
            (replacement_hash, account["id"], username, expected_hash),
        ).rowcount
        if changed != 1:
            raise PermissionError("Administrator credentials changed; retry with current credentials")
        revoked = conn.execute("DELETE FROM sessions WHERE user_id = ?", (account["id"],)).rowcount
        _append_audit(
            conn,
            actor=username,
            event_type="ADMIN_PASSWORD_CHANGED",
            object_type="user",
            object_id=str(account["id"]),
            details={"username": username, "sessions_revoked": revoked},
        )
        identity = dict(conn.execute(
            f"SELECT {USER_PUBLIC_COLUMNS} FROM users WHERE id = ?", (account["id"],)
        ).fetchone())
        return {**identity, "revoked_sessions": revoked}


def insert_document(
    document: dict[str, Any], *, actor: str = "system", path: Path | str | None = None
) -> bool:
    body = document.get("body", document.get("text", ""))
    equities = document.get("equity_agencies")
    if equities is None:
        equities = [
            item.get("agency")
            for item in document.get("equities", [])
            if isinstance(item, dict) and item.get("equity_present", True) and item.get("agency")
        ]
    metadata = {
        key: value
        for key, value in document.items()
        if key not in {"body", "text", "expected_screening"}
    }
    digest = hashlib.sha256(body.encode("utf-8")).hexdigest()
    now = utc_now()
    values = (
        document["id"],
        document.get("title") or document["id"],
        body,
        document.get("document_date"),
        document.get("classification", "UNKNOWN"),
        document.get("originating_agency"),
        canonical_json(equities or []),
        canonical_json(document.get("markings", [])),
        None if document.get("permanent_historical_value") is None else int(bool(document.get("permanent_historical_value"))),
        document.get("review_type", "systematic"),
        canonical_json(document.get("prior_declassification")),
        canonical_json(document.get("content_signals", [])),
        canonical_json(document.get("release_review", {})),
        canonical_json(metadata),
        document.get("source_type", "synthetic"),
        digest,
        document.get("guide_profile", settings.guidance_profile),
        document.get("status", "new"),
        now,
        now,
    )
    with connection(path) as conn:
        if conn.execute("SELECT 1 FROM documents WHERE id = ?", (document["id"],)).fetchone():
            return False
        conn.execute(
            """INSERT INTO documents
            (id, title, body, document_date, classification, originating_agency,
             equity_agencies, markings, permanent_historical_value, review_type,
             prior_declassification, content_signals, release_review, metadata_json, source_type,
             content_sha256, guide_profile, status, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            values,
        )
        _append_audit(
            conn,
            actor=actor,
            event_type="DOCUMENT_INGESTED",
            object_type="document",
            object_id=document["id"],
            details={"content_sha256": digest, "source_type": document.get("source_type", "synthetic")},
        )
    return True


def refresh_bundled_demo_document(
    document: dict[str, Any], *, path: Path | str | None = None
) -> bool:
    """Refresh an untouched bundled case when its generated source PDF changes."""
    body = document.get("body", document.get("text", ""))
    digest = hashlib.sha256(body.encode("utf-8")).hexdigest()
    metadata = {
        key: value
        for key, value in document.items()
        if key not in {"body", "text", "expected_screening"}
    }
    with connection(path) as conn:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute(
            "SELECT source_type, status, assigned_to, content_sha256, classification, metadata_json FROM documents WHERE id = ?",
            (document["id"],),
        ).fetchone()
        if (
            not row
            or row["source_type"] != "bundled_text_pdf"
            or row["status"] != "new"
            or row["assigned_to"] is not None
            or conn.execute(
                """SELECT 1 FROM assessments WHERE document_id = ?
                UNION ALL SELECT 1 FROM decisions WHERE document_id = ?
                UNION ALL SELECT 1 FROM generated_answers WHERE document_id = ?
                UNION ALL SELECT 1 FROM generation_attempts WHERE document_id = ?
                UNION ALL SELECT 1 FROM recommendation_views WHERE document_id = ?
                UNION ALL SELECT 1 FROM recommendation_tracking_baseline WHERE document_id = ?
                UNION ALL SELECT 1 FROM audit_events WHERE object_id = ? AND event_type = 'CASE_PREVIEWED'
                AND sequence > COALESCE((SELECT MAX(sequence) FROM audit_events WHERE event_type='DEMO_RESET'),0) LIMIT 1""",
                (document["id"],) * 7,
            ).fetchone() is not None
            or (
                row["content_sha256"] == digest
                and row["classification"] == document["classification"]
                and row["metadata_json"] == canonical_json(metadata)
            )
        ):
            return False
        prior_digest = row["content_sha256"]
        prior_classification = row["classification"]
        conn.execute(
            """UPDATE documents SET
            title = ?, body = ?, document_date = ?, classification = ?, originating_agency = ?,
            equity_agencies = ?, markings = ?, permanent_historical_value = ?, review_type = ?,
            prior_declassification = ?, content_signals = ?, release_review = ?, metadata_json = ?,
            content_sha256 = ?, guide_profile = ?, updated_at = ?
            WHERE id = ?""",
            (
                document.get("title") or document["id"],
                body,
                document.get("document_date"),
                document.get("classification", "UNKNOWN"),
                document.get("originating_agency"),
                canonical_json(document.get("equity_agencies", [])),
                canonical_json(document.get("markings", [])),
                None if document.get("permanent_historical_value") is None else int(bool(document.get("permanent_historical_value"))),
                document.get("review_type", "systematic"),
                canonical_json(document.get("prior_declassification")),
                canonical_json(document.get("content_signals", [])),
                canonical_json(document.get("release_review", {})),
                canonical_json(metadata),
                digest,
                document.get("guide_profile", settings.guidance_profile),
                utc_now(),
                document["id"],
            ),
        )
        _append_audit(
            conn,
            actor="system",
            event_type="BUNDLED_DEMO_DOCUMENT_REFRESHED",
            object_type="document",
            object_id=document["id"],
            details={
                "prior_content_sha256": prior_digest,
                "content_sha256": digest,
                "prior_classification": prior_classification,
                "classification": document.get("classification"),
            },
        )
    return True


def seed_demo_documents(path: Path | str | None = None) -> int:
    """Load the bundled synthetic fixtures independently of demo account seeding."""
    demo_dir = PROJECT_ROOT / "data" / "demo_documents"
    if not demo_dir.exists():
        return 0
    count = 0
    pdf_dir = demo_dir / "pdfs"
    profile_path = pdf_dir / "upload_profiles.json"
    if profile_path.exists():
        from pypdf import PdfReader

        profiles = json.loads(profile_path.read_text(encoding="utf-8"))
        bundled_ids = {profile["record_id"] for profile in profiles.values()}
        for filename, profile in sorted(profiles.items()):
            pdf_path = pdf_dir / filename
            if not pdf_path.exists():
                continue
            text = "\n\n".join((page.extract_text() or "") for page in PdfReader(pdf_path).pages)
            authorities = [
                item.strip()
                for item in profile.get("release_withholding_authorities", "").split(";")
                if item.strip()
            ]
            segregable = {"true": True, "false": False}.get(
                str(profile.get("release_segregable", "unknown")).lower()
            )
            document = {
                "id": profile["record_id"],
                "title": profile["title"],
                "text": text,
                "document_date": profile["document_date"],
                "classification": profile["classification"],
                "original_classification": profile["original_classification"],
                "originating_agency": profile["originating_agency"],
                "reviewing_agency": profile["reviewing_agency"],
                "equity_agencies": [
                    item.strip().upper()
                    for item in profile.get("equity_agencies", "").split(",")
                    if item.strip()
                ],
                "markings": profile.get("markings", [profile["classification"]]),
                "permanent_historical_value": {"true": True, "false": False}.get(str(profile["permanent_historical_value"]).lower()),
                "review_type": profile["review_type"],
                "prior_declassification": {"status": profile["prior_declassification_status"]},
                "content_signals": profile.get("content_signals", []),
                "release_review": {
                    "completed": profile.get("release_review_completed") is True,
                    "has_nonclassification_withholdings": bool(authorities),
                    "nonclassification_withholdings": authorities,
                    "segregable": segregable,
                },
                "state_equity": profile.get("state_equity") is True,
                "equity_review_complete": profile.get("equity_review_complete") is True,
                "other_agency_record": profile.get("other_agency_record") is True,
                "referral_required": profile.get("referral_required") is True,
                "approved_guide_exemption": profile.get("approved_guide_exemption"),
                "retention_recommended": profile.get("retention_recommended") is True,
                "retention_rationale": profile.get("retention_rationale"),
                "classification_basis": profile.get("classification_basis"),
                "record_category": profile.get("record_category"),
                "review_due_date": profile.get("review_due_date"),
                "review_window_years": profile.get("review_window_years", 25),
                "active_review_cohort": profile.get("active_review_cohort") is True,
                "source_type": "bundled_text_pdf",
                "handling_notice": "UNCLASSIFIED // SYNTHETIC TRAINING DATA ONLY",
                "synthetic": True,
                **{key: profile[key] for key in ("corpus_edition", "corpus_active", "review_packet") if key in profile},
            }
            inserted = insert_document(document, actor="system", path=path)
            if not inserted:
                refresh_bundled_demo_document(document, path=path)
            count += int(inserted)
        with connection(path) as conn:
            stale = [row for row in conn.execute("SELECT * FROM documents WHERE source_type = 'bundled_text_pdf'").fetchall()
                     if row["id"] not in bundled_ids and not (_row_dict(row) or {}).get("archived_training_edition")]
            if stale:
                for row in stale:
                    metadata = json.loads(row["metadata_json"] or "{}")
                    metadata.update(archived_training_edition=True, corpus_active=False,
                                    archive_reason="Superseded training edition; original source and recorded review history retained.")
                    conn.execute("UPDATE documents SET metadata_json=?, status=CASE WHEN status='new' THEN 'archived_training' ELSE status END WHERE id=?",
                                 (canonical_json(metadata), row["id"]))
                _append_audit(
                    conn,
                    actor="system",
                    event_type="TRAINING_CORPUS_EDITION_ARCHIVED",
                    object_type="system",
                    object_id="bootstrap",
                    details={"record_ids": [row["id"] for row in stale], "count": len(stale), "source_and_history_preserved": True},
                )
        return count

    for file_path in sorted(demo_dir.glob("*.json")):
        document = json.loads(file_path.read_text(encoding="utf-8"))
        document.setdefault("source_type", "synthetic")
        count += int(insert_document(document, actor="system", path=path))
    return count


def get_user(username: str, path: Path | str | None = None) -> dict[str, Any] | None:
    with connection(path) as conn:
        row = conn.execute("SELECT * FROM users WHERE username = ? AND active = 1", (username,)).fetchone()
    return _row_dict(row)


def create_session(
    user_id: int,
    path: Path | str | None = None,
    *,
    expected_password_hash: str | None = None,
) -> tuple[str, str]:
    token = new_token()
    csrf = new_token(24)
    now = datetime.now(UTC)
    expires = now + timedelta(hours=settings.session_hours)
    with connection(path) as conn:
        conn.execute("BEGIN IMMEDIATE")
        account = conn.execute("SELECT password_hash FROM users WHERE id = ? AND active = 1", (user_id,)).fetchone()
        if account is None:
            raise PermissionError("Account is inactive or unavailable")
        if expected_password_hash is not None and account["password_hash"] != expected_password_hash:
            raise PermissionError("Account credentials changed before sign-in completed")
        conn.execute("DELETE FROM sessions WHERE expires_at < ?", (now.isoformat(timespec="seconds"),))
        conn.execute(
            "INSERT INTO sessions (token_hash, user_id, csrf_token, created_at, expires_at) VALUES (?, ?, ?, ?, ?)",
            (token_digest(token), user_id, csrf, now.isoformat(timespec="seconds"), expires.isoformat(timespec="seconds")),
        )
    return token, csrf


def _session_user(
    conn: sqlite3.Connection, token: str | None
) -> tuple[dict[str, Any] | None, str | None]:
    if not token:
        return None, None
    row = conn.execute(
        """SELECT u.*, s.csrf_token, s.expires_at
        FROM sessions s JOIN users u ON u.id = s.user_id
        WHERE s.token_hash = ? AND s.expires_at > ? AND u.active = 1""",
        (token_digest(token), utc_now()),
    ).fetchone()
    if not row:
        return None, None
    value = dict(row)
    csrf = value.pop("csrf_token")
    value.pop("password_hash", None)
    return value, csrf


def get_session_user(token: str | None, path: Path | str | None = None) -> tuple[dict[str, Any] | None, str | None]:
    with connection(path) as conn:
        return _session_user(conn, token)


def _require_answer_session(conn: sqlite3.Connection, token: str) -> dict[str, Any]:
    user, _ = _session_user(conn, token)
    if user is None:
        raise PermissionError("An active signed-in session is required")
    return user


def _require_session_actor(conn: sqlite3.Connection, user_id: int, token: str) -> dict[str, Any]:
    user = _require_answer_session(conn, token)
    if user["id"] != user_id:
        raise PermissionError("The signed-in account does not match the requested actor")
    return user


def _document_accessible(conn: sqlite3.Connection, document_id: str, user: dict[str, Any]) -> bool:
    return conn.execute(
        """SELECT 1 FROM documents WHERE id = ?
        AND (? IN ('admin', 'supervisor') OR assigned_to = ?)""",
        (document_id, user["role"], user["id"]),
    ).fetchone() is not None


def _current_review_cohort(document: sqlite3.Row) -> bool:
    return work_admissible(_row_dict(document) or {}, datetime.now(UTC).date())


def _work_target(document: dict[str, Any]) -> str | None:
    target = strict_record_date(review_packet(document).get("target_date"))
    return target.isoformat() if target else None


def _work_sort_key(document: dict[str, Any]) -> tuple[str, str, str]:
    due = _work_target(document) or timeline_for(document, datetime.now(UTC).date()).get("due_date")
    return (due or "9999-12-31", document.get("document_date") or "9999-12-31", document["id"])


def _require_document_access(
    conn: sqlite3.Connection, document_id: str, user: dict[str, Any]
) -> sqlite3.Row:
    row = conn.execute("SELECT * FROM documents WHERE id = ?", (document_id,)).fetchone()
    if row is None or (user["role"] not in {"admin", "supervisor"} and row["assigned_to"] != user["id"]):
        raise LookupError("Document not available")
    return row


def can_access_document(
    document: dict[str, Any], user: dict[str, Any], *, path: Path | str | None = None
) -> bool:
    """Resolve current server-side role/assignment; supplied role fields are not trusted."""
    if not isinstance(document, dict) or not isinstance(user, dict):
        return False
    with connection(path) as conn:
        current = conn.execute(
            f"SELECT {USER_PUBLIC_COLUMNS} FROM users WHERE id = ? AND active = 1", (user.get("id"),)
        ).fetchone()
        return bool(current and _document_accessible(conn, document.get("id"), dict(current)))


def get_case_preview(
    document_id: str, user_id: int, session_token: str, *, path: Path | str | None = None
) -> dict[str, Any]:
    """Authorize a read-only look at currently available work without reserving it.

    Availability, current identity and the preview audit entry share a transaction.
    Assigned-case permissions remain unchanged outside this dedicated read path.
    """
    with connection(path) as conn:
        conn.execute("BEGIN IMMEDIATE")
        user = _require_session_actor(conn, user_id, session_token)
        if user["role"] != "analyst":
            raise PermissionError("Only an analyst can preview unassigned work")
        document = conn.execute("SELECT * FROM documents WHERE id = ?", (document_id,)).fetchone()
        if document is None:
            raise LookupError("Document not available")
        if not _current_review_cohort(document):
            raise LookupError("Document not available")
        if document["assigned_to"] == user_id:
            return {"document": _row_dict(document), "already_claimed": True}
        if document["assigned_to"] is not None or document["status"] != "new" or conn.execute(
            "SELECT 1 FROM assessments WHERE document_id = ? UNION ALL SELECT 1 FROM decisions WHERE document_id = ? LIMIT 1",
            (document_id, document_id),
        ).fetchone():
            raise LookupError("Document not available")
        _append_audit(
            conn, actor=user["username"], event_type="CASE_PREVIEWED", object_type="document", object_id=document_id,
            details={"assignment_changed": False},
        )
        return {"document": _row_dict(document), "already_claimed": False}


def claim_document(
    document_id: str, user_id: int, session_token: str, *, path: Path | str | None = None
) -> dict[str, Any]:
    """Atomically claim a new, unassigned case without disclosing other assignments."""
    with connection(path) as conn:
        conn.execute("BEGIN IMMEDIATE")
        user = _require_session_actor(conn, user_id, session_token)
        if user["role"] != "analyst":
            raise PermissionError("Only an analyst can claim a document")
        document = conn.execute("SELECT * FROM documents WHERE id = ?", (document_id,)).fetchone()
        if document is None or not _current_review_cohort(document) or document["assigned_to"] not in (None, user_id):
            raise LookupError("Document not available")
        if document["assigned_to"] == user_id:
            return _row_dict(document)  # type: ignore[return-value]
        if document["status"] != "new" or conn.execute(
            "SELECT 1 FROM assessments WHERE document_id = ? UNION ALL SELECT 1 FROM decisions WHERE document_id = ? LIMIT 1",
            (document_id, document_id),
        ).fetchone():
            raise ValueError("Only a new document without review history can be claimed")
        conn.execute("UPDATE documents SET assigned_to = ?, updated_at = ? WHERE id = ?", (user_id, utc_now(), document_id))
        _append_audit(
            conn, actor=user["username"], event_type="CASE_CLAIMED", object_type="document", object_id=document_id,
            details={"assigned_to": user_id},
        )
        return _row_dict(conn.execute("SELECT * FROM documents WHERE id = ?", (document_id,)).fetchone())  # type: ignore[return-value]


def next_review_document(
    user_id: int,
    session_token: str,
    *,
    excluding: str | None = None,
    claim_unassigned: bool = True,
    path: Path | str | None = None,
) -> str | None:
    """Open pending assigned work first, otherwise atomically claim one case.

    Selection and assignment share the same write transaction, so duplicate
    navigation requests reuse newly assigned work instead of reserving two cases.
    Only analysts claim; supervisors and administrators navigate visible work.
    Starting a prepared queue disables the unassigned-case fallback.
    """
    def openable_current_cohort(document: sqlite3.Row) -> bool:
        return _current_review_cohort(document)

    with connection(path) as conn:
        conn.execute("BEGIN IMMEDIATE")
        user = _require_session_actor(conn, user_id, session_token)
        if excluding is not None:
            current = _require_document_access(conn, excluding, user)
            if not eligible_for_review(_row_dict(current) or {}, datetime.now(UTC).date()):
                raise LookupError("Document not available")

        clauses = [
            "d.status = 'new'",
            "NOT EXISTS (SELECT 1 FROM assessments a WHERE a.document_id = d.id)",
            "NOT EXISTS (SELECT 1 FROM decisions x WHERE x.document_id = d.id)",
        ]
        parameters: list[Any] = []
        if excluding is not None:
            clauses.append("d.id != ?")
            parameters.append(excluding)

        def select_case(ownership_clause: str, ownership_parameters: list[Any]) -> str | None:
            rows = conn.execute(
                f"""SELECT d.* FROM documents d
                WHERE {' AND '.join(clauses)} AND {ownership_clause}
                ORDER BY d.document_date, d.id""",
                parameters + ownership_parameters,
            )
            # Match the review page's date parser. A timestamp can pass SQLite's
            # year filter but cannot be opened by that date-only route.
            candidates = [_row_dict(row) for row in rows if openable_current_cohort(row)]
            return min(candidates, key=_work_sort_key)["id"] if candidates else None

        if user["role"] == "analyst":
            assigned = select_case("d.assigned_to = ?", [user_id])
        else:
            assigned = select_case("1 = 1", [])
        if assigned is not None or user["role"] != "analyst" or not claim_unassigned:
            return assigned

        selected = select_case("d.assigned_to IS NULL", [])
        if selected is None:
            return None
        changed = conn.execute(
            """UPDATE documents SET assigned_to = ?, updated_at = ?
            WHERE id = ? AND assigned_to IS NULL AND status = 'new'""",
            (user_id, utc_now(), selected),
        ).rowcount
        if changed != 1:
            raise LookupError("Document no longer available")
        _append_audit(
            conn, actor=user["username"], event_type="CASE_CLAIMED",
            object_type="document", object_id=selected,
            details={"assigned_to": user_id, "selection": "next_available"},
        )
        return selected


def assign_document(
    document_id: str,
    analyst_id: int,
    actor_user_id: int,
    session_token: str,
    *,
    path: Path | str | None = None,
) -> dict[str, Any]:
    with connection(path) as conn:
        conn.execute("BEGIN IMMEDIATE")
        actor = _require_session_actor(conn, actor_user_id, session_token)
        if actor["role"] != "admin":
            raise PermissionError("An active administrator is required to assign a document")
        if type(analyst_id) is not int or not 1 <= analyst_id <= 2**63 - 1:
            raise ValueError("Assign the document to an active regular analyst")
        document = conn.execute("SELECT * FROM documents WHERE id = ?", (document_id,)).fetchone()
        if document is None:
            raise LookupError("Document not available")
        if not _current_review_cohort(document):
            raise ValueError("Archived or unresolved-intake documents cannot be newly assigned; consult their preserved history.")
        if not conn.execute("SELECT 1 FROM users WHERE id = ? AND role = 'analyst' AND active = 1", (analyst_id,)).fetchone():
            raise ValueError("Assign the document to an active regular analyst")
        if document["assigned_to"] != analyst_id:
            conn.execute("UPDATE documents SET assigned_to = ?, updated_at = ? WHERE id = ?", (analyst_id, utc_now(), document_id))
            _append_audit(
                conn, actor=actor["username"], event_type="CASE_ASSIGNED", object_type="document", object_id=document_id,
                details={"previous_assignee": document["assigned_to"], "assigned_to": analyst_id},
            )
        return _row_dict(conn.execute("SELECT * FROM documents WHERE id = ?", (document_id,)).fetchone())  # type: ignore[return-value]


def recommendation_was_presented(document_id: str, user_id: int, *, path: Path | str | None = None) -> bool:
    """Use server presentation history when restoring an analyst's form."""
    with connection(path) as conn:
        return conn.execute(
            "SELECT 1 FROM recommendation_views WHERE document_id = ? AND user_id = ?",
            (document_id, user_id),
        ).fetchone() is not None


def recommendation_in_use(document_id: str, *, path: Path | str | None = None) -> bool:
    """A recorded presentation or assessment freezes its advisory snapshot."""
    with connection(path) as conn:
        return conn.execute(
            """SELECT 1 FROM recommendation_views WHERE document_id = ?
            UNION ALL SELECT 1 FROM assessments WHERE document_id = ?
            UNION ALL SELECT 1 FROM recommendation_tracking_baseline WHERE document_id = ?
            UNION ALL SELECT 1 FROM decisions WHERE document_id = ? LIMIT 1""",
            (document_id,) * 4,
        ).fetchone() is not None


def record_recommendation_view(
    document_id: str, user_id: int, session_token: str, *, path: Path | str | None = None
) -> None:
    """Record server presentation, not a claim that the human actually read it."""
    with connection(path) as conn:
        conn.execute("BEGIN IMMEDIATE")
        user = _require_session_actor(conn, user_id, session_token)
        _require_document_access(conn, document_id, user)
        _record_recommendation_presentation(conn, document_id, user)


def _record_recommendation_presentation(
    conn: sqlite3.Connection, document_id: str, user: dict[str, Any]
) -> None:
    """Record support after the caller validates the current actor and case access."""
    if not conn.execute("SELECT 1 FROM recommendations WHERE document_id = ?", (document_id,)).fetchone():
        raise LookupError("Recommendation not available")
    inserted = conn.execute(
        "INSERT OR IGNORE INTO recommendation_views (document_id, user_id, viewed_at) VALUES (?, ?, ?)",
        (document_id, user["id"], utc_now()),
    ).rowcount
    if inserted:
        _append_audit(
            conn, actor=user["username"], event_type="RECOMMENDATION_PRESENTED", object_type="document", object_id=document_id,
            details={"user_id": user["id"], "basis": "server_response_prepared"},
        )


def _answer_dict(row: sqlite3.Row) -> dict[str, Any]:
    answer = dict(row)
    answer["generation_settings"] = json.loads(answer.pop("generation_settings_json"))
    return answer


def _validate_generation_text(fields: dict[str, str], *, chat=False) -> None:
    for name, value in fields.items():
        maximum = 1000 if chat and name == "question" else GENERATION_TEXT_LIMITS[name]
        if not isinstance(value, str) or not value.strip() or len(value) > maximum or "\x00" in value:
            raise ValueError(f"{name} must contain 1–{maximum} characters without null characters")


def _attempt_dict(row: sqlite3.Row) -> dict[str, Any]:
    attempt = dict(row)
    attempt.pop("request_session_digest", None)
    attempt["context"] = json.loads(attempt.pop("context_json", "{}"))
    return attempt


def _chat_document(conn: sqlite3.Connection, document_id: str, user: dict[str, Any]) -> sqlite3.Row:
    document = _require_document_access(conn, document_id, user)
    if document["source_type"] not in {"synthetic", "bundled_text_pdf"} or not _current_review_cohort(document):
        raise LookupError("Document not available for chat")
    return document


def _body_digest(document: sqlite3.Row) -> str:
    return hashlib.sha256(document["body"].encode("utf-8")).hexdigest()


def _chat_thread(conn, thread_id, document, user):
    if type(thread_id) is not int or not 1 <= thread_id <= 2**63 - 1:
        raise LookupError("Conversation not found")
    thread = conn.execute(
        "SELECT * FROM chat_threads WHERE id=? AND owner_id=? AND document_id=? AND body_sha256=?",
        (thread_id, user["id"], document["id"], _body_digest(document)),
    ).fetchone()
    if thread is None:
        raise LookupError("Conversation not found")
    return thread


def _chat_source_matches(source, document, excerpt):
    if not isinstance(source, dict):
        return False
    start, end = source.get("start"), source.get("end")
    return (source.get("document_id") == document["id"] and source.get("body_sha256") == _body_digest(document)
            and type(start) is int and type(end) is int and 0 <= start < end <= len(document["body"])
            and source.get("excerpt") == excerpt == document["body"][start:end])


def create_chat_thread(session_token: str, document_id: str, *, path=None) -> dict[str, Any]:
    """Create only an owned conversation on the currently accessible source body."""
    with connection(path) as conn:
        conn.execute("BEGIN IMMEDIATE")
        user = _require_answer_session(conn, session_token)
        document = _chat_document(conn, document_id, user)
        cursor = conn.execute(
            "INSERT INTO chat_threads (owner_id,document_id,body_sha256,created_at) VALUES (?,?,?,?)",
            (user["id"], document_id, _body_digest(document), utc_now()),
        )
        thread = dict(conn.execute("SELECT * FROM chat_threads WHERE id=?", (cursor.lastrowid,)).fetchone())
        _append_audit(conn, actor=user["username"], event_type="CHAT_THREAD_CREATED", object_type="chat_thread",
                      object_id=str(thread["id"]), details={"document_id": document_id})
        return thread


def get_chat_state(session_token: str, document_id: str, thread_id: int | None = None, *, path=None) -> dict[str, Any]:
    """Return only this actor's conversations while the exact source is accessible."""
    with connection(path) as conn:
        conn.execute("BEGIN")
        user = _require_answer_session(conn, session_token)
        document = _chat_document(conn, document_id, user)
        rows = conn.execute(
            """SELECT t.*,COALESCE(MAX(g.created_at),t.created_at) AS updated_at,
            (SELECT question FROM generation_attempts g2 JOIN chat_turns c2 ON c2.attempt_id=g2.id
             WHERE c2.thread_id=t.id ORDER BY g2.id LIMIT 1) AS title
            FROM chat_threads t LEFT JOIN chat_turns c ON c.thread_id=t.id
            LEFT JOIN generation_attempts g ON g.id=c.attempt_id
            WHERE t.owner_id=? AND t.document_id=? AND t.body_sha256=?
            GROUP BY t.id ORDER BY updated_at DESC,t.id DESC""",
            (user["id"], document_id, _body_digest(document)),
        ).fetchall()
        threads = [{**dict(row), "title": (row["title"] or "New conversation")[:80]} for row in rows]
        if thread_id is None and threads:
            thread_id = threads[0]["id"]
        selected, turns = None, []
        if thread_id is not None:
            _chat_thread(conn, thread_id, document, user)
            selected = next(item for item in threads if item["id"] == thread_id)
            for row in conn.execute(
                """SELECT g.* FROM generation_attempts g JOIN chat_turns c ON c.attempt_id=g.id
                WHERE c.thread_id=? AND g.owner_id=? AND g.document_id=? ORDER BY g.id""",
                (thread_id, user["id"], document_id),
            ).fetchall():
                turn = _attempt_dict(row)
                answer = conn.execute("SELECT * FROM generated_answers WHERE id=? AND owner_id=? AND document_id=?",
                                      (turn["answer_id"], user["id"], document_id)).fetchone()
                turn["answer"] = _answer_dict(answer) if answer is not None and turn["status"] == "completed" else None
                turns.append(turn)
        return {"user_id": user["id"], "document": _row_dict(document), "threads": threads,
                "thread": selected, "turns": turns}


def _workspace_thread(conn, user, thread_id):
    if type(thread_id) is not int or not 1 <= thread_id <= 2**63 - 1:
        raise LookupError("Conversation not found")
    row = conn.execute("SELECT * FROM workspace_chat_threads WHERE id=? AND owner_id=?", (thread_id, user["id"])).fetchone()
    if row is None:
        raise LookupError("Conversation not found")
    return row


def create_workspace_chat_thread(session_token, *, path=None):
    with connection(path) as conn:
        conn.execute("BEGIN IMMEDIATE")
        user = _require_answer_session(conn, session_token)
        cursor = conn.execute("INSERT INTO workspace_chat_threads(owner_id,created_at) VALUES (?,?)", (user["id"], utc_now()))
        row = dict(conn.execute("SELECT * FROM workspace_chat_threads WHERE id=?", (cursor.lastrowid,)).fetchone())
        _append_audit(conn, actor=user["username"], event_type="WORKSPACE_CHAT_CREATED", object_type="workspace_chat_thread", object_id=str(row["id"]))
        return row


def get_workspace_chat_state(session_token, thread_id=None, *, path=None):
    """Workspace chat deliberately reads no document/assignment tables."""
    with connection(path) as conn:
        conn.execute("BEGIN")
        user = _require_answer_session(conn, session_token)
        rows = conn.execute(
            """SELECT t.*,COALESCE(MAX(m.created_at),t.created_at) AS updated_at,
            (SELECT question FROM workspace_chat_turns m2 WHERE m2.thread_id=t.id ORDER BY id LIMIT 1) AS title
            FROM workspace_chat_threads t LEFT JOIN workspace_chat_turns m ON m.thread_id=t.id
            WHERE t.owner_id=? GROUP BY t.id ORDER BY updated_at DESC,t.id DESC""", (user["id"],)).fetchall()
        threads = [{**dict(row), "title": (row["title"] or "New conversation")[:80]} for row in rows]
        if thread_id is None and threads:
            thread_id = threads[0]["id"]
        selected, turns = None, []
        if thread_id is not None:
            _workspace_thread(conn, user, thread_id)
            selected = next(row for row in threads if row["id"] == thread_id)
            for row in conn.execute("SELECT * FROM workspace_chat_turns WHERE thread_id=? AND owner_id=? ORDER BY id", (thread_id, user["id"])).fetchall():
                turn = dict(row)
                turn.pop("request_session_digest")
                turn["context"] = json.loads(turn.pop("context_json"))
                turn["generation_settings"] = json.loads(turn.pop("generation_settings_json") or "{}")
                turn["answer"] = {"output": turn["output"]} if turn["status"] == "completed" else None
                if turn["status"] != "completed":
                    turn["output"] = None
                turns.append(turn)
        return {"user_id": user["id"], "threads": threads, "thread": selected, "turns": turns}


def begin_workspace_chat_turn(session_token, *, thread_id, question, prompt, model, model_revision, context, path=None):
    _validate_generation_text({"question": question, "prompt": prompt, "model": model, "model_revision": model_revision}, chat=True)
    encoded = json.dumps(context, ensure_ascii=False, allow_nan=False)
    if not isinstance(context, dict) or len(encoded) > 16384:
        raise ValueError("Invalid workspace reference context")
    with connection(path) as conn:
        conn.execute("BEGIN IMMEDIATE")
        user = _require_answer_session(conn, session_token)
        _workspace_thread(conn, user, thread_id)
        cursor = conn.execute(
            """INSERT INTO workspace_chat_turns(thread_id,owner_id,question,prompt,model,model_revision,context_json,request_session_digest,created_at)
            VALUES (?,?,?,?,?,?,?,?,?)""",
            (thread_id, user["id"], question, prompt, model, model_revision, encoded, token_digest(session_token), utc_now()))
        _append_audit(conn, actor=user["username"], event_type="WORKSPACE_GENERATION_STARTED", object_type="workspace_chat_turn", object_id=str(cursor.lastrowid), details={"thread_id": thread_id})
        return {"id": cursor.lastrowid}


def finish_workspace_chat_turn(session_token, turn_id, *, result=None, error_code=None, path=None):
    """Atomically publish a completed result only to its original active session."""
    if type(turn_id) is not int or not 1 <= turn_id <= 2**63 - 1:
        raise LookupError("Conversation request not found")
    if result is not None and error_code is not None:
        raise ValueError("A request cannot have both a result and an error")
    if error_code is not None and error_code not in GENERATION_ERROR_CODES:
        raise ValueError("Invalid generation error")
    if result is not None:
        _validate_generation_text({"output": result["output"], "request_id": result["request_id"]})
        if not isinstance(result["generation_settings"], dict):
            raise ValueError("Generation metadata must be an object")
        if not isinstance(result["elapsed_seconds"], (float, int)) or isinstance(result["elapsed_seconds"], bool) or not math.isfinite(result["elapsed_seconds"]) or result["elapsed_seconds"] < 0:
            raise ValueError("Invalid generation timing")
        encoded = json.dumps(result["generation_settings"], ensure_ascii=False, allow_nan=False)
        if len(encoded) > 16384:
            raise ValueError("Invalid generation metadata")
    with connection(path) as conn:
        conn.execute("BEGIN IMMEDIATE")
        turn = conn.execute("SELECT * FROM workspace_chat_turns WHERE id=?", (turn_id,)).fetchone()
        if turn is None and isinstance(session_token, str) and _session_user(conn, session_token)[0] is None:
            # Demo reset can remove a request and revoke its session while the
            # server is working. There is nothing left to publish or finalize.
            return
        if turn is None or not isinstance(session_token, str) or not secure_compare(token_digest(session_token), turn["request_session_digest"]):
            raise LookupError("Conversation request not found")
        if turn["status"] != "pending":
            return
        user, _ = _session_user(conn, session_token)
        expected_role = json.loads(turn["context_json"]).get("platform_role")
        if user is None or user["id"] != turn["owner_id"] or (expected_role is not None and user["role"] != expected_role):
            status, result, error_code = "cancelled", None, None
        elif result is not None:
            if any(result[field] != turn[field] for field in ("prompt", "model", "model_revision")):
                raise ValueError("Generation does not match its journal")
            _workspace_thread(conn, user, turn["thread_id"])
            status = "completed"
        elif error_code is not None:
            status = "failed"
        else:
            raise ValueError("A completed request needs a result or safe error")
        conn.execute(
            """UPDATE workspace_chat_turns SET status=?,finished_at=?,error_code=?,output=?,generation_settings_json=?,elapsed_seconds=?,request_id=? WHERE id=?""",
            (status, utc_now(), error_code, result["output"] if result else None, encoded if result else None,
             result["elapsed_seconds"] if result else None, result["request_id"] if result else None, turn_id))
        owner = conn.execute("SELECT username FROM users WHERE id=?", (turn["owner_id"],)).fetchone()
        _append_audit(conn, actor=owner["username"], event_type="WORKSPACE_GENERATION_FINISHED", object_type="workspace_chat_turn", object_id=str(turn_id), details={"status": status, "error_code": error_code})


def save_workspace_chat_turn(session_token, turn_id, *, path=None):
    if type(turn_id) is not int or not 1 <= turn_id <= 2**63 - 1:
        raise LookupError("Workspace note not found")
    with connection(path) as conn:
        conn.execute("BEGIN IMMEDIATE")
        user = _require_answer_session(conn, session_token)
        row = conn.execute("SELECT * FROM workspace_chat_turns WHERE id=? AND owner_id=? AND status='completed'", (turn_id, user["id"])).fetchone()
        if row is None:
            raise LookupError("Workspace note not found")
        _workspace_thread(conn, user, row["thread_id"])
        if row["saved_at"] is None:
            conn.execute("UPDATE workspace_chat_turns SET saved_at=? WHERE id=?", (utc_now(), turn_id))
            _append_audit(conn, actor=user["username"], event_type="WORKSPACE_NOTE_SAVED", object_type="workspace_chat_turn", object_id=str(turn_id))
        return dict(conn.execute("SELECT id,thread_id,saved_at FROM workspace_chat_turns WHERE id=?", (turn_id,)).fetchone())


def begin_generation_attempt(
    session_token: str,
    *,
    document_id: str,
    excerpt: str,
    question: str,
    prompt: str,
    model: str,
    model_revision: str,
    context: dict[str, Any] | None = None,
    chat_thread_id: int | None = None,
    path: Path | str | None = None,
) -> dict[str, Any]:
    """Journal an accepted question before network I/O; keep the cookie only as a digest."""
    _validate_generation_text({
        "document_id": document_id, "excerpt": excerpt, "question": question,
        "prompt": prompt, "model": model, "model_revision": model_revision,
    }, chat=chat_thread_id is not None)
    if context is not None and not isinstance(context, dict):
        raise ValueError("Generation context must be a JSON object")
    try:
        context_json = json.dumps(context or {}, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)
    except (TypeError, ValueError) as error:
        raise ValueError("Generation context must contain finite JSON values") from error
    if len(context_json) > 8192:
        raise ValueError("Generation context is too large")
    with connection(path) as conn:
        conn.execute("BEGIN IMMEDIATE")
        user = _require_answer_session(conn, session_token)
        document = _require_document_access(conn, document_id, user)
        if not _current_review_cohort(document):
            raise LookupError("Document not available for new generation")
        if chat_thread_id is not None:
            _chat_thread(conn, chat_thread_id, _chat_document(conn, document_id, user), user)
            if not _chat_source_matches((context or {}).get("chat", {}).get("source"), document, excerpt):
                raise LookupError("The conversation source changed")
        cursor = conn.execute(
            """INSERT INTO generation_attempts
            (owner_id, document_id, excerpt, question, prompt, model, model_revision,
             request_session_digest, context_json, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (user["id"], document_id, excerpt, question, prompt, model, model_revision,
             token_digest(session_token), context_json, utc_now()),
        )
        attempt = _attempt_dict(conn.execute(
            "SELECT * FROM generation_attempts WHERE id = ?", (cursor.lastrowid,)
        ).fetchone())
        if chat_thread_id is not None:
            conn.execute("INSERT INTO chat_turns (attempt_id,thread_id) VALUES (?,?)", (attempt["id"], chat_thread_id))
        _append_audit(
            conn,
            actor=user["username"],
            event_type="GENERATION_ATTEMPT_STARTED",
            object_type="generation_attempt",
            object_id=str(attempt["id"]),
            details={"document_id": document_id, "status": "pending"},
        )
        return attempt


def finish_generation_attempt(
    session_token: str,
    attempt_id: int,
    *,
    answer_id: int | None = None,
    error_code: str | None = None,
    path: Path | str | None = None,
) -> None:
    """Finalize only the original server request, cancelling if its session was revoked.

    This server-only operation retains no output. The original cookie's digest
    authorizes cancellation even after logout deleted the corresponding session.
    A different browser session, including another session of the same owner,
    cannot finalize the pending request.
    """
    if error_code is not None and (not isinstance(error_code, str) or error_code not in GENERATION_ERROR_CODES):
        raise ValueError("Invalid generation error code")
    if answer_id is not None and error_code is not None:
        raise ValueError("A generation attempt cannot have both an answer and an error")
    if not isinstance(session_token, str) or not session_token:
        raise PermissionError("Original generation session is required")
    if type(attempt_id) is not int or not 1 <= attempt_id <= 2**63 - 1:
        raise LookupError("Generation attempt not found")
    with connection(path) as conn:
        conn.execute("BEGIN IMMEDIATE")
        attempt = conn.execute("SELECT * FROM generation_attempts WHERE id = ?", (attempt_id,)).fetchone()
        if attempt is None and _session_user(conn, session_token)[0] is None:
            return
        if attempt is None or not secure_compare(token_digest(session_token), attempt["request_session_digest"]):
            raise LookupError("Generation attempt not found")
        if attempt["status"] != "pending":
            return
        user, _ = _session_user(conn, session_token)
        document = conn.execute("SELECT * FROM documents WHERE id=?", (attempt["document_id"],)).fetchone()
        chat_context = json.loads(attempt["context_json"]).get("chat")
        if (user is None or user["id"] != attempt["owner_id"]
                or not _document_accessible(conn, attempt["document_id"], user)
                or document is None or not _current_review_cohort(document)
                or (chat_context is not None and (not isinstance(chat_context, dict)
                    or (chat_context.get("platform_role") is not None and user["role"] != chat_context["platform_role"])
                    or not _chat_source_matches(chat_context.get("source"), document, attempt["excerpt"])))):
            status, answer_id, error_code = "cancelled", None, None
        elif answer_id is not None:
            if type(answer_id) is not int or not 1 <= answer_id <= 2**63 - 1:
                raise LookupError("Answer not found")
            answer = conn.execute(
                "SELECT * FROM generated_answers WHERE id = ? AND owner_id = ?", (answer_id, user["id"])
            ).fetchone()
            if answer is None or any(answer[field] != attempt[field] for field in (
                "document_id", "excerpt", "question", "prompt", "model", "model_revision"
            )):
                raise LookupError("Answer not found")
            status = "completed"
        elif error_code is not None:
            status = "failed"
        else:
            raise ValueError("A completed request requires an answer or a safe error code")
        conn.execute(
            """UPDATE generation_attempts
            SET finished_at = ?, status = ?, answer_id = ?, error_code = ? WHERE id = ?""",
            (utc_now(), status, answer_id, error_code, attempt_id),
        )
        actor = conn.execute("SELECT username FROM users WHERE id = ?", (attempt["owner_id"],)).fetchone()
        _append_audit(
            conn,
            actor=actor["username"],
            event_type="GENERATION_ATTEMPT_FINISHED",
            object_type="generation_attempt",
            object_id=str(attempt_id),
            details={"status": status, "answer_id": answer_id, "error_code": error_code},
        )


def list_generation_attempts(
    session_token: str, path: Path | str | None = None
) -> list[dict[str, Any]]:
    """Return up to 100 owned requests, including unsuccessful and unsaved ones."""
    with connection(path) as conn:
        conn.execute("BEGIN")
        user = _require_answer_session(conn, session_token)
        rows = conn.execute(
            """SELECT g.* FROM generation_attempts g JOIN documents d ON d.id = g.document_id
            WHERE g.owner_id = ? AND (? IN ('admin', 'supervisor') OR d.assigned_to = ?)
            ORDER BY g.created_at DESC, g.id DESC LIMIT 100""", (user["id"], user["role"], user["id"])
        ).fetchall()
        return [_attempt_dict(row) for row in rows]


def record_generated_answer(
    session_token: str,
    *,
    document_id: str,
    excerpt: str,
    question: str,
    prompt: str,
    model: str,
    model_revision: str,
    output: str,
    generation_settings: dict[str, Any],
    elapsed_seconds: float,
    request_id: str,
    expected_body_sha256: str | None = None,
    chat_thread_id: int | None = None,
    path: Path | str | None = None,
) -> dict[str, Any]:
    """Persist an unsaved generation only if the original session is still active."""
    _validate_generation_text({
        "document_id": document_id, "excerpt": excerpt, "question": question,
        "prompt": prompt, "model": model, "model_revision": model_revision,
        "output": output, "request_id": request_id,
    }, chat=chat_thread_id is not None)
    if isinstance(elapsed_seconds, bool) or not isinstance(elapsed_seconds, (int, float)):
        raise ValueError("Elapsed seconds must be a finite nonnegative number")
    try:
        elapsed_seconds = float(elapsed_seconds)
    except OverflowError as error:
        raise ValueError("Elapsed seconds must be a finite nonnegative number") from error
    if not math.isfinite(elapsed_seconds) or elapsed_seconds < 0:
        raise ValueError("Elapsed seconds must be a finite nonnegative number")
    if not isinstance(generation_settings, dict):
        raise ValueError("Generation settings must be a JSON object")
    try:
        encoded_settings = json.dumps(
            generation_settings, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False
        )
    except (TypeError, ValueError) as error:
        raise ValueError("Generation settings must contain finite JSON values") from error
    if len(encoded_settings) > 8192:
        raise ValueError("Generation settings are too large")
    with connection(path) as conn:
        conn.execute("BEGIN IMMEDIATE")
        user = _require_answer_session(conn, session_token)
        document = _require_document_access(conn, document_id, user)
        if not _current_review_cohort(document):
            raise LookupError("Document not available for new generation")
        if expected_body_sha256 is not None and _body_digest(document) != expected_body_sha256:
            raise LookupError("The conversation source changed")
        if chat_thread_id is not None:
            _chat_thread(conn, chat_thread_id, _chat_document(conn, document_id, user), user)
            if generation_settings.get("chat", {}).get("platform_role", user["role"]) != user["role"]:
                raise LookupError("The conversation role changed")
            if not _chat_source_matches(generation_settings.get("chat", {}).get("source"), document, excerpt):
                raise LookupError("The conversation source changed")
        cursor = conn.execute(
            """INSERT INTO generated_answers
            (owner_id, document_id, excerpt, question, prompt, model, model_revision,
             output, generation_settings_json, created_at, elapsed_seconds, request_id)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (user["id"], document_id, excerpt, question, prompt, model, model_revision,
             output, encoded_settings, utc_now(), elapsed_seconds, request_id),
        )
        answer = _answer_dict(conn.execute(
            "SELECT * FROM generated_answers WHERE id = ?", (cursor.lastrowid,)
        ).fetchone())
        _append_audit(
            conn,
            actor=user["username"],
            event_type="ANSWER_GENERATED",
            object_type="generated_answer",
            object_id=str(answer["id"]),
            details={"document_id": document_id, "model": model, "model_revision": model_revision,
                     "elapsed_seconds": elapsed_seconds, "request_id": request_id},
        )
        return answer


def _chat_answer_publishable(conn: sqlite3.Connection, row: sqlite3.Row) -> bool:
    """A chat result is private until its original journal actually completes.

    Legacy answers keep their existing visibility. Chat rows retained for audit
    after cancellation must never reappear through the legacy answer interfaces.
    """
    settings_snapshot = json.loads(row["generation_settings_json"])
    if "chat" not in settings_snapshot:
        return True
    chat = settings_snapshot["chat"]
    if not isinstance(chat, dict) or type(chat.get("thread_id")) is not int:
        return False
    return conn.execute(
        """SELECT 1 FROM generation_attempts g JOIN chat_turns c ON c.attempt_id=g.id
        JOIN chat_threads t ON t.id=c.thread_id
        WHERE g.answer_id=? AND g.status='completed' AND g.owner_id=? AND g.document_id=?
        AND t.id=? AND t.owner_id=? AND t.document_id=?""",
        (row["id"], row["owner_id"], row["document_id"], chat["thread_id"], row["owner_id"], row["document_id"]),
    ).fetchone() is not None


def save_answer(
    session_token: str, answer_id: int, *, path: Path | str | None = None
) -> dict[str, Any]:
    """Mark an owned draft saved; repeated Save keeps the original timestamp/audit."""
    with connection(path) as conn:
        conn.execute("BEGIN IMMEDIATE")
        user = _require_answer_session(conn, session_token)
        if type(answer_id) is not int or not 1 <= answer_id <= 2**63 - 1:
            raise LookupError("Answer not found")
        row = conn.execute(
            "SELECT * FROM generated_answers WHERE id = ? AND owner_id = ?", (answer_id, user["id"])
        ).fetchone()
        if row is None or not _chat_answer_publishable(conn, row):
            raise LookupError("Answer not found")
        _require_document_access(conn, row["document_id"], user)
        if row["saved_at"] is None:
            conn.execute("UPDATE generated_answers SET saved_at = ? WHERE id = ?", (utc_now(), answer_id))
            _append_audit(
                conn,
                actor=user["username"],
                event_type="ANSWER_SAVED",
                object_type="generated_answer",
                object_id=str(answer_id),
                details={"document_id": row["document_id"], "model": row["model"],
                         "model_revision": row["model_revision"], "request_id": row["request_id"]},
            )
            row = conn.execute("SELECT * FROM generated_answers WHERE id = ?", (answer_id,)).fetchone()
        return _answer_dict(row)


def get_owned_answer(
    session_token: str, answer_id: int, *, path: Path | str | None = None
) -> dict[str, Any] | None:
    with connection(path) as conn:
        conn.execute("BEGIN")
        user = _require_answer_session(conn, session_token)
        if type(answer_id) is not int or not 1 <= answer_id <= 2**63 - 1:
            return None
        row = conn.execute(
            "SELECT * FROM generated_answers WHERE id = ? AND owner_id = ?", (answer_id, user["id"])
        ).fetchone()
        return _answer_dict(row) if row and _document_accessible(conn, row["document_id"], user) and _chat_answer_publishable(conn, row) else None


def list_saved_answers(
    session_token: str, *, path: Path | str | None = None
) -> list[dict[str, Any]]:
    with connection(path) as conn:
        conn.execute("BEGIN")
        user = _require_answer_session(conn, session_token)
        rows = conn.execute(
            """SELECT a.* FROM generated_answers a JOIN documents d ON d.id = a.document_id
            WHERE a.owner_id = ? AND a.saved_at IS NOT NULL
              AND (? IN ('admin', 'supervisor') OR d.assigned_to = ?)
            ORDER BY a.saved_at DESC, a.id DESC""", (user["id"], user["role"], user["id"])
        ).fetchall()
        return [_answer_dict(row) for row in rows if _chat_answer_publishable(conn, row)]


def list_draft_answers(
    session_token: str, *, path: Path | str | None = None
) -> list[dict[str, Any]]:
    """Recover owned generated drafts while enforcing current case access."""
    with connection(path) as conn:
        conn.execute("BEGIN")
        user = _require_answer_session(conn, session_token)
        rows = conn.execute(
            """SELECT a.* FROM generated_answers a JOIN documents d ON d.id = a.document_id
            WHERE a.owner_id = ? AND a.saved_at IS NULL
              AND (? IN ('admin', 'supervisor') OR d.assigned_to = ?)
            ORDER BY a.created_at DESC, a.id DESC""", (user["id"], user["role"], user["id"])
        ).fetchall()
        return [_answer_dict(row) for row in rows if _chat_answer_publishable(conn, row)]


def delete_session(token: str | None, path: Path | str | None = None) -> None:
    if not token:
        return
    with connection(path) as conn:
        conn.execute("DELETE FROM sessions WHERE token_hash = ?", (token_digest(token),))


def list_documents(
    *, status: str | None = None, query: str | None = None, path: Path | str | None = None
) -> list[dict[str, Any]]:
    clauses: list[str] = ["1 = 1"]
    parameters: list[Any] = []
    if status:
        clauses.append("d.status = ?")
        parameters.append(status)
    if query:
        clauses.append("(d.title LIKE ? OR d.id LIKE ? OR d.originating_agency LIKE ?)")
        wildcard = f"%{query}%"
        parameters.extend([wildcard, wildcard, wildcard])
    where = " WHERE " + " AND ".join(clauses) if clauses else ""
    with connection(path) as conn:
        rows = conn.execute(
            f"""SELECT d.*, u.display_name AS assigned_name,
            (SELECT COUNT(*) FROM assessments a WHERE a.document_id = d.id) AS assessment_count,
            (SELECT action FROM decisions x WHERE x.document_id = d.id ORDER BY x.id DESC LIMIT 1) AS latest_action
            FROM documents d LEFT JOIN users u ON u.id = d.assigned_to
            {where} ORDER BY d.updated_at DESC""",
            parameters,
        ).fetchall()
    return [value for row in rows if (value := _row_dict(row)) and eligible_for_review(value, datetime.now(UTC).date())]


def list_accessible_documents(
    user: dict[str, Any],
    *,
    status: str | None = None,
    query: str | None = None,
    path: Path | str | None = None,
) -> list[dict[str, Any]]:
    clauses = ["1 = 1"]
    with connection(path) as conn:
        current = conn.execute(
            f"SELECT {USER_PUBLIC_COLUMNS} FROM users WHERE id = ? AND active = 1", (user.get("id"),)
        ).fetchone()
        if current is None:
            raise PermissionError("An active account is required")
        values: list[Any] = []
        if current["role"] not in {"admin", "supervisor"}:
            clauses.append("d.assigned_to = ?")
            values.append(current["id"])
        if status:
            clauses.append("d.status = ?")
            values.append(status)
        if query:
            clauses.append("(d.title LIKE ? OR d.id LIKE ? OR d.originating_agency LIKE ?)")
            values.extend([f"%{query}%"] * 3)
        rows = conn.execute(
            f"""SELECT d.*, u.display_name AS assigned_name,
            (SELECT COUNT(*) FROM assessments a WHERE a.document_id = d.id) AS assessment_count,
            (SELECT action FROM decisions x WHERE x.document_id = d.id ORDER BY x.id DESC LIMIT 1) AS latest_action
            FROM documents d LEFT JOIN users u ON u.id = d.assigned_to
            WHERE {' AND '.join(clauses)} ORDER BY d.updated_at DESC, d.id""", values,
        ).fetchall()
    return [value for row in rows if (value := _row_dict(row)) and eligible_for_review(value, datetime.now(UTC).date())]


def list_claimable_documents(
    user: dict[str, Any], *, query: str | None = None, path: Path | str | None = None
) -> list[dict[str, Any]]:
    with connection(path) as conn:
        current = conn.execute("SELECT role FROM users WHERE id = ? AND active = 1", (user.get("id"),)).fetchone()
        if current is None:
            raise PermissionError("An active account is required")
        if current["role"] != "analyst":
            return []
        clauses = [
            "d.assigned_to IS NULL", "d.status = 'new'",
            "NOT EXISTS (SELECT 1 FROM assessments a WHERE a.document_id = d.id)",
            "NOT EXISTS (SELECT 1 FROM decisions x WHERE x.document_id = d.id)",
        ]
        values = []
        if query:
            clauses.append("(d.title LIKE ? OR d.id LIKE ? OR d.originating_agency LIKE ?)")
            values.extend([f"%{query}%"] * 3)
        documents = [_row_dict(row) for row in conn.execute(
            f"SELECT d.* FROM documents d WHERE {' AND '.join(clauses)} ORDER BY d.document_date, d.id", values
        ).fetchall()]
        return [{"id": item["id"], "title": item["title"], "document_date": item["document_date"],
                 "review_type": item["review_type"], "case_timeline": timeline_for(item, datetime.now(UTC).date()),
                 "processing_target": _work_target(item)}
                for item in sorted((doc for doc in documents if doc and work_admissible(doc, datetime.now(UTC).date())), key=_work_sort_key)]


def next_eligible_undecided_document(
    *, excluding: str, path: Path | str | None = None
) -> dict[str, Any] | None:
    with connection(path) as conn:
        rows = conn.execute(
            """SELECT d.* FROM documents d
            WHERE d.id != ?
              AND NOT EXISTS (SELECT 1 FROM decisions x WHERE x.document_id = d.id)
            ORDER BY d.document_date ASC, d.id ASC
            """,
            (excluding,),
        ).fetchall()
    documents = [_row_dict(row) for row in rows]
    return next(iter(sorted((item for item in documents if item and work_admissible(item)), key=_work_sort_key)), None)


def get_document(document_id: str, path: Path | str | None = None) -> dict[str, Any] | None:
    with connection(path) as conn:
        row = conn.execute("SELECT * FROM documents WHERE id = ?", (document_id,)).fetchone()
    return _row_dict(row)


def save_recommendation(
    document_id: str,
    result: dict[str, Any],
    *,
    actor: str = "system",
    path: Path | str | None = None,
) -> None:
    engine_version = str(result.get("engine_version") or result.get("version") or "unknown")
    with connection(path) as conn:
        conn.execute("BEGIN IMMEDIATE")
        existed = bool(
            conn.execute(
                "SELECT 1 FROM recommendations WHERE document_id = ?", (document_id,)
            ).fetchone()
        )
        conn.execute(
            """INSERT INTO recommendations (document_id, engine_version, result_json, created_at)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(document_id) DO UPDATE SET
              engine_version = excluded.engine_version,
              result_json = excluded.result_json,
              created_at = excluded.created_at""",
            (document_id, engine_version, canonical_json(result), utc_now()),
        )
        _append_audit(
            conn,
            actor=actor,
            event_type="RECOMMENDATION_REPLACED" if existed else "RECOMMENDATION_GENERATED",
            object_type="document",
            object_id=document_id,
            details={
                "engine_version": engine_version,
                "profile_id": result.get("profile_id"),
                "profile_version": result.get("profile_version"),
                "ruleset_digest": result.get("ruleset_digest"),
                "input_digest": result.get("input_digest"),
                "evaluation_digest": result.get("evaluation_digest"),
                "recommendation": result.get("recommendation"),
            },
        )


def get_recommendation(document_id: str, path: Path | str | None = None) -> dict[str, Any] | None:
    with connection(path) as conn:
        row = conn.execute("SELECT * FROM recommendations WHERE document_id = ?", (document_id,)).fetchone()
    return _row_dict(row)


def get_assessment(document_id: str, user_id: int, path: Path | str | None = None) -> dict[str, Any] | None:
    with connection(path) as conn:
        row = conn.execute(
            "SELECT * FROM assessments WHERE document_id = ? AND user_id = ?", (document_id, user_id)
        ).fetchone()
    return _row_dict(row)


def get_latest_assessment(document_id: str, path: Path | str | None = None) -> dict[str, Any] | None:
    with connection(path) as conn:
        row = conn.execute(
            """SELECT a.*, u.username, u.display_name
            FROM assessments a JOIN users u ON u.id = a.user_id
            WHERE a.document_id = ? ORDER BY a.id DESC LIMIT 1""",
            (document_id,),
        ).fetchone()
    return _row_dict(row)


@contextmanager
def _policy_transaction(
    path: Path | str | None, existing: sqlite3.Connection | None = None
) -> Iterator[sqlite3.Connection]:
    if existing is not None:
        yield existing
        return
    with connection(path) as conn:
        conn.execute("BEGIN IMMEDIATE")
        yield conn


def _validate_policy_payload(
    conn: sqlite3.Connection,
    document: sqlite3.Row,
    action: str,
    rationale: str,
    redactions: list[dict[str, Any]],
    finding_ids: list[str],
) -> list[dict[str, Any]]:
    if action not in {
        "declassify_candidate", "redact_then_release_candidate", "continue_withholding",
        "specialist_review", "human_review", "refer",
    }:
        raise ValueError("Unsupported policy action")
    assessment = {"declassify_candidate": "declassify_without_redactions",
                  "redact_then_release_candidate": "declassify_with_redactions",
                  "continue_withholding": "retain_classification"}.get(action, action)
    restriction = assessment_block_reason(_row_dict(document) or {}, assessment, datetime.now(UTC).date())
    if restriction:
        raise ValueError(restriction)
    minimum = 40 if action == "continue_withholding" else 20
    if not isinstance(rationale, str) or not minimum <= len(rationale.strip()) <= 6000 or "\x00" in rationale:
        raise ValueError(f"This action requires a rationale of {minimum}–6000 characters")
    if not isinstance(finding_ids, list) or len(finding_ids) > 100 or any(not isinstance(value, str) for value in finding_ids):
            raise ValueError("Select evidence findings available for this document")
    stored = conn.execute("SELECT result_json FROM recommendations WHERE document_id = ?", (document["id"],)).fetchone()
    allowed = set()
    if stored:
        try:
            findings = json.loads(stored["result_json"]).get("findings", [])
            allowed = {str(item.get("finding_id", item.get("rule_id", item.get("id", index))))
                       for index, item in enumerate(findings, start=1) if isinstance(item, dict)}
        except (ValueError, AttributeError, TypeError):
            raise ValueError("Stored evidence findings are unavailable") from None
    if len(set(finding_ids)) != len(finding_ids) or any(value not in allowed for value in finding_ids):
            raise ValueError("Select evidence findings available for this document")
    if not isinstance(redactions, list) or len(redactions) > 100:
        raise ValueError("Invalid redaction list")
    cleaned = []
    intervals: list[tuple[int, int]] = []
    for item in redactions:
        if not isinstance(item, dict):
            raise ValueError("Invalid redaction item")
        start, end = item.get("start"), item.get("end")
        reason = item.get("reason", "Analyst-selected candidate redaction")
        if type(start) is not int or type(end) is not int or not 0 <= start < end <= len(document["body"]):
            raise ValueError("Redaction offsets are outside the document text")
        if not isinstance(reason, str) or not 1 <= len(reason.strip()) <= 300 or "\x00" in reason:
            raise ValueError("Redaction reasons must contain 1–300 characters")
        if any(start < old_end and end > old_start for old_start, old_end in intervals):
            raise ValueError("Redaction spans may not overlap")
        intervals.append((start, end))
        cleaned.append({"start": start, "end": end, "reason": reason.strip()})
    if action == "declassify_candidate" and cleaned:
        raise ValueError(
            "Remove the candidate blackouts before recommending declassification without redactions, "
            "or choose Declassify with redactions."
        )
    if action == "redact_then_release_candidate" and not cleaned and not finding_ids:
        raise ValueError("Select at least one available evidence finding or valid text span for redaction")
    return sorted(cleaned, key=lambda item: item["start"])


def submit_policy_assessment(
    document_id: str,
    user_id: int,
    session_token: str,
    assessment: str,
    rationale: str,
    action: str,
    redactions: list[dict[str, Any]],
    finding_ids: list[str],
    recommendation_was_hidden: bool | None = None,
    *,
    path: Path | str | None = None,
) -> int:
    """Authorize and record the complete initial transition in one transaction."""
    expected_actions = {
        "declassify_without_redactions": "declassify_candidate",
        "declassify_with_redactions": "redact_then_release_candidate",
        "retain_classification": "continue_withholding",
        "specialist_review": "specialist_review", "human_review": "human_review",
    }
    with _policy_transaction(path) as conn:
        user = _require_session_actor(conn, user_id, session_token)
        document = _require_document_access(conn, document_id, user)
        if not _current_review_cohort(document):
            raise LookupError("Document not available")
        if expected_actions.get(assessment) != action:
            raise ValueError("Assessment and policy action do not match")
        if document["status"] != "new" or conn.execute(
            "SELECT 1 FROM assessments WHERE document_id = ? UNION ALL SELECT 1 FROM decisions WHERE document_id = ? LIMIT 1",
            (document_id, document_id),
        ).fetchone():
            raise ValueError("This document already has an independent assessment or disposition")
        cleaned = _validate_policy_payload(conn, document, action, rationale, redactions, finding_ids)
        presented = conn.execute(
            "SELECT 1 FROM recommendation_views WHERE document_id = ? AND user_id = ?", (document_id, user_id)
        ).fetchone() is not None
        predates_tracking = conn.execute(
            "SELECT 1 FROM recommendation_tracking_baseline WHERE document_id = ?", (document_id,)
        ).fetchone() is not None
        hidden = False if presented else None if predates_tracking else True
        # The caller's historical flag is deliberately ignored; only server presentation records count.
        save_assessment(
            document_id, user, assessment, rationale.strip(), path=path,
            recommendation_was_hidden=hidden, _conn=conn,
        )
        return save_decision(document_id, user, action, rationale.strip(), cleaned, finding_ids, path=path, _conn=conn)


def save_policy_decision(
    document_id: str,
    user_id: int,
    session_token: str,
    action: str,
    rationale: str,
    redactions: list[dict[str, Any]],
    finding_ids: list[str],
    *,
    path: Path | str | None = None,
) -> int:
    with _policy_transaction(path) as conn:
        user = _require_session_actor(conn, user_id, session_token)
        document = _require_document_access(conn, document_id, user)
        if not _current_review_cohort(document):
            raise LookupError("Document not available")
        if not conn.execute("SELECT 1 FROM assessments WHERE document_id = ? AND user_id = ?", (document_id, user_id)).fetchone():
            raise ValueError("Submit an independent assessment before a decision")
        cleaned = _validate_policy_payload(conn, document, action, rationale, redactions, finding_ids)
        return save_decision(document_id, user, action, rationale.strip(), cleaned, finding_ids, path=path, _conn=conn)


def review_policy_decision(
    decision_id: int,
    user_id: int,
    session_token: str,
    outcome: str,
    rationale: str,
    *,
    path: Path | str | None = None,
) -> str:
    with _policy_transaction(path) as conn:
        user = _require_session_actor(conn, user_id, session_token)
        if user["role"] not in {"supervisor", "admin"}:
            raise PermissionError("An active supervisor or administrator is required")
        if outcome not in {"concur", "return"} or not isinstance(rationale, str) or not 20 <= len(rationale.strip()) <= 4000 or "\x00" in rationale:
            raise ValueError("A valid outcome and 20–4000 character rationale are required")
        if type(decision_id) is not int or not 1 <= decision_id <= 2**63 - 1:
            raise LookupError("Decision not available")
        decision = conn.execute("SELECT * FROM decisions WHERE id = ?", (decision_id,)).fetchone()
        if decision is None:
            raise LookupError("Decision not available")
        document = _require_document_access(conn, decision["document_id"], user)
        latest = conn.execute("SELECT id FROM decisions WHERE document_id = ? ORDER BY id DESC LIMIT 1", (document["id"],)).fetchone()
        if document["status"] != "awaiting_supervisor" or decision["disposition"] != "pending_supervisor" or latest["id"] != decision_id:
            raise ValueError("This decision is not awaiting supervisor review")
        return save_supervisor_review(decision_id, user, outcome, rationale.strip(), path=path, _conn=conn)


def save_assessment(
    document_id: str,
    user: dict[str, Any],
    assessment: str,
    rationale: str,
    *,
    path: Path | str | None = None,
    recommendation_was_hidden: bool | None = None,
    _conn: sqlite3.Connection | None = None,
) -> None:
    """Trusted compatibility helper; HTTP callers use submit_policy_assessment."""
    with _policy_transaction(path, _conn) as conn:
        conn.execute(
            "INSERT INTO assessments (document_id, user_id, assessment, rationale, created_at) VALUES (?, ?, ?, ?, ?)",
            (document_id, user["id"], assessment, rationale, utc_now()),
        )
        conn.execute(
            "UPDATE documents SET status = 'in_review', assigned_to = COALESCE(assigned_to, ?), updated_at = ? WHERE id = ?",
            (user["id"], utc_now(), document_id),
        )
        _append_audit(
            conn,
            actor=user["username"],
            event_type="ANALYST_INITIAL_RECOMMENDATION_SUBMITTED",
            object_type="document",
            object_id=document_id,
            details={"assessment": assessment, "recommendation_was_hidden": recommendation_was_hidden,
                     "hidden_status_basis": "server_recorded_presentation" if recommendation_was_hidden is not None else "unknown",
                     "hidden_status_scope": "since_tracking_started" if recommendation_was_hidden is not None else "historical_exposure_unknown"},
        )


def save_decision(
    document_id: str,
    user: dict[str, Any],
    action: str,
    rationale: str,
    redactions: list[dict[str, Any]],
    finding_ids: list[str],
    *,
    path: Path | str | None = None,
    _conn: sqlite3.Connection | None = None,
) -> int:
    disposition = "pending_supervisor" if action == "continue_withholding" else "final_candidate"
    status = {
        "continue_withholding": "awaiting_supervisor",
        "specialist_review": "awaiting_specialist",
        "refer": "awaiting_equity_review",
    }.get(action, "awaiting_reviewer")
    with _policy_transaction(path, _conn) as conn:
        document = conn.execute("SELECT status, equity_agencies, review_type FROM documents WHERE id = ?", (document_id,)).fetchone()
        latest = conn.execute(
            "SELECT disposition FROM decisions WHERE document_id = ? ORDER BY id DESC LIMIT 1",
            (document_id,),
        ).fetchone()
        if not document or document["status"] != "in_review":
            raise ValueError("The document is not open for an analyst disposition")
        if latest and latest["disposition"] != "returned_to_analyst":
            raise ValueError("The current disposition is already locked")
        if action == "human_review" and str(document["review_type"]).upper() == "RELEASE":
            status = "awaiting_access_review"
        elif action == "human_review" and str(document["review_type"]).upper() == "STATUS_VERIFICATION":
            status = "awaiting_status_verification"
        equity_agencies = json.loads(document["equity_agencies"] or "[]")
        cursor = conn.execute(
            """INSERT INTO decisions
            (document_id, user_id, action, rationale, redactions_json,
             finding_ids_json, disposition, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                document_id,
                user["id"],
                action,
                rationale,
                canonical_json(redactions),
                canonical_json(finding_ids),
                disposition,
                utc_now(),
            ),
        )
        decision_id = int(cursor.lastrowid)
        conn.execute(
            "UPDATE documents SET status = ?, updated_at = ? WHERE id = ?",
            (status, utc_now(), document_id),
        )
        _append_audit(
            conn,
            actor=user["username"],
            event_type="INITIAL_RECOMMENDATION_ROUTED",
            object_type="document",
            object_id=document_id,
            details={
                "decision_id": decision_id,
                "action": action,
                "disposition": disposition,
                "redaction_count": len(redactions),
                "finding_ids": finding_ids,
                "route_status": status,
                "unresolved_equity_agencies": equity_agencies,
                "routing_scope": "Prototype initial recommendation; responsible agencies determine coordination and approval sequence.",
            },
        )
    return decision_id


def get_latest_decision(document_id: str, path: Path | str | None = None) -> dict[str, Any] | None:
    with connection(path) as conn:
        row = conn.execute(
            """SELECT d.*, u.username, u.display_name
            FROM decisions d JOIN users u ON u.id = d.user_id
            WHERE d.document_id = ? ORDER BY d.id DESC LIMIT 1""",
            (document_id,),
        ).fetchone()
    return _row_dict(row)


def save_supervisor_review(
    decision_id: int,
    supervisor: dict[str, Any],
    outcome: str,
    rationale: str,
    *,
    path: Path | str | None = None,
    _conn: sqlite3.Connection | None = None,
) -> str:
    with _policy_transaction(path, _conn) as conn:
        decision = conn.execute("SELECT * FROM decisions WHERE id = ?", (decision_id,)).fetchone()
        if not decision or decision["action"] != "continue_withholding":
            raise ValueError("Supervisor review is only available for a continued-withholding decision")
        if decision["user_id"] == supervisor["id"]:
            raise ValueError("Supervisor concurrence must be recorded by a different person than the decision author")
        if conn.execute("SELECT 1 FROM supervisor_reviews WHERE decision_id = ?", (decision_id,)).fetchone():
            raise ValueError("This decision already has a supervisor review")
        conn.execute(
            "INSERT INTO supervisor_reviews (decision_id, supervisor_id, outcome, rationale, created_at) VALUES (?, ?, ?, ?, ?)",
            (decision_id, supervisor["id"], outcome, rationale, utc_now()),
        )
        disposition = "supervisor_concurred" if outcome == "concur" else "returned_to_analyst"
        status = "completed" if outcome == "concur" else "in_review"
        conn.execute("UPDATE decisions SET disposition = ? WHERE id = ?", (disposition, decision_id))
        conn.execute(
            "UPDATE documents SET status = ?, updated_at = ? WHERE id = ?",
            (status, utc_now(), decision["document_id"]),
        )
        _append_audit(
            conn,
            actor=supervisor["username"],
            event_type="SUPERVISOR_REVIEW_RECORDED",
            object_type="document",
            object_id=decision["document_id"],
            details={"decision_id": decision_id, "outcome": outcome, "disposition": disposition},
        )
    return disposition


def latest_demo_reset_sequence(conn: sqlite3.Connection) -> int:
    return conn.execute("SELECT COALESCE(MAX(sequence),0) FROM audit_events WHERE event_type='DEMO_RESET'").fetchone()[0]


def list_audit_events(
    *, limit: int = 250, object_id: str | None = None, path: Path | str | None = None, since_reset: bool = False
) -> list[dict[str, Any]]:
    with connection(path) as conn:
        if object_id:
            rows = conn.execute(
                "SELECT * FROM audit_events WHERE object_id = ? AND sequence>? ORDER BY sequence DESC LIMIT ?",
                (object_id, latest_demo_reset_sequence(conn) if since_reset else 0, limit),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM audit_events ORDER BY sequence DESC LIMIT ?", (limit,)
            ).fetchall()
    return [_row_dict(row) for row in rows]  # type: ignore[list-item]


def queue_metrics(path: Path | str | None = None) -> dict[str, int]:
    metrics: dict[str, int] = {}
    for document in list_documents(path=path):
        if work_admissible(document):
            metrics[document["status"]] = metrics.get(document["status"], 0) + 1
    metrics["total"] = sum(metrics.values())
    metrics["needs_action"] = sum(
        count for status, count in metrics.items() if status in {"new", "in_review"}
    )
    metrics["downstream"] = sum(
        count for status, count in metrics.items() if status.startswith("awaiting_")
    )
    return metrics


def disposition_metrics(path: Path | str | None = None) -> dict[str, int]:
    """Count the latest analyst disposition recorded for each eligible document."""
    with connection(path) as conn:
        rows = conn.execute(
            """SELECT a.assessment, d.*
            FROM assessments a
            JOIN (
                SELECT document_id, MAX(id) AS latest_id
                FROM assessments
                GROUP BY document_id
            ) latest ON latest.latest_id = a.id
            JOIN documents d ON d.id = a.document_id
            """
        ).fetchall()
    counts: dict[str, int] = {}
    for row in rows:
        if work_admissible(_row_dict(row) or {}):
            counts[row["assessment"]] = counts.get(row["assessment"], 0) + 1
    return counts


def daily_quota_progress(
    user_id: int, *, target: int = 25, path: Path | str | None = None
) -> dict[str, int]:
    with connection(path) as conn:
        rows = conn.execute(
            """SELECT DISTINCT d.*
            FROM decisions x JOIN documents d ON d.id = x.document_id
            WHERE x.user_id = ?
              AND date(x.created_at) = date('now')""",
            (user_id,),
        ).fetchall()
    cleared = sum(eligible_for_review(_row_dict(row) or {}) for row in rows)
    return {"cleared": cleared, "target": target, "remaining": max(0, target - cleared)}


def export_record(document_id: str, path: Path | str | None = None) -> dict[str, Any] | None:
    """Build a coherent read-only bundle for trusted internal/operator callers.

    HTTP callers use export_record_for_session for current authorization and an
    atomic export receipt. This compatibility helper makes no presentation claim.
    """
    with connection(path) as conn:
        conn.execute("BEGIN")
        return _export_record_from_snapshot(conn, document_id)


def export_record_for_session(
    document_id: str, user_id: int, session_token: str, *,
    path: Path | str | None = None,
) -> dict[str, Any] | None:
    """Authorize, snapshot and audit an admin export in one transaction.

    The bundle contains the preceding audit state. Its own prepared-response
    receipt follows that snapshot and references the completed bundle digest;
    it cannot be inside the bundle without creating a circular hash. A receipt
    records preparation, never proof of network delivery or human readership.
    """
    with connection(path) as conn:
        conn.execute("BEGIN IMMEDIATE")
        user = _require_session_actor(conn, user_id, session_token)
        if user["role"] != "admin":
            raise PermissionError("Administrator role required for document export")
        document = _require_document_access(conn, document_id, user)
        if conn.execute("SELECT 1 FROM recommendations WHERE document_id=?", (document_id,)).fetchone():
            _record_recommendation_presentation(conn, document_id, user)
        record = _export_record_from_snapshot(conn, document["id"])
        if record is None:
            raise LookupError("Document not found")
        _append_audit(
            conn, actor=user["username"], event_type="DECISION_RECORD_EXPORTED",
            object_type="document", object_id=document_id,
            details={"format": "json", "operation": "record_export", "outcome": "response_prepared",
                     "record_sha256": record["export_sha256"],
                     "snapshot_sequence": record["audit_snapshot"]["sequence"],
                     "snapshot_head": record["audit_snapshot"]["event_hash"]},
        )
        return record


def _export_record_from_snapshot(conn: sqlite3.Connection, document_id: str) -> dict[str, Any] | None:
    """All reads use the caller's one SQLite transaction, including audit checks."""
    document = _row_dict(conn.execute("SELECT * FROM documents WHERE id=?", (document_id,)).fetchone())
    if not document:
        return None
    recommendation = _row_dict(conn.execute("SELECT * FROM recommendations WHERE document_id=?", (document_id,)).fetchone())
    decision = _row_dict(conn.execute(
        """SELECT d.*, u.username, u.display_name FROM decisions d
        JOIN users u ON u.id=d.user_id WHERE d.document_id=? ORDER BY d.id DESC LIMIT 1""",
        (document_id,),
    ).fetchone())
    assessment = _row_dict(conn.execute(
        """SELECT a.*, u.username, u.display_name FROM assessments a
        JOIN users u ON u.id=a.user_id WHERE a.document_id=? ORDER BY a.id DESC LIMIT 1""",
        (document_id,),
    ).fetchone())
    audit_rows = conn.execute("SELECT * FROM audit_events ORDER BY sequence").fetchall()
    chain = _verify_audit_rows(audit_rows)
    reset_sequence = latest_demo_reset_sequence(conn)
    source_events = {"DOCUMENT_INGESTED", "BUNDLED_DEMO_DOCUMENT_REFRESHED", "TRAINING_DATA_ATTESTED"}
    case_rows = [row for row in audit_rows if row["object_type"] == "document" and row["object_id"] == document_id
                 and (row["sequence"] > reset_sequence or row["event_type"] in source_events)]
    events = [_row_dict(row) for row in case_rows[-250:]]
    result = recommendation.get("result", {}) if recommendation else {}
    findings = result.get("findings", [])
    referrals = result.get("referrals", [])
    selected_finding_ids = set(decision.get("finding_ids", [])) if decision else set()
    relied_findings = [
        item
        for item in findings
        if not selected_finding_ids
        or item.get("finding_id", item.get("rule_id")) in selected_finding_ids
    ]
    action_map = {
        "declassify_candidate": "Declassify — candidate pending authorized determination",
        "redact_then_release_candidate": "Declassify — candidate; separate access redactions pending",
        "continue_withholding": "Continued-protection recommendation; exemption/authority verification pending",
        "refer": "Refer",
        "specialist_review": "Exclude / specialist referral",
        "human_review": "Pending additional authorized review",
    }
    timeline = timeline_for(document, datetime.now(UTC).date())
    packet = review_packet(document)
    exemption = packet.get("exemption", {})
    reviewed_on = decision.get("created_at") if decision else assessment.get("created_at") if assessment else None
    try:
        reviewed_date = datetime.fromisoformat(reviewed_on).astimezone(UTC).strftime("%Y%m%d") if reviewed_on else None
    except (ValueError, TypeError):
        reviewed_date = None
    nara_review_metadata = {
        "schema_note": "NARA-style training mapping only; an initial recommendation is not an official declassification determination.",
        "SecurityClassification": document.get("classification"),
        "PreviousSecurityClassification": document.get("original_classification"),
        "ExemptReason": [],
        "Authority": None,
        "ReviewAction": action_map.get(decision.get("action")) if decision else "Pending",
        "ReviewAgent": decision.get("display_name") if decision else assessment.get("display_name") if assessment else None,
        "ReviewAuthority": None,
        "PrimaryReviewingAgency": document.get("reviewing_agency") or document.get("originating_agency"),
        "ReviewOffice": "declassify demonstration workspace",
        "ReferTo": [item.get("agency") for item in referrals if item.get("agency")],
        "ReviewDate": reviewed_date,
        "DeclassificationDateOrEvent": None,
        "SpecialControls": document.get("markings", []),
    }
    record = {
        "schema": "DeclassifyDecisionRecord/1.0",
        "exported_at": utc_now(),
        "prototype_warning": "UNCLASSIFIED // TRAINING DATA ONLY — NOT FINAL DECLASSIFICATION OR RELEASE AUTHORITY",
        "export_purpose": "unsanitized_decision_record",
        "contains_original_unredacted_text": True,
        "warning": "Includes original unredacted source text; not a sanitized release copy.",
        "export_warning": "Includes original unredacted source text; not a sanitized release copy.",
        "document": document,
        "recommendation": recommendation,
        "decision": decision,
        "nara_review_metadata": nara_review_metadata,
        "review_tracking": timeline,
        "authority_status": "No agency declassification or public-release determination is recorded by this prototype.",
        "candidate_evidence": {"rule_ids": [item.get("rule_id") for item in relied_findings if item.get("rule_id")],
                               "public_references": [item.get("citation") for item in relied_findings if item.get("citation")],
                               "recorded_exception_claim": exemption},
        "policy_provenance": {
            "profile_id": result.get("profile_id"),
            "profile_version": result.get("profile_version"),
            "ruleset_digest": result.get("ruleset_digest"),
            "input_digest": result.get("input_digest"),
            "evaluation_digest": result.get("evaluation_digest"),
        },
        "audit_events": events,
        "audit_chain": chain,
        "audit_snapshot": {
            "sequence": audit_rows[-1]["sequence"] if audit_rows else 0,
            "event_hash": audit_rows[-1]["event_hash"] if audit_rows else GENESIS_HASH,
            "scope": "One SQLite transaction; includes up to 250 document events and the full-chain verification at this snapshot.",
            "includes_current_export_receipt": False,
            "receipt_scope": "An authenticated HTTP export records a response-prepared receipt after this snapshot; it does not prove delivery.",
        },
    }
    record["export_sha256"] = hashlib.sha256(canonical_json(record).encode("utf-8")).hexdigest()
    return record
