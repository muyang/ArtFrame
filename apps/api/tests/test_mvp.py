import time
import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect
from apps.api.app import main




def register(client, sn='TEST-001'):
    response = client.post('/api/devices/register', headers={'X-Bootstrap-Token': main.BOOTSTRAP_TOKEN}, json={'device_sn': sn})
    assert response.status_code == 201
    return response.json()


def bind(client, credentials):
    response = client.post('/api/devices/pair', json={'pair_code': credentials['pair_code'], 'device_name': 'Living room'})
    assert response.status_code == 200


def connect(client, credentials):
    return client.websocket_connect('/ws/device/' + credentials['device_id'], headers={'Authorization': 'Bearer ' + credentials['device_token']})


def push(client, sn='TEST-001', artwork='art_01'):
    return client.post('/api/devices/push', json={'device_id': sn, 'artwork_id': artwork})


def test_registration_authentication_and_no_secret_disclosure(client):
    assert client.post('/api/devices/register', json={'device_sn': 'TEST-001'}).status_code == 401
    creds = register(client)
    assert client.post('/api/devices/register', headers={'X-Bootstrap-Token': main.BOOTSTRAP_TOKEN}, json={'device_sn': 'TEST-001'}).status_code == 409
    assert client.get('/api/devices').json() == []  # unpaired frames belong to no workspace yet
    with pytest.raises(WebSocketDisconnect):
        with client.websocket_connect('/ws/device/TEST-001') as ws:  # no header: first message must authenticate
            ws.send_json({'type': 'heartbeat'})
            ws.receive_json()
    assert client.post('/api/devices/TEST-001/pairing').status_code == 401
    assert len(creds['device_token']) > 30


def test_pair_expiry_one_time_and_validation(client):
    creds = register(client)
    assert client.post('/api/devices/pair', json={'pair_code': 'abc', 'device_name': 'Frame'}).status_code == 422
    assert client.post('/api/devices/pair', json={'pair_code': creds['pair_code'], 'device_name': '  '}).status_code == 422
    with main.db() as conn:
        conn.execute('UPDATE devices SET pair_expires=?', (time.time()-1,))
    assert client.post('/api/devices/pair', json={'pair_code': creds['pair_code'], 'device_name': 'Frame'}).status_code == 404
    renewed = client.post('/api/devices/TEST-001/pairing', headers={'Authorization': 'Bearer ' + creds['device_token']}, json={}).json()
    creds['pair_code'] = renewed['pair_code']
    bind(client, creds)
    device = client.get('/api/devices').json()[0]
    assert not device['is_online']
    assert not {'pair_code', 'token_hash', 'pair_hash', 'device_token', 'workspace_id'} & device.keys()
    assert client.post('/api/devices/pair', json={'pair_code': creds['pair_code'], 'device_name': 'Again'}).status_code == 404


def test_push_rejects_unknown_or_unbound_devices_and_artworks(client):
    assert push(client).status_code == 404
    creds = register(client)
    assert push(client).status_code == 404  # unbound frames are invisible to every workspace
    bind(client, creds)
    assert push(client, artwork='missing').status_code == 404
    assert client.get('/api/commands').json() == []


def test_offline_queue_redelivery_ack_and_disconnect(client):
    creds = register(client); bind(client, creds)
    response = push(client)
    assert response.status_code == 202 and response.json()['status'] == 'queued'
    command_id = response.json()['command_id']
    with connect(client, creds) as ws:
        message = ws.receive_json()
        assert message['command_id'] == command_id
        assert client.get('/api/devices').json()[0]['is_online']
        ws.send_json({'type': 'ack', 'command_id': command_id, 'status': 'applied'})
        ws.send_json({'type': 'heartbeat', 'current_artwork_id': 'art_01'})
        assert ws.receive_json()['type'] == 'heartbeat_ack'
        assert client.get('/api/commands').json()[0]['status'] == 'applied'
        assert client.get('/api/devices').json()[0]['current_artwork_id'] == 'art_01'
    assert not client.get('/api/devices').json()[0]['is_online']
    # Applied work is not replayed; heartbeat must be the first response.
    with connect(client, creds) as ws:
        ws.send_json({'type': 'heartbeat'})
        assert ws.receive_json()['type'] == 'heartbeat_ack'


