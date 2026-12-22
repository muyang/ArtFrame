"""Hardware store: products managed in the console, order requests from the buyer website, back-office origin guard."""
from fastapi.testclient import TestClient

from apps.api.app import config, main, migrations
from conftest import CSRF
from test_portals import V1, artist_client

ORDER = {'product_id': 'fr_156', 'quantity': 2, 'contact_name': 'Wang Fang', 'phone': '+86 138-0000-1234',
         'address': 'Room 1, 8 Garden Road, Hangzhou', 'note': 'Weekday mornings'}
PRODUCT = {'name_zh': '测试相框', 'name_en': 'Test frame', 'summary_zh': '摘要', 'summary_en': 'Summary', 'specs_zh': '屏幕：10 英寸',
           'specs_en': 'Screen: 10″', 'price_cents': 50000, 'aspect': '4:3', 'orientation': 'portrait', 'panels': 1, 'finish': 'oak',
           'stock': 'in_stock', 'active': True, 'sort': 5}


def sale_product(client, **overrides):
    """A product whose prototype gate is open, for tests that exercise the order flow."""
    body = {**PRODUCT, 'name_zh': '在售测试相框', 'name_en': 'Sale test frame', 'price_cents': 129900, 'concept': False, **overrides}
    response = client.post(f'{V1}/admin/products', json=body)
    assert response.status_code == 201, response.text
    return response.json()


def test_frames_on_sale_are_public_and_managed_in_the_console(client):
    anon = TestClient(main.app)                                              # nobody signed in
    listed = anon.get(f'{V1}/store/products').json()
    assert listed['currency'] == 'CNY' and [p['id'] for p in listed['items']] == ['fr_156', 'fr_156_wall4']
    assert listed['items'][0]['price_cents'] == 129900 and listed['items'][1]['panels'] == 4
    assert all(p['concept'] for p in listed['items'])                         # starter line-up is a concept, not stock
    assert all('ArtFrame' not in p['name_zh'] and 'ArtFrame' not in p['name_en'] for p in listed['items'])
    assert all(p['stock'] == 'concept' for p in listed['items'])              # and the public API never says "in stock"

    created = client.post(f'{V1}/admin/products', json=PRODUCT)
    assert created.status_code == 201, created.text
    product = created.json()
    assert product['orders'] == 0 and product['finish'] == 'oak'
    assert product['id'] in [p['id'] for p in anon.get(f'{V1}/store/products').json()['items']]

    hidden = client.put(f"{V1}/admin/products/{product['id']}", json={**PRODUCT, 'active': False, 'price_cents': 45000}).json()
    assert hidden['active'] is False and hidden['price_cents'] == 45000
    assert product['id'] not in [p['id'] for p in anon.get(f'{V1}/store/products').json()['items']]
    assert anon.get(f"{V1}/store/products/{product['id']}").status_code == 404
    assert any(p['id'] == product['id'] for p in client.get(f'{V1}/admin/products').json())

    assert client.post(f'{V1}/admin/products', json={**PRODUCT, 'aspect': '5:4'}).status_code == 422
    assert client.post(f'{V1}/admin/products', json={**PRODUCT, 'name_zh': '  '}).json()['detail'] == 'name_required'
    assert client.delete(f"{V1}/admin/products/{product['id']}").json() == {'status': 'deleted'}
    assert anon.get(f'{V1}/admin/products').status_code == 401


