'use client';
/** The B2B inquiry pipeline and managed space subscriptions. */
import {useCallback, useEffect, useState} from 'react';
import {useLocale, useTranslations} from 'next-intl';
import {Copy, Download} from 'lucide-react';
import {api, downloadFile, errorKey, formatCurrency, formatTime} from '@/lib/api';
import Modal from '../modal';
import {formatDay} from '../shell/gallery';
import {Kpi} from '../shell/ui';
import {useSites} from '@/lib/site';

const STATUSES = ['new', 'contacted', 'qualified', 'won', 'lost'] as const;
type SpaceInquiry = {id: string; company: string; contact_name: string; email: string; phone: string; city: string;
  market: 'cn' | 'na'; venue_type: string; screens: number; message: string; status: typeof STATUSES[number]; notes: string;
  source: string; consent_at: number; created_at: number; updated_at: number; space_id?: string | null};
type SpacePrice = {currency: string; setup_fee_cents: number; monthly_fee_cents: number};
type SpacePricing = {cn: SpacePrice; na: SpacePrice};
type Spaces = {items: SpaceInquiry[]; counts: Record<string, number>; total: number; pricing: SpacePricing};
type SpaceOrder = {id: string; number: string; description_zh: string; description_en: string; amount_cents: number; currency: string;
  status: string; provider: string; provider_ref: string; created_at: number; paid_at: number | null; kind: string;
  period_start: number | null; period_end: number | null; space_id: string | null};
type Space = {id: string; inquiry_id: string; name: string; contact_name: string; email: string; phone: string; city: string;
  market: 'cn' | 'na'; workspace_id: string; workspace_name: string; status: string; currency: string; setup_fee_cents: number;
  monthly_fee_cents: number; screen_limit: number; commercial_terms: string; notes: string; period_start: number | null;
  period_end: number | null; started_at: number | null; paused_at: number | null; ended_at: number | null; status_note: string;
  created_at: number; updated_at: number; orders: SpaceOrder[]};
type SpaceList = {items: Space[]; counts: Record<string, number>; total: number};
type SpaceInvite = {space: string; email: string; link: string; expires_at: number};
type SpaceRecord = {id: string; space_id: string; kind: 'deployment' | 'monthly' | 'authorization' | 'exit' | 'other';
  period: string; content_summary: string; authorization_summary: string; notes: string; created_by: string | null;
  created_by_email: string; created_at: number};
const RECORD_KINDS = ['deployment', 'monthly', 'authorization', 'exit', 'other'] as const;

