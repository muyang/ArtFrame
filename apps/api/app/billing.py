"""One money ledger for memberships, spaces and creator tools.

Payments are recorded in billing_orders and billing_transactions. Membership renewals also remain in
member_renewals, which is the request-and-history store the member and staff already use; confirming a
renewal writes the paid ledger entry here. Future providers and products add orders and transactions to
these same two tables.
"""
from __future__ import annotations

import csv
import io
import json
import secrets
import time
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import Response
from pydantic import BaseModel, Field

from . import config
from . import main as core
from . import billing_stripe
from .auth import Ctx, audit, platform_admin, platform_record

router = APIRouter(tags=['Billing'])
admin = APIRouter(tags=['Admin portal'])

ORDER_COLUMNS = ('id', 'number', 'owner_type', 'owner_id', 'product', 'source_ref', 'description_zh', 'description_en',
                 'amount_cents', 'currency', 'status', 'provider', 'provider_ref', 'created_at', 'paid_at', 'cancelled_at',
                 'refunded_at')
ORDER_SQL = '''SELECT o.*, u.email AS created_by_email,
                      CASE WHEN o.owner_type='workspace' THEN (SELECT w.name FROM workspaces w WHERE w.id=o.owner_id)
                           WHEN o.owner_type='user' THEN (SELECT x.email FROM users x WHERE x.id=o.owner_id)
                           ELSE '' END AS owner_name
               FROM billing_orders o LEFT JOIN users u ON u.id=o.created_by'''


def order_out(row) -> dict:
    data = {key: row[key] for key in ORDER_COLUMNS}
    data['created_by_email'] = row['created_by_email'] if 'created_by_email' in row.keys() else None
    data['owner_name'] = row['owner_name'] if 'owner_name' in row.keys() else ''
    return data


def next_order_number(conn, now: float) -> str:
    day = time.strftime('%y%m%d', time.localtime(now))
    for _ in range(50):
        number = f'BO{day}-{secrets.randbelow(10000):04d}'
        if not conn.execute('SELECT 1 FROM billing_orders WHERE number=?', (number,)).fetchone():
            return number
    raise HTTPException(503, 'order_number_unavailable')


def create_pending_order(conn, *, owner_type: str, owner_id: str, product: str, description_zh: str, description_en: str,
                         amount_cents: int, currency: str, provider: str, metadata: dict, created_by: str, now: float):
    """Create one unpaid order. source_ref is the order id until a provider supplies its own id."""
    order_id = 'bo_' + secrets.token_hex(10)
    number = next_order_number(conn, now)
    conn.execute('''INSERT INTO billing_orders(id,number,owner_type,owner_id,product,source_ref,description_zh,description_en,
                                                    amount_cents,currency,status,provider,metadata,created_by,created_at)
                    VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)''',
                 (order_id, number, owner_type, owner_id, product, order_id, description_zh, description_en, amount_cents,
                  currency, 'pending', provider, json.dumps(metadata, ensure_ascii=False), created_by, now))
    return conn.execute(ORDER_SQL + ' WHERE o.id=?', (order_id,)).fetchone()


def record_paid_manual_order(conn, *, owner_type: str, owner_id: str, product: str, description_zh: str, description_en: str,
                             amount_cents: int, currency: str, provider_ref: str, metadata: dict, created_by: str, now: float):
    """Create one offline-paid order (used when an administrator has already received the money)."""
    order = create_pending_order(conn, owner_type=owner_type, owner_id=owner_id, product=product, description_zh=description_zh,
                                 description_en=description_en, amount_cents=amount_cents, currency=currency, provider='manual',
                                 metadata=metadata, created_by=created_by, now=now)
    conn.execute("UPDATE billing_orders SET status='paid', provider_ref=?, paid_at=? WHERE id=?", (provider_ref, now, order['id']))
    conn.execute('''INSERT INTO billing_transactions(id,order_id,kind,amount_cents,currency,provider,provider_ref,status,note,created_by,created_at)
                    VALUES(?,?,?,?,?,?,?,?,?,?,?)''',
                 ('bt_' + secrets.token_hex(10), order['id'], 'payment', amount_cents, currency, 'manual', provider_ref,
                  'succeeded', '', created_by, now))
    return conn.execute(ORDER_SQL + ' WHERE o.id=?', (order['id'],)).fetchone()


