"""B2B space inquiries and managed space activation.

The 90-day plan first sells three spaces in Shanghai/Hangzhou, with a North America price-test/waitlist. This
module has the public inquiry form, the admin follow-up pipeline, and activation of a qualified inquiry into a
managed space. A submitted inquiry is not a contract, a reservation or a charge. Activation creates the workspace
and the setup/first-month orders in the billing ledger; the space becomes active when the setup fee is paid.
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

from . import auth, billing, config
from . import main as core
from .auth import Ctx, audit, client_ip, limiter, normalize_email, platform_admin, platform_record

router = APIRouter(tags=['Spaces'])
admin = APIRouter(tags=['Admin portal'])

Status = Literal['new', 'contacted', 'qualified', 'won', 'lost']
RecordKind = Literal['deployment', 'monthly', 'authorization', 'exit', 'other']
STATUSES = ('new', 'contacted', 'qualified', 'won', 'lost')
FIELDS = ('id', 'company', 'contact_name', 'email', 'phone', 'city', 'market', 'venue_type', 'screens', 'message',
          'status', 'notes', 'source', 'consent_at', 'created_at', 'updated_at')
SPACE_DAY = 30 * 86400
SPACE_FIELDS = ('id', 'inquiry_id', 'name', 'contact_name', 'email', 'phone', 'city', 'market', 'workspace_id', 'status',
                'currency', 'setup_fee_cents', 'monthly_fee_cents', 'screen_limit', 'commercial_terms', 'notes',
                'period_start', 'period_end', 'started_at', 'paused_at', 'ended_at', 'status_note', 'created_at', 'updated_at')
RECORD_FIELDS = ('id', 'space_id', 'kind', 'period', 'content_summary', 'authorization_summary', 'notes',
                 'created_by', 'created_by_email', 'created_at')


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


class SpaceRecordRequest(BaseModel):
    kind: RecordKind = 'monthly'
    period: str = Field(default='', max_length=60)
    content_summary: str = Field(default='', max_length=2000)
    authorization_summary: str = Field(default='', max_length=2000)
    notes: str = Field(default='', max_length=2000)


class SpaceStatusRequest(BaseModel):
    note: str = Field(default='', max_length=300)


class SpacePricingRequest(BaseModel):
    cn_setup_fee_cents: int = Field(ge=0, le=100_000_000)
    cn_monthly_fee_cents: int = Field(ge=0, le=100_000_000)
    na_setup_fee_cents: int = Field(ge=0, le=100_000_000)
    na_monthly_fee_cents: int = Field(ge=0, le=100_000_000)


class ActivateSpaceRequest(BaseModel):
    screen_limit: Optional[int] = Field(default=None, ge=1, le=3)
    commercial_terms: str = Field(default='', max_length=2000)
    notes: str = Field(default='', max_length=2000)


def inquiry_out(row) -> dict:
    data = {key: row[key] for key in FIELDS}
    if 'space_id' in row.keys():
        data['space_id'] = row['space_id']
    return data




def space_entitled(conn, workspace_id: str, now: Optional[float] = None) -> bool:
    """Whether an active space has a paid monthly service period covering now (setup must also be paid)."""
    now = time.time() if now is None else now
    row = conn.execute("SELECT status FROM spaces WHERE workspace_id=? ORDER BY created_at DESC LIMIT 1",
                       (workspace_id,)).fetchone()
    if not row or row['status'] != 'active':
        return False
    orders = conn.execute("""SELECT metadata FROM billing_orders
                              WHERE owner_type='workspace' AND owner_id=? AND product='space' AND status='paid'""",
                          (workspace_id,)).fetchall()
    for order in orders:
        try:
            metadata = json.loads(order['metadata'] or '{}')
        except (TypeError, ValueError):
            continue
        start, end = metadata.get('period_start'), metadata.get('period_end')
        if metadata.get('kind') == 'monthly' and start is not None and end is not None and start <= now < end:
            return True
    return False


def paid_space_until(conn, workspace_id: str) -> Optional[float]:
    """Latest paid monthly period end for a space workspace (used by the customer home card)."""
    latest = None
    orders = conn.execute("""SELECT metadata FROM billing_orders
                             WHERE owner_type='workspace' AND owner_id=? AND product='space' AND status='paid'""",
                          (workspace_id,)).fetchall()
    for order in orders:
        try:
            metadata = json.loads(order['metadata'] or '{}')
        except (TypeError, ValueError):
            continue
        if metadata.get('kind') != 'monthly':
            continue
        try:
            end = float(metadata.get('period_end'))
        except (TypeError, ValueError):
            continue
        if end is not None and (latest is None or end > latest):
            latest = end
    return latest


def workspace_space(conn, workspace_id: str, now: Optional[float] = None) -> Optional[dict]:
    """A customer-facing summary of the managed space attached to a workspace, if any."""
    now = time.time() if now is None else now
    row = conn.execute('SELECT * FROM spaces WHERE workspace_id=? ORDER BY created_at DESC LIMIT 1',
                       (workspace_id,)).fetchone()
    if not row:
        return None
    screens = int(conn.execute('SELECT COUNT(*) FROM devices WHERE workspace_id=? AND is_bound=1', (workspace_id,)).fetchone()[0])
    return {'name': row['name'], 'status': row['status'], 'city': row['city'], 'currency': row['currency'],
            'monthly_fee_cents': int(row['monthly_fee_cents']), 'screen_limit': int(row['screen_limit']),
            'screens': screens, 'paid_until': paid_space_until(conn, workspace_id),
            'entitled': space_entitled(conn, workspace_id, now), 'status_note': row['status_note'],
            'paused_at': row['paused_at'], 'ended_at': row['ended_at'], 'period_end': row['period_end']}


def _space(conn, space_id: str):
    row = conn.execute('''SELECT s.*, w.name AS workspace_name FROM spaces s
                          LEFT JOIN workspaces w ON w.id=s.workspace_id WHERE s.id=?''', (space_id,)).fetchone()
    if not row:
        raise HTTPException(404, 'space_not_found')
    return row


def _space_order(row) -> dict:
    metadata = {}
    try:
        metadata = json.loads(row['metadata'] or '{}')
    except (TypeError, ValueError):
        pass
    return {'id': row['id'], 'number': row['number'], 'description_zh': row['description_zh'],
            'description_en': row['description_en'], 'amount_cents': row['amount_cents'], 'currency': row['currency'],
            'status': row['status'], 'provider': row['provider'], 'provider_ref': row['provider_ref'],
            'created_at': row['created_at'], 'paid_at': row['paid_at'],
            'kind': metadata.get('kind', ''), 'period_start': metadata.get('period_start'),
            'period_end': metadata.get('period_end'), 'space_id': metadata.get('space_id')}


def _space_orders(conn, space_id: Optional[str] = None) -> dict:
    grouped: dict = {}
    for row in conn.execute("SELECT * FROM billing_orders WHERE product='space' ORDER BY created_at").fetchall():
        order = _space_order(row)
        if space_id is not None:
            if order['space_id'] == space_id:
                grouped.setdefault(space_id, []).append(order)
        else:
            grouped.setdefault(order['space_id'], []).append(order)
    return grouped


def record_out(row) -> dict:
    data = {key: row[key] for key in RECORD_FIELDS}
    data['created_by_email'] = row['created_by_email'] if 'created_by_email' in row.keys() else ''
    return data


def space_out(row, orders: Optional[list] = None) -> dict:
    data = {key: row[key] for key in SPACE_FIELDS}
    data['workspace_name'] = row['workspace_name'] if 'workspace_name' in row.keys() else ''
    data['orders'] = orders or []
    return data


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
    row = conn.execute('''SELECT i.*, s.id AS space_id FROM space_inquiries i
                          LEFT JOIN spaces s ON s.inquiry_id=i.id WHERE i.id=?''', (inquiry_id,)).fetchone()
    if not row:
        raise HTTPException(404, 'space_inquiry_not_found')
    return row


@admin.get('/space-inquiries')
def list_space_inquiries(ctx: Ctx = Depends(platform_admin), status: Optional[Status] = None, limit: int = 200):
    limit = max(1, min(limit, 500))
    where, params = (' WHERE i.status=?', (status,)) if status else ('', ())
    with core.db() as conn:
        rows = conn.execute('''SELECT i.*, s.id AS space_id FROM space_inquiries i
                               LEFT JOIN spaces s ON s.inquiry_id=i.id''' + where + ' ORDER BY i.created_at DESC LIMIT ?',
                            (*params, limit)).fetchall()
        counts = {key: 0 for key in STATUSES}
        for row in conn.execute('SELECT status, COUNT(*) AS count FROM space_inquiries GROUP BY status'):
            if row['status'] in counts:
                counts[row['status']] = int(row['count'])
        total = conn.execute('SELECT COUNT(*) FROM space_inquiries').fetchone()[0]
    return {'items': [inquiry_out(r) for r in rows], 'counts': counts, 'total': int(total),
            'pricing': config.settings.space_pricing}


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


@admin.get('/space-pricing')
def get_space_pricing(ctx: Ctx = Depends(platform_admin)):
    return config.settings.space_pricing


@admin.put('/space-pricing')
def put_space_pricing(req: SpacePricingRequest, ctx: Ctx = Depends(platform_admin)):
    """Set quote prices for future activations; existing spaces keep the amounts captured at activation."""
    values = {'space_cn_setup_fee_cents': req.cn_setup_fee_cents,
              'space_cn_monthly_fee_cents': req.cn_monthly_fee_cents,
              'space_na_setup_fee_cents': req.na_setup_fee_cents,
              'space_na_monthly_fee_cents': req.na_monthly_fee_cents}
    with core.db() as conn:
        for key, value in values.items():
            conn.execute("""INSERT INTO platform_settings(key,value,updated_by,updated_at) VALUES(?,?,?,?)
                            ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated_by=excluded.updated_by,
                              updated_at=excluded.updated_at""",
                         (key, json.dumps(value), ctx.user_id, time.time()))
        platform_record(ctx, 'space.pricing_updated', 'space-pricing',
                        {'cn_setup': req.cn_setup_fee_cents, 'cn_monthly': req.cn_monthly_fee_cents,
                         'na_setup': req.na_setup_fee_cents, 'na_monthly': req.na_monthly_fee_cents}, conn=conn)
    return config.settings.space_pricing


@admin.post('/space-inquiries/{inquiry_id}/activate', status_code=201)
def activate_space_inquiry(inquiry_id: str, req: ActivateSpaceRequest, ctx: Ctx = Depends(platform_admin)):
    """Turn a qualified inquiry into a managed space and create its setup/first-month orders."""
    now = time.time()
    with core.db() as conn:
        conn.begin_immediate()
        inquiry = _inquiry(conn, inquiry_id)
        if inquiry['status'] not in ('qualified', 'won'):
            raise HTTPException(409, 'space_inquiry_not_ready')
        if inquiry['market'] != 'cn':
            raise HTTPException(409, 'space_market_not_serviceable')
        if conn.execute('SELECT 1 FROM spaces WHERE inquiry_id=?', (inquiry_id,)).fetchone():
            raise HTTPException(409, 'space_already_activated')
        plan = config.settings.space_pricing['cn']
        screen_limit = req.screen_limit or inquiry['screens']
        workspace_id = auth.create_workspace(conn, inquiry['company'][:80], ctx.user_id)
        conn.execute("UPDATE workspaces SET kind='space' WHERE id=?", (workspace_id,))
        space_id = 'sp_' + secrets.token_hex(10)
        period_end = now + SPACE_DAY
        conn.execute('''INSERT INTO spaces(id,inquiry_id,name,contact_name,email,phone,city,market,workspace_id,status,
                                                 currency,setup_fee_cents,monthly_fee_cents,screen_limit,commercial_terms,notes,
                                                 period_start,period_end,created_by,created_at,updated_at)
                        VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)''',
                     (space_id, inquiry_id, inquiry['company'][:120], inquiry['contact_name'][:80], inquiry['email'][:160],
                      inquiry['phone'][:50], inquiry['city'][:80], inquiry['market'], workspace_id, 'onboarding',
                      plan['currency'], plan['setup_fee_cents'], plan['monthly_fee_cents'], screen_limit,
                      req.commercial_terms.strip()[:2000], req.notes.strip()[:2000], now, period_end, ctx.user_id, now, now))
        metadata_base = {'space_id': space_id, 'inquiry_id': inquiry_id, 'workspace_id': workspace_id,
                         'screen_limit': screen_limit}
        setup = billing.create_pending_order(conn, owner_type='workspace', owner_id=workspace_id, product='space',
                                             description_zh='空间部署与开通', description_en='Space deployment and onboarding',
                                             amount_cents=plan['setup_fee_cents'], currency=plan['currency'], provider='manual',
                                             metadata={**metadata_base, 'kind': 'setup'}, created_by=ctx.user_id, now=now)
        monthly = billing.create_pending_order(conn, owner_type='workspace', owner_id=workspace_id, product='space',
                                               description_zh='空间月度服务', description_en='Space monthly service',
                                               amount_cents=plan['monthly_fee_cents'], currency=plan['currency'], provider='manual',
                                               metadata={**metadata_base, 'kind': 'monthly', 'period_start': now,
                                                         'period_end': period_end},
                                               created_by=ctx.user_id, now=now)
        conn.execute("UPDATE space_inquiries SET status='won', updated_at=? WHERE id=?", (now, inquiry_id))
        platform_record(ctx, 'space.activated', space_id,
                        {'inquiry': inquiry_id, 'workspace': workspace_id, 'setup': setup['number'],
                         'monthly': monthly['number']}, conn=conn)
        row = _space(conn, space_id)
        orders = _space_orders(conn, space_id).get(space_id, [])
    return {'space': space_out(row, orders), 'orders': orders}


@admin.get('/spaces')
def list_spaces(ctx: Ctx = Depends(platform_admin)):
    with core.db() as conn:
        rows = conn.execute('''SELECT s.*, w.name AS workspace_name FROM spaces s
                               LEFT JOIN workspaces w ON w.id=s.workspace_id ORDER BY s.created_at DESC''').fetchall()
        all_orders = _space_orders(conn)
        items = [space_out(row, all_orders.get(row['id'], [])) for row in rows]
        counts = {key: 0 for key in ('onboarding', 'active', 'paused', 'ended')}
        for row in rows:
            counts[row['status']] += 1
    return {'items': items, 'counts': counts, 'total': len(items)}


@admin.post('/spaces/{space_id}/invoices', status_code=201)
def next_space_invoice(space_id: str, ctx: Ctx = Depends(platform_admin)):
    """Create the next monthly invoice after the previous one is paid and the space is active."""
    now = time.time()
    with core.db() as conn:
        conn.begin_immediate()
        space = _space(conn, space_id)
        if space['status'] != 'active':
            raise HTTPException(409, 'space_not_active')
        orders = _space_orders(conn, space_id).get(space_id, [])
        if any(order['kind'] == 'monthly' and order['status'] == 'pending' for order in orders):
            raise HTTPException(409, 'space_invoice_pending')
        start = space['period_end'] or now
        end = start + SPACE_DAY
        order = billing.create_pending_order(conn, owner_type='workspace', owner_id=space['workspace_id'], product='space',
                                             description_zh='空间月度服务', description_en='Space monthly service',
                                             amount_cents=space['monthly_fee_cents'], currency=space['currency'],
                                             provider='manual', metadata={'space_id': space_id, 'workspace_id': space['workspace_id'],
                                                                           'kind': 'monthly', 'period_start': start,
                                                                           'period_end': end},
                                             created_by=ctx.user_id, now=now)
        conn.execute('UPDATE spaces SET period_start=?, period_end=?, updated_at=? WHERE id=?', (start, end, now, space_id))
        platform_record(ctx, 'space.invoice_created', space_id, {'order': order['number'], 'period_start': start,
                                                                  'period_end': end}, conn=conn)
        return _space_order(order)


@admin.post('/spaces/{space_id}/pause')
def pause_space(space_id: str, req: SpaceStatusRequest, ctx: Ctx = Depends(platform_admin)):
    """Pause an active space: no new invoices, new screens or premium content until resumed."""
    now = time.time()
    with core.db() as conn:
        conn.begin_immediate()
        space = _space(conn, space_id)
        if space['status'] == 'ended':
            raise HTTPException(409, 'space_already_ended')
        if space['status'] != 'active':
            raise HTTPException(409, 'space_not_active')
        conn.execute("UPDATE spaces SET status='paused', paused_at=?, status_note=?, updated_at=? WHERE id=?",
                     (now, req.note.strip(), now, space_id))
        platform_record(ctx, 'space.paused', space_id, {'note': req.note.strip()[:300]}, conn=conn)
        row = _space(conn, space_id)
        orders = _space_orders(conn, space_id).get(space_id, [])
        return space_out(row, orders)


@admin.post('/spaces/{space_id}/resume')
def resume_space(space_id: str, req: SpaceStatusRequest, ctx: Ctx = Depends(platform_admin)):
    """Resume a paused space. Content access still depends on a paid monthly period covering now."""
    now = time.time()
    with core.db() as conn:
        conn.begin_immediate()
        space = _space(conn, space_id)
        if space['status'] == 'ended':
            raise HTTPException(409, 'space_already_ended')
        if space['status'] != 'paused':
            raise HTTPException(409, 'space_not_paused')
        conn.execute("UPDATE spaces SET status='active', paused_at=NULL, status_note=?, updated_at=? WHERE id=?",
                     (req.note.strip(), now, space_id))
        platform_record(ctx, 'space.resumed', space_id, {'note': req.note.strip()[:300]}, conn=conn)
        row = _space(conn, space_id)
        orders = _space_orders(conn, space_id).get(space_id, [])
        return space_out(row, orders)


@admin.post('/spaces/{space_id}/end')
def end_space(space_id: str, req: SpaceStatusRequest, ctx: Ctx = Depends(platform_admin)):
    """End a space: content access stops, new invoices are blocked and pending space orders are cancelled."""
    now = time.time()
    with core.db() as conn:
        conn.begin_immediate()
        space = _space(conn, space_id)
        if space['status'] == 'ended':
            raise HTTPException(409, 'space_already_ended')
        conn.execute("UPDATE spaces SET status='ended', ended_at=?, status_note=?, updated_at=? WHERE id=?",
                     (now, req.note.strip(), now, space_id))
        cancelled = conn.execute("""UPDATE billing_orders SET status='cancelled', cancelled_at=?
                                    WHERE product='space' AND owner_type='workspace' AND owner_id=? AND status='pending'""",
                                 (now, space['workspace_id'])).rowcount
        platform_record(ctx, 'space.ended', space_id,
                        {'note': req.note.strip()[:300], 'cancelled_pending_orders': int(cancelled)}, conn=conn)
        row = _space(conn, space_id)
        orders = _space_orders(conn, space_id).get(space_id, [])
        return space_out(row, orders)


@admin.get('/spaces/{space_id}/records')
def list_space_records(space_id: str, ctx: Ctx = Depends(platform_admin)):
    with core.db() as conn:
        _space(conn, space_id)
        rows = conn.execute("""SELECT r.*, u.email AS created_by_email FROM space_service_records r
                               LEFT JOIN users u ON u.id=r.created_by WHERE r.space_id=?
                               ORDER BY r.created_at DESC""", (space_id,)).fetchall()
    return {'items': [record_out(row) for row in rows]}


@admin.post('/spaces/{space_id}/records', status_code=201)
def add_space_record(space_id: str, req: SpaceRecordRequest, ctx: Ctx = Depends(platform_admin)):
    """Add a deployment, monthly-content, commercial-authorisation, exit or other service record."""
    if not (req.period.strip() or req.content_summary.strip() or req.authorization_summary.strip() or req.notes.strip()):
        raise HTTPException(422, 'space_record_required')
    now = time.time()
    with core.db() as conn:
        _space(conn, space_id)
        record_id = 'ssr_' + secrets.token_hex(10)
        conn.execute("""INSERT INTO space_service_records(id,space_id,kind,period,content_summary,authorization_summary,notes,
                                                               created_by,created_at) VALUES(?,?,?,?,?,?,?,?,?)""",
                     (record_id, space_id, req.kind, req.period.strip()[:60], req.content_summary.strip()[:2000],
                      req.authorization_summary.strip()[:2000], req.notes.strip()[:2000], ctx.user_id, now))
        platform_record(ctx, 'space.record_added', space_id,
                        {'record': record_id, 'kind': req.kind, 'period': req.period.strip()[:60]}, conn=conn)
        row = conn.execute("""SELECT r.*, u.email AS created_by_email FROM space_service_records r
                              LEFT JOIN users u ON u.id=r.created_by WHERE r.id=?""", (record_id,)).fetchone()
    return record_out(row)


@admin.post('/spaces/{space_id}/invite', status_code=201)
def invite_space_customer(space_id: str, ctx: Ctx = Depends(platform_admin)):
    """Create a one-time workspace invitation for the space contact (admin role in that space's workspace)."""
    now = time.time()
    with core.db() as conn:
        conn.begin_immediate()
        space = _space(conn, space_id)
        if space['status'] == 'ended':
            raise HTTPException(409, 'space_already_ended')
        email = normalize_email(space['email'])
        if conn.execute("""SELECT 1 FROM memberships m JOIN users u ON u.id=m.user_id
                           WHERE m.workspace_id=? AND u.email=?""", (space['workspace_id'], email)).fetchone():
            raise HTTPException(409, 'already_member')
        conn.execute("""UPDATE invitations SET revoked_at=? WHERE workspace_id=? AND email=?
                        AND accepted_at IS NULL AND revoked_at IS NULL""", (now, space['workspace_id'], email))
        token = secrets.token_urlsafe(32)
        invite_id = 'inv_' + secrets.token_hex(12)
        conn.execute("""INSERT INTO invitations(id,workspace_id,email,role,token_hash,invited_by,created_at,expires_at)
                        VALUES(?,?,?,?,?,?,?,?)""",
                     (invite_id, space['workspace_id'], email, 'admin', auth.token_hash(token), ctx.user_id, now,
                      now + auth.INVITE_TTL))
        platform_record(ctx, 'space.customer_invited', space_id, {'email': email, 'role': 'admin'}, conn=conn)
    return {'id': invite_id, 'token': token, 'path': f'/invite?token={token}', 'email': email, 'role': 'admin',
            'expires_at': now + auth.INVITE_TTL}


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