export function SpacesPanel({onNotice, onChanged}: {onNotice: (k: string) => void; onChanged: () => void}) {
  const t = useTranslations();
  const locale = useLocale();
  const [data, setData] = useState<Spaces | null>(null);
  const [spaces, setSpaces] = useState<SpaceList | null>(null);
  const [filter, setFilter] = useState('');
  const [selected, setSelected] = useState<SpaceInquiry | null>(null);
  const [busySpace, setBusySpace] = useState('');
  const [recordsFor, setRecordsFor] = useState<Space | null>(null);
  const [invite, setInvite] = useState<SpaceInvite | null>(null);
  const [pricingOpen, setPricingOpen] = useState(false);
  const sites = useSites();
  const load = useCallback(async () => {
    try {
      const [inquiries, active] = await Promise.all([api<Spaces>('/api/admin/space-inquiries'), api<SpaceList>('/api/admin/spaces')]);
      setData(inquiries); setSpaces(active);
    } catch (e) {onNotice(errorKey(e));}
  }, [onNotice]);
  useEffect(() => {void load();}, [load]);
  const shown = data ? (filter ? data.items.filter(row => row.status === filter) : data.items) : [];
  const tone = (status: string) => status === 'new' ? 'pending' : status === 'won' ? 'approved' : status === 'lost' ? 'bad' : 'muted';
  const spaceTone = (status: string) => status === 'active' ? 'approved' : status === 'onboarding' ? 'pending' : status === 'ended' ? 'bad' : 'muted';
  const orderTone = (status: string) => status === 'paid' ? 'approved' : status === 'pending' ? 'pending' : status === 'refunded' ? 'bad' : 'muted';
  async function nextInvoice(space: Space) {
    setBusySpace(space.id);
    try {await api(`/api/admin/spaces/${space.id}/invoices`, {}); onNotice('spaceInvoiceCreated'); await load();}
    catch (e) {onNotice(errorKey(e));} finally {setBusySpace('');}
  }
  async function inviteCustomer(space: Space) {
    setBusySpace(space.id);
    try {
      const created = await api<{path: string; email: string; expires_at: number}>(`/api/admin/spaces/${space.id}/invite`, {});
      const origin = sites.store || window.location.origin;
      setInvite({space: space.name, email: created.email, link: `${origin}/${locale}${created.path}`, expires_at: created.expires_at});
      onNotice('spaceInviteCreated');
    } catch (e) {onNotice(errorKey(e));} finally {setBusySpace('');}
  }
  async function applySpaceStatus(space: Space, action: 'pause' | 'resume' | 'end') {
    const confirm = action === 'pause' ? t('spacePauseConfirm') : action === 'resume' ? t('spaceResumeConfirm') : t('spaceEndConfirm');
    if (confirm && !window.confirm(confirm)) return;
    setBusySpace(space.id);
    try {
      await api(`/api/admin/spaces/${space.id}/${action}`, {note: ''});
      onNotice(action === 'pause' ? 'spacePausedNotice' : action === 'resume' ? 'spaceResumedNotice' : 'spaceEndedNotice');
      await load(); onChanged();
    } catch (e) {onNotice(errorKey(e));} finally {setBusySpace('');}
  }
  return <>
    <section>
      <div className="toolbar">
        <p className="muted toolbar-note">{t('adminIntro_spaces')}</p>
        <label className="toolbar-filter"><span className="visually-hidden">{t('spaceInquiryStatus')}</span>
          <select value={filter} onChange={e => setFilter(e.target.value)}><option value="">{t('allStatuses')}</option>{STATUSES.map(s => <option key={s} value={s}>{t(`spaceStatus_${s}`)}</option>)}</select></label>
        <button className="button toolbar-end" onClick={() => setPricingOpen(true)}>{t('spacePricingOpen')}</button>
        <button className="button primary" onClick={() => void downloadFile('/api/admin/space-inquiries.csv', 'miowl-space-inquiries.csv').catch(e => onNotice(errorKey(e)))}>
          <Download size={16}/>{t('usageExport')}</button>
      </div>
      {data && <section className="kpi-grid">
        <Kpi label={t('spacesNew')} value={data.counts.new || 0}/>
        <Kpi label={t('spacesQualified')} value={data.counts.qualified || 0}/>
        <Kpi label={t('spacesWon')} value={data.counts.won || 0}/>
      </section>}
      <div className="list-table" style={{'--cols': 'minmax(112px,.7fr) minmax(200px,1.5fr) minmax(150px,1.1fr) minmax(70px,.45fr) minmax(120px,.8fr) minmax(84px,.5fr)'} as React.CSSProperties}>
        <div className="list-row head"><span>{t('spaceInquiryWhen')}</span><span>{t('spaceInquiryCompany')}</span><span>{t('spaceInquiryMarket')} / {t('spaceInquiryCity')}</span><span>{t('spaceInquiryScreens')}</span><span>{t('spaceInquiryStatus')}</span><span/></div>
        {!data ? <p className="list-empty">{t('loading')}</p>
          : shown.length === 0 ? <p className="list-empty">{t('spaceInquiryEmpty')}</p>
          : shown.map(row => <div key={row.id} className="list-row">
            <span>{formatTime(locale, row.created_at)}<small>{row.id}</small></span>
            <span>{row.company}<small>{row.contact_name} · {row.email}</small></span>
            <span>{t(`spacesMarket_${row.market}`)}<small>{row.city || '—'}{row.venue_type ? ` · ${row.venue_type}` : ''}</small></span>
            <span className="num">{row.screens}</span>
            <span><span className={`tag tag-${tone(row.status)}`}>{t(`spaceStatus_${row.status}`)}</span></span>
            <span><button type="button" className="button small" onClick={() => setSelected(row)}>{t('spaceInquiryOpen')}</button></span>
          </div>)}
      </div>
    </section>
    <section className="team-section">
      <div className="section-heading"><div><h2>{t('spacesActiveTitle')}</h2><p>{t('spacesActiveBody')}</p></div></div>
      <p className="help-text">{t('spaceBillingHint')}</p>
      <div className="list-table" style={{'--cols': 'minmax(190px,1.3fr) minmax(150px,1fr) minmax(98px,.65fr) minmax(190px,1.2fr) minmax(120px,.8fr) minmax(190px,1.1fr)'} as React.CSSProperties}>
        <div className="list-row head"><span>{t('spaceInquiryCompany')}</span><span>{t('spaceWorkspace')}</span><span>{t('spaceInquiryStatus')}</span><span>{t('spaceSetup')} / {t('spaceMonthly')}</span><span>{t('spacePeriodEnd')}</span><span/></div>
        {!spaces ? <p className="list-empty">{t('loading')}</p>
          : spaces.items.length === 0 ? <p className="list-empty">{t('spacesActiveEmpty')}</p>
          : spaces.items.map(row => {
            const setup = row.orders.find(order => order.kind === 'setup');
            const months = row.orders.filter(order => order.kind === 'monthly');
            const pendingMonthly = months.some(order => order.status === 'pending');
            const monthly = months[months.length - 1];
            return <div key={row.id} className="list-row">
              <span>{row.name}<small>{row.contact_name} · {row.email}</small></span>
              <span>{row.workspace_name || row.workspace_id}<small>{row.id}</small></span>
              <span><span className={`tag tag-${spaceTone(row.status)}`}>{t(`spaceStatus_${row.status}`)}</span><small>{t('spaceInquiryScreensCount', {count: row.screen_limit})}{row.status_note ? ` · ${row.status_note}` : ''}</small></span>
              <span>
                <span>{t('spaceSetup')} {setup ? <span className={`tag tag-${orderTone(setup.status)}`}>{t(`billingStatus_${setup.status}`)}</span> : <em>{t('spaceNoOrders')}</em>}</span>
                <span>{t('spaceMonthly')} {monthly ? <span className={`tag tag-${orderTone(monthly.status)}`}>{t(`billingStatus_${monthly.status}`)}</span> : <em>{t('spaceNoOrders')}</em>}</span>
                {setup && <small>{setup.number}</small>}
              </span>
              <span>{row.period_end ? formatDay(locale, row.period_end) : '—'}</span>
              <span className="space-actions">
                <button type="button" className="button small" onClick={() => setRecordsFor(row)}>{t('spaceRecords')}</button>
                {row.status !== 'ended' && <button type="button" className="button small" disabled={busySpace === row.id} onClick={() => void inviteCustomer(row)}>{t('spaceInviteCustomer')}</button>}
                {row.status === 'active' && !pendingMonthly && <button type="button" className="button small" disabled={busySpace === row.id} onClick={() => void nextInvoice(row)}>{t('spaceNextInvoice')}</button>}
                {row.status === 'active' && pendingMonthly && <small>{t('spaceInvoicePending')}</small>}
                {row.status === 'active' && <button type="button" className="button small" disabled={busySpace === row.id} onClick={() => void applySpaceStatus(row, 'pause')}>{t('spacePause')}</button>}
                {row.status === 'paused' && <button type="button" className="button small" disabled={busySpace === row.id} onClick={() => void applySpaceStatus(row, 'resume')}>{t('spaceResume')}</button>}
                {row.status !== 'ended' && <button type="button" className="button small danger" disabled={busySpace === row.id} onClick={() => void applySpaceStatus(row, 'end')}>{t('spaceEnd')}</button>}
              </span>
            </div>;
          })}
      </div>
    </section>
    {selected && data && <InquiryDialog inquiry={selected} pricing={data.pricing.cn} onClose={() => setSelected(null)} onChanged={async () => {setSelected(null); await load(); onChanged();}} onNotice={onNotice}/>}
    {recordsFor && <SpaceRecordsDialog space={recordsFor} onClose={() => setRecordsFor(null)} onNotice={onNotice}/>}
    {pricingOpen && data && <SpacePricingDialog pricing={data.pricing} onClose={() => setPricingOpen(false)} onDone={load} onNotice={onNotice}/>}
    {invite && <Modal title={t('spaceInviteTitle')} onClose={() => setInvite(null)}>
      <div className="invite-link">
        <p>{t('spaceInviteBody', {email: invite.email})}</p>
        <code>{invite.link}</code>
        <button className="button small" onClick={() => {void navigator.clipboard?.writeText(invite.link); onNotice('teamLinkCopied');}}><Copy size={15}/>{t('teamCopy')}</button>
        <p className="help-text">{t('spaceInviteNote')}</p>
        <p className="help-text">{t('spaceInviteExpires', {date: formatTime(locale, invite.expires_at)})}</p>
      </div>
      <div className="modal-actions"><button type="button" className="button" onClick={() => setInvite(null)}>{t('close')}</button></div>
    </Modal>}
  </>;
}

