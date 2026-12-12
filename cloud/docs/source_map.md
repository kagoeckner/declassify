# Implementation and test map

Use this page to follow a feature from its implementation to a focused regression test. The [cloud README](../README.md) provides the setup and architecture; the [deployment runbook](deployment_runbook.txt) provides the operating procedure.

| What to inspect | Implementation starting points | Focused tests |
|---|---|---|
| Application startup and configuration | [main.py](../app/main.py): `_bootstrap` and `lifespan`; [settings.py](../app/settings.py): environment validation and defaults | [test_app.py](../tests/test_app.py), [test_local_settings_health.py](../tests/test_local_settings_health.py) |
| Administrator bootstrap, sessions and case ownership | [cli.py](../app/cli.py): hidden-prompt account commands; [security.py](../app/security.py): password/session helpers; [db.py](../app/db.py): `claim_document` and `assign_document` | [test_admin_cli.py](../tests/test_admin_cli.py), [test_case_access_db.py](../tests/test_case_access_db.py) |
| Analyst recommendation interface | [review.html](../app/templates/review.html): source, form and available options; [review.js](../app/static/review.js): annotations, draft handling and suggestion dialog | [test_analyst_journey_http.py](../tests/test_analyst_journey_http.py), [test_assessment_validation_http.py](../tests/test_assessment_validation_http.py) |
| Saved initial advice and deterministic process checks | [ai_dispositions.py](../app/ai_dispositions.py): source-bound saved reviews; [policy.py](../app/policy.py): `evaluate_document`; [declassification.py](../app/declassification.py): `assessment_block_reason` | [test_ai_dispositions.py](../tests/test_ai_dispositions.py), [test_declassification_timeline.py](../tests/test_declassification_timeline.py) |
| Live document chat and its frontend | [chat.py](../app/chat.py): `make_chat_router`; [inference.py](../app/inference.py): fixed private request and response validation; [chat.js](../app/static/chat.js): conversation, source links and recovery | [test_document_chat_http.py](../tests/test_document_chat_http.py), [test_inference.py](../tests/test_inference.py) |
| Selected source context and reference provenance | [assistant_context.py](../app/assistant_context.py): bounded context preparation; [chat_sources.py](../app/chat_sources.py): document passages; [guidance.py](../app/guidance.py): verified reference snapshots | [test_document_chat_sources.py](../tests/test_document_chat_sources.py), [test_reference_readers.py](../tests/test_reference_readers.py) |
| Persistence, private files and recovery | [db.py](../app/db.py): owner-linked conversations and transactions; [storage.py](../app/storage.py): private paths; [backup.py](../app/backup.py): consistent snapshots and revocation reconciliation | [test_document_chat_db.py](../tests/test_document_chat_db.py), [test_backup.py](../tests/test_backup.py) |
| Request and login resource limits | [request_limits.py](../app/request_limits.py): body handling; [security.py](../app/security.py): login admission gate; [nginx.conf.template](../deploy/nginx.conf.template): proxy limits | [test_request_limits.py](../tests/test_request_limits.py), [test_login_admission_http.py](../tests/test_login_admission_http.py) |
| Container deployment and model boundary | [compose.yaml](../deploy/compose.yaml): services, mounts and private networks; [Dockerfile.app](../deploy/Dockerfile.app): application image; [model_entrypoint.py](../deploy/model_entrypoint.py): pinned serving setup; [check_model_dependency_boundary.py](../scripts/check_model_dependency_boundary.py): conditional preflight | [test_deployment.py](../tests/test_deployment.py), [test_model_dependency_boundary.py](../tests/test_model_dependency_boundary.py) |

## Running checks

Run commands from **`cloud/`**, after installing the documented application/test dependencies:

```sh
.venv/bin/python -m pytest -q --tb=short -p no:cacheprovider
```

The standard suite uses disposable databases and model doubles. It is separate from an actual deployed-service or model evaluation. The [recorded relocation result](integration_validation_2026-12-12.json) and [dated deployment/model validation](multi_perspective_review_2026-12-12/validation_summary.md) describe different checks; neither is a new execution caused by opening this page.

For the current corpus, [check_model_acceptance.py](../scripts/check_model_acceptance.py) defaults to offline source and prompt-budget preparation. Its explicit `--run-real` mode requires a new private output path and makes real private-model requests. [evaluate_ai.py](../scripts/evaluate_ai.py) invokes the configured private-model evaluation and writes a private report. These are separate from the default test suite.

[check_live_deployment.py](../scripts/check_live_deployment.py) performs authenticated, stateful account/answer checks across a separately performed application restart. Use it as a scoped operator exercise against the intended service. The [deployment runbook](deployment_runbook.txt) identifies the required setup and persistent-state boundary. Historical trial sources under [operations/early_trials](../operations/early_trials/README.md) retain their original path assumptions and are not the current installer.

Known model-package advisories and the conditional preflight's scope remain documented in the [dependency triage](multi_perspective_review_2026-12-12/model_advisory_triage.md). Passing a regression or source-bound check does not establish general model quality or whole-system security certification.
