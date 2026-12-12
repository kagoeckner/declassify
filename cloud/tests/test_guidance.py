from __future__ import annotations

import hashlib
import json
import shutil
from pathlib import Path

import pytest
from pypdf import PdfReader

from app import guidance
from app.policy import evaluate_document


ORIGINAL_ROOT = guidance.GUIDANCE_ROOT


@pytest.fixture
def local_catalogue(tmp_path, monkeypatch):
    root = tmp_path / "guidance"
    shutil.copytree(ORIGINAL_ROOT, root)
    monkeypatch.setattr(guidance, "GUIDANCE_ROOT", root)
    return root


def read_catalogue(root):
    return json.loads((root / "evidence_catalog.json").read_text())


def write_catalogue(root, catalogue):
    (root / "evidence_catalog.json").write_text(json.dumps(catalogue, ensure_ascii=False))


def test_catalogue_distinguishes_official_copies_synthetic_aid_and_local_check_scope():
    sources = guidance.get_guidance_catalog()
    assert len(sources) == 8
    synthetic = [source for source in sources if source["kind"] == "synthetic_aid"]
    assert len(synthetic) == 2
    assert {source["id"] for source in synthetic} == guidance._SYNTHETIC_IDS
    assert [source["id"] for source in synthetic if source["current_training_guide"]] == [guidance._SYNTHETIC_ID]
    for source in synthetic:
        assert source["source_url"] is None
        assert source["pdf_url"] is None
        assert "not official" in source["authority_notice"]
    for source in sources:
        assert source["local_verified"] and source["reader_verified"]
        assert source["actual_sha256"] == source["source_sha256"] == source["sha256"]
        assert source["approval_status"] == "Unknown"
        assert source["check_label"] == "Local copy checked"
        assert source["local_checked_at"]
        assert "no publisher or approval check" in source["verification_scope"]
        if source["kind"] == "official_publication":
            assert source["pdf_url"].endswith(source["filename"])
            assert source["reader_url"] != source["pdf_url"]
            assert "Synthetic demonstration reader" in source["reader_notice"]


def test_original_publications_and_reader_hashes_still_match_frozen_manifest():
    manifest = json.loads((ORIGINAL_ROOT / "guidance_manifest.json").read_text())
    for source in manifest["sources"]:
        assert hashlib.sha256((ORIGINAL_ROOT / "source" / source["filename"]).read_bytes()).hexdigest() == source["sha256"]
        if source.get("reader_filename"):
            assert hashlib.sha256((ORIGINAL_ROOT / "source" / source["reader_filename"]).read_bytes()).hexdigest() == source["reader_sha256"]


def test_every_curated_quote_matches_actual_source_and_pdf_page():
    passages = guidance.available_guidance_passages({})
    assert len(passages) == 17
    assert len({passage["id"] for passage in passages}) == len(passages)
    sources = {source["id"]: source for source in guidance.get_guidance_catalog()}
    for passage in passages:
        source = sources[passage["source_id"]]
        path = ORIGINAL_ROOT / "source" / source["filename"]
        assert passage["source_sha256"] == hashlib.sha256(path.read_bytes()).hexdigest()
        if passage["kind"] == "official_publication":
            page = PdfReader(path).pages[passage["pdf_page"] - 1]
            extracted = page.extract_text()
            assert " ".join(passage["text"].split()) in " ".join(extracted.split())
            assert passage["document_page"] == str(passage["pdf_page"])
            assert passage["pdf_url"].endswith(f"#page={passage['pdf_page']}")
        else:
            parser = guidance._BodyText()
            parser.feed(path.read_text())
            assert " ".join(passage["text"].split()) in " ".join(" ".join(parser.parts).split())
            assert passage["pdf_page"] is None and passage["document_page"] is None
            assert passage["pdf_url"] is None
            assert "#" in passage["reader_url"]
        assert passage["local_verified"]
        assert 1 <= len(passage["text"]) <= 250


@pytest.mark.parametrize("passage_id", ["../../secret", "https://example.com", "unknown", None, 1])
def test_only_static_passage_ids_are_addressable(passage_id):
    assert guidance.get_guidance_passage(passage_id) is None


def test_changed_source_disables_its_quotes_and_exposes_integrity_warning(local_catalogue):
    path = local_catalogue / "source" / "dodm_5200_01_volume_1_change_3.pdf"
    with path.open("ab") as stream:
        stream.write(b"\nchanged source\n")
    source = next(source for source in guidance.get_guidance_catalog() if source["id"] == "DODM-5200.01-V1-CH3")
    assert not source["local_verified"]
    assert any("unverified" in warning for warning in source["warnings"])
    assert guidance.get_guidance_passage("official-age") is None
    assert all(passage["source_id"] != source["id"] for passage in guidance.available_guidance_passages({}))
    finding = {"finding_id": "AUTO-25-PERMANENT", "sources": [{
        "uri": "/guidance/files/dodm_5200_01_volume_1_change_3_demonstration_reader.html",
        "page": "51-52", "section": "Enclosure 5, section 12",
    }]}
    evidence = guidance.get_finding_evidence({"findings": [finding]}, {})[0]
    assert evidence["warnings"]
    assert all(citation.get("quote") is None for citation in evidence["citations"])
    assert not evidence["citations"][0]["local_verified"]
    assert "#page=" not in evidence["citations"][0]["pdf_url"]


