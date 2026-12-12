# Dated validation and integration scope

This is curated documentation of the December 12, 2026 source/deployment checks, not a new execution of tests. Use [START_HERE](../../../START_HERE.md) for the current course review order and deliverable status. Raw logs, credentials, databases, screenshots and recording material remain outside this source tree; selected structured receipts retain their original facts and explicit curation metadata where local pointers were removed.

## Deployment and preservation

R2 was `local-20261212-5fe6d87918f0b9ed`, started at 16:21:30 UTC on December 12. Its app image was `sha256:0e7906ab8fac25584b50f5c509fa4655f17e97bc7120a6d4a7aefa39ad1f92f4`. [The deployment receipt](final_deployment.json) records actual NGINX validation,100 matching saved suggestions and a consistent comparison of schema and every row across 17 tables. No database restore/reset was used, and the model process/image/revision and hardware stayed unchanged.

[The whole-review preservation comparison](final_preservation.json) preserves original account/password, work, chat and audit rows. Its normal activity exceptions identify the QA-only001 reassignment and an existing analyst's063 claim, which was preserved without an override. Three newly created QA accounts were revoked normally. Audit-chain/checkpoint agreement establishes relative consistency, not immutable external custody or proof of database-content truth.

The dated origin was `https://44.200.67.246`; a later address/certificate must be verified separately. The recorded stop deadline was December 13, 2026 at 16:59 UTC. This does not establish that shutdown has happened.

## Tests and live behavior

The recorded direct source suite passed **1,344 tests and 12 subtests**, with one optional TLS skip and one existing warning, in 325.36 seconds. [The structured result](final_validation.json) distinguishes that full run from intentionally test-skipped non-test checks. Syntax, dependency locks/compatibility, deployment configuration, bundled manifests, secret patterns and active source acceptance passed within their own scopes. Raw logs remain local; their checksums are retained by curation provenance.

[Final live security checks](live_security_final.json) passed 14 assertions: trusted HTTPS/headers, healthy service, two-slot sign-in admission, exact document-specific option restrictions, neutral guide copy, logout401, an oversized-body413 before transmitting a body, bounded health429 behavior and public reachability limited to intended application ports. These were bounded checks, not a stress test, memory guarantee or formal penetration test.

Earlier operator acceptance used normal administrator and separate regular-user sessions. The private model correctly reported six initial and four follow-on transport sorties. One full-response measurement was4.371986122 seconds; a separate earlier request took 28.496528647 seconds. They exclude startup/prompt preparation and are individual observations, not benchmarks. A real application-only restart changed process/start time while 17-table contents/schema remained equal, and fresh sign-in retrieved the same result. Regular-user account creation, cross-owner/admin private-chat reads, logout and both revoked-session/fresh-login access were denied. A separate workspace question naming another source returned declared Site help without model inference or a document-read claim. Raw acceptance/recording artifacts are not part of this package; these facts are preserved from the dated source review, not rerun or reconstructed evidence.

## Source and dependency limits

All 100 active fictional records and saved initial reviews remain source-bound:86 simulated SECRET/14 TOP SECRET. Archived editions are unchanged. [Domain coverage](corpus_domain_coverage.json) is an AI-authored-review and mechanical-binding record, not independent legal acceptance.

The complete model Python review queried196 installed distributions and 202 versions, finding37 advisory records/36 distinct issues. The live non-invasive guard passed against 89 pinned sources and actual Docker observations. **Known vulnerable packages remain installed.** The reviewed nonstreaming chat success/error paths use stdlib JSON; that conditional containment does not cover all endpoints, OS packages or changed plugins/hooks/launch/network/mount assumptions. [Triage](model_advisory_triage.md) and [the live guard](model_boundary_live.json) retain that scope. No model library/image/weights were patched by the review.

## Public site and remaining submission

The code-only public-site commit is `31d5d8524fa16a66b479507ccb5fd8c9e44a3008`. [Served hashes](frontend_code_served_hashes.json) match its three files; [17 fresh-browser checks](frontend_code_live.json) passed desktop/mobile routing, seven-reference lazy loading, a delayed-reference race and trusted AWS-login navigation. No login or model request occurred during that frontend check. [Publication metadata](frontend_code_publication.json) contains no recording payload.

The canonical cloud source is under `cloud/` in the existing declassify project, preserving 39 genuine cloud commits and earlier project history. The [repository history notes](../../../HISTORY.md) identify its integration separately from these earlier receipts. The public repository can be reviewed independently of the parent education workspace. Brightspace submission is not claimed. A narration script and recording plan are now prepared locally; recording/assembly and an accessible finished video remain outstanding. No private video or planning payload is included here.

## Separate relocation check

The coordinator subsequently ran the full suite against the curated `cloud/` candidate: **1,344 tests and 12 subtests passed**, one skip and one warning, in **349.00 seconds**. [The integration result](../integration_validation_2026-12-12.json) retains the actual private-log checksum. The raw log remains local. This is a separate run from the earlier 325.36-second R2 source checkpoint; it makes no model/AWS request or remote-publication claim.
