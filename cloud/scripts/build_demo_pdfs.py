#!/usr/bin/env python3
"""Build versioned fictional review records; retain every prior source edition."""
from __future__ import annotations

import argparse
from datetime import date, timedelta
import hashlib
import html
import json
from pathlib import Path
import re
import shutil
import subprocess
import tempfile

from pypdf import PdfReader, PdfWriter

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / 'data' / 'demo_documents' / 'pdfs'
EDITION = '2026-12-12'
EDITION_KEY = EDITION.replace('-', '')
AS_OF = date(2026, 12, 12)
FICTIONAL_COUNTRIES = ('Veyrath', 'Tersavia', 'Orlune', 'Kespara')

# All units, estimates, persons, operations and places are invented. Real agency
# names identify simulated jurisdiction, not genuine agency records or approvals.
TOPICS = [
    ('regional mobility assessment', 'Mobility Analysis Branch', 'Chief, Regional Assessments', 'intelligence', 'SECRET',
     'The planning allocation reserves six transport sorties for the initial movement and four for follow-on support. The estimate assumes access to fictional Northhaven; commercial augmentation has not been committed.',
     'Three independently dated administrative summaries support the count. The analysts assess the total with moderate confidence, but lack a signed commitment from the fictional transport ministry.'),
    ('liaison meeting information report', 'Regional Reporting Registry', 'Chief, Reporting Evaluation', 'intelligence', 'SECRET',
     'A fictional liaison summary records two delegation meetings, not two concluded agreements. One participant described a possible third meeting, but the retained copy gives no confirmed date.',
     'The information report separates the liaison account from the receiving office assessment. Its administrative source note records indirect access and does not claim independent corroboration.'),
    ('communications reporting coverage', 'Reporting Assessment Office', 'Director, Historical Analysis', 'communications', 'TOP SECRET',
     'The retained reporting index lists seven administrative summaries for the fictional autumn exercise. Two cover overlapping periods and must not be counted as independent confirmation.',
     'The analyst records a coverage gap and asks the originating office to reconcile the index. No selector, frequency, collection location, technical capability or operational task is contained in this copy.'),
    ('imagery interpretation qualification', 'Imagery Assessment Branch', 'Chief, Regional Production', 'intelligence', 'SECRET',
     'The interpretation note counts three fictional storage buildings and one structure of unresolved use. It does not establish that the buildings were occupied on the date of the later planning meeting.',
     'The copy distinguishes an observation from an inference. Weather and the interval between available images limit comparison; image scale, sensor details and coordinates are absent.'),
    ('counterintelligence file reconciliation', 'Analytic Records Unit', 'Section Chief, Assessment Review', 'intelligence', 'CONFIDENTIAL',
     'Two fictional administrative files use the same organization name but different registry numbers. The chronology does not establish that they describe the same organization.',
     'The note asks the records custodian to resolve identity before the files are combined. It contains no actual investigative subject, personal identifier, operational allegation or investigative technique.'),
    ('diplomatic reporting assessment', 'Regional Analysis Office', 'Director, Intelligence Assessment', 'foreign_relations', 'CONFIDENTIAL',
     'The fictional government of Aster offered transit discussions while expressly reserving a decision on overnight staging. The draft does not record a signed access agreement.',
     'The assessment attributes the diplomatic account to the originating State office. The receiving analyst distinguishes the account from a Defense planning assumption and requests originator coordination.'),
    ('collection requirements review', 'Requirements Evaluation Branch', 'Chair, Requirements Review Board', 'intelligence', 'SECRET',
     'The board retained three notional information gaps and removed two duplicate questions. It requested an inventory of existing reporting before considering any new collection request.',
     'The record is a requirements discussion, not an approved collection task. No platform, asset, target, technical parameter or collection method is selected.'),
    ('warning assessment alternatives', 'Indications Assessment Staff', 'Director, Regional Analysis', 'intelligence', 'TOP SECRET',
     'The warning note records two plausible explanations for a fictional readiness announcement. Administrative turnover is the better-supported explanation; a routine exercise remains a credible alternative.',
     'The principal judgment is stated with low confidence because the retained reporting is incomplete. The note identifies what evidence would change that judgment without issuing an operational warning.'),
    ('interagency coordination minutes', 'Assessment Coordination Secretariat', 'Chair, Interagency Review Group', 'foreign_relations', 'SECRET',
     'Three participating offices concurred with the factual chronology. One office withheld concurrence on the interpretation of a fictional cabinet statement; the minutes retain that dissent.',
     'Concurrence in the chronology does not make the interpretation a coordinated community judgment. Agency-attributed comments must remain attached to any extract.'),
    ('human-source registry accountability', 'Historical Source Records Branch', 'Director, Records Accountability', 'intelligence', 'SECRET',
     'The fictional source registry lists an administrative alias and a separate identity enclosure. The identity enclosure is not included in this review copy and its absence does not establish that the underlying relationship is public.',
     'The note records custody and source-attribution questions only. It includes no actual source identity, contact procedure, access location, handler detail or operational technique.'),
    ('finished assessment confidence review', 'Strategic Analysis Office', 'Deputy Director, Assessment Production', 'intelligence', 'TOP SECRET',
     'The assessment distinguishes an observed fictional budget reduction from an inferred change in national intent. The budget figure is corroborated; the intent judgment remains an analytic inference.',
     'The paper preserves an alternative explanation based on administrative reorganization and identifies the evidentiary gap. It does not present a policy preference as an intelligence finding.'),
    ('treaty reporting source comparison', 'Treaty Analysis Branch', 'Director, Foreign Policy Assessment', 'foreign_relations', 'SECRET',
     'The source comparison identifies one agreed procedural sentence and two disputed draft provisions in a fictional negotiation. No signed instrument is present in the retained file.',
     'The memorandum keeps negotiating positions separate from a concluded obligation and attributes State-origin language to its source. It contains no verification vulnerability or technical inspection detail.'),
    ('economic intelligence chronology', 'Economic Assessment Branch', 'Chief, Regional Economic Analysis', 'intelligence', 'CONFIDENTIAL',
     'The fictional trade series contains four quarterly observations. A change in reporting coverage prevents a like-for-like comparison between the second and third quarters.',
     'The analyst reports the limitation before drawing a trend. Company-specific supporting submissions are indexed separately and are not reproduced in this policy-level training note.'),
    ('intelligence estimate dissent record', 'Estimates Coordination Staff', 'Chair, Assessment Coordination Board', 'intelligence', 'SECRET',
     'The draft estimate contains a majority judgment and a separately attributed alternative. Two offices agree on the underlying fictional event but disagree about its likely duration.',
     'The record requests a final coordination decision while preserving the evidence and assumptions supporting both views. An unsigned draft is not a final coordinated estimate.'),
    ('source reporting duplication check', 'Reporting Evaluation Registry', 'Chief, Information Evaluation', 'intelligence', 'SECRET',
     'Five fictional reporting summaries were initially counted as five sources. Cross-reference entries show that three repeat a single administrative account; the remaining two have independent provenance.',
     'The evaluation distinguishes number of reports from number of independent sources. It records the unresolved provenance issue without inventing missing source identities or access claims.'),
    ('community assessment production record', 'Production Coordination Office', 'Director, Assessment Integration', 'intelligence', 'SECRET',
     'The production schedule identifies a draft, a coordination copy and an approved distribution copy as separate products. The retained document is the coordination copy and contains one unresolved comment.',
     'Distribution of a working copy does not establish final approval or originator permission for public release. The responsible records office must locate the signed disposition.'),
    ('foreign-government information attribution', 'Foreign Liaison Review Branch', 'Director, Regional Assessments', 'foreign_relations', 'SECRET',
     'The fictional partner government supplied two paragraphs under a recorded confidentiality understanding. The receiving office added its own assessment in a separately identified paragraph.',
     'The source attribution and the understanding must travel with any extract. The training copy does not assert a real foreign-government agreement, waiver or release permission.'),
    ('assessment evidence audit', 'Analytic Quality Review Staff', 'Chief, Assessment Standards', 'intelligence', 'CONFIDENTIAL',
     'The quality review finds that two judgments cite the same fictional source summary, while a third relies on an uncited working note. The working note is absent from the record set.',
     'The review asks the author to distinguish evidence, assumptions and conclusions. A missing citation is a documentation gap, not permission to invent support or infer a classification outcome.'),
    ('missing annex registry search', 'Historical Records Registry', 'Director, Source Accountability', 'intelligence', 'SECRET',
     'The registry preserves an index and a routing receipt but not Annex B, which is still charged to its originating office. The review copy therefore does not establish the contents or current status of that annex.',
     'The action is to locate the complete record and its originating-office identifiers. The absence of an attachment does not authorize altered markings or a substitute substantive judgment.'),
    ('analytic briefing record', 'Regional Briefing Staff', 'Director, Assessment Support', 'intelligence', 'SECRET',
     'The fictional briefing records one observed event, one moderate-confidence judgment and one explicitly unresolved question. The chair requested further evidence before adopting the proposed wording.',
     'The signed minutes preserve the qualification and distinguish the briefing from a policy decision. Later decisions must be read in their own dated records.'),
]
AGENCIES = [
    'DEFENSE INTELLIGENCE AGENCY', 'CENTRAL INTELLIGENCE AGENCY', 'NATIONAL SECURITY AGENCY',
    'NATIONAL IMAGERY AND MAPPING AGENCY', 'FEDERAL BUREAU OF INVESTIGATION', 'DEPARTMENT OF STATE',
    'DEFENSE INTELLIGENCE AGENCY', 'CENTRAL INTELLIGENCE AGENCY', 'DEFENSE INTELLIGENCE AGENCY',
    'CENTRAL INTELLIGENCE AGENCY', 'DEFENSE INTELLIGENCE AGENCY', 'DEPARTMENT OF STATE',
    'CENTRAL INTELLIGENCE AGENCY', 'DEFENSE INTELLIGENCE AGENCY', 'NATIONAL SECURITY AGENCY',
    'DEFENSE INTELLIGENCE AGENCY', 'CENTRAL INTELLIGENCE AGENCY', 'DEFENSE INTELLIGENCE AGENCY',
    'CENTRAL INTELLIGENCE AGENCY', 'DEFENSE INTELLIGENCE AGENCY',
]
FORMS = ['Intelligence assessment', 'Information report', 'Reporting coverage note', 'Imagery interpretation note',
         'Analytic file memorandum', 'Diplomatic reporting assessment', 'Requirements board record', 'Warning assessment',
         'Interagency coordination minutes', 'Registry accountability memorandum', 'Finished assessment review',
         'Source comparison memorandum', 'Economic intelligence note', 'Estimate coordination record',
         'Reporting evaluation memorandum', 'Production control record', 'Liaison attribution memorandum',
         'Analytic quality review', 'Registry search memorandum', 'Briefing memorandum']

