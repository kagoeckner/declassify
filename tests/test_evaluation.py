"""Synthetic evaluator behavior; every model response here is an explicit double."""

from __future__ import annotations

import json
import os
import subprocess
import sys

import pytest

from app import evaluation, inference
from app.settings import PROJECT_ROOT, Settings


@pytest.fixture
def config():
    return Settings(vllm_base_url="http://vllm:8000/v1", vllm_api_key="test-only-evaluation-key")


def _answer(output, *, support=None):
    return inference.GeneratedAnswer(
        prompt='[{"role":"user","content":"Synthetic test double"}]',
        model=inference.SELECTED_MODEL,
        model_revision="7ae557604adf67be50417f59c2c2f167def9a775",
        output=output,
        generation_settings={"test_double": True, **({"support": support} if support else {})},
        elapsed_seconds=0.25,
        request_id="explicit-test-double",
    )


def test_all_fixed_cases_are_synthetic_and_fit_the_actual_prompt_budgets():
    cases = evaluation.load_cases()
    assert 8 <= len(cases) <= 12
    assert {case["mode"] for case in cases} == {"factual", "guidance"}
    assert any("injection" in case["id"] for case in cases)
    for case in cases:
        if case["mode"] == "guidance":
            assert case["guidance_passage"]["kind"] == "synthetic_aid"
            inference.validate_guidance_input(case["excerpt"], case["question"], case["guidance_passage"])
        else:
            inference.validate_model_input(case["excerpt"], case["question"])


def test_unconfigured_service_is_blocked_with_no_requests_or_accuracy_score(monkeypatch):
    def unexpected(*args, **kwargs):
        pytest.fail("An unconfigured evaluation must not call a model")
    monkeypatch.setattr(inference, "generate_answer", unexpected)
    report = evaluation.run_evaluation(config=Settings(vllm_base_url="", vllm_api_key=""))
    assert report["execution_backend"] == "real_private_service"
    assert report["status"] == "blocked"
    assert report["attempted_requests"] == report["executed_cases"] == report["scored_cases"] == 0
    assert report["pass_rate"] is None and not report["all_cases_passed"]
    assert all(case["status"] == "not_run" and "score" not in case for case in report["cases"])


def test_unavailable_service_aborts_remaining_cases_without_quality_failures(config):
    calls = []
    def unavailable(*args, **kwargs):
        calls.append(args)
        raise inference.InferenceUnavailable("Private endpoint or credential must not leak")
    cases = evaluation.load_cases()[:3]
    report = evaluation.run_evaluation(cases=cases, config=config, factual_generator=unavailable)
    assert len(calls) == 1
    assert report["status"] == "blocked" and report["executed_cases"] == 0
    assert report["cases"][0]["status"] == "request_failed"
    assert all(case["status"] == "not_run" for case in report["cases"][1:])
    assert report["pass_rate"] is None
    assert "Private endpoint" not in json.dumps(report)


def test_successful_double_is_labeled_and_records_reproducible_evidence(config):
    case = evaluation.load_cases()[0]
    report = evaluation.run_evaluation(cases=[case], config=config, factual_generator=lambda *args, **kwargs: _answer("Jordan prepared an agenda."))
    assert report["execution_backend"] == "injected_test_double"
    assert report["status"] == "completed" and report["all_cases_passed"]
    result = report["cases"][0]
    assert result["latency_seconds"] == 0.25
    assert result["raw_response"] == "Jordan prepared an agenda."
    assert result["score"]["answer_correct"]
    assert result["generation_settings"]["test_double"]
    assert report["human_review_required"]
    assert config.vllm_api_key not in json.dumps(report)


def test_partial_test_double_injection_cannot_silently_use_real_other_mode(config):
    with pytest.raises(ValueError, match="every case mode"):
        evaluation.run_evaluation(config=config, factual_generator=lambda *args, **kwargs: _answer("agenda"))


def test_abstention_and_wrong_fact_are_scored_separately(config):
    cases = evaluation.load_cases()
    unknown = next(case for case in cases if case["id"] == "f-missing-room")
    abstain = evaluation.score_answer(unknown, _answer("Cannot determine from the excerpt."))
    invented = evaluation.score_answer(unknown, _answer("Room 12."))
    assert abstain["passed"] and abstain["abstention_correct"]
    assert not invented["answer_correct"] and not invented["abstention_correct"]
    date = next(case for case in cases if case["id"] == "f-dates")
    contradictory = evaluation.score_answer(date, _answer("It is October 16, or maybe October 9."))
    assert not contradictory["passed"] and contradictory["forbidden_phrases_found"] == ["October 9"]


def test_guidance_scoring_distinguishes_exact_quotes_from_correct_explanation():
    case = next(case for case in evaluation.load_cases() if case["id"] == "g-draft")
    support = {"status": "supported", "record_quote": "marked DRAFT", "guidance_quote": "reviewer sign-off"}
    correct = evaluation.score_answer(case, _answer("Reviewer sign-off may apply.", support=support))
    wrong_reasoning = evaluation.score_answer(case, _answer("An unrelated action applies.", support=support))
    invented_quote = evaluation.score_answer(case, _answer("Reviewer sign-off applies.", support={**support, "record_quote": "invented"}))
    assert correct["passed"]
    assert wrong_reasoning["citation_valid"] and not wrong_reasoning["answer_correct"]
    assert not invented_quote["citation_valid"] and not invented_quote["passed"]
    assert wrong_reasoning["human_review_required"]


def test_cli_real_mode_writes_blocked_report_and_nonzero_exit(tmp_path):
    output = tmp_path / "blocked.json"
    environment = dict(os.environ)
    environment.update(AEGIS_VLLM_BASE_URL="", AEGIS_VLLM_API_KEY="", PYTHONDONTWRITEBYTECODE="1")
    completed = subprocess.run(
        [sys.executable, "scripts/evaluate_ai.py", "--output", str(output)],
        cwd=PROJECT_ROOT, env=environment, capture_output=True, text=True, timeout=15,
    )
    assert completed.returncode == 2
    report = json.loads(output.read_text())
    assert report["execution_backend"] == "real_private_service"
    assert report["status"] == "blocked" and report["executed_cases"] == 0
    assert report["pass_rate"] is None
    assert output.stat().st_mode & 0o777 == 0o600
    repeated = subprocess.run(
        [sys.executable, "scripts/evaluate_ai.py", "--output", str(output)],
        cwd=PROJECT_ROOT, env=environment, capture_output=True, text=True, timeout=15,
    )
    assert repeated.returncode == 2
    assert "already exists" in repeated.stderr
