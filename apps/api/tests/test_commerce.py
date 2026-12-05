import json
import time
from uuid import uuid4

from fastapi.testclient import TestClient
import pytest

from apps.api.app import commerce, main


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(main, 'DB_PATH', tmp_path / 'commerce.db')
    monkeypatch.setattr(main, 'MEDIA_DIR', tmp_path / 'media')
    with TestClient(main.app) as test:
        yield test


def order(client, kind, product, buyer='workspace', **fields):
    return client.post('/api/commerce/orders', json={'buyer': buyer, 'request_key': str(uuid4()), 'kind': kind, 'product': product, **fields})


def confirm(client, order_id, buyer='workspace'):
    return client.post(f'/api/commerce/orders/{order_id}/confirm-test', json={'buyer': buyer})


def topup(client, buyer='workspace'):
    created = order(client, 'topup', 'test_credits_250', buyer).json()
    assert confirm(client, created['id'], buyer).json()['status'] == 'paid'
    return created


def totals(client, buyer='workspace'):
    return client.get('/api/commerce/dashboard', params={'buyer': buyer}).json()


def test_checkout_idempotency_signature_and_refund(client):
    payload = {'buyer': 'workspace', 'request_key': str(uuid4()), 'kind': 'topup', 'product': 'test_credits_250'}
    first = client.post('/api/commerce/orders', json=payload).json()
    same = client.post('/api/commerce/orders', json=payload).json()
    assert same['id'] == first['id'] and totals(client)['balance'] == 0
    assert client.post('/api/commerce/sandbox/webhook', json={}, headers={'X-Sandbox-Signature': '0'*64}).status_code == 401
    assert confirm(client, first['id'], 'guest').status_code == 404
    for _ in range(2):
        assert confirm(client, first['id']).json()['status'] == 'paid'
    assert totals(client)['balance'] == 250
    for _ in range(2):
        assert client.post(f"/api/commerce/orders/{first['id']}/refund-test", json={}).json()['status'] == 'refunded'
    assert confirm(client, first['id']).json()['status'] == 'refunded'
    assert totals(client)['balance'] == 0
    with main.db() as conn:
        assert conn.execute('SELECT COUNT(*) FROM commerce_transfers').fetchone()[0] == 2
        assert not conn.execute('SELECT 1 FROM commerce_entries GROUP BY transfer_id HAVING SUM(amount) != 0').fetchone()


def test_exclusive_reservation_holder_sharing_and_grant_preservation(client):
    topup(client)
    topup(client, 'guest')
    ownership = order(client, 'rights', 'price_license', right_type='ownership').json()
    assert order(client, 'rights', 'price_license', 'guest', right_type='display').json()['detail'] == 'billingRightsConflict'
    assert confirm(client, ownership['id']).json()['status'] == 'paid'
    assert totals(client)['balance'] == 50
    assert order(client, 'rights', 'price_license', 'guest', right_type='display').status_code == 409
    sharing = f"/api/commerce/grants/{ownership['id']}/sharing"
    assert client.patch(sharing, json={'buyer': 'guest', 'price': 60}).status_code == 409
    assert client.patch(sharing, json={'price': 60}).status_code == 200
    resale = order(client, 'rights', 'price_license', 'guest', right_type='display').json()
    assert resale['quote']['seller'] == 'workspace'
    assert confirm(client, resale['id'], 'guest').json()['status'] == 'paid'
    assert client.patch(sharing, json={'price': None}).status_code == 200
    assert totals(client, 'guest')['grants'][0]['revoked'] == 0
    assert {row['account']: row['amount'] for row in totals(client)['earnings']} == {'royalty:studio': 146, 'royalty:workspace': 36}
    assert client.post(f"/api/commerce/orders/{ownership['id']}/refund-test", json={}).status_code == 409


def test_expired_reservation_does_not_award_rights_or_block_other_buyers(client):
    topup(client)
    original = order(client, 'rights', 'price_license', right_type='exclusive').json()
    with main.db() as conn:
        conn.execute('UPDATE commerce_orders SET expires_at=0 WHERE id=?', (original['id'],))
    assert confirm(client, original['id']).json()['status'] == 'expired'
    assert not totals(client)['grants']
    assert order(client, 'rights', 'price_license', 'guest', right_type='display').status_code == 201


def test_plan_seats_and_metered_playback_replay(client):
    topup(client)
    plan = order(client, 'plan', 'home_month').json()
    assert confirm(client, plan['id']).json()['status'] == 'paid'
    registration = client.post('/api/devices/register', json={'device_sn': 'PHASE-3-DEVICE'}, headers={'X-Bootstrap-Token': main.BOOTSTRAP_TOKEN}).json()
    device_id = registration['device_id']
    assert client.post('/api/devices/pair', json={'pair_code': registration['pair_code'], 'device_name': 'Commerce QA'}).status_code == 200
    assert client.post('/api/devices/push', json={'device_id': device_id, 'artwork_id': 'price_time'}).json()['detail'] == 'billingOnlineRequired'
    with client.websocket_connect('/ws/device/' + device_id, headers={'Authorization': 'Bearer ' + registration['device_token']}) as ws:
        def sync():
            ws.send_json({'type': 'heartbeat', 'capabilities': ['billing_v1']})
            ws.receive_json()
        sync()
        assert client.post('/api/devices/push', json={'device_id': device_id, 'artwork_id': 'price_plan'}).json()['detail'] == 'billingSeatsUnavailable'
        assert client.put('/api/commerce/seats', json={'device_ids': [device_id]}).status_code == 200
        for asset in ('price_plan', 'price_time', 'price_play'):
            pushed = client.post('/api/devices/push', json={'device_id': device_id, 'artwork_id': asset})
            assert pushed.status_code == 202, pushed.text
            manifest = ws.receive_json()
            command_id = manifest['command_id']
            assert manifest['access_until'] > time.time() and manifest['billing_tick'] == 10
            ws.send_json({'type': 'ack', 'command_id': command_id, 'status': 'applied'}); sync()
            with main.db() as conn:
                conn.execute('UPDATE commands SET acknowledged_at=? WHERE id=?', (time.time()-40, command_id))
            prior = int(time.time() // commerce.TICK) - 1
            for bucket in (prior, prior, prior-1):
                ws.send_json({'type': 'billing_tick', 'command_id': command_id, 'artwork_id': asset, 'bucket': bucket})
            sync()
            assert len([item for item in totals(client)['usage'] if item['command_id'] == command_id]) == 2
        free = client.post('/api/devices/push', json={'device_id': device_id, 'artwork_id': 'art_05'})
        assert free.status_code == 202
        message = ws.receive_json()
        assert 'access_until' not in message
        ws.send_json({'type': 'ack', 'command_id': message['command_id'], 'status': 'applied'}); sync()
    data = totals(client)
    assert data['balance'] == 250 - 60 - 4 - 5
    assert sum(item['charged'] for item in data['usage']) == 9
    assert client.post(f"/api/commerce/orders/{plan['id']}/refund-test", json={}).status_code == 409
    with main.db() as conn:
        conn.execute('UPDATE commerce_subscriptions SET ends_at=0 WHERE order_id=?', (plan['id'],))
    assert client.post('/api/commerce/subscription-pools/settle-test').json() == {'settled': 1}
    assert client.post('/api/commerce/subscription-pools/settle-test').json() == {'settled': 0}
    assert totals(client)['earnings'][0]['amount'] == 47
