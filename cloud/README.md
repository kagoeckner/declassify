# declassify — cloud application

For course review, begin with [START_HERE](../START_HERE.md), the
[source map](docs/source_map.md) and the [evidence index](docs/README.md).
This guide contains the application setup and operating instructions.

A records reviewer needs to extract a fact, check its context and record a supported recommendation without losing the source or their reasoning. This student prototype brings those steps into one signed-in workspace using fictional historical records. It supports a concrete review task; it is not an operational intelligence-community system.

Open example `IC-TRN-20261212-001` and ask: **How many transport sorties are reserved for the initial movement, and how many for follow-on support?** The source states **six initial sorties and four follow-on sorties**. The regular user checks the private model's draft against the displayed passage and uses the checked fact in their own rationale. Conversation work is recorded automatically and can be retrieved after another sign-in and an application restart. The model does not make the analyst's decision.

The cloud supplies a remotely reachable application, shared private inference and persistent owner-scoped work. This small model can run locally; shared access and storage without depending on a reviewer's laptop staying online are the cloud benefit. An administrator creates and revokes regular accounts. Administrators cannot use the analyst chatbot or read another user's private conversation.

## Project lineage and layout

This `cloud/` directory is the second iteration of Kyle's earlier summer Ethics in AI 504 project. The canonical source is the existing [declassify repository](https://github.com/kagoeckner/declassify), with the cloud implementation under `cloud/` and its earlier public website at the repository root. The original 39 cloud-development commits are preserved in the project history alongside the earlier ethics work; the repository-root history notes identify the integration checkpoint. [Attribution](ATTRIBUTION.md) identifies the copied baseline and its frozen manifest.

Run application commands from `cloud/`. The repository-root website provides separate materials for **AI 504 — Ethics in Artificial Intelligence** and **CSC 510 — Fundamentals of Cloud Computing**, including the [cloud paper and presentation](../publications/). The [repository contents index](../REPOSITORY_CONTENTS.md) locates the source, dependencies, deployment setup and evidence. The video link is a placeholder for a future walkthrough; local recordings and private operator materials are excluded.

| Directory | Purpose |
|---|---|
| `app/` | FastAPI routes, database, access controls, source selection, model adapter, templates and static assets |
| `data/` | Fictional documents, frozen editions, public-reference snapshots and saved initial AI reviews |
| `tests/` | Disposable-state unit and HTTP regressions; model requests use doubles unless a separate real run is explicitly selected |
| `deploy/` | Pinned images, Docker/NGINX configuration, nonroot startup and operating templates |
| `scripts/` | Bootstrap, checks, source packaging, acceptance and preservation tools |
| `docs/` | Curated source, domain, deployment, requirement and validation evidence; raw operator state and logs stay local |

## Current source and evidence checkpoint

The active edition has 100 examples: **86 simulated SECRET and 14 simulated TOP SECRET**. The real files are unclassified fictional training material, with example notices on every PDF page. Foreign countries, people and events are invented. Historical source pages are distinct from later exercise review packets. Archived editions preserve their original source/review bindings and may contain earlier exercise categories; they are not new active examples.

[The document index](docs/document_reviews_2026-12-12/EXAMPLES.md) and [readable saved reviews](docs/document_reviews_2026-12-12/ai_suggested_dispositions.md) accompany the runtime data. All 100 saved suggestions are bound to exact source and decision metadata. Outcomes are 47 conditional no-redaction proposals,47 targeted human-review recommendations and 6 source-accountability referrals. No unsupported redaction or retention approval was manufactured.

| Evidence | Scope |
|---|---|
| [Validation summary](docs/multi_perspective_review_2026-12-12/validation_summary.md) | Dated pre-integration 1,344-test release,14 live checks, preservation and current public-site verification |
| [Final deployment receipt](docs/multi_perspective_review_2026-12-12/final_deployment.json) | R2 source/image identity; exact17-table update preservation;100 suggestions intact |
| [Model dependency assessment](docs/multi_perspective_review_2026-12-12/model_advisory_triage.md) |196 installed distributions,89 pinned source files and 37 matching advisory records; vulnerable packages remain installed |
| [Requirements matrix](docs/multi_perspective_review_2026-12-12/professor_requirements_matrix.md) | Written course requirements, implemented behavior and remaining submission boundaries |
| [Customer boundaries](docs/multi_perspective_review_2026-12-12/customer_evaluation_boundaries.md) | What this prototype and limited model observations establish |
| [Evidence curation](docs/CURATION.md) | Included/excluded material, metadata omissions and original-artifact provenance |

