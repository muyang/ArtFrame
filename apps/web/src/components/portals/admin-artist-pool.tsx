'use client';
/** Dry-run of the artist revenue pool. This view never pays anyone and never touches legacy royalty statements. */
import {useCallback, useEffect, useState} from 'react';
import {useLocale, useTranslations} from 'next-intl';
import {Download} from 'lucide-react';
import {api, downloadFile, errorKey, formatMoney, formatTime} from '@/lib/api';
import {Kpi} from '../shell/ui';

type Run = {id: string; period: string; cohort: 'v3' | 'simulation'; currency: string; rate_bps: number; fee_bps: number; tax_bps: number;
  gross_cents: number; refunds_cents: number; fees_cents: number; tax_cents: number; net_cents: number; pool_cents: number;
  allocated_cents: number; unallocated_cents: number; eligible_artists: number; total_seconds: number; note: string; created_at: number};
type Allocation = {id: string; artist_user_id: string; display_seconds: number; plays: number; share_cents: number; v3_signed: number;
  note: string; display_name: string; email: string};
type Detail = {run: Run; allocations: Allocation[]};
type Context = {agreement_version: number; v3_signed: number; active_artists: number; period: string};
type Listing = {items: Run[]; context: Context};

export function ArtistPoolPanel({onNotice}: {onNotice: (k: string) => void}) {
  const t = useTranslations();
  const locale = useLocale();
  const [listing, setListing] = useState<Listing | null>(null);
  const [detail, setDetail] = useState<Detail | null>(null);
  const [period, setPeriod] = useState('');
  const [rate, setRate] = useState('40');
  const [fee, setFee] = useState('0');
  const [tax, setTax] = useState('0');
  const [cohort, setCohort] = useState<'v3' | 'simulation'>('v3');
  const [busy, setBusy] = useState(false);
  const reload = useCallback(async () => {
    try {
      const list = await api<Listing>('/api/admin/artist-pool/runs');
      setListing(list);
      if (!period && list.context.period) setPeriod(list.context.period);
    } catch (e) {onNotice(errorKey(e));}
  }, [onNotice, period]);
  useEffect(() => {
    void (async () => {
      try {
        const list = await api<Listing>('/api/admin/artist-pool/runs');
        setListing(list);
        setPeriod(previous => previous || list.context.period);
        if (list.items[0]) setDetail(await api<Detail>(`/api/admin/artist-pool/runs/${list.items[0].id}`));
      } catch (e) {onNotice(errorKey(e));}
    })();
  }, [onNotice]);
  async function run(event: React.FormEvent) {
    event.preventDefault(); setBusy(true);
    try {
      const result = await api<Detail>('/api/admin/artist-pool/runs', {period, rate_percent: Number(rate),
        payment_fee_percent: Number(fee), tax_percent: Number(tax), cohort});
      setDetail(result); await reload();
    } catch (e) {onNotice(errorKey(e));} finally {setBusy(false);}
  }
  async function openHistory(id: string) {
    try {setDetail(await api<Detail>(`/api/admin/artist-pool/runs/${id}`));} catch (e) {onNotice(errorKey(e));}
  }
  const money = (cents: number) => formatMoney(locale, cents);
  const note = (value: string) => value ? t(t.has(`poolNote_${value}`) ? `poolNote_${value}` : value) : '—';
  const result = detail?.run;
  return <section>
    <p className="help-text">{t('poolDryRunNote')}</p>
    <form className="panel field-grid pool-form" onSubmit={run}>
      <h2>{t('poolFormTitle')}</h2>
      <div className="pool-form-grid">
        <label className="field-label">{t('poolPeriod')}<input type="month" required value={period} onChange={e => setPeriod(e.target.value)}/></label>
        <label className="field-label">{t('poolRate')}<input type="number" min={35} max={45} step={0.5} required value={rate} onChange={e => setRate(e.target.value)}/></label>
        <label className="field-label">{t('poolFee')}<input type="number" min={0} max={20} step={0.1} value={fee} onChange={e => setFee(e.target.value)}/></label>
        <label className="field-label">{t('poolTax')}<input type="number" min={0} max={30} step={0.1} value={tax} onChange={e => setTax(e.target.value)}/></label>
        <label className="field-label">{t('poolCohort')}<select value={cohort} onChange={e => setCohort(e.target.value as 'v3' | 'simulation')}><option value="v3">{t('poolCohort_v3')}</option><option value="simulation">{t('poolCohort_simulation')}</option></select></label>
      </div>
      {listing && <p className="help-text">{t('poolV3Status', {version: listing.context.agreement_version, signed: listing.context.v3_signed})} {listing.context.agreement_version < 3 && t('poolV3NotPublished')}</p>}
      {cohort === 'simulation' && <p className="callout callout-warn">{t('poolSimulationWarning')}</p>}
      <div className="order-actions"><button className="button primary" disabled={busy || !period}>{t(busy ? 'poolRunning' : 'poolRunButton')}</button>
        {listing && listing.items.length > 0 && <select className="toolbar-select" value={detail?.run.id || ''} onChange={e => void openHistory(e.target.value)} aria-label={t('poolRunHistory')}>
          <option value="">{t('poolRunHistory')}</option>{listing.items.map(item => <option key={item.id} value={item.id}>{item.period} · {item.cohort === 'v3' ? t('poolCohort_v3') : t('poolCohort_simulation')} · {formatTime(locale, item.created_at)}</option>)}
        </select>}</div>
      <p className="help-text">{t('poolOldRulesNote')}</p>
    </form>
    {result && <>
      <section className="kpi-grid">
        <Kpi label={t('poolNet')} value={money(result.net_cents)}/>
        <Kpi label={t('poolTotal')} value={money(result.pool_cents)} tone={result.unallocated_cents > 0 ? 'warn' : undefined}/>
        <Kpi label={t('poolAllocated')} value={money(result.allocated_cents)}/>
        <Kpi label={t('poolUnallocated')} value={money(result.unallocated_cents)} tone={result.unallocated_cents > 0 ? 'warn' : undefined}/>
      </section>
      <p className="help-text">
        {result.period} · {result.cohort === 'v3' ? t('poolCohort_v3') : t('poolCohort_simulation')} · {t('poolGross')} {money(result.gross_cents)} · {t('poolRefunds')} {money(result.refunds_cents)} · {t('poolFees')} {money(result.fees_cents)} · {t('poolTax')} {money(result.tax_cents)} · {t('poolTotalSeconds')} {result.total_seconds}
      </p>
      {result.note && <p className="callout callout-warn">{t(t.has(`poolNote_${result.note}`) ? `poolNote_${result.note}` : 'poolNoEligible')}</p>}
      <div className="toolbar"><p className="muted toolbar-note">{t('poolEligible')}: {result.eligible_artists}</p>
        <button className="button primary toolbar-end" onClick={() => void downloadFile(`/api/admin/artist-pool/runs/${result.id}/csv`, `miowl-artist-pool-${result.period}.csv`).catch(e => onNotice(errorKey(e)))}><Download size={16}/>{t('usageExport')}</button></div>
      <div className="list-table" style={{'--cols': 'minmax(220px,1.6fr) minmax(130px,.8fr) minmax(130px,.8fr) minmax(150px,1fr)'} as React.CSSProperties}>
        <div className="list-row head"><span>{t('poolArtist')}</span><span>{t('poolSeconds')}</span><span>{t('poolShare')}</span><span>{t('poolNote')}</span></div>
        {detail.allocations.length === 0 ? <p className="list-empty">{t('poolNoAllocations')}</p>
          : detail.allocations.map(row => <div key={row.id} className="list-row">
            <span>{row.display_name || row.email}<small>{row.email}{row.v3_signed ? ` · ${t('poolCohort_v3')}` : ''}</small></span>
            <span className="num">{row.display_seconds}</span>
            <span className="num"><strong>{money(row.share_cents)}</strong></span>
            <span>{note(row.note)}</span>
          </div>)}
      </div>
    </>}
  </section>;
}
