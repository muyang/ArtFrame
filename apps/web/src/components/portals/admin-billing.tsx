'use client';
/** The finance view of the unified payment ledger. */
import {useCallback, useEffect, useState} from 'react';
import {useLocale, useTranslations} from 'next-intl';
import {Download} from 'lucide-react';
import {api, downloadFile, errorKey, formatTime} from '@/lib/api';
import Modal from '../modal';
import {Kpi} from '../shell/ui';

type Order = {id: string; number: string; owner_type: string; owner_id: string; product: string; source_ref: string;
  description_zh: string; description_en: string; amount_cents: number; currency: string; status: string; provider: string;
  provider_ref: string; created_at: number; paid_at: number | null; owner_name: string; created_by_email: string | null};
type Billing = {items: Order[]; totals: {currency: string; orders: number; cents: number}[]; total: number};

export function BillingPanel({onNotice}: {onNotice: (k: string) => void}) {
  const t = useTranslations();
  const locale = useLocale();
  const [data, setData] = useState<Billing | null>(null);
  const [refunding, setRefunding] = useState<Order | null>(null);
  const [markingPaid, setMarkingPaid] = useState<Order | null>(null);
  const load = useCallback(async () => {
    try {setData(await api<Billing>('/api/admin/billing/orders'));} catch (e) {onNotice(errorKey(e));}
  }, [onNotice]);
  useEffect(() => {void load();}, [load]);
  const money = (cents: number, currency: string) => new Intl.NumberFormat(locale === 'zh' ? 'zh-CN' : 'en-US',
    {style: 'currency', currency}).format(cents / 100);
  const paid = data?.totals.reduce((sum, row) => sum + row.orders, 0) || 0;
  const total = data?.totals.length ? data.totals.map(row => money(row.cents, row.currency)).join(' · ') : money(0, 'CNY');
  const description = (row: Order) => locale === 'zh' ? row.description_zh || row.description_en : row.description_en || row.description_zh;
  return <section>
    <div className="toolbar">
      <p className="muted toolbar-note">{t('adminIntro_billing')}</p>
      <button className="button primary toolbar-end" onClick={() => void downloadFile('/api/admin/billing/orders.csv', 'miowl-billing-orders.csv').catch(e => onNotice(errorKey(e)))}>
        <Download size={16}/>{t('usageExport')}</button>
    </div>
    {data && <section className="kpi-grid">
      <Kpi label={t('billingPaidOrders')} value={paid} sub={`${data.total} ${t('billingOrderTotal')}`}/>
      <Kpi label={t('billingPaidTotal')} value={total}/>
    </section>}
    <div className="list-table" style={{'--cols': 'minmax(120px,.9fr) minmax(180px,1.5fr) minmax(140px,1.2fr) minmax(96px,.8fr) minmax(128px,1fr) minmax(96px,.8fr)'} as React.CSSProperties}>
      <div className="list-row head"><span>{t('billingWhen')}</span><span>{t('billingDescription')}</span><span>{t('billingOwner')}</span><span>{t('billingAmount')}</span><span>{t('billingProvider')}</span><span>{t('billingStatus')}</span></div>
      {!data ? <p className="list-empty">{t('loading')}</p>
        : data.items.length === 0 ? <p className="list-empty">{t('billingEmpty')}</p>
        : data.items.map(row => <div key={row.id} className="list-row">
          <span>{formatTime(locale, row.paid_at || row.created_at)}<small>{row.number}</small></span>
          <span>{description(row)}<small>{row.product}</small></span>
          <span>{row.owner_name || row.owner_id}</span>
          <span className="num"><strong>{money(row.amount_cents, row.currency)}</strong></span>
          <span>{t(`billingProvider_${row.provider}`)}<small>{row.provider_ref}</small></span>
          <span><span className={`tag ${row.status === 'paid' ? 'tag-approved' : row.status === 'pending' ? 'tag-pending' : row.status === 'refunded' ? 'tag-bad' : 'tag-muted'}`}>{t(`billingStatus_${row.status}`)}</span>{row.status === 'paid' && row.product === 'membership' && <button type="button" className="button small billing-refund-button" onClick={() => setRefunding(row)}>{t('billingRefund')}</button>}{row.status === 'pending' && row.product === 'space' && row.provider === 'manual' && <button type="button" className="button small billing-refund-button" onClick={() => setMarkingPaid(row)}>{t('billingMarkPaid')}</button>}</span>
        </div>)}
    </div>
    {refunding && <RefundDialog order={refunding} onClose={() => setRefunding(null)} onDone={async () => {setRefunding(null); await load();}} onNotice={onNotice}/>}
    {markingPaid && <MarkPaidDialog order={markingPaid} onClose={() => setMarkingPaid(null)} onDone={async () => {setMarkingPaid(null); await load();}} onNotice={onNotice}/>}
  </section>;
}

