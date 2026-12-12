"""Declared application replies cannot masquerade as Qwen or legal approval."""

import pytest

from app import application_references as references, assistant_context, inference


@pytest.mark.parametrize("question", ["Can I release this document?", "Should we declassify this record?",
    "Is this document ready for public release?", "Does a 25-year review mean I can publish it?",
    "Does this excerpt stipulate public-release approval?"])
def test_permission_verdicts_use_verified_reference_reply_without_inference(question, monkeypatch):
    def forbidden(*args, **kwargs):
        pytest.fail("Application reference lookup must never call the model")

    monkeypatch.setattr(inference, "_generate_messages", forbidden)
    prepared = assistant_context.prepare_context(None, question, [], role="analyst")
    plan = references.prepare_reference_reply(prepared, question)
    assert plan["response_kind"] == "application_reference" and plan["actual_model_request"] is False
    assert plan["reference_type"] == "guidance_reference"
    generated = references.generate_reference_answer(plan, prompt=references.reference_prompt(plan, question))
    assert generated.model == "Declassify application reference" and generated.model_revision == "reference-boundary-v1"
    assert "cannot grant permission" in generated.output and "next authority" in generated.output
    assert any(ref["kind"] == "guidance" for ref in plan["references"])
    for ref in plan["references"]:
        if ref["kind"] == "guidance":
            assert ref["text"] in generated.output


def test_site_help_uses_exact_button_mapping_and_explicit_application_origin():
    question = "How do I add documents to my queue and start reviewing?"
    prepared = assistant_context.prepare_context(None, question, [], role="analyst")
    plan = references.prepare_reference_reply(prepared, question)
    assert plan["response_label"] == "Site help" and plan["actual_model_request"] is False
    assert 'To ADD a document: click "Claim document"' in plan["output"]
    assert 'To BEGIN your assigned queue: click "Start queue"' in plan["output"]
    assert "Next Pending Document" not in plan["output"]


@pytest.mark.parametrize("question", ["What is this document about?", "How many sorties are listed?",
    "What date did the movement start?", "Explain what public-release review means."])
def test_ordinary_summaries_facts_and_explanations_are_not_replaced_with_reference_fallback(question):
    document = {"id": "REFERENCE-TEST", "title": "Movement", "body": "The movement started on 2001-01-01 with six sorties."}
    prepared = assistant_context.prepare_context(document, question, [], role="analyst")
    assert references.prepare_reference_reply(prepared, question) is None
    if "start" in question:
        assert {ref["kind"] for ref in prepared["references"]} == {"document"}


def test_explicit_positive_release_approval_is_rejected_without_rewriting_it():
    assert references.unsafe_model_approval("You can release this document now.")
    assert references.unsafe_model_approval("The document is approved for public release.")
    assert not references.unsafe_model_approval("The document is not approved for public release.")


@pytest.mark.parametrize("question", ["What is this document about?", "Summarize the current document.", "Explain DOD-TRN-001."])
def test_workspace_missing_document_requests_opening_authorized_context_without_model(question, monkeypatch):
    monkeypatch.setattr(inference, "_generate_messages", lambda *args, **kwargs: pytest.fail("Missing-document clarification must not call Qwen"))
    prepared = assistant_context.prepare_context(None, question, [], role="analyst")
    plan = references.prepare_reference_reply(prepared, question)
    answer = references.generate_reference_answer(plan, prompt=references.reference_prompt(plan, question))
    assert answer.generation_settings["actual_model_request"] is False
    assert "No document is selected" in answer.output
    assert {reference["kind"] for reference in plan["references"]} == {"workflow"}


@pytest.mark.parametrize("question", ["Can I release DOD-TRN-025?", "Can I release the document dated 2025-01-01?"])
def test_identifiers_and_calendar_years_do_not_become_a_25_year_age_claim(question):
    prepared = assistant_context.prepare_context(None, question, [], role="analyst")
    plan = references.prepare_reference_reply(prepared, question)
    assert not references.age_intent(question)
    assert "25-year" not in plan["output"]
    assert "official-age" not in [reference.get("passage_id") for reference in plan["references"]]


def test_reference_lookup_does_not_claim_to_have_used_conversation_history():
    prepared = assistant_context.prepare_context(None, "How do I start my queue?", [
        {"id": 1, "status": "completed", "question": "Where is the guide?", "answer": {"output": "Use Policy Guidance."}}
    ], role="analyst")
    plan = references.prepare_reference_reply(prepared, "How do I start my queue?")
    assert plan is not None
    assert prepared["recent_turns"] == [] and prepared["history_turn_ids"] == []


@pytest.mark.parametrize("question", ["How do I save my chat?", "Are chats autosaved?", "Where is my conversation history?"])
def test_chat_history_help_describes_automatic_recording_without_a_save_button(question):
    prepared = assistant_context.prepare_context(None, question, [], role="analyst")
    plan = references.prepare_reference_reply(prepared, question)
    assert plan is not None and plan["actual_model_request"] is False
    assert "recorded automatically" in plan["output"] and "No Save action is required" in plan["output"]
