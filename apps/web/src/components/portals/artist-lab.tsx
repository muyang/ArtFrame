'use client';
/**
 * The artist's AI lab. Studies made by an image model from the artist's own works: another treatment of the same
 * composition, the picture continued to a frame shape it does not fit, or a concept sketch from a description.
 * A study is private. Kept as a draft work, it carries the AI label for good. The lab says plainly what it does not do:
 * it never uses another artist's work, and nothing here is used to train a model by ArtFrame.
 */
import {useCallback, useEffect, useRef, useState} from 'react';
import {useLocale, useTranslations} from 'next-intl';
import {Clapperboard, Expand, ImagePlus, Info, Loader, Palette, PenLine, Sparkles, Trash2, X} from 'lucide-react';
import {api, ArtistWork, errorKey, formatMoney, mediaUrl} from '@/lib/api';
import {CategoryOptions} from '@/lib/categories';
import Modal from '../modal';
import {formatDay, Section} from '../shell/gallery';

type Mode = 'style' | 'outpaint' | 'generate' | 'animate';
type Job = {id: string; status: 'queued' | 'running' | 'succeeded' | 'failed' | 'cancelled'; error: string | null; result_url: string | null; created_at: number;
  mode: Mode; style: string; layout: 'landscape' | 'portrait' | 'square'; model: string; prompt: string; work_id: string | null; adopted?: string; seconds?: number | null; media_type?: 'image' | 'video'};
type StudioPlan = {code: string; name_zh: string; name_en: string; price_cents: number; currency: string; images: number; video_seconds: number; days: number};
type Pack = {id: string; name_zh: string; name_en: string; kind: 'image' | 'video'; units: number; price_cents: number; currency: string; active: boolean};
type Quota = {plan_code: 'free' | 'studio'; plan_name_zh: string; plan_name_en: string; images: {limit: number; used: number; remaining: number}; video_seconds: {limit: number; used: number; remaining: number}; extra?: {images: number; video_seconds: number}; period_start: number; period_end: number; subscription_id: string | null; price_cents: number; currency: string};
type Lab = {configured: boolean; model: string; jobs: Job[]; video: {configured: boolean; model: string; durations: number[]}; quota: Quota; studio_plan: StudioPlan | null; packs: Pack[]};
const MODES: {key: Mode; icon: typeof Palette}[] = [{key: 'style', icon: Palette}, {key: 'outpaint', icon: Expand}, {key: 'generate', icon: PenLine}, {key: 'animate', icon: Clapperboard}];
const STYLES = ['ink', 'watercolor', 'oil', 'film', 'natural'] as const;
const LAYOUTS = ['landscape', 'portrait', 'square'] as const;
const CONSENT = 'artframe:artist-lab-consent';

