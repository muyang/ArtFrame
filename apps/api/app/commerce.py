"""Single-workspace commerce sandbox. All amounts are integer test credits."""
from __future__ import annotations

import hashlib
import hmac
import json
import re
import secrets
import time
from collections import defaultdict
from contextlib import contextmanager
from datetime import datetime, timezone
from typing import Literal, Optional

from fastapi import APIRouter, Header, HTTPException, Request
from pydantic import BaseModel, Field

router = APIRouter(prefix='/api/commerce', tags=['Commerce sandbox'])
Buyer = Literal['workspace', 'guest']
DAY = 86400
ORDER_TTL = 600
PLAY_WINDOW = 120
TICK = 10
PLANS = {
    'home_month': (60, 30, 2), 'home_year': (600, 365, 2),
    'business_month': (150, 30, 8), 'business_year': (1500, 365, 8),
}
# Separate offers keep ordinary free assets and existing installations unchanged.
DEMO_ASSETS = (
    ('price_time', 'art_04', 'meter_time', 2, '山野时光', 'Mountain study'),
    ('price_play', 'art_02', 'meter_play', 5, '森林一瞥', 'Forest vignette'),
    ('price_plan', 'art_07', 'plan', 0, '光影收藏', 'Light collection'),
    ('price_license', 'art_01', 'license', 0, '折线山岚', 'Angular mountains'),
)
RIGHTS_PRICE = {'display': 40, 'exclusive': 120, 'ownership': 200}


