"""Screen geometry, immutable scene deployments and prepare/activate coordination."""
from __future__ import annotations

import hashlib
import io
import json
import re
import secrets
import time
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Literal, Optional

from fastapi import APIRouter, HTTPException, Query
from PIL import Image
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool
from starlette.websockets import WebSocketDisconnect

from . import main as core

router = APIRouter(prefix='/api', tags=['Screen groups'])
PENDING = ('queued', 'sent', 'prepared')
DEMO_MEDIA = Path(__file__).resolve().parents[1] / 'media'
SVG_NS = 'http://www.w3.org/2000/svg'


def initialize_walls(conn):
    for table, name, definition in [
        ('devices','capabilities',"TEXT NOT NULL DEFAULT '[]'"),
        ('commands','wall_deployment_id','TEXT'),
    ]:
        if name not in {r['name'] for r in conn.execute(f'PRAGMA table_info({table})')}:
            conn.execute(f'ALTER TABLE {table} ADD COLUMN {name} {definition}')
    conn.executescript('''
    CREATE TABLE IF NOT EXISTS screen_groups (
      id TEXT PRIMARY KEY, name TEXT NOT NULL, rows INTEGER NOT NULL, columns INTEGER NOT NULL,
      cell_width INTEGER NOT NULL, cell_height INTEGER NOT NULL, gap_x INTEGER NOT NULL DEFAULT 0,
      gap_y INTEGER NOT NULL DEFAULT 0, version INTEGER NOT NULL DEFAULT 1,
      created_at REAL NOT NULL, updated_at REAL NOT NULL
    );
    CREATE TABLE IF NOT EXISTS screen_group_slots (
      group_id TEXT NOT NULL REFERENCES screen_groups(id) ON DELETE CASCADE,
      position INTEGER NOT NULL, device_id TEXT NOT NULL REFERENCES devices(id),
      PRIMARY KEY(group_id,position), UNIQUE(group_id,device_id)
    );
    CREATE TABLE IF NOT EXISTS screen_scenes (
      id TEXT PRIMARY KEY, group_id TEXT NOT NULL REFERENCES screen_groups(id),
      name TEXT NOT NULL, mode TEXT NOT NULL, group_version INTEGER NOT NULL,
      config TEXT NOT NULL, version INTEGER NOT NULL DEFAULT 1,
      created_at REAL NOT NULL, updated_at REAL NOT NULL
    );
    CREATE TABLE IF NOT EXISTS wall_deployments (
      id TEXT PRIMARY KEY, scene_id TEXT REFERENCES screen_scenes(id) ON DELETE SET NULL,
      snapshot TEXT NOT NULL, state TEXT NOT NULL DEFAULT 'preparing',
      activate_at REAL, created_at REAL NOT NULL, error TEXT
    );
    CREATE TABLE IF NOT EXISTS wall_tiles (
      deployment_id TEXT NOT NULL REFERENCES wall_deployments(id), position INTEGER NOT NULL,
      file_name TEXT NOT NULL, PRIMARY KEY(deployment_id,position)
    );
    CREATE INDEX IF NOT EXISTS wall_commands ON commands(wall_deployment_id);
    ''')


class ScreenGroupRequest(BaseModel):
    name: str = Field(min_length=1,max_length=80)
    rows: int = Field(ge=1,le=4)
    columns: int = Field(ge=1,le=4)
    cell_width: int = Field(default=1920,ge=64,le=3840)
    cell_height: int = Field(default=1080,ge=64,le=3840)
    gap_x: int = Field(default=0,ge=0,le=300)
    gap_y: int = Field(default=0,ge=0,le=300)
    device_ids: list[str] = Field(min_length=1,max_length=16)


class ScreenGroupUpdateRequest(ScreenGroupRequest):
    version: Optional[int] = Field(default=None,ge=1)


class SceneAssignment(BaseModel):
    position: int = Field(ge=0,le=15)
    artwork_ids: list[str] = Field(min_length=1,max_length=30)


class SceneRequest(BaseModel):
    name: str = Field(min_length=1,max_length=80)
    group_id: str
    group_version: int = Field(ge=1)
    mode: Literal['mapped','span']
    assignments: list[SceneAssignment] = Field(default_factory=list,max_length=16)
    source_artwork_id: Optional[str] = None
    fit: Literal['cover','contain'] = 'cover'
    interval_seconds: int = Field(default=30,ge=10,le=3600)
    matte_style: Literal['none','gallery_white','gallery_black'] = 'none'
    version: Optional[int] = Field(default=None,ge=1)


