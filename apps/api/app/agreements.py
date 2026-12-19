"""Signing with the platform: the artist agreement.

An artist reads the current agreement and signs it with their legal name before sending works to review. The agreement
is versioned: an administrator publishes a new version (the text of every earlier version is kept), and artists accept
the new one before their next submission. Works already published stay under the version their artist signed.
A signature records who (the account), which version, the legal name given, when, and from which address.

- `router` (mounted at /api/v1/artist, console origin only): read and sign.
- `admin` (mounted at /api/v1/admin, staff role 'admin'): publish a new version, see who signed.
"""
from __future__ import annotations

import secrets
import time
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from . import main as core
from .artists import active_artist, artist
from .auth import Ctx, audit, limiter, platform_admin, platform_record

router = APIRouter(tags=['Artist portal'])
admin = APIRouter(tags=['Admin portal'])
VERSION_FIELDS = 'version, title_zh, title_en, body_zh, body_en, published_at'


def current(conn):
    return conn.execute(f'SELECT {VERSION_FIELDS} FROM agreement_versions ORDER BY version DESC LIMIT 1').fetchone()


def latest_signature(conn, user_id: str):
    return conn.execute('SELECT version, legal_name, party_type, signed_at FROM artist_signatures WHERE user_id=? ORDER BY version DESC LIMIT 1',
                        (user_id,)).fetchone()


def status(conn, user_id: str) -> dict:
    """Where an artist stands: nothing signed, an older version signed, or up to date."""
    agreement, signed = current(conn), latest_signature(conn, user_id)
    return {'current_version': agreement['version'], 'signed_version': signed['version'] if signed else None,
            'signed_at': signed['signed_at'] if signed else None, 'up_to_date': bool(signed and signed['version'] == agreement['version'])}


def require_signed(conn, user_id: str) -> None:
    if not status(conn, user_id)['up_to_date']:
        raise HTTPException(403, 'agreement_required')


class Signature(BaseModel):
    version: int = Field(ge=1)
    legal_name: str = Field(min_length=2, max_length=80)
    party_type: Literal['individual', 'organization'] = 'individual'
    accept: bool = False


@router.get('/agreement')
def read_agreement(ctx: Ctx = Depends(artist)):
    """The agreement to sign (or already signed), in both languages, with this artist's signature."""
    with core.db() as conn:
        signed = latest_signature(conn, ctx.user_id)
        return {'agreement': dict(current(conn)), 'signature': dict(signed) if signed else None, **status(conn, ctx.user_id)}


@router.post('/agreement/sign', status_code=201)
def sign(req: Signature, request: Request, ctx: Ctx = Depends(active_artist)):
    """Sign the current version. `version` must be the one that was read, so nobody signs a text they did not see."""
    limiter.hit('agreement-sign:' + ctx.user_id, 20, 3600)
    name = ' '.join(req.legal_name.split())
    if not req.accept:
        raise HTTPException(422, 'acceptance_required')
    if len(name) < 2:
        raise HTTPException(422, 'legal_name_required')
    with core.db() as conn:
        conn.begin_immediate()
        agreement = current(conn)
        if req.version != agreement['version']:
            raise HTTPException(409, 'agreement_outdated')
        if conn.execute('SELECT 1 FROM artist_signatures WHERE user_id=? AND version=?', (ctx.user_id, req.version)).fetchone():
            raise HTTPException(409, 'already_signed')
        conn.execute('INSERT INTO artist_signatures(id,user_id,version,legal_name,party_type,signed_at,ip,user_agent) VALUES(?,?,?,?,?,?,?,?)',
                     ('sig_' + secrets.token_hex(10), ctx.user_id, req.version, name, req.party_type, time.time(), ctx.ip,
                      request.headers.get('user-agent', '')[:200]))
        audit(conn, None, ctx.user_id, 'artist.agreement_signed', str(req.version), {'party_type': req.party_type}, ctx.ip)
        signed = latest_signature(conn, ctx.user_id)
        return {'agreement': dict(agreement), 'signature': dict(signed), **status(conn, ctx.user_id)}


# ---------------------------------------------------------------- console

class AgreementRequest(BaseModel):
    title_zh: str = Field(min_length=1, max_length=120)
    title_en: str = Field(min_length=1, max_length=120)
    body_zh: str = Field(min_length=20, max_length=20000)
    body_en: str = Field(min_length=20, max_length=20000)


@admin.get('/agreement')
def admin_agreement(ctx: Ctx = Depends(platform_admin)):
    """The current agreement, every version with its signature count, and how many artists are up to date."""
    with core.db() as conn:
        agreement = current(conn)
        versions = [dict(r) for r in conn.execute(
            '''SELECT v.version, v.title_zh, v.title_en, v.published_at, u.email AS published_by_email,
                      (SELECT COUNT(*) FROM artist_signatures s WHERE s.version=v.version) AS signatures
               FROM agreement_versions v LEFT JOIN users u ON u.id=v.published_by ORDER BY v.version DESC''')]
        artists = conn.execute('SELECT COUNT(*) FROM artist_profiles').fetchone()[0]
        signed = conn.execute('SELECT COUNT(*) FROM artist_signatures WHERE version=?', (agreement['version'],)).fetchone()[0]
    return {'agreement': dict(agreement), 'versions': versions, 'artists': artists, 'signed_current': signed}


@admin.get('/agreement/versions/{version}')
def agreement_version(version: int, ctx: Ctx = Depends(platform_admin)):
    """The full text of one version (what its signers agreed to)."""
    with core.db() as conn:
        row = conn.execute(f'SELECT {VERSION_FIELDS} FROM agreement_versions WHERE version=?', (version,)).fetchone()
    if not row:
        raise HTTPException(404, 'agreement_not_found')
    return dict(row)


@admin.post('/agreement', status_code=201)
def publish_agreement(req: AgreementRequest, ctx: Ctx = Depends(platform_admin)):
    """Publish a new version. Artists accept it before their next submission; published works are not affected."""
    data = {key: getattr(req, key).strip() for key in ('title_zh', 'title_en', 'body_zh', 'body_en')}
    if not data['title_zh'] or not data['title_en'] or len(data['body_zh']) < 20 or len(data['body_en']) < 20:
        raise HTTPException(422, 'metadata_required')
    with core.db() as conn:
        conn.begin_immediate()
        agreement = current(conn)
        if all(agreement[key] == value for key, value in data.items()):
            raise HTTPException(409, 'nothing_to_publish')
        version = agreement['version'] + 1
        conn.execute('INSERT INTO agreement_versions(version,title_zh,title_en,body_zh,body_en,published_by,published_at) VALUES(?,?,?,?,?,?,?)',
                     (version, *data.values(), ctx.user_id, time.time()))
        platform_record(ctx, 'agreement.published', str(version), conn=conn)
        return dict(current(conn))