def initialize(conn):
    conn.executescript('''
    CREATE TABLE IF NOT EXISTS commerce_config (key TEXT PRIMARY KEY, value TEXT NOT NULL);
    CREATE TABLE IF NOT EXISTS commerce_assets (
      artwork_id TEXT PRIMARY KEY REFERENCES artworks(id), policy TEXT NOT NULL, rate INTEGER NOT NULL, creator TEXT NOT NULL
    );
    CREATE TABLE IF NOT EXISTS commerce_orders (
      id TEXT PRIMARY KEY, buyer TEXT NOT NULL, request_key TEXT NOT NULL, request_body TEXT NOT NULL,
      kind TEXT NOT NULL, product TEXT NOT NULL, amount INTEGER NOT NULL, quote TEXT NOT NULL,
      status TEXT NOT NULL, created_at REAL NOT NULL, expires_at REAL NOT NULL, paid_at REAL,
      UNIQUE(buyer,request_key)
    );
    CREATE TABLE IF NOT EXISTS commerce_transfers (
      id TEXT PRIMARY KEY, kind TEXT NOT NULL, reference TEXT NOT NULL, created_at REAL NOT NULL
    );
    CREATE TABLE IF NOT EXISTS commerce_entries (
      transfer_id TEXT NOT NULL REFERENCES commerce_transfers(id), account TEXT NOT NULL,
      amount INTEGER NOT NULL CHECK(amount <> 0), PRIMARY KEY(transfer_id,account)
    );
    CREATE INDEX IF NOT EXISTS commerce_entries_by_account ON commerce_entries(account);
    CREATE TABLE IF NOT EXISTS commerce_receipts (
      event_id TEXT PRIMARY KEY, order_id TEXT NOT NULL REFERENCES commerce_orders(id), outcome TEXT NOT NULL, created_at REAL NOT NULL
    );
    CREATE TABLE IF NOT EXISTS commerce_subscriptions (
      order_id TEXT PRIMARY KEY REFERENCES commerce_orders(id), buyer TEXT NOT NULL, plan TEXT NOT NULL,
      starts_at REAL NOT NULL, ends_at REAL NOT NULL, seats INTEGER NOT NULL, refunded INTEGER NOT NULL DEFAULT 0,
      used INTEGER NOT NULL DEFAULT 0
    );
    CREATE TABLE IF NOT EXISTS commerce_seats (
      buyer TEXT NOT NULL, device_id TEXT NOT NULL REFERENCES devices(id), PRIMARY KEY(buyer,device_id)
    );
    CREATE TABLE IF NOT EXISTS commerce_grants (
      id TEXT PRIMARY KEY REFERENCES commerce_orders(id), artwork_id TEXT NOT NULL REFERENCES commerce_assets(artwork_id),
      buyer TEXT NOT NULL, right_type TEXT NOT NULL, parent_id TEXT REFERENCES commerce_grants(id),
      expires_at REAL, shared_price INTEGER, revoked INTEGER NOT NULL DEFAULT 0, used INTEGER NOT NULL DEFAULT 0,
      terms_hash TEXT NOT NULL
    );
    CREATE INDEX IF NOT EXISTS commerce_grants_art ON commerce_grants(artwork_id, revoked);
    CREATE TABLE IF NOT EXISTS commerce_allowances (
      command_id TEXT PRIMARY KEY REFERENCES commands(id) DEFERRABLE INITIALLY DEFERRED,
      device_id TEXT NOT NULL REFERENCES devices(id), artwork_id TEXT NOT NULL REFERENCES commerce_assets(artwork_id),
      buyer TEXT NOT NULL, policy TEXT NOT NULL, rate INTEGER NOT NULL, remaining INTEGER NOT NULL,
      ends_at REAL NOT NULL, status TEXT NOT NULL, creator TEXT NOT NULL, subscription_id TEXT
    );
    CREATE TABLE IF NOT EXISTS commerce_usage (
      command_id TEXT NOT NULL REFERENCES commerce_allowances(command_id), bucket INTEGER NOT NULL,
      seconds INTEGER NOT NULL, charged INTEGER NOT NULL, created_at REAL NOT NULL, PRIMARY KEY(command_id,bucket)
    );
    ''')
    if not conn.execute("SELECT 1 FROM commerce_config WHERE key='webhook_secret'").fetchone():
        conn.execute("INSERT INTO commerce_config VALUES('webhook_secret',?)", (secrets.token_hex(32),))
    for artwork_id, original, policy, rate, zh, en in DEMO_ASSETS:
        conn.execute('''INSERT OR IGNORE INTO artworks
                        (id,title_zh,title_en,category,image_url,color,creator,rights,orientation,source,width,height,media_type,duration_seconds)
                        SELECT ?,?,?,category,image_url,color,creator,'sandbox_commerce',orientation,'demo',width,height,media_type,duration_seconds
                        FROM artworks WHERE id=?''', (artwork_id, zh, en, original))
        conn.execute('INSERT OR IGNORE INTO commerce_assets VALUES(?,?,?,?)', (artwork_id, policy, rate, 'studio'))


@contextmanager
def transaction():
    with core.db() as conn:
        conn.execute('BEGIN IMMEDIATE')
        yield conn


def balance(conn, account):
    value, = conn.execute('SELECT COALESCE(SUM(amount),0) FROM commerce_entries WHERE account=?', (account,)).fetchone()
    return value


def post(conn, transfer_id, kind, reference, entries):
    combined = defaultdict(int)
    for account, amount in entries:
        combined[account] += amount
    combined = {account: amount for account, amount in combined.items() if amount}
    if not combined or sum(combined.values()):
        raise ValueError('Unbalanced transfer')
    for account, amount in combined.items():
        if amount < 0 and account != 'sandbox:issued' and balance(conn, account) + amount < 0:
            raise HTTPException(409, 'billingInsufficient')
    conn.execute('INSERT INTO commerce_transfers VALUES(?,?,?,?)', (transfer_id, kind, reference, time.time()))
    conn.executemany('INSERT INTO commerce_entries VALUES(?,?,?)', ((transfer_id, account, amount) for account, amount in combined.items()))


def reverse(conn, original, refund_id, reference):
    lines = [(row['account'], -row['amount']) for row in conn.execute('SELECT * FROM commerce_entries WHERE transfer_id=?', (original,))]
    post(conn, refund_id, 'refund', reference, lines)


