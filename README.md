# declassify

declassify is a cloud-hosted records-review prototype. It brings source documents,
reference material, advisory suggestions and an analyst's reasoning into one
workspace. Reviewers examine fictional historical records, ask questions about
selected source passages and prepare a supported disposition recommendation.
Accounts and persistent history keep work connected to its owner and source.

Finding a fact is only part of a review. The reviewer must check its context,
distinguish advice from evidence and preserve the reasoning behind a recommendation.
The application supports those steps while leaving the decision with the analyst.

**For course review, begin with [START_HERE.md](START_HERE.md).** It gives the
reading order for the requirements, implementation, evidence and course materials.

[Project website and demonstration entry](https://kagoeckner.github.io/declassify/)
· [Application guide](cloud/README.md)
· [Complete repository contents](REPOSITORY_CONTENTS.md)

## Project background

| Iteration | Course | Focus |
| --- | --- | --- |
| First | **AI 504 — Ethics in Artificial Intelligence** | Summer project exploring advisory AI, source checking, analyst explanations and auditability through an example-review workflow. |
| Current | **CSC 510 — Fundamentals of Cloud Computing** | Fall 2026 extension deployed on AWS, with account management, server-enforced access controls, persistent work and private vLLM inference. |

The earlier website and ethics materials remain at the repository root. The
current application lives under [`cloud/`](cloud/). [Attribution](cloud/ATTRIBUTION.md)
and [project history](HISTORY.md) document the reused baseline and preserved
histories. This repository is also linked from `kagoeckner/education` as a Git submodule.

## What the application does

- Presents 100 fictional examples: 86 with simulated SECRET markings and 14 with
  simulated TOP SECRET markings. Foreign countries, leaders, people and events
  in the examples are invented.
- Displays source passages, public references and saved initial advisory reviews
  with their evidence and provenance.
- Provides private model-assisted factual questions and conversations tied to
  the signed-in user and selected source.
- Records analyst recommendations, rationales, candidate blackout annotations
  and review history.
- Lets an administrator create and revoke regular accounts while preserving
  attributed work. Regular users cannot manage accounts.

Saved initial suggestions, live Qwen responses and application **Site help** are
identified separately. Revealing a saved suggestion does not make a new model
request. The analyst checks the source before using advice in a recommendation.

For example, a regular user opens `IC-TRN-20261212-001` and asks:

> How many transport sorties are reserved for the initial movement, and how many
> for follow-on support?

The recorded private-model response correctly identified **six initial sorties
and four follow-on sorties**. The user checks those numbers against the source
and uses the checked fact in a rationale. The conversation and source can be
retrieved after signing in again and after an application restart.

## Architecture

```mermaid
flowchart LR
    Browser[Browser] -->|Public HTTPS 443| Proxy
    subgraph AWS["AWS EC2 host · persistent encrypted EBS"]
        Proxy[NGINX proxy] --> App[Private FastAPI application]
        App -->|Private OpenAI-compatible API| Model[CPU vLLM / Qwen]
        App --> Database[SQLite file on persistent storage]
    end
```

GitHub Pages serves the static project website. One AWS EC2 host runs the
application, private model service and persistent SQLite file. Only the HTTPS
proxy exposes an application
endpoint to the public network; FastAPI and vLLM have no published host ports.
SQLite is an application-owned file on private persistent storage.

The server checks authentication, role and ownership before accepting protected
input or returning saved work. The model key stays on the server. Administrator
privileges do not grant access to another user's private conversations.

The stack uses **Python 3.12+, FastAPI, Jinja2, SQLite, NGINX, Docker Compose and
vLLM**. Private inference uses `Qwen/Qwen2.5-0.5B-Instruct`. The recorded AWS
host is an `m7i-flex.large` with encrypted EBS storage.

Cloud operation provides shared remote access, one private inference service and
persistent work without depending on a reviewer's laptop staying online. The
small model can run locally; shared service operation is the deployment benefit.
Recorded instance/AMI eligibility does not establish remaining account credits
or a zero bill.

## Run locally

Use Python 3.12 or newer. These commands use a POSIX shell and a fresh checkout;
the deployment templates target Linux on `amd64`.

```sh
git clone https://github.com/kagoeckner/declassify.git
cd declassify/cloud
python3 -m venv .venv
.venv/bin/python -m pip install --require-hashes -r requirements-lock.txt

export AEGIS_ENV=cloud
export AEGIS_DEMO_MODE=false
export AEGIS_DATABASE_PATH="$PWD/data/runtime/cloud.db"
export AEGIS_PUBLIC_ORIGIN=http://127.0.0.1:8000
export AEGIS_SECURE_COOKIES=false

.venv/bin/python -m app.cli create-admin
.venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Open `http://127.0.0.1:8000`. The administrator command prompts for a username and
hidden password/confirmation, stores a library-managed password hash and refuses
a second bootstrap when an administrator exists. Preserve an initialized database.
Accounts use username/password credentials, with no email registration or public signup.

The application reads exported settings; it does not automatically load
[`.env.example`](cloud/.env.example). Bundled fictional records and reference
snapshots need no separate data download. Without configured vLLM settings, the
core workspace and saved suggestions work, while live model generation is
unavailable. If testing without a model, clear any inherited `AEGIS_VLLM_BASE_URL`,
`AEGIS_VLLM_API_KEY` and `AEGIS_VLLM_API_KEY_FILE` settings first.

## Verify the account workflow

1. Sign in as administrator and create a regular account. Use a separate browser
   session for that user; administrators do not use the analyst chatbot.
2. Open an authorized example, ask a source-checkable factual question and verify
   an actual private-model response. Check it against the source. Saved suggestions
   and Site help do not establish that inference occurred.
3. Sign out. Both new model input and retrieval of saved results must require authentication.
4. Restart the application with the same persistent database mount, sign in again
   and retrieve the same saved response and source. A page refresh is not a restart.
5. Confirm that regular-user account-management requests are denied and create
   no account, and that another user's private work remains inaccessible.
6. Revoke the QA account normally. Its open session and a fresh login must both
   fail while attributed history remains intact.

## Deploy and operate on AWS

Follow the [deployment runbook](cloud/docs/deployment_runbook.txt) from `cloud/`.
It covers fresh-host preparation, pinned images/model files, private mounts,
permissions, TLS, backups, restart/recovery and shutdown. Use the existing verified
model and persistent state when maintaining an initialized deployment.

The model revision is `7ae557604adf67be50417f59c2c2f167def9a775`.
Container references are in [`image-pins.json`](cloud/deploy/image-pins.json).
Start from [`environment.example`](cloud/deploy/environment.example), keeping
populated settings and the model key in protected operator storage outside the
checkout. Production requires HTTPS and secure cookies.

On a prepared host:

```sh
sudo python3 deploy/render_proxy_config.py --origin https://YOUR_CERT_HOST --output /srv/declassify/nginx.conf
sudo docker compose --env-file /srv/declassify/deployment.env -f deploy/compose.yaml config --quiet
sudo docker compose --env-file /srv/declassify/deployment.env -f deploy/compose.yaml run --rm --no-deps app -m app.cli create-admin
sudo docker compose --env-file /srv/declassify/deployment.env -f deploy/compose.yaml up -d
```

Run the administrator command only for an uninitialized deployment. The hosted
demonstration uses privately assigned accounts and a limited operating window.
Its scheduled stop is **December 13, 2026, at 11:59 a.m. Eastern**; that schedule
does not prove shutdown occurred.

To stop a prepared deployment, using the verified instance identifier:

```sh
sudo docker compose --env-file /srv/declassify/deployment.env -f deploy/compose.yaml stop
aws ec2 stop-instances --instance-ids i-REPLACE_WITH_VERIFIED_INSTANCE_ID
aws ec2 describe-instances --instance-ids i-REPLACE_WITH_VERIFIED_INSTANCE_ID --query 'Reservations[].Instances[].State.Name'
```

Confirm `stopped`. Preserve persistent work; retained storage, snapshots and
chargeable addresses can still incur costs.

## Dependencies and tests

The repository includes direct dependencies, full development/test locks and a
smaller runtime lock used by the application image. From `cloud/`, after setup:

```sh
.venv/bin/python -m pytest -q --tb=short -p no:cacheprovider
.venv/bin/python scripts/check_model_acceptance.py
```

The acceptance helper performs offline source/prompt-budget checks. Tests use
disposable state and model doubles; they do not establish live model quality.
Browser QA has separate [pinned dependencies](cloud/requirements-browser.txt) and
[Chromium setup instructions](cloud/README.md#optional-browser-and-pdf-tooling).
Publication builders have separate [build instructions](publications/).

## Results and evidence

These are dated observations of identified checkpoints. Later documentation
commits do not imply a new deployment or a repeat of the entire test suite.

| Check | Recorded result |
| --- | --- |
| [Relocated-source tests](cloud/docs/integration_validation_2026-12-12.json) | 1,344 tests and 12 subtests passed; one optional TLS skip and one existing test-client deprecation warning. |
| [Deployment and preservation](cloud/docs/multi_perspective_review_2026-12-12/final_deployment.json) | R2 deployed December 12 at 16:21 UTC, preserving schema and every row across 17 tables. |
| [Deployed security checks](cloud/docs/multi_perspective_review_2026-12-12/live_security_final.json) | Fourteen bounded checks passed, including HTTPS, private-port boundaries, request limits and login admission. |
| [Actual model workflow](cloud/docs/multi_perspective_review_2026-12-12/validation_summary.md) | The correct six/four answer took 4.371986122 seconds from app HTTP submission through the complete response. The same saved reply was retrieved after an actual app-only restart. |
| [Repository packaging review](docs/repository_package_2026-12-12.json) | Source/dependency/deployment completeness and retained-history exclusion checks. |

The timing excludes startup and prompt preparation; it is not first-token
latency or a general benchmark. A separate earlier request took 28.496528647 seconds.
The [validation summary](cloud/docs/multi_perspective_review_2026-12-12/validation_summary.md)
and [course requirement matrix](cloud/docs/multi_perspective_review_2026-12-12/professor_requirements_matrix.md)
identify the evidence and its scope.

At twenty times model demand, the expected first bottleneck is CPU inference.
One application process admits one generation and returns HTTP 429 for concurrent
excess. The model has a 6 GiB cap on an 8 GiB shared host. This explains the
admission-control decision; no twenty-client load test or autoscaling result is
claimed. Application, model and database share one host failure domain.

## Materials and repository layout

| Material | Links |
| --- | --- |
| Cloud computing paper | [PDF](assets/publications/declassify-cloud-computing-paper.pdf) · [Word](assets/publications/declassify-cloud-computing-paper.docx) |
| Cloud computing presentation | [PowerPoint](assets/publications/declassify-cloud-computing-presentation.pptx) · [PDF](assets/publications/declassify-cloud-computing-presentation.pdf) |
| Earlier ethics materials | [Paper](assets/publications/declassify-ethics-paper.pdf) · [Presentation](assets/publications/declassify-technical-presentation.pdf) |
| Build sources and graphics | [`publications/`](publications/) |
| Development history | [`PROJECT_HISTORY.txt`](PROJECT_HISTORY.txt), a dated commit/push snapshot; Git contains subsequent commits. |

The website's video button is a placeholder for a future walkthrough. No local
recording is included in this repository.

| Path | Contents |
| --- | --- |
| [`cloud/app/`](cloud/app/) | Application, access controls, database logic, model adapter and interface |
| [`cloud/data/`](cloud/data/) | Fictional records, reference snapshots and source-bound initial reviews |
| [`cloud/deploy/`](cloud/deploy/) | Docker, Compose, NGINX, image/model pins and operating templates |
| [`cloud/tests/`](cloud/tests/) and [`cloud/scripts/`](cloud/scripts/) | Tests, setup, acceptance and preservation tools |
| [`cloud/docs/`](cloud/docs/) | Curated requirement, deployment, validation and domain evidence |
| [`cloud/operations/early_trials/`](cloud/operations/early_trials/) | Historical trial helpers and their original path assumptions |
| `index.html`, [`assets/`](assets/) and [`data/`](data/) | Static project website |

The [complete contents index](REPOSITORY_CONTENTS.md) provides individual dependency,
configuration and evidence paths.

## Private files and operating limits

Real credentials, private keys, populated environment files, runtime databases
and backups/sidecars, browser authentication state and local recordings/audio/
captions remain outside Git. Configuration examples contain placeholders. Schema
and initialization code are included; initialized account/session/work records
are not. [Ignore rules](.gitignore) and [evidence curation](cloud/docs/CURATION.md)
describe the boundary. Virtual environments and model weights are provisioned
separately. Existing local private files are preserved.

The records are unclassified fictional examples. Simulated markings, software
roles and reference matches do not establish clearance or agency authority.
Candidate blackout annotations do not sanitize the original PDF; exports retain
source content.

The small model can invent facts. Earlier evaluation found incorrect dates and
an incorrect release answer; broad model quality remains unaccepted and
experimental guidance comparisons remain disabled. The model environment retains
37 advisory records representing 36 issues. Its reviewed containment is conditional
on the configured workflow, and vulnerable packages remain installed. See
[`SECURITY.md`](cloud/SECURITY.md) and the
[model dependency assessment](cloud/docs/multi_perspective_review_2026-12-12/model_advisory_triage.md).

## AI use and prior work

OpenAI ChatGPT/Codex assisted extensively with design, implementation, tests,
documentation, research, fictional examples and saved initial reviews. Those
reviews were authored during the ChatGPT session; scripts bind and validate their
sources. Runtime factual assistance uses the separate private Qwen/vLLM service.
Deterministic checks and Site help have different roles.

The earlier AI 504 work is reused and extended with [baseline attribution](cloud/ATTRIBUTION.md).
Kyle is responsible for understanding the implementation, checking outputs and
the final submitted explanation. This repository supplies source, history and
materials; it does not assert a course-platform or video submission.
