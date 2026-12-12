# Start here — CSC 510 project review

**declassify** is the Fall 2026 project for **CSC 510 — Fundamentals of Cloud
Computing**. It extends the earlier **AI 504 — Ethics in Artificial Intelligence**
project. The current cloud application is in `cloud/`; the repository root also
serves the public project website.

## Suggested review order

| Step | Open | What to review |
| --- | --- | --- |
| 1. Purpose and design | [Project README](README.md) | User/problem, concrete input/output example, AWS architecture and cloud value. |
| 2. Course requirements and results | [Requirements matrix](cloud/docs/multi_perspective_review_2026-12-12/professor_requirements_matrix.md), then [validation summary](cloud/docs/multi_perspective_review_2026-12-12/validation_summary.md) | Account roles, actual private inference, logout, ownership, restart/retrieval, revocation, operational measurement and limits. |
| 3. Implementation | [Source map](cloud/docs/source_map.md) | Follow a request through the routes, authentication, inference and persistence code, with related tests. |
| 4. Reproduction | [Application guide](cloud/README.md) and [deployment runbook](cloud/docs/deployment_runbook.txt) | Dependency installation, exact administrator bootstrap, model/image pins, configuration placeholders, deployment and shutdown. |
| 5. Technical explanation | [Cloud paper](assets/publications/declassify-cloud-computing-paper.pdf) and [cloud presentation](assets/publications/declassify-cloud-computing-presentation.pdf) | Design decisions, diagrams, recorded results and tradeoffs. [Editable files and build sources](publications/README.md) are included. |
| 6. Development progression | [History notes](HISTORY.md), [readable commit/push snapshot](PROJECT_HISTORY.txt) and [Git history](https://github.com/kagoeckner/declassify/commits/main/) | Genuine earlier work, cloud development, integration and later revisions. The text log identifies its cutoff; Git contains subsequent commits. |

## Where the files are

| Location | Purpose |
| --- | --- |
| [`cloud/app/`](cloud/app/) | Current application and interface. |
| [`cloud/deploy/`](cloud/deploy/) and `cloud/requirements*.txt` | Deployment configuration, immutable pins and dependency files. |
| [`cloud/tests/`](cloud/tests/) and [`cloud/scripts/`](cloud/scripts/) | Automated tests, setup, acceptance and preservation tools. |
| [`cloud/data/`](cloud/data/) | Fictional examples, reference snapshots and source-bound initial reviews. |
| [`cloud/docs/`](cloud/docs/README.md) | Evidence grouped by implementation, validation, domain material and historical trials. |
| [`publications/`](publications/README.md) | Current paper/presentation downloads, editable files, graphics and build sources. |
| [`docs/`](docs/README.md) | Repository packaging receipt and machine-readable history provenance. |
| `index.html`, [`assets/`](assets/) and [`data/`](data/) | Public static website and its assets. |

Use the [complete contents index](REPOSITORY_CONTENTS.md) for individual file paths.
Clone this repository directly for review; the `education` submodule link is a
parent-workspace reference.

## Evidence and deliverable status

The repository includes the complete application, dependencies, deployment
configuration, documentation and curated evidence. Structured results retain
their original dates and checkpoints. Older trials are identified in the
[evidence index](cloud/docs/README.md); model failures and remaining limitations
remain relevant even when later narrow factual checks succeeded.

The five-minute video's narration script and recording plan are prepared locally.
Recording, assembly and an accessible final video link remain outstanding. The
website's video button is a placeholder. Brightspace submission is not asserted.

The hosted demonstration uses assigned accounts during its operating window.
Its scheduled stop is December 13, 2026, at 11:59 a.m. Eastern. Dated deployment
results are evidence of those checks, rather than a promise of continuing service.

Credentials, runtime databases, browser state and raw recordings remain local.
Only fictional examples, placeholder configuration and curated results are in
Git. [Security limits](cloud/SECURITY.md), [curation](cloud/docs/CURATION.md) and
the README's [AI-use/reuse disclosure](README.md#ai-use-and-prior-work) explain
the relevant boundaries.
