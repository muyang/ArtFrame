"""ArtFrame API: multi-workspace device, content and delivery service.

One API process holds the device WebSocket table; run a single replica behind the
reverse proxy (see docs/deployment.md). Storage is SQLite (development/tests) or
PostgreSQL (production) through app.db.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import os
import re
import secrets
import time
from contextlib import asynccontextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Literal, Optional

from fastapi import APIRouter, Depends, FastAPI, Header, HTTPException, Query, Request, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool

from . import config
from . import db as database
from .auth import Ctx, admin, client_ip, editor, limiter, load_session, record, staff_roles, viewer
from .media import MAX_UPLOAD_BYTES, image_focus, normalize_image, write_preview
from .video import MAX_VIDEO_BYTES, inspect_mp4

ROOT = Path(__file__).resolve().parents[3]
DB_PATH = Path(os.getenv("ARTFRAME_DB", str(ROOT / ".runtime/artframe.db")))
BOOTSTRAP_TOKEN = config.settings.bootstrap_token
PAIR_TTL = 600
ONLINE_TTL = 35
MEDIA_DIR = Path(os.getenv("ARTFRAME_MEDIA", str(ROOT / ".runtime/media")))
# The categories ArtFrame starts with; administrators edit the list (categories.py), so check with valid_category().
CATEGORIES = ["avant_garde", "illustration", "photography", "guofeng", "kids_doodle", "antiques", "motion"]
CONNECTED: dict = {}
log = logging.getLogger('artframe')


def valid_category(key, conn=None) -> bool:
    """Is this a category a work may have? (Hidden categories count: their works keep them.)"""
    if not isinstance(key, str) or not key:
        return False
    if conn is not None:
        return bool(conn.execute('SELECT 1 FROM categories WHERE key=?', (key,)).fetchone())
    with db() as own:
        return bool(own.execute('SELECT 1 FROM categories WHERE key=?', (key,)).fetchone())


def db():
    """Transaction-scoped connection (commit on clean exit). Kept as main.db() for modules and tests."""
    return database.connect()


def digest(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def initialize():
    from . import migrations
    MEDIA_DIR.mkdir(parents=True, exist_ok=True)
    if not database.is_postgres():
        DB_PATH.parent.mkdir(parents=True, exist_ok=True)
        import sqlite3
        raw = sqlite3.connect(DB_PATH)
        try:
            raw.execute('PRAGMA journal_mode=WAL')
        finally:
            raw.close()
    with database.connect() as conn:
        ran = migrations.migrate(conn)
    if ran:
        log.info('applied migrations %s', ran)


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


async def notify(device_id: str, message: dict) -> None:
    ws = CONNECTED.get(device_id)
    if ws:
        try:
            await ws.send_json(message)
        except (RuntimeError, OSError, WebSocketDisconnect):
            pass


LAST_TICK = {'at': 0.0}


async def retry_commands():
    while True:
        await asyncio.sleep(5)
        try:
            for device_id in list(CONNECTED):
                await dispatch(device_id)
        except Exception:
            log.exception('dispatch tick failed')
        for name, job in (('walls', walls.advance_deployments), ('schedules', schedules.run_due)):
            try:
                await job()
            except Exception:  # keep the delivery loop alive; visible in logs and /api/ready
                log.exception('%s tick failed', name)
        LAST_TICK['count'] = LAST_TICK.get('count', 0) + 1
        if LAST_TICK['count'] % 6 == 0:  # every 30 s: frames that follow a collection catch up with its changes
            try:
                await curation.sync_due()
            except Exception:
                log.exception('collections tick failed')
        if LAST_TICK['count'] % 6 == 3:  # every 30 s: works whose withdrawal notice period is over leave the catalogue
            try:
                artists.finish_withdrawals()
            except Exception:
                log.exception('withdrawals tick failed')
        if config.settings.commerce_sandbox:
            try:
                commerce.expire_allowances()
            except Exception:
                log.exception('commerce tick failed')
        LAST_TICK['at'] = time.time()


@asynccontextmanager
async def lifespan(_app):
    problems = config.settings.problems()
    if problems:
        raise RuntimeError('Refusing to start in production:\n- ' + '\n- '.join(problems))
    initialize()
    LAST_TICK['at'] = time.time()
    tasks = [asyncio.create_task(retry_commands()), asyncio.create_task(studio.run_queue())]
    try:
        yield
    finally:
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        database.close_pool()


API_PREFIX = '/api/v1'
LEGACY_PREFIX = '/api'  # unversioned alias kept for agents <= 0.4 and existing scripts; hidden from the schema

# The interactive API reference is a development tool: a production installation does not serve it (the contract is apps/api/openapi.json).
REFERENCE = {} if not config.settings.production else {'docs_url': None, 'redoc_url': None, 'openapi_url': None}
app = FastAPI(title="Miowl API", version="1.0.0-rc.3", lifespan=lifespan, **REFERENCE,
              description="Versioned API for the Miowl console, frame agents and integrations. "
                          "Browser clients authenticate with the session cookie and must send `X-ArtFrame-CSRF: 1` on writes.")
app.mount("/media", StaticFiles(directory=Path(__file__).resolve().parents[1] / "media"), name="media")
router = APIRouter()
app.add_middleware(
    CORSMiddleware,
    allow_origins=config.settings.web_origins,
    allow_credentials=True,
    allow_methods=['GET', 'POST', 'PUT', 'PATCH', 'DELETE'],
    # Authorization and X-ArtFrame-Device: browser frames. X-ArtFrame-Ref: the campaign a visitor arrived through.
    allow_headers=['Content-Type', 'X-ArtFrame-CSRF', 'Authorization', 'X-ArtFrame-Device', 'X-ArtFrame-Ref'],
    max_age=600,
)


@app.middleware('http')
async def security_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers.setdefault('X-Content-Type-Options', 'nosniff')
    response.headers.setdefault('Referrer-Policy', 'same-origin')
    response.headers.setdefault('X-Frame-Options', 'DENY')
    if request.url.path.startswith('/api/'):
        response.headers.setdefault('Cache-Control', 'no-store')
    return response


class RegisterRequest(BaseModel):
    device_sn: str = Field(pattern=r"^[A-Za-z0-9-]{3,64}$")
    model: str = Field(default="Miowl DIY 15.6", max_length=80)
    orientation: Literal["landscape", "portrait"] = "landscape"
    aspect: Literal['16:9', '4:3', '3:2', '1:1'] = '16:9'


class BrowserFrameRequest(BaseModel):
    name: str = Field(min_length=1, max_length=80)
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
    # The screen's proportions (long side : short side). A work that has another shape gets a mat or is cropped to fit.
    aspect: Optional[Literal['16:9', '4:3', '3:2', '1:1']] = None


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


# ---------------------------------------------------------------- scoping helpers

# The shared, read-only catalog: built-in samples plus artist works approved by a platform admin.
CATALOG_SQL = "(workspace_id IS NULL AND ((source='demo' AND catalog_status<>'withdrawn') OR catalog_status='approved'))"
STAFF_FIELDS = ('artist_user_id', 'review_note', 'reviewed_by', 'reviewed_at', 'submitted_at', 'allow_showcase')
# Not a frame's business: what a work costs and when it leaves.
FRAME_HIDDEN = ('edition_size', 'edition_price_cents', 'withdraw_at', 'withdraw_requested_at')


# Works a home collected (bought an edition of) stay its own for good: also after the artist withdrew them.
OWNED_SQL = "id IN (SELECT artwork_id FROM acquisitions WHERE workspace_id=? AND status='confirmed')"


def visible_artwork(conn, workspace_id: str, artwork_id: str):
    """Own artworks, the shared read-only catalog, and works this home collected."""
    return conn.execute(f"SELECT * FROM artworks WHERE id=? AND (workspace_id=? OR {CATALOG_SQL} OR {OWNED_SQL})",
                        (artwork_id, workspace_id, workspace_id)).fetchone()


def favorites(conn, workspace_id: str) -> set:
    return {r['artwork_id'] for r in conn.execute('SELECT artwork_id FROM artwork_favorites WHERE workspace_id=?', (workspace_id,))}


def collected(conn, workspace_id: str) -> dict:
    """Editions this home owns, by artwork."""
    return {r['artwork_id']: {'id': r['id'], 'number': r['number'], 'edition_no': r['edition_no'], 'edition_size': r['edition_size'], 'acquired_at': r['decided_at']}
            for r in conn.execute("SELECT id, artwork_id, number, edition_no, edition_size, decided_at FROM acquisitions WHERE workspace_id=? AND status='confirmed'",
                                  (workspace_id,))}


def editions_taken(conn) -> dict:
    """Editions sold or reserved by a request, by artwork."""
    return {r[0]: r[1] for r in conn.execute("SELECT artwork_id, COUNT(*) FROM acquisitions WHERE status IN ('pending','confirmed') GROUP BY artwork_id")}


PREVIEW_URL = re.compile(r'/uploads/([a-f0-9]{32})\.(jpg|mp4)')


def artwork_out(row, favs: set, owned: Optional[dict] = None, taken: Optional[dict] = None) -> dict:
    """A work as a member sees it. Shared works come as a preview: the original file only goes to frames and to homes
    that collected the work. A shared video has no preview (`image_url` is empty; the website shows a placard)."""
    data = dict(row)
    for key in STAFF_FIELDS:
        data.pop(key, None)
    data['is_favorite'] = data['id'] in favs
    data['editable'] = bool(data.get('workspace_id'))
    # Members' works: showing them on a frame needs an active membership (see membership.py).
    data['premium'] = membership.premium(row)
    data['collected'] = (owned or {}).get(data['id'])
    for key in ('allow_derivatives', 'allow_crop', 'allow_motion'):
        data[key] = bool(data.get(key, key != 'allow_derivatives'))
    size = data.get('edition_size') or 0
    open_for_sale = bool(size) and data.get('catalog_status') == 'approved' and not data.get('withdraw_at') and not data.get('workspace_id')
    data['edition'] = {'size': size, 'price_cents': data.get('edition_price_cents') or 0,
                       'left': max(0, size - (taken or {}).get(data['id'], 0))} if open_for_sale else None
    for key in ('edition_size', 'edition_price_cents', 'withdraw_requested_at'):
        data.pop(key, None)
    shared = PREVIEW_URL.fullmatch(data['image_url']) if not data.get('workspace_id') else None
    data['original'] = not shared or bool(data['collected'])
    if shared and not data['collected']:
        data['image_url'] = f'/previews/{shared.group(1)}.jpg' if shared.group(2) == 'jpg' else ''
    return data


def workspace_device(conn, workspace_id: str, device_id: str):
    return conn.execute('SELECT * FROM devices WHERE id=? AND workspace_id=? AND is_bound=1', (device_id, workspace_id)).fetchone()


def device_from_bearer(request) -> Optional[dict]:
    """Devices download media with `Authorization: Bearer <token>` and `X-ArtFrame-Device: <id>`."""
    device_id = request.headers.get('x-artframe-device', '')
    token = request.headers.get('authorization', '').removeprefix('Bearer ')
    if not device_id or not token:
        return None
    with db() as conn:
        row = conn.execute('SELECT * FROM devices WHERE id=?', (device_id,)).fetchone()
    if row and secrets.compare_digest(row['token_hash'], digest(token)):
        return dict(row)
    return None


def authorize_media(request: Request, owner_workspace: Optional[str]) -> None:
    """Members of the owning workspace, or its bound devices. Everyone else gets 404."""
    if owner_workspace is None:
        raise HTTPException(404, 'artwork_not_found')
    device = device_from_bearer(request)
    if device is not None:
        if device['is_bound'] and device['workspace_id'] == owner_workspace:
            return
        raise HTTPException(404, 'artwork_not_found')
    ctx = load_session(request)
    if ctx:
        with db() as conn:
            if conn.execute('SELECT 1 FROM memberships WHERE user_id=? AND workspace_id=?', (ctx.user_id, owner_workspace)).fetchone():
                return
    raise HTTPException(404, 'artwork_not_found')


def authorize_artwork_media(request: Request, owner: Optional[dict], preview: bool = False) -> None:
    """Who may fetch a work's file.

    A home's own media: its members and its frames. A shared (catalogue) work: bound frames get the original, signed-in
    people get the preview only, and the original as well when their home collected the work. Unreviewed, withdrawn and
    hidden works: the artist and platform admins, plus the homes that collected them."""
    if owner is None:
        raise HTTPException(404, 'artwork_not_found')
    if owner.get('workspace_id'):
        return authorize_media(request, owner['workspace_id'])
    device = device_from_bearer(request)
    published = owner.get('catalog_status') == 'approved' or (owner.get('source') == 'demo' and owner.get('catalog_status') != 'withdrawn')
    if device is not None:
        if device['is_bound'] and published:
            return
        if device['is_bound'] and owner.get('id'):
            with db() as conn:  # a collected work keeps playing after its artist withdrew it
                if conn.execute("SELECT 1 FROM acquisitions WHERE artwork_id=? AND workspace_id=? AND status='confirmed'",
                                (owner['id'], device['workspace_id'])).fetchone():
                    return
        raise HTTPException(404, 'artwork_not_found')
    ctx = load_session(request)
    if ctx:
        if published and preview:
            return
        if owner.get('artist_user_id') and ctx.user_id == owner['artist_user_id']:
            return
        with db() as conn:
            if 'admin' in staff_roles(conn, ctx.user_id):
                return
            if owner.get('id') and conn.execute(
                    """SELECT 1 FROM acquisitions q JOIN memberships m ON m.workspace_id=q.workspace_id
                       WHERE q.artwork_id=? AND q.status='confirmed' AND m.user_id=?""", (owner['id'], ctx.user_id)).fetchone():
                return
    raise HTTPException(404, 'artwork_not_found')


PRIVATE_MEDIA = {'Cache-Control': 'private, max-age=31536000, immutable', 'X-Content-Type-Options': 'nosniff'}


# ---------------------------------------------------------------- devices

@router.post("/devices/register", status_code=201)
def register_device(req: RegisterRequest, request: Request, x_bootstrap_token: str = Header(default="")):
    limiter.hit('register:' + client_ip(request), 30, 3600)
    if not secrets.compare_digest(x_bootstrap_token.encode(), config.settings.bootstrap_token.encode()):
        raise HTTPException(401, "invalid_bootstrap_token")
    token = secrets.token_urlsafe(32)
    code = f"{secrets.randbelow(1000000):06d}"
    now = time.time()
    try:
        with db() as conn:
            conn.execute("INSERT INTO devices(id,name,model,token_hash,pair_hash,pair_expires,orientation,aspect,created_at) VALUES(?,?,?,?,?,?,?,?,?)",
                         (req.device_sn, req.device_sn, req.model, digest(token), digest(code), now + PAIR_TTL, req.orientation, req.aspect, now))
    except database.IntegrityError:
        raise HTTPException(409, "device_already_registered")
    return {"device_id": req.device_sn, "device_token": token, "pair_code": code, "expires_in": PAIR_TTL}


def device_auth(device_id: str, authorization: str = Header(default="")):
    token = authorization.removeprefix("Bearer ")
    with db() as conn:
        row = conn.execute("SELECT * FROM devices WHERE id=?", (device_id,)).fetchone()
    if not row or not secrets.compare_digest(row["token_hash"], digest(token)):
        raise HTTPException(401, "invalid_device_token")
    return dict(row)


@router.post("/devices/{device_id}/pairing")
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


class CodeCheck(BaseModel):
    pair_code: str = Field(pattern=r"^\d{6}$")


@router.post("/devices/check-code")
def check_pair_code(req: CodeCheck, request: Request):
    """Public, for "Set up your frame": is this a new frame's current code? Says which model, nothing else."""
    auth.limit_pairing(client_ip(request))
    with db() as conn:
        row = auth.pending_device(conn, req.pair_code)
    if not row:
        raise HTTPException(404, "invalid_or_expired_pair_code")
    return {"model": row["model"] or "Miowl"}


