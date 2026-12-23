'use client';
/** Site content the website team runs: announcements, the feedback inbox and site settings. */
import {useCallback, useEffect, useState} from 'react';
import {useLocale, useTranslations} from 'next-intl';
import {CircleCheck, Eye, EyeOff, Megaphone, Pencil, RotateCcw, Save, Search, Send, Trash2} from 'lucide-react';
import {api, errorKey, formatTime} from '@/lib/api';
import Modal from '../modal';
import {FEEDBACK_CATEGORIES} from '../shell/feedback';
import {Pager, StatusBadge, useDebounced} from '../shell/ui';

// ---------------------------------------------------------------- announcements

type Announcement = {id: string; title_zh: string; title_en: string; body_zh: string; body_en: string; level: 'info' | 'warning';
  audience: 'all' | 'owner' | 'artist'; starts_at: number | null; ends_at: number | null; published: boolean; version: number;
  state: 'live' | 'scheduled' | 'draft' | 'ended'; updated_at: number; created_by_email: string | null};
type Draft = Omit<Announcement, 'id' | 'version' | 'state' | 'updated_at' | 'created_by_email'>;
const EMPTY: Draft = {title_zh: '', title_en: '', body_zh: '', body_en: '', level: 'info', audience: 'all', starts_at: null, ends_at: null, published: true};

/** epoch seconds <-> <input type="datetime-local"> in the browser's time zone */
const toLocalInput = (value: number | null) => {
  if (!value) return '';
  const d = new Date(value * 1000);
  return new Date(d.getTime() - d.getTimezoneOffset() * 60000).toISOString().slice(0, 16);
};
const fromLocalInput = (value: string) => value ? new Date(value).getTime() / 1000 : null;

export function AnnouncementsPanel({onNotice, onChanged}: {onNotice: (k: string) => void; onChanged: () => Promise<void>}) {
  const t = useTranslations();
  const locale = useLocale();
  const [items, setItems] = useState<Announcement[] | null>(null);
  const [editing, setEditing] = useState<Announcement | 'new' | null>(null);
  const [busy, setBusy] = useState(false);
  const load = useCallback(async () => {try {setItems(await api<Announcement[]>('/api/admin/announcements'));} catch (e) {onNotice(errorKey(e));}}, [onNotice]);
  useEffect(() => {void load();}, [load]);
  async function run(action: () => Promise<unknown>, done: string) {
    setBusy(true);
    try {await action(); onNotice(done); await load(); await onChanged();} catch (e) {onNotice(errorKey(e));} finally {setBusy(false);}
  }
  const save = (a: Announcement, patch: Partial<Draft>) => api(`/api/admin/announcements/${a.id}`, {...pick(a), ...patch, version: a.version}, 'PUT');
  const period = (a: Announcement) => a.starts_at || a.ends_at ? `${formatTime(locale, a.starts_at)} → ${a.ends_at ? formatTime(locale, a.ends_at) : t('adminNoEnd')}` : t('adminAlways');
  return <section>
    <div className="toolbar"><p className="muted">{t('adminAnnouncementsHint')}</p>
      <button className="button primary toolbar-end" onClick={() => setEditing('new')}><Megaphone size={16}/>{t('adminNewAnnouncement')}</button></div>
    {!items ? <div className="empty"><p>{t('loading')}</p></div> : !items.length ? <div className="empty"><p>{t('adminNoAnnouncements')}</p></div>
      : <div className="card-list">{items.map(a => <article key={a.id} className={`announcement-card level-${a.level}`}>
        <div className="announcement-card-head">
          <StatusBadge status={a.state} prefix="adminAnnouncementState_"/>
          <span className="tag">{t(`adminAudience_${a.audience}`)}</span>
          {a.level === 'warning' && <span className="tag tag-bad">{t('adminLevel_warning')}</span>}
          <small>{period(a)}</small>
        </div>
        <h3>{locale === 'zh' ? a.title_zh : a.title_en}</h3>
        {(locale === 'zh' ? a.body_zh : a.body_en) && <p>{locale === 'zh' ? a.body_zh : a.body_en}</p>}
        <small className="muted">{t('adminUpdatedBy', {time: formatTime(locale, a.updated_at), email: a.created_by_email || '—'})}</small>
        <div className="card-actions">
          <button className="button small" disabled={busy} onClick={() => setEditing(a)}><Pencil size={14}/>{t('edit')}</button>
          <button className="button small" disabled={busy} onClick={() => void run(() => save(a, {published: !a.published}), 'adminAnnouncementSaved')}>
            {a.published ? <><EyeOff size={14}/>{t('adminUnpublishAnnouncement')}</> : <><Eye size={14}/>{t('adminPublishAnnouncement')}</>}</button>
          <button className="icon-button" disabled={busy} aria-label={t('delete')} title={t('delete')}
            onClick={() => {if (window.confirm(t('adminDeleteAnnouncementConfirm'))) void run(() => api(`/api/admin/announcements/${a.id}`, {}, 'DELETE'), 'adminAnnouncementDeleted');}}><Trash2 size={15}/></button>
        </div>
      </article>)}</div>}
    {editing && <AnnouncementEditor value={editing === 'new' ? null : editing} onClose={() => setEditing(null)}
      onSaved={async () => {setEditing(null); onNotice('adminAnnouncementSaved'); await load(); await onChanged();}}/>}
  </section>;
}

