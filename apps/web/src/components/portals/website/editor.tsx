'use client';
/**
 * Website editor (content console › Website admin › Website). Edits the buyer website without code:
 * pages made of blocks (built-in Home, Frames, Art, Help, and custom pages), plus site-wide theme, navigation, footer,
 * banner, texts and search settings. Changes save as drafts automatically, show in the live preview, and reach the website
 * when published. Every publish is kept in the history and can be restored.
 */
import {useCallback, useEffect, useMemo, useRef, useState} from 'react';
import {useLocale, useTranslations} from 'next-intl';
import {ExternalLink, FilePlus2, History, Images, Monitor, RotateCcw, Send, Smartphone, Trash2, Undo2} from 'lucide-react';
import {api, errorKey, formatTime} from '@/lib/api';
import {useSiteHref} from '@/lib/site';
import {L, PageDoc, SiteDoc, tx} from '@/lib/website';
import {DEFAULT_PAGES, DEFAULT_SITE, resolveSite} from '@/lib/website-defaults';
import {pagePath} from '../../store/store-page';
import {Drawer} from '../../shell/ui';
import Modal from '../../modal';
import {AssetLibrary, FormContext, LText, ProductOption} from './fields';
import PageForm from './page-form';
import SiteForm, {SITE_SECTIONS, SiteSection} from './site-forms';

type Doc = {key: string; kind: 'site' | 'page'; slug: string | null; builtin: boolean; draft: SiteDoc | PageDoc | null; has_draft: boolean;
  published: SiteDoc | PageDoc | null; live: boolean; revision: number; updated_at: number | null; updated_by_name: string | null;
  published_at: number | null; published_by_name: string | null};
type Working = {content: SiteDoc | PageDoc; isDefault: boolean};
type Revision = {id: string; published_at: number; defaults: boolean; published_by_name: string | null};
type Save = 'idle' | 'pending' | 'saving' | 'error';
export const PREVIEW_KEY = 'artframe.websitePreview';
const SLUG = /^[a-z0-9](?:[a-z0-9-]{0,38}[a-z0-9])?$/;

function defaultsFor(doc: Doc): SiteDoc | PageDoc {
  return doc.kind === 'site' ? DEFAULT_SITE : DEFAULT_PAGES[doc.slug || ''] || {title: {}, description: {}, blocks: []};
}
/** What the editor starts from: the draft, else what is live, else the built-in design. */
function working(doc: Doc): Working {
  const content = doc.has_draft ? doc.draft : doc.published;
  if (!content) return {content: structuredClone(defaultsFor(doc)), isDefault: true};
  return {content: doc.kind === 'site' ? resolveSite(content as SiteDoc) : structuredClone(content), isDefault: false};
}

