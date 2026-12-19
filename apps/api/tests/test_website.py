"""Website editor: drafts and publishing, history, custom pages, content checks and images for the buyer website."""
import io

from fastapi.testclient import TestClient
from PIL import Image

from apps.api.app import config, main
from conftest import CSRF
from test_portals import V1

PAGE = {'title': {'zh': '关于我们', 'en': 'About us'}, 'description': {'zh': '', 'en': ''},
        'blocks': [{'id': 'b1', 'type': 'hero', 'title': {'zh': '你好', 'en': 'Hello'},
                    'buttons': [{'label': {'zh': '选购', 'en': 'Shop'}, 'href': '/frames', 'style': 'primary'}]},
                   {'id': 'b2', 'type': 'text', 'body': {'zh': '正文', 'en': 'Body'}, 'hidden': True}]}
SITE = {'theme': {'accent': '#335544', 'background': '#faf8f4', 'font': 'serif'},
        'nav': {'items': [{'label': {'zh': '画框', 'en': 'Frames'}, 'href': '/frames'}],
                'account': {'signedOut': {'zh': '登录', 'en': 'Log in'}, 'signedIn': {'zh': '我的画框', 'en': 'My frames'}}},
        'labels': {'framesBuy': {'zh': '立即购买', 'en': 'Buy now'}}}


def doc(client, key):
    return next(d for d in client.get(f'{V1}/admin/website').json()['documents'] if d['key'] == key)


def image_bytes(mode='RGB', fmt='PNG'):
    out = io.BytesIO()
    Image.new(mode, (64, 40), (200, 80, 60, 128) if mode == 'RGBA' else (200, 80, 60)).save(out, fmt)
    return out.getvalue()


def test_drafts_publish_history_and_defaults(client):
    anon = TestClient(main.app)
    live = anon.get(f'{V1}/website').json()
    assert live['site'] is None and live['pages'] == {slug: None for slug in ('art', 'artists', 'frames', 'help', 'home', 'membership', 'privacy', 'terms')}

    site = doc(client, 'site')
    assert site['revision'] == 0 and not site['has_draft'] and site['published'] is None
    saved = client.put(f'{V1}/admin/website/documents/site', json={'content': SITE, 'revision': 0}).json()
    assert saved['has_draft'] and saved['draft'] == SITE and saved['revision'] == 1 and saved['updated_by_name'] == 'Owner'
    assert anon.get(f'{V1}/website').json()['site'] is None                    # drafts are not public
    # A second editor working from the old revision is stopped instead of overwriting.
    assert client.put(f'{V1}/admin/website/documents/site', json={'content': {}, 'revision': 0}).json()['detail'] == 'edit_conflict'
    assert client.post(f'{V1}/admin/website/documents/site/publish', json={'revision': 0}).json()['detail'] == 'edit_conflict'

    published = client.post(f'{V1}/admin/website/documents/site/publish', json={'revision': 1}).json()
    assert published['published'] == SITE and not published['has_draft'] and published['published_by_name'] == 'Owner'
    assert anon.get(f'{V1}/website').json()['site'] == SITE
    assert client.post(f'{V1}/admin/website/documents/site/publish', json={'revision': 2}).json()['detail'] == 'nothing_to_publish'

    # Draft and discard: the live site is untouched.
    changed = {**SITE, 'theme': {'accent': '#aa0000'}}
    draft = client.put(f'{V1}/admin/website/documents/site', json={'content': changed, 'revision': 2}).json()
    assert client.delete(f'{V1}/admin/website/documents/site/draft').json()['has_draft'] is False
    assert anon.get(f'{V1}/website').json()['site'] == SITE

    # Back to the built-in defaults (content null), then restore the first version from the history.
    reset = client.put(f'{V1}/admin/website/documents/site', json={'content': None, 'revision': draft['revision'] + 1}).json()
    assert reset['has_draft'] and reset['draft'] is None
    client.post(f'{V1}/admin/website/documents/site/publish', json={'revision': reset['revision']})
    assert anon.get(f'{V1}/website').json()['site'] is None
    history = client.get(f'{V1}/admin/website/documents/site/revisions').json()
    assert [h['defaults'] for h in history] == [True, False]
    restored = client.post(f"{V1}/admin/website/documents/site/revisions/{history[1]['id']}/restore").json()
    assert restored['draft'] == SITE
    client.post(f'{V1}/admin/website/documents/site/publish', json={'revision': restored['revision']})
    assert anon.get(f'{V1}/website').json()['site'] == SITE

    actions = [e['action'] for e in client.get(f'{V1}/admin/audit', params={'scope': 'all'}).json()]
    assert actions.count('website.published') == 3 and 'website.restored' in actions


