'use client';
/**
 * Art library: search and filters, the push target (a frame or a screen wall), the artwork grid and the playlist tray.
 * Works of every shape are listed: a work that has another shape than the frame is shown whole on a mat, or cropped a
 * little when its artist allows it. Each card says how the work sits on the chosen frame, and "Shape" narrows the list
 * to the works that fit it or to one format.
 */
import {useEffect, useState} from 'react';
import {useLocale, useTranslations} from 'next-intl';
import {Award, Check, Heart, Hourglass, Layers3, ListPlus, Lock, Monitor, Plus, Search, Send, SlidersHorizontal} from 'lucide-react';
import {api, Artwork, Device, fitOf, mediaUrl, screenRatio, ScreenGroup} from '@/lib/api';
import {useCategories} from '@/lib/categories';
import {formatDay, Framed} from '../shell/gallery';
import {formatOf} from './work-dialog';

export const PLAYLIST_LIMIT = 30;
type Source = 'all' | 'artists' | 'collected' | 'personal' | 'demo';
const SOURCE_LABEL: Record<Source, string> = {all: 'allContent', artists: 'libArtists', collected: 'libCollected', personal: 'myLibrary', demo: 'demoCollection'};
const SHAPES = ['all', 'target', '16:9', '4:3', '3:2', '1:1'] as const;
type Shape = typeof SHAPES[number];

export type Tray = {selected: string[]; interval: number; matte: string};

