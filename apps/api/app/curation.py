"""Curated collections and content subscriptions.

An administrator curates collections of published catalogue works ("Ink and mountains", "Quiet mornings"). A home
subscribes to the ones it likes, and any of its frames can follow one: the frame then plays the collection and brings
itself up to date whenever the collection changes - works added, removed, reordered, or withdrawn by their artist.

A frame follows at most one collection, and stops following as soon as something else is put on it (a work, a playlist,
a wall, a schedule): the last choice made by a person always wins. Collections that contain members' works need an active
membership (see membership.py); when it ends the frame keeps what it shows and simply stops updating until it is renewed.

- `router` (mounted at /api/v1): browse, subscribe, choose the frames that follow.
- `admin` (mounted at /api/v1/admin, staff role 'admin', console origin only): curate.
"""
from __future__ import annotations

import hashlib
import json
import secrets
import time
from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from . import main as core
from . import membership
from .auth import Ctx, editor, platform_admin, platform_record, record, viewer

router = APIRouter(tags=['Collections'])
admin = APIRouter(tags=['Admin portal'])

MAX_WORKS = 40
Cadence = Literal['weekly', 'monthly', 'seasonal', 'occasional']
Matte = Literal['gallery_white', 'none', 'gallery_black']
# A shared work that is in the catalogue right now (same rule as main.CATALOG_SQL, for the alias `a`).
PUBLISHED = "(a.workspace_id IS NULL AND a.rights<>'sandbox_commerce' AND ((a.source='demo' AND a.catalog_status<>'withdrawn') OR a.catalog_status='approved'))"


def playable(conn, collection_id: str) -> list:
    """The collection's works that can be shown today, in order. Withdrawn or unpublished works drop out by themselves."""
    return conn.execute(f'''SELECT a.* FROM collection_items i JOIN artworks a ON a.id=i.artwork_id
                            WHERE i.collection_id=? AND {PUBLISHED} ORDER BY i.position''', (collection_id,)).fetchall()


def content_key(works: list, interval: int, matte: str) -> str:
    """Changes whenever what a following frame should play changes."""
    return hashlib.sha256(json.dumps([[w['id'], w['version']] for w in works] + [interval, matte]).encode()).hexdigest()[:32]


# ---------------------------------------------------------------- following

async def sync_device(device_id: str, cache: Optional[dict] = None) -> str:
    """Bring one frame up to date with the collection it follows. Returns what happened:
    none | paused | current | membership_required | failed | synced."""
    with core.db() as conn:
        ch = conn.execute('''SELECT ch.*, c.published, d.capabilities, d.is_bound, d.workspace_id AS device_workspace
                             FROM device_channels ch JOIN collections c ON c.id=ch.collection_id JOIN devices d ON d.id=ch.device_id
                             WHERE ch.device_id=?''', (device_id,)).fetchone()
        if not ch:
            return 'none'
        if not ch['is_bound'] or ch['device_workspace'] != ch['workspace_id']:
            conn.execute('DELETE FROM device_channels WHERE device_id=?', (device_id,))
            return 'none'
        if not ch['published']:
            return 'paused'
        if cache is not None and ch['collection_id'] in cache:
            works = cache[ch['collection_id']]
        else:
            works = playable(conn, ch['collection_id'])
            if cache is not None:
                cache[ch['collection_id']] = works
        if 'video' not in json.loads(ch['capabilities'] or '[]'):
            works = [w for w in works if w['media_type'] != 'video']
        if not works:
            return 'paused'
        key = content_key(works, ch['interval_seconds'], ch['matte_style'])
        if key == ch['synced_key']:
            return 'current'
        if any(membership.premium(w) for w in works) and not membership.content_entitled(conn, ch['workspace_id']):
            if ch['last_error'] != 'membership_required':
                conn.execute("UPDATE device_channels SET last_error='membership_required' WHERE device_id=?", (device_id,))
            return 'membership_required'
    try:
        await core.create_command(ch['workspace_id'], device_id, [w['id'] for w in works], ch['interval_seconds'], ch['matte_style'], channel=True)
    except HTTPException as exc:
        with core.db() as conn:
            conn.execute('UPDATE device_channels SET last_error=? WHERE device_id=?', (str(exc.detail)[:120], device_id))
        return 'failed'
    with core.db() as conn:
        conn.execute("UPDATE device_channels SET synced_key=?, synced_at=?, last_error='' WHERE device_id=?", (key, time.time(), device_id))
    return 'synced'


