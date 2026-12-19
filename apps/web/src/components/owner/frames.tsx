'use client';
/** Frames page: the fleet with per-frame settings, pairing (code or browser frame) and recent commands. */
import {useEffect, useRef, useState} from 'react';
import {useLocale, useTranslations} from 'next-intl';
import {BellRing, Check, Clock3, Copy, ExternalLink, KeyRound, Monitor, Moon, SlidersHorizontal, Unlink, X} from 'lucide-react';
import {api, Artwork, Command, Device, errorKey, playerUrl, portalPath} from '@/lib/api';
import DeviceFleet from '../device-fleet';
import {useAuthStatus} from '../store/store-data';
import {asleepNow, Framed, titleOf} from '../shell/gallery';

const BROWSER_MODEL = 'Browser frame';
const timeLocale = (locale: string) => locale === 'zh' ? 'zh-CN' : 'en-US';

export function FramesView({devices, artworks, commands, canAdmin, onNotice, onRefresh, onSettings, onCollections}: {
  devices: Device[]; artworks: Artwork[]; commands: Command[]; canAdmin: boolean; onNotice: (key: string) => void; onRefresh: () => void;
  onSettings: (device: Device) => void; onCollections: () => void;
}) {
  const t = useTranslations();
  const locale = useLocale();
  return <>
    <section>
      <div className="frames-tools"><a className="text-button" href={`${portalPath(locale, 'owner')}?view=preview`} target="_blank" rel="noreferrer"><ExternalLink size={14}/>{t('ownerLiveView')}</a></div>
      <DeviceFleet devices={devices} onNotice={onNotice} onRefresh={onRefresh} renderDevice={d =>
        <DeviceCard key={`${d.id}-${d.is_bound}-${d.group_name}-${d.name}`} device={d} current={artworks.find(a => a.id === d.current_artwork_id)} canAdmin={canAdmin}
          onSaved={() => {onNotice('saveSuccess'); onRefresh();}} onUnpaired={() => {onNotice('deviceUnpaired'); onRefresh();}} onError={onNotice}
          onSettings={() => onSettings(d)} onCollections={onCollections}/>}/>
    </section>
    <details className="g-details"><summary>{t('galActivity')}</summary><Activity devices={devices} commands={commands}/></details>
  </>;
}

/** The latest commands sent to frames and how far each got. */
export function Activity({devices, commands, limit = 6}: {devices: Device[]; commands: Command[]; limit?: number}) {
  const t = useTranslations();
  const locale = useLocale();
  const label = (key: string) => t(t.has(key) ? key : 'requestError');
  return <section className="history-section">
    <div className="section-heading"><div><h2>{t('history')}</h2><p>{t('historyHint')}</p></div><Clock3 size={20}/></div>
    {!commands.length ? <div className="history-empty">{t('noCommands')}</div> : <div className="history-table">{commands.slice(0, limit).map(c =>
      <div key={c.id} className="history-row"><Monitor size={18}/><strong>{devices.find(d => d.id === c.device_id)?.name || c.device_id}</strong><code>{c.id.slice(0, 8)}</code>
        <time>{new Date(c.created_at * 1000).toLocaleTimeString(timeLocale(locale))}</time><span className={`status ${c.status}`}>{label(c.status)}</span></div>)}</div>}
  </section>;
}