class WallDeployRequest(BaseModel):
    scene_version: int = Field(ge=1)
    require_all_online: bool = True


class GroupPushRequest(BaseModel):
    group_version: int = Field(ge=1)
    artwork_ids: list[str] = Field(min_length=1, max_length=30)
    fit: Literal['cover', 'contain'] = 'cover'
    interval_seconds: int = Field(default=30, ge=10, le=3600)


def group_dict(conn,row):
    return {**dict(row),'device_ids':[r['device_id'] for r in conn.execute('SELECT device_id FROM screen_group_slots WHERE group_id=? ORDER BY position',(row['id'],))]}


def get_group(conn,group_id):
    row=conn.execute('SELECT * FROM screen_groups WHERE id=?',(group_id,)).fetchone()
    if not row:
        raise HTTPException(404,'screen_group_not_found')
    return group_dict(conn,row)


def scene_dict(row):
    result=dict(row)
    result.update(json.loads(result.pop('config')))
    return result


def validate_group(conn,req):
    if not req.name.strip():
        raise HTTPException(422,'screen_group_name_required')
    if len(req.device_ids)!=req.rows*req.columns or len(set(req.device_ids))!=len(req.device_ids):
        raise HTTPException(422,'screen_slots_invalid')
    if req.cell_width*req.cell_height>3840*2160:
        raise HTTPException(422,'screen_resolution_invalid')
    for device_id in req.device_ids:
        if not conn.execute('SELECT id FROM devices WHERE id=? AND is_bound=1',(device_id,)).fetchone():
            raise HTTPException(422,'bound_device_not_found')


@router.get('/screen-groups')
def list_groups():
    with core.db() as conn:
        return [group_dict(conn,r) for r in conn.execute('SELECT * FROM screen_groups ORDER BY updated_at DESC').fetchall()]


@router.post('/screen-groups',status_code=201)
def create_group(req:ScreenGroupRequest):
    group_id,now='sg_'+secrets.token_hex(16),time.time()
    with core.db() as conn:
        validate_group(conn,req)
        conn.execute('INSERT INTO screen_groups(id,name,rows,columns,cell_width,cell_height,gap_x,gap_y,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?)',
                     (group_id,req.name.strip(),req.rows,req.columns,req.cell_width,req.cell_height,req.gap_x,req.gap_y,now,now))
        conn.executemany('INSERT INTO screen_group_slots VALUES(?,?,?)',[(group_id,i,d) for i,d in enumerate(req.device_ids)])
        return get_group(conn,group_id)


@router.put('/screen-groups/{group_id}')
def edit_group(group_id:str,req:ScreenGroupUpdateRequest):
    with core.db() as conn:
        get_group(conn,group_id)
        validate_group(conn,req)
        result=conn.execute('UPDATE screen_groups SET name=?,rows=?,columns=?,cell_width=?,cell_height=?,gap_x=?,gap_y=?,version=version+1,updated_at=? WHERE id=? AND version=?',
                           (req.name.strip(),req.rows,req.columns,req.cell_width,req.cell_height,req.gap_x,req.gap_y,time.time(),group_id,req.version))
        if not result.rowcount:
            raise HTTPException(409,'update_conflict')
        conn.execute('DELETE FROM screen_group_slots WHERE group_id=?',(group_id,))
        conn.executemany('INSERT INTO screen_group_slots VALUES(?,?,?)',[(group_id,i,d) for i,d in enumerate(req.device_ids)])
        return get_group(conn,group_id)


@router.delete('/screen-groups/{group_id}')
def delete_group(group_id:str,version:int=Query(ge=1)):
    with core.db() as conn:
        group=get_group(conn,group_id)
        if group['version']!=version:
            raise HTTPException(409,'update_conflict')
        if conn.execute('SELECT id FROM screen_scenes WHERE group_id=? LIMIT 1',(group_id,)).fetchone():
            raise HTTPException(409,'screen_group_in_use')
        conn.execute('DELETE FROM screen_groups WHERE id=?',(group_id,))
    return {'status':'deleted'}


