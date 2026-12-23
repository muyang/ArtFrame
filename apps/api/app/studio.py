"""Persistent project documents and a bounded, single-process image queue."""
from __future__ import annotations

import asyncio
import hashlib
import json
import re
import secrets
import time
from pathlib import Path
from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool

from . import main as core, studio_ai
from .auth import Ctx, editor, record, viewer
from .media import MAX_UPLOAD_BYTES, normalize_image

router = APIRouter(tags=['Studio'])
Layout = Literal['landscape', 'portrait', 'square']


class ProjectDocument(BaseModel):
    schema_version: Literal[1] = 1
    source: Optional[str] = Field(default=None, max_length=120)
    layout: Layout = 'landscape'
    template: Literal['gallery', 'caption', 'fullBleed'] = 'gallery'
    brightness: int = Field(default=100, ge=40, le=160)
    contrast: int = Field(default=100, ge=40, le=160)
    saturation: int = Field(default=100, ge=0, le=180)
    crop: int = Field(default=0, ge=-100, le=100)
    crop_y: int = Field(default=0, ge=-100, le=100)
    zoom: int = Field(default=100, ge=100, le=200)
    headline: str = Field(default='', max_length=60)
    subtitle: str = Field(default='', max_length=100)
    background: str = Field(default='#f4f1e8', pattern=r'^#[0-9a-fA-F]{6}$')
    alignment: Literal['left', 'center', 'right'] = 'left'
    show_headline: bool = True
    show_subtitle: bool = True
    category: str = Field(default='illustration', max_length=24)


