"""Versioned schema migrations for SQLite and PostgreSQL.

Each migration runs once, inside the startup transaction, and is recorded in
`schema_migrations`. Migration 1 is the MVP baseline and is safe on databases created
by earlier local builds (it only creates what is missing). Never edit an applied
migration: append a new one.

    python -m apps.api.app.migrations          # apply pending migrations
    python -m apps.api.app.migrations --status # list applied/pending
"""
from __future__ import annotations

import json
import secrets
import sys
import time

from . import db

F = 'DOUBLE PRECISION'  # REAL is float4 in PostgreSQL: epoch seconds need float8.

BASELINE = [
    f'''CREATE TABLE IF NOT EXISTS devices (
      id TEXT PRIMARY KEY, name TEXT NOT NULL, model TEXT NOT NULL,
      token_hash TEXT NOT NULL, pair_hash TEXT UNIQUE, pair_expires {F},
      is_bound INTEGER NOT NULL DEFAULT 0, lan_ip TEXT DEFAULT '',
      orientation TEXT NOT NULL DEFAULT 'landscape', last_seen {F},
      current_artwork_id TEXT, group_name TEXT DEFAULT 'Studio',
      firmware TEXT DEFAULT '0.1.0', created_at {F} NOT NULL,
      capabilities TEXT NOT NULL DEFAULT '[]')''',
    '''CREATE TABLE IF NOT EXISTS artworks (
      id TEXT PRIMARY KEY, title_zh TEXT NOT NULL, title_en TEXT NOT NULL,
      category TEXT NOT NULL, image_url TEXT NOT NULL, color TEXT NOT NULL,
      creator TEXT NOT NULL DEFAULT 'ArtFrame Studio',
      rights TEXT NOT NULL DEFAULT 'demo', orientation TEXT DEFAULT 'landscape')''',
    f'''CREATE TABLE IF NOT EXISTS commands (
      id TEXT PRIMARY KEY, device_id TEXT NOT NULL REFERENCES devices(id),
      payload TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'queued',
      attempts INTEGER NOT NULL DEFAULT 0, created_at {F} NOT NULL,
      last_sent {F}, acknowledged_at {F}, error TEXT,
      expires_at {F} NOT NULL, wall_deployment_id TEXT)''',
    'CREATE INDEX IF NOT EXISTS commands_pending ON commands(device_id, status)',
    f'''CREATE TABLE IF NOT EXISTS playback_events (
      event_id TEXT PRIMARY KEY, device_id TEXT NOT NULL REFERENCES devices(id),
      command_id TEXT NOT NULL REFERENCES commands(id), artwork_id TEXT NOT NULL REFERENCES artworks(id),
      duration_seconds INTEGER NOT NULL CHECK(duration_seconds BETWEEN 1 AND 3600),
      received_at {F} NOT NULL, billable INTEGER NOT NULL DEFAULT 0)''',
    f'''CREATE TABLE IF NOT EXISTS saved_playlists (
      id TEXT PRIMARY KEY, name TEXT NOT NULL, interval_seconds INTEGER NOT NULL,
      matte_style TEXT NOT NULL, version INTEGER NOT NULL DEFAULT 1,
      created_at {F} NOT NULL, updated_at {F} NOT NULL)''',
    '''CREATE TABLE IF NOT EXISTS playlist_items (
      playlist_id TEXT NOT NULL REFERENCES saved_playlists(id) ON DELETE CASCADE,
      position INTEGER NOT NULL, artwork_id TEXT NOT NULL REFERENCES artworks(id),
      PRIMARY KEY(playlist_id,position))''',
    f'''CREATE TABLE IF NOT EXISTS screen_groups (
      id TEXT PRIMARY KEY, name TEXT NOT NULL, rows INTEGER NOT NULL, columns INTEGER NOT NULL,
      cell_width INTEGER NOT NULL, cell_height INTEGER NOT NULL, gap_x INTEGER NOT NULL DEFAULT 0,
      gap_y INTEGER NOT NULL DEFAULT 0, version INTEGER NOT NULL DEFAULT 1,
      created_at {F} NOT NULL, updated_at {F} NOT NULL)''',
    '''CREATE TABLE IF NOT EXISTS screen_group_slots (
      group_id TEXT NOT NULL REFERENCES screen_groups(id) ON DELETE CASCADE,
      position INTEGER NOT NULL, device_id TEXT NOT NULL REFERENCES devices(id),
      PRIMARY KEY(group_id,position), UNIQUE(group_id,device_id))''',
    f'''CREATE TABLE IF NOT EXISTS screen_scenes (
      id TEXT PRIMARY KEY, group_id TEXT NOT NULL REFERENCES screen_groups(id),
      name TEXT NOT NULL, mode TEXT NOT NULL, group_version INTEGER NOT NULL,
      config TEXT NOT NULL, version INTEGER NOT NULL DEFAULT 1,
      created_at {F} NOT NULL, updated_at {F} NOT NULL)''',
    f'''CREATE TABLE IF NOT EXISTS wall_deployments (
      id TEXT PRIMARY KEY, scene_id TEXT REFERENCES screen_scenes(id) ON DELETE SET NULL,
      snapshot TEXT NOT NULL, state TEXT NOT NULL DEFAULT 'preparing',
      activate_at {F}, created_at {F} NOT NULL, error TEXT)''',
    '''CREATE TABLE IF NOT EXISTS wall_tiles (
      deployment_id TEXT NOT NULL REFERENCES wall_deployments(id), position INTEGER NOT NULL,
      file_name TEXT NOT NULL, PRIMARY KEY(deployment_id,position))''',
    'CREATE INDEX IF NOT EXISTS wall_commands ON commands(wall_deployment_id)',
    f'''CREATE TABLE IF NOT EXISTS studio_projects (
      id TEXT PRIMARY KEY, name TEXT NOT NULL, document TEXT NOT NULL, version INTEGER NOT NULL DEFAULT 1,
      updated_at {F} NOT NULL)''',
    f'''CREATE TABLE IF NOT EXISTS studio_jobs (
      id TEXT PRIMARY KEY, request_key TEXT NOT NULL UNIQUE, config TEXT NOT NULL, digest TEXT NOT NULL,
      status TEXT NOT NULL, result_url TEXT, error TEXT, created_at {F} NOT NULL, updated_at {F} NOT NULL)''',
    'CREATE INDEX IF NOT EXISTS studio_jobs_pending ON studio_jobs(status,created_at)',
    'CREATE TABLE IF NOT EXISTS commerce_config (key TEXT PRIMARY KEY, value TEXT NOT NULL)',
    '''CREATE TABLE IF NOT EXISTS commerce_assets (
      artwork_id TEXT PRIMARY KEY REFERENCES artworks(id), policy TEXT NOT NULL, rate INTEGER NOT NULL, creator TEXT NOT NULL)''',
    f'''CREATE TABLE IF NOT EXISTS commerce_orders (
      id TEXT PRIMARY KEY, buyer TEXT NOT NULL, request_key TEXT NOT NULL, request_body TEXT NOT NULL,
      kind TEXT NOT NULL, product TEXT NOT NULL, amount INTEGER NOT NULL, quote TEXT NOT NULL,
      status TEXT NOT NULL, created_at {F} NOT NULL, expires_at {F} NOT NULL, paid_at {F},
      UNIQUE(buyer,request_key))''',
    f'''CREATE TABLE IF NOT EXISTS commerce_transfers (
      id TEXT PRIMARY KEY, kind TEXT NOT NULL, reference TEXT NOT NULL, created_at {F} NOT NULL)''',
    '''CREATE TABLE IF NOT EXISTS commerce_entries (
      transfer_id TEXT NOT NULL REFERENCES commerce_transfers(id), account TEXT NOT NULL,
      amount INTEGER NOT NULL CHECK(amount <> 0), PRIMARY KEY(transfer_id,account))''',
    'CREATE INDEX IF NOT EXISTS commerce_entries_by_account ON commerce_entries(account)',
    f'''CREATE TABLE IF NOT EXISTS commerce_receipts (
      event_id TEXT PRIMARY KEY, order_id TEXT NOT NULL REFERENCES commerce_orders(id), outcome TEXT NOT NULL, created_at {F} NOT NULL)''',
    f'''CREATE TABLE IF NOT EXISTS commerce_subscriptions (
      order_id TEXT PRIMARY KEY REFERENCES commerce_orders(id), buyer TEXT NOT NULL, plan TEXT NOT NULL,
      starts_at {F} NOT NULL, ends_at {F} NOT NULL, seats INTEGER NOT NULL, refunded INTEGER NOT NULL DEFAULT 0,
      used INTEGER NOT NULL DEFAULT 0)''',
    '''CREATE TABLE IF NOT EXISTS commerce_seats (
      buyer TEXT NOT NULL, device_id TEXT NOT NULL REFERENCES devices(id), PRIMARY KEY(buyer,device_id))''',
    f'''CREATE TABLE IF NOT EXISTS commerce_grants (
      id TEXT PRIMARY KEY REFERENCES commerce_orders(id), artwork_id TEXT NOT NULL REFERENCES commerce_assets(artwork_id),
      buyer TEXT NOT NULL, right_type TEXT NOT NULL, parent_id TEXT REFERENCES commerce_grants(id),
      expires_at {F}, shared_price INTEGER, revoked INTEGER NOT NULL DEFAULT 0, used INTEGER NOT NULL DEFAULT 0,
      terms_hash TEXT NOT NULL)''',
    'CREATE INDEX IF NOT EXISTS commerce_grants_art ON commerce_grants(artwork_id, revoked)',
    f'''CREATE TABLE IF NOT EXISTS commerce_allowances (
      command_id TEXT PRIMARY KEY REFERENCES commands(id) DEFERRABLE INITIALLY DEFERRED,
      device_id TEXT NOT NULL REFERENCES devices(id), artwork_id TEXT NOT NULL REFERENCES commerce_assets(artwork_id),
      buyer TEXT NOT NULL, policy TEXT NOT NULL, rate INTEGER NOT NULL, remaining INTEGER NOT NULL,
      ends_at {F} NOT NULL, status TEXT NOT NULL, creator TEXT NOT NULL, subscription_id TEXT)''',
    f'''CREATE TABLE IF NOT EXISTS commerce_usage (
      command_id TEXT NOT NULL REFERENCES commerce_allowances(command_id), bucket INTEGER NOT NULL,
      seconds INTEGER NOT NULL, charged INTEGER NOT NULL, created_at {F} NOT NULL, PRIMARY KEY(command_id,bucket))''',
    f'''CREATE TABLE IF NOT EXISTS schedules (
      id TEXT PRIMARY KEY, name TEXT NOT NULL,
      playlist_id TEXT NOT NULL REFERENCES saved_playlists(id),
      device_ids TEXT NOT NULL, timezone TEXT NOT NULL,
      kind TEXT NOT NULL CHECK(kind IN ('weekly','once')),
      time_of_day TEXT, weekdays TEXT NOT NULL DEFAULT '[]', run_at TEXT,
      enabled INTEGER NOT NULL DEFAULT 1, next_run_at {F},
      version INTEGER NOT NULL DEFAULT 1, created_at {F} NOT NULL, updated_at {F} NOT NULL)''',
    'CREATE INDEX IF NOT EXISTS schedules_due ON schedules(enabled, next_run_at)',
    f'''CREATE TABLE IF NOT EXISTS schedule_runs (
      id TEXT PRIMARY KEY, schedule_id TEXT NOT NULL REFERENCES schedules(id) ON DELETE CASCADE,
      scheduled_for {F}, fired_at {F} NOT NULL,
      trigger TEXT NOT NULL, status TEXT NOT NULL, playlist_version INTEGER,
      results TEXT NOT NULL DEFAULT '[]')''',
    'CREATE INDEX IF NOT EXISTS schedule_runs_by_schedule ON schedule_runs(schedule_id, fired_at)',
]

