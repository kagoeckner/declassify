"""Check operator-input/HTML parsing without contacting a server or model."""

from __future__ import annotations

import importlib.util
import json
import os
from pathlib import Path
from types import SimpleNamespace

from jinja2 import Environment, FileSystemLoader, select_autoescape
import pytest
import requests


SCRIPT = Path(__file__).resolve().parents[1] / "scripts/check_live_deployment.py"
SPEC = importlib.util.spec_from_file_location("live_deployment_check", SCRIPT)
live = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(live)


def response(body: str, status: int = 200) -> requests.Response:
    result = requests.Response()
    result.status_code = status
    result._content = body.encode()
    result.encoding = "utf-8"
    return result


def render_current_template(name, **values):
    templates = Environment(loader=FileSystemLoader(SCRIPT.parents[1] / "app/templates"), autoescape=select_autoescape())
    return response(templates.get_template(name).render(
        user={"username": "fixture-admin", "display_name": "Fixture Admin", "role": "admin"},
        csrf_token="fixture-csrf", request=SimpleNamespace(url=SimpleNamespace(path="/admin/users")),
        url_for=lambda *args, **kwargs: "/static" + kwargs.get("path", ""),
        account_form={}, account_filters={}, **values,
    ))


def account(username, identifier, *, role="analyst", active=True):
    return {"username": username, "id": identifier, "display_name": username,
            "role": role, "active": active, "assigned_count": 1, "pending_count": 1,
            "archived_count": 0, "assignment_url": f"/?assignee={identifier}",
            "archive_url": f"/?assignee={identifier}&view=history",
            "revoke_url": f"/admin/users/{identifier}/revoke?q=example&amp;access=active"}


@pytest.mark.parametrize("value", ["http://example.org", "https://user:secret@example.org", "https://example.org/path", "https://example.org/?key=secret", "https://example.org/#fragment"])
def test_origin_refuses_credentials_or_non_https_authority(value):
    with pytest.raises(live.CheckFailure):
        live.origin_value(value)


def test_private_credentials_require_owned_regular_private_file(tmp_path):
    path = tmp_path / "admin.json"
    path.write_text(json.dumps({"username": "kyle", "password": "test-secret-password"}))
    path.chmod(0o600)
    assert live.credentials(live.read_private_json(path))["username"] == "kyle"
    path.chmod(0o644)
    with pytest.raises(live.CheckFailure, match="mode0400_or0600"):
        live.read_private_json(path)
    path.chmod(0o600)
    link = tmp_path / "link.json"
    link.symlink_to(path)
    with pytest.raises(OSError):
        live.read_private_json(link)


def test_exclusive_state_refuses_overwrite_and_atomic_advance_keeps_permissions(tmp_path):
    path = tmp_path / "state.json"
    live.write_json_exclusive(path, {"phase": "started", "password": "private"})
    assert path.stat().st_mode & 0o777 == 0o600
    with pytest.raises(FileExistsError):
        live.write_json_exclusive(path, {"overwritten": True})
    assert live.read_private_json(path)["password"] == "private"
    live.save_private_state(path, {"phase": "completed", "password": "private"})
    assert live.read_private_json(path)["phase"] == "completed"
    assert path.stat().st_mode & 0o777 == 0o600


def test_account_parser_distinguishes_active_deleted_and_absent_accounts():
    page = render_current_template("accounts.html", accounts=[
        account("deleted-user", 40, active=False), account("fixture-admin", 1, role="admin"),
        account("active-user", 42), account("supervisor", 2, role="supervisor"),
    ])
    assert live.account_rows(page) == {"deleted-user": None, "fixture-admin": None,
                                      "active-user": 42, "supervisor": None}
    assert "forbidden" not in live.account_rows(page)


