'use client';
/** Website admin: every shared work (platform uploads, artist works, built-in samples) with filters, batch actions and batch upload. */
import {useCallback, useEffect, useMemo, useState} from 'react';
import {formatDay} from '../shell/gallery';
import {useLocale, useTranslations} from 'next-intl';
import {Tags, CheckSquare, Eye, EyeOff, FolderInput, Orbit, Pencil, Search, Sparkles, Square, Trash2, Upload} from 'lucide-react';
import {api, errorKey, uploadArtwork} from '@/lib/api';
import {CategoryName, CategoryOptions} from '@/lib/categories';
import {CategoriesDrawer} from './admin-categories';
import Modal from '../modal';
import {StatusBadge, WorkMedia} from '../shell/ui';

type Source = 'platform' | 'artist' | 'demo';
export type CatalogWork = {id: string; title_zh: string; title_en: string; category: string; image_url: string; color: string; creator: string; description: string;
  media_type: 'image' | 'video'; width: number; height: number; duration_seconds: number; created_at: number; catalog_status: string; review_note: string;
  version: number; source: Source; artist_name: string | null; frames_showing: number; playlists: number; published: boolean; featured: boolean;
  withdraw_at?: number | null; edition_size?: number; edition_price_cents?: number; ai_use?: string};
type Page = {total: number; items: CatalogWork[]; by_source: Partial<Record<Source, number>>};
type BatchResult = {updated: string[]; skipped: {id: string; reason: string}[]};
const PAGE = 60;
const STATES = ['all', 'published', 'hidden', 'featured', 'pending', 'draft', 'rejected', 'withdrawn'] as const;
const SOURCES = ['all', 'platform', 'artist', 'demo'] as const;

export type CatalogFilter = {source?: typeof SOURCES[number]; state?: typeof STATES[number]; q?: string};

