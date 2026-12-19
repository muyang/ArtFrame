"""Commerce sandbox. All amounts are integer test credits; no real money moves.

Each workspace has two simulated buyers: its own account (`workspace`) and a
`guest` account used to demonstrate secondary licensing. Internally the buyer id
is the workspace id (or `<workspace id>:guest`); the API maps it back to the
`workspace` / `guest` labels the console expects. Disabled unless
ARTFRAME_COMMERCE_SANDBOX is on (default: on in development, off in production).
"""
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

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from pydantic import BaseModel, Field

from . import config
from .auth import Ctx, admin, record, viewer


def sandbox_enabled():
    if not config.settings.commerce_sandbox:
        raise HTTPException(404, 'not_found')


router = APIRouter(tags=['Commerce sandbox'], dependencies=[Depends(sandbox_enabled)])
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


@contextmanager
def transaction():
    with core.db() as conn:
        conn.begin_immediate()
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
    conn.execute('INSERT INTO commerce_transfers(id,kind,reference,created_at) VALUES(?,?,?,?)', (transfer_id, kind, reference, time.time()))
    conn.executemany('INSERT INTO commerce_entries(transfer_id,account,amount) VALUES(?,?,?)', ((transfer_id, account, amount) for account, amount in combined.items()))


def reverse(conn, original, refund_id, reference):
    lines = [(row['account'], -row['amount']) for row in conn.execute('SELECT * FROM commerce_entries WHERE transfer_id=?', (original,))]
    post(conn, refund_id, 'refund', reference, lines)


def wallet(buyer):
    return f'wallet:{buyer}'


def buyer_id(ctx: Ctx, buyer: str) -> str:
    return ctx.workspace_id if buyer == 'workspace' else f'{ctx.workspace_id}:guest'


def label(ctx: Ctx, internal: Optional[str]) -> Optional[str]:
    """Internal buyer id -> label for this workspace; other workspaces stay anonymous."""
    if internal is None or internal == 'studio':
        return internal
    if internal == ctx.workspace_id:
        return 'workspace'
    if internal == f'{ctx.workspace_id}:guest':
        return 'guest'
    return 'other'


def label_account(ctx: Ctx, account: str) -> str:
    kind, _, owner = account.partition(':')
    return f'{kind}:{label(ctx, owner)}'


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


def public_quote(ctx: Optional[Ctx], quote: dict) -> dict:
    if ctx is None or 'seller' not in quote:
        return quote
    return {**quote, 'seller': label(ctx, quote['seller'])}


def order_json(row, ctx: Optional[Ctx] = None):
    result = dict(row)
    result.pop('request_body')
    result['quote'] = public_quote(ctx, json.loads(result['quote']))
    if ctx is not None:
        result['buyer'] = label(ctx, result['buyer'])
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
def create_order(req: OrderRequest, ctx: Ctx = Depends(admin)):
    now = time.time()
    body = req.model_dump_json()
    buyer = buyer_id(ctx, req.buyer)
    with transaction() as conn:
        expire_orders(conn, now)
        previous = conn.execute('SELECT * FROM commerce_orders WHERE buyer=? AND request_key=?', (buyer, req.request_key)).fetchone()
        if previous:
            if previous['request_body'] != body:
                raise HTTPException(409, 'update_conflict')
            return order_json(previous, ctx)
        if req.kind == 'topup' and req.product == 'test_credits_250':
            quote = {'amount': 250}
        elif req.kind == 'plan' and req.product in PLANS:
            amount, days, seats = PLANS[req.product]
            quote = {'amount': amount, 'days': days, 'seats': seats}
        elif req.kind == 'rights':
            quote = quote_right(conn, buyer, req.product, req.right_type, now)
        else:
            raise HTTPException(404, 'billingOfferMissing')
        order_id = secrets.token_hex(16)
        conn.execute('''INSERT INTO commerce_orders (id,buyer,request_key,request_body,kind,product,amount,quote,status,created_at,expires_at)
                        VALUES(?,?,?,?,?,?,?,?,'pending',?,?)''',
                     (order_id, buyer, req.request_key, body, req.kind, req.product, quote['amount'], json.dumps(quote), now, now+ORDER_TTL))
        record(ctx, 'commerce.order', order_id, {'kind': req.kind, 'product': req.product, 'buyer': req.buyer}, conn=conn)
        return order_json(conn.execute('SELECT * FROM commerce_orders WHERE id=?', (order_id,)).fetchone(), ctx)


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
    conn.execute('INSERT INTO commerce_receipts(event_id,order_id,outcome,created_at) VALUES(?,?,?,?)', (event.event_id, event.order_id, event.outcome, now))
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


def owned_order(conn, order_id, ctx: Ctx, buyer: str):
    buyer = buyer_id(ctx, buyer)
    order = conn.execute('SELECT * FROM commerce_orders WHERE id=? AND buyer=?', (order_id, buyer)).fetchone()
    if not order:
        raise HTTPException(404, 'billingOrderMissing')
    return order


