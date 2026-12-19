'use client';
/**
 * Growth in the console.
 *   CampaignsPanel - posts on the brand's own channels and paid ad placements. Each gets a tracked link (?ref=code);
 *                    visits, sign-ups and orders that came through it are counted against it.
 *   SeoPanel       - how search engines (SEO) and AI answer engines (GEO) see the buyer website: indexing, keywords,
 *                    verification codes, llms.txt, AI-crawler policy, the facts and questions the site states about itself.
 */
import {useCallback, useEffect, useState} from 'react';
import {useLocale, useTranslations} from 'next-intl';
import {ChevronRight, CircleAlert, CircleCheck, ExternalLink, Plus, Save, Trash2} from 'lucide-react';
import {api, errorKey, formatMoney} from '@/lib/api';
import {useSites} from '@/lib/site';
import {CopyField, Drawer, Kpi} from '../shell/ui';

// ---------------------------------------------------------------- campaigns

// Where a post or an ad runs, grouped the way a team plans: mainland China, international, everything else.
const PLATFORM_GROUPS = {
  china: ['xiaohongshu', 'douyin', 'wechat', 'weibo', 'bilibili', 'zhihu'],
  global: ['instagram', 'facebook', 'x', 'youtube', 'tiktok', 'pinterest', 'threads', 'linkedin', 'reddit'],
  other: ['search', 'email', 'other'],
} as const;
const PLATFORMS = [...PLATFORM_GROUPS.china, ...PLATFORM_GROUPS.global, ...PLATFORM_GROUPS.other] as const;
// The picture or video shape each platform shows best (a suggestion for whoever prepares the post).
const FORMATS: Partial<Record<typeof PLATFORMS[number], string>> = {
  xiaohongshu: '3:4 · 1242×1660', douyin: '9:16 · 1080×1920', wechat: '2.35:1 · 900×383', weibo: '16:9 · 1280×720', bilibili: '16:9 · 1920×1080', zhihu: '16:9 · 1280×720',
  instagram: '4:5 · 1080×1350 / Reels 9:16', facebook: '4:5 · 1080×1350 / link 1200×630', x: '16:9 · 1600×900', youtube: '16:9 · 1920×1080 / Shorts 9:16',
  tiktok: '9:16 · 1080×1920', pinterest: '2:3 · 1000×1500', threads: '4:5 · 1080×1350', linkedin: '1.91:1 · 1200×627', reddit: '4:3 · 1200×900',
};
const PlatformOptions = ({t}: {t: ReturnType<typeof useTranslations>}) => <>{(Object.keys(PLATFORM_GROUPS) as (keyof typeof PLATFORM_GROUPS)[]).map(group =>
  <optgroup key={group} label={t(`agGroup_${group}`)}>{PLATFORM_GROUPS[group].map(p => <option key={p} value={p}>{t(`agPlatform_${p}`)}</option>)}</optgroup>)}</>;
const STATUSES = ['planned', 'live', 'paused', 'ended'] as const;
type Campaign = {id: string; code: string; name: string; kind: 'post' | 'ad'; platform: typeof PLATFORMS[number]; status: typeof STATUSES[number]; landing: string; post_url: string;
  starts_at: number | null; ends_at: number | null; budget_cents: number; spend_cents: number; notes: string;
  visits: number; visits_7d: number; signups: number; orders: number; paid_orders: number; revenue_cents: number; cost_per_order_cents: number | null};
type Totals = Record<'visits' | 'signups' | 'orders' | 'paid_orders' | 'revenue_cents' | 'spend_cents' | 'budget_cents', number>;
type Campaigns = {items: Campaign[]; totals: Totals; organic_signups: number; trend: {day: string; visits: number}[]};
const STATUS_TAG: Record<Campaign['status'], string> = {planned: 'tag-muted', live: 'tag-approved', paused: 'tag-pending', ended: 'tag-muted'};
const dateInput = (seconds: number | null) => seconds ? new Date(seconds * 1000 - new Date().getTimezoneOffset() * 60000).toISOString().slice(0, 10) : '';
const dateValue = (value: string) => value ? new Date(value + 'T00:00:00').getTime() / 1000 : null;

