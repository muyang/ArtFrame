"""North America membership pricing-test waitlist.

The approved launch test is $6.99/month and $69/year in English, with no payment, subscription or
service promise yet. This module records which plan a visitor would choose and the contact details they
consent to use. It is not an order and does not touch the membership or billing ledgers.
"""
from __future__ import annotations

import csv
import io
import json
import secrets
import time
from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import Response
from pydantic import BaseModel, Field

from . import config, growth
from . import main as core
from .auth import Ctx, client_ip, limiter, normalize_email, platform_admin, platform_record

router = APIRouter(tags=['North America'])
admin = APIRouter(tags=['Admin portal'])

INTEREST_FIELDS = ('id', 'name', 'email', 'city', 'country', 'plan', 'note', 'monthly_price_cents', 'annual_price_cents',
                   'currency', 'price_version', 'ref_code', 'source', 'consent_at', 'created_at')


class NorthAmericaPricingRequest(BaseModel):
    monthly_cents: int = Field(ge=1, le=10_000_000)
    annual_cents: int = Field(ge=1, le=100_000_000)
    price_version: str = Field(min_length=1, max_length=40)


class InterestRequest(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    email: str = Field(min_length=3, max_length=254)
    city: str = Field(min_length=1, max_length=80)
    country: Literal['US', 'CA', 'MX', 'other'] = 'US'
    plan: Literal['month', 'year']
    note: str = Field(default='', max_length=500)
    consent: bool = False


def interest_out(row) -> dict:
    return {key: row[key] for key in INTEREST_FIELDS}


@router.post('/north-america/interest', status_code=201)
def north_america_interest(req: InterestRequest, request: Request):
    """Public: join the North America membership price study. No account, charge, subscription or order."""
    limiter.hit('na-interest:' + client_ip(request), 15, 3600)
    if not req.consent:
        raise HTTPException(422, 'consent_required')
    name, city = req.name.strip(), req.city.strip()
    if not name:
        raise HTTPException(422, 'contact_required')
    if not city:
        raise HTTPException(422, 'city_required')
    email = normalize_email(req.email)
    now = time.time()
    pricing = config.settings.north_america_pricing
    with core.db() as conn:
        ref = growth.ref_of(conn, request)
        conn.execute('''INSERT INTO membership_price_tests(id,name,email,city,country,plan,note,monthly_price_cents,
                                                               annual_price_cents,currency,price_version,ref_code,source,consent_at,created_at)
                        VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                        ON CONFLICT(email) DO UPDATE SET
                          name=excluded.name, city=excluded.city, country=excluded.country, plan=excluded.plan, note=excluded.note,
                          monthly_price_cents=excluded.monthly_price_cents, annual_price_cents=excluded.annual_price_cents,
                          currency=excluded.currency, price_version=excluded.price_version, ref_code=excluded.ref_code,
                          source=excluded.source, consent_at=excluded.consent_at''',
                     ('napt_' + secrets.token_hex(10), name[:80], email[:254], city[:80], req.country, req.plan, req.note.strip()[:500],
                      pricing['monthly_cents'], pricing['annual_cents'], pricing['currency'], pricing['price_version'],
                      ref, 'north_america', now, now))
    return {'received': True}


@admin.get('/north-america/interests')
def list_na_interests(ctx: Ctx = Depends(platform_admin), plan: Optional[Literal['month', 'year']] = None, limit: int = 200):
    limit = max(1, min(limit, 500))
    where, params = (' WHERE plan=?', (plan,)) if plan else ('', ())
    with core.db() as conn:
        rows = conn.execute('SELECT * FROM membership_price_tests' + where + ' ORDER BY created_at DESC LIMIT ?',
                            (*params, limit)).fetchall()
        counts = {'total': 0, 'month': 0, 'year': 0}
        for row in conn.execute('SELECT plan, COUNT(*) AS n FROM membership_price_tests GROUP BY plan'):
            if row['plan'] in counts:
                counts[row['plan']] = int(row['n'])
        counts['total'] = sum(counts[key] for key in ('month', 'year'))
        items = [interest_out(row) for row in rows]
        from . import store
        hardware = store.preorder_metrics(conn, 'na')
    return {'items': items, 'counts': counts, 'total': len(items), 'pricing': config.settings.north_america_pricing,
            'hardware': hardware}


@admin.get('/north-america/pricing')
def get_na_pricing(ctx: Ctx = Depends(platform_admin)):
    return config.settings.north_america_pricing


@admin.put('/north-america/pricing')
def put_na_pricing(req: NorthAmericaPricingRequest, ctx: Ctx = Depends(platform_admin)):
    """Set the English price-test offer; existing waitlist rows keep the price and version they saw."""
    version = req.price_version.strip()
    if not version:
        raise HTTPException(422, 'metadata_required')
    values = {'north_america_monthly_cents': req.monthly_cents, 'north_america_annual_cents': req.annual_cents,
              'north_america_price_version': version}
    with core.db() as conn:
        for key, value in values.items():
            conn.execute("""INSERT INTO platform_settings(key,value,updated_by,updated_at) VALUES(?,?,?,?)
                            ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated_by=excluded.updated_by,
                              updated_at=excluded.updated_at""",
                         (key, json.dumps(value), ctx.user_id, time.time()))
        platform_record(ctx, 'north_america.pricing_updated', version,
                        {'monthly_cents': req.monthly_cents, 'annual_cents': req.annual_cents}, conn=conn)
    return config.settings.north_america_pricing


@admin.get('/north-america/interests.csv')
def export_na_interests(ctx: Ctx = Depends(platform_admin)):
    with core.db() as conn:
        rows = conn.execute('SELECT * FROM membership_price_tests ORDER BY created_at DESC').fetchall()
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(['id', 'created', 'name', 'email', 'city', 'country', 'plan', 'note', 'monthly_price', 'annual_price',
                     'currency', 'price_version', 'source', 'campaign'])
    for row in rows:
        writer.writerow([row['id'], time.strftime('%Y-%m-%d %H:%M', time.localtime(row['created_at'])), row['name'], row['email'],
                         row['city'], row['country'], row['plan'], row['note'], f"{row['monthly_price_cents'] / 100:.2f}",
                         f"{row['annual_price_cents'] / 100:.2f}", row['currency'], row['price_version'], row['source'], row['ref_code']])
    platform_record(ctx, 'north_america.interests_exported', 'all', {'rows': len(rows)})
    return Response('\ufeff' + out.getvalue(), media_type='text/csv; charset=utf-8',
                    headers={'Content-Disposition': 'attachment; filename="miowl-north-america-interests.csv"'})
