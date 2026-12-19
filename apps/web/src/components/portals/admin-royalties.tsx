'use client';
/** Artist royalties: monthly statements to pay (with each artist's payout details), payment records and CSV export. */
import {useCallback, useEffect, useState} from 'react';
import {useLocale, useTranslations} from 'next-intl';
import {BadgeCheck, ChevronRight, Download, Search} from 'lucide-react';
import {api, downloadFile, errorKey, formatHours, formatMoney, formatTime} from '@/lib/api';
import {Drawer, Kpi, useDebounced} from '../shell/ui';

type Statement = {id: string; period: string; plays: number; display_seconds: number; rate_cents_per_hour: number; amount_cents: number;
  status: 'closed' | 'paid'; closed_at: number; paid_at: number | null; paid_reference: string; artist_user_id: string; display_name: string; email: string;
  payout_name: string; payout_method: string; payout_account: string};
type Royalties = {currency: string; rate_cents_per_hour: number; unpaid: {count: number; amount_cents: number}; paid: {count: number; amount_cents: number};
  accruing_cents: number; items: Statement[]};
type Filter = 'unpaid' | 'paid' | 'all';

export function RoyaltiesPanel({onNotice, onSettings}: {onNotice: (k: string) => void; onSettings: () => void}) {
  const t = useTranslations();
  const locale = useLocale();
  const [status, setStatus] = useState<Filter>('unpaid'), [query, setQuery] = useState('');
  const [data, setData] = useState<Royalties | null>(null);
  const [open, setOpen] = useState<Statement | null>(null);
  const q = useDebounced(query);
  const load = useCallback(async () => {
    try {setData(await api<Royalties>(`/api/admin/royalties?${new URLSearchParams({status, q})}`));} catch (e) {onNotice(errorKey(e));}
  }, [status, q, onNotice]);
  useEffect(() => {void load();}, [load]);
  const money = (cents: number) => formatMoney(locale, cents);
  const month = (period: string) => new Date(period + '-01T12:00:00').toLocaleDateString(locale === 'zh' ? 'zh-CN' : 'en-US', {year: 'numeric', month: 'long'});
  const exportCsv = () => downloadFile(`/api/admin/royalties.csv?${new URLSearchParams({status, q})}`, `artframe-royalties-${status}.csv`).catch(e => onNotice(errorKey(e)));
  return <section>
    {data && <section className="kpi-grid">
      <Kpi label={t('royaltyUnpaid')} value={money(data.unpaid.amount_cents)} sub={t('royaltyStatements', {count: data.unpaid.count})} tone={data.unpaid.count ? 'warn' : undefined}
        onClick={() => setStatus('unpaid')}/>
      <Kpi label={t('royaltyPaid')} value={money(data.paid.amount_cents)} sub={t('royaltyStatements', {count: data.paid.count})} onClick={() => setStatus('paid')}/>
      <Kpi label={t('royaltyAccruing')} value={money(data.accruing_cents)} sub={t('royaltyAccruingSub')}/>
      <Kpi label={t('royaltyRate')} value={t('earnPerHour', {rate: money(data.rate_cents_per_hour)})} sub={t('royaltyRateSub')} onClick={onSettings}/>
    </section>}
    <div className="toolbar">
      <label className="search-field"><Search size={17}/><input value={query} onChange={e => setQuery(e.target.value)} placeholder={t('royaltySearch')} aria-label={t('royaltySearch')}/></label>
      <div className="segmented">{(['unpaid', 'paid', 'all'] as const).map(s => <button key={s} className={status === s ? 'selected' : ''} onClick={() => setStatus(s)}>
        {t(s === 'all' ? 'allContent' : `royaltyFilter_${s}`)}</button>)}</div>
      <button className="button toolbar-end" onClick={() => void exportCsv()}><Download size={16}/>{t('usageExport')}</button>
    </div>
    <div className="list-table" style={{'--cols': 'minmax(110px,1fr) minmax(200px,2fr) minmax(90px,.9fr) minmax(90px,.9fr) minmax(150px,1.4fr) minmax(120px,1.1fr) 18px'} as React.CSSProperties}>
      <div className="list-row head"><span>{t('earnMonth')}</span><span>{t('royaltyArtist')}</span><span>{t('earnPaidTime')}</span><span>{t('earnAmount')}</span>
        <span>{t('royaltyPayTo')}</span><span>{t('earnStatusCol')}</span><span/></div>
      {!data ? <p className="list-empty">{t('loading')}</p> : data.items.length === 0 ? <p className="list-empty">{t(status === 'unpaid' ? 'royaltyNoneDue' : 'royaltyNone')}</p>
        : data.items.map(s => <button key={s.id} className="list-row" onClick={() => setOpen(s)}>
          <span>{month(s.period)}</span>
          <span><strong>{s.display_name}</strong><small>{s.email}</small></span>
          <span className="num">{formatHours(locale, s.display_seconds)}</span>
          <span className="num"><strong>{money(s.amount_cents)}</strong></span>
          <span>{s.payout_account ? <>{t(`payoutMethod_${s.payout_method}`)}<small>{s.payout_name}</small></> : <span className="tag tag-bad">{t('royaltyNoPayout')}</span>}</span>
          <span>{s.status === 'paid' ? <span className="tag tag-approved">{t('royaltyFilter_paid')}</span> : <span className="tag tag-pending">{t('earnAwaiting')}</span>}</span>
          <ChevronRight size={16}/>
        </button>)}
    </div>
    {open && <StatementDrawer statement={open} onClose={() => setOpen(null)} onError={onNotice}
      onPaid={async () => {setOpen(null); onNotice('royaltyMarkedPaid'); await load();}}/>}
  </section>;
}

