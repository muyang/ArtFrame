'use client';
/**
 * Memberships in the console, as three views:
 *   renewals - requests from members; confirmed once the payment has arrived (with its reference) or declined with a reason
 *   members  - every home and its membership; add or remove days, with the full history
 *   plans    - what members can pick when they renew
 * Payment happens outside ArtFrame, so confirming a request is the step that extends the membership.
 */
import {useCallback, useEffect, useState} from 'react';
import {useLocale, useTranslations} from 'next-intl';
import {Ban, Check, ChevronRight, Plus, Save, Search, Trash2} from 'lucide-react';
import {api, errorKey, formatMoney, formatTime, MembershipState} from '@/lib/api';
import {Drawer, Kpi, Pager, useDebounced} from '../shell/ui';
import {formatDay} from '../shell/gallery';
import {PilotInvitesPanel, PilotSummary} from './admin-pilot';

type RenewalStatus = 'pending' | 'confirmed' | 'rejected' | 'cancelled';
type Renewal = {id: string; number: string; workspace_id: string; plan_name_zh: string; plan_name_en: string; days: number; price_cents: number; status: RenewalStatus;
  note: string; admin_note: string; payment_reference: string; created_at: number; decided_at: number | null; period_start: number | null; period_end: number | null;
  home?: string; member_until?: number | null; requester_email?: string | null; requester_name?: string | null};
type Renewals = {counts: Record<RenewalStatus, number>; confirmed_cents: number; items: Renewal[]};
type Member = {id: string; name: string; member_since: number | null; member_until: number | null; frames: number; owner_email: string | null; pending_renewals: number;
  state: MembershipState; days_left: number | null; grace_until: number | null};
type Members = {total: number; counts: Record<MembershipState, number>; items: Member[]};
type MemberEvent = {id: string; kind: 'activation' | 'renewal' | 'adjustment'; days: number; until_after: number | null; reference: string; note: string; actor_email: string | null; created_at: number};
type MemberDetail = Member & {events: MemberEvent[]; renewals: Renewal[]};
type Plan = {id: string; name_zh: string; name_en: string; summary_zh: string; summary_en: string; days: number; price_cents: number; active: boolean; sort: number};

const VIEWS = ['renewals', 'members', 'plans', 'pilot'] as const;
type View = typeof VIEWS[number];
const RENEWAL_TAG: Record<RenewalStatus, string> = {pending: 'tag-pending', confirmed: 'tag-approved', rejected: 'tag-bad', cancelled: 'tag-muted'};
export const STATE_TAG: Record<MembershipState, string> = {active: 'tag-approved', expiring: 'tag-pending', grace: 'tag-bad', expired: 'tag-muted', none: 'tag-muted'};
const STATES: MembershipState[] = ['active', 'expiring', 'grace', 'expired', 'none'];
const PAGE = 50;
type Shared = {onNotice: (k: string) => void; onChanged: () => Promise<void>};

export function MembersPanel({pending, ...shared}: Shared & {pending: number}) {
  const t = useTranslations();
  const [view, setView] = useState<View>('renewals');
  return <section>
    <div className="segmented am-views" role="tablist">{VIEWS.map(v => <button key={v} role="tab" aria-selected={view === v} className={view === v ? 'selected' : ''} onClick={() => setView(v)}>
      {t(`amView_${v}`)}{v === 'renewals' && pending > 0 ? <span className="seg-count">{pending}</span> : null}</button>)}</div>
    {view === 'renewals' && <RenewalQueue {...shared}/>}
    {view === 'members' && <MemberList {...shared}/>}
    {view === 'plans' && <PlanList onNotice={shared.onNotice}/>}
    {view === 'pilot' && <><PilotSummary onNotice={shared.onNotice}/><PilotInvitesPanel onNotice={shared.onNotice}/></>}
  </section>;
}

// ---------------------------------------------------------------- renewal requests