export default function ArtManagement({onNotice, onChanged, initial = {}}: {onNotice: (key: string) => void; onChanged: () => Promise<void>; initial?: CatalogFilter}) {
  const t = useTranslations();
  const locale = useLocale();
  const [source, setSource] = useState<typeof SOURCES[number]>(initial.source || 'all');
  const [state, setState] = useState<typeof STATES[number]>(initial.state || 'all');
  const [category, setCategory] = useState('');
  const [query, setQuery] = useState(initial.q || '');
  const [offset, setOffset] = useState(0);
  const [page, setPage] = useState<Page | null>(null);
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState('');
  const [editCategories, setEditCategories] = useState(false);
  const [newCategory, setNewCategory] = useState('');
  const [result, setResult] = useState<BatchResult | null>(null);
  const [uploading, setUploading] = useState(false);
  const [editing, setEditing] = useState<CatalogWork | null>(null);

  const load = useCallback(async () => {
    const params = new URLSearchParams({source, state, q: query, limit: String(PAGE), offset: String(offset)});
    if (category) params.set('category', category);
    try {setPage(await api<Page>(`/api/admin/catalog?${params}`));} catch (e) {onNotice(errorKey(e));}
  }, [source, state, category, query, offset, onNotice]);
  useEffect(() => {const timer = window.setTimeout(() => void load(), 200); return () => window.clearTimeout(timer);}, [load]);
  useEffect(() => {setOffset(0);}, [source, state, category, query]);

  const items = useMemo(() => page?.items ?? [], [page]);
  const chosen = items.filter(i => selected.has(i.id));
  const allOnPage = items.length > 0 && items.every(i => selected.has(i.id));
  const artistChosen = [...selected].some(id => items.find(i => i.id === id)?.source === 'artist');
  const title = (w: Pick<CatalogWork, 'title_zh' | 'title_en'>) => locale === 'zh' ? w.title_zh : w.title_en;
  const toggle = (id: string) => setSelected(old => {const next = new Set(old); if (next.has(id)) next.delete(id); else next.add(id); return next;});
  const togglePage = () => setSelected(old => {const next = new Set(old); items.forEach(i => allOnPage ? next.delete(i.id) : next.add(i.id)); return next;});

  async function run(action: 'publish' | 'unpublish' | 'set_category' | 'feature' | 'unfeature' | 'delete') {
    if (action === 'delete' && !window.confirm(t('artDeleteConfirm', {count: selected.size}))) return;
    setBusy(true); setResult(null);
    try {
      const body: Record<string, unknown> = {ids: [...selected], action, note};
      if (action === 'set_category') body.category = newCategory;
      const outcome = await api<BatchResult>('/api/admin/catalog/batch', body);
      setResult(outcome);
      if (action === 'delete') setSelected(new Set(outcome.skipped.map(s => s.id))); // other actions keep the selection for a follow-up action
      if (action === 'unpublish') setNote('');
      onNotice(outcome.updated.length ? 'artBatchDone' : 'artBatchNothing');
      await load(); await onChanged();
    } catch (e) {onNotice(errorKey(e));} finally {setBusy(false);}
  }

  const counts = page?.by_source ?? {};
  return <section className="art-admin">
    <div className="toolbar art-toolbar">
      <label className="search-field"><Search size={16}/><input value={query} onChange={e => setQuery(e.target.value)} placeholder={t('artSearch')} aria-label={t('artSearch')}/></label>
      <select value={source} onChange={e => setSource(e.target.value as typeof source)} aria-label={t('artSource')}>
        {SOURCES.map(s => <option key={s} value={s}>{t(`artSource_${s}`)}{s !== 'all' && counts[s] !== undefined ? ` (${counts[s]})` : ''}</option>)}
      </select>
      <select value={state} onChange={e => setState(e.target.value as typeof state)} aria-label={t('artState')}>
        {STATES.map(s => <option key={s} value={s}>{t(`artState_${s}`)}</option>)}
      </select>
      <select value={category} onChange={e => setCategory(e.target.value)} aria-label={t('category')}>
        <option value="">{t('artAllCategories')}</option>
        <CategoryOptions/>
      </select>
      <button className="button" onClick={() => setEditCategories(true)}><Tags size={16}/>{t('acatManage')}</button>
      <button className="button primary" onClick={() => setUploading(true)}><Upload size={16}/>{t('artUploadBatch')}</button>
    </div>

    <div className="art-batchbar" aria-live="polite">
      <button className="button" onClick={togglePage} disabled={!items.length}>{allOnPage ? <CheckSquare size={16}/> : <Square size={16}/>}{t('artSelectPage')}</button>
      <span className="muted">{t('artSelected', {count: selected.size})}{selected.size > chosen.length && <strong className="art-offscreen"> · {t('artSelectedHidden', {count: selected.size - chosen.length})}</strong>}{selected.size > 0 && <> · <button className="link-button" onClick={() => {setSelected(new Set()); setResult(null);}}>{t('artClearSelection')}</button></>}</span>
      {selected.size > 0 && <div className="art-actions">
        <button className="button" disabled={busy} onClick={() => void run('publish')}><Eye size={16}/>{t('artPublish')}</button>
        <input className="art-note" value={note} maxLength={1000} onChange={e => setNote(e.target.value)} placeholder={t(artistChosen ? 'artNoteRequired' : 'artNoteOptional')} aria-label={t('adminUnpublishReason')}/>
        <button className="button" disabled={busy || (artistChosen && !note.trim())} title={artistChosen ? t('artNoteRequired') : undefined} onClick={() => void run('unpublish')}><EyeOff size={16}/>{t('artUnpublish')}</button>
        <select value={newCategory} onChange={e => setNewCategory(e.target.value)} aria-label={t('artMoveTo')}>
          <option value="">{t('artMoveTo')}</option>
          <CategoryOptions/>
        </select>
        <button className="button" disabled={busy || !newCategory} onClick={() => void run('set_category')}><FolderInput size={16}/>{t('artApplyCategory')}</button>
        <button className="button" disabled={busy} title={t('artFeatureHint')} onClick={() => void run('feature')}><Sparkles size={16}/>{t('artFeature')}</button>
        <button className="button" disabled={busy} onClick={() => void run('unfeature')}><Orbit size={16}/>{t('artUnfeature')}</button>
        <button className="button danger" disabled={busy} onClick={() => void run('delete')}><Trash2 size={16}/>{t('delete')}</button>
      </div>}
    </div>

    {result && result.skipped.length > 0 && <div className="status-banner warn">
      <strong>{t('artBatchSummary', {updated: result.updated.length, skipped: result.skipped.length})}</strong>
      <ul>{Object.entries(result.skipped.reduce<Record<string, number>>((acc, s) => ({...acc, [s.reason]: (acc[s.reason] || 0) + 1}), {}))
        .map(([reason, n]) => <li key={reason}>{t(t.has(`artSkip_${reason}`) ? `artSkip_${reason}` : 'requestError')} ({n})</li>)}</ul>
      <small className="muted">{t('artSkippedStaySelected')}</small>
    </div>}

    {!page ? <div className="empty"><p>{t('loading')}</p></div> : !items.length ? <div className="empty"><p>{t('artEmpty')}</p></div> :
      <div className="art-grid">{items.map(w => <article key={w.id} className={`art-tile ${selected.has(w.id) ? 'selected' : ''}`}>
        <label className="art-tile-media" style={{background: w.color + '18'}}>
          <input type="checkbox" checked={selected.has(w.id)} onChange={() => toggle(w.id)} aria-label={title(w)}/>
          <WorkMedia work={w}/>
        </label>
        <div className="art-tile-body">
          <div className="art-tile-title"><strong title={title(w)}>{title(w)}</strong><button className="icon-button" onClick={() => setEditing(w)} aria-label={t('edit')}><Pencil size={15}/></button></div>
          <p className="muted">{w.source === 'artist' ? w.artist_name || w.creator : w.creator} · <CategoryName k={w.category}/></p>
          <div className="art-tile-badges">
            <span className={`badge badge-source-${w.source}`}>{t(`artSource_${w.source}`)}</span>
            {w.published ? <StatusBadge status="approved"/> : <StatusBadge status={w.catalog_status || 'withdrawn'}/>}
            {w.featured && w.published && <span className="badge badge-featured"><Sparkles size={12}/>{t('artFeatured')}</span>}
            {w.published && w.withdraw_at ? <span className="tag tag-pending">{t('wdLeaving', {date: formatDay(locale, w.withdraw_at)})}</span> : null}
            {w.ai_use === 'assisted' || w.ai_use === 'generated' ? <span className="tag tag-ai">{t(`aiUse_${w.ai_use}`)}</span> : null}
            {w.edition_size ? <span className="tag">{t('aeEditionOf', {size: w.edition_size})}</span> : null}
          </div>
          <small className="muted">{t('artUsage', {frames: w.frames_showing, playlists: w.playlists})}</small>
          {w.review_note && !w.published && <small className="art-note-text">“{w.review_note}”</small>}
        </div>
      </article>)}</div>}

    {page && page.total > PAGE && <div className="pager">
      <button className="button" disabled={offset === 0} onClick={() => setOffset(Math.max(0, offset - PAGE))}>{t('artPrev')}</button>
      <span className="muted">{t('artRange', {from: offset + 1, to: Math.min(offset + PAGE, page.total), total: page.total})}</span>
      <button className="button" disabled={offset + PAGE >= page.total} onClick={() => setOffset(offset + PAGE)}>{t('artNext')}</button>
    </div>}

    {editCategories && <CategoriesDrawer onClose={() => setEditCategories(false)} onNotice={onNotice} onChanged={() => void load()}/>}
    {uploading && <BatchUpload onClose={() => setUploading(false)} onDone={async () => {await load(); await onChanged();}}/>}
    {editing && <EditWork work={editing} onClose={() => setEditing(null)} onSaved={async () => {setEditing(null); onNotice('saveSuccess'); await load();}} onError={onNotice}/>}
  </section>;
}

