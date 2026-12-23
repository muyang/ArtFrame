"""Image-to-video client for the artist's AI lab ("image to live").

Speaks the Runway API (POST /v1/image_to_video, GET /v1/tasks/{id}); the service, key and model are set by an
administrator in Website admin > AI services (ai_services.py), or by ARTFRAME_VIDEO_API_KEY / ARTFRAME_VIDEO_MODEL.
"""
import base64
import io
import json
import os
import time
from urllib.error import HTTPError, URLError
from urllib.parse import urlparse
from urllib.request import Request, urlopen

from PIL import Image

from . import config
from .studio_ai import ProviderError

API_VERSION = '2024-11-06'
DEFAULTS = {'base_url': 'https://api.dev.runwayml.com', 'model': 'gen4_turbo',
            'ratios': {'landscape': '1280:720', 'portrait': '720:1280', 'square': '960:960'}, 'durations': [5, 10]}
MAX_IMAGE_BYTES = 3_300_000          # a data URI may be 5 MB once base64-encoded
MAX_VIDEO_BYTES = 64 * 1024 * 1024
POLL_SECONDS, WAIT_SECONDS = 6, 15 * 60
MOTION = ('Bring this still artwork to life with slow, subtle, natural motion. Keep the composition, colours and style of the '
          'original exactly. Do not add objects, people or text, and do not cut to another shot.')


def settings() -> dict:
    saved = (config.stored('ai_services') or {}).get('video') or {}
    ratios = {**DEFAULTS['ratios'], **(saved.get('ratios') or {})}
    cost = saved.get('cost_cents')
    try:
        cost_cents = int(cost) if cost is not None else None
    except (TypeError, ValueError):
        cost_cents = None
    return {'base_url': (saved.get('base_url') or os.getenv('ARTFRAME_VIDEO_API_URL') or DEFAULTS['base_url']).rstrip('/'),
            'api_key': (saved.get('api_key') or os.getenv('ARTFRAME_VIDEO_API_KEY') or '').strip(),
            'model': saved.get('model') or os.getenv('ARTFRAME_VIDEO_MODEL') or DEFAULTS['model'],
            'ratios': ratios, 'durations': saved.get('durations') or DEFAULTS['durations'], 'cost_cents': cost_cents}


def layout_of(width: int, height: int) -> str:
    ratio = width / height
    return 'landscape' if ratio > 1.2 else 'portrait' if ratio < 0.83 else 'square'


def data_uri(source: bytes) -> str:
    with Image.open(io.BytesIO(source)) as image:
        image = image.convert('RGB')
        edge, quality = 1920, 90
        while True:
            copy = image.copy()
            copy.thumbnail((edge, edge))
            output = io.BytesIO()
            copy.save(output, 'JPEG', quality=quality)
            if output.tell() <= MAX_IMAGE_BYTES or edge <= 640:
                break
            edge, quality = int(edge * 0.8), 85
    return 'data:image/jpeg;base64,' + base64.b64encode(output.getvalue()).decode()


def call(cfg: dict, method: str, path: str, body=None) -> dict:
    request = Request(cfg['base_url'] + path, method=method, data=json.dumps(body).encode() if body is not None else None,
                      headers={'Authorization': 'Bearer ' + cfg['api_key'], 'X-Runway-Version': API_VERSION, 'Content-Type': 'application/json'})
    try:
        with urlopen(request, timeout=60) as response:
            return json.loads(response.read(4 * 1024 * 1024))
    except HTTPError as error:
        if error.code in (401, 403):
            raise ProviderError('aiProviderAccess') from error
        if error.code == 429:
            raise ProviderError('aiProviderQuota') from error
        if error.code in (400, 422):
            raise ProviderError('aiProviderRejected') from error
        raise ProviderError('aiProviderUnavailable') from error
    except (URLError, TimeoutError, OSError, ValueError) as error:
        raise ProviderError('aiProviderUnavailable') from error


def download(url: str) -> bytes:
    if urlparse(url).scheme != 'https':
        raise ProviderError('aiInvalidResult')
    try:
        with urlopen(Request(url), timeout=180) as response:
            data = response.read(MAX_VIDEO_BYTES + 1)
    except (HTTPError, URLError, TimeoutError, OSError) as error:
        raise ProviderError('aiProviderUnavailable') from error
    if len(data) > MAX_VIDEO_BYTES:
        raise ProviderError('aiInvalidResult')
    return data


def animate(job: dict, source: bytes, sleep=time.sleep) -> bytes:
    """Ask the video service to animate one still picture; wait for it and return the MP4."""
    cfg = settings()
    if not cfg['api_key']:
        raise ProviderError('aiNotConfigured')
    body = {'model': job['model'], 'promptImage': data_uri(source), 'ratio': cfg['ratios'][job['layout']], 'duration': job['seconds'],
            'promptText': (MOTION + (' ' + job['prompt'] if job['prompt'] else ''))[:1000]}
    try:
        task_id = call(cfg, 'POST', '/v1/image_to_video', body)['id']
        deadline = time.time() + WAIT_SECONDS
        while True:
            task = call(cfg, 'GET', '/v1/tasks/' + task_id)
            status = task['status']
            if status == 'SUCCEEDED':
                return download(task['output'][0])
            if status in ('FAILED', 'CANCELLED'):
                raise ProviderError('aiVideoFailed')
            if time.time() > deadline:
                raise ProviderError('aiVideoTimeout')
            sleep(POLL_SECONDS)
    except (KeyError, IndexError, TypeError) as error:
        raise ProviderError('aiProviderUnavailable') from error
