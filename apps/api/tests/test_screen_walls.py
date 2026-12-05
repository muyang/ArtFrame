import io
import json
import struct
from contextlib import ExitStack

import pytest
from fastapi.testclient import TestClient
from PIL import Image
from apps.api.app import main
from apps.api.app.video import inspect_mp4


@pytest.fixture
def client(tmp_path,monkeypatch):
    monkeypatch.setattr(main,'DB_PATH',tmp_path/'walls.db')
    monkeypatch.setattr(main,'MEDIA_DIR',tmp_path/'media')
    main.CONNECTED.clear()
    with TestClient(main.app) as client:yield client
    main.CONNECTED.clear()


def devices(client,count=2):
    creds=[]
    for i in range(count):
        item=client.post('/api/devices/register',headers={'X-Bootstrap-Token':main.BOOTSTRAP_TOKEN},json={'device_sn':f'WALL-{i:03}'}).json()
        assert client.post('/api/devices/pair',json={'pair_code':item['pair_code'],'device_name':f'Screen {i+1}'}).status_code==200
        creds.append(item)
    with main.db() as conn:
        conn.execute('UPDATE devices SET capabilities=?',(json.dumps(['image','video','wall_v1','wall_svg_tiles']),))
    return creds


def group(client,creds,**overrides):
    response=client.post('/api/screen-groups',json={'name':'Gallery','rows':1,'columns':len(creds),'cell_width':64,'cell_height':64,'device_ids':[d['device_id'] for d in creds],**overrides})
    assert response.status_code==201,response.text
    return response.json()


def scene(client,group,**overrides):
    response=client.post('/api/screen-scenes',json={'name':'Triptych','group_id':group['id'],'group_version':group['version'],'mode':'mapped',
                        'assignments':[{'position':i,'artwork_ids':[f'art_{i+1:02}']} for i in range(len(group['device_ids']))],**overrides})
    assert response.status_code==201,response.text
    return response.json()


def upload(client,image):
    output=io.BytesIO();image.save(output,'PNG')
    response=client.post('/api/artworks/upload',params={'title_zh':'Panorama','title_en':'Panorama','creator':'Test','category':'photography','rights_confirmed':True},content=output.getvalue())
    assert response.status_code==201,response.text
    return response.json()


def deploy(client,scene,online=False):
    return client.post('/api/screen-scenes/'+scene['id']+'/deploy',json={'scene_version':scene['version'],'require_all_online':online})


def connect(stack,client,creds):
    return [stack.enter_context(client.websocket_connect('/ws/device/'+item['device_id'],headers={'Authorization':'Bearer '+item['device_token']})) for item in creds]


def test_group_positions_versions_and_device_uniqueness(client):
    creds=devices(client);saved=group(client,creds)
    assert saved['device_ids']==[d['device_id'] for d in creds]
    fields={**saved,'device_ids':list(reversed(saved['device_ids']))}
    changed=client.put('/api/screen-groups/'+saved['id'],json=fields)
    assert changed.status_code==200 and changed.json()['version']==2
    assert changed.json()['device_ids']==list(reversed(saved['device_ids']))
    assert client.put('/api/screen-groups/'+saved['id'],json=fields).status_code==409
    fields={**fields,'version':2,'device_ids':[creds[0]['device_id']]*2}
    assert client.put('/api/screen-groups/'+saved['id'],json=fields).status_code==422
    assert client.get('/api/screen-groups').json()[0]['version']==2


def test_create_group_accepts_new_draft_from_an_already_open_console(client):
    registered = devices(client, 4)
    result = client.post('/api/screen-groups', json={
        'id': '', 'name': '2×2 Wall', 'rows': 2, 'columns': 2,
        'cell_width': 1920, 'cell_height': 1080, 'gap_x': 0, 'gap_y': 0,
        'device_ids': [device['device_id'] for device in registered], 'version': 0,
    })
    assert result.status_code == 201, result.text
    assert result.json()['version'] == 1


