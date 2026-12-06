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
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Iterator

from .security import hash_password, new_token, secure_compare, token_digest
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
    db_path = Path(path or settings.database_path)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path, timeout=10)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode = WAL")
    try:
        yield conn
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

CREATE INDEX IF NOT EXISTS idx_documents_status ON documents(status);
CREATE INDEX IF NOT EXISTS idx_decisions_document ON decisions(document_id);
CREATE INDEX IF NOT EXISTS idx_audit_object ON audit_events(object_type, object_id);
CREATE INDEX IF NOT EXISTS idx_generated_answers_owner_saved ON generated_answers(owner_id, saved_at, id);
CREATE INDEX IF NOT EXISTS idx_generation_attempts_owner_created ON generation_attempts(owner_id, created_at, id);
"""


def init_database(path: Path | str | None = None) -> None:
    with connection(path) as conn:
        conn.executescript(SCHEMA)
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
        row = conn.execute(
            "SELECT source_type, status, content_sha256, classification, metadata_json FROM documents WHERE id = ?",
            (document["id"],),
        ).fetchone()
        if (
            not row
            or row["source_type"] != "bundled_text_pdf"
            or row["status"] != "new"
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
                "markings": [profile["classification"]],
                "permanent_historical_value": profile["permanent_historical_value"] == "true",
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
            }
            inserted = insert_document(document, actor="system", path=path)
            if not inserted:
                refresh_bundled_demo_document(document, path=path)
            count += int(inserted)
        with connection(path) as conn:
            stale_ids = [
                row["id"]
                for row in conn.execute(
                    """SELECT d.id FROM documents d
                    WHERE d.source_type = 'bundled_text_pdf' AND d.status = 'new'
                      AND NOT EXISTS (SELECT 1 FROM generated_answers a WHERE a.document_id = d.id)
                      AND NOT EXISTS (SELECT 1 FROM generation_attempts g WHERE g.document_id = d.id)"""
                ).fetchall()
                if row["id"] not in bundled_ids
            ]
            if stale_ids:
                placeholders = ",".join("?" for _ in stale_ids)
                conn.execute(f"DELETE FROM documents WHERE id IN ({placeholders})", stale_ids)
                _append_audit(
                    conn,
                    actor="system",
                    event_type="STALE_BUNDLED_DOCUMENTS_REMOVED",
                    object_type="system",
                    object_id="bootstrap",
                    details={"record_ids": stale_ids, "count": len(stale_ids)},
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


def create_session(user_id: int, path: Path | str | None = None) -> tuple[str, str]:
    token = new_token()
    csrf = new_token(24)
    now = datetime.now(UTC)
    expires = now + timedelta(hours=settings.session_hours)
    with connection(path) as conn:
        conn.execute("BEGIN IMMEDIATE")
        if not conn.execute("SELECT 1 FROM users WHERE id = ? AND active = 1", (user_id,)).fetchone():
            raise PermissionError("Account is inactive or unavailable")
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


def _answer_dict(row: sqlite3.Row) -> dict[str, Any]:
    answer = dict(row)
    answer["generation_settings"] = json.loads(answer.pop("generation_settings_json"))
    return answer


def _validate_generation_text(fields: dict[str, str]) -> None:
    for name, value in fields.items():
        maximum = GENERATION_TEXT_LIMITS[name]
        if not isinstance(value, str) or not value.strip() or len(value) > maximum or "\x00" in value:
            raise ValueError(f"{name} must contain 1–{maximum} characters without null characters")


def _attempt_dict(row: sqlite3.Row) -> dict[str, Any]:
    attempt = dict(row)
    attempt.pop("request_session_digest", None)
    attempt["context"] = json.loads(attempt.pop("context_json", "{}"))
    return attempt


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
    path: Path | str | None = None,
) -> dict[str, Any]:
    """Journal an accepted question before network I/O; keep the cookie only as a digest."""
    _validate_generation_text({
        "document_id": document_id, "excerpt": excerpt, "question": question,
        "prompt": prompt, "model": model, "model_revision": model_revision,
    })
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
        if not conn.execute("SELECT 1 FROM documents WHERE id = ?", (document_id,)).fetchone():
            raise LookupError("Document not found")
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
        if attempt is None or not secure_compare(token_digest(session_token), attempt["request_session_digest"]):
            raise LookupError("Generation attempt not found")
        if attempt["status"] != "pending":
            return
        user, _ = _session_user(conn, session_token)
        if user is None or user["id"] != attempt["owner_id"]:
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
            """SELECT * FROM generation_attempts WHERE owner_id = ?
            ORDER BY created_at DESC, id DESC LIMIT 100""", (user["id"],)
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
    path: Path | str | None = None,
) -> dict[str, Any]:
    """Persist an unsaved generation only if the original session is still active."""
    _validate_generation_text({
        "document_id": document_id, "excerpt": excerpt, "question": question,
        "prompt": prompt, "model": model, "model_revision": model_revision,
        "output": output, "request_id": request_id,
    })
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
        if not conn.execute("SELECT 1 FROM documents WHERE id = ?", (document_id,)).fetchone():
            raise LookupError("Document not found")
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
        if row is None:
            raise LookupError("Answer not found")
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
        return _answer_dict(row) if row else None


def list_saved_answers(
    session_token: str, *, path: Path | str | None = None
) -> list[dict[str, Any]]:
    with connection(path) as conn:
        conn.execute("BEGIN")
        user = _require_answer_session(conn, session_token)
        rows = conn.execute(
            """SELECT * FROM generated_answers WHERE owner_id = ? AND saved_at IS NOT NULL
            ORDER BY saved_at DESC, id DESC""", (user["id"],)
        ).fetchall()
        return [_answer_dict(row) for row in rows]


def delete_session(token: str | None, path: Path | str | None = None) -> None:
    if not token:
        return
    with connection(path) as conn:
        conn.execute("DELETE FROM sessions WHERE token_hash = ?", (token_digest(token),))


def list_documents(
    *, status: str | None = None, query: str | None = None, path: Path | str | None = None
) -> list[dict[str, Any]]:
    clauses: list[str] = [
        "d.document_date IS NOT NULL",
        "CAST(strftime('%Y', d.document_date) AS INTEGER) + 25 = CAST(strftime('%Y', 'now') AS INTEGER)",
    ]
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
    return [_row_dict(row) for row in rows]  # type: ignore[list-item]


def next_eligible_undecided_document(
    *, excluding: str, path: Path | str | None = None
) -> dict[str, Any] | None:
    with connection(path) as conn:
        row = conn.execute(
            """SELECT d.* FROM documents d
            WHERE d.id != ?
              AND d.document_date IS NOT NULL
              AND CAST(strftime('%Y', d.document_date) AS INTEGER) + 25 = CAST(strftime('%Y', 'now') AS INTEGER)
              AND NOT EXISTS (SELECT 1 FROM decisions x WHERE x.document_id = d.id)
            ORDER BY d.document_date ASC, d.id ASC
            LIMIT 1""",
            (excluding,),
        ).fetchone()
    return _row_dict(row)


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


def save_assessment(
    document_id: str,
    user: dict[str, Any],
    assessment: str,
    rationale: str,
    *,
    path: Path | str | None = None,
) -> None:
    with connection(path) as conn:
        conn.execute("BEGIN IMMEDIATE")
        conn.execute(
            "INSERT INTO assessments (document_id, user_id, assessment, rationale, created_at) VALUES (?, ?, ?, ?, ?)",
            (document_id, user["id"], assessment, rationale, utc_now()),
        )
        conn.execute(
            "UPDATE documents SET status = 'in_review', assigned_to = ?, updated_at = ? WHERE id = ?",
            (user["id"], utc_now(), document_id),
        )
        _append_audit(
            conn,
            actor=user["username"],
            event_type="ANALYST_INITIAL_RECOMMENDATION_SUBMITTED",
            object_type="document",
            object_id=document_id,
            details={"assessment": assessment, "recommendation_was_hidden": True},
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
) -> int:
    disposition = "pending_supervisor" if action == "continue_withholding" else "final_candidate"
    status = {
        "continue_withholding": "awaiting_supervisor",
        "specialist_review": "awaiting_specialist",
        "refer": "awaiting_equity_review",
    }.get(action, "awaiting_reviewer")
    with connection(path) as conn:
        conn.execute("BEGIN IMMEDIATE")
        document = conn.execute("SELECT status, equity_agencies FROM documents WHERE id = ?", (document_id,)).fetchone()
        latest = conn.execute(
            "SELECT disposition FROM decisions WHERE document_id = ? ORDER BY id DESC LIMIT 1",
            (document_id,),
        ).fetchone()
        if not document or document["status"] != "in_review":
            raise ValueError("The case is not open for an analyst disposition")
        if latest and latest["disposition"] != "returned_to_analyst":
            raise ValueError("The current disposition is already locked")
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
                "pending_equity_route_after_dod_adjudication": equity_agencies,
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
) -> str:
    with connection(path) as conn:
        conn.execute("BEGIN IMMEDIATE")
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


def list_audit_events(
    *, limit: int = 250, object_id: str | None = None, path: Path | str | None = None
) -> list[dict[str, Any]]:
    with connection(path) as conn:
        if object_id:
            rows = conn.execute(
                "SELECT * FROM audit_events WHERE object_id = ? ORDER BY sequence DESC LIMIT ?",
                (object_id, limit),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM audit_events ORDER BY sequence DESC LIMIT ?", (limit,)
            ).fetchall()
    return [_row_dict(row) for row in rows]  # type: ignore[list-item]


def queue_metrics(path: Path | str | None = None) -> dict[str, int]:
    with connection(path) as conn:
        rows = conn.execute(
            """SELECT status, COUNT(*) AS count FROM documents
            WHERE document_date IS NOT NULL
              AND CAST(strftime('%Y', document_date) AS INTEGER) + 25 = CAST(strftime('%Y', 'now') AS INTEGER)
            GROUP BY status"""
        ).fetchall()
    metrics = {row["status"]: row["count"] for row in rows}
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
            """SELECT a.assessment, COUNT(*) AS count
            FROM assessments a
            JOIN (
                SELECT document_id, MAX(id) AS latest_id
                FROM assessments
                GROUP BY document_id
            ) latest ON latest.latest_id = a.id
            JOIN documents d ON d.id = a.document_id
            WHERE d.document_date IS NOT NULL
              AND CAST(strftime('%Y', d.document_date) AS INTEGER) + 25 = CAST(strftime('%Y', 'now') AS INTEGER)
            GROUP BY a.assessment"""
        ).fetchall()
    return {row["assessment"]: row["count"] for row in rows}


def daily_quota_progress(
    user_id: int, *, target: int = 25, path: Path | str | None = None
) -> dict[str, int]:
    with connection(path) as conn:
        row = conn.execute(
            """SELECT COUNT(DISTINCT x.document_id) AS count
            FROM decisions x JOIN documents d ON d.id = x.document_id
            WHERE x.user_id = ?
              AND date(x.created_at) = date('now')
              AND CAST(strftime('%Y', d.document_date) AS INTEGER) + 25 = CAST(strftime('%Y', 'now') AS INTEGER)""",
            (user_id,),
        ).fetchone()
    cleared = int(row["count"] if row else 0)
    return {"cleared": cleared, "target": target, "remaining": max(0, target - cleared)}


def export_record(document_id: str, path: Path | str | None = None) -> dict[str, Any] | None:
    document = get_document(document_id, path)
    if not document:
        return None
    recommendation = get_recommendation(document_id, path)
    decision = get_latest_decision(document_id, path)
    events = list(reversed(list_audit_events(object_id=document_id, path=path)))
    chain = verify_audit_chain(path)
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
        "continue_withholding": "Exempt — candidate pending required concurrence",
        "refer": "Refer",
        "specialist_review": "Exclude / specialist referral",
        "human_review": "Pending additional authorized review",
    }
    nara_review_metadata = {
        "schema_note": "Field names align to NARA Bulletin 2025-01; values remain prototype candidates.",
        "SecurityClassification": document.get("classification"),
        "PreviousSecurityClassification": document.get("original_classification"),
        "ExemptReason": [item.get("rule_id") for item in relied_findings if item.get("rule_id")],
        "Authority": [item.get("citation") for item in relied_findings if item.get("citation")],
        "ReviewAction": action_map.get(decision.get("action")) if decision else "Pending",
        "ReviewAgent": decision.get("display_name") if decision else None,
        "ReviewAuthority": document.get("guide_profile"),
        "PrimaryReviewingAgency": document.get("reviewing_agency") or document.get("originating_agency"),
        "ReviewOffice": "declassify demonstration workspace",
        "ReferTo": [item.get("agency") for item in referrals if item.get("agency")],
        "ReviewDate": datetime.now(UTC).strftime("%Y%m%d"),
        "DeclassificationDateOrEvent": result.get("automatic_declassification_date"),
        "SpecialControls": document.get("markings", []),
    }
    record = {
        "schema": "DeclassifyDecisionRecord/1.0",
        "exported_at": utc_now(),
        "prototype_warning": "UNCLASSIFIED // TRAINING DATA ONLY — NOT FINAL DECLASSIFICATION OR RELEASE AUTHORITY",
        "document": document,
        "recommendation": recommendation,
        "decision": decision,
        "nara_review_metadata": nara_review_metadata,
        "policy_provenance": {
            "profile_id": result.get("profile_id"),
            "profile_version": result.get("profile_version"),
            "ruleset_digest": result.get("ruleset_digest"),
            "input_digest": result.get("input_digest"),
            "evaluation_digest": result.get("evaluation_digest"),
        },
        "audit_events": events,
        "audit_chain": chain,
    }
    record["export_sha256"] = hashlib.sha256(canonical_json(record).encode("utf-8")).hexdigest()
    return record
