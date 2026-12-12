from __future__ import annotations

import json
from datetime import UTC, datetime
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest

from app import db
from app.security import token_digest


PASSWORD = "generation journal test password 2026"
SOURCE = {
    "document_id": "JOURNAL-SYNTHETIC",
    "excerpt": "Jordan Lee was assigned to prepare a one-page agenda.",
    "question": "What was Jordan assigned to prepare?",
    "prompt": '[{"role":"user","content":"What was Jordan assigned to prepare?"}]',
    "model": "Qwen/Qwen2.5-0.5B-Instruct",
    "model_revision": "7ae557604adf67be50417f59c2c2f167def9a775",
}


@pytest.fixture
def journal_database(tmp_path):
    path = tmp_path / "journal.db"
    db.init_database(path)
    admin = db.create_admin("owner", PASSWORD, path=path)
    alice = db.create_regular_user(admin["id"], "alice", PASSWORD, path=path)
    bob = db.create_regular_user(admin["id"], "bob", PASSWORD, path=path)
    tokens = {user["username"]: db.create_session(user["id"], path)[0] for user in (admin, alice, bob)}
    db.insert_document({"id": SOURCE["document_id"], "body": SOURCE["excerpt"], "source_type": "bundled_text_pdf", "document_date": f"{datetime.now(UTC).year - 25}-01-01"}, path=path)
    db.claim_document(SOURCE["document_id"], alice["id"], tokens["alice"], path=path)
    db.insert_document({"id": "BOB-SOURCE", "body": SOURCE["excerpt"], "source_type": "synthetic", "document_date": f"{datetime.now(UTC).year - 25}-01-01"}, path=path)
    db.claim_document("BOB-SOURCE", bob["id"], tokens["bob"], path=path)
    return path, admin, alice, bob, tokens


def begin(path, token, **overrides):
    return db.begin_generation_attempt(token, **{**SOURCE, **overrides}, path=path)


def answer(path, token, **overrides):
    values = {**SOURCE, "output": "A one-page agenda.", "generation_settings": {"max_tokens": 64},
              "elapsed_seconds": 1.25, "request_id": "journal-result-001", **overrides}
    return db.record_generated_answer(token, **values, path=path)


def test_begin_persists_question_before_network_without_cookie_disclosure(journal_database):
    path, _, alice, _, tokens = journal_database
    pending = begin(path, tokens["alice"])
    assert pending["owner_id"] == alice["id"]
    assert pending["status"] == "pending"
    assert pending["finished_at"] is None
    assert pending["answer_id"] is None
    assert pending["error_code"] is None
    assert "request_session_digest" not in pending
    for field, expected in SOURCE.items():
        assert pending[field] == expected
    db.init_database(path)
    assert db.list_generation_attempts(tokens["alice"], path) == [pending]
    assert db.list_generation_attempts(tokens["bob"], path) == []
    with db.connection(path) as conn:
        raw = dict(conn.execute("SELECT * FROM generation_attempts WHERE id = ?", (pending["id"],)).fetchone())
        assert raw.pop("request_session_digest") == token_digest(tokens["alice"])
        assert tokens["alice"] not in json.dumps(raw)
        assert conn.execute("SELECT COUNT(*) FROM generated_answers").fetchone()[0] == 0
    assert token_digest(tokens["alice"]) not in json.dumps(db.list_generation_attempts(tokens["alice"], path))


@pytest.mark.parametrize("error_code", ["busy", "unavailable", "timeout", "invalid_response"])
def test_safe_failures_remain_in_owned_persistent_history_without_output(journal_database, error_code):
    path, _, _, _, tokens = journal_database
    pending = begin(path, tokens["alice"])
    db.finish_generation_attempt(tokens["alice"], pending["id"], error_code=error_code, path=path)
    db.init_database(path)
    failed = db.list_generation_attempts(tokens["alice"], path)[0]
    assert failed["status"] == "failed"
    assert failed["error_code"] == error_code
    assert failed["finished_at"]
    assert failed["answer_id"] is None
    assert "output" not in failed
    assert db.list_saved_answers(tokens["alice"], path=path) == []
    assert db.verify_audit_chain(path)["valid"]


def test_success_links_owned_matching_draft_and_finalization_is_idempotent(journal_database):
    path, _, _, _, tokens = journal_database
    pending = begin(path, tokens["alice"])
    generated = answer(path, tokens["alice"])
    db.finish_generation_attempt(tokens["alice"], pending["id"], answer_id=generated["id"], path=path)
    completed = db.list_generation_attempts(tokens["alice"], path)[0]
    assert completed["status"] == "completed"
    assert completed["answer_id"] == generated["id"]
    assert completed["error_code"] is None
    assert db.list_saved_answers(tokens["alice"], path=path) == []
    db.finish_generation_attempt(tokens["alice"], pending["id"], answer_id=generated["id"], path=path)
    assert db.list_generation_attempts(tokens["alice"], path)[0] == completed
    events = [event for event in db.list_audit_events(path=path) if event["event_type"] == "GENERATION_ATTEMPT_FINISHED"]
    assert len(events) == 1


