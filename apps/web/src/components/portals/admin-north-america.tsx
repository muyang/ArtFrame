'use client';
/** North America membership pricing-test waitlist. No payment or subscription is created here. */
import {useCallback, useEffect, useState} from 'react';
import {useLocale, useTranslations} from 'next-intl';
import {Download} from 'lucide-react';
import {api, downloadFile, errorKey, formatCurrency, formatTime} from '@/lib/api';
import {Kpi} from '../shell/ui';

type Interest = {id: string; name: string; email: string; city: string; country: string; plan: 'month' | 'year'; note: string;
  monthly_price_cents: number; annual_price_cents: number; currency: string; price_version: string; ref_code: string;
  source: string; consent_at: number; created_at: number};
type Pricing = {currency: string; monthly_cents: number; annual_cents: number; price_version: string};
type Hardware = {leads: number; units: number; pending_units: number; qualified_units: number; excluded_units: number;
  price_count: number; target_price_median_cents: number | null; target_price_min_cents: number | null;
  target_price_max_cents: number | null; price_currency: string;
  product_mix: {product_id: string; name_en: string; name_zh: string; leads: number; units: number}[]};
type Listing = {items: Interest[]; counts: {total: number; month: number; year: number}; total: number; pricing: Pricing; hardware: Hardware};

export function NorthAmericaPanel({onNotice}: {onNotice: (k: string) => void}) {
  const t = useTranslations();
  const locale = useLocale();
  const [data, setData] = useState<Listing | null>(null);
  const [plan, setPlan] = useState('');
  const load = useCallback(async () => {
    try {setData(await api<Listing>(`/api/admin/north-america/interests${plan ? `?plan=${plan}` : ''}`));} catch (e) {onNotice(errorKey(e));}
  }, [plan, onNotice]);
  useEffect(() => {void load();}, [load]);
  const exportCsv = () => downloadFile('/api/admin/north-america/interests.csv', 'miowl-north-america-interests.csv').catch(e => onNotice(errorKey(e)));
  return <section>
    <div className="toolbar">
      <p className="muted toolbar-note">{t('adminIntro_north_america')}</p>
      <label className="toolbar-filter"><span className="visually-hidden">{t('naInterestPlan')}</span>
        <select value={plan} onChange={e => setPlan(e.target.value)}><option value="">{t('allPlans')}</option><option value="month">{t('naMonthly')}</option><option value="year">{t('naAnnual')}</option></select></label>
      <button className="button primary toolbar-end" onClick={() => void exportCsv()}><Download size={16}/>{t('usageExport')}</button>
    </div>
    {data && <PriceSettings pricing={data.pricing} onSaved={load} onNotice={onNotice}/>}
    {data && <section className="kpi-grid">
      <Kpi label={t('naInterestTotal')} value={data.counts.total}/>
      <Kpi label={t('naInterestMonthly')} value={data.counts.month}/>
      <Kpi label={t('naInterestAnnual')} value={data.counts.year}/>
    </section>}
    {data && <section className="team-section">
      <div className="section-heading"><div><h2>{t('naHardwareAdminTitle')}</h2><p>{t('naHardwareAdminHint')}</p></div></div>
      <section className="kpi-grid">
        <Kpi label={t('naHardwareLeads')} value={data.hardware.leads}/>
        <Kpi label={t('naHardwareUnits')} value={data.hardware.units}/>
        <Kpi label={t('naHardwareMedian')} value={data.hardware.target_price_median_cents === null ? '—' : formatCurrency(locale, data.hardware.target_price_median_cents, data.hardware.price_currency)}
          sub={data.hardware.target_price_median_cents === null ? t('naHardwareNoPrice') : t('naHardwareRange', {min: formatCurrency(locale, data.hardware.target_price_min_cents || 0, data.hardware.price_currency), max: formatCurrency(locale, data.hardware.target_price_max_cents || 0, data.hardware.price_currency)})}/>
      </section>
      {data.hardware.product_mix.length > 0 && <div className="pilot-breakdowns"><div><h3>{t('naHardwareMixTitle')}</h3>
        {data.hardware.product_mix.map(item => <div key={item.product_id} className="pilot-row"><span>{locale === 'zh' ? item.name_zh : item.name_en}</span><strong>{t('naHardwareMixLine', {leads: item.leads, units: item.units})}</strong></div>)}
      </div></div>}
    </section>}
    <div className="list-table" style={{'--cols': 'minmax(110px,.8fr) minmax(190px,1.4fr) minmax(130px,1fr) minmax(120px,.9fr) minmax(120px,.8fr) minmax(160px,1.2fr)'} as React.CSSProperties}>
      <div className="list-row head"><span>{t('naInterestWhen')}</span><span>{t('naInterestContact')}</span><span>{t('naInterestPlace')}</span><span>{t('naInterestPlan')}</span><span>{t('naInterestSource')}</span><span>{t('naInterestNote')}</span></div>
      {!data ? <p className="list-empty">{t('loading')}</p>
        : data.items.length === 0 ? <p className="list-empty">{t('naInterestEmpty')}</p>
        : data.items.map(item => <div key={item.id} className="list-row">
          <span>{formatTime(locale, item.created_at)}<small>{item.price_version}</small></span>
          <span>{item.name}<small>{item.email}</small></span>
          <span>{item.city || '—'}<small>{t(`naCountry_${item.country}`)}</small></span>
          <span><span className={`tag ${item.plan === 'year' ? 'tag-approved' : 'tag-pending'}`}>{item.plan === 'year' ? t('naAnnual') : t('naMonthly')}</span><small>{formatCurrency(locale, item.plan === 'year' ? item.annual_price_cents : item.monthly_price_cents, item.currency)}</small></span>
          <span>{item.ref_code || item.source}</span>
          <span>{item.note || '—'}</span>
        </div>)}
    </div>
  </section>;
}


function PriceSettings({pricing, onSaved, onNotice}: {pricing: Pricing; onSaved: () => Promise<void>; onNotice: (k: string) => void}) {
  const t = useTranslations();
  const [monthly, setMonthly] = useState((pricing.monthly_cents / 100).toFixed(2));
  const [annual, setAnnual] = useState((pricing.annual_cents / 100).toFixed(2));
  const [version, setVersion] = useState(pricing.price_version);
  const [busy, setBusy] = useState(false);
  async function submit(event: React.FormEvent) {
    event.preventDefault(); setBusy(true);
    try {
      await api('/api/admin/north-america/pricing', {monthly_cents: Math.round(Number(monthly) * 100),
        annual_cents: Math.round(Number(annual) * 100), price_version: version.trim()}, 'PUT');
      onNotice('naPricingSaved'); await onSaved();
    } catch (e) {onNotice(errorKey(e));} finally {setBusy(false);}
  }
  return <form className="panel na-pricing-form" onSubmit={submit}>
    <div className="section-heading"><div><h2>{t('naPricingTitle')}</h2><p>{t('naPricingHint')}</p></div></div>
    <div className="form-grid">
      <label className="field-label">{t('naPricingMonthly')}<input required type="number" min={0.01} step={0.01} value={monthly} onChange={e => setMonthly(e.target.value)}/></label>
      <label className="field-label">{t('naPricingAnnual')}<input required type="number" min={0.01} step={0.01} value={annual} onChange={e => setAnnual(e.target.value)}/></label>
      <label className="field-label">{t('naPricingVersion')}<input required maxLength={40} value={version} onChange={e => setVersion(e.target.value)}/></label>
    </div>
    <button className="button primary" disabled={busy}>{t(busy ? 'sending' : 'naPricingSave')}</button>
  </form>;
}
