"""Operations endpoints: liveness, readiness, Prometheus metrics and the ops portal.

- GET /api/v1/health  liveness: the process answers and the database accepts a query.
- GET /api/v1/ready   readiness: migrations applied, delivery loop ticking, media disk writable
                      and not nearly full. 503 with the failing checks otherwise.
- GET /metrics        Prometheus text format. Requires `Authorization: Bearer $ARTFRAME_METRICS_TOKEN`;
                      disabled (404) when no token is configured.
- /api/v1/ops/*       platform 'ops' staff: fleet, delivery and schedule diagnostics across workspaces.
"""
from __future__ import annotations

import hmac
import json
import shutil
import time
from typing import Literal, Optional

from fastapi import APIRouter, Depends, Header, HTTPException
from fastapi.responses import JSONResponse, PlainTextResponse

from . import config
from . import db as database
from . import main as core
from .auth import Ctx, platform_ops

router = APIRouter(tags=['Operations'])
root = APIRouter(tags=['Operations'])
portal = APIRouter(tags=['Ops portal'])
TICK_STALE = 60          # delivery loop runs every ~5 s
MIN_FREE_BYTES = 512 * 1024 * 1024
STARTED = time.time()


def storage() -> str:
    return 'postgresql' if database.is_postgres() else 'sqlite'


@router.get('/health')
def health():
    with core.db() as conn:
        conn.execute('SELECT 1').fetchone()
    return {'status': 'ok', 'storage': storage(), 'transport': 'websocket', 'version': core.app.version}


def readiness() -> dict:
    from . import migrations
    checks = {}
    try:
        with core.db() as conn:
            missing = migrations.pending(conn)
        checks['database'] = {'ok': True}
        checks['migrations'] = {'ok': not missing, 'pending': missing}
    except Exception as exc:  # pragma: no cover - depends on infrastructure
        checks['database'] = {'ok': False, 'error': type(exc).__name__}
    age = time.time() - core.LAST_TICK['at']
    checks['delivery_loop'] = {'ok': age < TICK_STALE, 'seconds_since_tick': round(age, 1)}
    try:
        usage = shutil.disk_usage(core.MEDIA_DIR)
        probe = core.MEDIA_DIR / '.ready-probe'
        probe.write_bytes(b'ok')
        probe.unlink()
        checks['media_disk'] = {'ok': usage.free >= MIN_FREE_BYTES, 'free_bytes': usage.free}
    except OSError as exc:
        checks['media_disk'] = {'ok': False, 'error': type(exc).__name__}
    return checks


@router.get('/ready')
def ready():
    checks = readiness()
    ok = all(item['ok'] for item in checks.values())
    return JSONResponse({'status': 'ready' if ok else 'not_ready', 'checks': checks}, status_code=200 if ok else 503)


def _line(name: str, value, labels: dict = None) -> str:
    if labels:
        inner = ','.join(f'{k}="{str(v).replace(chr(92), chr(92) * 2).replace(chr(34), chr(92) + chr(34))}"' for k, v in sorted(labels.items()))
        return f'{name}{{{inner}}} {value}'
    return f'{name} {value}'