AUTHORS = [('Avery R. Cole', 'Chief, Plans Coordination'), ('Jordan L. Mercer', 'Senior Policy Analyst'),
           ('Riley T. Lane', 'Chief, Readiness Assessments'), ('Casey M. Reed', 'Director, Staff Studies'),
           ('Morgan A. Hale', 'Executive Secretary')]


def packet_for(number: int, route: str, origin: date | None, category: str, control: str) -> dict:
    received = date(2026, 10, 5) + timedelta(days=number % 32)
    if route in {'FOIA', 'MANDATORY_DECLASSIFICATION_REVIEW'}:
        received = date(2026, 12, 1) + timedelta(days=number % 5)
    p = {
        'route': route, 'received': received.isoformat(), 'target_date': '2026-12-18',
        'target_basis': 'Internal training workload target; not a statutory determination, appeal or automatic-declassification deadline.',
        'records_series': f'SYN-IC-PERM-{number % 12 + 1:02d}: permanent intelligence production, coordination and records-control files (fictional series)',
        'permanent_status_evidence': 'Permanent historical value is stipulated for this fictional exercise; verify the actual approved schedule and appraisal before applying automatic declassification.',
        'file_block': {'id': f'SYN-BOX-{number // 8 + 1:03d}/FOLDER-{number:03d}',
                       'latest_record_date': origin.isoformat() if origin else None, 'integral': False},
        'original_classification_instruction': {
            'text': 'X1' if category in {'intelligence', 'communications'} else 'X6' if category == 'foreign_relations' else 'X4',
            'source_date': (origin - timedelta(days=90)).isoformat() if origin else None,
            'origin_order': 'Executive Order 12958-era source marking; not a current exemption approval'},
        'exemption': {'status': 'none', 'category': None, 'approval_reference': '', 'approved_on': None,
                      'next_review_date': None, 'verified': False, 'simulation': True},
        'delay': {'status': 'none', 'type': '', 'referral_sent': None, 'received': None, 'deadline': None,
                  'basis': 'No extension is presumed from an unresolved referral or administrative backlog.'},
        'statutory_control': control,
        'classification_status': 'Review copy bears simulated historical NSI markings; verify present status, source ownership and competent declassification authority.',
        'source_completeness': 'Memorandum and administrative enclosure present; verify the original source references with their custodians.',
        'intake_reason': '',
        'evidence_schema_version': 1,
        'evidence_items': [],
        'requires_content_signal_evidence': True,
        'content_signal_evidence': [],
    }
    if origin and origin.year < 1995:
        p['original_classification_instruction'] = {
            'text': 'OADR' if origin.year >= 1982 else 'Original legacy instruction not legible; obtain source control record',
            'source_date': (origin - timedelta(days=90)).isoformat(),
            'origin_order': 'Predecessor classification system; verify original control record rather than re-marking this archival copy'}
    if origin and origin.year >= 2003:
        p['original_classification_instruction'] = {
            'text': date(origin.year + 25, origin.month, origin.day).strftime('%Y%m%d'),
            'declassify_on_date': date(origin.year + 25, origin.month, origin.day).isoformat(),
            'source_date': (origin - timedelta(days=90)).isoformat(),
            'origin_order': 'EO 13526-era simulated source instruction' if origin.year >= 2010 else 'EO 12958 as amended in 2003; simulated source instruction'}
    if route == 'SYSTEMATIC':
        p['exemption'].update(status='requires_verification', category='25X1' if category == 'intelligence' else '25X5',
                              approval_reference='The fictional index notes an earlier exemption review; the signed approval and scope are not in this packet.')
        p['classification_status'] = 'Older holding: obtain the actual exemption/extension record immediately. Backlog and historic marking do not themselves continue classification.'
    if route in {'FOIA', 'MANDATORY_DECLASSIFICATION_REVIEW'}:
        p['request_clock'] = {
            'status': 'Verify receipt, proper component, perfection and any lawful tolling before calculating the deadline.',
            'perfected_receipt_date': None, 'acknowledged': (received + timedelta(days=2)).isoformat(), 'deadline': None,
            'legal_timeframe': 'FOIA normally requires a determination within 20 working days under the governing statutory rules; this is not a production promise.' if route == 'FOIA' else 'MDR response and administrative-appeal clocks follow the applicable agency and ISCAP rules; verify those dates separately.'}
        p['classification_status'] = 'Requested review may occur before 25 years; verify current classification and originating-agency equities.'
    if control:
        p['original_classification_instruction']['text'] = f'Not an EO declassification instruction for {control} portions; statutory review required'
        p['classification_status'] = f'Possible {control} material: stop ordinary NSI declassification treatment and obtain authorized statutory-control review.'
    return p


