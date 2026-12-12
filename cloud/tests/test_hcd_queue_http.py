"""Work priority and progress should describe the actual human task."""
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from html.parser import HTMLParser
from types import SimpleNamespace
import asyncio
import json

import httpx
import pytest

from app import db, main
from app.policy import evaluate_document
from app.settings import Settings

PASSWORD = "human-centered-queue-fixture-password"


class Page(HTMLParser):
    def __init__(self, html):
        super().__init__(); self.elements = []; self.text = []; self.feed(html)

    def handle_starttag(self, tag, attrs):
        self.elements.append((tag, dict(attrs)))

    def handle_data(self, text):
        self.text.append(text)

    def csrf(self):
        return next(attrs['value'] for tag, attrs in self.elements
                    if tag == 'input' and attrs.get('name') == 'csrf_token')

    def visible_text(self):
        return ' '.join(' '.join(self.text).split())


@pytest.fixture
def workspace(tmp_path, monkeypatch):
    config = Settings(environment='cloud', demo_mode=False, secure_cookies=False,
                      database_path=tmp_path/'hcd-queue.db')
    monkeypatch.setattr(main, 'settings', config); monkeypatch.setattr(db, 'settings', config)
    db.init_database()
    admin = db.create_admin('hcd-admin', PASSWORD)
    analyst = db.create_regular_user(admin['id'], 'hcd-analyst', PASSWORD)
    admin_token = db.create_session(admin['id'])[0]
    analyst_token = db.create_session(analyst['id'])[0]
    year = datetime.now(UTC).year - 25
    for record_id, title, owner, target in [
        ('HCD-10', 'Zulu title', analyst, '2026-12-18'),
        ('HCD-2', 'Alpha title', analyst, '2026-12-18'),
        ('HCD-HISTORY', 'Recorded recommendation', analyst, '2026-12-17'),
        ('HCD-OPEN', 'Available source', None, '2026-12-16'),
        ('HCD-INVALID-TARGET', 'Verify target', None, 'not-a-valid-target'),
    ]:
        db.insert_document({'id':record_id, 'title':title, 'document_date':f'{year}-01-01',
                            'body':'PRIVATE-SOURCE-'+record_id, 'source_type':'synthetic',
                            'classification':'SECRET', 'permanent_historical_value':True,
                            'review_type':'AUTOMATIC', 'private_metadata':'NEVER-IN-CATALOG',
                            'review_packet':{'target_date':target}})
        db.save_recommendation(record_id, evaluate_document(db.get_document(record_id)).to_dict())
        if owner:
            db.assign_document(record_id, owner['id'], admin['id'], admin_token)
    db.submit_policy_assessment('HCD-HISTORY', analyst['id'], analyst_token, 'human_review',
                               'The synthetic case requires an appropriate authority to resolve its status.',
                               'human_review', [], [])
    db.insert_document({'id':'HCD-ARCHIVE', 'title':'Earlier edition',
                        'document_date':f'{year}-01-01', 'body':'ARCHIVED-SOURCE',
                        'archived_training_edition':True, 'status':'archived_training'})
    with db.connection() as conn:
        # Retained ownership from before the archive migration, not a new assignment.
        conn.execute("UPDATE documents SET assigned_to=? WHERE id='HCD-ARCHIVE'", (analyst['id'],))
    return SimpleNamespace(admin=admin, analyst=analyst, year=year)


@asynccontextmanager
async def browser(role='analyst'):
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app),
                                 base_url='http://testserver') as client:
        login = await client.get('/login')
        response = await client.post('/login', data={'username':'hcd-'+role, 'password':PASSWORD,
                                                     'csrf_token':Page(login.text).csrf()})
        assert response.status_code == 303
        yield client


@pytest.mark.parametrize('role', ['analyst', 'admin'])
def test_visible_work_target_and_priority_keys_match_actual_next_case(workspace, role):
    async def scenario():
        async with browser(role) as client:
            response = await client.get('/')
            page = Page(response.text)
            assert 'Internal work target: 2026-12-18' in page.visible_text()
            assert f'25-year automatic-declassification milestone: {workspace.year+25}-12-31' in page.visible_text()
            rows = [attrs for tag, attrs in page.elements if tag == 'tr' and attrs.get('data-id') in {'HCD-10','HCD-2'}]
            assert [row['data-id'] for row in rows] == ['HCD-10','HCD-2']
            assert all(row['data-deadline'] == '2026-12-18' for row in rows)
            if role == 'analyst':
                start = await client.post('/queue/start', data={'csrf_token':page.csrf()})
                assert start.status_code == 303 and start.headers['location'].startswith('/documents/HCD-10')
    asyncio.run(scenario())


def test_progress_counts_pending_work_separately_from_routed_and_archived_history(workspace):
    async def scenario():
        async with browser() as client:
            pending = Page((await client.get('/')).text).visible_text()
            assert '2 documents in To review' in pending
            assert '2 pending assignments · 2 historical or routed documents' in pending
            assert '2 assigned documents awaiting your recommendation' in pending
            history = Page((await client.get('/?view=history')).text).visible_text()
            assert '2 documents in Document history' in history
            assert 'HCD-ARCHIVE' in history and 'HCD-HISTORY' in history
            case = Page((await client.get('/documents/HCD-10')).text).visible_text()
            assert '2 documents awaiting your recommendation' in case and '2 in Document history' in case
    asyncio.run(scenario())


def test_available_priority_is_visible_without_source_or_private_metadata(workspace):
    async def scenario():
        async with browser() as client:
            response = await client.get('/?view=available')
            assert 'Internal work target: 2026-12-16' in Page(response.text).visible_text()
            assert 'PRIVATE-SOURCE-' not in response.text and 'NEVER-IN-CATALOG' not in response.text
            assert 'not-a-valid-target' not in response.text
            rows = db.list_claimable_documents(workspace.analyst)
            invalid = next(item for item in rows if item['id']=='HCD-INVALID-TARGET')
            assert invalid['processing_target'] is None
            assert 'PRIVATE-SOURCE-' not in json.dumps(rows)
    asyncio.run(scenario())
