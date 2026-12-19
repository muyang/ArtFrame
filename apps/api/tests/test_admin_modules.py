"""Website admin modules: accounts (create, one-time links, sign-out), artists, workspaces, dashboard,
settings, announcements, the feedback inbox and audit export."""
import time

from fastapi.testclient import TestClient

from apps.api.app import main
from conftest import CSRF, PASSWORD, invite
from test_portals import V1, artist_client, frame, upload_work

NEW_PASSWORD = 'another horse battery 7'


def fresh():
    c = TestClient(main.app)
    c.headers.update(CSRF)
    return c


def user_id(admin, email):
    return next(u['id'] for u in admin.get(f'{V1}/admin/users', params={'q': email}).json()['items'] if u['email'] == email)


# ---------------------------------------------------------------- accounts

def test_create_owner_account_with_setup_link(client):
    r = client.post(f'{V1}/admin/users', json={'email': 'Hotel@Example.com', 'name': 'Hotel Lobby', 'kind': 'owner', 'workspace_name': 'Grand Hotel'})
    assert r.status_code == 201, r.text
    created = r.json()
    assert created['purpose'] == 'setup' and created['workspace_id'] and created['expires_at'] > time.time() + 6 * 86400
    assert client.post(f'{V1}/admin/users', json={'email': 'hotel@example.com', 'name': 'x'}).json()['detail'] == 'email_taken'
    # Nobody can sign in before the link is used.
    person = fresh()
    assert person.post(f'{V1}/auth/login', json={'email': 'hotel@example.com', 'password': PASSWORD}).status_code == 401
    preview = person.get(f"{V1}/auth/password-reset/{created['token']}").json()
    assert preview == {'email': 'hotel@example.com', 'name': 'Hotel Lobby', 'purpose': 'setup'}
    assert person.post(f'{V1}/auth/password-reset', json={'token': created['token'], 'password': 'short'}).json()['detail'] == 'weak_password'
    assert person.post(f'{V1}/auth/password-reset', json={'token': created['token'], 'password': NEW_PASSWORD}).status_code == 200
    me = person.get(f'{V1}/auth/me').json()  # signed in straight away, in the new workspace
    assert me['portals'] == ['owner'] and me['workspaces'][0]['name'] == 'Grand Hotel' and me['role'] == 'owner'
    # One-time.
    assert fresh().post(f'{V1}/auth/password-reset', json={'token': created['token'], 'password': NEW_PASSWORD}).status_code == 404
    actions = [a['action'] for a in client.get(f'{V1}/admin/audit', params={'scope': 'all'}).json()]
    assert 'user.created' in actions and 'auth.account_setup' in actions


def test_create_artist_and_staff_accounts(client):
    artist = client.post(f'{V1}/admin/users', json={'email': 'ink@example.com', 'name': 'Ink', 'kind': 'artist', 'display_name': 'Ink Studio'}).json()
    staff = client.post(f'{V1}/admin/users', json={'email': 'ops@example.com', 'name': 'Ops', 'kind': 'staff', 'staff_roles': ['ops']}).json()
    assert artist['workspace_id'] is None
    assert client.post(f'{V1}/admin/users', json={'email': 'x@example.com', 'name': 'X', 'kind': 'staff'}).json()['detail'] == 'staff_roles_empty'
    a, s = fresh(), fresh()
    a.post(f'{V1}/auth/password-reset', json={'token': artist['token'], 'password': NEW_PASSWORD})
    s.post(f'{V1}/auth/password-reset', json={'token': staff['token'], 'password': NEW_PASSWORD})
    assert a.get(f'{V1}/auth/me').json()['portals'] == ['artist'] and a.get(f'{V1}/artist/profile').json()['display_name'] == 'Ink Studio'
    assert s.get(f'{V1}/auth/me').json()['portals'] == ['ops'] and s.get(f'{V1}/admin/overview').status_code == 403
    kinds = {k: client.get(f'{V1}/admin/users', params={'kind': k}).json()['total'] for k in ('all', 'owners', 'artists', 'staff', 'disabled')}
    assert kinds == {'all': 3, 'owners': 1, 'artists': 1, 'staff': 2, 'disabled': 0}


