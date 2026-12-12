"""Synthetic admin rotation through real ASGI logins and cookie authorization.

Only the operator helper changes credentials; the HTTP requests use the actual
login, CSRF and session machinery. Interleaving hooks force races after real
password verification without threads, sleeps, a model or cloud access.
"""
from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
import json
import re
from types import SimpleNamespace

import httpx
import pytest

from app import db, main, security
from app.settings import Settings
from test_password_library import LEGACY_HASH, LEGACY_PASSWORD


OLD_PASSWORD = "synthetic-current-admin-password-rotation-2026"
NEW_PASSWORD = "synthetic-new-admin-password-rotation-2026"
ANALYST_PASSWORD = "synthetic-unchanged-analyst-password-2026"
CSRF = re.compile(r'name="csrf_token" value="([^"]+)"')


@pytest.fixture
def workspace(tmp_path, monkeypatch):
    config = Settings(environment="cloud", demo_mode=False, secure_cookies=False,
                      database_path=tmp_path / "runtime" / "admin-rotation.db",
                      vllm_base_url="", vllm_api_key="", vllm_api_key_file=None,
                      enable_experimental_guidance=False)
    monkeypatch.setattr(db, "settings", config)
    monkeypatch.setattr(main, "settings", config)
    db.init_database()
    admin = db.create_admin("rotation-admin", OLD_PASSWORD)
    analyst = db.create_regular_user(admin["id"], "rotation-analyst", ANALYST_PASSWORD)
    return SimpleNamespace(config=config, admin=admin, analyst=analyst)


@asynccontextmanager
async def browser():
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app),
                                 base_url="http://testserver", follow_redirects=False) as client:
        yield client


async def login(client, username, password):
    page = await client.get("/login")
    assert page.status_code == 200
    match = CSRF.search(page.text)
    assert match
    return await client.post("/login", data={"username": username, "password": password,
                                             "csrf_token": match.group(1)})


def sessions_for(user_id):
    with db.connection() as conn:
        return conn.execute("SELECT COUNT(*) FROM sessions WHERE user_id = ?", (user_id,)).fetchone()[0]


def assert_no_secret_material(value, secrets):
    text = value if isinstance(value, str) else json.dumps(value, sort_keys=True)
    assert all(secret not in text for secret in secrets if secret)


