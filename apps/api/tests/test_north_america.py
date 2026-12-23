"""North America membership price test: English waitlist with $6.99/month and $69/year, no payment."""
from fastapi.testclient import TestClient

from apps.api.app import main
from test_portals import V1

BODY = {'name': 'Avery Lee', 'email': 'avery@example.com', 'city': 'Los Angeles', 'country': 'US', 'plan': 'year',
        'note': 'Living room and studio', 'consent': True}


def test_na_waitlist_records_price_preference_without_an_order(client):
    anon = TestClient(main.app)
    response = anon.post(f'{V1}/north-america/interest', json=BODY)
    assert response.status_code == 201, response.text
    assert response.json() == {'received': True}
    listed = client.get(f'{V1}/admin/north-america/interests').json()
    assert listed['counts'] == {'total': 1, 'month': 0, 'year': 1}
    item = listed['items'][0]
    assert item['email'] == 'avery@example.com' and item['city'] == 'Los Angeles' and item['country'] == 'US'
    assert item['plan'] == 'year' and item['monthly_price_cents'] == 699 and item['annual_price_cents'] == 6900
    assert item['currency'] == 'USD' and item['price_version'] == 'na-2026-12' and item['consent_at'] > 0
    assert client.get(f'{V1}/admin/orders').json()['counts']['new'] == 0
    assert client.get(f'{V1}/admin/overview').json()['north_america_interests'] == 1
    summary = client.get(f'{V1}/admin/pilot/summary').json()['north_america']
    assert summary == {'total': 1, 'month': 0, 'year': 1}
    assert client.get(f'{V1}/admin/north-america/interests', params={'plan': 'month'}).json()['items'] == []
    csv = client.get(f'{V1}/admin/north-america/interests.csv').text
    assert 'avery@example.com' in csv and 'year' in csv and '6.99' in csv and '69.00' in csv and 'USD' in csv


def test_na_waitlist_is_an_upsert_and_validates_consent(client):
    anon = TestClient(main.app)
    assert anon.post(f'{V1}/north-america/interest', json={**BODY, 'consent': False}).json()['detail'] == 'consent_required'
    assert anon.post(f'{V1}/north-america/interest', json={**BODY, 'email': 'not-an-email'}).status_code == 422
    assert anon.post(f'{V1}/north-america/interest', json={**BODY, 'city': ' '}).status_code == 422
    assert anon.post(f'{V1}/north-america/interest', json={**BODY, 'plan': 'week'}).status_code == 422
    assert anon.post(f'{V1}/north-america/interest', json=BODY).status_code == 201
    changed = anon.post(f'{V1}/north-america/interest', json={**BODY, 'plan': 'month', 'city': 'San Diego'})
    assert changed.status_code == 201
    listed = client.get(f'{V1}/admin/north-america/interests').json()
    assert listed['counts'] == {'total': 1, 'month': 1, 'year': 0}
    assert listed['items'][0]['city'] == 'San Diego'
    other = TestClient(main.app)
    assert other.post(f'{V1}/north-america/interest', json={**BODY, 'email': 'other@example.com'}).status_code == 201
    assert client.get(f'{V1}/admin/north-america/interests').json()['counts']['total'] == 2


def test_na_prices_are_admin_configurable_and_existing_entries_keep_their_price(client):
    from test_portals import V1 as API
    anon = TestClient(main.app)
    assert anon.post(f'{API}/north-america/interest', json={**BODY, 'email': 'old@example.com'}).status_code == 201
    pricing = client.get(f'{API}/admin/north-america/pricing').json()
    assert pricing == {'currency': 'USD', 'monthly_cents': 699, 'annual_cents': 6900, 'price_version': 'na-2026-12'}
    saved = client.put(f'{API}/admin/north-america/pricing', json={'monthly_cents': 799, 'annual_cents': 7900,
                                                                    'price_version': 'na-2027-01'})
    assert saved.status_code == 200 and saved.json()['monthly_cents'] == 799
    assert anon.post(f'{API}/north-america/interest', json={**BODY, 'email': 'new@example.com'}).status_code == 201
    items = {row['email']: row for row in client.get(f'{API}/admin/north-america/interests').json()['items']}
    assert items['old@example.com']['monthly_price_cents'] == 699 and items['old@example.com']['price_version'] == 'na-2026-12'
    assert items['new@example.com']['monthly_price_cents'] == 799 and items['new@example.com']['price_version'] == 'na-2027-01'
    assert anon.get(f'{API}/auth/status').json()['pricing']['north_america']['annual_cents'] == 7900
    assert client.put(f'{API}/admin/north-america/pricing', json={'monthly_cents': 0, 'annual_cents': 7900,
                                                                   'price_version': 'na-2027-02'}).status_code == 422
