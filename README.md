# declassify — cloud records-review prototype

A records reviewer needs to find a fact, keep its source and uncertainty in view,
and record a supported recommendation. This prototype brings those steps into a
signed-in workspace using fictional historical records. For example, a user asks
**“How many transport sorties are reserved for the initial movement, and how many
for follow-on support?”** The private model returns **six initial sorties and
four follow-on sorties**. The user checks the displayed source passage and uses
the checked fact in their own rationale. The conversation is saved automatically
with its owner and source, ready to retrieve after signing in again.

This is the **second iteration of declassify**, developed for
**CSC 510 — Fundamentals of Cloud Computing** in Fall 2026. It extends the earlier
**AI 504 — Ethics in Artificial Intelligence** summer project, whose
public website, paper, presentation and historical demonstration assets remain
at the repository root. The cloud iteration adds the AWS application, persistent
accounts and owned work, server-side access controls and private vLLM inference.
[Baseline attribution](cloud/ATTRIBUTION.md) identifies the reused application
and its original source manifest.

## Repository and public project

| Location | Purpose |
| --- | --- |
| [`index.html`](index.html), [`assets/`](assets/) and [`data/`](data/) | Existing public project website and its static assets. |
| [`cloud/`](cloud/) | Cloud application source, tests, dependency locks, deployment configuration and curated evidence. |
| [`HISTORY.md`](HISTORY.md) | Preserved website/cloud development histories and the repository integration. |
| [`PROJECT_HISTORY.txt`](PROJECT_HISTORY.txt) | Chronological project commits, change summaries and verified push/remote-publication records. |
| [`cloud/README.md`](cloud/README.md) | Full application setup, model/settings instructions, account workflow, verification and shutdown. |
| [`cloud/SECURITY.md`](cloud/SECURITY.md) | Security boundaries, implemented controls and remaining limits. |
| [`cloud/operations/early_trials/`](cloud/operations/early_trials/) | Preserved early AWS/model-trial helper source, with its original path assumptions and a historical-use notice. |

The [repository contents index](REPOSITORY_CONTENTS.md) maps the complete
application, dependency locks, deployment configuration, instructions and relevant
evidence to their exact paths. Dependencies are installed from the included
requirements and pinned image/model references; virtual environments and model
weights are provisioned separately.

Actual credentials, database files and sidecars, private operator state, and local
recordings/captions stay outside Git. Only placeholder configuration and curated
evidence are published. The database schema and initialization code are included;
the initialized database and its account/session/work records are not.

