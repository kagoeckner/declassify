"""Isolated ASGI demo-reset safety; no real database, account or model is used."""
from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager, closing
from dataclasses import replace
import hashlib
import json
from pathlib import Path
import re
import sqlite3
from types import SimpleNamespace

import httpx
import pytest

from app import application_references, db, demo_reset, inference, main
from app.settings import Settings


PASSWORD = "synthetic-demo-reset-current-admin-password-2026"
OTHER_PASSWORD = "synthetic-demo-reset-other-user-password-2026"
WRONG_PASSWORD = "synthetic-wrong-reset-password-never-echo"
DOCUMENT = "RESET-SYNTHETIC-A"
ARCHIVED = "RESET-SYNTHETIC-ARCHIVED"
BODY = "Synthetic training source. Jordan Lee prepared a one-page agenda."
DOUBLE_OUTPUT = "EXPLICIT TEST DOUBLE: Jordan Lee prepared a one-page agenda."
CSRF = re.compile(r'name="csrf_token" value="([^"]+)"')
WORK_TABLES = ("supervisor_reviews", "decisions", "assessments", "recommendation_views",
               "recommendation_tracking_baseline", "chat_turns", "generation_attempts",
               "generated_answers", "chat_threads", "workspace_chat_turns", "workspace_chat_threads")


@asynccontextmanager
async def browser():
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app),
                                 base_url="http://testserver", follow_redirects=False) as client:
        yield client


async def login(client, username="reset-kyle", password=PASSWORD):
    page = await client.get("/login")
    assert page.status_code == 200 and CSRF.search(page.text)
    return await client.post("/login", data={"username": username, "password": password,
                                            "csrf_token": CSRF.search(page.text).group(1)})


async def reset_form(client):
    page = await client.get("/admin/demo-reset")
    assert page.status_code == 200, page.text
    token = CSRF.search(page.text)
    assert token
    return token.group(1)


async def submit_reset(client, **overrides):
    fields = {"csrf_token": await reset_form(client), "current_password": PASSWORD,
              "confirmation": "RESET DEMO"}
    return await client.post("/admin/demo-reset", data={**fields, **overrides})