def test_unverified_reader_does_not_invalidate_original_pdf_or_offer_reader_link(local_catalogue):
    path = local_catalogue / "source" / "dodm_5200_01_volume_1_change_3_demonstration_reader.html"
    path.write_text("<html>Changed wrapper</html>")
    source = next(source for source in guidance.get_guidance_catalog() if source["id"] == "DODM-5200.01-V1-CH3")
    assert source["local_verified"]
    assert not source["reader_verified"]
    assert source["reader_url"] is None
    assert source["pdf_url"]
    assert guidance.get_guidance_passage("official-age")["reader_url"] is None


@pytest.mark.parametrize("change", ["invent_quote", "wrong_pdf_page", "wrong_printed_page", "wrong_source", "invalid_anchor"])
def test_quote_and_locator_corruption_are_rejected(local_catalogue, change):
    catalogue = read_catalogue(local_catalogue)
    passage_id = "syn-release" if change == "invalid_anchor" else "official-age"
    passage = next(passage for passage in catalogue["passages"] if passage["id"] == passage_id)
    if change == "invent_quote":
        passage["text"] = "An invented legal instruction absent from the source."
    elif change == "wrong_pdf_page":
        passage["pdf_page"] = 52
        passage["document_page"] = "52"
    elif change == "wrong_printed_page":
        passage["document_page"] = "999"
    elif change == "wrong_source":
        passage["source_id"] = "DODM-5200.45"
    else:
        passage["anchor"] = "../unexpected"
    write_catalogue(local_catalogue, catalogue)
    assert guidance.get_guidance_passage(passage_id) is None


def test_catalogue_cannot_introduce_arbitrary_paths_urls_or_passage_ids(local_catalogue):
    catalogue = read_catalogue(local_catalogue)
    source = catalogue["sources"][0]
    source["filename"] = "../../private.pdf"
    source["source_url"] = "javascript:alert(1)"
    catalogue["sources"].append({"id": "EVIL", "filename": "/etc/passwd"})
    catalogue["passages"].append({"id": "arbitrary", "source_id": "EVIL", "text": "Injected."})
    write_catalogue(local_catalogue, catalogue)
    sources = guidance.get_guidance_catalog()
    assert len(sources) == 8
    assert not sources[0]["local_verified"]
    assert sources[0]["filename"] == "dodi_5200_01_change_2.pdf"
    assert sources[0]["source_url"].startswith("https://www.esd.whs.mil/")
    assert guidance.get_guidance_passage("arbitrary") is None
    assert guidance.get_guidance_passage("official-dodi-release") is None


def test_source_symlink_outside_fixed_directory_is_not_read(local_catalogue, tmp_path):
    source = local_catalogue / "source" / guidance.DESK_GUIDE_FILENAME
    outside = tmp_path / "private.html"
    outside.write_bytes(source.read_bytes())
    source.unlink()
    source.symlink_to(outside)
    assert guidance.get_guidance_passage("syn-release") is None


def test_record_evidence_and_verified_pinpoint_are_attached_without_modifying_input():
    document = {"id": "AGE", "document_date": "2000-01-01", "classification": "SECRET",
                "permanent_historical_value": True, "review_type": "automatic"}
    result = evaluate_document(document, as_of="2026-12-06").to_dict()
    original = json.dumps(result, sort_keys=True)
    evidence = guidance.get_finding_evidence(result, document)
    age = next(item for item in evidence if item["id"] == "AUTO-25-PERMANENT")
    assert any("origin date" in item for item in age["evidence"])
    assert age["citations"][0]["pdf_page"] == 51
    assert age["citations"][0]["quote"] == guidance.get_guidance_passage("official-age")["text"]
    assert json.dumps(result, sort_keys=True) == original


def test_legacy_rd_citation_is_corrected_transparently_without_rewriting_history():
    finding = {"finding_id": "ATOMIC-RD-FRD-EXCLUDE", "title": "RD/FRD gate", "evidence": ["Declared marking: RD"],
               "sources": [{"uri": "/guidance/files/dodm_5200_01_volume_1_change_3_demonstration_reader.html",
                            "page": "49-50", "section": "Enclosure 5, section 10: RD and FRD"}]}
    result = {"findings": [finding]}
    evidence = guidance.get_finding_evidence(result, {})[0]
    assert any("Citation correction" in warning and "page 52" in warning for warning in evidence["warnings"])
    rd = next(citation for citation in evidence["citations"] if citation["passage_id"] == "official-rd-exclusion")
    assert rd["pdf_page"] == 52 and "12.e" in rd["section"]
    assert result["findings"][0]["sources"][0]["page"] == "49-50"


