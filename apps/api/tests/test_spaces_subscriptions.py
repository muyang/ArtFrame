"""Space activation and manual subscription orders on the unified ledger."""
import time

from apps.api.app import main
from test_mvp import register
from test_portals import V1, artist_client, upload_work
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


def _premium_work(client):
    painter = artist_client()
    work = upload_work(painter, 'Space Premium')
    assert painter.post(f"{V1}/artist/works/{work['id']}/submit").status_code == 200
    assert client.post(f"{V1}/admin/reviews/{work['id']}/decision", json={'decision': 'approve'}).status_code == 200
    return work['id']


def test_paid_space_months_grant_premium_content_access(client):
    work_id = _premium_work(client)
    assert client.post(f'{V1}/space-inquiries', json={**INQUIRY, 'screens': 1}).status_code == 201
    inquiry = client.get(f'{V1}/admin/space-inquiries').json()['items'][0]
    result = _activate(client, inquiry)
    space = result['space']
    setup = next(order for order in result['orders'] if order['kind'] == 'setup')
    monthly = next(order for order in result['orders'] if order['kind'] == 'monthly')
    assert client.post(f"{V1}/admin/billing/orders/{setup['id']}/mark-paid", json={'payment_reference': 'SPACE-SETUP'}).status_code == 200
    assert client.post('/api/v1/auth/switch-workspace', json={'workspace_id': space['workspace_id']}).status_code == 200
    try:
        frame = client.post('/api/v1/devices/browser', json={'name': 'Window screen'})
        assert frame.status_code == 201, frame.text
        device_id = frame.json()['device_id']
        with main.db() as conn:
            conn.execute('UPDATE workspaces SET member_until=? WHERE id=?', (time.time() + 365 * 86400, space['workspace_id']))
        refused = client.post('/api/v1/devices/push', json={'device_id': device_id, 'artwork_id': work_id})
        assert refused.status_code == 402 and refused.json()['detail'] == 'membership_required'
        assert client.post(f"{V1}/admin/billing/orders/{monthly['id']}/mark-paid", json={'payment_reference': 'SPACE-MONTH'}).status_code == 200
        allowed = client.post('/api/v1/devices/push', json={'device_id': device_id, 'artwork_id': work_id})
        assert allowed.status_code == 202, allowed.text
        summary = client.get('/api/v1/auth/me').json()['space']
        assert summary['entitled'] is True and summary['paid_until'] > time.time()
        assert client.get(f'{V1}/collections').json()['entitled'] is True
    finally:
        client.post('/api/v1/auth/switch-workspace', json={'workspace_id': client.workspace_id})


def test_a_space_can_be_paused_resumed_and_ended(client):
    assert client.post(f'{V1}/space-inquiries', json={**INQUIRY, 'screens': 1}).status_code == 201
    inquiry = client.get(f'{V1}/admin/space-inquiries').json()['items'][0]
    result = _activate(client, inquiry)
    space = result['space']
    setup = next(order for order in result['orders'] if order['kind'] == 'setup')
    monthly = next(order for order in result['orders'] if order['kind'] == 'monthly')
    assert client.post(f"{V1}/admin/spaces/{space['id']}/pause", json={'note': 'Too early'}).status_code == 409
    assert client.post(f"{V1}/admin/billing/orders/{setup['id']}/mark-paid", json={'payment_reference': 'LIFE-SETUP'}).status_code == 200
    paused = client.post(f"{V1}/admin/spaces/{space['id']}/pause", json={'note': 'Winter break'})
    assert paused.status_code == 200 and paused.json()['status'] == 'paused' and paused.json()['paused_at']
    assert paused.json()['status_note'] == 'Winter break'
    assert client.post('/api/v1/auth/switch-workspace', json={'workspace_id': space['workspace_id']}).status_code == 200
    try:
        blocked = client.post('/api/v1/devices/browser', json={'name': 'Closed screen'})
        assert blocked.status_code == 409 and blocked.json()['detail'] == 'space_unavailable'
        assert client.post(f"{V1}/admin/spaces/{space['id']}/invoices").status_code == 409
        resumed = client.post(f"{V1}/admin/spaces/{space['id']}/resume", json={'note': 'Back'})
        assert resumed.status_code == 200 and resumed.json()['status'] == 'active' and resumed.json()['paused_at'] is None
        assert client.post(f"{V1}/admin/billing/orders/{monthly['id']}/mark-paid", json={'payment_reference': 'LIFE-MONTH'}).status_code == 200
        nxt = client.post(f"{V1}/admin/spaces/{space['id']}/invoices")
        assert nxt.status_code == 201
        pending_id = nxt.json()['id']
        assert client.post('/api/v1/devices/browser', json={'name': 'Open screen'}).status_code == 201
        ended = client.post(f"{V1}/admin/spaces/{space['id']}/end", json={'note': 'Customer cancelled'})
        assert ended.status_code == 200 and ended.json()['status'] == 'ended' and ended.json()['ended_at']
        assert ended.json()['status_note'] == 'Customer cancelled'
        assert any(order['id'] == pending_id and order['status'] == 'cancelled' for order in ended.json()['orders'])
        again = client.post('/api/v1/devices/browser', json={'name': 'Too late'})
        assert again.status_code == 409 and again.json()['detail'] == 'space_unavailable'
    finally:
        client.post('/api/v1/auth/switch-workspace', json={'workspace_id': client.workspace_id})
    assert client.post(f"{V1}/admin/spaces/{space['id']}/pause", json={}).status_code == 409
    assert client.post(f"{V1}/admin/spaces/{space['id']}/resume", json={}).status_code == 409
    assert client.post(f"{V1}/admin/spaces/{space['id']}/end", json={}).status_code == 409