@router.get("/devices")
def list_devices(ctx: Ctx = Depends(viewer)):
    with db() as conn:
        rows = conn.execute('''SELECT id,name,model,is_bound,lan_ip,orientation,aspect,last_seen,current_artwork_id,group_name,firmware,capabilities,
                                      settings,activated_at,created_at FROM devices WHERE workspace_id=? AND is_bound=1 ORDER BY created_at''',
                            (ctx.workspace_id,)).fetchall()
        following = {r['device_id']: dict(r) for r in conn.execute(
            '''SELECT ch.device_id, ch.collection_id, c.title_zh, c.title_en, ch.synced_at, ch.last_error
               FROM device_channels ch JOIN collections c ON c.id=ch.collection_id WHERE ch.workspace_id=?''', (ctx.workspace_id,))}
    return [{**dict(r), 'capabilities': json.loads(r['capabilities']), 'is_bound': bool(r['is_bound']), 'is_online': device_online(r),
             'settings': frame_settings.effective(r['settings']), 'settings_supported': frame_settings.supported(r),
             'following': following.get(r['id'])} for r in rows]


@router.post("/devices/pair")
def pair_device(req: PairRequest, ctx: Ctx = Depends(admin)):
    limiter.hit('pair-ip:' + ctx.ip, 20, 600)
    limiter.hit('pair-ws:' + ctx.workspace_id, 20, 600)
    limiter.hit('pair-global', 300, 600)
    if not req.device_name.strip():
        raise HTTPException(422, "device_name_required")
    with db() as conn:
        conn.begin_immediate()
        row = auth.pending_device(conn, req.pair_code)
        if not row:
            raise HTTPException(404, "invalid_or_expired_pair_code")
        member = auth.claim_device(conn, row, ctx.workspace_id, req.device_name, ctx.user_id, ctx.ip)
    return {"status": "bound", "device_id": row['id'], "membership_started": member}


