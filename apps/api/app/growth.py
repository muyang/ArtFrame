"""Being found and bringing people in: search and AI-answer settings (SEO / GEO) and marketing campaigns.

SEO / GEO. One settings document, saved by an administrator and read by the buyer website's server, which turns it into
the things search engines and AI assistants read: titles' companions (keywords, social image, site verification),
`robots.txt` (with a separate switch for AI crawlers), `sitemap.xml`, structured data, and `llms.txt` - a plain summary
of the brand, the products and the questions people ask, written for AI answer engines.

Campaigns. Every self-media post (Xiaohongshu, Douyin, a WeChat article, ...) and every paid ad placement is a campaign
with its own tracked link (`?ref=<code>`). The website counts visits that arrive through the link (a number per day,
nothing about the visitor), remembers the code in that browser, and sends it along when an account is created or an order
is placed, so the console can show for each campaign: visits, sign-ups, orders, revenue and - for ads - cost per order.

- `router` (mounted at /api/v1): the public settings document and the visit counter.
- `admin` (mounted at /api/v1/admin, staff role 'admin', console origin only): edit settings, manage campaigns, read results.
"""
from __future__ import annotations

import json
import re
import secrets
import time
from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field, ValidationError

from . import main as core
from .auth import Ctx, client_ip, limiter, platform_admin, platform_record

router = APIRouter(tags=['Website'])
admin = APIRouter(tags=['Admin portal'])

REF_HEADER = 'x-artframe-ref'
CODE = re.compile(r'[a-z0-9](?:[a-z0-9-]{0,30}[a-z0-9])?')
ORIGIN = re.compile(r'https?://[A-Za-z0-9.-]{1,200}(?::\d{1,5})?')
WEB_URL = re.compile(r'https?://[^\s<>"\'`\\]{3,400}')
TOKEN = re.compile(r'[A-Za-z0-9_=-]{0,120}')
IMAGE = re.compile(r'/api/v1/website/assets/[a-f0-9]{24}\.(?:jpg|png)|https://[^\s<>"\'`\\]{3,400}')
LANDING = re.compile(r'/[A-Za-z0-9/_-]{0,120}')
Platform = Literal['xiaohongshu', 'douyin', 'wechat', 'weibo', 'bilibili', 'zhihu',
                   'instagram', 'facebook', 'x', 'youtube', 'tiktok', 'pinterest', 'threads', 'linkedin', 'reddit',
                   'search', 'email', 'other']
TREND_DAYS = 14


# ---------------------------------------------------------------- SEO / GEO settings

class Verification(BaseModel):
    google: str = Field(default='', max_length=120)
    bing: str = Field(default='', max_length=120)
    baidu: str = Field(default='', max_length=120)


class Organization(BaseModel):
    name: str = Field(default='Miowl ArtFrame', max_length=80)
    legal_name: str = Field(default='', max_length=120)
    founded: str = Field(default='', max_length=10)
    region: str = Field(default='', max_length=80)
    same_as: list[str] = Field(default_factory=list, max_length=12)  # official accounts: Xiaohongshu, Weibo, ...


class QA(BaseModel):
    q_zh: str = Field(default='', max_length=200)
    a_zh: str = Field(default='', max_length=1200)
    q_en: str = Field(default='', max_length=200)
    a_en: str = Field(default='', max_length=1200)


class SeoSettings(BaseModel):
    # Public address of the buyer website (https://www.example.com). Empty: the address the website is opened with.
    site_url: str = Field(default='', max_length=220)
    indexing: bool = True
    keywords_zh: str = Field(default='', max_length=300)
    keywords_en: str = Field(default='', max_length=300)
    og_image: str = Field(default='', max_length=420)
    verification: Verification = Field(default_factory=Verification)
    # GEO: may AI crawlers (GPTBot, ClaudeBot, PerplexityBot, Google-Extended, ...) read the public website?
    ai_crawlers: Literal['allow', 'disallow'] = 'allow'
    llms_txt: bool = True
    organization: Organization = Field(default_factory=Organization)
    facts_zh: str = Field(default='', max_length=3000)
    facts_en: str = Field(default='', max_length=3000)
    qa: list[QA] = Field(default_factory=list, max_length=20)


