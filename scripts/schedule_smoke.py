#!/usr/bin/env python3
"""Live schedule check against running services (python3 scripts/dev.py --no-agent is enough).

Uses a temporary device, agent, playlist and schedule, and removes them on exit.
Waits for the next whole minute, so it takes up to ~75 seconds.
"""
import json
import os
import socket
import sqlite3
import subprocess
import tempfile
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.request import Request, urlopen
import smoke_session  # noqa: E402  (installs the cookie + CSRF opener)

ROOT = Path(__file__).resolve().parents[1]
API = 'http://127.0.0.1:8000'
WEB = 'http://127.0.0.1:3000'
SN = f'SCHED-{os.getpid()}'


def request(url, data=None, method=None, headers=None):
    req = Request(url, data=json.dumps(data).encode() if data is not None else None, method=method,
                  headers={'Content-Type': 'application/json', **(headers or {})})
    with urlopen(req, timeout=10) as response:
        return json.loads(response.read())


def eventually(check, timeout=15):
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            result = check()
            if result:
                return result
        except OSError:
            pass
        time.sleep(.3)
    raise AssertionError('Timed out waiting for condition')


def main():
    child, playlist_id = None, None
    with socket.socket() as probe:
        probe.bind(('127.0.0.1', 0))
        port = probe.getsockname()[1]
    with tempfile.TemporaryDirectory(prefix='artframe-schedule-', dir=ROOT / '.runtime') as temp:
        runtime = Path(temp)
        log = (runtime / 'agent.log').open('w')
        try:
            print(f"Signed in for smoke checks ({smoke_session.sign_in(API)})", flush=True)
            creds = request(API + '/api/devices/register', {'device_sn': SN}, headers={'X-Bootstrap-Token': os.getenv('ARTFRAME_BOOTSTRAP_TOKEN', 'artframe-local-demo')})
            creds['api_url'] = API
            (runtime / 'credentials.json').write_text(json.dumps(creds))
            request(API + '/api/devices/pair', {'pair_code': creds['pair_code'], 'device_name': 'Schedule QA frame'})
            child = subprocess.Popen([str(ROOT / 'apps/api/.venv/bin/python'), str(ROOT / 'apps/device-agent/agent.py'), '--sn', SN, '--port', str(port), '--runtime', str(runtime)],
                                     cwd=ROOT, stdout=log, stderr=subprocess.STDOUT)
            eventually(lambda: next(d for d in request(API + '/api/devices') if d['id'] == SN)['is_online'])
            playlist = request(WEB + '/api/saved-playlists', {'name': f'QA schedule {SN}', 'artwork_ids': ['art_03', 'art_05'], 'interval_seconds': 10})
            playlist_id = playlist['id']
            run_at = (datetime.now(timezone.utc) + timedelta(minutes=1)).strftime('%Y-%m-%dT%H:%M')
            schedule = request(WEB + '/api/schedules', {'name': 'QA one-off', 'playlist_id': playlist_id, 'device_ids': [SN], 'timezone': 'UTC', 'kind': 'once', 'run_at': run_at})
            print(f"PASS: schedule saved through the Next proxy, next run {datetime.fromtimestamp(schedule['next_run_at'], timezone.utc):%H:%M} UTC")

            def applied():
                rows = request(API + '/api/commands?device_id=' + SN)
                return rows and rows[0]['status'] == 'applied'
            wait = schedule['next_run_at'] - time.time() + 15
            eventually(applied, timeout=wait)
            status = request(f'http://127.0.0.1:{port}/status')
            assert status['artwork']['id'] in ('art_03', 'art_05')
            listed = next(s for s in request(API + '/api/schedules') if s['id'] == schedule['id'])
            assert listed['next_run_at'] is None and listed['runs'][0]['status'] == 'fired' and listed['runs'][0]['trigger'] == 'schedule'
            print('PASS: scheduled run fired on time, real agent cached and applied the playlist')

            request(API + '/api/devices/push', {'device_id': SN, 'artwork_id': 'art_01'})
            eventually(applied)
            run = request(WEB + f"/api/schedules/{schedule['id']}/run", {})
            assert run['status'] == 'fired'
            eventually(applied)
            assert request(f'http://127.0.0.1:{port}/status')['artwork']['id'] in ('art_03', 'art_05')
            print('PASS: manual "run now" redeploys the playlist and the frame applies it')
            print('All schedule smoke checks passed.')
        finally:
            if child and child.poll() is None:
                child.terminate(); child.wait(timeout=5)
            log.close()
            db_path = Path(os.getenv('ARTFRAME_DB', str(ROOT / '.runtime/artframe.db')))
            with sqlite3.connect(db_path) as conn:
                conn.execute('PRAGMA foreign_keys=ON')
                if playlist_id:
                    conn.execute('DELETE FROM schedules WHERE playlist_id=?', (playlist_id,))
                    conn.execute('DELETE FROM saved_playlists WHERE id=?', (playlist_id,))
                conn.execute('DELETE FROM playback_events WHERE device_id=?', (SN,))
                conn.execute('DELETE FROM commands WHERE device_id=?', (SN,))
                conn.execute('DELETE FROM devices WHERE id=?', (SN,))


if __name__ == '__main__':
    main()
