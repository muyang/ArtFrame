"""AI Studio: the creator plan, manual subscriptions and the artist-lab quota ledger.

Free creators get three image previews per calendar month (UTC) and no video. An active Studio
subscription gets the plan's image and video allowance for its 30-day period. A usage row is reserved
when a job is created, becomes consumed when the provider succeeds, and is refunded when the job fails
or is cancelled before it runs. A failed job therefore does not spend quota.
"""
from __future__ import annotations

import csv
import io
import secrets
import time
from datetime import datetime, timezone
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel, Field

from . import billing, studio_ai, video_ai
from . import main as core
from .auth import Ctx, platform_admin, platform_record

admin = APIRouter(tags=['Admin portal'])

FREE = 'free'
STUDIO = 'studio'
FREE_IMAGES = 3
FREE_VIDEO_SECONDS = 0
DAY = 86400


def month_bounds(now: float) -> tuple:
    """UTC calendar month boundaries for the free preview quota."""
    current = datetime.fromtimestamp(now, tz=timezone.utc)
    start = datetime(current.year, current.month, 1, tzinfo=timezone.utc)
    if current.month == 12:
        end = datetime(current.year + 1, 1, 1, tzinfo=timezone.utc)
    else:
        end = datetime(current.year, current.month + 1, 1, tzinfo=timezone.utc)
    return start.timestamp(), end.timestamp()


def expire_stale(conn, now: Optional[float] = None, user_id: Optional[str] = None) -> None:
    now = time.time() if now is None else now
    if user_id:
        conn.execute("UPDATE ai_subscriptions SET status='expired', updated_at=? WHERE user_id=? AND status='active' AND period_end<=?",
                     (now, user_id, now))
    else:
        conn.execute("UPDATE ai_subscriptions SET status='expired', updated_at=? WHERE status='active' AND period_end<=?", (now, now))


def active_subscription(conn, user_id: str, now: Optional[float] = None):
    now = time.time() if now is None else now
    return conn.execute('''SELECT s.*, p.name_zh AS plan_name_zh, p.name_en AS plan_name_en, p.price_cents, p.currency,
                                  p.images, p.video_seconds, p.days
                           FROM ai_subscriptions s JOIN ai_plans p ON p.code=s.plan_code
                           WHERE s.user_id=? AND s.status='active' AND s.period_start<=? AND s.period_end>?
                           ORDER BY s.period_end DESC LIMIT 1''', (user_id, now, now)).fetchone()


def _usage(conn, user_id: str, subscription_id: Optional[str], start: float, end: float) -> tuple:
    if subscription_id:
        row = conn.execute('''SELECT COALESCE(SUM(image_units),0) AS images, COALESCE(SUM(video_seconds),0) AS seconds
                              FROM ai_usage WHERE user_id=? AND subscription_id=? AND status IN ('reserved','consumed')''',
                           (user_id, subscription_id)).fetchone()
    else:
        row = conn.execute('''SELECT COALESCE(SUM(image_units),0) AS images, COALESCE(SUM(video_seconds),0) AS seconds
                              FROM ai_usage WHERE user_id=? AND plan_code='free' AND status IN ('reserved','consumed')
                                AND created_at>=? AND created_at<?''', (user_id, start, end)).fetchone()
    return int(row['images']), int(row['seconds'])


def quota_snapshot(conn, user_id: str, now: Optional[float] = None) -> dict:
    """What the creator can still make in the current free month or Studio period."""
    now = time.time() if now is None else now
    subscription = active_subscription(conn, user_id, now)
    if subscription:
        images_used, seconds_used = _usage(conn, user_id, subscription['id'], subscription['period_start'], subscription['period_end'])
        images_limit, seconds_limit = int(subscription['images']), int(subscription['video_seconds'])
        return {'plan_code': STUDIO, 'plan_name_zh': subscription['plan_name_zh'], 'plan_name_en': subscription['plan_name_en'],
                'images': {'limit': images_limit, 'used': images_used, 'remaining': max(0, images_limit - images_used)},
                'video_seconds': {'limit': seconds_limit, 'used': seconds_used, 'remaining': max(0, seconds_limit - seconds_used)},
                'period_start': subscription['period_start'], 'period_end': subscription['period_end'],
                'subscription_id': subscription['id'], 'price_cents': int(subscription['price_cents']), 'currency': subscription['currency']}
    start, end = month_bounds(now)
    images_used, seconds_used = _usage(conn, user_id, None, start, end)
    return {'plan_code': FREE, 'plan_name_zh': '免费预览', 'plan_name_en': 'Free preview',
            'images': {'limit': FREE_IMAGES, 'used': images_used, 'remaining': max(0, FREE_IMAGES - images_used)},
            'video_seconds': {'limit': FREE_VIDEO_SECONDS, 'used': seconds_used, 'remaining': max(0, FREE_VIDEO_SECONDS - seconds_used)},
            'period_start': start, 'period_end': end, 'subscription_id': None, 'price_cents': 0, 'currency': 'CNY'}