def check_seo(settings: SeoSettings) -> dict:
    data = settings.model_dump()
    data['site_url'] = data['site_url'].strip().rstrip('/')
    if data['site_url'] and not ORIGIN.fullmatch(data['site_url']):
        raise HTTPException(422, 'invalid_site_url')
    data['og_image'] = data['og_image'].strip()
    if data['og_image'] and not IMAGE.fullmatch(data['og_image']):
        raise HTTPException(422, 'invalid_image')
    for key, value in data['verification'].items():
        data['verification'][key] = value.strip()
        if not TOKEN.fullmatch(data['verification'][key]):
            raise HTTPException(422, 'invalid_verification')
    links = [link.strip() for link in data['organization']['same_as'] if link.strip()]
    if any(not WEB_URL.fullmatch(link) for link in links):
        raise HTTPException(422, 'invalid_link')
    data['organization']['same_as'] = links
    for key in ('name', 'legal_name', 'founded', 'region'):
        data['organization'][key] = data['organization'][key].strip()
    for key in ('keywords_zh', 'keywords_en', 'facts_zh', 'facts_en'):
        data[key] = data[key].strip()
    data['qa'] = [{k: v.strip() for k, v in item.items()} for item in data['qa']]
    data['qa'] = [item for item in data['qa'] if (item['q_zh'] and item['a_zh']) or (item['q_en'] and item['a_en'])]
    return data


def seo_settings(conn) -> dict:
    row = conn.execute("SELECT value FROM platform_settings WHERE key='seo'").fetchone()
    try:
        return SeoSettings(**(json.loads(row['value']) if row else {})).model_dump()
    except (ValueError, TypeError, ValidationError):
        return SeoSettings().model_dump()


@router.get('/seo')
def public_seo():
    """Public: what the buyer website's server needs for robots.txt, the sitemap, structured data and llms.txt."""
    with core.db() as conn:
        return seo_settings(conn)


@admin.get('/seo')
def admin_seo(ctx: Ctx = Depends(platform_admin)):
    with core.db() as conn:
        row = conn.execute("SELECT updated_at FROM platform_settings WHERE key='seo'").fetchone()
        return {'settings': seo_settings(conn), 'updated_at': row['updated_at'] if row else None}


@admin.put('/seo')
def save_seo(req: SeoSettings, ctx: Ctx = Depends(platform_admin)):
    """Save the search and AI-answer settings. The website picks them up within a few seconds."""
    data, now = check_seo(req), time.time()
    with core.db() as conn:
        conn.execute('''INSERT INTO platform_settings(key,value,updated_by,updated_at) VALUES('seo',?,?,?)
                        ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated_by=excluded.updated_by, updated_at=excluded.updated_at''',
                     (json.dumps(data, ensure_ascii=False), ctx.user_id, now))
        platform_record(ctx, 'seo.updated', 'seo', {'indexing': data['indexing'], 'ai_crawlers': data['ai_crawlers'], 'llms_txt': data['llms_txt']}, conn=conn)
    return {'settings': data, 'updated_at': now}


# ---------------------------------------------------------------- attribution

def known_code(conn, code: str) -> str:
    """The campaign code if it exists, else ''. Codes come from links anyone can edit, so unknown ones are dropped."""
    code = (code or '').strip().lower()
    if not CODE.fullmatch(code):
        return ''
    return code if conn.execute('SELECT 1 FROM campaigns WHERE code=?', (code,)).fetchone() else ''


def ref_of(conn, request: Request) -> str:
    """The campaign this browser arrived through (sent by the website with sign-ups and orders)."""
    return known_code(conn, request.headers.get(REF_HEADER, ''))


class Visit(BaseModel):
    code: str = Field(min_length=1, max_length=32)


