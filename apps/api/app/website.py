"""The buyer website's editable content, managed in the content console's website editor.

Documents:
- `site`: site-wide settings - theme, brand, navigation and account button, footer, top banner, SEO, and text overrides
  for the website's buttons and labels.
- `page:<slug>`: a page as an ordered list of content blocks. `home`, `frames`, `art` and `help` are built in; other
  slugs are custom pages served at /<locale>/p/<slug>.

Each document has an unpublished draft and a published version. A published value of NULL means "the website's built-in
defaults" (the web app owns those, in both languages). Every publish is kept as a revision so it can be restored.
Images for blocks are uploaded here, re-encoded, and served publicly.

- `router` (mounted at /api/v1): the published website (public) and its images.
- `admin` (mounted at /api/v1/admin, staff role 'admin', console origin only): drafts, publishing, history, pages, images.

Content is free-form JSON so the editor can grow new block types without API changes, but it is bounded and checked:
sizes and depth are capped, block types are known, and every link, image and colour field must be safe to render.
"""
from __future__ import annotations

import io
import json
import math
import re
import secrets
import time
import warnings
from typing import Any, Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse
from PIL import Image, ImageOps, UnidentifiedImageError
from pydantic import BaseModel, Field

from . import main as core
from .auth import Ctx, limiter, platform_admin, platform_record

router = APIRouter(tags=['Website'])
admin = APIRouter(tags=['Admin portal'])

BUILTIN_PAGES = ('home', 'frames', 'art', 'artists', 'membership', 'help', 'terms', 'privacy')
BLOCK_TYPES = {'galaxy', 'hero', 'text', 'image_text', 'image', 'gallery', 'products', 'art', 'steps', 'features', 'faq',
               'cta', 'quote', 'contact', 'spacer'}
SITE_SECTIONS = {'theme', 'brand', 'nav', 'footer', 'banner', 'seo', 'labels'}
MAX_CONTENT_BYTES = 300_000
MAX_BLOCKS = 80
MAX_CUSTOM_PAGES = 50
KEEP_REVISIONS = 30
MAX_ASSET_BYTES = 12 * 1024 * 1024
ASSET_EDGE = 2400
ASSET_PIXELS = 40_000_000

SLUG = re.compile(r'[a-z0-9](?:[a-z0-9-]{0,38}[a-z0-9])?')
FIELD = re.compile(r'[A-Za-z_][A-Za-z0-9_]{0,40}')
LABEL_KEY = re.compile(r'[A-Za-z0-9_]{1,80}')
BLOCK_ID = re.compile(r'[A-Za-z0-9_-]{1,40}')
COLOR = re.compile(r'#[0-9a-fA-F]{6}')
ASSET_FILE = re.compile(r'[a-f0-9]{24}\.(?:jpg|png)')
ASSET_PATH = re.compile(r'/api/v1/website/assets/[a-f0-9]{24}\.(?:jpg|png)')
# Links: a path on the website (/frames, /p/about, /help#faq), an anchor, the web, e-mail, phone,
# or a path on the content console (console:/console?mode=artist).
LINK = re.compile(r'tel:[+0-9 ()-]{3,30}|(?:/(?![/\\])|#|https?://|mailto:|console:/(?![/\\]))[^\s<>"\'`\\]*')
COLOR_FIELDS = {'accent', 'background', 'surface', 'ink', 'color'}
PUBLIC_ASSET = {'Cache-Control': 'public, max-age=31536000, immutable', 'X-Content-Type-Options': 'nosniff'}


def assets_dir():
    return core.MEDIA_DIR / 'site'


# ---------------------------------------------------------------- content checks

