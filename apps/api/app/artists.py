"""Artist / contributor portal API (/api/v1/artist).

Artists upload works outside any workspace. A work moves through
draft -> pending (submitted) -> approved | rejected, and approved works join the shared
catalog that every workspace and its frames can display.

Withdrawing is the artist's right and needs no approval. A work nobody uses leaves at once. A published work that
members rely on (it is on a frame, in a playlist or in a curated collection) leaves after a notice period
(Website admin > Settings, 30 days unless changed): until then it stays in the catalogue marked as leaving, keeps earning,
and the artist can cancel. Homes that collected an edition keep the work for good. Administrators can still take a
work down immediately (rights complaint), see platform_admin.unpublish.
"""
from __future__ import annotations

import hashlib
import secrets
import time
from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from pydantic import BaseModel, Field

from . import config
from . import db as database
from . import main as core
from .auth import (Ctx, attribute, audit, authenticated, check_csrf, check_password_strength, client_ip, create_user, limiter,
                   normalize_email, start_session)

router = APIRouter(tags=['Artist portal'])
EDITABLE = ('draft', 'rejected', 'withdrawn')
WORK_FIELDS = ('id', 'title_zh', 'title_en', 'category', 'image_url', 'color', 'creator', 'description', 'orientation',
               'width', 'height', 'media_type', 'duration_seconds', 'created_at', 'version', 'catalog_status',
               'review_note', 'submitted_at', 'reviewed_at', 'copyright_owner', 'copyright_year', 'copyright_reg',
               'allow_derivatives', 'allow_showcase', 'featured', 'allow_crop', 'focus_x', 'focus_y', 'withdraw_requested_at',
               'withdraw_at', 'edition_size', 'edition_price_cents', 'ai_use', 'ai_note', 'allow_motion')
FLAGS = ('allow_derivatives', 'allow_showcase', 'featured', 'allow_crop', 'allow_motion')
DAY = 86400


class ArtistSignup(BaseModel):
    email: str = Field(min_length=3, max_length=254)
    name: str = Field(min_length=1, max_length=80)
    password: str = Field(min_length=1, max_length=200)
    display_name: str = Field(min_length=1, max_length=80)
    country: str = Field(default='', max_length=2)
    locale: str = Field(default='', max_length=5)


class ProfileRequest(BaseModel):
    display_name: str = Field(min_length=1, max_length=80)
    bio: str = Field(default='', max_length=2000)
    website: str = Field(default='', max_length=200)


AiUse = Literal['none', 'assisted', 'generated']


class WorkPatch(BaseModel):
    version: int = Field(ge=1)
    title_zh: Optional[str] = Field(default=None, min_length=1, max_length=120)
    title_en: Optional[str] = Field(default=None, min_length=1, max_length=120)
    category: Optional[str] = None
    description: Optional[str] = Field(default=None, max_length=2000)
    # How AI was used in making the work, and (optional) a sentence about it shown with the label.
    ai_use: Optional[AiUse] = None
    ai_note: Optional[str] = Field(default=None, max_length=300)


def check_website(url: str) -> str:
    url = url.strip()
    if url and not (url.startswith('https://') or url.startswith('http://')):
        raise HTTPException(422, 'invalid_website')
    return url


def artist(ctx: Ctx = Depends(authenticated)) -> Ctx:
    with core.db() as conn:
        if not conn.execute('SELECT 1 FROM artist_profiles WHERE user_id=?', (ctx.user_id,)).fetchone():
            raise HTTPException(403, 'artist_profile_required')
    return ctx


def active_artist(ctx: Ctx = Depends(artist)) -> Ctx:
    """Suspended artists keep read access (works, stats, profile) but cannot upload or submit."""
    with core.db() as conn:
        row = conn.execute('SELECT status FROM artist_profiles WHERE user_id=?', (ctx.user_id,)).fetchone()
    if row['status'] == 'suspended':
        raise HTTPException(403, 'artist_suspended')
    return ctx


def work_out(row, sold: int = 0) -> dict:
    return {**{key: bool(row[key]) if key in FLAGS else row[key] for key in WORK_FIELDS}, 'editions_sold': sold}