def test_group_refuses_missing_slots_unknown_devices_and_resolution(client):
    creds=devices(client)
    base={'name':'Wall','rows':1,'columns':2,'device_ids':[d['device_id'] for d in creds]}
    for fields in [{**base,'device_ids':[creds[0]['device_id']]},{**base,'device_ids':['MISSING',creds[0]['device_id']]},{**base,'cell_width':3840,'cell_height':3840}]:
        assert client.post('/api/screen-groups',json=fields).status_code==422
    assert client.get('/api/screen-groups').json()==[]


def test_scene_requires_every_position_and_checks_stale_layout(client):
    g=group(client,devices(client));s=scene(client,g)
    fields={**s,'assignments':[{'position':0,'artwork_ids':['art_01']}]}
    assert client.put('/api/screen-scenes/'+s['id'],json=fields).status_code==422
    assert client.put('/api/screen-groups/'+g['id'],json={**g,'name':'Changed'}).status_code==200
    assert deploy(client,s).status_code==409
    assert client.get('/api/wall-deployments').json()==[]
    assert client.put('/api/screen-scenes/'+s['id'],json={**s,'group_version':2}).status_code==200


def test_online_and_agent_capability_gates_prevent_partial_creation(client):
    creds=devices(client);g=group(client,creds);s=scene(client,g)
    assert deploy(client,s,online=True).json()['detail']=='screen_group_offline'
    with main.db() as conn:conn.execute("UPDATE devices SET capabilities='[]' WHERE id=?",(creds[1]['device_id'],))
    assert deploy(client,s).json()['detail']=='device_wall_unsupported'
    assert client.get('/api/commands').json()==[]


def test_prepare_barrier_preserves_old_content_and_activates_same_timestamp(client):
    creds=devices(client);g=group(client,creds);s=scene(client,g)
    with ExitStack() as stack:
        peers=connect(stack,client,creds)
        result=deploy(client,s,online=True);assert result.status_code==202,result.text
        messages=[ws.receive_json() for ws in peers]
        assert all(m['phase']=='prepare' for m in messages)
        assert [m['artworks'][0]['id'] for m in messages]==['art_01','art_02']
        peers[0].send_json({'type':'ack','command_id':messages[0]['command_id'],'status':'prepared'})
        peers[0].send_json({'type':'heartbeat'});assert peers[0].receive_json()['type']=='heartbeat_ack'
        assert client.get('/api/wall-deployments').json()[0]['state']=='preparing'
        assert all(d['current_artwork_id'] is None for d in client.get('/api/devices').json())
        peers[1].send_json({'type':'ack','command_id':messages[1]['command_id'],'status':'prepared'})
        activate=[ws.receive_json() for ws in peers]
        assert all(m['phase']=='activate' for m in activate)
        assert activate[0]['activate_at']==activate[1]['activate_at']
        for ws,m in zip(peers,activate):ws.send_json({'type':'ack','command_id':m['command_id'],'status':'applied'})
        peers[1].send_json({'type':'heartbeat'});peers[1].receive_json()
        assert client.get('/api/wall-deployments').json()[0]['state']=='applied'
        assert [d['current_artwork_id'] for d in client.get('/api/devices').json()]==['art_01','art_02']


def test_failed_cache_cancels_group_without_advancing_content(client):
    creds=devices(client);g=group(client,creds);s=scene(client,g)
    with ExitStack() as stack:
        peers=connect(stack,client,creds);deploy(client,s)
        messages=[ws.receive_json() for ws in peers]
        peers[0].send_json({'type':'ack','command_id':messages[0]['command_id'],'status':'failed','error':'disk full'})
        peers[0].send_json({'type':'heartbeat'});peers[0].receive_json()
        state=client.get('/api/wall-deployments').json()[0]
        assert state['state']=='failed'
        assert sorted(t['status'] for t in state['targets'])==['cancelled','failed']
        assert all(d['current_artwork_id'] is None for d in client.get('/api/devices').json())