def wallet(buyer):
    return f'wallet:{buyer}'


def royalties(amount, creator, seller=None):
    creator_share = amount * (10 if seller else 70) // 100
    holder_share = amount * 60 // 100 if seller else 0
    lines = [(f'royalty:{creator}', creator_share), ('platform:revenue', amount - creator_share - holder_share)]
    if seller:
        lines.append((f'royalty:{seller}', holder_share))
    return lines


def active_grants(conn, artwork_id, now):
    return conn.execute('''SELECT * FROM commerce_grants WHERE artwork_id=? AND revoked=0
                           AND (expires_at IS NULL OR expires_at>?)''', (artwork_id, now)).fetchall()


def active_plan(conn, buyer, now):
    return conn.execute('''SELECT * FROM commerce_subscriptions WHERE buyer=? AND refunded=0
                           AND starts_at<=? AND ends_at>? ORDER BY ends_at DESC LIMIT 1''', (buyer, now, now)).fetchone()


def expire_orders(conn, now):
    conn.execute("UPDATE commerce_orders SET status='expired' WHERE status='pending' AND expires_at<=?", (now,))


class OrderRequest(BaseModel):
    buyer: Buyer = 'workspace'
    request_key: str = Field(pattern=r'^[a-f0-9-]{36}$')
    kind: Literal['topup', 'plan', 'rights']
    product: str = Field(min_length=1, max_length=64)
    right_type: Optional[Literal['display', 'exclusive', 'ownership']] = None


class BuyerRequest(BaseModel):
    buyer: Buyer = 'workspace'


class ShareRequest(BuyerRequest):
    price: Optional[int] = Field(default=None, ge=10, le=5000)


class SeatRequest(BaseModel):
    device_ids: list[str] = Field(max_length=8)


def order_json(row):
    result = dict(row)
    result.pop('request_body')
    result['quote'] = json.loads(result['quote'])
    return result


def quote_right(conn, buyer, artwork_id, right_type, now, ignore_order=None):
    asset = conn.execute("SELECT * FROM commerce_assets WHERE artwork_id=? AND policy='license'", (artwork_id,)).fetchone()
    if not asset or right_type not in RIGHTS_PRICE:
        raise HTTPException(404, 'billingOfferMissing')
    grants = active_grants(conn, artwork_id, now)
    exclusive = next((grant for grant in grants if grant['right_type'] in ('ownership', 'exclusive')), None)
    if any(grant['buyer'] == buyer for grant in grants):
        raise HTTPException(409, 'billingAlreadyLicensed')
    for order in conn.execute("SELECT id,quote FROM commerce_orders WHERE product=? AND kind='rights' AND status='pending'", (artwork_id,)):
        pending_right = json.loads(order['quote'])['right_type']
        if order['id'] != ignore_order and (right_type != 'display' or pending_right != 'display'):
            raise HTTPException(409, 'billingRightsConflict')
    if right_type != 'display' and grants:
        raise HTTPException(409, 'billingRightsConflict')
    if exclusive:
        if exclusive['right_type'] != 'ownership' or not exclusive['shared_price']:
            raise HTTPException(409, 'billingRightsConflict')
        return {'amount': exclusive['shared_price'], 'right_type': 'display', 'days': 30,
                'parent': exclusive['id'], 'seller': exclusive['buyer'], 'creator': asset['creator']}
    return {'amount': RIGHTS_PRICE[right_type], 'right_type': right_type, 'days': None if right_type == 'ownership' else 30,
            'parent': None, 'seller': None, 'creator': asset['creator']}


