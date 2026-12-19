"""Timed playlist deployments (task D7): weekly or one-off, in an explicit IANA time zone.

Rules (also in docs/schedules.md):
- Local times are resolved with zoneinfo. A local time skipped by a DST jump runs at the
  same wall-clock reading interpreted with the pre-transition offset (i.e. one hour later);
  a repeated local time runs once, at its first occurrence.
- Each run deploys the saved playlist as it is at run time and records the version used.
- Runs that are overdue by more than MISSED_GRACE seconds (API was down) are recorded as
  "missed" and not replayed; only the next future occurrence is scheduled.
- When several schedules are due in the same tick they run in order of scheduled time, then
  last update; a later run supersedes earlier unfinished commands on the same device.
- One device failing (unbound, offline queue full, capability) never blocks the others.
"""
from __future__ import annotations

import json
import re
import secrets
import time
from datetime import date, datetime, timedelta
from typing import Literal, Optional

from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from . import main as core
from .auth import Ctx, editor, record, viewer

router = APIRouter(tags=['Schedules'])
MISSED_GRACE = 600
RUN_HISTORY = 5


class ScheduleRequest(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    playlist_id: str
    device_ids: list[str] = Field(min_length=1, max_length=50)
    timezone: str = Field(min_length=1, max_length=64)
    kind: Literal['weekly', 'once'] = 'weekly'
    time_of_day: Optional[str] = Field(default=None, pattern=r'^([01]\d|2[0-3]):[0-5]\d$')
    weekdays: list[int] = Field(default_factory=list, max_length=7)
    run_at: Optional[str] = Field(default=None, pattern=r'^\d{4}-\d{2}-\d{2}T([01]\d|2[0-3]):[0-5]\d$')
    enabled: bool = True
    version: Optional[int] = Field(default=None, ge=1)


def zone(name: str) -> ZoneInfo:
    if not re.fullmatch(r'[A-Za-z0-9_+\-]+(/[A-Za-z0-9_+\-]+)*', name):
        raise HTTPException(422, 'invalid_timezone')
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError, OSError):
        raise HTTPException(422, 'invalid_timezone')


def local_instant(day: date, hhmm: str, tz: ZoneInfo) -> float:
    hour, minute = map(int, hhmm.split(':'))
    return datetime(day.year, day.month, day.day, hour, minute, tzinfo=tz, fold=0).timestamp()


def next_occurrence(row, after: float) -> Optional[float]:
    """First run strictly after `after` (UTC epoch seconds), or None when finished."""
    tz = zone(row['timezone'])
    if row['kind'] == 'once':
        day, hhmm = row['run_at'].split('T')
        instant = local_instant(date.fromisoformat(day), hhmm, tz)
        return instant if instant > after else None
    weekdays = set(json.loads(row['weekdays']) if isinstance(row['weekdays'], str) else row['weekdays'])
    start = datetime.fromtimestamp(after, tz).date()
    for offset in range(0, 9):
        day = start + timedelta(days=offset)
        if day.weekday() in weekdays:
            instant = local_instant(day, row['time_of_day'], tz)
            if instant > after:
                return instant
    return None


