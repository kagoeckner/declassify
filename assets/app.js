const DATA_URL = "data/cases.json?v=20260809-3";
const STORAGE_KEY = "declassify.publicDemo.v1";
const DAILY_QUOTA = 100;

const projectMaterials = {
  "ethics-paper": {
    eyebrow: "AI 504 final project",
    title: "Final ethics paper",
    description: "The final paper argues that an advisory LLM can ethically support declassification review when analysts retain control, explain their disposition recommendations and individual redactions, and leave a reviewable audit trail.",
    filename: "assets/publications/declassify-ethics-paper.pdf",
    detail: "10-page PDF",
    openLabel: "Open final paper PDF",
    ready: true,
  },
  "technical-presentation": {
    eyebrow: "AI 504 final project",
    title: "Final technical presentation",
    description: "The final presentation explains the public-interest case, the analyst workflow, the role and limits of the demonstration LLM, and the safeguards proposed for any production system.",
    filename: "assets/publications/declassify-technical-presentation.pdf",
    detail: "15-slide PDF",
    openLabel: "Open final presentation PDF",
    ready: true,
  },
};

const app = document.querySelector("#app");
const toast = document.querySelector("#toast");
let dataset = null;
let state = loadState();
const redactionDrafts = new Map();

const assessmentOptions = [
  ["declassify_without_redactions", "Declassify without redactions", "No blocking classification or passage-level release condition is apparent."],
  ["declassify_with_redactions", "Declassify with redactions", "Segregable passages should be blacked out before the candidate advances."],
  ["retain_classification", "Retain classification", "Current national-security harm supports continued classification pending reviewer concurrence."],
  ["specialist", "Specialist review required", "A marking or subject falls outside ordinary review."],
  ["uncertain", "Insufficient information", "Additional context is needed before taking action."],
];

function loadState() {
  try {
    const parsed = JSON.parse(localStorage.getItem(STORAGE_KEY));
    return parsed && typeof parsed === "object" ? parsed : { cases: {} };
  } catch (_) {
    return { cases: {} };
  }
}

function saveState() {
  localStorage.setItem(STORAGE_KEY, JSON.stringify(state));
}

function caseState(id) {
  state.cases ||= {};
  state.cases[id] ||= { assessment: null, draftDisposition: null, recommendationRevealed: false, redactionPromptSeen: false, decision: null, supervisor: null, audit: [] };
  return state.cases[id];
}

function escapeHtml(value) {
  return String(value ?? "").replace(/[&<>'"]/g, (character) => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", "'": "&#39;", '"': "&quot;",
  })[character]);
}

function humanize(value) {
  return String(value || "Unknown").replaceAll("_", " ").toLowerCase()
    .replace(/\b\w/g, (character) => character.toUpperCase());
}

function statusLabel(value) {
  return value === "awaiting_equity_review" ? "Awaiting external agency" : humanize(value);
}

function formatDate(value) {
  if (!value) return "—";
  const options = { dateStyle: "medium", timeStyle: value.includes("T") ? "short" : undefined };
  if (!value.includes("T")) options.timeZone = "UTC";
  return new Intl.DateTimeFormat(undefined, options)
    .format(new Date(value));
}

function classificationRank(value) {
  return ({ UNCLASSIFIED: 0, CUI: 1, CONFIDENTIAL: 2, SECRET: 3, "TOP SECRET": 4, "TS/SCI": 5 })[String(value).toUpperCase()] ?? 99;
}

function safeSourceUrl(value) {
  if (/^assets\/guidance\/[A-Za-z0-9._-]+$/.test(String(value))) return String(value);
  try {
    const url = new URL(value);
    return url.protocol === "https:" ? url.href : "#";
  } catch (_) {
    return "#";
  }
}

function notify(message) {
  toast.textContent = message;
  toast.classList.add("show");
  window.setTimeout(() => toast.classList.remove("show"), 2600);
}

async function sha256(value) {
  if (globalThis.crypto?.subtle) {
    const digest = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(value));
    return [...new Uint8Array(digest)].map((byte) => byte.toString(16).padStart(2, "0")).join("");
  }
  return fallbackSha256(value);
}

function fallbackSha256(value) {
  const constants = [0x428a2f98,0x71374491,0xb5c0fbcf,0xe9b5dba5,0x3956c25b,0x59f111f1,0x923f82a4,0xab1c5ed5,0xd807aa98,0x12835b01,0x243185be,0x550c7dc3,0x72be5d74,0x80deb1fe,0x9bdc06a7,0xc19bf174,0xe49b69c1,0xefbe4786,0x0fc19dc6,0x240ca1cc,0x2de92c6f,0x4a7484aa,0x5cb0a9dc,0x76f988da,0x983e5152,0xa831c66d,0xb00327c8,0xbf597fc7,0xc6e00bf3,0xd5a79147,0x06ca6351,0x14292967,0x27b70a85,0x2e1b2138,0x4d2c6dfc,0x53380d13,0x650a7354,0x766a0abb,0x81c2c92e,0x92722c85,0xa2bfe8a1,0xa81a664b,0xc24b8b70,0xc76c51a3,0xd192e819,0xd6990624,0xf40e3585,0x106aa070,0x19a4c116,0x1e376c08,0x2748774c,0x34b0bcb5,0x391c0cb3,0x4ed8aa4a,0x5b9cca4f,0x682e6ff3,0x748f82ee,0x78a5636f,0x84c87814,0x8cc70208,0x90befffa,0xa4506ceb,0xbef9a3f7,0xc67178f2];
  const bytes = new TextEncoder().encode(value);
  const paddedLength = Math.ceil((bytes.length + 9) / 64) * 64;
  const data = new Uint8Array(paddedLength);
  data.set(bytes);
  data[bytes.length] = 0x80;
  const view = new DataView(data.buffer);
  const bitLength = bytes.length * 8;
  view.setUint32(paddedLength - 8, Math.floor(bitLength / 0x100000000));
  view.setUint32(paddedLength - 4, bitLength >>> 0);
  const state = new Uint32Array([0x6a09e667,0xbb67ae85,0x3c6ef372,0xa54ff53a,0x510e527f,0x9b05688c,0x1f83d9ab,0x5be0cd19]);
  const words = new Uint32Array(64);
  const rotate = (word, count) => (word >>> count) | (word << (32 - count));
  for (let offset = 0; offset < paddedLength; offset += 64) {
    for (let i = 0; i < 16; i += 1) words[i] = view.getUint32(offset + i * 4);
    for (let i = 16; i < 64; i += 1) {
      const s0 = rotate(words[i - 15], 7) ^ rotate(words[i - 15], 18) ^ (words[i - 15] >>> 3);
      const s1 = rotate(words[i - 2], 17) ^ rotate(words[i - 2], 19) ^ (words[i - 2] >>> 10);
      words[i] = (words[i - 16] + s0 + words[i - 7] + s1) >>> 0;
    }
    let [a,b,c,d,e,f,g,h] = state;
    for (let i = 0; i < 64; i += 1) {
      const sigma1 = rotate(e, 6) ^ rotate(e, 11) ^ rotate(e, 25);
      const choose = (e & f) ^ (~e & g);
      const first = (h + sigma1 + choose + constants[i] + words[i]) >>> 0;
      const sigma0 = rotate(a, 2) ^ rotate(a, 13) ^ rotate(a, 22);
      const majority = (a & b) ^ (a & c) ^ (b & c);
      const second = (sigma0 + majority) >>> 0;
      h = g; g = f; f = e; e = (d + first) >>> 0; d = c; c = b; b = a; a = (first + second) >>> 0;
    }
    [a,b,c,d,e,f,g,h].forEach((word, index) => { state[index] = (state[index] + word) >>> 0; });
  }
  return [...state].map((word) => word.toString(16).padStart(8, "0")).join("");
}

