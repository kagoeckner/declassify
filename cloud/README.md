# declassify — cloud computing final project

An analyst reviewing a collection of **synthetic training records** needs to capture
a short, useful answer without repeatedly rereading the same excerpt.
The proposed cloud workflow lets a regular user sign in, select a short excerpt,
ask a privately served open-weight model a focused factual question, review
the answer against the excerpt, save it, and retrieve their own work after
signing in again. An admin
creates and deletes regular accounts. A model note remains separate from the
existing deterministic policy findings and the analyst's decision.

For a concrete application walkthrough, have an admin assign training record `DOD-SYN-2001-014`
(Amber Register clothing resupply), copy the exact sentence “remaining quantities
are recorded as back orders pending depot release.”, and ask “How are remaining
quantities recorded?” The analyst checks the answer against that sentence and
saves the verified fact as a note for the later human review. The December 6 AWS
acceptance run returned “Remaining quantities are recorded as back orders pending
depot release.” in **21.650180 seconds** of app-to-model full-response time. It was
saved and retrieved after an actual app restart. This is one source-supported
answer, separate from any human declassification decision. The
[deployment record](docs/aws_deployment_2026-12-06.txt) retains the two earlier
native-cache failures and the successful request trace.

In the December 2 private inference trial, the question “What was Jordan Lee
assigned to prepare?” produced the answer “Jordan Lee was assigned to prepare a
one-page agenda for the open meeting.” The nonstreaming HTTP request completed in
4.223918 seconds, excluding model startup. This is one successful factual answer,
not a general accuracy result. Kyle selected focused factual questions on December
6 after the trial's general summaries largely echoed the input. The application
adapter and owned Save/Retrieve workflow are now implemented and tested locally.
The December 6 evaluation below exercised the real private model through that
adapter; the subsequent full AWS application checks are recorded separately below.

## Current checkpoint

**AWS deployment and acceptance verified, December 6, 2026.** This folder reuses the existing
FastAPI/Jinja portal, SQLite storage, password hashing, sessions, CSRF controls,
policy engine, synthetic records and human-review workflow. Application source
was copied without behavior changes at the November 27 baseline. The cloud
derivative now adds prompted one-time admin setup and admin-only regular-account
creation/deletion. Deletion disables credentials, revokes every session and keeps
the user's history. Deleted usernames remain reserved. Kyle completed local setup
and reported that the manual account checks worked. A separate local implementation
now adds focused factual questions and private model calls, reviewable drafts,
explicit Save, and owned retrieval after signing in again.

Cloud mode is the default: no demo accounts are seeded, no demo credentials are
shown, and arbitrary uploads are disabled on the server. Startup and admin setup
refuse databases that were seeded with demo accounts; use a separate fresh cloud
database. The bundled synthetic documents remain available. Production mode
requires secure cookies and HTTPS. The full app, private model and database now
run on the existing AWS host. Actual HTTPS generation, Save/logout/restart/Retrieve,
ownership, account denial/deletion and new-copy recovery checks passed. The
deployment retains its two-hour host shutdown guard; this is not continuous
availability through grading. See [actual checks](docs/aws_deployment_checks_2026-12-06.json).
Model outputs in local automated workflow tests are explicit
test doubles; the running app never substitutes those answers for an unavailable
model. See `docs/inference_checks.json` for verification scope.

The December 4 class review is mapped in
[`docs/friday_class_alignment_2026-12-04.txt`](docs/friday_class_alignment_2026-12-04.txt).
It records the password-library and complete-request-history corrections, the
optional TLS clarification, and the delivery gates at that historical checkpoint.
The later [AWS deployment record](docs/aws_deployment_2026-12-06.txt) updates those
statuses. Repository publication, instructor access, Kyle's independent walkthrough
and the five-minute video remain open.
After those corrections, 258 tests and 12 subtests passed locally. The class
discussion explicitly accepted extending this earlier Declassify project.

The December 6 enhancements add source-linked findings, actionable review checks,
a searchable guidance catalogue with integrity/provenance metadata, and guidance
comparisons with checked quotations. A fixed ten-case synthetic evaluation harness
measures the actual configured private model without itself launching it. The
separately approved December 6 run attempted all ten cases: six factual outputs
were scored, four passed and two absent-information checks failed; all four
guidance requests were rejected as `invalid_response`. Guidance model quality is
**not accepted**. The local implementation suite passed 332 tests and 12 subtests;
those code checks are separate from these real-model outcomes. See the unchanged
[actual report](docs/model_evaluation_2026-12-06.json),
[feature checks](docs/guidance_features_checks.json), and the dated outcome appended
to the [live-run plan](docs/guidance_evaluation_plan.txt).

