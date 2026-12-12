# declassify: A Cloud Prototype for Source-Grounded Records Review

Author: Kyle Goeckner-Wald

Affiliation: The Catholic University of America

Course: CSC 510 — Fundamentals of Cloud Computing

Date: December 12, 2026

## Abstract

A useful cloud application must connect its user interface, access controls, model service and persistent data into a workflow that survives more than one successful request. This paper describes declassify, a student prototype that helps a records reviewer locate a fact in a fictional historical document, check its source and record a recommendation. It extends an earlier Ethics in Artificial Intelligence project through an Amazon Web Services (AWS) deployment of FastAPI, SQLite on persistent encrypted storage, and a private CPU vLLM service running Qwen2.5-0.5B-Instruct. The contribution is a documented integration and its observable boundaries, rather than a new model or an operational declassification capability. The implemented workflow covers administrator-created accounts, server-side role and ownership checks, automatically persisted conversations, application restart, account revocation and separate denial checks. Two actual source-grounded model requests returned the correct six-initial/four-follow-on allocation, with full-response observations of 28.497 and 4.372 seconds. Final application validation passed 1,344 tests and 12 subtests; a separate relocation run preserved that result. Exact database comparisons covered 17 tables. These observations do not establish general model accuracy, throughput or agency suitability. Earlier model failures and 37 remaining dependency-advisory records are retained as limits. The paper explains the architecture, reproducibility decisions, resource admission controls and lessons from making a small cloud system's claims testable.

Index Terms—cloud computing, vLLM, access control, SQLite, persistent ownership, reproducibility, source-grounded assistance

## I. Introduction

Consider a reviewer reading a historical planning record. One paragraph reserves six transport sorties for an initial movement and four for follow-on support. A useful assistant should preserve that distinction, point back to the passage and leave the reviewer able to explain the result. A fluent answer that changes the allocation to ten initial sorties would make the task harder. The practical problem is therefore more specific than generating text: the reviewer needs a fact, its context, a place for their reasoning and a reliable way to return to that work.

The earlier declassify project examined the ethical conditions for advisory assistance in consequential records review [1]. Its central concern was that a model recommendation should remain visible as advice, with human justification and an auditable sequence. The present project is a second iteration, developed for CSC 510, Fundamentals of Cloud Computing. It asks what infrastructure and application behavior are necessary to make that review workflow function across accounts, browser sessions, process restarts and a separately served model. The earlier public website and ethics artifacts are retained; the cloud application and its deployment source are organized under the same repository's cloud directory [2].

The cloud final requires an actual AWS frontend, database and private vLLM backend, with administrator-managed password accounts, generation, owner-linked persistence, restart retrieval and access revocation [3]. Meeting that requirement means demonstrating the composition of components. A model responding in a terminal would not establish that the web application's account controls govern its use. A browser refresh would not establish persistence across an application restart. A hidden administrator button would not establish server-side authorization. Each claim needs an observation that distinguishes it from a weaker explanation.

The application deliberately uses fictional historical records, with simulated SECRET or TOP SECRET markings. It does not process actual classified information. Public declassification authorities provide context for the training task, but software roles do not create legal authority. Executive Order 13526 identifies both the standards for declassification and the officials who may perform it [4]. NARA also explains that declassified records can still contain information exempt from public access [5]. The prototype records recommendations; it neither executes an official declassification action nor creates a public-release copy.

The resulting contribution is a small, reproducible cloud workflow with carefully limited evidence. It combines a private model endpoint with identity and source checks, stores work with an owner, demonstrates the same result after restart and records what revocation changes. It also exposes resource decisions that are easy to overlook in a single-user demonstration: expensive password verification, finite inference capacity, bounded request bodies and the memory shared by three services on one host. These are general cloud lessons even though the demonstration domain is records review.

## II. Scope, Method and Evidence

This work is an engineering case report. It is not a user study, a benchmark comparison or an evaluation by an intelligence agency. The intended user and concrete task are proposed from public workflow requirements. No customer interview, productivity trial or independent human acceptance study was conducted. The paper distinguishes four kinds of evidence: source/configuration inspection; automated checks with disposable fixtures; actual deployed observations; and interpretation of what those observations establish [6].

