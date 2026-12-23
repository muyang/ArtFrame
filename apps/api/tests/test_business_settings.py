"""Admin-configurable operator identity and public pricing used by the website and billing."""
from test_portals import V1


def test_operator_profile_is_saved_in_admin_and_exposed_publicly(client):
    initial = client.get(f'{V1}/auth/status').json()
    assert initial['legal']['legal_name'] == '' and initial['legal']['contact_email'] == ''
    assert initial['pricing']['space']['cn'] == {'currency': 'CNY', 'setup_fee_cents': 169900, 'monthly_fee_cents': 69900}
    assert initial['pricing']['north_america'] == {'currency': 'USD', 'monthly_cents': 699, 'annual_cents': 6900,
                                                   'price_version': 'na-2026-12'}
    saved = client.put(f'{V1}/admin/settings', json={
        'legal_name': '  Miowl 测试运营主体  ', 'legal_name_en': 'Miowl Test Operator',
        'registered_address': '上海市测试路 1 号', 'registered_address_en': '1 Test Road, Shanghai',
        'contact_email': ' LEGAL@example.com ', 'complaint_email': 'complaints@example.com',
        'tax_id': 'TEST-TAX-1', 'invoice_note_zh': '测试开票说明', 'invoice_note_en': 'Test invoice note',
    })
    assert saved.status_code == 200, saved.text
    legal = saved.json()
    assert legal['legal_name']['value'] == 'Miowl 测试运营主体' and legal['contact_email']['value'] == 'legal@example.com'
    assert legal['tax_id']['value'] == 'TEST-TAX-1' and legal['invoice_note_en']['value'] == 'Test invoice note'
    public = client.get(f'{V1}/auth/status').json()['legal']
    assert public['legal_name'] == 'Miowl 测试运营主体' and public['complaint_email'] == 'complaints@example.com'
    assert client.put(f'{V1}/admin/settings', json={'contact_email': 'not-an-email'}).json()['detail'] == 'invalid_email'