@router.post('/orders/{order_id}/confirm-test')
def confirm_test(order_id: str, req: BuyerRequest, ctx: Ctx = Depends(admin)):
    with transaction() as conn:
        order = owned_order(conn, order_id, ctx, req.buyer)
        event = PaymentEvent(event_id=f'local:{order_id}', order_id=order_id, amount=order['amount'], outcome='confirmed')
        payload = event.model_dump_json().encode()
        record_event(conn, payload, signature(conn, payload))
        return order_json(owned_order(conn, order_id, ctx, req.buyer), ctx)


@router.post('/orders/{order_id}/cancel')
def cancel_order(order_id: str, req: BuyerRequest, ctx: Ctx = Depends(admin)):
    with transaction() as conn:
        expire_orders(conn, time.time())
        owned_order(conn, order_id, ctx, req.buyer)
        conn.execute("UPDATE commerce_orders SET status='cancelled' WHERE id=? AND status='pending'", (order_id,))
        return order_json(owned_order(conn, order_id, ctx, req.buyer), ctx)


@router.post('/orders/{order_id}/refund-test')
def refund_test(order_id: str, req: BuyerRequest, ctx: Ctx = Depends(admin)):
    with transaction() as conn:
        order = owned_order(conn, order_id, ctx, req.buyer)
        if order['status'] == 'refunded':
            return order_json(order, ctx)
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
        record(ctx, 'commerce.refund', order_id, conn=conn)
        return order_json(owned_order(conn, order_id, ctx, req.buyer), ctx)


@router.patch('/grants/{grant_id}/sharing')
def update_sharing(grant_id: str, req: ShareRequest, ctx: Ctx = Depends(admin)):
    with transaction() as conn:
        changed = conn.execute("""UPDATE commerce_grants SET shared_price=? WHERE id=? AND buyer=?
                                  AND right_type='ownership' AND revoked=0""", (req.price, grant_id, buyer_id(ctx, req.buyer))).rowcount
        if not changed:
            raise HTTPException(409, 'billingSharingUnavailable')
        grant = dict(conn.execute('SELECT * FROM commerce_grants WHERE id=?', (grant_id,)).fetchone())
        grant['buyer'] = label(ctx, grant['buyer'])
        return grant


