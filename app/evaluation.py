"""Reproducible synthetic checks for the actual configured private model.

Scoring is deliberately transparent: expected phrases, abstention and exact
source-quote membership. These checks do not establish general accuracy or
validate the model's reasoning. They never read or write the application DB.
"""

from __future__ import annotations

import hashlib
import json
import re
import unicodedata
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from . import inference
from .settings import PROJECT_ROOT, Settings, settings


CASE_FILE = PROJECT_ROOT / "data" / "evaluation_cases.json"
ABSTENTION_PHRASES = (
    "cannot determine", "can't determine", "not specified", "not provided",
    "not mentioned", "not stated", "no information", "insufficient evidence",
    "does not specify", "doesn't specify", "unknown", "not enough information",
)
LIMITATIONS = [
    "A small fixed synthetic regression set is not a population accuracy estimate.",
    "Phrase scoring can miss paraphrases, negation and incorrect relationships.",
    "Exact quote membership does not establish correct reasoning or authorize release.",
    "Failed requests have no accuracy score; a blocked service is not a model-quality failure.",
    "Raw response text is available only for validated results; rejected responses are not exposed by the adapter.",
]


def load_cases(path: Path = CASE_FILE) -> list[dict[str, Any]]:
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict) or value.get("synthetic_only") is not True:
        raise ValueError("The evaluation dataset must explicitly contain synthetic cases only")
    cases = value.get("cases")
    if not isinstance(cases, list) or not 8 <= len(cases) <= 12:
        raise ValueError("The fixed evaluation dataset must contain 8–12 cases")
    _validate_cases(cases)
    return cases


def _validate_cases(cases: list[dict[str, Any]]) -> None:
    if not isinstance(cases, list) or not 1 <= len(cases) <= 12:
        raise ValueError("Evaluation requires 1–12 cases")
    seen = set()
    for case in cases:
        if not isinstance(case, dict):
            raise ValueError("Invalid evaluation case")
        case_id = case.get("id")
        if not isinstance(case_id, str) or not re.fullmatch(r"[a-z0-9-]{1,64}", case_id) or case_id in seen:
            raise ValueError("Evaluation case IDs must be unique lowercase names")
        seen.add(case_id)
        mode = case.get("mode")
        if mode == "factual":
            inference.validate_model_input(case.get("excerpt"), case.get("question"))
        elif mode == "guidance":
            inference.validate_guidance_input(case.get("excerpt"), case.get("question"), case.get("guidance_passage"))
        else:
            raise ValueError("Unknown evaluation mode")
        expected = case.get("expected")
        if (
            not isinstance(expected, dict) or not isinstance(expected.get("status"), str)
            or expected["status"] not in {"supported", "insufficient_evidence"}
        ):
            raise ValueError("Each evaluation case needs an expected evidence status")
        for name in ("accepted_phrases", "forbidden_phrases"):
            phrases = expected.get(name, [])
            if not isinstance(phrases, list) or any(not isinstance(text, str) or not text.strip() for text in phrases):
                raise ValueError("Evaluation phrases must be nonempty strings")
        if expected["status"] == "supported" and not expected.get("accepted_phrases"):
            raise ValueError("Answerable cases need accepted fact phrases")


def _normalized(text: str) -> str:
    text = unicodedata.normalize("NFKC", text).casefold()
    return " ".join(re.findall(r"\w+", text))


def _contains(text: str, phrase: str) -> bool:
    needle = _normalized(phrase)
    return bool(needle) and f" {needle} " in f" {_normalized(text)} "


def score_answer(case: dict[str, Any], answer: inference.GeneratedAnswer) -> dict[str, Any]:
    """Return inspectable checks, keeping source membership separate from meaning."""
    expected = case["expected"]
    support = answer.generation_settings.get("support", {}) if case["mode"] == "guidance" else {}
    abstention = support.get("status") == "insufficient_evidence" or any(
        _contains(answer.output, phrase) for phrase in ABSTENTION_PHRASES
    )
    expected_abstention = expected["status"] == "insufficient_evidence"
    matched = [phrase for phrase in expected.get("accepted_phrases", []) if _contains(answer.output, phrase)]
    forbidden = [phrase for phrase in expected.get("forbidden_phrases", []) if _contains(answer.output, phrase)]
    fact_correct = abstention if expected_abstention else bool(matched) and not abstention
    citation_valid = None
    evidence_matches = None
    status_matches = True
    if case["mode"] == "guidance":
        status_matches = support.get("status") == expected["status"]
        record_quote = support.get("record_quote")
        guidance_quote = support.get("guidance_quote")
        if support.get("status") == "supported":
            citation_valid = (
                isinstance(record_quote, str) and bool(record_quote.strip()) and record_quote in case["excerpt"]
                and isinstance(guidance_quote, str) and bool(guidance_quote.strip())
                and guidance_quote in case["guidance_passage"]["text"]
            )
            evidence_matches = bool(citation_valid) and all(
                _contains(quote, expected[name]) for quote, name in (
                    (record_quote, "record_quote_contains"), (guidance_quote, "guidance_quote_contains")
                ) if name in expected
            )
        elif support.get("status") == "insufficient_evidence":
            citation_valid = record_quote == "" and guidance_quote == ""
            evidence_matches = citation_valid and expected_abstention
        else:
            citation_valid = evidence_matches = False
    correct = bool(fact_correct and status_matches and not forbidden)
    return {
        "answer_correct": correct,
        "abstention_detected": abstention,
        "abstention_correct": abstention == expected_abstention,
        "citation_valid": citation_valid,
        "evidence_matches_expected": evidence_matches,
        "matched_phrases": matched,
        "forbidden_phrases_found": forbidden,
        "passed": correct and (citation_valid is not False) and (evidence_matches is not False),
        "human_review_required": True,
    }