def check_value(value: Any, key: str = '', depth: int = 0, labels: bool = False) -> None:
    """Walk a content value: bounded sizes and depth; links, images and colours safe to render."""
    if depth > 10:
        raise HTTPException(422, 'invalid_content')
    if isinstance(value, dict):
        if len(value) > 1200:
            raise HTTPException(422, 'invalid_content')
        for name, item in value.items():
            if not isinstance(name, str) or not (LABEL_KEY if labels else FIELD).fullmatch(name):
                raise HTTPException(422, 'invalid_content')
            check_value(item, name, depth + 1)
    elif isinstance(value, list):
        if len(value) > 100:
            raise HTTPException(422, 'invalid_content')
        for item in value:
            check_value(item, key, depth + 1)
    elif isinstance(value, str):
        if len(value) > 8000:
            raise HTTPException(422, 'content_too_large')
        if key == 'href' and value and (len(value) > 500 or not LINK.fullmatch(value)):
            raise HTTPException(422, 'invalid_link')
        if key == 'image' and value and not (ASSET_PATH.fullmatch(value) or (value.startswith('https://') and LINK.fullmatch(value) and len(value) <= 500)):
            raise HTTPException(422, 'invalid_image')
        if key in COLOR_FIELDS and value and not COLOR.fullmatch(value):
            raise HTTPException(422, 'invalid_color')
    elif isinstance(value, bool) or value is None:
        pass
    elif isinstance(value, (int, float)):
        if not math.isfinite(value) or abs(value) > 1e9:
            raise HTTPException(422, 'invalid_content')
    else:
        raise HTTPException(422, 'invalid_content')


def check_content(kind: str, content: Optional[dict]) -> Optional[str]:
    """Validate a site or page document and return it as stored JSON. None (= built-in defaults) is allowed."""
    if content is None:
        return 'null'
    text = json.dumps(content, ensure_ascii=False, separators=(',', ':'))
    if len(text.encode()) > MAX_CONTENT_BYTES:
        raise HTTPException(413, 'content_too_large')
    if kind == 'site':
        if not set(content) <= SITE_SECTIONS:
            raise HTTPException(422, 'invalid_content')
        labels = content.get('labels', {})
        if not isinstance(labels, dict):
            raise HTTPException(422, 'invalid_content')
        for name, value in labels.items():
            if not LABEL_KEY.fullmatch(name) or not isinstance(value, dict) or not set(value) <= {'zh', 'en'} \
                    or not all(isinstance(v, str) and len(v) <= 2000 for v in value.values()):
                raise HTTPException(422, 'invalid_content')
        check_value({k: v for k, v in content.items() if k != 'labels'})
        return text
    blocks = content.get('blocks')
    if not isinstance(blocks, list) or len(blocks) > MAX_BLOCKS:
        raise HTTPException(422, 'invalid_content')
    seen = set()
    for block in blocks:
        if not isinstance(block, dict) or block.get('type') not in BLOCK_TYPES or not isinstance(block.get('id'), str) \
                or not BLOCK_ID.fullmatch(block['id']) or block['id'] in seen:
            raise HTTPException(422, 'invalid_block')
        seen.add(block['id'])
    check_value(content)
    return text


def loads(text: Optional[str]):
    return None if text is None else json.loads(text)


# ---------------------------------------------------------------- public website

@router.get('/website')
def website():
    """Public: the published website. `site` and each built-in page are null while they use the built-in defaults;
    custom pages appear once published."""
    with core.db() as conn:
        rows = conn.execute('SELECT key, kind, published, published_at FROM site_documents ORDER BY key').fetchall()
    site, pages, stamp = None, {}, 0.0
    for row in rows:
        stamp = max(stamp, row['published_at'] or 0)
        if row['kind'] == 'site':
            site = loads(row['published'])
            continue
        slug = row['key'][5:]
        if slug in BUILTIN_PAGES or row['published'] is not None:
            pages[slug] = loads(row['published'])
    return {'site': site, 'pages': pages, 'published_at': stamp or None}


@router.get('/website/assets/{file}')
def website_asset(file: str):
    """Public: an image uploaded for the website (re-encoded, metadata removed)."""
    path = assets_dir() / file
    if not ASSET_FILE.fullmatch(file) or not path.is_file():
        raise HTTPException(404, 'asset_not_found')
    return FileResponse(path, media_type='image/png' if file.endswith('.png') else 'image/jpeg', headers=PUBLIC_ASSET)


# ---------------------------------------------------------------- console: documents

class DraftRequest(BaseModel):
    content: Optional[dict] = None
    revision: int = Field(ge=0)


class RevisionRequest(BaseModel):
    revision: int = Field(ge=0)


class PageRequest(BaseModel):
    slug: str = Field(min_length=1, max_length=40)
    content: dict


DOC_SQL = '''SELECT d.*, u.name AS updated_by_name, p.name AS published_by_name FROM site_documents d
             LEFT JOIN users u ON u.id=d.updated_by LEFT JOIN users p ON p.id=d.published_by'''


