"""Exercise realistic intake and authority boundaries without a model or network."""
from contextlib import asynccontextmanager
from copy import deepcopy
from dataclasses import replace
from datetime import UTC, datetime
from html.parser import HTMLParser
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import urlsplit
import asyncio
import hashlib
import json
import shutil

import httpx
import pytest

from app import db, inference, main
from app.policy import evaluate_document
from app.settings import Settings


PASSWORD = "domain-workflow-test-password-2026"
RATIONALE = "This fictional record needs a documented authorized determination after its source, current instruction and jurisdiction are verified."
PDFS = Path(__file__).resolve().parents[1] / "data/demo_documents/pdfs"


class Page(HTMLParser):
    def __init__(self, source):
        super().__init__(convert_charrefs=True)
        self.inputs = []
        self.feed(source)

    def handle_starttag(self, tag, attrs):
        if tag == "input":
            self.inputs.append(dict(attrs))

    def csrf(self):
        return next(item["value"] for item in self.inputs if item.get("name") == "csrf_token")


class FrozenDatetime(datetime):
    instant = datetime(2026, 12, 10, 12, tzinfo=UTC)

    @classmethod
    def now(cls, tz=None):
        return cls.instant.astimezone(tz) if tz else cls.instant.replace(tzinfo=None)


@pytest.fixture
def workspace(tmp_path, monkeypatch):
    settings = Settings(environment="cloud", demo_mode=False, secure_cookies=False,
                        database_path=tmp_path / "runtime" / "domain.db", vllm_base_url="")
    monkeypatch.setattr(main, "settings", settings)
    monkeypatch.setattr(db, "settings", settings)
    monkeypatch.setattr(main, "datetime", FrozenDatetime)
    monkeypatch.setattr(db, "datetime", FrozenDatetime)
    monkeypatch.setattr(FrozenDatetime, "instant", datetime(2026, 12, 10, 12, tzinfo=UTC))
    db.init_database()
    admin = db.create_admin("domain-admin", PASSWORD)
    analyst = db.create_regular_user(admin["id"], "domain-analyst", PASSWORD)
    tokens = {actor["id"]: db.create_session(actor["id"])[0] for actor in (admin, analyst)}
    contexts = []
    render = main.TEMPLATES.TemplateResponse

    def capture(*args, **kwargs):
        result = render(*args, **kwargs)
        contexts.append(kwargs["context"])
        return result

    monkeypatch.setattr(main.TEMPLATES, "TemplateResponse", capture)

    def add(record_id, route="AUTOMATIC", origin="2001-01-09", target="2026-12-20", **changes):
        packet = {"route": route, "received": "2026-12-01", "target_date": target,
                  "target_basis": "Internal workload target, not a legal determination deadline.",
                  "records_series": "SYN-TEST permanent policy file; fictional training series",
                  "permanent_status_evidence": "Permanent status stipulated for this exercise only.",
                  "original_classification_instruction": {"text": "X4", "source_date": "2000-10-01", "origin_order": "EO 12958-era source"},
                  "exemption": {"status": "none", "category": None, "approval_reference": "",
                                "approved_on": None, "next_review_date": None, "verified": False, "simulation": True},
                  "statutory_control": ""}
        document = {"id": record_id, "title": "Fictional policy record " + record_id,
                    "body": "SOURCE-" + record_id + ": six fictional transport sorties. Training only.",
                    "document_date": origin, "classification": "SECRET", "original_classification": "SECRET",
                    "permanent_historical_value": True, "review_type": route, "markings": ["SECRET"],
                    "originating_agency": "DEPARTMENT OF DEFENSE", "reviewing_agency": "DEPARTMENT OF DEFENSE",
                    "equity_agencies": [], "source_type": "synthetic", "synthetic": True,
                    "prior_declassification": {"status": "NONE"}, "review_packet": packet}
        document.update(changes)
        db.insert_document(document)
        db.save_recommendation(record_id, evaluate_document(db.get_document(record_id), as_of="2026-12-10").to_dict())
        return document

    return SimpleNamespace(root=tmp_path, admin=admin, analyst=analyst, tokens=tokens,
                           contexts=contexts, add=add, monkeypatch=monkeypatch)


