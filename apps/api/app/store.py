"""Hardware store for the buyer website, and its management in the content console.

- `router` (mounted at /api/v1/store): the frame line-up (public) and a signed-in buyer's order requests.
- `admin` (mounted at /api/v1/admin, staff role 'admin'): edit products and prices, work through orders.

There is no online payment in the pilot. An order is a request at the listed price; the team contacts the buyer to
take payment and arrange delivery, then moves the order new -> confirmed -> shipped (with tracking) -> delivered.
Buyers may cancel while an order is still new; administrators may cancel until it ships.

Products marked `concept` are prototypes: the buyer website can show them and take a trial registration, but an
order is refused. This keeps a concept catalogue honest until a batch has a cost, a delivery date and a support plan.
"""
from __future__ import annotations

import csv
import io
import re
import secrets
import time
from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import Response
from pydantic import BaseModel, Field

from . import growth
from . import main as core
from .auth import EMAIL as EMAIL_RE, Ctx, audit, authenticated, client_ip, create_workspace, limiter, platform_admin, platform_record

router = APIRouter(tags=['Store'])
admin = APIRouter(tags=['Admin portal'])

Stock = Literal['in_stock', 'preorder', 'sold_out']
Status = Literal['new', 'confirmed', 'shipped', 'delivered', 'cancelled']
MAX_QUANTITY = 10
MAX_OPEN_ORDERS = 3
# Where an administrator may move an order from each state.
TRANSITIONS = {'new': {'confirmed', 'cancelled'}, 'confirmed': {'shipped', 'cancelled'}, 'shipped': {'delivered'},
               'delivered': set(), 'cancelled': set()}
STAMP = {'confirmed': 'confirmed_at', 'shipped': 'shipped_at', 'delivered': 'delivered_at', 'cancelled': 'cancelled_at'}
PRODUCT_FIELDS = ('id', 'name_zh', 'name_en', 'summary_zh', 'summary_en', 'specs_zh', 'specs_en', 'price_cents', 'aspect',
                  'orientation', 'panels', 'finish', 'stock', 'concept', 'active', 'sort', 'updated_at')
ORDER_FIELDS = ('id', 'number', 'product_id', 'product_name_zh', 'product_name_en', 'unit_price_cents', 'quantity', 'total_cents',
                'contact_name', 'phone', 'address', 'note', 'status', 'tracking', 'cancelled_by', 'created_at', 'updated_at',
                'confirmed_at', 'shipped_at', 'delivered_at', 'cancelled_at')


def product_out(row) -> dict:
    data = {k: row[k] for k in PRODUCT_FIELDS}
    data['active'], data['concept'] = bool(data['active']), bool(data['concept'])
    return data


def public_product(row) -> dict:
    """The buyer-facing product: prototypes say so instead of advertising stock they cannot ship."""
    data = product_out(row)
    if data['concept']:
        data['stock'] = 'concept'
    return data


def order_out(row, staff: bool = False) -> dict:
    data = {k: row[k] for k in ORDER_FIELDS}
    if staff:
        data.update(admin_note=row['admin_note'], buyer_email=row['buyer_email'], buyer_name=row['buyer_name'], ref_code=row['ref_code'])
    return data


# ---------------------------------------------------------------- public catalogue

@router.get('/products')
def products():
    """Public: the frames on sale, in display order. Prices in fen (1/100 CNY)."""
    with core.db() as conn:
        rows = conn.execute('SELECT * FROM store_products WHERE active=1 ORDER BY sort, created_at').fetchall()
    return {'currency': 'CNY', 'items': [public_product(r) for r in rows]}


@router.get('/products/{product_id}')
def product(product_id: str):
    with core.db() as conn:
        row = conn.execute('SELECT * FROM store_products WHERE id=? AND active=1', (product_id,)).fetchone()
    if not row:
        raise HTTPException(404, 'product_not_found')
    return public_product(row)


# ---------------------------------------------------------------- trial registrations