def test_custom_pages(client):
    anon = TestClient(main.app)
    created = client.post(f'{V1}/admin/website/pages', json={'slug': 'about', 'content': PAGE})
    assert created.status_code == 201 and created.json()['live'] is False and created.json()['builtin'] is False
    assert 'about' not in anon.get(f'{V1}/website').json()['pages']           # not live until published
    assert client.post(f'{V1}/admin/website/pages', json={'slug': 'about', 'content': PAGE}).json()['detail'] == 'page_exists'
    for slug in ('frames', 'About Us', '-x', 'a/b'):
        assert client.post(f'{V1}/admin/website/pages', json={'slug': slug, 'content': PAGE}).json()['detail'] == 'invalid_slug'

    client.post(f'{V1}/admin/website/documents/page:about/publish', json={'revision': created.json()['revision']})
    assert anon.get(f'{V1}/website').json()['pages']['about'] == PAGE
    assert client.delete(f'{V1}/admin/website/documents/page:home').json()['detail'] == 'builtin_page'
    assert client.delete(f'{V1}/admin/website/documents/page:about').json()['status'] == 'deleted'
    assert 'about' not in anon.get(f'{V1}/website').json()['pages']
    assert client.get(f'{V1}/admin/website/documents/page:about/revisions').status_code == 404


def test_content_is_checked(client):
    def save(content, key='page:home'):
        return client.put(f'{V1}/admin/website/documents/{key}', json={'content': content, 'revision': doc(client, key)['revision']})

    block = PAGE['blocks'][0]
    bad = {
        'invalid_block': [{**block, 'type': 'script'}, {**block, 'id': 'a b'}],
        'invalid_link': [{**block, 'buttons': [{'label': {}, 'href': href}]} for href in
                         ('javascript:alert(1)', '//evil.example.com', 'data:text/html,x', '/a b', 'console://x', '/\\evil')],
        'invalid_image': [{**block, 'image': img} for img in ('http://example.com/x.jpg', '/uploads/x.jpg', 'javascript:x')],
        'invalid_color': [{**block, 'color': 'red'}],
    }
    for detail, blocks in bad.items():
        for b in blocks:
            assert save({'blocks': [b]}).json()['detail'] == detail, b
    assert save({'blocks': [block, block]}).json()['detail'] == 'invalid_block'    # ids are unique
    assert save({'blocks': 'x'}).json()['detail'] == 'invalid_content'
    assert save({'blocks': [{**block, 'x' * 60: 1}]}).json()['detail'] == 'invalid_content'
    assert save({'blocks': [{**block, 'body': {'en': 'x' * 9000}}]}).json()['detail'] == 'content_too_large'
    assert save({'theme': {}, 'script': 'x'}, key='site').json()['detail'] == 'invalid_content'
    assert save({'labels': {'framesBuy': {'fr': 'x'}}}, key='site').json()['detail'] == 'invalid_content'
    ok = [{**block, 'buttons': [{'label': {}, 'href': href} for href in
                                ('/frames', '/help#faq', '#top', 'https://example.com/a?b=1', 'mailto:hi@example.com', 'tel:+86 138', 'console:/console?mode=artist')],
           'image': 'https://cdn.example.com/a.jpg', 'color': '#AABBCC'}]
    assert save({'blocks': ok}).status_code == 200


def test_images_and_permissions(client, other):
    anon = TestClient(main.app)
    png = client.post(f'{V1}/admin/website/assets', params={'name': 'logo.png'}, content=image_bytes('RGBA'), headers={'Content-Type': 'image/png'})
    assert png.status_code == 201, png.text
    asset = png.json()
    assert asset['url'].endswith('.png') and (asset['width'], asset['height']) == (64, 40) and asset['name'] == 'logo.png'
    served = anon.get(asset['url'])
    assert served.status_code == 200 and served.headers['content-type'] == 'image/png' and 'immutable' in served.headers['cache-control']
    jpg = client.post(f'{V1}/admin/website/assets', content=image_bytes('RGB', 'WEBP')).json()
    assert jpg['url'].endswith('.jpg')
    assert client.post(f'{V1}/admin/website/assets', content=b'not an image').json()['detail'] == 'unsupported_image'
    assert anon.get(f'{V1}/website/assets/../../etc.jpg').status_code == 404

    # An image used by a page cannot be deleted; once unused it can.
    page = {'blocks': [{'id': 'i1', 'type': 'image', 'image': asset['url']}]}
    client.put(f'{V1}/admin/website/documents/page:art', json={'content': page, 'revision': doc(client, 'page:art')['revision']})
    listed = {a['id']: a for a in client.get(f'{V1}/admin/website/assets').json()}
    assert listed[asset['id']]['used'] and not listed[jpg['id']]['used']
    assert client.delete(f"{V1}/admin/website/assets/{asset['id']}").json()['detail'] == 'asset_in_use'
    assert client.delete(f"{V1}/admin/website/assets/{jpg['id']}").json()['status'] == 'deleted'
    assert anon.get(jpg['url']).status_code == 404

    # Staff only, and (when configured) only from the content console.
    assert other.get(f'{V1}/admin/website').status_code == 403
    assert anon.get(f'{V1}/admin/website').status_code == 401
    assert other.put(f'{V1}/admin/website/documents/site', json={'content': {}, 'revision': 0}).status_code == 403


def test_editor_only_answers_the_console(client, monkeypatch):
    monkeypatch.setenv('ARTFRAME_CONSOLE_ORIGINS', 'https://console.example.com')
    config.reload()
    assert client.get(f'{V1}/admin/website', headers={'Origin': 'https://www.example.com'}).json()['detail'] == 'console_only'
    assert client.get(f'{V1}/admin/website', headers={'Origin': 'https://console.example.com'}).status_code == 200
    assert client.get(f'{V1}/website', headers={'Origin': 'https://www.example.com'}).status_code == 200