def test_reset_link_replaces_password_and_ends_sessions(client, other):
    them = user_id(client, 'other@example.com')
    first = client.post(f'{V1}/admin/users/{them}/reset-link').json()
    second = client.post(f'{V1}/admin/users/{them}/reset-link').json()
    assert first['purpose'] == 'reset' and second['expires_at'] < time.time() + 86401
    assert fresh().get(f"{V1}/auth/password-reset/{first['token']}").status_code == 404  # superseded
    detail = client.get(f'{V1}/admin/users/{them}').json()
    assert detail['pending_link']['purpose'] == 'reset' and detail['sessions']['active'] == 1
    person = fresh()
    assert person.post(f'{V1}/auth/password-reset', json={'token': second['token'], 'password': NEW_PASSWORD}).status_code == 200
    assert other.get(f'{V1}/auth/me').status_code == 401  # the old session ended
    assert fresh().post(f'{V1}/auth/login', json={'email': 'other@example.com', 'password': PASSWORD}).status_code == 401
    assert fresh().post(f'{V1}/auth/login', json={'email': 'other@example.com', 'password': NEW_PASSWORD}).status_code == 200
    # Disabled accounts get no link, and an unused link stops working once the account is disabled.
    third = client.post(f'{V1}/admin/users/{them}/reset-link').json()
    client.post(f'{V1}/admin/users/{them}/disable')
    assert client.post(f'{V1}/admin/users/{them}/reset-link').json()['detail'] == 'user_disabled'
    assert fresh().get(f"{V1}/auth/password-reset/{third['token']}").status_code == 404


def test_user_detail_and_sign_out_everywhere(client, other):
    them = user_id(client, 'other@example.com')
    detail = client.get(f'{V1}/admin/users/{them}').json()
    assert detail['email'] == 'other@example.com' and detail['memberships'][0]['name'] == 'Other gallery'
    assert detail['memberships'][0]['role'] == 'owner' and detail['artist'] is None and detail['staff_roles'] == []
    assert any(a['action'] == 'auth.signup' for a in detail['activity'])
    assert client.post(f'{V1}/admin/users/{them}/sign-out').json() == {'sessions_ended': 1}
    assert other.get(f'{V1}/auth/me').status_code == 401
    me = user_id(client, 'owner@example.com')
    assert client.post(f'{V1}/admin/users/{me}/sign-out').json()['detail'] == 'cannot_sign_out_self'
    assert client.get(f'{V1}/admin/users/nope').status_code == 404
    page = client.get(f'{V1}/admin/users', params={'limit': 1, 'offset': 1}).json()
    assert page['total'] == 2 and len(page['items']) == 1


# ---------------------------------------------------------------- artists

def test_suspend_artist_blocks_uploads_and_returns_works(client, other):
    painter = artist_client()
    pending, published = upload_work(painter, 'Dawn'), upload_work(painter, 'Dusk')
    for work in (pending, published):
        painter.post(f"{V1}/artist/works/{work['id']}/submit")
    client.post(f"{V1}/admin/reviews/{published['id']}/decision", json={'decision': 'approve'})
    listed = client.get(f'{V1}/admin/artists').json()
    row = listed['items'][0]
    assert listed['total'] == 1 and row['display_name'] == 'Lin Painter' and row['works'] == {'pending': 1, 'approved': 1}
    uid = row['user_id']
    assert client.post(f'{V1}/admin/artists/{uid}/suspend', json={'note': ''}).status_code == 422
    r = client.post(f'{V1}/admin/artists/{uid}/suspend', json={'note': 'Copyright complaint', 'unpublish': False}).json()
    assert r == {'status': 'suspended', 'works_returned': 1}
    assert published['id'] in {a['id'] for a in other.get(f'{V1}/artworks').json()}  # still published
    assert client.get(f'{V1}/admin/reviews').json() == []
    profile = painter.get(f'{V1}/artist/profile').json()
    assert profile['status'] == 'suspended' and profile['status_note'] == 'Copyright complaint'
    assert painter.get(f'{V1}/auth/me').json()['artist']['status'] == 'suspended'
    params = {'title_zh': 'x', 'title_en': 'x', 'category': 'illustration', 'rights_confirmed': 'true'}
    assert painter.post(f'{V1}/artist/works/upload', params=params, content=b'x', headers={'Content-Type': 'image/png'}).json()['detail'] == 'artist_suspended'
    assert painter.post(f"{V1}/artist/works/{pending['id']}/submit").json()['detail'] == 'artist_suspended'
    assert client.post(f'{V1}/admin/artists/{uid}/suspend', json={'note': 'again'}).status_code == 409
    assert client.get(f'{V1}/admin/artists', params={'status': 'suspended'}).json()['total'] == 1
    assert client.post(f'{V1}/admin/artists/{uid}/restore').json() == {'status': 'active'}
    assert painter.post(f"{V1}/artist/works/{pending['id']}/submit").status_code == 200
    # Suspending with unpublish also takes published works out of the catalog.
    client.post(f'{V1}/admin/artists/{uid}/suspend', json={'note': 'Fraud', 'unpublish': True})
    assert published['id'] not in {a['id'] for a in other.get(f'{V1}/artworks').json()}
    actions = [a['action'] for a in client.get(f'{V1}/admin/audit', params={'action': 'artist.'}).json()]
    assert actions.count('artist.suspended') == 2 and 'artist.restored' in actions


