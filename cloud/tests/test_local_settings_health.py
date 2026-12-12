"""Unknown modes and degraded local integrity must fail closed."""
import asyncio
import sqlite3

import httpx
import pytest

from app import db, main
from app.settings import Settings


@pytest.mark.parametrize('mode', ['cloud', 'CLOUD', 'demo', 'DEMO', 'production', 'PRODUCTION'])
def test_documented_modes_keep_their_existing_security_requirements(mode):
    production = mode.lower() == 'production'
    config = Settings(environment=mode, demo_mode=mode.lower() == 'demo',
                      secure_cookies=production,
                      public_origin='https://declassify.example' if production else 'http://127.0.0.1:8000',
                      enable_experimental_guidance=False)
    config.validate()
    assert config.is_production is production


@pytest.mark.parametrize('mode', ['', 'prod', 'development', 'cloud ', ' production', 'produciton', None, 1])
def test_unrecognized_modes_cannot_bypass_production_validation(mode):
    with pytest.raises(ValueError, match='AEGIS_ENV must be'):
        Settings(environment=mode, demo_mode=False, secure_cookies=False).validate()


@pytest.mark.parametrize('secure,origin', [(False, 'https://declassify.example'), (True, 'http://declassify.example')])
def test_production_still_rejects_insecure_settings(secure, origin):
    with pytest.raises(ValueError, match='Production requires'):
        Settings(environment='production', demo_mode=False, secure_cookies=secure,
                 public_origin=origin).validate()


def test_guidance_is_disabled_by_default_and_requires_explicit_operator_opt_in(monkeypatch):
    monkeypatch.delenv('AEGIS_ENABLE_EXPERIMENTAL_GUIDANCE', raising=False)
    assert Settings().enable_experimental_guidance is False
    monkeypatch.setenv('AEGIS_ENABLE_EXPERIMENTAL_GUIDANCE', 'true')
    assert Settings().enable_experimental_guidance is True
    monkeypatch.setenv('AEGIS_ENABLE_EXPERIMENTAL_GUIDANCE', 'false')
    assert Settings().enable_experimental_guidance is False
    with pytest.raises(ValueError, match='enabled or disabled explicitly'):
        Settings(environment='cloud', demo_mode=False, enable_experimental_guidance='false').validate()


def test_unknown_mode_is_rejected_before_bootstrap_touches_storage(monkeypatch):
    monkeypatch.setattr(main,'settings',Settings(environment='produciton',demo_mode=False))
    monkeypatch.setattr(db,'init_database',lambda:pytest.fail('Invalid configuration must not initialize a database'))
    with pytest.raises(ValueError,match='AEGIS_ENV must be'):
        main._bootstrap()


@pytest.fixture
def isolated_health(tmp_path, monkeypatch):
    config = Settings(environment='cloud', demo_mode=False, secure_cookies=False,
                      database_path=tmp_path/'runtime'/'health.db')
    monkeypatch.setattr(db, 'settings', config)
    monkeypatch.setattr(main, 'settings', config)
    db.init_database()
    db.create_admin('health-fixture-admin', 'health-fixture-only-password')
    return config


async def health_response():
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app), base_url='http://testserver') as client:
        return await client.get('/healthz')


def assert_health_payload(response, healthy):
    assert response.status_code == (200 if healthy else 503)
    assert response.json() == {
        'status':'ok' if healthy else 'degraded', 'version':main.__version__,
        'mode':'configured', 'audit_chain_valid':healthy, 'external_ai':False,
    }
    assert response.headers['cache-control'] == 'no-store'


def test_healthy_synthetic_state_passes_the_http_health_predicate(isolated_health):
    assert_health_payload(asyncio.run(health_response()), True)


@pytest.mark.parametrize('corruption', ['hash', 'malformed_details'])
def test_audit_corruption_fails_health_without_repair_or_content_disclosure(isolated_health, corruption):
    with db.connection() as conn:
        if corruption == 'hash':
            conn.execute("UPDATE audit_events SET event_hash=? WHERE sequence=1", ('0'*64,))
        else:
            conn.execute("UPDATE audit_events SET details_json=? WHERE sequence=1", ('PRIVATE-MALFORMED-CONTENT',))
        before = [tuple(row) for row in conn.execute('SELECT * FROM audit_events ORDER BY sequence')]
    response = asyncio.run(health_response())
    assert_health_payload(response, False)
    assert 'PRIVATE-MALFORMED-CONTENT' not in response.text
    assert str(isolated_health.database_path) not in response.text
    assert '0'*64 not in response.text
    with db.connection() as conn:
        assert before == [tuple(row) for row in conn.execute('SELECT * FROM audit_events ORDER BY sequence')]


@pytest.mark.parametrize('error', [sqlite3.OperationalError('PRIVATE-STORAGE-ERROR'), ValueError('PRIVATE-STORAGE-ERROR'), OSError('PRIVATE-STORAGE-ERROR')])
def test_storage_verification_failure_is_unhealthy_without_exception_leak(isolated_health, monkeypatch, error):
    def fail():
        raise error
    monkeypatch.setattr(db, 'verify_audit_chain', fail)
    response = asyncio.run(health_response())
    assert_health_payload(response, False)
    assert 'PRIVATE-STORAGE-ERROR' not in response.text