export function LabView({works, onNotice, onAdopted}: {works: ArtistWork[]; onNotice: (k: string) => void; onAdopted: () => Promise<void>}) {
  const t = useTranslations();
  const locale = useLocale();
  const [lab, setLab] = useState<Lab | null>(null);
  const [mode, setMode] = useState<Mode>('style'), [style, setStyle] = useState<typeof STYLES[number]>('ink'), [layout, setLayout] = useState<typeof LAYOUTS[number]>('landscape');
  const [prompt, setPrompt] = useState(''), [workId, setWorkId] = useState(''), [consent, setConsent] = useState(false), [busy, setBusy] = useState(false);
  const [keeping, setKeeping] = useState<Job | null>(null);
  const [seconds, setSeconds] = useState(0);
  const key = useRef<string>('');
  const images = works.filter(w => w.media_type === 'image');
  const load = useCallback(async () => {try {setLab(await api<Lab>('/api/artist/lab'));} catch (e) {onNotice(errorKey(e));}}, [onNotice]);
  useEffect(() => {void load(); try {setConsent(window.localStorage.getItem(CONSENT) === '1');} catch {/* private mode */}}, [load]);
  useEffect(() => {if (!workId && images.length) setWorkId(images[0].id);}, [images, workId]);
  // While a study is being made, look again every few seconds.
  const working = lab?.jobs.some(j => j.status === 'queued' || j.status === 'running');
  useEffect(() => {if (!working) return; const timer = window.setInterval(() => void load(), 2500); return () => window.clearInterval(timer);}, [working, load]);
  const title = (w: {title_zh: string; title_en: string}) => locale === 'zh' ? w.title_zh : w.title_en;
  async function submit(event: React.FormEvent) {
    event.preventDefault();
    setBusy(true);
    key.current ||= crypto.randomUUID();
    try {
      await api('/api/artist/lab/jobs', {request_key: key.current, mode, style: mode === 'style' ? style : 'natural', prompt: prompt.trim(), layout,
        work_id: mode === 'generate' ? null : workId, consent,
        ...(mode === 'animate' ? {seconds: seconds || lab?.video.durations[0]} : {})});
      try {window.localStorage.setItem(CONSENT, '1');} catch {/* private mode */}
      key.current = ''; onNotice('labQueued'); await load();
    } catch (e) {key.current = ''; onNotice(errorKey(e));} finally {setBusy(false);}
  }
  const act = async (action: () => Promise<unknown>, done: string) => {try {await action(); onNotice(done); await load();} catch (e) {onNotice(errorKey(e)); await load();}};
  const needsWork = mode !== 'generate';
  const service = mode === 'animate' ? lab?.video : lab;
  const studioPlan = lab?.studio_plan;
  const requestedSeconds = mode === 'animate' ? (seconds || lab?.video.durations[0] || 0) : 0;
  const hasQuota = Boolean(lab?.quota) && (mode === 'animate' ? lab!.quota.plan_code === 'studio' && lab!.quota.video_seconds.remaining >= requestedSeconds : lab!.quota.images.remaining >= 1);
  const ready = Boolean(service?.configured) && consent && (!needsWork || Boolean(workId)) && hasQuota && (mode === 'outpaint' || mode === 'animate' || (mode === 'style' ? style !== 'natural' || prompt.trim() : prompt.trim()));
  return <>
    <div className="callout callout-info"><Info size={18}/><div><strong>{t('labRulesTitle')}</strong>
      <ul className="lab-rules"><li>{t('labRule1')}</li><li>{t('labRule2')}</li><li>{t('labRule3')}</li><li>{t('labRule4')}</li></ul></div></div>
    {lab && !lab.configured && <div className="callout"><Sparkles size={18}/><div><strong>{t('labOffTitle')}</strong><p>{t('labOffBody')}</p></div></div>}
    {lab && !lab.video.configured && <div className="callout"><Clapperboard size={18}/><div><strong>{t('labVideoOffTitle')}</strong><p>{t('labVideoOffBody')}</p></div></div>}
    {lab && <div className="callout callout-info"><Sparkles size={18}/><div><strong>{t('labQuotaTitle')}</strong>
      <p>{lab.quota.plan_code === 'studio' ? t('labQuotaStudio', {images: lab.quota.images.remaining, seconds: lab.quota.video_seconds.remaining}) : t('labQuotaFree', {images: lab.quota.images.remaining})}</p>
      <p className="help-text">{t('labQuotaUntil', {date: formatDay(locale, lab.quota.period_end)})}</p>
      {lab.quota.images.remaining <= 0 && <p className="help-text">{t('labQuotaImagesEmpty')}</p>}
      {lab.quota.plan_code === 'studio' && lab.quota.video_seconds.remaining <= 0 && <p className="help-text">{t('labQuotaVideoEmpty')}</p>}
      {lab.quota.plan_code === 'free' && studioPlan && <p className="help-text">{t('labStudioOffer', {price: formatMoney(locale, studioPlan.price_cents), days: studioPlan.days, images: studioPlan.images, video: studioPlan.video_seconds})} {t('labStudioContact')}</p>}
      {lab.quota.plan_code === 'studio' && lab.packs.length > 0 && <>
        <p><strong>{t('labPacksTitle')}</strong></p>
        {lab.packs.map(pack => <p className="help-text" key={pack.id}>{t(pack.kind === 'image' ? 'labPackLineImage' : 'labPackLineVideo', {
          name: locale === 'zh' ? pack.name_zh : pack.name_en, units: pack.units, price: formatMoney(locale, pack.price_cents)})}</p>)}
        <p className="help-text">{t('labPacksBody')}</p>
      </>}
    </div></div>}
    <form className="panel lab-form" onSubmit={submit}>
      <div className="lab-modes" role="radiogroup" aria-label={t('labMode')}>{MODES.map(({key: k, icon: Icon}) =>
        <button type="button" key={k} role="radio" aria-checked={mode === k} className={mode === k ? 'selected' : ''} disabled={k === 'animate' && Boolean(lab) && lab?.quota.plan_code !== 'studio'} title={k === 'animate' && lab && lab.quota.plan_code !== 'studio' ? t('aiPlanRequired') : undefined} onClick={() => setMode(k)}>
          <Icon size={20}/><strong>{t(`labMode_${k}`)}</strong><small>{t(`labModeHint_${k}`)}</small><em>{t(k === 'generate' ? 'aiUse_generated' : 'aiUse_assisted')}</em></button>)}</div>
      <div className="form-grid">
        {needsWork && <label className="field-label">{t('labSource')}
          {images.length ? <select value={workId} onChange={e => setWorkId(e.target.value)}>{images.map(w => <option key={w.id} value={w.id}>{title(w)}</option>)}</select>
            : <span className="help-text">{t('labNoWorks')}</span>}</label>}
        {mode === 'style' && <label className="field-label">{t('labStyle')}<select value={style} onChange={e => setStyle(e.target.value as typeof style)}>
          {STYLES.map(s => <option key={s} value={s}>{t(`labStyle_${s}`)}</option>)}</select></label>}
        {mode === 'animate' && lab && <label className="field-label">{t('labSeconds')}<select value={seconds || lab.video.durations[0]} onChange={e => setSeconds(Number(e.target.value))}>
          {lab.video.durations.map(n => <option key={n} value={n}>{t('labSecondsValue', {count: n})}</option>)}</select>
          <span className="help-text">{t('labSecondsHint')}</span></label>}
        {mode !== 'animate' && <label className="field-label">{t('labLayout')}<select value={layout} onChange={e => setLayout(e.target.value as typeof layout)}>
          {LAYOUTS.map(l => <option key={l} value={l}>{t(`labLayout_${l}`)}</option>)}</select></label>}
        <label className="field-label wide">{t(mode === 'generate' ? 'labPromptRequired' : 'labPrompt')}
          <textarea rows={3} maxLength={1600} value={prompt} onChange={e => setPrompt(e.target.value)} placeholder={t(`labPromptHint_${mode}`)}/></label>
      </div>
      <label className="check-row"><input type="checkbox" checked={consent} onChange={e => setConsent(e.target.checked)}/>{t('labConsent', {model: service?.model || ''})}</label>
      <button className="button primary" disabled={busy || !ready}><Sparkles size={16}/>{t(busy ? 'sending' : 'labMake')}</button>
    </form>
    <Section eyebrow={t('labEyebrow')} title={t('labStudies')} body={t('labStudiesBody')} className="lab-studies">
      {!lab ? <p className="muted">{t('loading')}</p> : !lab.jobs.length ? <div className="empty"><p>{t('labNone')}</p></div>
        : <div className="lab-grid">{lab.jobs.map(job => {
          const source = works.find(w => w.id === job.work_id);
          return <article key={job.id} className={`lab-card ${job.status}`}>
            <div className="lab-picture">{job.result_url ? (job.media_type === 'video' ? <video src={mediaUrl(job.result_url)} controls muted loop playsInline preload="metadata"/>
              : <a href={mediaUrl(job.result_url)} target="_blank" rel="noreferrer"><img src={mediaUrl(job.result_url)} alt=""/></a>)
              : job.status === 'failed' || job.status === 'cancelled' ? <X size={22}/> : <Loader size={22} className="spin"/>}</div>
            <div className="lab-caption">
              <strong>{t(`labMode_${job.mode}`)}{job.mode === 'style' && job.style !== 'natural' ? ` · ${t(`labStyle_${job.style}`)}` : ''}</strong>
              <small>{source ? title(source) : job.prompt.slice(0, 60) || '—'} · {job.seconds ? t('labSecondsValue', {count: job.seconds}) : t(`labLayout_${job.layout}`)}</small>
              <small className={job.status === 'failed' ? 'warn-text' : 'muted'}>{job.status === 'running' && job.mode === 'animate' ? t('labVideoRunning') : job.status === 'failed' ? t(t.has(job.error || '') ? job.error! : 'aiProviderUnavailable') : job.adopted ? t('labKept') : t(`labStatus_${job.status}`)}</small>
            </div>
            <div className="card-actions">
              {job.status === 'succeeded' && !job.adopted && <button className="button small" onClick={() => setKeeping(job)}><ImagePlus size={14}/>{t('labKeep')}</button>}
              {job.status === 'queued' && <button className="button small" onClick={() => void act(() => api(`/api/artist/lab/jobs/${job.id}/cancel`, {}), 'labCancelled')}>{t('cancel')}</button>}
              {!['queued', 'running'].includes(job.status) && <button className="icon-button" aria-label={t('delete')} title={t('delete')}
                onClick={() => {if (window.confirm(t('labDeleteConfirm'))) void act(() => api(`/api/artist/lab/jobs/${job.id}`, {}, 'DELETE'), 'labDeleted');}}><Trash2 size={15}/></button>}
            </div>
          </article>;
        })}</div>}
    </Section>
    {keeping && <KeepDialog job={keeping} source={works.find(w => w.id === keeping.work_id)} onClose={() => setKeeping(null)} onError={onNotice}
      onDone={async () => {setKeeping(null); onNotice('labKeptNotice'); await load(); await onAdopted();}}/>}
  </>;
}