@router.post('/orders', status_code=201)
def create_order(req: OrderRequest):
    now = time.time()
    body = req.model_dump_json()
    with transaction() as conn:
        expire_orders(conn, now)
        previous = conn.execute('SELECT * FROM commerce_orders WHERE buyer=? AND request_key=?', (req.buyer, req.request_key)).fetchone()
        if previous:
            if previous['request_body'] != body:
                raise HTTPException(409, 'update_conflict')
            return order_json(previous)
        if req.kind == 'topup' and req.product == 'test_credits_250':
            quote = {'amount': 250}
        elif req.kind == 'plan' and req.product in PLANS:
            amount, days, seats = PLANS[req.product]
            quote = {'amount': amount, 'days': days, 'seats': seats}
        elif req.kind == 'rights':
            quote = quote_right(conn, req.buyer, req.product, req.right_type, now)
        else:
            raise HTTPException(404, 'billingOfferMissing')
        order_id = secrets.token_hex(16)
        conn.execute('''INSERT INTO commerce_orders (id,buyer,request_key,request_body,kind,product,amount,quote,status,created_at,expires_at)
                        VALUES(?,?,?,?,?,?,?,?,'pending',?,?)''',
                     (order_id, req.buyer, req.request_key, body, req.kind, req.product, quote['amount'], json.dumps(quote), now, now+ORDER_TTL))
        return order_json(conn.execute('SELECT * FROM commerce_orders WHERE id=?', (order_id,)).fetchone())


def apply_payment(conn, order, now):
    quote = json.loads(order['quote'])
    order_id, buyer, amount = order['id'], order['buyer'], order['amount']
    transfer_id = 'payment:' + order_id
    if order['kind'] == 'topup':
        post(conn, transfer_id, 'topup', order_id, [('sandbox:issued', -amount), (wallet(buyer), amount)])
    elif order['kind'] == 'plan':
        pending_end, = conn.execute('SELECT MAX(ends_at) FROM commerce_subscriptions WHERE buyer=? AND refunded=0', (buyer,)).fetchone()
        start = max(now, pending_end or 0)
        pool = amount * 70 // 100
        post(conn, transfer_id, 'subscription', order_id, [(wallet(buyer), -amount), (f'pool:{order_id}', pool), ('platform:revenue', amount - pool)])
        conn.execute('''INSERT INTO commerce_subscriptions (order_id,buyer,plan,starts_at,ends_at,seats) VALUES(?,?,?,?,?,?)''',
                     (order_id, buyer, order['product'], start, start + DAY * quote['days'], quote['seats']))
    else:
        fresh = quote_right(conn, buyer, order['product'], quote['right_type'], now, ignore_order=order_id)
        if fresh != quote:
            raise HTTPException(409, 'billingRightsConflict')
        post(conn, transfer_id, 'license', order_id, [(wallet(buyer), -amount), *royalties(amount, quote['creator'], quote['seller'])])
        terms = {'order': order_id, 'artwork': order['product'], 'buyer': buyer, 'quote': quote, 'scope': 'artframe-local-sandbox', 'version': 1}
        terms_hash = hashlib.sha256(json.dumps(terms, sort_keys=True).encode()).hexdigest()
        conn.execute('''INSERT INTO commerce_grants (id,artwork_id,buyer,right_type,parent_id,expires_at,terms_hash)
                        VALUES(?,?,?,?,?,?,?)''', (order_id, order['product'], buyer, quote['right_type'], quote['parent'],
                                                  now + quote['days'] * DAY if quote['days'] else None, terms_hash))
    conn.execute("UPDATE commerce_orders SET status='paid',paid_at=? WHERE id=?", (now, order_id))


class PaymentEvent(BaseModel):
    event_id: str = Field(min_length=1, max_length=96)
    order_id: str = Field(pattern=r'^[a-f0-9]{32}$')
    amount: int = Field(gt=0, le=100000)
    outcome: Literal['confirmed', 'failed']


def signature(conn, payload):
    key, = conn.execute("SELECT value FROM commerce_config WHERE key='webhook_secret'").fetchone()
    return hmac.new(bytes.fromhex(key), payload, 'sha256').hexdigest()