class TrialRequest(BaseModel):
    product_id: str = Field(min_length=1, max_length=64)
    name: str = Field(min_length=1, max_length=80)
    email: str = Field(min_length=3, max_length=254)
    phone: str = Field(default='', max_length=30)
    city: str = Field(default='', max_length=80)
    note: str = Field(default='', max_length=1000)
    # Optional future-purchase intent. It is not an order, deposit or stock reservation.
    preorder: bool = False
    quantity: int = Field(default=0, ge=0, le=20)
    target_price_cents: Optional[int] = Field(default=None, ge=0, le=100_000_000)
    target_currency: Literal['CNY', 'USD'] = 'CNY'
    install_mode: Literal['', 'wall', 'desk', 'stand', 'other'] = ''
    wall_size: str = Field(default='', max_length=160)
    delivery_window: str = Field(default='', max_length=80)
    market: Literal['cn', 'na'] = 'cn'
    country: str = Field(default='', max_length=80)


TRIAL_FIELDS = ('id', 'product_id', 'name', 'email', 'phone', 'city', 'note', 'ref_code', 'created_at', 'preorder',
                'quantity', 'target_price_cents', 'target_currency', 'install_mode', 'wall_size', 'delivery_window',
                'market', 'country')
REVIEW_FIELDS = ('preorder_status', 'preorder_checked_at', 'preorder_checked_by', 'preorder_check_note')


def trial_out(row, staff: bool = False) -> dict:
    data = {k: row[k] for k in TRIAL_FIELDS}
    if staff:
        data.update(product_name_zh=row['product_name_zh'], product_name_en=row['product_name_en'])
        data.update({k: row[k] for k in REVIEW_FIELDS})
    return data


@router.post('/trials', status_code=201)
def register_trial(req: TrialRequest, request: Request):
    """Public: register interest in trying a concept prototype. Nothing is ordered, charged, shipped or reserved."""
    name, email = req.name.strip(), req.email.strip().lower()
    if not name:
        raise HTTPException(422, 'contact_required')
    if not EMAIL_RE.fullmatch(email):
        raise HTTPException(422, 'invalid_email')
    limiter.hit('store-trial:' + client_ip(request), 20, 3600)
    now = time.time()
    with core.db() as conn:
        item = conn.execute('SELECT id, concept FROM store_products WHERE id=? AND active=1', (req.product_id,)).fetchone()
        if not item:
            raise HTTPException(404, 'product_not_found')
        if not item['concept']:
            raise HTTPException(409, 'trial_not_open')
        ref = growth.ref_of(conn, request)
        preorder = bool(req.preorder)
        if preorder and req.quantity < 1:
            raise HTTPException(422, 'preorder_quantity_required')
        if preorder and not req.target_price_cents:
            raise HTTPException(422, 'preorder_price_required')
        quantity = req.quantity if preorder else 0
        target_price = req.target_price_cents if preorder else None
        target_currency = req.target_currency if preorder else 'CNY'
        install_mode = req.install_mode if preorder else ''
        wall_size = req.wall_size.strip() if preorder else ''
        delivery_window = req.delivery_window.strip() if preorder else ''
        conn.execute('''INSERT INTO store_trials(id,product_id,name,email,phone,city,note,ref_code,created_at,preorder,quantity,
                                                   target_price_cents,target_currency,install_mode,wall_size,delivery_window,market,country)
                        VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                        ON CONFLICT(product_id,email) DO UPDATE SET
                          name=excluded.name, phone=excluded.phone, city=excluded.city, note=excluded.note,
                          ref_code=excluded.ref_code, preorder=excluded.preorder, quantity=excluded.quantity,
                          target_price_cents=excluded.target_price_cents, target_currency=excluded.target_currency,
                          install_mode=excluded.install_mode, wall_size=excluded.wall_size, delivery_window=excluded.delivery_window,
                          market=excluded.market, country=excluded.country,
                          preorder_status='new', preorder_checked_at=NULL, preorder_checked_by=NULL, preorder_check_note='' ''',
                     ('tri_' + secrets.token_hex(10), item['id'], name, email, req.phone.strip(), req.city.strip(),
                      req.note.strip(), ref, now, int(preorder), quantity, target_price, target_currency, install_mode,
                      wall_size, delivery_window, req.market, req.country.strip()))
        row = conn.execute('SELECT * FROM store_trials WHERE product_id=? AND email=?', (item['id'], email)).fetchone()
    return trial_out(row)