function RenewalQueue({onNotice, onChanged}: Shared) {
  const t = useTranslations();
  const locale = useLocale();
  const [status, setStatus] = useState<RenewalStatus | 'all'>('pending'), [query, setQuery] = useState('');
  const [data, setData] = useState<Renewals | null>(null);
  const [open, setOpen] = useState<Renewal | null>(null);
  const q = useDebounced(query);
  const load = useCallback(async () => {
    try {setData(await api<Renewals>(`/api/admin/member-renewals?${new URLSearchParams({status, q})}`));} catch (e) {onNotice(errorKey(e));}
  }, [status, q, onNotice]);
  useEffect(() => {void load();}, [load]);
  const plan = (r: Renewal) => locale === 'zh' ? r.plan_name_zh : r.plan_name_en;
  return <>
    {data && <section className="kpi-grid">
      <Kpi label={t('amRenewal_pending')} value={data.counts.pending} sub={t('amPendingSub')} tone={data.counts.pending ? 'warn' : undefined} onClick={() => setStatus('pending')}/>
      <Kpi label={t('amRenewal_confirmed')} value={data.counts.confirmed} onClick={() => setStatus('confirmed')}/>
      <Kpi label={t('amRevenue')} value={formatMoney(locale, data.confirmed_cents)} sub={t('amRevenueSub')}/>
    </section>}
    <div className="toolbar">
      <label className="search-field"><Search size={17}/><input value={query} onChange={e => setQuery(e.target.value)} placeholder={t('amRenewalSearch')} aria-label={t('amRenewalSearch')}/></label>
      <select value={status} onChange={e => setStatus(e.target.value as RenewalStatus | 'all')} aria-label={t('earnStatusCol')}>
        {(['pending', 'confirmed', 'rejected', 'cancelled', 'all'] as const).map(s => <option key={s} value={s}>{t(s === 'all' ? 'amAllRequests' : `amRenewal_${s}`)}</option>)}</select>
    </div>
    <div className="list-table" style={{'--cols': 'minmax(130px,1fr) minmax(190px,1.6fr) minmax(150px,1.2fr) minmax(90px,.7fr) minmax(100px,.8fr) 18px'} as React.CSSProperties}>
      <div className="list-row head"><span>{t('mbColNumber')}</span><span>{t('amHome')}</span><span>{t('mbColPlan')}</span><span>{t('mbColPrice')}</span><span>{t('earnStatusCol')}</span><span/></div>
      {!data ? <p className="list-empty">{t('loading')}</p> : data.items.length === 0 ? <p className="list-empty">{t(status === 'pending' ? 'amNoPending' : 'amNoRequests')}</p>
        : data.items.map(r => <button key={r.id} className="list-row" onClick={() => setOpen(r)}>
          <span><strong>{r.number}</strong><small>{formatTime(locale, r.created_at)}</small></span>
          <span><strong>{r.home}</strong><small>{r.requester_email}</small></span>
          <span>{plan(r)}<small>{t('amDays', {days: r.days})}</small></span>
          <span className="num"><strong>{formatMoney(locale, r.price_cents)}</strong></span>
          <span><span className={`tag ${RENEWAL_TAG[r.status]}`}>{t(`amRenewal_${r.status}`)}</span></span>
          <ChevronRight size={16}/>
        </button>)}
    </div>
    {open && <RenewalDrawer renewal={open} onClose={() => setOpen(null)} onNotice={onNotice} onDone={async saved => {setOpen(saved); await load(); await onChanged();}}/>}
  </>;
}

