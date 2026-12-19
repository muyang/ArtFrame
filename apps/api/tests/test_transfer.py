"""SQLite -> PostgreSQL import (app.transfer). The copy itself needs ARTFRAME_TEST_DATABASE_URL."""
import sqlite3

import pytest

from apps.api.app import db, main, transfer
from conftest import TEST_DATABASE_URL, reset_postgres, sign_up


def test_tables_are_copied_parents_first(tmp_path):
    raw = sqlite3.connect(tmp_path / 'order.db')
    raw.executescript('''
      CREATE TABLE parent(id TEXT PRIMARY KEY);
      CREATE TABLE child(id TEXT PRIMARY KEY, parent_id TEXT REFERENCES parent(id), self_id TEXT REFERENCES child(id));
      CREATE TABLE grandchild(id TEXT PRIMARY KEY, child_id TEXT REFERENCES child(id));
    ''')
    assert transfer.table_order(raw, ['grandchild', 'child', 'parent']) == ['parent', 'child', 'grandchild']
    assert transfer.self_parent(raw, 'child') == 'self_id'


@pytest.mark.skipif(not TEST_DATABASE_URL, reason='set ARTFRAME_TEST_DATABASE_URL to a disposable PostgreSQL database')
def test_sqlite_database_moves_to_postgres(anon, tmp_path, monkeypatch):
    # Build a populated SQLite installation through the API.
    db.set_url('')
    source = tmp_path / 'source.db'
    monkeypatch.setattr(main, 'DB_PATH', source)
    main.initialize()
    workspace_id = sign_up(anon)
    creds = anon.post('/api/devices/register', headers={'X-Bootstrap-Token': main.BOOTSTRAP_TOKEN}, json={'device_sn': 'MOVE-001'}).json()
    anon.post('/api/devices/pair', json={'pair_code': creds['pair_code'], 'device_name': 'Moved'})
    anon.post('/api/devices/push', json={'device_id': 'MOVE-001', 'artwork_id': 'art_01'})
    reset_postgres()
    counts = transfer.transfer(source, TEST_DATABASE_URL)
    assert counts['devices'] == 1 and counts['users'] == 1 and counts['commands'] == 1
    with pytest.raises(SystemExit):
        transfer.transfer(source, TEST_DATABASE_URL)  # refuses a target that already has users
    db.set_url(TEST_DATABASE_URL)
    with db.connect() as conn:
        assert conn.execute("SELECT workspace_id FROM devices WHERE id='MOVE-001'").fetchone()[0] == workspace_id