def test_rotation_revokes_all_admin_cookies_preserves_analyst_and_allows_only_new_password(workspace, capsys, caplog):
    prior_hash = db.get_user(workspace.admin["username"])["password_hash"]
    analyst_before = db.get_user(workspace.analyst["username"])
    responses = []
    async def scenario():
        async with browser() as first, browser() as second, browser() as analyst, browser() as replay, browser() as fresh:
            for client in (first, second):
                response = await login(client, workspace.admin["username"], OLD_PASSWORD)
                responses.append(response.text)
                assert response.status_code == 303
            assert (await login(analyst, workspace.analyst["username"], ANALYST_PASSWORD)).status_code == 303
            old_tokens = [client.cookies.get("aegis_session") for client in (first, second)]
            analyst_token = analyst.cookies.get("aegis_session")
            assert all(old_tokens) and old_tokens[0] != old_tokens[1]
            assert sessions_for(workspace.admin["id"]) == 2
            page = await first.get("/admin/users")
            assert page.status_code == 200
            old_csrf = CSRF.search(page.text).group(1)

            result = db.rotate_admin_password(workspace.admin["username"], OLD_PASSWORD, NEW_PASSWORD)
            assert result["id"] == workspace.admin["id"] and result["role"] == "admin"
            assert result["revoked_sessions"] == 2 and "password_hash" not in result
            assert sessions_for(workspace.admin["id"]) == 0
            assert sessions_for(workspace.analyst["id"]) == 1
            assert db.get_user(workspace.analyst["username"]) == analyst_before
            for client, token in zip((first, second), old_tokens, strict=True):
                rejected = await client.get("/admin/users")
                assert rejected.status_code == 303 and rejected.headers["location"] == "/login"
                assert db.get_session_user(token) == (None, None)
                replay.cookies.clear()
                replay.cookies.set("aegis_session", token)
                replayed = await replay.get("/admin/users")
                assert replayed.status_code == 303 and replayed.headers["location"] == "/login"
            denied_write = await replay.post("/admin/users", data={"csrf_token": old_csrf,
                "username": "must-not-be-created", "password": NEW_PASSWORD})
            assert denied_write.status_code == 303 and db.get_user("must-not-be-created") is None
            assert (await analyst.get("/")).status_code == 200
            assert (await analyst.get("/admin/users")).status_code == 403
            assert db.get_session_user(analyst_token)[0]["id"] == workspace.analyst["id"]

            refused = await login(fresh, workspace.admin["username"], OLD_PASSWORD)
            responses.append(refused.text)
            assert refused.status_code == 401 and not fresh.cookies.get("aegis_session")
            assert sessions_for(workspace.admin["id"]) == 0
            accepted = await login(first, workspace.admin["username"], NEW_PASSWORD)
            responses.append(accepted.text)
            assert accepted.status_code == 303
            new_token = first.cookies.get("aegis_session")
            assert new_token and new_token not in old_tokens
            accounts = await first.get("/admin/users")
            audit_page = await first.get("/audit")
            assert accounts.status_code == audit_page.status_code == 200
            responses.extend([accounts.text, audit_page.text])
            current_hash = db.get_user(workspace.admin["username"])["password_hash"]
            assert current_hash != prior_hash and security.verify_password(NEW_PASSWORD, current_hash)
            assert not security.verify_password(OLD_PASSWORD, current_hash)
            events = db.list_audit_events()
            changed = [event for event in events if event["event_type"] == "ADMIN_PASSWORD_CHANGED"]
            assert len(changed) == 1
            assert changed[0]["actor"] == workspace.admin["username"]
            assert changed[0]["object_id"] == str(workspace.admin["id"])
            assert changed[0]["details"]["sessions_revoked"] == 2
            secrets = [OLD_PASSWORD, NEW_PASSWORD, ANALYST_PASSWORD, prior_hash, current_hash,
                       analyst_before["password_hash"], *old_tokens, analyst_token, new_token, old_csrf]
            assert_no_secret_material({"result": result, "accounts": db.list_users(), "audit": events}, secrets)
            assert_no_secret_material("\n".join(responses), secrets)
            assert db.verify_audit_chain()["valid"] is True
    asyncio.run(scenario())
    captured = capsys.readouterr()
    assert_no_secret_material(captured.out + captured.err + caplog.text,
                              [OLD_PASSWORD, NEW_PASSWORD, ANALYST_PASSWORD, prior_hash])


def test_verified_old_password_cannot_mint_session_after_rotation(workspace, monkeypatch):
    real_verify = main.verify_password_and_update
    prior_hash = db.get_user(workspace.admin["username"])["password_hash"]
    interleavings = []
    def rotate_after_real_verification(password, encoded):
        result = real_verify(password, encoded)
        assert password == OLD_PASSWORD and encoded == prior_hash and result == (True, None)
        interleavings.append(db.rotate_admin_password(workspace.admin["username"], OLD_PASSWORD, NEW_PASSWORD))
        return result
    monkeypatch.setattr(main, "verify_password_and_update", rotate_after_real_verification)
    async def scenario():
        async with browser() as client:
            response = await login(client, workspace.admin["username"], OLD_PASSWORD)
            assert response.status_code == 401 and not client.cookies.get("aegis_session")
            assert sessions_for(workspace.admin["id"]) == 0
            assert_no_secret_material(response.text, [OLD_PASSWORD, NEW_PASSWORD, prior_hash])
    asyncio.run(scenario())
    assert len(interleavings) == 1 and interleavings[0]["revoked_sessions"] == 0
    current_hash = db.get_user(workspace.admin["username"])["password_hash"]
    assert security.verify_password(NEW_PASSWORD, current_hash)
    events = db.list_audit_events()
    assert any(item["event_type"] == "LOGIN_FAILED" for item in events)
    assert not any(item["event_type"] == "LOGIN_SUCCEEDED" for item in events)
    assert_no_secret_material(events, [OLD_PASSWORD, NEW_PASSWORD, prior_hash, current_hash])
    assert db.verify_audit_chain()["valid"] is True


