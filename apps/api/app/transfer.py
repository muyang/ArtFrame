"""Copy an ArtFrame SQLite database (v0.3 MVP or later) into an empty PostgreSQL database.

    cd apps/api
    python -m app.transfer --sqlite ../../.runtime/artframe.db --postgres postgresql://artframe:...@host/artframe

Steps: bring the SQLite file up to the current schema (it is backed up first), create
the schema in PostgreSQL, then copy every table in foreign-key order inside one
transaction. The target must be empty (no users yet) unless --replace is given.
Media files are not touched: copy the media directory (ARTFRAME_MEDIA) separately.
"""
from __future__ import annotations

import argparse
import shutil
import sqlite3
import sys
import time
from pathlib import Path

from . import db, migrations

SKIP = {'schema_migrations'}


def table_order(raw: sqlite3.Connection, tables: list) -> list:
    """Parents before children (self-references ignored)."""
    deps = {}
    for table in tables:
        refs = {row[2] for row in raw.execute(f'PRAGMA foreign_key_list({table})')}
        deps[table] = {ref for ref in refs if ref in tables and ref != table}
    ordered, done = [], set()
    while len(ordered) < len(tables):
        ready = sorted(t for t in tables if t not in done and deps[t] <= done)
        if not ready:  # cycle: fall back to name order for the rest
            ready = sorted(t for t in tables if t not in done)
        for table in ready:
            ordered.append(table)
            done.add(table)
    return ordered


def self_parent(raw: sqlite3.Connection, table: str):
    for row in raw.execute(f'PRAGMA foreign_key_list({table})'):
        if row[2] == table:
            return row[3]
    return None


def upgrade_sqlite(path: Path) -> None:
    from . import main
    backup = path.with_name(f'{path.name}.pre-transfer-{int(time.time())}')
    shutil.copy2(path, backup)
    print(f'backup of source: {backup}')
    main.DB_PATH = path
    db.set_url('')
    with db.connect() as conn:
        ran = migrations.migrate(conn)
    print('source schema: ' + (f'applied {ran}' if ran else 'current'))


def transfer(sqlite_path: Path, postgres_url: str, replace: bool = False) -> dict:
    upgrade_sqlite(sqlite_path)
    db.set_url(postgres_url)
    with db.connect() as target:
        migrations.migrate(target)
    raw = sqlite3.connect(sqlite_path)
    raw.row_factory = sqlite3.Row
    counts = {}
    try:
        with db.connect() as target:
            target.begin_immediate()
            if target.execute('SELECT 1 FROM users LIMIT 1').fetchone() and not replace:
                raise SystemExit('target already has users; refusing to overwrite (use --replace on a database you mean to wipe)')
            source_tables = [r[0] for r in raw.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")]
            tables = [t for t in source_tables if t not in SKIP and t in target.tables()]
            ordered = table_order(raw, tables)
            # Remove seeded/demo rows, children first, so the copy is exact.
            for table in reversed(ordered):
                target.execute(f'DELETE FROM {table}')
            for table in ordered:
                columns = sorted(target.columns(table) & {r[1] for r in raw.execute(f'PRAGMA table_info({table})')})
                if not columns:
                    continue
                parent = self_parent(raw, table)
                order = f' ORDER BY ({parent} IS NOT NULL)' if parent else ''
                rows = raw.execute(f'SELECT {",".join(columns)} FROM {table}{order}').fetchall()
                placeholders = ','.join('?' * len(columns))
                target.executemany(f'INSERT INTO {table}({",".join(columns)}) VALUES({placeholders})', [tuple(r) for r in rows])
                counts[table] = len(rows)
            for table, count in counts.items():
                copied = target.execute(f'SELECT COUNT(*) FROM {table}').fetchone()[0]
                if copied != count:
                    raise RuntimeError(f'{table}: copied {copied} of {count} rows')
    finally:
        raw.close()
        db.close_pool()
    return counts


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--sqlite', type=Path, required=True)
    parser.add_argument('--postgres', required=True)
    parser.add_argument('--replace', action='store_true', help='wipe a target that already has data')
    args = parser.parse_args(argv)
    if not args.sqlite.is_file():
        parser.error(f'{args.sqlite} not found')
    counts = transfer(args.sqlite, args.postgres, args.replace)
    width = max((len(t) for t in counts), default=10)
    for table, count in counts.items():
        print(f'{table:<{width}}  {count}')
    print('done. Copy the media directory next, then start the API with ARTFRAME_DATABASE_URL set.')
    return 0


if __name__ == '__main__':
    sys.exit(main())