def validate_scene(conn,req):
    if not req.name.strip():
        raise HTTPException(422,'scene_name_required')
    group=get_group(conn,req.group_id)
    if group['version']!=req.group_version:
        raise HTTPException(409,'screen_layout_changed')
    if req.mode=='mapped':
        if len(req.assignments)!=len(group['device_ids']) or sorted(a.position for a in req.assignments)!=list(range(len(group['device_ids']))):
            raise HTTPException(422,'scene_assignments_incomplete')
        ids=[wid for a in req.assignments for wid in a.artwork_ids]
    else:
        ids=[req.source_artwork_id]
        if not req.source_artwork_id:
            raise HTTPException(422,'span_image_required')
    for wid in ids:
        artwork=conn.execute('SELECT * FROM artworks WHERE id=?',(wid,)).fetchone()
        if not artwork:
            raise HTTPException(404,'artwork_not_found')
        if req.mode == 'span' and not can_span(artwork):
            raise HTTPException(422,'span_raster_required')
    return group


def can_span(artwork):
    return artwork['media_type'] == 'image' and bool(re.fullmatch(r'/uploads/[a-f0-9]{32}\.jpg|/media/art_[0-9]{2}\.svg', artwork['image_url']))


@router.get('/screen-scenes')
def list_scenes():
    with core.db() as conn:
        return [scene_dict(r) for r in conn.execute('SELECT * FROM screen_scenes ORDER BY updated_at DESC').fetchall()]


@router.post('/screen-scenes',status_code=201)
def create_scene(req:SceneRequest):
    now,scene_id=time.time(),'sc_'+secrets.token_hex(16)
    with core.db() as conn:
        validate_scene(conn,req)
        config=req.model_dump(exclude={'name','group_id','group_version','mode','version'})
        conn.execute('INSERT INTO screen_scenes(id,group_id,name,mode,group_version,config,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?)',
                     (scene_id,req.group_id,req.name.strip(),req.mode,req.group_version,json.dumps(config),now,now))
        return scene_dict(conn.execute('SELECT * FROM screen_scenes WHERE id=?',(scene_id,)).fetchone())


@router.put('/screen-scenes/{scene_id}')
def edit_scene(scene_id:str,req:SceneRequest):
    with core.db() as conn:
        if not conn.execute('SELECT id FROM screen_scenes WHERE id=?',(scene_id,)).fetchone():
            raise HTTPException(404,'screen_scene_not_found')
        validate_scene(conn,req)
        config=req.model_dump(exclude={'name','group_id','group_version','mode','version'})
        result=conn.execute('UPDATE screen_scenes SET group_id=?,name=?,mode=?,group_version=?,config=?,version=version+1,updated_at=? WHERE id=? AND version=?',
                           (req.group_id,req.name.strip(),req.mode,req.group_version,json.dumps(config),time.time(),scene_id,req.version))
        if not result.rowcount:
            raise HTTPException(409,'update_conflict')
        return scene_dict(conn.execute('SELECT * FROM screen_scenes WHERE id=?',(scene_id,)).fetchone())


@router.delete('/screen-scenes/{scene_id}')
def delete_scene(scene_id:str,version:int=Query(ge=1)):
    with core.db() as conn:
        row=conn.execute('SELECT version FROM screen_scenes WHERE id=?',(scene_id,)).fetchone()
        if not row:
            raise HTTPException(404,'screen_scene_not_found')
        if row['version']!=version:
            raise HTTPException(409,'update_conflict')
        conn.execute('DELETE FROM screen_scenes WHERE id=?',(scene_id,))
    return {'status':'deleted'}


