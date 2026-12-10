"use strict";

(() => {
  const heading = document.querySelector(".review-heading[data-document-id]");
  let confirmNavigation = () => true;
  let hasDraft = () => false;
  let leaving = false;
  document.addEventListener("click", event => {
    if (event.defaultPrevented || event.button !== 0 || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
    const link = event.target instanceof Element ? event.target.closest("a[href]") : null;
    if (!link || link.hasAttribute("download") || link.target && link.target !== "_self") return;
    const destination = new URL(link.href, window.location.href);
    if (!["http:", "https:"].includes(destination.protocol)) return;
    if (destination.origin === window.location.origin && destination.pathname === window.location.pathname
        && destination.search === window.location.search && link.getAttribute("href").includes("#")) return;
    if (!confirmNavigation()) event.preventDefault();
    else leaving = true;
  });
  document.addEventListener("submit", event => {
    if (event.defaultPrevented || ["assessment-form", "redaction-reason-form"].includes(event.target.id)) return;
    if (!confirmNavigation()) event.preventDefault();
    else leaving = true;
  });
  window.addEventListener("beforeunload", event => {
    if (!hasDraft() || leaving) return;
    event.preventDefault();
    event.returnValue = "";
  });
  document.addEventListener("keydown", (event) => {
    if (!heading || !["ArrowLeft", "ArrowRight"].includes(event.key) || event.altKey || event.ctrlKey || event.metaKey || event.shiftKey) return;
    const target = event.target;
    if (target instanceof HTMLElement && (target.matches("input, textarea, select, button, a") || target.isContentEditable)) return;
    if (document.querySelector("dialog[open], .redaction-context-menu:not([hidden])")) return;
    const control = event.key === "ArrowLeft"
      ? document.getElementById("review-previous")
      : document.getElementById("review-next") || document.getElementById("review-claim-next");
    if (!control || control.getAttribute("aria-disabled") === "true" || control.disabled) return;
    event.preventDefault();
    // Clicking the actual control follows the same draft guard and CSRF-protected
    // POST as the mouse. Arrow navigation never claims a case through a GET.
    control.click();
  });

  const serverSummary = document.getElementById("assessment-validation-summary");
  serverSummary?.focus();
  const suggestionsTrigger = document.getElementById("reveal-recommendation");
  const suggestionsDialog = document.getElementById("suggestions-dialog");
  const suggestionsStatus = document.getElementById("suggestions-status");
  const suggestionsContent = document.getElementById("suggestions-content");
  const retrySuggestions = document.getElementById("retry-suggestions");
  let applySuggestions = () => {};
  let suggestionsRequest = 0;
  let suggestionsController = null;

  async function loadSuggestions() {
    if (!suggestionsTrigger || !suggestionsDialog || !suggestionsStatus || !suggestionsContent) return;
    const requestId = ++suggestionsRequest;
    suggestionsController?.abort();
    suggestionsController = new AbortController();
    suggestionsContent.replaceChildren();
    suggestionsContent.setAttribute("aria-busy", "true");
    suggestionsStatus.textContent = "Loading suggestions and supporting guidance…";
    if (retrySuggestions) retrySuggestions.hidden = true;
    try {
      const csrf = document.querySelector('input[name="csrf_token"]')?.value || "";
      const response = await fetch(suggestionsTrigger.dataset.url, {
        method: "POST", credentials: "same-origin",
        headers: { "Accept": "application/json", "Content-Type": "application/x-www-form-urlencoded" },
        body: new URLSearchParams({ csrf_token: csrf }), signal: suggestionsController.signal,
      });
      if (requestId !== suggestionsRequest) return;
      if (!response.ok || response.redirected) {
        const messages = {
          401: "Your session has expired. Your entries are still on this page. Sign in again before continuing.",
          403: "Your sign-in has changed or this request could not be verified. Your entries are still on this page.",
          404: "Suggestions are unavailable or your access to this case has changed. Your entries are still on this page.",
        };
        throw new Error(messages[response.status] || "Suggestions could not be loaded. Your entries are still here; try again.");
      }
      const payload = await response.json();
      if (requestId !== suggestionsRequest) return;
      if (typeof payload.html !== "string" || !Array.isArray(payload.findings) || !Array.isArray(payload.suggested_redactions)) {
        throw new Error("Suggestions could not be read. Your entries are still here; try again.");
      }
      // This markup is rendered by the authenticated same-origin Jinja partial;
      // stored source text and findings are autoescaped on the server.
      suggestionsContent.innerHTML = payload.html;
      applySuggestions(payload);
      suggestionsStatus.textContent = "Suggestions loaded. Close this box to continue your recommendation.";
    } catch (error) {
      if (requestId !== suggestionsRequest || error.name === "AbortError") return;
      suggestionsStatus.textContent = error instanceof TypeError
        ? "Suggestions could not be loaded. Your entries are still here; check the connection and try again."
        : error.message || "Suggestions could not be loaded. Your entries are still here; try again.";
      if (retrySuggestions) retrySuggestions.hidden = false;
    } finally {
      if (requestId === suggestionsRequest) suggestionsContent.setAttribute("aria-busy", "false");
    }
  }

  suggestionsTrigger?.addEventListener("click", () => {
    if (!suggestionsDialog) return;
    if (!suggestionsDialog.open) suggestionsDialog.showModal();
    loadSuggestions();
  });
  retrySuggestions?.addEventListener("click", loadSuggestions);
  document.getElementById("close-suggestions")?.addEventListener("click", () => suggestionsDialog?.close());
  suggestionsDialog?.addEventListener("close", () => suggestionsTrigger?.focus({ preventScroll: true }));

  const documentText = document.getElementById("document-text");
  // Keep one immutable copy. Wrapping passages must never change stored offsets.
  let originalText = documentText?.textContent || "";
  try {
    const source = document.getElementById("record-source-data");
    const value = source ? JSON.parse(source.textContent) : null;
    // HTML parsing normalizes CRLF and strips a leading newline in <pre>.
    // JSON preserves the exact server text used to validate saved offsets.
    if (typeof value === "string") originalText = value;
  } catch (_) { /* Older pages can still use the displayed source text. */ }
  const recordCharacters = Array.from(originalText);
  const characterLength = value => Array.from(value).length;
  const inRecord = item => item && Number.isInteger(item.start) && Number.isInteger(item.end)
    && item.start >= 0 && item.end > item.start && item.end <= recordCharacters.length;

  function paintBlackouts(candidates) {
    if (!documentText) return;
    const fragment = document.createDocumentFragment();
    let cursor = 0;
    candidates.map((item, index) => ({ item, index })).filter(({ item }) => inRecord(item))
      .sort((left, right) => left.item.start - right.item.start)
      .forEach(({ item, index }) => {
        if (item.start < cursor) return;
        fragment.appendChild(document.createTextNode(recordCharacters.slice(cursor, item.start).join("")));
        const blackout = document.createElement("mark");
        blackout.className = "candidate-blackout";
        blackout.id = `candidate-blackout-${index}`;
        blackout.tabIndex = -1;
        blackout.title = `Candidate redaction ${index + 1}: ${typeof item.reason === "string" ? item.reason : "Reason required"}`;
        blackout.textContent = recordCharacters.slice(item.start, item.end).join("");
        fragment.appendChild(blackout);
        cursor = item.end;
      });
    fragment.appendChild(document.createTextNode(recordCharacters.slice(cursor).join("")));
    documentText.replaceChildren(fragment);
  }

  const form = document.getElementById("assessment-form");
  if (!form) {
    const saved = document.getElementById("saved-redactions-data");
    if (saved) {
      try {
        const candidates = JSON.parse(saved.textContent || "[]");
        if (Array.isArray(candidates)) paintBlackouts(candidates);
      } catch (_) { /* Leave the unchanged source visible if an old snapshot cannot be read. */ }
    }
    return;
  }

  const addButton = document.getElementById("add-redaction");
  const redactionInput = document.getElementById("redactions-json");
  const redactionList = document.getElementById("redaction-list");
  const redactionTools = document.getElementById("analyst-redaction-tools");
  const suggestionData = document.getElementById("suggested-redactions-data");
  const useSuggestions = document.getElementById("use-suggested-redactions");
  const dispositionInputs = [...form.querySelectorAll('input[name="assessment"]')];
  let findingInputs = [...form.querySelectorAll('input[name="finding_ids"]')];
  let suggestedCandidates = [];
  let invalidSuggestionData = false;
  if (suggestionData) {
    try {
      suggestedCandidates = JSON.parse(suggestionData.textContent || "[]");
      if (!Array.isArray(suggestedCandidates)) throw new Error("Invalid suggestions");
    } catch (_) { invalidSuggestionData = true; }
  }
  const rationale = document.getElementById("analyst-rationale");
  const submitButton = document.getElementById("assessment-submit");
  const status = document.getElementById("assessment-form-status");
  const redactionCount = document.getElementById("redaction-count");
  const liveStatus = document.getElementById("redaction-live-status");
  const contextMenu = document.getElementById("redaction-context-menu");
  const menuAction = document.getElementById("redact-selection");
  const reasonDialog = document.getElementById("redaction-reason-dialog");
  const reasonForm = document.getElementById("redaction-reason-form");
  const reasonInput = document.getElementById("redaction-reason");
  if (!documentText || !addButton || !redactionInput || !redactionList || !rationale || !submitButton || !status) return;

  const disposition = () => dispositionInputs.find(input => input.checked)?.value || "";
  let redactions = [];
  let invalidStoredData = false;
  try {
    const saved = JSON.parse(redactionInput.value || "[]");
    if (!Array.isArray(saved)) throw new Error("Invalid candidate list");
    redactions = saved;
  } catch (_) {
    invalidStoredData = true;
  }
  let redactionInteractionError = "";
  let lastSelection = null;
  let menuSelection = null;
  let pendingSelection = null;
  let dirty = Boolean(disposition() || rationale.value || redactions.length);
  hasDraft = () => dirty;
  confirmNavigation = message => !dirty || window.confirm(message || "Leave this record? Your unsubmitted entries will be cleared.");
  const editedFields = new Set();
  const touched = {
    assessment: Boolean(document.getElementById("assessment-error")?.textContent.trim()),
    rationale: Boolean(document.getElementById("rationale-error")?.textContent.trim()),
    redactions: Boolean(document.getElementById("redaction-error")?.textContent.trim()),
  };

  function setError(id, message, visible) {
    const element = document.getElementById(id);
    if (!element) return;
    element.textContent = visible ? message : "";
    element.hidden = !visible || !message;
  }

  function validateCandidates() {
    if (invalidStoredData) return "The candidate blackout data could not be read. Remove and reselect the candidate passages.";
    if (redactions.length > 100) return "Keep no more than 100 candidate blackouts in this submission.";
    const spans = [];
    for (const item of redactions) {
      if (!item || !Number.isInteger(item.start) || !Number.isInteger(item.end) || item.start < 0 || item.end <= item.start || item.end > recordCharacters.length) {
        return "A candidate blackout is outside this record. Remove it and select the passage again.";
      }
      if (typeof item.reason !== "string" || !item.reason.trim() || item.reason.includes("\0") || characterLength(item.reason.trim()) > 300) {
        return "Give every candidate blackout a reason of 1–300 characters.";
      }
      if (spans.some(prior => item.start < prior.end && item.end > prior.start)) {
        return "Candidate blackouts overlap. Remove the overlap before submitting.";
      }
      spans.push(item);
    }
    return "";
  }

  function setCheck(id, complete, text) {
    const element = document.getElementById(id);
    if (!element) return;
    element.dataset.complete = String(complete);
    element.textContent = text;
  }

  function validate(showAll = false) {
    const selected = disposition();
    const redactionMode = selected === "declassify_with_redactions";
    const minimum = selected === "retain_classification" ? 40 : 20;
    const length = characterLength(rationale.value.trim());
    const assessmentError = selected ? "" : "Choose a recommended disposition.";
    const rationaleError = rationale.value.includes("\0")
      ? "Remove unsupported null characters from the rationale."
      : characterLength(rationale.value) > 4000 ? "Keep the rationale to 4,000 total characters or fewer, including surrounding spaces."
      : length < minimum ? `Write at least ${minimum} characters explaining the controlling facts and reason. Spaces alone do not count.` : "";
    let candidateError = validateCandidates();
    if (!candidateError && selected === "declassify_without_redactions" && redactions.length) {
      candidateError = "Remove the candidate blackouts before recommending declassification without redactions, or choose Declassify with redactions.";
    }
    if (!candidateError && redactionMode && !redactions.length && !findingInputs.some(input => input.checked)) {
      candidateError = findingInputs.length
        ? "Select at least one supporting finding above, or select a passage in the record and add a candidate blackout with a reason."
        : "Select a passage in the record, choose “Black out selected text,” and enter a reason. You can also reveal the supporting guidance to select a finding.";
    }
    const errors = [assessmentError, rationaleError, candidateError].filter(Boolean);
    rationale.minLength = minimum;
    rationale.setCustomValidity(rationaleError);
    dispositionInputs.forEach(input => input.setCustomValidity(""));
    if (candidateError && selected) dispositionInputs.find(input => input.checked)?.setCustomValidity(candidateError);
    const choiceGroup = document.getElementById("assessment-choice");
    choiceGroup?.setAttribute("aria-invalid", String(Boolean(assessmentError && (showAll || touched.assessment))));
    rationale.setAttribute("aria-invalid", String(Boolean(rationaleError && (showAll || touched.rationale))));
    redactionTools?.setAttribute("aria-invalid", String(Boolean(candidateError && (showAll || touched.redactions))));
    setError("assessment-error", assessmentError, showAll || touched.assessment);
    setError("rationale-error", rationaleError, showAll || touched.rationale);
    setError("redaction-error", redactionInteractionError || candidateError, Boolean(redactionInteractionError) || showAll || touched.redactions);
    document.getElementById("rationale-requirement").textContent = `At least ${minimum} characters after removing surrounding spaces; maximum 4,000 total.`;
    document.getElementById("rationale-length").textContent = String(characterLength(rationale.value));
    setCheck("assessment-check-disposition", !assessmentError, assessmentError || "Disposition selected.");
    setCheck("assessment-check-rationale", !rationaleError, rationaleError ? `Write a rationale of ${minimum}–4,000 characters.` : "Rationale complete.");
    const candidateCheck = document.getElementById("assessment-check-redactions");
    candidateCheck?.toggleAttribute("hidden", !redactionMode && !candidateError);
    setCheck("assessment-check-redactions", !candidateError, candidateError || "Supporting finding or candidate blackout recorded.");
    submitButton.disabled = errors.length > 0;
    status.textContent = errors.length ? `Not ready to submit: ${errors[0]}` : "All required items are complete. You can submit your recommendation.";
    if (serverSummary) {
      const currentErrors = { assessment: assessmentError, rationale: rationaleError, redactions: candidateError, evidence: "" };
      const items = [...serverSummary.querySelectorAll("[data-error-field]")];
      for (const item of items) {
        const field = item.dataset.errorField;
        if (editedFields.has(field) && Object.hasOwn(currentErrors, field)) item.hidden = !currentErrors[field];
      }
      serverSummary.hidden = items.length > 0 && items.every(item => item.hidden);
    }
    return { valid: !errors.length, assessmentError, rationaleError, candidateError };
  }

  function updateMode(openDialog = false) {
    const redactionMode = disposition() === "declassify_with_redactions";
    const invalidCandidates = validateCandidates();
    redactionTools?.toggleAttribute("hidden", !redactionMode && !redactions.length && !invalidCandidates);
    addButton.toggleAttribute("hidden", !redactionMode);
    if (!redactionMode) closeMenu();
    const dialog = document.getElementById("redaction-dialog");
    if (openDialog && redactionMode && dialog?.showModal && !dialog.open) dialog.showModal();
  }

  function writeCandidates() {
    if (!invalidStoredData) redactionInput.value = JSON.stringify(redactions.map(item => ({ start: item?.start, end: item?.end, reason: item?.reason })));
  }

  function markEdited() {
    dirty = true;
    editedFields.add("redactions");
    touched.redactions = true;
    redactionInteractionError = "";
  }

  function render(message = "") {
    closeMenu();
    lastSelection = null;
    writeCandidates();
    paintBlackouts(redactions);
    if (redactionCount) redactionCount.textContent = String(redactions.length);
    if (liveStatus && message) liveStatus.textContent = message;
    redactionList.replaceChildren();
    if (!redactions.length) {
      const hint = document.createElement("small");
      hint.textContent = "No candidate redactions yet. Highlight record text, right-click and choose “Black out selected text,” then give a reason.";
      redactionList.appendChild(hint);
    }
    redactions.forEach((item, index) => {
      const row = document.createElement("div");
      row.className = "redaction-item";
      const header = document.createElement("div");
      header.className = "redaction-item-header";
      const title = document.createElement("strong");
      title.textContent = `Candidate redaction ${index + 1}`;
      const actions = document.createElement("div");
      actions.className = "redaction-item-actions";
      const locate = document.createElement("button");
      locate.type = "button";
      locate.className = "redaction-locate";
      locate.textContent = "Locate";
      locate.setAttribute("aria-label", `Locate candidate redaction ${index + 1} in the record`);
      locate.disabled = !inRecord(item);
      locate.addEventListener("click", () => {
        const mark = document.getElementById(`candidate-blackout-${index}`);
        if (!mark) return;
        mark.scrollIntoView({ behavior: "smooth", block: "center" });
        mark.focus({ preventScroll: true });
        mark.classList.add("is-located");
        window.setTimeout(() => mark.classList.remove("is-located"), 1800);
      });
      const quote = document.createElement("blockquote");
      quote.className = "redaction-quote";
      quote.textContent = inRecord(item) ? recordCharacters.slice(item.start, item.end).join("") : "Invalid passage selection";
      const metadata = document.createElement("small");
      metadata.className = "redaction-item-meta";
      metadata.textContent = `Record characters ${item?.start}–${item?.end}`;
      const label = document.createElement("label");
      label.className = "redaction-reason-field";
      label.htmlFor = `candidate-reason-${index}`;
      label.textContent = `Reason for candidate redaction ${index + 1} (1–300 characters)`;
      const reason = document.createElement("textarea");
      reason.id = label.htmlFor;
      reason.rows = 2;
      // HTML maxlength counts UTF-16 units; validation below counts code points.
      reason.maxLength = 600;
      reason.value = typeof item?.reason === "string" ? item.reason : "";
      reason.required = true;
      reason.setAttribute("aria-invalid", String(!reason.value.trim() || characterLength(reason.value.trim()) > 300));
      reason.addEventListener("input", () => {
        if (!item || typeof item !== "object") return;
        item.reason = reason.value;
        markEdited();
        writeCandidates();
        reason.setAttribute("aria-invalid", String(!reason.value.trim() || reason.value.includes("\0") || characterLength(reason.value.trim()) > 300));
        const mark = document.getElementById(`candidate-blackout-${index}`);
        if (mark) mark.title = `Candidate redaction ${index + 1}: ${reason.value}`;
        validate();
      });
      const remove = document.createElement("button");
      remove.type = "button";
      remove.className = "redaction-remove";
      remove.textContent = "Remove";
      remove.setAttribute("aria-label", `Remove candidate redaction ${index + 1}`);
      remove.addEventListener("click", () => {
        redactions.splice(index, 1);
        markEdited();
        render(`Candidate redaction removed. ${redactions.length} remaining.`);
        redactionTools?.focus({ preventScroll: true });
      });
      actions.append(locate, remove);
      header.append(title, actions);
      label.appendChild(reason);
      row.append(header, quote, metadata, label);
      redactionList.appendChild(row);
    });
    if (invalidStoredData) {
      const reset = document.createElement("button");
      reset.type = "button";
      reset.className = "button secondary small";
      reset.textContent = "Clear unreadable candidate data";
      reset.addEventListener("click", () => {
        redactions = [];
        invalidStoredData = false;
        dirty = true;
        editedFields.add("redactions");
        touched.redactions = true;
        render();
      });
      redactionList.appendChild(reset);
    }
    updateMode();
    validate();
  }

  function redactionError(message) {
    redactionInteractionError = message;
    touched.redactions = true;
    validate();
    redactionTools?.focus();
  }

  dispositionInputs.forEach(input => input.addEventListener("change", () => {
    dirty = true;
    editedFields.add("assessment");
    editedFields.add("redactions");
    touched.assessment = true;
    if (input.value === "declassify_with_redactions") touched.redactions = true;
    redactionInteractionError = "";
    updateMode(true);
    validate();
  }));
  rationale.addEventListener("input", () => {
    dirty = true;
    editedFields.add("rationale");
    touched.rationale = true;
    validate();
  });
  function bindFindingInputs() {
    findingInputs.forEach(input => input.addEventListener("change", () => {
      dirty = true;
      editedFields.add("evidence");
      editedFields.add("redactions");
      touched.redactions = true;
      redactionInteractionError = "";
      setError("evidence-error", "", false);
      input.closest("fieldset")?.setAttribute("aria-invalid", "false");
      validate();
    }));
  }
  bindFindingInputs();

  applySuggestions = payload => {
    const findingList = document.getElementById("guidance-finding-list");
    const findingOptions = document.getElementById("guidance-finding-options");
    if (findingList && findingOptions) {
      const checked = new Set(findingInputs.filter(input => input.checked).map(input => input.value));
      if (!findingInputs.length) {
        try {
          const saved = JSON.parse(findingList.dataset.selectedFindings || "[]");
          if (Array.isArray(saved)) saved.forEach(value => checked.add(String(value)));
        } catch (_) { /* Keep the current valid selections. */ }
      }
      const choices = document.createDocumentFragment();
      const seen = new Set();
      payload.findings.forEach(finding => {
        if (!finding || typeof finding.id !== "string" || seen.has(finding.id)) return;
        seen.add(finding.id);
        const label = document.createElement("label");
        const input = document.createElement("input");
        input.type = "checkbox";
        input.name = "finding_ids";
        input.value = finding.id;
        input.checked = checked.has(finding.id);
        label.append(input, document.createTextNode(` ${finding.title || "Finding"}`));
        choices.appendChild(label);
      });
      findingList.replaceChildren(choices);
      findingInputs = [...findingList.querySelectorAll('input[name="finding_ids"]')];
      findingOptions.hidden = findingInputs.length === 0;
      // Draft defaults are consumed once; later opens preserve explicit unchecks.
      findingList.dataset.selectedFindings = "[]";
      bindFindingInputs();
    }
    suggestedCandidates = payload.suggested_redactions;
    invalidSuggestionData = false;
    const panel = document.getElementById("suggested-redactions-panel");
    if (panel) {
      panel.replaceChildren();
      const title = document.createElement("strong");
      title.textContent = "System-suggested blackouts";
      panel.appendChild(title);
      suggestedCandidates.forEach(item => {
        if (!inRecord(item)) return;
        const row = document.createElement("div");
        row.className = "suggested-span";
        const quote = document.createElement("span");
        quote.textContent = `“${recordCharacters.slice(item.start, item.end).join("")}”`;
        const reason = document.createElement("small");
        reason.textContent = `${item.reason || "Reason required"} · offsets ${item.start}–${item.end}`;
        row.append(quote, reason);
        panel.appendChild(row);
      });
      panel.hidden = suggestedCandidates.length === 0;
    }
    if (useSuggestions) useSuggestions.hidden = suggestedCandidates.length === 0;
    validate();
  };
  form.addEventListener("submit", event => {
    const result = validate(true);
    if (result.valid && form.checkValidity()) {
      leaving = true;
      return;
    }
    event.preventDefault();
    if (result.assessmentError) dispositionInputs[0]?.focus();
    else if (result.rationaleError) rationale.focus();
    else redactionTools?.focus();
  });

  if (useSuggestions) {
    useSuggestions.addEventListener("click", () => {
      if (invalidSuggestionData) {
        redactionError("Suggested blackouts could not be loaded. Select and explain your own candidate passages.");
        return;
      }
      const suggestions = suggestedCandidates;
      if (!Array.isArray(suggestions)) return;
      let added = 0;
      for (const item of suggestions) {
        if (!inRecord(item) || typeof item.reason !== "string" || !item.reason.trim()
            || item.reason.includes("\0") || characterLength(item.reason.trim()) > 300) continue;
        if (redactions.some(prior => inRecord(prior) && item.start < prior.end && item.end > prior.start)) continue;
        redactions.push({ start: item.start, end: item.end, reason: item.reason.trim() });
        added += 1;
      }
      redactions.sort((left, right) => (left?.start ?? 0) - (right?.start ?? 0));
      invalidStoredData = false;
      markEdited();
      render(`${added} suggested candidate redactions added. Existing or overlapping passages were kept.`);
    });
  }

  const redactionDialog = document.getElementById("redaction-dialog");
  document.getElementById("close-redaction-dialog")?.addEventListener("click", () => redactionDialog?.close());
  document.getElementById("start-redacting")?.addEventListener("click", () => {
    redactionDialog?.close();
    documentText.scrollIntoView({ behavior: "smooth", block: "center" });
  });

  function captureSelection(reportError = false) {
    const selection = window.getSelection();
    if (!selection || selection.rangeCount !== 1 || selection.isCollapsed) {
      if (reportError) redactionError("Select a specific passage in the record text first.");
      return null;
    }
    const range = selection.getRangeAt(0);
    if (!documentText.contains(range.startContainer) || !documentText.contains(range.endContainer)) {
      if (reportError) redactionError("The selected text must be inside the record.");
      return null;
    }
    const prefix = range.cloneRange();
    prefix.selectNodeContents(documentText);
    prefix.setEnd(range.startContainer, range.startOffset);
    const start = characterLength(prefix.toString());
    const selected = range.toString();
    const end = start + characterLength(selected);
    if (!selected.trim() || recordCharacters.slice(start, end).join("") !== selected) {
      if (reportError) redactionError("Select record text rather than empty space or another part of the page.");
      return null;
    }
    return { start, end };
  }

  function selectionError(span) {
    if (!inRecord(span)) return "Select a specific passage in the record text first.";
    if (span.end - span.start > 2000) return "Select a smaller, minimum-necessary passage of 2,000 characters or fewer.";
    if (redactions.some(item => inRecord(item) && span.start < item.end && span.end > item.start)) {
      return "That passage overlaps an existing candidate blackout. Remove the overlap first.";
    }
    return "";
  }

  function closeMenu(restoreFocus = false) {
    if (contextMenu) contextMenu.hidden = true;
    menuSelection = null;
    if (restoreFocus && !addButton.hidden) addButton.focus({ preventScroll: true });
  }

  function beginRedaction(span) {
    if (disposition() !== "declassify_with_redactions") return;
    const error = selectionError(span);
    if (error) {
      closeMenu();
      redactionError(error);
      return;
    }
    pendingSelection = { start: span.start, end: span.end };
    closeMenu();
    if (!reasonDialog || !reasonInput) return;
    document.getElementById("redaction-selection-preview").textContent = recordCharacters.slice(span.start, span.end).join("");
    reasonInput.value = "";
    reasonInput.setAttribute("aria-invalid", "false");
    setError("redaction-reason-error", "", false);
    reasonDialog.showModal();
    reasonInput.focus();
  }

  document.addEventListener("selectionchange", () => {
    if (reasonDialog?.open || contextMenu && !contextMenu.hidden) return;
    const selected = captureSelection();
    if (selected) lastSelection = selected;
    else if (document.activeElement !== addButton) lastSelection = null;
  });
  addButton.addEventListener("pointerdown", () => {
    lastSelection = captureSelection() || lastSelection;
  });
  addButton.addEventListener("click", () => {
    const selected = captureSelection() || lastSelection;
    if (!selected) captureSelection(true);
    else beginRedaction(selected);
  });

  documentText.addEventListener("contextmenu", event => {
    if (disposition() !== "declassify_with_redactions" || !contextMenu || !menuAction) return;
    const span = captureSelection();
    if (!span) return; // Leave the native menu available outside a record selection.
    event.preventDefault();
    menuSelection = span;
    contextMenu.hidden = false;
    const bounds = contextMenu.getBoundingClientRect();
    const selectionBounds = window.getSelection()?.getRangeAt(0).getBoundingClientRect();
    const x = event.clientX || selectionBounds?.left || 8;
    const y = event.clientY || selectionBounds?.bottom || 8;
    contextMenu.style.left = `${Math.max(8, Math.min(x, window.innerWidth - bounds.width - 8))}px`;
    contextMenu.style.top = `${Math.max(8, Math.min(y, window.innerHeight - bounds.height - 8))}px`;
    menuAction.focus({ preventScroll: true });
  });
  menuAction?.addEventListener("pointerdown", event => event.preventDefault());
  menuAction?.addEventListener("click", () => beginRedaction(menuSelection));
  document.addEventListener("pointerdown", event => {
    if (contextMenu && !contextMenu.hidden && !contextMenu.contains(event.target)) closeMenu();
  });
  document.addEventListener("keydown", event => {
    if (!contextMenu || contextMenu.hidden) return;
    if (["Escape", "Tab"].includes(event.key)) {
      if (event.key === "Escape") event.preventDefault();
      closeMenu(event.key === "Escape");
    }
  });
  window.addEventListener("scroll", () => closeMenu(), true);
  window.addEventListener("resize", () => closeMenu());

  function cancelReason() {
    pendingSelection = null;
    reasonDialog?.close();
    if (!addButton.hidden) addButton.focus({ preventScroll: true });
  }
  document.getElementById("cancel-redaction-reason")?.addEventListener("click", cancelReason);
  reasonDialog?.addEventListener("cancel", () => { pendingSelection = null; });
  if (reasonInput) reasonInput.maxLength = 600;
  if (reasonForm) reasonForm.noValidate = true;
  reasonForm?.addEventListener("submit", event => {
    event.preventDefault();
    if (!pendingSelection || !reasonInput) return;
    const error = selectionError(pendingSelection);
    const reason = reasonInput.value.trim();
    const message = error || (!reason || reason.includes("\0") || characterLength(reason) > 300
      ? "Enter a reason or authority of 1–300 characters before applying this candidate blackout." : "");
    if (message) {
      setError("redaction-reason-error", message, true);
      reasonInput.setAttribute("aria-invalid", "true");
      reasonInput.focus();
      return;
    }
    redactions.push({ ...pendingSelection, reason });
    redactions.sort((left, right) => left.start - right.start);
    pendingSelection = null;
    invalidStoredData = false;
    markEdited();
    window.getSelection()?.removeAllRanges();
    reasonDialog.close();
    render(`Candidate redaction added. ${redactions.length} recorded so far.`);
  });

  render();
})();