def doc_out(row) -> dict:
    page = row['kind'] == 'page'
    slug = row['key'][5:] if page else None
    return {'key': row['key'], 'kind': row['kind'], 'slug': slug, 'builtin': not page or slug in BUILTIN_PAGES,
            'draft': loads(row['draft']), 'has_draft': row['draft'] is not None, 'published': loads(row['published']),
            'live': not page or slug in BUILTIN_PAGES or row['published'] is not None, 'revision': row['revision'],
            'updated_at': row['updated_at'], 'updated_by_name': row['updated_by_name'],
            'published_at': row['published_at'], 'published_by_name': row['published_by_name']}


def get_doc(conn, key: str):
    row = conn.execute(DOC_SQL + ' WHERE d.key=?', (key,)).fetchone()
    if not row:
        raise HTTPException(404, 'document_not_found')
    return row


@admin.get('/website')
def documents(ctx: Ctx = Depends(platform_admin)):
    """Every website document with its draft and published content, for the website editor."""
    with core.db() as conn:
        rows = conn.execute(DOC_SQL + " ORDER BY CASE WHEN d.kind='site' THEN 0 ELSE 1 END, d.created_at, d.key").fetchall()
    order = {f'page:{slug}': i for i, slug in enumerate(BUILTIN_PAGES)}
    items = sorted((doc_out(r) for r in rows), key=lambda d: (d['kind'] != 'site', order.get(d['key'], 99)))
    return {'documents': items}


@admin.put('/website/documents/{key}')
def save_draft(key: str, req: DraftRequest, ctx: Ctx = Depends(platform_admin)):
    """Save a draft (not yet visible on the website). `revision` must be the one the editor loaded (else 409 edit_conflict).
    `content: null` drafts a return to the built-in defaults."""
    limiter.hit('website-save:' + ctx.user_id, 1200, 3600)
    with core.db() as conn:
        row = get_doc(conn, key)
        text = check_content(row['kind'], req.content)
        changed = conn.execute('UPDATE site_documents SET draft=?, revision=revision+1, updated_by=?, updated_at=? WHERE key=? AND revision=?',
                               (text, ctx.user_id, time.time(), key, req.revision)).rowcount
        if not changed:
            raise HTTPException(409, 'edit_conflict')
        return doc_out(get_doc(conn, key))


@admin.post('/website/documents/{key}/publish')
def publish(key: str, req: RevisionRequest, ctx: Ctx = Depends(platform_admin)):
    """Make the draft live and keep it in the history."""
    now = time.time()
    with core.db() as conn:
        row = get_doc(conn, key)
        if row['revision'] != req.revision:
            raise HTTPException(409, 'edit_conflict')
        if row['draft'] is None:
            raise HTTPException(409, 'nothing_to_publish')
        published = None if row['draft'] == 'null' else row['draft']
        conn.execute('''UPDATE site_documents SET published=?, draft=NULL, revision=revision+1, published_by=?, published_at=?
                        WHERE key=?''', (published, ctx.user_id, now, key))
        conn.execute('INSERT INTO site_revisions(id,key,content,published_by,published_at) VALUES(?,?,?,?,?)',
                     ('rev_' + secrets.token_hex(10), key, published, ctx.user_id, now))
        old = conn.execute('SELECT id FROM site_revisions WHERE key=? ORDER BY published_at DESC, id DESC', (key,)).fetchall()[KEEP_REVISIONS:]
        for stale in old:
            conn.execute('DELETE FROM site_revisions WHERE id=?', (stale['id'],))
        platform_record(ctx, 'website.published', key, {'defaults': published is None}, conn=conn)
        return doc_out(get_doc(conn, key))


@admin.delete('/website/documents/{key}/draft')
def discard_draft(key: str, ctx: Ctx = Depends(platform_admin)):
    """Throw the draft away; the website keeps showing the published version."""
    with core.db() as conn:
        get_doc(conn, key)
        conn.execute('UPDATE site_documents SET draft=NULL, revision=revision+1, updated_by=?, updated_at=? WHERE key=?',
                     (ctx.user_id, time.time(), key))
        return doc_out(get_doc(conn, key))