BROWSER_MODEL = 'Browser frame'


@router.post('/devices/browser', status_code=201)
def create_browser_frame(req: BrowserFrameRequest, ctx: Ctx = Depends(admin)):
    """A frame that runs in any web browser (a test tab, an old phone, tablet or TV), bound to this workspace at once.
    The token is returned once; the console puts it in the frame link's #fragment so it never reaches server logs."""
    limiter.hit('browser-frame:' + ctx.workspace_id, 30, 3600)
    name = req.name.strip()
    if not name:
        raise HTTPException(422, 'device_name_required')
    device_id, token, now = 'WEB-' + secrets.token_hex(4).upper(), secrets.token_urlsafe(32), time.time()
    with db() as conn:
        if auth.space_binding_blocked(conn, ctx.workspace_id):
            raise HTTPException(409, 'space_unavailable')
        if auth.screen_limit_reached(conn, ctx.workspace_id):
            raise HTTPException(409, 'screen_limit_reached')
        conn.execute("INSERT INTO devices(id,name,model,token_hash,is_bound,workspace_id,orientation,group_name,firmware,created_at) VALUES(?,?,?,?,1,?,?,?,?,?)",
                     (device_id, name, BROWSER_MODEL, digest(token), ctx.workspace_id, req.orientation, 'Studio', 'web', now))
        record(ctx, 'device.browser_created', device_id, {'name': name}, conn=conn)
    return {'device_id': device_id, 'device_token': token}


@router.post('/devices/{device_id}/browser-link')
async def renew_browser_link(device_id: str, ctx: Ctx = Depends(admin)):
    """New link for a browser frame (lost or leaked link). The old link stops working immediately."""
    token = secrets.token_urlsafe(32)
    with db() as conn:
        device = workspace_device(conn, ctx.workspace_id, device_id)
        if not device:
            raise HTTPException(404, 'bound_device_not_found')
        if device['model'] != BROWSER_MODEL:
            raise HTTPException(409, 'not_browser_frame')
        conn.execute('UPDATE devices SET token_hash=? WHERE id=?', (digest(token), device_id))
        record(ctx, 'device.browser_link_renewed', device_id, conn=conn)
    ws = CONNECTED.pop(device_id, None)
    if ws:
        try:
            await ws.close(code=4401)
        except RuntimeError:
            pass
    return {'device_id': device_id, 'device_token': token}


