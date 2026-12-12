from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from threading import Barrier

import pytest

from app import db
from app.security import verify_password


PASSWORD = "a unique test password 2026"


@pytest.fixture
def account_database(tmp_path):
    path = tmp_path / "accounts.db"
    db.init_database(path)
    return path


def test_concurrent_admin_bootstrap_creates_exactly_one_account(account_database):
    ready = Barrier(2)

    def bootstrap(username):
        ready.wait(timeout=10)
        try:
            return db.create_admin(username, PASSWORD, path=account_database)
        except ValueError as error:
            return error

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(bootstrap, ("first-admin", "second-admin")))
    assert sum(isinstance(result, dict) for result in results) == 1
    assert sum(isinstance(result, ValueError) for result in results) == 1
    assert len(db.list_users(account_database)) == 1
    assert db.admin_exists(account_database)
    assert db.verify_audit_chain(account_database) == {
        "valid": True,
        "events": 1,
        "head": db.list_audit_events(path=account_database)[0]["event_hash"],
    }


def test_inactive_admin_still_closes_bootstrap(account_database):
    admin = db.create_admin("owner", PASSWORD, path=account_database)
    with db.connection(account_database) as conn:
        conn.execute("UPDATE users SET active = 0 WHERE id = ?", (admin["id"],))
    assert db.admin_exists(account_database)
    with pytest.raises(ValueError, match="bootstrap is closed"):
        db.create_admin("replacement", PASSWORD, path=account_database)
    assert len(db.list_users(account_database)) == 1


@pytest.mark.parametrize("username,password,display_name", [
    ("bad user", PASSWORD, None),
    ("éclair", PASSWORD, None),
    ("_leading", PASSWORD, None),
    ("x" * 65, PASSWORD, None),
    ("valid", "short", None),
    ("valid", "x" * 257, None),
    ("valid", " " * 12, None),
    ("valid", PASSWORD, "\n\t"),
    ("valid", PASSWORD, "name\x00suffix"),
    ("valid", PASSWORD, "x" * 121),
])
def test_account_validation_does_not_partially_bootstrap(account_database, username, password, display_name):
    with pytest.raises(ValueError):
        db.create_admin(username, password, display_name, path=account_database)
    assert not db.admin_exists(account_database)
    assert db.list_users(account_database) == []
    assert db.list_audit_events(path=account_database) == []


def test_regular_creation_is_hashless_and_reserves_duplicate_names(account_database):
    admin = db.create_admin("owner", PASSWORD, "  Project Owner  ", path=account_database)
    analyst = db.create_regular_user(admin["id"], "Analyst.One", PASSWORD, path=account_database)
    assert admin["display_name"] == "Project Owner"
    assert analyst["role"] == "analyst"
    assert analyst["active"] == 1
    assert analyst["display_name"] == "Analyst.One"
    assert all("password_hash" not in account for account in (admin, analyst, *db.list_users(account_database)))
    assert verify_password(PASSWORD, db.get_user("Analyst.One", account_database)["password_hash"])
    with pytest.raises(ValueError, match="already exists"):
        db.create_regular_user(admin["id"], "analyst.one", PASSWORD, path=account_database)
    assert len(db.list_users(account_database)) == 2
    assert db.verify_audit_chain(account_database)["events"] == 2


def test_nonadmin_and_inactive_admin_cannot_manage_accounts(account_database):
    admin = db.create_admin("owner", PASSWORD, path=account_database)
    analyst = db.create_regular_user(admin["id"], "analyst-one", PASSWORD, path=account_database)
    for actor_id in (analyst["id"], 99999):
        with pytest.raises(PermissionError):
            db.create_regular_user(actor_id, "intruder", PASSWORD, path=account_database)
        with pytest.raises(PermissionError):
            db.deactivate_regular_user(actor_id, analyst["id"], path=account_database)
    with db.connection(account_database) as conn:
        conn.execute("UPDATE users SET active = 0 WHERE id = ?", (admin["id"],))
    with pytest.raises(PermissionError):
        db.create_regular_user(admin["id"], "intruder", PASSWORD, path=account_database)
    with pytest.raises(PermissionError):
        db.deactivate_regular_user(admin["id"], analyst["id"], path=account_database)
    assert db.get_user("analyst-one", account_database)
    assert db.get_user("intruder", account_database) is None
    assert db.verify_audit_chain(account_database)["events"] == 2


def test_account_deletion_forbids_admin_and_legacy_supervisor(account_database):
    admin = db.create_admin("owner", PASSWORD, path=account_database)
    supervisor = db.create_regular_user(admin["id"], "legacy-supervisor", PASSWORD, path=account_database)
    with db.connection(account_database) as conn:
        conn.execute("UPDATE users SET role = 'supervisor' WHERE id = ?", (supervisor["id"],))
    for user_id in (admin["id"], supervisor["id"]):
        with pytest.raises(PermissionError, match="Only regular accounts"):
            db.deactivate_regular_user(admin["id"], user_id, path=account_database)
    with pytest.raises(PermissionError):
        db.create_regular_user(supervisor["id"], "intruder", PASSWORD, path=account_database)
    with pytest.raises(LookupError):
        db.deactivate_regular_user(admin["id"], 99999, path=account_database)
    assert db.get_user("owner", account_database)
    assert db.get_user("legacy-supervisor", account_database)


