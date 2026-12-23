"""Categories an administrator edits, how AI was used in a work (declared, labelled, and limited by policy), gentle motion
on frames, the artist's AI lab, and the social platforms of Posts & ads."""
import base64
import io
import json
import time
from uuid import uuid4

from apps.api.app import main, studio_ai
from test_collecting import library
from test_membership import published_work
from test_portals import V1, artist_client, photo, upload_work


def keys(client):
    return [c['key'] for c in client.get(f'{V1}/categories').json()['items']]


# ---------------------------------------------------------------- categories

def test_categories_start_with_the_built_in_ones_and_are_public(client):
    from fastapi.testclient import TestClient
    from apps.api.app import main
    assert keys(TestClient(main.app)) == main.CATEGORIES


def test_an_administrator_adds_renames_reorders_and_hides_categories(client):
    made = client.post(f'{V1}/admin/categories', json={'name_zh': '雕塑', 'name_en': 'Sculpture'})
    assert made.status_code == 201 and keys(client)[-1] == 'sculpture'
    assert client.post(f'{V1}/admin/categories', json={'name_zh': '雕塑二', 'name_en': 'Sculpture', 'key': 'sculpture'}).json()['detail'] == 'category_exists'
    painter = artist_client()
    params = {'title_zh': '石', 'title_en': 'Stone', 'category': 'sculpture', 'rights_confirmed': 'true'}
    work = painter.post(f'{V1}/artist/works/upload', params=params, content=photo(), headers={'Content-Type': 'image/png'})
    assert work.status_code == 201 and work.json()['category'] == 'sculpture'
    assert painter.post(f'{V1}/artist/works/upload', params={**params, 'category': 'nonsense'}, content=photo(),
                        headers={'Content-Type': 'image/png'}).json()['detail'] == 'invalid_category'

    renamed = client.put(f'{V1}/admin/categories/sculpture', json={'name_zh': '雕塑与装置', 'name_en': 'Sculpture & installation', 'active': False})
    row = next(c for c in renamed.json()['items'] if c['key'] == 'sculpture')
    assert row['name_en'] == 'Sculpture & installation' and row['active'] is False and row['works'] == 1
    assert painter.get(f'{V1}/artist/works').json()[0]['category'] == 'sculpture'     # a hidden category keeps its works

    order = ['sculpture'] + [k for k in keys(client) if k != 'sculpture']
    assert client.put(f'{V1}/admin/categories/order', json={'keys': order}).status_code == 200 and keys(client) == order
    assert client.put(f'{V1}/admin/categories/order', json={'keys': order[:-1]}).status_code == 409
    assert painter.get(f'{V1}/admin/categories').status_code in (401, 403)


def test_deleting_a_category_moves_its_works(client):
    client.post(f'{V1}/admin/categories', json={'name_zh': '版画', 'name_en': 'Prints'})
    work, painter = published_work(client)
    assert client.post(f'{V1}/admin/catalog/batch', json={'ids': [work], 'action': 'set_category', 'category': 'prints'}).status_code == 200
    assert client.delete(f'{V1}/admin/categories/prints').json()['detail'] == 'category_in_use'
    assert client.delete(f'{V1}/admin/categories/prints', params={'move_to': 'nope'}).status_code == 409
    assert client.delete(f'{V1}/admin/categories/prints', params={'move_to': 'photography'}).status_code == 200
    assert 'prints' not in keys(client) and painter.get(f'{V1}/artist/works').json()[0]['category'] == 'photography'
    assert client.delete(f'{V1}/admin/categories/nope').status_code == 404


# ---------------------------------------------------------------- AI disclosure and policy

def ai_work(painter, use, note=''):
    params = {'title_zh': '梦', 'title_en': 'Dream', 'category': 'illustration', 'rights_confirmed': 'true', 'ai_use': use, 'ai_note': note}
    r = painter.post(f'{V1}/artist/works/upload', params=params, content=photo(), headers={'Content-Type': 'image/png'})
    assert r.status_code == 201, r.text
    return r.json()


def test_the_ai_label_follows_a_work_to_members(client, other):
    painter = artist_client()
    work = ai_work(painter, 'assisted', 'Upscaled with AI')
    assert work['ai_use'] == 'assisted' and work['ai_note'] == 'Upscaled with AI'
    assert upload_work(painter, 'Plain')['ai_use'] == 'none'
    assert painter.post(f"{V1}/artist/works/{work['id']}/submit").status_code == 200
    assert client.post(f"{V1}/admin/reviews/{work['id']}/decision", json={'decision': 'approve'}).status_code == 200
    seen = library(other)[work['id']]
    assert seen['ai_use'] == 'assisted' and seen['ai_note'] == 'Upscaled with AI'
    assert painter.get(f"{V1}/artist/works/{work['id']}/certificate").json()['ai_use'] == 'assisted'


