# ArtFrame 数字相框平台（试点版 v0.9）

数字相框平台：Next.js 中英双语控制台、FastAPI、WebSocket 设备接入和带离线缓存的相框播放器。支持图片/视频上传、作品编辑与收藏、图文创作、播放列表、定时排期、多屏拼接和设备批量操作。

v0.4 从单机 MVP 升级为**可部署的试点版本**：

- 账号与登录、多工作区、四级角色（查看者/编辑者/管理员/所有者）、邀请与审计日志——见[安全模型](docs/security.md)；
- 数据按工作区隔离，私有媒体只对本工作区成员与其画框可见；管理员可解绑画框；
- PostgreSQL（生产）/ SQLite（开发）双数据库与版本化迁移，SQLite → PostgreSQL 导入工具；
- Docker Compose（PostgreSQL + API + 控制台 + Caddy 自动 HTTPS）、健康/就绪检查、Prometheus 指标、备份恢复脚本、CI；
- 画框 agent 0.4 与 Raspberry Pi 一键安装（systemd + 全屏 kiosk）——见[部署指南](docs/deployment.md)与[运维手册](docs/operations.md)。

v0.5 **前后端分离 + 四类用户门户**——见[门户与角色说明](docs/portals.md)：

- API 独立部署（独立域名、`/api/v1` 版本化、OpenAPI 契约 `apps/api/openapi.json`，控制台用其生成的 TypeScript 类型）；浏览器跨域调用 API，只允许配置的控制台来源（CORS + Cookie + CSRF 头）；
- 一个控制台、四个门户：**画框与收藏**（`/zh/owner`，家庭用户默认简洁模式，规模变大或管理员切换后显示全部功能）、**艺术家工作室**（`/zh/artist`，上传 → 提交审核 → 发布到共享目录）、**网站管理**（`/zh/admin`，审核队列、目录下架、用户停用与员工角色、工作区、平台审计）、**技术运维**（`/zh/ops`，就绪检查、全平台画框、指令失败与积压、定时异常）；
- 平台员工角色（`admin`、`ops`）独立于工作区角色；安装时创建的第一个账号自动获得两者。

v0.6 **面向实际使用的界面与网站管理后台**——见[门户与角色说明](docs/portals.md)：

- 画框所有者和艺术家改用网站式**顶部导航**和账号菜单，手机上收进菜单按钮。所有者首页增加三步入门、画框缩略图和最新作品；
- 网站管理和技术运维保留**后台侧栏**，按“内容 / 账号 / 运营 / 系统”分组；
- 网站管理补齐以下模块：
  - 工作台：待办、可点击的关键数字、近 14 天趋势；
  - 用户：创建账号、一次性设置/重设密码链接、会话与最近操作、退出所有设备；
  - 艺术家：查看作品与影响力，暂停或恢复投稿；
  - 工作区详情；
  - 站内公告；
  - 用户反馈（所有者和艺术家通过“帮助与反馈”提交，管理员回复）；
  - 站点设置（注册开关、客服邮箱，覆盖环境变量默认值）；
  - 审计日志 CSV 导出；
- 移除开发阶段的“路线图”页面；
- 网站根地址改为公开的**艺术星系首页**（三维星系中漂浮着首页展示的作品，可拖动环游、点击近看），登录和注册移到 `/zh/signin`。首页作品由网站管理员在“作品管理”中选择，只公开缩小的预览图；艺术家作品需本人授权后才能上首页。
- 艺术家门户新增**使用数据**（播放次数、展示时长、覆盖画框，按天/周/月，CSV 导出）、**收益**（他人画框展示按小时计版税、月度结算单、收款信息，管理员在“版税结算”标记付款）和**版权**（著作权信息、二次创作与首页推荐授权、可打印的作品证明、侵权举报）。画框（设备代理 0.5、浏览器画框）开始真实上报播放。

v0.7 **买家网站与内容管理后台分开**——见[网站与门户说明](docs/portals.md)：

