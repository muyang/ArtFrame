"""Who may call what: the platform's three kinds of people - members (a home with frames), artists and administrators -
each reach only their own part of the API, on every route.

Two checks:
1. Every route is classified. A route is guarded by a role (found from its dependencies) or it is on the short list of
   deliberately public routes below. A new route that is neither fails this test, so opening something to everyone is
   always a decision somebody made here, never an accident.
2. Every guarded route is called by every kind of account. Guards run before anything else in the request, so a caller
   without the right role gets 401/403 whatever it sends, and never reaches the handler.
"""
import re

from fastapi.routing import APIRoute
from fastapi.testclient import TestClient

from apps.api.app import main
from conftest import CSRF, PASSWORD, sign_up
from test_portals import V1, artist_client, photo

# Guard functions (by name) -> the kind of account they let in.
GUARDS = {
    'require_viewer': 'member', 'require_editor': 'member', 'require_admin': 'member', 'require_owner': 'member',
    'artist': 'artist', 'active_artist': 'artist',
    'staff_admin': 'admin', 'staff_ops': 'ops',
    'authenticated': 'account',          # any signed-in account
    'device_auth': 'frame',              # a frame's own token
}
ORDER = ('admin', 'ops', 'artist', 'member', 'account', 'frame')   # the most specific guard on a route names it

# Routes anyone may call. Each one either shows only public content or checks its own secret (a token, a code, a password).
PUBLIC = {
    ('GET', '/auth/status'), ('POST', '/auth/setup'), ('POST', '/auth/login'),
    ('GET', '/auth/password-reset/{token}'), ('POST', '/auth/password-reset'),                 # one-time link
    ('GET', '/auth/invitations/{token}'), ('POST', '/auth/accept-invite'),                     # invitation token
    ('POST', '/artist/signup'),
    ('POST', '/devices/register'),                                                            # factory bootstrap token
    ('POST', '/devices/check-code'),                                                          # a new frame's 6-digit code
    ('GET', '/studio/media/{name}'),                                                          # checks the caller itself
    ('GET', '/showcase'), ('GET', '/showcase/media/{artwork_id}.jpg'),                             # the public homepage
    ('GET', '/store/products'), ('GET', '/store/products/{product_id}'),
    ('POST', '/store/trials'),                                                                # concept prototype trial registration
    ('POST', '/space-inquiries'),                                                             # B2B space inquiry (rate-limited)
    ('POST', '/north-america/interest'),                                                      # NA membership pricing-test waitlist
    ('GET', '/pilot/invites/{token}'), ('POST', '/pilot/invites/{token}/accept'),             # one-time household invitation
    ('GET', '/website'), ('GET', '/website/assets/{file}'),
    ('GET', '/membership/plans'), ('GET', '/seo'), ('POST', '/track/visit'), ('GET', '/categories'),
    ('POST', '/commerce/sandbox/webhook'),                                                   # signed with the sandbox secret
    ('POST', '/billing/stripe/webhook'),                                                     # verified Stripe signature
    ('GET', '/health'), ('GET', '/ready'),
}
# Everything served outside /api: media that checks the caller itself (a session or a frame's token), the frames'
# WebSocket (the frame's token), metrics (its own token), the sample works, and the API reference (development only).
ROOT = {'/uploads/{file_name}', '/previews/{file_name}', '/tiles/{file_name}', '/ws/device/{device_id}', '/metrics', '/media',
        '/openapi.json', '/docs', '/docs/oauth2-redirect', '/redoc'}


def guards_of(dependant) -> set:
    found = set()
    for dep in dependant.dependencies:
        name = getattr(dep.call, '__name__', '')
        if name in GUARDS:
            found.add(GUARDS[name])
        found |= guards_of(dep)
    return found


def v1_routes():
    for route in main.app.routes:
        if isinstance(route, APIRoute) and route.path.startswith(V1 + '/'):
            for method in sorted(route.methods - {'HEAD', 'OPTIONS'}):
                yield method, route.path[len(V1):], route


def audience(route) -> str:
    found = guards_of(route.dependant)
    return next((kind for kind in ORDER if kind in found), 'public')


