"""AI services set in Website admin (image and video models, keys), the artist lab's "image to live", the local player
as a development tool only, and members' uploads that stay private to their own frames."""
import io
import json
import time
from uuid import uuid4

from apps.api.app import config, main, video_ai
from test_portals import V1, artist_client, photo, upload_work


def start_studio(admin, artist, reference='TEST-AI-ACTIVATION'):
    user_id = artist.get(f'{V1}/auth/me').json()['user']['id']
    response = admin.post(f'{V1}/admin/ai-studio/{user_id}/activate', json={'payment_reference': reference})
    assert response.status_code == 201, response.text
from test_screen_walls import mp4_metadata


def test_an_administrator_sets_the_ai_services_and_keys_are_never_returned(client):
    start = client.get(f'{V1}/admin/ai-services').json()
    assert start['image']['configured'] is False and start['video']['configured'] is False
    assert start['image']['model'] == 'gpt-image-2.6-sunburst'                    # successor to the retired gpt-image-2
    assert start['video']['model'] == 'gen4_turbo' and start['video']['durations'] == [5, 10]
    saved = client.put(f'{V1}/admin/ai-services', json={'image': {'api_key': 'sk-image-secret-1234', 'model': 'my-image-model'},
                                                        'video': {'api_key': 'key_video_secret_9876', 'durations': [10, 4, 4]}})
    assert saved.status_code == 200, saved.text
    body = saved.json()
    assert body['image'] == {**body['image'], 'configured': True, 'key_hint': '••••1234', 'key_source': 'admin', 'model': 'my-image-model'}
    assert body['video']['durations'] == [4, 10] and 'secret' not in saved.text
    with main.db() as conn:
        assert 'secret' not in json.dumps([dict(r) for r in conn.execute("SELECT * FROM audit_log WHERE action='ai_services.updated'")])
    assert client.get(f'{V1}/studio/ai/jobs').json()['configured'] is True          # the member studio uses the same image service
    assert client.put(f'{V1}/admin/ai-services', json={'video': {'base_url': 'http://insecure.example'}}).json()['detail'] == 'ai_service_url_invalid'
    assert client.put(f'{V1}/admin/ai-services', json={'video': {'durations': [60]}}).status_code == 422
    kept = client.put(f'{V1}/admin/ai-services', json={'image': {'model': ''}}).json()     # an empty field goes back to the default
    assert kept['image']['model'] == kept['image']['defaults']['model'] and kept['image']['configured'] is True
    assert client.put(f'{V1}/admin/ai-services', json={'image': {'api_key': ''}}).json()['image']['configured'] is False
    assert artist_client().get(f'{V1}/admin/ai-services').status_code in (401, 403)


def test_an_artist_brings_a_still_work_to_life_and_keeps_the_clip_as_a_labelled_draft(client, monkeypatch):
    painter = artist_client()
    work = upload_work(painter)
    payload = {'request_key': str(uuid4()), 'mode': 'animate', 'work_id': work['id'], 'seconds': 5, 'prompt': 'Mist drifts left', 'consent': True}
    assert painter.get(f'{V1}/artist/lab').json()['video'] == {'configured': False, 'model': 'gen4_turbo', 'durations': [5, 10]}
    assert painter.post(f'{V1}/artist/lab/jobs', json=payload).json()['detail'] == 'aiNotConfigured'
    client.put(f'{V1}/admin/ai-services', json={'video': {'api_key': 'key_video_secret_9876'}})
    assert painter.post(f'{V1}/artist/lab/jobs', json={**payload, 'seconds': 7}).json()['detail'] == 'aiSecondsInvalid'
    assert painter.post(f'{V1}/artist/lab/jobs', json=payload).json()['detail'] == 'aiPlanRequired'
    start_studio(client, painter)
    calls, states = [], ['PENDING', 'RUNNING', 'SUCCEEDED']

    def video_api(request, timeout):
        calls.append(request)
        if request.full_url.endswith('/v1/image_to_video'):
            return io.BytesIO(json.dumps({'id': 'task-1'}).encode())
        if request.full_url.endswith('/v1/tasks/task-1'):
            return io.BytesIO(json.dumps({'id': 'task-1', 'status': states.pop(0), 'output': ['https://cdn.example/clip.mp4']}).encode())
        return io.BytesIO(mp4_metadata(duration=5000))

    monkeypatch.setattr(video_ai, 'urlopen', video_api)
    monkeypatch.setattr(video_ai, 'POLL_SECONDS', 0)
    job = painter.post(f'{V1}/artist/lab/jobs', json=payload)
    assert job.status_code == 202, job.text
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        result = painter.get(f'{V1}/artist/lab').json()['jobs'][0]
        if result['status'] in ('succeeded', 'failed'):
            break
        time.sleep(0.05)
    assert result['status'] == 'succeeded' and result['media_type'] == 'video' and result['seconds'] == 5, result
    sent = json.loads(calls[0].data)
    assert sent['model'] == 'gen4_turbo' and sent['duration'] == 5 and sent['ratio'] == '1280:720' and 'Mist drifts left' in sent['promptText']
    assert sent['promptImage'].startswith('data:image/jpeg;base64,') and calls[0].headers['Authorization'] == 'Bearer key_video_secret_9876'
    assert calls[0].headers['X-runway-version'] == '2024-11-06'
    clip = painter.get(result['result_url'])
    assert clip.headers['content-type'] == 'video/mp4' and clip.content == mp4_metadata(duration=5000)
    assert artist_client('other-painter@example.com', 'Other Painter').get(result['result_url']).status_code == 404

    kept = painter.post(f"{V1}/artist/lab/jobs/{job.json()['id']}/adopt", json={'title_zh': '雾', 'title_en': 'Mist', 'category': 'motion'})
    assert kept.status_code == 201, kept.text
    draft = kept.json()
    assert draft['media_type'] == 'video' and draft['catalog_status'] == 'draft' and draft['ai_use'] == 'assisted'
    assert 'Animated by AI' in draft['ai_note'] and draft['duration_seconds'] == 5


