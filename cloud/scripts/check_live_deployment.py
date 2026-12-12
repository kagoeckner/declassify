#!/usr/bin/env python3
"""Exercise the real HTTPS application in two phases around an operator restart.

This is an operator acceptance check, not a model double or an application test.
It creates uniquely named regular accounts and an answer on the selected training
document, then tombstones those accounts after the restart checks. It does not create
the administrator, start/restart services, change AWS resources or download models.

Credentials JSON: {"username": "...", "password": "..."}, owned mode 0400/0600.
Use --phase before-restart first, restart the actual app with its DB mount intact,
then use --phase after-restart with the same private state path. The state contains
temporary passwords, never cookies; keep it outside source/evidence repositories.
An operator must separately retain proof that the process actually restarted.
"""

from __future__ import annotations

import argparse
from contextlib import ExitStack
from datetime import UTC, datetime
import hashlib
import html
import json
import os
from pathlib import Path
import re
import secrets
import stat
import sys
import time
from typing import Any
from urllib.parse import urlsplit

import requests


DOCUMENT_ID = "IC-TRN-20261212-001"
EXCERPT = "six transport sorties"
QUESTION = "How many transport sorties are stated?"
CSRF = re.compile(r'name="csrf_token"\s+value="([^"]+)"')
ANSWER_LOCATION = re.compile(r"/answers/([1-9][0-9]*)\Z")


class CheckFailure(Exception):
    """An intentionally bounded, nonsecret failure code."""


def require(condition: bool, code: str) -> None:
    if not condition:
        raise CheckFailure(code)


def utc_now() -> str:
    return datetime.now(UTC).isoformat()


def origin_value(value: str) -> str:
    parsed = urlsplit(value)
    require(
        parsed.scheme == "https" and bool(parsed.hostname)
        and parsed.username is None and parsed.password is None
        and parsed.path in {"", "/"} and not parsed.query and not parsed.fragment,
        "origin_must_be_https_authority_only",
    )
    try:
        parsed.port
    except ValueError:
        raise CheckFailure("invalid_origin_port") from None
    return value.rstrip("/")


def read_private_json(path: Path) -> dict[str, Any]:
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    with os.fdopen(fd) as handle:
        info = os.fstat(handle.fileno())
        require(stat.S_ISREG(info.st_mode), "private_input_must_be_regular_file")
        require(info.st_uid == os.geteuid(), "private_input_must_be_owned_by_operator")
        require(stat.S_IMODE(info.st_mode) in {0o400, 0o600}, "private_input_requires_mode0400_or0600")
        value = json.load(handle)
    require(isinstance(value, dict), "private_input_requires_json_object")
    return value


def write_json_exclusive(path: Path, value: dict[str, Any]) -> None:
    """Never overwrite a credential, prior run or evidence destination."""
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "w") as handle:
        json.dump(value, handle, indent=2, ensure_ascii=False)
        handle.write("\n")
        handle.flush()
        os.fsync(handle.fileno())


def save_private_state(path: Path, value: dict[str, Any]) -> None:
    """Atomic state advancement; the run-specific temporary file is exclusive."""
    temporary = path.with_name(path.name + "." + secrets.token_hex(6) + ".tmp")
    write_json_exclusive(temporary, value)
    try:
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def credentials(value: dict[str, Any]) -> dict[str, str]:
    require(set(value) == {"username", "password"}, "credentials_require_username_and_password_only")
    require(isinstance(value["username"], str) and bool(value["username"]), "invalid_username")
    require(isinstance(value["password"], str) and 12 <= len(value["password"]) <= 256, "invalid_password_length")
    return value


def csrf(response: requests.Response) -> str:
    require(response.status_code == 200, "csrf_page_not_successful")
    found = CSRF.search(response.text)
    require(found is not None, "csrf_token_missing")
    return html.unescape(found.group(1))  # type: ignore[union-attr]


def expect_redirect(response: requests.Response, location: str, code: str) -> None:
    require(response.status_code == 303 and response.headers.get("Location") == location, code)


