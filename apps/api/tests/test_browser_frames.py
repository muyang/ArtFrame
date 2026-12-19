"""Browser frames: any web browser (test tab, old phone, tablet, TV) acting as a frame."""
import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from apps.api.app import main
from conftest import invite

V1 = '/api/v1'


def create(client, name='Test tab', orientation='portrait'):
    r = client.post(f'{V1}/devices/browser', json={'name': name, 'orientation': orientation})
    assert r.status_code == 201, r.text
    return r.json()


def connect(client, frame):
    return client.websocket_connect(f"/ws/device/{frame['device_id']}")


def test_create_is_bound_at_once_and_admin_only(client):
    frame = create(client)
    assert frame['device_id'].startswith('WEB-') and len(frame['device_token']) > 30
    devices = {d['id']: d for d in client.get(f'{V1}/devices').json()}
    d = devices[frame['device_id']]
    assert d['name'] == 'Test tab' and d['model'] == 'Browser frame' and d['orientation'] == 'portrait' and d['is_bound']
    assert client.post(f'{V1}/devices/browser', json={'name': '  '}).status_code == 422
    editor = invite(client, 'ed@example.com', 'editor')
    assert editor.post(f'{V1}/devices/browser', json={'name': 'x'}).status_code == 403
    audit = [e['action'] for e in client.get(f'{V1}/workspace/audit').json()]
    assert 'device.browser_created' in audit


def test_first_message_auth_then_push_display_and_media(client):
    frame = create(client)
    with connect(client, frame) as ws:
        ws.send_json({'type': 'auth', 'token': frame['device_token']})
        ws.send_json({'type': 'heartbeat', 'firmware': 'web-0.5', 'capabilities': ['image', 'video', 'auth_media_v1', 'unpair_v1']})
        assert ws.receive_json()['type'] == 'heartbeat_ack'
        r = client.post(f'{V1}/devices/push', json={'device_id': frame['device_id'], 'artwork_id': 'art_01'})
        assert r.status_code == 202, r.text
        message = ws.receive_json()
        assert message['action'] == 'DISPLAY_PLAYLIST' and message['artworks'][0]['id'] == 'art_01'
        ws.send_json({'type': 'ack', 'command_id': message['command_id'], 'status': 'applied'})
        ws.send_json({'type': 'heartbeat', 'firmware': 'web-0.5', 'current_artwork_id': 'art_01', 'capabilities': ['image']})
        ws.receive_json()
    d = {d['id']: d for d in client.get(f'{V1}/devices').json()}[frame['device_id']]
    assert d['current_artwork_id'] == 'art_01' and d['firmware'] == 'web-0.5'
    # A browser frame fetches media with the same device headers the agent uses (CORS allows them).
    anon = TestClient(main.app)
    headers = {'Authorization': 'Bearer ' + frame['device_token'], 'X-ArtFrame-Device': frame['device_id']}
    assert anon.get('/media/art_01.svg', headers=headers).status_code == 200
    pre = anon.options(f"{V1}/devices/{frame['device_id']}/pairing", headers={
        'Origin': 'http://127.0.0.1:3000', 'Access-Control-Request-Method': 'POST',
        'Access-Control-Request-Headers': 'authorization,x-artframe-device,content-type'})
    assert pre.status_code == 200


def test_bad_or_missing_first_message_is_rejected(client):
    frame = create(client)
    for hello in ({'type': 'auth', 'token': 'wrong'}, {'type': 'heartbeat'}, ['not', 'a', 'dict']):
        with pytest.raises(WebSocketDisconnect):
            with connect(client, frame) as ws:
                ws.send_json(hello)
                ws.receive_json()
    # The agent's header path still works and still rejects bad tokens before accepting.
    with pytest.raises(WebSocketDisconnect):
        with client.websocket_connect(f"/ws/device/{frame['device_id']}", headers={'Authorization': 'Bearer nope'}):
            pass


def test_new_link_revokes_old_one_and_only_for_browser_frames(client, other):
    frame = create(client)
    renewed = client.post(f"{V1}/devices/{frame['device_id']}/browser-link")
    assert renewed.status_code == 200
    with pytest.raises(WebSocketDisconnect):
        with connect(client, frame) as ws:
            ws.send_json({'type': 'auth', 'token': frame['device_token']})
            ws.receive_json()
    with connect(client, renewed.json()) as ws:
        ws.send_json({'type': 'auth', 'token': renewed.json()['device_token']})
        ws.send_json({'type': 'heartbeat'})
        assert ws.receive_json()['type'] == 'heartbeat_ack'
    # Another workspace cannot touch it; an agent frame has no browser link.
    assert other.post(f"{V1}/devices/{frame['device_id']}/browser-link", headers={'X-ArtFrame-CSRF': '1'}).status_code == 404
    creds = client.post(f'{V1}/devices/register', headers={'X-Bootstrap-Token': main.BOOTSTRAP_TOKEN}, json={'device_sn': 'AGENT-01'}).json()
    client.post(f'{V1}/devices/pair', json={'pair_code': creds['pair_code'], 'device_name': 'Agent'})
    assert client.post(f'{V1}/devices/AGENT-01/browser-link').status_code == 409


def test_unpaired_browser_frame_can_get_a_pairing_code_and_rejoin(client):
    frame = create(client)
    assert client.post(f"{V1}/devices/{frame['device_id']}/unpair").status_code == 200
    code = client.post(f"{V1}/devices/{frame['device_id']}/pairing", headers={'Authorization': 'Bearer ' + frame['device_token']})
    assert code.status_code == 200
    r = client.post(f'{V1}/devices/pair', json={'pair_code': code.json()['pair_code'], 'device_name': 'Kitchen phone'})
    assert r.status_code == 200 and r.json()['device_id'] == frame['device_id']
