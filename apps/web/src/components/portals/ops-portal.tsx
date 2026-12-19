'use client';
import {useCallback, useEffect, useState} from 'react';
import {useLocale, useTranslations} from 'next-intl';
import {Activity, CalendarX2, CircleAlert, CircleCheck, MonitorSmartphone, Search, Send} from 'lucide-react';
import {api, errorKey, formatTime} from '@/lib/api';
import PortalShell, {readTab, writeTab} from './portal-shell';
import {Kpi, Notice} from '../shell/ui';

const TABS = ['overview', 'devices', 'commands', 'schedules'] as const;
type TabKey = typeof TABS[number];
const REFRESH_MS = 10000;
type Check = {ok: boolean; [key: string]: unknown};
type Overview = {status: string; checks: Record<string, Check>; version: string; storage: string; uptime_seconds: number; metrics_enabled: boolean;
  devices: {bound: number; connected: number; seen_recently: number; unbound: number; firmware: {firmware: string; devices: number}[]};
  commands: {by_status: Record<string, number>; backlog_age_seconds: number; applied_last_hour: number; avg_ack_seconds: number | null; failed_last_hour: number};
  schedules_24h: Record<string, number>; studio_jobs: Record<string, number>; accounts: {workspaces: number; users: number}};
type OpsDevice = {id: string; name: string; model: string; state: 'online' | 'offline' | 'unbound'; lan_ip: string; last_seen: number | null; firmware: string;
  capabilities: string[]; workspace_name: string | null; pending: number; failed: number};
type OpsCommand = {id: string; device_id: string; status: string; attempts: number; created_at: number; last_sent: number | null; acknowledged_at: number | null; error: string | null; wall_deployment_id: string | null; workspace_name: string | null};
type Run = {id: string; schedule_name: string | null; workspace_name: string | null; status: string; trigger: string; scheduled_for: number | null; fired_at: number; results: {device_id: string | null; status: string; error?: string}[]};

const duration = (seconds: number) => seconds < 90 ? `${Math.round(seconds)}s` : seconds < 5400 ? `${Math.round(seconds / 60)}m` : seconds < 172800 ? `${Math.round(seconds / 3600)}h` : `${Math.round(seconds / 86400)}d`;

export default function OpsPortal() {
  const t = useTranslations();
  const [tab, setTabState] = useState<TabKey>('overview');
  const [overview, setOverview] = useState<Overview | null>(null);
  const [notice, setNotice] = useState('');
  const [tick, setTick] = useState(0);
  useEffect(() => {const sync = () => setTabState(readTab(TABS, 'overview')); sync(); window.addEventListener('popstate', sync); return () => window.removeEventListener('popstate', sync);}, []);
  const setTab = (key: TabKey) => {setTabState(key); writeTab(key);};
  const load = useCallback(async () => {try {setOverview(await api<Overview>('/api/ops/overview'));} catch (e) {setNotice(errorKey(e));}}, []);
  useEffect(() => {void load(); const timer = window.setInterval(() => {void load(); setTick(n => n + 1);}, REFRESH_MS); return () => window.clearInterval(timer);}, [load]);
  useEffect(() => {if (!notice) return; const timer = window.setTimeout(() => setNotice(''), 6000); return () => window.clearTimeout(timer);}, [notice]);
  const icons = {overview: Activity, devices: MonitorSmartphone, commands: Send, schedules: CalendarX2};
  const offline = overview ? overview.devices.bound - overview.devices.seen_recently : 0;
  return <PortalShell portal="ops" tabs={TABS.map(key => ({key, icon: icons[key], count: key === 'devices' ? offline || undefined : key === 'commands' ? overview?.commands.failed_last_hour || undefined : undefined}))}
    active={tab} onTab={setTab} title={t(`opsTab_${tab}`)} subtitle={t(`opsIntro_${tab}`)} onRefresh={() => {void load(); setTick(n => n + 1);}}>
    {notice && <Notice notice={notice}/>}
    {tab === 'overview' && overview && <OverviewPanel data={overview}/>}
    {tab === 'devices' && <DevicesPanel tick={tick} onNotice={setNotice}/>}
    {tab === 'commands' && <CommandsPanel tick={tick} onNotice={setNotice}/>}
    {tab === 'schedules' && <RunsPanel tick={tick} onNotice={setNotice}/>}
  </PortalShell>;
}

