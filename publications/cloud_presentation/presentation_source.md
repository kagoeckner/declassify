# declassify — Cloud technical presentation

Kyle Goeckner-Wald · The Catholic University of America

CSC 510 — Fundamentals of Cloud Computing · December 12, 2026

Editable PPTX and PDF: `../../assets/publications/declassify-cloud-computing-presentation.*`.
The builder is the authoritative layout/content source. All slide content is native text/shapes.

## 01. Cover

### Visible slide text

declassify

CSC 510 · Fundamentals of Cloud Computing

December 12, 2026  |  S1 · S11

01

declassify

A cloud workspace
for source-based review

Technical architecture, persistence and measured limits

Kyle Goeckner-Wald  ·  The Catholic University of America

CSC 510 — Fundamentals of Cloud Computing  |  Fall 2026

### Speaker notes and evidence

This is the cloud-computing second iteration of the summer AI 504 — Ethics in Artificial Intelligence project.
The implemented question is narrower than an operational declassification system: can a remotely available,
signed-in workspace preserve source-linked factual assistance and owner-scoped work through a real restart?
The source is in the existing declassify repository under cloud/. The public website is the project entry.
The author is Kyle Goeckner-Wald,
The Catholic University of America. These are December 12, 2026 observations, not a service guarantee.

Evidence (project artifacts; all observations are dated):
[S1] Cloud README / implemented workflow — https://github.com/kagoeckner/declassify/blob/6fde8c5caf72f5527926473d549cb5e3bc8ea28b/cloud/README.md
[S11] Project history and source integration — https://github.com/kagoeckner/declassify/blob/6fde8c5caf72f5527926473d549cb5e3bc8ea28b/HISTORY.md

Teaching scope: unclassified fictional examples only; application roles confer no agency authority.

## 02. Start with a fact the reviewer can check

### Visible slide text

declassify

CSC 510 · Fundamentals of Cloud Computing

Start with a fact the reviewer can check

The cloud hosts shared work; the source remains the basis for the answer.

December 12, 2026  |  S1 · S4 · S10

02

The question

How many transport sorties are reserved for the initial movement, and how many for follow-on support?

6

initial sorties

4

follow-on sorties

Read the source. Verify the draft.
Write a reason.

100 fictional examples · 86 simulated SECRET · 14 simulated TOP SECRET

### Speaker notes and evidence

The active example IC-TRN-20261212-001 says exactly six initial transport sorties and four follow-on sorties.
The analyst can inspect the passage and compare the draft answer. The purpose of this task is evidence
retrieval and persistent accountable work, not proof that the model can determine classification status.
All 100 active source documents are unclassified fictional material carrying simulated SECRET or TOP SECRET
labels: 86 S and 14 TS. Page notices identify them as examples. No real foreign countries, leaders or events
are asserted. Historical source pages and later exercise review packets have distinct roles.

Evidence (project artifacts; all observations are dated):
[S1] Cloud README / implemented workflow — https://github.com/kagoeckner/declassify/blob/6fde8c5caf72f5527926473d549cb5e3bc8ea28b/cloud/README.md
[S4] Dated deployment and restart preservation — https://github.com/kagoeckner/declassify/blob/6fde8c5caf72f5527926473d549cb5e3bc8ea28b/cloud/docs/multi_perspective_review_2026-12-12/validation_summary.md
[S10] Active fictional corpus and saved suggestions — https://github.com/kagoeckner/declassify/blob/6fde8c5caf72f5527926473d549cb5e3bc8ea28b/cloud/docs/document_reviews_2026-12-12/EXAMPLES.md

Teaching scope: unclassified fictional examples only; application roles confer no agency authority.

## 03. From an ethics prototype to a cloud application

### Visible slide text

declassify

CSC 510 · Fundamentals of Cloud Computing

From an ethics prototype to a cloud application

Second iteration of AI 504 — Ethics in Artificial Intelligence.

December 12, 2026  |  S1 · S11

03

Earlier ethics project

Workflow concept and public materials
Human judgment and source traceability
A browser demonstration, not private inference

Cloud implementation

Signed-in FastAPI workspace
Private CPU model and server-side permissions
Persistent, owner-scoped SQLite work

The GitHub Pages project entry leads to the separate HTTPS application on AWS.

### Speaker notes and evidence

