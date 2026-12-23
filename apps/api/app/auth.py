"""Accounts, workspaces, roles, sessions, invitations and the audit log (task D1).

- Session: random 256-bit token in an HttpOnly cookie; only its SHA-256 is stored.
- CSRF: every cookie-authenticated unsafe request must carry `X-ArtFrame-CSRF: 1`.
  A custom header cannot be sent cross-site without a CORS preflight, which this API never allows.
- Roles: viewer < editor < admin < owner. Every workspace keeps at least one owner.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import re
import secrets
import threading
import time
from collections import defaultdict, deque
from dataclasses import dataclass
from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field

from . import db
from . import config
from . import regions

router = APIRouter(tags=['Accounts'])
COOKIE = 'af_session'
CSRF_HEADER = 'x-artframe-csrf'
ROLES = {'viewer': 0, 'editor': 1, 'admin': 2, 'owner': 3}
Role = Literal['viewer', 'editor', 'admin', 'owner']
InviteRole = Literal['viewer', 'editor', 'admin']
STAFF_ROLES = ('admin', 'ops')
StaffRole = Literal['admin', 'ops']
UiMode = Literal['auto', 'simple', 'full']
SIMPLE_MAX_DEVICES = 3
INVITE_TTL = 7 * 86400
EMAIL = re.compile(r'^[^@\s]{1,64}@[^@\s]{1,190}\.[^@\s]{2,}$')


# ---------------------------------------------------------------- passwords

def iterations() -> int:
    return int(os.getenv('ARTFRAME_PBKDF2_ITERATIONS', '600000'))


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    rounds = iterations()
    digest = hashlib.pbkdf2_hmac('sha256', password.encode(), salt, rounds)
    return f'pbkdf2_sha256${rounds}${base64.b64encode(salt).decode()}${base64.b64encode(digest).decode()}'


def verify_password(password: str, stored: str) -> bool:
    try:
        scheme, rounds, salt, expected = stored.split('$')
        if scheme != 'pbkdf2_sha256':
            return False
        digest = hashlib.pbkdf2_hmac('sha256', password.encode(), base64.b64decode(salt), int(rounds))
        return hmac.compare_digest(digest, base64.b64decode(expected))
    except (ValueError, TypeError):
        return False


DUMMY_HASH = None


def burn_time(password: str) -> None:
    """Equalize timing for unknown accounts."""
    global DUMMY_HASH
    if DUMMY_HASH is None:
        DUMMY_HASH = hash_password('not-a-real-password')
    verify_password(password, DUMMY_HASH)


# ---------------------------------------------------------------- rate limiting

class RateLimiter:
    """In-process sliding window. The API runs as one process (see deployment docs)."""

    def __init__(self):
        self.events = defaultdict(deque)
        self.lock = threading.Lock()

    def hit(self, key: str, limit: int, window: float) -> None:
        now = time.monotonic()
        with self.lock:
            queue = self.events[key]
            while queue and queue[0] <= now - window:
                queue.popleft()
            if len(queue) >= limit:
                raise HTTPException(429, 'rate_limited')
            queue.append(now)

    def reset(self, key: str) -> None:
        with self.lock:
            self.events.pop(key, None)

    def clear(self) -> None:
        with self.lock:
            self.events.clear()


limiter = RateLimiter()


def client_ip(request) -> str:
    hops = config.settings.trusted_proxies
    forwarded = request.headers.get('x-forwarded-for', '')
    if hops and forwarded:
        parts = [p.strip() for p in forwarded.split(',') if p.strip()]
        if len(parts) >= hops:
            return parts[-hops][:64]
    return (request.client.host if request.client else '')[:64]


# ---------------------------------------------------------------- context

@dataclass
class Ctx:
    user_id: str
    email: str
    name: str
    workspace_id: str
    role: str
    session_hash: str
    ip: str

    def at_least(self, role: str) -> bool:
        return ROLES[self.role] >= ROLES[role]


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def audit(conn, workspace_id: Optional[str], user_id: Optional[str], action: str, target: str = '', detail: Optional[dict] = None, ip: str = '') -> None:
    conn.execute('INSERT INTO audit_log(id,workspace_id,user_id,action,target,detail,ip,created_at) VALUES(?,?,?,?,?,?,?,?)',
                 ('au_' + secrets.token_hex(12), workspace_id, user_id, action, str(target)[:200],
                  json.dumps(detail or {}, ensure_ascii=False)[:2000], ip, time.time()))


def record(ctx: Ctx, action: str, target: str = '', detail: Optional[dict] = None, conn=None) -> None:
    if conn is not None:
        audit(conn, ctx.workspace_id, ctx.user_id, action, target, detail, ctx.ip)
        return
    with db.connect() as own:
        audit(own, ctx.workspace_id, ctx.user_id, action, target, detail, ctx.ip)


def check_csrf(request: Request) -> None:
    if request.method not in ('GET', 'HEAD', 'OPTIONS') and request.headers.get(CSRF_HEADER) != '1':
        raise HTTPException(403, 'csrf_header_required')


def load_session(request: Request) -> Optional[Ctx]:
    token = request.cookies.get(COOKIE)
    if not token or len(token) > 128:
        return None
    hashed, now = token_hash(token), time.time()
    with db.connect() as conn:
        row = conn.execute('''SELECT s.token_hash, s.workspace_id, s.last_seen_at, u.id AS user_id, u.email, u.name, m.role
                              FROM sessions s JOIN users u ON u.id=s.user_id
                              LEFT JOIN memberships m ON m.user_id=u.id AND m.workspace_id=s.workspace_id
                              WHERE s.token_hash=? AND s.expires_at>? AND u.disabled=0''', (hashed, now)).fetchone()
        if not row:
            return None
        workspace_id, role = row['workspace_id'], row['role']
        if not role:
            # Removed from the session's workspace: fall back to any remaining membership.
            other = conn.execute('SELECT workspace_id, role FROM memberships WHERE user_id=? ORDER BY created_at LIMIT 1', (row['user_id'],)).fetchone()
            workspace_id, role = (other['workspace_id'], other['role']) if other else ('', '')
            conn.execute('UPDATE sessions SET workspace_id=? WHERE token_hash=?', (workspace_id or None, hashed))
        if now - row['last_seen_at'] > 300:
            conn.execute('UPDATE sessions SET last_seen_at=? WHERE token_hash=?', (now, hashed))
    return Ctx(row['user_id'], row['email'], row['name'], workspace_id or '', role or '', hashed, client_ip(request))


def authenticated(request: Request) -> Ctx:
    ctx = load_session(request)
    if not ctx:
        raise HTTPException(401, 'not_authenticated')
    check_csrf(request)
    return ctx


def require(role: str):
    def dependency(ctx: Ctx = Depends(authenticated)) -> Ctx:
        if not ctx.workspace_id:
            raise HTTPException(403, 'no_workspace')
        if not ctx.at_least(role):
            raise HTTPException(403, 'insufficient_role')
        return ctx
    dependency.__name__ = f'require_{role}'
    return dependency


viewer, editor, admin, owner = (require(r) for r in ('viewer', 'editor', 'admin', 'owner'))


def staff_roles(conn, user_id: str) -> list:
    return sorted(r['role'] for r in conn.execute('SELECT role FROM staff_roles WHERE user_id=?', (user_id,)))


def staff(role: str):
    """Platform staff (not a workspace role): 'admin' runs the website day to day, 'ops' keeps it running."""
    def dependency(ctx: Ctx = Depends(authenticated)) -> Ctx:
        with db.connect() as conn:
            if role not in staff_roles(conn, ctx.user_id):
                raise HTTPException(403, 'staff_role_required')
        return ctx
    dependency.__name__ = f'staff_{role}'
    return dependency


platform_admin, platform_ops = staff('admin'), staff('ops')


def platform_record(ctx: Ctx, action: str, target: str = '', detail: Optional[dict] = None, conn=None) -> None:
    """Audit entry for a platform-level action (no workspace)."""
    if conn is not None:
        audit(conn, None, ctx.user_id, action, target, detail, ctx.ip)
        return
    with db.connect() as own:
        audit(own, None, ctx.user_id, action, target, detail, ctx.ip)


# ---------------------------------------------------------------- sessions

def start_session(conn, response: Response, request: Request, user_id: str, workspace_id: Optional[str]) -> None:
    token, now = secrets.token_urlsafe(32), time.time()
    days = config.settings.session_days
    conn.execute('INSERT INTO sessions(token_hash,user_id,workspace_id,created_at,expires_at,last_seen_at,ip,user_agent) VALUES(?,?,?,?,?,?,?,?)',
                 (token_hash(token), user_id, workspace_id, now, now + days * 86400, now, client_ip(request),
                  request.headers.get('user-agent', '')[:200]))
    conn.execute('DELETE FROM sessions WHERE user_id=? AND expires_at<?', (user_id, now))
    response.set_cookie(COOKIE, token, max_age=days * 86400, httponly=True, samesite='lax',
                        secure=config.settings.cookie_secure, path='/')


def end_previous_session(conn, request: Request) -> None:
    """Signing in or up as someone else on this browser (the two websites share the cookie) ends the session it replaces."""
    previous = request.cookies.get(COOKIE)
    if previous and len(previous) <= 128:
        conn.execute('DELETE FROM sessions WHERE token_hash=?', (token_hash(previous),))


def end_session(response: Response) -> None:
    response.delete_cookie(COOKIE, path='/', httponly=True, samesite='lax', secure=config.settings.cookie_secure)


def normalize_email(email: str) -> str:
    email = email.strip().lower()
    if not EMAIL.fullmatch(email):
        raise HTTPException(422, 'invalid_email')
    return email


def check_password_strength(password: str) -> None:
    if len(password) < 10 or len(password) > 200 or password.isdigit() or password.isalpha() and password.islower():
        raise HTTPException(422, 'weak_password')


def create_user(conn, email: str, name: str, password: str, country: str = '', locale: str = '') -> str:
    """`country` and `locale`: where the person said they are and the language they signed up in (see regions.py)."""
    user_id, now = 'usr_' + secrets.token_hex(12), time.time()
    try:
        conn.execute('INSERT INTO users(id,email,name,password_hash,created_at,password_changed_at,country,locale) VALUES(?,?,?,?,?,?,?,?)',
                     (user_id, email, name.strip(), hash_password(password), now, now, regions.clean_country(country),
                      locale if locale in regions.LOCALES else ''))
    except db.IntegrityError:
        raise HTTPException(409, 'email_taken')
    return user_id


TEST_DOMAIN = 'artframe.test'  # reserved top-level domain: the accounts created by `python -m app.demo` (see demo.py)


def is_test_account(email: str) -> bool:
    return email.endswith('@' + TEST_DOMAIN)


def test_accounts(conn) -> Optional[dict]:
    """Development only: the seeded test accounts, so the sign-in page can offer them with one click. The password is
    included only while it is the published default (ARTFRAME_TEST_PASSWORD keeps it private). Never in production."""
    if config.settings.production:
        return None
    from . import demo
    found = demo.existing(conn)
    if not found:
        return None
    return {'accounts': [{'kind': key, 'email': email, 'name': name} for key, (email, name) in demo.ACCOUNTS.items() if key in found],
            'password': demo.PASSWORD_DEFAULT if demo.password() == demo.PASSWORD_DEFAULT else ''}


def attribute(conn, user_id: str, request: Request) -> None:
    """Remember the marketing campaign a new account arrived through (see growth.py)."""
    from . import growth
    code = growth.ref_of(conn, request)
    if code:
        conn.execute('UPDATE users SET ref_code=? WHERE id=?', (code, user_id))


def create_workspace(conn, name: str, owner_id: str) -> str:
    workspace_id, now = 'ws_' + secrets.token_hex(12), time.time()
    conn.execute("INSERT INTO workspaces(id,name,created_at,revenue_rules) VALUES(?,?,?,'v3')", (workspace_id, name.strip(), now))
    conn.execute("INSERT INTO memberships(workspace_id,user_id,role,created_at) VALUES(?,?,'owner',?)", (workspace_id, owner_id, now))
    return workspace_id


def adopt_legacy_data(conn, workspace_id: str) -> None:
    """The first workspace on a database from the single-workspace MVP takes over its rows."""
    from .migrations import TENANT_TABLES
    for table in TENANT_TABLES:
        if table == 'artworks':
            conn.execute("UPDATE artworks SET workspace_id=? WHERE workspace_id IS NULL AND source<>'demo' AND artist_user_id IS NULL", (workspace_id,))
            conn.execute('''INSERT INTO artwork_favorites(workspace_id,artwork_id,created_at)
                            SELECT ?,id,? FROM artworks WHERE is_favorite=1 ON CONFLICT DO NOTHING''', (workspace_id, time.time()))
        elif table == 'devices':
            conn.execute('UPDATE devices SET workspace_id=? WHERE workspace_id IS NULL AND is_bound=1', (workspace_id,))
        else:
            conn.execute(f'UPDATE {table} SET workspace_id=? WHERE workspace_id IS NULL', (workspace_id,))
    # The MVP commerce sandbox used the fixed buyers 'workspace' and 'guest'.
    if 'commerce_orders' in conn.tables():
        for legacy, current in (('workspace', workspace_id), ('guest', f'{workspace_id}:guest')):
            for table in ('commerce_orders', 'commerce_subscriptions', 'commerce_seats', 'commerce_grants', 'commerce_allowances'):
                conn.execute(f'UPDATE {table} SET buyer=? WHERE buyer=?', (current, legacy))
            for kind in ('wallet', 'royalty'):
                conn.execute('UPDATE commerce_entries SET account=? WHERE account=?', (f'{kind}:{current}', f'{kind}:{legacy}'))
    rows = conn.execute("SELECT name FROM media_files").fetchall()
    known = {r['name'] for r in rows}
    from . import main
    studio_dir = main.MEDIA_DIR / 'studio'
    if studio_dir.is_dir():
        for path in studio_dir.glob('*.jpg'):
            if path.name not in known:
                conn.execute("INSERT INTO media_files(name,workspace_id,kind,created_at) VALUES(?,?,'studio',?) ON CONFLICT DO NOTHING",
                             (path.name, workspace_id, time.time()))


# ---------------------------------------------------------------- requests

class SetupRequest(BaseModel):
    email: str = Field(min_length=3, max_length=254)
    name: str = Field(min_length=1, max_length=80)
    password: str = Field(min_length=1, max_length=200)
    workspace_name: str = Field(min_length=1, max_length=80)
    setup_token: str = Field(default='', max_length=200)
    # A new frame's pairing code: creates the account with that frame in its home (allowed even when open sign-up is off).
    pair_code: Optional[str] = Field(default=None, pattern=r'^\d{6}$')
    device_name: str = Field(default='', max_length=80)
    # Where the person is (ISO country code) and the language they signed up in: decides the currency amounts are shown in.
    country: str = Field(default='', max_length=2)
    locale: str = Field(default='', max_length=5)


class LoginRequest(BaseModel):
    email: str = Field(min_length=3, max_length=254)
    password: str = Field(min_length=1, max_length=200)


class SwitchRequest(BaseModel):
    workspace_id: str


class InviteRequest(BaseModel):
    email: str = Field(min_length=3, max_length=254)
    role: InviteRole = 'editor'


class AcceptRequest(BaseModel):
    token: str = Field(min_length=20, max_length=128)
    name: str = Field(default='', max_length=80)
    password: str = Field(default='', max_length=200)
    country: str = Field(default='', max_length=2)
    locale: str = Field(default='', max_length=5)


class RoleRequest(BaseModel):
    role: Role


class PasswordRequest(BaseModel):
    current_password: str = Field(min_length=1, max_length=200)
    new_password: str = Field(min_length=1, max_length=200)


class WorkspaceRequest(BaseModel):
    name: str = Field(min_length=1, max_length=80)


class HomeRequest(WorkspaceRequest):
    """A new home (workspace) for the signed-in account, optionally claiming a new frame by its pairing code."""
    pair_code: Optional[str] = Field(default=None, pattern=r'^\d{6}$')
    device_name: str = Field(default='', max_length=80)


# ---------------------------------------------------------------- frame codes
# A new frame shows a 6-digit code. Owning one is what the website's member area is for, so a valid code also lets
# someone create their account or home when open sign-up is off. Same limits as pairing in My frames.

def limit_pairing(ip: str) -> None:
    limiter.hit('pair-ip:' + ip, 20, 600)
    limiter.hit('pair-global', 300, 600)


def pending_device(conn, code: str):
    return conn.execute('SELECT id, model, activated_at FROM devices WHERE pair_hash=? AND is_bound=0 AND pair_expires>?',
                        (hashlib.sha256(code.encode()).hexdigest(), time.time())).fetchone()


def space_binding_blocked(conn, workspace_id: str) -> bool:
    """A paused or ended managed space cannot take new screens."""
    row = conn.execute('SELECT status FROM spaces WHERE workspace_id=? ORDER BY created_at DESC LIMIT 1',
                       (workspace_id,)).fetchone()
    return bool(row and row['status'] in ('paused', 'ended'))


def screen_limit_reached(conn, workspace_id: str) -> bool:
    """A managed space has a provisioned screen limit (1-3); bound devices and browser frames both count."""
    row = conn.execute('SELECT screen_limit FROM spaces WHERE workspace_id=? ORDER BY created_at DESC LIMIT 1',
                       (workspace_id,)).fetchone()
    if not row:
        return False
    limit = max(1, min(3, int(row['screen_limit'] or 3)))
    used = int(conn.execute('SELECT COUNT(*) FROM devices WHERE workspace_id=? AND is_bound=1', (workspace_id,)).fetchone()[0])
    return used >= limit


def claim_device(conn, device, workspace_id: str, name: str, user_id: str, ip: str) -> bool:
    """Activate a frame in a home. Returns True when this started (or refreshed) the home's membership: the first
    activation of a hardware frame includes a membership period (see membership.py)."""
    from . import membership
    if space_binding_blocked(conn, workspace_id):
        raise HTTPException(409, 'space_unavailable')
    if screen_limit_reached(conn, workspace_id):
        raise HTTPException(409, 'screen_limit_reached')
    name = name.strip() or (device['model'] or 'Miowl')
    conn.execute('UPDATE devices SET is_bound=1,workspace_id=?,name=?,pair_hash=NULL,pair_expires=NULL WHERE id=? AND is_bound=0',
                 (workspace_id, name[:80], device['id']))
    audit(conn, workspace_id, user_id, 'device.paired', device['id'], {'name': name[:80]}, ip)
    return membership.on_activation(conn, device, workspace_id, user_id, ip)


def workspace_experience(conn, workspace_id: str) -> dict:
    """Owner console view: 'simple' for a household-sized workspace, 'full' once it grows (or when chosen)."""
    row = conn.execute('SELECT ui_mode FROM workspaces WHERE id=?', (workspace_id,)).fetchone()
    mode = row['ui_mode'] if row else 'auto'
    if mode in ('simple', 'full'):
        return {'ui_mode': mode, 'experience': mode}
    devices, = conn.execute('SELECT COUNT(*) FROM devices WHERE workspace_id=? AND is_bound=1', (workspace_id,)).fetchone()
    members, = conn.execute('SELECT COUNT(*) FROM memberships WHERE workspace_id=?', (workspace_id,)).fetchone()
    return {'ui_mode': 'auto', 'experience': 'simple' if devices <= SIMPLE_MAX_DEVICES and members <= 1 else 'full'}


def portals_of(has_home: bool, is_artist: bool, roles) -> list:
    return (['owner'] if has_home else []) + (['artist'] if is_artist else []) + [r for r in ('admin', 'ops') if r in roles]


ENTITIES = ('member', 'artist', 'admin')


def entities_of(portals: list) -> list:
    """Who an account is on the platform, from the areas it can open: a member (it has a home for frames), an artist
    (it has an artist profile), an administrator (it holds a staff role). One account can be several."""
    found = {'member' if p == 'owner' else 'admin' if p in STAFF_ROLES else p for p in portals}
    return [e for e in ENTITIES if e in found]


def me_payload(conn, ctx: Ctx) -> dict:
    workspaces = [dict(r) for r in conn.execute('''SELECT w.id, w.name, m.role FROM memberships m JOIN workspaces w ON w.id=m.workspace_id
                                                   WHERE m.user_id=? ORDER BY w.created_at''', (ctx.user_id,))]
    roles = staff_roles(conn, ctx.user_id)
    profile = conn.execute('SELECT display_name, bio, website, status, status_note FROM artist_profiles WHERE user_id=?', (ctx.user_id,)).fetchone()
    portals = portals_of(bool(workspaces), bool(profile), roles)
    from . import agreements, membership, spaces
    person = conn.execute('SELECT country, locale FROM users WHERE id=?', (ctx.user_id,)).fetchone()
    return {'user': {'id': ctx.user_id, 'email': ctx.email, 'name': ctx.name, 'country': person['country'], 'locale': person['locale']},
            # The currency this person reads amounts in, and its reference rate against CNY (1 = shown in CNY).
            'money': regions.display(person['country']),
            'workspace_id': ctx.workspace_id or None, 'role': ctx.role or None, 'workspaces': workspaces,
            'workspace': workspace_experience(conn, ctx.workspace_id) if ctx.workspace_id else None,
            'membership': membership.summary(conn, ctx.workspace_id) if ctx.workspace_id else None,
            'space': spaces.workspace_space(conn, ctx.workspace_id) if ctx.workspace_id else None,
            'staff_roles': roles, 'artist': {**dict(profile), 'agreement': agreements.status(conn, ctx.user_id)} if profile else None,
            'portals': portals, 'entities': entities_of(portals)}


@router.get('/auth/status')
def auth_status(request: Request):
    """Public: tells the console whether to show setup, login or the app."""
    ctx = load_session(request)
    with db.connect() as conn:
        has_users = bool(conn.execute('SELECT 1 FROM users LIMIT 1').fetchone())
        # Which areas this account can open, so the website shows "My frames" only to people who have frames.
        portals = portals_of(bool(conn.execute('SELECT 1 FROM memberships WHERE user_id=? LIMIT 1', (ctx.user_id,)).fetchone()),
                             bool(conn.execute('SELECT 1 FROM artist_profiles WHERE user_id=?', (ctx.user_id,)).fetchone()),
                             staff_roles(conn, ctx.user_id)) if ctx else []
        testers = test_accounts(conn)
    return {'needs_setup': not has_users, 'authenticated': bool(ctx), 'portals': portals, 'entities': entities_of(portals),
            'open_signup': config.settings.open_signup,
            'setup_token_required': bool(config.settings.setup_token) or config.settings.production,
            'features': {'commerce_sandbox': config.settings.commerce_sandbox, 'artist_signup': config.settings.artist_signup,
                         # The simulated frame is a development tool: a deployed site pairs real frames only.
                         'local_player': not config.settings.production},
            'support_email': config.stored('support_email') or '', 'test_accounts': testers,
            'legal': config.settings.legal_profile,
            'pricing': {'space': config.settings.space_pricing, 'north_america': config.settings.north_america_pricing},
            'countries': regions.COUNTRIES, 'currencies': regions.CURRENCY, 'fx_rates': config.settings.fx_rates}


@router.post('/auth/setup', status_code=201)
def setup(req: SetupRequest, request: Request, response: Response):
    """First owner on an empty installation, or a new workspace when open signup is enabled."""
    check_csrf(request)
    ip = client_ip(request)
    limiter.hit('setup:' + ip, 10, 3600)
    email = normalize_email(req.email)
    check_password_strength(req.password)
    if not req.name.strip() or not req.workspace_name.strip():
        raise HTTPException(422, 'name_required')
    if req.pair_code:
        limit_pairing(ip)
    with db.connect() as conn:
        conn.begin_immediate()
        # Checked before anything is created, so a wrong code never leaves an account behind.
        device = pending_device(conn, req.pair_code) if req.pair_code else None
        if req.pair_code and not device:
            raise HTTPException(404, 'invalid_or_expired_pair_code')
        first = not conn.execute('SELECT 1 FROM users LIMIT 1').fetchone()
        if first:
            expected = config.settings.setup_token
            if config.settings.production and not expected:
                raise HTTPException(403, 'setup_token_not_configured')
            if expected and not hmac.compare_digest(req.setup_token.encode(), expected.encode()):
                raise HTTPException(403, 'invalid_setup_token')
        elif not config.settings.open_signup and not device:
            raise HTTPException(403, 'signup_closed')
        user_id = create_user(conn, email, req.name, req.password, req.country, req.locale)
        attribute(conn, user_id, request)
        workspace_id = create_workspace(conn, req.workspace_name, user_id)
        member = claim_device(conn, device, workspace_id, req.device_name, user_id, ip) if device else False
        if first:
            adopt_legacy_data(conn, workspace_id)
            for role in STAFF_ROLES:  # the installer administers and operates the platform
                conn.execute('INSERT INTO staff_roles(user_id,role,granted_at) VALUES(?,?,?)', (user_id, role, time.time()))
        audit(conn, workspace_id, user_id, 'auth.setup' if first else 'auth.signup', email, {'frame': device['id']} if device else None, ip=ip)
        end_previous_session(conn, request)
        start_session(conn, response, request, user_id, workspace_id)
    return {'status': 'created', 'workspace_id': workspace_id, 'device_id': device['id'] if device else None, 'membership_started': member}


@router.post('/auth/login')
def login(req: LoginRequest, request: Request, response: Response):
    check_csrf(request)
    email = req.email.strip().lower()
    ip = client_ip(request)
    limiter.hit('login-ip:' + ip, 30, 900)
    limiter.hit('login:' + email, 10, 900)
    with db.connect() as conn:
        user = conn.execute('SELECT * FROM users WHERE email=?', (email,)).fetchone()
        if user and is_test_account(email) and config.settings.production:
            user = None  # seeded test accounts have a published password: they never sign in on a production installation
        if not user:
            burn_time(req.password)
        if not user or user['disabled'] or not verify_password(req.password, user['password_hash']):
            audit(conn, None, user['id'] if user else None, 'auth.login_failed', email, ip=ip)
            raise HTTPException(401, 'invalid_credentials')
        membership = conn.execute('SELECT workspace_id FROM memberships WHERE user_id=? ORDER BY created_at LIMIT 1', (user['id'],)).fetchone()
        workspace_id = membership['workspace_id'] if membership else None
        audit(conn, workspace_id, user['id'], 'auth.login', email, ip=ip)
        end_previous_session(conn, request)
        start_session(conn, response, request, user['id'], workspace_id)
    limiter.reset('login:' + email)
    return {'status': 'ok'}


@router.post('/auth/logout')
def logout(request: Request, response: Response, ctx: Ctx = Depends(authenticated)):
    with db.connect() as conn:
        conn.execute('DELETE FROM sessions WHERE token_hash=?', (ctx.session_hash,))
        audit(conn, ctx.workspace_id or None, ctx.user_id, 'auth.logout', ip=ctx.ip)
    end_session(response)
    return {'status': 'ok'}


@router.get('/auth/me')
def me(ctx: Ctx = Depends(authenticated)):
    with db.connect() as conn:
        return me_payload(conn, ctx)


class RegionRequest(BaseModel):
    country: str = Field(min_length=2, max_length=2)
    locale: str = Field(default='', max_length=5)


@router.put('/auth/region')
def set_region(req: RegionRequest, ctx: Ctx = Depends(authenticated)):
    """Change the country or region of the account (and with it the currency amounts are shown in) and its language."""
    country = regions.clean_country(req.country)
    if not country:
        raise HTTPException(422, 'invalid_country')
    with db.connect() as conn:
        conn.execute('UPDATE users SET country=?, locale=CASE WHEN ?<>\'\' THEN ? ELSE locale END WHERE id=?',
                     (country, req.locale if req.locale in regions.LOCALES else '', req.locale, ctx.user_id))
        audit(conn, ctx.workspace_id or None, ctx.user_id, 'auth.region_updated', country, ip=ctx.ip)
        return me_payload(conn, ctx)


@router.post('/auth/switch-workspace')
def switch_workspace(req: SwitchRequest, ctx: Ctx = Depends(authenticated)):
    with db.connect() as conn:
        if not conn.execute('SELECT 1 FROM memberships WHERE user_id=? AND workspace_id=?', (ctx.user_id, req.workspace_id)).fetchone():
            raise HTTPException(404, 'workspace_not_found')
        conn.execute('UPDATE sessions SET workspace_id=? WHERE token_hash=?', (req.workspace_id, ctx.session_hash))
    return {'status': 'ok'}


@router.post('/auth/password')
def change_password(req: PasswordRequest, request: Request, response: Response, ctx: Ctx = Depends(authenticated)):
    limiter.hit('password:' + ctx.user_id, 10, 900)
    check_password_strength(req.new_password)
    with db.connect() as conn:
        user = conn.execute('SELECT password_hash FROM users WHERE id=?', (ctx.user_id,)).fetchone()
        if not verify_password(req.current_password, user['password_hash']):
            raise HTTPException(401, 'invalid_credentials')
        conn.execute('UPDATE users SET password_hash=?,password_changed_at=? WHERE id=?', (hash_password(req.new_password), time.time(), ctx.user_id))
        # Sign out every other session.
        conn.execute('DELETE FROM sessions WHERE user_id=? AND token_hash<>?', (ctx.user_id, ctx.session_hash))
        audit(conn, ctx.workspace_id or None, ctx.user_id, 'auth.password_changed', ip=ctx.ip)
    return {'status': 'ok'}


# ---------------------------------------------------------------- password reset / account setup links
#
# There is no outgoing e-mail: a website administrator creates a one-time link (Website admin > Users)
# and hands it to the person. Only the token's SHA-256 is stored; using it ends every other session.

RESET_TTL = 24 * 3600
SETUP_TTL = 7 * 86400


class ResetRequest(BaseModel):
    token: str = Field(min_length=20, max_length=128)
    password: str = Field(min_length=1, max_length=200)


def issue_reset_link(conn, user_id: str, created_by: Optional[str], purpose: Literal['reset', 'setup'] = 'reset') -> dict:
    """New one-time token for `user_id`; any earlier unused link stops working."""
    token, now = secrets.token_urlsafe(32), time.time()
    expires = now + (SETUP_TTL if purpose == 'setup' else RESET_TTL)
    conn.execute('UPDATE password_resets SET used_at=? WHERE user_id=? AND used_at IS NULL', (now, user_id))
    conn.execute('INSERT INTO password_resets(token_hash,user_id,purpose,created_by,created_at,expires_at) VALUES(?,?,?,?,?,?)',
                 (token_hash(token), user_id, purpose, created_by, now, expires))
    return {'token': token, 'purpose': purpose, 'expires_at': expires}


def valid_reset(conn, token: str):
    return conn.execute("""SELECT r.token_hash, r.user_id, r.purpose, u.email, u.name FROM password_resets r JOIN users u ON u.id=r.user_id
                           WHERE r.token_hash=? AND r.used_at IS NULL AND r.expires_at>? AND u.disabled=0""",
                        (token_hash(token), time.time())).fetchone()


@router.get('/auth/password-reset/{token}')
def reset_preview(token: str, request: Request):
    """Public: which account a reset or setup link belongs to."""
    limiter.hit('reset-preview:' + client_ip(request), 60, 3600)
    with db.connect() as conn:
        row = valid_reset(conn, token)
    if not row:
        raise HTTPException(404, 'reset_link_invalid')
    return {'email': row['email'], 'name': row['name'], 'purpose': row['purpose']}


@router.post('/auth/password-reset')
def reset_password(req: ResetRequest, request: Request, response: Response):
    """Set a new password with a one-time link, sign out everywhere else and sign in here."""
    check_csrf(request)
    ip = client_ip(request)
    limiter.hit('reset:' + ip, 20, 3600)
    check_password_strength(req.password)
    with db.connect() as conn:
        conn.begin_immediate()
        row = valid_reset(conn, req.token)
        if not row:
            raise HTTPException(404, 'reset_link_invalid')
        now = time.time()
        conn.execute('UPDATE users SET password_hash=?,password_changed_at=? WHERE id=?', (hash_password(req.password), now, row['user_id']))
        conn.execute('UPDATE password_resets SET used_at=? WHERE token_hash=?', (now, row['token_hash']))
        conn.execute('DELETE FROM sessions WHERE user_id=?', (row['user_id'],))
        membership = conn.execute('SELECT workspace_id FROM memberships WHERE user_id=? ORDER BY created_at LIMIT 1', (row['user_id'],)).fetchone()
        workspace_id = membership['workspace_id'] if membership else None
        action = 'auth.password_reset' if row['purpose'] == 'reset' else 'auth.account_setup'
        audit(conn, workspace_id, row['user_id'], action, row['email'], ip=ip)
        start_session(conn, response, request, row['user_id'], workspace_id)
    return {'status': 'ok'}


@router.post('/workspaces', status_code=201)
def new_workspace(req: HomeRequest, ctx: Ctx = Depends(authenticated)):
    """A new home for the signed-in account. Needs open sign-up, or the pairing code of a new frame to put in it."""
    if not config.settings.open_signup and not req.pair_code:
        raise HTTPException(403, 'signup_closed')
    if not req.name.strip():
        raise HTTPException(422, 'name_required')
    if req.pair_code:
        limit_pairing(ctx.ip)
    with db.connect() as conn:
        conn.begin_immediate()
        device = pending_device(conn, req.pair_code) if req.pair_code else None
        if req.pair_code and not device:
            raise HTTPException(404, 'invalid_or_expired_pair_code')
        workspace_id = create_workspace(conn, req.name, ctx.user_id)
        conn.execute('UPDATE sessions SET workspace_id=? WHERE token_hash=?', (workspace_id, ctx.session_hash))
        audit(conn, workspace_id, ctx.user_id, 'workspace.created', req.name.strip(), ip=ctx.ip)
        member = claim_device(conn, device, workspace_id, req.device_name, ctx.user_id, ctx.ip) if device else False
    return {'id': workspace_id, 'device_id': device['id'] if device else None, 'membership_started': member}


@router.patch('/workspace')
def rename_workspace(req: WorkspaceRequest, ctx: Ctx = Depends(owner)):
    if not req.name.strip():
        raise HTTPException(422, 'name_required')
    with db.connect() as conn:
        conn.execute('UPDATE workspaces SET name=? WHERE id=?', (req.name.strip(), ctx.workspace_id))
        record(ctx, 'workspace.renamed', req.name.strip(), conn=conn)
    return {'status': 'ok'}


class UiModeRequest(BaseModel):
    ui_mode: UiMode


@router.put('/workspace/ui-mode')
def set_ui_mode(req: UiModeRequest, ctx: Ctx = Depends(admin)):
    with db.connect() as conn:
        conn.execute('UPDATE workspaces SET ui_mode=? WHERE id=?', (req.ui_mode, ctx.workspace_id))
        record(ctx, 'workspace.ui_mode', req.ui_mode, conn=conn)
        return workspace_experience(conn, ctx.workspace_id)


# ---------------------------------------------------------------- members & invitations

@router.get('/workspace/members')
def members(ctx: Ctx = Depends(viewer)):
    with db.connect() as conn:
        people = [dict(r) for r in conn.execute('''SELECT u.id, u.email, u.name, m.role, m.created_at FROM memberships m JOIN users u ON u.id=m.user_id
                                                   WHERE m.workspace_id=? ORDER BY m.created_at''', (ctx.workspace_id,))]
        invites = []
        if ctx.at_least('admin'):
            invites = [dict(r) for r in conn.execute('''SELECT id, email, role, created_at, expires_at FROM invitations
                                                        WHERE workspace_id=? AND accepted_at IS NULL AND revoked_at IS NULL AND expires_at>?
                                                        ORDER BY created_at DESC''', (ctx.workspace_id, time.time()))]
    return {'members': people, 'invitations': invites}


@router.post('/workspace/invitations', status_code=201)
def invite(req: InviteRequest, ctx: Ctx = Depends(admin)):
    email = normalize_email(req.email)
    limiter.hit('invite:' + ctx.workspace_id, 50, 86400)
    token, now = secrets.token_urlsafe(32), time.time()
    with db.connect() as conn:
        if conn.execute('''SELECT 1 FROM memberships m JOIN users u ON u.id=m.user_id WHERE m.workspace_id=? AND u.email=?''', (ctx.workspace_id, email)).fetchone():
            raise HTTPException(409, 'already_member')
        conn.execute("UPDATE invitations SET revoked_at=? WHERE workspace_id=? AND email=? AND accepted_at IS NULL AND revoked_at IS NULL", (now, ctx.workspace_id, email))
        invite_id = 'inv_' + secrets.token_hex(12)
        conn.execute('INSERT INTO invitations(id,workspace_id,email,role,token_hash,invited_by,created_at,expires_at) VALUES(?,?,?,?,?,?,?,?)',
                     (invite_id, ctx.workspace_id, email, req.role, token_hash(token), ctx.user_id, now, now + INVITE_TTL))
        record(ctx, 'member.invited', email, {'role': req.role}, conn=conn)
    # The token is shown once; delivery (email/chat) is up to the inviter.
    return {'id': invite_id, 'token': token, 'path': f'/invite?token={token}', 'expires_at': now + INVITE_TTL}


@router.delete('/workspace/invitations/{invite_id}')
def revoke_invite(invite_id: str, ctx: Ctx = Depends(admin)):
    with db.connect() as conn:
        changed = conn.execute('UPDATE invitations SET revoked_at=? WHERE id=? AND workspace_id=? AND accepted_at IS NULL AND revoked_at IS NULL',
                               (time.time(), invite_id, ctx.workspace_id)).rowcount
        if not changed:
            raise HTTPException(404, 'invitation_not_found')
        record(ctx, 'member.invitation_revoked', invite_id, conn=conn)
    return {'status': 'revoked'}


@router.get('/auth/invitations/{token}')
def invitation_preview(token: str, request: Request):
    limiter.hit('invite-preview:' + client_ip(request), 60, 3600)
    with db.connect() as conn:
        row = conn.execute('''SELECT i.email, i.role, w.name AS workspace_name,
                              EXISTS(SELECT 1 FROM users u WHERE u.email=i.email) AS has_account
                              FROM invitations i JOIN workspaces w ON w.id=i.workspace_id
                              WHERE i.token_hash=? AND i.accepted_at IS NULL AND i.revoked_at IS NULL AND i.expires_at>?''',
                           (token_hash(token), time.time())).fetchone()
    if not row:
        raise HTTPException(404, 'invitation_not_found')
    return {**dict(row), 'has_account': bool(row['has_account'])}


@router.post('/auth/accept-invite')
def accept_invite(req: AcceptRequest, request: Request, response: Response):
    check_csrf(request)
    ip = client_ip(request)
    limiter.hit('accept:' + ip, 20, 3600)
    now = time.time()
    session = load_session(request)  # before taking the write lock
    with db.connect() as conn:
        conn.begin_immediate()
        invite_row = conn.execute('''SELECT * FROM invitations WHERE token_hash=? AND accepted_at IS NULL AND revoked_at IS NULL AND expires_at>?''',
                                  (token_hash(req.token), now)).fetchone()
        if not invite_row:
            raise HTTPException(404, 'invitation_not_found')
        user = conn.execute('SELECT * FROM users WHERE email=?', (invite_row['email'],)).fetchone()
        if user:
            # Existing account: prove ownership with its password (or an existing session for that user).
            if not (session and session.user_id == user['id']) and not verify_password(req.password, user['password_hash']):
                raise HTTPException(401, 'invalid_credentials')
            user_id = user['id']
        else:
            check_password_strength(req.password)
            if not req.name.strip():
                raise HTTPException(422, 'name_required')
            user_id = create_user(conn, invite_row['email'], req.name, req.password, req.country, req.locale)
        conn.execute('INSERT INTO memberships(workspace_id,user_id,role,created_at) VALUES(?,?,?,?) ON CONFLICT DO NOTHING',
                     (invite_row['workspace_id'], user_id, invite_row['role'], now))
        conn.execute('UPDATE invitations SET accepted_at=? WHERE id=?', (now, invite_row['id']))
        audit(conn, invite_row['workspace_id'], user_id, 'member.joined', invite_row['email'], {'role': invite_row['role']}, ip)
        start_session(conn, response, request, user_id, invite_row['workspace_id'])
    return {'status': 'joined', 'workspace_id': invite_row['workspace_id']}


def owner_count(conn, workspace_id: str) -> int:
    count, = conn.execute("SELECT COUNT(*) FROM memberships WHERE workspace_id=? AND role='owner'", (workspace_id,)).fetchone()
    return count


@router.patch('/workspace/members/{user_id}')
def change_role(user_id: str, req: RoleRequest, ctx: Ctx = Depends(admin)):
    with db.connect() as conn:
        conn.begin_immediate()
        member = conn.execute('SELECT role FROM memberships WHERE workspace_id=? AND user_id=?', (ctx.workspace_id, user_id)).fetchone()
        if not member:
            raise HTTPException(404, 'member_not_found')
        # Only owners grant or remove ownership; admins cannot touch owners or other admins' ownership.
        if (req.role == 'owner' or member['role'] == 'owner') and not ctx.at_least('owner'):
            raise HTTPException(403, 'insufficient_role')
        if member['role'] == 'owner' and req.role != 'owner' and owner_count(conn, ctx.workspace_id) <= 1:
            raise HTTPException(409, 'last_owner')
        conn.execute('UPDATE memberships SET role=? WHERE workspace_id=? AND user_id=?', (req.role, ctx.workspace_id, user_id))
        record(ctx, 'member.role_changed', user_id, {'from': member['role'], 'to': req.role}, conn=conn)
    return {'status': 'updated'}


@router.delete('/workspace/members/{user_id}')
def remove_member(user_id: str, ctx: Ctx = Depends(viewer)):
    # Anyone may leave; removing someone else needs admin (owner to remove an owner).
    with db.connect() as conn:
        conn.begin_immediate()
        member = conn.execute('SELECT role FROM memberships WHERE workspace_id=? AND user_id=?', (ctx.workspace_id, user_id)).fetchone()
        if not member:
            raise HTTPException(404, 'member_not_found')
        if user_id != ctx.user_id and not ctx.at_least('owner' if member['role'] == 'owner' else 'admin'):
            raise HTTPException(403, 'insufficient_role')
        if member['role'] == 'owner' and owner_count(conn, ctx.workspace_id) <= 1:
            raise HTTPException(409, 'last_owner')
        conn.execute('DELETE FROM memberships WHERE workspace_id=? AND user_id=?', (ctx.workspace_id, user_id))
        conn.execute('UPDATE sessions SET workspace_id=NULL WHERE user_id=? AND workspace_id=?', (user_id, ctx.workspace_id))
        record(ctx, 'member.removed', user_id, {'role': member['role']}, conn=conn)
    return {'status': 'removed'}


@router.get('/workspace/audit')
def audit_log(ctx: Ctx = Depends(admin), before: Optional[float] = None, limit: int = 50):
    limit = max(1, min(limit, 200))
    with db.connect() as conn:
        rows = conn.execute('''SELECT a.*, u.email FROM audit_log a LEFT JOIN users u ON u.id=a.user_id
                               WHERE a.workspace_id=? AND a.created_at<? ORDER BY a.created_at DESC LIMIT ?''',
                            (ctx.workspace_id, before or time.time() + 1, limit)).fetchall()
    return [{**dict(r), 'detail': json.loads(r['detail'] or '{}')} for r in rows]
