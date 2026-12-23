"""Pilot access for self-screen households.

The 90-day plan is run in Shanghai and Hangzhou with invited households, not with open registration. An
administrator creates a one-time link for an email address, city and trial length (30, 90 or 365 days). The
invitee creates an account (or signs in to an existing account without a home), names the home, and receives
the trial as a normal membership grant. The resulting membership, invitation and audit records are separate
from billing, so an invitation can never be charged or mistaken for a hardware order.

- `router` (mounted at /api/v1): public invitation preview and acceptance.
- `admin` (mounted at /api/v1/admin, staff role 'admin', console origin only): create, list and revoke invites.
"""
from __future__ import annotations

import csv
import io
import json
import secrets
import time
from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field

from . import main as core
from . import membership
from .auth import (Ctx, attribute, audit, check_csrf, check_password_strength, client_ip, create_user, create_workspace,
                   end_previous_session, limiter, load_session, normalize_email, platform_admin, platform_record,
                   start_session, token_hash, verify_password)

router = APIRouter(tags=['Pilot'])
admin = APIRouter(tags=['Admin portal'])

INVITE_TTL = 14 * 86400
City = Literal['shanghai', 'hangzhou']
Cohort = Literal[30, 90, 365]
INVITE_FIELDS = ('id', 'email', 'name', 'city', 'country', 'cohort_days', 'note', 'created_at', 'expires_at',
                 'accepted_at', 'accepted_user_id', 'accepted_workspace_id', 'revoked_at')


def invite_status(row, now: Optional[float] = None) -> str:
    now = time.time() if now is None else now
    if row['accepted_at']:
        return 'accepted'
    if row['revoked_at']:
        return 'revoked'
    if row['expires_at'] <= now:
        return 'expired'
    return 'pending'


def invite_out(row, now: Optional[float] = None) -> dict:
    data = {k: row[k] for k in INVITE_FIELDS}
    data['status'] = invite_status(row, now)
    if 'accepted_workspace_name' in row.keys():
        data['accepted_workspace_name'] = row['accepted_workspace_name']
    return data


def _existing_home(conn, email: str):
    """The first home of an existing account, if any."""
    user = conn.execute('SELECT id, name FROM users WHERE email=?', (email,)).fetchone()
    if not user:
        return None, None
    home = conn.execute('SELECT workspace_id FROM memberships WHERE user_id=? ORDER BY created_at LIMIT 1', (user['id'],)).fetchone()
    return user, home['workspace_id'] if home else None


class PilotInviteRequest(BaseModel):
    email: str = Field(min_length=3, max_length=254)
    name: str = Field(default='', max_length=80)
    city: City
    cohort_days: Cohort
    note: str = Field(default='', max_length=500)


class PilotAcceptRequest(BaseModel):
    name: str = Field(default='', max_length=80)
    password: str = Field(default='', max_length=200)
    home_name: str = Field(default='', max_length=80)
    locale: str = Field(default='', max_length=5)


@router.get('/pilot/invites/{token}')
def preview_invite(token: str, request: Request):
    """Public: what is behind a pilot invitation link. Only the invited address and cohort are shown."""
    limiter.hit('pilot-preview:' + client_ip(request), 60, 3600)
    with core.db() as conn:
        row = conn.execute('''SELECT i.*, w.name AS accepted_workspace_name
                              FROM pilot_invites i LEFT JOIN workspaces w ON w.id=i.accepted_workspace_id
                              WHERE i.token_hash=? AND i.accepted_at IS NULL AND i.revoked_at IS NULL AND i.expires_at>?''',
                           (token_hash(token), time.time())).fetchone()
        if not row:
            raise HTTPException(404, 'invitation_not_found')
        user, home_id = _existing_home(conn, row['email'])
        already_member = bool(user and home_id and membership.entitled(conn, home_id))
    return {'email': row['email'], 'name': row['name'], 'city': row['city'], 'cohort_days': row['cohort_days'],
            'has_account': bool(user), 'already_member': already_member}