The earlier public ethics project demonstrated an analyst workflow and discussed human authority.
The cloud iteration implements authenticated server-side state, a private CPU model and owner-scoped
persistence. The browser-only queue/case routes are now archived notices. The active public website loads
only seven public references when requested, not case data or fake client security/account state.
The existing repository contains both project histories; 39 original cloud commits were preserved.
Do not describe this as a migration of an agency system or customer-accepted product. The screenshot-free
diagram separates GitHub Pages, which provides the public entry/materials, from the actual AWS application.

Evidence (project artifacts; all observations are dated):
[S1] Cloud README / implemented workflow — https://github.com/kagoeckner/declassify/blob/6fde8c5caf72f5527926473d549cb5e3bc8ea28b/cloud/README.md
[S11] Project history and source integration — https://github.com/kagoeckner/declassify/blob/6fde8c5caf72f5527926473d549cb5e3bc8ea28b/HISTORY.md

Teaching scope: unclassified fictional examples only; application roles confer no agency authority.

## 04. One host, three containers, persistent state

### Visible slide text

declassify

CSC 510 · Fundamentals of Cloud Computing

One host, three containers, persistent state

Only the reverse proxy accepts public application traffic.

December 12, 2026  |  S1 · S2 · S4

04

AWS EC2 · one 8 GiB host

Browser

Reviewer

NGINX

Public TLS edge

FastAPI

Private application

vLLM + Qwen

Private CPU inference

HTTPS 443

SQLite · persistent state
Encrypted EBS

Private Docker bridges are separate from AWS subnets.

### Speaker notes and evidence

Browser traffic enters NGINX over public HTTPS 443. NGINX reaches FastAPI on a private Docker frontend bridge.
The application reaches vLLM over a separate private inference bridge; no model or app port is published.
SQLite is an embedded database on a private persistent EBS-backed mount. The recorded EBS volume is encrypted;
this is storage-layer protection, not application-level database encryption. All components share one EC2
host and failure domain. Docker private bridges are not AWS private subnets; the drawing makes no multi-AZ,
managed-database, autoscaling or HA claim. The model key is a mounted secret, never browser state.

Evidence (project artifacts; all observations are dated):
[S1] Cloud README / implemented workflow — https://github.com/kagoeckner/declassify/blob/6fde8c5caf72f5527926473d549cb5e3bc8ea28b/cloud/README.md
[S2] Compose, image pins and deployment runbook — https://github.com/kagoeckner/declassify/blob/6fde8c5caf72f5527926473d549cb5e3bc8ea28b/cloud/deploy/compose.yaml
[S4] Dated deployment and restart preservation — https://github.com/kagoeckner/declassify/blob/6fde8c5caf72f5527926473d549cb5e3bc8ea28b/cloud/docs/multi_perspective_review_2026-12-12/validation_summary.md

Teaching scope: unclassified fictional examples only; application roles confer no agency authority.

## 05. A factual answer crosses controlled boundaries

### Visible slide text

declassify

CSC 510 · Fundamentals of Cloud Computing

A factual answer crosses controlled boundaries

A fixed private endpoint receives selected passages, not an arbitrary browser payload.

December 12, 2026  |  S1 · S3 · S9

05

1

Authenticate

Session + current owner

2

Select context

Passages + limited history

3

Call private model

Fixed API · bounded output

4

Validate and save

Identity · shape · owner

4,096-token context · up to 256 output tokens · no tools or autonomous actions

The reviewer checks the returned fact against the displayed source.

### Speaker notes and evidence

The server checks authenticated identity and current ownership before protected work. It selects source
passages and bounded recent history, treats document text as untrusted data and constructs a fixed
nonstreaming request to /v1/chat/completions. The browser cannot supply a model URL, tool call or raw JSON
request. The app validates model identity, response shape and size before storing/displaying the draft.
Chat currently has a 4096-token context envelope and maximum 256 output tokens; it does not send every page.
The app uses one process-local inference slot. Busy/error handling must not manufacture a successful answer.
The database retains owner-linked conversations and provenance. Source quotes still require interpretation.