def test_every_route_is_guarded_or_deliberately_public(app_env):
    unclassified, misplaced = [], []
    for method, path, route in v1_routes():
        kind = audience(route)
        if kind == 'public' and (method, path) not in PUBLIC:
            unclassified.append(f'{method} {path}')
        # The three back-office areas are guarded as a whole.
        if path.startswith('/admin/') and kind != 'admin':
            misplaced.append(f'{method} {path} is {kind}, expected admin')
        if path.startswith('/ops/') and kind != 'ops':
            misplaced.append(f'{method} {path} is {kind}, expected ops')
        if path.startswith('/artist/') and kind != 'artist' and (method, path) not in {('POST', '/artist/signup'), ('POST', '/artist/profile')}:
            misplaced.append(f'{method} {path} is {kind}, expected artist')
    assert not unclassified, 'routes open to everyone that nobody listed as public: ' + ', '.join(unclassified)
    assert not misplaced, '; '.join(misplaced)
    listed = {(m, p) for m, p, _ in v1_routes()}
    assert not PUBLIC - listed, f'public list names routes that no longer exist: {sorted(PUBLIC - listed)}'
    # Outside /api/v1 there is only the unversioned alias of the same handlers (/api/...) and the short list above.
    versioned = {route.path[len(V1):] for route in main.app.routes if getattr(route, 'path', '').startswith(V1 + '/')}
    outside = {route.path for route in main.app.routes if not route.path.startswith(V1 + '/')}
    stray = {path for path in outside if path not in ROOT and not (path.startswith('/api/') and path[4:] in versioned)}
    assert not stray, f'routes outside the versioned API that nobody listed: {sorted(stray)}'


def test_media_outside_the_api_checks_the_caller(client, other):
    upload = client.post(f'{V1}/artworks/upload', params={'title_zh': '私人', 'title_en': 'Private', 'creator': 'Me', 'category': 'photography',
                                                         'rights_confirmed': True}, content=photo())
    assert upload.status_code == 201, upload.text
    url = upload.json()['image_url']
    assert client.get(url).status_code == 200
    anonymous = TestClient(main.app)
    assert other.get(url).status_code == 404 and anonymous.get(url).status_code == 404      # another home, or nobody: it does not exist
    assert anonymous.get('/metrics').status_code in (401, 403, 404)


def people(root):
    """One account of each kind, plus one that is both a member and an artist. `root` is the installer."""
    member = TestClient(main.app)
    member.workspace_id = sign_up(member, email='member@example.com', workspace='Member home', name='Member')
    artist = artist_client('artist@example.com', 'Artist')
    dual = TestClient(main.app)
    dual.workspace_id = sign_up(dual, email='dual@example.com', workspace='Dual home', name='Dual')
    assert dual.post(f'{V1}/artist/profile', json={'display_name': 'Dual Studio'}).status_code == 201
    link = root.post(f'{V1}/admin/users', json={'email': 'admin@example.com', 'name': 'Admin', 'kind': 'staff', 'staff_roles': ['admin']}).json()
    admin = TestClient(main.app)
    admin.headers.update(CSRF)
    assert admin.post(f'{V1}/auth/password-reset', json={'token': link['token'], 'password': PASSWORD}).status_code == 200
    anonymous = TestClient(main.app)
    anonymous.headers.update(CSRF)
    return {'anonymous': anonymous, 'member': member, 'artist': artist, 'dual': dual, 'admin': admin}


WHO = {'member': {'member', 'dual'}, 'artist': {'artist', 'dual'}, 'admin': {'admin'}, 'ops': set(),
       'account': {'member', 'artist', 'dual', 'admin'}}
REFUSAL = {'member': 'no_workspace', 'artist': 'artist_profile_required', 'admin': 'staff_role_required', 'ops': 'staff_role_required'}