# ---------------------------------------------------------------- buyer orders

class OrderRequest(BaseModel):
    product_id: str = Field(min_length=1, max_length=64)
    quantity: int = Field(ge=1, le=MAX_QUANTITY)
    contact_name: str = Field(min_length=1, max_length=80)
    phone: str = Field(min_length=5, max_length=30)
    address: str = Field(min_length=5, max_length=300)
    note: str = Field(default='', max_length=500)
    # For an account without a home yet (e.g. an artist buying a frame): the home created for it, where the order and the frame live.
    home_name: str = Field(default='', max_length=80)


def order_number(conn, now: float) -> str:
    day = time.strftime('%y%m%d', time.localtime(now))
    while True:
        number = f'AF{day}-{secrets.randbelow(10000):04d}'
        if not conn.execute('SELECT 1 FROM store_orders WHERE number=?', (number,)).fetchone():
            return number


@router.post('/orders', status_code=201)
def place_order(req: OrderRequest, request: Request, ctx: Ctx = Depends(authenticated)):
    """Order request at today's price. The price is always the server's; nothing is charged online."""
    phone = req.phone.strip()
    if not re.fullmatch(r'\+?[0-9][0-9 ()-]{4,28}', phone):
        raise HTTPException(422, 'invalid_phone')
    name, address = req.contact_name.strip(), req.address.strip()
    if not name or len(address) < 5:
        raise HTTPException(422, 'contact_required')
    limiter.hit('store-order:' + ctx.user_id, 10, 3600)
    now = time.time()
    with core.db() as conn:
        conn.begin_immediate()
        item = conn.execute('SELECT * FROM store_products WHERE id=? AND active=1', (req.product_id,)).fetchone()
        if not item:
            raise HTTPException(404, 'product_not_found')
        if item['concept']:
            raise HTTPException(409, 'concept_only')
        if item['stock'] == 'sold_out':
            raise HTTPException(409, 'product_sold_out')
        open_orders = conn.execute("SELECT COUNT(*) FROM store_orders WHERE user_id=? AND status='new'", (ctx.user_id,)).fetchone()[0]
        if open_orders >= MAX_OPEN_ORDERS:
            raise HTTPException(429, 'too_many_open_orders')
        order_id = 'ord_' + secrets.token_hex(10)
        number = order_number(conn, now)
        # The campaign that brought this order: the one this browser arrived through, else the one the account signed up from.
        ref = growth.ref_of(conn, request) or conn.execute('SELECT ref_code FROM users WHERE id=?', (ctx.user_id,)).fetchone()['ref_code']
        conn.execute('''INSERT INTO store_orders(id,number,user_id,product_id,product_name_zh,product_name_en,unit_price_cents,quantity,
                        total_cents,contact_name,phone,address,note,created_at,updated_at,ref_code) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)''',
                     (order_id, number, ctx.user_id, item['id'], item['name_zh'], item['name_en'], item['price_cents'], req.quantity,
                      item['price_cents'] * req.quantity, name, phone, address, req.note.strip(), now, now, ref))
        if not conn.execute('SELECT 1 FROM memberships WHERE user_id=? LIMIT 1', (ctx.user_id,)).fetchone():
            # Buying a frame makes this account a frame owner: give it My frames, where the order and later the frame show.
            home = create_workspace(conn, req.home_name.strip() or name, ctx.user_id)
            conn.execute('UPDATE sessions SET workspace_id=? WHERE token_hash=?', (home, ctx.session_hash))
            audit(conn, home, ctx.user_id, 'workspace.created', req.home_name.strip() or name, {'reason': 'order'}, ctx.ip)
            ctx.workspace_id = home
        audit(conn, ctx.workspace_id or None, ctx.user_id, 'store.order_placed', number,
              {'product': item['id'], 'quantity': req.quantity, 'total_cents': item['price_cents'] * req.quantity}, ctx.ip)
        row = conn.execute('SELECT * FROM store_orders WHERE id=?', (order_id,)).fetchone()
    return order_out(row)


