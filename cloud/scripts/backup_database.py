#!/usr/bin/env python3
"""Private SQLite backups/restores and independently retained audit checkpoints.

Stop the application before restore reconciliation and keep the authority closed
through cutover. Checkpoints gain trust from separate custody, not signatures.
This tool never overwrites a database or an existing checkpoint.
"""

from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from pathlib import Path


sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app import backup
from app.storage import StorageError


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    snapshot = commands.add_parser("backup", help="Create a new consistent private snapshot and checksum manifest")
    snapshot.add_argument("--database", required=True, type=Path)
    snapshot.add_argument("--output", required=True, type=Path)
    restore = commands.add_parser("restore", help="Restore into a new path using CURRENT account/revocation authority")
    restore.add_argument("--backup", required=True, type=Path)
    restore.add_argument("--authority-database", required=True, type=Path)
    restore.add_argument("--authority-checkpoint", type=Path)
    restore.add_argument("--output", required=True, type=Path)
    export = commands.add_parser("checkpoint-export", help="Export a NEW audit anchor for separately controlled custody")
    export.add_argument("--database", required=True, type=Path)
    export.add_argument("--output", required=True, type=Path)
    verify = commands.add_parser("checkpoint-verify", help="Read-only verification against an explicitly trusted external anchor")
    verify.add_argument("--database", required=True, type=Path)
    verify.add_argument("--checkpoint", required=True, type=Path)
    args = parser.parse_args(argv)
    try:
        if args.command == "backup":
            result = backup.create_backup(args.database, args.output)
        elif args.command == "restore":
            result = backup.restore_backup(args.backup, args.output, authority_database=args.authority_database, authority_checkpoint=args.authority_checkpoint)
        elif args.command == "checkpoint-export":
            result = backup.export_audit_checkpoint(args.database, args.output)
        else:
            result = backup.verify_audit_checkpoint(args.database, args.checkpoint)
    except (backup.BackupError, StorageError, OSError, sqlite3.Error, ValueError):
        print("Operation refused: check private paths, database integrity, current account authority and trusted checkpoint. No live database was overwritten.", file=sys.stderr)
        return 2
    print(json.dumps(result, indent=2))
    return 1 if args.command == "checkpoint-verify" and not result["matches"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
