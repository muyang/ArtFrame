'use client';
/**
 * Artist portal, beyond uploading: Usage (how often and how long works are shown on frames), Earnings (royalties,
 * monthly statements, payout details) and Rights (copyright details, permissions, certificates, infringement reports).
 * Artists only ever see totals: never which frames, owners or spaces showed their work.
 */
import {useCallback, useEffect, useState} from 'react';
import {useLocale, useTranslations} from 'next-intl';
import {BadgeCheck, CircleAlert, Download, FileBadge, Film, Flag, Info, Pencil, Printer, Save, ShieldCheck} from 'lucide-react';
import {api, ArtistWork, displayMoney, downloadFile, errorKey, formatHours, formatMoney, formatTime, mediaUrl} from '@/lib/api';
import {AudienceSection} from './artist-audience';
import {Drawer, Kpi, StatusBadge} from '../shell/ui';
import FeedbackDialog from '../shell/feedback';

type Range = 30 | 90 | 365;
type Point = {start: string; plays: number; seconds: number};
type WorkUsage = Pick<ArtistWork, 'id' | 'title_zh' | 'title_en' | 'image_url' | 'media_type' | 'color' | 'catalog_status' | 'created_at'> & {
  plays: number; display_seconds: number; frames: number; last_played_at: number | null; playlists: number; favorites: number; showing_now: number};
type Usage = {days: Range; granularity: 'day' | 'week' | 'month'; series: Point[]; works: WorkUsage[];
  totals: {plays: number; display_seconds: number; earning_seconds: number; frames: number; spaces: number; showing_now: number; favorites: number; playlists: number}};
type Estimate = {period: string; plays: number; display_seconds: number; own_seconds: number; amount_cents: number; closes_at: number; sales_count: number; sales_cents: number};
type Statement = {id: string; period: string; plays: number; display_seconds: number; rate_cents_per_hour: number; amount_cents: number; sales_count?: number; sales_cents?: number;
  status: 'closed' | 'paid'; closed_at: number; paid_at: number | null; paid_reference: string};
type Payout = {name: string; method: string; account_masked: string; complete: boolean};
type Earnings = {currency: string; rate_cents_per_hour: number; grace_days: number; open: Estimate[]; statements: Statement[];
  unpaid_cents: number; paid_cents: number; lifetime_cents: number; payout: Payout; edition_share_percent?: number};
type Breakdown = {period: string; status: 'open' | 'closed' | 'paid'; rate_cents_per_hour: number; own_seconds: number;
  sales?: {artwork_id: string; title_zh: string; title_en: string; edition_no: number; edition_size: number; price_cents: number; artist_share_cents: number}[];
  works: {id: string; title_zh: string; title_en: string; image_url: string; media_type: 'image' | 'video'; color: string; plays: number; display_seconds: number; amount_cents: number}[]};
type Certificate = {certificate_no: string; work_id: string; title_zh: string; title_en: string; artist: string; copyright_owner: string;
  copyright_year: number | null; copyright_reg: string; media_type: 'image' | 'video'; width: number; height: number; sha256: string; image_url: string;
  uploaded_at: number; submitted_at: number | null; published_at: number | null; status: ArtistWork['catalog_status'];
  allow_derivatives: boolean; allow_showcase: boolean; ai_use?: string; ai_note?: string; history: {event: string; at: number}[]; issued_at: number; issuer: string};

export const PAYOUT_METHODS = ['alipay', 'wechat', 'bank', 'paypal', 'other'] as const;
const RANGES: Range[] = [30, 90, 365];
const intl = (locale: string) => locale === 'zh' ? 'zh-CN' : 'en-US';
const monthName = (locale: string, period: string) => new Date(period + '-01T12:00:00').toLocaleDateString(intl(locale), {year: 'numeric', month: 'long'});
const title = (locale: string, w: {title_zh: string; title_en: string}) => locale === 'zh' ? w.title_zh : w.title_en;

function Thumb({work}: {work: {image_url: string; media_type: 'image' | 'video'; color: string; title_en: string}}) {
  return <span className="work-thumb" style={{background: work.color + '22'}}>
    {work.media_type === 'video' ? <Film size={16}/> : <img src={mediaUrl(work.image_url)} alt={work.title_en} loading="lazy"/>}
  </span>;
}