async function normalizeAuditHashes(local) {
  let previous = "GENESIS";
  let changed = false;
  for (const entry of local.audit) {
    const canonical = { sequence: entry.sequence, timestamp: entry.timestamp, event: entry.event, details: entry.details, previous_hash: previous };
    const hash = await sha256(JSON.stringify(canonical));
    if (entry.previous_hash !== previous || entry.hash !== hash) changed = true;
    Object.assign(entry, canonical, { hash });
    previous = hash;
  }
  if (changed) saveState();
}

async function appendAudit(caseId, event, details) {
  const local = caseState(caseId);
  const previous = local.audit.at(-1)?.hash || "GENESIS";
  const entry = {
    sequence: local.audit.length + 1,
    timestamp: new Date().toISOString(),
    event,
    details,
    previous_hash: previous,
  };
  entry.hash = await sha256(JSON.stringify(entry));
  local.audit.push(entry);
  saveState();
}

async function ensureCaseOpened(caseId) {
  const local = caseState(caseId);
  if (!local.audit.length) {
    await appendAudit(caseId, "PUBLIC_CASE_OPENED", "Synthetic case opened for review.");
  }
  await normalizeAuditHashes(local);
}

function routeForAssessment(disposition, caseItem) {
  if (disposition === "specialist") return { status: "awaiting_specialist", label: "Specialist review" };
  return { status: "awaiting_reviewer", label: "internal DoD reviewer adjudication" };
}

function availableAssessmentOptions() {
  return assessmentOptions;
}

function queueOrder() {
  return [...(dataset?.cases || [])].sort((left, right) =>
    String(left.document_date).localeCompare(String(right.document_date)) || left.id.localeCompare(right.id)
  );
}

function adjacentCase(caseId, direction) {
  const ordered = queueOrder();
  const index = ordered.findIndex((item) => item.id === caseId);
  return index < 0 ? null : ordered[index + direction] || null;
}

function statusFor(local, caseItem) {
  if (local.downstream?.length) return local.downstream.at(-1).status;
  if (local.supervisor) return "completed";
  if (local.decision) return "reviewer_action_recorded";
  if (local.assessment) return routeForAssessment(local.assessment.disposition, caseItem).status;
  return "new";
}

function isToday(value) {
  if (!value) return false;
  return new Date(value).toDateString() === new Date().toDateString();
}

function quotaProgress() {
  const cleared = dataset ? dataset.cases.filter((item) => isToday(caseState(item.id).assessment?.timestamp)).length : 0;
  return { cleared, target: DAILY_QUOTA, remaining: Math.max(0, DAILY_QUOTA - cleared) };
}

function activeNav(name) {
  document.querySelectorAll("[data-nav]").forEach((link) => {
    link.classList.toggle("active", link.dataset.nav === name);
  });
}

function metric(label, value, note, accent = false) {
  return `<div class="metric ${accent ? "accent" : ""}"><span>${escapeHtml(label)}</span><strong>${escapeHtml(value)}</strong><small>${escapeHtml(note)}</small></div>`;
}

function renderProjectHome() {
  activeNav("project");
  app.innerHTML = `
    <header class="project-hero">
      <p class="eyebrow">AI 504 Ethics in Artificial Intelligence · Final project</p>
      <h1>Accountable AI for declassification review</h1>
      <p>declassify is a course demonstration of a human-led records-review workspace. It helps analysts examine synthetic records and prepare disposition recommendations; it does not declassify records or authorize public release.</p>
      <div class="project-actions" aria-label="Final project materials">
        <a class="button primary" href="#/ethics-paper">Read the final ethics paper</a>
        <a class="button secondary" href="#/technical-presentation">View the final presentation</a>
        <a class="button secondary" href="#/queue">Explore the demonstration</a>
      </div>
    </header>
    <section aria-labelledby="materials-title">
      <div class="section-heading"><p class="eyebrow">Submission materials</p><h2 id="materials-title">Everything needed to review the project</h2></div>
      <div class="content-grid project-material-grid">
        <article class="panel content-card project-material-card">
          <span class="publication-status ready">Final · PDF</span>
          <h2>Ethics paper</h2>
          <p>A concise ethical argument for accountable LLM assistance, human control, documented justification, auditability, and transparency without conflating declassification with public release.</p>
          <a class="card-link" href="#/ethics-paper">Read the 10-page paper →</a>
        </article>
        <article class="panel content-card project-material-card">
          <span class="publication-status ready">Final · PDF</span>
          <h2>Technical presentation</h2>
          <p>A visual overview of the public-interest problem, the user workflow, the demonstration LLM, candidate production models, and ethical safeguards.</p>
          <a class="card-link" href="#/technical-presentation">View the 15-slide presentation →</a>
        </article>
        <article class="panel content-card project-material-card">
          <span class="publication-status demo">Interactive · Synthetic</span>
          <h2>System demonstration</h2>
          <p>Review synthetic records, make and justify a disposition recommendation, inspect advisory output on demand, add reasoned redactions, and view the audit history.</p>
          <a class="card-link" href="#/queue">Open the review workspace →</a>
        </article>
      </div>
    </section>
    <aside class="project-boundary" aria-label="Demonstration boundary">
      <strong>Course-demonstration boundary.</strong> DoD is the case study. All demonstration records and added guidance are synthetic and intended only for this course project. AI advice is not a declassification determination, and declassification is not the same as authorization for public release.
    </aside>`;
}