const pick = (a: Announcement): Draft => ({title_zh: a.title_zh, title_en: a.title_en, body_zh: a.body_zh, body_en: a.body_en, level: a.level,
  audience: a.audience, starts_at: a.starts_at, ends_at: a.ends_at, published: a.published});

function AnnouncementEditor({value, onClose, onSaved}: {value: Announcement | null; onClose: () => void; onSaved: () => Promise<void>}) {
  const t = useTranslations();
  const [draft, setDraft] = useState<Draft>(value ? pick(value) : EMPTY);
  const [busy, setBusy] = useState(false), [error, setError] = useState('');
  const update = (patch: Partial<Draft>) => setDraft(old => ({...old, ...patch}));
  async function submit(event: React.FormEvent) {
    event.preventDefault(); setBusy(true); setError('');
    try {
      await (value ? api(`/api/admin/announcements/${value.id}`, {...draft, version: value.version}, 'PUT') : api('/api/admin/announcements', draft));
      await onSaved();
    } catch (e) {setError(errorKey(e));} finally {setBusy(false);}
  }
  return <Modal title={t(value ? 'adminEditAnnouncement' : 'adminNewAnnouncement')} onClose={onClose} wide>
    <form className="form-stack" onSubmit={submit}>
      <div className="form-grid">
        <label className="field-label">{t('adminTitleZh')}<input required maxLength={120} value={draft.title_zh} onChange={e => update({title_zh: e.target.value})}/></label>
        <label className="field-label">{t('adminTitleEn')}<input required maxLength={120} value={draft.title_en} onChange={e => update({title_en: e.target.value})}/></label>
        <label className="field-label">{t('adminBodyZh')}<textarea rows={3} maxLength={2000} value={draft.body_zh} onChange={e => update({body_zh: e.target.value})}/></label>
        <label className="field-label">{t('adminBodyEn')}<textarea rows={3} maxLength={2000} value={draft.body_en} onChange={e => update({body_en: e.target.value})}/></label>
        <label className="field-label">{t('adminAudience')}<select value={draft.audience} onChange={e => update({audience: e.target.value as Draft['audience']})}>
          {(['all', 'owner', 'artist'] as const).map(a => <option key={a} value={a}>{t(`adminAudience_${a}`)}</option>)}</select></label>
        <label className="field-label">{t('adminLevel')}<select value={draft.level} onChange={e => update({level: e.target.value as Draft['level']})}>
          {(['info', 'warning'] as const).map(l => <option key={l} value={l}>{t(`adminLevel_${l}`)}</option>)}</select></label>
        <label className="field-label">{t('adminStartsAt')}<input type="datetime-local" value={toLocalInput(draft.starts_at)} onChange={e => update({starts_at: fromLocalInput(e.target.value)})}/></label>
        <label className="field-label">{t('adminEndsAt')}<input type="datetime-local" value={toLocalInput(draft.ends_at)} onChange={e => update({ends_at: fromLocalInput(e.target.value)})}/></label>
      </div>
      <p className="help-text">{t('adminScheduleHint')}</p>
      <label className="check-row"><input type="checkbox" checked={draft.published} onChange={e => update({published: e.target.checked})}/>{t('adminPublishNow')}</label>
      {error && <p className="form-error" role="alert">{t(t.has(error) ? error : 'requestError')}</p>}
      <div className="modal-actions"><button type="button" className="button" onClick={onClose}>{t('cancel')}</button>
        <button className="button primary" disabled={busy || !draft.title_zh.trim() || !draft.title_en.trim()}><Save size={16}/>{t(busy ? 'sending' : 'save')}</button></div>
    </form>
  </Modal>;
}