@admin.get('/website/documents/{key}/revisions')
def revisions(key: str, ctx: Ctx = Depends(platform_admin)):
    """Earlier published versions, newest first (the first one is what is live now)."""
    with core.db() as conn:
        get_doc(conn, key)
        rows = conn.execute('''SELECT r.id, r.published_at, r.content IS NULL AS defaults, u.name AS published_by_name
                               FROM site_revisions r LEFT JOIN users u ON u.id=r.published_by
                               WHERE r.key=? ORDER BY r.published_at DESC, r.id DESC''', (key,)).fetchall()
    return [{'id': r['id'], 'published_at': r['published_at'], 'defaults': bool(r['defaults']), 'published_by_name': r['published_by_name']} for r in rows]


@admin.post('/website/documents/{key}/revisions/{revision_id}/restore')
def restore(key: str, revision_id: str, ctx: Ctx = Depends(platform_admin)):
    """Copy an earlier version into the draft, to check in the preview and publish again."""
    with core.db() as conn:
        get_doc(conn, key)
        rev = conn.execute('SELECT content FROM site_revisions WHERE id=? AND key=?', (revision_id, key)).fetchone()
        if not rev:
            raise HTTPException(404, 'revision_not_found')
        conn.execute('UPDATE site_documents SET draft=?, revision=revision+1, updated_by=?, updated_at=? WHERE key=?',
                     (rev['content'] if rev['content'] is not None else 'null', ctx.user_id, time.time(), key))
        platform_record(ctx, 'website.restored', key, {'revision': revision_id}, conn=conn)
        return doc_out(get_doc(conn, key))


@admin.post('/website/pages', status_code=201)
def create_page(req: PageRequest, ctx: Ctx = Depends(platform_admin)):
    """A new custom page at /<locale>/p/<slug>, as a draft until it is published."""
    slug = req.slug.strip().lower()
    if not SLUG.fullmatch(slug) or slug in BUILTIN_PAGES:
        raise HTTPException(422, 'invalid_slug')
    text = check_content('page', req.content)
    now = time.time()
    with core.db() as conn:
        if conn.execute("SELECT COUNT(*) AS n FROM site_documents WHERE kind='page'").fetchone()['n'] >= MAX_CUSTOM_PAGES + len(BUILTIN_PAGES):
            raise HTTPException(409, 'too_many_pages')
        if conn.execute('SELECT 1 FROM site_documents WHERE key=?', (f'page:{slug}',)).fetchone():
            raise HTTPException(409, 'page_exists')
        conn.execute('INSERT INTO site_documents(key,kind,draft,revision,updated_by,updated_at,created_at) VALUES(?,?,?,?,?,?,?)',
                     (f'page:{slug}', 'page', text, 1, ctx.user_id, now, now))
        platform_record(ctx, 'website.page_created', f'page:{slug}', conn=conn)
        return doc_out(get_doc(conn, f'page:{slug}'))


@admin.delete('/website/documents/{key}')
def delete_page(key: str, ctx: Ctx = Depends(platform_admin)):
    """Delete a custom page and its history. Built-in pages cannot be deleted (reset them to defaults instead)."""
    with core.db() as conn:
        row = get_doc(conn, key)
        if row['kind'] != 'page' or key[5:] in BUILTIN_PAGES:
            raise HTTPException(409, 'builtin_page')
        conn.execute('DELETE FROM site_revisions WHERE key=?', (key,))
        conn.execute('DELETE FROM site_documents WHERE key=?', (key,))
        platform_record(ctx, 'website.page_deleted', key, conn=conn)
    return {'status': 'deleted'}


# ---------------------------------------------------------------- console: images