def editions_sold(conn, artwork_id: str) -> int:
    return conn.execute("SELECT COUNT(*) FROM acquisitions WHERE artwork_id=? AND status='confirmed'", (artwork_id,)).fetchone()[0]


def own_work_out(conn, ctx: Ctx, artwork_id: str) -> dict:
    return work_out(own_work(conn, ctx, artwork_id), editions_sold(conn, artwork_id))


def own_work(conn, ctx: Ctx, artwork_id: str):
    row = conn.execute('SELECT * FROM artworks WHERE id=? AND artist_user_id=? AND workspace_id IS NULL', (artwork_id, ctx.user_id)).fetchone()
    if not row:
        raise HTTPException(404, 'artwork_not_found')
    return row


def log(conn, ctx: Ctx, action: str, target: str, detail: Optional[dict] = None) -> None:
    audit(conn, None, ctx.user_id, action, target, detail, ctx.ip)


def insert_profile(conn, user_id: str, display_name: str, bio: str = '', website: str = '') -> None:
    now = time.time()
    conn.execute('INSERT INTO artist_profiles(user_id,display_name,bio,website,created_at,updated_at) VALUES(?,?,?,?,?,?)',
                 (user_id, display_name.strip(), bio.strip(), check_website(website), now, now))


# ---------------------------------------------------------------- accounts

@router.post('/signup', status_code=201)
def artist_signup(req: ArtistSignup, request: Request, response: Response):
    """Create a contributor account. Works still need review before anyone else can see them."""
    check_csrf(request)
    if not config.settings.artist_signup:
        raise HTTPException(403, 'artist_signup_closed')
    limiter.hit('artist-signup:' + client_ip(request), 10, 3600)
    email = normalize_email(req.email)
    check_password_strength(req.password)
    if not req.name.strip() or not req.display_name.strip():
        raise HTTPException(422, 'name_required')
    with core.db() as conn:
        conn.begin_immediate()
        if not conn.execute('SELECT 1 FROM users LIMIT 1').fetchone():
            raise HTTPException(409, 'setup_required')  # the installer creates the first (owner) account
        user_id = create_user(conn, email, req.name, req.password, req.country, req.locale)
        attribute(conn, user_id, request)
        insert_profile(conn, user_id, req.display_name)
        audit(conn, None, user_id, 'artist.signup', email, ip=client_ip(request))
        start_session(conn, response, request, user_id, None)
    return {'status': 'created'}


@router.post('/profile', status_code=201)
def become_artist(req: ProfileRequest, ctx: Ctx = Depends(authenticated)):
    """An existing account (e.g. a frame owner) adds a contributor profile."""
    if not config.settings.artist_signup:
        raise HTTPException(403, 'artist_signup_closed')
    if not req.display_name.strip():
        raise HTTPException(422, 'name_required')
    with core.db() as conn:
        try:
            insert_profile(conn, ctx.user_id, req.display_name, req.bio, req.website)
        except database.IntegrityError:
            raise HTTPException(409, 'artist_profile_exists')
        log(conn, ctx, 'artist.profile_created', ctx.user_id)
    return {'status': 'created'}


@router.get('/profile')
def get_profile(ctx: Ctx = Depends(artist)):
    with core.db() as conn:
        return dict(conn.execute('SELECT display_name, bio, website, status, status_note, created_at, updated_at FROM artist_profiles WHERE user_id=?', (ctx.user_id,)).fetchone())


@router.put('/profile')
def update_profile(req: ProfileRequest, ctx: Ctx = Depends(artist)):
    if not req.display_name.strip():
        raise HTTPException(422, 'name_required')
    with core.db() as conn:
        conn.execute('UPDATE artist_profiles SET display_name=?,bio=?,website=?,updated_at=? WHERE user_id=?',
                     (req.display_name.strip(), req.bio.strip(), check_website(req.website), time.time(), ctx.user_id))
        # Attribution follows the profile name on every work, published or not.
        conn.execute('UPDATE artworks SET creator=? WHERE artist_user_id=? AND workspace_id IS NULL', (req.display_name.strip(), ctx.user_id))
        log(conn, ctx, 'artist.profile_updated', ctx.user_id)
    return get_profile(ctx)