@router.post('/pilot/invites/{token}/accept', status_code=201)
def accept_invite(token: str, req: PilotAcceptRequest, request: Request, response: Response):
    """Accept a pilot invitation: sign in an existing account or create a new one, then grant the cohort days."""
    check_csrf(request)
    ip = client_ip(request)
    limiter.hit('pilot-accept:' + ip, 20, 3600)
    now = time.time()
    session = load_session(request)  # before taking the write lock
    with core.db() as conn:
        conn.begin_immediate()
        invite = conn.execute('''SELECT * FROM pilot_invites
                                 WHERE token_hash=? AND accepted_at IS NULL AND revoked_at IS NULL AND expires_at>?''',
                              (token_hash(token), now)).fetchone()
        if not invite:
            raise HTTPException(404, 'invitation_not_found')
        user = conn.execute('SELECT * FROM users WHERE email=?', (invite['email'],)).fetchone()
        if user:
            if user['disabled']:
                raise HTTPException(403, 'user_disabled')
            if not (session and session.user_id == user['id']):
                if not req.password or not verify_password(req.password, user['password_hash']):
                    raise HTTPException(401, 'invalid_credentials')
            home = conn.execute('SELECT workspace_id FROM memberships WHERE user_id=? ORDER BY created_at LIMIT 1',
                                (user['id'],)).fetchone()
            if home:
                workspace_id = home['workspace_id']
                if membership.entitled(conn, workspace_id, now):
                    raise HTTPException(409, 'pilot_already_member')
            else:
                home_name = req.home_name.strip() or (f"{user['name']} 的家" if (req.locale or 'zh').startswith('zh')
                                                      else f"{user['name']}'s home")
                workspace_id = create_workspace(conn, home_name, user['id'])
            user_id, name = user['id'], user['name']
        else:
            name = req.name.strip()
            if not name:
                raise HTTPException(422, 'name_required')
            check_password_strength(req.password)
            locale = req.locale if req.locale in ('zh', 'en') else 'zh'
            home_name = req.home_name.strip() or (f'{name} 的家' if locale == 'zh' else f"{name}'s home")
            user_id = create_user(conn, invite['email'], name, req.password, invite['country'], locale)
            attribute(conn, user_id, request)
            workspace_id = create_workspace(conn, home_name, user_id)
        membership.extend(conn, workspace_id, 'adjustment', invite['cohort_days'], reference='pilot:' + invite['id'],
                          note=f"Pilot {invite['city']} · {invite['cohort_days']} days", actor=invite['created_by'], now=now)
        conn.execute('UPDATE pilot_invites SET accepted_at=?,accepted_user_id=?,accepted_workspace_id=? WHERE id=?',
                     (now, user_id, workspace_id, invite['id']))
        audit(conn, workspace_id, user_id, 'pilot.invite_accepted', invite['id'],
              {'email': invite['email'], 'city': invite['city'], 'cohort_days': invite['cohort_days']}, ip)
        end_previous_session(conn, request)
        start_session(conn, response, request, user_id, workspace_id)
    return {'status': 'joined', 'workspace_id': workspace_id, 'membership_started': True,
            'cohort_days': invite['cohort_days'], 'name': name}


@admin.get('/pilot-invites')
def list_invites(limit: int = 200, ctx: Ctx = Depends(platform_admin)):
    limit = max(1, min(limit, 500))
    with core.db() as conn:
        rows = conn.execute('''SELECT i.*, w.name AS accepted_workspace_name
                               FROM pilot_invites i LEFT JOIN workspaces w ON w.id=i.accepted_workspace_id
                               ORDER BY i.created_at DESC LIMIT ?''', (limit,)).fetchall()
    return {'items': [invite_out(r) for r in rows]}


