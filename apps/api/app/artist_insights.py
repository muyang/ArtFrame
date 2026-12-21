"""Artist insights and rights (/api/v1/artist/...) and royalty payouts for website admins (/api/v1/admin/royalties).

Usage
  Frames report each display span of a work as a playback event (agent >= 0.5 and browser frames). A span is one
  play; spans longer than five minutes arrive in parts, later parts marked `continues`. Display time is the sum of
  seconds. Artists only ever see aggregates - plays, hours, how many frames and spaces - never which ones.

Royalties
  Earning time is display time on frames in workspaces the artist is not a member of: showing your own work earns
  nothing. Earnings = earning hours x the platform rate (Website admin > Settings), in fen (1/100 CNY), rounded down.
  The current month is an estimate at today's rate. A month with anything to pay is closed into a statement GRACE after it ends, at the
  rate in force then; frames that were offline longer than GRACE have their late plays counted when received, so a
  closed month never changes. Administrators mark statements paid after paying offline.

Rights
  Per work: copyright owner, year and registration number, plus two permissions the artist controls - derivatives
  (owners may open the work in Creative studio) and public showcase (administrators may feature it on the homepage).
  The certificate records the file's SHA-256 with the upload, submission and publication times.
"""
from __future__ import annotations

import bisect
import csv
import io
import re
import secrets
import time
from datetime import datetime, timedelta
from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, Field

from . import config, regions
from . import main as core
from .artists import artist, log, own_work, own_work_out
from .auth import Ctx, platform_admin, platform_record

router = APIRouter(tags=['Artist portal'])
admin = APIRouter(tags=['Admin portal'])

GRACE = 3 * 86400
RANGES = (30, 90, 365)
PAYOUT_METHODS = ('bank', 'alipay', 'wechat', 'paypal', 'other')
PLAY_TIME = 'COALESCE(e.played_at, e.received_at)'
SPACE = 'COALESCE(e.workspace_id, d.workspace_id)'
OWN = f'EXISTS(SELECT 1 FROM memberships m WHERE m.workspace_id={SPACE} AND m.user_id=a.artist_user_id)'
PUBLISHED_WORK = "(a.workspace_id IS NULL AND a.rights<>'sandbox_commerce' AND ((a.source='demo' AND a.catalog_status<>'withdrawn') OR a.catalog_status='approved'))"
EVENTS = f'''FROM playback_events e JOIN artworks a ON a.id=e.artwork_id JOIN devices d ON d.id=e.device_id
             WHERE a.artist_user_id=? AND a.workspace_id IS NULL AND {PLAY_TIME}>=? AND {PLAY_TIME}<?'''


# ---------------------------------------------------------------- periods and totals

def period_of(ts: float) -> str:
    return datetime.fromtimestamp(ts).strftime('%Y-%m')


def period_bounds(period: str) -> tuple[float, float]:
    year, month = map(int, period.split('-'))
    return datetime(year, month, 1).timestamp(), datetime(year + (month == 12), month % 12 + 1, 1).timestamp()


def next_period(period: str) -> str:
    year, month = map(int, period.split('-'))
    return f'{year + (month == 12):04d}-{month % 12 + 1:02d}'


def earning(conn, artist_id: str, start: float, end: float) -> tuple[int, int]:
    """Plays and seconds on other people's frames in [start, end)."""
    row = conn.execute(f'SELECT COUNT(CASE WHEN e.continues=0 THEN 1 END), COALESCE(SUM(e.duration_seconds),0) {EVENTS} AND NOT {OWN}',
                       (artist_id, start, end)).fetchone()
    return int(row[0]), int(row[1])


def own_seconds(conn, artist_id: str, start: float, end: float) -> int:
    return int(conn.execute(f'SELECT COALESCE(SUM(e.duration_seconds),0) {EVENTS} AND {OWN}', (artist_id, start, end)).fetchone()[0])


def amount(seconds: int, rate: int) -> int:
    return seconds * rate // 3600


def sales(conn, artist_id: str, start: float, end: float) -> tuple[int, int]:
    """Editions sold in [start, end): how many, and the artist's share of them in fen."""
    row = conn.execute("""SELECT COUNT(*), COALESCE(SUM(artist_share_cents),0) FROM acquisitions
                          WHERE artist_user_id=? AND status='confirmed' AND decided_at>=? AND decided_at<?""", (artist_id, start, end)).fetchone()
    return int(row[0]), int(row[1])