The active December 12 collection contains 100 explicitly labelled examples: 86 with simulated SECRET markings and 14 with simulated TOP SECRET markings. Foreign countries, leaders, people and events are invented. Historical source pages are separated from later exercise review packets so that a historical record does not appear to know a future rule or review status. Six hundred distinct narrative paragraphs provide source material, but their count does not establish six hundred independent reasoning challenges. Saved initial suggestions were authored in a separate AI-assisted review process and bound to exact source and decision metadata. They are not ground-truth labels from an agency.

The evidence is dated. The final deployed application checkpoint on December 12 was release local-20261212-5fe6d87918f0b9ed, starting at 16:21 UTC. Its source update preserved the schema and every persisted row in 17 tables [6]. The actual administrator/analyst/model workflow was captured at an earlier identified checkpoint that day. Later security controls have their own source tests and live checks. The paper does not present an earlier observation as if it tested a later code path.

The repository integration also has a separate validation result. After relocating the application into the cloud directory, a full run passed 1,344 tests and 12 subtests in 349.00 seconds [7]. The pre-integration final run took 325.36 seconds with the same pass count, one optional local TLS skip and one test-client deprecation warning. Test-run durations describe validation execution, not application responsiveness. Repeating a pass after relocation provides evidence that packaging and paths were preserved; it does not increase the number of distinct features tested.

Source preservation includes an attributed earlier baseline and an archive of early AWS/model-trial helpers. Those historical helpers retain their original identities, path assumptions and side effects. They are not silently rewritten into a current installer. The supported deployment is described by the current application README and deployment directory. This separation matters because a historical script that downloads an image or installs a stop timer can be valid evidence of development while being unsuitable to run against the present service.

## III. Architecture and Request Path

Figure 1 shows the deployed request path. A browser reaches an NGINX HTTPS proxy on one AWS EC2 host. The proxy forwards to a private FastAPI application. FastAPI owns authentication, authorization, source selection, persistence and the call to vLLM. The model service runs Qwen2.5-0.5B-Instruct behind a private OpenAI-compatible HTTP interface. SQLite stores accounts, sessions and owner-linked work on persistent encrypted Amazon Elastic Block Store (EBS). GitHub Pages hosts the public project entry and earlier static artifacts; it is navigation and publication hosting, not the runtime database or model.

![Figure 1. Deployed request path and boundaries. Only the HTTPS proxy is public. The application bridges the web-facing and private inference networks; SQLite and the model share the same EC2 failure domain.](figures/architecture.svg)

The selected m7i-flex.large host provides two virtual CPUs and 8 GiB of memory, matching AWS's published instance specification [8]. Actual instance-type and AMI eligibility flags were checked for the project. Those flags do not establish the account's credit balance or a zero bill. The cloud provides a shared reachable service and durable work without depending on an analyst's laptop remaining online. The small model could run locally. Remote shared operation and persistent service management are the cloud contribution.

Container networking is an application boundary within that host. Compose publishes the proxy port, while the application and model have no published host ports. The model attaches to an internal inference bridge. Docker documents the difference between container communication and host-port publication, and notes that a service connected to both an internal and a non-internal network can retain external connectivity through the latter [9]. Thus the application is not described as air-gapped, and a Docker bridge is not described as an AWS private subnet.

The model key remains in protected server-side files and is mounted into the services that need it. The browser receives neither that credential nor a user-selectable upstream endpoint. This reduces the chance that a frontend request can turn the backend into an arbitrary model proxy. It also limits accidental disclosure in browser storage or request construction. Private placement is essential: current vLLM documentation cautions that an API key alone does not protect every endpoint [10]. That current general warning is distinct from the project's source-bound inspection of its particular pinned image.

An authenticated document-chat request follows a defined sequence. The application checks the account and session, verifies that the user may access the selected source, prepares a bounded reference pack, acquires the inference slot and sends the private request. Bounded response and reference checks precede recording the reply with its owner, document and source binding; they are not factual acceptance. A later retrieval repeats access checks; knowing a record identifier is not sufficient. A failed or busy model call does not grant a different account permission to read a conversation.

The vLLM service uses an OpenAI-compatible chat interface [11], but this compatibility describes the HTTP contract, not a connection to OpenAI's public service. The selected Qwen model is an instruction-tuned model of approximately 0.49 billion parameters [12]. Production serving pins the model revision, bounds the context to 4,096 tokens and uses one sequence with a 0.25 GiB attention key-value (KV) cache allocation. The application separately limits selected passages, recent history, output and time. The successful narrow question fits those constraints; it does not show that the model has read the entire document collection.

