from __future__ import annotations

from dataclasses import replace

import pytest

from app import cli, db
from app.security import verify_password
from app.settings import Settings


@pytest.fixture
def cli_database(tmp_path, monkeypatch):
    configured = Settings(
        environment="cloud", demo_mode=False, database_path=tmp_path / "accounts.db"
    )
    monkeypatch.setattr(cli, "settings", configured)
    monkeypatch.setattr(db, "settings", configured)
    return configured.database_path


def test_prompted_admin_setup_stores_only_hash_and_refuses_repeat(cli_database, monkeypatch, capsys):
    monkeypatch.setattr("builtins.input", lambda prompt: "project-admin")
    monkeypatch.setattr(cli.getpass, "getpass", lambda prompt: "test-only-password-2026")
    assert cli.main(["create-admin"]) == 0
    stored = db.get_user("project-admin")
    assert stored["role"] == "admin"
    assert stored["password_hash"] != "test-only-password-2026"
    assert verify_password("test-only-password-2026", stored["password_hash"])

    def unexpected_prompt(prompt):
        pytest.fail("Existing-admin refusal must happen before prompting")

    monkeypatch.setattr("builtins.input", unexpected_prompt)
    monkeypatch.setattr(cli.getpass, "getpass", unexpected_prompt)
    assert cli.main(["create-admin"]) == 1
    output = capsys.readouterr()
    assert "already exists" in output.err
    assert "test-only-password-2026" not in output.out + output.err
    assert len(db.list_users()) == 1


def test_admin_password_confirmation_failure_leaves_no_account(cli_database, monkeypatch):
    monkeypatch.setattr("builtins.input", lambda prompt: "project-admin")
    passwords = iter(["test-only-password-2026", "different-password-2026"])
    monkeypatch.setattr(cli.getpass, "getpass", lambda prompt: next(passwords))
    assert cli.main(["create-admin"]) == 1
    assert not db.admin_exists()


def test_admin_setup_refuses_echoed_password_fallback(cli_database, monkeypatch):
    monkeypatch.setattr("builtins.input", lambda prompt: "project-admin")

    def unavailable_hidden_input(prompt):
        import warnings

        warnings.warn("Cannot control echo on the terminal.", cli.getpass.GetPassWarning)
        pytest.fail("A password must not be read with echo enabled")

    monkeypatch.setattr(cli.getpass, "getpass", unavailable_hidden_input)
    assert cli.main(["create-admin"]) == 1
    assert not db.admin_exists()


def test_production_configuration_requires_secure_cookies_and_no_demo():
    configured = Settings(environment="production", demo_mode=False, secure_cookies=True, public_origin="https://declassify.example")
    configured.validate()
    with pytest.raises(ValueError, match="SECURE_COOKIES"):
        replace(configured, secure_cookies=False).validate()
    with pytest.raises(ValueError, match="Demo mode"):
        replace(configured, demo_mode=True).validate()
