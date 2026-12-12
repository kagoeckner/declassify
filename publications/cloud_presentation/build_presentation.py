#!/usr/bin/env python3
"""Build the editable cloud deck with python-pptx 1.0.2. No network or app access.

Run from any directory. PDF rendering is deliberately a separate LibreOffice step.
All content is native PowerPoint text, vector shapes and connectors.
"""
from __future__ import annotations

import argparse
import json
from datetime import datetime, timezone
from pathlib import Path

from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_SHAPE, MSO_CONNECTOR
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.util import Inches, Pt

ROOT = Path(__file__).resolve().parents[2]
HERE = Path(__file__).resolve().parent
OUT = ROOT / "assets/publications/declassify-cloud-computing-presentation.pptx"
NAVY, RED, BLUE, GREEN = "0A3255", "B21F2C", "2459A9", "2F7554"
INK, MUTED, WHITE = "172A3A", "5A6C79", "FFFFFF"
LINE, PALE, SAND, ROSE, MINT = "D7DADD", "EDF4FA", "F7F3ED", "FAEFF0", "EEF6F1"
FONT = "Noto Sans"
W, H = 13.333333, 7.5
REPO = "https://github.com/kagoeckner/declassify/blob/6fde8c5caf72f5527926473d549cb5e3bc8ea28b/"
SOURCE = {
    "S1": ("Cloud README / implemented workflow", "cloud/README.md"),
    "S2": ("Compose, image pins and deployment runbook", "cloud/deploy/compose.yaml"),
    "S3": ("Inference adapter and bounded model request", "cloud/app/inference.py"),
    "S4": ("Dated deployment and restart preservation", "cloud/docs/multi_perspective_review_2026-12-12/validation_summary.md"),
    "S5": ("Curated relocation: 1,344 tests + 12 subtests", "cloud/docs/integration_validation_2026-12-12.json"),
    "S6": ("14 bounded live security assertions", "cloud/docs/multi_perspective_review_2026-12-12/live_security_final.json"),
    "S7": ("Dependency triage and residual advisory scope", "cloud/docs/multi_perspective_review_2026-12-12/model_advisory_triage.md"),
    "S8": ("Earlier real-model evaluation / unaccepted quality", "cloud/docs/aws_update_2026-12-10/model_execution.json"),
    "S9": ("Backend controls and capacity limits", "cloud/docs/multi_perspective_review_2026-12-12/backend_security_review.md"),
    "S10": ("Active fictional corpus and saved suggestions", "cloud/docs/document_reviews_2026-12-12/EXAMPLES.md"),
    "S11": ("Project history and source integration", "HISTORY.md"),
    "S12": ("Public authority catalogue / applicability limits", "cloud/docs/ic_corpus_authority_review_2026-12-12.md"),
}


def color(v):
    return RGBColor.from_string(v)


def rect(slide, x, y, w, h, fill=WHITE, stroke=None, width=1, radius=False):
    shape = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE if radius else MSO_SHAPE.RECTANGLE,
                                   Inches(x), Inches(y), Inches(w), Inches(h))
    shape.fill.solid()
    shape.fill.fore_color.rgb = color(fill)
    if stroke:
        shape.line.color.rgb = color(stroke)
        shape.line.width = Pt(width)
    else:
        shape.line.fill.background()
    return shape


def text(slide, value, x, y, w, h, size=18, fill=INK, bold=False, align=PP_ALIGN.LEFT,
         valign=MSO_ANCHOR.TOP, name=None):
    box = slide.shapes.add_textbox(Inches(x), Inches(y), Inches(w), Inches(h))
    if name:
        box.name = name
    tf = box.text_frame
    tf.clear()
    tf.word_wrap = True
    tf.margin_left = tf.margin_right = 0
    tf.margin_top = tf.margin_bottom = 0
    tf.vertical_anchor = valign
    for i, line in enumerate(value.split("\n")):
        p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
        p.alignment = align
        p.line_spacing = 1.12
        p.space_before = Pt(0)
        p.space_after = Pt(5 if i + 1 < len(value.split("\n")) else 0)
        r = p.add_run()
        r.text = line
        r.font.name = FONT
        r.font.size = Pt(size)
        r.font.bold = bold
        r.font.color.rgb = color(fill)
    return box


def line(slide, x1, y1, x2, y2, fill=RED, width=1.6, arrow=False):
    shape = slide.shapes.add_connector(MSO_CONNECTOR.STRAIGHT,
                                      Inches(x1), Inches(y1), Inches(x2), Inches(y2))
    shape.line.color.rgb = color(fill)
    shape.line.width = Pt(width)
    if arrow:
        import math
        angle = math.degrees(math.atan2(y2-y1, x2-x1))
        tri = slide.shapes.add_shape(MSO_SHAPE.ISOSCELES_TRIANGLE,
                                    Inches(x2-.055), Inches(y2-.065), Inches(.11), Inches(.13))
        tri.rotation = angle+90
        tri.fill.solid()
        tri.fill.fore_color.rgb = color(fill)
        tri.line.fill.background()
    return shape


