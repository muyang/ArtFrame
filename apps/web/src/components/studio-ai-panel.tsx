'use client';

import {useCallback, useEffect, useRef, useState} from 'react';
import {useTranslations} from 'next-intl';
import {WandSparkles} from 'lucide-react';
import {api, errorKey, mediaUrl} from '@/lib/api';
import type {Layout} from '@/lib/studio';

type Mode = 'generate' | 'style' | 'outpaint';
type Job = {id: string; mode: Mode; layout: Layout; status: string; result_url: string | null; error: string | null};
type Queue = {configured: boolean; model: string; jobs: Job[]};
const styles = ['natural', 'watercolor', 'ink', 'oil', 'film'];

export default function StudioAI({source, layout, onApply}: {
  source: string | null; layout: Layout; onApply: (url: string, layout: Layout) => void;
}) {
  const t = useTranslations();
  const [queue, setQueue] = useState<Queue | null>(null);
  const [mode, setMode] = useState<Mode>('style');
  const [style, setStyle] = useState('watercolor');
  const [prompt, setPrompt] = useState('');
  const [consent, setConsent] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [unavailable, setUnavailable] = useState(false);
  const submission = useRef<{signature: string; key: string} | null>(null);
  const latestRequest = useRef(0);
  const refresh = useCallback(async () => {
    const request = ++latestRequest.current;
    try {
      const result = await api<Queue>('/api/studio/ai/jobs');
      if (request !== latestRequest.current) return;
      setQueue(result);
      setUnavailable(false);
    } catch {
      if (request === latestRequest.current) setUnavailable(true);
    }
  }, []);
  useEffect(() => {
    void refresh();
    const timer = window.setInterval(() => void refresh(), 2500);
    return () => {latestRequest.current++; window.clearInterval(timer);};
  }, [refresh]);

  const validSource = mode === 'generate' || source?.endsWith('.jpg');
  const hasPrompt = mode === 'outpaint' || !!prompt.trim() || mode === 'style' && style !== 'natural';
  useEffect(() => {setConsent(false);}, [source, layout]);
  async function submit(event: React.FormEvent) {
    event.preventDefault();
    if (busy || !queue?.configured || !validSource || !hasPrompt || !consent) return;
    setBusy(true);
    setError('');
    const config = {mode, style, prompt: prompt.trim(), layout, source: mode === 'generate' ? null : source, consent};
    const signature = JSON.stringify(config);
    const key = submission.current?.signature === signature ? submission.current.key : crypto.randomUUID();
    submission.current = {signature, key};
    try {
      await api('/api/studio/ai/jobs', {...config, request_key: key});
      submission.current = null;
      setConsent(false);
      await refresh();
    } catch (err) {setError(errorKey(err));}
    finally {setBusy(false);}
  }

  async function cancel(job: Job) {
    try {await api(`/api/studio/ai/jobs/${job.id}/cancel`, {}); await refresh();}
    catch (err) {setError(errorKey(err));}
  }

  return <section className="control-section studio-job-panel">
    <h3><WandSparkles size={17}/>{t('studioAiTitle')}</h3>
    <p className="help-text" role={unavailable ? 'alert' : undefined}>
      {unavailable ? t('connectionError') : !queue ? t('loading') : queue.configured ? t('aiProviderReady', {model: queue.model}) : t('aiNotConfigured')}
    </p>
    <form className="field-grid" onSubmit={submit}>
      <label>{t('studioAiMode')}<select value={mode} onChange={e => {
        const next = e.target.value as Mode;
        setMode(next);
        setStyle(next === 'style' ? 'watercolor' : 'natural');
        setConsent(false);
      }}>
        <option value="style">{t('ai_mode_style')}</option><option value="outpaint">{t('ai_mode_outpaint')}</option><option value="generate">{t('ai_mode_generate')}</option>
      </select></label>
      <label>{t('studioAiStyle')}<select value={style} onChange={e => setStyle(e.target.value)}>
        {styles.map(value => <option key={value} value={value}>{t(`ai_style_${value}`)}</option>)}
      </select></label>
      <label>{t('studioAiPrompt')}<textarea value={prompt} rows={3} maxLength={1600} onChange={e => setPrompt(e.target.value)}/></label>
      {!validSource && <p className="help-text">{t('aiRasterRequired')}</p>}
      <label className="checkbox-label"><input type="checkbox" checked={consent} onChange={e => setConsent(e.target.checked)}/><span>{t('studioAiConsent')}</span></label>
      <button className="button primary full-width" disabled={busy || unavailable || !queue?.configured || !validSource || !hasPrompt || !consent}><WandSparkles size={16}/>{t('studioAiSubmit')}</button>
    </form>
    {error && <p className="form-error" role="alert">{t(t.has(error) ? error : 'requestError')}</p>}
    {!!queue?.jobs.length && <div className="studio-job-list" aria-label={t('studioAiJobs')}>
      {queue.jobs.map(job => <article key={job.id}>
        {job.result_url && <img src={mediaUrl(job.result_url)} alt={t(`ai_mode_${job.mode}`)}/>}
        <div><strong>{t(`ai_mode_${job.mode}`)}</strong><p>{t(`ai_status_${job.status}`)}</p>
          {job.error && <p className="form-error">{t(t.has(job.error) ? job.error : 'requestError')}</p>}
        </div>
        {job.result_url && <button className="button small" onClick={() => onApply(job.result_url!, job.layout)}>{t('studioApplyResult')}</button>}
        {job.status === 'queued' && <button className="button small" onClick={() => void cancel(job)}>{t('cancel')}</button>}
      </article>)}
    </div>}
  </section>;
}
