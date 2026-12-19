"""Accounts, workspaces, roles, isolation, media access, unpairing and operations."""
import io
import time
from uuid import uuid4

from PIL import Image
from fastapi.testclient import TestClient

from apps.api.app import config, db, main, migrations
from conftest import CSRF, PASSWORD, invite, login, sign_up


def photo():
    buffer = io.BytesIO()
    Image.new('RGB', (80, 60), '#336699').save(buffer, 'PNG')
    return buffer.getvalue()


def upload(client):
    params = {'title_zh': '照片', 'title_en': 'Photo', 'creator': 'Me', 'category': 'photography', 'rights_confirmed': 'true'}
    response = client.post('/api/artworks/upload', params=params, content=photo(), headers={'Content-Type': 'image/png'})
    assert response.status_code == 201, response.text
    return response.json()


def frame(client, sn):
    creds = client.post('/api/devices/register', headers={'X-Bootstrap-Token': main.BOOTSTRAP_TOKEN}, json={'device_sn': sn}).json()
    assert client.post('/api/devices/pair', json={'pair_code': creds['pair_code'], 'device_name': sn}).status_code == 200
    return creds


def playlist(client, artwork_ids=('art_01', 'art_02')):
    response = client.post('/api/saved-playlists', json={'name': 'Mix', 'artwork_ids': list(artwork_ids), 'interval_seconds': 30, 'matte_style': 'none'})
    assert response.status_code == 201, response.text
    return response.json()


# ---------------------------------------------------------------- authentication

def test_first_run_setup_login_logout(anon):
    status = anon.get('/api/auth/status').json()
    assert status['needs_setup'] and not status['authenticated']
    assert anon.get('/api/devices').status_code == 401
    sign_up(anon)
    me = anon.get('/api/auth/me').json()
    assert me['user']['email'] == 'owner@example.com'
    assert me['role'] == 'owner'
    assert anon.post('/api/auth/logout').status_code == 200
    assert anon.get('/api/devices').status_code == 401
    assert anon.post('/api/auth/login', json={'email': 'owner@example.com', 'password': 'wrong password 1'}).status_code == 401
    assert anon.post('/api/auth/login', json={'email': 'nobody@example.com', 'password': PASSWORD}).status_code == 401
    login(anon, 'OWNER@example.com')
    assert anon.get('/api/devices').status_code == 200


def test_unsafe_requests_need_csrf_header(client):
    del client.headers['X-ArtFrame-CSRF']
    assert client.post('/api/saved-playlists', json={'name': 'x', 'artwork_ids': ['art_01']}).status_code == 403
    assert client.post('/api/auth/logout').status_code == 403
    assert client.get('/api/devices').status_code == 200


def test_session_cookie_is_http_only_and_stored_hashed(anon):
    response = anon.post('/api/auth/setup', json={'email': 'a@example.com', 'name': 'A', 'password': PASSWORD, 'workspace_name': 'W'})
    cookie = response.headers['set-cookie']
    assert 'af_session=' in cookie and 'HttpOnly' in cookie and 'samesite=lax' in cookie.lower()
    token = anon.cookies['af_session']
    with main.db() as conn:
        stored = [r['token_hash'] for r in conn.execute('SELECT token_hash FROM sessions')]
    assert token not in stored and len(stored) == 1


def test_weak_passwords_and_duplicate_email_rejected(anon):
    for weak in ('short1', 'alllowercaseletters', '12345678901'):
        response = anon.post('/api/auth/setup', json={'email': 'a@example.com', 'name': 'A', 'password': weak, 'workspace_name': 'W'})
        assert response.status_code == 422
    sign_up(anon, email='a@example.com')
    second = TestClient(main.app)
    second.headers.update(CSRF)
    assert second.post('/api/auth/setup', json={'email': 'A@example.com', 'name': 'B', 'password': PASSWORD, 'workspace_name': 'W2'}).status_code == 409


def test_login_is_rate_limited(client):
    client.post('/api/auth/logout')
    codes = [client.post('/api/auth/login', json={'email': 'owner@example.com', 'password': 'not the password 1'}).status_code for _ in range(11)]
    assert codes[:10] == [401] * 10 and codes[10] == 429
    # Even the right password is refused while the lockout window lasts.
    assert client.post('/api/auth/login', json={'email': 'owner@example.com', 'password': PASSWORD}).status_code == 429


