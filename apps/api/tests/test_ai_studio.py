"""AI Studio: free preview quota, Studio subscriptions, reservations and refunds."""
import time
from uuid import uuid4

from apps.api.app import main, studio
from test_portals import V1, artist_client, upload_work


def _user_id(artist):
    return artist.get(f'{V1}/auth/me').json()['user']['id']


def _activate(admin, artist, reference='TEST-STUDIO-1'):
    return admin.post(f"{V1}/admin/ai-studio/{_user_id(artist)}/activate", json={'payment_reference': reference})


def _finish(job_id, status='succeeded'):
    with main.db() as conn:
        conn.execute("UPDATE studio_jobs SET status=? WHERE id=?", (status, job_id))
        conn.execute("UPDATE ai_usage SET status=? WHERE job_id=?", ('consumed' if status == 'succeeded' else 'refunded', job_id))


def _image(artist, prompt='Mist over a mountain'):
    return artist.post(f'{V1}/artist/lab/jobs', json={'request_key': str(uuid4()), 'mode': 'generate',
                                                       'prompt': prompt, 'consent': True})


def test_free_creators_get_three_images_a_month_and_no_video(client, monkeypatch):
    monkeypatch.setenv('ARTFRAME_OPENAI_API_KEY', 'local-test-key')
    monkeypatch.setenv('ARTFRAME_VIDEO_API_KEY', 'local-test-video')
    monkeypatch.setattr(studio, 'claim_job', lambda: None)
    painter = artist_client()
    start = painter.get(f'{V1}/artist/lab').json()
    assert start['quota']['plan_code'] == 'free'
    assert start['quota']['images']['limit'] == 3 and start['quota']['video_seconds']['limit'] == 0
    work = upload_work(painter)
    assert painter.post(f'{V1}/artist/lab/jobs', json={'request_key': str(uuid4()), 'mode': 'animate', 'work_id': work['id'],
                                                       'seconds': 5, 'consent': True}).json()['detail'] == 'aiPlanRequired'
    for _ in range(3):
        made = _image(painter)
        assert made.status_code == 202, made.text
        _finish(made.json()['id'])
    assert _image(painter).status_code == 402
    assert _image(painter).json()['detail'] == 'aiQuotaExhausted'
    assert painter.get(f'{V1}/artist/lab').json()['quota']['images'] == {'limit': 3, 'used': 3, 'remaining': 0}


def test_a_cancelled_job_returns_its_reserved_quota(client, monkeypatch):
    monkeypatch.setenv('ARTFRAME_OPENAI_API_KEY', 'local-test-key')
    monkeypatch.setattr(studio, 'claim_job', lambda: None)
    painter = artist_client()
    made = _image(painter)
    assert made.status_code == 202
    assert painter.get(f'{V1}/artist/lab').json()['quota']['images']['used'] == 1
    assert painter.post(f"{V1}/artist/lab/jobs/{made.json()['id']}/cancel").status_code == 200
    assert painter.get(f'{V1}/artist/lab').json()['quota']['images']['used'] == 0
    with main.db() as conn:
        assert conn.execute('SELECT status FROM ai_usage WHERE job_id=?', (made.json()['id'],)).fetchone()['status'] == 'refunded'


def test_an_administrator_activates_studio_and_the_paid_ledger_order_is_recorded(client, other, monkeypatch):
    monkeypatch.setenv('ARTFRAME_OPENAI_API_KEY', 'local-test-key')
    monkeypatch.setattr(studio, 'claim_job', lambda: None)
    painter = artist_client()
    listed = client.get(f'{V1}/admin/ai-studio').json()
    assert listed['plan']['price_cents'] == 9900 and listed['plan']['images'] == 30 and listed['plan']['video_seconds'] == 20
    assert listed['counts'] == {'active': 0, 'paid_creators': 0}
    assert other.post(f"{V1}/admin/ai-studio/{_user_id(painter)}/activate", json={'payment_reference': 'x'}).status_code == 403
    activated = _activate(client, painter, 'BANK-STUDIO-1')
    assert activated.status_code == 201, activated.text
    data = activated.json()
    assert data['quota']['plan_code'] == 'studio'
    assert data['quota']['images'] == {'limit': 30, 'used': 0, 'remaining': 30}
    assert data['quota']['video_seconds'] == {'limit': 20, 'used': 0, 'remaining': 20}
    assert data['order']['product'] == 'ai' and data['order']['status'] == 'paid' and data['order']['amount_cents'] == 9900
    assert data['order']['owner_name'] == 'painter@example.com'
    assert data['subscription']['period_end'] - data['subscription']['period_start'] == 30 * 86400
    assert client.get(f'{V1}/admin/ai-studio').json()['counts'] == {'active': 1, 'paid_creators': 0}
    assert _activate(client, painter).json()['detail'] == 'ai_studio_active'
    # A successful Studio generation makes this creator count as a paid creator.
    made = _image(painter)
    assert made.status_code == 202
    _finish(made.json()['id'])
    assert client.get(f'{V1}/admin/ai-studio').json()['counts'] == {'active': 1, 'paid_creators': 1}
    assert client.get(f'{V1}/admin/pilot/summary').json()['ai_creators'] == {'active': 1, 'paid': 1}
    order = next(row for row in client.get(f'{V1}/admin/billing/orders').json()['items'] if row['product'] == 'ai')
    assert order['provider_ref'] == 'BANK-STUDIO-1' and order['owner_name'] == 'painter@example.com'