@router.post('/track/visit', status_code=204)
def track_visit(req: Visit, request: Request):
    """Public: count one visit that arrived through a campaign link. Stores a number per day, nothing about the visitor."""
    limiter.hit('visit:' + client_ip(request), 60, 3600)
    with core.db() as conn:
        code = known_code(conn, req.code)
        if code:
            conn.execute('''INSERT INTO campaign_visits(code,visit_day,visits) VALUES(?,?,1)
                            ON CONFLICT(code,visit_day) DO UPDATE SET visits=campaign_visits.visits+1''',
                         (code, time.strftime('%Y-%m-%d', time.localtime())))


# ---------------------------------------------------------------- console: campaigns

class CampaignRequest(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    kind: Literal['post', 'ad']
    platform: Platform
    status: Literal['planned', 'live', 'paused', 'ended'] = 'planned'
    # The page the tracked link opens, without the language: /, /frames, /art, /p/<slug> ...
    landing: str = Field(default='/', max_length=121)
    # Where the post or the ad itself can be seen (optional).
    post_url: str = Field(default='', max_length=400)
    starts_at: Optional[float] = None
    ends_at: Optional[float] = None
    budget_cents: int = Field(default=0, ge=0, le=1_000_000_000)
    spend_cents: int = Field(default=0, ge=0, le=1_000_000_000)
    notes: str = Field(default='', max_length=1000)
    # Only when creating: the code in the link. Empty: a short random one.
    code: str = Field(default='', max_length=32)


CAMPAIGN_FIELDS = ('name', 'kind', 'platform', 'status', 'landing', 'post_url', 'starts_at', 'ends_at', 'budget_cents', 'spend_cents', 'notes')
PAID_ORDERS = "('confirmed','shipped','delivered')"


def clean_campaign(req: CampaignRequest) -> dict:
    data = req.model_dump(include=set(CAMPAIGN_FIELDS))
    data = {key: data[key] for key in CAMPAIGN_FIELDS}
    for key in ('name', 'landing', 'post_url', 'notes'):
        data[key] = data[key].strip()
    if not data['name']:
        raise HTTPException(422, 'metadata_required')
    data['landing'] = data['landing'] or '/'
    if not LANDING.fullmatch(data['landing']):
        raise HTTPException(422, 'invalid_link')
    if data['post_url'] and not WEB_URL.fullmatch(data['post_url']):
        raise HTTPException(422, 'invalid_link')
    if data['starts_at'] is not None and data['ends_at'] is not None and data['ends_at'] <= data['starts_at']:
        raise HTTPException(422, 'invalid_time_range')
    return data


def campaign_out(conn, row, since_day: str) -> dict:
    code = row['code']
    visits = conn.execute('SELECT COALESCE(SUM(visits),0) FROM campaign_visits WHERE code=?', (code,)).fetchone()[0]
    recent = conn.execute('SELECT COALESCE(SUM(visits),0) FROM campaign_visits WHERE code=? AND visit_day>=?', (code, since_day)).fetchone()[0]
    signups = conn.execute('SELECT COUNT(*) FROM users WHERE ref_code=?', (code,)).fetchone()[0]
    orders = conn.execute(f'''SELECT COUNT(*) AS n, COALESCE(SUM(CASE WHEN status IN {PAID_ORDERS} THEN total_cents ELSE 0 END),0) AS revenue,
                                     COALESCE(SUM(CASE WHEN status IN {PAID_ORDERS} THEN 1 ELSE 0 END),0) AS paid
                              FROM store_orders WHERE ref_code=? AND status<>'cancelled' ''', (code,)).fetchone()
    return {**dict(row), 'visits': int(visits), 'visits_7d': int(recent), 'signups': signups, 'orders': orders['n'],
            'paid_orders': int(orders['paid']), 'revenue_cents': int(orders['revenue']),
            'cost_per_order_cents': round(row['spend_cents'] / orders['paid']) if orders['paid'] and row['spend_cents'] else None}


def get_campaign(conn, campaign_id: str):
    row = conn.execute('SELECT * FROM campaigns WHERE id=?', (campaign_id,)).fetchone()
    if not row:
        raise HTTPException(404, 'campaign_not_found')
    return row


def days_back(count: int, now: float) -> list:
    return [time.strftime('%Y-%m-%d', time.localtime(now - i * 86400)) for i in range(count - 1, -1, -1)]


@admin.get('/campaigns')
def campaigns(ctx: Ctx = Depends(platform_admin), kind: Literal['all', 'post', 'ad'] = 'all'):
    """Posts and ad placements with their results, newest first, plus totals and visits per day for the last two weeks."""
    now = time.time()
    days = days_back(TREND_DAYS, now)
    with core.db() as conn:
        sql, params = 'SELECT * FROM campaigns', []
        if kind != 'all':
            sql += ' WHERE kind=?'
            params.append(kind)
        items = [campaign_out(conn, r, days[-7]) for r in conn.execute(sql + ' ORDER BY created_at DESC LIMIT 500', params).fetchall()]
        per_day = {r['visit_day']: r['n'] for r in conn.execute(
            'SELECT visit_day, SUM(visits) AS n FROM campaign_visits WHERE visit_day>=? GROUP BY visit_day', (days[0],))}
        organic_users = conn.execute("SELECT COUNT(*) FROM users WHERE ref_code=''").fetchone()[0]
    totals = {key: sum(item[key] for item in items) for key in ('visits', 'signups', 'orders', 'paid_orders', 'revenue_cents', 'spend_cents', 'budget_cents')}
    return {'currency': 'CNY', 'items': items, 'totals': totals, 'organic_signups': organic_users,
            'trend': [{'day': day, 'visits': int(per_day.get(day, 0))} for day in days]}


@admin.post('/campaigns', status_code=201)
def create_campaign(req: CampaignRequest, ctx: Ctx = Depends(platform_admin)):
    data, now = clean_campaign(req), time.time()
    code = req.code.strip().lower()
    if code and not CODE.fullmatch(code):
        raise HTTPException(422, 'invalid_campaign_code')
    with core.db() as conn:
        conn.begin_immediate()
        if code and conn.execute('SELECT 1 FROM campaigns WHERE code=?', (code,)).fetchone():
            raise HTTPException(409, 'campaign_code_taken')
        while not code or conn.execute('SELECT 1 FROM campaigns WHERE code=?', (code,)).fetchone():
            code = secrets.token_hex(3)
        campaign_id = 'cmp_' + secrets.token_hex(8)
        conn.execute(f'''INSERT INTO campaigns(id,code,{",".join(data)},created_by,created_at,updated_at)
                         VALUES(?,?,{",".join("?" * len(data))},?,?,?)''', (campaign_id, code, *data.values(), ctx.user_id, now, now))
        platform_record(ctx, 'campaign.created', code, {'name': data['name'], 'kind': data['kind'], 'platform': data['platform']}, conn=conn)
        return campaign_out(conn, get_campaign(conn, campaign_id), days_back(7, now)[0])


@admin.put('/campaigns/{campaign_id}')
def update_campaign(campaign_id: str, req: CampaignRequest, ctx: Ctx = Depends(platform_admin)):
    """Change a campaign. Its code (and so its link) never changes, so results stay with it."""
    data, now = clean_campaign(req), time.time()
    with core.db() as conn:
        row = get_campaign(conn, campaign_id)
        conn.execute(f'UPDATE campaigns SET {",".join(f"{k}=?" for k in data)}, updated_at=? WHERE id=?', (*data.values(), now, campaign_id))
        platform_record(ctx, 'campaign.updated', row['code'], {'status': data['status'], 'spend_cents': data['spend_cents']}, conn=conn)
        return campaign_out(conn, get_campaign(conn, campaign_id), days_back(7, now)[0])


@admin.delete('/campaigns/{campaign_id}')
def delete_campaign(campaign_id: str, ctx: Ctx = Depends(platform_admin)):
    """Delete a campaign and its visit counts. Accounts and orders it brought keep their code but no longer show under a campaign."""
    with core.db() as conn:
        row = get_campaign(conn, campaign_id)
        conn.execute('DELETE FROM campaign_visits WHERE code=?', (row['code'],))
        conn.execute('DELETE FROM campaigns WHERE id=?', (campaign_id,))
        platform_record(ctx, 'campaign.deleted', row['code'], {'name': row['name']}, conn=conn)
    return {'status': 'deleted'}