function RefundDialog({order, onClose, onDone, onNotice}: {order: Order; onClose: () => void; onDone: () => Promise<void>; onNotice: (k: string) => void}) {
  const t = useTranslations();
  const [reason, setReason] = useState('');
  const [reference, setReference] = useState('');
  const [removeDays, setRemoveDays] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  async function submit(event: React.FormEvent) {
    event.preventDefault(); setBusy(true); setError('');
    try {
      await api(`/api/admin/billing/orders/${order.id}/refund`, {reason: reason.trim(), reference: reference.trim(), remove_membership_days: removeDays});
      onNotice('billingRefundDone'); await onDone();
    } catch (e) {setError(errorKey(e)); setBusy(false);}
  }
  return <Modal title={t('billingRefundTitle', {number: order.number})} onClose={() => !busy && onClose()}>
    <form className="field-grid" onSubmit={submit}>
      <p className="dialog-copy">{t('billingRefundBody')}</p>
      <p className="help-text">{order.provider === 'stripe' ? t('billingRefundStripe') : t('billingRefundManual')}</p>
      <label className="field-label">{t('billingRefundReason')}<textarea rows={3} maxLength={500} required value={reason} onChange={e => setReason(e.target.value)} placeholder={t('billingRefundReasonPlaceholder')}/></label>
      {order.provider === 'manual' && <label className="field-label">{t('billingRefundReference')}<input maxLength={120} value={reference} onChange={e => setReference(e.target.value)} placeholder={t('billingRefundReferencePlaceholder')}/></label>}
      {order.product === 'membership' && <label className="check-row"><input type="checkbox" checked={removeDays} onChange={e => setRemoveDays(e.target.checked)}/>{t('billingRefundRemoveDays')}</label>}
      {error && <p className="form-error" role="alert">{t(t.has(error) ? error : 'requestError')}</p>}
      <div className="modal-actions"><button type="button" className="button" disabled={busy} onClick={onClose}>{t('cancel')}</button><button type="submit" className="button primary" disabled={busy}>{t(busy ? 'sending' : 'billingRefundSubmit')}</button></div>
    </form>
  </Modal>;
}


function MarkPaidDialog({order, onClose, onDone, onNotice}: {order: Order; onClose: () => void; onDone: () => Promise<void>; onNotice: (k: string) => void}) {
  const t = useTranslations();
  const locale = useLocale();
  const [reference, setReference] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const description = locale === 'zh' ? order.description_zh || order.description_en : order.description_en || order.description_zh;
  const amount = new Intl.NumberFormat(locale === 'zh' ? 'zh-CN' : 'en-US', {style: 'currency', currency: order.currency}).format(order.amount_cents / 100);
  async function submit(event: React.FormEvent) {
    event.preventDefault(); setBusy(true); setError('');
    try {
      await api(`/api/admin/billing/orders/${order.id}/mark-paid`, {payment_reference: reference.trim()});
      onNotice('billingMarkPaidDone'); await onDone();
    } catch (e) {setError(errorKey(e)); setBusy(false);}
  }
  return <Modal title={t('billingMarkPaidTitle', {number: order.number})} onClose={() => !busy && onClose()}>
    <form className="field-grid" onSubmit={submit}>
      <p className="dialog-copy">{t('billingMarkPaidBody')}</p>
      <p className="mb-renew-plan"><strong>{description}</strong><span>{amount}</span></p>
      <label className="field-label">{t('billingPaymentReference')}<input required maxLength={120} value={reference} onChange={e => setReference(e.target.value)} placeholder={t('billingPaymentReferencePlaceholder')}/></label>
      {error && <p className="form-error" role="alert">{t(t.has(error) ? error : 'requestError')}</p>}
      <div className="modal-actions"><button type="button" className="button" disabled={busy} onClick={onClose}>{t('cancel')}</button><button type="submit" className="button primary" disabled={busy}>{t(busy ? 'sending' : 'billingMarkPaidSubmit')}</button></div>
    </form>
  </Modal>;
}