@pytest.mark.parametrize("finding_id", ["STATE-WAIVE-PRE-1977", "STATE-WAIVE-CONFIDENTIAL-SBU-2006", "STATE-WAIVER-NO-EXPRESS-CATEGORY"])
def test_unsubstantiated_scenario_waiver_is_warned_not_presented_as_matched_quote(finding_id):
    result = {"findings": [{"finding_id": finding_id, "sources": [{
        "uri": "/guidance/files/dod_synthetic_declassification_analyst_desk_guide.html",
        "page": "HTML", "section": "Section 3: External equities and special controls",
    }]}]}
    finding = guidance.get_finding_evidence(result, {})[0]
    assert "unsupported_scenario_rule" in finding["warning_codes"]
    assert any("does not establish" in warning and "date thresholds" in warning for warning in finding["warnings"])
    assert all(citation["quote"] is None and citation["support_scope"] == "Workflow context only" for citation in finding["citations"])
    assert all("1976" not in passage["text"] and "2006" not in passage["text"] for passage in guidance.available_guidance_passages({}, result))


def test_unknown_reference_never_becomes_a_source_link():
    result = {"findings": [{"finding_id": "UNKNOWN", "sources": [{"uri": "javascript:alert(1)", "page": "1", "section": "Invented"}]}]}
    finding = guidance.get_finding_evidence(result, {})[0]
    assert finding["citations"] == []
    assert any("outside the fixed local catalogue" in warning for warning in finding["warnings"])


@pytest.mark.parametrize("uri", list(guidance._PUBLIC_REFERENCE_SOURCES))
def test_current_state_public_references_are_explicit_external_links_without_fabricated_verification(uri):
    original = {"findings": [{"finding_id": "STATE-WAIVE-PRE-1977", "sources": [{"uri": uri, "page": "2", "section": "Public waiver examples"}]}]}
    snapshot = json.dumps(original, sort_keys=True)
    finding = guidance.get_finding_evidence(original, {})[0]
    assert "unsupported_scenario_rule" not in finding["warning_codes"]
    citation = next(item for item in finding["citations"] if item.get("public_reference"))
    assert citation["url"] == citation["external_url"] == f"{uri}#page=2"
    assert citation["pdf_page_number"] == 2 and citation["page_verified"] is False
    assert citation["local_verified"] is False and citation["quote"] is None
    assert "source_sha256" not in citation and "reader_url" not in citation
    assert "No local copy or approval is verified" in citation["authority_notice"]
    assert json.dumps(original, sort_keys=True) == snapshot


@pytest.mark.parametrize("suffix", ["?redirect=https://evil.example/", "#page=2", "/../evil.pdf"])
def test_public_reference_allowlist_does_not_accept_modified_publisher_uris(suffix):
    uri = next(iter(guidance._PUBLIC_REFERENCE_SOURCES)) + suffix
    finding = guidance.get_finding_evidence({"findings": [{"finding_id": "UNKNOWN", "sources": [{"uri": uri, "page": "1"}]}]}, {})[0]
    assert finding["citations"] == []


@pytest.mark.parametrize("page", ["2<script>", True, "999", {}, -1])
def test_public_reference_invalid_pinpoint_opens_only_fixed_full_source(page):
    uri = next(iter(guidance._PUBLIC_REFERENCE_SOURCES))
    finding = guidance.get_finding_evidence({"findings": [{"finding_id": "STATE-WAIVE-PRE-1977", "sources": [{"uri": uri, "page": page}]}]}, {})[0]
    citation = next(item for item in finding["citations"] if item.get("public_reference"))
    assert citation["external_url"] == uri and citation["pdf_page"] is None
    assert citation["warnings"]


def test_policy_citation_revision_matches_observed_pdf_sections():
    policy = json.loads((ORIGINAL_ROOT / "policy_rules.json").read_text())
    assert policy["version"] == policy["profile_version"] == policy["profile"]["version"] == "2026.12.11"
    for key in ("rd_frd_referral", "rd_frd_exclusion"):
        assert policy["sources"][key]["page"] == "52"
        assert "12.e" in policy["sources"][key]["section"]
    volume = PdfReader(ORIGINAL_ROOT / "source" / "dodm_5200_01_volume_1_change_3.pdf")
    assert "Exclusion of RD and FRD" in " ".join(volume.pages[51].extract_text().split())
    instruction = PdfReader(ORIGINAL_ROOT / "source" / "dodi_5200_01_change_2.pdf")
    assert "b. Declassification of information" in " ".join(instruction.pages[1].extract_text().split())
    assert "k. Before being approved for public release" in " ".join(instruction.pages[2].extract_text().split())
    assert policy["sources"]["release_is_separate"]["page"] == "2-3"
