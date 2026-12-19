"""Test accounts, one for each kind of user, with a small gallery of data to try the product with.

    cd apps/api
    .venv/bin/python -m app.demo             create them (does nothing when they already exist)
    .venv/bin/python -m app.demo --reset     start them over from scratch
    .venv/bin/python -m app.demo --remove    take them, and everything that belongs to them, away
    .venv/bin/python -m app.demo --status

  member@artframe.test   a member: a home with three frames (one on its own, two as a screen wall), membership running,
                         a collection subscription, own uploads, a playlist, orders
  artist@artframe.test   an artist: signed agreement, published / in review / draft works with rights, usage, statements
  duo@artframe.test      both at once: a home with one frame (membership about to end, renewal requested) and an artist
                         profile with published works
  admin@artframe.test    an administrator: the whole console; no home and no artist profile

They share one password: PASSWORD_DEFAULT below, or ARTFRAME_TEST_PASSWORD when set.

Everything here belongs to the reserved domain artframe.test and to fixed ids (FRAMES, art_test_*, col_test_*, ...),
so it can be removed exactly. The artworks are drawn in code (sample_art.py): no third-party rights are involved.

Never for a production installation: this command refuses to run there, and auth.login refuses these accounts there
even if a copied database contains them.

The four frames are ordinary hardware frames to the server. Their credentials are written to <frames-dir>/<serial>/
(default: the repository's .runtime), which is where a simulated frame looks for them, so
`python apps/device-agent/agent.py --sn AF-TEST-01 --port 8090` (or scripts/dev.py, which starts all four) shows them.
"""
from __future__ import annotations

import argparse
import asyncio
import hashlib
import io
import json
import os
import random
import secrets
import shutil
import time
from datetime import datetime, timedelta
from pathlib import Path
from typing import Optional

from . import main as core  # first: it loads every module of the application
from . import artist_insights, artists, auth, config, curation, db, membership, sample_art, store
from .media import normalize_image

DAY = 86400
PASSWORD_DEFAULT = 'artframe-test-2026'

# key -> (email, name)
ACCOUNTS = {
    'member': ('member@' + auth.TEST_DOMAIN, '林晓'),
    'artist': ('artist@' + auth.TEST_DOMAIN, '苏墨'),
    'duo': ('duo@' + auth.TEST_DOMAIN, '周野'),
    'admin': ('admin@' + auth.TEST_DOMAIN, '运营管理员'),
}
ENTITIES = {'member': ['member'], 'artist': ['artist'], 'duo': ['member', 'artist'], 'admin': ['admin']}
ARTISTS = {  # key -> (artist name, bio, website)
    'artist': ('苏墨 Su Mo', '画山、画水，也画它们之间的空白。作品以水墨的层次和留白为主。', 'https://example.com/sumo'),
    'duo': ('周野 Zhou Ye', '平面设计师。用最少的形状和颜色做拼贴、几何与色彩练习。', ''),
}
HOMES = {'member': '林晓的家', 'duo': '周野的工作室'}
# serial, account, name, room, orientation, activated (days ago)
FRAMES = (
    ('AF-TEST-01', 'member', '客厅', '客厅', 'landscape', 100),
    ('AF-TEST-02', 'member', '书房 · 左', '书房', 'landscape', 30),
    ('AF-TEST-03', 'member', '书房 · 右', '书房', 'landscape', 30),
    ('AF-TEST-04', 'duo', '工作室', '工作室', 'landscape', 345),
)
SERIALS = tuple(f[0] for f in FRAMES)
ASPECTS = {'AF-TEST-04': '4:3'}  # the studio frame is a 4:3 one; the others are 16:9
COUNTRIES = {'member': ('CN', 'zh'), 'artist': ('CN', 'zh'), 'duo': ('US', 'en'), 'admin': ('CN', 'zh')}
# Works offered as limited editions: key -> (size, price in fen)
EDITIONS = {'ridges': (30, 180000), 'moon': (50, 120000), 'geometry': (20, 98000)}
# Works whose artist allows frames to crop them to fill the screen: key -> focal point (percent from the left, from the top)
# How AI was used (most works: not at all), and the works whose artist lets frames move slowly across them.
AI_USE = {'blue': ('assisted', '由画家本人的小稿经 AI 放大'), 'geometry': ('assisted', 'AI 辅助扩展画幅')}
LIVING = ('ridges', 'moon', 'horizon')
CROPPABLE = {'horizon': (50, 55), 'blue': (50, 50), 'colour_field': (50, 50), 'concentric': (50, 50), 'ridges': (62, 38)}
LEAVING = ('fine_lines', 21)  # a work in its withdrawal notice period: leaves in this many days
FRAME_MODEL = 'ArtFrame 15.6″'
WALL_ID, WALL_FRAMES = 'sg_test_study', ('AF-TEST-02', 'AF-TEST-03')

