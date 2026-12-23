"""Platform administration API (/api/v1/admin) for day-to-day website administrators.

Staff role 'admin' (see auth.staff). Covers the dashboard, the artist review queue and art management,
accounts (create, one-time password links, sign-out, disable/enable, staff roles), artists (suspend/restore),
workspaces (size and health), and the platform audit log (with CSV export). Site settings, announcements and
the feedback inbox live in site.py. Administrators never see or change a workspace's frames, playlists or
private media here.
"""
from __future__ import annotations

import csv
import hashlib
import io
import json
import secrets
import time
from pathlib import Path
from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel, Field

from . import auth, config
from . import main as core
from .auth import STAFF_ROLES, Ctx, StaffRole, platform_admin, platform_record, staff_roles

router = APIRouter(tags=['Admin portal'])
ReviewStatus = Literal['pending', 'approved', 'rejected', 'withdrawn', 'draft', 'all']


class Decision(BaseModel):
    decision: Literal['approve', 'reject']
    note: str = Field(default='', max_length=1000)


class Note(BaseModel):
    note: str = Field(min_length=1, max_length=1000)


class StaffRolesRequest(BaseModel):
    roles: list[StaffRole] = Field(max_length=len(STAFF_ROLES))


TREND_DAYS = 14


def daily(conn, sql: str, since: float, *params) -> dict:
    """Count timestamps per local calendar day (works the same on SQLite and PostgreSQL)."""
    counts: dict = {}
    for (stamp,) in conn.execute(sql, (since, *params)):
        day = time.strftime('%Y-%m-%d', time.localtime(stamp))
        counts[day] = counts.get(day, 0) + 1
    return counts


@router.get('/overview')
def overview(ctx: Ctx = Depends(platform_admin)):
    """Headline numbers, today's to-do counts and 14-day trends for the website administrator."""
    now = time.time()
    since = now - 7 * 86400
    start = time.mktime(time.localtime(now - (TREND_DAYS - 1) * 86400)[:3] + (0, 0, 0, 0, 0, -1))
    from .artist_insights import close_all
    with core.db() as conn:
        def count(sql, *params):
            return conn.execute(sql, params).fetchone()[0]
        close_all(conn, now, config.settings.royalty_rate)
        signups = daily(conn, 'SELECT created_at FROM users WHERE created_at>=?', start)
        plays = daily(conn, 'SELECT COALESCE(played_at, received_at) FROM playback_events WHERE continues=0 AND COALESCE(played_at, received_at)>=?', start)
        submissions = daily(conn, 'SELECT submitted_at FROM artworks WHERE submitted_at>=?', start)
        pairings = daily(conn, "SELECT created_at FROM audit_log WHERE action IN ('device.paired','device.browser_created') AND created_at>=?", start)
        bound = conn.execute('SELECT id, last_seen FROM devices WHERE is_bound=1').fetchall()
        days = [time.strftime('%Y-%m-%d', time.localtime(start + i * 86400 + 3600)) for i in range(TREND_DAYS)]
        return {
            'users': count('SELECT COUNT(*) FROM users'),
            'disabled_users': count('SELECT COUNT(*) FROM users WHERE disabled=1'),
            'new_users_7d': count('SELECT COUNT(*) FROM users WHERE created_at>?', since),
            'workspaces': count('SELECT COUNT(*) FROM workspaces'),
            'artists': count('SELECT COUNT(*) FROM artist_profiles'),
            'suspended_artists': count("SELECT COUNT(*) FROM artist_profiles WHERE status='suspended'"),
            'frames': len(bound),
            'frames_online': sum(1 for d in bound if core.device_online(d, now)),
            'pending_reviews': count("SELECT COUNT(*) FROM artworks WHERE catalog_status='pending'"),
            'catalog_works': count(f"SELECT COUNT(*) FROM artworks WHERE rights<>'sandbox_commerce' AND {core.CATALOG_SQL}"),
            'open_feedback': count("SELECT COUNT(*) FROM feedback WHERE status='open'"),
            'live_announcements': count('''SELECT COUNT(*) FROM announcements WHERE published=1 AND (starts_at IS NULL OR starts_at<=?)
                                           AND (ends_at IS NULL OR ends_at>?)''', now, now),
            'failed_logins_24h': count("SELECT COUNT(*) FROM audit_log WHERE action='auth.login_failed' AND created_at>?", now - 86400),
            'plays_7d': count('SELECT COUNT(*) FROM playback_events WHERE continues=0 AND COALESCE(played_at, received_at)>?', since),
            'unpaid_royalties': count("SELECT COUNT(*) FROM royalty_statements WHERE status='closed'"),
            'new_orders': count("SELECT COUNT(*) FROM store_orders WHERE status='new'"),
            'open_orders': count("SELECT COUNT(*) FROM store_orders WHERE status IN ('new','confirmed','shipped')"),
            'members': count('SELECT COUNT(*) FROM workspaces WHERE member_until>?', now),
            'members_expiring': count('SELECT COUNT(*) FROM workspaces WHERE member_until>? AND member_until<=?', now, now + 30 * 86400),
            'pending_renewals': count("SELECT COUNT(*) FROM member_renewals WHERE status='pending'"),
            'space_inquiries_new': count("SELECT COUNT(*) FROM space_inquiries WHERE status='new'"),
            'north_america_interests': count('SELECT COUNT(*) FROM membership_price_tests'),
            'ai_studio_active': count('''SELECT COUNT(DISTINCT s.user_id) FROM ai_subscriptions s
                                          JOIN artist_profiles p ON p.user_id=s.user_id AND p.status='active'
                                          JOIN users u ON u.id=s.user_id AND u.disabled=0
                                          WHERE s.status='active' AND s.period_start<=? AND s.period_end>?''', now, now),
            'pending_editions': count("SELECT COUNT(*) FROM acquisitions WHERE status='pending'"),
            'editions_sold': count("SELECT COUNT(*) FROM acquisitions WHERE status='confirmed'"),
            'works_leaving': count("SELECT COUNT(*) FROM artworks WHERE catalog_status='approved' AND withdraw_at IS NOT NULL"),
            'collections': count('SELECT COUNT(*) FROM collections WHERE published=1'),
            'subscriptions': count('SELECT COUNT(*) FROM content_subscriptions'),
            'unsigned_artists': count('''SELECT COUNT(*) FROM artist_profiles p WHERE NOT EXISTS(
                                         SELECT 1 FROM artist_signatures s WHERE s.user_id=p.user_id
                                         AND s.version=(SELECT MAX(version) FROM agreement_versions))'''),
            'live_campaigns': count("SELECT COUNT(*) FROM campaigns WHERE status='live'"),
            'trends': [{'day': d, 'signups': signups.get(d, 0), 'plays': plays.get(d, 0), 'submissions': submissions.get(d, 0),
                        'pairings': pairings.get(d, 0)} for d in days],
        }