function renderQueue() {
  activeNav("queue");
  const counts = { new: 0, awaiting_reviewer: 0, awaiting_specialist: 0, awaiting_equity_review: 0, reviewer_action_recorded: 0, completed: 0 };
  dataset.cases.forEach((item) => {
    const status = statusFor(caseState(item.id), item);
    counts[status] = (counts[status] || 0) + 1;
  });
  const touched = dataset.cases.length - counts.new;
  const unreviewed = dataset.cases.filter((item) => !caseState(item.id).assessment).length;
  const quota = quotaProgress();
  const dispositionCounts = {
    declassify_without_redactions: 0,
    declassify_with_redactions: 0,
    retain_classification: 0,
    specialist: 0,
    human_review: 0,
  };
  dataset.cases.forEach((item) => {
    const disposition = caseState(item.id).assessment?.disposition;
    if (disposition && Object.hasOwn(dispositionCounts, disposition)) dispositionCounts[disposition] += 1;
  });
  app.innerHTML = `
    <section class="metric-grid queue-summary" aria-label="Queue summary">
      ${metric("Daily quota", `${quota.cleared} / ${quota.target}`, `${quota.remaining} remaining today`, true)}
      ${metric("Reviews started", touched, "Current session")}
      ${metric("Submitted", quota.cleared, "Analyst dispositions today")}
    </section>
    <section class="panel disposition-dashboard" aria-labelledby="disposition-dashboard-title">
      <div class="dashboard-heading"><div><p class="eyebrow">Queue progress</p><h2 id="disposition-dashboard-title">Analyst disposition dashboard</h2></div><span><strong>${unreviewed}</strong> documents to go</span></div>
      <div class="disposition-totals">
        <div><strong>${dispositionCounts.declassify_without_redactions}</strong><span>Declassify without redactions</span></div>
        <div><strong>${dispositionCounts.declassify_with_redactions}</strong><span>Declassify with redactions</span></div>
        <div><strong>${dispositionCounts.retain_classification}</strong><span>Retain classification</span></div>
        <div><strong>${dispositionCounts.specialist}</strong><span>Specialist review</span></div>
        <div><strong>${dispositionCounts.human_review}</strong><span>Insufficient information</span></div>
        <div class="remaining"><strong>${unreviewed}</strong><span>Unreviewed</span></div>
      </div>
    </section>
    <section class="panel">
      <div class="panel-header queue-panel-header"><div><h2>Records available for review</h2><div class="record-counts"><span><strong>${dataset.cases.length}</strong> Total documents</span><span><strong>${unreviewed}</strong> Unreviewed</span></div></div><button class="button danger small" id="reset-all" type="button">Reset demonstration</button></div>
      <div class="filter-bar"><label class="sr-only" for="case-search">Search cases</label><input id="case-search" type="search" placeholder="Search record ID, title, agency, or year"><label class="sr-only" for="status-filter">Filter by status</label><select id="status-filter"><option value="all">All statuses</option><option value="new">New</option><option value="awaiting_reviewer">Awaiting reviewer</option><option value="awaiting_specialist">Awaiting specialist</option><option value="awaiting_equity_review">Awaiting equity review</option><option value="reviewer_action_recorded">Reviewer action recorded</option><option value="completed">Completed</option></select></div>
      <div class="table-wrap"><table><thead><tr><th aria-sort="none"><button class="sort-button" data-sort="record" type="button">Record / title <span aria-hidden="true">↕</span></button></th><th>Summary</th><th aria-sort="none"><button class="sort-button" data-sort="date" type="button">Record date / review due <span aria-hidden="true">↕</span></button></th><th aria-sort="none"><button class="sort-button" data-sort="classification" type="button">Classification <span aria-hidden="true">↕</span></button></th><th aria-sort="none"><button class="sort-button" data-sort="equities" type="button">Equities <span aria-hidden="true">↕</span></button></th><th aria-sort="none"><button class="sort-button" data-sort="status" type="button">Status <span aria-hidden="true">↕</span></button></th></tr></thead><tbody id="case-rows"></tbody></table></div>
    </section>`;

  const rows = document.querySelector("#case-rows");
  const search = document.querySelector("#case-search");
  const filter = document.querySelector("#status-filter");
  let sortKey = "date";
  let sortDirection = "asc";
  const paintRows = () => {
    const query = search.value.trim().toLowerCase();
    const selected = filter.value;
    const visible = dataset.cases.filter((item) => {
      const status = statusFor(caseState(item.id), item);
      const haystack = [item.id, item.title, item.summary, item.originating_agency, item.document_date, item.classification, ...item.equity_agencies].join(" ").toLowerCase();
      return (!query || haystack.includes(query)) && (selected === "all" || status === selected);
    }).sort((left, right) => {
      const values = {
        record: [left.title, right.title],
        date: [left.document_date, right.document_date],
        classification: [classificationRank(left.classification), classificationRank(right.classification)],
        equities: [left.equity_agencies.join(", "), right.equity_agencies.join(", ")],
        status: [statusFor(caseState(left.id), left), statusFor(caseState(right.id), right)],
      }[sortKey];
      const comparison = String(values[0]).localeCompare(String(values[1]), undefined, { numeric: true, sensitivity: "base" });
      return sortDirection === "asc" ? comparison : -comparison;
    });
    rows.innerHTML = visible.length ? visible.map((item) => {
      const status = statusFor(caseState(item.id), item);
      const high = ["REFER", "SPECIALIST_REVIEW"].includes(item.policy.recommendation);
      return `<tr><td><a class="record-link" href="#/case/${encodeURIComponent(item.id)}"><strong><span class="priority-dot ${high ? "high" : ""}"></span>${escapeHtml(item.id)}</strong><small>${escapeHtml(item.title)}</small></a></td><td class="summary-cell">${escapeHtml(item.summary)}</td><td>${escapeHtml(formatDate(item.document_date))}<small>Review due ${escapeHtml(formatDate(item.eligible_on))}</small></td><td><span class="tag">${escapeHtml(item.classification)}</span></td><td>${item.equity_agencies.length ? item.equity_agencies.map((agency) => `<span class="tag">${escapeHtml(agency)}</span>`).join(" ") : "<small>DoD only</small>"}</td><td><span class="status ${status}">${escapeHtml(statusLabel(status))}</span></td></tr>`;
    }).join("") : `<tr><td colspan="6" class="empty-state">No cases match this filter.</td></tr>`;
    document.querySelectorAll("th[aria-sort]").forEach((heading) => {
      const button = heading.querySelector("[data-sort]");
      const active = button?.dataset.sort === sortKey;
      heading.setAttribute("aria-sort", active ? (sortDirection === "asc" ? "ascending" : "descending") : "none");
      if (button) button.querySelector("span").textContent = active ? (sortDirection === "asc" ? "↑" : "↓") : "↕";
    });
  };
  search.addEventListener("input", paintRows);
  filter.addEventListener("change", paintRows);
  document.querySelectorAll("[data-sort]").forEach((button) => button.addEventListener("click", () => {
    const selected = button.dataset.sort;
    if (sortKey === selected) sortDirection = sortDirection === "asc" ? "desc" : "asc";
    else {
      sortKey = selected;
      sortDirection = "asc";
    }
    paintRows();
  }));
  document.querySelector("#reset-all").addEventListener("click", () => {
    if (!confirm("Reset every saved disposition, tracking update, and audit event?")) return;
    localStorage.removeItem(STORAGE_KEY);
    state = { cases: {} };
    redactionDrafts.clear();
    notify("Demonstration reset.");
    renderQueue();
  });
  paintRows();
}

