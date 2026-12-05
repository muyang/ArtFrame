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

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool

from . import main as core, studio_ai
from .media import MAX_UPLOAD_BYTES, normalize_image

router = APIRouter(prefix='/api/studio', tags=['Studio'])
Layout = Literal['landscape', 'portrait', 'square']


def initialize_studio(conn):
    conn.executescript('''
    CREATE TABLE IF NOT EXISTS studio_projects (
      id TEXT PRIMARY KEY, name TEXT NOT NULL, document TEXT NOT NULL, version INTEGER NOT NULL DEFAULT 1,
      updated_at REAL NOT NULL
    );
    CREATE TABLE IF NOT EXISTS studio_jobs (
      id TEXT PRIMARY KEY, request_key TEXT NOT NULL UNIQUE, config TEXT NOT NULL, digest TEXT NOT NULL,
      status TEXT NOT NULL, result_url TEXT, error TEXT, created_at REAL NOT NULL, updated_at REAL NOT NULL
    );
    CREATE INDEX IF NOT EXISTS studio_jobs_pending ON studio_jobs(status,created_at);
    ''')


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


def source_path(url):
    """Only registered local image path patterns are readable by the provider worker."""
    if url and re.fullmatch(r'/api/studio/media/[a-f0-9]{32}\.jpg', url):
        return core.MEDIA_DIR / 'studio' / url.rsplit('/', 1)[-1]
    if url and re.fullmatch(r'/uploads/[a-f0-9]{32}\.jpg', url):
        return core.MEDIA_DIR / url.rsplit('/', 1)[-1]
    if url and re.fullmatch(r'/media/art_[0-9]{2}\.svg', url):
        return Path(__file__).resolve().parents[1] / 'media' / url.rsplit('/', 1)[-1]
    return None


def save_media(data):
    jpeg, _, _, _ = normalize_image(data)
    directory = core.MEDIA_DIR / 'studio'
    directory.mkdir(parents=True, exist_ok=True)
    name = secrets.token_hex(16) + '.jpg'
    (directory / name).write_bytes(jpeg)
    return f'/api/studio/media/{name}'


@router.get('/media/{name}')
def get_media(name: str):
    path = source_path(f'/api/studio/media/{name}')
    if not path or not path.is_file():
        raise HTTPException(404, 'artwork_not_found')
    return FileResponse(path, media_type='image/jpeg', headers={'Cache-Control': 'private, max-age=31536000, immutable', 'X-Content-Type-Options': 'nosniff'})


@router.post('/media', status_code=201)
async def add_media(request: Request):
    data = bytearray()
    async for chunk in request.stream():
        if len(data) + len(chunk) > MAX_UPLOAD_BYTES:
            raise HTTPException(413, 'image_too_large')
        data.extend(chunk)
    return {'url': await run_in_threadpool(save_media, bytes(data))}


def project_json(row):
    data = dict(row)
    data['document'] = json.loads(data['document'])
    return data


@router.get('/projects')
def list_projects():
    with core.db() as conn:
        return [project_json(row) for row in conn.execute('SELECT * FROM studio_projects ORDER BY updated_at DESC')]


def project_values(req):
    path = source_path(req.document.source)
    if req.document.source and (not path or not path.is_file()):
        raise HTTPException(422, 'studioSourceMissing')
    if req.document.category not in core.CATEGORIES:
        raise HTTPException(422, 'invalid_category')
    name = req.name.strip()
    if not name:
        raise HTTPException(422, 'studioNameRequired')
    return name, req.document.model_dump_json()


@router.post('/projects', status_code=201)
def create_project(req: SaveProject):
    name, document = project_values(req)
    project_id = secrets.token_hex(16)
    with core.db() as conn:
        conn.execute('INSERT INTO studio_projects (id,name,document,updated_at) VALUES (?,?,?,?)', (project_id, name, document, time.time()))
        return project_json(conn.execute('SELECT * FROM studio_projects WHERE id=?', (project_id,)).fetchone())


