"""Check missing-account password work without timing thresholds or live data."""
from __future__ import annotations

import asyncio
import re
from types import SimpleNamespace

import httpx
import pytest

from app import db, main, security
from app.settings import Settings


PASSWORD = "synthetic-login-path-password-2026"


@pytest.fixture
def workspace(tmp_path, monkeypatch):
    configured = Settings(environment="cloud", demo_mode=False, secure_cookies=False,
                          database_path=tmp_path / "login-paths.db")
    monkeypatch.setattr(db, "settings", configured)
    monkeypatch.setattr(main, "settings", configured)
    db.init_database()
    admin = db.create_admin("login-path-admin", PASSWORD)
    active = db.create_regular_user(admin["id"], "login-path-active", PASSWORD)
    revoked = db.create_regular_user(admin["id"], "login-path-revoked", PASSWORD)
    db.deactivate_regular_user(admin["id"], revoked["id"])
    return SimpleNamespace(admin=admin, active=active, revoked=revoked)


async def sign_in(username, password, *, valid_csrf=True):
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app),
                                 base_url="http://testserver", follow_redirects=False) as client:
        page = await client.get("/login")
        token = re.search(r'name="csrf_token" value="([^"]+)"', page.text).group(1)
        response = await client.post("/login", data={"username": username, "password": password,
                                                     "csrf_token": token if valid_csrf else "wrong"})
        return response, client.cookies.get("aegis_session")


@pytest.mark.parametrize("username", ["login-path-active", "login-path-missing", "login-path-revoked"])
def test_all_validly_framed_wrong_credentials_invoke_password_library(workspace, monkeypatch, username):
    real = main.verify_password_and_update
    calls = []

    def observed(password, encoded):
        calls.append(encoded)
        return real(password, encoded)

    monkeypatch.setattr(main, "verify_password_and_update", observed)
    response, token = asyncio.run(sign_in(username, "wrong-synthetic-password"))
    assert response.status_code == 401 and not token
    assert "Invalid username or password." in response.text
    assert len(calls) == 1
    expected = db.get_user(username)
    assert calls[0] == (expected["password_hash"] if expected else security.DUMMY_PASSWORD_HASH)
    with db.connection() as conn:
        assert conn.execute("SELECT COUNT(*) FROM sessions").fetchone()[0] == 0


def test_dummy_success_cannot_create_or_upgrade_an_account(workspace, monkeypatch):
    monkeypatch.setattr(main, "verify_password_and_update", lambda *args: (True, "fixture-replacement"))

    def unexpected(*args, **kwargs):
        pytest.fail("Dummy verification attempted an account/session mutation")

    monkeypatch.setattr(db, "create_session", unexpected)
    monkeypatch.setattr(db, "upgrade_password_hash", unexpected)
    response, token = asyncio.run(sign_in("login-path-missing", PASSWORD))
    assert response.status_code == 401 and not token
    assert db.get_user("login-path-missing") is None


@pytest.mark.parametrize("username,csrf,status", [("x" * 65, True, 400),
                                                ("login-path-active", False, 403)])
def test_structural_and_csrf_rejections_still_precede_password_work(workspace, monkeypatch, username, csrf, status):
    def unexpected(*args, **kwargs):
        pytest.fail("Invalid form reached password verification")

    monkeypatch.setattr(main, "verify_password_and_update", unexpected)
    response, token = asyncio.run(sign_in(username, PASSWORD, valid_csrf=csrf))
    assert response.status_code == status and not token


def test_unsupported_login_content_type_is_rejected_without_authentication_mutations(workspace, monkeypatch):
    def unexpected(*args, **kwargs):
        pytest.fail("Unsupported form reached password verification")

    monkeypatch.setattr(main, "verify_password_and_update", unexpected)
    with db.connection() as conn:
        before = {table: [tuple(row) for row in conn.execute(f"SELECT * FROM {table} ORDER BY rowid")]
                  for table in ("users", "sessions", "audit_events")}

    async def scenario():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app),
                                     base_url="http://testserver") as client:
            response = await client.post("/login", content=b"not-a-form", headers={
                "content-type": "application/x-unsupported-fixture",
            })
            assert response.status_code == 403
            assert "sign-in form expired" in response.text
            assert "aegis_session" not in client.cookies

    asyncio.run(scenario())
    with db.connection() as conn:
        after = {table: [tuple(row) for row in conn.execute(f"SELECT * FROM {table} ORDER BY rowid")]
                 for table in before}
    assert after == before