These are dated checks of the identified source/deployment. The curated relocation separately passed 1,344 tests and 12 subtests; [the integration result](docs/integration_validation_2026-12-12.json) records its own log checksum. The public repository and history are available independently of the parent education workspace; [packaging checks](../docs/repository_package_2026-12-12.json) describe its source/dependency/configuration completeness. Brightspace submission is not asserted. The dated service was `https://44.200.67.246/login`; a stop/start can change its address and certificate. Its scheduled stop was December 13, 2026 at 11:59 a.m. Eastern. A timer is not proof that shutdown has happened.

## Architecture and request path

```mermaid
flowchart LR
    B[Browser] -->|Public HTTPS 443| P[NGINX proxy]
    subgraph AWS[One AWS EC2 host]
        P --> A[Private FastAPI application]
        A -->|Private OpenAI-compatible API| M[CPU vLLM and Qwen]
        A --> D[SQLite on persistent encrypted EBS]
    end
```

Only the proxy is public. Compose publishes no application or model port. SQLite is an embedded database on a private persistent mount, not a public database service. Session identity and ownership are checked by the server before protected reads or mutations. The browser cannot choose an upstream model endpoint or receive the model key. Actual deployment/network observations are separate from the configuration diagram.

The selected host is an `m7i-flex.large` with 8 GiB memory. The model has two CPUs and a 6 GiB cap; one application process admits one inference request. Twenty times the model demand is expected to encounter that slot and busy responses first. This is capacity reasoning, not an executed20-client benchmark, throughput guarantee or autoscaling claim. The model, database and web service share a host and failure domain. Public eligibility listings do not establish remaining account credits or a zero bill.

## Four separate forms of assistance

1. **Saved initial AI suggestion.** Show suggestions reveals an already-authored review of the exact example with a proposed disposition, rationale, passages, references and follow-up checks. It does not make a new live-model request. Changed source/decision metadata makes a stale review unavailable.
2. **Deterministic process checks.** Rules identify timing, provenance, source and authority questions. They do not semantically classify prose or provide a calibrated certainty score.
3. **Private live factual draft.** Document chat calls `Qwen/Qwen2.5-0.5B-Instruct` through private vLLM using selected passages and limited recent conversation. Current chat uses a 4,096-token context envelope and at most 256 output tokens; legacy factual forms have smaller limits. The model has no tool authority.
4. **Application reference help.** Some guidance/workflow questions return declared Site help from application references, with `actual_model_request:false`. A workspace question naming another document does not open, claim or read that document. These responses are not evidence of inference quality.

All advice requires source and authority verification. App roles do not confer clearance or agency delegation. Declassification and public release are separate decisions. Candidate blackouts are reversible annotations and do not sanitize the source PDF. Administrator exports contain original unredacted text and history.

## Run locally

Use Python 3.12 or newer. From the repository root:

```sh
cd cloud
scripts/bootstrap.sh
export AEGIS_ENV=cloud
export AEGIS_DEMO_MODE=false
export AEGIS_DATABASE_PATH="$PWD/data/runtime/cloud.db"
export AEGIS_PUBLIC_ORIGIN=http://127.0.0.1:8000
export AEGIS_SECURE_COOKIES=false
.venv/bin/python -m app.cli create-admin
.venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 8000
```

The exact setup command is **`python -m app.cli create-admin`**, executed in the project environment against the intended persistent database. It prompts for a username and hidden password/confirmation, stores a library-managed hash and refuses another administrator if one exists. Credentials are not command-line arguments. There is no email or self-registration step. Cloud mode refuses databases seeded with known local-demo accounts.

The application does not autoload `.env.example`. Use its setting names and placeholders; keep actual credentials/state outside source control. Without a configured private model, reference help can remain available but a live Qwen result cannot be demonstrated.

