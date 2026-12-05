import hashlib
import io

import pytest
from PIL import Image
from fastapi.testclient import TestClient
from apps.api.app import main


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(main, 'DB_PATH', tmp_path / 'web.db')
    monkeypatch.setattr(main, 'MEDIA_DIR', tmp_path / 'media')
    main.CONNECTED.clear()
    with TestClient(main.app) as client:
        yield client
    main.CONNECTED.clear()


def photo(format='PNG', size=(128, 64)):
    output=io.BytesIO()
    image=Image.new('RGB', size, '#619273')
    exif=Image.Exif();exif[270]='private camera information'
    image.save(output, format=format, exif=exif)
    return output.getvalue()


def upload(client, **overrides):
    params={'title_zh':'Test photo','title_en':'Test photo','creator':'Test author','category':'photography','rights_confirmed':'true',**overrides}
    return client.post('/api/artworks/upload', params=params, content=photo(), headers={'Content-Type':'image/png'})


def register(client, sn, bound=True):
    response=client.post('/api/devices/register', headers={'X-Bootstrap-Token':main.BOOTSTRAP_TOKEN}, json={'device_sn':sn})
    assert response.status_code==201
    if bound:
        assert client.post('/api/devices/pair', json={'pair_code':response.json()['pair_code'],'device_name':sn}).status_code==200


def playlist(client, **overrides):
    return client.post('/api/saved-playlists', json={'name':'Sunday','artwork_ids':['art_01','art_02'],'interval_seconds':15,'matte_style':'gallery_black',**overrides})


def test_uploaded_photo_is_clean_immutable_and_playable(client):
    response=upload(client)
    assert response.status_code==201
    art=response.json()
    assert art['source']=='upload' and art['rights']=='personal'
    assert art['width']==128 and art['height']==64
    media=client.get(art['image_url'])
    assert media.status_code==200 and media.headers['content-type']=='image/jpeg'
    assert hashlib.sha256(media.content).hexdigest()==art['checksum']
    with Image.open(io.BytesIO(media.content)) as normalized:
        assert not normalized.getexif() and normalized.format=='JPEG'
    assert client.get('/uploads/../credentials.json').status_code==404
    register(client,'PHOTO-001')
    assert client.post('/api/devices/push',json={'device_id':'PHOTO-001','artwork_id':art['id']}).status_code==202


def test_upload_requires_rights_and_valid_metadata(client):
    assert upload(client,rights_confirmed='false').status_code==422
    assert upload(client,category='invalid').status_code==422
    assert upload(client,title_en=' ').status_code==422
    assert list(main.MEDIA_DIR.iterdir())==[]


@pytest.mark.parametrize('body',[b'<svg><script>alert(1)</script></svg>',b'garbage',b''])
def test_upload_rejects_non_raster_content(client,body):
    params={'title_zh':'Test','title_en':'Test','creator':'Test','category':'guofeng','rights_confirmed':True}
    response=client.post('/api/artworks/upload',params=params,content=body,headers={'Content-Type':'image/png'})
    assert response.status_code==422
    assert list(main.MEDIA_DIR.iterdir())==[]


def test_upload_limits_dimensions_animation_and_stream_size(client):
    from apps.api.app.media import normalize_image
    from fastapi import HTTPException
    with pytest.raises(HTTPException) as error:
        normalize_image(photo(size=(8,8)))
    assert error.value.detail=='image_dimensions_invalid'
    output=io.BytesIO()
    Image.new('RGB',(20,20),'red').save(output,'WEBP',save_all=True,append_images=[Image.new('RGB',(20,20),'blue')],duration=100,loop=0)
    with pytest.raises(HTTPException):
        normalize_image(output.getvalue())
    params={'title_zh':'Test','title_en':'Test','creator':'Test','category':'photography','rights_confirmed':True}
    assert client.post('/api/artworks/upload',params=params,content=b'x'*(8*1024*1024+1)).status_code==413


def test_metadata_favorites_and_stale_version_protection(client):
    art=upload(client).json()
    response=client.patch('/api/artworks/'+art['id'],json={'version':art['version'],'title_en':'A new title','is_favorite':True,'description':'A quiet room'})
    assert response.status_code==200
    updated=response.json()
    assert updated['is_favorite'] and updated['version']==art['version']+1
    assert client.patch('/api/artworks/'+art['id'],json={'version':art['version'],'title_en':'Lost change'}).status_code==409
    assert client.patch('/api/artworks/'+art['id'],json={'version':updated['version'],'title_en':'  '}).status_code==422
    assert len(client.get('/api/artworks?q=A%20new%20title').json())==1