def add_tracks(workspace):
    workspace.add("AUTO")
    workspace.add("BACKLOG", "SYSTEMATIC", "1994-04-03", "2026-12-14")
    mdr = workspace.add("MDR", "MANDATORY_DECLASSIFICATION_REVIEW", "2018-02-14", "2026-12-12")
    foia = workspace.add("FOIA", "FOIA", "2015-05-20", "2026-12-13")
    special = workspace.add("SPECIAL", "SPECIALIST", "1999-01-01", "2026-12-15", markings=["SECRET", "FRD"])
    verify = workspace.add("VERIFY", "STATUS_VERIFICATION", None, "2026-12-16", permanent_historical_value=None)
    workspace.add("RELEASE", "RELEASE", "2001-06-01", "2026-12-17", classification="DECLASSIFIED",
                  prior_declassification={"status": "FULL"})
    # These updates describe intake metadata, never a rewrite of a source body.
    for document, updates in (
        (mdr, {"original_classification_instruction": {"text": "20280214", "source_date": "2018-01-01", "origin_order": "EO 13526", "declassify_on_date": "2028-02-14"}}),
        (foia, {"original_classification_instruction": {"text": "20250520", "source_date": "2015-01-01", "origin_order": "EO 13526", "declassify_on_date": "2025-05-20"}}),
        (special, {"statutory_control": "FRD"}),
        (verify, {"intake_reason": "Missing source date and appraisal evidence; resolve with records officer."}),
    ):
        packet = {**document["review_packet"], **updates}
        with db.connection() as conn:
            metadata = json.loads(conn.execute("SELECT metadata_json FROM documents WHERE id=?", (document["id"],)).fetchone()[0])
            metadata["review_packet"] = packet
            conn.execute("UPDATE documents SET metadata_json=? WHERE id=?", (db.canonical_json(metadata), document["id"]))


@asynccontextmanager
async def browser(username="domain-analyst"):
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app), base_url="http://testserver") as client:
        page = await client.get("/login")
        login = await client.post("/login", data={"username": username, "password": PASSWORD, "csrf_token": Page(page.text).csrf()})
        assert login.status_code == 303
        yield client


async def claim(client, record_id):
    queue = await client.get("/?view=available")
    response = await client.post(f"/documents/{record_id}/claim", data={
        "csrf_token": Page(queue.text).csrf(), "intent": "start", "view": "available"})
    assert response.status_code == 303
    assert urlsplit(response.headers["location"]).path == f"/documents/{record_id}"
    return await client.get(response.headers["location"])


def test_all_seven_tracks_are_available_claimable_and_readable_without_a_twenty_five_year_gate(workspace):
    add_tracks(workspace)
    async def scenario():
        async with browser() as client:
            queue = await client.get("/?view=available")
            assert queue.status_code == 200
            available = workspace.contexts[-1]["claimable_documents"]
            assert [item["id"] for item in available] == ["MDR", "FOIA", "BACKLOG", "SPECIAL", "VERIFY", "RELEASE", "AUTO"]
            assert "SOURCE-MDR" not in queue.text and "SOURCE-VERIFY" not in queue.text
            for record_id in ("AUTO", "BACKLOG", "MDR", "FOIA", "SPECIAL", "VERIFY", "RELEASE"):
                preview = await client.get(f"/documents/{record_id}/preview")
                assert preview.status_code == 200 and f"SOURCE-{record_id}" in preview.text
                assert db.get_document(record_id)["assigned_to"] is None
                opened = await claim(client, record_id)
                assert opened.status_code == 200 and f"SOURCE-{record_id}" in opened.text
                session = await client.get(f"/documents/{record_id}/review-session")
                assert session.json()["can_submit"] is True
            assert db.get_document("MDR")["document_date"] == "2018-02-14"
            assert db.get_document("VERIFY")["document_date"] is None
    asyncio.run(scenario())