@router.put('/projects/{project_id}')
def update_project(project_id: str, req: EditProject):
    name, document = project_values(req)
    with core.db() as conn:
        result = conn.execute('UPDATE studio_projects SET name=?,document=?,version=version+1,updated_at=? WHERE id=? AND version=?',
                              (name, document, time.time(), project_id, req.version))
        row = conn.execute('SELECT * FROM studio_projects WHERE id=?', (project_id,)).fetchone()
        if not row:
            raise HTTPException(404, 'studioProjectNotFound')
        if not result.rowcount:
            raise HTTPException(409, 'update_conflict')
        return project_json(row)


def job_json(row):
    job = dict(row)
    config = json.loads(job.pop('config'))
    job.pop('digest')
    return {**job, 'mode': config['mode'], 'layout': config['layout'], 'model': config['model']}


@router.get('/ai/jobs')
def list_jobs():
    with core.db() as conn:
        items = [job_json(row) for row in conn.execute('SELECT * FROM studio_jobs ORDER BY created_at DESC LIMIT 20')]
    return {'configured': bool(studio_ai.api_key()), 'model': studio_ai.model_name(), 'jobs': items}


@router.post('/ai/jobs', status_code=202)
def create_job(req: ImageJobRequest):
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
        conn.execute('BEGIN IMMEDIATE')
        previous = conn.execute('SELECT * FROM studio_jobs WHERE request_key=?', (req.request_key,)).fetchone()
        if previous:
            if previous['digest'] != digest:
                raise HTTPException(409, 'update_conflict')
            return job_json(previous)
        if not studio_ai.api_key():
            raise HTTPException(503, 'aiNotConfigured')
        if req.mode != 'generate':
            path = source_path(req.source)
            if not path or path.suffix != '.jpg' or not path.is_file():
                raise HTTPException(422, 'aiRasterRequired')
        count, = conn.execute("SELECT COUNT(*) FROM studio_jobs WHERE status IN ('queued','running')").fetchone()
        if count >= 5:
            raise HTTPException(429, 'aiQueueFull')
        job_id, now = secrets.token_hex(16), time.time()
        conn.execute('INSERT INTO studio_jobs (id,request_key,config,digest,status,created_at,updated_at) VALUES (?,?,?,?,?,?,?)',
                     (job_id, req.request_key, json.dumps(config), digest, 'queued', now, now))
        return job_json(conn.execute('SELECT * FROM studio_jobs WHERE id=?', (job_id,)).fetchone())


@router.post('/ai/jobs/{job_id}/cancel')
def cancel_job(job_id: str):
    with core.db() as conn:
        result = conn.execute("UPDATE studio_jobs SET status='cancelled',updated_at=? WHERE id=? AND status='queued'", (time.time(), job_id))
        if not result.rowcount:
            raise HTTPException(409, 'aiCannotCancel')
    return {'status': 'cancelled'}


def claim_job():
    if not studio_ai.api_key():
        return None
    with core.db() as conn:
        conn.execute('BEGIN IMMEDIATE')
        row = conn.execute("SELECT * FROM studio_jobs WHERE status='queued' ORDER BY created_at LIMIT 1").fetchone()
        if row:
            conn.execute("UPDATE studio_jobs SET status='running',updated_at=? WHERE id=?", (time.time(), row['id']))
            return row['id'], json.loads(row['config'])


def perform_job(config):
    path = source_path(config['source'])
    source = path.read_bytes() if path else None
    output = studio_ai.generate_image(config, source)
    return save_media(output)


async def run_queue():
    # External image requests have no safe automatic retry after an interrupted response.
    with core.db() as conn:
        conn.execute("UPDATE studio_jobs SET status='failed',error='aiInterrupted',updated_at=? WHERE status='running'", (time.time(),))
    while True:
        claimed = claim_job()
        if not claimed:
            await asyncio.sleep(0.75)
            continue
        job_id, config = claimed
        result, error = None, None
        try:
            result = await asyncio.to_thread(perform_job, config)
        except studio_ai.ProviderError as exc:
            error = str(exc)
        except (OSError, HTTPException):
            error = 'aiInvalidResult'
        with core.db() as conn:
            conn.execute('UPDATE studio_jobs SET status=?,result_url=?,error=?,updated_at=? WHERE id=?',
                         ('failed' if error else 'succeeded', result, error, time.time(), job_id))
