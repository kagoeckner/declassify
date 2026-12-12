#!/usr/bin/env python3
"""Download the public guidance pack and record content hashes.

The official sources are public Department of Defense issuances. The bundle also includes
versioned, clearly labeled synthetic analyst desk guides for classroom demonstration.
"""

from __future__ import annotations

import hashlib
import html
import json
from datetime import UTC, datetime
from pathlib import Path

import requests


ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / "data" / "guidance" / "source"
MANIFEST = ROOT / "data" / "guidance" / "guidance_manifest.json"

SOURCES = [
    {
        "id": "DODI-5200.01-CH2",
        "title": "DoD Information Security Program and Protection of Sensitive Compartmented Information",
        "url": "https://www.esd.whs.mil/Portals/54/Documents/DD/issuances/dodi/520001p.pdf",
        "filename": "dodi_5200_01_change_2.pdf",
        "effective_date": "2020-10-01",
        "role": "Department-wide policy, responsibilities, and equal attention to declassification",
    },
    {
        "id": "DODM-5200.01-V1-CH3",
        "title": "DoD Information Security Program: Overview, Classification, and Declassification",
        "url": "https://www.esd.whs.mil/Portals/54/Documents/DD/issuances/dodm/520001m_vol1.PDF",
        "filename": "dodm_5200_01_volume_1_change_3.pdf",
        "effective_date": "2025-01-17",
        "role": "Automatic, systematic, and mandatory declassification procedures",
    },
    {
        "id": "DODM-5200.01-V2-CH4",
        "title": "DoD Information Security Program: Marking of Information",
        "url": "https://www.esd.whs.mil/Portals/54/Documents/DD/issuances/dodm/520001m_vol2.pdf",
        "filename": "dodm_5200_01_volume_2_change_4.pdf",
        "effective_date": "2020-07-28",
        "role": "Banner, portion, declassification, and special-control marking rules",
    },
    {
        "id": "DODM-5200.01-V3-CH3",
        "title": "DoD Information Security Program: Protection of Classified Information",
        "url": "https://www.dodcui.mil/Portals/109/Documents/Policy%20Docs/DoDM%205200.01%2C%20Vol%203%20DoD%20INFOSEC%20Progam%20--%20Prot%20of%20Class%20Info.pdf",
        "filename": "dodm_5200_01_volume_3_change_3.pdf",
        "effective_date": "2020-07-28",
        "role": "Safeguarding and handling controls during review",
    },
    {
        "id": "DODM-5200.45",
        "title": "Original Classification Authority and Writing a Security Classification Guide",
        "url": "https://www.esd.whs.mil/Portals/54/Documents/DD/issuances/dodm/520045m.PDF",
        "filename": "dodm_5200_45.pdf",
        "effective_date": "2025-01-17",
        "role": "Guide construction, information-element specificity, and authority controls",
    },
    {
        "id": "DODM-5230.30-CH3",
        "title": "DoD Mandatory Declassification Review Program",
        "url": "https://www.esd.whs.mil/Portals/54/Documents/DD/issuances/dodm/523030m.pdf",
        "filename": "dodm_5230_30_change_3.pdf",
        "effective_date": "2022-02-08",
        "role": "Mandatory Declassification Review intake, processing, denial, and appeal procedures",
    },
    {
        "id": "IC-SYNTHETIC-ANALYST-GUIDE-1.1",
        "title": "Historical Declassification Analyst Desk Guide — Synthetic Training Aid",
        "url": None,
        "filename": "ic_synthetic_declassification_analyst_desk_guide_2026-12-12.html",
        "effective_date": "2026-12-12",
        "role": "Current fictional IC-record exercise workflow; originating-agency scope, public references and no operational approval",
        "local": True,
        "synthetic": True,
    },
    {
        "id": "DOD-SYNTHETIC-ANALYST-GUIDE-1.0",
        "title": "DoD Historical Declassification Analyst Desk Guide — Synthetic Demonstration Aid",
        "url": None,
        "filename": "dod_synthetic_declassification_analyst_desk_guide.html",
        "effective_date": "2026-12-10",
        "role": "Concrete analyst workflow, decision, routing, redaction, and quality-control training",
        "local": True,
        "synthetic": True,
    },
]


def demonstration_reader(source: dict) -> bytes:
    title = html.escape(source["title"])
    role = html.escape(source["role"])
    filename = html.escape(source["filename"], quote=True)
    effective = html.escape(source.get("effective_date") or "See publication")
    value = f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{title} — Local Demonstration Reader</title><style>