# Columns that earlier local builds added with ALTER TABLE after first release.
LEGACY_COLUMNS = [
    ('devices', 'capabilities', "TEXT NOT NULL DEFAULT '[]'"),
    ('commands', 'wall_deployment_id', 'TEXT'),
    ('artworks', 'description', "TEXT NOT NULL DEFAULT ''"),
    ('artworks', 'is_favorite', 'INTEGER NOT NULL DEFAULT 0'),
    ('artworks', 'source', "TEXT NOT NULL DEFAULT 'demo'"),
    ('artworks', 'width', 'INTEGER NOT NULL DEFAULT 960'),
    ('artworks', 'height', 'INTEGER NOT NULL DEFAULT 640'),
    ('artworks', 'created_at', f'{F} NOT NULL DEFAULT 0'),
    ('artworks', 'version', 'INTEGER NOT NULL DEFAULT 1'),
    ('artworks', 'checksum', "TEXT NOT NULL DEFAULT ''"),
    ('artworks', 'media_type', "TEXT NOT NULL DEFAULT 'image'"),
    ('artworks', 'duration_seconds', f'{F} NOT NULL DEFAULT 0'),
]


def add_column(conn: db.Connection, table: str, name: str, definition: str) -> None:
    if name not in conn.columns(table):
        conn.execute(f'ALTER TABLE {table} ADD COLUMN {name} {definition}')


def m001_baseline(conn):
    conn.script(BASELINE)
    for table, name, definition in LEGACY_COLUMNS:
        add_column(conn, table, name, definition)


TENANT_TABLES = ['devices', 'artworks', 'saved_playlists', 'schedules', 'screen_groups', 'screen_scenes',
                 'wall_deployments', 'studio_projects', 'studio_jobs', 'commands']


def m002_accounts_and_tenancy(conn):
    conn.script([
        f'''CREATE TABLE IF NOT EXISTS users (
          id TEXT PRIMARY KEY, email TEXT NOT NULL UNIQUE, name TEXT NOT NULL, password_hash TEXT NOT NULL,
          created_at {F} NOT NULL, password_changed_at {F}, disabled INTEGER NOT NULL DEFAULT 0)''',
        f'''CREATE TABLE IF NOT EXISTS workspaces (
          id TEXT PRIMARY KEY, name TEXT NOT NULL, created_at {F} NOT NULL)''',
        f'''CREATE TABLE IF NOT EXISTS memberships (
          workspace_id TEXT NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
          user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
          role TEXT NOT NULL CHECK(role IN ('owner','admin','editor','viewer')),
          created_at {F} NOT NULL, PRIMARY KEY(workspace_id,user_id))''',
        'CREATE INDEX IF NOT EXISTS memberships_by_user ON memberships(user_id)',
        f'''CREATE TABLE IF NOT EXISTS sessions (
          token_hash TEXT PRIMARY KEY, user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
          workspace_id TEXT REFERENCES workspaces(id) ON DELETE SET NULL,
          created_at {F} NOT NULL, expires_at {F} NOT NULL, last_seen_at {F} NOT NULL,
          ip TEXT NOT NULL DEFAULT '', user_agent TEXT NOT NULL DEFAULT '')''',
        'CREATE INDEX IF NOT EXISTS sessions_by_user ON sessions(user_id)',
        f'''CREATE TABLE IF NOT EXISTS invitations (
          id TEXT PRIMARY KEY, workspace_id TEXT NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
          email TEXT NOT NULL, role TEXT NOT NULL CHECK(role IN ('admin','editor','viewer')),
          token_hash TEXT NOT NULL UNIQUE, invited_by TEXT REFERENCES users(id) ON DELETE SET NULL,
          created_at {F} NOT NULL, expires_at {F} NOT NULL, accepted_at {F}, revoked_at {F})''',
        f'''CREATE TABLE IF NOT EXISTS audit_log (
          id TEXT PRIMARY KEY, workspace_id TEXT, user_id TEXT, action TEXT NOT NULL,
          target TEXT NOT NULL DEFAULT '', detail TEXT NOT NULL DEFAULT '{{}}', ip TEXT NOT NULL DEFAULT '',
          created_at {F} NOT NULL)''',
        'CREATE INDEX IF NOT EXISTS audit_by_workspace ON audit_log(workspace_id, created_at)',
        f'''CREATE TABLE IF NOT EXISTS media_files (
          name TEXT PRIMARY KEY, workspace_id TEXT NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
          kind TEXT NOT NULL, created_at {F} NOT NULL)''',
        f'''CREATE TABLE IF NOT EXISTS artwork_favorites (
          workspace_id TEXT NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
          artwork_id TEXT NOT NULL REFERENCES artworks(id) ON DELETE CASCADE,
          created_at {F} NOT NULL, PRIMARY KEY(workspace_id, artwork_id))''',
    ])
    for table in TENANT_TABLES:
        add_column(conn, table, 'workspace_id', 'TEXT')
        conn.execute(f'CREATE INDEX IF NOT EXISTS {table}_by_workspace ON {table}(workspace_id)')
    # Seat order used SQLite rowid; make it explicit so PostgreSQL keeps the same semantics.
    add_column(conn, 'commerce_seats', 'position', 'INTEGER NOT NULL DEFAULT 0')
    # Favorites were a single global flag; carry them over when a workspace adopts legacy data.


def m003_portals_and_catalog(conn):
    """Platform staff roles, artist contributors and the reviewed catalog."""
    conn.script([
        f'''CREATE TABLE IF NOT EXISTS staff_roles (
          user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
          role TEXT NOT NULL CHECK(role IN ('admin','ops')),
          granted_by TEXT, granted_at {F} NOT NULL, PRIMARY KEY(user_id, role))''',
        f'''CREATE TABLE IF NOT EXISTS artist_profiles (
          user_id TEXT PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
          display_name TEXT NOT NULL, bio TEXT NOT NULL DEFAULT '', website TEXT NOT NULL DEFAULT '',
          created_at {F} NOT NULL, updated_at {F} NOT NULL)''',
    ])
    # Artist works live outside any workspace until (and after) review: workspace_id stays NULL.
    add_column(conn, 'artworks', 'artist_user_id', 'TEXT')
    add_column(conn, 'artworks', 'catalog_status', "TEXT NOT NULL DEFAULT ''")
    add_column(conn, 'artworks', 'review_note', "TEXT NOT NULL DEFAULT ''")
    add_column(conn, 'artworks', 'reviewed_by', 'TEXT')
    add_column(conn, 'artworks', 'reviewed_at', F)
    add_column(conn, 'artworks', 'submitted_at', F)
    conn.execute('CREATE INDEX IF NOT EXISTS artworks_by_artist ON artworks(artist_user_id)')
    conn.execute('CREATE INDEX IF NOT EXISTS artworks_by_catalog_status ON artworks(catalog_status)')
    # Owner console: 'auto' shows the simple view until the workspace grows.
    add_column(conn, 'workspaces', 'ui_mode', "TEXT NOT NULL DEFAULT 'auto'")
    # An existing installation's first account administers and operates the platform.
    first = conn.execute('SELECT id FROM users ORDER BY created_at LIMIT 1').fetchone()
    if first:
        for role in ('admin', 'ops'):
            conn.execute('INSERT INTO staff_roles(user_id,role,granted_at) VALUES(?,?,?) ON CONFLICT DO NOTHING', (first['id'], role, time.time()))


def m004_admin_modules(conn):
    """Website administration: site settings, announcements, the feedback inbox, password-reset links, artist status."""
    conn.script([
        f'''CREATE TABLE IF NOT EXISTS platform_settings (
          key TEXT PRIMARY KEY, value TEXT NOT NULL, updated_by TEXT, updated_at {F} NOT NULL)''',
        f'''CREATE TABLE IF NOT EXISTS announcements (
          id TEXT PRIMARY KEY, title_zh TEXT NOT NULL, title_en TEXT NOT NULL,
          body_zh TEXT NOT NULL DEFAULT '', body_en TEXT NOT NULL DEFAULT '',
          level TEXT NOT NULL CHECK(level IN ('info','warning')),
          audience TEXT NOT NULL CHECK(audience IN ('all','owner','artist')),
          starts_at {F}, ends_at {F}, published INTEGER NOT NULL DEFAULT 0, version INTEGER NOT NULL DEFAULT 1,
          created_by TEXT, created_at {F} NOT NULL, updated_at {F} NOT NULL)''',
        f'''CREATE TABLE IF NOT EXISTS feedback (
          id TEXT PRIMARY KEY, user_id TEXT REFERENCES users(id) ON DELETE SET NULL, workspace_id TEXT,
          portal TEXT NOT NULL, category TEXT NOT NULL, message TEXT NOT NULL, page TEXT NOT NULL DEFAULT '',
          status TEXT NOT NULL DEFAULT 'open' CHECK(status IN ('open','resolved')), reply TEXT NOT NULL DEFAULT '',
          handled_by TEXT, handled_at {F}, created_at {F} NOT NULL)''',
        'CREATE INDEX IF NOT EXISTS feedback_by_status ON feedback(status, created_at)',
        'CREATE INDEX IF NOT EXISTS feedback_by_user ON feedback(user_id, created_at)',
        f'''CREATE TABLE IF NOT EXISTS password_resets (
          token_hash TEXT PRIMARY KEY, user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
          purpose TEXT NOT NULL DEFAULT 'reset', created_by TEXT, created_at {F} NOT NULL, expires_at {F} NOT NULL, used_at {F})''',
        'CREATE INDEX IF NOT EXISTS password_resets_by_user ON password_resets(user_id)',
        'CREATE INDEX IF NOT EXISTS audit_by_user ON audit_log(user_id, created_at)',
    ])
    add_column(conn, 'artist_profiles', 'status', "TEXT NOT NULL DEFAULT 'active'")
    add_column(conn, 'artist_profiles', 'status_note', "TEXT NOT NULL DEFAULT ''")


def m005_homepage_showcase(conn):
    """Works shown in the public homepage galaxy. Built-in samples start featured; platform works are opt-in."""
    add_column(conn, 'artworks', 'featured', 'INTEGER NOT NULL DEFAULT 0')
    conn.execute("UPDATE artworks SET featured=1 WHERE source='demo' AND workspace_id IS NULL")