## Planned cloud resources and request path

One AWS EC2 CPU host will run the web proxy, application and private vLLM
service. SQLite will reside on encrypted persistent EBS storage. The selected
model is `Qwen/Qwen2.5-0.5B-Instruct`, served with private CPU vLLM on the tested
`m7i-flex.large` instance. The lecture's SmolLM2-135M model was tried first and
produced copied or invented details. The Qwen trial used float32, context 1024,
one concurrent sequence and a 256 MiB cache. Startup reached the 6 GiB container
memory cap, so capacity remains tight. See the bundled historical trial evidence in
`docs/model_trial_2026-12-02.json`. It records a standalone model proof, not an
authenticated application request or current AWS state.

```mermaid
flowchart LR
  U[Browser] -->|Public HTTPS 443| N[NGINX on EC2]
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
model are accessed through the application rather than public endpoints.
This diagram describes the observed one-host deployment. Only HTTPS 443 is
publicly admitted; SSH is limited to the operator's /32. The app and model have
no host port publication, and SQLite is a private file mount.

Friday's class explicitly allows the synthetic-data prototype without TLS or a
purchased domain. HTTPS is a security enhancement in this deployment, rather than a
grading requirement. Production mode still requires HTTPS and secure cookies.
The class HTTP option uses synthetic data and dedicated demonstration credentials;
its traffic has no transport confidentiality. This deployment uses a publicly
trusted Let's Encrypt IP certificate. Its expiry, ephemeral-IP implications and
shutdown window are documented in the deployment record; no renewal daemon is
installed. Database and model privacy remain required.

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

`scripts/bootstrap.sh` installs the complete `requirements-lock.txt` snapshot
verified in the local Python 3.12.7 environment. `requirements.txt` and
`requirements-dev.txt` retain the smaller direct dependency lists.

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
Kyle reported the account checks worked during the December 6 walkthrough.

## Ask, review, save and retrieve

Restart the app after updating the code; startup adds the needed tables without
replacing existing accounts or review history. A consistent local SQLite backup
was made before the earlier answer-workflow change in `.local/backups`.

1. As a regular user, use **Preview case** to read available work without reserving it. From the preview, **Claim and add to queue** reserves it for later; **Start working now** claims and opens that specific case. The row's **Claim case** button also adds it while keeping you home. Use **Start queue** to open your oldest pending assignment, or open a specific assigned case from your queue. The optional **Ask about this record** aid opens in a separate tab so the case recommendation stays in place.
2. Select a short passage in the source and choose **Use selected text**, or copy
   it exactly into **Exact excerpt**, then ask one factual question. Preparation
   feedback checks the actual combined source allowance before generation;
   the character ceilings alone do not guarantee the prompt fits.
3. Choose **Generate answer**. Fields are locked while that request runs, and
   repeated clicks do not submit it again. Review the returned draft against
   its source excerpt. Completed drafts are also findable in **Saved answers →
   Drafts awaiting review** before you choose to save them.
4. Choose **Save answer**. The note then appears in the separate **Saved answers**
   section. **Revise this question** reopens the owned source excerpt and question
   without placing that text in a URL.
5. Sign out, restart the app with the same database, sign in again and retrieve it.

For candidate redactions, choose **Declassify with redactions**, highlight a
passage in the record, then right-click and choose **Black out selected text**.
Enter a reason and choose **Apply blackout**. The running list beside the record
lets you edit reasons, locate passages and remove candidates; the button above
the record provides a touch/keyboard alternative. Submitting the recommendation
saves these annotations, which appear read-only when the case is reopened.
Candidate blackouts do not sanitize the original document or authorize release.

**Show suggestions and guidance** opens the rule-based support in a closable box
on the case page. Your disposition, rationale, finding choices and candidate
blackouts stay in place. Use **Close** or Escape to return to the form. Opening
the suggestions is recorded in the independent-review history.

For a guidance comparison, choose **Compare with guidance (experimental)**, select a
verified passage and ask how it might apply to the record excerpt. The app sends
only those short sources and the question. This mode is experimental: the current
live evaluation produced no accepted guidance outputs. It accepts a supported explanation
only when both quoted passages occur exactly in their respective source texts.
An insufficient-evidence answer carries no fabricated supporting quotations.
Matching quotations do not verify reasoning; the analyst decides applicability.
Answers and request history retain the selected guide's text, ID, version and hash
so an older review does not silently acquire a different guide later.

The record screen shows findings, recorded inputs, exact source passages and PDF
page links. **What still needs checking** surfaces missing facts, specialist gates
and source warnings. Heuristic percentages are no longer displayed as confidence.
Legacy date-waiver assumptions unsupported by the bundled guide are flagged rather
than receiving an unrelated passage as proof. Corrected references are identified
when older stored findings cite the previous location.

The guidance library separates original PDFs, reader wrappers and synthetic aids.
A local integrity check establishes a hash match, not current agency approval.
Original publication/reader bytes and the frozen manifest remain unchanged. Policy
citation version 2026.12.06 corrects RD/FRD to Volume 1, Enclosure 5, section 12.e,
page 52, and the separate-release DoDI reference to pages 2–3.

The model must be configured and available to generate an answer. On the local
setup, a clear unavailable message and disabled Generate button are expected until
the private model is connected. Saved work remains readable during a model outage.
Drafts are stored server-side and appear in their own **Drafts awaiting review**
section; the saved list still contains only explicitly saved notes. These AI notes
are separate from submitted case recommendations. Saving accepts an owned draft
ID, not browser-supplied output. Draft/list/revision access follows current case
assignment as well as answer ownership, so reassignment revokes the prior
analyst's access to case-linked answers.
Other users, including admins, cannot read or save another user's answer by its ID.
Logout and deletion revoke access, including when they occur during generation.
Unsent question preparation remains in the current page only; no source text is
stored in browser persistent storage. Leaving warns before discarding it. A
session/access check precedes submission, and expired-session or service errors
keep the entries visible. Sign back in as the same account in another tab and
retry; another identity cannot submit the preparation left in this tab.

Every accepted, validated question is journaled before inference with its owner,
exact messages/source and timestamp. Completed, failed and cancelled attempts are
retained, including requests that never become saved answers. A process interrupted
before completion leaves a pending record. Safe failure categories are stored;
raw model errors and credentials are not. Outputs arriving after session revocation
are discarded. The owned journal API remains server-side; the saved section shows
only explicitly saved results, while completed unsaved answers have a separate
draft recovery section. Invalid forms rejected before a model attempt
are not model interactions and do not enter this journal.

## Password library and existing accounts

New passwords use `pwdlib[argon2]` through its high-level hash/verify API. The
library manages Argon2id parameters, salt and encoding. Existing locally created
scrypt hashes have a bounded read-only compatibility verifier: a successful login
upgrades them to the library format through an atomic active-account check. No
password reset, plaintext recovery or second admin setup is needed. Incorrect
passwords and deleted accounts cannot trigger an upgrade or recreate access.
SHA-256 is used only to digest unpredictable session tokens, not human passwords.

## Private model settings

The application reads these server environment settings; `.env` is not autoloaded:

| Setting | Value / purpose |
|---|---|
| `AEGIS_VLLM_BASE_URL` | Private service base, for example `http://vllm:8000/v1` within Compose; blank disables generation |
| `AEGIS_VLLM_API_KEY` | Server-only API credential matching the private service; blank disables generation |
| `AEGIS_VLLM_MODEL` | `Qwen/Qwen2.5-0.5B-Instruct`; this adapter deliberately supports the selected model only |
| `AEGIS_VLLM_MODEL_REVISION` | Deployed artifact pin; default `7ae557604adf67be50417f59c2c2f167def9a775` |
| `AEGIS_VLLM_TIMEOUT_SECONDS` | 1–120 seconds; default 120 |

