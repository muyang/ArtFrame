"""Site-wide content the website administrator runs: settings, announcements and the feedback inbox.

- `router` (mounted at /api/v1): what every signed-in user sees - live announcements for their portal,
  and the "Help & feedback" form with their own past messages and the replies. Also the public, signed-out
  homepage showcase: featured works and their downscaled previews.
- `admin` (mounted at /api/v1/admin, staff role 'admin'): edit settings, write announcements,
  answer feedback.
"""
from __future__ import annotations

import json
import re
import secrets
import time
from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse
from PIL import Image, ImageOps
from pydantic import BaseModel, Field

from . import config
from . import main as core
from .auth import EMAIL, Ctx, authenticated, limiter, platform_admin, platform_record
from .platform_admin import PUBLISHED_SQL, preview_dir

router = APIRouter(tags=['Site'])
admin = APIRouter(tags=['Admin portal'])
Audience = Literal['all', 'owner', 'artist']
FeedbackCategory = Literal['question', 'problem', 'suggestion', 'content']


# ---------------------------------------------------------------- settings

class SettingsRequest(BaseModel):
    open_signup: Optional[bool] = None
    artist_signup: Optional[bool] = None
    support_email: Optional[str] = Field(default=None, max_length=254)
    royalty_cents_per_hour: Optional[int] = Field(default=None, ge=0, le=100000)
    # Membership: days a new frame includes, days of grace after the end, and how to pay for a renewal (shown to members).
    membership_included_days: Optional[int] = Field(default=None, ge=0, le=3650)
    membership_grace_days: Optional[int] = Field(default=None, ge=0, le=90)
    membership_payment_note_zh: Optional[str] = Field(default=None, max_length=1000)
    membership_payment_note_en: Optional[str] = Field(default=None, max_length=1000)
    # Artists: days of notice before a work members use leaves the catalogue; the artist's share of an edition's price.
    withdrawal_notice_days: Optional[int] = Field(default=None, ge=0, le=365)
    edition_artist_share_percent: Optional[int] = Field(default=None, ge=0, le=100)
    # Reference rates for showing CNY amounts in other currencies: units of the currency for 1 CNY, e.g. {"USD": 0.14}.
    fx_rates: Optional[dict[str, float]] = None
    # Works declared as mostly AI-generated: accepted like any work, accepted but not sold as editions, or refused.
    ai_generated_policy: Optional[Literal['allowed', 'no_editions', 'refused']] = None
    # Operator identity and invoice fields used when legal pages and agreements are finalised.
    legal_name: Optional[str] = Field(default=None, max_length=200)
    legal_name_en: Optional[str] = Field(default=None, max_length=200)
    registered_address: Optional[str] = Field(default=None, max_length=500)
    registered_address_en: Optional[str] = Field(default=None, max_length=500)
    contact_email: Optional[str] = Field(default=None, max_length=254)
    complaint_email: Optional[str] = Field(default=None, max_length=254)
    tax_id: Optional[str] = Field(default=None, max_length=100)
    invoice_note_zh: Optional[str] = Field(default=None, max_length=1000)
    invoice_note_en: Optional[str] = Field(default=None, max_length=1000)


SETTING_KEYS = ('open_signup', 'artist_signup', 'support_email', 'royalty_cents_per_hour', 'membership_included_days',
                'membership_grace_days', 'membership_payment_note_zh', 'membership_payment_note_en', 'withdrawal_notice_days',
                'edition_artist_share_percent', 'fx_rates', 'ai_generated_policy', 'legal_name', 'legal_name_en',
                'registered_address', 'registered_address_en', 'contact_email', 'complaint_email', 'tax_id',
                'invoice_note_zh', 'invoice_note_en')
