"""B2B space inquiries.

The 90-day plan first sells three spaces in Shanghai/Hangzhou, with a North America price-test/waitlist. This
module is the inquiry pipeline: a public form, an admin list with statuses and notes, and CSV export. A submitted
inquiry is not a contract, a reservation or a charge. Active space subscriptions are a later, separate record.
"""
from __future__ import annotations

import csv
import io
import secrets
import time
from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import Response
from pydantic import BaseModel, Field

from . import main as core
from .auth import Ctx, audit, client_ip, limiter, normalize_email, platform_admin, platform_record

router = APIRouter(tags=['Spaces'])
admin = APIRouter(tags=['Admin portal'])

Status = Literal['new', 'contacted', 'qualified', 'won', 'lost']
STATUSES = ('new', 'contacted', 'qualified', 'won', 'lost')
FIELDS = ('id', 'company', 'contact_name', 'email', 'phone', 'city', 'market', 'venue_type', 'screens', 'message',
          'status', 'notes', 'source', 'consent_at', 'created_at', 'updated_at')


class InquiryRequest(BaseModel):
    company: str = Field(min_length=1, max_length=120)
    contact_name: str = Field(min_length=1, max_length=80)
    email: str = Field(min_length=3, max_length=160)
    phone: str = Field(default='', max_length=50)
    city: str = Field(default='', max_length=80)
    market: Literal['cn', 'na'] = 'cn'
    venue_type: str = Field(default='', max_length=80)
    screens: int = Field(default=1, ge=1, le=3)
    message: str = Field(default='', max_length=1000)
    consent: bool


class InquiryUpdate(BaseModel):
    status: Optional[Status] = None
    notes: Optional[str] = Field(default=None, max_length=2000)


def inquiry_out(row) -> dict:
    return {key: row[key] for key in FIELDS}


@router.post('/space-inquiries', status_code=201)
def submit_space_inquiry(req: InquiryRequest, request: Request):
    """Public: ask for a B2B space pilot. No account, order or payment is created."""
    ip = client_ip(request)
    limiter.hit('space-inquiry:' + ip, 12, 3600)
    if not req.consent:
        raise HTTPException(422, 'consent_required')
    company, contact = req.company.strip(), req.contact_name.strip()
    if not company or not contact:
        raise HTTPException(422, 'company_contact_required')
    email = normalize_email(req.email)
    if '@' not in email or '.' not in email.rsplit('@', 1)[-1]:
        raise HTTPException(422, 'email_required')
    city = req.city.strip()
    if req.market == 'cn' and not city:
        raise HTTPException(422, 'city_required')
    inquiry_id, now = 'spi_' + secrets.token_hex(10), time.time()
    with core.db() as conn:
        conn.execute('''INSERT INTO space_inquiries(id,company,contact_name,email,phone,city,market,venue_type,screens,
                                                           message,consent_at,status,notes,source,created_at,updated_at)
                        VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)''',
                     (inquiry_id, company[:120], contact[:80], email[:160], req.phone.strip()[:50], city[:80], req.market,
                      req.venue_type.strip()[:80], req.screens, req.message.strip()[:1000], now, 'new', '', 'website', now, now))
        audit(conn, None, None, 'space.inquiry_submitted', inquiry_id,
              {'market': req.market, 'city': city, 'screens': req.screens}, ip=ip)
    return {'received': True}


def _inquiry(conn, inquiry_id: str):
    row = conn.execute('SELECT * FROM space_inquiries WHERE id=?', (inquiry_id,)).fetchone()
    if not row:
        raise HTTPException(404, 'space_inquiry_not_found')
    return row


@admin.get('/space-inquiries')
def list_space_inquiries(ctx: Ctx = Depends(platform_admin), status: Optional[Status] = None, limit: int = 200):
    limit = max(1, min(limit, 500))
    where, params = (' WHERE status=?', (status,)) if status else ('', ())
    with core.db() as conn:
        rows = conn.execute('SELECT * FROM space_inquiries' + where + ' ORDER BY created_at DESC LIMIT ?',
                            (*params, limit)).fetchall()
        counts = {key: 0 for key in STATUSES}
        for row in conn.execute('SELECT status, COUNT(*) AS count FROM space_inquiries GROUP BY status'):
            if row['status'] in counts:
                counts[row['status']] = int(row['count'])
        total = conn.execute('SELECT COUNT(*) FROM space_inquiries').fetchone()[0]
    return {'items': [inquiry_out(r) for r in rows], 'counts': counts, 'total': int(total)}


@admin.patch('/space-inquiries/{inquiry_id}')
def update_space_inquiry(inquiry_id: str, req: InquiryUpdate, ctx: Ctx = Depends(platform_admin)):
    with core.db() as conn:
        row = _inquiry(conn, inquiry_id)
        changes = {}
        if req.status is not None:
            changes['status'] = req.status
        if req.notes is not None:
            changes['notes'] = req.notes.strip()[:2000]
        if not changes:
            raise HTTPException(422, 'nothing_to_update')
        changes['updated_at'] = time.time()
        assignments = ', '.join(f'{key}=?' for key in changes)
        conn.execute('UPDATE space_inquiries SET ' + assignments + ' WHERE id=?', (*changes.values(), inquiry_id))
        platform_record(ctx, 'space.inquiry_updated', inquiry_id,
                        {'from': row['status'], 'to': changes.get('status', row['status']), 'notes': 'notes' in changes},
                        conn=conn)
        row = _inquiry(conn, inquiry_id)
    return inquiry_out(row)


@admin.get('/space-inquiries.csv')
def export_space_inquiries(ctx: Ctx = Depends(platform_admin)):
    with core.db() as conn:
        rows = conn.execute('SELECT * FROM space_inquiries ORDER BY created_at DESC').fetchall()
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(['id', 'created', 'status', 'market', 'city', 'company', 'contact', 'email', 'phone', 'venue', 'screens',
                     'message', 'notes', 'source'])
    for row in rows:
        writer.writerow([row['id'], time.strftime('%Y-%m-%d %H:%M', time.localtime(row['created_at'])), row['status'],
                         row['market'], row['city'], row['company'], row['contact_name'], row['email'], row['phone'],
                         row['venue_type'], row['screens'], row['message'], row['notes'], row['source']])
    platform_record(ctx, 'space.inquiries_exported', 'all', {'rows': len(rows)})
    return Response('\ufeff' + out.getvalue(), media_type='text/csv; charset=utf-8',
                       headers={'Content-Disposition': 'attachment; filename="miowl-space-inquiries.csv"'})
