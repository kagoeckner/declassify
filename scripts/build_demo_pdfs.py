#!/usr/bin/env python3
"""Build clearly marked synthetic DoD-style records for the classroom demo."""

from __future__ import annotations

import hashlib
import html
import json
import shutil
import subprocess
import tempfile
from datetime import date, timedelta
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "data" / "demo_documents" / "pdfs"


SCENARIOS = [
    {
        "slug": "dod_logistics_closeout_1995",
        "record_id": "DOD-SYN-1995-001",
        "office": "OFFICE OF THE SECRETARY OF DEFENSE",
        "date": "18 April 1995",
        "iso_date": "1995-04-18",
        "to": "Director, Historical Records Review Division",
        "from": "Deputy Director, International Facilities Policy",
        "subject": "Closeout of Overseas Administrative Support Site BLUE HARBOR",
        "simulated_marking": "CUI",
        "summary": "Routine administrative closeout material concerning facilities support and Department of State coordination.",
        "paragraphs": [
            "1. Purpose. This memorandum closes the fictional BLUE HARBOR administrative support arrangement following expiration of the lease and completion of the property inventory. The site, organizations, people, and events described here are invented solely for software testing.",
            "2. Background. The Department of Defense used ordinary office space at a fictional overseas location to coordinate travel, supply receipts, and building maintenance. No intelligence activity, military operation, source, method, capability, or real diplomatic event is represented in this training record.",
            "3. Closeout actions. Accountable property was reconciled against a placeholder ledger. Furniture remained with the fictional lessor under a notional agreement. Communications accounts were closed, routine service contracts were ended, and administrative files were transferred to the records custodian.",
            "4. Department of State coordination. A fictional embassy management office reviewed the administrative language and recorded that the exercise contains no remaining State referral issue. This statement is scenario metadata, not an authentic agency concurrence or waiver determination.",
            "5. Records disposition. The memorandum and its enclosure are treated as permanently valuable for the exercise so that the portal can calculate the basic 25-year automatic-declassification milestone. Age alone does not authorize declassification or release.",
            "6. Recommendation. Submit the record for authorized declassification review using the current authenticated guide. If classification protection is removed, conduct a separate public-release review before disclosure.",
        ],
        "enclosure_title": "Administrative Closeout Checklist",
        "enclosure_rows": [
            ("Property inventory", "Complete", "Fictional ledger reconciled; no serial numbers retained"),
            ("Lease termination", "Complete", "Placeholder lessor acknowledged return"),
            ("Communications accounts", "Complete", "Administrative services closed"),
            ("State equity review", "Recorded complete", "Synthetic workflow fact only"),
            ("Operational equities", "None declared", "Must still be confirmed by an authorized reviewer"),
            ("Public-release review", "Complete for exercise", "No separate withholding declared"),
        ],
        "review_notes": [
            "Expected declassify route: REVIEW_FOR_DECLASSIFICATION.",
            "Expected candidate disposition: CANDIDATE_FULL_RELEASE.",
            "Teaching point: reaching the 25-year screen permits review; it does not itself change classification.",
        ],
        "upload": {
            "title": "DoD synthetic BLUE HARBOR logistics closeout memorandum",
            "classification": "CUI",
            "original_classification": "CUI",
            "originating_agency": "DEPARTMENT OF DEFENSE",
            "reviewing_agency": "DEPARTMENT OF DEFENSE",
            "equity_agencies": "DEPARTMENT OF STATE",
            "review_type": "AUTOMATIC",
            "permanent_historical_value": "true",
            "prior_declassification_status": "NONE",
            "state_equity": True,
            "equity_review_complete": True,
            "release_review_completed": True,
            "content_signals": [],
        },
    },
    {
        "slug": "dod_privacy_roster_1990",
        "record_id": "DOD-SYN-1990-002",
        "office": "WASHINGTON HEADQUARTERS SERVICES",
        "date": "30 June 1990",
        "iso_date": "1990-06-30",
        "to": "Chief, Records Declassification Branch",
        "from": "Director, Administrative Services Division",
        "subject": "Closure Report for Joint Administrative Working Group",
        "simulated_marking": "CUI",
        "summary": "Historically eligible administrative record containing a segregable personnel roster subject to separate privacy review.",
        "paragraphs": [
            "1. Purpose. This memorandum records the administrative closure of a fictional interagency working group. All names, identifiers, offices, and events are fabricated. They do not correspond to real personnel or government activity.",
            "2. Activity. The working group compared fictional filing conventions, drafted a generic records index, and recommended standardized transfer labels. It did not address operations, capabilities, sources, methods, weapons, or real foreign-government information.",
            "3. Classification review. The substantive narrative contains no declared continuing national-security equity in this scenario. An authorized reviewer must nevertheless apply the current guide rather than rely on this synthetic conclusion.",
            "4. Privacy review. Enclosure 1 contains placeholder birth months, home contact fields, and invented employee identifiers. Those fields are unnecessary to understand the historical work and are designated as candidate privacy redactions for the exercise.",
            "5. Segregability. The protected fields can be removed without withholding the roster roles or the remainder of the memorandum. This allows the portal to demonstrate why declassification and public release are separate decisions.",
            "6. Recommendation. Review the record for declassification, then release only after the synthetic personal fields identified in Enclosure 1 have been removed through an approved sanitization process.",
        ],
        "enclosure_title": "Working Group Roster",
        "enclosure_rows": [
            ("Alex Example", "Records clerk", "ID SYN-1047; birth month February; home field 555-0101"),
            ("Jordan Placeholder", "Administrative officer", "ID SYN-2084; birth month July; home field 555-0102"),
            ("Morgan Training", "Policy coordinator", "ID SYN-3169; birth month November; home field 555-0103"),
            ("Taylor Fiction", "Meeting recorder", "ID SYN-4220; birth month March; home field 555-0104"),
        ],
        "review_notes": [
            "Expected declassify route: REVIEW_FOR_DECLASSIFICATION.",
            "Expected candidate disposition: CANDIDATE_RELEASE_WITH_REDACTIONS.",
            "Teaching point: select only the invented ID, birth-month, and home-contact fields as candidate spans.",
        ],
        "upload": {
            "title": "DoD synthetic working-group closure report and privacy roster",
            "classification": "CUI",
            "original_classification": "CUI",
            "originating_agency": "DEPARTMENT OF DEFENSE",
            "reviewing_agency": "DEPARTMENT OF DEFENSE",
            "equity_agencies": "DEPARTMENT OF STATE",
            "review_type": "AUTOMATIC",
            "permanent_historical_value": "true",
            "prior_declassification_status": "NONE",
            "state_equity": True,
            "equity_review_complete": True,
            "release_review_completed": True,
            "release_withholding_authorities": "5 U.S.C. 552(b)(6) personal privacy (synthetic scenario)",
            "release_segregable": "true",
            "content_signals": [],
        },
    },
    {
        "slug": "dod_royal_family_coordination_1972",
        "record_id": "DOD-SYN-1972-003",
        "office": "OFFICE OF THE ASSISTANT SECRETARY OF DEFENSE",
        "date": "3 September 1972",
        "iso_date": "1972-09-03",
        "to": "Director, International Security Affairs",
        "from": "Country Programs Desk, Training Exercise Cell",
        "subject": "Ceremonial Visit Coordination—Kingdom of NORTHSTAR",
        "simulated_marking": "CONFIDENTIAL",
        "summary": "DoD memorandum discussing a foreign royal family and containing a Department of State equity.",
        "paragraphs": [
            "1. Purpose. This training memorandum summarizes protocol questions for a fictional ceremonial visit by the royal household of the invented Kingdom of NORTHSTAR. It contains no facts about an actual country, family, official, negotiation, or military relationship.",
            "2. Proposed activity. The notional itinerary includes a ceremonial arrival, a museum visit, and an administrative briefing. Locations and dates are placeholders. No operational movement, protective detail, communications procedure, or real vulnerability is stated.",
            "3. Royal-household discussion. The fictional defense office recorded differing views within the invented royal household about the order of ceremonial events and the titles to be used in a printed program. This passage exists only to trigger the controlled royal-family signal in the demonstration.",
            "4. Department of State equity. Protocol and diplomatic language is identified as State equity. The exercise assumes that a current referral waiver may contain broad age-based examples, but a mandatory royal-family exception must be evaluated first.",
            "5. Authority. No DoD reviewer may treat the age of this record or a general waiver example as authority to resolve the State equity. The referral result does not decide classification and does not authorize public release.",
            "6. Recommendation. Route the identified equity to the Department of State through the authorized process and preserve the remaining DoD review record.",
        ],
        "enclosure_title": "Protocol Issues Log",
        "enclosure_rows": [
            ("Program titles", "State equity", "Royal-household preference described in synthetic paragraph 3"),
            ("Ceremonial sequence", "State equity", "No security or operational detail included"),
            ("Museum visit", "Routine", "Invented venue and date"),
            ("Printed materials", "Routine", "Placeholder design only"),
        ],
        "review_notes": [
            "Expected declassify route: REFER.",
            "Expected referral target: Department of State.",
            "Teaching point: STATE-REFER-ROYAL-FAMILY overrides a broader do-not-refer example.",
        ],
        "upload": {
            "title": "DoD synthetic NORTHSTAR ceremonial-visit coordination memorandum",
            "classification": "CONFIDENTIAL",
            "original_classification": "CONFIDENTIAL",
            "originating_agency": "DEPARTMENT OF DEFENSE",
            "reviewing_agency": "DEPARTMENT OF DEFENSE",
            "equity_agencies": "DEPARTMENT OF STATE",
            "review_type": "AUTOMATIC",
            "permanent_historical_value": "true",
            "prior_declassification_status": "NONE",
            "state_equity": True,
            "equity_review_complete": True,
            "release_review_completed": False,
            "content_signals": ["royal_family_discussion"],
        },
    },
    {
        "slug": "dod_rd_control_gate_1988",
        "record_id": "DOD-SYN-1988-004",
        "office": "OFFICE OF THE UNDER SECRETARY OF DEFENSE",
        "date": "11 February 1988",
        "iso_date": "1988-02-11",
        "to": "Director, Records and Security Review",
        "from": "Special Programs Administrative Office",
        "subject": "Control-Marking Reconciliation for Project LANTERN",
        "simulated_marking": "SECRET // RD (SIMULATED)",
        "summary": "Administrative memorandum bearing an RD marking that requires specialist review by the Department of Energy.",
        "paragraphs": [
            "1. Safety notice. This document contains no nuclear, weapons, scientific, engineering, design, yield, material, production, stockpile, vulnerability, or operational information. The letters RD appear only as a synthetic control marking for a classroom routing exercise.",
            "2. Purpose. The fictional Project LANTERN office discovered inconsistent handling labels on an empty administrative folder and requested a records-control determination. No substantive project attachment is included or described.",
            "3. Administrative history. The folder index lists a placeholder meeting date, a fictional office symbol, and a notation that a specialist should confirm whether the simulated RD marking was applied or removed through proper authority.",
            "4. Specialist boundary. DoD personnel conducting ordinary automatic-declassification review must not infer that age, lack of technical text, or an apparent clerical error removes an RD or FRD designation. The record must follow the authorized DOE/DoD channel.",
            "5. Scope. The portal may identify the marking and propose a route. It cannot determine whether real information is Restricted Data, whether a designation was valid, or whether DOE has removed it.",
            "6. Recommendation. Suspend ordinary review and obtain a specialist determination. Continue no declassification or release action based solely on this training memorandum.",
        ],
        "enclosure_title": "Folder-Control Inventory",
        "enclosure_rows": [
            ("Folder cover", "SECRET // RD (simulated)", "Administrative label only"),
            ("Attachment A", "Not present", "No technical content supplied"),
            ("Disposition card", "Specialist confirmation required", "No removal authority recorded"),
            ("Release review", "Not started", "Classification authority must be resolved first"),
        ],
        "review_notes": [
            "Expected declassify route: SPECIALIST_REVIEW.",
            "Expected referral target: Department of Energy.",
            "Teaching point: the RD/FRD gate takes precedence over age, waiver, and ordinary review.",
        ],
        "upload": {
            "title": "DoD synthetic Project LANTERN control-marking reconciliation",
            "classification": "SECRET",
            "original_classification": "SECRET",
            "originating_agency": "DEPARTMENT OF DEFENSE",
            "reviewing_agency": "DEPARTMENT OF DEFENSE",
            "equity_agencies": "DEPARTMENT OF ENERGY",
            "review_type": "AUTOMATIC",
            "permanent_historical_value": "true",
            "prior_declassification_status": "NONE",
            "state_equity": False,
            "equity_review_complete": True,
            "release_review_completed": False,
            "content_signals": ["restricted_data"],
        },
    },
    {
        "slug": "dod_joint_equity_review_1999",
        "record_id": "DOD-SYN-1999-005",
        "office": "DEPARTMENT OF DEFENSE",
        "date": "21 November 1999",
        "iso_date": "1999-11-21",
        "to": "Chief, Joint Records Review Team",
        "from": "Office of the DoD Executive Secretary",
        "subject": "Equity Reconciliation for Joint Planning Record ORCHARD",
        "simulated_marking": "TS/SCI (SIMULATED)",
        "summary": "Joint intelligence record containing a National Security Agency equity that requires later agency review.",
        "paragraphs": [
            "1. Safety notice. Project ORCHARD, its participants, and its records are entirely fictional. This memorandum contains no intelligence sources, methods, collection details, cryptologic facts, capabilities, targets, operations, or real foreign-government information.",
            "2. Purpose. The record demonstrates review sequencing when a DoD-origin document contains an unresolved equity belonging to another agency. The simulated historical marking is included only to test the portal's authority gates.",
            "3. DoD material. The DoD portion consists of meeting logistics, a generic agenda, and a records-transfer instruction. These facts do not resolve the disposition of the separately identified agency equity.",
            "4. Other-agency equity. The metadata records a National Security Agency equity with a potential approved exemption and no completed concurrence. The exercise does not describe the substance of that equity.",
            "5. State coordination. A State equity is also recorded, but the State routing question is deferred while the unresolved TS/SCI other-agency equity remains. A State waiver cannot clear an NSA equity.",
            "6. Recommendation. Refer the identified portion through the authorized interagency channel. Do not infer the receiving agency's decision, and retain a separate release-review gate after classification questions are resolved.",
        ],
        "enclosure_title": "Equity Reconciliation Matrix",
        "enclosure_rows": [
            ("DoD administrative material", "Department of Defense", "Ready for authorized DoD review"),
            ("Placeholder joint equity A", "National Security Agency", "Referral required; substance omitted"),
            ("Placeholder diplomatic equity B", "Department of State", "Routing deferred pending other equities"),
            ("Public-release review", "Separate authority", "Not completed"),
        ],
        "review_notes": [
            "Expected declassify route: REFER.",
            "Expected referral target: National Security Agency.",
            "Teaching point: another agency's equity remains independent of State waiver logic.",
        ],
        "upload": {
            "title": "DoD synthetic ORCHARD joint-equity reconciliation memorandum",
            "classification": "TS/SCI",
            "original_classification": "TS/SCI",
            "originating_agency": "DEPARTMENT OF DEFENSE",
            "reviewing_agency": "DEPARTMENT OF DEFENSE",
            "equity_agencies": "NATIONAL SECURITY AGENCY, DEPARTMENT OF STATE",
            "review_type": "AUTOMATIC",
            "permanent_historical_value": "true",
            "prior_declassification_status": "NONE",
            "state_equity": True,
            "other_agency_record": True,
            "referral_required": True,
            "equity_review_complete": True,
            "release_review_completed": False,
            "content_signals": [],
        },
    },
]


