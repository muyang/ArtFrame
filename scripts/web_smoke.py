#!/usr/bin/env python3
"""Exercise uploads, saved playlists and JPEG playback against the running Web proxy."""
import io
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

from PIL import Image

ROOT=Path(__file__).resolve().parents[1]
WEB='http://127.0.0.1:3000'
API='http://127.0.0.1:8000'
SN=f'WEB-QA-{os.getpid()}'


def request(url,data=None,method=None,headers=None,raw=False):
    content=data if raw else json.dumps(data).encode() if data is not None else None
    req=Request(url,data=content,method=method,headers={'Content-Type':'application/json',**(headers or {})})
    with urlopen(req,timeout=15) as response:
        body=response.read()
        return json.loads(body) if 'application/json' in response.headers.get('Content-Type','') else body


def eventually(check,timeout=20):
    deadline=time.time()+timeout
    while time.time()<deadline:
        try:
            value=check()
            if value:return value
        except OSError:pass
        time.sleep(.2)
    raise AssertionError('Timed out waiting for live condition')


def main():
    child=None;art=None;playlist=None
    with socket.socket() as sock:
        sock.bind(('127.0.0.1',0));port=sock.getsockname()[1]
    with tempfile.TemporaryDirectory(prefix='web-smoke-',dir=ROOT/'.runtime') as tmp:
        temp=Path(tmp);log=(temp/'agent.log').open('w')
        try:
            print(f"Signed in for smoke checks ({smoke_session.sign_in(API)})", flush=True)
            for locale in ('zh','en'):
                assert b'ArtFrame' in request(f'{WEB}/{locale}')
            image=Image.new('RGB',(320,240),'#77aa99');output=io.BytesIO();image.save(output,'PNG')
            from urllib.parse import urlencode
            params=urlencode({'title_zh':'QA uploaded photo','title_en':'QA uploaded photo','category':'photography','creator':'QA smoke','rights_confirmed':'true'})
            art=request(WEB+'/api/artworks/upload?'+params,output.getvalue(),headers={'Content-Type':'image/png'},raw=True)
            assert art['source']=='upload' and art['width']==320
            data=request(WEB+art['image_url']);assert data[:2]==b'\xff\xd8'
            print('PASS: upload through Next proxy, media normalization and JPEG proxy download',flush=True)
            updated=request(WEB+'/api/artworks/'+art['id'],{'version':art['version'],'is_favorite':True,'description':'QA metadata'},method='PATCH')
            assert updated['is_favorite'] and updated['description']=='QA metadata'
            try:request(WEB+'/api/artworks/'+art['id'],{'version':1,'description':'stale'},method='PATCH')
            except HTTPError as error:assert error.code==409
            else:raise AssertionError('Stale metadata update was accepted')
            fields={'name':'QA test playlist','artwork_ids':[art['id'],'art_04'],'interval_seconds':10,'matte_style':'none'}
            playlist=request(WEB+'/api/saved-playlists',fields)
            playlist=request(WEB+'/api/saved-playlists/'+playlist['id'],{**fields,'artwork_ids':['art_04',art['id']],'version':playlist['version']},method='PUT')
            assert playlist['version']==2 and playlist['artwork_ids'][1]==art['id']
            assert any(p['id']==playlist['id'] for p in request(WEB+'/api/saved-playlists'))
            print('PASS: favorite and metadata persistence, version conflict, saved playlist order',flush=True)
            creds=request(API+'/api/devices/register',{'device_sn':SN},headers={'X-Bootstrap-Token':os.getenv('ARTFRAME_BOOTSTRAP_TOKEN','artframe-local-demo')})
            creds['api_url']=API;(temp/'credentials.json').write_text(json.dumps(creds))
            request(API+'/api/devices/pair',{'pair_code':creds['pair_code'],'device_name':SN})
            grouped=request(WEB+'/api/devices/batch-group',{'device_ids':[SN,'WEB-QA-MISSING'],'group_name':'QA temporary'})
            assert [r['status'] for r in grouped['results']]==['updated','failed']
            deployed=request(WEB+'/api/deployments',{'device_ids':[SN,'WEB-QA-MISSING'],'playlist_id':playlist['id'],'playlist_version':playlist['version']})
            assert deployed['results'][0]['status']=='queued' and deployed['results'][1]['status']=='failed'
            child=subprocess.Popen([str(ROOT/'apps/api/.venv/bin/python'),str(ROOT/'apps/device-agent/agent.py'),'--sn',SN,'--port',str(port),'--runtime',str(temp)],cwd=ROOT,stdout=log,stderr=subprocess.STDOUT)
            def applied():
                rows=request(API+'/api/commands?device_id='+SN)
                return rows and rows[0]['status']=='applied'
            eventually(applied)
            player=f'http://127.0.0.1:{port}'
            status=eventually(lambda:(s if (s:=request(player+'/status'))['artwork'] and s['artwork']['id']==art['id'] else None),timeout=14)
            cached=request(player+status['artwork']['local_url']);assert cached==data
            print('PASS: partial batch results, offline queue, real JPEG cache and playlist rotation',flush=True)
            request(WEB+'/api/saved-playlists/'+playlist['id']+'?version='+str(playlist['version']),{},method='DELETE')
            playlist=None
            assert not any(p['name']=='QA test playlist' for p in request(WEB+'/api/saved-playlists'))
            print('PASS: saved playlist deletion; all Web management smoke checks passed',flush=True)
        finally:
            if child and child.poll() is None:
                child.terminate();child.wait(timeout=5)
            log.close()
            with sqlite3.connect(os.getenv('ARTFRAME_DB',str(ROOT/'.runtime/artframe.db'))) as conn:
                conn.execute('PRAGMA foreign_keys=ON')
                conn.execute('DELETE FROM playback_events WHERE device_id=?',(SN,))
                conn.execute('DELETE FROM commands WHERE device_id=?',(SN,))
                conn.execute('DELETE FROM devices WHERE id=?',(SN,))
                if playlist:conn.execute('DELETE FROM saved_playlists WHERE id=?',(playlist['id'],))
                if art:conn.execute('DELETE FROM artworks WHERE id=?',(art['id'],))
            if art:
                file=Path(os.getenv('ARTFRAME_MEDIA',str(ROOT/'.runtime/media')))/Path(art['image_url']).name
                file.unlink(missing_ok=True)


if __name__=='__main__':main()