def close_months(conn, artist_id: str, now: float, rate: int) -> None:
    """Turn every finished month (past its grace period) with earnings into a statement. Idempotent."""
    last = conn.execute('SELECT MAX(period) FROM royalty_statements WHERE artist_user_id=?', (artist_id,)).fetchone()[0]
    if last:
        period = next_period(last)
    else:
        first = conn.execute(f'''SELECT MIN({PLAY_TIME}) FROM playback_events e JOIN artworks a ON a.id=e.artwork_id
                                 WHERE a.artist_user_id=? AND a.workspace_id IS NULL''', (artist_id,)).fetchone()[0]
        sale = conn.execute("SELECT MIN(decided_at) FROM acquisitions WHERE artist_user_id=? AND status='confirmed'", (artist_id,)).fetchone()[0]
        first = min(t for t in (first, sale) if t is not None) if first is not None or sale is not None else None
        if first is None:
            return
        period = period_of(first)
    while True:
        start, end = period_bounds(period)
        if end + GRACE > now:
            return
        plays, seconds = earning(conn, artist_id, start, end)
        sold, share = sales(conn, artist_id, start, end)
        if amount(seconds, rate) + share:  # nothing to pay, no statement (Usage still shows the plays)
            conn.execute('''INSERT INTO royalty_statements(id,artist_user_id,period,plays,display_seconds,rate_cents_per_hour,amount_cents,
                                                           sales_count,sales_cents,status,closed_at)
                            VALUES(?,?,?,?,?,?,?,?,?,'closed',?) ON CONFLICT DO NOTHING''',
                         ('rs_' + secrets.token_hex(12), artist_id, period, plays, seconds, rate, amount(seconds, rate) + share, sold, share, now))
        period = next_period(period)


def open_periods(conn, artist_id: str, now: float) -> list[str]:
    """This month, and last month while it is still in its grace period."""
    current = period_of(now)
    previous = period_of(period_bounds(current)[0] - 1)
    periods = [current]
    if period_bounds(previous)[1] + GRACE > now and not conn.execute(
            'SELECT 1 FROM royalty_statements WHERE artist_user_id=? AND period=?', (artist_id, previous)).fetchone():
        periods.append(previous)
    return periods


# ---------------------------------------------------------------- usage analytics

def buckets(days: int, now: float) -> list[tuple[float, str]]:
    """Bucket starts with labels: daily for 30 days, weekly for 90, calendar months for a year."""
    today = datetime.fromtimestamp(now).replace(hour=0, minute=0, second=0, microsecond=0)
    if days == 30:
        return [((today - timedelta(days=29 - i)).timestamp(), (today - timedelta(days=29 - i)).strftime('%Y-%m-%d')) for i in range(30)]
    if days == 90:
        first = today - timedelta(days=7 * 12 + 6)
        return [((first + timedelta(days=7 * i)).timestamp(), (first + timedelta(days=7 * i)).strftime('%Y-%m-%d')) for i in range(13)]
    month = today.replace(day=1)
    starts = []
    for _ in range(12):
        starts.append(month)
        month = (month - timedelta(days=1)).replace(day=1)
    return [(m.timestamp(), m.strftime('%Y-%m')) for m in reversed(starts)]