def test_new_single_push_supersedes_entire_pending_scene(client):
    creds=devices(client);g=group(client,creds);s=scene(client,g)
    first=deploy(client,s).json()
    assert client.post('/api/devices/push',json={'device_id':creds[0]['device_id'],'artwork_id':'art_07'}).status_code==202
    state=next(d for d in client.get('/api/wall-deployments').json() if d['id']==first['id'])
    assert state['state']=='superseded' and all(c['status']=='superseded' for c in state['targets'])


def test_panorama_tiles_keep_order_and_skip_bezel_region(client):
    creds=devices(client);g=group(client,creds,gap_x=8)
    image=Image.new('RGB',(136,64),'green');image.paste('red',(0,0,64,64));image.paste('blue',(72,0,136,64))
    art=upload(client,image)
    s=scene(client,g,mode='span',assignments=[],source_artwork_id=art['id'])
    result=deploy(client,s);assert result.status_code==202,result.text
    with main.db() as conn:
        rows=conn.execute('SELECT payload FROM commands WHERE wall_deployment_id=? ORDER BY rowid',(result.json()['id'],)).fetchall()
    colors=[]
    for row in rows:
        payload=json.loads(row['payload']);assert payload['matte_style']=='none'
        tile=client.get(payload['artworks'][0]['image_url'])
        with Image.open(io.BytesIO(tile.content)) as bitmap:
            assert bitmap.size==(64,64);colors.append(bitmap.getpixel((32,32)))
    assert colors[0][0]>240 and colors[0][2]<20
    assert colors[1][2]>240 and colors[1][0]<20
    assert len(client.get('/api/artworks').json())==8 # generated tiles do not pollute the library


def test_panorama_contain_has_black_padding(client):
    g=group(client,devices(client));art=upload(client,Image.new('RGB',(128,32),'white'))
    s=scene(client,g,mode='span',assignments=[],source_artwork_id=art['id'],fit='contain')
    result=deploy(client,s)
    with main.db() as conn:payload=json.loads(conn.execute('SELECT payload FROM commands WHERE wall_deployment_id=?',(result.json()['id'],)).fetchone()[0])
    with Image.open(io.BytesIO(client.get(payload['artworks'][0]['image_url']).content)) as tile:
        assert max(tile.getpixel((32,0)))<15 and min(tile.getpixel((32,32)))>240


def test_keeps_group_history_on_scene_delete(client):
    g=group(client,devices(client))
    s=scene(client,g);dep=deploy(client,s).json()
    assert client.delete('/api/screen-groups/'+g['id']+'?version=1').status_code==409
    assert client.delete('/api/screen-scenes/'+s['id']+'?version=1').status_code==200
    assert client.delete('/api/screen-groups/'+g['id']+'?version=1').status_code==200
    history=client.get('/api/wall-deployments').json()[0]
    assert history['scene_id'] is None and history['snapshot']['scene']['name']=='Triptych'


def box(kind,payload):return struct.pack('>I4s',len(payload)+8,kind)+payload


def mp4_metadata(codec=b'avc1',width=320,height=180,duration=2000):
    sample=bytearray(78);struct.pack_into('>HH',sample,24,width,height)
    sample=bytes(sample)+box(b'avcC',bytes([1,66,0,30,255,225,0]))
    stsd=box(b'stsd',b'\0'*4+struct.pack('>I',1)+box(codec,sample))
    mdhd=box(b'mdhd',b'\0'*12+struct.pack('>II',1000,duration)+b'\0'*4)
    hdlr=box(b'hdlr',b'\0'*8+b'vide'+b'\0'*12)
    mdia=box(b'mdia',mdhd+hdlr+box(b'minf',box(b'stbl',stsd)))
    return box(b'ftyp',b'isom\0\0\0\0mp42')+box(b'moov',box(b'trak',mdia))+box(b'mdat',b'opaque compressed samples')