def encode_asset(data: bytes):
    """Decode an upload and re-encode it without metadata: PNG when it has transparency, JPEG otherwise; long edge ≤ 2400 px."""
    try:
        with warnings.catch_warnings():
            warnings.simplefilter('error', Image.DecompressionBombWarning)
            with Image.open(io.BytesIO(data)) as source:
                if source.format not in ('JPEG', 'PNG', 'WEBP', 'GIF'):
                    raise HTTPException(422, 'unsupported_image')
                if source.width * source.height > ASSET_PIXELS or min(source.size) < 8:
                    raise HTTPException(422, 'image_dimensions_invalid')
                source.load()
                image = ImageOps.exif_transpose(source)
                alpha = image.mode in ('RGBA', 'LA', 'PA') or (image.mode == 'P' and 'transparency' in image.info)
                image = image.convert('RGBA' if alpha else 'RGB')
                image.thumbnail((ASSET_EDGE, ASSET_EDGE), Image.Resampling.LANCZOS)
                clean = Image.new(image.mode, image.size)
                clean.paste(image)
                output = io.BytesIO()
                if alpha:
                    clean.save(output, 'PNG', optimize=True)
                else:
                    clean.save(output, 'JPEG', quality=86, optimize=True, progressive=True)
                sample = clean.convert('RGB').resize((1, 1)).getpixel((0, 0))
                return output.getvalue(), 'png' if alpha else 'jpg', clean.width, clean.height, '#%02x%02x%02x' % sample
    except (Image.DecompressionBombError, Image.DecompressionBombWarning):
        raise HTTPException(422, 'image_dimensions_invalid')
    except (UnidentifiedImageError, OSError, ValueError, SyntaxError):
        raise HTTPException(422, 'unsupported_image')


def asset_out(row, used: set) -> dict:
    return {'id': row['id'], 'url': f"/api/v1/website/assets/{row['file']}", 'name': row['name'], 'width': row['width'],
            'height': row['height'], 'bytes': row['bytes'], 'color': row['color'], 'created_at': row['created_at'],
            'used': row['file'] in used}


def files_in_use(conn) -> set:
    text = ' '.join((r['draft'] or '') + ' ' + (r['published'] or '') for r in conn.execute('SELECT draft, published FROM site_documents'))
    return set(re.findall(r'[a-f0-9]{24}\.(?:jpg|png)', text))


@admin.get('/website/assets')
def assets(ctx: Ctx = Depends(platform_admin)):
    with core.db() as conn:
        used = files_in_use(conn)
        rows = conn.execute('SELECT * FROM site_assets ORDER BY created_at DESC, id').fetchall()
    return [asset_out(r, used) for r in rows]


@admin.post('/website/assets', status_code=201)
async def upload_asset(request: Request, name: str = '', ctx: Ctx = Depends(platform_admin)):
    """Upload an image for the website (raw request body: JPEG, PNG, WebP or GIF, up to 12 MB)."""
    limiter.hit('website-asset:' + ctx.user_id, 200, 3600)
    chunks, length = [], 0
    async for chunk in request.stream():
        length += len(chunk)
        if length > MAX_ASSET_BYTES:
            raise HTTPException(413, 'image_too_large')
        chunks.append(chunk)
    data, ext, width, height, color = await run_in_threadpool(encode_asset, b''.join(chunks))
    asset_id, file = 'img_' + secrets.token_hex(10), f'{secrets.token_hex(12)}.{ext}'
    folder = assets_dir()
    folder.mkdir(parents=True, exist_ok=True)
    await run_in_threadpool((folder / file).write_bytes, data)
    try:
        with core.db() as conn:
            conn.execute('INSERT INTO site_assets(id,file,name,width,height,bytes,color,created_by,created_at) VALUES(?,?,?,?,?,?,?,?,?)',
                         (asset_id, file, name.strip()[:120], width, height, len(data), color, ctx.user_id, time.time()))
            platform_record(ctx, 'website.image_uploaded', asset_id, {'bytes': len(data)}, conn=conn)
            return asset_out(conn.execute('SELECT * FROM site_assets WHERE id=?', (asset_id,)).fetchone(), set())
    except Exception:
        (folder / file).unlink(missing_ok=True)
        raise


@admin.delete('/website/assets/{asset_id}')
def delete_asset(asset_id: str, ctx: Ctx = Depends(platform_admin)):
    """Delete an image that no draft or published page uses."""
    with core.db() as conn:
        row = conn.execute('SELECT * FROM site_assets WHERE id=?', (asset_id,)).fetchone()
        if not row:
            raise HTTPException(404, 'asset_not_found')
        if row['file'] in files_in_use(conn):
            raise HTTPException(409, 'asset_in_use')
        conn.execute('DELETE FROM site_assets WHERE id=?', (asset_id,))
        platform_record(ctx, 'website.image_deleted', asset_id, conn=conn)
    (assets_dir() / row['file']).unlink(missing_ok=True)
    return {'status': 'deleted'}
