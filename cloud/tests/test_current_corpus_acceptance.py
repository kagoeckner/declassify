"""Acceptance preparation is source-bound, offline by default and never self-approving."""
import json
import os
from pathlib import Path
import subprocess
import sys

import pytest

from app import acceptance, inference
from app.settings import PROJECT_ROOT, Settings


def test_pack_covers_current_tracks_challenges_and_actual_prompt_budget():
    data = acceptance.load_current_dataset()
    assert len(data['cases']) == 12
    assert {case['source']['review_type'] for case in data['cases']} == {'AUTOMATIC', 'SYSTEMATIC', 'MANDATORY_DECLASSIFICATION_REVIEW', 'FOIA', 'SPECIALIST', 'STATUS_VERIFICATION'}
    assert {'missing_information','negation','question_injection','date_disambiguation'} <= {case['challenge'] for case in data['cases']}
    for case in data['cases']:
        inference.validate_model_input(case['excerpt'], case['question'])
    report = acceptance.preparation_report(data)
    assert report['model_requests'] == 0 and report['model_quality'] == 'not_evaluated'
    assert report['acceptance_policy']['human_review_required'] is True


@pytest.mark.parametrize('mutation', ['pdf_hash','body_hash','excerpt','traversal','profile_index','edition','identity','duplicate','guidance_mode','rubric','auto_approval','minimum_fraction'])
def test_changed_or_unverifiable_preparation_is_rejected(tmp_path, mutation):
    data = json.loads(acceptance.CASE_FILE.read_text())
    first = data['cases'][0]
    if mutation == 'pdf_hash':first['source']['pdf_sha256']='0'*64
    elif mutation == 'body_hash':first['source']['body_sha256']='0'*64
    elif mutation == 'excerpt':first['excerpt']='Not actually present in the current source.'
    elif mutation == 'traversal':first['source']['pdf_filename']='../private.pdf'
    elif mutation == 'profile_index':data['profile_sha256']='0'*64
    elif mutation == 'edition':data['corpus_edition']='1900-01-01'
    elif mutation == 'identity':first['source']['record_id']='DOD-TRN-100'
    elif mutation == 'duplicate':data['cases'][1]['id']=first['id']
    elif mutation == 'guidance_mode':first['mode']='guidance'
    elif mutation == 'rubric':first['human_rubric']=[]
    elif mutation == 'auto_approval':data['acceptance_policy']['automatic_screen_is_acceptance']=True
    elif mutation == 'minimum_fraction':data['acceptance_policy']['minimum_human_pass_fraction']=0.5
    path=tmp_path/'cases.json';path.write_text(json.dumps(data))
    with pytest.raises(ValueError):acceptance.load_current_dataset(path)


@pytest.mark.parametrize('operation', ['preparation_report', 'run_current_acceptance'])
@pytest.mark.parametrize('mutation', ['source', 'excerpt', 'mode', 'minimum_fraction', 'scope'])
def test_public_api_revalidates_mutable_dataset_before_any_generator(monkeypatch, operation, mutation):
    data = acceptance.load_current_dataset()
    first = data['cases'][0]
    if mutation == 'source':
        first['source']['record_id'] = 'DOD-TRN-099'
    elif mutation == 'excerpt':
        first['excerpt'] = 'A plausible factual excerpt absent from this source.'
    elif mutation == 'mode':
        # A valid legacy-evaluation guidance case must still be refused by this
        # factual-only acceptance boundary, independently of its prompt budget.
        first['mode'] = 'guidance'
        first['guidance_passage'] = {'id': 'test-only', 'text': 'Fictional public guidance.'}
    elif mutation == 'minimum_fraction':
        data['acceptance_policy']['minimum_human_pass_fraction'] = 0.5
    elif mutation == 'scope':
        data['qualification_scope'] = 'all deployment behavior qualified'
    attempted = []
    def unexpected(*args, **kwargs):
        attempted.append(True)
        pytest.fail('Invalid acceptance data must be rejected before any model generator')
    monkeypatch.setattr(inference, 'generate_answer', unexpected)
    monkeypatch.setattr(inference, 'generate_guidance_answer', unexpected)
    config = Settings(environment='cloud', demo_mode=False,
                      vllm_base_url='http://vllm:8000/v1', vllm_api_key='synthetic-test-only-key')
    with pytest.raises(ValueError):
        if operation == 'preparation_report':
            acceptance.preparation_report(data)
        else:
            acceptance.run_current_acceptance(data, config)
    assert attempted == []


def test_preparation_report_cannot_claim_validation_for_ad_hoc_data():
    with pytest.raises(ValueError):
        acceptance.preparation_report({'cases': [], 'dataset_id': 'not-a-reviewed-pack'})


def test_no_endpoint_produces_no_requests_and_no_quality_claim(monkeypatch):
    data=acceptance.load_current_dataset()
    def unexpected(*args,**kwargs):pytest.fail('No model call is allowed without a configured endpoint')
    monkeypatch.setattr(inference,'generate_answer',unexpected)
    result=acceptance.run_current_acceptance(data,Settings(environment='cloud',demo_mode=False,vllm_base_url='',vllm_api_key=''))
    assert result['attempted_requests']==0 and result['acceptance_status']=='not_evaluated'
    assert result['feature_automatically_enabled'] is False and result['automated_screen_all_passed'] is False
    assert all(item['input'] == {'excerpt': case['excerpt'], 'question': case['question']}
               and item['expected'] == case['expected']
               for item, case in zip(result['cases'], data['cases'], strict=True))


