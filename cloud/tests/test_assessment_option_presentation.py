"""The visible recommendation choices match the actual per-record guardrails."""
from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from html.parser import HTMLParser

import httpx

from app import db, main
from app.declassification import assessment_block_reason
from app.settings import Settings


AS_OF = "2026-12-12"
ORDINARY = {"declassify_without_redactions", "declassify_with_redactions", "retain_classification"}
CASES = {1: set(), 71: set(), 82: set(), 81: {"retain_classification"},
         61: {"retain_classification"}, 63: {"retain_classification"},
         91: ORDINARY, 97: ORDINARY}


class Page(HTMLParser):
    def __init__(self, html):
        super().__init__(convert_charrefs=True)
        self.radios = {}
        self.ids = set()
        self.notices = []
        self.csrf = None
        self.feed(html)

    def handle_starttag(self, tag, attributes):
        attrs = dict(attributes)
        if attrs.get("id"):
            self.ids.add(attrs["id"])
        if tag == "input" and attrs.get("name") == "assessment":
            self.radios[attrs["value"]] = attrs
        if tag == "input" and attrs.get("name") == "csrf_token":
            self.csrf = attrs["value"]
        if tag == "details" and attrs.get("class") == "assessment-restrictions":
            self.notices.append(attrs)


class ReviewDate(datetime):
    @classmethod
    def now(cls, tz=None):
        value = cls(2026, 12, 12, 12, tzinfo=UTC)
        return value if tz else value.replace(tzinfo=None)


def test_actual_corpus_choices_are_visible_disabled_only_when_blocked_and_history_stays_readonly(tmp_path, monkeypatch):
    config = Settings(environment="cloud", demo_mode=False, secure_cookies=False,
                      database_path=tmp_path / "options.db", vllm_base_url="", vllm_api_key="")
    monkeypatch.setattr(db, "settings", config)
    monkeypatch.setattr(main, "settings", config)
    monkeypatch.setattr(main, "datetime", ReviewDate)
    db.init_database()
    admin = db.create_admin("option-presentation-admin", "disposable-option-presentation-password")
    token = db.create_session(admin["id"])[0]
    db.seed_demo_documents()

    async def scenario():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app),
                                     base_url="http://testserver", follow_redirects=False) as client:
            client.cookies.set("aegis_session", token)
            for number, expected in CASES.items():
                document_id = f"IC-TRN-20261212-{number:03d}"
                document = db.get_document(document_id)
                computed = {key for key in main.ASSESSMENT_LABELS
                            if assessment_block_reason(document, key, AS_OF)}
                assert computed == expected, document_id
                response = await client.get(f"/documents/{document_id}")
                assert response.status_code == 200
                page = Page(response.text)
                assert set(page.radios) == set(main.ASSESSMENT_LABELS), document_id
                disabled = {value for value, attrs in page.radios.items() if "disabled" in attrs}
                assert disabled == expected, document_id
                assert bool(page.notices) == bool(expected), document_id
                for value, attrs in page.radios.items():
                    assert "checked" not in attrs
                    if value in expected:
                        assert attrs.get("aria-describedby") in page.ids
                        assert assessment_block_reason(document, value, AS_OF) in response.text
                assert db.get_latest_assessment(document_id) is None

            # A stale nonempty restrictions map cannot create a notice when the
            # actual rendered option list contains no unavailable choices.
            original = main._context
            def stale_map(*args, **kwargs):
                result = original(*args, **kwargs)
                if result.get("document", {}).get("id") == "IC-TRN-20261212-001":
                    result["assessment_restrictions"] = {"retain_classification": "Stale restriction must not be shown"}
                return result
            with monkeypatch.context() as local:
                local.setattr(main, "_context", stale_map)
                response = await client.get("/documents/IC-TRN-20261212-001")
                assert not Page(response.text).notices
                assert "Stale restriction must not be shown" not in response.text

            # Error redisplay must not preselect a formerly chosen blocked value.
            initial = await client.get("/documents/IC-TRN-20261212-081")
            rejected = await client.post("/documents/IC-TRN-20261212-081/assessment", data={
                "csrf_token": Page(initial.text).csrf, "assessment": "retain_classification",
                "rationale": "A disposable attempted choice must still pass the actual authority guard."})
            assert rejected.status_code == 400
            blocked = Page(rejected.text).radios["retain_classification"]
            assert "disabled" in blocked and "checked" not in blocked
            assert db.get_latest_assessment("IC-TRN-20261212-081") is None

            # A saved human recommendation is displayed as history, not as a
            # disabled editable radio selection.
            initial = await client.get("/documents/IC-TRN-20261212-001")
            saved = await client.post("/documents/IC-TRN-20261212-001/assessment", data={
                "csrf_token": Page(initial.text).csrf, "assessment": "human_review",
                "rationale": "Verify the source instruction and competent authority before an official action."})
            assert saved.status_code == 303
            history = await client.get("/documents/IC-TRN-20261212-001")
            assert "assessment-form" not in Page(history.text).ids
            assert not Page(history.text).radios
            assert db.get_latest_assessment("IC-TRN-20261212-001")["assessment"] == "human_review"

    asyncio.run(scenario())
