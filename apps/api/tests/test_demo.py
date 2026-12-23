"""The test accounts (member, artist, member + artist, administrator): what they get, and that they come and go cleanly."""
import json

import pytest
from fastapi.testclient import TestClient

from apps.api.app import config, demo, main
from conftest import CSRF
from test_mvp import connect
from test_portals import V1

SMALL = 0.06  # sample artworks at 115 x 65: the pictures themselves are not what these tests are about


def seeded(tmp_path, **options):
    return demo.seed(scale=SMALL, frames_dir=tmp_path / 'frames', **options)


def signed_in(key):
    c = TestClient(main.app)
    c.headers.update(CSRF)
    r = c.post(f'{V1}/auth/login', json={'email': demo.ACCOUNTS[key][0], 'password': demo.password()})
    assert r.status_code == 200, r.text
    return c


def counts():
    """Rows in every table, and the stored media files."""
    with main.db() as conn:
        rows = {table: conn.execute(f'SELECT COUNT(*) FROM {table}').fetchone()[0] for table in sorted(conn.tables()) if table != 'schema_migrations'}
    return rows, sorted(p.name for p in main.MEDIA_DIR.rglob('*') if p.is_file())


def ok(c, *paths):
    for path in paths:
        r = c.get(V1 + path)
        assert r.status_code == 200, (path, r.status_code, r.text[:300])


def test_one_account_for_each_kind_of_user(client, tmp_path):
    result = seeded(tmp_path)
    assert result['created'] and result['plays'] > 1000
    me = {key: signed_in(key).get(f'{V1}/auth/me').json() for key in demo.ACCOUNTS}
    assert {key: me[key]['entities'] for key in me} == demo.ENTITIES
    assert me['member']['portals'] == ['owner'] and me['artist']['portals'] == ['artist']
    assert me['duo']['portals'] == ['owner', 'artist'] and me['admin']['portals'] == ['admin', 'ops']
    assert me['artist']['workspaces'] == [] and me['admin']['workspaces'] == [] and me['admin']['artist'] is None
    assert me['member']['membership']['state'] == 'active' and me['duo']['membership']['state'] == 'expiring'
    assert me['artist']['artist']['agreement']['up_to_date'] and me['duo']['artist']['agreement']['up_to_date']
    # In development the sign-in page can offer the four accounts; the password only while it is the published one.
    offered = TestClient(main.app).get(f'{V1}/auth/status').json()['test_accounts']
    assert [a['kind'] for a in offered['accounts']] == ['member', 'artist', 'duo', 'admin'] and offered['password'] == demo.PASSWORD_DEFAULT
    assert offered['accounts'][0] == {'kind': 'member', 'email': 'member@artframe.test', 'name': '林晓'}


