"""Hidden-prompt rotation without touching actual credentials or deployment state."""

import warnings

import pytest

from app import cli, db
from app.security import verify_password
from app.settings import Settings


CURRENT = "cli-fixture-current-password"
NEW = "cli-fixture-new-password"


@pytest.fixture
def configured(tmp_path, monkeypatch):
    settings = Settings(environment="cloud", demo_mode=False, database_path=tmp_path / "accounts.db")
    monkeypatch.setattr(cli, "settings", settings)
    monkeypatch.setattr(db, "settings", settings)
    return settings.database_path


def setup_admin(path):
    db.init_database(path)
    return db.create_admin("owner", CURRENT, path=path)


def prompts(monkeypatch, values):
    passwords = iter(values)
    monkeypatch.setattr("builtins.input", lambda prompt: "owner")
    monkeypatch.setattr(cli.getpass, "getpass", lambda prompt: next(passwords))


def test_hidden_rotation_changes_existing_admin_without_exposing_secrets(configured, monkeypatch, capsys):
    admin = setup_admin(configured)
    token, _ = db.create_session(admin["id"], configured)
    prompts(monkeypatch, [CURRENT, NEW, NEW])
    assert cli.main(["change-admin-password"]) == 0
    stored = db.get_user("owner", configured)
    assert verify_password(NEW, stored["password_hash"])
    assert not verify_password(CURRENT, stored["password_hash"])
    assert db.get_session_user(token, configured) == (None, None)
    assert len(db.list_users(configured)) == 1
    output = capsys.readouterr()
    assert "1 sessions ended" in output.out
    assert all(secret not in output.out + output.err for secret in (CURRENT, NEW, stored["password_hash"]))


@pytest.mark.parametrize("values", [["wrong-current-password", NEW, NEW],
                                    [CURRENT, NEW, NEW + "-mismatch"],
                                    [CURRENT, "short", "short"], [CURRENT, CURRENT, CURRENT]])
def test_failed_rotation_leaves_hash_sessions_and_audit_unchanged(configured, monkeypatch, values, capsys):
    admin = setup_admin(configured)
    token, _ = db.create_session(admin["id"], configured)
    before = db.get_user("owner", configured)["password_hash"]
    events = db.list_audit_events(path=configured)
    prompts(monkeypatch, values)
    assert cli.main(["change-admin-password"]) == 1
    assert db.get_user("owner", configured)["password_hash"] == before
    assert db.get_session_user(token, configured)[0]["id"] == admin["id"]
    assert db.list_audit_events(path=configured) == events
    output = capsys.readouterr()
    assert all(secret not in output.out + output.err for secret in (*values, before))


@pytest.mark.parametrize("interrupt", [EOFError, KeyboardInterrupt])
def test_cancelled_rotation_preserves_credential(configured, monkeypatch, interrupt):
    setup_admin(configured)
    before = db.get_user("owner", configured)["password_hash"]
    monkeypatch.setattr("builtins.input", lambda prompt: "owner")

    def cancel(prompt):
        raise interrupt()

    monkeypatch.setattr(cli.getpass, "getpass", cancel)
    assert cli.main(["change-admin-password"]) == 130
    assert db.get_user("owner", configured)["password_hash"] == before


def test_rotation_refuses_echoed_stdin_fallback(configured, monkeypatch):
    setup_admin(configured)
    before = db.get_user("owner", configured)["password_hash"]
    monkeypatch.setattr("builtins.input", lambda prompt: "owner")

    def cannot_hide(prompt):
        warnings.warn("Cannot control echo on the terminal.", cli.getpass.GetPassWarning)
        pytest.fail("Echoed password reading must not continue")

    monkeypatch.setattr(cli.getpass, "getpass", cannot_hide)
    assert cli.main(["change-admin-password"]) == 1
    assert db.get_user("owner", configured)["password_hash"] == before


def test_missing_database_rotation_does_not_initialize_or_prompt(configured, monkeypatch):
    def unexpected(*args, **kwargs):
        pytest.fail("Missing database must not prompt, initialize or seed")

    monkeypatch.setattr("builtins.input", unexpected)
    monkeypatch.setattr(cli.getpass, "getpass", unexpected)
    monkeypatch.setattr(db, "init_database", unexpected)
    assert cli.main(["change-admin-password"]) == 1
    assert not configured.exists()


def test_rotation_parser_accepts_no_secret_arguments(configured, capsys):
    accidental_secret = "argument-fixture-never-echo-this-secret"
    with pytest.raises(SystemExit) as result:
        cli.main(["change-admin-password", "--password", accidental_secret])
    assert result.value.code == 2
    assert not configured.exists()
    output = capsys.readouterr()
    assert accidental_secret not in output.out + output.err
