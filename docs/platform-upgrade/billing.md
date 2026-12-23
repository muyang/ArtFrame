# Miowl 平台升级：统一收款账本（当前实现）

日期：2026-12-23  
状态：G0/G1 部分实现；Stripe Checkout 代码已接入但生产尚未配置密钥，退款尚未实现。

## 已实现

- `billing_orders`：一笔购买/收费事实，产品类型（当前仅 membership，后续 space / ai）、付款方、来源记录、金额与币种、状态、支付方式、提供方引用、来源元数据。
- `billing_transactions`：订单下的实际收款/退款流水，可有多笔。
- API 管理员确认会员续费成功后，自动写入一笔 `status=paid` 的会员订单和一笔 payment 流水；`UNIQUE(product, source_ref)` 防止同一续费被重复记账。
- 迁移 `021_billing_ledger` 建表，并把迁移前已确认的会员续费回填到账本。
- 后台“商店与销售 › 收款与账单”：查看已收款订单、累计实收、支付方式、来源引用，导出 CSV。
- 试点数据中的“已确认付款家庭/金额”改为从 `billing_orders` 读取，不再直接读 `member_renewals`。

## Stripe Checkout（代码已接入，未配置即关闭）

- 配置两个环境变量后才启用：`ARTFRAME_STRIPE_SECRET_KEY`、`ARTFRAME_STRIPE_WEBHOOK_SECRET`。可选 `ARTFRAME_BILLING_RETURN_URL`；未设置时使用 `ARTFRAME_WEB_ORIGINS` 第一项。
- Webhook 地址：`POST /api/v1/billing/stripe/webhook`。Stripe 控制台添加 `checkout.session.completed`、`checkout.session.async_payment_succeeded` 和 `checkout.session.expired`。签名验证失败返回 400；未配置返回 503。
- 会员页选择套餐时，若已配置则显示“在线支付”（Stripe Checkout），同时保留“线下转账申请”。在线支付入口是 `POST /api/v1/membership/checkout`。
- 创建结账时先写 `pending` 订单，再创建 Stripe Checkout Session；Webhook 验证会话、金额和币种后，才把订单改为 `paid`、写入 payment 流水并延长会员。浏览器返回成功页不会直接授予天数。
- 重复 Webhook 幂等；过期会话把仍为 pending 的订单改为 `cancelled`。会员页“支付记录”显示 pending / paid，可继续未完成的结账。
- 当前没有退款接口、Stripe 客户门户、税务或自动续费；也没有空间和创作者 AI 的购买流程。`status` 与 `billing_transactions.kind` 已为退款预留。

## 下一步（等待外部输入）

1. 把 Stripe 测试/生产密钥和 webhook secret 配到服务器，完成一笔测试支付和一次真实小额支付。
2. 实现退款和会员天数冲回规则，写入 `kind=refund` 流水。
3. 为空间订阅和创作者 AI 套餐增加订单来源与权益授予。
4. 在管理员财务页增加按产品、状态和日期的筛选、对账与收据邮件。

## 数据口径

- 金额以最小货币单位存储（人民币为分）；同一订单可能跨币种记录。
- 账本只记已发生和已确认的事实；pending 订单不计入实收。
- 财务页目前只读；任何手工修改必须通过新的、有审计的接口，不在数据库里直接改。