@router.get('/orders')
def my_orders(ctx: Ctx = Depends(authenticated)):
    with core.db() as conn:
        rows = conn.execute('SELECT * FROM store_orders WHERE user_id=? ORDER BY created_at DESC LIMIT 100', (ctx.user_id,)).fetchall()
    return [order_out(r) for r in rows]


@router.post('/orders/{order_id}/cancel')
def cancel_order(order_id: str, ctx: Ctx = Depends(authenticated)):
    """Buyers cancel their own order while it is new; after confirmation they contact support."""
    now = time.time()
    with core.db() as conn:
        conn.begin_immediate()
        row = conn.execute('SELECT * FROM store_orders WHERE id=? AND user_id=?', (order_id, ctx.user_id)).fetchone()
        if not row:
            raise HTTPException(404, 'order_not_found')
        if row['status'] != 'new':
            raise HTTPException(409, 'order_locked')
        conn.execute("UPDATE store_orders SET status='cancelled', cancelled_by='buyer', cancelled_at=?, updated_at=? WHERE id=?", (now, now, order_id))
        audit(conn, ctx.workspace_id or None, ctx.user_id, 'store.order_cancelled', row['number'], {'by': 'buyer'}, ctx.ip)
        row = conn.execute('SELECT * FROM store_orders WHERE id=?', (order_id,)).fetchone()
    return order_out(row)


# ---------------------------------------------------------------- console: products

class ProductRequest(BaseModel):
    name_zh: str = Field(min_length=1, max_length=80)
    name_en: str = Field(min_length=1, max_length=80)
    summary_zh: str = Field(default='', max_length=300)
    summary_en: str = Field(default='', max_length=300)
    specs_zh: str = Field(default='', max_length=2000)
    specs_en: str = Field(default='', max_length=2000)
    price_cents: int = Field(ge=0, le=100_000_000)
    aspect: Literal['16:9', '4:3', '3:2', '1:1'] = '16:9'
    orientation: Literal['landscape', 'portrait'] = 'landscape'
    panels: int = Field(default=1, ge=1, le=16)
    finish: Literal['black', 'white', 'walnut', 'oak'] = 'black'
    stock: Stock = 'in_stock'
    concept: bool = True  # a new product is a prototype until an administrator opens orders for it
    active: bool = True
    sort: int = Field(default=0, ge=0, le=1000)


def product_values(req: ProductRequest) -> tuple:
    names = (req.name_zh.strip(), req.name_en.strip())
    if not all(names):
        raise HTTPException(422, 'name_required')
    return (*names, req.summary_zh.strip(), req.summary_en.strip(), req.specs_zh.strip(), req.specs_en.strip(), req.price_cents,
            req.aspect, req.orientation, req.panels, req.finish, req.stock, int(req.concept), int(req.active), req.sort)


PRODUCT_COLUMNS = ('name_zh,name_en,summary_zh,summary_en,specs_zh,specs_en,price_cents,aspect,orientation,panels,finish,stock,'
                   'concept,active,sort')


@admin.get('/products')
def all_products(ctx: Ctx = Depends(platform_admin)):
    """Every product, hidden ones included, with how many orders each has had."""
    with core.db() as conn:
        rows = conn.execute('''SELECT p.*, (SELECT COUNT(*) FROM store_orders o WHERE o.product_id=p.id) AS orders
                               FROM store_products p ORDER BY p.sort, p.created_at''').fetchall()
    return [{**product_out(r), 'orders': r['orders']} for r in rows]


