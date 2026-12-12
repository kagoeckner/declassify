"""Opt-in training reset with reauthentication and a protected pre-reset backup."""

import hashlib
import os
from pathlib import Path
import secrets
import sqlite3
import stat

from fastapi import APIRouter, Form, HTTPException, Request
from fastapi.responses import RedirectResponse

from . import backup, db, storage
from .declassification import review_packet
from .security import verify_password


CONFIRMATION = "RESET DEMO"
# This ordering respects every user/thread/answer/decision foreign key. Cached
# deterministic recommendations and the full source/audit tables are preserved.
CLEAR_TABLES = (
    "supervisor_reviews", "decisions", "assessments", "recommendation_views",
    "recommendation_tracking_baseline", "chat_turns", "generation_attempts",
    "generated_answers", "chat_threads", "workspace_chat_turns", "workspace_chat_threads",
)


class ResetError(ValueError):
    pass


class ResetConflict(ResetError):
    pass


def _admin(conn, token):
    user = db._require_answer_session(conn, token)
    if user["role"] != "admin":
        raise PermissionError("An active administrator is required")
    return conn.execute("SELECT * FROM users WHERE id=? AND active=1 AND role='admin'", (user["id"],)).fetchone()


def _training_state(conn, actor):
    rows = conn.execute("SELECT * FROM documents ORDER BY id").fetchall()
    active, archived, assigned = 0, 0, 0
    for row in rows:
        try:
            document = db._row_dict(row)
        except (TypeError, ValueError):
            raise ResetError("Reset is unavailable because a source record cannot be validated.") from None
        if (row["source_type"] not in {"synthetic", "bundled_text_pdf"}
                or document.get("synthetic") is not True
                or hashlib.sha256(row["body"].encode("utf-8")).hexdigest() != row["content_sha256"]):
            raise ResetError("Reset is unavailable because this database contains nontraining, uploaded or unverified source records.")
        if document.get("archived_training_edition") is True or review_packet(document).get("archived_training_edition") is True:
            archived += 1
        else:
            active += 1
        assigned += row["assigned_to"] is not None
    counts = {table: conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] for table in CLEAR_TABLES}
    counts.update(users_to_remove=conn.execute("SELECT COUNT(*) FROM users WHERE id<>?", (actor["id"],)).fetchone()[0],
                  sessions=conn.execute("SELECT COUNT(*) FROM sessions").fetchone()[0],
                  active_documents=active, archived_documents=archived, assigned_documents=assigned,
                  audit_events_preserved=conn.execute("SELECT COUNT(*) FROM audit_events").fetchone()[0])
    return counts, rows


def preview_demo_reset(session_token, *, enabled=False, path=None):
    if enabled is not True:
        raise ResetError("Demo reset is disabled.")
    database = storage.prepare_database_path(Path(path or db.settings.database_path), create=False)
    with db.connection(database) as conn:
        conn.execute("BEGIN")
        actor = _admin(conn, session_token)
        preserved = {key: actor[key] for key in ("id", "username", "display_name", "role")}
        try:
            counts, _ = _training_state(conn, actor)
            return {"eligible": True, "blocked_reason": None, "preserved_admin": preserved, "counts": counts}
        except ResetError as error:
            return {"eligible": False, "blocked_reason": str(error), "preserved_admin": preserved, "counts": {}}


def _fingerprint(conn):
    digest = hashlib.sha256()
    for statement in conn.iterdump():
        digest.update(statement.encode("utf-8"))
        digest.update(b"\n")
    return digest.hexdigest()


