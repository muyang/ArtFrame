"""Signing with the platform: an artist signs the current agreement before sending works to review."""
from fastapi.testclient import TestClient

from apps.api.app import main
from conftest import CSRF
from test_portals import V1, artist_client, sign_agreement, upload_work

V2 = {'title_zh': '艺术家合作协议（第二版）', 'title_en': 'Artist Agreement, second edition',
      'body_zh': '第二版正文：收益按月结算，其余条款同前。' * 2, 'body_en': 'Second edition: earnings are settled monthly; everything else as before.'}


def test_works_cannot_be_submitted_before_signing(client):
    painter = artist_client(signed=False)
    state = painter.get(f'{V1}/artist/agreement').json()
    assert state['up_to_date'] is False and state['signature'] is None and state['current_version'] == 2
    assert '非独占' in state['agreement']['body_zh'] and 'non-exclusive' in state['agreement']['body_en']
    assert painter.get(f'{V1}/auth/me').json()['artist']['agreement'] == {'current_version': 2, 'signed_version': None, 'signed_at': None, 'up_to_date': False}

    work = upload_work(painter)                                     # drafts can be prepared first
    refused = painter.post(f"{V1}/artist/works/{work['id']}/submit")
    assert refused.status_code == 403 and refused.json()['detail'] == 'agreement_required'

    sign = {'version': 2, 'legal_name': '  Lin   Wei ', 'party_type': 'individual', 'accept': True}
    assert painter.post(f'{V1}/artist/agreement/sign', json={**sign, 'accept': False}).json()['detail'] == 'acceptance_required'
    assert painter.post(f'{V1}/artist/agreement/sign', json={**sign, 'version': 1}).json()['detail'] == 'agreement_outdated'
    assert painter.post(f'{V1}/artist/agreement/sign', json={**sign, 'legal_name': 'L'}).status_code == 422
    signed = painter.post(f'{V1}/artist/agreement/sign', json=sign)
    assert signed.status_code == 201 and signed.json()['up_to_date'] is True
    assert signed.json()['signature']['legal_name'] == 'Lin Wei' and signed.json()['signature']['version'] == 2
    assert painter.post(f'{V1}/artist/agreement/sign', json=sign).json()['detail'] == 'already_signed'
    assert painter.post(f"{V1}/artist/works/{work['id']}/submit").status_code == 200
    with main.db() as conn:
        row = conn.execute('SELECT ip, user_agent, party_type FROM artist_signatures').fetchone()
        assert row['party_type'] == 'individual' and row['user_agent']
        assert conn.execute("SELECT COUNT(*) FROM audit_log WHERE action='artist.agreement_signed'").fetchone()[0] == 1


def test_a_new_version_is_accepted_before_the_next_submission(client):
    painter = artist_client()
    first = upload_work(painter, 'First')
    assert painter.post(f"{V1}/artist/works/{first['id']}/submit").status_code == 200
    assert client.post(f"{V1}/admin/reviews/{first['id']}/decision", json={'decision': 'approve'}).status_code == 200

    before = client.get(f'{V1}/admin/agreement').json()
    assert before['agreement']['version'] == 2 and before['artists'] == 1 and before['signed_current'] == 1
    same = {k: before['agreement'][k] for k in ('title_zh', 'title_en', 'body_zh', 'body_en')}
    assert client.post(f'{V1}/admin/agreement', json=same).json()['detail'] == 'nothing_to_publish'
    assert client.post(f'{V1}/admin/agreement', json={**V2, 'body_en': 'short'}).status_code == 422
    published = client.post(f'{V1}/admin/agreement', json=V2)
    assert published.status_code == 201 and published.json()['version'] == 3

    after = client.get(f'{V1}/admin/agreement').json()
    assert [(v['version'], v['signatures']) for v in after['versions']] == [(3, 0), (2, 1), (1, 0)] and after['signed_current'] == 0
    assert after['versions'][0]['published_by_email'] == 'owner@example.com'
    assert client.get(f'{V1}/admin/agreement/versions/1').json()['title_en'] == 'ArtFrame Artist Agreement'     # the text signers agreed to is kept
    assert client.get(f'{V1}/admin/agreement/versions/9').status_code == 404
    assert client.get(f'{V1}/admin/overview').json()['unsigned_artists'] == 1
    listed = client.get(f'{V1}/admin/artists').json()
    assert listed['agreement_version'] == 3 and listed['items'][0]['signature']['version'] == 2

    state = painter.get(f'{V1}/artist/agreement').json()
    assert state['up_to_date'] is False and state['signed_version'] == 2 and state['agreement']['version'] == 3
    second = upload_work(painter, 'Second')
    assert painter.post(f"{V1}/artist/works/{second['id']}/submit").json()['detail'] == 'agreement_required'
    # The published work stays in the catalogue under the version its artist signed.
    assert first['id'] in [a['id'] for a in client.get(f'{V1}/artworks').json()]
    sign_agreement(painter)
    assert painter.post(f"{V1}/artist/works/{second['id']}/submit").status_code == 200
    assert client.get(f'{V1}/admin/artists').json()['items'][0]['signature']['version'] == 3


