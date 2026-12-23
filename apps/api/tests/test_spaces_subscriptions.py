"""Space activation and manual subscription orders on the unified ledger."""
from test_mvp import register
from test_portals import V1
from test_spaces import INQUIRY


def _activate(client, inquiry):
    assert client.patch(f"{V1}/admin/space-inquiries/{inquiry['id']}", json={'status': 'qualified'}).status_code == 200
    response = client.post(f"{V1}/admin/space-inquiries/{inquiry['id']}/activate",
                           json={'commercial_terms': 'Pilot display licence; signage only.'})
    assert response.status_code == 201, response.text
    return response.json()


def test_activation_creates_workspace_and_setup_and_monthly_orders(client, other):
    assert client.post(f'{V1}/space-inquiries', json={**INQUIRY, 'screens': 2}).status_code == 201
    inquiry = client.get(f'{V1}/admin/space-inquiries').json()['items'][0]
    result = _activate(client, inquiry)
    space, orders = result['space'], result['orders']
    assert space['status'] == 'onboarding' and space['workspace_id'] and space['currency'] == 'CNY'
    assert space['setup_fee_cents'] == 169900 and space['monthly_fee_cents'] == 69900 and space['screen_limit'] == 2
    assert space['workspace_name'] == 'Pebble Coffee'
    assert sorted(order['kind'] for order in orders) == ['monthly', 'setup']
    setup = next(order for order in orders if order['kind'] == 'setup')
    monthly = next(order for order in orders if order['kind'] == 'monthly')
    assert setup['status'] == 'pending' and setup['amount_cents'] == 169900
    assert monthly['status'] == 'pending' and monthly['amount_cents'] == 69900
    assert monthly['period_end'] - monthly['period_start'] == 30 * 86400
    from apps.api.app import main
    with main.db() as conn:
        ws = conn.execute('SELECT kind FROM workspaces WHERE id=?', (space['workspace_id'],)).fetchone()
        owner = conn.execute("SELECT role FROM memberships WHERE workspace_id=? AND user_id=(SELECT id FROM users WHERE email='owner@example.com')",
                             (space['workspace_id'],)).fetchone()
    assert ws['kind'] == 'space' and owner and owner['role'] == 'owner'
    assert client.get(f'{V1}/admin/space-inquiries').json()['items'][0]['status'] == 'won'
    assert client.get(f'{V1}/admin/spaces').json()['counts']['onboarding'] == 1
    assert client.get(f'{V1}/admin/pilot/summary').json()['spaces'] == {'active': 0, 'onboarding': 1, 'new_inquiries': 0, 'paid': 0}
    assert other.get(f'{V1}/admin/spaces').status_code == 403
    assert other.post(f"{V1}/admin/space-inquiries/{inquiry['id']}/activate", json={}).status_code == 403


