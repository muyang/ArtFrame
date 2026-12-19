# 运维手册（Runbook）

面向值班操作员。命令中的 `dc` 表示：

```bash
alias dc='docker compose -f deploy/compose.yaml --env-file deploy/.env'
```

## 1. 健康检查与监控

| 端点 | 用途 | 正常 |
|---|---|---|
| `GET /api/v1/health` | 存活：进程在运行且数据库可查询 | 200 `{"status":"ok"}` |
| `GET /api/v1/ready` | 就绪：迁移已完成、后台投递循环 60 秒内运行过、媒体盘可写且剩余 ≥512 MB | 200；否则 503，并在 `checks` 中标出失败项 |
| `GET /metrics` | Prometheus 指标，仅内网（Caddy 对公网返回 404）；需 `Authorization: Bearer $ARTFRAME_METRICS_TOKEN` | 200 文本 |

运维人员也可以直接使用控制台的**技术运维**门户（`https://app.example.com/zh/ops`，需要员工角色 `ops`）：

- 就绪检查与关键指标，每 10 秒刷新；
- 全平台画框列表，默认先显示离线设备；
- 失败或积压的指令；
- 错过、失败或部分发送的定时。

抓取示例（在服务器上）：

```bash
dc exec api python -c "import os,urllib.request as u;r=u.Request('http://127.0.0.1:8000/metrics',headers={'Authorization':'Bearer '+os.environ['ARTFRAME_METRICS_TOKEN']});print(u.urlopen(r).read().decode())"
```

### 关键指标与建议告警

| 指标 | 含义 | 建议告警 |
|---|---|---|
| `artframe_up` | API 在服务 | 抓取失败 2 分钟 |
| `artframe_delivery_loop_age_seconds` | 后台循环距上次完成的秒数 | > 60 |
| `artframe_devices_bound` / `artframe_devices_connected` | 已绑定 / 当前在线的画框 | 在线率 < 80% 持续 15 分钟 |
| `artframe_command_backlog_age_seconds` | 最旧未送达指令的等待时间 | > 900（画框长期离线时属正常，需结合在线率判断） |
| `artframe_commands{status="failed"}` | 画框报告应用失败的指令数 | 1 小时内增长 > 10 |
| `artframe_command_ack_seconds_sum / _count` | 最近 1 小时平均送达延时 | 平均 > 30 秒 |
| `artframe_schedule_runs_24h{status="missed"\|"failed"}` | 错过或失败的定时 | 出现即通知 |
| `artframe_media_disk_free_bytes` | 媒体盘剩余 | < 2 GB |

日志：`dc logs -f api`（Caddy 访问日志为 JSON：`dc logs -f caddy`）。后台循环中的异常会以 `... tick failed` 记录，但不会让循环停止。

## 2. 常见故障

### API 起不来

```bash
dc logs --tail=50 api
```

- `Refusing to start in production:` 后列出的配置问题 → 修改 `deploy/.env` 后执行 `dc up -d api`。
- 数据库连接错误 → `dc ps postgres`，确认健康；检查 `POSTGRES_PASSWORD` 与已有数据卷一致（数据卷首次创建后不会因为改 env 而改密码）。

### `/api/v1/ready` 返回 503

- `migrations.ok=false`：迁移失败。查看 API 日志中的异常；不要手工改表，恢复升级前备份后再排查。
- `delivery_loop.ok=false`：后台循环卡住。查看日志中 `tick failed` 前后的异常；`dc restart api`（画框会在数秒内自动重连）。
- `media_disk.ok=false`：磁盘不足或不可写。清理旧备份/日志，或扩容卷。

### 某台画框离线

1. 控制台“设备”页看最后心跳时间。
2. 在画框上：`systemctl status artframe-agent`、`journalctl -u artframe-agent -n 100`。
3. `[RETRY] ... 401`：设备凭证失效（例如服务器数据被恢复到该设备注册之前）。删除 `/var/lib/artframe/credentials.json` 后 `systemctl restart artframe-agent`，再重新配对。
4. 网络正常但仍离线：确认能访问 `https://<API 域名>/api/v1/health`。

离线期间下发的内容会排队，画框重连后自动补发；超过有效期的指令标记为 `expired`。

### 指令一直处于 queued/sent

- 画框在线但不 ACK：查看 agent 日志中的下载错误（`media_checksum_mismatch`、`unsupported_media_url`、`404`）。私有媒体需要 agent 0.4+（`auth_media_v1` 能力）；旧 agent 请重新执行安装脚本升级。
- 新内容会替代同一画框上未完成的旧指令（状态 `superseded`），这是预期行为。

