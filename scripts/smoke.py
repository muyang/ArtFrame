#!/usr/bin/env python3
"""Live smoke check. Uses an isolated, temporary device and removes its test rows."""
import json
import os
from pathlib import Path
import socket
import sqlite3
import subprocess
import tempfile
import time
from urllib.error import HTTPError
from urllib.request import Request, urlopen
import smoke_session  # noqa: E402  (installs the cookie + CSRF opener)

ROOT = Path(__file__).resolve().parents[1]
API = 'http://127.0.0.1:8000'
SN = f'QA-{os.getpid()}'


def request(url, data=None, headers=None):
    req = Request(url, data=json.dumps(data).encode() if data is not None else None, headers={'Content-Type':'application/json', **(headers or {})})
    with urlopen(req, timeout=10) as response:
        body = response.read()
        return json.loads(body) if 'application/json' in response.headers.get('Content-Type', '') else body


def eventually(check, timeout=15):
    deadline = time.time()+timeout
    while time.time()<deadline:
        try:
            result = check()
            if result:
                return result
        except OSError:
            pass
        time.sleep(.2)
    raise AssertionError('Timed out waiting for condition')


def main():
    child = None
    with socket.socket() as probe:
        probe.bind(('127.0.0.1', 0))
        port = probe.getsockname()[1]
    with tempfile.TemporaryDirectory(prefix='artframe-smoke-', dir=ROOT / '.runtime') as temp:
        runtime = Path(temp)
        log = (runtime/'agent.log').open('w')
        try:
            print(f"Signed in for smoke checks ({smoke_session.sign_in(API)})", flush=True)
            assert request(API+'/api/health')['status']=='ok'
            for locale, text in [('zh', '\u8ba9\u4f5c\u54c1'), ('en','Make room for art.')]:
                html = request(f'http://127.0.0.1:3000/{locale}').decode()
                assert text in html and 'ArtFrame' in html
            print('PASS: /zh and /en render over HTTP, API health is OK')
            creds = request(API+'/api/devices/register', {'device_sn':SN}, {'X-Bootstrap-Token':os.getenv('ARTFRAME_BOOTSTRAP_TOKEN','artframe-local-demo')})
            creds['api_url']=API
            (runtime/'credentials.json').write_text(json.dumps(creds))
            request(API+'/api/devices/pair', {'pair_code':creds['pair_code'], 'device_name':'QA temporary frame'})
            result = request(API+'/api/devices/push', {'device_id':SN,'artwork_id':'art_01'})
            assert result['status']=='queued'
            print('PASS: an offline frame receives a durable queued command')
            command = [str(ROOT/'apps/api/.venv/bin/python'), str(ROOT/'apps/device-agent/agent.py'), '--sn', SN, '--port', str(port), '--runtime', str(runtime)]
            child = subprocess.Popen(command, cwd=ROOT, stdout=log, stderr=subprocess.STDOUT)
            def applied():
                rows=request(API+'/api/commands?device_id='+SN)
                return rows and rows[0]['status']=='applied'
            eventually(applied)
            status = request(f'http://127.0.0.1:{port}/status')
            assert status['artwork']['id']=='art_01'
            assert b'<svg' in request(f"http://127.0.0.1:{port}"+status['artwork']['local_url'])
            print('PASS: real agent reconnects, downloads media, ACKs and serves cached image')
            request(API+'/api/playlists/push', {'device_id':SN,'artwork_ids':['art_02','art_04'],'interval_seconds':10,'matte_style':'gallery_black'})
            eventually(applied)
            first = request(f'http://127.0.0.1:{port}/status')['artwork']['id']
            eventually(lambda:request(f'http://127.0.0.1:{port}/status')['artwork']['id']!=first, timeout=13)
            assert request(f'http://127.0.0.1:{port}/status')['matte_style']=='gallery_black'
            print('PASS: real playlist rotates after 10 seconds with the selected mat')
            child.terminate(); child.wait(timeout=5)
            eventually(lambda: not next(d for d in request(API+'/api/devices') if d['id']==SN)['is_online'])
            result=request(API+'/api/devices/push', {'device_id':SN,'artwork_id':'art_06'})
            assert result['status']=='queued'
            child=subprocess.Popen(command, cwd=ROOT, stdout=log, stderr=subprocess.STDOUT)
            eventually(applied)
            assert request(f'http://127.0.0.1:{port}/status')['artwork']['id']=='art_06'
            print('PASS: agent restart preserves credentials/cache and receives the latest offline command')
            print('All live smoke checks passed. Browser click/visual checks are separate.')
        finally:
            if child and child.poll() is None:
                child.terminate(); child.wait(timeout=5)
            log.close()
            db_path=Path(os.getenv('ARTFRAME_DB', str(ROOT/'.runtime/artframe.db')))
            with sqlite3.connect(db_path) as conn:
                conn.execute('PRAGMA foreign_keys=ON')
                conn.execute('DELETE FROM playback_events WHERE device_id=?',(SN,))
                conn.execute('DELETE FROM commands WHERE device_id=?',(SN,))
                conn.execute('DELETE FROM devices WHERE id=?',(SN,))


if __name__=='__main__':
    main()