def account_rows(page: requests.Response) -> dict[str, int | None]:
    require(page.status_code == 200, "admin_account_list_unavailable")
    result: dict[str, int | None] = {}
    for row in re.findall(r"<tr\b[^>]*>.*?</tr>", page.text, re.S):
        name = re.search(r"<td>\s*<strong>(.*?)</strong>", row, re.S)
        if name is None:
            continue
        revoke = re.search(r'href="/admin/users/([1-9][0-9]*)/revoke(?:\?[^"<>]*)?"', row)
        if revoke:
            cells = re.findall(r"<td\b[^>]*>(.*?)</td>", row, re.S)
            require(len(cells) >= 3, "active_regular_account_columns_missing")
            role, status = (html.unescape(re.sub(r"<[^>]*>", "", cell)).strip() for cell in cells[1:3])
            require(role == "Regular user" and status == "Active", "revocable_account_role_or_status_mismatch")
        result[html.unescape(name.group(1))] = int(revoke.group(1)) if revoke else None
    return result


def answer_snapshot(page: requests.Response) -> dict[str, Any]:
    require(page.status_code == 200, "answer_page_unavailable")
    texts = re.findall(r'<pre class="rationale-text">(.*?)</pre>', page.text, re.S)
    require(len(texts) >= 2, "answer_or_source_missing")
    answer, source = (html.unescape(part) for part in texts[:2])
    require(source == EXCERPT, "persisted_source_excerpt_mismatch")
    model = re.search(r"<p>Model: (.*?)</p>", page.text)
    revision = re.search(r"<p>Model revision: (.*?)</p>", page.text)
    timing = re.search(r"Response time: ([0-9]+\.[0-9]+) seconds", page.text)
    require(bool(model and revision and timing), "displayed_model_metadata_missing")
    return {
        "output": answer,
        "output_sha256": hashlib.sha256(answer.encode()).hexdigest(),
        "model": html.unescape(model.group(1)),  # type: ignore[union-attr]
        "model_revision": html.unescape(revision.group(1)),  # type: ignore[union-attr]
        "displayed_full_response_seconds_rounded": float(timing.group(1)),  # type: ignore[union-attr]
        "contains_expected_fact": bool(re.search(r"\b(?:six|6)\b", answer, re.I)),
        "quality_check_scope": "Substring check only; analyst source review remains required",
    }


class LiveSession:
    def __init__(self, origin: str, ca_file: Path):
        self.origin = origin
        self.session = requests.Session()
        self.session.trust_env = False
        self.session.verify = str(ca_file)

    def __enter__(self) -> LiveSession:
        return self

    def __exit__(self, *_: Any) -> None:
        self.session.close()

    def get(self, path: str) -> requests.Response:
        return self.session.get(self.origin + path, timeout=(10, 120), allow_redirects=False)

    def post(self, path: str, data: dict[str, Any]) -> requests.Response:
        return self.session.post(self.origin + path, data=data, timeout=(10, 120), allow_redirects=False)

    def login(self, account: dict[str, str], *, expected: int = 303) -> requests.Response:
        login_page = self.get("/login")
        response = self.post("/login", {**account, "csrf_token": csrf(login_page)})
        require(response.status_code == expected, "login_outcome_unexpected")
        if expected == 303:
            expect_redirect(response, "/", "login_redirect_unexpected")
            cookie_headers = response.raw.headers.getlist("Set-Cookie")
            session_cookie = next((line for line in cookie_headers if line.startswith("aegis_session=")), "")
            require(all(part in session_cookie.lower() for part in ("secure", "httponly", "samesite=strict")), "session_cookie_attributes_missing")
        return response


def step(report: dict[str, Any], name: str, **details: Any) -> None:
    report["checks"].append({"name": name, "passed": True, **details})


def create_regular(admin: LiveSession, account: dict[str, str]) -> int:
    accounts_page = admin.get("/admin/users")
    require(account["username"] not in account_rows(accounts_page), "acceptance_username_already_exists")
    created = admin.post("/admin/users", {**account, "display_name": "Deployment acceptance user", "csrf_token": csrf(accounts_page)})
    require(created.status_code == 303, "admin_create_user_failed")
    created_id = account_rows(admin.get("/admin/users")).get(account["username"])
    require(isinstance(created_id, int), "created_regular_account_not_active")
    expect_redirect(created, f"/admin/users?completed=created&account={created_id}#account-roster-title", "admin_create_user_failed")
    return created_id  # type: ignore[return-value]