def usage(conn, artist_id: str, days: int, now: float) -> dict:
    series = buckets(days, now)
    starts = [s for s, _ in series]
    points = [{'start': label, 'plays': 0, 'seconds': 0} for _, label in series]
    rows = conn.execute(f'''SELECT e.artwork_id, {PLAY_TIME} AS t, e.duration_seconds AS seconds, e.continues, e.device_id, {SPACE} AS workspace_id, {OWN} AS own
                            {EVENTS}''', (artist_id, starts[0], now + 60)).fetchall()
    works: dict[str, dict] = {}
    frames, spaces = set(), set()
    totals = {'plays': 0, 'seconds': 0, 'earning_seconds': 0}
    for row in rows:
        play = 0 if row['continues'] else 1
        point = points[max(0, bisect.bisect_right(starts, row['t']) - 1)]
        point['plays'] += play
        point['seconds'] += row['seconds']
        totals['plays'] += play
        totals['seconds'] += row['seconds']
        if not row['own']:
            totals['earning_seconds'] += row['seconds']
        frames.add(row['device_id'])
        spaces.add(row['workspace_id'])
        work = works.setdefault(row['artwork_id'], {'plays': 0, 'seconds': 0, 'frames': set(), 'last_played_at': 0})
        work['plays'] += play
        work['seconds'] += row['seconds']
        work['frames'].add(row['device_id'])
        work['last_played_at'] = max(work['last_played_at'], row['t'])
    grouped = lambda sql: {r[0]: r[1] for r in conn.execute(sql, (artist_id,))}
    playlists = grouped('''SELECT i.artwork_id, COUNT(DISTINCT i.playlist_id) FROM playlist_items i JOIN artworks a ON a.id=i.artwork_id
                           WHERE a.artist_user_id=? GROUP BY i.artwork_id''')
    favorites = grouped('''SELECT f.artwork_id, COUNT(*) FROM artwork_favorites f JOIN artworks a ON a.id=f.artwork_id
                           WHERE a.artist_user_id=? GROUP BY f.artwork_id''')
    showing = grouped('''SELECT d.current_artwork_id, COUNT(*) FROM devices d JOIN artworks a ON a.id=d.current_artwork_id
                         WHERE a.artist_user_id=? AND d.is_bound=1 GROUP BY d.current_artwork_id''')
    items = []
    for w in conn.execute('''SELECT id, title_zh, title_en, image_url, media_type, color, catalog_status, created_at FROM artworks
                             WHERE artist_user_id=? AND workspace_id IS NULL ORDER BY created_at DESC''', (artist_id,)):
        used = works.get(w['id'], {'plays': 0, 'seconds': 0, 'frames': set(), 'last_played_at': 0})
        items.append({**dict(w), 'plays': used['plays'], 'display_seconds': used['seconds'], 'frames': len(used['frames']),
                      'last_played_at': used['last_played_at'] or None, 'playlists': playlists.get(w['id'], 0),
                      'favorites': favorites.get(w['id'], 0), 'showing_now': showing.get(w['id'], 0)})
    items.sort(key=lambda i: (-i['display_seconds'], -i['plays'], i['title_en']))
    return {'days': days, 'granularity': {30: 'day', 90: 'week', 365: 'month'}[days], 'series': points,
            'totals': {'plays': totals['plays'], 'display_seconds': totals['seconds'], 'earning_seconds': totals['earning_seconds'],
                       'frames': len(frames), 'spaces': len(spaces), 'showing_now': sum(showing.values()),
                       'favorites': sum(favorites.values()), 'playlists': sum(playlists.values())},
            'works': items}


def check_days(days: int) -> int:
    if days not in RANGES:
        raise HTTPException(422, 'invalid_range')
    return days


@router.get('/analytics')
def analytics(days: int = 30, ctx: Ctx = Depends(artist)):
    """How often and how long the artist's works were shown. Aggregates only: no frame, owner or workspace details."""
    check_days(days)
    with core.db() as conn:
        return usage(conn, ctx.user_id, days, time.time())


def csv_response(header: list, rows: list, filename: str) -> Response:
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(header)
    writer.writerows(rows)
    return Response('﻿' + out.getvalue(), media_type='text/csv; charset=utf-8',
                    headers={'Content-Disposition': f'attachment; filename="{filename}"'})


@router.get('/analytics.csv')
def analytics_csv(days: int = 30, ctx: Ctx = Depends(artist)):
    check_days(days)
    with core.db() as conn:
        data = usage(conn, ctx.user_id, days, time.time())
    utc = lambda ts: datetime.utcfromtimestamp(ts).strftime('%Y-%m-%d %H:%M') if ts else ''
    rows = [[w['id'], w['title_zh'], w['title_en'], w['catalog_status'], w['plays'], round(w['display_seconds'] / 3600, 2), w['frames'],
             w['playlists'], w['favorites'], utc(w['last_played_at'])] for w in data['works']]
    return csv_response(['work_id', 'title_zh', 'title_en', 'status', 'plays', 'display_hours', 'frames', 'playlists', 'favorites', 'last_played_utc'],
                        rows, f'artframe-usage-{days}d.csv')