function RenewalDrawer({renewal: r, onClose, onDone, onNotice}: {renewal: Renewal; onClose: () => void; onDone: (r: Renewal) => Promise<void>; onNotice: (k: string) => void}) {
  const t = useTranslations();
  const locale = useLocale();
  const [reference, setReference] = useState(''), [note, setNote] = useState(''), [busy, setBusy] = useState(false);
  async function decide(action: 'confirm' | 'reject') {
    setBusy(true);
    try {
      const body = action === 'confirm' ? {payment_reference: reference.trim(), admin_note: note.trim()} : {admin_note: note.trim()};
      const saved = await api<Renewal>(`/api/admin/member-renewals/${r.id}/${action}`, body);
      onNotice(action === 'confirm' ? 'amConfirmed' : 'amRejected'); await onDone({...r, ...saved});
    } catch (e) {onNotice(errorKey(e));} finally {setBusy(false);}
  }
  const pending = r.status === 'pending';
  return <Drawer title={r.number} subtitle={`${t(`amRenewal_${r.status}`)} · ${formatTime(locale, r.created_at)}`} onClose={onClose}
    footer={pending ? <div className="order-actions">
      <button className="button primary" disabled={busy || !reference.trim()} title={reference.trim() ? undefined : t('reference_required')} onClick={() => void decide('confirm')}><Check size={16}/>{t('amConfirm')}</button>
      <button className="button danger" disabled={busy || !note.trim()} title={note.trim() ? undefined : t('amRejectNeedsNote')} onClick={() => void decide('reject')}><Ban size={16}/>{t('amReject')}</button>
    </div> : undefined}>
    <dl className="meta-list">
      <div><dt>{t('amHome')}</dt><dd>{r.home}<small>{r.requester_name} · {r.requester_email}</small></dd></div>
      <div><dt>{t('mbColPlan')}</dt><dd>{locale === 'zh' ? r.plan_name_zh : r.plan_name_en}<small>{t('amDays', {days: r.days})}</small></dd></div>
      <div><dt>{t('mbColPrice')}</dt><dd><strong>{formatMoney(locale, r.price_cents)}</strong></dd></div>
      {pending && <div><dt>{t('amUntilNow')}</dt><dd>{r.member_until ? formatDay(locale, r.member_until) : t('mbState_none')}</dd></div>}
      {r.note && <div><dt>{t('amMemberNote')}</dt><dd>{r.note}</dd></div>}
      {r.status === 'confirmed' && <>
        <div><dt>{t('amReference')}</dt><dd>{r.payment_reference}</dd></div>
        <div><dt>{t('amPeriod')}</dt><dd>{formatDay(locale, r.period_start)} – {formatDay(locale, r.period_end)}</dd></div>
      </>}
      {!pending && r.decided_at && <div><dt>{t('amDecided')}</dt><dd>{formatTime(locale, r.decided_at)}</dd></div>}
      {!pending && r.admin_note && <div><dt>{t('amAdminNote')}</dt><dd>{r.admin_note}</dd></div>}
    </dl>
    {pending && <>
      <p className="help-text">{t('amConfirmHelp', {days: r.days})}</p>
      <label className="field-label">{t('amReference')}<input maxLength={120} value={reference} onChange={e => setReference(e.target.value)} placeholder={t('amReferenceHint')}/></label>
      <label className="field-label">{t('amAdminNote')}<textarea rows={3} maxLength={500} value={note} onChange={e => setNote(e.target.value)} placeholder={t('amAdminNoteHint')}/></label>
    </>}
  </Drawer>;
}

// ---------------------------------------------------------------- members

function MemberList({onNotice, onChanged}: Shared) {
  const t = useTranslations();
  const locale = useLocale();
  const [state, setState] = useState<MembershipState | 'all'>('all'), [query, setQuery] = useState(''), [offset, setOffset] = useState(0);
  const [data, setData] = useState<Members | null>(null);
  const [open, setOpen] = useState<string | null>(null);
  const q = useDebounced(query);
  useEffect(() => {setOffset(0);}, [state, q]);
  const load = useCallback(async () => {
    try {setData(await api<Members>(`/api/admin/memberships?${new URLSearchParams({state, q, limit: String(PAGE), offset: String(offset)})}`));} catch (e) {onNotice(errorKey(e));}
  }, [state, q, offset, onNotice]);
  useEffect(() => {void load();}, [load]);
  return <>
    {data && <section className="kpi-grid">{STATES.map(s => <Kpi key={s} label={t(`amState_${s}`)} value={data.counts[s]} sub={t(`amStateSub_${s}`)}
      tone={(s === 'expiring' || s === 'grace') && data.counts[s] ? 'warn' : undefined} onClick={() => setState(s)}/>)}</section>}
    <div className="toolbar">
      <label className="search-field"><Search size={17}/><input value={query} onChange={e => setQuery(e.target.value)} placeholder={t('amMemberSearch')} aria-label={t('amMemberSearch')}/></label>
      <select value={state} onChange={e => setState(e.target.value as MembershipState | 'all')} aria-label={t('earnStatusCol')}>
        <option value="all">{t('amAllHomes')}</option>{STATES.map(s => <option key={s} value={s}>{t(`amState_${s}`)}</option>)}</select>
    </div>
    <div className="list-table" style={{'--cols': 'minmax(200px,1.8fr) minmax(110px,.9fr) minmax(120px,1fr) minmax(90px,.7fr) minmax(70px,.5fr) 18px'} as React.CSSProperties}>
      <div className="list-row head"><span>{t('amHome')}</span><span>{t('earnStatusCol')}</span><span>{t('amUntil')}</span><span>{t('amDaysLeft')}</span><span>{t('amFrames')}</span><span/></div>
      {!data ? <p className="list-empty">{t('loading')}</p> : data.items.length === 0 ? <p className="list-empty">{t('amNoMembers')}</p>
        : data.items.map(m => <button key={m.id} className="list-row" onClick={() => setOpen(m.id)}>
          <span><strong>{m.name}</strong><small>{m.owner_email}</small></span>
          <span><span className={`tag ${STATE_TAG[m.state]}`}>{t(`amState_${m.state}`)}</span>{m.pending_renewals > 0 && <small>{t('amHasRequest')}</small>}</span>
          <span>{m.member_until ? formatDay(locale, m.member_until) : '—'}</span>
          <span className="num">{m.days_left ?? '—'}</span>
          <span className="num">{m.frames}</span>
          <ChevronRight size={16}/>
        </button>)}
    </div>
    {data && <Pager total={data.total} offset={offset} size={PAGE} onOffset={setOffset}/>}
    {open && <MemberDrawer id={open} onClose={() => setOpen(null)} onNotice={onNotice} onSaved={async () => {await load(); await onChanged();}}/>}
  </>;
}