SettingKey = Literal['open_signup', 'artist_signup', 'support_email', 'royalty_cents_per_hour', 'membership_included_days',
                     'membership_grace_days', 'membership_payment_note_zh', 'membership_payment_note_en', 'withdrawal_notice_days',
                     'edition_artist_share_percent', 'fx_rates', 'ai_generated_policy', 'legal_name', 'legal_name_en',
                     'registered_address', 'registered_address_en', 'contact_email', 'complaint_email', 'tax_id',
                     'invoice_note_zh', 'invoice_note_en']


def settings_out() -> dict:
    """Each setting with its effective value, the environment default, and whether an administrator overrode it."""
    s = config.settings
    return {
        'open_signup': {'value': s.open_signup, 'default': s.open_signup_default, 'overridden': config.stored('open_signup') is not None},
        'artist_signup': {'value': s.artist_signup, 'default': s.artist_signup_default, 'overridden': config.stored('artist_signup') is not None},
        'support_email': {'value': config.stored('support_email') or '', 'default': '', 'overridden': config.stored('support_email') is not None},
        'royalty_cents_per_hour': {'value': s.royalty_rate, 'default': s.royalty_rate_default,
                                   'overridden': config.stored('royalty_cents_per_hour') is not None},
        'membership_included_days': {'value': s.membership_days, 'default': s.membership_days_default,
                                     'overridden': config.stored('membership_included_days') is not None},
        'membership_grace_days': {'value': s.membership_grace_days, 'default': 7, 'overridden': config.stored('membership_grace_days') is not None},
        'membership_payment_note_zh': {'value': config.stored('membership_payment_note_zh') or '', 'default': '',
                                       'overridden': config.stored('membership_payment_note_zh') is not None},
        'membership_payment_note_en': {'value': config.stored('membership_payment_note_en') or '', 'default': '',
                                       'overridden': config.stored('membership_payment_note_en') is not None},
        'withdrawal_notice_days': {'value': s.withdrawal_notice_days, 'default': 30, 'overridden': config.stored('withdrawal_notice_days') is not None},
        'edition_artist_share_percent': {'value': s.edition_share, 'default': 70, 'overridden': config.stored('edition_artist_share_percent') is not None},
        'ai_generated_policy': {'value': s.ai_generated_policy, 'default': 'no_editions', 'overridden': config.stored('ai_generated_policy') is not None},
        'fx_rates': {'value': s.fx_rates, 'default': {}, 'overridden': config.stored('fx_rates') is not None},
        'legal_name': {'value': config.stored('legal_name') or '', 'default': '', 'overridden': config.stored('legal_name') is not None},
        'legal_name_en': {'value': config.stored('legal_name_en') or '', 'default': '', 'overridden': config.stored('legal_name_en') is not None},
        'registered_address': {'value': config.stored('registered_address') or '', 'default': '', 'overridden': config.stored('registered_address') is not None},
        'registered_address_en': {'value': config.stored('registered_address_en') or '', 'default': '', 'overridden': config.stored('registered_address_en') is not None},
        'contact_email': {'value': config.stored('contact_email') or '', 'default': '', 'overridden': config.stored('contact_email') is not None},
        'complaint_email': {'value': config.stored('complaint_email') or '', 'default': '', 'overridden': config.stored('complaint_email') is not None},
        'tax_id': {'value': config.stored('tax_id') or '', 'default': '', 'overridden': config.stored('tax_id') is not None},
        'invoice_note_zh': {'value': config.stored('invoice_note_zh') or '', 'default': '', 'overridden': config.stored('invoice_note_zh') is not None},
        'invoice_note_en': {'value': config.stored('invoice_note_en') or '', 'default': '', 'overridden': config.stored('invoice_note_en') is not None},
        'environment': s.env,
    }


@admin.get('/settings')
def get_settings(ctx: Ctx = Depends(platform_admin)):
    return settings_out()


