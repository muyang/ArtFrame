#!/usr/bin/env python3
"""Live two-device wall test. Uses only temporary groups, assets and agents."""
import io
import json
import os
from pathlib import Path
import socket
import sqlite3
import subprocess
import tempfile
import time
from urllib.parse import urlencode
from urllib.request import Request,urlopen
import smoke_session  # noqa: E402  (installs the cookie + CSRF opener)
from PIL import Image

ROOT=Path(__file__).resolve().parents[1]
MEDIA_ROOT=Path(os.getenv('ARTFRAME_MEDIA',str(ROOT/'.runtime/media')))
WEB='http://127.0.0.1:3000'
API='http://127.0.0.1:8000'


def request(path,data=None,raw=False,headers=None):
    req=Request(path if path.startswith('http') else WEB+path,data=(data if raw else json.dumps(data).encode()) if data is not None else None,headers={'Content-Type':'application/json',**(headers or {})})
    with urlopen(req,timeout=20) as response:
        body=response.read()
        return json.loads(body) if 'application/json' in response.headers.get('Content-Type','') else body


def eventually(check,timeout=25):
    end=time.time()+timeout
    while time.time()<end:
        try:
            value=check()
            if value:return value
        except OSError:pass
        time.sleep(.15)
    raise AssertionError('Live wall test timed out')