def m006_artist_insights(conn):
    """Artist usage, royalties and rights: play spans from frames, monthly statements, per-work rights, payout details."""
    add_column(conn, 'playback_events', 'continues', 'INTEGER NOT NULL DEFAULT 0')
    add_column(conn, 'playback_events', 'played_at', F)
    add_column(conn, 'playback_events', 'workspace_id', 'TEXT')
    conn.execute('UPDATE playback_events SET workspace_id=(SELECT workspace_id FROM devices d WHERE d.id=playback_events.device_id) WHERE workspace_id IS NULL')
    conn.execute('CREATE INDEX IF NOT EXISTS playback_by_device ON playback_events(device_id, played_at)')
    conn.execute('CREATE INDEX IF NOT EXISTS playback_by_artwork ON playback_events(artwork_id)')
    conn.execute('CREATE INDEX IF NOT EXISTS audit_by_target ON audit_log(target)')
    for name, definition in (('copyright_owner', "TEXT NOT NULL DEFAULT ''"), ('copyright_year', 'INTEGER'),
                             ('copyright_reg', "TEXT NOT NULL DEFAULT ''"), ('allow_derivatives', 'INTEGER NOT NULL DEFAULT 0'),
                             ('allow_showcase', 'INTEGER NOT NULL DEFAULT 0')):
        add_column(conn, 'artworks', name, definition)
    for name in ('payout_name', 'payout_method', 'payout_account'):
        add_column(conn, 'artist_profiles', name, "TEXT NOT NULL DEFAULT ''")
    conn.script([
        f'''CREATE TABLE IF NOT EXISTS royalty_statements (
          id TEXT PRIMARY KEY, artist_user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
          period TEXT NOT NULL, plays INTEGER NOT NULL, display_seconds INTEGER NOT NULL,
          rate_cents_per_hour INTEGER NOT NULL, amount_cents INTEGER NOT NULL,
          status TEXT NOT NULL DEFAULT 'closed' CHECK(status IN ('closed','paid')),
          closed_at {F} NOT NULL, paid_at {F}, paid_by TEXT, paid_reference TEXT NOT NULL DEFAULT '',
          UNIQUE(artist_user_id, period))''',
        'CREATE INDEX IF NOT EXISTS royalty_by_status ON royalty_statements(status, period)',
    ])


def m007_store(conn):
    """Hardware store: frame products edited in the console and order requests from buyers (paid offline)."""
    conn.script([
        f'''CREATE TABLE IF NOT EXISTS store_products (
          id TEXT PRIMARY KEY, name_zh TEXT NOT NULL, name_en TEXT NOT NULL,
          summary_zh TEXT NOT NULL DEFAULT '', summary_en TEXT NOT NULL DEFAULT '',
          specs_zh TEXT NOT NULL DEFAULT '', specs_en TEXT NOT NULL DEFAULT '',
          price_cents INTEGER NOT NULL, aspect TEXT NOT NULL DEFAULT '16:9', orientation TEXT NOT NULL DEFAULT 'landscape',
          panels INTEGER NOT NULL DEFAULT 1, finish TEXT NOT NULL DEFAULT 'black',
          stock TEXT NOT NULL DEFAULT 'in_stock' CHECK(stock IN ('in_stock','preorder','sold_out')),
          active INTEGER NOT NULL DEFAULT 1, sort INTEGER NOT NULL DEFAULT 0,
          created_at {F} NOT NULL, updated_at {F} NOT NULL)''',
        f'''CREATE TABLE IF NOT EXISTS store_orders (
          id TEXT PRIMARY KEY, number TEXT NOT NULL UNIQUE, user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
          product_id TEXT NOT NULL REFERENCES store_products(id), product_name_zh TEXT NOT NULL, product_name_en TEXT NOT NULL,
          unit_price_cents INTEGER NOT NULL, quantity INTEGER NOT NULL, total_cents INTEGER NOT NULL,
          contact_name TEXT NOT NULL, phone TEXT NOT NULL, address TEXT NOT NULL, note TEXT NOT NULL DEFAULT '',
          status TEXT NOT NULL DEFAULT 'new' CHECK(status IN ('new','confirmed','shipped','delivered','cancelled')),
          tracking TEXT NOT NULL DEFAULT '', admin_note TEXT NOT NULL DEFAULT '', cancelled_by TEXT,
          created_at {F} NOT NULL, updated_at {F} NOT NULL, confirmed_at {F}, shipped_at {F}, delivered_at {F}, cancelled_at {F})''',
        'CREATE INDEX IF NOT EXISTS store_orders_by_user ON store_orders(user_id, created_at)',
        'CREATE INDEX IF NOT EXISTS store_orders_by_status ON store_orders(status, created_at)',
    ])
    # Starter line-up with placeholder prices: listed in development, hidden in production until an admin checks it.
    from . import config
    now, active = time.time(), 0 if config.settings.production else 1
    for sort, (pid, zh, en, summary_zh, summary_en, specs_zh, specs_en, price, panels, finish) in enumerate(STARTER_PRODUCTS):
        conn.execute('''INSERT INTO store_products(id,name_zh,name_en,summary_zh,summary_en,specs_zh,specs_en,price_cents,panels,finish,active,sort,created_at,updated_at)
                        VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT DO NOTHING''',
                     (pid, zh, en, summary_zh, summary_en, specs_zh, specs_en, price, panels, finish, active, sort, now, now))



def m008_website_editor(conn):
    """The buyer website's editable content: site-wide settings and page blocks (draft + published), publish history, images."""
    conn.script([
        f'''CREATE TABLE IF NOT EXISTS site_documents (
          key TEXT PRIMARY KEY, kind TEXT NOT NULL CHECK(kind IN ('site','page')),
          draft TEXT, published TEXT, revision INTEGER NOT NULL DEFAULT 0,
          updated_by TEXT REFERENCES users(id) ON DELETE SET NULL, updated_at {F},
          published_by TEXT REFERENCES users(id) ON DELETE SET NULL, published_at {F},
          created_at {F} NOT NULL)''',
        f'''CREATE TABLE IF NOT EXISTS site_revisions (
          id TEXT PRIMARY KEY, key TEXT NOT NULL, content TEXT,
          published_by TEXT REFERENCES users(id) ON DELETE SET NULL, published_at {F} NOT NULL)''',
        'CREATE INDEX IF NOT EXISTS site_revisions_by_key ON site_revisions(key, published_at)',
        f'''CREATE TABLE IF NOT EXISTS site_assets (
          id TEXT PRIMARY KEY, file TEXT NOT NULL UNIQUE, name TEXT NOT NULL DEFAULT '', width INTEGER NOT NULL, height INTEGER NOT NULL,
          bytes INTEGER NOT NULL, color TEXT NOT NULL DEFAULT '#cccccc',
          created_by TEXT REFERENCES users(id) ON DELETE SET NULL, created_at {F} NOT NULL)''',
    ])
    # The site-wide document and the four built-in pages exist from the start; empty means "the website's built-in defaults".
    now = time.time()
    for key, kind in (('site', 'site'), ('page:home', 'page'), ('page:frames', 'page'), ('page:art', 'page'), ('page:help', 'page')):
        conn.execute('INSERT INTO site_documents(key,kind,created_at) VALUES(?,?,?) ON CONFLICT DO NOTHING', (key, kind, now))

STARTER_PRODUCTS = [
    ('fr_156', 'ArtFrame 15.6″', 'ArtFrame 15.6″',
     '挂在墙上的一幅画。哑光屏、实木边框，作品随时间和心情更换。',
     'A painting on your wall: matte screen, solid wood frame, and art that changes with the hour.',
     '屏幕：15.6 英寸 IPS 哑光防眩光\n分辨率：1920 × 1080（16:9）\n边框：胡桃木实木\n连接：Wi-Fi 2.4 GHz\n安装：壁挂或桌面支架，横竖可用\n包装内：相框、电源适配器、壁挂件',
     'Screen: 15.6″ IPS, matte anti-glare\nResolution: 1920 × 1080 (16:9)\nFrame: solid walnut\nConnection: Wi-Fi 2.4 GHz\nMounting: wall or desk stand, landscape or portrait\nIn the box: frame, power adapter, wall mount',
     129900, 1, 'walnut'),
    ('fr_156_wall4', 'ArtFrame 画墙 · 四联', 'ArtFrame Gallery Wall · 4',
     '四块 15.6″ 相框拼成一面画墙，可以各放一幅，也可以合成一幅大作品。',
     'Four 15.6″ frames as one gallery wall: one work on each, or one large work across all four.',
     '屏幕：4 × 15.6 英寸 IPS 哑光\n分辨率：每块 1920 × 1080\n边框：黑色铝合金\n画墙：2 × 2 排布，同步播放\n包装内：4 块相框、电源适配器、安装模板',
     'Screens: 4 × 15.6″ IPS, matte\nResolution: 1920 × 1080 each\nFrame: black aluminium\nWall: 2 × 2 layout, synchronised playback\nIn the box: 4 frames, power adapters, mounting template',
     469900, 4, 'black'),
]


def m009_artists_page(conn) -> None:
    """Built-in "For artists" page of the buyer website (artists are one of the first-stage audiences). Empty: the web's default design."""
    conn.execute("INSERT INTO site_documents(key,kind,created_at) VALUES('page:artists','page',?) ON CONFLICT DO NOTHING", (time.time(),))


BROWSER_MODEL = 'Browser frame'  # same value as main.BROWSER_MODEL; a frame that runs in a browser tab, not hardware
STARTER_PLANS = [
    ('plan_month', '月度会员', 'Monthly membership', '按月续期，随时可停。', 'Renew month by month; stop whenever you like.', 30, 2900),
    ('plan_year', '年度会员', 'Annual membership', '一年畅享全部艺术家作品与专题订阅，最划算。', 'A full year of every artist work and collection. Best value.', 365, 29900),
]


def m010_membership(conn) -> None:
    """Membership of a home: starts by itself when its first hardware frame is activated, renewed with plans (paid offline)."""
    add_column(conn, 'workspaces', 'member_since', F)
    add_column(conn, 'workspaces', 'member_until', F)
    add_column(conn, 'devices', 'activated_at', F)  # set once, by the frame's first activation: its included membership is used
    conn.script([
        f"""CREATE TABLE IF NOT EXISTS member_plans (
          id TEXT PRIMARY KEY, name_zh TEXT NOT NULL, name_en TEXT NOT NULL,
          summary_zh TEXT NOT NULL DEFAULT '', summary_en TEXT NOT NULL DEFAULT '',
          days INTEGER NOT NULL, price_cents INTEGER NOT NULL, active INTEGER NOT NULL DEFAULT 1, sort INTEGER NOT NULL DEFAULT 0,
          created_at {F} NOT NULL, updated_at {F} NOT NULL)""",
        f"""CREATE TABLE IF NOT EXISTS member_renewals (
          id TEXT PRIMARY KEY, number TEXT NOT NULL UNIQUE,
          workspace_id TEXT NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
          user_id TEXT REFERENCES users(id) ON DELETE SET NULL,
          plan_id TEXT NOT NULL, plan_name_zh TEXT NOT NULL, plan_name_en TEXT NOT NULL, days INTEGER NOT NULL, price_cents INTEGER NOT NULL,
          status TEXT NOT NULL DEFAULT 'pending' CHECK(status IN ('pending','confirmed','cancelled','rejected')),
          note TEXT NOT NULL DEFAULT '', admin_note TEXT NOT NULL DEFAULT '', payment_reference TEXT NOT NULL DEFAULT '',
          created_at {F} NOT NULL, decided_at {F}, decided_by TEXT, period_start {F}, period_end {F})""",
        'CREATE INDEX IF NOT EXISTS member_renewals_by_workspace ON member_renewals(workspace_id, created_at)',
        'CREATE INDEX IF NOT EXISTS member_renewals_by_status ON member_renewals(status, created_at)',
        f"""CREATE TABLE IF NOT EXISTS member_events (
          id TEXT PRIMARY KEY, workspace_id TEXT NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
          kind TEXT NOT NULL CHECK(kind IN ('activation','renewal','adjustment')), days INTEGER NOT NULL,
          until_before {F}, until_after {F} NOT NULL, reference TEXT NOT NULL DEFAULT '', note TEXT NOT NULL DEFAULT '',
          actor_user_id TEXT, created_at {F} NOT NULL)""",
        'CREATE INDEX IF NOT EXISTS member_events_by_workspace ON member_events(workspace_id, created_at)',
    ])
    # Starter plans with placeholder prices: offered in development, hidden in production until an admin checks them.
    from . import config
    now, active = time.time(), 0 if config.settings.production else 1
    for sort, (pid, zh, en, summary_zh, summary_en, days, price) in enumerate(STARTER_PLANS):
        conn.execute("""INSERT INTO member_plans(id,name_zh,name_en,summary_zh,summary_en,days,price_cents,active,sort,created_at,updated_at)
                        VALUES(?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT DO NOTHING""", (pid, zh, en, summary_zh, summary_en, days, price, active, sort, now, now))
    # Homes that already have a hardware frame are members from today, with the period a new frame includes.
    homes: dict = {}
    for row in conn.execute('SELECT id, workspace_id, created_at FROM devices WHERE is_bound=1 AND workspace_id IS NOT NULL AND model<>?', (BROWSER_MODEL,)).fetchall():
        homes.setdefault(row['workspace_id'], []).append(row)
    for workspace_id, frames in homes.items():
        if not conn.execute('SELECT 1 FROM workspaces WHERE id=?', (workspace_id,)).fetchone():
            continue
        until = now + 365 * 86400
        conn.execute('UPDATE workspaces SET member_since=?, member_until=? WHERE id=? AND member_until IS NULL',
                     (min(f['created_at'] for f in frames), until, workspace_id))
        for frame in frames:
            conn.execute('UPDATE devices SET activated_at=? WHERE id=? AND activated_at IS NULL', (frame['created_at'], frame['id']))
        conn.execute("""INSERT INTO member_events(id,workspace_id,kind,days,until_before,until_after,reference,note,created_at)
                        VALUES(?,?,'activation',365,NULL,?,?,'existing home',?)""",
                     ('mev_' + secrets.token_hex(10), workspace_id, until, frames[0]['id'], now))