function useStoreOrigin(siteUrl?: string) {
  const sites = useSites();
  return siteUrl || sites.store || (typeof window === 'undefined' ? '' : window.location.origin);
}

export function CampaignsPanel({onNotice, onChanged}: {onNotice: (k: string) => void; onChanged: () => Promise<void>}) {
  const t = useTranslations();
  const locale = useLocale();
  const [kind, setKind] = useState<'all' | 'post' | 'ad'>('all');
  const [platform, setPlatform] = useState<'all' | Campaign['platform']>('all');
  const [data, setData] = useState<Campaigns | null>(null);
  const [siteUrl, setSiteUrl] = useState('');
  const [editing, setEditing] = useState<Campaign | 'new' | null>(null);
  const load = useCallback(async () => {try {setData(await api<Campaigns>(`/api/admin/campaigns?kind=${kind}`));} catch (e) {onNotice(errorKey(e));}}, [kind, onNotice]);
  useEffect(() => {void load();}, [load]);
  useEffect(() => {api<{settings: {site_url: string}}>('/api/admin/seo').then(d => setSiteUrl(d.settings.site_url)).catch(() => undefined);}, []);
  const origin = useStoreOrigin(siteUrl);
  const money = (cents: number) => formatMoney(locale, cents);
  const day = (value: string) => new Date(value + 'T12:00:00').toLocaleDateString(locale === 'zh' ? 'zh-CN' : 'en-US', {month: 'numeric', day: 'numeric'});
  const max = Math.max(1, ...(data?.trend || []).map(d => d.visits));
  // Results per platform, best first: which channels are worth the next post or the next yuan.
  const byPlatform = Object.values((data?.items || []).reduce((sum, c) => {
    const row = sum[c.platform] ||= {platform: c.platform, count: 0, visits: 0, signups: 0, orders: 0, revenue_cents: 0, spend_cents: 0};
    row.count += 1; row.visits += c.visits; row.signups += c.signups; row.orders += c.orders; row.revenue_cents += c.revenue_cents; row.spend_cents += c.spend_cents;
    return sum;
  }, {} as Record<string, {platform: Campaign['platform']; count: number; visits: number; signups: number; orders: number; revenue_cents: number; spend_cents: number}>))
    .sort((a, b) => b.visits - a.visits || b.count - a.count);
  const top = Math.max(1, ...byPlatform.map(p => p.visits));
  const shown = (data?.items || []).filter(c => platform === 'all' || c.platform === platform);
  return <section>
    {data && <section className="kpi-grid">
      <Kpi label={t('agVisits')} value={data.totals.visits} sub={t('agVisitsSub')}/>
      <Kpi label={t('agSignups')} value={data.totals.signups} sub={t('agOrganic', {count: data.organic_signups})}/>
      <Kpi label={t('agOrders')} value={data.totals.orders} sub={t('agPaidOrders', {count: data.totals.paid_orders})}/>
      <Kpi label={t('agRevenue')} value={money(data.totals.revenue_cents)} sub={t('agRevenueSub')}/>
      <Kpi label={t('agSpend')} value={money(data.totals.spend_cents)} sub={data.totals.budget_cents ? t('agBudgetOf', {budget: money(data.totals.budget_cents)}) : undefined}/>
    </section>}
    {data && <section className="panel trend-panel">
      <div className="section-heading"><div><h2>{t('agTrendTitle')}</h2><p>{t('agTrendBody')}</p></div></div>
      <div className="trend-chart" role="img" aria-label={data.trend.map(d => `${day(d.day)} ${d.visits}`).join(', ')}>
        {data.trend.map(d => <div key={d.day} className="trend-col" title={`${day(d.day)} · ${d.visits}`}>
          <span className="trend-value">{d.visits || ''}</span>
          <span className="trend-track"><span className="trend-bar" style={{height: `${Math.max(d.visits ? 4 : 1, (d.visits / max) * 100)}%`}}/></span>
          <span className="trend-day">{day(d.day)}</span>
        </div>)}
      </div>
    </section>}
    {byPlatform.length > 1 && <section className="panel ag-platforms">
      <div className="section-heading"><div><h2>{t('agByPlatform')}</h2><p>{t('agByPlatformBody')}</p></div></div>
      <ul>{byPlatform.map(p => <li key={p.platform}>
        <button type="button" className={platform === p.platform ? 'selected' : ''} onClick={() => setPlatform(platform === p.platform ? 'all' : p.platform)}>
          <strong>{t(`agPlatform_${p.platform}`)}</strong><small>{t('agPlatformPosts', {count: p.count})}</small>
          <span className="aud-track"><span className="aud-fill" style={{width: `${p.visits / top * 100}%`}}/></span>
          <span className="ag-platform-numbers">{t('agPlatformLine', {visits: p.visits, signups: p.signups, orders: p.orders})}{p.spend_cents ? ` · ${money(p.spend_cents)}` : ''}</span>
        </button></li>)}</ul>
    </section>}
    <div className="toolbar">
      <div className="segmented">{(['all', 'post', 'ad'] as const).map(k => <button key={k} className={kind === k ? 'selected' : ''} onClick={() => setKind(k)}>{t(`agKind_${k}`)}</button>)}</div>
      <select value={platform} onChange={e => setPlatform(e.target.value as typeof platform)} aria-label={t('agPlatform')}>
        <option value="all">{t('agAllPlatforms')}</option><PlatformOptions t={t}/></select>
      <button className="button primary toolbar-end" onClick={() => setEditing('new')}><Plus size={16}/>{t('agNew')}</button>
    </div>
    <div className="list-table" style={{'--cols': 'minmax(200px,2fr) minmax(90px,.7fr) minmax(80px,.6fr) minmax(70px,.5fr) minmax(70px,.5fr) minmax(100px,.8fr) minmax(100px,.8fr) 18px'} as React.CSSProperties}>
      <div className="list-row head"><span>{t('agName')}</span><span>{t('earnStatusCol')}</span><span>{t('agVisits')}</span><span>{t('agSignups')}</span><span>{t('agOrders')}</span>
        <span>{t('agRevenue')}</span><span>{t('agSpend')}</span><span/></div>
      {!data ? <p className="list-empty">{t('loading')}</p> : shown.length === 0 ? <p className="list-empty">{t('agNone')}</p>
        : shown.map(c => <button key={c.id} className="list-row" onClick={() => setEditing(c)}>
          <span><strong>{c.name}</strong><small>{t(`agKind_${c.kind}`)} · {t(`agPlatform_${c.platform}`)} · ?ref={c.code}</small></span>
          <span><span className={`tag ${STATUS_TAG[c.status]}`}>{t(`agStatus_${c.status}`)}</span></span>
          <span className="num">{c.visits}<small>{t('ag7d', {count: c.visits_7d})}</small></span>
          <span className="num">{c.signups}</span>
          <span className="num">{c.orders}</span>
          <span className="num">{money(c.revenue_cents)}</span>
          <span className="num">{money(c.spend_cents)}{c.cost_per_order_cents != null && <small>{t('agPerOrder', {cost: money(c.cost_per_order_cents)})}</small>}</span>
          <ChevronRight size={16}/>
        </button>)}
    </div>
    {editing && <CampaignDrawer campaign={editing === 'new' ? null : editing} origin={origin} onClose={() => setEditing(null)} onNotice={onNotice}
      onSaved={async () => {setEditing(null); await load(); await onChanged();}}/>}
  </section>;
}

