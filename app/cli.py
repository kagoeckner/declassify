"""Prompted, one-time administrator setup: python -m app.cli create-admin."""

from __future__ import annotations

import argparse
import getpass
import sqlite3
import sys
import warnings

from . import db
from .settings import settings


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Declassify account setup")
    parser.add_argument("command", choices=["create-admin"])
    parser.parse_args(argv)
    try:
        settings.validate()
        if settings.local_demo:
            raise ValueError("Use cloud mode for administrator setup; demo accounts are separate.")
        db.init_database()
        db.require_cloud_database()
        if db.admin_exists():
            print("An administrator already exists. No account was created.", file=sys.stderr)
            return 1
        username = input("Admin username: ").strip()
        # Refuse getpass's echoed-stdin fallback if the terminal cannot hide input.
        with warnings.catch_warnings():
            warnings.simplefilter("error", getpass.GetPassWarning)
            password = getpass.getpass("Admin password (12–256 characters): ")
            confirmation = getpass.getpass("Confirm admin password: ")
        if password != confirmation:
            raise ValueError("Passwords do not match.")
        db.create_admin(username, password)
    except (ValueError, getpass.GetPassWarning) as exc:
        print(f"Administrator setup failed: {exc}", file=sys.stderr)
        return 1
    except sqlite3.DatabaseError:
        print("Administrator setup failed: cannot initialize or update the database.", file=sys.stderr)
        return 1
    except (EOFError, KeyboardInterrupt):
        print("\nAdministrator setup cancelled.", file=sys.stderr)
        return 130
    print("Administrator created. Sign in to manage regular accounts.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
