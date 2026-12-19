"""Artist usage analytics, royalties (statements, payouts) and rights management (permissions, certificate)."""
import hashlib
import json
import time
from datetime import datetime

from apps.api.app import artist_insights, main
from test_art_management import batch
from test_mvp import bind, connect, register
from test_portals import V1, artist_client, upload_work


def published(owner, painter, title='Dawn'):
    work = upload_work(painter, title)
    assert painter.post(f"{V1}/artist/works/{work['id']}/submit").status_code == 200
    assert owner.post(f"{V1}/admin/reviews/{work['id']}/decision", json={'decision': 'approve'}).status_code == 200
    return work


def frame_showing(owner, artwork_ids, sn='TEST-001'):
    creds = register(owner, sn)
    bind(owner, creds)
    command = owner.post('/api/playlists/push', json={'device_id': sn, 'artwork_ids': artwork_ids, 'interval_seconds': 30}).json()['command_id']
    return creds, command


def play(owner, creds, command, events):
    """Apply the command on the frame, then report spans; returns the acknowledged event ids."""
    with connect(owner, creds) as ws:
        ws.receive_json()
        ws.send_json({'type': 'ack', 'command_id': command, 'status': 'applied'})
        acks = []
        for i, event in enumerate(events):
            ws.send_json({'type': 'playback', 'command_id': command, 'event_id': f'{command}-{i}', **event})
            acks.append(ws.receive_json())
    assert all(a['type'] == 'playback_ack' for a in acks)
    return [a['event_id'] for a in acks]


def last_month():
    first = datetime.now().replace(day=1, hour=12, minute=0, second=0, microsecond=0)
    return artist_insights.period_of(first.timestamp() - 86400 * 20)


def move_plays(period):
    """Pretend the stored spans happened mid-month in `period` (the API only accepts the last three days)."""
    start, _ = artist_insights.period_bounds(period)
    with main.db() as conn:
        conn.execute('UPDATE playback_events SET played_at=?', (start + 10 * 86400,))


def test_display_spans_become_usage_and_estimated_earnings(client):
    painter = artist_client()
    work = published(client, painter)
    creds, command = frame_showing(client, [work['id'], 'art_01'])
    acked = play(client, creds, command, [
        {'artwork_id': work['id'], 'duration_seconds': 300},
        {'artwork_id': work['id'], 'duration_seconds': 120, 'continues': True},   # same span, second part
        {'artwork_id': 'art_01', 'duration_seconds': 60},                         # not this artist's work
        {'artwork_id': 'art_07', 'duration_seconds': 60},                         # not in the playlist: ignored, still acknowledged
        {'artwork_id': work['id'], 'duration_seconds': 0},                        # invalid: ignored
    ])
    assert len(acked) == 5
    data = painter.get(f'{V1}/artist/analytics').json()
    assert data['granularity'] == 'day' and len(data['series']) == 30
    assert data['totals'] == {'plays': 1, 'display_seconds': 420, 'earning_seconds': 420, 'frames': 1, 'spaces': 1,
                              'showing_now': 1, 'favorites': 0, 'playlists': 0}
    assert data['series'][-1] == {'start': datetime.now().strftime('%Y-%m-%d'), 'plays': 1, 'seconds': 420}
    row = data['works'][0]
    assert row['id'] == work['id'] and row['plays'] == 1 and row['display_seconds'] == 420 and row['frames'] == 1
    # Aggregates only: nothing identifies the frame or its owner.
    text = json.dumps(data)
    assert 'TEST-001' not in text and 'Gallery' not in text and 'owner@example.com' not in text
    assert len(painter.get(f'{V1}/artist/analytics', params={'days': 90}).json()['series']) == 13
    assert len(painter.get(f'{V1}/artist/analytics', params={'days': 365}).json()['series']) == 12
    assert painter.get(f'{V1}/artist/analytics', params={'days': 7}).status_code == 422
    csv = painter.get(f'{V1}/artist/analytics.csv')
    assert csv.headers['content-type'].startswith('text/csv') and 'Dawn' in csv.text and '0.12' in csv.text
    # Estimated royalties at the default rate (30 fen per hour): 420 s -> 3 fen, rounded down.
    earnings = painter.get(f'{V1}/artist/earnings').json()
    current = earnings['open'][0]
    assert current['period'] == datetime.now().strftime('%Y-%m') and current['display_seconds'] == 420 and current['amount_cents'] == 3
    assert earnings['statements'] == [] and earnings['payout']['complete'] is False
    # The legacy summary agrees: one play, 420 s.
    stats = painter.get(f'{V1}/artist/stats').json()
    assert stats['plays_30d'] == 1 and stats['display_seconds_30d'] == 420
    # Other artists see nothing of it.
    assert artist_client('other@example.org', 'Other').get(f'{V1}/artist/analytics').json()['totals']['plays'] == 0


