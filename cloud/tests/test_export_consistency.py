"""Authenticated exports are attributable, atomic and from one database moment."""
from contextlib import asynccontextmanager
from datetime import UTC, datetime
import asyncio
import hashlib
import json
import re
from threading import Event, Thread
from types import SimpleNamespace

import httpx
import pytest

from app import db, main
from app.settings import Settings

PASSWORD = "export-consistency-fixture-password"
DOCUMENT_ID = "EXPORT-CASE"
SOURCE = "PRIVATE-SYNTHETIC-SOURCE-BEFORE"


def csrf(response):
    return re.search(r'name="csrf_token" value="([^"]+)"', response.text).group(1)


@pytest.fixture
def workspace(tmp_path, monkeypatch):
    path = tmp_path / "runtime" / "exports.db"
    config = Settings(environment="cloud", demo_mode=False, secure_cookies=False, database_path=path)
    monkeypatch.setattr(db, "settings", config); monkeypatch.setattr(main, "settings", config)
    db.init_database()
    admin = db.create_admin("export-admin", PASSWORD)
    analyst = db.create_regular_user(admin["id"], "export-analyst", PASSWORD)
    admin_token = db.create_session(admin["id"])[0]
    analyst_token = db.create_session(analyst["id"])[0]
    db.insert_document({"id": DOCUMENT_ID, "title": "BEFORE", "body": SOURCE,
                        "document_date": f"{datetime.now(UTC).year-25}-01-01",
                        "source_type": "synthetic", "synthetic": True,
                        "classification": "SECRET", "permanent_historical_value": True})
    db.save_recommendation(DOCUMENT_ID, {"engine_version": "BEFORE", "findings": []})
    db.assign_document(DOCUMENT_ID, analyst["id"], admin["id"], admin_token)
    db.submit_policy_assessment(DOCUMENT_ID, analyst["id"], analyst_token, "human_review",
                               "BEFORE: the synthetic source requires further authorized review.",
                               "human_review", [], [])
    return SimpleNamespace(path=path, admin=admin, analyst=analyst, admin_token=admin_token,
                           analyst_token=analyst_token)


@asynccontextmanager
async def browser(username=None):
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app),
                                 base_url="http://testserver", follow_redirects=False) as client:
        if username:
            page = await client.get("/login")
            response = await client.post("/login", data={"username": username, "password": PASSWORD,
                                                         "csrf_token": csrf(page)})
            assert response.status_code == 303
        yield client


def assert_digest(record):
    value = {key: item for key, item in record.items() if key != "export_sha256"}
    assert hashlib.sha256(db.canonical_json(value).encode()).hexdigest() == record["export_sha256"]


@pytest.mark.parametrize("route", [f"/api/documents/{DOCUMENT_ID}", f"/documents/{DOCUMENT_ID}/export"])
def test_both_routes_emit_one_safe_receipt_and_preserve_source(workspace, route):
    async def scenario():
        async with browser("export-admin") as client:
            before_source = db.get_document(DOCUMENT_ID)
            before_sequence = db.verify_audit_chain()["events"]
            response = await client.get(route)
            assert response.status_code == 200
            record = response.json(); assert_digest(record)
            events = [event for event in db.list_audit_events() if event["sequence"] > before_sequence]
            receipts = [event for event in events if event["event_type"] == "DECISION_RECORD_EXPORTED"]
            assert len(receipts) == 1
            receipt = receipts[0]
            assert receipt["actor"] == "export-admin" and receipt["object_id"] == DOCUMENT_ID
            assert receipt["details"] == {"format": "json", "operation": "record_export",
                "outcome": "response_prepared", "record_sha256": record["export_sha256"],
                "snapshot_sequence": record["audit_snapshot"]["sequence"],
                "snapshot_head": record["audit_snapshot"]["event_hash"]}
            assert receipt["sequence"] == record["audit_snapshot"]["sequence"] + 1
            assert receipt["previous_hash"] == record["audit_snapshot"]["event_hash"]
            assert all(event["sequence"] < receipt["sequence"] for event in record["audit_events"])
            assert record["audit_snapshot"]["includes_current_export_receipt"] is False
            assert SOURCE not in json.dumps(receipt) and PASSWORD not in json.dumps(receipt)
            assert record["contains_original_unredacted_text"] is True
            assert "not a sanitized release copy" in record["warning"]
            assert record["nara_review_metadata"]["Authority"] is None
            assert db.recommendation_was_presented(DOCUMENT_ID, workspace.admin["id"])
            assert db.get_document(DOCUMENT_ID) == before_source
            assert db.verify_audit_chain()["valid"] is True
    asyncio.run(scenario())