function MemberDrawer({id, onClose, onSaved, onNotice}: {id: string; onClose: () => void; onSaved: () => Promise<void>; onNotice: (k: string) => void}) {
  const t = useTranslations();
  const locale = useLocale();
  const [detail, setDetail] = useState<MemberDetail | null>(null);
  const [days, setDays] = useState(''), [note, setNote] = useState(''), [busy, setBusy] = useState(false);
  const load = useCallback(async () => {try {setDetail(await api<MemberDetail>(`/api/admin/memberships/${id}`));} catch (e) {onNotice(errorKey(e));}}, [id, onNotice]);
  useEffect(() => {void load();}, [load]);
  const amount = Math.trunc(Number(days));
  const valid = days.trim() !== '' && Number.isFinite(amount) && amount !== 0 && Math.abs(amount) <= 3650 && note.trim() !== '';
  async function adjust(event: React.FormEvent) {
    event.preventDefault();
    if (!valid) return;
    setBusy(true);
    try {
      await api(`/api/admin/memberships/${id}/adjust`, {days: amount, note: note.trim()});
      setDays(''); setNote(''); onNotice('amAdjusted'); await load(); await onSaved();
    } catch (e) {onNotice(errorKey(e));} finally {setBusy(false);}
  }
  const line = (e: MemberEvent) => e.kind === 'activation' ? t('mbEvent_activation', {frame: e.reference, days: e.days})
    : e.kind === 'renewal' ? t('mbEvent_renewal', {days: e.days, number: e.reference})
    : t(e.days >= 0 ? 'mbEvent_added' : 'mbEvent_removed', {days: Math.abs(e.days)});
  if (!detail) return <Drawer title={t('loading')} onClose={onClose}><p className="muted">{t('loading')}</p></Drawer>;
  return <Drawer title={detail.name} subtitle={detail.owner_email || undefined} onClose={onClose}>
    <dl className="meta-list">
      <div><dt>{t('earnStatusCol')}</dt><dd><span className={`tag ${STATE_TAG[detail.state]}`}>{t(`amState_${detail.state}`)}</span></dd></div>
      <div><dt>{t('amSince')}</dt><dd>{detail.member_since ? formatDay(locale, detail.member_since) : '—'}</dd></div>
      <div><dt>{t('amUntil')}</dt><dd>{detail.member_until ? formatDay(locale, detail.member_until) : '—'}
        {detail.days_left != null && <small>{t('amDaysLeftLine', {days: detail.days_left})}</small>}
        {detail.state === 'grace' && detail.grace_until && <small>{t('amGraceLine', {date: formatDay(locale, detail.grace_until)})}</small>}</dd></div>
      <div><dt>{t('amFrames')}</dt><dd>{detail.frames}</dd></div>
    </dl>
    <form className="am-adjust" onSubmit={adjust}>
      <h3>{t('amAdjustTitle')}</h3>
      <p className="help-text">{t('amAdjustHelp')}</p>
      <div className="am-adjust-row">
        <label className="field-label">{t('amAdjustDays')}<input type="number" min={-3650} max={3650} step={1} value={days} onChange={e => setDays(e.target.value)} placeholder="30"/></label>
        <label className="field-label">{t('amAdjustNote')}<input maxLength={500} value={note} onChange={e => setNote(e.target.value)} placeholder={t('amAdjustNoteHint')}/></label>
      </div>
      <button className="button" disabled={busy || !valid}><Save size={15}/>{t(amount < 0 ? 'amAdjustRemove' : 'amAdjustAdd')}</button>
    </form>
    <h3 className="drawer-subhead">{t('mbHistoryTitle')}</h3>
    {detail.events.length === 0 ? <p className="muted">{t('mbHistoryNone')}</p> : <ol className="mb-timeline">{detail.events.map(e => <li key={e.id}>
      <time>{formatDay(locale, e.created_at)}</time>
      <span><strong>{line(e)}</strong>
        <small>{e.until_after ? t('mbUntil', {date: formatDay(locale, e.until_after)}) : ''}{e.kind === 'adjustment' && e.actor_email ? ` · ${e.actor_email}` : ''}</small>
        {e.note && <small>{e.note}</small>}</span>
    </li>)}</ol>}
    {detail.renewals.length > 0 && <>
      <h3 className="drawer-subhead">{t('mbRenewalsTitle')}</h3>
      <ul className="am-renewals">{detail.renewals.map(r => <li key={r.id}>
        <span><strong>{r.number}</strong><small>{locale === 'zh' ? r.plan_name_zh : r.plan_name_en} · {formatMoney(locale, r.price_cents)} · {formatDay(locale, r.created_at)}</small></span>
        <span className={`tag ${RENEWAL_TAG[r.status]}`}>{t(`amRenewal_${r.status}`)}</span>
      </li>)}</ul>
    </>}
  </Drawer>;
}