SQLite is an embedded backend rather than a separately published database server. Its database file and related state live on the persistent mount, outside the replaceable application image. EBS encryption protects the volume and associated data paths described by AWS [13]; it does not protect against every action by a trusted host operator or an already-authorized application. Keeping secrets and persistent data out of the source archive also makes application replacement a different operation from database replacement.

This choice fits a single-host prototype with modest writes. SQLite supports website backends but allows only one writer at a time [14]. The application enables write-ahead logging and uses explicit transactions for sensitive changes. SQLite's isolation documentation explains that concurrency behavior depends on transaction and journal choices [15]. Accordingly, the paper claims durable owner-linked work and tested transaction boundaries, not unlimited database concurrency or managed-database availability.

## IV. Identity, Ownership and Persistence

The administrator bootstrap is a deliberately small operational interface. After the database and protected configuration are prepared, python -m app.cli create-admin prompts for a username and hidden password/confirmation. It stores the administrator role and a library-managed password hash, and refuses a second bootstrap when an administrator already exists. Passwords are not command-line arguments. Regular users are created through the administrator's Accounts page, with no email or self-registration step. The exact container invocation and prerequisites are in the application guide [2].

Password authentication is more than a hash field. The implementation uses the password library's Argon2 configuration and preserves a narrowly bounded legacy reader for existing accounts. Argon2 is designed as a memory-hard password-hashing function [16]. That memory cost is useful against password guessing, but it also consumes server capacity. Missing or revoked usernames perform the same class of library verification using a dummy hash, reducing the immediate account-absence shortcut. Database, scheduling and network differences remain, so constant timing is not claimed.

The public login path has a separate nonblocking two-slot gate before user lookup. Current Argon2 operations use approximately 64 MiB each. Two simultaneous verifications therefore budget roughly 128 MiB for hashing work, excluding process overhead and all other memory. Starlette documents a shared thread-pool limit of 40 tokens for synchronous work [17]. Allowing that many memory-expensive verifications to overlap would imply about 2.5 GiB of hash memory alone, competing with the model's 6 GiB allowance on an 8 GiB host. The gate bounds this component directly; a per-IP request rate cannot by itself bound global overlap.

Sessions use server-side records and stored token digests. Logout invalidates the session on the server. Production cookies use Secure, HttpOnly and SameSite settings, while state-changing requests also use cross-site request forgery (CSRF) protection. OWASP's session and CSRF guidance treat these as related layers rather than interchangeable controls [18], [19]. The model credential and the application's user session are different credentials with different scopes. A browser session authenticates the user to the application; it does not authenticate that user directly to vLLM.

Role and ownership checks happen on the server before protected reads and mutations. A regular user cannot create another account by sending a request directly, even if the navigation control is hidden. The administrator's role does not grant access to another user's private model conversation. Sensitive database transactions recheck identity and ownership so that reassignment or revocation between an earlier page view and a later mutation does not silently preserve stale permission. Separate transactions begin and finish a model attempt; a SQLite write transaction is not held across the network/model call. The completion transaction rechecks current access, including logout or revocation that occurred while inference was running, before saving the result.

Figure 2 separates these checks from the model's advisory role. A saved turn belongs to an owner and a source version. Automatically recording chat is the persistence operation; the current chat has no separate Save button. Source hashes and decision-metadata bindings identify what a saved initial suggestion reviewed. If those inputs change, the old suggestion becomes unavailable rather than inheriting authority over new bytes. A hash can identify a mismatch; it cannot establish that a model's reasoning was correct.

![Figure 2. Access and persistence lifecycle. The same saved result is retrieved only after fresh authentication and owner/source checks. Administrator revocation ends access through an existing session and through a new login; retained attribution is not continued access.](figures/lifecycle.svg)

Revocation implements account deletion as access removal with retained attribution. It disables credentials, ends sessions and leaves saved history associated with its original actor. The confirmation identifies the selected account and affected work. Existing-session retrieval and fresh login are tested separately because either one could remain usable if only part of revocation were implemented. Software administrator privileges remain platform controls; they are not written delegations of declassification authority under Executive Order 13526 [4].

