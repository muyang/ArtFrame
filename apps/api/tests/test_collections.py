"""Curated collections: administrators curate, homes subscribe, frames follow and keep themselves up to date."""
import asyncio
import time

from fastapi.testclient import TestClient

from apps.api.app import curation, main
from conftest import CSRF
from test_membership import activate, set_until
from test_mvp import connect, register
from test_portals import V1, artist_client, upload_work

SAMPLES = {'title_zh': '静物三则', 'title_en': 'Three still lifes', 'summary_zh': '安静的早晨', 'summary_en': 'Quiet mornings',
           'artwork_ids': ['art_01', 'art_02', 'art_03'], 'published': True}


class FakeFrame:
    """Stands in for a connected frame so the delivery tick can be run from a test."""
    def __init__(self):
        self.sent = []

    async def send_json(self, message):
        self.sent.append(message)


def approved(admin, painter, title):
    work = upload_work(painter, title)
    assert painter.post(f"{V1}/artist/works/{work['id']}/submit").status_code == 200
    assert admin.post(f"{V1}/admin/reviews/{work['id']}/decision", json={'decision': 'approve'}).status_code == 200
    return work['id']


def collection(admin, **fields):
    r = admin.post(f'{V1}/admin/collections', json={**SAMPLES, **fields})
    assert r.status_code == 201, r.text
    return r.json()


def following(client, sn):
    return next(d for d in client.get(f'{V1}/devices').json() if d['id'] == sn)['following']


def latest_command(sn):
    with main.db() as conn:
        row = conn.execute('SELECT payload, status FROM commands WHERE device_id=? ORDER BY created_at DESC LIMIT 1', (sn,)).fetchone()
    import json
    return [a['id'] for a in json.loads(row['payload'])['artworks']], row['status']


def test_curating_is_checked(client):
    painter = artist_client()
    draft = upload_work(painter, 'Not yet')['id']
    assert client.post(f'{V1}/admin/collections', json={**SAMPLES, 'artwork_ids': [draft]}).json()['detail'] == 'artwork_not_published'
    assert client.post(f'{V1}/admin/collections', json={**SAMPLES, 'artwork_ids': []}).json()['detail'] == 'collection_empty'
    assert client.post(f'{V1}/admin/collections', json={**SAMPLES, 'title_en': '  '}).status_code == 422
    assert client.post(f'{V1}/admin/collections', json={**SAMPLES, 'artwork_ids': ['art_01'] * 41}).status_code == 422
    empty_draft = collection(client, artwork_ids=[], published=False)                 # a draft may be empty
    assert empty_draft['published'] is False and empty_draft['works'] == []
    made = collection(client, artwork_ids=['art_02', 'art_01', 'art_02'])
    assert [w['id'] for w in made['works']] == ['art_02', 'art_01'] and made['subscribers'] == 0 and made['frames'] == 0
    assert client.put(f"{V1}/admin/collections/{made['id']}", json=SAMPLES).json()['detail'] == 'version_required'
    changed = client.put(f"{V1}/admin/collections/{made['id']}", json={**SAMPLES, 'version': made['version'], 'title_en': 'Renamed'})
    assert changed.status_code == 200 and changed.json()['title_en'] == 'Renamed' and changed.json()['version'] == 2
    assert client.put(f"{V1}/admin/collections/{made['id']}", json={**SAMPLES, 'version': made['version']}).json()['detail'] == 'update_conflict'
    assert len(client.get(f'{V1}/admin/collections').json()['items']) == 2


def test_members_see_published_collections_only(client, other):
    collection(client)
    collection(client, title_en='Draft', published=False)
    listed = other.get(f'{V1}/collections').json()
    assert [c['title_en'] for c in listed['items']] == ['Three still lifes']
    item = listed['items'][0]
    assert item['count'] == 3 and item['premium'] is False and item['subscribed'] is False and item['frames'] == []
    assert [c['id'] for c in item['covers']] == ['art_01', 'art_02', 'art_03']
    detail = other.get(f"{V1}/collections/{item['id']}").json()
    assert [w['title_en'] for w in detail['works']] == ['Beyond the mountains', 'Into the forest', 'Coastal afternoon']
    assert other.get(f'{V1}/collections/col_missing').status_code == 404
    assert other.get(f'{V1}/admin/collections').status_code == 403 and other.post(f'{V1}/admin/collections', json=SAMPLES).status_code == 403