ADDITIONAL_RECORDS = [
    ("1974-02-14", "14 February 1974", "Cedar Ledger", "requisition", "field generator and power-distribution sets", "CUI"),
    ("1976-05-09", "9 May 1976", "Harbor Lantern", "movement", "exercise convoy movement schedule", "CONFIDENTIAL"),
    ("1978-07-21", "21 July 1978", "Silver Archive", "risk", "forward airfield resupply risk assessment", "SECRET"),
    ("1980-01-12", "12 January 1980", "North Bridge", "administrative", "headquarters office relocation", "CUI"),
    ("1981-10-03", "3 October 1981", "Cobalt File", "requisition", "tactical radio battery replenishment", "CUI"),
    ("1983-03-17", "17 March 1983", "Maple Desk", "movement", "battalion field-training deployment", "CONFIDENTIAL"),
    ("1984-08-01", "1 August 1984", "Quiet Harbor", "risk", "port reception and onward-movement assessment", "SECRET"),
    ("1985-11-22", "22 November 1985", "Granite Shelf", "administrative", "records storage consolidation", "CUI"),
    ("1986-04-06", "6 April 1986", "Amber Register", "requisition", "cold-weather clothing resupply", "CUI"),
    ("1987-09-13", "13 September 1987", "Pine Annex", "movement", "aviation detachment redeployment", "SECRET"),
    ("1989-12-04", "4 December 1989", "Clear Ledger", "risk", "night convoy safety assessment", "CONFIDENTIAL"),
    ("1991-02-19", "19 February 1991", "Blue Cabinet", "administrative", "joint committee file disposition", "CUI"),
    ("1992-06-25", "25 June 1992", "Civic Folder", "requisition", "deployable medical supply package", "CUI"),
    ("1993-10-08", "8 October 1993", "West Index", "movement", "rail loading and unit movement plan", "SECRET"),
    ("1994-01-27", "27 January 1994", "Federal Quill", "risk", "command communications continuity assessment", "SECRET"),
    ("1996-05-15", "15 May 1996", "Stone Receipt", "administrative", "procurement receipt reconciliation", "CUI"),
    ("1997-07-07", "7 July 1997", "Open Shelf", "requisition", "vehicle repair-parts request", "CUI"),
    ("1998-03-30", "30 March 1998", "Copper Binder", "movement", "airlift rotation and passenger manifest plan", "SECRET"),
    ("1999-11-18", "18 November 1999", "Union Ledger", "risk", "installation force-protection risk assessment", "SECRET"),
    ("2000-06-02", "2 June 2000", "Capital Archive", "administrative", "office services and property turnover", "CUI"),
]


def themed_content(kind: str, project: str, activity: str, code: str) -> dict:
    if kind == "requisition":
        return {
            "from": "Chief, Materiel Readiness Branch",
            "subject": f"Requisition status—{project} {activity}",
            "summary": f"Materiel requisition and shortfall memorandum for {activity}.",
            "paragraphs": [
                f"1. Purpose. This memorandum reports the status of requisitions supporting the {project} requirement for {activity} and identifies items requiring command attention before the next readiness cycle.",
                "2. Requirement. The supported organization validated quantities against its authorized equipment list, on-hand balance, due-in register, and thirty-day consumption estimate. The request consolidates routine replacement demand and does not increase the unit authorization.",
                f"3. Supply action. Requisition series {code}-41 through {code}-46 was submitted through the supporting supply activity. Available stocks will fill the highest-priority lines; remaining quantities are recorded as back orders pending depot release.",
                "4. Readiness effect. Current stocks support training and essential maintenance through the end of the month. Two delayed lines could reduce equipment availability if they are not received before the scheduled field period; controlled substitution is acceptable for one line.",
                "5. Transportation and receipt. Routine items will move by surface freight to the installation receiving point. The property-book section will inspect shipments, post receipts, and report damaged or missing quantities within twenty-four hours.",
                "6. Action requested. The materiel manager should confirm the estimated ship dates shown in the enclosure and advise whether the two priority lines can be redistributed from regional stocks.",
            ],
            "enclosure_title": f"{project} Requisition Status Register",
            "enclosure_rows": [
                (f"{code}-41", "Priority 03 / due in", "Primary equipment set; depot release pending"),
                (f"{code}-42", "Priority 03 / shipped", "Surface movement to installation receiving point"),
                (f"{code}-43", "Priority 06 / partial", "Authorized substitute accepted for half the quantity"),
                (f"{code}-44", "Priority 06 / back order", "No immediate training effect"),
                (f"{code}-45", "Routine / received", "Inspection complete; receipt posted"),
            ],
        }
    if kind == "movement":
        return {
            "from": "Chief, Joint Movement Control Section",
            "subject": f"Movement instructions—{project} {activity}",
            "summary": f"Historical unit-movement planning memorandum for {activity}.",
            "paragraphs": [
                f"1. Purpose. This memorandum establishes coordinating instructions for the {project} {activity} and assigns movement windows to participating elements.",
                "2. Concept. Personnel and equipment will move in three serials from the home station to the exercise area. Advance parties will open the reception point, main bodies will follow after route clearance, and sustainment vehicles will close the movement.",
                f"3. Sequence. Serial {code}-A will depart at 0430, Serial {code}-B at 0615, and Serial {code}-C at 0800 on the scheduled movement day. Units will report crossing the designated control points but will not halt on the primary route except for safety.",
                "4. Movement control. Convoy commanders will maintain interval, enforce vehicle inspections, and report delays through the movement-control net. Disabled vehicles will clear the roadway and rejoin only after the recovery section confirms safe operation.",
                "5. Support. The destination support team will establish fuel, maintenance, billeting, and medical reception before arrival of the main body. Passenger counts and vehicle totals will be reconciled at the release point.",
                "6. Coordinating instructions. Subordinate elements will acknowledge their window, submit final load data, and identify any change that could affect route capacity no later than 1600 on the preceding duty day.",
            ],
            "enclosure_title": f"{project} Movement Control Table",
            "enclosure_rows": [
                (f"Serial {code}-A", "Advance party / 0430", "Reception and communications teams"),
                (f"Serial {code}-B", "Main body / 0615", "Personnel carriers and command vehicles"),
                (f"Serial {code}-C", "Support / 0800", "Maintenance, supply, and recovery vehicles"),
                ("Control Point 1", "Movement control team", "Report passage; no scheduled halt"),
                ("Release point", "Destination support team", "Reconcile personnel and vehicle totals"),
            ],
        }
    if kind == "risk":
        return {
            "from": "Chief, Plans and Readiness Assessment Division",
            "subject": f"Operational risk assessment—{project} {activity}",
            "summary": f"Operational risk assessment addressing {activity}.",
            "paragraphs": [
                f"1. Purpose. This memorandum summarizes the command risk assessment for the {project} {activity} and records the controls required before execution.",
                "2. Conditions. The planning team evaluated personnel readiness, equipment status, weather, route or facility capacity, communications, medical support, and the ability of supporting organizations to respond to delay or disruption.",
                "3. Principal hazards. The most significant concerns are congestion during peak activity, reduced visibility, communications interruption, and insufficient recovery capacity if two events occur at the same time. No single hazard is assessed as prohibiting the activity.",
                "4. Controls. Leaders will stagger high-volume actions, conduct a communications check before execution, position recovery and medical support at the primary control point, and establish a decision time for delay if weather falls below the approved threshold.",
                "5. Residual risk. With controls in place, the planning team assesses the overall residual risk as moderate. The operations officer will reassess conditions immediately before execution and elevate any increase beyond the approving authority's acceptance level.",
                "6. Action requested. Participating offices will confirm completion of assigned controls and report unresolved shortfalls at the final coordination meeting.",
            ],
            "enclosure_title": f"{project} Risk Control Worksheet",
            "enclosure_rows": [
                ("Congestion", "Moderate", "Stagger activity and control entry times"),
                ("Reduced visibility", "Moderate", "Weather decision point and alternate window"),
                ("Communications loss", "Low after controls", "Pre-execution check and backup net"),
                ("Vehicle or equipment failure", "Moderate", "Dedicated recovery team at control point"),
                ("Medical response delay", "Low after controls", "Aid station alerted before execution"),
            ],
        }
    return {
        "from": "Chief, Administrative Services Division",
        "subject": f"Administrative action—{project} {activity}",
        "summary": f"Routine office memorandum concerning {activity}.",
        "paragraphs": [
            f"1. Purpose. This memorandum records completion of the {project} {activity} and identifies the remaining administrative actions.",
            "2. Scope. The responsible office reviewed correspondence files, property records, service agreements, recurring reports, and pending staff actions associated with the activity.",
            "3. Property. Furniture, office equipment, accountable forms, and keys were compared with the hand receipt. Serviceable items were transferred to the successor office and all discrepancies were entered on the adjustment register.",
            "4. Services. Telephone, copying, courier, custodial, and supply-delivery arrangements were either transferred or terminated. Final invoices were sent to the supporting budget office for reconciliation.",
            "5. Records. Permanent correspondence and approval instruments were indexed and placed in numbered cartons. Duplicate convenience copies were removed after the file custodian verified the official record set.",
            "6. Action requested. Addressees will report corrections within ten working days. If no correction is received, the administrative account and transfer register will be considered final.",
        ],
        "enclosure_title": f"{project} Administrative Action Register",
        "enclosure_rows": [
            ("Property hand receipt", "Reconciled", "Successor custodian signed transfer"),
            ("Office services", "Closed or transferred", "Final invoices sent to budget office"),
            ("Correspondence file", "Indexed", "Official record placed in transfer cartons"),
            ("Keys and access media", "Returned", "Receipt retained by facilities office"),
            ("Open staff actions", "Two remaining", "Suspense dates assigned to successor office"),
        ],
    }