def test_signup_closed_and_setup_token(anon, monkeypatch):
    monkeypatch.setenv('ARTFRAME_SETUP_TOKEN', 'a-long-setup-token-123')
    monkeypatch.setenv('ARTFRAME_OPEN_SIGNUP', '0')
    config.reload()
    body = {'email': 'o@example.com', 'name': 'O', 'password': PASSWORD, 'workspace_name': 'W'}
    assert anon.get('/api/auth/status').json()['setup_token_required']
    assert anon.post('/api/auth/setup', json=body).status_code == 403
    assert anon.post('/api/auth/setup', json={**body, 'setup_token': 'a-long-setup-token-123'}).status_code == 201
    stranger = TestClient(main.app)
    stranger.headers.update(CSRF)
    assert stranger.post('/api/auth/setup', json={**body, 'email': 'x@example.com', 'setup_token': 'a-long-setup-token-123'}).status_code == 403


def test_password_change_signs_out_other_sessions(client):
    laptop = TestClient(main.app)
    login(laptop, 'owner@example.com')
    new = 'another good pass 2'
    assert client.post('/api/auth/password', json={'current_password': 'wrong one 123', 'new_password': new}).status_code == 401
    assert client.post('/api/auth/password', json={'current_password': PASSWORD, 'new_password': new}).status_code == 200
    assert client.get('/api/devices').status_code == 200
    assert laptop.get('/api/devices').status_code == 401


# ---------------------------------------------------------------- isolation

def test_workspaces_cannot_see_or_touch_each_others_data(client, other):
    creds = frame(client, 'ISO-001')
    art = upload(client)
    saved = playlist(client, [art['id'], 'art_01'])
    assert client.post('/api/devices/push', json={'device_id': 'ISO-001', 'artwork_id': art['id']}).status_code == 202

    assert other.get('/api/devices').json() == []
    assert other.get('/api/commands').json() == []
    assert other.get('/api/saved-playlists').json() == []
    assert art['id'] not in {a['id'] for a in other.get('/api/artworks').json()}
    assert {'art_01', 'art_02'} <= {a['id'] for a in other.get('/api/artworks').json()}  # shared demo catalog
    assert other.post('/api/devices/push', json={'device_id': 'ISO-001', 'artwork_id': 'art_01'}).status_code == 404
    assert other.patch('/api/devices/ISO-001', json={'name': 'Mine now'}).status_code == 404
    assert other.post('/api/devices/ISO-001/unpair').status_code == 404
    assert other.patch(f"/api/artworks/{art['id']}", json={'version': 1, 'title_en': 'Stolen'}).status_code == 404
    assert other.delete(f"/api/saved-playlists/{saved['id']}", params={'version': saved['version']}).status_code == 404
    assert other.post('/api/deployments', json={'device_ids': ['ISO-001'], 'playlist_id': saved['id'], 'playlist_version': 1}).status_code == 404
    # Another workspace's private artwork cannot be smuggled into a playlist.
    assert other.post('/api/saved-playlists', json={'name': 'x', 'artwork_ids': [art['id']]}).status_code == 404
    # A pairing code is single-use: the other workspace cannot claim an already-bound frame.
    assert other.post('/api/devices/pair', json={'pair_code': creds['pair_code'], 'device_name': 'x'}).status_code == 404
    assert client.get('/api/devices').json()[0]['name'] == 'ISO-001'


def test_shared_catalog_is_read_only_and_favorites_are_per_workspace(client, other):
    art = next(a for a in client.get('/api/artworks').json() if a['id'] == 'art_01')
    assert not art['editable']
    assert client.patch('/api/artworks/art_01', json={'version': art['version'], 'title_en': 'Mine'}).status_code == 403
    assert client.patch('/api/artworks/art_01', json={'version': art['version'], 'is_favorite': True}).status_code == 200
    assert next(a for a in client.get('/api/artworks').json() if a['id'] == 'art_01')['is_favorite']
    assert not next(a for a in other.get('/api/artworks').json() if a['id'] == 'art_01')['is_favorite']