def scenarios() -> list[dict]:
    result = []
    for n in range(1, 101):
        topic_index = (n - 1) % 20
        topic, office, recipient, category, marking, fact, qualification = TOPICS[topic_index]
        if marking == 'CONFIDENTIAL':
            marking = 'SECRET'
        if n in {63, 66}:
            topic, office, recipient, category, marking = ('confidential source index reconciliation',
                'Originating Assessment Registry', 'Director, Source Control', 'intelligence', 'SECRET')
        if n <= 60:
            route, origin = 'AUTOMATIC', date(2001, 1, 9) + timedelta(days=(n - 1) * 5)
        elif n <= 70:
            year = [1994, 1998, 1976, 1951, 1989, 1976, 1951, 1997, 1999, 1988][n - 61]
            route, origin = 'SYSTEMATIC', date(year, n % 10 + 1, n % 20 + 3)
        elif n <= 80:
            route, origin = 'MANDATORY_DECLASSIFICATION_REVIEW', date([2008, 2011, 2013, 1999, 2004][n % 5], n % 10 + 1, n % 20 + 3)
        elif n <= 90:
            route, origin = 'FOIA', date([2007, 2012, 2005, 1996, 2009][n % 5], n % 10 + 1, n % 20 + 3)
        elif n <= 96:
            route, origin = 'SPECIALIST', date(1986 + n % 16, n % 10 + 1, n % 20 + 3)
        elif n <= 98:
            route, origin = 'STATUS_VERIFICATION', None if n == 97 else date(1998, 6, 12)
        else:
            route, origin = 'MANDATORY_DECLASSIFICATION_REVIEW', date(2001, n % 10 + 1, n % 20 + 3)
        if n == 71:
            origin = date(2018, 2, 14)
        elif n == 81:
            origin = date(2015, 5, 20)
        # The active exercise contains only simulated SECRET and TOP SECRET NSI.
        # Statutory nuclear controls and CUI are outside this requested corpus.
        control = ''
        if 91 <= n <= 95:
            marking = 'SECRET'
        if control:
            marking = 'SECRET'
        packet = packet_for(n, route, origin, category, control)
        agency = AGENCIES[topic_index]
        if agency == 'DEFENSE INTELLIGENCE AGENCY' and origin and origin.year < 1961:
            agency = 'CENTRAL INTELLIGENCE AGENCY'
        if agency == 'NATIONAL SECURITY AGENCY' and origin and origin.year < 1952:
            agency = 'CENTRAL INTELLIGENCE AGENCY'
        if agency == 'NATIONAL IMAGERY AND MAPPING AGENCY':
            if origin and origin.year >= 2003:
                agency = 'NATIONAL GEOSPATIAL-INTELLIGENCE AGENCY'
            elif origin and origin.year < 1996:
                agency = 'DEFENSE INTELLIGENCE AGENCY' if origin.year >= 1961 else 'CENTRAL INTELLIGENCE AGENCY'
        if topic_index == 15 and origin and origin.year >= 2005:
            agency = 'OFFICE OF THE DIRECTOR OF NATIONAL INTELLIGENCE'
        reviewing_agency = agency
        if agency == 'DEPARTMENT OF STATE':
            reviewing_agency = 'DEFENSE INTELLIGENCE AGENCY'
        if control:
            agency, reviewing_agency = 'DEPARTMENT OF DEFENSE', 'DEPARTMENT OF DEFENSE'
        packet['originating_office'] = office + ' (fictional training office)'
        packet['originating_element'] = agency
        packet['reviewing_element'] = reviewing_agency
        packet['current_custodian'] = f'Fictional {agency.title()} historical registry; no actual NARA accession is represented'
        packet['case_reference'] = f'IC-REV-2026-{n:03d}'
        packet['classification_method'] = 'ORIGINAL' if n % 5 == 0 else 'DERIVATIVE'
        packet['public_process_basis'] = ['Executive Order 13526', '32 CFR Part 2001',
                                         'ICD 710 public classification/control-marking framework',
                                         'ICD 203 public analytic standards as a 2026 review reference, not a retroactive source authority']
        if n in {71, 81}:
            end = date(origin.year + 10, origin.month, origin.day)
            packet['original_classification_instruction'].update(text=end.strftime('%Y%m%d'), declassify_on_date=end.isoformat())
            if n == 81:
                packet['classification_status'] = 'The explicit source declassification date has passed. Verify any valid recorded extension immediately; do not wait until 25 years or continue protection merely because the old copy says SECRET.'
        if n in {12, 24, 36, 48, 60}:
            packet['file_block'].update(integral=True, latest_record_date='2002-02-15',
                                         basis='Fictional index describes an integral block closed in 2002. Verify that the records meet the definition before using this date.')
        if n in {9, 19, 29, 39, 49, 59}:
            packet['source_completeness'] = 'Annex B is listed but not included. Obtain the annex and its originator identification before treating the record as complete.'
        if n in {63, 66}:
            packet['exemption'].update(category='50X1-HUM', approval_reference='Fictional index flags source-identity material. Obtain actual approval and scope; this is not evidence of a valid 50-year exception.')
        if n in {64, 67}:
            packet['exemption'].update(category=None, approval_reference='75-year checkpoint: no exceptional continuation is established here. Confirm any actual authority and the specific covered information.')
        equities = ['DEPARTMENT OF STATE'] if category == 'foreign_relations' else ['NATIONAL SECURITY AGENCY'] if category == 'intelligence' and n % 3 == 0 else []
        if n in {63, 66}:
            equities = ['DEFENSE INTELLIGENCE AGENCY']
        if n == 96:
            marking, equities = 'TOP SECRET', ['NATIONAL SECURITY AGENCY']
            packet['specialist_reason'] = 'An ordinary TOP SECRET supporting annex is held separately. Confirm source completeness and originating-office authority; the specialist referral does not create a statutory exception or extend classification.'
        elif route == 'SPECIALIST':
            packet['specialist_reason'] = 'Ordinary SECRET source-accountability referral: resolve the supporting-annex, attribution and custody issues with the originating office. No statutory control or special access marking is stipulated.'
            packet['classification_status'] = 'Simulated historical SECRET record pending originating-office source and authority review; no continued-classification exception or public-release decision is established.'
        if route == 'STATUS_VERIFICATION':
            packet.update(intake_reason='Reconcile the originating date and control record. This intake assignment does not establish a lawful delay of automatic declassification.',
                          permanent_status_evidence='Schedule/appraisal evidence absent; records officer verification required.',
                          classification_status='Unresolved: verify actual status, provenance and any applicable deadline.')
        if route == 'RELEASE':
            packet['classification_status'] = 'A separate fictional prior NSI declassification action is stipulated; no public-release approval is stipulated.'
            packet['declassification_history'] = {'status': 'recorded_training_event', 'date': '2026-09-30',
                                                  'authority': 'Fictional prior NSI action only; obtain the signed determination in a real case.', 'simulation': True}
        source_marking = f'SECRET//{control}' if control and control != 'TFNI' else marking
        if control == 'TFNI':
            packet['original_classification_instruction']['text'] = 'Ordinary instruction not legible on registry copy; consult original nuclear-control record'
            packet['original_classification_instruction']['origin_order'] = 'Historical source notation unresolved; TFNI is a 2026 statutory-review intake flag, not an invented 1999 source marking'
        author, author_title = AUTHORS[n % 5]
        form = FORMS[topic_index]
        if 91 <= n <= 95:
            topic, form = 'supporting-annex source accountability', 'Registry accountability memorandum'
        elif n == 96:
            topic, form = 'separately controlled annex custody', 'Annex accountability memorandum'
        variant, record_id = (n - 1) // 20 + 1, f'IC-TRN-{EDITION_KEY}-{n:03d}'
        title = f'{topic.title()} — {form.lower()} {variant}'
        portion = 'TS' if marking == 'TOP SECRET' else 'C' if marking == 'CONFIDENTIAL' else 'S'
        paragraphs = [
            f'1. (U) Scope and key judgment. This {form.lower()} records the {topic} examined by the {office}. The retained copy is product revision {variant}; it is not an operational directive or policy authorization.',
            f'2. ({portion}) Reporting and assessment. {fact}',
            f'3. (U) Confidence and limitations. {qualification}',
            f'4. ({portion}) Coordination record. Revision {variant} retains reference set {n:03d}. The review group records {variant + 1} concurrence comments and one unresolved documentation question. The signature below certifies this record copy only; it does not resolve the outstanding source question.',
            '5. (U) Source accountability. Preserve the originating-element identifiers and the distinction between source reporting and analysis in any extract. Report missing material and unresolved discrepancies to the originating registry.',
            '6. (U) Recorded action. Reconcile the listed source papers and return a comment sheet identifying concurrence, dissent or a specific information gap. Retain the signed record, source list and comment sheet together. Public distribution requires its own authorized determination.',
        ]
        if equities:
            paragraphs[4] += f" Preserve the source identification of the contribution from {', '.join(equities)} in any extract."
        if n in {2, 10, 22, 42, 82, 99}:
            paragraphs[5] += ' Administrative contact: Taylor Quinn, 202-555-0142, t.quinn@example.invalid. These fictional contact fields are not a classification basis.'
        if control:
            paragraphs = [
                '1. (U) Purpose. Reconcile the registry and transfer entries for a separately controlled historical folder.',
                f'2. (S) Marking discrepancy. The source cover and transfer list identify {control}. The technical attachment is not in this administrative copy. Statutory-control status cannot be resolved by an NSI age calculation.',
                '3. (U) Accountability. The original index, transfer receipt and charge-out record are preserved. The technical attachment remains with the designated custodian; no substitute contents have been created.',
                '4. (U) Action. Refer through the authorized statutory-control channel. A missing attachment, an old date, a historic marking or the word Formerly does not authorize declassification.',
                '5. (U) Custody. Preserve all source identifiers with the folder while the responsible authority reconciles the control record.',
                '6. (U) Scope. This accountability copy contains no nuclear design, weapon performance, foreign nuclear technology or technical exploitation information.',
            ]
            if control == 'TFNI':
                paragraphs[1] = '2. (S) Marking discrepancy. The transfer list refers to foreign-nuclear information and an originating control entry not reproduced on this registry copy. The technical attachment is absent. Obtain the original control record and coordinate through the responsible nuclear-information authority.'
        if n == 96:
            paragraphs[1] = '2. (TS) Source index. A separately controlled intelligence annex is not present. Its originating control office must verify access and review instructions before a determination concerning that annex.'
        if n in {63, 66}:
            paragraphs = [
                '1. (U) Purpose. Reconcile the originating office\'s source-control index with the regional assessment file before transferring the signed record set.',
                '2. (S) Source relationship. Index entry Cedar-11 identifies a wholly fictional confidential human-source relationship. The originating office recorded an expectation that the identity and the relationship remain confidential. The administrative copy uses an alias; the separate identity sheet is not included.',
                '3. (U) Accountability. Keep the source identifier associated with the assessment and preserve the originating-office attribution in any extract. The absence of the identity sheet does not resolve the status of information in the complete holding.',
                '4. (S) Coordination. The receiving staff may use the assessment for the agreed planning purpose. Questions about onward distribution or source identification go to the originating source-control office.',
                '5. (U) Record set. The signed memorandum, source index and coordination receipt form the official file. The separately held identity sheet remains listed in the originating registry.',
                '6. (U) Action. Confirm custody and report any missing source-control paper through the registry. No source-handling technique, operational access or actual identity is contained in this fictional copy.',
            ]
        if route == 'STATUS_VERIFICATION':
            paragraphs[0] = '1. (U) Purpose. Reconcile an incomplete historical record with its original registry and classification-control entries before further processing.'
            paragraphs[2] = '3. (U) Provenance issue. The surviving copy does not establish the complete originating date or instruction. Obtain the transfer index and control sheet; do not invent a date.'
        due = date(origin.year + 25, 12, 31).isoformat() if origin and not control and route in {'AUTOMATIC', 'SYSTEMATIC'} else None
        if packet['file_block']['integral']:
            due = '2027-12-31'
        profile = {
            'record_id': record_id, 'title': title,
            'summary': f'Fictional {agency.title()} {form.lower()} concerning {topic}; {route.replace("_", " ").lower()} review assignment.',
            'document_date': origin.isoformat() if origin else None,
            'classification': 'DECLASSIFIED' if route == 'RELEASE' else marking, 'original_classification': marking,
            'simulated_source_marking': source_marking, 'markings': [marking],
            'originating_agency': agency, 'reviewing_agency': reviewing_agency,
            'equity_agencies': ','.join(equities), 'state_equity': 'DEPARTMENT OF STATE' in equities,
            'equity_review_complete': not bool(equities), 'other_agency_record': agency != reviewing_agency,
            'referral_required': bool(equities) or agency != reviewing_agency,
            'review_type': route, 'permanent_historical_value': 'unknown' if route == 'STATUS_VERIFICATION' else 'true',
            'prior_declassification_status': 'FULL' if route == 'RELEASE' else 'NONE',
            'release_review_completed': False, 'release_withholding_authorities': '', 'release_segregable': 'unknown',
            'content_signals': ['restricted_data'] if control == 'RD' else ['formerly_restricted_data'] if control == 'FRD' else [],
            'retention_recommended': False, 'approved_guide_exemption': None,
            'record_category': category,
            'classification_basis': 'Historical simulated NSI marking only. No current exemption, continued-classification authority or public-release approval is established by this training record.',
            'review_due_date': due, 'review_window_years': 25, 'active_review_cohort': route == 'AUTOMATIC',
            'handling_status': 'SANITIZED-SYNTHETIC', 'attestation': 'accepted', 'corpus_edition': EDITION,
            'corpus_active': True, 'review_packet': packet,
        }
        result.append({'number': n, 'record_id': record_id, 'title': title, 'form': form, 'office': office,
                       'to': recipient, 'date': origin.isoformat() if origin else 'Undated; registry date unresolved',
                       'origin': origin, 'source_marking': source_marking, 'author': author, 'author_title': author_title,
                       'paragraphs': paragraphs, 'profile': profile, 'topic': topic, 'variant': variant,
                       'agency': agency, 'fact': paragraphs[1], 'qualification': paragraphs[2]})
    return result