// ---------------------------------------------------------------- plans

type PlanDraft = Omit<Plan, 'id'>;
const EMPTY_PLAN: PlanDraft = {name_zh: '', name_en: '', summary_zh: '', summary_en: '', days: 365, price_cents: 0, active: true, sort: 0};

function PlanList({onNotice}: {onNotice: (k: string) => void}) {
  const t = useTranslations();
  const locale = useLocale();
  const [items, setItems] = useState<Plan[] | null>(null);
  const [editing, setEditing] = useState<Plan | 'new' | null>(null);
  const load = useCallback(async () => {try {setItems((await api<{items: Plan[]}>('/api/admin/member-plans')).items);} catch (e) {onNotice(errorKey(e));}}, [onNotice]);
  useEffect(() => {void load();}, [load]);
  return <>
    <div className="toolbar">
      <p className="muted toolbar-note">{t('amPlansHint')}</p>
      <button className="button primary toolbar-end" onClick={() => setEditing('new')}><Plus size={16}/>{t('amPlanNew')}</button>
    </div>
    {!items ? <div className="empty"><p>{t('loading')}</p></div> : !items.length ? <div className="empty"><p>{t('amPlansNone')}</p></div>
      : <div className="am-plans">{items.map(p => <button key={p.id} className={`am-plan ${p.active ? '' : 'off'}`} onClick={() => setEditing(p)}>
        <span className="am-plan-name">{locale === 'zh' ? p.name_zh : p.name_en}</span>
        <span className="am-plan-price">{formatMoney(locale, p.price_cents)}<small> / {t('amDays', {days: p.days})}</small></span>
        <span className="am-plan-summary">{locale === 'zh' ? p.summary_zh : p.summary_en}</span>
        <span className={`tag ${p.active ? 'tag-approved' : 'tag-muted'}`}>{t(p.active ? 'amPlanOffered' : 'amPlanHidden')}</span>
      </button>)}</div>}
    {editing && <PlanDrawer plan={editing === 'new' ? null : editing} onClose={() => setEditing(null)} onNotice={onNotice} onSaved={async () => {setEditing(null); await load();}}/>}
  </>;
}