function assessmentLabel(value) {
  return assessmentOptions.find(([key]) => key === value)?.[1] || humanize(value);
}

function renderAssessment(caseItem, local) {
  if (local.assessment) {
    return `<section class="panel assessment-card"><div class="step-label complete"><span>✓</span> Analyst disposition submitted</div><h2>${escapeHtml(assessmentLabel(local.assessment.disposition))}</h2><p>${escapeHtml(local.assessment.rationale)}</p>${local.assessment.redactions?.length ? `<h3>Candidate blackouts passed forward</h3>${renderRedactions(local.assessment.redactions)}` : ""}<small>Submitted ${escapeHtml(formatDate(local.assessment.timestamp))}. The record is locked in the analyst queue while the next authority acts.</small></section>`;
  }
  const drafts = redactionDrafts.get(caseItem.id) || [];
  const redactionMode = local.draftDisposition === "declassify_with_redactions";
  const suggestions = local.recommendationRevealed ? (caseItem.suggested_redactions || []) : [];
  const redactionMarkup = suggestions.length ? suggestions.map((item) => `<div class="suggested-span"><span>“${escapeHtml(item.text)}”</span><small>${escapeHtml(item.reason)} · offsets ${item.start}–${item.end}</small></div>`).join("") : `<small>No passage-level redactions suggested by this fixed screen.</small>`;
  const routingNotice = caseItem.equity_agencies.length ? `<div class="warning-block compact"><strong>External equities tagged for later routing.</strong> The initial disposition goes to an internal DoD reviewer first. After internal DoD adjudication, the record can be routed to ${escapeHtml(caseItem.equity_agencies.join(" and "))}.</div>` : "";
  return `<section class="panel"><div class="step-label"><span>1</span> Analyst disposition</div><h2>Recommend a disposition</h2><p class="lede">Choose what should happen to the record and explain the controlling evidence. After submission, the disposition moves automatically to the appropriate downstream reviewer.</p>${routingNotice}<form class="stacked-form" id="assessment-form"><fieldset class="choice-list"><legend>Recommended disposition</legend>${availableAssessmentOptions().map(([value, label, note]) => `<label class="radio-card"><input type="radio" name="disposition" value="${value}" ${local.draftDisposition === value ? "checked" : ""} required><span><strong>${escapeHtml(label)}</strong><small>${escapeHtml(note)}</small></span></label>`).join("")}</fieldset><div class="blackout-workbench" id="analyst-redaction-tools" ${redactionMode ? "" : "hidden"}><strong>Analyst blackout tool</strong><small>Select text in the document pane, then add it as a candidate blackout. Black bars are a visual proposal only—not a sanitized PDF.</small><button class="button secondary small" id="add-redaction" type="button">Black out selected text</button><div id="redaction-list">${renderRedactions(drafts)}</div><div class="suggested-redactions"><strong>System-suggested blackouts</strong>${redactionMarkup}</div>${suggestions.length ? `<button class="button secondary small" id="use-suggested-redactions" type="button">Add all suggested blackouts</button>` : ""}</div><label>Analyst rationale<textarea name="rationale" rows="5" minlength="20" required placeholder="Explain the controlling facts and reason for this disposition…"></textarea><small>At least 20 characters.</small></label><button class="button primary" type="submit">Submit disposition and load next record</button></form></section>`;
}

function renderRoutingTracker(local, caseItem) {
  if (!local.assessment) return "";
  const route = routeForAssessment(local.assessment.disposition, caseItem);
  const downstream = local.downstream || [];
  const legacyActions = [
    ...(local.decision ? [{ actor: "Reviewer", action: humanize(local.decision.action), status: "reviewer_action_recorded", timestamp: local.decision.timestamp }] : []),
    ...(local.supervisor ? [{ actor: "Supervisor", action: humanize(local.supervisor.outcome), status: "completed", timestamp: local.supervisor.timestamp }] : []),
  ];
  const actions = downstream.length ? downstream : legacyActions;
  const equityStage = caseItem.equity_agencies.length ? `<li><span class="timeline-dot"></span><div><strong>External-equity review after DoD adjudication</strong><p>Pending internal DoD adjudication before routing to ${escapeHtml(caseItem.equity_agencies.join(" and "))}.</p></div></li>` : "";
  return `<section class="panel routing-tracker"><div class="panel-header"><div><p class="eyebrow">Read-only case tracking</p><h2>Disposition review chain</h2></div><span class="status ${escapeHtml(statusFor(local, caseItem))}">${escapeHtml(statusLabel(statusFor(local, caseItem)))}</span></div><ol class="timeline"><li><span class="timeline-dot complete"></span><div><strong>Analyst disposition submitted</strong><p>${escapeHtml(assessmentLabel(local.assessment.disposition))} · ${escapeHtml(formatDate(local.assessment.timestamp))}</p></div></li><li><span class="timeline-dot"></span><div><strong>Sent to ${escapeHtml(route.label)}</strong><p>${actions.length ? "The receiving authority has recorded activity below." : "Awaiting action from the receiving authority."}</p></div></li>${equityStage}${actions.map((item) => `<li><span class="timeline-dot complete"></span><div><strong>${escapeHtml(item.actor || "Downstream reviewer")} · ${escapeHtml(item.action || humanize(item.status))}</strong><p>${escapeHtml(item.rationale || "Action recorded in the case history.")} ${item.timestamp ? `· ${escapeHtml(formatDate(item.timestamp))}` : ""}</p></div></li>`).join("")}</ol><div class="warning-block compact"><strong>Tracking only.</strong> The initial-analyst view cannot record, edit, or simulate downstream reviewer or specialist actions.</div></section>`;
}

function renderFindings(policy) {
  return policy.findings.map((finding) => {
    const sources = finding.sources || [];
    return `<article class="finding"><div class="finding-top"><span class="tag">${escapeHtml(finding.rule_id)}</span><span class="tag">Priority ${escapeHtml(finding.priority)}</span></div><h3>${escapeHtml(finding.title)}</h3><p>${escapeHtml(finding.explanation)}</p>${finding.evidence?.length ? `<blockquote>${finding.evidence.map(escapeHtml).join("<br>")}</blockquote>` : ""}${sources.map((source) => `<a class="citation" href="${escapeHtml(safeSourceUrl(source.uri))}" target="_blank" rel="noopener noreferrer">${escapeHtml(source.title)} · ${escapeHtml(source.section)} · p. ${escapeHtml(source.page)} ↗</a>`).join("")}</article>`;
  }).join("");
}

