'use client';
/** Pilot invitations: one-time links for the first Shanghai / Hangzhou households. */
import {useCallback, useEffect, useState} from 'react';
import {useLocale, useTranslations} from 'next-intl';
import {Copy, Download, MailPlus, Trash2} from 'lucide-react';
import {api, downloadFile, errorKey, formatCurrency, formatMoney, formatTime} from '@/lib/api';
import {useSites} from '@/lib/site';
import {Kpi} from '../shell/ui';

type InviteStatus = 'pending' | 'accepted' | 'expired' | 'revoked';
type PilotInvite = {id: string; email: string; name: string; city: 'shanghai' | 'hangzhou'; cohort_days: number; note: string;
  status: InviteStatus; created_at: number; expires_at: number; accepted_at: number | null; accepted_workspace_id: string | null;
  accepted_workspace_name?: string | null};

const TAG: Record<InviteStatus, string> = {pending: 'tag-pending', accepted: 'tag-approved', expired: 'tag-muted', revoked: 'tag-muted'};

export function PilotInvitesPanel({onNotice}: {onNotice: (k: string) => void}) {
  const t = useTranslations();
  const locale = useLocale();
  const sites = useSites();
  const [items, setItems] = useState<PilotInvite[] | null>(null);
  const [email, setEmail] = useState(''), [name, setName] = useState(''), [note, setNote] = useState('');
  const [city, setCity] = useState<'shanghai' | 'hangzhou'>('shanghai');
  const [cohort, setCohort] = useState<30 | 90 | 365>(30);
  const [link, setLink] = useState(''), [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    try {setItems((await api<{items: PilotInvite[]}>('/api/admin/pilot-invites')).items);} catch (e) {onNotice(errorKey(e));}
  }, [onNotice]);
  useEffect(() => {void load();}, [load]);

  async function create(event: React.FormEvent) {
    event.preventDefault();
    setBusy(true);
    try {
      const created = await api<PilotInvite & {path: string}>('/api/admin/pilot-invites', {email: email.trim(), name: name.trim(), city, cohort_days: cohort, note: note.trim()});
      const base = sites.store || (typeof window === 'undefined' ? '' : window.location.origin);
      setLink(`${base}/${locale}${created.path}`);
      setEmail(''); setName(''); setNote('');
      onNotice('amPilotCreated');
      await load();
    } catch (e) {onNotice(errorKey(e));} finally {setBusy(false);}
  }

  async function revoke(item: PilotInvite) {
    if (!window.confirm(t('amPilotRevokeConfirm', {email: item.email}))) return;
    setBusy(true);
    try {await api(`/api/admin/pilot-invites/${item.id}`, {}, 'DELETE'); onNotice('saveSuccess'); await load();}
    catch (e) {onNotice(errorKey(e));} finally {setBusy(false);}
  }

  return <section className="team-section">
    <div className="section-heading"><div><h2>{t('amPilotNew')}</h2><p>{t('amPilotHint')}</p></div></div>
    <form className="team-invite" onSubmit={create}>
      <label className="field-label">{t('authEmail')}<input required type="email" maxLength={254} value={email} onChange={e => setEmail(e.target.value)}/></label>
      <label className="field-label">{t('trialName')}<input maxLength={80} value={name} onChange={e => setName(e.target.value)}/></label>
      <label className="field-label">{t('amPilotCity')}<select value={city} onChange={e => setCity(e.target.value as 'shanghai' | 'hangzhou')}>
        {(['shanghai', 'hangzhou'] as const).map(c => <option key={c} value={c}>{t(`pilotCity_${c}`)}</option>)}</select></label>
      <label className="field-label">{t('amPilotBatch')}<select value={cohort} onChange={e => setCohort(Number(e.target.value) as 30 | 90 | 365)}>
        {([30, 90, 365] as const).map(days => <option key={days} value={days}>{t('amDays', {days})}</option>)}</select></label>
      <label className="field-label">{t('trialNote')}<input maxLength={500} value={note} onChange={e => setNote(e.target.value)}/></label>
      <button className="button primary" disabled={busy || !email.trim()}><MailPlus size={16}/>{t('amPilotCreate')}</button>
    </form>
    {link && <div className="invite-link">
      <p>{t('teamInviteLinkOnce')}</p>
      <code>{link}</code>
      <button className="button small" onClick={() => {void navigator.clipboard?.writeText(link); onNotice('teamLinkCopied');}}><Copy size={15}/>{t('teamCopy')}</button>
    </div>}
    {!items ? <div className="empty"><p>{t('loading')}</p></div> : !items.length ? <div className="empty"><p>{t('amPilotNoInvites')}</p></div>
      : <div className="team-table">{items.map(item => <div className="team-row" key={item.id}>
        <MailPlus size={18}/>
        <div>
          <strong>{item.email}</strong>
          <small>{item.name ? `${item.name} · ` : ''}{t(`pilotCity_${item.city}`)} · {t('amDays', {days: item.cohort_days})} · {t('teamInviteExpires', {time: formatTime(locale, item.expires_at)})}</small>
          {item.status === 'accepted' && item.accepted_workspace_name && <small>{t('amPilotJoined', {home: item.accepted_workspace_name})}</small>}
        </div>
        <span className={`tag ${TAG[item.status]}`}>{t(`amPilotStatus_${item.status}`)}</span>
        {item.status === 'pending' && <button className="icon-button" disabled={busy} aria-label={t('amPilotRevoke')} title={t('amPilotRevoke')} onClick={() => void revoke(item)}><Trash2 size={17}/></button>}
      </div>)}</div>}
  </section>;
}


