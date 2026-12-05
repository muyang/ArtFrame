import base64
import io
import json
import time
from uuid import uuid4

from fastapi.testclient import TestClient
from PIL import Image
import pytest

from apps.api.app import main, studio, studio_ai


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(main, 'DB_PATH', tmp_path / 'studio.db')
    monkeypatch.setattr(main, 'MEDIA_DIR', tmp_path / 'media')
    monkeypatch.delenv('ARTFRAME_OPENAI_API_KEY', raising=False)
    monkeypatch.delenv('OPENAI_API_KEY', raising=False)
    with TestClient(main.app) as client:
        yield client


def photo():
    buffer = io.BytesIO()
    Image.new('RGB', (64, 48), 'purple').save(buffer, 'PNG')
    return buffer.getvalue()


def test_local_photo_and_layers_survive_reload_and_prevent_stale_updates(client):
    source = client.post('/api/studio/media', content=photo()).json()['url']
    design = {'source': source, 'layout': 'portrait', 'headline': '测试标题', 'zoom': 130,
              'crop_y': -20, 'show_subtitle': False, 'alignment': 'center'}
    created = client.post('/api/studio/projects', json={'name': 'Portrait', 'document': design})
    assert created.status_code == 201
    draft = client.get('/api/studio/projects').json()[0]
    assert draft['version'] == 1 and all(draft['document'][key] == value for key, value in design.items())
    updated = client.put(f"/api/studio/projects/{draft['id']}", json={'name': 'New title', 'document': design, 'version': 1})
    assert updated.json()['version'] == 2
    assert client.put(f"/api/studio/projects/{draft['id']}", json={'name': 'Stale', 'document': design, 'version': 1}).status_code == 409
    assert client.get(source).headers['content-type'] == 'image/jpeg'
    invalid = client.post('/api/studio/projects', json={'name': 'Invalid', 'document': {'source': 'https://example.com/a.jpg'}})
    assert invalid.json()['detail'] == 'studioSourceMissing'
    with TestClient(main.app) as restarted:
        assert restarted.get('/api/studio/projects').json()[0]['document']['source'] == source
        assert restarted.get(source).status_code == 200


def test_ai_requests_require_consent_and_a_configured_provider(client):
    payload = {'request_key': str(uuid4()), 'mode': 'generate', 'prompt': 'A landscape'}
    assert client.get('/api/studio/ai/jobs').json()['configured'] is False
    assert client.post('/api/studio/ai/jobs', json=payload).json()['detail'] == 'aiConsentRequired'
    assert client.post('/api/studio/ai/jobs', json={**payload, 'consent': True}).status_code == 503
    assert client.get('/api/studio/ai/jobs').json()['jobs'] == []


def test_queue_saves_the_provider_result_and_suppresses_duplicate_submissions(client, monkeypatch):
    monkeypatch.setenv('ARTFRAME_OPENAI_API_KEY', 'local-test-key')
    calls = []

    def image_api(request, timeout):
        calls.append(request)
        data = {'data': [{'b64_json': base64.b64encode(photo()).decode()}]}
        return io.BytesIO(json.dumps(data).encode())

    monkeypatch.setattr(studio_ai, 'urlopen', image_api)
    source = client.post('/api/studio/media', content=photo()).json()['url']
    payload = {'request_key': str(uuid4()), 'mode': 'outpaint', 'source': source, 'layout': 'portrait', 'consent': True}
    created = client.post('/api/studio/ai/jobs', json=payload)
    assert created.status_code == 202
    job = created.json()
    assert client.post('/api/studio/ai/jobs', json=payload).json()['id'] == job['id']
    assert client.post('/api/studio/ai/jobs', json={**payload, 'layout': 'square'}).status_code == 409
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        result = client.get('/api/studio/ai/jobs').json()['jobs'][0]
        if result['status'] == 'succeeded':
            break
        time.sleep(0.05)
    assert result['status'] == 'succeeded', result
    assert len(calls) == 1 and calls[0].full_url.endswith('/images/edits')
    data = calls[0].data
    assert b'864x1536' in data and b'name="image[]"' in data and b'name="mask"' in data
    assert client.get(result['result_url']).headers['content-type'] == 'image/jpeg'


def test_cancelled_and_interrupted_jobs_are_not_sent_to_provider(client, monkeypatch):
    monkeypatch.setenv('ARTFRAME_OPENAI_API_KEY', 'local-test-key')
    monkeypatch.setattr(studio, 'claim_job', lambda: None)
    payload = {'request_key': str(uuid4()), 'mode': 'generate', 'prompt': 'A landscape', 'consent': True}
    cancelled = client.post('/api/studio/ai/jobs', json=payload).json()
    assert client.post(f"/api/studio/ai/jobs/{cancelled['id']}/cancel").json()['status'] == 'cancelled'
    interrupted = client.post('/api/studio/ai/jobs', json={**payload, 'request_key': str(uuid4())}).json()
    with main.db() as conn:
        conn.execute("UPDATE studio_jobs SET status='running' WHERE id=?", (interrupted['id'],))
    with TestClient(main.app) as restarted:
        jobs = {job['id']: job for job in restarted.get('/api/studio/ai/jobs').json()['jobs']}
        assert jobs[interrupted['id']]['error'] == 'aiInterrupted'
        assert jobs[cancelled['id']]['status'] == 'cancelled'
