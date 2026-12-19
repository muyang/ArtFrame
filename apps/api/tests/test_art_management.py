"""Website-admin art management: platform uploads, one view of all shared works, batch actions."""
from fastapi.testclient import TestClient

from apps.api.app import main
from conftest import invite
from test_portals import V1, artist_client, frame, photo, upload_work


def platform_upload(admin, title='Harbour', publish=False, category='photography'):
    params = {'title_zh': '港口', 'title_en': title, 'category': category, 'creator': 'ArtFrame Studio',
              'rights_confirmed': 'true', 'publish': str(publish).lower()}
    r = admin.post(f'{V1}/admin/catalog/upload', params=params, content=photo('#336699'), headers={'Content-Type': 'image/png'})
    assert r.status_code == 201, r.text
    return r.json()


def library_ids(client):
    return {a['id'] for a in client.get(f'{V1}/artworks').json()}


def batch(admin, ids, action, **extra):
    r = admin.post(f'{V1}/admin/catalog/batch', json={'ids': ids, 'action': action, **extra})
    assert r.status_code == 200, r.text
    return r.json()


def test_platform_upload_draft_then_publish_reaches_every_workspace(client, other):
    draft = platform_upload(client, 'Harbour')
    published = platform_upload(client, 'Pier', publish=True)
    assert draft['source'] == 'platform' and not draft['published'] and draft['catalog_status'] == 'draft'
    assert published['published']
    assert published['id'] in library_ids(other) and draft['id'] not in library_ids(other)
    # Draft media: platform admins only.
    name = draft['image_url']
    assert client.get(name).status_code == 200
    assert other.get(name).status_code == 404
    # Published: members see a preview; the original file goes to frames and collectors only.
    assert other.get(published['image_url']).status_code == 404
    seen = next(a for a in other.get(f'{V1}/artworks').json() if a['id'] == published['id'])
    assert seen['image_url'].startswith('/previews/') and seen['original'] is False and other.get(seen['image_url']).status_code == 200
    # Non-admins cannot upload or manage.
    for path in ('/admin/catalog', ):
        assert other.get(V1 + path).status_code == 403
    assert other.post(f'{V1}/admin/catalog/batch', json={'ids': [draft['id']], 'action': 'publish'}, headers={'X-ArtFrame-CSRF': '1'}).status_code == 403
    result = batch(client, [draft['id'], published['id']], 'publish')
    assert result['updated'] == [draft['id']] and result['skipped'] == [{'id': published['id'], 'reason': 'already_published'}]
    assert draft['id'] in library_ids(other)


def test_upload_requires_rights_and_valid_metadata(client):
    params = {'title_zh': 'x', 'title_en': 'x', 'category': 'photography', 'creator': 'Studio', 'rights_confirmed': 'false'}
    r = client.post(f'{V1}/admin/catalog/upload', params=params, content=photo(), headers={'Content-Type': 'image/png'})
    assert r.status_code == 422 and r.json()['detail'] == 'rights_confirmation_required'
    params.update(rights_confirmed='true', category='nope')
    assert client.post(f'{V1}/admin/catalog/upload', params=params, content=photo(), headers={'Content-Type': 'image/png'}).json()['detail'] == 'invalid_category'


def test_catalog_lists_all_sources_with_filters_and_usage(client):
    platform_upload(client, 'Harbour')
    painter = artist_client()
    work = upload_work(painter, 'Dawn')
    painter.post(f"{V1}/artist/works/{work['id']}/submit")
    everything = client.get(f'{V1}/admin/catalog?limit=500').json()
    sources = {i['source'] for i in everything['items']}
    assert {'platform', 'artist', 'demo'} <= sources
    assert everything['by_source']['platform'] == 1 and everything['by_source']['artist'] == 1
    assert all(i['id'] != 'lic_' and 'sandbox' not in i.get('rights', '') for i in everything['items'])
    pending = client.get(f'{V1}/admin/catalog?state=pending').json()
    assert [i['id'] for i in pending['items']] == [work['id']] and pending['items'][0]['artist_name'] == 'Lin Painter'
    assert client.get(f'{V1}/admin/catalog?q=harbour').json()['total'] == 1
    assert client.get(f'{V1}/admin/catalog?source=demo&state=published').json()['total'] >= 7
    assert client.get(f'{V1}/admin/catalog?category=bad').status_code == 422
    # Usage counts: a frame showing a demo work.
    creds = frame(client, 'USE-01')
    with main.db() as conn:
        conn.execute("UPDATE devices SET current_artwork_id='art_01' WHERE id=?", (creds['device_id'],))
    art01 = next(i for i in client.get(f'{V1}/admin/catalog?q=art_01').json()['items'])
    assert art01['frames_showing'] == 1