def test_playlist_crud_order_persistence_and_versioning(client):
    response=playlist(client);assert response.status_code==201
    saved=response.json();assert saved['artwork_ids']==['art_01','art_02']
    url='/api/saved-playlists/'+saved['id']
    fields={'name':'Gallery','artwork_ids':['art_02','art_01'],'interval_seconds':20,'matte_style':'none','version':1}
    updated=client.put(url,json=fields)
    assert updated.status_code==200 and updated.json()['version']==2
    assert updated.json()['artwork_ids']==['art_02','art_01']
    assert client.put(url,json=fields).status_code==409
    main.initialize()
    assert client.get('/api/saved-playlists').json()[0]['name']=='Gallery'
    assert client.delete(url+'?version=1').status_code==409
    assert client.delete(url+'?version=2').status_code==200
    with main.db() as conn:
        assert conn.execute('SELECT COUNT(*) FROM playlist_items').fetchone()[0]==0


def test_invalid_playlist_does_not_change_existing_playlist(client):
    saved=playlist(client).json()
    assert playlist(client,name='  ').status_code==422
    assert playlist(client,artwork_ids=['art_01','art_01']).status_code==422
    assert playlist(client,artwork_ids=['missing']).status_code==404
    assert playlist(client,artwork_ids=[]).status_code==422
    assert client.put('/api/saved-playlists/'+saved['id'],json={'version':1,'name':'Broken','artwork_ids':['missing']}).status_code==404
    assert client.get('/api/saved-playlists').json()[0]==saved


def test_batch_deployment_partial_results_and_version_snapshot(client):
    register(client,'BATCH-001');register(client,'BATCH-002',False)
    saved=playlist(client).json()
    fields={'device_ids':['BATCH-001','BATCH-002','MISSING','BATCH-001'],'playlist_id':saved['id'],'playlist_version':saved['version']}
    response=client.post('/api/deployments',json=fields)
    assert response.status_code==202
    rows=response.json()['results']
    assert len(rows)==3
    assert rows[0]['status']=='queued' and rows[1]['error']=='device_not_bound' and rows[2]['error']=='device_not_found'
    assert client.post('/api/deployments',json={**fields,'playlist_version':99}).status_code==409
    commands=client.get('/api/commands').json()
    assert len(commands)==1
    with main.db() as conn:
        import json
        payload=json.loads(conn.execute('SELECT payload FROM commands').fetchone()['payload'])
        assert [a['id'] for a in payload['artworks']]==saved['artwork_ids']
        assert payload['interval_seconds']==15 and payload['matte_style']=='gallery_black'


def test_batch_group_only_changes_bound_frames(client):
    register(client,'GROUP-001');register(client,'GROUP-002',False)
    fields={'device_ids':['GROUP-001','GROUP-002','MISSING'],'group_name':'Living room'}
    response=client.post('/api/devices/batch-group',json=fields)
    assert [r['status'] for r in response.json()['results']]==['updated','failed','failed']
    assert client.get('/api/devices').json()[0]['group_name']=='Living room'
    assert client.post('/api/devices/batch-group',json={**fields,'group_name':' '}).status_code==422


def test_initialization_is_idempotent_and_preserves_devices(client):
    register(client,'MIGRATION-001')
    main.initialize();main.initialize()
    assert client.get('/api/devices').json()[0]['id']=='MIGRATION-001'
    assert len(client.get('/api/artworks').json())==7


def test_legacy_artwork_schema_migrates_without_overwriting_content(client, tmp_path, monkeypatch):
    import sqlite3
    legacy=tmp_path/'legacy.db'
    with sqlite3.connect(legacy) as conn:
        conn.execute('''CREATE TABLE artworks (id TEXT PRIMARY KEY,title_zh TEXT NOT NULL,title_en TEXT NOT NULL,
                     category TEXT NOT NULL,image_url TEXT NOT NULL,color TEXT NOT NULL,creator TEXT NOT NULL DEFAULT 'ArtFrame Studio',
                     rights TEXT NOT NULL DEFAULT 'demo',orientation TEXT DEFAULT 'landscape')''')
        conn.execute("INSERT INTO artworks(id,title_zh,title_en,category,image_url,color) VALUES('art_01','Legacy','Legacy','avant_garde','/media/art_01.svg','#ffffff')")
    monkeypatch.setattr(main,'DB_PATH',legacy)
    main.initialize()
    rows=client.get('/api/artworks').json()
    assert len(rows)==7
    art=next(row for row in rows if row['id']=='art_01')
    assert art['title_en']=='Legacy' and art['version']==1 and art['source']=='demo'