// ---------------------------------------------------------------- feedback inbox

type Feedback = {id: string; portal: string; category: string; message: string; page: string; status: 'open' | 'resolved'; reply: string;
  created_at: number; handled_at: number | null; email: string | null; name: string | null; workspace_name: string | null; handled_by_email: string | null};
const INBOX_PAGE = 30;

export function FeedbackInbox({onNotice, onChanged}: {onNotice: (k: string) => void; onChanged: () => Promise<void>}) {
  const t = useTranslations();
  const locale = useLocale();
  const [status, setStatus] = useState<'open' | 'resolved' | 'all'>('open'), [category, setCategory] = useState(''), [query, setQuery] = useState('');
  const [offset, setOffset] = useState(0);
  const [data, setData] = useState<{total: number; open: number; items: Feedback[]} | null>(null);
  const [replies, setReplies] = useState<Record<string, string>>({});
  const [busy, setBusy] = useState(false);
  const q = useDebounced(query);
  const load = useCallback(async () => {
    const params = new URLSearchParams({status, q, limit: String(INBOX_PAGE), offset: String(offset)});
    if (category) params.set('category', category);
    try {setData(await api(`/api/admin/feedback?${params}`));} catch (e) {onNotice(errorKey(e));}
  }, [status, category, q, offset, onNotice]);
  useEffect(() => {void load();}, [load]);
  useEffect(() => {setOffset(0);}, [status, category, q]);
  async function update(item: Feedback, body: {status?: string; reply?: string}) {
    setBusy(true);
    try {await api(`/api/admin/feedback/${item.id}`, body, 'PATCH'); onNotice('adminFeedbackSaved'); await load(); await onChanged();}
    catch (e) {onNotice(errorKey(e));} finally {setBusy(false);}
  }
  return <section>
    <div className="toolbar">
      <div className="segmented">{(['open', 'resolved', 'all'] as const).map(s => <button key={s} className={status === s ? 'selected' : ''} onClick={() => setStatus(s)}>
        {t(s === 'all' ? 'allContent' : `feedbackStatus_${s}`)}{s === 'open' && data?.open ? ` · ${data.open}` : ''}</button>)}</div>
      <select className="toolbar-select" value={category} onChange={e => setCategory(e.target.value)} aria-label={t('feedbackCategory')}>
        <option value="">{t('adminAllCategories')}</option>{FEEDBACK_CATEGORIES.map(c => <option key={c} value={c}>{t(`feedbackCategory_${c}`)}</option>)}</select>
      <label className="search-field"><Search size={17}/><input value={query} onChange={e => setQuery(e.target.value)} placeholder={t('adminSearchFeedback')} aria-label={t('adminSearchFeedback')}/></label>
    </div>
    {!data ? <div className="empty"><p>{t('loading')}</p></div> : !data.items.length ? <div className="empty"><p>{t(status === 'open' ? 'adminInboxEmpty' : 'adminNoMatches')}</p></div>
      : <div className="card-list">{data.items.map(item => {
        const reply = replies[item.id] ?? item.reply;
        return <article key={item.id} className="feedback-card">
          <div className="feedback-card-head">
            <StatusBadge status={item.status} prefix="feedbackStatus_"/><span className="tag">{t(`feedbackCategory_${item.category}`)}</span>
            <span className="tag">{t(`portal_${item.portal}`)}</span><small>{formatTime(locale, item.created_at)}</small>
          </div>
          <p className="feedback-from"><strong>{item.name || '—'}</strong> {item.email}{item.workspace_name ? ` · ${item.workspace_name}` : ''}{item.page && <small>{item.page}</small>}</p>
          <p className="feedback-message">{item.message}</p>
          <label className="field-label">{t('adminReply')}<textarea rows={2} maxLength={4000} value={reply} onChange={e => setReplies({...replies, [item.id]: e.target.value})} placeholder={t('adminReplyPlaceholder')}/></label>
          {item.handled_by_email && <small className="muted">{t('adminHandledBy', {email: item.handled_by_email, time: formatTime(locale, item.handled_at)})}</small>}
          <div className="card-actions">
            {item.status === 'open' ? <>
              <button className="button small primary" disabled={busy} onClick={() => void update(item, {reply: reply.trim(), status: 'resolved'})}><CircleCheck size={14}/>{t(reply.trim() ? 'adminReplyResolve' : 'adminResolve')}</button>
              <button className="button small" disabled={busy || !reply.trim() || reply.trim() === item.reply} onClick={() => void update(item, {reply: reply.trim()})}><Send size={14}/>{t('adminSaveReply')}</button>
            </> : <>
              <button className="button small" disabled={busy || reply.trim() === item.reply} onClick={() => void update(item, {reply: reply.trim()})}><Send size={14}/>{t('adminSaveReply')}</button>
              <button className="button small" disabled={busy} onClick={() => void update(item, {status: 'open'})}><RotateCcw size={14}/>{t('adminReopen')}</button>
            </>}
            {item.email && <a className="text-link" href={`mailto:${item.email}`}>{t('adminEmailUser')}</a>}
          </div>
        </article>;
      })}</div>}
    {data && <Pager total={data.total} offset={offset} size={INBOX_PAGE} onOffset={setOffset}/>}
  </section>;
}