def test_showing_your_own_work_counts_as_usage_but_earns_nothing(client):
    painter = artist_client()
    work = published(client, painter)
    creds, command = frame_showing(client, [work['id']])
    play(client, creds, command, [{'artwork_id': work['id'], 'duration_seconds': 600}])
    # The artist is a member of the frame's workspace, so these plays are their own.
    with main.db() as conn:
        user = conn.execute("SELECT id FROM users WHERE email='painter@example.com'").fetchone()['id']
        conn.execute("INSERT INTO memberships(workspace_id,user_id,role,created_at) VALUES(?,?,'viewer',?) ON CONFLICT DO NOTHING",
                     (client.workspace_id, user, time.time()))
    data = painter.get(f'{V1}/artist/analytics').json()['totals']
    assert data['display_seconds'] == 600 and data['earning_seconds'] == 0
    current = painter.get(f'{V1}/artist/earnings').json()['open'][0]
    assert current['amount_cents'] == 0 and current['own_seconds'] == 600
    # A finished month with nothing to pay produces no statement.
    move_plays(last_month())
    assert painter.get(f'{V1}/artist/earnings').json()['statements'] == []


def test_month_closes_into_a_statement_that_admins_pay(client):
    painter = artist_client()
    work = published(client, painter)
    creds, command = frame_showing(client, [work['id']])
    play(client, creds, command, [{'artwork_id': work['id'], 'duration_seconds': 3600}, {'artwork_id': work['id'], 'duration_seconds': 3600, 'continues': True}])
    period = last_month()
    move_plays(period)
    if artist_insights.period_bounds(period)[1] + artist_insights.GRACE > time.time():
        # Early in a month the previous one is still open for late plays.
        assert painter.get(f'{V1}/artist/earnings').json()['open'][-1]['period'] == period
        return
    earnings = painter.get(f'{V1}/artist/earnings').json()
    statement = earnings['statements'][0]
    assert statement['period'] == period and statement['status'] == 'closed'
    assert statement['plays'] == 1 and statement['display_seconds'] == 7200 and statement['amount_cents'] == 60
    assert earnings['unpaid_cents'] == 60 and earnings['paid_cents'] == 0
    # A later rate change never rewrites a closed month.
    assert client.put(f'{V1}/admin/settings', json={'royalty_cents_per_hour': 360}).json()['royalty_cents_per_hour']['value'] == 360
    again = painter.get(f'{V1}/artist/earnings').json()
    assert again['statements'][0]['amount_cents'] == 60 and again['rate_cents_per_hour'] == 360
    breakdown = painter.get(f'{V1}/artist/earnings/{period}').json()
    assert breakdown['status'] == 'closed' and breakdown['works'][0]['id'] == work['id'] and breakdown['works'][0]['amount_cents'] == 60
    assert painter.get(f'{V1}/artist/earnings/1999-13').status_code == 404
    # Payout details are shown back masked; administrators see them in full.
    assert painter.put(f'{V1}/artist/payout', json={'name': 'Lin Painter', 'method': 'alipay', 'account': ' '}).status_code == 422
    payout = painter.put(f'{V1}/artist/payout', json={'name': 'Lin Painter', 'method': 'alipay', 'account': 'lin@pay.example 8899'}).json()
    assert payout == {'name': 'Lin Painter', 'method': 'alipay', 'account_masked': '•••• 8899', 'complete': True}
    assert painter.get(f'{V1}/admin/royalties').status_code == 403
    queue = client.get(f'{V1}/admin/royalties').json()
    item = queue['items'][0]
    assert queue['unpaid'] == {'count': 1, 'amount_cents': 60}
    assert item['display_name'] == 'Lin Painter' and item['payout_account'] == 'lin@pay.example 8899'
    assert client.post(f"{V1}/admin/royalties/{item['id']}/paid", json={'reference': '  '}).status_code == 422
    paid = client.post(f"{V1}/admin/royalties/{item['id']}/paid", json={'reference': 'ALI-2026-001'}).json()
    assert paid['status'] == 'paid' and paid['paid_reference'] == 'ALI-2026-001'
    assert client.post(f"{V1}/admin/royalties/{item['id']}/paid", json={'reference': 'again'}).status_code == 409
    assert client.get(f'{V1}/admin/royalties').json()['items'] == []
    export = client.get(f'{V1}/admin/royalties.csv', params={'status': 'paid'})
    assert 'ALI-2026-001' in export.text and '0.60' in export.text
    mine = painter.get(f'{V1}/artist/earnings').json()
    assert mine['statements'][0]['status'] == 'paid' and mine['statements'][0]['paid_reference'] == 'ALI-2026-001'
    assert mine['paid_cents'] == 60 and mine['unpaid_cents'] == 0


