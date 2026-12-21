"""Search / AI-answer settings (SEO, GEO) and marketing campaigns with tracked links and attribution."""
from fastapi.testclient import TestClient

from apps.api.app import main
from conftest import CSRF, PASSWORD
from test_portals import V1
from test_store import ORDER, sale_product

POST = {'name': '小红书 · 客厅改造笔记', 'kind': 'post', 'platform': 'xiaohongshu', 'status': 'live', 'landing': '/frames',
        'post_url': 'https://www.xiaohongshu.com/explore/abc', 'code': 'xhs-livingroom'}
AD = {'name': '抖音信息流 · 12 月', 'kind': 'ad', 'platform': 'douyin', 'status': 'live', 'budget_cents': 500000, 'spend_cents': 120000}


def visitor(ref=None):
    c = TestClient(main.app)
    c.headers.update(CSRF)
    if ref:
        c.headers.update({'X-ArtFrame-Ref': ref})
    return c


def test_seo_settings_have_defaults_and_are_checked(client, other):
    public = visitor()
    defaults = public.get(f'{V1}/seo').json()
    assert defaults['indexing'] is True and defaults['ai_crawlers'] == 'allow' and defaults['llms_txt'] is True
    assert defaults['organization']['name'] == 'Miowl ArtFrame' and defaults['qa'] == [] and defaults['site_url'] == ''

    wanted = {**defaults, 'site_url': 'https://www.artframe.example/', 'keywords_zh': ' 数字画框, 艺术 ', 'ai_crawlers': 'disallow',
              'og_image': 'https://cdn.example.com/og.jpg', 'verification': {'google': 'g-123_abc', 'bing': '', 'baidu': 'codeva-1'},
              'organization': {'name': 'ArtFrame', 'legal_name': 'ArtFrame Ltd', 'founded': '2026', 'region': 'Shanghai',
                               'same_as': ['https://weibo.com/artframe', ' ']},
              'facts_zh': '把艺术家的作品带进生活的数字画框。',
              'qa': [{'q_zh': '需要订阅吗？', 'a_zh': '新画框含一年会员。', 'q_en': 'Is there a subscription?', 'a_en': 'A new frame includes a year of membership.'},
                     {'q_zh': '', 'a_zh': '', 'q_en': '', 'a_en': ''}]}
    saved = client.put(f'{V1}/admin/seo', json=wanted)
    assert saved.status_code == 200, saved.text
    settings = saved.json()['settings']
    assert settings['site_url'] == 'https://www.artframe.example' and settings['keywords_zh'] == '数字画框, 艺术'
    assert settings['organization']['same_as'] == ['https://weibo.com/artframe'] and len(settings['qa']) == 1       # empty rows are dropped
    assert public.get(f'{V1}/seo').json() == settings and client.get(f'{V1}/admin/seo').json()['updated_at']

    for bad, detail in (({'site_url': 'www.artframe.example'}, 'invalid_site_url'), ({'site_url': 'https://a.example/path'}, 'invalid_site_url'),
                        ({'og_image': 'javascript:alert(1)'}, 'invalid_image'), ({'verification': {'google': '<script>'}}, 'invalid_verification'),
                        ({'organization': {'same_as': ['not a link']}}, 'invalid_link')):
        r = client.put(f'{V1}/admin/seo', json={**wanted, **bad})
        assert r.status_code == 422 and r.json()['detail'] == detail, bad
    assert client.put(f'{V1}/admin/seo', json={**wanted, 'ai_crawlers': 'maybe'}).status_code == 422
    assert public.get(f'{V1}/seo').json() == settings                                         # refused saves change nothing
    assert other.put(f'{V1}/admin/seo', json=wanted).status_code == 403 and other.get(f'{V1}/admin/seo').status_code == 403
    assert public.put(f'{V1}/admin/seo', json=wanted).status_code == 401


