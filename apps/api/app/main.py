"""Local, single-workspace MVP. One API process; see docs for production gates."""
from __future__ import annotations

import asyncio
import hashlib
import json
import os
import re
import secrets
import sqlite3
import time
from contextlib import asynccontextmanager, contextmanager
from pathlib import Path
from typing import Literal, Optional

from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request, WebSocket, WebSocketDisconnect
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool

from .media import MAX_UPLOAD_BYTES, normalize_image
from .video import MAX_VIDEO_BYTES, inspect_mp4

ROOT = Path(__file__).resolve().parents[3]
DB_PATH = Path(os.getenv("ARTFRAME_DB", str(ROOT / ".runtime/artframe.db")))
BOOTSTRAP_TOKEN = os.getenv("ARTFRAME_BOOTSTRAP_TOKEN", "artframe-local-demo")
PAIR_TTL = 600
ONLINE_TTL = 35
MEDIA_DIR = Path(os.getenv("ARTFRAME_MEDIA", str(ROOT / ".runtime/media")))
CATEGORIES = ["avant_garde", "illustration", "photography", "guofeng", "kids_doodle", "antiques", "motion"]
CONNECTED: dict[str, WebSocket] = {}


def digest(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


@contextmanager
def db():
    conn = sqlite3.connect(DB_PATH, timeout=10)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys=ON")
    try:
        with conn:
            yield conn
    finally:
        conn.close()


def initialize():
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    MEDIA_DIR.mkdir(parents=True, exist_ok=True)
    with db() as conn:
        conn.execute("PRAGMA journal_mode=WAL")
        conn.executescript("""
        CREATE TABLE IF NOT EXISTS devices (
          id TEXT PRIMARY KEY, name TEXT NOT NULL, model TEXT NOT NULL,
          token_hash TEXT NOT NULL, pair_hash TEXT UNIQUE, pair_expires REAL,
          is_bound INTEGER NOT NULL DEFAULT 0, lan_ip TEXT DEFAULT '',
          orientation TEXT NOT NULL DEFAULT 'landscape', last_seen REAL,
          current_artwork_id TEXT, group_name TEXT DEFAULT 'Studio',
          firmware TEXT DEFAULT '0.1.0', created_at REAL NOT NULL
        );
        CREATE TABLE IF NOT EXISTS artworks (
          id TEXT PRIMARY KEY, title_zh TEXT NOT NULL, title_en TEXT NOT NULL,
          category TEXT NOT NULL, image_url TEXT NOT NULL, color TEXT NOT NULL,
          creator TEXT NOT NULL DEFAULT 'ArtFrame Studio',
          rights TEXT NOT NULL DEFAULT 'demo', orientation TEXT DEFAULT 'landscape'
        );
        CREATE TABLE IF NOT EXISTS commands (
          id TEXT PRIMARY KEY, device_id TEXT NOT NULL REFERENCES devices(id),
          payload TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'queued',
          attempts INTEGER NOT NULL DEFAULT 0, created_at REAL NOT NULL,
          last_sent REAL, acknowledged_at REAL, error TEXT,
          expires_at REAL NOT NULL
        );
        CREATE INDEX IF NOT EXISTS commands_pending ON commands(device_id, status);
        CREATE TABLE IF NOT EXISTS playback_events (
          event_id TEXT PRIMARY KEY, device_id TEXT NOT NULL REFERENCES devices(id),
          command_id TEXT NOT NULL REFERENCES commands(id), artwork_id TEXT NOT NULL REFERENCES artworks(id),
          duration_seconds INTEGER NOT NULL CHECK(duration_seconds BETWEEN 1 AND 3600),
          received_at REAL NOT NULL, billable INTEGER NOT NULL DEFAULT 0
        );
        CREATE TABLE IF NOT EXISTS saved_playlists (
          id TEXT PRIMARY KEY, name TEXT NOT NULL, interval_seconds INTEGER NOT NULL,
          matte_style TEXT NOT NULL, version INTEGER NOT NULL DEFAULT 1,
          created_at REAL NOT NULL, updated_at REAL NOT NULL
        );
        CREATE TABLE IF NOT EXISTS playlist_items (
          playlist_id TEXT NOT NULL REFERENCES saved_playlists(id) ON DELETE CASCADE,
          position INTEGER NOT NULL, artwork_id TEXT NOT NULL REFERENCES artworks(id),
          PRIMARY KEY(playlist_id,position)
        );
        """)
        from .walls import initialize_walls
        initialize_walls(conn)
        studio.initialize_studio(conn)
        columns = {r['name'] for r in conn.execute('PRAGMA table_info(artworks)')}
        for name, definition in {
            'description': "TEXT NOT NULL DEFAULT ''", 'is_favorite': 'INTEGER NOT NULL DEFAULT 0',
            'source': "TEXT NOT NULL DEFAULT 'demo'", 'width': 'INTEGER NOT NULL DEFAULT 960',
            'height': 'INTEGER NOT NULL DEFAULT 640', 'created_at': 'REAL NOT NULL DEFAULT 0',
            'version': 'INTEGER NOT NULL DEFAULT 1',
            'checksum': "TEXT NOT NULL DEFAULT ''",
            'media_type': "TEXT NOT NULL DEFAULT 'image'", 'duration_seconds': 'REAL NOT NULL DEFAULT 0',
        }.items():
            if name not in columns:
                conn.execute(f'ALTER TABLE artworks ADD COLUMN {name} {definition}')
        works = [
            ("art_01", "山形之外", "Beyond the mountains", "avant_garde", "#df624b"),
            ("art_02", "一叶入林", "Into the forest", "illustration", "#658777"),
            ("art_03", "海岸的午后", "Coastal afternoon", "photography", "#638fa0"),
            ("art_04", "青绿之间", "A thousand shades of green", "guofeng", "#3a7068"),
            ("art_05", "我的小宇宙", "My little universe", "kids_doodle", "#e2ae50"),
            ("art_06", "器物之美", "The quiet of objects", "antiques", "#8d7698"),
            ("art_07", "光的秩序 · 静帧", "Studies in light · still", "motion", "#7d78c4"),
        ]
        for wid, zh, en, category, color in works:
            conn.execute("INSERT OR IGNORE INTO artworks(id,title_zh,title_en,category,image_url,color) VALUES(?,?,?,?,?,?)",
                         (wid, zh, en, category, f"/media/{wid}.svg", color))
        commerce.initialize(conn)


async def dispatch(device_id: str):
    ws = CONNECTED.get(device_id)
    if not ws:
        return
    now = time.time()
    with db() as conn:
        conn.execute("UPDATE commands SET status='expired' WHERE device_id=? AND status IN ('queued','sent') AND expires_at<=?", (device_id, now))
        rows = conn.execute("SELECT * FROM commands WHERE device_id=? AND status IN ('queued','sent') AND (last_sent IS NULL OR last_sent<?) ORDER BY created_at", (device_id, now - 5)).fetchall()
        # Mark before send: a concurrent ACK must never be overwritten as 'sent'.
        for row in rows:
            conn.execute("UPDATE commands SET status='sent',last_sent=?,attempts=attempts+1 WHERE id=?", (now, row["id"]))
    for row in rows:
        try:
            await ws.send_json({"command_id": row["id"], **json.loads(row["payload"])})
        except (RuntimeError, OSError, WebSocketDisconnect):
            return


async def retry_commands():
    while True:
        await asyncio.sleep(5)
        for device_id in list(CONNECTED):
            await dispatch(device_id)
        await walls.advance_deployments()
        commerce.expire_allowances()


@asynccontextmanager
async def lifespan(_app):
    initialize()
    tasks = [asyncio.create_task(retry_commands()), asyncio.create_task(studio.run_queue())]
    try:
        yield
    finally:
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)