def record_event(conn, payload, provided):
    if not hmac.compare_digest(signature(conn, payload), provided):
        raise HTTPException(401, 'billingInvalidReceipt')
    event = PaymentEvent.model_validate_json(payload)
    now = time.time()
    expire_orders(conn, now)
    order = conn.execute('SELECT * FROM commerce_orders WHERE id=?', (event.order_id,)).fetchone()
    if not order or order['amount'] != event.amount:
        raise HTTPException(409, 'billingInvalidReceipt')
    previous = conn.execute('SELECT * FROM commerce_receipts WHERE event_id=?', (event.event_id,)).fetchone()
    if previous:
        if previous['order_id'] != event.order_id or previous['outcome'] != event.outcome:
            raise HTTPException(409, 'billingInvalidReceipt')
        return order_json(order)
    conn.execute('INSERT INTO commerce_receipts VALUES(?,?,?,?)', (event.event_id, event.order_id, event.outcome, now))
    if event.outcome == 'confirmed' and order['status'] == 'pending':
        apply_payment(conn, order, now)
    return order_json(conn.execute('SELECT * FROM commerce_orders WHERE id=?', (event.order_id,)).fetchone())


@router.post('/sandbox/webhook')
async def sandbox_webhook(request: Request, x_sandbox_signature: str = Header(default='')):
    if not re.fullmatch(r'[a-f0-9]{64}', x_sandbox_signature):
        raise HTTPException(401, 'billingInvalidReceipt')
    payload = bytearray()
    async for chunk in request.stream():
        if len(payload) + len(chunk) > 4096:
            raise HTTPException(413, 'billingInvalidReceipt')
        payload.extend(chunk)
    with transaction() as conn:
        try:
            return record_event(conn, bytes(payload), x_sandbox_signature)
        except (ValueError, TypeError):
            raise HTTPException(422, 'billingInvalidReceipt')


def owned_order(conn, order_id, buyer):
    order = conn.execute('SELECT * FROM commerce_orders WHERE id=? AND buyer=?', (order_id, buyer)).fetchone()
    if not order:
        raise HTTPException(404, 'billingOrderMissing')
    return order


@router.post('/orders/{order_id}/confirm-test')
def confirm_test(order_id: str, req: BuyerRequest):
    with transaction() as conn:
        order = owned_order(conn, order_id, req.buyer)
        event = PaymentEvent(event_id=f'local:{order_id}', order_id=order_id, amount=order['amount'], outcome='confirmed')
        payload = event.model_dump_json().encode()
        return record_event(conn, payload, signature(conn, payload))


@router.post('/orders/{order_id}/cancel')
def cancel_order(order_id: str, req: BuyerRequest):
    with transaction() as conn:
        expire_orders(conn, time.time())
        owned_order(conn, order_id, req.buyer)
        conn.execute("UPDATE commerce_orders SET status='cancelled' WHERE id=? AND status='pending'", (order_id,))
        return order_json(owned_order(conn, order_id, req.buyer))


@router.post('/orders/{order_id}/refund-test')
def refund_test(order_id: str, req: BuyerRequest):
    with transaction() as conn:
        order = owned_order(conn, order_id, req.buyer)
        if order['status'] == 'refunded':
            return order_json(order)
        if order['status'] != 'paid':
            raise HTTPException(409, 'billingRefundUnavailable')
        if order['kind'] == 'rights':
            changed = conn.execute('''UPDATE commerce_grants SET revoked=1,shared_price=NULL WHERE id=? AND used=0
                                     AND NOT EXISTS (SELECT 1 FROM commerce_grants AS child WHERE child.parent_id=? AND child.revoked=0)''',
                                   (order_id, order_id)).rowcount
            if not changed:
                raise HTTPException(409, 'billingRefundUnavailable')
        elif order['kind'] == 'plan':
            if not conn.execute('UPDATE commerce_subscriptions SET refunded=1 WHERE order_id=? AND used=0', (order_id,)).rowcount:
                raise HTTPException(409, 'billingRefundUnavailable')
        reverse(conn, 'payment:' + order_id, 'refund:' + order_id, order_id)
        conn.execute("UPDATE commerce_orders SET status='refunded' WHERE id=?", (order_id,))
        return order_json(owned_order(conn, order_id, req.buyer))


