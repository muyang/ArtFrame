"""Membership of a home: it starts by itself when the first hardware frame is activated, is renewed offline with a plan,
and is what members' works (the catalogue beyond the samples) need. Everything a home owns keeps working without it."""
import time

from fastapi.testclient import TestClient

from apps.api.app import main, membership
from conftest import CSRF, PASSWORD, invite
from test_onboarding import fresh, new_frame
from test_portals import V1, artist_client, upload_work

DAY = 86400


def activate(client, sn, name='Living room'):
    r = client.post(f'{V1}/devices/pair', json={'pair_code': new_frame(client, sn), 'device_name': name})
    assert r.status_code == 200, r.text
    return r.json()


def member(client):
    return client.get(f'{V1}/membership').json()


def set_until(client, until):
    with main.db() as conn:
        conn.execute('UPDATE workspaces SET member_until=? WHERE id=?', (until, client.workspace_id))


def published_work(admin, title='Dawn'):
    """An artist's work, approved into the catalogue: a members' work."""
    painter = artist_client()
    work = upload_work(painter, title)
    assert painter.post(f"{V1}/artist/works/{work['id']}/submit").status_code == 200
    assert admin.post(f"{V1}/admin/reviews/{work['id']}/decision", json={'decision': 'approve'}).status_code == 200
    return work['id'], painter


def test_first_hardware_frame_starts_membership(client):
    before = member(client)
    assert before['state'] == 'none' and before['entitled'] is False and before['member_until'] is None and before['frames'] == 0
    assert client.get(f'{V1}/auth/me').json()['membership']['state'] == 'none'

    web = client.post(f'{V1}/devices/browser', json={'name': 'Old tablet'})       # a browser tab is not a frame that was bought
    assert web.status_code == 201 and member(client)['state'] == 'none'

    assert activate(client, 'AF-M-1')['membership_started'] is True
    now, after = time.time(), member(client)
    assert after['state'] == 'active' and after['entitled'] is True and after['frames'] == 1 and after['included_days'] == 365
    assert abs(after['member_until'] - (now + 365 * DAY)) < 60 and after['days_left'] == 365 and abs(after['member_since'] - now) < 60
    assert [(e['kind'], e['days'], e['reference']) for e in after['events']] == [('activation', 365, 'AF-M-1')]
    assert client.get(f'{V1}/auth/me').json()['membership']['state'] == 'active'
    with main.db() as conn:
        assert conn.execute("SELECT COUNT(*) FROM audit_log WHERE action='membership.activated'").fetchone()[0] == 1


def test_included_membership_does_not_stack_or_repeat(client):
    activate(client, 'AF-M-1')
    set_until(client, time.time() + 100 * DAY)                       # 265 days later...
    assert activate(client, 'AF-M-2', 'Study')['membership_started'] is True
    assert member(client)['days_left'] == 365                        # a second frame brings a fresh year, not a second one on top
    set_until(client, time.time() + 500 * DAY)
    activate(client, 'AF-M-3', 'Hall')
    assert member(client)['days_left'] == 500                        # and never shortens a longer membership

    # Taking a frame off and setting it up again (here or in another home) does not grant its membership twice.
    assert client.post(f'{V1}/devices/AF-M-1/unpair').status_code == 200
    other = fresh()
    r = other.post(f'{V1}/auth/setup', json={'email': 'second@example.com', 'name': 'Second', 'password': PASSWORD, 'workspace_name': 'Second home'})
    assert r.status_code == 201
    code = other.post(f'{V1}/devices/AF-M-1/pairing', headers={'Authorization': 'Bearer nope'})
    assert code.status_code == 401
    with main.db() as conn:                                          # the frame shows a new code after unpairing
        conn.execute('UPDATE devices SET pair_hash=?, pair_expires=? WHERE id=?', (main.digest('424242'), time.time() + 600, 'AF-M-1'))
    paired = other.post(f'{V1}/devices/pair', json={'pair_code': '424242', 'device_name': 'Second hand'})
    assert paired.status_code == 200 and paired.json()['membership_started'] is False
    assert other.get(f'{V1}/membership').json()['state'] == 'none'


def test_setting_up_with_a_frame_code_makes_a_member(client):
    visitor = fresh()
    r = visitor.post(f'{V1}/auth/setup', json={'email': 'li@example.com', 'name': 'Li Na', 'password': PASSWORD, 'workspace_name': "Li Na's home",
                                               'pair_code': new_frame(client, 'AF-M-9'), 'device_name': 'Living room'})
    assert r.status_code == 201 and r.json()['membership_started'] is True
    me = visitor.get(f'{V1}/auth/me').json()
    assert me['entities'] == ['member'] and me['membership']['state'] == 'active'
    assert visitor.get(f'{V1}/auth/status').json()['entities'] == ['member']


