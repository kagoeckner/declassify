"use strict";

(() => {
  const heading = document.querySelector(".review-heading[data-document-id]");
  let confirmNavigation = () => true;
  document.querySelectorAll("[data-review-navigation-link]").forEach(link => {
    link.addEventListener("click", event => {
      if (!confirmNavigation()) event.preventDefault();
    });
  });
  document.getElementById("review-claim-next-form")?.addEventListener("submit", event => {
    if (!confirmNavigation()) event.preventDefault();
  });
  document.addEventListener("keydown", (event) => {
    if (!heading || !["ArrowLeft", "ArrowRight"].includes(event.key) || event.altKey || event.ctrlKey || event.metaKey || event.shiftKey) return;
    const target = event.target;
    if (target instanceof HTMLElement && (target.matches("input, textarea, select, button, a") || target.isContentEditable)) return;
    if (document.querySelector("dialog[open]")) return;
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
  const form = document.getElementById("assessment-form");
  if (!form) return;

  const documentText = document.getElementById("document-text");
  const addButton = document.getElementById("add-redaction");
  const redactionInput = document.getElementById("redactions-json");
  const redactionList = document.getElementById("redaction-list");
  const redactionTools = document.getElementById("analyst-redaction-tools");
  const suggestionData = document.getElementById("suggested-redactions-data");
  const useSuggestions = document.getElementById("use-suggested-redactions");
  const dispositionInputs = [...form.querySelectorAll('input[name="assessment"]')];
  const findingInputs = [...form.querySelectorAll('input[name="finding_ids"]')];
  const rationale = document.getElementById("analyst-rationale");
  const submitButton = document.getElementById("assessment-submit");
  const status = document.getElementById("assessment-form-status");
  if (!documentText || !addButton || !redactionInput || !redactionList || !rationale || !submitButton || !status) return;

  // Python stores offsets and character limits as Unicode code points. DOM
  // selections use UTF-16, so count the selected text rather than its code units.
  const recordCharacters = Array.from(documentText.textContent || "");
  const characterLength = value => Array.from(value).length;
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
  let dirty = Boolean(disposition() || rationale.value || redactions.length);
  confirmNavigation = () => !dirty || window.confirm("Leave this record? Your unsubmitted entries will be cleared.");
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
    redactionTools?.toggleAttribute("hidden", !redactionMode && !invalidCandidates);
    addButton.toggleAttribute("hidden", !redactionMode);
    const dialog = document.getElementById("redaction-dialog");
    if (openDialog && redactionMode && dialog?.showModal && !dialog.open) dialog.showModal();
  }

  function render() {
    if (!invalidStoredData) redactionInput.value = JSON.stringify(redactions.map(item => ({ start: item?.start, end: item?.end, reason: item?.reason })));
    redactionList.replaceChildren();
    if (!redactions.length) {
      const hint = document.createElement("small");
      hint.textContent = "No candidate blackouts added. Select a passage in the record, choose “Black out selected text,” and enter a reason.";
      redactionList.appendChild(hint);
    }
    redactions.forEach((item, index) => {
      const row = document.createElement("div");
      row.className = "redaction-item";
      const text = document.createElement("span");
      const excerpt = Number.isInteger(item?.start) && Number.isInteger(item?.end)
        ? recordCharacters.slice(item.start, item.end).join("").replace(/\s+/g, " ").slice(0, 90)
        : "Invalid passage selection";
      text.textContent = `${item?.start}–${item?.end}: “${excerpt}” · ${typeof item?.reason === "string" ? item.reason : "Reason missing"}`;
      const remove = document.createElement("button");
      remove.type = "button";
      remove.textContent = "Remove";
      remove.addEventListener("click", () => {
        redactions.splice(index, 1);
        dirty = true;
        editedFields.add("redactions");
        touched.redactions = true;
        redactionInteractionError = "";
        render();
      });
      row.append(text, remove);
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
  form.addEventListener("submit", event => {
    const result = validate(true);
    if (result.valid && form.checkValidity()) return;
    event.preventDefault();
    if (result.assessmentError) dispositionInputs[0]?.focus();
    else if (result.rationaleError) rationale.focus();
    else redactionTools?.focus();
  });
  document.getElementById("reveal-recommendation")?.addEventListener("click", event => {
    if (dirty && !window.confirm("Opening the suggestion reloads this page and clears unsubmitted entries. Continue?")) event.preventDefault();
  });

  if (useSuggestions && suggestionData) {
    useSuggestions.addEventListener("click", () => {
      let suggestions;
      try { suggestions = JSON.parse(suggestionData.textContent || "[]"); } catch (_) {
        redactionError("Suggested blackouts could not be loaded. Select and explain your own candidate passages.");
        return;
      }
      if (!Array.isArray(suggestions)) return;
      redactions.splice(0, redactions.length, ...suggestions.map(item => ({ start: item.start, end: item.end, reason: item.reason })));
      invalidStoredData = false;
      redactionInteractionError = "";
      dirty = true;
      editedFields.add("redactions");
      touched.redactions = true;
      render();
    });
  }

  const redactionDialog = document.getElementById("redaction-dialog");
  document.getElementById("close-redaction-dialog")?.addEventListener("click", () => redactionDialog?.close());
  document.getElementById("start-redacting")?.addEventListener("click", () => {
    redactionDialog?.close();
    documentText.scrollIntoView({ behavior: "smooth", block: "center" });
  });

  addButton.addEventListener("click", () => {
    const selection = window.getSelection();
    if (!selection || selection.rangeCount !== 1 || selection.isCollapsed) {
      redactionError("Select a specific passage in the record text first.");
      return;
    }
    const range = selection.getRangeAt(0);
    if (!documentText.contains(range.commonAncestorContainer)) {
      redactionError("The selected text must be inside the record.");
      return;
    }
    const prefix = range.cloneRange();
    prefix.selectNodeContents(documentText);
    prefix.setEnd(range.startContainer, range.startOffset);
    const start = characterLength(prefix.toString());
    const selected = range.toString();
    const end = start + characterLength(selected);
    if (!selected.trim()) {
      redactionError("Select record text rather than empty space.");
      return;
    }
    if (characterLength(selected) > 2000) {
      redactionError("Select a smaller, minimum-necessary passage of 2,000 characters or fewer.");
      return;
    }
    if (redactions.some(item => item && start < item.end && end > item.start)) {
      redactionError("That passage overlaps an existing candidate blackout. Remove the overlap first.");
      return;
    }
    const enteredReason = window.prompt("Enter the reason or authority for this candidate blackout (1–300 characters):", "");
    if (enteredReason === null) return;
    const reason = enteredReason.trim();
    if (!reason || reason.includes("\0") || characterLength(reason) > 300) {
      redactionError("Enter a reason of 1–300 characters. This candidate blackout has not been added.");
      return;
    }
    redactions.push({ start, end, reason });
    redactions.sort((a, b) => a.start - b.start);
    invalidStoredData = false;
    redactionInteractionError = "";
    dirty = true;
    editedFields.add("redactions");
    touched.redactions = true;
    selection.removeAllRanges();
    render();
  });

  render();
})();