@admin.put('/settings')
def put_settings(req: SettingsRequest, ctx: Ctx = Depends(platform_admin)):
    """Save the given settings (null = leave unchanged)."""
    changes = req.model_dump(exclude_none=True)
    for key in ('support_email', 'contact_email', 'complaint_email'):
        if key in changes:
            email = changes[key].strip().lower()
            if email and not EMAIL.fullmatch(email):
                raise HTTPException(422, 'invalid_email')
            changes[key] = email
    for key in ('legal_name', 'legal_name_en', 'registered_address', 'registered_address_en', 'tax_id',
                'invoice_note_zh', 'invoice_note_en'):
        if key in changes:
            changes[key] = changes[key].strip()
    if 'fx_rates' in changes:
        from . import regions
        known = set(regions.CURRENCY.values()) - {regions.BASE}
        if any(code not in known or not 0 < rate < 1_000_000 for code, rate in changes['fx_rates'].items()):
            raise HTTPException(422, 'invalid_fx_rates')
    for key in ('membership_payment_note_zh', 'membership_payment_note_en'):
        if key in changes:
            changes[key] = changes[key].strip()
    with core.db() as conn:
        for key, value in changes.items():
            conn.execute('''INSERT INTO platform_settings(key,value,updated_by,updated_at) VALUES(?,?,?,?)
                            ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated_by=excluded.updated_by, updated_at=excluded.updated_at''',
                         (key, json.dumps(value), ctx.user_id, time.time()))
        if changes:
            platform_record(ctx, 'settings.updated', ','.join(sorted(changes)), changes, conn=conn)
    return settings_out()


@admin.delete('/settings/{key}')
def reset_setting(key: SettingKey, ctx: Ctx = Depends(platform_admin)):
    """Go back to the environment default."""
    with core.db() as conn:
        if conn.execute('DELETE FROM platform_settings WHERE key=?', (key,)).rowcount:
            platform_record(ctx, 'settings.reset', key, conn=conn)
    return settings_out()


# ---------------------------------------------------------------- announcements

class AnnouncementRequest(BaseModel):
    title_zh: str = Field(min_length=1, max_length=120)
    title_en: str = Field(min_length=1, max_length=120)
    body_zh: str = Field(default='', max_length=2000)
    body_en: str = Field(default='', max_length=2000)
    level: Literal['info', 'warning'] = 'info'
    audience: Audience = 'all'
    starts_at: Optional[float] = None
    ends_at: Optional[float] = None
    published: bool = False


class AnnouncementPatch(AnnouncementRequest):
    version: int = Field(ge=1)


ANNOUNCEMENT_FIELDS = ('title_zh', 'title_en', 'body_zh', 'body_en', 'level', 'audience', 'starts_at', 'ends_at', 'published')
LIVE_SQL = 'published=1 AND (starts_at IS NULL OR starts_at<=?) AND (ends_at IS NULL OR ends_at>?)'


def announcement_state(row, now: float) -> str:
    if not row['published']:
        return 'draft'
    if row['ends_at'] is not None and row['ends_at'] <= now:
        return 'ended'
    if row['starts_at'] is not None and row['starts_at'] > now:
        return 'scheduled'
    return 'live'


def announcement_out(row, now: float) -> dict:
    return {**dict(row), 'published': bool(row['published']), 'state': announcement_state(row, now)}


def clean_announcement(req: AnnouncementRequest) -> dict:
    data = req.model_dump(include=set(ANNOUNCEMENT_FIELDS))
    for key in ('title_zh', 'title_en', 'body_zh', 'body_en'):
        data[key] = data[key].strip()
    if not data['title_zh'] or not data['title_en']:
        raise HTTPException(422, 'metadata_required')
    if data['starts_at'] is not None and data['ends_at'] is not None and data['ends_at'] <= data['starts_at']:
        raise HTTPException(422, 'invalid_time_range')
    data['published'] = int(data['published'])
    return data


def get_announcement(conn, announcement_id: str):
    row = conn.execute('SELECT * FROM announcements WHERE id=?', (announcement_id,)).fetchone()
    if not row:
        raise HTTPException(404, 'announcement_not_found')
    return row


