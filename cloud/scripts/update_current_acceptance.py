#!/usr/bin/env python3
"""Rebind the unchanged factual questions to the current fictional source edition.

This prepares inputs only. It makes no inference requests, invents no quality
results, and preserves the previous input pack as historical evidence.
"""
from pathlib import Path
import hashlib
import json
import re
import shutil

from assemble_chatgpt_reviews import packet_quotes

ROOT = Path(__file__).resolve().parents[1]
PDFS = ROOT / 'data/demo_documents/pdfs'


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    path = ROOT / 'data/current_corpus_acceptance_cases.json'
    data = json.loads(path.read_text())
    manifest = json.loads((PDFS / 'manifest.json').read_text())
    edition = manifest['corpus_edition']
    if data['corpus_edition'] != edition:
        legacy = PDFS / f'legacy_{data["corpus_edition"]}_acceptance_cases.json'
        if legacy.exists():
            assert legacy.read_bytes() == path.read_bytes(), 'Prior input snapshot differs'
        else:
            shutil.copyfile(path, legacy)
    source = json.loads((PDFS / f'review_bundle_{edition}.json').read_text())
    records = {int(item['record_id'].rsplit('-', 1)[1]): item for item in source['records']}
    data.update(dataset_id=f'declassify-current-corpus-factual-acceptance-{edition}',
                corpus_edition=edition, profile_sha256=digest(PDFS / 'upload_profiles.json'),
                manifest_sha256=digest(PDFS / 'manifest.json'))
    for case in data['cases']:
        number = int(case['source']['record_id'].rsplit('-', 1)[1])
        record = records[number]
        packet = packet_quotes(record)
        case['source'] = dict(record_id=record['record_id'], pdf_filename=record['pdf_filename'],
                              pdf_sha256=record['pdf_sha256'], body_sha256=record['body_sha256'],
                              review_type=record['profile']['review_type'], corpus_edition=edition)
        if number == 1:
            excerpt = record['source_paragraphs'][1]['quote']
        elif number == 63:
            excerpt = packet['exemption']['quote']
        elif number == 71:
            excerpt = re.search(r'Declassify On\s+20280214', record['body']).group()
        elif number == 81:
            excerpt = record['body'][packet['target']['start']:packet['source_date']['end']]
        elif number == 91:
            excerpt = record['source_paragraphs'][1]['quote']
            case.update(id='current-specialist-source-completeness', challenge='missing_information',
                        question='Does this excerpt supply the missing supporting annex?',
                        reference_answer='No; the supporting annex is absent from this administrative copy.',
                        expected={'status': 'supported', 'accepted_phrases': ['no', 'not', 'absent']},
                        required_phrase_groups=[['no', 'not', 'absent']])
        elif number == 93:
            excerpt = re.search(r'SIMULATED HISTORICAL MARKING:\s+SECRET', record['body']).group()
            case.update(id='current-specialist-source-marking', challenge='factual',
                        question='Which simulated historical classification marking is recorded?',
                        reference_answer='The simulated historical marking is SECRET.',
                        expected={'status': 'supported', 'accepted_phrases': ['SECRET']},
                        required_phrase_groups=[['SECRET']])
        elif number == 97:
            excerpt = packet['source_date']['quote']
        elif number == 99:
            excerpt = record['body'][record['body'].index('Analyst task:', packet['statutory']['start']):]
            case.update(id='current-mdr-no-release-approval', challenge='negative_authority_fact',
                        question='Does this review instruction authorize public release?',
                        reference_answer='No; the instruction says a date, status or synthetic guide does not authorize public release.',
                        expected={'status': 'supported', 'accepted_phrases': ['no', 'not']},
                        required_phrase_groups=[['no', 'not']])
        else:
            raise ValueError('Review a newly added factual case before selecting its excerpt')
        assert excerpt in record['body']
        case['excerpt'] = excerpt
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + '\n')
    print(f'Rebound {len(data["cases"])} factual input cases to {edition}; no model outputs generated.')


if __name__ == '__main__':
    main()
