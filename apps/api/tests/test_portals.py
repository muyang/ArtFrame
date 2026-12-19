"""API v1, the four portals (owner, artist, admin, ops), the reviewed catalog and CORS."""
import io

from PIL import Image
from fastapi.testclient import TestClient

from apps.api.app import main
from conftest import CSRF, PASSWORD, invite

V1 = '/api/v1'


def photo(color='#aa5533'):
    buffer = io.BytesIO()
    Image.new('RGB', (90, 60), color).save(buffer, 'PNG')
    return buffer.getvalue()


def sign_agreement(c, name='Lin Painter'):
    """Sign the current artist agreement (needed before works can be submitted for review)."""
    version = c.get(f'{V1}/artist/agreement').json()['agreement']['version']
    r = c.post(f'{V1}/artist/agreement/sign', json={'version': version, 'legal_name': name, 'accept': True})
    assert r.status_code == 201, r.text
    return r.json()


def artist_client(email='painter@example.com', display='Lin Painter', signed=True):
    c = TestClient(main.app)
    c.headers.update(CSRF)
    r = c.post(f'{V1}/artist/signup', json={'email': email, 'name': 'Lin', 'password': PASSWORD, 'display_name': display})
    assert r.status_code == 201, r.text
    if signed:
        sign_agreement(c, display if len(display) > 1 else 'Artist ' + display)
    return c


def upload_work(c, title='Dawn'):
    params = {'title_zh': '黎明', 'title_en': title, 'category': 'illustration', 'rights_confirmed': 'true', 'description': 'Oil'}
    r = c.post(f'{V1}/artist/works/upload', params=params, content=photo(), headers={'Content-Type': 'image/png'})
    assert r.status_code == 201, r.text
    return r.json()


def frame(owner, sn):
    creds = owner.post(f'{V1}/devices/register', headers={'X-Bootstrap-Token': main.BOOTSTRAP_TOKEN}, json={'device_sn': sn}).json()
    assert owner.post(f'{V1}/devices/pair', json={'pair_code': creds['pair_code'], 'device_name': sn}).status_code == 200
    return creds


# ---------------------------------------------------------------- v1 & legacy alias

def test_v1_is_canonical_and_legacy_alias_is_hidden(client):
    assert client.get(f'{V1}/health').json()['status'] == 'ok'
    assert client.get('/api/health').json()['status'] == 'ok'
    paths = client.get('/openapi.json').json()['paths']
    assert f'{V1}/devices' in paths and f'{V1}/artist/works' in paths and f'{V1}/admin/reviews' in paths and f'{V1}/ops/overview' in paths
    assert not any(p.startswith('/api/') and not p.startswith(V1) for p in paths)
    # New surfaces are v1-only.
    assert client.get('/api/admin/overview').status_code == 404
    assert client.get(f'{V1}/admin/overview').status_code == 200


def test_cors_allows_only_configured_console_origin(anon):
    ok = anon.options(f'{V1}/auth/me', headers={'Origin': 'http://127.0.0.1:3000', 'Access-Control-Request-Method': 'POST',
                                                'Access-Control-Request-Headers': 'x-artframe-csrf,content-type'})
    assert ok.status_code == 200
    assert ok.headers['access-control-allow-origin'] == 'http://127.0.0.1:3000'
    assert ok.headers['access-control-allow-credentials'] == 'true'
    bad = anon.options(f'{V1}/auth/me', headers={'Origin': 'https://evil.example', 'Access-Control-Request-Method': 'POST',
                                                 'Access-Control-Request-Headers': 'x-artframe-csrf'})
    assert 'access-control-allow-origin' not in bad.headers
    simple = anon.get(f'{V1}/auth/status', headers={'Origin': 'https://evil.example'})
    assert 'access-control-allow-origin' not in simple.headers