def test_a_frame_follows_a_collection_and_updates_itself(client, other):
    made = collection(client)
    creds = register(other, 'AF-C-1')
    assert other.post(f'{V1}/devices/pair', json={'pair_code': creds['pair_code'], 'device_name': 'Hall'}).status_code == 200

    sub = other.put(f"{V1}/collections/{made['id']}/subscription", json={'device_ids': ['AF-C-1'], 'interval_seconds': 300})
    assert sub.status_code == 200, sub.text
    assert sub.json()['subscribed'] is True and sub.json()['results'] == [{'device_id': 'AF-C-1', 'status': 'synced'}]
    assert latest_command('AF-C-1') == (['art_01', 'art_02', 'art_03'], 'queued')
    assert following(other, 'AF-C-1')['title_en'] == 'Three still lifes' and following(other, 'AF-C-1')['last_error'] == ''
    assert other.get(f'{V1}/collections').json()['items'][0]['frames'][0]['device_id'] == 'AF-C-1'
    assert client.get(f'{V1}/admin/collections').json()['items'][0]['subscribers'] == 1

    with connect(other, creds) as ws:                                   # the frame comes online and gets the collection
        first = ws.receive_json()
        assert [a['id'] for a in first['artworks']] == ['art_01', 'art_02', 'art_03'] and first['interval_seconds'] == 300
        ws.send_json({'type': 'ack', 'command_id': first['command_id'], 'status': 'applied'})
        ws.send_json({'type': 'heartbeat'})
        assert ws.receive_json()['type'] == 'heartbeat_ack'
    # The curator adds a work and reorders while the frame is off...
    changed = client.put(f"{V1}/admin/collections/{made['id']}", json={**SAMPLES, 'version': made['version'], 'artwork_ids': ['art_04', 'art_01', 'art_02', 'art_03']})
    assert changed.status_code == 200
    with connect(other, creds) as ws:                                   # ...and it catches up by itself when it is back
        update = ws.receive_json()
        assert [a['id'] for a in update['artworks']] == ['art_04', 'art_01', 'art_02', 'art_03']
    # Unchanged: nothing new is sent on the next connection.
    with connect(other, creds) as ws:
        again = ws.receive_json()                                       # (the unacknowledged update is delivered again, not a new one)
        assert again['command_id'] == update['command_id']


def test_the_delivery_loop_updates_connected_frames(client):
    made = collection(client)
    activate(client, 'AF-C-1')
    client.put(f"{V1}/collections/{made['id']}/subscription", json={'device_ids': ['AF-C-1']})
    assert asyncio.run(curation.sync_due()) == 0                        # nobody connected: nothing to do
    frame = FakeFrame()
    main.CONNECTED['AF-C-1'] = frame
    try:
        assert asyncio.run(curation.sync_due()) == 0                    # up to date
        client.put(f"{V1}/admin/collections/{made['id']}", json={**SAMPLES, 'version': made['version'], 'artwork_ids': ['art_05']})
        assert asyncio.run(curation.sync_due()) == 1
        assert [a['id'] for a in frame.sent[-1]['artworks']] == ['art_05']
        assert asyncio.run(curation.sync_due()) == 0
    finally:
        main.CONNECTED.pop('AF-C-1', None)


def test_putting_something_else_on_the_frame_ends_the_following(client):
    made = collection(client)
    activate(client, 'AF-C-1'), activate(client, 'AF-C-2', 'Study')
    client.put(f"{V1}/collections/{made['id']}/subscription", json={'device_ids': ['AF-C-1', 'AF-C-2']})
    assert following(client, 'AF-C-1') and following(client, 'AF-C-2')
    assert client.post(f'{V1}/devices/push', json={'device_id': 'AF-C-1', 'artwork_id': 'art_07'}).status_code == 202
    assert following(client, 'AF-C-1') is None and following(client, 'AF-C-2')['collection_id'] == made['id']
    assert client.get(f'{V1}/collections').json()['items'][0]['subscribed'] is True          # still subscribed, on one frame less
    # Choosing the frames again replaces the choice.
    client.put(f"{V1}/collections/{made['id']}/subscription", json={'device_ids': ['AF-C-1']})
    assert following(client, 'AF-C-1') and following(client, 'AF-C-2') is None
    # Unpairing a frame and unsubscribing both end it.
    assert client.post(f'{V1}/devices/AF-C-1/unpair').status_code == 200
    with main.db() as conn:
        assert conn.execute('SELECT COUNT(*) FROM device_channels').fetchone()[0] == 0
    client.put(f"{V1}/collections/{made['id']}/subscription", json={'device_ids': ['AF-C-2']})
    assert client.delete(f"{V1}/collections/{made['id']}/subscription").status_code == 200
    assert following(client, 'AF-C-2') is None and client.get(f'{V1}/collections').json()['items'][0]['subscribed'] is False