def test_space_service_and_commercial_records_are_kept(client, other):
    assert client.post(f'{V1}/space-inquiries', json={**INQUIRY, 'screens': 1}).status_code == 201
    inquiry = client.get(f'{V1}/admin/space-inquiries').json()['items'][0]
    result = _activate(client, inquiry)
    space = result['space']
    assert client.get(f"{V1}/admin/spaces/{space['id']}/records").json() == {'items': []}
    created = client.post(f"{V1}/admin/spaces/{space['id']}/records", json={
        'kind': 'authorization', 'period': '2027-01', 'content_summary': 'January curated set',
        'authorization_summary': 'Window and entrance screens; one month; no printed use', 'notes': 'Signed sheet filed'})
    assert created.status_code == 201, created.text
    record = created.json()
    assert record['kind'] == 'authorization' and record['period'] == '2027-01'
    assert record['content_summary'] == 'January curated set' and record['created_by_email'] == 'owner@example.com'
    listed = client.get(f"{V1}/admin/spaces/{space['id']}/records").json()['items']
    assert len(listed) == 1 and listed[0]['authorization_summary'].startswith('Window and entrance')
    empty = client.post(f"{V1}/admin/spaces/{space['id']}/records", json={'kind': 'monthly'})
    assert empty.status_code == 422 and empty.json()['detail'] == 'space_record_required'
    assert client.post(f'{V1}/admin/spaces/missing/records', json={'notes': 'x'}).status_code == 404
    assert other.post(f"{V1}/admin/spaces/{space['id']}/records", json={'notes': 'x'}).status_code == 403
    assert other.get(f"{V1}/admin/spaces/{space['id']}/records").status_code == 403


def test_a_managed_space_does_not_get_home_membership_or_self_serve_billing(client):
    assert client.post(f'{V1}/space-inquiries', json={**INQUIRY, 'screens': 1}).status_code == 201
    inquiry = client.get(f'{V1}/admin/space-inquiries').json()['items'][0]
    result = _activate(client, inquiry)
    space = result['space']
    creds = register(client, 'SPACE-HW-1')
    assert client.post('/api/v1/auth/switch-workspace', json={'workspace_id': space['workspace_id']}).status_code == 200
    try:
        paired = client.post('/api/v1/devices/pair', json={'pair_code': creds['pair_code'], 'device_name': 'Wall screen'})
        assert paired.status_code == 200, paired.text
        with main.db() as conn:
            until = conn.execute('SELECT member_until FROM workspaces WHERE id=?', (space['workspace_id'],)).fetchone()['member_until']
        assert until is None
        membership = client.get('/api/v1/membership').json()
        assert membership['state'] == 'none' and membership['can_renew'] is False
        refused = client.post('/api/v1/membership/renewals', json={'plan_id': 'plan_month'})
        assert refused.status_code == 409 and refused.json()['detail'] == 'space_membership_not_available'
        checkout = client.post('/api/v1/membership/checkout', json={'plan_id': 'plan_month', 'locale': 'zh'})
        assert checkout.status_code == 409 and checkout.json()['detail'] == 'space_membership_not_available'
    finally:
        client.post('/api/v1/auth/switch-workspace', json={'workspace_id': client.workspace_id})