# ---------------------------------------------------------------- works

@router.get('/works')
def list_works(ctx: Ctx = Depends(artist), status: Optional[Literal['draft', 'pending', 'approved', 'rejected', 'withdrawn']] = None):
    sql = 'SELECT * FROM artworks WHERE artist_user_id=? AND workspace_id IS NULL'
    params = [ctx.user_id]
    if status:
        sql += ' AND catalog_status=?'
        params.append(status)
    with core.db() as conn:
        sold = {r[0]: r[1] for r in conn.execute("""SELECT q.artwork_id, COUNT(*) FROM acquisitions q WHERE q.artist_user_id=? AND q.status='confirmed'
                                                    GROUP BY q.artwork_id""", (ctx.user_id,))}
        return [work_out(r, sold.get(r['id'], 0)) for r in conn.execute(sql + ' ORDER BY created_at DESC', params)]


@router.post('/works/upload', status_code=201)
async def upload_work(
    request: Request,
    title_zh: str = Query(min_length=1, max_length=120),
    title_en: str = Query(min_length=1, max_length=120),
    category: str = Query(),
    description: str = Query(default='', max_length=2000),
    rights_confirmed: bool = Query(default=False),
    media_type: Literal['image', 'video'] = 'image',
    ai_use: AiUse = 'none',
    ai_note: str = Query(default='', max_length=300),
    ctx: Ctx = Depends(active_artist),
):
    """Upload a work as a draft, saying how AI was used in making it (shown to reviewers, members and collectors). Confirming rights means the artist owns it or may license it for display."""
    with core.db() as conn:
        display_name = conn.execute('SELECT display_name FROM artist_profiles WHERE user_id=?', (ctx.user_id,)).fetchone()['display_name']
    core.check_metadata(title_zh, title_en, category, display_name, rights_confirmed)
    limiter.hit('artist-upload:' + ctx.user_id, 60, 3600)
    up = await core.read_upload(request, media_type)
    artwork_id = 'art_' + secrets.token_hex(16)
    try:
        with core.db() as conn:
            # allow_crop=0: an artist's work is shown whole (with a mat) until the artist allows frames to crop it.
            conn.execute('''INSERT INTO artworks(id,title_zh,title_en,category,image_url,color,creator,rights,orientation,source,width,height,
                                                 created_at,checksum,media_type,duration_seconds,description,artist_user_id,catalog_status,
                                                 allow_crop,focus_x,focus_y,allow_motion,ai_use,ai_note)
                            VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,0,?,?,0,?,?)''',
                         (artwork_id, title_zh.strip(), title_en.strip(), category, '/uploads/' + up.filename, up.color, display_name,
                          'artist_submission', 'landscape' if up.width >= up.height else 'portrait', 'artist', up.width, up.height,
                          time.time(), hashlib.sha256(up.data).hexdigest(), media_type, up.duration, description.strip(), ctx.user_id, 'draft',
                          *up.focus, ai_use, ai_note.strip()))
            log(conn, ctx, 'artist.work_uploaded', artwork_id, {'media_type': media_type, 'bytes': len(up.data), 'ai_use': ai_use})
            return own_work_out(conn, ctx, artwork_id)
    except Exception:
        (core.MEDIA_DIR / up.filename).unlink(missing_ok=True)
        raise


