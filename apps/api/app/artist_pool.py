"""Artist revenue pool dry-runs.

New homes (revenue_rules='v3') pay the membership revenue that may fund this pool. A run is a dry-run only:
it records its funding, fees/tax assumptions, pool rate, artist weights and cent-exact shares, and never pays
anyone. Old contracts and the legacy per-hour royalty statements remain separate and are not read by this module.
"""
from __future__ import annotations

import csv
import io
import secrets
import time
from datetime import datetime
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel, Field

from . import main as core
from .auth import Ctx, platform_admin, platform_record

admin = APIRouter(tags=['Admin portal'])
BPS = 10000
RUN_FIELDS = ('id', 'period', 'cohort', 'currency', 'rate_bps', 'fee_bps', 'tax_bps', 'gross_cents', 'refunds_cents',
              'fees_cents', 'tax_cents', 'net_cents', 'pool_cents', 'allocated_cents', 'unallocated_cents',
              'eligible_artists', 'total_seconds', 'note', 'created_at')
ALLOCATION_FIELDS = ('id', 'artist_user_id', 'display_seconds', 'plays', 'share_cents', 'v3_signed', 'note')


class PoolRunRequest(BaseModel):
    period: str = Field(pattern=r'^\d{4}-(0[1-9]|1[0-2])$')
    rate_percent: float = Field(default=40, ge=35, le=45)
    payment_fee_percent: float = Field(default=0, ge=0, le=20)
    tax_percent: float = Field(default=0, ge=0, le=30)
    cohort: str = Field(default='v3', pattern=r'^(v3|simulation)$')


def period_bounds(period: str) -> tuple[float, float]:
    try:
        year, month = map(int, period.split('-'))
    except (TypeError, ValueError):
        raise HTTPException(422, 'period_invalid')
    if not (1 <= month <= 12):
        raise HTTPException(422, 'period_invalid')
    start = datetime(year, month, 1).timestamp()
    end = datetime(year + (month == 12), month % 12 + 1, 1).timestamp()
    return start, end


def _weight_rows(conn, start: float, end: float) -> list:
    """Valid display spans on home frames, excluding self-play, commercial spaces and purchased editions."""
    return conn.execute('''SELECT a.artist_user_id AS artist,
                                  COUNT(CASE WHEN e.continues=0 THEN 1 END) AS plays,
                                  COALESCE(SUM(e.duration_seconds),0) AS seconds
                           FROM playback_events e
                           JOIN artworks a ON a.id=e.artwork_id
                           JOIN devices d ON d.id=e.device_id
                           LEFT JOIN workspaces w ON w.id=COALESCE(e.workspace_id,d.workspace_id)
                           WHERE a.artist_user_id IS NOT NULL AND a.workspace_id IS NULL
                             AND w.id IS NOT NULL AND COALESCE(w.kind,'home')<>'space'
                             AND COALESCE(e.played_at,e.received_at)>=? AND COALESCE(e.played_at,e.received_at)<?
                             AND NOT EXISTS(SELECT 1 FROM memberships m WHERE m.workspace_id=w.id AND m.user_id=a.artist_user_id)
                             AND NOT EXISTS(SELECT 1 FROM acquisitions q WHERE q.workspace_id=w.id AND q.artwork_id=a.id AND q.status='confirmed')
                           GROUP BY a.artist_user_id''', (start, end)).fetchall()


def _artists(conn, cohort: str, start: float, end: float) -> list:
    rows = conn.execute('''SELECT p.user_id, p.display_name, u.email,
                                  CASE WHEN EXISTS(SELECT 1 FROM artist_signatures s WHERE s.user_id=p.user_id
                                                   AND s.version>=3 AND s.signed_at<?) THEN 1 ELSE 0 END AS v3_signed
                           FROM artist_profiles p JOIN users u ON u.id=p.user_id
                           WHERE p.status='active' AND u.disabled=0
                           ORDER BY LOWER(p.display_name), u.email''', (end,)).fetchall()
    return [row for row in rows if cohort == 'simulation' or row['v3_signed']]