@admin.get('/pilot/summary')
def pilot_summary(ctx: Ctx = Depends(platform_admin)):
    """The first-cohort facts, including the G4 target-vs-actual counters.

    Only real paid orders, approved works and administrator-qualified preorder intents count. A price test
    entry, a trial registration or a pending order is intentionally not a paid outcome.
    """
    now = time.time()
    with core.db() as conn:
        def count(sql: str, *params) -> int:
            return int(conn.execute(sql, params).fetchone()[0] or 0)

        invites = count('SELECT COUNT(*) FROM pilot_invites')
        accepted = count('SELECT COUNT(*) FROM pilot_invites WHERE accepted_at IS NOT NULL')
        pending = count('SELECT COUNT(*) FROM pilot_invites WHERE accepted_at IS NULL AND revoked_at IS NULL AND expires_at>?', now)
        expired = count('SELECT COUNT(*) FROM pilot_invites WHERE accepted_at IS NULL AND revoked_at IS NULL AND expires_at<=?', now)
        revoked = count('SELECT COUNT(*) FROM pilot_invites WHERE revoked_at IS NOT NULL')
        by_city = [{'city': r['city'], 'total': int(r['total']), 'accepted': int(r['accepted'])}
                   for r in conn.execute('''SELECT city, COUNT(*) AS total,
                                                   SUM(CASE WHEN accepted_at IS NOT NULL THEN 1 ELSE 0 END) AS accepted
                                            FROM pilot_invites GROUP BY city ORDER BY city''')]
        by_cohort = [{'days': int(r['cohort_days']), 'total': int(r['total']), 'accepted': int(r['accepted'])}
                     for r in conn.execute('''SELECT cohort_days, COUNT(*) AS total,
                                                     SUM(CASE WHEN accepted_at IS NOT NULL THEN 1 ELSE 0 END) AS accepted
                                              FROM pilot_invites GROUP BY cohort_days ORDER BY cohort_days''')]
        homes = count('SELECT COUNT(DISTINCT accepted_workspace_id) FROM pilot_invites WHERE accepted_workspace_id IS NOT NULL')
        accepted_ids = [r['accepted_workspace_id'] for r in conn.execute(
            'SELECT DISTINCT accepted_workspace_id FROM pilot_invites WHERE accepted_workspace_id IS NOT NULL')]
        active_members = sum(1 for workspace_id in accepted_ids if membership.entitled(conn, workspace_id, now))
        first_play = count('''SELECT COUNT(DISTINCT i.accepted_workspace_id)
                              FROM pilot_invites i JOIN devices d ON d.workspace_id=i.accepted_workspace_id
                              JOIN playback_events e ON e.device_id=d.id
                              WHERE i.accepted_workspace_id IS NOT NULL AND e.continues=0''')
        active_7d = count('''SELECT COUNT(DISTINCT i.accepted_workspace_id)
                             FROM pilot_invites i JOIN devices d ON d.workspace_id=i.accepted_workspace_id
                             JOIN playback_events e ON e.device_id=d.id
                             WHERE i.accepted_workspace_id IS NOT NULL AND e.continues=0
                               AND COALESCE(e.played_at, e.received_at)>=?''', now - 7 * 86400)
        paid = conn.execute('''SELECT COUNT(DISTINCT owner_id) AS homes, COALESCE(SUM(amount_cents),0) AS cents
                               FROM billing_orders
                               WHERE product='membership' AND status='paid' AND owner_type='workspace'
                                 AND owner_id IN (SELECT accepted_workspace_id FROM pilot_invites WHERE accepted_workspace_id IS NOT NULL)''').fetchone()
        artists = count("SELECT COUNT(DISTINCT artist_user_id) FROM artworks WHERE source='artist' AND catalog_status='approved'")
        published = count("SELECT COUNT(*) FROM artworks WHERE source='artist' AND catalog_status='approved'")
        pending_works = count("SELECT COUNT(*) FROM artworks WHERE source='artist' AND catalog_status='pending'")
        hardware = count('SELECT COUNT(DISTINCT email) FROM store_trials')
        preorder_leads = count('SELECT COUNT(DISTINCT email) FROM store_trials WHERE preorder=1')
        preorder_units = count("SELECT COALESCE(SUM(quantity),0) FROM store_trials WHERE preorder=1 AND preorder_status='qualified'")
        preorder_pending_units = count("SELECT COALESCE(SUM(quantity),0) FROM store_trials WHERE preorder=1 AND preorder_status='new'")
        preorder_excluded_units = count("SELECT COALESCE(SUM(quantity),0) FROM store_trials WHERE preorder=1 AND preorder_status='excluded'")
        spaces_active = count("SELECT COUNT(*) FROM spaces WHERE status='active'")
        spaces_onboarding = count("SELECT COUNT(*) FROM spaces WHERE status='onboarding'")
        spaces_new = count("SELECT COUNT(*) FROM space_inquiries WHERE status='new'")
        ai_active = count('''SELECT COUNT(DISTINCT s.user_id) FROM ai_subscriptions s
                               JOIN artist_profiles p ON p.user_id=s.user_id AND p.status='active'
                               JOIN users u ON u.id=s.user_id AND u.disabled=0
                               WHERE s.status='active' AND s.period_start<=? AND s.period_end>?''', now, now)
        active_space_ids = {r['id'] for r in conn.execute("SELECT id FROM spaces WHERE status='active'")}
        paid_space_kinds: dict[str, set] = {}
        for row in conn.execute("SELECT metadata FROM billing_orders WHERE product='space' AND status='paid'"):
            try:
                metadata = json.loads(row['metadata'] or '{}')
            except (TypeError, ValueError):
                continue
            space_id, kind = metadata.get('space_id'), metadata.get('kind')
            if space_id and kind in ('setup', 'monthly'):
                paid_space_kinds.setdefault(space_id, set()).add(kind)
        spaces_paid = sum(1 for space_id, kinds in paid_space_kinds.items()
                          if space_id in active_space_ids and {'setup', 'monthly'} <= kinds)
        north_america = conn.execute('''SELECT COUNT(*) AS total,
                                                COALESCE(SUM(CASE WHEN plan='month' THEN 1 ELSE 0 END),0) AS month,
                                                COALESCE(SUM(CASE WHEN plan='year' THEN 1 ELSE 0 END),0) AS year
                                         FROM membership_price_tests''').fetchone()
        ai_paid = count('''SELECT COUNT(DISTINCT s.user_id) FROM ai_subscriptions s
                            JOIN ai_usage u ON u.subscription_id=s.id AND u.status='consumed'
                            JOIN artist_profiles p ON p.user_id=s.user_id AND p.status='active'
                            JOIN users x ON x.id=s.user_id AND x.disabled=0
                            WHERE s.status='active' AND s.period_start<=? AND s.period_end>?''', now, now)
    return {
        'generated_at': now,
        'invites': {'total': invites, 'accepted': accepted, 'pending': pending, 'expired': expired, 'revoked': revoked,
                    'by_city': by_city, 'by_cohort': by_cohort},
        'homes': {'accepted': homes, 'active_members': active_members, 'first_play': first_play,
                  'active_7d': active_7d, 'paid': int(paid['homes']), 'paid_cents': int(paid['cents'])},
        'content': {'artists': artists, 'published': published, 'pending_review': pending_works},
        'hardware': {'trial_registrations': hardware, 'preorder_leads': preorder_leads, 'preorder_units': preorder_units,
                     'preorder_pending_units': preorder_pending_units, 'preorder_excluded_units': preorder_excluded_units},
        'spaces': {'active': spaces_active, 'onboarding': spaces_onboarding, 'new_inquiries': spaces_new, 'paid': spaces_paid},
        'north_america': {'total': int(north_america['total']), 'month': int(north_america['month']), 'year': int(north_america['year'])},
        'ai_creators': {'active': ai_active, 'paid': ai_paid},
        'gate4': {
            'spaces_paid': {'target': 3, 'actual': spaces_paid},
            'paid_homes': {'target': 15, 'actual': int(paid['homes'])},
            'paid_creators': {'target': 5, 'actual': ai_paid},
            'artists': {'target': 10, 'actual': artists},
            'works': {'target': 30, 'actual': published},
            'preorder_units': {'target': 20, 'actual': preorder_units},
        },
    }