// ---------------------------------------------------------------- settings

type Setting<T> = {value: T; default: T; overridden: boolean};
type SiteSettings = {open_signup: Setting<boolean>; artist_signup: Setting<boolean>; support_email: Setting<string>; royalty_cents_per_hour: Setting<number>; membership_included_days: Setting<number>; membership_grace_days: Setting<number>; withdrawal_notice_days: Setting<number>; edition_artist_share_percent: Setting<number>; fx_rates: Setting<Record<string, number>>; ai_generated_policy: Setting<'allowed' | 'no_editions' | 'refused'>;
  membership_payment_note_zh: Setting<string>; membership_payment_note_en: Setting<string>; environment: string;
  legal_name: Setting<string>; legal_name_en: Setting<string>; registered_address: Setting<string>; registered_address_en: Setting<string>;
  contact_email: Setting<string>; complaint_email: Setting<string>; tax_id: Setting<string>; invoice_note_zh: Setting<string>; invoice_note_en: Setting<string>};
const LEGAL_KEYS = ['legal_name', 'legal_name_en', 'registered_address', 'registered_address_en', 'contact_email', 'complaint_email', 'tax_id', 'invoice_note_zh', 'invoice_note_en'] as const;

const LIMITS = {membership_included_days: 3650, membership_grace_days: 90, withdrawal_notice_days: 365, edition_artist_share_percent: 100};
/** Reference rates as lines of "USD 0.14": how much of the currency one yuan is. */
const fxText = (rates: Record<string, number>) => Object.keys(rates).sort().map(code => `${code} ${rates[code]}`).join('\n');
function parseFx(text: string): Record<string, number> | null {
  const rates: Record<string, number> = {};
  for (const line of text.split('\n').map(l => l.trim()).filter(Boolean)) {
    const match = /^([A-Za-z]{3})[\s:=]+([0-9]*\.?[0-9]+)$/.exec(line);
    if (!match || !(Number(match[2]) > 0)) return null;
    rates[match[1].toUpperCase()] = Number(match[2]);
  }
  return rates;
}