app = FastAPI(title="ArtFrame Phase 1 API", version="0.1.0", lifespan=lifespan)
app.mount("/media", StaticFiles(directory=Path(__file__).resolve().parents[1] / "media"), name="media")


class RegisterRequest(BaseModel):
    device_sn: str = Field(pattern=r"^[A-Za-z0-9-]{3,64}$")
    model: str = Field(default="ArtFrame DIY 15.6", max_length=80)
    orientation: Literal["landscape", "portrait"] = "landscape"


class PairRequest(BaseModel):
    pair_code: str = Field(pattern=r"^\d{6}$")
    device_name: str = Field(min_length=1, max_length=80)


class PushRequest(BaseModel):
    device_id: str
    artwork_id: str
    matte_style: Literal["gallery_white", "none", "gallery_black"] = "gallery_white"


class PlaylistRequest(BaseModel):
    device_id: str
    artwork_ids: list[str] = Field(min_length=1, max_length=30)
    interval_seconds: int = Field(default=30, ge=10, le=3600)
    matte_style: Literal["gallery_white", "none", "gallery_black"] = "gallery_white"


class DevicePatch(BaseModel):
    name: Optional[str] = Field(default=None, min_length=1, max_length=80)
    group_name: Optional[str] = Field(default=None, min_length=1, max_length=80)
    orientation: Optional[Literal["landscape", "portrait"]] = None


