"""The artist's AI lab: studies made from the artist's own works by an image model.

Three uses, all starting from a work the artist uploaded (or, for `generate`, from a prompt):
  style     - the same composition in another treatment (ink, watercolour, oil, film): a way to try a direction
  outpaint  - the picture continued to another frame shape (16:9, 9:16, square), for frames it does not fit
  generate  - a concept sketch from a description

A result is a private study. The artist may keep it as a new draft work; it then carries the AI label for good
("assisted" for style and outpaint, "generated" for a sketch from a prompt), which reviewers, members and collectors see.
Nothing is ever made from another artist's work, and the request goes to the image provider only with the artist's consent.
"""
import hashlib
import json
import secrets
import time
from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Response
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from . import main as core
from . import studio_ai, video_ai
from .artists import active_artist, artist, log, own_work, own_work_out
from .auth import Ctx
from .media import image_focus, normalize_image
from .video import inspect_mp4

router = APIRouter(tags=['Artist portal'])
LAB_DIR = 'lab'
MODES = {'style': 'assisted', 'outpaint': 'assisted', 'generate': 'generated', 'animate': 'assisted'}


class LabRequest(BaseModel):
    request_key: str = Field(pattern=r'^[a-f0-9-]{36}$')
    mode: Literal['style', 'outpaint', 'generate', 'animate']
    # animate: the length of the clip, one of the lengths the administrator allows.
    seconds: Optional[int] = Field(default=None, ge=2, le=30)
    style: Literal['natural', 'watercolor', 'ink', 'oil', 'film'] = 'natural'
    prompt: str = Field(default='', max_length=1600)
    # The artist's own work the study starts from (style, outpaint).
    work_id: Optional[str] = Field(default=None, max_length=64)
    layout: Literal['landscape', 'portrait', 'square'] = 'landscape'
    consent: bool = False


class AdoptRequest(BaseModel):
    title_zh: str = Field(min_length=1, max_length=120)
    title_en: str = Field(min_length=1, max_length=120)
    category: str
    description: str = Field(default='', max_length=2000)


def job_out(row) -> dict:
    config = json.loads(row['config'])
    return {'id': row['id'], 'status': row['status'], 'error': row['error'], 'result_url': row['result_url'], 'created_at': row['created_at'],
            'mode': config['mode'], 'style': config['style'], 'layout': config['layout'], 'model': config['model'], 'prompt': config['prompt'],
            'work_id': config.get('work_id'), 'adopted': config.get('adopted'), 'seconds': config.get('seconds'),
            'media_type': 'video' if config['mode'] == 'animate' else 'image'}


def save_result(data: bytes, user_id: str) -> str:
    jpeg, _, _, _ = normalize_image(data)
    directory = core.MEDIA_DIR / LAB_DIR
    directory.mkdir(parents=True, exist_ok=True)
    name = secrets.token_hex(16) + '.jpg'
    (directory / name).write_bytes(jpeg)
    with core.db() as conn:
        conn.execute('INSERT INTO artist_media(name,user_id,created_at) VALUES(?,?,?)', (name, user_id, time.time()))
    return f'/api/v1/artist/lab/media/{name}'


def save_video(data: bytes, user_id: str) -> str:
    inspect_mp4(data)       # H.264 MP4 within the frame limits, or the job fails as an invalid result
    directory = core.MEDIA_DIR / LAB_DIR
    directory.mkdir(parents=True, exist_ok=True)
    name = secrets.token_hex(16) + '.mp4'
    (directory / name).write_bytes(data)
    with core.db() as conn:
        conn.execute('INSERT INTO artist_media(name,user_id,created_at) VALUES(?,?,?)', (name, user_id, time.time()))
    return f'/api/v1/artist/lab/media/{name}'


@router.get('/lab')
def lab(ctx: Ctx = Depends(artist)):
    """The artist's studies, newest first, and whether an image provider is configured on this installation."""
    with core.db() as conn:
        rows = conn.execute('SELECT * FROM studio_jobs WHERE user_id=? AND workspace_id IS NULL ORDER BY created_at DESC LIMIT 30', (ctx.user_id,)).fetchall()
    video = video_ai.settings()
    from . import ai_creator
    with core.db() as conn:
        quota = ai_creator.quota_snapshot(conn, ctx.user_id)
        plan = ai_creator.studio_plan(conn)
        packs = ai_creator.active_packs(conn)
    return {'configured': bool(studio_ai.api_key()), 'model': studio_ai.model_name(), 'jobs': [job_out(r) for r in rows],
            'video': {'configured': bool(video['api_key']), 'model': video['model'], 'durations': video['durations']}, 'quota': quota,
            'packs': packs,
            'studio_plan': ({'code': plan['code'], 'name_zh': plan['name_zh'], 'name_en': plan['name_en'],
                             'price_cents': plan['price_cents'], 'currency': plan['currency'], 'images': plan['images'],
                             'video_seconds': plan['video_seconds'], 'days': plan['days']} if plan else None)}