@router.patch("/devices/{device_id}")
def update_device(device_id: str, req: DevicePatch, ctx: Ctx = Depends(admin)):
    fields = req.model_dump(exclude_none=True)
    if any(isinstance(value, str) and not value.strip() for value in fields.values()):
        raise HTTPException(422, "device_name_required")
    with db() as conn:
        if not workspace_device(conn, ctx.workspace_id, device_id):
            raise HTTPException(404, "bound_device_not_found")
        if fields:
            conn.execute(f"UPDATE devices SET {','.join(f'{key}=?' for key in fields)} WHERE id=?", (*[v.strip() for v in fields.values()], device_id))
            record(ctx, 'device.updated', device_id, fields, conn=conn)
    return {"status": "updated"}


@router.post('/devices/{device_id}/unpair')
async def unpair_device(device_id: str, ctx: Ctx = Depends(admin)):
    """Release a frame from this workspace. It clears its screen and cache, then shows a new pairing code."""
    with db() as conn:
        conn.begin_immediate()
        if not workspace_device(conn, ctx.workspace_id, device_id):
            raise HTTPException(404, 'bound_device_not_found')
        if conn.execute('SELECT 1 FROM screen_group_slots WHERE device_id=? LIMIT 1', (device_id,)).fetchone():
            raise HTTPException(409, 'device_in_screen_group')
        cancelled = walls.cancel_pending_for_devices(conn, [device_id])
        conn.execute("UPDATE commands SET status='superseded' WHERE device_id=? AND status IN ('queued','sent')", (device_id,))
        commerce.close_device(conn, device_id)
        conn.execute('DELETE FROM commerce_seats WHERE device_id=?', (device_id,))
        curation.stop_following(conn, [device_id])
        # The next home sets the frame up its own way.
        conn.execute("UPDATE devices SET settings='{}', settings_version=settings_version+1 WHERE id=?", (device_id,))
        for row in conn.execute('SELECT id, device_ids FROM schedules WHERE workspace_id=?', (ctx.workspace_id,)).fetchall():
            ids = json.loads(row['device_ids'])
            if device_id in ids:
                remaining = [d for d in ids if d != device_id]
                if remaining:
                    conn.execute('UPDATE schedules SET device_ids=? WHERE id=?', (json.dumps(remaining), row['id']))
                else:
                    conn.execute("UPDATE schedules SET device_ids='[]',enabled=0,next_run_at=NULL WHERE id=?", (row['id'],))
        conn.execute("UPDATE devices SET is_bound=0,workspace_id=NULL,current_artwork_id=NULL,group_name='Studio',name=id WHERE id=?", (device_id,))
        record(ctx, 'device.unpaired', device_id, conn=conn)
    await walls.send_cancellations(cancelled)
    await notify(device_id, {'action': 'UNPAIRED'})
    return {'status': 'unpaired'}


# ---------------------------------------------------------------- artworks & media

@router.get("/artworks")
def list_artworks(ctx: Ctx = Depends(viewer), category: Optional[str] = None, q: str = ""):
    if category and category != "all" and not valid_category(category):
        raise HTTPException(422, "invalid_category")
    with db() as conn:
        rows = conn.execute(f"SELECT * FROM artworks WHERE rights<>'sandbox_commerce' AND (workspace_id=? OR {CATALOG_SQL} OR {OWNED_SQL}) ORDER BY id",
                            (ctx.workspace_id, ctx.workspace_id)).fetchall()
        favs, owned, taken = favorites(conn, ctx.workspace_id), collected(conn, ctx.workspace_id), editions_taken(conn)
    return [artwork_out(a, favs, owned, taken) for a in rows if (not category or category == "all" or a["category"] == category) and q.casefold() in (a["title_zh"] + a["title_en"] + a["creator"]).casefold()]


def upload_owner(conn, file_name: str) -> Optional[str]:
    row = conn.execute('SELECT workspace_id FROM artworks WHERE image_url=?', ('/uploads/' + file_name,)).fetchone()
    if row:
        return row['workspace_id']
    row = conn.execute('''SELECT d.workspace_id FROM wall_tiles t JOIN wall_deployments d ON d.id=t.deployment_id
                          WHERE t.file_name=?''', (file_name,)).fetchone()
    return row['workspace_id'] if row else None


def media_owner(conn, file_name: str) -> Optional[dict]:
    row = conn.execute('SELECT id, workspace_id, artist_user_id, catalog_status, source FROM artworks WHERE image_url=?',
                       ('/uploads/' + file_name,)).fetchone()
    if row:
        return dict(row)
    workspace_id = upload_owner(conn, file_name)
    return {'workspace_id': workspace_id} if workspace_id else None


@app.get('/uploads/{file_name}')
def uploaded_image(file_name: str, request: Request):
    if not re.fullmatch(r'[a-f0-9]{32}\.(jpg|mp4)', file_name):
        raise HTTPException(404, 'artwork_not_found')
    path = MEDIA_DIR / file_name
    if not path.is_file():
        raise HTTPException(404, 'artwork_not_found')
    with db() as conn:
        owner = media_owner(conn, file_name)
    authorize_artwork_media(request, owner)
    return FileResponse(path, media_type='video/mp4' if file_name.endswith('.mp4') else 'image/jpeg', headers=PRIVATE_MEDIA)


@app.get('/previews/{file_name}')
def preview_image(file_name: str, request: Request):
    """A smaller copy of a work (long edge at most 1280 px) for the website: what signed-in people see of shared works."""
    if not re.fullmatch(r'[a-f0-9]{32}\.jpg', file_name):
        raise HTTPException(404, 'artwork_not_found')
    source = MEDIA_DIR / file_name
    if not source.is_file():
        raise HTTPException(404, 'artwork_not_found')
    with db() as conn:
        owner = media_owner(conn, file_name)
    authorize_artwork_media(request, owner, preview=True)
    target = MEDIA_DIR / 'previews' / ('lib-' + file_name)
    if not target.is_file():
        try:
            write_preview(source, target)
        except (OSError, ValueError):
            raise HTTPException(404, 'artwork_not_found')
    return FileResponse(target, media_type='image/jpeg', headers=PRIVATE_MEDIA)