As administrator, open Accounts and create a regular account. Use a separate browser session for that user. Revoke access disables credentials and sessions while preserving attribution and work; it does not erase the account's history or automatically transfer assignments.

## Deploy the private model and application

The [deployment runbook](docs/deployment_runbook.txt) provides host preparation, pinned cache/model setup, permissions, TLS, backups and recovery. Reuse the verified model/state on an existing deployment. The fresh-host recipe is distinct from an executed deployment and must not overwrite a live database or cached model directory.

The model revision is `7ae557604adf67be50417f59c2c2f167def9a775`. Immutable references are in [image-pins.json](deploy/image-pins.json). Python dependencies use hash-locked files; install the runtime subset in the image. Copy [environment.example](deploy/environment.example) to protected operator state and set placeholders such as:

```dotenv
DECLASSIFY_STATE_DIR=/srv/declassify
DECLASSIFY_MODEL_STATE_DIR=/path/to/verified-model-state
DECLASSIFY_APP_IMAGE=sha256:REPLACE_WITH_VERIFIED_IMAGE_ID
AEGIS_PUBLIC_ORIGIN=https://REPLACE_WITH_CERTIFICATE_MATCHING_HOST
AEGIS_ENABLE_EXPERIMENTAL_GUIDANCE=false
```

Provision the matching model key as a protected mounted file, never source text or a browser value. Compose gives the app `AEGIS_VLLM_API_KEY_FILE=/run/secrets/vllm-api-key` and `AEGIS_VLLM_BASE_URL=http://vllm:8000/v1`. Keep all model/backend ports private, even when an API key is required. From `cloud/` on a prepared authorized host:

```sh
sudo python3 deploy/render_proxy_config.py --origin https://YOUR_CERT_HOST --output /srv/declassify/nginx.conf
sudo docker compose --env-file /srv/declassify/deployment.env -f deploy/compose.yaml config --quiet
sudo docker compose --env-file /srv/declassify/deployment.env -f deploy/compose.yaml run --rm --no-deps app -m app.cli create-admin
sudo docker compose --env-file /srv/declassify/deployment.env -f deploy/compose.yaml up -d
```

Do not recreate an administrator for an initialized deployment. Production uses HTTPS-origin enforcement and Secure cookies. Keep backups and separately held audit/artifact checkpoints outside this repository.

## Verify the required workflow

1. Administrator creates an isolated regular account; the regular user signs in separately and opens an authorized example.
2. The user asks a source-checkable factual question. Verify a real private-vLLM result and its declared model/revision; saved initial advice and Site help do not substitute for this step.
3. Sign out and confirm new input and saved-result access require authentication. Restart the actual app with the same persistent mount; a browser refresh alone is insufficient.
4. Sign in again and retrieve the same saved result. Verify server denial of cross-owner access and regular-user account creation, with no prohibited account created.
5. Administrator revokes the QA account. Its already-open session and fresh credentials must both fail. Preserve history; do not reset existing human work.

Dated operator checks completed this workflow and reported the correct six/four answer in 4.371986122 seconds on one request. A separate earlier request took 28.496528647 seconds. Timing runs from app HTTP submission through the full model response, excluding startup and prompt construction; it is not browser latency, first-token latency or a general benchmark. Raw operator/recording artifacts remain local; [the curated validation summary](docs/multi_perspective_review_2026-12-12/validation_summary.md) states the available evidence and limits.

## Tests, quality limits and maintenance

```sh
.venv/bin/python -m pytest -q --tb=short -p no:cacheprovider
.venv/bin/python scripts/local_security_check.py --advisories online
.venv/bin/python scripts/check_model_acceptance.py
```

The last command performs offline source/prompt-budget acceptance without model calls. A real evaluation is a separate explicitly selected run, with private output state. Online advisory matching sends public package names/versions to OSV. Test doubles and source checks are not live-model acceptance.

The recorded pre-integration R2 suite passed **1,344 tests and 12 subtests**, with one optional TLS skip and one existing deprecation warning. Non-test checks were run separately. Curated evidence retains those scopes rather than labeling an intentionally test-skipped checker as a complete pass.