def test_next_uses_workload_priority_and_existing_assignments_before_claiming_more(workspace):
    add_tracks(workspace)
    async def scenario():
        async with browser() as client:
            queue = await client.get("/")
            result = await client.post("/queue/next", data={"csrf_token": Page(queue.text).csrf()})
            assert result.status_code == 303 and urlsplit(result.headers["location"]).path == "/documents/MDR"
            assert db.get_document("BACKLOG")["assigned_to"] is None
            await claim(client, "AUTO")
            before = sum(db.get_document(record_id)["assigned_to"] is not None for record_id in ("AUTO", "MDR", "FOIA", "BACKLOG", "SPECIAL", "VERIFY", "RELEASE"))
            opened = await client.get("/documents/MDR")
            result = await client.post("/queue/next", data={"csrf_token": Page(opened.text).csrf(), "current_document_id": "MDR"})
            assert result.status_code == 303 and urlsplit(result.headers["location"]).path == "/documents/AUTO"
            after = sum(db.get_document(record_id)["assigned_to"] is not None for record_id in ("AUTO", "MDR", "FOIA", "BACKLOG", "SPECIAL", "VERIFY", "RELEASE"))
            assert after == before == 2
    asyncio.run(scenario())


def test_older_automatic_work_remains_available_after_year_rollover(workspace):
    workspace.monkeypatch.setattr(FrozenDatetime, "instant", datetime(2027, 1, 2, 12, tzinfo=UTC))
    workspace.add("PREVIOUS-COHORT", origin="2001-01-09", target="2027-01-10")
    async def scenario():
        async with browser() as client:
            opened = await claim(client, "PREVIOUS-COHORT")
            assert opened.status_code == 200
            response = await client.post("/documents/PREVIOUS-COHORT/assessment", data={
                "csrf_token": Page(opened.text).csrf(), "assessment": "retain_classification", "rationale": RATIONALE})
            assert response.status_code == 400
            assert "milestone has passed" in response.text
            assert db.get_latest_decision("PREVIOUS-COHORT") is None
    asyncio.run(scenario())


@pytest.mark.parametrize("kind", ["undated_automatic", "undated_unexplained", "future", "malformed", "unknown_route", "archived"])
def test_invalid_or_undocumented_intake_cannot_be_claimed_or_previewed(workspace, kind):
    changes = {"undated_automatic": {"origin": None},
               "undated_unexplained": {"origin": None, "route": "STATUS_VERIFICATION"},
               "future": {"origin": "2027-01-01"}, "malformed": {"origin": "2001-02-30"},
               "unknown_route": {"route": "FAKE_AUTHORITY"}, "archived": {"archived_training_edition": True}}[kind]
    workspace.add("UNAVAILABLE", **changes)
    async def scenario():
        async with browser() as client:
            queue = await client.get("/?view=available")
            assert workspace.contexts[-1]["claimable_documents"] == []
            before = db.verify_audit_chain()
            preview = await client.get("/documents/UNAVAILABLE/preview")
            result = await client.post("/documents/UNAVAILABLE/claim", data={"csrf_token": Page(queue.text).csrf(), "intent": "start"})
            assert preview.status_code == 404 and result.status_code in {404, 409}
            assert "SOURCE-UNAVAILABLE" not in preview.text + result.text
            assert db.get_document("UNAVAILABLE")["assigned_to"] is None
            assert db.verify_audit_chain() == before
    asyncio.run(scenario())


@pytest.mark.parametrize("record_id,assessment", [
    ("SPECIAL", "declassify_without_redactions"), ("SPECIAL", "retain_classification"),
    ("SPECIAL", "declassify_with_redactions"), ("VERIFY", "declassify_without_redactions"),
    ("VERIFY", "retain_classification"), ("RELEASE", "declassify_without_redactions"),
    ("RELEASE", "retain_classification"), ("FOIA", "retain_classification"), ("BACKLOG", "retain_classification"),
])
@pytest.mark.parametrize("username", ["domain-analyst", "domain-admin"])
def test_forbidden_classification_dispositions_are_atomic_for_both_roles(workspace, record_id, assessment, username):
    add_tracks(workspace)
    db.claim_document(record_id, workspace.analyst["id"], workspace.tokens[workspace.analyst["id"]])
    async def scenario():
        async with browser(username) as client:
            page = await client.get(f"/documents/{record_id}")
            before = db.verify_audit_chain()
            document = db.get_document(record_id)
            result = await client.post(f"/documents/{record_id}/assessment", data={
                "csrf_token": Page(page.text).csrf(), "assessment": assessment, "rationale": RATIONALE,
                "redactions_json": json.dumps([{"start": 0, "end": 6, "reason": "Fictional source control requires review."}]) if assessment == "declassify_with_redactions" else "[]"})
            assert result.status_code == 400 and "text/html" in result.headers["content-type"]
            assert RATIONALE in result.text
            assert db.get_document(record_id) == document
            assert db.get_latest_assessment(record_id) is None and db.get_latest_decision(record_id) is None
            assert db.verify_audit_chain() == before
    asyncio.run(scenario())