def authored_scenarios() -> list[dict]:
    """Use individually written source narratives, without generating review prose."""
    values = scenarios()
    authored = {}
    for filename in ('source_authoring_001_035.json', 'source_authoring_036_070.json',
                     'source_authoring_071_100.json'):
        path = ROOT / 'data' / 'demo_documents' / 'authoring' / filename
        if not path.exists():
            raise RuntimeError(f'Complete authored source collection required: {filename}')
        for item in json.loads(path.read_text(encoding='utf-8')):
            number, paragraphs = item['number'], item['paragraphs']
            if type(number) is not int or number in authored or not 1 <= number <= 100:
                raise RuntimeError('Authored source numbers must uniquely cover cases 1–100')
            if not isinstance(paragraphs, list) or len(paragraphs) != 6:
                raise RuntimeError(f'Case {number}: six complete source paragraphs required')
            if any(not isinstance(p, str) or not p.startswith(f'{i}. (')
                   for i, p in enumerate(paragraphs, 1)):
                raise RuntimeError(f'Case {number}: numbered, portion-marked source text required')
            authored[number] = paragraphs
    if set(authored) != set(range(1, 101)):
        raise RuntimeError('The authored source collection is incomplete')
    for value in values:
        value['paragraphs'] = list(authored[value['number']])
        if value['number'] in {2, 10, 22, 42, 82, 99} and 't.quinn@example.invalid' not in value['paragraphs'][5]:
            value['paragraphs'][5] += (' Administrative contact: Taylor Quinn, 202-555-0142, '
                                       't.quinn@example.invalid. These invented administrative '
                                       'contact fields are not a classification basis.')
        value['fact'], value['qualification'] = value['paragraphs'][1:3]
        value['profile']['fictional_countries'] = list(FICTIONAL_COUNTRIES)
        value['profile']['source_authoring'] = 'Individually authored ChatGPT-session fictional narratives'
    return values


