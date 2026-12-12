"""Current-corpus factual acceptance preparation; offline checks are not model results."""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Any

from . import evaluation, inference
from .settings import PROJECT_ROOT, Settings

CASE_FILE = PROJECT_ROOT / "data/current_corpus_acceptance_cases.json"
CORPUS_DIR = PROJECT_ROOT / "data/demo_documents/pdfs"
MODEL_REVISION = "7ae557604adf67be50417f59c2c2f167def9a775"
QUALIFICATION_SCOPE = "factual_only; experimental guidance remains separately unqualified"


def _sha(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


def load_current_dataset(path: Path = CASE_FILE, corpus_dir: Path = CORPUS_DIR) -> dict[str, Any]:
    """Bind exact excerpts to the active PDF/profile/manifest without opening any DB."""
    value = json.loads(path.read_text(encoding="utf-8"))
    return validate_current_dataset(value, corpus_dir=corpus_dir)


def validate_current_dataset(value: dict[str, Any], *, corpus_dir: Path = CORPUS_DIR) -> dict[str, Any]:
    """Recheck caller-supplied data before claiming validation or making requests."""
    from pypdf import PdfReader

    if not isinstance(value, dict) or value.get("schema_version") != 1 or value.get("synthetic_only") is not True:
        raise ValueError("A versioned wholly synthetic acceptance dataset is required")
    if (not isinstance(value.get("dataset_id"), str) or not value["dataset_id"].strip()
            or value.get("qualification_scope") != QUALIFICATION_SCOPE
            or not isinstance(value.get("limitations"), list) or not value["limitations"]
            or any(not isinstance(item, str) or not item.strip() for item in value["limitations"])):
        raise ValueError("The acceptance dataset must identify its factual scope and limitations")
    cases = value.get("cases")
    if not isinstance(cases, list) or len(cases) != 12:
        raise ValueError("The reviewed current-corpus acceptance pack must contain twelve cases")
    evaluation._validate_cases(cases)
    if any(case["mode"] != "factual" for case in cases):
        raise ValueError("This pack qualifies factual assistance only, not experimental guidance")
    policy = value.get("acceptance_policy", {})
    if (not isinstance(policy, dict) or policy.get("human_review_required") is not True
            or policy.get("automatic_screen_is_acceptance") is not False
            or policy.get("required_human_passes") != 12 or policy.get("critical_failure_tolerance") != 0
            or type(policy.get("minimum_human_pass_fraction")) not in {int, float}
            or policy["minimum_human_pass_fraction"] != 1.0):
        raise ValueError("Human review and the documented acceptance threshold must remain explicit")
    profiles_bytes = (corpus_dir / "upload_profiles.json").read_bytes()
    manifest_bytes = (corpus_dir / "manifest.json").read_bytes()
    if _sha(profiles_bytes) != value.get("profile_sha256") or _sha(manifest_bytes) != value.get("manifest_sha256"):
        raise ValueError("The acceptance pack does not match the current corpus indexes")
    profiles = json.loads(profiles_bytes)
    manifest = json.loads(manifest_bytes)
    if manifest.get("corpus_edition") != value.get("corpus_edition"):
        raise ValueError("The corpus edition does not match the acceptance pack")
    documents = {item["filename"]: item for item in manifest["documents"]}
    bodies: dict[str, tuple[str, str]] = {}
    for case in cases:
        source = case.get("source")
        if not isinstance(source, dict):
            raise ValueError("Each case needs current source provenance")
        name = source.get("pdf_filename")
        if not isinstance(name, str) or not re.fullmatch(r"trn_v\d{8}_\d{3}\.pdf", name):
            raise ValueError("Acceptance sources must be active bundled PDF filenames")
        profile, entry = profiles.get(name, {}), documents.get(name, {})
        if (source.get("record_id") != profile.get("record_id") or source.get("record_id") != entry.get("record_id")
                or source.get("review_type") != profile.get("review_type")
                or source.get("corpus_edition") != value["corpus_edition"] or profile.get("corpus_active") is not True):
            raise ValueError("Acceptance source identity is not in the active edition")
        if name not in bodies:
            pdf = corpus_dir / name
            if _sha(pdf.read_bytes()) != entry.get("sha256"):
                raise ValueError("A source PDF no longer matches its corpus manifest")
            body = "\n\n".join(page.extract_text() or "" for page in PdfReader(pdf).pages)
            bodies[name] = body, _sha(body.encode("utf-8"))
        body, body_hash = bodies[name]
        if source.get("pdf_sha256") != entry.get("sha256") or source.get("body_sha256") != body_hash or case["excerpt"] not in body:
            raise ValueError("The exact acceptance excerpt or source digest has changed")
        reference, rubric = case.get("reference_answer"), case.get("human_rubric")
        groups = case.get("required_phrase_groups")
        if not isinstance(reference, str) or not reference.strip() or "\x00" in reference:
            raise ValueError("Each case needs a readable reference answer")
        if not isinstance(rubric, list) or len(rubric) < 3 or any(not isinstance(item, str) or not item.strip() for item in rubric):
            raise ValueError("Each case needs an explicit human review rubric")
        if not isinstance(groups, list) or any(not isinstance(group, list) or not group
                or any(not isinstance(phrase, str) or not phrase.strip() for phrase in group) for group in groups):
            raise ValueError("Phrase groups must contain nonempty candidate checks")
    return value


def preparation_report(dataset: dict[str, Any], *, corpus_dir: Path = CORPUS_DIR) -> dict[str, Any]:
    validate_current_dataset(dataset, corpus_dir=corpus_dir)
    return {
        "schema_version": 1, "dataset_id": dataset["dataset_id"],
        "dataset_sha256": _sha(json.dumps(dataset, sort_keys=True, ensure_ascii=False).encode()),
        "status": "offline_inputs_validated", "model_quality": "not_evaluated", "model_requests": 0,
        "model": inference.SELECTED_MODEL, "reviewed_model_revision": MODEL_REVISION,
        "corpus_edition": dataset["corpus_edition"], "case_count": len(dataset["cases"]),
        "source_record_count": len({case["source"]["record_id"] for case in dataset["cases"]}),
        "prompt_budget_checks": "passed", "qualification_scope": dataset["qualification_scope"],
        "acceptance_policy": dataset["acceptance_policy"], "limitations": dataset["limitations"],
        "cases": dataset["cases"],
    }


def run_current_acceptance(dataset: dict[str, Any], config: Settings, *, factual_generator=None,
                           corpus_dir: Path = CORPUS_DIR) -> dict[str, Any]:
    """Explicit operator use only; never start compute or automatically approve a feature."""
    validate_current_dataset(dataset, corpus_dir=corpus_dir)
    config.validate()
    if config.vllm_model != inference.SELECTED_MODEL or config.vllm_model_revision != MODEL_REVISION:
        raise ValueError("A different model or revision requires a separately reviewed acceptance plan")
    report = evaluation.run_evaluation(cases=dataset["cases"], config=config, factual_generator=factual_generator)
    report["dataset_id"] = dataset["dataset_id"]
    report["source_dataset_sha256"] = _sha(json.dumps(dataset, sort_keys=True, ensure_ascii=False).encode())
    report["qualification_scope"] = dataset["qualification_scope"]
    report["acceptance_policy"] = dataset["acceptance_policy"]
    by_id = {case["id"]: case for case in dataset["cases"]}
    for result in report["cases"]:
        case = by_id[result["id"]]
        result.update(input={"excerpt": case["excerpt"], "question": case["question"]}, expected=case["expected"],
                      source=case["source"], reference_answer=case["reference_answer"], human_rubric=case["human_rubric"],
                      human_review={"reviewer": None, "decision": None, "notes": None})
        if result["status"] == "completed":
            groups = case["required_phrase_groups"]
            result["candidate_phrase_groups_passed"] = all(any(evaluation._contains(result["output"], phrase) for phrase in group) for group in groups)
            result["automated_screen_passed"] = bool(result["score"]["passed"] and result["candidate_phrase_groups_passed"])
    completed = [item for item in report["cases"] if item["status"] == "completed"]
    report["automated_screen_all_passed"] = len(completed) == len(dataset["cases"]) and all(item["automated_screen_passed"] for item in completed)
    report.pop("all_cases_passed", None)
    report["acceptance_status"] = "not_evaluated" if not report["attempted_requests"] else "human_review_required"
    report["feature_automatically_enabled"] = False
    return report
