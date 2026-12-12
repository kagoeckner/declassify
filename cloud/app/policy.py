"""Deterministic, public-source declassification screening.

This module is intentionally a rules engine, not a classifier and not a declassification
authority.  It consumes explicit record metadata and analyst-applied content signals.  It
does not infer sensitive content from prose and it never sends record data to a network.

The bundled profile is a public demonstration profile.  A production deployment must
replace it with the agency's current, approved guidance inside an accredited environment
and retain an authorized human reviewer for every determination.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, replace
from datetime import date, datetime
from hashlib import sha256
import json
from pathlib import Path
import re
from typing import Any, Iterable, Mapping, Sequence

from .declassification import normalize_review_type, record_origin_date, review_packet, statutory_controls, timeline_for


DEFAULT_GUIDANCE_DIR = Path(__file__).resolve().parents[1] / "data" / "guidance"

AUTHORITY_DISCLAIMER = (
    "Decision support only. This public demonstration profile is not an ISCAP-approved "
    "agency declassification guide. Its output does not authorize declassification, "
    "continued classification, withholding, redaction, referral closure, or public release. "
    "An authorized and trained reviewer must apply the agency's current guidance, resolve "
    "all equities, and conduct a separate access/release review."
)


class PolicyConfigurationError(RuntimeError):
    """Raised when a ruleset cannot be loaded safely."""


@dataclass(frozen=True)
class SourceReference:
    """A pinpoint public-source citation carried with every substantive finding."""

    title: str
    uri: str
    page: str
    section: str

    @classmethod
    def from_mapping(cls, value: Mapping[str, Any]) -> "SourceReference":
        required = ("title", "uri", "page", "section")
        missing = [key for key in required if not value.get(key)]
        if missing:
            raise PolicyConfigurationError(
                f"Source reference is missing required fields: {', '.join(missing)}"
            )
        return cls(**{key: str(value[key]) for key in required})


@dataclass(frozen=True)
class Finding:
    """One explainable rule match or control result."""

    rule_id: str
    priority: int
    title: str
    outcome: str
    explanation: str
    evidence: tuple[str, ...]
    sources: tuple[SourceReference, ...]

    def to_dict(self) -> dict[str, Any]:
        value = asdict(self)
        value.update(
            {
                "finding_id": self.rule_id,
                "action": self.outcome,
                "rationale": self.explanation,
                "citation": _format_citations(self.sources),
                "source_ref": _format_citations(self.sources),
            }
        )
        return value


@dataclass(frozen=True)
class Referral:
    """A workflow route, not an assertion that the destination will withhold."""

    agency: str
    rule_id: str
    reason: str
    required_action: str
    sources: tuple[SourceReference, ...]

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class PolicyResult:
    """Serializable result of one deterministic screening pass."""

    document_id: str
    profile_id: str
    profile_version: str
    ruleset_digest: str
    input_digest: str
    evaluation_digest: str
    evaluated_as_of: str
    review_type: str
    recommendation: str
    candidate_disposition: str
    declassification_candidate: bool | None
    release_candidate: bool | None
    release_status: str
    release_screen: Mapping[str, Any]
    state_referral_status: str
    age_screen_status: str
    automatic_declassification_date: str | None
    screening_confidence: str
    referrals: tuple[Referral, ...]
    findings: tuple[Finding, ...]
    warnings: tuple[str, ...]
    unresolved_questions: tuple[str, ...]
    authority_disclaimer: str = AUTHORITY_DISCLAIMER
    review_timeline: Mapping[str, Any] | None = None
    content_signal_evidence: tuple[Mapping[str, Any], ...] = ()

    def to_dict(self) -> dict[str, Any]:
        value = asdict(self)
        value["findings"] = [finding.to_dict() for finding in self.findings]
        value["referrals"] = [referral.to_dict() for referral in self.referrals]
        # Stable compatibility aliases are useful at storage and presentation boundaries.
        value["engine_version"] = f"public-demo-policy/{self.profile_version}"
        value["version"] = self.profile_version
        value["confidence"] = self.screening_confidence
        value["rationale"] = _result_rationale(self)
        value["gates"] = _result_gates(self)
        value["generation_method"] = "Deterministic public-source process checks"
        value["model_used"] = False
        return value

    # Small compatibility helpers let application code treat a result like a read-only dict
    # without sacrificing the explicit dataclass contract.
    def __getitem__(self, key: str) -> Any:
        return self.to_dict()[key]

    def get(self, key: str, default: Any = None) -> Any:
        return self.to_dict().get(key, default)


class PolicyEngine:
    """Apply the bundled general rules and referral waiver deterministically."""

    def __init__(
        self,
        policy_path: str | Path | None = None,
        referral_path: str | Path | None = None,
    ) -> None:
        policy_path = Path(policy_path or DEFAULT_GUIDANCE_DIR / "policy_rules.json")
        referral_path = Path(
            referral_path or DEFAULT_GUIDANCE_DIR / "referral_authorizations.json"
        )
        self.policy_path = policy_path
        self.referral_path = referral_path
        self.policy = self._load_json(policy_path)
        self.referrals_config = self._load_json(referral_path)
        self._validate_configuration()

        self.profile = self.policy["profile"]
        self.constants = self.policy["constants"]
        self.general_sources = {
            key: SourceReference.from_mapping(value)
            for key, value in self.policy["sources"].items()
        }
        self.state_sources = {
            key: SourceReference.from_mapping(value)
            for key, value in self.referrals_config["sources"].items()
        }
        self.rules_by_id = {rule["id"]: rule for rule in self.policy["rules"]}
        self.state_config = self.referrals_config["state"]
        self.ruleset_digest = _digest(
            {"policy": self.policy, "referrals": self.referrals_config}
        )

    @staticmethod
    def _load_json(path: Path) -> dict[str, Any]:
        try:
            value = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise PolicyConfigurationError(f"Cannot load policy data {path}: {exc}") from exc
        if not isinstance(value, dict):
            raise PolicyConfigurationError(f"Policy data must be an object: {path}")
        return value

    def _validate_configuration(self) -> None:
        for top_level in ("profile", "constants", "sources", "rules"):
            if top_level not in self.policy:
                raise PolicyConfigurationError(
                    f"policy_rules.json is missing {top_level!r}"
                )
        if self.policy["profile"].get("is_authorized_declassification_guide") is not False:
            raise PolicyConfigurationError(
                "The bundled public profile must explicitly deny final-guide authority"
            )
        for top_level in ("authorization", "sources", "state"):
            if top_level not in self.referrals_config:
                raise PolicyConfigurationError(
                    f"referral_authorizations.json is missing {top_level!r}"
                )
        authorization = self.referrals_config["authorization"]
        if authorization.get("is_final_declassification_authority") is not False:
            raise PolicyConfigurationError(
                "The referral waiver must not claim final declassification authority"
            )
        if authorization.get("is_public_release_authority") is not False:
            raise PolicyConfigurationError(
                "The referral waiver must not claim public-release authority"
            )

        general_source_keys = set(self.policy["sources"])
        rule_ids: set[str] = set()
        for rule in self.policy["rules"]:
            if not isinstance(rule, dict) or not rule.get("id"):
                raise PolicyConfigurationError("Every general rule needs an id")
            if rule["id"] in rule_ids:
                raise PolicyConfigurationError(f"Duplicate rule id: {rule['id']}")
            rule_ids.add(rule["id"])
            if rule.get("source") not in general_source_keys:
                raise PolicyConfigurationError(
                    f"Unknown source {rule.get('source')!r} on {rule['id']}"
                )

        required_rules = {
            "AUTO-25-PERMANENT",
            "AUTO-OTHER-EQUITY",
            "ATOMIC-RD-FRD-EXCLUDE",
            "ATOMIC-RD-FRD-REFER",
            "GUIDE-AUTHORIZED-REVIEWER",
            "RELEASE-SEPARATE-REVIEW",
        }
        missing_rules = sorted(required_rules - rule_ids)
        if missing_rules:
            raise PolicyConfigurationError(
                f"Required safety rules are missing: {', '.join(missing_rules)}"
            )

        state_source_keys = set(self.referrals_config["sources"])
        state_rule_ids: set[str] = set()
        for group in ("refer_categories", "do_not_refer_categories"):
            for rule in self.referrals_config["state"].get(group, []):
                if not rule.get("id"):
                    raise PolicyConfigurationError(f"A State {group} rule has no id")
                if rule["id"] in state_rule_ids or rule["id"] in rule_ids:
                    raise PolicyConfigurationError(f"Duplicate rule id: {rule['id']}")
                state_rule_ids.add(rule["id"])
                if rule.get("source") not in state_source_keys:
                    raise PolicyConfigurationError(
                        f"Unknown State source {rule.get('source')!r} on {rule['id']}"
                    )

        # Constructing every reference now makes missing pinpoint citations a startup error.
        for source in self.policy["sources"].values():
            SourceReference.from_mapping(source)
        for source in self.referrals_config["sources"].values():
            SourceReference.from_mapping(source)

    def evaluate(
        self,
        document: Mapping[str, Any] | Any,
        as_of: date | datetime | str | None = None,
    ) -> PolicyResult:
        """Screen one document.

        Missing or ambiguous operational metadata produces a HUMAN_REVIEW_REQUIRED result,
        rather than an optimistic default.  Configuration failures still raise because using a
        partial ruleset would be unsafe.
        """

        as_of_date = _parse_as_of(as_of)
        if not isinstance(document, Mapping):
            document = {"id": "UNSPECIFIED", "_input_error": "Input is not an object"}
        doc = dict(document)
        document_id = str(doc.get("id") or doc.get("document_id") or "UNSPECIFIED")
        input_digest = _digest(doc)

        findings: list[Finding] = []
        routes: list[Referral] = []
        warnings: list[str] = []
        unresolved: list[str] = []

        if doc.get("_input_error"):
            unresolved.append(str(doc["_input_error"]))

        review_type = _normalize_review_type(doc.get("review_type") or review_packet(doc).get("route", "AUTOMATIC"))
        if review_type not in set(self.constants["supported_review_types"]):
            unresolved.append(
                "Review type is missing or unsupported; select AUTOMATIC, SYSTEMATIC, "
                "MANDATORY_DECLASSIFICATION_REVIEW, FOIA, SPECIALIST, STATUS_VERIFICATION, or RELEASE."
            )
            review_type = "UNKNOWN"

        origin_date, date_error = _parse_document_date(
            doc.get("document_date", doc.get("origin_date", doc.get("date")))
        )
        if (doc.get("document_date") is None or doc.get("document_date") == "") and record_origin_date(doc):
            origin_date, date_error = record_origin_date(doc), None
            warnings.append("Source-origin date unavailable: the explicitly recorded original classification date supplies the EO 13526 section 3.3(a) fallback; verify its provenance.")
        if date_error:
            unresolved.append(date_error)
        elif origin_date and origin_date > as_of_date:
            unresolved.append("Document origin date is later than the evaluation date.")

        classification = _parse_classification(doc.get("classification"))
        original_classification = _parse_classification(
            doc.get("original_classification", doc.get("classification"))
        )
        if classification["level"] == "UNKNOWN":
            unresolved.append(
                "Classification level is missing or unrecognized; do not infer it from prose."
            )

        prior = _prior_declassification(doc.get("prior_declassification"))
        if prior["status"] == "UNKNOWN":
            unresolved.append(
                "Prior declassification status is unrecognized; confirm whether the record was "
                "previously declassified in full, in part, or not at all."
            )
        signals = _content_signals(doc.get("content_signals"))
        signal_evidence, signal_errors = _validated_signal_evidence(doc, signals)
        unresolved.extend(signal_errors)
        if signal_errors:
            # Unsupported reviewer-applied tags must not become matching facts.
            # Independent recorded statutory markings still keep their own gate.
            signals = {item["signal"] for item in signal_evidence}
        markings = _markings(doc.get("markings"))
        equities = _equity_records(doc)
        state_equity = _has_state_equity(doc, equities, self.state_config["aliases"])

        auto_date: date | None = None
        if origin_date and origin_date.year <= 9974:
            auto_date = date(
                origin_date.year
                + int(self.constants["automatic_declassification_years"]),
                int(self.constants["automatic_declassification_month"]),
                int(self.constants["automatic_declassification_day"]),
            )
        elif origin_date:
            unresolved.append("The origin date is outside the supported automatic-milestone range.")

        timeline = timeline_for(doc, as_of_date)
        # New review packets carry explicit process/clock assumptions. A recorded
        # file-block postponement must not be silently replaced by origin+25.
        if review_packet(doc) and timeline["effective_25_date"]:
            auto_date = date.fromisoformat(timeline["effective_25_date"])
        if review_packet(doc):
            warnings.extend(timeline["warnings"])
            if timeline["status"] == "AUTOMATIC_DEADLINE_AUTHORITY_CHECK":
                unresolved.append("The automatic date has passed; verify any applicable exemption/postponement and current classification status rather than extending protection from review backlog alone.")
            if timeline["original_instruction_status"] in {"MATURED_DATE", "MATURED_EVENT", "EVENT_UNVERIFIED", "INVALID_DATE"} and not timeline["instruction_extension_applicable"]:
                unresolved.append("The original declassification date/event has matured or is unresolved; verify its status and any separately documented lawful instruction extension. An automatic-declassification exception alone does not override it.")

        # RD/FRD is evaluated first and cannot be displaced by a referral waiver.
        rd_frd_match, rd_frd_evidence = self._rd_frd_match(doc, signals, markings)
        if rd_frd_match:
            exclusion = self.rules_by_id["ATOMIC-RD-FRD-EXCLUDE"]
            referral = self.rules_by_id["ATOMIC-RD-FRD-REFER"]
            source_exclusion = self.general_sources[exclusion["source"]]
            source_referral = self.general_sources[referral["source"]]
            findings.append(
                Finding(
                    rule_id=exclusion["id"],
                    priority=int(exclusion["priority"]),
                    title="RD/FRD/TFNI automatic-declassification exclusion",
                    outcome="SPECIALIST_REVIEW",
                    explanation=exclusion["description"],
                    evidence=tuple(rd_frd_evidence),
                    sources=(source_exclusion,),
                )
            )
            routes.append(
                Referral(
                    agency="Department of Energy",
                    rule_id=referral["id"],
                    reason=referral["description"],
                    required_action=(
                        "Route through the authorized nuclear-information channel: DOE for RD/TFNI, "
                        "and the joint DOE/DoD process for FRD as applicable. Ordinary Executive Order "
                        "automatic-declassification dates do not clear these controls."
                    ),
                    sources=(source_referral,),
                )
            )

        # The State waiver governs only State referral routing.  A record already properly
        # declassified in full is terminal for this routing question; otherwise REFER topics
        # take precedence over the age/marking examples.
        state_status, state_findings, state_routes, state_unresolved = self._evaluate_state(
            doc=doc,
            origin_date=origin_date,
            classification=classification,
            original_classification=original_classification,
            prior=prior,
            signals=signals,
            markings=markings,
            state_equity=state_equity,
        )
        findings.extend(state_findings)
        routes.extend(state_routes)
        unresolved.extend(state_unresolved)

        # A proper full declassification determination closes classification referrals.  For all
        # other classified records, inspect non-State equities independently of State's waiver.
        if prior["status"] != "FULL" and classification["level"] in set(
            self.constants["classified_levels"]
        ):
            other_findings, other_routes, other_unresolved = self._evaluate_other_equities(
                doc, equities, signals
            )
            findings.extend(other_findings)
            routes.extend(other_routes)
            unresolved.extend(other_unresolved)

        guide_exemption = _guide_exemption(doc)
        if guide_exemption and prior["status"] != "FULL":
            rule = self.rules_by_id["GUIDE-AUTHORIZED-REVIEWER"]
            findings.append(
                Finding(
                    rule_id=rule["id"],
                    priority=int(rule["priority"]),
                    title="Check whether this information is still sensitive",
                    outcome="HUMAN_REVIEW_REQUIRED",
                    explanation=rule["description"],
                    evidence=(f"Guide exemption listed for this record: {guide_exemption}",),
                    sources=(self.general_sources[rule["source"]],),
                )
            )
            unresolved.append(
                "Check whether releasing the identified information today could still harm "
                "national security. If so, describe the specific harm in the recommendation."
            )

        age_status, age_finding, age_unresolved = self._evaluate_age(
            origin_date=origin_date,
            auto_date=auto_date,
            as_of_date=as_of_date,
            review_type=review_type,
            permanent_value=doc.get("permanent_historical_value"),
            classification_level=classification["level"],
            prior_status=prior["status"],
            active_review_cohort=doc.get("active_review_cohort") is True,
        )
        if age_finding:
            findings.append(age_finding)
        unresolved.extend(age_unresolved)

        routes = _deduplicate_routes(routes)
        unresolved = _deduplicate_strings(unresolved)
        warnings = _deduplicate_strings(warnings)

        recommendation, declass_candidate = self._recommendation(
            classification_level=classification["level"],
            prior_status=prior["status"],
            rd_frd_match=rd_frd_match,
            routes=routes,
            unresolved=unresolved,
            age_status=age_status,
            review_type=review_type,
        )

        release_screen, release_finding = self._evaluate_release(doc.get("release_review"))
        findings.append(release_finding)
        release_candidate, release_status = _combine_release_and_classification(
            classification_level=classification["level"],
            prior_status=prior["status"],
            declassification_candidate=declass_candidate,
            release_screen=release_screen,
        )
        candidate_disposition = _candidate_disposition(
            recommendation, release_candidate, release_status
        )

        findings.sort(key=lambda item: (item.priority, item.rule_id))
        confidence = (
            "DETERMINISTIC_RULE_MATCH"
            if not unresolved
            else "DETERMINISTIC_MATCH_WITH_INCOMPLETE_METADATA"
        )
        result = PolicyResult(
            document_id=document_id,
            profile_id=str(self.profile["id"]),
            profile_version=str(self.profile["version"]),
            ruleset_digest=self.ruleset_digest,
            input_digest=input_digest,
            evaluation_digest="",
            evaluated_as_of=as_of_date.isoformat(),
            review_type=review_type,
            recommendation=recommendation,
            candidate_disposition=candidate_disposition,
            declassification_candidate=declass_candidate,
            release_candidate=release_candidate,
            release_status=release_status,
            release_screen=release_screen,
            state_referral_status=state_status,
            age_screen_status=age_status,
            automatic_declassification_date=(auto_date.isoformat() if auto_date
                and timeline.get("age_references_applicable") and review_type == "AUTOMATIC"
                and (doc.get("permanent_historical_value") is True
                     or type(doc.get("permanent_historical_value")) is int and doc["permanent_historical_value"] == 1)
                else None),
            screening_confidence=confidence,
            referrals=tuple(routes),
            findings=tuple(findings),
            warnings=tuple(warnings),
            unresolved_questions=tuple(unresolved),
            review_timeline=timeline,
            content_signal_evidence=tuple(signal_evidence),
        )
        evaluation_digest = _digest(result.to_dict())
        return replace(result, evaluation_digest=evaluation_digest)

    def evaluate_dict(
        self,
        document: Mapping[str, Any] | Any,
        as_of: date | datetime | str | None = None,
    ) -> dict[str, Any]:
        return self.evaluate(document, as_of=as_of).to_dict()

    def _rd_frd_match(
        self,
        doc: Mapping[str, Any],
        signals: set[str],
        markings: tuple[str, ...],
    ) -> tuple[bool, list[str]]:
        declared_controls = statutory_controls(doc)
        removed = doc.get("rd_frd_designation_removed_by_doe") is True
        if removed and "TFNI" not in declared_controls:
            return False, []
        evidence: list[str] = []
        evidence.extend(f"Recorded statutory-control tag: {value}" for value in sorted(declared_controls))
        rd_signals = {
            "restricted_data",
            "formerly_restricted_data",
            "potential_unmarked_rd_frd",
            "transclassified_foreign_nuclear_information",
        }
        matched_signals = sorted(rd_signals & signals)
        evidence.extend(f"Declared content signal: {value}" for value in matched_signals)

        allowed = {str(item).upper() for item in self.constants["rd_frd_markings"]}
        for marking in markings:
            tokens = {
                token.strip()
                for token in re.split(r"//|/|,|;|\||\(|\)", marking.upper())
                if token.strip()
            }
            matches = sorted(tokens & allowed)
            evidence.extend(f"Declared document marking: {value}" for value in matches)
        return bool(evidence), _deduplicate_strings(evidence)

    def _evaluate_state(
        self,
        *,
        doc: Mapping[str, Any],
        origin_date: date | None,
        classification: Mapping[str, Any],
        original_classification: Mapping[str, Any],
        prior: Mapping[str, Any],
        signals: set[str],
        markings: tuple[str, ...],
        state_equity: bool,
    ) -> tuple[str, list[Finding], list[Referral], list[str]]:
        findings: list[Finding] = []
        routes: list[Referral] = []
        unresolved: list[str] = []
        do_not_rules = {
            rule["id"]: rule for rule in self.state_config["do_not_refer_categories"]
        }

        if prior["status"] == "FULL":
            rule = do_not_rules["STATE-WAIVE-PREVIOUSLY-DECLASSIFIED-FULL"]
            findings.append(
                self._state_finding(
                    rule,
                    outcome="DO_NOT_REFER_STATE",
                    explanation=(
                        "The record metadata says it was previously declassified in full. "
                        "Confirm the prior action was by proper authority before relying on it."
                    ),
                    evidence=("prior_declassification.status = FULL",),
                )
            )
            return "NOT_REQUIRED_PREVIOUSLY_DECLASSIFIED", findings, routes, unresolved

        if prior["status"] == "PARTIAL" and prior["remaining_state_equity"] is False:
            rule = do_not_rules[
                "STATE-WAIVE-PREVIOUSLY-DECLASSIFIED-PART-NO-EQUITY"
            ]
            findings.append(
                self._state_finding(
                    rule,
                    outcome="DO_NOT_REFER_STATE",
                    explanation=(
                        "The remaining redactions are affirmatively recorded as containing no "
                        "Department of State equity."
                    ),
                    evidence=(
                        "prior_declassification.status = PARTIAL",
                        "prior_declassification.remaining_state_equity = false",
                    ),
                )
            )
            return "NOT_REQUIRED_NO_REMAINING_STATE_EQUITY", findings, routes, unresolved

        # Nonclassified material does not require a declassification referral.  Conflicting
        # RD/FRD markings are still caught by the independent specialist gate.
        if classification["level"] == "SBU" and state_equity and origin_date:
            cutoff = int(
                self.state_config["conservative_scope"][
                    "confidential_or_sbu_cutoff_year"
                ]
            )
            if origin_date.year <= cutoff:
                rule = do_not_rules["STATE-WAIVE-CONFIDENTIAL-SBU-2006"]
                findings.append(
                    self._state_finding(
                        rule,
                        outcome="DO_NOT_REFER_STATE",
                        explanation=(
                            "The record is marked SBU, not classified national security "
                            "information, and it also matches the waiver's explicit 2006-or-earlier "
                            "DO NOT REFER example. A separate access review still applies."
                        ),
                        evidence=(
                            f"document year = {origin_date.year}",
                            "marking = SBU",
                        ),
                    )
                )
                return "NOT_REQUIRED_WAIVER", findings, routes, unresolved
        if classification["level"] in set(self.constants["nonclassified_markings"]):
            return "NOT_APPLICABLE_NONCLASSIFIED", findings, routes, unresolved

        matched_state_rules: list[tuple[Mapping[str, Any], tuple[str, ...]]] = []
        matched_other_routes: list[tuple[Mapping[str, Any], tuple[str, ...]]] = []
        upper_markings = tuple(marking.upper() for marking in markings)
        for rule in self.state_config["refer_categories"]:
            matched_signals = sorted(set(rule.get("signals_any", [])) & signals)
            phrases = [str(item).upper() for item in rule.get("marking_phrases_any", [])]
            matched_phrases = sorted(
                phrase
                for phrase in phrases
                if any(phrase in marking for marking in upper_markings)
            )
            if not matched_signals and not matched_phrases:
                continue
            evidence = tuple(
                [f"Declared content signal: {item}" for item in matched_signals]
                + [f"Exact marking phrase: {item}" for item in matched_phrases]
            )
            if rule["route"] == "Department of State":
                matched_state_rules.append((rule, evidence))
            else:
                matched_other_routes.append((rule, evidence))

        for rule, evidence in matched_state_rules:
            findings.append(
                self._state_finding(
                    rule,
                    outcome="REFER_STATE",
                    explanation=(
                        "This is an express REFER category and therefore overrides the waiver's "
                        "age- and original-marking-based DO NOT REFER examples."
                    ),
                    evidence=evidence,
                )
            )
            routes.append(
                Referral(
                    agency="Department of State",
                    rule_id=str(rule["id"]),
                    reason=str(rule["title"]),
                    required_action=(
                        "Refer the identified State-equity information through the authorized "
                        "agency process before acting on it."
                    ),
                    sources=(self.state_sources[rule["source"]],),
                )
            )

        for rule, evidence in matched_other_routes:
            route = str(rule["route"])
            if route == "TECHNICAL_EQUITY_AGENCY":
                agency = str(doc.get("technical_equity_agency") or "").strip()
                if not agency:
                    agency = _first_declared_other_equity(doc)
                if not agency:
                    unresolved.append(
                        "Technical nuclear/non-proliferation information was declared, but its "
                        "equity-holding technical agency was not identified."
                    )
                    findings.append(
                        self._state_finding(
                            rule,
                            outcome="HUMAN_REVIEW_REQUIRED",
                            explanation=(
                                "The State waiver says technical information goes to the "
                                "equity-holding agency, which is missing from the metadata."
                            ),
                            evidence=evidence,
                        )
                    )
                    continue
            else:
                agency = route
            findings.append(
                self._state_finding(
                    rule,
                    outcome="REFER_OTHER_AGENCY",
                    explanation=(
                        "The State waiver expressly routes this category away from State and to "
                        "the identified specialist/equity agency."
                    ),
                    evidence=evidence,
                )
            )
            routes.append(
                Referral(
                    agency=agency,
                    rule_id=str(rule["id"]),
                    reason=str(rule["title"]),
                    required_action=(
                        "Route the identified information to the named equity agency; this rule "
                        "does not authorize declassification or public release."
                    ),
                    sources=(self.state_sources[rule["source"]],),
                )
            )

        if matched_state_rules:
            return "REQUIRED_EXCEPTION", findings, routes, unresolved
        if matched_other_routes:
            return "ROUTED_TO_OTHER_EQUITY", findings, routes, unresolved
        if not state_equity:
            return "NOT_APPLICABLE_NO_STATE_EQUITY", findings, routes, unresolved

        if origin_date is None:
            unresolved.append(
                "State equity is present, but a reliable document date is required to apply "
                "the public referral waiver."
            )
            source = self.state_sources["attachment_page_1"]
            findings.append(
                Finding(
                    rule_id="STATE-WAIVER-DATE-UNKNOWN",
                    priority=640,
                    title="State waiver date scope cannot be established",
                    outcome="HUMAN_REVIEW_REQUIRED",
                    explanation=(
                        "The public waiver is date-bounded. Without a reliable record date, the "
                        "engine will not assume that State referral is waived."
                    ),
                    evidence=("document date missing or invalid",),
                    sources=(source,),
                )
            )
            return "HUMAN_REVIEW_REQUIRED", findings, routes, unresolved

        cutoff = int(
            self.state_config["conservative_scope"]["unconditional_age_cutoff_year"]
        )
        if origin_date.year <= cutoff:
            rule = do_not_rules["STATE-WAIVE-PRE-1977"]
            findings.append(
                self._state_finding(
                    rule,
                    outcome="DO_NOT_REFER_STATE",
                    explanation=(
                        "No express REFER category matched, so the waiver's 1976-or-earlier "
                        "example applies to the State referral only."
                    ),
                    evidence=(f"document year = {origin_date.year}",),
                )
            )
            return "NOT_REQUIRED_WAIVER", findings, routes, unresolved

        marking_cutoff = int(
            self.state_config["conservative_scope"][
                "confidential_or_sbu_cutoff_year"
            ]
        )
        allowed_original = set(
            self.state_config["conservative_scope"]["qualifying_original_markings"]
        )
        if (
            origin_date.year <= marking_cutoff
            and original_classification["level"] in allowed_original
        ):
            rule = do_not_rules["STATE-WAIVE-CONFIDENTIAL-SBU-2006"]
            findings.append(
                self._state_finding(
                    rule,
                    outcome="DO_NOT_REFER_STATE",
                    explanation=(
                        "No express REFER category matched, and the record meets the waiver's "
                        "explicit year-and-original-marking example."
                    ),
                    evidence=(
                        f"document year = {origin_date.year}",
                        f"original marking = {original_classification['level']}",
                    ),
                )
            )
            return "NOT_REQUIRED_WAIVER", findings, routes, unresolved

        if origin_date.year > marking_cutoff:
            source = self.state_sources["attachment_page_1"]
            findings.append(
                Finding(
                    rule_id="STATE-OUTSIDE-WAIVER-DATE-SCOPE",
                    priority=650,
                    title="State equity outside the public waiver's date scope",
                    outcome="REFER_STATE",
                    explanation=(
                        "The record is newer than the waiver's stated 2006 cutoff, so the public "
                        "profile does not waive referral to State."
                    ),
                    evidence=(f"document year = {origin_date.year}",),
                    sources=(source,),
                )
            )
            routes.append(
                Referral(
                    agency="Department of State",
                    rule_id="STATE-OUTSIDE-WAIVER-DATE-SCOPE",
                    reason="State equity outside the public waiver's date scope",
                    required_action=(
                        "Refer State equity using the agency's authorized process, unless a more "
                        "specific current authority applies."
                    ),
                    sources=(source,),
                )
            )
            return "REQUIRED_OUTSIDE_WAIVER", findings, routes, unresolved

        # The attachment says its DO NOT REFER list is examples, not exhaustive.  The demo does
        # not extrapolate from that wording to silently waive a 1977-2006 Secret/Top Secret case.
        unresolved.append(
            "State equity from 1977-2006 did not match an express REFER category or an explicit "
            "DO NOT REFER example. Confirm the current waiver with an authorized reviewer."
        )
        findings.append(
            Finding(
                rule_id="STATE-WAIVER-NO-EXPRESS-CATEGORY",
                priority=660,
                title="Public State-waiver examples do not resolve this record",
                outcome="HUMAN_REVIEW_REQUIRED",
                explanation=(
                    "The attachment calls its DO NOT REFER list examples rather than exhaustive. "
                    "This conservative profile does not extrapolate an unlisted waiver for the "
                    "record's date and marking."
                ),
                evidence=(
                    f"document year = {origin_date.year}",
                    f"original marking = {original_classification['level']}",
                ),
                sources=(self.state_sources["attachment_page_2"],),
            )
        )
        return "HUMAN_REVIEW_REQUIRED", findings, routes, unresolved

    def _state_finding(
        self,
        rule: Mapping[str, Any],
        *,
        outcome: str,
        explanation: str,
        evidence: Sequence[str],
    ) -> Finding:
        return Finding(
            rule_id=str(rule["id"]),
            priority=int(rule["priority"]),
            title=str(rule["title"]),
            outcome=outcome,
            explanation=explanation,
            evidence=tuple(str(item) for item in evidence),
            sources=(self.state_sources[rule["source"]],),
        )

    def _evaluate_other_equities(
        self,
        doc: Mapping[str, Any],
        equities: Sequence[Mapping[str, Any]],
        signals: set[str],
    ) -> tuple[list[Finding], list[Referral], list[str]]:
        findings: list[Finding] = []
        routes: list[Referral] = []
        unresolved: list[str] = []
        rule = self.rules_by_id["AUTO-OTHER-EQUITY"]
        source = self.general_sources[rule["source"]]
        reviewing = _agency_key(doc.get("reviewing_agency"))

        for equity in equities:
            agency = str(equity.get("agency") or "").strip()
            if not agency or _is_state_agency(agency, self.state_config["aliases"]):
                continue
            if reviewing and _agency_key(agency) == reviewing:
                continue
            if equity.get("equity_present") is False:
                continue
            if equity.get("waiver_applies") is True or equity.get("referral_required") is False:
                continue
            if (
                equity.get("referral_required") is True
                or equity.get("potential_approved_exemption") is True
            ):
                evidence = [f"Declared equity agency: {agency}"]
                if equity.get("referral_required") is True:
                    evidence.append("referral_required = true")
                if equity.get("potential_approved_exemption") is True:
                    evidence.append("potential_approved_exemption = true")
                findings.append(
                    Finding(
                        rule_id=rule["id"],
                        priority=int(rule["priority"]),
                        title=f"Potential other-agency coordination: {agency}",
                        outcome="REFER_OTHER_AGENCY",
                        explanation=rule["description"],
                        evidence=tuple(evidence),
                        sources=(source,),
                    )
                )
                routes.append(
                    Referral(
                        agency=agency,
                        rule_id=rule["id"],
                        reason="Metadata identifies potential other-agency coordination; applicability is unverified",
                        required_action=(
                            "Verify the actual information/equity, current ISOO 2026-04 agency/age eligibility, "
                            "applicable approved guide and waiver, then use the authorized agency process. "
                            "A metadata tag is not an executed referral or an automatic-declassification postponement."
                        ),
                        sources=(source,),
                    )
                )
            else:
                unresolved.append(
                    f"Equity for {agency} is declared, but referral_required or a current waiver "
                    "was not recorded."
                )
                findings.append(
                    Finding(
                        rule_id=rule["id"],
                        priority=int(rule["priority"]),
                        title=f"Unresolved other-agency equity: {agency}",
                        outcome="HUMAN_REVIEW_REQUIRED",
                        explanation=(
                            "The record identifies another agency's equity, but does not record "
                            "whether a referral or current waiver controls."
                        ),
                        evidence=(f"Declared equity agency: {agency}",),
                        sources=(source,),
                    )
                )

        if (
            doc.get("equity_review_complete") is not True
            and "equity_review_complete" not in signals
        ):
            unresolved.append(
                "Equity identification is not affirmatively complete; an authorized reviewer "
                "must confirm that all originating and affected agencies were identified."
            )
            findings.append(
                Finding(
                    rule_id=rule["id"],
                    priority=int(rule["priority"]),
                    title="Equity inventory is not affirmatively complete",
                    outcome="HUMAN_REVIEW_REQUIRED",
                    explanation=(
                        "The other-agency referral rule cannot be applied safely until the equity "
                        "inventory is affirmatively complete."
                    ),
                    evidence=("equity_review_complete is not true",),
                    sources=(source,),
                )
            )
        return findings, routes, unresolved

    def _evaluate_age(
        self,
        *,
        origin_date: date | None,
        auto_date: date | None,
        as_of_date: date,
        review_type: str,
        permanent_value: Any,
        classification_level: str,
        prior_status: str,
        active_review_cohort: bool = False,
    ) -> tuple[str, Finding | None, list[str]]:
        unresolved: list[str] = []
        # SQLite persists booleans as 0/1. Accept only those exact integer encodings; other
        # values remain unknown instead of relying on Python truthiness.
        if type(permanent_value) is int and permanent_value in {0, 1}:
            permanent_value = bool(permanent_value)
        if classification_level in set(self.constants["nonclassified_markings"]):
            return "NOT_APPLICABLE_NONCLASSIFIED", None, unresolved
        if prior_status == "FULL":
            return "NOT_APPLICABLE_PREVIOUSLY_DECLASSIFIED", None, unresolved
        if review_type != "AUTOMATIC":
            return "OUTSIDE_AUTOMATIC_SCREEN", None, unresolved

        rule = self.rules_by_id["AUTO-25-PERMANENT"]
        source = self.general_sources[rule["source"]]
        if permanent_value is not True and permanent_value is not False:
            unresolved.append(
                "Permanent historical value is unknown; consult the records schedule or records "
                "manager before using automatic-declassification rules."
            )
            return (
                "UNKNOWN_PERMANENT_VALUE",
                Finding(
                    rule_id=rule["id"],
                    priority=int(rule["priority"]),
                    title="Permanent historical value is unresolved",
                    outcome="HUMAN_REVIEW_REQUIRED",
                    explanation=(
                        "The 25-year automatic-declassification screen applies to permanently "
                        "valuable records, so a records-schedule determination is required."
                    ),
                    evidence=("permanent_historical_value is unknown",),
                    sources=(source,),
                ),
                unresolved,
            )
        if permanent_value is False:
            return (
                "NOT_SUBJECT_NOT_PERMANENT",
                Finding(
                    rule_id=rule["id"],
                    priority=int(rule["priority"]),
                    title="Not in the basic automatic-declassification population",
                    outcome="NOT_ELIGIBLE_FOR_AUTOMATIC_DECLASSIFICATION",
                    explanation=(
                        "The metadata says this is not a permanently valuable record. That does "
                        "not decide whether another declassification process applies."
                    ),
                    evidence=("permanent_historical_value = false",),
                    sources=(source,),
                ),
                unresolved,
            )
        if origin_date is None or auto_date is None:
            unresolved.append(
                "A reliable origin date is required to calculate the December 31 automatic date."
            )
            return (
                "UNKNOWN_DATE",
                Finding(
                    rule_id=rule["id"],
                    priority=int(rule["priority"]),
                    title="Automatic-declassification date cannot be calculated",
                    outcome="HUMAN_REVIEW_REQUIRED",
                    explanation=rule["description"],
                    evidence=("document origin date missing or invalid",),
                    sources=(source,),
                ),
                unresolved,
            )
        if auto_date > as_of_date and auto_date.year == as_of_date.year:
            return (
                "ACTIVE_AUTOMATIC_REVIEW_COHORT",
                Finding(
                    rule_id=rule["id"],
                    priority=int(rule["priority"]),
                    title="Record is in the current automatic-review cohort",
                    outcome="CONTINUE_AUTHORIZED_REVIEW",
                    explanation=(
                        "The December 31 deadline has not arrived, but the record is in the "
                        "current calendar-year cohort and may be reviewed before that deadline."
                    ),
                    evidence=(
                        f"origin date = {origin_date.isoformat()}",
                        f"automatic date = {auto_date.isoformat()}",
                        f"evaluated as of = {as_of_date.isoformat()}",
                    ),
                    sources=(source,),
                ),
                unresolved,
            )
        if auto_date > as_of_date:
            return (
                "NOT_YET_DUE",
                Finding(
                    rule_id=rule["id"],
                    priority=int(rule["priority"]),
                    title="Automatic milestone is future; authorized early review may proceed",
                    outcome="CONTINUE_AUTHORIZED_REVIEW",
                    explanation="The automatic rule has not yet operated. This does not prohibit an authorized earlier declassification review; verify the original dated/event instruction and the appropriate agency authority.",
                    evidence=(
                        f"origin date = {origin_date.isoformat()}",
                        f"automatic date = {auto_date.isoformat()}",
                        f"evaluated as of = {as_of_date.isoformat()}",
                    ),
                    sources=(source,),
                ),
                unresolved,
            )
        return (
            "DUE_FOR_AUTOMATIC_SCREEN",
            Finding(
                rule_id=rule["id"],
                priority=int(rule["priority"]),
                title="Record has reached the basic automatic-declassification date",
                outcome="CONTINUE_AUTHORIZED_REVIEW",
                explanation=(
                    f"The record is marked permanently valuable and reached the basic "
                    f"{self.constants['automatic_declassification_years']}-year screen. This "
                    "does not clear exemptions, referrals, RD/FRD, or release restrictions."
                ),
                evidence=(
                    f"origin date = {origin_date.isoformat()}",
                    f"automatic date = {auto_date.isoformat()}",
                    f"evaluated as of = {as_of_date.isoformat()}",
                ),
                sources=(source,),
            ),
            unresolved,
        )

    def _evaluate_release(
        self, value: Any
    ) -> tuple[dict[str, Any], Finding]:
        rule = self.rules_by_id["RELEASE-SEPARATE-REVIEW"]
        source = self.general_sources[rule["source"]]
        review = value if isinstance(value, Mapping) else {}
        completed = review.get("completed") is True
        authorities = _string_list(
            review.get("nonclassification_withholdings", review.get("authorities", []))
        )
        if review.get("has_nonclassification_withholdings") is True and not authorities:
            authorities = ["Unspecified nonclassification withholding authority"]
        segregable = review.get("segregable")

        if not completed:
            status = "SEPARATE_REVIEW_REQUIRED"
            candidate: bool | None = None
            mode = "UNDETERMINED"
            explanation = rule["description"]
            evidence = ("release_review.completed is not true",)
        elif not authorities:
            status = "CANDIDATE_FOR_PUBLIC_RELEASE"
            candidate = True
            mode = "FULL"
            explanation = (
                "The separate release screen is recorded complete with no identified "
                "nonclassification withholding. This remains a candidate until an authorized "
                "classification action and release decision occur."
            )
            evidence = ("release review complete", "no withholding authorities declared")
        elif segregable is True:
            status = "CANDIDATE_FOR_RELEASE_WITH_REDACTIONS"
            candidate = True
            mode = "REDACTED"
            explanation = (
                "The separate review identified nonclassification withholding authorities and "
                "records the protected material as segregable."
            )
            evidence = tuple(
                ["release review complete", "segregable = true"]
                + [f"declared withholding: {item}" for item in authorities]
            )
        elif segregable is False:
            status = "NONCLASSIFICATION_WITHHOLDING"
            candidate = False
            mode = "WITHHOLD"
            explanation = (
                "The separate review records nonclassification withholding material as not "
                "segregable. The engine does not adjudicate that legal determination."
            )
            evidence = tuple(
                ["release review complete", "segregable = false"]
                + [f"declared withholding: {item}" for item in authorities]
            )
        else:
            status = "SEGREGABILITY_REVIEW_REQUIRED"
            candidate = None
            mode = "UNDETERMINED"
            explanation = (
                "Withholding authorities were declared, but segregability was not resolved."
            )
            evidence = tuple(
                ["release review complete", "segregability not recorded"]
                + [f"declared withholding: {item}" for item in authorities]
            )

        screen = {
            "completed": completed,
            "candidate": candidate,
            "status": status,
            "mode": mode,
            "nonclassification_withholdings": authorities,
            "segregable": segregable if isinstance(segregable, bool) else None,
        }
        finding = Finding(
            rule_id=rule["id"],
            priority=int(rule["priority"]),
            title="Separate access and public-release review",
            outcome=status,
            explanation=explanation,
            evidence=evidence,
            sources=(source,),
        )
        return screen, finding

    @staticmethod
    def _recommendation(
        *,
        classification_level: str,
        prior_status: str,
        rd_frd_match: bool,
        routes: Sequence[Referral],
        unresolved: Sequence[str],
        age_status: str,
        review_type: str,
    ) -> tuple[str, bool | None]:
        if rd_frd_match or review_type == "SPECIALIST":
            return "SPECIALIST_REVIEW", None
        if review_type == "STATUS_VERIFICATION":
            return "HUMAN_REVIEW_REQUIRED", None
        if routes:
            return "REFER", None
        if unresolved:
            return "HUMAN_REVIEW_REQUIRED", None
        if prior_status == "FULL" or classification_level in {
            "UNCLASSIFIED",
            "SBU",
            "CUI",
        }:
            return "NO_DECLASSIFICATION_REQUIRED", False
        if review_type == "RELEASE":
            return "HUMAN_REVIEW_REQUIRED", None
        if review_type == "AUTOMATIC" and age_status == "NOT_SUBJECT_NOT_PERMANENT":
            return "NOT_ELIGIBLE_FOR_AUTOMATIC_DECLASSIFICATION", False
        return "REVIEW_FOR_DECLASSIFICATION", True


def evaluate_document(
    document: Mapping[str, Any] | Any,
    as_of: date | datetime | str | None = None,
    *,
    policy_path: str | Path | None = None,
    referral_path: str | Path | None = None,
) -> PolicyResult:
    """Convenience API returning the explicit result dataclass.

    Call ``.to_dict()`` at an application or JSON boundary.  This keeps the engine API
    type-safe while retaining a fully JSON-serializable representation.
    """

    return PolicyEngine(policy_path, referral_path).evaluate(document, as_of=as_of)


def _parse_as_of(value: date | datetime | str | None) -> date:
    if value is None:
        return date.today()
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    try:
        return date.fromisoformat(str(value))
    except ValueError as exc:
        raise ValueError("as_of must be an ISO date (YYYY-MM-DD)") from exc


def _parse_document_date(value: Any) -> tuple[date | None, str | None]:
    if value is None or value == "":
        return None, "Document origin date is missing."
    if isinstance(value, datetime):
        return value.date(), None
    if isinstance(value, date):
        return value, None
    if isinstance(value, int) or (isinstance(value, str) and value.strip().isdigit()):
        raw = int(value)
        if 1000 <= raw <= 9999:
            try:
                return date(raw, 1, 1), None
            except ValueError:
                pass
    try:
        return date.fromisoformat(str(value).strip()), None
    except ValueError:
        return None, "Document origin date is invalid; use YYYY or YYYY-MM-DD."


def _normalize_review_type(value: Any) -> str:
    return normalize_review_type(value)


def _parse_classification(value: Any) -> dict[str, Any]:
    raw = str(value or "").strip().upper()
    compact = re.sub(r"\s+", " ", raw.replace("_", " "))
    compact = re.sub(r"\s*/\s*", "/", compact)
    sci = bool(re.search(r"(^|[/\s])SCI($|[/\s])", compact))
    if compact in {"C", "CONFIDENTIAL"} or compact.startswith("CONFIDENTIAL//"):
        level = "CONFIDENTIAL"
    elif compact in {"S", "SECRET"} or compact.startswith("SECRET//"):
        level = "SECRET"
    elif compact in {"TS", "TOP SECRET"} or compact.startswith(("TS/", "TOP SECRET/")):
        level = "TOP SECRET"
    elif compact in {"U", "UNCLASSIFIED"}:
        level = "UNCLASSIFIED"
    elif compact in {"SBU", "SENSITIVE BUT UNCLASSIFIED"}:
        level = "SBU"
    elif compact.startswith("CUI") or compact == "CONTROLLED UNCLASSIFIED INFORMATION":
        level = "CUI"
    else:
        level = "UNKNOWN"
    return {"raw": raw, "level": level, "sci": sci}


def _prior_declassification(value: Any) -> dict[str, Any]:
    if isinstance(value, Mapping):
        status = str(value.get("status", "NONE")).upper().strip()
        remaining = value.get("remaining_state_equity")
    else:
        status = str(value or "NONE").upper().strip()
        remaining = None
    aliases = {
        "DECLASSIFIED": "FULL",
        "DECLASSIFIED_FULL": "FULL",
        "DECLASSIFIED_IN_FULL": "FULL",
        "DECLASSIFIED_PART": "PARTIAL",
        "DECLASSIFIED_IN_PART": "PARTIAL",
    }
    status = aliases.get(status, status)
    if status not in {"NONE", "FULL", "PARTIAL"}:
        status = "UNKNOWN"
    return {
        "status": status,
        "remaining_state_equity": remaining if isinstance(remaining, bool) else None,
    }


def _content_signals(value: Any) -> set[str]:
    if isinstance(value, Mapping):
        return {
            str(key).strip().lower()
            for key, enabled in value.items()
            if enabled is True
        }
    if isinstance(value, str):
        return {value.strip().lower()} if value.strip() else set()
    if isinstance(value, Sequence):
        return {str(item).strip().lower() for item in value if str(item).strip()}
    return set()


def _validated_signal_evidence(doc: Mapping[str, Any], signals: set[str]) -> tuple[list[dict[str, Any]], list[str]]:
    """Check new-edition reviewer annotations against actual imported source text.

    Historical fixtures without the explicit annotation contract keep their
    recorded metadata semantics. Exact quotations establish text provenance,
    not the correctness of a sensitivity judgment or a legal exemption.
    """
    packet = review_packet(doc)
    if packet.get("evidence_schema_version") != 1 and packet.get("requires_content_signal_evidence") is not True:
        return [], []
    body = doc.get("text", doc.get("body", ""))
    if not isinstance(body,str):
        return [], ["Source text is unavailable for the required content-signal evidence check."]
    generic = packet.get("evidence_items")
    if generic is not None:
        if not isinstance(generic,list):
            return [], ["The required content-signal evidence annotations are malformed."]
        annotations = [{**item,"signal":item.get("value")} for item in generic
                       if isinstance(item,Mapping) and item.get("field") == "content_signals"]
    else:
        annotations = packet.get("content_signal_evidence",[])
        if not isinstance(annotations,list):
            return [], ["The required content-signal evidence annotations are malformed."]
    ranges = packet.get("source_page_ranges")
    verified, errors = [], []
    for signal in sorted(signals):
        entries = [item for item in annotations if isinstance(item,Mapping) and item.get("signal") == signal]
        if len(entries) != 1:
            errors.append(f"Content signal {signal!r} needs one exact historical-source quotation before it can support this review.")
            continue
        item = entries[0]
        start,end,quote,page = (item.get(key) for key in ("start","end","quote","source_page"))
        valid = (type(start) is int and type(end) is int and isinstance(quote,str) and bool(quote.strip())
                 and 0 <= start < end <= len(body) and body[start:end] == quote
                 and type(page) is int and page in (1,2)
                 and item.get("source_role","historical_source") == "historical_source")
        if ranges is not None:
            valid = valid and isinstance(ranges,list) and any(
                isinstance(bound,Mapping) and bound.get("page") == page
                and bound.get("source_role") == "historical_source"
                and type(bound.get("start")) is int and type(bound.get("end")) is int
                and 0 <= bound["start"] <= start < end <= bound["end"] <= len(body)
                for bound in ranges if isinstance(bound,Mapping))
        if not valid:
            errors.append(f"The evidence for content signal {signal!r} does not match an exact passage on a historical source page.")
            continue
        verified.append({"signal":signal,"start":start,"end":end,"quote":quote,"source_page":page,
                         "source_role":"historical_source"})
    if any(isinstance(item,Mapping) and item.get("signal") not in signals for item in annotations):
        errors.append("An evidence annotation names a content signal that was not declared for this record.")
    return verified, errors


def _markings(value: Any) -> tuple[str, ...]:
    if isinstance(value, str):
        return (value.strip(),) if value.strip() else ()
    if isinstance(value, Sequence):
        return tuple(str(item).strip() for item in value if str(item).strip())
    return ()


def _equity_records(doc: Mapping[str, Any]) -> list[dict[str, Any]]:
    raw: Any = doc.get("equities")
    if raw is None:
        raw = doc.get("equity_agencies", doc.get("other_agency_equities", []))
    if isinstance(raw, (str, Mapping)):
        raw = [raw]
    if not isinstance(raw, Sequence):
        return []
    records: list[dict[str, Any]] = []
    for item in raw:
        if isinstance(item, str):
            records.append({"agency": item, "equity_present": True})
        elif isinstance(item, Mapping):
            agency = item.get("agency", item.get("name"))
            if agency:
                records.append({**dict(item), "agency": str(agency)})
    return records


def _has_state_equity(
    doc: Mapping[str, Any],
    equities: Sequence[Mapping[str, Any]],
    aliases: Sequence[str],
) -> bool:
    if doc.get("state_equity") is True:
        return True
    if _is_state_agency(doc.get("originating_agency"), aliases):
        return True
    return any(
        equity.get("equity_present") is not False
        and _is_state_agency(equity.get("agency"), aliases)
        for equity in equities
    )


def _is_state_agency(value: Any, aliases: Sequence[str]) -> bool:
    key = _agency_key(value)
    return bool(key and key in {_agency_key(alias) for alias in aliases})


def _agency_key(value: Any) -> str:
    return re.sub(r"[^A-Z0-9]+", "", str(value or "").upper())


def _other_agency_record(doc: Mapping[str, Any], state_aliases: Sequence[str]) -> bool:
    if doc.get("other_agency_record") is True:
        return True
    origin = doc.get("originating_agency")
    return bool(origin and not _is_state_agency(origin, state_aliases))


def _first_declared_other_equity(doc: Mapping[str, Any]) -> str:
    reviewing = _agency_key(doc.get("reviewing_agency"))
    for equity in _equity_records(doc):
        agency = str(equity.get("agency") or "").strip()
        if not agency or _agency_key(agency) in {
            reviewing,
            "DEPARTMENTOFSTATE",
            "USDEPARTMENTOFSTATE",
            "STATE",
            "DOS",
        }:
            continue
        return agency
    return ""


def _guide_exemption(doc: Mapping[str, Any]) -> str | None:
    for key in (
        "approved_guide_exemption",
        "declassification_guide_exemption",
        "automatic_declassification_exemption",
    ):
        value = doc.get(key)
        if isinstance(value, Mapping):
            label = value.get("id", value.get("instruction", key))
            return str(label)
        if value:
            return str(value)
    instruction = str(doc.get("declassification_instruction") or "").strip().upper()
    if re.match(r"^(25X|50X|75X)", instruction):
        return instruction
    return None


def _combine_release_and_classification(
    *,
    classification_level: str,
    prior_status: str,
    declassification_candidate: bool | None,
    release_screen: Mapping[str, Any],
) -> tuple[bool | None, str]:
    classification_cleared_or_candidate = (
        prior_status == "FULL"
        or classification_level in {"UNCLASSIFIED", "SBU", "CUI"}
        or declassification_candidate is True
    )
    if not classification_cleared_or_candidate:
        return None, "BLOCKED_PENDING_CLASSIFICATION_ACTION"
    return release_screen.get("candidate"), str(release_screen.get("status"))


def _candidate_disposition(
    recommendation: str, release_candidate: bool | None, release_status: str
) -> str:
    if recommendation in {"SPECIALIST_REVIEW", "REFER", "HUMAN_REVIEW_REQUIRED"}:
        return recommendation
    if recommendation in {
        "NOT_YET_ELIGIBLE",
        "NOT_ELIGIBLE_FOR_AUTOMATIC_DECLASSIFICATION",
    }:
        return "CONTINUE_CURRENT_CONTROLS_PENDING_AUTHORIZED_REVIEW"
    if release_candidate is True and release_status == "CANDIDATE_FOR_PUBLIC_RELEASE":
        return "CANDIDATE_FULL_RELEASE"
    if release_candidate is True and release_status == "CANDIDATE_FOR_RELEASE_WITH_REDACTIONS":
        return "CANDIDATE_RELEASE_WITH_REDACTIONS"
    if release_candidate is False:
        return "CANDIDATE_CONTINUE_WITHHOLDING_UNDER_NONCLASSIFICATION_AUTHORITY"
    return "SEPARATE_RELEASE_REVIEW_REQUIRED"


def _result_rationale(result: PolicyResult) -> str:
    summaries = {
        "SPECIALIST_REVIEW": (
            "A specialist control gate matched. Route the record as listed; the engine cannot "
            "make a declassification or release determination."
        ),
        "REFER": (
            "Metadata identifies potential equity coordination. An authorized reviewer must verify "
            "the specific information, applicable agency/age eligibility, guidance and waiver; "
            "this is not an executed referral or a legal postponement."
        ),
        "HUMAN_REVIEW_REQUIRED": (
            "The public rules did not safely resolve all required metadata or guidance questions. "
            "An authorized reviewer must resolve the listed gates."
        ),
        "NOT_YET_ELIGIBLE": (
            "The record has not reached its basic December 31 automatic-declassification date."
        ),
        "NOT_ELIGIBLE_FOR_AUTOMATIC_DECLASSIFICATION": (
            "The record is outside the basic automatic-declassification population recorded in "
            "its metadata; another authorized review process may still apply."
        ),
        "NO_DECLASSIFICATION_REQUIRED": (
            "The record metadata indicates no classification action is needed, but public access "
            "still depends on the separate release screen."
        ),
        "REVIEW_FOR_DECLASSIFICATION": (
            "The record passed this limited triage without an unresolved routing gate and is a "
            "candidate for an authorized declassification review—not a final determination."
        ),
    }
    release_suffix = {
        "CANDIDATE_FOR_PUBLIC_RELEASE": " The separate release screen found no declared withholding.",
        "CANDIDATE_FOR_RELEASE_WITH_REDACTIONS": " The separate release screen calls for minimum necessary redactions.",
        "SEPARATE_REVIEW_REQUIRED": " A separate public-access review remains outstanding.",
        "BLOCKED_PENDING_CLASSIFICATION_ACTION": " Release remains blocked pending the classification action.",
    }.get(result.release_status, "")
    return summaries.get(result.recommendation, "Authorized human review is required.") + release_suffix


def _result_gates(result: PolicyResult) -> list[dict[str, str]]:
    gates = [
        {
            "action": "REFER",
            "description": f"{referral.agency}: {referral.required_action}",
        }
        for referral in result.referrals
    ]
    gates.extend(
        {"action": "RESOLVE_METADATA", "description": question}
        for question in result.unresolved_questions
    )
    if result.release_status in {
        "SEPARATE_REVIEW_REQUIRED",
        "SEGREGABILITY_REVIEW_REQUIRED",
    }:
        gates.append(
            {
                "action": "RELEASE_REVIEW",
                "description": "Complete the separate access, legal, privacy, and segregability review.",
            }
        )
    return gates


def _format_citations(sources: Sequence[SourceReference]) -> str:
    return "; ".join(
        f"{source.title}, {source.section}, page {source.page} — {source.uri}"
        for source in sources
    )


def _deduplicate_routes(routes: Iterable[Referral]) -> list[Referral]:
    result: list[Referral] = []
    seen: set[tuple[str, str]] = set()
    for route in routes:
        key = (_agency_key(route.agency), route.rule_id)
        if key not in seen:
            result.append(route)
            seen.add(key)
    return result


def _deduplicate_strings(values: Iterable[str]) -> list[str]:
    result: list[str] = []
    seen: set[str] = set()
    for value in values:
        normalized = str(value)
        if normalized and normalized not in seen:
            result.append(normalized)
            seen.add(normalized)
    return result


def _string_list(value: Any) -> list[str]:
    if isinstance(value, str):
        return [value] if value else []
    if isinstance(value, Sequence):
        return [str(item) for item in value if str(item)]
    return []


def _digest(value: Any) -> str:
    encoded = json.dumps(
        value,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
        default=_json_default,
    ).encode("utf-8")
    return sha256(encoded).hexdigest()


def _json_default(value: Any) -> str:
    if isinstance(value, (date, datetime, Path)):
        return str(value)
    return repr(value)


__all__ = [
    "AUTHORITY_DISCLAIMER",
    "Finding",
    "PolicyConfigurationError",
    "PolicyEngine",
    "PolicyResult",
    "Referral",
    "SourceReference",
    "evaluate_document",
]
