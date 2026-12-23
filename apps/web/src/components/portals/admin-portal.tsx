'use client';
/**
 * Website admin, in the content console. Sidebar groups: Dashboard · Content (review queue, art management, artists, royalties) ·
 * Store (orders, products) · Website (the buyer website's pages, theme, navigation and texts) · Accounts (users, workspaces) · Engagement (announcements, feedback) · System (settings, audit log).
 */
import {useCallback, useEffect, useState} from 'react';
import {useLocale, useTranslations} from 'next-intl';
import {Award, BadgeCheck, Building2, Coins, Globe2, Hourglass, CircleCheck, FileSignature, GalleryHorizontalEnd, PanelsTopLeft, Radar, Share2, CircleX, ClipboardCheck, ClipboardList, LayoutDashboard, Library, LifeBuoy, Megaphone, Package, Palette, ReceiptText, ScrollText, Settings, ShieldAlert, Store, Upload, UserPlus, Users, Wallet, Sparkles} from 'lucide-react';
import {api, errorKey, formatTime, setDisplayMoney} from '@/lib/api';
import {CategoryName} from '@/lib/categories';
import PortalShell, {readTab, writeTab} from './portal-shell';
import {Kpi, Notice, StatusBadge, useNotice, WorkMedia} from '../shell/ui';
import ArtManagement, {CatalogFilter} from './art-management';
import {UsersPanel} from './admin-users';
import {ArtistsPanel} from './admin-artists';
import {WorkspacesPanel} from './admin-workspaces';
import {AnnouncementsPanel, FeedbackInbox, SettingsPanel} from './admin-site';
import {AuditLog} from './admin-audit';
import {RoyaltiesPanel} from './admin-royalties';
import {OrdersPanel, ProductsPanel, TrialsPanel} from './admin-store';
import {BillingPanel} from './admin-billing';
import {SpacesPanel} from './admin-spaces';
import {AiStudioPanel} from './admin-ai-studio';
import {ArtistPoolPanel} from './admin-artist-pool';
import {NorthAmericaPanel} from './admin-north-america';
import WebsiteEditor from './website/editor';
import {MembersPanel} from './admin-members';
import {CollectionsPanel} from './admin-collections';
import {CampaignsPanel, SeoPanel} from './admin-growth';
import {AgreementPanel} from './admin-agreement';
import {EditionsPanel} from './admin-editions';
import {AiServicesPanel} from './admin-ai';

const TABS = ['overview', 'orders', 'billing', 'spaces', 'products', 'trials', 'north_america', 'website', 'campaigns', 'seo', 'members', 'users', 'workspaces', 'announcements', 'feedback',
  'reviews', 'catalog', 'collections', 'editions', 'artists', 'ai_studio', 'agreement', 'royalties', 'artist_pool', 'settings', 'ai', 'audit'] as const;
type TabKey = typeof TABS[number];
const ICONS = {overview: LayoutDashboard, reviews: ClipboardCheck, catalog: Library, artists: Palette, royalties: Wallet, orders: Package, billing: ReceiptText, spaces: Building2, products: Store, trials: ClipboardList, website: PanelsTopLeft, users: Users, workspaces: Building2, ai_studio: Sparkles,
  announcements: Megaphone, feedback: LifeBuoy, settings: Settings, audit: ScrollText, members: BadgeCheck, collections: GalleryHorizontalEnd, campaigns: Share2, seo: Radar, agreement: FileSignature, editions: Award, artist_pool: Coins, north_america: Globe2, ai: Sparkles};
const GROUPS: Partial<Record<TabKey, string>> = {orders: 'adminGroup_store', billing: 'adminGroup_store', spaces: 'adminGroup_store', products: 'adminGroup_store', trials: 'adminGroup_store', north_america: 'adminGroup_store', website: 'adminGroup_store',
  campaigns: 'adminGroup_growth', seo: 'adminGroup_growth',
  members: 'adminGroup_accounts', users: 'adminGroup_accounts', workspaces: 'adminGroup_accounts', announcements: 'adminGroup_accounts', feedback: 'adminGroup_accounts',
  reviews: 'adminGroup_content', catalog: 'adminGroup_content', collections: 'adminGroup_content', editions: 'adminGroup_content', artists: 'adminGroup_content', ai_studio: 'adminGroup_content', agreement: 'adminGroup_content', royalties: 'adminGroup_content', artist_pool: 'adminGroup_content',
  settings: 'adminGroup_system', ai: 'adminGroup_system', audit: 'adminGroup_system'};
