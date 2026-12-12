"""Password-library migration checks using a fixed synthetic legacy fixture."""

from __future__ import annotations

import asyncio
import re
from types import SimpleNamespace

import httpx
import pytest
from pwdlib import PasswordHash
from pwdlib.exceptions import HashGenerationError
from pwdlib.hashers.argon2 import Argon2Hasher

from app import db, main, security
from app.settings import Settings


LEGACY_PASSWORD = "legacy-test-password-2026"
LEGACY_HASH = "scrypt$16384$8$1$ABEiM0RVZneImaq7zN3u_w==$zZxjwo3gOKGBvcskXJK53YB2BZ9WEEjnF8oKS9gt-wE="


def test_legacy_fixture_verifies_without_creating_a_new_legacy_hash():
    assert security.verify_password(LEGACY_PASSWORD, LEGACY_HASH)
    assert not security.verify_password("wrong-test-password", LEGACY_HASH)
    valid, updated = security.verify_password_and_update(LEGACY_PASSWORD, LEGACY_HASH)
    assert valid and updated.startswith("$argon2id$")
    assert PasswordHash.recommended().verify(LEGACY_PASSWORD, updated)
    assert security.verify_password_and_update("wrong-test-password", LEGACY_HASH) == (False, None)


@pytest.mark.parametrize("malformed", [
    "", "not-a-hash", "$argon2id$invalid", "$argon2id$v=19$m=65536,t=3,p=4$?$?",
    "$argon2id$v=19$m=0,t=0,p=0$YWJj$YWJj",
    LEGACY_HASH.replace("$16384$", "$1073741824$"),
    LEGACY_HASH.replace("$8$1$", "$8$2$"),
    LEGACY_HASH.replace("ABEiM0RVZneImaq7zN3u_w==", "ABEiM0RVZneImaq7zN3u_w=Z"),
    LEGACY_HASH.replace("ABEiM0RVZneImaq7zN3u_w==", "ABEiM0RVZneImaq7zN3u_x=="),
    LEGACY_HASH.replace("$zZxj", "$?Zxj"),
    LEGACY_HASH + "$extra", None, b"not-a-string", "x" * 1025,
])
def test_malformed_hashes_are_safe_and_never_upgrade(malformed):
    assert not security.verify_password(LEGACY_PASSWORD, malformed)
    assert security.verify_password_and_update(LEGACY_PASSWORD, malformed) == (False, None)


def test_current_library_hash_needs_no_replacement():
    encoded = security.hash_password(LEGACY_PASSWORD)
    assert security.verify_password_and_update(LEGACY_PASSWORD, encoded) == (True, None)
    assert security.verify_password_and_update("wrong-test-password", encoded) == (False, None)


def test_existing_argon2_hash_is_upgraded_by_library_policy():
    # Deliberately reduced parameters are used only to exercise policy migration.
    previous_policy = PasswordHash((Argon2Hasher(time_cost=1, memory_cost=8192, parallelism=1),))
    old_hash = previous_policy.hash(LEGACY_PASSWORD)
    valid, replacement = security.verify_password_and_update(LEGACY_PASSWORD, old_hash)
    assert valid and replacement and replacement != old_hash
    assert PasswordHash.recommended().verify(LEGACY_PASSWORD, replacement)
    assert security.verify_password_and_update(LEGACY_PASSWORD, replacement) == (True, None)


def test_read_only_verification_does_not_generate_a_hash(monkeypatch):
    def unexpected_hash(*args, **kwargs):
        pytest.fail("Read-only verification generated a replacement")

    monkeypatch.setattr(security, "hash_password", unexpected_hash)
    assert security.verify_password(LEGACY_PASSWORD, LEGACY_HASH)


def test_generation_failure_is_not_treated_as_wrong_credentials(monkeypatch):
    def fail_generation(*args, **kwargs):
        raise HashGenerationError()

    monkeypatch.setattr(security, "hash_password", fail_generation)
    with pytest.raises(HashGenerationError):
        security.verify_password_and_update(LEGACY_PASSWORD, LEGACY_HASH)


@pytest.fixture
def legacy_login_workspace(tmp_path, monkeypatch):
    configured = Settings(
        environment="cloud", demo_mode=False, secure_cookies=False,
        database_path=tmp_path / "legacy-password.db",
    )
    monkeypatch.setattr(db, "settings", configured)
    monkeypatch.setattr(main, "settings", configured)
    db.init_database()
    admin = db.create_admin("password-admin", "test-admin-password-2026")
    user = db.create_regular_user(admin["id"], "legacy-user", LEGACY_PASSWORD)
    with db.connection() as conn:
        conn.execute("UPDATE users SET password_hash = ? WHERE id = ?", (LEGACY_HASH, user["id"]))
    return SimpleNamespace(config=configured, admin=admin, user=user)


async def _login(password):
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=main.app), base_url="http://testserver", follow_redirects=False,
    ) as client:
        page = await client.get("/login")
        csrf = re.search(r'name="csrf_token" value="([^"]+)"', page.text).group(1)
        response = await client.post("/login", data={
            "username": "legacy-user", "password": password, "csrf_token": csrf,
        })
        return response, client.cookies.get("aegis_session")


def test_successful_legacy_login_atomically_upgrades_hash(legacy_login_workspace):
    response, token = asyncio.run(_login(LEGACY_PASSWORD))
    assert response.status_code == 303 and token
    stored = db.get_user("legacy-user")
    assert stored["password_hash"].startswith("$argon2id$")
    assert PasswordHash.recommended().verify(LEGACY_PASSWORD, stored["password_hash"])
    assert db.get_session_user(token)[0]["id"] == stored["id"]
    assert db.verify_audit_chain()["valid"]


def test_wrong_legacy_password_does_not_upgrade_or_create_session(legacy_login_workspace):
    response, token = asyncio.run(_login("wrong-test-password"))
    assert response.status_code == 401 and not token
    assert db.get_user("legacy-user")["password_hash"] == LEGACY_HASH


def test_deletion_during_legacy_upgrade_cannot_restore_access(legacy_login_workspace, monkeypatch):
    real_upgrade = db.upgrade_password_hash

    def deleted_upgrade(user_id, expected_hash, replacement_hash):
        db.deactivate_regular_user(legacy_login_workspace.admin["id"], user_id)
        return real_upgrade(user_id, expected_hash, replacement_hash)

    monkeypatch.setattr(db, "upgrade_password_hash", deleted_upgrade)
    response, token = asyncio.run(_login(LEGACY_PASSWORD))
    assert response.status_code == 401 and not token
    assert db.get_user("legacy-user") is None
    with db.connection() as conn:
        assert conn.execute("SELECT password_hash FROM users WHERE id = ?", (legacy_login_workspace.user["id"],)).fetchone()[0] == ""


def test_hash_change_during_legacy_upgrade_rejects_stale_login(legacy_login_workspace, monkeypatch):
    replacement = security.hash_password("different-test-password-2026")
    real_upgrade = db.upgrade_password_hash

    def changed_upgrade(user_id, expected_hash, replacement_hash):
        with db.connection() as conn:
            conn.execute("UPDATE users SET password_hash = ? WHERE id = ?", (replacement, user_id))
        return real_upgrade(user_id, expected_hash, replacement_hash)

    monkeypatch.setattr(db, "upgrade_password_hash", changed_upgrade)
    response, token = asyncio.run(_login(LEGACY_PASSWORD))
    assert response.status_code == 401 and not token
    assert db.get_user("legacy-user")["password_hash"] == replacement