# ---------------------------------------------------------------- review queue & catalog

def review_row(row) -> dict:
    data = {k: row[k] for k in row.keys()}
    data.pop('workspace_id', None)
    return data


REVIEW_SQL = '''SELECT a.id, a.title_zh, a.title_en, a.category, a.image_url, a.color, a.creator, a.description, a.media_type,
                       a.width, a.height, a.duration_seconds, a.created_at, a.submitted_at, a.reviewed_at, a.catalog_status,
                       a.review_note, a.version, a.ai_use, a.ai_note, a.artist_user_id, p.display_name AS artist_name, u.email AS artist_email,
                       r.email AS reviewed_by_email
                FROM artworks a JOIN artist_profiles p ON p.user_id=a.artist_user_id JOIN users u ON u.id=a.artist_user_id
                LEFT JOIN users r ON r.id=a.reviewed_by
                WHERE a.workspace_id IS NULL'''


@router.get('/reviews')
def reviews(ctx: Ctx = Depends(platform_admin), status: ReviewStatus = 'pending', limit: int = 100):
    """Artist works by review status. Pending works come oldest first (a queue); others newest first."""
    limit = max(1, min(limit, 500))
    sql, params = REVIEW_SQL, []
    if status != 'all':
        sql += ' AND a.catalog_status=?'
        params.append(status)
    order = ' ORDER BY a.submitted_at ASC' if status == 'pending' else ' ORDER BY COALESCE(a.reviewed_at, a.submitted_at, a.created_at) DESC'
    with core.db() as conn:
        return [review_row(r) for r in conn.execute(sql + order + ' LIMIT ?', (*params, limit))]


def get_review(conn, artwork_id: str):
    row = conn.execute(REVIEW_SQL + ' AND a.id=?', (artwork_id,)).fetchone()
    if not row:
        raise HTTPException(404, 'artwork_not_found')
    return row


@router.post('/reviews/{artwork_id}/decision')
def decide(artwork_id: str, req: Decision, ctx: Ctx = Depends(platform_admin)):
    """Approve (publish to the shared catalog) or reject (back to the artist, with a note)."""
    note = req.note.strip()
    if req.decision == 'reject' and not note:
        raise HTTPException(422, 'review_note_required')
    status = 'approved' if req.decision == 'approve' else 'rejected'
    with core.db() as conn:
        get_review(conn, artwork_id)
        changed = conn.execute('''UPDATE artworks SET catalog_status=?, review_note=?, reviewed_by=?, reviewed_at=?, version=version+1
                                  WHERE id=? AND catalog_status='pending' ''', (status, note, ctx.user_id, time.time(), artwork_id)).rowcount
        if not changed:
            raise HTTPException(409, 'invalid_status')
        platform_record(ctx, f'catalog.{status}', artwork_id, {'note': note} if note else None, conn=conn)
        return review_row(get_review(conn, artwork_id))


@router.post('/catalog/{artwork_id}/unpublish')
def unpublish(artwork_id: str, req: Note, ctx: Ctx = Depends(platform_admin)):
    """Take an approved work out of the catalog (e.g. a rights complaint). The artist sees the note."""
    with core.db() as conn:
        get_review(conn, artwork_id)
        changed = conn.execute('''UPDATE artworks SET catalog_status='rejected', review_note=?, reviewed_by=?, reviewed_at=?, withdraw_at=NULL, version=version+1
                                  WHERE id=? AND catalog_status='approved' ''', (req.note.strip(), ctx.user_id, time.time(), artwork_id)).rowcount
        if not changed:
            raise HTTPException(409, 'invalid_status')
        platform_record(ctx, 'catalog.unpublished', artwork_id, {'note': req.note.strip()}, conn=conn)
        return review_row(get_review(conn, artwork_id))


# ---------------------------------------------------------------- art management (all shared works, batch actions)
#
# Shared works come from three sources and never belong to a workspace:
#   platform - uploaded here by website administrators (published or kept as drafts);
#   artist   - uploaded by registered artists, published only after review;
#   demo     - the built-in sample works (can be hidden, not deleted).
# "published" means the work is in the catalog every workspace and frame can use.

CatalogSource = Literal['all', 'platform', 'artist', 'demo']
CatalogState = Literal['all', 'published', 'hidden', 'featured', 'pending', 'draft', 'rejected', 'withdrawn']
BATCH_MAX = 200

CATALOG_BASE = """FROM artworks a LEFT JOIN artist_profiles p ON p.user_id=a.artist_user_id
                  WHERE a.workspace_id IS NULL AND a.rights<>'sandbox_commerce'"""