type Trend = {day: string; signups: number; plays: number; submissions: number; pairings: number};
type Overview = {users: number; disabled_users: number; new_users_7d: number; workspaces: number; artists: number; suspended_artists: number;
  frames: number; frames_online: number; pending_reviews: number; catalog_works: number; open_feedback: number; live_announcements: number;
  failed_logins_24h: number; plays_7d: number; unpaid_royalties: number; new_orders: number; open_orders: number; trends: Trend[];
  members: number; members_expiring: number; pending_renewals: number; space_inquiries_new: number; ai_studio_active: number; collections: number; subscriptions: number; unsigned_artists: number; live_campaigns: number; pending_editions: number; editions_sold: number; works_leaving: number; north_america_interests: number};
type Review = {id: string; title_zh: string; title_en: string; category: string; image_url: string; color: string; creator: string; description: string;
  media_type: 'image' | 'video'; width: number; height: number; duration_seconds: number; created_at: number; submitted_at: number | null; reviewed_at: number | null;
  catalog_status: string; review_note: string; ai_use: string; ai_note: string; artist_name: string; artist_email: string; reviewed_by_email: string | null};

export default function AdminPortal() {
  const t = useTranslations();
  const [tab, setTabState] = useState<TabKey>('overview');
  // The console keeps the books: every amount in CNY, never converted.
  setDisplayMoney(null);
  const [overview, setOverview] = useState<Overview | null>(null);
  const [catalogFilter, setCatalogFilter] = useState<CatalogFilter>({});
  const [createUser, setCreateUser] = useState(false);
  const [notice, setNotice] = useNotice();
  useEffect(() => {const sync = () => setTabState(readTab(TABS, 'overview')); sync(); window.addEventListener('popstate', sync); return () => window.removeEventListener('popstate', sync);}, []);
  const setTab = useCallback((key: TabKey) => {setTabState(key); writeTab(key); window.scrollTo({top: 0});}, []);
  const loadOverview = useCallback(async () => {try {setOverview(await api<Overview>('/api/admin/overview'));} catch (e) {setNotice(errorKey(e));}}, [setNotice]);
  useEffect(() => {void loadOverview();}, [loadOverview, tab]);
  const openCatalog = (filter: CatalogFilter) => {setCatalogFilter(filter); setTab('catalog');};
  const counts: Partial<Record<TabKey, number | undefined>> = {reviews: overview?.pending_reviews, feedback: overview?.open_feedback, royalties: overview?.unpaid_royalties,
    orders: overview?.new_orders, members: overview?.pending_renewals, spaces: overview?.space_inquiries_new, ai_studio: overview?.ai_studio_active, editions: overview?.pending_editions,
    north_america: overview?.north_america_interests};
  const actions = tab === 'overview' ? <>
    <button className="button" onClick={() => openCatalog({})}><Upload size={16}/>{t('adminQuickUpload')}</button>
    <button className="button primary" onClick={() => {setCreateUser(true); setTab('users');}}><UserPlus size={16}/>{t('adminCreateUser')}</button>
  </> : undefined;
  return <PortalShell portal="admin" tabs={TABS.map(key => ({key, icon: ICONS[key], count: counts[key] || undefined, group: GROUPS[key]}))}
    active={tab} onTab={setTab} title={t(`adminTab_${tab}`)} subtitle={t(`adminIntro_${tab}`)} onRefresh={() => void loadOverview()} actions={actions}>
    <Notice notice={notice} onClose={() => setNotice('')}/>
    {tab === 'overview' && overview && <Dashboard data={overview} onTab={setTab} onCatalog={openCatalog}/>}
    {tab === 'reviews' && <ReviewQueue onNotice={setNotice} onChanged={loadOverview}/>}
    {tab === 'catalog' && <ArtManagement key={JSON.stringify(catalogFilter)} initial={catalogFilter} onNotice={setNotice} onChanged={loadOverview}/>}
    {tab === 'artists' && <ArtistsPanel onNotice={setNotice} onChanged={loadOverview} onWorks={name => openCatalog({source: 'artist', q: name})}/>}
    {tab === 'royalties' && <RoyaltiesPanel onNotice={setNotice} onSettings={() => setTab('settings')}/>}
    {tab === 'orders' && <OrdersPanel onNotice={setNotice} onChanged={loadOverview}/>}
    {tab === 'billing' && <BillingPanel onNotice={setNotice}/>}
    {tab === 'spaces' && <SpacesPanel onNotice={setNotice} onChanged={loadOverview}/>}
    {tab === 'ai_studio' && <AiStudioPanel onNotice={setNotice} onChanged={loadOverview}/>}
    {tab === 'artist_pool' && <ArtistPoolPanel onNotice={setNotice}/>}
    {tab === 'products' && <ProductsPanel onNotice={setNotice}/>}
    {tab === 'trials' && <TrialsPanel onNotice={setNotice}/>}
    {tab === 'north_america' && <NorthAmericaPanel onNotice={setNotice}/>}
    {tab === 'website' && <WebsiteEditor onNotice={setNotice}/>}
    {tab === 'users' && <UsersPanel onNotice={setNotice} createOpen={createUser} onCreateOpen={setCreateUser}/>}
    {tab === 'workspaces' && <WorkspacesPanel onNotice={setNotice}/>}
    {tab === 'announcements' && <AnnouncementsPanel onNotice={setNotice} onChanged={loadOverview}/>}
    {tab === 'feedback' && <FeedbackInbox onNotice={setNotice} onChanged={loadOverview}/>}
    {tab === 'settings' && <SettingsPanel onNotice={setNotice}/>}
    {tab === 'ai' && <AiServicesPanel onNotice={setNotice}/>}
    {tab === 'audit' && <AuditLog onNotice={setNotice}/>}
    {tab === 'members' && <MembersPanel pending={overview?.pending_renewals || 0} onNotice={setNotice} onChanged={loadOverview}/>}
    {tab === 'collections' && <CollectionsPanel onNotice={setNotice} onChanged={loadOverview}/>}
    {tab === 'campaigns' && <CampaignsPanel onNotice={setNotice} onChanged={loadOverview}/>}
    {tab === 'seo' && <SeoPanel onNotice={setNotice}/>}
    {tab === 'editions' && <EditionsPanel onNotice={setNotice} onChanged={loadOverview}/>}
    {tab === 'agreement' && <AgreementPanel onNotice={setNotice} onChanged={loadOverview}/>}
  </PortalShell>;
}

