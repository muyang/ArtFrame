'use client';
import {useCallback, useEffect, useRef, useState} from 'react';
import {useLocale, useTranslations} from 'next-intl';
import {Sparkles, Award, Ban, ChartNoAxesColumn, FileSignature, Hourglass, Images, Save, Pencil, Send, ShieldCheck, Trash2, Undo2, Upload, UserRound, Wallet} from 'lucide-react';
import {AiUse, api, ArtistWork, errorKey, formatTime, setDisplayMoney, uploadArtwork} from '@/lib/api';
import {CategoryName, CategoryOptions} from '@/lib/categories';
import Modal from '../modal';
import {useSession} from '../auth-gate';
import SiteShell from '../shell/site-shell';
import {Kpi, Notice, useNotice, WorkMedia} from '../shell/ui';
import {formatDay, Framed} from '../shell/gallery';
import {readTab, writeTab} from './portal-shell';
import {EarningsView, RightsView, UsageView} from './artist-insights';
import {AgreementView} from './artist-agreement';
import {LabView} from './artist-lab';

// In the order of an artist's work: make and upload, register rights and licences, see where it hangs, get paid; then the paperwork.
const TABS = ['works', 'upload', 'lab', 'rights', 'usage', 'earnings', 'agreement', 'profile'] as const;
const ICONS = {lab: Sparkles, works: Images, usage: ChartNoAxesColumn, earnings: Wallet, rights: ShieldCheck, upload: Upload, agreement: FileSignature, profile: UserRound};
type TabKey = typeof TABS[number];
type Status = ArtistWork['catalog_status'];
const FILTERS: ('all' | Status)[] = ['all', 'draft', 'pending', 'approved', 'rejected', 'withdrawn'];
type Stats = {works: Partial<Record<Status, number>>; frames_showing_now: number; plays_30d: number; display_seconds_30d: number; in_playlists: number; favorites: number};
const EDITABLE: Status[] = ['draft', 'rejected', 'withdrawn'];
const STATUS_TAG: Record<Status, string> = {draft: 'muted', pending: 'pending', approved: 'approved', rejected: 'bad', withdrawn: 'muted'};