def test_the_member_has_frames_a_wall_a_subscription_and_a_membership(client, tmp_path):
    seeded(tmp_path)
    member = signed_in('member')
    ok(member, '/devices', '/artworks', '/membership', '/collections', '/saved-playlists', '/screen-groups', '/schedules', '/store/orders',
       '/announcements', '/feedback', '/commands', '/playback-events', '/workspace/members', '/screen-scenes', '/wall-deployments')
    frames = {d['id']: d for d in member.get(f'{V1}/devices').json()}
    assert sorted(frames) == ['AF-TEST-01', 'AF-TEST-02', 'AF-TEST-03']
    assert frames['AF-TEST-01']['following']['collection_id'] == 'col_test_mountains'
    assert frames['AF-TEST-01']['settings']['sleep'] == {'enabled': True, 'start': '23:00', 'end': '07:00'} and frames['AF-TEST-01']['settings_supported']
    assert all(f['activated_at'] and f['current_artwork_id'] for f in frames.values())
    wall, = member.get(f'{V1}/screen-groups').json()
    assert wall['device_ids'] == ['AF-TEST-02', 'AF-TEST-03'] and (wall['rows'], wall['columns']) == (1, 2)
    membership = member.get(f'{V1}/membership').json()
    assert membership['entitled'] and membership['frames'] == 3 and 330 < membership['days_left'] <= 366
    assert [r['status'] for r in membership['renewals']] == ['confirmed']
    assert sorted(e['kind'] for e in membership['events']) == ['activation', 'activation', 'activation', 'renewal']
    library = {a['id']: a for a in member.get(f'{V1}/artworks').json()}
    assert library['art_test_ridges']['premium'] and not library['art_test_terrazzo']['premium'] and not library['art_01']['premium']
    assert 'art_test_snow' not in library and 'art_test_study' not in library          # in review / a draft: nobody else sees them
    shelves = {c['id']: c for c in member.get(f'{V1}/collections').json()['items']}
    assert sorted(shelves) == ['col_test_mountains', 'col_test_shapes', 'col_test_starter']          # the draft collection is not offered
    assert shelves['col_test_mountains']['subscribed'] and shelves['col_test_mountains']['premium'] and not shelves['col_test_starter']['premium']
    assert [f['device_id'] for f in shelves['col_test_mountains']['frames']] == ['AF-TEST-01']
    orders = member.get(f'{V1}/store/orders').json()
    assert sorted(o['status'] for o in orders) == ['delivered', 'delivered', 'new']
    # Putting a member's work on a frame works: the membership is running.
    assert member.post(f'{V1}/devices/push', json={'device_id': 'AF-TEST-02', 'artwork_id': 'art_test_moon'}).status_code == 202
    # A member is not an artist and not staff.
    assert member.get(f'{V1}/artist/works').json()['detail'] == 'artist_profile_required'
    assert member.get(f'{V1}/admin/overview').json()['detail'] == 'staff_role_required'


def test_the_artist_has_works_in_every_state_usage_and_statements(client, tmp_path):
    seeded(tmp_path)
    artist = signed_in('artist')
    ok(artist, '/artist/works', '/artist/stats', '/artist/agreement', '/artist/analytics', '/artist/analytics?days=90', '/artist/analytics.csv',
       '/artist/earnings', '/artist/profile', '/announcements', '/feedback', '/artist/works/art_test_ridges/certificate')
    works = artist.get(f'{V1}/artist/works').json()
    by_status = {}
    for work in works:
        by_status.setdefault(work['catalog_status'], []).append(work['id'])
    assert {k: len(v) for k, v in by_status.items()} == {'approved': 6, 'pending': 1, 'draft': 1}
    ridges = next(w for w in works if w['id'] == 'art_test_ridges')
    assert ridges['copyright_owner'] == '苏墨' and ridges['copyright_reg'] and ridges['allow_showcase'] and ridges['featured']
    stats = artist.get(f'{V1}/artist/stats').json()
    assert stats['plays_30d'] > 100 and stats['display_seconds_30d'] > 100 * 900 and stats['favorites'] == 4
    earnings = artist.get(f'{V1}/artist/earnings').json()
    statements = earnings['statements']
    assert len(statements) >= 2 and statements[0]['status'] == 'closed' and all(s['status'] == 'paid' and s['paid_reference'] for s in statements[1:])
    assert all(s['amount_cents'] > 0 for s in statements)
    # An artist without a home has no frames, no library, no membership.
    assert artist.get(f'{V1}/devices').json()['detail'] == 'no_workspace'
    assert artist.get(f'{V1}/membership').json()['detail'] == 'no_workspace'
    assert artist.get(f'{V1}/admin/reviews').json()['detail'] == 'staff_role_required'
    # The public homepage shows the works the artist allowed to be showcased.
    showcase = {w['id'] for w in client.get(f'{V1}/showcase').json()['items']}
    assert {'art_test_ridges', 'art_test_moon', 'art_test_geometry'} <= showcase and 'art_test_blue' not in showcase
    assert client.get(f'{V1}/showcase/media/art_test_ridges.jpg').status_code == 200