def test_admin_setting_changes_what_a_new_frame_includes(client):
    assert client.put(f'{V1}/admin/settings', json={'membership_included_days': 30}).json()['membership_included_days']['value'] == 30
    assert client.get(f'{V1}/membership/plans').json()['included_days'] == 30
    activate(client, 'AF-M-1')
    assert member(client)['days_left'] == 30 and member(client)['state'] == 'expiring'
    assert client.put(f'{V1}/admin/settings', json={'membership_included_days': 0}).status_code == 200
    other = fresh()
    other.post(f'{V1}/auth/setup', json={'email': 'second@example.com', 'name': 'Second', 'password': PASSWORD, 'workspace_name': 'Second home'})
    assert activate(other, 'AF-M-2')['membership_started'] is False and other.get(f'{V1}/membership').json()['state'] == 'none'
    assert client.delete(f'{V1}/admin/settings/membership_included_days').json()['membership_included_days']['value'] == 365


def test_members_works_need_membership_everything_else_keeps_working(client, tmp_path):
    work_id, _painter = published_work(client)
    activate(client, 'AF-M-1')
    listed = {a['id']: a for a in client.get(f'{V1}/artworks').json()}
    assert listed[work_id]['premium'] is True and listed['art_01']['premium'] is False

    assert client.post(f'{V1}/devices/push', json={'device_id': 'AF-M-1', 'artwork_id': work_id}).status_code == 202
    set_until(client, time.time() - 2 * DAY)                         # ended two days ago: still within the week of grace
    assert member(client)['state'] == 'grace' and member(client)['entitled'] is True and member(client)['grace_until'] > time.time()
    assert client.post(f'{V1}/devices/push', json={'device_id': 'AF-M-1', 'artwork_id': work_id}).status_code == 202

    set_until(client, time.time() - 30 * DAY)
    assert member(client)['state'] == 'expired' and member(client)['entitled'] is False
    refused = client.post(f'{V1}/devices/push', json={'device_id': 'AF-M-1', 'artwork_id': work_id})
    assert refused.status_code == 402 and refused.json()['detail'] == 'membership_required'
    mixed = client.post(f'{V1}/playlists/push', json={'device_id': 'AF-M-1', 'artwork_ids': ['art_01', work_id]})
    assert mixed.status_code == 402
    # The samples and the home's own uploads are not members' works.
    assert client.post(f'{V1}/devices/push', json={'device_id': 'AF-M-1', 'artwork_id': 'art_01'}).status_code == 202
    assert client.get(f'{V1}/artworks').status_code == 200 and client.get(f'{V1}/devices').status_code == 200
    # A saved playlist with a members' work is kept, and refused frame by frame when deployed.
    saved = client.post(f'{V1}/saved-playlists', json={'name': 'Mix', 'artwork_ids': ['art_02', work_id]})
    assert saved.status_code in (200, 201), saved.text
    deployed = client.post(f'{V1}/deployments', json={'device_ids': ['AF-M-1'], 'playlist_id': saved.json()['id'], 'playlist_version': saved.json()['version']})
    assert deployed.json()['results'][0]['error'] == 'membership_required'