function policyCard(caseItem) {
  const policy = caseItem.policy;
  return `<section class="panel"><div class="step-label complete"><span>✓</span> Step 2 · Deterministic policy screen</div><div class="recommendation-title"><div><span>System disposition</span><h2>${escapeHtml(humanize(policy.recommendation))}</h2></div><span class="score">${escapeHtml(humanize(policy.screening_confidence))} screening confidence</span></div><p>${escapeHtml(policy.rationale)}</p><div class="warning-block"><strong>Advisory output only.</strong> This is a fixed classroom policy snapshot evaluated as of ${escapeHtml(policy.evaluated_as_of)}. It is not current authority and cannot release a record.</div><div class="finding-list">${renderFindings(policy)}</div></section>`;
}

function renderDocumentWithBlackouts(text, redactions) {
  const ordered = [...redactions].sort((left, right) => left.start - right.start);
  let cursor = 0;
  let html = "";
  ordered.forEach((item, index) => {
    if (item.start < cursor || item.end > text.length) return;
    html += escapeHtml(text.slice(cursor, item.start));
    html += `<mark class="candidate-blackout" title="Candidate blackout ${index + 1}: ${escapeHtml(item.reason)}" aria-label="Candidate blackout ${index + 1}">${escapeHtml(text.slice(item.start, item.end))}</mark>`;
    cursor = item.end;
  });
  return html + escapeHtml(text.slice(cursor));
}

function dispositionScores(caseItem) {
  const primary = caseItem.policy.candidate_disposition || caseItem.policy.recommendation;
  const hasRedactions = (caseItem.suggested_redactions || []).length > 0;
  const equities = caseItem.equity_agencies || [];
  const unresolved = (caseItem.policy.unresolved_questions || []).length;
  const scores = [
    { key: "CANDIDATE_FULL_RELEASE", label: "Declassify without redactions", score: 18, rationale: "No specialist, referral, or passage-level redaction trigger was identified by the fixed screen." },
    { key: "CANDIDATE_RELEASE_WITH_REDACTIONS", label: "Declassify with redactions", score: hasRedactions ? 78 : 20, rationale: hasRedactions ? `${caseItem.suggested_redactions.length} segregable synthetic privacy spans were detected.` : "No passage-level redaction pattern was detected by the fixed screen." },
    { key: "CONTINUE_CLASSIFICATION", label: "Retain classification", score: caseItem.retention_recommended ? 94 : 12, rationale: caseItem.retention_recommended ? caseItem.retention_rationale : "No specific current national-security harm was identified by the fixed screen." },
    { key: "SPECIALIST_REVIEW", label: "Specialist review required", score: 8, rationale: "No specialist-control gate was identified unless the primary rule result states otherwise." },
    { key: "HUMAN_REVIEW_REQUIRED", label: "Insufficient information", score: unresolved ? 76 : 24, rationale: unresolved ? `${unresolved} unresolved question${unresolved === 1 ? " remains" : "s remain"}.` : "Human authorization remains mandatory even when metadata is complete." },
  ];
  const winningKey = caseItem.retention_recommended ? "CONTINUE_CLASSIFICATION"
    : caseItem.policy.recommendation === "REFER"
    ? (hasRedactions ? "CANDIDATE_RELEASE_WITH_REDACTIONS" : "CANDIDATE_FULL_RELEASE")
    : primary === "CANDIDATE_RELEASE_WITH_REDACTIONS" ? primary
    : ["REVIEW_FOR_DECLASSIFICATION", "NO_DECLASSIFICATION_REQUIRED"].includes(caseItem.policy.recommendation) ? primary
    : caseItem.policy.recommendation;
  scores.forEach((item) => {
    if (item.key === winningKey) item.score = Math.max(item.score, 94);
  });
  if (caseItem.policy.recommendation === "SPECIALIST_REVIEW") {
    scores.find((item) => item.key === "SPECIALIST_REVIEW").rationale = "A special-control marking triggered a stop-and-route rule outside ordinary review authority.";
  }
  if (caseItem.policy.recommendation === "REFER") {
    const internal = scores.find((item) => item.key === winningKey);
    if (internal) internal.rationale += ` The tagged ${equities.join(" and ")} ${equities.length === 1 ? "equity will" : "equities will"} be routed after internal DoD adjudication.`;
  }
  const total = scores.reduce((sum, item) => sum + item.score, 0);
  const exact = scores.map((item) => (item.score * 100) / total);
  const normalized = exact.map(Math.floor);
  let remaining = 100 - normalized.reduce((sum, score) => sum + score, 0);
  const remainderOrder = scores.map((_, index) => index).sort((left, right) => {
    const difference = (exact[right] - normalized[right]) - (exact[left] - normalized[left]);
    return difference || left - right;
  });
  remainderOrder.slice(0, remaining).forEach((index) => { normalized[index] += 1; });
  scores.forEach((item, index) => { item.score = normalized[index]; });
  return scores;
}

function securityReview(caseItem) {
  const text = caseItem.text || "";
  const catalog = [
    ["Security vulnerabilities", /vulnerab|failure point|entry.control|access control|warning time/i, "Could help an adversary bypass protection or disrupt an installation."],
    ["Weapons and detection capabilities", /weapon|warhead|missile|munition|stockpile|detection threshold|failure mode|effective envelope/i, "Could reveal capability limits, shortages, or ways to avoid detection."],
    ["Military operations and readiness", /troop movement|force posture|readiness|deployment|operating pattern|order of battle/i, "Could expose how forces move, prepare, or respond."],
    ["Intelligence sources and methods", /human source|liaison method|source relationship|sigint|collection method|identifying pattern/i, "Could identify a source or show how intelligence is collected."],
    ["Protected communications", /authentication|encryption|communications security|compromise indicator|fallback mode/i, "Could help an adversary disrupt or imitate protected communications."],
    ["Command and continuity systems", /command site|command network|continuity|recovery sequence|shared dependency/i, "Could expose how command functions can be interrupted."],
  ];
  const concerns = catalog.filter(([, pattern]) => pattern.test(text)).slice(0, 3)
    .map(([label, , impact]) => ({ label, impact }));
  if (caseItem.retention_recommended) {
    return {
      headline: "This record may reveal information that is still in use",
      explanation: caseItem.retention_rationale || "The record appears to describe a capability, vulnerability, source, or method that may still be current.",
      action: "Confirm that the sensitive information is still current. If it is, identify the specific harm that release could cause. If it is no longer current, explain why continued classification is unnecessary.",
      concerns,
    };
  }
  if (caseItem.policy.recommendation === "SPECIALIST_REVIEW") {
    return {
      headline: "This record needs a specialist before an ordinary disposition",
      explanation: "A special control marking was found. Pause the normal review and send the record to the appropriate specialist.",
      action: "Confirm the marking and route the record through the required specialist channel.",
      concerns,
    };
  }
  const checked = concerns.map((item) => item.label.toLowerCase()).join(", ");
  return {
    headline: "No specific current national security harm was identified",
    explanation: checked
      ? `The record discusses ${checked}, but the screen did not find a specific indication that those details remain operationally sensitive today.`
      : "The screen did not find details about a current vulnerability, active intelligence source, protected communications method, weapons limitation, or ongoing operation.",
    action: "Confirm that the record does not describe a capability, vulnerability, source, method, or operation that is still in use before submitting your disposition.",
    concerns,
  };
}