def test_deletion_revokes_sessions_and_preserves_history_after_reopen(account_database):
    admin = db.create_admin("owner", PASSWORD, path=account_database)
    analyst = db.create_regular_user(admin["id"], "analyst-one", PASSWORD, path=account_database)
    first_token, _ = db.create_session(analyst["id"], account_database)
    second_token, _ = db.create_session(analyst["id"], account_database)
    admin_token, _ = db.create_session(admin["id"], account_database)
    assert db.get_session_user(first_token, account_database)[0]["id"] == analyst["id"]
    db.insert_document({"id": "HISTORY", "body": "Synthetic account history."}, path=account_database)
    db.save_assessment("HISTORY", analyst, "human_review", "Keep attribution.", path=account_database)
    db.deactivate_regular_user(admin["id"], analyst["id"], path=account_database)

    # Reopening through initialization and fresh connections must not restore access.
    db.init_database(account_database)
    assert db.get_user("analyst-one", account_database) is None
    assert db.get_session_user(first_token, account_database) == (None, None)
    assert db.get_session_user(second_token, account_database) == (None, None)
    assert db.get_session_user(admin_token, account_database)[0]["id"] == admin["id"]
    with pytest.raises(PermissionError):
        db.create_session(analyst["id"], account_database)
    with pytest.raises(ValueError, match="already exists"):
        db.create_regular_user(admin["id"], "ANALYST-ONE", PASSWORD, path=account_database)
    with db.connection(account_database) as conn:
        tombstone = dict(conn.execute("SELECT * FROM users WHERE id = ?", (analyst["id"],)).fetchone())
        assert tombstone["active"] == 0
        assert tombstone["password_hash"] == ""
        assert conn.execute("SELECT COUNT(*) FROM sessions WHERE user_id = ?", (analyst["id"],)).fetchone()[0] == 0
    assert db.get_document("HISTORY", account_database)["assigned_to"] == analyst["id"]
    assert db.get_assessment("HISTORY", analyst["id"], account_database)["rationale"] == "Keep attribution."
    event = db.list_audit_events(path=account_database)[0]
    assert event["event_type"] == "USER_DEACTIVATED"
    assert event["details"]["sessions_revoked"] == 2
    assert db.verify_audit_chain(account_database)["valid"]


def test_session_creation_rejects_missing_user(account_database):
    with pytest.raises(PermissionError):
        db.create_session(99999, account_database)


@pytest.mark.parametrize("environment,demo_mode", [("cloud", False), ("production", True), ("cloud", True), ("demo", False)])
def test_known_demo_users_are_never_seeded_outside_explicit_demo(account_database, monkeypatch, environment, demo_mode):
    monkeypatch.setattr(db, "settings", replace(db.settings, environment=environment, demo_mode=demo_mode))
    db.seed_demo_users(account_database)
    assert db.list_users(account_database) == []


def test_cloud_mode_seeds_bundled_documents_without_demo_users(account_database, monkeypatch, tmp_path):
    fixtures = tmp_path / "data" / "demo_documents"
    fixtures.mkdir(parents=True)
    (fixtures / "synthetic.json").write_text(
        '{"id":"CLOUD-SYNTHETIC","body":"Bundled synthetic fixture."}', encoding="utf-8"
    )
    monkeypatch.setattr(db, "PROJECT_ROOT", tmp_path)
    monkeypatch.setattr(db, "settings", replace(db.settings, environment="cloud", demo_mode=False))
    db.seed_demo_users(account_database)
    assert db.seed_demo_documents(account_database) == 1
    assert db.seed_demo_documents(account_database) == 0
    assert db.get_document("CLOUD-SYNTHETIC", account_database)["source_type"] == "synthetic"
    assert db.list_users(account_database) == []


def test_cloud_database_accepts_fresh_accounts_but_rejects_retained_demo_credentials(account_database, monkeypatch):
    db.require_cloud_database(account_database)
    admin = db.create_admin("private-owner", PASSWORD, path=account_database)
    db.require_cloud_database(account_database)
    monkeypatch.setattr(db, "settings", replace(db.settings, environment="demo", demo_mode=True))
    db.seed_demo_users(account_database)
    monkeypatch.setattr(db, "settings", replace(db.settings, environment="cloud", demo_mode=False))
    with pytest.raises(ValueError, match="Cloud mode requires a fresh database"):
        db.require_cloud_database(account_database)
    assert db.get_user("private-owner", account_database)["id"] == admin["id"]
    assert db.get_user("admin", account_database)
    assert db.verify_audit_chain(account_database)["valid"]