CATALOG_COLUMNS = """a.id, a.title_zh, a.title_en, a.category, a.image_url, a.color, a.creator, a.description, a.media_type, a.width, a.height,
                     a.duration_seconds, a.created_at, a.submitted_at, a.reviewed_at, a.catalog_status, a.review_note, a.version, a.source, a.featured,
                     a.withdraw_at, a.edition_size, a.edition_price_cents, a.ai_use,
                     p.display_name AS artist_name,
                     (SELECT COUNT(*) FROM devices d WHERE d.current_artwork_id=a.id) AS frames_showing,
                     (SELECT COUNT(DISTINCT i.playlist_id) FROM playlist_items i WHERE i.artwork_id=a.id) AS playlists"""
PUBLISHED_SQL = "((a.source='demo' AND a.catalog_status<>'withdrawn') OR a.catalog_status='approved')"


def preview_dir() -> Path:
    """Downscaled public copies of homepage works (see site.showcase_media)."""
    return core.MEDIA_DIR / 'previews'


def catalog_item(row) -> dict:
    data = dict(row)
    data['published'] = (data['source'] == 'demo' and data['catalog_status'] != 'withdrawn') or data['catalog_status'] == 'approved'
    data['featured'] = bool(data['featured'])
    if data['source'] == 'demo' and data['catalog_status'] == '':
        data['catalog_status'] = 'approved'
    return data


def get_catalog_work(conn, artwork_id: str):
    row = conn.execute(f'SELECT {CATALOG_COLUMNS} {CATALOG_BASE} AND a.id=?', (artwork_id,)).fetchone()
    if not row:
        raise HTTPException(404, 'artwork_not_found')
    return row


@router.get('/catalog')
def catalog(ctx: Ctx = Depends(platform_admin), source: CatalogSource = 'all', state: CatalogState = 'all',
            category: str = '', q: str = '', limit: int = 60, offset: int = 0):
    """Every shared work, filterable, newest first. Includes usage so admins see what hiding a work affects."""
    limit, offset = max(1, min(limit, 500)), max(0, offset)
    where, params = '', []
    if source != 'all':
        where += ' AND a.source=?'
        params.append(source)
    if state == 'published':
        where += f' AND {PUBLISHED_SQL}'
    elif state == 'hidden':
        where += f' AND NOT {PUBLISHED_SQL}'
    elif state == 'featured':
        where += f' AND a.featured=1 AND {PUBLISHED_SQL}'
    elif state != 'all':
        where += ' AND a.catalog_status=?'
        params.append(state)
    if category:
        if not core.valid_category(category):
            raise HTTPException(422, 'invalid_category')
        where += ' AND a.category=?'
        params.append(category)
    if q.strip():
        where += ' AND (LOWER(a.title_zh) LIKE ? OR LOWER(a.title_en) LIKE ? OR LOWER(a.creator) LIKE ? OR a.id=?)'
        needle = f'%{q.strip().lower()}%'
        params += [needle, needle, needle, q.strip()]
    with core.db() as conn:
        total = conn.execute(f'SELECT COUNT(*) {CATALOG_BASE}{where}', params).fetchone()[0]
        rows = conn.execute(f'SELECT {CATALOG_COLUMNS} {CATALOG_BASE}{where} ORDER BY a.created_at DESC, a.id LIMIT ? OFFSET ?',
                            (*params, limit, offset)).fetchall()
        counts = {r['source']: r['n'] for r in conn.execute(f'SELECT a.source, COUNT(*) AS n {CATALOG_BASE} GROUP BY a.source')}
    return {'total': total, 'items': [catalog_item(r) for r in rows], 'by_source': counts}


@router.post('/catalog/upload', status_code=201)
async def upload_platform_work(
    request: Request,
    title_zh: str = Query(min_length=1, max_length=120),
    title_en: str = Query(min_length=1, max_length=120),
    category: str = Query(),
    creator: str = Query(min_length=1, max_length=120),
    description: str = Query(default='', max_length=2000),
    rights_confirmed: bool = Query(default=False),
    publish: bool = Query(default=False),
    media_type: Literal['image', 'video'] = 'image',
    ctx: Ctx = Depends(platform_admin),
):
    """One file per request; the console sends a batch as a sequence. Confirming rights means the platform
    owns or has licensed the work for display on customers' frames."""
    core.check_metadata(title_zh, title_en, category, creator, rights_confirmed)
    up = await core.read_upload(request, media_type)
    artwork_id, now = 'art_' + secrets.token_hex(16), time.time()
    try:
        with core.db() as conn:
            conn.execute('''INSERT INTO artworks(id,title_zh,title_en,category,image_url,color,creator,rights,orientation,source,width,height,
                                                 created_at,checksum,media_type,duration_seconds,description,catalog_status,reviewed_by,reviewed_at)
                            VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)''',
                         (artwork_id, title_zh.strip(), title_en.strip(), category, '/uploads/' + up.filename, up.color, creator.strip(),
                          'platform_licensed', 'landscape' if up.width >= up.height else 'portrait', 'platform', up.width, up.height, now,
                          hashlib.sha256(up.data).hexdigest(), media_type, up.duration, description.strip(),
                          'approved' if publish else 'draft', ctx.user_id if publish else None, now if publish else None))
            platform_record(ctx, 'catalog.platform_uploaded', artwork_id, {'published': publish, 'bytes': len(up.data)}, conn=conn)
            return catalog_item(get_catalog_work(conn, artwork_id))
    except Exception:
        (core.MEDIA_DIR / up.filename).unlink(missing_ok=True)
        raise


class CatalogPatch(BaseModel):
    version: int = Field(ge=1)
    title_zh: Optional[str] = Field(default=None, min_length=1, max_length=120)
    title_en: Optional[str] = Field(default=None, min_length=1, max_length=120)
    category: Optional[str] = None
    creator: Optional[str] = Field(default=None, min_length=1, max_length=120)
    description: Optional[str] = Field(default=None, max_length=2000)


