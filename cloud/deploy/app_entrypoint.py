#!/usr/bin/env python3
"""Verify immutable source before serving or running an operator CLI."""

import os
from pathlib import Path
import runpy
import sys


ROOT = Path(__file__).resolve().parents[1]


def main() -> None:
    os.umask(0o077)
    verifier = runpy.run_path(str(ROOT / "scripts/verify_artifacts.py"))
    verifier["verify"](ROOT, ROOT / "deploy/source-manifest.json", "source")
    os.chdir(ROOT)
    if sys.argv[1:] == ["serve"]:
        command = [sys.executable, "-m", "uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000",
                   "--workers", "1", "--no-access-log", "--proxy-headers", "--forwarded-allow-ips", "172.30.70.3"]
    elif sys.argv[1:]:
        command = [sys.executable, *sys.argv[1:]]
    else:
        raise SystemExit("Select serve or an explicit Python operator command")
    os.execv(sys.executable, command)


if __name__ == "__main__":
    main()