# ---------------------------------------------------------------- audience: what members' walls look like
#
# For creating, not for tracking anyone: the formats of the frames in members' homes, what is shown most across the
# whole catalogue, and when frames are on. Platform-wide aggregates, never a home, a frame or a person; a figure is
# left out while fewer homes than `insight_min_homes` are behind it.

RATIOS = {'16:9': 16 / 9, '3:2': 3 / 2, '4:3': 4 / 3, '1:1': 1.0}


def format_of(width: int, height: int) -> str:
    """The frame format a picture is closest to, e.g. '4:3 portrait'; a square has no orientation."""
    if not width or not height:
        return '16:9 landscape'
    ratio = max(width, height) / min(width, height)
    name = min(RATIOS, key=lambda key: abs(RATIOS[key] - ratio))
    return '1:1' if name == '1:1' else f"{name} {'landscape' if width >= height else 'portrait'}"


def frame_format(aspect: str, orientation: str) -> str:
    return '1:1' if aspect == '1:1' else f"{aspect if aspect in RATIOS else '16:9'} {orientation if orientation in ('landscape', 'portrait') else 'landscape'}"


def share_list(counts: dict) -> list:
    total = sum(counts.values())
    return [{'key': key, 'count': value, 'share': round(value * 100 / total) if total else 0}
            for key, value in sorted(counts.items(), key=lambda item: (-item[1], item[0]))]


def audience(conn, artist_id: str, days: int, now: float) -> dict:
    floor, since = config.settings.insight_min_homes, now - days * 86400
    frames = conn.execute("SELECT aspect, orientation, workspace_id FROM devices WHERE is_bound=1 AND model<>?", (core.BROWSER_MODEL,)).fetchall()
    homes = len({f['workspace_id'] for f in frames})
    enough = homes >= floor
    formats: dict = {}
    for f in frames:
        key = frame_format(f['aspect'], f['orientation'])
        formats[key] = formats.get(key, 0) + 1
    supply: dict = {}
    for w in conn.execute(f"SELECT a.width, a.height FROM artworks a WHERE {PUBLISHED_WORK} AND a.media_type='image'"):
        key = format_of(w['width'], w['height'])
        supply[key] = supply.get(key, 0) + 1
    mine: dict = {}
    for w in conn.execute("SELECT width, height FROM artworks WHERE artist_user_id=? AND workspace_id IS NULL AND catalog_status='approved' AND media_type='image'", (artist_id,)):
        key = format_of(w['width'], w['height'])
        mine[key] = mine.get(key, 0) + 1
    frame_shares, supply_total = share_list(formats), sum(supply.values())
    for item in frame_shares:
        item['catalogue_share'] = round(supply.get(item['key'], 0) * 100 / supply_total) if supply_total else 0
        item['your_works'] = mine.get(item['key'], 0)
    # What members show most, by subject: display time on frames across the whole catalogue.
    categories, hours, played_homes = {}, [0] * 24, set()
    for r in conn.execute(f"""SELECT a.category, e.duration_seconds AS seconds, {PLAY_TIME} AS t, {SPACE} AS workspace_id
                              FROM playback_events e JOIN artworks a ON a.id=e.artwork_id JOIN devices d ON d.id=e.device_id
                              WHERE a.workspace_id IS NULL AND {PLAY_TIME}>=?""", (since,)):
        categories[r['category']] = categories.get(r['category'], 0) + r['seconds']
        hours[datetime.fromtimestamp(r['t']).hour] += r['seconds']
        played_homes.add(r['workspace_id'])
    favourites = {r[0]: r[1] for r in conn.execute("""SELECT a.category, COUNT(*) FROM artwork_favorites f JOIN artworks a ON a.id=f.artwork_id
                                                      WHERE a.workspace_id IS NULL GROUP BY a.category""")}
    shown = len(played_homes) >= floor
    ranked = [{'key': key, 'display_seconds': int(value), 'favorites': favourites.get(key, 0),
               'share': round(value * 100 / sum(categories.values())) if sum(categories.values()) else 0}
              for key, value in sorted(categories.items(), key=lambda item: -item[1])]
    peak = sum(hours)
    return {'days': days, 'min_homes': floor,
            'frames': {'available': enough, 'total': len(frames) if enough else 0, 'formats': frame_shares if enough else []},
            'subjects': {'available': shown, 'items': ranked if shown else []},
            'hours': {'available': shown, 'items': [round(h * 100 / peak) if peak else 0 for h in hours] if shown else []}}