@router.patch('/catalog/{artwork_id}')
def edit_catalog_work(artwork_id: str, req: CatalogPatch, ctx: Ctx = Depends(platform_admin)):
    """Correct titles, category or description of any shared work. An artist work's creator is the artist's
    display name and cannot be changed here."""
    fields = {k: (v.strip() if isinstance(v, str) else v) for k, v in req.model_dump(exclude_none=True).items()}
    version = fields.pop('version')
    if 'category' in fields and not core.valid_category(fields['category']):
        raise HTTPException(422, 'invalid_category')
    if any(k != 'description' and not v for k, v in fields.items()):
        raise HTTPException(422, 'metadata_required')
    with core.db() as conn:
        row = get_catalog_work(conn, artwork_id)
        if 'creator' in fields and row['source'] == 'artist':
            raise HTTPException(409, 'artist_creator_locked')
        if fields:
            changed = conn.execute(f"UPDATE artworks SET {','.join(f'{k}=?' for k in fields)}, version=version+1 WHERE id=? AND version=?",
                                   (*fields.values(), artwork_id, version)).rowcount
            if not changed:
                raise HTTPException(409, 'version_conflict')
            platform_record(ctx, 'catalog.edited', artwork_id, {'fields': sorted(fields)}, conn=conn)
        return catalog_item(get_catalog_work(conn, artwork_id))


class BatchRequest(BaseModel):
    ids: list[str] = Field(min_length=1, max_length=BATCH_MAX)
    action: Literal['publish', 'unpublish', 'set_category', 'feature', 'unfeature', 'delete']
    note: str = Field(default='', max_length=1000)
    category: Optional[str] = None


def in_use(conn, artwork_id: str) -> bool:
    from .artists import in_use as used
    return used(conn, artwork_id)


@router.post('/catalog/batch')
def batch(req: BatchRequest, ctx: Ctx = Depends(platform_admin)):
    """Apply one action to many works. Works the action does not apply to are skipped with a reason;
    the rest are changed in one transaction.

    publish:      platform/demo works -> published; artist works only from 'pending' (approve).
    unpublish:    platform/demo -> hidden; artist works (published or pending) -> 'rejected' with the note,
                  which the artist sees, so a note is required when artist works are included.
    set_category: any work.
    feature:      show a published image in the public homepage galaxy. Artist works only when the artist
                  allowed public showcase (Artist portal > Rights); revoking it takes the work off at once.
    unfeature:    take a work off the homepage. Unpublishing a work also takes it off.
    delete:       platform works that are not published and were never shown anywhere.
    """
    ids = list(dict.fromkeys(req.ids))
    note = req.note.strip()
    if req.action == 'set_category' and not core.valid_category(req.category):
        raise HTTPException(422, 'invalid_category')
    now, updated, skipped, files = time.time(), [], [], []
    with core.db() as conn:
        conn.begin_immediate()
        rows = {r['id']: r for r in conn.execute(
            f"SELECT a.id, a.source, a.catalog_status, a.image_url, a.media_type, a.featured, a.allow_showcase {CATALOG_BASE} AND a.id IN ({','.join('?' * len(ids))})", ids)}
        if req.action == 'unpublish' and not note and any(r['source'] == 'artist' for r in rows.values()):
            raise HTTPException(422, 'review_note_required')
        for artwork_id in ids:
            row = rows.get(artwork_id)
            if not row:
                skipped.append({'id': artwork_id, 'reason': 'artwork_not_found'})
                continue
            source, status = row['source'], row['catalog_status']
            published = (source == 'demo' and status != 'withdrawn') or status == 'approved'
            reason = None
            if req.action == 'publish':
                if published:
                    reason = 'already_published'
                elif source == 'artist' and status != 'pending':
                    reason = 'artist_must_submit'
                else:
                    conn.execute('UPDATE artworks SET catalog_status=?, review_note=?, reviewed_by=?, reviewed_at=?, version=version+1 WHERE id=?',
                                 ('approved', note if source == 'artist' else '', ctx.user_id, now, artwork_id))
            elif req.action == 'unpublish':
                if source == 'artist' and status in ('approved', 'pending'):
                    conn.execute("UPDATE artworks SET catalog_status='rejected', review_note=?, reviewed_by=?, reviewed_at=?, version=version+1 WHERE id=?",
                                 (note, ctx.user_id, now, artwork_id))
                elif source != 'artist' and published:
                    conn.execute("UPDATE artworks SET catalog_status='withdrawn', featured=0, reviewed_by=?, reviewed_at=?, version=version+1 WHERE id=?",
                                 (ctx.user_id, now, artwork_id))
                else:
                    reason = 'not_published'
            elif req.action == 'set_category':
                conn.execute('UPDATE artworks SET category=?, version=version+1 WHERE id=?', (req.category, artwork_id))
            elif req.action == 'feature':
                if source == 'artist' and not row['allow_showcase']:
                    reason = 'artist_consent_required'
                elif not published:
                    reason = 'not_published'
                elif row['media_type'] != 'image':
                    reason = 'images_only'
                elif row['featured']:
                    reason = 'already_featured'
                else:
                    conn.execute('UPDATE artworks SET featured=1 WHERE id=?', (artwork_id,))
            elif req.action == 'unfeature':
                if not row['featured']:
                    reason = 'not_featured'
                else:
                    conn.execute('UPDATE artworks SET featured=0 WHERE id=?', (artwork_id,))
            else:  # delete
                if source == 'demo':
                    reason = 'builtin_work'
                elif source == 'artist':
                    reason = 'artist_owned'
                elif published:
                    reason = 'withdraw_first'
                elif in_use(conn, artwork_id):
                    reason = 'artwork_in_use'
                else:
                    conn.execute('DELETE FROM artwork_favorites WHERE artwork_id=?', (artwork_id,))
                    conn.execute('DELETE FROM artworks WHERE id=?', (artwork_id,))
                    files.append(row['image_url'].rsplit('/', 1)[-1])
                    files += [f'previews/{p.name}' for p in preview_dir().glob(f'{artwork_id}-*.jpg')]
            if reason:
                skipped.append({'id': artwork_id, 'reason': reason})
            else:
                updated.append(artwork_id)
                detail = {'category': req.category} if req.action == 'set_category' else ({'note': note} if note else None)
                platform_record(ctx, f'catalog.batch_{req.action}', artwork_id, detail, conn=conn)
    for name in files:
        (core.MEDIA_DIR / name).unlink(missing_ok=True)
    return {'updated': updated, 'skipped': skipped}