- **买家网站**（本地 `:3000`）保持简单：首页（艺术星系）、**画框**（商品、价格、规格）、**艺术**、**帮助**，登录后进入“我的画框”。买家选好画框后填写收货信息提交订单（试点阶段**不在线收款**，团队电话确认），在“我的画框 › 订单”查看进度和快递单号，未确认前可以取消；
- **内容管理后台**（本地 `:3001`，`/zh/console`）：艺术家工作室、网站管理、技术运维。网站管理新增**商店**分组：**订单**（确认 → 填快递单号发货 → 送达、取消、内部备注、CSV）和**商品**（中英文名称、规格、价格、库存、外观，实时效果图）；
- 两个网站来自同一个构建（`ARTFRAME_SITE=store|console`），走错网站的页面自动跳到另一边；API 的后台接口（admin、ops、artist）只接受后台来源（`ARTFRAME_CONSOLE_ORIGINS`）；
- 部署增加第三个域名 `ARTFRAME_CONSOLE_DOMAIN`，见[部署指南](docs/deployment.md)。示例商品的价格是占位值。

v0.8 **网站编辑**——管理员在内容管理后台的“网站 › 网站编辑”中修改买家网站，见[网站与门户说明](docs/portals.md#网站编辑v08)：

- 页面由 15 种内容块组成（标题区、图文、图片组、在售画框、作品墙、步骤、常见问题、行动号召等），可添加、拖动排序、隐藏，还能新建页面（`/zh/p/about`）；
- 外观（预设风格、颜色、字体、圆角）、导航、右上角账户按钮的文字、页脚、顶部横幅，以及约 60 条按钮和提示文字都可以修改；
- 自动保存草稿，电脑/手机与中英文实时预览，发布后约 5 秒生效；保留历史版本，可恢复，也可回到内置默认设计；
- 右上角按钮不再从“登录”跳成“我的画框”，登录前也不再闪出“加载中”卡片。

v0.9 **网站面向画框所有者与艺术家**，见[网站与门户说明](docs/portals.md#网站先面向谁画框所有者与艺术家v09)：

- 右上角只对有画框的账户显示“我的画框”；没有画框的账户（例如只在后台登录的艺术家）点进去看到“登录「我的画框」”，可以换账户登录或设置新画框，不再显示“无权进入”；
- 新增“设置画框”（`/zh/setup`）：输入画框屏幕上的配对码，再登录或创建账户。关闭开放注册后，网站只对拿到画框的人开放；
- 新增“艺术家计划”页，艺术页说明作品来源（签约艺术家、ArtFrame 精选、你自己的照片）。

本机开发仍无需 Docker，按下方“快速启动”运行。

本轮新增功能、媒体限制和体验路径见 [Web 平台迭代说明](docs/web-platform-update.md)。

新增 [多屏编排](http://127.0.0.1:3000/zh/owner?view=walls)：独立屏幕编组、逐屏图片/视频/列表映射、长图切片拼接、边框间距补偿和全组缓存后协调切换。详见 [多屏与视频说明](docs/screen-walls.md)。

[Phase 2 创作工坊](http://127.0.0.1:3000/zh/owner?view=editor)支持保存和重新打开可编辑项目、撤销重做及高清导出。AI 图生图、文生图和扩图的服务端配置见[创作工坊说明](docs/phase-2-studio.md)。

[Phase 3 版权与收益](http://127.0.0.1:3000/zh/owner?view=rights)可使用测试积分体验订阅、播放计量、分佣和展示许可。见[交易沙盒说明](docs/phase-3-commerce.md)。

## 快速启动

要求 Node.js **22+**、Python **3.9+**、npm 和可访问包源的网络。当前电脑默认 Node 9；启动脚本会优先查找可用的 Node 22+，也可设置 `ARTFRAME_NODE=/absolute/path/to/node`。

```bash
cd /Volumes/mac/Users/mac/Repos/artframe-platform
bash scripts/setup.sh
python3 scripts/dev.py
```

也可以用安装脚本完成同样的事，并在后台启动、停止：

```bash
bash scripts/install.sh                                   # 检查 Python / Node，安装依赖并构建
bash scripts/install.sh start --host <本机地址> --demo     # 后台启动；--demo 创建四个测试账号
bash scripts/install.sh status --host <本机地址>
bash scripts/install.sh stop
```

这是开发模式（SQLite、HTTP），适合本机、内网或 Tailscale 试用。面向公网的部署使用 Docker：`bash deploy/install.sh`，见 [docs/deployment.md](docs/deployment.md)。

依赖和生产构建已在本次工作中安装/生成，当前目录后续可直接执行第二条启动命令 `python3 scripts/dev.py`。日常改页面使用 `python3 scripts/dev.py --dev`；源码更改后，生产启动前先执行 `npm --prefix apps/web run build`（确保当前终端 Node 22+）。

- **买家网站**：[首页](http://127.0.0.1:3000/zh) · [English](http://127.0.0.1:3000/en) · [画框](http://127.0.0.1:3000/zh/frames) · [艺术](http://127.0.0.1:3000/zh/art) · [帮助](http://127.0.0.1:3000/zh/help) · [登录 / 我的画框](http://127.0.0.1:3000/zh/signin)
- **内容管理后台**：[http://127.0.0.1:3001/zh/console](http://127.0.0.1:3001/zh/console)（[艺术家工作室](http://127.0.0.1:3001/zh/artist) · [网站管理](http://127.0.0.1:3001/zh/admin) · [技术运维](http://127.0.0.1:3001/zh/ops)）
- 模拟相框：[1 号](http://127.0.0.1:8080)。其余播放器地址见启动日志，端口从 8081 起分配并跳过已占用端口。
- API 文档：[http://127.0.0.1:8000/docs](http://127.0.0.1:8000/docs)（契约：`/openapi.json`）

`python3 scripts/dev.py --host <IP>`（例如 Tailscale 地址）让两个网站、API 和模拟相框在该地址上可访问：浏览器直接调用 `http://<IP>:8000` 的 API，买家网站为 `http://<IP>:3000`，内容管理后台为 `http://<IP>:3001`。`--dev`（热更新）只启动一个服务，同时提供两边的页面。其他电脑上的画框 agent 用 `--api http://<IP>:8000` 连接。`--proxy` 恢复旧的同源代理模式。

默认启动四台模拟相框。用 `--agents 1` 启动单屏，或用 `--no-agent` 只启动后台与 API。首次运行时，在各播放器查看独立配对码并绑定。随后重启会复用各自的设备身份和缓存。

按 Ctrl-C 或运行 `python3 scripts/dev.py --stop` 可关闭本次启动的全部服务。买家网站、内容管理后台与 API 使用 3000、3001、8000，首台模拟相框使用 8080。数据库和各进程日志位于 `.runtime`。

`setup_artframe.sh` 已改成安全安装入口，调用 `scripts/setup.sh`，不会再覆盖源文件。原生成脚本备份在 `docs/legacy/setup_artframe.original.sh`；`gemini-code-1796375635337.sh` 也是历史覆盖脚本，**不要再执行**，否则会覆盖修复后的 API 和 agent。

## 演示操作

0. 首次打开后台会显示“初始化 ArtFrame”：创建所有者账号与工作区（开发模式无需 setup token）。已有的 MVP 数据（画框、作品、列表、排期）会归入这个工作区。之后可在“团队”页邀请成员、调整角色、查看审计日志；开发模式下也可在登录页“创建新的工作区”来体验多租户隔离。
1. 打开模拟相框，读取 6 位配对码。它在设备注册后生成，10 分钟有效，过期自动刷新。旧的固定码 `884210` 已不再使用。
2. 在后台点“配对新画框”，填代码与名称；设备在线不代表已经绑定，绑定后才允许推送。
3. 在作品库选目标画框、卡纸，点“推送作品”；在“最近推送”观察 `queued → sent → applied`。
4. 对多幅作品点加号，设置每幅 10–3600 秒，推送播放列表；模拟相框自动轮播。列表选择顺序就是播放顺序。
5. 设备管理可按名称、分组、在线状态筛选，多选已绑定设备后批量分组或推送保存的列表。分组目前是文字字段。管理员可“解除绑定”，画框会清空画面与缓存并显示新配对码。
6. 在[定时排期](http://127.0.0.1:3000/zh/owner?view=schedules)为保存的列表设置每周或单次推送时间（带时区），可立即执行并查看逐设备结果。见[排期说明](docs/schedules.md)。
6. 作品库可上传单帧 JPG/PNG/WebP（最大 8 MiB、2400 万像素、最长边 8192）或 H.264 MP4（64 MiB、5 分钟以内），填写中英标题、署名、分类并确认使用权利；封面可打开详情编辑，收藏会持久保存。
7. 播放列表支持命名、上移/下移、保存、编辑和删除；从作品库“编排并保存”会带入所选作品、停留时间与卡纸设置。
8. 创作工坊可选本地或作品库图片，设置比例、模版、调色、裁切与文字。用「保存项目」保留可编辑设置，用「保存到作品库」发布成品，也可以导出 PNG 或保存并推屏。
9. 切换 EN，验证英文内容。预置七幅作品均为原创矢量演示素材，摄影/古玩/动态分类**不代表真实摄影、古董版权或视频内容**；个人上传与工坊成品会单独标记。
10. 在多屏编排中保存设备布局后，可以在作品库直接选择编组，将单张图片或图片列表分割并推送。设备管理的“打开模拟相框”会打开[在线屏幕总览](http://127.0.0.1:3000/zh/owner?view=preview)，显示独立屏和组合后的编组。视频可送到单台相框，也可通过多屏场景逐屏配置。

“设备已接收”只证明素材缓存和 manifest 已应用，没有验证屏幕是否真的渲染，也没有验证观众观看。页面每 4 秒刷新设备与指令状态。

## 当前目录

```text
apps/api/app/main.py           API、设备、作品、播放列表、指令状态机
apps/api/app/auth.py           账号、会话、角色、邀请、限速与审计
apps/api/app/db.py             SQLite / PostgreSQL 统一访问层
apps/api/app/migrations.py     版本化迁移（python -m app.migrations --status）
apps/api/app/config.py         环境配置与生产安全检查
apps/api/app/ops.py            /api/health、/api/ready、/metrics
apps/api/app/transfer.py       SQLite → PostgreSQL 导入工具
apps/api/app/media.py          图片验证、重编码与元数据清理
apps/api/app/video.py          MP4 结构、编码标记与时长检查
apps/api/app/walls.py          屏幕布局、场景、切片与全组准备/激活
apps/api/tests/test_mvp.py     设备权限、配对、队列与持久化测试
apps/api/tests/test_web_management.py 上传、版本、列表与批量操作测试
apps/api/tests/test_screen_walls.py 多屏屏障、切片位置、版本与视频测试
apps/api/tests/test_schedules.py 排期时区/DST、错过、冲突与逐设备结果测试
apps/api/tests/test_accounts.py 登录、租户隔离、角色、邀请、媒体权限、解绑、运维端点测试
apps/api/tests/test_agent.py   agent 缓存淘汰与解绑清理测试
apps/api/media/                无外网依赖的七幅 SVG 样例
apps/device-agent/agent.py     凭证、心跳、重连、缓存、ACK、可选 mDNS
apps/device-agent/player.html 本地 kiosk 播放器
apps/web/                     Next.js 16 / React / TypeScript / next-intl
scripts/setup.sh               可重复安装与构建
scripts/dev.py                 统一启动与服务监督
scripts/smoke.py               真实 HTTP/设备进程端到端验证
scripts/web_smoke.py           上传代理、持久列表、批量下发与 JPEG 播放验证
scripts/wall_smoke.py          两台真实 agent 的视频映射与长图切片验证
scripts/schedule_smoke.py      到点自动推送与立即执行的真实 agent 验证
scripts/smoke_session.py       smoke 脚本共用的登录（Cookie + CSRF）
deploy/                        Dockerfile、compose.yaml、Caddyfile、备份/恢复、Pi 安装脚本
.github/workflows/ci.yml       SQLite 与 PostgreSQL 双库测试、控制台构建、镜像构建
docs/deployment.md             部署指南
docs/operations.md             运维手册（监控、故障、备份恢复、密钥轮换）
docs/security.md               安全模型
docs/solution.md               硬件、BOM、系统架构、四模块、核心模型
docs/tasks.md                  下一阶段任务与验收条件
docs/verification.md           本次验证结果及限制
```

## 关键接口与行为

| 接口 | 行为 |
|---|---|
| `GET /api/health` / `GET /api/ready` | 存活检查 / 就绪检查（迁移、后台循环、磁盘） |
| `GET /api/auth/status` | 是否需要初始化、是否已登录、开放功能 |
| `POST /api/auth/setup`、`/login`、`/logout` | 初始化/注册、登录、退出；会话 Cookie `af_session` |
| `GET /api/auth/me`、`POST /api/auth/switch-workspace` | 当前用户、所属工作区与切换 |
| `GET /api/workspace/members`、`POST /api/workspace/invitations`、`POST /api/auth/accept-invite` | 成员、邀请与加入 |
| `GET /api/workspace/audit` | 审计日志（管理员） |
| `POST /api/devices/{sn}/unpair` | 解绑画框（管理员） |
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

除设备注册/配对码续期/WebSocket 外，所有 `/api` 接口都需要登录；写操作还需要请求头 `X-ArtFrame-CSRF: 1`。查看者只读，编辑者可管理内容与推送，管理员可管理画框与成员，详见[安全模型](docs/security.md)。

命令持久化后才发出；每 5 秒重试未确认命令，24 小时到期；新展示指令替代旧的排队/未确认指令。相框下载完整素材并原子保存 manifest 后 ACK，同一指令重试不会重新应用。服务端在重启后继续发送未完成命令。当前依赖单 API 进程的连接表，**不能启用多个 uvicorn worker 或多个 API 副本**。

## 真实 DIY 设备

**推荐方式**：在 Raspberry Pi OS（Bookworm 桌面版）上运行 `sudo ARTFRAME_API=https://<你的域名> ARTFRAME_BOOTSTRAP_TOKEN=<...> deploy/pi/install.sh`，自动安装 agent 服务与开机全屏播放器，见[部署指南](docs/deployment.md#4-安装画框raspberry-pi)。以下为手动方式。

Pi OS 完成 Wi-Fi/网线配置后，把项目复制到 Pi，安装 `apps/device-agent/requirements.txt`，设置可达 API 地址。设备凭证与缓存位于 `.runtime/{SN}`，每个设备应使用独立 SN 和目录，不能复制其他设备的凭证。

```bash
python3 apps/device-agent/agent.py \
  --api https://your-api.example \
  --sn AF-156-002 \
  --host 0.0.0.0 --port 8080 --mdns
```

这是接入参数示例，**不是已部署的 API**。服务器端按[部署指南](docs/deployment.md)部署（HTTPS + 登录）；每设备出厂证书仍属于 D3。

Pi 上用 Chromium kiosk 打开本机 `http://127.0.0.1:8080`，通过 HDMI 显示。本次只验证了桌面模拟设备；未连接真实显示屏、传感器或电子纸驱动。设备支持本 API 的 SVG 样例、JPEG 副本与 H.264 MP4、checksum 校验和缓存。多屏投放需使用 0.3.0+ agent；私有媒体下载与解绑清理需要 0.4.0 agent（缓存超过 `ARTFRAME_CACHE_MB` 时按最久未用淘汰，从不删除正在播放或已准备的文件）。电子纸位图适配仍待完成。

mDNS 是可选设备服务广播，默认本机模拟器不启用；广播不含密钥/配对码。浏览器不会直接扫描 mDNS，后台设备列表来自云端注册。BLE/AP 配网、本地发现助手、OTA 均未实现。

## 验证

```bash
apps/api/.venv/bin/python -m pytest apps/api/tests -q
npm --prefix apps/web run typecheck
npm --prefix apps/web run build
# 完整服务启动后运行；使用临时 QA 设备，不改变已有设备
apps/api/.venv/bin/python scripts/smoke.py
apps/api/.venv/bin/python scripts/web_smoke.py
# 在 PostgreSQL 上运行同一套测试（使用一个可清空的测试库）
ARTFRAME_TEST_DATABASE_URL=postgresql://user:pass@127.0.0.1:5432/artframe_test apps/api/.venv/bin/python -m pytest apps/api/tests -q
```

smoke 脚本会自动登录：空库时用 smoke 账号完成初始化；已有用户时使用 `ARTFRAME_SMOKE_EMAIL`/`ARTFRAME_SMOKE_PASSWORD`，开发模式下若该账号不存在则自动创建独立的 smoke 工作区。

smoke 检查需要本机端口访问权限，使用实际 API 和 agent，验证离线补发、缓存、轮播与进程重启；结束清理临时设备数据。测试环境不要并行执行多个 smoke 脚本。单元测试使用独立临时数据库，不覆盖演示数据。

## 功能边界

适合单服务器试点（数百台画框以内）。AI 可通过服务端密钥配置；交易模块是测试积分沙盒，生产默认关闭。尚未实现：SSO/双因素认证、邮件找回密码、每设备出厂证书（D3）、MQTT 与多副本 API（D4）、OTA（D8）、BLE/AP 配网（D9）、真实支付。`.env.example` 列出开发用环境变量，生产变量见 `deploy/.env.example`。

根目录的 `docker-compose.yml`（Postgres/Redis/EMQX）是早期的基础设施草稿，不参与部署；生产使用 `deploy/compose.yaml`。详细方案与下一步见 [docs/solution.md](docs/solution.md) 和 [docs/tasks.md](docs/tasks.md)。

## 1.0 发布候选

三类用户主体（会员、艺术家、管理员）的隔离方式、四个测试账号与发布清单见 [docs/release-1.0.md](docs/release-1.0.md)。启动并创建测试账号：`python3 scripts/dev.py --demo`。