def test_batch_unpublish_hides_demo_and_rejects_artist_with_note(client, other):
    painter = artist_client()
    work = upload_work(painter, 'Dawn')
    painter.post(f"{V1}/artist/works/{work['id']}/submit")
    batch(client, [work['id']], 'publish')  # approve from the batch view
    assert work['id'] in library_ids(other)
    r = client.post(f'{V1}/admin/catalog/batch', json={'ids': [work['id'], 'art_02'], 'action': 'unpublish'})
    assert r.status_code == 422 and r.json()['detail'] == 'review_note_required'
    result = batch(client, [work['id'], 'art_02', 'missing'], 'unpublish', note='Rights complaint')
    assert set(result['updated']) == {work['id'], 'art_02'} and result['skipped'] == [{'id': 'missing', 'reason': 'artwork_not_found'}]
    assert not {'art_02', work['id']} & library_ids(other)
    mine = {w['id']: w for w in painter.get(f'{V1}/artist/works').json()}
    assert mine[work['id']]['catalog_status'] == 'rejected' and mine[work['id']]['review_note'] == 'Rights complaint'
    # An admin can bring the built-in work back; an artist work needs the artist to resubmit.
    result = batch(client, ['art_02', work['id']], 'publish')
    assert result['updated'] == ['art_02'] and result['skipped'] == [{'id': work['id'], 'reason': 'artist_must_submit'}]
    assert 'art_02' in library_ids(other)
    audit = [e['action'] for e in client.get(f'{V1}/admin/audit').json()]
    assert 'catalog.batch_unpublish' in audit and 'catalog.batch_publish' in audit


def test_batch_category_and_delete_rules(client):
    keep = platform_upload(client, 'Keep', publish=True)
    used = platform_upload(client, 'Used')
    gone = platform_upload(client, 'Gone')
    result = batch(client, [keep['id'], 'art_03'], 'set_category', category='guofeng')
    assert len(result['updated']) == 2
    assert client.get(f"{V1}/admin/catalog?q=Keep").json()['items'][0]['category'] == 'guofeng'
    assert client.post(f'{V1}/admin/catalog/batch', json={'ids': [keep['id']], 'action': 'set_category', 'category': 'x'}).status_code == 422
    painter = artist_client()
    art = upload_work(painter)
    creds = frame(client, 'DEL-01')
    with main.db() as conn:
        conn.execute("INSERT INTO commands(id,device_id,payload,status,created_at,expires_at) VALUES('c1',?,?,'applied',0,0)",
                     (creds['device_id'], f'{{"x":"{used["id"]}"}}'))
    result = batch(client, [keep['id'], used['id'], gone['id'], 'art_01', art['id']], 'delete')
    assert result['updated'] == [gone['id']]
    assert {s['id']: s['reason'] for s in result['skipped']} == {keep['id']: 'withdraw_first', used['id']: 'artwork_in_use',
                                                                 'art_01': 'builtin_work', art['id']: 'artist_owned'}
    assert client.get(gone['image_url']).status_code == 404
    assert client.post(f'{V1}/admin/catalog/batch', json={'ids': [], 'action': 'delete'}).status_code == 422
    assert client.post(f'{V1}/admin/catalog/batch', json={'ids': ['a'] * 201, 'action': 'delete'}).status_code == 422


def test_edit_metadata_with_version_and_artist_creator_lock(client):
    work = platform_upload(client, 'Harbour')
    r = client.patch(f"{V1}/admin/catalog/{work['id']}", json={'version': work['version'], 'title_en': 'Old harbour', 'creator': 'Lin Studio'})
    assert r.status_code == 200 and r.json()['title_en'] == 'Old harbour' and r.json()['creator'] == 'Lin Studio'
    assert client.patch(f"{V1}/admin/catalog/{work['id']}", json={'version': work['version'], 'title_en': 'x'}).status_code == 409
    painter = artist_client()
    art = upload_work(painter)
    assert client.patch(f"{V1}/admin/catalog/{art['id']}", json={'version': art['version'], 'creator': 'Someone'}).json()['detail'] == 'artist_creator_locked'
    assert client.patch(f"{V1}/admin/catalog/{art['id']}", json={'version': art['version'], 'category': 'guofeng'}).status_code == 200


def test_editor_of_a_workspace_is_not_a_platform_admin(client):
    editor = invite(client, 'ed@example.com', 'admin')
    assert editor.get(f'{V1}/admin/catalog').status_code == 403
    anon = TestClient(main.app)
    assert anon.get(f'{V1}/admin/catalog').status_code == 401
