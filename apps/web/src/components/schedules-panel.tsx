'use client';
import {useCallback, useEffect, useMemo, useState} from 'react';
import {useLocale, useTranslations} from 'next-intl';
import {CalendarClock, Play, Plus, Save, Trash2} from 'lucide-react';
import {api, Device, errorKey, Playlist, Schedule, ScheduleRun} from '@/lib/api';
import Modal from './modal';

type Props = {devices: Device[]; onNotice: (key: string) => void; onRefresh: () => void; onDirty: (dirty: boolean) => void};
type Draft = {name: string; playlist_id: string; device_ids: string[]; timezone: string; kind: 'weekly' | 'once'; time_of_day: string; weekdays: number[]; run_at: string; enabled: boolean};

const browserZone = () => {try {return Intl.DateTimeFormat().resolvedOptions().timeZone || 'UTC';} catch {return 'UTC';}};
const zoneList = (): string[] => {
  const intl = Intl as unknown as {supportedValuesOf?: (key: string) => string[]};
  try {return intl.supportedValuesOf?.('timeZone') ?? [];} catch {return [];}
};
const blank = (): Draft => ({name: '', playlist_id: '', device_ids: [], timezone: browserZone(), kind: 'weekly', time_of_day: '09:00', weekdays: [0, 1, 2, 3, 4], run_at: '', enabled: true});
const weekdayKeys = ['mon', 'tue', 'wed', 'thu', 'fri', 'sat', 'sun'];