def test_schedules_are_scoped(client, other):
    frame(client, 'SCH-001')
    saved = playlist(client)
    body = {'name': 'Morning', 'playlist_id': saved['id'], 'device_ids': ['SCH-001'], 'timezone': 'UTC',
            'kind': 'weekly', 'time_of_day': '08:00', 'weekdays': [0, 1, 2, 3, 4]}
    created = client.post('/api/schedules', json=body)
    assert created.status_code == 201
    assert other.get('/api/schedules').json() == []
    assert other.post(f"/api/schedules/{created.json()['id']}/run").status_code == 404
    assert other.post('/api/schedules', json=body).status_code == 404  # playlist not visible
    frame(other, 'SCH-002')
    assert other.post('/api/schedules', json={**body, 'playlist_id': playlist(other)['id']}).status_code == 404  # SCH-001 not visible


def test_wall_groups_are_scoped(client, other):
    frame(client, 'W-001')
    group = {'name': 'Wall', 'rows': 1, 'columns': 1, 'device_ids': ['W-001']}
    response = client.post('/api/screen-groups', json=group)
    assert response.status_code == 201, response.text
    assert other.get('/api/screen-groups').json() == []
    assert other.post('/api/screen-groups', json=group).json()['detail'] == 'bound_device_not_found'
    # A frame that is part of a wall must leave the wall before it can be unpaired.
    assert client.post('/api/devices/W-001/unpair').status_code == 409


# ---------------------------------------------------------------- roles & invitations

def test_roles_limit_what_members_can_do(client):
    frame(client, 'ROLE-001')
    viewer = invite(client, 'viewer@example.com', 'viewer')
    editor = invite(client, 'editor@example.com', 'editor')
    assert viewer.get('/api/devices').status_code == 200
    assert viewer.post('/api/devices/push', json={'device_id': 'ROLE-001', 'artwork_id': 'art_01'}).status_code == 403
    assert viewer.post('/api/saved-playlists', json={'name': 'x', 'artwork_ids': ['art_01']}).status_code == 403
    assert editor.post('/api/devices/push', json={'device_id': 'ROLE-001', 'artwork_id': 'art_01'}).status_code == 202
    assert editor.post('/api/devices/ROLE-001/unpair').status_code == 403
    assert editor.patch('/api/devices/ROLE-001', json={'name': 'x'}).status_code == 403
    assert editor.post('/api/workspace/invitations', json={'email': 'x@example.com', 'role': 'viewer'}).status_code == 403
    assert editor.get('/api/workspace/audit').status_code == 403
    assert client.get('/api/workspace/members').json()['members'][0]['role'] == 'owner'


def test_invitation_is_single_use_and_bound_to_email(client):
    token = client.post('/api/workspace/invitations', json={'email': 'new@example.com', 'role': 'editor'}).json()['token']
    preview = TestClient(main.app).get(f'/api/auth/invitations/{token}').json()
    assert preview['email'] == 'new@example.com' and preview['workspace_name'] == 'Gallery'
    joiner = TestClient(main.app)
    joiner.headers.update(CSRF)
    assert joiner.post('/api/auth/accept-invite', json={'token': token, 'name': 'New', 'password': PASSWORD}).status_code == 200
    again = TestClient(main.app)
    again.headers.update(CSRF)
    assert again.post('/api/auth/accept-invite', json={'token': token, 'name': 'Evil', 'password': PASSWORD}).status_code == 404
    assert joiner.get('/api/auth/me').json()['role'] == 'editor'


def test_existing_account_must_prove_password_to_join(client, other):
    token = client.post('/api/workspace/invitations', json={'email': 'other@example.com', 'role': 'viewer'}).json()['token']
    stranger = TestClient(main.app)
    stranger.headers.update(CSRF)
    assert stranger.post('/api/auth/accept-invite', json={'token': token, 'password': 'guessing pass 1'}).status_code == 401
    assert other.post('/api/auth/accept-invite', json={'token': token}).status_code == 200
    workspaces = other.get('/api/auth/me').json()['workspaces']
    assert len(workspaces) == 2
    assert other.post('/api/auth/switch-workspace', json={'workspace_id': client.workspace_id}).status_code == 200
    assert other.get('/api/auth/me').json()['role'] == 'viewer'
    assert other.post('/api/auth/switch-workspace', json={'workspace_id': 'ws_missing'}).status_code == 404