function KeepDialog({job, source, onClose, onDone, onError}: {job: Job; source?: ArtistWork; onClose: () => void; onDone: () => Promise<void>; onError: (k: string) => void}) {
  const t = useTranslations();
  const [form, setForm] = useState({title_zh: source ? `${source.title_zh} · ${t(`labMode_${job.mode}`)}` : '', title_en: source ? `${source.title_en} · study` : '',
    category: job.mode === 'animate' ? 'motion' : source?.category || 'illustration', description: ''});
  const [busy, setBusy] = useState(false);
  async function submit(event: React.FormEvent) {
    event.preventDefault(); setBusy(true);
    try {await api(`/api/artist/lab/jobs/${job.id}/adopt`, form); await onDone();} catch (e) {onError(errorKey(e)); onClose();} finally {setBusy(false);}
  }
  return <Modal title={t('labKeepTitle')} onClose={onClose}>
    <form className="auth-form" onSubmit={submit}>
      <p className="muted">{t(job.mode === 'generate' ? 'labKeepBody_generated' : job.mode === 'animate' ? 'labKeepBody_animate' : 'labKeepBody_assisted')}</p>
      <label className="field-label">{t('titleZh')}<input required maxLength={120} value={form.title_zh} onChange={e => setForm({...form, title_zh: e.target.value})}/></label>
      <label className="field-label">{t('titleEn')}<input required maxLength={120} value={form.title_en} onChange={e => setForm({...form, title_en: e.target.value})}/></label>
      <label className="field-label">{t('category')}<select value={form.category} onChange={e => setForm({...form, category: e.target.value})}><CategoryOptions keep={form.category}/></select></label>
      <div className="modal-actions"><button type="button" className="button" onClick={onClose}>{t('cancel')}</button>
        <button className="button primary" disabled={busy}><ImagePlus size={16}/>{t(busy ? 'sending' : 'labKeep')}</button></div>
    </form>
  </Modal>;
}