Evidence (project artifacts; all observations are dated):
[S1] Cloud README / implemented workflow — https://github.com/kagoeckner/declassify/blob/6fde8c5caf72f5527926473d549cb5e3bc8ea28b/cloud/README.md
[S3] Inference adapter and bounded model request — https://github.com/kagoeckner/declassify/blob/6fde8c5caf72f5527926473d549cb5e3bc8ea28b/cloud/app/inference.py
[S9] Backend controls and capacity limits — https://github.com/kagoeckner/declassify/blob/6fde8c5caf72f5527926473d549cb5e3bc8ea28b/cloud/docs/multi_perspective_review_2026-12-12/backend_security_review.md

Teaching scope: unclassified fictional examples only; application roles confer no agency authority.

## 06. Four kinds of assistance; four different claims

### Visible slide text

declassify

CSC 510 · Fundamentals of Cloud Computing

Four kinds of assistance; four different claims

The UI identifies what produced the help and what it can support.

December 12, 2026  |  S1 · S3 · S10

06

Saved initial recommendation

Source-bound review; deliberately revealed.
No new model request.

Deterministic process checks

Timing, route and authority restrictions.
No semantic certainty score.

Private live factual draft

Qwen uses selected source context.
Verify every claim against the record.

Declared Site help

Application references and navigation.
Not evidence of model quality.

### Speaker notes and evidence

Saved initial suggestions were authored in a ChatGPT session and source/decision-bound by local packaging.
Show suggestions is a deliberate reveal; it does not call the live model or preselect an analyst decision.
These saved reviews include proposed disposition, source passages, references and required checks. A changed
source/decision fingerprint makes a stale review unavailable. Rules enforce process/timing restrictions;
they do not classify the prose or produce calibrated confidence. Private live Qwen chat drafts narrow facts.
Site help is declared application_reference with actual_model_request false, including a workspace question
naming another document; it does not open or read that other document. This separation limits misleading
inference claims. All suggestions remain advisory, with authorized human review and source checks required.

Evidence (project artifacts; all observations are dated):
[S1] Cloud README / implemented workflow — https://github.com/kagoeckner/declassify/blob/6fde8c5caf72f5527926473d549cb5e3bc8ea28b/cloud/README.md
[S3] Inference adapter and bounded model request — https://github.com/kagoeckner/declassify/blob/6fde8c5caf72f5527926473d549cb5e3bc8ea28b/cloud/app/inference.py
[S10] Active fictional corpus and saved suggestions — https://github.com/kagoeckner/declassify/blob/6fde8c5caf72f5527926473d549cb5e3bc8ea28b/cloud/docs/document_reviews_2026-12-12/EXAMPLES.md

Teaching scope: unclassified fictional examples only; application roles confer no agency authority.

## 07. Authorization lives on the server

### Visible slide text

declassify

CSC 510 · Fundamentals of Cloud Computing

Authorization lives on the server

Account roles and ownership control work; they confer no clearance or legal delegation.

December 12, 2026  |  S1 · S9

07

Administrator

Create and revoke accounts
No analyst chatbot
No private-chat read privilege

Regular analyst

Claim available examples
Review source and draft
Own rationale and conversation

Persistent database

Accounts + session digests
Assignments + chat turns
Assessments + audit metadata

Revoke access preserves attribution and work; reassignment is a separate authorized action.

### Speaker notes and evidence

An administrator bootstraps once with python -m app.cli create-admin, then creates/revokes regular accounts.
Passwords use a library-managed hash; raw session tokens are not stored as database session identity.
The server protects owner-scoped source work and chat. Administrators manage accounts but cannot use
analyst chat or read another user's private conversation. Claims/submissions/reassignment/revocation use
transactional rechecks, rather than relying on a disabled button. Revoke disables credentials/sessions,
preserves work and attribution and does not automatically transfer assignments. Administrator exports
contain unredacted source/history; audit checkpoints are relative consistency evidence, not immutable custody.

Evidence (project artifacts; all observations are dated):
[S1] Cloud README / implemented workflow — https://github.com/kagoeckner/declassify/blob/6fde8c5caf72f5527926473d549cb5e3bc8ea28b/cloud/README.md
[S9] Backend controls and capacity limits — https://github.com/kagoeckner/declassify/blob/6fde8c5caf72f5527926473d549cb5e3bc8ea28b/cloud/docs/multi_perspective_review_2026-12-12/backend_security_review.md

Teaching scope: unclassified fictional examples only; application roles confer no agency authority.

## 08. Persistence was checked through an actual restart

### Visible slide text

