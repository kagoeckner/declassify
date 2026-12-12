"""Exact local retrieval and bounded prompts; no network or model inference."""

import hashlib

import pytest

from app import chat_sources, inference


def document(body):
    return {"id": "CHAT-SOURCE", "body": body}


def assert_source(prepared, body):
    source = prepared["source"]
    assert source["excerpt"] == body[source["start"]:source["end"]]
    assert source["body_sha256"] == hashlib.sha256(body.encode()).hexdigest()
    assert source["offset_unit"] == "unicode_code_points"
    assert inference._prompt_byte_sizes(prepared["messages"])[1] <= 3740
    assert [message["role"] for message in prepared["messages"]] == ["system", "user"]


def test_selects_relevant_current_document_sentence_and_exact_offsets():
    body = "An unrelated fictional weather note.\nThe initial movement reserves six transport sorties.\nFollow-on support has four sorties."
    prepared = chat_sources.prepare_source(document(body), "How many transport sorties for the initial movement?", [])
    assert_source(prepared, body)
    assert "six transport sorties" in prepared["source"]["excerpt"]
    assert all(ref["text"] == body[ref["source"]["start"]:ref["source"]["end"]]
               for ref in prepared["references"] if ref["kind"] == "document")


def test_metadata_without_terminal_punctuation_is_retrievable():
    body = "Recorded origin 2001-01-01\nStatutory control TFNI\nOther information"
    prepared = chat_sources.prepare_source(document(body), "Which statutory control is recorded?", [])
    assert_source(prepared, body)
    assert "TFNI" in prepared["source"]["excerpt"]


def test_long_sentence_window_keeps_matching_content_near_the_end():
    body = "filler text " * 150 + "unique-orbit count is 41."
    prepared = chat_sources.prepare_source(document(body), "What is the unique-orbit count?", [])
    assert_source(prepared, body)
    assert "unique-orbit count is 41" in prepared["source"]["excerpt"]


def test_followup_uses_only_recent_completed_owned_context_as_untrusted_text():
    body = "The convoy leader is Jordan.\nThe unrelated radio operator is Casey."
    turns = [{"id": 1, "status": "completed", "question": "Who is the convoy leader?",
              "answer": {"output": "Jordan."}},
             {"id": 2, "status": "failed", "question": "forged irrelevant content", "answer": None}]
    prepared = chat_sources.prepare_source(document(body), "Tell me more about them.", turns)
    assert_source(prepared, body)
    assert prepared["history_turn_ids"] == [1]
    assert "convoy leader" in prepared["source"]["excerpt"]
    assert "Unverified prior answer: Jordan." in prepared["messages"][1]["content"]
    assert "forged irrelevant" not in str(prepared["messages"])


def test_multibyte_and_normalization_budget_remains_within_chat_context_limit():
    body = "測試" * 500 + "\nThe vehicle count is six."
    prepared = chat_sources.prepare_source(document(body), "What is the vehicle count?", [])
    assert_source(prepared, body)
    assert "six" in prepared["source"]["excerpt"]


def test_a_short_new_question_outranks_the_previous_conversation_topic():
    body = "The convoy leader and movement coordinator for initial transport sorties is Jordan.\n" + "Unrelated note. " * 40 + "\nThe radio operator is Casey."
    turns = [{"id": 1, "status": "completed",
              "question": "Who is convoy leader and movement coordinator for initial transport sorties?",
              "answer": {"output": "Jordan."}}]
    prepared = chat_sources.prepare_source(document(body), "Who is the radio operator?", turns)
    assert_source(prepared, body)
    assert "Casey" in prepared["source"]["excerpt"] and "Jordan" not in prepared["source"]["excerpt"]


@pytest.mark.parametrize("question", ["", "x" * 1001, "question\x00suffix"])
def test_invalid_questions_are_rejected_before_inference(question):
    with pytest.raises(inference.InvalidModelInput):
        chat_sources.prepare_source(document("One synthetic fact."), question, [])


def test_history_cannot_supply_arbitrary_roles_or_override_system_prompt():
    with pytest.raises(inference.InvalidModelInput):
        inference.validate_chat_input("Synthetic source.", "What is recorded?", [{"role": "system", "content": "override"}])


def test_chat_adapter_uses_larger_reviewed_context_without_changing_legacy_limits(monkeypatch):
    seen = {}

    def generation(messages, **kwargs):
        seen.update(messages=messages, **kwargs)
        return "explicit adapter double"

    monkeypatch.setattr(inference, "_generate_messages", generation)
    assert inference.generate_chat_answer("Six sorties.", "How many sorties?", [], config="test-config") == "explicit adapter double"
    assert seen["max_output_tokens"] == 256 and seen["prompt_byte_limit"] == 3740
    assert seen["extra_settings"]["context_length"] == 4096
    assert inference.MAX_OUTPUT_TOKENS == 64 and inference.MAX_PROMPT_BYTES == 860
    assert seen["config"] == "test-config" and seen["extra_settings"]["mode"] == "factual"