class SaveProject(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    document: ProjectDocument


class EditProject(SaveProject):
    version: int = Field(ge=1)


class ImageJobRequest(BaseModel):
    request_key: str = Field(pattern=r'^[a-f0-9-]{36}$')
    mode: Literal['generate', 'style', 'outpaint']
    style: Literal['natural', 'watercolor', 'ink', 'oil', 'film'] = 'natural'
    prompt: str = Field(default='', max_length=1600)
    source: Optional[str] = Field(default=None, max_length=120)
    layout: Layout = 'landscape'
    consent: bool = False


def media_owner(conn, name):
    row = conn.execute('SELECT workspace_id FROM media_files WHERE name=?', (name,)).fetchone()
    return row['workspace_id'] if row else None


def derivable(conn, url) -> bool:
    """Published shared works may be edited in the studio; an artist's work only if the artist allows derivatives."""
    from .platform_admin import PUBLISHED_SQL
    return bool(conn.execute(f'''SELECT 1 FROM artworks a WHERE a.image_url=? AND a.workspace_id IS NULL AND {PUBLISHED_SQL}
                                 AND (a.source<>'artist' OR a.allow_derivatives=1)''', (url,)).fetchone())


def source_path(url, workspace_id=None):
    """Only registered local image paths are readable, and only by the owning workspace.

    workspace_id=None is the trusted worker, which re-reads paths already checked at submission.
    """
    if url and re.fullmatch(r'/api/studio/media/[a-f0-9]{32}\.jpg', url):
        name = url.rsplit('/', 1)[-1]
        if workspace_id is not None:
            with core.db() as conn:
                if media_owner(conn, name) != workspace_id:
                    return None
        return core.MEDIA_DIR / 'studio' / name
    # Members see shared works as previews; the studio works from the file behind the preview, under the same checks.
    if url and re.fullmatch(r'/previews/[a-f0-9]{32}\.jpg', url):
        url = '/uploads/' + url.rsplit('/', 1)[-1]
    if url and re.fullmatch(r'/uploads/[a-f0-9]{32}\.jpg', url):
        name = url.rsplit('/', 1)[-1]
        if workspace_id is not None:
            with core.db() as conn:
                if core.upload_owner(conn, name) != workspace_id and not derivable(conn, url):
                    return None
        return core.MEDIA_DIR / name
    if url and re.fullmatch(r'/media/art_[0-9]{2}\.svg', url):
        return Path(__file__).resolve().parents[1] / 'media' / url.rsplit('/', 1)[-1]
    return None


def save_media(data, workspace_id):
    jpeg, _, _, _ = normalize_image(data)
    directory = core.MEDIA_DIR / 'studio'
    directory.mkdir(parents=True, exist_ok=True)
    name = secrets.token_hex(16) + '.jpg'
    (directory / name).write_bytes(jpeg)
    with core.db() as conn:
        conn.execute("INSERT INTO media_files(name,workspace_id,kind,created_at) VALUES(?,?,'studio',?)", (name, workspace_id, time.time()))
    return f'/api/studio/media/{name}'


@router.get('/media/{name}')
def get_media(name: str, request: Request):
    path = source_path(f'/api/studio/media/{name}')
    if not path or not path.is_file():
        raise HTTPException(404, 'artwork_not_found')
    with core.db() as conn:
        owner_ws = media_owner(conn, name)
    core.authorize_media(request, owner_ws)
    return FileResponse(path, media_type='image/jpeg', headers=core.PRIVATE_MEDIA)


@router.post('/media', status_code=201)
async def add_media(request: Request, ctx: Ctx = Depends(editor)):
    core.limiter.hit('upload:' + ctx.workspace_id, 120, 3600)
    data = bytearray()
    async for chunk in request.stream():
        if len(data) + len(chunk) > MAX_UPLOAD_BYTES:
            raise HTTPException(413, 'image_too_large')
        data.extend(chunk)
    return {'url': await run_in_threadpool(save_media, bytes(data), ctx.workspace_id)}


def project_json(row):
    data = dict(row)
    data['document'] = json.loads(data['document'])
    return data


@router.get('/projects')
def list_projects(ctx: Ctx = Depends(viewer)):
    with core.db() as conn:
        return [project_json(row) for row in conn.execute('SELECT * FROM studio_projects WHERE workspace_id=? ORDER BY updated_at DESC', (ctx.workspace_id,)).fetchall()]


def project_values(req, workspace_id):
    path = source_path(req.document.source, workspace_id)
    if req.document.source and (not path or not path.is_file()):
        raise HTTPException(422, 'studioSourceMissing')
    if not core.valid_category(req.document.category):
        raise HTTPException(422, 'invalid_category')
    name = req.name.strip()
    if not name:
        raise HTTPException(422, 'studioNameRequired')
    return name, req.document.model_dump_json()


@router.post('/projects', status_code=201)
def create_project(req: SaveProject, ctx: Ctx = Depends(editor)):
    name, document = project_values(req, ctx.workspace_id)
    project_id = secrets.token_hex(16)
    with core.db() as conn:
        conn.execute('INSERT INTO studio_projects (id,name,document,updated_at,workspace_id) VALUES (?,?,?,?,?)', (project_id, name, document, time.time(), ctx.workspace_id))
        return project_json(conn.execute('SELECT * FROM studio_projects WHERE id=?', (project_id,)).fetchone())


@router.put('/projects/{project_id}')
def update_project(project_id: str, req: EditProject, ctx: Ctx = Depends(editor)):
    name, document = project_values(req, ctx.workspace_id)
    with core.db() as conn:
        result = conn.execute('UPDATE studio_projects SET name=?,document=?,version=version+1,updated_at=? WHERE id=? AND version=? AND workspace_id=?',
                              (name, document, time.time(), project_id, req.version, ctx.workspace_id))
        row = conn.execute('SELECT * FROM studio_projects WHERE id=? AND workspace_id=?', (project_id, ctx.workspace_id)).fetchone()
        if not row:
            raise HTTPException(404, 'studioProjectNotFound')
        if not result.rowcount:
            raise HTTPException(409, 'update_conflict')
        return project_json(row)


def job_json(row):
    job = dict(row)
    config = json.loads(job.pop('config'))
    job.pop('digest')
    job.pop('workspace_id', None)
    return {**job, 'mode': config['mode'], 'layout': config['layout'], 'model': config['model']}


@router.get('/ai/jobs')
def list_jobs(ctx: Ctx = Depends(viewer)):
    with core.db() as conn:
        items = [job_json(row) for row in conn.execute('SELECT * FROM studio_jobs WHERE workspace_id=? ORDER BY created_at DESC LIMIT 20', (ctx.workspace_id,)).fetchall()]
    return {'configured': bool(studio_ai.api_key()), 'model': studio_ai.model_name(), 'jobs': items}


@router.post('/ai/jobs', status_code=202)
def create_job(req: ImageJobRequest, ctx: Ctx = Depends(editor)):
    if not req.consent:
        raise HTTPException(422, 'aiConsentRequired')
    prompt = req.prompt.strip()
    if req.mode == 'generate' and not prompt:
        raise HTTPException(422, 'aiPromptRequired')
    if req.mode == 'style' and not (prompt or req.style != 'natural'):
        raise HTTPException(422, 'aiPromptRequired')
    config = {'mode': req.mode, 'prompt': prompt, 'style': req.style, 'layout': req.layout,
              'source': req.source if req.mode != 'generate' else None, 'model': studio_ai.model_name()}
    digest = hashlib.sha256(json.dumps(config, sort_keys=True).encode()).hexdigest()
    with core.db() as conn:
        conn.begin_immediate()
        previous = conn.execute('SELECT * FROM studio_jobs WHERE request_key=?', (req.request_key,)).fetchone()
        if previous:
            if previous['digest'] != digest or previous['workspace_id'] != ctx.workspace_id:
                raise HTTPException(409, 'update_conflict')
            return job_json(previous)
        if not studio_ai.api_key():
            raise HTTPException(503, 'aiNotConfigured')
        if req.mode != 'generate':
            path = source_path(req.source, ctx.workspace_id)
            if not path or path.suffix != '.jpg' or not path.is_file():
                raise HTTPException(422, 'aiRasterRequired')
        count, = conn.execute("SELECT COUNT(*) FROM studio_jobs WHERE status IN ('queued','running')").fetchone()
        mine, = conn.execute("SELECT COUNT(*) FROM studio_jobs WHERE status IN ('queued','running') AND workspace_id=?", (ctx.workspace_id,)).fetchone()
        if count >= 20 or mine >= 5:
            raise HTTPException(429, 'aiQueueFull')
        job_id, now = secrets.token_hex(16), time.time()
        conn.execute('INSERT INTO studio_jobs (id,request_key,config,digest,status,created_at,updated_at,workspace_id) VALUES (?,?,?,?,?,?,?,?)',
                     (job_id, req.request_key, json.dumps(config), digest, 'queued', now, now, ctx.workspace_id))
        record(ctx, 'ai.job_created', job_id, {'mode': req.mode}, conn=conn)
        return job_json(conn.execute('SELECT * FROM studio_jobs WHERE id=?', (job_id,)).fetchone())


@router.post('/ai/jobs/{job_id}/cancel')
def cancel_job(job_id: str, ctx: Ctx = Depends(editor)):
    with core.db() as conn:
        result = conn.execute("UPDATE studio_jobs SET status='cancelled',updated_at=? WHERE id=? AND status='queued' AND workspace_id=?", (time.time(), job_id, ctx.workspace_id))
        if not result.rowcount:
            raise HTTPException(409, 'aiCannotCancel')
    return {'status': 'cancelled'}


def claim_job():
    with core.db() as conn:
        conn.begin_immediate()
        row = conn.execute("SELECT * FROM studio_jobs WHERE status='queued' ORDER BY created_at LIMIT 1").fetchone()
        if row:
            conn.execute("UPDATE studio_jobs SET status='running',updated_at=? WHERE id=?", (time.time(), row['id']))
            return row['id'], json.loads(row['config']), row['workspace_id'], row['user_id']


def perform_job(config, workspace_id, user_id=None):
    if config['mode'] == 'animate':             # an artist's still picture brought to life (artist_lab.py)
        from . import artist_lab, video_ai
        return artist_lab.save_video(video_ai.animate(config, source_path(config['source']).read_bytes()), user_id)
    path = source_path(config['source'])
    source = path.read_bytes() if path else None
    output = studio_ai.generate_image(config, source)
    if workspace_id is None and user_id:        # an artist's study (artist_lab.py)
        from . import artist_lab
        return artist_lab.save_result(output, user_id)
    return save_media(output, workspace_id)


async def run_queue():
    # External image requests have no safe automatic retry after an interrupted response.
    with core.db() as conn:
        now = time.time()
        from . import ai_creator
        for row in conn.execute("SELECT id FROM studio_jobs WHERE status='running'").fetchall():
            ai_creator.mark_usage(conn, row['id'], 'refunded', now)
        conn.execute("UPDATE studio_jobs SET status='failed',error='aiInterrupted',updated_at=? WHERE status='running'", (now,))
    # Two workers: a video takes minutes and must not hold up every picture behind it.
    await asyncio.gather(worker(), worker())


async def worker():
    while True:
        claimed = claim_job()
        if not claimed:
            await asyncio.sleep(0.75)
            continue
        job_id, config, workspace_id, user_id = claimed
        result, error = None, None
        try:
            result = await asyncio.to_thread(perform_job, config, workspace_id, user_id)
        except studio_ai.ProviderError as exc:
            error = str(exc)
        except (OSError, HTTPException, AttributeError):
            error = 'aiInvalidResult'
        with core.db() as conn:
            now = time.time()
            conn.execute('UPDATE studio_jobs SET status=?,result_url=?,error=?,updated_at=? WHERE id=?',
                         ('failed' if error else 'succeeded', result, error, now, job_id))
            from . import ai_creator
            ai_creator.mark_usage(conn, job_id, 'refunded' if error else 'consumed', now)
