#!/usr/bin/env python3
"""Validate source-bound Sunday acceptance cases offline; real requests require --run-real."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import sys

PROJECT_ROOT = Path(__file__).resolve().parents[1]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, help="New private JSON preparation/result file; never overwritten")
    parser.add_argument("--run-real", action="store_true", help="Explicitly make up to twelve private-model requests; never starts AWS or inference")
    args = parser.parse_args(argv)
    if args.run_real and args.output is None:
        parser.error("--run-real requires a new --output path so the complete evidence can be retained")
    if args.output and (args.output.exists() or args.output.is_symlink()):
        parser.error("The output already exists; choose a new private path")
    # Offline preparation must not read an operator's secret mount or contact a service.
    if not args.run_real:
        os.environ.update(AEGIS_VLLM_BASE_URL="", AEGIS_VLLM_API_KEY="")
        os.environ.pop("AEGIS_VLLM_API_KEY_FILE", None)
    sys.path.insert(0, str(PROJECT_ROOT))
    try:
        from app.acceptance import load_current_dataset, preparation_report, run_current_acceptance
        from app.settings import settings
        from app.storage import create_private_file

        dataset = load_current_dataset()
        report = preparation_report(dataset)
        if args.output:
            path = create_private_file(args.output)
            descriptor = os.open(path, os.O_WRONLY | os.O_NOFOLLOW | os.O_CLOEXEC)
            with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
                def save(value):
                    handle.seek(0); handle.truncate()
                    json.dump(value, handle, indent=2, ensure_ascii=False, allow_nan=False)
                    handle.write("\n"); handle.flush(); os.fsync(handle.fileno())
                if args.run_real:
                    # Reserve/test the private destination before any request.
                    # A crash leaves an explicitly incomplete, unqualified plan.
                    pending = {**report, "status": "execution_started_result_pending", "model_requests": None,
                               "interrupted_request_count_unknown": True}
                    save(pending)
                    report = run_current_acceptance(dataset, settings)
                save(report)
    except (OSError, ValueError, TypeError, KeyError):
        print("Acceptance preparation/evaluation failed; check the corpus, settings and new private output path.", file=sys.stderr)
        return 2
    if not args.run_real:
        print(json.dumps({key: report[key] for key in ("status", "dataset_id", "case_count", "source_record_count", "model_quality", "model_requests", "prompt_budget_checks")}))
        return 0
    print(json.dumps({"status": report["status"], "attempted_requests": report["attempted_requests"],
                      "acceptance_status": report["acceptance_status"], "feature_automatically_enabled": False}))
    if report["status"] == "blocked":
        return 2
    return 0 if report["automated_screen_all_passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