@router.get('/lab/media/{name}')
def lab_media(name: str, ctx: Ctx = Depends(artist)):
    with core.db() as conn:
        row = conn.execute('SELECT 1 FROM artist_media WHERE name=? AND user_id=?', (name, ctx.user_id)).fetchone()
    path = core.MEDIA_DIR / LAB_DIR / name
    if not row or not path.is_file():
        raise HTTPException(404, 'not_found')
    return FileResponse(path, media_type='video/mp4' if name.endswith('.mp4') else 'image/jpeg', headers={'Cache-Control': 'private, max-age=3600'})


@router.post('/lab/jobs', status_code=202)
def create_job(req: LabRequest, ctx: Ctx = Depends(active_artist)):
    if not req.consent:
        raise HTTPException(422, 'aiConsentRequired')
    prompt = req.prompt.strip()
    if req.mode == 'generate' and not prompt:
        raise HTTPException(422, 'aiPromptRequired')
    if req.mode == 'style' and not (prompt or req.style != 'natural'):
        raise HTTPException(422, 'aiPromptRequired')
    with core.db() as conn:
        conn.begin_immediate()
        source = None
        if req.mode != 'generate':
            work = own_work(conn, ctx, req.work_id or '')
            if work['media_type'] != 'image' or not work['image_url'].endswith('.jpg'):
                raise HTTPException(422, 'aiRasterRequired')
            source = work['image_url']
        config = {'mode': req.mode, 'prompt': prompt, 'style': req.style, 'layout': req.layout, 'source': source,
                  'work_id': req.work_id if source else None, 'model': studio_ai.model_name()}
        ready = bool(studio_ai.api_key())
        if req.mode == 'animate':
            video = video_ai.settings()
            seconds = req.seconds or video['durations'][0]
            if seconds not in video['durations']:
                raise HTTPException(422, 'aiSecondsInvalid')
            # The clip keeps the shape of the picture it starts from.
            config.update(model=video['model'], seconds=seconds, style='natural', layout=video_ai.layout_of(work['width'], work['height']))
            ready = bool(video['api_key'])
        digest = hashlib.sha256(json.dumps(config, sort_keys=True).encode()).hexdigest()
        previous = conn.execute('SELECT * FROM studio_jobs WHERE request_key=?', (req.request_key,)).fetchone()
        if previous:
            if previous['digest'] != digest or previous['user_id'] != ctx.user_id:
                raise HTTPException(409, 'update_conflict')
            return job_out(previous)
        if not ready:
            raise HTTPException(503, 'aiNotConfigured')
        count, = conn.execute("SELECT COUNT(*) FROM studio_jobs WHERE status IN ('queued','running')").fetchone()
        mine, = conn.execute("SELECT COUNT(*) FROM studio_jobs WHERE status IN ('queued','running') AND user_id=?", (ctx.user_id,)).fetchone()
        if count >= 20 or mine >= 3:
            raise HTTPException(429, 'aiQueueFull')
        job_id, now = secrets.token_hex(16), time.time()
        from . import ai_creator
        quota_kind = 'video' if req.mode == 'animate' else 'image'
        ai_creator.reserve_quota(conn, ctx.user_id, job_id, quota_kind, seconds if req.mode == 'animate' else 1, now)
        conn.execute('INSERT INTO studio_jobs (id,request_key,config,digest,status,created_at,updated_at,workspace_id,user_id) VALUES (?,?,?,?,?,?,?,NULL,?)',
                     (job_id, req.request_key, json.dumps(config), digest, 'queued', now, now, ctx.user_id))
        log(conn, ctx, 'artist.lab_job_created', job_id, {'mode': req.mode})
        return job_out(conn.execute('SELECT * FROM studio_jobs WHERE id=?', (job_id,)).fetchone())


def own_job(conn, ctx: Ctx, job_id: str):
    row = conn.execute('SELECT * FROM studio_jobs WHERE id=? AND user_id=? AND workspace_id IS NULL', (job_id, ctx.user_id)).fetchone()
    if not row:
        raise HTTPException(404, 'not_found')
    return row