# ---------------------------------------------------------------- accounts

UserKind = Literal['all', 'owners', 'artists', 'staff', 'disabled']
USER_FILTERS = {
    'all': '',
    'owners': ' AND EXISTS(SELECT 1 FROM memberships m WHERE m.user_id=u.id)',
    'artists': ' AND p.user_id IS NOT NULL',
    'staff': ' AND EXISTS(SELECT 1 FROM staff_roles s WHERE s.user_id=u.id)',
    'disabled': ' AND u.disabled=1',
}


class CreateUserRequest(BaseModel):
    email: str = Field(min_length=3, max_length=254)
    name: str = Field(min_length=1, max_length=80)
    kind: Literal['owner', 'artist', 'staff'] = 'owner'
    workspace_name: str = Field(default='', max_length=80)
    display_name: str = Field(default='', max_length=80)
    staff_roles: list[StaffRole] = Field(default_factory=list, max_length=len(STAFF_ROLES))


def page(limit: int, offset: int, cap: int = 200) -> tuple:
    return max(1, min(limit, cap)), max(0, offset)


@router.get('/users')
def users(ctx: Ctx = Depends(platform_admin), q: str = '', kind: UserKind = 'all', limit: int = 50, offset: int = 0):
    """Accounts, newest first, with a total for paging."""
    limit, offset = page(limit, offset)
    where, params = ' WHERE 1=1' + USER_FILTERS[kind], []
    if q.strip():
        where += ' AND (LOWER(u.email) LIKE ? OR LOWER(u.name) LIKE ? OR LOWER(COALESCE(p.display_name, \'\')) LIKE ?)'
        params = [f'%{q.strip().lower()}%'] * 3
    base = ' FROM users u LEFT JOIN artist_profiles p ON p.user_id=u.id' + where
    with core.db() as conn:
        total = conn.execute('SELECT COUNT(*)' + base, params).fetchone()[0]
        rows = conn.execute('''SELECT u.id, u.email, u.name, u.created_at, u.disabled,
                                      (SELECT COUNT(*) FROM memberships m WHERE m.user_id=u.id) AS workspaces,
                                      (SELECT MAX(s.last_seen_at) FROM sessions s WHERE s.user_id=u.id) AS last_active_at,
                                      p.display_name AS artist_name, p.status AS artist_status''' + base +
                            ' ORDER BY u.created_at DESC LIMIT ? OFFSET ?', (*params, limit, offset)).fetchall()
        items = [{**dict(r), 'disabled': bool(r['disabled']), 'staff_roles': staff_roles(conn, r['id'])} for r in rows]
    return {'total': total, 'items': items}


def active_admins(conn) -> set:
    return {r['user_id'] for r in conn.execute("SELECT s.user_id FROM staff_roles s JOIN users u ON u.id=s.user_id WHERE s.role='admin' AND u.disabled=0")}


def get_user(conn, user_id: str):
    row = conn.execute('SELECT id, email, name, disabled, created_at, password_changed_at FROM users WHERE id=?', (user_id,)).fetchone()
    if not row:
        raise HTTPException(404, 'user_not_found')
    return row


@router.post('/users', status_code=201)
def create_account(req: CreateUserRequest, ctx: Ctx = Depends(platform_admin)):
    """Onboard someone without open signup: a frame owner (with a new workspace), an artist or a staff member.

    The account has no usable password until the person opens the returned one-time setup link (valid 7 days).
    """
    email = auth.normalize_email(req.email)
    name = req.name.strip()
    if not name:
        raise HTTPException(422, 'name_required')
    workspace_name = req.workspace_name.strip() or name
    display_name = req.display_name.strip() or name
    roles = sorted(set(req.staff_roles))
    if req.kind == 'staff' and not roles:
        raise HTTPException(422, 'staff_roles_empty')
    with core.db() as conn:
        conn.begin_immediate()
        if conn.execute('SELECT 1 FROM users WHERE email=?', (email,)).fetchone():
            raise HTTPException(409, 'email_taken')
        user_id = auth.create_user(conn, email, name, secrets.token_urlsafe(32))
        workspace_id = None
        if req.kind == 'owner':
            workspace_id = auth.create_workspace(conn, workspace_name, user_id)
        elif req.kind == 'artist':
            now = time.time()
            conn.execute('INSERT INTO artist_profiles(user_id,display_name,created_at,updated_at) VALUES(?,?,?,?)', (user_id, display_name, now, now))
        for role in roles if req.kind == 'staff' else []:
            conn.execute('INSERT INTO staff_roles(user_id,role,granted_by,granted_at) VALUES(?,?,?,?)', (user_id, role, ctx.user_id, time.time()))
        link = auth.issue_reset_link(conn, user_id, ctx.user_id, 'setup')
        platform_record(ctx, 'user.created', email, {'kind': req.kind, 'workspace_id': workspace_id, 'staff_roles': roles}, conn=conn)
    return {'user_id': user_id, 'workspace_id': workspace_id, **link}