@pytest.mark.parametrize("record_id,assessment,status", [
    ("VERIFY", "human_review", "awaiting_status_verification"),
    ("RELEASE", "human_review", "awaiting_access_review"),
    ("SPECIAL", "specialist_review", "awaiting_specialist"),
])
def test_nonordinary_packets_route_to_the_correct_receiving_workflow(workspace, record_id, assessment, status):
    add_tracks(workspace)
    async def scenario():
        async with browser() as client:
            page = await claim(client, record_id)
            result = await client.post(f"/documents/{record_id}/assessment", data={
                "csrf_token": Page(page.text).csrf(), "assessment": assessment, "rationale": RATIONALE})
            assert result.status_code == 303
            assert db.get_document(record_id)["status"] == status
            assert db.get_latest_decision(record_id)["action"] == assessment
            read_only = await client.get(f"/documents/{record_id}")
            assert read_only.status_code == 200 and "Read-only document tracking" in read_only.text
            assert (await client.get(f"/documents/{record_id}/review-session")).json()["can_submit"] is False
    asyncio.run(scenario())


def test_export_does_not_promote_a_candidate_or_admin_role_into_agency_authority(workspace):
    workspace.add("CANDIDATE")
    async def scenario():
        async with browser() as analyst:
            page = await claim(analyst, "CANDIDATE")
            pending = db.export_record("CANDIDATE")["nara_review_metadata"]
            assert pending["ReviewDate"] is None and pending["ReviewAgent"] is None
            response = await analyst.post("/documents/CANDIDATE/assessment", data={
                "csrf_token": Page(page.text).csrf(), "assessment": "declassify_without_redactions", "rationale": RATIONALE})
            assert response.status_code == 303
        async with browser("domain-admin") as admin:
            exported = await admin.get("/documents/CANDIDATE/export")
            assert exported.status_code == 200
            record = exported.json()
            metadata = record["nara_review_metadata"]
            assert metadata["SecurityClassification"] == metadata["PreviousSecurityClassification"] == "SECRET"
            assert metadata["ExemptReason"] == []
            assert metadata["Authority"] is None and metadata["ReviewAuthority"] is None
            assert metadata["DeclassificationDateOrEvent"] is None
            assert metadata["ReviewDate"] == "20261210" and metadata["ReviewAgent"]
            assert "candidate pending authorized determination" in metadata["ReviewAction"]
            assert record["contains_original_unredacted_text"] is True
            assert "not a sanitized release copy" in record["warning"]
            digest = record.pop("export_sha256")
            assert hashlib.sha256(db.canonical_json(record).encode()).hexdigest() == digest
            page = await admin.get("/documents/CANDIDATE")
            before, decision = db.verify_audit_chain(), db.get_latest_decision("CANDIDATE")
            forged_approval = await admin.post(f"/decisions/{decision['id']}/supervisor-review", data={
                "csrf_token": Page(page.text).csrf(), "outcome": "concur", "rationale": RATIONALE})
            assert forged_approval.status_code == 403
            assert "not an agency delegation" in forged_approval.text
            assert db.get_latest_decision("CANDIDATE") == decision
            assert db.get_document("CANDIDATE")["classification"] == "SECRET"
            assert db.verify_audit_chain() == before
    asyncio.run(scenario())


