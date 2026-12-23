'use client';
/**
 * My frames (the member area, on the buyer website). Four places in the top navigation, each with its own pages as tabs:
 *   Home · Art library · Frames (frames, gallery wall, schedules) · Membership (membership, featured subscriptions, playlists).
 * Things a member needs now and then - orders and collected editions, sharing the home with family, the creative studio -
 * are in the account menu. Workspace data refreshes every few seconds; each page is its own component.
 */
import {useCallback, useEffect, useRef, useState} from 'react';
import {useLocale, useTranslations} from 'next-intl';
import {BadgeCheck, BellRing, CalendarClock, Columns3, Home, Images, Layers3, Monitor, Package, Plus, ShieldCheck, SlidersHorizontal, Sparkles, Truck, Upload, Users, RefreshCw, Building2} from 'lucide-react';
import {api, atLeast, Artwork, Command, Device, errorKey, ScreenGroup, setDisplayMoney} from '@/lib/api';
import {useSession} from '../auth-gate';
import SiteShell, {NavItem} from '../shell/site-shell';
import {Notice, useNotice} from '../shell/ui';
import {UploadDialog, ArtworkDialog} from '../artwork-forms';
import {WorkDialog} from './work-dialog';
import {Acquisition, CollectionRequests} from './collecting';
import PlaylistsPanel from '../playlists-panel';
import StudioPanel from '../studio-panel';
import ScreenWalls from '../screen-walls';
import ScreenPreview from '../screen-preview';
import CommercePanel from '../commerce-panel';
import SchedulesPanel from '../schedules-panel';
import TeamPanel from '../team-panel';
import {HomeView} from './home';
import {LibraryView, Tray} from './library';
import {FramesView, PairDialog} from './frames';
import {OrdersView} from './orders';
import {CollectionsView} from './collections';
import {MembershipDetail, MembershipView} from './membership';
import {FrameSettingsDialog} from './frame-settings';
import {Order, pick} from '../store/store-data';

type View = 'overview' | 'library' | 'collections' | 'playlists' | 'devices' | 'membership' | 'orders' | 'schedules' | 'walls' | 'editor' | 'rights' | 'team' | 'preview';
const VIEWS: View[] = ['overview', 'library', 'collections', 'playlists', 'devices', 'membership', 'orders', 'schedules', 'walls', 'editor', 'rights', 'team', 'preview'];
const REFRESH_MS = 4000;
// The four places of the top navigation and the pages inside each (the first is the place itself).
const SECTIONS: Partial<Record<View, View[]>> = {devices: ['devices', 'walls', 'schedules'], membership: ['membership', 'collections', 'playlists']};
const sectionOf = (view: View): View => (Object.keys(SECTIONS) as View[]).find(key => SECTIONS[key]!.includes(view)) ?? view;