def additional_scenario(index: int, record: tuple[str, str, str, str, str, str]) -> dict:
    iso_date, display_date, project, kind, activity, classification = record
    year = iso_date[:4]
    number = index + 7
    code = project.upper().replace(" ", "_")
    simulated_marking = classification
    content = themed_content(kind, project, activity, code)
    return {
        "slug": f"dod_{project.lower().replace(' ', '_')}_{year}",
        "record_id": f"DOD-SYN-{year}-{number:03d}",
        "office": [
            "WASHINGTON HEADQUARTERS SERVICES",
            "DEFENSE LOGISTICS AGENCY",
            "OFFICE OF THE SECRETARY OF DEFENSE",
            "DEPARTMENT OF DEFENSE RECORDS OFFICE",
        ][index % 4],
        "date": display_date,
        "iso_date": iso_date,
        "to": "Director, Historical Records Review Division",
        "from": content["from"],
        "subject": content["subject"],
        "simulated_marking": simulated_marking,
        "summary": content["summary"],
        "paragraphs": content["paragraphs"],
        "enclosure_title": content["enclosure_title"],
        "enclosure_rows": content["enclosure_rows"],
        "review_notes": [
            "Expected declassify route: REVIEW_FOR_DECLASSIFICATION.",
            "Expected candidate disposition: CANDIDATE_FULL_RELEASE.",
            "Teaching point: exact 25-year eligibility opens review but does not determine release.",
        ],
        "upload": {
            "title": f"DoD {project} {activity} memorandum",
            "classification": classification,
            "original_classification": classification,
            "originating_agency": "DEPARTMENT OF DEFENSE",
            "reviewing_agency": "DEPARTMENT OF DEFENSE",
            "equity_agencies": "",
            "review_type": "AUTOMATIC",
            "permanent_historical_value": "true",
            "prior_declassification_status": "NONE",
            "state_equity": False,
            "equity_review_complete": True,
            "release_review_completed": True,
            "content_signals": [],
        },
    }


SCENARIOS.extend(
    additional_scenario(index, record) for index, record in enumerate(ADDITIONAL_RECORDS)
)


RETENTION_RECORDS = [
    {
        "slug": "dod_watchtower_access_1996",
        "record_id": "DOD-SYN-1996-026",
        "date": "12 December 1996",
        "iso_date": "1996-12-12",
        "project": "WATCHTOWER ACCESS",
        "subject": "Continuing protection assessment—WATCHTOWER ACCESS installation entry controls",
        "marking": "SECRET",
        "summary": "Force-protection memorandum describing entry-control vulnerabilities and a response sequence that remain in active use.",
        "rationale": "The installation still uses the described covert entry indicators and response sequence. Release could expose a current force-protection weakness and help someone evade security.",
        "paragraphs": [
            "1. Purpose. This memorandum evaluates the WATCHTOWER ACCESS entry-control system and records the indicators used to detect a coordinated attempt to enter the installation under false credentials.",
            "2. Continuing use. The 2026 synthetic guide review confirms that the same layered access concept, challenge sequence, and alternate screening arrangement remain in active use at the fictional installation.",
            "3. Vulnerability. The record identifies the order in which guards shift from routine screening to concealed secondary checks. Knowledge of that sequence would allow an adversary to recognize the transition and adapt before interdiction.",
            "4. Damage assessment. Disclosure could reduce warning time, expose a present force-protection weakness, and increase the likelihood of unauthorized access to a controlled area.",
            "5. Segregability. Administrative staffing totals and historical dates are separable, but the entry indicators, response order, and alternate-control description form the core of the memorandum.",
            "6. Recommendation. Retain classification under the fictional current guide entry pending independent reviewer concurrence and the next scheduled damage reassessment.",
        ],
        "enclosure_title": "WATCHTOWER Continuing-Harm Review Matrix",
        "enclosure_rows": [
            ("Challenge sequence", "Still in use", "Reveals current defensive transition"),
            ("Covert indicators", "Still in use", "Would permit recognition and avoidance"),
            ("Alternate screening", "Current contingency", "Exposes response vulnerability"),
            ("Historical staffing totals", "Segregable", "No continuing classification asserted"),
            ("Next reassessment", "2028", "Independent damage review required"),
        ],
    },
    {
        "slug": "dod_night_signal_1997",
        "record_id": "DOD-SYN-1997-027",
        "date": "24 March 1997",
        "iso_date": "1997-03-24",
        "project": "NIGHT SIGNAL",
        "subject": "Continuing protection assessment—NIGHT SIGNAL authentication architecture",
        "marking": "TOP SECRET",
        "summary": "Communications-security assessment describing an authentication architecture that remains operationally analogous to a current system.",
        "rationale": "The authentication design and compromise indicators are still similar to a current system. Release could help an adversary disrupt or imitate protected communications.",
        "paragraphs": [
            "1. Purpose. This memorandum records the authentication architecture and compromise indicators used by the fictional NIGHT SIGNAL command communications network.",
            "2. Continuing use. A 2026 synthetic security review determined that the architecture, fallback relationship, and compromise-recognition logic remain operationally analogous to the current network.",
            "3. Sensitive element. The record explains how authentication states relate across primary and alternate channels and identifies the condition that causes operators to enter the fallback mode.",
            "4. Damage assessment. Disclosure would help an adversary distinguish genuine traffic from protective transitions, time a disruption, and increase the chance of defeating command authentication.",
            "5. Scope. Equipment nomenclature and historical procurement quantities may be released separately; the architecture and compromise indicators require continued protection as a connected information element.",
            "6. Recommendation. Retain classification and forward the specific current-damage rationale for independent internal concurrence.",
        ],
        "enclosure_title": "NIGHT SIGNAL Protection Review",
        "enclosure_rows": [
            ("Authentication relationship", "Current analogue", "Reveals protected architecture"),
            ("Fallback trigger", "Still applicable", "Enables disruption timing"),
            ("Compromise indicators", "Still applicable", "Supports traffic discrimination"),
            ("Procurement totals", "Segregable", "Historical administrative information"),
            ("Review interval", "Two years", "Revalidate operational similarity"),
        ],
    },
    {
        "slug": "dod_iron_veil_1998",
        "record_id": "DOD-SYN-1998-028",
        "date": "17 August 1998",
        "iso_date": "1998-08-17",
        "project": "IRON VEIL",
        "subject": "Continuing protection assessment—IRON VEIL defensive-system limitations",
        "marking": "TOP SECRET",
        "summary": "Capability assessment identifying defensive-system thresholds and failure modes that remain relevant to a current platform.",
        "rationale": "The detection limits and failure modes still apply to a current defensive platform. Release could show an adversary how to operate below the system's effective detection range.",
        "paragraphs": [
            "1. Purpose. This memorandum summarizes test observations concerning the fictional IRON VEIL defensive system and identifies the conditions under which detection performance declines.",
            "2. Continuing relevance. The 2026 synthetic program review confirms that a current platform retains the same underlying detection relationship and compensating operating procedure.",
            "3. Limitation. The memorandum correlates environmental conditions with the point at which the system shifts to a less capable mode and describes the operator cue associated with that transition.",
            "4. Damage assessment. Disclosure would allow an adversary to select conditions and behavior designed to remain below the effective detection envelope of a current defensive capability.",
            "5. Segregability. General program history is separable, but the threshold relationship, failure mode, and compensating procedure must be assessed together to avoid reconstructing the vulnerability.",
            "6. Recommendation. Retain classification until the current platform no longer shares the described limitation or an authorized guide revision changes the protection requirement.",
        ],
        "enclosure_title": "IRON VEIL Continuing-Relevance Matrix",
        "enclosure_rows": [
            ("Detection relationship", "Current", "Exposes effective operating envelope"),
            ("Mode transition", "Current", "Identifies degraded condition"),
            ("Operator cue", "Current", "Supports adversary confirmation"),
            ("Program chronology", "Segregable", "Historical context only"),
            ("Termination condition", "Platform replacement", "Reassess when limitation ends"),
        ],
    },
    {
        "slug": "dod_quiet_liaison_1999",
        "record_id": "DOD-SYN-1999-029",
        "date": "6 May 1999",
        "iso_date": "1999-05-06",
        "project": "QUIET LIAISON",
        "subject": "Continuing protection assessment—QUIET LIAISON source-protection method",
        "marking": "TOP SECRET",
        "summary": "Source-protection memorandum describing a liaison method and identifying pattern that remain in continuing use.",
        "rationale": "The liaison method and identifying pattern are still in use. Release could identify a protected human source, endanger that person, and damage intelligence cooperation.",
        "paragraphs": [
            "1. Purpose. This memorandum documents the fictional QUIET LIAISON contact method and the administrative pattern used to protect the identity of a long-term human source.",
            "2. Continuing use. The 2026 synthetic source review confirms that the source relationship remains active and that the identifying pattern continues to appear in protected liaison records.",
            "3. Sensitive element. The memorandum connects a cover activity, timing convention, and reporting pattern that would permit an informed reader to distinguish the source from other liaison contacts.",
            "4. Damage assessment. Disclosure could identify the source, endanger an individual, terminate access, and reduce the willingness of other partners to cooperate with the United States.",
            "5. Segregability. Routine meeting administration is separable, but the linked cover, timing, and reporting details cannot be released individually without enabling reconstruction.",
            "6. Recommendation. Retain classification while the fictional source remains active and require a source-protection review before any later declassification action.",
        ],
        "enclosure_title": "QUIET LIAISON Protection Matrix",
        "enclosure_rows": [
            ("Contact method", "Active", "Could identify protected source"),
            ("Timing convention", "Active", "Contributes to identifying pattern"),
            ("Reporting pattern", "Active", "Confirms source relationship"),
            ("Meeting administration", "Segregable", "No source detail"),
            ("Review trigger", "Source closure", "Reassess after protection need ends"),
        ],
    },
    {
        "slug": "dod_sentinel_node_2000",
        "record_id": "DOD-SYN-2000-030",
        "date": "15 July 2000",
        "iso_date": "2000-07-15",
        "project": "SENTINEL NODE",
        "subject": "Continuing protection assessment—SENTINEL NODE command-site vulnerabilities",
        "marking": "SECRET",
        "summary": "Continuity memorandum identifying alternate command-site dependencies and failure points still shared by a current facility.",
        "rationale": "A current facility still shares the alternate command site's dependencies and failure points. Release could help an adversary disrupt continuity operations.",
        "paragraphs": [
            "1. Purpose. This memorandum assesses dependencies affecting the fictional SENTINEL NODE alternate command site and records corrective actions following a continuity exercise.",
            "2. Continuing use. A 2026 synthetic facilities review confirms that the current alternate site still depends on the same utility path, communications transition, and limited recovery sequence.",
            "3. Vulnerability. The record identifies the common dependency that can disable both the primary transition path and its nominal backup during a narrow operating condition.",
            "4. Damage assessment. Disclosure would enable targeted disruption of continuity operations, delay transfer of command functions, and reveal the recovery sequence used during the outage.",
            "5. Segregability. Exercise attendance and general chronology are separable; the shared dependency, failure condition, and recovery order remain a connected protected element.",
            "6. Recommendation. Retain classification until the shared dependency is eliminated and a new damage assessment confirms that the recovery sequence no longer requires protection.",
        ],
        "enclosure_title": "SENTINEL NODE Vulnerability Review",
        "enclosure_rows": [
            ("Shared dependency", "Still present", "Could disable primary and backup paths"),
            ("Transition condition", "Still present", "Reveals narrow failure window"),
            ("Recovery sequence", "Still used", "Supports continuity disruption"),
            ("Exercise chronology", "Segregable", "Historical context only"),
            ("Termination condition", "Dependency removal", "Reassess after remediation"),
        ],
    },
]