def test_who_may_read_sign_and_publish(client, other):
    painter = artist_client(signed=False)
    assert other.get(f'{V1}/artist/agreement').json()['detail'] == 'artist_profile_required'       # a member is not an artist
    assert other.post(f'{V1}/artist/agreement/sign', json={'version': 1, 'legal_name': 'Other', 'accept': True}).status_code == 403
    assert painter.post(f'{V1}/admin/agreement', json=V2).status_code == 403 and other.get(f'{V1}/admin/agreement').status_code == 403
    anon = TestClient(main.app)
    anon.headers.update(CSRF)
    assert anon.get(f'{V1}/artist/agreement').status_code == 401
    # A suspended artist can read what they signed but cannot sign.
    artist_id = client.get(f'{V1}/admin/artists').json()['items'][0]['user_id']
    assert client.post(f'{V1}/admin/artists/{artist_id}/suspend', json={'note': 'Under review'}).status_code == 200
    assert painter.get(f'{V1}/artist/agreement').status_code == 200
    assert painter.post(f'{V1}/artist/agreement/sign', json={'version': 1, 'legal_name': 'Lin Wei', 'accept': True}).json()['detail'] == 'artist_suspended'


def test_a_member_who_becomes_an_artist_signs_too(client, other):
    assert other.post(f'{V1}/artist/profile', json={'display_name': 'Other Studio'}).status_code == 201
    me = other.get(f'{V1}/auth/me').json()
    assert me['entities'] == ['member', 'artist'] and me['artist']['agreement']['up_to_date'] is False
    work = upload_work(other)
    assert other.post(f"{V1}/artist/works/{work['id']}/submit").json()['detail'] == 'agreement_required'
    sign_agreement(other, 'Other Studio Ltd')
    assert other.post(f"{V1}/artist/works/{work['id']}/submit").status_code == 200


def test_the_v3_draft_is_unpublished_and_can_be_edited_then_published(client):
    painter = artist_client(signed=False)
    before = client.get(f'{V1}/admin/agreement').json()
    assert before['agreement']['version'] == 2 and before['draft']['next_version'] == 3
    assert '40%' in before['draft']['body_zh'] and '40%' in before['draft']['body_en']
    assert painter.get(f'{V1}/artist/agreement').json()['agreement']['version'] == 2
    draft = before['draft']
    edited = {'title_zh': draft['title_zh'], 'title_en': draft['title_en'],
              'body_zh': draft['body_zh'] + '\n\n测试修订标记', 'body_en': draft['body_en'] + '\n\nTest revision marker'}
    saved = client.put(f'{V1}/admin/agreement/draft', json=edited)
    assert saved.status_code == 200 and saved.json()['body_zh'].endswith('测试修订标记')
    after_save = client.get(f'{V1}/admin/agreement').json()
    assert after_save['agreement']['version'] == 2 and after_save['draft']['updated_by_email'] == 'owner@example.com'
    assert painter.get(f'{V1}/artist/agreement').json()['agreement']['version'] == 2
    published = client.post(f'{V1}/admin/agreement/draft/publish')
    assert published.status_code == 201 and published.json()['version'] == 3
    after = client.get(f'{V1}/admin/agreement').json()
    assert after['agreement']['version'] == 3 and after['draft'] is None
    assert '测试修订标记' in client.get(f'{V1}/admin/agreement/versions/3').json()['body_zh']
    state = painter.get(f'{V1}/artist/agreement').json()
    assert state['agreement']['version'] == 3 and state['up_to_date'] is False
