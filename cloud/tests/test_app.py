from __future__ import annotations

from datetime import UTC, datetime
import re

from fastapi.testclient import TestClient

from app import db
from app.main import _disposition_scores, app
from app.policy import evaluate_document


CSRF_PATTERN = re.compile(r'name="csrf_token" value="([^"]+)"')


def _csrf(html: str) -> str:
    match = CSRF_PATTERN.search(html)
    assert match, "CSRF token not found in response"
    return match.group(1)


def _login(client: TestClient, username: str = "analyst", password: str = "analyst-demo-2026"):
    page = client.get("/login")
    response = client.post(
        "/login",
        data={"username": username, "password": password, "csrf_token": _csrf(page.text)},
        follow_redirects=True,
    )
    assert response.status_code == 200
    assert "<title>Review queue" in response.text
    if username == "analyst":
        user = db.get_user(username)
        token = client.cookies.get("aegis_session")
        for document in db.list_claimable_documents(user):
            db.claim_document(document["id"], user["id"], token)
    return client.get("/")


def test_health_reports_no_external_ai_and_valid_audit():
    with TestClient(app) as client:
        response = client.get("/healthz")
        assert response.status_code == 200
        assert response.json()["external_ai"] is False
        assert response.json()["audit_chain_valid"] is True


def test_initial_recommendation_routes_and_loads_next_document():
    with TestClient(app) as client:
        _login(client)
        document = next(item for item in db.list_documents() if not item["equity_agencies"] and item["review_type"] == "AUTOMATIC" and item["status"] == "new")
        page = client.get(f"/documents/{document['id']}")
        assert page.status_code == 200
        assert "Recommend a disposition" in page.text
        assert "Guidance-engine support" not in page.text

        response = client.post(
            f"/documents/{document['id']}/assessment",
            data={
                "assessment": "human_review",
                "rationale": "Key authority and equity metadata should be checked before any determination.",
                "csrf_token": _csrf(page.text),
            },
            follow_redirects=False,
        )
        assert response.status_code == 303
        assert response.headers["location"] != f"/documents/{document['id']}"
        assert db.get_document(document["id"])["status"] == "awaiting_reviewer"
        assert db.get_latest_decision(document["id"])["action"] == "human_review"
        tracked = client.get(f"/documents/{document['id']}")
        assert "Analyst recommendation submitted" in tracked.text
        assert "Read-only document tracking" in tracked.text
        assert "The receiving authority must apply the process and authority for this document" in tracked.text
        assert "the platform does not approve a declassification, exemption or release" in tracked.text
        assert "Record candidate disposition" not in tracked.text


def test_state_changing_request_rejects_bad_csrf():
    with TestClient(app) as client:
        _login(client)
        document = next(item for item in db.list_documents() if item["status"] == "new")
        response = client.post(
            f"/documents/{document['id']}/assessment",
            data={
                "assessment": "human_review",
                "rationale": "This rationale is sufficiently long for validation.",
                "csrf_token": "invalid",
            },
        )
        assert response.status_code == 403


def test_internal_recommendation_does_not_clear_external_equities():
    with TestClient(app) as client:
        _login(client)
        documents = db.list_documents()
        no_equity = next(item for item in documents if item["status"] == "new" and not item["equity_agencies"] and item["review_type"] == "AUTOMATIC")
        with_equity = next(item for item in documents if item["status"] == "new" and item["equity_agencies"] and item["review_type"] == "AUTOMATIC")

        ordinary_page = client.get(f"/documents/{no_equity['id']}?show_recommendation=1")
        assert "Refer to external agency" not in ordinary_page.text
        assert 'id="add-redaction" type="button" hidden' in ordinary_page.text
        assert 'id="analyst-redaction-tools" hidden' in ordinary_page.text
        analyst_form = ordinary_page.text.split('id="assessment-form"', 1)[1].split("</form>", 1)[0]
        expected_order = [
            "Declassify without redactions",
            "Declassify with redactions",
            "Retain classification",
            "Specialist review",
            "Insufficient information",
        ]
        assert [analyst_form.index(label) for label in expected_order] == sorted(
            analyst_form.index(label) for label in expected_order
        )
        assert "% confidence" not in ordinary_page.text
        assert "What still needs checking" in ordinary_page.text

        equity_page = client.get(f"/documents/{with_equity['id']}?show_recommendation=1")
        assert "Refer to external agency" not in equity_page.text
        assert "External equities require coordinated review" in equity_page.text
        assert "does not close an equity, create a referral postponement or authorize release" in equity_page.text
        assert "AI suggested disposition" in equity_page.text
        assert "Separate process and authority checks" in equity_page.text
        assert "Exact age eligibility" not in equity_page.text
        assert "Do not refer this other-agency" not in equity_page.text

        submitted = client.post(
            f"/documents/{with_equity['id']}/assessment",
            data={
                "assessment": "declassify_without_redactions",
                "rationale": "The analyst recommends declassification before internal DoD adjudication and later equity routing.",
                "csrf_token": _csrf(equity_page.text),
            },
            follow_redirects=False,
        )
        assert submitted.status_code == 303
        assert db.get_document(with_equity["id"])["status"] == "awaiting_reviewer"
        assert db.get_latest_decision(with_equity["id"])["action"] == "declassify_candidate"
        tracked = client.get(f"/documents/{with_equity['id']}")
        assert "Awaiting internal DoD reviewer" in tracked.text
        assert "Coordinated external-equity review" in tracked.text
        assert "The prototype&#39;s next internal step does not close these equities" in tracked.text or "The prototype's next internal step does not close these equities" in tracked.text

        export_attempt = client.get(f"/documents/{no_equity['id']}/export")
        assert export_attempt.status_code == 403