Use one Uvicorn worker. The adapter admits one generation per process and returns
429 for a concurrent request. It calls `/v1/chat/completions` with temperature 0,
64 output tokens for factual answers or 128 for structured guidance comparisons,
and `stream=false`. Public addresses, arbitrary hostnames,
redirects, environment proxies and browser-selected endpoints are rejected. Allowed
hosts are `localhost`, loopback/private address literals and Compose names `vllm`
or `model`; deployment must provide their private network. Do not publish vLLM.

An excerpt has a 1,200-character ceiling and a question a 200-character ceiling.
A stricter combined limit counts the larger raw/NFC-normalized UTF-8 size of each
prompt message, including instructions: 860 bytes for factual questions or 796
for guidance comparisons. This reserves the respective output ceiling and 100
template tokens within the tested 1,024-token context.
The pinned model's [tokenizer](https://huggingface.co/Qwen/Qwen2.5-0.5B-Instruct/blob/7ae557604adf67be50417f59c2c2f167def9a775/tokenizer.json)
and [chat template](https://huggingface.co/Qwen/Qwen2.5-0.5B-Instruct/blob/7ae557604adf67be50417f59c2c2f167def9a775/tokenizer_config.json)
support this byte-based bound. Long or multibyte passages may need shortening.

HTTP responses are capped at 64 KiB; empty, malformed, truncated, unexpected-model
or tool responses are rejected. Failures create no answer. Connect timeout is at
most 5 seconds and socket read timeout at most 120 seconds; elapsed checks also
reject late headers/body/results. A blocked socket can delay timeout reporting
beyond the elapsed budget, so this is not a strict wall-clock cancellation timer.

Each answer stores its owner, document ID, exact source excerpt, question, full
messages, model and declared artifact pin, output, settings, timestamps, request
ID and HTTP response time. The deployment must keep the declared pin consistent
with its model files; the chat response does not independently prove a revision.
Timing runs from HTTP submission through full response, excluding model startup
and prompt preparation. Audit events contain IDs, model and timing, excluding
source text, output, passwords and model credentials.

## Fixed real-model evaluation

Run against an already available private model with the same server settings:

```bash
.venv/bin/python scripts/evaluate_ai.py --output .local/evaluation/new-report.json
```

Six factual and four guidance cases in `data/evaluation_cases.json` cover answerable
questions, absent information and source instructions. The report retains actual
validated outputs, safe errors, model/pin, latency, phrase/abstention checks and
quote membership. Existing files are never overwritten; reports are mode 0600.
An unavailable service produces a blocked report with zero scored cases. There
is no fake CLI mode or fallback answer; unit-test doubles are explicitly labeled.

Small-set phrase scores are not general accuracy estimates: they can miss
paraphrases, negation or incorrect relationships. Human review remains required.
Malformed/truncated model responses are request failures, separate from scored
answers. Evaluation does not access the app DB or start AWS. The guarded live-run
plan reuses only the existing cached model after new compute authorization.

The approved **December 6 run is complete**. Its actual report is retained
byte-for-byte in [`docs/model_evaluation_2026-12-06.json`](docs/model_evaluation_2026-12-06.json).
The evaluation used the selected Qwen revision and pinned CPU vLLM image on the
existing `m7i-flex.large`, through the real adapter inside the model container.
No application database or user accounts were packaged.

| Recorded outcome | Count |
|---|---:|
| Requests attempted | 10 |
| Factual outputs available for scoring | 6 |
| Factual outputs passing the fixed checks | 4 |
| Factual absent-information checks failed | 2 |
| Guidance requests rejected as `invalid_response` | 4 |

The missing-room question invented a conference room absent from the excerpt.
The missing-author question repeated the drafting date instead of naming an
author or abstaining. All four guidance requests ended with the adapter's
`invalid_response` category; rejected raw responses were not retained, so the precise failure cause is
not established. They receive no quality score. The report's `pass_rate` refers
only to the six scored factual outputs, not to all ten attempts. Guidance quality
remains unaccepted, and factual answers still require source review.

The six validated factual responses took 1.577–4.963 seconds, median 2.048 seconds,
from HTTP submission to full response, excluding startup. The complete runner
journal spans 191.694 seconds. Stopped state was verified at
**2026-12-06 20:06:54 UTC (3:06:54 p.m. Eastern)**. Prorating that whole journal
window at the dated compute and IPv4 rates gives approximately USD 0.00537 before
retained storage, transfer, tax or credits. This is an estimate, not an AWS bill.

Reproducible inputs and expected checks are in the unchanged
[`data/evaluation_cases.json`](data/evaluation_cases.json). Its file SHA-256 is
`cfe5ef6befaca413ca5ccb7ca93ffbf708253cfdb529d0254bf3600b0e55e154`.
The report's separately calculated normalized case-list SHA-256 is
`20b708d0a7ba94f78bbc605c67085303de4ad1005960115b887315996d803cab`.
Artifact pins, source/package hashes, private-journal provenance and the shutdown
checkpoint are recorded in [`docs/guidance_features_checks.json`](docs/guidance_features_checks.json).
The published report SHA-256 is
`a6acd8a5f51852815abfeac8b2cbd7dc202835f3ada5017c021eda748ab62b40`.

This isolated model-adapter evaluation does not establish full authenticated AWS
application acceptance. The later deployed login/generate/Save/logout/restart/Retrieve,
ownership and account-deletion checks passed and have separate evidence in
`docs/aws_deployment_checks_2026-12-06.json`. This earlier completed evaluation
did not schedule future compute.

## Scaling and persistence boundaries

The first expected bottleneck for generation is the CPU model. This design admits
one generation at a time; a burst of 20 simultaneous generation attempts can admit
one and reject the excess with 429 instead of queueing 20 memory-heavy requests.
The historical 4.22-second model-only answer is not a load benchmark for this app.
Its 6 GiB model-memory peak also limits resource headroom on an 8 GiB host.

SQLite on an explicit persistent host mount can survive container/app restart and
instance stop/start. It does not provide shared state for an autoscaled pool. The
historical trial's root EBS disk had DeleteOnTermination enabled, so instance
termination would remove that disk. The actual deployment verified its DB mount,
consistent private backup and restore into a new test file with current identities
and no sessions; the live DB was not replaced. New-cloud-DB survival across a VM
stop/start was not separately exercised in this running window. The single host
remains an availability boundary. Horizontal
scaling would require shared durable state, coordinated generation capacity and
traffic routing; ASGs, an ALB and managed databases are not required by the final.

The Compose health checks and startup dependencies do not provide host
failover or automatic recovery; no restart policy is configured. Model request
IDs, stored interactions and full-response timing provide basic observability,
without a deployed metrics dashboard or distributed tracing service. These are
prototype boundaries to explain, rather than claims of high availability.

## Local configuration and checks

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
.venv/bin/python -m pytest -q tests/test_answers_db.py tests/test_inference.py tests/test_answers_http.py
.venv/bin/python -m pytest -q tests/test_guidance.py tests/test_guidance_http.py tests/test_guidance_db.py tests/test_evaluation.py
```

The copied web integration suite is retained in `tests/test_app.py`. A sandbox
threadpool restriction caused earlier TestClient stalls; an independent minimal
sync-route probe reproduced it and succeeded outside the sandbox. Run web tests
in a normal environment. Account HTTP tests exercise the real ASGI application
and SQLite without replacing the authentication or account logic. Local tests do
not establish that AWS deployment or an independent browser walkthrough passed.
Baseline evidence remains in `docs/baseline_checks.json`; account milestone
evidence is recorded separately in `docs/account_checks.json`.

The December 9 agent browser review exercised administrator and analyst workflows,
fixed 16 findings and reran the full app suite (591 passed, 12 subtests passed,
one optional TLS integration skipped). See
[`docs/usability_review_2026-12-09.txt`](docs/usability_review_2026-12-09.txt)
for each issue, fix, retest and the retained before/after evidence. Actual Qwen
generation was unavailable locally; the saved-answer UI used a labeled storage
fixture, not a model result.

## Assignment requirement map

| Requirement | Current evidence | Remaining delivery work |
|---|---|---|
| User, problem and concrete AI-assisted task | Actual bundled-record factual answer matched its source through the deployed app | Kyle's independent walkthrough and output review |
| Web frontend and database | Actual AWS NGINX/FastAPI/SQLite stack, healthy after checks | Explain architecture in video |
| Password authentication and logout | Actual separate HTTPS sessions and logout denial passed | Show in video |
| One-time prompted admin setup | Hidden-terminal `python -m app.cli create-admin` and repeated-setup refusal observed | Document/demo the command |
| Admin creates/deletes regular users | Actual creation, regular-role denial/no new account, deletion/open-session/fresh-login denial passed | Show in video |
| Private vLLM produces a task result | Genuine authenticated Qwen factual answer; prior guidance failures retained | Guidance remains experimental; no broad accuracy claim |
| Save/retrieve owned model results after restart | Real saved answer retrieved unchanged after proven app process restart | Show in video |
| Private database/model and web frontend | Effective UIDs/mounts/networks inspected; external app/model port attempts denied; verified HTTPS | Recheck on later host start/IP change |
| Deployed negative checks and one timed request | Ownership/admin denial and exact 21.650180-second request trace recorded | Explain timing and native-cache correction |
| Git development history and accessible repository | Incremental local commits; model proof, full deployment configuration and runbook bundled here | Publish preserved history and verify instructor access |
| Five-minute video | Not recorded | Prepare, rehearse, record and verify instructor access |

The [whole-course alignment review](docs/course_alignment_2026-12-06.txt) maps the
available weekly notes and the final's exact checks to this implementation. It
distinguishes required AWS evidence from optional lecture examples. The final is
due **December 15, 2026, 11:59 p.m. Eastern**; earlier preview dates and video-length
suggestions do not override the posted assignment.

The project applies Linux identities/permissions and EC2 virtualization; FastAPI
HTTP handlers and a reverse proxy; Docker images, private service-name networks
and persistent storage; transactional concurrency tests; reproducible dependency/
artifact inputs; sessions/ownership; and bounded vLLM inference. The lecture
preferred `uv`; this implementation uses a virtual environment and
hash-locked pip wheels for reproducibility. It does not claim a `uv.lock`, hosted
CI/CD, Kubernetes, an autoscaled pool or a managed database. Actual deployment and
the successful authenticated app-to-vLLM measurement now have separate retained
evidence; the earlier course review describes its own pre-deployment checkpoint.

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
focused verification tests and documentation, followed by private inference,
question/review/save/retrieve views, result ownership and their tests. See
`docs/account_checks.json` and `docs/inference_checks.json` for checks actually
run; the Friday alignment report records the later 258-test review checkpoint
and its remaining acceptance gates. Codex also implemented those corrections
and packaged sanitized historical evidence/model helpers. Codex also prepared the
guidance enhancements and fixed evaluation harness, executed Kyle's separately
approved bounded private-model evaluation, preserved its actual failures and
verified shutdown. After Kyle requested AWS deployment, Codex deployed the full
stack, corrected native-library cache execution, ran actual HTTPS/restart/access/
recovery checks and retained the failures and measurements. Kyle owns account/MFA/payment actions,
budget decisions, output acceptance, independent walkthrough, understanding the
design, and the final explanation/video/submission.

See [ATTRIBUTION.md](ATTRIBUTION.md) for the source boundary and reference copies.
No top-level software license was found in the original portal; this baseline
does not invent a new license grant. No Git history, runtime database, virtual
environment, account/session state or credentials were copied.

## Security controls and deployment status

The [December 6 security review](docs/security_review_2026-12-06.txt) records
the original findings. The follow-up
[security implementation record](docs/security_hardening_2026-12-06.txt) and
[checks](docs/security_hardening_checks.json) distinguish fixes from remaining
deployment and agency requirements. Kyle chose to retain Qwen for this project;
model selection and agency approval remain deployment review decisions. MFA,
external identity integration and additional resource-abuse controls are outside
this implementation's agreed scope.

The app now enforces private database files, current case assignments for regular
analysts, atomic session-authorized policy changes, valid evidence references and
accurate support-presentation history. Administrators assign/reassign cases from
the record page; supervisors and administrators retain all-case access. Unassigned
training-case titles, IDs and dates remain visible for claiming. A dedicated,
audited read-only preview permits an active analyst to inspect a currently
unassigned, eligible new record before claiming it. It does not reserve work or
reveal the recommendation; review, annotations and AI questions still require
case access. Another analyst's assigned case remains unavailable. These are simple
assignment controls, not clearance/compartment authorization. Answer ownership
still applies even to administrators; losing case access also hides case-linked
answers and request history from the previous analyst.

The backup/checkpoint tool, `scripts/backup_database.py`, creates consistent private
snapshots and verifies independently retained audit checkpoints. Restore requires
a trusted current authority, reconciles accounts and assignments, clears sessions,
and writes a new target. It cannot prove its supplied authority is the newest copy.
Audit checkpoints gain trust through separate custody; the local hash chain alone
does not establish complete or immutable history. Decision-record exports explicitly
include original unredacted source text and must not serve as release copies.

The [deployment runbook](docs/deployment_runbook.txt) prepares HTTPS, private app/
model networking, unprivileged service identities, secret-file delivery and reviewed
artifact checks on the existing host. The subsequent AWS deployment verified the
pinned stack, normal TLS trust, private-service boundaries and new-copy recovery;
see the [observed deployment record](docs/aws_deployment_2026-12-06.txt). Dedicated
private executable temporary storage is required for native model kernels;
ordinary temporary mounts stay nonexecuting. Dependency locks include SHA-256 wheel hashes. The dated
[advisory check](deploy/dependency-audit-2026-12-06.json) prompted the pypdf 6.21.4
patch; its scope excludes container OS and private-model-image dependencies.

## Training-data boundary

Only bundled synthetic/public training material belongs in this student cloud
deployment. It is not an approved environment for classified information, CUI,
or operational government records; a real system would require a separately
authorized environment and agency controls. Model output is an advisory draft
and cannot authorize declassification, release, or changes to access permissions.
