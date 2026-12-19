'use client';
/**
 * How a frame shows art: brightness, sleep hours, a caption, the order and pace of works, and how one work gives way
 * to the next. Saved for the frame and sent to it; the frame keeps the settings and applies them offline too.
 * The same settings can be given to other frames of the home in one go (the two halves of a screen wall, say).
 */
import {useState} from 'react';
import {useTranslations} from 'next-intl';
import {Check, Crop, Moon, RectangleHorizontal, Shuffle, Sun, Tag, Timer, Waves, Wind} from 'lucide-react';
import {api, Aspect, ASPECTS, Device, errorKey, FitMode, FrameSettings} from '@/lib/api';
import Modal from '../modal';

export const DEFAULT_SETTINGS: FrameSettings = {brightness: 100, sleep: {enabled: false, start: '23:00', end: '07:00'}, caption: false, shuffle: false, transition: 'fade', interval_seconds: null, fit: 'auto'};
const PACES = [30, 60, 300, 600, 1800, 3600];
type Result = {results: {device_id: string; status: string; supported?: boolean; delivered?: boolean}[]};

export function FrameSettingsDialog({device, others, onClose, onSaved}: {device: Device; others: Device[]; onClose: () => void; onSaved: () => void}) {
  const t = useTranslations();
  const [settings, setSettings] = useState<FrameSettings>({...DEFAULT_SETTINGS, ...device.settings});
  const [also, setAlso] = useState<string[]>([]);
  const [aspect, setAspect] = useState<Aspect>(device.aspect || '16:9'), [orientation, setOrientation] = useState(device.orientation === 'portrait' ? 'portrait' : 'landscape');
  const [busy, setBusy] = useState(false), [error, setError] = useState('');
  const set = (patch: Partial<FrameSettings>) => setSettings(old => ({...old, ...patch}));
  const pace = (seconds: number) => seconds < 60 ? t('fsSeconds', {seconds}) : t('fsMinutes', {minutes: seconds / 60});
  async function submit(event: React.FormEvent) {
    event.preventDefault(); setBusy(true); setError('');
    try {
      if (aspect !== (device.aspect || '16:9') || orientation !== device.orientation) await api(`/api/devices/${device.id}`, {aspect, orientation}, 'PATCH');
      await api<Result>(`/api/devices/${device.id}/settings`, {settings, also}, 'PUT'); onSaved();
    }
    catch (e) {setError(errorKey(e));} finally {setBusy(false);}
  }
  return <Modal title={t('fsTitle', {name: device.name})} onClose={onClose}>
    <form className="fs-form" onSubmit={submit}>
      {device.settings_supported === false && <p className="fs-old">{t('fsUnsupported')}</p>}
      <div className="fs-row"><span className="fs-icon"><RectangleHorizontal size={18}/></span>
        <label className="fs-main" htmlFor="fs-aspect"><strong>{t('fsFormat')}</strong><small>{t('fsFormatHint')}</small></label>
        <div className="fs-control fs-pair"><select id="fs-aspect" value={aspect} onChange={e => setAspect(e.target.value as Aspect)}>
          {ASPECTS.map(a => <option key={a} value={a}>{a}</option>)}</select>
          {aspect !== '1:1' && <select aria-label={t('orientation')} value={orientation} onChange={e => setOrientation(e.target.value)}>
            <option value="landscape">{t('landscape')}</option><option value="portrait">{t('portrait')}</option></select>}</div></div>
      <div className="fs-row"><span className="fs-icon"><Crop size={18}/></span>
        <label className="fs-main" htmlFor="fs-fit"><strong>{t('fsFit')}</strong><small>{t(`fsFitHint_${settings.fit || 'auto'}`)}</small></label>
        <div className="fs-control"><select id="fs-fit" value={settings.fit || 'auto'} onChange={e => set({fit: e.target.value as FitMode})}>
          {(['auto', 'mat', 'fill'] as const).map(mode => <option key={mode} value={mode}>{t(`fsFit_${mode}`)}</option>)}</select></div></div>
      <div className="fs-row"><span className="fs-icon"><Wind size={18}/></span>
        <label className="fs-main" htmlFor="fs-motion"><strong>{t('fsMotion')}</strong><small>{t('fsMotionHint')}</small></label>
        <div className="fs-control"><Switch id="fs-motion" checked={settings.motion === 'gentle'} onChange={on => set({motion: on ? 'gentle' : 'off'})}/></div></div>
      <div className="fs-row"><span className="fs-icon"><Sun size={18}/></span>
        <label className="fs-main" htmlFor="fs-brightness"><strong>{t('fsBrightness')}</strong><small>{t('fsBrightnessHint')}</small></label>
        <div className="fs-control fs-range"><input id="fs-brightness" type="range" min={20} max={100} step={5} value={settings.brightness}
          onChange={e => set({brightness: Number(e.target.value)})}/><output>{settings.brightness}%</output></div></div>
      <div className="fs-row"><span className="fs-icon"><Moon size={18}/></span>
        <label className="fs-main" htmlFor="fs-sleep"><strong>{t('fsSleep')}</strong><small>{t('fsSleepHint')}</small></label>
        <div className="fs-control"><Switch id="fs-sleep" checked={settings.sleep.enabled} onChange={enabled => set({sleep: {...settings.sleep, enabled}})}/></div>
        {settings.sleep.enabled && <div className="fs-extra">
          <label>{t('fsSleepFrom')}<input type="time" required value={settings.sleep.start} onChange={e => set({sleep: {...settings.sleep, start: e.target.value}})}/></label>
          <label>{t('fsSleepTo')}<input type="time" required value={settings.sleep.end} onChange={e => set({sleep: {...settings.sleep, end: e.target.value}})}/></label>
        </div>}</div>
      <div className="fs-row"><span className="fs-icon"><Tag size={18}/></span>
        <label className="fs-main" htmlFor="fs-caption"><strong>{t('fsCaption')}</strong><small>{t('fsCaptionHint')}</small></label>
        <div className="fs-control"><Switch id="fs-caption" checked={settings.caption} onChange={caption => set({caption})}/></div></div>
      <div className="fs-row"><span className="fs-icon"><Timer size={18}/></span>
        <label className="fs-main" htmlFor="fs-pace"><strong>{t('fsPace')}</strong><small>{t('fsPaceHint')}</small></label>
        <div className="fs-control"><select id="fs-pace" value={settings.interval_seconds ?? ''} onChange={e => set({interval_seconds: e.target.value ? Number(e.target.value) : null})}>
          <option value="">{t('fsPaceAuto')}</option>{PACES.map(seconds => <option key={seconds} value={seconds}>{pace(seconds)}</option>)}</select></div></div>
      <div className="fs-row"><span className="fs-icon"><Shuffle size={18}/></span>
        <label className="fs-main" htmlFor="fs-shuffle"><strong>{t('fsShuffle')}</strong><small>{t('fsShuffleHint')}</small></label>
        <div className="fs-control"><Switch id="fs-shuffle" checked={settings.shuffle} onChange={shuffle => set({shuffle})}/></div></div>
      <div className="fs-row"><span className="fs-icon"><Waves size={18}/></span>
        <label className="fs-main" htmlFor="fs-fade"><strong>{t('fsFade')}</strong><small>{t('fsFadeHint')}</small></label>
        <div className="fs-control"><Switch id="fs-fade" checked={settings.transition === 'fade'} onChange={on => set({transition: on ? 'fade' : 'none'})}/></div></div>
      {others.length > 0 && <fieldset className="fs-also"><legend>{t('fsAlso')}</legend>
        {others.map(d => <label key={d.id}><input type="checkbox" checked={also.includes(d.id)}
          onChange={() => setAlso(old => old.includes(d.id) ? old.filter(x => x !== d.id) : [...old, d.id])}/>{d.name}</label>)}</fieldset>}
      {error && <p className="form-error" role="alert">{t(t.has(error) ? error : 'requestError')}</p>}
      <div className="modal-actions"><button type="button" className="button" onClick={onClose}>{t('cancel')}</button>
        <button className="button primary" disabled={busy}><Check size={16}/>{t(busy ? 'sending' : 'save')}</button></div>
    </form>
  </Modal>;
}

function Switch({id, checked, onChange}: {id: string; checked: boolean; onChange: (next: boolean) => void}) {
  return <button type="button" id={id} role="switch" aria-checked={checked} className={`g-switch ${checked ? 'on' : ''}`} onClick={() => onChange(!checked)}><span/></button>;
}
