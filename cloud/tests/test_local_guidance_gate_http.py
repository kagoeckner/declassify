"""Experimental comparison gating preserves factual work and historical notes."""
import asyncio
from contextlib import asynccontextmanager
from dataclasses import replace
from datetime import UTC, datetime
from html.parser import HTMLParser
from types import SimpleNamespace

import httpx
import pytest

from app import db, guidance, inference, main
from app.settings import Settings

PASSWORD = 'guidance-gate-local-tests-only'
EXCERPT = 'The fictional office asked Jordan to prepare an agenda.'
QUESTION = 'What was Jordan asked to prepare?'
MARKER = 'EXPLICIT-NO-MODEL-GUIDANCE-GATE-FIXTURE'


class Page(HTMLParser):
    def __init__(self, html):
        super().__init__(); self.elements=[]; self.feed(html)

    def handle_starttag(self, tag, attrs):
        self.elements.append((tag,dict(attrs)))

    def csrf(self):
        return next(attrs['value'] for tag,attrs in self.elements if tag=='input' and attrs.get('name')=='csrf_token')

    def element(self, element_id):
        return next(attrs for _,attrs in self.elements if attrs.get('id')==element_id)


@pytest.fixture
def workspace(tmp_path, monkeypatch):
    config = Settings(environment='cloud', demo_mode=False, secure_cookies=False,
                      database_path=tmp_path/'runtime'/'guidance-gate.db',
                      vllm_base_url='http://127.0.0.1:8001/v1', vllm_api_key='never-a-real-service-key',
                      enable_experimental_guidance=False)
    monkeypatch.setattr(main,'settings',config);monkeypatch.setattr(db,'settings',config)
    db.init_database();admin=db.create_admin('gate-admin',PASSWORD)
    owner=db.create_regular_user(admin['id'],'gate-owner',PASSWORD)
    db.create_regular_user(admin['id'],'gate-other',PASSWORD)
    admin_token=db.create_session(admin['id'])[0]
    db.insert_document({'id':'GATE-SOURCE','title':'Synthetic guidance gate source','body':EXCERPT,
                        'document_date':f'{datetime.now(UTC).year-25}-01-01',
                        'classification':'SECRET','permanent_historical_value':True,
                        'source_type':'synthetic','synthetic':True})
    db.assign_document('GATE-SOURCE',owner['id'],admin['id'],admin_token)
    token=db.create_session(owner['id'])[0]
    def seed():
        return db.record_generated_answer(token,document_id='GATE-SOURCE',excerpt=EXCERPT,
            question=QUESTION,prompt=MARKER,model=MARKER,model_revision=MARKER,output=MARKER,
            generation_settings={'mode':'guidance','test_double':True,'guidance':guidance.get_guidance_passage('syn-redaction')},
            elapsed_seconds=0,request_id=MARKER)
    return SimpleNamespace(config=config,admin=admin,owner=owner,token=token,seed=seed)


@asynccontextmanager
async def browser(username='gate-owner'):
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app),base_url='http://testserver') as client:
        page=await client.get('/login')
        result=await client.post('/login',data={'username':username,'password':PASSWORD,'csrf_token':Page(page.text).csrf()})
        assert result.status_code==303
        yield client


def test_default_page_offers_factual_questions_and_explicitly_disables_comparison(workspace):
    async def scenario():
        async with browser() as client:
            response=await client.get('/documents/GATE-SOURCE/ask')
            page=Page(response.text)
            assert response.status_code==200
            assert page.element('ask-form')['data-experimental-guidance-enabled']=='false'
            option=next(attrs for tag,attrs in page.elements if tag=='option' and attrs.get('value')=='guidance')
            assert 'disabled' in option and 'selected' not in option
            assert 'New guidance comparisons are currently disabled' in response.text
            assert 'never-a-real-service-key' not in response.text
    asyncio.run(scenario())


