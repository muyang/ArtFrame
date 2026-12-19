"""How a frame shows art (brightness, sleep hours, caption, shuffle, pace): saved per frame, sent to the frame, and
re-sent whenever the frame runs something else than what was saved."""
import json

from apps.api.app import main
from test_mvp import bind, connect, register
from test_portals import V1

CAPS = ['image', 'video', 'settings_v1']
QUIET = {'brightness': 60, 'sleep': {'enabled': True, 'start': '22:30', 'end': '07:00'}, 'caption': True, 'shuffle': True,
         'transition': 'none', 'interval_seconds': 120, 'fit': 'mat', 'motion': 'gentle'}


def frame(client, sn='TEST-001'):
    creds = register(client, sn)
    bind(client, creds)
    return creds


def device(client, sn='TEST-001'):
    return next(d for d in client.get(f'{V1}/devices').json() if d['id'] == sn)


def beat(ws, version, caps=CAPS):
    ws.send_json({'type': 'heartbeat', 'capabilities': caps, 'settings_version': version})
    assert ws.receive_json()['type'] == 'heartbeat_ack'


def test_defaults_then_saved_settings(client):
    frame(client)
    fresh = device(client)
    assert fresh['settings'] == {'brightness': 100, 'sleep': {'enabled': False, 'start': '23:00', 'end': '07:00'}, 'caption': False,
                                 'shuffle': False, 'transition': 'fade', 'interval_seconds': None, 'fit': 'auto', 'motion': 'off'}
    assert fresh['settings_supported'] is False and fresh['following'] is None      # it has not said yet what it can do
    saved = client.put(f'{V1}/devices/TEST-001/settings', json={'settings': QUIET})
    assert saved.status_code == 200, saved.text
    assert saved.json()['settings'] == QUIET
    assert saved.json()['results'] == [{'device_id': 'TEST-001', 'status': 'updated', 'supported': False, 'delivered': False}]
    assert device(client)['settings'] == QUIET
    with main.db() as conn:
        assert conn.execute("SELECT COUNT(*) FROM audit_log WHERE action='device.settings_updated'").fetchone()[0] == 1


def test_values_are_checked(client):
    frame(client)
    for bad in ({'brightness': 5}, {'brightness': 101}, {'interval_seconds': 5}, {'transition': 'spin'},
                {'sleep': {'enabled': True, 'start': '25:00', 'end': '07:00'}}, {'sleep': {'enabled': True, 'start': '7:00', 'end': '08:00'}}):
        assert client.put(f'{V1}/devices/TEST-001/settings', json={'settings': {**QUIET, **bad}}).status_code == 422, bad
    same = client.put(f'{V1}/devices/TEST-001/settings', json={'settings': {**QUIET, 'sleep': {'enabled': True, 'start': '07:00', 'end': '07:00'}}})
    assert same.status_code == 422 and same.json()['detail'] == 'sleep_hours_invalid'
    assert client.put(f'{V1}/devices/NOPE/settings', json={'settings': QUIET}).status_code == 404
    assert device(client)['settings']['brightness'] == 100       # nothing was saved


def test_a_frame_receives_its_settings_and_catches_up(client):
    creds = frame(client)
    with connect(client, creds) as ws:
        beat(ws, 0)                                               # nothing saved yet: version 0 on both sides, nothing to send
        assert device(client)['settings_supported'] is True
        saved = client.put(f'{V1}/devices/TEST-001/settings', json={'settings': QUIET}).json()
        assert saved['results'][0]['delivered'] is True and saved['results'][0]['supported'] is True
        pushed = ws.receive_json()
        assert pushed == {'action': 'SETTINGS', 'version': 1, 'settings': QUIET}
        beat(ws, 1)                                               # the frame runs version 1: no repeat
        ws.send_json({'type': 'heartbeat', 'capabilities': CAPS, 'settings_version': 1})
        assert ws.receive_json()['type'] == 'heartbeat_ack'
    # Changed while the frame was off: it gets them with its first heartbeat.
    client.put(f'{V1}/devices/TEST-001/settings', json={'settings': {**QUIET, 'brightness': 40}})
    with connect(client, creds) as ws:
        ws.send_json({'type': 'heartbeat', 'capabilities': CAPS, 'settings_version': 1})
        assert ws.receive_json()['type'] == 'heartbeat_ack'
        again = ws.receive_json()
        assert again['action'] == 'SETTINGS' and again['version'] == 2 and again['settings']['brightness'] == 40


def test_older_frames_are_left_alone(client):
    creds = frame(client)
    client.put(f'{V1}/devices/TEST-001/settings', json={'settings': QUIET})
    with connect(client, creds) as ws:
        ws.send_json({'type': 'heartbeat', 'capabilities': ['image', 'video']})      # agent 0.5: does not know settings
        assert ws.receive_json()['type'] == 'heartbeat_ack'
        ws.send_json({'type': 'heartbeat', 'capabilities': ['image', 'video']})
        assert ws.receive_json()['type'] == 'heartbeat_ack'                          # still nothing else in between
        assert device(client)['settings_supported'] is False


def test_same_settings_on_several_frames_but_never_on_someone_elses(client, other):
    frame(client, 'TEST-001'), frame(client, 'TEST-002'), frame(other, 'THEIRS-01')
    r = client.put(f'{V1}/devices/TEST-001/settings', json={'settings': QUIET, 'also': ['TEST-002', 'THEIRS-01', 'TEST-001']})
    assert [(x['device_id'], x['status']) for x in r.json()['results']] == [('TEST-001', 'updated'), ('TEST-002', 'updated'), ('THEIRS-01', 'failed')]
    assert device(client, 'TEST-002')['settings'] == QUIET
    assert device(other, 'THEIRS-01')['settings']['brightness'] == 100
    assert other.put(f'{V1}/devices/TEST-001/settings', json={'settings': QUIET}).status_code == 404


def test_only_home_admins_change_settings_and_unpairing_resets_them(client):
    from conftest import invite
    frame(client)
    editor = invite(client, 'editor@example.com', 'editor')
    assert editor.put(f'{V1}/devices/TEST-001/settings', json={'settings': QUIET}).status_code == 403
    client.put(f'{V1}/devices/TEST-001/settings', json={'settings': QUIET})
    assert client.post(f'{V1}/devices/TEST-001/unpair').status_code == 200
    with main.db() as conn:
        row = conn.execute("SELECT settings, settings_version FROM devices WHERE id='TEST-001'").fetchone()
    assert json.loads(row['settings']) == {} and row['settings_version'] == 2      # the next home starts from the defaults


def test_unreadable_saved_settings_fall_back_to_defaults(client):
    frame(client)
    with main.db() as conn:
        conn.execute("UPDATE devices SET settings='{\"brightness\": 900}' WHERE id='TEST-001'")
    assert device(client)['settings']['brightness'] == 100