declassify

CSC 510 · Fundamentals of Cloud Computing

Persistence was checked through an actual restart

A page refresh is not the same test as replacing the application process.

December 12, 2026  |  S4 · S6

08

1

Ask + auto-save

One real factual reply

2

Sign out

Protected reads denied

3

Restart app

Same persistent mount

4

Sign in again

Same saved reply

17 tables: schema and values preserved across the recorded update/restart

Revoked open session: 401     Fresh credentials: 401     Regular account creation: 403

### Speaker notes and evidence

Operator acceptance created separate administrator and regular-user sessions using normal account flow.
One real model result was automatically saved. Logout blocked protected access. An actual application-only
restart changed process/start time, preserved the same persistent mount and all 17 tables' schema/values,
and fresh sign-in retrieved the same reply hash. No new inference was needed to retrieve it.
Regular-user account creation returned 403 with unchanged account count. Revocation denied both the open
session API and fresh credentials. Newly created QA accounts were revoked normally; existing human work
was not reset. These are dated checks on one deployment, not a disaster-recovery or uptime guarantee.

Evidence (project artifacts; all observations are dated):
[S4] Dated deployment and restart preservation — https://github.com/kagoeckner/declassify/blob/6fde8c5caf72f5527926473d549cb5e3bc8ea28b/cloud/docs/multi_perspective_review_2026-12-12/validation_summary.md
[S6] 14 bounded live security assertions — https://github.com/kagoeckner/declassify/blob/6fde8c5caf72f5527926473d549cb5e3bc8ea28b/cloud/docs/multi_perspective_review_2026-12-12/live_security_final.json

Teaching scope: unclassified fictional examples only; application roles confer no agency authority.

## 09. Reproducibility needs source, artifacts and state

### Visible slide text

declassify

CSC 510 · Fundamentals of Cloud Computing

Reproducibility needs source, artifacts and state

Pinned code is useful only when the operating boundary is also checked.

December 12, 2026  |  S1 · S2 · S7

09

Source

Preserved history
Hash-locked requirements

Artifacts

Immutable image digests
Pinned model revision

Runtime

Nonroot users
Read-only roots
Private mounts and networks

State

Protected key and SQLite
Consistent private backups

Credentials, database files and model weights stay outside the repository.

### Speaker notes and evidence

Deployment uses hash-locked Python requirements, immutable container digests and a fixed Qwen model revision
7ae557604adf67be50417f59c2c2f167def9a775. The model has no runtime Internet requirement after provisioning.
Images run as separate nonroot users, read-only root filesystems, dropped capabilities and no-new-privileges.
Model/cache ownership and mounts are verified. Model key, operator credentials, TLS state and runtime database
are outside Git. Versioned configuration templates are not secrets. Reuse initialized live state rather
than reseeding an admin or replacing its database. Consistent backups and a verified shutdown procedure
are described in the runbook. Hash agreement establishes consistency with a reviewed baseline, not supplier
trust or a clean dependency image. Encrypted EBS does not replace access controls, backups or key management.

Evidence (project artifacts; all observations are dated):
[S1] Cloud README / implemented workflow — https://github.com/kagoeckner/declassify/blob/6fde8c5caf72f5527926473d549cb5e3bc8ea28b/cloud/README.md
[S2] Compose, image pins and deployment runbook — https://github.com/kagoeckner/declassify/blob/6fde8c5caf72f5527926473d549cb5e3bc8ea28b/cloud/deploy/compose.yaml
[S7] Dependency triage and residual advisory scope — https://github.com/kagoeckner/declassify/blob/6fde8c5caf72f5527926473d549cb5e3bc8ea28b/cloud/docs/multi_perspective_review_2026-12-12/model_advisory_triage.md

Teaching scope: unclassified fictional examples only; application roles confer no agency authority.

## 10. Finite capacity needs explicit admission

### Visible slide text

declassify

CSC 510 · Fundamentals of Cloud Computing

Finite capacity needs explicit admission

Small shared-host capacity makes overload behavior part of the design.

December 12, 2026  |  S1 · S2 · S3 · S9

10

8 GiB

shared EC2 host

6 GiB model cap · 2 CPUs

Remainder is shared; not a reserved app-memory guarantee.

1 inference slot

Excess model demand is busy.

2 password slots

A separate login resource gate.