@router.post('/lab/jobs/{job_id}/cancel')
def cancel_job(job_id: str, ctx: Ctx = Depends(artist)):
    now = time.time()
    with core.db() as conn:
        own_job(conn, ctx, job_id)
        if not conn.execute("UPDATE studio_jobs SET status='cancelled',updated_at=? WHERE id=? AND status='queued'", (now, job_id)).rowcount:
            raise HTTPException(409, 'aiCannotCancel')
        from . import ai_creator
        ai_creator.mark_usage(conn, job_id, 'refunded', now)
    return {'status': 'cancelled'}


@router.delete('/lab/jobs/{job_id}', status_code=204)
def delete_job(job_id: str, ctx: Ctx = Depends(artist)):
    """Discard a study (not one that is still being made)."""
    with core.db() as conn:
        row = own_job(conn, ctx, job_id)
        if row['status'] in ('queued', 'running'):
            raise HTTPException(409, 'aiCannotCancel')
        conn.execute('DELETE FROM studio_jobs WHERE id=?', (job_id,))
        if row['result_url']:
            name = row['result_url'].rsplit('/', 1)[-1]
            conn.execute('DELETE FROM artist_media WHERE name=? AND user_id=?', (name, ctx.user_id))
            (core.MEDIA_DIR / LAB_DIR / name).unlink(missing_ok=True)
    return Response(status_code=204)


@router.post('/lab/jobs/{job_id}/adopt', status_code=201)
def adopt(job_id: str, req: AdoptRequest, ctx: Ctx = Depends(active_artist)):
    """Keep a study as a new draft work. It carries the AI label: assisted (from the artist's own picture) or generated."""
    with core.db() as conn:
        conn.begin_immediate()
        row = own_job(conn, ctx, job_id)
        config = json.loads(row['config'])
        if row['status'] != 'succeeded' or not row['result_url']:
            raise HTTPException(409, 'aiNotReady')
        if config.get('adopted'):
            raise HTTPException(409, 'aiAlreadyAdopted')
        display_name = conn.execute('SELECT display_name FROM artist_profiles WHERE user_id=?', (ctx.user_id,)).fetchone()['display_name']
        core.check_metadata(req.title_zh, req.title_en, req.category, display_name, True)
        path = core.MEDIA_DIR / LAB_DIR / row['result_url'].rsplit('/', 1)[-1]
        if not path.is_file():
            raise HTTPException(409, 'aiNotReady')
        video = config['mode'] == 'animate'
        if video:
            data, color, focus = path.read_bytes(), '#355b54', (50, 50)
            width, height, duration = inspect_mp4(data)
        else:
            data, width, height, color = normalize_image(path.read_bytes())
            duration, focus = 0, image_focus(data)
        filename = secrets.token_hex(16) + ('.mp4' if video else '.jpg')
        (core.MEDIA_DIR / filename).write_bytes(data)
        artwork_id = 'art_' + secrets.token_hex(16)
        note = {'style': 'AI style study of the artist’s own work', 'outpaint': 'Extended by AI from the artist’s own work',
                'generate': 'Generated by AI from the artist’s description', 'animate': 'Animated by AI from the artist’s own still work'}[config['mode']] + f" ({config['model']})"
        try:
            conn.execute('''INSERT INTO artworks(id,title_zh,title_en,category,image_url,color,creator,rights,orientation,source,width,height,
                                                 created_at,checksum,media_type,duration_seconds,description,artist_user_id,catalog_status,
                                                 allow_crop,focus_x,focus_y,allow_motion,ai_use,ai_note)
                            VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,'draft',0,?,?,0,?,?)''',
                         (artwork_id, req.title_zh.strip(), req.title_en.strip(), req.category, '/uploads/' + filename, color, display_name,
                          'artist_submission', 'landscape' if width >= height else 'portrait', 'artist', width, height, time.time(),
                          hashlib.sha256(data).hexdigest(), 'video' if video else 'image', duration, req.description.strip(), ctx.user_id,
                          *focus, MODES[config['mode']], note))
            config['adopted'] = artwork_id
            conn.execute('UPDATE studio_jobs SET config=?, updated_at=? WHERE id=?', (json.dumps(config), time.time(), job_id))
            log(conn, ctx, 'artist.work_uploaded', artwork_id, {'media_type': 'video' if video else 'image', 'bytes': len(data), 'ai_use': MODES[config['mode']], 'from_lab': job_id})
            return own_work_out(conn, ctx, artwork_id)
        except Exception:
            (core.MEDIA_DIR / filename).unlink(missing_ok=True)
            raise
