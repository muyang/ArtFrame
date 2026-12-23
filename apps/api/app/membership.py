"""Membership of a home (a workspace).

A home becomes a member by itself when its first hardware frame is activated: every new frame includes a period of
membership (365 days unless changed in Website admin > Settings). After that it is renewed with a plan. Members may pay by
Stripe Checkout when the deployment has Stripe keys, or send an offline renewal request that an administrator confirms.
Administrators can also add or remove days by hand; every change is kept in the home's membership history.

What membership is for: the works of artists and the platform (the catalogue beyond the built-in samples) and the curated
collections a frame can follow. Without it a home keeps everything that is its own - its frames, uploads, playlists, walls,
schedules and the samples - and whatever is already on a frame stays there. Only new pushes of members' works are refused.

- `router` (mounted at /api/v1): the member's own membership, plans and renewal requests.
- `admin` (mounted at /api/v1/admin, staff role 'admin', console origin only): members, plans, renewal requests.
"""
from __future__ import annotations

import secrets
import time
from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from . import auth, config
from . import main as core
from .auth import Ctx, limiter, platform_admin, platform_record, viewer

router = APIRouter(tags=['Membership'])
admin = APIRouter(tags=['Admin portal'])

DAY = 86400
EXPIRING_DAYS = 30
State = Literal['none', 'active', 'expiring', 'grace', 'expired']
EVENT_LIMIT = 50


# ---------------------------------------------------------------- status

def state_of(until: Optional[float], now: float, grace_days: int) -> str:
    if until is None:
        return 'none'
    if until > now + EXPIRING_DAYS * DAY:
        return 'active'
    if until > now:
        return 'expiring'
    return 'grace' if until + grace_days * DAY > now else 'expired'