20× demand

Design expectation, not a test.

One host remains one failure domain; container separation does not provide high availability.

### Speaker notes and evidence

The selected m7i-flex.large host has 8 GiB RAM. Compose caps model memory at 6 GiB and CPU at two.
The application runs one production worker and admits one inference request. Twenty times simultaneous
model demand is therefore expected to encounter busy responses first; no executed 20-client load test,
throughput, SLA or autoscaling claim is made. The context and output caps bound a request, not total memory.
Two password-hash slots protect a different resource: approximately 128 MiB of Argon2 working memory at
64 MiB each, excluding everything else. Multiple app workers would multiply process-local gates.
Next steps would measure demand and service time, choose bounded queuing/backpressure and isolate services
before adding replicas. SQLite write contention and the single host also need deliberate scaling design.

Evidence (project artifacts; all observations are dated):
[S1] Cloud README / implemented workflow — https://github.com/kagoeckner/declassify/blob/6fde8c5caf72f5527926473d549cb5e3bc8ea28b/cloud/README.md
[S2] Compose, image pins and deployment runbook — https://github.com/kagoeckner/declassify/blob/6fde8c5caf72f5527926473d549cb5e3bc8ea28b/cloud/deploy/compose.yaml
[S3] Inference adapter and bounded model request — https://github.com/kagoeckner/declassify/blob/6fde8c5caf72f5527926473d549cb5e3bc8ea28b/cloud/app/inference.py
[S9] Backend controls and capacity limits — https://github.com/kagoeckner/declassify/blob/6fde8c5caf72f5527926473d549cb5e3bc8ea28b/cloud/docs/multi_perspective_review_2026-12-12/backend_security_review.md

Teaching scope: unclassified fictional examples only; application roles confer no agency authority.

## 11. Two correct answers do not establish model quality

### Visible slide text

declassify

CSC 510 · Fundamentals of Cloud Computing

Two correct answers do not establish model quality

Qwen2.5-0.5B-Instruct · CPU vLLM · two individual full-response observations.

December 12, 2026  |  S1 · S3 · S4 · S8

11

Later recorded request

4.372 seconds
Correct six / four answer

Earlier separate request

28.497 seconds
Correct six / four answer

Broad quality was not accepted.

Earlier 12 outputs: 6 automated-screen passes; 5 source-based agent-review passes.
Invented dates and an incorrect release answer remain documented failures.

### Speaker notes and evidence

Qwen/Qwen2.5-0.5B-Instruct ran in private CPU vLLM, with the same fixed model revision.
One recorded later request took 4.371986122 seconds and a separate earlier request took 28.496528647 seconds.
This is app HTTP submission through the full model response; it excludes startup and prompt construction.
These are not browser end-to-end or first-token timings and cannot be read as a performance improvement
experiment. No average, percentile, accuracy estimate or speedup is defensible from these two requests.
The earlier Dec10 corpus evaluation had 12 actual outputs; six passed an automated screen and five passed
documented source-based agent review. Errors included invented/conflicting dates and an incorrect public-
release answer. Broad model quality remained unaccepted. Agent review is not independent human acceptance.

Evidence (project artifacts; all observations are dated):
[S1] Cloud README / implemented workflow — https://github.com/kagoeckner/declassify/blob/6fde8c5caf72f5527926473d549cb5e3bc8ea28b/cloud/README.md
[S3] Inference adapter and bounded model request — https://github.com/kagoeckner/declassify/blob/6fde8c5caf72f5527926473d549cb5e3bc8ea28b/cloud/app/inference.py
[S4] Dated deployment and restart preservation — https://github.com/kagoeckner/declassify/blob/6fde8c5caf72f5527926473d549cb5e3bc8ea28b/cloud/docs/multi_perspective_review_2026-12-12/validation_summary.md
[S8] Earlier real-model evaluation / unaccepted quality — https://github.com/kagoeckner/declassify/blob/6fde8c5caf72f5527926473d549cb5e3bc8ea28b/cloud/docs/aws_update_2026-12-10/model_execution.json

Teaching scope: unclassified fictional examples only; application roles confer no agency authority.

## 12. Bound expensive work before it reaches a handler

### Visible slide text

declassify

CSC 510 · Fundamentals of Cloud Computing

Bound expensive work before it reaches a handler