function InquiryDialog({inquiry, pricing, onClose, onChanged, onNotice}: {inquiry: SpaceInquiry; pricing: SpacePrice; onClose: () => void; onChanged: () => Promise<void>; onNotice: (k: string) => void}) {
  const t = useTranslations();
  const locale = useLocale();
  const [status, setStatus] = useState(inquiry.status);
  const [notes, setNotes] = useState(inquiry.notes);
  const [commercialTerms, setCommercialTerms] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const canActivate = !inquiry.space_id && inquiry.market === 'cn' && (inquiry.status === 'qualified' || inquiry.status === 'won');
  const setup = formatCurrency(locale, pricing.setup_fee_cents, pricing.currency);
  const monthly = formatCurrency(locale, pricing.monthly_fee_cents, pricing.currency);
  async function save(event: React.FormEvent) {
    event.preventDefault(); setBusy(true); setError('');
    try {
      await api(`/api/admin/space-inquiries/${inquiry.id}`, {status, notes: notes.trim()}, 'PATCH');
      onNotice('spaceInquirySaved'); await onChanged();
    } catch (e) {setError(errorKey(e)); setBusy(false);}
  }
  async function activate() {
    if (!window.confirm(t('spaceActivateConfirm', {setup, monthly}))) return;
    setBusy(true); setError('');
    try {
      await api(`/api/admin/space-inquiries/${inquiry.id}/activate`, {screen_limit: inquiry.screens,
        commercial_terms: commercialTerms.trim(), notes: notes.trim()});
      onNotice('spaceActivated'); await onChanged();
    } catch (e) {setError(errorKey(e)); setBusy(false);}
  }
  return <Modal title={t('spaceInquiryModalTitle')} onClose={() => !busy && onClose()} wide>
    <form className="space-inquiry-form" onSubmit={save}>
      <dl className="space-details">
        <div><dt>{t('spaceInquiryCompany')}</dt><dd>{inquiry.company}</dd></div>
        <div><dt>{t('spaceInquiryContact')}</dt><dd>{inquiry.contact_name}</dd></div>
        <div><dt>{t('spaceInquiryEmail')}</dt><dd><a href={`mailto:${inquiry.email}`}>{inquiry.email}</a></dd></div>
        <div><dt>{t('spaceInquiryPhone')}</dt><dd>{inquiry.phone || '—'}</dd></div>
        <div><dt>{t('spaceInquiryMarket')}</dt><dd>{t(`spacesMarket_${inquiry.market}`)}</dd></div>
        <div><dt>{t('spaceInquiryCity')}</dt><dd>{inquiry.city || '—'}</dd></div>
        <div><dt>{t('spaceInquiryVenue')}</dt><dd>{inquiry.venue_type || '—'}</dd></div>
        <div><dt>{t('spaceInquiryScreens')}</dt><dd>{t('spaceInquiryScreensCount', {count: inquiry.screens})}</dd></div>
        <div><dt>{t('spaceInquiryWhen')}</dt><dd>{formatTime(locale, inquiry.created_at)}</dd></div>
      </dl>
      {inquiry.message && <><h3 className="g-sub">{t('spaceInquiryMessage')}</h3><p className="dialog-copy space-copy">{inquiry.message}</p></>}
      <div className="field-grid space-followup">
        <label className="field-label">{t('spaceInquiryStatus')}<select value={status} onChange={e => setStatus(e.target.value as SpaceInquiry['status'])}>{STATUSES.map(s => <option key={s} value={s}>{t(`spaceStatus_${s}`)}</option>)}</select></label>
        <label className="field-label">{t('spaceInquiryNotes')}<textarea rows={3} maxLength={2000} value={notes} onChange={e => setNotes(e.target.value)} placeholder={t('spaceInquiryNotesPlaceholder')}/></label>
      </div>
      {inquiry.space_id ? <p className="help-text">{t('spaceAlreadyActivated')}</p>
        : inquiry.market !== 'cn' ? <p className="help-text">{t('space_market_not_serviceable')}</p>
        : !canActivate ? <p className="help-text">{t('spaceActivateNeedStatus')}</p>
        : <div className="space-activation">
          <h3 className="g-sub">{t('spaceActivate')}</h3>
          <p className="help-text">{t('spaceActivateNote', {setup, monthly})}</p>
          <label className="field-label">{t('spaceActivationTerms')}<textarea rows={2} maxLength={2000} value={commercialTerms} onChange={e => setCommercialTerms(e.target.value)} placeholder={t('spaceActivationTermsPlaceholder')}/></label>
          <button type="button" className="button primary" disabled={busy} onClick={() => void activate()}>{t('spaceActivate')}</button>
        </div>}
      {error && <p className="form-error" role="alert">{t(t.has(error) ? error : 'requestError')}</p>}
      <div className="modal-actions"><button type="button" className="button" disabled={busy} onClick={onClose}>{t('cancel')}</button><button type="submit" className="button primary" disabled={busy}>{t(busy ? 'sending' : 'spaceInquirySave')}</button></div>
    </form>
  </Modal>;
}