Persistence was checked through an actual application restart. The application's process identifier (PID) and start time changed while the same image/container/release and model process were retained at that checkpoint. Consistent pre/post database snapshots matched schema and every row in 17 tables. A later sign-in retrieved the same saved question, reply and source binding. No database restore or reset manufactured the result. This establishes the tested persistence path, while a host or storage failure remains a different recovery scenario.

## V. Four Origins of Assistance

The interface presents four kinds of assistance whose origins matter. First, a saved initial AI suggestion is a completed source-bound artifact. Opening it does not trigger the live small model. Second, deterministic checks identify timing, source, metadata and authority questions. Third, document chat calls the private Qwen service for a bounded draft. Fourth, declared application-reference replies such as Site help supply workflow or reference information without a model call. These distinctions prevent a successful rule lookup, application-reference reply or stored suggestion from being counted as live model integration. The analyst records their own recommendation and rationale as a separate judgment and output of the review process.

The active collection's saved outcomes comprise 47 conditional no-redaction proposals, 47 targeted human-review recommendations and six ordinary source-accountability referrals [6]. These are model-authored preliminary recommendations, not approved legal decisions. No retention approvals or supported AI redaction candidates were invented to make the outcome distribution appear balanced. The examples include missing annexes, uncertain provenance, matured earlier instructions and mismatches between an asserted exemption and the described content. The intended skill is to identify what remains unresolved, not to select a confident-looking outcome for every record.

The concrete factual task illustrates a smaller claim. Paragraph 2 of example 001 records six initial sorties and four follow-on sorties. Its surrounding text limits the estimate: agreement among returns supports confidence in the recorded allocation, not independent proof that aircraft will be available. The model's correct response preserves the two phases. The user can then distinguish a recorded planning fact from a stronger logistical inference that the source does not establish.

Source selection uses bounded passages and limited history rather than a claim of complete document understanding. A named-document guard also refuses to answer about a different source simply because its identifier appears in a question. A workspace question naming example 063 with no selected source received Site help: it did not open, claim or read that document, and no model request was sent. This is a source-correctness boundary in addition to access control. A response can be authorized to reach a model yet still be misleading if the application supplies no source for the document it purports to describe.

The earlier broader model evaluation remains adverse evidence. Twelve actual outputs were retained; six passed an automated screen, while source-based agent review passed five and identified invented or conflicting dates and an incorrect release answer [6]. That review was not independent human acceptance. Two correct factual observations do not reverse the broader result, and experimental model guidance remains disabled. The small model is useful here as a draft for a deliberately narrow source-checkable task, not as an accepted declassification adviser.

The distinction between classification and public access remains outside any model shortcut. A recommendation does not transmit an official referral, obtain another agency's approval or authorize posting. Candidate blackouts are reversible annotations; exported source retains original content. Public authorities and quotation matches help the user inspect reasoning, but they do not establish a current delegation, valid exception or access decision. These limits connect the cloud architecture to the earlier ethics argument: the application must preserve the opportunity to inspect and challenge advice, not merely preserve a fluent answer [1].

## VI. Recorded Results

The principal result is a completed deployed workflow. An administrator created a fresh regular user. A separate user session generated a genuine private-model response and recorded it with the source. Logout denied later access. An actual application-only restart was followed by fresh sign-in and retrieval of the same result. Regular-user account creation was denied with no account created. Administrator revocation then produced both an existing-session retrieval denial and a failed fresh login. The evidence distinguishes these operations rather than treating one successful login or one HTTP response as proof of the whole workflow [6].

The two model-response measurements are shown in Fig. 3. The earlier request took 28.496528647 seconds; the later request took 4.371986122 seconds. Both returned the correct six-initial/four-follow-on fact through the private Qwen deployment. The measured interval begins with the application's HTTP submission and ends with the full model response. It excludes model startup and prompt preparation. It is not browser end-to-end latency or time to first token. No profiling established the cause of the difference, so neither a speedup claim nor a throughput estimate is inferred.

![Figure 3. Two individual app-to-model full-response observations. Points show the recorded values, without a fitted trend, average or error bar. These two requests are evidence of the demonstrated task, not a latency distribution or comparative benchmark.](figures/observations.svg)