@router.get('/announcements')
def live_announcements(portal: Literal['owner', 'artist', 'admin', 'ops'] = 'owner', ctx: Ctx = Depends(authenticated)):
    """Announcements shown right now to a signed-in user of `portal` (staff portals see 'all' only)."""
    now = time.time()
    audience = portal if portal in ('owner', 'artist') else 'all'
    with core.db() as conn:
        rows = conn.execute(f'''SELECT id, title_zh, title_en, body_zh, body_en, level, audience, starts_at, ends_at, version, updated_at
                                FROM announcements WHERE {LIVE_SQL} AND audience IN ('all', ?)
                                ORDER BY level DESC, COALESCE(starts_at, created_at) DESC''', (now, now, audience)).fetchall()
    return [dict(r) for r in rows]


@admin.get('/announcements')
def list_announcements(ctx: Ctx = Depends(platform_admin)):
    now = time.time()
    with core.db() as conn:
        rows = conn.execute('''SELECT a.*, u.email AS created_by_email FROM announcements a LEFT JOIN users u ON u.id=a.created_by
                               ORDER BY a.updated_at DESC LIMIT 200''').fetchall()
    order = {'live': 0, 'scheduled': 1, 'draft': 2, 'ended': 3}
    return sorted((announcement_out(r, now) for r in rows), key=lambda a: order[a['state']])


@admin.post('/announcements', status_code=201)
def create_announcement(req: AnnouncementRequest, ctx: Ctx = Depends(platform_admin)):
    data, now = clean_announcement(req), time.time()
    announcement_id = 'ann_' + secrets.token_hex(10)
    with core.db() as conn:
        conn.execute(f'''INSERT INTO announcements(id,{','.join(ANNOUNCEMENT_FIELDS)},created_by,created_at,updated_at)
                         VALUES(?,{','.join('?' for _ in ANNOUNCEMENT_FIELDS)},?,?,?)''',
                     (announcement_id, *(data[k] for k in ANNOUNCEMENT_FIELDS), ctx.user_id, now, now))
        platform_record(ctx, 'announcement.created', announcement_id, {'title': data['title_en'], 'published': bool(data['published'])}, conn=conn)
        return announcement_out(get_announcement(conn, announcement_id), now)


@admin.put('/announcements/{announcement_id}')
def update_announcement(announcement_id: str, req: AnnouncementPatch, ctx: Ctx = Depends(platform_admin)):
    data, now = clean_announcement(req), time.time()
    with core.db() as conn:
        get_announcement(conn, announcement_id)
        assignments = ''.join(f'{k}=?,' for k in ANNOUNCEMENT_FIELDS)
        if not conn.execute(f'UPDATE announcements SET {assignments}updated_at=?,version=version+1 WHERE id=? AND version=?',
                            (*(data[k] for k in ANNOUNCEMENT_FIELDS), now, announcement_id, req.version)).rowcount:
            raise HTTPException(409, 'update_conflict')
        platform_record(ctx, 'announcement.updated', announcement_id, {'title': data['title_en'], 'published': bool(data['published'])}, conn=conn)
        return announcement_out(get_announcement(conn, announcement_id), now)


@admin.delete('/announcements/{announcement_id}')
def delete_announcement(announcement_id: str, ctx: Ctx = Depends(platform_admin)):
    with core.db() as conn:
        row = get_announcement(conn, announcement_id)
        conn.execute('DELETE FROM announcements WHERE id=?', (announcement_id,))
        platform_record(ctx, 'announcement.deleted', announcement_id, {'title': row['title_en']}, conn=conn)
    return {'status': 'deleted'}


# ---------------------------------------------------------------- feedback

class FeedbackRequest(BaseModel):
    portal: Literal['owner', 'artist'] = 'owner'
    category: FeedbackCategory = 'question'
    message: str = Field(min_length=1, max_length=4000)
    page: str = Field(default='', max_length=300)


class FeedbackUpdate(BaseModel):
    status: Optional[Literal['open', 'resolved']] = None
    reply: Optional[str] = Field(default=None, max_length=4000)