def retention_scenario(item: dict) -> dict:
    return {
        **item,
        "office": "OFFICE OF THE SECRETARY OF DEFENSE",
        "to": "Director, Historical Records Review Division",
        "from": "Chief, Security Classification Review Division",
        "simulated_marking": item["marking"],
        "review_notes": [
            "Expected analyst option: RETAIN CLASSIFICATION.",
            "Expected route: internal reviewer concurrence.",
            "Teaching point: age alone does not overcome a specific current-damage determination.",
        ],
        "upload": {
            "title": f"DoD {item['project']} continuing-protection memorandum",
            "classification": item["marking"],
            "original_classification": item["marking"],
            "originating_agency": "DEPARTMENT OF DEFENSE",
            "reviewing_agency": "DEPARTMENT OF DEFENSE",
            "equity_agencies": "",
            "review_type": "AUTOMATIC",
            "permanent_historical_value": "true",
            "prior_declassification_status": "NONE",
            "state_equity": False,
            "equity_review_complete": True,
            "release_review_completed": False,
            "approved_guide_exemption": "25X1-SYNTHETIC-CURRENT-DAMAGE",
            "retention_recommended": True,
            "retention_rationale": item["rationale"],
            "content_signals": [],
        },
    }


SCENARIOS.extend(retention_scenario(item) for item in RETENTION_RECORDS)


SERIOUS_RECORDS = [
    ("1973-04-18", "18 April 1973", "Crimson Atlas", "intelligence", "foreign armored-force readiness and mobilization capacity", "SECRET", False),
    ("1975-09-07", "7 September 1975", "Granite Balance", "stockpile", "theater war-reserve munitions and replenishment capacity", "SECRET", False),
    ("1977-01-22", "22 January 1977", "Polar Watch", "force_posture", "foreign naval deployment patterns and surge posture", "TOP SECRET", False),
    ("1979-06-11", "11 June 1979", "Ember Key", "stockpile", "chemical-defense materiel holdings and regional distribution", "CONFIDENTIAL", False),
    ("1982-02-03", "3 February 1982", "Silent Meridian", "intelligence", "integrated foreign air-defense readiness and command relationships", "TOP SECRET", False),
    ("1984-10-29", "29 October 1984", "Iron Ledger", "stockpile", "precision-guided munition stocks and wartime expenditure assumptions", "SECRET", False),
    ("1986-07-14", "14 July 1986", "Northern Glass", "force_posture", "rapid-reinforcement force posture and mobilization dependencies", "SECRET", False),
    ("1988-11-05", "5 November 1988", "Deep Current", "intelligence", "submarine operating-pattern assessment derived from compartmented collection", "TS/SCI", True),
    ("1989-05-26", "26 May 1989", "Ashen Shield", "vulnerability", "missile-warning coverage limitations and compensating procedures", "TOP SECRET", True),
    ("1990-12-12", "12 December 1990", "Desert Ledger", "stockpile", "theater fuel, ammunition, and repair-part endurance", "SECRET", False),
    ("1991-08-19", "19 August 1991", "Bronze Horizon", "intelligence", "foreign combat-loss recovery and remaining force capability", "SECRET", False),
    ("1992-04-02", "2 April 1992", "Quiet Vector", "intelligence", "foreign electronic order of battle and command-node relationships", "SECRET", False),
    ("1993-02-16", "16 February 1993", "Resolute Crown", "stockpile", "prepositioned war-reserve stocks and host-nation access dependencies", "SECRET", False),
    ("1994-09-28", "28 September 1994", "Sapphire Net", "intelligence", "foreign command-network assessment derived from compartmented signals intelligence", "TS/SCI", True),
    ("1995-03-09", "9 March 1995", "Copper Spear", "force_posture", "air-expeditionary basing posture and sortie-generation dependencies", "SECRET", False),
    ("1996-10-21", "21 October 1996", "Black Orchard", "stockpile", "strategic-lift spare-engine reserves and depot regeneration capacity", "CONFIDENTIAL", False),
    ("1997-05-30", "30 May 1997", "Winter Compass", "intelligence", "foreign ballistic-missile development and test-program outlook", "TOP SECRET", True),
    ("1998-12-03", "3 December 1998", "Gray Bastion", "vulnerability", "joint command infrastructure dependencies and single points of failure", "SECRET", True),
    ("1999-07-27", "27 July 1999", "Red Quarry", "stockpile", "special-operations communications and mobility equipment reserves", "SECRET", False),
    ("2001-08-01", "1 August 2001", "Sentinel Reach", "intelligence", "integrated assessment of an emerging regional military threat", "TOP SECRET", True),
]


def serious_content(kind: str, project: str, focus: str, marking: str, retain: bool) -> dict:
    damage = {
        "CONFIDENTIAL": "cause damage by revealing readiness limitations and planning assumptions",
        "SECRET": "cause serious damage by exposing operational capacity, dependencies, or exploitable shortfalls",
        "TOP SECRET": "cause exceptionally grave damage by exposing strategic warning judgments or critical defense vulnerabilities",
        "TS/SCI": "cause exceptionally grave damage and expose compartmented intelligence sources or methods",
    }[marking]
    if kind == "intelligence":
        paragraphs = [
            f"1. Purpose. This memorandum provides the {project} intelligence assessment of {focus} for senior defense planning and warning staffs.",
            "2. Key judgment. The assessment compares observed readiness activity, force availability, training tempo, logistics support, and command behavior to the fictional baseline maintained by the joint intelligence staff.",
            "3. Indicators. Analysts evaluated multiple synthetic reporting streams and distinguished confirmed observations from analytic inference. The enclosure records confidence, principal indicators, and plausible alternative explanations.",
            "4. Outlook. The assessed force can alter its readiness posture faster than routine administrative reporting would indicate, but significant transportation, maintenance, and command dependencies constrain sustained operations.",
            f"5. Damage assessment. Unauthorized disclosure could {damage}. The scenario contains no real country, force, collection access, target, or capability.",
            "6. Review recommendation. Apply the current authorized guide to the specific judgments and source descriptions; do not infer protection merely from the original marking.",
        ]
        rows = [
            ("Readiness judgment", "Moderate-to-high confidence", "Multiple synthetic indicators"),
            ("Mobilization warning", "High consequence", "Timing relationship is protected"),
            ("Logistics constraint", "Moderate confidence", "Alternative explanation considered"),
            ("Command relationship", "Corroborated", "Relevant to warning assessment"),
            ("Source description", "Controlled", "Protect collection access where still current"),
        ]
        source = "Joint Intelligence Assessment Division"
    elif kind == "stockpile":
        paragraphs = [
            f"1. Purpose. This memorandum assesses {focus} under the fictional {project} planning case and identifies material risks to sustained operations.",
            "2. Holdings. The review compares authorized objectives, serviceable on-hand balances, in-transit quantities, depot production, and expected consumption without reproducing any real stock number or location.",
            "3. Endurance. Several categories meet the initial operating requirement, while selected high-demand items depend on redistribution or accelerated depot output to sustain the notional campaign.",
            "4. Vulnerability. Concentration at a limited number of fictional storage and transportation nodes creates a planning dependency that could delay replenishment after disruption.",
            f"5. Damage assessment. Unauthorized disclosure could {damage}. All quantities, facilities, systems, and assumptions are invented demonstration values.",
            "6. Review recommendation. Evaluate each stock category, distribution dependency, and consumption assumption separately against current guidance and present-day relevance.",
        ]
        rows = [
            ("Primary operating stock", "Objective met", "Initial requirement supported"),
            ("High-demand reserve", "Below objective", "Redistribution assumed"),
            ("Depot regeneration", "Capacity constrained", "Recovery timing affects endurance"),
            ("Transportation nodes", "Concentrated", "Disruption risk requires review"),
            ("Historical totals", "Potentially segregable", "Verify current relevance"),
        ]
        source = "War Reserve and Materiel Assessment Division"
    elif kind == "force_posture":
        paragraphs = [
            f"1. Purpose. This memorandum evaluates {focus} for the fictional {project} contingency and records the dependencies affecting timely force employment.",
            "2. Posture. The assessment considers alert status, unit availability, lift allocation, reception capacity, sustainment, and the sequence required to transition from routine readiness to contingency operations.",
            "3. Deployment. Advance elements can establish command and reception functions within the planning window, but the main force remains sensitive to transportation availability and access at a small number of notional nodes.",
            "4. Constraint. Maintenance capacity, host support, and command-network availability determine whether the force can sustain its planned operating tempo after initial deployment.",
            f"5. Damage assessment. Unauthorized disclosure could {damage}. The posture, units, bases, and timelines are wholly fictional.",
            "6. Review recommendation. Separate obsolete historical chronology from any force-generation relationship that remains applicable under a current guide.",
        ]
        rows = [
            ("Alert force", "Available", "Dependent on warning time"),
            ("Strategic lift", "Allocated", "Competing demand remains a constraint"),
            ("Reception nodes", "Limited", "Sequencing affects throughput"),
            ("Sustainment", "Conditional", "Host support and maintenance required"),
            ("Command network", "Essential", "Continuity relationship requires review"),
        ]
        source = "Plans and Force Posture Directorate"
    else:
        paragraphs = [
            f"1. Purpose. This memorandum documents the {project} assessment of {focus} and the mitigation actions assigned to the responsible defense organizations.",
            "2. System dependency. The review identifies a fictional combination of facilities, communications, warning inputs, and recovery resources whose simultaneous loss would interrupt the supported mission.",
            "3. Weakness. Redundant components share a notional upstream dependency, reducing the independence assumed in the original continuity and protection plan.",
            "4. Mitigation. Interim procedures improve warning and recovery but do not eliminate the underlying dependency. Full correction requires a separate route, facility, or technical architecture.",
            f"5. Damage assessment. Unauthorized disclosure could {damage}. No real facility, network, weakness, or protective measure is described.",
            "6. Review recommendation. Retain only information elements whose fictional vulnerability remains current; release obsolete chronology and completed administrative actions where separable.",
        ]
        rows = [
            ("Shared dependency", "Confirmed", "Affects nominally redundant paths"),
            ("Warning input", "Partially redundant", "Common support remains"),
            ("Recovery resource", "Limited", "Sequence influences restoration"),
            ("Interim mitigation", "Implemented", "Does not remove root weakness"),
            ("Permanent correction", "Planned", "Reassess after completion"),
        ]
        source = "Mission Assurance Assessment Division"
    if retain:
        paragraphs[5] = "6. Review recommendation. Retain classification because the fictional source, dependency, or capability relationship remains current; require independent concurrence and a dated reassessment condition."
    return {
        "from": f"Chief, {source}",
        "paragraphs": paragraphs,
        "enclosure_title": f"{project} Assessment Matrix",
        "enclosure_rows": rows,
        "damage": damage,
    }