def m011_frame_settings(conn) -> None:
    """Per-frame display settings (brightness, sleep hours, caption, shuffle, pace), delivered to the frame and kept by it."""
    add_column(conn, 'devices', 'settings', "TEXT NOT NULL DEFAULT '{}'")
    add_column(conn, 'devices', 'settings_version', 'INTEGER NOT NULL DEFAULT 0')


def m012_collections(conn) -> None:
    """Curated collections that homes subscribe to and frames follow; a frame following one updates itself when it changes."""
    conn.script([
        f"""CREATE TABLE IF NOT EXISTS collections (
          id TEXT PRIMARY KEY, title_zh TEXT NOT NULL, title_en TEXT NOT NULL,
          summary_zh TEXT NOT NULL DEFAULT '', summary_en TEXT NOT NULL DEFAULT '',
          cadence TEXT NOT NULL DEFAULT 'monthly' CHECK(cadence IN ('weekly','monthly','seasonal','occasional')),
          published INTEGER NOT NULL DEFAULT 0, sort INTEGER NOT NULL DEFAULT 0, version INTEGER NOT NULL DEFAULT 1,
          created_by TEXT, created_at {F} NOT NULL, updated_at {F} NOT NULL, published_at {F})""",
        """CREATE TABLE IF NOT EXISTS collection_items (
          collection_id TEXT NOT NULL REFERENCES collections(id) ON DELETE CASCADE, position INTEGER NOT NULL,
          artwork_id TEXT NOT NULL REFERENCES artworks(id) ON DELETE CASCADE, PRIMARY KEY(collection_id, position))""",
        'CREATE INDEX IF NOT EXISTS collection_items_by_artwork ON collection_items(artwork_id)',
        f"""CREATE TABLE IF NOT EXISTS content_subscriptions (
          workspace_id TEXT NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
          collection_id TEXT NOT NULL REFERENCES collections(id) ON DELETE CASCADE,
          created_by TEXT, created_at {F} NOT NULL, PRIMARY KEY(workspace_id, collection_id))""",
        f"""CREATE TABLE IF NOT EXISTS device_channels (
          device_id TEXT PRIMARY KEY REFERENCES devices(id) ON DELETE CASCADE, workspace_id TEXT NOT NULL,
          collection_id TEXT NOT NULL REFERENCES collections(id) ON DELETE CASCADE,
          interval_seconds INTEGER NOT NULL DEFAULT 600, matte_style TEXT NOT NULL DEFAULT 'gallery_white',
          synced_key TEXT NOT NULL DEFAULT '', synced_at {F}, last_error TEXT NOT NULL DEFAULT '')""",
        'CREATE INDEX IF NOT EXISTS device_channels_by_collection ON device_channels(collection_id)',
    ])


AGREEMENT_V1 = (
    'ArtFrame 艺术家合作协议', 'ArtFrame Artist Agreement',
    """一、你授权我们做什么
你授予 ArtFrame 一项非独占的许可：把你提交并通过审核的作品，展示在 ArtFrame 会员的画框上，并在 ArtFrame 网站和管理后台中以缩略图预览。除此之外的任何用途，都需要你另行同意。

二、作品仍然属于你
著作权始终归你所有，本协议不转让任何权利。我们不出售你的原始文件，也不允许会员下载。是否允许二次创作、是否允许在网站首页公开展示，由你在每件作品的「版权与授权」中单独决定，并可随时更改。

三、你的承诺
你确认作品由你本人创作，或你已取得足以作出上述授权的权利；作品不侵犯他人的著作权、肖像权、商标权等合法权益，内容符合法律法规。

四、审核与下架
每件作品在发布前都会经过审核。你可以随时撤回任何作品：撤回后作品立即从作品库消失，已在画框上展示的会在画框下一次更换内容时移除。若作品收到权利投诉或不符合规范，我们可以先行下架并告知你原因。

五、收益
作品在其他会员的画框上每展示一小时，你按平台公布的费率获得收益；在你自己的画框上展示不计收益。每个自然月结束后生成月度结算单，我们按你填写的收款信息线下支付，并在结算单上记录付款凭证。费率调整只影响调整之后的展示。

六、署名与推广
作品展示时始终署你的艺术家名称。只有你开启了「允许公开展示」的作品，才会出现在网站首页或对外宣传中。

七、终止
你可以随时撤回全部作品并停止合作；已生成的结算单仍会照常支付。若一方严重违反本协议，另一方可以终止合作。

八、协议更新
协议更新时会生成新的版本。已发布的作品继续按你签署时的版本执行；提交新作品前，需要你确认新的版本。""",
    """1. What you allow us to do
You grant ArtFrame a non-exclusive licence to show the works you submit, once reviewed, on ArtFrame members' frames, and to show small previews of them on the ArtFrame website and console. Anything beyond that needs your separate consent.

2. Your work stays yours
Copyright stays with you; nothing in this agreement transfers it. We do not sell your original files and members cannot download them. Whether derivative works are allowed, and whether a work may be shown publicly on the website's homepage, is your choice for each work under "Rights", and you can change it at any time.

3. What you confirm
You made the work yourself, or you hold the rights needed to grant this licence. The work does not infringe anyone's copyright, likeness, trademark or other rights, and its content is lawful.

4. Review and removal
Every work is reviewed before it is published. You can withdraw any work at any time: it leaves the library at once, and frames showing it drop it at their next change. If a work receives a rights complaint or breaks the guidelines, we may take it down first and tell you why.

5. Earnings
You earn the published rate for every hour a work is shown on another member's frame; time on your own frames does not count. A statement is closed after each calendar month, paid offline to the payout details you give us, with the payment reference recorded on the statement. A change of rate only affects display time after the change.

6. Credit and promotion
Your artist name is always shown with your work. Only works for which you turned on "Allow public showcase" appear on the website's homepage or in promotion.

7. Ending
You can withdraw all your works and stop at any time; statements already closed are still paid. Either side may end the cooperation if the other seriously breaks this agreement.

8. Updates
A change to this agreement creates a new version. Published works stay under the version you signed; before you submit new works, we ask you to accept the new version.""",
)


def m013_artist_agreement(conn) -> None:
    """Artists sign the current agreement before submitting works; every version and signature is kept."""
    conn.script([
        f"""CREATE TABLE IF NOT EXISTS agreement_versions (
          version INTEGER PRIMARY KEY, title_zh TEXT NOT NULL, title_en TEXT NOT NULL, body_zh TEXT NOT NULL, body_en TEXT NOT NULL,
          published_by TEXT, published_at {F} NOT NULL)""",
        f"""CREATE TABLE IF NOT EXISTS artist_signatures (
          id TEXT PRIMARY KEY, user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
          version INTEGER NOT NULL REFERENCES agreement_versions(version),
          legal_name TEXT NOT NULL, party_type TEXT NOT NULL DEFAULT 'individual' CHECK(party_type IN ('individual','organization')),
          signed_at {F} NOT NULL, ip TEXT NOT NULL DEFAULT '', user_agent TEXT NOT NULL DEFAULT '', UNIQUE(user_id, version))""",
    ])
    conn.execute('INSERT INTO agreement_versions(version,title_zh,title_en,body_zh,body_en,published_at) VALUES(1,?,?,?,?,?) ON CONFLICT DO NOTHING',
                 (*AGREEMENT_V1, time.time()))


def m014_growth(conn) -> None:
    """Marketing: self-media posts and ad placements as campaigns with a tracked link; visits per day; attribution of sign-ups and orders."""
    add_column(conn, 'users', 'ref_code', "TEXT NOT NULL DEFAULT ''")
    add_column(conn, 'store_orders', 'ref_code', "TEXT NOT NULL DEFAULT ''")
    conn.script([
        f"""CREATE TABLE IF NOT EXISTS campaigns (
          id TEXT PRIMARY KEY, code TEXT NOT NULL UNIQUE, name TEXT NOT NULL, kind TEXT NOT NULL CHECK(kind IN ('post','ad')),
          platform TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'planned' CHECK(status IN ('planned','live','paused','ended')),
          landing TEXT NOT NULL DEFAULT '/', post_url TEXT NOT NULL DEFAULT '', starts_at {F}, ends_at {F},
          budget_cents INTEGER NOT NULL DEFAULT 0, spend_cents INTEGER NOT NULL DEFAULT 0, notes TEXT NOT NULL DEFAULT '',
          created_by TEXT, created_at {F} NOT NULL, updated_at {F} NOT NULL)""",
        """CREATE TABLE IF NOT EXISTS campaign_visits (
          code TEXT NOT NULL, visit_day TEXT NOT NULL, visits INTEGER NOT NULL DEFAULT 0, PRIMARY KEY(code, visit_day))""",
    ])


def m015_member_and_legal_pages(conn) -> None:
    """Built-in website pages: membership, terms of service and privacy. Empty: the web's default text."""
    now = time.time()
    for slug in ('membership', 'terms', 'privacy'):
        conn.execute("INSERT INTO site_documents(key,kind,created_at) VALUES(?,'page',?) ON CONFLICT DO NOTHING", ('page:' + slug, now))