def test_the_dual_account_is_a_member_and_an_artist(client, tmp_path):
    seeded(tmp_path)
    duo = signed_in('duo')
    ok(duo, '/devices', '/artworks', '/membership', '/collections', '/saved-playlists', '/artist/works', '/artist/stats', '/artist/earnings',
       '/artist/agreement', '/artist/analytics', '/store/orders')
    assert [d['id'] for d in duo.get(f'{V1}/devices').json()] == ['AF-TEST-04']
    membership = duo.get(f'{V1}/membership').json()
    assert membership['state'] == 'expiring' and 18 <= membership['days_left'] <= 21 and membership['entitled']
    assert [r['status'] for r in membership['renewals']] == ['pending'] and membership['can_renew'] is True
    assert duo.post(f'{V1}/membership/renewals', json={'plan_id': 'plan_month'}).json()['detail'] == 'renewal_pending'   # one request at a time
    works = duo.get(f'{V1}/artist/works').json()
    assert sorted(w['catalog_status'] for w in works) == ['approved'] * 4 + ['pending']
    # Showing your own works on your own frame earns nothing: the earning time is what other homes displayed.
    with main.db() as conn:
        user_id = conn.execute('SELECT id FROM users WHERE email=?', (demo.ACCOUNTS['duo'][0],)).fetchone()['id']
        own, = conn.execute('''SELECT COALESCE(SUM(e.duration_seconds),0) FROM playback_events e JOIN artworks a ON a.id=e.artwork_id
                               WHERE a.artist_user_id=? AND e.device_id='AF-TEST-04' ''', (user_id,)).fetchone()
        everywhere, = conn.execute('''SELECT COALESCE(SUM(e.duration_seconds),0) FROM playback_events e JOIN artworks a ON a.id=e.artwork_id
                                      WHERE a.artist_user_id=?''', (user_id,)).fetchone()
        paid_for = conn.execute('SELECT COALESCE(SUM(display_seconds),0) FROM royalty_statements WHERE artist_user_id=?', (user_id,)).fetchone()[0]
    assert own > 0 and 0 < paid_for <= everywhere - own
    assert duo.get(f'{V1}/admin/overview').json()['detail'] == 'staff_role_required'