@app.get('/tiles/{file_name}')
def generated_svg_tile(file_name: str, request: Request):
    if not re.fullmatch(r'[a-f0-9]{32}\.svg', file_name) or not (MEDIA_DIR / file_name).is_file():
        raise HTTPException(404, 'artwork_not_found')
    with db() as conn:
        owner_ws = upload_owner(conn, file_name)
    authorize_media(request, owner_ws)
    return FileResponse(MEDIA_DIR / file_name, media_type='image/svg+xml', headers={**PRIVATE_MEDIA, 'Content-Security-Policy': "default-src 'none'; sandbox"})


@dataclass
class Upload:
    data: bytes
    width: int
    height: int
    color: str
    duration: float
    filename: str
    focus: tuple = (50, 50)


async def read_upload(request: Request, media_type: str) -> Upload:
    """Read, validate and normalize an uploaded image (re-encoded JPEG) or MP4, then store it."""
    chunks, length = [], 0
    async for chunk in request.stream():
        length += len(chunk)
        if length > (MAX_VIDEO_BYTES if media_type == 'video' else MAX_UPLOAD_BYTES):
            raise HTTPException(413, 'video_too_large' if media_type == 'video' else 'image_too_large')
        chunks.append(chunk)
    data = b''.join(chunks)
    duration, focus = 0, (50, 50)
    if media_type == 'video':
        width, height, duration = await run_in_threadpool(inspect_mp4, data)
        color = '#355b54'
    else:
        data, width, height, color = await run_in_threadpool(normalize_image, data)
        focus = await run_in_threadpool(image_focus, data)
    filename = secrets.token_hex(16) + ('.mp4' if media_type == 'video' else '.jpg')
    await run_in_threadpool((MEDIA_DIR / filename).write_bytes, data)
    return Upload(data=data, width=width, height=height, color=color, duration=duration, filename=filename, focus=focus)


def default_category() -> str:
    with db() as conn:
        row = conn.execute("SELECT key FROM categories WHERE active=1 ORDER BY (key='photography') DESC, sort LIMIT 1").fetchone()
    return row['key'] if row else ''


def check_metadata(title_zh: str, title_en: str, category: str, creator: str, rights_confirmed: bool) -> None:
    if not rights_confirmed:
        raise HTTPException(422, 'rights_confirmation_required')
    if not valid_category(category):
        raise HTTPException(422, 'invalid_category')
    if not all(s.strip() for s in (title_zh, title_en, creator)):
        raise HTTPException(422, 'metadata_required')


@router.post('/artworks/upload', status_code=201)
async def upload_artwork(
    request: Request,
    title_zh: str = Query(min_length=1, max_length=120),
    title_en: str = Query(min_length=1, max_length=120),
    category: str = Query(default=''),
    creator: str = Query(default='', max_length=80),
    rights_confirmed: bool = Query(default=False),
    source: Literal['upload', 'editor'] = 'upload',
    media_type: Literal['image', 'video'] = 'image',
    ctx: Ctx = Depends(editor),
):
    # A member's upload is private: it stays in their workspace (workspace_id set, rights 'personal') and plays on their own
    # frames only. Nothing here or in Website admin can put it in the catalogue: publishing is for signed artists, whose
    # rights are confirmed, through the artist studio.
    creator = creator.strip() or ctx.name or ctx.email
    category = category or default_category()
    check_metadata(title_zh, title_en, category, creator, rights_confirmed)
    limiter.hit('upload:' + ctx.workspace_id, 120, 3600)
    up = await read_upload(request, media_type)
    artwork_id = 'art_' + secrets.token_hex(16)
    path = MEDIA_DIR / up.filename
    try:
        with db() as conn:
            conn.execute('''INSERT INTO artworks(id,title_zh,title_en,category,image_url,color,creator,rights,orientation,source,width,height,created_at,checksum,media_type,duration_seconds,workspace_id,focus_x,focus_y)
                          VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)''',
                         (artwork_id, title_zh.strip(), title_en.strip(), category, '/uploads/' + up.filename, up.color, creator.strip(), 'personal',
                          'landscape' if up.width >= up.height else 'portrait', source, up.width, up.height, time.time(), hashlib.sha256(up.data).hexdigest(), media_type, up.duration, ctx.workspace_id, *up.focus))
            record(ctx, 'artwork.uploaded', artwork_id, {'media_type': media_type, 'bytes': len(up.data)}, conn=conn)
            artwork = artwork_out(conn.execute('SELECT * FROM artworks WHERE id=?', (artwork_id,)).fetchone(), set())
    except Exception:
        path.unlink(missing_ok=True)
        raise
    return artwork


@router.patch('/artworks/{artwork_id}')
def edit_artwork(artwork_id: str, req: ArtworkPatch, ctx: Ctx = Depends(editor)):
    fields = req.model_dump(exclude_none=True)
    version = fields.pop('version')
    favorite = fields.pop('is_favorite', None)
    if fields.get('category') is not None and not valid_category(fields['category']):
        raise HTTPException(422, 'invalid_category')
    for key in ('title_zh', 'title_en', 'creator'):
        if key in fields:
            fields[key] = fields[key].strip()
            if not fields[key]:
                raise HTTPException(422, 'metadata_required')
    with db() as conn:
        row = visible_artwork(conn, ctx.workspace_id, artwork_id)
        if not row:
            raise HTTPException(404, 'artwork_not_found')
        own = row['workspace_id'] == ctx.workspace_id
        if fields and not own:
            raise HTTPException(403, 'catalog_read_only')
        if own and row['version'] != version:
            raise HTTPException(409, 'update_conflict')
        if favorite is not None:
            if favorite:
                conn.execute('INSERT INTO artwork_favorites(workspace_id,artwork_id,created_at) VALUES(?,?,?) ON CONFLICT DO NOTHING', (ctx.workspace_id, artwork_id, time.time()))
            else:
                conn.execute('DELETE FROM artwork_favorites WHERE workspace_id=? AND artwork_id=?', (ctx.workspace_id, artwork_id))
        if own and (fields or favorite is not None):
            assignments = ''.join(f'{key}=?,' for key in fields)
            result = conn.execute(f"UPDATE artworks SET {assignments}version=version+1 WHERE id=? AND version=?", (*fields.values(), artwork_id, version))
            if not result.rowcount:
                raise HTTPException(409, 'update_conflict')
        if fields:
            record(ctx, 'artwork.edited', artwork_id, {'fields': sorted(fields)}, conn=conn)
        return artwork_out(conn.execute('SELECT * FROM artworks WHERE id=?', (artwork_id,)).fetchone(), favorites(conn, ctx.workspace_id),
                           collected(conn, ctx.workspace_id), editions_taken(conn))


# ---------------------------------------------------------------- saved playlists