The final direct regression run passed 1,344 tests and 12 subtests, with one optional TLS integration test skipped and one Starlette test-client deprecation warning. Separate checks covered syntax, dependency locks, installed compatibility, deployment configuration, 114 bundled manifest entries, selected secret patterns, active corpus acceptance and exact-version advisory queries for 33 application-lock packages. The non-test checker intentionally skipped regression execution and therefore was not represented as one all-in-one successful command. The separate complete test run supplies that evidence [6].

After source relocation, a second full run passed the same 1,344 tests and 12 subtests in 349.00 seconds [7]. Nine historical-helper safety tests also passed in a separate offline check with disposable fixtures and stubbed or forbidden cloud/SSH operations. They are not added to the application count. This reporting avoids multiplying evidence by adding overlapping focused runs to the full-suite total. Neither test count nor clean relocation establishes the semantic quality of generated recommendations.

Fourteen final deployed security assertions passed. Six simultaneous invalid sign-ins yielded two normal 401 responses and four application-level 429 responses with a retry instruction. A declared request one byte above the 6 MiB limit received 413 before its body was transmitted. A bounded health probe produced both ordinary responses and rate-limit responses while the login route remained reachable afterward. External checks from the operator vantage reached HTTPS and did not reach the application/model/internal proxy ports. These are bounded admission and reachability observations, not an out-of-memory experiment, distributed-abuse test or service-level guarantee [6].

The final source update also compared consistent snapshots while the public proxy was stopped: all 17 tables and their schema/rows were exactly unchanged. A broader baseline comparison separately preserved existing credentials, work, chats and the prior audit prefix. Normal activity during the day is explicit, including an existing analyst's independent claim of example 063. That legitimate claim was retained without an administrative override. Therefore the precise claim is exact preservation across the guarded deployment snapshot, not that every user-visible field was frozen throughout the whole day.

The audit chain supports a limited additional observation. Current entries were internally consistent and an independently retained operator checkpoint matched the prior prefix. This does not make the database immutable, prove that every event was truthful or survive a compromised operator without another protected anchor. Deployment comparison, source binding and audit-prefix verification answer different integrity questions. Reporting them separately is more informative than a single undifferentiated assertion that the system is secure.

## VII. Resource Admission and Operations

The resource design begins with the actual host, not an assumption that asynchronous code makes expensive work free. FastAPI distinguishes concurrency for waiting from parallel execution of CPU-bound work [20]. This application places a CPU model, web application and database on one machine. Serving one inference request, hashing a password and committing a transaction all consume parts of the same finite budget, even though their latency and memory profiles differ.

Figure 4 summarizes two admission controls. The private model has a 6 GiB container memory cap, two CPUs and one admitted inference request per application process. Password verification has two slots before account lookup. The production configuration uses one application worker because those gates are process-local. Adding workers without redesign would multiply the admitted work. It would not create more host memory or establish coordination across workers.

![Figure 4. Two separate process-local admission budgets on the same host. Inference and credential verification have different costs and limits. The approximately 128 MiB hash budget excludes all other memory; the 6 GiB model value is a cap, not an observed steady-state measurement.](figures/admission.svg)

If twenty times the model demand arrived while the single inference slot was occupied, private CPU inference is the expected first limit. Overlapping excess requests receive a busy response rather than forming an unbounded model queue. This is design reasoning from the configured slot and observed nonzero response times. It is not an executed twenty-client load test, an assertion that precisely nineteen requests would always fail or a prediction of a specific requests-per-second rate. Arrival spacing, prompt size and other host work would affect an actual workload.

Request bodies have a separate budget. NGINX's client_max_body_size directive can reject oversized requests at the proxy [21]. An Asynchronous Server Gateway Interface (ASGI) layer also counts the aggregate bytes of incoming body messages before the application's nonstreaming handlers parse them. ASGI delivers bodies as messages with a more-body indicator [22]; trusting a declared Content-Length alone would not bound a chunked or falsely declared payload. The 6 MiB application cap is therefore enforced independently of that header. It is not a complete defense against every slow client or connection flood.

The cloud service is intentionally temporary. The recorded stop deadline is December 13, 2026, at 11:59 a.m. Eastern. A verified scheduled timer is a plan, not evidence that the instance has stopped. Stopping containers alone also leaves the host running. Reproduction instructions separate application/container shutdown from stopping the EC2 instance and retaining its persistent state. A future stop/start can change the public address and require new URL/certificate checks. Retained storage and other resources can remain chargeable.