@router.patch('/works/{artwork_id}')
def edit_work(artwork_id: str, req: WorkPatch, ctx: Ctx = Depends(artist)):
    fields = req.model_dump(exclude_none=True)
    version = fields.pop('version')
    if fields.get('category') is not None and not core.valid_category(fields['category']):
        raise HTTPException(422, 'invalid_category')
    for key in ('title_zh', 'title_en', 'description', 'ai_note'):
        if key in fields:
            fields[key] = fields[key].strip()
            if key in ('title_zh', 'title_en') and not fields[key]:
                raise HTTPException(422, 'metadata_required')
    with core.db() as conn:
        row = own_work(conn, ctx, artwork_id)
        if row['catalog_status'] not in EDITABLE:
            raise HTTPException(409, 'work_locked')  # withdraw first: reviewed metadata must not change silently
        if fields:
            assignments = ''.join(f'{key}=?,' for key in fields)
            if not conn.execute(f'UPDATE artworks SET {assignments}version=version+1 WHERE id=? AND version=?', (*fields.values(), artwork_id, version)).rowcount:
                raise HTTPException(409, 'update_conflict')
            log(conn, ctx, 'artist.work_edited', artwork_id, {'fields': sorted(fields)})
        return own_work_out(conn, ctx, artwork_id)


def transition(artwork_id: str, ctx: Ctx, allowed: tuple, target: str, action: str) -> dict:
    with core.db() as conn:
        row = own_work(conn, ctx, artwork_id)
        if row['catalog_status'] not in allowed:
            raise HTTPException(409, 'invalid_status')
        extra = ', submitted_at=?, withdraw_requested_at=NULL, withdraw_at=NULL' if target == 'pending' else ''
        params = (target, time.time()) if target == 'pending' else (target,)
        conn.execute(f'UPDATE artworks SET catalog_status=?{extra}, version=version+1 WHERE id=?', (*params, artwork_id))
        log(conn, ctx, action, artwork_id, {'from': row['catalog_status']})
        return own_work_out(conn, ctx, artwork_id)


@router.post('/works/{artwork_id}/submit')
def submit_work(artwork_id: str, ctx: Ctx = Depends(active_artist)):
    """Send a draft (or a revised rejected/withdrawn work) to the platform review queue. Needs the signed artist agreement."""
    from . import agreements
    with core.db() as conn:
        agreements.require_signed(conn, ctx.user_id)
        if own_work(conn, ctx, artwork_id)['ai_use'] == 'generated' and config.settings.ai_generated_policy == 'refused':
            raise HTTPException(422, 'ai_generated_refused')
    limiter.hit('artist-submit:' + ctx.user_id, 100, 86400)
    return transition(artwork_id, ctx, EDITABLE, 'pending', 'artist.work_submitted')


def relied_on(conn, artwork_id: str) -> bool:
    """Do members rely on this published work right now? Then it leaves after the notice period, not at once."""
    return bool(conn.execute('SELECT 1 FROM playlist_items WHERE artwork_id=? LIMIT 1', (artwork_id,)).fetchone()
                or conn.execute('SELECT 1 FROM collection_items WHERE artwork_id=? LIMIT 1', (artwork_id,)).fetchone()
                or conn.execute('SELECT 1 FROM devices WHERE current_artwork_id=? AND is_bound=1 LIMIT 1', (artwork_id,)).fetchone()
                or conn.execute("SELECT 1 FROM acquisitions WHERE artwork_id=? AND status IN ('pending','confirmed') LIMIT 1", (artwork_id,)).fetchone())


def leave_catalogue(conn, artwork_id: str, now: float) -> None:
    """The work is withdrawn. It leaves members' playlists (collections skip works that are not published); homes that
    collected it keep it everywhere."""
    conn.execute("UPDATE artworks SET catalog_status='withdrawn', withdraw_at=NULL, featured=0, version=version+1 WHERE id=?", (artwork_id,))
    conn.execute("""DELETE FROM playlist_items WHERE artwork_id=? AND playlist_id IN (
                        SELECT p.id FROM saved_playlists p WHERE p.workspace_id NOT IN (
                            SELECT q.workspace_id FROM acquisitions q WHERE q.artwork_id=? AND q.status='confirmed'))""", (artwork_id, artwork_id))
    conn.execute("""UPDATE acquisitions SET status='rejected', decided_at=?, admin_note='work withdrawn by the artist'
                    WHERE artwork_id=? AND status='pending'""", (now, artwork_id))