def test_only_exact_original_session_can_finalize_pending_attempt(journal_database):
    path, _, alice, _, tokens = journal_database
    pending = begin(path, tokens["alice"])
    other_alice_session, _ = db.create_session(alice["id"], path)
    for token in (tokens["bob"], tokens["owner"], other_alice_session, "forged-token"):
        with pytest.raises(LookupError):
            db.finish_generation_attempt(token, pending["id"], error_code="timeout", path=path)
    with pytest.raises(PermissionError):
        db.finish_generation_attempt("", pending["id"], error_code="timeout", path=path)
    for attempt_id in (0, -1, 2**100, "1 OR 1=1", True, 99999):
        with pytest.raises(LookupError):
            db.finish_generation_attempt(tokens["alice"], attempt_id, error_code="timeout", path=path)
    assert db.list_generation_attempts(tokens["alice"], path)[0]["status"] == "pending"


def test_unowned_or_mismatched_answers_and_raw_error_details_are_rejected(journal_database):
    path, _, _, _, tokens = journal_database
    pending = begin(path, tokens["alice"])
    other_owner = answer(path, tokens["bob"], document_id="BOB-SOURCE")
    different_question = answer(path, tokens["alice"], question="A different question?")
    for answer_id in (other_owner["id"], different_question["id"], 99999, 2**100, "1 OR 1=1"):
        with pytest.raises(LookupError):
            db.finish_generation_attempt(tokens["alice"], pending["id"], answer_id=answer_id, path=path)
    with pytest.raises(ValueError, match="safe error code"):
        db.finish_generation_attempt(tokens["alice"], pending["id"], path=path)
    with pytest.raises(ValueError, match="Invalid generation error code"):
        db.finish_generation_attempt(tokens["alice"], pending["id"], error_code="RAW-UPSTREAM-SECRET", path=path)
    with pytest.raises(ValueError, match="both"):
        db.finish_generation_attempt(tokens["alice"], pending["id"], answer_id=different_question["id"], error_code="timeout", path=path)
    assert db.list_generation_attempts(tokens["alice"], path)[0]["status"] == "pending"
    assert "RAW-UPSTREAM-SECRET" not in json.dumps(db.list_audit_events(path=path))


@pytest.mark.parametrize("revocation", ["logout", "deletion", "expiry", "inactive"])
def test_revoked_inflight_request_cancels_without_persisting_answer(journal_database, revocation):
    path, admin, alice, _, tokens = journal_database
    pending = begin(path, tokens["alice"])
    if revocation == "logout":
        db.delete_session(tokens["alice"], path)
    elif revocation == "deletion":
        db.deactivate_regular_user(admin["id"], alice["id"], path=path)
    else:
        with db.connection(path) as conn:
            if revocation == "expiry":
                conn.execute("UPDATE sessions SET expires_at = '2000-01-01T00:00:00+00:00' WHERE token_hash = ?", (token_digest(tokens["alice"]),))
            else:
                conn.execute("UPDATE users SET active = 0 WHERE id = ?", (alice["id"],))
    with pytest.raises(PermissionError):
        answer(path, tokens["alice"])
    db.finish_generation_attempt(tokens["alice"], pending["id"], path=path)
    db.init_database(path)
    with db.connection(path) as conn:
        cancelled = dict(conn.execute("SELECT * FROM generation_attempts WHERE id = ?", (pending["id"],)).fetchone())
        assert conn.execute("SELECT COUNT(*) FROM generated_answers").fetchone()[0] == 0
    assert cancelled["status"] == "cancelled"
    assert cancelled["finished_at"]
    assert cancelled["answer_id"] is None
    assert cancelled["error_code"] is None
    assert cancelled["prompt"] == SOURCE["prompt"]
    with pytest.raises(PermissionError):
        db.list_generation_attempts(tokens["alice"], path)
    with pytest.raises(PermissionError):
        begin(path, tokens["alice"])
    assert db.verify_audit_chain(path)["valid"]


def test_logout_after_answer_commit_cancels_attempt_without_linking_result(journal_database):
    path, _, _, _, tokens = journal_database
    pending = begin(path, tokens["alice"])
    generated = answer(path, tokens["alice"])
    db.delete_session(tokens["alice"], path)
    db.finish_generation_attempt(tokens["alice"], pending["id"], answer_id=generated["id"], path=path)
    with db.connection(path) as conn:
        cancelled = conn.execute("SELECT status, answer_id FROM generation_attempts WHERE id = ?", (pending["id"],)).fetchone()
        assert conn.execute("SELECT COUNT(*) FROM generated_answers").fetchone()[0] == 1
    assert cancelled["status"] == "cancelled"
    assert cancelled["answer_id"] is None
    with pytest.raises(PermissionError):
        db.get_owned_answer(tokens["alice"], generated["id"], path=path)


