const DATA_URL = "data/public_references.json?v=20261212-code1";

const projectMaterials = {
  "ethics-paper": {
    eyebrow: "AI 504 · Ethics in Artificial Intelligence",
    title: "Final ethics paper",
    description: "The final paper argues that an advisory LLM can ethically support declassification review when analysts retain control, explain their disposition recommendations and individual redactions, and leave a reviewable audit trail.",
    filename: "assets/publications/declassify-ethics-paper.pdf",
    detail: "10-page PDF",
    openLabel: "Open final paper PDF",
    ready: true,
  },
  "technical-presentation": {
    eyebrow: "AI 504 · Ethics in Artificial Intelligence",
    title: "Final technical presentation",
    description: "The final presentation explains the public-interest case, the analyst workflow, the role and limits of the demonstration LLM, and the safeguards proposed for any production system.",
    filename: "assets/publications/declassify-technical-presentation.pdf",
    detail: "15-slide PDF",
    openLabel: "Open final presentation PDF",
    ready: true,
  },
  "cloud-presentation": {
    eyebrow: "CSC 510 · Fundamentals of Cloud Computing",
    title: "Cloud computing presentation",
    description: "A technical walkthrough of the AWS architecture, private model service, persistent storage, access controls, deployment and operating tradeoffs in the second iteration of declassify.",
    filename: "assets/publications/declassify-cloud-computing-presentation.pdf",
    editableFilename: "assets/publications/declassify-cloud-computing-presentation.pptx",
    editableLabel: "Download PowerPoint",
    detail: "16-slide PDF · editable PowerPoint",
    openLabel: "Open cloud presentation PDF",
    ready: true,
  },
  "cloud-paper": {
    eyebrow: "CSC 510 · Fundamentals of Cloud Computing",
    title: "Cloud computing paper",
    description: "An IEEE-style technical paper explaining how declassify combines a web application, persistent owner-scoped work and private model inference on AWS, with measured results, design decisions and practical limits.",
    filename: "assets/publications/declassify-cloud-computing-paper.pdf",
    editableFilename: "assets/publications/declassify-cloud-computing-paper.docx",
    editableLabel: "Download Word document",
    detail: "8-page IEEE-style paper",
    openLabel: "Open cloud paper PDF",
    ready: true,
  },
};

const app = document.querySelector("#app");
let dataset = null;
let routeGeneration = 0;

function escapeHtml(value) {
  return String(value ?? "").replace(/[&<>'"]/g, (character) => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", "'": "&#39;", '"': "&quot;",
  })[character]);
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

function activeNav(name) {
  document.querySelectorAll("[data-nav]").forEach((link) => {
    link.classList.toggle("active", link.dataset.nav === name);
  });
}

function renderProjectHome() {
  activeNav("project");
  app.innerHTML = `
    <header class="project-hero">
      <p class="eyebrow">One project · Two course iterations</p>
      <h1>Accountable AI for declassification review</h1>
      <p>declassify helps an analyst examine example records, check supporting references and prepare a reasoned disposition recommendation. The AWS prototype provides account controls, private AI assistance and persistent review history.</p>
      <div class="project-actions" aria-label="Current application">
        <a class="button primary" href="https://44.200.67.246/login" rel="noreferrer">Try the demo</a>
      </div>
      <div class="project-iterations" aria-label="Project iterations and course materials">
        <section class="project-iteration" aria-labelledby="ethics-iteration-title">
          <p class="eyebrow">First iteration · Summer project</p>
          <h2 id="ethics-iteration-title">Ethics in Artificial Intelligence <span>(AI 504)</span></h2>
          <p>Built for the ethics course, the first iteration brought example records, guidance, advisory suggestions, analyst rationales and a reviewable audit trail into one workflow. It explored how AI support could preserve human judgment.</p>
          <div class="project-actions" aria-label="Ethics project materials">
            <a class="button secondary" href="#/technical-presentation">View the ethics presentation</a>
            <a class="button secondary" href="#/ethics-paper">Read the ethics paper</a>
          </div>
        </section>
        <section class="project-iteration" aria-labelledby="cloud-iteration-title">
          <p class="eyebrow">Second iteration · Current version</p>
          <h2 id="cloud-iteration-title">Fundamentals of Cloud Computing <span>(CSC 510)</span></h2>
          <p>Built for the current cloud computing course, the second iteration moves that workflow to AWS. It adds password-based accounts, server-side access controls, persistent review history and a private vLLM service for checking facts against a selected source.</p>
          <div class="project-actions" aria-label="Cloud computing project materials">
            <a class="button secondary" href="#/cloud-presentation">View the cloud computing presentation</a>
            <a class="button secondary" href="#/cloud-paper">Read the cloud computing paper</a>
            <a class="button secondary" href="#/cloud-demo">Watch the cloud computing demo</a>
          </div>
        </section>
      </div>
    </header>
    <p class="project-history-link"><a href="PROJECT_HISTORY.txt" target="_blank" rel="noopener">Project development history — commits and verified pushes ↗</a></p>`;
}

function renderCloudDemo() {
  activeNav("project");
  app.innerHTML = `<header class="page-heading"><p class="eyebrow">CSC 510 · Fundamentals of Cloud Computing</p><h1>Cloud computing demo</h1><p>A video walkthrough of the current cloud application will be added here.</p></header><section class="panel publication-card"><span class="publication-status">Coming soon</span><h2>Video walkthrough</h2><p>The walkthrough will show the application in use, from sign-in and a model-assisted question to saved work and account controls.</p><a class="button secondary" href="#/project">Return to the project overview</a></section>`;
}