def make_tiles(group,source,fit):
    """Render each tile in the same virtual canvas coordinate space."""
    cw,ch=group['cell_width'],group['cell_height']
    width=group['columns']*cw+(group['columns']-1)*group['gap_x']
    height=group['rows']*ch+(group['rows']-1)*group['gap_y']
    filename=source['image_url'].rsplit('/', 1)[-1]
    image = None
    if source['image_url'].startswith('/media/'):
        # The only SVG sources are bundled, allowlisted demo files.
        vector = ET.parse(DEMO_MEDIA / filename).getroot()
        vector.set('width', str(width))
        vector.set('height', str(height))
        vector.set('preserveAspectRatio', 'xMidYMid slice' if fit == 'cover' else 'xMidYMid meet')
    else:
        with Image.open(core.MEDIA_DIR / filename) as original:
            image = original.convert('RGB')
        scale=(max if fit=='cover' else min)(width/image.width,height/image.height)
        offset_x,offset_y=(width-image.width*scale)/2,(height-image.height*scale)/2
    result=[]
    try:
        for position in range(len(group['device_ids'])):
            row,col=divmod(position,group['columns'])
            x,y=col*(cw+group['gap_x']),row*(ch+group['gap_y'])
            if image is None:
                tile = ET.Element(f'{{{SVG_NS}}}svg', width=str(cw), height=str(ch), viewBox=f'{x} {y} {cw} {ch}')
                tile.append(ET.Element(f'{{{SVG_NS}}}rect', x=str(x), y=str(y), width=str(cw), height=str(ch), fill='black'))
                tile.append(vector)
                data = ET.tostring(tile, encoding='utf-8', default_namespace=None)
                filename = secrets.token_hex(16) + '.svg'
            else:
                box=((x-offset_x)/scale,(y-offset_y)/scale,(x+cw-offset_x)/scale,(y+ch-offset_y)/scale)
                with image.transform((cw,ch),Image.Transform.EXTENT,box,Image.Resampling.BICUBIC,fillcolor='black') as tile:
                    output=io.BytesIO();tile.save(output,'JPEG',quality=92)
                data=output.getvalue();filename=secrets.token_hex(16)+'.jpg'
            path=core.MEDIA_DIR/filename
            path.write_bytes(data)
            url_prefix = '/uploads/' if image is not None else '/tiles/'
            result.append((filename,{**source,'image_url':url_prefix+filename,'width':cw,'height':ch,'checksum':hashlib.sha256(data).hexdigest()}))
        return result
    except Exception:
        for filename,_ in result:
            (core.MEDIA_DIR/filename).unlink(missing_ok=True)
        raise
    finally:
        if image is not None:
            image.close()


def cancel_pending_for_devices(conn,device_ids):
    placeholders=','.join('?' for _ in device_ids)
    pending=conn.execute(f"SELECT DISTINCT wall_deployment_id FROM commands WHERE device_id IN ({placeholders}) AND wall_deployment_id IS NOT NULL AND status IN ('queued','sent','prepared')",device_ids).fetchall()
    for row in pending:
        deployment_id=row['wall_deployment_id']
        conn.execute("UPDATE wall_deployments SET state='superseded' WHERE id=? AND state IN ('preparing','scheduled')",(deployment_id,))
        conn.execute("UPDATE commands SET status='superseded' WHERE wall_deployment_id=? AND status IN ('queued','sent','prepared')",(deployment_id,))
    return [r['wall_deployment_id'] for r in pending]


async def send_cancellations(deployment_ids):
    for deployment_id in deployment_ids:
        with core.db() as conn:
            ids=[r['device_id'] for r in conn.execute('SELECT device_id FROM commands WHERE wall_deployment_id=?',(deployment_id,))]
        for device_id in ids:
            ws=core.CONNECTED.get(device_id)
            if ws:
                try:
                    await ws.send_json({'action':'CANCEL_SCENE','deployment_id':deployment_id})
                except (RuntimeError,OSError,WebSocketDisconnect):
                    pass


@router.post('/screen-scenes/{scene_id}/deploy',status_code=202)
async def deploy_scene(scene_id:str,req:WallDeployRequest):
    with core.db() as conn:
        row=conn.execute('SELECT * FROM screen_scenes WHERE id=?',(scene_id,)).fetchone()
        if not row:
            raise HTTPException(404,'screen_scene_not_found')
        scene=scene_dict(row)
        if scene['version']!=req.scene_version:
            raise HTTPException(409,'update_conflict')
        group=validate_scene(conn,SceneRequest(**scene))
    return await deploy_layout(scene, group, req.require_all_online, scene_id)


@router.post('/screen-groups/{group_id}/push', status_code=202)
async def push_to_group(group_id: str, req: GroupPushRequest):
    with core.db() as conn:
        group = get_group(conn, group_id)
        if group['version'] != req.group_version:
            raise HTTPException(409, 'screen_layout_changed')
        artwork = conn.execute('SELECT title_zh, title_en FROM artworks WHERE id=?', (req.artwork_ids[0],)).fetchone()
        if not artwork:
            raise HTTPException(404, 'artwork_not_found')
    scene = {
        'name': artwork['title_zh'], 'name_en': artwork['title_en'], 'mode': 'span',
        'group_id': group_id, 'group_version': req.group_version,
        'source_artwork_id': req.artwork_ids[0], 'source_artwork_ids': req.artwork_ids,
        'fit': req.fit, 'interval_seconds': req.interval_seconds, 'matte_style': 'none',
    }
    return await deploy_layout(scene, group, require_all_online=False)


