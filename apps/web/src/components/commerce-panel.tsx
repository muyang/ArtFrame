'use client';

import {useCallback, useEffect, useRef, useState} from 'react';
import {useLocale, useTranslations} from 'next-intl';
import {Coins, FileCheck2, Monitor, ReceiptText, Send, ShieldCheck, Wallet} from 'lucide-react';
import {api, type Device, errorKey, mediaUrl} from '@/lib/api';

type Buyer = 'workspace' | 'guest';
type Plan = {id: string; amount: number; days: number; seats: number};
type Offer = {amount: number; right_type: string; days: number | null; seller: string | null; parent: string | null};
type Asset = {artwork_id: string; policy: string; rate: number; title_zh: string; title_en: string; image_url: string; offers: Offer[]};
type Order = {id: string; kind: string; product: string; amount: number; status: string; quote: {right_type?: string}; created_at: number};
type Grant = {id: string; right_type: string; title_zh: string; title_en: string; expires_at: number | null; shared_price: number | null; revoked: number; terms_hash: string};
type Subscription = {order_id: string; plan: string; seats: number; starts_at: number; ends_at: number; refunded: number};
type Commerce = {
  balance: number; assets: Asset[]; plans: Plan[]; orders: Order[]; grants: Grant[];
  subscriptions: Subscription[]; active_plan: Subscription | null; seats: string[];
  month: string; ledger: {id: string; kind: string; amount: number; created_at: number}[];
  earnings: {account: string; amount: number}[];
  usage: {command_id: string; bucket: number; artwork_id: string; device_id: string; seconds: number; charged: number}[];
};
const sections = ['billing', 'market', 'orders', 'earnings'] as const;