function renderArchivedExercise() {
  activeNav("project");
  app.innerHTML = `<section class="panel empty-state"><p class="eyebrow">Earlier browser exercise</p><h1>Continue in the cloud workspace</h1><p>The earlier browser-only review exercise is archived. Current example documents, account controls and saved work are in the AWS workspace.</p><a class="button primary" href="https://44.200.67.246/login" rel="noreferrer">Open the current workspace</a><p><a href="#/project">Return to the project overview</a></p></section>`;
}

async function renderGuidance(generation) {
  activeNav("guidance");
  if (!dataset) {
    try {
      const response = await fetch(DATA_URL, { cache: "no-store" });
      if (!response.ok) throw new Error("Reference set unavailable");
      dataset = await response.json();
    } catch (_) {
      if (generation !== routeGeneration) return;
      app.innerHTML = `<section class="panel empty-state"><h1>References are temporarily unavailable</h1><p>Try again later or use the guidance catalogue in the signed-in cloud workspace.</p><a class="button primary" href="https://44.200.67.246/guidance" rel="noreferrer">Open workspace guidance</a></section>`;
      return;
    }
  }
  if (generation !== routeGeneration) return;
  const library = dataset.guidance_library || [];
  app.innerHTML = `<header class="page-heading"><p class="eyebrow">Earlier ethics project</p><h1>Public reference set</h1><p>The current workspace has its own versioned guidance catalogue. Public publications and the fictional training aid below have different roles; verify applicability before using a reference.</p></header><section class="source-grid guidance-library">${library.map((source) => `<article class="panel source-card"><p class="eyebrow">${source.synthetic ? "Synthetic demonstration aid" : "DoD publication"}</p><h2><a href="${escapeHtml(safeSourceUrl(source.uri))}" target="_blank" rel="noopener noreferrer">${escapeHtml(source.title)}</a></h2><p>${escapeHtml(source.role)}</p><dl><dt>Effective</dt><dd>${escapeHtml(source.effective_date || "See publication")}</dd></dl></article>`).join("")}</section>`;
}

function renderProjectMaterial(key) {
  const material = projectMaterials[key];
  if (!material) return renderNotFound();
  activeNav(key);
  const body = material.ready
    ? `<div class="publication-actions"><span class="publication-status ready">${escapeHtml(material.detail)}</span><div><a class="button primary" href="${escapeHtml(material.filename)}" target="_blank" rel="noopener">${escapeHtml(material.openLabel)} ↗</a><a class="button secondary" href="${escapeHtml(material.filename)}" download>Download PDF</a>${material.editableFilename ? `<a class="button secondary" href="${escapeHtml(material.editableFilename)}" download>${escapeHtml(material.editableLabel)}</a>` : ""}</div></div><section class="panel publication-preview"><iframe class="pdf-preview" src="${escapeHtml(material.filename)}#view=FitH&toolbar=1" title="${escapeHtml(material.title)} PDF preview"></iframe><div class="pdf-preview-fallback">If the preview is unavailable, use the PDF controls above.</div></section>`
    : `<section class="panel publication-card"><span class="publication-status">Forthcoming</span><h2>This project artifact is being finalized</h2><p>This stable page can be shared now. When the final PDF is ready, it will be published at:</p><code>${escapeHtml(material.filename)}</code><a class="button secondary" href="#/project">Return to the project overview</a></section>`;
  app.innerHTML = `<header class="page-heading"><p class="eyebrow">${escapeHtml(material.eyebrow)}</p><h1>${escapeHtml(material.title)}</h1><p>${escapeHtml(material.description)}</p></header>${body}`;
}

function renderNotFound() {
  activeNav("");
  app.innerHTML = `<section class="panel empty-state"><h1>Page not found</h1><p>The requested demonstration route does not exist.</p><a class="button primary" href="#/project">Return to the project home</a></section>`;
}

async function route() {
  const generation = ++routeGeneration;
  const routeValue = location.hash.slice(2) || "project";
  const section = routeValue.split("/", 1)[0];
  if (section === "project") renderProjectHome();
  else if (section === "queue" || section === "case") renderArchivedExercise();
  else if (section === "guidance") await renderGuidance(generation);
  else if (section === "ethics-paper") renderProjectMaterial("ethics-paper");
  else if (section === "technical-presentation") renderProjectMaterial("technical-presentation");
  else if (section === "cloud-presentation") renderProjectMaterial("cloud-presentation");
  else if (section === "cloud-paper") renderProjectMaterial("cloud-paper");
  else if (section === "cloud-demo") renderCloudDemo();
  else renderNotFound();
  if (generation === routeGeneration) window.scrollTo({ top: 0, behavior: "instant" });
}

async function start() {
  try {
    window.addEventListener("hashchange", route);
    if (!location.hash) location.replace("#/project");
    await route();
  } catch (error) {
    app.innerHTML = `<section class="panel empty-state"><h1>Demo data could not be loaded</h1><p>Serve this directory through a local web server or GitHub Pages. Opening <code>index.html</code> directly is unsupported.</p><code>${escapeHtml(error.message)}</code></section>`;
  }
}

start();