def summary_of(since: Optional[float], until: Optional[float], now: float) -> dict:
    grace = config.settings.membership_grace_days
    state = state_of(until, now, grace)
    return {'state': state, 'entitled': state in ('active', 'expiring', 'grace'), 'member_since': since, 'member_until': until,
            'days_left': None if until is None else max(0, int((until - now + DAY - 1) // DAY)),
            'grace_until': until + grace * DAY if state == 'grace' else None}


def summary(conn, workspace_id: str, now: Optional[float] = None) -> dict:
    row = conn.execute('SELECT member_since, member_until FROM workspaces WHERE id=?', (workspace_id,)).fetchone()
    return summary_of(row['member_since'] if row else None, row['member_until'] if row else None, time.time() if now is None else now)


def entitled(conn, workspace_id: str, now: Optional[float] = None) -> bool:
    return summary(conn, workspace_id, now)['entitled']


def managed_space(conn, workspace_id: str) -> bool:
    row = conn.execute('SELECT kind FROM workspaces WHERE id=?', (workspace_id,)).fetchone()
    return bool(row and row['kind'] == 'space')


def premium(artwork) -> bool:
    """Works that need membership: the shared catalogue beyond the built-in samples (artists' and the platform's works)."""
    return artwork['workspace_id'] is None and artwork['source'] != 'demo' and artwork['rights'] != 'sandbox_commerce'


def content_entitled(conn, workspace_id: str, now: Optional[float] = None) -> bool:
    """Content access: a home membership, or an active managed space with a paid monthly period."""
    if managed_space(conn, workspace_id):
        from . import spaces
        return spaces.space_entitled(conn, workspace_id, now)
    if entitled(conn, workspace_id, now):
        return True
    return False


def require(conn, workspace_id: str, works: list) -> None:
    """Refuse to put members' works on a frame without either a home membership or a paid space period."""
    owned = core.collected(conn, workspace_id)  # a collected work is the home's own: it plays without membership
    if any(premium(w) and w['id'] not in owned for w in works) and not content_entitled(conn, workspace_id):
        raise HTTPException(402, 'membership_required')


# ---------------------------------------------------------------- changes

def extend(conn, workspace_id: str, kind: str, days: int, reference: str = '', note: str = '', actor: Optional[str] = None,
           now: Optional[float] = None) -> dict:
    """Change a home's membership and record it.

    activation: the period a new frame includes, counted from today. It never shortens a longer membership and does not
                stack with it (a second frame a month later does not add a second year).
    renewal:    added to what is left (or from today when it had ended).
    adjustment: an administrator adds days like a renewal, or removes days from the current end.
    """
    now = time.time() if now is None else now
    row = conn.execute('SELECT member_since, member_until FROM workspaces WHERE id=?', (workspace_id,)).fetchone()
    if not row:
        raise HTTPException(404, 'workspace_not_found')
    before = row['member_until']
    if kind == 'activation':
        after = max(before or 0, now + days * DAY)
    elif days >= 0:
        after = max(before or 0, now) + days * DAY
    else:
        if before is None:
            raise HTTPException(409, 'not_a_member')
        after = before + days * DAY
    conn.execute('UPDATE workspaces SET member_until=?, member_since=COALESCE(member_since, ?) WHERE id=?', (after, now, workspace_id))
    conn.execute('''INSERT INTO member_events(id,workspace_id,kind,days,until_before,until_after,reference,note,actor_user_id,created_at)
                    VALUES(?,?,?,?,?,?,?,?,?,?)''',
                 ('mev_' + secrets.token_hex(10), workspace_id, kind, days, before, after, reference[:120], note[:500], actor, now))
    return {'until_before': before, 'until_after': after}


def on_activation(conn, device, workspace_id: str, user_id: Optional[str], ip: str = '') -> bool:
    """A frame joined a home. The first time a hardware frame is ever activated, the home gets the membership it includes."""
    if device['model'] == core.BROWSER_MODEL or device['activated_at'] is not None:
        return False
    now, days = time.time(), config.settings.membership_days
    conn.execute('UPDATE devices SET activated_at=? WHERE id=? AND activated_at IS NULL', (now, device['id']))
    if days <= 0 or managed_space(conn, workspace_id):
        return False
    change = extend(conn, workspace_id, 'activation', days, reference=device['id'], actor=user_id, now=now)
    auth.audit(conn, workspace_id, user_id, 'membership.activated', device['id'], {'days': days, 'until': change['until_after']}, ip)
    return True


# ---------------------------------------------------------------- member API

class RenewalRequest(BaseModel):
    plan_id: str = Field(min_length=1, max_length=64)
    note: str = Field(default='', max_length=500)


class CheckoutRequest(BaseModel):
    plan_id: str = Field(min_length=1, max_length=64)
    locale: str = Field(default='zh', max_length=5)


def plan_out(row) -> dict:
    return {**dict(row), 'active': bool(row['active'])}


def renewal_out(row, staff: bool = False) -> dict:
    data = dict(row)
    if not staff:
        for key in ('user_id', 'decided_by', 'workspace_id'):
            data.pop(key, None)
    return data


def active_plans(conn) -> list:
    return [plan_out(r) for r in conn.execute('SELECT * FROM member_plans WHERE active=1 ORDER BY sort, days')]


def payment_note() -> dict:
    return {'zh': config.stored('membership_payment_note_zh') or '', 'en': config.stored('membership_payment_note_en') or ''}


@router.get('/membership/plans')
def plans():
    """Public: what membership costs and how long a new frame's included membership lasts (for the website)."""
    with core.db() as conn:
        items = active_plans(conn)
    return {'currency': 'CNY', 'included_days': config.settings.membership_days, 'items': items}


@router.get('/membership')
def my_membership(ctx: Ctx = Depends(viewer)):
    """The current home's membership: status, plans to renew with, renewal requests and the history of changes."""
    with core.db() as conn:
        home = conn.execute('SELECT name, kind FROM workspaces WHERE id=?', (ctx.workspace_id,)).fetchone()
        managed = bool(home and home['kind'] == 'space')
        frames = conn.execute('SELECT COUNT(*) FROM devices WHERE workspace_id=? AND is_bound=1 AND model<>?',
                              (ctx.workspace_id, core.BROWSER_MODEL)).fetchone()[0]
        renewals = [renewal_out(r) for r in conn.execute(
            'SELECT * FROM member_renewals WHERE workspace_id=? ORDER BY created_at DESC LIMIT 20', (ctx.workspace_id,))]
        orders = [dict(r) for r in conn.execute(
            '''SELECT id, number, description_zh, description_en, amount_cents, currency, status, provider, checkout_url,
                      created_at, paid_at
               FROM billing_orders WHERE owner_type='workspace' AND owner_id=? AND product='membership'
               ORDER BY created_at DESC LIMIT 20''', (ctx.workspace_id,))]
        events = [dict(r) for r in conn.execute(
            '''SELECT id, kind, days, until_before, until_after, reference, created_at FROM member_events
               WHERE workspace_id=? ORDER BY created_at DESC LIMIT ?''', (ctx.workspace_id, EVENT_LIMIT))]
        return {**summary(conn, ctx.workspace_id), 'home': home['name'], 'frames': frames, 'currency': 'CNY',
                'included_days': config.settings.membership_days, 'grace_days': config.settings.membership_grace_days,
                'plans': active_plans(conn), 'renewals': renewals, 'events': events, 'orders': orders, 'payment_note': payment_note(),
                'can_renew': ctx.at_least('admin') and not managed, 'online_payment': _online_payment()}


def renewal_number(conn, now: float) -> str:
    day = time.strftime('%y%m%d', time.localtime(now))
    while True:
        number = f'M{day}-{secrets.randbelow(10000):04d}'
        if not conn.execute('SELECT 1 FROM member_renewals WHERE number=?', (number,)).fetchone():
            return number


@router.post('/membership/renewals', status_code=201)
def request_renewal(req: RenewalRequest, ctx: Ctx = Depends(auth.admin)):
    """Ask to renew with a plan at today's price. Paid offline; the membership is extended when an administrator confirms it."""
    limiter.hit('renewal:' + ctx.workspace_id, 10, 3600)
    now = time.time()
    with core.db() as conn:
        conn.begin_immediate()
        if managed_space(conn, ctx.workspace_id):
            raise HTTPException(409, 'space_membership_not_available')
        plan = conn.execute('SELECT * FROM member_plans WHERE id=? AND active=1', (req.plan_id,)).fetchone()
        if not plan:
            raise HTTPException(404, 'plan_not_found')
        if conn.execute("SELECT 1 FROM member_renewals WHERE workspace_id=? AND status='pending'", (ctx.workspace_id,)).fetchone():
            raise HTTPException(409, 'renewal_pending')
        renewal_id, number = 'mrn_' + secrets.token_hex(10), renewal_number(conn, now)
        conn.execute('''INSERT INTO member_renewals(id,number,workspace_id,user_id,plan_id,plan_name_zh,plan_name_en,days,price_cents,note,created_at)
                        VALUES(?,?,?,?,?,?,?,?,?,?,?)''',
                     (renewal_id, number, ctx.workspace_id, ctx.user_id, plan['id'], plan['name_zh'], plan['name_en'], plan['days'],
                      plan['price_cents'], req.note.strip(), now))
        auth.record(ctx, 'membership.renewal_requested', number, {'plan': plan['id'], 'days': plan['days'], 'price_cents': plan['price_cents']}, conn=conn)
        return renewal_out(conn.execute('SELECT * FROM member_renewals WHERE id=?', (renewal_id,)).fetchone())


def _online_payment() -> bool:
    """Whether the owner can choose Stripe Checkout for a plan on this deployment."""
    from . import billing_stripe
    return billing_stripe.available()


@router.post('/membership/checkout')
def begin_checkout(req: CheckoutRequest, ctx: Ctx = Depends(auth.admin)):
    """Start a one-time Stripe Checkout for a membership plan.

    The order is written to the unified ledger before the provider is called. Stripe's webhook is the only place
    that extends the membership; the browser returning from Checkout never grants days on its own.
    """
    limiter.hit('membership-checkout:' + ctx.workspace_id, 20, 3600)
    from . import billing, billing_stripe
    with core.db() as conn:
        if managed_space(conn, ctx.workspace_id):
            raise HTTPException(409, 'space_membership_not_available')
    if not billing_stripe.available():
        raise HTTPException(503, 'billing_not_configured')
    locale = req.locale if req.locale in ('zh', 'en') else 'zh'
    now = time.time()
    with core.db() as conn:
        conn.begin_immediate()
        plan = conn.execute('SELECT * FROM member_plans WHERE id=? AND active=1', (req.plan_id,)).fetchone()
        if not plan:
            raise HTTPException(404, 'plan_not_found')
        if conn.execute("SELECT 1 FROM member_renewals WHERE workspace_id=? AND status='pending'", (ctx.workspace_id,)).fetchone():
            raise HTTPException(409, 'renewal_pending')
        order = billing.create_pending_order(conn, owner_type='workspace', owner_id=ctx.workspace_id, product='membership',
                                             description_zh=plan['name_zh'], description_en=plan['name_en'],
                                             amount_cents=plan['price_cents'], currency='CNY', provider='stripe',
                                             metadata={'plan_id': plan['id'], 'days': plan['days']}, created_by=ctx.user_id,
                                             now=now)
        auth.record(ctx, 'membership.checkout_started', order['id'],
                    {'plan': plan['id'], 'days': plan['days'], 'price_cents': plan['price_cents']}, conn=conn)
    try:
        session = billing_stripe.create_checkout(order, plan, locale, ctx.email)
    except billing_stripe.StripeError as error:
        with core.db() as conn:
            conn.execute("UPDATE billing_orders SET status='cancelled', cancelled_at=? WHERE id=? AND status='pending'",
                         (time.time(), order['id']))
        raise HTTPException(503, error.code)
    with core.db() as conn:
        conn.execute("UPDATE billing_orders SET checkout_session=?, checkout_url=? WHERE id=? AND status='pending'",
                     (session['id'], session['url'], order['id']))
    return {'order_id': order['id'], 'number': order['number'], 'url': session['url']}


@router.post('/membership/renewals/{renewal_id}/cancel')
def cancel_renewal(renewal_id: str, ctx: Ctx = Depends(auth.admin)):
    """Withdraw a request that has not been confirmed yet."""
    now = time.time()
    with core.db() as conn:
        conn.begin_immediate()
        row = conn.execute('SELECT * FROM member_renewals WHERE id=? AND workspace_id=?', (renewal_id, ctx.workspace_id)).fetchone()
        if not row:
            raise HTTPException(404, 'renewal_not_found')
        if row['status'] != 'pending':
            raise HTTPException(409, 'renewal_locked')
        conn.execute("UPDATE member_renewals SET status='cancelled', decided_at=? WHERE id=?", (now, renewal_id))
        auth.record(ctx, 'membership.renewal_cancelled', row['number'], conn=conn)
        return renewal_out(conn.execute('SELECT * FROM member_renewals WHERE id=?', (renewal_id,)).fetchone())


# ---------------------------------------------------------------- console: members

MemberFilter = Literal['all', 'none', 'active', 'expiring', 'grace', 'expired']
MEMBER_SQL = '''SELECT w.id, w.name, w.created_at, w.member_since, w.member_until,
                       (SELECT COUNT(*) FROM devices d WHERE d.workspace_id=w.id AND d.is_bound=1) AS frames,
                       (SELECT u.email FROM memberships m JOIN users u ON u.id=m.user_id
                        WHERE m.workspace_id=w.id AND m.role='owner' ORDER BY m.created_at LIMIT 1) AS owner_email,
                       (SELECT COUNT(*) FROM member_renewals r WHERE r.workspace_id=w.id AND r.status='pending') AS pending_renewals
                FROM workspaces w'''


def state_filter(state: str, now: float, grace_days: int) -> tuple:
    soon, lapsed = now + EXPIRING_DAYS * DAY, now - grace_days * DAY
    return {
        'none': ('w.member_until IS NULL', []),
        'active': ('w.member_until>?', [soon]),
        'expiring': ('w.member_until>? AND w.member_until<=?', [now, soon]),
        'grace': ('w.member_until<=? AND w.member_until>?', [now, lapsed]),
        'expired': ('w.member_until<=?', [lapsed]),
    }[state]


def member_out(row, now: float) -> dict:
    return {**dict(row), **summary_of(row['member_since'], row['member_until'], now)}


@admin.get('/memberships')
def members(ctx: Ctx = Depends(platform_admin), state: MemberFilter = 'all', q: str = '', limit: int = 50, offset: int = 0):
    """Homes and their membership, soonest to end first. Search by home name or owner e-mail."""
    limit, offset, now = max(1, min(limit, 200)), max(0, offset), time.time()
    grace = config.settings.membership_grace_days
    where, params = [], []
    if state != 'all':
        clause, values = state_filter(state, now, grace)
        where.append(clause)
        params += values
    if q.strip():
        like = f'%{q.strip().lower()}%'
        where.append('''(LOWER(w.name) LIKE ? OR EXISTS(SELECT 1 FROM memberships m JOIN users u ON u.id=m.user_id
                         WHERE m.workspace_id=w.id AND LOWER(u.email) LIKE ?))''')
        params += [like, like]
    clause = ' WHERE ' + ' AND '.join(where) if where else ''
    with core.db() as conn:
        total = conn.execute('SELECT COUNT(*) FROM workspaces w' + clause, params).fetchone()[0]
        rows = conn.execute(MEMBER_SQL + clause + ' ORDER BY CASE WHEN w.member_until IS NULL THEN 1 ELSE 0 END, w.member_until, w.created_at LIMIT ? OFFSET ?',
                            (*params, limit, offset)).fetchall()
        counts = {}
        for name in ('none', 'active', 'expiring', 'grace', 'expired'):
            sql, values = state_filter(name, now, grace)
            counts[name] = conn.execute('SELECT COUNT(*) FROM workspaces w WHERE ' + sql, values).fetchone()[0]
    return {'total': total, 'counts': counts, 'items': [member_out(r, now) for r in rows]}


@admin.get('/memberships/{workspace_id}')
def member_detail(workspace_id: str, ctx: Ctx = Depends(platform_admin)):
    """One home's membership with its history and renewal requests."""
    now = time.time()
    with core.db() as conn:
        row = conn.execute(MEMBER_SQL + ' WHERE w.id=?', (workspace_id,)).fetchone()
        if not row:
            raise HTTPException(404, 'workspace_not_found')
        events = [dict(r) for r in conn.execute(
            '''SELECT e.*, u.email AS actor_email FROM member_events e LEFT JOIN users u ON u.id=e.actor_user_id
               WHERE e.workspace_id=? ORDER BY e.created_at DESC LIMIT ?''', (workspace_id, EVENT_LIMIT))]
        renewals = [renewal_out(r, staff=True) for r in conn.execute(
            'SELECT * FROM member_renewals WHERE workspace_id=? ORDER BY created_at DESC LIMIT 20', (workspace_id,))]
    return {**member_out(row, now), 'events': events, 'renewals': renewals}


class Adjustment(BaseModel):
    days: int = Field(ge=-3650, le=3650)
    note: str = Field(min_length=1, max_length=500)


@admin.post('/memberships/{workspace_id}/adjust')
def adjust(workspace_id: str, req: Adjustment, ctx: Ctx = Depends(platform_admin)):
    """Add days (a gift, compensation, an offline deal) or remove days. The note is kept in the history."""
    note = req.note.strip()
    if req.days == 0 or not note:
        raise HTTPException(422, 'adjustment_required')
    with core.db() as conn:
        conn.begin_immediate()
        change = extend(conn, workspace_id, 'adjustment', req.days, note=note, actor=ctx.user_id)
        platform_record(ctx, 'membership.adjusted', workspace_id, {'days': req.days, 'note': note, 'until': change['until_after']}, conn=conn)
        row = conn.execute(MEMBER_SQL + ' WHERE w.id=?', (workspace_id,)).fetchone()
    return member_out(row, time.time())


# ---------------------------------------------------------------- console: plans

class PlanRequest(BaseModel):
    name_zh: str = Field(min_length=1, max_length=60)
    name_en: str = Field(min_length=1, max_length=60)
    summary_zh: str = Field(default='', max_length=300)
    summary_en: str = Field(default='', max_length=300)
    days: int = Field(ge=1, le=3650)
    price_cents: int = Field(ge=0, le=100_000_00)
    active: bool = True
    sort: int = Field(default=0, ge=0, le=999)


def clean_plan(req: PlanRequest) -> dict:
    data = req.model_dump()
    for key in ('name_zh', 'name_en', 'summary_zh', 'summary_en'):
        data[key] = data[key].strip()
    if not data['name_zh'] or not data['name_en']:
        raise HTTPException(422, 'metadata_required')
    data['active'] = int(data['active'])
    return data


@admin.get('/member-plans')
def admin_plans(ctx: Ctx = Depends(platform_admin)):
    with core.db() as conn:
        return {'currency': 'CNY', 'items': [plan_out(r) for r in conn.execute('SELECT * FROM member_plans ORDER BY sort, days')]}


@admin.post('/member-plans', status_code=201)
def create_plan(req: PlanRequest, ctx: Ctx = Depends(platform_admin)):
    data, plan_id, now = clean_plan(req), 'plan_' + secrets.token_hex(6), time.time()
    with core.db() as conn:
        conn.execute(f'''INSERT INTO member_plans(id,{",".join(data)},created_at,updated_at) VALUES(?,{",".join("?" * len(data))},?,?)''',
                     (plan_id, *data.values(), now, now))
        platform_record(ctx, 'membership.plan_created', plan_id, {'days': data['days'], 'price_cents': data['price_cents']}, conn=conn)
        return plan_out(conn.execute('SELECT * FROM member_plans WHERE id=?', (plan_id,)).fetchone())


@admin.put('/member-plans/{plan_id}')
def update_plan(plan_id: str, req: PlanRequest, ctx: Ctx = Depends(platform_admin)):
    """Change a plan. Requests already sent keep the name, length and price they were made with."""
    data = clean_plan(req)
    with core.db() as conn:
        changed = conn.execute(f'UPDATE member_plans SET {",".join(f"{k}=?" for k in data)}, updated_at=? WHERE id=?',
                               (*data.values(), time.time(), plan_id)).rowcount
        if not changed:
            raise HTTPException(404, 'plan_not_found')
        platform_record(ctx, 'membership.plan_updated', plan_id, {'days': data['days'], 'price_cents': data['price_cents'], 'active': bool(data['active'])}, conn=conn)
        return plan_out(conn.execute('SELECT * FROM member_plans WHERE id=?', (plan_id,)).fetchone())


@admin.delete('/member-plans/{plan_id}')
def delete_plan(plan_id: str, ctx: Ctx = Depends(platform_admin)):
    with core.db() as conn:
        if not conn.execute('DELETE FROM member_plans WHERE id=?', (plan_id,)).rowcount:
            raise HTTPException(404, 'plan_not_found')
        platform_record(ctx, 'membership.plan_deleted', plan_id, conn=conn)
    return {'status': 'deleted'}


# ---------------------------------------------------------------- console: renewal requests

RenewalFilter = Literal['pending', 'confirmed', 'rejected', 'cancelled', 'all']
RENEWAL_SQL = '''SELECT r.*, w.name AS home, w.member_until, u.email AS requester_email, u.name AS requester_name
                 FROM member_renewals r JOIN workspaces w ON w.id=r.workspace_id LEFT JOIN users u ON u.id=r.user_id'''


@admin.get('/member-renewals')
def renewals(ctx: Ctx = Depends(platform_admin), status: RenewalFilter = 'pending', q: str = ''):
    """Renewal requests; pending ones oldest first (a queue), the rest newest first."""
    where, params = [], []
    if status != 'all':
        where.append('r.status=?')
        params.append(status)
    if q.strip():
        like = f'%{q.strip().lower()}%'
        where.append('(LOWER(r.number) LIKE ? OR LOWER(w.name) LIKE ? OR LOWER(u.email) LIKE ?)')
        params += [like, like, like]
    clause = ' WHERE ' + ' AND '.join(where) if where else ''
    order = 'r.created_at' if status == 'pending' else 'r.created_at DESC'
    with core.db() as conn:
        rows = conn.execute(f'{RENEWAL_SQL}{clause} ORDER BY {order} LIMIT 500', params).fetchall()
        counts = {r['status']: r['n'] for r in conn.execute('SELECT status, COUNT(*) AS n FROM member_renewals GROUP BY status')}
        revenue = conn.execute("SELECT COALESCE(SUM(price_cents),0) FROM member_renewals WHERE status='confirmed'").fetchone()[0]
    return {'currency': 'CNY', 'counts': {s: counts.get(s, 0) for s in ('pending', 'confirmed', 'rejected', 'cancelled')},
            'confirmed_cents': int(revenue), 'items': [renewal_out(r, staff=True) for r in rows]}


class Confirmation(BaseModel):
    payment_reference: str = Field(min_length=1, max_length=120)
    admin_note: str = Field(default='', max_length=500)


class Rejection(BaseModel):
    admin_note: str = Field(min_length=1, max_length=500)


def pending_renewal(conn, renewal_id: str):
    row = conn.execute('SELECT * FROM member_renewals WHERE id=?', (renewal_id,)).fetchone()
    if not row:
        raise HTTPException(404, 'renewal_not_found')
    if row['status'] != 'pending':
        raise HTTPException(409, 'renewal_locked')
    return row


@admin.post('/member-renewals/{renewal_id}/confirm')
def confirm_renewal(renewal_id: str, req: Confirmation, ctx: Ctx = Depends(platform_admin)):
    """The payment arrived: extend the home's membership by the plan's days and record the payment reference."""
    reference = req.payment_reference.strip()
    if not reference:
        raise HTTPException(422, 'reference_required')
    now = time.time()
    with core.db() as conn:
        conn.begin_immediate()
        row = pending_renewal(conn, renewal_id)
        change = extend(conn, row['workspace_id'], 'renewal', row['days'], reference=row['number'], actor=ctx.user_id, now=now)
        conn.execute('''UPDATE member_renewals SET status='confirmed', decided_at=?, decided_by=?, payment_reference=?, admin_note=?,
                        period_start=?, period_end=? WHERE id=?''',
                     (now, ctx.user_id, reference, req.admin_note.strip(), change['until_after'] - row['days'] * DAY, change['until_after'], renewal_id))
        from . import billing
        billing.record_membership_renewal(conn, row, reference, ctx.user_id, now)
        platform_record(ctx, 'membership.renewal_confirmed', row['number'],
                        {'workspace': row['workspace_id'], 'days': row['days'], 'price_cents': row['price_cents'], 'until': change['until_after']}, conn=conn)
        return renewal_out(conn.execute(RENEWAL_SQL + ' WHERE r.id=?', (renewal_id,)).fetchone(), staff=True)


@admin.post('/member-renewals/{renewal_id}/reject')
def reject_renewal(renewal_id: str, req: Rejection, ctx: Ctx = Depends(platform_admin)):
    """Close a request without extending (no payment, duplicate, ...). The member sees the note."""
    note = req.admin_note.strip()
    if not note:
        raise HTTPException(422, 'review_note_required')
    with core.db() as conn:
        conn.begin_immediate()
        row = pending_renewal(conn, renewal_id)
        conn.execute("UPDATE member_renewals SET status='rejected', decided_at=?, decided_by=?, admin_note=? WHERE id=?",
                     (time.time(), ctx.user_id, note, renewal_id))
        platform_record(ctx, 'membership.renewal_rejected', row['number'], {'workspace': row['workspace_id'], 'note': note}, conn=conn)
        return renewal_out(conn.execute(RENEWAL_SQL + ' WHERE r.id=?', (renewal_id,)).fetchone(), staff=True)