def test_last_owner_cannot_be_removed_or_demoted(client):
    admin = invite(client, 'admin@example.com', 'admin')
    owner_id = client.get('/api/auth/me').json()['user']['id']
    assert client.patch(f'/api/workspace/members/{owner_id}', json={'role': 'admin'}).status_code == 409
    assert admin.patch(f'/api/workspace/members/{owner_id}', json={'role': 'viewer'}).status_code == 403
    assert admin.delete(f'/api/workspace/members/{owner_id}').status_code in (403, 409)
    admin_id = next(m['id'] for m in client.get('/api/workspace/members').json()['members'] if m['email'] == 'admin@example.com')
    assert client.delete(f'/api/workspace/members/{admin_id}').status_code == 200
    assert admin.get('/api/devices').status_code in (401, 403)


def test_audit_log_records_security_relevant_actions(client):
    frame(client, 'AUD-001')
    client.post('/api/workspace/invitations', json={'email': 'x@example.com', 'role': 'viewer'})
    client.post('/api/devices/AUD-001/unpair')
    actions = [row['action'] for row in client.get('/api/workspace/audit').json()]
    for expected in ('auth.setup', 'device.paired', 'device.unpaired'):
        assert expected in actions, actions
    assert any(a.startswith('invitation') or a.startswith('member.invite') for a in actions), actions


# ---------------------------------------------------------------- media

def test_uploaded_media_is_private_to_workspace_and_its_devices(client, other):
    art = upload(client)
    url = art['image_url']
    assert client.get(url).status_code == 200
    assert other.get(url).status_code == 404
    assert TestClient(main.app).get(url).status_code == 404
    mine = frame(client, 'MEDIA-001')
    theirs = frame(other, 'MEDIA-002')
    assert TestClient(main.app).get(url, headers={'Authorization': 'Bearer ' + mine['device_token'], 'X-ArtFrame-Device': 'MEDIA-001'}).status_code == 200
    assert TestClient(main.app).get(url, headers={'Authorization': 'Bearer ' + theirs['device_token'], 'X-ArtFrame-Device': 'MEDIA-002'}).status_code == 404
    assert TestClient(main.app).get(url, headers={'Authorization': 'Bearer ' + theirs['device_token'], 'X-ArtFrame-Device': 'MEDIA-001'}).status_code == 404


# ---------------------------------------------------------------- unpairing

def test_unpair_clears_queue_schedules_and_tells_the_frame(client):
    creds = frame(client, 'UNP-001')
    saved = playlist(client)
    schedule = client.post('/api/schedules', json={'name': 'S', 'playlist_id': saved['id'], 'device_ids': ['UNP-001'], 'timezone': 'UTC',
                                                   'kind': 'weekly', 'time_of_day': '08:00', 'weekdays': [0]}).json()
    with client.websocket_connect('/ws/device/UNP-001', headers={'Authorization': 'Bearer ' + creds['device_token']}) as ws:
        assert client.post('/api/devices/push', json={'device_id': 'UNP-001', 'artwork_id': 'art_01'}).status_code == 202
        first = ws.receive_json()
        assert first['action'] in ('SHOW_ARTWORK', 'PLAY_PLAYLIST', 'SET_PLAYLIST') or 'command_id' in first
        assert client.post('/api/devices/UNP-001/unpair').status_code == 200
        message = ws.receive_json()
        while message.get('action') != 'UNPAIRED':
            message = ws.receive_json()
    assert client.get('/api/devices').json() == []
    assert [c['status'] for c in client.get('/api/commands').json()] == ['superseded']  # history stays with the old workspace
    after = client.get('/api/schedules').json()[0]
    assert after['id'] == schedule['id'] and after['device_ids'] == [] and not after['enabled']
    # The frame keeps its credentials and can ask for a fresh pairing code, then join any workspace.
    renewed = TestClient(main.app).post('/api/devices/UNP-001/pairing', headers={'Authorization': 'Bearer ' + creds['device_token']}, json={})
    assert renewed.status_code == 200
    assert client.post('/api/devices/pair', json={'pair_code': renewed.json()['pair_code'], 'device_name': 'Back'}).status_code == 200


# ---------------------------------------------------------------- operations & configuration

