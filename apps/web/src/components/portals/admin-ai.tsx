'use client';
/**
 * Website admin > AI services. The one place where the platform's AI is connected: the image model (AI lab studies and
 * the members' studio) and the video model (the lab's "image to live"). A key is write-only: once saved, only its last
 * four characters come back.
 */
import {useCallback, useEffect, useState} from 'react';
import {useTranslations} from 'next-intl';
import {Clapperboard, ImageIcon, Info, Save} from 'lucide-react';
import {api, errorKey} from '@/lib/api';

type Service = {base_url: string; model: string; configured: boolean; key_hint: string; key_source: 'admin' | 'environment' | null; cost_cents: number | null;
  defaults: {base_url: string; model: string}};
type Video = Service & {ratios: {landscape: string; portrait: string; square: string}; durations: number[]; protocol: string};
type Services = {image: Service; video: Video};
const SHAPES = ['landscape', 'portrait', 'square'] as const;

export function AiServicesPanel({onNotice}: {onNotice: (k: string) => void}) {
  const t = useTranslations();
  const [data, setData] = useState<Services | null>(null);
  const load = useCallback(async () => {try {setData(await api<Services>('/api/admin/ai-services'));} catch (e) {onNotice(errorKey(e));}}, [onNotice]);
  useEffect(() => {void load();}, [load]);
  if (!data) return <p className="muted">{t('loading')}</p>;
  return <>
    <div className="callout callout-info"><Info size={18}/><div><strong>{t('aisTitle')}</strong><p>{t('aisBody')}</p></div></div>
    <div className="ais-grid">
      <ServiceForm kind="image" service={data.image} onSaved={setData} onNotice={onNotice}/>
      <ServiceForm kind="video" service={data.video} onSaved={setData} onNotice={onNotice}/>
    </div>
  </>;
}

function ServiceForm({kind, service, onSaved, onNotice}: {kind: 'image' | 'video'; service: Service | Video; onSaved: (s: Services) => void; onNotice: (k: string) => void}) {
  const t = useTranslations();
  const video = kind === 'video' ? service as Video : null;
  const [url, setUrl] = useState(service.base_url), [model, setModel] = useState(service.model), [key, setKey] = useState('');
  const [cost, setCost] = useState(service.cost_cents === null ? '' : String(service.cost_cents));
  const [ratios, setRatios] = useState(video?.ratios), [durations, setDurations] = useState(video?.durations.join(', ') || '');
  const [busy, setBusy] = useState(false);
  const Icon = kind === 'image' ? ImageIcon : Clapperboard;
  async function save(patch: Record<string, unknown>, done: string) {
    setBusy(true);
    try {
      const next = await api<Services>('/api/admin/ai-services', {[kind]: patch}, 'PUT');
      onSaved(next); setKey(''); setUrl(next[kind].base_url); setModel(next[kind].model);
      setCost(next[kind].cost_cents === null ? '' : String(next[kind].cost_cents)); onNotice(done);
    } catch (e) {onNotice(errorKey(e));} finally {setBusy(false);}
  }
  function submit(event: React.FormEvent) {
    event.preventDefault();
    // A field equal to the built-in default is not stored, so later defaults still apply.
    const patch: Record<string, unknown> = {base_url: url.trim() === service.defaults.base_url ? '' : url.trim(), model: model.trim() === service.defaults.model ? '' : model.trim()};
    if (key.trim()) patch.api_key = key.trim();
    const costText = cost.trim();
    patch.cost_cents = costText === '' ? null : Math.round(Number(costText));
    if (video && ratios) {
      patch.ratios = ratios;
      patch.durations = durations.split(/[,，\s]+/).map(Number).filter(n => Number.isInteger(n) && n > 0);
    }
    void save(patch, 'aisSaved');
  }
  return <form className="panel ais-card" onSubmit={submit}>
    <header><Icon size={20}/><div><h3>{t(`aisService_${kind}`)}</h3><p>{t(`aisUse_${kind}`)}</p></div>
      <span className={`status ${service.configured ? 'applied' : ''}`}><span className={`dot ${service.configured ? '' : 'off'}`}/>{t(service.configured ? 'aisConnected' : 'aisNotConnected')}</span></header>
    <label className="field-label">{t('aisUrl')}<input required type="url" maxLength={200} value={url} onChange={e => setUrl(e.target.value)} placeholder={service.defaults.base_url}/>
      <span className="help-text">{t(`aisUrlHint_${kind}`)}</span></label>
    <label className="field-label">{t('aisModel')}<input required maxLength={80} value={model} onChange={e => setModel(e.target.value)} placeholder={service.defaults.model}/>
      <span className="help-text">{t(`aisModelHint_${kind}`)}</span></label>
    <label className="field-label">{t('aisKey')}<input type="password" autoComplete="new-password" maxLength={400} value={key} onChange={e => setKey(e.target.value)}
      placeholder={service.configured ? t('aisKeyKeep', {hint: service.key_hint}) : t('aisKeyEnter')}/>
      <span className="help-text">{service.key_source === 'environment' ? t('aisKeyFromEnv') : service.key_source === 'admin' ? t('aisKeySaved', {hint: service.key_hint}) : t('aisKeyNone')}</span></label>
    <label className="field-label">{t(kind === 'image' ? 'aisCostImage' : 'aisCostVideo')}<input type="number" min={0} step={1} value={cost} onChange={e => setCost(e.target.value)} placeholder={t('aisCostPlaceholder')}/>
      <span className="help-text">{t(`aisCostHint_${kind}`)}</span></label>
    {video && ratios && <>
      <div className="ais-ratios">{SHAPES.map(shape => <label className="field-label" key={shape}>{t(`aisRatio_${shape}`)}
        <input required maxLength={16} value={ratios[shape]} onChange={e => setRatios({...ratios, [shape]: e.target.value.trim()})}/></label>)}</div>
      <label className="field-label">{t('aisDurations')}<input required value={durations} onChange={e => setDurations(e.target.value)} placeholder="5, 10"/>
        <span className="help-text">{t('aisDurationsHint')}</span></label>
    </>}
    <div className="card-actions">
      <button className="button primary" disabled={busy}><Save size={16}/>{t(busy ? 'sending' : 'save')}</button>
      {service.key_source === 'admin' && <button type="button" className="button" disabled={busy}
        onClick={() => {if (window.confirm(t('aisKeyRemoveConfirm'))) void save({api_key: ''}, 'aisKeyRemoved');}}>{t('aisKeyRemove')}</button>}
    </div>
  </form>;
}
