"""Minimal Stripe adapter: create one-time Checkout Sessions, verify webhook signatures and issue full refunds.

Only the Checkout Sessions creation and signature verification are implemented here. Keys come from the
admin Stripe settings, falling back to the process environment; the full keys are never returned to browsers.
The API process is a single writer, and billing_orders holds the authoritative state, so webhook replication is
harmless: only a pending order can become paid, once.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import urllib.error
import urllib.parse
import urllib.request

from . import config

API = 'https://api.stripe.com/v1'
SETTINGS_KEY = 'stripe_settings'


def _stored() -> dict:
    value = config.stored(SETTINGS_KEY)
    return value if isinstance(value, dict) else {}


def hint(value: str) -> str:
    return '••••' + value[-4:] if len(value) >= 8 else ('••••' if value else '')


class StripeError(Exception):
    def __init__(self, code: str, detail: str = ''):
        super().__init__(detail or code)
        self.code = code
        self.detail = detail


def secret_key() -> str:
    return (str(_stored().get('secret_key') or '') or os.getenv('ARTFRAME_STRIPE_SECRET_KEY') or '').strip()


def webhook_secret() -> str:
    return (str(_stored().get('webhook_secret') or '') or os.getenv('ARTFRAME_STRIPE_WEBHOOK_SECRET') or '').strip()


def available() -> bool:
    """Both keys and a trusted return URL are needed: create Checkout, accept its webhook, and come back to the site."""
    return bool(secret_key() and webhook_secret() and return_base())


def out() -> dict:
    """Admin-visible status; full keys are never returned, only their last four characters and source."""
    stored = _stored()
    env_secret = (os.getenv('ARTFRAME_STRIPE_SECRET_KEY') or '').strip()
    env_webhook = (os.getenv('ARTFRAME_STRIPE_WEBHOOK_SECRET') or '').strip()
    secret, webhook = secret_key(), webhook_secret()
    return {'configured': bool(secret and webhook), 'available': available(),
            'secret_key_configured': bool(secret), 'secret_key_hint': hint(secret),
            'secret_key_source': 'admin' if stored.get('secret_key') else ('environment' if env_secret else None),
            'webhook_secret_configured': bool(webhook), 'webhook_secret_hint': hint(webhook),
            'webhook_secret_source': 'admin' if stored.get('webhook_secret') else ('environment' if env_webhook else None),
            'return_base': return_base(), 'webhook_path': '/api/v1/billing/stripe/webhook'}


def return_base() -> str:
    """Trusted buyer-site origin for success/cancel returns; never taken from the request."""
    explicit = (os.getenv('ARTFRAME_BILLING_RETURN_URL') or '').strip().rstrip('/')
    if explicit:
        return explicit
    origins = config.settings.web_origins
    return origins[0].rstrip('/') if origins else ''


def _request(method: str, path: str, fields: dict | None, key: str, idempotency_key: str = '') -> dict:
    data = urllib.parse.urlencode(fields).encode() if fields is not None else None
    headers = {'Authorization': 'Bearer ' + key, 'User-Agent': 'Miowl/1.0'}
    if data is not None:
        headers['Content-Type'] = 'application/x-www-form-urlencoded'
    if idempotency_key:
        headers['Idempotency-Key'] = idempotency_key
    request = urllib.request.Request(API + path, data=data, method=method, headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            return json.loads(response.read().decode())
    except urllib.error.HTTPError as error:
        detail = ''
        try:
            detail = json.loads(error.read().decode()).get('error', {}).get('message', '')
        except (ValueError, AttributeError, TypeError):
            pass
        raise StripeError('billing_provider_rejected', detail[:300])
    except (urllib.error.URLError, TimeoutError, OSError) as error:
        raise StripeError('billing_unavailable', str(error)[:200])


def _post(path: str, fields: dict, key: str) -> dict:
    return _request('POST', path, fields, key, 'miowl-' + str(fields.get('metadata[order_id]', 'checkout')))


def _get(path: str, key: str) -> dict:
    return _request('GET', path, None, key)


def create_checkout(order, plan: dict, locale: str, customer_email: str = '') -> dict:
    """Create a one-time Checkout Session for a pending billing order. Returns Stripe's session id and URL."""
    key = secret_key()
    if not key:
        raise StripeError('billing_not_configured')
    base = return_base()
    if not base:
        raise StripeError('billing_not_configured')
    label = (f"Miowl 会员 · {plan['name_zh']}" if locale == 'zh' else f"Miowl membership · {plan['name_en']}")
    fields = {
        'mode': 'payment',
        'success_url': f'{base}/{locale}/owner?view=membership&checkout=success',
        'cancel_url': f'{base}/{locale}/owner?view=membership&checkout=cancel',
        'customer_email': customer_email,
        'client_reference_id': order['id'],
        'line_items[0][quantity]': '1',
        'line_items[0][price_data][currency]': order['currency'].lower(),
        'line_items[0][price_data][unit_amount]': str(order['amount_cents']),
        'line_items[0][price_data][product_data][name]': label,
        'metadata[order_id]': order['id'],
        'metadata[order_number]': order['number'],
        'metadata[workspace_id]': order['owner_id'],
        'metadata[plan_id]': plan['id'],
        'metadata[days]': str(plan['days']),
    }
    if not customer_email:
        fields.pop('customer_email')
    response = _post('/checkout/sessions', fields, key)
    if not response.get('id') or not response.get('url'):
        raise StripeError('billing_provider_rejected', 'missing checkout url')
    return {'id': response['id'], 'url': response['url'], 'expires_at': response.get('expires_at')}