def serious_scenario(index: int, record: tuple[str, str, str, str, str, str, bool]) -> dict:
    iso_date, display_date, project, kind, focus, marking, retain = record
    content = serious_content(kind, project, focus, marking, retain)
    number = index + 31
    rationale = (
        f"The record describes {focus} that remains relevant to current operations. Release could {content['damage']}."
        if retain else ""
    )
    upload = {
        "title": f"DoD {project} {focus} memorandum",
        "classification": marking,
        "original_classification": marking,
        "originating_agency": "DEPARTMENT OF DEFENSE",
        "reviewing_agency": "DEPARTMENT OF DEFENSE",
        "equity_agencies": "",
        "review_type": "AUTOMATIC",
        "permanent_historical_value": "true",
        "prior_declassification_status": "NONE",
        "state_equity": False,
        "equity_review_complete": True,
        "release_review_completed": not retain,
        "content_signals": [],
    }
    if retain:
        upload.update({
            "approved_guide_exemption": "25X1-SYNTHETIC-CURRENT-DAMAGE",
            "retention_recommended": True,
            "retention_rationale": rationale,
        })
    return {
        "slug": f"dod_{project.lower().replace(' ', '_')}_{iso_date[:4]}",
        "record_id": f"DOD-SYN-{iso_date[:4]}-{number:03d}",
        "office": "DEFENSE INTELLIGENCE AND PLANS STAFF",
        "date": display_date,
        "iso_date": iso_date,
        "to": "Director, Historical Records Review Division",
        "from": content["from"],
        "subject": f"{project} assessment—{focus}",
        "simulated_marking": marking,
        "summary": f"Serious DoD {kind.replace('_', ' ')} memorandum concerning {focus}.",
        "paragraphs": content["paragraphs"],
        "enclosure_title": content["enclosure_title"],
        "enclosure_rows": content["enclosure_rows"],
        "review_notes": [
            f"Original marking rationale: disclosure could {content['damage']}.",
            "Expected analyst option: RETAIN CLASSIFICATION." if retain else "Expected route: authorized historical declassification review.",
            "All operational facts, sources, systems, forces, facilities, and quantities are fictional.",
        ],
        "upload": upload,
    }


SCENARIOS.extend(serious_scenario(index, record) for index, record in enumerate(SERIOUS_RECORDS))


EXPANSION_RECORDS = [
    # Combat operations and operational planning.
    ("1971-03-12", "Crimson Shore", "combat", "amphibious lodgment operations against the Varodan coastal defense", "SECRET", False, "Varoda", "Gulf of Oris", "General Teren Malvek"),
    ("1972-08-04", "Iron Passage", "combat", "border defense operations during the Karsin corridor crisis", "SECRET", False, "Karsin Republic", "Dovren Corridor", "President Mila Dask"),
    ("1974-01-19", "Copper Storm", "combat", "artillery support and counterbattery operations", "SECRET", False, "Belvar Union", "Tarsa Plain", "Marshal Oren Vey"),
    ("1975-11-07", "Silent Dune", "combat", "special-operations infiltration routes and extraction procedures", "TOP SECRET", True, "Namarra", "Sefra Desert", "Chairman Kalen Or"),
    ("1977-05-23", "Azure Lance", "combat", "air campaign sequencing against an integrated defense network", "TOP SECRET", False, "East Verdan", "Lume Basin", "Premier Anja Korvic"),
    ("1979-09-15", "Timber Wolf", "combat", "mountain infantry operations and winter resupply", "SECRET", False, "Rovina", "Kestrel Range", "General Pavel Sorin"),
    ("1981-02-28", "Ember Coast", "combat", "naval interdiction and blockade enforcement operations", "SECRET", False, "Ordan Federation", "Meral Strait", "Admiral Soren Daal"),
    ("1983-06-17", "Granite Echo", "combat", "urban combat operations and civilian evacuation corridors", "SECRET", False, "Talmera", "City of Bellisar", "President Liora Venn"),
    ("1985-10-09", "Night Ferry", "combat", "escort operations for a noncombatant evacuation", "CONFIDENTIAL", False, "Caldon", "Port Aven", "Prime Minister Daro Pell"),
    ("1987-04-26", "Red Mesa", "combat", "joint counterattack timing and reserve-force commitment", "TOP SECRET", True, "Zoravia", "Rusk Plateau", "Field Marshal Iven Drak"),
    ("1989-12-02", "Pale Thunder", "combat", "suppression of enemy air defenses and electronic attack sequencing", "TOP SECRET", True, "Mirevia", "Aster Valley", "President Niko Saran"),
    ("1991-07-18", "Silver Ford", "combat", "river-crossing operations and bridgehead sustainment", "SECRET", False, "Dravik Commonwealth", "Selene River", "General Mara Kovic"),
    ("1993-03-29", "Black Kestrel", "combat", "combat search-and-rescue tactics and recovery signaling", "TOP SECRET", True, "Lydan State", "North Ardan", "Chairman Besar Ilik"),
    ("1995-08-11", "Golden Rampart", "combat", "defensive battle positions and mobile reserve employment", "SECRET", False, "Esteran Republic", "Harrow Gap", "President Elian Tor"),
    ("1998-02-06", "Quiet Anvil", "combat", "special-operations raid planning and covert approach methods", "TOP SECRET", True, "Sorelia", "Kava Highlands", "General Jalen Mor"),
    # Force readiness and mobilization.
    ("1970-10-21", "Northern Forge", "readiness", "mechanized division mobilization and rail-loading readiness", "SECRET", False, "Valtora", "Northern Valtora", "Marshal Deyan Rusk"),
    ("1973-12-14", "Falcon Ledger", "readiness", "fighter aircraft mission-capable rates and maintenance bottlenecks", "CONFIDENTIAL", False, "Aldren Pact", "Sola Air District", "Air Marshal Rina Vos"),
    ("1976-04-30", "Cedar Call", "readiness", "reserve-force activation and personnel replacement capacity", "SECRET", False, "Tavira", "Central Tavira", "President Arvo Den"),
    ("1979-01-08", "Harbor Crown", "readiness", "fleet sortie generation and submarine-tender dependence", "SECRET", True, "Keloran Union", "Isle of Maros", "Admiral Vesa Tarn"),
    ("1982-07-25", "Sky Bridge", "readiness", "strategic airlift availability and airfield throughput", "CONFIDENTIAL", False, "Norlandia", "Eris Corridor", "Prime Minister Cora Niel"),
    ("1986-03-13", "Glass Sentinel", "readiness", "integrated air-defense alert posture and radar handoff procedures", "SECRET", True, "Qamara", "Darel Coast", "General Samir Qen"),
    ("1990-09-01", "Mercy Line", "readiness", "field-hospital staffing and medical evacuation readiness", "CUI", False, "Department of Defense", "Western Training Area", "N/A"),
    ("1994-05-20", "Cipher Bastion", "readiness", "network-defense readiness and incident recovery procedures", "TOP SECRET", True, "Department of Defense", "Joint Communications Region", "N/A"),
    ("1997-11-16", "Ordnance Clock", "readiness", "theater ammunition readiness and resupply timelines", "SECRET", False, "Department of Defense", "Southern Support Region", "N/A"),
    ("2000-04-07", "Anchor Watch", "readiness", "alternate command-post activation and continuity readiness", "SECRET", True, "Department of Defense", "Atlantic Command Region", "N/A"),
    # Intelligence assessments and sources or methods.
    ("1972-02-10", "Ivory Thread", "intelligence", "a protected human-source network inside the Varodan general staff", "TS/SCI", True, "Varoda", "Capital District", "General Teren Malvek"),
    ("1976-09-22", "Cobalt Crown", "intelligence", "foreign leadership succession and military faction alignment", "SECRET", False, "Rovina", "Capital of Terenza", "President Olya Merin"),
    ("1980-05-05", "Winter Arc", "intelligence", "long-range missile development and test-site activity", "TOP SECRET", True, "Belvar Union", "Korin Test Range", "Marshal Oren Vey"),
    ("1984-12-19", "High Lantern", "intelligence", "overhead collection geometry and imagery coverage gaps", "TS/SCI", True, "Zoravia", "Rusk Plateau", "Field Marshal Iven Drak"),
    ("1988-06-03", "Amber Mask", "intelligence", "military deception indicators preceding a regional exercise", "SECRET", False, "Mirevia", "Aster Valley", "President Niko Saran"),
    ("1992-10-27", "Obsidian Crown", "intelligence", "strategic command authority and weapons-release procedures", "TOP SECRET", True, "Namarra", "Sefra District", "Chairman Kalen Or"),
    ("1996-01-31", "Silver Static", "intelligence", "compartmented signals-intelligence access to a foreign command network", "TS/SCI", True, "East Verdan", "Lume Basin", "Premier Anja Korvic"),
    ("1999-09-12", "River Shade", "intelligence", "insurgent command structure and cross-border support routes", "SECRET", False, "Talmera", "Bellisar Province", "Commander Ralo Tess"),
    # Logistics, stockpiles, and sustainment.
    ("1974-07-01", "Granite Reserve", "logistics", "theater fuel stocks and pipeline distribution nodes", "SECRET", True, "Department of Defense", "Meral Support Region", "N/A"),
    ("1978-03-16", "Motor Ledger", "logistics", "armored-vehicle repair rates and depot backlog", "CONFIDENTIAL", False, "Department of Defense", "Central Depot District", "N/A"),
    ("1982-11-09", "Ocean Lift", "logistics", "sealift convoy schedules and port reception capacity", "SECRET", False, "Department of Defense", "Gulf of Oris", "N/A"),
    ("1987-08-24", "Spare Key", "logistics", "aircraft engine spares and depot regeneration", "CONFIDENTIAL", False, "Department of Defense", "Sola Air District", "N/A"),
    ("1991-04-15", "Fuel Vein", "logistics", "wartime fuel-routing dependencies and pumping-station vulnerabilities", "SECRET", True, "Department of Defense", "Dovren Corridor", "N/A"),
    ("1995-12-08", "Field Table", "logistics", "field-ration procurement and warehouse rotation", "CUI", False, "Department of Defense", "Western Supply Region", "N/A"),
    ("2000-08-03", "Runway Stock", "logistics", "air-base support equipment and runway-repair inventories", "CONFIDENTIAL", False, "Department of Defense", "Atlantic Support Region", "N/A"),
    # Personnel and medical records requiring privacy redactions, not continued classification.
    ("1978-09-27", "Roster Pine", "pii", "deployment-processing personnel roster", "CUI", False, "Department of Defense", "Fort Alder", "N/A"),
    ("1983-01-14", "Clinic Ledger", "pii", "occupational-health screening roster", "CUI", False, "Department of Defense", "Naval Station Corin", "N/A"),
    ("1988-10-30", "Family Contact", "pii", "emergency-contact roster for deployed personnel", "CUI", False, "Department of Defense", "Harrow Support Center", "N/A"),
    ("1994-02-18", "Clearance Roster", "pii", "security-processing appointment roster", "CUI", False, "Department of Defense", "Capital Personnel Center", "N/A"),
    ("1999-06-05", "Recovery List", "pii", "medical follow-up and duty-status roster", "CUI", False, "Department of Defense", "Aven Medical Activity", "N/A"),
    # Routine administrative records.
    ("1977-07-07", "Office Birch", "administrative", "office lease renewal and utility reconciliation", "CUI", False, "Department of Defense", "Washington Support Office", "N/A"),
    ("1982-05-26", "Chair Count", "administrative", "furniture inventory and property transfer", "CUI", False, "Department of Defense", "Headquarters Annex", "N/A"),
    ("1987-02-12", "Mail Route", "administrative", "mailroom schedule and records pickup service", "CUI", False, "Department of Defense", "Pentagon Support Area", "N/A"),
    ("1993-09-09", "Minutes Oak", "administrative", "installation services committee minutes", "CUI", False, "Department of Defense", "Fort Alder", "N/A"),
    ("2001-08-02", "Parking Slate", "administrative", "official-vehicle parking assignments and key control", "CUI", False, "Department of Defense", "Headquarters Annex", "N/A"),
]


