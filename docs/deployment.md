# 部署指南（试点版 v0.8）

本指南把 ArtFrame 部署到一台 Linux 服务器上，供一个或多个机构试点使用（建议规模：数百台画框以内）。所有命令在仓库根目录执行。

## 1. 架构

```
买家 ──HTTPS──▶ www.example.com     ─┐
团队 ──HTTPS──▶ console.example.com ─┤
浏览器 ─HTTPS─▶ api.example.com     ─┼─ Caddy（自动证书，唯一公网入口 :80/:443）
画框 agent ─WSS▶ api.example.com    ─┘     ├─ ARTFRAME_DOMAIN          →  web:3000（买家网站：首页、画框、下单、我的画框）
                                           ├─ ARTFRAME_CONSOLE_DOMAIN  →  console:3000（内容管理后台：艺术家、网站管理、运维）
                                           └─ ARTFRAME_API_DOMAIN      →  api:8000（FastAPI，单进程：/api/v1、/ws、媒体）
api ── PostgreSQL 16（数据）  +  media 卷（上传、拼接切片、工坊素材、艺术家作品）
```

- **两个网站 + API**：买家网站（`web`）和内容管理后台（`console`）使用同一个镜像，环境变量 `ARTFRAME_SITE` 分别为 `store` 和 `console`。浏览器直接调用 API；API 只接受这两个域名的跨域请求，后台接口（admin、ops、artist）只接受后台域名。三个域名必须属于同一个可注册域名（例如 `www.example.com`、`console.example.com`、`api.example.com`），否则浏览器不会发送登录 Cookie。详见 [portals.md](portals.md#4-前后端分离)。

- **API 必须只运行一个进程/副本。** 设备 WebSocket 连接表、限速计数和后台调度循环（指令重发、拼接屏激活、定时排期）都在进程内。需要多副本时，必须先完成 D4（MQTT + outbox），见 [tasks.md](tasks.md)。
- 数据库：生产必须使用 PostgreSQL（`ARTFRAME_DATABASE_URL`）；SQLite 只用于开发和测试。
- 媒体文件存放在 `media` 卷（容器内 `/data/media`），不经过 CDN；私有作品只对所属工作区成员和已绑定的画框可见。

## 2. 前置条件

| 项目 | 要求 |
|---|---|
| 服务器 | 2 vCPU / 4 GB 内存 / 40 GB 磁盘起步；媒体多时加大磁盘 |
| 系统 | 任意支持 Docker Engine 24+ 与 Compose v2 的 Linux |
| 域名 | 三个指向服务器公网 IP 的 A/AAAA 记录：买家网站（例如 `www.example.com`）、内容管理后台（例如 `console.example.com`）和 API（例如 `api.example.com`） |
| 端口 | 80、443（TCP）与 443（UDP，可选 HTTP/3）对公网开放；其余端口不开放 |

## 3. 首次部署

### 一键安装（推荐）

```bash
bash deploy/install.sh --domain www.example.com --console-domain console.example.com --api-domain api.example.com
```

脚本会检查 Docker 与 Compose，生成带随机密钥的 `deploy/.env`（权限 600；已存在则原样保留），构建镜像、启动全部容器并等待 API 就绪，最后给出创建第一个所有者账号的步骤。不带三个域名参数时会逐项询问。

| 命令 | 作用 |
|---|---|
| `bash deploy/install.sh --install-docker …` | 仅限 Linux 且需 root：先用 Docker 官方脚本安装 Docker Engine |
| `bash deploy/install.sh --open-signup …` | 从一开始就允许买家注册 |
| `bash deploy/install.sh update` | `git pull` 之后重新构建并重启（先执行 `deploy/backup.sh`） |
| `bash deploy/install.sh status` | 容器状态与 API 就绪情况 |
| `bash deploy/install.sh logs [服务名]` | 查看日志 |
| `bash deploy/install.sh stop` | 停止容器，数据保留在 Docker 卷中 |

图像与视频模型的密钥在部署后于「网站管理 → AI 服务」中填写，不必写入 `deploy/.env`。

不使用 Docker、只在内网或 Tailscale 上试用时，用 `bash scripts/install.sh`（开发模式：SQLite、HTTP），见 [README]（../README.md#快速启动）。

### 手动安装


```bash
cp deploy/.env.example deploy/.env
chmod 600 deploy/.env
# 为每个密钥生成随机值，例如：
openssl rand -base64 32 | tr -d '/+=' | cut -c1-40
```

编辑 `deploy/.env`：

| 变量 | 说明 |
|---|---|
| `ARTFRAME_DOMAIN` | 买家网站域名，例如 `www.example.com` |
| `ARTFRAME_CONSOLE_DOMAIN` | 内容管理后台域名，例如 `console.example.com` |
| `ARTFRAME_API_DOMAIN` | API 域名，例如 `api.example.com`；画框安装时使用它 |
| `POSTGRES_PASSWORD` | 数据库密码 |
| `ARTFRAME_BOOTSTRAP_TOKEN` | 画框首次注册使用的共享密钥，≥24 字符；安装画框时需要 |
| `ARTFRAME_SETUP_TOKEN` | 在浏览器中创建第一个所有者账号时需要，≥16 字符 |
| `ARTFRAME_METRICS_TOKEN` | 可选；开启内网 `/metrics` |
| `ARTFRAME_OPEN_SIGNUP` | 默认 `0`：只能通过邀请加入；设为 `1` 允许任何人注册账户。**买家要在网站上注册后才能下单**，商店开张时设为 `1`（也可以在“网站管理 → 设置”中打开） |
| `ARTFRAME_COMMERCE_SANDBOX` | 默认 `0`：隐藏测试积分交易沙盒（不涉及真实资金） |
| `ARTFRAME_ARTIST_SIGNUP` | 默认 `0`：设为 `1` 允许艺术家自助注册（作品仍需审核） |

启动：

```bash
docker compose -f deploy/compose.yaml --env-file deploy/.env up -d --build
docker compose -f deploy/compose.yaml --env-file deploy/.env ps
curl -fsS https://api.example.com/api/v1/ready
```

API 启动时会检查生产配置。以下任一情况都会**拒绝启动**，并在日志中列出具体原因：

- 使用演示 token；
- 关闭了安全 Cookie；
- 未配置 PostgreSQL；
- setup token 过短；
- `ARTFRAME_WEB_ORIGINS` 缺失或不是 https；`ARTFRAME_CONSOLE_ORIGINS` 不是 https。

Compose 会根据 `ARTFRAME_DOMAIN` 和 `ARTFRAME_CONSOLE_DOMAIN` 自动设置 `ARTFRAME_WEB_ORIGINS`、`ARTFRAME_CONSOLE_ORIGINS`，以及两个网站的 `ARTFRAME_STORE_URL`、`ARTFRAME_CONSOLE_URL`。

### 创建第一个所有者

1. 浏览器打开 `https://console.example.com`，页面显示“初始化 ArtFrame”。
2. 填写名字、邮箱、密码（≥10 位）、工作区名称和 `ARTFRAME_SETUP_TOKEN`。
3. 这个账号同时是平台的网站管理员和运维人员（`admin` + `ops`），可以在“网站管理 → 用户”中为其他账号授予员工角色。
4. 进入“画框与收藏 → 团队”页面邀请工作区成员。邀请链接只显示一次，7 天内有效，且只能由被邀请邮箱使用。
5. 开店前：在“网站管理 → 商品”中核对示例商品的名称、规格和价格（都是占位值，生产环境默认隐藏），改好后勾选“在网站上显示”；在“设置”中打开开放注册并填写客服邮箱。

## 4. 安装画框（Raspberry Pi）

在 Raspberry Pi OS Bookworm（桌面版）上，克隆本仓库后执行：

```bash
sudo ARTFRAME_API=https://api.example.com \
     ARTFRAME_BOOTSTRAP_TOKEN=<deploy/.env 中的值> \
     deploy/pi/install.sh
sudo reboot
```

安装脚本会：

1. 安装 agent 到 `/opt/artframe-agent`，以独立系统用户 `artframe` 运行 `artframe-agent.service`；异常退出 5 秒后自动重启。
2. 把凭证与缓存放在 `/var/lib/artframe`，配置放在 `/etc/artframe/agent.env`（权限 0640）。
3. 开机后为桌面用户自动以全屏 kiosk 模式打开本地播放器，并关闭屏幕休眠。

设备序列号默认为 `AF-<CPU 序列号后 8 位>`。重启后屏幕显示 6 位配对码，管理员在控制台“配对画框”中输入即可绑定。

卸载：`sudo deploy/pi/install.sh --uninstall`。卸载会保留 `/var/lib/artframe`；删除该目录后，设备会以新设备身份重新注册。

## 5. 从 MVP（SQLite）迁移

v0.3 的 SQLite 数据库可以整体迁入 PostgreSQL：

```bash
# 1. 停止旧的 API；2. 启动新的 postgres 服务（不启动 api）
docker compose -f deploy/compose.yaml --env-file deploy/.env up -d postgres
# 3. 在能访问该数据库的机器上执行导入（会先备份 SQLite 文件并升级其结构）
cd apps/api
python -m app.transfer --sqlite ../../.runtime/artframe.db \
  --postgres postgresql://artframe:<密码>@<host>:5432/artframe
# 4. 把旧的 .runtime/media 目录复制进 media 卷
docker compose -f deploy/compose.yaml --env-file deploy/.env run --rm --no-deps -T --entrypoint sh api \
  -c "mkdir -p /data/media && tar -C /data/media -xf -" < <(tar -C ../../.runtime/media -cf - .)
# 5. 启动全部服务
docker compose -f deploy/compose.yaml --env-file deploy/.env up -d
```

导入后，第一个完成“初始化”的账号所在工作区会接管 MVP 中的全部画框、作品、播放列表、排期和拼接屏数据。目标库已有用户时，导入工具会拒绝覆盖，除非显式加 `--replace`。

## 6. 升级

```bash
git pull
deploy/backup.sh /var/backups/artframe          # 升级前务必备份
docker compose -f deploy/compose.yaml --env-file deploy/.env up -d --build
curl -fsS https://api.example.com/api/v1/ready
```

数据库迁移在 API 启动时自动执行（`schema_migrations` 表记录版本），并通过数据库锁保证只执行一次。查看状态：

```bash
docker compose -f deploy/compose.yaml --env-file deploy/.env exec api python -m app.migrations --status
```

迁移只做向前兼容的增量变更；需要回滚时，使用升级前的备份恢复（见 [operations.md](operations.md)）。

### 从 v0.4（单域名）升级

1. 为 API 增加 DNS 记录，并在 `deploy/.env` 中设置 `ARTFRAME_API_DOMAIN`；`ARTFRAME_DOMAIN` 保留为网站域名。
2. 已安装的画框记住的是旧域名。先取消 `deploy/Caddyfile` 中 `@legacy` 一段的注释，让旧域名继续把 `/api`、`/ws` 和媒体转发给 API；然后逐台用 `ARTFRAME_API=https://<API 域名>` 重新执行 `deploy/pi/install.sh`。重装前删除 `/var/lib/artframe/credentials.json`，画框会重新注册，需要重新配对。全部完成后再注释回去。
3. 迁移 003 会自动把最早创建的账号设为平台 `admin` 与 `ops`。

### 从 v0.6 升级（买家网站与后台分开）

1. 为后台增加一个 DNS 记录（例如 `console.example.com`），在 `deploy/.env` 中设置 `ARTFRAME_CONSOLE_DOMAIN`，然后照常 `up -d --build`。Compose 会新增 `console` 服务，Caddy 为新域名申请证书。
2. `ARTFRAME_DOMAIN` 变成买家网站。员工和艺术家改用后台地址；旧书签（如 `https://www.example.com/zh/admin`）会自动跳转到后台。
3. 迁移 `007_store` 自动执行，新建商品和订单表；示例商品默认隐藏，按“创建第一个所有者”第 5 步核对后上架。

### 从 v0.7 升级（网站编辑）

1. 照常 `up -d --build`。迁移 `008_website_editor` 自动执行。在编辑器中发布之前，网站保持原来的设计。
2. 网站上传的图片保存在 media 卷的 `site/` 目录中，随 media 卷一起备份。

### 从 v0.8 升级（设置画框、艺术家计划）

1. 照常 `up -d --build`。迁移 `009_artists_page` 自动执行，为新的“艺术家计划”页建立记录；在编辑器中修改之前使用默认内容。
2. 设备 agent 与浏览器画框会读取心跳回复中的 `paired`，配对后立即隐藏配对码。旧版 agent 会忽略这个字段，直到配对码过期才隐藏。
3. 开放注册的设置不变。只面向画框所有者时，在“网站管理 › 设置”中关闭开放注册：新用户通过“设置画框”（`/zh/setup`）的配对码开户。

## 7. 备份

```bash
deploy/backup.sh /var/backups/artframe        # pg_dump + media 打包 + 校验和，默认保留 14 份
```

建议用 cron 每天执行，并把备份目录同步到另一台机器或对象存储。恢复步骤和定期演练见 [operations.md](operations.md)。

## 8. 环境变量参考（API）

| 变量 | 默认 | 说明 |
|---|---|---|
| `ARTFRAME_ENV` | `development` | `production` 时启用安全检查与生产默认值 |
| `ARTFRAME_DATABASE_URL` | 空（SQLite） | `postgresql://user:pass@host:5432/db` |
| `ARTFRAME_DB` | `.runtime/artframe.db` | 仅 SQLite |
| `ARTFRAME_MEDIA` | `.runtime/media` | 媒体目录 |
| `ARTFRAME_DB_POOL` | `10` | PostgreSQL 连接池上限 |
| `ARTFRAME_BOOTSTRAP_TOKEN` | 演示值 | 生产必须修改 |
| `ARTFRAME_SETUP_TOKEN` | 空 | 生产必填（创建第一个所有者） |
| `ARTFRAME_SESSION_DAYS` | `14` | 登录会话有效期 |
| `ARTFRAME_COOKIE_SECURE` | 生产为开 | 仅 HTTPS 发送会话 Cookie |
| `ARTFRAME_TRUSTED_PROXY_HOPS` | `0` | API 前方的可信代理层数；Compose 中为 `1`（Caddy） |
| `ARTFRAME_OPEN_SIGNUP` | 开发开 / 生产关 | 是否允许自助创建工作区 |
| `ARTFRAME_COMMERCE_SANDBOX` | 开发开 / 生产关 | 测试积分交易沙盒 |
| `ARTFRAME_ARTIST_SIGNUP` | 开发开 / 生产关 | 艺术家自助注册 |
| `ARTFRAME_WEB_ORIGINS` | 开发为 `http://127.0.0.1:3000,http://localhost:3000`；生产必填 | 允许跨域调用 API 的网站来源：买家网站和后台（逗号分隔） |
| `ARTFRAME_CONSOLE_ORIGINS` | 空（不限制） | 后台来源。设置后，admin、ops、artist 接口只接受这些来源的浏览器请求（403 `console_only`） |
| `ARTFRAME_METRICS_TOKEN` | 空（关闭） | `/metrics` 的 Bearer token |
| `ARTFRAME_PBKDF2_ITERATIONS` | `600000` | 密码哈希迭代次数（仅测试时调低） |
| `ARTFRAME_OPENAI_API_KEY` | 空 | 可选的服务器端 AI 生图 |

网站（web / console，同一镜像），都在每次请求时读取，修改后无需重新构建：

- `ARTFRAME_SITE`：`store`（买家网站）或 `console`（内容管理后台）；为空时一个服务提供两边的全部页面。
- `ARTFRAME_STORE_URL`、`ARTFRAME_CONSOLE_URL`：两个网站的公网地址，用于互相跳转和跨站链接。
- `ARTFRAME_PUBLIC_API_URL`：浏览器使用的 API 地址；为空时使用旧的同源代理（`API_ORIGIN`）。
- `ARTFRAME_INTERNAL_API_URL`：网站服务器读取已发布网站内容时使用的 API 地址。Compose 中为 `http://api:8000`（内部网络）；未设置时依次使用 `API_ORIGIN`、`ARTFRAME_PUBLIC_API_URL`。API 暂时不可用时，网站继续使用上次读取的内容或内置默认设计。

画框 agent：`ARTFRAME_API`（API 域名）、`ARTFRAME_DEVICE_SN`、`ARTFRAME_BOOTSTRAP_TOKEN`、`ARTFRAME_CACHE_MB`（缓存上限，默认 2048）。

## 9. 已知限制

- 单 API 进程：适合试点规模。水平扩展需要 D4（MQTT/outbox）。
- 画框首次注册使用共享 bootstrap token；泄露后应立即更换，并重新安装尚未注册的画框。每设备证书属于 D3。
- 登录只支持邮箱 + 密码；SSO/OIDC 与双因素认证尚未实现。
- 交易模块是测试积分沙盒，生产默认关闭，不能用于真实收款。
