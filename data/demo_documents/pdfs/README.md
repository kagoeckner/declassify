# Synthetic DoD PDF demonstration set

These PDFs are **UNCLASSIFIED synthetic training documents**. They resemble administrative Department of Defense memoranda only to make the classroom demonstration realistic. They are not authentic DoD records, do not contain CNSI or CUI, and do not represent real people, programs, facilities, countries, operations, or government determinations.

Each PDF is three pages:

1. a memorandum with a prominent training banner and simulated historical marking;
2. a continuation page explaining the bounded review issue; and
3. an enclosure and independent-review worksheet.

Use `upload_profiles.json` for the exact metadata and controlled signals to enter on the declassify upload screen. The profile is part of the test scenario; do not infer a signal from the prose. The richer privacy-release scenario in the seeded JSON records contains fields that the generic upload form does not currently collect.

Rebuild the set from the project root with:

```bash
.venv/bin/python scripts/build_demo_pdfs.py
```

After rebuilding, confirm that every file has exactly three pages, extracts as text, contains the training banner on every page, and matches `manifest.json`.