// ---------------------------------------------------------------- usage

export function UsageView({onNotice}: {onNotice: (key: string) => void}) {
  const t = useTranslations();
  const locale = useLocale();
  const [days, setDays] = useState<Range>(30);
  const [metric, setMetric] = useState<'seconds' | 'plays'>('seconds');
  const [data, setData] = useState<Usage | null>(null);
  useEffect(() => {api<Usage>(`/api/artist/analytics?days=${days}`).then(setData).catch(e => onNotice(errorKey(e)));}, [days, onNotice]);
  if (!data) return <div className="empty"><p>{t('loading')}</p></div>;
  const {totals} = data;
  // Display time in hours, or in minutes while every bar is under an hour.
  const minutes = metric === 'seconds' && Math.max(...data.series.map(p => p.seconds)) < 3600;
  const value = (p: Point) => metric === 'plays' ? p.plays : minutes ? Math.round(p.seconds / 60) : Math.round(p.seconds / 360) / 10;
  const max = Math.max(1, ...data.series.map(value));
  const every = data.series.length > 20 ? 5 : data.series.length > 12 ? 2 : 1;
  const label = (p: Point) => data.granularity === 'month'
    ? new Date(p.start + '-01T12:00:00').toLocaleDateString(intl(locale), {month: 'short'})
    : new Date(p.start + 'T12:00:00').toLocaleDateString(intl(locale), {month: 'numeric', day: 'numeric'});
  const unit = t(metric === 'plays' ? 'usagePlaysUnit' : minutes ? 'usageMinutesUnit' : 'usageHoursUnit');
  const exportCsv = () => downloadFile(`/api/artist/analytics.csv?days=${days}`, `artframe-usage-${days}d.csv`).catch(e => onNotice(errorKey(e)));
  const idle = totals.plays === 0 && totals.display_seconds === 0;
  return <>
    <div className="toolbar">
      <div className="segmented" role="tablist" aria-label={t('usageRange')}>{RANGES.map(r => <button key={r} role="tab" aria-selected={days === r}
        className={days === r ? 'selected' : ''} onClick={() => setDays(r)}>{t(`usageRange_${r}`)}</button>)}</div>
      <button className="button toolbar-end" onClick={() => void exportCsv()}><Download size={16}/>{t('usageExport')}</button>
    </div>
    <section className="kpi-grid" aria-label={t('usageTotals')}>
      <Kpi label={t('usagePlays')} value={totals.plays.toLocaleString(intl(locale))} sub={t('usagePlaysSub', {frames: totals.frames})}/>
      <Kpi label={t('usageDisplayTime')} value={formatHours(locale, totals.display_seconds)} sub={t('usageEarningSub', {time: formatHours(locale, totals.earning_seconds)})}/>
      <Kpi label={t('usageSpaces')} value={totals.spaces} sub={t('usageSpacesSub')}/>
      <Kpi label={t('usageShowingNow')} value={totals.showing_now} sub={t('usageShowingNowSub')}/>
      <Kpi label={t('usageInPlaylists')} value={totals.playlists} sub={t('usageFavoritesSub', {count: totals.favorites})}/>
    </section>
    {idle && <div className="callout callout-info usage-idle"><Info size={18}/><div><strong>{t('usageIdleTitle')}</strong><p>{t('usageIdleBody')}</p></div></div>}
    <section className="panel trend-panel">
      <div className="section-heading"><div><h2>{t('usageChartTitle')}</h2><p>{t(`usageGranularity_${data.granularity}`)}</p></div>
        <div className="segmented">{(['seconds', 'plays'] as const).map(m => <button key={m} className={metric === m ? 'selected' : ''} onClick={() => setMetric(m)}>
          {t(m === 'plays' ? 'usagePlays' : 'usageDisplayTime')}</button>)}</div></div>
      <div className={`trend-chart ${data.series.length > 20 ? 'dense' : ''}`} style={{gridTemplateColumns: `repeat(${data.series.length}, minmax(0, 1fr))`}}
        role="img" aria-label={`${t('usageChartTitle')} (${unit}): ${data.series.map(p => `${label(p)} ${value(p)}`).join(', ')}`}>
        {data.series.map((p, i) => <div key={p.start} className="trend-col" title={`${label(p)} · ${value(p)} ${unit}`}>
          <span className="trend-value">{data.series.length <= 20 && value(p) ? value(p) : ''}</span>
          <span className="trend-track"><span className="trend-bar" style={{height: `${Math.max(value(p) ? 4 : 1, (value(p) / max) * 100)}%`}}/></span>
          <span className="trend-day">{(i % every === every - 1 || i === data.series.length - 1) ? label(p) : ''}</span>
        </div>)}
      </div>
    </section>
    <section className="list-table usage-table" style={{'--cols': 'minmax(220px,2.4fr) repeat(5,minmax(70px,.8fr)) minmax(120px,1.2fr)'} as React.CSSProperties}>
      <div className="list-row head"><span>{t('usageWork')}</span><span>{t('usagePlays')}</span><span>{t('usageDisplayTime')}</span><span>{t('usageFrames')}</span>
        <span>{t('usagePlaylistsCol')}</span><span>{t('usageFavoritesCol')}</span><span>{t('usageLastShown')}</span></div>
      {data.works.length === 0 ? <p className="list-empty">{t('artistNoWorks')}</p> : data.works.map(w => <div key={w.id} className="list-row">
        <span className="work-cell"><Thumb work={w}/><span><strong>{title(locale, w)}</strong><small><StatusBadge status={w.catalog_status}/>
          {w.showing_now ? <em className="live-dot">{t('usageLiveOn', {count: w.showing_now})}</em> : null}</small></span></span>
        <span className="num">{w.plays}</span><span className="num">{w.display_seconds ? formatHours(locale, w.display_seconds) : '—'}</span>
        <span className="num">{w.frames || '—'}</span><span className="num">{w.playlists || '—'}</span><span className="num">{w.favorites || '—'}</span>
        <span><small>{w.last_played_at ? formatTime(locale, w.last_played_at) : t('usageNever')}</small></span>
      </div>)}
    </section>
    <p className="help-text usage-note"><Info size={14}/>{t('usageHowCounted')}</p>
    <AudienceSection days={days === 30 ? 90 : days} onNotice={onNotice}/>
  </>;
}