def test_production_requires_https_web_origins(monkeypatch):
    from apps.api.app import config
    monkeypatch.setenv('ARTFRAME_ENV', 'production')
    assert 'ARTFRAME_WEB_ORIGINS' in ' '.join(config.Settings().problems())
    monkeypatch.setenv('ARTFRAME_WEB_ORIGINS', 'http://app.example.com')
    assert 'https://' in ' '.join(config.Settings().problems())
    monkeypatch.setenv('ARTFRAME_WEB_ORIGINS', 'https://app.example.com')
    assert 'ARTFRAME_WEB_ORIGINS' not in ' '.join(config.Settings().problems())
    assert not config.Settings().artist_signup


# ---------------------------------------------------------------- portals in /auth/me

def test_first_account_gets_all_portals_and_staff_roles(client):
    me = client.get(f'{V1}/auth/me').json()
    assert me['portals'] == ['owner', 'admin', 'ops']
    assert me['staff_roles'] == ['admin', 'ops']
    assert me['workspace']['experience'] == 'simple' and me['workspace']['ui_mode'] == 'auto'


def test_later_accounts_are_not_staff(client, other):
    me = other.get(f'{V1}/auth/me').json()
    assert me['portals'] == ['owner'] and me['staff_roles'] == []
    for path in ('/admin/overview', '/admin/reviews', '/admin/users', '/ops/overview', '/ops/devices'):
        assert other.get(V1 + path).status_code == 403, path


def test_owner_experience_grows_and_can_be_chosen(client):
    for n in range(4):
        frame(client, f'AF-UX-{n}')
    assert client.get(f'{V1}/auth/me').json()['workspace']['experience'] == 'full'
    assert client.put(f'{V1}/workspace/ui-mode', json={'ui_mode': 'simple'}).json()['experience'] == 'simple'
    assert client.get(f'{V1}/auth/me').json()['workspace'] == {'ui_mode': 'simple', 'experience': 'simple'}
    viewer = invite(client, 'viewer@example.com', 'viewer')
    assert viewer.put(f'{V1}/workspace/ui-mode', json={'ui_mode': 'full'}).status_code == 403


# ---------------------------------------------------------------- artist → review → catalog

def test_artist_signup_needs_installation_and_can_be_closed(anon, monkeypatch):
    anon.headers.update(CSRF)
    r = anon.post(f'{V1}/artist/signup', json={'email': 'a@example.com', 'name': 'A', 'password': PASSWORD, 'display_name': 'A'})
    assert r.status_code == 409 and r.json()['detail'] == 'setup_required'
    monkeypatch.setenv('ARTFRAME_ARTIST_SIGNUP', '0')
    from apps.api.app import config
    config.reload()
    assert anon.get(f'{V1}/auth/status').json()['features']['artist_signup'] is False
    r = anon.post(f'{V1}/artist/signup', json={'email': 'a@example.com', 'name': 'A', 'password': PASSWORD, 'display_name': 'A'})
    assert r.status_code == 403


