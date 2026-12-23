"""Pilot invitations for self-screen households: one link, one home, one named trial cohort."""
import time

from fastapi.testclient import TestClient

from apps.api.app import main
from conftest import CSRF, PASSWORD
from test_portals import V1, artist_client

INVITE = {'email': 'pilot@example.com', 'name': 'Wang Fang', 'city': 'shanghai', 'cohort_days': 30, 'note': 'First cohort'}


def new_visitor():
    c = TestClient(main.app)
    c.headers.update(CSRF)
    return c


def test_an_invitation_creates_a_home_with_the_named_trial(client):
    created = client.post(f'{V1}/admin/pilot-invites', json=INVITE)
    assert created.status_code == 201, created.text
    invite = created.json()
    assert invite['status'] == 'pending' and invite['path'].startswith('/pilot?token=') and invite['token']

    visitor = new_visitor()
    preview = visitor.get(f"{V1}/pilot/invites/{invite['token']}")
    assert preview.status_code == 200
    assert preview.json() == {'email': 'pilot@example.com', 'name': 'Wang Fang', 'city': 'shanghai', 'cohort_days': 30,
                              'has_account': False, 'already_member': False}
    # The token is not a general sign-up: it only works on the invitation.
    assert visitor.post(f'{V1}/pilot/invites/{invite["token"]}/accept', json={'name': 'Wang Fang', 'password': PASSWORD}).status_code == 201
    assert visitor.get(f'{V1}/auth/status').json()['portals'] == ['owner']
    home = visitor.get(f'{V1}/membership').json()
    assert home['state'] == 'expiring' and home['frames'] == 0 and 29 <= home['days_left'] <= 30
    events = home['events']
    assert events[0]['kind'] == 'adjustment' and events[0]['days'] == 30 and events[0]['reference'].startswith('pilot:pin_')

    assert visitor.get(f"{V1}/pilot/invites/{invite['token']}").status_code == 404   # used up
    listed = client.get(f'{V1}/admin/pilot-invites').json()['items'][0]
    assert listed['status'] == 'accepted' and listed['accepted_workspace_id'] == home_reference(visitor)


def home_reference(visitor):
    return visitor.get(f'{V1}/auth/me').json()['workspace_id']


def test_an_existing_account_without_a_home_gets_one(client):
    artist = artist_client('pilot-artist@example.com', 'Pilot Artist')
    before = artist.get(f'{V1}/auth/me').json()
    assert 'owner' not in before['portals'] and before['workspaces'] == []
    invite = client.post(f'{V1}/admin/pilot-invites', json={**INVITE, 'email': 'pilot-artist@example.com', 'city': 'hangzhou', 'cohort_days': 90}).json()
    preview = artist.get(f"{V1}/pilot/invites/{invite['token']}").json()
    assert preview['has_account'] is True and preview['already_member'] is False
    accepted = artist.post(f"{V1}/pilot/invites/{invite['token']}/accept", json={'password': PASSWORD, 'home_name': 'Pilot studio'})
    assert accepted.status_code == 201, accepted.text
    me = artist.get(f'{V1}/auth/me').json()
    assert 'owner' in me['portals'] and 'artist' in me['portals']
    assert me['workspaces'][0]['name'] == 'Pilot studio'
    assert 89 <= artist.get(f'{V1}/membership').json()['days_left'] <= 90


def test_an_existing_member_cannot_take_the_same_trial(client):
    # The installer's home becomes a member; its owner cannot also consume a pilot invitation.
    assert client.post(f'{V1}/admin/memberships/{client.workspace_id}/adjust', json={'days': 30, 'note': 'already a member'}).status_code == 200
    blocked = client.post(f'{V1}/admin/pilot-invites', json={**INVITE, 'email': 'owner@example.com'})
    assert blocked.status_code == 409 and blocked.json()['detail'] == 'pilot_already_member'