def test_space_contact_can_be_invited_to_the_workspace(client, other):
    from fastapi.testclient import TestClient
    from conftest import CSRF, PASSWORD
    assert client.post(f'{V1}/space-inquiries', json={**INQUIRY, 'screens': 1}).status_code == 201
    inquiry = client.get(f'{V1}/admin/space-inquiries').json()['items'][0]
    space = _activate(client, inquiry)['space']
    first = client.post(f"{V1}/admin/spaces/{space['id']}/invite")
    second = client.post(f"{V1}/admin/spaces/{space['id']}/invite")
    assert first.status_code == 201 and second.status_code == 201
    assert first.json()['id'] != second.json()['id'] and second.json()['role'] == 'admin'
    anon = TestClient(main.app)
    assert anon.get(f"{V1}/auth/invitations/{first.json()['token']}").status_code == 404
    preview = anon.get(f"{V1}/auth/invitations/{second.json()['token']}").json()
    assert preview['email'] == INQUIRY['email'] and preview['role'] == 'admin' and preview['has_account'] is False
    joiner = TestClient(main.app)
    joiner.headers.update(CSRF)
    accepted = joiner.post(f'{V1}/auth/accept-invite', json={'token': second.json()['token'], 'name': 'Li Wei',
                                                              'password': PASSWORD})
    assert accepted.status_code == 200, accepted.text
    assert joiner.get(f'{V1}/auth/me').json()['role'] == 'admin'
    assert joiner.get(f'{V1}/auth/me').json()['workspace_id'] == space['workspace_id']
    already = client.post(f"{V1}/admin/spaces/{space['id']}/invite")
    assert already.status_code == 409 and already.json()['detail'] == 'already_member'
    assert other.post(f"{V1}/admin/spaces/{space['id']}/invite").status_code == 403
    assert client.post(f"{V1}/admin/spaces/{space['id']}/end", json={}).status_code == 200
    ended = client.post(f"{V1}/admin/spaces/{space['id']}/invite")
    assert ended.status_code == 409 and ended.json()['detail'] == 'space_already_ended'


def test_space_prices_apply_to_future_activations_only(client):
    assert client.post(f'{V1}/space-inquiries', json=INQUIRY).status_code == 201
    first = client.get(f'{V1}/admin/space-inquiries').json()['items'][0]
    old = _activate(client, first)
    assert old['space']['setup_fee_cents'] == 169900 and old['space']['monthly_fee_cents'] == 69900
    changed = client.put(f'{V1}/admin/space-pricing', json={'cn_setup_fee_cents': 199900, 'cn_monthly_fee_cents': 79900,
                                                            'na_setup_fee_cents': 29900, 'na_monthly_fee_cents': 12900})
    assert changed.status_code == 200, changed.text
    assert changed.json()['cn'] == {'currency': 'CNY', 'setup_fee_cents': 199900, 'monthly_fee_cents': 79900}
    assert changed.json()['na'] == {'currency': 'USD', 'setup_fee_cents': 29900, 'monthly_fee_cents': 12900}
    listed = client.get(f'{V1}/admin/space-inquiries').json()
    assert listed['pricing']['cn']['setup_fee_cents'] == 199900
    assert client.get(f'{V1}/auth/status').json()['pricing']['space']['cn']['monthly_fee_cents'] == 79900
    assert client.get(f'{V1}/admin/spaces').json()['items'][0]['setup_fee_cents'] == 169900
    assert client.post(f'{V1}/space-inquiries', json={**INQUIRY, 'email': 'next@pebble.example'}).status_code == 201
    second = next(item for item in client.get(f'{V1}/admin/space-inquiries').json()['items'] if item['email'] == 'next@pebble.example')
    new = _activate(client, second)
    assert new['space']['setup_fee_cents'] == 199900 and new['space']['monthly_fee_cents'] == 79900
    setup = next(order for order in new['orders'] if order['kind'] == 'setup')
    monthly = next(order for order in new['orders'] if order['kind'] == 'monthly')
    assert setup['amount_cents'] == 199900 and monthly['amount_cents'] == 79900
    assert client.put(f'{V1}/admin/space-pricing', json={'cn_setup_fee_cents': -1, 'cn_monthly_fee_cents': 1,
                                                          'na_setup_fee_cents': 1, 'na_monthly_fee_cents': 1}).status_code == 422
