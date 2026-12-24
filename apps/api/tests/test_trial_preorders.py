"""Hardware preorder intent on concept trial registrations: no payment, order or reservation."""
from apps.api.app import main
from test_portals import V1

BASE = {'product_id': 'fr_156', 'name': 'Wang Fang', 'email': 'wang@example.com', 'phone': '+86 138-0000-1234',
        'city': 'Shanghai', 'note': 'Living room'}


def test_a_preorder_intent_records_price_acceptance_but_creates_no_order(client):
    trial = {**BASE, 'preorder': True, 'quantity': 2, 'target_price_cents': 39900, 'target_currency': 'USD',
             'install_mode': 'wall', 'wall_size': '260 × 160 cm', 'delivery_window': 'Q2 2027'}
    response = client.post(f'{V1}/store/trials', json=trial)
    assert response.status_code == 201, response.text
    saved = response.json()
    assert saved['preorder'] == 1 and saved['quantity'] == 2 and saved['target_price_cents'] == 39900
    assert saved['target_currency'] == 'USD' and saved['install_mode'] == 'wall' and saved['wall_size'] == '260 × 160 cm'
    assert saved['delivery_window'] == 'Q2 2027'
    assert client.get(f'{V1}/admin/orders').json()['counts']['new'] == 0

    plain = client.post(f'{V1}/store/trials', json={**BASE, 'email': 'plain@example.com', 'preorder': False,
                                                     'quantity': 9, 'target_price_cents': 12345}).json()
    assert plain['preorder'] == 0 and plain['quantity'] == 0 and plain['target_price_cents'] is None
    intents = client.get(f'{V1}/admin/trials', params={'preorder': 'true'}).json()
    assert intents['total'] == 1 and intents['items'][0]['email'] == 'wang@example.com'
    assert client.get(f'{V1}/admin/trials', params={'preorder': 'false'}).json()['total'] == 1
    assert client.get(f'{V1}/admin/trials', params={'q': 'shanghai', 'preorder': 'true'}).json()['total'] == 1
    csv = client.get(f'{V1}/admin/trials.csv', params={'preorder': 'true'}).text
    assert 'preorder' in csv and '399.00' in csv and 'USD' in csv and 'Q2 2027' in csv and 'plain@example.com' not in csv
    summary = client.get(f'{V1}/admin/pilot/summary').json()['hardware']
    assert summary == {'trial_registrations': 2, 'preorder_leads': 1, 'preorder_units': 0, 'preorder_pending_units': 2,
                       'preorder_excluded_units': 0}


def test_preorder_intent_requires_quantity_and_price(client):
    base = {**BASE, 'preorder': True, 'quantity': 1, 'target_price_cents': 10000}
    missing_qty = client.post(f'{V1}/store/trials', json={**base, 'quantity': 0})
    assert missing_qty.status_code == 422 and missing_qty.json()['detail'] == 'preorder_quantity_required'
    missing_price = client.post(f'{V1}/store/trials', json={**base, 'target_price_cents': None})
    assert missing_price.status_code == 422 and missing_price.json()['detail'] == 'preorder_price_required'
    too_many = client.post(f'{V1}/store/trials', json={**base, 'quantity': 21})
    assert too_many.status_code == 422


def test_an_updated_trial_replaces_the_preorder_details(client):
    first = client.post(f'{V1}/store/trials', json={**BASE, 'preorder': True, 'quantity': 1, 'target_price_cents': 10000}).json()
    second = client.post(f'{V1}/store/trials', json={**BASE, 'preorder': True, 'quantity': 3, 'target_price_cents': 19900,
                                                     'target_currency': 'CNY', 'install_mode': 'desk'}).json()
    assert second['id'] == first['id'] and second['quantity'] == 3 and second['target_price_cents'] == 19900
    listed = client.get(f'{V1}/admin/trials').json()
    assert listed['total'] == 1 and listed['items'][0]['quantity'] == 3 and listed['items'][0]['install_mode'] == 'desk'