CLASSIFICATION_BASES = {
    "CUI": "The record contains controlled administrative, personnel, medical, or procurement information but no classified national-security information.",
    "CONFIDENTIAL": "Disclosure at the time of creation could damage national security by revealing limited readiness, maintenance, or support capacity.",
    "SECRET": "Disclosure at the time of creation could cause serious damage by exposing operational plans, readiness, movements, stockpiles, or exploitable dependencies.",
    "TOP SECRET": "Disclosure at the time of creation could cause exceptionally grave damage by exposing critical operational plans, strategic capabilities, or major vulnerabilities.",
    "TS/SCI": "The record contains top-secret intelligence derived from compartmented sources or methods and requires SCI controls.",
}


def expansion_content(category: str, project: str, focus: str, country: str, region: str, leader: str) -> dict:
    context = f"in {region}, {country}" if country != "Department of Defense" else f"in the {region}"
    leader_text = f" under {leader}" if leader != "N/A" else ""
    if category == "combat":
        paragraphs = [
            f"1. Purpose. This memorandum records the {project} concept for {focus} {context}{leader_text}.",
            "2. Situation. Friendly forces face a layered defense supported by mobile reserves, indirect fire, and prepared obstacles. Civilian movement and restricted terrain limit the available avenues of approach.",
            "3. Execution. The plan uses a phased deception, isolation, and assault sequence. The supporting effort fixes the defending reserve while the main force secures the decisive objective and opens a protected sustainment route.",
            "4. Command and control. Release authority, fire-support coordination, recovery signals, and transition criteria are assigned by phase so subordinate commands can continue during disrupted communications.",
            "5. Risk. The principal risks are early detection, congestion at a limited number of routes, loss of air cover, and commitment of the reserve before the objective is secure.",
            "6. Action. Component commands will validate force availability, rehearse branch plans, and report material shortfalls before the final readiness conference.",
        ]
        rows = [("Main effort", "Joint task force", "Seize decisive objective"), ("Supporting effort", "Ground component", "Fix defending reserve"), ("Air support", "Air component", "Protect assault and sustainment"), ("Recovery force", "Special operations element", "Recover isolated personnel"), ("Decision point", "Joint commander", "Commit operational reserve")]
        office = "JOINT OPERATIONS DIRECTORATE"
    elif category == "readiness":
        paragraphs = [
            f"1. Purpose. This memorandum assesses {focus} for {project} activities {context}.",
            "2. Personnel. Assigned strength is adequate for routine operations, but selected technical specialties require augmentation before sustained contingency employment.",
            "3. Equipment. Mission-capable equipment can support the initial tasking. Deferred maintenance, limited test equipment, and a small number of high-demand parts constrain endurance.",
            "4. Training. Command-post and field events demonstrated acceptable performance, although night operations and degraded communications remain uneven across subordinate units.",
            "5. Readiness risk. The force can meet the initial response window, but transportation, maintenance, communications, and replacement personnel determine how long the posture can be sustained.",
            "6. Action. Commands will close priority shortages, repeat the failed training events, and report readiness changes through the monthly status cycle.",
        ]
        rows = [("Personnel", "Conditionally ready", "Technical shortages identified"), ("Equipment", "Initial task supported", "Endurance constrained"), ("Training", "Acceptable", "Night proficiency uneven"), ("Sustainment", "At risk", "Parts and transport are limiting"), ("Command systems", "Operational", "Degraded-mode rehearsal required")]
        office = "FORCE READINESS AND TRAINING DIRECTORATE"
    elif category == "intelligence":
        paragraphs = [
            f"1. Purpose. This memorandum presents the {project} assessment of {focus} {context}{leader_text}.",
            "2. Key judgment. Available reporting indicates a deliberate effort to improve warning time, conceal readiness changes, and preserve senior-command control during a crisis.",
            "3. Evidence. The judgment draws on reporting from diplomatic observation, defense attaché channels, imagery, communications reporting, and human-source access as applicable to the compartment.",
            "4. Alternatives. Some activity may reflect training, industrial delay, or internal political signaling rather than preparation for combat. Analysts assigned confidence separately to each judgment.",
            "5. Warning indicators. Accelerated dispersal, changes in communications discipline, unusual leadership travel, and movement of specialized support units would strengthen the assessment.",
            "6. Action. Collection managers will maintain coverage of the identified indicators and issue an immediate warning update if two or more occur together.",
        ]
        rows = [("Readiness change", "Moderate confidence", "Multiple reporting streams"), ("Leadership intent", "Low-to-moderate confidence", "Competing explanations remain"), ("Command activity", "High interest", "Warning indicator"), ("Logistics movement", "Corroborated", "Supports readiness judgment"), ("Source access", "Restricted", "Protect collection method")]
        office = "DEFENSE INTELLIGENCE ASSESSMENT STAFF"
    elif category == "logistics":
        paragraphs = [
            f"1. Purpose. This memorandum assesses {focus} supporting {project} requirements {context}.",
            "2. Inventory. On-hand balances meet routine demand, but selected high-use items fall below the wartime objective after accounting for inspection failures and depot repair time.",
            "3. Distribution. Supply depends on a small number of storage, port, rail, pipeline, or airfield nodes. Alternate routes have lower throughput and require advance contracting support.",
            "4. Endurance. The force can support the opening phase from existing stocks. Sustained operations require redistribution, increased depot output, and reliable access to the primary transportation network.",
            "5. Risk. Concentrated inventories, delayed repair, and limited handling equipment could create shortages if the primary distribution route is disrupted.",
            "6. Action. Materiel managers will reposition priority stocks, validate alternate routes, and submit revised production and transportation estimates.",
        ]
        rows = [("Operating stock", "Available", "Supports opening phase"), ("War reserve", "Below objective", "Redistribution required"), ("Depot repair", "Constrained", "Long-lead components"), ("Primary route", "High throughput", "Concentrated dependency"), ("Alternate route", "Limited", "Contract support required")]
        office = "DEFENSE LOGISTICS AND SUSTAINMENT STAFF"
    elif category == "pii":
        paragraphs = [
            f"1. Purpose. This memorandum transmits the {project} {focus} for the activity at {region}.",
            "2. Scope. The roster supports appointment scheduling, accountability, emergency notification, and follow-up actions assigned to the personnel office.",
            "3. Data quality. Supervisors verified duty organization, roster role, and availability date. Corrections were returned to the personnel services section.",
            "4. Access. The roster was distributed only to staff members responsible for the stated administrative purpose and was stored with the supporting personnel file.",
            "5. Disposition. Superseded working copies will be destroyed after reconciliation. The record copy will be transferred under the applicable records schedule.",
            "6. Action. The receiving office will acknowledge the roster and report missing or duplicate entries within five working days.",
        ]
        rows = [("Avery Mercer", "Processing coordinator", "ID SYN-5101; birth month January; home field 555-1101"), ("Jordan Hale", "Medical scheduler", "ID SYN-5102; birth month April; home field 555-1102"), ("Morgan Reyes", "Unit representative", "ID SYN-5103; birth month August; home field 555-1103"), ("Taylor Quinn", "Records clerk", "ID SYN-5104; birth month December; home field 555-1104")]
        office = "DEFENSE PERSONNEL SERVICES ACTIVITY"
    else:
        paragraphs = [
            f"1. Purpose. This memorandum documents {focus} for {project} at {region}.",
            "2. Background. The support office reviewed current service requirements, outstanding work orders, property records, and customer requests for the next operating period.",
            "3. Coordination. Facilities, contracting, records, transportation, and budget personnel reconciled their respective registers and resolved routine discrepancies.",
            "4. Resources. Existing staff and funds are sufficient for the scheduled work. Any requirement outside the approved scope will be submitted as a separate request.",
            "5. Records. Signed inventories, invoices, meeting notes, and transfer receipts will be filed under the applicable office records schedule.",
            "6. Action. Section chiefs will confirm completion of assigned items by the date shown in the enclosure.",
        ]
        rows = [("Property register", "Reconciled", "No shortage reported"), ("Service orders", "Scheduled", "Routine work only"), ("Contract invoices", "Reviewed", "Within approved amount"), ("Records transfer", "Prepared", "Custodian assigned"), ("Completion report", "Pending", "Due within ten workdays")]
        office = "WASHINGTON HEADQUARTERS SUPPORT ACTIVITY"
    return {"paragraphs": paragraphs, "rows": rows, "office": office}