// ---------------------------------------------------------------- earnings

export function EarningsView({onNotice}: {onNotice: (key: string) => void}) {
  const t = useTranslations();
  const locale = useLocale();
  const [data, setData] = useState<Earnings | null>(null);
  const [open, setOpen] = useState<string | null>(null);
  const load = useCallback(() => api<Earnings>('/api/artist/earnings').then(setData).catch(e => onNotice(errorKey(e))), [onNotice]);
  useEffect(() => {void load();}, [load]);
  if (!data) return <div className="empty"><p>{t('loading')}</p></div>;
  const money = (cents: number) => formatMoney(locale, cents);
  const current = data.open[0];
  const rate = money(data.rate_cents_per_hour);
  const rows = [
    ...data.open.map(e => ({period: e.period, plays: e.plays, seconds: e.display_seconds, rate: data.rate_cents_per_hour, cents: e.amount_cents, sales: e.sales_count,
      status: <span className="tag tag-pending">{t('earnEstimate', {date: new Date(e.closes_at * 1000).toLocaleDateString(intl(locale))})}</span>})),
    ...data.statements.map(s => ({period: s.period, plays: s.plays, seconds: s.display_seconds, rate: s.rate_cents_per_hour, cents: s.amount_cents, sales: s.sales_count || 0,
      status: s.status === 'paid'
        ? <span className="tag tag-approved" title={s.paid_reference}>{t('earnPaid', {date: new Date((s.paid_at || 0) * 1000).toLocaleDateString(intl(locale))})}</span>
        : <span className="tag">{t('earnAwaiting')}</span>})),
  ];
  return <>
    {!data.payout.complete && <div className="callout earn-payout-missing"><CircleAlert size={18}/><div><strong>{t('earnPayoutMissingTitle')}</strong><p>{t('earnPayoutMissingBody')}</p></div>
      <a className="button small" href="#payout">{t('earnPayoutAdd')}</a></div>}
    <section className="kpi-grid" aria-label={t('earnTotals')}>
      <Kpi label={t('earnThisMonth')} value={money(current?.amount_cents ?? 0)} sub={t('earnThisMonthSub', {time: formatHours(locale, current?.display_seconds ?? 0)})}/>
      <Kpi label={t('earnUnpaid')} value={money(data.unpaid_cents)} tone={data.unpaid_cents ? 'warn' : undefined} sub={t('earnUnpaidSub')}/>
      <Kpi label={t('earnPaidTotal')} value={money(data.paid_cents)} tone={data.paid_cents ? 'good' : undefined}/>
      <Kpi label={t('earnLifetime')} value={money(data.lifetime_cents)} sub={t('earnLifetimeSub')}/>
    </section>
    <div className="callout callout-info earn-rules"><Info size={18}/><div><strong>{t('earnRulesTitle', {rate})}</strong>
      <p>{t('earnRulesBody', {days: data.grace_days})} {t('earnRulesEditions', {share: data.edition_share_percent ?? 70})}</p>
      {displayMoney().currency !== 'CNY' && <p>{t('earnCurrencyNote', {currency: displayMoney().currency})}</p>}</div></div>
    <section className="list-table earn-table" style={{'--cols': 'minmax(130px,1.3fr) repeat(5,minmax(76px,1fr)) minmax(150px,1.5fr)'} as React.CSSProperties}>
      <div className="list-row head"><span>{t('earnMonth')}</span><span>{t('usagePlays')}</span><span>{t('earnPaidTime')}</span><span>{t('earnRate')}</span><span>{t('earnEditions')}</span>
        <span>{t('earnAmount')}</span><span>{t('earnStatusCol')}</span></div>
      {rows.length === 0 ? <p className="list-empty">{t('earnNone')}</p> : rows.map(r => <button key={r.period} className="list-row" onClick={() => setOpen(r.period)}>
        <span><strong>{monthName(locale, r.period)}</strong></span><span className="num">{r.plays}</span><span className="num">{formatHours(locale, r.seconds)}</span>
        <span className="num"><small>{t('earnPerHour', {rate: money(r.rate)})}</small></span><span className="num">{r.sales || '—'}</span><span className="num"><strong>{money(r.cents)}</strong></span><span>{r.status}</span>
      </button>)}
    </section>
    <PayoutForm payout={data.payout} onSaved={() => {onNotice('earnPayoutSaved'); void load();}} onError={onNotice}/>
    {open && <MonthBreakdown period={open} onClose={() => setOpen(null)} onError={onNotice}
      statement={data.statements.find(s => s.period === open)}/>}
  </>;
}