def collect() -> str:
    now = time.time()
    out = []

    def metric(name, kind, help_text, samples):
        out.append(f'# HELP {name} {help_text}')
        out.append(f'# TYPE {name} {kind}')
        for labels, value in samples:
            out.append(_line(name, value, labels))

    with core.db() as conn:
        bound = conn.execute('SELECT COUNT(*) FROM devices WHERE is_bound=1').fetchone()[0]
        recent = conn.execute('SELECT COUNT(*) FROM devices WHERE is_bound=1 AND last_seen>?', (now - core.ONLINE_TTL,)).fetchone()[0]
        statuses = conn.execute('SELECT status, COUNT(*) FROM commands GROUP BY status ORDER BY status').fetchall()
        oldest = conn.execute("SELECT MIN(created_at) FROM commands WHERE status IN ('queued','sent')").fetchone()[0]
        latency = conn.execute('''SELECT COUNT(*), COALESCE(SUM(acknowledged_at-created_at),0) FROM commands
                                  WHERE status='applied' AND acknowledged_at IS NOT NULL AND acknowledged_at>?''', (now - 3600,)).fetchone()
        jobs = conn.execute('SELECT status, COUNT(*) FROM studio_jobs GROUP BY status ORDER BY status').fetchall()
        workspaces = conn.execute('SELECT COUNT(*) FROM workspaces').fetchone()[0]
        users = conn.execute('SELECT COUNT(*) FROM users').fetchone()[0]
        runs = conn.execute('SELECT status, COUNT(*) FROM schedule_runs WHERE fired_at>? GROUP BY status ORDER BY status', (now - 86400,)).fetchall()

    metric('artframe_up', 'gauge', 'API process is serving.', [(None, 1)])
    metric('artframe_uptime_seconds', 'gauge', 'Seconds since the API process started.', [(None, round(now - STARTED, 1))])
    metric('artframe_devices_bound', 'gauge', 'Paired devices.', [(None, bound)])
    metric('artframe_devices_connected', 'gauge', 'Devices with an open WebSocket in this process.', [(None, len(core.CONNECTED))])
    metric('artframe_devices_seen_recently', 'gauge', 'Paired devices with a heartbeat in the online window.', [(None, recent)])
    metric('artframe_commands', 'gauge', 'Commands by delivery status.', [({'status': r[0]}, r[1]) for r in statuses])
    metric('artframe_command_backlog_age_seconds', 'gauge', 'Age of the oldest undelivered command (0 when none).',
           [(None, round(now - oldest, 1) if oldest else 0)])
    metric('artframe_command_ack_seconds_sum', 'gauge', 'Total create-to-applied time of commands applied in the last hour.',
           [(None, round(float(latency[1]), 3))])
    metric('artframe_command_ack_count', 'gauge', 'Commands applied in the last hour.', [(None, latency[0])])
    metric('artframe_studio_jobs', 'gauge', 'Studio render jobs by status.', [({'status': r[0]}, r[1]) for r in jobs])
    metric('artframe_schedule_runs_24h', 'gauge', 'Schedule runs in the last 24 hours by outcome.', [({'status': r[0]}, r[1]) for r in runs])
    metric('artframe_workspaces', 'gauge', 'Workspaces.', [(None, workspaces)])
    metric('artframe_users', 'gauge', 'User accounts.', [(None, users)])
    metric('artframe_delivery_loop_age_seconds', 'gauge', 'Seconds since the delivery loop last completed.',
           [(None, round(now - core.LAST_TICK['at'], 1))])
    try:
        usage = shutil.disk_usage(core.MEDIA_DIR)
        metric('artframe_media_disk_free_bytes', 'gauge', 'Free bytes on the media volume.', [(None, usage.free)])
    except OSError:
        pass
    return '\n'.join(out) + '\n'


@root.get('/metrics', include_in_schema=False)
def metrics(authorization: str = Header(default='')):
    token = config.settings.metrics_token
    if not token:
        raise HTTPException(404, 'not_found')
    if not hmac.compare_digest(authorization.encode(), f'Bearer {token}'.encode()):
        raise HTTPException(401, 'unauthorized')
    return PlainTextResponse(collect(), media_type='text/plain; version=0.0.4')


# ---------------------------------------------------------------- ops portal

def summary(conn, now: float) -> dict:
    bound = conn.execute('SELECT COUNT(*) FROM devices WHERE is_bound=1').fetchone()[0]
    recent = conn.execute('SELECT COUNT(*) FROM devices WHERE is_bound=1 AND last_seen>?', (now - core.ONLINE_TTL,)).fetchone()[0]
    statuses = {r[0]: r[1] for r in conn.execute('SELECT status, COUNT(*) FROM commands GROUP BY status')}
    oldest = conn.execute("SELECT MIN(created_at) FROM commands WHERE status IN ('queued','sent')").fetchone()[0]
    acks = conn.execute('''SELECT COUNT(*), COALESCE(SUM(acknowledged_at-created_at),0) FROM commands
                           WHERE status='applied' AND acknowledged_at IS NOT NULL AND acknowledged_at>?''', (now - 3600,)).fetchone()
    failed_hour = conn.execute("SELECT COUNT(*) FROM commands WHERE status='failed' AND acknowledged_at>?", (now - 3600,)).fetchone()[0]
    runs = {r[0]: r[1] for r in conn.execute('SELECT status, COUNT(*) FROM schedule_runs WHERE fired_at>? GROUP BY status', (now - 86400,))}
    jobs = {r[0]: r[1] for r in conn.execute('SELECT status, COUNT(*) FROM studio_jobs GROUP BY status')}
    firmware = [{'firmware': r[0] or 'unknown', 'devices': r[1]} for r in
                conn.execute('SELECT firmware, COUNT(*) FROM devices WHERE is_bound=1 GROUP BY firmware ORDER BY COUNT(*) DESC')]
    unbound = conn.execute('SELECT COUNT(*) FROM devices WHERE is_bound=0').fetchone()[0]
    return {
        'devices': {'bound': bound, 'connected': len(core.CONNECTED), 'seen_recently': recent, 'unbound': unbound, 'firmware': firmware},
        'commands': {'by_status': statuses, 'backlog_age_seconds': round(now - oldest, 1) if oldest else 0,
                     'applied_last_hour': acks[0], 'avg_ack_seconds': round(float(acks[1]) / acks[0], 2) if acks[0] else None,
                     'failed_last_hour': failed_hour},
        'schedules_24h': runs,
        'studio_jobs': jobs,
        'accounts': {'workspaces': conn.execute('SELECT COUNT(*) FROM workspaces').fetchone()[0],
                     'users': conn.execute('SELECT COUNT(*) FROM users').fetchone()[0]},
    }