def preorder_metrics(conn, market: str) -> dict:
    """Willingness-to-pay summary for one market's hardware-preorder intents."""
    rows = conn.execute("""SELECT t.email, t.quantity, t.preorder_status, t.target_price_cents, t.target_currency, t.product_id,
                               p.name_en, p.name_zh
                        FROM store_trials t LEFT JOIN store_products p ON p.id=t.product_id
                        WHERE t.preorder=1 AND t.market=?""", (market,)).fetchall()
    prices = sorted(int(row['target_price_cents']) for row in rows
                    if row['target_price_cents'] is not None and row['target_currency'] == 'USD')
    def units(status: str) -> int:
        return sum(int(row['quantity'] or 0) for row in rows if row['preorder_status'] == status)
    median = None
    if prices:
        middle = len(prices) // 2
        median = prices[middle] if len(prices) % 2 else (prices[middle - 1] + prices[middle]) / 2
    products = {}
    for row in rows:
        item = products.setdefault(row['product_id'], {'product_id': row['product_id'], 'name_en': row['name_en'] or '',
                                                         'name_zh': row['name_zh'] or '', 'leads': set(), 'units': 0})
        item['leads'].add(row['email'])
        item['units'] += int(row['quantity'] or 0)
    product_mix = [{'product_id': item['product_id'], 'name_en': item['name_en'], 'name_zh': item['name_zh'],
                    'leads': len(item['leads']), 'units': item['units']}
                   for item in sorted(products.values(), key=lambda item: (-item['units'], -len(item['leads']), item['product_id']))]
    return {'leads': len({row['email'] for row in rows}), 'units': sum(int(row['quantity'] or 0) for row in rows),
            'pending_units': units('new'), 'qualified_units': units('qualified'), 'excluded_units': units('excluded'),
            'price_count': len(prices), 'target_price_median_cents': median,
            'target_price_min_cents': prices[0] if prices else None, 'target_price_max_cents': prices[-1] if prices else None,
            'price_currency': 'USD', 'product_mix': product_mix}


TRIAL_SQL = '''SELECT t.*, p.name_zh AS product_name_zh, p.name_en AS product_name_en
               FROM store_trials t JOIN store_products p ON p.id=t.product_id'''


@admin.get('/trials')
def trials(q: str = '', preorder: Optional[bool] = None, preorder_status: Optional[Literal['new', 'qualified', 'excluded']] = None,
           market: Optional[Literal['cn', 'na']] = None, limit: int = 200, offset: int = 0, ctx: Ctx = Depends(platform_admin)):
    """People who asked to try a concept prototype, newest first; optionally only future-purchase intents."""
    limit, offset = max(1, min(limit, 500)), max(0, offset)
    where, params = ' WHERE 1=1', []
    if q.strip():
        like = f'%{q.strip().lower()}%'
        where += (' AND (LOWER(t.name) LIKE ? OR LOWER(t.email) LIKE ? OR t.phone LIKE ? OR LOWER(t.city) LIKE ?'
                  ' OR LOWER(p.name_en) LIKE ?)')
        params += [like, like, like, like, like]
    if preorder is not None:
        where += ' AND t.preorder=?'
        params.append(int(preorder))
    if preorder_status is not None:
        where += " AND t.preorder=1 AND t.preorder_status=?"
        params.append(preorder_status)
    if market is not None:
        where += ' AND t.market=?'
        params.append(market)
    with core.db() as conn:
        total = conn.execute('SELECT COUNT(*) FROM store_trials t JOIN store_products p ON p.id=t.product_id' + where, params).fetchone()[0]
        rows = conn.execute(f'{TRIAL_SQL}{where} ORDER BY t.created_at DESC LIMIT ? OFFSET ?', (*params, limit, offset)).fetchall()
    return {'total': total, 'items': [trial_out(r, staff=True) for r in rows]}