def test_mp4_metadata_limits_and_codec_validation():
    assert inspect_mp4(mp4_metadata())==(320,180,2)
    from fastapi import HTTPException
    for data in (b'not a video',mp4_metadata(codec=b'hev1'),mp4_metadata(duration=301000),mp4_metadata(width=4000),mp4_metadata()[:-5]):
        with pytest.raises(HTTPException):inspect_mp4(data)


def test_mp4_upload_media_type_range_and_video_capability(client):
    creds=devices(client,1)
    params={'title_zh':'Video','title_en':'Video','creator':'Test','category':'motion','rights_confirmed':True,'media_type':'video'}
    response=client.post('/api/artworks/upload',params=params,content=mp4_metadata())
    assert response.status_code==201,response.text
    art=response.json();assert art['media_type']=='video' and art['duration_seconds']==2
    chunk=client.get(art['image_url'],headers={'Range':'bytes=0-15'})
    assert chunk.status_code==206 and chunk.content==mp4_metadata()[:16]
    with main.db() as conn:conn.execute("UPDATE devices SET capabilities='[]'")
    assert client.post('/api/devices/push',json={'device_id':creds[0]['device_id'],'artwork_id':art['id']}).status_code==409


def test_scheduled_scene_is_cancelled_on_all_peers_and_late_ack_is_ignored(client):
    creds=devices(client);g=group(client,creds);s=scene(client,g)
    with ExitStack() as stack:
        peers=connect(stack,client,creds);dep=deploy(client,s).json()
        messages=[ws.receive_json() for ws in peers]
        for ws,message in zip(peers,messages):ws.send_json({'type':'ack','command_id':message['command_id'],'status':'prepared'})
        activate=[ws.receive_json() for ws in peers]
        assert all(m['phase']=='activate' for m in activate)
        assert client.post('/api/devices/push',json={'device_id':creds[0]['device_id'],'artwork_id':'art_07'}).status_code==202
        assert all(ws.receive_json()['action']=='CANCEL_SCENE' for ws in peers)
        assert peers[0].receive_json()['artworks'][0]['id']=='art_07'
        peers[1].send_json({'type':'ack','command_id':activate[1]['command_id'],'status':'applied'})
        peers[1].send_json({'type':'heartbeat'});peers[1].receive_json()
        history=next(row for row in client.get('/api/wall-deployments').json() if row['id']==dep['id'])
        assert history['state']=='superseded' and all(r['status']=='superseded' for r in history['targets'])


def test_preparation_expiry_cancels_other_targets(client):
    creds=devices(client);g=group(client,creds);s=scene(client,g);dep=deploy(client,s).json()
    with main.db() as conn:conn.execute('UPDATE commands SET expires_at=0 WHERE id=?',(dep['targets'][0]['command_id'],))
    client.portal.call(main.walls.advance_deployments)
    history=client.get('/api/wall-deployments').json()[0]
    assert history['state']=='failed'
    assert sorted(r['status'] for r in history['targets'])==['cancelled','expired']


def test_two_dimensional_tiles_follow_row_major_device_positions(client):
    creds=devices(client,4);g=group(client,creds,rows=2,columns=2)
    image=Image.new('RGB',(128,128),'red')
    image.paste('green',(64,0,128,64));image.paste('blue',(0,64,64,128));image.paste('white',(64,64,128,128))
    art=upload(client,image);s=scene(client,g,mode='span',assignments=[],source_artwork_id=art['id'])
    dep=deploy(client,s).json()
    with main.db() as conn:
        rows=conn.execute('SELECT device_id,payload FROM commands WHERE wall_deployment_id=? ORDER BY rowid',(dep['id'],)).fetchall()
    colors=[]
    for index,row in enumerate(rows):
        payload=json.loads(row['payload']);assert payload['position']==index and row['device_id']==creds[index]['device_id']
        with Image.open(io.BytesIO(client.get(payload['artworks'][0]['image_url']).content)) as bitmap:colors.append(bitmap.getpixel((32,32)))
    assert colors[0][0]>240 and colors[1][1]>100 and colors[1][0]<20 and colors[2][2]>240 and min(colors[3])>240