@portal.get('/overview')
def ops_overview(ctx: Ctx = Depends(platform_ops)):
    """Readiness checks plus the headline numbers an on-call operator looks at first."""
    now = time.time()
    checks = readiness()
    with core.db() as conn:
        data = summary(conn, now)
    return {'status': 'ready' if all(c['ok'] for c in checks.values()) else 'not_ready', 'checks': checks,
            'version': core.app.version, 'storage': storage(), 'uptime_seconds': round(now - STARTED),
            'metrics_enabled': bool(config.settings.metrics_token), **data}


@portal.get('/devices')
def ops_devices(ctx: Ctx = Depends(platform_ops), status: Literal['all', 'online', 'offline', 'unbound'] = 'all',
                q: str = '', limit: int = 200):
    """Every frame across workspaces, for diagnosis (no content or member details)."""
    limit = max(1, min(limit, 500))
    with core.db() as conn:
        rows = conn.execute('''SELECT d.id, d.name, d.model, d.is_bound, d.lan_ip, d.last_seen, d.firmware, d.capabilities, d.created_at,
                                     w.name AS workspace_name, d.workspace_id,
                                     (SELECT COUNT(*) FROM commands c WHERE c.device_id=d.id AND c.status IN ('queued','sent')) AS pending,
                                     (SELECT COUNT(*) FROM commands c WHERE c.device_id=d.id AND c.status='failed') AS failed
                              FROM devices d LEFT JOIN workspaces w ON w.id=d.workspace_id ORDER BY d.created_at''').fetchall()
    out = []
    for r in rows:
        online = bool(r['is_bound']) and core.device_online(r)
        state = 'unbound' if not r['is_bound'] else 'online' if online else 'offline'
        if status != 'all' and state != status:
            continue
        if q and q.casefold() not in f"{r['id']} {r['name']} {r['workspace_name'] or ''}".casefold():
            continue
        out.append({**dict(r), 'is_bound': bool(r['is_bound']), 'capabilities': json.loads(r['capabilities']), 'state': state})
    return out[:limit]


@portal.get('/commands')
def ops_commands(ctx: Ctx = Depends(platform_ops), status: Literal['failed', 'queued', 'sent', 'expired', 'all'] = 'failed',
                 device_id: Optional[str] = None, limit: int = 100):
    limit = max(1, min(limit, 500))
    sql = '''SELECT c.id, c.device_id, c.status, c.attempts, c.created_at, c.last_sent, c.acknowledged_at, c.error,
                    c.wall_deployment_id, w.name AS workspace_name
             FROM commands c LEFT JOIN workspaces w ON w.id=c.workspace_id WHERE 1=1'''
    params = []
    if status != 'all':
        sql += ' AND c.status=?'
        params.append(status)
    if device_id:
        sql += ' AND c.device_id=?'
        params.append(device_id)
    with core.db() as conn:
        return [dict(r) for r in conn.execute(sql + ' ORDER BY c.created_at DESC LIMIT ?', (*params, limit))]


@portal.get('/schedule-runs')
def ops_schedule_runs(ctx: Ctx = Depends(platform_ops), problems_only: bool = True, limit: int = 100):
    limit = max(1, min(limit, 500))
    sql = '''SELECT r.*, s.name AS schedule_name, w.name AS workspace_name FROM schedule_runs r
             LEFT JOIN schedules s ON s.id=r.schedule_id LEFT JOIN workspaces w ON w.id=s.workspace_id'''
    if problems_only:
        sql += " WHERE r.status IN ('missed','failed','partial')"
    with core.db() as conn:
        rows = conn.execute(sql + ' ORDER BY r.fired_at DESC LIMIT ?', (limit,)).fetchall()
    return [{**dict(r), 'results': json.loads(r['results'] or '[]')} for r in rows]