const SERIES = ['signups', 'pairings', 'plays', 'submissions'] as const;

function Dashboard({data, onTab, onCatalog}: {data: Overview; onTab: (key: TabKey) => void; onCatalog: (filter: CatalogFilter) => void}) {
  const t = useTranslations();
  const locale = useLocale();
  const [series, setSeries] = useState<typeof SERIES[number]>('signups');
  const todo = [
    data.new_orders > 0 && {key: 'orders', text: t('adminTodoOrders', {count: data.new_orders}), go: () => onTab('orders'), icon: Package},
    data.pending_renewals > 0 && {key: 'members', text: t('adminTodoRenewals', {count: data.pending_renewals}), go: () => onTab('members'), icon: BadgeCheck},
    data.pending_editions > 0 && {key: 'editions', text: t('adminTodoEditions', {count: data.pending_editions}), go: () => onTab('editions'), icon: Award},
    data.works_leaving > 0 && {key: 'leaving', text: t('adminTodoLeaving', {count: data.works_leaving}), go: () => onCatalog({state: 'published'}), icon: Hourglass},
    data.pending_reviews > 0 && {key: 'reviews', text: t('adminTodoReviews', {count: data.pending_reviews}), go: () => onTab('reviews'), icon: ClipboardCheck},
    data.open_feedback > 0 && {key: 'feedback', text: t('adminTodoFeedback', {count: data.open_feedback}), go: () => onTab('feedback'), icon: LifeBuoy},
    data.unpaid_royalties > 0 && {key: 'royalties', text: t('adminTodoRoyalties', {count: data.unpaid_royalties}), go: () => onTab('royalties'), icon: Wallet},
    data.failed_logins_24h > 20 && {key: 'logins', text: t('adminTodoLogins', {count: data.failed_logins_24h}), go: () => onTab('audit'), icon: ShieldAlert},
  ].filter(Boolean) as {key: string; text: string; go: () => void; icon: typeof ClipboardCheck}[];
  const max = Math.max(1, ...data.trends.map(d => d[series]));
  const total = data.trends.reduce((sum, d) => sum + d[series], 0);
  const day = (value: string) => new Date(value + 'T12:00:00').toLocaleDateString(locale === 'zh' ? 'zh-CN' : 'en-US', {month: 'numeric', day: 'numeric'});
  return <>
    <section className="todo-list" aria-label={t('adminTodoTitle')}>
      {todo.length ? todo.map(({key, text, go, icon: Icon}) => <button key={key} className="todo-item" onClick={go}><Icon size={18}/><span>{text}</span><strong>{t('adminTodoOpen')}</strong></button>)
        : <p className="todo-done"><CircleCheck size={18}/>{t('adminTodoNone')}</p>}
    </section>
    <h2 className="dash-group">{t('adminGroup_store')}</h2>
    <section className="kpi-grid">
      <Kpi label={t('adminOpenOrders')} value={data.open_orders} sub={data.new_orders ? t('adminNewOrders', {count: data.new_orders}) : undefined}
        tone={data.new_orders ? 'warn' : undefined} onClick={() => onTab('orders')}/>
      <Kpi label={t('adminLiveCampaigns')} value={data.live_campaigns} onClick={() => onTab('campaigns')}/>
      <Kpi label={t('adminUsers')} value={data.users} sub={t('adminNewUsers', {count: data.new_users_7d})} onClick={() => onTab('users')}/>
    </section>
    <h2 className="dash-group">{t('adminGroup_accounts')}</h2>
    <section className="kpi-grid">
      <Kpi label={t('adminMembers')} value={data.members} sub={data.members_expiring ? t('adminMembersExpiring', {count: data.members_expiring}) : undefined}
        tone={data.pending_renewals ? 'warn' : undefined} onClick={() => onTab('members')}/>
      <Kpi label={t('adminFrames')} value={data.frames} sub={t('adminFramesOnline', {count: data.frames_online})}/>
      <Kpi label={t('adminSubscriptions')} value={data.subscriptions} sub={t('adminCollectionsCount', {count: data.collections})} onClick={() => onTab('collections')}/>
      <Kpi label={t('adminOpenFeedback')} value={data.open_feedback} tone={data.open_feedback ? 'warn' : undefined} onClick={() => onTab('feedback')}/>
    </section>
    <h2 className="dash-group">{t('adminGroup_content')}</h2>
    <section className="kpi-grid">
      <Kpi label={t('adminPendingReviews')} value={data.pending_reviews} tone={data.pending_reviews ? 'warn' : undefined} onClick={() => onTab('reviews')}/>
      <Kpi label={t('adminCatalogWorks')} value={data.catalog_works} onClick={() => onCatalog({state: 'published'})}/>
      <Kpi label={t('adminArtists')} value={data.artists} sub={data.unsigned_artists ? t('adminUnsigned', {count: data.unsigned_artists}) : data.suspended_artists ? t('adminSuspendedCount', {count: data.suspended_artists}) : undefined}
        onClick={() => onTab(data.unsigned_artists ? 'agreement' : 'artists')}/>
      <Kpi label={t('adminPlays7d')} value={data.plays_7d}/>
    </section>
    <section className="panel trend-panel">
      <div className="section-heading"><div><h2>{t('adminTrendTitle')}</h2><p>{t('adminTrendTotal', {count: total})}</p></div>
        <div className="segmented">{SERIES.map(s => <button key={s} className={series === s ? 'selected' : ''} onClick={() => setSeries(s)}>{t(`adminTrend_${s}`)}</button>)}</div></div>
      <div className="trend-chart" role="img" aria-label={`${t(`adminTrend_${series}`)}: ${data.trends.map(d => `${day(d.day)} ${d[series]}`).join(', ')}`}>
        {data.trends.map(d => <div key={d.day} className="trend-col" title={`${day(d.day)} · ${d[series]}`}>
          <span className="trend-value">{d[series] || ''}</span>
          <span className="trend-track"><span className="trend-bar" style={{height: `${Math.max(d[series] ? 4 : 1, (d[series] / max) * 100)}%`}}/></span>
          <span className="trend-day">{day(d.day)}</span>
        </div>)}
      </div>
    </section>
  </>;
}

