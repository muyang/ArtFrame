"""Collecting editions, withdrawal with a notice period, previews instead of originals, how a work fits a frame's format,
a person's country and currency, and the audience report for artists."""
import time

from fastapi.testclient import TestClient

from apps.api.app import artists, artist_insights, main, media
from conftest import CSRF, PASSWORD
from test_membership import activate, published_work, set_until
from test_portals import V1, frame

DAY = 86400


def library(client) -> dict:
    return {a['id']: a for a in client.get(f'{V1}/artworks').json()}


def offer(painter, work_id, size=3, price=120000):
    r = painter.put(f'{V1}/artist/works/{work_id}/edition', json={'size': size, 'price_cents': price})
    assert r.status_code == 200, r.text
    return r.json()


def collect(admin, member, work_id) -> dict:
    """The member asks, pays offline, the administrator confirms."""
    asked = member.post(f'{V1}/editions', json={'artwork_id': work_id})
    assert asked.status_code == 201, asked.text
    done = admin.post(f"{V1}/admin/editions/{asked.json()['id']}/confirm", json={'payment_reference': 'BANK-1'})
    assert done.status_code == 200, done.text
    return done.json()


# ---------------------------------------------------------------- previews

def test_members_see_previews_and_never_the_original(client, other):
    work, painter = published_work(client)
    seen = library(other)[work]
    original = painter.get(f'{V1}/artist/works').json()[0]['image_url']
    assert seen['image_url'].startswith('/previews/') and seen['original'] is False and seen['collected'] is None
    assert other.get(seen['image_url']).status_code == 200 and other.get(seen['image_url']).headers['content-type'] == 'image/jpeg'
    assert other.get(original).status_code == 404                      # a member cannot fetch the file itself
    assert painter.get(original).status_code == 200 and client.get(original).status_code == 200    # the artist and administrators can
    assert TestClient(main.app).get(seen['image_url']).status_code == 404                            # signed out: nothing
    own = other.post(f'{V1}/artworks/upload', params={'title_zh': '我的', 'title_en': 'Mine', 'category': 'photography', 'creator': 'Me',
                                                      'rights_confirmed': 'true'}, content=open_png(), headers={'Content-Type': 'image/png'}).json()
    assert own['image_url'].startswith('/uploads/') and own['original'] is True     # a home's own pictures are its own


def test_the_studio_opens_a_shared_work_by_its_preview_only_when_the_artist_allows_adapting(client, other):
    work, painter = published_work(client)
    preview = library(other)[work]['image_url']
    design = {'name': 'Mine', 'document': {'source': preview}}
    assert other.post('/api/studio/projects', json=design).json()['detail'] == 'studioSourceMissing'
    rights = {'copyright_owner': '', 'copyright_year': None, 'copyright_reg': '', 'allow_derivatives': True, 'allow_showcase': False}
    assert painter.put(f'{V1}/artist/works/{work}/rights', json=rights).status_code == 200
    assert other.post('/api/studio/projects', json=design).status_code == 201


def open_png():
    from test_portals import photo
    return photo('#336699')


def test_a_preview_is_smaller_than_a_large_original(tmp_path):
    from PIL import Image
    source, target = tmp_path / 'big.jpg', tmp_path / 'previews' / 'lib-big.jpg'
    Image.new('RGB', (4000, 2000), '#884422').save(source, 'JPEG')
    media.write_preview(source, target)
    with Image.open(target) as preview:
        assert preview.size == (1280, 640)