@router.patch('/grants/{grant_id}/sharing')
def update_sharing(grant_id: str, req: ShareRequest):
    with transaction() as conn:
        changed = conn.execute("""UPDATE commerce_grants SET shared_price=? WHERE id=? AND buyer=?
                                  AND right_type='ownership' AND revoked=0""", (req.price, grant_id, req.buyer)).rowcount
        if not changed:
            raise HTTPException(409, 'billingSharingUnavailable')
        return dict(conn.execute('SELECT * FROM commerce_grants WHERE id=?', (grant_id,)).fetchone())


@router.put('/seats')
def set_seats(req: SeatRequest):
    with transaction() as conn:
        plan = active_plan(conn, 'workspace', time.time())
        ids = list(dict.fromkeys(req.device_ids))
        if not plan or len(ids) > plan['seats']:
            raise HTTPException(409, 'billingSeatsUnavailable')
        for device_id in ids:
            if not conn.execute('SELECT 1 FROM devices WHERE id=? AND is_bound=1', (device_id,)).fetchone():
                raise HTTPException(409, 'bound_device_not_found')
        conn.execute("DELETE FROM commerce_seats WHERE buyer='workspace'")
        conn.executemany("INSERT INTO commerce_seats VALUES('workspace',?)", ((item,) for item in ids))
        return {'device_ids': ids}


def close_allowance(conn, row):
    remaining = row['remaining']
    if remaining:
        post(conn, 'release:' + row['command_id'], 'release', row['command_id'],
             [(f"reserve:{row['command_id']}", -remaining), (wallet(row['buyer']), remaining)])
    conn.execute("UPDATE commerce_allowances SET status='closed',remaining=0 WHERE command_id=?", (row['command_id'],))


def close_device(conn, device_id, except_command=''):
    for row in conn.execute("SELECT * FROM commerce_allowances WHERE device_id=? AND status='open' AND command_id!=?",
                            (device_id, except_command)).fetchall():
        close_allowance(conn, row)