function MonthBreakdown({period, statement, onClose, onError}: {period: string; statement?: Statement; onClose: () => void; onError: (k: string) => void}) {
  const t = useTranslations();
  const locale = useLocale();
  const [data, setData] = useState<Breakdown | null>(null);
  useEffect(() => {api<Breakdown>(`/api/artist/earnings/${period}`).then(setData).catch(e => onError(errorKey(e)));}, [period, onError]);
  const money = (cents: number) => formatMoney(locale, cents);
  return <Drawer title={monthName(locale, period)} subtitle={data ? t(`earnStatus_${data.status}`) + ' · ' + t('earnPerHour', {rate: money(data.rate_cents_per_hour)}) : undefined} onClose={onClose}>
    {!data ? <p className="muted">{t('loading')}</p> : <>
      {statement?.status === 'paid' && <p className="callout callout-info"><BadgeCheck size={18}/><span>{t('earnPaidRef', {date: formatTime(locale, statement.paid_at), ref: statement.paid_reference})}</span></p>}
      {data.works.length === 0 ? <p className="muted">{t('earnNoPaidPlays')}</p> : <div className="breakdown">
        {data.works.map(w => <div key={w.id} className="breakdown-row"><Thumb work={w}/>
          <span><strong>{title(locale, w)}</strong><small>{t('earnBreakdownLine', {plays: w.plays, time: formatHours(locale, w.display_seconds)})}</small></span>
          <strong className="num">{money(w.amount_cents)}</strong></div>)}
      </div>}
      {(data.sales?.length ?? 0) > 0 && <div className="breakdown"><h3 className="drawer-section">{t('earnEditions')}</h3>
        {data.sales!.map(sale => <div key={`${sale.artwork_id}-${sale.edition_no}`} className="breakdown-row">
          <span><strong>{title(locale, sale)}</strong><small>{t('edNumber', {no: sale.edition_no, size: sale.edition_size})} · {t('earnEditionPrice', {price: money(sale.price_cents)})}</small></span>
          <strong className="num">{money(sale.artist_share_cents)}</strong></div>)}</div>}
      {data.own_seconds > 0 && <p className="help-text">{t('earnOwnNote', {time: formatHours(locale, data.own_seconds)})}</p>}
      <p className="help-text">{t('earnRounding')}</p>
    </>}
  </Drawer>;
}

