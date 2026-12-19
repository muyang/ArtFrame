"""How a frame shows art: brightness, sleep hours, the caption, shuffle, the change of works, its pace, and how a work
of another shape fits the screen.

Settings belong to a frame, not to what is pushed to it, so they stay when the art changes. They are saved here and sent to
the frame (`{"action": "SETTINGS", ...}`), which keeps them and applies them even while offline. A frame reports the
version it runs in every heartbeat; when it differs from the saved one the settings are sent again, so a frame that was
offline or restarted catches up by itself. Frames with older software (no `settings_v1`) keep working without them.

Sleep hours use the frame's own clock. While asleep the screen is dark and no display time is reported.
On a screen wall, shuffle and the pace are ignored so the screens stay in step.
"""
from __future__ import annotations

import json
from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, ValidationError

from . import main as core
from .auth import Ctx, admin, record

router = APIRouter(tags=['Frames'])
CAPABILITY = 'settings_v1'
CLOCK = r'^([01]\d|2[0-3]):[0-5]\d$'


class Sleep(BaseModel):
    enabled: bool = False
    start: str = Field(default='23:00', pattern=CLOCK)
    end: str = Field(default='07:00', pattern=CLOCK)


class FrameSettings(BaseModel):
    brightness: int = Field(default=100, ge=20, le=100)
    sleep: Sleep = Field(default_factory=Sleep)
    caption: bool = False
    shuffle: bool = False
    transition: Literal['fade', 'none'] = 'fade'
    # A work whose shape differs from the screen's: `mat` shows it whole on a mat, `fill` crops it to fill the screen
    # (only works that allow cropping; around their focal point), `auto` fills when little is lost and mats otherwise.
    fit: Literal['auto', 'mat', 'fill'] = 'auto'
    # A living picture: the frame moves very slowly across a still (a camera move, nothing is generated or altered).
    # Only works whose artist allows it; never a screen wall.
    motion: Literal['off', 'gentle'] = 'off'
    # None: keep the pace of the playlist or collection that is playing.
    interval_seconds: Optional[int] = Field(default=None, ge=10, le=3600)


class SettingsRequest(BaseModel):
    settings: FrameSettings
    # Other frames of this home that get the same settings (a screen wall, or "all my frames").
    also: list[str] = Field(default_factory=list, max_length=50)


DEFAULTS = FrameSettings().model_dump()


def effective(stored: Optional[str]) -> dict:
    """Saved settings over the defaults; anything unreadable falls back to the defaults."""
    try:
        return FrameSettings(**json.loads(stored or '{}')).model_dump()
    except (ValueError, TypeError, ValidationError):
        return dict(DEFAULTS)


def message(row) -> dict:
    return {'action': 'SETTINGS', 'version': row['settings_version'], 'settings': effective(row['settings'])}


def supported(row) -> bool:
    return CAPABILITY in json.loads(row['capabilities'] or '[]')


async def push(device_id: str) -> bool:
    """Send a frame its saved settings if it is connected and understands them."""
    with core.db() as conn:
        row = conn.execute('SELECT settings, settings_version, capabilities FROM devices WHERE id=? AND is_bound=1', (device_id,)).fetchone()
    if not row or not supported(row) or device_id not in core.CONNECTED:
        return False
    await core.notify(device_id, message(row))
    return True


@router.put('/devices/{device_id}/settings')
async def save_settings(device_id: str, req: SettingsRequest, ctx: Ctx = Depends(admin)):
    """Save a frame's display settings, optionally on other frames of the home too, and send them to the frames."""
    if req.settings.sleep.enabled and req.settings.sleep.start == req.settings.sleep.end:
        raise HTTPException(422, 'sleep_hours_invalid')
    text = json.dumps(req.settings.model_dump(), separators=(',', ':'))
    results = []
    with core.db() as conn:
        conn.begin_immediate()
        if not core.workspace_device(conn, ctx.workspace_id, device_id):
            raise HTTPException(404, 'bound_device_not_found')
        for target in dict.fromkeys([device_id, *req.also]):
            row = core.workspace_device(conn, ctx.workspace_id, target)
            if not row:
                results.append({'device_id': target, 'status': 'failed', 'error': 'bound_device_not_found'})
                continue
            conn.execute('UPDATE devices SET settings=?, settings_version=settings_version+1 WHERE id=?', (text, target))
            results.append({'device_id': target, 'status': 'updated', 'supported': supported(row)})
        record(ctx, 'device.settings_updated', device_id, {'frames': sum(r['status'] == 'updated' for r in results)}, conn=conn)
    for result in results:
        if result['status'] == 'updated':
            result['delivered'] = await push(result['device_id'])
    return {'settings': req.settings.model_dump(), 'results': results}
