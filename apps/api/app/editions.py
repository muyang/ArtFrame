"""Collecting: a home buys one of a limited edition of a work.

An artist offers a published work as an edition of N at a price (artists.set_edition). A member asks to collect it; as
with membership renewals nothing is charged online: the request reserves one of the edition, the member pays offline as
the payment note says, and an administrator confirms the payment. The home then owns edition number k of N:

- the work is its own for good: it plays on the home's frames without membership and stays after the artist withdraws it;
- the home's members can open the original file on the website (everyone else only ever sees a preview);
- a certificate names the work, the artist, the edition number, the file's SHA-256 and the home.

What a collector gets is a lasting licence to display, not the copyright (see the artist agreement). The artist's share
of the price (Website admin > Settings, 70 % unless changed) is fixed when the request is made and joins the artist's
monthly statement once the payment is confirmed.

- `router` (mounted at /api/v1): the home's collection and requests.
- `admin` (mounted at /api/v1/admin, staff role 'admin', console origin only): the queue of requests.
"""
from __future__ import annotations

import secrets
import time
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from . import auth, config, membership
from . import main as core
from .auth import Ctx, limiter, platform_admin, platform_record, viewer

router = APIRouter(tags=['Collecting'])
admin = APIRouter(tags=['Admin portal'])

MEMBER_FIELDS = ('id', 'number', 'artwork_id', 'title_zh', 'title_en', 'creator', 'price_cents', 'edition_no', 'edition_size', 'status',
                 'note', 'admin_note', 'created_at', 'decided_at')
WORK_SQL = '''SELECT q.*, a.image_url, a.color, a.media_type, a.width, a.height, a.checksum, a.catalog_status, a.ai_use
              FROM acquisitions q JOIN artworks a ON a.id=q.artwork_id'''


def out(row, staff: bool = False) -> dict:
    data = dict(row) if staff else {key: row[key] for key in MEMBER_FIELDS}
    owned = row['status'] == 'confirmed'
    shared = core.PREVIEW_URL.fullmatch(row['image_url'])
    # The original belongs to collectors (and, in the console, to staff); a request still shows the preview.
    data['image_url'] = row['image_url'] if owned or staff or not shared else f'/previews/{shared.group(1)}.jpg' if shared.group(2) == 'jpg' else ''
    data.update({'color': row['color'], 'media_type': row['media_type'], 'width': row['width'], 'height': row['height'],
                 'withdrawn': row['catalog_status'] != 'approved'})
    if not staff:
        data.pop('checksum', None)
    return data


def request_number(conn, now: float) -> str:
    day = time.strftime('%y%m%d', time.localtime(now))
    while True:
        number = f'E{day}-{secrets.randbelow(10000):04d}'
        if not conn.execute('SELECT 1 FROM acquisitions WHERE number=?', (number,)).fetchone():
            return number


# ---------------------------------------------------------------- member API

class CollectRequest(BaseModel):
    artwork_id: str = Field(min_length=1, max_length=64)
    note: str = Field(default='', max_length=500)


@router.get('/editions')
def my_collection(ctx: Ctx = Depends(viewer)):
    """The home's collection: the editions it owns, and its requests with how to pay."""
    with core.db() as conn:
        rows = conn.execute(WORK_SQL + ' WHERE q.workspace_id=? ORDER BY q.created_at DESC LIMIT 200', (ctx.workspace_id,)).fetchall()
    return {'currency': 'CNY', 'payment_note': membership.payment_note(), 'can_collect': ctx.at_least('admin'), 'items': [out(r) for r in rows]}