Controls address concrete failure paths; they do not certify the whole service.

December 12, 2026  |  S6 · S9

12

Body size

6 MiB at proxy + ASGI

Login admission

2 concurrent password checks

Proxy rate budgets

Login and health have separate limits

Model admission

One generation at a time

Protected mutations

Session · owner · CSRF · transaction

Browser output

Escaped text; no model tool authority

Limits remain: shared NAT, distributed abuse, disk growth and one-host availability.

### Speaker notes and evidence

The proxy and pure-ASGI middleware cap request bodies at six MiB, including malformed/streaming paths,
before form parsing/handler work. NGINX login GET/POST share a 30 requests/minute per-IP budget with burst20;
health has a separate 2/second budget with burst10. The app's nonblocking two-slot password gate rejects
excess work before account lookup. One generation slot bounds live inference admission. Server-side
sessions, CSRF/origin checks, owner rechecks and untrusted-output handling protect distinct boundaries.
The actual R2 bounded live check saw oversized-body 413 before transmitting the body, rate/admission429,
logout401 and role403. Shared NAT, distributed abuse, slow clients, global process memory, disk growth,
missing MFA/enterprise identity and single-host availability remain limits. Do not sum narrow controls
into a general anti-DDoS, constant-timing, penetration-test or whole-system assurance claim.

Evidence (project artifacts; all observations are dated):
[S6] 14 bounded live security assertions — https://github.com/kagoeckner/declassify/blob/6fde8c5caf72f5527926473d549cb5e3bc8ea28b/cloud/docs/multi_perspective_review_2026-12-12/live_security_final.json
[S9] Backend controls and capacity limits — https://github.com/kagoeckner/declassify/blob/6fde8c5caf72f5527926473d549cb5e3bc8ea28b/cloud/docs/multi_perspective_review_2026-12-12/backend_security_review.md

Teaching scope: unclassified fictional examples only; application roles confer no agency authority.

## 13. Dependency review is conditional containment

### Visible slide text

declassify

CSC 510 · Fundamentals of Cloud Computing

Dependency review is conditional containment

Known vulnerable packages remain installed in the pinned model image.

December 12, 2026  |  S7

13

196

installed distributions

89

reviewed source files

37

advisory records

Reviewed route

Nonstreaming chat uses standard-library JSON.

Operating assumptions

Pinned source, launch, cache, mounts and network.

36 distinct issues after alias deduplication. No whole-image or OS certification.

### Speaker notes and evidence

The dated model Python inventory covered196 installed distributions and202 OSV queries. It found37 advisory
records representing36 distinct issues after alias deduplication, in filelock4.2.10, orjson3.13.0 and
setuptools78.1.1. No patched clean image is claimed. Review proved the actual selected nonstreaming chat
success/error route uses FastAPI/Starlette standard-library JSON; orjson is used by other helpers outside
that approved route. Fixed JSON keys alone would not mitigate all native serializer vulnerabilities.
The non-invasive preflight pins89 source files,196 versions, launch/environment/plugin/hosting-hook
assumptions and operator Docker/model observations. It verifies private UID10002 cache ownership/mode0700,
no unexpected symlinks, read-only root/model and internal-only network. It imports no model libraries and
performs no inference. A pass remains conditional: changing serialization, plugins, hooks, endpoints,
mounts or launch settings requires review. OS packages and all possible model endpoints are outside scope.

Evidence (project artifacts; all observations are dated):
[S7] Dependency triage and residual advisory scope — https://github.com/kagoeckner/declassify/blob/6fde8c5caf72f5527926473d549cb5e3bc8ea28b/cloud/docs/multi_perspective_review_2026-12-12/model_advisory_triage.md

Teaching scope: unclassified fictional examples only; application roles confer no agency authority.

## 14. Verification has separate scopes

### Visible slide text

declassify

CSC 510 · Fundamentals of Cloud Computing

Verification has separate scopes

Regression results, live checks and source history answer different questions.

December 12, 2026  |  S4 · S5 · S6 · S11

14

Disposable-state regression suite

1,344 tests + 12 subtests
349.00 seconds
1 optional skip · 1 warning

Separate dated deployment evidence

14 bounded live assertions
17 tables preserved
100 saved reviews still source-bound

Earlier ethics history + all 39 original cloud commits are preserved in declassify.

### Speaker notes and evidence

