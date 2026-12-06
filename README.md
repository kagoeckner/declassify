# declassify — cloud computing final project

An analyst reviewing a collection of **synthetic training records** needs to capture
a short, useful answer without repeatedly rereading the same excerpt.
The proposed cloud workflow lets a regular user sign in, select a short excerpt,
ask a privately served open-weight model a focused factual question, review
the answer against the excerpt, save it, and retrieve their own work after
signing in again. An admin
creates and deletes regular accounts. A model note remains separate from the
existing deterministic policy findings and the analyst's decision.

In the December 2 private inference trial, the question “What was Jordan Lee
assigned to prepare?” produced the answer “Jordan Lee was assigned to prepare a
one-page agenda for the open meeting.” The nonstreaming HTTP request completed in
4.223918 seconds, excluding model startup. This is one successful factual answer,
not a general accuracy result. Kyle selected focused factual questions on December
6 after the trial's general summaries largely echoed the input. The application
adapter and owned Save/Retrieve workflow are the next implementation milestone.

## Current checkpoint

**Local account-management milestone, December 6, 2026.** This folder reuses the existing
FastAPI/Jinja portal, SQLite storage, password hashing, sessions, CSRF controls,
policy engine, synthetic records and human-review workflow. Application source
was copied without behavior changes at the November 27 baseline. The cloud
derivative now adds prompted one-time admin setup and admin-only regular-account
creation/deletion. Deletion disables credentials, revokes every session and keeps
the user's history. Deleted usernames remain reserved.

Cloud mode is the default: no demo accounts are seeded, no demo credentials are
shown, and arbitrary uploads are disabled on the server. Startup and admin setup
refuse databases that were seeded with demo accounts; use a separate fresh cloud
database. The bundled synthetic documents remain available. Production mode
requires secure cookies and HTTPS. Full-app AWS deployment and model integration
remain pending; the local workflow below is an account-management review.

## Planned cloud resources and request path

One AWS EC2 CPU host will run the HTTPS proxy, application and private vLLM
service. SQLite will reside on encrypted persistent EBS storage. The selected
model is `Qwen/Qwen2.5-0.5B-Instruct`, served with private CPU vLLM on the tested
`m7i-flex.large` instance. The lecture's SmolLM2-135M model was tried first and
produced copied or invented details. The Qwen trial used float32, context 1024,
one concurrent sequence and a 256 MiB cache. Startup reached the 6 GiB container
memory cap, so capacity remains tight. See the trial evidence in
`../session_1/evidence/model_trial_2026-12-02/REPORT.txt`.

```mermaid
flowchart LR
  U[Browser] -->|Public HTTPS| N[NGINX on EC2]
  subgraph EC2[One AWS EC2 host]
    N --> A[Private FastAPI application]
    A --> M[Private CPU vLLM]
    A --> D[SQLite on encrypted EBS]
  end
```

The cloud provides a shared, remotely reachable application and one controlled
inference service, with persistent work independent of a user's browser session.
A local laptop demonstration depends on that laptop remaining available and
requires additional hosting/network setup for remote users. The database and
model will be accessed through the application rather than public endpoints.
This diagram describes the **planned deployment**, not a deployed system.

## Local account-management review

Use Python 3.12 or newer. From this folder:

```bash
scripts/bootstrap.sh
export AEGIS_ENV=cloud
export AEGIS_DEMO_MODE=false
export AEGIS_DATABASE_PATH="$PWD/data/runtime/cloud.db"
export AEGIS_SECURE_COOKIES=false
.venv/bin/python -m app.cli create-admin
.venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 8000
```

The exact one-time setup command is **`python -m app.cli create-admin`**, using
the same environment and database as the application. It initializes the schema,
prompts for an admin username and a hidden password plus confirmation, and stores
only the password hash. If any admin already exists it refuses before prompting;
a database transaction also prevents concurrent setup commands from creating two
admins. There are no password command-line arguments or self-registration.

Open `http://127.0.0.1:8000`, sign in with the admin you created, and select
**Accounts**. Create a regular account, sign in using a separate browser profile
or private window, and check that Accounts is absent. A direct request to
`/admin/users` or a create/delete POST as that user returns 403. Sign out and
confirm the previous session no longer works. Delete the regular user as admin;
the open user session and a fresh login with the old credentials both fail.
Restart the app with the same database and confirm the user stays deleted.
Generated-result verification will be added with the model integration.