def test_rotation_after_legacy_upgrade_blocks_stale_effective_hash_at_session_insert(workspace, monkeypatch):
    with db.connection() as conn:
        conn.execute("UPDATE users SET password_hash = ? WHERE id = ?", (LEGACY_HASH, workspace.admin["id"]))
    real_create = db.create_session
    verified_hashes = []
    def rotate_before_real_session(user_id, path=None, *, expected_password_hash=None):
        effective_hash = db.get_user(workspace.admin["username"])["password_hash"]
        assert effective_hash.startswith("$argon2id$") and effective_hash != LEGACY_HASH
        assert expected_password_hash == effective_hash
        verified_hashes.append(effective_hash)
        db.rotate_admin_password(workspace.admin["username"], LEGACY_PASSWORD, NEW_PASSWORD)
        return real_create(user_id, path, expected_password_hash=expected_password_hash)
    monkeypatch.setattr(db, "create_session", rotate_before_real_session)
    async def scenario():
        async with browser() as client:
            response = await login(client, workspace.admin["username"], LEGACY_PASSWORD)
            assert response.status_code == 401 and not client.cookies.get("aegis_session")
            assert sessions_for(workspace.admin["id"]) == 0
            assert_no_secret_material(response.text, [LEGACY_PASSWORD, NEW_PASSWORD, LEGACY_HASH, *verified_hashes])
    asyncio.run(scenario())
    assert len(verified_hashes) == 1
    events = list(reversed(db.list_audit_events()))
    types = [event["event_type"] for event in events]
    assert types.index("PASSWORD_HASH_UPGRADED") < types.index("ADMIN_PASSWORD_CHANGED") < types.index("LOGIN_FAILED")
    assert security.verify_password(NEW_PASSWORD, db.get_user(workspace.admin["username"])["password_hash"])
    assert_no_secret_material(events, [LEGACY_PASSWORD, NEW_PASSWORD, LEGACY_HASH, *verified_hashes])
    assert db.verify_audit_chain()["valid"] is True


def test_current_hash_login_racing_regular_account_deletion_never_restores_access(workspace, monkeypatch):
    real_verify = main.verify_password_and_update
    def delete_after_real_verification(password, encoded):
        result = real_verify(password, encoded)
        assert password == ANALYST_PASSWORD and result == (True, None)
        db.deactivate_regular_user(workspace.admin["id"], workspace.analyst["id"])
        return result
    monkeypatch.setattr(main, "verify_password_and_update", delete_after_real_verification)
    async def scenario():
        async with browser() as client:
            response = await login(client, workspace.analyst["username"], ANALYST_PASSWORD)
            assert response.status_code == 401 and not client.cookies.get("aegis_session")
            assert (await client.get("/")).status_code == 303
    asyncio.run(scenario())
    assert db.get_user(workspace.analyst["username"]) is None
    assert sessions_for(workspace.analyst["id"]) == 0
    assert db.verify_audit_chain()["valid"] is True


def test_role_change_after_verified_admin_password_cannot_leave_admin_authority(workspace, monkeypatch):
    real_verify = main.verify_password_and_update
    def demote_after_real_verification(password, encoded):
        result = real_verify(password, encoded)
        assert password == OLD_PASSWORD and result == (True, None)
        # Simulate a simultaneous authoritative role update in the test database.
        with db.connection() as conn:
            conn.execute("UPDATE users SET role = 'analyst' WHERE id = ?", (workspace.admin["id"],))
        return result
    monkeypatch.setattr(main, "verify_password_and_update", demote_after_real_verification)
    async def scenario():
        async with browser() as client:
            response = await login(client, workspace.admin["username"], OLD_PASSWORD)
            assert response.status_code == 303
            token = client.cookies.get("aegis_session")
            assert token and db.get_session_user(token)[0]["role"] == "analyst"
            assert (await client.get("/")).status_code == 200
            assert (await client.get("/admin/users")).status_code == 403
            assert (await client.get("/audit")).status_code == 403
    asyncio.run(scenario())
    with pytest.raises(PermissionError):
        db.rotate_admin_password(workspace.admin["username"], OLD_PASSWORD, NEW_PASSWORD)
    assert db.verify_audit_chain()["valid"] is True
