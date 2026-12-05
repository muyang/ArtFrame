# ArtFrame：数字相框整体方案

设计基准：2026-12-04；先做 3–5 台 DIY，单台物料目标 USD 200–500，优先把 Web 管理与真实推屏做通。以下明确区分当前 MVP、后续设计和采购估算。

同日 Web 增量实现见 [web-platform-update.md](web-platform-update.md)：现已支持上传、元数据编辑、收藏、持久播放列表、批量分组/推送与基础 canvas 图文工坊。下文编辑器/计费/IP 章节仍是完整生产目标。

2026-12-05 增量：[多屏编组与视频](screen-walls.md) 已增加独立布局、逐屏图/视频映射、长图切片、边框补偿、全组缓存与协调激活；不保证帧同步。

## 产品与显示技术

本方案将“两种显示技术”理解为 LCD 与彩色电子纸；QLED 是 LCD 的一种背光/色彩方案，不是电子纸，也不是 OLED。

| 场景 | 首要体验 | 推荐配置 | 首轮验证 |
|---|---|---|---|
| 家庭 | 照片、儿童画、安静、低亮度、隐私 | 15.6 英寸 LCD，横竖挂装、夜间休眠、本地缓存 | 暗光观感、木框散热、长辈配对流程 |
| 艺术 | 色彩、纸感、卡纸、静态长展 | LCD 用于摄影与彩色作品；电子纸用于长时间静态展陈 | 同一作品与打印样张对照，反射、白点、色差 |
| 商业 | 多屏分组、排期、远程恢复、商业授权 | LCD 起步，有线网络优先；后续商用显示器/CM 模组 | 断网连续播放、批量回执、定时开关、维修可达性 |

| 维度 | IPS LCD / QLED LCD | 彩色电子纸，例：Spectra 6 |
|---|---|---|
| 成像 | 背光，适合照片、渐变与视频；需校色 | 反射环境光，有纸面感；六种基色加抖动，实际观感须实测 |
| 刷新 | 适合连续动画与快速切换 | 整屏更新慢，示例模组约 19 秒，有闪烁；不支持视频式轮播 |
| 功耗 | 持续供电，亮度是主要变量 | 面板保持图像耗电很低；联网主控仍耗电，需整机休眠设计 |
| 光照 | 暗处可看；玻璃与背光可能破坏画感 | 需要环境光；弱光需外部灯光，不能承诺全天同样观感 |
| 工程 | HDMI 成品屏接入快；厚度、线材、散热需处理 | SPI 驱动、温度波形、色彩抖动与刷新调度需适配 |
| 离线授权 | 通电播放器可在租约到期时停止渲染 | 断电仍留图，无法保证到期即时擦除；高价值短租须另定策略 |
| 决策 | **第一批主原型**：覆盖家庭、艺术、商业 | **一台对照原型**：每天少量换图的静态艺术版 |

