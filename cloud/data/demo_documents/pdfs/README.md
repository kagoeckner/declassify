# Example IC review documents — edition 2026-12-12

The active set contains **100 wholly fictional example documents**, with only
simulated **SECRET (S)** and **TOP SECRET (TS)** source levels. There are no active
CUI, CONFIDENTIAL, already-declassified, nuclear-control, or SCI examples. The
actual files are unclassified training material, prominently labeled **EXAMPLE
DOCUMENT** on every page. U.S. agency names identify simulated jurisdiction.

The invented foreign countries are Veyrath, Tersavia, Orlune, and Kespara. Their
people, offices, events, estimates and source papers are invented. No real foreign
country or leader is used as the subject of an example.

Each PDF has three text-extractable pages: two historical source pages with
substantive reporting, judgments, limitations, simulated markings and source
references; then a separately labeled **2026 review packet** containing the
current assignment, records/appraisal facts, agency equities, authority gaps and
internal workload target. The 100 narratives were individually authored in this
ChatGPT session; their common layout does not replace case-specific content.

IDs are `IC-TRN-20261212-001` through `IC-TRN-20261212-100`; PDF names are
`trn_v20261212_001.pdf` through `trn_v20261212_100.pdf`. Actual origin dates come
from the source and metadata, not the edition identifier.

## Active workload

| Review assignment | Count |
| --- | ---: |
| Automatic-declassification preparation | 60 |
| Older-holding/systematic review | 10 |
| Mandatory declassification review | 12 |
| FOIA processing/classification consultation | 10 |
| Originator/source-accountability specialist review of ordinary S/TS | 6 |
| Classification/provenance verification | 2 |

Cases 012/024/036/048/060 contain an unverified integral-block claim closing in
2002. Cases 063/066 concern source-identity questions at 50 years; an alias or
relationship alone does not establish the narrower qualifying identity exception.
Cases 064/067 reach a 75-year checkpoint without an approved extension. The
original instruction in 071 is dated 2028; the one in 081 matured in 2025. Requested
review does not have to wait for an automatic age milestone. Cases 099/100 are
ordinary SECRET MDR cases, without prior declassification or release stipulated.

The processing reference date is December 12, 2026. Internal targets are workload
targets, not legal deadlines. An old marking, backlog, missing paper, training
guide or software status confers no authority to retain classification or release
information. Declassification and public access remain distinct questions.

## Authored suggestions and source binding

`../../ai_disposition_reviews.json` contains all 100 completed authored reviews.
The [completion summary](../../../docs/documents_resume_2026-12-12.md) and
[binding validation](../../../docs/document_reviews_2026-12-12/binding_validation.json)
record the checked source/review package. Reviews must
be actual ChatGPT-authored assessments of final source text, with source and
canonical-input hashes, exact evidence, public references, specific rationale and
follow-up checks. Local scripts bind and validate the writing rather than create
review prose from rules. Changed source or decision metadata invalidates a saved
review. A missing review stays explicitly unavailable.

Saved ChatGPT reviews, deterministic process checks, the private Qwen chatbot,
and the later human decision are separate. These suggestions are neither a
private-model quality result nor a government classification/release decision.

## Regeneration

From the application root, use the installed local browser and project Python:

    .venv/bin/python scripts/build_demo_pdfs.py
    .venv/bin/python scripts/update_current_acceptance.py
    .venv/bin/python scripts/assemble_chatgpt_reviews.py --prepare

The builder downloads nothing. It checks three pages, per-page example notices,
complete source paragraphs and final packet text. `--only 63` renders one case
without replacing indexes. Source changes require refreshed indexes and a new
actual model review. Once authored fragments exist, run
`.venv/bin/python scripts/assemble_chatgpt_reviews.py` to validate/package them.
The layout checker requires Playwright and an installed Chromium executable;
see the [optional tooling instructions](../../../README.md#optional-browser-and-pdf-tooling).

`manifest.json` binds PDF hashes/sizes, `upload_profiles.json` stores active
metadata, and `review_bundle_2026-12-12.json` retains exact extracted text and
page/paragraph locations. Parent-directory `authoring/source_authoring_*.json` files hold
the authored narratives. The twelve current factual acceptance inputs are a
separate preparation artifact; rebinding them does not assert a model passed.

## Preserved history

December 9–11 PDFs and frozen `legacy_<date>_*` indexes remain unchanged and
outside active intake. Their earlier markings/content are not endorsed by this
edition. Existing source bodies, viewed advice, assignments, decisions, chats
and audit history remain attached to the original edition when superseded
records are archived. Historical model evaluations are not rewritten as new ones.

The current public-source design and authority catalogue is recorded in
[`ic_corpus_authority_review_2026-12-12.md`](../../../docs/ic_corpus_authority_review_2026-12-12.md); its references provide no actual
agency delegation, case-specific exemption approval, or release determination.