def test_library_group_push_slices_each_image_and_preview_tracks_applied_content(client):
    import xml.etree.ElementTree as ET

    creds = devices(client, 3)
    layout = group(client, creds[:2], gap_x=8)
    raster = upload(client, Image.new('RGB', (136, 64), 'red'))
    target = f"/api/screen-groups/{layout['id']}/push"
    fields = {'group_version': 1, 'artwork_ids': ['art_04', raster['id']], 'interval_seconds': 10}

    with ExitStack() as stack:
        screens = connect(stack, client, creds)
        independent_id = creds[2]['device_id']
        independent = client.post('/api/devices/push', json={'device_id': independent_id, 'artwork_id': 'art_01'}).json()
        screens[2].receive_json()
        screens[2].send_json({'type': 'ack', 'command_id': independent['command_id'], 'status': 'applied'})
        screens[2].send_json({'type': 'heartbeat'})
        screens[2].receive_json()

        response = client.post(target, json=fields)
        assert response.status_code == 202, response.text
        assert response.json()['scene_id'] is None
        assert client.get('/api/screen-scenes').json() == []
        preparations = [ws.receive_json() for ws in screens[:2]]
        expected_boxes = ['0 0 64 64', '72 0 64 64']
        for payload, box in zip(preparations, expected_boxes):
            assert [art['id'] for art in payload['artworks']] == fields['artwork_ids']
            svg_url, jpeg_url = [art['image_url'] for art in payload['artworks']]
            svg = client.get(svg_url)
            assert svg.headers['content-type'] == 'image/svg+xml'
            assert ET.fromstring(svg.content).get('viewBox') == box
            assert client.get(jpeg_url).headers['content-type'] == 'image/jpeg'

        preview = client.get('/api/screen-preview').json()
        assert preview['groups'][0]['device_ids'] == layout['device_ids']
        assert all(screen['playback'] is None for screen in preview['screens'][:2])
        assert preview['screens'][2]['playback']['artworks'][0]['id'] == 'art_01'
        for ws, payload in zip(screens, preparations):
            ws.send_json({'type': 'ack', 'command_id': payload['command_id'], 'status': 'prepared'})
        activations = [ws.receive_json() for ws in screens[:2]]
        for ws, payload in zip(screens, activations):
            ws.send_json({'type': 'ack', 'command_id': payload['command_id'], 'status': 'applied'})
            ws.send_json({'type': 'heartbeat'})
            assert ws.receive_json()['type'] == 'heartbeat_ack'

        preview = client.get('/api/screen-preview').json()
        grouped = preview['screens'][:2]
        assert all(screen['playback']['started_at'] == activations[0]['activate_at'] for screen in grouped)
        assert [screen['playback']['artworks'][0]['image_url'] for screen in grouped] == [item['artworks'][0]['image_url'] for item in preparations]


def test_direct_group_push_rejects_video_stale_layout_and_old_vector_player(client):
    layout = group(client, devices(client))
    target = f"/api/screen-groups/{layout['id']}/push"
    params = {'title_zh': 'Video', 'title_en': 'Video', 'creator': 'Test', 'category': 'motion', 'rights_confirmed': True, 'media_type': 'video'}
    video = client.post('/api/artworks/upload', params=params, content=mp4_metadata()).json()
    assert client.post(target, json={'group_version': 1, 'artwork_ids': [video['id']]}).json()['detail'] == 'span_raster_required'
    assert client.post(target, json={'group_version': 2, 'artwork_ids': ['art_04']}).json()['detail'] == 'screen_layout_changed'
    with main.db() as conn:
        conn.execute('UPDATE devices SET capabilities=?', (json.dumps(['wall_v1']),))
    assert client.post(target, json={'group_version': 1, 'artwork_ids': ['art_04']}).json()['detail'] == 'device_vector_tiles_unsupported'
    assert client.get('/api/wall-deployments').json() == []