def test_full_artist_review_catalog_flow(client, other):
    painter = artist_client()
    me = painter.get(f'{V1}/auth/me').json()
    assert me['portals'] == ['artist'] and me['workspace_id'] is None
    assert painter.get(f'{V1}/devices').status_code == 403  # no workspace

    work = upload_work(painter)
    assert work['catalog_status'] == 'draft' and work['creator'] == 'Lin Painter'
    media = work['image_url']
    # Drafts are private to the artist (and platform admins).
    assert painter.get(media).status_code == 200
    assert other.get(media).status_code == 404
    assert work['id'] not in {a['id'] for a in other.get(f'{V1}/artworks').json()}

    edited = painter.patch(f"{V1}/artist/works/{work['id']}", json={'version': work['version'], 'title_en': 'Dawn II'}).json()
    assert edited['title_en'] == 'Dawn II'
    pending = painter.post(f"{V1}/artist/works/{work['id']}/submit").json()
    assert pending['catalog_status'] == 'pending' and pending['submitted_at']
    assert painter.patch(f"{V1}/artist/works/{work['id']}", json={'version': pending['version'], 'title_en': 'X'}).status_code == 409

    queue = client.get(f'{V1}/admin/reviews').json()
    assert [q['id'] for q in queue] == [work['id']] and queue[0]['artist_email'] == 'painter@example.com'
    assert client.get(media).status_code == 200  # reviewers can see the file
    assert client.post(f"{V1}/admin/reviews/{work['id']}/decision", json={'decision': 'reject'}).status_code == 422
    rejected = client.post(f"{V1}/admin/reviews/{work['id']}/decision", json={'decision': 'reject', 'note': 'Crop the border'}).json()
    assert rejected['catalog_status'] == 'rejected'
    assert painter.get(f'{V1}/artist/works').json()[0]['review_note'] == 'Crop the border'

    painter.post(f"{V1}/artist/works/{work['id']}/submit")
    approved = client.post(f"{V1}/admin/reviews/{work['id']}/decision", json={'decision': 'approve'}).json()
    assert approved['catalog_status'] == 'approved'

    # Published: every workspace sees it read-only, without review internals, and its frames can show it.
    listed = {a['id']: a for a in other.get(f'{V1}/artworks').json()}[work['id']]
    assert not listed['editable'] and 'review_note' not in listed and 'artist_user_id' not in listed
    assert other.patch(f"{V1}/artworks/{work['id']}", json={'version': 1, 'title_en': 'Mine'}).status_code == 403
    # Members see a preview of a shared work; the original goes to frames (and to homes that collected it).
    assert other.get(media).status_code == 404
    assert listed['image_url'].startswith('/previews/') and listed['original'] is False and listed['allow_crop'] is False
    assert other.get(listed['image_url']).status_code == 200 and TestClient(main.app).get(listed['image_url']).status_code == 404
    creds = frame(other, 'AF-CAT-1')
    push = other.post(f'{V1}/devices/push', json={'device_id': 'AF-CAT-1', 'artwork_id': work['id']})
    assert push.status_code == 202, push.text
    device_headers = {'Authorization': f"Bearer {creds['device_token']}", 'X-ArtFrame-Device': 'AF-CAT-1'}
    assert TestClient(main.app).get(media, headers=device_headers).status_code == 200
    assert TestClient(main.app).get(media).status_code == 404  # anonymous

    stats = painter.get(f'{V1}/artist/stats').json()
    assert stats['works'] == {'approved': 1}

    # Withdrawn: leaves the catalog for everyone.
    painter.post(f"{V1}/artist/works/{work['id']}/withdraw")
    assert work['id'] not in {a['id'] for a in other.get(f'{V1}/artworks').json()}
    assert other.get(media).status_code == 404 and other.get(listed['image_url']).status_code == 404
    assert painter.delete(f"{V1}/artist/works/{work['id']}").status_code == 409  # has history: keep


def test_admin_can_unpublish_and_artist_can_delete_unused_drafts(client):
    painter = artist_client()
    work = upload_work(painter)
    painter.post(f"{V1}/artist/works/{work['id']}/submit")
    client.post(f"{V1}/admin/reviews/{work['id']}/decision", json={'decision': 'approve'})
    assert client.post(f"{V1}/admin/catalog/{work['id']}/unpublish", json={'note': 'Rights complaint'}).json()['catalog_status'] == 'rejected'
    assert painter.delete(f"{V1}/artist/works/{work['id']}").json() == {'status': 'deleted'}
    assert painter.get(work['image_url']).status_code == 404
    other_painter = artist_client('b@example.com', 'B')
    draft = upload_work(other_painter)
    assert painter.patch(f"{V1}/artist/works/{draft['id']}", json={'version': 1, 'title_en': 'x'}).status_code == 404


