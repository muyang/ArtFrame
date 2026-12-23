"""B2B space inquiries: public intake and the admin follow-up pipeline."""
from test_portals import V1

INQUIRY = {
    'company': 'Pebble Coffee', 'contact_name': 'Li Wei', 'email': 'li@pebble.example', 'phone': '13800000000',
    'city': 'Shanghai', 'market': 'cn', 'venue_type': 'Café', 'screens': 2, 'message': 'Two screens in the window.',
    'consent': True,
}


def test_public_inquiry_and_admin_pipeline(client, other):
    created = client.post(f'{V1}/space-inquiries', json=INQUIRY)
    assert created.status_code == 201 and created.json() == {'received': True}
    data = client.get(f'{V1}/admin/space-inquiries').json()
    assert data['total'] == 1 and data['counts']['new'] == 1
    item = data['items'][0]
    assert item['company'] == 'Pebble Coffee' and item['market'] == 'cn' and item['screens'] == 2 and item['status'] == 'new'
    assert item['notes'] == '' and item['consent_at'] > 0
    assert client.get(f'{V1}/admin/overview').json()['space_inquiries_new'] == 1

    updated = client.patch(f"{V1}/admin/space-inquiries/{item['id']}", json={'status': 'qualified', 'notes': 'Visit booked'})
    assert updated.status_code == 200, updated.text
    assert updated.json()['status'] == 'qualified' and updated.json()['notes'] == 'Visit booked'
    assert client.get(f'{V1}/admin/space-inquiries').json()['counts']['qualified'] == 1
    assert client.get(f'{V1}/admin/space-inquiries?status=qualified').json()['total'] == 1
    assert client.get(f'{V1}/admin/space-inquiries?status=new').json()['total'] == 1  # total is always the whole pipeline
    csv = client.get(f'{V1}/admin/space-inquiries.csv').text
    assert 'Pebble Coffee' in csv and 'Visit booked' in csv
    assert other.get(f'{V1}/admin/space-inquiries').status_code == 403
    assert other.patch(f"{V1}/admin/space-inquiries/{item['id']}", json={'status': 'won'}).status_code == 403
    assert client.patch(f"{V1}/admin/space-inquiries/missing", json={'status': 'won'}).status_code == 404


def test_inquiry_validation(client):
    assert client.post(f'{V1}/space-inquiries', json={**INQUIRY, 'consent': False}).status_code == 422
    missing_city = client.post(f'{V1}/space-inquiries', json={**INQUIRY, 'city': ''})
    assert missing_city.status_code == 422 and missing_city.json()['detail'] == 'city_required'
    assert client.post(f'{V1}/space-inquiries', json={**INQUIRY, 'market': 'na', 'city': ''}).status_code == 201
    assert client.post(f'{V1}/space-inquiries', json={**INQUIRY, 'screens': 4}).status_code == 422
    assert client.post(f'{V1}/space-inquiries', json={**INQUIRY, 'email': 'not-an-email'}).status_code == 422
