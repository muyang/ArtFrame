'use client';
/** The AI creator plan: free previews, Studio subscriptions and the quota ledger. */
import {useCallback, useEffect, useState} from 'react';
import {useLocale, useTranslations} from 'next-intl';
import {Download, Sparkles} from 'lucide-react';
import {api, downloadFile, errorKey, formatMoney} from '@/lib/api';
import Modal from '../modal';
import {formatDay} from '../shell/gallery';
import {Kpi} from '../shell/ui';

type Quota = {plan_code: 'free' | 'studio'; plan_name_zh: string; plan_name_en: string;
  images: {limit: number; used: number; remaining: number}; video_seconds: {limit: number; used: number; remaining: number};
  period_start: number; period_end: number; subscription_id: string | null; price_cents: number; currency: string};
type Costs = {revenue_cents: number; provider_cost_cents: number; gross_margin_cents: number; unpriced_usage: boolean;
  consumed_images: number; consumed_video_seconds: number};
type JobSummary = {succeeded: number; failed: number; cancelled: number; active: number; failure_rate: number | null};
type Artist = {user_id: string; display_name: string; email: string; name: string; artist_status: string; disabled: boolean; quota: Quota; costs: Costs;
  jobs: JobSummary};
type Plan = {code: string; name_zh: string; name_en: string; price_cents: number; currency: string; images: number; video_seconds: number; days: number};
type Studio = {items: Artist[]; counts: {active: number; paid_creators: number}; jobs: JobSummary; plan: Plan | null;
  services: {image_configured: boolean; video_configured: boolean; image_cost_cents: number | null; video_cost_cents: number | null}};

