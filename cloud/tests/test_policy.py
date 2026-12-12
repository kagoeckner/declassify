from __future__ import annotations

from copy import deepcopy
from datetime import date
import json
from pathlib import Path
import sys
import unittest


PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from app.policy import (  # noqa: E402
    AUTHORITY_DISCLAIMER,
    PolicyEngine,
    evaluate_document,
)


AS_OF = "2026-07-15"


def base_document(**overrides):
    value = {
        "id": "TEST-001",
        "title": "Synthetic unit-test record",
        "synthetic": True,
        "document_date": "1995-01-15",
        "classification": "CONFIDENTIAL",
        "original_classification": "CONFIDENTIAL",
        "review_type": "AUTOMATIC",
        "permanent_historical_value": True,
        "originating_agency": "Central Intelligence Agency",
        "reviewing_agency": "Central Intelligence Agency",
        "state_equity": False,
        "equity_review_complete": True,
        "equities": [],
        "markings": ["CONFIDENTIAL"],
        "content_signals": [],
        "prior_declassification": {"status": "NONE"},
        "release_review": {"completed": False},
        "text": "Synthetic training text only.",
    }
    value.update(overrides)
    return value


class PolicyEngineTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.engine = PolicyEngine()

    def evaluate(self, document):
        return self.engine.evaluate(document, as_of=AS_OF)

    def test_profile_explicitly_denies_final_authority(self):
        self.assertFalse(self.engine.profile["is_authorized_declassification_guide"])
        result = self.evaluate(base_document())
        self.assertEqual(result.authority_disclaimer, AUTHORITY_DISCLAIMER)
        self.assertIn("does not authorize declassification", result.authority_disclaimer)
        self.assertNotEqual(result.recommendation, "DECLASSIFIED")

    def test_every_substantive_finding_has_a_pinpoint_public_source(self):
        document = base_document(
            state_equity=True,
            equities=[{"agency": "Department of State", "equity_present": True}],
            content_signals=["royal_family_discussion"],
        )
        result = self.evaluate(document)
        self.assertGreater(len(result.findings), 0)
        for finding in result.findings:
            self.assertGreater(len(finding.sources), 0, finding.rule_id)
            for source in finding.sources:
                public_state_sources = {
                    "https://www.archives.gov/files/isoo/notices/isoo-notice-2026-03-department-of-state-referral-waiver-508.pdf",
                    "https://www.archives.gov/files/isoo/notices/department-of-state-2026-declassification-referral-waiver-508.pdf",
                }
                self.assertTrue(source.uri.startswith("/guidance/files/") or source.uri in public_state_sources, finding.rule_id)
                self.assertTrue(source.page, finding.rule_id)
                self.assertTrue(source.section, finding.rule_id)

    def test_same_input_and_as_of_date_are_reproducible(self):
        document = base_document()
        first = self.evaluate(document)
        second = self.evaluate(deepcopy(document))
        self.assertEqual(first.to_dict(), second.to_dict())
        self.assertEqual(len(first.input_digest), 64)
        self.assertEqual(len(first.ruleset_digest), 64)
        self.assertEqual(len(first.evaluation_digest), 64)

    def test_convenience_api_returns_result_with_json_serializable_dict(self):
        result = evaluate_document(base_document(), as_of=AS_OF)
        self.assertEqual(result.recommendation, "REVIEW_FOR_DECLASSIFICATION")
        self.assertIsInstance(result.to_dict(), dict)
        value = result.to_dict()
        self.assertEqual(value["engine_version"], "public-demo-policy/2026.12.11")
        self.assertTrue(value["rationale"])
        self.assertIn("citation", value["findings"][0])
        json.dumps(value)

    def test_text_is_not_used_as_an_implicit_content_classifier(self):
        document = base_document(
            text=(
                "The prose mentions a royal family, a confidential source, RD, and a treaty, "
                "but no trained reviewer applied those metadata signals."
            )
        )
        result = self.evaluate(document)
        self.assertEqual(result.recommendation, "REVIEW_FOR_DECLASSIFICATION")
        self.assertEqual(result.state_referral_status, "NOT_APPLICABLE_NO_STATE_EQUITY")
        self.assertFalse(result.referrals)

    def test_new_edition_signal_requires_exact_historical_source_evidence(self):
        text="A fictional liaison official described a royal family discussion."
        quote="royal family discussion"
        start=text.index(quote)
        packet={"evidence_schema_version":1,"source_page_ranges":[
            {"page":1,"start":0,"end":len(text),"source_role":"historical_source"}],
            "evidence_items":[{"field":"content_signals","value":"royal_family_discussion",
                "quote":quote,"start":start,"end":start+len(quote),"source_page":1,"source_role":"historical_source"}]}
        value=base_document(text=text,state_equity=True,content_signals=["royal_family_discussion"],review_packet=packet)
        valid=self.evaluate(value)
        self.assertEqual(valid.recommendation,"REFER")
        self.assertEqual(valid.content_signal_evidence[0]["quote"],quote)
        packet["evidence_items"][0]["quote"]="invented source quotation"
        invalid=self.evaluate(value)
        self.assertEqual(invalid.recommendation,"HUMAN_REVIEW_REQUIRED")
        self.assertFalse(invalid.content_signal_evidence)
        self.assertTrue(any("does not match" in item for item in invalid.unresolved_questions))

    def test_review_packet_prose_cannot_substantiate_a_historical_content_signal(self):
        text="A simulated reviewer wrote royal family discussion as an intake tag."
        quote="royal family discussion";start=text.index(quote)
        value=base_document(text=text,state_equity=True,content_signals=["royal_family_discussion"],
            review_packet={"requires_content_signal_evidence":True,"content_signal_evidence":[
                {"signal":"royal_family_discussion","quote":quote,"start":start,"end":start+len(quote),"source_page":3,"source_role":"review_packet"}]})
        result=self.evaluate(value)
        self.assertEqual(result.recommendation,"HUMAN_REVIEW_REQUIRED")
        self.assertFalse(result.content_signal_evidence)

    def test_2006_confidential_state_equity_uses_explicit_waiver_example(self):
        document = base_document(
            document_date="2006-12-31",
            review_type="MANDATORY_DECLASSIFICATION_REVIEW",
            state_equity=True,
            equities=[{"agency": "Department of State", "equity_present": True}],
        )
        result = self.evaluate(document)
        self.assertEqual(result.state_referral_status, "NOT_REQUIRED_WAIVER")
        self.assertFalse(result.referrals)
        self.assertIn(
            "STATE-WAIVE-CONFIDENTIAL-SBU-2006",
            {finding.rule_id for finding in result.findings},
        )

    def test_2006_sbu_state_record_executes_do_not_refer_example(self):
        document = base_document(
            document_date="2006-04-01",
            classification="SBU",
            original_classification="SBU",
            review_type="FOIA",
            state_equity=True,
            equities=[{"agency": "Department of State", "equity_present": True}],
        )
        result = self.evaluate(document)
        self.assertEqual(result.recommendation, "NO_DECLASSIFICATION_REQUIRED")
        self.assertEqual(result.state_referral_status, "NOT_REQUIRED_WAIVER")
        self.assertIn(
            "STATE-WAIVE-CONFIDENTIAL-SBU-2006",
            {finding.rule_id for finding in result.findings},
        )

    def test_refer_exception_overrides_1976_or_earlier_example(self):
        document = base_document(
            document_date="1972-03-04",
            classification="SECRET",
            original_classification="SECRET",
            state_equity=True,
            equities=[{"agency": "Department of State", "equity_present": True}],
            content_signals=["royal_family_discussion"],
        )
        result = self.evaluate(document)
        self.assertEqual(result.recommendation, "REFER")
        self.assertEqual(result.state_referral_status, "REQUIRED_EXCEPTION")
        self.assertEqual([route.agency for route in result.referrals], ["Department of State"])
        ids = {finding.rule_id for finding in result.findings}
        self.assertIn("STATE-REFER-ROYAL-FAMILY", ids)
        self.assertNotIn("STATE-WAIVE-PRE-1977", ids)

    def test_exact_protect_marking_is_a_state_confidential_source_trigger(self):
        document = base_document(
            document_date="1960-01-01",
            state_equity=True,
            equities=[{"agency": "Department of State", "equity_present": True}],
            markings=["CONFIDENTIAL (Protect)"],
        )
        result = self.evaluate(document)
        self.assertEqual(result.state_referral_status, "REQUIRED_EXCEPTION")
        self.assertIn(
            "STATE-REFER-CONFIDENTIAL-SOURCE",
            {finding.rule_id for finding in result.findings},
        )

    def test_each_state_refer_signal_routes_to_state(self):
        cases = [
            "state_confidential_source",
            "candid_foreign_official_long_term",
            "nuclear_nonproliferation_policy_negotiation",
            "treaty_or_agreement_in_force",
            "nato_policy_diplomatic",
            "nuclear_weapon_placement_policy",
            "nuclear_weapon_movement_policy",
        ]
        for signal in cases:
            with self.subTest(signal=signal):
                document = base_document(
                    document_date="1970-01-01",
                    state_equity=True,
                    equities=[
                        {"agency": "Department of State", "equity_present": True}
                    ],
                    content_signals=[signal],
                )
                result = self.evaluate(document)
                self.assertEqual(result.state_referral_status, "REQUIRED_EXCEPTION")
                self.assertIn("Department of State", [r.agency for r in result.referrals])

    def test_technical_nuclear_information_routes_to_declared_equity_not_state(self):
        document = base_document(
            state_equity=True,
            technical_equity_agency="Department of Energy",
            equities=[
                {"agency": "Department of State", "equity_present": True},
                {
                    "agency": "Department of Energy",
                    "equity_present": True,
                    "waiver_applies": True,
                },
            ],
            content_signals=["nuclear_nonproliferation_technical"],
        )
        result = self.evaluate(document)
        self.assertEqual(result.state_referral_status, "ROUTED_TO_OTHER_EQUITY")
        self.assertIn("Department of Energy", [route.agency for route in result.referrals])
        self.assertNotIn("Department of State", [route.agency for route in result.referrals])

    def test_technical_route_without_named_equity_falls_back_to_human(self):
        document = base_document(
            state_equity=True,
            equities=[{"agency": "Department of State", "equity_present": True}],
            content_signals=["nuclear_nonproliferation_technical"],
        )
        result = self.evaluate(document)
        self.assertEqual(result.recommendation, "HUMAN_REVIEW_REQUIRED")
        self.assertTrue(
            any("technical agency" in question for question in result.unresolved_questions)
        )

    def test_nato_military_information_routes_to_department_of_war_not_state(self):
        document = base_document(
            state_equity=True,
            equities=[{"agency": "Department of State", "equity_present": True}],
            content_signals=["nato_military_defense"],
        )
        result = self.evaluate(document)
        self.assertEqual(result.state_referral_status, "ROUTED_TO_OTHER_EQUITY")
        self.assertEqual([route.agency for route in result.referrals], ["Department of War"])

    def test_post_2006_state_equity_is_outside_waiver_and_referred(self):
        document = base_document(
            document_date="2010-05-01",
            review_type="MANDATORY_DECLASSIFICATION_REVIEW",
            state_equity=True,
            equities=[{"agency": "Department of State", "equity_present": True}],
        )
        result = self.evaluate(document)
        self.assertEqual(result.state_referral_status, "REQUIRED_OUTSIDE_WAIVER")
        self.assertIn("Department of State", [route.agency for route in result.referrals])

    def test_unresolved_1990_secret_state_case_is_not_silently_waived(self):
        document = base_document(
            document_date="1990-01-01",
            classification="SECRET",
            original_classification="SECRET",
            state_equity=True,
            equities=[{"agency": "Department of State", "equity_present": True}],
        )
        result = self.evaluate(document)
        self.assertEqual(result.state_referral_status, "HUMAN_REVIEW_REQUIRED")
        self.assertEqual(result.recommendation, "HUMAN_REVIEW_REQUIRED")
        self.assertTrue(result.unresolved_questions)

    def test_external_equity_route_does_not_require_release_concurrence_at_initial_stage(self):
        document = base_document(
            classification="TS/SCI",
            original_classification="TS/SCI",
            originating_agency="National Security Agency",
            other_agency_record=True,
            state_equity=True,
            equities=[
                {"agency": "Department of State", "equity_present": True},
                {
                    "agency": "National Security Agency",
                    "equity_present": True,
                    "referral_required": True,
                },
            ],
        )
        result = self.evaluate(document)
        self.assertEqual(result.state_referral_status, "HUMAN_REVIEW_REQUIRED")
        self.assertNotIn("Department of State", [route.agency for route in result.referrals])
        self.assertIn("National Security Agency", [route.agency for route in result.referrals])
        self.assertEqual(result.recommendation, "REFER")
        self.assertNotIn("release concurrence", " ".join(f.explanation for f in result.findings).lower())

    def test_prior_full_declassification_closes_declassification_referrals(self):
        document = base_document(
            state_equity=True,
            equity_review_complete=False,
            equities=[{"agency": "Department of State", "equity_present": True}],
            prior_declassification={"status": "FULL"},
            release_review={"completed": True, "nonclassification_withholdings": []},
        )
        result = self.evaluate(document)
        self.assertEqual(result.recommendation, "NO_DECLASSIFICATION_REQUIRED")
        self.assertEqual(
            result.state_referral_status, "NOT_REQUIRED_PREVIOUSLY_DECLASSIFIED"
        )
        self.assertFalse(result.referrals)
        self.assertTrue(result.release_candidate)

    def test_prior_partial_no_remaining_state_equity_needs_no_state_referral(self):
        document = base_document(
            state_equity=True,
            equities=[{"agency": "Department of State", "equity_present": True}],
            prior_declassification={
                "status": "PARTIAL",
                "remaining_state_equity": False,
            },
        )
        result = self.evaluate(document)
        self.assertEqual(
            result.state_referral_status,
            "NOT_REQUIRED_NO_REMAINING_STATE_EQUITY",
        )

    def test_rd_marking_dominates_other_paths_and_routes_to_doe(self):
        document = base_document(markings=["SECRET//RD"])
        result = self.evaluate(document)
        self.assertEqual(result.recommendation, "SPECIALIST_REVIEW")
        self.assertIsNone(result.declassification_candidate)
        self.assertIn("Department of Energy", [route.agency for route in result.referrals])
        ids = {finding.rule_id for finding in result.findings}
        self.assertIn("ATOMIC-RD-FRD-EXCLUDE", ids)

    def test_potential_unmarked_rd_frd_also_routes_to_doe(self):
        result = self.evaluate(
            base_document(content_signals=["potential_unmarked_rd_frd"])
        )
        self.assertEqual(result.recommendation, "SPECIALIST_REVIEW")
        self.assertIn("Department of Energy", [route.agency for route in result.referrals])

    def test_recorded_doe_removal_clears_rd_frd_gate_but_not_other_rules(self):
        document = base_document(
            markings=["SECRET//FRD"],
            rd_frd_designation_removed_by_doe=True,
        )
        result = self.evaluate(document)
        self.assertEqual(result.recommendation, "REVIEW_FOR_DECLASSIFICATION")
        self.assertNotIn("Department of Energy", [route.agency for route in result.referrals])

    def test_explicit_other_agency_referral_is_independent_of_state_waiver(self):
        document = base_document(
            equities=[
                {
                    "agency": "National Security Agency",
                    "equity_present": True,
                    "referral_required": True,
                }
            ]
        )
        result = self.evaluate(document)
        self.assertEqual(result.recommendation, "REFER")
        self.assertEqual([route.agency for route in result.referrals], ["National Security Agency"])

    def test_ambiguous_other_agency_equity_requires_human_review(self):
        document = base_document(
            equities=[{"agency": "National Security Agency", "equity_present": True}]
        )
        result = self.evaluate(document)
        self.assertEqual(result.recommendation, "HUMAN_REVIEW_REQUIRED")
        self.assertTrue(any("National Security Agency" in q for q in result.unresolved_questions))

    def test_incomplete_equity_identification_requires_human_review(self):
        result = self.evaluate(base_document(equity_review_complete=False))
        self.assertEqual(result.recommendation, "HUMAN_REVIEW_REQUIRED")
        self.assertEqual(
            result.screening_confidence,
            "DETERMINISTIC_MATCH_WITH_INCOMPLETE_METADATA",
        )

    def test_automatic_date_is_december_31_of_the_25th_year(self):
        document = base_document(document_date="2001-06-20")
        before = self.engine.evaluate(document, as_of="2026-12-30")
        on_date = self.engine.evaluate(document, as_of="2026-12-31")
        self.assertEqual(before.automatic_declassification_date, "2026-12-31")
        self.assertEqual(before.age_screen_status, "ACTIVE_AUTOMATIC_REVIEW_COHORT")
        self.assertEqual(before.recommendation, "REVIEW_FOR_DECLASSIFICATION")
        self.assertEqual(on_date.age_screen_status, "DUE_FOR_AUTOMATIC_SCREEN")
        self.assertEqual(on_date.recommendation, "REVIEW_FOR_DECLASSIFICATION")

    def test_nonpermanent_record_is_not_in_basic_automatic_population(self):
        result = self.evaluate(base_document(permanent_historical_value=False))
        self.assertEqual(result.age_screen_status, "NOT_SUBJECT_NOT_PERMANENT")
        self.assertEqual(
            result.recommendation, "NOT_ELIGIBLE_FOR_AUTOMATIC_DECLASSIFICATION"
        )
        self.assertIn("another declassification process", result.findings[-2].explanation)

    def test_sqlite_boolean_encoding_is_handled_without_truthy_guessing(self):
        eligible = self.evaluate(base_document(permanent_historical_value=1))
        ineligible = self.evaluate(base_document(permanent_historical_value=0))
        unknown = self.evaluate(base_document(permanent_historical_value=2))
        self.assertEqual(eligible.age_screen_status, "DUE_FOR_AUTOMATIC_SCREEN")
        self.assertEqual(ineligible.age_screen_status, "NOT_SUBJECT_NOT_PERMANENT")
        self.assertEqual(unknown.age_screen_status, "UNKNOWN_PERMANENT_VALUE")

    def test_mdr_does_not_use_25_year_age_as_an_eligibility_barrier(self):
        document = base_document(
            document_date="2020-01-01",
            review_type="MDR",
            permanent_historical_value=False,
        )
        result = self.evaluate(document)
        self.assertEqual(result.review_type, "MANDATORY_DECLASSIFICATION_REVIEW")
        self.assertEqual(result.age_screen_status, "OUTSIDE_AUTOMATIC_SCREEN")
        self.assertEqual(result.recommendation, "REVIEW_FOR_DECLASSIFICATION")

    def test_guide_exemption_never_becomes_automatic_continued_classification(self):
        document = base_document(approved_guide_exemption={"id": "25X-demo"})
        result = self.evaluate(document)
        self.assertEqual(result.recommendation, "HUMAN_REVIEW_REQUIRED")
        self.assertIsNone(result.declassification_candidate)
        self.assertIn(
            "GUIDE-AUTHORIZED-REVIEWER",
            {finding.rule_id for finding in result.findings},
        )

    def test_declassification_candidate_still_requires_separate_release_review(self):
        result = self.evaluate(base_document(release_review={"completed": False}))
        self.assertTrue(result.declassification_candidate)
        self.assertIsNone(result.release_candidate)
        self.assertEqual(result.release_status, "SEPARATE_REVIEW_REQUIRED")
        self.assertEqual(result.candidate_disposition, "SEPARATE_RELEASE_REVIEW_REQUIRED")

    def test_privacy_withholding_produces_redacted_release_candidate(self):
        document = base_document(
            release_review={
                "completed": True,
                "nonclassification_withholdings": ["5 U.S.C. 552(b)(6)"],
                "segregable": True,
            }
        )
        result = self.evaluate(document)
        self.assertTrue(result.release_candidate)
        self.assertEqual(
            result.release_status, "CANDIDATE_FOR_RELEASE_WITH_REDACTIONS"
        )
        self.assertEqual(
            result.candidate_disposition, "CANDIDATE_RELEASE_WITH_REDACTIONS"
        )

    def test_release_screen_cannot_bypass_a_classification_referral(self):
        document = base_document(
            equities=[
                {
                    "agency": "National Security Agency",
                    "referral_required": True,
                }
            ],
            release_review={"completed": True, "nonclassification_withholdings": []},
        )
        result = self.evaluate(document)
        self.assertEqual(result.recommendation, "REFER")
        self.assertIsNone(result.release_candidate)
        self.assertEqual(result.release_status, "BLOCKED_PENDING_CLASSIFICATION_ACTION")

    def test_missing_critical_metadata_fails_closed_to_human_review(self):
        result = self.evaluate({"id": "INCOMPLETE"})
        self.assertEqual(result.recommendation, "HUMAN_REVIEW_REQUIRED")
        self.assertGreaterEqual(len(result.unresolved_questions), 3)

    def test_bad_as_of_date_is_rejected_instead_of_guessed(self):
        with self.assertRaises(ValueError):
            self.engine.evaluate(base_document(), as_of="July sometime")

    def test_all_synthetic_demo_documents_match_their_expected_screening(self):
        demo_dir = PROJECT_ROOT / "data" / "demo_documents"
        paths = sorted(demo_dir.glob("*.json"))
        self.assertGreaterEqual(len(paths), 3)
        for path in paths:
            with self.subTest(path=path.name):
                document = json.loads(path.read_text(encoding="utf-8"))
                self.assertTrue(document["synthetic"])
                self.assertIn("SYNTHETIC TRAINING DATA", document["handling_notice"])
                result = self.evaluate(document)
                expected = document["expected_screening"]
                for key in (
                    "recommendation",
                    "candidate_disposition",
                    "state_referral_status",
                    "release_status",
                    "automatic_declassification_date",
                ):
                    if key in expected:
                        self.assertEqual(getattr(result, key), expected[key])
                if "referral_agencies" in expected:
                    self.assertEqual(
                        [route.agency for route in result.referrals],
                        expected["referral_agencies"],
                    )


if __name__ == "__main__":
    unittest.main()