def test_renewal_is_requested_by_the_member_and_confirmed_by_an_administrator(client, other):
    activate(other, 'AF-M-1')
    until = other.get(f'{V1}/membership').json()['member_until']
    plans = {p['id']: p for p in other.get(f'{V1}/membership').json()['plans']}
    assert set(plans) == {'plan_month', 'plan_year'} and plans['plan_year']['days'] == 365

    assert other.post(f'{V1}/membership/renewals', json={'plan_id': 'nope'}).status_code == 404
    request = other.post(f'{V1}/membership/renewals', json={'plan_id': 'plan_year', 'note': 'Paid by transfer'})
    assert request.status_code == 201, request.text
    renewal = request.json()
    assert renewal['status'] == 'pending' and renewal['days'] == 365 and renewal['price_cents'] == 49900 and renewal['number'].startswith('M')
    assert 'user_id' not in renewal
    assert other.post(f'{V1}/membership/renewals', json={'plan_id': 'plan_month'}).json()['detail'] == 'renewal_pending'
    assert other.get(f'{V1}/membership').json()['member_until'] == until            # nothing changes until it is confirmed

    queue = client.get(f'{V1}/admin/member-renewals').json()
    assert queue['counts']['pending'] == 1 and queue['items'][0]['home'] == 'Other gallery' and queue['items'][0]['requester_email'] == 'other@example.com'
    assert client.get(f'{V1}/admin/overview').json()['pending_renewals'] == 1
    assert client.post(f"{V1}/admin/member-renewals/{renewal['id']}/confirm", json={'payment_reference': '  '}).status_code == 422
    confirmed = client.post(f"{V1}/admin/member-renewals/{renewal['id']}/confirm", json={'payment_reference': 'WX-20261219-01'})
    assert confirmed.status_code == 200 and confirmed.json()['status'] == 'confirmed'
    assert abs(confirmed.json()['period_start'] - until) < 1 and abs(confirmed.json()['period_end'] - (until + 365 * DAY)) < 1
    assert client.post(f"{V1}/admin/member-renewals/{renewal['id']}/confirm", json={'payment_reference': 'again'}).json()['detail'] == 'renewal_locked'

    after = other.get(f'{V1}/membership').json()
    assert abs(after['member_until'] - (until + 365 * DAY)) < 1 and after['days_left'] == 730     # added to what was left
    assert after['renewals'][0]['status'] == 'confirmed' and after['renewals'][0]['payment_reference'] == 'WX-20261219-01'
    assert [e['kind'] for e in after['events']] == ['renewal', 'activation']
    assert client.get(f'{V1}/admin/member-renewals', params={'status': 'confirmed'}).json()['confirmed_cents'] == 49900


def test_renewal_after_the_end_counts_from_the_day_it_is_confirmed(client, other):
    activate(other, 'AF-M-1')
    set_until(other, time.time() - 90 * DAY)
    renewal = other.post(f'{V1}/membership/renewals', json={'plan_id': 'plan_month'}).json()
    assert client.post(f"{V1}/admin/member-renewals/{renewal['id']}/confirm", json={'payment_reference': 'cash'}).status_code == 200
    after = other.get(f'{V1}/membership').json()
    assert after['state'] == 'expiring' and after['days_left'] == 30


def test_requests_can_be_cancelled_or_rejected(client, other):
    activate(other, 'AF-M-1')
    until = other.get(f'{V1}/membership').json()['member_until']
    first = other.post(f'{V1}/membership/renewals', json={'plan_id': 'plan_month'}).json()
    assert other.post(f"{V1}/membership/renewals/{first['id']}/cancel").json()['status'] == 'cancelled'
    assert other.post(f"{V1}/membership/renewals/{first['id']}/cancel").json()['detail'] == 'renewal_locked'
    assert client.post(f"{V1}/admin/member-renewals/{first['id']}/confirm", json={'payment_reference': 'x'}).json()['detail'] == 'renewal_locked'

    second = other.post(f'{V1}/membership/renewals', json={'plan_id': 'plan_month'}).json()
    assert client.post(f"{V1}/admin/member-renewals/{second['id']}/reject", json={'admin_note': ' '}).status_code == 422
    rejected = client.post(f"{V1}/admin/member-renewals/{second['id']}/reject", json={'admin_note': 'No payment received'})
    assert rejected.json()['status'] == 'rejected'
    mine = other.get(f'{V1}/membership').json()
    assert mine['member_until'] == until and mine['renewals'][0]['admin_note'] == 'No payment received'
    # Someone else's request cannot be touched from another home.
    assert client.post(f"{V1}/membership/renewals/{second['id']}/cancel").status_code == 404


def test_only_the_homes_owner_or_admin_renews(client):
    activate(client, 'AF-M-1')
    editor = invite(client, 'editor@example.com', 'editor')
    assert editor.get(f'{V1}/membership').json()['can_renew'] is False
    assert editor.post(f'{V1}/membership/renewals', json={'plan_id': 'plan_month'}).json()['detail'] == 'insufficient_role'
    assert client.get(f'{V1}/membership').json()['can_renew'] is True