def test_health_ready_and_metrics(client, monkeypatch):
    assert client.get('/api/health').json()['status'] == 'ok'
    ready = client.get('/api/ready')
    assert ready.status_code == 200, ready.text
    assert client.get('/metrics').status_code == 404  # disabled without a token
    monkeypatch.setenv('ARTFRAME_METRICS_TOKEN', 'metrics-secret-value')
    config.reload()
    assert client.get('/metrics').status_code == 401
    frame(client, 'MET-001')
    body = client.get('/metrics', headers={'Authorization': 'Bearer metrics-secret-value'}).text
    assert 'artframe_devices_bound 1' in body and 'artframe_workspaces 1' in body


def test_ready_reports_stalled_delivery_loop(client, monkeypatch):
    monkeypatch.setitem(main.LAST_TICK, 'at', time.time() - 3600)
    response = client.get('/api/ready')
    assert response.status_code == 503 and not response.json()['checks']['delivery_loop']['ok']


def test_production_refuses_demo_secrets(monkeypatch):
    monkeypatch.setenv('ARTFRAME_ENV', 'production')
    settings = config.Settings()
    problems = ' '.join(settings.problems())
    assert 'ARTFRAME_BOOTSTRAP_TOKEN' in problems and 'ARTFRAME_DATABASE_URL' in problems
    assert not settings.open_signup and not settings.commerce_sandbox and settings.cookie_secure
    monkeypatch.setenv('ARTFRAME_COOKIE_SECURE', '0')
    assert 'ARTFRAME_COOKIE_SECURE' in ' '.join(config.Settings().problems())


def test_commerce_sandbox_can_be_switched_off(client, monkeypatch):
    assert client.get('/api/commerce/dashboard').status_code == 200
    monkeypatch.setenv('ARTFRAME_COMMERCE_SANDBOX', '0')
    config.reload()
    assert client.get('/api/commerce/dashboard').status_code == 404
    assert not client.get('/api/auth/status').json()['features']['commerce_sandbox']
    assert 'art_price_time' not in {a['id'] for a in client.get('/api/artworks').json()}


def test_commerce_wallets_are_per_workspace(client, other):
    order = client.post('/api/commerce/orders', json={'buyer': 'workspace', 'request_key': str(uuid4()), 'kind': 'topup', 'product': 'test_credits_250'}).json()
    assert client.post(f"/api/commerce/orders/{order['id']}/confirm-test", json={'buyer': 'workspace'}).status_code == 200
    assert client.get('/api/commerce/dashboard').json()['balance'] == 250
    assert other.get('/api/commerce/dashboard').json()['balance'] == 0
    assert other.post(f"/api/commerce/orders/{order['id']}/refund-test", json={'buyer': 'workspace'}).status_code == 404
    assert client.get('/api/commerce/dashboard').json()['orders'][0]['buyer'] == 'workspace'


# ---------------------------------------------------------------- migrations

def test_migrations_are_recorded_and_idempotent(client):
    with db.connect() as conn:
        assert migrations.pending(conn) == []
        versions = sorted(migrations.applied(conn))
    main.initialize()
    with db.connect() as conn:
        assert sorted(migrations.applied(conn)) == versions


def test_mvp_database_is_adopted_by_first_workspace(anon, tmp_path, monkeypatch):
    """A database from v0.3 (no accounts) keeps its frames, uploads and playlists after the first sign-up."""
    legacy = tmp_path / 'legacy.db'
    monkeypatch.setattr(main, 'DB_PATH', legacy)
    with db.connect() as conn:  # build a v0.3-shaped database: baseline schema only
        migrations.applied(conn)
        migrations.m001_baseline(conn)
        conn.execute("INSERT INTO schema_migrations(version,name,applied_at) VALUES(1,'baseline',0)")
        conn.execute('''INSERT INTO devices(id,name,model,group_name,token_hash,is_bound,capabilities,created_at)
                        VALUES('OLD-001','Hall','pi','Studio','x',1,'[]',0)''')
        conn.execute('''INSERT INTO devices(id,name,model,group_name,token_hash,is_bound,capabilities,created_at)
                        VALUES('OLD-002','Spare','pi','Studio','y',0,'[]',0)''')
    main.initialize()
    sign_up(anon)
    assert [d['id'] for d in anon.get('/api/devices').json()] == ['OLD-001']