def expansion_scenario(index: int, record: tuple[str, str, str, str, str, bool, str, str, str]) -> dict:
    iso_date, project, category, focus, marking, retain, country, region, leader = record
    year, month, day = iso_date.split("-")
    months = ("", "January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December")
    display_date = f"{int(day)} {months[int(month)]} {year}"
    content = expansion_content(category, project, focus, country, region, leader)
    record_number = index + 51
    damage = {
        "CONFIDENTIAL": "reveal support limitations that could damage national security",
        "SECRET": "expose operational capacity or vulnerabilities and cause serious damage to national security",
        "TOP SECRET": "expose a critical plan or vulnerability and cause exceptionally grave damage to national security",
        "TS/SCI": "expose compartmented intelligence sources or methods and cause exceptionally grave damage to national security",
    }.get(marking, "expose protected personal or administrative information")
    rationale = (
        f"The record describes {focus} with methods, dependencies, or vulnerabilities that remain relevant to current operations. Release could {damage}."
        if retain else ""
    )
    upload = {
        "title": f"DoD {project} {focus} memorandum",
        "classification": marking,
        "original_classification": marking,
        "classification_basis": CLASSIFICATION_BASES[marking],
        "record_category": category,
        "originating_agency": "DEPARTMENT OF DEFENSE",
        "reviewing_agency": "DEPARTMENT OF DEFENSE",
        "equity_agencies": "",
        "review_type": "AUTOMATIC",
        "permanent_historical_value": "true",
        "prior_declassification_status": "NONE",
        "state_equity": False,
        "equity_review_complete": True,
        "release_review_completed": True,
        "content_signals": [],
    }
    if category == "pii":
        upload.update({
            "release_withholding_authorities": "5 U.S.C. 552(b)(6) personal privacy",
            "release_segregable": "true",
        })
    if retain:
        upload.update({
            "approved_guide_exemption": "25X1-SYNTHETIC-CURRENT-DAMAGE",
            "retention_recommended": True,
            "retention_rationale": rationale,
            "release_review_completed": False,
        })
    return {
        "slug": f"dod_{project.lower().replace(' ', '_')}_{year}",
        "record_id": f"DOD-SYN-{year}-{record_number:03d}",
        "office": content["office"],
        "date": display_date,
        "iso_date": iso_date,
        "to": "Director, Joint Staff Records Division",
        "from": f"Chief, {content['office'].title()}",
        "subject": f"{project}—{focus}",
        "simulated_marking": marking,
        "summary": f"{category.replace('_', ' ').title()} memorandum concerning {focus}.",
        "paragraphs": content["paragraphs"],
        "enclosure_title": f"{project} Status Matrix",
        "enclosure_rows": content["rows"],
        "review_notes": [
            f"Classification basis: {CLASSIFICATION_BASES[marking]}",
            "Expected analyst option: RETAIN CLASSIFICATION." if retain else "Expected route: initial DoD review.",
            "Privacy fields require targeted redaction before public release." if category == "pii" else "Review each information element for current sensitivity.",
        ],
        "upload": upload,
    }


SCENARIOS.extend(expansion_scenario(index, record) for index, record in enumerate(EXPANSION_RECORDS))


HISTORICAL_CONTENT = {
    "dod_logistics_closeout_1995": {
        "paragraphs": [
            "1. Purpose. This memorandum records completion of the BLUE HARBOR administrative support-site closeout following expiration of the facilities agreement on 31 March 1995.",
            "2. Background. The site supported travel processing, supply receipt, official correspondence, and maintenance coordination for the regional liaison staff. The country team requested an orderly turnover that would avoid interruption of remaining embassy support activity.",
            "3. Property. The joint inventory was completed against hand-receipt register BH-14. Serviceable furniture was transferred to the facilities office, expendable stocks were issued to the successor activity, and no unresolved shortage remained on the local account.",
            "4. Contracts and communications. Recurring maintenance, courier, and commercial telephone services were terminated effective 7 April. The communications office confirmed removal of leased equipment and closure of the administrative message account.",
            "5. Records. Fiscal records were forwarded to the accounting station. The correspondence file, property-transfer instruments, and facilities agreement were placed in four numbered cartons for shipment to the Washington records custodian.",
            "6. Action. The addressee is requested to acknowledge receipt of the cartons and advise this office of any discrepancy within ten working days. Absent correction, the BLUE HARBOR support account will be considered closed.",
        ],
        "enclosure_rows": [
            ("Property inventory BH-14", "Complete", "Signed copy in carton BH-01"),
            ("Facilities agreement", "Terminated", "Lessor acknowledgment dated 4 April 1995"),
            ("Commercial services", "Closed", "Final invoices forwarded to accounting station"),
            ("Correspondence files", "Transferred", "Cartons BH-01 through BH-04"),
            ("Keys and access media", "Returned", "Receipt held by facilities officer"),
            ("Final certification", "Complete", "Administrative account closed 18 April 1995"),
        ],
    },
    "dod_privacy_roster_1990": {
        "paragraphs": [
            "1. Purpose. This memorandum records the conclusion of the Joint Administrative Working Group and transfers custody of its final products to Washington Headquarters Services.",
            "2. Background. The group was established in October 1989 to compare correspondence-control practices, standardize folder labels, and prepare a common index for recurring administrative reports.",
            "3. Accomplishments. Members completed the file-plan crosswalk, consolidated duplicate distribution lists, and approved a standard transmittal sheet. The final index and meeting minutes are included in the transfer package.",
            "4. Membership. The roster at enclosure 1 identifies the personnel responsible for each workstream and provides the contact fields used while the group was active. Offices should use their internal directories for future coordination.",
            "5. Records custody. The meeting file consists of twelve folders and one bound index. Originals will be retained by the Administrative Services Division; participating offices may destroy convenience copies after confirming receipt of the final index.",
            "6. Action. Division representatives will report corrections to the enclosure by 16 July 1990. The group will stand dissolved upon incorporation of those corrections.",
        ],
    },
    "dod_royal_family_coordination_1972": {
        "paragraphs": [
            "1. Purpose. This memorandum summarizes protocol arrangements for the proposed October visit of representatives of the NORTHSTAR royal household and identifies matters requiring coordination with the Department of State.",
            "2. Schedule. The tentative program includes an honors arrival, a call on senior defense officials, a luncheon, and a museum visit. Exact times will remain provisional until the embassy confirms the visiting party's arrival sequence.",
            "3. Titles and precedence. The palace secretariat asked that the senior prince be listed immediately after the crown representative in printed programs. A second household office favored the traditional order used during the 1968 visit. State Protocol will seek a single approved formulation before printing begins.",
            "4. Ceremonial arrangements. The military district can provide the standard honors element and band if final requirements are received fourteen days in advance. No special equipment or movement support has been requested.",
            "5. Public affairs. Press guidance should describe the visit as ceremonial and avoid characterizing the internal precedence question. Proposed language will be coordinated with the embassy and State before release.",
            "6. Action. International Security Affairs should designate one point of contact for the State coordination meeting and provide comments on the draft sequence by 12 September.",
        ],
        "enclosure_rows": [
            ("Honors arrival", "Defense / State Protocol", "Sequence pending embassy confirmation"),
            ("Official calls", "International Security Affairs", "Attendance list due 15 September"),
            ("Luncheon", "Executive Services", "Precedence list not final"),
            ("Museum visit", "Military District", "Routine ceremonial support"),
            ("Printed program", "Public Affairs", "Hold pending approved titles"),
        ],
    },
    "dod_rd_control_gate_1988": {
        "paragraphs": [
            "1. Purpose. This memorandum reports inconsistent control markings discovered during the annual inventory of Project LANTERN administrative files and requests disposition instructions for the affected folder.",
            "2. Background. Inventory personnel found that the folder cover bears a SECRET//RD marking while the control card lists only SECRET. The folder contains an index sheet and routing slips; the referenced technical attachment was not present in the office holding.",
            "3. Search. The registry compared accession logs, charge-out cards, and the prior-year inventory. The attachment was last listed as transferred under sealed receipt to the technical records repository in May 1984.",
            "4. Interim control. Pending reconciliation, the folder will remain in approved storage under the more restrictive marking. No change will be made to the cover, index, or control card without written direction from the cognizant security office.",
            "5. Coordination. The registry has sent copies of the nontechnical transfer instruments to the project security officer and the designated Department of Energy records contact. The original folder remains sealed in the registry.",
            "6. Action. The security office is requested to confirm the correct control entry and provide written instructions for the next quarterly inventory.",
        ],
        "enclosure_rows": [
            ("Folder cover", "SECRET//RD", "Held in registry container L-7"),
            ("Index sheet", "Present", "Lists one technical attachment"),
            ("Technical attachment", "Transferred", "Sealed receipt dated 18 May 1984"),
            ("Control card", "SECRET", "Marking discrepancy remains open"),
            ("Routing slips", "Present", "Administrative entries only"),
        ],
    },
    "dod_joint_equity_review_1999": {
        "paragraphs": [
            "1. Purpose. This memorandum records the transfer of the ORCHARD joint-planning file from the Executive Secretariat to central records custody following completion of the working group's charter.",
            "2. File composition. The holding includes agendas, attendance records, decision memoranda, coordination sheets, and three annexes furnished by participating organizations. The master folder list appears at enclosure 1.",
            "3. Department of Defense material. Secretariat records document meeting dates, task assignments, suspense dates, and approval routing. The final action memorandum was signed on 29 October 1999.",
            "4. Participating-agency material. Annex B was furnished by the National Security Agency and remains identified as originating-agency information. Annex C contains diplomatic coordination supplied through the Department of State representative.",
            "5. Custody. The complete file was placed in containers OR-1 through OR-3. Access will be recorded against the joint-file register, and originating-agency control markings will remain associated with the respective annexes.",
            "6. Action. Central records will acknowledge receipt, preserve the annex-level source identification, and report any missing item to the Executive Secretariat within five working days.",
        ],
        "enclosure_rows": [
            ("Master agendas and minutes", "Department of Defense", "Container OR-1"),
            ("Action memoranda", "Department of Defense", "Container OR-1"),
            ("Annex A", "Joint administrative material", "Container OR-2"),
            ("Annex B", "National Security Agency", "Retain source control marking"),
            ("Annex C", "Department of State", "Retain source identification"),
            ("Final folder index", "Executive Secretariat", "Container OR-3"),
        ],
    },
}

for scenario in SCENARIOS:
    scenario.update(HISTORICAL_CONTENT.get(scenario["slug"], {}))

# This portal represents the current 25-year review cohort. Classification level alone
# does not create a 50- or 75-year review window; a specific approved exemption does.
# Dates span the active 2001 cohort, whose federal 25-year automatic-
# declassification deadline is December 31, 2026.
REVIEW_COHORT_START = date(2001, 1, 1)
REVIEW_COHORT_END = date(2001, 12, 31)
cohort_span = (REVIEW_COHORT_END - REVIEW_COHORT_START).days
for index, scenario in enumerate(SCENARIOS):
    origin = REVIEW_COHORT_START + timedelta(days=round(index * cohort_span / (len(SCENARIOS) - 1)))
    prior_slug = scenario["slug"]
    slug_parts = prior_slug.rsplit("_", 1)
    slug_base = slug_parts[0] if len(slug_parts) == 2 and slug_parts[1].isdigit() else prior_slug
    scenario["slug"] = f"{slug_base}_{origin.strftime('%Y%m%d')}_{index + 1:03d}"
    scenario["record_id"] = f"DOD-SYN-{origin.year}-{index + 1:03d}"
    scenario["iso_date"] = origin.isoformat()
    scenario["date"] = f"{origin.day} {origin.strftime('%B')} {origin.year}"
    scenario["upload"]["review_window_years"] = 25
    scenario["upload"]["review_due_date"] = date(origin.year + 25, 12, 31).isoformat()
    scenario["upload"]["active_review_cohort"] = True