def test_new_desired_state_supersedes_older_offline_work(client):
    creds = register(client); bind(client, creds)
    older = push(client).json()['command_id']
    newer = push(client, artwork='art_02').json()['command_id']
    with connect(client, creds) as ws:
        message = ws.receive_json()
        assert message['command_id'] == newer
        ws.send_json({'type': 'ack', 'command_id': older, 'status': 'applied'})
        ws.send_json({'type': 'heartbeat'})
        ws.receive_json()
        rows = {r['id']: r for r in client.get('/api/commands').json()}
        assert rows[older]['status'] == 'superseded'
        assert rows[newer]['status'] == 'sent'


def test_retry_and_duplicate_ack_are_idempotent(client):
    creds = register(client); bind(client, creds)
    command = push(client).json()['command_id']
    with connect(client, creds) as ws:
        ws.receive_json()
        with main.db() as conn:
            conn.execute('UPDATE commands SET last_sent=? WHERE id=?', (time.time()-6, command))
        client.portal.call(main.dispatch, creds['device_id'])
        assert ws.receive_json()['command_id'] == command
        ws.send_json({'type': 'ack', 'command_id': command, 'status': 'applied'})
        ws.send_json({'type': 'ack', 'command_id': command, 'status': 'failed'})
        ws.send_json({'type': 'heartbeat'})
        ws.receive_json()
        row = client.get('/api/commands').json()[0]
        assert row['status'] == 'applied' and row['attempts'] == 2


def test_device_cannot_acknowledge_another_devices_command(client):
    first = register(client); bind(client, first)
    second = register(client, 'TEST-002'); bind(client, second)
    command = push(client).json()['command_id']
    with connect(client, second) as ws:
        ws.send_json({'type': 'ack', 'command_id': command, 'status': 'applied'})
        ws.send_json({'type': 'heartbeat'})
        ws.receive_json()
    assert client.get('/api/commands').json()[0]['status'] == 'queued'


def test_playlist_validation_and_metering_deduplication(client):
    creds = register(client); bind(client, creds)
    assert client.post('/api/playlists/push', json={'device_id': 'TEST-001', 'artwork_ids': [], 'interval_seconds': 1}).status_code == 422
    response = client.post('/api/playlists/push', json={'device_id': 'TEST-001', 'artwork_ids': ['art_01','art_02'], 'interval_seconds': 10})
    command = response.json()['command_id']
    with connect(client, creds) as ws:
        assert len(ws.receive_json()['artworks']) == 2
        ws.send_json({'type': 'ack', 'command_id': command, 'status': 'applied'})
        event = {'type': 'playback', 'command_id': command, 'event_id': 'once', 'artwork_id': 'art_01', 'duration_seconds': 10}
        ws.send_json(event); ws.send_json(event)
        ws.send_json({**event, 'event_id': 'invalid', 'artwork_id': 'art_07'})
        ws.send_json({'type': 'heartbeat'})
        ws.receive_json()
    rows = client.get('/api/playback-events').json()
    assert len(rows) == 1 and rows[0]['billable'] == 0


def test_database_survives_application_restart(client):
    creds = register(client); bind(client, creds); push(client)
    # Same file, a fresh application lifecycle; no in-memory fixture state.
    with TestClient(main.app, cookies=client.cookies) as restarted:
        assert restarted.get('/api/devices').json()[0]['is_bound']
        assert restarted.get('/api/commands').json()[0]['status'] == 'queued'


def test_expired_commands_are_not_delivered(client):
    creds = register(client); bind(client, creds); push(client)
    with main.db() as conn:
        conn.execute('UPDATE commands SET expires_at=?', (time.time()-1,))
    with connect(client, creds) as ws:
        ws.send_json({'type': 'heartbeat'}); assert ws.receive_json()['type'] == 'heartbeat_ack'
    assert client.get('/api/commands').json()[0]['status'] == 'expired'


def test_catalog_filters_local_media_and_device_settings(client):
    assert len(client.get('/api/artworks').json()) == 7
    assert len(client.get('/api/artworks?category=guofeng').json()) == 1
    assert len(client.get('/api/artworks?q=forest').json()) == 1
    assert client.get('/api/artworks?category=missing').status_code == 422
    assert client.get('/media/art_01.svg').status_code == 200
    creds = register(client); bind(client, creds)
    assert client.patch('/api/devices/TEST-001', json={'name': 'Gallery', 'group_name': 'Room A'}).status_code == 200
    assert client.get('/api/devices').json()[0]['name'] == 'Gallery'
    assert client.patch('/api/devices/TEST-001', json={'name': '  '}).status_code == 422
