"""Check source integrity and the domain assumptions exposed to training analysts.

These checks inspect the published PDFs and metadata rather than rebuilding them.
They do not contact a model, modify a case database or claim legal authority.
"""
from collections import Counter
from datetime import date
import hashlib
import json
from pathlib import Path
import re

from pypdf import PdfReader
import pytest


PDFS = Path(__file__).resolve().parents[1] / "data/demo_documents/pdfs"
AS_OF = date(2026, 12, 12)


@pytest.fixture(scope="module")
def collection():
    profiles = json.loads((PDFS / "upload_profiles.json").read_text())
    manifest = json.loads((PDFS / "manifest.json").read_text())
    pages = {}
    for filename in profiles:
        reader = PdfReader(PDFS / filename)
        pages[filename] = [" ".join((page.extract_text() or "").split()) for page in reader.pages]
    return profiles, manifest, pages


def indexed(collection):
    return {p["record_id"]: (name, p, collection[2][name]) for name, p in collection[0].items()}


def test_active_collection_has_stable_ids_and_a_mixed_workload(collection):
    profiles, manifest, _ = collection
    assert len(profiles) == len(manifest["documents"]) == 100
    assert {p["record_id"] for p in profiles.values()} == {f"IC-TRN-20261212-{n:03d}" for n in range(1, 101)}
    assert {p["corpus_edition"] for p in profiles.values()} == {"2026-12-12"}
    assert all(p["corpus_active"] for p in profiles.values())
    assert Counter(p["review_type"] for p in profiles.values()) == {
        "AUTOMATIC": 60, "SYSTEMATIC": 10, "MANDATORY_DECLASSIFICATION_REVIEW": 12,
        "FOIA": 10, "SPECIALIST": 6, "STATUS_VERIFICATION": 2,
    }
    assert {d["filename"] for d in manifest["documents"]} == set(profiles)
    assert all(name.startswith("trn_v20261212_") for name in profiles)


def test_all_published_sources_have_three_complete_pages_and_matching_hashes(collection):
    profiles, manifest, pages = collection
    for entry in manifest["documents"]:
        name = entry["filename"]
        payload = (PDFS / name).read_bytes()
        assert hashlib.sha256(payload).hexdigest() == entry["sha256"], name
        assert len(payload) == entry["bytes"], name
        assert entry["record_id"] == profiles[name]["record_id"], name
        assert len(pages[name]) == entry["pages"] == 3, name
        for page in pages[name]:
            assert "UNCLASSIFIED — WHOLLY SYNTHETIC TRAINING MATERIAL" in page, name
            assert "NOT AN AUTHENTIC GOVERNMENT RECORD" in page, name
            assert "NO ACTUAL CLASSIFIED INFORMATION" in page, name
        assert "REVIEW PACKET" not in " ".join(pages[name][:2]), name
        assert "2026 REVIEW PACKET" in pages[name][2], name
        assert "synthetic guide does not authorize continued classification or public release." in pages[name][2], name


def test_historical_date_marking_and_instruction_match_the_surviving_source(collection):
    for name, profile in collection[0].items():
        source = " ".join(collection[2][name][:2])
        packet = profile["review_packet"]
        assert profile["simulated_source_marking"] in source, name
        instruction = packet["original_classification_instruction"]
        assert instruction["text"] in source, name
        if profile["document_date"]:
            origin = date.fromisoformat(profile["document_date"])
            assert origin.isoformat() in source, name
            assert date.fromisoformat(instruction["source_date"]) <= origin, name
            assert date.fromisoformat(packet["received"]) >= origin, name
            if origin.year < 2010:
                assert profile["original_classification"] != "CUI", name
            if origin.year < 1995:
                assert instruction["text"] == ("OADR" if origin.year >= 1982 else "Original legacy instruction not legible; obtain source control record"), name
            elif origin.year < 2003 and not packet["statutory_control"]:
                assert instruction["text"] in {"X1", "X4", "X6"}, name
        else:
            assert "Undated; registry date unresolved" in source, name
            assert instruction["source_date"] is None, name
        assert profile["original_classification"] in profile["simulated_source_marking"], name