def playlist_dict(conn, row):
    return {**dict(row), 'artwork_ids': [r['artwork_id'] for r in conn.execute('SELECT artwork_id FROM playlist_items WHERE playlist_id=? ORDER BY position', (row['id'],))]}


def validate_playlist(conn, workspace_id: str, req: SavedPlaylistRequest):
    if not req.name.strip():
        raise HTTPException(422, 'playlist_name_required')
    if len(set(req.artwork_ids)) != len(req.artwork_ids):
        raise HTTPException(422, 'duplicate_artworks')
    for artwork_id in req.artwork_ids:
        if not visible_artwork(conn, workspace_id, artwork_id):
            raise HTTPException(404, 'artwork_not_found')


def get_playlist(conn, workspace_id: str, playlist_id: str):
    row = conn.execute('SELECT * FROM saved_playlists WHERE id=? AND workspace_id=?', (playlist_id, workspace_id)).fetchone()
    if not row:
        raise HTTPException(404, 'playlist_not_found')
    return row


@router.get('/saved-playlists')
def list_saved_playlists(ctx: Ctx = Depends(viewer)):
    with db() as conn:
        return [playlist_dict(conn, row) for row in conn.execute('SELECT * FROM saved_playlists WHERE workspace_id=? ORDER BY updated_at DESC', (ctx.workspace_id,)).fetchall()]


@router.post('/saved-playlists', status_code=201)
def save_playlist(req: SavedPlaylistRequest, ctx: Ctx = Depends(editor)):
    now, playlist_id = time.time(), 'pl_' + secrets.token_hex(16)
    with db() as conn:
        validate_playlist(conn, ctx.workspace_id, req)
        conn.execute('INSERT INTO saved_playlists(id,name,interval_seconds,matte_style,created_at,updated_at,workspace_id) VALUES(?,?,?,?,?,?,?)',
                     (playlist_id, req.name.strip(), req.interval_seconds, req.matte_style, now, now, ctx.workspace_id))
        conn.executemany('INSERT INTO playlist_items(playlist_id,position,artwork_id) VALUES(?,?,?)', [(playlist_id, i, wid) for i, wid in enumerate(req.artwork_ids)])
        record(ctx, 'playlist.created', playlist_id, {'name': req.name.strip()}, conn=conn)
        return playlist_dict(conn, get_playlist(conn, ctx.workspace_id, playlist_id))


@router.put('/saved-playlists/{playlist_id}')
def update_playlist(playlist_id: str, req: SavedPlaylistRequest, ctx: Ctx = Depends(editor)):
    if req.version is None:
        raise HTTPException(422, 'version_required')
    with db() as conn:
        validate_playlist(conn, ctx.workspace_id, req)
        get_playlist(conn, ctx.workspace_id, playlist_id)
        result = conn.execute('UPDATE saved_playlists SET name=?,interval_seconds=?,matte_style=?,updated_at=?,version=version+1 WHERE id=? AND version=?',
                              (req.name.strip(), req.interval_seconds, req.matte_style, time.time(), playlist_id, req.version))
        if not result.rowcount:
            raise HTTPException(409, 'update_conflict')
        conn.execute('DELETE FROM playlist_items WHERE playlist_id=?', (playlist_id,))
        conn.executemany('INSERT INTO playlist_items(playlist_id,position,artwork_id) VALUES(?,?,?)', [(playlist_id, i, wid) for i, wid in enumerate(req.artwork_ids)])
        record(ctx, 'playlist.updated', playlist_id, conn=conn)
        return playlist_dict(conn, get_playlist(conn, ctx.workspace_id, playlist_id))


@router.delete('/saved-playlists/{playlist_id}')
def delete_playlist(playlist_id: str, version: int = Query(ge=1), ctx: Ctx = Depends(editor)):
    with db() as conn:
        get_playlist(conn, ctx.workspace_id, playlist_id)
        if conn.execute('SELECT id FROM schedules WHERE playlist_id=? LIMIT 1', (playlist_id,)).fetchone():
            raise HTTPException(409, 'playlist_in_use')
        if not conn.execute('DELETE FROM saved_playlists WHERE id=? AND version=?', (playlist_id, version)).rowcount:
            raise HTTPException(409, 'update_conflict')
        record(ctx, 'playlist.deleted', playlist_id, conn=conn)
    return {'status': 'deleted'}


@router.post('/devices/batch-group')
def batch_group(req: BatchGroupRequest, ctx: Ctx = Depends(admin)):
    if not req.group_name.strip():
        raise HTTPException(422, 'group_name_required')
    results = []
    with db() as conn:
        for device_id in dict.fromkeys(req.device_ids):
            changed = conn.execute('UPDATE devices SET group_name=? WHERE id=? AND is_bound=1 AND workspace_id=?', (req.group_name.strip(), device_id, ctx.workspace_id)).rowcount
            results.append({'device_id': device_id, 'status': 'updated' if changed else 'failed', 'error': None if changed else 'bound_device_not_found'})
    return {'results': results}


# ---------------------------------------------------------------- delivery

@router.post('/deployments', status_code=202)
async def deploy_saved_playlist(req: BatchPushRequest, ctx: Ctx = Depends(editor)):
    with db() as conn:
        row = get_playlist(conn, ctx.workspace_id, req.playlist_id)
        if row['version'] != req.playlist_version:
            raise HTTPException(409, 'update_conflict')
        playlist = playlist_dict(conn, row)
    results = []
    for device_id in dict.fromkeys(req.device_ids):
        try:
            command = await create_command(ctx.workspace_id, device_id, playlist['artwork_ids'], playlist['interval_seconds'], playlist['matte_style'])
            results.append({'device_id': device_id, **command})
        except HTTPException as exc:
            results.append({'device_id': device_id, 'status': 'failed', 'error': exc.detail})
    record(ctx, 'playlist.deployed', req.playlist_id, {'devices': len(results), 'failed': sum(r['status'] == 'failed' for r in results)})
    return {'results': results}