FEEDBACK_COLUMNS = 'id, portal, category, message, page, status, reply, handled_at, created_at'
INBOX_SQL = '''SELECT f.*, u.email, u.name, w.name AS workspace_name, h.email AS handled_by_email FROM feedback f
               LEFT JOIN users u ON u.id=f.user_id LEFT JOIN users h ON h.id=f.handled_by LEFT JOIN workspaces w ON w.id=f.workspace_id'''


@router.post('/feedback', status_code=201)
def send_feedback(req: FeedbackRequest, ctx: Ctx = Depends(authenticated)):
    """A question, problem report or suggestion for the website team. The reply shows up under 'Help & feedback'."""
    message = req.message.strip()
    if not message:
        raise HTTPException(422, 'message_required')
    limiter.hit('feedback:' + ctx.user_id, 10, 3600)
    feedback_id = 'fb_' + secrets.token_hex(10)
    with core.db() as conn:
        conn.execute('''INSERT INTO feedback(id,user_id,workspace_id,portal,category,message,page,created_at) VALUES(?,?,?,?,?,?,?,?)''',
                     (feedback_id, ctx.user_id, (ctx.workspace_id or None) if req.portal == 'owner' else None, req.portal, req.category,
                      message, req.page.strip()[:300], time.time()))
        return dict(conn.execute(f'SELECT {FEEDBACK_COLUMNS} FROM feedback WHERE id=?', (feedback_id,)).fetchone())


@router.get('/feedback')
def my_feedback(ctx: Ctx = Depends(authenticated)):
    with core.db() as conn:
        return [dict(r) for r in conn.execute(f'SELECT {FEEDBACK_COLUMNS} FROM feedback WHERE user_id=? ORDER BY created_at DESC LIMIT 20', (ctx.user_id,))]


@admin.get('/feedback')
def feedback_inbox(ctx: Ctx = Depends(platform_admin), status: Literal['open', 'resolved', 'all'] = 'open',
                   category: Optional[FeedbackCategory] = None, q: str = '', limit: int = 50, offset: int = 0):
    """Messages from owners and artists. Open items come oldest first (a queue); others newest first."""
    limit, offset = max(1, min(limit, 200)), max(0, offset)
    where, params = ' WHERE 1=1', []
    if status != 'all':
        where += ' AND f.status=?'
        params.append(status)
    if category:
        where += ' AND f.category=?'
        params.append(category)
    if q.strip():
        where += ' AND (LOWER(f.message) LIKE ? OR LOWER(COALESCE(u.email, \'\')) LIKE ?)'
        params += [f'%{q.strip().lower()}%'] * 2
    order = ' ORDER BY f.created_at ASC' if status == 'open' else ' ORDER BY f.created_at DESC'
    with core.db() as conn:
        total = conn.execute('SELECT COUNT(*) FROM feedback f LEFT JOIN users u ON u.id=f.user_id' + where, params).fetchone()[0]
        open_count = conn.execute("SELECT COUNT(*) FROM feedback WHERE status='open'").fetchone()[0]
        rows = conn.execute(INBOX_SQL + where + order + ' LIMIT ? OFFSET ?', (*params, limit, offset)).fetchall()
    return {'total': total, 'open': open_count, 'items': [dict(r) for r in rows]}


@admin.patch('/feedback/{feedback_id}')
def handle_feedback(feedback_id: str, req: FeedbackUpdate, ctx: Ctx = Depends(platform_admin)):
    """Reply and/or change the status. The person sees the reply the next time they open Help & feedback."""
    changes = req.model_dump(exclude_none=True)
    if 'reply' in changes:
        changes['reply'] = changes['reply'].strip()
    if not changes:
        raise HTTPException(422, 'nothing_to_update')
    with core.db() as conn:
        if not conn.execute('SELECT 1 FROM feedback WHERE id=?', (feedback_id,)).fetchone():
            raise HTTPException(404, 'feedback_not_found')
        assignments = ''.join(f'{k}=?,' for k in changes)
        conn.execute(f'UPDATE feedback SET {assignments}handled_by=?,handled_at=? WHERE id=?', (*changes.values(), ctx.user_id, time.time(), feedback_id))
        platform_record(ctx, 'feedback.updated', feedback_id, {'status': changes.get('status'), 'replied': bool(changes.get('reply'))}, conn=conn)
        return dict(conn.execute(INBOX_SQL + ' WHERE f.id=?', (feedback_id,)).fetchone())


