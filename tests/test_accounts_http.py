"""Exercise account controls through real ASGI HTTP requests and cookie sessions.

These tests use separate cookie jars for the administrator, regular user and
replayed cookies. They do not substitute authentication or call route functions
directly. No model server or cloud resources are needed for this milestone.
"""

from __future__ import annotations

import asyncio
import re
from contextlib import asynccontextmanager

import httpx
import pytest

from app import db, main
from app.settings import Settings


PASSWORD = "test-only-account-password-2026"
CSRF_PATTERN = re.compile(r'name="csrf_token" value="([^"]+)"')


def _csrf(response: httpx.Response) -> str:
    match = CSRF_PATTERN.search(response.text)
    assert match, "Expected an HTML form with a CSRF token"
    return match.group(1)


@pytest.fixture
def cloud_accounts(tmp_path, monkeypatch):
    configured = Settings(
        environment="cloud",
        demo_mode=False,
        secure_cookies=False,
        database_path=tmp_path / "accounts.db",
    )
    monkeypatch.setattr(db, "settings", configured)
    monkeypatch.setattr(main, "settings", configured)
    db.init_database()
    admin = db.create_admin("project-admin", PASSWORD)
    return admin


@asynccontextmanager
async def _client():
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=main.app),
        base_url="http://testserver",
        follow_redirects=False,
    ) as client:
        yield client


async def _login(client, username, password=PASSWORD):
    login_page = await client.get("/login")
    assert login_page.status_code == 200
    return await client.post(
        "/login",
        data={"username": username, "password": password, "csrf_token": _csrf(login_page)},
    )


def test_admin_creates_regular_user_and_server_denies_account_privilege(cloud_accounts):
    async def scenario():
        async with _client() as anonymous, _client() as admin, _client() as regular:
            assert (await anonymous.get("/admin/users")).status_code == 303
            assert (await anonymous.post(
                "/admin/users", data={"username": "anonymous-created", "password": PASSWORD}
            )).status_code == 303
            assert db.get_user("anonymous-created") is None
            assert (await _login(admin, "project-admin")).status_code == 303
            accounts = await admin.get("/admin/users")
            assert accounts.status_code == 200
            token = _csrf(accounts)

            invalid = await admin.post(
                "/admin/users",
                data={"username": "wrong-csrf", "password": PASSWORD, "csrf_token": "invalid"},
            )
            assert invalid.status_code == 403
            assert db.get_user("wrong-csrf") is None

            created = await admin.post(
                "/admin/users",
                data={
                    "username": "regular-one",
                    "display_name": "<script>alert('escaped')</script>",
                    "password": PASSWORD,
                    "csrf_token": token,
                    "role": "admin",  # A client-supplied role cannot grant privileges.
                },
            )
            assert created.status_code == 303
            account = db.get_user("regular-one")
            assert account and account["role"] == "analyst"
            listed = await admin.get("/admin/users")
            assert "&lt;script&gt;" in listed.text
            assert "<script>alert('escaped')</script>" not in listed.text
            assert PASSWORD not in listed.text
            assert account["password_hash"] not in listed.text

            duplicate = await admin.post(
                "/admin/users",
                data={"username": "regular-one", "password": PASSWORD, "csrf_token": token},
            )
            assert duplicate.status_code in {400, 409}
            assert len(db.list_users()) == 2
            protected_admin = await admin.post(
                f"/admin/users/{cloud_accounts['id']}/delete", data={"csrf_token": token}
            )
            assert protected_admin.status_code == 403
            assert db.get_user("project-admin") is not None

            assert (await _login(regular, "regular-one")).status_code == 303
            queue = await regular.get("/")
            regular_csrf = _csrf(queue)
            assert 'href="/admin/users"' not in queue.text
            assert (await regular.get("/admin/users")).status_code == 403
            denied_create = await regular.post(
                "/admin/users",
                data={"username": "forbidden", "password": PASSWORD, "csrf_token": regular_csrf},
            )
            assert denied_create.status_code == 403
            assert db.get_user("forbidden") is None
            denied_delete = await regular.post(
                f"/admin/users/{cloud_accounts['id']}/delete",
                data={"csrf_token": regular_csrf},
            )
            assert denied_delete.status_code == 403
            assert db.get_user("project-admin") is not None
            assert db.verify_audit_chain()["valid"] is True

    asyncio.run(scenario())


