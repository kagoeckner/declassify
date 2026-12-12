"use strict";

(() => {
  const form = document.getElementById("ask-form");
  if (!form) return;
  const excerpt = document.getElementById("ask-excerpt");
  const question = document.getElementById("ask-question");
  const mode = document.getElementById("ask-mode");
  const guidance = document.getElementById("ask-guidance");
  const guidanceField = document.getElementById("ask-guidance-field");
  const passages = document.getElementById("ask-passages");
  const source = document.getElementById("ask-source-text");
  const generate = document.getElementById("ask-generate");
  const status = document.getElementById("ask-form-status");
  const capacity = document.getElementById("ask-capacity-status");
  const selectionStatus = document.getElementById("ask-selection-status");
  const selectionButtons = [...document.querySelectorAll("[data-use-ask-selection]")];
  const count = value => Array.from(value).length;
  // Match Python str.strip(), which the server applies to the question.
  const strip = value => value.replace(/^[\u0009-\u000d\u001c-\u0020\u0085\u00a0\u1680\u2000-\u200a\u2028\u2029\u202f\u205f\u3000]+|[\u0009-\u000d\u001c-\u0020\u0085\u00a0\u1680\u2000-\u200a\u2028\u2029\u202f\u205f\u3000]+$/gu, "");
  const bytes = value => new TextEncoder().encode(value).length;
  const budgetBytes = value => Math.max(bytes(value), bytes(value.normalize("NFC")));
  const updateText = (element, value) => { if (element && element.textContent !== value) element.textContent = value; };
  let original = source?.textContent || "";
  let preparation = null;
  try {
    original = JSON.parse(document.getElementById("ask-source-data").textContent);
    preparation = JSON.parse(document.getElementById("ask-preparation-data").textContent);
    if (typeof original !== "string" || !preparation.factual || !preparation.guidance || !preparation.passages) throw new Error();
    // Preserve exact newlines and Unicode rather than HTML parser normalization.
    source.textContent = original;
  } catch (_) { preparation = null; }
  let submitting = false;
  let leaving = false;
  let selectedText = "";
  const touched = { excerpt: false, question: false, guidance: false };
  const modelAvailable = form.dataset.modelAvailable === "true";
  const guidanceEnabled = form.dataset.experimentalGuidanceEnabled === "true";
  const excerptLimit = excerpt.maxLength;
  const questionLimit = question.maxLength;

  function normalizedExcerpt() {
    if (original.includes(excerpt.value)) return excerpt.value;
    const value = excerpt.value.replace(/\r\n/g, "\n");
    return original.includes(value) ? value : excerpt.value;
  }

  function validate(showAll = false) {
    const comparison = mode.value === "guidance";
    const comparisonUnavailable = comparison && !guidanceEnabled;
    guidanceField.hidden = !comparison;
    guidance.disabled = submitting || !comparison || comparisonUnavailable;
    guidance.required = comparison && !comparisonUnavailable;
    passages.hidden = !comparison;
    const selectedPassage = comparison && guidance.value;
    passages.querySelectorAll(".guidance-passage").forEach(article => {
      article.hidden = Boolean(selectedPassage) && article.id !== `guidance-${guidance.value}`;
    });
    updateText(passages.querySelector("summary"), selectedPassage ? "Read the selected guidance passage" : "Browse available guidance passages");
    document.getElementById("ask-comparison-notice").hidden = !comparison;
    const excerptValue = normalizedExcerpt();
    const automaticSource = !comparison && !strip(excerptValue);
    excerpt.required = comparison;
    const excerptOptions = document.getElementById("ask-excerpt-options");
    if (excerptOptions && (comparison || strip(excerptValue))) excerptOptions.open = true;
    const questionValue = strip(question.value);
    const guidanceText = comparison ? preparation?.passages[guidance.value] : "";
    const excerptError = automaticSource ? "" : !strip(excerptValue) ? "Select or copy an exact passage from the document source."
      : count(excerptValue) > excerptLimit ? `Choose a shorter source passage (at most ${excerptLimit} characters).`
      : excerptValue.includes("\0") ? "Remove the unsupported control character from the excerpt."
      : !original.includes(excerptValue) ? "The excerpt does not match the document text. Select its text and choose Use selected text."
      : "";
    const questionError = !questionValue ? "Enter one focused question about the document."
      : count(questionValue) > questionLimit ? `Shorten the question to at most ${questionLimit} characters.`
      : questionValue.includes("\0") ? "Remove the unsupported control character from the question." : "";
    const guidanceError = comparison && !guidanceText ? "Choose one available verified guidance passage." : "";
    let tooLarge = false;
    if (preparation && !automaticSource && (!comparison || guidanceText)) {
      // These are the same source separators and per-message raw/NFC maximum
      // used by inference.validate_model_input/validate_guidance_input.
      const content = comparison
        ? `Record:\n${excerptValue}\nGuidance:\n${guidanceText}\nQuestion: ${questionValue}`
        : `Read this synthetic record:\n${excerptValue}\n\nQuestion: ${questionValue}\nAnswer briefly:`;
      const settings = comparison ? preparation.guidance : preparation.factual;
      tooLarge = settings.system + budgetBytes(content) > settings.limit;
    }
    const budgetError = tooLarge ? "The sources and question are too long together. Shorten the excerpt or question." : "";
    excerpt.setCustomValidity(excerptError || budgetError);
    question.setCustomValidity(questionError);
    guidance.setCustomValidity(guidanceError);
    for (const [field, input, message, key] of [
      ["excerpt", excerpt, excerptError, "excerpt"],
      ["question", question, questionError, "question"],
      ["guidance", guidance, guidanceError, "guidance"],
    ]) {
      const visible = Boolean(message) && (showAll || touched[key]);
      const target = document.getElementById(`ask-${field}-error`);
      target.hidden = !visible;
      updateText(target, visible ? message : "");
      input.setAttribute("aria-invalid", String(visible || field === "excerpt" && tooLarge));
    }
    updateText(document.getElementById("ask-excerpt-count"), `${count(excerpt.value)} / ${excerptLimit} characters`);
    updateText(document.getElementById("ask-question-count"), `${count(question.value)} / ${questionLimit} characters`);
    mode.setCustomValidity(comparisonUnavailable ? "Guidance comparison is disabled. Choose Find a fact in the document to continue." : "");
    const valid = !comparisonUnavailable && !excerptError && !questionError && !guidanceError && !tooLarge && Boolean(preparation);
    updateText(capacity, comparisonUnavailable ? "Choose Find a fact in the document to prepare a new question; the guidance comparison cannot be generated."
      : !preparation ? "Preparation feedback is unavailable. Reload the page before generating."
      : budgetError || (valid ? automaticSource ? "The app will select a source passage for this question. Check the source shown with the reply." : "The excerpt and question fit together. Check the source before generating."
        : "Enter a focused question. You can leave the optional source excerpt blank."));
    capacity.classList.toggle("form-field-error", tooLarge || !preparation);
    capacity.closest(".ask-input-feedback")?.classList.toggle("error", tooLarge || !preparation);
    generate.disabled = submitting || !modelAvailable || !valid;
    if (!submitting) updateText(status, !modelAvailable
      ? "Question answering is unavailable. You can return to your review without an AI answer."
      : comparisonUnavailable ? "New guidance comparisons are disabled. Choose Find a fact in the document explicitly to prepare a factual question."
      : valid ? "Ready to generate an advisory draft."
      : budgetError || "Complete the required fields to enable generation.");
    return valid;
  }

  for (const [input, key] of [[excerpt, "excerpt"], [question, "question"], [guidance, "guidance"]]) {
    input.addEventListener("input", () => { touched[key] = true; validate(); });
    input.addEventListener("change", () => { touched[key] = true; if (key === "guidance") passages.open = true; validate(); });
    input.addEventListener("blur", () => { touched[key] = true; validate(); });
  }
  mode.addEventListener("change", () => { passages.open = Boolean(guidance.value); validate(); });

  document.addEventListener("selectionchange", () => {
    const selection = window.getSelection();
    if (!selection || selection.rangeCount !== 1 || selection.isCollapsed) return;
    const range = selection.getRangeAt(0);
    if (!source.contains(range.startContainer) || !source.contains(range.endContainer)) return;
    selectedText = range.toString();
    selectionButtons.forEach(button => { button.hidden = !strip(selectedText); });
  });
  selectionButtons.forEach(button => {
    button.addEventListener("mousedown", event => event.preventDefault());
    button.addEventListener("click", () => {
      if (!strip(selectedText) || !original.includes(selectedText)) {
        updateText(selectionStatus, "Select a passage inside this document source first.");
        return;
      }
      if (count(selectedText) > excerptLimit) {
        updateText(selectionStatus, `That selection is too long. Choose a shorter passage (at most ${excerptLimit} characters).`);
        return;
      }
      excerpt.value = selectedText;
      touched.excerpt = true;
      validate();
      updateText(selectionStatus, `Copied ${count(selectedText)} source characters into the excerpt. Nothing has been submitted.`);
      question.focus();
      question.scrollIntoView({ block: "center" });
    });
  });

  const hasDraft = () => Boolean(strip(excerpt.value) || strip(question.value));
  const confirmLeaving = () => !hasDraft() || window.confirm(submitting
    ? "Leave while the question is being processed? A completed answer will be in Drafts awaiting review; your current form entries will close."
    : "Leave this question? Your unsent excerpt and question will be lost.");
  document.addEventListener("click", event => {
    if (event.defaultPrevented || event.button !== 0 || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
    const link = event.target instanceof Element ? event.target.closest("a[href]") : null;
    if (!link || link.hasAttribute("download") || link.target && link.target !== "_self") return;
    const destination = new URL(link.href, location.href);
    if (!["http:", "https:"].includes(destination.protocol)) return;
    if (destination.origin === location.origin && destination.pathname === location.pathname && destination.search === location.search && link.getAttribute("href").includes("#")) return;
    if (!confirmLeaving()) event.preventDefault();
    else leaving = true;
  });
  document.addEventListener("submit", event => {
    if (event.defaultPrevented || event.target === form) return;
    if (!confirmLeaving()) event.preventDefault();
    else leaving = true;
  });
  window.addEventListener("beforeunload", event => {
    if (leaving || !hasDraft()) return;
    event.preventDefault();
    event.returnValue = "";
  });
  function showRequestError(message, signIn = false) {
    let summary = document.getElementById("ask-error-summary");
    if (!summary) {
      summary = document.createElement("section");
      summary.id = "ask-error-summary";
      summary.className = "alert error";
      summary.setAttribute("role", "alert");
      summary.tabIndex = -1;
      document.querySelector(".ask-layout").before(summary);
    }
    summary.replaceChildren();
    const heading = document.createElement("h2");
    heading.textContent = "The question could not be completed";
    const detail = document.createElement("p");
    detail.textContent = message;
    const retained = document.createElement("p");
    retained.textContent = "Your excerpt and question are still in the form. Nothing has been submitted again automatically.";
    summary.append(heading, detail, retained);
    if (signIn) {
      const link = document.createElement("a");
      link.href = "/login";
      link.target = "_blank";
      link.rel = "noopener";
      link.textContent = "Open sign-in in a separate tab ↗";
      summary.append(link);
    }
    summary.focus();
  }

  form.addEventListener("submit", async event => {
    event.preventDefault();
    if (submitting || !validate(true) || !form.checkValidity()) {
      if (!submitting) form.reportValidity();
      return;
    }
    // Snapshot before disabling selects; disabled fields are omitted by FormData.
    const payload = new URLSearchParams(new FormData(form));
    submitting = true;
    excerpt.readOnly = true;
    question.readOnly = true;
    mode.disabled = true;
    guidance.disabled = true;
    selectionButtons.forEach(button => { button.disabled = true; });
    form.setAttribute("aria-busy", "true");
    status.setAttribute("aria-busy", "true");
    generate.disabled = true;
    updateText(generate, "Generating answer…");
    updateText(status, "Generating an advisory draft. Question fields are locked until it finishes. Keep this tab open; the answer can take a while.");
    try {
      // Reauthenticate the same actor before posting. A new-tab sign-in can
      // refresh this form's CSRF token without discarding the prepared question.
      const session = await fetch(form.dataset.sessionUrl, { credentials: "same-origin", mode: "same-origin", headers: { Accept: "application/json" } });
      if (!session.ok || session.redirected) {
        const expired = session.status === 401 || session.redirected;
        showRequestError(expired
          ? "Your session has expired. Sign in again as the original account in a separate tab, then return here and choose Generate answer."
          : "Your access to this document has changed. Keep any notes you need and contact an administrator before continuing.", expired);
        return;
      }
      const fresh = await session.json();
      if (String(fresh.user_id) !== form.dataset.ownerId) {
        showRequestError("A different account is signed in. In the separate tab, sign out of the other account, then sign in as the original account and return here to retry.", true);
        return;
      }
      if (typeof fresh.csrf_token !== "string" || !fresh.csrf_token) throw new Error("The sign-in check could not be completed. Your entries are still here; try again.");
      form.querySelector('input[name="csrf_token"]').value = fresh.csrf_token;
      payload.set("csrf_token", fresh.csrf_token);
      const response = await fetch(form.action, {
        method: "POST", credentials: "same-origin", mode: "same-origin",
        headers: { Accept: "text/html", "Content-Type": "application/x-www-form-urlencoded" },
        body: payload,
      });
      const destination = new URL(response.url || form.action, location.href);
      if (response.redirected && destination.pathname === "/login") {
        showRequestError("Your session expired before the request completed. Sign in as the original account in a separate tab, then return here and retry.", true);
        return;
      }
      if (response.ok && response.redirected && destination.origin === location.origin && /^\/answers\/\d+$/.test(destination.pathname)) {
        leaving = true;
        location.assign(destination.href);
        return;
      }
      if (response.status === 403) {
        showRequestError("Your sign-in changed while the request was being checked. Use the original account in a separate tab, then return here and retry.", true);
      } else if (response.status === 404) {
        showRequestError("This document is no longer available to your account. Your prepared question remains here; contact an administrator before continuing.");
      } else {
        const returned = new DOMParser().parseFromString(await response.text(), "text/html");
        const detail = returned.querySelector("#ask-error-summary > p, .alert.error");
        showRequestError(detail?.textContent || "The answer could not be completed. Your entries are still here; try again later.");
      }
    } catch (error) {
      showRequestError(error instanceof TypeError
        ? "The connection could not be completed. Your entries are still here; check the connection and try again."
        : error.message || "The answer could not be completed. Your entries are still here; try again later.");
    } finally {
      submitting = false;
      excerpt.readOnly = false;
      question.readOnly = false;
      mode.disabled = false;
      selectionButtons.forEach(button => { button.disabled = false; });
      form.removeAttribute("aria-busy");
      status.removeAttribute("aria-busy");
      updateText(generate, "Generate answer");
      validate();
    }
  });
  // A browser Back operation can restore a form whose old submission was busy.
  window.addEventListener("pageshow", () => {
    submitting = false;
    excerpt.readOnly = false;
    question.readOnly = false;
    mode.disabled = false;
    selectionButtons.forEach(button => { button.disabled = false; });
    leaving = false;
    form.removeAttribute("aria-busy");
    status.removeAttribute("aria-busy");
    updateText(generate, "Generate answer");
    validate();
  });
  validate();
  document.getElementById("ask-error-summary")?.focus();
})();