@router.get('/audience')
def audience_report(days: int = 90, ctx: Ctx = Depends(artist)):
    """What members' frames look like and what they show most: frame formats (against how much of the catalogue and of
    your own works fits each), subjects ranked by display time, and the hours of the day frames are on."""
    check_days(days)
    with core.db() as conn:
        return audience(conn, ctx.user_id, days, time.time())


# ---------------------------------------------------------------- earnings and payout details

def mask(account: str) -> str:
    return ('•••• ' + account[-4:]) if len(account) > 4 else ('••••' if account else '')


def payout_out(row) -> dict:
    complete = bool(row['payout_name'] and row['payout_method'] and row['payout_account'])
    return {'name': row['payout_name'], 'method': row['payout_method'], 'account_masked': mask(row['payout_account']), 'complete': complete}


STATEMENT_COLUMNS = 'id, period, plays, display_seconds, rate_cents_per_hour, amount_cents, sales_count, sales_cents, status, closed_at, paid_at, paid_reference'


@router.get('/earnings')
def earnings(ctx: Ctx = Depends(artist)):
    """Live estimates for open months, closed monthly statements, balances and payout details."""
    now, rate = time.time(), config.settings.royalty_rate
    with core.db() as conn:
        close_months(conn, ctx.user_id, now, rate)
        estimates = []
        for period in open_periods(conn, ctx.user_id, now):
            start, end = period_bounds(period)
            plays, seconds = earning(conn, ctx.user_id, start, end)
            sold, share = sales(conn, ctx.user_id, start, end)
            estimates.append({'period': period, 'plays': plays, 'display_seconds': seconds, 'own_seconds': own_seconds(conn, ctx.user_id, start, end),
                              'amount_cents': amount(seconds, rate) + share, 'sales_count': sold, 'sales_cents': share, 'closes_at': end + GRACE})
        statements = [dict(r) for r in conn.execute(f'SELECT {STATEMENT_COLUMNS} FROM royalty_statements WHERE artist_user_id=? ORDER BY period DESC',
                                                    (ctx.user_id,))]
        profile = conn.execute('SELECT payout_name, payout_method, payout_account FROM artist_profiles WHERE user_id=?', (ctx.user_id,)).fetchone()
        country = conn.execute('SELECT country FROM users WHERE id=?', (ctx.user_id,)).fetchone()['country']
    unpaid = sum(s['amount_cents'] for s in statements if s['status'] == 'closed')
    paid = sum(s['amount_cents'] for s in statements if s['status'] == 'paid')
    return {'currency': 'CNY', 'display': regions.display(country), 'edition_share_percent': config.settings.edition_share,
            'rate_cents_per_hour': rate, 'grace_days': GRACE // 86400, 'open': estimates, 'statements': statements,
            'unpaid_cents': unpaid, 'paid_cents': paid, 'lifetime_cents': unpaid + paid + sum(e['amount_cents'] for e in estimates),
            'payout': payout_out(profile)}


