# Security scope and operating boundaries

Reviewed December 12, 2026. This is a university cloud prototype for fictional
training documents. SECRET and TOP SECRET labels are simulated markings, not
permissions to submit classified information. Use bundled examples and synthetic
questions only. No authorization to operate, agency accreditation, FIPS validation
or suitability for real classified/CUI processing is claimed.

## Trust boundaries

The browser reaches the HTTPS proxy. The application checks sessions, roles and
document access before serving protected material or accepting a model request.
SQLite and private vLLM are reached through the application; Compose publishes no
application, database or model port. A private bridge is one layer: host firewall,
cloud security group, metadata-service and egress checks remain operator duties.
The model API key is not a substitute for isolation; vLLM documents endpoint and
underlying-service limitations in its [security guidance](https://docs.vllm.ai/en/latest/usage/security/).

The host operator, Docker administrator and application process are trusted with
stored material. Container users and private file modes reduce exposure across
OS identities; they cannot protect the database against a compromised application
or host administrator. This is one host with local SQLite persistence, not a
high-availability service or a mutually distrustful tenant platform.

## Implemented controls

- Passwords use pwdlib's recommended Argon2 configuration. A bounded reader accepts
  the original scrypt format and upgrades it after successful authentication.
  Missing/revoked accounts verify a process-local dummy hash before the same
  generic credential failure. This removes the immediate skipped-hash path; it
  does not establish constant end-to-end response times. Structural and CSRF
  failures still stop before expensive verification. This follows the failure-path
  concern described by [OWASP authentication guidance](https://cheatsheetseries.owasp.org/cheatsheets/Authentication_Cheat_Sheet.html#authentication-and-error-messages).
- Public login admits at most two simultaneous credential checks per application
  process, before user lookup. Busy attempts receive the same sign-in form with
  HTTP429 and Retry-After, without account lookup or login/audit mutations. Slots
  are released after normal returns and exceptions. Current Argon2 parameters use
  64 MiB of working memory per operation; two admitted checks budget roughly
  128 MiB for that work, excluding other process memory. The gate preserves hash
  strength and complements per-IP rates. One production worker is required for
  this process-local bound; it does not bound trusted operator/account-creation
  hashing or total host memory. See [Argon2 memory parameters](https://argon2-cffi.readthedocs.io/en/stable/api.html).
- Session cookies are HTTP-only and SameSite Strict; production requires Secure
  cookies and one configured HTTPS origin. Tokens are random and only their
  digests are stored. Logout deletes the server session. Account revocation and
  administrator password rotation end applicable sessions. Database transactions
  recheck current access and password versions at sensitive mutations.
- Document access, saved-answer ownership and administrator operations are checked
  on the server. An administrator cannot read a user's private saved answer or
  chat simply by changing its URL. Assignment changes also affect later access.
  Browser HTTP403 recovery keeps the denial status; API errors stay JSON.
- State-changing forms/API calls require the current CSRF proof. HTTPS origin/Host
  checks and security headers add browser defenses. Session attributes complement
  access checks; [OWASP session guidance](https://cheatsheetseries.owasp.org/cheatsheets/Session_Management_Cheat_Sheet.html#transport-layer-security)
  explains why TLS and cookie handling are both needed.
- The proxy and ASGI layer bound each request body to six MiB, before application
  form parsing. ASGI counts received bytes with or without Content-Length and
  rejects malformed, conflicting, duplicate or mismatched lengths. It does not
  allocate from a claimed length or run a handler on a partial/oversized body.
  The cap accommodates the default five-MiB local-demo PDF plus form overhead.
  Raising the PDF setting alone does not raise this aggregate cap. NGINX documents
  that zero disables its body-size check; the template now sets `6m`.
  See [NGINX body-size documentation](https://nginx.org/en/docs/http/ngx_http_core_module.html#client_max_body_size).
- The HTTPS proxy applies per-IP budgets to `/login` (GET and POST together,
  30 requests/minute with a burst of 20) and `/healthz` (two/second with a burst of
  10). Excess requests receive HTTP429 and a short retry hint. Other paths have
  empty accounting keys and keep their existing behavior. These are narrow
  availability controls, not account lockout or distributed-attack protection.
  The [NGINX rate-limit reference](https://nginx.org/en/docs/http/ngx_http_limit_req_module.html)
  documents empty-key exclusion and burst behavior.
- Private inference uses a fixed operator endpoint, no HTTP redirects or inherited
  proxy settings, bounded inputs/output, time limits, a process-local one-request
  gate and one Uvicorn worker. Returned text receives no tool execution or authority
  to change accounts, assignments, decisions or files. Model/source content remains
  untrusted evidence even when a quotation validates.
- Images/dependencies/model revision are pinned, runtime artifacts are verified
  against operator baselines, and containers use separate nonroot identities,
  read-only roots, dropped capabilities and no-new-privileges. The model has fixed
  CPU/memory bounds. Baselines detect changes relative to a trusted record; they
  do not independently establish publisher authenticity or absence of defects.
- Audit records form a SHA-256 chain. Protected checkpoints retained outside
  application-writable storage support continuity checks. An internally consistent
  chain alone cannot detect an attacker rewriting the database and the whole chain,
  or restoration of an older consistent snapshot without an independent anchor.

## Decisions, AI and exports

The saved initial suggestions are frozen ChatGPT-authored reviews bound to exact
example text. Deterministic process checks and live private Qwen draft responses
are separate. Neither a saved suggestion, a valid quote nor a successful model
request establishes factual/legal correctness, agency delegation or public-release
approval. A person must assess the source, authority and unresolved equities.
The December 10 model trials remain evidence of model limitations; passing storage
and authorization tests does not qualify general model quality.

The administrator's JSON package includes original unredacted example source and
review history. It is an unsanitized decision record, not a released/redacted copy.
Do not treat classification recommendations as authority to publish a document.

## Material limits and maintenance

The request cap is per request. Concurrent connections, slow senders, repeated
small requests, expensive password verification and disk growth still require
capacity monitoring and an appropriate abuse policy. The template is not a WAF
or complete credential-stuffing defense. In particular, `/healthz` currently
verifies the full audit chain on every call; cost grows with audit history, so
its proxy budget is separate from sign-in traffic. A shared NAT also shares
these IP budgets; the policy may need adjustment for a larger class. Any
host-specific controls must survive proxy configuration changes, and direct
application ports must remain private.

The login gate specifically addresses the shared worker-pool capacity gap:
the installed/default pool permits 40 concurrent synchronous operations, whose
64-MiB hashes alone could require about 2.5 GiB. This is a capacity calculation,
not an observed out-of-memory incident or a total-memory guarantee. The single
host also runs the model with a six-GiB allowance. [Starlette's thread-pool
documentation](https://starlette.dev/threadpool/) explains the shared pool.

There is no MFA/enterprise identity provider, formal penetration test, independent
legal acceptance, automated disaster recovery or multi-host failover. The app and
proxy have no Compose memory cap; the private model's cap does not bound all host
usage. A scheduled stop limits demo availability. Dependency/image audits and
certificate checks are dated observations and must be repeated for a new release.

Keep backups, raw acceptance-state files, operator credentials, TLS keys and model
keys outside source/evidence directories, with restricted permissions and encrypted
storage. A backup contains password hashes and work even if session tokens are
hashed. Check restoration in an isolated environment; never overwrite live work
to demonstrate recovery. Retain independent audit/artifact anchors separately.

Report a suspected defect privately to the project owner with the route, time,
synthetic reproduction and expected/actual behavior. Omit passwords, cookies,
keys, real sensitive records and other users' work. This project offers no public
bug-bounty authorization or permission to test third-party infrastructure.

## Evidence

The dated [backend review](docs/multi_perspective_review_2026-12-12/backend_security_review.md)
records code-level findings and focused fixture results. Its
[teaching walkthrough](docs/multi_perspective_review_2026-12-12/backend_teaching_runbook.md)
explains what an actual deployed trace must demonstrate. Fixture tests, historical
deployment records and current live acceptance evidence are distinct checkpoints.