# key (a piece of sample_art), owner, status, 中文名, English title, category, description, © year, showcase, derivatives
WORKS = (
    ('ridges', 'artist', 'approved', '远山', 'Distant ridges', 'guofeng', '层层山脊退入雾中，一枚落日。', 2025, True, False),
    ('moon', 'artist', 'approved', '水中月', 'Moon on water', 'illustration', '月亮和它碎在水面上的倒影。', 2025, True, False),
    ('branch', 'artist', 'approved', '一枝', 'A single branch', 'guofeng', '一根枝条，几片叶子，三颗红果。', 2026, True, True),
    ('fine_lines', 'artist', 'approved', '呼吸', 'Breathing lines', 'avant_garde', '铅笔细线覆在极淡的色层上，适合安静的房间。', 2026, False, False),
    ('horizon', 'artist', 'approved', '海平线', 'Horizon, grey', 'photography', '只有海和天。', 2024, True, False),
    ('blue', 'artist', 'approved', '一种蓝', 'One blue', 'avant_garde', '一块蓝，铺在纸上。', 2026, False, False),
    ('snow', 'artist', 'pending', '雪后', 'After snow', 'guofeng', '《远山》的冬天版本。', 2026, True, False),
    ('study', 'artist', 'draft', '线稿 · 晨', 'Study, morning', 'avant_garde', '竖幅细线练习，还在调整。', 2026, False, False),
    ('geometry', 'duo', 'approved', '积木', 'Building blocks', 'illustration', '圆、四分之一圆和方块，排在格子里。', 2026, True, True),
    ('concentric', 'duo', 'approved', '同心', 'Concentric', 'avant_garde', '方格里的同心圆：一组色彩练习。', 2026, True, False),
    ('cutouts', 'duo', 'approved', '剪纸花园', 'Cut-paper garden', 'illustration', '从上往下看的花园，用剪纸的方式。', 2025, True, True),
    ('colour_field', 'duo', 'approved', '余温', 'Afterglow', 'avant_garde', '暗底上三块缓慢呼吸的颜色。', 2025, False, False),
    ('dunes', 'duo', 'pending', '沙丘', 'Dunes at dusk', 'illustration', '最后一道光落在沙丘上。', 2026, True, False),
    ('terrazzo', 'member', 'personal', '水磨石', 'Terrazzo', 'illustration', '', None, False, False),
    ('windows', 'member', 'personal', '万家灯火', 'City windows', 'illustration', '', None, False, False),
)
WORK_IDS = tuple('art_test_' + work[0] for work in WORKS)

# id, 中文名, English title, 中文简介, English summary, cadence, published, works
COLLECTIONS = (
    ('col_test_mountains', '山水之间', 'Between mountains and water', '水墨的层次与留白：山、月、海和一根枝条。每月更新。',
     'Layers of ink and empty space: ridges, a moon, the sea and a single branch. Updated monthly.', 'monthly', True,
     ('ridges', 'moon', 'horizon', 'branch', 'blue')),
    ('col_test_shapes', '形与色', 'Shape and colour', '几何、剪纸和色块，给房间一点明亮的节奏。按季更新。',
     'Geometry, cut paper and fields of colour: a bright rhythm for a room. Updated every season.', 'seasonal', True,
     ('geometry', 'concentric', 'cutouts', 'colour_field', 'fine_lines')),
    ('col_test_starter', '入门精选', 'Starter picks', '平台自带的示例作品，不需要会员也能订阅。', 'The built-in sample works. No membership needed.',
     'occasional', True, ()),
    ('col_test_winter', '冬日', 'Winter', '为冬天准备的专题，还在挑选作品。', 'A collection for winter, still being put together.', 'seasonal', False,
     ('horizon', 'fine_lines', 'blue')),
)
# id, code, name, kind, platform, status, landing, link, budget, spend (fen), started (days ago), typical visits a day
CAMPAIGNS = (
    ('cmp_test_1', 'xhs-winter', '小红书 · 冬日客厅改造', 'post', 'xiaohongshu', 'live', '/frames', 'https://example.com/xhs/winter-living-room', 0, 0, 24, 46),
    ('cmp_test_2', 'douyin-unbox', '抖音 · 开箱短视频', 'post', 'douyin', 'live', '/frames', 'https://example.com/douyin/unboxing', 0, 0, 12, 71),
    ('cmp_test_3', 'wechat-artists', '公众号 · 艺术家招募', 'post', 'wechat', 'ended', '/artists', 'https://example.com/wechat/call-for-artists', 0, 0, 40, 18),
    ('cmp_test_4', 'search-brand', '搜索广告 · 品牌词', 'ad', 'search', 'live', '/', '', 300000, 126050, 18, 29),
    ('cmp_test_5', 'bili-studio', 'B 站 · 工作室探访', 'post', 'bilibili', 'planned', '/art', '', 0, 0, 0, 0),
)
ANNOUNCEMENT_ID, FEEDBACK_IDS = 'ann_test_welcome', ('fb_test_1', 'fb_test_2')
PLAYLIST_IDS, SCHEDULE_ID = ('pl_test_weekend', 'pl_test_studio'), 'sch_test_weekend'


def password() -> str:
    return os.getenv('ARTFRAME_TEST_PASSWORD') or PASSWORD_DEFAULT


def marks(values) -> str:
    return ','.join('?' * len(values))


def emails() -> list:
    return [email for email, _ in ACCOUNTS.values()]


def existing(conn) -> dict:
    """key -> user id of the test accounts that exist."""
    found = {r['email']: r['id'] for r in conn.execute(f'SELECT id, email FROM users WHERE email IN ({marks(emails())})', emails())}
    return {key: found[email] for key, (email, _) in ACCOUNTS.items() if email in found}


def refuse_production() -> None:
    if config.settings.production:
        raise RuntimeError('Test accounts are not for a production installation (ARTFRAME_ENV=production).')


# ---------------------------------------------------------------- removing

def forget_works(conn, ids: list) -> list:
    """Delete artworks and what points at them; returns their file names."""
    if not ids:
        return []
    files = [r['image_url'].rsplit('/', 1)[-1] for r in conn.execute(f'SELECT image_url FROM artworks WHERE id IN ({marks(ids)})', ids)
             if r['image_url'].startswith('/uploads/')]
    conn.execute(f'UPDATE devices SET current_artwork_id=NULL WHERE current_artwork_id IN ({marks(ids)})', ids)
    for table in ('playback_events', 'playlist_items', 'collection_items', 'artwork_favorites'):
        conn.execute(f'DELETE FROM {table} WHERE artwork_id IN ({marks(ids)})', ids)
    conn.execute(f'DELETE FROM artworks WHERE id IN ({marks(ids)})', ids)
    return files