@router.get('/earnings/{period}')
def earnings_breakdown(period: str, ctx: Ctx = Depends(artist)):
    """Per-work earnings for one month: the statement's rate when closed, today's rate while open."""
    if not re.fullmatch(r'20\d\d-(0[1-9]|1[0-2])', period):
        raise HTTPException(404, 'statement_not_found')
    start, end = period_bounds(period)
    with core.db() as conn:
        statement = conn.execute(f'SELECT {STATEMENT_COLUMNS} FROM royalty_statements WHERE artist_user_id=? AND period=?', (ctx.user_id, period)).fetchone()
        rate = statement['rate_cents_per_hour'] if statement else config.settings.royalty_rate
        rows = conn.execute(f'''SELECT a.id, a.title_zh, a.title_en, a.image_url, a.media_type, a.color,
                                       COUNT(CASE WHEN e.continues=0 THEN 1 END) AS plays, SUM(e.duration_seconds) AS seconds
                                {EVENTS} AND NOT {OWN} GROUP BY a.id, a.title_zh, a.title_en, a.image_url, a.media_type, a.color
                                ORDER BY seconds DESC''', (ctx.user_id, start, end)).fetchall()
        own = own_seconds(conn, ctx.user_id, start, end)
        sold = [dict(r) for r in conn.execute("""SELECT artwork_id, title_zh, title_en, edition_no, edition_size, price_cents, artist_share_cents, decided_at
                                                 FROM acquisitions WHERE artist_user_id=? AND status='confirmed' AND decided_at>=? AND decided_at<?
                                                 ORDER BY decided_at""", (ctx.user_id, start, end))]
    return {'period': period, 'sales': sold, 'status': statement['status'] if statement else 'open', 'rate_cents_per_hour': rate, 'own_seconds': own,
            'statement': dict(statement) if statement else None,
            'works': [{'id': r['id'], 'title_zh': r['title_zh'], 'title_en': r['title_en'], 'image_url': r['image_url'], 'media_type': r['media_type'],
                       'color': r['color'], 'plays': r['plays'], 'display_seconds': int(r['seconds']), 'amount_cents': amount(int(r['seconds']), rate)}
                      for r in rows]}


class PayoutRequest(BaseModel):
    name: str = Field(max_length=80)
    method: Literal['bank', 'alipay', 'wechat', 'paypal', 'other']
    account: str = Field(max_length=64)


@router.put('/payout')
def update_payout(req: PayoutRequest, ctx: Ctx = Depends(artist)):
    """Where the platform sends royalties. Shown back masked; only website administrators see the full account."""
    name, account = req.name.strip(), re.sub(r'\s+', ' ', req.account.strip())
    if not name or not account:
        raise HTTPException(422, 'payout_incomplete')
    with core.db() as conn:
        conn.execute('UPDATE artist_profiles SET payout_name=?, payout_method=?, payout_account=?, updated_at=? WHERE user_id=?',
                     (name, req.method, account, time.time(), ctx.user_id))
        log(conn, ctx, 'artist.payout_updated', ctx.user_id, {'method': req.method})
        return payout_out(conn.execute('SELECT payout_name, payout_method, payout_account FROM artist_profiles WHERE user_id=?', (ctx.user_id,)).fetchone())


# ---------------------------------------------------------------- rights and certificates

class RightsRequest(BaseModel):
    copyright_owner: str = Field(default='', max_length=120)
    copyright_year: Optional[int] = Field(default=None, ge=1000)
    copyright_reg: str = Field(default='', max_length=80)
    allow_derivatives: bool = False
    allow_showcase: bool = False
    # May a frame of another shape trim the edges to fill its screen? Off: the work is always shown whole, with a mat.
    allow_crop: bool = False
    # The focal point a crop keeps in view, in percent from the left and from the top.
    focus_x: int = Field(default=50, ge=0, le=100)
    focus_y: int = Field(default=50, ge=0, le=100)
    # May a frame move slowly across the still picture (a "living picture")? None: leave as it is.
    allow_motion: Optional[bool] = None


@router.put('/works/{artwork_id}/rights')
def update_rights(artwork_id: str, req: RightsRequest, ctx: Ctx = Depends(artist)):
    """Copyright details and the permissions the artist grants. Revoking showcase takes the work off the homepage at once."""
    if req.copyright_year and req.copyright_year > datetime.now().year:
        raise HTTPException(422, 'invalid_year')
    with core.db() as conn:
        own_work(conn, ctx, artwork_id)
        conn.execute('''UPDATE artworks SET copyright_owner=?, copyright_year=?, copyright_reg=?, allow_derivatives=?, allow_showcase=?,
                        allow_crop=?, focus_x=?, focus_y=?, allow_motion=COALESCE(?, allow_motion), featured=CASE WHEN ?=1 THEN featured ELSE 0 END WHERE id=?''',
                     (req.copyright_owner.strip(), req.copyright_year, req.copyright_reg.strip(), int(req.allow_derivatives),
                      int(req.allow_showcase), int(req.allow_crop), req.focus_x, req.focus_y,
                      None if req.allow_motion is None else int(req.allow_motion), int(req.allow_showcase), artwork_id))
        log(conn, ctx, 'artist.rights_updated', artwork_id, {'allow_derivatives': req.allow_derivatives, 'allow_showcase': req.allow_showcase,
                                                              'allow_crop': req.allow_crop})
        return own_work_out(conn, ctx, artwork_id)