def refund_checkout(order, amount_cents: int | None = None) -> dict:
    """Full refund of a paid Checkout Session through Stripe, idempotently per Miowl order."""
    key = secret_key()
    if not key:
        raise StripeError('billing_not_configured')
    session_id = order['checkout_session'] or order['provider_ref'] or ''
    if not session_id:
        raise StripeError('billing_provider_rejected', 'missing checkout session')
    session = _get('/checkout/sessions/' + urllib.parse.quote(session_id, safe=''), key)
    payment_intent = session.get('payment_intent')
    if not payment_intent:
        raise StripeError('billing_provider_rejected', 'missing payment intent')
    fields = {
        'payment_intent': str(payment_intent),
        'amount': str(int(amount_cents if amount_cents is not None else order['amount_cents'])),
        'metadata[order_id]': order['id'],
        'metadata[order_number]': order['number'],
        'metadata[miowl_refund]': 'full',
    }
    response = _request('POST', '/refunds', fields, key, 'miowl-refund-' + order['id'])
    if not response.get('id'):
        raise StripeError('billing_provider_rejected', 'missing refund id')
    return response


def verify_webhook(payload: bytes, header: str, secret: str = '', now: float | None = None) -> None:
    """Validate the Stripe-Signature header against the raw request body."""
    secret = secret or webhook_secret()
    if not secret:
        raise StripeError('billing_not_configured')
    if not header:
        raise StripeError('invalid_signature')
    timestamp, signatures = '', []
    for part in header.split(','):
        name, _, value = part.strip().partition('=')
        if name == 't':
            timestamp = value
        elif name == 'v1':
            signatures.append(value)
    if not timestamp or not signatures:
        raise StripeError('invalid_signature')
    try:
        stamp = int(timestamp)
    except ValueError:
        raise StripeError('invalid_signature')
    if now is not None and abs(now - stamp) > 300:
        raise StripeError('invalid_signature')
    expected = hmac.new(secret.encode(), f'{timestamp}.'.encode() + payload, hashlib.sha256).hexdigest()
    if not any(hmac.compare_digest(expected, candidate) for candidate in signatures):
        raise StripeError('invalid_signature')