def forget_frames(conn, ids: list) -> None:
    if not ids:
        return
    conn.execute(f'DELETE FROM playback_events WHERE device_id IN ({marks(ids)})', ids)
    conn.execute(f'DELETE FROM commerce_usage WHERE command_id IN (SELECT command_id FROM commerce_allowances WHERE device_id IN ({marks(ids)}))', ids)
    for table in ('commerce_allowances', 'commerce_seats', 'screen_group_slots', 'device_channels', 'commands'):
        conn.execute(f'DELETE FROM {table} WHERE device_id IN ({marks(ids)})', ids)
    conn.execute(f'DELETE FROM devices WHERE id IN ({marks(ids)})', ids)


def forget_home(conn, workspace_id: str) -> list:
    """Delete a home with its frames, walls, playlists, schedules, uploads and history; returns file names to delete."""
    one = (workspace_id,)
    files = [r['file_name'] for r in conn.execute('''SELECT t.file_name FROM wall_tiles t JOIN wall_deployments d ON d.id=t.deployment_id
                                                     WHERE d.workspace_id=?''', one)]
    files += ['studio/' + r['name'] for r in conn.execute("SELECT name FROM media_files WHERE workspace_id=? AND kind='studio'", one)]
    forget_frames(conn, [r['id'] for r in conn.execute('SELECT id FROM devices WHERE workspace_id=?', one)])
    # What frames that have since left this home did while they were in it.
    sent = '(SELECT id FROM commands WHERE workspace_id=?)'
    conn.execute(f'DELETE FROM playback_events WHERE workspace_id=? OR command_id IN {sent}', (workspace_id, workspace_id))
    conn.execute(f'DELETE FROM commerce_usage WHERE command_id IN {sent}', one)
    conn.execute(f'DELETE FROM commerce_allowances WHERE command_id IN {sent}', one)
    conn.execute('DELETE FROM acquisitions WHERE workspace_id=?', one)
    conn.execute('DELETE FROM wall_tiles WHERE deployment_id IN (SELECT id FROM wall_deployments WHERE workspace_id=?)', one)
    conn.execute('DELETE FROM commands WHERE workspace_id=?', one)
    for table in ('wall_deployments', 'screen_scenes', 'screen_groups', 'schedules', 'studio_projects', 'studio_jobs'):
        conn.execute(f'DELETE FROM {table} WHERE workspace_id=?', one)
    files += forget_works(conn, [r['id'] for r in conn.execute('SELECT id FROM artworks WHERE workspace_id=?', one)])
    conn.execute('DELETE FROM saved_playlists WHERE workspace_id=?', one)
    conn.execute('DELETE FROM audit_log WHERE workspace_id=?', one)
    conn.execute('DELETE FROM feedback WHERE workspace_id=?', one)
    conn.execute('DELETE FROM workspaces WHERE id=?', one)  # members, invitations, favourites, membership history go with it
    return files


def remove(frames_dir: Optional[Path] = None) -> dict:
    """Take the test accounts and everything that belongs to them away. Safe to call when there is nothing to remove."""
    refuse_production()
    with db.connect() as conn:
        conn.begin_immediate()
        users = list(existing(conn).values())
        homes, kept = [], []
        if users:
            for row in conn.execute(f'SELECT DISTINCT workspace_id FROM memberships WHERE user_id IN ({marks(users)})', users).fetchall():
                outsiders = conn.execute(f'SELECT COUNT(*) FROM memberships WHERE workspace_id=? AND user_id NOT IN ({marks(users)})',
                                         (row['workspace_id'], *users)).fetchone()[0]
                (kept if outsiders else homes).append(row['workspace_id'])  # a home shared with a real account stays
        files = []
        for workspace_id in homes:
            files += forget_home(conn, workspace_id)
        forget_frames(conn, list(SERIALS))
        works = list(WORK_IDS)
        if users:
            works += [r['id'] for r in conn.execute(f'SELECT id FROM artworks WHERE artist_user_id IN ({marks(users)})', users)]
        works = sorted(set(works))
        conn.execute(f'DELETE FROM acquisitions WHERE artwork_id IN ({marks(works)})', works)
        files += forget_works(conn, works)
        conn.execute(f'DELETE FROM collections WHERE id IN ({marks(COLLECTIONS)})', [c[0] for c in COLLECTIONS])
        campaign_ids = [c[0] for c in CAMPAIGNS]
        codes = [r['code'] for r in conn.execute(f'SELECT code FROM campaigns WHERE id IN ({marks(campaign_ids)})', campaign_ids)]
        if codes:
            conn.execute(f'DELETE FROM campaign_visits WHERE code IN ({marks(codes)})', codes)
        conn.execute(f'DELETE FROM campaigns WHERE id IN ({marks(campaign_ids)})', campaign_ids)
        conn.execute('DELETE FROM announcements WHERE id=?', (ANNOUNCEMENT_ID,))
        conn.execute(f'DELETE FROM feedback WHERE id IN ({marks(FEEDBACK_IDS)})', FEEDBACK_IDS)
        if users:
            conn.execute(f'DELETE FROM feedback WHERE user_id IN ({marks(users)})', users)
            conn.execute(f'DELETE FROM audit_log WHERE user_id IN ({marks(users)})', users)
            conn.execute(f'DELETE FROM users WHERE id IN ({marks(users)})', users)  # sessions, profiles, signatures, orders, statements go with them
    for name in files:
        (core.MEDIA_DIR / name).unlink(missing_ok=True)
        (core.MEDIA_DIR / 'previews' / ('lib-' + name)).unlink(missing_ok=True)
    for work_id in WORK_IDS:
        for preview in (core.MEDIA_DIR / 'previews').glob(work_id + '-*.jpg'):
            preview.unlink(missing_ok=True)
    if frames_dir:
        for serial in SERIALS:
            shutil.rmtree(Path(frames_dir) / serial, ignore_errors=True)
    return {'accounts': len(users), 'homes': len(homes), 'homes_kept': kept, 'files': len(files)}


# ---------------------------------------------------------------- creating

def paint(key: str, scale: float) -> tuple:
    """One sample artwork through the same pipeline as an upload: (jpeg bytes, width, height, colour)."""
    buffer = io.BytesIO()
    sample_art.render(key, scale).save(buffer, 'JPEG', quality=93)
    return normalize_image(buffer.getvalue())