@admin.get('/trials.csv')
def trials_csv(q: str = '', preorder: Optional[bool] = None,
               preorder_status: Optional[Literal['new', 'qualified', 'excluded']] = None,
               market: Optional[Literal['cn', 'na']] = None, ctx: Ctx = Depends(platform_admin)):
    where, params = ' WHERE 1=1', []
    if q.strip():
        like = f'%{q.strip().lower()}%'
        where += (' AND (LOWER(t.name) LIKE ? OR LOWER(t.email) LIKE ? OR t.phone LIKE ? OR LOWER(t.city) LIKE ?'
                  ' OR LOWER(p.name_en) LIKE ?)')
        params += [like, like, like, like, like]
    if preorder is not None:
        where += ' AND t.preorder=?'
        params.append(int(preorder))
    if preorder_status is not None:
        where += " AND t.preorder=1 AND t.preorder_status=?"
        params.append(preorder_status)
    if market is not None:
        where += ' AND t.market=?'
        params.append(market)
    with core.db() as conn:
        rows = conn.execute(f'{TRIAL_SQL}{where} ORDER BY t.created_at DESC', params).fetchall()
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(['id', 'created', 'product', 'name', 'email', 'phone', 'city', 'note', 'campaign', 'preorder', 'quantity',
                     'target_price', 'target_currency', 'install_mode', 'wall_size', 'delivery_window', 'preorder_status',
                     'preorder_checked_at', 'preorder_check_note', 'market', 'country'])
    for row in rows:
        writer.writerow([row['id'], time.strftime('%Y-%m-%d %H:%M', time.localtime(row['created_at'])), row['product_name_zh'],
                         row['name'], row['email'], row['phone'], row['city'], row['note'], row['ref_code'], row['preorder'],
                         row['quantity'], f"{row['target_price_cents'] / 100:.2f}" if row['target_price_cents'] is not None else '',
                         row['target_currency'], row['install_mode'], row['wall_size'], row['delivery_window'],
                         row['preorder_status'],
                         time.strftime('%Y-%m-%d %H:%M', time.localtime(row['preorder_checked_at'])) if row['preorder_checked_at'] else '',
                         row['preorder_check_note'], row['market'], row['country']])
    platform_record(ctx, 'store.trials_exported', 'all', {'rows': len(rows)})
    return Response('﻿' + out.getvalue(), media_type='text/csv; charset=utf-8',
                    headers={'Content-Disposition': 'attachment; filename="artframe-trials.csv"'})


class PreorderReview(BaseModel):
    status: Literal['new', 'qualified', 'excluded']
    note: str = Field(default='', max_length=300)


@admin.patch('/trials/{trial_id}/preorder')
def review_preorder(trial_id: str, req: PreorderReview, ctx: Ctx = Depends(platform_admin)):
    """Qualify a future-purchase intent for the hardware target. Only qualified units count in the pilot summary."""
    now = time.time()
    with core.db() as conn:
        row = conn.execute('SELECT id, preorder FROM store_trials WHERE id=?', (trial_id,)).fetchone()
        if not row:
            raise HTTPException(404, 'trial_not_found')
        if not row['preorder']:
            raise HTTPException(409, 'trial_not_preorder')
        reset = req.status == 'new'
        conn.execute('''UPDATE store_trials SET preorder_status=?, preorder_checked_at=?, preorder_checked_by=?,
                                               preorder_check_note=? WHERE id=?''',
                     (req.status, None if reset else now, None if reset else ctx.user_id, req.note.strip(), trial_id))
        platform_record(ctx, 'store.preorder_reviewed', trial_id,
                        {'status': req.status, 'note': req.note.strip()[:300]}, conn=conn)
        row = conn.execute(f'{TRIAL_SQL} WHERE t.id=?', (trial_id,)).fetchone()
    return trial_out(row, staff=True)