def _create_protected_backup(database):
    root = database.parent / "demo-reset-backups"
    try:
        root.mkdir(mode=0o700)
    except FileExistsError:
        pass
    descriptor = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
    try:
        info = os.fstat(descriptor)
        if info.st_uid != os.geteuid() or stat.S_IMODE(info.st_mode) != 0o700:
            raise ResetError("The protected backup directory is unavailable.")
        identifier = secrets.token_hex(16)
        os.mkdir(identifier, 0o700, dir_fd=descriptor)
    finally:
        os.close(descriptor)
    target = root / identifier / "pre-reset.sqlite"
    manifest = backup.create_backup(database, target)
    for filename in (target, Path(str(target) + ".manifest.json")):
        handle = os.open(filename, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC)
        try:
            os.fsync(handle)
        finally:
            os.close(handle)
    for directory in (target.parent, root, database.parent):
        handle = os.open(directory, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
        try:
            os.fsync(handle)
        finally:
            os.close(handle)
    with backup._read_database(target) as snapshot:
        fingerprint = _fingerprint(snapshot)
    return identifier, manifest, fingerprint


def reset_demo(session_token, current_password, confirmation, *, enabled=False, path=None):
    if enabled is not True:
        raise ResetError("Demo reset is disabled.")
    if confirmation != CONFIRMATION:
        raise ResetError('Type RESET DEMO exactly to confirm the reset.')
    database = storage.prepare_database_path(Path(path or db.settings.database_path), create=False)
    with db.connection(database) as conn:
        conn.execute("BEGIN")
        actor = dict(_admin(conn, session_token))
        _training_state(conn, actor)
    if not verify_password(current_password, actor["password_hash"]):
        raise ResetError("Enter the current administrator password to confirm the reset.")
    # The complete consistent snapshot is durable before any destructive write.
    try:
        identifier, manifest, snapshot_fingerprint = _create_protected_backup(database)
    except Exception:
        raise ResetError("The protected backup could not be completed. No demo work was removed.") from None
    with db.connection(database) as conn:
        conn.execute("BEGIN IMMEDIATE")
        current = _admin(conn, session_token)
        if current["id"] != actor["id"] or current["password_hash"] != actor["password_hash"]:
            raise ResetConflict("Administrator credentials changed. Review the reset and confirm again.")
        if _fingerprint(conn) != snapshot_fingerprint:
            raise ResetConflict("The demo changed while its backup was being created. Review the counts and confirm again.")
        backup._assert_audit_chain(conn)
        counts, documents = _training_state(conn, current)
        for table in CLEAR_TABLES:
            conn.execute(f"DELETE FROM {table}")
        for row in documents:
            document = db._row_dict(row)
            archived = document.get("archived_training_edition") is True or review_packet(document).get("archived_training_edition") is True
            if archived:
                conn.execute("UPDATE documents SET assigned_to=NULL WHERE id=?", (row["id"],))
            else:
                conn.execute("UPDATE documents SET assigned_to=NULL,status='new',updated_at=? WHERE id=?", (db.utc_now(), row["id"]))
        conn.execute("DELETE FROM sessions")
        conn.execute("DELETE FROM users WHERE id<>?", (actor["id"],))
        db._append_audit(conn, actor=actor["username"], event_type="DEMO_RESET", object_type="demo_reset",
            object_id=identifier, details={"counts": counts, "preserved_admin_id": actor["id"],
                "backup_id": identifier, "backup_sha256": manifest["backup_sha256"],
                "pre_reset_audit_checkpoint": manifest["audit_checkpoint"], "all_sessions_revoked": True})
    return {"backup_id": identifier, "backup_sha256": manifest["backup_sha256"], "counts": counts,
            "preserved_admin_id": actor["id"]}


def make_demo_reset_router(*, auth, check_csrf, context, templates, get_settings, login_redirect):
    router = APIRouter()

    def actor(request):
        user, csrf = auth(request)
        if not user:
            return None, None
        if user["role"] != "admin":
            raise HTTPException(status_code=403, detail="Administrator role required")
        if getattr(get_settings(), "enable_demo_reset", False) is not True:
            raise HTTPException(status_code=404, detail="Demo reset is unavailable")
        return user, csrf

    def page(request, user, csrf, *, error=None, confirmation="", status_code=200):
        try:
            preview = preview_demo_reset(request.cookies.get("aegis_session"), enabled=True)
        except PermissionError:
            return login_redirect()
        return templates.TemplateResponse(request=request, name="admin_demo_reset.html",
            context=context(request, user, csrf, reset_preview=preview, error=error, confirmation=confirmation), status_code=status_code)

    @router.get("/admin/demo-reset")
    def reset_page(request: Request):
        user, csrf = actor(request)
        return page(request, user, csrf) if user else login_redirect()

    @router.post("/admin/demo-reset")
    def perform_reset(request: Request, current_password: str = Form(""), confirmation: str = Form(""), csrf_token: str = Form("")):
        user, csrf = actor(request)
        if not user:
            return login_redirect()
        check_csrf(csrf_token, csrf)
        try:
            reset_demo(request.cookies.get("aegis_session"), current_password, confirmation, enabled=getattr(get_settings(), "enable_demo_reset", False))
        except ResetConflict as error:
            return page(request, user, csrf, error=str(error), confirmation=confirmation, status_code=409)
        except ResetError as error:
            return page(request, user, csrf, error=str(error), confirmation=confirmation, status_code=400)
        except PermissionError:
            current, _ = auth(request)
            if current is None:
                return login_redirect()
            raise HTTPException(status_code=403, detail="Administrator role required") from None
        except (sqlite3.DatabaseError, OSError, backup.BackupError):
            return page(request, user, csrf, error="The reset could not be completed. The live transaction was rolled back.", status_code=409)
        response = RedirectResponse("/login?reset=completed", status_code=303)
        response.delete_cookie("aegis_session")
        return response

    return router