export default function ArtistPortal() {
  const t = useTranslations();
  const {me, reload} = useSession();
  const suspended = me.artist?.status === 'suspended';
  // Earnings in the artist's own currency (approximate; statements are settled in CNY).
  setDisplayMoney(me.money);
  // Submitting a work for review needs the current agreement signed (uploading drafts does not).
  const agreement = me.artist?.agreement;
  const unsigned = Boolean(agreement && !agreement.up_to_date);
  const [tab, setTabState] = useState<TabKey>('works');
  const [works, setWorks] = useState<ArtistWork[]>([]);
  const [stats, setStats] = useState<Stats | null>(null);
  const [filter, setFilter] = useState<'all' | Status>('all');
  const [editing, setEditing] = useState<ArtistWork | null>(null);
  const [withdrawing, setWithdrawing] = useState<ArtistWork | null>(null);
  const [notice, setNotice] = useNotice();
  const [busy, setBusy] = useState(false);
  useEffect(() => {const sync = () => setTabState(readTab(TABS, 'works')); sync(); window.addEventListener('popstate', sync); return () => window.removeEventListener('popstate', sync);}, []);
  const setTab = (key: TabKey) => {setTabState(key); writeTab(key);};
  const load = useCallback(async () => {
    try {
      const [w, s] = await Promise.all([api<ArtistWork[]>('/api/artist/works'), api<Stats>('/api/artist/stats')]);
      setWorks(w); setStats(s);
    } catch (e) {setNotice(errorKey(e));}
  }, [setNotice]);
  useEffect(() => {void load();}, [load]);
  async function run(action: () => Promise<unknown>, done: string) {
    setBusy(true);
    try {await action(); setNotice(done); await load();} catch (e) {setNotice(errorKey(e));} finally {setBusy(false);}
  }
  const shown = works.filter(w => filter === 'all' || w.catalog_status === filter);
  const count = (s: Status) => stats?.works[s] || 0;
  // Uploading is an action on Works (its button), not a place of its own in the navigation.
  const items = TABS.filter(key => key !== 'upload').map(key => ({key, label: t(`artistTab_${key}`), icon: ICONS[key], count: key === 'agreement' && unsigned ? 1 : undefined}));
  return <SiteShell portal="artist" items={items} active={tab} section={tab === 'upload' ? 'works' : tab} onNav={setTab} title={t(`artistTab_${tab}`)} subtitle={t(`artistIntro_${tab}`)}
    actions={tab === 'works' && !suspended ? <button className="button primary" onClick={() => setTab('upload')}><Upload size={17}/>{t('artistUploadWork')}</button> : undefined}>
    <Notice notice={notice} onClose={() => setNotice('')}/>
    {suspended && <div className="callout callout-bad" role="alert"><Ban size={18}/><div><strong>{t('artistSuspendedTitle')}</strong>
      <p>{t('artistSuspendedBody')}{me.artist?.status_note ? ` ${t('artistReviewNote')} ${me.artist.status_note}` : ''}</p></div></div>}
    {unsigned && !suspended && tab !== 'agreement' && <button className="g-banner" onClick={() => setTab('agreement')}><FileSignature size={17}/>
      <span>{t(agreement?.signed_version ? 'agrBannerUpdate' : 'agrBanner')}</span><strong>{t('agrGo')}</strong></button>}
    {tab === 'works' && <>
      <section className="kpi-grid" aria-label={t('artistStats')}>
        <Kpi label={t('artistStatPublished')} value={count('approved')}/>
        <Kpi label={t('artistStatPending')} value={count('pending')}/>
        <Kpi label={t('artistStatShowing')} value={stats?.frames_showing_now ?? 0}/>
        <Kpi label={t('artistStatPlays')} value={stats?.plays_30d ?? 0} sub={t('artistStatHours', {hours: Math.round((stats?.display_seconds_30d ?? 0) / 360) / 10})} onClick={() => setTab('usage')}/>
        <Kpi label={t('artistStatPlaylists')} value={stats?.in_playlists ?? 0} sub={t('artistStatFavorites', {count: stats?.favorites ?? 0})}/>
      </section>
      <div className="segmented filter-row" role="tablist">{FILTERS.map(f => <button key={f} role="tab" aria-selected={filter === f} className={filter === f ? 'selected' : ''} onClick={() => setFilter(f)}>
        {t(f === 'all' ? 'allContent' : `catalogStatus_${f}`)}{f !== 'all' && count(f) ? ` · ${count(f)}` : ''}</button>)}</div>
      {!shown.length ? <div className="empty"><p>{t(works.length ? 'empty' : 'artistNoWorks')}</p>{!works.length && !suspended && <button className="button" onClick={() => setTab('upload')}><Upload size={16}/>{t('artistUploadWork')}</button>}</div>
        : <div className="lib-grid">{shown.map(work => <WorkCard key={work.id} work={work} busy={busy} canSubmit={!suspended} onEdit={() => setEditing(work)}
            onSubmit={() => {if (unsigned) setTab('agreement'); else void run(() => api(`/api/artist/works/${work.id}/submit`, {}), 'artistSubmitted');}}
            onWithdraw={() => setWithdrawing(work)}
            onKeep={() => void run(() => api(`/api/artist/works/${work.id}/withdraw/cancel`, {}), 'artistWithdrawCancelled')}
            onDelete={() => {if (window.confirm(t('artistDeleteConfirm'))) void run(() => api(`/api/artist/works/${work.id}`, {}, 'DELETE'), 'artistDeleted');}}/>)}</div>}
    </>}
    {tab === 'upload' && suspended && <div className="empty"><p>{t('artistSuspendedBody')}</p></div>}
    {tab === 'upload' && !suspended && <UploadWork canSubmit={!unsigned} onDone={async (submitted) => {setNotice(submitted ? 'artistSubmitted' : 'artistUploaded'); await load(); setTab('works');}} onError={setNotice}/>}
    {tab === 'agreement' && <AgreementView suspended={suspended} defaultName={me.user.name} onNotice={setNotice} onSigned={reload}/>}
    {tab === 'lab' && <LabView works={works} onNotice={setNotice} onAdopted={load}/>}
    {tab === 'usage' && <UsageView onNotice={setNotice}/>}
    {tab === 'earnings' && <EarningsView onNotice={setNotice}/>}
    {tab === 'rights' && <RightsView works={works} displayName={me.artist?.display_name || me.user.name} onNotice={setNotice} onChanged={load}/>}
    {tab === 'profile' && <Profile onSaved={() => setNotice('saveSuccess')} onError={setNotice}/>}
    {withdrawing && <WithdrawDialog work={withdrawing} onClose={() => setWithdrawing(null)} onError={setNotice}
      onDone={async leaving => {setWithdrawing(null); setNotice(leaving ? 'artistWithdrawScheduled' : 'artistWithdrawn'); await load();}}/>}
    {editing && <EditWork work={editing} onClose={() => setEditing(null)} onSaved={async () => {setEditing(null); setNotice('artworkSaved'); await load();}} onError={setNotice}/>}
  </SiteShell>;
}

