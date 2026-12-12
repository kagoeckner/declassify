"""Deterministic exact-source selection, not semantic search or fact verification."""

import hashlib
import re

from . import inference


_STOP = frozenset("a an and are as at be by can did do does for from how i in is it me of on or please record say stated tell that the their then there these this to was were what when which who why with would you your".split())


def _terms(text):
    return {word for word in re.findall(r"[\w-]+", text.casefold()) if word not in _STOP and len(word) > 1}


def _prefix(text, byte_limit):
    encoded = text.encode("utf-8")
    if len(encoded) <= byte_limit:
        return text.strip()
    return encoded[:byte_limit - 3].decode("utf-8", errors="ignore").strip() + "…"


def prepare_source(document, question, turns, *, conversation=True, role=None):
    """Choose one exact passage and fit recent owned context to the model budget.

    Offsets are Python Unicode code points, never fabricated quotations. Selection
    is lexical, so absent facts and broad questions still require source checking.
    History is only supplied by the server's owned, completed answer records.
    """
    if conversation:
        from .assistant_context import prepare_context
        return prepare_context(document, question, turns, role=role)
    inference._validate_text(question, "Question", inference.MAX_QUESTION_CHARS)
    body = document.get("body")
    if not isinstance(body, str) or not body.strip():
        raise inference.InvalidModelInput("The document has no source text available.")
    try:
        body.encode("utf-8")
        question.encode("utf-8")
    except UnicodeEncodeError:
        raise inference.InvalidModelInput("The document or question contains invalid text.") from None
    completed = [turn for turn in turns if turn.get("status") == "completed" and turn.get("answer")]
    recent = completed[-1:]
    primary_terms = _terms(question)
    history_terms = set()
    # A short follow-up may name its subject only in the preceding owned question.
    if recent and (len(primary_terms) <= 3 or re.search(r"\b(it|that|those|they|them|more|why|else)\b", question, re.I)):
        history_terms = _terms(recent[-1]["question"])
    terms = primary_terms | history_terms
    candidates = []
    for match in re.finditer(r"[^\n.!?]+(?:[.!?](?=\s|$)|(?=\n|$))", body):
        start, end = match.span()
        while start < end and body[start].isspace():
            start += 1
        while end > start and body[end - 1].isspace():
            end -= 1
        if start < end:
            words = _terms(body[start:end])
            # The current question outranks a previous topic; a short new topic
            # must not be overwhelmed by a more verbose earlier question.
            overlap = 4 * len(primary_terms & words) + len(history_terms & words)
            candidates.append((overlap, min(len(words), 30), start, end))
    if not candidates:
        start = len(body) - len(body.lstrip())
        candidates = [(0, 0, start, len(body.rstrip()))]
    candidates.sort(key=lambda value: (-value[0], -value[1], value[2]))
    history = []
    if conversation and recent:
        history = [{"question": _prefix(recent[-1]["question"], 80),
                    "output": _prefix(recent[-1]["answer"]["output"], 50)}]
    validator = inference.validate_chat_input if conversation else lambda excerpt, prompt, _: inference.validate_model_input(excerpt, prompt)
    for _, _, start, end in candidates:
        anchor_terms = primary_terms & _terms(body[start:end]) or terms
        anchor = next((match.start() + start for match in re.finditer(r"[\w-]+", body[start:end])
                       if match.group().casefold() in anchor_terms), start)
        if end - start > 400:
            start = max(start, anchor - 80)
        end = min(end, start + inference.MAX_EXCERPT_CHARS)
        used = history
        while end > start:
            excerpt = body[start:end]
            try:
                messages = validator(excerpt, question, used)
            except inference.InputTooLong:
                if used and end - start < 80:
                    used = []
                    continue
                end -= 1
                continue
            if not excerpt.strip():
                break
            source = {"document_id": document["id"], "excerpt": excerpt,
                      "body_sha256": hashlib.sha256(body.encode("utf-8")).hexdigest(),
                      "start": start, "end": end, "offset_unit": "unicode_code_points",
                      "selection_method": "lexical_passage_ranking"}
            return {"source": source, "recent_turns": used, "messages": messages,
                    "history_turn_ids": [recent[-1]["id"]] if used else []}
    raise inference.InvalidModelInput("This question leaves too little room for a source passage. Try a shorter question.")
