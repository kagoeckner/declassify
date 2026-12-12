"""Workspace notes have an owned atomic journal, without invented documents."""

import pytest

from app import assistant_context, db


PASSWORD = "workspace-chat-fixture-password"


@pytest.fixture
def workspace(tmp_path):
    path = tmp_path / "workspace.db"
    db.init_database(path)
    admin = db.create_admin("owner", PASSWORD, path=path)
    analyst = db.create_regular_user(admin["id"], "analyst", PASSWORD, path=path)
    token, _ = db.create_session(analyst["id"], path)
    other, _ = db.create_session(admin["id"], path)
    thread = db.create_workspace_chat_thread(token, path=path)
    prepared = assistant_context.prepare_context(None, "How do I claim a document?", [])
    metadata = {"question": "How do I claim a document?", "prompt": db.canonical_json(prepared["messages"]),
                "model": "Qwen/Qwen2.5-0.5B-Instruct", "model_revision": "7ae557604adf67be50417f59c2c2f167def9a775"}
    attempt = db.begin_workspace_chat_turn(token, thread_id=thread["id"], **metadata,
                 context={"references": prepared["references"], "history_turn_ids": []}, path=path)
    result = {**{key: metadata[key] for key in ("prompt", "model", "model_revision")},
              "output": "Choose Claim document to add it to your queue. [W1]",
              "request_id": "explicit-workspace-fixture", "elapsed_seconds": 0.01,
              "generation_settings": {"test_double": True, "chat": {"references": prepared["references"]}}}
    return path, token, other, thread, attempt, result


def test_workspace_publication_save_and_ownership_are_separate_from_documents(workspace):
    path, token, other, thread, attempt, result = workspace
    before = db.get_workspace_chat_state(token, thread["id"], path=path)
    assert before["turns"][0]["status"] == "pending" and before["turns"][0]["output"] is None
    assert "request_session_digest" not in before["turns"][0]
    with pytest.raises(LookupError):
        db.get_workspace_chat_state(other, thread["id"], path=path)
    db.finish_workspace_chat_turn(token, attempt["id"], result=result, path=path)
    note = db.save_workspace_chat_turn(token, attempt["id"], path=path)
    assert note["saved_at"] and db.save_workspace_chat_turn(token, attempt["id"], path=path) == note
    assert db.list_draft_answers(token, path=path) == [] and db.list_saved_answers(token, path=path) == []
    with pytest.raises(LookupError):
        db.save_workspace_chat_turn(other, attempt["id"], path=path)
    with db.connection(path) as conn:
        assert conn.execute("SELECT COUNT(*) FROM documents").fetchone()[0] == 0
        assert conn.execute("SELECT COUNT(*) FROM generated_answers").fetchone()[0] == 0
        assert conn.execute("SELECT COUNT(*) FROM generation_attempts").fetchone()[0] == 0
    assert db.verify_audit_chain(path)["valid"]


def test_revocation_before_completion_never_persists_the_generated_output(workspace):
    path, token, _, thread, attempt, result = workspace
    db.delete_session(token, path)
    db.finish_workspace_chat_turn(token, attempt["id"], result=result, path=path)
    with db.connection(path) as conn:
        row = dict(conn.execute("SELECT * FROM workspace_chat_turns WHERE id=?", (attempt["id"],)).fetchone())
    assert row["status"] == "cancelled" and row["output"] is None and row["generation_settings_json"] is None
    with pytest.raises(PermissionError):
        db.get_workspace_chat_state(token, thread["id"], path=path)


def test_mismatched_journal_result_is_not_published_and_failure_is_truthful(workspace):
    path, token, _, thread, attempt, result = workspace
    with pytest.raises(ValueError):
        db.finish_workspace_chat_turn(token, attempt["id"], result={**result, "prompt": "different prompt"}, path=path)
    db.finish_workspace_chat_turn(token, attempt["id"], error_code="invalid_response", path=path)
    record = db.get_workspace_chat_state(token, thread["id"], path=path)["turns"][0]
    assert record["status"] == "failed" and record["output"] is None and record["error_code"] == "invalid_response"
    with pytest.raises(LookupError):
        db.save_workspace_chat_turn(token, attempt["id"], path=path)