function renderGuidanceReasoning(caseItem) {
  const review = securityReview(caseItem);
  const source = caseItem.policy.findings.flatMap((finding) => finding.sources || [])[0];
  const concernStep = review.concerns.length
    ? `<article class="reasoning-step"><span>2</span><div><h3>Potentially sensitive subjects found</h3><ul>${review.concerns.map((concern) => `<li><strong>${escapeHtml(concern.label)}:</strong> ${escapeHtml(concern.impact)}</li>`).join("")}</ul></div></article>`
    : "";
  const guidance = source
    ? `<a href="${escapeHtml(safeSourceUrl(source.uri))}" target="_blank" rel="noopener noreferrer">Relevant DoD guidance ↗</a>`
    : "";
  return `<div class="logic-path detailed-reasoning"><strong>Why the system suggests this</strong><article class="reasoning-step"><span>1</span><div><h3>${escapeHtml(review.headline)}</h3><p>${escapeHtml(review.explanation)}</p></div></article>${concernStep}<article class="reasoning-step"><span>${review.concerns.length ? 3 : 2}</span><div><h3>What the analyst should verify</h3><p>${escapeHtml(review.action)}</p>${guidance}</div></article></div>`;
}

function suggestedDecisionCard(caseItem, local) {
  const recommendationVisible = Boolean(local.assessment || local.recommendationRevealed);
  if (!recommendationVisible) {
    return `<section class="panel decision-summary locked"><p class="eyebrow">Disposition support available</p><h2>Suggested disposition and confidence are hidden</h2><p>For the strongest independent baseline, record your disposition first. For demonstration purposes, you may reveal the advisory result now; that early reveal will be recorded in the audit trail.</p><button class="button primary" id="reveal-recommendation" type="button">Show suggested disposition and confidence</button></section>`;
  }
  const scores = dispositionScores(caseItem);
  const suggestion = scores.reduce((best, item) => item.score > best.score ? item : best, scores[0]);
  return `<section class="panel decision-summary"><p class="eyebrow">Suggested disposition</p><div class="recommendation-title"><h2>${escapeHtml(suggestion.label)}</h2><span class="score">${suggestion.score}% confidence</span></div><p>${escapeHtml(suggestion.rationale)}</p>${renderGuidanceReasoning(caseItem)}<details class="score-matrix" open><summary>Confidence by available disposition</summary>${scores.map((item) => `<div class="score-row"><div><strong>${escapeHtml(item.label)}</strong><small>${escapeHtml(item.rationale)}</small></div><div class="score-value"><span>${item.score}%</span><i style="--score:${item.score}%"></i></div></div>`).join("")}<p class="score-disclaimer">These normalized heuristic confidence scores total 100%. They are not calibrated probabilities, and the prototype uses deterministic rules rather than a generative AI model.</p></details></section>`;
}

function renderRedactions(drafts) {
  if (!drafts.length) return `<div class="redaction-list"><small>No candidate blackouts captured. Select text in the document and choose “Black out selected text.”</small></div>`;
  return `<div class="redaction-list">${drafts.map((item, index) => `<div class="redaction-item"><span><strong>${escapeHtml(item.reason)}</strong><br>“${escapeHtml(item.text.length > 110 ? `${item.text.slice(0, 110)}…` : item.text)}” · offsets ${item.start}–${item.end}</span><button type="button" data-remove-redaction="${index}" aria-label="Remove redaction ${index + 1}">Remove</button></div>`).join("")}</div>`;
}

function renderAudit(local, caseItem) {
  return `<section class="panel audit-preview"><div class="panel-header"><h2>Audit trail</h2><span class="tag">${escapeHtml(caseItem.id)}</span></div><ol class="timeline">${local.audit.map((entry) => `<li><span class="timeline-dot" aria-hidden="true"></span><div><strong>${escapeHtml(humanize(entry.event))}</strong><p>${escapeHtml(entry.details)}</p><code>${escapeHtml(entry.hash.slice(0, 14))}…</code></div></li>`).join("")}</ol></section>`;
}

async function submitAssessment(event, caseItem) {
  event.preventDefault();
  const data = new FormData(event.currentTarget);
  const rationale = String(data.get("rationale") || "").trim();
  if (rationale.length < 20) return notify("Please provide at least 20 characters of rationale.");
  const disposition = String(data.get("disposition") || "");
  const redactions = redactionDrafts.get(caseItem.id) || [];
  if (!disposition) return notify("Select an initial disposition.");
  if (disposition === "declassify_with_redactions" && !redactions.length) return notify("Capture at least one candidate blackout for this disposition.");
  const local = caseState(caseItem.id);
  local.assessment = { disposition, rationale, redactions: structuredClone(redactions), timestamp: new Date().toISOString() };
  const route = routeForAssessment(disposition, caseItem);
  await appendAudit(caseItem.id, "ANALYST_DISPOSITION_SUBMITTED", `Disposition: ${assessmentLabel(disposition)}; candidate redactions: ${redactions.length}.`);
  await appendAudit(caseItem.id, "CASE_ROUTED", `Routed to ${route.label}; status: ${humanize(route.status)}.`);
  redactionDrafts.delete(caseItem.id);
  const queue = queueOrder();
  const currentIndex = queue.findIndex((item) => item.id === caseItem.id);
  const ordered = [...queue.slice(currentIndex + 1), ...queue.slice(0, currentIndex)];
  const nextCase = ordered.find((item) => !caseState(item.id).assessment);
  if (nextCase) {
    notify(`Disposition sent to ${route.label}. Loading the next record…`);
    location.hash = `#/case/${encodeURIComponent(nextCase.id)}`;
  } else {
    notify(`Disposition sent to ${route.label}. Your queue is complete.`);
    await renderCase(caseItem.id);
  }
}

