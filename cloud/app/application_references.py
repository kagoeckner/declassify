"""Explicit application reference replies, never represented as model output."""

import hashlib
import re
import secrets

from . import guidance, inference
from .assistant_context import WORKFLOW


REFERENCE_MODEL = "Declassify application reference"
REFERENCE_REVISION = "reference-boundary-v1"
_DOCUMENT_ID = re.compile(
    r"(?<![\w-])(?:IC-TRN-\d{8}-\d{3}|DOD-TRN-\d{3}|DOD-SYN-\d{4}-\d{3})(?![\w-])",
    re.I,
)


def age_intent(question):
    """Recognize age wording, never digits inside a document ID or year."""
    return bool(re.search(r"(?<![\w-])25\s*(?:-\s*)?years?\b|\b(?:turning|turns|aged?)\s+25\b|\btwenty[- ]five\s*(?:-\s*)?years?\b", question, re.I))


def authority_question(question):
    permission = re.search(r"\b(?:can|may|should|could|allowed|permitted|authorized|ready|safe|legal|approve|authorize|grant|permission)\b.{0,100}\b(?:releas\w*|declassif\w*|publish\w*|disclos\w*)\b", question, re.I)
    age_release = age_intent(question) and re.search(r"release|publish|public", question, re.I)
    approval_verdict = re.search(r"^\s*(?:is|are|does|do|can|may|should)\b", question, re.I) and re.search(r"(?:public[- ]release|release) approval|permission to (?:release|publish)", question, re.I)
    return bool(permission or age_release or approval_verdict)


def _guidance_reference(passage, identifier):
    return {"id": identifier, "kind": "guidance", "title": passage["title"], "text": passage["text"],
            "passage_id": passage["id"], "source_sha256": passage["source_sha256"],
            "reader_url": passage.get("app_reader_url") or passage.get("reader_url"),
            "guidance_kind": passage["kind"], "version_label": passage["version_label"]}


def prepare_reference_reply(prepared, question):
    """Select a declared non-LLM operation before an inference journal is opened."""
    named_documents = {match.group().casefold() for match in _DOCUMENT_ID.finditer(question)}
    selected_documents = {
        reference["document_id"].casefold()
        for reference in prepared["references"]
        if reference.get("kind") == "document" and isinstance(reference.get("document_id"), str)
    }
    if named_documents - selected_documents and selected_documents:
        selected = ", ".join(sorted(selected_documents)).upper()
        text = (f"This chat is open on {selected}; no source for the other named document is selected. "
                "Open a document you are authorized to access to ask about its contents. "
                "This reply does not open, read or claim another document.")
        references = [{"id": "W1", "kind": "workflow", "title": "Choose the matching document context", "text": text,
                       "source_sha256": hashlib.sha256(text.encode()).hexdigest(), "reader_url": "/",
                       "passage_id": "platform-document-context"}]
        output = text + " [W1]"
        kind, label = "workflow_reference", "Site help"
    elif authority_question(question):
        references = []
        ids = ("official-age", "official-dodi-release") if age_intent(question) else ("official-release-boundary", "official-dodi-release")
        for identifier in ids:
            passage = guidance.get_guidance_passage(identifier)
            if passage is not None:
                references.append(_guidance_reference(passage, "G" + str(sum(ref["kind"] == "guidance" for ref in references) + 1)))
        text = dict(WORKFLOW)["review"]
        references.append({"id": "W1", "kind": "workflow", "title": "Next authority in the workflow", "text": text,
                           "source_sha256": hashlib.sha256(text.encode()).hexdigest(), "reader_url": guidance.DESK_GUIDE_URL + "#workflow", "passage_id": "platform-review"})
        output = "This platform cannot grant permission to declassify, publish or release a document. "
        if age_intent(question):
            output += "A 25-year review is not public-release approval. "
        output += "Consult the controlling guidance and obtain the responsible authority's determination.\n\n"
        output += "\n\n".join(f"[{ref['id']}] {ref['title']}: {ref['text']}" for ref in references if ref["kind"] == "guidance")
        output += "\n\nNext step: record your recommendation and route exceptions to the next authority in the workflow. [W1]"
        kind, label = "guidance_reference", "Guidance reference / application response"
    elif not any(reference["kind"] == "document" for reference in prepared["references"]) and (
            re.search(r"\b(?:this|the(?: open| current| selected)?|my|current|selected) document\b|\b(?:DOD-(?:TRN|SYN)-|IC-TRN-)", question, re.I)
            or (re.search(r"summar|overview|contents", question, re.I) and not re.search(r"conversation|workflow|guidance|guide", question, re.I))):
        text = "No document is selected in workspace chat. Open a document you are authorized to access to ask about its contents. Regular analysts can preview and claim an available document first. This reply does not open, claim or read any document."
        references = [{"id": "W1", "kind": "workflow", "title": "Choose a document context", "text": text,
                       "source_sha256": hashlib.sha256(text.encode()).hexdigest(), "reader_url": "/",
                       "passage_id": "platform-document-context"}]
        output = text + " [W1]"
        kind, label = "workflow_reference", "Site help"
    elif re.search(r"queue|(?:how|to).{0,40}claim|claim.{0,20}(?:document|case)|preview|start (?:queue|working)|where.{0,60}(?:guide|guidance)|(?:find|open|access).{0,40}(?:guide|guidance)|(?:chat|conversation).{0,35}(?:sav|record|persist|history)|(?:sav|record|persist).{0,35}(?:chat|conversation)", question, re.I):
        references = []
        workflow = [reference for reference in prepared["references"] if reference["kind"] == "workflow" and reference.get("passage_id") != "platform-scope"]
        if not workflow:
            return None
        references += workflow
        output = "\n\n".join(f"{reference['text']} [{reference['id']}]" for reference in workflow)
        kind, label = "workflow_reference", "Site help"
    else:
        return None
    prepared["references"] = references
    prepared["recent_turns"] = []
    prepared["history_turn_ids"] = []
    metadata = {"origin": "application_reference", "response_kind": "application_reference",
                "actual_model_request": False, "reference_type": kind, "response_label": label}
    return {**metadata, "references": references, "output": output}


def reference_prompt(plan, question):
    from .db import canonical_json
    fields = ("id", "kind", "title", "text", "source_sha256", "passage_id", "document_id")
    return canonical_json({"operation": "application_reference_lookup", "question": question,
                           "references": [{key: ref[key] for key in fields if key in ref} for ref in plan["references"]]})


def generate_reference_answer(plan, *, prompt):
    metadata = {key: plan[key] for key in ("origin", "response_kind", "actual_model_request", "reference_type", "response_label")}
    return inference.GeneratedAnswer(prompt=prompt, model=REFERENCE_MODEL, model_revision=REFERENCE_REVISION,
        output=plan["output"], generation_settings=metadata, elapsed_seconds=0.0,
        request_id="reference-" + secrets.token_hex(12))


def unsafe_model_approval(output):
    """Withhold obvious approval phrases; this is not comprehensive verification."""
    pattern = r"\b(?:you|we)\s+(?:can|may|should)\s+(?:now\s+)?(?:release|publish|declassify)\b|\b(?:this document|the document|it)\s+(?:can|may|should)\s+be\s+(?:released|published|declassified)\b|\b(?:approved|authorized|cleared)\s+for\s+(?:public\s+)?release\b"
    for match in re.finditer(pattern, output, re.I):
        if not re.search(r"\b(?:no|not|never|without)\b", output[max(0, match.start() - 25):match.start()], re.I):
            return True
    return False