function WorkCard({work, busy, canSubmit, onEdit, onSubmit, onWithdraw, onKeep, onDelete}: {
  work: ArtistWork; busy: boolean; canSubmit: boolean; onEdit: () => void; onSubmit: () => void; onWithdraw: () => void; onKeep: () => void; onDelete: () => void;
}) {
  const t = useTranslations();
  const locale = useLocale();
  const editable = EDITABLE.includes(work.catalog_status);
  return <article className="lib-card work-card">
    <div className="lib-picture"><Framed work={work} portrait={work.orientation === 'portrait'}/>
      {work.withdraw_at && work.catalog_status === 'approved' ? <span className="lib-flag warn"><Hourglass size={12}/>{t('wdLeaving', {date: formatDay(locale, work.withdraw_at)})}</span>
        : work.edition_size ? <span className="lib-flag seal"><Award size={12}/>{t('edSoldOf', {sold: work.editions_sold, size: work.edition_size})}</span> : null}</div>
    <div className="lib-caption">
      <p className="lib-kind"><span className={`tag tag-${STATUS_TAG[work.catalog_status]}`}>{t(`catalogStatus_${work.catalog_status}`)}</span><CategoryName k={work.category}/>
        {(work.ai_use === 'assisted' || work.ai_use === 'generated') && <span className="tag tag-ai" title={work.ai_note || undefined}><Sparkles size={11}/>{t(`aiUse_${work.ai_use}`)}</span>}</p>
      <div className="lib-title"><h3>{locale === 'zh' ? work.title_zh : work.title_en}</h3></div>
      <p className="lib-by">{work.catalog_status === 'pending' ? t('artistSubmittedAt', {time: formatTime(locale, work.submitted_at)}) : formatTime(locale, work.created_at)}</p>
    </div>
    <div>
      {work.review_note && ['rejected', 'withdrawn'].includes(work.catalog_status) && <p className="review-note"><strong>{t('artistReviewNote')}</strong> {work.review_note}</p>}
      <div className="card-actions">
        {editable && <button className="button small" disabled={busy} onClick={onEdit}><Pencil size={14}/>{t('edit')}</button>}
        {editable && canSubmit && <button className="button small primary" disabled={busy} onClick={onSubmit}><Send size={14}/>{t('artistSubmit')}</button>}
        {work.catalog_status === 'approved' && work.withdraw_at ? <button className="button small" disabled={busy} onClick={onKeep}><Undo2 size={14}/>{t('artistKeepPublished')}</button>
          : ['pending', 'approved'].includes(work.catalog_status) && <button className="button small" disabled={busy} onClick={onWithdraw}><Undo2 size={14}/>{t('artistWithdraw')}</button>}
        {editable && <button className="icon-button" disabled={busy} onClick={onDelete} aria-label={t('delete')} title={t('delete')}><Trash2 size={15}/></button>}
      </div>
    </div>
  </article>;
}

/** Withdrawing needs no approval. What happens next depends on whether members rely on the work: said before, confirmed after. */
function WithdrawDialog({work, onClose, onDone, onError}: {work: ArtistWork; onClose: () => void; onDone: (leaving: boolean) => Promise<void>; onError: (key: string) => void}) {
  const t = useTranslations();
  const locale = useLocale();
  const [busy, setBusy] = useState(false);
  async function confirm() {
    setBusy(true);
    try {const saved = await api<ArtistWork>(`/api/artist/works/${work.id}/withdraw`, {}); await onDone(Boolean(saved.withdraw_at));}
    catch (e) {onError(errorKey(e)); onClose();} finally {setBusy(false);}
  }
  return <Modal title={t('artistWithdrawTitle', {title: locale === 'zh' ? work.title_zh : work.title_en})} onClose={onClose}>
    <div className="withdraw-sheet">
      {work.catalog_status === 'pending' ? <p>{t('artistWithdrawPending')}</p> : <ul>
        <li>{t('artistWithdrawRule1')}</li><li>{t('artistWithdrawRule2')}</li><li>{t('artistWithdrawRule3')}</li>
        {work.editions_sold > 0 && <li>{t('artistWithdrawRule4', {sold: work.editions_sold})}</li>}</ul>}
      <div className="modal-actions"><button type="button" className="button" onClick={onClose}>{t('cancel')}</button>
        <button type="button" className="button primary" disabled={busy} onClick={() => void confirm()}><Undo2 size={16}/>{t(busy ? 'sending' : 'artistWithdraw')}</button></div>
    </div>
  </Modal>;
}

