# Explain and verify the backend

Use only fictional bundled examples and isolated operator-authorized accounts. This runbook describes the workflow; it does not claim a new deployment check or authorize touching an existing user's work.

A browser reaches NGINX by public HTTPS. FastAPI checks identity and document ownership, builds bounded selected source references and calls private vLLM with the pinned Qwen revision. The returned draft is journaled in persistent SQLite with its owner, source and timing. Returning users must authenticate and still have access. Current chat saves automatically; older factual forms have a separate explicit-save path.

1. On a new isolated database, run `python -m app.cli create-admin` in its configured host/container environment. Use hidden prompted credentials; a second administrator must be refused. Do not reset the shared deployment for a demonstration.
2. Administrator creates a uniquely named regular account. Sign in as it in a separate browser session and open an authorized example.
3. Ask a narrow source-checkable factual question. Check actual model/revision, returned draft and source; preserve wrong results rather than substituting a double. Saved initial advice and Site help are different artifacts.
4. Log out and verify both new model input and owned-result reads require authentication.
5. Restart the actual app with the same persistent database mount. Verify independent process/start identity, then sign in again and retrieve the exact saved result. Do not restore an old backup or substitute a browser refresh.
6. Verify a regular-user account-create request is denied without creating an account. Check cross-owner and administrator access to the private conversation separately.
7. Revoke only the isolated QA account through normal administrator controls. Its existing session and fresh credentials must both fail. Preserve attribution and assignments/history rather than resetting work.

Dated checks and the narrow six/four response are summarized in [validation](validation_summary.md); raw private operator and recording material is excluded. No video work/submission is part of this snapshot.

Explain the single-host tradeoff: private services and shared persistence simplify the class prototype, while one inference slot, six-GiB model allowance and embedded SQLite limit concurrency and availability. Twenty-times demand is a design expectation of busy responses, not a measured load benchmark. Two simultaneous password operations protect a separate resource and do not guarantee total host memory.

Before any release, verify real NGINX syntax, source/image/model pins, private ports/mounts, current TLS identity and separately protected consistent backup/checkpoint evidence. Compare protected schema/rows before and after changes. [Deployment instructions](../deployment_runbook.txt), [security scope](../../SECURITY.md), [model triage](model_advisory_triage.md) and [the requirements map](professor_requirements_matrix.md) state the remaining boundaries.