@pytest.mark.parametrize("exposure", ["claimed", "previewed", "suggestions", "answered", "attempted", "legacy_uncertainty"])
def test_exposed_sources_cannot_be_rewritten_by_a_later_bundle_refresh(workspace, exposure):
    original = workspace.add("IMMUTABLE", source_type="bundled_text_pdf")
    if exposure == "claimed":
        db.claim_document("IMMUTABLE", workspace.analyst["id"], workspace.tokens[workspace.analyst["id"]])
    elif exposure == "previewed":
        db.get_case_preview("IMMUTABLE", workspace.analyst["id"], workspace.tokens[workspace.analyst["id"]])
    elif exposure == "suggestions":
        db.record_recommendation_view("IMMUTABLE", workspace.admin["id"], workspace.tokens[workspace.admin["id"]])
    elif exposure == "legacy_uncertainty":
        with db.connection() as conn:
            conn.execute("INSERT INTO recommendation_tracking_baseline(document_id) VALUES (?)", ("IMMUTABLE",))
    else:
        fields = {"document_id": "IMMUTABLE", "excerpt": "six fictional transport sorties", "question": "How many sorties?",
                  "prompt": "Fictional local persistence fixture; no inference performed.", "model": "test-fixture", "model_revision": "none"}
        if exposure == "attempted":
            db.begin_generation_attempt(workspace.tokens[workspace.admin["id"]], **fields)
        else:
            db.record_generated_answer(workspace.tokens[workspace.admin["id"]], **fields, output="Six.", generation_settings={}, elapsed_seconds=0, request_id="no-network-fixture")
    before, stored = db.verify_audit_chain(), db.get_document("IMMUTABLE")
    if exposure in {"suggestions", "legacy_uncertainty"}:
        assert db.recommendation_in_use("IMMUTABLE") is True
    replacement = {**deepcopy(original), "body": "CHANGED SOURCE THAT MUST NEVER REPLACE AN EXPOSED EDITION", "classification": "UNCLASSIFIED"}
    assert db.refresh_bundled_demo_document(replacement) is False
    assert db.get_document("IMMUTABLE") == stored
    assert db.verify_audit_chain() == before


def catalog(workspace, numbers):
    destination = workspace.root / "catalog/data/demo_documents/pdfs"
    destination.mkdir(parents=True, exist_ok=True)
    profiles = json.loads((PDFS / "upload_profiles.json").read_text())
    selected = {f"trn_v20261212_{number:03d}.pdf": profiles[f"trn_v20261212_{number:03d}.pdf"] for number in numbers}
    for filename in selected:
        shutil.copyfile(PDFS / filename, destination / filename)
    (destination / "upload_profiles.json").write_text(json.dumps(selected))
    workspace.monkeypatch.setattr(db, "PROJECT_ROOT", destination.parents[2])
    return destination, selected


def test_seed_preserves_source_controls_and_unknown_appraisal_instead_of_coercing_them(workspace):
    _, profiles = catalog(workspace, (1, 91, 93, 96, 97, 99))
    assert db.seed_demo_documents() == len(profiles)
    for profile in profiles.values():
        stored = db.get_document(profile["record_id"])
        assert stored["markings"] == profile["markings"]
        assert stored["review_packet"] == profile["review_packet"]
        assert stored["original_classification"] == profile["original_classification"]
    assert db.get_document("IC-TRN-20261212-097")["permanent_historical_value"] is None
    assert db.export_record("IC-TRN-20261212-096")["nara_review_metadata"]["SpecialControls"] == ["TOP SECRET"]