def record_membership_renewal(conn, renewal, reference: str, actor_user_id, now: float) -> str:
    """Write the paid ledger entry for a confirmed membership renewal, once."""
    existing = conn.execute("SELECT id FROM billing_orders WHERE product='membership' AND source_ref=?",
                            (renewal['id'],)).fetchone()
    if existing:
        return existing['id']
    order_id = 'bo_' + secrets.token_hex(10)
    metadata = {'plan_id': renewal['plan_id'], 'days': renewal['days'], 'renewal_id': renewal['id'],
                'renewal_number': renewal['number'], 'period_start': renewal['period_start'],
                'period_end': renewal['period_end']}
    paid_at = renewal['decided_at'] or now
    conn.execute('''INSERT INTO billing_orders(id,number,owner_type,owner_id,product,source_ref,description_zh,description_en,
                                                    amount_cents,currency,status,provider,provider_ref,metadata,created_by,created_at,paid_at)
                    VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)''',
                 (order_id, 'BO-' + renewal['number'], 'workspace', renewal['workspace_id'], 'membership', renewal['id'],
                  renewal['plan_name_zh'], renewal['plan_name_en'], renewal['price_cents'], 'CNY', 'paid', 'manual',
                  reference, json.dumps(metadata, ensure_ascii=False), actor_user_id, renewal['created_at'], paid_at))
    conn.execute('''INSERT INTO billing_transactions(id,order_id,kind,amount_cents,currency,provider,provider_ref,status,note,created_by,created_at)
                    VALUES(?,?,?,?,?,?,?,?,?,?,?)''',
                 ('bt_' + secrets.token_hex(10), order_id, 'payment', renewal['price_cents'], 'CNY', 'manual', reference,
                  'succeeded', '', actor_user_id, paid_at))
    return order_id


@router.post('/billing/stripe/webhook')
async def stripe_webhook(request: Request):
    """Stripe calls this after a Checkout Session is paid, expires, or pays asynchronously."""
    payload = await request.body()
    try:
        billing_stripe.verify_webhook(payload, request.headers.get('stripe-signature', ''), now=time.time())
    except billing_stripe.StripeError as error:
        raise HTTPException(503 if error.code == 'billing_not_configured' else 400, error.code)
    try:
        event = json.loads(payload)
    except ValueError:
        raise HTTPException(400, 'invalid_event')
    kind = event.get('type') or ''
    session = (event.get('data') or {}).get('object') or {}
    if kind == 'checkout.session.expired':
        order_id = (session.get('metadata') or {}).get('order_id') or session.get('client_reference_id')
        if order_id:
            with core.db() as conn:
                conn.execute("UPDATE billing_orders SET status='cancelled', cancelled_at=? WHERE id=? AND status='pending'",
                             (time.time(), order_id))
        return {'received': True}
    if kind not in ('checkout.session.completed', 'checkout.session.async_payment_succeeded'):
        return {'received': True}
    if session.get('payment_status') != 'paid':
        return {'received': True}
    order_id = (session.get('metadata') or {}).get('order_id') or session.get('client_reference_id')
    session_id = session.get('id') or ''
    if not order_id or not session_id:
        raise HTTPException(400, 'order_reference_missing')
    now = time.time()
    with core.db() as conn:
        conn.begin_immediate()
        order = conn.execute('SELECT * FROM billing_orders WHERE id=?', (order_id,)).fetchone()
        if not order:
            raise HTTPException(404, 'order_not_found')
        if order['status'] == 'paid':
            return {'received': True}
        if order['status'] == 'refunded':
            raise HTTPException(409, 'order_already_refunded')
        if order['provider'] != 'stripe' or order['product'] != 'membership':
            raise HTTPException(409, 'order_not_payable')
        if order['checkout_session'] and order['checkout_session'] != session_id:
            raise HTTPException(409, 'checkout_session_mismatch')
        if order['amount_cents'] != int(session.get('amount_total') or 0) or order['currency'].lower() != str(session.get('currency') or '').lower():
            raise HTTPException(409, 'billing_amount_mismatch')
        if order['owner_type'] != 'workspace':
            raise HTTPException(409, 'order_not_payable')
        try:
            metadata = json.loads(order['metadata'] or '{}')
            days = int(metadata.get('days') or 0)
        except (TypeError, ValueError):
            days = 0
        if days <= 0:
            raise HTTPException(409, 'order_not_payable')
        from . import membership
        membership.extend(conn, order['owner_id'], 'renewal', days, reference=order['number'], note='Stripe Checkout',
                          actor=order['created_by'], now=now)
        conn.execute("UPDATE billing_orders SET status='paid', provider='stripe', provider_ref=?, paid_at=?, checkout_url='' WHERE id=?",
                     (session_id, now, order_id))
        conn.execute('''INSERT INTO billing_transactions(id,order_id,kind,amount_cents,currency,provider,provider_ref,status,note,created_by,created_at)
                        VALUES(?,?,?,?,?,?,?,?,?,?,?)''',
                     ('bt_' + secrets.token_hex(10), order_id, 'payment', order['amount_cents'], order['currency'], 'stripe',
                      session_id, 'succeeded', '', order['created_by'], now))
        audit(conn, order['owner_id'], None, 'billing.membership_paid', order['number'],
              {'order': order_id, 'session': session_id, 'days': days, 'amount_cents': order['amount_cents']})
    return {'received': True}