function PlanDrawer({plan, onClose, onSaved, onNotice}: {plan: Plan | null; onClose: () => void; onSaved: () => Promise<void>; onNotice: (k: string) => void}) {
  const t = useTranslations();
  const [draft, setDraft] = useState<PlanDraft>(() => plan ? {name_zh: plan.name_zh, name_en: plan.name_en, summary_zh: plan.summary_zh, summary_en: plan.summary_en,
    days: plan.days, price_cents: plan.price_cents, active: plan.active, sort: plan.sort} : EMPTY_PLAN);
  const [price, setPrice] = useState(plan ? (plan.price_cents / 100).toFixed(2) : '');
  const [busy, setBusy] = useState(false), [error, setError] = useState('');
  const set = <K extends keyof PlanDraft>(key: K, value: PlanDraft[K]) => setDraft(old => ({...old, [key]: value}));
  async function submit(event: React.FormEvent) {
    event.preventDefault();
    const cents = Math.round(Number(price) * 100);
    if (!Number.isFinite(cents) || cents < 0) {setError('productsPriceInvalid'); return;}
    setBusy(true); setError('');
    try {
      const body = {...draft, price_cents: cents};
      if (plan) await api(`/api/admin/member-plans/${plan.id}`, body, 'PUT'); else await api('/api/admin/member-plans', body);
      onNotice('amPlanSaved'); await onSaved();
    } catch (e) {setError(errorKey(e));} finally {setBusy(false);}
  }
  async function remove() {
    if (!plan || !window.confirm(t('amPlanDeleteConfirm', {name: plan.name_zh}))) return;
    setBusy(true);
    try {await api(`/api/admin/member-plans/${plan.id}`, {}, 'DELETE'); onNotice('amPlanDeleted'); await onSaved();}
    catch (e) {setError(errorKey(e));} finally {setBusy(false);}
  }
  return <Drawer title={plan ? plan.name_zh : t('amPlanNew')} subtitle={plan ? plan.name_en : t('amPlanNewHint')} onClose={onClose}
    footer={<div className="order-actions">
      <button className="button primary" form="plan-form" disabled={busy}><Save size={16}/>{t('save')}</button>
      {plan && <button className="button danger" disabled={busy} onClick={() => void remove()}><Trash2 size={16}/>{t('delete')}</button>}
    </div>}>
    <form id="plan-form" className="product-form" onSubmit={submit}>
      <div className="form-grid">
        <label className="field-label">{t('productsNameZh')}<input required maxLength={60} value={draft.name_zh} onChange={e => set('name_zh', e.target.value)}/></label>
        <label className="field-label">{t('productsNameEn')}<input required maxLength={60} value={draft.name_en} onChange={e => set('name_en', e.target.value)}/></label>
        <label className="field-label">{t('productsSummaryZh')}<textarea rows={2} maxLength={300} value={draft.summary_zh} onChange={e => set('summary_zh', e.target.value)}/></label>
        <label className="field-label">{t('productsSummaryEn')}<textarea rows={2} maxLength={300} value={draft.summary_en} onChange={e => set('summary_en', e.target.value)}/></label>
        <label className="field-label">{t('amPlanDays')}<input type="number" required min={1} max={3650} value={draft.days} onChange={e => set('days', Math.max(1, Math.min(3650, Number(e.target.value) || 1)))}/></label>
        <label className="field-label">{t('productsPrice')}<span className="rate-input"><span>¥</span><input required inputMode="decimal" value={price} onChange={e => setPrice(e.target.value)} placeholder="299.00"/></span></label>
        <label className="field-label">{t('productsSort')}<input type="number" min={0} max={999} value={draft.sort} onChange={e => set('sort', Math.max(0, Math.min(999, Number(e.target.value) || 0)))}/></label>
        <label className="switch"><input type="checkbox" checked={draft.active} onChange={e => set('active', e.target.checked)}/><span>{t('amPlanActive')}</span></label>
      </div>
      <p className="help-text">{t('amPlanNote')}</p>
      {error && <p className="form-error" role="alert">{t(t.has(error) ? error : 'requestError')}</p>}
    </form>
  </Drawer>;
}
