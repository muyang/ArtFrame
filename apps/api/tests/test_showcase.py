"""Public homepage galaxy: only featured, published platform/demo images; previews, never originals."""
import io

from fastapi.testclient import TestClient
from PIL import Image

from apps.api.app import main
from test_art_management import batch, platform_upload
from test_portals import V1, artist_client, upload_work


def big_photo():
    out = io.BytesIO()
    Image.new('RGB', (1600, 1000), '#aa5533').save(out, 'PNG')
    return out.getvalue()


def anonymous():
    return TestClient(main.app)


def ids(client):
    return [w['id'] for w in client.get(f'{V1}/showcase').json()['items']]


def test_samples_are_public_and_featured_by_default(client):
    guest = anonymous()
    items = guest.get(f'{V1}/showcase').json()['items']
    assert {w['id'] for w in items} == {f'art_0{i}' for i in range(1, 8)}
    sample = items[0]
    assert set(sample) == {'id', 'title_zh', 'title_en', 'creator', 'category', 'color', 'width', 'height', 'image'}
    assert sample['image'].startswith('/media/') and guest.get(sample['image']).status_code == 200
    # Hiding a sample takes it off the homepage.
    batch(client, ['art_01'], 'unpublish')
    assert 'art_01' not in ids(guest)


def test_platform_work_needs_featuring_and_is_served_as_preview(client):
    guest = anonymous()
    params = {'title_zh': '港口', 'title_en': 'Harbour', 'category': 'photography', 'creator': 'ArtFrame Studio',
              'rights_confirmed': 'true', 'publish': 'true'}
    r = client.post(f'{V1}/admin/catalog/upload', params=params, content=big_photo(), headers={'Content-Type': 'image/png'})
    work = r.json()
    draft = platform_upload(client, 'Draft')
    assert work['featured'] is False and work['id'] not in ids(guest)
    result = batch(client, [work['id'], draft['id'], 'art_02'], 'feature')
    assert result['updated'] == [work['id']]
    assert {s['id']: s['reason'] for s in result['skipped']} == {draft['id']: 'not_published', 'art_02': 'already_featured'}
    item = next(w for w in guest.get(f'{V1}/showcase').json()['items'] if w['id'] == work['id'])
    assert item['image'] == f"/api/v1/showcase/media/{work['id']}.jpg?v={work['version']}"
    preview = guest.get(item['image'])
    assert preview.status_code == 200 and preview.headers['content-type'] == 'image/jpeg'
    assert 'public' in preview.headers['cache-control']
    assert max(Image.open(io.BytesIO(preview.content)).size) == 720
    # The original stays private, and drafts have no preview.
    assert guest.get(work['image_url']).status_code in (401, 404)
    assert guest.get(f"{V1}/showcase/media/{draft['id']}.jpg").status_code == 404
    assert client.get(f'{V1}/admin/catalog', params={'state': 'featured', 'source': 'platform'}).json()['total'] == 1
    # Unfeature, or unpublish, takes it off and the preview is gone.
    assert batch(client, [work['id']], 'unfeature')['updated'] == [work['id']]
    assert work['id'] not in ids(guest) and guest.get(item['image']).status_code == 404
    batch(client, [work['id']], 'feature')
    batch(client, [work['id']], 'unpublish')
    assert work['id'] not in ids(guest)
    batch(client, [work['id']], 'publish')
    assert work['id'] not in ids(guest), 'publishing again does not silently re-feature'


def test_artist_works_are_never_featured(client):
    artist = artist_client()
    work = upload_work(artist)
    assert artist.post(f"{V1}/artist/works/{work['id']}/submit").status_code == 200
    assert client.post(f"{V1}/admin/reviews/{work['id']}/decision", json={'decision': 'approve'}).status_code == 200
    result = batch(client, [work['id']], 'feature')
    assert result['skipped'] == [{'id': work['id'], 'reason': 'artist_consent_required'}]
    assert work['id'] not in ids(anonymous())


def test_only_admins_feature(other):
    r = other.post(f'{V1}/admin/catalog/batch', json={'ids': ['art_01'], 'action': 'unfeature'})
    assert r.status_code == 403