async def create_command(workspace_id: str, device_id: str, artwork_ids: list, interval: int, matte: str, channel: bool = False):
    """Put works on a frame. `channel`: sent by the collection the frame follows; anything else ends the following."""
    command_id = secrets.token_hex(16)
    now = time.time()
    with db() as conn:
        conn.begin_immediate()
        dev = conn.execute("SELECT * FROM devices WHERE id=? AND workspace_id=?", (device_id, workspace_id)).fetchone()
        if not dev:
            raise HTTPException(404, "device_not_found")
        if not dev["is_bound"]:
            raise HTTPException(409, "device_not_bound")
        if not artwork_ids:
            raise HTTPException(409, 'playlist_empty')
        works, rows = [], []
        for artwork_id in artwork_ids:
            row = visible_artwork(conn, workspace_id, artwork_id)
            if not row:
                raise HTTPException(404, "artwork_not_found")
            rows.append(row)
            work = dict(row)
            for key in ('workspace_id', 'catalog_status', *STAFF_FIELDS, *FRAME_HIDDEN):
                work.pop(key, None)
            works.append(work)
        membership.require(conn, workspace_id, rows)
        payload = {"action": "DISPLAY_PLAYLIST", "artworks": works, "interval_seconds": interval, "matte_style": matte}
        if any(a['media_type'] == 'video' for a in works) and 'video' not in json.loads(dev['capabilities']):
            raise HTTPException(409, 'device_video_unsupported')
        if any(art['rights'] == 'sandbox_commerce' for art in works):
            if not config.settings.commerce_sandbox:
                raise HTTPException(404, 'artwork_not_found')
            commerce.close_device(conn, device_id)
        payload.update(commerce.authorize_playback(conn, dev, works, command_id, now))
        cancelled = walls.cancel_pending_for_devices(conn, [device_id])
        if not channel:
            curation.stop_following(conn, [device_id])
        conn.execute("UPDATE commands SET status='superseded' WHERE device_id=? AND status IN ('queued','sent')", (device_id,))
        conn.execute("INSERT INTO commands(id,device_id,payload,created_at,expires_at,workspace_id) VALUES(?,?,?,?,?,?)",
                     (command_id, device_id, json.dumps(payload), now, payload.get('access_until', now + 86400), workspace_id))
    await walls.send_cancellations(cancelled)
    await dispatch(device_id)
    with db() as conn:
        row = conn.execute("SELECT status FROM commands WHERE id=?", (command_id,)).fetchone()
    return {"command_id": command_id, "status": row["status"], "transport": "websocket"}


@router.post("/devices/push", status_code=202)
async def push_artwork(req: PushRequest, ctx: Ctx = Depends(editor)):
    return await create_command(ctx.workspace_id, req.device_id, [req.artwork_id], 30, req.matte_style)


@router.post("/playlists/push", status_code=202)
async def push_playlist(req: PlaylistRequest, ctx: Ctx = Depends(editor)):
    return await create_command(ctx.workspace_id, req.device_id, req.artwork_ids, req.interval_seconds, req.matte_style)


@router.get("/commands")
def list_commands(ctx: Ctx = Depends(viewer), device_id: Optional[str] = None):
    with db() as conn:
        # Expire offline work as well, without requiring a live connection.
        conn.execute("UPDATE commands SET status='expired' WHERE status IN ('queued','sent') AND expires_at<=?", (time.time(),))
        sql = "SELECT id,device_id,status,attempts,created_at,acknowledged_at,error FROM commands WHERE workspace_id=?"
        params = [ctx.workspace_id]
        if device_id is not None:
            sql += " AND device_id=?"
            params.append(device_id)
        rows = conn.execute(sql + " ORDER BY created_at DESC LIMIT 30", params).fetchall()
    return [dict(row) for row in rows]


@router.get("/playback-events")
def playback_events(ctx: Ctx = Depends(viewer)):
    with db() as conn:
        rows = conn.execute('''SELECT e.* FROM playback_events e JOIN devices d ON d.id=e.device_id
                               WHERE d.workspace_id=? ORDER BY e.received_at DESC LIMIT 30''', (ctx.workspace_id,)).fetchall()
    return [dict(row) for row in rows]


# ---------------------------------------------------------------- device channel

DEVICE_CAPABILITIES = ('image', 'video', 'wall_v1', 'wall_svg_tiles', 'billing_v1', 'auth_media_v1', 'unpair_v1', 'playback_v1', 'settings_v1')


def record_playback(conn, device_id: str, command, message: dict, event_id: str, duration: int, now: float) -> None:
    """Store one display span; artists' usage and royalties are computed from these (see artist_insights).

    A span is one play; long spans arrive in parts marked `continues`. Frames that were offline report when the span
    ended (server clock, up to three days back). A spanned screen wall shows one work across several screens, so
    only its first screen counts. A frame can never report more display time than real time passes.
    """
    payload = json.loads(command['payload'])
    artwork = next((a for a in payload['artworks'] if a['id'] == message.get('artwork_id')), None)
    if not artwork or (str(artwork.get('image_url', '')).startswith('/tiles/') and payload.get('position', 0) != 0):
        return
    ended = message.get('ended_at')
    played_at = min(float(ended), now) if type(ended) in (int, float) and now - 3 * 86400 <= ended <= now + 60 else now
    overlap = conn.execute('SELECT COALESCE(SUM(duration_seconds),0) FROM playback_events WHERE device_id=? AND played_at>? AND played_at<=?',
                           (device_id, played_at - 3600, played_at + 3600)).fetchone()[0]
    if overlap + duration > 7200 + 120:
        return
    workspace = conn.execute('SELECT workspace_id FROM devices WHERE id=?', (device_id,)).fetchone()
    conn.execute('''INSERT INTO playback_events(event_id,device_id,command_id,artwork_id,duration_seconds,received_at,billable,continues,played_at,workspace_id)
                    VALUES(?,?,?,?,?,?,0,?,?,?) ON CONFLICT DO NOTHING''',
                 (event_id, device_id, command['id'], artwork['id'], duration, now, int(message.get('continues') is True), played_at,
                  workspace['workspace_id'] if workspace else None))


async def receive_device(ws: WebSocket, device_id: str, message: dict):
    now = time.time()
    kind = message.get("type")
    paired, settings = False, None
    with db() as conn:
        conn.execute("UPDATE devices SET last_seen=? WHERE id=?", (now, device_id))
        if kind == "heartbeat":
            bound = conn.execute("SELECT is_bound, settings, settings_version FROM devices WHERE id=?", (device_id,)).fetchone()
            paired = bool(bound and bound["is_bound"])
            # A frame that runs other display settings than the saved ones (it was offline, or restarted) gets them again.
            if paired and frame_settings.CAPABILITY in (message.get('capabilities') or []) and message.get('settings_version') != bound['settings_version']:
                settings = frame_settings.message(bound)
            artwork_id = message.get("current_artwork_id")
            # Only accept content from the latest applied manifest, never superseded work.
            latest = conn.execute("SELECT payload,status FROM commands WHERE device_id=? ORDER BY created_at DESC LIMIT 1", (device_id,)).fetchone()
            permitted = latest and latest["status"] == "applied" and artwork_id in [a["id"] for a in json.loads(latest["payload"])["artworks"]]
            conn.execute("UPDATE devices SET lan_ip=?,firmware=? WHERE id=?", (str(message.get("lan_ip", ""))[:64], str(message.get("firmware", "0.1.0"))[:40], device_id))
            caps = message.get('capabilities', [])
            if isinstance(caps, list):
                conn.execute('UPDATE devices SET capabilities=? WHERE id=?', (json.dumps([c for c in caps if c in DEVICE_CAPABILITIES]), device_id))
            if permitted:
                conn.execute("UPDATE devices SET current_artwork_id=? WHERE id=?", (artwork_id, device_id))
        elif kind == "ack":
            command = conn.execute("SELECT * FROM commands WHERE id=? AND device_id=?", (message.get("command_id"), device_id)).fetchone()
            if command and command['wall_deployment_id']:
                walls.handle_ack(conn, command, message, now)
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
                record_playback(conn, device_id, command, message, event_id, duration, now)
    if kind == "heartbeat":
        # `paired` lets a frame that is showing its code drop it as soon as an owner has entered it (within one heartbeat).
        await ws.send_json({"type": "heartbeat_ack", "server_time": now, "paired": paired})
        if settings:
            await ws.send_json(settings)
    if kind == 'playback' and isinstance(message.get('event_id'), str) and len(message['event_id']) <= 100:
        # Acknowledged whether stored or not: resending a span that was refused would not change the outcome.
        await ws.send_json({'type': 'playback_ack', 'event_id': message['event_id']})
    if kind == 'ack':
        await walls.advance_deployments()


