"""DIY device: durable media cache, local kiosk, authenticated WS, optional mDNS.

0.4: media downloads carry the device token (private workspace media), an UNPAIRED
message wipes the screen and cache and shows a fresh pairing code, and the cache is
pruned to ARTFRAME_CACHE_MB without ever deleting files the current or prepared
manifest uses.

0.5: reports display spans (playback events) for artists' usage statistics and royalties. Spans are
sampled every second, kept in runtime/plays.json while offline (up to three days) and resent until the
server acknowledges them.

0.6: display settings (brightness, sleep hours, caption, shuffle, the change of works and its pace). The server sends them
as {"action": "SETTINGS"}; they are kept in runtime/settings.json and applied offline too. Sleep hours use this device's
clock; while asleep the screen is dark and no display time is reported. On a screen wall, shuffle and the pace are ignored
so the screens stay in step.
"""
import argparse
import asyncio
import hashlib
import json
import os
import random
import re
import socket
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from urllib.parse import urlparse

import websockets

ROOT = Path(__file__).resolve().parents[2]
PLAYER = Path(__file__).with_name("player.html").read_bytes()
LOCK = threading.RLock()
STATE = {}
SERVER_OFFSET = 0
BILLING_SAMPLES = {}
VERSION = "0.6.0"
CAPABILITIES = ['image', 'video', 'wall_v1', 'wall_svg_tiles', 'billing_v1', 'auth_media_v1', 'unpair_v1', 'playback_v1', 'settings_v1']
DEFAULT_SETTINGS = {'brightness': 100, 'sleep': {'enabled': False, 'start': '23:00', 'end': '07:00'}, 'caption': False,
                    'shuffle': False, 'transition': 'fade', 'interval_seconds': None, 'fit': 'auto', 'motion': 'off'}
# Display spans for artists' usage and royalties: one event per span a work is on screen, long spans in parts.
PLAY_PART = 300
PLAY_KEEP = 3 * 86400 - 3600
PLAYS = {'span': None, 'queue': [], 'file': None}
CACHE_BUDGET = int(os.getenv('ARTFRAME_CACHE_MB', '2048')) * 1024 * 1024


def atomic_json(path, value):
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(value, ensure_ascii=False))
    os.replace(temp, path)


def request_json(url, data, headers):
    req = Request(url, data=json.dumps(data).encode(), headers={"Content-Type": "application/json", **headers})
    with urlopen(req, timeout=10) as response:
        return json.load(response)


def settings():
    with LOCK:
        return {**DEFAULT_SETTINGS, **(STATE.get('settings') or {})}


def clock_minutes(value):
    hours, minutes = str(value).split(':')
    return int(hours) * 60 + int(minutes)


def asleep(now=None):
    """Sleep hours, by this device's own clock. A window may cross midnight (23:00-07:00)."""
    sleep = settings().get('sleep') or {}
    if not sleep.get('enabled'):
        return False
    try:
        start, end = clock_minutes(sleep['start']), clock_minutes(sleep['end'])
    except (KeyError, ValueError):
        return False
    local = time.localtime(time.time() if now is None else now)
    current = local.tm_hour * 60 + local.tm_min
    if start == end:
        return False
    return start <= current < end if start < end else current >= start or current < end


def play_order(count, cycle, seed):
    """Shuffled order of one pass through the playlist: the same on every call, and never the same work twice in a row."""
    def shuffled(index):
        order = list(range(count))
        random.Random(f'{seed}:{index}').shuffle(order)
        return order
    order = shuffled(cycle)
    if count > 2 and cycle > 0 and order[0] == shuffled(cycle - 1)[-1]:
        order.append(order.pop(0))
    return order