def snapshot(path=None):
    # A backup evidence read must not apply the live connection's WAL pragmas.
    context = closing(sqlite3.connect(Path(path).as_uri() + "?mode=ro", uri=True)) if path else db.connection()
    with context as conn:
        tables = [row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")]
        return {table: sorted((tuple(row) for row in conn.execute(f'SELECT * FROM "{table}"')),
                              key=(lambda row: row[0]) if table == "audit_events" else repr)
                for table in tables}


def source_files():
    root = Path(__file__).resolve().parents[1] / "data/guidance"
    return {p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in root.rglob("*") if p.is_file()}


@pytest.fixture
def workspace(tmp_path, monkeypatch):
    config = Settings(environment="cloud", demo_mode=False, secure_cookies=False,
                      database_path=tmp_path / "runtime" / "demo-reset.db", enable_demo_reset=True,
                      vllm_base_url="http://vllm:8000/v1", vllm_api_key="synthetic-reset-key",
                      vllm_api_key_file=None, enable_experimental_guidance=False)
    monkeypatch.setattr(db, "settings", config)
    monkeypatch.setattr(main, "settings", config)
    db.init_database()
    admin = db.create_admin("reset-kyle", PASSWORD, "Kyle fixture")
    analyst = db.create_regular_user(admin["id"], "reset-analyst", OTHER_PASSWORD)
    inactive = db.create_regular_user(admin["id"], "testuser", OTHER_PASSWORD)
    db.deactivate_regular_user(admin["id"], inactive["id"])
    with db.connection() as conn:
        current = conn.execute("SELECT * FROM users WHERE id=?", (admin["id"],)).fetchone()
        for username, role in (("retained-supervisor", "supervisor"), ("other-admin", "admin")):
            conn.execute("INSERT INTO users(username,display_name,role,password_hash,active,created_at) VALUES(?,?,?,?,1,?)",
                         (username, username, role, current["password_hash"], db.utc_now()))
    for document_id in (DOCUMENT, ARCHIVED):
        db.insert_document({"id": document_id, "title": f"Synthetic reset source {document_id}",
                            "body": BODY, "document_date": "2001-01-07", "source_type": "synthetic",
                            "synthetic": True, "corpus_active": True})
    admin_token = db.create_session(admin["id"])[0]
    analyst_token = db.create_session(analyst["id"])[0]
    db.claim_document(DOCUMENT, analyst["id"], analyst_token)
    with db.connection() as conn:
        metadata = json.loads(conn.execute("SELECT metadata_json FROM documents WHERE id=?", (ARCHIVED,)).fetchone()[0])
        metadata.update(archived_training_edition=True, corpus_active=False)
        conn.execute("UPDATE documents SET metadata_json=?,status='archived_training',assigned_to=? WHERE id=?",
                     (json.dumps(metadata), analyst["id"], ARCHIVED))
    def no_network(*args, **kwargs):
        pytest.fail("Demo-reset HTTP checks must never contact a real network or model")
    monkeypatch.setattr(inference.requests.sessions.Session, "request", no_network)
    return SimpleNamespace(config=config, admin=admin, analyst=analyst, inactive=inactive,
                           admin_token=admin_token, analyst_token=analyst_token)


def seed_work(workspace):
    """Populate every work table with explicit synthetic persisted fixtures."""
    now = db.utc_now()
    db.save_recommendation(DOCUMENT, {"engine_version": "fixture-only", "recommendation": "HUMAN_REVIEW"})
    with db.connection() as conn:
        supervisor = conn.execute("SELECT id FROM users WHERE role='supervisor'").fetchone()[0]
        owner = workspace.analyst["id"]
        conn.execute("INSERT INTO assessments(document_id,user_id,assessment,rationale,created_at) VALUES(?,?,?,?,?)",
                     (DOCUMENT, owner, "human_review", "Synthetic initial rationale", now))
        decision = conn.execute("INSERT INTO decisions(document_id,user_id,action,rationale,disposition,created_at) VALUES(?,?,?,?,?,?)",
                                (DOCUMENT, owner, "human_review", "Synthetic final rationale", "human_review", now)).lastrowid
        conn.execute("INSERT INTO supervisor_reviews(decision_id,supervisor_id,outcome,rationale,created_at) VALUES(?,?,?,?,?)",
                     (decision, supervisor, "concur", "Synthetic supervisor rationale", now))
        conn.execute("INSERT INTO recommendation_views VALUES(?,?,?)", (DOCUMENT, owner, now))
        conn.execute("INSERT INTO recommendation_tracking_baseline VALUES(?)", (DOCUMENT,))
        answer = conn.execute("""INSERT INTO generated_answers(owner_id,document_id,excerpt,question,prompt,model,model_revision,output,
                           generation_settings_json,created_at,elapsed_seconds,request_id,saved_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                         (owner, DOCUMENT, BODY, "Who prepared the agenda?", "TEST DOUBLE PROMPT", "fixture-model", "fixture-revision",
                          DOUBLE_OUTPUT, "{}", now, 0.001, "synthetic-reset-answer", now)).lastrowid
        thread = conn.execute("INSERT INTO chat_threads(owner_id,document_id,body_sha256,created_at) VALUES(?,?,?,?)",
                              (owner, DOCUMENT, hashlib.sha256(BODY.encode()).hexdigest(), now)).lastrowid
        attempt = conn.execute("""INSERT INTO generation_attempts(owner_id,document_id,excerpt,question,prompt,model,model_revision,
                             request_session_digest,context_json,created_at,finished_at,status,answer_id) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                               (owner, DOCUMENT, BODY, "Who prepared the agenda?", "TEST DOUBLE PROMPT", "fixture-model", "fixture-revision",
                                db.token_digest(workspace.analyst_token), "{}", now, now, "completed", answer)).lastrowid
        conn.execute("INSERT INTO chat_turns VALUES(?,?)", (attempt, thread))
        global_thread = conn.execute("INSERT INTO workspace_chat_threads(owner_id,created_at) VALUES(?,?)", (owner, now)).lastrowid
        conn.execute("""INSERT INTO workspace_chat_turns(thread_id,owner_id,question,prompt,model,model_revision,context_json,
                     request_session_digest,created_at,finished_at,status,output,generation_settings_json,elapsed_seconds,request_id,saved_at)
                     VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                     (global_thread, owner, "Synthetic workflow question", "TEST DOUBLE PROMPT", "fixture-model", "fixture-revision", "{}",
                      db.token_digest(workspace.analyst_token), now, now, "completed", DOUBLE_OUTPUT, "{}", .001, "synthetic-reset-global", now))
        conn.execute("UPDATE documents SET status='in_review' WHERE id=?", (DOCUMENT,))


def test_reset_is_opt_in_and_admin_only_with_real_http_session_checks(workspace, monkeypatch):
    async def scenario():
        async with browser() as guest, browser() as analyst, browser() as admin:
            for method in (guest.get, guest.post):
                response = await method("/admin/demo-reset")
                assert response.status_code == 303 and response.headers["location"].startswith("/login")
            assert (await login(analyst, "reset-analyst", OTHER_PASSWORD)).status_code == 303
            for method in (analyst.get, analyst.post): assert (await method("/admin/demo-reset")).status_code == 403
            assert (await login(admin)).status_code == 303
            monkeypatch.setattr(main, "settings", replace(workspace.config, enable_demo_reset=False))
            before = snapshot()
            for method in (admin.get, admin.post): assert (await method("/admin/demo-reset")).status_code == 404
            assert snapshot() == before
    asyncio.run(scenario())


@pytest.mark.parametrize("field,value,status", [("csrf_token", "", 403), ("csrf_token", "forged-csrf", 403),
                                                 ("confirmation", "RESET", 400), ("confirmation", "reset demo", 400),
                                                 ("current_password", WRONG_PASSWORD, 400)])
def test_reset_denials_do_not_mutate_or_echo_passwords(workspace, field, value, status, capsys, caplog):
    seed_work(workspace)
    async def scenario():
        async with browser() as admin:
            assert (await login(admin)).status_code == 303
            before = snapshot()
            response = await submit_reset(admin, **{field: value})
            assert response.status_code == status
            assert snapshot() == before
            assert PASSWORD not in response.text and WRONG_PASSWORD not in response.text
            assert not list(workspace.config.database_path.parent.glob("demo-reset-backups/*/pre-reset.sqlite"))
    asyncio.run(scenario())
    output = capsys.readouterr()
    assert PASSWORD not in output.out + output.err + caplog.text
    assert WRONG_PASSWORD not in output.out + output.err + caplog.text


def test_success_preserves_only_current_admin_sources_guidance_cache_and_audit_with_private_backup(workspace):
    seed_work(workspace)
    guidance_before = source_files()
    async def scenario():
        async with browser() as admin, browser() as other_admin, browser() as analyst:
            assert (await login(admin)).status_code == (await login(other_admin)).status_code == 303
            assert (await login(analyst, "reset-analyst", OTHER_PASSWORD)).status_code == 303
            cookies = [client.cookies.get("aegis_session") for client in (admin, other_admin, analyst)]
            before = snapshot(); old_admin = next(row for row in before["users"] if row[0] == workspace.admin["id"])
            assert all(before[table] for table in WORK_TABLES)
            response = await submit_reset(admin)
            assert response.status_code == 303 and response.headers["location"] == "/login?reset=completed"
            assert admin.cookies.get("aegis_session") is None
            after = snapshot()
            assert after["users"] == [old_admin] and after["sessions"] == []
            assert all(after[table] == [] for table in WORK_TABLES)
            old_sequences = dict(before["sqlite_sequence"])
            assert all(dict(after["sqlite_sequence"]).get(name, -1) >= seq for name, seq in old_sequences.items())
            assert after["recommendations"] == before["recommendations"]
            with db.connection() as conn:
                docs = {row["id"]: dict(row) for row in conn.execute("SELECT * FROM documents")}
                for old in before["documents"]:
                    columns = [row[1] for row in conn.execute("PRAGMA table_info(documents)")]
                    original = dict(zip(columns, old))
                    assert docs[original["id"]]["assigned_to"] is None
                    for key in original.keys() - {"assigned_to", "status", "updated_at"}:
                        assert docs[original["id"]][key] == original[key]
                assert docs[DOCUMENT]["status"] == "new" and docs[ARCHIVED]["status"] == "archived_training"
                assert conn.execute("PRAGMA foreign_key_check").fetchall() == []
            assert after["audit_events"][:-1] == before["audit_events"]
            assert after["audit_events"][-1][3] == "DEMO_RESET" and db.verify_audit_chain()["valid"]
            audit_text = json.dumps(after["audit_events"])
            assert PASSWORD not in audit_text and old_admin[4] not in audit_text
            backups = list(workspace.config.database_path.parent.glob("demo-reset-backups/*/pre-reset.sqlite"))
            assert len(backups) == 1 and snapshot(backups[0]) == before
            backup = backups[0]
            assert backup.stat().st_mode & 0o777 == 0o600
            assert backup.parent.stat().st_mode & 0o777 == 0o700 and backup.parent.parent.stat().st_mode & 0o777 == 0o700
            manifest = json.loads(Path(str(backup) + ".manifest.json").read_text())
            assert manifest["backup_sha256"] == hashlib.sha256(backup.read_bytes()).hexdigest()
            assert manifest["audit_checkpoint"]["event_hash"] == before["audit_events"][-1][-1]
            assert (await admin.get("/login?reset=completed")).status_code == 200
            for token in cookies:
                async with browser() as replay:
                    replay.cookies.set("aegis_session", token)
                    assert (await replay.get("/api/chat")).status_code == 401
            assert (await login(admin)).status_code == 303
            assert (await admin.get("/admin/demo-reset")).status_code == 200
            assert (await login(analyst, "reset-analyst", OTHER_PASSWORD)).status_code != 303
            recreated = db.create_regular_user(workspace.admin["id"], "testuser", OTHER_PASSWORD)
            assert recreated["id"] > max(row[0] for row in before["users"])
            assert all(seq >= old_sequences.get(name, 0) for name, seq in snapshot()["sqlite_sequence"])
            assert (await login(analyst, "testuser", OTHER_PASSWORD)).status_code == 303
            db.claim_document(DOCUMENT, recreated["id"], analyst.cookies.get("aegis_session"))
            for url, thread_table, turn_table in (("/api/chat", "workspace_chat_threads", "workspace_chat_turns"),
                                                 (f"/api/documents/{DOCUMENT}/chat", "chat_threads", "generation_attempts")):
                assert (await admin.get(url)).status_code == 403
                state = (await analyst.get(url)).json()
                result = await analyst.post(url, data={"csrf_token": state["csrf_token"], "question": "How do I add documents to my queue?"})
                assert result.status_code == 200 and result.json()["turn"]["actual_model_request"] is False
                assert result.json()["thread"]["id"] > old_sequences[thread_table]
                assert result.json()["turn"]["id"] > old_sequences[turn_table]
            assert db.verify_audit_chain()["valid"]
    asyncio.run(scenario())
    assert source_files() == guidance_before


@pytest.mark.parametrize("kind", ["uploaded", "unknown", "unverified_hash", "nonsynthetic"])
def test_nontraining_or_unverifiable_sources_block_the_entire_reset(workspace, kind):
    with db.connection() as conn:
        if kind in {"uploaded", "unknown"}:
            conn.execute("UPDATE documents SET source_type=? WHERE id=?", (kind, ARCHIVED))
        elif kind == "unverified_hash": conn.execute("UPDATE documents SET content_sha256=? WHERE id=?", ("0" * 64, ARCHIVED))
        else:
            value = json.loads(conn.execute("SELECT metadata_json FROM documents WHERE id=?", (ARCHIVED,)).fetchone()[0])
            value["synthetic"] = False
            conn.execute("UPDATE documents SET metadata_json=? WHERE id=?", (json.dumps(value), ARCHIVED))
    async def scenario():
        async with browser() as admin:
            assert (await login(admin)).status_code == 303
            before = snapshot()
            response = await submit_reset(admin)
            assert response.status_code == 400 and snapshot() == before
            assert not list(workspace.config.database_path.parent.glob("demo-reset-backups/*/pre-reset.sqlite"))
    asyncio.run(scenario())


def test_backup_failure_is_fail_closed_and_its_private_error_is_not_echoed(workspace, monkeypatch):
    seed_work(workspace)
    def unavailable(*args, **kwargs): raise OSError("PRIVATE-BACKUP-PATH-AND-FAILURE")
    monkeypatch.setattr(demo_reset, "_create_protected_backup", unavailable)
    async def scenario():
        async with browser() as admin:
            assert (await login(admin)).status_code == 303
            before = snapshot()
            response = await submit_reset(admin)
            assert response.status_code == 400 and "PRIVATE-BACKUP" not in response.text and snapshot() == before
    asyncio.run(scenario())


def test_another_actors_valid_csrf_cannot_confirm_reset(workspace):
    async def scenario():
        async with browser() as admin, browser() as analyst:
            assert (await login(admin)).status_code == 303
            assert (await login(analyst, "reset-analyst", OTHER_PASSWORD)).status_code == 303
            other_csrf = (await analyst.get("/api/chat")).json()["csrf_token"]
            before = snapshot()
            response = await submit_reset(admin, csrf_token=other_csrf)
            assert response.status_code == 403 and snapshot() == before
    asyncio.run(scenario())


def test_failure_after_deletes_rolls_back_every_live_table(workspace, monkeypatch):
    seed_work(workspace)
    original = db._append_audit
    def fail_final_event(conn, **kwargs):
        if kwargs.get("event_type") == "DEMO_RESET":
            raise sqlite3.DatabaseError("PRIVATE-RESET-TRANSACTION-FAILURE")
        return original(conn, **kwargs)
    monkeypatch.setattr(db, "_append_audit", fail_final_event)
    async def scenario():
        async with browser() as admin:
            assert (await login(admin)).status_code == 303
            before = snapshot()
            response = await submit_reset(admin)
            assert response.status_code == 409 and "PRIVATE-RESET" not in response.text
            assert snapshot() == before and db.verify_audit_chain()["valid"]
            backups = list(workspace.config.database_path.parent.glob("demo-reset-backups/*/pre-reset.sqlite"))
            assert len(backups) == 1 and snapshot(backups[0]) == before
    asyncio.run(scenario())


@pytest.mark.parametrize("kind", ["source", "session", "password", "role"])
def test_change_after_consistent_backup_cannot_authorize_a_stale_destructive_reset(workspace, monkeypatch, kind):
    seed_work(workspace)
    original = demo_reset._create_protected_backup
    expected = []
    def changed(database):
        result = original(database)
        with db.connection() as conn:
            if kind == "source": conn.execute("UPDATE documents SET title='Concurrent source change' WHERE id=?", (DOCUMENT,))
            elif kind == "session": conn.execute("DELETE FROM sessions WHERE token_hash=?", (db.token_digest(token[0]),))
            elif kind == "password": conn.execute("UPDATE users SET password_hash=? WHERE id=?", (db.hash_password(OTHER_PASSWORD), workspace.admin["id"]))
            else: conn.execute("UPDATE users SET role='analyst' WHERE id=?", (workspace.admin["id"],))
        expected.append(snapshot())
        return result
    token = []
    monkeypatch.setattr(demo_reset, "_create_protected_backup", changed)
    async def scenario():
        async with browser() as admin:
            assert (await login(admin)).status_code == 303
            token.append(admin.cookies.get("aegis_session"))
            response = await submit_reset(admin)
            assert response.status_code in ({303} if kind == "session" else {403} if kind == "role" else {409})
            assert len(expected) == 1 and snapshot() == expected[0]
            assert all(snapshot()[table] for table in WORK_TABLES)
            assert not any(row[3] == "DEMO_RESET" for row in snapshot()["audit_events"])
    asyncio.run(scenario())


@pytest.mark.parametrize("scope", ["legacy", "document", "workspace", "document_reference", "workspace_reference"])
@pytest.mark.parametrize("outcome", ["success", "error"])
def test_inflight_generation_reset_never_resurrects_work_or_leaks_a_result(workspace, monkeypatch, scope, outcome):
    original_reference = application_references.generate_reference_answer
    called = []
    def generate(*args, **kwargs):
        called.append(True)
        result = (original_reference(*args, **kwargs) if scope.endswith("reference") else
                  inference.GeneratedAnswer(prompt="EXPLICIT RESET TEST DOUBLE", model=inference.SELECTED_MODEL,
                      model_revision=workspace.config.vllm_model_revision, output=DOUBLE_OUTPUT,
                      generation_settings={"test_double": True}, elapsed_seconds=.001, request_id="reset-inflight-double"))
        demo_reset.reset_demo(workspace.admin_token, PASSWORD, "RESET DEMO", enabled=True)
        if outcome == "error": raise inference.InferenceUnavailable("PRIVATE-UPSTREAM-ERROR-AFTER-RESET")
        return result
    hook = ("generate_answer" if scope == "legacy" else "generate_workspace_chat_answer" if scope == "workspace" else "generate_chat_answer")
    if scope.endswith("reference"): monkeypatch.setattr(application_references, "generate_reference_answer", generate)
    else: monkeypatch.setattr(inference, hook, generate)
    async def scenario():
        async with browser() as analyst:
            assert (await login(analyst, "reset-analyst", OTHER_PASSWORD)).status_code == 303
            if scope == "legacy":
                page = await analyst.get(f"/documents/{DOCUMENT}/ask")
                assert page.status_code == 200
                url = f"/documents/{DOCUMENT}/ask"
                data = {"csrf_token": CSRF.search(page.text).group(1), "excerpt": BODY,
                        "question": "Who prepared the agenda?", "mode": "factual"}
            else:
                url = "/api/chat" if scope.startswith("workspace") else f"/api/documents/{DOCUMENT}/chat"
                state = await analyst.get(url)
                assert state.status_code == 200
                data = {"csrf_token": state.json()["csrf_token"], "question": "How do I add documents to my queue?" if scope.endswith("reference") else
                        "Who prepared the agenda?" if scope == "document" else "Explain what a useful analytical rationale contains."}
            response = await analyst.post(url, data=data)
            assert called == [True]
            assert response.status_code in ({303} if scope == "legacy" else {401})
            assert DOUBLE_OUTPUT not in response.text and "PRIVATE-UPSTREAM" not in response.text
            after = snapshot()
            assert all(after[table] == [] for table in WORK_TABLES)
            assert after["sessions"] == [] and len(after["users"]) == 1
            assert db.verify_audit_chain()["valid"]
    asyncio.run(scenario())