### 用户无法登录

- 密码错误次数过多会被限速（同一邮箱 15 分钟内 10 次）：等待 15 分钟即可。限速保存在内存中，`dc restart api` 也会清除。
- 忘记密码：目前没有邮件找回功能。由该工作区管理员移除后重新邀请；若是唯一所有者，见下方“紧急重置”。

### 紧急重置所有者密码

```bash
dc exec api python - <<'PY'
from app import db, auth, main  # noqa
import getpass
email = input('email: ').strip().lower()
password = getpass.getpass('new password: ')
auth.check_password_strength(password)
with db.connect() as conn:
    n = conn.execute('UPDATE users SET password_hash=? WHERE email=?', (auth.hash_password(password), email)).rowcount
    conn.execute('DELETE FROM sessions WHERE user_id IN (SELECT id FROM users WHERE email=?)', (email,))
print('updated' if n else 'no such user')
PY
```

### 授予或找回平台员工角色

正常情况下在“网站管理 → 用户”中勾选 `网站管理` / `技术运维`。如果没有任何管理员能登录，在服务器上执行：

```bash
dc exec api python - <<'PY'
from app import db, main  # noqa
import time
email = input('email: ').strip().lower()
with db.connect() as conn:
    user = conn.execute('SELECT id FROM users WHERE email=?', (email,)).fetchone()
    for role in ('admin', 'ops'):
        if user:
            conn.execute('INSERT INTO staff_roles(user_id,role,granted_at) VALUES(?,?,?) ON CONFLICT DO NOTHING', (user['id'], role, time.time()))
    if user:
        conn.execute('UPDATE users SET disabled=0 WHERE id=?', (user['id'],))
print('granted' if user else 'no such user')
PY
```

### 艺术家作品被投诉

“网站管理 → 作品目录”中找到作品，填写原因后点“下架”。作品立即从所有工作区的作品库中消失，媒体链接失效。艺术家会看到原因，修改后可以重新提交。

### 画框需要换到另一个工作区 / 退役

控制台“设备”页点击“解除绑定”（需管理员）。画框会清空画面与缓存、显示新的配对码；属于拼接屏的画框需要先从拼接屏分组中移除。该画框在旧工作区的历史指令保留用于审计。

## 3. 备份与恢复

```bash
deploy/backup.sh /var/backups/artframe            # 每日；含 db.dump、media.tar.gz、migrations.txt、SHA256SUMS
deploy/restore.sh /var/backups/artframe/artframe-<时间戳>
```

恢复会停止 API 与控制台，替换数据库和媒体，再重新启动。完成后检查 `/api/ready`，并在控制台确认设备、作品与成员数量。

**每季度至少演练一次恢复**：在另一台机器上用同一份 `deploy/.env`（更换域名）执行 `restore.sh`，确认能登录、能看到作品、能给测试画框推送。把演练日期与耗时记录在运维日志中。

恢复点目标（RPO）等于备份间隔（默认 24 小时）；恢复后，在备份之后注册的画框需要按“某台画框离线”第 3 步重新注册。

## 4. 密钥轮换

| 密钥 | 轮换方法 | 影响 |
|---|---|---|
| `ARTFRAME_BOOTSTRAP_TOKEN` | 修改 `.env` → `dc up -d api` | 已注册画框不受影响（各自持有独立 token）；未注册画框需用新值安装 |
| `ARTFRAME_SETUP_TOKEN` | 修改 `.env` → `dc up -d api` | 仅在没有任何用户时使用 |
| `ARTFRAME_METRICS_TOKEN` | 修改 `.env` 与监控配置 → `dc up -d api` | 无 |
| `POSTGRES_PASSWORD` | `dc exec postgres psql -U artframe -c "ALTER USER artframe PASSWORD '<新>'"`，再改 `.env` → `dc up -d api` | API 重启期间短暂不可用 |
| 用户会话 | 用户修改密码会注销其所有其他会话 | — |

## 5. 容量与扩展

- 单 API 进程 + PostgreSQL 可支撑数百台在线画框（每台约每 10 秒一次心跳）。
- 超出后需要先实现 D4（MQTT + outbox），才能运行多个 API 副本。不要直接把 `api` 服务扩到多个副本：画框连接、限速与调度都会出错。
- 媒体增长主要来自上传与拼接屏切片；按 `artframe_media_disk_free_bytes` 趋势规划扩容。
