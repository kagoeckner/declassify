# declassify — cloud computing final project

An analyst reviewing a collection of **synthetic training records** needs to capture
a short, useful note without repeatedly reading and rewriting the same excerpt.
The proposed cloud workflow lets a regular user sign in, select a short excerpt,
ask a privately served open-weight model for a draft summary/review note, review
that draft, save it, and retrieve their own work after signing in again. An admin
creates and deletes regular accounts. A model note remains separate from the
existing deterministic policy findings and the analyst's decision.

For example, the user might select: “The fictional office closed its furniture
lease and transferred administrative files to the records custodian.” The model
would draft a short note describing the closeout and records transfer; the user
would check it against the excerpt before saving it. This is an **illustrative
workflow**, not a recorded model result.

## Current checkpoint

**Sanitized source baseline, November 27, 2026.** This folder reuses the existing
FastAPI/Jinja portal, SQLite storage, password hashing, sessions, CSRF controls,
policy engine, synthetic records and human-review workflow. Application source
was copied without behavior changes. Cloud-specific account management, model
requests and owned generated notes have not been implemented here.

The baseline retains its local demo accounts and upload route. Run it on loopback
for development only. The cloud implementation must replace demo account seeding,
add the required admin command/account controls, and disable arbitrary uploads
before it is exposed to users.

## Planned cloud resources and request path

One AWS EC2 CPU host will run the HTTPS proxy, application and private vLLM
service. SQLite will reside on encrypted persistent EBS storage. The initial
model is the lecture's `HuggingFaceTB/SmolLM2-135M-Instruct`, served with vLLM on
the planned eligible `m7i-flex.large` instance; successful operation still needs
to be measured on the actual host.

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

## Local baseline run

Use Python 3.12 or newer. From this folder:

```bash
scripts/bootstrap.sh
scripts/run_demo.sh
```

Open `http://127.0.0.1:8000`. Startup creates a new local runtime database and
seeds the synthetic demonstration records/accounts. The login page's demo-account
section supplies the local-only demonstration credentials. `.env.example`
documents environment variables with placeholder passwords; the application
reads exported process variables and does not automatically load that file.

The bundled data are sufficient for this baseline run. Optional
`scripts/download_guidance.py` refreshes the public guidance snapshot, and
`scripts/build_demo_pdfs.py` rebuilds the synthetic PDF fixtures using its external
document-rendering tools. Neither script is run by the reduced bootstrap.

Focused checks, after installing development dependencies:

```bash
.venv/bin/python -m pytest -q tests/test_policy.py tests/test_security.py tests/test_db.py
```

The copied web integration suite is retained in `tests/test_app.py`, but its
previous TestClient run stalled. A successful focused run does not establish
that the browser workflow or AWS deployment passed. Current baseline evidence is
recorded in `docs/baseline_checks.json` when checks have actually run.

## Assignment requirement map

| Requirement | Baseline evidence | Remaining cloud work |
|---|---|---|
| User, problem and concrete AI-assisted task | Proposal and example above | Confirm useful real model outputs with Kyle |
| Web frontend and database | `app/main.py`, templates/static assets, `app/db.py` | Deploy and verify on AWS |
| Password authentication and logout | Existing hashing, sessions and CSRF controls | Verify cloud behavior and revocation |
| One-time prompted admin setup | Not present | Implement exact bootstrap command with duplicate-admin refusal |
| Admin creates/deletes regular users | Existing roles only | Add server-enforced account management and deletion revocation |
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

OpenAI Codex assisted with this cloud baseline by inspecting and copying the
allowlisted source, preparing this proposal/requirement map and configuration,
and performing the recorded baseline checks. Additional AI-assisted cloud work
will be disclosed as it is completed. Kyle owns account/MFA/payment actions,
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