export function LibraryView({artworks, devices, groups, loading, entitled, tray, onTray, onDetail, onFavorite, onArrange, onNotice, onRefresh, onMembership}: {
  artworks: Artwork[]; devices: Device[]; groups: ScreenGroup[]; loading: boolean; entitled: boolean; onMembership: () => void;
  tray: Tray; onTray: (next: Partial<Tray>) => void; onDetail: (art: Artwork) => void; onFavorite: (art: Artwork) => void;
  onArrange: () => void; onNotice: (key: string) => void; onRefresh: () => Promise<void>;
}) {
  const t = useTranslations();
  const locale = useLocale();
  const cat = useCategories();
  const [category, setCategory] = useState('all'), [query, setQuery] = useState('');
  const [source, setSource] = useState<Source>('all'), [favoritesOnly, setFavoritesOnly] = useState(false), [sort, setSort] = useState('curated');
  const [deviceId, setDeviceId] = useState(''), [groupId, setGroupId] = useState(''), [fit, setFit] = useState<'cover' | 'contain'>('cover');
  const [busy, setBusy] = useState(false), [shape, setShape] = useState<Shape>('all');
  const bound = devices.filter(d => d.is_bound);
  // Keep the push target valid as frames come and go.
  const boundKey = bound.map(d => d.id).join(',');
  useEffect(() => {
    const ids = boundKey ? boundKey.split(',') : [];
    setDeviceId(previous => ids.includes(previous) ? previous : ids[0] || '');
  }, [boundKey]);
  useEffect(() => {setGroupId(previous => groups.some(g => g.id === previous) ? previous : '');}, [groups]);
  const group = groups.find(g => g.id === groupId);
  const hasTarget = !!(group || bound.some(d => d.id === deviceId));
  // How each work sits on the frame the push goes to (a wall cuts one picture across its screens: no single shape).
  const target = group ? undefined : bound.find(d => d.id === deviceId);
  const fitOn = (art: Artwork) => target && art.media_type === 'image' ? fitOf(art, screenRatio(target.aspect, target.orientation), target.settings?.fit) : null;
  const {selected, interval, matte} = tray;
  const trayHasVideo = !!group && artworks.some(a => selected.includes(a.id) && a.media_type === 'video');
  const title = (art: Artwork) => locale === 'zh' ? art.title_zh : art.title_en;
  const needle = query.toLowerCase();
  const shown = artworks.filter(a => (category === 'all' || a.category === category) && (!favoritesOnly || a.is_favorite)
    && (source === 'all' || (source === 'artists' ? !!a.premium : source === 'collected' ? !!a.collected : source === 'demo' ? a.source === 'demo' : a.source !== 'demo' && !a.premium))
    && (shape === 'all' || (shape === 'target' ? fitOn(a) !== 'mat' : formatOf(a.width, a.height) === shape))
    && `${a.title_zh} ${a.title_en} ${a.creator}`.toLowerCase().includes(needle))
    .sort((a, b) => sort === 'newest' ? b.created_at - a.created_at : sort === 'title' ? title(a).localeCompare(title(b)) : 0);
  const toggle = (id: string) => {
    if (!selected.includes(id) && selected.length >= PLAYLIST_LIMIT) {onNotice('playlistLimit'); return;}
    onTray({selected: selected.includes(id) ? selected.filter(a => a !== id) : [...selected, id]});
  };
  const reset = () => {setCategory('all'); setQuery(''); setSource('all'); setFavoritesOnly(false); setShape('all');};
  async function push(artworkId?: string) {
    if (!hasTarget || busy) return;
    setBusy(true);
    try {
      if (group) {
        await api(`/api/screen-groups/${group.id}/push`, {group_version: group.version, artwork_ids: artworkId ? [artworkId] : selected,
          interval_seconds: artworkId ? 30 : interval, fit});
        onNotice('wallDeploymentCreated');
      } else {
        const result = await api<{status: string}>(artworkId ? '/api/devices/push' : '/api/playlists/push', artworkId
          ? {device_id: deviceId, artwork_id: artworkId, matte_style: matte}
          : {device_id: deviceId, artwork_ids: selected, interval_seconds: interval, matte_style: matte});
        onNotice(result.status);
      }
      await onRefresh();
    } catch (e) {onNotice(e instanceof Error ? e.message : 'requestError');}
    finally {setBusy(false);}
  }
  const intervalValid = Number.isInteger(interval) && interval >= 10 && interval <= 3600;
  return <section className="library-section">
    <div className="library-filters">
      <label className="search"><Search size={17}/><input value={query} onChange={e => setQuery(e.target.value)} placeholder={t('search')} aria-label={t('search')}/></label>
      <div className="category-list" aria-label={t('filter')}>{['all', ...cat.keys].map(c => <button key={c} aria-pressed={category === c} className={`category ${category === c ? 'selected' : ''}`} onClick={() => setCategory(c)}>{cat.name(c)}</button>)}</div>
      <div className="library-tools">
        <div className="segmented">{(['all', 'artists', 'collected', 'personal', 'demo'] as const).filter(s => s !== 'collected' || artworks.some(a => a.collected)).map(s => <button key={s} className={source === s ? 'selected' : ''} onClick={() => setSource(s)}>
          {t(SOURCE_LABEL[s])}</button>)}</div>
        <button className={`favorite-filter ${favoritesOnly ? 'selected' : ''}`} aria-pressed={favoritesOnly} onClick={() => setFavoritesOnly(o => !o)}><Heart size={16}/>{t('favorites')}</button>
        <label className="sort-field"><span className="visually-hidden">{t('libShape')}</span><select value={shape} onChange={e => setShape(e.target.value as Shape)}>
          {SHAPES.filter(key => key !== 'target' || target).map(key => <option value={key} key={key}>
            {key === 'all' ? t('libShapeAll') : key === 'target' ? t('libShapeTarget', {name: target?.name || ''}) : key}</option>)}</select></label>
        <label className="sort-field"><span className="visually-hidden">{t('sortBy')}</span><select value={sort} onChange={e => setSort(e.target.value)}>
          {['curated', 'newest', 'title'].map(key => <option value={key} key={key}>{t(`sort_${key}`)}</option>)}</select></label>
        <span className="result-count">{shown.length} {t('total')}</span>
      </div>
    </div>
    <div className="target-bar">
      <div><Monitor size={18}/><label htmlFor="target">{t('previewPushTarget')}</label>
        <select id="target" value={group ? `group:${group.id}` : deviceId ? `device:${deviceId}` : ''} onChange={e => {
          const value = e.target.value;
          if (value.startsWith('group:')) setGroupId(value.slice(6));
          else {setGroupId(''); setDeviceId(value.slice(7));}
        }}>
          {!bound.length && !groups.length && <option value="">{t('noBound')}</option>}
          {bound.length > 0 && <optgroup label={t('previewSingleTarget')}>{bound.map(d => <option key={d.id} value={`device:${d.id}`}>{d.name} · {t(d.is_online ? 'online' : 'offline')}</option>)}</optgroup>}
          {groups.length > 0 && <optgroup label={t('wallGroups')}>{groups.map(g => <option key={g.id} value={`group:${g.id}`}>{g.name} · {g.rows} × {g.columns}</option>)}</optgroup>}
        </select>
      </div>
      {group ? <div><SlidersHorizontal size={17}/><label htmlFor="group-fit">{t('wallFit')}</label>
        <select id="group-fit" value={fit} onChange={e => setFit(e.target.value === 'contain' ? 'contain' : 'cover')}>
          <option value="cover">{t('wallCover')}</option><option value="contain">{t('wallContain')}</option></select></div>
      : <div><SlidersHorizontal size={17}/><label htmlFor="matte">{t('matte')}</label>
        <select id="matte" value={matte} onChange={e => onTray({matte: e.target.value})}>{['gallery_white', 'gallery_black', 'none'].map(v => <option value={v} key={v}>{t(v)}</option>)}</select></div>}
    </div>
    {group && <p className="group-push-hint">{t(trayHasVideo ? 'previewGroupImagePlaylist' : 'previewAutoSplitHint')}</p>}
    {!entitled && artworks.some(a => a.premium) && <button className="g-banner" onClick={onMembership}><Lock size={17}/><span>{t('libNeedsMembership')}</span><strong>{t('mbRenew')}</strong></button>}
    {loading ? <div className="empty">{t('loading')}</div>
      : !shown.length ? <div className="empty"><p>{t('empty')}</p><button className="button" onClick={reset}>{t('resetFilters')}</button></div>
      : <div className="lib-grid">{shown.map(art => {
        const picked = selected.includes(art.id), locked = !!art.premium && !entitled && !art.collected, fit = fitOn(art);
        return <article className={`lib-card ${picked ? 'picked' : ''}`} key={art.id}>
          <button className="lib-picture" onClick={() => onDetail(art)} aria-label={`${t('artworkDetails')}: ${title(art)}`}>
            <Framed work={art} portrait={art.orientation === 'portrait'}/>
            {art.collected ? <span className="lib-flag seal"><Award size={12}/>{t('edNumber', {no: art.collected.edition_no, size: art.collected.edition_size})}</span>
              : art.withdraw_at ? <span className="lib-flag warn"><Hourglass size={12}/>{t('wdLeaving', {date: formatDay(locale, art.withdraw_at)})}</span>
              : art.edition && art.edition.left > 0 ? <span className="lib-flag">{t('edLimited')}</span> : null}</button>
          <div className="lib-caption">
            <p className="lib-kind">{locked ? <Lock size={11}/> : null}
              {t(art.premium ? 'libMemberWork' : art.source === 'demo' ? 'sample' : art.source === 'editor' ? 'studioOutput' : 'personalUpload')} · {cat.name(art.category)}
              {fit && <span className={`lib-fit ${fit}`} title={t(`fit_${fit}`)}>{t(`fitShort_${fit}`)}</span>}</p>
            <button className="lib-title" onClick={() => onDetail(art)}><h3>{title(art)}</h3></button>
            <p className="lib-by">{art.creator}</p>
            <button className={`favorite-button ${art.is_favorite ? 'selected' : ''}`} onClick={() => onFavorite(art)} aria-label={`${t('favorite')}: ${title(art)}`} aria-pressed={!!art.is_favorite}>
              <Heart size={17} fill={art.is_favorite ? 'currentColor' : 'none'}/></button>
          </div>
          <div className="lib-actions">
            <button className="push-button" disabled={!hasTarget || busy || (!!group && art.media_type === 'video') || locked}
              title={locked ? t('membership_required') : undefined} onClick={() => void push(art.id)}>
              <Send size={14}/>{t(group ? 'previewPushGroup' : 'push')}</button>
            <button className={`select-art ${picked ? 'checked' : ''}`} onClick={() => toggle(art.id)} aria-label={`${t(picked ? 'remove' : 'add')}: ${title(art)}`} aria-pressed={picked}>
              {picked ? <Check size={15}/> : <Plus size={15}/>}{t(picked ? 'libInList' : 'libAddToList')}</button>
          </div>
        </article>;
      })}</div>}
    <p className="catalog-note">{t('libraryHint')}</p>
    {!!selected.length && <div className="playlist-bar">
      <span className="playlist-icon"><Layers3 size={20}/></span>
      <div><strong>{t('playlist')}</strong><small>{selected.length} {t('total')}</small></div>
      <div className="playlist-thumbs">{selected.slice(0, 4).map(id => <img key={id} src={mediaUrl(artworks.find(a => a.id === id)?.image_url)} alt=""/>)}</div>
      <label>{t('interval')}<input type="number" min={10} max={3600} value={interval} onChange={e => onTray({interval: Number(e.target.value)})}/></label>
      <button className="text-button" onClick={() => onTray({selected: []})}>{t('clear')}</button>
      <button className="button" onClick={onArrange}><ListPlus size={16}/>{t('arrangePlaylist')}</button>
      <button className="button primary" disabled={!hasTarget || busy || trayHasVideo || !intervalValid} onClick={() => void push()}>
        <Send size={16}/>{t(busy ? 'sending' : group ? 'previewPushGroupPlaylist' : 'sendPlaylist')}</button>
    </div>}
  </section>;
}