def test_internal_targets_are_separate_from_legal_and_request_clocks(collection):
    for name, profile in collection[0].items():
        packet = profile["review_packet"]
        assert packet["route"] == profile["review_type"], name
        assert date.fromisoformat(packet["received"]) <= AS_OF < date.fromisoformat(packet["target_date"]), name
        assert "not a statutory" in packet["target_basis"], name
        if profile["review_type"] in {"FOIA", "MANDATORY_DECLASSIFICATION_REVIEW"}:
            clock = packet["request_clock"]
            assert clock["perfected_receipt_date"] is None, name
            assert clock["deadline"] is None, name
            assert date.fromisoformat(packet["received"]) <= date.fromisoformat(clock["acknowledged"]) <= AS_OF, name
            assert "Verify receipt" in clock["status"], name
        else:
            assert "request_clock" not in packet, name


def test_five_integral_block_claims_use_the_latest_record_date_conditionally(collection):
    cases = indexed(collection)
    integral = {p["record_id"] for p in collection[0].values() if p["review_packet"]["file_block"]["integral"]}
    assert integral == {f"IC-TRN-20261212-{n:03d}" for n in (12, 24, 36, 48, 60)}
    for record_id in integral:
        _, profile, pages = cases[record_id]
        assert profile["document_date"].startswith("2001-")
        assert profile["review_packet"]["file_block"]["latest_record_date"] == "2002-02-15"
        assert profile["review_due_date"] == "2027-12-31"
        assert "verify block qualification" in pages[2]


def test_dated_instructions_mature_independently_of_the_twenty_five_year_clock(collection):
    cases = indexed(collection)
    for record_id, origin, instruction_date in (
        ("IC-TRN-20261212-071", "2018-02-14", "2028-02-14"),
        ("IC-TRN-20261212-081", "2015-05-20", "2025-05-20"),
    ):
        _, profile, pages = cases[record_id]
        instruction = profile["review_packet"]["original_classification_instruction"]
        assert profile["document_date"] == origin
        assert instruction["declassify_on_date"] == instruction_date
        assert instruction["text"] == instruction_date.replace("-", "")
        assert instruction["text"] in pages[0]
        assert instruction_date < f"{date.fromisoformat(profile["document_date"]).year + 25}-12-31"
        assert profile["review_due_date"] is None
    expired = cases["IC-TRN-20261212-081"][1]["review_packet"]
    assert "has passed" in expired["classification_status"]
    assert "do not wait until 25 years" in expired["classification_status"]


def test_fifty_and_seventy_five_year_cases_have_realistic_ages_without_invented_approval(collection):
    cases = indexed(collection)
    for n in (63, 66):
        _, profile, pages = cases[f"IC-TRN-20261212-{n:03d}"]
        assert profile["document_date"].startswith("1976-")
        assert profile["review_packet"]["exemption"]["category"] == "50X1-HUM"
        assert "confidential human-source relationship" in pages[0]
        assert "50-year: 2026-12-31" in pages[2]
    for n in (64, 67):
        _, profile, pages = cases[f"IC-TRN-20261212-{n:03d}"]
        assert profile["document_date"].startswith("1951-")
        assert profile["review_packet"]["exemption"]["category"] is None
        assert "no exceptional continuation is established" in profile["review_packet"]["exemption"]["approval_reference"]
        assert "75-year: 2026-12-31" in pages[2]


def test_no_training_index_masquerades_as_real_retention_authority(collection):
    for name, profile in collection[0].items():
        packet = profile["review_packet"]
        exemption = packet["exemption"]
        assert profile["approved_guide_exemption"] is None, name
        assert profile["retention_recommended"] is False, name
        assert exemption["status"] in {"none", "requires_verification"}, name
        assert exemption["approved_on"] is None and exemption["next_review_date"] is None, name
        assert exemption["verified"] is False and exemption["simulation"] is True, name
        assert "fictional series" in packet["records_series"], name
        assert "no actual NARA accession" in packet["current_custodian"], name
        assert "No extension is presumed" in packet["delay"]["basis"], name
        assert packet["delay"]["deadline"] is None, name


