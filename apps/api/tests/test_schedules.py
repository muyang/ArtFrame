import asyncio
import json
from datetime import datetime, timezone

import pytest

from apps.api.app import main, schedules




def register(client, sn, bound=True):
    response = client.post('/api/devices/register', headers={'X-Bootstrap-Token': main.BOOTSTRAP_TOKEN}, json={'device_sn': sn})
    assert response.status_code == 201
    if bound:
        assert client.post('/api/devices/pair', json={'pair_code': response.json()['pair_code'], 'device_name': sn}).status_code == 200


def playlist(client):
    response = client.post('/api/saved-playlists', json={'name': 'Morning', 'artwork_ids': ['art_01', 'art_02'], 'interval_seconds': 20})
    assert response.status_code == 201
    return response.json()


def weekly(client, pl, devices, **overrides):
    body = {'name': 'Weekday opening', 'playlist_id': pl['id'], 'device_ids': devices, 'timezone': 'Asia/Shanghai',
            'kind': 'weekly', 'time_of_day': '09:00', 'weekdays': [0, 1, 2, 3, 4], **overrides}
    return client.post('/api/schedules', json=body)


def utc(*args):
    return datetime(*args, tzinfo=timezone.utc).timestamp()


def row(**overrides):
    return {'kind': 'weekly', 'timezone': 'Asia/Shanghai', 'time_of_day': '09:00', 'weekdays': '[0,1,2,3,4]', 'run_at': None, **overrides}


def test_next_occurrence_respects_timezone_and_weekdays():
    # Friday 2026-12-04 02:00 UTC is 10:00 in Shanghai; next weekday 09:00 is Monday.
    assert schedules.next_occurrence(row(), utc(2026, 12, 4, 2)) == utc(2026, 12, 7, 1)
    # Thursday 00:30 UTC (08:30 local) runs the same day at 09:00 local.
    assert schedules.next_occurrence(row(), utc(2026, 12, 3, 0, 30)) == utc(2026, 12, 3, 1)
    # Strictly after: the exact run instant moves to the next weekday.
    assert schedules.next_occurrence(row(), utc(2026, 12, 3, 1)) == utc(2026, 12, 4, 1)


def test_dst_gap_and_overlap_are_deterministic():
    ny = row(timezone='America/New_York', time_of_day='02:30', weekdays='[6]')
    # 2026-03-08 02:30 does not exist in New York; it runs at 03:30 EDT (07:30 UTC), once.
    gap = schedules.next_occurrence(ny, utc(2026, 3, 7))
    assert gap == utc(2026, 3, 8, 7, 30)
    assert schedules.next_occurrence(ny, gap) == utc(2026, 3, 15, 6, 30)
    # 2026-11-01 01:30 happens twice; only the first (EDT, 05:30 UTC) runs.
    ny = row(timezone='America/New_York', time_of_day='01:30', weekdays='[6]')
    first = schedules.next_occurrence(ny, utc(2026, 10, 31))
    assert first == utc(2026, 11, 1, 5, 30)
    assert schedules.next_occurrence(ny, first) == utc(2026, 11, 8, 6, 30)


def test_schedule_validation(client):
    register(client, 'SCH-1')
    register(client, 'SCH-UNBOUND', bound=False)
    pl = playlist(client)
    assert weekly(client, pl, ['SCH-1'], timezone='Mars/Olympus').json()['detail'] == 'invalid_timezone'
    assert weekly(client, pl, ['SCH-1'], timezone='../etc/passwd').json()['detail'] == 'invalid_timezone'
    assert weekly(client, pl, ['SCH-1'], weekdays=[]).json()['detail'] == 'schedule_weekdays_required'
    assert weekly(client, pl, ['SCH-1'], weekdays=[7]).json()['detail'] == 'schedule_weekdays_required'
    assert weekly(client, pl, ['SCH-1'], time_of_day='24:00').status_code == 422
    assert weekly(client, pl, ['SCH-UNBOUND']).json()['detail'] == 'bound_device_not_found'
    assert weekly(client, {'id': 'pl_missing'}, ['SCH-1']).json()['detail'] == 'playlist_not_found'
    past = weekly(client, pl, ['SCH-1'], kind='once', run_at='2020-01-01T09:00')
    assert past.status_code == 422 and past.json()['detail'] == 'schedule_time_in_past'
    assert weekly(client, pl, ['SCH-1'], name='  ').json()['detail'] == 'schedule_name_required'