AGREEMENT_V2 = (
    'ArtFrame 艺术家合作协议', 'ArtFrame Artist Agreement',
    """一、你授权我们做什么
你授予 ArtFrame 一项非独占的许可：把你提交并通过审核的作品，展示在 ArtFrame 会员的画框上，并在 ArtFrame 网站和管理后台中以低分辨率预览图呈现。除此之外的任何用途，都需要你另行同意。我们不会把你的作品用于训练人工智能模型，也不会许可他人这样做。

二、许可的期限
许可从作品发布之日开始，到作品下架之日结束，不随平台存续而永久有效。你撤回作品、我们下架作品或本协议终止后，许可即告结束，但有两项例外：（1）撤回通知期内，作品继续按本协议展示并计收益；（2）已售出的限量版，其收藏者的展示许可长期有效，不受作品下架或本协议终止影响。若 ArtFrame 停止运营，除已售出的限量版外，全部许可随之终止。

三、作品仍然属于你
著作权始终归你所有，本协议不转让任何权利。会员只能看到预览图，不能下载；原始文件只发送到画框，以及购买了该作品限量版的收藏者。

四、二次创作与技术适配
「不允许二次创作」是默认选择：任何人不得改编、拼贴、调色或以其他方式改动你的作品。为了在不同比例的画框上展示，我们会做等比缩放，并在画面四周留出卡纸，这不属于二次创作。只有当你为某件作品开启「允许裁切适配」时，画框才会围绕你设定的视觉中心裁去边缘以铺满屏幕。是否允许二次创作、裁切适配、网站首页公开展示，由你逐件决定，可随时更改，更改只影响之后的展示。

五、你的承诺
你确认作品由你本人创作，或你已取得足以作出上述授权的权利；作品不侵犯他人的著作权、肖像权、商标权等合法权益，内容符合法律法规。

六、审核、撤回与下架
每件作品在发布前都会经过审核。撤回不需要我们批准：尚未被任何会员使用的作品立即撤回；已在会员的画框、播放列表或专题中使用的作品，自你提出之日起经过通知期（以提出时平台公布的天数为准）后下架，期间你可以取消撤回。通知期让订阅了作品的会员有时间调整。若作品收到权利投诉或不符合规范，我们可以立即下架并告知你原因。

七、限量版
你可以为作品设定限量版的数量和价格。每售出一版，你按平台公布的比例获得分成。一旦售出第一版，版数不得再增加。收藏者获得的是在自己画框上长期展示该作品、并查看原始文件的许可，不取得著作权，也不得转售文件或用于商业用途。

八、收益
作品在其他会员的画框上每展示一小时，你按平台公布的费率获得收益；在你自己的画框上展示不计收益。每个自然月结束后生成月度结算单，其中包含展示收益与限量版分成，我们按你填写的收款信息线下支付，并在结算单上记录付款凭证。结算以人民币计；页面上以其他货币显示的金额按平台公布的参考汇率折算，仅供参考。费率调整只影响调整之后的展示。

九、署名与数据
作品展示时始终署你的艺术家名称。只有你开启了「允许公开展示」的作品，才会出现在网站首页或对外宣传中。我们向你提供汇总后的使用数据（播放、时长、画框规格、受欢迎的题材），不会提供任何会员的身份信息。

十、终止
你可以随时撤回全部作品并停止合作；已生成的结算单仍会照常支付。若一方严重违反本协议，另一方可以终止合作。

十一、协议更新
协议更新时会生成新的版本。已发布的作品继续按你签署时的版本执行；提交新作品前，需要你确认新的版本。""",
    """1. What you allow us to do
You grant ArtFrame a non-exclusive licence to show the works you submit, once reviewed, on ArtFrame members' frames, and to show low-resolution previews of them on the ArtFrame website and console. Anything beyond that needs your separate consent. We do not use your works to train artificial-intelligence models and do not allow others to.

2. How long the licence lasts
The licence runs from the day a work is published until the day it is taken down. It is not perpetual and does not last for the platform's lifetime. When you withdraw a work, we take it down or this agreement ends, the licence ends, with two exceptions: (1) during the withdrawal notice period the work is still shown, and still earns, under this agreement; (2) for editions already sold, the collector's licence to display the work continues and is not affected by a withdrawal or by the end of this agreement. If ArtFrame stops operating, every licence ends with it except for editions already sold.

3. Your work stays yours
Copyright stays with you; nothing in this agreement transfers it. Members only see previews and cannot download them. The original file is sent only to frames, and to collectors who bought an edition of that work.

4. Derivative works and technical fitting
"Derivative works: not allowed" is the default: nobody may adapt, collage, recolour or otherwise alter your work. To show a work on frames of different proportions we scale it and surround it with a mat; that is not a derivative work. Only when you turn on "Allow cropping to fit" for a work may a frame trim its edges, around the focal point you set, to fill the screen. Derivatives, cropping and public showcase on the website's homepage are your choice for each work; you can change them at any time, and a change applies to later display only.

5. What you confirm
You made the work yourself, or you hold the rights needed to grant this licence. The work does not infringe anyone's copyright, likeness, trademark or other rights, and its content is lawful.

6. Review, withdrawal and removal
Every work is reviewed before it is published. Withdrawing needs no approval from us: a work no member uses is withdrawn at once; a work that is on members' frames, in their playlists or in a collection is taken down after a notice period (the number of days published by the platform when you ask), during which you can cancel the withdrawal. The notice period gives members who rely on the work time to adjust. If a work receives a rights complaint or breaks the guidelines, we may take it down immediately and tell you why.

7. Editions
You may offer a work as a limited edition and set its size and price. For every edition sold you receive the share published by the platform. Once the first edition is sold, the size of the edition cannot be increased. A collector receives a lasting licence to display the work on their own frames and to view the original file; they do not acquire copyright and may not resell the file or use it commercially.

8. Earnings
You earn the published rate for every hour a work is shown on another member's frame; time on your own frames does not count. A statement is closed after each calendar month, covering display earnings and your share of edition sales, and is paid offline to the payout details you give us, with the payment reference recorded on the statement. Statements are settled in CNY; amounts shown in another currency are converted at the platform's published reference rate and are indicative only. A change of rate only affects display time after the change.

9. Credit and data
Your artist name is always shown with your work. Only works for which you turned on "Allow public showcase" appear on the website's homepage or in promotion. We give you aggregated usage data (plays, hours, frame formats, popular subjects) and never anything that identifies a member.

10. Ending
You can withdraw all your works and stop at any time; statements already closed are still paid. Either side may end the cooperation if the other seriously breaks this agreement.

11. Updates
A change to this agreement creates a new version. Published works stay under the version you signed; before you submit new works, we ask you to accept the new version.""",
)


def m016_collecting_and_fit(conn) -> None:
    """Collecting (limited editions bought by a home), withdrawal with a notice period, how a work fits a frame's format
    (frame aspect, focal point, cropping permission), a person's country and language, and agreement version 2."""
    add_column(conn, 'users', 'country', "TEXT NOT NULL DEFAULT ''")
    add_column(conn, 'users', 'locale', "TEXT NOT NULL DEFAULT ''")
    add_column(conn, 'devices', 'aspect', "TEXT NOT NULL DEFAULT '16:9'")
    add_column(conn, 'artworks', 'withdraw_requested_at', F)
    add_column(conn, 'artworks', 'withdraw_at', F)  # set while a published work is in its withdrawal notice period
    add_column(conn, 'artworks', 'allow_crop', 'INTEGER NOT NULL DEFAULT 1')
    add_column(conn, 'artworks', 'focus_x', 'INTEGER NOT NULL DEFAULT 50')  # focal point, percent from the left / top
    add_column(conn, 'artworks', 'focus_y', 'INTEGER NOT NULL DEFAULT 50')
    add_column(conn, 'artworks', 'edition_size', 'INTEGER NOT NULL DEFAULT 0')  # 0: not offered as an edition
    add_column(conn, 'artworks', 'edition_price_cents', 'INTEGER NOT NULL DEFAULT 0')
    add_column(conn, 'royalty_statements', 'sales_count', 'INTEGER NOT NULL DEFAULT 0')
    add_column(conn, 'royalty_statements', 'sales_cents', 'INTEGER NOT NULL DEFAULT 0')  # part of amount_cents that is edition sales
    # An artist's work is shown whole unless the artist allows cropping; a home's own pictures and the samples may be cropped.
    conn.execute("UPDATE artworks SET allow_crop=0 WHERE source='artist'")
    conn.script([
        f"""CREATE TABLE IF NOT EXISTS acquisitions (
          id TEXT PRIMARY KEY, number TEXT NOT NULL UNIQUE, artwork_id TEXT NOT NULL REFERENCES artworks(id),
          workspace_id TEXT NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
          user_id TEXT REFERENCES users(id) ON DELETE SET NULL, artist_user_id TEXT,
          title_zh TEXT NOT NULL, title_en TEXT NOT NULL, creator TEXT NOT NULL DEFAULT '',
          price_cents INTEGER NOT NULL, artist_share_cents INTEGER NOT NULL DEFAULT 0,
          edition_no INTEGER, edition_size INTEGER NOT NULL,
          status TEXT NOT NULL DEFAULT 'pending' CHECK(status IN ('pending','confirmed','cancelled','rejected')),
          note TEXT NOT NULL DEFAULT '', admin_note TEXT NOT NULL DEFAULT '', payment_reference TEXT NOT NULL DEFAULT '',
          created_at {F} NOT NULL, decided_at {F}, decided_by TEXT, UNIQUE(artwork_id, edition_no))""",
        'CREATE INDEX IF NOT EXISTS acquisitions_by_workspace ON acquisitions(workspace_id, status)',
        'CREATE INDEX IF NOT EXISTS acquisitions_by_status ON acquisitions(status, created_at)',
        'CREATE INDEX IF NOT EXISTS acquisitions_by_artist ON acquisitions(artist_user_id, decided_at)',
    ])
    # The new template replaces the built-in one; an agreement an administrator wrote themselves is left alone.
    latest = conn.execute('SELECT version, body_zh FROM agreement_versions ORDER BY version DESC LIMIT 1').fetchone()
    if latest and latest['body_zh'] == AGREEMENT_V1[2]:
        conn.execute('INSERT INTO agreement_versions(version,title_zh,title_en,body_zh,body_en,published_at) VALUES(?,?,?,?,?,?)',
                     (latest['version'] + 1, *AGREEMENT_V2, time.time()))


CATEGORY_SEED = [
    ('avant_garde', '青年先锋艺术', 'Avant-garde'), ('illustration', '插画', 'Illustration'), ('photography', '摄影', 'Photography'),
    ('guofeng', '国风', 'Chinese art'), ('kids_doodle', '儿童涂鸦', 'Kids’ doodles'), ('antiques', '古玩', 'Antiques'),
    ('motion', '动态光影', 'Light & motion'),
]


def m017_categories_and_ai(conn) -> None:
    """Categories an administrator edits (they were a fixed list), how AI was used in a work (declared by whoever uploads
    it), a work's permission for gentle motion on frames, and AI studio jobs that belong to an artist rather than a home."""
    conn.script([
        f"""CREATE TABLE IF NOT EXISTS categories (
          key TEXT PRIMARY KEY, name_zh TEXT NOT NULL, name_en TEXT NOT NULL, sort INTEGER NOT NULL DEFAULT 0,
          active INTEGER NOT NULL DEFAULT 1, created_at {F} NOT NULL)""",
    ])
    now = time.time()
    for index, (key, zh, en) in enumerate(CATEGORY_SEED):
        if not conn.execute('SELECT 1 FROM categories WHERE key=?', (key,)).fetchone():
            conn.execute('INSERT INTO categories(key,name_zh,name_en,sort,active,created_at) VALUES(?,?,?,?,1,?)', (key, zh, en, index, now))
    # none: made without AI; assisted: AI helped (upscaling, extension, a motion version of the artist's own picture);
    # generated: mostly made by a model from a prompt. '' = not declared yet (works uploaded before this existed).
    add_column(conn, 'artworks', 'ai_use', "TEXT NOT NULL DEFAULT ''")
    add_column(conn, 'artworks', 'ai_note', "TEXT NOT NULL DEFAULT ''")
    add_column(conn, 'artworks', 'allow_motion', 'INTEGER NOT NULL DEFAULT 1')  # may a frame move slowly across a still
    conn.execute("UPDATE artworks SET allow_motion=0 WHERE source='artist'")
    conn.execute("UPDATE artworks SET ai_use='none' WHERE source='demo'")
    add_column(conn, 'studio_jobs', 'user_id', 'TEXT')      # an artist's job (workspace_id is NULL then)
    conn.script([f'CREATE TABLE IF NOT EXISTS artist_media (name TEXT PRIMARY KEY, user_id TEXT NOT NULL, created_at {F} NOT NULL)'])