class RefundRequest(BaseModel):
    reason: str = Field(min_length=1, max_length=500)
    reference: str = Field(default='', max_length=120)
    remove_membership_days: bool = True


class MarkPaidRequest(BaseModel):
    payment_reference: str = Field(min_length=1, max_length=120)


class StripeSettingsRequest(BaseModel):
    secret_key: Optional[str] = Field(default=None, max_length=400)
    webhook_secret: Optional[str] = Field(default=None, max_length=400)


def _refundable_membership_days(order) -> int:
    try:
        return int(json.loads(order['metadata'] or '{}').get('days') or 0)
    except (TypeError, ValueError):
        return 0


@admin.post('/billing/orders/{order_id}/refund')
def refund_order(order_id: str, req: RefundRequest, ctx: Ctx = Depends(platform_admin)):
    """Full refund of a paid membership order, through Stripe when it was paid online.

    The order is marked refunded and a refund transaction is appended. The membership days credited by the
    order are removed by default; the administrator can keep them by clearing remove_membership_days. A manual
    order is only recorded here - the platform does not move money for an offline payment.
    """
    reason = req.reason.strip()
    if not reason:
        raise HTTPException(422, 'refund_reason_required')
    reference = req.reference.strip()
    now = time.time()
    with core.db() as conn:
        order = conn.execute(ORDER_SQL + ' WHERE o.id=?', (order_id,)).fetchone()
    if not order:
        raise HTTPException(404, 'order_not_found')
    if order['status'] != 'paid':
        raise HTTPException(409, 'order_not_paid')
    if order['product'] != 'membership' or order['provider'] not in ('stripe', 'manual'):
        raise HTTPException(409, 'order_not_refundable')
    days = _refundable_membership_days(order)
    if req.remove_membership_days and days <= 0:
        raise HTTPException(409, 'order_not_refundable')
    refund_reference = reference
    if order['provider'] == 'stripe':
        if not billing_stripe.secret_key():
            raise HTTPException(503, 'billing_not_configured')
        try:
            refund = billing_stripe.refund_checkout(order, order['amount_cents'])
        except billing_stripe.StripeError as error:
            raise HTTPException(503, error.code)
        refund_reference = str(refund.get('id') or '')
    with core.db() as conn:
        conn.begin_immediate()
        current = conn.execute('SELECT * FROM billing_orders WHERE id=?', (order_id,)).fetchone()
        if not current:
            raise HTTPException(404, 'order_not_found')
        if current['status'] != 'paid':
            raise HTTPException(409, 'order_not_paid')
        days = _refundable_membership_days(current)
        removed = False
        if req.remove_membership_days and days > 0 and current['owner_type'] == 'workspace':
            member = conn.execute('SELECT member_until FROM workspaces WHERE id=?', (current['owner_id'],)).fetchone()
            if member and member['member_until'] is not None:
                from . import membership
                membership.extend(conn, current['owner_id'], 'adjustment', -days, reference=current['number'],
                                  note='Refund: ' + reason, actor=ctx.user_id, now=now)
                removed = True
        conn.execute("UPDATE billing_orders SET status='refunded', refunded_at=?, checkout_url='' WHERE id=?",
                     (now, order_id))
        conn.execute('''INSERT INTO billing_transactions(id,order_id,kind,amount_cents,currency,provider,provider_ref,status,note,created_by,created_at)
                        VALUES(?,?,?,?,?,?,?,?,?,?,?)''',
                     ('bt_' + secrets.token_hex(10), order_id, 'refund', current['amount_cents'], current['currency'],
                      current['provider'], refund_reference, 'succeeded', reason, ctx.user_id, now))
        platform_record(ctx, 'billing.order_refunded', current['number'],
                        {'order': order_id, 'amount_cents': current['amount_cents'], 'provider': current['provider'],
                         'refund_reference': refund_reference, 'days_removed': days if removed else 0,
                         'reason': reason}, conn=conn)
    updated = None
    with core.db() as conn:
        updated = conn.execute(ORDER_SQL + ' WHERE o.id=?', (order_id,)).fetchone()
    return {'order': order_out(updated), 'days_removed': days if removed else 0}