def reserve_quota(conn, user_id: str, job_id: str, kind: str, units: int, now: Optional[float] = None) -> dict:
    """Reserve one image or video-seconds for a job; raise 402 instead of overspending."""
    now = time.time() if now is None else now
    quota = quota_snapshot(conn, user_id, now)
    if kind == 'video':
        if quota['plan_code'] != STUDIO:
            raise HTTPException(402, 'aiPlanRequired')
        if quota['video_seconds']['remaining'] < units:
            raise HTTPException(402, 'aiQuotaExhausted')
        image_units, video_seconds = 0, units
    else:
        if quota['images']['remaining'] < 1:
            raise HTTPException(402, 'aiQuotaExhausted')
        image_units, video_seconds = 1, 0
    rate = (video_ai.settings() if kind == 'video' else studio_ai.settings()).get('cost_cents')
    cost_cents = int(rate) * units if rate is not None else None
    conn.execute('''INSERT INTO ai_usage(id,user_id,job_id,plan_code,subscription_id,kind,image_units,video_seconds,status,cost_cents,created_at,updated_at)
                    VALUES(?,?,?,?,?,?,?,?,?,?,?,?)''',
                 ('aiu_' + secrets.token_hex(12), user_id, job_id, quota['plan_code'], quota['subscription_id'], kind,
                  image_units, video_seconds, 'reserved', cost_cents, now, now))
    return quota


def mark_usage(conn, job_id: str, status: str, now: Optional[float] = None) -> int:
    """Move one reserved job to consumed/refunded. Jobs outside the quota ledger (member studio) are untouched."""
    now = time.time() if now is None else now
    return conn.execute("UPDATE ai_usage SET status=?, updated_at=? WHERE job_id=? AND status='reserved'",
                        (status, now, job_id)).rowcount


def paid_creator_count(conn, now: Optional[float] = None) -> int:
    now = time.time() if now is None else now
    return int(conn.execute('''SELECT COUNT(DISTINCT s.user_id) FROM ai_subscriptions s
                               JOIN ai_usage u ON u.subscription_id=s.id AND u.status='consumed'
                               JOIN artist_profiles p ON p.user_id=s.user_id AND p.status='active'
                               JOIN users x ON x.id=s.user_id AND x.disabled=0
                               WHERE s.status='active' AND s.period_start<=? AND s.period_end>?''', (now, now)).fetchone()[0])


def active_creator_count(conn, now: Optional[float] = None) -> int:
    now = time.time() if now is None else now
    return int(conn.execute('''SELECT COUNT(DISTINCT s.user_id) FROM ai_subscriptions s
                               JOIN artist_profiles p ON p.user_id=s.user_id AND p.status='active'
                               JOIN users x ON x.id=s.user_id AND x.disabled=0
                               WHERE s.status='active' AND s.period_start<=? AND s.period_end>?''', (now, now)).fetchone()[0])


def studio_plan(conn):
    return conn.execute("SELECT * FROM ai_plans WHERE code=? AND active=1", (STUDIO,)).fetchone()


def _cost_lookup(conn) -> tuple[dict, dict]:
    """Cumulative AI Studio receipts and consumed provider-cost estimates, per creator.

    Receipts are paid product=ai orders (no AI refunds exist yet); costs come from usage rows reserved with a
    configured unit rate. A NULL cost on a consumed row means the estimate is incomplete.
    """
    revenue = {row['owner_id']: int(row['cents']) for row in conn.execute(
        """SELECT owner_id, COALESCE(SUM(amount_cents),0) AS cents FROM billing_orders
           WHERE product='ai' AND owner_type='user' AND status='paid' GROUP BY owner_id""")}
    costs = {}
    for row in conn.execute("""SELECT user_id, COALESCE(SUM(cost_cents),0) AS cents,
                                      SUM(CASE WHEN cost_cents IS NULL THEN 1 ELSE 0 END) AS unpriced,
                                      COALESCE(SUM(CASE WHEN kind='image' THEN image_units ELSE 0 END),0) AS images,
                                      COALESCE(SUM(CASE WHEN kind='video' THEN video_seconds ELSE 0 END),0) AS seconds
                               FROM ai_usage WHERE status='consumed' GROUP BY user_id"""):
        costs[row['user_id']] = {'provider_cost_cents': int(row['cents']), 'unpriced_usage': bool(row['unpriced']),
                                 'consumed_images': int(row['images']), 'consumed_video_seconds': int(row['seconds'])}
    return revenue, costs


