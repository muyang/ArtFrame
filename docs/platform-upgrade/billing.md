# Miowl 平台升级：统一收款账本（当前实现）

日期：2026-12-23  
状态：G0/G1 部分实现；Stripe Checkout 与全额退款代码已接入，生产尚未配置 Stripe 密钥，线下退款可用；内部账本一致性检查已上线。

## 已实现

- `billing_orders`：一笔购买/收费事实，产品类型（membership / space / ai）、付款方、来源记录、金额与币种、状态、支付方式、提供方引用、来源元数据。
- `billing_transactions`：订单下的实际收款/退款流水，可有多笔。
- API 管理员确认会员续费成功后，自动写入一笔 `status=paid` 的会员订单和一笔 payment 流水；`UNIQUE(product, source_ref)` 防止同一续费被重复记账。
- 迁移 `021_billing_ledger` 建表，并把迁移前已确认的会员续费回填到账本。
- 后台“商店与销售 › 收款与账单”：查看已收款订单、累计实收、支付方式、来源引用，导出 CSV；已收款会员订单可发起全额退款；顶部显示内部账本检查。
- 内部账本检查 `GET /api/v1/admin/billing/reconciliation`：逐笔对比订单状态与成功付款/退款流水，检查金额、重复流水、币种、订单所属账户、收款/退款时间等内部差异；**不代表 Stripe/银行外部对账**，外部对账需要真实交易账户。
- 试点数据中的“已确认付款家庭/金额”改为从 `billing_orders` 读取，不再直接读 `member_renewals`。

## Stripe Checkout（代码已接入，未配置即关闭）

- 可配置两个环境变量：`ARTFRAME_STRIPE_SECRET_KEY`、`ARTFRAME_STRIPE_WEBHOOK_SECRET`；也可由管理员在“收款与账单 › Stripe 在线收款”保存，后台保存优先，清空后回退环境变量。可选 `ARTFRAME_BILLING_RETURN_URL`；未设置时使用 `ARTFRAME_WEB_ORIGINS` 第一项。后台只返回密钥末四位和来源，不返回完整密钥。
- Webhook 地址：`POST /api/v1/billing/stripe/webhook`。Stripe 控制台添加 `checkout.session.completed`、`checkout.session.async_payment_succeeded` 和 `checkout.session.expired`。签名验证失败返回 400；未配置返回 503。
- 会员页选择套餐时，若已配置则显示“在线支付”（Stripe Checkout），同时保留“线下转账申请”。在线支付入口是 `POST /api/v1/membership/checkout`。
- 创建结账时先写 `pending` 订单，再创建 Stripe Checkout Session；Webhook 验证会话、金额和币种后，才把订单改为 `paid`、写入 payment 流水并延长会员。浏览器返回成功页不会直接授予天数。
- 重复 Webhook 幂等；过期会话把仍为 pending 的订单改为 `cancelled`。会员页“支付记录”显示 pending / paid / cancelled / refunded，可继续未完成的结账。

## 空间订单（手工确认）

- 空间开通时生成 `product=space`、`provider=manual` 的部署费与首月订单，进入同一账本。
- 后台“收款与账单”对 pending 的空间订单提供“确认收款”，接口 `POST /api/v1/admin/billing/orders/{order_id}/mark-paid`，必须填写收款参考号；写入 payment 流水。
- 部署费订单确认后，空间从 `onboarding` 变为 `active`；月费订单确认后不改变空间状态。
- 已启用空间可手动生成下一期月费订单；当前月费仍为 pending 时禁止生成。
- 空间订单目前只支持手工确认，不走 Stripe Checkout；暂停、恢复、结束已实现，自动续费尚未实现。
- AI Studio 订单为 `product=ai`、`owner_type=user`：管理员录入收款参考号后直接生成已收款订单与 30 天订阅；超额额度包为 `product=ai_pack`，加到当前 Studio 订阅期；目前没有在线购买、续费或 AI 订单退款。
- 艺术家收入池试算从 `billing_transactions` 读取 `v3` 工作区的会员收款/退款，支付费率与税率是试算输入；它不创建账本订单，也不修改旧版税结算单。

## 退款（全额，仅管理员）

- 入口：后台“收款与账单”中已收款的会员订单 → “退款”。接口 `POST /api/v1/admin/billing/orders/{order_id}/refund`。
- 只支持全额退款；每次退款写入一条 `kind=refund` 流水，订单改为 `refunded`，已收款统计随之剔除。
- Stripe 订单会先在 Stripe 发起退款（以订单 id 为幂等键），成功后才是本地记账；Stripe 拒绝或未配置密钥时订单保持已收款。
- 线下确认的订单只记录退款流水，不移动资金；管理员需要自行退回款项，可填退款参考号。
- 默认同时从会员期限扣除该订单对应的天数；也可勾掉“扣除会员天数”保留权益。退款政策尚未经过法律审阅，当前动作只开放给管理员。
- 尚无 Stripe 客户门户、税务、自动续费、部分退款和 Stripe 后台退款回调；空间和 AI Studio 目前只有管理员手工确认，在线购买尚未实现。

## 下一步（等待外部输入）

1. 把 Stripe 测试/生产密钥和 webhook secret 配到服务器，完成一笔测试支付、一次真实小额支付和一次退款。
2. 法律/财务确认正式退款期限和会员冲回规则，再决定是否对外公开。
3. 为空间订阅和创作者 AI 套餐增加订单来源与权益授予。
4. 在管理员财务页增加按产品、状态和日期的筛选、与 Stripe/银行的外部对账、收据邮件和 Stripe 后台退款回调（内部账本检查已实现）。

## 数据口径

- 金额以最小货币单位存储（人民币为分）；同一订单可能跨币种记录。
- 账本只记已发生和已确认的事实；pending 订单不计入实收。
- 财务页的退款是唯一写操作，全部写入退款流水和审计日志；其他手工修改必须通过新的、有审计的接口，不在数据库里直接改。
- 退款后会员扣回天数按订单实际天数处理；若订单本身已让会员过期，负调整会继续减少期限。
- 空间订单为 `product=space`、`provider=manual`：部署费与月费分别入账；待付款订单在“收款与账单”确认收款；部署费确认后空间启用。
