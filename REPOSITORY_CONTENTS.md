# Application, deployment and evidence index

This repository contains the complete source package for the cloud iteration of
declassify, together with the earlier public website and both courses' materials.
Run application commands from `cloud/`; the repository root is the static website.

For an ordered course review, use [`START_HERE.md`](START_HERE.md). This file is
the complete path inventory. The [source map](cloud/docs/source_map.md) connects
the main application concepts to code/tests, and the
[evidence index](cloud/docs/README.md) groups current results and earlier trials.

| Included component | Location |
| --- | --- |
| Application routes, database/schema logic, access controls, model adapter, templates and static files | [`cloud/app/`](cloud/app/) |
| Fictional example documents, archived editions, public references and source-bound initial reviews | [`cloud/data/`](cloud/data/) |
| Runtime dependencies | [`requirements.txt`](cloud/requirements.txt) and hash-locked [`requirements-runtime-lock.txt`](cloud/requirements-runtime-lock.txt) |
| Development/test dependencies and Python settings | [`requirements-dev.txt`](cloud/requirements-dev.txt), [`requirements-lock.txt`](cloud/requirements-lock.txt) and [`pyproject.toml`](cloud/pyproject.toml) |
| Optional browser QA dependencies and browser setup | [`requirements-browser.txt`](cloud/requirements-browser.txt) and [tooling instructions](cloud/README.md#optional-browser-and-pdf-tooling) |
| Docker build, Compose services, NGINX template, model startup, health checks and operating units | [`cloud/deploy/`](cloud/deploy/) |
| Image/model identities and dependency provenance | [`image-pins.json`](cloud/deploy/image-pins.json), [`dependency-provenance.json`](cloud/deploy/dependency-provenance.json) and the [deployment runbook](cloud/docs/deployment_runbook.txt) |
| Configuration placeholders | [`cloud/.env.example`](cloud/.env.example), [`environment.example`](cloud/deploy/environment.example) and [`operations.example.json`](cloud/deploy/operations.example.json) |
| Administrator bootstrap, source checks, backup tools and evaluation helpers | [`cloud/scripts/`](cloud/scripts/) and [`cloud/app/cli.py`](cloud/app/cli.py) |
| Disposable-state automated tests | [`cloud/tests/`](cloud/tests/) |
| Setup, account workflow, deployment, restart/recovery, verification and shutdown instructions | [`cloud/README.md`](cloud/README.md), [deployment runbook](cloud/docs/deployment_runbook.txt) and [`SECURITY.md`](cloud/SECURITY.md) |
| Earlier standalone AWS/model-trial source and origin manifest | [`cloud/operations/early_trials/`](cloud/operations/early_trials/) |
| Cloud paper, presentation, editable documents, graphics and build sources | [`publications/`](publications/) and [`assets/publications/`](assets/publications/) |
| Project lineage, source attribution and genuine development history | [`HISTORY.md`](HISTORY.md), [`cloud/ATTRIBUTION.md`](cloud/ATTRIBUTION.md) and [`PROJECT_HISTORY.txt`](PROJECT_HISTORY.txt) |

## Relevant evidence

The evidence records identify their source/deployment checkpoint and test scope.
They describe completed checks rather than claiming that every later checkout
was redeployed or rerun.

- [Course requirement and evidence matrix](cloud/docs/multi_perspective_review_2026-12-12/professor_requirements_matrix.md) and [backend teaching evidence](cloud/docs/multi_perspective_review_2026-12-12/course_backend_evidence.md).
- [Validation summary](cloud/docs/multi_perspective_review_2026-12-12/validation_summary.md), [structured test result](cloud/docs/multi_perspective_review_2026-12-12/final_validation.json) and [relocated-source test result](cloud/docs/integration_validation_2026-12-12.json).
- [Deployment identity](cloud/docs/multi_perspective_review_2026-12-12/final_deployment.json), [preservation comparison](cloud/docs/multi_perspective_review_2026-12-12/final_preservation.json) and [deployed security checks](cloud/docs/multi_perspective_review_2026-12-12/live_security_final.json).
- [Model dependency assessment](cloud/docs/multi_perspective_review_2026-12-12/model_advisory_triage.md), [live containment checks](cloud/docs/multi_perspective_review_2026-12-12/model_boundary_live.json) and [customer evaluation limits](cloud/docs/multi_perspective_review_2026-12-12/customer_evaluation_boundaries.md).
- [Evidence curation and provenance](cloud/docs/CURATION.md) and [paper/presentation validation](publications/VALIDATION.md).
- [Repository packaging review](docs/repository_package_2026-12-12.json): source/dependency/configuration completeness, retained-history exclusions and ignore-rule checks.

## Private files remain local

The repository includes schema/initialization code and fictional seed data, so a
new installation can create its own database. It does not include an initialized
runtime database, its backups, WAL/SHM/journal files, runtime account/password hashes,
sessions, saved private work or raw operator exports.

Real passwords, API/cloud credentials, private keys, populated environment files,
browser authentication state, and local recordings/audio/captions are excluded.
Configuration examples contain placeholders. Curated JSON evidence contains
results and provenance, rather than database rows or credential payloads.
The [ignore rules](.gitignore) cover those private file types and directories;
they do not remove already-tracked files, so tracked content and retained Git
history are checked separately before publication.

Install dependencies using the supplied requirements and pinned images/model
revision. Virtual environments, installed package caches and downloaded model
weights remain outside Git. A reviewer can follow the [application instructions](cloud/README.md)
without receiving the operator's credentials or persistent work. Existing local
credentials, databases and recordings are preserved; packaging does not reset,
move or delete them.