export default function WebsiteEditor({onNotice}: {onNotice: (key: string) => void}) {
  const t = useTranslations();
  const locale = useLocale();
  const href = useSiteHref();
  const [docs, setDocs] = useState<Record<string, Doc> | null>(null);
  const [work, setWork] = useState<Record<string, Working>>({});
  const [status, setStatus] = useState<Record<string, Save>>({});
  const [conflict, setConflict] = useState<string | null>(null);
  const [selected, setSelected] = useState<{key: string; section?: SiteSection}>({key: 'page:home'});
  const [previewPage, setPreviewPage] = useState('page:home');
  const [device, setDevice] = useState<'desktop' | 'mobile'>('desktop');
  const [previewLocale, setPreviewLocale] = useState(locale);
  const [products, setProducts] = useState<ProductOption[]>([]);
  const [history, setHistory] = useState<Revision[] | null>(null);
  const [creating, setCreating] = useState(false);
  const [library, setLibrary] = useState(false);
  const docsRef = useRef(docs), workRef = useRef(work);
  docsRef.current = docs; workRef.current = work;
  const timers = useRef<Record<string, number>>({});
  const inflight = useRef<Record<string, Promise<void> | undefined>>({});
  const dirty = useRef<Record<string, boolean>>({});

  const load = useCallback(async (keep?: string) => {
    try {
      const data = await api<{documents: Doc[]}>('/api/admin/website');
      const map = Object.fromEntries(data.documents.map(d => [d.key, d]));
      setDocs(map);
      setWork(prev => {
        const next: Record<string, Working> = {};
        for (const d of data.documents) next[d.key] = keep && keep !== d.key && prev[d.key] ? prev[d.key] : working(d);
        return next;
      });
      setConflict(null);
      return map;
    } catch (e) {onNotice(errorKey(e)); return null;}
  }, [onNotice]);
  useEffect(() => {void load();}, [load]);
  useEffect(() => {api<ProductOption[]>('/api/admin/products').then(setProducts).catch(() => setProducts([]));}, []);

  // ---- saving drafts: debounced per document, one request at a time, revision-checked
  const save = useCallback(async (key: string): Promise<void> => {
    if (inflight.current[key]) {await inflight.current[key]; if (!dirty.current[key]) return;}
    const doc = docsRef.current?.[key], w = workRef.current[key];
    if (!doc || !w) return;
    dirty.current[key] = false;
    setStatus(s => ({...s, [key]: 'saving'}));
    const run = (async () => {
      try {
        const next = await api<Doc>(`/api/admin/website/documents/${encodeURIComponent(key)}`, {content: w.isDefault ? null : w.content, revision: doc.revision}, 'PUT');
        setDocs(d => (d ? {...d, [key]: next} : d));
        docsRef.current = docsRef.current ? {...docsRef.current, [key]: next} : docsRef.current;
        setStatus(s => ({...s, [key]: dirty.current[key] ? 'pending' : 'idle'}));
      } catch (e) {
        const error = errorKey(e);
        if (error === 'edit_conflict') setConflict(key); else onNotice(error);
        setStatus(s => ({...s, [key]: 'error'}));
      }
    })();
    inflight.current[key] = run;
    await run;
    inflight.current[key] = undefined;
    if (dirty.current[key]) await save(key);
  }, [onNotice]);

  const edit = useCallback((key: string, content: SiteDoc | PageDoc, isDefault = false) => {
    setWork(w => ({...w, [key]: {content, isDefault}}));
    workRef.current = {...workRef.current, [key]: {content, isDefault}};
    dirty.current[key] = true;
    setStatus(s => ({...s, [key]: 'pending'}));
    window.clearTimeout(timers.current[key]);
    timers.current[key] = window.setTimeout(() => void save(key), 700);
  }, [save]);

  const flush = useCallback(async (key: string) => {
    window.clearTimeout(timers.current[key]);
    if (dirty.current[key] || inflight.current[key]) await save(key);
  }, [save]);

  // Save anything pending when leaving the tab; warn when closing the browser tab mid-save.
  useEffect(() => {
    const warn = (e: BeforeUnloadEvent) => {if (Object.values(dirty.current).some(Boolean)) e.preventDefault();};
    window.addEventListener('beforeunload', warn);
    const pendingTimers = timers.current;
    return () => {window.removeEventListener('beforeunload', warn); for (const key of Object.keys(pendingTimers)) if (dirty.current[key]) void save(key);};
  }, [save]);

  // ---- preview: the editor hands the current drafts to the preview page through localStorage (same origin)
  const pageKey = selected.key.startsWith('page:') ? selected.key : previewPage;
  useEffect(() => {if (selected.key.startsWith('page:')) setPreviewPage(selected.key);}, [selected.key]);
  const siteContent = work.site?.content as SiteDoc | undefined;
  const pageContent = work[pageKey]?.content as PageDoc | undefined;
  useEffect(() => {
    if (!siteContent || !pageContent) return;
    const timer = window.setTimeout(() => {
      try {window.localStorage.setItem(PREVIEW_KEY, JSON.stringify({site: siteContent, page: pageContent, slug: pageKey.slice(5), at: Date.now()}));} catch {/* full */}
    }, 150);
    return () => window.clearTimeout(timer);
  }, [siteContent, pageContent, pageKey]);

  const ctx: FormContext = useMemo(() => ({notice: onNotice, products,
    customPages: Object.values(docs || {}).filter(d => d.kind === 'page' && !d.builtin).map(d => d.slug || '')}), [onNotice, products, docs]);

  if (!docs || !work.site) return <p className="muted">{t('loading')}</p>;
  const doc = docs[selected.key];
  const current = work[selected.key];
  if (!doc || !current) {setSelected({key: 'page:home'}); return null;}
  const pages = Object.values(docs).filter(d => d.kind === 'page');
  const name = (d: Doc) => (d.kind === 'site' ? t('weSiteSettings') : d.builtin ? t(`wePage_${d.slug}`) : tx((work[d.key]?.content as PageDoc)?.title, locale) || `/p/${d.slug}`);
  const changed = (key: string) => Boolean(docs[key]?.has_draft) || status[key] === 'pending' || status[key] === 'saving';
  const s = status[selected.key] || 'idle';
  const state = s === 'saving' || s === 'pending' ? 'saving' : s === 'error' ? 'error' : doc.has_draft ? 'draft' : !doc.live ? 'notLive' : 'live';
  const livePath = doc.kind === 'site' ? '/' : pagePath(doc.slug || 'home');

  async function publish() {
    const key = selected.key;
    try {
      await flush(key);
      const fresh = docsRef.current?.[key];
      if (!fresh) return;
      const next = await api<Doc>(`/api/admin/website/documents/${encodeURIComponent(key)}/publish`, {revision: fresh.revision});
      setDocs(d => (d ? {...d, [key]: next} : d));
      onNotice('wePublished');
    } catch (e) {const error = errorKey(e); if (error === 'edit_conflict') setConflict(key); else onNotice(error);}
  }
  async function discard() {
    if (!window.confirm(t('weDiscardConfirm', {name: name(doc)}))) return;
    const key = selected.key;
    window.clearTimeout(timers.current[key]); dirty.current[key] = false;
    await inflight.current[key];
    try {
      const next = await api<Doc>(`/api/admin/website/documents/${encodeURIComponent(key)}/draft`, {}, 'DELETE');
      setDocs(d => (d ? {...d, [key]: next} : d));
      setWork(w => ({...w, [key]: working(next)}));
      setStatus(st => ({...st, [key]: 'idle'}));
      onNotice('weDiscarded');
    } catch (e) {onNotice(errorKey(e));}
  }
  async function openHistory() {
    try {setHistory(await api<Revision[]>(`/api/admin/website/documents/${encodeURIComponent(selected.key)}/revisions`));} catch (e) {onNotice(errorKey(e));}
  }
  async function restore(revision: Revision) {
    const key = selected.key;
    try {
      await flush(key);
      const next = await api<Doc>(`/api/admin/website/documents/${encodeURIComponent(key)}/revisions/${revision.id}/restore`, {});
      setDocs(d => (d ? {...d, [key]: next} : d));
      setWork(w => ({...w, [key]: working(next)}));
      setHistory(null);
      onNotice('weRestored');
    } catch (e) {onNotice(errorKey(e));}
  }
  async function deletePage() {
    if (!window.confirm(t('weDeletePageConfirm', {slug: `/p/${doc.slug}`}))) return;
    try {
      window.clearTimeout(timers.current[doc.key]); dirty.current[doc.key] = false;
      await api(`/api/admin/website/documents/${encodeURIComponent(doc.key)}`, {}, 'DELETE');
      setSelected({key: 'page:home'}); setPreviewPage('page:home');
      await load();
      onNotice('wePageDeleted');
    } catch (e) {onNotice(errorKey(e));}
  }
  const resetToDefault = () => {if (window.confirm(t('weResetConfirm'))) edit(selected.key, structuredClone(defaultsFor(doc)), true);};

  const previewSrc = `/${previewLocale}/console/preview`;
  return <div className="we">
    <nav className="we-nav" aria-label={t('adminTab_website')}>
      <p className="nav-label">{t('wePages')}</p>
      {pages.map(d => <button key={d.key} type="button" className={`we-nav-item ${selected.key === d.key ? 'active' : ''}`} onClick={() => setSelected({key: d.key})}>
        <span>{name(d)}</span>{changed(d.key) ? <i className="we-dot" title={t('weStatus_draft')}/> : !d.live && <small className="muted">{t('weStatus_notLive')}</small>}
      </button>)}
      <button type="button" className="we-nav-item add" onClick={() => setCreating(true)}><FilePlus2 size={15}/>{t('weNewPage')}</button>
      <p className="nav-label">{t('weSiteSettings')}{changed('site') && <i className="we-dot"/>}</p>
      {SITE_SECTIONS.map(section => <button key={section} type="button" className={`we-nav-item ${selected.key === 'site' && selected.section === section ? 'active' : ''}`}
        onClick={() => setSelected({key: 'site', section})}><span>{t(`weSection_${section}`)}</span></button>)}
      <button type="button" className="we-nav-item add" onClick={() => setLibrary(true)}><Images size={15}/>{t('weImageLibrary')}</button>
    </nav>

    <div className="we-main">
      <header className="we-bar">
        <div className="we-bar-title">
          <h2>{doc.kind === 'site' ? t(`weSection_${selected.section || 'theme'}`) : name(doc)}</h2>
          <span className={`we-state state-${state}`}>{t(`weStatus_${state}`)}</span>
          {doc.kind === 'site' && <span className="muted">{t('weSiteScope')}</span>}
        </div>
        <div className="we-bar-actions">
          <button type="button" className="button primary" onClick={() => void publish()} disabled={!doc.has_draft && s === 'idle'}><Send size={15}/>{t('wePublish')}</button>
          <button type="button" className="button" onClick={() => void discard()} disabled={!doc.has_draft}><Undo2 size={15}/>{t('weDiscard')}</button>
          <button type="button" className="icon-button" onClick={() => void openHistory()} title={t('weHistory')} aria-label={t('weHistory')}><History size={17}/></button>
          {doc.live && <a className="icon-button" href={href('store', `/${locale}${livePath === '/' ? '' : livePath}`)} target="_blank" rel="noopener noreferrer"
            title={t('weViewLive')} aria-label={t('weViewLive')}><ExternalLink size={17}/></a>}
        </div>
      </header>
      {conflict === selected.key && <div className="we-conflict" role="alert"><span>{t('weConflict')}</span>
        <button type="button" className="button small" onClick={() => void load()}>{t('weReload')}</button></div>}
      {doc.published_at && <p className="we-meta muted">{t('weLastPublished', {time: formatTime(locale, doc.published_at), name: doc.published_by_name || '—'})}</p>}
      {doc.kind === 'page' && !doc.builtin && !doc.live && <p className="we-note">{t('weCustomNotLive')}</p>}
      {doc.kind === 'page' && doc.slug === 'membership' && <p className="we-note">{t('weMembershipMoved')}</p>}

      {doc.kind === 'site'
        ? <SiteForm section={selected.section || 'theme'} site={current.content as SiteDoc} onChange={next => edit('site', next)} ctx={ctx}/>
        : <PageForm key={doc.key} slug={doc.slug || ''} page={current.content as PageDoc} onChange={next => edit(doc.key, next)} ctx={ctx}/>}

      <footer className="we-foot">
        {doc.builtin && <button type="button" className="text-button with-icon" onClick={resetToDefault} disabled={current.isDefault}><RotateCcw size={14}/>{t('weResetDefault')}</button>}
        {doc.kind === 'page' && !doc.builtin && <>
          <span className="muted">{t('wePageAddress')}: /{locale}/p/{doc.slug}</span>
          <button type="button" className="text-button with-icon danger" onClick={() => void deletePage()}><Trash2 size={14}/>{t('weDeletePage')}</button></>}
      </footer>
    </div>

    <aside className="we-preview" aria-label={t('wePreview')}>
      <div className="we-preview-bar">
        <div className="segmented small">
          <button type="button" className={device === 'desktop' ? 'selected' : ''} onClick={() => setDevice('desktop')} aria-label={t('weDesktop')} title={t('weDesktop')}><Monitor size={15}/></button>
          <button type="button" className={device === 'mobile' ? 'selected' : ''} onClick={() => setDevice('mobile')} aria-label={t('weMobile')} title={t('weMobile')}><Smartphone size={15}/></button>
        </div>
        <div className="segmented small">{(['zh', 'en'] as const).map(l =>
          <button key={l} type="button" className={previewLocale === l ? 'selected' : ''} onClick={() => setPreviewLocale(l)}>{l === 'zh' ? '中' : 'EN'}</button>)}</div>
        <span className="muted we-preview-page">{name(docs[pageKey] || doc)}</span>
        <a className="icon-button small" href={previewSrc} target="_blank" rel="noopener noreferrer" title={t('weOpenPreview')} aria-label={t('weOpenPreview')}><ExternalLink size={15}/></a>
      </div>
      <PreviewFrame src={previewSrc} device={device}/>
    </aside>

    {history && <Drawer title={t('weHistory')} subtitle={doc.kind === 'site' ? t('weSiteSettings') : name(doc)} onClose={() => setHistory(null)}>
      {!history.length ? <p className="muted">{t('weHistoryEmpty')}</p> : <ol className="we-history">{history.map((r, i) => <li key={r.id}>
        <div><strong>{formatTime(locale, r.published_at)}</strong><span className="muted">{r.published_by_name || '—'}{r.defaults ? ` · ${t('weRevisionDefaults')}` : ''}</span></div>
        {i === 0 ? <span className="tag tag-info">{t('weCurrentLive')}</span> : <button type="button" className="button small" onClick={() => void restore(r)}>{t('weRestore')}</button>}
      </li>)}</ol>}
    </Drawer>}
    {creating && <NewPage onClose={() => setCreating(false)} onNotice={onNotice} taken={pages.map(p => p.slug || '')}
      onCreated={async slug => {setCreating(false); await load(); setSelected({key: `page:${slug}`}); onNotice('wePageCreated');}}/>}
    {library && <AssetLibrary onClose={() => setLibrary(false)} ctx={ctx}/>}
  </div>;
}