function MetadataFields({value, onChange}: {value: {title_zh: string; title_en: string; category: string; description: string}; onChange: (next: Partial<typeof value>) => void}) {
  const t = useTranslations();
  return <>
    <div className="form-grid">
      <label className="field-label">{t('titleZh')}<input required maxLength={120} value={value.title_zh} onChange={e => onChange({title_zh: e.target.value})}/></label>
      <label className="field-label">{t('titleEn')}<input required maxLength={120} value={value.title_en} onChange={e => onChange({title_en: e.target.value})}/></label>
    </div>
    <label className="field-label">{t('category')}<select value={value.category} onChange={e => onChange({category: e.target.value})}><CategoryOptions keep={value.category}/></select></label>
    <label className="field-label">{t('description')}<textarea maxLength={2000} rows={4} value={value.description} onChange={e => onChange({description: e.target.value})}/></label>
  </>;
}

/** How AI was used in making the work. Shown with the work to reviewers, members and collectors, and on certificates. */
function AiDeclaration({use, note, onChange}: {use: AiUse | ''; note: string; onChange: (use: AiUse | '', note: string) => void}) {
  const t = useTranslations();
  return <fieldset className="ai-declare">
    <legend>{t('aiDeclare')}</legend>
    <div className="ai-choices">{(['none', 'assisted', 'generated'] as const).map(key => <label key={key} className={use === key ? 'selected' : ''}>
      <input type="radio" name="ai-use" checked={use === key} onChange={() => onChange(key, note)}/>
      <span><strong>{t(`aiUse_${key}`)}</strong><small>{t(`aiUseHint_${key}`)}</small></span></label>)}</div>
    {(use === 'assisted' || use === 'generated') && <label className="field-label">{t('aiNote')}
      <input maxLength={300} value={note} onChange={e => onChange(use, e.target.value)} placeholder={t('aiNoteHint')}/></label>}
    <p className="help-text">{t('aiDeclareHelp')}</p>
  </fieldset>;
}

function UploadWork({canSubmit, onDone, onError}: {canSubmit: boolean; onDone: (submitted: boolean) => Promise<void>; onError: (key: string) => void}) {
  const t = useTranslations();
  const [file, setFile] = useState<File | null>(null);
  const [preview, setPreview] = useState('');
  const [meta, setMeta] = useState({title_zh: '', title_en: '', category: 'illustration', description: ''});
  const [rights, setRights] = useState(false), [submitNow, setSubmitNow] = useState(true), [busy, setBusy] = useState(false);
  // How AI was used is a choice the artist makes each time; there is no default answer.
  const [ai, setAi] = useState<AiUse | ''>(''), [aiNote, setAiNote] = useState('');
  const input = useRef<HTMLInputElement>(null);
  useEffect(() => {if (!file) {setPreview(''); return;} const url = URL.createObjectURL(file); setPreview(url); return () => URL.revokeObjectURL(url);}, [file]);
  function choose(next: File | undefined) {
    if (!next) return;
    if (!['image/jpeg', 'image/png', 'image/webp', 'video/mp4'].includes(next.type)) {onError('unsupported_image'); return;}
    setFile(next);
    const base = next.name.replace(/\.[^.]+$/, '').slice(0, 120);
    setMeta(old => ({...old, title_zh: old.title_zh || base, title_en: old.title_en || base}));
  }
  async function submit(event: React.FormEvent) {
    event.preventDefault();
    if (!file) return;
    setBusy(true);
    try {
      const work = await uploadArtwork(file, {...meta, rights_confirmed: String(rights), media_type: file.type === 'video/mp4' ? 'video' : 'image', ai_use: ai || 'none', ai_note: ai && ai !== 'none' ? aiNote.trim() : ''}, '/api/artist/works/upload') as unknown as ArtistWork;
      const submitted = submitNow && canSubmit;
      if (submitted) await api(`/api/artist/works/${work.id}/submit`, {});
      setFile(null); setMeta({title_zh: '', title_en: '', category: 'illustration', description: ''}); setRights(false); setAi(''); setAiNote('');
      await onDone(submitted);
    } catch (e) {onError(errorKey(e));} finally {setBusy(false);}
  }
  return <form className="panel-form upload-work" onSubmit={submit}>
    <button type="button" className={`drop-zone ${preview ? 'has-file' : ''}`} onClick={() => input.current?.click()}
      onDragOver={e => e.preventDefault()} onDrop={e => {e.preventDefault(); choose(e.dataTransfer.files[0]);}}>
      {preview ? (file?.type === 'video/mp4' ? <video src={preview} muted playsInline/> : <img src={preview} alt=""/>) : <><Upload size={28}/><strong>{t('artistDropFile')}</strong><small>{t('artistFileRules')}</small></>}
    </button>
    <input ref={input} type="file" accept="image/jpeg,image/png,image/webp,video/mp4" className="visually-hidden" onChange={e => choose(e.target.files?.[0])}/>
    <div className="form-stack">
      <MetadataFields value={meta} onChange={next => setMeta(old => ({...old, ...next}))}/>
      <AiDeclaration use={ai} note={aiNote} onChange={(use, note) => {setAi(use); setAiNote(note);}}/>
      <label className="check-row"><input type="checkbox" checked={rights} onChange={e => setRights(e.target.checked)}/>{t('artistRightsConfirm')}</label>
      {canSubmit ? <label className="check-row"><input type="checkbox" checked={submitNow} onChange={e => setSubmitNow(e.target.checked)}/>{t('artistSubmitNow')}</label>
        : <p className="help-text">{t('agrUploadHint')}</p>}
      <p className="help-text">{t('artistReviewExplain')}</p>
      <button className="button primary" disabled={busy || !file || !rights || !ai}><Upload size={16}/>{t(busy ? 'sending' : 'artistUploadWork')}</button>
    </div>
  </form>;
}

