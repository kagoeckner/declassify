"""Authored AI suggestions remain source-bound; validators never call a model."""
from copy import deepcopy
from datetime import datetime, timezone
from hashlib import sha256
import json

import pytest

from app import ai_dispositions as ai


@pytest.fixture
def authored(tmp_path):
    body = "Fictional historical source: six transport sorties are recorded.\n\nReview packet: current authority must be verified."
    boundary = body.index("\n\n")
    year = datetime.now(timezone.utc).year - 25
    document = {"id":"IC-TEST-001", "body":body, "document_date":f"{year}-02-01",
                "classification":"SECRET", "original_classification":"SECRET", "review_type":"AUTOMATIC",
                "permanent_historical_value":True, "corpus_active":True,
                "review_packet":{"source_page_ranges":[
                    {"page":1,"start":0,"end":boundary,"source_role":"historical_source"},
                    {"page":3,"start":boundary+2,"end":len(body),"source_role":"review_packet"}]}}
    quote = "six transport sorties"
    start = body.index(quote)
    record = {"document_id":document["id"], "body_sha256":sha256(body.encode()).hexdigest(),
              "input_sha256":ai.review_input_sha256(document), "reviewed_at_utc":"2026-12-11T23:00:00Z",
              "suggested_disposition":"human_review", "rationale":"An explicit model-authored fixture only: verify the actual instruction and current authority before deciding.",
              "record_evidence":[{"start":start,"end":start+len(quote),"quote":quote,"source_page":1}],
              "authority_references":[{"authority_id":"EO-13526","section":"3.1(b)","application":"The authorized originator or delegate must make the classification action."}],
              "required_checks":["Confirm the source instruction and current originating-agency authority."],
              "redaction_candidates":[]}
    collection = {"schema_version":1,"batch_id":"explicit-model-review-fixture-not-real-output",
                  "generated_at_utc":"2026-12-11T23:00:00Z",
                  "producer":{"service":"ChatGPT","method":ai.METHOD,"model_label":"Explicit test fixture, no model called","api_request_id":None},
                  "authorities":[{"id":"EO-13526","title":"Executive Order 13526","url":"https://www.archives.gov/isoo/policy-documents/cnsi-eo.html"}],
                  "reviews":[record]}
    path = tmp_path / "authored.json"
    def write():
        path.write_text(json.dumps(collection))
        ai._bundle.cache_clear()
    write()
    return document,record,collection,path,write


def test_recorded_review_is_available_with_source_and_model_provenance(authored):
    doc,record,_,path,_ = authored
    value = ai.load_review(doc,path=path)
    assert value["status"] == "available"
    assert value["suggested_disposition"] == record["suggested_disposition"]
    assert value["method"] == ai.METHOD and len(value["bundle_sha256"]) == 64
    assert value["record_evidence"][0]["source_role"] == "historical_source"
    assert value["authority_references"][0]["url"].startswith("https://www.archives.gov/")


@pytest.mark.parametrize("change",["text","classification","review_type","review_packet"])
def test_changed_decision_inputs_cannot_reuse_an_earlier_ai_review(authored,change):
    doc,_,_,path,_ = authored
    if change == "text":doc["body"] += " Changed source."
    elif change == "review_packet":doc["review_packet"]["intake_reason"] = "New status issue"
    else:doc[change] = "changed"
    value = ai.load_review(doc,path=path)
    assert value["status"] == "unavailable" and value["suggested_disposition"] is None
    assert "changed" in value["reason"]


def test_assignments_work_status_and_sqlite_boolean_encodings_do_not_change_binding(authored):
    doc,_,_,path,_ = authored
    doc.update(assigned_to=999,status="in_review",updated_at="later",permanent_historical_value=1)
    assert ai.load_review(doc,path=path)["status"] == "available"


@pytest.mark.parametrize("field,value",[("start",True),("end",99999),("quote","invented source"),("source_page",3),("source_role","review_packet")])
def test_source_quotes_must_match_raw_spans_page_and_role(authored,field,value):
    doc,record,_,path,write = authored
    record["record_evidence"][0][field] = value;write()
    assert ai.load_review(doc,path=path)["status"] == "unavailable"


@pytest.mark.parametrize("url",["javascript:alert(1)","https://archives.gov.evil.invalid/file","http://www.archives.gov/file","https://user:password@www.archives.gov/file"])
def test_public_authorities_require_fixed_official_https_hosts(authored,url):
    doc,_,collection,path,write = authored
    collection["authorities"][0]["url"] = url;write()
    assert ai.load_review(doc,path=path)["status"] == "unavailable"