def test_equity_referral_keeps_unresolved_authority_visible_without_suggesting_clearance():
    scores = _disposition_scores(
        {
            "recommendation": "REFER",
            "candidate_disposition": "REFER",
            "unresolved_questions": ["External equity requires later routing."],
        },
        [],
        ["Department of State"],
    )
    suggestion = max(scores, key=lambda item: item["score"])
    assert suggestion["label"] == "Insufficient information"
    assert suggestion["score"] > max(item["score"] for item in scores if item is not suggestion)
    assert "coordinated review" in suggestion["rationale"]
    assert "not authority to clear another agency" in suggestion["rationale"]


def test_analyst_can_recommend_retaining_classification():
    with TestClient(app) as client:
        _login(client)
        document = {
            "id": "TEST-WEB-RETENTION-CURRENT", "title": "Fictional current planning request",
            "body": "A wholly fictional current planning assumption requires originator verification.",
            "document_date": f"{datetime.now(UTC).year - 5}-01-01", "classification": "SECRET",
            "original_classification": "SECRET", "markings": ["SECRET"], "equity_agencies": [],
            "review_type": "MANDATORY_DECLASSIFICATION_REVIEW", "permanent_historical_value": True,
            "retention_recommended": True, "retention_rationale": "The fictional current assumption requires a supported authority review.",
            "review_packet": {"route": "MANDATORY_DECLASSIFICATION_REVIEW", "received": datetime.now(UTC).date().isoformat()},
            "source_type": "synthetic", "synthetic": True,
        }
        db.insert_document(document)
        db.save_recommendation(document["id"], evaluate_document(db.get_document(document["id"])).to_dict())
        actor = db.get_user("analyst")
        db.claim_document(document["id"], actor["id"], client.cookies["aegis_session"])
        page = client.get(f"/documents/{document['id']}?show_recommendation=1")
        assert "Retain classification" in page.text
        assert document["retention_rationale"] in page.text
        response = client.post(
            f"/documents/{document['id']}/assessment",
            data={
                "assessment": "retain_classification",
                "rationale": "The identified current vulnerability supports continued classification pending independent concurrence.",
                "csrf_token": _csrf(page.text),
            },
            follow_redirects=False,
        )
        assert response.status_code == 303
        assert db.get_document(document["id"])["status"] == "awaiting_supervisor"
        assert db.get_latest_decision(document["id"])["action"] == "continue_withholding"


def test_analyst_cannot_open_global_audit_view():
    with TestClient(app) as client:
        _login(client)
        response = client.get("/audit")
        assert response.status_code == 403


def test_queue_includes_plain_text_document_summaries():
    with TestClient(app) as client:
        _login(client)
        response = client.get("/")
        assert response.status_code == 200
        assert "<th>Summary</th>" in response.text
        assert 'data-sort="summary"' not in response.text
        assert "regional mobility assessment" in response.text


def test_guidance_page_renders_only_locally_hosted_dod_sources():
    with TestClient(app) as client:
        _login(client)
        response = client.get("/guidance")
        assert response.status_code == 200
        assert "DoD Information Security Program: Overview, Classification, and Declassification" in response.text
        assert "Synthetic training aid" in response.text
        assert "DoD declassification guidance library" not in response.text
        assert "Authority limitation" not in response.text
        assert "Open local copy" not in response.text
        assert "/guidance/read/DODM-5200.01-V1-CH3" in response.text
        reader = client.get("/guidance/files/dodm_5200_01_volume_1_change_3_demonstration_reader.html")
        assert reader.status_code == 200
        assert "Supporting reference publication" in reader.text
        assert '<iframe class="publication-pdf"' in reader.text
        local_copy = client.get("/guidance/files/dod_synthetic_declassification_analyst_desk_guide.html")
        assert local_copy.status_code == 200
        assert "SYNTHETIC DEMONSTRATION AID" in local_copy.text