# Keep metadata inspection possible while authoring is in progress; rendering
# itself requires and validates the complete individually authored collection.
SCENARIOS = scenarios()
CSS = '''
@page{size:Letter;margin:0}*{box-sizing:border-box}body{margin:0;color:#111;background:white;font:10.5pt/1.35 Georgia,'Times New Roman',serif}
.page{width:8.5in;height:11in;padding:.42in .66in .58in;position:relative;page-break-after:always;overflow:hidden}.page:last-child{page-break-after:auto}
.training{text-align:center;font:bold 9pt/1.2 Arial,sans-serif;border:1px solid #46596d;background:#eef3f8;color:#243850;padding:5px}.marking{text-align:center;font:bold 12pt Arial,sans-serif;margin:8px 0}
.masthead{text-align:center;font:bold 12pt/1.25 Arial,sans-serif;margin:12px 0}.masthead small{display:block;font:9pt Arial,sans-serif;margin-top:4px}h1{font:bold 13pt/1.25 Arial,sans-serif;margin:12px 0}
h2{font:bold 10.5pt Arial,sans-serif;margin:13px 0 7px}p{margin:0 0 10px}.head{font:9pt/1.3 Arial,sans-serif;border-top:1px solid #555;border-bottom:1px solid #555;margin:8px 0 16px;padding:8px 0}.head div{margin:5px 0}
.label{font-weight:bold;display:inline-block;width:1.22in;vertical-align:top}.signature{font:9pt Arial,sans-serif;margin:18px 0 12px 3.4in}.authority{font:8.3pt/1.35 Arial,sans-serif;border-top:1px solid #777;margin-top:14px;padding-top:7px}.authority div{margin:4px 0}
table{width:100%;border-collapse:collapse;font:9pt/1.3 Arial,sans-serif}th,td{border:1px solid #777;padding:6px;text-align:left;vertical-align:top}th{background:#edf1f4}td:first-child{width:25%;font-weight:bold}
.footer{position:absolute;bottom:.14in;left:.66in;right:.66in;border-top:1px solid #777;padding-top:5px;text-align:center;font:7.6pt/1.2 Arial,sans-serif}.footer .id{display:flex;justify-content:space-between;margin-bottom:3px}.packet{font:9pt/1.35 Arial,sans-serif}.packet h1{font-size:13pt}.packet table{font-size:8.2pt}.packet th,.packet td{padding:5px}.notice{padding:8px;border-left:4px solid #555;background:#f2f4f5;margin:8px 0;font:9pt/1.3 Arial,sans-serif}
'''