function PayoutForm({payout, onSaved, onError}: {payout: Payout; onSaved: () => void; onError: (k: string) => void}) {
  const t = useTranslations();
  const [name, setName] = useState(payout.name), [method, setMethod] = useState(payout.method || 'alipay'), [account, setAccount] = useState('');
  const [busy, setBusy] = useState(false);
  async function save(event: React.FormEvent) {
    event.preventDefault(); setBusy(true);
    try {await api('/api/artist/payout', {name: name.trim(), method, account: account.trim()}, 'PUT'); setAccount(''); onSaved();}
    catch (e) {onError(errorKey(e));} finally {setBusy(false);}
  }
  return <form id="payout" className="panel payout-form" onSubmit={save}>
    <div className="section-heading"><div><h2>{t('earnPayoutTitle')}</h2><p>{t('earnPayoutIntro')}</p></div>
      {payout.complete && <span className="tag tag-approved"><ShieldCheck size={13}/>{payout.account_masked}</span>}</div>
    <div className="form-grid three">
      <label className="field-label">{t('earnPayoutName')}<input required maxLength={80} value={name} onChange={e => setName(e.target.value)} autoComplete="name"/></label>
      <label className="field-label">{t('earnPayoutMethod')}<select value={method} onChange={e => setMethod(e.target.value)}>
        {PAYOUT_METHODS.map(m => <option key={m} value={m}>{t(`payoutMethod_${m}`)}</option>)}</select></label>
      <label className="field-label">{t('earnPayoutAccount')}<input required maxLength={64} value={account} onChange={e => setAccount(e.target.value)}
        placeholder={payout.complete ? t('earnPayoutReplace', {masked: payout.account_masked}) : t('earnPayoutAccountHint')} autoComplete="off"/></label>
    </div>
    <div className="form-actions"><small className="muted">{t('earnPayoutPrivacy')}</small>
      <button className="button primary" disabled={busy || !name.trim() || !account.trim()}><Save size={16}/>{t('save')}</button></div>
  </form>;
}

// ---------------------------------------------------------------- rights