export function SettingsPanel({onNotice}: {onNotice: (k: string) => void}) {
  const t = useTranslations();
  const [settings, setSettings] = useState<SiteSettings | null>(null);
  const [email, setEmail] = useState(''), [busy, setBusy] = useState(false);
  const [rate, setRate] = useState('');
  const [numbers, setNumbers] = useState({membership_included_days: '', membership_grace_days: '', withdrawal_notice_days: '', edition_artist_share_percent: ''});
  const [fx, setFx] = useState('');
  const [payZh, setPayZh] = useState(''), [payEn, setPayEn] = useState('');
  const [legal, setLegal] = useState<Record<typeof LEGAL_KEYS[number], string>>({legal_name: '', legal_name_en: '', registered_address: '', registered_address_en: '', contact_email: '', complaint_email: '', tax_id: '', invoice_note_zh: '', invoice_note_en: ''});
  const apply = useCallback((s: SiteSettings) => {setSettings(s); setEmail(s.support_email.value); setRate((s.royalty_cents_per_hour.value / 100).toFixed(2));
    setNumbers({membership_included_days: String(s.membership_included_days.value), membership_grace_days: String(s.membership_grace_days.value),
      withdrawal_notice_days: String(s.withdrawal_notice_days.value), edition_artist_share_percent: String(s.edition_artist_share_percent.value)});
    setFx(fxText(s.fx_rates.value));
    setPayZh(s.membership_payment_note_zh.value); setPayEn(s.membership_payment_note_en.value);
    setLegal({legal_name: s.legal_name.value, legal_name_en: s.legal_name_en.value, registered_address: s.registered_address.value, registered_address_en: s.registered_address_en.value,
      contact_email: s.contact_email.value, complaint_email: s.complaint_email.value, tax_id: s.tax_id.value, invoice_note_zh: s.invoice_note_zh.value, invoice_note_en: s.invoice_note_en.value});}, []);
  useEffect(() => {api<SiteSettings>('/api/admin/settings').then(apply).catch(e => onNotice(errorKey(e)));}, [apply, onNotice]);
  async function run(action: () => Promise<SiteSettings>) {
    setBusy(true);
    try {apply(await action()); onNotice('adminSettingsSaved');} catch (e) {onNotice(errorKey(e));} finally {setBusy(false);}
  }
  if (!settings) return <div className="empty"><p>{t('loading')}</p></div>;
  const rateCents = Math.round(Number(rate) * 100);
  const rateValid = rate.trim() !== '' && Number.isFinite(rateCents) && rateCents >= 0 && rateCents <= 100000;
  const toggle = (key: 'open_signup' | 'artist_signup') => {
    const s = settings[key];
    return <div className="setting-row" key={key}>
      <div><strong>{t(`adminSetting_${key}`)}</strong><p className="help-text">{t(`adminSettingHint_${key}`)}</p>
        <small className="muted">{t('adminSettingDefault', {value: t(s.default ? 'adminOn' : 'adminOff'), env: settings.environment})}{s.overridden ? ` · ${t('adminSettingOverridden')}` : ''}</small></div>
      <div className="setting-control">
        <label className="switch"><input type="checkbox" role="switch" checked={s.value} disabled={busy} onChange={e => {
          const value = e.target.checked;
          setSettings(old => old && {...old, [key]: {...old[key], value}});
          void run(() => api('/api/admin/settings', {[key]: value}, 'PUT'));
        }}/>
          <span>{t(s.value ? 'adminOn' : 'adminOff')}</span></label>
        {s.overridden && <button className="text-button" disabled={busy} onClick={() => void run(() => api(`/api/admin/settings/${key}`, {}, 'DELETE'))}><RotateCcw size={14}/>{t('adminSettingReset')}</button>}
      </div>
    </div>;
  };
  return <section className="panel settings-panel">
    {toggle('open_signup')}
    {toggle('artist_signup')}
    <form className="setting-row" onSubmit={e => {e.preventDefault(); void run(() => api('/api/admin/settings', {support_email: email.trim()}, 'PUT'));}}>
      <div><strong>{t('adminSetting_support_email')}</strong><p className="help-text">{t('adminSettingHint_support_email')}</p></div>
      <div className="setting-control"><input type="email" maxLength={254} value={email} onChange={e => setEmail(e.target.value)} placeholder="support@example.com" aria-label={t('adminSetting_support_email')}/>
        <button className="button" disabled={busy || email.trim() === settings.support_email.value}><Save size={15}/>{t('save')}</button></div>
    </form>
    <form className="setting-row" onSubmit={e => {e.preventDefault(); void run(() => api('/api/admin/settings', {royalty_cents_per_hour: rateCents}, 'PUT'));}}>
      <div><strong>{t('adminSetting_royalty')}</strong><p className="help-text">{t('adminSettingHint_royalty')}</p>
        <small className="muted">{t('adminSettingRateDefault', {value: (settings.royalty_cents_per_hour.default / 100).toFixed(2)})}{settings.royalty_cents_per_hour.overridden ? ` · ${t('adminSettingOverridden')}` : ''}</small></div>
      <div className="setting-control"><label className="rate-input"><span>¥</span><input type="number" min={0} max={1000} step={0.01} required value={rate}
        onChange={e => setRate(e.target.value)} aria-label={t('adminSetting_royalty')}/><span>{t('adminRatePerHour')}</span></label>
        <button className="button" disabled={busy || !rateValid || rateCents === settings.royalty_cents_per_hour.value}><Save size={15}/>{t('save')}</button>
        {settings.royalty_cents_per_hour.overridden && <button type="button" className="text-button" disabled={busy}
          onClick={() => void run(() => api('/api/admin/settings/royalty_cents_per_hour', {}, 'DELETE'))}><RotateCcw size={14}/>{t('adminSettingReset')}</button>}</div>
    </form>
    {(['membership_included_days', 'membership_grace_days', 'withdrawal_notice_days', 'edition_artist_share_percent'] as const).map(key => <form className="setting-row" key={key} onSubmit={e => {e.preventDefault();
      void run(() => api('/api/admin/settings', {[key]: Math.max(0, Math.trunc(Number(numbers[key]) || 0))}, 'PUT'));}}>
      <div><strong>{t(`adminSetting_${key}`)}</strong><p className="help-text">{t(`adminSettingHint_${key}`)}</p></div>
      <div className="setting-control"><label className="rate-input"><input type="number" min={0} max={LIMITS[key]} required value={numbers[key]}
        onChange={e => setNumbers(old => ({...old, [key]: e.target.value}))} aria-label={t(`adminSetting_${key}`)}/><span>{key === 'edition_artist_share_percent' ? '%' : t('adminDaysUnit')}</span></label>
        <button className="button" disabled={busy || Number(numbers[key]) === settings[key].value}><Save size={15}/>{t('save')}</button></div>
    </form>)}
    <div className="setting-row">
      <div><strong>{t('adminSetting_ai_generated_policy')}</strong><p className="help-text">{t('adminSettingHint_ai_generated_policy')}</p></div>
      <div className="setting-control"><select value={settings.ai_generated_policy.value} disabled={busy} aria-label={t('adminSetting_ai_generated_policy')}
        onChange={e => void run(() => api('/api/admin/settings', {ai_generated_policy: e.target.value}, 'PUT'))}>
        {(['allowed', 'no_editions', 'refused'] as const).map(p => <option key={p} value={p}>{t(`aiPolicy_${p}`)}</option>)}</select></div>
    </div>
    <form className="setting-row setting-stack" onSubmit={e => {e.preventDefault(); const rates = parseFx(fx); if (!rates) {onNotice('invalid_fx_rates'); return;} void run(() => api('/api/admin/settings', {fx_rates: rates}, 'PUT'));}}>
      <div><strong>{t('adminSetting_fx_rates')}</strong><p className="help-text">{t('adminSettingHint_fx_rates')}</p></div>
      <textarea rows={4} className="fx-input" value={fx} onChange={e => setFx(e.target.value)} placeholder={'USD 0.14\nEUR 0.13\nHKD 1.09'} aria-label={t('adminSetting_fx_rates')} spellCheck={false}/>
      <button className="button" disabled={busy || fx.trim() === fxText(settings.fx_rates.value)}><Save size={15}/>{t('save')}</button>
    </form>
    <form className="setting-row setting-stack" onSubmit={e => {e.preventDefault(); void run(() => api('/api/admin/settings', {membership_payment_note_zh: payZh, membership_payment_note_en: payEn}, 'PUT'));}}>
      <div><strong>{t('adminSetting_payment_note')}</strong><p className="help-text">{t('adminSettingHint_payment_note')}</p></div>
      <div className="form-grid">
        <label className="field-label">中文<textarea rows={3} maxLength={1000} value={payZh} onChange={e => setPayZh(e.target.value)}/></label>
        <label className="field-label">English<textarea rows={3} maxLength={1000} value={payEn} onChange={e => setPayEn(e.target.value)}/></label>
      </div>
      <button className="button" disabled={busy || (payZh === settings.membership_payment_note_zh.value && payEn === settings.membership_payment_note_en.value)}><Save size={15}/>{t('save')}</button>
    </form>
    <form className="setting-row setting-stack" onSubmit={e => {e.preventDefault(); void run(() => api('/api/admin/settings', legal, 'PUT'));}}>
      <div><strong>{t('adminSetting_legal_profile')}</strong><p className="help-text">{t('adminSettingHint_legal_profile')}</p></div>
      <div className="form-grid legal-form">
        {LEGAL_KEYS.map(key => <label className="field-label" key={key}>{t(`adminSetting_${key}`)}
          {key === 'registered_address' || key === 'registered_address_en' || key === 'invoice_note_zh' || key === 'invoice_note_en'
            ? <textarea rows={2} maxLength={key === 'registered_address' || key === 'registered_address_en' ? 500 : 1000} value={legal[key]} onChange={e => setLegal(old => ({...old, [key]: e.target.value}))}/>
            : <input maxLength={key === 'legal_name' || key === 'legal_name_en' ? 200 : key === 'tax_id' ? 100 : 254} type={key === 'contact_email' || key === 'complaint_email' ? 'email' : 'text'} value={legal[key]} onChange={e => setLegal(old => ({...old, [key]: e.target.value}))}/>}
        </label>)}
      </div>
      <button className="button" disabled={busy || LEGAL_KEYS.every(key => legal[key] === settings[key].value)}><Save size={15}/>{t('save')}</button>
    </form>
  </section>;
}
