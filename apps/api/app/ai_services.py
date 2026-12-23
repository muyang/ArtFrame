"""Website admin > AI services: which image and video models the platform uses, and their API keys.

Stored in platform_settings under `ai_services`; a field left empty falls back to the environment
(ARTFRAME_OPENAI_API_KEY, ARTFRAME_IMAGE_MODEL, ARTFRAME_VIDEO_API_KEY, ...). Keys are never returned: only whether one
is set and its last four characters. They are stored as entered in the database, like other platform settings.
"""
import json
import re
import time
from typing import Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from . import config, studio_ai, video_ai
from . import main as core
from .auth import Ctx
from .platform_admin import platform_admin, platform_record

admin = APIRouter(tags=['Website admin'])
KEY = 'ai_services'
RATIO = re.compile(r'^[0-9a-z:]{1,16}$')


class ImageService(BaseModel):
    base_url: Optional[str] = Field(default=None, max_length=200)
    model: Optional[str] = Field(default=None, max_length=80)
    # None keeps the saved key; '' removes it (back to the environment).
    api_key: Optional[str] = Field(default=None, max_length=400)
    # Internal cost estimate in CNY cents: per image, or per second for video. None means not configured.
    cost_cents: Optional[int] = Field(default=None, ge=0, le=1_000_000)


class VideoService(ImageService):
    ratios: Optional[Dict[str, str]] = None
    durations: Optional[List[int]] = Field(default=None, min_length=1, max_length=6)


class ServicesRequest(BaseModel):
    image: Optional[ImageService] = None
    video: Optional[VideoService] = None


def hint(key: str) -> str:
    return '••••' + key[-4:] if len(key) >= 8 else ('••••' if key else '')


def out() -> dict:
    saved = config.stored(KEY) or {}
    image, video = studio_ai.settings(), video_ai.settings()

    def service(kind, effective, defaults):
        mine = saved.get(kind) or {}
        return {'base_url': effective['base_url'], 'model': effective['model'], 'configured': bool(effective['api_key']),
                'key_hint': hint(effective['api_key']), 'key_source': 'admin' if mine.get('api_key') else 'environment' if effective['api_key'] else None,
                'cost_cents': effective.get('cost_cents'),
                'defaults': defaults}
    return {'image': service('image', image, {'base_url': studio_ai.API_ORIGIN, 'model': studio_ai.DEFAULT_MODEL}),
            'video': {**service('video', video, {'base_url': video_ai.DEFAULTS['base_url'], 'model': video_ai.DEFAULTS['model']}),
                      'ratios': video['ratios'], 'durations': video['durations'], 'protocol': 'runway'}}


@admin.get('/ai-services')
def get_services(ctx: Ctx = Depends(platform_admin)):
    return out()


@admin.put('/ai-services')
def put_services(req: ServicesRequest, ctx: Ctx = Depends(platform_admin)):
    saved = config.stored(KEY) or {}
    changed = []
    for kind in ('image', 'video'):
        patch = getattr(req, kind)
        if patch is None:
            continue
        mine = dict(saved.get(kind) or {})
        for name, value in patch.model_dump(exclude_unset=True).items():
            if value is None:
                if name == 'cost_cents':
                    if mine.pop(name, None) is not None:
                        changed.append(f'{kind}.{name}')
                continue
            if name in ('base_url', 'model', 'api_key'):
                value = value.strip()
                if name == 'base_url' and value and not re.match(r'^https://[A-Za-z0-9.-]+(:\d+)?(/[A-Za-z0-9._~/-]*)?$', value):
                    raise HTTPException(422, 'ai_service_url_invalid')
            elif name == 'ratios':
                if set(value) - {'landscape', 'portrait', 'square'} or not all(RATIO.match(v) for v in value.values()):
                    raise HTTPException(422, 'ai_service_ratio_invalid')
            elif name == 'durations':
                if not all(2 <= v <= 30 for v in value):
                    raise HTTPException(422, 'ai_service_duration_invalid')
                value = sorted(set(value))
            if value in ('', {}, []):
                mine.pop(name, None)
            else:
                mine[name] = value
            changed.append(f'{kind}.{name}')
        saved[kind] = mine
    with core.db() as conn:
        conn.execute('''INSERT INTO platform_settings(key,value,updated_by,updated_at) VALUES(?,?,?,?)
                        ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated_by=excluded.updated_by, updated_at=excluded.updated_at''',
                     (KEY, json.dumps(saved), ctx.user_id, time.time()))
        if changed:     # the names of what changed, never the key itself
            platform_record(ctx, 'ai_services.updated', ','.join(sorted(changed)), {'fields': sorted(changed)}, conn=conn)
    return out()