export function RightsView({works, displayName, onNotice, onChanged}: {works: ArtistWork[]; displayName: string; onNotice: (k: string) => void; onChanged: () => Promise<void>}) {
  const t = useTranslations();
  const locale = useLocale();
  const [editing, setEditing] = useState<ArtistWork | null>(null);
  const [report, setReport] = useState(false);
  const yes = (on: boolean) => <span className={`tag ${on ? 'tag-approved' : ''}`}>{t(on ? 'rightsAllowed' : 'rightsNotAllowed')}</span>;
  return <>
    <div className="callout callout-info rights-intro"><ShieldCheck size={18}/><div><strong>{t('rightsIntroTitle')}</strong><p>{t('rightsIntroBody')}</p></div>
      <button className="button small" onClick={() => setReport(true)}><Flag size={15}/>{t('rightsReport')}</button></div>
    <section className="list-table rights-table" style={{'--cols': 'minmax(210px,2fr) minmax(150px,1.4fr) repeat(3,minmax(84px,.7fr)) minmax(110px,.9fr) auto'} as React.CSSProperties}>
      <div className="list-row head"><span>{t('usageWork')}</span><span>{t('rightsCopyright')}</span><span>{t('rightsDerivatives')}</span><span>{t('rightsCrop')}</span>
        <span>{t('rightsShowcase')}</span><span>{t('rightsEdition')}</span><span/></div>
      {works.length === 0 ? <p className="list-empty">{t('artistNoWorks')}</p> : works.map(w => <div key={w.id} className="list-row">
        <span className="work-cell"><Thumb work={w}/><span><strong>{title(locale, w)}</strong><small><StatusBadge status={w.catalog_status}/>
          {w.featured ? <span className="badge badge-featured">{t('artFeatured')}</span> : null}</small></span></span>
        <span>© {w.copyright_year || new Date(w.created_at * 1000).getFullYear()} {w.copyright_owner || displayName}
          {w.copyright_reg ? <small>{t('rightsRegShort', {reg: w.copyright_reg})}</small> : <small className="muted">{t('rightsNoReg')}</small>}</span>
        <span>{yes(w.allow_derivatives)}</span><span>{yes(w.allow_crop)}</span><span>{yes(w.allow_showcase)}</span>
        <span>{w.edition_size ? <>{t('edSoldOf', {sold: w.editions_sold, size: w.edition_size})}<small>{formatMoney(locale, w.edition_price_cents)}</small></> : <small className="muted">—</small>}</span>
        <span className="row-actions">
          <button className="button small" onClick={() => setEditing(w)}><Pencil size={14}/>{t('rightsEdit')}</button>
          <a className="button small" href={`/${locale}/artist/certificate?id=${encodeURIComponent(w.id)}`} target="_blank" rel="noopener"><FileBadge size={14}/>{t('rightsCertificate')}</a>
        </span>
      </div>)}
    </section>
    {editing && <RightsDrawer work={editing} displayName={displayName} onClose={() => setEditing(null)} onError={onNotice}
      onSaved={async () => {setEditing(null); onNotice('rightsSaved'); await onChanged();}}/>}
    {report && <FeedbackDialog portal="artist" initialCategory="content" initialMessage={t('rightsReportTemplate')} onClose={() => setReport(false)}/>}
  </>;
}