async def sync_due() -> int:
    """Called from the delivery loop: update every connected frame whose collection changed."""
    if not core.CONNECTED:
        return 0
    with core.db() as conn:
        following = [r['device_id'] for r in conn.execute('SELECT device_id FROM device_channels')]
    cache: dict = {}
    changed = 0
    for device_id in following:
        if device_id in core.CONNECTED and await sync_device(device_id, cache) == 'synced':
            changed += 1
    return changed


def stop_following(conn, device_ids: list) -> None:
    """Something else was put on these frames, or they left the home."""
    for device_id in device_ids:
        conn.execute('DELETE FROM device_channels WHERE device_id=?', (device_id,))


# ---------------------------------------------------------------- member API

class Subscription(BaseModel):
    # The frames of this home that follow the collection (replaces the previous choice). Empty: subscribed, on no frame yet.
    device_ids: list[str] = Field(default_factory=list, max_length=50)
    interval_seconds: int = Field(default=600, ge=10, le=3600)
    matte_style: Matte = 'gallery_white'


def collection_out(conn, row, workspace_id: str, favs: set, works: Optional[list] = None, full: bool = False) -> dict:
    works = playable(conn, row['id']) if works is None else works
    channels = conn.execute('SELECT device_id, interval_seconds, matte_style, synced_at, last_error FROM device_channels WHERE workspace_id=? AND collection_id=?',
                            (workspace_id, row['id'])).fetchall()
    data = {key: row[key] for key in ('id', 'title_zh', 'title_en', 'summary_zh', 'summary_en', 'cadence', 'updated_at')}
    data.update({
        'count': len(works), 'premium': any(membership.premium(w) for w in works),
        'covers': [core.artwork_out(w, favs) for w in works[:4]],
        'subscribed': bool(conn.execute('SELECT 1 FROM content_subscriptions WHERE workspace_id=? AND collection_id=?', (workspace_id, row['id'])).fetchone()),
        'frames': [dict(c) for c in channels],
    })
    if full:
        data['works'] = [core.artwork_out(w, favs) for w in works]
    return data


def published_collection(conn, collection_id: str):
    row = conn.execute('SELECT * FROM collections WHERE id=? AND published=1', (collection_id,)).fetchone()
    if not row:
        raise HTTPException(404, 'collection_not_found')
    return row


@router.get('/collections')
def list_collections(ctx: Ctx = Depends(viewer)):
    """Collections a home can subscribe to, the ones it subscribed to first."""
    with core.db() as conn:
        favs = core.favorites(conn, ctx.workspace_id)
        items = []
        for row in conn.execute('SELECT * FROM collections WHERE published=1 ORDER BY sort, published_at DESC, id').fetchall():
            works = playable(conn, row['id'])
            if works:
                items.append(collection_out(conn, row, ctx.workspace_id, favs, works))
        entitled = membership.content_entitled(conn, ctx.workspace_id)
    items.sort(key=lambda c: not c['subscribed'])
    return {'entitled': entitled, 'items': items}


@router.get('/collections/{collection_id}')
def get_collection(collection_id: str, ctx: Ctx = Depends(viewer)):
    with core.db() as conn:
        row = published_collection(conn, collection_id)
        return collection_out(conn, row, ctx.workspace_id, core.favorites(conn, ctx.workspace_id), full=True)


