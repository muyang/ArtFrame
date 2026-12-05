'use client';
import {useCallback, useEffect, useRef, useState} from 'react';
import {useLocale, useTranslations} from 'next-intl';
import Link from 'next/link';
import {Grid2X2, Images, Monitor, Sparkles, ShieldCheck, Search, Plus, Check, X, Send, Layers3, Wifi, SlidersHorizontal, ExternalLink, RefreshCw, GalleryVerticalEnd, LayoutDashboard, Map, CircleCheck, Clock3, Upload, Heart, ListPlus, CircleAlert,Columns3} from 'lucide-react';
import {api, Artwork, Device, Command, ScreenGroup, categories, errorKey} from '@/lib/api';
import {UploadDialog, ArtworkDialog} from './artwork-forms';
import PlaylistsPanel from './playlists-panel';
import DeviceFleet from './device-fleet';
import StudioPanel from './studio-panel';
import ScreenWalls from './screen-walls';
import MediaPreview from './media-preview';
import ScreenPreview from './screen-preview';
import CommercePanel from './commerce-panel';

type View = 'overview' | 'library' | 'devices' | 'playlists' | 'editor' | 'walls' | 'roadmap' | 'preview' | 'rights';
const views:View[]=['overview','library','devices','playlists','editor','walls','roadmap','preview','rights'];