function RightsDrawer({work, displayName, onClose, onSaved, onError}: {work: ArtistWork; displayName: string; onClose: () => void; onSaved: () => Promise<void>; onError: (k: string) => void}) {
  const t = useTranslations();
  const locale = useLocale();
  const [form, setForm] = useState({copyright_owner: work.copyright_owner, copyright_year: work.copyright_year ? String(work.copyright_year) : '',
    copyright_reg: work.copyright_reg, allow_derivatives: work.allow_derivatives, allow_showcase: work.allow_showcase,
    allow_crop: work.allow_crop, focus_x: work.focus_x, focus_y: work.focus_y, allow_motion: work.allow_motion});
  const [edition, setEdition] = useState({size: work.edition_size ? String(work.edition_size) : '', price: work.edition_price_cents ? String(work.edition_price_cents / 100) : ''});
  const [busy, setBusy] = useState(false);
  const set = (patch: Partial<typeof form>) => setForm(f => ({...f, ...patch}));
  async function save() {
    setBusy(true);
    try {
      await api(`/api/artist/works/${work.id}/rights`, {...form, copyright_owner: form.copyright_owner.trim(), copyright_reg: form.copyright_reg.trim(),
        copyright_year: form.copyright_year ? Number(form.copyright_year) : null}, 'PUT');
      const size = Number(edition.size) || 0, price = Math.round((Number(edition.price) || 0) * 100);
      if (size !== work.edition_size || (size > 0 && price !== work.edition_price_cents)) await api(`/api/artist/works/${work.id}/edition`, {size, price_cents: size ? price : 0}, 'PUT');
      await onSaved();
    } catch (e) {onError(errorKey(e));} finally {setBusy(false);}
  }
  const showcaseOff = work.featured && !form.allow_showcase;
  return <Drawer title={t('rightsEditTitle')} subtitle={title(locale, work)} onClose={onClose}
    footer={<><button className="button primary" disabled={busy} onClick={() => void save()}><Save size={16}/>{t('save')}</button>
      <button className="button" onClick={onClose}>{t('cancel')}</button></>}>
    <h3 className="drawer-section">{t('rightsCopyright')}</h3>
    <label className="field-label">{t('rightsOwner')}<input maxLength={120} value={form.copyright_owner} placeholder={displayName} onChange={e => set({copyright_owner: e.target.value})}/></label>
    <div className="form-grid">
      <label className="field-label">{t('rightsYear')}<input inputMode="numeric" pattern="[0-9]{4}" maxLength={4} value={form.copyright_year}
        placeholder={String(new Date(work.created_at * 1000).getFullYear())} onChange={e => set({copyright_year: e.target.value.replace(/\D/g, '')})}/></label>
      <label className="field-label">{t('rightsReg')}<input maxLength={80} value={form.copyright_reg} placeholder={t('rightsRegHint')} onChange={e => set({copyright_reg: e.target.value})}/></label>
    </div>
    <p className="help-text">{t('rightsRegHelp')}</p>
    <h3 className="drawer-section">{t('rightsPermissions')}</h3>
    <label className="permission"><span><strong>{t('rightsDerivativesTitle')}</strong><small>{t('rightsDerivativesHelp')}</small></span>
      <span className="switch"><input type="checkbox" role="switch" checked={form.allow_derivatives} onChange={e => set({allow_derivatives: e.target.checked})}/></span></label>
    <label className="permission"><span><strong>{t('rightsShowcaseTitle')}</strong><small>{t('rightsShowcaseHelp')}</small></span>
      <span className="switch"><input type="checkbox" role="switch" checked={form.allow_showcase} onChange={e => set({allow_showcase: e.target.checked})}/></span></label>
    {showcaseOff && <p className="help-text warn-text"><CircleAlert size={14}/>{t('rightsShowcaseRevoke')}</p>}
    {work.media_type === 'image' && <>
      <label className="permission"><span><strong>{t('rightsCropTitle')}</strong><small>{t('rightsCropHelp')}</small></span>
        <span className="switch"><input type="checkbox" role="switch" checked={form.allow_crop} onChange={e => set({allow_crop: e.target.checked})}/></span></label>
      {form.allow_crop && <FocusPicker work={work} x={form.focus_x} y={form.focus_y} onChange={(focus_x, focus_y) => set({focus_x, focus_y})}/>}
    </>}
    {work.media_type === 'image' && <label className="permission"><span><strong>{t('rightsMotionTitle')}</strong><small>{t('rightsMotionHelp')}</small></span>
      <span className="switch"><input type="checkbox" role="switch" checked={form.allow_motion} onChange={e => set({allow_motion: e.target.checked})}/></span></label>}
    <p className="help-text">{t('rightsDisplayNote')}</p>
    <p className="help-text">{t('rightsTermNote')}</p>
    {work.media_type === 'image' && <>
      <h3 className="drawer-section">{t('rightsEdition')}</h3>
      <p className="help-text">{t('rightsEditionHelp')}</p>
      <div className="form-grid">
        <label className="field-label">{t('rightsEditionSize')}<input inputMode="numeric" maxLength={5} value={edition.size} placeholder="0"
          onChange={e => setEdition(old => ({...old, size: e.target.value.replace(/\D/g, '')}))}/></label>
        <label className="field-label">{t('rightsEditionPrice')}<input inputMode="decimal" maxLength={9} value={edition.price} placeholder="0.00"
          onChange={e => setEdition(old => ({...old, price: e.target.value.replace(/[^0-9.]/g, '')}))}/></label>
      </div>
      {work.editions_sold > 0 && <p className="help-text warn-text"><CircleAlert size={14}/>{t('rightsEditionLocked', {sold: work.editions_sold})}</p>}
    </>}
  </Drawer>;
}

/** Click the picture where the eye should rest: a frame that crops the work keeps this point in view. */
function FocusPicker({work, x, y, onChange}: {work: ArtistWork; x: number; y: number; onChange: (x: number, y: number) => void}) {
  const t = useTranslations();
  const pick = (event: React.MouseEvent<HTMLButtonElement>) => {
    const box = event.currentTarget.getBoundingClientRect();
    onChange(Math.round(Math.min(100, Math.max(0, (event.clientX - box.left) / box.width * 100))), Math.round(Math.min(100, Math.max(0, (event.clientY - box.top) / box.height * 100))));
  };
  return <div className="focus-picker">
    <button type="button" className="focus-image" onClick={pick} aria-label={t('rightsFocus')}>
      <img src={mediaUrl(work.image_url)} alt=""/><span className="focus-dot" style={{left: `${x}%`, top: `${y}%`}}/></button>
    <div className="focus-crops" aria-hidden="true">{([['16:9', 16 / 9], ['4:3', 4 / 3], ['1:1', 1]] as const).map(([name, ratio]) =>
      <span key={name}><span className="focus-crop" style={{aspectRatio: String(ratio)}}><img src={mediaUrl(work.image_url)} alt="" style={{objectPosition: `${x}% ${y}%`}}/></span>{name}</span>)}</div>
    <p className="help-text">{t('rightsFocusHelp')}</p>
  </div>;
}