For the deployed HTTPS service use `AEGIS_ENV=production` and
`AEGIS_SECURE_COOKIES=true`. `.env.example` documents configuration; the application
reads exported process variables and does not automatically load that file.
For the separate legacy loopback demo, `scripts/run_demo.sh` explicitly enables
demo mode and uses `data/runtime/demo.db` by default. Keep that database separate.

The bundled data are sufficient for this local run. Optional
`scripts/download_guidance.py` refreshes the public guidance snapshot, and
`scripts/build_demo_pdfs.py` rebuilds the synthetic PDF fixtures using its external
document-rendering tools. Neither script is run by the reduced bootstrap.

Focused checks, after installing development dependencies:

```bash
.venv/bin/python -m pytest -q tests/test_policy.py tests/test_security.py tests/test_db.py
.venv/bin/python -m pytest -q tests/test_accounts_db.py tests/test_admin_cli.py tests/test_accounts_http.py
```

The copied web integration suite is retained in `tests/test_app.py`. A sandbox
threadpool restriction caused earlier TestClient stalls; an independent minimal
sync-route probe reproduced it and succeeded outside the sandbox. Run web tests
in a normal environment. Account HTTP tests exercise the real ASGI application
and SQLite without replacing the authentication or account logic. Local tests do
not establish that AWS deployment or an independent browser walkthrough passed.
Baseline evidence remains in `docs/baseline_checks.json`; account milestone
evidence is recorded separately in `docs/account_checks.json`.

## Assignment requirement map

| Requirement | Current evidence | Remaining cloud work |
|---|---|---|
| User, problem and concrete AI-assisted task | Focused factual task selected by Kyle; one real trial answer above | Verify representative answers through the app |
| Web frontend and database | `app/main.py`, templates/static assets, `app/db.py` | Deploy and verify on AWS |
| Password authentication and logout | Existing hashing/CSRF; revoked sessions checked server-side | Verify on AWS |
| One-time prompted admin setup | `python -m app.cli create-admin`; duplicate and concurrent setup refusal | Run on app host with real credentials |
| Admin creates/deletes regular users | `/admin/users`, server-enforced role, tombstones and session revocation | Verify deployed accounts workflow |
| Private vLLM produces a task result | Not integrated | Implement bounded backend call and generation UI |
| Save/retrieve owned model results after restart | Existing review records are not generated-note records | Add owner checks, storage and retrieval workflow |
| Private database/model and HTTPS frontend | Planned architecture above | Deploy, inspect public reachability and verify restart persistence |
| Deployed negative checks and one timed request | Not run in this baseline | Record actual account, ownership, outage and latency evidence |
| Git development history and accessible repository | Source baseline prepared | Commit coherent changes and publish the reviewed repository |
| Five-minute video | Not recorded | Prepare, rehearse, record and verify instructor access |

## Reuse, AI assistance and attribution

This submission reuses Kyle's earlier Ethics in AI final-project portal. The
reused source, synthetic data and policy artifacts are **prior work**, not new
implementation claimed for the cloud course. `docs/baseline_source_manifest.json`
records an allowlist of copied paths and their SHA-256 hashes so later changes
can be distinguished from the baseline.

OpenAI Codex assisted with the cloud baseline by inspecting and copying the
allowlisted source, preparing this proposal/requirement map and configuration,
and performing the recorded baseline checks. On December 6 Codex implemented the
cloud account database APIs, admin CLI, account routes/templates, safe defaults,
focused verification tests and documentation. See `docs/account_checks.json`
for checks actually run. Kyle owns account/MFA/payment actions,
budget decisions, output acceptance, independent walkthrough, understanding the
design, and the final explanation/video/submission.

See [ATTRIBUTION.md](ATTRIBUTION.md) for the source boundary and reference copies.
No top-level software license was found in the original portal; this baseline
does not invent a new license grant. No Git history, runtime database, virtual
environment, account/session state or credentials were copied.

## Training-data boundary

Only bundled synthetic/public training material belongs in this student cloud
deployment. It is not an approved environment for classified information, CUI,
or operational government records; a real system would require a separately
authorized environment and agency controls. Model output is an advisory draft
and cannot authorize declassification, release, or changes to access permissions.