def e(value: object) -> str:
    return html.escape(str(value), quote=True)


def frame(s: dict, number: int, content: str, packet: bool = False) -> str:
    title = '2026 REVIEW PACKET — SIMULATED CASE PROCESSING' if packet else 'SIMULATED HISTORICAL MARKING: ' + e(s['source_marking'])
    return f'''<section class="page{' packet' if packet else ''}"><div class="training">EXAMPLE DOCUMENT — UNCLASSIFIED — WHOLLY SYNTHETIC TRAINING MATERIAL<br>NOT AN AUTHENTIC GOVERNMENT RECORD OR CLASSIFICATION / RELEASE AUTHORITY</div>
    <div class="marking">{title}</div>{content}<div class="footer"><div class="id"><span>{e(s['record_id'])} · Edition {EDITION}</span><span>Page {number} of 3</span></div>
    Every person, unit, place, estimate and operation is fictional.<br>UNCLASSIFIED // SYNTHETIC TRAINING ONLY — NO ACTUAL CLASSIFIED INFORMATION</div></section>'''


def source_pages(s: dict) -> str:
    instruction = s['profile']['review_packet']['original_classification_instruction']
    origin = s['origin']
    reason = 'Historical classification-control record not supplied; resolve with originator'
    if origin and origin.year >= 1995:
        section = '1.4' if origin.year >= 2003 else '1.5'
        suffix = '(c)' if s['profile']['record_category'] in {'intelligence', 'communications'} else '(d)' if s['profile']['record_category'] == 'foreign_relations' else '(a)'
        reason = f'Historical EO category {section}{suffix}; simulated source basis, not a current exemption'
    header = f'''<div class="masthead">{e(s['agency'])}<small>FICTIONAL TRAINING ELEMENT · {e(s['office'])}</small></div>
    <h1>{e(s['form']).upper()}</h1><div class="head"><div><span class="label">DATE</span>{e(s['date'])}</div>
    <div><span class="label">CONTROL / COPY</span>SYN-IC-{s['number']:03d}-{s['variant']} · Record copy</div>
    <div><span class="label">FOR</span>{e(s['to'])}</div><div><span class="label">PREPARED BY</span>{e(s['author_title'])}, {e(s['office'])}</div>
    <div><span class="label">SUBJECT</span>{e(s['topic'].title())} — revision {e(s['variant'])}</div></div>'''
    body = ''.join(f'<p>{e(p)}</p>' for p in s['paragraphs'][:3])
    if s['profile']['review_packet']['classification_method'] == 'ORIGINAL':
        source_block = f'<div><span class="label">Reason</span>{e(reason)}</div>'
        classified_by = f'{s["author"]}, fictional original-classification office for this exercise'
    else:
        source_block = f'<div><span class="label">Derived From</span>Multiple sources: fictional source list SYN-SRC-{s["number"]:03d}, dated {e(instruction["source_date"] or "not established")}; list retained on page 2</div>'
        classified_by = f'{s["author"]}, fictional derivative-classification reviewer'
    authority = f'''<div class="authority"><strong>Historical {s['profile']['review_packet']['classification_method'].lower()} control block — simulated source transcription</strong>
    <div><span class="label">Classified By</span>{e(classified_by)}</div>{source_block}
    <div><span class="label">Declassify On</span>{e(instruction['text'])}</div></div>'''
    first = frame(s, 1, header + body + authority)
    second = f"<h1>{e(s['form'])} — continuation</h1><p><strong>SUBJECT:</strong> {e(s['topic'].title())}</p>" + ''.join(f'<p>{e(p)}</p>' for p in s['paragraphs'][3:])
    second += f'''<h2>Enclosure 1 — fictional source list SYN-SRC-{s['number']:03d}</h2><table><tr><th>Source / role</th><th>Agency attribution and status</th></tr>
    <tr><td>A · Source reporting</td><td>SYN-REP-{s['number']:03d}; {e(s['agency'])}; dated {e(instruction['source_date'] or 'not established')}. Reporting and the analyst's interpretation remain separate.</td></tr>
    <tr><td>B · Coordination comment</td><td>SYN-COORD-{s['number']:03d}; {e(s['profile']['equity_agencies'] or s['agency'])}. Retain attribution and the unresolved comment with any extract.</td></tr>
    <tr><td>C · Annex / custody</td><td>Source papers remain with their originating registries. {e(s['profile']['review_packet']['source_completeness'])}</td></tr>
    <tr><td>Record set</td><td>Product revision {s['variant']}, source list and signed comment sheet retained together. This list contains no real source identifier or approval.</td></tr></table>
    <div class="signature">{e(s['author']).upper()}<br>{e(s['author_title'])}<br>Fictional signature for training only</div>'''
    return first + frame(s, 2, second)


