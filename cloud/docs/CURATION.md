# Source snapshot and evidence curation

This `cloud/` tree is the curated cloud application in the canonical declassify project. Original source, standalone Git history, local runtime/private state and all user-retained materials remain unchanged outside this tree. The repository integration preserves the existing 39 cloud commits and earlier project history; [the root history notes](../../HISTORY.md) identify its actual merge and source checkpoints.

## Included

- Complete current `app/`, `tests/`, `data/`, `requirements*`, `pyproject.toml`, `deploy/` and `scripts/` source, with current code/test/data bytes unchanged. Frozen synthetic PDFs, saved reviews, reference snapshots and archived exercise editions retain their exact bindings.
- Original baseline attribution/hash checks and selected readable current-document/review exports.
- Selected sanitized deployment, preservation, live-security, model-boundary, source-domain and public-code publication evidence. It is dated evidence, not a new execution.
- A separate relocation test result derived from the coordinator's actual private pytest log. It does not relabel the earlier R2 source/deployment tests.
- Current proposal, architecture, commands, course requirement/status map, customer/security limits and explicit AI-use/reuse disclosure.
- Historical early-trial source, when present under `operations/early_trials/`, has a separate origin manifest and remains distinct from supported `deploy/` operations. It contains no operator state or capture payload.

## Excluded and retained locally

Git metadata, virtual environments, caches, credentials, environment secrets, databases/WAL/SHM files, operator/session/account state, runtime logs, model weights, redundant archives and unselected historical review journals are not part of this source package. No video, audio, subtitle, recording frame, screenshot or raw recording/report payload is included. The narration script and recording plan remain local; a finished accessible video remains outstanding. Original local deliverables were not deleted.

The original complete course assignment/recordings remain in the education workspace. The requirement map paraphrases the written final without republishing that material. Old preparation and interrupted/failed logs are not relabeled as successful results or silently replaced.

## Explicit metadata curation

`final_preservation.json` removes two private filesystem pointers; `final_validation.json` removes raw-log path fields; `frontend_code_live.json` removes screenshot path fields. Each copied JSON declares `_curation`, the original source SHA-256, omitted fields and rationale. Factual result fields are unchanged.

`model_advisory_triage.json` retains all 37 matched advisory records, categories, ranges, aliases, bases and public URLs, but removes redundant raw upstream payload pointers and the local fixture-log pointer. Its own curation metadata identifies the original source checksum. Vulnerable packages remain installed; no advisory-free image claim is made.

Curated prose replaces obsolete recording/local-only links and old deferred-history wording. The original public-site receipts retain their dated checkpoint 31d5d8524fa16a66b479507ccb5fd8c9e44a3008; root Git history records the subsequent integration and publication work. Review indexes and current deliverable-status updates do not alter those receipts. Source code, tests, source PDFs, dependency locks, deployment and application configuration are not functionally edited.

## Verification

The full relocated suite passed 1,344 tests and 12 subtests, with one skip and one warning, in 349.00 seconds; see [the integration result](integration_validation_2026-12-12.json). Raw logs remain local. Local file links are checked without network requests. Active PDF/review and runtime/test/data hashes are compared with the untouched original; the private integration manifest lists every retained file and every source exclusion. These checks do not establish new deployment acceptance, general model quality or completion of the video deliverable.

Original pre-integration raw-log SHA-256 values (files not included):

- `final_pytest.txt`: `130ebf98b79320d9acc03cb0027e83bcc79f54b19d9eb00366ccc218dde94147`

- `security_nontest_final.txt`: `ee9f7d8b9e3aa7e614ab15a087761a56bb92cd7ed4f0d062d0a617e109f3854f`