def test_new_edition_archives_original_source_without_rebasing_body_answer_or_review_history(workspace):
    destination, profiles = catalog(workspace, (1,))
    assert db.seed_demo_documents() == 1
    original_path = destination / next(iter(profiles))
    original_pdf_hash = hashlib.sha256(original_path.read_bytes()).hexdigest()
    original = db.get_document("IC-TRN-20261212-001")
    async def scenario():
        async with browser() as client:
            page = await claim(client, "IC-TRN-20261212-001")
            answer = db.record_generated_answer(client.cookies["aegis_session"], document_id="IC-TRN-20261212-001",
                excerpt="six transport sorties", question="How many?", prompt="Persistence fixture; no model contacted.",
                model="test-fixture", model_revision="none", output="Six.", generation_settings={}, elapsed_seconds=0, request_id="archive-fixture")
            response = await client.post("/documents/IC-TRN-20261212-001/assessment", data={
                "csrf_token": Page(page.text).csrf(), "assessment": "human_review", "rationale": RATIONALE})
            assert response.status_code == 303
            assessment, decision = db.get_latest_assessment("IC-TRN-20261212-001"), db.get_latest_decision("IC-TRN-20261212-001")
            catalog(workspace, (2,))
            assert db.seed_demo_documents() == 1
            archived = db.get_document("IC-TRN-20261212-001")
            assert archived["archived_training_edition"] is True and archived["corpus_active"] is False
            for field in ("body", "content_sha256", "document_date", "classification", "original_classification", "review_packet"):
                assert archived[field] == original[field]
            assert archived["status"] == "awaiting_reviewer"
            assert db.get_latest_assessment("IC-TRN-20261212-001") == assessment
            assert db.get_latest_decision("IC-TRN-20261212-001") == decision
            assert db.get_owned_answer(client.cookies["aegis_session"], answer["id"])["excerpt"] == "six transport sorties"
            assert hashlib.sha256(original_path.read_bytes()).hexdigest() == original_pdf_hash
            opened = await client.get("/documents/IC-TRN-20261212-001")
            assert opened.status_code == 200 and "Read-only document tracking" in opened.text
            assert (await client.get("/documents/IC-TRN-20261212-001/review-session")).json()["can_submit"] is False
            available = db.list_claimable_documents(workspace.analyst)
            assert [item["id"] for item in available] == ["IC-TRN-20261212-002"]
            before = db.verify_audit_chain()
            assert db.seed_demo_documents() == 0
            assert db.verify_audit_chain() == before
    asyncio.run(scenario())


def archive_case(record_id):
    """Simulate the edition switch occurring in another server operation."""
    with db.connection() as conn:
        metadata = json.loads(conn.execute("SELECT metadata_json FROM documents WHERE id=?", (record_id,)).fetchone()[0])
        metadata.update(archived_training_edition=True, corpus_active=False)
        conn.execute("UPDATE documents SET metadata_json=? WHERE id=?", (db.canonical_json(metadata), record_id))


def generation_fields(record_id):
    return {"document_id": record_id, "excerpt": "six fictional transport sorties", "question": "How many sorties?",
            "prompt": "Local persistence fixture; no model contacted.", "model": "test-fixture", "model_revision": "none"}


def generation_counts():
    with db.connection() as conn:
        return tuple(conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
                     for table in ("generation_attempts", "generated_answers"))


@pytest.mark.parametrize("username", ["domain-analyst", "domain-admin"])
def test_archived_direct_ask_is_rejected_without_new_generation_or_audit_but_history_remains(workspace, username):
    workspace.add("ARCHIVED-ASK")
    token = workspace.tokens[workspace.analyst["id"]]
    db.claim_document("ARCHIVED-ASK", workspace.analyst["id"], token)
    historical = db.record_generated_answer(token, **generation_fields("ARCHIVED-ASK"), output="Historical fixture answer.",
        generation_settings={}, elapsed_seconds=0, request_id="historical-fixture")
    archive_case("ARCHIVED-ASK")
    calls = []
    workspace.monkeypatch.setattr(inference, "generate_answer", lambda *a, **k: calls.append("must-not-run"))
    async def scenario():
        async with browser(username) as client:
            record_page = await client.get("/documents/ARCHIVED-ASK")
            assert record_page.status_code == 200
            before, counts, source = db.verify_audit_chain(), generation_counts(), db.get_document("ARCHIVED-ASK")
            get = await client.get("/documents/ARCHIVED-ASK/ask")
            post = await client.post("/documents/ARCHIVED-ASK/ask", data={
                "csrf_token": Page(record_page.text).csrf(), "excerpt": "six fictional transport sorties", "question": "How many sorties?"})
            assert get.status_code == post.status_code == (403 if username == "domain-admin" else 404)
            assert "SOURCE-ARCHIVED-ASK" not in get.text + post.text
            assert calls == [] and generation_counts() == counts == (0, 1)
            assert db.verify_audit_chain() == before
            assert db.get_document("ARCHIVED-ASK") == source
            if username == "domain-analyst":
                answer_page = await client.get(f"/answers/{historical['id']}")
                assert answer_page.status_code == 200 and "Historical fixture answer." in answer_page.text
                saved = await client.post(f"/answers/{historical['id']}/save", data={"csrf_token": Page(answer_page.text).csrf()})
                assert saved.status_code == 303
                assert db.get_owned_answer(client.cookies["aegis_session"], historical["id"])["saved_at"]
                assert generation_counts() == (0, 1)
    asyncio.run(scenario())


