'use client';
/** Workspaces: size and health only (members, frame counts, usage totals). Their artworks, playlists and media stay private. */
import {useCallback, useEffect, useState} from 'react';
import {useLocale, useTranslations} from 'next-intl';
import {ChevronRight, Search} from 'lucide-react';
import {api, errorKey, formatTime} from '@/lib/api';
import {Drawer, Kpi, Pager, StatusBadge, useDebounced} from '../shell/ui';

const PAGE = 50;
type Workspace = {id: string; name: string; created_at: number; ui_mode: string; members: number; frames: number; artworks: number; owner_email: string | null};
type Detail = {id: string; name: string; created_at: number; ui_mode: string; last_activity_at: number | null;
  members: {id: string; email: string; name: string; disabled: boolean; role: string; joined_at: number}[];
  frames: {total: number; online: number; models: {model: string; count: number}[]};
  usage: {uploads: number; playlists: number; schedules: number; walls: number; pending_invitations: number; plays_30d: number}};

export function WorkspacesPanel({onNotice}: {onNotice: (k: string) => void}) {
  const t = useTranslations();
  const locale = useLocale();
  const [query, setQuery] = useState(''), [offset, setOffset] = useState(0);
  const [data, setData] = useState<{total: number; items: Workspace[]} | null>(null);
  const [openId, setOpenId] = useState<string | null>(null);
  const q = useDebounced(query);
  const load = useCallback(async () => {
    try {setData(await api(`/api/admin/workspaces?${new URLSearchParams({q, limit: String(PAGE), offset: String(offset)})}`));} catch (e) {onNotice(errorKey(e));}
  }, [q, offset, onNotice]);
  useEffect(() => {void load();}, [load]);
  useEffect(() => {setOffset(0);}, [q]);
  return <section>
    <div className="toolbar"><label className="search-field"><Search size={17}/><input value={query} onChange={e => setQuery(e.target.value)} placeholder={t('adminSearchWorkspaces')} aria-label={t('adminSearchWorkspaces')}/></label></div>
    <div className="list-table" role="table" style={{'--cols': 'minmax(0,2fr) minmax(0,1.6fr) minmax(0,.7fr) minmax(0,.7fr) minmax(0,1fr) 28px'} as React.CSSProperties}>
      <div className="list-row head" role="row"><span>{t('workspace')}</span><span>{t('adminOwner')}</span><span>{t('teamMembers')}</span><span>{t('adminFrames')}</span><span>{t('adminCreated')}</span><span/></div>
      {data?.items.map(w => <button className="list-row" role="row" key={w.id} onClick={() => setOpenId(w.id)}>
        <span><strong>{w.name}</strong><small>{t(`uiMode_${w.ui_mode}`)} · {w.artworks} {t('adminUploads')}</small></span>
        <span className="truncate">{w.owner_email || '—'}</span><span>{w.members}</span><span>{w.frames}</span><span>{formatTime(locale, w.created_at)}</span><ChevronRight size={16}/>
      </button>)}
      {data && !data.items.length && <div className="list-empty">{t('adminNoMatches')}</div>}
    </div>
    {data && <Pager total={data.total} offset={offset} size={PAGE} onOffset={setOffset}/>}
    {openId && <WorkspaceDrawer id={openId} onClose={() => setOpenId(null)} onNotice={onNotice}/>}
  </section>;
}

function WorkspaceDrawer({id, onClose, onNotice}: {id: string; onClose: () => void; onNotice: (k: string) => void}) {
  const t = useTranslations();
  const locale = useLocale();
  const [w, setW] = useState<Detail | null>(null);
  useEffect(() => {api<Detail>(`/api/admin/workspaces/${id}`).then(setW).catch(e => onNotice(errorKey(e)));}, [id, onNotice]);
  if (!w) return <Drawer title={t('loading')} onClose={onClose}><p className="muted">{t('loading')}</p></Drawer>;
  return <Drawer title={w.name} subtitle={`${t('adminCreated')} ${formatTime(locale, w.created_at)} · ${t('adminLastActivity')} ${formatTime(locale, w.last_activity_at)}`} onClose={onClose}>
    <p className="help-text">{t('adminWorkspacePrivacy')}</p>
    <div className="kpi-grid compact">
      <Kpi label={t('adminFrames')} value={w.frames.total} sub={t('adminFramesOnline', {count: w.frames.online})}/>
      <Kpi label={t('adminPlays30d')} value={w.usage.plays_30d}/>
      <Kpi label={t('adminUploads')} value={w.usage.uploads}/>
      <Kpi label={t('nav_playlists')} value={w.usage.playlists}/>
      <Kpi label={t('nav_schedules')} value={w.usage.schedules}/>
      <Kpi label={t('nav_walls')} value={w.usage.walls}/>
    </div>
    {w.frames.models.length > 0 && <><h3 className="drawer-section">{t('adminFrameModels')}</h3>
      <ul className="plain-list">{w.frames.models.map(m => <li key={m.model}><strong>{m.model}</strong><span>{m.count}</span></li>)}</ul></>}
    <h3 className="drawer-section">{t('teamMembers')} · {w.members.length}{w.usage.pending_invitations ? ` (+${t('adminPendingInvites', {count: w.usage.pending_invitations})})` : ''}</h3>
    <ul className="plain-list">{w.members.map(m => <li key={m.id}><strong>{m.name} <small>{m.email}</small></strong>
      <span>{t(`role_${m.role}`)}{m.disabled && <> · <StatusBadge status="disabled" prefix="adminAccount_"/></>}</span></li>)}</ul>
    <p className="help-text">{t('uiMode_' + w.ui_mode)}</p>
  </Drawer>;
}