The curated cloud/ relocation was actually tested:1344 passed,12 subtests passed,1 optional TLS skip,
1 existing deprecation warning,349.00seconds. That is separate from the earlier R2 source suite of the
same count at325.36seconds. Do not add overlapping focused tests or these repeated runs into a new total.
The suite uses disposable state and doubles unless an explicitly selected actual model/host check is run.
Fourteen bounded live security assertions and the actual restart/role/model workflow are separate receipts.
All100 source-bound saved reviews remained available and all17 database tables preserved schema/values.
The existing repository retains earlier ethics work plus all39 genuine original cloud-development commits;
cloud/ is the canonical app and education references it as a submodule. The public source and dated receipts
make implementation, lineage and verification scope available for inspection.

Evidence (project artifacts; all observations are dated):
[S4] Dated deployment and restart preservation — https://github.com/kagoeckner/declassify/blob/6fde8c5caf72f5527926473d549cb5e3bc8ea28b/cloud/docs/multi_perspective_review_2026-12-12/validation_summary.md
[S5] Curated relocation: 1,344 tests + 12 subtests — https://github.com/kagoeckner/declassify/blob/6fde8c5caf72f5527926473d549cb5e3bc8ea28b/cloud/docs/integration_validation_2026-12-12.json
[S6] 14 bounded live security assertions — https://github.com/kagoeckner/declassify/blob/6fde8c5caf72f5527926473d549cb5e3bc8ea28b/cloud/docs/multi_perspective_review_2026-12-12/live_security_final.json
[S11] Project history and source integration — https://github.com/kagoeckner/declassify/blob/6fde8c5caf72f5527926473d549cb5e3bc8ea28b/HISTORY.md

Teaching scope: unclassified fictional examples only; application roles confer no agency authority.

## 15. Keep authority, evidence and acceptance distinct

### Visible slide text

declassify

CSC 510 · Fundamentals of Cloud Computing

Keep authority, evidence and acceptance distinct

The implemented cloud is a class prototype for fictional records.

December 12, 2026  |  S1 · S7 · S8 · S12

15

What the prototype establishes

A real private inference path
Owner-scoped persistent work
Source-linked advice and explicit limits

What still needs validation

Broader model quality and expert review
Measured concurrency and recovery
Compatible dependency remediation

AI-use disclosure

ChatGPT/Codex assisted extensively with construction and saved suggestions.
Private live drafts use Qwen. Kyle remains responsible for verification and final work.

### Speaker notes and evidence

Declassification and public release are separate determinations. Public authorities support process
discussion; they do not approve fictional case outcomes or delegate authority to application roles.
Candidate blackouts are reversible review annotations, not sanitized PDFs. Extensive OpenAI ChatGPT/Codex
assistance supported design, code, tests, research, fictional narratives, saved suggestions and these
academic materials. Live factual drafts use the separate private Qwen service. Local packaging scripts
bound saved reviews to source hashes; they did not manufacture replacement rationale prose.
Kyle is responsible for understanding and checking the work. No independent human customer
study or operational acceptance is asserted. Next work is a locked representative evaluation, qualified
reviewers and measured load/recovery tests, followed by a compatible patched image. Operating procedures
must verify shutdown state and continuing storage/address costs rather than rely on a scheduled timer.

Evidence (project artifacts; all observations are dated):
[S1] Cloud README / implemented workflow — https://github.com/kagoeckner/declassify/blob/6fde8c5caf72f5527926473d549cb5e3bc8ea28b/cloud/README.md
[S7] Dependency triage and residual advisory scope — https://github.com/kagoeckner/declassify/blob/6fde8c5caf72f5527926473d549cb5e3bc8ea28b/cloud/docs/multi_perspective_review_2026-12-12/model_advisory_triage.md
[S8] Earlier real-model evaluation / unaccepted quality — https://github.com/kagoeckner/declassify/blob/6fde8c5caf72f5527926473d549cb5e3bc8ea28b/cloud/docs/aws_update_2026-12-10/model_execution.json
[S12] Public authority catalogue / applicability limits — https://github.com/kagoeckner/declassify/blob/6fde8c5caf72f5527926473d549cb5e3bc8ea28b/cloud/docs/ic_corpus_authority_review_2026-12-12.md

Teaching scope: unclassified fictional examples only; application roles confer no agency authority.