def _job_lookup(conn) -> dict:
    """Job outcomes per creator (queued/running are active; cancelled is separate from failed)."""
    jobs = {}
    for row in conn.execute("SELECT user_id, status, COUNT(*) AS jobs FROM studio_jobs WHERE user_id IS NOT NULL GROUP BY user_id, status"):
        jobs.setdefault(row['user_id'], {})[row['status']] = int(row['jobs'])
    return jobs


def _jobs_for(user_id: str, jobs: dict) -> dict:
    counts = jobs.get(user_id, {})
    succeeded, failed, cancelled = counts.get('succeeded', 0), counts.get('failed', 0), counts.get('cancelled', 0)
    active = counts.get('queued', 0) + counts.get('running', 0)
    finished = succeeded + failed
    return {'succeeded': succeeded, 'failed': failed, 'cancelled': cancelled, 'active': active,
            'failure_rate': (failed / finished) if finished else None}


def _costs_for(user_id: str, revenue: dict, costs: dict) -> dict:
    received = int(revenue.get(user_id, 0))
    cost = costs.get(user_id) or {}
    spent = int(cost.get('provider_cost_cents', 0))
    return {'revenue_cents': received, 'provider_cost_cents': spent, 'gross_margin_cents': received - spent,
            'unpriced_usage': bool(cost.get('unpriced_usage', False)),
            'consumed_images': int(cost.get('consumed_images', 0)),
            'consumed_video_seconds': int(cost.get('consumed_video_seconds', 0))}


class ActivateStudioRequest(BaseModel):
    payment_reference: str = Field(min_length=1, max_length=120)


@admin.get('/ai-studio')
def list_ai_studio(ctx: Ctx = Depends(platform_admin)):
    now = time.time()
    with core.db() as conn:
        expire_stale(conn, now)
        artists = conn.execute('''SELECT p.user_id, p.display_name, p.status AS artist_status, u.email, u.name, u.disabled
                                  FROM artist_profiles p JOIN users u ON u.id=p.user_id
                                  ORDER BY LOWER(p.display_name), u.email LIMIT 500''').fetchall()
        items = []
        for artist in artists:
            items.append({'user_id': artist['user_id'], 'display_name': artist['display_name'], 'email': artist['email'],
                          'name': artist['name'], 'artist_status': artist['artist_status'], 'disabled': bool(artist['disabled']),
                          'quota': quota_snapshot(conn, artist['user_id'], now)})
        revenue, costs = _cost_lookup(conn)
        jobs = _job_lookup(conn)
        for item in items:
            item['costs'] = _costs_for(item['user_id'], revenue, costs)
            item['jobs'] = _jobs_for(item['user_id'], jobs)
        plan = studio_plan(conn)
        counts = {'active': active_creator_count(conn, now), 'paid_creators': paid_creator_count(conn, now)}
        video = video_ai.settings()
        image = studio_ai.settings()
        job_totals = {'succeeded': 0, 'failed': 0, 'cancelled': 0, 'active': 0}
        for user_jobs in jobs.values():
            job_totals['succeeded'] += int(user_jobs.get('succeeded', 0))
            job_totals['failed'] += int(user_jobs.get('failed', 0))
            job_totals['cancelled'] += int(user_jobs.get('cancelled', 0))
            job_totals['active'] += int(user_jobs.get('queued', 0)) + int(user_jobs.get('running', 0))
        job_totals['failure_rate'] = (job_totals['failed'] / (job_totals['succeeded'] + job_totals['failed'])
                                     if job_totals['succeeded'] + job_totals['failed'] else None)
    return {'items': items, 'counts': counts, 'jobs': job_totals,
            'plan': ({'code': plan['code'], 'name_zh': plan['name_zh'], 'name_en': plan['name_en'], 'price_cents': plan['price_cents'],
                      'currency': plan['currency'], 'images': plan['images'], 'video_seconds': plan['video_seconds'], 'days': plan['days']}
                     if plan else None),
            'services': {'image_configured': bool(studio_ai.api_key()), 'video_configured': bool(video['api_key']),
                         'image_cost_cents': image.get('cost_cents'), 'video_cost_cents': video.get('cost_cents')}}


