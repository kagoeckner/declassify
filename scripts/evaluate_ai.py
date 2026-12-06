#!/usr/bin/env python3
"""Evaluate the configured private model on fixed synthetic cases; never launch it."""

from __future__ import annotations

import argparse
import json
import os
import sys
import uuid
from datetime import UTC, datetime
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

from app.evaluation import run_evaluation


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, help="New JSON report path; existing files are never overwritten")
    args = parser.parse_args(argv)
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    output = args.output or PROJECT_ROOT / ".local" / "evaluation" / f"evaluation-{stamp}-{uuid.uuid4().hex[:8]}.json"
    if output.exists():
        parser.error("The output file already exists; choose a new path")
    try:
        report = run_evaluation()
        output.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        descriptor = os.open(output, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            json.dump(report, handle, indent=2, ensure_ascii=False, allow_nan=False)
            handle.write("\n")
    except (OSError, ValueError):
        print("Evaluation could not run or save its report; check the cases and output path.", file=sys.stderr)
        return 2
    print(f"Evaluation {report['status']}: {report['executed_cases']}/{len(report['cases'])} cases scored. Report: {output}")
    if report["status"] == "blocked":
        return 2
    return 0 if report["all_cases_passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