def test_focal_point_follows_the_detail():
    from PIL import Image, ImageDraw
    image = Image.new('RGB', (400, 300), '#dddddd')
    draw = ImageDraw.Draw(image)
    for i in range(0, 60, 6):
        draw.rectangle((300 + i // 2, 30 + i // 2, 380 - i // 2, 110 - i // 2), outline='#111111')
    x, y = media.focal_point(image)
    assert x > 55 and y < 45                                            # towards the busy upper right, never the very corner
    assert media.focal_point(Image.new('RGB', (200, 200), '#777777')) == (50, 50)


# ---------------------------------------------------------------- withdrawal

def test_a_work_nobody_uses_is_withdrawn_at_once(client):
    work, painter = published_work(client)
    gone = painter.post(f'{V1}/artist/works/{work}/withdraw').json()
    assert gone['catalog_status'] == 'withdrawn' and gone['withdraw_at'] is None
    assert work not in library(client)


def test_a_work_members_use_leaves_after_the_notice_period(client, other):
    work, painter = published_work(client)
    saved = other.post(f'{V1}/saved-playlists', json={'name': 'Hall', 'artwork_ids': [work, 'art_01']})
    assert saved.status_code == 201, saved.text
    asked = painter.post(f'{V1}/artist/works/{work}/withdraw').json()
    assert asked['catalog_status'] == 'approved' and abs(asked['withdraw_at'] - time.time() - 30 * DAY) < 60
    assert painter.post(f'{V1}/artist/works/{work}/withdraw').json()['detail'] == 'withdrawal_pending'
    assert abs(library(other)[work]['withdraw_at'] - asked['withdraw_at']) < 1            # members see when it leaves
    assert client.get(f'{V1}/admin/overview').json()['works_leaving'] == 1
    assert artists.finish_withdrawals() == 0                                             # not yet

    kept = painter.post(f'{V1}/artist/works/{work}/withdraw/cancel').json()             # change of mind
    assert kept['withdraw_at'] is None and library(other)[work]['withdraw_at'] is None
    assert painter.post(f'{V1}/artist/works/{work}/withdraw/cancel').json()['detail'] == 'invalid_status'

    painter.post(f'{V1}/artist/works/{work}/withdraw')
    assert artists.finish_withdrawals(time.time() + 31 * DAY) == 1
    assert work not in library(other)
    playlist = other.get(f'{V1}/saved-playlists').json()[0]
    assert playlist['artwork_ids'] == ['art_01']                                         # the playlist keeps working without it
    assert painter.get(f'{V1}/artist/works').json()[0]['catalog_status'] == 'withdrawn'


def test_the_notice_period_is_a_setting(client, other):
    work, painter = published_work(client)
    other.post(f'{V1}/saved-playlists', json={'name': 'Hall', 'artwork_ids': [work]})
    assert client.put(f'{V1}/admin/settings', json={'withdrawal_notice_days': 7}).json()['withdrawal_notice_days']['value'] == 7
    asked = painter.post(f'{V1}/artist/works/{work}/withdraw').json()
    assert abs(asked['withdraw_at'] - time.time() - 7 * DAY) < 60


# ---------------------------------------------------------------- editions

def test_collecting_an_edition(client, other):
    work, painter = published_work(client)
    activate(other, 'AF-COL-1')
    assert library(other)[work]['edition'] is None                      # not offered yet
    assert other.post(f'{V1}/editions', json={'artwork_id': work}).json()['detail'] == 'edition_not_found'
    assert painter.put(f'{V1}/artist/works/{work}/edition', json={'size': 3, 'price_cents': 0}).json()['detail'] == 'edition_price_required'
    offered = offer(painter, work)
    assert offered['edition_size'] == 3 and offered['editions_sold'] == 0
    assert library(other)[work]['edition'] == {'size': 3, 'price_cents': 120000, 'left': 3}

    asked = other.post(f'{V1}/editions', json={'artwork_id': work, 'note': 'For the study'}).json()
    assert asked['status'] == 'pending' and asked['edition_no'] is None and asked['price_cents'] == 120000
    assert asked['image_url'].startswith('/previews/')                  # still a preview until it is paid
    assert other.post(f'{V1}/editions', json={'artwork_id': work}).json()['detail'] == 'already_collected'
    assert library(client)[work]['edition']['left'] == 2                # one is held for the request
    assert other.post(f"{V1}/admin/editions/{asked['id']}/confirm", json={'payment_reference': 'x'}).status_code == 403

    queue = client.get(f'{V1}/admin/editions').json()
    assert queue['counts']['pending'] == 1 and queue['items'][0]['home'] == 'Other gallery' and queue['share_percent'] == 70
    assert client.get(f'{V1}/admin/overview').json()['pending_editions'] == 1
    done = client.post(f"{V1}/admin/editions/{asked['id']}/confirm", json={'payment_reference': 'BANK-778'}).json()
    assert done['status'] == 'confirmed' and done['edition_no'] == 1 and done['artist_share_cents'] == 84000

    mine = library(other)[work]
    assert mine['collected']['edition_no'] == 1 and mine['collected']['edition_size'] == 3 and mine['original'] is True
    assert mine['image_url'].startswith('/uploads/') and other.get(mine['image_url']).status_code == 200    # collectors open the original
    listed = other.get(f'{V1}/editions').json()
    assert [i['status'] for i in listed['items']] == ['confirmed'] and listed['can_collect'] is True
    paper = other.get(f"{V1}/editions/{asked['id']}/certificate").json()
    assert paper['edition_no'] == 1 and paper['edition_size'] == 3 and paper['collector'] == 'Other gallery' and len(paper['sha256']) == 64
    assert client.get(f"{V1}/editions/{asked['id']}/certificate").status_code == 404          # another home's certificate


def test_a_collected_work_stays_after_membership_ends_and_after_withdrawal(client, other):
    work, painter = published_work(client)
    creds = activate_frame(other, 'AF-COL-2')
    offer(painter, work)
    collect(client, other, work)
    set_until(other, time.time() - 30 * DAY)                           # membership over
    push = other.post(f'{V1}/devices/push', json={'device_id': 'AF-COL-2', 'artwork_id': work})
    assert push.status_code == 202, push.text                            # the home's own work: no membership needed

    gone = painter.post(f'{V1}/artist/works/{work}/withdraw').json()
    assert gone['catalog_status'] == 'approved' and gone['withdraw_at']                 # collectors rely on it: notice first
    assert artists.finish_withdrawals(time.time() + 40 * DAY) == 1
    assert work in library(other) and work not in library(client)       # still in the collector's library, gone for everyone else
    assert library(other)[work]['edition'] is None                       # no longer on offer
    assert other.post(f'{V1}/devices/push', json={'device_id': 'AF-COL-2', 'artwork_id': work}).status_code == 202
    original = library(other)[work]['image_url']
    headers = {'Authorization': f"Bearer {creds['device_token']}", 'X-ArtFrame-Device': 'AF-COL-2'}
    assert TestClient(main.app).get(original, headers=headers).status_code == 200       # the collector's frame still gets the file
    assert painter.delete(f'{V1}/artist/works/{work}').json()['detail'] == 'artwork_in_use'


def activate_frame(owner, sn):
    creds = frame(owner, sn)
    return creds


def test_an_edition_sells_out_and_its_size_never_grows(client, other):
    work, painter = published_work(client)
    offer(painter, work, size=1)
    asked = other.post(f'{V1}/editions', json={'artwork_id': work}).json()
    assert client.post(f'{V1}/editions', json={'artwork_id': work}).json()['detail'] == 'edition_sold_out'   # held by the request
    assert other.post(f"{V1}/editions/{asked['id']}/cancel").json()['status'] == 'cancelled'
    assert other.post(f"{V1}/editions/{asked['id']}/cancel").json()['detail'] == 'request_locked'
    collect(client, client, work)                                         # free again: someone else collects it
    assert library(other)[work]['edition']['left'] == 0
    assert painter.put(f'{V1}/artist/works/{work}/edition', json={'size': 5, 'price_cents': 90000}).json()['detail'] == 'edition_size_locked'
    assert painter.put(f'{V1}/artist/works/{work}/edition', json={'size': 0, 'price_cents': 0}).json()['detail'] == 'edition_size_locked'
    repriced = painter.put(f'{V1}/artist/works/{work}/edition', json={'size': 1, 'price_cents': 90000}).json()
    assert repriced['edition_price_cents'] == 90000 and repriced['editions_sold'] == 1


def test_requests_can_be_rejected_and_artists_do_not_collect_their_own(client, other):
    work, painter = published_work(client)
    offer(painter, work)
    asked = other.post(f'{V1}/editions', json={'artwork_id': work}).json()
    assert client.post(f"{V1}/admin/editions/{asked['id']}/reject", json={'admin_note': ''}).status_code == 422
    rejected = client.post(f"{V1}/admin/editions/{asked['id']}/reject", json={'admin_note': 'No payment received'}).json()
    assert rejected['status'] == 'rejected'
    assert other.get(f'{V1}/editions').json()['items'][0]['admin_note'] == 'No payment received'
    assert library(other)[work]['edition']['left'] == 3 and library(other)[work]['collected'] is None
    # The artist opens a home of their own: the work is theirs already.
    home = painter.post(f'{V1}/workspaces', json={'name': 'Studio'})
    assert home.status_code == 201, home.text
    assert painter.post(f'{V1}/editions', json={'artwork_id': work}).json()['detail'] == 'own_work'


def test_edition_sales_join_the_artists_statement(client, other):
    work, painter = published_work(client)
    offer(painter, work, size=10, price=50000)
    collect(client, other, work)
    earnings = painter.get(f'{V1}/artist/earnings').json()
    month = earnings['open'][0]
    assert month['sales_count'] == 1 and month['sales_cents'] == 35000 and month['amount_cents'] == 35000
    assert earnings['edition_share_percent'] == 70 and earnings['display'] == {'currency': 'CNY', 'rate': 1}
    detail = painter.get(f"{V1}/artist/earnings/{month['period']}").json()
    assert detail['sales'][0]['edition_no'] == 1 and detail['sales'][0]['artist_share_cents'] == 35000
    # A finished month with a sale and no display time still closes into a statement.
    with main.db() as conn:
        start, _ = artist_insights.period_bounds(artist_insights.period_of(time.time()))
        conn.execute('UPDATE acquisitions SET decided_at=?', (start - 20 * DAY,))
    closed = painter.get(f'{V1}/artist/earnings').json()['statements']
    assert len(closed) == 1 and closed[0]['sales_cents'] == 35000 and closed[0]['amount_cents'] == 35000 and closed[0]['status'] == 'closed'


# ---------------------------------------------------------------- fit: frame formats, focal point, cropping

def test_frame_format_and_fit_setting(client):
    creds = client.post(f'{V1}/devices/register', headers={'X-Bootstrap-Token': main.BOOTSTRAP_TOKEN}, json={'device_sn': 'AF-SQ-1', 'aspect': '1:1'}).json()
    assert client.post(f'{V1}/devices/pair', json={'pair_code': creds['pair_code'], 'device_name': 'Square'}).status_code == 200
    listed = client.get(f'{V1}/devices').json()[0]
    assert listed['aspect'] == '1:1' and listed['settings']['fit'] == 'auto'
    assert client.patch(f'{V1}/devices/AF-SQ-1', json={'aspect': '4:3'}).status_code == 200
    assert client.patch(f'{V1}/devices/AF-SQ-1', json={'aspect': '21:9'}).status_code == 422
    saved = client.put(f'{V1}/devices/AF-SQ-1/settings', json={'settings': {'fit': 'fill'}}).json()
    assert saved['settings']['fit'] == 'fill' and client.get(f'{V1}/devices').json()[0]['aspect'] == '4:3'


def test_an_artists_work_is_shown_whole_unless_the_artist_allows_cropping(client, other):
    work, painter = published_work(client)
    assert library(other)[work]['allow_crop'] is False
    rights = {'copyright_owner': '', 'copyright_year': None, 'copyright_reg': '', 'allow_derivatives': False, 'allow_showcase': False,
              'allow_crop': True, 'focus_x': 30, 'focus_y': 70}
    saved = painter.put(f'{V1}/artist/works/{work}/rights', json=rights).json()
    assert saved['allow_crop'] is True and (saved['focus_x'], saved['focus_y']) == (30, 70)
    seen = library(other)[work]
    assert seen['allow_crop'] is True and (seen['focus_x'], seen['focus_y']) == (30, 70)
    creds = frame(other, 'AF-FIT-1')
    assert other.post(f'{V1}/devices/push', json={'device_id': 'AF-FIT-1', 'artwork_id': work}).status_code == 202
    with other.websocket_connect('/ws/device/AF-FIT-1', headers={'Authorization': f"Bearer {creds['device_token']}"}) as ws:
        sent = ws.receive_json()['artworks'][0]
    assert sent['allow_crop'] == 1 and sent['focus_x'] == 30 and sent['image_url'].startswith('/uploads/')    # the frame gets the original
    assert 'edition_price_cents' not in sent and 'withdraw_at' not in sent
    assert painter.put(f'{V1}/artist/works/{work}/rights', json={**rights, 'focus_x': 140}).status_code == 422


# ---------------------------------------------------------------- country, language, currency

def test_country_and_language_at_sign_up_decide_the_display_currency(client):
    assert client.get(f'{V1}/auth/me').json()['money'] == {'currency': 'CNY', 'rate': 1}
    visitor = TestClient(main.app)
    visitor.headers.update(CSRF)
    made = visitor.post(f'{V1}/auth/setup', json={'email': 'ny@example.com', 'name': 'Ny', 'password': PASSWORD, 'workspace_name': 'Loft',
                                                  'country': 'us', 'locale': 'en'})
    assert made.status_code == 201, made.text
    me = visitor.get(f'{V1}/auth/me').json()
    assert me['user']['country'] == 'US' and me['user']['locale'] == 'en'
    assert me['money'] == {'currency': 'CNY', 'rate': 1}                # no reference rate yet: amounts stay in CNY
    status = visitor.get(f'{V1}/auth/status').json()
    assert 'US' in status['countries'] and status['currencies']['DE'] == 'EUR'

    assert client.put(f'{V1}/admin/settings', json={'fx_rates': {'XXX': 1}}).json()['detail'] == 'invalid_fx_rates'
    assert client.put(f'{V1}/admin/settings', json={'fx_rates': {'USD': 0.14, 'EUR': 0.13}}).status_code == 200
    assert visitor.get(f'{V1}/auth/me').json()['money'] == {'currency': 'USD', 'rate': 0.14}
    assert visitor.put(f'{V1}/auth/region', json={'country': 'ZZ'}).json()['detail'] == 'invalid_country'
    moved = visitor.put(f'{V1}/auth/region', json={'country': 'FR', 'locale': 'zh'}).json()
    assert moved['user']['country'] == 'FR' and moved['user']['locale'] == 'zh' and moved['money'] == {'currency': 'EUR', 'rate': 0.13}

    painter = TestClient(main.app)
    painter.headers.update(CSRF)
    assert painter.post(f'{V1}/artist/signup', json={'email': 'jp@example.com', 'name': 'Aki', 'password': PASSWORD, 'display_name': 'Aki',
                                                     'country': 'JP', 'locale': 'en'}).status_code == 201
    assert painter.get(f'{V1}/auth/me').json()['user']['country'] == 'JP'
    assert painter.get(f'{V1}/artist/earnings').json()['display'] == {'currency': 'CNY', 'rate': 1}     # no JPY rate set


# ---------------------------------------------------------------- audience report

def test_artists_see_frame_formats_and_popular_subjects_never_homes(client, other):
    work, painter = published_work(client)
    activate(client, 'AF-AUD-1')
    square = other.post(f'{V1}/devices/register', headers={'X-Bootstrap-Token': main.BOOTSTRAP_TOKEN},
                        json={'device_sn': 'AF-AUD-2', 'aspect': '1:1'}).json()
    other.post(f'{V1}/devices/pair', json={'pair_code': square['pair_code'], 'device_name': 'Square'})
    now = time.time()
    with main.db() as conn:
        conn.execute("INSERT INTO commands(id,device_id,payload,created_at,expires_at,workspace_id) VALUES('c','AF-AUD-1','{}',?,?,?)",
                     (now, now + 60, client.workspace_id))
        for index, (artwork, seconds) in enumerate(((work, 3000), ('art_03', 1000))):
            conn.execute('''INSERT INTO playback_events(event_id,device_id,command_id,artwork_id,duration_seconds,received_at,billable,continues,played_at,workspace_id)
                            VALUES(?,?,?,?,?,?,0,0,?,?)''', (f'e{index}', 'AF-AUD-1', 'c', artwork, seconds, now, now, client.workspace_id))
    report = painter.get(f'{V1}/artist/audience').json()
    formats = {f['key']: f for f in report['frames']['formats']}
    assert report['frames']['total'] == 2 and formats['1:1']['share'] == 50 and formats['16:9 landscape']['share'] == 50
    assert formats['1:1']['your_works'] == 0 and formats['1:1']['catalogue_share'] == 0     # nobody makes square works yet
    assert [s['key'] for s in report['subjects']['items']] == ['illustration', 'photography'] and report['subjects']['items'][0]['share'] == 75
    assert len(report['hours']['items']) == 24 and sum(report['hours']['items']) == 100
    assert 'AF-AUD-1' not in str(report) and client.workspace_id not in str(report)
    assert painter.get(f'{V1}/artist/audience?days=7').status_code == 422
    assert other.get(f'{V1}/artist/audience').status_code == 403


def test_audience_figures_wait_for_enough_homes(client, monkeypatch):
    _, painter = published_work(client)
    activate(client, 'AF-AUD-3')
    monkeypatch.setenv('ARTFRAME_INSIGHT_MIN_HOMES', '5')
    report = painter.get(f'{V1}/artist/audience').json()
    assert report['min_homes'] == 5 and report['frames'] == {'available': False, 'total': 0, 'formats': []}
    assert report['subjects']['available'] is False


def test_format_of_a_picture():
    assert artist_insights.format_of(1920, 1080) == '16:9 landscape' and artist_insights.format_of(1080, 1920) == '16:9 portrait'
    assert artist_insights.format_of(1000, 1000) == '1:1' and artist_insights.format_of(1200, 900) == '4:3 landscape'
    assert artist_insights.format_of(900, 600) == '3:2 landscape'
