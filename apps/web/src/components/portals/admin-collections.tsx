'use client';
/**
 * Collections in the console: curated sets of published works that members' frames can follow.
 * The editor keeps the order of the works; frames that follow a collection pick up changes within a minute.
 */
import {useCallback, useEffect, useState} from 'react';
import {useLocale, useTranslations} from 'next-intl';
import {ArrowDown, ArrowUp, Plus, Save, Search, Trash2, X} from 'lucide-react';
import {api, errorKey, mediaUrl} from '@/lib/api';
import {Drawer, useDebounced} from '../shell/ui';
import {Framed} from '../shell/gallery';

type Work = {id: string; title_zh: string; title_en: string; image_url: string; color: string; media_type: 'image' | 'video'; creator: string; width: number; height: number; published?: boolean};
type Cadence = 'weekly' | 'monthly' | 'seasonal' | 'occasional';
type Collection = {id: string; title_zh: string; title_en: string; summary_zh: string; summary_en: string; cadence: Cadence; published: boolean; sort: number; version: number;
  works: Work[]; subscribers: number; frames: number};
type Data = {max_works: number; items: Collection[]};

export function CollectionsPanel({onNotice, onChanged}: {onNotice: (k: string) => void; onChanged: () => Promise<void>}) {
  const t = useTranslations();
  const locale = useLocale();
  const [data, setData] = useState<Data | null>(null);
  const [editing, setEditing] = useState<Collection | 'new' | null>(null);
  const load = useCallback(async () => {try {setData(await api<Data>('/api/admin/collections'));} catch (e) {onNotice(errorKey(e));}}, [onNotice]);
  useEffect(() => {void load();}, [load]);
  return <section>
    <div className="toolbar">
      <p className="muted toolbar-note">{t('acHint')}</p>
      <button className="button primary toolbar-end" onClick={() => setEditing('new')}><Plus size={16}/>{t('acNew')}</button>
    </div>
    {!data ? <div className="empty"><p>{t('loading')}</p></div> : !data.items.length ? <div className="empty"><p>{t('acNone')}</p></div>
      : <div className="col-grid">{data.items.map(c => <article key={c.id} className="col-card ac-card" role="button" tabIndex={0} onClick={() => setEditing(c)} onKeyDown={e => {if (e.key === 'Enter') setEditing(c);}}>
        <div className="col-covers">{c.works.slice(0, 3).map((w, i) => <div key={w.id} className={`col-cover-${i}`}><Framed work={w}/></div>)}</div>
        <div className="col-body">
          <p className="lib-kind"><span className={`tag ${c.published ? 'tag-approved' : 'tag-muted'}`}>{t(c.published ? 'acPublished' : 'acDraft')}</span>{t(`colCadence_${c.cadence}`)}</p>
          <h3>{locale === 'zh' ? c.title_zh : c.title_en}</h3>
          <p className="muted">{t('acStats', {works: c.works.length, homes: c.subscribers, frames: c.frames})}</p>
        </div>
      </article>)}</div>}
    {editing && data && <CollectionDrawer collection={editing === 'new' ? null : editing} max={data.max_works} onClose={() => setEditing(null)} onNotice={onNotice}
      onSaved={async () => {setEditing(null); await load(); await onChanged();}}/>}
  </section>;
}