def test_members_collections_need_membership(client, other):
    painter = artist_client()
    work = approved(client, painter, 'Dawn')
    made = collection(client, artwork_ids=[work, 'art_01'])
    assert other.get(f'{V1}/collections').json() == {**other.get(f'{V1}/collections').json(), 'entitled': False}
    assert other.get(f'{V1}/collections').json()['items'][0]['premium'] is True
    other.post(f'{V1}/devices/browser', json={'name': 'Tab'})                       # a home without a hardware frame is not a member
    web = other.get(f'{V1}/devices').json()[0]['id']
    refused = other.put(f"{V1}/collections/{made['id']}/subscription", json={'device_ids': [web]})
    assert refused.status_code == 402 and refused.json()['detail'] == 'membership_required'

    activate(other, 'AF-C-1')
    assert other.put(f"{V1}/collections/{made['id']}/subscription", json={'device_ids': ['AF-C-1']}).json()['results'][0]['status'] == 'synced'
    # Membership ends, then the collection changes: the frame keeps what it has and waits.
    set_until(other, time.time() - 60 * 86400)
    client.put(f"{V1}/admin/collections/{made['id']}", json={**SAMPLES, 'version': made['version'], 'artwork_ids': [work, 'art_02']})
    frame = FakeFrame()
    main.CONNECTED['AF-C-1'] = frame
    try:
        assert asyncio.run(curation.sync_device('AF-C-1')) == 'membership_required'
        assert following(other, 'AF-C-1')['last_error'] == 'membership_required' and frame.sent == []
        assert latest_command('AF-C-1')[0] == [work, 'art_01']
        set_until(other, time.time() + 30 * 86400)                                  # renewed: it catches up
        assert asyncio.run(curation.sync_due()) == 1
        assert latest_command('AF-C-1')[0] == [work, 'art_02'] and following(other, 'AF-C-1')['last_error'] == ''
    finally:
        main.CONNECTED.pop('AF-C-1', None)


def test_a_withdrawn_work_leaves_the_collection_by_itself(client):
    painter = artist_client()
    work = approved(client, painter, 'Dawn')
    made = collection(client, artwork_ids=[work, 'art_01'])
    activate(client, 'AF-C-1')
    client.put(f"{V1}/collections/{made['id']}/subscription", json={'device_ids': ['AF-C-1']})
    assert painter.delete(f'{V1}/artist/works/{work}').json()['detail'] == 'withdraw_first'
    client.put(f'{V1}/admin/settings', json={'withdrawal_notice_days': 0})                   # no notice period: it leaves at once
    assert painter.post(f'{V1}/artist/works/{work}/withdraw').json()['catalog_status'] == 'withdrawn'
    assert painter.delete(f'{V1}/artist/works/{work}').json()['detail'] == 'artwork_in_use'       # it is part of a collection's history
    listed = client.get(f'{V1}/collections').json()['items'][0]
    assert listed['count'] == 1 and listed['premium'] is False
    assert [(w['id'], w['published']) for w in client.get(f'{V1}/admin/collections').json()['items'][0]['works']] == [(work, False), ('art_01', True)]
    main.CONNECTED['AF-C-1'] = FakeFrame()
    try:
        assert asyncio.run(curation.sync_due()) == 1
    finally:
        main.CONNECTED.pop('AF-C-1', None)
    assert latest_command('AF-C-1')[0] == ['art_01']


def test_unpublishing_pauses_and_deleting_ends_subscriptions(client, other):
    made = collection(client)
    activate(other, 'AF-C-1')
    other.put(f"{V1}/collections/{made['id']}/subscription", json={'device_ids': ['AF-C-1']})
    client.put(f"{V1}/admin/collections/{made['id']}", json={**SAMPLES, 'version': made['version'], 'published': False, 'artwork_ids': ['art_06']})
    assert other.get(f'{V1}/collections').json()['items'] == []
    assert asyncio.run(curation.sync_device('AF-C-1')) == 'paused' and latest_command('AF-C-1')[0] == ['art_01', 'art_02', 'art_03']
    assert other.put(f"{V1}/collections/{made['id']}/subscription", json={'device_ids': []}).status_code == 404
    assert client.delete(f"{V1}/admin/collections/{made['id']}").status_code == 200
    assert following(other, 'AF-C-1') is None
    with main.db() as conn:
        assert conn.execute('SELECT COUNT(*) FROM content_subscriptions').fetchone()[0] == 0
    assert client.delete(f"{V1}/admin/collections/{made['id']}").status_code == 404


def test_frames_of_another_home_cannot_be_chosen(client, other):
    made = collection(client)
    activate(client, 'AF-MINE'), activate(other, 'AF-THEIRS')
    assert other.put(f"{V1}/collections/{made['id']}/subscription", json={'device_ids': ['AF-MINE']}).status_code == 404
    assert following(client, 'AF-MINE') is None
    with main.db() as conn:
        assert conn.execute('SELECT COUNT(*) FROM content_subscriptions').fetchone()[0] == 0     # nothing half-done
    viewer = TestClient(main.app)
    viewer.headers.update(CSRF)
    assert viewer.get(f'{V1}/collections').status_code == 401