:root{{--navy:#162e51;--blue:#005ea8;--line:#a9aeb1;--paper:#fff;--wash:#f5f6f7;--red:#b50909}}
*{{box-sizing:border-box}}body{{margin:0;background:var(--wash);color:#1b1b1b;font:16px/1.55 Arial,sans-serif}}
header,main,footer{{max-width:1120px;margin:auto;background:var(--paper)}}header{{padding:2rem 3rem 1.4rem;border-top:14px solid var(--navy);border-bottom:4px solid var(--blue)}}
main{{padding:1.4rem 3rem 3rem}}footer{{padding:1rem 3rem;border-top:1px solid var(--line);font-size:.8rem;color:#565c65}}
h1{{font:700 2rem/1.15 Georgia,serif;color:var(--navy);margin:.4rem 0}}.banner{{background:#e7f6f8;border:2px solid var(--blue);color:var(--navy);font-weight:700;text-align:center;padding:.55rem}}
.meta{{display:grid;grid-template-columns:10rem 1fr;gap:.35rem 1rem;margin-top:1.2rem}}.meta strong{{color:var(--navy)}}
.notice{{border-left:6px solid var(--red);background:#fbecec;padding:1rem 1.2rem;margin:0 0 1.2rem}}object{{width:100%;height:78vh;min-height:720px;border:1px solid var(--line)}}
a{{color:var(--blue)}}@media(max-width:720px){{header,main,footer{{padding-left:1rem;padding-right:1rem}}object{{min-height:560px}}}}
</style></head><body><header><div class="banner">LOCAL DOD PUBLICATION — SYNTHETIC DEMONSTRATION READER</div><p>DEPARTMENT OF DEFENSE PUBLICATION</p><h1>{title}</h1>
<div class="meta"><strong>Purpose</strong><span>{role}</span><strong>Effective</strong><span>{effective}</span><strong>Local source</strong><span>{filename}</span></div></header>
<main><div class="notice"><strong>Presentation notice.</strong> The publication below is an unchanged local copy of the official DoD PDF. Only this surrounding reader is a synthetic demonstration aid.</div>
<object data="{filename}" type="application/pdf"><p>This browser cannot embed the PDF. <a href="{filename}">Open the local publication</a>.</p></object></main>
<footer>LOCAL DEMONSTRATION READER — SOURCE PUBLICATION RETAINED WITHOUT MODIFICATION</footer></body></html>"""
    return value.encode("utf-8")


def main() -> None:
    OUTPUT.mkdir(parents=True, exist_ok=True)
    entries = []
    linked_sources = []
    failures = []
    for source in SOURCES:
        if source.get("local") is True:
            target = OUTPUT / source["filename"]
            if not target.is_file():
                failures.append({"id": source["id"], "error": "Configured local guidance file is missing"})
                continue
            payload = target.read_bytes()
            media_type = "text/html" if target.suffix.lower() == ".html" else "application/octet-stream"
            entries.append({**source, "sha256": hashlib.sha256(payload).hexdigest(), "bytes": len(payload), "media_type": media_type})
            print(f"included local {source['id']}: {target.name} ({len(payload):,} bytes)")
            continue
        try:
            response = requests.get(
                source["url"],
                headers={
                    "User-Agent": "Mozilla/5.0 (compatible; Declassify-ResearchPrototype/0.1)",
                    "Referer": "https://www.archives.gov/",
                },
                timeout=60,
            )
            response.raise_for_status()
            payload = response.content
            media_type = response.headers.get("content-type", "application/octet-stream").split(";", 1)[0]
        except requests.RequestException as exc:
            failures.append({"id": source["id"], "url": source["url"], "error": str(exc)})
            print(f"FAILED {source['id']}: {exc}")
            continue
        target = OUTPUT / source["filename"]
        target.write_bytes(payload)
        reader_filename = f"{target.stem}_demonstration_reader.html"
        reader_payload = demonstration_reader(source)
        (OUTPUT / reader_filename).write_bytes(reader_payload)
        entries.append(
            {
                **source,
                "sha256": hashlib.sha256(payload).hexdigest(),
                "bytes": len(payload),
                "media_type": media_type,
                "reader_filename": reader_filename,
                "reader_sha256": hashlib.sha256(reader_payload).hexdigest(),
                "reader_bytes": len(reader_payload),
            }
        )
        print(f"downloaded {source['id']}: {target.name} ({len(payload):,} bytes)")

    expected_files = {source["filename"] for source in SOURCES}
    expected_files.update(
        f"{Path(source['filename']).stem}_demonstration_reader.html"
        for source in SOURCES if not source.get("local")
    )
    for stale in OUTPUT.iterdir():
        if stale.is_file() and stale.name not in expected_files:
            stale.unlink()
            print(f"removed stale non-DoD guidance: {stale.name}")

    manifest = {
        "manifest_version": "1.0",
        "generated_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "classification": "UNCLASSIFIED",
        "warning": "DoD-focused local publication set and synthetic demonstration aid.",
        "sources": entries,
        "linked_sources": linked_sources,
        "failures": failures,
    }
    MANIFEST.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    print(f"wrote {MANIFEST}")
    if failures:
        raise SystemExit(f"{len(failures)} source download(s) failed; inspect the manifest")


if __name__ == "__main__":
    main()