function addSelectedRedaction(caseItem) {
  const container = document.querySelector("#document-text");
  const selection = window.getSelection();
  if (!container || !selection || selection.rangeCount === 0 || selection.isCollapsed) return notify("Select a passage in the document first.");
  const range = selection.getRangeAt(0);
  if (!container.contains(range.commonAncestorContainer)) return notify("Select text inside the document pane.");
  const prefix = range.cloneRange();
  prefix.selectNodeContents(container);
  prefix.setEnd(range.startContainer, range.startOffset);
  const text = range.toString();
  const start = prefix.toString().length;
  if (!text.trim()) return notify("Select a non-empty passage.");
  if (text.length > 2000) return notify("Select a smaller passage of 2,000 characters or fewer.");
  const end = start + text.length;
  const drafts = redactionDrafts.get(caseItem.id) || [];
  if (drafts.some((item) => start < item.end && end > item.start)) return notify("That passage overlaps an existing candidate blackout.");
  const reason = prompt("Short reason for this candidate blackout:", "Synthetic personal information");
  if (!reason?.trim()) return;
  drafts.push({ start, end, text, reason: reason.trim() });
  redactionDrafts.set(caseItem.id, drafts);
  selection.removeAllRanges();
  notify("Candidate redaction added.");
  renderCase(caseItem.id);
}

function bindRedactionRemoval(caseItem) {
  document.querySelectorAll("[data-remove-redaction]").forEach((button) => button.addEventListener("click", () => {
    const drafts = redactionDrafts.get(caseItem.id) || [];
    drafts.splice(Number(button.dataset.removeRedaction), 1);
    redactionDrafts.set(caseItem.id, drafts);
    renderCase(caseItem.id);
  }));
}

async function renderCase(id) {
  const caseItem = dataset.cases.find((item) => item.id === id);
  if (!caseItem) return renderNotFound();
  await ensureCaseOpened(id);
  const local = caseState(id);
  const recommendationVisible = Boolean(local.assessment || local.recommendationRevealed);
  const displayedBlackouts = redactionDrafts.get(id) || local.assessment?.redactions || [];
  const previousCase = adjacentCase(id, -1);
  const nextCase = adjacentCase(id, 1);
  activeNav("queue");
  app.innerHTML = `
    <div class="review-heading page-heading"><div><a class="back-link" href="#/queue">← Review queue</a><p class="eyebrow">Synthetic record review</p><h1>${escapeHtml(caseItem.title)}</h1><p>${escapeHtml(caseItem.summary)}</p><small class="keyboard-hint">Use ← and → to move through the queue when you are not typing.</small></div><div class="document-action-stack"><div class="action-row"><button class="button secondary" id="previous-case" type="button" ${previousCase ? "" : "disabled"} aria-label="Previous document">← Previous</button><button class="button secondary" id="next-case" type="button" ${nextCase ? "" : "disabled"} aria-label="Next document">Next →</button></div><div class="action-row"><a class="button secondary" href="${escapeHtml(caseItem.pdf)}" target="_blank" rel="noopener">Open PDF ↗</a><button class="button danger" id="edit-disposition" type="button" ${local.assessment ? "" : "disabled"} aria-label="Edit submitted disposition">Edit</button></div></div></div>
    <section class="metadata-strip"><div><span>Record ID</span><strong>${escapeHtml(caseItem.id)}</strong></div><div><span>Document date</span><strong>${escapeHtml(formatDate(caseItem.document_date))}</strong></div><div><span>Origin</span><strong>${escapeHtml(caseItem.originating_agency)}</strong></div><div><span>Equities</span><strong>${escapeHtml(caseItem.equity_agencies.join(", ") || "DoD only")}</strong></div><div><span>Status</span><strong>${escapeHtml(statusLabel(statusFor(local, caseItem)))}</strong></div></section>
    <div class="review-layout">
      <section class="panel document-panel"><div class="panel-header"><div><p class="eyebrow">Source record</p><h2>Extracted document text</h2></div><div class="heading-actions"><button class="button secondary small" id="header-add-blackout" type="button" ${!local.assessment && local.draftDisposition === "declassify_with_redactions" ? "" : "hidden"}>Black out selected text</button><span class="tag">SHA-256 ${escapeHtml(caseItem.content_sha256.slice(0, 10))}…</span></div></div><div class="document-notice">Candidate blackouts become available after selecting “Declassify with redactions.” They remain reversible annotations and do not alter the PDF.</div><pre class="document-text" id="document-text">${renderDocumentWithBlackouts(caseItem.text, displayedBlackouts)}</pre></section>
      <div class="decision-panel">${suggestedDecisionCard(caseItem, local)}${renderAssessment(caseItem, local)}${local.assessment ? renderRoutingTracker(local, caseItem) : recommendationVisible ? `<section class="panel warning-block"><strong>Analyst disposition still required.</strong> You may explore the system suggestion and prepare candidate blackouts, but must submit your own disposition before the record is routed.</section>` : ""}</div>
    </div>
    <dialog class="redaction-dialog" id="redaction-dialog" aria-labelledby="redaction-dialog-title"><div class="dialog-header"><p class="eyebrow">Redaction workbench</p><h2 id="redaction-dialog-title">Declassify with redactions</h2></div><p>Select the smallest passage that still requires protection. Then use <strong>Black out selected text</strong> above the document. Each candidate remains reversible and must include a reason.</p><ol><li>Select text in the document pane.</li><li>Choose “Black out selected text.”</li><li>Enter the authority or reason.</li><li>Review or remove the resulting black bar before disposition.</li></ol><div class="warning-block"><strong>Candidate annotation only.</strong> This does not sanitize the source PDF, remove hidden text, or authorize release.</div><div class="dialog-actions"><button class="button secondary" id="close-redaction-dialog" type="button">Close</button><button class="button primary" id="start-redacting" type="button">Start selecting text</button></div></dialog>
    ${renderAudit(local, caseItem)}`;

  document.querySelector("#assessment-form")?.addEventListener("submit", (event) => submitAssessment(event, caseItem));
  document.querySelector("#previous-case")?.addEventListener("click", () => {
    if (previousCase) location.hash = `#/case/${encodeURIComponent(previousCase.id)}`;
  });
  document.querySelector("#next-case")?.addEventListener("click", () => {
    if (nextCase) location.hash = `#/case/${encodeURIComponent(nextCase.id)}`;
  });
  document.querySelector("#add-redaction")?.addEventListener("click", () => addSelectedRedaction(caseItem));
  document.querySelector("#header-add-blackout")?.addEventListener("click", () => addSelectedRedaction(caseItem));
  document.querySelector("#reveal-recommendation")?.addEventListener("click", async () => {
    local.recommendationRevealed = true;
    await appendAudit(caseItem.id, "SUGGESTED_DISPOSITION_REVEALED", "Analyst revealed disposition support before submitting an initial disposition.");
    notify("Suggested disposition and confidence percentages revealed.");
    await renderCase(caseItem.id);
  });
  document.querySelector("#use-suggested-redactions")?.addEventListener("click", async () => {
    const drafts = redactionDrafts.get(caseItem.id) || [];
    const additions = (caseItem.suggested_redactions || []).filter((suggestion) => !drafts.some((item) => suggestion.start < item.end && suggestion.end > item.start));
    redactionDrafts.set(caseItem.id, [...drafts, ...structuredClone(additions)].sort((left, right) => left.start - right.start));
    await appendAudit(caseItem.id, "SUGGESTED_REDACTIONS_ADDED", `${additions.length} non-overlapping suggested spans copied into the reviewer draft.`);
    notify(`${additions.length} suggested blackout${additions.length === 1 ? "" : "s"} added.`);
    await renderCase(caseItem.id);
  });
  bindRedactionRemoval(caseItem);
  const redactionDialog = document.querySelector("#redaction-dialog");
  const offerRedactionTool = () => {
    if (local.redactionPromptSeen || !redactionDialog?.showModal) return;
    local.redactionPromptSeen = true;
    saveState();
    redactionDialog.showModal();
  };
  document.querySelectorAll('input[name="disposition"]').forEach((input) => input.addEventListener("change", () => {
    local.draftDisposition = input.value;
    saveState();
    const redactionMode = input.value === "declassify_with_redactions";
    document.querySelector("#analyst-redaction-tools")?.toggleAttribute("hidden", !redactionMode);
    document.querySelector("#header-add-blackout")?.toggleAttribute("hidden", !redactionMode);
    if (redactionMode) offerRedactionTool();
  }));
  document.querySelector("#close-redaction-dialog")?.addEventListener("click", () => redactionDialog.close());
  document.querySelector("#start-redacting")?.addEventListener("click", () => {
    redactionDialog.close();
    document.querySelector("#document-text")?.scrollIntoView({ behavior: "smooth", block: "center" });
    notify("Select a passage, then choose “Black out selected text.”");
  });
  document.querySelector("#edit-disposition").addEventListener("click", async () => {
    if (!local.assessment || !confirm(`Reopen ${caseItem.id} and edit the submitted disposition?`)) return;
    const prior = structuredClone(local.assessment);
    local.assessment = null;
    local.draftDisposition = prior.disposition;
    local.decision = null;
    local.supervisor = null;
    local.recommendationRevealed = true;
    redactionDrafts.set(caseItem.id, structuredClone(prior.redactions || []));
    await appendAudit(caseItem.id, "ANALYST_DISPOSITION_REOPENED", `Prior disposition reopened for editing: ${assessmentLabel(prior.disposition)}.`);
    notify("Disposition reopened for editing.");
    await renderCase(caseItem.id);
  });
}