@router.put('/collections/{collection_id}/subscription')
async def subscribe(collection_id: str, req: Subscription, ctx: Ctx = Depends(editor)):
    """Subscribe this home to a collection and choose the frames that follow it. Those frames start playing it now."""
    device_ids = list(dict.fromkeys(req.device_ids))
    with core.db() as conn:
        conn.begin_immediate()
        row = published_collection(conn, collection_id)
        works = playable(conn, collection_id)
        if not works:
            raise HTTPException(404, 'collection_not_found')
        membership.require(conn, ctx.workspace_id, works)
        for device_id in device_ids:
            if not core.workspace_device(conn, ctx.workspace_id, device_id):
                raise HTTPException(404, 'bound_device_not_found')
        now = time.time()
        conn.execute('INSERT INTO content_subscriptions(workspace_id,collection_id,created_by,created_at) VALUES(?,?,?,?) ON CONFLICT DO NOTHING',
                     (ctx.workspace_id, collection_id, ctx.user_id, now))
        for stale in conn.execute('SELECT device_id FROM device_channels WHERE workspace_id=? AND collection_id=?', (ctx.workspace_id, collection_id)).fetchall():
            if stale['device_id'] not in device_ids:
                conn.execute('DELETE FROM device_channels WHERE device_id=?', (stale['device_id'],))
        for device_id in device_ids:
            conn.execute('''INSERT INTO device_channels(device_id,workspace_id,collection_id,interval_seconds,matte_style) VALUES(?,?,?,?,?)
                            ON CONFLICT(device_id) DO UPDATE SET workspace_id=excluded.workspace_id, collection_id=excluded.collection_id,
                            interval_seconds=excluded.interval_seconds, matte_style=excluded.matte_style, synced_key='', last_error='' ''',
                         (device_id, ctx.workspace_id, collection_id, req.interval_seconds, req.matte_style))
        record(ctx, 'collection.subscribed', collection_id, {'title': row['title_en'], 'frames': len(device_ids)}, conn=conn)
    results = [{'device_id': device_id, 'status': await sync_device(device_id)} for device_id in device_ids]
    with core.db() as conn:
        data = collection_out(conn, published_collection(conn, collection_id), ctx.workspace_id, core.favorites(conn, ctx.workspace_id), full=True)
    return {**data, 'results': results}


@router.delete('/collections/{collection_id}/subscription')
def unsubscribe(collection_id: str, ctx: Ctx = Depends(editor)):
    """Stop the subscription. Frames that followed it keep what they show until something else is put on them."""
    with core.db() as conn:
        removed = conn.execute('DELETE FROM content_subscriptions WHERE workspace_id=? AND collection_id=?', (ctx.workspace_id, collection_id)).rowcount
        conn.execute('DELETE FROM device_channels WHERE workspace_id=? AND collection_id=?', (ctx.workspace_id, collection_id))
        if removed:
            record(ctx, 'collection.unsubscribed', collection_id, conn=conn)
    return {'status': 'unsubscribed'}


# ---------------------------------------------------------------- console: curate

class CollectionRequest(BaseModel):
    title_zh: str = Field(min_length=1, max_length=80)
    title_en: str = Field(min_length=1, max_length=80)
    summary_zh: str = Field(default='', max_length=400)
    summary_en: str = Field(default='', max_length=400)
    cadence: Cadence = 'monthly'
    artwork_ids: list[str] = Field(default_factory=list, max_length=MAX_WORKS)
    published: bool = False
    sort: int = Field(default=0, ge=0, le=999)
    # Required when changing a collection: the version the editor loaded.
    version: Optional[int] = Field(default=None, ge=1)


ADMIN_WORK = '''SELECT a.id, a.title_zh, a.title_en, a.image_url, a.color, a.media_type, a.creator, a.source, a.category, a.width, a.height,
                       CASE WHEN ''' + PUBLISHED + ''' THEN 1 ELSE 0 END AS published
                FROM collection_items i JOIN artworks a ON a.id=i.artwork_id WHERE i.collection_id=? ORDER BY i.position'''


def admin_out(conn, row) -> dict:
    works = [{**dict(w), 'published': bool(w['published'])} for w in conn.execute(ADMIN_WORK, (row['id'],))]
    return {**dict(row), 'published': bool(row['published']), 'works': works,
            'subscribers': conn.execute('SELECT COUNT(*) FROM content_subscriptions WHERE collection_id=?', (row['id'],)).fetchone()[0],
            'frames': conn.execute('SELECT COUNT(*) FROM device_channels WHERE collection_id=?', (row['id'],)).fetchone()[0]}


