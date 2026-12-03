# Baseline provenance and exclusions

Prepared November 27, 2026 from Kyle's existing Ethics in AI final project,
`declassification_review_portal`. The original was left unchanged. Its application
code and synthetic training fixtures are reused with the workspace owner's
instruction to extend that portal for the cloud computing final.

The copied application modules, templates, styles, scripts and original tests
are listed with content hashes in `docs/baseline_source_manifest.json`. The cloud
baseline's README, package metadata, environment example, ignore rules, reduced
bootstrap and development-requirements file were prepared for this derivative.
Application behavior was not changed at this checkpoint.

The included reference materials retain their issuer URLs and file hashes in
`data/guidance/guidance_manifest.json`. These are a frozen public-source snapshot
and one explicitly synthetic analyst desk guide; their presence does not claim
current legal authority or agency approval. The five top-level document JSON
fixtures and 100 generated PDF fixtures are synthetic. Each PDF's expected hash,
page count and handling label is in `data/demo_documents/pdfs/manifest.json`;
their generator and existing training-data README are retained.

No top-level software LICENSE, COPYING or NOTICE file was present in the source
portal. None was substituted or invented. Dependencies remain subject to their
respective distributions' licenses. Presentation fonts and their license files
were not copied because those fonts are not used by this application package.

The copy used an explicit allowlist instead of copying the containing education
repository. It excluded:

- runtime databases, sessions, account hashes, logs and generated runtime files;
- virtual environments, caches and Git history;
- legacy beta projects and any legacy API-key mechanisms/files;
- office/browser profiles, slides, presentations, screenshots and publication site;
- previous dependency audit/SBOM artifacts and the old full-environment lock;
- unrelated course files, prior build/evaluation journals and education history.

The original source's local-demo password literals remain in its unchanged code
and login template. They are labeled demonstration credentials, not real account
secrets. Cloud account management must replace this demo-seeding behavior before
deployment. Scan findings never include secret values in the provenance report.