function ReviewQueue({onNotice, onChanged}: {onNotice: (k: string) => void; onChanged: () => Promise<void>}) {
  const t = useTranslations();
  const locale = useLocale();
  const [items, setItems] = useState<Review[] | null>(null);
  const [notes, setNotes] = useState<Record<string, string>>({});
  const [busy, setBusy] = useState(false);
  const load = useCallback(async () => {try {setItems(await api<Review[]>('/api/admin/reviews?status=pending'));} catch (e) {onNotice(errorKey(e));}}, [onNotice]);
  useEffect(() => {void load();}, [load]);
  async function decide(item: Review, decision: 'approve' | 'reject') {
    setBusy(true);
    try {
      await api(`/api/admin/reviews/${item.id}/decision`, {decision, note: notes[item.id] || ''});
      onNotice(decision === 'approve' ? 'adminApproved' : 'adminRejected'); await load(); await onChanged();
    } catch (e) {onNotice(errorKey(e));} finally {setBusy(false);}
  }
  if (!items) return <div className="empty"><p>{t('loading')}</p></div>;
  if (!items.length) return <div className="empty"><p>{t('adminQueueEmpty')}</p></div>;
  return <div className="review-list">{items.map(item => <article className="review-card" key={item.id}>
    <div className="review-media" style={{background: item.color + '18'}}><WorkMedia work={item}/></div>
    <div className="review-body">
      <div className="review-title"><h3>{locale === 'zh' ? item.title_zh : item.title_en}</h3><StatusBadge status={item.catalog_status}/></div>
      <p className="muted">{locale === 'zh' ? item.title_en : item.title_zh} · <CategoryName k={item.category}/> · {item.width}×{item.height}{item.media_type === 'video' ? ` · ${Math.round(item.duration_seconds)}s` : ''}</p>
      <dl className="meta-list">
        <dt>{t('adminArtist')}</dt><dd>{item.artist_name} <small>{item.artist_email}</small></dd>
        <dt>{t('adminSubmitted')}</dt><dd>{formatTime(locale, item.submitted_at)}</dd>
        {item.description && <><dt>{t('description')}</dt><dd>{item.description}</dd></>}
        <dt>{t('aiMaking')}</dt><dd>{item.ai_use ? <span className={`tag ${item.ai_use === 'none' ? 'tag-muted' : 'tag-ai'}`}>{t(`aiUse_${item.ai_use}`)}</span> : <span className="muted">{t('aiUndeclared')}</span>}
          {item.ai_note ? <small> {item.ai_note}</small> : null}</dd>
      </dl>
      <label className="field-label">{t('adminNote')}<textarea rows={2} maxLength={1000} value={notes[item.id] || ''} onChange={e => setNotes({...notes, [item.id]: e.target.value})} placeholder={t('adminNotePlaceholder')}/></label>
      <div className="card-actions">
        <button className="button primary" disabled={busy} onClick={() => void decide(item, 'approve')}><CircleCheck size={16}/>{t('adminApprove')}</button>
        <button className="button danger" disabled={busy || !(notes[item.id] || '').trim()} title={t('adminRejectNeedsNote')} onClick={() => void decide(item, 'reject')}><CircleX size={16}/>{t('adminReject')}</button>
      </div>
    </div>
  </article>)}</div>;
}