def authorize_playback(conn, device, works, command_id, now):
    """Issue a short, prepaid demonstration manifest for one paid artwork."""
    paid = [art for art in works if art['rights'] == 'sandbox_commerce']
    if not paid:
        return {}
    if len(works) != 1:
        raise HTTPException(409, 'billingSingleScreen')
    if not core.device_online(device, now) or 'billing_v1' not in json.loads(device['capabilities']):
        raise HTTPException(409, 'billingOnlineRequired')
    artwork_id = paid[0]['id']
    asset = conn.execute('SELECT * FROM commerce_assets WHERE artwork_id=?', (artwork_id,)).fetchone()
    if not asset:
        raise HTTPException(409, 'billingOfferMissing')
    policy, rate = asset['policy'], asset['rate']
    expires = now + PLAY_WINDOW
    plan_id = None
    reserve = 0
    if policy == 'license':
        grant = next((item for item in active_grants(conn, artwork_id, now) if item['buyer'] == 'workspace'), None)
        if not grant:
            raise HTTPException(409, 'billingLicenseRequired')
        expires = min(expires, grant['expires_at'] or expires)
        conn.execute('UPDATE commerce_grants SET used=1 WHERE id=?', (grant['id'],))
    elif policy == 'plan':
        plan = active_plan(conn, 'workspace', now)
        seats = conn.execute("SELECT device_id FROM commerce_seats WHERE buyer='workspace' ORDER BY rowid").fetchall()
        if not plan or device['id'] not in [seat['device_id'] for seat in seats[:plan['seats']]]:
            raise HTTPException(409, 'billingSeatsUnavailable')
        expires = min(expires, plan['ends_at'])
        plan_id = plan['order_id']
        conn.execute('UPDATE commerce_subscriptions SET used=1 WHERE order_id=?', (plan_id,))
    else:
        reserve = rate * (PLAY_WINDOW // TICK if policy == 'meter_time' else 1)
        post(conn, 'reserve:' + command_id, 'reserve', command_id, [(wallet('workspace'), -reserve), (f'reserve:{command_id}', reserve)])
    conn.execute('''INSERT INTO commerce_allowances (command_id,device_id,artwork_id,buyer,policy,rate,remaining,ends_at,status,creator,subscription_id)
                    VALUES(?,?,?,'workspace',?,?,?,?,'open',?,?)''',
                 (command_id, device['id'], artwork_id, policy, rate, reserve, expires, asset['creator'], plan_id))
    return {'access_until': expires, 'billing_tick': TICK}


def rate_playback(conn, device_id, message, now):
    command_id, bucket = message.get('command_id'), message.get('bucket')
    if not isinstance(command_id, str) or not re.fullmatch(r'[a-f0-9]{32}', command_id) or type(bucket) is not int:
        return False
    if bucket < int(now // TICK) - 2 or bucket >= int(now // TICK):
        return False
    allowance = conn.execute('''SELECT a.*, c.status AS command_status, c.acknowledged_at
                                FROM commerce_allowances a JOIN commands c ON c.id=a.command_id
                                WHERE a.command_id=? AND a.device_id=? AND a.status='open' ''', (command_id, device_id)).fetchone()
    if not allowance or allowance['command_status'] != 'applied' or message.get('artwork_id') != allowance['artwork_id']:
        return False
    if bucket*TICK < allowance['acknowledged_at'] - 1 or (bucket+1)*TICK > allowance['ends_at'] or now > allowance['ends_at'] + TICK:
        return False
    if conn.execute('SELECT 1 FROM commerce_usage WHERE command_id=? AND bucket=?', (command_id, bucket)).fetchone():
        return True
    allowance_policy = allowance['policy']
    amount = allowance['rate'] if allowance_policy.startswith('meter_') and allowance['remaining'] >= allowance['rate'] else 0
    if amount:
        post(conn, f'usage:{command_id}:{bucket}', 'usage', command_id,
             [(f'reserve:{command_id}', -amount), *royalties(amount, allowance['creator'])])
        conn.execute('UPDATE commerce_allowances SET remaining=remaining-? WHERE command_id=?', (amount, command_id))
    conn.execute('INSERT INTO commerce_usage VALUES(?,?,?,?,?)', (command_id, bucket, TICK, amount, now))
    return True


def expire_allowances():
    with transaction() as conn:
        for row in conn.execute("SELECT * FROM commerce_allowances WHERE status='open' AND ends_at<=?", (time.time()-TICK,)).fetchall():
            close_allowance(conn, row)


@router.post('/subscription-pools/settle-test')
def settle_pools():
    """Distribute elapsed pools by reported playback seconds with deterministic rounding."""
    settled = 0
    with transaction() as conn:
        plans = conn.execute('''SELECT * FROM commerce_subscriptions s WHERE s.refunded=0 AND s.ends_at<=?
                                AND NOT EXISTS(SELECT 1 FROM commerce_transfers t WHERE t.id='pool-settlement:'||s.order_id)''', (time.time()-TICK,)).fetchall()
        for plan in plans:
            order_id = plan['order_id']
            account = f'pool:{order_id}'
            amount = balance(conn, account)
            if not amount:
                continue
            weights = conn.execute('''SELECT a.creator,SUM(u.seconds) AS seconds FROM commerce_allowances a
                                      JOIN commerce_usage u ON a.command_id=u.command_id
                                      WHERE a.subscription_id=? GROUP BY a.creator ORDER BY a.creator''', (order_id,)).fetchall()
            seconds = sum(row['seconds'] for row in weights)
            if not seconds:
                shares = [('platform:revenue', amount)]
            else:
                ranks = sorted((-(amount * row['seconds'] % seconds), row['creator'], amount * row['seconds'] // seconds)
                               for row in weights)
                remainder = amount - sum(item[2] for item in ranks)
                shares = [(f'royalty:{creator}', share + (index < remainder)) for index, (_, creator, share) in enumerate(ranks)]
            post(conn, 'pool-settlement:' + order_id, 'subscription_settlement', order_id, [(account, -amount), *shares])
            settled += 1
    return {'settled': settled}


@router.get('/dashboard')
def dashboard(buyer: Buyer = 'workspace', month: Optional[str] = None):
    if month is not None and not re.fullmatch(r'\d{4}-(?:0[1-9]|1[0-2])', month):
        raise HTTPException(422, 'validationError')
    month = month or datetime.now(timezone.utc).strftime('%Y-%m')
    now = time.time()
    with transaction() as conn:
        expire_orders(conn, now)
        assets = []
        for row in conn.execute('''SELECT c.*,a.title_zh,a.title_en,a.image_url FROM commerce_assets c
                                   JOIN artworks a ON c.artwork_id=a.id ORDER BY a.id'''):
            asset = dict(row)
            offer_options = []
            if asset['policy'] == 'license':
                for right in RIGHTS_PRICE:
                    try:
                        offer_options.append(quote_right(conn, buyer, row['artwork_id'], right, now))
                    except HTTPException:
                        pass
            asset['offers'] = offer_options
            assets.append(asset)
        orders = [order_json(row) for row in conn.execute('SELECT * FROM commerce_orders WHERE buyer=? ORDER BY created_at DESC LIMIT 40', (buyer,))]
        grants = [dict(row) for row in conn.execute('''SELECT g.*,a.title_zh,a.title_en FROM commerce_grants g JOIN artworks a ON a.id=g.artwork_id
                                                       WHERE g.buyer=? ORDER BY g.rowid DESC''', (buyer,))]
        subscriptions = [dict(row) for row in conn.execute('SELECT * FROM commerce_subscriptions WHERE buyer=? ORDER BY starts_at DESC', (buyer,))]
        active = active_plan(conn, buyer, now)
        seats = [row['device_id'] for row in conn.execute('SELECT device_id FROM commerce_seats WHERE buyer=? ORDER BY rowid', (buyer,))]
        entries = [dict(row) for row in conn.execute('''SELECT t.id,t.kind,t.reference,t.created_at,e.amount FROM commerce_entries e
                                                        JOIN commerce_transfers t ON t.id=e.transfer_id WHERE account=? ORDER BY t.rowid DESC LIMIT 40''', (wallet(buyer),))]
        earnings = [dict(row) for row in conn.execute('''SELECT account,SUM(amount) AS amount FROM commerce_entries e JOIN commerce_transfers t ON t.id=e.transfer_id
                                                         WHERE account LIKE 'royalty:%' AND strftime('%Y-%m',t.created_at,'unixepoch')=? GROUP BY account ORDER BY account''', (month,))]
        usage = [dict(row) for row in conn.execute('''SELECT u.*, a.artwork_id,a.device_id,a.policy FROM commerce_usage u JOIN commerce_allowances a ON a.command_id=u.command_id
                                                      WHERE a.buyer=? ORDER BY u.created_at DESC LIMIT 30''', (buyer,))]
        return {'mode': 'sandbox', 'balance': balance(conn, wallet(buyer)), 'assets': assets, 'orders': orders, 'grants': grants,
                'subscriptions': subscriptions, 'active_plan': dict(active) if active else None, 'seats': seats, 'ledger': entries,
                'usage': usage, 'earnings': earnings, 'month': month,
                'plans': [{'id': key, 'amount': v[0], 'days': v[1], 'seats': v[2]} for key, v in PLANS.items()]}


from . import main as core