def mark(slide, x=.59, y=.15, s=.48):
    c = slide.shapes.add_shape(MSO_SHAPE.OVAL, Inches(x), Inches(y), Inches(s), Inches(s))
    c.fill.solid(); c.fill.fore_color.rgb = color(NAVY)
    c.line.color.rgb = color(NAVY)
    rect(slide, x+s*.31, y+s*.22, s*.40, s*.55, WHITE)
    for yy, ww in ((.38,.27),(.49,.27),(.60,.19)):
        line(slide, x+s*.37, y+s*yy, x+s*(.37+ww), y+s*yy, BLUE, .9)
    line(slide, x+s*.48, y+s*.70, x+s*.59, y+s*.80, RED, 1.5)
    line(slide, x+s*.59, y+s*.80, x+s*.83, y+s*.52, RED, 1.5)


def card(slide, x, y, w, h, title, body, accent=BLUE, bg=WHITE, body_size=18):
    rect(slide, x, y, w, h, bg, LINE, .8)
    rect(slide, x, y, .065, h, accent)
    text(slide, title, x+.23, y+.18, w-.45, .47, 20, NAVY, True)
    text(slide, body, x+.23, y+.79, w-.47, h-.93, body_size, INK)


def banner(slide, value, y=6.28, bg=PALE, accent=BLUE, size=17):
    rect(slide, .67, y, 12.0, .53, bg)
    rect(slide, .67, y, .065, .53, accent)
    text(slide, value, .87, y+.09, 11.55, .36, size, NAVY)


def dot(slide, n, x, y, accent=RED):
    c = slide.shapes.add_shape(MSO_SHAPE.OVAL, Inches(x), Inches(y), Inches(.40), Inches(.40))
    c.fill.solid(); c.fill.fore_color.rgb = color(accent)
    c.line.fill.background()
    text(slide, str(n), x, y+.025, .40, .30, 15, WHITE, True, PP_ALIGN.CENTER)


slides = []


def new(prs, title, subtitle, sources, notes, bg=WHITE):
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    slide.background.fill.solid(); slide.background.fill.fore_color.rgb = color(bg)
    number = len(prs.slides)
    mark(slide)
    text(slide, "declassify", 1.18, .22, 3.3, .40, 18.5, NAVY, True)
    text(slide, "CSC 510 · Fundamentals of Cloud Computing", 6.5, .30, 6.16, .24, 9.5, NAVY,
         True, PP_ALIGN.RIGHT)
    line(slide, .59, .87, 12.75, .87, RED, 2.1)
    text(slide, title, .66, 1.06, 12.0, .59, 29, NAVY, True, name="slide_title")
    if subtitle:
        text(slide, subtitle, .68, 1.72, 11.95, .43, 15.4, MUTED)
    text(slide, "December 12, 2026  |  " + " · ".join(sources), .65, 7.12, 11.5, .19, 8.1, MUTED)
    text(slide, f"{number:02d}", 12.10, 7.07, .57, .28, 10, MUTED, align=PP_ALIGN.RIGHT)
    full_notes = notes.strip() + "\n\nEvidence (project artifacts; all observations are dated):\n"
    full_notes += "\n".join(f"[{k}] {SOURCE[k][0]} — {REPO}{SOURCE[k][1]}" for k in sources)
    full_notes += "\n\nTeaching scope: unclassified fictional examples only; application roles confer no agency authority."
    slide.notes_slide.notes_text_frame.text = full_notes
    slides.append({"number": number, "title": title, "sources": sources, "notes": full_notes})
    return slide