def test_an_admin_qualifies_a_preorder_intent_for_the_g20_target(client, other):
    created = client.post(f'{V1}/store/trials', json={**BASE, 'preorder': True, 'quantity': 2, 'target_price_cents': 39900}).json()
    assert created['preorder'] == 1 and 'preorder_status' not in created
    listed = client.get(f'{V1}/admin/trials').json()['items'][0]
    assert listed['preorder_status'] == 'new' and listed['preorder_checked_at'] is None and listed['preorder_checked_by'] is None
    assert client.get(f'{V1}/admin/trials', params={'preorder_status': 'qualified'}).json()['total'] == 0
    reviewed = client.patch(f"{V1}/admin/trials/{created['id']}/preorder", json={'status': 'qualified', 'note': 'Reachable by email'})
    assert reviewed.status_code == 200, reviewed.text
    item = reviewed.json()
    assert item['preorder_status'] == 'qualified' and item['preorder_checked_at'] > 0 and item['preorder_check_note'] == 'Reachable by email'
    assert client.get(f'{V1}/admin/trials', params={'preorder_status': 'qualified'}).json()['total'] == 1
    summary = client.get(f'{V1}/admin/pilot/summary').json()['hardware']
    assert summary['preorder_units'] == 2 and summary['preorder_pending_units'] == 0 and summary['preorder_excluded_units'] == 0
    csv = client.get(f'{V1}/admin/trials.csv', params={'preorder_status': 'qualified'}).text
    assert 'qualified' in csv and 'Reachable by email' in csv
    assert other.patch(f"{V1}/admin/trials/{created['id']}/preorder", json={'status': 'excluded'}).status_code == 403
    excluded = client.patch(f"{V1}/admin/trials/{created['id']}/preorder", json={'status': 'excluded', 'note': 'Unreachable'})
    assert excluded.status_code == 200 and excluded.json()['preorder_status'] == 'excluded'
    summary = client.get(f'{V1}/admin/pilot/summary').json()['hardware']
    assert summary['preorder_units'] == 0 and summary['preorder_excluded_units'] == 2
    reset = client.patch(f"{V1}/admin/trials/{created['id']}/preorder", json={'status': 'new'}).json()
    assert reset['preorder_status'] == 'new' and reset['preorder_checked_at'] is None and reset['preorder_checked_by'] is None
    assert client.patch(f"{V1}/admin/trials/{created['id']}/preorder", json={'status': 'maybe'}).status_code == 422
    assert client.patch(f'{V1}/admin/trials/missing/preorder', json={'status': 'qualified'}).status_code == 404
    with main.db() as conn:
        assert conn.execute("SELECT COUNT(*) FROM audit_log WHERE action='store.preorder_reviewed'").fetchone()[0] == 3


def test_a_non_preorder_trial_cannot_be_qualified(client):
    plain = client.post(f'{V1}/store/trials', json={**BASE, 'email': 'plain@example.com'}).json()
    assert 'preorder_status' not in plain
    response = client.patch(f"{V1}/admin/trials/{plain['id']}/preorder", json={'status': 'qualified'})
    assert response.status_code == 409 and response.json()['detail'] == 'trial_not_preorder'


def test_a_customer_update_requires_a_fresh_review(client):
    created = client.post(f'{V1}/store/trials', json={**BASE, 'preorder': True, 'quantity': 1, 'target_price_cents': 10000}).json()
    assert client.patch(f"{V1}/admin/trials/{created['id']}/preorder", json={'status': 'qualified'}).json()['preorder_status'] == 'qualified'
    client.post(f'{V1}/store/trials', json={**BASE, 'preorder': True, 'quantity': 3, 'target_price_cents': 19900})
    item = client.get(f'{V1}/admin/trials').json()['items'][0]
    assert item['quantity'] == 3 and item['preorder_status'] == 'new' and item['preorder_checked_at'] is None
    assert client.get(f'{V1}/admin/pilot/summary').json()['hardware']['preorder_units'] == 0


def test_north_america_hardware_price_test_is_separate_from_china_g4(client):
    base = {**BASE, 'preorder': True, 'target_currency': 'USD', 'market': 'na', 'country': 'US', 'install_mode': 'wall'}
    first = client.post(f'{V1}/store/trials', json={**base, 'email': 'na1@example.com', 'quantity': 2, 'target_price_cents': 49900})
    second = client.post(f'{V1}/store/trials', json={**base, 'email': 'na2@example.com', 'quantity': 1, 'target_price_cents': 69900})
    assert first.status_code == 201 and second.status_code == 201
    assert first.json()['market'] == 'na' and first.json()['country'] == 'US'
    summary = client.get(f'{V1}/admin/pilot/summary').json()
    assert summary['hardware']['preorder_units'] == 0 and summary['gate4']['preorder_units']['actual'] == 0
    na = summary['north_america_hardware']
    assert na['leads'] == 2 and na['units'] == 3 and na['pending_units'] == 3
    assert na['target_price_median_cents'] == 59900 and na['target_price_min_cents'] == 49900 and na['target_price_max_cents'] == 69900
    assert na['product_mix'][0]['product_id'] == BASE['product_id'] and na['product_mix'][0]['leads'] == 2
    listed = client.get(f'{V1}/admin/north-america/interests').json()['hardware']
    assert listed['leads'] == 2 and listed['target_price_median_cents'] == 59900
    assert client.get(f'{V1}/admin/trials', params={'preorder': 'true', 'market': 'na'}).json()['total'] == 2
    assert client.get(f'{V1}/admin/trials', params={'preorder': 'true', 'market': 'cn'}).json()['total'] == 0
    csv = client.get(f'{V1}/admin/trials.csv', params={'preorder': 'true', 'market': 'na'}).text
    assert 'na1@example.com' in csv and 'na' in csv and 'US' in csv