@app.websocket("/ws/device/{device_id}")
async def device_ws(websocket: WebSocket, device_id: str):
    authorization = websocket.headers.get("authorization", "")
    if authorization:
        try:
            device_auth(device_id, authorization)
        except HTTPException:
            await websocket.close(code=4401)
            return
        await websocket.accept()
    else:
        # Browsers cannot set headers on a WebSocket: browser frames send {"type":"auth","token":...} first.
        await websocket.accept()
        try:
            hello = await asyncio.wait_for(websocket.receive_json(), timeout=10)
            if not isinstance(hello, dict) or hello.get('type') != 'auth' or not isinstance(hello.get('token'), str):
                raise ValueError('auth_required')
            device_auth(device_id, 'Bearer ' + hello['token'])
        except (HTTPException, ValueError, asyncio.TimeoutError, WebSocketDisconnect, RuntimeError):
            try:
                await websocket.close(code=4401)
            except RuntimeError:
                pass
            return
    previous = CONNECTED.get(device_id)
    CONNECTED[device_id] = websocket
    if previous:
        await previous.close(code=4001, reason="replaced")
    with db() as conn:
        conn.execute("UPDATE devices SET last_seen=? WHERE id=?", (time.time(), device_id))
    try:
        await dispatch(device_id)
        await curation.sync_device(device_id)  # a frame that follows a collection catches up as soon as it is back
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


from . import (auth, walls, studio, commerce, schedules, ops, artists, platform_admin, site, ai_services, artist_insights, store, website,  # noqa: E402
               membership, frame_settings, curation, agreements, growth, editions, categories, artist_lab, pilot, billing, spaces, ai_creator, artist_pool, north_america)


def console_origin(request: Request) -> None:
    """Back-office APIs answer browsers only on the content console's origin (ARTFRAME_CONSOLE_ORIGINS), not the buyer website."""
    allowed = config.settings.console_origins
    origin = request.headers.get('origin', '').rstrip('/')
    if allowed and origin and origin not in allowed:
        raise HTTPException(403, 'console_only')


def mount(prefix: str, legacy: bool) -> None:
    """Every HTTP route lives under /api/v1; the legacy /api alias serves the same handlers."""
    extra = {'include_in_schema': False} if legacy else {}
    app.include_router(router, prefix=prefix, **extra)
    app.include_router(auth.router, prefix=prefix, **extra)
    app.include_router(walls.router, prefix=prefix, **extra)
    app.include_router(studio.router, prefix=prefix + '/studio', **extra)
    app.include_router(commerce.router, prefix=prefix + '/commerce', **extra)
    app.include_router(schedules.router, prefix=prefix, **extra)
    app.include_router(ops.router, prefix=prefix, **extra)
    if not legacy:  # new surfaces exist only in v1
        console = {'dependencies': [Depends(console_origin)]}
        app.include_router(artists.router, prefix=prefix + '/artist', **console)
        app.include_router(artist_insights.router, prefix=prefix + '/artist', **console)
        app.include_router(artist_insights.admin, prefix=prefix + '/admin', **console)
        app.include_router(platform_admin.router, prefix=prefix + '/admin', **console)
        app.include_router(site.admin, prefix=prefix + '/admin', **console)
        app.include_router(ai_services.admin, prefix=prefix + '/admin', **console)
        app.include_router(store.admin, prefix=prefix + '/admin', **console)
        app.include_router(site.router, prefix=prefix)
        app.include_router(store.router, prefix=prefix + '/store')
        app.include_router(website.admin, prefix=prefix + '/admin', **console)
        app.include_router(website.router, prefix=prefix)
        app.include_router(membership.router, prefix=prefix)
        app.include_router(membership.admin, prefix=prefix + '/admin', **console)
        app.include_router(pilot.router, prefix=prefix)
        app.include_router(spaces.router, prefix=prefix)
        app.include_router(pilot.admin, prefix=prefix + '/admin', **console)
        app.include_router(billing.router, prefix=prefix)
        app.include_router(spaces.admin, prefix=prefix + '/admin', **console)
        app.include_router(ai_creator.admin, prefix=prefix + '/admin', **console)
        app.include_router(artist_pool.admin, prefix=prefix + '/admin', **console)
        app.include_router(north_america.router, prefix=prefix)
        app.include_router(north_america.admin, prefix=prefix + '/admin', **console)
        app.include_router(billing.admin, prefix=prefix + '/admin', **console)
        app.include_router(frame_settings.router, prefix=prefix)
        app.include_router(curation.router, prefix=prefix)
        app.include_router(curation.admin, prefix=prefix + '/admin', **console)
        app.include_router(agreements.router, prefix=prefix + '/artist', **console)
        app.include_router(agreements.admin, prefix=prefix + '/admin', **console)
        app.include_router(editions.router, prefix=prefix)
        app.include_router(categories.router, prefix=prefix)
        app.include_router(categories.admin, prefix=prefix + '/admin', **console)
        app.include_router(artist_lab.router, prefix=prefix + '/artist', **console)
        app.include_router(editions.admin, prefix=prefix + '/admin', **console)
        app.include_router(growth.router, prefix=prefix)
        app.include_router(growth.admin, prefix=prefix + '/admin', **console)
        app.include_router(ops.portal, prefix=prefix + '/ops', **console)


mount(API_PREFIX, legacy=False)
mount(LEGACY_PREFIX, legacy=True)
app.include_router(ops.root)