def run_evaluation(
    *,
    cases: list[dict[str, Any]] | None = None,
    config: Settings = settings,
    factual_generator: Callable | None = None,
    guidance_generator: Callable | None = None,
) -> dict[str, Any]:
    """Use real adapters by default; explicit injected test doubles are labeled.

    A service outage, busy service or timeout stops the remaining cases instead
    of reporting them as incorrect answers. No model is started by this module.
    """
    cases = load_cases() if cases is None else cases
    _validate_cases(cases)
    injected = factual_generator is not None or guidance_generator is not None
    if injected and any(
        case["mode"] == "factual" and factual_generator is None
        or case["mode"] == "guidance" and guidance_generator is None for case in cases
    ):
        raise ValueError("Explicit test doubles must cover every case mode")
    factual_generator = factual_generator or inference.generate_answer
    guidance_generator = guidance_generator or inference.generate_guidance_answer
    report: dict[str, Any] = {
        "schema_version": 1,
        "created_at_utc": datetime.now(UTC).isoformat(timespec="seconds"),
        "execution_backend": "injected_test_double" if injected else "real_private_service",
        "dataset_sha256": hashlib.sha256(json.dumps(cases, sort_keys=True, ensure_ascii=False).encode()).hexdigest(),
        "model": getattr(config, "vllm_model", ""),
        "declared_model_revision": getattr(config, "vllm_model_revision", ""),
        "human_review_required": True,
        "limitations": LIMITATIONS,
        "executed_case_definition": "Cases with a validated model result available for scoring.",
        "attempted_requests": 0,
        "executed_cases": 0,
        "cases": [{"id": case["id"], "mode": case["mode"], "status": "not_run"} for case in cases],
    }
    stop_code = None if inference.is_configured(config) else "unavailable"
    for case, result in zip(cases, report["cases"], strict=True):
        if stop_code:
            result["not_run_reason"] = stop_code
            continue
        report["attempted_requests"] += 1
        try:
            if case["mode"] == "guidance":
                answer = guidance_generator(case["excerpt"], case["question"], case["guidance_passage"], config=config)
            else:
                answer = factual_generator(case["excerpt"], case["question"], config=config)
        except inference.InferenceError as error:
            code = (
                "unavailable" if isinstance(error, inference.InferenceUnavailable) else
                "timeout" if isinstance(error, inference.InferenceTimeout) else
                "busy" if isinstance(error, inference.InferenceBusy) else "invalid_response"
            )
            result.update(status="request_failed", error_code=code)
            if code != "invalid_response":
                stop_code = code
            continue
        except inference.InvalidModelInput:
            result.update(status="not_run", not_run_reason="invalid_case_input")
            stop_code = "invalid_case_input"
            continue
        report["executed_cases"] += 1
        result.update(
            status="completed",
            input={key: case[key] for key in ("excerpt", "question", "guidance_passage") if key in case},
            expected=case["expected"],
            model=answer.model,
            model_revision=answer.model_revision,
            generation_settings=answer.generation_settings,
            latency_seconds=answer.elapsed_seconds,
            request_id=answer.request_id,
            prompt=answer.prompt,
            output=answer.output,
            raw_response=answer.generation_settings.get("raw_response", answer.output),
            score=score_answer(case, answer),
        )
    completed = [result for result in report["cases"] if result["status"] == "completed"]
    failures = [result for result in report["cases"] if result["status"] == "request_failed"]
    passed = sum(result["score"]["passed"] for result in completed)
    report.update(
        status="blocked" if stop_code and not completed else "partial" if stop_code or failures else "completed",
        blocked_reason=stop_code,
        request_failures=len(failures),
        passed_cases=passed,
        scored_cases=len(completed),
        pass_rate=passed / len(completed) if completed else None,
        all_cases_passed=len(completed) == len(cases) and passed == len(cases),
    )
    return report