export default function Dashboard() {
  const t = useTranslations();
  const locale = useLocale();
  const [view, setViewState] = useState<View>('overview');
  const [uploadOpen, setUploadOpen] = useState(false);
  const [detail, setDetail] = useState<Artwork|null>(null);
  const [studioArtwork, setStudioArtwork] = useState<Artwork|undefined>();
  const [sourceFilter, setSourceFilter] = useState('all');
  const [favoritesOnly, setFavoritesOnly] = useState(false);
  const [sort, setSort] = useState('curated');
  const [unsaved,setUnsaved]=useState(false);
  const [devices, setDevices] = useState<Device[]>([]);
  const [artworks, setArtworks] = useState<Artwork[]>([]);
  const [commands, setCommands] = useState<Command[]>([]);
  const [deviceId, setDeviceId] = useState('');
  const [groups, setGroups] = useState<ScreenGroup[]>([]);
  const [targetGroupId, setTargetGroupId] = useState('');
  const [groupFit, setGroupFit] = useState<'cover' | 'contain'>('cover');
  const [category, setCategory] = useState('all');
  const [query, setQuery] = useState('');
  const [selected, setSelected] = useState<string[]>([]);
  const [interval, setIntervalSeconds] = useState(30);
  const [matte, setMatte] = useState('gallery_white');
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const [busy, setBusy] = useState(false);
  const [pairCode, setPairCode] = useState('');
  const [pairName, setPairName] = useState('');
  const [pairError, setPairError] = useState('');
  const [updated, setUpdated] = useState<Date | null>(null);
  const dialog = useRef<HTMLDialogElement>(null);
  const refreshGeneration=useRef(0);
  const noticeError=!!notice&&!['pairSuccess','applied','sent','queued','saveSuccess','artworkSaved','playlistSaved','playlistDeleted','creationSaved','wallGroupSaved','wallSceneSaved','wallDeploymentCreated','wallDeleted','studioProjectSaved'].includes(notice);
  function setView(next:View){if(next===view)return;if(unsaved&&!window.confirm(t('discardChanges')))return;setUnsaved(false);setViewState(next);const url=new URL(window.location.href);url.searchParams.set('view',next);window.history.pushState({},'',url);}
  useEffect(()=>{const sync=()=>{const requested=new URLSearchParams(window.location.search).get('view') as View;setViewState(views.includes(requested)?requested:'overview');};sync();window.addEventListener('popstate',sync);return()=>window.removeEventListener('popstate',sync);},[]);
  useEffect(()=>{if(!unsaved)return;const guard=(event:BeforeUnloadEvent)=>{event.preventDefault();event.returnValue='';};window.addEventListener('beforeunload',guard);return()=>window.removeEventListener('beforeunload',guard);},[unsaved]);
  const refresh = useCallback(async () => {
    const generation=++refreshGeneration.current;
    try {
      const [d, a, c, screenGroups] = await Promise.all([api<Device[]>('/api/devices'), api<Artwork[]>('/api/artworks'), api<Command[]>('/api/commands'), api<ScreenGroup[]>('/api/screen-groups')]);
      if(generation!==refreshGeneration.current)return;
      setDevices(d); setArtworks(a); setCommands(c);
      setGroups(screenGroups);
      setTargetGroupId(previous => screenGroups.some(group => group.id === previous) ? previous : '');
      setDeviceId(previous => d.some(frame => frame.id === previous && frame.is_bound) ? previous : d.find(frame => frame.is_bound)?.id || '');
      setUpdated(new Date()); setError('');
    } catch {if(generation===refreshGeneration.current)setError('connectionError');}
    finally {if(generation===refreshGeneration.current)setLoading(false);}
  }, []);
  useEffect(() => {void refresh(); const timer = window.setInterval(() => void refresh(), 4000); return () => window.clearInterval(timer);}, [refresh]);
  useEffect(() => {if (!notice) return; const timer = window.setTimeout(() => setNotice(''), 6500); return () => window.clearTimeout(timer);}, [notice]);
  function message(key: string) {return t(t.has(key) ? key : 'requestError');}
  const bound = devices.filter(d => d.is_bound);
  const target = devices.find(d => d.id === deviceId);
  const targetGroup = groups.find(group => group.id === targetGroupId);
  const hasTarget = !!(target || targetGroup);
  const groupPlaylistHasVideo = !!targetGroup && artworks.some(art => selected.includes(art.id) && art.media_type === 'video');
  const filtered = artworks.filter(a => (category === 'all' || a.category === category) && (!favoritesOnly||a.is_favorite) && (sourceFilter==='all'||(sourceFilter==='personal'?a.source!=='demo':a.source==='demo')) && `${a.title_zh} ${a.title_en} ${a.creator}`.toLowerCase().includes(query.toLowerCase())).sort((a,b)=>sort==='newest'?b.created_at-a.created_at:sort==='title'?(locale==='zh'?a.title_zh:a.title_en).localeCompare(locale==='zh'?b.title_zh:b.title_en):0);
  const title = (art: Artwork) => locale === 'zh' ? art.title_zh : art.title_en;
  async function push(artworkId?: string) {
    if (!hasTarget || busy) return;
    setBusy(true);
    try {
      if (targetGroup) {
        await api(`/api/screen-groups/${targetGroup.id}/push`, {
          group_version: targetGroup.version, artwork_ids: artworkId ? [artworkId] : selected,
          interval_seconds: artworkId ? 30 : interval, fit: groupFit,
        });
        setNotice('wallDeploymentCreated');
      } else {
        const result = await api<{status: string}>(artworkId ? '/api/devices/push' : '/api/playlists/push', artworkId ? {device_id: deviceId, artwork_id: artworkId, matte_style: matte} : {device_id: deviceId, artwork_ids: selected, interval_seconds: interval, matte_style: matte});
        setNotice(result.status);
      }
      await refresh();
    } catch (e) {setNotice(e instanceof Error ? e.message : 'requestError');}
    finally {setBusy(false);}
  }
  async function pair(event: React.FormEvent) {
    event.preventDefault(); setBusy(true); setPairError('');
    try {
      await api('/api/devices/pair', {pair_code: pairCode, device_name: pairName.trim()});
      setPairCode(''); setPairName(''); dialog.current?.close(); setNotice('pairSuccess'); await refresh();
    } catch (e) {setPairError(e instanceof Error ? e.message : 'requestError');}
    finally {setBusy(false);}
  }
  const toggle = (id: string) => {if(!selected.includes(id)&&selected.length>=30){setNotice('playlistLimit');return;}setSelected(old => old.includes(id) ? old.filter(a => a !== id) : [...old, id]);};
  async function favorite(art:Artwork){try{const saved=await api<Artwork>(`/api/artworks/${art.id}`,{version:art.version,is_favorite:!art.is_favorite},'PATCH');setArtworks(old=>old.map(a=>a.id===saved.id?saved:a));}catch(error){setNotice(errorKey(error));void refresh();}}
  function artSaved(art:Artwork){setArtworks(old=>[art,...old.filter(a=>a.id!==art.id)]);setUploadOpen(false);setDetail(null);setNotice('artworkSaved');void refresh();}
  function createFromArt(art:Artwork){setStudioArtwork(art);setDetail(null);setView('editor');}

  return <div className="app-shell">
    <aside className="sidebar">
      <a className="brand" href={`/${locale}`}><GalleryVerticalEnd size={28} strokeWidth={1.6}/><span>ArtFrame<span className="brand-dot">.</span></span></a>
      <div className="workspace"><span className="workspace-icon">A</span><div><strong>{t('workspace')}</strong><small>{t('personal')}</small></div></div>
      <nav aria-label={t('workspace')}>
        {([{key:'overview',icon:LayoutDashboard}, {key:'library',icon:Images}, {key:'playlists',icon:Layers3}, {key:'devices',icon:Monitor},{key:'walls',icon:Columns3}] as const).map(({key,icon:Icon}) => <button key={key} className={`nav-item ${view === key ? 'active' : ''}`} onClick={() => setView(key)}><Icon size={19}/>{t(key)}{key==='devices' && <span className="nav-count">{devices.length}</span>}</button>)}
        <p className="nav-label">{t('studio')}</p>
        <button className={`nav-item ${view==='editor'?'active':''}`} onClick={() => setView('editor')}><Sparkles size={19}/>{t('editor')}</button>
        <button className={`nav-item ${view==='rights'?'active':''}`} onClick={() => setView('rights')}><ShieldCheck size={19}/>{t('rights')}</button>
        <button className={`nav-item ${view === 'roadmap' ? 'active' : ''}`} onClick={() => setView('roadmap')}><Map size={19}/>{t('roadmap')}</button>
      </nav>
      <div className="sidebar-bottom"><div className="mini-frame"><img src="/media/art_04.svg" alt=""/></div><strong>{t('scenes')}</strong><p>{t('home')} / {t('art')} / {t('business')}</p><span className="local-badge">{t('local')}</span></div>
    </aside>
    <div className="main-shell">
      <header className="topbar"><span className="breadcrumb">ArtFrame <span>/</span> <strong>{t(view)}</strong></span><div className="top-actions"><span className="live-label"><span className={`dot ${error?'off':''}`}/>{t('local')}</span><div className="language"><Link href={`/zh?view=${view}`} className={locale==='zh'?'chosen':''}>中文</Link><Link href={`/en?view=${view}`} className={locale==='en'?'chosen':''}>EN</Link></div><span className="avatar" aria-hidden="true">A</span></div></header>
      <nav className="mobile-nav" aria-label={t('workspace')}>{(['overview','library','playlists','devices','walls','editor','rights'] as const).map(key=><button key={key} className={view===key?'active':''} onClick={()=>setView(key)}>{t(key)}</button>)}</nav>
      <main>
        <div className="page-heading"><div><p className="eyebrow">YOUR SPACE, YOUR ART</p><h1>{view==='overview'?t('greeting'):t(view)}</h1><p className="muted">{view==='overview'?t('intro'):view==='roadmap'?t('roadmapIntro'):view==='preview'?t('previewSubtitle'):view==='rights'?t('billingSandboxHint'):t('featureBody')}</p></div><div className="heading-actions">{(view==='overview'||view==='library')&&<button className="button" onClick={()=>setUploadOpen(true)}><Upload size={17}/>{t('uploadArtwork')}</button>}<button className="button primary" onClick={() => {setPairError(''); dialog.current?.showModal();}}><Plus size={18}/>{t('pair')}</button></div></div>
        {error && <div className="error-banner" role="alert">{t(error)}<button className="button small" onClick={() => void refresh()}><RefreshCw size={15}/>{t('retry')}</button></div>}
        {view==='overview' && <>
          <section className="hero"><div className="hero-copy"><span className="eyebrow">{t('collection')}</span><h2>{t('heroTitle')}</h2><p>{t('heroBody')}</p><button className="button light" onClick={() => {setView('library'); setCategory('all');}}><Grid2X2 size={17}/>{t('explore')}</button></div><div className="hero-art"><div className="wall-shadow"/><div className="wood-frame"><div className="paper-mat"><img src="/media/art_04.svg" alt={locale==='zh'?'青绿山水样例':'Green landscape demo'}/></div></div><div className="art-label"><span>ARTFRAME STUDIO</span><small>{t('guofeng')} · {t('sample')}</small></div></div></section>
          <section className="stats" aria-label={t('overview')}>
            {[{label:'frames',value:bound.length,icon:Monitor,sub:`${devices.length} ${t('devices')}`},{label:'connected',value:devices.filter(d=>d.is_online).length,icon:Wifi,sub:updated?`${t('updated')} ${updated.toLocaleTimeString(locale==='zh'?'zh-CN':'en-US',{hour:'2-digit',minute:'2-digit'})}`:'—'},{label:'available',value:artworks.length,icon:Images,sub:t('demo')},{label:'queue',value:commands.filter(c=>['queued','sent'].includes(c.status)).length,icon:Layers3,sub:t('history')}].map(({label,value,icon:Icon,sub})=><article className="stat" key={label}><div><span>{t(label)}</span><strong>{value.toString().padStart(2,'0')}</strong><small>{sub}</small></div><span className="stat-icon"><Icon size={21} strokeWidth={1.6}/></span></article>)}
          </section>
        </>}
        {(view==='overview'||view==='library') && <section className="library-section">
          <div className="section-heading"><div><h2>{t('feature')}</h2><p>{t('featureBody')}</p></div><label className="search"><Search size={17}/><input value={query} onChange={e=>setQuery(e.target.value)} placeholder={t('search')} aria-label={t('search')}/></label></div>
          <div className="category-list" aria-label={t('filter')}>{categories.map(cat=><button key={cat} aria-pressed={category===cat} className={`category ${category===cat?'selected':''}`} onClick={()=>setCategory(cat)}>{t(cat)}</button>)}</div>
          <div className="library-tools"><div className="segmented"><button className={sourceFilter==='all'?'selected':''} onClick={()=>setSourceFilter('all')}>{t('allContent')}</button><button className={sourceFilter==='personal'?'selected':''} onClick={()=>setSourceFilter('personal')}>{t('myLibrary')}</button><button className={sourceFilter==='demo'?'selected':''} onClick={()=>setSourceFilter('demo')}>{t('demoCollection')}</button></div><button className={`favorite-filter ${favoritesOnly?'selected':''}`} aria-pressed={favoritesOnly} onClick={()=>setFavoritesOnly(old=>!old)}><Heart size={16}/>{t('favorites')}</button><label className="sort-field"><span className="visually-hidden">{t('sortBy')}</span><select value={sort} onChange={e=>setSort(e.target.value)}>{['curated','newest','title'].map(key=><option value={key} key={key}>{t(`sort_${key}`)}</option>)}</select></label><span className="result-count">{filtered.length} {t('total')}</span></div>
          <div className="target-bar">
            <div><Monitor size={18}/><label htmlFor="target">{t('previewPushTarget')}</label>
              <select id="target" value={targetGroup ? `group:${targetGroup.id}` : deviceId ? `device:${deviceId}` : ''} onChange={event => {
                const value = event.target.value;
                if (value.startsWith('group:')) setTargetGroupId(value.slice(6));
                else {setTargetGroupId(''); setDeviceId(value.slice(7));}
              }}>
                {!bound.length && !groups.length && <option value="">{t('noBound')}</option>}
                {bound.length > 0 && <optgroup label={t('previewSingleTarget')}>{bound.map(d => <option key={d.id} value={`device:${d.id}`}>{d.name} · {t(d.is_online ? 'online' : 'offline')}</option>)}</optgroup>}
                {groups.length > 0 && <optgroup label={t('wallGroups')}>{groups.map(group => <option key={group.id} value={`group:${group.id}`}>{group.name} · {group.rows} × {group.columns}</option>)}</optgroup>}
              </select>
            </div>
            {targetGroup ? <div><SlidersHorizontal size={17}/><label htmlFor="group-fit">{t('wallFit')}</label>
              <select id="group-fit" value={groupFit} onChange={event => setGroupFit(event.target.value === 'contain' ? 'contain' : 'cover')}>
                <option value="cover">{t('wallCover')}</option><option value="contain">{t('wallContain')}</option>
              </select>
            </div> : <div><SlidersHorizontal size={17}/><label htmlFor="matte">{t('matte')}</label><select id="matte" value={matte} onChange={e=>setMatte(e.target.value)}>{['gallery_white','gallery_black','none'].map(v=><option value={v} key={v}>{t(v)}</option>)}</select></div>}
          </div>
          {targetGroup && <p className="group-push-hint">{t(groupPlaylistHasVideo ? 'previewGroupImagePlaylist' : 'previewAutoSplitHint')}</p>}
          {loading ? <div className="empty">{t('loading')}</div> : !filtered.length ? <div className="empty"><p>{t('empty')}</p><button className="button" onClick={()=>{setCategory('all');setQuery('');setSourceFilter('all');setFavoritesOnly(false);}}>{t('resetFilters')}</button></div> : <div className="art-grid">{filtered.map(art=><article className={`art-card ${selected.includes(art.id)?'in-playlist':''}`} key={art.id}><div className="art-image" style={{background:art.color+'18'}}><button className="art-preview-button" onClick={()=>setDetail(art)} aria-label={`${t('artworkDetails')}: ${title(art)}`}><MediaPreview artwork={art}/></button><span className="demo-tag">{t(art.source==='demo'?'sample':art.source==='editor'?'studioOutput':'personalUpload')}</span><button className={`select-art ${selected.includes(art.id)?'checked':''}`} onClick={()=>toggle(art.id)} aria-label={`${t(selected.includes(art.id)?'remove':'add')}: ${title(art)}`} aria-pressed={selected.includes(art.id)}>{selected.includes(art.id)?<Check size={17}/>:<Plus size={17}/>}</button></div><div className="art-info"><span className="art-category">{t(art.category)}</span><button className={`favorite-button ${art.is_favorite?'selected':''}`} onClick={()=>void favorite(art)} aria-label={`${t('favorite')}: ${title(art)}`} aria-pressed={!!art.is_favorite}><Heart size={16} fill={art.is_favorite?'currentColor':'none'}/></button><button className="art-title-button" onClick={()=>setDetail(art)}><h3>{title(art)}</h3></button><p>{art.creator}</p><button className="push-button" disabled={!hasTarget||busy||!!targetGroup&&art.media_type==='video'} onClick={()=>void push(art.id)}><Send size={14}/>{t(targetGroup?'previewPushGroup':'push')}</button></div></article>)}</div>}
          <p className="catalog-note">{t('libraryHint')}</p>
          {!!selected.length&&<div className="playlist-bar"><span className="playlist-icon"><Layers3 size={20}/></span><div><strong>{t('playlist')}</strong><small>{selected.length} {t('total')}</small></div><div className="playlist-thumbs">{selected.slice(0,4).map(id=><img key={id} src={artworks.find(a=>a.id===id)?.image_url} alt=""/>)}</div><label>{t('interval')}<input type="number" min={10} max={3600} value={interval} onChange={e=>setIntervalSeconds(Number(e.target.value))}/></label><button className="text-button" onClick={()=>setSelected([])}>{t('clear')}</button><button className="button" onClick={()=>setView('playlists')}><ListPlus size={16}/>{t('arrangePlaylist')}</button><button className="button primary" disabled={!hasTarget||busy||groupPlaylistHasVideo||!Number.isInteger(interval)||interval<10||interval>3600} onClick={()=>void push()}><Send size={16}/>{t(busy?'sending':targetGroup?'previewPushGroupPlaylist':'sendPlaylist')}</button></div>}
        </section>}
        {view==='devices'&&<section><div className="section-heading"><h2>{t('frames')}</h2><Link className="button" href={`/${locale}?view=preview`} target="_blank" rel="noreferrer"><ExternalLink size={16}/>{t('openPlayer')}</Link></div><DeviceFleet devices={devices} onNotice={setNotice} onRefresh={()=>void refresh()} renderDevice={d=><DeviceCard key={`${d.id}-${d.is_bound}-${d.group_name}-${d.name}`} device={d} current={artworks.find(a=>a.id===d.current_artwork_id)} onSaved={()=>{setNotice('saveSuccess');void refresh();}} onError={setNotice}/>} /></section>}
        {view==='playlists'&&<PlaylistsPanel artworks={artworks} devices={devices} initialIds={selected} initialInterval={interval} initialMatte={matte} onBrowse={()=>setView('library')} onNotice={setNotice} onRefresh={()=>void refresh()} onDirty={setUnsaved}/>}
        {view==='editor'&&<StudioPanel key={studioArtwork?.id||'default'} artworks={artworks} devices={devices} initialArtwork={studioArtwork} onSaved={art=>{setArtworks(old=>[art,...old.filter(a=>a.id!==art.id)]);void refresh();}} onNotice={setNotice} onRefresh={()=>void refresh()} onDirty={setUnsaved}/>}
        {view==='preview'&&<ScreenPreview/>}
        {view==='rights'&&<CommercePanel devices={devices}/>}
        {view==='walls'&&<ScreenWalls artworks={artworks} devices={devices} selectedArtworkIds={selected} onUpload={()=>setUploadOpen(true)} onNotice={setNotice} onRefresh={()=>void refresh()} onDirty={setUnsaved}/>}
        {(view==='devices'||view==='overview')&&<section className="history-section"><div className="section-heading"><div><h2>{t('history')}</h2><p>{t('historyHint')}</p></div><Clock3 size={20}/></div>{!commands.length?<div className="history-empty">{t('noCommands')}</div>:<div className="history-table">{commands.slice(0,6).map(c=><div key={c.id} className="history-row"><Monitor size={18}/><strong>{devices.find(d=>d.id===c.device_id)?.name||c.device_id}</strong><code>{c.id.slice(0,8)}</code><time>{new Date(c.created_at*1000).toLocaleTimeString(locale==='zh'?'zh-CN':'en-US')}</time><span className={`status ${c.status}`}>{message(c.status)}</span></div>)}</div>}</section>}
        {view==='roadmap'&&<div className="roadmap-grid">{[1,2,3].map(i=><article key={i}><span className={`status ${i===1?'applied':''}`}>{t(i===1?'ready':i===2?'phase2Status':'phase3Status')}</span><div className="roadmap-icon">{i===1?<Monitor/>:i===2?<Sparkles/>:<ShieldCheck/>}</div><h2>{t(`phase${i}`)}</h2><p>{t(`phase${i}Body`)}</p></article>)}</div>}
        <footer className="page-footer"><span>ArtFrame<span className="brand-dot">.</span></span><p>{t('scope')}</p></footer>
      </main>
    </div>
    {notice&&<div className={`toast ${noticeError?'toast-error':''}`} role={noticeError?'alert':'status'}>{noticeError?<CircleAlert size={18}/>:<CircleCheck size={18}/>}<span>{message(notice)}</span><button onClick={()=>setNotice('')} aria-label={t('cancel')}><X size={17}/></button></div>}
    {uploadOpen&&<UploadDialog onClose={()=>setUploadOpen(false)} onSaved={artSaved}/>}
    {detail&&<ArtworkDialog art={detail} onClose={()=>setDetail(null)} onSaved={artSaved} onCreate={()=>createFromArt(detail)}/>}
    <dialog ref={dialog} className="pair-dialog" onClick={e=>{if(e.target===dialog.current)dialog.current.close();}}><form onSubmit={pair}><div className="modal-heading"><span className="modal-icon"><Monitor size={25}/></span><button type="button" className="icon-button" onClick={()=>dialog.current?.close()} aria-label={t('cancel')}><X size={20}/></button></div><h2>{t('pair')}</h2><p>{t('pairHint')}</p><a className="player-link" href="http://127.0.0.1:8080" target="_blank" rel="noreferrer">{t('openPlayer')} <ExternalLink size={14}/></a><label>{t('pairCode')}<input autoFocus required inputMode="numeric" pattern="[0-9]{6}" maxLength={6} value={pairCode} onChange={e=>setPairCode(e.target.value.replace(/\D/g,''))} placeholder="000000" className="code-input"/></label><label>{t('deviceName')}<input required maxLength={80} value={pairName} onChange={e=>setPairName(e.target.value)} placeholder={locale==='zh'?'例如：客厅画框':'e.g. Living room frame'}/></label>{pairError&&<p className="form-error" role="alert">{message(pairError)}</p>}<div className="modal-actions"><button className="button" type="button" onClick={()=>dialog.current?.close()}>{t('cancel')}</button><button className="button primary" disabled={busy||pairCode.length!==6||!pairName.trim()}>{t(busy?'sending':'confirmPair')}</button></div></form></dialog>
  </div>;
}

