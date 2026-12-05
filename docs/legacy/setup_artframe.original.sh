#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="/Volumes/mac/Users/mac/Repos/artframe-platform"

echo "==> Creating project at: $ROOT_DIR"
mkdir -p "$ROOT_DIR/apps/api/app" "$ROOT_DIR/apps/device-agent"
cd "$ROOT_DIR"

# ---------------------------------------------------------
# 1. Infrastructure: docker-compose.yml
# ---------------------------------------------------------
cat << 'EOF' > docker-compose.yml
services:
  postgres:
    image: postgres:16-alpine
    environment:
      POSTGRES_USER: artframe
      POSTGRES_PASSWORD: artframe_dev_password
      POSTGRES_DB: artframe_db
    ports:
      - "5432:5432"

  redis:
    image: redis:7-alpine
    ports:
      - "6379:6379"

  emqx:
    image: emqx/emqx:5.7
    ports:
      - "1883:1883"
      - "8083:8083"
      - "18083:18083"
EOF

# ---------------------------------------------------------
# 2. Backend API: FastAPI + MQTT
# ---------------------------------------------------------
cat << 'EOF' > apps/api/requirements.txt
fastapi
uvicorn
sqlalchemy
paho-mqtt
pydantic
EOF

cat << 'EOF' > apps/api/app/main.py
import json
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
import paho.mqtt.client as mqtt

app = FastAPI(title="ArtFrame Phase 1 API")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

mqtt_client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
mqtt_client.connect("localhost", 1883, 60)
mqtt_client.loop_start()

