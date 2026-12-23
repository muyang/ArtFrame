"""Image API client for the local Studio worker."""
import base64
import io
import json
import os
import secrets
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from PIL import Image, ImageDraw, ImageOps

from . import config

API_ORIGIN = 'https://api.openai.com/v1/images'
# gpt-image-2 retires on 2027-02-10. Sunburst is OpenAI's base successor for detailed edits and
# outpainting, which are the two jobs this module sends; the model can still be overridden in AI services.
DEFAULT_MODEL = 'gpt-image-2.6-sunburst'
SIZES = {'landscape': (1536, 864), 'portrait': (864, 1536), 'square': (1024, 1024)}
STYLES = {
    'watercolor': 'Use translucent watercolor washes, soft edges and a subtle paper texture.',
    'ink': 'Use expressive Chinese ink washes, controlled negative space and subtle tonal variation.',
    'oil': 'Use layered oil paint and visible brushwork with nuanced colors.',
    'film': 'Use film photography aesthetics, natural colors and subtle film grain.',
}


class ProviderError(Exception):
    pass


def settings() -> dict:
    """The image service: what an administrator saved in Website admin > AI services, else the environment."""
    saved = (config.stored('ai_services') or {}).get('image') or {}
    cost = saved.get('cost_cents')
    try:
        cost_cents = int(cost) if cost is not None else None
    except (TypeError, ValueError):
        cost_cents = None
    return {'base_url': (saved.get('base_url') or os.getenv('ARTFRAME_IMAGE_API_URL') or API_ORIGIN).rstrip('/'),
            'api_key': (saved.get('api_key') or os.getenv('ARTFRAME_OPENAI_API_KEY') or os.getenv('OPENAI_API_KEY') or '').strip(),
            'model': saved.get('model') or os.getenv('ARTFRAME_IMAGE_MODEL') or DEFAULT_MODEL,
            'cost_cents': cost_cents}


def api_key():
    return settings()['api_key']


def model_name():
    return settings()['model']


def png_bytes(image):
    output = io.BytesIO()
    image.save(output, 'PNG')
    return output.getvalue()


def outpaint_canvas(source, size):
    """Keep the entire original image and expose the new surrounding area to the model."""
    with Image.open(io.BytesIO(source)) as image:
        original = ImageOps.contain(image.convert('RGB'), tuple(round(value * 0.8) for value in size))
    x, y = ((size[i] - original.size[i]) // 2 for i in range(2))
    canvas = Image.new('RGB', size, '#eeeeee')
    canvas.paste(original, (x, y))
    mask = Image.new('RGBA', size, (0, 0, 0, 0))
    ImageDraw.Draw(mask).rectangle((x, y, x + original.width - 1, y + original.height - 1), fill=(255, 255, 255, 255))
    return png_bytes(canvas), png_bytes(mask)


def multipart(fields, files):
    boundary = secrets.token_hex(24)
    chunks = []
    for key, value in fields.items():
        chunks.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{key}"\r\n\r\n{value}\r\n'.encode())
    for key, filename, kind, data in files:
        chunks.extend([f'--{boundary}\r\nContent-Disposition: form-data; name="{key}"; filename="{filename}"\r\nContent-Type: {kind}\r\n\r\n'.encode(), data, b'\r\n'])
    chunks.append(f'--{boundary}--\r\n'.encode())
    return b''.join(chunks), f'multipart/form-data; boundary={boundary}'


def generate_image(job, source):
    service = settings()
    key = service['api_key']
    if not key:
        raise ProviderError('aiNotConfigured')
    size = SIZES[job['layout']]
    direction = [job['prompt'], STYLES.get(job['style'], '')]
    if job['mode'] == 'style':
        direction.append('Apply the visual treatment to the reference. Preserve the subject and composition.')
    elif job['mode'] == 'outpaint':
        direction.append('Continue the scene naturally in the transparent-mask area. Preserve the supplied center and avoid adding borders or text.')
    fields = {'model': job['model'], 'size': f'{size[0]}x{size[1]}', 'quality': 'medium', 'n': 1,
              'output_format': 'jpeg', 'prompt': '\n'.join(part for part in direction if part)}
    if source is None:
        endpoint, data, content_type = 'generations', json.dumps(fields).encode(), 'application/json'
    else:
        endpoint = 'edits'
        if job['mode'] == 'outpaint':
            expanded, mask = outpaint_canvas(source, size)
            files = [('image[]', 'canvas.png', 'image/png', expanded), ('mask', 'mask.png', 'image/png', mask)]
        else:
            files = [('image[]', 'reference.jpg', 'image/jpeg', source)]
        data, content_type = multipart(fields, files)
    request = Request(f"{service['base_url']}/{endpoint}", data=data, headers={'Authorization': f'Bearer {key}', 'Content-Type': content_type})
    try:
        with urlopen(request, timeout=180) as response:
            payload = json.loads(response.read(24 * 1024 * 1024))
        return base64.b64decode(payload['data'][0]['b64_json'], validate=True)
    except HTTPError as error:
        if error.code in (401, 403):
            raise ProviderError('aiProviderAccess') from error
        if error.code == 429:
            raise ProviderError('aiProviderQuota') from error
        if error.code in (400, 422):
            raise ProviderError('aiProviderRejected') from error
        raise ProviderError('aiProviderUnavailable') from error
    except (URLError, TimeoutError, OSError, ValueError, KeyError, IndexError, TypeError) as error:
        raise ProviderError('aiProviderUnavailable') from error
