"""Private conversation ownership, source binding and persisted journal linkage."""

from datetime import UTC, datetime
from types import SimpleNamespace

import pytest

from app import chat_sources, db


PASSWORD = "chat-database-fixture-password"


@pytest.fixture
def workspace(tmp_path):
    path = tmp_path / "chat.db"
    db.init_database(path)
    admin = db.create_admin("admin", PASSWORD, path=path)
    analyst = db.create_regular_user(admin["id"], "analyst", PASSWORD, path=path)
    other = db.create_regular_user(admin["id"], "other", PASSWORD, path=path)
    token, _ = db.create_session(analyst["id"], path)
    admin_token, _ = db.create_session(admin["id"], path)
    other_token, _ = db.create_session(other["id"], path)
    for identifier in ("CHAT-A", "CHAT-B"):
        db.insert_document({"id": identifier, "body": "The initial movement reserves six transport sorties.",
                            "source_type": "synthetic", "synthetic": True,
                            "document_date": f"{datetime.now(UTC).year - 25}-01-01"}, path=path)
        db.claim_document(identifier, analyst["id"], token, path=path)
    return SimpleNamespace(path=path, admin=admin, analyst=analyst, token=token,
                           admin_token=admin_token, other_token=other_token)


def test_get_is_read_only_and_new_threads_are_owned_current_body(workspace):
    w = workspace
    assert db.get_chat_state(w.token, "CHAT-A", path=w.path)["threads"] == []
    assert db.get_chat_state(w.token, "CHAT-A", path=w.path)["thread"] is None
    thread = db.create_chat_thread(w.token, "CHAT-A", path=w.path)
    state = db.get_chat_state(w.token, "CHAT-A", thread["id"], path=w.path)
    assert state["user_id"] == w.analyst["id"] and state["thread"]["id"] == thread["id"]
    assert state["turns"] == []
    db.init_database(w.path)
    assert db.get_chat_state(w.token, "CHAT-A", thread["id"], path=w.path)["thread"]["id"] == thread["id"]
    for token, identifier in [(w.admin_token, "CHAT-A"), (w.other_token, "CHAT-A"), (w.token, "CHAT-B")]:
        with pytest.raises(LookupError):
            db.get_chat_state(token, identifier, thread["id"], path=w.path)


def test_chat_attempt_and_turn_link_are_journaled_atomically_before_generation(workspace):
    w = workspace
    thread = db.create_chat_thread(w.token, "CHAT-A", path=w.path)
    document = db.get_document("CHAT-A", w.path)
    prepared = chat_sources.prepare_source(document, "How many transport sorties?", [])
    context = {"mode": "factual", "chat": {"thread_id": thread["id"], "source": prepared["source"], "history_turn_ids": []}}
    attempt = db.begin_generation_attempt(w.token, document_id="CHAT-A", excerpt=prepared["source"]["excerpt"],
              question="How many transport sorties?", prompt=db.canonical_json(prepared["messages"]),
              model="Qwen/Qwen2.5-0.5B-Instruct", model_revision="7ae557604adf67be50417f59c2c2f167def9a775",
              context=context, chat_thread_id=thread["id"], path=w.path)
    state = db.get_chat_state(w.token, "CHAT-A", thread["id"], path=w.path)
    assert state["turns"][0]["id"] == attempt["id"]
    assert state["turns"][0]["status"] == "pending" and state["turns"][0]["answer"] is None
    assert state["turns"][0]["context"] == context
    db.finish_generation_attempt(w.token, attempt["id"], error_code="timeout", path=w.path)
    assert db.get_chat_state(w.token, "CHAT-A", thread["id"], path=w.path)["turns"][0]["status"] == "failed"
    assert db.verify_audit_chain(w.path)["valid"]


def test_thread_cannot_rebind_to_modified_body_or_revoked_session(workspace):
    w = workspace
    thread = db.create_chat_thread(w.token, "CHAT-A", path=w.path)
    with db.connection(w.path) as conn:
        conn.execute("UPDATE documents SET body='Replacement source' WHERE id='CHAT-A'")
    with pytest.raises(LookupError):
        db.get_chat_state(w.token, "CHAT-A", thread["id"], path=w.path)
    assert db.get_chat_state(w.token, "CHAT-A", path=w.path)["threads"] == []
    db.delete_session(w.token, w.path)
    with pytest.raises(PermissionError):
        db.get_chat_state(w.token, "CHAT-A", path=w.path)


@pytest.mark.parametrize("completion", ["completed", "failed", "cancelled"])
def test_legacy_answer_interfaces_publish_chat_only_after_truthful_completion(workspace, completion):
    w = workspace
    thread = db.create_chat_thread(w.token, "CHAT-A", path=w.path)
    prepared = chat_sources.prepare_source(db.get_document("CHAT-A", w.path), "How many sorties?", [])
    source = prepared["source"]
    context = {"mode": "factual", "chat": {"thread_id": thread["id"], "source": source, "history_turn_ids": []}}
    metadata = dict(document_id="CHAT-A", excerpt=source["excerpt"], question="How many sorties?",
                    prompt=db.canonical_json(prepared["messages"]), model="Qwen/Qwen2.5-0.5B-Instruct",
                    model_revision="7ae557604adf67be50417f59c2c2f167def9a775")
    attempt = db.begin_generation_attempt(w.token, **metadata, context=context, chat_thread_id=thread["id"], path=w.path)
    answer = db.record_generated_answer(w.token, **metadata, output="Six sorties.", generation_settings=context,
               elapsed_seconds=0.01, request_id="explicit-db-fixture", expected_body_sha256=source["body_sha256"],
               chat_thread_id=thread["id"], path=w.path)
    assert db.get_owned_answer(w.token, answer["id"], path=w.path) is None
    assert db.list_draft_answers(w.token, path=w.path) == []
    with pytest.raises(LookupError):
        db.save_answer(w.token, answer["id"], path=w.path)
    if completion == "completed":
        db.finish_generation_attempt(w.token, attempt["id"], answer_id=answer["id"], path=w.path)
        assert db.get_owned_answer(w.token, answer["id"], path=w.path)["output"] == "Six sorties."
        assert len(db.list_draft_answers(w.token, path=w.path)) == 1
        db.save_answer(w.token, answer["id"], path=w.path)
        assert len(db.list_saved_answers(w.token, path=w.path)) == 1
    else:
        if completion == "cancelled":
            with db.connection(w.path) as conn:
                conn.execute("UPDATE documents SET body='Changed source' WHERE id='CHAT-A'")
        db.finish_generation_attempt(w.token, attempt["id"], error_code="invalid_response", path=w.path)
        assert db.get_owned_answer(w.token, answer["id"], path=w.path) is None
        assert db.list_draft_answers(w.token, path=w.path) == []
        assert db.list_saved_answers(w.token, path=w.path) == []
        with pytest.raises(LookupError):
            db.save_answer(w.token, answer["id"], path=w.path)
    assert db.verify_audit_chain(w.path)["valid"]