Open the [public project entry](https://kagoeckner.github.io/declassify/#/project)
for the existing website and the temporary AWS demonstration entry. GitHub Pages
serves the static website; it does not run the application, database or model.
Cloud accounts are supplied privately by the operator, with no public signup or
published credentials. Recordings and private QA captures remain local and are
not published here.

The current cloud course materials are the
[technical paper](assets/publications/declassify-cloud-computing-paper.pdf),
[presentation PDF](assets/publications/declassify-cloud-computing-presentation.pdf)
and [editable PowerPoint](assets/publications/declassify-cloud-computing-presentation.pptx).
Their reproducible sources are under [`publications/`](publications/).
The landing page provides separate links for the earlier ethics materials and a
placeholder for a future cloud video walkthrough.

## Architecture and cloud contribution

```mermaid
flowchart LR
    B[Browser] -->|Public HTTPS 443| P[NGINX proxy]
    subgraph AWS[One AWS EC2 host]
        P --> A[Private FastAPI application]
        A -->|Private OpenAI-compatible request| M[CPU vLLM / Qwen]
        A --> D[SQLite on persistent encrypted EBS]
    end
```

The application checks the session, role and document ownership before preparing
model input or returning saved work. Only the HTTPS proxy is a public application
endpoint. FastAPI and vLLM have no published host ports; SQLite is a private
persistent database file. The model credential stays on the server.

The cloud provides shared remote access, one private inference service and
persistent work without requiring a reviewer's laptop to stay online. This small
model could run locally; cloud deployment is useful for shared service operation
and storage rather than a claim that local inference is impossible. The recorded
host is an `m7i-flex.large`; actual instance-type and AMI eligibility were checked.
Free Tier eligibility does not establish an account's remaining credits or a
zero bill. The application guide documents the resource and shutdown boundaries.

## Setup and the required account workflow

Follow [`cloud/README.md`](cloud/README.md) and the
[deployment runbook](cloud/docs/deployment_runbook.txt) for the pinned model,
images, persistent mounts, TLS, environment placeholders and protected key files.
The model is `Qwen/Qwen2.5-0.5B-Instruct`, pinned to revision
`7ae557604adf67be50417f59c2c2f167def9a775`. Deployment settings start from
[`cloud/deploy/environment.example`](cloud/deploy/environment.example); actual
secrets and runtime databases belong outside the repository.

On a prepared host, the exact one-time administrator setup through Compose is:

```sh
cd cloud
sudo docker compose --env-file /srv/declassify/deployment.env -f deploy/compose.yaml run --rm --no-deps app -m app.cli create-admin
```

The implemented command, `python -m app.cli create-admin`, prompts for a username
and hidden password/confirmation, stores the administrator role and a password
hash, and refuses a second bootstrap when an administrator exists. Do not reset
an existing database to repeat setup. The application guide also gives the local
Python-environment invocation and the complete start/stop commands.

An administrator creates a regular account. In a separate browser session, the
regular user signs in, opens an example, asks the factual question and checks the
answer against the source. Chat is recorded automatically. After logout, model
input and saved-result access require authentication. A returning user can
retrieve the same saved result after an actual application restart. Regular users
are denied account-management actions on the server. **Revoke access** disables
the selected user's credentials and existing sessions while retaining attributed
history; an open session and a fresh login are checked separately.

## Observed deployment and design decision

The [December 12 validation summary](cloud/docs/multi_perspective_review_2026-12-12/validation_summary.md)
links the current deployed checkpoint and its limits:

| Evidence | Recorded result |
| --- | --- |
| [Final deployment](cloud/docs/multi_perspective_review_2026-12-12/final_deployment.json) and [preservation](cloud/docs/multi_perspective_review_2026-12-12/final_preservation.json) | Final R2 application deployed at 16:21 UTC; exact pre/post preservation of schema and every row in 17 tables. Existing credentials and work were preserved. |
| Actual private-model workflow, summarized in the validation record | The six/four response took **4.371986122 seconds** from application HTTP submission through the complete model response. Startup and prompt preparation are excluded. The same saved reply/source was retrieved after a real app-only restart. This is one observation, not a performance guarantee. |
| [Final validation](cloud/docs/multi_perspective_review_2026-12-12/final_validation.json) | **1,344 tests and 12 subtests passed**, with one optional local TLS test skipped and one test-client deprecation warning. |
| [Final deployed security checks](cloud/docs/multi_perspective_review_2026-12-12/live_security_final.json) | Fourteen checks passed, including bounded login admission, request limits, HTTPS, private-port boundaries and access behavior. This is not a comprehensive penetration test. |

The expected first bottleneck at twenty times demand is private CPU inference.
The application admits one model generation per process and returns HTTP 429 for
concurrent excess, instead of accumulating an unbounded queue. The model has a
6 GiB memory cap on an 8 GiB host. This explains a resource decision; it is not a
completed twenty-client load test. Application, model and SQLite share one host
failure domain, so the prototype does not provide high availability.

The AWS demonstration is scheduled to stop **Sunday, December 13, 2026, at
11:59 a.m. Eastern**. A scheduled stop is not proof that shutdown occurred.
The application guide explains how to stop containers and the EC2 instance,
confirm its state and preserve persistent work. The static website and source
instructions remain separate from temporary AWS availability.

## Example, model and authority boundaries

The active collection has **100 explicitly labelled examples: 86 simulated SECRET
and 14 simulated TOP SECRET**. Foreign countries, leaders, people and events are
invented; no actual classified material is used. Saved initial AI suggestions
are precomputed, source-bound reviews. Live Qwen chat is a separate service, and
replies labelled **Site help** declare when no model was called. The analyst
records their own recommendation. Software roles, public reference links and
matching quotations do not grant classification or public-release authority.
Candidate blackouts are annotations; exports retain original source content.

One correct factual answer does not establish broad model quality. Earlier
evaluation found invented facts and an incorrect release answer, and broader
model quality remains unaccepted. Experimental model guidance stays disabled.

The [model-dependency assessment](cloud/docs/multi_perspective_review_2026-12-12/model_advisory_triage.md)
and [live guard](cloud/docs/multi_perspective_review_2026-12-12/model_boundary_live.json)
retain **37 advisory records** across the actual model environment. The guard
checked 196 installed distributions and 89 reviewed source files. Its result is
conditional containment for the configured nonstreaming chat workflow;
vulnerable packages remain installed and the model image was not patched. This
does not certify every endpoint, the host/container OS or an authorized IC
environment. TLS and encrypted storage do not establish that authorization.

## AI use and prior work

OpenAI ChatGPT/Codex assisted extensively with design, implementation, tests,
documentation, public-source research, fictional example narratives and initial
suggested dispositions. The saved initial reviews were authored during the
ChatGPT session; scripts bind and validate their sources and evidence rather than
manufacturing review prose. Runtime factual assistance uses the separate private
Qwen/vLLM deployment. Deterministic process checks and Site help are distinct from
both kinds of model output.

The earlier Ethics 504 project is reused and extended, as identified in
[`cloud/ATTRIBUTION.md`](cloud/ATTRIBUTION.md). Kyle is responsible for
understanding the design, reviewing outputs, account/budget decisions and the
final submitted explanation. These disclosures describe the construction and
runtime roles without claiming independent human acceptance or agency approval.
