"""The membership payment ledger: confirmed renewals appear once in the admin billing view."""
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