export default function OwnerPortal() {
  const t = useTranslations();
  const locale = useLocale();
  const {me, status, reload} = useSession();
  const commerceOn = status.features.commerce_sandbox;
  const canAdmin = atLeast(me.role, 'admin');
  const simple = me.workspace?.experience === 'simple';
  const workspaceName = me.workspaces.find(w => w.id === me.workspace_id)?.name || t('workspace');
  // Amounts in the member's own currency (approximate, from the platform's reference rate); set before anything renders them.
  setDisplayMoney(me.money);

  const [view, setViewState] = useState<View>('overview');
  const [unsaved, setUnsaved] = useState(false);
  const [devices, setDevices] = useState<Device[]>([]);
  const [artworks, setArtworks] = useState<Artwork[]>([]);
  const [commands, setCommands] = useState<Command[]>([]);
  const [groups, setGroups] = useState<ScreenGroup[]>([]);
  const [orders, setOrders] = useState<Order[] | null>(null);
  const [editions, setEditions] = useState<{items: Acquisition[]; payment_note: {zh: string; en: string}; can_collect: boolean} | null>(null);
  const [membership, setMembership] = useState<MembershipDetail | null>(null);
  const [settingsFor, setSettingsFor] = useState<Device | null>(null);
  const [loading, setLoading] = useState(true), [error, setError] = useState('');
  const [notice, setNotice] = useNotice();
  const [tray, setTrayState] = useState<Tray>({selected: [], interval: 30, matte: 'gallery_white'});
  const [uploadOpen, setUploadOpen] = useState(false), [pairOpen, setPairOpen] = useState(false);
  const [detail, setDetail] = useState<Artwork | null>(null), [studioArtwork, setStudioArtwork] = useState<Artwork | undefined>();
  const generation = useRef(0);
  const setTray = (next: Partial<Tray>) => setTrayState(old => ({...old, ...next}));
  const confirmLeave = useCallback(() => !unsaved || window.confirm(t('discardChanges')), [unsaved, t]);

  // ---- navigation (?view= keeps links and the back button working)
  function setView(next: View) {
    if (next === view || !confirmLeave()) return;
    setUnsaved(false); setViewState(next);
    const url = new URL(window.location.href);
    url.searchParams.set('view', next);
    window.history.pushState({}, '', url);
    window.scrollTo({top: 0});
  }
  useEffect(() => {
    const sync = () => {
      const requested = new URLSearchParams(window.location.search).get('view') as View;
      setViewState(VIEWS.includes(requested) && (requested !== 'rights' || commerceOn) ? requested : 'overview');
    };
    sync();
    window.addEventListener('popstate', sync);
    return () => window.removeEventListener('popstate', sync);
  }, [commerceOn]);
  useEffect(() => {
    if (!unsaved) return;
    const guard = (event: BeforeUnloadEvent) => {event.preventDefault(); event.returnValue = '';};
    window.addEventListener('beforeunload', guard);
    return () => window.removeEventListener('beforeunload', guard);
  }, [unsaved]);

  // ---- data
  const refresh = useCallback(async () => {
    const current = ++generation.current;
    try {
      const [d, a, c, g] = await Promise.all([api<Device[]>('/api/devices'), api<Artwork[]>('/api/artworks'), api<Command[]>('/api/commands'), api<ScreenGroup[]>('/api/screen-groups')]);
      if (current !== generation.current) return;
      setDevices(d); setArtworks(a); setCommands(c); setGroups(g); setError('');
    } catch {if (current === generation.current) setError('connectionError');}
    finally {if (current === generation.current) setLoading(false);}
  }, []);
  useEffect(() => {void refresh(); const timer = window.setInterval(() => void refresh(), REFRESH_MS); return () => window.clearInterval(timer);}, [refresh]);
  // Orders from the website change rarely: load them on arrival and when the Orders page opens.
  const loadOrders = useCallback(async () => {try {setOrders(await api<Order[]>('/api/store/orders'));} catch {setOrders(old => old || []);}}, []);
  const loadEditions = useCallback(async () => {try {setEditions(await api('/api/editions'));} catch {setEditions(old => old || {items: [], payment_note: {zh: '', en: ''}, can_collect: false});}}, []);
  useEffect(() => {void loadOrders(); void loadEditions();}, [loadOrders, loadEditions, me.workspace_id]);
  useEffect(() => {if (view === 'orders') {void loadOrders(); void loadEditions();}}, [view, loadOrders, loadEditions]);
  const openRequests = (editions?.items || []).filter(e => e.status === 'pending');
  const openOrders = (orders || []).filter(o => o.status === 'new' || o.status === 'confirmed' || o.status === 'shipped');
  // Membership changes rarely (a frame is activated, a renewal is confirmed): load it on arrival and with the pages that show it.
  const loadMembership = useCallback(async () => {try {setMembership(await api<MembershipDetail>('/api/membership'));} catch {/* the summary of the session is shown */}}, []);
  useEffect(() => {if (view === 'overview' || view === 'membership' || view === 'library') void loadMembership();}, [view, loadMembership, me.workspace_id]);
  const member = membership ?? me.membership ?? null;
  const entitled = member ? member.entitled : true;
  const pendingRenewal = Boolean(membership?.renewals.some(r => r.status === 'pending'));

  async function favorite(art: Artwork) {
    try {
      const saved = await api<Artwork>(`/api/artworks/${art.id}`, {version: art.version, is_favorite: !art.is_favorite}, 'PATCH');
      setArtworks(old => old.map(a => a.id === saved.id ? saved : a));
    } catch (e) {setNotice(errorKey(e)); void refresh();}
  }
  function artSaved(art: Artwork) {
    setArtworks(old => [art, ...old.filter(a => a.id !== art.id)]);
    setUploadOpen(false); setDetail(null); setNotice('artworkSaved'); void refresh();
  }
  async function setUiMode(mode: 'simple' | 'full') {
    try {await api('/api/workspace/ui-mode', {ui_mode: mode}, 'PUT'); await reload();} catch (e) {setNotice(errorKey(e));}
  }
  async function switchWorkspace(id: string) {
    if (id === me.workspace_id || !confirmLeave()) return;
    try {
      await api('/api/auth/switch-workspace', {workspace_id: id});
      setUnsaved(false); setTray({selected: []}); await reload(); await refresh();
    } catch (e) {setNotice(errorKey(e));}
  }

  // ---- layout
  const item = (key: View, icon: NavItem<View>['icon'], count?: number, label?: string): NavItem<View> => ({key, icon, label: label ?? t(`nav_${key}`), count});
  // Four places. Everything else is a tab inside one of them, or sits in the account menu.
  const primary = [item('overview', Home), item('library', Images), item('devices', Monitor), item('membership', BadgeCheck)];
  const section = sectionOf(view);
  const tabItems: Partial<Record<View, NavItem<View>>> = {
    devices: item('devices', Monitor, undefined, t('tab_devices')), walls: item('walls', Columns3), schedules: item('schedules', CalendarClock),
    membership: item('membership', BadgeCheck, undefined, t('tab_membership')), collections: item('collections', BellRing), playlists: item('playlists', Layers3),
  };
  const tabs = (SECTIONS[section] || []).map(key => tabItems[key]!);
  // Now and then: orders and collected editions, sharing the home, and - when the home asked for all tools - the studio and the sandbox.
  const occasional: NavItem<View>[] = [item('orders', Package, (openOrders.length + openRequests.length) || undefined)];
  if (canAdmin) occasional.push(item('team', Users));
  if (!simple) occasional.push(item('editor', Sparkles), ...(commerceOn ? [item('rights', ShieldCheck)] : []));
  const heading: Record<View, [string, string]> = {
    overview: [t('homeGreeting', {name: me.user.name || me.user.email}), t('homeIntro', {workspace: workspaceName})],
    library: [t('nav_library'), t('featureBody')], playlists: [t('nav_playlists'), t('ownerIntro_playlists')], devices: [t('nav_devices'), t('ownerIntro_devices')],
    collections: [t('nav_collections'), t('ownerIntro_collections')], membership: [t('nav_membership'), t('ownerIntro_membership')],
    orders: [t('nav_orders'), t('ownerIntro_orders')],
    schedules: [t('nav_schedules'), t('ownerIntro_schedules')], walls: [t('nav_walls'), t('ownerIntro_walls')], editor: [t('nav_editor'), t('ownerIntro_editor')],
    rights: [t('nav_rights'), t('billingSandboxHint')], team: [t('nav_team'), t('teamIntro')], preview: [t('ownerLiveView'), t('previewSubtitle')],
  };
  const actions = <>
    {(view === 'overview' || view === 'library') && <button className="button" onClick={() => setUploadOpen(true)}><Upload size={17}/>{t('privateUploadButton')}</button>}
    {canAdmin && (view === 'overview' || view === 'devices') && <button className="button primary" onClick={() => setPairOpen(true)}><Plus size={18}/>{t('pair')}</button>}
  </>;
  const menu = (close: () => void) => <>
    {occasional.map(({key, label, icon: Icon, count}) => <button key={key} role="menuitem" className={`menu-item ${key === view ? 'current' : ''}`} onClick={() => {close(); setView(key);}}>
      <Icon size={17}/>{label}{count ? <span className="nav-count">{count}</span> : null}</button>)}
    {me.workspaces.length > 1 && <label className="menu-select"><Building2 size={17}/><span className="visually-hidden">{t('switchWorkspace')}</span>
      <select value={me.workspace_id || ''} onChange={e => {close(); void switchWorkspace(e.target.value);}}>{me.workspaces.map(w => <option key={w.id} value={w.id}>{w.name}</option>)}</select></label>}
    {me.workspaces.length <= 1 && <p className="menu-workspace"><Building2 size={15}/>{workspaceName} · {t(`role_${me.role}`)}</p>}
    {canAdmin && <button role="menuitem" className="menu-item" title={t(simple ? 'uiShowAllToolsHint' : 'uiSimpleViewHint')} onClick={() => {close(); void setUiMode(simple ? 'full' : 'simple');}}>
      <SlidersHorizontal size={17}/>{t(simple ? 'uiShowAllTools' : 'uiSimpleView')}</button>}
  </>;

  return <SiteShell portal="owner" items={primary} tabs={tabs} section={section} active={view} onNav={setView} title={heading[view][0]} subtitle={heading[view][1]}
    actions={actions} menu={menu} confirmLeave={confirmLeave}>
    {error && <div className="error-banner" role="alert">{t(error)}<button className="button small" onClick={() => void refresh()}><RefreshCw size={15}/>{t('retry')}</button></div>}
    {view === 'overview' && openOrders.slice(0, 2).map(o => <button key={o.id} className="order-callout" onClick={() => setView('orders')}>
      {o.status === 'shipped' ? <Truck size={18}/> : <Package size={18}/>}
      <span>{t(`orderCallout_${o.status}`, {product: pick(locale, o.product_name_zh, o.product_name_en), number: o.number})}{o.tracking ? ` · ${o.tracking}` : ''}</span>
      <strong>{t('mbOpen')}</strong></button>)}
    {view === 'overview' && <HomeView devices={devices} artworks={artworks} commands={commands} groups={groups} loading={loading} canAdmin={canAdmin}
      membership={member} space={me.space} pendingRenewal={pendingRenewal} onGo={setView} onPair={() => setPairOpen(true)} onDetail={setDetail} onSettings={setSettingsFor}/>}
    {view === 'library' && <LibraryView artworks={artworks} devices={devices} groups={groups} loading={loading} entitled={entitled} tray={tray} onTray={setTray}
      onDetail={setDetail} onFavorite={art => void favorite(art)} onArrange={() => setView('playlists')} onNotice={setNotice} onRefresh={refresh}
      onMembership={() => setView('membership')}/>}
    {view === 'collections' && <CollectionsView devices={devices} canEdit={atLeast(me.role, 'editor')} onNotice={setNotice} onRefresh={() => void refresh()}
      onMembership={() => setView('membership')}/>}
    {view === 'membership' && <MembershipView detail={membership} onChanged={loadMembership} onNotice={setNotice}/>}
    {view === 'devices' && <FramesView devices={devices} artworks={artworks} commands={commands} canAdmin={canAdmin} onNotice={setNotice} onRefresh={() => void refresh()}
      onSettings={setSettingsFor} onCollections={() => setView('collections')}/>}
    {view === 'playlists' && <PlaylistsPanel artworks={artworks} devices={devices} initialIds={tray.selected} initialInterval={tray.interval} initialMatte={tray.matte}
      onBrowse={() => setView('library')} onNotice={setNotice} onRefresh={() => void refresh()} onDirty={setUnsaved}/>}
    {view === 'schedules' && <SchedulesPanel devices={devices} onNotice={setNotice} onRefresh={() => void refresh()} onDirty={setUnsaved}/>}
    {view === 'walls' && <ScreenWalls artworks={artworks} devices={devices} selectedArtworkIds={tray.selected} onUpload={() => setUploadOpen(true)}
      onNotice={setNotice} onRefresh={() => void refresh()} onDirty={setUnsaved}/>}
    {view === 'editor' && <StudioPanel key={studioArtwork?.id || 'default'} artworks={artworks} devices={devices} initialArtwork={studioArtwork}
      onSaved={art => {setArtworks(old => [art, ...old.filter(a => a.id !== art.id)]); void refresh();}} onNotice={setNotice} onRefresh={() => void refresh()} onDirty={setUnsaved}/>}
    {view === 'rights' && commerceOn && <CommercePanel devices={devices}/>}
    {view === 'orders' && <>
      <CollectionRequests data={editions} onChanged={async () => {await loadEditions(); await refresh();}} onNotice={setNotice} onOpen={id => {const art = artworks.find(a => a.id === id); if (art) setDetail(art);}}/>
      <OrdersView orders={orders} onChanged={loadOrders} onNotice={setNotice} quiet={!!editions?.items.length}/>
    </>}
    {view === 'team' && <TeamPanel onNotice={setNotice}/>}
    {view === 'preview' && <ScreenPreview/>}
    <Notice notice={notice} onClose={() => setNotice('')}/>
    {uploadOpen && <UploadDialog onClose={() => setUploadOpen(false)} onSaved={artSaved}/>}
    {detail && (detail.editable
      ? <ArtworkDialog art={detail} onClose={() => setDetail(null)} onSaved={artSaved} onCreate={() => {setStudioArtwork(detail); setDetail(null); setView('editor');}}/>
      : <WorkDialog art={artworks.find(a => a.id === detail.id) || detail} devices={devices} canCollect={canAdmin} entitled={entitled} request={editions?.items.find(e => e.artwork_id === detail.id && e.status === 'pending')}
          paymentNote={editions?.payment_note} onClose={() => setDetail(null)} onChanged={async () => {await loadEditions(); await refresh();}} onNotice={setNotice}
          onOrders={() => {setDetail(null); setView('orders');}} onMembership={() => {setDetail(null); setView('membership');}}
          onCreate={simple ? undefined : () => {setStudioArtwork(detail); setDetail(null); setView('editor');}}/>)}
    {pairOpen && <PairDialog onClose={() => setPairOpen(false)} onPaired={() => {setNotice('pairSuccess'); void refresh(); void loadMembership(); void reload();}}/>}
    {settingsFor && <FrameSettingsDialog device={settingsFor} others={devices.filter(d => d.is_bound && d.id !== settingsFor.id)} onClose={() => setSettingsFor(null)}
      onSaved={() => {setSettingsFor(null); setNotice('fsSaved'); void refresh();}}/>}
  </SiteShell>;
}