class ArtworkPatch(BaseModel):
    version: int = Field(ge=1)
    title_zh: Optional[str] = Field(default=None, min_length=1, max_length=120)
    title_en: Optional[str] = Field(default=None, min_length=1, max_length=120)
    category: Optional[str] = None
    creator: Optional[str] = Field(default=None, min_length=1, max_length=80)
    description: Optional[str] = Field(default=None, max_length=2000)
    is_favorite: Optional[bool] = None


class SavedPlaylistRequest(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    artwork_ids: list[str] = Field(min_length=1, max_length=30)
    interval_seconds: int = Field(default=30, ge=10, le=3600)
    matte_style: Literal['gallery_white', 'gallery_black', 'none'] = 'gallery_white'
    version: Optional[int] = Field(default=None, ge=1)


class BatchPushRequest(BaseModel):
    device_ids: list[str] = Field(min_length=1, max_length=50)
    playlist_id: str
    playlist_version: int = Field(ge=1)


class BatchGroupRequest(BaseModel):
    device_ids: list[str] = Field(min_length=1, max_length=50)
    group_name: str = Field(min_length=1, max_length=80)


@app.get("/api/health")
def health():
    with db() as conn:
        conn.execute("SELECT 1")
    return {"status": "ok", "storage": "sqlite", "transport": "websocket", "mode": "local-single-workspace"}


@app.post("/api/devices/register", status_code=201)
def register_device(req: RegisterRequest, x_bootstrap_token: str = Header(default="")):
    if not secrets.compare_digest(x_bootstrap_token, BOOTSTRAP_TOKEN):
        raise HTTPException(401, "invalid_bootstrap_token")
    token = secrets.token_urlsafe(32)
    code = f"{secrets.randbelow(1000000):06d}"
    now = time.time()
    try:
        with db() as conn:
            conn.execute("INSERT INTO devices(id,name,model,token_hash,pair_hash,pair_expires,orientation,created_at) VALUES(?,?,?,?,?,?,?,?)",
                         (req.device_sn, req.device_sn, req.model, digest(token), digest(code), now + PAIR_TTL, req.orientation, now))
    except sqlite3.IntegrityError:
        raise HTTPException(409, "device_already_registered")
    return {"device_id": req.device_sn, "device_token": token, "pair_code": code, "expires_in": PAIR_TTL}


def device_auth(device_id: str, authorization: str = Header(default="")):
    token = authorization.removeprefix("Bearer ")
    with db() as conn:
        row = conn.execute("SELECT * FROM devices WHERE id=?", (device_id,)).fetchone()
    if not row or not secrets.compare_digest(row["token_hash"], digest(token)):
        raise HTTPException(401, "invalid_device_token")
    return dict(row)


@app.post("/api/devices/{device_id}/pairing")
def renew_pairing(device=Depends(device_auth)):
    if device["is_bound"]:
        raise HTTPException(409, "device_already_bound")
    code = f"{secrets.randbelow(1000000):06d}"
    with db() as conn:
        conn.execute("UPDATE devices SET pair_hash=?,pair_expires=? WHERE id=?", (digest(code), time.time() + PAIR_TTL, device["id"]))
    return {"pair_code": code, "expires_in": PAIR_TTL}


def device_online(device, now=None):
    now = time.time() if now is None else now
    return bool(device['last_seen'] and device['last_seen'] > now - ONLINE_TTL and device['id'] in CONNECTED)


@app.get("/api/devices")
def list_devices():
    with db() as conn:
        rows = conn.execute("SELECT id,name,model,is_bound,lan_ip,orientation,last_seen,current_artwork_id,group_name,firmware,capabilities FROM devices ORDER BY created_at").fetchall()
    return [{**dict(r), 'capabilities': json.loads(r['capabilities']), 'is_bound': bool(r['is_bound']), 'is_online': device_online(r)} for r in rows]


@app.post("/api/devices/pair")
def pair_device(req: PairRequest):
    if not req.device_name.strip():
        raise HTTPException(422, "device_name_required")
    with db() as conn:
        result = conn.execute("UPDATE devices SET is_bound=1,name=?,pair_hash=NULL,pair_expires=NULL WHERE pair_hash=? AND is_bound=0 AND pair_expires>?",
                              (req.device_name.strip(), digest(req.pair_code), time.time()))
        if not result.rowcount:
            raise HTTPException(404, "invalid_or_expired_pair_code")
    return {"status": "bound"}


@app.patch("/api/devices/{device_id}")
def update_device(device_id: str, req: DevicePatch):
    fields = req.model_dump(exclude_none=True)
    if any(isinstance(value, str) and not value.strip() for value in fields.values()):
        raise HTTPException(422, "device_name_required")
    with db() as conn:
        row = conn.execute("SELECT id FROM devices WHERE id=? AND is_bound=1", (device_id,)).fetchone()
        if not row:
            raise HTTPException(404, "bound_device_not_found")
        if fields:
            conn.execute(f"UPDATE devices SET {','.join(f'{key}=?' for key in fields)} WHERE id=?", (*[v.strip() for v in fields.values()], device_id))
    return {"status": "updated"}


@app.get("/api/artworks")
def list_artworks(category: Optional[str] = None, q: str = ""):
    if category and category != "all" and category not in CATEGORIES:
        raise HTTPException(422, "invalid_category")
    with db() as conn:
        rows = conn.execute("SELECT * FROM artworks WHERE rights!='sandbox_commerce' ORDER BY id").fetchall()
    return [dict(a) for a in rows if (not category or category == "all" or a["category"] == category) and q.casefold() in (a["title_zh"] + a["title_en"] + a["creator"]).casefold()]


@app.get('/uploads/{file_name}')
def uploaded_image(file_name: str):
    if not re.fullmatch(r'[a-f0-9]{32}\.(jpg|mp4)', file_name):
        raise HTTPException(404, 'artwork_not_found')
    path = MEDIA_DIR / file_name
    if not path.is_file():
        raise HTTPException(404, 'artwork_not_found')
    return FileResponse(path, media_type='video/mp4' if file_name.endswith('.mp4') else 'image/jpeg', headers={'Cache-Control': 'public, max-age=31536000, immutable', 'X-Content-Type-Options': 'nosniff'})


@app.get('/tiles/{file_name}')
def generated_svg_tile(file_name: str):
    if not re.fullmatch(r'[a-f0-9]{32}\.svg', file_name) or not (MEDIA_DIR / file_name).is_file():
        raise HTTPException(404, 'artwork_not_found')
    return FileResponse(MEDIA_DIR / file_name, media_type='image/svg+xml', headers={
        'Cache-Control': 'public, max-age=31536000, immutable',
        'X-Content-Type-Options': 'nosniff', 'Content-Security-Policy': "default-src 'none'; sandbox",
    })


@app.post('/api/artworks/upload', status_code=201)
async def upload_artwork(
    request: Request,
    title_zh: str = Query(min_length=1, max_length=120),
    title_en: str = Query(min_length=1, max_length=120),
    category: str = Query(),
    creator: str = Query(min_length=1, max_length=80),
    rights_confirmed: bool = Query(default=False),
    source: Literal['upload', 'editor'] = 'upload',
    media_type: Literal['image','video'] = 'image',
):
    if not rights_confirmed:
        raise HTTPException(422, 'rights_confirmation_required')
    if category not in CATEGORIES:
        raise HTTPException(422, 'invalid_category')
    if not all(s.strip() for s in (title_zh, title_en, creator)):
        raise HTTPException(422, 'metadata_required')
    chunks, length = [], 0
    async for chunk in request.stream():
        length += len(chunk)
        if length > (MAX_VIDEO_BYTES if media_type=='video' else MAX_UPLOAD_BYTES):
            raise HTTPException(413, 'video_too_large' if media_type=='video' else 'image_too_large')
        chunks.append(chunk)
    data=b''.join(chunks)
    duration=0
    if media_type=='video':
        width,height,duration=await run_in_threadpool(inspect_mp4,data)
        color='#355b54'
    else:
        data, width, height, color = await run_in_threadpool(normalize_image, data)
    artwork_id = 'art_' + secrets.token_hex(16)
    filename = secrets.token_hex(16) + ('.mp4' if media_type=='video' else '.jpg')
    path = MEDIA_DIR / filename
    await run_in_threadpool(path.write_bytes, data)
    try:
        with db() as conn:
            conn.execute('''INSERT INTO artworks(id,title_zh,title_en,category,image_url,color,creator,rights,orientation,source,width,height,created_at,checksum,media_type,duration_seconds)
                          VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)''',
                         (artwork_id, title_zh.strip(), title_en.strip(), category, '/uploads/' + filename, color, creator.strip(), 'personal',
                          'landscape' if width >= height else 'portrait', source, width, height, time.time(), hashlib.sha256(data).hexdigest(),media_type,duration))
            artwork = dict(conn.execute('SELECT * FROM artworks WHERE id=?', (artwork_id,)).fetchone())
    except Exception:
        path.unlink(missing_ok=True)
        raise
    return artwork


@app.patch('/api/artworks/{artwork_id}')
def edit_artwork(artwork_id: str, req: ArtworkPatch):
    fields = req.model_dump(exclude_none=True)
    version = fields.pop('version')
    if fields.get('category') is not None and fields['category'] not in CATEGORIES:
        raise HTTPException(422, 'invalid_category')
    for key in ('title_zh', 'title_en', 'creator'):
        if key in fields:
            fields[key] = fields[key].strip()
            if not fields[key]:
                raise HTTPException(422, 'metadata_required')
    with db() as conn:
        row = conn.execute('SELECT * FROM artworks WHERE id=?', (artwork_id,)).fetchone()
        if not row:
            raise HTTPException(404, 'artwork_not_found')
        if row['version'] != version:
            raise HTTPException(409, 'update_conflict')
        if fields:
            result = conn.execute(f"UPDATE artworks SET {','.join(f'{key}=?' for key in fields)},version=version+1 WHERE id=? AND version=?", (*fields.values(), artwork_id, version))
            if not result.rowcount:
                raise HTTPException(409, 'update_conflict')
        return dict(conn.execute('SELECT * FROM artworks WHERE id=?', (artwork_id,)).fetchone())


def playlist_dict(conn, row):
    return {**dict(row), 'artwork_ids': [r['artwork_id'] for r in conn.execute('SELECT artwork_id FROM playlist_items WHERE playlist_id=? ORDER BY position', (row['id'],))]}


def validate_playlist(conn, req: SavedPlaylistRequest):
    if not req.name.strip():
        raise HTTPException(422, 'playlist_name_required')
    if len(set(req.artwork_ids)) != len(req.artwork_ids):
        raise HTTPException(422, 'duplicate_artworks')
    for artwork_id in req.artwork_ids:
        if not conn.execute('SELECT id FROM artworks WHERE id=?', (artwork_id,)).fetchone():
            raise HTTPException(404, 'artwork_not_found')


@app.get('/api/saved-playlists')
def list_saved_playlists():
    with db() as conn:
        return [playlist_dict(conn, row) for row in conn.execute('SELECT * FROM saved_playlists ORDER BY updated_at DESC').fetchall()]


@app.post('/api/saved-playlists', status_code=201)
def save_playlist(req: SavedPlaylistRequest):
    now, playlist_id = time.time(), 'pl_' + secrets.token_hex(16)
    with db() as conn:
        validate_playlist(conn, req)
        conn.execute('INSERT INTO saved_playlists(id,name,interval_seconds,matte_style,created_at,updated_at) VALUES(?,?,?,?,?,?)', (playlist_id, req.name.strip(), req.interval_seconds, req.matte_style, now, now))
        conn.executemany('INSERT INTO playlist_items VALUES(?,?,?)', [(playlist_id, i, wid) for i, wid in enumerate(req.artwork_ids)])
        return playlist_dict(conn, conn.execute('SELECT * FROM saved_playlists WHERE id=?', (playlist_id,)).fetchone())


@app.put('/api/saved-playlists/{playlist_id}')
def update_playlist(playlist_id: str, req: SavedPlaylistRequest):
    if req.version is None:
        raise HTTPException(422, 'version_required')
    with db() as conn:
        validate_playlist(conn, req)
        if not conn.execute('SELECT id FROM saved_playlists WHERE id=?', (playlist_id,)).fetchone():
            raise HTTPException(404, 'playlist_not_found')
        result = conn.execute('UPDATE saved_playlists SET name=?,interval_seconds=?,matte_style=?,updated_at=?,version=version+1 WHERE id=? AND version=?', (req.name.strip(), req.interval_seconds, req.matte_style, time.time(), playlist_id, req.version))
        if not result.rowcount:
            raise HTTPException(409, 'update_conflict')
        conn.execute('DELETE FROM playlist_items WHERE playlist_id=?', (playlist_id,))
        conn.executemany('INSERT INTO playlist_items VALUES(?,?,?)', [(playlist_id, i, wid) for i, wid in enumerate(req.artwork_ids)])
        return playlist_dict(conn, conn.execute('SELECT * FROM saved_playlists WHERE id=?', (playlist_id,)).fetchone())


@app.delete('/api/saved-playlists/{playlist_id}')
def delete_playlist(playlist_id: str, version: int = Query(ge=1)):
    with db() as conn:
        row = conn.execute('SELECT * FROM saved_playlists WHERE id=?', (playlist_id,)).fetchone()
        if not row:
            raise HTTPException(404, 'playlist_not_found')
        if not conn.execute('DELETE FROM saved_playlists WHERE id=? AND version=?', (playlist_id, version)).rowcount:
            raise HTTPException(409, 'update_conflict')
    return {'status': 'deleted'}


@app.post('/api/devices/batch-group')
def batch_group(req: BatchGroupRequest):
    if not req.group_name.strip():
        raise HTTPException(422, 'group_name_required')
    results = []
    with db() as conn:
        for device_id in dict.fromkeys(req.device_ids):
            changed = conn.execute('UPDATE devices SET group_name=? WHERE id=? AND is_bound=1', (req.group_name.strip(), device_id)).rowcount
            results.append({'device_id': device_id, 'status': 'updated' if changed else 'failed', 'error': None if changed else 'bound_device_not_found'})
    return {'results': results}


@app.post('/api/deployments', status_code=202)
async def deploy_saved_playlist(req: BatchPushRequest):
    with db() as conn:
        row = conn.execute('SELECT * FROM saved_playlists WHERE id=?', (req.playlist_id,)).fetchone()
        if not row:
            raise HTTPException(404, 'playlist_not_found')
        if row['version'] != req.playlist_version:
            raise HTTPException(409, 'update_conflict')
        playlist = playlist_dict(conn, row)
    results = []
    for device_id in dict.fromkeys(req.device_ids):
        try:
            command = await create_command(device_id, playlist['artwork_ids'], playlist['interval_seconds'], playlist['matte_style'])
            results.append({'device_id': device_id, **command})
        except HTTPException as exc:
            results.append({'device_id': device_id, 'status': 'failed', 'error': exc.detail})
    return {'results': results}


async def create_command(device_id: str, artwork_ids: list[str], interval: int, matte: str):
    command_id = secrets.token_hex(16)
    now = time.time()
    with db() as conn:
        conn.execute('BEGIN IMMEDIATE')
        dev = conn.execute("SELECT * FROM devices WHERE id=?", (device_id,)).fetchone()
        if not dev:
            raise HTTPException(404, "device_not_found")
        if not dev["is_bound"]:
            raise HTTPException(409, "device_not_bound")
        works = []
        for artwork_id in artwork_ids:
            row = conn.execute("SELECT * FROM artworks WHERE id=?", (artwork_id,)).fetchone()
            if not row:
                raise HTTPException(404, "artwork_not_found")
            works.append(dict(row))
        payload = {"action": "DISPLAY_PLAYLIST", "artworks": works, "interval_seconds": interval, "matte_style": matte}
        if any(a['media_type']=='video' for a in works) and 'video' not in json.loads(dev['capabilities']):
            raise HTTPException(409, 'device_video_unsupported')
        if any(art['rights'] == 'sandbox_commerce' for art in works):
            commerce.close_device(conn, device_id)
        payload.update(commerce.authorize_playback(conn, dev, works, command_id, now))
        cancelled=walls.cancel_pending_for_devices(conn, [device_id])
        conn.execute("UPDATE commands SET status='superseded' WHERE device_id=? AND status IN ('queued','sent')", (device_id,))
        conn.execute("INSERT INTO commands(id,device_id,payload,created_at,expires_at) VALUES(?,?,?,?,?)", (command_id, device_id, json.dumps(payload), now, payload.get('access_until', now + 86400)))
    await walls.send_cancellations(cancelled)
    await dispatch(device_id)
    with db() as conn:
        row = conn.execute("SELECT status FROM commands WHERE id=?", (command_id,)).fetchone()
    return {"command_id": command_id, "status": row["status"], "transport": "websocket"}


@app.post("/api/devices/push", status_code=202)
async def push_artwork(req: PushRequest):
    return await create_command(req.device_id, [req.artwork_id], 30, req.matte_style)


@app.post("/api/playlists/push", status_code=202)
async def push_playlist(req: PlaylistRequest):
    return await create_command(req.device_id, req.artwork_ids, req.interval_seconds, req.matte_style)


@app.get("/api/commands")
def list_commands(device_id: Optional[str] = None):
    with db() as conn:
        # Expire offline work as well, without requiring a live connection.
        conn.execute("UPDATE commands SET status='expired' WHERE status IN ('queued','sent') AND expires_at<=?", (time.time(),))
        rows = conn.execute("SELECT id,device_id,status,attempts,created_at,acknowledged_at,error FROM commands WHERE (? IS NULL OR device_id=?) ORDER BY created_at DESC LIMIT 30", (device_id, device_id)).fetchall()
    return [dict(row) for row in rows]


@app.get("/api/playback-events")
def playback_events():
    with db() as conn:
        rows = conn.execute("SELECT * FROM playback_events ORDER BY received_at DESC LIMIT 30").fetchall()
    return [dict(row) for row in rows]


async def receive_device(ws: WebSocket, device_id: str, message: dict):
    now = time.time()
    kind = message.get("type")
    with db() as conn:
        conn.execute("UPDATE devices SET last_seen=? WHERE id=?", (now, device_id))
        if kind == "heartbeat":
            artwork_id = message.get("current_artwork_id")
            # Only accept content from the latest applied manifest, never superseded work.
            latest = conn.execute("SELECT payload,status FROM commands WHERE device_id=? ORDER BY created_at DESC LIMIT 1", (device_id,)).fetchone()
            permitted = latest and latest["status"] == "applied" and artwork_id in [a["id"] for a in json.loads(latest["payload"])["artworks"]]
            conn.execute("UPDATE devices SET lan_ip=?,firmware=? WHERE id=?", (str(message.get("lan_ip", ""))[:64], str(message.get("firmware", "0.1.0"))[:40], device_id))
            caps=message.get('capabilities',[])
            if isinstance(caps,list):
                conn.execute('UPDATE devices SET capabilities=? WHERE id=?',(json.dumps([c for c in caps if c in ('image','video','wall_v1','wall_svg_tiles','billing_v1')]),device_id))
            if permitted:
                conn.execute("UPDATE devices SET current_artwork_id=? WHERE id=?", (artwork_id, device_id))
        elif kind == "ack":
            command = conn.execute("SELECT * FROM commands WHERE id=? AND device_id=?", (message.get("command_id"), device_id)).fetchone()
            if command and command['wall_deployment_id']:
                walls.handle_ack(conn,command,message,now)
            elif command and command["status"] in ("sent", "queued") and command["expires_at"] > now:
                status = "applied" if message.get("status") == "applied" else "failed"
                conn.execute("UPDATE commands SET status=?,acknowledged_at=?,error=? WHERE id=?", (status, now, str(message.get("error", ""))[:300], command["id"]))
                if status == "applied":
                    commerce.close_device(conn, device_id, except_command=command['id'])
                    first = json.loads(command["payload"])["artworks"][0]["id"]
                    conn.execute("UPDATE devices SET current_artwork_id=? WHERE id=?", (first, device_id))
                elif status == 'failed':
                    allowance = conn.execute("SELECT * FROM commerce_allowances WHERE command_id=? AND status='open'", (command['id'],)).fetchone()
                    if allowance:
                        commerce.close_allowance(conn, allowance)
        elif kind == 'billing_tick':
            commerce.rate_playback(conn, device_id, message, now)
        elif kind == "playback":
            event_id, command_id = message.get("event_id"), message.get("command_id")
            duration = message.get("duration_seconds")
            command = conn.execute("SELECT * FROM commands WHERE id=? AND device_id=? AND status='applied'", (command_id, device_id)).fetchone()
            if command and isinstance(event_id, str) and 1 <= len(event_id) <= 100 and type(duration) is int and 1 <= duration <= 3600:
                permitted = [a["id"] for a in json.loads(command["payload"])["artworks"]]
                if message.get("artwork_id") in permitted:
                    conn.execute("INSERT OR IGNORE INTO playback_events VALUES(?,?,?,?,?,?,0)", (event_id, device_id, command_id, message["artwork_id"], duration, now))
    if kind == "heartbeat":
        await ws.send_json({"type": "heartbeat_ack", "server_time": now})
    if kind == 'ack':
        await walls.advance_deployments()


@app.websocket("/ws/device/{device_id}")
async def device_ws(websocket: WebSocket, device_id: str):
    authorization = websocket.headers.get("authorization", "")
    try:
        device_auth(device_id, authorization)
    except HTTPException:
        await websocket.close(code=4401)
        return
    await websocket.accept()
    previous = CONNECTED.get(device_id)
    CONNECTED[device_id] = websocket
    if previous:
        await previous.close(code=4001, reason="replaced")
    with db() as conn:
        conn.execute("UPDATE devices SET last_seen=? WHERE id=?", (time.time(), device_id))
    try:
        await dispatch(device_id)
        while True:
            message = await asyncio.wait_for(websocket.receive_json(), timeout=ONLINE_TTL)
            if not isinstance(message, dict):
                await websocket.close(code=1008)
                break
            await receive_device(websocket, device_id, message)
    except (WebSocketDisconnect, asyncio.TimeoutError, ValueError, RuntimeError):
        pass
    finally:
        if CONNECTED.get(device_id) is websocket:
            CONNECTED.pop(device_id, None)
        try:
            await websocket.close()
        except RuntimeError:
            pass


from . import walls
app.include_router(walls.router)
from . import studio
app.include_router(studio.router)
from . import commerce
app.include_router(commerce.router)