# ---------------------------------------------------------------- public homepage showcase
#
# The homepage galaxy is public. It only shows works an administrator featured: built-in samples, published
# platform-owned images, and artist works whose artist allowed public showcase. Uploaded images are served as
# downscaled previews, never the originals.

SHOWCASE_LIMIT = 60
PREVIEW_EDGE = 720
SHOWCASE_SQL = f"""FROM artworks a WHERE a.workspace_id IS NULL AND a.rights<>'sandbox_commerce' AND a.featured=1
                   AND a.media_type='image' AND {PUBLISHED_SQL}
                   AND (a.source IN ('platform','demo') OR (a.source='artist' AND a.allow_showcase=1))"""
PUBLIC_IMAGE = {'Cache-Control': 'public, max-age=86400', 'X-Content-Type-Options': 'nosniff'}


def showcase_image(row) -> str:
    if row['image_url'].startswith('/media/'):
        return row['image_url']
    return f"/api/v1/showcase/media/{row['id']}.jpg?v={row['version']}"


@router.get('/showcase')
def showcase():
    """Public: the works featured in the homepage galaxy, newest first. No account details, no originals."""
    with core.db() as conn:
        rows = conn.execute(f'''SELECT a.id, a.title_zh, a.title_en, a.creator, a.category, a.color, a.width, a.height, a.image_url, a.version
                                {SHOWCASE_SQL} ORDER BY a.created_at DESC, a.id LIMIT ?''', (SHOWCASE_LIMIT,)).fetchall()
    return {'items': [{'id': r['id'], 'title_zh': r['title_zh'], 'title_en': r['title_en'], 'creator': r['creator'],
                       'category': r['category'], 'color': r['color'], 'width': r['width'], 'height': r['height'],
                       'image': showcase_image(r)} for r in rows]}


@router.get('/showcase/media/{artwork_id}.jpg')
def showcase_media(artwork_id: str):
    """Public: a JPEG preview (long edge ≤ 720 px) of a featured platform work, generated once per version."""
    if not re.fullmatch(r'[A-Za-z0-9_-]{1,64}', artwork_id):
        raise HTTPException(404, 'artwork_not_found')
    with core.db() as conn:
        row = conn.execute(f'SELECT a.id, a.image_url, a.version {SHOWCASE_SQL} AND a.id=?', (artwork_id,)).fetchone()
    if not row or not re.fullmatch(r'/uploads/[a-f0-9]{32}\.jpg', row['image_url']):
        raise HTTPException(404, 'artwork_not_found')
    source = core.MEDIA_DIR / row['image_url'].rsplit('/', 1)[-1]
    if not source.is_file():
        raise HTTPException(404, 'artwork_not_found')
    folder = preview_dir()
    target = folder / f"{row['id']}-{row['version']}.jpg"
    if not target.is_file():
        folder.mkdir(parents=True, exist_ok=True)
        temp = folder / f'.{secrets.token_hex(6)}.tmp'
        with Image.open(source) as image:
            preview = ImageOps.exif_transpose(image).convert('RGB')
            preview.thumbnail((PREVIEW_EDGE, PREVIEW_EDGE))
            preview.save(temp, 'JPEG', quality=82, optimize=True)
        temp.replace(target)
        for old in folder.glob(f"{row['id']}-*.jpg"):
            if old != target:
                old.unlink(missing_ok=True)
    return FileResponse(target, media_type='image/jpeg', headers=PUBLIC_IMAGE)
