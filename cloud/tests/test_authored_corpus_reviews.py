"""The shipped AI review must remain tied to every final training document."""
import hashlib
import json
from pathlib import Path

from app import ai_dispositions, db


ROOT = Path(__file__).resolve().parents[1]


def test_all_current_documents_have_actual_source_bound_authored_reviews(tmp_path):
    database = tmp_path / 'authored-corpus.db'
    db.init_database(path=database)
    db.seed_demo_documents(path=database)
    source = json.loads((ROOT / 'data/demo_documents/pdfs/review_bundle_2026-12-12.json').read_text())
    authored = json.loads((ROOT / 'data/ai_disposition_reviews.json').read_text())
    assert len(authored['reviews']) == len(source['records']) == 100
    assert {item['document_id'] for item in authored['reviews']} == {item['record_id'] for item in source['records']}
    assert authored['producer']['service'] == 'ChatGPT'
    assert authored['producer']['api_request_id'] is None
    assert len({item['rationale'] for item in authored['reviews']}) == 100
    for record in source['records']:
        document = db.get_document(record['record_id'], path=database)
        review = ai_dispositions.load_review(document)
        assert review['status'] == 'available', (record['record_id'], review['reason'])
        assert review['body_sha256'] == hashlib.sha256(document['body'].encode()).hexdigest()
        assert any(item.get('source_role') == 'historical_source' for item in review['record_evidence'])
        assert review['required_checks'] and review['authority_references']
        # A still-plausible source edit cannot keep a previously authored result.
        changed = {**document, 'body': document['body'] + '\nAdditional source text.'}
        assert ai_dispositions.load_review(changed)['status'] == 'unavailable'
