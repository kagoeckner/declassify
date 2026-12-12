"""Local guidance provenance and short, source-checked training quotations.

An integrity match establishes which local bytes were used. It establishes
neither current legal applicability nor approval as an operational guide.
Only the fixed catalogue is addressable; browser input never selects a path.
"""

from __future__ import annotations

import hashlib
import io
import json
import re
from datetime import UTC, datetime
from functools import lru_cache
from html.parser import HTMLParser
from pathlib import Path
from typing import Any

from pypdf import PdfReader
from pypdf.errors import PdfReadError

from .settings import PROJECT_ROOT


GUIDANCE_ROOT = PROJECT_ROOT / "data" / "guidance"
_SOURCE_FILES = {
    "DODI-5200.01-CH2": "dodi_5200_01_change_2.pdf",
    "DODM-5200.01-V1-CH3": "dodm_5200_01_volume_1_change_3.pdf",
    "DODM-5200.01-V2-CH4": "dodm_5200_01_volume_2_change_4.pdf",
    "DODM-5200.01-V3-CH3": "dodm_5200_01_volume_3_change_3.pdf",
    "DODM-5200.45": "dodm_5200_45.pdf",
    "DODM-5230.30-CH3": "dodm_5230_30_change_3.pdf",
    "IC-SYNTHETIC-ANALYST-GUIDE-1.1": "ic_synthetic_declassification_analyst_desk_guide_2026-12-12.html",
    "DOD-SYNTHETIC-ANALYST-GUIDE-1.0": "dod_synthetic_declassification_analyst_desk_guide.html",
}
_SYNTHETIC_ID = "IC-SYNTHETIC-ANALYST-GUIDE-1.1"
_SYNTHETIC_IDS = frozenset({_SYNTHETIC_ID, "DOD-SYNTHETIC-ANALYST-GUIDE-1.0"})
DESK_GUIDE_FILENAME = _SOURCE_FILES[_SYNTHETIC_ID]
DESK_GUIDE_URL = f"/guidance/files/{DESK_GUIDE_FILENAME}"
_SOURCE_URLS = {
    "DODI-5200.01-CH2": "https://www.esd.whs.mil/Portals/54/Documents/DD/issuances/dodi/520001p.pdf",
    "DODM-5200.01-V1-CH3": "https://www.esd.whs.mil/Portals/54/Documents/DD/issuances/dodm/520001m_vol1.PDF",
    "DODM-5200.01-V2-CH4": "https://www.esd.whs.mil/Portals/54/Documents/DD/issuances/dodm/520001m_vol2.pdf",
    "DODM-5200.01-V3-CH3": "https://www.dodcui.mil/Portals/109/Documents/Policy%20Docs/DoDM%205200.01%2C%20Vol%203%20DoD%20INFOSEC%20Progam%20--%20Prot%20of%20Class%20Info.pdf",
    "DODM-5200.45": "https://www.esd.whs.mil/Portals/54/Documents/DD/issuances/dodm/520045m.PDF",
    "DODM-5230.30-CH3": "https://www.esd.whs.mil/Portals/54/Documents/DD/issuances/dodm/523030m.pdf",
    **{source_id: None for source_id in _SYNTHETIC_IDS},
}
# These publisher links are references, not downloaded/verified local editions.
# Neither a catalogue edit nor saved finding can introduce another host or URI.
_PUBLIC_REFERENCE_SOURCES = {
    "https://www.archives.gov/files/isoo/notices/isoo-notice-2026-03-department-of-state-referral-waiver-508.pdf": {
        "id": "ISOO-2026-03-STATE-WAIVER",
        "title": "ISOO Notice 2026-03: Department of State referral waiver",
        "version_label": "Notice issued July 9, 2026",
    },
    "https://www.archives.gov/files/isoo/notices/department-of-state-2026-declassification-referral-waiver-508.pdf": {
        "id": "STATE-2026-06-08-REFERRAL-WAIVER",
        "title": "Department of State declassification referral waiver",
        "version_label": "Waiver dated June 8, 2026",
    },
}
_PASSAGE_SOURCES = {
    **{name: _SYNTHETIC_ID for name in (
        "syn-release", "syn-redaction", "syn-retention", "syn-specialist", "syn-missing-info",
        "syn-authority", "syn-equities", "syn-redaction-limit",
    )},
    **{name: "DODM-5200.01-V1-CH3" for name in (
        "official-age", "official-release-boundary", "official-rd-exclusion",
        "official-protection-pending-confirmation", "official-cryptologic",
    )},
    "official-dodi-release": "DODI-5200.01-CH2",
    "official-equal-attention": "DODI-5200.01-CH2",
    "official-mdr-redaction": "DODM-5230.30-CH3",
    "official-mdr-partial": "DODM-5230.30-CH3",
}
_FINDING_PASSAGES = {
    "AUTO-25-PERMANENT": ("official-age",),
    "ATOMIC-RD-FRD-EXCLUDE": ("official-rd-exclusion", "syn-specialist"),
    "ATOMIC-RD-FRD-REFER": ("official-rd-exclusion", "syn-specialist"),
    "GUIDE-AUTHORIZED-REVIEWER": ("syn-authority", "syn-retention"),
    "AUTO-OTHER-EQUITY": ("syn-equities",),
    "RELEASE-SEPARATE-REVIEW": ("official-dodi-release", "official-release-boundary"),
}