Reproducibility also depends on knowing which files are current. The repository includes source, dependency locks, pinned images/model revision, settings examples, deployment configuration and attributed earlier work. Runtime databases, credentials and login material are excluded. Historical AWS/model helpers are retained as historical source with their original hashes and path assumptions; they are not a second supported installer. A successful source check or snapshot comparison identifies a tested artifact, while rerunning on a fresh host still requires the documented account, permissions, cache, secret-file and certificate preparation.

## VIII. Security and Validity Limits

The model-dependency review queried 196 installed Python distributions using 202 exact/public-version queries. It retained 37 matching advisory records in three packages, representing 36 distinct issues after one alias was deduplicated. Known vulnerable packages remain installed. A read-only guard checked versions, private directories, mounts, selected actual code paths and 89 pinned source files against the configured host observations [23]. The result is conditional containment for the nonstreaming chat workflow, not a patch, an image-wide safety statement or an operating-system scan.

This distinction is material. Configured chat success/error responses use standard-library JSON serialization; private temporary/cache directories and read-only model mounts are verified. A source-bound guard is useful only while its assumptions hold. Different endpoints, shared writable directories, changed launch flags, plugins, versions or host access can alter exposure. No model image, weights, provider or process was replaced to manufacture the security result, and the security review made no model request. The current application packages and the model environment have separate dependency scopes; a clean result in one cannot erase known findings in the other.

Semantic validity is also narrow. The familiar factual example was selected because its answer can be checked directly in the record. It is not a held-out estimate of domain performance. The saved initial reviews, deterministic checks and live model replies are different artifacts. Agent review, matching quotes and source hashes do not substitute for independent qualified human evaluation of a recommendation's facts and authority. No comparative improvement in review time, error rate or customer productivity is claimed.

The training collection does not represent the distribution or sensitivity of real operational records. All examples are fictional, and the current outcome set contains no supported AI retention approvals or redaction candidates. It therefore cannot establish performance on those decisions. Public-source familiarity with declassification is not insider experience. Real deployment would require the responsible organization's own environment, permissions, source governance, validation and designated authorities; this student system establishes none of those institutional approvals.

Finally, the prototype is one host. A host, disk, network or operator failure can affect frontend, model and database together. SQLite write serialization and finite CPU/memory remain limits. Per-IP rates do not prevent all distributed abuse, and the bounded login probe is not a penetration test. No high availability, disaster-recovery automation or continuous-hosting guarantee is claimed. These limits are part of the result, because they identify where an observer should stop generalizing from the completed demonstration.

## IX. Lessons and Conclusion

The project shows how a narrow AI task can become a complete cloud workflow. The useful output is the checked six/four fact together with its source, ownership and retrievable context. Reaching that result required more than an inference endpoint: administrator setup, server-side authorization, persistent transactions, logout and revocation semantics, private networking and bounded resource admission all affected whether the user could safely return to the same work.

Three lessons follow. First, evidence should be matched to the claim it can distinguish: a changed process with identical database snapshots supports restart persistence, while a hidden button does not support authorization. Second, expensive work needs its own admission budget. CPU inference and memory-hard password verification require different controls, and process-local gates require a compatible worker configuration. Third, reproducibility includes failure and uncertainty. Earlier model errors, known dependency findings, original source lineage and the boundaries of each test remain visible rather than being replaced by a successful demonstration.

For a cloud-computing prototype, the completed account/model/persistence workflow and documented deployment are substantive outcomes. The appropriate next evaluation would use independently reviewed fictional tasks and users to test factual errors, missed issues and review effort under controlled conditions. Those are future studies, not conclusions of this paper. The present contribution is an inspectable implementation with clear provenance, a useful narrow example and explicit limits on security, model quality and institutional authority.

## AI Assistance and Responsibility

OpenAI ChatGPT/Codex assisted extensively with architecture, implementation, tests, source review, public-source research, documentation, fictional examples, saved initial suggestions, and preparation of this paper and its figures. The initial suggestions were authored in the ChatGPT session; local scripts bind and validate their sources and exact evidence. Runtime factual assistance uses the separate private Qwen/vLLM deployment. Deterministic checks and Site help are distinguished from both. Kyle Goeckner-Wald remains responsible for understanding the system, checking claims and outputs, account/budget decisions and the final submitted explanation. This disclosure does not claim independent human acceptance or agency endorsement.

## References

