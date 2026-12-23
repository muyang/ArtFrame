"""Stripe Checkout: create a pending order, then confirm it only through a verified webhook."""
import hashlib
import hmac
import json
import time
from typing import Optional

from conftest import CSRF
from test_portals import V1

SECRET = 'sk_test_miowl'
WEBHOOK = 'whsec_miowl_test'


def _sign(payload: bytes, secret: str = WEBHOOK, at: Optional[int] = None) -> str:
    timestamp = str(int(time.time() if at is None else at))
    signature = hmac.new(secret.encode(), timestamp.encode() + b'.' + payload, hashlib.sha256).hexdigest()
    return f't={timestamp},v1={signature}'


def _webhook(event: dict, secret: str = WEBHOOK) -> dict:
    payload = json.dumps(event).encode()
    return {'content': payload, 'headers': {'Stripe-Signature': _sign(payload, secret), 'Content-Type': 'application/json'}}


def test_online_membership_checkout_is_hidden_without_stripe_keys(client, other, monkeypatch):
    monkeypatch.delenv('ARTFRAME_STRIPE_SECRET_KEY', raising=False)
    monkeypatch.delenv('ARTFRAME_STRIPE_WEBHOOK_SECRET', raising=False)
    assert other.get(f'{V1}/membership').json()['online_payment'] is False
    response = other.post(f'{V1}/membership/checkout', json={'plan_id': 'plan_month', 'locale': 'zh'})
    assert response.status_code == 503 and response.json()['detail'] == 'billing_not_configured'
    assert client.get(f'{V1}/admin/billing/orders').json()['total'] == 0


def test_stripe_checkout_and_signed_webhook_extend_membership_once(client, other, monkeypatch):
    monkeypatch.setenv('ARTFRAME_STRIPE_SECRET_KEY', SECRET)
    monkeypatch.setenv('ARTFRAME_STRIPE_WEBHOOK_SECRET', WEBHOOK)
    calls = []

    def fake_post(path, fields, key):
        calls.append((path, fields, key))
        return {'id': 'cs_test_1', 'url': 'https://checkout.stripe.test/cs_test_1', 'expires_at': int(time.time()) + 86400}

    from apps.api.app import billing_stripe
    monkeypatch.setattr(billing_stripe, '_post', fake_post)
    before = other.get(f'{V1}/membership').json()
    assert before['online_payment'] is True
    started = other.post(f'{V1}/membership/checkout', json={'plan_id': 'plan_month', 'locale': 'zh'})
    assert started.status_code == 200, started.text
    order = started.json()
    assert order['url'] == 'https://checkout.stripe.test/cs_test_1'
    assert calls and calls[0][0] == '/checkout/sessions'
    fields = calls[0][1]
    assert fields['line_items[0][price_data][unit_amount]'] == '4900'
    assert fields['line_items[0][price_data][currency]'] == 'cny'
    assert fields['metadata[order_id]'] == order['order_id']

    pending = client.get(f'{V1}/admin/billing/orders').json()['items'][0]
    assert pending['status'] == 'pending' and pending['provider'] == 'stripe' and pending['amount_cents'] == 4900
    owner_pending = other.get(f'{V1}/membership').json()['orders'][0]
    assert owner_pending['status'] == 'pending' and owner_pending['checkout_url'] == order['url']
    event = {'id': 'evt_test_1', 'type': 'checkout.session.completed', 'data': {'object': {
        'id': 'cs_test_1', 'payment_status': 'paid', 'amount_total': 4900, 'currency': 'cny',
        'metadata': {'order_id': order['order_id']}, 'client_reference_id': order['order_id']}}}
    response = client.post(f'{V1}/billing/stripe/webhook', **_webhook(event))
    assert response.status_code == 200, response.text
    paid = client.get(f'{V1}/admin/billing/orders').json()['items'][0]
    assert paid['status'] == 'paid' and paid['provider_ref'] == 'cs_test_1'
    after = other.get(f'{V1}/membership').json()
    assert after['days_left'] == 30 and after['member_until'] > (before['member_until'] or 0)
    assert after['events'][0]['kind'] == 'renewal' and after['events'][0]['reference'] == order['number']
    assert other.get(f'{V1}/membership').json()['renewals'] == []
    assert other.get(f'{V1}/membership').json()['orders'][0]['status'] == 'paid'

    duplicate = client.post(f'{V1}/billing/stripe/webhook', **_webhook(event))
    assert duplicate.status_code == 200
    assert other.get(f'{V1}/membership').json()['days_left'] == 30

    forged = dict(event)
    bad = _webhook(forged, secret='wrong')
    assert client.post(f'{V1}/billing/stripe/webhook', **bad).status_code == 400
    assert other.get(f'{V1}/membership').json()['days_left'] == 30

    refund_calls = []

    def fake_refund(paid_order, amount):
        refund_calls.append((paid_order['id'], amount))
        return {'id': 're_test_1'}

    monkeypatch.setattr(billing_stripe, 'refund_checkout', fake_refund)
    before_refund = other.get(f'{V1}/membership').json()['member_until']
    refunded = client.post(f"{V1}/admin/billing/orders/{order['order_id']}/refund",
                           json={'reason': 'Customer requested', 'remove_membership_days': True})
    assert refunded.status_code == 200, refunded.text
    assert refund_calls == [(order['order_id'], 4900)]
    assert refunded.json()['order']['status'] == 'refunded'
    assert other.get(f'{V1}/membership').json()['member_until'] < before_refund
    assert client.get(f'{V1}/admin/billing/orders').json()['items'][0]['status'] == 'refunded'
    assert client.get(f'{V1}/admin/billing/orders').json()['totals'] == []