type Summary = {
  generated_at: number;
  invites: {total: number; accepted: number; pending: number; expired: number; revoked: number;
    by_city: {city: string; total: number; accepted: number}[]; by_cohort: {days: number; total: number; accepted: number}[]};
  homes: {accepted: number; active_members: number; first_play: number; active_7d: number; paid: number; paid_cents: number};
  content: {artists: number; published: number; pending_review: number};
  hardware: {trial_registrations: number; preorder_leads: number; preorder_units: number; preorder_pending_units: number; preorder_excluded_units: number};
  spaces: {active: number; onboarding: number; new_inquiries: number; paid: number};
  north_america: {total: number; month: number; year: number};
  north_america_hardware: {leads: number; units: number; pending_units: number; qualified_units: number; excluded_units: number;
    price_count: number; target_price_median_cents: number | null; target_price_min_cents: number | null;
    target_price_max_cents: number | null; price_currency: string};
  ai_creators: {active: number; paid: number};
  gate4: {spaces_paid: Target; paid_homes: Target; paid_creators: Target; artists: Target; works: Target; preorder_units: Target};
};
type Target = {target: number; actual: number};

/** The first-cohort cockpit. It shows only modules that exist; missing modules are named rather than faked as zero. */
export function PilotSummary({onNotice}: {onNotice: (k: string) => void}) {
  const t = useTranslations();
  const locale = useLocale();
  const [data, setData] = useState<Summary | null>(null);
  const load = useCallback(async () => {
    try {setData(await api<Summary>('/api/admin/pilot/summary'));} catch (e) {onNotice(errorKey(e));}
  }, [onNotice]);
  useEffect(() => {void load();}, [load]);
  if (!data) return <section className="team-section"><p className="muted">{t('loading')}</p></section>;
  const {invites, homes, content, hardware, spaces, north_america, north_america_hardware, ai_creators, gate4} = data;
  const accepted = (row: {accepted: number; total: number}) => t('amPilotAcceptedOf', {accepted: row.accepted, total: row.total});
  return <section className="team-section">
    <div className="section-heading"><div><h2>{t('amPilotOverviewTitle')}</h2><p>{t('amPilotOverviewHint')}</p></div>
      <button className="button small" title={t('amPilotExportHint')} onClick={() => void downloadFile('/api/admin/pilot/summary.csv', 'miowl-pilot-snapshot.csv').catch(e => onNotice(errorKey(e)))}><Download size={15}/>{t('amPilotExportSnapshot')}</button>
    </div>
    <section className="kpi-grid">
      <Kpi label={t('amPilotMetric_invites')} value={invites.accepted} sub={t('amPilotInviteSub', {pending: invites.pending, total: invites.total})}/>
      <Kpi label={t('amPilotMetric_active')} value={homes.active_members} sub={t('amPilotActiveSub', {accepted: homes.accepted})}/>
      <Kpi label={t('amPilotMetric_firstPlay')} value={homes.first_play} sub={t('amPilotFirstPlaySub')}/>
      <Kpi label={t('amPilotMetric_active7')} value={homes.active_7d} sub={t('amPilotActive7Sub')}/>
      <Kpi label={t('amPilotMetric_paid')} value={homes.paid} sub={t('amPilotPaidSub', {amount: formatMoney(locale, homes.paid_cents)})}/>
      <Kpi label={t('amPilotMetric_content')} value={`${content.artists} / ${content.published}`} sub={t('amPilotContentSub', {pending: content.pending_review})}/>
      <Kpi label={t('amPilotMetric_hardware')} value={hardware.preorder_units} sub={t('amPilotHardwareSub', {leads: hardware.preorder_leads, pending: hardware.preorder_pending_units, trials: hardware.trial_registrations})}/>
      <Kpi label={t('amPilotMetric_spaces')} value={spaces.active} sub={t('amPilotSpaceSub', {onboarding: spaces.onboarding, inquiries: spaces.new_inquiries})}/>
      <Kpi label={t('amPilotMetric_north_america')} value={north_america.total} sub={t('amPilotNorthAmericaSub', {month: north_america.month, year: north_america.year})}/>
      <Kpi label={t('amPilotMetric_na_hardware')} value={north_america_hardware.leads} sub={t('amPilotNAHardwareSub', {units: north_america_hardware.units, price: north_america_hardware.target_price_median_cents === null ? '—' : formatCurrency(locale, north_america_hardware.target_price_median_cents, north_america_hardware.price_currency)})}/>
      <Kpi label={t('amPilotMetric_ai')} value={ai_creators.paid} sub={t('amPilotAiSub', {active: ai_creators.active})}/>
    </section>
    <section className="gate-board">
      <div className="section-heading"><div><h2>{t('amGateTitle')}</h2><p>{t('amGateHint')}</p></div></div>
      <div className="gate-grid">
        <Gate label={t('amGateSpaces')} {...gate4.spaces_paid} met={t('amGateMet')}/>
        <Gate label={t('amGateHomes')} {...gate4.paid_homes} met={t('amGateMet')}/>
        <Gate label={t('amGateCreators')} {...gate4.paid_creators} met={t('amGateMet')}/>
        <Gate label={t('amGateArtists')} {...gate4.artists} met={t('amGateMet')}/>
        <Gate label={t('amGateWorks')} {...gate4.works} met={t('amGateMet')}/>
        <Gate label={t('amGatePreorders')} {...gate4.preorder_units} met={t('amGateMet')}/>
      </div>
      <p className="help-text">{t('amGateReconcile')}</p>
    </section>
    <div className="pilot-breakdowns">
      <div><h3>{t('amPilotByCity')}</h3>{invites.by_city.map(row => <div key={row.city} className="pilot-row"><span>{t(`pilotCity_${row.city}`)}</span><strong>{accepted(row)}</strong></div>)}</div>
      <div><h3>{t('amPilotByCohort')}</h3>{invites.by_cohort.map(row => <div key={row.days} className="pilot-row"><span>{t('amDays', {days: row.days})}</span><strong>{accepted(row)}</strong></div>)}</div>
    </div>
  </section>;
}


function Gate({label, actual, target, met}: {label: string; actual: number; target: number; met: string}) {
  const percent = target > 0 ? Math.min(100, Math.round((actual / target) * 100)) : 0;
  return <div className={`gate-card${actual >= target ? ' is-met' : ''}`}>
    <div className="gate-top"><span>{label}</span><strong>{actual} / {target}</strong></div>
    <div className="gate-bar" role="progressbar" aria-valuemin={0} aria-valuemax={target} aria-valuenow={Math.min(actual, target)}><span style={{width: `${percent}%`}}/></div>
    {actual >= target && <small>{met}</small>}
  </div>;
}