def frame_credentials(frames_dir: Path, serial: str, token: str, api_url: str) -> None:
    """What a frame keeps after registering, so a simulated frame with this serial number connects as this frame."""
    folder = Path(frames_dir) / serial
    folder.mkdir(parents=True, exist_ok=True)
    for stale in ('manifest.json', 'prepared.json', 'plays.json', 'settings.json'):
        (folder / stale).unlink(missing_ok=True)
    target = folder / 'credentials.json'
    target.write_text(json.dumps({'device_id': serial, 'device_token': token, 'api_url': api_url}))
    os.chmod(target, 0o600)


def local_midnight(now: float, days_ago: int) -> float:
    return (datetime.fromtimestamp(now).replace(hour=0, minute=0, second=0, microsecond=0) - timedelta(days=days_ago)).timestamp()


def display_history(rng, now: float, device_id: str, workspace_id: str, command_id: str, programme, days: int) -> list:
    """Display spans a frame would have reported over the past `days`: some hours every day, more at weekends, none at
    night. `programme(days_ago)` gives the works on the frame that day. A work stays up for 15 minutes, reported as
    three five-minute parts (the later ones marked `continues`), as frames do."""
    rows, serial = [], 0
    for days_ago in range(days, -1, -1):
        works = programme(days_ago)
        if not works or rng.random() < 0.05:  # away for the day, or switched off
            continue
        start = local_midnight(now, days_ago)
        weekend = datetime.fromtimestamp(start).weekday() >= 5
        hours = rng.uniform(6.5, 10.5) if weekend else rng.uniform(3.5, 7.5)
        clock = start + rng.uniform(7.5, 10.5) * 3600
        end = min(clock + hours * 3600, start + 22.75 * 3600, now - 900)
        position = rng.randrange(len(works))
        while clock + 900 <= end:
            artwork_id = works[position % len(works)]
            position += 1
            for part in range(3):
                clock += 300
                serial += 1
                rows.append((f'test-{device_id}-{serial}', device_id, command_id, artwork_id, 300, clock + 2, 0, int(part > 0), clock, workspace_id))
    return rows