def test_journal_and_password_upgrade_audit_exclude_source_passwords_and_tokens(journal_database):
    path, _, alice, _, tokens = journal_database
    marker = "SOURCE-AND-PROMPT-MUST-NOT-ENTER-AUDIT"
    pending = begin(path, tokens["alice"], excerpt=marker, question=marker, prompt=marker)
    db.finish_generation_attempt(tokens["alice"], pending["id"], error_code="invalid_response", path=path)
    old_hash = db.get_user("alice", path)["password_hash"]
    replacement = "replacement-password-hash-private"
    assert db.upgrade_password_hash(alice["id"], old_hash, replacement, path=path)
    audit = json.dumps(db.list_audit_events(path=path))
    for secret in (marker, PASSWORD, old_hash, replacement, tokens["alice"], token_digest(tokens["alice"])):
        assert secret not in audit
    assert db.verify_audit_chain(path)["valid"]


def test_owned_journal_is_bounded_to_latest_100_requests(journal_database):
    path, _, _, _, tokens = journal_database
    created = [begin(path, tokens["alice"]) for _ in range(101)]
    rows = db.list_generation_attempts(tokens["alice"], path)
    assert [row["id"] for row in rows] == [row["id"] for row in reversed(created[1:])]
    assert all("request_session_digest" not in row for row in rows)
    assert db.list_generation_attempts(tokens["bob"], path) == []


def test_failed_attempt_preserves_bundled_source_during_stale_cleanup(journal_database, monkeypatch, tmp_path):
    path, _, _, _, tokens = journal_database
    pending = begin(path, tokens["alice"])
    db.finish_generation_attempt(tokens["alice"], pending["id"], error_code="unavailable", path=path)
    db.insert_document({"id": "UNREFERENCED", "body": "Stale unused fixture.", "source_type": "bundled_text_pdf"}, path=path)
    fixtures = tmp_path / "data" / "demo_documents" / "pdfs"
    fixtures.mkdir(parents=True)
    (fixtures / "upload_profiles.json").write_text("{}", encoding="utf-8")
    monkeypatch.setattr(db, "PROJECT_ROOT", tmp_path)
    assert db.seed_demo_documents(path) == 0
    archived = db.get_document("UNREFERENCED", path)
    assert archived["archived_training_edition"] is True
    assert archived["body"] == "Stale unused fixture."
    assert db.get_document(SOURCE["document_id"], path)
    assert db.list_generation_attempts(tokens["alice"], path)[0]["status"] == "failed"


@pytest.mark.parametrize("overrides", [{"excerpt": "x" * 1201}, {"question": "x" * 201}, {"prompt": "x" * 6001}, {"model_revision": ""}])
def test_begin_uses_same_snapshot_validation_as_answers(journal_database, overrides):
    path, _, _, _, tokens = journal_database
    with pytest.raises(ValueError):
        begin(path, tokens["alice"], **overrides)
    assert db.list_generation_attempts(tokens["alice"], path) == []


def test_password_upgrade_is_atomic_and_does_not_restore_deleted_user(journal_database):
    path, admin, alice, _, tokens = journal_database
    old_hash = db.get_user("alice", path)["password_hash"]
    ready = Barrier(2)

    def upgrade(replacement):
        ready.wait(timeout=10)
        return db.upgrade_password_hash(alice["id"], old_hash, replacement, path=path)

    with ThreadPoolExecutor(max_workers=2) as pool:
        changed = list(pool.map(upgrade, ("new-hash-one", "new-hash-two")))
    assert sorted(changed) == [False, True]
    current_hash = db.get_user("alice", path)["password_hash"]
    assert current_hash in {"new-hash-one", "new-hash-two"}
    assert not db.upgrade_password_hash(alice["id"], old_hash, "stale-replacement", path=path)
    assert not db.upgrade_password_hash(alice["id"], current_hash, current_hash, path=path)
    assert not db.upgrade_password_hash(99999, current_hash, "missing-account", path=path)
    assert db.get_session_user(tokens["alice"], path)[0]["id"] == alice["id"]
    db.deactivate_regular_user(admin["id"], alice["id"], path=path)
    assert not db.upgrade_password_hash(alice["id"], current_hash, "must-not-restore", path=path)
    assert db.get_user("alice", path) is None
    assert db.get_session_user(tokens["alice"], path) == (None, None)
    with db.connection(path) as conn:
        row = conn.execute("SELECT active, password_hash FROM users WHERE id = ?", (alice["id"],)).fetchone()
    assert row["active"] == 0 and row["password_hash"] == ""
    assert len([event for event in db.list_audit_events(path=path) if event["event_type"] == "PASSWORD_HASH_UPGRADED"]) == 1
    assert db.verify_audit_chain(path)["valid"]