function SpaceRecordsDialog({space, onClose, onNotice}: {space: Space; onClose: () => void; onNotice: (k: string) => void}) {
  const t = useTranslations();
  const locale = useLocale();
  const [records, setRecords] = useState<SpaceRecord[] | null>(null);
  const [kind, setKind] = useState<typeof RECORD_KINDS[number]>('monthly');
  const [period, setPeriod] = useState(''), [content, setContent] = useState(''), [auth, setAuth] = useState(''), [notes, setNotes] = useState('');
  const [busy, setBusy] = useState(false), [error, setError] = useState('');
  const load = useCallback(async () => {
    try {setRecords((await api<{items: SpaceRecord[]}>(`/api/admin/spaces/${space.id}/records`)).items);} catch (e) {onNotice(errorKey(e));}
  }, [space.id, onNotice]);
  useEffect(() => {void load();}, [load]);
  async function add(event: React.FormEvent) {
    event.preventDefault(); setBusy(true); setError('');
    try {
      await api(`/api/admin/spaces/${space.id}/records`, {kind, period: period.trim(), content_summary: content.trim(),
        authorization_summary: auth.trim(), notes: notes.trim()});
      setPeriod(''); setContent(''); setAuth(''); setNotes(''); onNotice('spaceRecordSaved'); await load();
    } catch (e) {setError(errorKey(e));} finally {setBusy(false);}
  }
  return <Modal title={`${t('spaceRecordsTitle')} · ${space.name}`} onClose={() => !busy && onClose()} wide>
    <form className="field-grid" onSubmit={add}>
      <label className="field-label">{t('spaceRecordKind')}<select value={kind} onChange={e => setKind(e.target.value as typeof RECORD_KINDS[number])}>{RECORD_KINDS.map(k => <option key={k} value={k}>{t(`spaceRecordKind_${k}`)}</option>)}</select></label>
      <label className="field-label">{t('spaceRecordPeriod')}<input maxLength={60} value={period} onChange={e => setPeriod(e.target.value)} placeholder={t('spaceRecordPeriodPlaceholder')}/></label>
      <label className="field-label">{t('spaceRecordContent')}<textarea rows={2} maxLength={2000} value={content} onChange={e => setContent(e.target.value)}/></label>
      <label className="field-label">{t('spaceRecordAuthorization')}<textarea rows={2} maxLength={2000} value={auth} onChange={e => setAuth(e.target.value)}/></label>
      <label className="field-label">{t('spaceRecordNotes')}<textarea rows={2} maxLength={2000} value={notes} onChange={e => setNotes(e.target.value)}/></label>
      {error && <p className="form-error" role="alert">{t(t.has(error) ? error : 'requestError')}</p>}
      <div className="modal-actions"><button type="button" className="button" disabled={busy} onClick={onClose}>{t('cancel')}</button><button type="submit" className="button primary" disabled={busy}>{t(busy ? 'sending' : 'spaceRecordSubmit')}</button></div>
    </form>
    <div className="space-record-list">
      {!records ? <p className="list-empty">{t('loading')}</p>
        : records.length === 0 ? <p className="list-empty">{t('spaceRecordEmpty')}</p>
        : records.map(row => <article key={row.id} className="space-record-item">
          <header><strong>{t(`spaceRecordKind_${row.kind}`)}</strong><span>{row.period || '—'} · {formatTime(locale, row.created_at)}</span></header>
          {row.content_summary && <p><b>{t('spaceRecordContent')}:</b> {row.content_summary}</p>}
          {row.authorization_summary && <p><b>{t('spaceRecordAuthorization')}:</b> {row.authorization_summary}</p>}
          {row.notes && <p><b>{t('spaceRecordNotes')}:</b> {row.notes}</p>}
          <small>{row.created_by_email}</small>
        </article>)}
    </div>
  </Modal>;
}


