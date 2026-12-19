"""Artwork categories, edited by administrators (Art management > Categories).

A category has a stable key (stored on works), a name in each language, a place in the order and a switch: a hidden
category keeps its works but is no longer offered when uploading or filtering. Deleting one moves its works to another.
"""
import re
import secrets
import time
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from . import main as core
from .auth import Ctx, platform_admin, platform_record

router = APIRouter(tags=['Catalogue'])
admin = APIRouter(tags=['Admin portal'])
KEY = re.compile(r'[a-z][a-z0-9_]{1,31}')
RESERVED = {'all'}


valid = core.valid_category


def listing(conn, counts: bool = False) -> list:
    rows = [dict(r) for r in conn.execute('SELECT key, name_zh, name_en, sort, active FROM categories ORDER BY sort, key')]
    used = {r['category']: r['n'] for r in conn.execute('SELECT category, COUNT(*) AS n FROM artworks GROUP BY category')} if counts else {}
    for row in rows:
        row['active'] = bool(row['active'])
        if counts:
            row['works'] = used.get(row['key'], 0)
    return rows


@router.get('/categories')
def categories():
    """Public: the categories with their names, in order. `active: false` ones are kept only to name existing works."""
    with core.db() as conn:
        return {'items': listing(conn)}


class CategoryRequest(BaseModel):
    name_zh: str = Field(min_length=1, max_length=40)
    name_en: str = Field(min_length=1, max_length=40)
    active: bool = True
    # Only when creating; empty: made from the English name.
    key: str = Field(default='', max_length=32)


class OrderRequest(BaseModel):
    keys: list[str] = Field(max_length=200)


def names(req: CategoryRequest) -> tuple:
    zh, en = req.name_zh.strip(), req.name_en.strip()
    if not zh or not en:
        raise HTTPException(422, 'metadata_required')
    return zh, en


@admin.get('/categories')
def admin_categories(ctx: Ctx = Depends(platform_admin)):
    with core.db() as conn:
        return {'items': listing(conn, counts=True)}


@admin.post('/categories', status_code=201)
def create_category(req: CategoryRequest, ctx: Ctx = Depends(platform_admin)):
    zh, en = names(req)
    key = req.key.strip().lower() or re.sub(r'[^a-z0-9]+', '_', en.lower()).strip('_')[:28]
    if not KEY.fullmatch(key):
        key = 'c_' + secrets.token_hex(4)
    with core.db() as conn:
        conn.begin_immediate()
        if key in RESERVED or valid(key, conn):
            if req.key.strip():
                raise HTTPException(409, 'category_exists')
            key = f'{key[:22]}_{secrets.token_hex(2)}'
        if conn.execute('SELECT COUNT(*) FROM categories').fetchone()[0] >= 60:
            raise HTTPException(409, 'category_limit')
        last = conn.execute('SELECT COALESCE(MAX(sort),-1) FROM categories').fetchone()[0]
        conn.execute('INSERT INTO categories(key,name_zh,name_en,sort,active,created_at) VALUES(?,?,?,?,?,?)',
                     (key, zh, en, last + 1, int(req.active), time.time()))
        platform_record(ctx, 'category.created', key, {'name_en': en}, conn=conn)
        return {'items': listing(conn, counts=True)}


@admin.put('/categories/order')
def order_categories(req: OrderRequest, ctx: Ctx = Depends(platform_admin)):
    with core.db() as conn:
        conn.begin_immediate()
        known = [r['key'] for r in conn.execute('SELECT key FROM categories ORDER BY sort, key')]
        if sorted(req.keys) != sorted(known):
            raise HTTPException(409, 'update_conflict')
        for index, key in enumerate(req.keys):
            conn.execute('UPDATE categories SET sort=? WHERE key=?', (index, key))
        platform_record(ctx, 'category.reordered', '', {}, conn=conn)
        return {'items': listing(conn, counts=True)}


@admin.put('/categories/{key}')
def update_category(key: str, req: CategoryRequest, ctx: Ctx = Depends(platform_admin)):
    zh, en = names(req)
    with core.db() as conn:
        conn.begin_immediate()
        if not valid(key, conn):
            raise HTTPException(404, 'category_not_found')
        if not req.active and conn.execute('SELECT COUNT(*) FROM categories WHERE active=1 AND key<>?', (key,)).fetchone()[0] == 0:
            raise HTTPException(409, 'category_last')
        conn.execute('UPDATE categories SET name_zh=?, name_en=?, active=? WHERE key=?', (zh, en, int(req.active), key))
        platform_record(ctx, 'category.updated', key, {'name_en': en, 'active': req.active}, conn=conn)
        return {'items': listing(conn, counts=True)}


@admin.delete('/categories/{key}')
def delete_category(key: str, ctx: Ctx = Depends(platform_admin), move_to: Optional[str] = None):
    """Delete a category. Its works (if any) move to `move_to`, which is then required."""
    with core.db() as conn:
        conn.begin_immediate()
        if not valid(key, conn):
            raise HTTPException(404, 'category_not_found')
        if conn.execute('SELECT COUNT(*) FROM categories WHERE key<>?', (key,)).fetchone()[0] == 0:
            raise HTTPException(409, 'category_last')
        works = conn.execute('SELECT COUNT(*) FROM artworks WHERE category=?', (key,)).fetchone()[0]
        if works:
            if not move_to or move_to == key or not valid(move_to, conn):
                raise HTTPException(409, 'category_in_use')
            conn.execute('UPDATE artworks SET category=?, version=version+1 WHERE category=?', (move_to, key))
        conn.execute('DELETE FROM categories WHERE key=?', (key,))
        platform_record(ctx, 'category.deleted', key, {'moved': works, 'to': move_to or ''}, conn=conn)
        return {'items': listing(conn, counts=True)}
