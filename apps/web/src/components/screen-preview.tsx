'use client';

import {useEffect, useRef, useState} from 'react';
import {useLocale, useTranslations} from 'next-intl';
import {Monitor} from 'lucide-react';
import {api, Artwork, mediaUrl, ScreenGroup} from '@/lib/api';

type Playback = {
  command_id: string;
  artworks: Artwork[];
  started_at: number;
  interval_seconds: number;
  fit: 'cover' | 'contain';
  matte_style: string;
};
type Screen = {id: string; name: string; orientation: string; playback: Playback | null};
type PreviewState = {screens: Screen[]; groups: ScreenGroup[]; server_time: number};

function currentFrame(playback: Playback, time: number) {
  const durations = playback.artworks.map(art => art.media_type === 'video'
    ? Math.max(1, art.duration_seconds || 1)
    : playback.interval_seconds);
  let position = Math.max(0, time - playback.started_at) % durations.reduce((sum, seconds) => sum + seconds, 0);
  for (const [index, duration] of durations.entries()) {
    if (position < duration) return {artwork: playback.artworks[index], position};
    position -= duration;
  }
  return {artwork: playback.artworks[0], position: 0};
}

function VideoPreview({artwork, position, fit}: {artwork: Artwork; position: number; fit: Playback['fit']}) {
  const ref = useRef<HTMLVideoElement>(null);
  useEffect(() => {
    const video = ref.current;
    if (video && video.readyState >= 2 && video.duration > 0) {
      const expected = position % video.duration;
      const drift = Math.abs(video.currentTime - expected);
      if (Math.min(drift, Math.abs(video.duration - drift)) > 1) video.currentTime = expected;
    }
  }, [position]);
  return <video ref={ref} src={mediaUrl(artwork.image_url)} muted autoPlay playsInline loop style={{objectFit: fit}}
    onLoadedMetadata={event => {const video = event.currentTarget; if (video.duration > 0) video.currentTime = position % video.duration;}}/>;
}

function ScreenPicture({screen, time}: {screen?: Screen; time: number}) {
  const t = useTranslations();
  const locale = useLocale();
  const playback = screen?.playback;
  if (!playback) return <div className="screen-monitor-placeholder"><Monitor size={22}/><span>{t(screen ? 'waiting' : 'offline')}</span></div>;
  const {artwork, position} = currentFrame(playback, time);
  if (!artwork) return <div className="screen-monitor-placeholder">{t('waiting')}</div>;
  const title = locale === 'zh' ? artwork.title_zh : artwork.title_en;
  return <div className={`screen-monitor-picture ${playback.matte_style}`}>
    {artwork.media_type === 'video'
      ? <VideoPreview key={`${playback.command_id}:${artwork.id}`} artwork={artwork} position={position} fit={playback.fit}/>
      : <img src={mediaUrl(artwork.image_url)} alt={title} style={{objectFit: playback.fit}}/>}
  </div>;
}

export default function ScreenPreview() {
  const t = useTranslations();
  const [state, setState] = useState<PreviewState | null>(null);
  const [error, setError] = useState(false);
  const [time, setTime] = useState(() => Date.now() / 1000);
  const offset = useRef(0);

  useEffect(() => {
    let active = true;
    let timer: number;
    async function refresh() {
      const sent = Date.now() / 1000;
      try {
        const next = await api<PreviewState>('/api/screen-preview');
        if (!active) return;
        offset.current = next.server_time - (sent + Date.now() / 1000) / 2;
        setState(next);
        setError(false);
      } catch {
        if (active) setError(true);
      } finally {
        if (active) timer = window.setTimeout(refresh, 2000);
      }
    }
    void refresh();
    const clock = window.setInterval(() => setTime(Date.now() / 1000 + offset.current), 350);
    return () => {active = false; window.clearTimeout(timer); window.clearInterval(clock);};
  }, []);

  const screens = new Map((state?.screens || []).map(screen => [screen.id, screen]));
  const groups = (state?.groups || []).filter(group => group.device_ids.some(id => screens.has(id)));
  const grouped = new Set(groups.flatMap(group => group.device_ids));
  const singles = (state?.screens || []).filter(screen => !grouped.has(screen.id));

  return <div className="screen-monitor">
    {error && <div role="alert" className="error-banner">{t('connectionError')}</div>}
    {!state && !error && <div className="empty">{t('loading')}</div>}
    {state && !screens.size && <div className="empty">{t('previewNoScreens')}</div>}
    {groups.length > 0 && <section className="screen-monitor-groups" aria-label={t('wallGroups')}>
      {groups.map(group => {
        const wallWidth = group.columns * group.cell_width + (group.columns - 1) * group.gap_x;
        const wallHeight = group.rows * group.cell_height + (group.rows - 1) * group.gap_y;
        const online = group.device_ids.filter(id => screens.has(id)).length;
        return <article className="screen-monitor-card" key={group.id}>
          <header><h2>{group.name}</h2><span>{group.rows} × {group.columns} · {t('previewOnlineCount', {online, total: group.device_ids.length})}</span></header>
          <div className="screen-monitor-wall" style={{
            aspectRatio: `${wallWidth}/${wallHeight}`, maxWidth: `min(100%, ${520 * wallWidth / wallHeight}px)`,
            gridTemplateColumns: `repeat(${group.columns}, minmax(0, 1fr))`,
            gridTemplateRows: `repeat(${group.rows}, minmax(0, 1fr))`,
            columnGap: `${group.gap_x / wallWidth * 100}%`, rowGap: `${group.gap_y / wallHeight * 100}%`,
          }}>
            {group.device_ids.map(id => <div key={id} className="screen-monitor-cell" title={screens.get(id)?.name || id} aria-label={screens.get(id)?.name || id}>
              <ScreenPicture screen={screens.get(id)} time={time}/>
            </div>)}
          </div>
        </article>;
      })}
    </section>}
    {singles.length > 0 && <section>
      <h2 className="screen-monitor-heading">{t('previewStandalone')}</h2>
      <div className="screen-monitor-singles">{singles.map(screen => <article className="screen-monitor-card" key={screen.id}>
        <header><h3>{screen.name}</h3><span>{screen.id}</span></header>
        <div className={`screen-monitor-cell single ${screen.orientation === 'portrait' ? 'portrait' : ''}`}>
          <ScreenPicture screen={screen} time={time}/>
        </div>
      </article>)}</div>
    </section>}
  </div>;
}