@admin.post('/billing/orders/{order_id}/mark-paid')
def mark_space_order_paid(order_id: str, req: MarkPaidRequest, ctx: Ctx = Depends(platform_admin)):
    """Record an offline payment for a pending space order. The setup order activates the space."""
    reference = req.payment_reference.strip()
    if not reference:
        raise HTTPException(422, 'reference_required')
    now = time.time()
    with core.db() as conn:
        conn.begin_immediate()
        order = conn.execute('SELECT * FROM billing_orders WHERE id=?', (order_id,)).fetchone()
        if not order:
            raise HTTPException(404, 'order_not_found')
        if order['status'] != 'pending':
            raise HTTPException(409, 'order_not_pending')
        if order['product'] != 'space' or order['provider'] != 'manual':
            raise HTTPException(409, 'order_not_manually_payable')
        try:
            metadata = json.loads(order['metadata'] or '{}')
        except (TypeError, ValueError):
            metadata = {}
        space_id = metadata.get('space_id')
        if not space_id:
            raise HTTPException(409, 'space_not_found')
        conn.execute("UPDATE billing_orders SET status='paid', provider_ref=?, paid_at=? WHERE id=?",
                     (reference, now, order_id))
        conn.execute('''INSERT INTO billing_transactions(id,order_id,kind,amount_cents,currency,provider,provider_ref,status,note,created_by,created_at)
                        VALUES(?,?,?,?,?,?,?,?,?,?,?)''',
                     ('bt_' + secrets.token_hex(10), order_id, 'payment', order['amount_cents'], order['currency'], 'manual',
                      reference, 'succeeded', '', ctx.user_id, now))
        if metadata.get('kind') == 'setup':
            conn.execute("UPDATE spaces SET status='active', started_at=?, updated_at=? WHERE id=? AND status='onboarding'",
                         (now, now, space_id))
        platform_record(ctx, 'billing.space_order_paid', order['number'],
                        {'order': order_id, 'space': space_id, 'reference': reference, 'amount_cents': order['amount_cents'],
                         'kind': metadata.get('kind', '')}, conn=conn)
    with core.db() as conn:
        updated = conn.execute(ORDER_SQL + ' WHERE o.id=?', (order_id,)).fetchone()
    return order_out(updated)


@admin.get('/billing/stripe')
def stripe_settings(ctx: Ctx = Depends(platform_admin)):
    return billing_stripe.out()