function OverviewPanel({data}: {data: Overview}) {
  const t = useTranslations();
  const ready = data.status === 'ready';
  const online = data.devices.bound ? Math.round(data.devices.seen_recently / data.devices.bound * 100) : 100;
  return <>
    <div className={`status-banner ${ready ? 'good' : 'bad'}`} role="status">{ready ? <CircleCheck size={20}/> : <CircleAlert size={20}/>}
      <strong>{t(ready ? 'opsReady' : 'opsNotReady')}</strong><span>v{data.version} · {data.storage} · {t('opsUptime', {value: duration(data.uptime_seconds)})}</span></div>
    <section className="check-grid">{Object.entries(data.checks).map(([name, check]) => <article key={name} className={`check ${check.ok ? 'good' : 'bad'}`}>
      {check.ok ? <CircleCheck size={17}/> : <CircleAlert size={17}/>}<div><strong>{t(`opsCheck_${name}`)}</strong><small>{checkDetail(name, check, t)}</small></div></article>)}</section>
    <section className="kpi-grid">
      <Kpi label={t('opsFramesOnline')} value={`${data.devices.seen_recently}/${data.devices.bound}`} sub={`${online}%`} tone={online < 80 ? 'warn' : 'good'}/>
      <Kpi label={t('opsConnected')} value={data.devices.connected} sub={t('opsUnbound', {count: data.devices.unbound})}/>
      <Kpi label={t('opsBacklog')} value={duration(data.commands.backlog_age_seconds)} tone={data.commands.backlog_age_seconds > 900 ? 'warn' : undefined}/>
      <Kpi label={t('opsAvgAck')} value={data.commands.avg_ack_seconds === null ? '—' : `${data.commands.avg_ack_seconds}s`} sub={t('opsAppliedHour', {count: data.commands.applied_last_hour})} tone={(data.commands.avg_ack_seconds || 0) > 30 ? 'warn' : undefined}/>
      <Kpi label={t('opsFailedHour')} value={data.commands.failed_last_hour} tone={data.commands.failed_last_hour > 10 ? 'bad' : undefined}/>
      <Kpi label={t('opsScheduleProblems')} value={(data.schedules_24h.missed || 0) + (data.schedules_24h.failed || 0)} sub={t('opsSchedulesFired', {count: (data.schedules_24h.fired || 0) + (data.schedules_24h.partial || 0)})} tone={(data.schedules_24h.missed || 0) + (data.schedules_24h.failed || 0) ? 'warn' : undefined}/>
    </section>
    <div className="ops-columns">
      <section className="ops-card"><h2>{t('opsFirmware')}</h2>{data.devices.firmware.length ? <ul className="bar-list">{data.devices.firmware.map(f => <li key={f.firmware}>
        <span>{f.firmware}</span><span className="bar"><span style={{width: `${Math.max(4, f.devices / Math.max(1, data.devices.bound) * 100)}%`}}/></span><strong>{f.devices}</strong></li>)}</ul> : <p className="muted">—</p>}</section>
      <section className="ops-card"><h2>{t('opsCommandStates')}</h2>{Object.keys(data.commands.by_status).length ? <ul className="bar-list">{Object.entries(data.commands.by_status).sort().map(([status, n]) => <li key={status}><span>{t(t.has(status) ? status : 'requestError')}</span><strong>{n}</strong></li>)}</ul> : <p className="muted">—</p>}</section>
      <section className="ops-card"><h2>{t('opsPlatform')}</h2><ul className="bar-list">
        <li><span>{t('adminWorkspaces')}</span><strong>{data.accounts.workspaces}</strong></li>
        <li><span>{t('adminUsers')}</span><strong>{data.accounts.users}</strong></li>
        {Object.entries(data.studio_jobs).map(([s, n]) => <li key={s}><span>{t('opsStudioJobs')} · {s}</span><strong>{n}</strong></li>)}
        <li><span>/metrics</span><strong>{t(data.metrics_enabled ? 'opsMetricsOn' : 'opsMetricsOff')}</strong></li></ul></section>
    </div>
  </>;
}

function checkDetail(name: string, check: Check, t: ReturnType<typeof useTranslations>): string {
  if (name === 'delivery_loop') return t('opsLoopAge', {seconds: String(check.seconds_since_tick ?? '—')});
  if (name === 'media_disk' && typeof check.free_bytes === 'number') return t('opsDiskFree', {gb: (check.free_bytes / 1024 ** 3).toFixed(1)});
  if (name === 'migrations') return Array.isArray(check.pending) && check.pending.length ? t('opsPending', {list: check.pending.join(', ')}) : t('opsUpToDate');
  return check.ok ? 'OK' : String(check.error || 'error');
}