def test_campaign_links_count_visits_and_attribute_signups_and_orders(client):
    sale = sale_product(client)
    created = client.post(f'{V1}/admin/campaigns', json=POST)
    assert created.status_code == 201 and created.json()['code'] == 'xhs-livingroom' and created.json()['visits'] == 0
    assert client.post(f'{V1}/admin/campaigns', json=POST).json()['detail'] == 'campaign_code_taken'
    ad = client.post(f'{V1}/admin/campaigns', json=AD).json()
    assert len(ad['code']) == 6 and ad['kind'] == 'ad'                                        # a short code is made up when none is given

    # Three visits through the post's link, one through the ad's; unknown or malformed codes count nowhere.
    for code in ('xhs-livingroom', 'XHS-LIVINGROOM', 'xhs-livingroom', ad['code'], 'unknown', '../etc', ''):
        r = visitor().post(f'{V1}/track/visit', json={'code': code})
        assert r.status_code == (204 if code else 422), code
    # A buyer arrives through the post, opens an account and orders; another arrives through the ad and only signs up.
    buyer = visitor('xhs-livingroom')
    assert buyer.post(f'{V1}/auth/setup', json={'email': 'buyer@example.com', 'name': 'Buyer', 'password': PASSWORD, 'workspace_name': 'Home'}).status_code == 201
    order = buyer.post(f'{V1}/store/orders', json={**ORDER, 'product_id': sale['id']})
    assert order.status_code == 201, order.text
    looker = visitor(ad['code'])
    assert looker.post(f'{V1}/artist/signup', json={'email': 'looker@example.com', 'name': 'L', 'password': PASSWORD, 'display_name': 'Looker'}).status_code == 201
    # No campaign, or a made-up one: nothing is attributed.
    assert visitor('made-up').post(f'{V1}/auth/setup', json={'email': 'plain@example.com', 'name': 'Plain', 'password': PASSWORD, 'workspace_name': 'Plain'}).status_code == 201

    report = client.get(f'{V1}/admin/campaigns').json()
    by_code = {c['code']: c for c in report['items']}
    post = by_code['xhs-livingroom']
    assert (post['visits'], post['visits_7d'], post['signups'], post['orders'], post['paid_orders'], post['revenue_cents']) == (3, 3, 1, 1, 0, 0)
    assert (by_code[ad['code']]['visits'], by_code[ad['code']]['signups'], by_code[ad['code']]['orders']) == (1, 1, 0)
    assert report['totals']['visits'] == 4 and report['totals']['signups'] == 2 and report['totals']['spend_cents'] == 120000
    assert report['organic_signups'] == 2                                                     # the installer and the plain sign-up
    assert len(report['trend']) == 14 and report['trend'][-1]['visits'] == 4

    # Revenue counts once the order is confirmed; the buyer's later orders stay with the campaign that brought them.
    admin_order = client.get(f'{V1}/admin/orders').json()['items'][0]
    assert admin_order['ref_code'] == 'xhs-livingroom'
    assert client.patch(f"{V1}/admin/orders/{admin_order['id']}", json={'status': 'confirmed'}).status_code == 200
    again = TestClient(main.app)
    again.headers.update(CSRF)
    assert again.post(f'{V1}/auth/login', json={'email': 'buyer@example.com', 'password': PASSWORD}).status_code == 200
    assert again.post(f'{V1}/store/orders', json={**ORDER, 'product_id': sale['id']}).status_code == 201   # no link this time: the account's campaign
    post = {c['code']: c for c in client.get(f'{V1}/admin/campaigns').json()['items']}['xhs-livingroom']
    assert (post['orders'], post['paid_orders'], post['revenue_cents']) == (2, 1, admin_order['total_cents'])
    assert [c['code'] for c in client.get(f'{V1}/admin/campaigns', params={'kind': 'ad'}).json()['items']] == [ad['code']]


def test_ads_show_cost_per_order_and_campaigns_are_edited_and_deleted(client):
    sale = sale_product(client)
    ad = client.post(f'{V1}/admin/campaigns', json={**AD, 'code': 'dy-dec'}).json()
    assert ad['cost_per_order_cents'] is None
    buyer = visitor('dy-dec')
    buyer.post(f'{V1}/auth/setup', json={'email': 'buyer@example.com', 'name': 'Buyer', 'password': PASSWORD, 'workspace_name': 'Home'})
    buyer.post(f'{V1}/store/orders', json={**ORDER, 'product_id': sale['id']})
    order = client.get(f'{V1}/admin/orders').json()['items'][0]
    client.patch(f"{V1}/admin/orders/{order['id']}", json={'status': 'confirmed'})
    changed = client.put(f"{V1}/admin/campaigns/{ad['id']}", json={**AD, 'status': 'ended', 'spend_cents': 300000, 'code': 'ignored'})
    assert changed.status_code == 200 and changed.json()['code'] == 'dy-dec' and changed.json()['status'] == 'ended'      # the link never changes
    assert changed.json()['cost_per_order_cents'] == 300000 and changed.json()['paid_orders'] == 1

    for bad, detail in (({'landing': 'https://evil.example'}, 'invalid_link'), ({'post_url': 'javascript:1'}, 'invalid_link'),
                        ({'starts_at': 200.0, 'ends_at': 100.0}, 'invalid_time_range'), ({'name': '  '}, 'metadata_required')):
        r = client.post(f'{V1}/admin/campaigns', json={**AD, **bad})
        assert r.status_code == 422 and r.json()['detail'] == detail, bad
    assert client.post(f'{V1}/admin/campaigns', json={**AD, 'code': 'Bad Code'}).json()['detail'] == 'invalid_campaign_code'
    assert client.post(f'{V1}/admin/campaigns', json={**AD, 'platform': 'myspace'}).status_code == 422

    assert client.delete(f"{V1}/admin/campaigns/{ad['id']}").status_code == 200
    assert client.delete(f"{V1}/admin/campaigns/{ad['id']}").status_code == 404
    assert client.get(f'{V1}/admin/campaigns').json()['items'] == []
    assert visitor().post(f'{V1}/track/visit', json={'code': 'dy-dec'}).status_code == 204       # a dead link is harmless
    with main.db() as conn:
        assert conn.execute('SELECT COUNT(*) FROM campaign_visits').fetchone()[0] == 0


def test_campaigns_are_for_administrators(client, other):
    assert other.get(f'{V1}/admin/campaigns').status_code == 403
    assert other.post(f'{V1}/admin/campaigns', json=POST).status_code == 403
    assert visitor().get(f'{V1}/admin/campaigns').status_code == 401


def test_the_visit_counter_is_rate_limited(client):
    client.post(f'{V1}/admin/campaigns', json=POST)
    c = visitor()
    codes = [c.post(f'{V1}/track/visit', json={'code': 'xhs-livingroom'}).status_code for _ in range(62)]
    assert codes[:60] == [204] * 60 and codes[60:] == [429, 429]
    post = client.get(f'{V1}/admin/campaigns').json()['items'][0]
    assert post['visits'] == 60