function EditWork({work, onClose, onSaved, onError}: {work: ArtistWork; onClose: () => void; onSaved: () => Promise<void>; onError: (key: string) => void}) {
  const t = useTranslations();
  const [meta, setMeta] = useState({title_zh: work.title_zh, title_en: work.title_en, category: work.category, description: work.description});
  const [ai, setAi] = useState<AiUse | ''>(work.ai_use), [aiNote, setAiNote] = useState(work.ai_note);
  const [busy, setBusy] = useState(false);
  const dialog = useRef<HTMLDialogElement>(null);
  useEffect(() => {dialog.current?.showModal();}, []);
  async function save(event: React.FormEvent) {
    event.preventDefault(); setBusy(true);
    try {await api(`/api/artist/works/${work.id}`, {version: work.version, ...meta, ...(ai ? {ai_use: ai, ai_note: ai === 'none' ? '' : aiNote.trim()} : {})}, 'PATCH'); await onSaved();}
    catch (e) {onError(errorKey(e));} finally {setBusy(false);}
  }
  return <dialog ref={dialog} className="portal-dialog" onClose={onClose}><form onSubmit={save}>
    <h2>{t('edit')}</h2>
    <div className="dialog-media"><WorkMedia work={work}/></div>
    <MetadataFields value={meta} onChange={next => setMeta(old => ({...old, ...next}))}/>
    <AiDeclaration use={ai} note={aiNote} onChange={(use, note) => {setAi(use); setAiNote(note);}}/>
    <div className="modal-actions"><button type="button" className="button" onClick={onClose}>{t('cancel')}</button><button className="button primary" disabled={busy}>{t(busy ? 'sending' : 'save')}</button></div>
  </form></dialog>;
}

function Profile({onSaved, onError}: {onSaved: () => void; onError: (key: string) => void}) {
  const t = useTranslations();
  const {reload} = useSession();
  const [profile, setProfile] = useState({display_name: '', bio: '', website: ''});
  const [busy, setBusy] = useState(false);
  useEffect(() => {void api<typeof profile>('/api/artist/profile').then(p => setProfile({display_name: p.display_name, bio: p.bio, website: p.website})).catch(e => onError(errorKey(e)));}, [onError]);
  async function save(event: React.FormEvent) {
    event.preventDefault(); setBusy(true);
    try {await api('/api/artist/profile', profile, 'PUT'); await reload(); onSaved();} catch (e) {onError(errorKey(e));} finally {setBusy(false);}
  }
  return <form className="panel-form narrow" onSubmit={save}>
    <label className="field-label">{t('artistDisplayName')}<input required maxLength={80} value={profile.display_name} onChange={e => setProfile({...profile, display_name: e.target.value})}/><span className="help-text">{t('artistDisplayNameHint')}</span></label>
    <label className="field-label">{t('artistBio')}<textarea rows={5} maxLength={2000} value={profile.bio} onChange={e => setProfile({...profile, bio: e.target.value})}/></label>
    <label className="field-label">{t('artistWebsite')}<input type="url" maxLength={200} value={profile.website} placeholder="https://" onChange={e => setProfile({...profile, website: e.target.value})}/></label>
    <button className="button primary" disabled={busy}><Save size={16}/>{t(busy ? 'sending' : 'save')}</button>
  </form>;
}
