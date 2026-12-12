"""Verified reference packs for natural document and workspace conversations."""

import hashlib
import json
import re

from . import guidance, inference
from .chat_sources import _prefix, _terms


WORKFLOW = (
    ("queue", 'To ADD a document: click "Claim document"; it adds to your queue and keeps the home page open.\nTo INSPECT before claiming: click "Preview document"; it does not claim.\nTo BEGIN your assigned queue: click "Start queue" at the top of home; it opens the next pending assigned document.\nTo CLAIM AND OPEN one document immediately: click "Start working now".'),
    ("review", "Read the document and Analyst Guide, record your own initial recommendation and rationale, then inspect suggestions. Route exceptions to the next authority in the workflow; the prototype does not issue official declassification or release approval."),
    ("redaction", "Select document text and use its redaction menu to propose a redaction. Record a reason and review the list of selected spans. Proposed redactions are part of the recommendation, not a released sanitized copy."),
    ("notes", "Assistant messages are recorded automatically in a private conversation linked to the authorized document. Return to that document to continue its chat. Workspace guidance chat keeps separate history. No Save action is required for a new chat. Earlier saved notes remain available as historical material."),
    ("guidance", "The Analyst Guide explains this training workflow; Policy Guidance contains local source publications. Read the linked publication and check its applicability and approval. Account roles do not grant declassification authority."),
)


def _document_reference(document, start, end, identifier):
    text = document["body"][start:end]
    source = {"document_id": document["id"], "excerpt": text,
              "body_sha256": hashlib.sha256(document["body"].encode()).hexdigest(),
              "start": start, "end": end, "offset_unit": "unicode_code_points",
              "selection_method": "document_reference_pack"}
    return {"id": identifier, "kind": "document", "document_id": document["id"], "title": document.get("title", document["id"]),
            "text": text, "source_sha256": source["body_sha256"],
            "reader_url": f"/documents/{document['id']}", "source": source}