@admin.put('/billing/stripe')
def save_stripe_settings(req: StripeSettingsRequest, ctx: Ctx = Depends(platform_admin)):
    """Save Stripe keys in site settings; empty or omitted fields keep or clear the admin override."""
    saved = config.stored('stripe_settings') or {}
    if not isinstance(saved, dict):
        saved = {}
    changed = []
    if req.secret_key is not None:
        value = req.secret_key.strip()
        if value and not (value.startswith(('sk_test_', 'sk_live_', 'rk_test_', 'rk_live_')) and len(value) >= 12):
            raise HTTPException(422, 'stripe_secret_invalid')
        if value:
            saved['secret_key'] = value
        else:
            saved.pop('secret_key', None)
        changed.append('secret_key')
    if req.webhook_secret is not None:
        value = req.webhook_secret.strip()
        if value and not (value.startswith('whsec_') and len(value) >= 12):
            raise HTTPException(422, 'stripe_webhook_invalid')
        if value:
            saved['webhook_secret'] = value
        else:
            saved.pop('webhook_secret', None)
        changed.append('webhook_secret')
    with core.db() as conn:
        if saved:
            conn.execute("""INSERT INTO platform_settings(key,value,updated_by,updated_at) VALUES(?,?,?,?)
                            ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated_by=excluded.updated_by,
                              updated_at=excluded.updated_at""",
                         ('stripe_settings', json.dumps(saved), ctx.user_id, time.time()))
        else:
            conn.execute("DELETE FROM platform_settings WHERE key='stripe_settings'")
        platform_record(ctx, 'billing.stripe_updated', 'stripe_settings',
                        {'changed': changed, 'secret_configured': bool(saved.get('secret_key')),
                         'webhook_configured': bool(saved.get('webhook_secret'))}, conn=conn)
    return billing_stripe.out()


@admin.delete('/billing/stripe')
def clear_stripe_settings(ctx: Ctx = Depends(platform_admin)):
    with core.db() as conn:
        conn.execute("DELETE FROM platform_settings WHERE key='stripe_settings'")
        platform_record(ctx, 'billing.stripe_cleared', 'stripe_settings', conn=conn)
    return billing_stripe.out()


@admin.get('/billing/orders')
def billing_orders(limit: int = 200, ctx: Ctx = Depends(platform_admin)):
    limit = max(1, min(limit, 500))
    with core.db() as conn:
        rows = conn.execute(ORDER_SQL + ' ORDER BY o.created_at DESC LIMIT ?', (limit,)).fetchall()
        totals = [{'currency': r['currency'], 'orders': int(r['orders']), 'cents': int(r['cents'])}
                  for r in conn.execute('''SELECT currency, COUNT(*) AS orders, COALESCE(SUM(amount_cents),0) AS cents
                                           FROM billing_orders WHERE status='paid' GROUP BY currency ORDER BY currency''')]
        total = conn.execute('SELECT COUNT(*) FROM billing_orders').fetchone()[0]
    return {'items': [order_out(r) for r in rows], 'totals': totals, 'total': int(total)}


@admin.get('/billing/orders.csv')
def billing_orders_csv(ctx: Ctx = Depends(platform_admin)):
    with core.db() as conn:
        rows = conn.execute(ORDER_SQL + ' ORDER BY o.created_at DESC').fetchall()
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(['number', 'created', 'paid', 'product', 'description', 'owner', 'amount', 'currency', 'status',
                     'provider', 'provider_reference'])
    for row in rows:
        writer.writerow([row['number'], time.strftime('%Y-%m-%d %H:%M', time.localtime(row['created_at'])),
                         time.strftime('%Y-%m-%d %H:%M', time.localtime(row['paid_at'])) if row['paid_at'] else '',
                         row['product'], row['description_en'] or row['description_zh'], row['owner_name'],
                         f"{row['amount_cents'] / 100:.2f}", row['currency'], row['status'], row['provider'],
                         row['provider_ref']])
    platform_record(ctx, 'billing.orders_exported', 'all', {'rows': len(rows)})
    return Response('﻿' + out.getvalue(), media_type='text/csv; charset=utf-8',
                    headers={'Content-Disposition': 'attachment; filename="miowl-billing-orders.csv"'})