class _BodyText(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.skip = 0

    def handle_starttag(self, tag: str, attrs: list) -> None:
        if tag in {"head", "style", "script"}:
            self.skip += 1

    def handle_endtag(self, tag: str) -> None:
        if tag in {"head", "style", "script"}:
            self.skip -= 1

    def handle_data(self, data: str) -> None:
        if not self.skip:
            self.parts.append(data)


def _normalized(text: str) -> str:
    return " ".join(text.split())


def _read_json(filename: str) -> dict[str, Any]:
    try:
        result = json.loads((GUIDANCE_ROOT / filename).read_text(encoding="utf-8"))
        return result if isinstance(result, dict) else {}
    except (OSError, UnicodeError, ValueError):
        return {}


def _records(filename: str, key: str) -> list[dict[str, Any]]:
    rows = _read_json(filename).get(key, [])
    return [row for row in rows if isinstance(row, dict)] if isinstance(rows, list) else []


@lru_cache(maxsize=48)
def _snapshot(path: str, modified_ns: int, size: int) -> tuple[bytes, str, str]:
    content = Path(path).read_bytes()
    return content, hashlib.sha256(content).hexdigest(), datetime.now(UTC).isoformat(timespec="seconds")


def _local_file(filename: str) -> tuple[bytes, str, str] | None:
    source_dir = GUIDANCE_ROOT / "source"
    path = source_dir / filename
    try:
        if path.resolve().parent != source_dir.resolve() or not path.is_file():
            return None
        stat = path.stat()
        return _snapshot(str(path), stat.st_mtime_ns, stat.st_size)
    except OSError:
        return None


def get_guidance_catalog() -> list[dict[str, Any]]:
    """Describe fixed local editions, with cached local integrity-check timestamps."""
    catalogue = {item["id"]: item for item in _records("evidence_catalog.json", "sources") if isinstance(item.get("id"), str)}
    manifest = {item["id"]: item for item in _records("guidance_manifest.json", "sources") if isinstance(item.get("id"), str)}
    result = []
    for source_id, filename in _SOURCE_FILES.items():
        source = catalogue.get(source_id, {})
        original = manifest.get(source_id, {})
        synthetic = source_id in _SYNTHETIC_IDS
        expected_reader = None if synthetic else f"{Path(filename).stem}_demonstration_reader.html"
        warnings: list[str] = []
        expected_hash = source.get("sha256", "")
        metadata_valid = (
            source.get("filename") == original.get("filename") == filename
            and source.get("reader_filename") == original.get("reader_filename") == expected_reader
            and source.get("source_url") == original.get("url") == _SOURCE_URLS[source_id]
            and source.get("effective_date") == original.get("effective_date")
            and source.get("title") == original.get("title")
            and isinstance(expected_hash, str) and re.fullmatch(r"[a-f0-9]{64}", expected_hash) is not None
            and expected_hash == original.get("sha256")
        )
        local = _local_file(filename)
        verified = bool(metadata_valid and local and local[1] == expected_hash)
        if not metadata_valid:
            warnings.append("Catalogue metadata does not match the fixed local source manifest.")
        if local is None:
            warnings.append("Local source copy is unavailable.")
        elif local[1] != expected_hash:
            warnings.append("Local source bytes do not match the recorded SHA-256; this copy is unverified.")
        reader = _local_file(expected_reader) if expected_reader else local
        reader_verified = bool(reader and (reader[1] == source.get("reader_sha256") == original.get("reader_sha256") if expected_reader else verified))
        if expected_reader and not reader_verified:
            warnings.append("The archived synthetic reader wrapper could not be verified; the application reader uses the original PDF independently.")
        source_url = _SOURCE_URLS[source_id]
        result.append({
            "id": source_id,
            "title": source.get("title", source_id),
            "kind": "synthetic_aid" if synthetic else "official_publication",
            "current_training_guide": source_id == _SYNTHETIC_ID,
            "filename": filename,
            "reader_filename": expected_reader,
            "source_url": source_url, "url": source_url,
            "effective_date": source.get("effective_date"),
            "version_label": source.get("version_label", "Local edition not identified"),
            "role": source.get("role", ""),
            "sha256": expected_hash, "source_sha256": expected_hash,
            "actual_sha256": local[1] if local else None,
            "local_verified": verified, "verified": verified,
            "local_checked_at": local[2] if local else None,
            "checked_at": local[2] if local else None,
            "check_label": "Local copy checked",
            "verification_scope": "Local bytes compared with the recorded SHA-256; no publisher or approval check was performed.",
            "approval_status": "Unknown",
            "authority_notice": "Synthetic training aid; not official guidance or declassification authority." if synthetic else "Public reference copy; current applicability and operational approval are unknown.",
            "reader_notice": "Synthetic demonstration reader; the embedded PDF is the unchanged local publication." if not synthetic else "Synthetic demonstration aid; not official agency guidance.",
            "reader_verified": reader_verified,
            "pdf_url": f"/guidance/files/{filename}" if not synthetic else None,
            "reader_url": f"/guidance/files/{expected_reader or filename}" if reader_verified else None,
            "app_reader_url": f"/guidance/read/{source_id}" if verified else None,
            "warnings": warnings,
        })
    return result


def source_id_for_file(filename: str) -> str | None:
    """Resolve only fixed source filenames and their historical reader aliases."""
    for source_id, original in _SOURCE_FILES.items():
        if filename == original or (
            source_id not in _SYNTHETIC_IDS
            and filename == f"{Path(original).stem}_demonstration_reader.html"
        ):
            return source_id
    return None


def get_reference_reader(source_id: str) -> dict[str, Any] | None:
    """Wrap verified original PDF bytes without trusting archived reader markup."""
    if source_id not in _SOURCE_FILES or source_id in _SYNTHETIC_IDS:
        return None
    source = next(item for item in get_guidance_catalog() if item["id"] == source_id)
    if not source["local_verified"]:
        return None
    local = _local_file(_SOURCE_FILES[source_id])
    if local is None or local[1] != source["source_sha256"]:
        return None
    try:
        page_count = len(PdfReader(io.BytesIO(local[0])).pages)
    except (OSError, ValueError, PdfReadError):
        return None
    if not page_count:
        return None
    return {"source": source, "content": local[0], "pdf_page_count": page_count}


def get_desk_guide_view(source_id: str | None = None) -> dict[str, Any] | None:
    """Present the fixed, verified training guide inside the application layout.

    Only this allowlisted source supplies HTML. Uploaded records, model output
    and browser parameters never become trusted markup. Its original bytes and
    citation hashes remain unchanged by the presentation wrapper.
    """
    source_id = _SYNTHETIC_ID if source_id is None else source_id
    if source_id not in _SYNTHETIC_IDS:
        return None
    source = next((item for item in get_guidance_catalog() if item["id"] == source_id), None)
    if not source or not source["local_verified"]:
        return None
    local = _local_file(_SOURCE_FILES[source_id])
    if local is None or local[1] != source["source_sha256"]:
        return None
    try:
        document = local[0].decode("utf-8")
    except UnicodeError:
        return None
    bodies = list(re.finditer(r"<main\b[^>]*>(.*?)</main\s*>", document, flags=re.IGNORECASE | re.DOTALL))
    if len(bodies) != 1 or re.search(r"<main\b", bodies[0].group(1), flags=re.IGNORECASE):
        return None
    return {"source": source, "content": bodies[0].group(1).strip()}


@lru_cache(maxsize=80)
def _extracted_text(path: str, modified_ns: int, size: int, page: int | None) -> str:
    content = _snapshot(path, modified_ns, size)[0]
    if page is not None:
        reader = PdfReader(io.BytesIO(content))
        return _normalized(reader.pages[page - 1].extract_text() or "") if 1 <= page <= len(reader.pages) else ""
    parser = _BodyText()
    parser.feed(content.decode("utf-8"))
    return _normalized(" ".join(parser.parts))


def _verified_passages() -> list[dict[str, Any]]:
    sources = {source["id"]: source for source in get_guidance_catalog()}
    passages = []
    seen = set()
    for configured in _records("evidence_catalog.json", "passages"):
        passage_id = configured.get("id")
        if not isinstance(passage_id, str) or passage_id not in _PASSAGE_SOURCES or passage_id in seen or configured.get("source_id") != _PASSAGE_SOURCES[passage_id]:
            continue
        seen.add(passage_id)
        source = sources[configured["source_id"]]
        text, page, anchor = configured.get("text"), configured.get("pdf_page"), configured.get("anchor")
        if not source["local_verified"] or not isinstance(text, str) or not 1 <= len(text) <= 300:
            continue
        if source["kind"] == "official_publication":
            if type(page) is not int or not 1 <= page <= 1000 or configured.get("document_page") != str(page):
                continue
        elif page is not None or anchor not in {"workflow", "decisions", "equities", "content", "redaction", "quality"}:
            continue
        path = GUIDANCE_ROOT / "source" / source["filename"]
        try:
            stat = path.stat()
            extracted = _extracted_text(str(path), stat.st_mtime_ns, stat.st_size, page)
        except (OSError, ValueError, UnicodeError, IndexError):
            continue
        if _normalized(text) not in extracted:
            continue
        reader_url = source["reader_url"]
        app_reader_url = source["app_reader_url"]
        if reader_url and anchor:
            reader_url += f"#{anchor}"
        if app_reader_url and anchor:
            app_reader_url += f"#{anchor}"
        passages.append({
            "id": passage_id, "source_id": source["id"],
            "title": configured["title"], "source_title": source["title"],
            "section": configured["section"], "text": text,
            "page": page if page is not None else "HTML", "pdf_page": page,
            "document_page": configured.get("document_page"),
            "source_sha256": source["sha256"], "version_label": source["version_label"],
            "kind": source["kind"], "local_verified": True,
            "local_checked_at": source["local_checked_at"],
            "effective_date": source["effective_date"], "approval_status": "Unknown",
            "authority_notice": source["authority_notice"],
            "pdf_url": f"{source['pdf_url']}#page={page}" if page is not None else None,
            "reader_url": reader_url,
            "app_reader_url": app_reader_url,
        })
    return passages


def get_guidance_passage(passage_id: str) -> dict[str, Any] | None:
    if not isinstance(passage_id, str) or passage_id not in _PASSAGE_SOURCES:
        return None
    return next((passage for passage in _verified_passages() if passage["id"] == passage_id), None)


def _result(value: dict[str, Any]) -> dict[str, Any]:
    return value.get("result", value) if isinstance(value.get("result", value), dict) else {}


def _finding_passages(finding_id: str) -> tuple[str, ...]:
    if finding_id.startswith("STATE-"):
        return ("syn-equities", "syn-missing-info") if any(part in finding_id for part in ("UNKNOWN", "NO-EXPRESS", "OUTSIDE")) else ("syn-equities",)
    return _FINDING_PASSAGES.get(finding_id, ())


def available_guidance_passages(document: dict[str, Any], result: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    """Offer verified fixed excerpts; relevant rule references are ordered first."""
    relevant = set()
    for finding in _result(result or {}).get("findings", []):
        if isinstance(finding, dict):
            relevant.update(_finding_passages(str(finding.get("finding_id", finding.get("rule_id", "")))))
    passages = _verified_passages()
    return sorted(passages, key=lambda passage: passage["id"] not in relevant)


def _citation(passage: dict[str, Any]) -> dict[str, Any]:
    return {
        "source_id": passage["source_id"], "title": passage["source_title"],
        "passage_id": passage["id"], "passage_title": passage["title"],
        "section": passage["section"], "page": passage["page"],
        "pdf_page": passage["pdf_page"], "document_page": passage["document_page"],
        "pdf_url": passage["pdf_url"], "reader_url": passage["reader_url"],
        "app_reader_url": passage["app_reader_url"],
        "source_sha256": passage["source_sha256"], "version_label": passage["version_label"],
        "kind": passage["kind"], "local_verified": True, "page_verified": True,
        "quote": passage["text"], "warnings": [],
    }


def _public_reference(reference: dict[str, Any]) -> dict[str, Any] | None:
    """Identify an exact allowlisted publisher URI without asserting its bytes."""
    uri = reference.get("uri")
    source = _PUBLIC_REFERENCE_SOURCES.get(uri) if isinstance(uri, str) else None
    if source is None:
        return None
    raw_page = reference.get("page")
    page = int(raw_page) if type(raw_page) is int or isinstance(raw_page, str) and raw_page in {"1", "2"} else None
    page = page if page in {1, 2} else None
    url = f"{uri}#page={page}" if page else uri
    return {
        "source_id": source["id"], "title": source["title"], "source_title": source["title"],
        "version_label": source["version_label"], "kind": "official_public_reference",
        "public_reference": True, "external_url": url, "url": url,
        "section": str(reference.get("section", "")), "page": page,
        "pdf_page": page, "pdf_page_number": page, "document_page": str(page) if page else None,
        "local_verified": False, "page_verified": False, "quote": None,
        "authority_notice": "Public reference; verify current applicability, equity and agency approval. No local copy or approval is verified.",
        "warnings": [] if page else ["The recorded pinpoint is not a supported page; consult the complete public reference."],
    }


def get_finding_evidence(result: dict[str, Any], document: dict[str, Any]) -> list[dict[str, Any]]:
    """Attach checked local source pinpoints without rewriting historical findings."""
    sources = {source["id"]: source for source in get_guidance_catalog()}
    passages = {passage["id"]: passage for passage in _verified_passages()}
    known_uris = {}
    for source in sources.values():
        for filename in (source["filename"], source["reader_filename"]):
            if filename:
                known_uris[f"/guidance/files/{filename}"] = source["id"]
    results = []
    for finding in _result(result).get("findings", []):
        if not isinstance(finding, dict):
            continue
        finding_id = str(finding.get("finding_id", finding.get("rule_id", "")))
        selected_ids = _finding_passages(finding_id)
        citations = [_citation(passages[passage_id]) for passage_id in selected_ids if passage_id in passages]
        warnings = []
        warning_codes = []
        references = [item for item in finding.get("sources", []) if isinstance(item, dict)]
        if any(known_uris.get(item.get("uri")) in _SYNTHETIC_IDS - {_SYNTHETIC_ID} for item in references):
            warnings.append("Current training context is shown separately from the linked prior guide edition. The stored finding and its historical source have not been rewritten.")
        public_references = [citation for item in references if (citation := _public_reference(item)) is not None]
        if finding_id.startswith("STATE-"):
            if not public_references:
                warning_codes.append("unsupported_scenario_rule")
                warnings.append("Scenario rule not substantiated by the cited source: the synthetic passage explains routing workflow, but does not establish this rule's specific referral or waiver criteria, including date thresholds.")
            for citation in citations:
                citation["support_scope"] = "Workflow context only"
                citation["context_quote"] = citation["quote"]
                citation["quote"] = None
        for passage_id in selected_ids:
            if passage_id not in passages:
                warnings.append("A supporting passage could not be verified against its recorded local source copy.")
        for reference in references:
            public_reference = _public_reference(reference)
            if public_reference is not None:
                if not any(citation["source_id"] == public_reference["source_id"] and citation.get("page") == public_reference["page"] for citation in citations):
                    citations.append(public_reference)
                continue
            source_id = known_uris.get(reference.get("uri"))
            if source_id is None:
                warnings.append("A finding cites a source outside the fixed local catalogue; no source link has been inferred.")
                continue
            source = sources[source_id]
            warnings.extend(source["warnings"])
            if finding_id.startswith("ATOMIC-RD-FRD-") and (reference.get("page") != "52" or "12.e" not in str(reference.get("section", ""))):
                warnings.append("Citation correction: this stored finding referenced RD/FRD at pages 49–50, section 10. The bundled edition places the exclusion in Enclosure 5, paragraph 12.e, page 52; the stored finding has not been rewritten.")
            if not any(citation["source_id"] == source_id for citation in citations):
                historical_citation = {
                    "source_id": source_id, "title": source["title"], "kind": source["kind"],
                    "section": str(reference.get("section", "")), "page": reference.get("page"),
                    "document_page": reference.get("page"), "pdf_page": None,
                    "pdf_url": source["pdf_url"], "reader_url": source["reader_url"],
                    "app_reader_url": source["app_reader_url"],
                    "source_sha256": source["sha256"], "version_label": source["version_label"],
                    "local_verified": source["local_verified"], "page_verified": False,
                    "quote": None, "warnings": ["Source copy identified; this particular pinpoint has not been independently verified."],
                }
                if finding_id.startswith("STATE-") and source["kind"] == "synthetic_aid":
                    historical_citation["support_scope"] = "Workflow context only"
                citations.append(historical_citation)
        results.append({
            "id": finding_id, "title": str(finding.get("title", finding_id)),
            "explanation": str(finding.get("explanation", finding.get("rationale", ""))),
            "evidence": [str(item) for item in finding.get("evidence", []) if isinstance(item, (str, int, float))],
            "citations": citations, "warnings": list(dict.fromkeys(warnings)), "warning_codes": warning_codes,
        })
    return results