@router.get('/users/{user_id}')
def user_detail(user_id: str, ctx: Ctx = Depends(platform_admin)):
    """One account: memberships, artist profile, staff roles, sign-in activity and its recent audit trail."""
    now = time.time()
    with core.db() as conn:
        user = dict(get_user(conn, user_id))
        user['disabled'] = bool(user['disabled'])
        memberships = [dict(r) for r in conn.execute('''SELECT w.id, w.name, m.role, m.created_at AS joined_at FROM memberships m
                                                        JOIN workspaces w ON w.id=m.workspace_id WHERE m.user_id=? ORDER BY m.created_at''', (user_id,))]
        profile = conn.execute('SELECT display_name, website, status, status_note, created_at FROM artist_profiles WHERE user_id=?', (user_id,)).fetchone()
        artist = None
        if profile:
            works = {r[0]: r[1] for r in conn.execute('''SELECT catalog_status, COUNT(*) FROM artworks WHERE artist_user_id=? AND workspace_id IS NULL
                                                         GROUP BY catalog_status''', (user_id,))}
            artist = {**dict(profile), 'works': works}
        sessions = conn.execute('''SELECT COUNT(*) AS active, MAX(last_seen_at) AS last_seen_at FROM sessions WHERE user_id=? AND expires_at>?''',
                                (user_id, now)).fetchone()
        latest = conn.execute('SELECT ip, user_agent FROM sessions WHERE user_id=? ORDER BY last_seen_at DESC LIMIT 1', (user_id,)).fetchone()
        reset = conn.execute('''SELECT purpose, expires_at FROM password_resets WHERE user_id=? AND used_at IS NULL AND expires_at>?
                                ORDER BY created_at DESC LIMIT 1''', (user_id, now)).fetchone()
        activity = [{**dict(r), 'detail': json.loads(r['detail'] or '{}')} for r in conn.execute(
            '''SELECT a.id, a.action, a.target, a.ip, a.created_at, a.detail, w.name AS workspace_name FROM audit_log a
               LEFT JOIN workspaces w ON w.id=a.workspace_id WHERE a.user_id=? ORDER BY a.created_at DESC LIMIT 20''', (user_id,))]
        return {**user, 'staff_roles': staff_roles(conn, user_id), 'memberships': memberships, 'artist': artist,
                'sessions': {'active': sessions['active'], 'last_seen_at': sessions['last_seen_at'],
                             'last_ip': latest['ip'] if latest else '', 'last_user_agent': latest['user_agent'] if latest else ''},
                'pending_link': dict(reset) if reset else None, 'activity': activity}


@router.post('/users/{user_id}/reset-link')
def reset_link(user_id: str, ctx: Ctx = Depends(platform_admin)):
    """One-time link (24 h) to choose a new password. Earlier links stop working; the current password keeps working until it is used."""
    with core.db() as conn:
        user = get_user(conn, user_id)
        if user['disabled']:
            raise HTTPException(409, 'user_disabled')
        link = auth.issue_reset_link(conn, user_id, ctx.user_id, 'reset')
        platform_record(ctx, 'user.reset_link_created', user['email'], conn=conn)
    return link


@router.post('/users/{user_id}/sign-out')
def sign_out_everywhere(user_id: str, ctx: Ctx = Depends(platform_admin)):
    """End every session of an account (e.g. a lost phone). The password is unchanged."""
    if user_id == ctx.user_id:
        raise HTTPException(409, 'cannot_sign_out_self')  # use "Sign out" in your own menu
    with core.db() as conn:
        user = get_user(conn, user_id)
        ended = conn.execute('DELETE FROM sessions WHERE user_id=?', (user_id,)).rowcount
        platform_record(ctx, 'user.signed_out', user['email'], {'sessions': ended}, conn=conn)
    return {'sessions_ended': ended}


@router.post('/users/{user_id}/disable')
def disable_user(user_id: str, ctx: Ctx = Depends(platform_admin)):
    """Block sign-in and end every session. Workspace data is kept."""
    if user_id == ctx.user_id:
        raise HTTPException(409, 'cannot_disable_self')
    with core.db() as conn:
        conn.begin_immediate()
        user = get_user(conn, user_id)
        if active_admins(conn) == {user_id}:
            raise HTTPException(409, 'last_admin')
        conn.execute('UPDATE users SET disabled=1 WHERE id=?', (user_id,))
        conn.execute('DELETE FROM sessions WHERE user_id=?', (user_id,))
        platform_record(ctx, 'user.disabled', user['email'], conn=conn)
    return {'status': 'disabled'}


@router.post('/users/{user_id}/enable')
def enable_user(user_id: str, ctx: Ctx = Depends(platform_admin)):
    with core.db() as conn:
        user = get_user(conn, user_id)
        conn.execute('UPDATE users SET disabled=0 WHERE id=?', (user_id,))
        platform_record(ctx, 'user.enabled', user['email'], conn=conn)
    return {'status': 'enabled'}


@router.put('/users/{user_id}/staff-roles')
def set_staff_roles(user_id: str, req: StaffRolesRequest, ctx: Ctx = Depends(platform_admin)):
    roles = sorted(set(req.roles))
    with core.db() as conn:
        conn.begin_immediate()
        user = get_user(conn, user_id)
        if 'admin' not in roles and active_admins(conn) == {user_id}:
            raise HTTPException(409, 'last_admin')
        before = staff_roles(conn, user_id)
        conn.execute('DELETE FROM staff_roles WHERE user_id=?', (user_id,))
        for role in roles:
            conn.execute('INSERT INTO staff_roles(user_id,role,granted_by,granted_at) VALUES(?,?,?,?)', (user_id, role, ctx.user_id, time.time()))
        platform_record(ctx, 'user.staff_roles', user['email'], {'from': before, 'to': roles}, conn=conn)
    return {'staff_roles': roles}