def test_administrator_adjusts_and_lists_members(client, other):
    activate(client, 'AF-M-1')
    assert client.post(f'{V1}/admin/memberships/{other.workspace_id}/adjust', json={'days': -5, 'note': 'x'}).json()['detail'] == 'not_a_member'
    assert client.post(f'{V1}/admin/memberships/{other.workspace_id}/adjust', json={'days': 0, 'note': 'x'}).status_code == 422
    assert client.post(f'{V1}/admin/memberships/{other.workspace_id}/adjust', json={'days': 10, 'note': ''}).status_code == 422
    gift = client.post(f'{V1}/admin/memberships/{other.workspace_id}/adjust', json={'days': 10, 'note': 'Pilot gift'})
    assert gift.status_code == 200 and gift.json()['state'] == 'expiring' and gift.json()['days_left'] == 10
    assert other.get(f'{V1}/membership').json()['events'][0]['kind'] == 'adjustment'
    shorter = client.post(f'{V1}/admin/memberships/{other.workspace_id}/adjust', json={'days': -20, 'note': 'Refunded'})
    assert shorter.json()['state'] == 'expired'

    listing = client.get(f'{V1}/admin/memberships').json()
    assert listing['total'] == 2 and listing['counts'] == {'none': 0, 'active': 1, 'expiring': 0, 'grace': 0, 'expired': 1}
    assert [m['name'] for m in client.get(f'{V1}/admin/memberships', params={'state': 'expired'}).json()['items']] == ['Other gallery']
    assert [m['owner_email'] for m in client.get(f'{V1}/admin/memberships', params={'q': 'OTHER@'}).json()['items']] == ['other@example.com']
    detail = client.get(f'{V1}/admin/memberships/{other.workspace_id}').json()
    assert [(e['kind'], e['days'], e['note'], e['actor_email']) for e in detail['events']] == [
        ('adjustment', -20, 'Refunded', 'owner@example.com'), ('adjustment', 10, 'Pilot gift', 'owner@example.com')]
    assert client.get(f'{V1}/admin/memberships/ws_missing').status_code == 404
    overview = client.get(f'{V1}/admin/overview').json()
    assert overview['members'] == 1 and overview['members_expiring'] == 0
    # A member cannot give themselves days.
    assert other.post(f'{V1}/admin/memberships/{other.workspace_id}/adjust', json={'days': 365, 'note': 'me'}).status_code == 403


def test_plans_are_managed_by_administrators_and_listed_publicly(client, other):
    public = TestClient(main.app)
    assert [p['id'] for p in public.get(f'{V1}/membership/plans').json()['items']] == ['plan_month', 'plan_year']
    plan = {'name_zh': '季度会员', 'name_en': 'Quarterly', 'days': 90, 'price_cents': 7900, 'sort': 1}
    created = client.post(f'{V1}/admin/member-plans', json=plan)
    assert created.status_code == 201 and created.json()['active'] is True
    plan_id = created.json()['id']
    assert client.post(f'{V1}/admin/member-plans', json={**plan, 'days': 0}).status_code == 422
    assert client.post(f'{V1}/admin/member-plans', json={**plan, 'name_zh': ' '}).status_code == 422
    hidden = client.put(f'{V1}/admin/member-plans/{plan_id}', json={**plan, 'price_cents': 8900, 'active': False})
    assert hidden.json()['price_cents'] == 8900 and hidden.json()['active'] is False
    assert plan_id not in [p['id'] for p in public.get(f'{V1}/membership/plans').json()['items']]
    assert other.post(f'{V1}/membership/renewals', json={'plan_id': plan_id}).status_code == 404       # hidden plans cannot be requested
    assert len(client.get(f'{V1}/admin/member-plans').json()['items']) == 3
    assert client.delete(f'{V1}/admin/member-plans/{plan_id}').status_code == 200
    assert client.delete(f'{V1}/admin/member-plans/{plan_id}').status_code == 404
    assert other.post(f'{V1}/admin/member-plans', json=plan).status_code == 403
    assert other.get(f'{V1}/admin/memberships').status_code == 403 and other.get(f'{V1}/admin/member-renewals').status_code == 403


def test_payment_instructions_reach_the_member(client):
    client.put(f'{V1}/admin/settings', json={'membership_payment_note_zh': ' 转账后请备注续期单号 ', 'membership_payment_note_en': 'Quote the request number'})
    assert client.get(f'{V1}/membership').json()['payment_note'] == {'zh': '转账后请备注续期单号', 'en': 'Quote the request number'}


def test_state_boundaries():
    now = 1_000_000.0
    assert membership.state_of(None, now, 7) == 'none'
    assert membership.state_of(now + 31 * DAY, now, 7) == 'active'
    assert membership.state_of(now + 30 * DAY, now, 7) == 'expiring'
    assert membership.state_of(now - 6 * DAY, now, 7) == 'grace'
    assert membership.state_of(now - 7 * DAY, now, 7) == 'expired'
    assert membership.state_of(now - 1, now, 0) == 'expired'


def test_no_account_no_membership():
    anon = TestClient(main.app)
    anon.headers.update(CSRF)
    with anon:
        assert anon.get(f'{V1}/membership').status_code == 401
        assert anon.post(f'{V1}/membership/renewals', json={'plan_id': 'plan_month'}).status_code == 401