def test_forged_disabled_comparison_preserves_entries_without_attempt_output_or_audit(workspace, monkeypatch):
    def unexpected(*args,**kwargs):
        pytest.fail('A disabled comparison must not reach any model or journal')
    monkeypatch.setattr(inference,'generate_guidance_answer',unexpected)
    monkeypatch.setattr(inference,'generate_answer',unexpected)
    monkeypatch.setattr(db,'begin_generation_attempt',unexpected)
    async def scenario():
        async with browser() as client:
            page=await client.get('/documents/GATE-SOURCE/ask')
            before=db.verify_audit_chain()
            response=await client.post('/documents/GATE-SOURCE/ask',data={'csrf_token':Page(page.text).csrf(),
                'excerpt':EXCERPT,'question':QUESTION,'mode':'guidance','guidance_id':'syn-redaction','view':'pending','q':'agenda'})
            assert response.status_code==400
            parsed=Page(response.text)
            assert EXCERPT in response.text and QUESTION in response.text
            assert 'Choose Find a fact in the document' in response.text
            assert 'disabled' in parsed.element('ask-generate')
            option=next(attrs for tag,attrs in parsed.elements if tag=='option' and attrs.get('value')=='guidance')
            assert 'selected' in option  # Never silently switch a rejected comparison into a factual request.
            assert db.verify_audit_chain()==before
            assert db.list_generation_attempts(client.cookies.get('aegis_session'))==[]
            assert db.list_draft_answers(client.cookies.get('aegis_session'))==[]
    asyncio.run(scenario())


def test_factual_generation_still_works_with_comparison_disabled(workspace, monkeypatch):
    def fake(excerpt,question,*,config):
        assert config.enable_experimental_guidance is False
        return SimpleNamespace(prompt=db.canonical_json(inference.validate_model_input(excerpt,question)),
            model=config.vllm_model,model_revision=config.vllm_model_revision,output=MARKER,
            generation_settings={'test_double':True},elapsed_seconds=0,request_id=MARKER)
    monkeypatch.setattr(inference,'generate_answer',fake)
    async def scenario():
        async with browser() as client:
            page=await client.get('/documents/GATE-SOURCE/ask')
            response=await client.post('/documents/GATE-SOURCE/ask',data={'csrf_token':Page(page.text).csrf(),
                'excerpt':EXCERPT,'question':QUESTION,'mode':'factual'})
            assert response.status_code==303
            assert MARKER in (await client.get(response.headers['location'])).text
            assert db.get_latest_decision('GATE-SOURCE') is None
    asyncio.run(scenario())


def test_historical_guidance_note_remains_readable_savable_and_explicit_on_revision(workspace):
    historical=workspace.seed()
    async def scenario():
        async with browser() as client, browser('gate-other') as other:
            url=f"/answers/{historical['id']}"
            detail=await client.get(url)
            assert detail.status_code==200 and MARKER in detail.text
            assert (await client.post(url+'/save',data={'csrf_token':Page(detail.text).csrf()})).status_code==303
            assert (await other.get(url)).status_code==404
            revision=await client.get('/documents/GATE-SOURCE/ask',params={'from_answer':historical['id'],'view':'pending','q':'agenda'})
            page=Page(revision.text)
            assert revision.status_code==200 and EXCERPT in revision.text and QUESTION in revision.text
            assert 'This saved question used the experimental comparison mode' in revision.text
            assert 'disabled' in page.element('ask-generate')
            assert '/documents/GATE-SOURCE/ask?q=agenda&amp;view=pending' in revision.text
            assert 'Open a new factual question form' in revision.text
            original=db.get_owned_answer(workspace.token,historical['id'])
            assert original['generation_settings']['mode']=='guidance' and original['output']==MARKER
    asyncio.run(scenario())


def test_operator_opt_in_exposes_comparison_and_retains_experimental_warning(workspace, monkeypatch):
    config=replace(workspace.config,enable_experimental_guidance=True)
    monkeypatch.setattr(main,'settings',config);monkeypatch.setattr(db,'settings',config)
    async def scenario():
        async with browser() as client:
            response=await client.get('/documents/GATE-SOURCE/ask')
            page=Page(response.text)
            option=next(attrs for tag,attrs in page.elements if tag=='option' and attrs.get('value')=='guidance')
            assert 'disabled' not in option
            assert page.element('ask-form')['data-experimental-guidance-enabled']=='true'
            assert 'latest trial returned no usable guidance answers' in response.text
    asyncio.run(scenario())