@pytest.mark.parametrize("replacement", ["<td>Admin</td>", "<td>Supervisor</td>"])
def test_account_parser_does_not_treat_protected_role_as_regular(replacement):
    page = render_current_template("accounts.html", accounts=[account("active-user", 42)])
    page._content = page.text.replace("<td>Regular user</td>", replacement).encode()
    with pytest.raises(live.CheckFailure, match="role_or_status_mismatch"):
        live.account_rows(page)


def test_create_regular_checks_current_redirect_and_new_identity():
    class Admin:
        created = False

        def get(self, path):
            assert path == "/admin/users"
            return render_current_template("accounts.html", accounts=[account("created-user", 42)] if self.created else [])

        def post(self, path, data):
            assert path == "/admin/users" and data["csrf_token"] == "fixture-csrf"
            assert data["username"] == "created-user"
            self.created = True
            result = response("", 303)
            result.headers["Location"] = "/admin/users?completed=created&account=42#account-roster-title"
            return result

    assert live.create_regular(Admin(), {"username": "created-user", "password": "fixture-only-password"}) == 42


@pytest.mark.parametrize("wrong_identity", [False, True])
def test_revocation_follows_current_confirmation_and_checks_target(wrong_identity):
    class Admin:
        paths = []
        posted = False

        def get(self, path):
            self.paths.append(path)
            if path == "/admin/users":
                return render_current_template("accounts.html", accounts=[account("active-user", 42)])
            assert path == "/admin/users/42/revoke"
            target = account("wrong-user" if wrong_identity else "active-user", 42)
            return render_current_template("account_revoke.html", target_account=target, account_return_url="/admin/users#account-roster-title")

        def post(self, path, data):
            assert path == "/admin/users/42/delete" and data == {"csrf_token": "fixture-csrf"}
            self.posted = True
            result = response("", 303)
            result.headers["Location"] = "/admin/users?completed=deleted&account=42#account-roster-title"
            return result

    admin = Admin()
    if wrong_identity:
        with pytest.raises(live.CheckFailure, match="identity_mismatch"):
            live.revoke_regular(admin, 42, "active-user")
        assert not admin.posted
    else:
        live.revoke_regular(admin, 42, "active-user")
        assert admin.posted and admin.paths[-1] == "/admin/users/42/revoke"


def test_snapshot_captures_only_answer_source_and_public_model_metadata():
    page = response(f'''<input name="csrf_token" value="private-csrf">
    <pre class="rationale-text">The excerpt states six transport sorties.</pre>
    <pre class="rationale-text">{live.EXCERPT}</pre>
    <p>Model: Qwen/Qwen2.5-0.5B-Instruct</p><p>Model revision: pinned</p>
    <p>Response time: 4.23 seconds, excluding model startup.</p>''')
    snapshot = live.answer_snapshot(page)
    assert snapshot["contains_expected_fact"]
    assert snapshot["displayed_full_response_seconds_rounded"] == 4.23
    assert "private-csrf" not in json.dumps(snapshot)
    assert "csrf_token" not in json.dumps(snapshot)
    changed = response(page.text.replace(live.EXCERPT, "Different source"))
    with pytest.raises(live.CheckFailure, match="source_excerpt_mismatch"):
        live.answer_snapshot(changed)


def test_invalid_origin_report_never_copies_secret_url_or_credentials(tmp_path, capsys):
    credential_path = tmp_path / "admin.json"
    credential_path.write_text('{"username":"admin","password":"private-test-password"}')
    credential_path.chmod(0o600)
    report_path = tmp_path / "report.json"
    result = live.main([
        "--phase", "before-restart", "--origin", "https://user:url-secret@example.org",
        "--ca-file", str(tmp_path / "ca.crt"), "--credentials", str(credential_path),
        "--state", str(tmp_path / "state.json"), "--output", str(report_path),
    ])
    assert result == 1
    report = report_path.read_text()
    printed = capsys.readouterr().out
    assert "url-secret" not in report + printed
    assert "private-test-password" not in report + printed
    assert json.loads(report)["failure_code"] == "origin_must_be_https_authority_only"