async def deploy_layout(scene, group, require_all_online, scene_id=None):
    span = scene['mode'] == 'span'
    source_ids = scene.get('source_artwork_ids') or [scene.get('source_artwork_id')]
    assignments = {item['position']: item['artwork_ids'] for item in scene.get('assignments', [])}
    artwork_ids = source_ids if span else [artwork_id for queue in assignments.values() for artwork_id in queue]
    with core.db() as conn:
        assets = {}
        for artwork_id in dict.fromkeys(artwork_ids):
            artwork = conn.execute('SELECT * FROM artworks WHERE id=?', (artwork_id,)).fetchone()
            if not artwork:
                raise HTTPException(404, 'artwork_not_found')
            if artwork['rights'] == 'sandbox_commerce':
                raise HTTPException(409, 'billingSingleScreen')
            if span and not can_span(artwork):
                raise HTTPException(422, 'span_raster_required')
            assets[artwork_id] = dict(artwork)
        for position,device_id in enumerate(group['device_ids']):
            device=conn.execute('SELECT * FROM devices WHERE id=? AND is_bound=1',(device_id,)).fetchone()
            if not device:
                raise HTTPException(409,'bound_device_not_found')
            caps=json.loads(device['capabilities'])
            if 'wall_v1' not in caps:
                raise HTTPException(409,'device_wall_unsupported')
            if span and 'wall_svg_tiles' not in caps and any(art['image_url'].endswith('.svg') for art in assets.values()):
                raise HTTPException(409, 'device_vector_tiles_unsupported')
            if require_all_online and not core.device_online(device):
                raise HTTPException(409,'screen_group_offline')
            if not span and 'video' not in caps and any(assets[wid]['media_type']=='video' for wid in assignments[position]):
                raise HTTPException(409,'device_video_unsupported')
    tiles=[]
    deployment_id,now='wd_'+secrets.token_hex(16),time.time()
    try:
        if span:
            # Build in artwork order, then in screen order within each artwork.
            for artwork_id in source_ids:
                tiles.extend(await run_in_threadpool(make_tiles, group, assets[artwork_id], scene['fit']))
        with core.db() as conn:
            conn.execute('BEGIN IMMEDIATE')
            fresh=get_group(conn,group['id'])
            if fresh['version'] != group['version']:
                raise HTTPException(409,'update_conflict')
            if scene_id:
                current=conn.execute('SELECT version FROM screen_scenes WHERE id=?',(scene_id,)).fetchone()
                if not current or current['version']!=scene['version']:
                    raise HTTPException(409,'update_conflict')
            cancelled=cancel_pending_for_devices(conn,group['device_ids'])
            conn.execute('INSERT INTO wall_deployments(id,scene_id,snapshot,created_at) VALUES(?,?,?,?)',(deployment_id,scene_id,json.dumps({'scene':scene,'group':group}),now))
            conn.executemany('INSERT INTO wall_tiles VALUES(?,?,?)', ((deployment_id,index,filename) for index,(filename,_) in enumerate(tiles)))
            screen_count = len(group['device_ids'])
            for position,device_id in enumerate(group['device_ids']):
                works = [tile for _, tile in tiles[position::screen_count]] if span else [assets[wid] for wid in assignments[position]]
                payload={'action':'DISPLAY_PLAYLIST','phase':'prepare','deployment_id':deployment_id,'position':position,'artworks':works,'interval_seconds':scene['interval_seconds'],
                         'matte_style':'none' if span else scene['matte_style'],'fit':scene['fit']}
                conn.execute("UPDATE commands SET status='superseded' WHERE device_id=? AND status IN ('queued','sent')",(device_id,))
                conn.execute('INSERT INTO commands(id,device_id,payload,created_at,expires_at,wall_deployment_id) VALUES(?,?,?,?,?,?)',
                             (secrets.token_hex(16),device_id,json.dumps(payload),now,now+86400,deployment_id))
    except Exception:
        for filename,_ in tiles:
            (core.MEDIA_DIR/filename).unlink(missing_ok=True)
        raise
    await send_cancellations(cancelled)
    for device_id in group['device_ids']:
        await core.dispatch(device_id)
    return deployment_detail(deployment_id)