def test_a_suspended_artist_cannot_be_activated(client):
    painter = artist_client()
    user_id = _user_id(painter)
    assert client.post(f'{V1}/admin/artists/{user_id}/suspend', json={'note': 'Paused for a test'}).status_code == 200
    response = client.post(f'{V1}/admin/ai-studio/{user_id}/activate', json={'payment_reference': 'CASH-1'})
    assert response.status_code == 409 and response.json()['detail'] == 'artist_suspended'
    assert client.get(f'{V1}/admin/ai-studio').json()['counts']['active'] == 0
    assert [row for row in client.get(f'{V1}/admin/billing/orders').json()['items'] if row['product'] == 'ai'] == []


def test_studio_video_seconds_are_part_of_the_subscription_quota(client, monkeypatch):
    monkeypatch.setenv('ARTFRAME_OPENAI_API_KEY', 'local-test-key')
    monkeypatch.setenv('ARTFRAME_VIDEO_API_KEY', 'local-test-video')
    monkeypatch.setattr(studio, 'claim_job', lambda: None)
    painter = artist_client()
    assert _activate(client, painter).status_code == 201
    work = upload_work(painter)
    made = painter.post(f'{V1}/artist/lab/jobs', json={'request_key': str(uuid4()), 'mode': 'animate', 'work_id': work['id'],
                                                       'seconds': 5, 'consent': True})
    assert made.status_code == 202, made.text
    quota = painter.get(f'{V1}/artist/lab').json()['quota']
    assert quota['video_seconds'] == {'limit': 20, 'used': 5, 'remaining': 15}
    # A free account cannot build Studio video seconds from this subscription.
    with main.db() as conn:
        conn.execute("UPDATE ai_subscriptions SET status='expired' WHERE user_id=?", (_user_id(painter),))
    assert painter.post(f'{V1}/artist/lab/jobs', json={'request_key': str(uuid4()), 'mode': 'animate', 'work_id': work['id'],
                                                       'seconds': 5, 'consent': True}).json()['detail'] == 'aiPlanRequired'


def test_ai_provider_cost_and_gross_margin_are_recorded_and_exported(client, monkeypatch):
    monkeypatch.setenv('ARTFRAME_OPENAI_API_KEY', 'local-test-key')
    monkeypatch.setenv('ARTFRAME_VIDEO_API_KEY', 'local-test-video')
    monkeypatch.setattr(studio, 'claim_job', lambda: None)
    configured = client.put(f'{V1}/admin/ai-services', json={'image': {'cost_cents': 25}, 'video': {'cost_cents': 40}})
    assert configured.status_code == 200, configured.text
    assert configured.json()['image']['cost_cents'] == 25 and configured.json()['video']['cost_cents'] == 40
    painter = artist_client()
    _activate(client, painter)
    first = _image(painter)
    assert first.status_code == 202
    _finish(first.json()['id'])
    work = upload_work(painter)
    video = painter.post(f'{V1}/artist/lab/jobs', json={'request_key': str(uuid4()), 'mode': 'animate', 'work_id': work['id'],
                                                           'seconds': 5, 'consent': True})
    assert video.status_code == 202, video.text
    _finish(video.json()['id'])
    item = next(row for row in client.get(f'{V1}/admin/ai-studio').json()['items'] if row['user_id'] == _user_id(painter))
    assert item['costs']['consumed_images'] == 1 and item['costs']['consumed_video_seconds'] == 5
    assert item['costs']['provider_cost_cents'] == 225 and item['costs']['revenue_cents'] == 9900
    assert item['costs']['gross_margin_cents'] == 9675 and item['costs']['unpriced_usage'] is False
    csv = client.get(f'{V1}/admin/ai-studio/costs.csv')
    assert csv.status_code == 200 and 'miowl-ai-costs.csv' in csv.headers['content-disposition']
    assert 'provider_cost_cents' in csv.text and '9675' in csv.text and 'painter@example.com' in csv.text
    cleared = client.put(f'{V1}/admin/ai-services', json={'image': {'cost_cents': None}})
    assert cleared.status_code == 200 and cleared.json()['image']['cost_cents'] is None


def test_unpriced_ai_usage_keeps_margin_unavailable(client, monkeypatch):
    monkeypatch.setenv('ARTFRAME_OPENAI_API_KEY', 'local-test-key')
    monkeypatch.setattr(studio, 'claim_job', lambda: None)
    painter = artist_client()
    made = _image(painter)
    assert made.status_code == 202
    _finish(made.json()['id'])
    item = next(row for row in client.get(f'{V1}/admin/ai-studio').json()['items'] if row['user_id'] == _user_id(painter))
    assert item['costs']['provider_cost_cents'] == 0 and item['costs']['unpriced_usage'] is True
    with main.db() as conn:
        assert conn.execute('SELECT cost_cents FROM ai_usage WHERE job_id=?', (made.json()['id'],)).fetchone()['cost_cents'] is None


