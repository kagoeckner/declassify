from __future__ import annotations

import json
from datetime import UTC, datetime
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest

from app import db
from app.security import token_digest


PASSWORD = "owned answer test password 2026"
GENERATION = {
    "document_id": "SYNTHETIC-QUESTION",
    "excerpt": "Jordan Lee was assigned to prepare a one-page agenda for the open meeting.",
    "question": "What was Jordan Lee assigned to prepare?",
    "prompt": "Answer only from this synthetic excerpt. Jordan Lee was assigned to prepare a one-page agenda.",
    "model": "Qwen/Qwen2.5-0.5B-Instruct",
    "model_revision": "7ae557604adf67be50417f59c2c2f167def9a775",
    "output": "Jordan Lee was assigned to prepare a one-page agenda for the open meeting.",
    "generation_settings": {"max_tokens": 40, "temperature": 0},
    "elapsed_seconds": 4.223918,
    "request_id": "synthetic-generation-request-001",
}


@pytest.fixture
def answers_database(tmp_path):
    path = tmp_path / "answers.db"
    db.init_database(path)
    admin = db.create_admin("owner", PASSWORD, path=path)
    alice = db.create_regular_user(admin["id"], "alice", PASSWORD, path=path)
    bob = db.create_regular_user(admin["id"], "bob", PASSWORD, path=path)
    tokens = {user["username"]: db.create_session(user["id"], path)[0] for user in (admin, alice, bob)}
    db.insert_document({
        "id": GENERATION["document_id"], "body": GENERATION["excerpt"],
        "document_date": f"{datetime.now(UTC).year - 25}-01-01",
        "source_type": "bundled_text_pdf",
    }, path=path)
    db.claim_document(GENERATION["document_id"], alice["id"], tokens["alice"], path=path)
    return path, admin, alice, bob, tokens


def generate(path, token, **overrides):
    return db.record_generated_answer(token, **{**GENERATION, **overrides}, path=path)


def test_draft_requires_explicit_save_and_keeps_original_snapshot_after_reopen(answers_database):
    path, _, alice, _, tokens = answers_database
    draft = generate(path, tokens["alice"])
    assert draft["owner_id"] == alice["id"]
    assert draft["saved_at"] is None
    assert draft["created_at"]
    for field, expected in GENERATION.items():
        assert draft[field] == expected
    assert "generation_settings_json" not in draft
    assert "password_hash" not in draft
    assert tokens["alice"] not in json.dumps(draft)
    assert db.list_saved_answers(tokens["alice"], path=path) == []
    assert db.get_owned_answer(tokens["alice"], draft["id"], path=path) == draft
    with db.connection(path) as conn:
        conn.execute("UPDATE documents SET body = ? WHERE id = ?", ("Updated source.", GENERATION["document_id"]))
    saved = db.save_answer(tokens["alice"], draft["id"], path=path)
    assert saved["saved_at"]
    db.init_database(path)
    assert db.get_owned_answer(tokens["alice"], draft["id"], path=path) == saved
    assert db.list_saved_answers(tokens["alice"], path=path) == [saved]
    assert saved["excerpt"] == GENERATION["excerpt"]
    assert saved["output"] == GENERATION["output"]


def test_other_users_and_admin_cannot_read_or_save_owned_drafts_or_saved_answers(answers_database):
    path, _, _, _, tokens = answers_database
    draft = generate(path, tokens["alice"])
    for phase in ("draft", "saved"):
        if phase == "saved":
            db.save_answer(tokens["alice"], draft["id"], path=path)
        for other in ("bob", "owner"):
            assert db.get_owned_answer(tokens[other], draft["id"], path=path) is None
            assert db.list_saved_answers(tokens[other], path=path) == []
            with pytest.raises(LookupError, match="Answer not found"):
                db.save_answer(tokens[other], draft["id"], path=path)
    for crafted in (0, -1, 99999, 2**100, "1 OR 1=1", "1", True):
        assert db.get_owned_answer(tokens["alice"], crafted, path=path) is None
        with pytest.raises(LookupError):
            db.save_answer(tokens["alice"], crafted, path=path)


def test_recoverable_drafts_remain_private_and_follow_current_case_access(answers_database):
    path, admin, alice, bob, tokens = answers_database
    first = generate(path, tokens["alice"], request_id="recover-first")
    second = generate(path, tokens["alice"], request_id="recover-second")
    saved = generate(path, tokens["alice"], request_id="already-saved")
    db.save_answer(tokens["alice"], saved["id"], path=path)
    assert [item["id"] for item in db.list_draft_answers(tokens["alice"], path=path)] == [second["id"], first["id"]]
    assert db.list_draft_answers(tokens["bob"], path=path) == []
    assert db.list_draft_answers(tokens["owner"], path=path) == []
    db.assign_document(GENERATION["document_id"], bob["id"], admin["id"], tokens["owner"], path=path)
    assert db.list_draft_answers(tokens["alice"], path=path) == []
    assert db.list_draft_answers(tokens["bob"], path=path) == []
    db.assign_document(GENERATION["document_id"], alice["id"], admin["id"], tokens["owner"], path=path)
    db.delete_session(tokens["alice"], path)
    with pytest.raises(PermissionError):
        db.list_draft_answers(tokens["alice"], path=path)
    replacement = db.create_session(alice["id"], path)[0]
    assert [item["id"] for item in db.list_draft_answers(replacement, path=path)] == [second["id"], first["id"]]