function renderGuidance() {
  activeNav("guidance");
  const library = dataset.guidance_library || [];
  app.innerHTML = `<section class="source-grid guidance-library">${library.map((source) => `<article class="panel source-card"><p class="eyebrow">${source.synthetic ? "Synthetic demonstration aid" : "DoD publication"}</p><h2><a href="${escapeHtml(safeSourceUrl(source.uri))}" target="_blank" rel="noopener noreferrer">${escapeHtml(source.title)}</a></h2><p>${escapeHtml(source.role)}</p><dl><dt>Effective</dt><dd>${escapeHtml(source.effective_date || "See publication")}</dd></dl></article>`).join("")}</section>`;
}

function renderProjectMaterial(key) {
  const material = projectMaterials[key];
  if (!material) return renderNotFound();
  activeNav(key);
  const body = material.ready
    ? `<div class="publication-actions"><span class="publication-status ready">Final · ${escapeHtml(material.detail)}</span><div><a class="button primary" href="${escapeHtml(material.filename)}" target="_blank" rel="noopener">${escapeHtml(material.openLabel)} ↗</a><a class="button secondary" href="${escapeHtml(material.filename)}" download>Download PDF</a></div></div><section class="panel publication-preview"><iframe class="pdf-preview" src="${escapeHtml(material.filename)}#view=FitH&toolbar=1" title="${escapeHtml(material.title)} PDF preview"></iframe><div class="pdf-preview-fallback">If the preview is unavailable, use the final-PDF controls above.</div></section>`
    : `<section class="panel publication-card"><span class="publication-status">Forthcoming</span><h2>This project artifact is being finalized</h2><p>This stable page can be shared now. When the final PDF is ready, it will be published at:</p><code>${escapeHtml(material.filename)}</code><div class="warning-block"><strong>No broken download link:</strong> the PDF control will be enabled only after the final artifact is added and verified.</div><a class="button secondary" href="#/queue">Return to the review queue</a></section>`;
  app.innerHTML = `<header class="page-heading"><p class="eyebrow">${escapeHtml(material.eyebrow)}</p><h1>${escapeHtml(material.title)}</h1><p>${escapeHtml(material.description)}</p></header>${body}`;
}

function renderNotFound() {
  activeNav("");
  app.innerHTML = `<section class="panel empty-state"><h1>Page not found</h1><p>The requested demonstration route does not exist.</p><a class="button primary" href="#/project">Return to the project home</a></section>`;
}

async function route() {
  const routeValue = location.hash.slice(2) || "project";
  const [section, encodedId] = routeValue.split("/");
  if (section === "project") renderProjectHome();
  else if (section === "queue") renderQueue();
  else if (section === "case" && encodedId) await renderCase(decodeURIComponent(encodedId));
  else if (section === "guidance") renderGuidance();
  else if (section === "ethics-paper") renderProjectMaterial("ethics-paper");
  else if (section === "technical-presentation") renderProjectMaterial("technical-presentation");
  else renderNotFound();
  window.scrollTo({ top: 0, behavior: "instant" });
}

async function start() {
  try {
    const response = await fetch(DATA_URL, { cache: "no-store" });
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    dataset = await response.json();
    document.addEventListener("keydown", (event) => {
      if (!['ArrowLeft', 'ArrowRight'].includes(event.key) || event.altKey || event.ctrlKey || event.metaKey || event.shiftKey) return;
      const target = event.target;
      if (target instanceof HTMLElement && (target.matches("input, textarea, select, button, a") || target.isContentEditable)) return;
      const match = location.hash.match(/^#\/case\/(.+)$/);
      if (!match) return;
      const neighbor = adjacentCase(decodeURIComponent(match[1]), event.key === "ArrowLeft" ? -1 : 1);
      if (!neighbor) return;
      event.preventDefault();
      location.hash = `#/case/${encodeURIComponent(neighbor.id)}`;
    });
    window.addEventListener("hashchange", route);
    if (!location.hash) location.replace("#/project");
    await route();
  } catch (error) {
    app.innerHTML = `<section class="panel empty-state"><h1>Demo data could not be loaded</h1><p>Serve this directory through a local web server or GitHub Pages. Opening <code>index.html</code> directly is unsupported.</p><code>${escapeHtml(error.message)}</code></section>`;
  }
}

start();