function SpacePricingDialog({pricing, onClose, onDone, onNotice}: {pricing: SpacePricing; onClose: () => void; onDone: () => Promise<void>; onNotice: (k: string) => void}) {
  const t = useTranslations();
  const [cnSetup, setCnSetup] = useState((pricing.cn.setup_fee_cents / 100).toFixed(2));
  const [cnMonthly, setCnMonthly] = useState((pricing.cn.monthly_fee_cents / 100).toFixed(2));
  const [naSetup, setNaSetup] = useState((pricing.na.setup_fee_cents / 100).toFixed(2));
  const [naMonthly, setNaMonthly] = useState((pricing.na.monthly_fee_cents / 100).toFixed(2));
  const [busy, setBusy] = useState(false), [error, setError] = useState('');
  async function submit(event: React.FormEvent) {
    event.preventDefault(); setBusy(true); setError('');
    try {
      await api('/api/admin/space-pricing', {cn_setup_fee_cents: Math.round(Number(cnSetup) * 100),
        cn_monthly_fee_cents: Math.round(Number(cnMonthly) * 100), na_setup_fee_cents: Math.round(Number(naSetup) * 100),
        na_monthly_fee_cents: Math.round(Number(naMonthly) * 100)}, 'PUT');
      onNotice('spacePricingSaved'); await onDone(); onClose();
    } catch (e) {setError(errorKey(e)); setBusy(false);}
  }
  return <Modal title={t('spacePricingTitle')} onClose={() => !busy && onClose()}>
    <form className="field-grid" onSubmit={submit}>
      <p className="dialog-copy">{t('spacePricingHint')}</p>
      <div className="form-grid">
        <label className="field-label">{t('spacePricingCnSetup')}<input required type="number" min={0} step={0.01} value={cnSetup} onChange={e => setCnSetup(e.target.value)}/></label>
        <label className="field-label">{t('spacePricingCnMonthly')}<input required type="number" min={0} step={0.01} value={cnMonthly} onChange={e => setCnMonthly(e.target.value)}/></label>
        <label className="field-label">{t('spacePricingNaSetup')}<input required type="number" min={0} step={0.01} value={naSetup} onChange={e => setNaSetup(e.target.value)}/></label>
        <label className="field-label">{t('spacePricingNaMonthly')}<input required type="number" min={0} step={0.01} value={naMonthly} onChange={e => setNaMonthly(e.target.value)}/></label>
      </div>
      {error && <p className="form-error" role="alert">{t(t.has(error) ? error : 'requestError')}</p>}
      <div className="modal-actions"><button type="button" className="button" disabled={busy} onClick={onClose}>{t('cancel')}</button><button className="button primary" disabled={busy}>{t(busy ? 'sending' : 'spacePricingSave')}</button></div>
    </form>
  </Modal>;
}