@router.post('/editions', status_code=201)
def collect(req: CollectRequest, ctx: Ctx = Depends(auth.admin)):
    """Ask to collect a work at today's price. One of the edition is held for the home until the request is decided."""
    limiter.hit('collect:' + ctx.workspace_id, 20, 3600)
    now = time.time()
    with core.db() as conn:
        conn.begin_immediate()
        work = conn.execute(f"SELECT * FROM artworks WHERE id=? AND {core.CATALOG_SQL} AND catalog_status='approved'", (req.artwork_id,)).fetchone()
        if not work or not work['edition_size']:
            raise HTTPException(404, 'edition_not_found')
        if work['withdraw_at']:
            raise HTTPException(409, 'work_leaving')
        if work['artist_user_id'] == ctx.user_id:
            raise HTTPException(409, 'own_work')
        if conn.execute("SELECT 1 FROM acquisitions WHERE artwork_id=? AND workspace_id=? AND status IN ('pending','confirmed')",
                        (work['id'], ctx.workspace_id)).fetchone():
            raise HTTPException(409, 'already_collected')
        taken = conn.execute("SELECT COUNT(*) FROM acquisitions WHERE artwork_id=? AND status IN ('pending','confirmed')", (work['id'],)).fetchone()[0]
        if taken >= work['edition_size']:
            raise HTTPException(409, 'edition_sold_out')
        request_id, number = 'acq_' + secrets.token_hex(10), request_number(conn, now)
        price = work['edition_price_cents']
        conn.execute('''INSERT INTO acquisitions(id,number,artwork_id,workspace_id,user_id,artist_user_id,title_zh,title_en,creator,price_cents,
                                                 artist_share_cents,edition_size,note,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)''',
                     (request_id, number, work['id'], ctx.workspace_id, ctx.user_id, work['artist_user_id'], work['title_zh'], work['title_en'],
                      work['creator'], price, price * config.settings.edition_share // 100 if work['artist_user_id'] else 0,
                      work['edition_size'], req.note.strip(), now))
        auth.record(ctx, 'edition.requested', number, {'artwork': work['id'], 'price_cents': price}, conn=conn)
        return out(conn.execute(WORK_SQL + ' WHERE q.id=?', (request_id,)).fetchone())


@router.post('/editions/{request_id}/cancel')
def cancel(request_id: str, ctx: Ctx = Depends(auth.admin)):
    """Withdraw a request that has not been confirmed yet; the edition it held is free again."""
    with core.db() as conn:
        conn.begin_immediate()
        row = conn.execute('SELECT * FROM acquisitions WHERE id=? AND workspace_id=?', (request_id, ctx.workspace_id)).fetchone()
        if not row:
            raise HTTPException(404, 'edition_not_found')
        if row['status'] != 'pending':
            raise HTTPException(409, 'request_locked')
        conn.execute("UPDATE acquisitions SET status='cancelled', decided_at=? WHERE id=?", (time.time(), request_id))
        auth.record(ctx, 'edition.cancelled', row['number'], conn=conn)
        return out(conn.execute(WORK_SQL + ' WHERE q.id=?', (request_id,)).fetchone())


@router.get('/editions/{request_id}/certificate')
def certificate(request_id: str, ctx: Ctx = Depends(viewer)):
    """The collector's record: which edition of which work this home owns, and the fingerprint of the original file."""
    with core.db() as conn:
        row = conn.execute(WORK_SQL + " WHERE q.id=? AND q.workspace_id=? AND q.status='confirmed'", (request_id, ctx.workspace_id)).fetchone()
        if not row:
            raise HTTPException(404, 'edition_not_found')
        home = conn.execute('SELECT name FROM workspaces WHERE id=?', (ctx.workspace_id,)).fetchone()['name']
    return {'certificate_no': row['number'], 'work_id': row['artwork_id'], 'title_zh': row['title_zh'], 'title_en': row['title_en'],
            'artist': row['creator'], 'edition_no': row['edition_no'], 'edition_size': row['edition_size'], 'collector': home,
            'acquired_at': row['decided_at'], 'width': row['width'], 'height': row['height'], 'sha256': row['checksum'],
            'image_url': row['image_url'], 'ai_use': row['ai_use'], 'issued_at': time.time(), 'issuer': 'Miowl ArtFrame'}


# ---------------------------------------------------------------- console: requests

StatusFilter = Literal['pending', 'confirmed', 'rejected', 'cancelled', 'all']
ADMIN_SQL = '''SELECT q.*, a.image_url, a.color, a.media_type, a.width, a.height, a.checksum, a.catalog_status,
                      w.name AS home, u.email AS requester_email, u.name AS requester_name
               FROM acquisitions q JOIN artworks a ON a.id=q.artwork_id JOIN workspaces w ON w.id=q.workspace_id
               LEFT JOIN users u ON u.id=q.user_id'''