@pytest.mark.parametrize("unavailable", ["archived", "invalid_intake"])
def test_generation_db_writes_recheck_intake_transactionally_without_partial_rows_or_audit(workspace, unavailable):
    workspace.add("NO-GENERATION")
    token = workspace.tokens[workspace.analyst["id"]]
    db.claim_document("NO-GENERATION", workspace.analyst["id"], token)
    if unavailable == "archived":
        archive_case("NO-GENERATION")
    else:
        with db.connection() as conn:
            conn.execute("UPDATE documents SET document_date='2027-01-01' WHERE id='NO-GENERATION'")
    before, source = db.verify_audit_chain(), db.get_document("NO-GENERATION")
    with pytest.raises(LookupError):
        db.begin_generation_attempt(token, **generation_fields("NO-GENERATION"))
    assert generation_counts() == (0, 0) and db.verify_audit_chain() == before
    with pytest.raises(LookupError):
        db.record_generated_answer(token, **generation_fields("NO-GENERATION"), output="Must not be persisted.",
            generation_settings={}, elapsed_seconds=0, request_id="rejected-fixture")
    assert generation_counts() == (0, 0) and db.verify_audit_chain() == before
    assert db.get_document("NO-GENERATION") == source


def test_archive_during_mock_inference_cancels_the_journal_and_discards_output(workspace):
    workspace.add("INFLIGHT")
    configured = replace(main.settings, vllm_base_url="http://127.0.0.1:8001/v1", vllm_api_key="local-fixture-no-network")
    workspace.monkeypatch.setattr(main, "settings", configured)
    workspace.monkeypatch.setattr(db, "settings", configured)
    calls = []

    def archive_during_model(excerpt, question, *, config):
        calls.append((excerpt, question))
        with db.connection() as conn:
            pending = dict(conn.execute("SELECT * FROM generation_attempts").fetchone())
        assert pending["status"] == "pending" and pending["answer_id"] is None
        archive_case("INFLIGHT")
        return SimpleNamespace(prompt=db.canonical_json(inference.validate_model_input(excerpt, question)),
            model=config.vllm_model, model_revision=config.vllm_model_revision,
            output="MUST-DISCARD-ARCHIVED-MODEL-OUTPUT", generation_settings={"test_double": True},
            elapsed_seconds=0, request_id="archive-during-fixture")

    workspace.monkeypatch.setattr(inference, "generate_answer", archive_during_model)
    async def scenario():
        async with browser() as client:
            await claim(client, "INFLIGHT")
            page = await client.get("/documents/INFLIGHT/ask")
            assert page.status_code == 200
            before_body = db.get_document("INFLIGHT")["body"]
            result = await client.post("/documents/INFLIGHT/ask", data={
                "csrf_token": Page(page.text).csrf(), "excerpt": "six fictional transport sorties", "question": "How many sorties?"})
            assert result.status_code == 404
            assert "MUST-DISCARD-ARCHIVED-MODEL-OUTPUT" not in result.text
            assert len(calls) == 1 and generation_counts() == (1, 0)
            attempt = db.list_generation_attempts(client.cookies["aegis_session"])[0]
            assert attempt["status"] == "cancelled" and attempt["finished_at"]
            assert attempt["answer_id"] is None and attempt["error_code"] is None
            assert db.get_document("INFLIGHT")["body"] == before_body
            events = db.list_audit_events()
            assert not any(event["event_type"] == "ANSWER_GENERATED" for event in events)
            assert "MUST-DISCARD-ARCHIVED-MODEL-OUTPUT" not in db.canonical_json(events)
            assert db.verify_audit_chain()["valid"] is True
    asyncio.run(scenario())