def test_deletion_revokes_open_sessions_and_credentials_across_startup(cloud_accounts):
    created = db.create_regular_user(cloud_accounts["id"], "delete-me", PASSWORD)

    async def scenario():
        async with _client() as admin, _client() as regular, _client() as replay:
            assert (await _login(admin, "project-admin")).status_code == 303
            assert (await _login(regular, "delete-me")).status_code == 303
            old_cookie = regular.cookies.get("aegis_session")
            replay.cookies.set("aegis_session", old_cookie)
            assert (await regular.get("/")).status_code == 200
            assert (await replay.get("/")).status_code == 200

            accounts = await admin.get("/admin/users")
            delete_path = f"/admin/users/{created['id']}/delete"
            denied = await admin.post(delete_path, data={"csrf_token": "invalid"})
            assert denied.status_code == 403
            assert (await regular.get("/")).status_code == 200
            deleted = await admin.post(delete_path, data={"csrf_token": _csrf(accounts)})
            assert deleted.status_code == 303
            assert db.get_user("delete-me") is None
            for client in (regular, replay):
                response = await client.get("/")
                assert response.status_code == 303
                assert response.headers["location"] == "/login"

            # Re-run the real startup lifecycle over the same on-disk database.
            async with main.lifespan(main.app):
                assert db.get_user("delete-me") is None
                assert (await replay.get("/")).status_code == 303
                fresh_login = await _login(regular, "delete-me")
                assert fresh_login.status_code == 401
                assert db.get_session_user(old_cookie) == (None, None)
            assert db.verify_audit_chain()["valid"] is True

    asyncio.run(scenario())


def test_logout_invalidates_a_copied_cookie(cloud_accounts):
    db.create_regular_user(cloud_accounts["id"], "logout-user", PASSWORD)

    async def scenario():
        async with _client() as regular, _client() as replay:
            assert (await _login(regular, "logout-user")).status_code == 303
            old_cookie = regular.cookies.get("aegis_session")
            replay.cookies.set("aegis_session", old_cookie)
            page = await regular.get("/")
            assert page.status_code == 200
            logged_out = await regular.post("/logout", data={"csrf_token": _csrf(page)})
            assert logged_out.status_code == 303
            assert not regular.cookies.get("aegis_session")
            assert (await replay.get("/")).status_code == 303
            assert db.get_session_user(old_cookie) == (None, None)
            assert (await _login(regular, "logout-user")).status_code == 303

    asyncio.run(scenario())


def test_cloud_startup_has_no_demo_accounts_and_disables_uploads(cloud_accounts):
    async def scenario():
        async with main.lifespan(main.app):
            assert [user["username"] for user in db.list_users()] == ["project-admin"]
            assert db.list_documents(), "Bundled synthetic records must remain available in cloud mode"
            async with _client() as client:
                login_page = await client.get("/login")
                assert login_page.status_code == 200
                assert "analyst-demo-2026" not in login_page.text
                assert "admin-demo-2026" not in login_page.text
                assert (await _login(client, "project-admin")).status_code == 303
                queue = await client.get("/")
                assert 'href="/upload"' not in queue.text
                assert (await client.get("/upload")).status_code == 403
                assert (await client.post("/upload")).status_code == 403
                response = await client.post(
                    "/upload",
                    data={"csrf_token": _csrf(queue)},
                    files={"file": ("synthetic.pdf", b"%PDF-1.4\n", "application/pdf")},
                )
                assert response.status_code == 403

    asyncio.run(scenario())