@admin.post('/products', status_code=201)
def create_product(req: ProductRequest, ctx: Ctx = Depends(platform_admin)):
    values, now = product_values(req), time.time()
    product_id = 'fr_' + secrets.token_hex(6)
    with core.db() as conn:
        conn.execute(f'INSERT INTO store_products(id,{PRODUCT_COLUMNS},created_at,updated_at) VALUES(?,{",".join("?" * 15)},?,?)',
                     (product_id, *values, now, now))
        platform_record(ctx, 'store.product_created', product_id, {'name': values[1], 'price_cents': req.price_cents}, conn=conn)
        row = conn.execute('SELECT * FROM store_products WHERE id=?', (product_id,)).fetchone()
    return {**product_out(row), 'orders': 0}


@admin.put('/products/{product_id}')
def update_product(product_id: str, req: ProductRequest, ctx: Ctx = Depends(platform_admin)):
    """Price changes apply to new orders only; placed orders keep the price they were placed at."""
    values, now = product_values(req), time.time()
    assignments = ','.join(f'{c}=?' for c in PRODUCT_COLUMNS.split(','))
    with core.db() as conn:
        before = conn.execute('SELECT price_cents, active, stock FROM store_products WHERE id=?', (product_id,)).fetchone()
        if not before:
            raise HTTPException(404, 'product_not_found')
        conn.execute(f'UPDATE store_products SET {assignments}, updated_at=? WHERE id=?', (*values, now, product_id))
        changes = {k: [before[k], v] for k, v in (('price_cents', req.price_cents), ('active', int(req.active)), ('stock', req.stock)) if before[k] != v}
        platform_record(ctx, 'store.product_updated', product_id, {'name': values[1], **changes}, conn=conn)
        row = conn.execute('''SELECT p.*, (SELECT COUNT(*) FROM store_orders o WHERE o.product_id=p.id) AS orders
                              FROM store_products p WHERE p.id=?''', (product_id,)).fetchone()
    return {**product_out(row), 'orders': row['orders']}


@admin.delete('/products/{product_id}')
def delete_product(product_id: str, ctx: Ctx = Depends(platform_admin)):
    """Only products that were never ordered can be deleted; hide the others instead."""
    with core.db() as conn:
        row = conn.execute('SELECT name_en FROM store_products WHERE id=?', (product_id,)).fetchone()
        if not row:
            raise HTTPException(404, 'product_not_found')
        if conn.execute('SELECT 1 FROM store_orders WHERE product_id=? LIMIT 1', (product_id,)).fetchone():
            raise HTTPException(409, 'product_has_orders')
        conn.execute('DELETE FROM store_products WHERE id=?', (product_id,))
        platform_record(ctx, 'store.product_deleted', product_id, {'name': row['name_en']}, conn=conn)
    return {'status': 'deleted'}


# ---------------------------------------------------------------- console: orders

ORDER_SQL = '''SELECT o.*, u.email AS buyer_email, u.name AS buyer_name FROM store_orders o JOIN users u ON u.id=o.user_id'''
Filter = Literal['open', 'new', 'confirmed', 'shipped', 'delivered', 'cancelled', 'all']


def order_filter(status: str, q: str) -> tuple:
    where, params = [], []
    if status == 'open':
        where.append("o.status IN ('new','confirmed','shipped')")
    elif status != 'all':
        where.append('o.status=?')
        params.append(status)
    if q.strip():
        like = f'%{q.strip().lower()}%'
        where.append('(LOWER(o.number) LIKE ? OR LOWER(u.email) LIKE ? OR LOWER(o.contact_name) LIKE ? OR o.phone LIKE ?)')
        params += [like, like, like, like]
    return (' WHERE ' + ' AND '.join(where) if where else ''), params


