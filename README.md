# ArtFrame 数字相框 MVP

可在本机运行的数字相框平台：Next.js 中英双语后台、FastAPI、SQLite 持久化、WebSocket 设备接入和带离线缓存的浏览器相框。现已支持图片上传、作品编辑与收藏、图文创作、持久播放列表和设备批量操作。无需 Docker。

本轮新增功能、媒体限制和体验路径见 [Web 平台迭代说明](docs/web-platform-update.md)。

新增 [多屏编排](http://127.0.0.1:3000/zh?view=walls)：独立屏幕编组、逐屏图片/视频/列表映射、长图切片拼接、边框间距补偿和全组缓存后协调切换。详见 [多屏与视频说明](docs/screen-walls.md)。

[Phase 2 创作工坊](http://127.0.0.1:3000/zh?view=editor)支持保存和重新打开可编辑项目、撤销重做及高清导出。AI 图生图、文生图和扩图的服务端配置见[创作工坊说明](docs/phase-2-studio.md)。

[Phase 3 版权与收益](http://127.0.0.1:3000/zh?view=rights)可使用测试积分体验订阅、播放计量、分佣和展示许可。见[交易沙盒说明](docs/phase-3-commerce.md)。

## 快速启动

要求 Node.js **22+**、Python **3.9+**、npm 和可访问包源的网络。当前电脑默认 Node 9；启动脚本会优先查找可用的 Node 22+，也可设置 `ARTFRAME_NODE=/absolute/path/to/node`。

```bash
cd /Volumes/mac/Users/mac/Repos/artframe-platform
bash scripts/setup.sh
python3 scripts/dev.py
```

依赖和生产构建已在本次工作中安装/生成，当前目录后续可直接执行第二条启动命令 `python3 scripts/dev.py`。日常改页面使用 `python3 scripts/dev.py --dev`；源码更改后，生产启动前先执行 `npm --prefix apps/web run build`（确保当前终端 Node 22+）。

- 中文后台：[http://127.0.0.1:3000/zh](http://127.0.0.1:3000/zh)
- English：[http://127.0.0.1:3000/en](http://127.0.0.1:3000/en)
- 模拟相框：[1 号](http://127.0.0.1:8080)。其余播放器地址见启动日志，端口从 8081 起分配并跳过已占用端口。
- API 文档：[http://127.0.0.1:8000/docs](http://127.0.0.1:8000/docs)

默认启动四台模拟相框。用 `--agents 1` 启动单屏，或用 `--no-agent` 只启动后台与 API。首次运行时，在各播放器查看独立配对码并绑定。随后重启会复用各自的设备身份和缓存。

按 Ctrl-C 或运行 `python3 scripts/dev.py --stop` 可关闭本次启动的全部服务。后台与 API 使用 3000、8000，首台模拟相框使用 8080。数据库和各进程日志位于 `.runtime`。

`setup_artframe.sh` 已改成安全安装入口，调用 `scripts/setup.sh`，不会再覆盖源文件。原生成脚本备份在 `docs/legacy/setup_artframe.original.sh`；`gemini-code-1796375635337.sh` 也是历史覆盖脚本，**不要再执行**，否则会覆盖修复后的 API 和 agent。

## 演示操作

1. 打开模拟相框，读取 6 位配对码。它在设备注册后生成，10 分钟有效，过期自动刷新。旧的固定码 `884210` 已不再使用。
2. 在后台点“配对新画框”，填代码与名称；设备在线不代表已经绑定，绑定后才允许推送。
3. 在作品库选目标画框、卡纸，点“推送作品”；在“最近推送”观察 `queued → sent → applied`。
4. 对多幅作品点加号，设置每幅 10–3600 秒，推送播放列表；模拟相框自动轮播。列表选择顺序就是播放顺序。
5. 设备管理可按名称、分组、在线状态筛选，多选已绑定设备后批量分组或推送保存的列表。分组目前是文字字段；定时排期尚未实现。
6. 作品库可上传单帧 JPG/PNG/WebP（最大 8 MiB、2400 万像素、最长边 8192）或 H.264 MP4（64 MiB、5 分钟以内），填写中英标题、署名、分类并确认使用权利；封面可打开详情编辑，收藏会持久保存。
7. 播放列表支持命名、上移/下移、保存、编辑和删除；从作品库“编排并保存”会带入所选作品、停留时间与卡纸设置。
8. 创作工坊可选本地或作品库图片，设置比例、模版、调色、裁切与文字。用「保存项目」保留可编辑设置，用「保存到作品库」发布成品，也可以导出 PNG 或保存并推屏。
9. 切换 EN，验证英文内容。预置七幅作品均为原创矢量演示素材，摄影/古玩/动态分类**不代表真实摄影、古董版权或视频内容**；个人上传与工坊成品会单独标记。
10. 在多屏编排中保存设备布局后，可以在作品库直接选择编组，将单张图片或图片列表分割并推送。设备管理的“打开模拟相框”会打开[在线屏幕总览](http://127.0.0.1:3000/zh?view=preview)，显示独立屏和组合后的编组。视频可送到单台相框，也可通过多屏场景逐屏配置。

“设备已接收”只证明素材缓存和 manifest 已应用，没有验证屏幕是否真的渲染，也没有验证观众观看。页面每 4 秒刷新设备与指令状态。

## 当前目录

```text
apps/api/app/main.py           API、SQLite 模型、指令状态机
apps/api/app/media.py          图片验证、重编码与元数据清理
apps/api/app/video.py          MP4 结构、编码标记与时长检查
apps/api/app/walls.py          屏幕布局、场景、切片与全组准备/激活
apps/api/tests/test_mvp.py     设备权限、配对、队列与持久化测试
apps/api/tests/test_web_management.py 上传、版本、列表与批量操作测试
apps/api/tests/test_screen_walls.py 多屏屏障、切片位置、版本与视频测试
apps/api/media/                无外网依赖的七幅 SVG 样例
apps/device-agent/agent.py     凭证、心跳、重连、缓存、ACK、可选 mDNS
apps/device-agent/player.html 本地 kiosk 播放器
apps/web/                     Next.js 16 / React / TypeScript / next-intl
scripts/setup.sh               可重复安装与构建
scripts/dev.py                 统一启动与服务监督
scripts/smoke.py               真实 HTTP/设备进程端到端验证
scripts/web_smoke.py           上传代理、持久列表、批量下发与 JPEG 播放验证
scripts/wall_smoke.py          两台真实 agent 的视频映射与长图切片验证
docs/solution.md               硬件、BOM、系统架构、四模块、核心模型
docs/tasks.md                  下一阶段任务与验收条件
docs/verification.md           本次验证结果及限制
```

## 关键接口与行为

| 接口 | 行为 |
|---|---|
| `GET /api/health` | DB 健康检查，标识本地单空间模式 |
| `POST /api/devices/register` | `X-Bootstrap-Token` 注册唯一 SN，返回设备 token 与初始配对码 |
| `POST /api/devices/{sn}/pairing` | 设备 Bearer token 认证，未绑定设备刷新配对码 |
| `POST /api/devices/pair` | `{pair_code, device_name}`，消耗未过期配对码 |
| `GET /api/devices` | 脱敏设备列表，不暴露 token 或配对码 |
| `PATCH /api/devices/{sn}` | 修改绑定设备名称、分组；orientation 当前仅元数据 |
| `GET /api/artworks?category=guofeng&q=` | 分类与名称搜索 |
| `POST /api/devices/push` | `{device_id, artwork_id, matte_style}` → HTTP 202 + 指令 ID |
| `POST /api/playlists/push` | `{device_id, artwork_ids, interval_seconds, matte_style}` |
| `GET /api/commands?device_id=` | 最近 30 条推送状态和尝试次数 |
| `GET /api/playback-events` | 幂等接收的非计费原始事件；当前 agent 不自动生成这些事件 |
| `WS /ws/device/{sn}` | Authorization Bearer 认证；heartbeat、ack、playback 消息 |

命令持久化后才发出；每 5 秒重试未确认命令，24 小时到期；新展示指令替代旧的排队/未确认指令。相框下载完整素材并原子保存 manifest 后 ACK，同一指令重试不会重新应用。服务端在重启后继续发送未完成命令。当前依赖单 API 进程的连接表，**不能启用多个 uvicorn worker**。

## 真实 DIY 设备

Pi OS 完成 Wi-Fi/网线配置后，把项目复制到 Pi，安装 `apps/device-agent/requirements.txt`，设置可达 API 地址。设备凭证与缓存位于 `.runtime/{SN}`，每个设备应使用独立 SN 和目录，不能复制其他设备的凭证。

```bash
python3 apps/device-agent/agent.py \
  --api https://your-api.example \
  --sn AF-156-002 \
  --host 0.0.0.0 --port 8080 --mdns
```

这是接入参数示例，**不是已部署的 API**。生产 HTTPS、用户鉴权和证书体系需要先按任务文档完成。局域网实验可使用实际可达的内网 API 地址；当前统一启动默认只监听本机，需自行在可信测试网络调整 API 监听地址，并明确其无用户登录的边界。

Pi 上用 Chromium kiosk 打开本机 `http://127.0.0.1:8080`，通过 HDMI 显示。本次只验证了桌面模拟设备；未连接真实显示屏、传感器或电子纸驱动。设备支持本 API 的 SVG 样例、JPEG 副本与 H.264 MP4、checksum 校验和缓存。多屏投放需使用 0.3.0 agent；电子纸位图适配仍待完成。

mDNS 是可选设备服务广播，默认本机模拟器不启用；广播不含密钥/配对码。浏览器不会直接扫描 mDNS，后台设备列表来自云端注册。BLE/AP 配网、本地发现助手、OTA 均未实现。

## 验证

```bash
apps/api/.venv/bin/python -m pytest apps/api/tests -q
npm --prefix apps/web run typecheck
npm --prefix apps/web run build
# 完整服务启动后运行；使用临时 QA 设备，不改变已有设备
apps/api/.venv/bin/python scripts/smoke.py
apps/api/.venv/bin/python scripts/web_smoke.py
```

smoke 检查需要本机端口访问权限，使用实际 API 和 agent，验证离线补发、缓存、轮播与进程重启；结束清理临时设备数据。测试环境不要并行执行多个 smoke 脚本。单元测试使用独立临时数据库，不覆盖演示数据。

## 功能边界

本机单工作空间，AI 可通过服务端密钥配置，交易使用测试积分。登录、租户隔离、真实支付、正式加密存储、定时排期和 MQTT 集群属于生产阶段。出厂引导凭证、上传文件和设备缓存按本地原型处理。`.env.example` 列出了可配置的进程环境变量。

现有 Docker Compose 不参与启动，也尚未验证；不把未经配置的 Redis/EMQX 直接开放到公网。详细方案与下一步见 [docs/solution.md](docs/solution.md) 和 [docs/tasks.md](docs/tasks.md)。