def test_rights_permissions_and_certificate(client):
    painter = artist_client()
    work = published(client, painter)
    url = f"{V1}/artist/works/{work['id']}/rights"
    assert painter.put(url, json={'copyright_year': datetime.now().year + 1}).status_code == 422
    assert artist_client('other@example.org', 'Other').put(url, json={}).status_code == 404
    # Homepage showcase needs the artist's consent, and revoking it takes the work off at once.
    assert batch(client, [work['id']], 'feature')['skipped'][0]['reason'] == 'artist_consent_required'
    full = {'copyright_owner': 'Lin Studio', 'copyright_year': 2025, 'copyright_reg': 'GZD-2025-F-0001'}   # PUT replaces all fields
    rights = painter.put(url, json={**full, 'allow_showcase': True}).json()
    assert rights['allow_showcase'] is True and rights['copyright_reg'] == 'GZD-2025-F-0001'
    assert batch(client, [work['id']], 'feature')['updated'] == [work['id']]
    assert work['id'] in [w['id'] for w in client.get(f'{V1}/showcase').json()['items']]
    revoked = painter.put(url, json={**full, 'allow_showcase': False}).json()
    assert revoked['featured'] is False and work['id'] not in [w['id'] for w in client.get(f'{V1}/showcase').json()['items']]
    # Frame owners see the permissions, not the consent flags reserved for staff.
    shared = next(a for a in client.get('/api/artworks').json() if a['id'] == work['id'])
    assert shared['allow_derivatives'] == 0 and 'allow_showcase' not in shared
    # Derivatives: the Creative studio may only open the work when the artist allows it.
    project = {'name': 'Remix', 'document': {'source': work['image_url']}}
    assert client.post('/api/studio/projects', json=project).json()['detail'] == 'studioSourceMissing'
    painter.put(url, json={**full, 'allow_derivatives': True})
    assert client.post('/api/studio/projects', json=project).status_code == 201
    # The certificate fingerprints the stored original and lists the history, without reviewer identities.
    cert = painter.get(f"{V1}/artist/works/{work['id']}/certificate").json()
    stored = (main.MEDIA_DIR / work['image_url'].rsplit('/', 1)[-1]).read_bytes()
    assert cert['sha256'] == hashlib.sha256(stored).hexdigest()
    assert cert['copyright_owner'] == 'Lin Studio' and cert['copyright_year'] == 2025 and cert['published_at']
    assert [h['event'] for h in cert['history']][:3] == ['uploaded', 'submitted', 'approved']
    assert 'rights_updated' in [h['event'] for h in cert['history']] and 'owner@example.com' not in json.dumps(cert)
    assert artist_client('third@example.org', 'Third').get(f"{V1}/artist/works/{work['id']}/certificate").status_code == 404


def test_guards_against_inflated_or_duplicated_display_time(client):
    painter = artist_client()
    work = published(client, painter)
    creds, command = frame_showing(client, [work['id']])
    now = time.time()
    play(client, creds, command, [
        {'artwork_id': work['id'], 'duration_seconds': 3600, 'ended_at': now},
        {'artwork_id': work['id'], 'duration_seconds': 3600, 'ended_at': now - 1, 'continues': True},
        {'artwork_id': work['id'], 'duration_seconds': 3600, 'ended_at': now - 2, 'continues': True},   # more than real time
        {'artwork_id': work['id'], 'duration_seconds': 60, 'ended_at': now - 30 * 86400},              # too old: counted now
    ])
    with main.db() as conn:
        rows = conn.execute('SELECT duration_seconds, played_at FROM playback_events ORDER BY duration_seconds').fetchall()
    assert [r['duration_seconds'] for r in rows] == [60, 3600, 3600] and rows[0]['played_at'] >= now - 5
    # A spanned screen wall shows one work on several screens; only its first screen counts.
    with main.db() as conn:
        tile = {'id': work['id'], 'image_url': '/tiles/' + 'a' * 32 + '.svg'}
        for position in (1, 0):
            fake = {'id': command, 'payload': json.dumps({'position': position, 'artworks': [tile]})}
            main.record_playback(conn, creds['device_id'], fake, {'artwork_id': work['id']}, f'wall-{position}', 30, now + 7200)
        stored = [r['event_id'] for r in conn.execute("SELECT event_id FROM playback_events WHERE event_id LIKE 'wall-%'")]
    assert stored == ['wall-0']