@admin.get('/ai-studio/costs.csv')
def export_ai_costs(ctx: Ctx = Depends(platform_admin)):
    """Per-creator cumulative AI Studio receipts, provider-cost estimate and gross margin."""
    data = list_ai_studio(ctx)
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(['user_id', 'artist', 'email', 'artist_status', 'plan', 'images_used', 'images_limit', 'video_seconds_used',
                     'video_seconds_limit', 'consumed_images', 'consumed_video_seconds', 'revenue_cents', 'provider_cost_cents',
                     'gross_margin_cents', 'unpriced_usage', 'jobs_succeeded', 'jobs_failed', 'jobs_cancelled', 'jobs_active',
                     'failure_rate'])
    for item in data['items']:
        quota, costs, jobs = item['quota'], item['costs'], item['jobs']
        writer.writerow([item['user_id'], item['display_name'], item['email'], item['artist_status'], quota['plan_code'],
                         quota['images']['used'], quota['images']['limit'], quota['video_seconds']['used'],
                         quota['video_seconds']['limit'], costs['consumed_images'], costs['consumed_video_seconds'],
                         costs['revenue_cents'], costs['provider_cost_cents'], costs['gross_margin_cents'],
                         int(costs['unpriced_usage']), jobs['succeeded'], jobs['failed'], jobs['cancelled'], jobs['active'],
                         '' if jobs['failure_rate'] is None else jobs['failure_rate']])
    platform_record(ctx, 'ai_studio.costs_exported', 'all', {'rows': len(data['items'])})
    return Response('\ufeff' + out.getvalue(), media_type='text/csv; charset=utf-8',
                    headers={'Content-Disposition': 'attachment; filename="miowl-ai-costs.csv"'})


@admin.post('/ai-studio/{user_id}/activate', status_code=201)
def activate_ai_studio(user_id: str, req: ActivateStudioRequest, ctx: Ctx = Depends(platform_admin)):
    """Record an offline payment and start a 30-day Studio subscription for an active artist."""
    reference = req.payment_reference.strip()
    if not reference:
        raise HTTPException(422, 'reference_required')
    now = time.time()
    with core.db() as conn:
        conn.begin_immediate()
        artist = conn.execute('''SELECT p.display_name, p.status, u.email, u.disabled
                                 FROM artist_profiles p JOIN users u ON u.id=p.user_id WHERE p.user_id=?''', (user_id,)).fetchone()
        if not artist:
            raise HTTPException(404, 'artist_profile_required')
        if artist['disabled'] or artist['status'] != 'active':
            raise HTTPException(409, 'artist_suspended')
        plan = studio_plan(conn)
        if not plan:
            raise HTTPException(409, 'ai_plan_unavailable')
        expire_stale(conn, now, user_id)
        if active_subscription(conn, user_id, now):
            raise HTTPException(409, 'ai_studio_active')
        subscription_id = 'ais_' + secrets.token_hex(10)
        period_end = now + int(plan['days']) * DAY
        order = billing.record_paid_manual_order(conn, owner_type='user', owner_id=user_id, product='ai',
                                                 description_zh=f"{plan['name_zh']} · {plan['days']} 天",
                                                 description_en=f"{plan['name_en']} · {plan['days']} days",
                                                 amount_cents=int(plan['price_cents']), currency=plan['currency'],
                                                 provider_ref=reference,
                                                 metadata={'plan_code': STUDIO, 'subscription_id': subscription_id,
                                                           'days': int(plan['days'])},
                                                 created_by=ctx.user_id, now=now)
        conn.execute('''INSERT INTO ai_subscriptions(id,user_id,plan_code,status,period_start,period_end,order_id,created_by,created_at,updated_at)
                        VALUES(?,?,?,?,?,?,?,?,?,?)''',
                     (subscription_id, user_id, STUDIO, 'active', now, period_end, order['id'], ctx.user_id, now, now))
        platform_record(ctx, 'ai_studio.activated', user_id,
                        {'plan': STUDIO, 'subscription': subscription_id, 'order': order['number'], 'amount_cents': int(plan['price_cents']),
                         'period_end': period_end, 'reference': reference}, conn=conn)
        subscription = conn.execute('SELECT * FROM ai_subscriptions WHERE id=?', (subscription_id,)).fetchone()
        quota = quota_snapshot(conn, user_id, now)
    return {'subscription': dict(subscription), 'order': billing.order_out(order), 'quota': quota}
