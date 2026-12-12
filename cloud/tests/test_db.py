from __future__ import annotations

import sqlite3

import pytest

from app import db


def sample_document(document_id: str = "TEST-001") -> dict:
    return {
        "id": document_id,
        "title": "Synthetic historical policy memorandum",
        "text": "This is synthetic training content with no operational information.",
        "document_date": "2018-01-01",
        "classification": "SECRET",
        "original_classification": "SECRET",
        "originating_agency": "STATE",
        "equity_agencies": ["STATE"],
        "markings": ["SECRET"],
        "permanent_historical_value": True,
        "review_type": "MANDATORY_DECLASSIFICATION_REVIEW",
        "review_packet": {"route": "MANDATORY_DECLASSIFICATION_REVIEW", "received": "2026-12-01"},
        "content_signals": [],
        "release_review": {"completed": False},
        "source_type": "synthetic",
    }


def test_continued_withholding_requires_supervisor_state_transition(tmp_path):
    path = tmp_path / "workflow.db"
    db.init_database(path)
    db.seed_demo_users(path)
    assert db.insert_document(sample_document(), path=path)
    analyst = db.get_user("analyst", path)
    supervisor = db.get_user("supervisor", path)
    assert analyst and supervisor

    db.save_assessment(
        "TEST-001",
        analyst,
        "human_review",
        "The record requires an authority and harm assessment before disposition.",
        path=path,
    )
    decision_id = db.save_decision(
        "TEST-001",
        analyst,
        "continue_withholding",
        "Specific continuing harm is asserted for testing and requires independent concurrence.",
        [],
        [],
        path=path,
    )
    assert db.get_document("TEST-001", path)["status"] == "awaiting_supervisor"
    assert db.get_latest_decision("TEST-001", path)["disposition"] == "pending_supervisor"

    disposition = db.save_supervisor_review(
        decision_id,
        supervisor,
        "concur",
        "I independently reviewed the synthetic evidence and concur for workflow testing.",
        path=path,
    )
    assert disposition == "supervisor_concurred"
    assert db.get_document("TEST-001", path)["status"] == "completed"
    assert db.verify_audit_chain(path)["valid"]
    with pytest.raises(ValueError, match="not open"):
        db.save_decision(
            "TEST-001",
            analyst,
            "human_review",
            "A second direct disposition must not bypass the completed workflow state.",
            [],
            [],
            path=path,
        )


def test_hash_chain_detects_event_tampering(tmp_path):
    path = tmp_path / "audit.db"
    db.init_database(path)
    db.append_audit(
        actor="tester",
        event_type="TEST_EVENT",
        object_type="test",
        object_id="one",
        details={"value": "original"},
        path=path,
    )
    assert db.verify_audit_chain(path)["valid"]
    conn = sqlite3.connect(path)
    conn.execute("UPDATE audit_events SET details_json = ? WHERE sequence = 1", ('{"value":"changed"}',))
    conn.commit()
    conn.close()
    verification = db.verify_audit_chain(path)
    assert not verification["valid"]
    assert verification["error"] == "event hash mismatch"


def test_untouched_bundled_document_refreshes_generated_marking(tmp_path):
    path = tmp_path / "refresh.db"
    db.init_database(path)
    document = sample_document("TEST-REFRESH")
    document.update({"source_type": "bundled_text_pdf", "classification": "TS/SCI"})
    assert db.insert_document(document, path=path)
    refreshed = {**document, "classification": "CUI", "text": document["text"] + " Updated source."}
    assert db.refresh_bundled_demo_document(refreshed, path=path)
    stored = db.get_document(document["id"], path)
    assert stored["classification"] == "CUI"
    assert stored["body"].endswith("Updated source.")
    events = db.list_audit_events(object_id=document["id"], path=path)
    assert any(event["event_type"] == "BUNDLED_DEMO_DOCUMENT_REFRESHED" for event in events)


def test_decision_author_cannot_self_concur_as_supervisor(tmp_path):
    path = tmp_path / "separation-of-duty.db"
    db.init_database(path)
    db.seed_demo_users(path)
    db.insert_document(sample_document("TEST-SELF-CONCUR"), path=path)
    supervisor = db.get_user("supervisor", path)
    assert supervisor
    db.save_assessment(
        "TEST-SELF-CONCUR",
        supervisor,
        "human_review",
        "This synthetic case exercises separation of duty for supervisor concurrence.",
        path=path,
    )
    decision_id = db.save_decision(
        "TEST-SELF-CONCUR",
        supervisor,
        "continue_withholding",
        "A synthetic continuing-harm rationale is recorded solely to exercise the gate.",
        [],
        [],
        path=path,
    )
    with pytest.raises(ValueError, match="different person"):
        db.save_supervisor_review(
            decision_id,
            supervisor,
            "concur",
            "Self-concurrence must be rejected even when the author has a supervisor role.",
            path=path,
        )


def test_export_is_content_addressed(tmp_path):
    path = tmp_path / "export.db"
    db.init_database(path)
    db.seed_demo_users(path)
    db.insert_document(sample_document("TEST-EXPORT"), path=path)
    record = db.export_record("TEST-EXPORT", path)
    assert record["schema"] == "DeclassifyDecisionRecord/1.0"
    assert len(record["export_sha256"]) == 64
    assert "NOT FINAL DECLASSIFICATION" in record["prototype_warning"]
    assert record["nara_review_metadata"]["SecurityClassification"] == "SECRET"
    assert record["nara_review_metadata"]["ReviewAction"] == "Pending"
    assert record["nara_review_metadata"]["ReviewDate"] is None
    assert record["nara_review_metadata"]["ReviewAgent"] is None
    assert record["nara_review_metadata"]["Authority"] is None