function DevicesPanel({tick, onNotice}: {tick: number; onNotice: (k: string) => void}) {
  const t = useTranslations();
  const locale = useLocale();
  const [status, setStatus] = useState<'all' | 'online' | 'offline' | 'unbound'>('offline'), [query, setQuery] = useState(''), [rows, setRows] = useState<OpsDevice[]>([]);
  useEffect(() => {const timer = window.setTimeout(() => void api<OpsDevice[]>(`/api/ops/devices?status=${status}&q=${encodeURIComponent(query)}`).then(setRows).catch(e => onNotice(errorKey(e))), 200); return () => window.clearTimeout(timer);}, [status, query, tick, onNotice]);
  return <section>
    <div className="toolbar">
      <div className="segmented">{(['offline', 'online', 'unbound', 'all'] as const).map(s => <button key={s} className={status === s ? 'selected' : ''} onClick={() => setStatus(s)}>{t(`opsState_${s}`)}</button>)}</div>
      <label className="search-field"><Search size={17}/><input value={query} onChange={e => setQuery(e.target.value)} placeholder={t('opsSearchDevices')} aria-label={t('opsSearchDevices')}/></label>
    </div>
    {!rows.length ? <div className="empty"><p>{t('opsNoDevices')}</p></div> : <div className="data-table" role="table">
      <div className="data-row head" role="row"><span>{t('opsDevice')}</span><span>{t('workspace')}</span><span>{t('opsLastSeen')}</span><span>{t('opsFirmwareCol')}</span><span>{t('opsQueue')}</span></div>
      {rows.map(d => <div className="data-row" role="row" key={d.id}>
        <span><strong><span className={`dot ${d.state === 'online' ? '' : 'off'}`}/> {d.name}</strong><small>{d.id} · {d.model}{d.lan_ip ? ` · ${d.lan_ip}` : ''}</small></span>
        <span>{d.workspace_name || <em>{t('opsState_unbound')}</em>}</span>
        <span>{formatTime(locale, d.last_seen)}</span>
        <span>{d.firmware}<small className="truncate" title={d.capabilities.join(', ')}>{d.capabilities.join(' · ') || '—'}</small></span>
        <span>{d.pending}{d.failed ? <small className="text-bad">{t('opsFailedCount', {count: d.failed})}</small> : null}</span>
      </div>)}
    </div>}
  </section>;
}

function CommandsPanel({tick, onNotice}: {tick: number; onNotice: (k: string) => void}) {
  const t = useTranslations();
  const locale = useLocale();
  const [status, setStatus] = useState<'failed' | 'queued' | 'sent' | 'expired' | 'all'>('failed'), [rows, setRows] = useState<OpsCommand[]>([]);
  useEffect(() => {void api<OpsCommand[]>(`/api/ops/commands?status=${status}`).then(setRows).catch(e => onNotice(errorKey(e)));}, [status, tick, onNotice]);
  return <section>
    <div className="toolbar"><div className="segmented">{(['failed', 'queued', 'sent', 'expired', 'all'] as const).map(s => <button key={s} className={status === s ? 'selected' : ''} onClick={() => setStatus(s)}>{t(s === 'all' ? 'allContent' : s)}</button>)}</div></div>
    {!rows.length ? <div className="empty"><p>{t('opsNoCommands')}</p></div> : <div className="data-table" role="table">
      <div className="data-row head" role="row"><span>{t('adminWhen')}</span><span>{t('opsDevice')}</span><span>{t('adminStatus')}</span><span>{t('opsAttempts')}</span><span>{t('opsError')}</span></div>
      {rows.map(c => <div className="data-row" role="row" key={c.id}>
        <span>{formatTime(locale, c.created_at)}<small>{c.wall_deployment_id ? t('opsWallCommand') : c.id.slice(0, 8)}</small></span>
        <span>{c.device_id}<small>{c.workspace_name || '—'}</small></span>
        <span><span className={`status ${c.status}`}>{t(t.has(c.status) ? c.status : 'requestError')}</span></span>
        <span>{c.attempts}<small>{c.last_sent ? formatTime(locale, c.last_sent) : ''}</small></span>
        <span className="truncate" title={c.error || ''}>{c.error || '—'}</span>
      </div>)}
    </div>}
  </section>;
}

function RunsPanel({tick, onNotice}: {tick: number; onNotice: (k: string) => void}) {
  const t = useTranslations();
  const locale = useLocale();
  const [all, setAll] = useState(false), [rows, setRows] = useState<Run[]>([]);
  useEffect(() => {void api<Run[]>(`/api/ops/schedule-runs?problems_only=${!all}`).then(setRows).catch(e => onNotice(errorKey(e)));}, [all, tick, onNotice]);
  return <section>
    <div className="toolbar"><div className="segmented"><button className={!all ? 'selected' : ''} onClick={() => setAll(false)}>{t('opsProblemsOnly')}</button><button className={all ? 'selected' : ''} onClick={() => setAll(true)}>{t('allContent')}</button></div></div>
    {!rows.length ? <div className="empty"><p>{t('opsNoRuns')}</p></div> : <div className="data-table" role="table">
      <div className="data-row head" role="row"><span>{t('adminWhen')}</span><span>{t('opsSchedule')}</span><span>{t('adminStatus')}</span><span>{t('opsTrigger')}</span><span>{t('opsError')}</span></div>
      {rows.map(r => <div className="data-row" role="row" key={r.id}>
        <span>{formatTime(locale, r.fired_at)}<small>{r.scheduled_for ? t('opsScheduledFor', {time: formatTime(locale, r.scheduled_for)}) : ''}</small></span>
        <span>{r.schedule_name || '—'}<small>{r.workspace_name || ''}</small></span>
        <span><span className={`status ${r.status}`}>{t(`run_${r.status}`)}</span></span>
        <span>{t(`opsTrigger_${r.trigger}`)}</span>
        <span className="truncate">{r.results.filter(x => x.status === 'failed').map(x => `${x.device_id || '—'}: ${x.error || ''}`).join('; ') || '—'}</span>
      </div>)}
    </div>}
  </section>;
}