def test_generated_works_follow_the_platform_policy(client):
    painter = artist_client()
    work = ai_work(painter, 'generated')
    edition = {'size': 5, 'price_cents': 50000}
    # Default: published with the label, but not sold as limited editions.
    assert painter.put(f"{V1}/artist/works/{work['id']}/edition", json=edition).json()['detail'] == 'ai_generated_no_edition'
    assert client.put(f'{V1}/admin/settings', json={'ai_generated_policy': 'refused'}).status_code == 200
    assert painter.post(f"{V1}/artist/works/{work['id']}/submit").json()['detail'] == 'ai_generated_refused'
    assert client.put(f'{V1}/admin/settings', json={'ai_generated_policy': 'allowed'}).json()['ai_generated_policy']['value'] == 'allowed'
    assert painter.put(f"{V1}/artist/works/{work['id']}/edition", json=edition).status_code == 200
    assert painter.post(f"{V1}/artist/works/{work['id']}/submit").status_code == 200
    # Declaring it honestly later: an assisted work may always be offered.
    plain = ai_work(painter, 'assisted')
    client.put(f'{V1}/admin/settings', json={'ai_generated_policy': 'no_editions'})
    assert painter.put(f"{V1}/artist/works/{plain['id']}/edition", json=edition).status_code == 200


# ---------------------------------------------------------------- living pictures

def test_gentle_motion_needs_the_artists_permission(client, other):
    work, painter = published_work(client)
    assert library(other)[work]['allow_motion'] is False                 # an artist's work stays still until the artist allows it
    rights = {'copyright_owner': '', 'copyright_year': None, 'copyright_reg': '', 'allow_derivatives': False, 'allow_showcase': False,
              'allow_crop': False, 'allow_motion': True}
    assert painter.put(f'{V1}/artist/works/{work}/rights', json=rights).json()['allow_motion'] is True
    assert library(other)[work]['allow_motion'] is True
    del rights['allow_motion']                                           # older clients that do not send it change nothing
    assert painter.put(f'{V1}/artist/works/{work}/rights', json=rights).json()['allow_motion'] is True


# ---------------------------------------------------------------- the artist's AI lab

def test_an_artist_makes_a_study_from_their_own_work_and_keeps_it_as_a_labelled_draft(client, monkeypatch):
    painter = artist_client()
    work = upload_work(painter)
    start = painter.get(f'{V1}/artist/lab').json()
    assert (start['configured'], start['model'], start['jobs']) == (False, studio_ai.model_name(), [])
    payload = {'request_key': str(uuid4()), 'mode': 'style', 'style': 'ink', 'work_id': work['id'], 'layout': 'square', 'consent': True}
    assert painter.post(f'{V1}/artist/lab/jobs', json={**payload, 'consent': False}).json()['detail'] == 'aiConsentRequired'
    assert painter.post(f'{V1}/artist/lab/jobs', json=payload).json()['detail'] == 'aiNotConfigured'

    monkeypatch.setenv('ARTFRAME_OPENAI_API_KEY', 'local-test-key')
    calls = []

    def image_api(request, timeout):
        calls.append(request)
        return io.BytesIO(json.dumps({'data': [{'b64_json': base64.b64encode(photo()).decode()}]}).encode())

    monkeypatch.setattr(studio_ai, 'urlopen', image_api)
    stranger = artist_client('other-painter@example.com', 'Other Painter')
    assert stranger.post(f'{V1}/artist/lab/jobs', json={**payload, 'request_key': str(uuid4())}).status_code == 404    # not their work
    job = painter.post(f'{V1}/artist/lab/jobs', json=payload)
    assert job.status_code == 202, job.text
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        result = painter.get(f'{V1}/artist/lab').json()['jobs'][0]
        if result['status'] == 'succeeded':
            break
        time.sleep(0.05)
    assert result['status'] == 'succeeded' and len(calls) == 1 and calls[0].full_url.endswith('/images/edits')
    with main.db() as conn:
        usage = conn.execute('SELECT status FROM ai_usage WHERE job_id=?', (job.json()['id'],)).fetchone()
    assert usage['status'] == 'consumed'
    assert painter.get(result['result_url']).headers['content-type'] == 'image/jpeg'
    assert stranger.get(result['result_url']).status_code == 404 and client.get(f'{V1}/studio/ai/jobs').json()['jobs'] == []

    kept = painter.post(f"{V1}/artist/lab/jobs/{job.json()['id']}/adopt", json={'title_zh': '墨', 'title_en': 'Ink study', 'category': 'guofeng'})
    assert kept.status_code == 201, kept.text
    draft = kept.json()
    assert draft['catalog_status'] == 'draft' and draft['ai_use'] == 'assisted' and 'AI style study' in draft['ai_note']
    assert painter.post(f"{V1}/artist/lab/jobs/{job.json()['id']}/adopt", json={'title_zh': '墨', 'title_en': 'Again', 'category': 'guofeng'}).status_code == 409
    assert painter.delete(f"{V1}/artist/lab/jobs/{job.json()['id']}").status_code == 204
    assert painter.get(f'{V1}/artist/lab').json()['jobs'] == [] and painter.get(draft['image_url']).status_code == 200


# ---------------------------------------------------------------- posts and ads

def test_posts_and_ads_cover_the_international_platforms(client):
    for platform in ('x', 'facebook', 'instagram', 'youtube', 'tiktok', 'pinterest', 'threads', 'linkedin', 'reddit', 'email'):
        made = client.post(f'{V1}/admin/campaigns', json={'name': f'Launch on {platform}', 'kind': 'post', 'platform': platform})
        assert made.status_code == 201 and made.json()['platform'] == platform, made.text
    assert client.post(f'{V1}/admin/campaigns', json={'name': 'Nowhere', 'kind': 'post', 'platform': 'myspace'}).status_code == 422
