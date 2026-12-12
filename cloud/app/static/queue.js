"use strict";

(() => {
  document.querySelectorAll('.table-wrap[tabindex="0"]').forEach(region => {
    region.addEventListener("focus", () => window.requestAnimationFrame(() => {
      // Browsers can align an oversized focused region at the top of the
      // viewport, behind the sticky header. Keep its column headings visible.
      const headerBottom = document.querySelector(".site-header")?.getBoundingClientRect().bottom || 0;
      const top = region.getBoundingClientRect().top;
      if (top < headerBottom + 8) window.scrollBy({ top: top - headerBottom - 16, behavior: "auto" });
    }));
  });
  const table = document.querySelector("#review-queue table");
  const body = table?.tBodies[0];
  const buttons = [...(table?.querySelectorAll("[data-sort]") || [])];
  if (!body || !buttons.length) return;
  let activeKey = "deadline";
  let direction = "asc";
  const markingRanks = { UNCLASSIFIED: 0, CUI: 1, CONFIDENTIAL: 2, SECRET: 3, "TOP SECRET": 4, "TS/SCI": 5 };

  function sortRows() {
    const rows = [...body.querySelectorAll("tr[data-record]")];
    rows.sort((left, right) => {
      const leftValue = activeKey === "marking" ? markingRanks[(left.dataset.marking || "").toUpperCase()] ?? 99 : left.dataset[activeKey] || "";
      const rightValue = activeKey === "marking" ? markingRanks[(right.dataset.marking || "").toUpperCase()] ?? 99 : right.dataset[activeKey] || "";
      const comparison = String(leftValue).localeCompare(
        String(rightValue),
        undefined,
        { numeric: true, sensitivity: "base" },
      );
      const tie = activeKey === "deadline" && comparison === 0
        ? (left.dataset.date || "9999-12-31").localeCompare(right.dataset.date || "9999-12-31")
          || ((left.dataset.id || "") === (right.dataset.id || "") ? 0
            : (left.dataset.id || "") < (right.dataset.id || "") ? -1 : 1)
        : 0;
      return direction === "asc" ? comparison || tie : -(comparison || tie);
    });
    rows.forEach(row => body.appendChild(row));
    buttons.forEach(button => {
      const selected = button.dataset.sort === activeKey;
      button.closest("th").setAttribute("aria-sort", selected ? (direction === "asc" ? "ascending" : "descending") : "none");
      button.querySelector("span").textContent = selected ? (direction === "asc" ? "↑" : "↓") : "↕";
    });
  }

  buttons.forEach(button => button.addEventListener("click", () => {
    if (activeKey === button.dataset.sort) direction = direction === "asc" ? "desc" : "asc";
    else {
      activeKey = button.dataset.sort;
      direction = "asc";
    }
    sortRows();
  }));

  sortRows();
})();