@admin.get('/orders')
def orders(status: Filter = 'open', q: str = '', ctx: Ctx = Depends(platform_admin)):
    """Orders to work through (default: everything not yet delivered or cancelled), oldest new orders first."""
    where, params = order_filter(status, q[:100])
    order = "CASE o.status WHEN 'new' THEN 0 WHEN 'confirmed' THEN 1 WHEN 'shipped' THEN 2 ELSE 3 END, o.created_at" \
        if status == 'open' else 'o.created_at DESC'
    with core.db() as conn:
        rows = conn.execute(f'{ORDER_SQL}{where} ORDER BY {order} LIMIT 500', params).fetchall()
        counts = {r['status']: r['n'] for r in conn.execute('SELECT status, COUNT(*) AS n FROM store_orders GROUP BY status')}
        revenue = conn.execute("SELECT COALESCE(SUM(total_cents),0) FROM store_orders WHERE status IN ('confirmed','shipped','delivered')").fetchone()[0]
    return {'currency': 'CNY', 'counts': {s: counts.get(s, 0) for s in TRANSITIONS}, 'confirmed_cents': revenue,
            'items': [order_out(r, staff=True) for r in rows]}


class OrderUpdate(BaseModel):
    status: Optional[Status] = None
    tracking: Optional[str] = Field(default=None, max_length=120)
    admin_note: Optional[str] = Field(default=None, max_length=1000)


@admin.patch('/orders/{order_id}')
def update_order(order_id: str, req: OrderUpdate, ctx: Ctx = Depends(platform_admin)):
    """Move an order along (new -> confirmed -> shipped -> delivered, or cancel before shipping); edit tracking and notes."""
    now = time.time()
    with core.db() as conn:
        conn.begin_immediate()
        row = conn.execute('SELECT * FROM store_orders WHERE id=?', (order_id,)).fetchone()
        if not row:
            raise HTTPException(404, 'order_not_found')
        sets, params, detail = ['updated_at=?'], [now], {}
        tracking = row['tracking'] if req.tracking is None else req.tracking.strip()
        if req.tracking is not None and tracking != row['tracking']:
            sets.append('tracking=?'); params.append(tracking); detail['tracking'] = tracking
        if req.admin_note is not None:
            sets.append('admin_note=?'); params.append(req.admin_note.strip())
        if req.status and req.status != row['status']:
            if req.status not in TRANSITIONS[row['status']]:
                raise HTTPException(409, 'invalid_transition')
            if req.status == 'shipped' and not tracking:
                raise HTTPException(422, 'tracking_required')
            sets += ['status=?', f'{STAMP[req.status]}=?']
            params += [req.status, now]
            if req.status == 'cancelled':
                sets.append("cancelled_by='admin'")
            detail['status'] = [row['status'], req.status]
        conn.execute(f'UPDATE store_orders SET {", ".join(sets)} WHERE id=?', (*params, order_id))
        if detail:
            platform_record(ctx, 'store.order_updated', row['number'], detail, conn=conn)
        updated = conn.execute(f'{ORDER_SQL} WHERE o.id=?', (order_id,)).fetchone()
    return order_out(updated, staff=True)


@admin.get('/orders.csv')
def orders_csv(status: Filter = 'all', q: str = '', ctx: Ctx = Depends(platform_admin)):
    where, params = order_filter(status, q[:100])
    with core.db() as conn:
        rows = conn.execute(f'{ORDER_SQL}{where} ORDER BY o.created_at DESC', params).fetchall()
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(['number', 'created', 'status', 'product', 'quantity', 'total_yuan', 'buyer_email', 'contact_name', 'phone',
                     'address', 'note', 'tracking', 'admin_note'])
    for r in rows:
        writer.writerow([r['number'], time.strftime('%Y-%m-%d %H:%M', time.localtime(r['created_at'])), r['status'], r['product_name_zh'],
                         r['quantity'], f"{r['total_cents'] / 100:.2f}", r['buyer_email'], r['contact_name'], r['phone'], r['address'],
                         r['note'], r['tracking'], r['admin_note']])
    platform_record(ctx, 'store.orders_exported', status, {'rows': len(rows)})
    return Response('﻿' + out.getvalue(), media_type='text/csv; charset=utf-8',
                    headers={'Content-Disposition': f'attachment; filename="artframe-orders-{status}.csv"'})