def m018_concept_store(conn) -> None:
    """Sellable prototypes, trial registrations, pilot membership prices and the 2027 image model.

    The four shop items are concept prototypes, not stock: they are shown, priced for the console and
    can accept trial registrations, but cannot take an order. The membership plans are made purchasable
    at the pilot prices from the December 2026 review (CNY 49/month, CNY 499/year). The old image
    model is replaced before its OpenAI retirement date of 2027-02-10.
    """
    add_column(conn, 'store_products', 'concept', 'INTEGER NOT NULL DEFAULT 0')
    conn.script([f'''CREATE TABLE IF NOT EXISTS store_trials (
          id TEXT PRIMARY KEY,
          product_id TEXT NOT NULL REFERENCES store_products(id) ON DELETE CASCADE,
          name TEXT NOT NULL, email TEXT NOT NULL, phone TEXT NOT NULL DEFAULT '',
          city TEXT NOT NULL DEFAULT '', note TEXT NOT NULL DEFAULT '',
          ref_code TEXT NOT NULL DEFAULT '', created_at {F} NOT NULL,
          UNIQUE(product_id, email))''',
        'CREATE INDEX IF NOT EXISTS store_trials_by_created ON store_trials(created_at)'])

    now = time.time()
    # The whole current line-up is at proof-of-concept stage. An administrator can clear this per product
    # once a batch has passed the delivery, cost and support gates.
    conn.execute('UPDATE store_products SET concept=1')
    conn.execute("UPDATE store_products SET name_zh=REPLACE(name_zh,'ArtFrame','Miowl ArtFrame') WHERE name_zh LIKE 'ArtFrame%'")
    conn.execute("UPDATE store_products SET name_en=REPLACE(name_en,'ArtFrame','Miowl ArtFrame') WHERE name_en LIKE 'ArtFrame%'")
    # The 8-inch model claimed both a 4:3 panel and a 1920x1920 pixel count. Until the panel is verified
    # and a factory specification is attached, the resolution is deliberately left as "to be confirmed".
    conn.execute("""UPDATE store_products
                    SET specs_zh=REPLACE(specs_zh,'1920 × 1920（4:3）','待确认（4:3 画幅）'),
                        specs_en=REPLACE(specs_en,'1920 × 1920 (4:3)','to be confirmed (4:3)')
                    WHERE specs_zh LIKE '%1920 × 1920（4:3）%' OR specs_en LIKE '%1920 × 1920 (4:3)%'""")
    # The platform's own showcase works should use the same brand name.
    conn.execute("UPDATE artworks SET creator='Miowl ArtFrame Studio' WHERE creator='ArtFrame Studio'")

    # The plans existed but were hidden in production (placeholder prices), so the public list was empty.
    # These are the 90-day test prices, not a final price list.
    conn.execute("UPDATE member_plans SET active=1, days=30, price_cents=4900, updated_at=? WHERE id='plan_month'", (now,))
    conn.execute("UPDATE member_plans SET active=1, days=365, price_cents=49900, updated_at=? WHERE id='plan_year'", (now,))

    # Image models saved by an administrator override the code default. Move any saved gpt-image-2
    # configuration to its published successor now rather than letting studio jobs fail in February.
    row = conn.execute("SELECT value FROM platform_settings WHERE key='ai_services'").fetchone()
    if row:
        try:
            saved = json.loads(row['value'])
        except (TypeError, ValueError):
            saved = None
        image = saved.get('image') if isinstance(saved, dict) else None
        if isinstance(image, dict) and image.get('model') in ('gpt-image-2', 'gpt-image-2-2026-04-21'):
            image['model'] = 'gpt-image-2.6-sunburst'
            conn.execute("UPDATE platform_settings SET value=?, updated_at=? WHERE key='ai_services'",
                         (json.dumps(saved, ensure_ascii=False), now))



def m019_miowl_brand(conn) -> None:
    """Finish the brand rename to Miowl and record the verified 8-inch 4:3 panel.

    The previous migration used the working name "Miowl ArtFrame" while the public brand was
    still being decided. This one shortens every stored surface to Miowl (products, showcases,
    device models, saved website copy and the SEO organisation) and replaces the 8-inch
    resolution placeholder with the information the supplier confirmed: a 4:3 panel. The
    artist agreement versions are deliberately left untouched: they are signed documents and
    a brand change there needs a new version and a fresh signature.
    """
    for column in ('name_zh', 'name_en', 'summary_zh', 'summary_en', 'specs_zh', 'specs_en'):
        conn.execute(f"""UPDATE store_products SET {column}=REPLACE({column},'Miowl ArtFrame','Miowl')
                         WHERE {column} LIKE '%Miowl ArtFrame%'""")
    conn.execute("UPDATE artworks SET creator=REPLACE(creator,'Miowl ArtFrame','Miowl') WHERE creator LIKE '%Miowl ArtFrame%'")
    conn.execute("UPDATE devices SET model=REPLACE(model,'ArtFrame','Miowl') WHERE model LIKE 'ArtFrame%'")
    conn.execute("""UPDATE store_products
                    SET specs_zh=REPLACE(specs_zh,'分辨率：待确认（4:3 画幅）','画幅：4:3（原厂确认）'),
                        specs_en=REPLACE(specs_en,'Resolution: to be confirmed (4:3)','Aspect ratio: 4:3 (confirmed)')
                    WHERE specs_zh LIKE '%分辨率：待确认（4:3 画幅）%' OR specs_en LIKE '%Resolution: to be confirmed (4:3)%'""")
    conn.execute("UPDATE store_products SET specs_zh=REPLACE(specs_zh,'屏幕：8英寸','屏幕：8 英寸') WHERE specs_zh LIKE '%屏幕：8英寸%'")
    conn.execute("""UPDATE site_documents
                    SET draft=REPLACE(draft,'Miowl ArtFrame','Miowl'),
                        published=REPLACE(published,'Miowl ArtFrame','Miowl')
                    WHERE draft LIKE '%Miowl ArtFrame%' OR published LIKE '%Miowl ArtFrame%'""")
    conn.execute("""UPDATE platform_settings SET value=REPLACE(value,'Miowl ArtFrame','Miowl')
                    WHERE key='seo' AND value LIKE '%Miowl ArtFrame%'""")


def m020_pilot_invites(conn) -> None:
    """Pilot access for self-screen households: one-time invitations with a named trial cohort.

    The first cohort is Shanghai / Hangzhou. An invitation is consumed by one account and one home;
    the days and city are kept with the invitation so the 30 / 90 / 365 day comparison stays auditable
    even though the grant itself is recorded in the normal membership history.
    """
    conn.script([f'''CREATE TABLE IF NOT EXISTS pilot_invites (
          id TEXT PRIMARY KEY,
          token_hash TEXT NOT NULL UNIQUE,
          email TEXT NOT NULL,
          name TEXT NOT NULL DEFAULT '',
          city TEXT NOT NULL CHECK(city IN ('shanghai','hangzhou')),
          country TEXT NOT NULL DEFAULT 'CN',
          cohort_days INTEGER NOT NULL CHECK(cohort_days IN (30,90,365)),
          note TEXT NOT NULL DEFAULT '',
          created_by TEXT REFERENCES users(id) ON DELETE SET NULL,
          created_at {F} NOT NULL,
          expires_at {F} NOT NULL,
          accepted_at {F},
          accepted_user_id TEXT REFERENCES users(id) ON DELETE SET NULL,
          accepted_workspace_id TEXT REFERENCES workspaces(id) ON DELETE SET NULL,
          revoked_at {F})''',
        'CREATE INDEX IF NOT EXISTS pilot_invites_by_email ON pilot_invites(email)',
        'CREATE INDEX IF NOT EXISTS pilot_invites_by_created ON pilot_invites(created_at)'])


def m021_billing_ledger(conn) -> None:
    """One money ledger for membership now and for spaces / creator tools later.

    The existing member_renewals rows stay the request-and-history store. A confirmed membership renewal
    gets one paid billing_order and one payment transaction; the migration backfills already-confirmed
    renewals. New payment providers and products will write the same two tables.
    """
    conn.script([f'''CREATE TABLE IF NOT EXISTS billing_orders (
          id TEXT PRIMARY KEY,
          number TEXT NOT NULL UNIQUE,
          owner_type TEXT NOT NULL,
          owner_id TEXT NOT NULL,
          product TEXT NOT NULL,
          source_ref TEXT NOT NULL,
          description_zh TEXT NOT NULL DEFAULT '',
          description_en TEXT NOT NULL DEFAULT '',
          amount_cents INTEGER NOT NULL,
          currency TEXT NOT NULL DEFAULT 'CNY',
          status TEXT NOT NULL DEFAULT 'pending' CHECK(status IN ('pending','paid','cancelled','refunded')),
          provider TEXT NOT NULL DEFAULT 'manual',
          provider_ref TEXT NOT NULL DEFAULT '',
          metadata TEXT NOT NULL DEFAULT '{{}}',
          created_by TEXT REFERENCES users(id) ON DELETE SET NULL,
          created_at {F} NOT NULL,
          paid_at {F},
          cancelled_at {F},
          refunded_at {F},
          UNIQUE(product, source_ref))''',
        'CREATE INDEX IF NOT EXISTS billing_orders_by_owner ON billing_orders(owner_type, owner_id, created_at)',
        'CREATE INDEX IF NOT EXISTS billing_orders_by_created ON billing_orders(created_at)',
        f'''CREATE TABLE IF NOT EXISTS billing_transactions (
          id TEXT PRIMARY KEY,
          order_id TEXT NOT NULL REFERENCES billing_orders(id) ON DELETE CASCADE,
          kind TEXT NOT NULL CHECK(kind IN ('payment','refund')),
          amount_cents INTEGER NOT NULL,
          currency TEXT NOT NULL,
          provider TEXT NOT NULL,
          provider_ref TEXT NOT NULL DEFAULT '',
          status TEXT NOT NULL DEFAULT 'succeeded' CHECK(status IN ('pending','succeeded','failed','cancelled')),
          note TEXT NOT NULL DEFAULT '',
          created_by TEXT REFERENCES users(id) ON DELETE SET NULL,
          created_at {F} NOT NULL)''',
        'CREATE INDEX IF NOT EXISTS billing_transactions_by_order ON billing_transactions(order_id, created_at)'])

    # Membership payments confirmed before this ledger existed must be reconcilable in the same place.
    for renewal in conn.execute("SELECT * FROM member_renewals WHERE status='confirmed'").fetchall():
        actor = renewal['decided_by'] if renewal['decided_by'] and conn.execute(
            'SELECT 1 FROM users WHERE id=?', (renewal['decided_by'],)).fetchone() else None
        order_id = 'bo_' + secrets.token_hex(10)
        paid_at = renewal['decided_at'] or renewal['created_at']
        conn.execute('''INSERT INTO billing_orders(id,number,owner_type,owner_id,product,source_ref,description_zh,description_en,
                                                       amount_cents,currency,status,provider,provider_ref,metadata,created_by,created_at,paid_at)
                        VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)''',
                     (order_id, 'BO-' + renewal['number'], 'workspace', renewal['workspace_id'], 'membership', renewal['id'],
                      renewal['plan_name_zh'], renewal['plan_name_en'], renewal['price_cents'], 'CNY', 'paid', 'manual',
                      renewal['payment_reference'], json.dumps({'plan_id': renewal['plan_id'], 'days': renewal['days'],
                                                                'renewal_id': renewal['id'], 'renewal_number': renewal['number'],
                                                                'period_start': renewal['period_start'], 'period_end': renewal['period_end']},
                                                               ensure_ascii=False),
                      actor, renewal['created_at'], paid_at))
        conn.execute('''INSERT INTO billing_transactions(id,order_id,kind,amount_cents,currency,provider,provider_ref,status,note,created_by,created_at)
                        VALUES(?,?,?,?,?,?,?,?,?,?,?)''',
                     ('bt_' + secrets.token_hex(10), order_id, 'payment', renewal['price_cents'], 'CNY', 'manual',
                      renewal['payment_reference'], 'succeeded', '', actor, paid_at))



