"""Thin database layer: one SQL dialect in application code, SQLite or PostgreSQL underneath.

Application SQL is written with `?` placeholders and portable syntax
(`INSERT ... ON CONFLICT DO NOTHING`, no rowid, no SQLite date functions).
`ARTFRAME_DATABASE_URL=postgresql://...` selects PostgreSQL; otherwise SQLite at
`main.DB_PATH` is used (development and tests).
"""
from __future__ import annotations

import os
import re
import sqlite3
from contextlib import contextmanager
from typing import Any, Iterable, Optional, Sequence

DATABASE_URL = os.getenv('ARTFRAME_DATABASE_URL', '')
_pool = None
_pool_url = None


def is_postgres() -> bool:
    return DATABASE_URL.startswith(('postgres://', 'postgresql://'))


try:  # psycopg is only required when PostgreSQL is configured.
    import psycopg
    IntegrityError: tuple = (sqlite3.IntegrityError, psycopg.IntegrityError)
except ImportError:  # pragma: no cover - SQLite-only installs
    psycopg = None
    IntegrityError = (sqlite3.IntegrityError,)


_PLACEHOLDER = re.compile(r"'(?:[^']|'')*'|\?|%")


def to_pyformat(sql: str) -> str:
    """`?` -> `%s` and literal `%` -> `%%`, leaving quoted strings' `?` alone."""
    def swap(match):
        token = match.group(0)
        if token == '?':
            return '%s'
        if token == '%':
            return '%%'
        return token.replace('%', '%%')
    return _PLACEHOLDER.sub(swap, sql)


class Row(tuple):
    """Tuple that also supports row['column'] and dict(row), like sqlite3.Row."""
    __slots__ = ()
    _index: dict = {}

    def __new__(cls, values, index):
        row = super().__new__(cls, values)
        return row

    def __getitem__(self, key):
        if isinstance(key, str):
            return tuple.__getitem__(self, self._index[key])
        return tuple.__getitem__(self, key)

    def keys(self):
        return list(self._index)


def _row_factory(cursor):
    names = [c.name for c in (cursor.description or [])]
    index = {name: i for i, name in enumerate(names)}
    row_type = type('Row', (Row,), {'_index': index, '__slots__': ()})

    def make(values):
        return row_type(values, index)
    return make


class Result:
    def __init__(self, cursor):
        self._cursor = cursor
        self.rowcount = cursor.rowcount

    def fetchone(self):
        return self._cursor.fetchone()

    def fetchall(self):
        return self._cursor.fetchall()

    def __iter__(self):
        return iter(self._cursor.fetchall())


class Connection:
    """Uniform API: execute/executemany/begin_immediate/script; commit on clean exit."""

    def __init__(self, raw, postgres: bool):
        self.raw = raw
        self.postgres = postgres

    def execute(self, sql: str, params: Sequence[Any] = ()) -> Result:
        if self.postgres:
            cursor = self.raw.cursor()
            cursor.execute(to_pyformat(sql), tuple(params))
            return Result(cursor)
        return Result(self.raw.execute(sql, tuple(params)))

    def executemany(self, sql: str, rows: Iterable[Sequence[Any]]) -> None:
        rows = [tuple(r) for r in rows]
        if not rows:
            return
        if self.postgres:
            with self.raw.cursor() as cursor:
                cursor.executemany(to_pyformat(sql), rows)
        else:
            self.raw.executemany(sql, rows)

    def begin_immediate(self) -> None:
        """Serialize writers for the rest of this transaction."""
        if self.postgres:
            self.raw.execute('SELECT pg_advisory_xact_lock(7340211)')
        else:
            self.raw.execute('BEGIN IMMEDIATE')

    def script(self, statements: Iterable[str]) -> None:
        for statement in statements:
            if statement.strip():
                self.execute(statement)

    def columns(self, table: str) -> set:
        if self.postgres:
            rows = self.execute('SELECT column_name FROM information_schema.columns WHERE table_schema=current_schema() AND table_name=?', (table,))
            return {r[0] for r in rows}
        return {r['name'] for r in self.raw.execute(f'PRAGMA table_info({table})')}

    def tables(self) -> set:
        if self.postgres:
            return {r[0] for r in self.execute("SELECT table_name FROM information_schema.tables WHERE table_schema=current_schema()")}
        return {r[0] for r in self.raw.execute("SELECT name FROM sqlite_master WHERE type='table'")}


def _sqlite_path():
    from . import main
    return main.DB_PATH


def _postgres_pool():
    global _pool, _pool_url
    if _pool is None or _pool_url != DATABASE_URL:
        from psycopg_pool import ConnectionPool
        if _pool is not None:
            _pool.close()
        _pool = ConnectionPool(DATABASE_URL, min_size=1, max_size=int(os.getenv('ARTFRAME_DB_POOL', '10')),
                               kwargs={'row_factory': _row_factory}, open=True)
        _pool_url = DATABASE_URL
    return _pool


@contextmanager
def connect():
    if is_postgres():
        if psycopg is None:
            raise RuntimeError('ARTFRAME_DATABASE_URL is PostgreSQL but psycopg is not installed')
        with _postgres_pool().connection() as raw:
            # The pool commits on clean exit and rolls back on exception.
            yield Connection(raw, True)
        return
    path = _sqlite_path()
    raw = sqlite3.connect(path, timeout=10)
    raw.row_factory = sqlite3.Row
    raw.execute('PRAGMA foreign_keys=ON')
    try:
        with raw:
            yield Connection(raw, False)
    finally:
        raw.close()


def close_pool() -> None:
    global _pool
    if _pool is not None:
        _pool.close()
        _pool = None


def set_url(url: Optional[str]) -> None:
    """Tests and tools switch databases at runtime."""
    global DATABASE_URL
    close_pool()
    DATABASE_URL = url or ''