def test_accounts_are_what_they_are(client):
    accounts = people(client)
    entities = {name: c.get(f'{V1}/auth/status').json()['entities'] for name, c in accounts.items()}
    assert entities == {'anonymous': [], 'member': ['member'], 'artist': ['artist'], 'dual': ['member', 'artist'], 'admin': ['admin']}
    assert accounts['dual'].get(f'{V1}/auth/me').json()['portals'] == ['owner', 'artist']
    me = accounts['admin'].get(f'{V1}/auth/me').json()
    assert me['workspace_id'] is None and me['artist'] is None and me['staff_roles'] == ['admin'] and me['membership'] is None


def test_every_guarded_route_refuses_the_wrong_kind_of_account(client):
    accounts = people(client)
    checked = 0
    for method, path, route in v1_routes():
        kind = audience(route)
        if kind in ('public', 'frame'):
            continue
        url = V1 + re.sub(r'\{[^}]+\}', 'x', path)
        for name, account in accounts.items():
            if name in WHO[kind]:
                continue
            response = account.request(method, url, json={})
            if name == 'anonymous':
                assert response.status_code == 401, f'{method} {path} as {name}: {response.status_code} {response.text[:120]}'
            else:
                assert response.status_code == 403 and response.json()['detail'] == REFUSAL[kind], \
                    f'{method} {path} as {name}: {response.status_code} {response.text[:120]}'
            checked += 1
    assert checked > 400          # all routes x the accounts that must be refused


def test_the_right_kind_of_account_gets_through(client):
    """The other half: reading, the matching account is let in on every route of its area (no 401/403)."""
    accounts = people(client)
    opened = {'member': 0, 'artist': 0, 'admin': 0, 'account': 0}
    for method, path, route in v1_routes():
        kind = audience(route)
        if method != 'GET' or '{' in path or kind not in opened:
            continue
        for name in WHO[kind]:
            response = accounts[name].get(V1 + path)
            assert response.status_code not in (401, 403), f'GET {path} as {name}: {response.status_code} {response.text[:120]}'
            opened[kind] += 1
    assert opened['member'] >= 30 and opened['artist'] >= 10 and opened['admin'] >= 20


def test_a_frames_token_opens_nothing_else(client):
    """A frame authenticates with its own token; that token is not an account."""
    creds = client.post(f'{V1}/devices/register', headers={'X-Bootstrap-Token': main.BOOTSTRAP_TOKEN}, json={'device_sn': 'AF-ISO-1'}).json()
    frame = TestClient(main.app)
    frame.headers.update({**CSRF, 'Authorization': 'Bearer ' + creds['device_token'], 'X-ArtFrame-Device': 'AF-ISO-1'})
    for path in ('/devices', '/artworks', '/membership', '/artist/works', '/admin/overview', '/auth/me'):
        assert frame.get(V1 + path).status_code == 401, path
    assert frame.post(f'{V1}/devices/AF-ISO-1/pairing').status_code == 200            # its one own route
    assert frame.post(f'{V1}/devices/AF-OTHER/pairing').status_code == 401


def test_one_homes_data_is_invisible_to_another(client, other):
    """Members are isolated from each other, not only from artists and administrators."""
    creds = client.post(f'{V1}/devices/register', headers={'X-Bootstrap-Token': main.BOOTSTRAP_TOKEN}, json={'device_sn': 'AF-ISO-2'}).json()
    assert client.post(f'{V1}/devices/pair', json={'pair_code': creds['pair_code'], 'device_name': 'Mine'}).status_code == 200
    renewal = client.post(f'{V1}/membership/renewals', json={'plan_id': 'plan_month'}).json()
    assert other.get(f'{V1}/devices').json() == [] and other.get(f'{V1}/membership').json()['renewals'] == []
    assert other.patch(f'{V1}/devices/AF-ISO-2', json={'name': 'Taken'}).status_code == 404
    assert other.put(f'{V1}/devices/AF-ISO-2/settings', json={'settings': {}}).status_code == 404
    assert other.post(f'{V1}/devices/push', json={'device_id': 'AF-ISO-2', 'artwork_id': 'art_01'}).status_code == 404
    assert other.post(f"{V1}/membership/renewals/{renewal['id']}/cancel").status_code == 404
    assert other.post(f'{V1}/auth/switch-workspace', json={'workspace_id': client.workspace_id}).status_code == 404