type Row = {key: string; file: File; title_zh: string; title_en: string; status: 'ready' | 'uploading' | 'done' | 'failed'; error?: string};
const ACCEPT = 'image/jpeg,image/png,image/webp,video/mp4';

function BatchUpload({onClose, onDone}: {onClose: () => void; onDone: () => Promise<void>}) {
  const t = useTranslations();
  const [rows, setRows] = useState<Row[]>([]);
  const [category, setCategory] = useState('photography');
  const [creator, setCreator] = useState('Miowl ArtFrame');
  const [description, setDescription] = useState('');
  const [publish, setPublish] = useState(true);
  const [rights, setRights] = useState(false);
  const [running, setRunning] = useState(false);

  function add(files: FileList | null) {
    if (!files) return;
    const fresh = [...files].filter(f => ACCEPT.split(',').includes(f.type)).map(f => {
      const base = f.name.replace(/\.[^.]+$/, '').replace(/[_-]+/g, ' ').trim().slice(0, 120) || 'Untitled';
      return {key: `${f.name}-${f.size}-${f.lastModified}`, file: f, title_zh: base, title_en: base, status: 'ready' as const};
    });
    setRows(old => [...old, ...fresh.filter(r => !old.some(o => o.key === r.key))].slice(0, 100));
  }
  const update = (key: string, patch: Partial<Row>) => setRows(old => old.map(r => r.key === key ? {...r, ...patch} : r));

  async function start() {
    setRunning(true);
    for (const row of rows) {
      if (row.status === 'done') continue;
      update(row.key, {status: 'uploading', error: undefined});
      try {
        await uploadArtwork(row.file, {title_zh: row.title_zh.trim(), title_en: row.title_en.trim(), category, creator: creator.trim(), description: description.trim(),
          rights_confirmed: String(rights), publish: String(publish), media_type: row.file.type === 'video/mp4' ? 'video' : 'image'}, '/api/admin/catalog/upload');
        update(row.key, {status: 'done'});
      } catch (e) {update(row.key, {status: 'failed', error: errorKey(e)});}
    }
    setRunning(false);
    await onDone();
  }
  const done = rows.filter(r => r.status === 'done').length, failed = rows.filter(r => r.status === 'failed').length;
  const ready = rows.length > 0 && rights && creator.trim() && rows.every(r => r.title_zh.trim() && r.title_en.trim());

  return <Modal title={t('artUploadBatch')} onClose={() => {if (!running) onClose();}} wide>
    <div className="batch-upload">
      <p className="muted">{t('artUploadHint')}</p>
      <label className="drop-zone" onDragOver={e => e.preventDefault()} onDrop={e => {e.preventDefault(); add(e.dataTransfer.files);}}>
        <Upload size={22}/><span>{t('artDropFiles')}</span>
        <input type="file" multiple accept={ACCEPT} onChange={e => {add(e.target.files); e.target.value = '';}} disabled={running}/>
      </label>
      <div className="batch-defaults">
        <label>{t('category')}<select value={category} onChange={e => setCategory(e.target.value)} disabled={running}><CategoryOptions/></select></label>
        <label>{t('artCreator')}<input value={creator} maxLength={120} onChange={e => setCreator(e.target.value)} disabled={running}/></label>
        <label className="wide">{t('description')}<input value={description} maxLength={2000} onChange={e => setDescription(e.target.value)} disabled={running}/></label>
      </div>
      {rows.length > 0 && <div className="data-table batch-rows">
        {rows.map(r => <div className="data-row" key={r.key}>
          <span className="batch-file" title={r.file.name}>{r.file.name}<small className="muted"> · {r.file.size < 1048576 ? `${Math.max(1, Math.round(r.file.size / 1024))} KB` : `${(r.file.size / 1048576).toFixed(1)} MB`}</small></span>
          <input value={r.title_zh} maxLength={120} onChange={e => update(r.key, {title_zh: e.target.value})} disabled={running || r.status === 'done'} aria-label={t('artTitleZh')} placeholder={t('artTitleZh')}/>
          <input value={r.title_en} maxLength={120} onChange={e => update(r.key, {title_en: e.target.value})} disabled={running || r.status === 'done'} aria-label={t('artTitleEn')} placeholder={t('artTitleEn')}/>
          <span className={`batch-status ${r.status}`}>{r.status === 'failed' ? t(t.has(r.error || '') ? r.error! : 'requestError') : t(`artRow_${r.status}`)}</span>
          {!running && r.status !== 'done' && <button className="icon-button" onClick={() => setRows(old => old.filter(o => o.key !== r.key))} aria-label={t('delete')}><Trash2 size={15}/></button>}
        </div>)}
      </div>}
      <label className="check-row"><input type="checkbox" checked={publish} onChange={e => setPublish(e.target.checked)} disabled={running}/>{t('artPublishNow')}</label>
      <label className="check-row"><input type="checkbox" checked={rights} onChange={e => setRights(e.target.checked)} disabled={running}/>{t('artRightsPlatform')}</label>
      <div className="modal-actions">
        <span className="muted">{rows.length ? t('artUploadProgress', {done, failed, total: rows.length}) : ''}</span>
        <button className="button" onClick={onClose} disabled={running}>{t(done ? 'done' : 'cancel')}</button>
        <button className="button primary" disabled={running || !ready || done + 0 === rows.length} onClick={() => void start()}><Upload size={16}/>{t(running ? 'sending' : failed ? 'artRetryFailed' : 'artUploadAll', {count: rows.length - done})}</button>
      </div>
    </div>
  </Modal>;
}