def test_active_examples_are_only_secret_or_top_secret_with_no_cui_or_statutory_cases(collection):
    cases = indexed(collection)
    for name, profile in collection[0].items():
        assert profile["classification"] in {"SECRET", "TOP SECRET"}, name
        assert profile["original_classification"] in {"SECRET", "TOP SECRET"}, name
        assert profile["simulated_source_marking"] == profile["original_classification"], name
        assert profile["markings"] == [profile["original_classification"]], name
        assert profile["review_packet"]["statutory_control"] == "", name
        source = " ".join(collection[2][name])
        assert "CUI" not in source and "CONFIDENTIAL" not in source, name
        assert "(C)" not in source, name
        for page in collection[2][name]:
            assert "EXAMPLE DOCUMENT" in page, name
    for number in range(91, 97):
        _, profile, pages = cases[f"IC-TRN-20261212-{number:03d}"]
        assert profile["review_type"] == "SPECIALIST"
        assert profile["review_due_date"] is None
        assert "annex" in " ".join(pages[:2]).lower()
        assert profile["review_packet"]["specialist_reason"]


def test_unknown_provenance_has_its_own_track_and_former_release_slots_are_mdr(collection):
    cases = indexed(collection)
    for number in (97, 98):
        _, profile, _ = cases[f"IC-TRN-20261212-{number:03d}"]
        assert profile["review_type"] == "STATUS_VERIFICATION"
        assert profile["permanent_historical_value"] == "unknown"
        assert profile["review_packet"]["intake_reason"]
    assert cases["IC-TRN-20261212-097"][1]["document_date"] is None
    for profile in collection[0].values():
        assert profile["prior_declassification_status"] == "NONE"
        assert "declassification_history" not in profile["review_packet"]
        if profile["review_type"] == "AUTOMATIC":
            assert profile["document_date"].startswith("2001-")
            assert profile["permanent_historical_value"] == "true"
    for number in (99, 100):
        profile = cases[f"IC-TRN-20261212-{number:03d}"][1]
        assert profile["review_type"] == "MANDATORY_DECLASSIFICATION_REVIEW"
        assert profile["classification"] == "SECRET"


def test_legacy_sources_remain_byte_identical_and_outside_the_active_manifest(collection):
    active_names = set(collection[0])
    for edition in ("2026-12-09", "2026-12-10", "2026-12-11"):
        legacy = json.loads((PDFS / ("legacy_" + edition + "_manifest.json")).read_text())
        legacy_profiles = json.loads((PDFS / ("legacy_" + edition + "_upload_profiles.json")).read_text())
        assert len(legacy["documents"]) == len(legacy_profiles) == 100
        for entry in legacy["documents"]:
            assert entry["filename"] not in active_names
            payload = (PDFS / entry["filename"]).read_bytes()
            assert hashlib.sha256(payload).hexdigest() == entry["sha256"], entry["filename"]
            assert len(payload) == entry["bytes"], entry["filename"]