// ---------------------------------------------------------------- certificate (printable page)

export function CertificatePage() {
  const t = useTranslations();
  const locale = useLocale();
  const [data, setData] = useState<Certificate | null>(null);
  const [error, setError] = useState('');
  useEffect(() => {
    const id = new URLSearchParams(window.location.search).get('id') || '';
    api<Certificate>(`/api/artist/works/${encodeURIComponent(id)}/certificate`).then(setData).catch(e => setError(errorKey(e)));
  }, []);
  if (error) return <main className="certificate-page"><p className="callout callout-bad"><CircleAlert size={18}/>{t(t.has(error) ? error : 'requestError')}</p></main>;
  if (!data) return <main className="certificate-page"><p className="muted">{t('loading')}</p></main>;
  const date = (ts: number | null) => ts ? new Date(ts * 1000).toLocaleString(intl(locale)) : '—';
  const rows: [string, React.ReactNode][] = [
    [t('certWork'), <>{data.title_zh}<br/><em>{data.title_en}</em></>],
    [t('certArtist'), data.artist],
    [t('certOwner'), `© ${data.copyright_year || new Date(data.uploaded_at * 1000).getFullYear()} ${data.copyright_owner}`],
    [t('rightsReg'), data.copyright_reg || t('rightsNoReg')],
    [t('certFile'), `${t(data.media_type === 'video' ? 'certMediaVideo' : 'certMediaImage')} · ${data.width} × ${data.height}`],
    [t('certFingerprint'), <code key="sha" className="cert-hash">{data.sha256}</code>],
    [t('certUploaded'), date(data.uploaded_at)],
    [t('certSubmitted'), date(data.submitted_at)],
    [t('certPublished'), data.published_at ? date(data.published_at) : t(`catalogStatus_${data.status}`)],
    ...(data.ai_use ? [[t('aiMaking'), t(`aiUse_${data.ai_use}`) + (data.ai_note ? ` · ${data.ai_note}` : '')] as [string, string]] : []),
    [t('rightsPermissions'), `${t('rightsDerivatives')}: ${t(data.allow_derivatives ? 'rightsAllowed' : 'rightsNotAllowed')} · ${t('rightsShowcase')}: ${t(data.allow_showcase ? 'rightsAllowed' : 'rightsNotAllowed')}`],
  ];
  return <main className="certificate-page">
    <div className="cert-toolbar"><button className="button primary" onClick={() => window.print()}><Printer size={16}/>{t('certPrint')}</button></div>
    <article className="certificate">
      <header><span className="cert-brand">Miowl ArtFrame<span className="brand-dot">.</span></span><span className="cert-no">{t('certNo')} {data.certificate_no}</span></header>
      <h1>{t('certTitle')}</h1>
      <p className="cert-lead">{t('certLead', {artist: data.artist})}</p>
      <div className="cert-body">
        {data.media_type === 'image' && <img className="cert-image" src={mediaUrl(data.image_url)} alt={data.title_en}/>}
        <dl>{rows.map(([k, v]) => <div key={k}><dt>{k}</dt><dd>{v}</dd></div>)}</dl>
      </div>
      {data.history.length > 0 && <><h2>{t('certHistory')}</h2>
        <ol className="cert-history">{data.history.map((h, i) => <li key={i}><time>{date(h.at)}</time><span>{t(`certEvent_${h.event}`)}</span></li>)}</ol></>}
      <footer><p>{t('certIssued', {date: date(data.issued_at)})}</p><p className="cert-disclaimer">{t('certDisclaimer')}</p></footer>
    </article>
  </main>;
}