def m022_stripe_checkout(conn) -> None:
    """Stripe Checkout references on a billing order, so a webhook can match one session to one order."""
    add_column(conn, 'billing_orders', 'checkout_session', "TEXT NOT NULL DEFAULT ''")
    add_column(conn, 'billing_orders', 'checkout_url', "TEXT NOT NULL DEFAULT ''")



def m023_space_inquiries(conn) -> None:
    """B2B venue inquiries before a space subscription exists."""
    conn.script([f'''CREATE TABLE IF NOT EXISTS space_inquiries (
          id TEXT PRIMARY KEY,
          company TEXT NOT NULL,
          contact_name TEXT NOT NULL,
          email TEXT NOT NULL,
          phone TEXT NOT NULL DEFAULT '',
          city TEXT NOT NULL DEFAULT '',
          market TEXT NOT NULL DEFAULT 'cn' CHECK(market IN ('cn','na')),
          venue_type TEXT NOT NULL DEFAULT '',
          screens INTEGER NOT NULL DEFAULT 1 CHECK(screens BETWEEN 1 AND 3),
          message TEXT NOT NULL DEFAULT '',
          consent_at {F} NOT NULL,
          status TEXT NOT NULL DEFAULT 'new' CHECK(status IN ('new','contacted','qualified','won','lost')),
          notes TEXT NOT NULL DEFAULT '',
          source TEXT NOT NULL DEFAULT 'website',
          created_at {F} NOT NULL,
          updated_at {F} NOT NULL)''',
        'CREATE INDEX IF NOT EXISTS space_inquiries_by_created ON space_inquiries(created_at)',
        'CREATE INDEX IF NOT EXISTS space_inquiries_by_status ON space_inquiries(status)'])



def m024_space_subscriptions(conn) -> None:
    """Managed B2B spaces created from won inquiries, and their staff-managed workspace."""
    add_column(conn, 'workspaces', 'kind', "TEXT NOT NULL DEFAULT 'home'")
    conn.script([f'''CREATE TABLE IF NOT EXISTS spaces (
          id TEXT PRIMARY KEY,
          inquiry_id TEXT UNIQUE REFERENCES space_inquiries(id) ON DELETE SET NULL,
          name TEXT NOT NULL,
          contact_name TEXT NOT NULL,
          email TEXT NOT NULL,
          phone TEXT NOT NULL DEFAULT '',
          city TEXT NOT NULL DEFAULT '',
          market TEXT NOT NULL DEFAULT 'cn',
          workspace_id TEXT UNIQUE REFERENCES workspaces(id) ON DELETE SET NULL,
          status TEXT NOT NULL DEFAULT 'onboarding' CHECK(status IN ('onboarding','active','paused','ended')),
          currency TEXT NOT NULL DEFAULT 'CNY' CHECK(currency IN ('CNY','USD')),
          setup_fee_cents INTEGER NOT NULL,
          monthly_fee_cents INTEGER NOT NULL,
          screen_limit INTEGER NOT NULL DEFAULT 3 CHECK(screen_limit BETWEEN 1 AND 3),
          commercial_terms TEXT NOT NULL DEFAULT '',
          notes TEXT NOT NULL DEFAULT '',
          period_start {F},
          period_end {F},
          started_at {F},
          created_by TEXT REFERENCES users(id) ON DELETE SET NULL,
          created_at {F} NOT NULL,
          updated_at {F} NOT NULL)''',
        'CREATE INDEX IF NOT EXISTS spaces_by_created ON spaces(created_at)',
        'CREATE INDEX IF NOT EXISTS spaces_by_status ON spaces(status)',
        'CREATE INDEX IF NOT EXISTS spaces_by_workspace ON spaces(workspace_id)'])



def m025_ai_studio(conn) -> None:
    """AI Studio plans, subscriptions and the quota usage ledger for the artist lab."""
    now = time.time()
    conn.script([f'''CREATE TABLE IF NOT EXISTS ai_plans (
          code TEXT PRIMARY KEY,
          name_zh TEXT NOT NULL,
          name_en TEXT NOT NULL,
          price_cents INTEGER NOT NULL,
          currency TEXT NOT NULL DEFAULT 'CNY',
          images INTEGER NOT NULL,
          video_seconds INTEGER NOT NULL,
          days INTEGER NOT NULL,
          active INTEGER NOT NULL DEFAULT 1,
          sort INTEGER NOT NULL DEFAULT 0,
          created_at {F} NOT NULL,
          updated_at {F} NOT NULL)''',
        f'''CREATE TABLE IF NOT EXISTS ai_subscriptions (
          id TEXT PRIMARY KEY,
          user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
          plan_code TEXT NOT NULL REFERENCES ai_plans(code),
          status TEXT NOT NULL DEFAULT 'active' CHECK(status IN ('active','expired','cancelled')),
          period_start {F} NOT NULL,
          period_end {F} NOT NULL,
          order_id TEXT REFERENCES billing_orders(id) ON DELETE SET NULL,
          created_by TEXT REFERENCES users(id) ON DELETE SET NULL,
          created_at {F} NOT NULL,
          updated_at {F} NOT NULL)''',
        f'''CREATE TABLE IF NOT EXISTS ai_usage (
          id TEXT PRIMARY KEY,
          user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
          job_id TEXT NOT NULL UNIQUE,
          plan_code TEXT NOT NULL,
          subscription_id TEXT REFERENCES ai_subscriptions(id) ON DELETE SET NULL,
          kind TEXT NOT NULL CHECK(kind IN ('image','video')),
          image_units INTEGER NOT NULL DEFAULT 0,
          video_seconds INTEGER NOT NULL DEFAULT 0,
          status TEXT NOT NULL DEFAULT 'reserved' CHECK(status IN ('reserved','consumed','refunded')),
          created_at {F} NOT NULL,
          updated_at {F} NOT NULL)''',
        'CREATE INDEX IF NOT EXISTS ai_subscriptions_by_user ON ai_subscriptions(user_id, period_end)',
        'CREATE INDEX IF NOT EXISTS ai_usage_by_user ON ai_usage(user_id, created_at)',
        'CREATE INDEX IF NOT EXISTS ai_usage_by_subscription ON ai_usage(subscription_id, status)',
        'CREATE INDEX IF NOT EXISTS ai_usage_by_status ON ai_usage(status, updated_at)'])
    if not conn.execute("SELECT 1 FROM ai_plans WHERE code='studio'").fetchone():
        conn.execute('''INSERT INTO ai_plans(code,name_zh,name_en,price_cents,currency,images,video_seconds,days,active,sort,created_at,updated_at)
                        VALUES(?,?,?,?,?,?,?,?,?,?,?,?)''',
                     ('studio', 'AI Studio', 'AI Studio', 9900, 'CNY', 30, 20, 30, 1, 1, now, now))



def m026_artist_pool(conn) -> None:
    """Members on the new (v3) rules and auditable dry-runs of the artist revenue pool."""
    add_column(conn, 'workspaces', 'revenue_rules', "TEXT NOT NULL DEFAULT 'legacy'")
    # Pilot households are part of the new programme. Existing homes stay on their legacy 365-day commitments.
    conn.execute("UPDATE workspaces SET revenue_rules='v3' WHERE id IN (SELECT accepted_workspace_id FROM pilot_invites WHERE accepted_workspace_id IS NOT NULL)")
    conn.script([f'''CREATE TABLE IF NOT EXISTS artist_pool_runs (
          id TEXT PRIMARY KEY,
          period TEXT NOT NULL,
          cohort TEXT NOT NULL CHECK(cohort IN ('v3','simulation')),
          currency TEXT NOT NULL DEFAULT 'CNY',
          rate_bps INTEGER NOT NULL,
          fee_bps INTEGER NOT NULL DEFAULT 0,
          tax_bps INTEGER NOT NULL DEFAULT 0,
          gross_cents INTEGER NOT NULL,
          refunds_cents INTEGER NOT NULL,
          fees_cents INTEGER NOT NULL,
          tax_cents INTEGER NOT NULL,
          net_cents INTEGER NOT NULL,
          pool_cents INTEGER NOT NULL,
          allocated_cents INTEGER NOT NULL,
          unallocated_cents INTEGER NOT NULL,
          eligible_artists INTEGER NOT NULL,
          total_seconds INTEGER NOT NULL,
          note TEXT NOT NULL DEFAULT '',
          created_by TEXT REFERENCES users(id) ON DELETE SET NULL,
          created_at {F} NOT NULL)''',
        f'''CREATE TABLE IF NOT EXISTS artist_pool_allocations (
          id TEXT PRIMARY KEY,
          run_id TEXT NOT NULL REFERENCES artist_pool_runs(id) ON DELETE CASCADE,
          artist_user_id TEXT NOT NULL,
          display_seconds INTEGER NOT NULL,
          plays INTEGER NOT NULL,
          share_cents INTEGER NOT NULL,
          v3_signed INTEGER NOT NULL DEFAULT 0,
          note TEXT NOT NULL DEFAULT '',
          created_at {F} NOT NULL)''',
        'CREATE INDEX IF NOT EXISTS artist_pool_runs_by_created ON artist_pool_runs(created_at)',
        'CREATE INDEX IF NOT EXISTS artist_pool_allocations_by_run ON artist_pool_allocations(run_id, share_cents)',
        'CREATE INDEX IF NOT EXISTS artist_pool_allocations_by_artist ON artist_pool_allocations(artist_user_id)'])



def m027_trial_preorders(conn) -> None:
    """Hardware preorder intent on a concept-prototype trial registration; no order, deposit or reservation."""
    add_column(conn, 'store_trials', 'preorder', 'INTEGER NOT NULL DEFAULT 0')
    add_column(conn, 'store_trials', 'quantity', 'INTEGER NOT NULL DEFAULT 0')
    add_column(conn, 'store_trials', 'target_price_cents', 'INTEGER')
    add_column(conn, 'store_trials', 'target_currency', "TEXT NOT NULL DEFAULT 'CNY'")
    add_column(conn, 'store_trials', 'install_mode', "TEXT NOT NULL DEFAULT ''")
    add_column(conn, 'store_trials', 'wall_size', "TEXT NOT NULL DEFAULT ''")
    add_column(conn, 'store_trials', 'delivery_window', "TEXT NOT NULL DEFAULT ''")