function CampaignDrawer({campaign: c, origin, onClose, onSaved, onNotice}: {campaign: Campaign | null; origin: string; onClose: () => void; onSaved: () => Promise<void>; onNotice: (k: string) => void}) {
  const t = useTranslations();
  const locale = useLocale();
  const [draft, setDraft] = useState({name: c?.name || '', kind: (c?.kind || 'post') as Campaign['kind'], platform: (c?.platform || 'xiaohongshu') as Campaign['platform'],
    status: (c?.status || 'planned') as Campaign['status'], landing: c?.landing || '/', post_url: c?.post_url || '', notes: c?.notes || '', code: ''});
  const [starts, setStarts] = useState(dateInput(c?.starts_at ?? null)), [ends, setEnds] = useState(dateInput(c?.ends_at ?? null));
  const [budget, setBudget] = useState(c ? (c.budget_cents / 100).toString() : ''), [spend, setSpend] = useState(c ? (c.spend_cents / 100).toString() : '');
  const [busy, setBusy] = useState(false), [error, setError] = useState('');
  const set = <K extends keyof typeof draft>(key: K, value: typeof draft[K]) => setDraft(old => ({...old, [key]: value}));
  const cents = (value: string) => Math.max(0, Math.round((Number(value) || 0) * 100));
  async function submit(event: React.FormEvent) {
    event.preventDefault();
    setBusy(true); setError('');
    try {
      const body = {...draft, starts_at: dateValue(starts), ends_at: dateValue(ends), budget_cents: cents(budget), spend_cents: cents(spend)};
      if (c) await api(`/api/admin/campaigns/${c.id}`, body, 'PUT'); else await api('/api/admin/campaigns', body);
      onNotice('agSaved'); await onSaved();
    } catch (e) {setError(errorKey(e));} finally {setBusy(false);}
  }
  async function remove() {
    if (!c || !window.confirm(t('agDeleteConfirm', {name: c.name}))) return;
    setBusy(true);
    try {await api(`/api/admin/campaigns/${c.id}`, {}, 'DELETE'); onNotice('agDeleted'); await onSaved();}
    catch (e) {setError(errorKey(e));} finally {setBusy(false);}
  }
  const link = c ? `${origin}/${locale}${c.landing === '/' ? '' : c.landing}?ref=${c.code}` : '';
  // The same link with UTM parameters, for teams that also read an analytics tool; ArtFrame itself only needs ?ref=.
  const utm = c ? `${link}&utm_source=${c.platform}&utm_medium=${c.kind === 'ad' ? 'paid' : 'social'}&utm_campaign=${c.code}` : '';
  const tip = `agTip_${draft.platform}`;
  return <Drawer title={c ? c.name : t('agNew')} subtitle={c ? `${t(`agKind_${c.kind}`)} · ${t(`agPlatform_${c.platform}`)}` : t('agNewHint')} onClose={onClose}
    footer={<div className="order-actions">
      <button className="button primary" form="campaign-form" disabled={busy}><Save size={16}/>{t('save')}</button>
      {c && <button className="button danger" disabled={busy} onClick={() => void remove()}><Trash2 size={16}/>{t('delete')}</button>}
    </div>}>
    {c && <div className="ag-link">
      <strong>{t('agLink')}</strong>
      <p className="help-text">{t('agLinkHelp')}</p>
      <CopyField value={link} label={t('agLink')}/>
      <p className="help-text">{t('agUtmHelp')}</p>
      <CopyField value={utm} label={t('agUtm')}/>
      <dl className="ag-results">
        <div><dt>{t('agVisits')}</dt><dd>{c.visits}</dd></div><div><dt>{t('agSignups')}</dt><dd>{c.signups}</dd></div>
        <div><dt>{t('agOrders')}</dt><dd>{c.orders}</dd></div><div><dt>{t('agRevenue')}</dt><dd>{formatMoney(locale, c.revenue_cents)}</dd></div>
      </dl>
    </div>}
    <form id="campaign-form" className="product-form" onSubmit={submit}>
      <div className="form-grid">
        <label className="field-label wide">{t('agName')}<input required maxLength={100} value={draft.name} onChange={e => set('name', e.target.value)} placeholder={t('agNameHint')}/></label>
        <label className="field-label">{t('agKind')}<select value={draft.kind} onChange={e => set('kind', e.target.value as Campaign['kind'])}>
          <option value="post">{t('agKind_post')}</option><option value="ad">{t('agKind_ad')}</option></select></label>
        <label className="field-label">{t('agPlatform')}<select value={draft.platform} onChange={e => set('platform', e.target.value as Campaign['platform'])}>
          <PlatformOptions t={t}/></select></label>
        {(FORMATS[draft.platform] || t.has(tip)) && <p className="ag-tip wide">
          {FORMATS[draft.platform] && <span><strong>{t('agFormat')}</strong> {FORMATS[draft.platform]}</span>}
          {t.has(tip) && <span>{t(tip)}</span>}</p>}
        <label className="field-label">{t('earnStatusCol')}<select value={draft.status} onChange={e => set('status', e.target.value as Campaign['status'])}>
          {STATUSES.map(s => <option key={s} value={s}>{t(`agStatus_${s}`)}</option>)}</select></label>
        <label className="field-label">{t('agLanding')}<input maxLength={121} value={draft.landing} onChange={e => set('landing', e.target.value)} placeholder="/frames"/></label>
        {!c && <label className="field-label wide">{t('agCode')}<input maxLength={32} value={draft.code} onChange={e => set('code', e.target.value.toLowerCase())} placeholder="xhs-spring"/>
          <small className="muted">{t('agCodeHint')}</small></label>}
        <label className="field-label wide">{t('agPostUrl')}<input maxLength={400} value={draft.post_url} onChange={e => set('post_url', e.target.value)} placeholder="https://"/></label>
        <label className="field-label">{t('agStarts')}<input type="date" value={starts} onChange={e => setStarts(e.target.value)}/></label>
        <label className="field-label">{t('agEnds')}<input type="date" value={ends} onChange={e => setEnds(e.target.value)}/></label>
        <label className="field-label">{t('agBudget')}<span className="rate-input"><span>¥</span><input inputMode="decimal" value={budget} onChange={e => setBudget(e.target.value)} placeholder="0"/></span></label>
        <label className="field-label">{t('agSpendField')}<span className="rate-input"><span>¥</span><input inputMode="decimal" value={spend} onChange={e => setSpend(e.target.value)} placeholder="0"/></span></label>
        <label className="field-label wide">{t('agNotes')}<textarea rows={3} maxLength={1000} value={draft.notes} onChange={e => set('notes', e.target.value)}/></label>
      </div>
      {error && <p className="form-error" role="alert">{t(t.has(error) ? error : 'requestError')}</p>}
    </form>
  </Drawer>;
}