def test_invites_expire_revoke_and_are_admin_only(client):
    created = client.post(f'{V1}/admin/pilot-invites', json={**INVITE, 'email': 'expired@example.com'}).json()
    with main.db() as conn:
        conn.execute('UPDATE pilot_invites SET expires_at=? WHERE id=?', (time.time() - 5, created['id']))
    assert new_visitor().get(f"{V1}/pilot/invites/{created['token']}").status_code == 404

    live = client.post(f'{V1}/admin/pilot-invites', json={**INVITE, 'email': 'revoke@example.com'}).json()
    revoked = client.delete(f"{V1}/admin/pilot-invites/{live['id']}")
    assert revoked.status_code == 200 and revoked.json() == {'status': 'revoked'}
    assert new_visitor().get(f"{V1}/pilot/invites/{live['token']}").status_code == 404
    assert client.post(f'{V1}/admin/pilot-invites', json={**INVITE, 'email': 'bad@example.com', 'city': 'beijing'}).status_code == 422
    assert client.post(f'{V1}/admin/pilot-invites', json={**INVITE, 'email': 'bad@example.com', 'cohort_days': 45}).status_code == 422
    artist = artist_client('not-admin@example.com')
    assert artist.get(f'{V1}/admin/pilot-invites').status_code in (401, 403)
    assert artist.post(f'{V1}/admin/pilot-invites', json=INVITE).status_code in (401, 403)
    # Public preview accepts an unknown token as any other invalid invitation.
    assert new_visitor().get(f'{V1}/pilot/invites/not-a-token').json()['detail'] == 'invitation_not_found'


def test_pilot_summary_reports_only_existing_modules(client):
    first = client.post(f'{V1}/admin/pilot-invites', json=INVITE).json()
    client.post(f'{V1}/admin/pilot-invites', json={**INVITE, 'email': 'waiting@example.com', 'city': 'hangzhou', 'cohort_days': 90})
    visitor = new_visitor()
    assert visitor.post(f"{V1}/pilot/invites/{first['token']}/accept", json={'name': 'Wang Fang', 'password': PASSWORD}).status_code == 201
    assert visitor.post(f'{V1}/store/trials', json={'product_id': 'fr_156', 'name': 'Wang Fang', 'email': 'pilot@example.com'}).status_code == 201
    summary = client.get(f'{V1}/admin/pilot/summary').json()
    assert summary['invites']['total'] == 2 and summary['invites']['accepted'] == 1 and summary['invites']['pending'] == 1
    assert summary['invites']['by_city'] == [{'city': 'hangzhou', 'total': 1, 'accepted': 0}, {'city': 'shanghai', 'total': 1, 'accepted': 1}]
    assert summary['invites']['by_cohort'] == [{'days': 30, 'total': 1, 'accepted': 1}, {'days': 90, 'total': 1, 'accepted': 0}]
    assert summary['homes']['accepted'] == 1 and summary['homes']['active_members'] == 1
    assert summary['homes']['first_play'] == 0
    renewal = visitor.post(f'{V1}/membership/renewals', json={'plan_id': 'plan_month'}).json()
    assert client.post(f"{V1}/admin/member-renewals/{renewal['id']}/confirm", json={'payment_reference': 'PILOT-TEST'}).status_code == 200
    summary = client.get(f'{V1}/admin/pilot/summary').json()
    assert summary['homes']['paid'] == 1 and summary['homes']['paid_cents'] == 4900
    assert summary['gate4']['paid_homes'] == {'target': 15, 'actual': 1}
    assert summary['gate4']['spaces_paid'] == {'target': 3, 'actual': 0}
    assert summary['gate4']['preorder_units'] == {'target': 20, 'actual': 0}
    export = client.get(f'{V1}/admin/pilot/summary.csv')
    assert export.status_code == 200 and 'miowl-pilot-snapshot-' in export.headers['content-disposition']
    text = export.text
    assert 'report_version' in text and 'pilot-snapshot-v1' in text and 'invites.accepted' in text
    assert 'gate4.paid_homes.target' in text and 'gate4.spaces_paid.actual' in text
    assert summary['hardware']['trial_registrations'] == 1
    assert summary['content']['artists'] == 0 and summary['content']['published'] == 0
    assert artist_client('not-admin-summary@example.com').get(f'{V1}/admin/pilot/summary').status_code in (401, 403)