# ---------------------------------------------------------------- workspaces & dashboard

def test_workspace_detail_shows_size_not_content(client, other):
    frame(other, 'WS-01')
    editor = invite(other, 'ed@example.com', 'editor')
    assert editor.get(f'{V1}/auth/me').status_code == 200
    listed = client.get(f'{V1}/admin/workspaces', params={'q': 'other@'}).json()
    assert listed['total'] == 1
    ws = listed['items'][0]
    detail = client.get(f"{V1}/admin/workspaces/{ws['id']}").json()
    assert [m['email'] for m in detail['members']] == ['other@example.com', 'ed@example.com']
    assert detail['frames']['total'] == 1 and detail['frames']['online'] == 0 and detail['frames']['models'][0]['count'] == 1
    assert detail['usage']['uploads'] == 0 and detail['last_activity_at']
    assert 'artworks' not in detail and 'devices' not in detail
    assert client.get(f'{V1}/admin/workspaces/nope').status_code == 404
    assert other.get(f"{V1}/admin/workspaces/{ws['id']}", headers=CSRF).status_code == 403


def test_overview_has_todo_counts_and_trends(client, other):
    other.post(f'{V1}/feedback', json={'message': 'How do I rotate a frame?'})
    data = client.get(f'{V1}/admin/overview').json()
    assert data['open_feedback'] == 1 and data['frames_online'] == 0 and data['suspended_artists'] == 0
    assert len(data['trends']) == 14 and data['trends'][-1]['day'] == time.strftime('%Y-%m-%d')
    assert data['trends'][-1]['signups'] == 2 and sum(d['signups'] for d in data['trends']) == 2


# ---------------------------------------------------------------- settings

def test_settings_override_signup_and_reset_to_default(client):
    s = client.get(f'{V1}/admin/settings').json()
    assert s['open_signup'] == {'value': True, 'default': True, 'overridden': False}
    s = client.put(f'{V1}/admin/settings', json={'open_signup': False, 'artist_signup': False, 'support_email': 'Help@Example.com'}).json()
    assert s['open_signup']['value'] is False and s['open_signup']['overridden'] and s['support_email']['value'] == 'help@example.com'
    status = fresh().get(f'{V1}/auth/status').json()
    assert status['open_signup'] is False and status['features']['artist_signup'] is False and status['support_email'] == 'help@example.com'
    blocked = fresh()
    r = blocked.post(f'{V1}/auth/setup', json={'email': 'new@example.com', 'name': 'N', 'password': PASSWORD, 'workspace_name': 'W'})
    assert r.json()['detail'] == 'signup_closed'
    assert blocked.post(f'{V1}/artist/signup', json={'email': 'a@example.com', 'name': 'A', 'password': PASSWORD, 'display_name': 'A'}).status_code == 403
    assert client.put(f'{V1}/admin/settings', json={'support_email': 'nope'}).status_code == 422
    s = client.delete(f'{V1}/admin/settings/open_signup').json()
    assert s['open_signup'] == {'value': True, 'default': True, 'overridden': False}
    assert fresh().get(f'{V1}/auth/status').json()['open_signup'] is True
    assert 'settings.updated' in [a['action'] for a in client.get(f'{V1}/admin/audit').json()]


# ---------------------------------------------------------------- announcements

