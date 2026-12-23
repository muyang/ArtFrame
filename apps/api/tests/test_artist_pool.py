"""Artist revenue pool dry-runs: new-member funding, v3 artists, cent-exact shares and exclusions."""
import time
from datetime import datetime

from apps.api.app import artist_pool, main
from test_artist_insights import frame_showing, play, published
from test_portals import V1, artist_client, sign_agreement, upload_work

V3 = {'title_zh': 'Miowl 艺术家协议（第三版）', 'title_en': 'Miowl Artist Agreement, third edition',
      'body_zh': '第三版正文：新会员净收入的40%进入艺术家池。' * 2,
      'body_en': 'Third edition: 40% of new-member net membership revenue goes into the artist pool.' * 2}
PERIOD = datetime.now().strftime('%Y-%m')


def _publish_v3(client):
    response = client.post(f'{V1}/admin/agreement', json=V3)
    assert response.status_code == 201, response.text


def _pay_membership(admin, member, plan='plan_month'):
    request = member.post(f'{V1}/membership/renewals', json={'plan_id': plan}).json()
    assert admin.post(f"{V1}/admin/member-renewals/{request['id']}/confirm", json={'payment_reference': 'PAY-POOL'}).status_code == 200


def _show(owner, artist, work):
    creds, command = frame_showing(owner, [work['id']], sn='POOL-001')
    play(owner, creds, command, [{'artwork_id': work['id'], 'duration_seconds': 420}])


def test_v3_signed_artist_receives_the_pool_from_v3_member_revenue(client, other):
    with main.db() as conn:
        assert conn.execute('SELECT revenue_rules FROM workspaces WHERE id=?', (other.workspace_id,)).fetchone()['revenue_rules'] == 'v3'
    _publish_v3(client)
    painter = artist_client(signed=False)
    sign_agreement(painter)
    work = published(client, painter, 'Pool work')
    _pay_membership(client, other)
    _show(other, painter, work)
    created = client.post(f'{V1}/admin/artist-pool/runs', json={'period': PERIOD, 'cohort': 'v3', 'rate_percent': 40,
                                                               'payment_fee_percent': 0, 'tax_percent': 0})
    assert created.status_code == 201, created.text
    data = created.json()
    run = data['run']
    assert (run['gross_cents'], run['refunds_cents'], run['fees_cents'], run['tax_cents'], run['net_cents']) == (4900, 0, 0, 0, 4900)
    assert run['pool_cents'] == 1960 and run['allocated_cents'] == 1960 and run['unallocated_cents'] == 0
    assert run['eligible_artists'] == 1 and run['total_seconds'] == 420 and run['note'] == ''
    allocation = data['allocations'][0]
    assert allocation['artist_user_id'] == painter.get(f'{V1}/auth/me').json()['user']['id']
    assert allocation['display_seconds'] == 420 and allocation['share_cents'] == 1960 and allocation['v3_signed'] == 1
    got = client.get(f"{V1}/admin/artist-pool/runs/{run['id']}").json()
    assert got['run']['id'] == run['id'] and got['allocations'][0]['share_cents'] == 1960
    csv = client.get(f"{V1}/admin/artist-pool/runs/{run['id']}/csv").text
    assert 'Pool work' not in csv and '1960' in csv
    assert other.post(f'{V1}/admin/artist-pool/runs', json={'period': PERIOD}).status_code == 403
    assert client.get(f'{V1}/admin/artist-pool/runs').json()['context']['v3_signed'] == 1


def test_legacy_membership_payments_do_not_fund_the_pool(client, other):
    with main.db() as conn:
        conn.execute("UPDATE workspaces SET revenue_rules='legacy' WHERE id=?", (other.workspace_id,))
    _pay_membership(client, other)
    created = client.post(f'{V1}/admin/artist-pool/runs', json={'period': PERIOD, 'cohort': 'simulation'})
    assert created.status_code == 201 and created.json()['run']['gross_cents'] == 0
    assert created.json()['run']['pool_cents'] == 0


def test_v3_cohort_without_signed_artists_leaves_the_pool_unallocated(client, other):
    _pay_membership(client, other)
    created = client.post(f'{V1}/admin/artist-pool/runs', json={'period': PERIOD, 'cohort': 'v3'})
    assert created.status_code == 201
    run = created.json()['run']
    assert run['pool_cents'] == 1960 and run['allocated_cents'] == 0 and run['unallocated_cents'] == 1960
    assert run['eligible_artists'] == 0 and run['note'] == 'no_eligible_artists'
    assert created.json()['allocations'] == []
    assert client.get(f"{V1}/admin/artist-pool/runs/{run['id']}").json()['allocations'] == []


def test_a_signed_artist_with_no_display_explains_zero_income(client, other):
    _publish_v3(client)
    painter = artist_client(signed=False)
    sign_agreement(painter)
    _pay_membership(client, other)
    created = client.post(f'{V1}/admin/artist-pool/runs', json={'period': PERIOD, 'cohort': 'v3'})
    run = created.json()['run']
    assert run['eligible_artists'] == 1 and run['total_seconds'] == 0 and run['allocated_cents'] == 0
    assert run['unallocated_cents'] == 1960 and run['note'] == 'no_valid_display'
    row = created.json()['allocations'][0]
    assert row['display_seconds'] == 0 and row['share_cents'] == 0 and row['note'] == 'no_valid_display'


def test_cent_exact_allocation_uses_largest_remainders():
    eligible = [{'user_id': 'a', 'display_name': 'A', 'email': 'a@example.com', 'v3_signed': 1},
                {'user_id': 'b', 'display_name': 'B', 'email': 'b@example.com', 'v3_signed': 1},
                {'user_id': 'c', 'display_name': 'C', 'email': 'c@example.com', 'v3_signed': 1}]
    rows, total, unallocated = artist_pool._allocate(100, eligible, {
        'a': {'seconds': 1, 'plays': 1}, 'b': {'seconds': 1, 'plays': 1}, 'c': {'seconds': 1, 'plays': 1}})
    assert total == 3 and unallocated == 0 and sum(row['share_cents'] for row in rows) == 100
    assert sorted(row['share_cents'] for row in rows) == [33, 33, 34]
    rows, total, unallocated = artist_pool._allocate(100, eligible, {'a': {'seconds': 1, 'plays': 1},
                                                                   'b': {'seconds': 2, 'plays': 1}, 'c': {'seconds': 0, 'plays': 0}})
    assert sum(row['share_cents'] for row in rows) == 100 and unallocated == 0 and total == 3
    assert next(row for row in rows if row['artist_user_id'] == 'c')['note'] == 'no_valid_display'


def test_pool_funding_is_net_of_refunds_and_charged_fees(client, other):
    _pay_membership(client, other)
    order = next(row for row in client.get(f'{V1}/admin/billing/orders').json()['items'] if row['product'] == 'membership')
    assert client.post(f"{V1}/admin/billing/orders/{order['id']}/refund", json={'reason': 'Pool refund test', 'remove_membership_days': True}).status_code == 200
    created = client.post(f'{V1}/admin/artist-pool/runs', json={'period': PERIOD, 'cohort': 'simulation', 'rate_percent': 40,
                                                               'payment_fee_percent': 3, 'tax_percent': 6})
    run = created.json()['run']
    assert run['gross_cents'] == 4900 and run['refunds_cents'] == 4900
    assert run['fees_cents'] == 147 and run['tax_cents'] == 294
    assert run['net_cents'] == 4900 - 4900 - 147 - 294 and run['pool_cents'] == 0