# ---------------------------------------------------------------- artists

class SuspendRequest(BaseModel):
    note: str = Field(min_length=1, max_length=1000)
    unpublish: bool = False


@router.get('/artists')
def artists(ctx: Ctx = Depends(platform_admin), q: str = '', status: Literal['all', 'active', 'suspended'] = 'all',
            limit: int = 50, offset: int = 0):
    """Registered artists with their works by review status and 30-day reach (aggregate numbers only)."""
    limit, offset = page(limit, offset)
    where, params = ' WHERE 1=1', []
    if status != 'all':
        where += ' AND p.status=?'
        params.append(status)
    if q.strip():
        where += ' AND (LOWER(p.display_name) LIKE ? OR LOWER(u.email) LIKE ?)'
        params += [f'%{q.strip().lower()}%'] * 2
    base = ' FROM artist_profiles p JOIN users u ON u.id=p.user_id' + where
    since = time.time() - 30 * 86400
    with core.db() as conn:
        total = conn.execute('SELECT COUNT(*)' + base, params).fetchone()[0]
        rows = conn.execute('''SELECT p.user_id, p.display_name, p.website, p.status, p.status_note, p.created_at, u.email, u.disabled,
                                      (SELECT COUNT(*) FROM devices d JOIN artworks a ON a.id=d.current_artwork_id
                                       WHERE a.artist_user_id=p.user_id AND d.is_bound=1) AS frames_showing,
                                      (SELECT COUNT(*) FROM playback_events e JOIN artworks a ON a.id=e.artwork_id
                                       WHERE a.artist_user_id=p.user_id AND e.received_at>?) AS plays_30d''' + base +
                            ' ORDER BY p.created_at DESC LIMIT ? OFFSET ?', (since, *params, limit, offset)).fetchall()
        items = []
        for r in rows:
            works = {s: n for s, n in conn.execute('''SELECT catalog_status, COUNT(*) FROM artworks WHERE artist_user_id=? AND workspace_id IS NULL
                                                      GROUP BY catalog_status''', (r['user_id'],))}
            signed = conn.execute('SELECT version, legal_name, party_type, signed_at FROM artist_signatures WHERE user_id=? ORDER BY version DESC LIMIT 1',
                                  (r['user_id'],)).fetchone()
            items.append({**dict(r), 'disabled': bool(r['disabled']), 'works': works, 'signature': dict(signed) if signed else None})
        agreement_version = conn.execute('SELECT MAX(version) FROM agreement_versions').fetchone()[0]
    return {'total': total, 'items': items, 'agreement_version': agreement_version}


def get_artist(conn, user_id: str):
    row = conn.execute('SELECT p.user_id, p.status, u.email FROM artist_profiles p JOIN users u ON u.id=p.user_id WHERE p.user_id=?', (user_id,)).fetchone()
    if not row:
        raise HTTPException(404, 'artist_not_found')
    return row


@router.post('/artists/{user_id}/suspend')
def suspend_artist(user_id: str, req: SuspendRequest, ctx: Ctx = Depends(platform_admin)):
    """Stop an artist from uploading and submitting. Works waiting for review go back with the note;
    with `unpublish`, published works also leave the catalog. The artist can still sign in and see why."""
    note = req.note.strip()
    if not note:
        raise HTTPException(422, 'review_note_required')
    now = time.time()
    with core.db() as conn:
        conn.begin_immediate()
        artist = get_artist(conn, user_id)
        if artist['status'] == 'suspended':
            raise HTTPException(409, 'invalid_status')
        conn.execute("UPDATE artist_profiles SET status='suspended', status_note=?, updated_at=? WHERE user_id=?", (note, now, user_id))
        statuses = ('pending', 'approved') if req.unpublish else ('pending',)
        marks = ','.join('?' for _ in statuses)
        returned = conn.execute(f'''UPDATE artworks SET catalog_status='rejected', review_note=?, reviewed_by=?, reviewed_at=?, version=version+1
                                    WHERE artist_user_id=? AND workspace_id IS NULL AND catalog_status IN ({marks})''',
                                (note, ctx.user_id, now, user_id, *statuses)).rowcount
        platform_record(ctx, 'artist.suspended', artist['email'], {'note': note, 'unpublish': req.unpublish, 'works_returned': returned}, conn=conn)
    return {'status': 'suspended', 'works_returned': returned}


@router.post('/artists/{user_id}/restore')
def restore_artist(user_id: str, ctx: Ctx = Depends(platform_admin)):
    """Allow uploads and submissions again. Returned works stay with the artist to resubmit."""
    with core.db() as conn:
        artist = get_artist(conn, user_id)
        if artist['status'] != 'suspended':
            raise HTTPException(409, 'invalid_status')
        conn.execute("UPDATE artist_profiles SET status='active', status_note='', updated_at=? WHERE user_id=?", (time.time(), user_id))
        platform_record(ctx, 'artist.restored', artist['email'], conn=conn)
    return {'status': 'active'}


# ---------------------------------------------------------------- workspaces & audit

@router.get('/workspaces')
def workspaces(ctx: Ctx = Depends(platform_admin), q: str = '', limit: int = 50, offset: int = 0):
    limit, offset = page(limit, offset)
    where, params = '', []
    if q.strip():
        where = ' WHERE LOWER(w.name) LIKE ? OR EXISTS(SELECT 1 FROM memberships m JOIN users u ON u.id=m.user_id WHERE m.workspace_id=w.id AND LOWER(u.email) LIKE ?)'
        params = [f'%{q.strip().lower()}%'] * 2
    with core.db() as conn:
        total = conn.execute('SELECT COUNT(*) FROM workspaces w' + where, params).fetchone()[0]
        rows = conn.execute('''SELECT w.id, w.name, w.created_at, w.ui_mode,
                                      (SELECT COUNT(*) FROM memberships m WHERE m.workspace_id=w.id) AS members,
                                      (SELECT COUNT(*) FROM devices d WHERE d.workspace_id=w.id AND d.is_bound=1) AS frames,
                                      (SELECT COUNT(*) FROM artworks a WHERE a.workspace_id=w.id) AS artworks,
                                      (SELECT u.email FROM memberships m JOIN users u ON u.id=m.user_id
                                       WHERE m.workspace_id=w.id AND m.role='owner' ORDER BY m.created_at LIMIT 1) AS owner_email
                               FROM workspaces w''' + where + ' ORDER BY w.created_at DESC LIMIT ? OFFSET ?', (*params, limit, offset)).fetchall()
    return {'total': total, 'items': [dict(r) for r in rows]}


