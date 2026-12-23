"""Hardware preorder intent on concept trial registrations: no payment, order or reservation."""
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
    assert summary == {'trial_registrations': 2, 'preorder_leads': 1, 'preorder_units': 2}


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