@admin.get('/billing/reconciliation')
def billing_reconciliation(ctx: Ctx = Depends(platform_admin)):
    """Internal ledger consistency check: order state versus succeeded payment/refund transactions.

    This is not a bank or Stripe statement reconciliation; it can prove the internal ledger agrees with itself,
    not that an external provider's balance has been compared.
    """
    now = time.time()
    with core.db() as conn:
        orders = conn.execute(ORDER_SQL + ' ORDER BY o.created_at DESC').fetchall()
        transactions = conn.execute('''SELECT order_id, kind, currency, status, COUNT(*) AS rows,
                                              COALESCE(SUM(amount_cents),0) AS cents
                                       FROM billing_transactions
                                       GROUP BY order_id, kind, currency, status''').fetchall()
        workspace_ids = {row['id'] for row in conn.execute('SELECT id FROM workspaces')}
        user_ids = {row['id'] for row in conn.execute('SELECT id FROM users')}

    by_order: dict = {}
    for row in transactions:
        by_order.setdefault(row['order_id'], []).append(row)
    order_ids = {order['id'] for order in orders}
    orphans = sorted(order_id for order_id in by_order if order_id not in order_ids)

    anomalies = []
    counts = {'pending': 0, 'paid': 0, 'cancelled': 0, 'refunded': 0}
    for order in orders:
        if order['status'] in counts:
            counts[order['status']] += 1
        rows = by_order.get(order['id'], [])
        payments = [row for row in rows if row['kind'] == 'payment' and row['status'] == 'succeeded']
        refunds = [row for row in rows if row['kind'] == 'refund' and row['status'] == 'succeeded']
        payment_count = sum(int(row['rows']) for row in payments)
        refund_count = sum(int(row['rows']) for row in refunds)
        payment_cents = sum(int(row['cents']) for row in payments)
        refund_cents = sum(int(row['cents']) for row in refunds)
        issues = []
        expected_payment = order['amount_cents'] if order['status'] in ('paid', 'refunded') else 0
        expected_refund = order['amount_cents'] if order['status'] == 'refunded' else 0
        if payment_cents != expected_payment:
            issues.append('payment_total_mismatch')
        if refund_cents != expected_refund:
            issues.append('refund_total_mismatch')
        if order['status'] in ('pending', 'cancelled') and (payment_cents or refund_cents):
            issues.append('unexpected_money_movement')
        if order['status'] in ('paid', 'refunded') and not payment_count:
            issues.append('missing_payment')
        if order['status'] == 'refunded' and not refund_count:
            issues.append('missing_refund')
        if payment_count > 1:
            issues.append('duplicate_payment')
        if refund_count > 1:
            issues.append('duplicate_refund')
        if any(row['currency'] != order['currency'] for row in rows if row['status'] == 'succeeded'):
            issues.append('currency_mismatch')
        if order['status'] in ('paid', 'refunded') and not order['paid_at']:
            issues.append('paid_at_missing')
        if order['status'] == 'refunded' and not order['refunded_at']:
            issues.append('refunded_at_missing')
        owner = order['owner_id'] if order['owner_type'] in ('workspace', 'user') else None
        if not owner or (order['owner_type'] == 'workspace' and owner not in workspace_ids) or (
                order['owner_type'] == 'user' and owner not in user_ids):
            issues.append('owner_missing')
        if issues:
            anomalies.append({'id': order['id'], 'number': order['number'], 'product': order['product'],
                              'status': order['status'], 'owner_name': order['owner_name'], 'owner_type': order['owner_type'],
                              'owner_id': order['owner_id'], 'amount_cents': order['amount_cents'],
                              'currency': order['currency'], 'payment_cents': payment_cents, 'refund_cents': refund_cents,
                              'provider': order['provider'], 'created_at': order['created_at'],
                              'issues': sorted(set(issues))})
    return {'checked_at': now, 'ok': not anomalies and not orphans, 'anomalies': anomalies,
            'orphan_transaction_orders': orphans,
            'summary': {'orders': len(orders), 'by_status': counts, 'payment_transactions': sum(len([r for r in rows if r['kind'] == 'payment' and r['status'] == 'succeeded']) for rows in by_order.values()),
                        'refund_transactions': sum(len([r for r in rows if r['kind'] == 'refund' and r['status'] == 'succeeded']) for rows in by_order.values()),
                        'anomalies': len(anomalies) + len(orphans)}}