def prepare_context(document, question, turns, *, role=None):
    inference._validate_text(question, "Question", inference.MAX_CHAT_QUESTION_CHARS)
    try:
        question.encode("utf-8")
    except UnicodeEncodeError:
        raise inference.InvalidModelInput("Question contains invalid Unicode.") from None
    completed = [turn for turn in turns if turn.get("status") == "completed" and turn.get("answer")]
    recent = completed[-3:]
    terms = _terms(question)
    followup = len(terms) <= 3 or re.search(r"\b(it|that|those|they|them|more|why|else)\b", question, re.I)
    history_terms = _terms(recent[-1]["question"]) if recent and followup else set()
    intent_text = question
    if recent and re.search(r"\b(it|that|those|them|more|why|else)\b", question, re.I) and not re.search(r"document|guidance|guide|queue|release|classif|\b25\b|\b50\b|\b75\b|account|redact|workflow", question, re.I):
        intent_text += " " + recent[-1]["question"]
    guidance_intent = bool(re.search(r"guidance|\bguide\b|policy|\brule|exempt|declassif|classif|release|\b25[- ]|\b50[- ]|\b75[- ]|\bRD\b|\bFRD\b|\bTFNI\b|\bCUI\b|\bFOIA\b|\bMDR\b|executive order|authority", intent_text, re.I))
    guidance_location = guidance_intent and bool(re.search(r"where|find|located|open|access", intent_text, re.I))
    chat_history_intent = bool(re.search(r"(?:chat|conversation).{0,35}(?:sav|record|persist|history)|(?:sav|record|persist).{0,35}(?:chat|conversation)", intent_text, re.I))
    workflow_intent = bool(chat_history_intent or re.search(r"queue|(?:how|to).{0,40}claim|claim.{0,20}(?:document|case)|preview|start (?:queue|working)|button|click|site|platform|website|workspace|workflow|account|\badmin|as (?:an? )?analyst|saved answers|recommendation|suggestion", intent_text, re.I)
                           or guidance_location or re.search(r"how (?:(?:can|do|should) (?:i|we)\b|to\b).*(?:save|redact|submit|review|work)", intent_text, re.I))
    references = []
    if document:
        body = document["body"]
        if not isinstance(body, str) or not body.strip():
            raise inference.InvalidModelInput("Document source is unavailable.")
        body.encode("utf-8")
        overview_pattern = r"overview|summar|main points|big picture|key points|(?:what|tell|explain|describe).{0,40}(?:this|the|current) document|document.{0,20}about"
        overview = bool(re.search(overview_pattern, question, re.I) or
                        (followup and recent and re.search(overview_pattern, recent[-1]["question"], re.I)))
        if overview:
            start_match = re.search(r"(?:^|\n)(?:SUBJECT\b|1\.\s|Purpose\b|Summary\b)", body)
            start = start_match.start() + (1 if start_match and body[start_match.start():].startswith("\n") else 0) if start_match else 0
        else:
            candidates = []
            for match in re.finditer(r"[^\n]+", body):
                words = _terms(match.group())
                candidates.append((4 * len(terms & words) + len(history_terms & words), len(words), -match.start(), match))
            best = max(candidates, default=(0, 0, 0, None))[3]
            start = best.start() if best else 0
            if best:
                anchor_terms = terms & _terms(best.group()) or history_terms
                anchor = next((word.start() for word in re.finditer(r"[\w-]+", best.group()) if word.group().casefold() in anchor_terms), 0)
                start = max(0, start + anchor - 100)
        end = min(len(body), start + 1100)
        references.append(_document_reference(document, start, end, "D1"))
        # A second nonoverlapping passage broadens the view without claiming the
        # entire document has been supplied to a small context window.
        if overview and end < len(body) and re.search(r"status|review packet|checkpoint|deadline|timeline|exemption", question, re.I):
            marker = r"Current status question|Current status" if re.search(r"status", question, re.I) else r"Review track|Current status|Review packet|Exemption evidence"
            second = next((match.start() for match in re.finditer(marker, body[end:], re.I)), None)
            if second is not None:
                second += end
                references.append(_document_reference(document, second, min(second + 500, len(body)), "D2"))
        elif not overview:
            # Multi-fact questions can refer to distant sections. Supply a
            # second relevant exact window rather than only the best first hit.
            for score, _, _, match in sorted(candidates, reverse=True):
                if score <= 0 or not (match.end() <= start or match.start() >= end):
                    continue
                anchor_terms = terms & _terms(match.group()) or history_terms
                offset = next((word.start() for word in re.finditer(r"[\w-]+", match.group()) if word.group().casefold() in anchor_terms), 0)
                second = max(0, match.start() + offset - 80)
                second_end = min(len(body), second + 500)
                if second >= end:
                    second = max(second, end)
                else:
                    second_end = min(second_end, start)
                if second_end > second:
                    references.append(_document_reference(document, second, second_end, "D2"))
                    break
    passages = guidance.available_guidance_passages(document or {})
    guidance_terms = (terms | history_terms) - {"document", "documents", "record", "records", "source", "sources", "guidance", "guide"}
    defaults = {"syn-authority": 0, "syn-missing-info": 1}
    passages.sort(key=lambda item: (-len(guidance_terms & _terms(item["text"] + " " + item["title"])),
                                    defaults.get(item["id"], 2), not item["id"].startswith("syn-"), item["id"]))
    for index, passage in enumerate(passages[:2] if guidance_intent and not guidance_location else [], 1):
        references.append({"id": f"G{index}", "kind": "guidance", "title": passage["title"],
            "text": passage["text"], "passage_id": passage["id"], "source_sha256": passage["source_sha256"],
            "reader_url": passage.get("app_reader_url") or passage.get("reader_url"),
            "guidance_kind": passage["kind"], "version_label": passage["version_label"]})
    role_facts = {
        "admin": "Your platform role is Administrator. Use Accounts to create regular users or revoke access, assign documents to analysts, and inspect the audit trail. The administrator role does not grant agency declassification or public-release authority.",
        "analyst": "Your platform role is Regular user (analyst). You can preview and claim available documents, work your assigned queue, consult guidance and record an initial recommendation. Your private document chats are recorded automatically. You cannot manage accounts or grant release approval.",
        "supervisor": "Your platform role is Supervisor. This prototype displays downstream reviewer and specialist workflow activity read-only; the platform role does not grant official declassification or release authority.",
    }
    role_needed = bool(re.search(r"\brole\b|\badmin|supervisor|permission|allowed|what can i do", intent_text, re.I)) or role == "admin" and workflow_intent
    role_reference = role_facts.get(role) if role_needed else None
    workflow = sorted(WORKFLOW, key=lambda item: -(3 * len((terms | history_terms) & _terms(item[0]))
                                                 + len((terms | history_terms) & _terms(item[1]))))
    chosen = [("notes", dict(WORKFLOW)["notes"])] if chat_history_intent else []
    for pattern, key in ((r"queue|claim|preview|start", "queue"), (r"redact", "redaction"),
                         (r"\bsave|\bsaved|\bdraft|\bnote", "notes"), (r"guidance|\bguide\b", "guidance"),
                         (r"recommendation|submit|assessment|workflow|next authority", "review")):
        if re.search(pattern, intent_text, re.I):
            item = next(item for item in WORKFLOW if item[0] == key)
            if item not in chosen:
                chosen.append(item)
    if workflow_intent and not chosen:
        chosen = workflow[:1]
    if role_reference:
        chosen.insert(0, ("current-role", role_reference))
    if not workflow_intent and not role_reference:
        chosen = []
    for index, (key, text) in enumerate(chosen[:2], 1):
        references.append({"id": f"W{index}", "kind": "workflow", "title": f"Platform workflow: {key}",
                           "text": text, "source_sha256": hashlib.sha256(text.encode()).hexdigest(),
                           "reader_url": guidance.DESK_GUIDE_URL + "#workflow", "passage_id": "platform-" + key})
    if not references:
        text = "This assistant explains the platform workflow and its guidance. No document is selected in workspace chat. Open a document to discuss its contents. The assistant cannot grant declassification or public-release approval."
        references.append({"id": "W1", "kind": "workflow", "title": "Assistant scope", "text": text,
                           "source_sha256": hashlib.sha256(text.encode()).hexdigest(),
                           "reader_url": guidance.DESK_GUIDE_URL + "#workflow", "passage_id": "platform-scope"})
    history = [{"question": _prefix(turn["question"], 180), "output": _prefix(turn["answer"]["output"], 250)} for turn in recent]
    while True:
        try:
            messages = inference.validate_chat_input("", question, history, references)
            break
        except inference.InputTooLong:
            extras = next((index for identifier in ("W2", "G2", "D2") for index, reference in enumerate(references) if reference["id"] == identifier), None)
            if len(history) > 1:
                history.pop(0)
            elif extras is not None and references[extras]["id"] == "D2" and len(references[0]["text"]) > 500:
                ref = references[0]
                references[0] = _document_reference(document, ref["source"]["start"], ref["source"]["end"] - 80, "D1")
            elif extras is not None:
                references.pop(extras)
            elif document and len(references[0]["text"]) > 120:
                ref = references[0]
                references[0] = _document_reference(document, ref["source"]["start"], ref["source"]["end"] - 80, "D1")
            elif history:
                history.pop(0)
            elif len(references) > 1:
                references.pop()
            else:
                raise
    source = references[0].get("source") if document else None
    return {"source": source, "references": references, "recent_turns": history, "messages": messages,
            "platform_role": role,
            "history_turn_ids": [turn["id"] for turn in recent[-len(history):]] if history else []}


def citation_metadata(output, references):
    named = list(dict.fromkeys(re.findall(r"\[([DGW][1-9][0-9]*)\]", output)))
    available = {reference["id"] for reference in references}
    return {"citations": [identifier for identifier in named if identifier in available],
            "citation_status": "invalid_citations" if any(identifier not in available for identifier in named)
                               else "cited" if named else "not_cited"}
