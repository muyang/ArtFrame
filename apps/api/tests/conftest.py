"""Shared fixtures: an isolated database per test and a signed-in owner.

Set ARTFRAME_TEST_DATABASE_URL=postgresql://... to run the suite on PostgreSQL
(the schema is dropped and recreated for every test). Otherwise each test gets
its own SQLite file.
"""
import os

os.environ.setdefault('ARTFRAME_PBKDF2_ITERATIONS', '1000')  # keep tests fast; production uses 600k
for name in ('ARTFRAME_ENV', 'ARTFRAME_SETUP_TOKEN', 'ARTFRAME_OPEN_SIGNUP', 'ARTFRAME_COMMERCE_SANDBOX',
             'ARTFRAME_COOKIE_SECURE', 'ARTFRAME_METRICS_TOKEN', 'ARTFRAME_DATABASE_URL',
             'ARTFRAME_WEB_ORIGINS', 'ARTFRAME_ARTIST_SIGNUP', 'ARTFRAME_CONSOLE_ORIGINS'):
    os.environ.pop(name, None)

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from apps.api.app import auth, config, db, main  # noqa: E402

TEST_DATABASE_URL = os.getenv('ARTFRAME_TEST_DATABASE_URL', '')
PASSWORD = 'correct horse battery 9'
CSRF = {'X-ArtFrame-CSRF': '1'}


def reset_postgres():
    import psycopg
    with psycopg.connect(TEST_DATABASE_URL, autocommit=True) as conn:
        conn.execute('DROP SCHEMA IF EXISTS public CASCADE')
        conn.execute('CREATE SCHEMA public')


@pytest.fixture
def app_env(tmp_path, monkeypatch):
    monkeypatch.setattr(main, 'DB_PATH', tmp_path / 'test.db')
    monkeypatch.setattr(main, 'MEDIA_DIR', tmp_path / 'media')
    config.reload()
    if TEST_DATABASE_URL:
        reset_postgres()
        db.set_url(TEST_DATABASE_URL)
    auth.limiter.events.clear()
    main.CONNECTED.clear()
    yield tmp_path
    main.CONNECTED.clear()
    auth.limiter.events.clear()
    db.set_url('')
    config.reload()


def sign_up(client, email='owner@example.com', workspace='Gallery', name='Owner'):
    client.headers.update(CSRF)
    response = client.post('/api/auth/setup', json={'email': email, 'name': name, 'password': PASSWORD, 'workspace_name': workspace})
    assert response.status_code == 201, response.text
    return response.json()['workspace_id']


def login(client, email):
    client.headers.update(CSRF)
    response = client.post('/api/auth/login', json={'email': email, 'password': PASSWORD})
    assert response.status_code == 200, response.text


@pytest.fixture
def anon(app_env):
    """Running app, nobody signed in (CSRF header still sent)."""
    with TestClient(main.app) as client:
        client.headers.update(CSRF)
        yield client


@pytest.fixture
def client(anon):
    """Owner of the first workspace, which also adopts any legacy data."""
    anon.workspace_id = sign_up(anon)
    return anon


@pytest.fixture
def other(client):
    """Owner of a second, unrelated workspace (open signup is on in development)."""
    second = TestClient(main.app)
    second.workspace_id = sign_up(second, email='other@example.com', workspace='Other gallery', name='Other')
    return second


def invite(owner, email, role):
    """Invite `email` with `role` into owner's workspace; returns a signed-in client for them."""
    token = owner.post('/api/workspace/invitations', json={'email': email, 'role': role}).json()['token']
    member = TestClient(main.app)
    member.headers.update(CSRF)
    response = member.post('/api/auth/accept-invite', json={'token': token, 'name': role.title(), 'password': PASSWORD})
    assert response.status_code in (200, 201), response.text
    return member