def validate(conn, workspace_id: str, req: ScheduleRequest) -> dict:
    if not req.name.strip():
        raise HTTPException(422, 'schedule_name_required')
    zone(req.timezone)
    if req.kind == 'weekly':
        if not req.time_of_day:
            raise HTTPException(422, 'schedule_time_required')
        if not req.weekdays or any(d < 0 or d > 6 for d in req.weekdays):
            raise HTTPException(422, 'schedule_weekdays_required')
    else:
        if not req.run_at:
            raise HTTPException(422, 'schedule_time_required')
        try:
            date.fromisoformat(req.run_at.split('T')[0])
        except ValueError:
            raise HTTPException(422, 'schedule_time_required')
    core.get_playlist(conn, workspace_id, req.playlist_id)
    device_ids = list(dict.fromkeys(req.device_ids))
    for device_id in device_ids:
        if not core.workspace_device(conn, workspace_id, device_id):
            raise HTTPException(404, 'bound_device_not_found')
    fields = {
        'name': req.name.strip(), 'playlist_id': req.playlist_id, 'device_ids': json.dumps(device_ids),
        'timezone': req.timezone, 'kind': req.kind,
        'time_of_day': req.time_of_day if req.kind == 'weekly' else None,
        'weekdays': json.dumps(sorted(set(req.weekdays)) if req.kind == 'weekly' else []),
        'run_at': req.run_at if req.kind == 'once' else None, 'enabled': int(req.enabled),
    }
    upcoming = next_occurrence(fields, time.time()) if req.enabled else None
    if req.kind == 'once' and req.enabled and upcoming is None:
        raise HTTPException(422, 'schedule_time_in_past')
    fields['next_run_at'] = upcoming
    return fields


def schedule_dict(conn, row) -> dict:
    runs = conn.execute('SELECT * FROM schedule_runs WHERE schedule_id=? ORDER BY fired_at DESC LIMIT ?', (row['id'], RUN_HISTORY)).fetchall()
    out = dict(row)
    out.pop('workspace_id', None)
    return {
        **out, 'enabled': bool(row['enabled']), 'device_ids': json.loads(row['device_ids']),
        'weekdays': json.loads(row['weekdays']),
        'runs': [{**dict(r), 'results': json.loads(r['results'])} for r in runs],
    }


def get_row(conn, workspace_id: str, schedule_id: str):
    row = conn.execute('SELECT * FROM schedules WHERE id=? AND workspace_id=?', (schedule_id, workspace_id)).fetchone()
    if not row:
        raise HTTPException(404, 'schedule_not_found')
    return row


@router.get('/schedules')
def list_schedules(ctx: Ctx = Depends(viewer)):
    with core.db() as conn:
        rows = conn.execute('''SELECT * FROM schedules WHERE workspace_id=?
                               ORDER BY enabled DESC, CASE WHEN next_run_at IS NULL THEN 1 ELSE 0 END, next_run_at, updated_at DESC''',
                            (ctx.workspace_id,)).fetchall()
        return [schedule_dict(conn, r) for r in rows]


@router.post('/schedules', status_code=201)
def create_schedule(req: ScheduleRequest, ctx: Ctx = Depends(editor)):
    now, schedule_id = time.time(), 'sch_' + secrets.token_hex(16)
    with core.db() as conn:
        fields = validate(conn, ctx.workspace_id, req)
        fields.update(id=schedule_id, workspace_id=ctx.workspace_id, created_at=now, updated_at=now)
        conn.execute(f"INSERT INTO schedules({','.join(fields)}) VALUES({','.join('?' * len(fields))})", tuple(fields.values()))
        record(ctx, 'schedule.create', schedule_id, {'name': fields['name']}, conn=conn)
        return schedule_dict(conn, get_row(conn, ctx.workspace_id, schedule_id))


@router.put('/schedules/{schedule_id}')
def update_schedule(schedule_id: str, req: ScheduleRequest, ctx: Ctx = Depends(editor)):
    if req.version is None:
        raise HTTPException(422, 'version_required')
    with core.db() as conn:
        get_row(conn, ctx.workspace_id, schedule_id)
        fields = validate(conn, ctx.workspace_id, req)
        fields['updated_at'] = time.time()
        result = conn.execute(f"UPDATE schedules SET {','.join(f'{k}=?' for k in fields)},version=version+1 WHERE id=? AND version=?",
                              (*fields.values(), schedule_id, req.version))
        if not result.rowcount:
            raise HTTPException(409, 'update_conflict')
        record(ctx, 'schedule.update', schedule_id, conn=conn)
        return schedule_dict(conn, get_row(conn, ctx.workspace_id, schedule_id))


