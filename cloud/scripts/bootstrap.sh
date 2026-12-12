#!/usr/bin/env bash
set -euo pipefail

project_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$project_dir"

python3 -m venv .venv
.venv/bin/python -m pip install -r requirements-lock.txt

printf '%s\n' 'Dependencies installed. Bundled public/synthetic data need no download.'
printf '%s\n' 'For cloud-account setup and the local workflow, follow README.md.'