HISTORY_ACTIONS = {
    'artist.work_uploaded': 'uploaded', 'artist.work_submitted': 'submitted', 'artist.work_withdrawn': 'withdrawn',
    'artist.work_edited': 'edited', 'artist.rights_updated': 'rights_updated', 'catalog.approved': 'approved',
    'artist.withdrawal_requested': 'withdrawal_requested', 'artist.withdrawal_cancelled': 'withdrawal_cancelled',
    'artist.edition_updated': 'edition_updated',
    'catalog.rejected': 'rejected', 'catalog.unpublished': 'unpublished', 'catalog.batch_publish': 'approved',
    'catalog.batch_unpublish': 'unpublished', 'catalog.batch_feature': 'featured', 'catalog.batch_unfeature': 'unfeatured',
    'catalog.edited': 'edited',
}


@router.get('/works/{artwork_id}/certificate')
def certificate(artwork_id: str, ctx: Ctx = Depends(artist)):
    """A record of authorship on this platform: file fingerprint, key dates and the work's history (no reviewer identities)."""
    with core.db() as conn:
        row = own_work(conn, ctx, artwork_id)
        display_name = conn.execute('SELECT display_name FROM artist_profiles WHERE user_id=?', (ctx.user_id,)).fetchone()['display_name']
        history = [{'event': HISTORY_ACTIONS[r['action']], 'at': r['created_at']} for r in conn.execute(
            'SELECT action, created_at FROM audit_log WHERE target=? ORDER BY created_at', (artwork_id,)) if r['action'] in HISTORY_ACTIONS]
    return {'certificate_no': 'AF-' + artwork_id.removeprefix('art_')[:12].upper(), 'work_id': artwork_id,
            'title_zh': row['title_zh'], 'title_en': row['title_en'], 'artist': display_name,
            'copyright_owner': row['copyright_owner'] or display_name, 'copyright_year': row['copyright_year'], 'copyright_reg': row['copyright_reg'],
            'media_type': row['media_type'], 'width': row['width'], 'height': row['height'], 'sha256': row['checksum'], 'image_url': row['image_url'],
            'uploaded_at': row['created_at'], 'submitted_at': row['submitted_at'],
            'published_at': row['reviewed_at'] if row['catalog_status'] == 'approved' else None, 'status': row['catalog_status'],
            'allow_derivatives': bool(row['allow_derivatives']), 'allow_showcase': bool(row['allow_showcase']),
            'ai_use': row['ai_use'], 'ai_note': row['ai_note'],
            'history': history, 'issued_at': time.time(), 'issuer': 'Miowl ArtFrame'}


# ---------------------------------------------------------------- website admin: royalty payouts

def close_all(conn, now: float, rate: int) -> None:
    for (artist_id,) in conn.execute('''SELECT DISTINCT a.artist_user_id FROM playback_events e JOIN artworks a ON a.id=e.artwork_id
                                        WHERE a.artist_user_id IS NOT NULL AND a.workspace_id IS NULL''').fetchall():
        close_months(conn, artist_id, now, rate)


ADMIN_STATEMENTS = f'''SELECT s.{STATEMENT_COLUMNS.replace(', ', ', s.')}, s.artist_user_id, p.display_name, u.email,
                              p.payout_name, p.payout_method, p.payout_account
                       FROM royalty_statements s JOIN artist_profiles p ON p.user_id=s.artist_user_id JOIN users u ON u.id=s.artist_user_id'''