export default function CommercePanel({devices}: {devices: Device[]}) {
  const t = useTranslations(), locale = useLocale();
  const [section, setSection] = useState<(typeof sections)[number]>('billing');
  const [buyer, setBuyer] = useState<Buyer>('workspace');
  const [data, setData] = useState<Commerce | null>(null);
  const [month, setMonth] = useState('');
  const [deviceId, setDeviceId] = useState('');
  const [seatSelection, setSeatSelection] = useState<string[] | null>(null);
  const [shares, setShares] = useState<Record<string, string>>({});
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const request = useRef(0);
  const pending = useRef<{signature: string; key: string} | null>(null);
  const date = (timestamp: number) => new Intl.DateTimeFormat(locale, {dateStyle: 'medium'}).format(timestamp * 1000);
  const name = (item: {title_zh: string; title_en: string}) => locale === 'zh' ? item.title_zh : item.title_en;
  const bound = devices.filter(item => item.is_bound);
  const readyDevice = bound.find(item => item.id === deviceId && item.is_online && item.capabilities.includes('billing_v1'));
  const load = useCallback(async () => {
    const current = ++request.current;
    try {
      const state = await api<Commerce>(`/api/commerce/dashboard?${new URLSearchParams({buyer, ...(month ? {month} : {})})}`);
      if (current === request.current) setData(state);
    } catch (err) {if (current === request.current) setError(errorKey(err));}
  }, [buyer, month]);
  useEffect(() => {
    void load();
    const timer = window.setInterval(() => void load(), 3500);
    return () => {request.current++; window.clearInterval(timer);};
  }, [load]);

  async function perform(action: () => Promise<void>, success?: string) {
    if (busy) return;
    setBusy(true); setError(''); setNotice('');
    try {await action(); if (success) setNotice(success); await load();}
    catch (err) {setError(errorKey(err));}
    finally {setBusy(false);}
  }
  function openOrder(kind: string, product: string, right_type?: string) {
    void perform(async () => {
      const payload = {buyer, kind, product, ...(right_type ? {right_type} : {})};
      const signature = JSON.stringify(payload);
      const key = pending.current?.signature === signature ? pending.current.key : crypto.randomUUID();
      pending.current = {signature, key};
      await api('/api/commerce/orders', {...payload, request_key: key});
      pending.current = null;
      setSection('orders');
    }, 'billingOrderCreated');
  }
  function orderAction(order: Order, action: 'confirm-test' | 'cancel' | 'refund-test') {
    void perform(async () => {
      const result = await api<Order>(`/api/commerce/orders/${order.id}/${action}`, {buyer});
      if (action === 'confirm-test' && result.status !== 'paid') throw new Error('billingOrderExpired');
    }, action === 'confirm-test' ? 'billingOrderPaid' : action === 'refund-test' ? 'billingOrderRefunded' : 'billingOrderCancelled');
  }
  const orderName = (order: Order) => {
    if (order.kind === 'topup') return t('billingTopup');
    if (order.kind === 'plan') return t(`billing_${order.product}`);
    const asset = data?.assets.find(item => item.artwork_id === order.product);
    return (asset ? name(asset) : order.product) + ' · ' + t(`billing_right_${order.quote.right_type}`);
  };
  const statusMessage = (key: string) => t(t.has(key) ? key : 'requestError');
  const seats = seatSelection || data?.seats || [];
  const onlineChoice = <label className="field-label">{t('selectFrame')}<select value={deviceId} onChange={e => setDeviceId(e.target.value)}>
    <option value="">{t('chooseFrame')}</option>{bound.map(item => <option key={item.id} value={item.id} disabled={!item.is_online || !item.capabilities.includes('billing_v1')}>{item.name} · {t(item.is_online ? 'online' : 'offline')}</option>)}
  </select></label>;

  return <section className="commerce-panel">
    <div className="commerce-wallet">
      <div><p>{t('billingTestCredits')}</p><strong>{data ? data.balance.toLocaleString(locale) : '—'}</strong><span>{t('billingSandboxHint')}</span></div>
      <label className="field-label">{t('billingTestAccount')}<select disabled={busy} value={buyer} onChange={e => {
        request.current++; setBuyer(e.target.value as Buyer); setData(null); setSeatSelection(null); setError(''); setNotice('');
      }}><option value="workspace">{t('billingWorkspace')}</option><option value="guest">{t('billingGuest')}</option></select></label>
      <button className="button primary" disabled={busy || !data} onClick={() => openOrder('topup', 'test_credits_250')}><Wallet size={17}/>{t('billingTopupAction')}</button>
    </div>
    <nav className="commerce-tabs" aria-label={t('rights')}>{sections.map(value => <button type="button" key={value} className={section === value ? 'selected' : ''} aria-pressed={section === value} onClick={() => {setSection(value); setError(''); setNotice('');}}>{t(`billing_tab_${value}`)}</button>)}</nav>
    {error && <p className="form-error" role="alert">{statusMessage(error)}</p>}
    {notice && <p className="commerce-notice" role="status">{statusMessage(notice)}</p>}
    {!data ? <div className="empty">{t('loading')}</div> : <>
      {section === 'billing' && <>
        <div className="section-heading"><h2>{t('billingPlans')}</h2>{data.active_plan && <span className="status applied">{t('billingPlanActive', {date: date(data.active_plan.ends_at)})}</span>}</div>
        <div className="commerce-grid">{data.plans.map(plan => <article className="commerce-card" key={plan.id}>
          <Coins size={20}/><h3>{t(`billing_${plan.id}`)}</h3><p>{t('billingPlanLimits', {seats: plan.seats, days: plan.days})}</p><strong>{t('billingCreditAmount', {amount: plan.amount})}</strong>
          <button className="button" disabled={busy} onClick={() => openOrder('plan', plan.id)}>{t('billingCreateOrder')}</button>
        </article>)}</div>
        {!!data.subscriptions.length && <div className="commerce-subscriptions">{data.subscriptions.map(plan => <span key={plan.order_id}>{t(`billing_${plan.plan}`)} · {date(plan.starts_at)} – {date(plan.ends_at)}{plan.refunded ? ` · ${t('billing_status_refunded')}` : ''}</span>)}</div>}
        {buyer === 'workspace' && data.active_plan && <section className="commerce-section">
          <div className="section-heading"><h2>{t('billingSeats')}</h2><span>{seats.length} / {data.active_plan.seats}</span></div>
          <div className="commerce-seat-list">{bound.map(item => <label key={item.id} className="checkbox-label"><input type="checkbox" checked={seats.includes(item.id)} onChange={event => setSeatSelection(event.target.checked ? [...seats, item.id] : seats.filter(id => id !== item.id))}/>{item.name}</label>)}</div>
          <button className="button" disabled={busy || !seatSelection || seats.length > data.active_plan.seats} onClick={() => void perform(async () => {
            await api('/api/commerce/seats', {device_ids: seats}, 'PUT'); setSeatSelection(null);
          }, 'billingSeatsSaved')}>{t('billingSaveSeats')}</button>
        </section>}
      </>}
      {section === 'market' && <>
        <div className="section-heading"><h2>{t('billingCatalog')}</h2>{buyer === 'workspace' && onlineChoice}</div>
        <div className="commerce-grid">{data.assets.map(asset => <article className="commerce-card commerce-art" key={asset.artwork_id}>
          <img src={mediaUrl(asset.image_url)} alt=""/><h3>{name(asset)}</h3><p>{t(`billing_policy_${asset.policy}`, {amount: asset.rate})}</p>
          {asset.offers.map(offer => <button className="button" key={offer.right_type} disabled={busy} onClick={() => openOrder('rights', asset.artwork_id, offer.right_type)}>
            <FileCheck2 size={15}/>{t(`billing_right_${offer.right_type}`)} · {t('billingCreditAmount', {amount: offer.amount})}
          </button>)}
          {asset.policy === 'license' && !asset.offers.length && <span className="status">{t('billingNoOffer')}</span>}
          {buyer === 'workspace' && <button className="button primary" disabled={busy || !readyDevice} onClick={() => void perform(async () => {
            await api('/api/devices/push', {device_id: readyDevice?.id, artwork_id: asset.artwork_id, matte_style: 'none'});
          }, 'billingPushSent')}><Send size={15}/>{t('billingTestPush')}</button>}
        </article>)}</div>
        {buyer === 'workspace' && <p className="help-text">{t('billingPlaybackHint')}</p>}
        <section className="commerce-section"><div className="section-heading"><h2>{t('billingMyGrants')}</h2></div>
          {!data.grants.length && <p>{t('billingNoGrants')}</p>}
          {data.grants.map(grant => <article className="commerce-line" key={grant.id}>
            <ShieldCheck size={18}/><div><strong>{name(grant)}</strong><p>{t(`billing_right_${grant.right_type}`)} · {grant.expires_at ? date(grant.expires_at) : t('billingNoExpiry')} {grant.revoked ? `· ${t('billing_status_refunded')}` : ''}</p><code title={grant.terms_hash}>{grant.terms_hash.slice(0, 16)}</code></div>
            {grant.right_type === 'ownership' && !grant.revoked && <div className="commerce-sharing">
              <label className="field-label">{t('billingResalePrice')}<input type="number" min={10} max={5000} value={shares[grant.id] ?? grant.shared_price ?? 40} onChange={e => setShares(current => ({...current, [grant.id]: e.target.value}))}/></label>
              <button className="button" disabled={busy} onClick={() => void perform(async () => {
                await api(`/api/commerce/grants/${grant.id}/sharing`, {buyer, price: Number(shares[grant.id] ?? grant.shared_price ?? 40)}, 'PATCH');
              }, 'billingSharingSaved')}>{t('billingOpenSharing')}</button>
              {grant.shared_price && <button className="button" disabled={busy} onClick={() => void perform(async () => {
                await api(`/api/commerce/grants/${grant.id}/sharing`, {buyer, price: null}, 'PATCH');
              }, 'billingSharingSaved')}>{t('billingCloseSharing')}</button>}
            </div>}
          </article>)}
        </section>
      </>}
      {section === 'orders' && <section className="commerce-section"><div className="section-heading"><h2><ReceiptText size={19}/> {t('billing_tab_orders')}</h2></div>
        {!data.orders.length && <div className="empty">{t('billingNoOrders')}</div>}
        {data.orders.map(order => <article className="commerce-line" key={order.id}>
          <div><strong>{orderName(order)}</strong><p>{date(order.created_at)} · {t('billingCreditAmount', {amount: order.amount})}</p></div>
          <span className="status">{t(`billing_status_${order.status}`)}</span>
          {order.status === 'pending' && <><button className="button primary" disabled={busy} onClick={() => orderAction(order, 'confirm-test')}>{t('billingConfirmPayment')}</button><button className="button" disabled={busy} onClick={() => orderAction(order, 'cancel')}>{t('cancel')}</button></>}
          {order.status === 'paid' && <button className="button" disabled={busy} onClick={() => orderAction(order, 'refund-test')}>{t('billingRefundTest')}</button>}
        </article>)}
      </section>}
      {section === 'earnings' && <>
        <section className="commerce-section"><div className="section-heading"><h2>{t('billingRoyaltyStatement')}</h2><label className="field-label">{t('billingStatementMonth')}<input type="month" value={month || data.month} onChange={e => {setMonth(e.target.value); setError('');}}/></label></div>
          {data.earnings.map(row => <div className="commerce-line" key={row.account}><strong>{row.account === 'royalty:studio' ? 'Miowl ArtFrame Studio' : t(`billing_${row.account.slice(8)}`)}</strong><span>{t('billingCreditAmount', {amount: row.amount})}</span></div>)}
          {!data.earnings.length && <p>{t('billingNoEarnings')}</p>}
          <button className="button" disabled={busy} onClick={() => void perform(async () => {await api('/api/commerce/subscription-pools/settle-test', {});}, 'billingSettleDone')}>{t('billingSettlePools')}</button>
        </section>
        <section className="commerce-section"><h2>{t('billingUsage')}</h2>
          {!data.usage.length && <p>{t('billingNoUsage')}</p>}
          {data.usage.map(row => <div className="commerce-line" key={`${row.command_id}:${row.bucket}`}><Monitor size={16}/><strong>{row.device_id}</strong><span>{row.seconds}s · {t('billingCreditAmount', {amount: row.charged})}</span></div>)}
        </section>
        <section className="commerce-section"><h2>{t('billingLedger')}</h2>
          {data.ledger.map(row => <div className="commerce-line" key={row.id}><strong>{t(`billing_entry_${row.kind}`)}</strong><span>{date(row.created_at)} · {row.amount > 0 ? '+' : ''}{row.amount}</span></div>)}
        </section>
      </>}
    </>}
  </section>;
}