def build():
    prs = Presentation()
    prs.slide_width, prs.slide_height = Inches(W), Inches(H)
    props = prs.core_properties
    props.title = "declassify: A Cloud Workspace for Source-Based Review"
    props.subject = "CSC 510 — Fundamentals of Cloud Computing | Technical presentation"
    props.author = "Kyle Goeckner-Wald"
    props.created = props.modified = datetime(2026, 12, 12, tzinfo=timezone.utc)
    props.last_modified_by = "declassify presentation builder"
    props.keywords = "cloud computing, FastAPI, SQLite, private inference, fictional training records"
    props.comments = "Editable student technical presentation. Extensive AI assistance is disclosed on slide 15 and in its notes."

    # 1 — Cover. Same visual family as the original navy ethics cover.
    s = new(prs, "", "", ["S1", "S11"], """
This is the cloud-computing second iteration of the summer AI 504 — Ethics in Artificial Intelligence project.
The implemented question is narrower than an operational declassification system: can a remotely available,
signed-in workspace preserve source-linked factual assistance and owner-scoped work through a real restart?
The source is in the existing declassify repository under cloud/. The public website is the project entry.
The author is Kyle Goeckner-Wald,
The Catholic University of America. These are December 12, 2026 observations, not a service guarantee.
""", NAVY)
    # Cover header/footer override colors for the original dark treatment.
    for shape in s.shapes:
        if shape.has_text_frame:
            for p in shape.text_frame.paragraphs:
                for r in p.runs:
                    r.font.color.rgb = color(WHITE)
    text(s, "declassify", .75, 2.00, 11.8, 1.0, 51, WHITE, True)
    text(s, "A cloud workspace\nfor source-based review", .79, 3.12, 11.5, 1.22, 29, WHITE, True)
    line(s, .80, 4.73, 3.10, 4.73, "DD6470", 3)
    text(s, "Technical architecture, persistence and measured limits", .80, 5.05, 11.55, .55, 20.5, WHITE)
    text(s, "Kyle Goeckner-Wald  ·  The Catholic University of America", .80, 5.90, 11.8, .35, 16, WHITE)
    text(s, "CSC 510 — Fundamentals of Cloud Computing  |  Fall 2026", .80, 6.37, 11.8, .34, 15.5, "D8E4EF")

    # 2 — A concrete, observable task.
    s = new(prs, "Start with a fact the reviewer can check", "The cloud hosts shared work; the source remains the basis for the answer.",
            ["S1", "S4", "S10"], """
The active example IC-TRN-20261212-001 says exactly six initial transport sorties and four follow-on sorties.
The analyst can inspect the passage and compare the draft answer. The purpose of this task is evidence
retrieval and persistent accountable work, not proof that the model can determine classification status.
All 100 active source documents are unclassified fictional material carrying simulated SECRET or TOP SECRET
labels: 86 S and 14 TS. Page notices identify them as examples. No real foreign countries, leaders or events
are asserted. Historical source pages and later exercise review packets have distinct roles.
""")
    card(s, .68, 2.39, 6.10, 3.49, "The question",
         "How many transport sorties are reserved for the initial movement, and how many for follow-on support?",
         RED, SAND, 22)
    text(s, "6", 7.35, 2.60, 2.05, 1.2, 58, NAVY, True, PP_ALIGN.CENTER)
    text(s, "initial sorties", 7.12, 3.95, 2.55, .45, 18, MUTED, align=PP_ALIGN.CENTER)
    text(s, "4", 10.10, 2.60, 2.05, 1.2, 58, NAVY, True, PP_ALIGN.CENTER)
    text(s, "follow-on sorties", 9.75, 3.95, 2.90, .45, 18, MUTED, align=PP_ALIGN.CENTER)
    text(s, "Read the source. Verify the draft.\nWrite a reason.", 7.12, 4.73, 5.52, .94, 20, NAVY, True)
    banner(s, "100 fictional examples · 86 simulated SECRET · 14 simulated TOP SECRET", size=17.5)

    # 3 — Explicit distinction between public entry and implemented private service.
    s = new(prs, "From an ethics prototype to a cloud application", "Second iteration of AI 504 — Ethics in Artificial Intelligence.",
            ["S1", "S11"], """
The earlier public ethics project demonstrated an analyst workflow and discussed human authority.
The cloud iteration implements authenticated server-side state, a private CPU model and owner-scoped
persistence. The browser-only queue/case routes are now archived notices. The active public website loads
only seven public references when requested, not case data or fake client security/account state.
The existing repository contains both project histories; 39 original cloud commits were preserved.
Do not describe this as a migration of an agency system or customer-accepted product. The screenshot-free
diagram separates GitHub Pages, which provides the public entry/materials, from the actual AWS application.
""")
    card(s, .69, 2.38, 5.78, 3.25, "Earlier ethics project",
         "Workflow concept and public materials\nHuman judgment and source traceability\nA browser demonstration, not private inference", BLUE, SAND, 18.5)
    card(s, 6.86, 2.38, 5.78, 3.25, "Cloud implementation",
         "Signed-in FastAPI workspace\nPrivate CPU model and server-side permissions\nPersistent, owner-scoped SQLite work", RED, PALE, 18.5)
    line(s, 6.52, 3.87, 6.80, 3.87, RED, 2, True)
    banner(s, "The GitHub Pages project entry leads to the separate HTTPS application on AWS.", size=17)

    # 4 — Native vector architecture.
    s = new(prs, "One host, three containers, persistent state", "Only the reverse proxy accepts public application traffic.",
            ["S1", "S2", "S4"], """
Browser traffic enters NGINX over public HTTPS 443. NGINX reaches FastAPI on a private Docker frontend bridge.
The application reaches vLLM over a separate private inference bridge; no model or app port is published.
SQLite is an embedded database on a private persistent EBS-backed mount. The recorded EBS volume is encrypted;
this is storage-layer protection, not application-level database encryption. All components share one EC2
host and failure domain. Docker private bridges are not AWS private subnets; the drawing makes no multi-AZ,
managed-database, autoscaling or HA claim. The model key is a mounted secret, never browser state.
""")
    rect(s, 2.65, 2.35, 10.02, 4.02, PALE, LINE, 1)
    text(s, "AWS EC2 · one 8 GiB host", 2.93, 2.54, 8.8, .35, 18, NAVY, True)
    for x,w,title,sub in ((.71,1.52,"Browser","Reviewer"),(3.0,2.1,"NGINX","Public TLS edge"),
                          (5.73,2.50,"FastAPI","Private application"),(9.00,3.22,"vLLM + Qwen","Private CPU inference")):
        rect(s, x, 3.23, w, 1.15, WHITE, BLUE if x<8.5 else RED, 1.5)
        text(s, title, x+.10, 3.42, w-.20, .40, 20 if w>1.6 else 18, NAVY, True, PP_ALIGN.CENTER)
        text(s, sub, x+.08, 3.95, w-.16, .25, 12.5, MUTED, align=PP_ALIGN.CENTER)
    for x1,x2 in ((2.24,2.94),(5.14,5.66),(8.28,8.92)):
        line(s, x1, 3.76, x2, 3.76, RED, 1.8, True)
    text(s, "HTTPS 443", 2.12, 3.02, 1.00, .21, 10.5, MUTED, align=PP_ALIGN.CENTER)
    rect(s, 5.73, 5.06, 3.98, .94, WHITE, GREEN, 1.5)
    text(s, "SQLite · persistent state\nEncrypted EBS", 5.88, 5.15, 3.68, .70, 17, NAVY, True, PP_ALIGN.CENTER)
    line(s, 6.98, 4.42, 6.98, 4.99, GREEN, 1.8, True)
    text(s, "Private Docker bridges are separate from AWS subnets.", 2.99, 6.59, 9.3, .33, 16.5, NAVY, True)

    # 5 — Request sequence with data ownership included.
    s = new(prs, "A factual answer crosses controlled boundaries", "A fixed private endpoint receives selected passages, not an arbitrary browser payload.",
            ["S1", "S3", "S9"], """
The server checks authenticated identity and current ownership before protected work. It selects source
passages and bounded recent history, treats document text as untrusted data and constructs a fixed
nonstreaming request to /v1/chat/completions. The browser cannot supply a model URL, tool call or raw JSON
request. The app validates model identity, response shape and size before storing/displaying the draft.
Chat currently has a 4096-token context envelope and maximum 256 output tokens; it does not send every page.
The app uses one process-local inference slot. Busy/error handling must not manufacture a successful answer.
The database retains owner-linked conversations and provenance. Source quotes still require interpretation.
""")
    steps = [("Authenticate", "Session + current owner"), ("Select context", "Passages + limited history"),
             ("Call private model", "Fixed API · bounded output"), ("Validate and save", "Identity · shape · owner")]
    for i,(title,body) in enumerate(steps):
        x=.70+i*3.09
        dot(s,i+1,x+.03,2.47)
        rect(s,x,3.12,2.68,1.65,PALE if i%2==0 else SAND,LINE)
        text(s,title,x+.16,3.31,2.36,.69,18.5,NAVY,True)
        text(s,body,x+.16,4.12,2.36,.62,14.6,MUTED)
        if i<3: line(s,x+2.73,3.88,x+3.02,3.88,RED,1.8,True)
    banner(s,"4,096-token context · up to 256 output tokens · no tools or autonomous actions",5.30,size=17)
    text(s,"The reviewer checks the returned fact against the displayed source.",.87,6.20,11.5,.53,20,NAVY,True)

    # 6 — Distinguish systems often conflated as one model.
    s = new(prs, "Four kinds of assistance; four different claims", "The UI identifies what produced the help and what it can support.",
            ["S1", "S3", "S10"], """
Saved initial suggestions were authored in a ChatGPT session and source/decision-bound by local packaging.
Show suggestions is a deliberate reveal; it does not call the live model or preselect an analyst decision.
These saved reviews include proposed disposition, source passages, references and required checks. A changed
source/decision fingerprint makes a stale review unavailable. Rules enforce process/timing restrictions;
they do not classify the prose or produce calibrated confidence. Private live Qwen chat drafts narrow facts.
Site help is declared application_reference with actual_model_request false, including a workspace question
naming another document; it does not open or read that other document. This separation limits misleading
inference claims. All suggestions remain advisory, with authorized human review and source checks required.
""")
    card(s,.69,2.38,5.78,1.91,"Saved initial recommendation","Source-bound review; deliberately revealed.\nNo new model request.",RED,ROSE,17)
    card(s,6.86,2.38,5.78,1.91,"Deterministic process checks","Timing, route and authority restrictions.\nNo semantic certainty score.",BLUE,PALE,17)
    card(s,.69,4.62,5.78,1.91,"Private live factual draft","Qwen uses selected source context.\nVerify every claim against the record.",BLUE,PALE,17)
    card(s,6.86,4.62,5.78,1.91,"Declared Site help","Application references and navigation.\nNot evidence of model quality.",GREEN,MINT,17)

    # 7 — Durable state with clear roles.
    s = new(prs, "Authorization lives on the server", "Account roles and ownership control work; they confer no clearance or legal delegation.",
            ["S1", "S9"], """
An administrator bootstraps once with python -m app.cli create-admin, then creates/revokes regular accounts.
Passwords use a library-managed hash; raw session tokens are not stored as database session identity.
The server protects owner-scoped source work and chat. Administrators manage accounts but cannot use
analyst chat or read another user's private conversation. Claims/submissions/reassignment/revocation use
transactional rechecks, rather than relying on a disabled button. Revoke disables credentials/sessions,
preserves work and attribution and does not automatically transfer assignments. Administrator exports
contain unredacted source/history; audit checkpoints are relative consistency evidence, not immutable custody.
""")
    card(s,.69,2.40,3.72,2.95,"Administrator","Create and revoke accounts\nNo analyst chatbot\nNo private-chat read privilege",RED,SAND,18)
    card(s,4.80,2.40,3.72,2.95,"Regular analyst","Claim available examples\nReview source and draft\nOwn rationale and conversation",BLUE,PALE,18)
    card(s,8.91,2.40,3.72,2.95,"Persistent database","Accounts + session digests\nAssignments + chat turns\nAssessments + audit metadata",GREEN,MINT,18)
    banner(s,"Revoke access preserves attribution and work; reassignment is a separate authorized action.",5.82,size=17)

    # 8 — Actual workflow evidence, without screenshot account data.
    s = new(prs, "Persistence was checked through an actual restart", "A page refresh is not the same test as replacing the application process.",
            ["S4", "S6"], """
Operator acceptance created separate administrator and regular-user sessions using normal account flow.
One real model result was automatically saved. Logout blocked protected access. An actual application-only
restart changed process/start time, preserved the same persistent mount and all 17 tables' schema/values,
and fresh sign-in retrieved the same reply hash. No new inference was needed to retrieve it.
Regular-user account creation returned 403 with unchanged account count. Revocation denied both the open
session API and fresh credentials. Newly created QA accounts were revoked normally; existing human work
was not reset. These are dated checks on one deployment, not a disaster-recovery or uptime guarantee.
""")
    events=[("1", "Ask + auto-save", "One real factual reply"),("2","Sign out", "Protected reads denied"),
            ("3","Restart app", "Same persistent mount"),("4","Sign in again", "Same saved reply")]
    for i,(n,title,sub) in enumerate(events):
        x=.75+i*3.08
        dot(s,n,x+.96,2.58,BLUE if i!=2 else RED)
        if i<3: line(s,x+1.44,2.78,x+3.94,2.78,LINE,2)
        text(s,title,x,3.32,2.65,.66,20,NAVY,True,PP_ALIGN.CENTER)
        text(s,sub,x,4.15,2.65,.69,16.5,MUTED,align=PP_ALIGN.CENTER)
    banner(s,"17 tables: schema and values preserved across the recorded update/restart",5.22,size=18)
    text(s,"Revoked open session: 401     Fresh credentials: 401     Regular account creation: 403",.88,6.18,11.5,.60,16.8,NAVY)

    # 9 — Reproducible deploy, separated from proof of trust.
    s = new(prs, "Reproducibility needs source, artifacts and state", "Pinned code is useful only when the operating boundary is also checked.",
            ["S1", "S2", "S7"], """
Deployment uses hash-locked Python requirements, immutable container digests and a fixed Qwen model revision
7ae557604adf67be50417f59c2c2f167def9a775. The model has no runtime Internet requirement after provisioning.
Images run as separate nonroot users, read-only root filesystems, dropped capabilities and no-new-privileges.
Model/cache ownership and mounts are verified. Model key, operator credentials, TLS state and runtime database
are outside Git. Versioned configuration templates are not secrets. Reuse initialized live state rather
than reseeding an admin or replacing its database. Consistent backups and a verified shutdown procedure
are described in the runbook. Hash agreement establishes consistency with a reviewed baseline, not supplier
trust or a clean dependency image. Encrypted EBS does not replace access controls, backups or key management.
""")
    items=[("Source", "Preserved history\nHash-locked requirements",BLUE),
           ("Artifacts", "Immutable image digests\nPinned model revision",RED),
           ("Runtime", "Nonroot users\nRead-only roots\nPrivate mounts and networks",BLUE),
           ("State", "Protected key and SQLite\nConsistent private backups",GREEN)]
    for i,(title,body,accent) in enumerate(items):
        card(s,.69+i*3.09,2.46,2.70,2.81,title,body,accent,WHITE,17.5)
    banner(s,"Credentials, database files and model weights stay outside the repository.",5.80,size=18)

    # 10 — Deliberately no synthetic performance chart.
    s = new(prs, "Finite capacity needs explicit admission", "Small shared-host capacity makes overload behavior part of the design.",
            ["S1", "S2", "S3", "S9"], """
The selected m7i-flex.large host has 8 GiB RAM. Compose caps model memory at 6 GiB and CPU at two.
The application runs one production worker and admits one inference request. Twenty times simultaneous
model demand is therefore expected to encounter busy responses first; no executed 20-client load test,
throughput, SLA or autoscaling claim is made. The context and output caps bound a request, not total memory.
Two password-hash slots protect a different resource: approximately 128 MiB of Argon2 working memory at
64 MiB each, excluding everything else. Multiple app workers would multiply process-local gates.
Next steps would measure demand and service time, choose bounded queuing/backpressure and isolate services
before adding replicas. SQLite write contention and the single host also need deliberate scaling design.
""")
    text(s,"8 GiB",.81,2.46,3.6,.85,43,NAVY,True)
    text(s,"shared EC2 host",.85,3.45,3.7,.45,19,MUTED)
    rect(s,4.97,2.57,7.59,.72,LINE)
    rect(s,4.97,2.57,5.69,.72,BLUE)
    text(s,"6 GiB model cap · 2 CPUs",5.17,2.73,5.18,.35,18,WHITE,True)
    text(s,"Remainder is shared; not a reserved app-memory guarantee.",4.99,3.55,7.56,.75,17,MUTED)
    card(s,.70,4.49,3.72,1.63,"1 inference slot","Excess model demand is busy.",RED,ROSE,16.5)
    card(s,4.81,4.49,3.72,1.63,"2 password slots","A separate login resource gate.",BLUE,PALE,16.5)
    card(s,8.92,4.49,3.72,1.63,"20× demand","Design expectation, not a test.",GREEN,MINT,16.5)
    text(s,"One host remains one failure domain; container separation does not provide high availability.",.84,6.48,11.7,.43,16.3,NAVY)

    # 11 — Accurate measurements, no spurious trend or benchmark.
    s = new(prs, "Two correct answers do not establish model quality", "Qwen2.5-0.5B-Instruct · CPU vLLM · two individual full-response observations.",
            ["S1", "S3", "S4", "S8"], """
Qwen/Qwen2.5-0.5B-Instruct ran in private CPU vLLM, with the same fixed model revision.
One recorded later request took 4.371986122 seconds and a separate earlier request took 28.496528647 seconds.
This is app HTTP submission through the full model response; it excludes startup and prompt construction.
These are not browser end-to-end or first-token timings and cannot be read as a performance improvement
experiment. No average, percentile, accuracy estimate or speedup is defensible from these two requests.
The earlier Dec10 corpus evaluation had 12 actual outputs; six passed an automated screen and five passed
documented source-based agent review. Errors included invented/conflicting dates and an incorrect public-
release answer. Broad model quality remained unaccepted. Agent review is not independent human acceptance.
""")
    card(s,.70,2.42,5.78,2.23,"Later recorded request","4.372 seconds\nCorrect six / four answer",BLUE,PALE,24)
    card(s,6.86,2.42,5.78,2.23,"Earlier separate request","28.497 seconds\nCorrect six / four answer",BLUE,SAND,24)
    rect(s,.70,5.01,11.94,1.53,ROSE)
    text(s,"Broad quality was not accepted.",.94,5.18,11.43,.44,23,RED,True)
    text(s,"Earlier 12 outputs: 6 automated-screen passes; 5 source-based agent-review passes.\nInvented dates and an incorrect release answer remain documented failures.",.95,5.72,11.35,.72,16.8,INK)

    # 12 — Specific controls and truthful residual limits.
    s = new(prs, "Bound expensive work before it reaches a handler", "Controls address concrete failure paths; they do not certify the whole service.",
            ["S6", "S9"], """
The proxy and pure-ASGI middleware cap request bodies at six MiB, including malformed/streaming paths,
before form parsing/handler work. NGINX login GET/POST share a 30 requests/minute per-IP budget with burst20;
health has a separate 2/second budget with burst10. The app's nonblocking two-slot password gate rejects
excess work before account lookup. One generation slot bounds live inference admission. Server-side
sessions, CSRF/origin checks, owner rechecks and untrusted-output handling protect distinct boundaries.
The actual R2 bounded live check saw oversized-body 413 before transmitting the body, rate/admission429,
logout401 and role403. Shared NAT, distributed abuse, slow clients, global process memory, disk growth,
missing MFA/enterprise identity and single-host availability remain limits. Do not sum narrow controls
into a general anti-DDoS, constant-timing, penetration-test or whole-system assurance claim.
""")
    grid=[("Body size", "6 MiB at proxy + ASGI",RED),("Login admission", "2 concurrent password checks",BLUE),
          ("Proxy rate budgets", "Login and health have separate limits",BLUE),("Model admission", "One generation at a time",RED),
          ("Protected mutations", "Session · owner · CSRF · transaction",GREEN),("Browser output", "Escaped text; no model tool authority",GREEN)]
    for i,(title,body,accent) in enumerate(grid):
        x=.70+(i%3)*4.11; y=2.40+(i//3)*1.80
        card(s,x,y,3.72,1.51,title,body,accent,WHITE,16)
    banner(s,"Limits remain: shared NAT, distributed abuse, disk growth and one-host availability.",6.24,size=16.8)

    # 13 — Dependency containment and residual scope.
    s = new(prs, "Dependency review is conditional containment", "Known vulnerable packages remain installed in the pinned model image.",
            ["S7"], """
The dated model Python inventory covered196 installed distributions and202 OSV queries. It found37 advisory
records representing36 distinct issues after alias deduplication, in filelock4.2.10, orjson3.13.0 and
setuptools78.1.1. No patched clean image is claimed. Review proved the actual selected nonstreaming chat
success/error route uses FastAPI/Starlette standard-library JSON; orjson is used by other helpers outside
that approved route. Fixed JSON keys alone would not mitigate all native serializer vulnerabilities.
The non-invasive preflight pins89 source files,196 versions, launch/environment/plugin/hosting-hook
assumptions and operator Docker/model observations. It verifies private UID10002 cache ownership/mode0700,
no unexpected symlinks, read-only root/model and internal-only network. It imports no model libraries and
performs no inference. A pass remains conditional: changing serialization, plugins, hooks, endpoints,
mounts or launch settings requires review. OS packages and all possible model endpoints are outside scope.
""")
    for x,n,label in ((.76,"196","installed distributions"),(4.86,"89","reviewed source files"),(8.98,"37","advisory records")):
        text(s,n,x,2.38,3.53,.98,45,RED if n=="37" else NAVY,True,PP_ALIGN.CENTER)
        text(s,label,x,3.49,3.53,.69,17,MUTED,align=PP_ALIGN.CENTER)
    card(s,.71,4.54,5.78,1.70,"Reviewed route","Nonstreaming chat uses standard-library JSON.",BLUE,PALE,17)
    card(s,6.86,4.54,5.78,1.70,"Operating assumptions","Pinned source, launch, cache, mounts and network.",RED,ROSE,17)
    text(s,"36 distinct issues after alias deduplication. No whole-image or OS certification.",.85,6.55,11.8,.36,16.5,NAVY)

    # 14 — Tests are separate from actual AWS and model checks.
    s = new(prs, "Verification has separate scopes", "Regression results, live checks and source history answer different questions.",
            ["S4", "S5", "S6", "S11"], """
The curated cloud/ relocation was actually tested:1344 passed,12 subtests passed,1 optional TLS skip,
1 existing deprecation warning,349.00seconds. That is separate from the earlier R2 source suite of the
same count at325.36seconds. Do not add overlapping focused tests or these repeated runs into a new total.
The suite uses disposable state and doubles unless an explicitly selected actual model/host check is run.
Fourteen bounded live security assertions and the actual restart/role/model workflow are separate receipts.
All100 source-bound saved reviews remained available and all17 database tables preserved schema/values.
The existing repository retains earlier ethics work plus all39 genuine original cloud-development commits;
cloud/ is the canonical app and education references it as a submodule. The public source and dated receipts
make implementation, lineage and verification scope available for inspection.
""")
    card(s,.70,2.40,5.78,2.75,"Disposable-state regression suite","1,344 tests + 12 subtests\n349.00 seconds\n1 optional skip · 1 warning",BLUE,PALE,23)
    card(s,6.86,2.40,5.78,2.75,"Separate dated deployment evidence","14 bounded live assertions\n17 tables preserved\n100 saved reviews still source-bound",GREEN,MINT,21)
    banner(s,"Earlier ethics history + all 39 original cloud commits are preserved in declassify.",5.75,size=17.3)

    # 15 — Ethics, future work and disclosure without overclaiming.
    s = new(prs, "Keep authority, evidence and acceptance distinct", "The implemented cloud is a class prototype for fictional records.",
            ["S1", "S7", "S8", "S12"], """
Declassification and public release are separate determinations. Public authorities support process
discussion; they do not approve fictional case outcomes or delegate authority to application roles.
Candidate blackouts are reversible review annotations, not sanitized PDFs. Extensive OpenAI ChatGPT/Codex
assistance supported design, code, tests, research, fictional narratives, saved suggestions and these
academic materials. Live factual drafts use the separate private Qwen service. Local packaging scripts
bound saved reviews to source hashes; they did not manufacture replacement rationale prose.
Kyle is responsible for understanding and checking the work. No independent human customer
study or operational acceptance is asserted. Next work is a locked representative evaluation, qualified
reviewers and measured load/recovery tests, followed by a compatible patched image. Operating procedures
must verify shutdown state and continuing storage/address costs rather than rely on a scheduled timer.
""")
    card(s,.70,2.38,5.78,2.66,"What the prototype establishes","A real private inference path\nOwner-scoped persistent work\nSource-linked advice and explicit limits",BLUE,PALE,19)
    card(s,6.86,2.38,5.78,2.66,"What still needs validation","Broader model quality and expert review\nMeasured concurrency and recovery\nCompatible dependency remediation",RED,ROSE,19)
    text(s,"AI-use disclosure",.87,5.47,11.6,.42,20,NAVY,True)
    text(s,"ChatGPT/Codex assisted extensively with construction and saved suggestions.\nPrivate live drafts use Qwen. Kyle remains responsible for verification and final work.",.87,6.02,11.65,.71,16.5,INK)

    # 16 — Readable source map, with full URLs in native hyperlinks and notes.
    s = new(prs, "References and reproducible source", "Per-slide source IDs point to the project evidence; speaker notes give complete URLs.",
            list(SOURCE), """
These are primary implementation and dated evidence artifacts, not a bibliography asserting independent
validation. Open the source URL to inspect its scope, raw-output exclusions and timestamps. The repository
includes the complete editable build under publications/cloud_presentation. The published deck and PDF
are academic artifacts, distinct from operational authorization. Architecture comes from compose.yaml;
timing/preservation from the dated validation summary; regression results from the independent relocation
receipt; residual package findings from the model triage. The authority catalogue links public primary
process references including Executive Order13526; legal applicability still requires competent review.
""")
    groups=[
        ("Implementation",[("S1","Cloud README"),("S2","Compose + runbook"),("S3","Inference adapter"),("S9","Backend controls")]),
        ("Dated evidence",[("S4","Workflow + persistence"),("S5","Relocation regression result"),("S6","Live security assertions"),("S8","Earlier model failures")]),
        ("Provenance and limits",[("S7","Dependency triage"),("S10","Fictional source index"),("S11","Project history"),("S12","Public authority catalogue")])]
    for i,(heading,refs) in enumerate(groups):
        x=.72+i*4.12
        text(s,heading,x,2.44,3.72,.46,21,NAVY,True)
        line(s,x,3.03,x+3.68,3.03,RED,1.5)
        for j,(k,label) in enumerate(refs):
            b=text(s,f"[{k}]  {label}",x,3.30+j*.61,3.70,.53,16.6,BLUE)
            for p in b.text_frame.paragraphs:
                for r in p.runs:
                    r.hyperlink.address=REPO+SOURCE[k][1]
    banner(s,"github.com/kagoeckner/declassify  ·  cloud/  ·  publications/cloud_presentation/",6.20,size=16.4)

    OUT.parent.mkdir(parents=True,exist_ok=True)
    prs.save(OUT)
    # A reviewable readable source, generated from the same exact native text.
    md=["# declassify — Cloud technical presentation", "", "Kyle Goeckner-Wald · The Catholic University of America",
        "", "CSC 510 — Fundamentals of Cloud Computing · December 12, 2026", "",
        "Editable PPTX and PDF: `../../assets/publications/declassify-cloud-computing-presentation.*`.",
        "The builder is the authoritative layout/content source. All slide content is native text/shapes.", ""]
    for entry,slide in zip(slides,prs.slides):
        md += [f"## {entry['number']:02d}. {entry['title'] or 'Cover'}", "", "### Visible slide text", ""]
        for shape in slide.shapes:
            if shape.has_text_frame and shape.text.strip():
                md += [shape.text.strip(), ""]
        md += ["### Speaker notes and evidence", "", entry["notes"], ""]
    (HERE/"presentation_source.md").write_text("\n".join(md),encoding="utf-8")
    (HERE/"slide_manifest.json").write_text(json.dumps({
        "title":props.title,"author":props.author,"course":props.subject,"slide_count":len(prs.slides),
        "format":"16:9; native editable text/shapes/connectors; no raster images or video",
        "font":FONT,"slides":[{"number":d["number"],"title":d["title"] or "Cover","sources":d["sources"]} for d in slides],
        "sources":{k:{"label":v[0],"path":v[1],"url":REPO+v[1]} for k,v in SOURCE.items()},
    },indent=2)+"\n",encoding="utf-8")
    return OUT


if __name__ == "__main__":
    argparse.ArgumentParser(description=__doc__).parse_args()
    print(build())