export default function SchedulesPanel({devices, onNotice, onRefresh, onDirty}: Props) {
  const t = useTranslations(), locale = useLocale();
  const tag = locale === 'zh' ? 'zh-CN' : 'en-US';
  const [schedules, setSchedules] = useState<Schedule[]>([]), [lists, setLists] = useState<Playlist[]>([]);
  const [id, setId] = useState(''), [version, setVersion] = useState(0), [draft, setDraft] = useState<Draft>(blank);
  const [dirty, setDirty] = useState(false), [busy, setBusy] = useState(false), [error, setError] = useState(''), [loading, setLoading] = useState(true);
  const [deleting, setDeleting] = useState<Schedule | null>(null), [lastRun, setLastRun] = useState<ScheduleRun | null>(null);
  const zones = useMemo(() => {const all = zoneList(); return all.includes(draft.timezone) ? all : [draft.timezone, ...all];}, [draft.timezone]);
  const bound = devices.filter(d => d.is_bound);

  const load = useCallback(async () => {
    try {
      const [s, p] = await Promise.all([api<Schedule[]>('/api/schedules'), api<Playlist[]>('/api/saved-playlists')]);
      setSchedules(s); setLists(p); setError('');
    } catch (e) {setError(errorKey(e));} finally {setLoading(false);}
  }, []);
  useEffect(() => {void load(); const timer = window.setInterval(() => void load(), 10000); return () => window.clearInterval(timer);}, [load]);
  useEffect(() => {onDirty(dirty); return () => onDirty(false);}, [dirty, onDirty]);
  useEffect(() => {setDraft(d => d.playlist_id || !lists.length ? d : {...d, playlist_id: lists[0].id});}, [lists]);

  function update<K extends keyof Draft>(key: K, value: Draft[K]) {setDraft(d => ({...d, [key]: value})); setDirty(true);}
  function toggle<T>(values: T[], value: T) {return values.includes(value) ? values.filter(v => v !== value) : [...values, value];}
  function open(s?: Schedule) {
    if (dirty && !window.confirm(t('discardChanges'))) return;
    setId(s?.id || ''); setVersion(s?.version || 0); setError(''); setDirty(false);
    setDraft(s ? {name: s.name, playlist_id: s.playlist_id, device_ids: s.device_ids, timezone: s.timezone, kind: s.kind, time_of_day: s.time_of_day || '09:00', weekdays: s.weekdays, run_at: s.run_at || '', enabled: s.enabled} : {...blank(), playlist_id: lists[0]?.id || ''});
  }
  async function save(event: React.FormEvent) {
    event.preventDefault(); setBusy(true); setError('');
    try {
      const body = {...draft, name: draft.name.trim(), time_of_day: draft.kind === 'weekly' ? draft.time_of_day : null, run_at: draft.kind === 'once' ? draft.run_at : null, ...(id ? {version} : {})};
      const saved = await api<Schedule>(id ? `/api/schedules/${id}` : '/api/schedules', body, id ? 'PUT' : 'POST');
      setId(saved.id); setVersion(saved.version); setDirty(false); await load(); onNotice('scheduleSaved');
    } catch (e) {setError(errorKey(e));} finally {setBusy(false);}
  }
  async function remove() {
    if (!deleting) return; setBusy(true);
    try {
      await api(`/api/schedules/${deleting.id}?version=${deleting.version}`, {}, 'DELETE');
      if (id === deleting.id) {setId(''); setVersion(0); setDraft(blank()); setDirty(false);}
      setDeleting(null); await load(); onNotice('scheduleDeleted');
    } catch (e) {onNotice(errorKey(e));} finally {setBusy(false);}
  }
  async function runNow(s: Schedule) {
    setBusy(true);
    try {setLastRun(await api<ScheduleRun>(`/api/schedules/${s.id}/run`, {})); await load(); onRefresh();}
    catch (e) {onNotice(errorKey(e));} finally {setBusy(false);}
  }
  const when = (epoch: number | null, zone?: string) => epoch ? new Date(epoch * 1000).toLocaleString(tag, {timeZone: zone, weekday: 'short', month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit'}) : '—';
  const describe = (s: Schedule) => s.kind === 'once' ? `${t('scheduleOnce')} · ${s.run_at?.replace('T', ' ')}` : `${s.weekdays.length === 7 ? t('everyDay') : s.weekdays.map(d => t(weekdayKeys[d])).join(' ')} · ${s.time_of_day}`;
  const deviceName = (deviceId: string | null) => devices.find(d => d.id === deviceId)?.name || deviceId || '—';
  const label = (key: string | null | undefined) => key && t.has(key) ? t(key) : t('requestError');
  const valid = !!draft.name.trim() && !!draft.playlist_id && !!draft.device_ids.length && (draft.kind === 'weekly' ? !!draft.weekdays.length && /^\d{2}:\d{2}$/.test(draft.time_of_day) : !!draft.run_at);

  return <div className="playlist-workspace schedule-workspace">
    <section className="playlist-collection">
      <div className="section-heading"><h2>{t('schedules')} <span className="count-label">{schedules.length}</span></h2><button className="button small" onClick={() => open()}><Plus size={16}/>{t('newSchedule')}</button></div>
      {loading ? <p>{t('loading')}</p> : !schedules.length ? <div className="compact-empty"><CalendarClock size={32}/><p>{t('noSchedules')}</p><small>{t('scheduleHelp')}</small></div> :
        <div className="saved-playlist-list">{schedules.map(s => <article key={s.id} className={`saved-playlist-card schedule-card ${id === s.id ? 'selected' : ''}`}>
          <button className="playlist-card-main" onClick={() => open(s)}>
            <span className="schedule-icon"><CalendarClock size={22}/></span>
            <div><h3>{s.name}</h3><p>{describe(s)} · {s.timezone}</p>
              <small>{lists.find(p => p.id === s.playlist_id)?.name || s.playlist_id} · {t('devicesSelected', {count: s.device_ids.length})}</small>
              <small className="schedule-next">{s.enabled ? (s.next_run_at ? `${t('nextRun')}: ${when(s.next_run_at)}` : t('scheduleFinished')) : t('schedulePaused')}</small>
            </div>
          </button>
          {!!s.runs.length && <ul className="schedule-runs" aria-label={t('recentRuns')}>{s.runs.slice(0, 3).map(r => <li key={r.id}><time>{when(r.fired_at)}</time><span className={`status ${r.status === 'fired' ? 'applied' : r.status === 'missed' ? 'expired' : r.status}`}>{t(`run_${r.status}`)}</span>{r.trigger === 'manual' && <small>{t('manualRun')}</small>}</li>)}</ul>}
          <div className="playlist-card-actions">
            <button className="button small" disabled={busy} onClick={() => void runNow(s)}><Play size={14}/>{t('runNow')}</button>
            <button className="icon-button" onClick={() => setDeleting(s)} aria-label={`${t('deleteSchedule')}: ${s.name}`}><Trash2 size={16}/></button>
          </div>
        </article>)}</div>}
    </section>
    <section className="playlist-builder">
      <div className="section-heading"><div><h2>{t(id ? 'editSchedule' : 'newSchedule')}</h2><p>{t('scheduleBuilderHint')}</p></div><CalendarClock size={23}/></div>
      {!lists.length && !loading ? <p className="help-text">{t('schedulesNeedPlaylist')}</p> :
      <form onSubmit={save}>
        <div className="field-grid">
          <label>{t('scheduleName')}<input required maxLength={80} value={draft.name} onChange={e => update('name', e.target.value)} placeholder={t('schedulePlaceholder')}/></label>
          <label>{t('savedPlaylists')}<select value={draft.playlist_id} onChange={e => update('playlist_id', e.target.value)}>{lists.map(p => <option key={p.id} value={p.id}>{p.name} · {p.artwork_ids.length} {t('total')}</option>)}</select></label>
        </div>
        <div className="segmented schedule-kind" role="group" aria-label={t('repeat')}>
          {(['weekly', 'once'] as const).map(k => <button type="button" key={k} className={draft.kind === k ? 'selected' : ''} aria-pressed={draft.kind === k} onClick={() => update('kind', k)}>{t(k === 'weekly' ? 'scheduleWeekly' : 'scheduleOnce')}</button>)}
        </div>
        {draft.kind === 'weekly' ? <>
          <div className="weekday-picker" role="group" aria-label={t('repeat')}>{weekdayKeys.map((key, day) => <button type="button" key={key} aria-pressed={draft.weekdays.includes(day)} className={draft.weekdays.includes(day) ? 'selected' : ''} onClick={() => update('weekdays', toggle(draft.weekdays, day).sort())}>{t(key)}</button>)}</div>
          <div className="field-grid"><label>{t('timeOfDay')}<input type="time" required value={draft.time_of_day} onChange={e => update('time_of_day', e.target.value)}/></label>
            <label>{t('timezone')}<select value={draft.timezone} onChange={e => update('timezone', e.target.value)}>{zones.map(z => <option key={z} value={z}>{z}</option>)}</select></label></div>
        </> : <div className="field-grid"><label>{t('runAt')}<input type="datetime-local" required value={draft.run_at} onChange={e => update('run_at', e.target.value.slice(0, 16))}/></label>
          <label>{t('timezone')}<select value={draft.timezone} onChange={e => update('timezone', e.target.value)}>{zones.map(z => <option key={z} value={z}>{z}</option>)}</select></label></div>}
        <p className="field-label">{t('chooseTargets')}</p>
        {!bound.length ? <p className="help-text">{t('noBound')}</p> : <div className="target-checklist">{bound.map(d => <label key={d.id} className="checkbox-label"><input type="checkbox" checked={draft.device_ids.includes(d.id)} onChange={() => update('device_ids', toggle(draft.device_ids, d.id))}/><span><strong>{d.name}</strong><small>{d.group_name} · {t(d.is_online ? 'online' : 'offline')}</small></span></label>)}</div>}
        <label className="checkbox-label schedule-enabled"><input type="checkbox" checked={draft.enabled} onChange={e => update('enabled', e.target.checked)}/><span>{t('scheduleEnabled')}</span></label>
        <p className="help-text">{t('scheduleRules')}</p>
        {dirty && <p className="help-text">{t('unsavedChanges')}</p>}
        {error && <p className="form-error" role="alert">{label(error)}</p>}
        <button className="button primary full-width" disabled={busy || !valid}><Save size={17}/>{t(busy ? 'saving' : 'saveSchedule')}</button>
      </form>}
    </section>
    {deleting && <Modal title={t('deleteSchedule')} onClose={() => !busy && setDeleting(null)}><p className="dialog-copy">{t('deleteScheduleConfirm', {name: deleting.name})}</p><div className="modal-actions"><button className="button" onClick={() => setDeleting(null)} disabled={busy}>{t('cancel')}</button><button className="button danger" disabled={busy} onClick={() => void remove()}><Trash2 size={16}/>{t('confirmDelete')}</button></div></Modal>}
    {lastRun && <Modal title={t('deploymentResults')} onClose={() => setLastRun(null)}><div className="deployment-results">{lastRun.results.map((row, index) => <div className="deployment-result" key={row.device_id || index}><span>{deviceName(row.device_id)}</span><span className={`status ${row.status}`}>{row.error ? label(row.error) : label(row.status)}</span></div>)}</div><p className="help-text">{t('deploymentAckHint')}</p><div className="modal-actions"><button className="button" onClick={() => setLastRun(null)}>{t('done')}</button></div></Modal>}
  </div>;
}