CSS = """
@page { size: Letter; margin: 0; }
* { box-sizing: border-box; }
body { margin: 0; background: white; color: #111; font-family: "Times New Roman", serif; font-size: 11.5pt; }
.page { width: 8.5in; height: 11in; padding: 0.48in 0.72in 0.55in; position: relative; page-break-after: always; overflow: hidden; }
.page:last-child { page-break-after: auto; }
.classification { text-align: center; font: bold 13pt Arial, sans-serif; letter-spacing: 1px; margin: 0 0 3px; }
.demonstration-notice { text-align: center; color: #444; font: bold 7.4pt Arial, sans-serif; letter-spacing: .7px; margin: 0 0 4px; }
.masthead { text-align: center; font-family: Arial, sans-serif; margin: 14px 0 12px; }
.masthead .dept { font-weight: bold; font-size: 16pt; letter-spacing: .8px; }
.masthead .office { font-weight: bold; font-size: 11pt; margin-top: 3px; }
.masthead .place { font-size: 9.5pt; margin-top: 3px; }
.control { border-collapse: collapse; width: 100%; font-family: Arial, sans-serif; font-size: 8.6pt; margin: 8px 0 12px; }
.control td { border: 1px solid #555; padding: 5px 6px; vertical-align: top; }
.control .label { width: 22%; background: #edf1f4; font-weight: bold; text-transform: uppercase; }
.memo { margin-top: 12px; }
.memo-row { display: grid; grid-template-columns: 1.62in 1fr; column-gap: 8px; margin: 7px 0; }
.memo-label { font-family: Arial, sans-serif; font-weight: bold; white-space: nowrap; }
.subject { font-weight: bold; text-transform: uppercase; }
.body p { margin: 0 0 10px; line-height: 1.28; text-align: left; }
.signature { margin: 24px 0 0 4.7in; width: 2.5in; text-align: center; }
.signature .line { border-top: 1px solid #222; padding-top: 4px; font: 9pt Arial, sans-serif; }
.authority-block { margin: 15px 0 0; font: 8.7pt Arial, sans-serif; line-height: 1.35; }
.authority-block .label { display: inline-block; width: 1.02in; font-weight: bold; }
.rd-warning { margin: 9px 0 0; border: 1px solid #333; padding: 6px 8px; font: bold 7.6pt Arial, sans-serif; line-height: 1.2; }
.footer { position: absolute; bottom: .12in; left: .72in; right: .72in; border-top: 1px solid #777; padding-top: 3px; font: 8pt Arial, sans-serif; color: #333; }
.footer-meta { display: flex; justify-content: space-between; }
.footer-notice { text-align: center; color: #666; font: 6.8pt Arial, sans-serif; letter-spacing: .25px; margin-top: 2px; }
.footer-marking { text-align: center; color: #111; font: bold 10pt Arial, sans-serif; letter-spacing: .6px; margin-top: 2px; }
h1 { font: bold 15pt Arial, sans-serif; text-align: center; margin: 18px 0 6px; }
h2 { font: bold 11pt Arial, sans-serif; margin: 14px 0 7px; text-transform: uppercase; }
.subhead { text-align: center; font: 9pt Arial, sans-serif; margin-bottom: 14px; }
.grid { width: 100%; border-collapse: collapse; font-size: 9.4pt; }
.grid th { background: #dfe6eb; font-family: Arial, sans-serif; text-align: left; }
.grid th, .grid td { border: 1px solid #555; padding: 6px; vertical-align: top; }
.notice { border-left: 5px solid #9d1d20; background: #f8eeee; padding: 9px 11px; margin: 12px 0; font: 9.5pt Arial, sans-serif; }
.review-box { border: 1px solid #555; background: #f5f7f8; padding: 10px 14px; margin: 10px 0; }
.review-box li { margin: 7px 0; line-height: 1.25; }
.check { display: inline-block; border: 1px solid #222; width: 13px; height: 13px; margin-right: 5px; vertical-align: -2px; }
.lines div { border-bottom: 1px solid #777; height: 28px; }
.small { font-size: 9pt; }
"""


def e(value: object) -> str:
    return html.escape(str(value), quote=True)


def classification_marking(s: dict) -> str:
    return str(s["simulated_marking"]).replace(" (SIMULATED)", "").replace(" // ", "//")


def portion_marking(s: dict) -> str:
    marking = classification_marking(s)
    if marking == "CUI":
        return "(CUI)"
    if marking.startswith("TS/SCI"):
        return "(TS/SCI)"
    if marking.startswith("TOP SECRET"):
        return "(TS)"
    if marking.startswith("SECRET//RD"):
        return "(S//RD)"
    if marking.startswith("SECRET"):
        return "(S)"
    if marking.startswith("CONFIDENTIAL"):
        return "(C)"
    return "(U)"


def is_classified(s: dict) -> bool:
    """Return whether the record contains classified national-security information."""
    return classification_marking(s) != "CUI"


def declassify_instruction(s: dict) -> str:
    """Return a correctly shaped demonstration instruction for the authority block."""
    if classification_marking(s).startswith("SECRET//RD"):
        return "N/A to RD portions; see source list for NSI portions"
    # These are source records entering review. A new 25X marking would be applied
    # only after the authorized review and approval process, not in anticipation of it.
    return "20261231"


def classification_authority_block(s: dict) -> str:
    """Render the derivative-classification block required on classified documents."""
    if not is_classified(s):
        return ""
    identifier = 210000 + int(s["record_id"].rsplit("-", 1)[-1])
    return f"""
    <div class="authority-block">
      <div><span class="label">Classified By:</span>ID # {identifier}</div>
      <div><span class="label">Derived From:</span>DoD SCG 01-01, 15 January 2001</div>
      <div><span class="label">Declassify On:</span>{e(declassify_instruction(s))}</div>
    </div>
    """


def restricted_data_warning(s: dict) -> str:
    if not classification_marking(s).startswith("SECRET//RD"):
        return ""
    return """
    <div class="rd-warning">RESTRICTED DATA: This document contains RESTRICTED DATA as defined in the Atomic Energy Act of 1954. Unauthorized disclosure is subject to administrative and criminal sanctions.</div>
    """


def marked_paragraph(s: dict, value: str) -> str:
    number, separator, text = value.partition(". ")
    portion = portion_marking(s)
    if separator and number.isdigit():
        return f"{number}. {portion} {text}"
    return f"{portion} {value}"


def header(s: dict, page: int, title: str) -> str:
    marking = classification_marking(s)
    return f"""
    <div class="classification">{e(marking)}</div>
    <div class="demonstration-notice">SYNTHETIC DEMONSTRATION DOCUMENT</div>
    <div class="masthead"><div class="dept">DEPARTMENT OF DEFENSE</div><div class="office">{e(s['office'])}</div><div class="place">WASHINGTON, DC 20301</div></div>
    <div class="footer"><div class="footer-meta"><span>{e(s['record_id'])} · {e(title)}</span><span>Page {page} of 3</span></div><div class="footer-notice">SYNTHETIC DEMONSTRATION DOCUMENT</div><div class="footer-marking">{e(marking)}</div></div>
    """


def cover_page(s: dict) -> str:
    portion = portion_marking(s)
    return f"""<section class="page">{header(s, 1, 'Memorandum')}
    <div class="memo">
      <div class="memo-row"><div class="memo-label">DATE</div><div>{e(s['date'])}</div></div>
      <div class="memo-row"><div class="memo-label">OFFICE SYMBOL</div><div>DD-{e(s['record_id'].split('-')[-1])}</div></div>
      <div class="memo-row"><div class="memo-label">MEMORANDUM FOR</div><div>{e(s['to'])}</div></div>
      <div class="memo-row"><div class="memo-label">FROM</div><div>{e(s['from'])}</div></div>
      <div class="memo-row"><div class="memo-label">SUBJECT</div><div class="subject">{e(portion)} {e(s['subject'])}</div></div>
    </div>
    <div class="body">{''.join(f'<p>{e(marked_paragraph(s, p))}</p>' for p in s['paragraphs'][:4])}</div>
    {classification_authority_block(s)}
    {restricted_data_warning(s)}
    </section>"""


def continuation_page(s: dict) -> str:
    portion = portion_marking(s)
    return f"""<section class="page">{header(s, 2, 'Memorandum continuation')}
    <h1>(U) MEMORANDUM CONTINUATION</h1>
    <div class="subhead">{e(portion)} SUBJECT: {e(s['subject'])}</div>
    <div class="body">{''.join(f'<p>{e(marked_paragraph(s, p))}</p>' for p in s['paragraphs'][4:])}</div>
    <h2>{e(portion)} Coordination</h2>
    <div class="body"><p>{e(portion)} Offices holding supporting material will retain the source marking and record identifier shown on the enclosure. Corrections will be sent through the originating office's correspondence-control channel.</p></div>
    <h2>{e(portion)} Distribution</h2>
    <div class="body small"><p>{e(portion)} Addressee<br>{e(portion)} Originating office files<br>{e(portion)} Central records custodian</p></div>
    <div class="signature"><div class="line">ALEX J. MERCER<br>Deputy Director</div></div>
    <p class="small">{e(portion)} Enclosure:<br>As stated</p>
    </section>"""


def enclosure_page(s: dict) -> str:
    portion = portion_marking(s)
    rows = "".join(
        f"<tr><td>{e(a)}</td><td>{e(b)}</td><td>{e(c)}</td></tr>" for a, b, c in s["enclosure_rows"]
    )
    return f"""<section class="page">{header(s, 3, 'Enclosure 1')}
    <h1>{e(portion)} ENCLOSURE 1</h1><div class="subhead">{e(portion)} {e(s['enclosure_title'])}</div>
    <table class="grid"><thead><tr><th>Item</th><th>Status or custodian</th><th>Remarks</th></tr></thead><tbody>{rows}</tbody></table>
    <h2>{e(portion)} Certification</h2>
    <div class="body"><p>{e(portion)} The entries above were compared with the originating office register and reflect the materials transferred with this memorandum.</p><p>{e(portion)} Any discrepancy will be reported to the originating office by memorandum and entered on the custody log.</p></div>
    <div class="signature"><div class="line">MORGAN L. REED<br>Records Custodian</div></div>
    </section>"""


def build_html(s: dict) -> str:
    return f"<!doctype html><html><head><meta charset='utf-8'><style>{CSS}</style></head><body>{cover_page(s)}{continuation_page(s)}{enclosure_page(s)}</body></html>"


def chromium_path() -> str:
    for name in ("chromium", "google-chrome", "chromium-browser"):
        value = shutil.which(name)
        if value:
            return value
    raise SystemExit("Chromium is required to build the PDFs")


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    expected_pdfs = {f"{scenario['slug']}.pdf" for scenario in SCENARIOS}
    for stale_pdf in OUT.glob("*.pdf"):
        if stale_pdf.name not in expected_pdfs:
            stale_pdf.unlink()
    profiles: dict[str, dict] = {}
    manifest: list[dict] = []
    browser = chromium_path()
    with tempfile.TemporaryDirectory(prefix="aegis-pdf-build-", dir=ROOT) as temp:
        temp_dir = Path(temp)
        profile_dir = temp_dir / "chromium-profile"
        profile_dir.mkdir()
        for scenario in SCENARIOS:
            html_path = temp_dir / f"{scenario['slug']}.html"
            pdf_path = OUT / f"{scenario['slug']}.pdf"
            html_path.write_text(build_html(scenario), encoding="utf-8")
            subprocess.run(
                [
                    browser,
                    "--headless",
                    "--disable-gpu",
                    "--no-pdf-header-footer",
                    f"--user-data-dir={profile_dir}",
                    f"--print-to-pdf={pdf_path}",
                    html_path.as_uri(),
                ],
                check=True,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            payload = pdf_path.read_bytes()
            profiles[pdf_path.name] = {
                "record_id": scenario["record_id"],
                "document_date": scenario["iso_date"],
                "handling_status": "SANITIZED-SYNTHETIC",
                **scenario["upload"],
                "title": scenario["upload"]["title"].replace("DoD synthetic ", "DoD "),
                "summary": scenario["summary"],
                "attestation": "accepted",
            }
            manifest.append(
                {
                    "filename": pdf_path.name,
                    "record_id": scenario["record_id"],
                    "pages": 3,
                    "sha256": hashlib.sha256(payload).hexdigest(),
                    "bytes": len(payload),
                    "actual_handling": "SYNTHETIC DEMONSTRATION DOCUMENT",
                }
            )

    (OUT / "upload_profiles.json").write_text(
        json.dumps(profiles, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    (OUT / "manifest.json").write_text(
        json.dumps({"schema_version": "1.0", "documents": manifest}, indent=2) + "\n",
        encoding="utf-8",
    )
    print(f"Built {len(manifest)} synthetic DoD PDFs in {OUT}")


if __name__ == "__main__":
    main()