function DeviceCard({device: d, current, canAdmin, onSaved, onUnpaired, onError, onSettings, onCollections}: {
  device: Device; current: Artwork | undefined; canAdmin: boolean; onSaved: () => void; onUnpaired: () => void; onError: (key: string) => void;
  onSettings: () => void; onCollections: () => void;
}) {
  const t = useTranslations();
  const locale = useLocale();
  const [name, setName] = useState(d.name), [group, setGroup] = useState(d.group_name), [busy, setBusy] = useState(false);
  const [link, setLink] = useState('');
  async function run(action: () => Promise<void>) {
    setBusy(true);
    try {await action();} catch (e) {onError(errorKey(e));} finally {setBusy(false);}
  }
  const newLink = () => {
    if (!window.confirm(t('browserFrameNewLinkConfirm', {name: d.name}))) return;
    void run(async () => setLink(browserFrameLink(locale, await api<FrameCredentials>(`/api/devices/${d.id}/browser-link`, {}))));
  };
  const unpair = () => {
    if (!window.confirm(t('unpairConfirm', {name: d.name}))) return;
    void run(async () => {await api(`/api/devices/${d.id}/unpair`, {}); onUnpaired();});
  };
  const save = (e: React.FormEvent) => {e.preventDefault(); void run(async () => {await api(`/api/devices/${d.id}`, {name, group_name: group}, 'PATCH'); onSaved();});};
  return <article className="device-card">
    <div className="device-preview"><span className={`device-hang ${d.orientation === 'portrait' ? 'tall' : ''}`}>
      <Framed work={current} portrait={d.orientation === 'portrait'} tone="oak"><Monitor size={34} strokeWidth={1}/></Framed></span>
      <span className={`status ${d.is_online ? 'applied' : ''}`}><span className={`dot ${d.is_online ? '' : 'off'}`}/>{t(d.is_online ? 'online' : 'offline')}</span></div>
    <div className="device-card-body">
      <h3>{d.name}</h3>
      <p className="device-now">{d.is_bound && asleepNow(d.settings?.sleep) ? <><Moon size={14}/>{t('galAsleep', {time: d.settings?.sleep.end || ''})}</>
        : current ? t('galShowing', {title: locale === 'zh' ? current.title_zh : current.title_en}) : t('waiting')}</p>
      {d.is_bound && <div className="g-chips">
        <span className="g-chip quiet">{d.aspect === '1:1' ? '1:1' : `${d.aspect || '16:9'} · ${t(d.orientation === 'portrait' ? 'portrait' : 'landscape')}`}</span>
        {d.following && <button type="button" className="g-chip" onClick={onCollections}><BellRing size={12}/>{t('galFollows', {title: titleOf(locale, d.following)})}</button>}
        {canAdmin && <button type="button" className="g-chip quiet" onClick={onSettings}><SlidersHorizontal size={12}/>{t('fsOpen')}</button>}
      </div>}
      {!d.is_bound && <span className="status">{t('unbound')}</span>}
      <details className="tech-details"><summary>{t(d.is_bound && canAdmin ? 'galManage' : 'galTech')}</summary>
        {d.is_bound && canAdmin && <form onSubmit={save}>
          <label>{t('deviceName')}<input value={name} maxLength={80} required onChange={e => setName(e.target.value)}/></label>
          <label>{t('group')}<input value={group} maxLength={80} required onChange={e => setGroup(e.target.value)}/></label>
          <div className="device-card-actions">
            <button className="button small" disabled={busy || !name.trim() || !group.trim()}><Check size={15}/>{t('rename')}</button>
            {d.model === BROWSER_MODEL && <button type="button" className="button small" disabled={busy} onClick={newLink}><KeyRound size={15}/>{t('browserFrameNewLink')}</button>}
            <button type="button" className="button small danger" disabled={busy} onClick={unpair}><Unlink size={15}/>{t('unpair')}</button>
          </div>
          {link && <div className="device-link"><FrameLink link={link}/><button type="button" className="text-button" onClick={() => setLink('')}>{t('done')}</button></div>}
        </form>}
        <dl>
          <div><dt>{t('galModel')}</dt><dd>{d.model} · {d.id}</dd></div>
          <div><dt>{t('heartbeat')}</dt><dd>{d.last_seen ? new Date(d.last_seen * 1000).toLocaleTimeString(timeLocale(locale)) : '—'}</dd></div>
          <div><dt>{t('galNetwork')}</dt><dd>{d.lan_ip || '—'} · {d.firmware}</dd></div>
        </dl>
      </details>
    </div>
  </article>;
}

type FrameCredentials = {device_id: string; device_token: string};

/** The device token travels in the #fragment, which browsers never send to a server. */
function browserFrameLink(locale: string, frame: FrameCredentials): string {
  return `${window.location.origin}/${locale}/frame#d=${encodeURIComponent(frame.device_id)}&t=${encodeURIComponent(frame.device_token)}`;
}

function FrameLink({link}: {link: string}) {
  const t = useTranslations();
  const [copied, setCopied] = useState(false);
  async function copy() {try {await navigator.clipboard.writeText(link); setCopied(true);} catch {window.prompt(t('browserFrameNewLinkCopy'), link);}}
  return <div>
    <div className="frame-link"><input readOnly value={link} onFocus={e => e.currentTarget.select()} aria-label={t('browserFrameLink')}/></div>
    <div className="frame-link-actions">
      <a className="button primary" href={link} target="_blank" rel="noreferrer"><ExternalLink size={16}/>{t('browserFrameOpen')}</a>
      <button type="button" className="button" onClick={() => void copy()}><Copy size={16}/>{t(copied ? 'browserFrameCopied' : 'browserFrameCopy')}</button>
    </div>
  </div>;
}

