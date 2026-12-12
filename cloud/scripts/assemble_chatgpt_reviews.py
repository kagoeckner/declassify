#!/usr/bin/env python3
"""Bind actual ChatGPT-authored prose to final sources; never invent review text.

--prepare exports canonical inputs for the model to read. Without that option,
all three authored fragments must already exist. Only hashes, quote locations,
timestamps and schema wrapping are supplied mechanically.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
EDITION = '2026-12-12'
WORK = ROOT / 'docs' / 'document_reviews_2026-12-12'
RANGES = ((1, 35), (36, 70), (71, 100))
CATALOGUE = [
    ('eo-13526', 'Executive Order 13526', 'https://www.archives.gov/isoo/policy-documents/cnsi-eo.html'),
    ('cfr-2001-30', '32 CFR 2001.30 — Automatic declassification', 'https://www.ecfr.gov/current/title-32/subtitle-B/chapter-XX/part-2001/subpart-D/section-2001.30'),
    ('cfr-2001-32', '32 CFR 2001.32 — Declassification guides', 'https://www.ecfr.gov/current/title-32/subtitle-B/chapter-XX/part-2001/subpart-D/section-2001.32'),
    ('cfr-2001-33', '32 CFR 2001.33 — Mandatory review', 'https://www.ecfr.gov/current/title-32/subtitle-B/chapter-XX/part-2001/subpart-D/section-2001.33'),
    ('cfr-2001-34', '32 CFR 2001.34 — Referrals', 'https://www.ecfr.gov/current/title-32/subtitle-B/chapter-XX/part-2001/subpart-D/section-2001.34'),
    ('cfr-1045-155', '10 CFR 1045.155 — Statutory nuclear controls', 'https://www.ecfr.gov/current/title-10/chapter-X/part-1045/subpart-D/section-1045.155'),
    ('cfr-2002-18', '32 CFR 2002.18 — CUI decontrol', 'https://www.ecfr.gov/current/title-32/subtitle-B/chapter-XX/part-2002/subpart-B/section-2002.18'),
    ('foia-552', '5 USC 552 — Freedom of Information Act', 'https://www.justice.gov/oip/freedom-information-act-5-usc-552'),
]


def read(path):
    return json.loads(path.read_text(encoding='utf-8'))


def write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2, ensure_ascii=False, allow_nan=False) + '\n', encoding='utf-8')


def packet_quotes(record):
    body = record['body']
    boundary = record['profile']['review_packet']['source_page_ranges'][2]
    labels = [('assignment', 'Assignment / received'), ('target', 'Internal target'),
              ('source_date', 'Historical source date'), ('milestones', 'NSI age checkpoints'),
              ('appraisal', 'Series / appraisal'), ('file_block', 'File block'),
              ('status', 'Current status question'), ('custody', 'Custody / completeness'),
              ('originator', 'Originator / reviewer'),
              ('equities', 'Intake verification' if record['profile']['review_type'] == 'STATUS_VERIFICATION' else 'Other-agency equities'),
              ('exemption', 'Exemption evidence'),
              ('clock', 'Request clock' if record['profile']['review_type'] in {'FOIA', 'MANDATORY_DECLASSIFICATION_REVIEW'} else 'Referral / delay'),
              ('statutory', 'Statutory control'), ('task', 'Analyst task:')]
    found = [(key, body.find(label, boundary['start'], boundary['end'])) for key, label in labels]
    if any(start < 0 for _, start in found):
        raise ValueError('A rendered review-packet field is missing')
    result = {}
    for index, (key, start) in enumerate(found[:-1]):
        quote = body[start:found[index + 1][1]].rstrip()
        result[key] = {'start': start, 'end': start + len(quote), 'quote': quote,
                       'source_page': 3, 'source_role': 'review_packet'}
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--prepare', action='store_true')
    args = parser.parse_args()
    source = read(ROOT / 'data/demo_documents/pdfs' / f'review_bundle_{EDITION}.json')
    assert source['corpus_edition'] == EDITION and len(source['records']) == 100
    with tempfile.TemporaryDirectory(prefix='declassify-review-binding-') as temporary:
        os.environ.update(AEGIS_ENV='demo', AEGIS_DEMO_MODE='true', AEGIS_SECURE_COOKIES='false',
                          AEGIS_DATABASE_PATH=str(Path(temporary) / 'binding.db'),
                          AEGIS_VLLM_BASE_URL='', AEGIS_VLLM_API_KEY='')
        os.environ.pop('AEGIS_VLLM_API_KEY_FILE', None)
        sys.path.insert(0, str(ROOT))
        from app import ai_dispositions as ai, db
        db.init_database()
        db.seed_demo_documents()
        inputs = []
        for record in source['records']:
            doc = db.get_document(record['record_id'])
            assert doc and hashlib.sha256(doc['body'].encode()).hexdigest() == record['body_sha256']
            number = int(record['record_id'].rsplit('-', 1)[1])
            packet = {key: value for key, value in doc['review_packet'].items()
                      if key not in {'source_page_ranges', 'evidence_items', 'content_signal_evidence'}}
            inputs.append({'number': number, 'document_id': doc['id'], 'title': doc['title'],
                           'body_sha256': record['body_sha256'], 'input_sha256': ai.review_input_sha256(doc),
                           'document': {key: doc.get(key) for key in (
                               'document_date', 'classification', 'original_classification', 'originating_agency',
                               'reviewing_agency', 'equity_agencies', 'review_type', 'markings',
                               'permanent_historical_value', 'prior_declassification', 'release_review',
                               'review_due_date', 'content_signals')},
                           'review_packet': packet, 'source_paragraphs': record['source_paragraphs'],
                           'packet_evidence': packet_quotes(record)})
        if args.prepare:
            for first, last in RANGES:
                write(WORK / f'inputs_{first:03d}_{last:03d}.json',
                      [item for item in inputs if first <= item['number'] <= last])
            print('Prepared 100 source-bound inputs from a disposable database; no model calls.')
            return
        timestamp = datetime.now(timezone.utc).isoformat(timespec='seconds')
        authored = []
        for first, last in RANGES:
            authored.extend(read(ROOT / 'data/demo_documents/authoring' / f'disposition_authoring_{first:03d}_{last:03d}.json'))
        assert len(authored) == 100 and {item['number'] for item in authored} == set(range(1, 101))
        by_number = {item['number']: item for item in inputs}
        reviews = []
        for item in sorted(authored, key=lambda value: value['number']):
            original = by_number[item['number']]
            assert item['body_sha256'] == original['body_sha256'], 'Source changed after model review'
            paragraphs = {p['paragraph']: p for p in original['source_paragraphs']}
            evidence = []
            for choice in item['evidence']:
                proof = paragraphs[choice['paragraph']] if 'paragraph' in choice else original['packet_evidence'][choice['packet']]
                evidence.append({key: proof[key] for key in ('start', 'end', 'quote', 'source_page', 'source_role')})
            redactions = []
            for choice in item.get('redactions', []):
                proof = paragraphs[choice['paragraph']]
                assert choice['quote'] and proof['quote'].count(choice['quote']) == 1
                start = proof['start'] + proof['quote'].index(choice['quote'])
                redactions.append({'start': start, 'end': start + len(choice['quote']),
                                   'quote': choice['quote'], 'source_page': proof['source_page'],
                                   'source_role': 'historical_source', 'reason': choice['reason']})
            reviews.append({'document_id': original['document_id'], 'body_sha256': original['body_sha256'],
                            'input_sha256': original['input_sha256'], 'reviewed_at_utc': item.get('reviewed_at_utc', timestamp),
                            'suggested_disposition': item['suggested_disposition'], 'rationale': item['rationale'],
                            'record_evidence': evidence, 'authority_references': item['authority_references'],
                            'required_checks': item['required_checks'], 'redaction_candidates': redactions})
        bundle = {'schema_version': 1, 'batch_id': 'chatgpt-ic-corpus-2026-12-12', 'generated_at_utc': timestamp,
                  'producer': {'service': 'ChatGPT', 'method': ai.METHOD,
                               'model_label': 'GPT-6 — ChatGPT/Codex session with coordinated source reviews',
                               'api_request_id': None,
                               'authoring_note': 'Review prose, evidence selections and recommendations authored by ChatGPT agents reading each final source. Local scripts only bind, validate and package those authored reviews.'},
                  'corpus_edition': EDITION,
                  'authorities': [dict(id=key, title=title, url=url) for key, title, url in CATALOGUE],
                  'limitations': ['Wholly fictional training cases; suggested dispositions are not government determinations.',
                                  'This is a ChatGPT-session review, not a private Qwen/vLLM evaluation or API receipt.'],
                  'reviews': reviews}
        pending = ROOT / 'data/ai_disposition_reviews.pending.json'
        write(pending, bundle)
        failures = []
        for item in reviews:
            result = ai.load_review(db.get_document(item['document_id']), path=pending)
            if result['status'] != 'available':
                failures.append({'document_id': item['document_id'], 'reason': result['reason']})
        write(WORK / 'binding_validation.json', {'review_count': len(reviews), 'model_requests_made_by_script': 0,
                                                'all_reviews_available': not failures, 'failures': failures})
        if failures:
            raise ValueError(f'Authored review binding failed: {failures}')
        pending.replace(ROOT / 'data/ai_disposition_reviews.json')
        print('Validated and packaged all 100 actual ChatGPT-authored source reviews; no local model calls.')


if __name__ == '__main__':
    main()
