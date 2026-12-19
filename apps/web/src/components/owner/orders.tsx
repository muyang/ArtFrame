'use client';
/** My frames > Orders: frames ordered on the website, where each order is, and cancelling one that is still new. */
import {useState} from 'react';
import {useLocale, useTranslations} from 'next-intl';
import {Check, PackageOpen, Truck} from 'lucide-react';
import {api, errorKey, formatMoney, formatTime} from '@/lib/api';
import {Order, ORDER_STEPS, pick} from '../store/store-data';

export function OrdersView({orders, onChanged, onNotice, quiet = false}: {
  orders: Order[] | null; onChanged: () => Promise<void>; onNotice: (key: string) => void;
  /** Something else is on the page (collected editions): say nothing while there are no frame orders. */
  quiet?: boolean;
}) {
  const t = useTranslations();
  const locale = useLocale();
  const [busy, setBusy] = useState('');
  async function cancel(order: Order) {
    if (!window.confirm(t('orderCancelConfirm', {number: order.number}))) return;
    setBusy(order.id);
    try {await api(`/api/store/orders/${order.id}/cancel`, {}); onNotice('orderCancelled'); await onChanged();}
    catch (e) {onNotice(errorKey(e)); await onChanged();} finally {setBusy('');}
  }
  if (!orders) return <div className="empty"><p>{t('loading')}</p></div>;
  if (!orders.length && quiet) return null;
  if (!orders.length) return <div className="empty"><PackageOpen size={30} strokeWidth={1.5}/><p>{t('ordersNone')}</p>
    <a className="button primary" href={`/${locale}/frames`}>{t('ordersShop')}</a></div>;
  return <div className="order-list">{orders.map(o => {
    const reached = ORDER_STEPS.indexOf(o.status);
    const stamps = [o.created_at, o.confirmed_at, o.shipped_at, o.delivered_at];
    return <article key={o.id} className={`order-card ${o.status}`}>
      <header>
        <div><h3>{pick(locale, o.product_name_zh, o.product_name_en)} × {o.quantity}</h3>
          <p className="muted">{t('orderNumber')} {o.number} · {formatTime(locale, o.created_at)}</p></div>
        <strong className="order-total">{formatMoney(locale, o.total_cents)}</strong>
      </header>
      {o.status === 'cancelled'
        ? <p className="order-cancelled">{t(o.cancelled_by === 'admin' ? 'orderCancelledByUs' : 'orderCancelledByYou')} · {formatTime(locale, o.cancelled_at)}</p>
        : <ol className="order-steps">{ORDER_STEPS.map((step, i) => <li key={step} className={i < reached ? 'done' : i === reached ? 'current' : ''}>
          <span className="order-dot">{i <= reached ? <Check size={13}/> : null}</span>
          <strong>{t(`orderStatus_${step}`)}</strong>{i <= reached && stamps[i] ? <small>{formatTime(locale, stamps[i])}</small> : null}
        </li>)}</ol>}
      {o.status === 'new' && <p className="help-text">{t('orderNewHint', {phone: o.phone})}</p>}
      {o.tracking && <p className="order-tracking"><Truck size={16}/>{t('orderTracking')}: <strong>{o.tracking}</strong></p>}
      <dl className="order-meta"><div><dt>{t('buyName')}</dt><dd>{o.contact_name} · {o.phone}</dd></div><div><dt>{t('buyAddress')}</dt><dd>{o.address}</dd></div>
        {o.note && <div><dt>{t('buyNote')}</dt><dd>{o.note}</dd></div>}</dl>
      {o.status === 'new' && <button className="button small" disabled={busy === o.id} onClick={() => void cancel(o)}>{t('orderCancel')}</button>}
    </article>;
  })}</div>;
}