export function AiStudioPanel({onNotice, onChanged}: {onNotice: (k: string) => void; onChanged: () => void}) {
  const t = useTranslations();
  const locale = useLocale();
  const [data, setData] = useState<Studio | null>(null);
  const [activating, setActivating] = useState<Artist | null>(null);
  const load = useCallback(async () => {
    try {setData(await api<Studio>('/api/admin/ai-studio'));} catch (e) {onNotice(errorKey(e));}
  }, [onNotice]);
  useEffect(() => {void load();}, [load]);
  const planName = (item: Artist) => locale === 'zh' ? item.quota.plan_name_zh : item.quota.plan_name_en;
  const money = (cents: number) => formatMoney(locale, cents);
  const exportCosts = () => downloadFile('/api/admin/ai-studio/costs.csv', 'miowl-ai-costs.csv').catch(e => onNotice(errorKey(e)));
  return <section>
    {data && <section className="kpi-grid">
      <Kpi label={t('aiStudioActive')} value={data.counts.active}/>
      <Kpi label={t('aiStudioPaidCreators')} value={data.counts.paid_creators}/>
      <Kpi label={t('aiStudioFailureRate')} value={data.jobs.failure_rate === null ? '—' : `${Math.round(data.jobs.failure_rate * 100)}%`}
        sub={t('aiStudioJobsSub', {failed: data.jobs.failed, cancelled: data.jobs.cancelled, active: data.jobs.active})}/>
    </section>}
    {data && (!data.services.image_configured || !data.services.video_configured) && <p className="callout callout-warn">{t('aiStudioServicesOff')}</p>}
    {data && data.services.image_cost_cents === null && data.services.video_cost_cents === null && <p className="callout callout-warn">{t('aiStudioCostRatesMissing')}</p>}
    {data && <p className="help-text">
      {t('aiStudioPlan')}: {data.plan ? `${locale === 'zh' ? data.plan.name_zh : data.plan.name_en} · ${formatMoney(locale, data.plan.price_cents)} / ${data.plan.days} · ${data.plan.images} + ${data.plan.video_seconds}s` : '—'}
    </p>}
    <div className="toolbar"><p className="muted toolbar-note">{t('aiStudioCostsNote')}</p>
      <button className="button primary toolbar-end" onClick={() => void exportCosts()}><Download size={16}/>{t('aiStudioCostsExport')}</button></div>
    <div className="list-table" style={{'--cols': 'minmax(170px,1.2fr) minmax(130px,.9fr) minmax(195px,1.3fr) minmax(190px,1.25fr) minmax(100px,.7fr)'} as React.CSSProperties}>
      <div className="list-row head"><span>{t('aiStudioArtist')}</span><span>{t('aiStudioPlan')}</span><span>{t('aiStudioQuota')}</span><span>{t('aiStudioCosts')}</span><span>{t('aiStudioAction')}</span></div>
      {!data ? <p className="list-empty">{t('loading')}</p>
        : data.items.length === 0 ? <p className="list-empty">{t('aiStudioNoArtists')}</p>
        : data.items.map(item => <div key={item.user_id} className="list-row">
          <span>{item.display_name}<small>{item.email}{item.disabled ? ` · ${t('aiStudioDisabled')}` : item.artist_status === 'suspended' ? ` · ${t('adminArtistStatus_suspended')}` : ''}</small></span>
          <span>{planName(item)}<small>{t('aiStudioUntil', {date: formatDay(locale, item.quota.period_end)})}</small></span>
          <span>{t('aiStudioUsage', {images: item.quota.images.used, imageLimit: item.quota.images.limit, seconds: item.quota.video_seconds.used, videoLimit: item.quota.video_seconds.limit})}
            <small>{item.quota.plan_code === 'studio' ? t('aiStudioActive') : (item.quota.images.remaining ? t('labQuotaFree', {images: item.quota.images.remaining}) : t('aiQuotaExhausted'))}</small></span>
          <span>{item.costs.unpriced_usage
            ? <><strong>{t('aiStudioCostUnavailable')}</strong><small>{t('aiStudioRevenueShort')} {money(item.costs.revenue_cents)}</small></>
            : (item.costs.revenue_cents || item.costs.provider_cost_cents)
              ? <><strong>{money(item.costs.gross_margin_cents)}</strong><small>{t('aiStudioRevenueShort')} {money(item.costs.revenue_cents)} · {t('aiStudioCostShort')} {money(item.costs.provider_cost_cents)}</small></>
              : '—'}</span>
          <span>{item.quota.plan_code === 'free' && item.artist_status === 'active' && !item.disabled && data.plan && <button type="button" className="button small" onClick={() => setActivating(item)}><Sparkles size={14}/>{t('aiStudioActivate')}</button>}</span>
        </div>)}
    </div>
    {activating && <ActivateStudio artist={activating} onClose={() => setActivating(null)} onDone={async () => {setActivating(null); await load(); onChanged();}} onNotice={onNotice}/>}
  </section>;
}

function ActivateStudio({artist, onClose, onDone, onNotice}: {artist: Artist; onClose: () => void; onDone: () => Promise<void>; onNotice: (k: string) => void}) {
  const t = useTranslations();
  const [reference, setReference] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  async function submit(event: React.FormEvent) {
    event.preventDefault(); setBusy(true); setError('');
    try {
      await api(`/api/admin/ai-studio/${artist.user_id}/activate`, {payment_reference: reference.trim()});
      onNotice('aiStudioActivated'); await onDone();
    } catch (e) {setError(errorKey(e)); setBusy(false);}
  }
  return <Modal title={t('aiStudioActivateTitle')} onClose={() => !busy && onClose()}>
    <form className="field-grid" onSubmit={submit}>
      <p className="dialog-copy">{t('aiStudioActivateBody')}</p>
      <p className="mb-renew-plan"><strong>{artist.display_name}</strong><span>{artist.email}</span></p>
      <label className="field-label">{t('billingPaymentReference')}<input required maxLength={120} value={reference} onChange={e => setReference(e.target.value)} placeholder={t('billingPaymentReferencePlaceholder')}/></label>
      <p className="help-text">{t('aiStudioPaymentNote')}</p>
      {error && <p className="form-error" role="alert">{t(t.has(error) ? error : 'requestError')}</p>}
      <div className="modal-actions"><button type="button" className="button" disabled={busy} onClick={onClose}>{t('cancel')}</button><button type="submit" className="button primary" disabled={busy}>{t(busy ? 'sending' : 'aiStudioActivateSubmit')}</button></div>
    </form>
  </Modal>;
}