@router.put('/seats')
def set_seats(req: SeatRequest, ctx: Ctx = Depends(admin)):
    with transaction() as conn:
        plan = active_plan(conn, ctx.workspace_id, time.time())
        ids = list(dict.fromkeys(req.device_ids))
        if not plan or len(ids) > plan['seats']:
            raise HTTPException(409, 'billingSeatsUnavailable')
        for device_id in ids:
            if not core.workspace_device(conn, ctx.workspace_id, device_id):
                raise HTTPException(409, 'bound_device_not_found')
        conn.execute('DELETE FROM commerce_seats WHERE buyer=?', (ctx.workspace_id,))
        conn.executemany('INSERT INTO commerce_seats(buyer,device_id,position) VALUES(?,?,?)',
                         ((ctx.workspace_id, item, index) for index, item in enumerate(ids)))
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
    buyer = device['workspace_id']
    artwork_id = paid[0]['id']
    asset = conn.execute('SELECT * FROM commerce_assets WHERE artwork_id=?', (artwork_id,)).fetchone()
    if not asset:
        raise HTTPException(409, 'billingOfferMissing')
    policy, rate = asset['policy'], asset['rate']
    expires = now + PLAY_WINDOW
    plan_id = None
    reserve = 0
    if policy == 'license':
        grant = next((item for item in active_grants(conn, artwork_id, now) if item['buyer'] == buyer), None)
        if not grant:
            raise HTTPException(409, 'billingLicenseRequired')
        expires = min(expires, grant['expires_at'] or expires)
        conn.execute('UPDATE commerce_grants SET used=1 WHERE id=?', (grant['id'],))
    elif policy == 'plan':
        plan = active_plan(conn, buyer, now)
        seats = conn.execute('SELECT device_id FROM commerce_seats WHERE buyer=? ORDER BY position, device_id', (buyer,)).fetchall()
        if not plan or device['id'] not in [seat['device_id'] for seat in seats[:plan['seats']]]:
            raise HTTPException(409, 'billingSeatsUnavailable')
        expires = min(expires, plan['ends_at'])
        plan_id = plan['order_id']
        conn.execute('UPDATE commerce_subscriptions SET used=1 WHERE order_id=?', (plan_id,))
    else:
        reserve = rate * (PLAY_WINDOW // TICK if policy == 'meter_time' else 1)
        post(conn, 'reserve:' + command_id, 'reserve', command_id, [(wallet(buyer), -reserve), (f'reserve:{command_id}', reserve)])
    conn.execute('''INSERT INTO commerce_allowances (command_id,device_id,artwork_id,buyer,policy,rate,remaining,ends_at,status,creator,subscription_id)
                    VALUES(?,?,?,?,?,?,?,?,'open',?,?)''',
                 (command_id, device['id'], artwork_id, buyer, policy, rate, reserve, expires, asset['creator'], plan_id))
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
    conn.execute('INSERT INTO commerce_usage(command_id,bucket,seconds,charged,created_at) VALUES(?,?,?,?,?)', (command_id, bucket, TICK, amount, now))
    return True


def expire_allowances():
    with transaction() as conn:
        for row in conn.execute("SELECT * FROM commerce_allowances WHERE status='open' AND ends_at<=?", (time.time()-TICK,)).fetchall():
            close_allowance(conn, row)


@router.post('/subscription-pools/settle-test')
def settle_pools(ctx: Ctx = Depends(admin)):
    """Distribute elapsed pools by reported playback seconds with deterministic rounding."""
    settled = 0
    with transaction() as conn:
        plans = conn.execute('''SELECT * FROM commerce_subscriptions s WHERE s.refunded=0 AND s.ends_at<=? AND s.buyer IN (?,?)
                                AND NOT EXISTS(SELECT 1 FROM commerce_transfers t WHERE t.id='pool-settlement:'||s.order_id)''',
                             (time.time()-TICK, ctx.workspace_id, f'{ctx.workspace_id}:guest')).fetchall()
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
def dashboard(buyer: Buyer = 'workspace', month: Optional[str] = None, ctx: Ctx = Depends(viewer)):
    if month is not None and not re.fullmatch(r'\d{4}-(?:0[1-9]|1[0-2])', month):
        raise HTTPException(422, 'validationError')
    month = month or datetime.now(timezone.utc).strftime('%Y-%m')
    year, mon = int(month[:4]), int(month[5:])
    month_start = datetime(year, mon, 1, tzinfo=timezone.utc).timestamp()
    month_end = datetime(year + mon // 12, mon % 12 + 1, 1, tzinfo=timezone.utc).timestamp()
    public = buyer
    buyer = buyer_id(ctx, public)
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
                        offer_options.append(public_quote(ctx, quote_right(conn, buyer, row['artwork_id'], right, now)))
                    except HTTPException:
                        pass
            asset['offers'] = offer_options
            assets.append(asset)
        orders = [order_json(row, ctx) for row in conn.execute('SELECT * FROM commerce_orders WHERE buyer=? ORDER BY created_at DESC LIMIT 40', (buyer,))]
        grants = [{**dict(row), 'buyer': public} for row in conn.execute('''SELECT g.*,a.title_zh,a.title_en FROM commerce_grants g
                                                       JOIN artworks a ON a.id=g.artwork_id JOIN commerce_orders o ON o.id=g.id
                                                       WHERE g.buyer=? ORDER BY o.created_at DESC, g.id''', (buyer,))]
        subscriptions = [{**dict(row), 'buyer': public} for row in conn.execute('SELECT * FROM commerce_subscriptions WHERE buyer=? ORDER BY starts_at DESC', (buyer,))]
        active = active_plan(conn, buyer, now)
        seats = [row['device_id'] for row in conn.execute('SELECT device_id FROM commerce_seats WHERE buyer=? ORDER BY position, device_id', (buyer,))]
        entries = [dict(row) for row in conn.execute('''SELECT t.id,t.kind,t.reference,t.created_at,e.amount FROM commerce_entries e
                                                        JOIN commerce_transfers t ON t.id=e.transfer_id WHERE account=? ORDER BY t.created_at DESC, t.id DESC LIMIT 40''', (wallet(buyer),))]
        # Own royalty accounts plus the shared demo creator; other workspaces' earnings stay private.
        accounts = (f'royalty:{ctx.workspace_id}', f'royalty:{ctx.workspace_id}:guest', 'royalty:studio')
        earnings = [{'account': label_account(ctx, row['account']), 'amount': row['amount']} for row in conn.execute(
            '''SELECT account,SUM(amount) AS amount FROM commerce_entries e JOIN commerce_transfers t ON t.id=e.transfer_id
               WHERE account IN (?,?,?) AND t.created_at>=? AND t.created_at<? GROUP BY account ORDER BY account''',
            (*accounts, month_start, month_end))]
        usage = [dict(row) for row in conn.execute('''SELECT u.*, a.artwork_id,a.device_id,a.policy FROM commerce_usage u JOIN commerce_allowances a ON a.command_id=u.command_id
                                                      WHERE a.buyer=? ORDER BY u.created_at DESC, u.bucket DESC LIMIT 30''', (buyer,))]
        return {'mode': 'sandbox', 'balance': balance(conn, wallet(buyer)), 'assets': assets, 'orders': orders, 'grants': grants,
                'subscriptions': subscriptions, 'active_plan': {**dict(active), 'buyer': public} if active else None, 'seats': seats, 'ledger': entries,
                'usage': usage, 'earnings': earnings, 'month': month,
                'plans': [{'id': key, 'amount': v[0], 'days': v[1], 'seats': v[2]} for key, v in PLANS.items()]}


from . import main as core