def main():
    fixture=ROOT/'.runtime/qa-flower.mp4'
    if not fixture.exists():raise SystemExit('Place the Mozilla CC0 flower.mp4 test fixture at .runtime/qa-flower.mp4 first. See docs/screen-walls.md.')
    children=[];handles=[];creds=[];assets=[];group=None;scenes=[];deps=[]
    with tempfile.TemporaryDirectory(prefix='wall-smoke-',dir=ROOT/'.runtime') as temp:
        runtime=Path(temp)
        try:
            print(f"Signed in for smoke checks ({smoke_session.sign_in(API)})", flush=True)
            for i in range(2):
                sn=f'WALL-QA-{os.getpid()}-{i}'
                credentials=request(API+'/api/devices/register',{'device_sn':sn},headers={'X-Bootstrap-Token':os.getenv('ARTFRAME_BOOTSTRAP_TOKEN','artframe-local-demo')})
                credentials['api_url']=API;creds.append(credentials)
                request('/api/devices/pair',{'pair_code':credentials['pair_code'],'device_name':sn})
                folder=runtime/str(i);folder.mkdir();(folder/'credentials.json').write_text(json.dumps(credentials))
                with socket.socket() as sock:sock.bind(('127.0.0.1',0));port=sock.getsockname()[1]
                log=(folder/'agent.log').open('w');handles.append(log)
                process=subprocess.Popen([str(ROOT/'apps/api/.venv/bin/python'),str(ROOT/'apps/device-agent/agent.py'),'--sn',sn,'--port',str(port),'--runtime',str(folder)],stdout=log,stderr=subprocess.STDOUT,cwd=ROOT)
                children.append((process,port))
            def ready():
                devices=request('/api/devices')
                return all(any(d['id']==c['device_id'] and d['is_online'] and 'wall_v1' in d['capabilities'] for d in devices) for c in creds)
            eventually(ready)
            image=Image.new('RGB',(256,64),'red');image.paste('blue',(128,0,256,64));stream=io.BytesIO();image.save(stream,'PNG')
            params={'title_zh':'Wall QA image','title_en':'Wall QA image','creator':'Wall QA','category':'photography','rights_confirmed':'true'}
            photo=request('/api/artworks/upload?'+urlencode(params),stream.getvalue(),raw=True);assets.append(photo)
            video=request('/api/artworks/upload?'+urlencode({**params,'title_zh':'Wall QA video','title_en':'Wall QA video','category':'motion','media_type':'video'}),fixture.read_bytes(),raw=True,headers={'Content-Type':'video/mp4'});assets.append(video)
            assert video['media_type']=='video' and 4<video['duration_seconds']<6
            print('PASS: two real agents advertise wall/video capability; real H.264 MP4 uploaded',flush=True)
            group=request('/api/screen-groups',{'name':'Wall QA group','rows':1,'columns':2,'cell_width':128,'cell_height':64,'device_ids':[c['device_id'] for c in creds]})
            mapped=request('/api/screen-scenes',{'name':'Wall QA mapped','group_id':group['id'],'group_version':1,'mode':'mapped','assignments':[{'position':0,'artwork_ids':[photo['id']]},{'position':1,'artwork_ids':[video['id']]}]});scenes.append(mapped)
            dep=request(f"/api/screen-scenes/{mapped['id']}/deploy",{'scene_version':1});deps.append(dep['id'])
            def applied(dep_id):
                rows=request('/api/wall-deployments');row=next((d for d in rows if d['id']==dep_id),None)
                return row if row and row['state']=='applied' else None
            result=eventually(lambda:applied(dep['id']))
            states=[request(f'http://127.0.0.1:{port}/status') for _,port in children]
            assert states[0]['artwork']['id']==photo['id'] and states[1]['artwork']['id']==video['id']
            assert all(s['deployment_id']==dep['id'] for s in states)
            video_url=f"http://127.0.0.1:{children[1][1]}"+states[1]['artwork']['local_url']
            chunk=request(video_url,headers={'Range':'bytes=0-63'})
            assert chunk==fixture.read_bytes()[:64]
            print('PASS: prepare barrier, coordinated activation, image/video slot mapping and video Range cache',flush=True)
            span=request('/api/screen-scenes',{'name':'Wall QA panorama','group_id':group['id'],'group_version':1,'mode':'span','source_artwork_id':photo['id'],'fit':'cover'});scenes.append(span)
            dep=request(f"/api/screen-scenes/{span['id']}/deploy",{'scene_version':1});deps.append(dep['id'])
            eventually(lambda:applied(dep['id']))
            colors=[]
            for _,port in children:
                state=request(f'http://127.0.0.1:{port}/status');assert state['matte_style']=='none'
                with Image.open(io.BytesIO(request(f'http://127.0.0.1:{port}'+state['artwork']['local_url']))) as tile:
                    assert tile.size==(128,64);colors.append(tile.getpixel((64,32)))
            assert colors[0][0]>240 and colors[1][2]>240
            print('PASS: real panorama sliced into ordered red/blue tiles, cached and applied across both agents',flush=True)
            print('All wall smoke checks passed. Browser rendering/frame synchronization are separate checks.',flush=True)
        finally:
            for process,_ in children:
                if process.poll() is None:process.terminate();process.wait(timeout=5)
            for handle in handles:handle.close()
            db_path=os.getenv('ARTFRAME_DB',str(ROOT/'.runtime/artframe.db'))
            with sqlite3.connect(db_path) as conn:
                conn.execute('PRAGMA foreign_keys=ON')
                for c in creds:
                    conn.execute('DELETE FROM playback_events WHERE device_id=?',(c['device_id'],))
                    conn.execute('DELETE FROM commands WHERE device_id=?',(c['device_id'],))
                for dep_id in deps:
                    names=[r[0] for r in conn.execute('SELECT file_name FROM wall_tiles WHERE deployment_id=?',(dep_id,))]
                    conn.execute('DELETE FROM wall_tiles WHERE deployment_id=?',(dep_id,));conn.execute('DELETE FROM wall_deployments WHERE id=?',(dep_id,))
                    for name in names:(MEDIA_ROOT/name).unlink(missing_ok=True)
                for s in scenes:conn.execute('DELETE FROM screen_scenes WHERE id=?',(s['id'],))
                if group:conn.execute('DELETE FROM screen_groups WHERE id=?',(group['id'],))
                for c in creds:conn.execute('DELETE FROM devices WHERE id=?',(c['device_id'],))
                for a in assets:
                    conn.execute('DELETE FROM artworks WHERE id=?',(a['id'],));(MEDIA_ROOT/Path(a['image_url']).name).unlink(missing_ok=True)


if __name__=='__main__':main()