def test_announcements_reach_the_right_portal_while_live(client, other):
    base = {'title_zh': '维护通知', 'title_en': 'Maintenance', 'body_zh': '今晚 22:00', 'body_en': 'Tonight 22:00'}
    draft = client.post(f'{V1}/admin/announcements', json={**base, 'audience': 'owner'}).json()
    assert draft['state'] == 'draft'
    assert other.get(f'{V1}/announcements', params={'portal': 'owner'}).json() == []
    live = client.put(f"{V1}/admin/announcements/{draft['id']}", json={**base, 'audience': 'owner', 'published': True, 'level': 'warning', 'version': 1}).json()
    assert live['state'] == 'live' and live['version'] == 2
    assert client.put(f"{V1}/admin/announcements/{draft['id']}", json={**base, 'version': 1}).status_code == 409
    assert [a['title_en'] for a in other.get(f'{V1}/announcements', params={'portal': 'owner'}).json()] == ['Maintenance']
    assert other.get(f'{V1}/announcements', params={'portal': 'artist'}).json() == []
    later = client.post(f'{V1}/admin/announcements', json={**base, 'title_en': 'Later', 'published': True, 'starts_at': time.time() + 3600}).json()
    ended = client.post(f'{V1}/admin/announcements', json={**base, 'title_en': 'Old', 'published': True, 'ends_at': time.time() - 1}).json()
    assert (later['state'], ended['state']) == ('scheduled', 'ended')
    assert len(other.get(f'{V1}/announcements').json()) == 1
    assert client.post(f'{V1}/admin/announcements', json={**base, 'starts_at': 10, 'ends_at': 5}).json()['detail'] == 'invalid_time_range'
    assert [a['state'] for a in client.get(f'{V1}/admin/announcements').json()] == ['live', 'scheduled', 'ended']
    assert client.delete(f"{V1}/admin/announcements/{draft['id']}").json() == {'status': 'deleted'}
    assert other.get(f'{V1}/announcements').json() == []
    assert other.post(f'{V1}/admin/announcements', json=base).status_code == 403
    assert TestClient(main.app).get(f'{V1}/announcements').status_code == 401


# ---------------------------------------------------------------- feedback

def test_feedback_inbox_reply_and_resolve(client, other):
    painter = artist_client()
    one = other.post(f'{V1}/feedback', json={'category': 'problem', 'message': 'Frame shows a black screen', 'page': '/zh/owner?view=devices'}).json()
    painter.post(f'{V1}/feedback', json={'portal': 'artist', 'category': 'question', 'message': 'When will my work be reviewed?'})
    assert other.post(f'{V1}/feedback', json={'message': '   '}).json()['detail'] == 'message_required'
    inbox = client.get(f'{V1}/admin/feedback').json()
    assert inbox['open'] == 2 and [f['email'] for f in inbox['items']] == ['other@example.com', 'painter@example.com']
    assert inbox['items'][0]['workspace_name'] == 'Other gallery' and inbox['items'][1]['workspace_name'] is None
    assert client.get(f'{V1}/admin/feedback', params={'category': 'problem'}).json()['total'] == 1
    assert client.get(f'{V1}/admin/feedback', params={'q': 'reviewed'}).json()['total'] == 1
    done = client.patch(f"{V1}/admin/feedback/{one['id']}", json={'reply': 'Restart the frame, then re-pair it.', 'status': 'resolved'}).json()
    assert done['status'] == 'resolved' and done['handled_by_email'] == 'owner@example.com'
    mine = other.get(f'{V1}/feedback').json()
    assert mine[0]['reply'] == 'Restart the frame, then re-pair it.' and mine[0]['status'] == 'resolved' and 'user_id' not in mine[0]
    assert painter.get(f'{V1}/feedback').json()[0]['status'] == 'open'
    assert client.get(f'{V1}/admin/feedback').json()['open'] == 1
    assert client.patch(f"{V1}/admin/feedback/{one['id']}", json={}).status_code == 422
    assert client.patch(f'{V1}/admin/feedback/nope', json={'status': 'open'}).status_code == 404
    assert other.get(f'{V1}/admin/feedback', headers=CSRF).status_code == 403


# ---------------------------------------------------------------- audit

def test_audit_paging_and_csv_export(client, other):
    for _ in range(3):
        client.post(f'{V1}/admin/users/{user_id(client, "other@example.com")}/sign-out')
    first = client.get(f'{V1}/admin/audit', params={'limit': 2}).json()
    more = client.get(f'{V1}/admin/audit', params={'limit': 2, 'before': first[-1]['created_at']}).json()
    assert len(first) == 2 and more and not {e['id'] for e in first} & {e['id'] for e in more}
    r = client.get(f'{V1}/admin/audit.csv', params={'action': 'user.'})
    assert r.status_code == 200 and r.headers['content-type'].startswith('text/csv')
    assert 'attachment;' in r.headers['content-disposition']
    lines = r.text.lstrip('﻿').splitlines()
    assert lines[0] == 'time_utc,action,user,workspace,target,ip,detail' and len(lines) == 4
    assert all(',user.signed_out,owner@example.com,' in line for line in lines[1:])
    assert other.get(f'{V1}/admin/audit.csv').status_code == 401  # signed out above
    assert artist_client().get(f'{V1}/admin/audit.csv').status_code == 403
