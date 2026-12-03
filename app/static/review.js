"use strict";

(() => {
  const heading = document.querySelector(".review-heading[data-document-id]");
  document.addEventListener("keydown", (event) => {
    if (!heading || !["ArrowLeft", "ArrowRight"].includes(event.key) || event.altKey || event.ctrlKey || event.metaKey || event.shiftKey) return;
    const target = event.target;
    if (target instanceof HTMLElement && (target.matches("input, textarea, select, button, a") || target.isContentEditable)) return;
    const url = event.key === "ArrowLeft" ? heading.dataset.previousUrl : heading.dataset.nextUrl;
    if (!url) return;
    event.preventDefault();
    window.location.assign(url);
  });

  const documentText = document.getElementById("document-text");
  const addButton = document.getElementById("add-redaction");
  const redactionInput = document.getElementById("redactions-json");
  const redactionList = document.getElementById("redaction-list");
  const redactionTools = document.getElementById("analyst-redaction-tools");
  const suggestionData = document.getElementById("suggested-redactions-data");
  const useSuggestions = document.getElementById("use-suggested-redactions");
  if (!documentText || !addButton || !redactionInput || !redactionList) return;

  const redactions = [];

  function render() {
    redactionInput.value = JSON.stringify(redactions.map(({ start, end, reason }) => ({ start, end, reason })));
    redactionList.replaceChildren();
    if (redactions.length === 0) {
      const hint = document.createElement("small");
      hint.textContent = "Select text in the record and choose “Add selected span” to propose minimum-necessary redactions.";
      redactionList.appendChild(hint);
      return;
    }
    redactions.forEach((item, index) => {
      const row = document.createElement("div");
      row.className = "redaction-item";
      const text = document.createElement("span");
      text.textContent = `${item.start}–${item.end}: “${item.excerpt}” · ${item.reason}`;
      const remove = document.createElement("button");
      remove.type = "button";
      remove.textContent = "Remove";
      remove.addEventListener("click", () => {
        redactions.splice(index, 1);
        render();
      });
      row.append(text, remove);
      redactionList.appendChild(row);
    });
  }

  if (useSuggestions && suggestionData) {
    useSuggestions.addEventListener("click", () => {
      const suggestions = JSON.parse(suggestionData.textContent || "[]");
      redactions.splice(0, redactions.length, ...suggestions.map(item => ({
        start: item.start,
        end: item.end,
        reason: item.reason,
        excerpt: item.text.replace(/\s+/g, " ").slice(0, 90),
      })));
      render();
    });
  }

  const redactionDialog = document.getElementById("redaction-dialog");
  document.querySelectorAll('input[name="assessment"]').forEach(input => input.addEventListener("change", () => {
    const redactionMode = input.value === "declassify_with_redactions";
    redactionTools?.toggleAttribute("hidden", !redactionMode);
    addButton.toggleAttribute("hidden", !redactionMode);
    if (redactionMode && redactionDialog?.showModal && !redactionDialog.open) redactionDialog.showModal();
  }));
  document.getElementById("close-redaction-dialog")?.addEventListener("click", () => redactionDialog?.close());
  document.getElementById("start-redacting")?.addEventListener("click", () => {
    redactionDialog?.close();
    documentText.scrollIntoView({ behavior: "smooth", block: "center" });
  });

  addButton.addEventListener("click", () => {
    const selection = window.getSelection();
    if (!selection || selection.rangeCount !== 1 || selection.isCollapsed) {
      window.alert("Select a specific span in the record text first.");
      return;
    }
    const range = selection.getRangeAt(0);
    if (!documentText.contains(range.commonAncestorContainer)) {
      window.alert("The selected text must be inside the record.");
      return;
    }
    const prefix = range.cloneRange();
    prefix.selectNodeContents(documentText);
    prefix.setEnd(range.startContainer, range.startOffset);
    const start = prefix.toString().length;
    const selected = range.toString();
    const end = start + selected.length;
    if (selected.length > 2000) {
      window.alert("Select a smaller, minimum-necessary span (2,000 characters or fewer).");
      return;
    }
    if (redactions.some(item => start < item.end && end > item.start)) {
      window.alert("That span overlaps an existing candidate redaction.");
      return;
    }
    const reason = window.prompt("Reason / authority for this candidate redaction:", "Minimum necessary redaction pending authority validation");
    if (!reason) return;
    redactions.push({ start, end, reason: reason.slice(0, 300), excerpt: selected.replace(/\s+/g, " ").slice(0, 90) });
    redactions.sort((a, b) => a.start - b.start);
    selection.removeAllRanges();
    render();
  });

  render();
})();
