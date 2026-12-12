# Cloud application evidence

Begin with the repository's [course review guide](../../START_HERE.md). Use this
directory to inspect the supporting evidence, and the [source map](source_map.md)
to connect a concept to its implementation and tests.

## Primary course and deployment evidence

| Open | Contents |
| --- | --- |
| [Written requirements matrix](multi_perspective_review_2026-12-12/professor_requirements_matrix.md) | Requirement-by-requirement implementation, evidence and remaining deliverable status. |
| [Validation summary](multi_perspective_review_2026-12-12/validation_summary.md) | Dated deployment, real-model/account/restart checks, test results and limitations. |
| [Backend course concepts](multi_perspective_review_2026-12-12/course_backend_evidence.md) | How authentication, persistence, protocols, deployment and resource decisions appear in the backend. |
| [December 12 result files](multi_perspective_review_2026-12-12/README.md) | Deployment identity, preservation, test, live-security and model-boundary receipts, grouped by purpose. |
| [Relocated-source test result](integration_validation_2026-12-12.json) | Separate verification of the curated `cloud/` source package. |
| [Deployment runbook](deployment_runbook.txt) | Fresh-host and initialized-host operation, administrator setup, TLS, model/image pins, backups and shutdown. |

## Source examples, provenance and limitations

- [Active document index](document_reviews_2026-12-12/EXAMPLES.md),
  [saved reviews](document_reviews_2026-12-12/ai_suggested_dispositions.md) and
  [source-binding validation](document_reviews_2026-12-12/binding_validation.json).
- [Public-authority catalogue](ic_corpus_authority_review_2026-12-12.md) and
  [document preparation/completion summary](documents_resume_2026-12-12.md).
- [Model dependency assessment](multi_perspective_review_2026-12-12/model_advisory_triage.md),
  [conditional live guard](multi_perspective_review_2026-12-12/model_boundary_live.json)
  and [customer evaluation boundaries](multi_perspective_review_2026-12-12/customer_evaluation_boundaries.md).
- [Security guide](../SECURITY.md) and [included/excluded evidence](CURATION.md).

## Earlier checkpoints and historical trials

| Record | Historical scope |
| --- | --- |
| [Baseline checks](baseline_checks.json) and [baseline source manifest](baseline_source_manifest.json) | Reused application baseline. These describe the original copy, not the current modified application. See [attribution](../ATTRIBUTION.md). |
| [December 2 model trial](model_trial_2026-12-02.json) | Earlier standalone model proof and synthetic input; not the later integrated application. |
| [December 10 model evaluation](aws_update_2026-12-10/model_execution.json) | Earlier actual model outputs, including failures. Later correct narrow answers do not reverse the broader quality findings. |
| [Early-trial helper source](../operations/early_trials/README.md) | Preserved original helpers and their old path assumptions; use the current runbook for supported deployment steps. |

Historical files remain at stable paths so provenance, tests, pinned citations
and earlier instructions continue to resolve. Current review instructions are
the application README and deployment runbook. Raw private captures/logs remain
local; records here are curated results, not database or credential payloads.