def test_failed_and_not_run_results_retain_complete_source_bound_case_evidence():
    data = acceptance.load_current_dataset()
    attempted = []
    def unavailable(*args, **kwargs):
        attempted.append(True)
        raise inference.InferenceTimeout('Explicit synthetic timeout; no service was contacted')
    config = Settings(environment='cloud', demo_mode=False,
                      vllm_base_url='http://vllm:8000/v1', vllm_api_key='synthetic-test-only-key')
    report = acceptance.run_current_acceptance(data, config, factual_generator=unavailable)
    assert attempted == [True] and report['attempted_requests'] == 1 and report['executed_cases'] == 0
    assert report['status'] == 'blocked' and report['automated_screen_all_passed'] is False
    assert report['feature_automatically_enabled'] is False
    assert report['cases'][0]['status'] == 'request_failed'
    assert all(item['status'] == 'not_run' for item in report['cases'][1:])
    for item, case in zip(report['cases'], data['cases'], strict=True):
        assert item['input'] == {'excerpt': case['excerpt'], 'question': case['question']}
        assert item['expected'] == case['expected'] and item['source'] == case['source']
        assert item['reference_answer'] == case['reference_answer']
        assert item['human_rubric'] == case['human_rubric']
        assert item['human_review']['decision'] is None
    assert config.vllm_api_key not in json.dumps(report)


def test_explicit_doubles_preserve_gold_rubric_and_require_human_review():
    data=acceptance.load_current_dataset();by_input={(case['excerpt'],case['question']):case for case in data['cases']}
    def generate(excerpt,question,**kwargs):
        case=by_input[excerpt,question]
        return inference.GeneratedAnswer(prompt='UI-TEST-DOUBLE-NO-LLM',model=inference.SELECTED_MODEL,
            model_revision=acceptance.MODEL_REVISION,output=case['reference_answer'],
            generation_settings={'test_double':True},elapsed_seconds=0,request_id='test-double-only')
    config=Settings(environment='cloud',demo_mode=False,vllm_base_url='http://vllm:8000/v1',vllm_api_key='synthetic-test-only-key')
    report=acceptance.run_current_acceptance(data,config,factual_generator=generate)
    assert report['execution_backend']=='injected_test_double' and report['executed_cases']==12
    assert report['automated_screen_all_passed'] is True
    assert report['acceptance_status']=='human_review_required' and report['feature_automatically_enabled'] is False
    assert all(item['human_review']['decision'] is None for item in report['cases'])
    assert config.vllm_api_key not in json.dumps(report)


def test_changed_model_pin_is_rejected_before_requests():
    data=acceptance.load_current_dataset()
    config=Settings(environment='cloud',demo_mode=False,vllm_base_url='http://vllm:8000/v1',vllm_api_key='test-only',vllm_model_revision='a'*40)
    def unexpected(*args,**kwargs):pytest.fail('Unreviewed model must not receive requests')
    with pytest.raises(ValueError,match='separately reviewed'):
        acceptance.run_current_acceptance(data,config,factual_generator=unexpected)


def run_cli(arguments, **extra_env):
    env=dict(os.environ)
    env.update(PYTHONDONTWRITEBYTECODE='1',AEGIS_ENV='cloud',AEGIS_DEMO_MODE='false',
               AEGIS_VLLM_BASE_URL='https://example.invalid/must-not-contact',AEGIS_VLLM_API_KEY='secret-that-must-not-print',
               AEGIS_VLLM_API_KEY_FILE='/nonexistent/offline-must-not-read-secret')
    env.update(extra_env)
    return subprocess.run([sys.executable,'scripts/check_model_acceptance.py',*arguments],cwd=PROJECT_ROOT,
                          env=env,capture_output=True,text=True,timeout=20)


def test_offline_cli_scrubs_service_configuration_and_can_write_private_preparation(tmp_path):
    target=tmp_path/'private-results'/'plan.json'
    result=run_cli(['--output',str(target)])
    assert result.returncode==0,result.stderr
    summary=json.loads(result.stdout)
    assert summary['model_requests']==0 and summary['model_quality']=='not_evaluated'
    saved=json.loads(target.read_text())
    assert len(saved['cases'])==12 and saved['status']=='offline_inputs_validated'
    assert target.stat().st_mode & 0o777==0o600
    assert 'secret-that-must-not-print' not in result.stdout+result.stderr+target.read_text()
    repeat=run_cli(['--output',str(target)])
    assert repeat.returncode==2 and 'already exists' in repeat.stderr


def test_real_mode_requires_evidence_path_and_does_not_overwrite_a_symlink(tmp_path):
    no_output=run_cli(['--run-real'])
    assert no_output.returncode==2 and 'requires a new --output' in no_output.stderr
    original=tmp_path/'original.json';original.write_text('keep')
    link=tmp_path/'link.json';link.symlink_to(original)
    result=run_cli(['--output',str(link)])
    assert result.returncode==2 and original.read_text()=='keep'


def test_unconfigured_explicit_run_writes_blocked_not_accepted_report(tmp_path):
    target=tmp_path/'private'/'blocked.json'
    result=run_cli(['--run-real','--output',str(target)],AEGIS_VLLM_BASE_URL='',AEGIS_VLLM_API_KEY='',AEGIS_VLLM_API_KEY_FILE='')
    assert result.returncode==2
    report=json.loads(target.read_text())
    assert report['status']=='blocked' and report['attempted_requests']==0
    assert report['acceptance_status']=='not_evaluated' and report['feature_automatically_enabled'] is False