def test_buyer_orders_at_the_listed_price_and_follows_it(client, other):
    sale = sale_product(client)
    order_request = {**ORDER, 'product_id': sale['id']}
    assert TestClient(main.app).post(f'{V1}/store/orders', json=ORDER, headers=CSRF).status_code == 401
    assert other.post(f'{V1}/store/orders', json={**order_request, 'quantity': 0}).status_code == 422
    assert other.post(f'{V1}/store/orders', json={**order_request, 'phone': 'call me'}).json()['detail'] == 'invalid_phone'

    placed = other.post(f'{V1}/store/orders', json={**order_request, 'unit_price_cents': 1})
    assert placed.status_code == 201, placed.text
    order = placed.json()
    assert order['status'] == 'new' and order['number'].startswith('AF')
    assert (order['unit_price_cents'], order['quantity'], order['total_cents']) == (129900, 2, 259800)
    assert [o['id'] for o in other.get(f'{V1}/store/orders').json()] == [order['id']]
    assert client.get(f'{V1}/store/orders').json() == []                      # only your own orders
    assert client.post(f"{V1}/store/orders/{order['id']}/cancel").status_code == 404

    # A later price change does not touch the placed order.
    product = next(p for p in client.get(f'{V1}/admin/products').json() if p['id'] == sale['id'])
    keys = ('name_zh', 'name_en', 'summary_zh', 'summary_en', 'specs_zh', 'specs_en', 'aspect', 'orientation', 'panels', 'finish', 'stock', 'active', 'sort')
    client.put(f"{V1}/admin/products/{sale['id']}", json={**{k: product[k] for k in keys}, 'price_cents': 99900, 'concept': False})
    assert other.get(f'{V1}/store/orders').json()[0]['total_cents'] == 259800

    # Back office: work through it.
    queue = client.get(f'{V1}/admin/orders').json()
    assert queue['counts']['new'] == 1 and queue['items'][0]['buyer_email'] == 'other@example.com'
    assert client.get(f'{V1}/admin/overview').json()['new_orders'] == 1
    assert client.get(f'{V1}/admin/orders', params={'q': order['number'].lower()}).json()['items'][0]['id'] == order['id']
    assert client.get(f'{V1}/admin/orders', params={'q': 'nobody'}).json()['items'] == []

    path = f"{V1}/admin/orders/{order['id']}"
    assert client.patch(path, json={'status': 'delivered'}).json()['detail'] == 'invalid_transition'
    assert client.patch(path, json={'status': 'confirmed', 'admin_note': 'Paid by transfer'}).json()['status'] == 'confirmed'
    assert other.post(f"{V1}/store/orders/{order['id']}/cancel").json()['detail'] == 'order_locked'
    assert client.patch(path, json={'status': 'shipped'}).json()['detail'] == 'tracking_required'
    shipped = client.patch(path, json={'status': 'shipped', 'tracking': 'SF 1234567890'}).json()
    assert shipped['status'] == 'shipped' and shipped['shipped_at'] and shipped['admin_note'] == 'Paid by transfer'
    assert client.patch(path, json={'status': 'cancelled'}).json()['detail'] == 'invalid_transition'
    assert client.patch(path, json={'status': 'delivered'}).json()['status'] == 'delivered'

    mine = other.get(f'{V1}/store/orders').json()[0]
    assert mine['tracking'] == 'SF 1234567890' and mine['status'] == 'delivered' and 'admin_note' not in mine
    assert client.get(f'{V1}/admin/orders').json()['items'] == []             # nothing left open
    assert client.get(f'{V1}/admin/orders', params={'status': 'delivered'}).json()['confirmed_cents'] == 259800
    csv = client.get(f'{V1}/admin/orders.csv').text
    assert order['number'] in csv and 'SF 1234567890' in csv
    assert other.get(f'{V1}/admin/orders').status_code == 403
    actions = [e['action'] for e in client.get(f'{V1}/admin/audit', params={'scope': 'all'}).json()]
    assert 'store.order_placed' in actions and 'store.order_updated' in actions


def test_order_guards(client, other):
    sale = sale_product(client)
    order_request = {**ORDER, 'product_id': sale['id']}
    first = other.post(f'{V1}/store/orders', json=order_request).json()
    assert other.post(f"{V1}/store/orders/{first['id']}/cancel").json()['status'] == 'cancelled'
    for _ in range(3):
        assert other.post(f'{V1}/store/orders', json=order_request).status_code == 201
    assert other.post(f'{V1}/store/orders', json=order_request).json()['detail'] == 'too_many_open_orders'

    product = client.post(f'{V1}/admin/products', json={**PRODUCT, 'stock': 'sold_out', 'concept': False}).json()
    assert client.post(f'{V1}/store/orders', json={**ORDER, 'product_id': product['id']}).json()['detail'] == 'product_sold_out'
    assert client.post(f'{V1}/store/orders', json={**ORDER, 'product_id': 'nope'}).json()['detail'] == 'product_not_found'
    assert client.delete(f"{V1}/admin/products/{sale['id']}").json()['detail'] == 'product_has_orders'
    cancelled = client.patch(f"{V1}/admin/orders/{other.get(f'{V1}/store/orders').json()[0]['id']}", json={'status': 'cancelled'}).json()
    assert cancelled['cancelled_by'] == 'admin'