def _flatten(value, prefix: str, out: dict) -> None:
    if isinstance(value, dict):
        for key, item in value.items():
            _flatten(item, f'{prefix}.{key}' if prefix else str(key), out)
    elif isinstance(value, list):
        for index, item in enumerate(value):
            label = item.get('city') if isinstance(item, dict) and item.get('city') else (
                str(item.get('days')) if isinstance(item, dict) and item.get('days') is not None else str(index))
            _flatten(item, f'{prefix}.{label}' if prefix else label, out)
    else:
        out[prefix] = value


@admin.get('/pilot/summary.csv')
def pilot_snapshot_csv(ctx: Ctx = Depends(platform_admin)):
    """A cumulative pilot snapshot for the weekly review (one row plus a generated timestamp)."""
    data = pilot_summary(ctx)
    flat: dict = {}
    _flatten(data, '', flat)
    flat['report_version'] = 'pilot-snapshot-v1'
    flat['scope'] = 'cumulative'
    flat['generated_at_iso'] = time.strftime('%Y-%m-%dT%H:%M:%S%z', time.localtime(data['generated_at']))
    out = io.StringIO()
    writer = csv.DictWriter(out, fieldnames=list(flat.keys()))
    writer.writeheader()
    writer.writerow(flat)
    platform_record(ctx, 'pilot.snapshot_exported', 'snapshot', {'report_version': 'pilot-snapshot-v1'})
    filename = 'miowl-pilot-snapshot-' + time.strftime('%Y%m%d-%H%M%S', time.localtime(data['generated_at'])) + '.csv'
    return Response('\ufeff' + out.getvalue(), media_type='text/csv; charset=utf-8',
                    headers={'Content-Disposition': f'attachment; filename="{filename}"'})