def test_the_administrator_runs_the_platform_and_nothing_else(client, tmp_path):
    seeded(tmp_path)
    admin = signed_in('admin')
    ok(admin, '/admin/overview', '/admin/reviews', '/admin/catalog', '/admin/artists', '/admin/royalties', '/admin/royalties.csv', '/admin/orders',
       '/admin/orders.csv', '/admin/products', '/admin/website', '/admin/users', '/admin/workspaces', '/admin/announcements', '/admin/feedback',
       '/admin/settings', '/admin/audit', '/admin/memberships', '/admin/member-plans', '/admin/member-renewals', '/admin/collections',
       '/admin/space-inquiries', '/admin/space-inquiries.csv', '/admin/spaces', '/admin/ai-studio', '/admin/artist-pool/runs',
       '/admin/north-america/interests', '/admin/north-america/interests.csv', '/admin/pilot/summary.csv', '/admin/ai-studio/costs.csv',
       '/admin/ai-studio/packs', '/admin/space-pricing', '/admin/north-america/pricing', '/admin/billing/stripe',
       '/admin/billing/reconciliation',
       '/admin/agreement', '/admin/seo', '/admin/campaigns', '/ops/overview', '/ops/devices', '/ops/commands', '/ops/schedule-runs')
    overview = admin.get(f'{V1}/admin/overview').json()
    assert overview['pending_renewals'] == 1 and overview['members'] >= 2 and overview['members_expiring'] >= 1
    assert overview['collections'] == 3 and overview['subscriptions'] == 3 and overview['live_campaigns'] == 3 and overview['unsigned_artists'] == 0
    reviews = admin.get(f'{V1}/admin/reviews').json()
    assert sorted(w['id'] for w in reviews) == ['art_test_dunes', 'art_test_snow']
    renewals = admin.get(f'{V1}/admin/member-renewals').json()
    assert renewals['counts']['pending'] == 1 and renewals['counts']['confirmed'] == 1 and renewals['confirmed_cents'] == 4900
    campaigns = {c['code']: c for c in admin.get(f'{V1}/admin/campaigns').json()['items']}
    assert len(campaigns) == 5 and campaigns['xhs-winter']['signups'] == 1 and campaigns['xhs-winter']['orders'] == 2
    assert campaigns['xhs-winter']['visits'] > 100 and campaigns['bili-studio']['visits'] == 0 and campaigns['search-brand']['spend_cents'] == 126050
    orders = admin.get(f'{V1}/admin/orders').json()
    assert orders['counts'] == {'new': 1, 'confirmed': 0, 'shipped': 1, 'delivered': 3, 'cancelled': 0}
    assert sorted(o['status'] for o in orders['items']) == ['new', 'shipped']                    # the default list: what still needs doing
    collections = {c['id']: c for c in admin.get(f'{V1}/admin/collections').json()['items']}
    assert len(collections) == 4 and collections['col_test_winter']['published'] is False and collections['col_test_mountains']['frames'] == 1
    royalties = admin.get(f'{V1}/admin/royalties').json()
    assert royalties['items'] and {s['status'] for s in royalties['items']} == {'closed'}        # the default list: what is still to pay
    # The work of an administrator: confirm the renewal that is waiting, publish a work that is in review.
    waiting = next(r for r in renewals['items'] if r['status'] == 'pending')
    assert admin.post(f"{V1}/admin/member-renewals/{waiting['id']}/confirm", json={'payment_reference': 'ALIPAY-1'}).status_code == 200
    assert signed_in('duo').get(f'{V1}/membership').json()['state'] == 'active'
    assert admin.post(f'{V1}/admin/reviews/art_test_snow/decision', json={'decision': 'approve'}).status_code == 200
    # No home and no artist profile: the member's and the artist's pages are closed to this account.
    assert admin.get(f'{V1}/devices').json()['detail'] == 'no_workspace'
    assert admin.get(f'{V1}/artist/works').json()['detail'] == 'artist_profile_required'


def test_a_test_frame_connects_with_its_stored_credentials_and_is_fed_by_its_collection(client, tmp_path):
    seeded(tmp_path, api_url='http://127.0.0.1:8100')
    stored = {serial: json.loads((tmp_path / 'frames' / serial / 'credentials.json').read_text()) for serial in demo.SERIALS}
    assert all(c['device_id'] == serial and c['api_url'] == 'http://127.0.0.1:8100' for serial, c in stored.items())
    with connect(client, stored['AF-TEST-01']) as ws:                      # the living-room frame follows "Between mountains and water"
        first = ws.receive_json()
        assert [a['id'] for a in first['artworks']] == ['art_test_' + k for k in demo.COLLECTIONS[0][7]] and first['interval_seconds'] == 600
        ws.send_json({'type': 'heartbeat', 'capabilities': list(main.DEVICE_CAPABILITIES), 'settings_version': 0, 'firmware': '0.6.0'})
        assert ws.receive_json()['type'] == 'heartbeat_ack'
        settings = ws.receive_json()                                       # its saved display settings follow
        assert settings['action'] == 'SETTINGS' and settings['settings']['caption'] is True and settings['settings']['brightness'] == 80
        media = client.get(first['artworks'][0]['image_url'], headers={'Authorization': 'Bearer ' + stored['AF-TEST-01']['device_token'],
                                                                       'X-ArtFrame-Device': 'AF-TEST-01'})
        assert media.status_code == 200 and media.headers['content-type'] == 'image/jpeg'
    with connect(client, stored['AF-TEST-03']) as ws:                      # a frame of the wall: what was put on it is waiting
        waiting = ws.receive_json()
        assert [a['id'] for a in waiting['artworks']] == ['art_test_concentric', 'art_test_colour_field']
    with pytest.raises(Exception):
        with connect(client, {'device_id': 'AF-TEST-02', 'device_token': stored['AF-TEST-03']['device_token']}):
            pass