def test_a_failed_video_task_fails_the_study(client, monkeypatch):
    painter = artist_client()
    work = upload_work(painter)
    client.put(f'{V1}/admin/ai-services', json={'video': {'api_key': 'key_video_secret_9876'}})
    start_studio(client, painter)
    monkeypatch.setattr(video_ai, 'urlopen', lambda request, timeout: io.BytesIO(json.dumps({'id': 't', 'status': 'FAILED'}).encode()))
    made = painter.post(f'{V1}/artist/lab/jobs', json={'request_key': str(uuid4()), 'mode': 'animate', 'work_id': work['id'], 'consent': True})
    assert made.status_code == 202, made.text
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        result = painter.get(f'{V1}/artist/lab').json()['jobs'][0]
        if result['status'] == 'failed':
            break
        time.sleep(0.05)
    assert result['status'] == 'failed' and result['error'] == 'aiVideoFailed'
    with main.db() as conn:
        usage = conn.execute('SELECT status FROM ai_usage WHERE job_id=?', (made.json()['id'],)).fetchone()
    assert usage['status'] == 'refunded'


def test_the_local_player_is_offered_in_development_only(client, monkeypatch):
    assert client.get(f'{V1}/auth/status').json()['features']['local_player'] is True
    monkeypatch.setattr(config.settings, 'env', 'production')
    assert client.get(f'{V1}/auth/status').json()['features']['local_player'] is False


def test_a_members_upload_is_private_to_their_frames_and_cannot_be_published(client):
    made = client.post(f'{V1}/artworks/upload', params={'title_zh': '全家福', 'title_en': 'Family', 'rights_confirmed': 'true'},
                       content=photo(), headers={'Content-Type': 'image/png'})
    assert made.status_code == 201, made.text
    art = made.json()
    assert art['rights'] == 'personal' and art['creator'] and art['category'] == 'photography'
    assert any(a['id'] == art['id'] for a in client.get(f'{V1}/artworks').json())
    # Nobody else sees it: not another account, not the public homepage, not the shared catalogue an administrator manages.
    painter = artist_client()
    assert painter.get(art['image_url']).status_code in (401, 403, 404)
    assert art['id'] not in json.dumps(client.get(f'{V1}/showcase').json())
    assert art['id'] not in client.get(f'{V1}/admin/catalog').text and art['id'] not in client.get(f'{V1}/admin/reviews').text
    # And no administrator action can publish or feature it.
    assert client.post(f"{V1}/admin/reviews/{art['id']}/decision", json={'decision': 'approve'}).status_code == 404
    for action in ('publish', 'feature'):
        client.post(f'{V1}/admin/catalog/batch', json={'ids': [art['id']], 'action': action})
    assert client.patch(f"{V1}/admin/catalog/{art['id']}", json={'title_en': 'Ours now', 'version': 1}).status_code == 404
    with main.db() as conn:
        row = conn.execute('SELECT workspace_id, catalog_status, featured, rights FROM artworks WHERE id=?', (art['id'],)).fetchone()
    assert row['workspace_id'] and row['featured'] == 0 and row['catalog_status'] != 'approved' and row['rights'] == 'personal'
    assert art['id'] not in json.dumps(client.get(f'{V1}/showcase').json())