def create(scale: float = 1.0, frames_dir: Optional[Path] = None, api_url: str = 'http://127.0.0.1:8000', now: Optional[float] = None) -> dict:
    """Create the four accounts and their data. Raises if any of them exists (see seed)."""
    refuse_production()
    now = time.time() if now is None else now
    rng = random.Random('artframe-test-accounts')
    art = {key: 'art_test_' + key for key in sample_art.PIECES}
    images = {work[0]: paint(work[0], scale) for work in WORKS}
    written, tokens = [], {serial: secrets.token_urlsafe(32) for serial in SERIALS}
    core.MEDIA_DIR.mkdir(parents=True, exist_ok=True)
    try:
        with db.connect() as conn:
            conn.begin_immediate()
            if existing(conn):
                raise RuntimeError('Test accounts already exist.')
            # ---- accounts
            users = {}
            for key, (email, name) in ACCOUNTS.items():
                users[key] = auth.create_user(conn, email, name, password(), *COUNTRIES[key])
            joined = {'member': 110, 'artist': 120, 'duo': 350, 'admin': 130}
            for key, days in joined.items():
                conn.execute('UPDATE users SET created_at=?, password_changed_at=? WHERE id=?', (now - days * DAY, now - days * DAY, users[key]))
            for role in auth.STAFF_ROLES:
                conn.execute('INSERT INTO staff_roles(user_id,role,granted_at) VALUES(?,?,?)', (users['admin'], role, now - 130 * DAY))
            version, published = conn.execute('SELECT version, published_at FROM agreement_versions ORDER BY version DESC LIMIT 1').fetchone()
            for key, (display, bio, website) in ARTISTS.items():
                artists.insert_profile(conn, users[key], display, bio, website)
                signed = now - (118 if key == 'artist' else 108) * DAY
                conn.execute('UPDATE artist_profiles SET created_at=?, updated_at=? WHERE user_id=?', (signed, signed, users[key]))
                # Nobody signs a version before it exists: on a new installation the agreement is as old as the database.
                conn.execute('''INSERT INTO artist_signatures(id,user_id,version,legal_name,party_type,signed_at,ip,user_agent)
                                VALUES(?,?,?,?,'individual',?,'','')''',
                             ('sig_' + secrets.token_hex(10), users[key], version, ACCOUNTS[key][1], max(signed, min(now, published + 60))))
            conn.execute("UPDATE artist_profiles SET payout_name='苏墨', payout_method='alipay', payout_account='sumo@artframe.test' WHERE user_id=?",
                         (users['artist'],))
            # ---- homes
            homes = {}
            for key, name in HOMES.items():
                homes[key] = auth.create_workspace(conn, name, users[key])
                conn.execute('UPDATE workspaces SET created_at=? WHERE id=?', (now - joined[key] * DAY, homes[key]))
                conn.execute('UPDATE memberships SET created_at=? WHERE workspace_id=?', (now - joined[key] * DAY, homes[key]))
            # ---- works
            for key, owner, status, zh, en, category, description, year, showcase, derivatives in WORKS:
                data, width, height, color = images[key]
                name = secrets.token_hex(16) + '.jpg'
                (core.MEDIA_DIR / name).write_bytes(data)
                written.append(name)
                personal = status == 'personal'
                uploaded = now - (60 if personal else 112 if owner == 'artist' else 106) * DAY
                if status in ('pending', 'draft'):
                    uploaded = now - (3 if status == 'pending' else 1) * DAY
                conn.execute('''INSERT INTO artworks(id,title_zh,title_en,category,image_url,color,creator,rights,orientation,source,width,height,
                                                     created_at,checksum,media_type,duration_seconds,description,workspace_id,artist_user_id,catalog_status)
                                VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,'image',0,?,?,?,?)''',
                             (art[key], zh, en, category, '/uploads/' + name, color, ACCOUNTS[owner][1] if personal else ARTISTS[owner][0],
                              'personal' if personal else 'artist_submission', 'landscape' if width >= height else 'portrait',
                              'upload' if personal else 'artist', width, height, uploaded, hashlib.sha256(data).hexdigest(), description,
                              homes[owner] if personal else None, None if personal else users[owner], '' if personal else status))
                if personal:
                    continue
                conn.execute('UPDATE artworks SET copyright_owner=?, copyright_year=?, copyright_reg=?, allow_showcase=?, allow_derivatives=? WHERE id=?',
                             (ACCOUNTS[owner][1], year, f'样例-国作登字-{year}-F-{WORK_IDS.index(art[key]) + 1:08d}' if status == 'approved' else '',
                              int(showcase), int(derivatives), art[key]))
                if status != 'draft':
                    conn.execute('UPDATE artworks SET submitted_at=? WHERE id=?', (uploaded + 3600, art[key]))
                if status == 'approved':
                    conn.execute('UPDATE artworks SET reviewed_by=?, reviewed_at=?, featured=?, version=3 WHERE id=?',
                                 (users['admin'], uploaded + DAY, int(showcase), art[key]))
                # An artist's work is shown whole unless the artist allows cropping (then around its focal point).
                focus = CROPPABLE.get(key)
                conn.execute('UPDATE artworks SET allow_crop=?, focus_x=?, focus_y=? WHERE id=?', (int(bool(focus)), *(focus or (50, 50)), art[key]))
                conn.execute('UPDATE artworks SET ai_use=?, ai_note=?, allow_motion=? WHERE id=?', (*AI_USE.get(key, ('none', '')), int(key in LIVING), art[key]))
                if key in EDITIONS and status == 'approved':
                    conn.execute('UPDATE artworks SET edition_size=?, edition_price_cents=? WHERE id=?', (*EDITIONS[key], art[key]))
            conn.execute('UPDATE artworks SET withdraw_requested_at=?, withdraw_at=? WHERE id=?',
                         (now - (config.settings.withdrawal_notice_days - LEAVING[1]) * DAY, now + LEAVING[1] * DAY, art[LEAVING[0]]))
            # ---- frames: registered, activated in their home (which starts the membership a frame includes)
            capabilities, days = json.dumps(list(core.DEVICE_CAPABILITIES)), config.settings.membership_days or 365
            for serial, owner, name, room, orientation, activated in FRAMES:
                at = now - activated * DAY
                conn.execute('''INSERT INTO devices(id,name,model,token_hash,is_bound,workspace_id,orientation,group_name,firmware,created_at,
                                                    activated_at,capabilities,last_seen) VALUES(?,?,?,?,1,?,?,?,?,?,?,?,?)''',
                             (serial, name, FRAME_MODEL, core.digest(tokens[serial]), homes[owner], orientation, room, '0.6.0', at - 3 * DAY, at,
                              capabilities, now - 1800))
                conn.execute('UPDATE devices SET aspect=? WHERE id=?', (ASPECTS.get(serial, '16:9'), serial))
                membership.extend(conn, homes[owner], 'activation', days, reference=serial, actor=users[owner], now=at)
            # The dual account's included year is nearly over (see the pending renewal below).
            conn.execute('UPDATE workspaces SET member_until=? WHERE id=?', (now + 20 * DAY, homes['duo']))
            conn.execute("UPDATE member_events SET until_after=? WHERE workspace_id=? AND kind='activation'", (now + 20 * DAY, homes['duo']))
            conn.execute('UPDATE devices SET settings=?, settings_version=1 WHERE id=?', (json.dumps(
                {'brightness': 80, 'sleep': {'enabled': True, 'start': '23:00', 'end': '07:00'}, 'caption': True, 'shuffle': False,
                 'transition': 'fade', 'interval_seconds': None, 'fit': 'auto', 'motion': 'gentle'}), 'AF-TEST-01'))
            conn.execute('''INSERT INTO screen_groups(id,name,rows,columns,cell_width,cell_height,gap_x,gap_y,created_at,updated_at,workspace_id)
                            VALUES(?,?,1,2,1920,1080,24,0,?,?,?)''', (WALL_ID, '书房画墙', now - 29 * DAY, now - 29 * DAY, homes['member']))
            conn.executemany('INSERT INTO screen_group_slots(group_id,position,device_id) VALUES(?,?,?)',
                             [(WALL_ID, position, serial) for position, serial in enumerate(WALL_FRAMES)])
            # ---- collections, subscriptions
            samples = [r['id'] for r in conn.execute(f"SELECT a.id FROM artworks a WHERE {curation.PUBLISHED} AND a.source='demo' ORDER BY a.id LIMIT 6")]
            for sort, (collection_id, zh, en, summary_zh, summary_en, cadence, published, keys) in enumerate(COLLECTIONS):
                ids = [art[key] for key in keys] or samples
                made = now - (98 - sort * 9) * DAY
                conn.execute('''INSERT INTO collections(id,title_zh,title_en,summary_zh,summary_en,cadence,published,sort,version,created_by,
                                                        created_at,updated_at,published_at) VALUES(?,?,?,?,?,?,?,?,2,?,?,?,?)''',
                             (collection_id, zh, en, summary_zh, summary_en, cadence, int(published and bool(ids)), sort, users['admin'], made,
                              now - (6 + sort) * DAY, made + DAY if published and ids else None))
                conn.executemany('INSERT INTO collection_items(collection_id,position,artwork_id) VALUES(?,?,?)',
                                 [(collection_id, position, artwork_id) for position, artwork_id in enumerate(ids)])
            for owner, collection_id, ago in (('member', 'col_test_mountains', 58), ('member', 'col_test_shapes', 96), ('duo', 'col_test_starter', 40)):
                conn.execute('INSERT INTO content_subscriptions(workspace_id,collection_id,created_by,created_at) VALUES(?,?,?,?)',
                             (homes[owner], collection_id, users[owner], now - ago * DAY))
            # The living-room frame follows a collection: it gets the collection's works as soon as it is online.
            conn.execute("INSERT INTO device_channels(device_id,workspace_id,collection_id,interval_seconds,matte_style) VALUES('AF-TEST-01',?,'col_test_mountains',600,'gallery_white')",
                         (homes['member'],))
            # ---- playlists, a (paused) schedule, favourites
            playlists = (('pl_test_weekend', 'member', '周末', 300, ('colour_field', 'cutouts', 'geometry', 'windows', 'terrazzo')),
                         ('pl_test_studio', 'duo', '工作室日常', 900, ('geometry', 'concentric', 'cutouts', 'colour_field', 'ridges', 'moon')))
            for playlist_id, owner, name, interval, keys in playlists:
                conn.execute('INSERT INTO saved_playlists(id,name,interval_seconds,matte_style,created_at,updated_at,workspace_id) VALUES(?,?,?,?,?,?,?)',
                             (playlist_id, name, interval, 'gallery_white', now - 25 * DAY, now - 25 * DAY, homes[owner]))
                conn.executemany('INSERT INTO playlist_items(playlist_id,position,artwork_id) VALUES(?,?,?)',
                                 [(playlist_id, position, art[key]) for position, key in enumerate(keys)])
            conn.execute('''INSERT INTO schedules(id,name,playlist_id,device_ids,timezone,kind,time_of_day,weekdays,enabled,created_at,updated_at,workspace_id)
                            VALUES(?,?,?,?,'Asia/Shanghai','weekly','09:00','[5, 6]',0,?,?,?)''',
                         (SCHEDULE_ID, '周末早晨', 'pl_test_weekend', json.dumps(list(WALL_FRAMES)), now - 20 * DAY, now - 20 * DAY, homes['member']))
            for owner, key in (('member', 'ridges'), ('member', 'cutouts'), ('member', 'moon'), ('duo', 'moon'), ('duo', 'horizon')):
                conn.execute('INSERT INTO artwork_favorites(workspace_id,artwork_id,created_at) VALUES(?,?,?)', (homes[owner], art[key], now - 9 * DAY))
            # ---- what the frames have shown: usage and earnings for the two artists
            mountains, shapes = COLLECTIONS[0][7], COLLECTIONS[1][7]
            programmes = {  # serial -> works on the frame, by days ago
                'AF-TEST-01': lambda ago: [art[k] for k in (shapes if ago > 58 else mountains)],
                'AF-TEST-02': lambda ago: [art[k] for k in ('geometry', 'cutouts', 'fine_lines')],
                'AF-TEST-03': lambda ago: [art[k] for k in ('concentric', 'colour_field', 'fine_lines')],
                'AF-TEST-04': lambda ago: [art[k] for k in playlists[1][4]],
            }
            plays = []
            for serial, owner, _name, _room, _orientation, activated in FRAMES:
                command_id, since = 'cmd_test_' + serial, min(activated, 100)
                shown = conn.execute(f'SELECT * FROM artworks WHERE id IN ({marks(WORK_IDS)})', WORK_IDS).fetchall()
                payload = {'action': 'DISPLAY_PLAYLIST', 'interval_seconds': 900, 'matte_style': 'gallery_white',
                           'artworks': [{k: w[k] for k in w.keys() if k not in ('workspace_id', 'catalog_status', *core.STAFF_FIELDS)}
                                        for w in shown if w['catalog_status'] == 'approved']}
                conn.execute('''INSERT INTO commands(id,device_id,payload,status,attempts,created_at,last_sent,acknowledged_at,expires_at,workspace_id)
                                VALUES(?,?,?,'superseded',1,?,?,?,?,?)''',
                             (command_id, serial, json.dumps(payload), now - since * DAY, now - since * DAY, now - since * DAY + 4,
                              now - (since - 1) * DAY, homes[owner]))
                plays += display_history(rng, now, serial, homes[owner], command_id, programmes[serial], since)
                conn.execute('UPDATE devices SET current_artwork_id=? WHERE id=?', (programmes[serial](0)[0], serial))
            conn.executemany('''INSERT INTO playback_events(event_id,device_id,command_id,artwork_id,duration_seconds,received_at,billable,continues,played_at,workspace_id)
                                VALUES(?,?,?,?,?,?,?,?,?,?)''', plays)
            # ---- collecting: the member owns the first of an edition, and has asked for another (waiting for payment)
            share = config.settings.edition_share
            for number, key, status, ago, edition_no in (('E-TEST-0001', 'ridges', 'confirmed', 40, 1), ('E-TEST-0002', 'geometry', 'pending', 1, None)):
                work = conn.execute('SELECT * FROM artworks WHERE id=?', (art[key],)).fetchone()
                at = now - ago * DAY
                conn.execute('''INSERT INTO acquisitions(id,number,artwork_id,workspace_id,user_id,artist_user_id,title_zh,title_en,creator,price_cents,
                                                         artist_share_cents,edition_no,edition_size,status,note,payment_reference,created_at,decided_at,decided_by)
                                VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)''',
                             ('acq_test_' + key, number, work['id'], homes['member'], users['member'], work['artist_user_id'], work['title_zh'],
                              work['title_en'], work['creator'], work['edition_price_cents'], work['edition_price_cents'] * share // 100, edition_no,
                              work['edition_size'], status, '' if edition_no else '想挂在书房，已转账。', 'WX-TEST-EDITION-1' if edition_no else '',
                              at - 3600, at if edition_no else None, users['admin'] if edition_no else None))
            rate = config.settings.royalty_rate
            for key in ARTISTS:
                artist_insights.close_months(conn, users[key], now, rate)
            # The first artist gave payout details: every statement but the latest has been paid. The other has not yet.
            closed = conn.execute('SELECT id, period FROM royalty_statements WHERE artist_user_id=? ORDER BY period', (users['artist'],)).fetchall()
            for statement in closed[:-1]:
                paid_at = min(now - DAY, artist_insights.period_bounds(statement['period'])[1] + 6 * DAY)
                conn.execute("UPDATE royalty_statements SET status='paid', paid_at=?, paid_by=?, paid_reference=? WHERE id=?",
                             (paid_at, users['admin'], 'ALIPAY-TEST-' + statement['period'].replace('-', ''), statement['id']))
            # ---- membership renewals: one confirmed for the member, one waiting for the dual account
            plans = {r['id']: r for r in conn.execute('SELECT * FROM member_plans WHERE active=1 ORDER BY sort')}
            month, year_plan = plans.get('plan_month') or next(iter(plans.values()), None), plans.get('plan_year') or next(iter(plans.values()), None)
            if month:
                at = now - 21 * DAY
                change = membership.extend(conn, homes['member'], 'renewal', month['days'], reference='', actor=users['admin'], now=at)
                number = membership.renewal_number(conn, at)
                conn.execute("UPDATE member_events SET reference=? WHERE workspace_id=? AND kind='renewal'", (number, homes['member']))
                conn.execute('''INSERT INTO member_renewals(id,number,workspace_id,user_id,plan_id,plan_name_zh,plan_name_en,days,price_cents,status,note,
                                                            admin_note,payment_reference,created_at,decided_at,decided_by,period_start,period_end)
                                VALUES(?,?,?,?,?,?,?,?,?,'confirmed','',?,?,?,?,?,?,?)''',
                             ('mrn_' + secrets.token_hex(10), number, homes['member'], users['member'], month['id'], month['name_zh'], month['name_en'],
                              month['days'], month['price_cents'], '微信转账', 'WX-TEST-20260001', at - 3600, at, users['admin'],
                              change['until_after'] - month['days'] * DAY, change['until_after']))
            if year_plan:
                at = now - 2 * DAY
                conn.execute('''INSERT INTO member_renewals(id,number,workspace_id,user_id,plan_id,plan_name_zh,plan_name_en,days,price_cents,note,created_at)
                                VALUES(?,?,?,?,?,?,?,?,?,?,?)''',
                             ('mrn_' + secrets.token_hex(10), membership.renewal_number(conn, at), homes['duo'], users['duo'], year_plan['id'],
                              year_plan['name_zh'], year_plan['name_en'], year_plan['days'], year_plan['price_cents'], '已通过支付宝付款，麻烦确认。', at))
            # ---- marketing: campaigns, visits, where sign-ups and orders came from
            for campaign_id, code, name, kind, platform, status, landing, link, budget, spend, started, daily in CAMPAIGNS:
                if conn.execute('SELECT 1 FROM campaigns WHERE code=?', (code,)).fetchone():
                    continue  # a real campaign already uses this code
                conn.execute('''INSERT INTO campaigns(id,code,name,kind,platform,status,landing,post_url,starts_at,ends_at,budget_cents,spend_cents,notes,
                                                      created_by,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,'',?,?,?)''',
                             (campaign_id, code, name, kind, platform, status, landing, link, now - started * DAY if started else None,
                              now - 9 * DAY if status == 'ended' else None, budget, spend, users['admin'], now - (started + 2) * DAY, now - DAY))
                last = 10 if status == 'ended' else 0
                for ago in range(started, last - 1, -1) if daily else ():
                    day = datetime.fromtimestamp(now - ago * DAY)
                    visits = max(1, round(daily * rng.uniform(0.55, 1.4) * (1.35 if day.weekday() >= 5 else 1)))
                    conn.execute('INSERT INTO campaign_visits(code,visit_day,visits) VALUES(?,?,?) ON CONFLICT DO NOTHING', (code, day.strftime('%Y-%m-%d'), visits))
            known = {r['code'] for r in conn.execute(f'SELECT code FROM campaigns WHERE id IN ({marks(CAMPAIGNS)})', [c[0] for c in CAMPAIGNS])}
            for key, code in (('member', 'xhs-winter'), ('artist', 'wechat-artists')):
                if code in known:
                    conn.execute('UPDATE users SET ref_code=? WHERE id=?', (code, users[key]))
            # ---- store orders (paid offline, confirmed and shipped by an administrator)
            products = {r['id']: r for r in conn.execute('SELECT * FROM store_products ORDER BY sort')}
            single, wall = products.get('fr_156') or next(iter(products.values()), None), products.get('fr_156_wall4')
            orders = (  # buyer, product, quantity, status, created (days ago), campaign, note
                ('member', single, 1, 'delivered', 108, 'xhs-winter', ''),
                ('member', single, 2, 'delivered', 36, '', '两块拼成画墙，请一起发货。'),
                ('member', wall or single, 1, 'new', 1, 'xhs-winter', '送给父母的，方便的话周末送达。'),
                ('duo', single, 1, 'delivered', 352, '', ''),
                ('duo', single, 1, 'shipped', 5, 'douyin-unbox', ''),
            )
            contacts = {'member': ('林晓', '+86 138-0000-0001', '示例市示例区样例路 1 号 2 单元 301'), 'duo': ('周野', '+86 138-0000-0002', '示例市创意园 B 座 5 层')}
            for index, (owner, product, quantity, status, ago, code, note) in enumerate(orders):
                if not product:
                    continue
                at = now - ago * DAY
                steps = {'confirmed_at': at + 0.3 * DAY if status != 'new' else None, 'shipped_at': at + 1.5 * DAY if status in ('shipped', 'delivered') else None,
                         'delivered_at': at + 4 * DAY if status == 'delivered' else None}
                conn.execute('''INSERT INTO store_orders(id,number,user_id,product_id,product_name_zh,product_name_en,unit_price_cents,quantity,total_cents,
                                                         contact_name,phone,address,note,status,tracking,created_at,updated_at,confirmed_at,shipped_at,delivered_at,ref_code)
                                VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)''',
                             ('ord_' + secrets.token_hex(10), store.order_number(conn, at), users[owner], product['id'], product['name_zh'], product['name_en'],
                              product['price_cents'], quantity, product['price_cents'] * quantity, *contacts[owner], note, status,
                              f'SF-TEST-{index + 1:04d}' if steps['shipped_at'] else '', at, max(v or at for v in steps.values()), steps['confirmed_at'],
                              steps['shipped_at'], steps['delivered_at'], code if code in known else ''))
            # ---- an announcement and two messages in the feedback inbox
            conn.execute('''INSERT INTO announcements(id,title_zh,title_en,body_zh,body_en,level,audience,published,created_by,created_at,updated_at)
                            VALUES(?,?,?,?,?,'info','owner',1,?,?,?)''',
                         (ANNOUNCEMENT_ID, '专题「山水之间」本月已更新', 'The collection “Between mountains and water” was updated this month',
                          '订阅了这个专题的画框会自动换上新的作品。', 'Frames following this collection change to the new works by themselves.',
                          users['admin'], now - 6 * DAY, now - 6 * DAY))
            conn.execute('''INSERT INTO feedback(id,user_id,workspace_id,portal,category,message,page,created_at) VALUES(?,?,?,'owner','question',?,'',?)''',
                         (FEEDBACK_IDS[0], users['member'], homes['member'], '画墙的两块屏幕可以各自设置不同的休眠时间吗？', now - 2 * DAY))
            conn.execute('''INSERT INTO feedback(id,user_id,workspace_id,portal,category,message,page,status,reply,handled_by,handled_at,created_at)
                            VALUES(?,?,NULL,'artist','suggestion',?,'','resolved',?,?,?,?)''',
                         (FEEDBACK_IDS[1], users['artist'], '希望结算单可以导出，方便我自己记账。', '结算单页面右上角可以导出 CSV，试试看。', users['admin'],
                          now - 11 * DAY, now - 12 * DAY))
    except Exception:
        for name in written:
            (core.MEDIA_DIR / name).unlink(missing_ok=True)
        raise
    # Something on the other three frames right away (the living-room frame is fed by its collection). Queued like any
    # push; kept for a month instead of a day because a test installation is not always running.
    current = {'AF-TEST-02': ('geometry', 'cutouts'), 'AF-TEST-03': ('concentric', 'colour_field'), 'AF-TEST-04': playlists[1][4]}
    for serial, owner, *_ in FRAMES:
        if serial in current:
            command = asyncio.run(core.create_command(homes[owner], serial, [art[k] for k in current[serial]], 900, 'gallery_white'))
            with db.connect() as conn:
                conn.execute('UPDATE commands SET expires_at=? WHERE id=?', (now + 30 * DAY, command['command_id']))
    if frames_dir:
        for serial in SERIALS:
            frame_credentials(Path(frames_dir), serial, tokens[serial], api_url)
    return {'accounts': {key: email for key, (email, _) in ACCOUNTS.items()}, 'works': len(WORKS), 'frames': list(SERIALS), 'plays': len(plays)}