def test_concept_prototypes_take_trial_registrations_not_orders(client):
    """The public catalogue is a prototype line-up: register to try, but never place an order or pay."""
    anon = TestClient(main.app)
    assert anon.post(f'{V1}/store/orders', json=ORDER, headers=CSRF).status_code == 401
    assert client.post(f'{V1}/store/orders', json=ORDER).json()['detail'] == 'concept_only'

    trial = {'product_id': 'fr_156', 'name': 'Wang Fang', 'email': 'wang@example.com', 'phone': '+86 138-0000-1234',
             'city': 'Shanghai', 'note': 'Living room, worried about glare'}
    first = client.post(f'{V1}/store/trials', json=trial)
    assert first.status_code == 201, first.text
    saved = first.json()
    assert saved['product_id'] == 'fr_156' and saved['email'] == 'wang@example.com' and saved['name'] == 'Wang Fang'
    # The same email asks again: one lead, with the latest details, not a duplicate.
    again = client.post(f'{V1}/store/trials', json={**trial, 'city': 'Hangzhou'}).json()
    assert again['id'] == saved['id'] and again['city'] == 'Hangzhou'
    assert client.post(f'{V1}/store/trials', json={**trial, 'email': 'not an email'}).json()['detail'] == 'invalid_email'
    assert client.post(f'{V1}/store/trials', json={**trial, 'name': ' '}).json()['detail'] == 'contact_required'
    assert client.post(f'{V1}/store/trials', json={**trial, 'product_id': 'nope'}).json()['detail'] == 'product_not_found'
    sale = sale_product(client)
    assert client.post(f'{V1}/store/trials', json={**trial, 'product_id': sale['id']}).json()['detail'] == 'trial_not_open'
    listed = client.get(f'{V1}/admin/trials').json()
    assert listed['total'] == 1 and listed['items'][0]['email'] == 'wang@example.com'
    assert client.get(f'{V1}/admin/trials', params={'q': 'hangzhou'}).json()['total'] == 1
    csv = client.get(f'{V1}/admin/trials.csv').text
    assert 'wang@example.com' in csv and 'Hangzhou' in csv
    assert anon.get(f'{V1}/admin/trials').status_code == 401
    assert 'store.trials_exported' in [e['action'] for e in client.get(f'{V1}/admin/audit', params={'scope': 'all'}).json()]


def test_back_office_apis_only_answer_the_console_origin(client, monkeypatch):
    painter = artist_client()
    store, console = {'Origin': 'https://www.example.com'}, {'Origin': 'https://console.example.com'}
    # Not configured: any allowed origin works (single-site installs, tests, scripts).
    assert client.get(f'{V1}/admin/overview', headers=store).status_code == 200
    monkeypatch.setenv('ARTFRAME_CONSOLE_ORIGINS', 'https://console.example.com')
    config.reload()
    assert client.get(f'{V1}/admin/overview', headers=store).json()['detail'] == 'console_only'
    assert client.get(f'{V1}/admin/orders', headers=store).status_code == 403
    assert painter.get(f'{V1}/artist/works', headers=store).status_code == 403
    assert client.get(f'{V1}/ops/overview', headers=store).status_code == 403
    assert client.get(f'{V1}/admin/overview', headers=console).status_code == 200
    assert painter.get(f'{V1}/artist/works', headers=console).status_code == 200
    assert client.get(f'{V1}/admin/overview').status_code == 200              # no Origin: not a browser call
    # The buyer website keeps working from its own origin.
    assert client.get(f'{V1}/store/products', headers=store).status_code == 200
    assert client.get(f'{V1}/devices', headers=store).status_code == 200
    assert client.get(f'{V1}/auth/me', headers=store).status_code == 200


def test_brand_migration_shortens_miowl_and_confirms_the_4_3_panel(client):
    """m019: the working brand "Miowl ArtFrame" and the unverified pixel count are replaced by the facts."""
    created = client.post(f'{V1}/admin/products', json={**PRODUCT, 'name_zh': 'Miowl ArtFrame Classic', 'name_en': 'Miowl ArtFrame Classic',
        'specs_zh': '屏幕：8英寸 IPS 哑光防眩光\n分辨率：待确认（4:3 画幅）',
        'specs_en': 'Screen: 8″ IPS, matte anti-glare\nResolution: to be confirmed (4:3)',
        'aspect': '4:3', 'concept': True})
    assert created.status_code == 201, created.text
    with main.db() as conn:
        migrations.m019_miowl_brand(conn)
    saved = client.get(f'{V1}/store/products/{created.json()["id"]}').json()
    assert saved['name_zh'] == 'Miowl Classic' and saved['name_en'] == 'Miowl Classic'
    assert '画幅：4:3（原厂确认）' in saved['specs_zh'] and '分辨率' not in saved['specs_zh']
    assert 'Aspect ratio: 4:3 (confirmed)' in saved['specs_en'] and 'Resolution' not in saved['specs_en']