function DeviceCard({device:d,current,onSaved,onError}:{device:Device;current:Artwork|undefined;onSaved:()=>void;onError:(key:string)=>void}) {
  const t=useTranslations(); const locale=useLocale();
  const [name,setName]=useState(d.name), [group,setGroup]=useState(d.group_name), [busy,setBusy]=useState(false);
  async function save(e:React.FormEvent){e.preventDefault();setBusy(true);try{await api(`/api/devices/${d.id}`,{name,group_name:group},'PATCH');onSaved();}catch(e){onError(e instanceof Error?e.message:'requestError');}finally{setBusy(false);}}
  return <article className="device-card"><div className="device-preview">{current?<MediaPreview artwork={current}/>:<Monitor size={50} strokeWidth={1}/>}<span className={`status ${d.is_online?'applied':''}`}><span className={`dot ${d.is_online?'':'off'}`}/>{t(d.is_online?'online':'offline')}</span></div><div className="device-card-body"><h3>{d.name}</h3><p className="muted">{d.model} · {d.id}</p><dl><div><dt>{t('current')}</dt><dd>{current?(locale==='zh'?current.title_zh:current.title_en):t('waiting')}</dd></div><div><dt>{t('heartbeat')}</dt><dd>{d.last_seen?new Date(d.last_seen*1000).toLocaleTimeString(locale==='zh'?'zh-CN':'en-US'):'—'}</dd></div><div><dt>IP / Firmware</dt><dd>{d.lan_ip||'—'} / {d.firmware}</dd></div></dl>{d.is_bound?<form onSubmit={save}><label>{t('deviceName')}<input value={name} maxLength={80} required onChange={e=>setName(e.target.value)}/></label><label>{t('group')}<input value={group} maxLength={80} required onChange={e=>setGroup(e.target.value)}/></label><button className="button" disabled={busy||!name.trim()||!group.trim()}><Check size={16}/>{t('rename')}</button></form>:<span className="status">{t('unbound')}</span>}</div></article>;
}