// ---------------------------------------------------------------- SEO & GEO

type QA = {q_zh: string; a_zh: string; q_en: string; a_en: string};
type Seo = {site_url: string; indexing: boolean; keywords_zh: string; keywords_en: string; og_image: string; verification: {google: string; bing: string; baidu: string};
  ai_crawlers: 'allow' | 'disallow'; llms_txt: boolean; organization: {name: string; legal_name: string; founded: string; region: string; same_as: string[]};
  facts_zh: string; facts_en: string; qa: QA[]};

export function SeoPanel({onNotice}: {onNotice: (k: string) => void}) {
  const t = useTranslations();
  const [seo, setSeo] = useState<Seo | null>(null);
  const [links, setLinks] = useState(''), [busy, setBusy] = useState(false), [dirty, setDirty] = useState(false);
  const apply = useCallback((s: Seo) => {setSeo(s); setLinks(s.organization.same_as.join('\n')); setDirty(false);}, []);
  useEffect(() => {api<{settings: Seo}>('/api/admin/seo').then(d => apply(d.settings)).catch(e => onNotice(errorKey(e)));}, [apply, onNotice]);
  const origin = useStoreOrigin(seo?.site_url);
  if (!seo) return <div className="empty"><p>{t('loading')}</p></div>;
  const set = <K extends keyof Seo>(key: K, value: Seo[K]) => {setSeo(old => old && {...old, [key]: value}); setDirty(true);};
  const org = (key: keyof Seo['organization'], value: string) => set('organization', {...seo.organization, [key]: value});
  const qa = (index: number, key: keyof QA, value: string) => set('qa', seo.qa.map((item, i) => i === index ? {...item, [key]: value} : item));
  async function save(event: React.FormEvent) {
    event.preventDefault();
    setBusy(true);
    try {
      if (!seo) return;
      const body = {...seo, organization: {...seo.organization, same_as: links.split('\n').map(l => l.trim()).filter(Boolean)}};
      apply((await api<{settings: Seo}>('/api/admin/seo', body, 'PUT')).settings); onNotice('asSaved');
    } catch (e) {onNotice(errorKey(e));} finally {setBusy(false);}
  }
  const checks: {key: string; ok: boolean}[] = [
    {key: 'site', ok: /^https:\/\//.test(seo.site_url)},
    {key: 'indexing', ok: seo.indexing},
    {key: 'keywords', ok: !!seo.keywords_zh && !!seo.keywords_en},
    {key: 'verify', ok: Object.values(seo.verification).some(Boolean)},
    {key: 'ai', ok: seo.ai_crawlers === 'allow' && seo.llms_txt},
    {key: 'facts', ok: seo.facts_zh.length > 40 && seo.facts_en.length > 40},
    {key: 'qa', ok: seo.qa.length >= 3},
    {key: 'accounts', ok: seo.organization.same_as.length > 0 || links.trim() !== ''},
  ];
  const done = checks.filter(c => c.ok).length;
  return <form className="as-layout" onSubmit={save}>
    <div className="as-main">
      <section className="panel as-section">
        <h2>{t('asSearchTitle')}</h2><p className="muted">{t('asSearchBody')}</p>
        <label className="field-label">{t('asSiteUrl')}<input maxLength={220} value={seo.site_url} onChange={e => set('site_url', e.target.value)} placeholder="https://www.example.com"/>
          <small className="muted">{t('asSiteUrlHint')}</small></label>
        <label className="switch"><input type="checkbox" checked={seo.indexing} onChange={e => set('indexing', e.target.checked)}/><span>{t('asIndexing')}</span></label>
        <div className="form-grid">
          <label className="field-label">{t('asKeywordsZh')}<input maxLength={300} value={seo.keywords_zh} onChange={e => set('keywords_zh', e.target.value)} placeholder="数字画框，艺术画屏，电子相框"/></label>
          <label className="field-label">{t('asKeywordsEn')}<input maxLength={300} value={seo.keywords_en} onChange={e => set('keywords_en', e.target.value)} placeholder="digital art frame, art display"/></label>
        </div>
        <label className="field-label">{t('asShareImage')}<input maxLength={420} value={seo.og_image} onChange={e => set('og_image', e.target.value)} placeholder="https://…/share.jpg"/>
          <small className="muted">{t('asShareImageHint')}</small></label>
        <div className="form-grid as-three">
          {(['google', 'bing', 'baidu'] as const).map(k => <label className="field-label" key={k}>{t(`asVerify_${k}`)}
            <input maxLength={120} value={seo.verification[k]} onChange={e => set('verification', {...seo.verification, [k]: e.target.value})}/></label>)}
        </div>
        <p className="help-text">{t('asVerifyHint')}</p>
      </section>
      <section className="panel as-section">
        <h2>{t('asAiTitle')}</h2><p className="muted">{t('asAiBody')}</p>
        <label className="switch"><input type="checkbox" checked={seo.ai_crawlers === 'allow'} onChange={e => set('ai_crawlers', e.target.checked ? 'allow' : 'disallow')}/><span>{t('asAiCrawlers')}</span></label>
        <label className="switch"><input type="checkbox" checked={seo.llms_txt} onChange={e => set('llms_txt', e.target.checked)}/><span>{t('asLlms')}</span></label>
        <div className="form-grid">
          <label className="field-label">{t('asOrgName')}<input maxLength={80} value={seo.organization.name} onChange={e => org('name', e.target.value)}/></label>
          <label className="field-label">{t('asOrgLegal')}<input maxLength={120} value={seo.organization.legal_name} onChange={e => org('legal_name', e.target.value)}/></label>
          <label className="field-label">{t('asOrgFounded')}<input maxLength={10} value={seo.organization.founded} onChange={e => org('founded', e.target.value)} placeholder="2025"/></label>
          <label className="field-label">{t('asOrgRegion')}<input maxLength={80} value={seo.organization.region} onChange={e => org('region', e.target.value)}/></label>
        </div>
        <label className="field-label">{t('asAccounts')}<textarea rows={3} value={links} onChange={e => {setLinks(e.target.value); setDirty(true);}} placeholder="https://www.xiaohongshu.com/user/profile/…"/>
          <small className="muted">{t('asAccountsHint')}</small></label>
        <div className="form-grid">
          <label className="field-label">{t('asFactsZh')}<textarea rows={6} maxLength={3000} value={seo.facts_zh} onChange={e => set('facts_zh', e.target.value)}/></label>
          <label className="field-label">{t('asFactsEn')}<textarea rows={6} maxLength={3000} value={seo.facts_en} onChange={e => set('facts_en', e.target.value)}/></label>
        </div>
        <p className="help-text">{t('asFactsHint')}</p>
        <h3 className="drawer-subhead">{t('asQaTitle')}</h3>
        <p className="help-text">{t('asQaHint')}</p>
        {seo.qa.map((item, i) => <div className="as-qa" key={i}>
          <div className="form-grid">
            <label className="field-label">{t('asQzh')}<input maxLength={200} value={item.q_zh} onChange={e => qa(i, 'q_zh', e.target.value)}/></label>
            <label className="field-label">{t('asQen')}<input maxLength={200} value={item.q_en} onChange={e => qa(i, 'q_en', e.target.value)}/></label>
            <label className="field-label">{t('asAzh')}<textarea rows={3} maxLength={1200} value={item.a_zh} onChange={e => qa(i, 'a_zh', e.target.value)}/></label>
            <label className="field-label">{t('asAen')}<textarea rows={3} maxLength={1200} value={item.a_en} onChange={e => qa(i, 'a_en', e.target.value)}/></label>
          </div>
          <button type="button" className="text-button" onClick={() => set('qa', seo.qa.filter((_, n) => n !== i))}><Trash2 size={14}/>{t('delete')}</button>
        </div>)}
        {seo.qa.length < 20 && <button type="button" className="button" onClick={() => set('qa', [...seo.qa, {q_zh: '', a_zh: '', q_en: '', a_en: ''}])}><Plus size={15}/>{t('asQaAdd')}</button>}
      </section>
    </div>
    <aside className="as-side">
      <section className="panel">
        <h2>{t('asHealth', {done, total: checks.length})}</h2>
        <ul className="as-checks">{checks.map(c => <li key={c.key} className={c.ok ? 'ok' : ''}>{c.ok ? <CircleCheck size={16}/> : <CircleAlert size={16}/>}<span>{t(`asCheck_${c.key}`)}</span></li>)}</ul>
        <button className="button primary" disabled={busy || !dirty}><Save size={16}/>{t('save')}</button>
      </section>
      <section className="panel">
        <h2>{t('asFiles')}</h2><p className="help-text">{t('asFilesBody')}</p>
        <ul className="as-files">{['/sitemap.xml', '/robots.txt', '/llms.txt'].map(path => <li key={path}><a href={origin + path} target="_blank" rel="noreferrer">{path}<ExternalLink size={13}/></a></li>)}</ul>
      </section>
    </aside>
  </form>;
}