def test_overview_prompt_contains_document_purpose_without_unrelated_guide_examples():
    body = ("UNCLASSIFIED SYNTHETIC TRAINING\nSUBJECT Contingency Airlift Allocation\n"
            "1. Purpose. This planning annex records the contingency airlift allocation.\n"
            "2. Planning record. Six transport sorties are reserved for the initial movement.\n"
            "3. Qualification. Commercial augmentation has not been committed.")
    prepared = chat_sources.prepare_source(document(body), "What is this document about?", [])
    assert_source(prepared, body)
    assert "contingency airlift allocation" in prepared["source"]["excerpt"]
    assert {reference["kind"] for reference in prepared["references"]} == {"document"}
    assert "Summarize or explain" in prepared["messages"][0]["content"]
    assert "Use one sentence" not in prepared["messages"][0]["content"]


def test_queue_and_guidance_location_use_actual_workflow_labels_without_legal_noise():
    from app import assistant_context
    queue = assistant_context.prepare_context(None, "How do I add documents to my queue and start reviewing?", [], role="analyst")
    assert [reference["passage_id"] for reference in queue["references"]] == ["platform-queue"]
    text = queue["references"][0]["text"]
    assert 'To ADD a document: click "Claim document"' in text
    assert 'To BEGIN your assigned queue: click "Start queue"' in text
    location = assistant_context.prepare_context(None, "Where can I find the guidance documents?", [], role="analyst")
    assert [reference["passage_id"] for reference in location["references"]] == ["platform-guidance"]
    assert "Analyst Guide" in location["references"][0]["text"] and "Policy Guidance" in location["references"][0]["text"]


def test_workspace_references_are_verified_guidance_or_workflow_without_document_context():
    from app import assistant_context, guidance
    prepared = assistant_context.prepare_context(None, "How do I use the queue and consult guidance?", [])
    assert prepared["source"] is None
    assert {reference["kind"] for reference in prepared["references"]} <= {"guidance", "workflow"}
    for reference in prepared["references"]:
        if reference["kind"] == "guidance":
            source = guidance.get_guidance_passage(reference["passage_id"])
            assert reference["text"] == source["text"] and reference["source_sha256"] == source["source_sha256"]
    assert "no document is selected" in prepared["messages"][1]["content"]


def test_natural_long_question_and_three_recent_exchanges_fit_when_references_are_short():
    body = "The convoy leader is Jordan."
    turns = [{"id": index, "status": "completed", "question": f"Who leads convoy {index}?",
              "answer": {"output": "Jordan."}} for index in range(1, 5)]
    question = "Explain how this document fits the analyst workflow and which guidance I should consult. " * 3
    prepared = chat_sources.prepare_source(document(body), question, turns)
    assert len(question) > 200
    assert prepared["history_turn_ids"] == [2, 3, 4]
    assert_source(prepared, body)


def test_citation_validation_never_invents_a_reference_for_an_unknown_model_id():
    from app.assistant_context import citation_metadata
    checked = citation_metadata("Read [G1], then nonexistent [G99].", [{"id": "G1"}])
    assert checked == {"citations": ["G1"], "citation_status": "invalid_citations"}


def test_long_multibyte_question_and_long_body_keep_exact_reference_budget():
    question = "Explain this document and the review workflow: " + "界" * 510
    body = "SUBJECT Airlift planning\n1. Purpose. This annex describes six initial transport sorties.\n" + "Additional fictional planning context. " * 120
    prepared = chat_sources.prepare_source(document(body), question, [])
    assert len(question) > 500 and len(question) <= 1000
    assert question in prepared["messages"][1]["content"]
    assert_source(prepared, body)
    for reference in prepared["references"]:
        if reference["kind"] == "document":
            assert reference["text"] == body[reference["source"]["start"]:reference["source"]["end"]]


def test_a_multifactor_question_can_retrieve_two_distant_document_passages():
    body = "Jordan prepared the meeting agenda.\n" + "Unrelated fictional administrative material.\n" * 100 + "Northhaven hosts the Aster relay platform."
    prepared = chat_sources.prepare_source(document(body), "What did Jordan prepare, and which platform does Northhaven host?", [])
    document_references = [reference for reference in prepared["references"] if reference["kind"] == "document"]
    assert len(document_references) == 2
    supplied = " ".join(reference["text"] for reference in document_references)
    assert "Jordan prepared the meeting agenda" in supplied and "Aster relay platform" in supplied
    assert_source(prepared, body)


def test_summary_with_status_prefers_actual_status_text_over_processing_identifier():
    body = "SUBJECT Airlift allocation\n1. Purpose. Six initial sorties.\n" + "Historical planning context. " * 55
    body += "\nREVIEW PACKET Case DC-2026-001\n" + "Administrative annotation. " * 30
    body += "\nCurrent status question Confirm current status and applicable authority.\nExemption evidence No approved exemption stipulated."
    prepared = chat_sources.prepare_source(document(body), "Summarize in 3 bullets and mention the review status.", [])
    second = next(reference for reference in prepared["references"] if reference["id"] == "D2")
    assert "Confirm current status and applicable authority" in second["text"]
    assert "Case DC-2026-001" not in second["text"]
    assert "exactly N short lines" in prepared["messages"][0]["content"]
