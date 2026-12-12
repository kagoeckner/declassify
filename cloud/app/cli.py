"""Hidden-prompt administrator bootstrap and existing-password rotation."""

from __future__ import annotations

import argparse
import getpass
import sqlite3
import sys
import warnings

from . import db, storage
from .settings import settings


class _AccountArgumentParser(argparse.ArgumentParser):
    def error(self, message: str) -> None:
        # Do not repeat accidental password arguments in terminal/log output.
        self.print_usage(sys.stderr)
        self.exit(2, "Invalid administrator command or argument. Passwords use hidden prompts only.\n")


def main(argv: list[str] | None = None) -> int:
    parser = _AccountArgumentParser(description="Declassify administrator account operations")
    parser.add_argument("command", choices=["create-admin", "change-admin-password"])
    args = parser.parse_args(argv)
    rotating = args.command == "change-admin-password"
    try:
        settings.validate()
        if settings.local_demo:
            raise ValueError("Use cloud mode for administrator operations; demo accounts are separate.")
        if rotating:
            storage.prepare_database_path(settings.database_path, create=False)
        else:
            db.init_database()
        db.require_cloud_database()
        if not rotating and db.admin_exists():
            print("An administrator already exists. No account was created.", file=sys.stderr)
            return 1
        username = input("Admin username: ").strip()
        # Refuse getpass's echoed-stdin fallback if the terminal cannot hide input.
        with warnings.catch_warnings():
            warnings.simplefilter("error", getpass.GetPassWarning)
            current_password = getpass.getpass("Current admin password: ") if rotating else None
            password = getpass.getpass("New admin password (12–256 characters): " if rotating else "Admin password (12–256 characters): ")
            confirmation = getpass.getpass("Confirm admin password: ")
        if password != confirmation:
            raise ValueError("Passwords do not match.")
        if rotating:
            result = db.rotate_admin_password(username, current_password, password)
        else:
            db.create_admin(username, password)
    except (ValueError, PermissionError, getpass.GetPassWarning) as exc:
        print(f"Administrator operation failed: {exc}", file=sys.stderr)
        return 1
    except sqlite3.DatabaseError:
        print("Administrator operation failed: cannot initialize or update the database.", file=sys.stderr)
        return 1
    except (EOFError, KeyboardInterrupt):
        print("\nAdministrator operation cancelled.", file=sys.stderr)
        return 130
    if rotating:
        print(f"Administrator password changed. {result['revoked_sessions']} sessions ended. Sign in again.")
    else:
        print("Administrator created. Sign in to manage regular accounts.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
