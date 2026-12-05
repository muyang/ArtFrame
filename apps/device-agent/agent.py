"""DIY device: durable image cache, local kiosk, authenticated WS, optional mDNS."""
import argparse
import asyncio
import functools
import hashlib
import json
import os
import re
import math
import socket
import threading
import time
import uuid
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


def atomic_json(path, value):
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(value, ensure_ascii=False))
    os.replace(temp, path)


def request_json(url, data, headers):
    req = Request(url, data=json.dumps(data).encode(), headers={"Content-Type": "application/json", **headers})
    with urlopen(req, timeout=10) as response:
        return json.load(response)


def playback_position():
    with LOCK:
        until = STATE.get('access_until')
        if until is not None and time.time() + SERVER_OFFSET >= until:
            return None, 0
        items = STATE.get("artworks", [])
        if not items:
            return None,0
        durations=[max(1,float(a.get('duration_seconds') or 1)) if a.get('media_type')=='video' else STATE.get('interval_seconds',30) for a in items]
        elapsed=max(0,time.time()+SERVER_OFFSET-STATE.get('started_at',time.time()))%sum(durations)
        for artwork,duration in zip(items,durations):
            if elapsed<duration:
                return artwork,elapsed
            elapsed-=duration
        return items[0],0


def current_artwork():
    return playback_position()[0]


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


def download_manifest(message, api_url, cache_dir):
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
                with urlopen(api_url+relative,timeout=30) as response,temp.open('wb') as stream:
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


async def heartbeat(ws):
    while True:
        art = current_artwork()
        await ws.send(json.dumps({"type": "heartbeat", "lan_ip": local_ip(), "firmware": "0.3.0",'capabilities':['image','video','wall_v1','wall_svg_tiles','billing_v1'], "current_artwork_id": art["id"] if art else None}))
        with LOCK:
            current_bucket = int((time.time() + SERVER_OFFSET) // 10)
            completed = [(key, BILLING_SAMPLES.pop(key)) for key in list(BILLING_SAMPLES) if key[2] < current_bucket]
        for (command_id, artwork_id, bucket), observed in completed:
            if bucket >= current_bucket - 2 and len(observed) >= 8:
                await ws.send(json.dumps({'type': 'billing_tick', 'command_id': command_id, 'artwork_id': artwork_id, 'bucket': bucket}))
        await asyncio.sleep(10)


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
                    credentials = await asyncio.to_thread(request_json, args.api + "/api/devices/register", {"device_sn": args.sn}, {"X-Bootstrap-Token": os.getenv("ARTFRAME_BOOTSTRAP_TOKEN", "artframe-local-demo")})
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
                            if message.get("type") == "heartbeat_ack":
                                SERVER_OFFSET=message['server_time']-time.time()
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
                            if message.get('action')=='CANCEL_SCENE':
                                cancelled_deployments.add(message['deployment_id'])
                                if len(cancelled_deployments)>100:
                                    cancelled_deployments.pop()
                                if activation and activation_message.get('deployment_id')==message['deployment_id']:
                                    activation.cancel()
                                if STATE.get('prepared_deployment_id')==message['deployment_id']:
                                    STATE['prepared_deployment_id']=None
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
                                artworks = await asyncio.to_thread(download_manifest, message, args.api, cache_dir)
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