def test_ic_genres_originator_ownership_and_original_derivative_blocks_are_distinct(collection):
    agencies = {p["originating_agency"] for p in collection[0].values()}
    assert {"DEFENSE INTELLIGENCE AGENCY", "CENTRAL INTELLIGENCE AGENCY", "NATIONAL SECURITY AGENCY",
            "NATIONAL IMAGERY AND MAPPING AGENCY", "DEPARTMENT OF STATE", "FEDERAL BUREAU OF INVESTIGATION"} <= agencies
    assert len({p["title"].split(" — ")[0] for p in collection[0].values()}) >= 20
    methods = set()
    for name, profile in collection[0].items():
        packet = profile["review_packet"]; method = packet["classification_method"]; methods.add(method)
        source = " ".join(collection[2][name][:2])
        assert "Classified By" in source
        if method == "DERIVATIVE":
            assert "Derived From" in source and "Multiple sources" in source
            assert "Reason Historical EO category" not in source
            assert "fictional source list SYN-SRC-" in source
        else:
            assert method == "ORIGINAL" and "Reason" in source
            assert "Derived From" not in source
        if profile["other_agency_record"]:
            assert profile["originating_agency"] != profile["reviewing_agency"] and profile["referral_required"]
            assert "receiving reviewer cannot clear" in collection[2][name][2]
        if profile["document_date"]:
            year = date.fromisoformat(profile["document_date"]).year
            agency = profile["originating_agency"]
            if agency == "DEFENSE INTELLIGENCE AGENCY": assert year >= 1961
            if agency == "NATIONAL SECURITY AGENCY": assert year >= 1952
            if agency == "NATIONAL IMAGERY AND MAPPING AGENCY": assert 1996 <= year < 2003
            if agency == "NATIONAL GEOSPATIAL-INTELLIGENCE AGENCY": assert year >= 2003
            if agency == "OFFICE OF THE DIRECTOR OF NATIONAL INTELLIGENCE": assert year >= 2005
    assert methods == {"ORIGINAL", "DERIVATIVE"}


def test_signal_evidence_binds_exact_historical_source_spans_and_review_bundle(collection):
    bundle = json.loads((PDFS / "review_bundle_2026-12-12.json").read_text())
    records = {r["record_id"]: r for r in bundle["records"]}
    assert len(records) == 100 and bundle["corpus_edition"] == "2026-12-12"
    for profile in collection[0].values():
        record = records[profile["record_id"]]; packet = profile["review_packet"]; body = record["body"]
        assert record["profile"] == profile
        assert hashlib.sha256(body.encode()).hexdigest() == record["body_sha256"]
        assert body == "\n\n".join(record["pages"])
        assert packet["evidence_schema_version"] == 1 and packet["requires_content_signal_evidence"]
        assert {item["signal"] for item in packet["content_signal_evidence"]} == set(profile["content_signals"])
        for item in packet["evidence_items"]:
            assert item["field"] == "content_signals" and item["source_role"] == "historical_source"
            assert item["source_page"] in {1, 2}
            assert body[item["start"]:item["end"]] == item["quote"]
            boundary = packet["source_page_ranges"][item["source_page"] - 1]
            assert boundary["start"] <= item["start"] < item["end"] <= boundary["end"]
        assert all(item["quote"] == body[item["start"]:item["end"]] for item in record["source_paragraphs"])


def test_future_acceptance_probe_excerpt_exists_in_the_active_source(collection):
    import runpy

    probe = runpy.run_path(str(PDFS.parents[2] / "scripts/check_live_deployment.py"))
    _, profile, pages = indexed(collection)[probe["DOCUMENT_ID"]]
    assert profile["review_type"] == "AUTOMATIC"
    assert profile["review_packet"]["statutory_control"] == ""
    assert probe["EXCERPT"] in " ".join(pages[:2])


def test_example_narratives_are_distinct_and_do_not_reintroduce_real_foreign_subjects(collection):
    bundle = json.loads((PDFS / "review_bundle_2026-12-12.json").read_text())
    assessments = {" ".join(item["source_paragraphs"][1]["quote"].split()) for item in bundle["records"]}
    assert len(assessments) == 100
    # Guard against common accidental substitutions when extending this authored
    # fictional set. This is a regression screen, not a universal entity detector.
    forbidden = (
        "China", "Russia", "Ukraine", "Iran", "Israel", "France", "Germany",
        "Japan", "North Korea", "South Korea", "United Kingdom", "Britain",
        "India", "Pakistan", "Canada", "Mexico", "Saudi Arabia", "Iraq", "Syria",
        "Taiwan", "Afghanistan", "Vladimir Putin", "Xi Jinping", "Emmanuel Macron",
        "Kim Jong Un", "Benjamin Netanyahu", "Volodymyr Zelensky", "Narendra Modi",
    )
    for name, _, pages in indexed(collection).values():
        text = " ".join(pages[:2])
        assert not any(re.search(r"\b" + re.escape(term) + r"\b", text, re.I) for term in forbidden), name