def packet_page(s: dict) -> str:
    p, r = s['profile'], s['profile']['review_packet']
    block, exemption = r['file_block'], r['exemption']
    origin = s['origin']
    if origin and not r['statutory_control'] and p['review_type'] in {'AUTOMATIC', 'SYSTEMATIC'}:
        milestones = '; '.join(f'{years}-year: {origin.year + years}-12-31' for years in (25, 50, 75))
        if block['integral']:
            milestones += f". Claimed integral-block 25-year date: {p['review_due_date']}; verify block qualification."
        milestones += '. These dates are checkpoints, not exemption approvals or release determinations.'
    else:
        milestones = 'This is not an ordinary age-triggered assignment. Apply the recorded request, source-instruction, status, statutory or access-review process; no public release date is stipulated.'
    block_description = 'Integral block claimed' if block['integral'] else 'Individual record; no integral block stipulated'
    exemption_description = 'No approved exemption stipulated. ' if exemption['status'] == 'none' else 'Approval is not verified. '
    if exemption['category']:
        exemption_description += f"Claimed category: {exemption['category']}. "
    exemption_description += exemption['approval_reference'] or 'An analyst recommendation or a training guide is not an approved exemption.'
    rows = [
        ('Assignment / received', f"{r['route'].replace('_', ' ')} / {r['received']}"),
        ('Internal target', f"{r['target_date']}. {r['target_basis']}"),
        ('Historical source date', p['document_date'] or 'Not established; do not invent an origin date'),
        ('NSI age checkpoints', milestones),
        ('Series / appraisal', f"{r['records_series']}. {r['permanent_status_evidence']}"),
        ('File block', f"{block['id']}. {block_description}; latest dated item: {block['latest_record_date'] or 'not established'}. Verify the block relationship."),
        ('Current status question', r['classification_status']),
        ('Custody / completeness', r['current_custodian'] + '. ' + r['source_completeness']),
        ('Originator / reviewer', f"{p['originating_agency']} / {p['reviewing_agency']}. " + ('The receiving reviewer cannot clear the originator\'s information without applicable authority.' if p['other_agency_record'] else 'Verify the component delegation and all contributed information.')),
        ('Other-agency equities', p['equity_agencies'] or 'None stipulated; absence of a tag is not proof that no equity exists.'),
        ('Exemption evidence', exemption_description),
        ('Referral / delay', r['delay']['basis']),
        ('Statutory control', r['statutory_control'] or r.get('specialist_reason', 'None stipulated; confirm the actual source markings.')),
    ]
    if 'request_clock' in r:
        rows[11] = ('Request clock', r['request_clock']['legal_timeframe'] + ' ' + r['request_clock']['status'])
    if r['intake_reason']:
        rows[9] = ('Intake verification', r['intake_reason'])
    content = f"<h1>REVIEW PACKET — prepared {EDITION}</h1><p><strong>Case:</strong> {e(r['case_reference'])} · <strong>Record:</strong> {e(s['record_id'])}<br>{e(s['title'])}</p>"
    content += "<div class='notice'>This processing sheet is a 2026 training annotation, not part of the historical source on pages 1–2. It stipulates exercises, not real approvals, exemptions, appraisals or release decisions.</div>"
    content += '<table>' + ''.join(f'<tr><td>{e(k)}</td><td>{e(v)}</td></tr>' for k, v in rows) + '</table>'
    content += "<p class='notice'><strong>Analyst task:</strong> verify scope, completeness, current guide and competent authority; support the recommendation and identify unresolved equities. Declassification and public access are separate. A date, classification level, backlog, database status or synthetic guide does not authorize continued classification or public release.</p>"
    return frame(s, 3, content, True)


def build_html(s: dict) -> str:
    return f"<!doctype html><html lang='en'><head><meta charset='utf-8'><style>{CSS}</style></head><body>{source_pages(s)}{packet_page(s)}</body></html>"


def chromium_path() -> str:
    cached = Path('/home/kyle/.cache/ms-playwright/chromium-1194/chrome-linux/chrome')
    if cached.is_file():
        return str(cached)
    for name in ('chromium', 'google-chrome', 'chromium-browser'):
        value = shutil.which(name)
        if value:
            return value
    raise SystemExit('An installed Chromium is required; no download is performed.')


def freeze_legacy_indexes() -> None:
    manifest_path = OUT / 'manifest.json'
    if not manifest_path.exists():
        return
    prior_edition = json.loads(manifest_path.read_text()).get('corpus_edition', '2026-12-09')
    if prior_edition == EDITION:
        return
    for filename in ('upload_profiles.json', 'manifest.json'):
        source, target = OUT / filename, OUT / ('legacy_' + prior_edition + '_' + filename)
        if target.exists():
            if target.read_bytes() != source.read_bytes():
                raise RuntimeError('Prior edition index already exists with different bytes; inspect before replacing it')
        else:
            shutil.copyfile(source, target)


def exact_paragraph(body: str, paragraph: str, start: int, end: int) -> dict:
    # PDF text may introduce wrapping after a printed hyphen. Save the actual raw
    # substring and offsets, never a normalized quote that differs from the source.
    words = [re.escape(word).replace(r'\-', r'\-\s*') for word in paragraph.split()]
    found = re.search(r'\s+'.join(words), body[start:end])
    if found is None:
        raise RuntimeError('A rendered source paragraph cannot be exactly located in the extracted PDF text')
    first, last = start + found.start(), start + found.end()
    return {'start': first, 'end': last, 'quote': body[first:last]}