def test_crud_versioning_and_playlist_guard(client):
    register(client, 'SCH-1')
    pl = playlist(client)
    created = weekly(client, pl, ['SCH-1', 'SCH-1'])
    assert created.status_code == 201
    sch = created.json()
    assert sch['device_ids'] == ['SCH-1'] and sch['version'] == 1 and sch['next_run_at'] > 0
    body = {**{k: sch[k] for k in ('name', 'playlist_id', 'device_ids', 'timezone', 'kind', 'time_of_day', 'weekdays')}, 'enabled': False, 'version': 1}
    updated = client.put(f"/api/schedules/{sch['id']}", json=body)
    assert updated.status_code == 200 and updated.json()['next_run_at'] is None and updated.json()['version'] == 2
    assert client.put(f"/api/schedules/{sch['id']}", json=body).status_code == 409
    # A playlist used by a schedule cannot be deleted out from under it.
    assert client.delete(f"/api/saved-playlists/{pl['id']}?version=1").json()['detail'] == 'playlist_in_use'
    assert client.delete(f"/api/schedules/{sch['id']}?version=1").status_code == 409
    assert client.delete(f"/api/schedules/{sch['id']}?version=2").status_code == 200
    assert client.get('/api/schedules').json() == []
    assert client.delete(f"/api/saved-playlists/{pl['id']}?version=1").status_code == 200


def test_due_run_deploys_per_device_and_advances(client):
    register(client, 'SCH-A')
    register(client, 'SCH-B')
    pl = playlist(client)
    sch = weekly(client, pl, ['SCH-A', 'SCH-B'], weekdays=list(range(7))).json()
    with main.db() as conn:
        # SCH-B was unbound after the schedule was saved: it must fail alone.
        conn.execute("UPDATE devices SET is_bound=0 WHERE id='SCH-B'")
        due = sch['next_run_at']
    assert asyncio.run(schedules.run_due(due + 1)) == 1
    # Same tick again does not fire the same occurrence twice.
    assert asyncio.run(schedules.run_due(due + 2)) == 0
    listed = client.get('/api/schedules').json()[0]
    assert listed['next_run_at'] == pytest.approx(due + 86400, abs=3600)
    run = listed['runs'][0]
    assert run['status'] == 'partial' and run['trigger'] == 'schedule' and run['playlist_version'] == 1
    by_device = {r['device_id']: r for r in run['results']}
    assert by_device['SCH-A']['status'] == 'queued'
    assert by_device['SCH-B']['error'] == 'device_not_bound'
    commands = client.get('/api/commands?device_id=SCH-A').json()
    assert len(commands) == 1
    with main.db() as conn:
        payload = json.loads(conn.execute('SELECT payload FROM commands WHERE id=?', (commands[0]['id'],)).fetchone()['payload'])
    assert [a['id'] for a in payload['artworks']] == ['art_01', 'art_02'] and payload['interval_seconds'] == 20


def test_missed_runs_are_recorded_not_replayed(client):
    register(client, 'SCH-A')
    pl = playlist(client)
    sch = weekly(client, pl, ['SCH-A'], weekdays=list(range(7))).json()
    late = sch['next_run_at'] + 3 * 86400
    assert asyncio.run(schedules.run_due(late)) == 1
    listed = client.get('/api/schedules').json()[0]
    assert listed['runs'][0]['status'] == 'missed'
    assert listed['next_run_at'] > late
    assert client.get('/api/commands?device_id=SCH-A').json() == []


def test_one_off_and_manual_run(client):
    register(client, 'SCH-A')
    pl = playlist(client)
    sch = weekly(client, pl, ['SCH-A'], kind='once', run_at='2099-01-01T08:00', timezone='Europe/Paris').json()
    assert sch['next_run_at'] == utc(2099, 1, 1, 7)
    manual = client.post(f"/api/schedules/{sch['id']}/run")
    assert manual.status_code == 202 and manual.json()['status'] == 'fired' and manual.json()['trigger'] == 'manual'
    assert client.get('/api/schedules').json()[0]['next_run_at'] == sch['next_run_at']
    assert asyncio.run(schedules.run_due(sch['next_run_at'])) == 1
    done = client.get('/api/schedules').json()[0]
    assert done['next_run_at'] is None and [r['trigger'] for r in done['runs']] == ['schedule', 'manual']


def test_overlapping_schedules_latest_update_wins(client):
    register(client, 'SCH-A')
    pl = playlist(client)
    other = client.post('/api/saved-playlists', json={'name': 'Evening', 'artwork_ids': ['art_03']}).json()
    first = weekly(client, pl, ['SCH-A'], weekdays=list(range(7))).json()
    second = weekly(client, other, ['SCH-A'], weekdays=list(range(7))).json()
    assert first['next_run_at'] == second['next_run_at']
    asyncio.run(schedules.run_due(first['next_run_at'] + 1))
    with main.db() as conn:
        rows = conn.execute("SELECT status,payload FROM commands WHERE device_id='SCH-A' ORDER BY created_at").fetchall()
    assert [r['status'] for r in rows] == ['superseded', 'queued']
    assert json.loads(rows[-1]['payload'])['artworks'][0]['id'] == 'art_03'