def test_concurrent_saves_are_idempotent_and_only_audit_first_save(answers_database):
    path, _, _, _, tokens = answers_database
    draft = generate(path, tokens["alice"])
    ready = Barrier(2)

    def save(_):
        ready.wait(timeout=10)
        return db.save_answer(tokens["alice"], draft["id"], path=path)

    with ThreadPoolExecutor(max_workers=2) as pool:
        saved = list(pool.map(save, range(2)))
    assert saved[0] == saved[1]
    events = [event for event in db.list_audit_events(path=path) if event["event_type"] == "ANSWER_SAVED"]
    assert len(events) == 1
    assert db.verify_audit_chain(path)["valid"]


@pytest.mark.parametrize("revocation", ["logout", "deletion", "expiry", "inactive"])
def test_revoked_session_cannot_record_after_inference_or_save_read_list(answers_database, revocation):
    path, admin, alice, _, tokens = answers_database
    saved = db.save_answer(tokens["alice"], generate(path, tokens["alice"])["id"], path=path)
    draft = generate(path, tokens["alice"], request_id="second-draft")
    # A model call could be running while these changes take effect.
    assert db.get_session_user(tokens["alice"], path)[0]["id"] == alice["id"]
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
    for operation in (
        lambda: generate(path, tokens["alice"], request_id="in-flight-after-revoke"),
        lambda: db.save_answer(tokens["alice"], draft["id"], path=path),
        lambda: db.save_answer(tokens["alice"], saved["id"], path=path),
        lambda: db.get_owned_answer(tokens["alice"], saved["id"], path=path),
        lambda: db.list_saved_answers(tokens["alice"], path=path),
        lambda: db.list_draft_answers(tokens["alice"], path=path),
    ):
        with pytest.raises(PermissionError):
            operation()
    db.init_database(path)
    with db.connection(path) as conn:
        rows = conn.execute("SELECT * FROM generated_answers WHERE owner_id = ? ORDER BY id", (alice["id"],)).fetchall()
    assert len(rows) == 2
    assert rows[0]["saved_at"] == saved["saved_at"]
    assert rows[1]["saved_at"] is None
    assert rows[0]["output"] == GENERATION["output"]
    assert db.get_owned_answer(tokens["owner"], saved["id"], path=path) is None
    assert db.verify_audit_chain(path)["valid"]


def test_revocation_applies_to_exact_session_not_another_session_of_same_owner(answers_database):
    path, _, alice, _, tokens = answers_database
    other_session, _ = db.create_session(alice["id"], path)
    db.delete_session(tokens["alice"], path)
    with pytest.raises(PermissionError):
        generate(path, tokens["alice"])
    answer = generate(path, other_session)
    assert answer["owner_id"] == alice["id"]


def test_answer_text_remains_plain_and_audit_contains_no_content_or_session_secret(answers_database):
    path, _, _, _, tokens = answers_database
    marker = "RAW-SENSITIVE-CONTENT-ONLY-IN-ANSWER"
    answer = generate(
        path, tokens["alice"], excerpt=marker, question=marker, prompt=marker,
        output=f"<script>alert('{marker}')</script>", generation_settings={"private_setting": marker},
    )
    db.save_answer(tokens["alice"], answer["id"], path=path)
    assert db.get_owned_answer(tokens["alice"], answer["id"], path=path)["output"] == f"<script>alert('{marker}')</script>"
    audit = json.dumps(db.list_audit_events(path=path))
    assert marker not in audit
    assert tokens["alice"] not in audit
    assert db.verify_audit_chain(path)["valid"]


@pytest.mark.parametrize("elapsed", [float("nan"), float("inf"), -float("inf"), -0.1, True, "4.2", 10**500])
def test_invalid_elapsed_time_never_persists_generation(answers_database, elapsed):
    path, _, _, _, tokens = answers_database
    with pytest.raises(ValueError, match="finite nonnegative"):
        generate(path, tokens["alice"], elapsed_seconds=elapsed)
    with db.connection(path) as conn:
        assert conn.execute("SELECT COUNT(*) FROM generated_answers").fetchone()[0] == 0


@pytest.mark.parametrize("overrides", [
    {"excerpt": "x" * 1201}, {"question": "x" * 201}, {"prompt": "x" * 6001},
    {"output": "x" * 6001}, {"model_revision": ""}, {"generation_settings": {"temperature": float("nan")}},
])
def test_oversized_or_invalid_snapshot_rejected_without_draft(answers_database, overrides):
    path, _, _, _, tokens = answers_database
    with pytest.raises(ValueError):
        generate(path, tokens["alice"], **overrides)
    assert db.list_saved_answers(tokens["alice"], path=path) == []
    assert not any(event["event_type"] == "ANSWER_GENERATED" for event in db.list_audit_events(path=path))


def test_unknown_document_is_not_persisted(answers_database):
    path, _, _, _, tokens = answers_database
    with pytest.raises(LookupError, match="Document not available"):
        generate(path, tokens["alice"], document_id="missing")


def test_bundled_document_with_saved_history_survives_stale_fixture_cleanup(answers_database, monkeypatch, tmp_path):
    path, _, _, _, tokens = answers_database
    answer = db.save_answer(tokens["alice"], generate(path, tokens["alice"])["id"], path=path)
    db.insert_document({"id": "UNREFERENCED", "body": "Stale unused fixture.", "source_type": "bundled_text_pdf"}, path=path)
    fixtures = tmp_path / "data" / "demo_documents" / "pdfs"
    fixtures.mkdir(parents=True)
    (fixtures / "upload_profiles.json").write_text("{}", encoding="utf-8")
    monkeypatch.setattr(db, "PROJECT_ROOT", tmp_path)
    assert db.seed_demo_documents(path) == 0
    archived = db.get_document("UNREFERENCED", path)
    assert archived["archived_training_edition"] is True
    assert archived["body"] == "Stale unused fixture."
    assert db.get_document(GENERATION["document_id"], path)
    assert db.get_owned_answer(tokens["alice"], answer["id"], path=path) == answer