def playback_position():
    with LOCK:
        until = STATE.get('access_until')
        if until is not None and time.time() + SERVER_OFFSET >= until:
            return None, 0
        items = STATE.get("artworks", [])
        if not items or asleep():
            return None,0
        prefs = settings()
        wall = bool(STATE.get('deployment_id'))  # screens of a wall stay in step: no own pace, no shuffle
        interval = STATE.get('interval_seconds',30) if wall or not prefs.get('interval_seconds') else prefs['interval_seconds']
        durations=[max(1,float(a.get('duration_seconds') or 1)) if a.get('media_type')=='video' else interval for a in items]
        total=sum(durations)
        since=max(0,time.time()+SERVER_OFFSET-STATE.get('started_at',time.time()))
        elapsed=since%total
        order=play_order(len(items),int(since//total),STATE.get('command_id')) if prefs.get('shuffle') and not wall and len(items)>2 else range(len(items))
        for index in order:
            if elapsed<durations[index]:
                return items[index],elapsed
            elapsed-=durations[index]
        return items[0],0


def current_artwork():
    return playback_position()[0]


def save_plays():
    if PLAYS['file']:
        try:
            atomic_json(PLAYS['file'], PLAYS['queue'])
        except OSError as exc:
            print(f"[PLAYS] not saved: {exc}", flush=True)


def close_span(span, end):
    duration = int(round(end - span['start']))
    if duration >= 1:
        PLAYS['queue'].append({'type': 'playback', 'event_id': os.urandom(16).hex(), 'command_id': span['command_id'],
                               'artwork_id': span['artwork_id'], 'duration_seconds': min(3600, duration),
                               'continues': span['continues'], 'ended_at': round(end, 1), 'sent_at': 0})


def sample_playback():
    """Called every second: close the span when the shown work changes, the sampler stalled (sleep), or it reached PLAY_PART."""
    artwork, _ = playback_position()
    now = time.time() + SERVER_OFFSET
    with LOCK:
        key = (STATE.get('command_id'), artwork['id']) if artwork and STATE.get('command_id') else None
        span, before = PLAYS['span'], len(PLAYS['queue'])
        if span and ((span['command_id'], span['artwork_id']) != key or now - span['last'] > 15):
            close_span(span, now if now - span['last'] <= 15 else span['last'])
            span = None
        elif span and now - span['start'] >= PLAY_PART:
            close_span(span, now)
            span = {**span, 'start': now, 'continues': True}
        if span is None and key:
            span = {'command_id': key[0], 'artwork_id': key[1], 'start': now, 'continues': False}
        if span:
            span['last'] = now
        PLAYS['span'] = span
        if len(PLAYS['queue']) != before:
            PLAYS['queue'] = [e for e in PLAYS['queue'] if e['ended_at'] > now - PLAY_KEEP][-5000:]
            save_plays()


def play_sampler():
    while True:
        try:
            sample_playback()
        except Exception as exc:  # never stop sampling
            print(f"[PLAYS] sample failed: {exc}", flush=True)
        time.sleep(1)


class PlayerHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        path = urlparse(self.path).path
        content_type = "application/json"
        if path == "/":
            body, content_type = PLAYER, "text/html; charset=utf-8"
        elif path == "/status":
            with LOCK:
                public = {k: STATE.get(k) for k in ("device_id", "pair_code", "pair_expires", "connected", "matte_style", "command_id",'fit','deployment_id','prepared_deployment_id')}
                artwork,playhead = playback_position()
                public["artwork"] = artwork
                public['playhead_seconds']=playhead
                public['billing'] = bool(artwork and STATE.get('billing_tick'))
                prefs = settings()
                public['asleep'] = bool(STATE.get('artworks')) and asleep()
                public['settings'] = {'brightness': prefs.get('brightness', 100), 'transition': prefs.get('transition', 'fade'),
                                      'fit': prefs.get('fit', 'auto'), 'motion': prefs.get('motion', 'off'),
                                      'caption': bool(prefs.get('caption')) and not STATE.get('deployment_id')}
                body = json.dumps(public, ensure_ascii=False).encode()
        elif path.startswith("/cache/"):
            name = path.rsplit("/", 1)[-1]
            if not re.fullmatch(r'[a-f0-9]{64}\.(svg|jpg|mp4)', name):
                self.send_error(404)
                return
            file = self.server.cache_dir / name
            if not file.is_file():
                self.send_error(404)
                return
            content_type = 'video/mp4' if name.endswith('.mp4') else 'image/jpeg' if name.endswith('.jpg') else 'image/svg+xml'
            self.serve_media(file,content_type)
            return
        else:
            self.send_error(404)
            return
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        if self.path != '/playback-sample' or self.headers.get_content_type() != 'application/json':
            self.send_error(404)
            return
        try:
            length = int(self.headers.get('Content-Length', '0'))
            if not 1 <= length <= 256:
                raise ValueError
            data = json.loads(self.rfile.read(length))
            if not isinstance(data, dict):
                raise ValueError
        except ValueError:
            self.send_error(400)
            return
        with LOCK:
            tick = STATE.get('billing_tick')
            artwork = current_artwork()
            command_id = STATE.get('command_id')
            if tick and artwork and STATE.get('connected') and data.get('command_id') == command_id:
                second = int(time.time() + SERVER_OFFSET)
                bucket = second // tick
                BILLING_SAMPLES.setdefault((command_id, artwork['id'], bucket), set()).add(second)
        self.send_response(204)
        self.send_header('Content-Length', '0')
        self.end_headers()

    def serve_media(self,file,content_type):
        size=file.stat().st_size
        start,end=0,size-1
        partial=False
        value=self.headers.get('Range')
        if value:
            match=re.fullmatch(r'bytes=(\d*)-(\d*)',value)
            try:
                if not match or not any(match.groups()):
                    raise ValueError
                first,last=match.groups()
                start=int(first) if first else max(0,size-int(last))
                end=min(int(last),size-1) if first and last else size-1
                if start>end or start>=size:
                    raise ValueError
                partial=True
            except ValueError:
                self.send_response(416);self.send_header('Content-Range',f'bytes */{size}');self.send_header('Content-Length','0');self.end_headers();return
        self.send_response(206 if partial else 200)
        self.send_header('Content-Type',content_type)
        self.send_header('Accept-Ranges','bytes')
        self.send_header('Content-Length',str(end-start+1))
        if partial:self.send_header('Content-Range',f'bytes {start}-{end}/{size}')
        self.end_headers()
        try:
            with file.open('rb') as stream:
                stream.seek(start);remaining=end-start+1
                while remaining:
                    chunk=stream.read(min(65536,remaining))
                    if not chunk:break
                    self.wfile.write(chunk);remaining-=len(chunk)
        except (BrokenPipeError,ConnectionResetError):
            pass

    def log_message(self, *_args):
        pass


def local_ip():
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        try:
            sock.connect(("192.0.2.1", 80))
            return sock.getsockname()[0]
        except OSError:
            return "127.0.0.1"


def cache_names(*manifests):
    names = set()
    for manifest in manifests:
        for artwork in (manifest or {}).get('artworks', []):
            local = artwork.get('local_url') or ''
            if local.startswith('/cache/'):
                names.add(local[len('/cache/'):])
    return names


def prune_cache(cache_dir, keep, budget=None):
    """Delete unreferenced files, oldest first, until the cache fits the budget. Never touches `keep`."""
    budget = CACHE_BUDGET if budget is None else budget
    files = []
    for path in cache_dir.iterdir():
        if path.suffix == '.tmp' and time.time() - path.stat().st_mtime > 3600:
            path.unlink(missing_ok=True)  # leftovers from an interrupted download
            continue
        if path.is_file() and path.suffix != '.tmp':
            files.append(path)
    total = sum(path.stat().st_size for path in files)
    removed = 0
    for path in sorted((f for f in files if f.name not in keep), key=lambda f: f.stat().st_atime):
        if total <= budget:
            break
        size = path.stat().st_size
        path.unlink(missing_ok=True)
        total -= size
        removed += 1
    return removed


def wipe(runtime, cache_dir):
    """Forget everything shown for the previous workspace."""
    for name in ('manifest.json', 'prepared.json', 'plays.json', 'settings.json'):
        (runtime / name).unlink(missing_ok=True)
    for path in cache_dir.iterdir():
        if path.is_file():
            path.unlink(missing_ok=True)
    with LOCK:
        for key in ('command_id', 'artworks', 'matte_style', 'interval_seconds', 'started_at', 'fit', 'deployment_id',
                    'prepared_deployment_id', 'access_until', 'billing_tick', 'settings', 'settings_version'):
            STATE.pop(key, None)
        PLAYS.update({'span': None, 'queue': []})
        BILLING_SAMPLES.clear()


def media_headers(credentials, device_id):
    return {'Authorization': 'Bearer ' + credentials['device_token'], 'X-ArtFrame-Device': device_id,
            'User-Agent': f'ArtFrame-Agent/{VERSION}'}


def download_manifest(message, api_url, cache_dir, headers=None):
    artworks = []
    for artwork in message["artworks"]:
        # Only immutable media paths from this API; no arbitrary URLs/SSRF.
        relative = artwork["image_url"]
        if not re.fullmatch(r'/(media/art_[0-9]{2}\.svg|uploads/[a-f0-9]{32}\.(jpg|mp4)|tiles/[a-f0-9]{32}\.svg)', relative):
            raise ValueError("unsupported_media_url")
        name = hashlib.sha256(relative.encode()).hexdigest() + Path(relative).suffix
        target = cache_dir / name
        if target.exists() and artwork.get('checksum') and hashlib.sha256(target.read_bytes()).hexdigest() != artwork['checksum']:
            target.unlink()
        if not target.exists():
            temp = target.with_suffix(".tmp")
            limit=(64 if relative.endswith('.mp4') else 10)*1024*1024
            try:
                checksum=hashlib.sha256();length=0
                with urlopen(Request(api_url+relative, headers=headers or {}),timeout=30) as response,temp.open('wb') as stream:
                    while True:
                        chunk=response.read(1024*1024)
                        if not chunk:break
                        length+=len(chunk)
                        if length>limit:raise ValueError('media_too_large')
                        checksum.update(chunk);stream.write(chunk)
                if artwork.get('checksum') and checksum.hexdigest()!=artwork['checksum']:
                    raise ValueError('media_checksum_mismatch')
                os.replace(temp,target)
            finally:
                temp.unlink(missing_ok=True)
        artworks.append({**artwork, "local_url": "/cache/" + name})
    return artworks


async def flush_plays(ws):
    """Send display spans not acknowledged in the last minute (the server ignores duplicates)."""
    with LOCK:
        due = [e for e in PLAYS['queue'] if time.time() - e['sent_at'] > 60][:200]
        for event in due:
            event['sent_at'] = time.time()
    for event in due:
        await ws.send(json.dumps({k: v for k, v in event.items() if k != 'sent_at'}))


def play_acknowledged(event_id):
    with LOCK:
        before = len(PLAYS['queue'])
        PLAYS['queue'] = [e for e in PLAYS['queue'] if e['event_id'] != event_id]
        if len(PLAYS['queue']) != before:
            save_plays()


async def heartbeat(ws):
    while True:
        art = current_artwork()
        await ws.send(json.dumps({"type": "heartbeat", "lan_ip": local_ip(), "firmware": VERSION,'capabilities':CAPABILITIES, "current_artwork_id": art["id"] if art else None,
                                  "settings_version": STATE.get('settings_version', 0)}))
        await flush_plays(ws)
        with LOCK:
            current_bucket = int((time.time() + SERVER_OFFSET) // 10)
            completed = [(key, BILLING_SAMPLES.pop(key)) for key in list(BILLING_SAMPLES) if key[2] < current_bucket]
        for (command_id, artwork_id, bucket), observed in completed:
            if bucket >= current_bucket - 2 and len(observed) >= 8:
                await ws.send(json.dumps({'type': 'billing_tick', 'command_id': command_id, 'artwork_id': artwork_id, 'bucket': bucket}))
        await asyncio.sleep(10)


def apply_settings(message, settings_file):
    """Keep the display settings the server sent. Unknown keys are ignored, missing ones fall back to the defaults."""
    received = message.get('settings')
    if not isinstance(received, dict) or type(message.get('version')) is not int:
        return
    clean = {key: received[key] for key in DEFAULT_SETTINGS if key in received}
    with LOCK:
        STATE['settings'], STATE['settings_version'] = clean, message['version']
    try:
        atomic_json(settings_file, {'version': message['version'], 'settings': clean})
    except OSError as exc:
        print(f"[SETTINGS] not saved: {exc}", flush=True)
    print(f"[SETTINGS] version {message['version']}", flush=True)


def load_settings(settings_file):
    try:
        saved = json.loads(settings_file.read_text()) if settings_file.exists() else None
    except (OSError, ValueError):
        saved = None
    if isinstance(saved, dict) and isinstance(saved.get('settings'), dict) and type(saved.get('version')) is int:
        STATE['settings'], STATE['settings_version'] = saved['settings'], saved['version']


async def apply_manifest(ws,message,artworks,manifest_file):
    activate_at=message.get('activate_at',time.time()+SERVER_OFFSET)
    await asyncio.sleep(max(0,min(10,activate_at-time.time()-SERVER_OFFSET)))
    manifest={'command_id':message['command_id'],'artworks':artworks,'matte_style':message['matte_style'],'interval_seconds':message['interval_seconds'],
              'started_at':activate_at,'fit':message.get('fit','contain'),'deployment_id':message.get('deployment_id'),'prepared_deployment_id':None,
              'access_until':message.get('access_until'),'billing_tick':message.get('billing_tick')}
    try:
        atomic_json(manifest_file,manifest)
    except OSError as exc:
        await ws.send(json.dumps({'type':'ack','command_id':message['command_id'],'status':'failed','error':str(exc)}))
        return
    with LOCK:
        STATE.update(manifest);STATE['pair_code']=None
    await ws.send(json.dumps({'type':'ack','command_id':message['command_id'],'status':'applied'}))
    print(f"[APPLIED] {message['command_id']}: {len(artworks)} cached artwork(s)",flush=True)
    prepared_file = manifest_file.with_name('prepared.json')
    try:
        prepared = json.loads(prepared_file.read_text()) if prepared_file.exists() else None
        removed = prune_cache(manifest_file.parent / 'cache', cache_names(manifest, prepared))
        if removed:
            print(f"[CACHE] pruned {removed} file(s)", flush=True)
    except (OSError, ValueError) as exc:
        print(f"[CACHE] prune skipped: {exc}", flush=True)


async def run(args, runtime):
    global SERVER_OFFSET
    credentials_file, manifest_file = runtime / "credentials.json", runtime / "manifest.json"
    cache_dir = runtime / "cache"
    cache_dir.mkdir(parents=True, exist_ok=True)
    credentials = json.loads(credentials_file.read_text()) if credentials_file.exists() else None
    if credentials and credentials.get("api_url") != args.api:
        raise SystemExit("API differs from stored credentials; use a different --runtime directory")
    with LOCK:
        STATE.update({"device_id": args.sn, "connected": False})
        if manifest_file.exists():
            STATE.update(json.loads(manifest_file.read_text()))
        load_settings(runtime / 'settings.json')
        PLAYS['file'] = runtime / 'plays.json'
        try:
            PLAYS['queue'] = [{**e, 'sent_at': 0} for e in json.loads(PLAYS['file'].read_text())] if PLAYS['file'].exists() else []
        except (OSError, ValueError):
            PLAYS['queue'] = []
    threading.Thread(target=play_sampler, daemon=True).start()
    server = ThreadingHTTPServer((args.host, args.port), PlayerHandler)
    server.cache_dir = cache_dir
    threading.Thread(target=server.serve_forever, daemon=True).start()
    print(f"[PLAYER] http://{args.host}:{args.port} (offline cache enabled)", flush=True)
    zc = None
    if args.mdns:
        from zeroconf import ServiceInfo, Zeroconf
        info = ServiceInfo("_artframe._tcp.local.", f"{args.sn}._artframe._tcp.local.", addresses=[socket.inet_aton(local_ip())], port=args.port,
                           properties={"sn": args.sn, "model": "DIY-15.6", "version": "1"})
        try:
            zc = Zeroconf()
            await asyncio.to_thread(zc.register_service, info)
            print("[mDNS] Registered; no pairing secret in TXT records", flush=True)
        except OSError as exc:
            print(f"[mDNS] Unavailable, cloud pairing remains available: {exc}", flush=True)
    delay = 1
    cancelled_deployments=set()
    try:
        while True:
            try:
                if credentials is None:
                    credentials = await asyncio.to_thread(request_json, args.api + "/api/devices/register", {"device_sn": args.sn, "aspect": args.aspect}, {"X-Bootstrap-Token": os.getenv("ARTFRAME_BOOTSTRAP_TOKEN", "artframe-local-demo")})
                    credentials["api_url"] = args.api
                    atomic_json(credentials_file, credentials)
                    os.chmod(credentials_file, 0o600)
                headers = {"Authorization": "Bearer " + credentials["device_token"]}
                try:
                    pair = await asyncio.to_thread(request_json, args.api + f"/api/devices/{args.sn}/pairing", {}, headers)
                    with LOCK:
                        STATE.update({"pair_code": pair["pair_code"], "pair_expires": time.time() + pair["expires_in"]})
                    print(f"[PAIR] {pair['pair_code']} (valid 10 min)", flush=True)
                except HTTPError as exc:
                    if exc.code != 409:
                        raise
                    with LOCK:
                        STATE["pair_code"] = None
                ws_url = args.api.replace("https://", "wss://", 1).replace("http://", "ws://", 1) + f"/ws/device/{args.sn}"
                async with websockets.connect(ws_url, additional_headers=headers, max_size=1024 * 1024, ping_interval=15) as ws:
                    print("[WS] Connected", flush=True)
                    with LOCK:
                        STATE["connected"] = True
                    delay = 1
                    heart = asyncio.create_task(heartbeat(ws))
                    activation=None
                    activation_message={}
                    try:
                        async for raw in ws:
                            message = json.loads(raw)
                            if message.get('type') == 'playback_ack':
                                play_acknowledged(message.get('event_id'))
                                continue
                            if message.get("type") == "heartbeat_ack":
                                SERVER_OFFSET=message['server_time']-time.time()
                                # Paired (the owner entered the code): stop showing it at once.
                                if message.get("paired") and STATE.get("pair_code"):
                                    with LOCK:
                                        STATE["pair_code"] = None
                                    print("[PAIR] paired", flush=True)
                                    continue
                                # Refresh expired pairing codes while an unbound device waits.
                                if STATE.get("pair_code") and STATE.get("pair_expires", 0) < time.time():
                                    try:
                                        pair = await asyncio.to_thread(request_json, args.api + f"/api/devices/{args.sn}/pairing", {}, headers)
                                        STATE.update({"pair_code": pair["pair_code"], "pair_expires": time.time() + pair["expires_in"]})
                                        print(f"[PAIR] {pair['pair_code']} (renewed)", flush=True)
                                    except HTTPError as exc:
                                        if exc.code != 409:
                                            raise
                                        STATE["pair_code"] = None
                                continue
                            if message.get('action') == 'SETTINGS':
                                apply_settings(message, runtime / 'settings.json')
                                continue
                            if message.get('action')=='CANCEL_SCENE':
                                cancelled_deployments.add(message['deployment_id'])
                                if len(cancelled_deployments)>100:
                                    cancelled_deployments.pop()
                                if activation and activation_message.get('deployment_id')==message['deployment_id']:
                                    activation.cancel()
                                if STATE.get('prepared_deployment_id')==message['deployment_id']:
                                    STATE['prepared_deployment_id']=None
                                continue
                            if message.get('action') == 'UNPAIRED':
                                if activation and not activation.done():
                                    activation.cancel()
                                cancelled_deployments.clear()
                                await asyncio.to_thread(wipe, runtime, cache_dir)
                                print("[UNPAIRED] screen and cache cleared", flush=True)
                                try:
                                    pair = await asyncio.to_thread(request_json, args.api + f"/api/devices/{args.sn}/pairing", {}, headers)
                                    with LOCK:
                                        STATE.update({"pair_code": pair["pair_code"], "pair_expires": time.time() + pair["expires_in"]})
                                    print(f"[PAIR] {pair['pair_code']} (valid 10 min)", flush=True)
                                except HTTPError as exc:
                                    print(f"[PAIR] renewal failed: {exc.code}", flush=True)
                                continue
                            if message.get("action") != "DISPLAY_PLAYLIST":
                                continue
                            if message.get('deployment_id') in cancelled_deployments:
                                continue
                            command_id = message["command_id"]
                            if STATE.get("command_id") == command_id:
                                await ws.send(json.dumps({"type": "ack", "command_id": command_id, "status": "applied"}))
                                continue
                            if activation and not activation.done():
                                if activation_message.get('command_id')==command_id:
                                    continue
                                activation.cancel()
                            try:
                                artworks = await asyncio.to_thread(download_manifest, message, args.api, cache_dir, media_headers(credentials, args.sn))
                                if message.get('phase')=='prepare':
                                    atomic_json(runtime/'prepared.json',{'command_id':command_id,'message':message,'artworks':artworks})
                                    STATE['prepared_deployment_id']=message['deployment_id']
                                    await ws.send(json.dumps({'type':'ack','command_id':command_id,'status':'prepared'}))
                                    continue
                                if message.get('phase')=='activate':
                                    activation_message=message
                                    activation=asyncio.create_task(apply_manifest(ws,message,artworks,manifest_file))
                                else:
                                    await apply_manifest(ws,message,artworks,manifest_file)
                            except (OSError, ValueError, KeyError) as exc:
                                await ws.send(json.dumps({"type": "ack", "command_id": command_id, "status": "failed", "error": str(exc)}))
                    finally:
                        if activation:
                            activation.cancel()
                            try:await activation
                            except (asyncio.CancelledError,OSError,websockets.exceptions.WebSocketException):pass
                        heart.cancel()
                        try:
                            await heart
                        except asyncio.CancelledError:
                            pass
            except (OSError, ValueError, websockets.exceptions.WebSocketException) as exc:
                print(f"[RETRY] {type(exc).__name__}: {exc}; retry in {delay}s", flush=True)
                await asyncio.sleep(delay)
                delay = min(delay * 2, 30)
            finally:
                with LOCK:
                    STATE["connected"] = False
    finally:
        server.shutdown()
        if zc:
            await asyncio.to_thread(zc.unregister_all_services)
            await asyncio.to_thread(zc.close)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--api", default=os.getenv("ARTFRAME_API", "http://127.0.0.1:8000"))
    parser.add_argument("--sn", default=os.getenv("ARTFRAME_DEVICE_SN", "AF-156-001"))
    parser.add_argument("--aspect", default=os.getenv("ARTFRAME_ASPECT", "16:9"), choices=["16:9", "4:3", "3:2", "1:1"],
                        help="The screen's proportions (long side : short side), told to the platform when the frame registers")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8080)
    parser.add_argument("--runtime", type=Path, default=None)
    parser.add_argument("--mdns", action="store_true", help="Use --host 0.0.0.0 for reachable LAN discovery")
    args = parser.parse_args()
    if not all(c.isalnum() or c == "-" for c in args.sn) or not 3 <= len(args.sn) <= 64:
        parser.error("invalid device serial")
    runtime = args.runtime or ROOT / ".runtime" / args.sn
    runtime.mkdir(parents=True, exist_ok=True)
    try:
        asyncio.run(run(args, runtime))
    except KeyboardInterrupt:
        pass