def finish_withdrawals(now: Optional[float] = None) -> int:
    """Called by the delivery loop: works whose notice period is over leave the catalogue."""
    now = time.time() if now is None else now
    with core.db() as conn:
        due = [r['id'] for r in conn.execute("SELECT id FROM artworks WHERE catalog_status='approved' AND withdraw_at IS NOT NULL AND withdraw_at<=?", (now,))]
        for artwork_id in due:
            leave_catalogue(conn, artwork_id, now)
            audit(conn, None, None, 'artist.work_withdrawn', artwork_id, {'from': 'approved', 'notice': 'ended'})
    return len(due)


@router.post('/works/{artwork_id}/withdraw')
def withdraw_work(artwork_id: str, ctx: Ctx = Depends(artist)):
    """Withdraw a work. No approval needed. At once when nobody relies on it; otherwise it leaves after the notice period
    (`withdraw_at` in the answer) and can be kept with `/withdraw/cancel` until then."""
    now, notice = time.time(), config.settings.withdrawal_notice_days
    with core.db() as conn:
        conn.begin_immediate()
        row = own_work(conn, ctx, artwork_id)
        if row['catalog_status'] not in ('pending', 'approved'):
            raise HTTPException(409, 'invalid_status')
        if row['withdraw_at']:
            raise HTTPException(409, 'withdrawal_pending')
        if row['catalog_status'] == 'approved' and notice > 0 and relied_on(conn, artwork_id):
            conn.execute('UPDATE artworks SET withdraw_requested_at=?, withdraw_at=?, version=version+1 WHERE id=?', (now, now + notice * DAY, artwork_id))
            log(conn, ctx, 'artist.withdrawal_requested', artwork_id, {'notice_days': notice, 'leaves_at': now + notice * DAY})
        else:
            conn.execute('UPDATE artworks SET withdraw_requested_at=? WHERE id=?', (now, artwork_id))
            leave_catalogue(conn, artwork_id, now)
            log(conn, ctx, 'artist.work_withdrawn', artwork_id, {'from': row['catalog_status']})
        return own_work_out(conn, ctx, artwork_id)


@router.post('/works/{artwork_id}/withdraw/cancel')
def keep_work(artwork_id: str, ctx: Ctx = Depends(artist)):
    """Change of mind during the notice period: the work stays published."""
    with core.db() as conn:
        conn.begin_immediate()
        row = own_work(conn, ctx, artwork_id)
        if row['catalog_status'] != 'approved' or not row['withdraw_at']:
            raise HTTPException(409, 'invalid_status')
        conn.execute('UPDATE artworks SET withdraw_requested_at=NULL, withdraw_at=NULL, version=version+1 WHERE id=?', (artwork_id,))
        log(conn, ctx, 'artist.withdrawal_cancelled', artwork_id)
        return own_work_out(conn, ctx, artwork_id)


class EditionRequest(BaseModel):
    size: int = Field(ge=0, le=10000)
    price_cents: int = Field(ge=0, le=100_000_000)


@router.put('/works/{artwork_id}/edition')
def set_edition(artwork_id: str, req: EditionRequest, ctx: Ctx = Depends(active_artist)):
    """Offer a work as a limited edition members can collect, or stop offering it (size 0).

    Collectors were promised a number out of a total: once an edition is sold the size can go down to what was sold
    (which closes the edition) but never up. The price can change; requests already sent keep theirs."""
    from . import agreements
    with core.db() as conn:
        conn.begin_immediate()
        agreements.require_signed(conn, ctx.user_id)
        row = own_work(conn, ctx, artwork_id)
        if row['media_type'] != 'image':
            raise HTTPException(422, 'edition_images_only')
        if req.size and row['ai_use'] == 'generated' and config.settings.ai_generated_policy != 'allowed':
            raise HTTPException(422, 'ai_generated_no_edition')
        sold = editions_sold(conn, artwork_id)
        if req.size and req.price_cents < 100:
            raise HTTPException(422, 'edition_price_required')
        if sold and (req.size > row['edition_size'] or req.size < sold):
            raise HTTPException(409, 'edition_size_locked')
        conn.execute('UPDATE artworks SET edition_size=?, edition_price_cents=?, version=version+1 WHERE id=?',
                     (req.size, req.price_cents if req.size else 0, artwork_id))
        log(conn, ctx, 'artist.edition_updated', artwork_id, {'size': req.size, 'price_cents': req.price_cents})
        return own_work_out(conn, ctx, artwork_id)


