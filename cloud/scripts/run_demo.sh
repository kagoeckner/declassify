#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

if [[ ! -x .venv/bin/uvicorn ]]; then
  echo "Missing local environment. Run scripts/bootstrap.sh first." >&2
  exit 1
fi

export AEGIS_ENV="${AEGIS_ENV:-demo}"
export AEGIS_DEMO_MODE="${AEGIS_DEMO_MODE:-true}"
export AEGIS_DATABASE_PATH="${AEGIS_DATABASE_PATH:-$ROOT/data/runtime/demo.db}"
exec .venv/bin/uvicorn app.main:app --host 127.0.0.1 --port "${AEGIS_PORT:-8000}"