def revoke_regular(admin: LiveSession, account_id: int, username: str) -> None:
    """Follow the current confirmation workflow and verify the target identity."""
    require(account_rows(admin.get("/admin/users")).get(username) == account_id, "revocation_target_not_active_regular")
    confirmation = admin.get(f"/admin/users/{account_id}/revoke")
    require(confirmation.status_code == 200, "account_revocation_review_unavailable")
    require(f"<h1>Revoke access for {username}?</h1>" in html.unescape(confirmation.text), "account_revocation_identity_mismatch")
    require(f'action="/admin/users/{account_id}/delete"' in confirmation.text, "account_revocation_form_target_mismatch")
    expect_redirect(admin.post(f"/admin/users/{account_id}/delete", {"csrf_token": csrf(confirmation)}),
                    f"/admin/users?completed=deleted&account={account_id}#account-roster-title", "admin_delete_regular_failed")


def before_restart(args: argparse.Namespace, admin_account: dict[str, str], report: dict[str, Any]) -> None:
    require(not args.state.exists(), "state_already_exists_do_not_repeat_initial_phase")
    suffix = datetime.now(UTC).strftime("%m%d%H%M%S") + secrets.token_hex(3)
    state: dict[str, Any] = {
        "schema_version": 1, "origin": args.origin, "created_at": utc_now(),
        "phase": "started", "document_id": DOCUMENT_ID,
        "regular": {"username": "verify-u-" + suffix, "password": secrets.token_urlsafe(24)},
        "forbidden": {"username": "verify-denied-" + suffix, "password": secrets.token_urlsafe(24)},
        "cross_owner": bool(args.cross_owner),
    }
    if args.cross_owner:
        state["other"] = {"username": "verify-v-" + suffix, "password": secrets.token_urlsafe(24)}
    write_json_exclusive(args.state, state)
    with ExitStack() as stack:
        admin = stack.enter_context(LiveSession(args.origin, args.ca_file))
        user = stack.enter_context(LiveSession(args.origin, args.ca_file))
        health = admin.get("/healthz")
        require(health.status_code == 200 and health.json().get("audit_chain_valid") is True, "application_health_or_audit_degraded")
        require("max-age=" in health.headers.get("Strict-Transport-Security", "").lower(), "hsts_header_missing")
        step(report, "https_and_audit_health")
        admin.login(admin_account)
        state["regular_id"] = create_regular(admin, state["regular"])
        if args.cross_owner:
            state["other_id"] = create_regular(admin, state["other"])
        save_private_state(args.state, state)
        step(report, "admin_created_regular_account", regular_user_id=state["regular_id"])
        user.login(state["regular"])
        queue = user.get("/")
        expect_redirect(user.post(f"/documents/{DOCUMENT_ID}/claim", {
            "csrf_token": csrf(queue), "intent": "start", "view": "available",
        }), f"/documents/{DOCUMENT_ID}?view=available", "regular_case_claim_failed")
        step(report, "separate_regular_login_and_case_claim")
        ask = user.get(f"/documents/{DOCUMENT_ID}/ask")
        require(EXCERPT in html.unescape(ask.text), "selected_excerpt_not_in_served_record")
        started = time.perf_counter()
        generated = user.post(f"/documents/{DOCUMENT_ID}/ask", {"csrf_token": csrf(ask), "excerpt": EXCERPT, "question": QUESTION, "mode": "factual"})
        report["generation_http_round_trip_seconds"] = time.perf_counter() - started
        location = generated.headers.get("Location", "")
        match = ANSWER_LOCATION.fullmatch(location)
        require(generated.status_code == 303 and match is not None, "real_model_generation_failed")
        state["answer_id"] = int(match.group(1))  # type: ignore[union-attr]
        state["answer_url"] = location
        preview = user.get(location)
        state["answer"] = answer_snapshot(preview)
        report["answer"] = state["answer"]
        report["answer_id"] = state["answer_id"]
        step(report, "real_authenticated_model_answer", answer_id=state["answer_id"])
        expect_redirect(user.post(location + "/save", {"csrf_token": csrf(preview)}), location, "explicit_save_failed")
        saved = user.get(location)
        require("<h1>Saved answer</h1>" in saved.text, "save_confirmation_missing")
        listing = user.get("/answers")
        require(listing.status_code == 200 and f'href="{location}"' in listing.text, "answer_missing_from_owned_saved_list")
        step(report, "explicit_save_and_owned_list")
        token = csrf(saved)
        expect_redirect(user.post("/logout", {"csrf_token": token}), "/login", "logout_failed")
        expect_redirect(user.get(location), "/login", "logged_out_answer_access_not_denied")
        expect_redirect(user.post(f"/documents/{DOCUMENT_ID}/ask", {"csrf_token": token, "excerpt": EXCERPT, "question": QUESTION}), "/login", "logged_out_generation_not_denied")
        step(report, "logout_denies_saved_answer_and_new_generation")
        # Close admin as well; each accepted session is later reauthenticated.
        accounts_page = admin.get("/admin/users")
        expect_redirect(admin.post("/logout", {"csrf_token": csrf(accounts_page)}), "/login", "admin_logout_failed")
    state["phase"] = "awaiting_operator_restart"
    state["before_restart_finished_at"] = utc_now()
    save_private_state(args.state, state)
    report["operator_action_required"] = "Restart the actual app process/container with the same database mount; then run after-restart"
    report["status"] = "before_restart_passed"