def test_failed_checkout_provider_marks_order_cancelled(client, other, monkeypatch):
    monkeypatch.setenv('ARTFRAME_STRIPE_SECRET_KEY', SECRET)
    monkeypatch.setenv('ARTFRAME_STRIPE_WEBHOOK_SECRET', WEBHOOK)
    from apps.api.app import billing_stripe
    monkeypatch.setattr(billing_stripe, '_post', lambda path, fields, key: (_ for _ in ()).throw(billing_stripe.StripeError('billing_unavailable')))
    assert other.post(f'{V1}/membership/checkout', json={'plan_id': 'plan_month', 'locale': 'zh'}).status_code == 503
    ledger = client.get(f'{V1}/admin/billing/orders').json()
    assert ledger['total'] == 1 and ledger['items'][0]['status'] == 'cancelled'


def test_expired_checkout_cancels_a_pending_order(client, other, monkeypatch):
    monkeypatch.setenv('ARTFRAME_STRIPE_SECRET_KEY', SECRET)
    monkeypatch.setenv('ARTFRAME_STRIPE_WEBHOOK_SECRET', WEBHOOK)
    from apps.api.app import billing_stripe
    monkeypatch.setattr(billing_stripe, '_post', lambda path, fields, key: {
        'id': 'cs_expired', 'url': 'https://checkout.stripe.test/cs_expired', 'expires_at': int(time.time()) + 86400})
    started = other.post(f'{V1}/membership/checkout', json={'plan_id': 'plan_month', 'locale': 'zh'}).json()
    event = {'id': 'evt_expired', 'type': 'checkout.session.expired', 'data': {'object': {
        'id': 'cs_expired', 'metadata': {'order_id': started['order_id']}}}}
    assert client.post(f'{V1}/billing/stripe/webhook', **_webhook(event)).status_code == 200
    order = client.get(f'{V1}/admin/billing/orders').json()['items'][0]
    assert order['status'] == 'cancelled'
    assert other.get(f'{V1}/membership').json()['days_left'] in (None, 0)


def test_stripe_keys_can_be_saved_in_admin_without_exposing_them(client, other, monkeypatch):
    monkeypatch.delenv('ARTFRAME_STRIPE_SECRET_KEY', raising=False)
    monkeypatch.delenv('ARTFRAME_STRIPE_WEBHOOK_SECRET', raising=False)
    initial = client.get(f'{V1}/admin/billing/stripe').json()
    assert initial['configured'] is False and initial['secret_key_source'] is None and initial['webhook_secret_source'] is None
    assert other.get(f'{V1}/admin/billing/stripe').status_code == 403
    assert client.put(f'{V1}/admin/billing/stripe', json={'secret_key': 'bad', 'webhook_secret': 'bad'}).status_code == 422
    saved = client.put(f'{V1}/admin/billing/stripe', json={'secret_key': 'sk_test_admin1234',
                                                            'webhook_secret': 'whsec_admin1234'})
    assert saved.status_code == 200, saved.text
    data = saved.json()
    assert data['configured'] is True and data['secret_key_source'] == 'admin' and data['webhook_secret_source'] == 'admin'
    assert data['secret_key_hint'].endswith('1234') and data['webhook_secret_hint'].endswith('1234')
    assert 'sk_test_admin1234' not in saved.text and 'whsec_admin1234' not in saved.text
    from apps.api.app import billing_stripe
    assert billing_stripe.secret_key() == 'sk_test_admin1234' and billing_stripe.webhook_secret() == 'whsec_admin1234'
    monkeypatch.setenv('ARTFRAME_STRIPE_SECRET_KEY', 'sk_test_env1234')
    monkeypatch.setenv('ARTFRAME_STRIPE_WEBHOOK_SECRET', 'whsec_env1234')
    cleared = client.delete(f'{V1}/admin/billing/stripe')
    assert cleared.status_code == 200 and cleared.json()['secret_key_source'] == 'environment'
    assert cleared.json()['secret_key_hint'].endswith('1234') and cleared.json()['configured'] is True