def clean(conn, req: CollectionRequest) -> tuple:
    data = {key: getattr(req, key).strip() for key in ('title_zh', 'title_en', 'summary_zh', 'summary_en')}
    if not data['title_zh'] or not data['title_en']:
        raise HTTPException(422, 'metadata_required')
    ids = list(dict.fromkeys(req.artwork_ids))
    for artwork_id in ids:
        if not conn.execute(f'SELECT 1 FROM artworks a WHERE a.id=? AND {PUBLISHED}', (artwork_id,)).fetchone():
            raise HTTPException(422, 'artwork_not_published')
    if req.published and not ids:
        raise HTTPException(422, 'collection_empty')
    data.update({'cadence': req.cadence, 'published': int(req.published), 'sort': req.sort})
    return data, ids


def set_items(conn, collection_id: str, ids: list) -> None:
    conn.execute('DELETE FROM collection_items WHERE collection_id=?', (collection_id,))
    conn.executemany('INSERT INTO collection_items(collection_id,position,artwork_id) VALUES(?,?,?)',
                     ((collection_id, position, artwork_id) for position, artwork_id in enumerate(ids)))


def get_row(conn, collection_id: str):
    row = conn.execute('SELECT * FROM collections WHERE id=?', (collection_id,)).fetchone()
    if not row:
        raise HTTPException(404, 'collection_not_found')
    return row


@admin.get('/collections')
def admin_collections(ctx: Ctx = Depends(platform_admin)):
    """Every collection, drafts included, with how many homes subscribed and how many frames follow it."""
    with core.db() as conn:
        return {'max_works': MAX_WORKS, 'items': [admin_out(conn, r) for r in conn.execute('SELECT * FROM collections ORDER BY sort, created_at DESC').fetchall()]}


@admin.post('/collections', status_code=201)
def create_collection(req: CollectionRequest, ctx: Ctx = Depends(platform_admin)):
    collection_id, now = 'col_' + secrets.token_hex(8), time.time()
    with core.db() as conn:
        conn.begin_immediate()
        data, ids = clean(conn, req)
        conn.execute(f'''INSERT INTO collections(id,{",".join(data)},created_by,created_at,updated_at,published_at)
                         VALUES(?,{",".join("?" * len(data))},?,?,?,?)''',
                     (collection_id, *data.values(), ctx.user_id, now, now, now if data['published'] else None))
        set_items(conn, collection_id, ids)
        platform_record(ctx, 'collection.created', collection_id, {'title': data['title_en'], 'works': len(ids), 'published': bool(data['published'])}, conn=conn)
        return admin_out(conn, get_row(conn, collection_id))


@admin.put('/collections/{collection_id}')
def update_collection(collection_id: str, req: CollectionRequest, ctx: Ctx = Depends(platform_admin)):
    """Replace a collection's texts, works and order. Frames that follow it update within a minute."""
    if req.version is None:
        raise HTTPException(422, 'version_required')
    now = time.time()
    with core.db() as conn:
        conn.begin_immediate()
        row = get_row(conn, collection_id)
        data, ids = clean(conn, req)
        changed = conn.execute(f'''UPDATE collections SET {",".join(f"{k}=?" for k in data)}, version=version+1, updated_at=?,
                                   published_at=CASE WHEN ?=1 AND published_at IS NULL THEN ? ELSE published_at END WHERE id=? AND version=?''',
                               (*data.values(), now, data['published'], now, collection_id, req.version)).rowcount
        if not changed:
            raise HTTPException(409, 'update_conflict')
        set_items(conn, collection_id, ids)
        platform_record(ctx, 'collection.updated', collection_id,
                        {'works': len(ids), 'published': [bool(row['published']), bool(data['published'])]}, conn=conn)
        return admin_out(conn, get_row(conn, collection_id))


@admin.delete('/collections/{collection_id}')
def delete_collection(collection_id: str, ctx: Ctx = Depends(platform_admin)):
    """Delete a collection. Subscriptions end; frames that followed it keep what they show."""
    with core.db() as conn:
        conn.begin_immediate()
        row = get_row(conn, collection_id)
        for table in ('device_channels', 'content_subscriptions', 'collection_items'):
            conn.execute(f'DELETE FROM {table} WHERE collection_id=?', (collection_id,))
        conn.execute('DELETE FROM collections WHERE id=?', (collection_id,))
        platform_record(ctx, 'collection.deleted', collection_id, {'title': row['title_en']}, conn=conn)
    return {'status': 'deleted'}