def handle_ack(conn,command,message,now):
    if command['status'] not in PENDING or command['expires_at']<=now:
        return
    phase=json.loads(command['payload']).get('phase')
    expected='prepared' if phase=='prepare' else 'applied'
    if message.get('status') not in (expected,'failed'):
        return
    status=message['status']
    conn.execute('UPDATE commands SET status=?,acknowledged_at=?,error=? WHERE id=?',(status,now,str(message.get('error',''))[:300],command['id']))
    if status=='applied':
        core.commerce.close_device(conn, command['device_id'])
        first=json.loads(command['payload'])['artworks'][0]['id']
        conn.execute('UPDATE devices SET current_artwork_id=? WHERE id=?',(first,command['device_id']))


async def advance_deployments():
    dispatch=[]
    with core.db() as conn:
        now=time.time()
        conn.execute("UPDATE commands SET status='expired' WHERE wall_deployment_id IS NOT NULL AND status IN ('queued','sent','prepared') AND expires_at<=?",(now,))
        for dep in conn.execute("SELECT * FROM wall_deployments WHERE state IN ('preparing','scheduled')").fetchall():
            commands=conn.execute('SELECT * FROM commands WHERE wall_deployment_id=?',(dep['id'],)).fetchall()
            statuses=[c['status'] for c in commands]
            if any(s in ('failed','expired','superseded') for s in statuses):
                conn.execute('UPDATE wall_deployments SET state=?,error=? WHERE id=?',('partial' if 'applied' in statuses else 'failed','screen_deployment_failed',dep['id']))
                conn.execute("UPDATE commands SET status='cancelled' WHERE wall_deployment_id=? AND status IN ('queued','sent','prepared')",(dep['id'],))
            elif statuses and all(s=='applied' for s in statuses):
                conn.execute("UPDATE wall_deployments SET state='applied' WHERE id=?",(dep['id'],))
            elif dep['state']=='preparing' and statuses and all(s=='prepared' for s in statuses):
                if not all(c['device_id'] in core.CONNECTED for c in commands):
                    continue
                activate_at=now+3
                conn.execute("UPDATE wall_deployments SET state='scheduled',activate_at=? WHERE id=?",(activate_at,dep['id']))
                for command in commands:
                    payload=json.loads(command['payload']);payload.update({'phase':'activate','activate_at':activate_at})
                    conn.execute("UPDATE commands SET payload=?,status='queued',last_sent=NULL WHERE id=?",(json.dumps(payload),command['id']))
                    dispatch.append(command['device_id'])
    for device_id in dispatch:
        await core.dispatch(device_id)


def deployment_detail(deployment_id):
    with core.db() as conn:
        row=conn.execute('SELECT * FROM wall_deployments WHERE id=?',(deployment_id,)).fetchone()
        if not row:
            raise HTTPException(404,'screen_deployment_not_found')
        result=dict(row);result['snapshot']=json.loads(result['snapshot'])
        result['targets']=[]
        for target in conn.execute('SELECT id AS command_id,device_id,status,attempts,error,payload FROM commands WHERE wall_deployment_id=? ORDER BY rowid',(deployment_id,)):
            item=dict(target);item['position']=json.loads(item.pop('payload'))['position'];result['targets'].append(item)
        return result


@router.get('/wall-deployments')
def list_wall_deployments():
    with core.db() as conn:
        ids=[r['id'] for r in conn.execute('SELECT id FROM wall_deployments ORDER BY created_at DESC LIMIT 20')]
    return [deployment_detail(deployment_id) for deployment_id in ids]


@router.get('/screen-preview')
def screen_preview():
    now = time.time()
    with core.db() as conn:
        groups = [group_dict(conn, row) for row in conn.execute('SELECT * FROM screen_groups ORDER BY created_at').fetchall()]
        screens = []
        for row in conn.execute('SELECT id, name, orientation, last_seen FROM devices ORDER BY created_at'):
            if not core.device_online(row, now):
                continue
            command = conn.execute('''SELECT id, payload, acknowledged_at FROM commands
                                      WHERE device_id=? AND status='applied'
                                      ORDER BY acknowledged_at DESC, rowid DESC LIMIT 1''', (row['id'],)).fetchone()
            playback = None
            if command:
                payload = json.loads(command['payload'])
                if payload.get('access_until', now + 1) > now:
                    playback = {
                        'command_id': command['id'], 'artworks': payload['artworks'],
                        'started_at': payload.get('activate_at') or command['acknowledged_at'],
                        'interval_seconds': payload['interval_seconds'], 'fit': payload.get('fit', 'contain'),
                        'matte_style': payload['matte_style'],
                    }
            screens.append({'id': row['id'], 'name': row['name'], 'orientation': row['orientation'], 'playback': playback})
    return {'screens': screens, 'groups': groups, 'server_time': now}