function StatementDrawer({statement: s, onClose, onPaid, onError}: {statement: Statement; onClose: () => void; onPaid: () => Promise<void>; onError: (k: string) => void}) {
  const t = useTranslations();
  const locale = useLocale();
  const [reference, setReference] = useState(''), [busy, setBusy] = useState(false);
  const money = (cents: number) => formatMoney(locale, cents);
  async function pay(event: React.FormEvent) {
    event.preventDefault();
    if (!window.confirm(t('royaltyPayConfirm', {amount: money(s.amount_cents), name: s.display_name}))) return;
    setBusy(true);
    try {await api(`/api/admin/royalties/${s.id}/paid`, {reference: reference.trim()}); await onPaid();} catch (e) {onError(errorKey(e));} finally {setBusy(false);}
  }
  return <Drawer title={`${s.display_name} · ${s.period}`} subtitle={s.email} onClose={onClose}
    footer={s.status === 'closed' ? <form className="pay-form" onSubmit={pay}>
      <input required maxLength={120} value={reference} onChange={e => setReference(e.target.value)} placeholder={t('royaltyReferenceHint')} aria-label={t('royaltyReference')}/>
      <button className="button primary" disabled={busy || !reference.trim() || !s.payout_account}><BadgeCheck size={16}/>{t('royaltyMarkPaid')}</button>
    </form> : undefined}>
    <dl className="meta-list">
      <div><dt>{t('earnAmount')}</dt><dd><strong>{money(s.amount_cents)}</strong><small>{t('royaltyFormula', {time: formatHours(locale, s.display_seconds), rate: money(s.rate_cents_per_hour)})}</small></dd></div>
      <div><dt>{t('usagePlays')}</dt><dd>{s.plays}</dd></div>
      <div><dt>{t('royaltyClosed')}</dt><dd>{formatTime(locale, s.closed_at)}</dd></div>
      <div><dt>{t('royaltyPayTo')}</dt><dd>{s.payout_account ? <>{s.payout_name} · {t(`payoutMethod_${s.payout_method}`)}<small><code>{s.payout_account}</code></small></> : <span className="tag tag-bad">{t('royaltyNoPayout')}</span>}</dd></div>
      {s.status === 'paid' && <div><dt>{t('royaltyFilter_paid')}</dt><dd>{formatTime(locale, s.paid_at)}<small>{t('royaltyReference')}: {s.paid_reference}</small></dd></div>}
    </dl>
    {s.status === 'closed' && <p className="help-text">{s.payout_account ? t('royaltyPayHelp') : t('royaltyNoPayoutHelp')}</p>}
  </Drawer>;
}