def test_downstream_case_is_read_only_in_initial_analyst_build():
    db.init_database()
    db.seed_demo_users()
    document = {
        "id": "TEST-WEB-SUPERVISOR",
        "title": "Synthetic web supervisor gate",
        "text": "Synthetic training content used only to verify a second-person workflow gate.",
        "document_date": "2001-01-01",
        "classification": "CONFIDENTIAL",
        "original_classification": "CONFIDENTIAL",
        "originating_agency": "TEST",
        "equity_agencies": [],
        "markings": [],
        "permanent_historical_value": True,
        "review_type": "AUTOMATIC",
        "content_signals": [],
        "release_review": {"completed": False},
        "source_type": "synthetic",
    }
    db.insert_document(document)
    stored = db.get_document(document["id"])
    db.save_recommendation(document["id"], evaluate_document(stored).to_dict())
    analyst = db.get_user("analyst")
    assert analyst
    db.save_assessment(
        document["id"],
        analyst,
        "human_review",
        "The analyst records a specific synthetic baseline before guidance support appears.",
    )
    db.save_decision(
        document["id"],
        analyst,
        "continue_withholding",
        "The synthetic case asserts continuing harm solely to verify supervisor workflow presentation.",
        [],
        [],
    )

    with TestClient(app) as client:
        _login(client, "supervisor", "supervisor-demo-2026")
        response = client.get(f"/documents/{document['id']}")
        assert response.status_code == 200
        assert "Analyst recommendation submitted" in response.text
        assert "Read-only document tracking" in response.text
        assert "Tracking only" in response.text
        assert "Record supervisor review" not in response.text


def test_upload_allows_classified_marking_only_as_synthetic_scenario():
    with TestClient(app) as client:
        _login(client)
        page = client.get("/upload")
        base_data = {
            "title": "Synthetic uploaded scenario",
            "document_date": "2001-05-05",
            "classification": "SECRET",
            "original_classification": "SECRET",
            "originating_agency": "STATE",
            "reviewing_agency": "STATE",
            "equity_agencies": "STATE",
            "review_type": "AUTOMATIC",
            "permanent_historical_value": "true",
            "prior_declassification_status": "NONE",
            "attestation": "accepted",
            "csrf_token": _csrf(page.text),
        }
        rejected = client.post(
            "/upload",
            data={**base_data, "handling_status": "UNCLASSIFIED"},
            files={"file": ("scenario.txt", b"Synthetic scenario with no real operational facts.", "text/plain")},
        )
        assert rejected.status_code == 400
        assert "may be simulated only" in rejected.text

        accepted = client.post(
            "/upload",
            data={**base_data, "handling_status": "SANITIZED-SYNTHETIC"},
            files={"file": ("scenario.txt", b"Synthetic scenario with no real operational facts.", "text/plain")},
            follow_redirects=False,
        )
        assert accepted.status_code == 303
        document_id = accepted.headers["location"].rsplit("/", 1)[-1]
        stored = db.get_document(document_id)
        assert stored["source_handling_status"] == "SANITIZED-SYNTHETIC"
        assert stored["classification"] == "SECRET"
        assert stored["synthetic"] is True
        events = db.list_audit_events(object_id=document_id)
        generated = next(event for event in events if event["event_type"] == "RECOMMENDATION_GENERATED")
        assert generated["details"]["ruleset_digest"]
        assert generated["details"]["input_digest"]
        assert generated["details"]["evaluation_digest"]


def test_upload_preserves_separate_release_review_and_segregability():
    with TestClient(app) as client:
        _login(client)
        page = client.get("/upload")
        response = client.post(
            "/upload",
            data={
                "title": "Synthetic privacy redaction scenario",
                "document_date": "2001-06-30",
                "handling_status": "SANITIZED-SYNTHETIC",
                "classification": "CONFIDENTIAL",
                "original_classification": "CONFIDENTIAL",
                "originating_agency": "DEPARTMENT OF DEFENSE",
                "reviewing_agency": "DEPARTMENT OF DEFENSE",
                "equity_agencies": "DEPARTMENT OF STATE",
                "review_type": "AUTOMATIC",
                "permanent_historical_value": "true",
                "prior_declassification_status": "NONE",
                "state_equity": "true",
                "equity_review_complete": "true",
                "release_review_completed": "true",
                "release_withholding_authorities": "5 U.S.C. 552(b)(6) personal privacy (synthetic scenario)",
                "release_segregable": "true",
                "attestation": "accepted",
                "csrf_token": _csrf(page.text),
            },
            files={
                "file": (
                    "privacy.txt",
                    b"Synthetic roster with placeholder personal fields only.",
                    "text/plain",
                )
            },
            follow_redirects=False,
        )
        assert response.status_code == 303
        document_id = response.headers["location"].rsplit("/", 1)[-1]
        recommendation = db.get_recommendation(document_id)["result"]
        assert recommendation["candidate_disposition"] == "CANDIDATE_RELEASE_WITH_REDACTIONS"
        assert recommendation["release_status"] == "CANDIDATE_FOR_RELEASE_WITH_REDACTIONS"