def _funding(conn, start: float, end: float) -> tuple[int, int]:
    row = conn.execute('''SELECT COALESCE(SUM(CASE WHEN t.kind='payment' THEN t.amount_cents ELSE 0 END),0) AS gross,
                                 COALESCE(SUM(CASE WHEN t.kind='refund' THEN t.amount_cents ELSE 0 END),0) AS refunds
                          FROM billing_transactions t JOIN billing_orders o ON o.id=t.order_id
                          JOIN workspaces w ON w.id=o.owner_id
                          WHERE o.product='membership' AND o.owner_type='workspace' AND o.currency='CNY'
                            AND w.revenue_rules='v3' AND t.status='succeeded' AND t.kind IN ('payment','refund')
                            AND t.created_at>=? AND t.created_at<?''', (start, end)).fetchone()
    return int(row['gross']), int(row['refunds'])


def _allocate(pool_cents: int, eligible: list, weights: dict) -> tuple[list, int, int]:
    """Split pool_cents by valid display seconds, cent-exact, returning allocations, total seconds and unallocated."""
    work = []
    for artist in eligible:
        weight = weights.get(artist['user_id'], {})
        work.append({'artist': artist, 'seconds': int(weight.get('seconds', 0)), 'plays': int(weight.get('plays', 0))})
    total = sum(item['seconds'] for item in work)
    pool_cents = max(0, int(pool_cents))
    shares = {item['artist']['user_id']: 0 for item in work}
    if pool_cents and total:
        remainder = []
        used = 0
        for item in work:
            numerator = pool_cents * item['seconds']
            shares[item['artist']['user_id']] = numerator // total
            used += shares[item['artist']['user_id']]
            remainder.append((numerator % total, item['seconds'], item['artist']['user_id']))
        for _, _, user_id in sorted(remainder, reverse=True)[:pool_cents - used]:
            shares[user_id] += 1
    allocations = []
    for item in work:
        artist, seconds, plays = item['artist'], item['seconds'], item['plays']
        share = shares[artist['user_id']]
        if not seconds:
            note = 'no_valid_display' if total else 'no_valid_display'
        elif not pool_cents:
            note = 'no_pool'
        elif not share:
            note = 'rounded_to_zero'
        else:
            note = ''
        allocations.append({'artist_user_id': artist['user_id'], 'display_name': artist['display_name'], 'email': artist['email'],
                            'display_seconds': seconds, 'plays': plays, 'share_cents': share,
                            'v3_signed': int(artist['v3_signed']), 'note': note})
    allocated = sum(item['share_cents'] for item in allocations)
    return allocations, total, pool_cents - allocated


def run_out(row) -> dict:
    return {key: row[key] for key in RUN_FIELDS}


def _allocation_out(row) -> dict:
    return {key: row[key] for key in ALLOCATION_FIELDS} | {
        'display_name': row['display_name'] if 'display_name' in row.keys() else '',
        'email': row['email'] if 'email' in row.keys() else '',
    }


@admin.get('/artist-pool/runs')
def list_pool_runs(ctx: Ctx = Depends(platform_admin)):
    with core.db() as conn:
        rows = conn.execute('SELECT * FROM artist_pool_runs ORDER BY created_at DESC LIMIT 30').fetchall()
        agreement_version = conn.execute('SELECT MAX(version) FROM agreement_versions').fetchone()[0] or 0
        signed = conn.execute('''SELECT COUNT(DISTINCT s.user_id) FROM artist_signatures s
                                 JOIN artist_profiles p ON p.user_id=s.user_id JOIN users u ON u.id=s.user_id
                                 WHERE s.version>=3 AND p.status='active' AND u.disabled=0''').fetchone()[0]
        active = conn.execute('''SELECT COUNT(*) FROM artist_profiles p JOIN users u ON u.id=p.user_id
                                 WHERE p.status='active' AND u.disabled=0''').fetchone()[0]
    return {'items': [run_out(row) for row in rows], 'context': {'agreement_version': int(agreement_version),
            'v3_signed': int(signed), 'active_artists': int(active), 'period': datetime.now().strftime('%Y-%m')}}