@router.get('/workspaces/{workspace_id}')
def workspace_detail(workspace_id: str, ctx: Ctx = Depends(platform_admin)):
    """Size and health of one workspace: members, frame counts and models, usage totals. No artwork, playlist or media details."""
    now = time.time()
    with core.db() as conn:
        row = conn.execute('SELECT id, name, created_at, ui_mode FROM workspaces WHERE id=?', (workspace_id,)).fetchone()
        if not row:
            raise HTTPException(404, 'workspace_not_found')
        members = [{**dict(r), 'disabled': bool(r['disabled'])} for r in conn.execute(
            '''SELECT u.id, u.email, u.name, u.disabled, m.role, m.created_at AS joined_at FROM memberships m JOIN users u ON u.id=m.user_id
               WHERE m.workspace_id=? ORDER BY m.created_at''', (workspace_id,))]
        devices = conn.execute('SELECT id, model, last_seen FROM devices WHERE workspace_id=? AND is_bound=1', (workspace_id,)).fetchall()
        models: dict = {}
        for d in devices:
            models[d['model']] = models.get(d['model'], 0) + 1

        def count(sql):
            return conn.execute(sql, (workspace_id,)).fetchone()[0]
        usage = {
            'uploads': count('SELECT COUNT(*) FROM artworks WHERE workspace_id=?'),
            'playlists': count('SELECT COUNT(*) FROM saved_playlists WHERE workspace_id=?'),
            'schedules': count('SELECT COUNT(*) FROM schedules WHERE workspace_id=?'),
            'walls': count('SELECT COUNT(*) FROM screen_groups WHERE workspace_id=?'),
            'pending_invitations': conn.execute('SELECT COUNT(*) FROM invitations WHERE workspace_id=? AND accepted_at IS NULL AND revoked_at IS NULL AND expires_at>?',
                                                (workspace_id, now)).fetchone()[0],
            'plays_30d': conn.execute('''SELECT COUNT(*) FROM playback_events e JOIN devices d ON d.id=e.device_id
                                         WHERE d.workspace_id=? AND e.received_at>?''', (workspace_id, now - 30 * 86400)).fetchone()[0],
        }
        last = conn.execute('SELECT MAX(created_at) FROM audit_log WHERE workspace_id=?', (workspace_id,)).fetchone()[0]
        return {**dict(row), 'members': members, 'usage': usage, 'last_activity_at': last,
                'frames': {'total': len(devices), 'online': sum(1 for d in devices if core.device_online(d, now)),
                           'models': [{'model': m, 'count': n} for m, n in sorted(models.items(), key=lambda kv: -kv[1])]}}


def audit_query(scope: str, action: str, before: Optional[float], limit: int):
    sql = '''SELECT a.*, u.email, w.name AS workspace_name FROM audit_log a
             LEFT JOIN users u ON u.id=a.user_id LEFT JOIN workspaces w ON w.id=a.workspace_id WHERE a.created_at<?'''
    params = [before or time.time() + 1]
    if scope == 'platform':
        sql += ' AND a.workspace_id IS NULL'
    if action.strip():
        sql += ' AND a.action LIKE ?'
        params.append(action.strip() + '%')
    with core.db() as conn:
        rows = conn.execute(sql + ' ORDER BY a.created_at DESC LIMIT ?', (*params, limit)).fetchall()
    return [{**dict(r), 'detail': json.loads(r['detail'] or '{}')} for r in rows]


@router.get('/audit')
def platform_audit(ctx: Ctx = Depends(platform_admin), scope: Literal['platform', 'all'] = 'platform',
                   action: str = '', before: Optional[float] = None, limit: int = 100):
    """Platform actions (reviews, accounts, sign-ins without a workspace); 'all' adds every workspace's log.
    Page backwards with `before` = the oldest `created_at` already shown."""
    return audit_query(scope, action, before, max(1, min(limit, 500)))


@router.get('/audit.csv', response_class=PlainTextResponse)
def platform_audit_csv(ctx: Ctx = Depends(platform_admin), scope: Literal['platform', 'all'] = 'platform', action: str = ''):
    """The same log as CSV (newest 5,000 entries), for spreadsheets and incident reports."""
    rows = audit_query(scope, action, None, 5000)
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(['time_utc', 'action', 'user', 'workspace', 'target', 'ip', 'detail'])
    for r in rows:
        writer.writerow([time.strftime('%Y-%m-%d %H:%M:%S', time.gmtime(r['created_at'])), r['action'], r['email'] or '',
                         r['workspace_name'] or '', r['target'] or '', r['ip'] or '', json.dumps(r['detail'], ensure_ascii=False)])
    platform_record(ctx, 'audit.exported', scope, {'action': action.strip(), 'rows': len(rows)})
    name = f"artframe-audit-{time.strftime('%Y%m%d-%H%M')}.csv"
    return Response('﻿' + out.getvalue(), media_type='text/csv; charset=utf-8',
                    headers={'Content-Disposition': f'attachment; filename="{name}"', 'Cache-Control': 'no-store'})
