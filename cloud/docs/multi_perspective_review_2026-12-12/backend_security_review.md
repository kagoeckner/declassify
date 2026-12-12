# Backend security review — curated R2 checkpoint

The December 12 R2 release included bounded request handling, consistent authentication failures, a two-slot login admission gate and browser-friendly permission recovery. This is a student prototype review, not a penetration test, agency authorization or assurance for real sensitive records.

| Finding | Implemented behavior and scope |
|---|---|
| Oversized bodies could consume memory/temp work before authentication | NGINX and pure ASGI middleware enforce six MiB, including streamed/malformed/conflicting lengths, before handlers/form parsing. The cap does not bound all concurrent memory. |
| Missing/revoked names skipped expensive password verification | A process-local dummy library hash receives the normal failure path. Structural/CSRF failures still reject early; no constant end-to-end timing claim. |
| Expensive login/audit-health requests lacked narrow rate budgets | Separate per-IP NGINX budgets for login and health return 429/retry responses; other routes retain existing behavior. Shared NAT/distributed abuse remain limits. |
| Default shared thread pool could admit too many 64-MiB password operations | A nonblocking two-slot process-local gate rejects excess work before account lookup. Approximately 128 MiB of hash working memory at two slots excludes other process memory. One production worker is essential. |
| Forbidden browser page returned raw JSON | HTML recovery retains HTTP 403; API/default JSON responses and server permissions remain unchanged. |
| App-only advisory scan omitted model packages | The source-bound model guard and [triage](model_advisory_triage.md) retain 37 matched records and explicitly disclose installed vulnerable packages. |

[Final validation](final_validation.json) records 1,344 tests and 12 subtests passed, one optional TLS skip and one warning. Earlier focused runs overlapped: 94 security, 207 boundary, 66 proxy and 81 login-admission tests; they must not be added into an independent total. Raw logs remain local. [Actual live checks](live_security_final.json), [deployment](final_deployment.json) and [preservation](final_preservation.json) are separate dated operational evidence.

Sessions, ownership, CSRF/origin checks and transactional rechecks protect reads and mutations. Model output remains untrusted; it has no tool authority. Saved advice and exact quotes do not establish legal applicability. Audit baselines establish relative consistency, not immutable custody. SQLite, web and inference share one host; app/proxy memory, disk growth, slow clients and distributed abuse are not fully bounded. No MFA, formal disaster-recovery automation, enterprise identity or multi-host failover is claimed.

Read [SECURITY.md](../../SECURITY.md), [the teaching runbook](backend_teaching_runbook.md), [customer limits](customer_evaluation_boundaries.md) and [domain scope](domain_rubric_findings.md). Public references used by the source review include [NGINX body limits](https://nginx.org/en/docs/http/ngx_http_core_module.html#client_max_body_size), [rate limits](https://nginx.org/en/docs/http/ngx_http_limit_req_module.html), [OWASP authentication](https://cheatsheetseries.owasp.org/cheatsheets/Authentication_Cheat_Sheet.html), [Starlette thread pools](https://starlette.dev/threadpool/) and [vLLM security](https://docs.vllm.ai/en/latest/usage/security/). They do not certify this deployment.