def test_seeding_twice_changes_nothing_and_reset_starts_over(client, tmp_path):
    seeded(tmp_path)
    before = counts()
    with main.db() as conn:
        first_ids = demo.existing(conn)
    assert seeded(tmp_path) == {'created': False}
    assert counts() == before
    with pytest.raises(RuntimeError):
        demo.create(scale=SMALL)                                           # never a second copy
    assert counts() == before
    assert seeded(tmp_path, reset=True)['created']
    after = counts()
    assert after[0] == before[0] and len(after[1]) == len(before[1])
    with main.db() as conn:
        assert set(demo.existing(conn).values()).isdisjoint(first_ids.values())
    assert signed_in('member').get(f'{V1}/devices').status_code == 200


def test_removing_takes_everything_away_and_nothing_else(client, tmp_path):
    client.post(f'{V1}/devices/browser', json={'name': 'Hall'})          # things of a real account stay as they are
    baseline = counts()
    assert demo.remove(tmp_path / 'frames')['accounts'] == 0               # nothing there yet: fine
    seeded(tmp_path)
    assert counts() != baseline
    # Testers leave traces of their own: a session, an upload, a push, feedback, an order, a browser frame.
    member, artist = signed_in('member'), signed_in('artist')
    import test_portals
    test_portals.upload_work(artist, 'Left behind')
    assert member.post(f'{V1}/devices/browser', json={'name': 'Tablet'}).status_code == 201
    assert member.post(f'{V1}/devices/push', json={'device_id': 'AF-TEST-01', 'artwork_id': 'art_test_blue'}).status_code == 202
    assert member.post(f'{V1}/feedback', json={'message': 'hello'}).status_code == 201
    # A real home that used a test artist's work keeps its playlist, without that work.
    client.post(f'{V1}/saved-playlists', json={'name': 'Mine', 'artwork_ids': ['art_01', 'art_test_moon'], 'interval_seconds': 60})
    removed = demo.remove(tmp_path / 'frames')
    assert removed['accounts'] == 4 and removed['homes'] == 2
    rows, files = counts()
    assert rows == {**baseline[0], 'saved_playlists': baseline[0]['saved_playlists'] + 1, 'playlist_items': baseline[0]['playlist_items'] + 1,
                    'audit_log': rows['audit_log']}
    assert files == baseline[1] and not (tmp_path / 'frames' / 'AF-TEST-01').exists()
    assert client.get(f'{V1}/saved-playlists').json()[0]['artwork_ids'] == ['art_01']
    assert client.get(f'{V1}/devices').status_code == 200 and len(client.get(f'{V1}/devices').json()) == 1
    r = TestClient(main.app).post(f'{V1}/auth/login', headers=CSRF, json={'email': demo.ACCOUNTS['member'][0], 'password': demo.password()})
    assert r.status_code == 401


def test_never_on_a_production_installation(client, tmp_path, monkeypatch):
    seeded(tmp_path)
    monkeypatch.setenv('ARTFRAME_ENV', 'production')
    config.reload()
    try:
        for action in (lambda: seeded(tmp_path), lambda: demo.create(scale=SMALL), lambda: demo.remove()):
            with pytest.raises(RuntimeError):
                action()
        # A copied database may contain the accounts: their published password opens nothing here.
        r = TestClient(main.app, base_url='https://testserver').post(f'{V1}/auth/login', headers=CSRF,
                                                                    json={'email': demo.ACCOUNTS['admin'][0], 'password': demo.password()})
        assert r.status_code == 401 and r.json()['detail'] == 'invalid_credentials'
        assert TestClient(main.app, base_url='https://testserver').get(f'{V1}/auth/status').json()['test_accounts'] is None
    finally:
        monkeypatch.delenv('ARTFRAME_ENV')
        config.reload()
    assert signed_in('admin').get(f'{V1}/auth/me').status_code == 200
