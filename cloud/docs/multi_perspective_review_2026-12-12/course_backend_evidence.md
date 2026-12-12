# Cloud-course concepts in the implementation

This map describes the implemented concepts and their limits. It does not republish classroom recordings or claim that every lecture was independently replayed. The [written-requirements map](professor_requirements_matrix.md) remains separate from broader course coverage.

| Concept | Implementation | Limit/evidence |
|---|---|---|
| Linux processes, identities and permissions | Separate proxy/app/model users; private state/key mounts; fixed startup and stop procedures | App roles are distinct from Linux users. Actual mount/identity observations are dated in [deployment](final_deployment.json) and [model boundary](model_boundary_live.json). |
| VM and container separation | NGINX, FastAPI, SQLite and private CPU vLLM on one EC2 host | Containers share a host/failure domain; a bridge network is not an AWS subnet. |
| HTTP and reverse proxy | Explicit routes, status/CSRF/origin handling, trusted HTTPS, six-MiB proxy/ASGI body limits | [Live checks](live_security_final.json) are bounded behavior observations, not stress or SLA tests. |
| Reproducible dependency/configuration builds | Hash-locked requirements, immutable image/model pins, source/artifact manifests | Hash agreement is relative to an operator baseline, not independent publisher certification. |
| Persistent storage and ownership | SQLite transactions, journaled generation, private consistent backups, server-side owner checks | Actual restart/update preservation differs from disaster recovery and immutable custody. |
| Correctness and races | Atomic claim/assignment/submission checks; revoke/reassign rechecks; fixture-induced failure paths | Regression tests are not a formal proof. |
| Inference API and context budgets | Fixed private OpenAI-compatible chat endpoint, bounded text, one inference slot,4,096-token chat context and 256-token output cap | The model sees selected material and limited history, not all pages; no tool execution. |
| Resource capacity and scaling |6 GiB/two-CPU model cap, one app worker, two concurrent password checks | Twenty-times model demand is expected to encounter busy responses; no autoscaling/20-client benchmark. |
| Observability | Request provenance, declared model/revision and full-response timing; safe audit metadata and protected checkpoints | Individual4.371986122/28.496528647-second observations are not a general benchmark. |
| Security maintenance | [89-source conditional guard](model_boundary_live.json), package inventory and retained advisory findings | Known vulnerable packages remain installed; no whole-image/OS/classified-processing certification. |
| Delivery and disclosure | Proposal, architecture, deployment/admin/shutdown instructions, preserved project lineage and extensive AI-use disclosure | Public source/history and the [review path](../../../START_HERE.md) are available. The narration script and recording plan remain local; an accessible finished video and course-platform submission remain outstanding. |

Read [the backend teaching runbook](backend_teaching_runbook.md), [security scope](../../SECURITY.md), [validation](validation_summary.md) and [customer limits](customer_evaluation_boundaries.md) together. Current chat saves automatically; older explicit-save acceptance scripts remain compatibility evidence, not the current chat UI.