DEVICES_DB = {
    "AF-156-001": {
        "id": "AF-156-001",
        "name": "客厅 15.6寸 胡桃木框",
        "pair_code": "884210",
        "lan_ip": "192.168.1.108",
        "is_bound": False,
        "is_online": True,
        "orientation": "landscape",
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
def push_artwork_to_device(req: PushRequest):
    artwork = next((a for a in ARTWORKS_DB if a["id"] == req.artwork_id), None)
    if not artwork:
        raise HTTPException(status_code=404, detail="Artwork not found")
    topic = f"artframe/{req.device_id}/cmd/display"
    payload = json.dumps({
        "action": "DISPLAY_ARTWORK",
        "artwork_id": artwork["id"],
        "image_url": artwork["image_url"],
        "matte_style": req.matte_style,
    })
    mqtt_client.publish(topic, payload, qos=1)
    return {"status": "pushed", "topic": topic}
EOF

echo "==> Setting up Python venv for API..."
python3 -m venv apps/api/.venv
apps/api/.venv/bin/pip install --quiet -r apps/api/requirements.txt

# ---------------------------------------------------------
# 3. Device Agent: mDNS + MQTT
# ---------------------------------------------------------
cat << 'EOF' > apps/device-agent/requirements.txt
zeroconf
paho-mqtt
EOF

cat << 'EOF' > apps/device-agent/agent.py
import socket
import json
from zeroconf import ServiceInfo, Zeroconf
import paho.mqtt.client as mqtt

DEVICE_SN = "AF-156-001"
PAIR_CODE = "884210"
MQTT_BROKER = "localhost"

def get_local_ip():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("8.8.8.8", 80))
        return s.getsockname()[0]
    finally:
        s.close()

def start_mdns_broadcast():
    local_ip = get_local_ip()
    info = ServiceInfo(
        "_artframe._tcp.local.",
        f"{DEVICE_SN}._artframe._tcp.local.",
        addresses=[socket.inet_aton(local_ip)],
        port=8080,
        properties={"sn": DEVICE_SN, "pair_code": PAIR_CODE, "model": "ArtFrame-15.6-4K"},
    )
    zeroconf = Zeroconf()
    zeroconf.register_service(info)
    print(f"[mDNS] Broadcasting {DEVICE_SN} at {local_ip} (Pair Code: {PAIR_CODE})")
    return zeroconf, info

def on_message(client, userdata, msg):
    payload = json.loads(msg.payload.decode())
    print(f"\n[Display Engine] Received -> {payload}\n")

if __name__ == "__main__":
    zc, info = start_mdns_broadcast()
    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
    client.on_message = on_message
    client.connect(MQTT_BROKER, 1883, 60)
    client.subscribe(f"artframe/{DEVICE_SN}/cmd/display", qos=1)
    print(f"[MQTT] Listening on artframe/{DEVICE_SN}/cmd/display ...")
    try:
        client.loop_forever()
    except KeyboardInterrupt:
        zc.unregister_service(info)
        zc.close()
EOF

echo "==> Setting up Python venv for Device Agent..."
python3 -m venv apps/device-agent/.venv
apps/device-agent/.venv/bin/pip install --quiet -r apps/device-agent/requirements.txt

# ---------------------------------------------------------
# 4. Web Console: Next.js + Tailwind + next-intl
# ---------------------------------------------------------
echo "==> Initializing Next.js Web Console..."
cd "$ROOT_DIR/apps"
if [ ! -d "web" ]; then
  npx create-next-app@latest web --ts --tailwind --eslint --app --src-dir --import-alias "@/*" --yes
fi

cd "$ROOT_DIR/apps/web"
npm install next-intl

mkdir -p messages src/i18n "src/app/[locale]"

cat << 'EOF' > messages/zh.json
{
  "title": "ArtFrame 数字画框控制台",
  "devices": "我的设备",
  "pairDevice": "配对新画框",
  "pairPlaceholder": "输入屏幕上的 6 位配对码",
  "pushSuccess": "已推送到画框",
  "categories": {
    "all": "全部作品",
    "avant_garde": "青年先锋艺术",
    "illustration": "插画",
    "photography": "摄影",
    "guofeng": "国风",
    "kids_doodle": "儿童涂鸦",
    "antiques": "古玩"
  }
}
EOF

cat << 'EOF' > messages/en.json
{
  "title": "ArtFrame Console",
  "devices": "My Frames",
  "pairDevice": "Pair New Frame",
  "pairPlaceholder": "Enter 6-digit code on screen",
  "pushSuccess": "Pushed to Frame",
  "categories": {
    "all": "All",
    "avant_garde": "Avant-Garde",
    "illustration": "Illustration",
    "photography": "Photography",
    "guofeng": "Chinese Style",
    "kids_doodle": "Kids Doodle",
    "antiques": "Antiques"
  }
}
EOF

cat << 'EOF' > next.config.ts
import createNextIntlPlugin from 'next-intl/plugin';
import type { NextConfig } from 'next';

const withNextIntl = createNextIntlPlugin('./src/i18n/request.ts');
const nextConfig: NextConfig = {};

export default withNextIntl(nextConfig);
EOF

cat << 'EOF' > src/i18n/request.ts
import { getRequestConfig } from 'next-intl/server';

const locales = ['zh', 'en'];

export default getRequestConfig(async ({ requestLocale }) => {
  let locale = await requestLocale;
  if (!locale || !locales.includes(locale)) {
    locale = 'zh';
  }
  return {
    locale,
    messages: (await import(`../../messages/${locale}.json`)).default
  };
});
EOF

cat << 'EOF' > src/middleware.ts
import createMiddleware from 'next-intl/middleware';

export default createMiddleware({
  locales: ['zh', 'en'],
  defaultLocale: 'zh'
});

export const config = {
  matcher: ['/', '/(zh|en)/:path*']
};
EOF

cat << 'EOF' > "src/app/[locale]/layout.tsx"
import { NextIntlClientProvider } from 'next-intl';
import { getMessages } from 'next-intl/server';
import '../globals.css';

export default async function LocaleLayout({
  children,
  params
}: {
  children: React.ReactNode;
  params: Promise<{ locale: string }>;
}) {
  const { locale } = await params;
  const messages = await getMessages();

  return (
    <html lang={locale}>
      <body>
        <NextIntlClientProvider messages={messages}>
          {children}
        </NextIntlClientProvider>
      </body>
    </html>
  );
}
EOF

cat << 'EOF' > "src/app/[locale]/page.tsx"
"use client";
import { useEffect, useState } from "react";
import { useTranslations, useLocale } from "next-intl";
import Link from "next/link";

const CATEGORIES = ["all", "avant_garde", "illustration", "photography", "guofeng", "kids_doodle", "antiques"];

export default function DashboardPage() {
  const t = useTranslations();
  const locale = useLocale();
  const [devices, setDevices] = useState<any[]>([]);
  const [artworks, setArtworks] = useState<any[]>([]);
  const [activeCat, setActiveCat] = useState("all");
  const [selectedDevice, setSelectedDevice] = useState("AF-156-001");
  const [pairCode, setPairCode] = useState("");

  useEffect(() => {
    fetch("http://localhost:8000/api/devices").then(r => r.json()).then(setDevices);
  }, []);

  useEffect(() => {
    fetch(`http://localhost:8000/api/artworks?category=${activeCat}`).then(r => r.json()).then(setArtworks);
  }, [activeCat]);

  const handlePair = async () => {
    await fetch("http://localhost:8000/api/devices/pair", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ pair_code: pairCode, device_name: "新绑定画框" }),
    });
    const updated = await fetch("http://localhost:8000/api/devices").then(r => r.json());
    setDevices(updated);
    setPairCode("");
  };

  const handlePush = async (artworkId: string) => {
    await fetch("http://localhost:8000/api/devices/push", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ device_id: selectedDevice, artwork_id: artworkId }),
    });
    alert(t("pushSuccess"));
  };

  return (
    <div className="min-h-screen bg-neutral-50 p-8 text-neutral-900">
      <header className="mb-8 flex items-center justify-between border-b pb-4">
        <h1 className="text-2xl font-semibold">{t("title")}</h1>
        <div className="flex gap-3">
          <Link href="/zh" className={`px-3 py-1 rounded ${locale === "zh" ? "bg-black text-white" : "bg-neutral-200"}`}>中文</Link>
          <Link href="/en" className={`px-3 py-1 rounded ${locale === "en" ? "bg-black text-white" : "bg-neutral-200"}`}>EN</Link>
        </div>
      </header>

      <section className="mb-8 rounded-xl bg-white p-5 shadow-sm">
        <div className="flex flex-wrap items-center justify-between gap-4">
          <div className="flex items-center gap-3">
            <span className="font-medium">{t("devices")}:</span>
            {devices.map(d => (
              <button
                key={d.id}
                onClick={() => setSelectedDevice(d.id)}
                className={`rounded-lg border px-3 py-1.5 text-sm ${selectedDevice === d.id ? "border-black bg-neutral-900 text-white" : "bg-neutral-100"}`}
              >
                {d.name} ({d.lan_ip}) {d.is_online ? "🟢" : "⚪"}
              </button>
            ))}
          </div>
          <div className="flex gap-2">
            <input
              value={pairCode}
              onChange={e => setPairCode(e.target.value)}
              placeholder={t("pairPlaceholder")}
              className="rounded-lg border px-3 py-1.5 text-sm"
            />
            <button onClick={handlePair} className="rounded-lg bg-black px-4 py-1.5 text-sm text-white">
              {t("pairDevice")}
            </button>
          </div>
        </div>
      </section>

      <div className="mb-6 flex flex-wrap gap-2">
        {CATEGORIES.map(cat => (
          <button
            key={cat}
            onClick={() => setActiveCat(cat)}
            className={`rounded-full px-4 py-1.5 text-sm ${activeCat === cat ? "bg-black text-white" : "bg-white border text-neutral-700"}`}
          >
            {t(`categories.${cat}`)}
          </button>
        ))}
      </div>

      <div className="grid grid-cols-1 gap-6 sm:grid-cols-2 md:grid-cols-4">
        {artworks.map(art => (
          <div key={art.id} className="overflow-hidden rounded-xl bg-white shadow-sm border">
            <img src={art.image_url} alt={art.title_zh} className="h-48 w-full object-cover" />
            <div className="p-4 flex items-center justify-between">
              <span className="font-medium text-sm">{locale === "zh" ? art.title_zh : art.title_en}</span>
              <button
                onClick={() => handlePush(art.id)}
                className="rounded-md bg-neutral-900 px-3 py-1 text-xs text-white hover:bg-neutral-700"
              >
                Push
              </button>
            </div>
          </div>
        ))}
      </div>
    </div>
  );
}
EOF

echo ""
echo "=========================================================="
echo "Setup complete at: $ROOT_DIR"
echo "Run the following in separate terminal tabs:"
echo "  1) Infra:  cd $ROOT_DIR && docker compose up -d"
echo "  2) API:    cd $ROOT_DIR/apps/api && .venv/bin/uvicorn app.main:app --reload --port 8000"
echo "  3) Agent:  cd $ROOT_DIR/apps/device-agent && .venv/bin/python agent.py"
echo "  4) Web UI: cd $ROOT_DIR/apps/web && npm run dev"
echo "Then open http://localhost:3000/zh or http://localhost:3000/en"
echo "=========================================================="