"""The corrected document terminology preserves sources, routes and access boundaries."""
import asyncio

import pytest

from app import db, inference
from test_hcd_queue_http import Page, browser, workspace


@pytest.mark.parametrize('role', ['analyst', 'admin'])
def test_queue_uses_document_labels_without_renaming_navigation_contract(workspace, role):
    async def scenario():
        async with browser(role) as client:
            response = await client.get('/')
            assert response.status_code == 200
            page = Page(response.text)
            text = page.visible_text()
            assert 'Document review workspace' in text
            assert 'matching documents' in text and 'Source date' in text
            assert 'Total cases' not in text and 'Search cases' not in text
            if role == 'analyst':
                assert 'Review documents and explain your recommendation' in text
            else:
                assert 'Total documents' in text
            assert any(tag=='button' and attrs.get('data-sort')=='record' for tag,attrs in page.elements)
            assert any(tag=='a' and attrs.get('href','').startswith('/documents/HCD-10') for tag,attrs in page.elements)
    asyncio.run(scenario())


@pytest.mark.parametrize('role', ['analyst', 'admin'])
def test_document_review_labels_keep_existing_panel_and_submission_contracts(workspace, role):
    async def scenario():
        async with browser(role) as client:
            source = db.get_document('HCD-10')
            response = await client.get('/documents/HCD-10')
            assert response.status_code == 200
            page = Page(response.text)
            text = page.visible_text()
            assert 'Document HCD-10' in text
            if role == 'analyst':
                assert any(tag == 'button' and attrs.get('id') == 'review-ask-link'
                           and attrs.get('aria-label') == 'Open chat'
                           and attrs.get('aria-controls') == 'document-chat-panel'
                           for tag, attrs in page.elements)
                assert any(tag == 'aside' and attrs.get('id') == 'document-chat-panel'
                           and attrs.get('data-scope') == 'document'
                           and attrs.get('data-document-id') == 'HCD-10'
                           and 'aria-modal' not in attrs for tag, attrs in page.elements)
            else:
                assert not any(attrs.get('id') in {'review-ask-link', 'document-chat-panel'}
                               for _, attrs in page.elements)
                assert not any(tag == 'script' and '/chat.js' in attrs.get('src', '')
                               for tag, attrs in page.elements)
            assert 'Document text' in text and 'Case text' not in text
            if role == 'admin':
                assert 'Document assignment' in text and 'Download document package (JSON)' in text
            assert source['body'] in response.text
            assert any(tag == 'div' and attrs.get('id') == 'case-workspace' for tag, attrs in page.elements)
            assert any(tag == 'aside' and attrs.get('id') == 'suggestions-panel'
                       and 'aria-modal' not in attrs for tag, attrs in page.elements)
            assert any(tag == 'form' and attrs.get('action') == '/documents/HCD-10/assessment'
                       for tag, attrs in page.elements)
            assert db.get_document('HCD-10') == source
    asyncio.run(scenario())


def test_preview_document_text_and_claim_controls_preserve_source_and_ownership(workspace):
    async def scenario():
        async with browser() as client:
            before = db.get_document('HCD-OPEN')
            response = await client.get('/documents/HCD-OPEN/preview')
            assert response.status_code == 200
            page = Page(response.text)
            assert 'Read document text' in page.visible_text() and 'Source date' in page.visible_text()
            assert before['body'] in response.text
            assert any(tag=='form' and attrs.get('action')=='/documents/HCD-OPEN/claim' for tag,attrs in page.elements)
            assert db.get_document('HCD-OPEN') == before
            assert db.can_access_document(before,workspace.analyst) is False
    asyncio.run(scenario())


def test_factual_question_labels_preserve_exact_source_and_existing_post_path(workspace):
    async def scenario():
        async with browser() as client:
            before = db.get_document('HCD-10')
            response = await client.get('/documents/HCD-10/ask')
            assert response.status_code == 200
            page = Page(response.text)
            text = page.visible_text()
            assert 'Back to document' in text and 'Find a fact in the document' in text
            assert 'Document source' in text and 'Return to the document' in text
            assert before['body'] in response.text
            assert any(tag=='form' and attrs.get('action')=='/documents/HCD-10/ask' for tag,attrs in page.elements)
            assert db.get_document('HCD-10') == before
    asyncio.run(scenario())


def test_saved_answer_document_labels_keep_owner_scoped_source_and_identifier(workspace):
    token = db.create_session(workspace.analyst['id'])[0]
    source = db.get_document('HCD-10')
    answer = db.record_generated_answer(token,document_id='HCD-10',excerpt=source['body'],
        question='Which source is this?',prompt='EXPLICIT-UI-STORAGE-FIXTURE-NO-LLM',
        model=inference.SELECTED_MODEL,model_revision='7ae557604adf67be50417f59c2c2f167def9a775',
        output='EXPLICIT-UI-STORAGE-FIXTURE-NO-LLM: a synthetic source.',
        generation_settings={'test_double':True},elapsed_seconds=0,request_id='terminology-test-only')
    db.save_answer(token,answer['id'])
    async def scenario():
        async with browser() as client:
            listing = await client.get('/answers')
            assert listing.status_code == 200 and '<th>Document</th>' in listing.text
            response = await client.get(f"/answers/{answer['id']}")
            assert response.status_code == 200
            page = Page(response.text)
            text = page.visible_text()
            assert 'Document HCD-10' in text and 'Return to document' in text and 'Open document source' in text
            assert source['body'] in response.text
            assert any(tag=='a' and attrs.get('href','').startswith('/documents/HCD-10') for tag,attrs in page.elements)
            assert db.get_owned_answer(token,answer['id'])['document_id']=='HCD-10'
            assert db.get_document('HCD-10') == source
        async with browser('admin') as client:
            assert (await client.get(f"/answers/{answer['id']}")).status_code == 404
    asyncio.run(scenario())


def test_audit_document_labels_preserve_stored_case_event_codes(workspace):
    labels = {'CASE_CLAIMED': 'Document claimed', 'CASE_PREVIEWED': 'Document previewed',
              'CASE_ACCESS_DENIED': 'Document access denied'}
    for code in labels:
        db.append_audit(actor=workspace.admin['username'], event_type=code,
                        object_type='document', object_id='HCD-10', details={'fixture': 'terminology-only'})
    async def scenario():
        async with browser('admin') as client:
            response = await client.get('/audit')
            assert response.status_code == 200
            text = Page(response.text).visible_text()
            for code, label in labels.items():
                assert label in text and code in text
                assert any(item['event_type'] == code for item in db.list_audit_events(object_id='HCD-10'))
    asyncio.run(scenario())