@pytest.mark.parametrize("fault",["unknown_authority","missing_checks","unsupported_action","invented_api_receipt","duplicate_record"])
def test_invalid_provenance_or_review_structure_never_becomes_a_fallback_suggestion(authored,fault):
    doc,record,collection,path,write = authored
    if fault == "unknown_authority":record["authority_references"][0]["authority_id"] = "invented"
    elif fault == "missing_checks":record["required_checks"] = []
    elif fault == "unsupported_action":record["suggested_disposition"] = "RELEASED"
    elif fault == "invented_api_receipt":collection["producer"]["api_request_id"] = "not-an-actual-api-request"
    else:collection["reviews"].append(deepcopy(record))
    write();value = ai.load_review(doc,path=path)
    assert value["status"] == "unavailable" and value["label"] == "AI review unavailable"


def test_no_review_file_or_missing_record_remains_explicitly_unavailable(authored,tmp_path):
    doc,_,_,path,_ = authored
    assert ai.load_review(doc,path=tmp_path/"missing.json")["status"] == "unavailable"
    doc["id"] = "not-reviewed"
    assert "No ChatGPT-authored" in ai.load_review(doc,path=path)["reason"]


def test_cui_cannot_receive_an_ordinary_declassification_suggestion(authored):
    doc,record,_,path,write = authored
    doc.update(classification="CUI",review_type="RELEASE")
    record["body_sha256"] = sha256(doc["body"].encode()).hexdigest()
    record["input_sha256"] = ai.review_input_sha256(doc)
    record["suggested_disposition"] = "declassify_without_redactions";write()
    value = ai.load_review(doc,path=path)
    assert value["status"] == "unavailable" and "review track" in value["reason"]


def test_redaction_suggestion_requires_exact_nonoverlapping_historical_passages(authored):
    doc,record,_,path,write = authored
    record["suggested_disposition"] = "declassify_with_redactions";write()
    assert ai.load_review(doc,path=path)["status"] == "unavailable"
    candidate = {**record["record_evidence"][0],"reason":"Explicit fixture candidate for an authorized reviewer."}
    record["redaction_candidates"] = [candidate];write()
    assert ai.load_review(doc,path=path)["status"] == "available"
    record["redaction_candidates"].append(deepcopy(candidate));write()
    assert ai.load_review(doc,path=path)["status"] == "unavailable"


def test_review_packet_cannot_be_offered_as_a_source_document_redaction(authored):
    doc,record,_,path,write = authored
    quote="current authority must be verified"
    start=doc["body"].index(quote)
    record["suggested_disposition"]="declassify_with_redactions"
    record["redaction_candidates"]=[{"start":start,"end":start+len(quote),"quote":quote,"source_page":3,"reason":"Fixture"}]
    write();assert ai.load_review(doc,path=path)["status"] == "unavailable"


def test_frozen_review_keeps_original_model_text_and_bundle_provenance(authored):
    doc,record,_,path,write = authored
    saved=ai.load_review(doc,path=path)
    record["rationale"]="A later authored review must not replace a viewed snapshot.";write()
    assert ai.load_review(doc,path=path)["rationale"] != saved["rationale"]
    assert ai.validate_saved_review(doc,saved) == saved
    doc["body"] += " Changed source."
    assert ai.validate_saved_review(doc,saved)["status"] == "unavailable"


@pytest.mark.parametrize("fault",["url","quote","provenance"])
def test_frozen_snapshot_is_still_validated_before_rendering(authored,fault):
    doc,_,_,path,_=authored
    saved=ai.load_review(doc,path=path)
    if fault == "url":saved["authority_references"][0]["url"]="javascript:alert(1)"
    elif fault == "quote":saved["record_evidence"][0]["quote"]="changed"
    else:saved["method"]="locally-generated rules claiming to be a model"
    assert ai.validate_saved_review(doc,saved)["status"] == "unavailable"


def test_application_snapshot_records_ai_provenance_separately_from_rule_checks(authored,monkeypatch):
    from app import main
    doc,_,_,path,_ = authored
    real=ai.load_review
    monkeypatch.setattr(ai,"load_review",lambda document:real(document,path=path))
    result=main._run_recommendation(doc)
    assert result["ai_review"]["status"] == "available"
    assert result["recommendation_provenance"]["model_called_during_this_request"] is False
    assert result["policy_evaluation_digest"] != result["evaluation_digest"]
    context=main._suggestion_context(doc,result)
    assert context["ai_review"]["rationale"] == result["ai_review"]["rationale"]