/** Pair a real frame with its 6-digit code, or create a browser frame (test tab, old phone, tablet, TV). */
export function PairDialog({onClose, onPaired}: {onClose: () => void; onPaired: () => void}) {
  const t = useTranslations();
  const devTools = Boolean(useAuthStatus()?.features.local_player);
  const locale = useLocale();
  const dialog = useRef<HTMLDialogElement>(null);
  const [mode, setMode] = useState<'code' | 'browser'>('code');
  const [code, setCode] = useState(''), [name, setName] = useState('');
  const [orientation, setOrientation] = useState<'landscape' | 'portrait'>('landscape');
  const [link, setLink] = useState(''), [busy, setBusy] = useState(false), [error, setError] = useState('');
  useEffect(() => {const d = dialog.current; d?.showModal(); return () => d?.close();}, []);
  const message = (key: string) => t(t.has(key) ? key : 'requestError');
  async function submit(event: React.FormEvent) {
    event.preventDefault(); setBusy(true); setError('');
    try {
      if (mode === 'browser') {
        setLink(browserFrameLink(locale, await api<FrameCredentials>('/api/devices/browser', {name: name.trim(), orientation})));
        setName(''); onPaired();
      } else {
        await api('/api/devices/pair', {pair_code: code, device_name: name.trim()});
        onPaired(); onClose();
      }
    } catch (e) {setError(errorKey(e));} finally {setBusy(false);}
  }
  const switchMode = (next: 'code' | 'browser') => {setMode(next); setError('');};
  return <dialog ref={dialog} className="pair-dialog" onCancel={e => {e.preventDefault(); onClose();}} onClick={e => {if (e.target === dialog.current) onClose();}}>
    <form onSubmit={submit}>
      <div className="modal-heading"><span className="modal-icon"><Monitor size={25}/></span><button type="button" className="icon-button" onClick={onClose} aria-label={t('cancel')}><X size={20}/></button></div>
      <h2>{t('pair')}</h2>
      <div className="pair-modes" role="group">
        <button type="button" aria-pressed={mode === 'code'} onClick={() => switchMode('code')}>{t('pairModeCode')}</button>
        <button type="button" aria-pressed={mode === 'browser'} onClick={() => switchMode('browser')}>{t('pairModeBrowser')}</button>
      </div>
      {mode === 'code' ? <>
        <p>{t(devTools ? 'pairHint' : 'pairHintFrame')}</p>
        {/* The simulated frame is a development tool; a deployed site (ARTFRAME_ENV=production) pairs real frames only. */}
        {devTools && <a className="player-link" href={playerUrl()} target="_blank" rel="noreferrer">{t('openPlayer')} <ExternalLink size={14}/></a>}
        <label>{t('pairCode')}<input autoFocus required inputMode="numeric" pattern="[0-9]{6}" maxLength={6} value={code} onChange={e => setCode(e.target.value.replace(/\D/g, ''))} placeholder="000000" className="code-input"/></label>
        <label>{t('deviceName')}<input required maxLength={80} value={name} onChange={e => setName(e.target.value)} placeholder={t('pairNamePlaceholder')}/></label>
        {error && <p className="form-error" role="alert">{message(error)}</p>}
        <div className="modal-actions"><button className="button" type="button" onClick={onClose}>{t('cancel')}</button>
          <button className="button primary" disabled={busy || code.length !== 6 || !name.trim()}>{t(busy ? 'sending' : 'confirmPair')}</button></div>
      </> : link ? <>
        <p>{t('browserFrameCreated')}</p>
        <FrameLink link={link}/>
        <p className="muted">{t('browserFrameLinkWarning')}</p>
        <div className="modal-actions"><button className="button" type="button" onClick={() => setLink('')}>{t('browserFrameAnother')}</button>
          <button className="button primary" type="button" onClick={onClose}>{t('done')}</button></div>
      </> : <>
        <p>{t('browserFrameHint')}</p>
        <label>{t('deviceName')}<input autoFocus required maxLength={80} value={name} onChange={e => setName(e.target.value)} placeholder={t('browserFrameNamePlaceholder')}/></label>
        <label>{t('orientation')}<select value={orientation} onChange={e => setOrientation(e.target.value as 'landscape' | 'portrait')}>
          <option value="landscape">{t('landscape')}</option><option value="portrait">{t('portrait')}</option></select></label>
        {error && <p className="form-error" role="alert">{message(error)}</p>}
        <div className="modal-actions"><button className="button" type="button" onClick={onClose}>{t('cancel')}</button>
          <button className="button primary" disabled={busy || !name.trim()}>{t(busy ? 'sending' : 'browserFrameCreate')}</button></div>
      </>}
    </form>
  </dialog>;
}