def test_paying_the_setup_order_activates_the_space_and_next_invoice_waits(client, other):
    assert client.post(f'{V1}/space-inquiries', json=INQUIRY).status_code == 201
    inquiry = client.get(f'{V1}/admin/space-inquiries').json()['items'][0]
    result = _activate(client, inquiry)
    space = result['space']
    setup = next(order for order in result['orders'] if order['kind'] == 'setup')
    monthly = next(order for order in result['orders'] if order['kind'] == 'monthly')
    assert client.post(f"{V1}/admin/spaces/{space['id']}/invoices").status_code == 409
    paid = client.post(f"{V1}/admin/billing/orders/{setup['id']}/mark-paid", json={'payment_reference': 'BANK-SETUP-1'})
    assert paid.status_code == 200, paid.text
    assert paid.json()['status'] == 'paid' and paid.json()['provider_ref'] == 'BANK-SETUP-1'
    listed = client.get(f'{V1}/admin/spaces').json()
    assert listed['counts']['active'] == 1 and listed['items'][0]['status'] == 'active' and listed['items'][0]['started_at']
    summary = client.get(f'{V1}/admin/pilot/summary').json()
    assert summary['spaces']['active'] == 1 and summary['spaces']['paid'] == 0
    assert summary['gate4']['spaces_paid'] == {'target': 3, 'actual': 0}
    assert any(order['id'] == setup['id'] and order['status'] == 'paid' for order in listed['items'][0]['orders'])
    assert other.post(f"{V1}/admin/billing/orders/{setup['id']}/mark-paid", json={'payment_reference': 'x'}).status_code == 403
    # The first monthly invoice is still pending, so another month cannot be issued yet.
    assert client.post(f"{V1}/admin/spaces/{space['id']}/invoices").status_code == 409
    assert client.post(f"{V1}/admin/billing/orders/{monthly['id']}/mark-paid", json={'payment_reference': 'BANK-MONTH-1'}).status_code == 200
    summary = client.get(f'{V1}/admin/pilot/summary').json()
    assert summary['spaces']['paid'] == 1 and summary['gate4']['spaces_paid'] == {'target': 3, 'actual': 1}
    next_invoice = client.post(f"{V1}/admin/spaces/{space['id']}/invoices")
    assert next_invoice.status_code == 201, next_invoice.text
    assert next_invoice.json()['amount_cents'] == 69900 and next_invoice.json()['status'] == 'pending'
    later = client.get(f'{V1}/admin/spaces').json()['items'][0]
    assert later['period_start'] >= space['period_end'] and len(later['orders']) == 3
    # Setup order cannot be paid twice; a pending monthly order cannot be duplicated.
    assert client.post(f"{V1}/admin/billing/orders/{setup['id']}/mark-paid", json={'payment_reference': 'AGAIN'}).status_code == 409
    assert client.post(f"{V1}/admin/spaces/{space['id']}/invoices").status_code == 409


def test_activation_checks_market_status_and_duplicates(client):
    # North America is waitlist only in the 90-day plan.
    assert client.post(f'{V1}/space-inquiries', json={**INQUIRY, 'market': 'na', 'city': ''}).status_code == 201
    na = next(item for item in client.get(f'{V1}/admin/space-inquiries').json()['items'] if item['market'] == 'na')
    client.patch(f"{V1}/admin/space-inquiries/{na['id']}", json={'status': 'qualified'})
    assert client.post(f"{V1}/admin/space-inquiries/{na['id']}/activate", json={}).json()['detail'] == 'space_market_not_serviceable'
    # A new lead is not yet qualified.
    assert client.post(f'{V1}/space-inquiries', json={**INQUIRY, 'email': 'another@example.com'}).status_code == 201
    lead = next(item for item in client.get(f'{V1}/admin/space-inquiries').json()['items'] if item['email'] == 'another@example.com')
    assert client.post(f"{V1}/admin/space-inquiries/{lead['id']}/activate", json={}).json()['detail'] == 'space_inquiry_not_ready'
    client.patch(f"{V1}/admin/space-inquiries/{lead['id']}", json={'status': 'won'})
    assert client.post(f"{V1}/admin/space-inquiries/{lead['id']}/activate", json={}).status_code == 201
    assert client.post(f"{V1}/admin/space-inquiries/{lead['id']}/activate", json={}).json()['detail'] == 'space_already_activated'


def test_a_space_enforces_its_screen_limit_for_paired_and_browser_screens(client):
    assert client.post(f'{V1}/space-inquiries', json={**INQUIRY, 'screens': 1}).status_code == 201
    inquiry = client.get(f'{V1}/admin/space-inquiries').json()['items'][0]
    result = _activate(client, inquiry)
    space = result['space']
    assert space['screen_limit'] == 1
    first = register(client, 'SPACE-LIMIT-1')
    second = register(client, 'SPACE-LIMIT-2')
    assert client.post('/api/auth/switch-workspace', json={'workspace_id': space['workspace_id']}).status_code == 200
    try:
        paired = client.post('/api/devices/pair', json={'pair_code': first['pair_code'], 'device_name': 'Window'})
        assert paired.status_code == 200, paired.text
        refused = client.post('/api/devices/pair', json={'pair_code': second['pair_code'], 'device_name': 'Entrance'})
        assert refused.status_code == 409 and refused.json()['detail'] == 'screen_limit_reached'
        browser = client.post('/api/devices/browser', json={'name': 'Extra tab'})
        assert browser.status_code == 409 and browser.json()['detail'] == 'screen_limit_reached'
    finally:
        client.post('/api/auth/switch-workspace', json={'workspace_id': client.workspace_id})