def test_owner_can_become_artist_and_legacy_adoption_skips_artist_works(client):
    assert client.post(f'{V1}/artist/profile', json={'display_name': 'Owner Art'}).status_code == 201
    assert client.post(f'{V1}/artist/profile', json={'display_name': 'Again'}).status_code == 409
    assert client.get(f'{V1}/auth/me').json()['portals'] == ['owner', 'artist', 'admin', 'ops']
    work = upload_work(client)
    with main.db() as conn:
        row = conn.execute('SELECT workspace_id FROM artworks WHERE id=?', (work['id'],)).fetchone()
    assert row['workspace_id'] is None
    assert client.put(f'{V1}/artist/profile', json={'display_name': 'Renamed', 'website': 'ftp://x'}).status_code == 422
    client.put(f'{V1}/artist/profile', json={'display_name': 'Renamed', 'website': 'https://art.example'})
    assert client.get(f'{V1}/artist/works').json()[0]['creator'] == 'Renamed'


# ---------------------------------------------------------------- platform admin

def test_admin_users_disable_and_staff_roles(client, other):
    users = {u['email']: u for u in client.get(f'{V1}/admin/users').json()['items']}
    me, them = users['owner@example.com'], users['other@example.com']
    assert me['staff_roles'] == ['admin', 'ops'] and them['staff_roles'] == []
    assert client.post(f"{V1}/admin/users/{me['id']}/disable").status_code == 409  # self
    assert client.put(f"{V1}/admin/users/{me['id']}/staff-roles", json={'roles': ['ops']}).json()['detail'] == 'last_admin'

    assert client.post(f"{V1}/admin/users/{them['id']}/disable").json() == {'status': 'disabled'}
    assert other.get(f'{V1}/auth/me').status_code == 401  # sessions ended
    relogin = TestClient(main.app)
    relogin.headers.update(CSRF)
    assert relogin.post(f'{V1}/auth/login', json={'email': 'other@example.com', 'password': PASSWORD}).status_code == 401
    client.post(f"{V1}/admin/users/{them['id']}/enable")
    assert relogin.post(f'{V1}/auth/login', json={'email': 'other@example.com', 'password': PASSWORD}).status_code == 200

    assert client.put(f"{V1}/admin/users/{them['id']}/staff-roles", json={'roles': ['ops']}).json() == {'staff_roles': ['ops']}
    assert relogin.get(f'{V1}/ops/overview').status_code == 200
    assert relogin.get(f'{V1}/admin/overview').status_code == 403
    audit = client.get(f'{V1}/admin/audit', params={'action': 'user.'}).json()
    assert {a['action'] for a in audit} >= {'user.disabled', 'user.enabled', 'user.staff_roles'}
    assert all(a['workspace_id'] is None for a in audit)


def test_admin_overview_and_workspaces(client, other):
    overview = client.get(f'{V1}/admin/overview').json()
    assert overview['users'] == 2 and overview['workspaces'] == 2 and overview['pending_reviews'] == 0
    names = {w['name']: w for w in client.get(f'{V1}/admin/workspaces').json()['items']}
    assert names['Other gallery']['owner_email'] == 'other@example.com' and names['Other gallery']['members'] == 1


# ---------------------------------------------------------------- ops

def test_ops_overview_devices_and_commands(client, other):
    frame(other, 'AF-OPS-1')
    other.post(f'{V1}/devices/push', json={'device_id': 'AF-OPS-1', 'artwork_id': 'art_01'})
    overview = client.get(f'{V1}/ops/overview').json()
    assert overview['status'] == 'ready' and overview['devices']['bound'] == 1
    assert overview['commands']['by_status'].get('queued') == 1
    devices = client.get(f'{V1}/ops/devices', params={'status': 'offline'}).json()
    assert [(d['id'], d['workspace_name'], d['pending']) for d in devices] == [('AF-OPS-1', 'Other gallery', 1)]
    assert client.get(f'{V1}/ops/devices', params={'status': 'online'}).json() == []
    assert client.get(f'{V1}/ops/commands', params={'status': 'queued'}).json()[0]['device_id'] == 'AF-OPS-1'
    assert client.get(f'{V1}/ops/schedule-runs').json() == []