[1] K. Goeckner-Wald, “Accountable AI for Declassification: Human Control, Public Transparency, and the Ethics of an LLM-Assisted Review System,” AI 504, The Catholic University of America, Aug. 13, 2026. [Online]. Available: https://kagoeckner.github.io/declassify/assets/publications/declassify-ethics-paper.pdf

[2] K. Goeckner-Wald, “declassify: cloud records-review prototype,” source repository and cloud application guide, Dec. 2026. [Online]. Available: https://github.com/kagoeckner/declassify/tree/main/cloud

[3] The Catholic University of America, “Take-Home Final Project,” CSC/DA/AI 410/510, Fall 2026, course handout, due Dec. 15, 2026.

[4] Executive Office of the President, “Executive Order 13526—Classified National Security Information,” Dec. 29, 2009, sec. 3.1. National Archives. [Online]. Available: https://www.archives.gov/isoo/policy-documents/cnsi-eo.html

[5] National Archives and Records Administration, “Declassified Records.” [Online]. Available: https://www.archives.gov/research/declassification.html

[6] declassify project, “Final review validation—December 12, 2026,” curated deployment, live-check and preservation evidence. [Online]. Available: https://github.com/kagoeckner/declassify/blob/main/cloud/docs/multi_perspective_review_2026-12-12/validation_summary.md

[7] declassify project, “Repository integration validation,” Dec. 12, 2026. [Online]. Available: https://github.com/kagoeckner/declassify/blob/main/cloud/docs/integration_validation_2026-12-12.json

[8] Amazon Web Services, “General purpose instances,” Amazon EC2. [Online]. Available: https://aws.amazon.com/ec2/instance-types/general-purpose/

[9] Docker, “Networking in Compose.” [Online]. Available: https://docs.docker.com/compose/how-tos/networking/

[10] vLLM, “Security.” [Online]. Available: https://docs.vllm.ai/en/latest/usage/security/

[11] vLLM, “OpenAI-Compatible Server.” [Online]. Available: https://docs.vllm.ai/en/stable/serving/online_serving/openai_compatible_server/

[12] Qwen Team, “Qwen2.5-0.5B-Instruct,” model card. [Online]. Available: https://huggingface.co/Qwen/Qwen2.5-0.5B-Instruct

[13] Amazon Web Services, “Amazon EBS encryption.” [Online]. Available: https://docs.aws.amazon.com/ebs/latest/userguide/ebs-encryption.html

[14] SQLite, “Appropriate Uses For SQLite.” [Online]. Available: https://www.sqlite.org/whentouse.html

[15] SQLite, “Isolation In SQLite.” [Online]. Available: https://www.sqlite.org/isolation.html

[16] A. Biryukov, D. Dinu, D. Khovratovich, and S. Josefsson, “Argon2 Memory-Hard Function for Password Hashing and Proof-of-Work Applications,” RFC 9106, Sep. 2021, doi: 10.17487/RFC9106. [Online]. Available: https://www.rfc-editor.org/rfc/rfc9106.html

[17] Starlette, “Thread Pool.” [Online]. Available: https://starlette.dev/threadpool/

[18] OWASP Foundation, “Session Management Cheat Sheet.” [Online]. Available: https://cheatsheetseries.owasp.org/cheatsheets/Session_Management_Cheat_Sheet.html

[19] OWASP Foundation, “Cross-Site Request Forgery Prevention Cheat Sheet.” [Online]. Available: https://cheatsheetseries.owasp.org/cheatsheets/Cross-Site_Request_Forgery_Prevention_Cheat_Sheet.html

[20] FastAPI, “Concurrency and async / await.” [Online]. Available: https://fastapi.tiangolo.com/async/

[21] NGINX, “Module ngx_http_core_module: client_max_body_size.” [Online]. Available: https://nginx.org/en/docs/http/ngx_http_core_module.html#client_max_body_size

[22] ASGI, “HTTP & WebSocket ASGI Message Format.” [Online]. Available: https://asgi.readthedocs.io/en/latest/specs/www.html

[23] declassify project, “Model dependency advisory triage and containment,” Dec. 12, 2026. [Online]. Available: https://github.com/kagoeckner/declassify/blob/main/cloud/docs/multi_perspective_review_2026-12-12/model_advisory_triage.md

Technical and public-authority documentation accessed December 12, 2026. Repository evidence is a dated project record, not independent replication.