def m028_na_membership_price_test(conn) -> None:
    """North America membership pricing-test waitlist, not an order or a subscription."""
    conn.script([f'''CREATE TABLE IF NOT EXISTS membership_price_tests (
          id TEXT PRIMARY KEY,
          name TEXT NOT NULL,
          email TEXT NOT NULL UNIQUE,
          city TEXT NOT NULL DEFAULT '',
          country TEXT NOT NULL DEFAULT 'US',
          plan TEXT NOT NULL CHECK(plan IN ('month','year')),
          note TEXT NOT NULL DEFAULT '',
          monthly_price_cents INTEGER NOT NULL,
          annual_price_cents INTEGER NOT NULL,
          currency TEXT NOT NULL DEFAULT 'USD',
          price_version TEXT NOT NULL DEFAULT 'na-2026-12',
          ref_code TEXT NOT NULL DEFAULT '',
          source TEXT NOT NULL DEFAULT 'north_america',
          consent_at {F} NOT NULL,
          created_at {F} NOT NULL)''',
        'CREATE INDEX IF NOT EXISTS na_price_tests_by_created ON membership_price_tests(created_at)',
        'CREATE INDEX IF NOT EXISTS na_price_tests_by_plan ON membership_price_tests(plan)'])



def m029_preorder_review(conn) -> None:
    """Administrator qualification of hardware preorder intents; only qualified units count toward the G4 target."""
    add_column(conn, 'store_trials', 'preorder_status', "TEXT NOT NULL DEFAULT 'new'")
    add_column(conn, 'store_trials', 'preorder_checked_at', 'DOUBLE PRECISION')
    add_column(conn, 'store_trials', 'preorder_checked_by', 'TEXT')
    add_column(conn, 'store_trials', 'preorder_check_note', "TEXT NOT NULL DEFAULT ''")
    conn.execute('CREATE INDEX IF NOT EXISTS store_trials_preorder_status ON store_trials(preorder, preorder_status)')



def m030_space_lifecycle(conn) -> None:
    """Pause/resume/end timestamps and reason text for managed spaces."""
    add_column(conn, 'spaces', 'paused_at', 'DOUBLE PRECISION')
    add_column(conn, 'spaces', 'ended_at', 'DOUBLE PRECISION')
    add_column(conn, 'spaces', 'status_note', "TEXT NOT NULL DEFAULT ''")



def m031_ai_usage_cost(conn) -> None:
    """Unit-cost estimate captured when an AI usage row was reserved; NULL means no cost rate was configured."""
    add_column(conn, 'ai_usage', 'cost_cents', 'INTEGER')



def m032_space_records(conn) -> None:
    """Service, monthly content and commercial-authorisation records for each managed space."""
    conn.script([f'''CREATE TABLE IF NOT EXISTS space_service_records (
          id TEXT PRIMARY KEY,
          space_id TEXT NOT NULL REFERENCES spaces(id) ON DELETE CASCADE,
          kind TEXT NOT NULL DEFAULT 'monthly' CHECK(kind IN ('deployment','monthly','authorization','exit','other')),
          period TEXT NOT NULL DEFAULT '',
          content_summary TEXT NOT NULL DEFAULT '',
          authorization_summary TEXT NOT NULL DEFAULT '',
          notes TEXT NOT NULL DEFAULT '',
          created_by TEXT REFERENCES users(id) ON DELETE SET NULL,
          created_at {F} NOT NULL)''',
        'CREATE INDEX IF NOT EXISTS space_records_by_space ON space_service_records(space_id, created_at)'])



def m033_ai_packs(conn) -> None:
    """Pre-announced overage packs for active Studio periods; extras expire with the subscription."""
    add_column(conn, 'ai_subscriptions', 'extra_images', 'INTEGER NOT NULL DEFAULT 0')
    add_column(conn, 'ai_subscriptions', 'extra_video_seconds', 'INTEGER NOT NULL DEFAULT 0')
    conn.script([f'''CREATE TABLE IF NOT EXISTS ai_packs (
          id TEXT PRIMARY KEY,
          name_zh TEXT NOT NULL,
          name_en TEXT NOT NULL,
          kind TEXT NOT NULL CHECK(kind IN ('image','video')),
          units INTEGER NOT NULL CHECK(units > 0),
          price_cents INTEGER NOT NULL CHECK(price_cents > 0),
          currency TEXT NOT NULL DEFAULT 'CNY',
          active INTEGER NOT NULL DEFAULT 1,
          sort INTEGER NOT NULL DEFAULT 0,
          created_at {F} NOT NULL,
          updated_at {F} NOT NULL)''',
        'CREATE INDEX IF NOT EXISTS ai_packs_active ON ai_packs(active, sort)'])


def m034_agreement_draft(conn) -> None:
    """A separate unpublished agreement draft, seeded with the Miowl v3 text for legal review."""
    from .agreement_v3_draft import BODY_EN, BODY_ZH, TITLE_EN, TITLE_ZH
    conn.script([f'''CREATE TABLE IF NOT EXISTS agreement_drafts (
          id TEXT PRIMARY KEY CHECK(id='current'),
          title_zh TEXT NOT NULL,
          title_en TEXT NOT NULL,
          body_zh TEXT NOT NULL,
          body_en TEXT NOT NULL,
          updated_by TEXT REFERENCES users(id) ON DELETE SET NULL,
          updated_at {F} NOT NULL)'''])
    if not conn.execute('SELECT 1 FROM agreement_versions WHERE version>=3').fetchone():
        conn.execute("""INSERT INTO agreement_drafts(id,title_zh,title_en,body_zh,body_en,updated_by,updated_at)
                        VALUES('current',?,?,?,?,NULL,?) ON CONFLICT(id) DO NOTHING""",
                     (TITLE_ZH, TITLE_EN, BODY_ZH, BODY_EN, time.time()))



def m035_trial_market(conn) -> None:
    """Mark hardware price/preorder intents by market; existing rows are China by default."""
    add_column(conn, 'store_trials', 'market', "TEXT NOT NULL DEFAULT 'cn'")
    add_column(conn, 'store_trials', 'country', "TEXT NOT NULL DEFAULT ''")
    conn.execute('CREATE INDEX IF NOT EXISTS store_trials_market ON store_trials(market, preorder)')


MIGRATIONS = [
    (1, 'baseline', m001_baseline),
    (2, 'accounts_and_tenancy', m002_accounts_and_tenancy),
    (3, 'portals_and_catalog', m003_portals_and_catalog),
    (4, 'admin_modules', m004_admin_modules),
    (5, 'homepage_showcase', m005_homepage_showcase),
    (6, 'artist_insights', m006_artist_insights),
    (7, 'store', m007_store),
    (8, 'website_editor', m008_website_editor),
    (9, 'artists_page', m009_artists_page),
    (10, 'membership', m010_membership),
    (11, 'frame_settings', m011_frame_settings),
    (12, 'collections', m012_collections),
    (13, 'artist_agreement', m013_artist_agreement),
    (14, 'growth', m014_growth),
    (15, 'member_and_legal_pages', m015_member_and_legal_pages),
    (16, 'collecting_and_fit', m016_collecting_and_fit),
    (17, 'categories_and_ai', m017_categories_and_ai),
    (18, 'concept_store', m018_concept_store),
    (19, 'miowl_brand', m019_miowl_brand),
    (20, 'pilot_invites', m020_pilot_invites),
    (21, 'billing_ledger', m021_billing_ledger),
    (22, 'stripe_checkout', m022_stripe_checkout),
    (23, 'space_inquiries', m023_space_inquiries),
    (24, 'space_subscriptions', m024_space_subscriptions),
    (25, 'ai_studio', m025_ai_studio),
    (26, 'artist_pool', m026_artist_pool),
    (27, 'trial_preorders', m027_trial_preorders),
    (28, 'na_price_test', m028_na_membership_price_test),
    (29, 'preorder_review', m029_preorder_review),
    (30, 'space_lifecycle', m030_space_lifecycle),
    (31, 'ai_usage_cost', m031_ai_usage_cost),
    (32, 'space_records', m032_space_records),
    (33, 'ai_packs', m033_ai_packs),
    (34, 'agreement_draft', m034_agreement_draft),
    (35, 'trial_market', m035_trial_market),
]


DEMO_WORKS = [
    ('art_01', '山形之外', 'Beyond the mountains', 'avant_garde', '#df624b'),
    ('art_02', '一叶入林', 'Into the forest', 'illustration', '#658777'),
    ('art_03', '海岸的午后', 'Coastal afternoon', 'photography', '#638fa0'),
    ('art_04', '青绿之间', 'A thousand shades of green', 'guofeng', '#3a7068'),
    ('art_05', '我的小宇宙', 'My little universe', 'kids_doodle', '#e2ae50'),
    ('art_06', '器物之美', 'The quiet of objects', 'antiques', '#8d7698'),
    ('art_07', '光的秩序 · 静帧', 'Studies in light · still', 'motion', '#7d78c4'),
]


def seed(conn):
    """Idempotent shared catalog and sandbox configuration."""
    for wid, zh, en, category, color in DEMO_WORKS:
        conn.execute('INSERT INTO artworks(id,title_zh,title_en,category,image_url,color,featured) VALUES(?,?,?,?,?,?,1) ON CONFLICT DO NOTHING',
                     (wid, zh, en, category, f'/media/{wid}.svg', color))
    if not conn.execute("SELECT 1 FROM commerce_config WHERE key='webhook_secret'").fetchone():
        conn.execute("INSERT INTO commerce_config(key,value) VALUES('webhook_secret',?)", (secrets.token_hex(32),))
    from .commerce import DEMO_ASSETS
    for artwork_id, original, policy, rate, zh, en in DEMO_ASSETS:
        conn.execute('''INSERT INTO artworks
                        (id,title_zh,title_en,category,image_url,color,creator,rights,orientation,source,width,height,media_type,duration_seconds)
                        SELECT ?,?,?,category,image_url,color,creator,'sandbox_commerce',orientation,'demo',width,height,media_type,duration_seconds
                        FROM artworks WHERE id=? ON CONFLICT DO NOTHING''', (artwork_id, zh, en, original))
        conn.execute('INSERT INTO commerce_assets(artwork_id,policy,rate,creator) VALUES(?,?,?,?) ON CONFLICT DO NOTHING', (artwork_id, policy, rate, 'studio'))


def applied(conn) -> dict:
    conn.execute(f'CREATE TABLE IF NOT EXISTS schema_migrations (version INTEGER PRIMARY KEY, name TEXT NOT NULL, applied_at {F} NOT NULL)')
    return {r['version']: r['name'] for r in conn.execute('SELECT version,name FROM schema_migrations')}


def migrate(conn) -> list:
    conn.begin_immediate()
    done = applied(conn)
    ran = []
    for version, name, step in MIGRATIONS:
        if version in done:
            continue
        step(conn)
        conn.execute('INSERT INTO schema_migrations(version,name,applied_at) VALUES(?,?,?)', (version, name, time.time()))
        ran.append(version)
    seed(conn)
    return ran


def current_version() -> int:
    return MIGRATIONS[-1][0]


def pending(conn) -> list:
    done = applied(conn)
    return [v for v, _, _ in MIGRATIONS if v not in done]


if __name__ == '__main__':
    import importlib
    importlib.import_module('.main', __package__)  # resolves DB_PATH and registers modules
    with db.connect() as conn:
        if '--status' in sys.argv:
            done = applied(conn)
            for version, name, _ in MIGRATIONS:
                print(f"{version:03d} {name:28s} {'applied' if version in done else 'PENDING'}")
        else:
            print('applied:', migrate(conn) or 'nothing pending')