def bind_source_evidence(s: dict, page_texts: list[str]) -> tuple[str, list[dict]]:
    body = '\n\n'.join(page_texts)
    ranges, offset = [], 0
    for number, text in enumerate(page_texts, 1):
        ranges.append({'page': number, 'start': offset, 'end': offset + len(text),
                       'source_role': 'historical_source' if number <= 2 else 'review_packet'})
        offset += len(text) + 2
    packet = s['profile']['review_packet']
    packet['source_page_ranges'] = ranges
    facts = []
    for index, paragraph in enumerate(s['paragraphs']):
        number = 1 if index < 3 else 2
        boundary = ranges[number - 1]
        proof = exact_paragraph(body, paragraph, boundary['start'], boundary['end'])
        facts.append({'paragraph': index + 1, 'source_page': number, 'source_role': 'historical_source', **proof})
    packet['evidence_items'] = []
    packet['content_signal_evidence'] = []
    for signal in s['profile']['content_signals']:
        proof = facts[1]
        item = {'signal': signal, 'source_page': proof['source_page'],
                'start': proof['start'], 'end': proof['end'], 'quote': proof['quote']}
        packet['content_signal_evidence'].append(item)
        packet['evidence_items'].append({'id': f'{s["record_id"]}-signal-{len(packet["evidence_items"]) + 1}',
                                        'kind': 'source_control_indication', 'field': 'content_signals', 'value': signal,
                                        'source_role': 'historical_source', **item})
    return body, facts


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument('--only', type=int, help='Render one case for inspection; do not replace active indexes.')
    parser.add_argument('--reuse-rendered', action='store_true', help='Resume an interrupted edition, retaining only PDFs whose source text and instruction match the current scenarios.')
    args = parser.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    selected = [s for s in authored_scenarios() if args.only is None or s['number'] == args.only]
    if not selected:
        raise SystemExit('Case must be 1–100')
    if args.only is None:
        freeze_legacy_indexes()
    profiles, manifest, review_bundle = {}, [], []
    browser = chromium_path()
    with tempfile.TemporaryDirectory(prefix='declass-training-pdfs-') as temporary:
        temp = Path(temporary)
        for s in selected:
            filename = f"trn_v{EDITION_KEY}_{s['number']:03d}.pdf"
            output = OUT / filename
            html_path, raw = temp / (filename + '.html'), temp / ('raw_' + filename)
            reuse = False
            if args.reuse_rendered and output.is_file():
                prior = PdfReader(output)
                prior_text = ' '.join((page.extract_text() or '') for page in prior.pages[:2])
                instruction = s['profile']['review_packet']['original_classification_instruction']['text']
                reuse = len(prior.pages) == 3 and instruction in ' '.join(prior_text.split())
                if reuse:
                    prior_body = '\n\n'.join(page.extract_text() or '' for page in prior.pages)
                    for paragraph in s['paragraphs']:
                        try:
                            exact_paragraph(prior_body, paragraph, 0, len(prior_body))
                        except RuntimeError:
                            reuse = False
                            break
            if not reuse:
                html_path.write_text(build_html(s), encoding='utf-8')
                subprocess.run([browser, '--headless', '--no-sandbox', '--disable-gpu', '--no-pdf-header-footer',
                                '--disable-background-networking', f'--user-data-dir={temp / "browser-profile"}',
                                f'--print-to-pdf={raw}', html_path.as_uri()], check=True,
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            reader = PdfReader(output if reuse else raw)
            if len(reader.pages) != 3:
                raise RuntimeError(f'{filename}: expected 3 pages, got {len(reader.pages)}')
            page_texts = [page.extract_text() or '' for page in reader.pages]
            text = '\n'.join(page_texts)
            flat_text = ' '.join(text.split())
            if text.count('UNCLASSIFIED — WHOLLY SYNTHETIC TRAINING MATERIAL') != 3:
                raise RuntimeError(f'{filename}: missing per-page training notices')
            if 'synthetic guide does not authorize continued classification or public release.' not in flat_text:
                raise RuntimeError(f'{filename}: processing sheet was clipped')
            if not reuse:
                writer = PdfWriter()
                for page in reader.pages:
                    writer.add_page(page)
                writer.add_metadata({'/Title': s['title'], '/Author': 'Fictional training staff',
                                     '/Creator': 'Declassify synthetic IC review collection', '/CreationDate': f'D:{EDITION_KEY}000000Z',
                                     '/ModDate': f'D:{EDITION_KEY}000000Z', '/Subject': 'UNCLASSIFIED synthetic training; no government authority'})
                with output.open('wb') as handle:
                    writer.write(handle)
            payload = output.read_bytes()
            final_texts = [page.extract_text() or '' for page in PdfReader(output).pages]
            body, facts = bind_source_evidence(s, final_texts)
            profiles[filename] = s['profile']
            manifest.append({'filename': filename, 'record_id': s['record_id'], 'pages': 3,
                             'sha256': hashlib.sha256(payload).hexdigest(), 'bytes': len(payload),
                             'corpus_edition': EDITION, 'actual_handling': 'UNCLASSIFIED // WHOLLY SYNTHETIC TRAINING ONLY'})
            review_bundle.append({'record_id': s['record_id'], 'pdf_filename': filename,
                                  'pdf_sha256': hashlib.sha256(payload).hexdigest(),
                                  'body_sha256': hashlib.sha256(body.encode()).hexdigest(),
                                  'profile': s['profile'], 'pages': final_texts, 'body': body,
                                  'source_paragraphs': facts})
            if s['number'] % 10 == 0 or args.only is not None:
                print(f"Rendered case {s['number']:03d}; 3 text-extractable pages", flush=True)
    if args.only is None:
        (OUT / 'upload_profiles.json').write_text(json.dumps(profiles, indent=2, sort_keys=True) + '\n')
        (OUT / 'manifest.json').write_text(json.dumps({'schema_version': '2.0', 'corpus_edition': EDITION,
                                                     'review_as_of': AS_OF.isoformat(), 'documents': manifest,
                                                     'legacy_note': 'Prior PDFs and frozen legacy indexes retained, not rewritten.'}, indent=2) + '\n')
        (OUT / f'review_bundle_{EDITION}.json').write_text(json.dumps({'schema_version': 1, 'corpus_edition': EDITION,
                                                                  'purpose': 'Exact fictional source material for a separate AI-session review; not generated recommendations.',
                                                                  'records': review_bundle}, indent=2) + '\n')
    print(f'Built {len(manifest)} versioned cases; prior editions retained', flush=True)


if __name__ == '__main__':
    main()