def in_use(conn, artwork_id: str) -> bool:
    return bool(conn.execute('SELECT 1 FROM playlist_items WHERE artwork_id=? LIMIT 1', (artwork_id,)).fetchone()
                or conn.execute('SELECT 1 FROM collection_items WHERE artwork_id=? LIMIT 1', (artwork_id,)).fetchone()
                or conn.execute('SELECT 1 FROM playback_events WHERE artwork_id=? LIMIT 1', (artwork_id,)).fetchone()
                or conn.execute('SELECT 1 FROM devices WHERE current_artwork_id=? LIMIT 1', (artwork_id,)).fetchone()
                or conn.execute('SELECT 1 FROM acquisitions WHERE artwork_id=? LIMIT 1', (artwork_id,)).fetchone()
                # Artwork ids are random 128-bit tokens, so a substring match on the payload is exact enough.
                or conn.execute('SELECT 1 FROM commands WHERE payload LIKE ? LIMIT 1', (f'%{artwork_id}%',)).fetchone())


@router.delete('/works/{artwork_id}')
def delete_work(artwork_id: str, ctx: Ctx = Depends(artist)):
    """Delete a work that was never shown anywhere. Works with history can only be withdrawn."""
    with core.db() as conn:
        row = own_work(conn, ctx, artwork_id)
        if row['catalog_status'] in ('approved', 'pending'):
            raise HTTPException(409, 'withdraw_first')
        if in_use(conn, artwork_id):
            raise HTTPException(409, 'artwork_in_use')
        conn.execute('DELETE FROM artwork_favorites WHERE artwork_id=?', (artwork_id,))
        conn.execute('DELETE FROM artworks WHERE id=?', (artwork_id,))
        log(conn, ctx, 'artist.work_deleted', artwork_id)
    name = row['image_url'].rsplit('/', 1)[-1]
    (core.MEDIA_DIR / name).unlink(missing_ok=True)
    return {'status': 'deleted'}


@router.get('/stats')
def stats(ctx: Ctx = Depends(artist)):
    """Where an artist's published works are being shown (aggregate counts only, no owner details)."""
    since = time.time() - 30 * 86400
    with core.db() as conn:
        by_status = {r[0]: r[1] for r in conn.execute('SELECT catalog_status, COUNT(*) FROM artworks WHERE artist_user_id=? AND workspace_id IS NULL GROUP BY catalog_status', (ctx.user_id,))}
        showing = conn.execute('''SELECT COUNT(*) FROM devices d JOIN artworks a ON a.id=d.current_artwork_id
                                  WHERE a.artist_user_id=? AND d.is_bound=1''', (ctx.user_id,)).fetchone()[0]
        plays = conn.execute('''SELECT COUNT(CASE WHEN e.continues=0 THEN 1 END), COALESCE(SUM(e.duration_seconds),0)
                                FROM playback_events e JOIN artworks a ON a.id=e.artwork_id
                                WHERE a.artist_user_id=? AND COALESCE(e.played_at, e.received_at)>?''', (ctx.user_id, since)).fetchone()
        playlists = conn.execute('''SELECT COUNT(DISTINCT i.playlist_id) FROM playlist_items i JOIN artworks a ON a.id=i.artwork_id
                                    WHERE a.artist_user_id=?''', (ctx.user_id,)).fetchone()[0]
        favorites = conn.execute('''SELECT COUNT(*) FROM artwork_favorites f JOIN artworks a ON a.id=f.artwork_id
                                    WHERE a.artist_user_id=?''', (ctx.user_id,)).fetchone()[0]
    return {'works': by_status, 'frames_showing_now': showing, 'plays_30d': plays[0], 'display_seconds_30d': int(plays[1]),
            'in_playlists': playlists, 'favorites': favorites}