@pytest.mark.parametrize("download", [False, True])
def test_source_without_support_still_has_current_authorization_and_export_receipt(workspace, monkeypatch, download):
    with db.connection() as conn:
        conn.execute("DELETE FROM recommendations WHERE document_id=?", (DOCUMENT_ID,))
    original = db.export_record_for_session
    async def scenario():
        async with browser("export-admin") as client:
            route = f"/documents/{DOCUMENT_ID}/export" if download else f"/api/documents/{DOCUMENT_ID}"
            response = await client.get(route)
            assert response.status_code == 200 and response.json()["recommendation"] is None
            assert_digest(response.json())
            receipts = [event for event in db.list_audit_events() if event["event_type"]=="DECISION_RECORD_EXPORTED"]
            assert len(receipts) == 1
            assert not db.recommendation_was_presented(DOCUMENT_ID, workspace.admin["id"])
            before = db.verify_audit_chain()
            def logout_before_snapshot(document_id, user_id, token, **kwargs):
                db.delete_session(token)
                return original(document_id, user_id, token, **kwargs)
            monkeypatch.setattr(db, "export_record_for_session", logout_before_snapshot)
            denied = await client.get(route)
            assert denied.status_code == (303 if download else 401)
            assert SOURCE not in denied.text
            assert db.verify_audit_chain() == before
    asyncio.run(scenario())


@pytest.mark.parametrize("kind", ["anonymous", "analyst", "expired", "missing"])
@pytest.mark.parametrize("download", [False, True])
def test_denied_exports_disclose_no_source_and_create_no_export_events(workspace, kind, download):
    async def scenario():
        username = None if kind == "anonymous" else "export-analyst" if kind == "analyst" else "export-admin"
        async with browser(username) as client:
            if kind == "expired":
                with db.connection() as conn:
                    conn.execute("UPDATE sessions SET expires_at='2000-01-01'")
            before = db.verify_audit_chain()
            record_id = "NO-SUCH-CASE" if kind == "missing" else DOCUMENT_ID
            route = f"/documents/{record_id}/export" if download else f"/api/documents/{record_id}"
            response = await client.get(route)
            expected = 403 if kind == "analyst" else 404 if kind == "missing" else 303 if download else 401
            assert response.status_code == expected
            assert SOURCE not in response.text and "PRIVATE-SYNTHETIC" not in response.text
            assert db.verify_audit_chain() == before
    asyncio.run(scenario())


@pytest.mark.parametrize("change", ["logout", "role"])
@pytest.mark.parametrize("download", [False, True])
def test_export_revalidates_current_session_and_role_inside_transaction(workspace, monkeypatch, change, download):
    original = db.export_record_for_session
    def changed_before_snapshot(document_id, user_id, token, **kwargs):
        if change == "logout":
            db.delete_session(token)
        else:
            with db.connection() as conn:
                conn.execute("UPDATE users SET role='analyst' WHERE id=?", (user_id,))
        return original(document_id, user_id, token, **kwargs)
    async def scenario():
        async with browser("export-admin") as client:
            before = db.verify_audit_chain()
            monkeypatch.setattr(db, "export_record_for_session", changed_before_snapshot)
            route = f"/documents/{DOCUMENT_ID}/export" if download else f"/api/documents/{DOCUMENT_ID}"
            response = await client.get(route)
            assert response.status_code == (403 if change == "role" else 303 if download else 401)
            assert SOURCE not in response.text
            assert db.verify_audit_chain() == before
            assert not db.recommendation_was_presented(DOCUMENT_ID, workspace.admin["id"])
    asyncio.run(scenario())