def test_ai_job_outcomes_and_failure_rate_are_reported(client, monkeypatch):
    monkeypatch.setenv('ARTFRAME_OPENAI_API_KEY', 'local-test-key')
    monkeypatch.setattr(studio, 'claim_job', lambda: None)
    painter = artist_client()
    ok = _image(painter)
    assert ok.status_code == 202
    _finish(ok.json()['id'])
    failed = _image(painter)
    assert failed.status_code == 202
    with main.db() as conn:
        conn.execute("UPDATE studio_jobs SET status='failed', error='aiProviderUnavailable' WHERE id=?", (failed.json()['id'],))
        conn.execute("UPDATE ai_usage SET status='refunded' WHERE job_id=?", (failed.json()['id'],))
    cancelled = _image(painter)
    assert cancelled.status_code == 202
    assert painter.post(f"{V1}/artist/lab/jobs/{cancelled.json()['id']}/cancel").status_code == 200
    data = client.get(f'{V1}/admin/ai-studio').json()
    assert data['jobs'] == {'succeeded': 1, 'failed': 1, 'cancelled': 1, 'active': 0, 'failure_rate': 0.5}
    item = next(row for row in data['items'] if row['user_id'] == _user_id(painter))
    assert item['jobs'] == data['jobs']
    csv = client.get(f'{V1}/admin/ai-studio/costs.csv').text
    assert 'jobs_failed' in csv and 'failure_rate' in csv and '0.5' in csv


def test_admin_defines_and_sells_overage_packs_on_the_active_studio_period(client):
    made = client.post(f'{V1}/admin/ai-studio/packs', json={'name_zh': '图片加量包', 'name_en': 'Image top-up',
                                                             'kind': 'image', 'units': 10, 'price_cents': 3900})
    assert made.status_code == 201, made.text
    image_pack = made.json()
    assert image_pack['id'].startswith('aip_') and image_pack['active'] is True and image_pack['units'] == 10
    assert client.post(f'{V1}/admin/ai-studio/packs', json={'name_zh': '零元包', 'name_en': 'Zero',
                                                             'kind': 'image', 'units': 1, 'price_cents': 0}).status_code == 422
    assert client.post(f'{V1}/admin/ai-studio/packs', json={'name_zh': '  ', 'name_en': 'Blank',
                                                             'kind': 'image', 'units': 1, 'price_cents': 100}).status_code == 422
    video = client.post(f'{V1}/admin/ai-studio/packs', json={'name_zh': '视频加量包', 'name_en': 'Video top-up',
                                                              'kind': 'video', 'units': 5, 'price_cents': 1900}).json()
    painter = artist_client()
    assert client.post(f"{V1}/admin/ai-studio/{_user_id(painter)}/pack", json={'pack_id': image_pack['id'],
                                                                               'payment_reference': 'PACK-PAY'}).status_code == 409
    assert _activate(client, painter).status_code == 201
    bought = client.post(f"{V1}/admin/ai-studio/{_user_id(painter)}/pack", json={'pack_id': image_pack['id'],
                                                                                 'payment_reference': 'PACK-PAY'})
    assert bought.status_code == 201, bought.text
    data = bought.json()
    assert data['order']['product'] == 'ai_pack' and data['order']['amount_cents'] == 3900 and data['order']['status'] == 'paid'
    assert data['pack']['id'] == image_pack['id'] and data['quota']['images'] == {'limit': 40, 'used': 0, 'remaining': 40}
    assert data['quota']['extra'] == {'images': 10, 'video_seconds': 0}
    video_bought = client.post(f"{V1}/admin/ai-studio/{_user_id(painter)}/pack", json={'pack_id': video['id'],
                                                                                       'payment_reference': 'PACK-VIDEO'})
    assert video_bought.status_code == 201 and video_bought.json()['quota']['video_seconds']['limit'] == 25
    assert video_bought.json()['quota']['extra']['video_seconds'] == 5
    lab = painter.get(f'{V1}/artist/lab').json()
    assert {pack['id'] for pack in lab['packs']} == {image_pack['id'], video['id']}
    assert image_pack['id'] in {pack['id'] for pack in client.get(f'{V1}/admin/ai-studio').json()['packs']}
    assert client.patch(f"{V1}/admin/ai-studio/packs/{image_pack['id']}", json={'active': False}).json()['active'] is False
    assert image_pack['id'] not in {pack['id'] for pack in painter.get(f'{V1}/artist/lab').json()['packs']}
    unavailable = client.post(f"{V1}/admin/ai-studio/{_user_id(painter)}/pack", json={'pack_id': image_pack['id'],
                                                                                      'payment_reference': 'NO'})
    assert unavailable.status_code == 404 and unavailable.json()['detail'] == 'ai_pack_not_found'
    other = artist_client('other-pack@example.org')
    assert client.post(f"{V1}/admin/ai-studio/{_user_id(other)}/pack", json={'pack_id': video['id'],
                                                                              'payment_reference': 'NO'}).json()['detail'] == 'ai_studio_required'