@router.delete('/schedules/{schedule_id}')
def delete_schedule(schedule_id: str, version: int = Query(ge=1), ctx: Ctx = Depends(editor)):
    with core.db() as conn:
        get_row(conn, ctx.workspace_id, schedule_id)
        if not conn.execute('DELETE FROM schedules WHERE id=? AND version=?', (schedule_id, version)).rowcount:
            raise HTTPException(409, 'update_conflict')
        record(ctx, 'schedule.delete', schedule_id, conn=conn)
    return {'status': 'deleted'}


async def execute(row, trigger: str, scheduled_for: Optional[float]) -> dict:
    """Deploy the schedule's playlist to each target and record one run."""
    results, playlist_version = [], None
    with core.db() as conn:
        playlist_row = conn.execute('SELECT * FROM saved_playlists WHERE id=? AND workspace_id=?',
                                    (row['playlist_id'], row['workspace_id'])).fetchone()
        playlist = core.playlist_dict(conn, playlist_row) if playlist_row else None
    if playlist:
        playlist_version = playlist['version']
        for device_id in json.loads(row['device_ids']):
            try:
                command = await core.create_command(row['workspace_id'], device_id, playlist['artwork_ids'], playlist['interval_seconds'], playlist['matte_style'])
                results.append({'device_id': device_id, **command})
            except HTTPException as exc:
                results.append({'device_id': device_id, 'status': 'failed', 'error': exc.detail})
    ok = sum(1 for r in results if r['status'] != 'failed')
    status = 'failed' if not playlist or not ok else 'partial' if ok < len(results) else 'fired'
    run = {'id': 'run_' + secrets.token_hex(12), 'schedule_id': row['id'], 'scheduled_for': scheduled_for, 'fired_at': time.time(),
           'trigger': trigger, 'status': status, 'playlist_version': playlist_version,
           'results': json.dumps(results if playlist else [{'device_id': None, 'status': 'failed', 'error': 'playlist_not_found'}])}
    with core.db() as conn:
        conn.execute(f"INSERT INTO schedule_runs({','.join(run)}) VALUES({','.join('?' * len(run))})", tuple(run.values()))
    return {**run, 'results': json.loads(run['results'])}


@router.post('/schedules/{schedule_id}/run', status_code=202)
async def run_now(schedule_id: str, ctx: Ctx = Depends(editor)):
    with core.db() as conn:
        row = get_row(conn, ctx.workspace_id, schedule_id)
        record(ctx, 'schedule.run', schedule_id, conn=conn)
    return await execute(row, 'manual', None)


async def run_due(now: Optional[float] = None) -> int:
    """Called from the API's background loop. Returns the number of runs recorded."""
    now = time.time() if now is None else now
    with core.db() as conn:
        due = conn.execute('SELECT * FROM schedules WHERE enabled=1 AND workspace_id IS NOT NULL AND next_run_at IS NOT NULL AND next_run_at<=? ORDER BY next_run_at, updated_at', (now,)).fetchall()
    count = 0
    for row in due:
        scheduled_for = row['next_run_at']
        upcoming = next_occurrence(row, max(now, scheduled_for))
        with core.db() as conn:
            # Compare-and-set claim: a concurrent edit or tick must not fire the same occurrence twice.
            claimed = conn.execute('UPDATE schedules SET next_run_at=? WHERE id=? AND version=? AND next_run_at=?',
                                   (upcoming, row['id'], row['version'], scheduled_for)).rowcount
        if not claimed:
            continue
        count += 1
        if now - scheduled_for > MISSED_GRACE:
            with core.db() as conn:
                conn.execute('INSERT INTO schedule_runs(id,schedule_id,scheduled_for,fired_at,trigger,status) VALUES(?,?,?,?,?,?)',
                             ('run_' + secrets.token_hex(12), row['id'], scheduled_for, now, 'schedule', 'missed'))
            continue
        await execute(row, 'schedule', scheduled_for)
    return count
