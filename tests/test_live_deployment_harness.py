"""Check operator-input/HTML parsing without contacting a server or model."""

from __future__ import annotations

import importlib.util
import json
import os
from pathlib import Path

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
    page = response('''<table><tr><th>Username</th></tr>
    <tr><td><strong>deleted-user</strong><small>Deleted</small></td><td>Access revoked</td></tr>
    <tr><td><strong>active-user</strong><small>Name</small></td><td>
    <form action="/admin/users/42/delete"><input name="csrf_token" value="secret"></form></td></tr>
    </table>''')
    assert live.account_rows(page) == {"deleted-user": None, "active-user": 42}
    assert "forbidden" not in live.account_rows(page)


def test_snapshot_captures_only_answer_source_and_public_model_metadata():
    page = response(f'''<input name="csrf_token" value="private-csrf">
    <pre class="rationale-text">Remaining quantities are back orders.</pre>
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