/** The website preview, scaled to fit: a 1280 px wide desktop or a 390 px phone. */
function PreviewFrame({src, device}: {src: string; device: 'desktop' | 'mobile'}) {
  const box = useRef<HTMLDivElement>(null);
  const [size, setSize] = useState({w: 600, h: 700});
  useEffect(() => {
    const el = box.current;
    if (!el) return;
    const observer = new ResizeObserver(() => setSize({w: el.clientWidth, h: el.clientHeight}));
    observer.observe(el);
    return () => observer.disconnect();
  }, []);
  const width = device === 'desktop' ? 1280 : 390;
  const scale = Math.min(1, size.w / width);
  return <div ref={box} className={`we-frame-box ${device}`}>
    <iframe key={src} src={src} title="preview" className="we-frame"
      style={{width, height: size.h / scale, transform: `scale(${scale})`, left: Math.max(0, (size.w - width * scale) / 2)}}/>
  </div>;
}

function NewPage({onClose, onCreated, onNotice, taken}: {onClose: () => void; onCreated: (slug: string) => void; onNotice: (key: string) => void; taken: string[]}) {
  const t = useTranslations();
  const [slug, setSlug] = useState('');
  const [title, setTitle] = useState<L>({zh: '', en: ''});
  const [busy, setBusy] = useState(false);
  const valid = SLUG.test(slug) && !taken.includes(slug);
  async function create(e: React.FormEvent) {
    e.preventDefault();
    if (!valid) return;
    setBusy(true);
    const page: PageDoc = {title, description: {}, blocks: [
      {id: 'intro', type: 'hero', tone: 'plain', layout: 'left', size: 'medium', eyebrow: {}, title, body: {}, buttons: [], image: ''},
      {id: 'text', type: 'text', tone: 'plain', align: 'left', width: 'narrow', heading: {}, body: {zh: '在这里写正文。', en: 'Write the text here.'}, buttons: []},
    ]};
    try {await api('/api/admin/website/pages', {slug, content: page}); onCreated(slug);} catch (err) {onNotice(errorKey(err));} finally {setBusy(false);}
  }
  return <Modal title={t('weNewPageTitle')} onClose={onClose}>
    <form className="we-form" onSubmit={create}>
      <LText label={t('wePageTitle')} value={title} onChange={setTitle}/>
      <label className="we-field"><span className="we-label">{t('weSlug')}</span>
        <span className="we-slug"><span className="muted">/p/</span><input required value={slug} maxLength={40} autoFocus placeholder="about-us"
          onChange={e => setSlug(e.target.value.toLowerCase().replace(/[^a-z0-9-]/g, '-'))} aria-invalid={Boolean(slug) && !valid}/></span>
        <span className={slug && !valid ? 'form-error' : 'help-text'}>{t(slug && taken.includes(slug) ? 'page_exists' : 'weSlugHint')}</span></label>
      <div className="modal-actions"><button type="button" className="button" onClick={onClose}>{t('cancel')}</button>
        <button className="button primary" disabled={busy || !valid || !(title.zh || title.en)}>{t('weCreate')}</button></div>
    </form>
  </Modal>;
}
