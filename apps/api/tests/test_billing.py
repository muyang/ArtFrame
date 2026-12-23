"""The membership payment ledger: payments, refunds and the admin billing view."""
import time

from apps.api.app import main
from conftest import CSRF
from test_portals import V1


def test_a_confirmed_manual_membership_payment_appears_once_in_the_ledger(client, other):
    request = other.post(f'{V1}/membership/renewals', json={'plan_id': 'plan_year', 'note': 'Bank transfer'})
    assert request.status_code == 201, request.text
    renewal = request.json()
    confirmed = client.post(f"{V1}/admin/member-renewals/{renewal['id']}/confirm", json={'payment_reference': 'TEST-PAY-1'})
    assert confirmed.status_code == 200, confirmed.text
    assert client.post(f"{V1}/admin/member-renewals/{renewal['id']}/confirm", json={'payment_reference': 'TEST-PAY-1'}).status_code == 409

    ledger = client.get(f'{V1}/admin/billing/orders').json()
    assert ledger['total'] == 1
    order = ledger['items'][0]
    assert order['product'] == 'membership' and order['status'] == 'paid' and order['provider'] == 'manual'
    assert order['amount_cents'] == 49900 and order['currency'] == 'CNY'
    assert order['owner_name'] == 'Other gallery' and order['provider_ref'] == 'TEST-PAY-1'
    assert order['number'] == 'BO-' + renewal['number']
    assert ledger['totals'] == [{'currency': 'CNY', 'orders': 1, 'cents': 49900}]
    assert client.get(f'{V1}/admin/billing/orders.csv').text.count('TEST-PAY-1') == 1
    assert other.get(f'{V1}/admin/billing/orders').status_code == 403
    assert other.get(f'{V1}/admin/billing/orders.csv').status_code == 403


def test_a_rejected_membership_request_is_not_in_the_ledger(client, other):
    request = other.post(f'{V1}/membership/renewals', json={'plan_id': 'plan_month', 'note': 'Unpaid'}).json()
    assert client.post(f"{V1}/admin/member-renewals/{request['id']}/reject", json={'admin_note': 'Not received'}).status_code == 200
    assert client.get(f'{V1}/admin/billing/orders').json()['total'] == 0


def test_refund_records_a_manual_refund_and_removes_membership_days(client, other, monkeypatch):
    monkeypatch.delenv('ARTFRAME_STRIPE_SECRET_KEY', raising=False)
    monkeypatch.delenv('ARTFRAME_STRIPE_WEBHOOK_SECRET', raising=False)
    request = other.post(f'{V1}/membership/renewals', json={'plan_id': 'plan_month'}).json()
    assert client.post(f"{V1}/admin/member-renewals/{request['id']}/confirm", json={'payment_reference': 'PAY-REF'}).status_code == 200
    order = client.get(f'{V1}/admin/billing/orders').json()['items'][0]
    before = other.get(f'{V1}/membership').json()['member_until']
    response = client.post(f"{V1}/admin/billing/orders/{order['id']}/refund",
                           json={'reason': 'Customer requested', 'reference': 'BANK-OUT-9', 'remove_membership_days': True})
    assert response.status_code == 200, response.text
    assert response.json()['order']['status'] == 'refunded' and response.json()['days_removed'] == 30
    assert other.get(f'{V1}/membership').json()['member_until'] < before
    assert other.get(f'{V1}/membership').json()['orders'][0]['status'] == 'refunded'
    assert client.get(f'{V1}/admin/billing/orders').json()['totals'] == []
    from apps.api.app import main
    with main.db() as conn:
        rows = conn.execute('SELECT kind, provider_ref, note FROM billing_transactions WHERE order_id=? ORDER BY created_at',
                            (order['id'],)).fetchall()
    assert [r['kind'] for r in rows] == ['payment', 'refund']
    assert rows[1]['provider_ref'] == 'BANK-OUT-9' and rows[1]['note'] == 'Customer requested'
    assert client.post(f"{V1}/admin/billing/orders/{order['id']}/refund", json={'reason': 'Again'}).status_code == 409


def test_refund_can_keep_the_membership_days(client, other, monkeypatch):
    monkeypatch.delenv('ARTFRAME_STRIPE_SECRET_KEY', raising=False)
    monkeypatch.delenv('ARTFRAME_STRIPE_WEBHOOK_SECRET', raising=False)
    request = other.post(f'{V1}/membership/renewals', json={'plan_id': 'plan_month'}).json()
    assert client.post(f"{V1}/admin/member-renewals/{request['id']}/confirm", json={'payment_reference': 'PAY-REF'}).status_code == 200
    order = client.get(f'{V1}/admin/billing/orders').json()['items'][0]
    before = other.get(f'{V1}/membership').json()['member_until']
    response = client.post(f"{V1}/admin/billing/orders/{order['id']}/refund",
                           json={'reason': 'Goodwill', 'remove_membership_days': False})
    assert response.status_code == 200 and response.json()['days_removed'] == 0
    assert other.get(f'{V1}/membership').json()['member_until'] == before
    assert client.get(f'{V1}/admin/billing/orders').json()['items'][0]['status'] == 'refunded'


def test_internal_ledger_reconciliation_passes_real_flows_and_flags_duplicate_payments(client, other, monkeypatch):
    monkeypatch.delenv('ARTFRAME_STRIPE_SECRET_KEY', raising=False)
    monkeypatch.delenv('ARTFRAME_STRIPE_WEBHOOK_SECRET', raising=False)
    clean = client.get(f'{V1}/admin/billing/reconciliation').json()
    assert clean['ok'] is True and clean['summary']['orders'] == 0
    request = other.post(f'{V1}/membership/renewals', json={'plan_id': 'plan_month'}).json()
    assert client.post(f"{V1}/admin/member-renewals/{request['id']}/confirm", json={'payment_reference': 'RECON-PAY'}).status_code == 200
    check = client.get(f'{V1}/admin/billing/reconciliation').json()
    assert check['ok'] is True and check['summary']['payment_transactions'] == 1
    order = client.get(f'{V1}/admin/billing/orders').json()['items'][0]
    assert client.post(f"{V1}/admin/billing/orders/{order['id']}/refund",
                       json={'reason': 'Reconciliation test', 'reference': 'RECON-REF'}).status_code == 200
    check = client.get(f'{V1}/admin/billing/reconciliation').json()
    assert check['ok'] is True and check['summary']['refund_transactions'] == 1
    with main.db() as conn:
        conn.execute("""INSERT INTO billing_transactions(id,order_id,kind,amount_cents,currency,provider,provider_ref,status,note,created_by,created_at)
                        VALUES(?,?,?,?,?,?,?,?,?,?,?)""",
                     ('bt_duplicate_test', order['id'], 'payment', order['amount_cents'], 'CNY', 'manual', 'DUP', 'succeeded', '', None, time.time()))
    check = client.get(f'{V1}/admin/billing/reconciliation').json()
    assert check['ok'] is False
    assert any(row['id'] == order['id'] and row['issues'] == ['duplicate_payment', 'payment_total_mismatch'] for row in check['anomalies']), check['anomalies']
    assert other.get(f'{V1}/admin/billing/reconciliation').status_code == 403
