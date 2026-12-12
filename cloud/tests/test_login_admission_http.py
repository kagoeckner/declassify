"""Bound concurrent real-route login work, without timing thresholds or live data."""
from __future__ import annotations

import asyncio
import threading

import pytest

from app import db, main, security
from test_login_verification_paths import PASSWORD, sign_in, workspace


def auth_rows():
    with db.connection() as conn:
        return {table: [tuple(row) for row in conn.execute(f"SELECT * FROM {table} ORDER BY rowid")]
                for table in ("users", "sessions", "audit_events")}


def test_two_active_verifications_reject_excess_uniformly_without_lookup_or_mutation(workspace, monkeypatch):
    monkeypatch.setattr(main, "LOGIN_VERIFICATION_GATE",
                        threading.BoundedSemaphore(security.MAX_CONCURRENT_LOGIN_VERIFICATIONS))
    assert security.MAX_CONCURRENT_LOGIN_VERIFICATIONS == 2
    entered = threading.Event()
    release = threading.Event()
    lock = threading.Lock()
    workers = {"current": 0, "peak": 0, "calls": 0}
    lookups = []
    real_lookup = db.get_user
    real_verify = main.verify_password_and_update

    def lookup(username):
        lookups.append(username)
        return real_lookup(username)

    def blocked_verification(password, encoded):
        with lock:
            workers["current"] += 1
            workers["calls"] += 1
            workers["peak"] = max(workers["peak"], workers["current"])
            if workers["current"] == 2:
                entered.set()
        try:
            if not release.wait(10):
                raise RuntimeError("Fixture verification was not released")
            return False, None
        finally:
            with lock:
                workers["current"] -= 1

    monkeypatch.setattr(db, "get_user", lookup)
    monkeypatch.setattr(main, "verify_password_and_update", blocked_verification)

    async def scenario():
        admitted = [asyncio.create_task(sign_in(name, "wrong-synthetic-password"))
                    for name in ("login-path-active", "login-path-missing")]
        try:
            assert await asyncio.to_thread(entered.wait, 5), "Both admitted requests did not reach verification"
            before = auth_rows()
            for name in ("login-path-active", "login-path-missing", "login-path-revoked"):
                response, cookie = await sign_in(name, PASSWORD)
                assert response.status_code == 429 and cookie is None
                assert response.headers["retry-after"] == "2"
                assert response.headers["cache-control"] == "no-store"
                assert "Sign-in is busy. Wait briefly and try again." in response.text
                assert 'name="csrf_token"' in response.text and 'name="password"' in response.text
            # Invalid forms/CSRF still stop before admission, even when slots are full.
            assert (await sign_in("x" * 65, PASSWORD))[0].status_code == 400
            assert (await sign_in("login-path-active", PASSWORD, valid_csrf=False))[0].status_code == 403
            unchanged = auth_rows() == before
            assert unchanged, "Busy/invalid login mutated authentication rows"
            assert sorted(lookups) == ["login-path-active", "login-path-missing"]
            assert workers["calls"] == workers["peak"] == workers["current"] == 2
        finally:
            release.set()
            responses = await asyncio.gather(*admitted)
        assert all(response.status_code == 401 and cookie is None for response, cookie in responses)
        assert workers["current"] == 0
        # Failure responses returned their slots; the next ordinary login can work.
        monkeypatch.setattr(main, "verify_password_and_update", real_verify)
        response, cookie = await sign_in("login-path-active", PASSWORD)
        assert response.status_code == 303 and cookie

    asyncio.run(scenario())


@pytest.mark.parametrize("failure_point", ["lookup", "verification", "upgrade", "session", "audit"])
def test_login_slot_is_released_after_lookup_hash_or_commit_exception(workspace, monkeypatch, failure_point):
    # One slot makes a leak observable on the very next request.
    monkeypatch.setattr(main, "LOGIN_VERIFICATION_GATE", threading.BoundedSemaphore(1))

    def fail(*args, **kwargs):
        raise RuntimeError("Synthetic login admission fixture failure")

    with monkeypatch.context() as patch:
        password = PASSWORD
        if failure_point == "lookup":
            patch.setattr(db, "get_user", fail)
        elif failure_point == "verification":
            patch.setattr(main, "verify_password_and_update", fail)
        elif failure_point == "upgrade":
            patch.setattr(main, "verify_password_and_update", lambda *args: (True, "synthetic-replacement"))
            patch.setattr(db, "upgrade_password_hash", fail)
        elif failure_point == "session":
            patch.setattr(db, "create_session", fail)
        else:
            password = "wrong-synthetic-password"
            patch.setattr(db, "append_audit", fail)
        with pytest.raises(RuntimeError, match="Synthetic login admission fixture failure"):
            asyncio.run(sign_in("login-path-active", password))

    response, cookie = asyncio.run(sign_in("login-path-active", PASSWORD))
    assert response.status_code == 303 and cookie