@admin.post('/artist-pool/runs', status_code=201)
def create_pool_run(req: PoolRunRequest, ctx: Ctx = Depends(platform_admin)):
    start, end = period_bounds(req.period)
    now = time.time()
    with core.db() as conn:
        conn.begin_immediate()
        gross, refunds = _funding(conn, start, end)
        fee_bps, tax_bps, rate_bps = round(req.payment_fee_percent * 100), round(req.tax_percent * 100), round(req.rate_percent * 100)
        fees = round(gross * fee_bps / BPS)
        tax = round(gross * tax_bps / BPS)
        net = gross - refunds - fees - tax
        pool = max(0, net * rate_bps // BPS) if net > 0 else 0
        eligible = _artists(conn, req.cohort, start, end)
        weights = {row['artist']: {'plays': int(row['plays']), 'seconds': int(row['seconds'])}
                   for row in _weight_rows(conn, start, end)}
        allocations, total_seconds, unallocated = _allocate(pool, eligible, weights)
        if not eligible:
            note = 'no_eligible_artists'
        elif not pool:
            note = 'no_pool'
        elif not total_seconds:
            note = 'no_valid_display'
        elif unallocated:
            note = 'unallocated'
        else:
            note = ''
        run_id = 'apr_' + secrets.token_hex(12)
        conn.execute('''INSERT INTO artist_pool_runs(id,period,cohort,currency,rate_bps,fee_bps,tax_bps,gross_cents,refunds_cents,
                                                    fees_cents,tax_cents,net_cents,pool_cents,allocated_cents,unallocated_cents,
                                                    eligible_artists,total_seconds,note,created_by,created_at)
                        VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)''',
                     (run_id, req.period, req.cohort, 'CNY', rate_bps, fee_bps, tax_bps, gross, refunds, fees, tax, net, pool,
                      sum(item['share_cents'] for item in allocations), unallocated, len(eligible), total_seconds, note,
                      ctx.user_id, now))
        for item in allocations:
            conn.execute('''INSERT INTO artist_pool_allocations(id,run_id,artist_user_id,display_seconds,plays,share_cents,
                                                               v3_signed,note,created_at) VALUES(?,?,?,?,?,?,?,?,?)''',
                         ('apa_' + secrets.token_hex(12), run_id, item['artist_user_id'], item['display_seconds'], item['plays'],
                          item['share_cents'], item['v3_signed'], item['note'], now))
        platform_record(ctx, 'artist_pool.dry_run_created', run_id,
                        {'period': req.period, 'cohort': req.cohort, 'pool_cents': pool, 'allocated_cents': sum(item['share_cents'] for item in allocations),
                         'unallocated_cents': unallocated, 'eligible_artists': len(eligible)}, conn=conn)
        run = conn.execute('SELECT * FROM artist_pool_runs WHERE id=?', (run_id,)).fetchone()
    return {'run': run_out(run), 'allocations': allocations}


@admin.get('/artist-pool/runs/{run_id}')
def get_pool_run(run_id: str, ctx: Ctx = Depends(platform_admin)):
    with core.db() as conn:
        run = conn.execute('SELECT * FROM artist_pool_runs WHERE id=?', (run_id,)).fetchone()
        if not run:
            raise HTTPException(404, 'pool_run_not_found')
        allocations = conn.execute('''SELECT a.*, p.display_name, u.email FROM artist_pool_allocations a
                                      LEFT JOIN artist_profiles p ON p.user_id=a.artist_user_id
                                      LEFT JOIN users u ON u.id=a.artist_user_id
                                      WHERE a.run_id=? ORDER BY a.share_cents DESC, a.display_seconds DESC, p.display_name''', (run_id,)).fetchall()
    return {'run': run_out(run), 'allocations': [_allocation_out(row) for row in allocations]}


@admin.get('/artist-pool/runs/{run_id}/csv')
def export_pool_run(run_id: str, ctx: Ctx = Depends(platform_admin)):
    with core.db() as conn:
        run = conn.execute('SELECT * FROM artist_pool_runs WHERE id=?', (run_id,)).fetchone()
        if not run:
            raise HTTPException(404, 'pool_run_not_found')
        allocations = conn.execute('''SELECT a.*, p.display_name, u.email FROM artist_pool_allocations a
                                      LEFT JOIN artist_profiles p ON p.user_id=a.artist_user_id
                                      LEFT JOIN users u ON u.id=a.artist_user_id
                                      WHERE a.run_id=? ORDER BY a.share_cents DESC, a.display_seconds DESC, p.display_name''', (run_id,)).fetchall()
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(['period', 'cohort', 'artist', 'email', 'display_seconds', 'plays', 'share_cents', 'v3_signed', 'note'])
    for row in allocations:
        writer.writerow([run['period'], run['cohort'], row['display_name'] or '', row['email'] or '', row['display_seconds'],
                         row['plays'], row['share_cents'], row['v3_signed'], row['note']])
    platform_record(ctx, 'artist_pool.exported', run_id, {'rows': len(allocations)})
    return Response('\ufeff' + out.getvalue(), media_type='text/csv; charset=utf-8',
                    headers={'Content-Disposition': f'attachment; filename="miowl-artist-pool-{run["period"]}.csv"'})