@admin.get('/editions')
def requests(ctx: Ctx = Depends(platform_admin), status: StatusFilter = 'pending', q: str = ''):
    """Requests to collect; pending ones oldest first (a queue), the rest newest first."""
    where, params = [], []
    if status != 'all':
        where.append('q.status=?')
        params.append(status)
    if q.strip():
        like = f'%{q.strip().lower()}%'
        where.append('(LOWER(q.number) LIKE ? OR LOWER(w.name) LIKE ? OR LOWER(u.email) LIKE ? OR LOWER(q.title_en) LIKE ? OR LOWER(q.title_zh) LIKE ?)')
        params += [like] * 5
    clause = ' WHERE ' + ' AND '.join(where) if where else ''
    order = 'q.created_at' if status == 'pending' else 'q.created_at DESC'
    with core.db() as conn:
        rows = conn.execute(f'{ADMIN_SQL}{clause} ORDER BY {order} LIMIT 500', params).fetchall()
        counts = {r['status']: r['n'] for r in conn.execute('SELECT status, COUNT(*) AS n FROM acquisitions GROUP BY status')}
        totals = conn.execute("SELECT COALESCE(SUM(price_cents),0), COALESCE(SUM(artist_share_cents),0) FROM acquisitions WHERE status='confirmed'").fetchone()
    return {'currency': 'CNY', 'share_percent': config.settings.edition_share,
            'counts': {s: counts.get(s, 0) for s in ('pending', 'confirmed', 'rejected', 'cancelled')},
            'confirmed_cents': int(totals[0]), 'artist_share_cents': int(totals[1]), 'items': [out(r, staff=True) for r in rows]}


class Confirmation(BaseModel):
    payment_reference: str = Field(min_length=1, max_length=120)
    admin_note: str = Field(default='', max_length=500)


class Rejection(BaseModel):
    admin_note: str = Field(min_length=1, max_length=500)


def pending(conn, request_id: str):
    row = conn.execute('SELECT * FROM acquisitions WHERE id=?', (request_id,)).fetchone()
    if not row:
        raise HTTPException(404, 'edition_not_found')
    if row['status'] != 'pending':
        raise HTTPException(409, 'request_locked')
    return row


@admin.post('/editions/{request_id}/confirm')
def confirm(request_id: str, req: Confirmation, ctx: Ctx = Depends(platform_admin)):
    """The payment arrived: the home owns the next number of the edition."""
    reference = req.payment_reference.strip()
    if not reference:
        raise HTTPException(422, 'reference_required')
    now = time.time()
    with core.db() as conn:
        conn.begin_immediate()
        row = pending(conn, request_id)
        number = conn.execute('SELECT COALESCE(MAX(edition_no),0)+1 FROM acquisitions WHERE artwork_id=?', (row['artwork_id'],)).fetchone()[0]
        if number > row['edition_size']:
            raise HTTPException(409, 'edition_sold_out')
        conn.execute("""UPDATE acquisitions SET status='confirmed', edition_no=?, decided_at=?, decided_by=?, payment_reference=?, admin_note=?
                        WHERE id=?""", (number, now, ctx.user_id, reference, req.admin_note.strip(), request_id))
        platform_record(ctx, 'edition.confirmed', row['number'], {'workspace': row['workspace_id'], 'artwork': row['artwork_id'], 'edition_no': number,
                                                                    'price_cents': row['price_cents']}, conn=conn)
        return out(conn.execute(ADMIN_SQL + ' WHERE q.id=?', (request_id,)).fetchone(), staff=True)


@admin.post('/editions/{request_id}/reject')
def reject(request_id: str, req: Rejection, ctx: Ctx = Depends(platform_admin)):
    """Close a request without a sale (no payment, duplicate, ...). The member sees the note; the edition is free again."""
    note = req.admin_note.strip()
    if not note:
        raise HTTPException(422, 'review_note_required')
    with core.db() as conn:
        conn.begin_immediate()
        row = pending(conn, request_id)
        conn.execute("UPDATE acquisitions SET status='rejected', decided_at=?, decided_by=?, admin_note=? WHERE id=?",
                     (time.time(), ctx.user_id, note, request_id))
        platform_record(ctx, 'edition.rejected', row['number'], {'workspace': row['workspace_id'], 'note': note}, conn=conn)
        return out(conn.execute(ADMIN_SQL + ' WHERE q.id=?', (request_id,)).fetchone(), staff=True)
