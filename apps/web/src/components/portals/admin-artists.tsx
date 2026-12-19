'use client';
/** Registered artists: their works by status, reach, and suspend / restore. */
import {useCallback, useEffect, useState} from 'react';
import {useLocale, useTranslations} from 'next-intl';
import {Ban, Images, RotateCcw, Search} from 'lucide-react';
import {api, errorKey, formatTime} from '@/lib/api';
import Modal from '../modal';
import {Pager, StatusBadge, useDebounced} from '../shell/ui';

const PAGE = 50;
const WORK_STATES = ['approved', 'pending', 'draft', 'rejected', 'withdrawn'] as const;
type Artist = {user_id: string; display_name: string; website: string; status: 'active' | 'suspended'; status_note: string; created_at: number;
  email: string; disabled: boolean; frames_showing: number; plays_30d: number; works: Record<string, number>};

export function ArtistsPanel({onNotice, onChanged, onWorks}: {onNotice: (k: string) => void; onChanged: () => Promise<void>; onWorks: (displayName: string) => void}) {
  const t = useTranslations();
  const locale = useLocale();
  const [query, setQuery] = useState(''), [status, setStatus] = useState<'all' | 'active' | 'suspended'>('all'), [offset, setOffset] = useState(0);
  const [data, setData] = useState<{total: number; items: Artist[]} | null>(null);
  const [suspending, setSuspending] = useState<Artist | null>(null);
  const [busy, setBusy] = useState(false);
  const q = useDebounced(query);
  const load = useCallback(async () => {
    const params = new URLSearchParams({q, status, limit: String(PAGE), offset: String(offset)});
    try {setData(await api(`/api/admin/artists?${params}`));} catch (e) {onNotice(errorKey(e));}
  }, [q, status, offset, onNotice]);
  useEffect(() => {void load();}, [load]);
  useEffect(() => {setOffset(0);}, [q]);
  async function restore(artist: Artist) {
    if (!window.confirm(t('adminRestoreConfirm', {name: artist.display_name}))) return;
    setBusy(true);
    try {await api(`/api/admin/artists/${artist.user_id}/restore`, {}); onNotice('adminArtistRestored'); await load(); await onChanged();}
    catch (e) {onNotice(errorKey(e));} finally {setBusy(false);}
  }
  return <section>
    <div className="toolbar">
      <label className="search-field"><Search size={17}/><input value={query} onChange={e => setQuery(e.target.value)} placeholder={t('adminSearchArtists')} aria-label={t('adminSearchArtists')}/></label>
      <div className="segmented">{(['all', 'active', 'suspended'] as const).map(s => <button key={s} className={status === s ? 'selected' : ''} onClick={() => {setStatus(s); setOffset(0);}}>
        {t(s === 'all' ? 'allContent' : `adminArtistStatus_${s}`)}</button>)}</div>
    </div>
    <div className="list-table" role="table" style={{'--cols': 'minmax(0,1.6fr) minmax(0,2fr) minmax(0,1fr) minmax(0,.8fr) minmax(0,1.4fr)'} as React.CSSProperties}>
      <div className="list-row head" role="row"><span>{t('adminArtist')}</span><span>{t('adminWorks')}</span><span>{t('adminReach')}</span><span>{t('adminStatus')}</span><span/></div>
      {data?.items.map(a => <div className="list-row" role="row" key={a.user_id}>
        <span><strong>{a.display_name}</strong><small>{a.email} · {formatTime(locale, a.created_at)}</small></span>
        <span className="chip-row">{WORK_STATES.filter(s => a.works[s]).map(s => <span key={s} className={`tag tag-${s}`}>{t(`catalogStatus_${s}`)} {a.works[s]}</span>)}
          {!Object.keys(a.works).length && <small>—</small>}</span>
        <span><small>{t('adminReachFrames', {count: a.frames_showing})}</small><small>{t('adminReachPlays', {count: a.plays_30d})}</small></span>
        <span><StatusBadge status={a.status} prefix="adminArtistStatus_"/>{a.status_note && <small className="truncate" title={a.status_note}>{a.status_note}</small>}</span>
        <span className="row-actions">
          <button className="button small" onClick={() => onWorks(a.display_name)}><Images size={14}/>{t('adminViewWorks')}</button>
          {a.status === 'suspended'
            ? <button className="button small" disabled={busy} onClick={() => void restore(a)}><RotateCcw size={14}/>{t('adminRestore')}</button>
            : <button className="button small danger" disabled={busy} onClick={() => setSuspending(a)}><Ban size={14}/>{t('adminSuspend')}</button>}
        </span>
      </div>)}
      {data && !data.items.length && <div className="list-empty">{t('adminNoMatches')}</div>}
    </div>
    {data && <Pager total={data.total} offset={offset} size={PAGE} onOffset={setOffset}/>}
    {suspending && <SuspendDialog artist={suspending} onClose={() => setSuspending(null)} onDone={async () => {setSuspending(null); onNotice('adminArtistSuspended'); await load(); await onChanged();}} onNotice={onNotice}/>}
  </section>;
}

function SuspendDialog({artist, onClose, onDone, onNotice}: {artist: Artist; onClose: () => void; onDone: () => Promise<void>; onNotice: (k: string) => void}) {
  const t = useTranslations();
  const [note, setNote] = useState(''), [unpublish, setUnpublish] = useState(false), [busy, setBusy] = useState(false);
  async function submit(event: React.FormEvent) {
    event.preventDefault(); setBusy(true);
    try {await api(`/api/admin/artists/${artist.user_id}/suspend`, {note: note.trim(), unpublish}); await onDone();}
    catch (e) {onNotice(errorKey(e));} finally {setBusy(false);}
  }
  return <Modal title={t('adminSuspendTitle', {name: artist.display_name})} onClose={onClose}>
    <form className="form-stack" onSubmit={submit}>
      <p className="muted">{t('adminSuspendBody')}</p>
      <label className="field-label">{t('adminSuspendReason')}<textarea required rows={3} maxLength={1000} value={note} onChange={e => setNote(e.target.value)} placeholder={t('adminUnpublishPlaceholder')}/></label>
      <label className="check-row"><input type="checkbox" checked={unpublish} onChange={e => setUnpublish(e.target.checked)}/>{t('adminSuspendUnpublish', {count: artist.works.approved || 0})}</label>
      <div className="modal-actions"><button type="button" className="button" onClick={onClose}>{t('cancel')}</button>
        <button className="button danger" disabled={busy || !note.trim()}><Ban size={16}/>{t(busy ? 'sending' : 'adminSuspend')}</button></div>
    </form>
  </Modal>;
}