def test_export_receipt_failure_rolls_back_presentation_and_all_export_writes(workspace, monkeypatch):
    before = db.verify_audit_chain()
    original = db._append_audit
    def fail_export(conn, **kwargs):
        if kwargs["event_type"] == "DECISION_RECORD_EXPORTED":
            raise RuntimeError("Injected export receipt failure")
        return original(conn, **kwargs)
    monkeypatch.setattr(db, "_append_audit", fail_export)
    with pytest.raises(RuntimeError, match="receipt failure"):
        db.export_record_for_session(DOCUMENT_ID, workspace.admin["id"], workspace.admin_token)
    assert db.verify_audit_chain() == before
    assert not db.recommendation_was_presented(DOCUMENT_ID, workspace.admin["id"])


def test_trusted_read_only_export_uses_one_connection_and_writes_nothing(workspace, monkeypatch):
    calls = []; original = db.connection
    from contextlib import contextmanager
    @contextmanager
    def count(path=None):
        calls.append(path)
        with original(path) as conn:
            yield conn
    before = db.verify_audit_chain()
    monkeypatch.setattr(db, "connection", count)
    record = db.export_record(DOCUMENT_ID)
    assert len(calls) == 1
    assert_digest(record)
    monkeypatch.setattr(db, "connection", original)
    assert db.verify_audit_chain() == before


def test_read_snapshot_cannot_mix_a_concurrent_committed_update(workspace, monkeypatch):
    pinned = Event(); committed = Event(); writer_errors = []
    original = db._row_dict
    initial_chain = db.verify_audit_chain()
    paused = False
    def pause_after_document_read(row):
        nonlocal paused
        value = original(row)
        if not paused and value and value.get("id") == DOCUMENT_ID and "body" in value:
            paused = True; pinned.set()
            assert committed.wait(timeout=10), "Concurrent writer did not complete under WAL"
        return value
    def update():
        try:
            assert pinned.wait(timeout=10)
            with db.connection() as conn:
                conn.execute("BEGIN IMMEDIATE")
                conn.execute("UPDATE documents SET title='AFTER',body=?,content_sha256=? WHERE id=?",
                    ("PRIVATE-SYNTHETIC-AFTER", hashlib.sha256(b"PRIVATE-SYNTHETIC-AFTER").hexdigest(), DOCUMENT_ID))
                conn.execute("UPDATE recommendations SET engine_version='AFTER',result_json=? WHERE document_id=?",
                             (db.canonical_json({"engine_version":"AFTER", "findings":[]}), DOCUMENT_ID))
                conn.execute("UPDATE decisions SET rationale='AFTER: a later synthetic review moment.' WHERE document_id=?", (DOCUMENT_ID,))
                db._append_audit(conn, actor="fixture-writer", event_type="SYNTHETIC_SNAPSHOT_UPDATED",
                                 object_type="document", object_id=DOCUMENT_ID, details={"version":"AFTER"})
        except BaseException as error:
            writer_errors.append(error)
        finally:
            committed.set()
    monkeypatch.setattr(db, "_row_dict", pause_after_document_read)
    thread = Thread(target=update); thread.start()
    try:
        record = db.export_record(DOCUMENT_ID)
    finally:
        thread.join(timeout=12)
    assert not thread.is_alive() and not writer_errors, writer_errors
    assert record["document"]["title"] == "BEFORE" and record["document"]["body"] == SOURCE
    assert record["recommendation"]["engine_version"] == "BEFORE"
    assert record["decision"]["rationale"].startswith("BEFORE:")
    assert record["audit_chain"] == initial_chain
    assert record["audit_snapshot"]["sequence"] == initial_chain["events"]
    assert all(event["event_type"] != "SYNTHETIC_SNAPSHOT_UPDATED" for event in record["audit_events"])
    assert_digest(record)
    after = db.export_record(DOCUMENT_ID)
    assert after["document"]["title"] == after["recommendation"]["engine_version"] == "AFTER"
    assert after["decision"]["rationale"].startswith("AFTER:")
    assert after["audit_events"][-1]["event_type"] == "SYNTHETIC_SNAPSHOT_UPDATED"
    assert_digest(after)