def seed(reset: bool = False, **options) -> dict:
    """Create the test accounts unless they are there already; `reset` starts them over."""
    refuse_production()
    with db.connect() as conn:
        found = existing(conn)
    if found and not reset:
        if len(found) < len(ACCOUNTS):
            raise RuntimeError('Only some of the test accounts exist (%s). Run with --reset to start them over.' % ', '.join(sorted(found)))
        return {'created': False}
    if found or reset:
        remove(options.get('frames_dir'))
    return {'created': True, **create(**options)}


def status() -> dict:
    with db.connect() as conn:
        found = existing(conn)
        frames = [r['id'] for r in conn.execute(f'SELECT id FROM devices WHERE id IN ({marks(SERIALS)}) ORDER BY id', SERIALS)]
    return {'accounts': {key: ACCOUNTS[key][0] for key in found}, 'frames': frames}


def main() -> None:
    parser = argparse.ArgumentParser(description='Test accounts: a member, an artist, a member who is also an artist, and an administrator.')
    action = parser.add_mutually_exclusive_group()
    action.add_argument('--reset', action='store_true', help='remove the test accounts and create them again')
    action.add_argument('--remove', action='store_true', help='remove the test accounts and everything that belongs to them')
    action.add_argument('--status', action='store_true', help='show which test accounts exist')
    parser.add_argument('--frames-dir', type=Path, default=core.ROOT / '.runtime', help="where the test frames' credentials go (default: .runtime)")
    parser.add_argument('--api', default='http://127.0.0.1:8000', help='the API address the test frames connect to')
    parser.add_argument('--scale', type=float, default=1.0, help='size of the sample artworks (1 = 1920 x 1080)')
    args = parser.parse_args()
    try:
        refuse_production()
    except RuntimeError as error:
        raise SystemExit(str(error))
    core.initialize()
    if args.status:
        found = status()
        print('Test accounts:', ', '.join(found['accounts'].values()) or 'none')
        print('Test frames:  ', ', '.join(found['frames']) or 'none')
        return
    if args.remove:
        print('Removed:', remove(args.frames_dir))
        return
    try:
        result = seed(reset=args.reset, scale=args.scale, frames_dir=args.frames_dir, api_url=args.api)
    except RuntimeError as error:
        raise SystemExit(str(error))
    print('Test accounts created.' if result['created'] else 'Test accounts are already there (use --reset to start them over).')
    print(f'\n  Password for all four: {password()}\n')
    notes = {'member': 'member   - a home, three frames (one screen wall), membership running',
             'artist': 'artist   - signed agreement, works, usage and earnings',
             'duo': 'member + artist - one frame, membership ending soon, works',
             'admin': 'administrator - the whole console'}
    for key, (email, name) in ACCOUNTS.items():
        print(f'  {email:24s} {name}  ({notes[key]})')
    print(f"\n  Frames {', '.join(SERIALS)}: started by scripts/dev.py, credentials in {args.frames_dir}")


if __name__ == '__main__':
    main()
