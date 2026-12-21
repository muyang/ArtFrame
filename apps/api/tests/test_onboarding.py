"""The website's member area is for frame owners: who counts as one, signing in as someone else, and setting up a new frame
with the code on its screen (which also opens an account when open sign-up is off)."""
from fastapi.testclient import TestClient

from apps.api.app import main
from conftest import CSRF, PASSWORD, login
from test_portals import V1, artist_client
from test_store import ORDER, sale_product


def new_frame(client, sn):
    """A frame that has just come online: registered, showing its pairing code."""
    r = client.post(f'{V1}/devices/register', headers={'X-Bootstrap-Token': main.BOOTSTRAP_TOKEN}, json={'device_sn': sn})
    assert r.status_code in (200, 201), r.text
    return r.json()['pair_code']


def fresh():
    c = TestClient(main.app)
    c.headers.update(CSRF)
    return c


def test_status_says_which_areas_an_account_can_open(client):
    assert fresh().get(f'{V1}/auth/status').json()['portals'] == []
    assert client.get(f'{V1}/auth/status').json()['portals'] == ['owner', 'admin', 'ops']     # the installer
    artist = artist_client()
    assert artist.get(f'{V1}/auth/status').json()['portals'] == ['artist']                     # signed in, but no frames


def test_signing_in_as_someone_else_ends_the_previous_session(client):
    artist = artist_client()
    old = artist.cookies.get('af_session')
    login(artist, 'owner@example.com')                       # same browser, the frame owner signs in
    assert artist.get(f'{V1}/auth/me').json()['user']['email'] == 'owner@example.com'
    stale = fresh()
    stale.cookies.set('af_session', old)
    assert stale.get(f'{V1}/auth/me').status_code == 401      # the artist's session is gone, not just replaced in the cookie


def test_a_new_frame_opens_an_account_when_sign_up_is_closed(client):
    assert client.put(f'{V1}/admin/settings', json={'open_signup': False}).status_code == 200
    code = new_frame(client, 'AF-SETUP-1')
    visitor = fresh()
    assert visitor.post(f'{V1}/devices/check-code', json={'pair_code': code}).json() == {'model': 'ArtFrame DIY 15.6'}
    assert visitor.post(f'{V1}/devices/check-code', json={'pair_code': '12345'}).status_code == 422

    account = {'email': 'li@example.com', 'name': 'Li Na', 'password': PASSWORD, 'workspace_name': "Li Na's home"}
    assert visitor.post(f'{V1}/auth/setup', json=account).json()['detail'] == 'signup_closed'
    wrong = '000000' if code != '000000' else '111111'
    assert visitor.post(f'{V1}/auth/setup', json={**account, 'pair_code': wrong}).json()['detail'] == 'invalid_or_expired_pair_code'
    assert fresh().post(f'{V1}/auth/login', json={'email': 'li@example.com', 'password': PASSWORD}).status_code == 401   # nothing created

    r = visitor.post(f'{V1}/auth/setup', json={**account, 'pair_code': code, 'device_name': 'Living room'})
    assert r.status_code == 201, r.text
    assert r.json()['device_id'] == 'AF-SETUP-1'
    assert visitor.get(f'{V1}/auth/status').json()['portals'] == ['owner']
    assert [(d['id'], d['name']) for d in visitor.get(f'{V1}/devices').json()] == [('AF-SETUP-1', 'Living room')]
    assert fresh().post(f'{V1}/devices/check-code', json={'pair_code': code}).status_code == 404     # used up
    assert client.get(f'{V1}/devices').json() == []                                                  # not in anyone else's home


def test_an_account_without_frames_sets_one_up_in_a_new_home(client):
    assert client.put(f'{V1}/admin/settings', json={'open_signup': False}).status_code == 200
    artist = artist_client()
    assert artist.post(f'{V1}/workspaces', json={'name': "Lin's home"}).json()['detail'] == 'signup_closed'
    code = new_frame(client, 'AF-SETUP-2')
    r = artist.post(f'{V1}/workspaces', json={'name': "Lin's home", 'pair_code': code, 'device_name': 'Studio wall'})
    assert r.status_code == 201, r.text
    assert artist.get(f'{V1}/auth/status').json()['portals'] == ['owner', 'artist']
    assert [d['name'] for d in artist.get(f'{V1}/devices').json()] == ['Studio wall']


def test_buying_a_frame_gives_an_account_my_frames(client):
    artist = artist_client()
    sale = sale_product(client)
    order = {**ORDER, 'product_id': sale['id']}
    r = artist.post(f'{V1}/store/orders', json={**order, 'home_name': "Lin's home"})
    assert r.status_code == 201, r.text
    me = artist.get(f'{V1}/auth/me').json()
    assert me['portals'] == ['owner', 'artist'] and [w['name'] for w in me['workspaces']] == ["Lin's home"]
    assert me['workspace_id'] == me['workspaces'][0]['id']                   # My frames opens straight away
    assert [o['number'] for o in artist.get(f'{V1}/store/orders').json()] == [r.json()['number']]
    again = artist.post(f'{V1}/store/orders', json={**order, 'home_name': 'Another'})
    assert again.status_code == 201
    assert len(artist.get(f'{V1}/auth/me').json()['workspaces']) == 1       # only the first order creates a home


def test_a_frame_learns_it_is_paired_from_its_next_heartbeat(client):
    """So it stops showing its code as soon as the owner has entered it, not when the code expires."""
    r = client.post(f'{V1}/devices/register', headers={'X-Bootstrap-Token': main.BOOTSTRAP_TOKEN}, json={'device_sn': 'AF-BEAT-1'}).json()
    with client.websocket_connect('/ws/device/AF-BEAT-1', headers={'Authorization': 'Bearer ' + r['device_token']}) as ws:
        ws.send_json({'type': 'heartbeat'})
        assert ws.receive_json()['paired'] is False
        assert client.post(f'{V1}/devices/pair', json={'pair_code': r['pair_code'], 'device_name': 'Hall'}).status_code == 200
        ws.send_json({'type': 'heartbeat'})
        assert ws.receive_json()['paired'] is True
