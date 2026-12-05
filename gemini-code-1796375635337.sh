# 给 device-agent 补一个 websockets 库
apps/device-agent/.venv/bin/pip install --quiet websockets

# 1. 替换后端为 WebSocket 推屏
cat << 'EOF' > apps/api/app/main.py
import json
from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

app = FastAPI(title="ArtFrame Phase 1 API (No-Docker)")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

CONNECTED_DEVICES: dict[str, WebSocket] = {}

DEVICES_DB = {
    "AF-156-001": {
        "id": "AF-156-001", "name": "客厅 15.6寸 胡桃木框", "pair_code": "884210",
        "lan_ip": "192.168.1.108", "is_bound": False, "is_online": True, "orientation": "landscape",
    }
}

ARTWORKS_DB = [
    {"id": "art_01", "title_zh": "赛博山水·霓虹", "title_en": "Cyber Shanshui", "category": "avant_garde", "image_url": "https://images.unsplash.com/photo-1579783902614-a3fb3927b6a5?w=1200"},
    {"id": "art_02", "title_zh": "宋韵青绿千里", "title_en": "Song Dynasty Landscape", "category": "guofeng", "image_url": "https://images.unsplash.com/photo-1578301978693-85fa9c0320b9?w=1200"},
    {"id": "art_03", "title_zh": "明代青花瓷瓶", "title_en": "Ming Blue & White Vase", "category": "antiques", "image_url": "https://images.unsplash.com/photo-1610701596007-11502861dcfa?w=1200"},
    {"id": "art_04", "title_zh": "森系奇遇插画", "title_en": "Forest Whimsy", "category": "illustration", "image_url": "https://images.unsplash.com/photo-1513364776144-60967b0f800f?w=1200"},
]

class PairRequest(BaseModel):
    pair_code: str
    device_name: str

class PushRequest(BaseModel):
    device_id: str
    artwork_id: str
    matte_style: str = "gallery_white"

@app.websocket("/ws/device/{device_id}")
async def device_ws(websocket: WebSocket, device_id: str):
    await websocket.accept()
    CONNECTED_DEVICES[device_id] = websocket
    try:
        while True:
            await websocket.receive_text()
    except WebSocketDisconnect:
        CONNECTED_DEVICES.pop(device_id, None)

@app.get("/api/devices")
def list_devices():
    return list(DEVICES_DB.values())

@app.post("/api/devices/pair")
def pair_device(req: PairRequest):
    for dev in DEVICES_DB.values():
        if dev["pair_code"] == req.pair_code:
            dev["is_bound"] = True
            dev["name"] = req.device_name
            return {"status": "bound", "device": dev}
    raise HTTPException(status_code=404, detail="Invalid pairing code")

@app.get("/api/artworks")
def list_artworks(category: str | None = None):
    if category and category != "all":
        return [a for a in ARTWORKS_DB if a["category"] == category]
    return ARTWORKS_DB

@app.post("/api/devices/push")
async def push_artwork_to_device(req: PushRequest):
    artwork = next((a for a in ARTWORKS_DB if a["id"] == req.artwork_id), None)
    if not artwork:
        raise HTTPException(status_code=404, detail="Artwork not found")
    payload = {
        "action": "DISPLAY_ARTWORK",
        "artwork_id": artwork["id"],
        "image_url": artwork["image_url"],
        "matte_style": req.matte_style,
    }
    ws = CONNECTED_DEVICES.get(req.device_id)
    if ws:
        await ws.send_text(json.dumps(payload))
        return {"status": "pushed", "transport": "websocket"}
    return {"status": "queued (device offline)"}
EOF

# 2. 替换模拟相框端为 WebSocket 客户端
cat << 'EOF' > apps/device-agent/agent.py
import asyncio
import json
import socket
import websockets
from zeroconf import ServiceInfo, Zeroconf

DEVICE_SN = "AF-156-001"
PAIR_CODE = "884210"
WS_URL = f"ws://localhost:8000/ws/device/{DEVICE_SN}"

def get_local_ip():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("8.8.8.8", 80))
        return s.getsockname()[0]
    finally:
        s.close()

async def listen():
    local_ip = get_local_ip()
    info = ServiceInfo(
        "_artframe._tcp.local.",
        f"{DEVICE_SN}._artframe._tcp.local.",
        addresses=[socket.inet_aton(local_ip)],
        port=8080,
        properties={"sn": DEVICE_SN, "pair_code": PAIR_CODE},
    )
    zc = Zeroconf()
    zc.register_service(info)
    print(f"[mDNS] Broadcasting {DEVICE_SN} at {local_ip} (Pair Code: {PAIR_CODE})")

    try:
        async with websockets.connect(WS_URL) as ws:
            print(f"[WS] Connected to {WS_URL}, waiting for push...")
            async for msg in ws:
                print(f"\n[Display Engine] Received -> {json.loads(msg)}\n")
    finally:
        zc.unregister_service(info)
        zc.close()

if __name__ == "__main__":
    asyncio.run(listen())
EOF