function CollectionDrawer({collection: c, max, onClose, onSaved, onNotice}: {collection: Collection | null; max: number; onClose: () => void; onSaved: () => Promise<void>; onNotice: (k: string) => void}) {
  const t = useTranslations();
  const locale = useLocale();
  const [draft, setDraft] = useState({title_zh: c?.title_zh || '', title_en: c?.title_en || '', summary_zh: c?.summary_zh || '', summary_en: c?.summary_en || '',
    cadence: (c?.cadence || 'monthly') as Cadence, published: c?.published || false, sort: c?.sort || 0});
  const [works, setWorks] = useState<Work[]>(c?.works || []);
  const [query, setQuery] = useState(''), [found, setFound] = useState<Work[]>([]);
  const [busy, setBusy] = useState(false), [error, setError] = useState('');
  const q = useDebounced(query);
  useEffect(() => {
    api<{items: Work[]}>(`/api/admin/catalog?${new URLSearchParams({state: 'published', q, limit: '24'})}`).then(d => setFound(d.items)).catch(() => setFound([]));
  }, [q]);
  const set = <K extends keyof typeof draft>(key: K, value: typeof draft[K]) => setDraft(old => ({...old, [key]: value}));
  const move = (index: number, by: number) => setWorks(old => {
    const next = [...old], to = index + by;
    if (to < 0 || to >= next.length) return old;
    [next[index], next[to]] = [next[to], next[index]];
    return next;
  });
  const title = (w: Work) => locale === 'zh' ? w.title_zh : w.title_en;
  const chosen = new Set(works.map(w => w.id));
  async function submit(event: React.FormEvent) {
    event.preventDefault();
    setBusy(true); setError('');
    try {
      const body = {...draft, artwork_ids: works.map(w => w.id), ...(c ? {version: c.version} : {})};
      if (c) await api(`/api/admin/collections/${c.id}`, body, 'PUT'); else await api('/api/admin/collections', body);
      onNotice('acSaved'); await onSaved();
    } catch (e) {setError(errorKey(e));} finally {setBusy(false);}
  }
  async function remove() {
    if (!c || !window.confirm(t('acDeleteConfirm', {name: c.title_zh, frames: c.frames}))) return;
    setBusy(true);
    try {await api(`/api/admin/collections/${c.id}`, {}, 'DELETE'); onNotice('acDeleted'); await onSaved();}
    catch (e) {setError(errorKey(e));} finally {setBusy(false);}
  }
  return <Drawer title={c ? c.title_zh : t('acNew')} subtitle={c ? t('acStats', {works: c.works.length, homes: c.subscribers, frames: c.frames}) : t('acNewHint')} onClose={onClose}
    footer={<div className="order-actions">
      <button className="button primary" form="collection-form" disabled={busy}><Save size={16}/>{t('save')}</button>
      {c && <button className="button danger" disabled={busy} onClick={() => void remove()}><Trash2 size={16}/>{t('delete')}</button>}
    </div>}>
    <form id="collection-form" className="product-form" onSubmit={submit}>
      <div className="form-grid">
        <label className="field-label">{t('productsNameZh')}<input required maxLength={80} value={draft.title_zh} onChange={e => set('title_zh', e.target.value)}/></label>
        <label className="field-label">{t('productsNameEn')}<input required maxLength={80} value={draft.title_en} onChange={e => set('title_en', e.target.value)}/></label>
        <label className="field-label">{t('productsSummaryZh')}<textarea rows={2} maxLength={400} value={draft.summary_zh} onChange={e => set('summary_zh', e.target.value)}/></label>
        <label className="field-label">{t('productsSummaryEn')}<textarea rows={2} maxLength={400} value={draft.summary_en} onChange={e => set('summary_en', e.target.value)}/></label>
        <label className="field-label">{t('acCadence')}<select value={draft.cadence} onChange={e => set('cadence', e.target.value as Cadence)}>
          {(['weekly', 'monthly', 'seasonal', 'occasional'] as const).map(k => <option key={k} value={k}>{t(`colCadence_${k}`)}</option>)}</select></label>
        <label className="field-label">{t('productsSort')}<input type="number" min={0} max={999} value={draft.sort} onChange={e => set('sort', Math.max(0, Math.min(999, Number(e.target.value) || 0)))}/></label>
        <label className="switch"><input type="checkbox" checked={draft.published} onChange={e => set('published', e.target.checked)}/><span>{t('acPublish')}</span></label>
      </div>
      {error && <p className="form-error" role="alert">{t(t.has(error) ? error : 'requestError')}</p>}
    </form>
    <h3 className="drawer-subhead">{t('acWorks', {count: works.length, max})}</h3>
    {works.length === 0 ? <p className="muted">{t('acWorksNone')}</p> : <ol className="ac-works">{works.map((w, i) => <li key={w.id}>
      <img src={mediaUrl(w.image_url)} alt=""/>
      <span><strong>{title(w)}</strong><small>{w.creator}{w.published === false ? ` · ${t('acWorkHidden')}` : ''}</small></span>
      <button type="button" className="icon-button" disabled={i === 0} onClick={() => move(i, -1)} aria-label={t('acMoveUp')}><ArrowUp size={15}/></button>
      <button type="button" className="icon-button" disabled={i === works.length - 1} onClick={() => move(i, 1)} aria-label={t('acMoveDown')}><ArrowDown size={15}/></button>
      <button type="button" className="icon-button" onClick={() => setWorks(old => old.filter(x => x.id !== w.id))} aria-label={t('acRemove')}><X size={15}/></button>
    </li>)}</ol>}
    <h3 className="drawer-subhead">{t('acAdd')}</h3>
    <label className="search-field"><Search size={17}/><input value={query} onChange={e => setQuery(e.target.value)} placeholder={t('acAddSearch')} aria-label={t('acAddSearch')}/></label>
    <div className="ac-pick">{found.filter(w => !chosen.has(w.id)).map(w => <button type="button" key={w.id} disabled={works.length >= max} onClick={() => setWorks(old => [...old, w])} title={title(w)}>
      <img src={mediaUrl(w.image_url)} alt=""/><span>{title(w)}</span></button>)}</div>
  </Drawer>;
}