function EditWork({work, onClose, onSaved, onError}: {work: CatalogWork; onClose: () => void; onSaved: () => Promise<void>; onError: (k: string) => void}) {
  const t = useTranslations();
  const [form, setForm] = useState({title_zh: work.title_zh, title_en: work.title_en, category: work.category, creator: work.creator, description: work.description || ''});
  const [busy, setBusy] = useState(false);
  async function save(event: React.FormEvent) {
    event.preventDefault(); setBusy(true);
    const body: Record<string, unknown> = {version: work.version, title_zh: form.title_zh, title_en: form.title_en, category: form.category, description: form.description};
    if (work.source !== 'artist') body.creator = form.creator;
    try {await api(`/api/admin/catalog/${work.id}`, body, 'PATCH'); await onSaved();} catch (e) {onError(errorKey(e));} finally {setBusy(false);}
  }
  return <Modal title={t('edit')} onClose={onClose}>
    <form className="stack-form" onSubmit={save}>
      <label>{t('artTitleZh')}<input required maxLength={120} value={form.title_zh} onChange={e => setForm({...form, title_zh: e.target.value})}/></label>
      <label>{t('artTitleEn')}<input required maxLength={120} value={form.title_en} onChange={e => setForm({...form, title_en: e.target.value})}/></label>
      <label>{t('category')}<select value={form.category} onChange={e => setForm({...form, category: e.target.value})}><CategoryOptions keep={form.category}/></select></label>
      <label>{t('artCreator')}<input required maxLength={120} value={form.creator} disabled={work.source === 'artist'} title={work.source === 'artist' ? t('artCreatorLocked') : undefined} onChange={e => setForm({...form, creator: e.target.value})}/></label>
      <label>{t('description')}<textarea rows={3} maxLength={2000} value={form.description} onChange={e => setForm({...form, description: e.target.value})}/></label>
      <div className="modal-actions"><button type="button" className="button" onClick={onClose}>{t('cancel')}</button><button className="button primary" disabled={busy}>{t('save')}</button></div>
    </form>
  </Modal>;
}