电子纸的尺寸、1600×1200 分辨率与 E6 技术见[厂商产品页](https://www.waveshare.com/13.3inch-e-paper-hat-plus-e.htm)；19 秒刷新指标见[厂商手册](https://www.waveshare.com/wiki/13.3inch_e-Paper_HAT%2B_%28E%29_Manual)。这些是模组指标，不代表装框后的功耗或画质验收结果。

## 硬件框图与选型

```mermaid
flowchart LR
  AC[认证外置电源] --> PWR[供电分配：显示器额定输入 / 主板 USB-C]
  PWR --> SBC[树莓派 5 2GB 或 4GB]
  PWR --> LCD[15.6 英寸 HDMI LCD 模组]
  SBC -- micro HDMI 转 mini HDMI --> LCD
  SBC --> SD[高耐久 microSD 64GB：系统与离线缓存]
  SBC <-- Wi-Fi / 网线 --> NET[路由器 / 云端]
  SBC -- I2C --> ALS[环境光 BH1750 / VEML7700]
  SBC -- I2C --> IMU[LIS3DH 姿态传感器：可选]
  SBC -- GPIO / UART --> OCC[PIR / 存在雷达：可选]
  SBC --> BTN[配对与恢复按键 / 状态灯]
  SBC --> THERM[散热片 / 低噪风扇 / 通风背板]
  LCD --> FRAME[可拆卡纸 / 木框 / VESA 或挂墙结构]
```

```mermaid
flowchart LR
  POWER[5V 电源；电池版另做电源预算] --> PI[原型：树莓派]
  PI -- SPI BUSY RESET DC CS --> HAT[匹配面板的 E-Paper HAT+ 驱动板]
  HAT --> EP[13.3 英寸 Spectra 6 电子纸]
  CLOUD[云端预渲染与抖动] --> PI
  PI --> NEXT[后续：ESP32-S3 + PSRAM + 深睡眠固件]
```

LCD 首批建议：**树莓派 5 2GB + Waveshare 15.6inch QLED Monitor + 高耐久卡 + 木框**。2GB 先测单页 kiosk；若使用复杂 Chromium 页面或视频，改 4GB 并重新核价。AI 在云端执行，不为生成模型在相框端购买 NPU。

| 板卡 | 定位与选择依据 | 注意事项 |
|---|---|---|
| Raspberry Pi 5 2GB / 4GB | 首选 DIY，Raspberry Pi OS、Python agent、Chromium kiosk；支持双 4K60 HDMI | 2GB 官方 2026-10 公告价格为 $77.50；采购价另核，4GB 不沿用早期 $60 报价 |
| Radxa ZERO 3W 2/4GB，带 eMMC | 后续低成本 1080p 对照板，RK3566、紧凑、无线网络 | 官方列 Micro HDMI **1080p60**；不能按芯片宣传推断支持 4K 输出；验证具体 SKU 无线版本、解码与系统镜像 |
| CM4/CM5 + 官方 IO / 供应商载板 | 结构验证后用于薄型、eMMC、定制接口 | 单独计算模块不是整机，载板、电源与无线天线需计入；先不定制 PCB |
| ESP32-S3 + 外置 PSRAM | 电子纸后续低功耗版，ESP-IDF、签名位图 | 需要单独固件，不能运行当前 Python/Chromium 软件；先用 Pi 验证屏幕 |

规格依据：[树莓派官方产品页](https://www.raspberrypi.com/products/raspberry-pi-5/)、[官方 2GB 价格公告](https://www.raspberrypi.com/news/price-increases-for-2gb-raspberry-pi-4-and-raspberry-pi-5/)、[Radxa 官方文档](https://docs.radxa.com/en/zero/zero3)、[Espressif 官方资料](https://www.espressif.com/en/products/socs/esp32-s3)。

### 单台 LCD 原型 BOM

美元，小批零售估算；不含运费、税费、工具、人工、内容授权、云服务、认证和损耗。区间是工程预算，并非供应商报价。屏幕采用含控制板的整机模组，不再重复计显示驱动板。

| 项目 | 推荐规格/型号 | USD 预算 | 采购或验证重点 |
|---|---|---:|---|
| 主板 | Pi 5 2GB | 78–95 | 官方价格仅作参考；若选择 4GB 另算增量 |
| 显示模组 | Waveshare 15.6inch QLED Monitor，1920×1080 | 200 | 官方页面标价 $199.99；玻璃面板，**不是原生哑光艺术屏** |
| 主板电源 | 官方 27W USB-C 5.1V/5A | 12–18 | 显示器电源按包装与额定参数核对，若不包含需增列 |
| 存储 | 64GB 高耐久 microSD | 12–20 | 断电一致性、系统分区只读/日志限额 |
| HDMI 线 | 主板 micro HDMI → 屏幕 mini HDMI | 6–12 | 两端接口不同；少用转接头，留弯折空间 |
| 散热与背板通风 | 主动散热器或验证通过的被动方案 | 8–15 | 装框后测试，不能直接假设无风扇可用 |
| 画框、卡纸、背板、挂件 | 15.6 寸定制开孔 | 25–45 | 避免遮有效区与射频天线；可拆维修 |
| 环境光模块 | BH1750 或 VEML7700 breakout | 3–8 | 3.3V IO；须验证对亮度控制接口的支持 |
| 按键、紧固件、短线 | 配对/恢复按键 | 5–10 | 防误触、主板铜柱绝缘 |
| **基础合计** | | **349–423** | 显示器供电如未包含，再加约 $10–20 预算 |
| 可选存在传感器 | PIR / 串口毫米波模块 | +5–15 | 只作唤醒辅助，不能视为“真实观看”的证明 |
| 可选姿态传感器 | LIS3DH breakout | +3–8 | 先用软件设置横竖屏即可 |

屏幕接口、分辨率、玻璃及价格见[厂商页面](https://www.waveshare.com/product/15.6inch-qled-monitor.htm)。颜色与安装表现仍需实测。可试可拆防眩光覆层，但其雾度可能降低对比度，先不要永久贴合。

若目标逼近 $200：改选 $80–120 的 13.3/15.6 英寸非触控 IPS HDMI 成品套件，并在获得实际报价、驱动板和电源清单后再锁 BOM。该预算是采购目标，尚无本次核验过的具体 SKU，不能当作已经达成的成本。

电子纸对照机：13.3 英寸 E6 **面板+匹配驱动板**预算 $250–350（尚未核得当前可采购组合价格）；其余约 $120–170，总计 **$370–520**，有超预算风险。采购硬门槛：完整显示套件 ≤$300，其他物料 ≤$150，则原型目标 ≤$450。达不到时先用小尺寸验证渲染，不承诺 13.3 英寸已能压入预算。

首批组装顺序：裸机 HDMI 出图 → 24 小时连续播放 → 校色与亮度对照 → 临时背板装框测温 → 验证断电启动 → 最后制作正式框体。商用 24/7、亮度、阻燃和 EMC 都需后续按真实工作条件验证。

## 系统架构与演进路径

采用一个代码库、模块化单体 API、独立异步 worker。先不拆设备、计费、版权为独立微服务。API 负责事务，worker 承接 AI、媒体处理、清分与通知，设备只取签名播放清单和媒体。

```mermaid
flowchart TD
  WEB[Next.js App Router / TS / next-intl] --> BFF[同源 API 网关 / 会话]
  BFF --> API[FastAPI 模块化单体]
  API --> ID[身份与工作空间 RBAC]
  API --> DM[设备 / desired-reported 状态 / 指令]
  API --> CM[内容 / 分类 / 授权校验 / 播放列表]
  API --> BILL[订阅 / 计量 / 账本 / 清分]
  API --> IP[合同 / 授权 / 交易]
  API --> PG[(PostgreSQL)]
  API --> OUT[事务 outbox]
  OUT --> WORKER[Celery worker / Redis]
  WORKER --> AI[模型供应商适配器 / 预算 / 审核]
  WORKER --> STORE[S3 或 OSS 私有桶 / CDN]
  OUT --> BROKER[EMQX / MQTT over TLS]
  DM --> BROKER
  BROKER <--> DEVICE[Linux Agent / kiosk / 加密缓存]
  DEVICE -- 签名 URL 拉素材 --> STORE
  DEVICE -- ACK / 计量事件 --> BROKER
```

| 层 | 当前可运行 MVP | 下一步生产方案 |
|---|---|---|
| Web | Next.js 16、React、TypeScript、next-intl、CSS、Lucide | 保留框架；若引入组件团队规范再接 Tailwind/shadcn；不为 MVP 多维护一套样式 |
| API | FastAPI + Pydantic，Python 3.9 兼容 | Python 3.12+、SQLAlchemy 2、Alembic；不用 Prisma 混管 Python 端迁移 |
| 数据 | SQLite WAL，单进程 API | PostgreSQL 为业务与账本权威源，先做迁移和备份恢复 |
| 设备 | WebSocket + SQLite 指令 + ACK | Transport adapter 切 MQTT，保留命令 ID/有效期/状态机；不是换 broker 就具备交付保证 |
| 媒体 | 本地 SVG 样例、用户 JPEG 副本、图片清理、checksum 与磁盘缓存 | 对象存储、缩略图、多设备派生版本、私有签名 URL |
| AI | 尚未实现 | Celery + Redis，provider adapter、幂等任务、预算冻结、重试与回调 |
| 运维 | 本机端口、日志、统一启动脚本 | TLS、OIDC、指标与 trace、备份、灰度、设备证书生命周期 |

当前代码不要求启动 Compose。现有 `docker-compose.yml` 仅是历史基础设施草案，未连接到本次 API，也未做生产鉴权、持久卷和恢复验证。

### 模块一：设备管理

**配网、发现、认领必须分开。** 配网让设备进入网络；发现展示附近存在设备；认领决定设备属于哪个工作空间。

1. DIY 第一批：Pi OS 预置 Wi-Fi 或插网线；agent 通过受控 bootstrap 注册，服务端签发随机设备 token。
2. 设备端提供 6 位配对码，有效 10 分钟；码只在设备显示，云端保存哈希；绑定以事务消耗一次。
3. Web 输入代码，完成当前单工作空间绑定；无效/过期返回明确错误。云端阶段加登录、每账号/IP 限速、认领审计与物理确认。
4. 端侧每 10 秒心跳；35 秒未收到则连接关闭。重连指数退避 1–30 秒；在线状态结合连接与最近心跳，不写死。
5. 推送先提交持久命令再发送；断线不丢队列；5 秒超时重送同一 ID，默认有效 24 小时。新 desired 内容替代旧的未完成内容。
6. agent 下载完全部素材，原子写缓存和 manifest，再 ACK；服务端显示“设备已接收”。将来增加 `downloaded/rendered/failed` 区分，渲染回执仍不能证明有人观看。
7. 断网播放本地 manifest；后续以签名租约和离线预算限制收费媒体，而非无限缓存可播放。

局域网方案：可选 `--mdns` 广播 `_artframe._tcp.local.`，TXT 仅含序列号、型号和协议版本，**不广播配对码/密钥**。端侧必须监听实际可达端口。Web 页面没有通用 mDNS 枚举 API；“附近画框”需经用户安装的本地助手/原生应用，或企业网关发现代理桥接。不能让云端去扫描家庭 LAN，也不能把云端注册列表称为 mDNS 扫描结果。AP 热点设置页与 BLE 配网另做配网固件和引导；本次未实现。

生产影子：`desired_version` 单调递增，`reported_version`、当前作品、亮度、方向、时间表、固件、存储、环境光分开记录。主题建议 `v1/workspaces/{wid}/devices/{did}/commands|acks|telemetry|usage`，设备证书限定自身主题 ACL。心跳 QoS0，命令/计量 QoS1，消费端使用命令/事件 ID 幂等。QoS1 可能重复，见[EMQX 文档](https://docs.emqx.com/en/emqx/latest/get-started/messaging/mqtt-concepts.html)。

### 模块二：内容管理、订阅推送与清分

预置青年先锋艺术、插画、摄影、国风、儿童涂鸦、古玩、动态光影。分类与标签分表，支持父子结构、中英名称；古玩内容记录器物年代、出处与授权来源，不能把器物年代等同于照片无版权。作品源文件与显示派生文件分离。

内容流程：`draft → processing → review → published → withdrawn`。上传到私有暂存区，检查格式/尺寸/病毒，剥离敏感 EXIF，生成缩略图、LCD sRGB 版本、电子纸抖动位图和横竖屏裁切预览，再人工或规则审核。个人儿童画默认私有，发布需明确同意。

播放清单不可变且有版本：排序、每项时长、展示时间窗、时区、卡纸、设备能力条件、媒体 checksum、授权 ID、签名/到期时间。商业排期显式带 IANA 时区，处理夏令时与时钟漂移；多设备显示不是硬实时同步，若需要同步另做校时和组播/时间戳播放。

| 收费类型 | MVP 之后的实现 | 必须锁定的规则 |
|---|---|---|
| 月/年订阅 | 套餐、设备席位、权益授予、续费/取消/宽限 | 个人与商业展示分开授权；套餐买的是明确权益 |
| 积分预付 | 积分账本、冻结/扣除/解冻、到期批次 | 与现金不同单位；不用浮点数，也不将购买积分直接视为创作者收入 |
| 按播放时长 | 设备累计有效秒数，云端聚合为使用记录 | 以合同定义有效播放；区间计量去重，不对每次心跳收费 |
| 按播放频次 | 每次满足最短展示阈值生成一次 play session | 不称为“观众曝光”；传感器存在检测只是辅助信号 |
| 单次授权/IP | 订单、付款、授权条款快照、交付凭证 | 支付成功由验签 webhook 决定，不能由浏览器跳转决定 |

计量事件：`event_id`、设备证书身份、`boot_id`、单调序号、`session_id`、授权版本、作品派生版本、累计播放秒数、起止时间、时间质量、传感器摘要。服务端做唯一约束、累计差分、离线时间上限与异常隔离。公网重传/乱序不能重复扣费。root 后的设备可伪造数据，雷达也不能单独防刷；商业高价值计量需交叉对账和争议期。

扣费事务：查唯一 usage key → 按生效价格快照计算 → 锁余额/离线预留 → 写复式分录 → 创建清分明细 → 标记事件 → 提交。网络通知走 outbox，失败可重试；余额不足按策略暂停收费内容并切回免费作品，不静默负债。离线设备发放限额租约，先冻结额度再消费，恢复后核销，超额/超期不计入创作者收益。

账本按币种或积分单位分别平衡，每笔借贷相等。退款写反向分录，历史不修改；支付、手续费、税、退款准备金和分账池分开记。收入确认与提现使用财务确认的科目政策，应用层只执行版本化规则。现金/积分余额是账本派生结果，可以有事务内维护的余额投影，Redis 不能是唯一资金依据。

清分规则使用整数 basis points，订单固定规则版本和权利持有人快照。举例可分配池 $10、创作者 7000bps、持有人 1000bps、平台 2000bps；只有合同约定有持有人份额时才分配。比例合计必须 10000，尾差采用确定性最大余数分配。70/30 是可配置商业假设，不是系统默认承诺。订阅按月明确收入池、合格播放权重与上限；先扣退款/约定费用，再分配；不按任意重复播放无限放大收益。提现采用待结算→已结算→可提现→付款中→已支付，保留审核、对账和退款冲回窗口。

### 模块三：内容编辑器与 AIGC

选择 **Konva/react-konva** 作为首版 2D 编辑器；围绕图片、文字、形状、卡纸、模版、裁切、图层和撤销/重做建设。不同时维护 Fabric 和 Konva 两套实现。

项目文档是版本化 JSON：目标像素尺寸、色彩空间、图层、素材引用、字体版本、裁切矩阵、文字样式、模版版本。浏览器负责交互，服务端根据同一 schema 生成最终高分辨率图；服务器字体、文字排版和裁切须与浏览器建立参考图比对。4K 目标采用代理图编辑，异步导出，避免中低端浏览器操作超大画布。

三条入口：个人照片/创作上传、平台模版、AI 文生图/图生图/扩图。先接一种支持商业使用的模型服务，再通过 provider adapter 扩展；保存供应商、模型版本、输入引用、提示词、参数、seed（如支持）、输出哈希与声明。付费样例需有适用的使用条款；不能把风格滤镜生成物自动承诺为可转让、独占的版权资产。

AI 状态机：`created → budget_reserved → queued → running → review → succeeded | failed | cancelled`。供应商 API key 只在服务端；任务幂等、并发/预算上限、超时与回调验签；超时但结果未知时先查供应商任务状态，避免盲重试造成二次成本。失败解冻额度，成功再入个人作品库。一键推屏也需通过格式、审核与授权检查，不能直接把任意生成 URL 发给设备。

验收编辑器：加载模版→上传照片→裁切→中英文字→保存 JSON→重新打开无丢失→导出与预览一致→推到不同宽高比设备。电子纸派生图须在云端按面板调色板转换，不能直接把 LCD JPG 当驱动缓存。

### 模块四：版权、交易与持有人分佣

将 **作品、权利、合同、授权、持有人、付款订单** 分开。作品买家不是自动成为全部著作权持有人；独占范围可以只限本平台/某地域/某用途/某期限。中国场景的许可范围及财产权转让需用对应合同明确；参见[国家版权局公布的著作权法第二十六至二十九条](https://www.ncac.gov.cn/xxfb/flfg/flfg_532/202103/t20210309_50530.html)。以下是产品/数据设计，合同有效性由上线时的合同审定流程确认。

```mermaid
stateDiagram-v2
  [*] --> Verified: 作品与权利证明审核
  Verified --> Listed: 发布报价与合同版本
  Listed --> Reserved: 原子保留独占权利范围
  Reserved --> Listed: 支付超时释放
  Reserved --> Active: 验证付款与合同完成
  Active --> PrivateDisplay: 仅持有人许可设备展示
  Active --> Relicensed: 合同允许再授权且持有人选择开放
  Relicensed --> PrivateDisplay: 停止新销售；存量授权按合同到期
  Active --> Disputed: 争议冻结
```

“独占/开放”是授权策略，不应只是 `artworks.is_exclusive` 开关。购买前校验冲突权利范围（地域、用途、期限、设备/平台）；独占预留与订单支付处理需锁同一权利范围。用事务锁+数据库约束阻止同一独占范围双卖。

开放转独占时不能立即撤销他人已购有效许可；先停止新售、等待存量终止或协商买断，再发独占权益。已有离线租约仍在有效期内时，界面展示“独占生效时间”，不能承诺一键全网立即下架。持有人开放再授权必须检查 `can_sublicense` 及其可授权范围，分账按授权/订单时快照，后续转让不重算历史收益。

凭证包括作品哈希、权利证明引用、合同版本/哈希、双方身份引用、权利范围、付款与交付时间、签名。平台电子证书仅是交易/记录凭证，哈希上链也不能替代创作者权利证明或行政登记。

媒体防护：私有原件、短期签名 URL、TLS、每设备密钥封装的内容密钥、AES-GCM 文件加密、密钥轮换/撤销、可选可追溯水印。完整性校验与加密不是一回事；照片/静图不必为了“防盗”强行视频切片。端侧解密展示仍有截图、拍摄、root 等风险，不能承诺绝对防复制。本次演示缓存为**明文 SVG/JPEG**，不应用于真实付费作品。

## 核心数据模型（生产目标）

所有租户业务表带 `workspace_id`，查询与关联均校验租户，关键关联采用组合外键或 PostgreSQL RLS。所有时间存 UTC timestamptz，保留排期时区；金额 bigint 最小货币单位+currency，积分 bigint+unit，不混算。UUID/ULID 用于外部 ID。

| 实体 | 关键字段/关联 | 约束或用途 |
|---|---|---|
| users | id, locale, identity_provider_sub | provider+subject 唯一 |
| workspaces / workspace_members | owner_id; workspace_id,user_id,role | 成员对唯一；owner/admin/curator/creator/viewer |
| devices / device_credentials | sn,workspace_id,model,capabilities,certificate_id | SN 唯一；凭证可轮换/撤销，token 只存哈希 |
| device_pairings | device_id,code_hash,expires_at,consumed_at | 一次性、限速；认领需物理证明 |
| device_groups / memberships | workspace_id,group_id,device_id | 支持一台设备多组；与当前字符串分组不同 |
| device_shadows | device_id,desired_version,reported_version,desired,reported | device 唯一，版本单调 |
| device_commands | device_id,command_id,desired_version,payload_hash,status,expires_at | command_id 唯一；尝试与 ACK 独立留痕 |
| artworks / artwork_versions | creator_id,source,visibility,status; version,content_hash | 发布版本不可变，当前版本可引用 |
| artwork_assets | version_id,storage_key,width,height,mime,checksum,profile | 原件/预览/LCD/电子纸变体 |
| categories / tags / artwork_tags | slug,parent_id,name_zh,name_en | slug 唯一；多对多标签 |
| playlists / playlist_versions / playlist_items | workspace_id,version,artwork_version_id,position,duration | 已下发版本不可变；排序唯一 |
| schedules / deployments | playlist_version,group_id,start_at,end_at,time_zone,status | 每设备单独记录下发结果 |
| editor_projects / templates | schema_version,canvas_json,asset_refs,version | 自动保存、回滚、字体/素材来源可追溯 |
| generation_jobs | idempotency_key,provider_job_id,state,budget,input_hash | 幂等 key 唯一；成本预留与实际扣除关联 |
| products / prices | license_scope,billing_model,currency,amount,effective_at | 历史价格版本不改写 |
| orders / order_items | buyer_workspace,status,price_snapshot,rights_snapshot | 回调才改付款状态；条款快照不变 |
| payments / payment_events | provider,payment_id,event_id,signature_status | provider+event_id 唯一，重复 webhook 无副作用 |
| subscriptions / entitlements | plan,period,status; subject,scope,validity,source_order | 下发与下载都检查权益，不只靠 UI 按钮 |
| usage_events | device_id,boot_id,seq,event_id,cumulative_seconds,received_at | event_id 与 device+boot+seq 唯一；按月分区 |
| rated_usage | usage_key,price_version,units,amount,currency,state | usage_key 唯一，防重复计费 |
| ledger_accounts / ledger_transactions / ledger_entries | currency,account_id,debit,credit,source_key,reversal_of | 每事务借贷平衡；source_key 唯一；不可改历史 |
| wallet_reservations | account_id,amount,expires_at,state,source_key | 离线/AI 预留额度，不能重复释放 |
| royalty_rules / royalty_snapshots | participants,bps,effective_at,contract_id | 合计 10000；每订单/计量关联固定快照 |
| settlement_periods / settlement_items / payouts | period,beneficiary,amount,state,ledger_tx_id | 清分与提现分离，provider payout_id 唯一 |
| ip_assets / rights_grants | artwork_version,proofs,rights_type,territory,usage,term,exclusivity,can_sublicense | 不把版权压成“current_owner”一列 |
| contracts / ip_transfers | parties,scope,version,document_hash,status | 转让指定财产权范围；保留链条与争议状态 |
| license_leases | grant_id,device_id,not_before,expires_at,key_version,quota | 离线期限/预算与撤销影响可查询 |
| outbox_events / audit_events | aggregate_id,type,payload,processed_at; actor,action,target | 事务消息可靠转发；高价值操作可审计 |

当前 SQLite 实际有 `devices`、`artworks`、`commands`、`playback_events`、`saved_playlists`、`playlist_items`，以及多屏的 `screen_groups`、`screen_group_slots`、`screen_scenes`、`wall_deployments`、`wall_tiles`；单租户、无支付、无正式授权。作品、列表、布局和场景有编辑版本号，旧数据会增量升级。`playback_events.billable=0` 固定，不进行真实扣费。生产 schema 应经迁移与约束测试逐步引入，不能将上表视为已经实现。

## 后续接入与上线门槛

1. 先将真实屏幕通过 kiosk 打开设备本地播放器，完成色彩、温升、断电、缓存和 72 小时运行验证。
2. 再做 OIDC 登录、多租户隔离、设备证书和 HTTPS/MQTT TLS；当前本机无登录版不能直接暴露公网。
3. PostgreSQL/Alembic、媒体私有桶、命令 outbox 与可观测性完成后，才开始多用户试用。
4. 编辑器与一种 AI 服务建立成本闭环，再接一个支付渠道的 sandbox。
5. 先卖明确展示许可和订阅；IP 转让/独占交易在合同、冲突检测、存量许可和争议机制完成后上线。

详细排期与每项完成定义见 [tasks.md](tasks.md)。
