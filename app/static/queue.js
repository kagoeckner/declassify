"use strict";

(() => {
  const body = document.querySelector("tbody");
  const buttons = [...document.querySelectorAll("[data-sort]")];
  if (!body || !buttons.length) return;
  let activeKey = "date";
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
      return direction === "asc" ? comparison : -comparison;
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
