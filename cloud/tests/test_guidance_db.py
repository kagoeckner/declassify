"""Backwards-compatible request-context storage and exact guidance snapshots."""

from __future__ import annotations

import sqlite3

import pytest

from app import db


def test_existing_request_table_migrates_without_losing_accounts_or_history(tmp_path):
    path = tmp_path / "legacy.db"
    old_schema = db.SCHEMA.replace("    context_json TEXT NOT NULL DEFAULT '{}',\n", "")
    with sqlite3.connect(path) as conn:
        conn.executescript(old_schema)
    admin = db.create_admin("admin", "migration-test-password-2026", path=path)
    token, _ = db.create_session(admin["id"], path)
    db.insert_document({"id": "SOURCE", "body": "Synthetic source."}, path=path)
    with db.connection(path) as conn:
        conn.execute("""INSERT INTO generation_attempts
            (owner_id,document_id,excerpt,question,prompt,model,model_revision,request_session_digest,created_at)
            VALUES (?,?,?,?,?,?,?,?,?)""", (admin["id"], "SOURCE", "Synthetic source.", "What?", "[]", "model", "revision", db.token_digest(token), db.utc_now()))
    db.init_database(path)
    original = db.list_generation_attempts(token, path)[0]
    assert original["context"] == {} and original["status"] == "pending"
    assert db.get_user("admin", path)["id"] == admin["id"]
    assert db.get_session_user(token, path)[0]["id"] == admin["id"]
    assert db.verify_audit_chain(path)["valid"]


@pytest.mark.parametrize("context", [[], {"bad": float("nan")}, {"huge": "x" * 8193}])
def test_invalid_context_cannot_create_partial_history(tmp_path, context):
    path = tmp_path / "context.db"
    db.init_database(path)
    admin = db.create_admin("admin", "context-test-password-2026", path=path)
    token, _ = db.create_session(admin["id"], path)
    db.insert_document({"id": "SOURCE", "body": "Synthetic source."}, path=path)
    with pytest.raises(ValueError):
        db.begin_generation_attempt(token, document_id="SOURCE", excerpt="Synthetic source.", question="What?", prompt="[]", model="model", model_revision="revision", context=context, path=path)
    assert db.list_generation_attempts(token, path) == []
    assert db.verify_audit_chain(path)["valid"]
