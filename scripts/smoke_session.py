"""Shared sign-in for the live smoke scripts.

Importing this module installs a global urllib opener that keeps the session
cookie and sends the CSRF header, so the scripts' plain `urlopen` calls are
authenticated. `sign_in(api)` then:

1. on an empty installation, runs first-run setup with the smoke account;
2. otherwise logs in with ARTFRAME_SMOKE_EMAIL / ARTFRAME_SMOKE_PASSWORD;
3. if that account does not exist and open signup is enabled (development),
   creates it with its own workspace, so smoke data never mixes with real data.
"""
import json
import os
from http.cookiejar import CookieJar
from urllib.error import HTTPError
from urllib.request import BaseHandler, HTTPCookieProcessor, Request, build_opener, install_opener

EMAIL = os.getenv('ARTFRAME_SMOKE_EMAIL', 'smoke@example.com')
PASSWORD = os.getenv('ARTFRAME_SMOKE_PASSWORD', 'artframe smoke check 2026')
SETUP_TOKEN = os.getenv('ARTFRAME_SETUP_TOKEN', '')
JAR = CookieJar()


class CsrfHeader(BaseHandler):
    def http_request(self, req):
        req.add_unredirected_header('X-ArtFrame-CSRF', '1')
        return req

    https_request = http_request


install_opener(build_opener(HTTPCookieProcessor(JAR), CsrfHeader()))
OPENER_INSTALLED = True


def _post(url, body):
    from urllib.request import urlopen
    req = Request(url, data=json.dumps(body).encode(), headers={'Content-Type': 'application/json'})
    with urlopen(req, timeout=10) as response:
        return json.load(response)


def _get(url):
    from urllib.request import urlopen
    with urlopen(url, timeout=10) as response:
        return json.load(response)


def sign_in(api):
    status = _get(api + '/api/auth/status')
    account = {'email': EMAIL, 'name': 'Smoke check', 'password': PASSWORD, 'workspace_name': 'Smoke checks', 'setup_token': SETUP_TOKEN}
    if status['needs_setup']:
        _post(api + '/api/auth/setup', account)
        return 'setup'
    try:
        _post(api + '/api/auth/login', {'email': EMAIL, 'password': PASSWORD})
        return 'login'
    except HTTPError as exc:
        if exc.code != 401 or not status.get('open_signup'):
            raise SystemExit(f'Smoke sign-in failed ({exc.code}). Set ARTFRAME_SMOKE_EMAIL and ARTFRAME_SMOKE_PASSWORD '
                             'to an existing account, or enable ARTFRAME_OPEN_SIGNUP for a dedicated smoke workspace.')
    _post(api + '/api/auth/setup', account)
    return 'signup'