def admin_statements(conn, status: str, q: str) -> list[dict]:
    where, params = ' WHERE 1=1', []
    if status != 'all':
        where += ' AND s.status=?'
        params.append('closed' if status == 'unpaid' else 'paid')
    if q.strip():
        where += ' AND (LOWER(p.display_name) LIKE ? OR LOWER(u.email) LIKE ? OR s.period=?)'
        params += [f'%{q.strip().lower()}%'] * 2 + [q.strip()]
    return [dict(r) for r in conn.execute(ADMIN_STATEMENTS + where + ' ORDER BY s.period DESC, p.display_name LIMIT 1000', params)]


@admin.get('/royalties')
def royalties(ctx: Ctx = Depends(platform_admin), status: Literal['unpaid', 'paid', 'all'] = 'unpaid', q: str = ''):
    """Monthly statements to pay, with each artist's payout details. Finished months are closed first."""
    now, rate = time.time(), config.settings.royalty_rate
    with core.db() as conn:
        close_all(conn, now, rate)
        totals = {r['status']: {'count': r['n'], 'amount_cents': int(r['total'] or 0)} for r in conn.execute(
            'SELECT status, COUNT(*) AS n, SUM(amount_cents) AS total FROM royalty_statements GROUP BY status')}
        start = period_bounds(period_of(now))[0]
        accruing = conn.execute(f'''SELECT COALESCE(SUM(e.duration_seconds),0) FROM playback_events e JOIN artworks a ON a.id=e.artwork_id
                                    JOIN devices d ON d.id=e.device_id WHERE a.artist_user_id IS NOT NULL AND a.workspace_id IS NULL
                                    AND {PLAY_TIME}>=? AND NOT {OWN}''', (start,)).fetchone()[0]
        items = admin_statements(conn, status, q)
    return {'currency': 'CNY', 'rate_cents_per_hour': rate, 'unpaid': totals.get('closed', {'count': 0, 'amount_cents': 0}),
            'paid': totals.get('paid', {'count': 0, 'amount_cents': 0}), 'accruing_cents': amount(int(accruing), rate), 'items': items}


class PaidRequest(BaseModel):
    reference: str = Field(min_length=1, max_length=120)


@admin.post('/royalties/{statement_id}/paid')
def mark_paid(statement_id: str, req: PaidRequest, ctx: Ctx = Depends(platform_admin)):
    """Record that the statement was paid (bank transfer number, Alipay order, ...). The artist sees the reference."""
    reference = req.reference.strip()
    if not reference:
        raise HTTPException(422, 'reference_required')
    with core.db() as conn:
        row = conn.execute('SELECT * FROM royalty_statements WHERE id=?', (statement_id,)).fetchone()
        if not row:
            raise HTTPException(404, 'statement_not_found')
        if row['status'] == 'paid':
            raise HTTPException(409, 'already_paid')
        conn.execute("UPDATE royalty_statements SET status='paid', paid_at=?, paid_by=?, paid_reference=? WHERE id=? AND status='closed'",
                     (time.time(), ctx.user_id, reference, statement_id))
        platform_record(ctx, 'royalty.paid', statement_id, {'artist': row['artist_user_id'], 'period': row['period'],
                                                             'amount_cents': row['amount_cents']}, conn=conn)
        return dict(conn.execute(ADMIN_STATEMENTS + ' WHERE s.id=?', (statement_id,)).fetchone())


@admin.get('/royalties.csv')
def royalties_csv(ctx: Ctx = Depends(platform_admin), status: Literal['unpaid', 'paid', 'all'] = 'unpaid', q: str = ''):
    now, rate = time.time(), config.settings.royalty_rate
    with core.db() as conn:
        close_all(conn, now, rate)
        items = admin_statements(conn, status, q)
        platform_record(ctx, 'royalty.exported', status, {'rows': len(items)}, conn=conn)
    rows = [[s['period'], s['display_name'], s['email'], s['plays'], round(s['display_seconds'] / 3600, 2), s['rate_cents_per_hour'],
             f"{s['amount_cents'] / 100:.2f}", s['status'], s['payout_name'], s['payout_method'], s['payout_account'], s['paid_reference']] for s in items]
    return csv_response(['period', 'artist', 'email', 'plays', 'display_hours', 'rate_fen_per_hour', 'amount_cny', 'status',
                         'payee', 'method', 'account', 'paid_reference'], rows, f'artframe-royalties-{status}.csv')
