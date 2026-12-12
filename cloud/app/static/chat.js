"use strict";

(() => {
  const panel = document.getElementById("document-chat-panel");
  const opener = document.getElementById("review-ask-link");
  const workspace = panel?.closest(".case-workspace, .site-workspace");
  const primary = document.getElementById("case-primary-work") || document.getElementById("site-primary-work");
  if (!panel || !opener || !workspace) return;
  const form = document.getElementById("document-chat-form");
  const question = document.getElementById("document-chat-question");
  const send = document.getElementById("document-chat-send");
  const threads = document.getElementById("document-chat-threads");
  const newThread = document.getElementById("document-chat-new");
  const messages = document.getElementById("document-chat-messages");
  const status = document.getElementById("document-chat-status");
  const error = document.getElementById("document-chat-error");
  const retry = document.getElementById("document-chat-retry");
  const signIn = document.getElementById("document-chat-sign-in");
  const activity = document.getElementById("document-chat-activity");
  const count = document.getElementById("document-chat-question-count");
  const questionError = document.getElementById("document-chat-question-error");
  const documentId = panel.dataset.documentId || null;
  const scope = panel.dataset.scope || "document";
  const launcherLabel = document.getElementById("document-chat-launcher-label");
  const mainViewport = document.getElementById("main-content");
  const sizeWorkspace = () => {
    if (mainViewport) document.documentElement.style.setProperty("--assistant-workspace-height", `${mainViewport.clientHeight}px`);
  };
  if (mainViewport && typeof ResizeObserver !== "undefined") new ResizeObserver(sizeWorkspace).observe(mainViewport);
  window.addEventListener("resize", sizeWorkspace);
  sizeWorkspace();
  const baseUrl = panel.dataset.chatUrl;
  let csrf = "";
  let view = null;
  let threadId = null;
  let limit = 1000;
  let busy = false;
  let sending = false;
  let lastControl = null;
  let needsRefresh = false;
  let pendingQuestion = null;
  let unconfirmedQuestion = null;
  const length = value => Array.from(value).length;
  const canAsk = payload => Boolean(payload && (payload.assistant_available || payload.reference_available || payload.model_available));
  const node = (tag, className, text) => {
    const element = document.createElement(tag);
    if (className) element.className = className;
    if (text !== undefined) element.textContent = String(text);
    return element;
  };
  const setStatus = text => { status.textContent = text; };
  const publishState = () => document.dispatchEvent(new CustomEvent("document-chat-state", {
    detail: { draft: Boolean(question.value.trim()), busy: sending },
  }));

  document.addEventListener("focusin", event => {
    if (event.target instanceof HTMLElement && primary?.contains(event.target)) lastControl = event.target;
  });

  function validate(show = false) {
    const value = question.value.trim();
    const problem = !value ? "Enter a question for the assistant."
      : length(value) > limit ? `Shorten your question to ${limit} characters or fewer.`
      : value.includes("\0") ? "Remove the unsupported control character from your question." : "";
    question.setCustomValidity(problem);
    questionError.textContent = problem;
    questionError.hidden = !show || !problem;
    question.setAttribute("aria-invalid", String(show && Boolean(problem)));
    count.textContent = `${length(question.value)} / ${limit}`;
    send.disabled = busy || !view || !canAsk(view) || Boolean(problem) || needsRefresh;
    publishState();
    return !problem;
  }

  function controls() {
    question.disabled = false;
    question.readOnly = false;
    threads.disabled = busy || !view || !view.threads.length;
    newThread.disabled = busy || !view;
    form.setAttribute("aria-busy", String(sending));
    send.textContent = sending ? "Preparing…" : "Send";
    panel.querySelectorAll("[data-chat-repeat]").forEach(button => {
      button.disabled = busy;
    });
    validate();
  }

  function showError(message, { login = false, refresh = true } = {}) {
    error.textContent = message;
    error.hidden = false;
    signIn.hidden = !login;
    retry.hidden = !refresh;
  }

  function clearError() {
    error.hidden = true;
    error.textContent = "";
    retry.hidden = true;
    signIn.hidden = true;
  }

  function verifyActor(payload) {
    if (!payload || String(payload.user_id) !== panel.dataset.ownerId) {
      const problem = new Error("A different account is signed in. Sign in again as the account that opened this document, then check the conversation. Your unsent question stays here.");
      problem.login = true;
      throw problem;
    }
    if (payload.document_id !== undefined && payload.document_id !== documentId || payload.scope && payload.scope !== scope) throw new Error("The conversation context changed. Reload the page before continuing.");
    if (typeof payload.csrf_token === "string" && payload.csrf_token) {
      csrf = payload.csrf_token;
      document.querySelectorAll('input[name="csrf_token"]').forEach(input => { input.value = csrf; });
    }
  }

  async function request(path, data = null) {
    const response = await fetch(path, {
      method: data ? "POST" : "GET", credentials: "same-origin", mode: "same-origin", cache: "no-store",
      headers: data ? { Accept: "application/json", "Content-Type": "application/x-www-form-urlencoded" } : { Accept: "application/json" },
      ...(data ? { body: new URLSearchParams(data) } : {}),
    });
    if (response.redirected || response.status === 401) {
      const problem = new Error("Your session has expired. Sign in again in a new tab, then check the conversation. Your unsent question and document review stay here.");
      problem.login = true;
      throw problem;
    }
    if (response.status === 403) throw new Error("Your sign-in verification changed. Check the conversation to refresh verification before trying again. Your entries stay here.");
    if (response.status === 404) throw new Error("This conversation or document is no longer available to your account. Keep any unsent question you need and contact an administrator.");
    if (!response.headers.get("content-type")?.includes("application/json")) throw new Error("The server response could not be read. Check the conversation before sending again.");
    const payload = await response.json();
    if (response.status === 400) {
      const problem = new Error(typeof payload.detail === "string" ? payload.detail : "Shorten or rephrase your question before sending it again.");
      problem.inputError = true;
      throw problem;
    }
    // Error views for failed inference still contain the actual, persisted turn.
    if (!response.ok && !Array.isArray(payload.turns)) {
      throw new Error(typeof payload.error === "string" ? payload.error : "The request could not be completed. Your unsent question is still here.");
    }
    verifyActor(payload);
    return { payload, ok: response.ok };
  }

  function viewUrl() {
    return threadId === null ? baseUrl : `${baseUrl}?${new URLSearchParams({ thread_id: String(threadId) })}`;
  }

  function inlineText(element, value, turn = null) {
    const known = new Set((turn?.references || []).map(reference => reference.id));
    for (const part of String(value).split(/(\*\*[^*\n]+\*\*|\[[DGW][1-9][0-9]*\])/g)) {
      if (part.startsWith("**") && part.endsWith("**") && part.length > 4) {
        element.append(node("strong", "", part.slice(2, -2)));
      } else if (/^\[[DGW][1-9][0-9]*\]$/.test(part) && known.has(part.slice(1, -1))) {
        const id = part.slice(1, -1);
        const control = node("button", "document-chat-citation", part);
        control.type = "button";
        control.setAttribute("aria-label", `Read source ${id}`);
        control.addEventListener("click", () => {
          const evidence = control.closest("article")?.querySelector(".document-chat-evidence");
          if (!evidence) return;
          evidence.open = true;
          const reference = [...evidence.querySelectorAll("[data-reference-id]")].find(item => item.dataset.referenceId === id);
          if (reference) { reference.scrollIntoView({ block: "nearest" }); reference.focus({ preventScroll: true }); }
        });
        element.append(control);
      } else element.append(document.createTextNode(part));
    }
  }

  function richText(value, turn = null) {
    const content = node("div", "document-chat-message-text");
    let paragraph = [];
    let list = null;
    const flush = () => {
      if (paragraph.length) { const text = node("p"); inlineText(text, paragraph.join("\n"), turn); content.append(text); }
      paragraph = [];
    };
    for (const line of String(value).split("\n")) {
      const bullet = line.match(/^\s*(?:([-*•])|(\d+)[.)])\s+(.+)$/);
      if (bullet) {
        flush();
        const tag = bullet[1] ? "UL" : "OL";
        if (!list || list.tagName !== tag) {
          list = node(tag.toLowerCase());
          if (bullet[2] && Number(bullet[2]) > 0 && Number(bullet[2]) < 100000) list.start = Number(bullet[2]);
          content.append(list);
        }
        const item = node("li"); inlineText(item, bullet[3], turn); list.append(item);
      } else {
        list = null;
        if (!line.trim()) flush(); else paragraph.push(line);
      }
    }
    flush();
    return content;
  }

  const savedOutput = document.getElementById("answer-output");
  if (savedOutput) {
    const formatted = richText(savedOutput.textContent);
    formatted.id = "answer-output";
    formatted.classList.add("answer-rich-output");
    savedOutput.replaceWith(formatted);
  }

  function safeReader(value) {
    if (typeof value !== "string" || !value.startsWith("/")) return null;
    const url = new URL(value, location.origin);
    if (url.origin !== location.origin || !(/^\/guidance(?:\/files\/[A-Za-z0-9._-]+)?$/.test(url.pathname)
      || /^\/documents\/[A-Za-z0-9._-]{1,80}$/.test(url.pathname))) return null;
    return url.pathname + url.search + url.hash;
  }

  function sourceEvidence(turn) {
    const references = Array.isArray(turn.references) && turn.references.length ? turn.references : turn.source && typeof turn.source.excerpt === "string"
      ? [{ id: "D1", kind: "document", title: "Selected document passage", text: turn.source.excerpt, source: turn.source }] : [];
    if (!references.length) return null;
    const evidence = node("details", "document-chat-evidence");
    evidence.append(node("summary", "", turn.status === "completed" ? "Sources for this reply" : "Related sources"));
    const cited = Array.isArray(turn.citations) ? turn.citations.filter(id => references.some(reference => reference.id === id)) : [];
    evidence.append(node("p", "", turn.status !== "completed"
      ? "A reply was not completed. These references relate to the request."
      : turn.citation_status === "invalid_citations"
      ? "The reply includes a reference that was not provided. Verify its claims against the sources below."
      : cited.length ? `The reply mentions ${cited.join(", ")}. Check its claims against these passages.`
      : "The reply did not identify a source reference. Check these passages provided to Qwen before relying on it."));
    for (const reference of references) {
      const article = node("section", "document-chat-reference");
      article.dataset.referenceId = String(reference.id || "");
      article.tabIndex = -1;
      article.append(node("h4", "", `${reference.id || "Source"} · ${reference.title || reference.kind || "Reference"}`));
      if (reference.kind === "workflow") article.append(node("small", "", "Platform workflow description"));
      article.append(node("blockquote", "", reference.text || reference.source?.excerpt || ""));
      const actions = node("div", "source-actions");
      const source = reference.source;
      const exact = source && documentId && source.document_id === documentId && source.body_sha256 === panel.dataset.documentHash
        && Number.isInteger(source.start) && Number.isInteger(source.end) && source.start >= 0 && source.end > source.start;
      if (exact) {
        const locate = node("button", "button secondary small", "Show in document");
        locate.type = "button";
        locate.addEventListener("click", () => {
          document.dispatchEvent(new CustomEvent("document-chat-locate-source", { detail: source }));
          setStatus("Source passage selected in the document. Your annotations and review entries are unchanged.");
        });
        actions.append(locate);
      }
      const reader = safeReader(reference.reader_url);
      if (reader) {
        const link = node("a", "", "Open source ↗"); link.href = reader; link.target = "_blank"; link.rel = "noopener"; actions.append(link);
      }
      article.append(actions);
      if (exact) article.append(node("small", "", `Exact document characters ${source.start}–${source.end}.`));
      evidence.append(article);
    }
    return evidence;
  }

  function renderTurns(autoScroll) {
    const oldScroll = messages.scrollTop;
    const fragment = document.createDocumentFragment();
    if (!view.turns.length) {
      fragment.append(node("p", "document-chat-empty", scope === "workspace" ? "Ask about the guidance or how to use the review workflow. Open a document to include its text." : "What would you like to understand about this document? We can talk through the guidance and your next steps too."));
    }
    for (const turn of view.turns) {
      const user = node("article", "document-chat-message document-chat-user");
      user.append(node("strong", "document-chat-speaker", "You"), node("p", "document-chat-message-text", turn.question || ""));
      fragment.append(user);
      const assistant = node("article", "document-chat-message document-chat-assistant");
      const applicationReference = turn.actual_model_request === false || ["application_reference", "guidance_reference", "workflow_reference", "site_help"].includes(turn.response_kind);
      const referenceOrigin = turn.reference_type === "workflow_reference" ? "Site help" : turn.reference_type === "guidance_reference" || turn.response_kind === "guidance_reference" || (turn.references || []).some(reference => reference.kind === "guidance") ? "Guidance reference" : "Site help";
      assistant.append(node("strong", "document-chat-speaker", "Assistant"));
      if (turn.status === "completed" && typeof turn.output === "string") {
        assistant.append(richText(turn.output, turn));
        const actions = node("div", "document-chat-reply-actions");
        const evidence = sourceEvidence(turn);
        if (evidence) actions.append(evidence);
        const details = node("details", "document-chat-reply-details");
        details.append(node("summary", "", "Details"));
        details.append(node("small", "document-chat-origin", applicationReference ? referenceOrigin : "Private Qwen"));
        details.append(node("p", "", applicationReference
          ? "Prepared directly from application guidance or workflow references. No model was called."
          : `${turn.model || "Qwen"}${turn.model_revision ? ` · revision ${turn.model_revision}` : ""}`));
        if (!applicationReference && Number.isInteger(turn.history_turns_used)) details.append(node("p", "", `Used ${turn.history_turns_used} recent conversation turn${turn.history_turns_used === 1 ? "" : "s"}.`));
        actions.append(details);
        assistant.append(actions);
      } else {
        const text = turn.status === "pending"
          ? "A reply is still being prepared. Use Check conversation to see its result; do not send the same question again yet."
          : turn.error_message || "No reply was completed for this question. You can edit the question and explicitly send it again.";
        assistant.append(node("p", "document-chat-message-text", text));
        const related = sourceEvidence(turn);
        if (related) assistant.append(related);
        if (turn.status === "pending") retry.hidden = false;
        else {
          const repeat = node("button", "button secondary small", "Edit and ask again");
          repeat.type = "button";
          repeat.dataset.chatRepeat = "true";
          repeat.addEventListener("click", () => {
            question.value = turn.question || "";
            validate(true);
            question.focus();
            setStatus("Question copied into the composer. Edit it if needed, then choose Send. Nothing was sent automatically.");
          });
          assistant.append(repeat);
        }
      }
      fragment.append(assistant);
    }
    if (pendingQuestion) {
      const outgoing = node("article", "document-chat-message document-chat-user document-chat-optimistic");
      outgoing.append(node("strong", "document-chat-speaker", "You"), node("p", "document-chat-message-text", pendingQuestion));
      const typing = node("article", "document-chat-message document-chat-assistant document-chat-typing");
      typing.setAttribute("aria-label", "Assistant is preparing a reply");
      typing.append(node("strong", "document-chat-speaker", "Assistant"), node("p", "document-chat-message-text", "Thinking…"));
      fragment.append(outgoing, typing);
    }
    messages.replaceChildren(fragment);
    messages.scrollTop = autoScroll ? messages.scrollHeight : oldScroll;
  }

  function apply(payload, autoScroll = true) {
    if (!Array.isArray(payload.threads) || !Array.isArray(payload.turns)) throw new Error("Conversation history could not be read. Your question stays here.");
    pendingQuestion = null;
    view = payload;
    if (payload.turns.some(turn => turn.status === "pending")) {
      needsRefresh = true;
      retry.hidden = false;
    }
    threadId = payload.thread?.id ?? null;
    if (Number.isInteger(payload.max_question_chars) && payload.max_question_chars > 0) limit = payload.max_question_chars;
    question.maxLength = limit * 2; // Native maxlength counts UTF-16; server limits Unicode code points.
    const options = document.createDocumentFragment();
    if (!payload.threads.length) {
      const option = node("option", "", "No conversation yet");
      option.value = "";
      options.append(option);
    }
    for (const thread of payload.threads) {
      const option = node("option", "", thread.title || "Untitled conversation");
      option.value = String(thread.id);
      option.selected = String(thread.id) === String(threadId);
      options.append(option);
    }
    threads.replaceChildren(options);
    renderTurns(autoScroll);
    controls();
  }

  async function loadConversation() {
    if (busy) return;
    const recovering = needsRefresh;
    busy = true;
    clearError();
    setStatus("Loading your document conversation…");
    controls();
    try {
      const { payload } = await request(viewUrl());
      needsRefresh = false;
      apply(payload);
      const recovered = recovering && payload.turns.at(-1)?.status === "completed"
        && payload.turns.at(-1).question === (unconfirmedQuestion || question.value.trim());
      if (recovered) {
        if (question.value.trim() === unconfirmedQuestion) question.value = "";
        unconfirmedQuestion = null;
      }
      setStatus(needsRefresh ? "A reply is still preparing. Choose Check conversation before sending another question."
        : recovered ? "Stored reply recovered. Your conversation is recorded; the question was not sent again."
        : payload.model_available ? "Conversation loaded. Ask a question or follow up on a reply."
        : canAsk(payload) ? "Conversation loaded. Reference help is available; Qwen is unavailable here."
        : "The assistant is unavailable. Your conversation history and other work are still available.");
      if (!panel.hidden && document.activeElement?.id === "document-chat-title") question.focus();
    } catch (problem) {
      showError(problem.message || "Conversation history could not be loaded. Your question stays here.", { login: Boolean(problem.login) });
    } finally {
      busy = false;
      controls();
    }
  }

  async function newConversation() {
    if (busy) return;
    busy = true;
    clearError();
    controls();
    try {
      await request(viewUrl()); // Refresh the original actor's CSRF before writing.
      const { payload } = await request(`${baseUrl}/threads`, { csrf_token: csrf });
      needsRefresh = false;
      apply(payload);
      setStatus(question.value.trim() ? "New conversation ready. Your unsent question is still in the composer." : "New conversation ready. What would you like to talk through?");
      question.focus();
    } catch (problem) {
      showError(problem.message || "A new conversation could not be created. Check conversation history before trying again.", { login: Boolean(problem.login) });
    } finally {
      busy = false;
      controls();
    }
  }

  form.addEventListener("submit", async event => {
    event.preventDefault();
    if (busy || !validate(true) || !canAsk(view) || needsRefresh) return;
    const submitted = question.value.trim();
    busy = true;
    sending = true;
    pendingQuestion = submitted;
    unconfirmedQuestion = null;
    question.value = "";
    renderTurns(true);
    clearError();
    controls();
    setStatus("Preparing a reply. You can keep working; completed replies stay in the conversation.");
    activity.textContent = "Chat reply preparing…";
    let postStarted = false;
    try {
      const fresh = await request(viewUrl());
      if (!canAsk(fresh.payload)) throw new Error("The assistant is unavailable. Your question stays here; you can continue your work.");
      const data = { csrf_token: csrf, question: submitted };
      if (threadId !== null) data.thread_id = String(threadId);
      postStarted = true;
      const { payload, ok } = await request(baseUrl, data);
      apply(payload);
      const completed = payload.turn?.status === "completed" || payload.turns.at(-1)?.status === "completed" && ok;
      if (!completed && !question.value.trim()) question.value = submitted;
      needsRefresh = false;
      setStatus(completed ? "Reply ready. Ask a follow-up whenever you like." : "No reply was completed. Your question is still in the composer; edit it before explicitly sending again.");
      activity.textContent = panel.hidden ? "Chat reply ready" : "";
      if (!panel.hidden && [question, send].includes(document.activeElement)) question.focus();
    } catch (problem) {
      needsRefresh = postStarted && !problem.inputError;
      unconfirmedQuestion = needsRefresh ? submitted : null;
      pendingQuestion = null;
      if (!question.value.trim()) question.value = submitted;
      renderTurns(false);
      showError(needsRefresh
        ? "The reply result could not be confirmed. Your question stays here. Choose Check conversation before sending again; a completed reply may already be stored."
        : problem.message || "The question could not be sent. Your draft is still here.", { login: Boolean(problem.login) });
      activity.textContent = panel.hidden ? "Chat needs attention" : "";
    } finally {
      busy = false;
      sending = false;
      controls();
    }
  });
  question.addEventListener("input", () => validate(true));
  question.addEventListener("keydown", event => {
    if (event.key !== "Enter" || event.shiftKey || event.isComposing) return;
    event.preventDefault();
    if (!send.disabled && validate(true)) form.requestSubmit();
  });
  threads.addEventListener("change", () => {
    threadId = threads.value || null;
    loadConversation();
  });
  newThread.addEventListener("click", newConversation);
  retry.addEventListener("click", loadConversation);

  function close() {
    panel.hidden = true;
    workspace.classList.remove("has-chat-popup");
    opener.setAttribute("aria-expanded", "false");
    opener.setAttribute("aria-label", "Open chat");
    if (launcherLabel) launcherLabel.textContent = "Chat";
    (lastControl?.isConnected && !lastControl.closest("[hidden]") ? lastControl : opener).focus();
  }
  function open() {
    panel.hidden = false;
    workspace.classList.add("has-chat-popup");
    opener.setAttribute("aria-expanded", "true");
    opener.setAttribute("aria-label", "Close chat");
    if (launcherLabel) launcherLabel.textContent = "Close chat";
    activity.textContent = sending ? "Chat reply preparing…" : "";
    document.getElementById("document-chat-title").focus({ preventScroll: true });
    if (!view || needsRefresh) loadConversation();
  }
  if (!document.querySelector(".review-heading")) {
    let departing = false;
    const unsent = () => Boolean(question.value.trim()) || sending;
    const confirmDeparture = () => !unsent() || window.confirm("Leave this page? Your conversation history stays saved, but the unsent message will close.");
    document.addEventListener("click", event => {
      if (event.defaultPrevented || event.button !== 0 || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
      const link = event.target instanceof Element ? event.target.closest("a[href]") : null;
      if (!link || link.target && link.target !== "_self" || link.hasAttribute("download")) return;
      const destination = new URL(link.href, location.href);
      if (destination.origin === location.origin && destination.pathname === location.pathname && destination.search === location.search && link.getAttribute("href").includes("#")) return;
      if (!confirmDeparture()) event.preventDefault(); else departing = true;
    });
    document.addEventListener("submit", event => {
      if (event.defaultPrevented || event.target === form) return;
      if (!confirmDeparture()) event.preventDefault(); else departing = true;
    });
    window.addEventListener("beforeunload", event => { if (!departing && unsent()) { event.preventDefault(); event.returnValue = ""; } });
    window.addEventListener("pageshow", () => { departing = false; });
  }
  opener.addEventListener("click", () => panel.hidden ? open() : close());
  document.getElementById("close-document-chat").addEventListener("click", close);
  panel.addEventListener("keydown", event => {
    if (event.key === "Escape" && !event.defaultPrevented) {
      event.preventDefault();
      close();
    }
  });
  window.addEventListener("hashchange", () => {
    if (["#document-chat", "#document-chat-panel"].includes(location.hash) && panel.hidden) open();
  });
  if (["#document-chat", "#document-chat-panel"].includes(location.hash)) open();
})();