@admin.post('/pilot-invites', status_code=201)
def create_invite(req: PilotInviteRequest, ctx: Ctx = Depends(platform_admin)):
    email = normalize_email(req.email)
    limiter.hit('pilot-invite:' + ctx.user_id, 30, 3600)
    now = time.time()
    with core.db() as conn:
        user, home_id = _existing_home(conn, email)
        if user and home_id and membership.entitled(conn, home_id):
            raise HTTPException(409, 'pilot_already_member')
        conn.begin_immediate()
        conn.execute('UPDATE pilot_invites SET revoked_at=? WHERE email=? AND accepted_at IS NULL AND revoked_at IS NULL',
                     (now, email))
        invite_id, token = 'pin_' + secrets.token_hex(10), secrets.token_urlsafe(32)
        conn.execute('''INSERT INTO pilot_invites(id,token_hash,email,name,city,cohort_days,note,created_by,created_at,expires_at)
                        VALUES(?,?,?,?,?,?,?,?,?,?)''',
                     (invite_id, token_hash(token), email, req.name.strip(), req.city, req.cohort_days, req.note.strip(),
                      ctx.user_id, now, now + INVITE_TTL))
        platform_record(ctx, 'pilot.invite_created', invite_id,
                        {'email': email, 'city': req.city, 'cohort_days': req.cohort_days}, conn=conn)
        row = conn.execute('''SELECT i.*, w.name AS accepted_workspace_name
                              FROM pilot_invites i LEFT JOIN workspaces w ON w.id=i.accepted_workspace_id
                              WHERE i.id=?''', (invite_id,)).fetchone()
    return {**invite_out(row), 'token': token, 'path': f'/pilot?token={token}'}


@admin.delete('/pilot-invites/{invite_id}')
def revoke_invite(invite_id: str, ctx: Ctx = Depends(platform_admin)):
    now = time.time()
    with core.db() as conn:
        row = conn.execute('SELECT * FROM pilot_invites WHERE id=?', (invite_id,)).fetchone()
        if not row:
            raise HTTPException(404, 'invitation_not_found')
        if row['accepted_at']:
            raise HTTPException(409, 'invitation_already_accepted')
        conn.execute('UPDATE pilot_invites SET revoked_at=? WHERE id=? AND revoked_at IS NULL', (now, invite_id))
        platform_record(ctx, 'pilot.invite_revoked', invite_id, {'email': row['email']}, conn=conn)
    return {'status': 'revoked'}