def after_restart(args: argparse.Namespace, admin_account: dict[str, str], report: dict[str, Any]) -> None:
    state = read_private_json(args.state)
    require(state.get("schema_version") == 1 and state.get("origin") == args.origin, "state_schema_or_origin_mismatch")
    require(state.get("phase") == "awaiting_operator_restart", "state_not_awaiting_restart")
    report["restart_proof_scope"] = "Fresh HTTPS sessions and persisted answer verified; operator separately supplies actual process restart evidence"
    answer_url = state["answer_url"]
    require(ANSWER_LOCATION.fullmatch(answer_url) is not None, "state_answer_path_invalid")
    with ExitStack() as stack:
        admin = stack.enter_context(LiveSession(args.origin, args.ca_file))
        user = stack.enter_context(LiveSession(args.origin, args.ca_file))
        fresh = stack.enter_context(LiveSession(args.origin, args.ca_file))
        admin.login(admin_account)
        user.login(credentials(state["regular"]))
        restored = user.get(answer_url)
        snapshot = answer_snapshot(restored)
        require(snapshot["output_sha256"] == state["answer"]["output_sha256"], "retrieved_answer_changed")
        require("<h1>Saved answer</h1>" in restored.text, "retrieved_answer_not_saved")
        require(f'href="{answer_url}"' in user.get("/answers").text, "retrieved_owned_list_missing_answer")
        report["answer"] = snapshot
        report["answer_id"] = state["answer_id"]
        step(report, "fresh_login_retrieves_identical_saved_answer_after_operator_restart")
        accounts_before = account_rows(admin.get("/admin/users"))
        require(state["forbidden"]["username"] not in accounts_before, "forbidden_username_already_exists")
        denied = user.post("/admin/users", {**state["forbidden"], "csrf_token": csrf(restored)})
        require(denied.status_code == 403, "regular_account_creation_not_denied")
        require(user.get("/admin/users").status_code == 403, "regular_accounts_page_not_denied")
        accounts_after = account_rows(admin.get("/admin/users"))
        require(accounts_before == accounts_after, "denied_attempt_changed_account_list")
        fresh.login(state["forbidden"], expected=401)
        step(report, "regular_account_creation_denied_and_no_account_created", denied_status=denied.status_code)
        require(admin.get(answer_url).status_code == 404, "admin_read_other_owner_answer_not_denied")
        step(report, "administrator_cannot_read_regular_owned_answer", denied_status=404)
        if state.get("cross_owner"):
            other = stack.enter_context(LiveSession(args.origin, args.ca_file))
            other.login(credentials(state["other"]))
            require(other.get(answer_url).status_code == 404, "cross_owner_answer_not_denied")
            other_queue = other.get("/")
            require(other.post(answer_url + "/save", {"csrf_token": csrf(other_queue)}).status_code == 404, "cross_owner_save_not_denied")
            require(f'href="{answer_url}"' not in other.get("/answers").text, "cross_owner_saved_list_leak")
            step(report, "second_regular_user_cannot_read_save_or_list_owned_answer", denied_status=404)
        # The regular session remains open through the administrator deletion.
        require(user.get(answer_url).status_code == 200, "regular_session_not_open_before_deletion")
        revoke_regular(admin, state["regular_id"], state["regular"]["username"])
        expect_redirect(user.get(answer_url), "/login", "deleted_open_session_retained_answer_access")
        expect_redirect(user.get("/answers"), "/login", "deleted_open_session_retained_list_access")
        fresh.login(state["regular"], expected=401)
        deleted_rows = account_rows(admin.get("/admin/users"))
        require(state["regular"]["username"] in deleted_rows and deleted_rows[state["regular"]["username"]] is None, "deleted_account_not_tombstoned")
        step(report, "admin_deletion_revokes_open_session_and_fresh_credentials")
        if state.get("cross_owner"):
            revoke_regular(admin, state["other_id"], state["other"]["username"])
            expect_redirect(other.get("/answers"), "/login", "deleted_other_session_not_revoked")
            step(report, "supplemental_regular_account_tombstoned")
        health = admin.get("/healthz")
        require(health.status_code == 200 and health.json().get("audit_chain_valid") is True, "post_acceptance_audit_degraded")
        step(report, "post_acceptance_audit_chain_valid")
        expect_redirect(admin.post("/logout", {"csrf_token": csrf(admin.get("/admin/users"))}), "/login", "final_admin_logout_failed")
    state["phase"] = "completed"
    state["completed_at"] = utc_now()
    save_private_state(args.state, state)
    report["status"] = "after_restart_passed"
    report["answer_quality_substring_passed"] = snapshot["contains_expected_fact"]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--phase", required=True, choices=("before-restart", "after-restart"))
    parser.add_argument("--origin", required=True)
    parser.add_argument("--ca-file", required=True, type=Path)
    parser.add_argument("--credentials", required=True, type=Path)
    parser.add_argument("--state", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--cross-owner", action="store_true", help="Create/test/tombstone a second regular account")
    args = parser.parse_args(argv)
    report: dict[str, Any] = {"schema_version": 1, "phase": args.phase, "started_at": utc_now(), "checks": [], "status": "failed"}
    exit_code = 1
    try:
        args.origin = origin_value(args.origin)
        report["origin"] = args.origin
        require(args.ca_file.is_file(), "ca_file_missing")
        require(not args.output.exists(), "output_already_exists")
        require(args.output.absolute() not in {args.state.absolute(), args.credentials.absolute(), args.ca_file.absolute()}, "output_overlaps_private_input")
        require(args.state.absolute() not in {args.credentials.absolute(), args.ca_file.absolute()}, "state_overlaps_input")
        admin_account = credentials(read_private_json(args.credentials))
        if args.phase == "before-restart":
            before_restart(args, admin_account, report)
        else:
            after_restart(args, admin_account, report)
        exit_code = 0
    except CheckFailure as exc:
        report["failure_code"] = str(exc)
    except (requests.RequestException, OSError, ValueError, KeyError, TypeError) as exc:
        # Raw exception text/tracebacks can contain upstream bodies or private
        # filesystem details; retain only the exception class here.
        report["failure_code"] = "operator_or_transport_error"
        report["exception_type"] = type(exc).__name__
    report["finished_at"] = utc_now()
    try:
        write_json_exclusive(args.output, report)
    except OSError:
        print("Acceptance report could not be written to a new destination.", file=sys.stderr)
        return 1
    print(json.dumps({"status": report["status"], "passed_checks": len(report["checks"]), "failure_code": report.get("failure_code")}))
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
