"""Browser recovery preserves the same server-side permission denial."""
from __future__ import annotations

import asyncio
import re

import httpx
import pytest

from app import db, main
from app.settings import Settings


PASSWORD = "synthetic-permission-response-password-2026"


@pytest.fixture
def workspace(tmp_path, monkeypatch):
    configured = Settings(environment="cloud", demo_mode=False, secure_cookies=False,
                          database_path=tmp_path / "permission-responses.db")
    monkeypatch.setattr(db, "settings", configured)
    monkeypatch.setattr(main, "settings", configured)
    db.init_database()
    admin = db.create_admin("permission-admin", PASSWORD)
    db.create_regular_user(admin["id"], "permission-analyst", PASSWORD)


async def sign_in(client, username):
    page = await client.get("/login")
    csrf = re.search(r'name="csrf_token" value="([^"]+)"', page.text).group(1)
    response = await client.post("/login", data={"username": username, "password": PASSWORD,
                                                "csrf_token": csrf})
    assert response.status_code == 303


@pytest.mark.parametrize("accept,html", [("text/html", True), ("application/json", False),
                                       ("*/*", False)])
def test_analyst_admin_route_remains_forbidden_with_browser_recovery(workspace, accept, html):
    async def scenario():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app),
                                     base_url="http://testserver", follow_redirects=False) as client:
            await sign_in(client, "permission-analyst")
            with db.connection() as conn:
                before = {table: [tuple(row) for row in conn.execute(f"SELECT * FROM {table} ORDER BY rowid")]
                          for table in ("users", "sessions", "audit_events")}
            response = await client.get("/admin/users", headers={"accept": accept})
            assert response.status_code == 403
            assert response.headers["cache-control"] == "no-store"
            if html:
                assert response.headers["content-type"].startswith("text/html")
                assert "This page is not available to your account" in response.text
                assert 'href="/"' in response.text and "Return to workspace" in response.text
                assert "Administrator role required" not in response.text
            else:
                assert response.json() == {"detail": "Administrator role required"}
            with db.connection() as conn:
                after = {table: [tuple(row) for row in conn.execute(f"SELECT * FROM {table} ORDER BY rowid")]
                         for table in before}
            assert after == before
    asyncio.run(scenario())


def test_api_permission_errors_remain_json_even_for_html_accept(workspace):
    async def scenario():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app),
                                     base_url="http://testserver", follow_redirects=False) as client:
            await sign_in(client, "permission-admin")
            response = await client.get("/api/chat", headers={"accept": "text/html"})
            assert response.status_code == 403
            assert response.headers["content-type"].startswith("application/json")
            assert "detail" in response.json()
            assert "Return to workspace" not in response.text
    asyncio.run(scenario())
