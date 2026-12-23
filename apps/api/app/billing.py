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

from fastapi import APIRouter, Depends
from fastapi.responses import Response

from . import main as core
from .auth import Ctx, platform_admin, platform_record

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