## 16. References and reproducible source

### Visible slide text

declassify

CSC 510 · Fundamentals of Cloud Computing

References and reproducible source

Per-slide source IDs point to the project evidence; speaker notes give complete URLs.

December 12, 2026  |  S1 · S2 · S3 · S4 · S5 · S6 · S7 · S8 · S9 · S10 · S11 · S12

16

Implementation

[S1]  Cloud README

[S2]  Compose + runbook

[S3]  Inference adapter

[S9]  Backend controls

Dated evidence

[S4]  Workflow + persistence

[S5]  Relocation regression result

[S6]  Live security assertions

[S8]  Earlier model failures

Provenance and limits

[S7]  Dependency triage

[S10]  Fictional source index

[S11]  Project history

[S12]  Public authority catalogue

github.com/kagoeckner/declassify  ·  cloud/  ·  publications/cloud_presentation/

### Speaker notes and evidence

These are primary implementation and dated evidence artifacts, not a bibliography asserting independent
validation. Open the source URL to inspect its scope, raw-output exclusions and timestamps. The repository
includes the complete editable build under publications/cloud_presentation. The published deck and PDF
are academic artifacts, distinct from operational authorization. Architecture comes from compose.yaml;
timing/preservation from the dated validation summary; regression results from the independent relocation
receipt; residual package findings from the model triage. The authority catalogue links public primary
process references including Executive Order13526; legal applicability still requires competent review.

Evidence (project artifacts; all observations are dated):
[S1] Cloud README / implemented workflow — https://github.com/kagoeckner/declassify/blob/6fde8c5caf72f5527926473d549cb5e3bc8ea28b/cloud/README.md
[S2] Compose, image pins and deployment runbook — https://github.com/kagoeckner/declassify/blob/6fde8c5caf72f5527926473d549cb5e3bc8ea28b/cloud/deploy/compose.yaml
[S3] Inference adapter and bounded model request — https://github.com/kagoeckner/declassify/blob/6fde8c5caf72f5527926473d549cb5e3bc8ea28b/cloud/app/inference.py
[S4] Dated deployment and restart preservation — https://github.com/kagoeckner/declassify/blob/6fde8c5caf72f5527926473d549cb5e3bc8ea28b/cloud/docs/multi_perspective_review_2026-12-12/validation_summary.md
[S5] Curated relocation: 1,344 tests + 12 subtests — https://github.com/kagoeckner/declassify/blob/6fde8c5caf72f5527926473d549cb5e3bc8ea28b/cloud/docs/integration_validation_2026-12-12.json
[S6] 14 bounded live security assertions — https://github.com/kagoeckner/declassify/blob/6fde8c5caf72f5527926473d549cb5e3bc8ea28b/cloud/docs/multi_perspective_review_2026-12-12/live_security_final.json
[S7] Dependency triage and residual advisory scope — https://github.com/kagoeckner/declassify/blob/6fde8c5caf72f5527926473d549cb5e3bc8ea28b/cloud/docs/multi_perspective_review_2026-12-12/model_advisory_triage.md
[S8] Earlier real-model evaluation / unaccepted quality — https://github.com/kagoeckner/declassify/blob/6fde8c5caf72f5527926473d549cb5e3bc8ea28b/cloud/docs/aws_update_2026-12-10/model_execution.json
[S9] Backend controls and capacity limits — https://github.com/kagoeckner/declassify/blob/6fde8c5caf72f5527926473d549cb5e3bc8ea28b/cloud/docs/multi_perspective_review_2026-12-12/backend_security_review.md
[S10] Active fictional corpus and saved suggestions — https://github.com/kagoeckner/declassify/blob/6fde8c5caf72f5527926473d549cb5e3bc8ea28b/cloud/docs/document_reviews_2026-12-12/EXAMPLES.md
[S11] Project history and source integration — https://github.com/kagoeckner/declassify/blob/6fde8c5caf72f5527926473d549cb5e3bc8ea28b/HISTORY.md
[S12] Public authority catalogue / applicability limits — https://github.com/kagoeckner/declassify/blob/6fde8c5caf72f5527926473d549cb5e3bc8ea28b/cloud/docs/ic_corpus_authority_review_2026-12-12.md

Teaching scope: unclassified fictional examples only; application roles confer no agency authority.