The [earlier real-model evaluation](docs/aws_update_2026-12-10/model_execution.json) returned 12 outputs; six passed an automated screen and five passed the documented source-based agent review. Invented/conflicting dates and an incorrect public-release answer were found. **Broad model quality was not accepted.** Two correct narrow factual observations do not reverse that result. This corpus does not establish AI redaction or retention-approval performance.

The source-bound model dependency preflight checked 196 distributions and 89 reviewed files. There were 37 matching advisory records, representing 36 issues after alias deduplication, in filelock, orjson and setuptools. Known vulnerable packages remain installed. Current nonstreaming chat and inspected failures use standard-library JSON; containment depends on the exact launch/plugins/hooks, private cache permissions, read-only mounts and network observations. It is not an OS/image vulnerability-free certification. [SECURITY.md](SECURITY.md) and [the triage](docs/multi_perspective_review_2026-12-12/model_advisory_triage.md) retain those limits.

## Optional browser and PDF tooling

The application/runtime locks cover the web service and automated unit/HTTP
tests. Browser checks additionally need the separately pinned
[`requirements-browser.txt`](requirements-browser.txt) and a matching Chromium
installation. Set up an isolated local tool environment from `cloud/`:

```sh
python3 -m venv .local/browser-tools
.local/browser-tools/bin/python -m pip install --require-hashes -r requirements-lock.txt
.local/browser-tools/bin/python -m pip install -r requirements-browser.txt
.local/browser-tools/bin/python -m playwright install chromium
.local/browser-tools/bin/python -c 'from playwright.sync_api import sync_playwright; p = sync_playwright().start(); print(p.chromium.executable_path); p.stop()'
```

Supply that printed path to the browser helpers' `--chromium` option and keep
their `--evidence-dir` under `.local/`. For example, the disposable chat fixture
can be checked with `scripts/check_document_chat_browser.py`; use that tool
environment's Python, `--chromium /PATH/PRINTED/ABOVE`, and
`--evidence-dir .local/chat-browser-check`. This creates isolated fixture state,
rather than using the shared runtime database. Browser operating-system libraries
must also be installed on the review machine.

The corpus PDF builder and its layout checker require a Chromium/Chrome
executable; on another machine, install it as `chromium`, `google-chrome` or
`chromium-browser` on the executable search path. Existing checked PDFs are
included, so serving the application does not require regenerating them. The
paper and slide builders have separate [publication dependencies](../publications/).
None of these optional browser packages is added to the deployed runtime image.

## Shutdown and submission boundaries

Stop containers, then stop the authorized EC2 instance to end compute use. Use the operator's verified identifier and existing credentials; do not terminate the host or delete state casually:

```sh
export DECLASSIFY_INSTANCE_ID="i-REPLACE_WITH_VERIFIED_INSTANCE_ID"
sudo docker compose --env-file /srv/declassify/deployment.env -f deploy/compose.yaml stop
aws ec2 stop-instances --instance-ids "$DECLASSIFY_INSTANCE_ID"
aws ec2 describe-instances --instance-ids "$DECLASSIFY_INSTANCE_ID" --query 'Reservations[].Instances[].State.Name'
```

Confirm `stopped`; a scheduled timer is not that observation. Retained storage, snapshots or chargeable addresses can still incur costs.

The written final is due December 15, 2026 at 11:59 p.m. Eastern. It requires an accessible repository/history and an accessible five-minute video as separate deliverables. The canonical public repository supplies the source/history; this README does not assert Brightspace submission or any video submission. No video is included in this repository. The landing page reserves a link for the future walkthrough.

## AI-use disclosure and reuse

OpenAI ChatGPT/Codex assisted extensively with design, code, tests, documentation, public-source research, fictional narratives and initial suggested dispositions. The 100 December 12 saved suggestions were actually authored in the ChatGPT session; local scripts bound hashes and exact evidence rather than generating replacement rationale prose. Live factual drafts use the separate private Qwen/vLLM service. Agent review is not independent human acceptance.

Kyle remains responsible for understanding the system, verifying outputs, account/budget decisions and final submission. Prior ethics-project code and public-reference provenance remain attributed. No software license, agency endorsement or authorization for real classified/CUI processing is inferred.
