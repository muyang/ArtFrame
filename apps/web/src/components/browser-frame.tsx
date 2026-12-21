'use client';
/**
 * Browser frame: turns any web browser (a test tab, an old phone, tablet or TV) into an ArtFrame.
 * It speaks the same device protocol as apps/device-agent: WebSocket commands, ACKs, heartbeats,
 * token-authenticated media downloads, synchronized screen-wall activation and unpair/re-pair.
 * The device token arrives once in the link's #fragment and is kept in this browser's localStorage.
 * Display settings from the frame's home (brightness, sleep hours, caption, shuffle, fade, its own pace) arrive as
 * {"action": "SETTINGS"}; they are kept here and applied offline too, like on a hardware frame.
 */
import {useCallback, useEffect, useRef, useState} from 'react';
import {useLocale, useTranslations} from 'next-intl';
import {apiBase, apiUrl, cropLoss, fillsOpening, FrameSettings} from '@/lib/api';
import {asleepNow} from './shell/gallery';

const STORE = 'artframe:browser-frame';
const MANIFEST = 'artframe:browser-frame-manifest';
const PLAYS = 'artframe:browser-frame-plays';
const SETTINGS = 'artframe:browser-frame-settings';
const FIRMWARE = 'web-0.7';
const CAPABILITIES = ['image', 'video', 'wall_v1', 'wall_svg_tiles', 'auth_media_v1', 'unpair_v1', 'playback_v1', 'settings_v1'];
const DEFAULTS: FrameSettings = {brightness: 100, sleep: {enabled: false, start: '23:00', end: '07:00'}, caption: false, shuffle: false, transition: 'fade', interval_seconds: null, fit: 'auto', motion: 'off'};
type Prefs = {version: number; settings: FrameSettings};
// Display spans for artists' usage and royalties (same rules as the device agent): one event per span a work is
// visibly on screen, long spans in five-minute parts, kept while offline and resent until acknowledged.
const PLAY_PART = 300, PLAY_KEEP = 3 * 86400 - 3600;
const MEDIA = /^\/(media\/art_[0-9]{2}\.svg|uploads\/[a-f0-9]{32}\.(jpg|mp4)|tiles\/[a-f0-9]{32}\.svg)$/;

type Credentials = {id: string; token: string};
type Item = {allow_motion?: boolean | number; id: string; image_url: string; media_type?: string; duration_seconds?: number; checksum?: string; local?: string;
  title_zh?: string; title_en?: string; creator?: string; width?: number; height?: number; allow_crop?: boolean | number; focus_x?: number; focus_y?: number};
type Message = {command_id: string; action?: string; artworks: Item[]; matte_style?: string; interval_seconds?: number; fit?: string;
  phase?: string; activate_at?: number; deployment_id?: string; access_until?: number | null; version?: number; settings?: Partial<FrameSettings>};
type Manifest = {command_id: string; artworks: Item[]; matte_style: string; interval_seconds: number; started_at: number; fit: string;
  deployment_id?: string; access_until?: number | null};
type Status = 'connecting' | 'online' | 'offline' | 'revoked';
type PlayEvent = {type: 'playback'; event_id: string; command_id: string; artwork_id: string; duration_seconds: number; continues: boolean; ended_at: number; sent_at?: number};
type Span = {command_id: string; artwork_id: string; start: number; last: number; continues: boolean};

function loadPlays(): PlayEvent[] {
  try {return (JSON.parse(localStorage.getItem(PLAYS) || '[]') as PlayEvent[]).map(e => ({...e, sent_at: 0}));} catch {return [];}
}
function loadPrefs(): Prefs {
  try {
    const saved = JSON.parse(localStorage.getItem(SETTINGS) || 'null');
    if (saved && Number.isInteger(saved.version) && saved.settings) return {version: saved.version, settings: {...DEFAULTS, ...saved.settings, sleep: {...DEFAULTS.sleep, ...saved.settings.sleep}}};
  } catch {/* unreadable: defaults */}
  return {version: 0, settings: DEFAULTS};
}
/** One pass through the playlist in a shuffled order: the same on every call, and never the same work twice in a row. */
function playOrder(count: number, cycle: number, seed: string): number[] {
  const shuffled = (index: number) => {
    let h = 2166136261;
    for (const ch of `${seed}:${index}`) h = Math.imul(h ^ ch.charCodeAt(0), 16777619);
    const random = () => {h += 0x6D2B79F5; let x = h; x = Math.imul(x ^ (x >>> 15), x | 1); x ^= x + Math.imul(x ^ (x >>> 7), x | 61); return ((x ^ (x >>> 14)) >>> 0) / 4294967296;};
    const order = Array.from({length: count}, (_, i) => i);
    for (let i = count - 1; i > 0; i--) {const j = Math.floor(random() * (i + 1)); [order[i], order[j]] = [order[j], order[i]];}
    return order;
  };
  const order = shuffled(cycle);
  if (count > 2 && cycle > 0 && order[0] === shuffled(cycle - 1)[count - 1]) order.push(order.shift()!);
  return order;
}
function randomId(): string {
  const bytes = new Uint8Array(16);
  crypto.getRandomValues(bytes);
  return [...bytes].map(b => b.toString(16).padStart(2, '0')).join('');
}

function readCredentials(): Credentials | null {
  const hash = new URLSearchParams(window.location.hash.slice(1));
  const id = hash.get('d'), token = hash.get('t');
  if (id && token && /^[A-Za-z0-9-]{3,64}$/.test(id)) {
    const fresh = {id, token};
    if (localStorage.getItem(STORE) !== JSON.stringify(fresh)) {localStorage.removeItem(MANIFEST); localStorage.removeItem(PLAYS); localStorage.removeItem(SETTINGS);} // a different frame
    localStorage.setItem(STORE, JSON.stringify(fresh));
    history.replaceState(null, '', window.location.pathname + window.location.search); // keep the token out of history
    return fresh;
  }
  try {
    const stored = JSON.parse(localStorage.getItem(STORE) || 'null');
    return stored?.id && stored?.token ? stored : null;
  } catch {return null;}
}

async function sha256(blob: Blob): Promise<string | null> {
  if (!globalThis.crypto?.subtle) return null; // plain-http origins have no WebCrypto
  const digest = await crypto.subtle.digest('SHA-256', await blob.arrayBuffer());
  return [...new Uint8Array(digest)].map(b => b.toString(16).padStart(2, '0')).join('');
}

export default function BrowserFrame() {
  const t = useTranslations();
  const locale = useLocale();
  // Where the owner enters the code: "Set up your frame" on this website (the browser frame runs on the buyer website).
  const [setupUrl, setSetupUrl] = useState('');
  useEffect(() => setSetupUrl(`${window.location.host}/${locale}/setup`), [locale]);
  const [creds, setCreds] = useState<Credentials | null | undefined>(undefined);
  const [status, setStatus] = useState<Status>('connecting');
  const [pairCode, setPairCode] = useState<string | null>(null);
  const [manifest, setManifest] = useState<Manifest | null>(null);
  const [now, setNow] = useState(() => Date.now() / 1000);
  const [chrome, setChrome] = useState(true);
  const offset = useRef(0);
  const cache = useRef(new Map<string, string>()); // media path -> blob: URL
  const current = useRef<Manifest | null>(null);
  const prepared = useRef<{message: Message; artworks: Item[]} | null>(null);
  const activation = useRef<{timer: number; deployment?: string; command: string} | null>(null);
  const videoRef = useRef<HTMLVideoElement>(null);
  const plays = useRef<PlayEvent[]>([]);
  const span = useRef<Span | null>(null);
  const prefs = useRef<Prefs>({version: 0, settings: DEFAULTS});
  const [settings, setSettings] = useState<FrameSettings>(DEFAULTS);
  const keepPrefs = useCallback((next: Prefs | null) => {
    prefs.current = next || {version: 0, settings: DEFAULTS}; setSettings(prefs.current.settings);
    try {if (next) localStorage.setItem(SETTINGS, JSON.stringify(next)); else localStorage.removeItem(SETTINGS);} catch {/* storage full */}
  }, []);

  useEffect(() => {setCreds(readCredentials()); prefs.current = loadPrefs(); setSettings(prefs.current.settings);}, []);
  useEffect(() => {const timer = window.setInterval(() => setNow(Date.now() / 1000), 500); return () => window.clearInterval(timer);}, []);
  useEffect(() => {const timer = window.setTimeout(() => setChrome(false), 6000); return () => window.clearTimeout(timer);}, [chrome]);

  // Keep the screen awake where the browser allows it (secure origins only).
  useEffect(() => {
    let lock: {release: () => Promise<void>} | null = null;
    const nav = navigator as Navigator & {wakeLock?: {request: (type: 'screen') => Promise<{release: () => Promise<void>}>}};
    const acquire = () => {if (document.visibilityState === 'visible') nav.wakeLock?.request('screen').then(l => {lock = l;}).catch(() => {});};
    acquire(); document.addEventListener('visibilitychange', acquire);
    return () => {document.removeEventListener('visibilitychange', acquire); void lock?.release().catch(() => {});};
  }, []);

  const headers = useCallback((c: Credentials) => ({'Authorization': 'Bearer ' + c.token, 'X-ArtFrame-Device': c.id}), []);

  const download = useCallback(async (c: Credentials, items: Item[]): Promise<Item[]> => {
    const result: Item[] = [];
    for (const item of items) {
      if (!MEDIA.test(item.image_url)) throw new Error('unsupported_media_url');
      let local = cache.current.get(item.image_url);
      if (!local) {
        const response = await fetch(apiUrl(item.image_url), {headers: headers(c), credentials: 'omit', cache: 'force-cache'});
        if (!response.ok) throw new Error(`media_http_${response.status}`);
        const blob = await response.blob();
        if (blob.size > (item.image_url.endsWith('.mp4') ? 64 : 10) * 1024 * 1024) throw new Error('media_too_large');
        const sum = item.checksum ? await sha256(blob) : null;
        if (sum && sum !== item.checksum) throw new Error('media_checksum_mismatch');
        local = URL.createObjectURL(blob);
        cache.current.set(item.image_url, local);
      }
      result.push({...item, local});
    }
    return result;
  }, [headers]);

  const prune = useCallback(() => {
    const keep = new Set([...(current.current?.artworks || []), ...(prepared.current?.artworks || [])].map(a => a.image_url));
    for (const [path, url] of cache.current) if (!keep.has(path)) {URL.revokeObjectURL(url); cache.current.delete(path);}
  }, []);

  const show = useCallback((next: Manifest | null) => {
    current.current = next; setManifest(next);
    if (next) localStorage.setItem(MANIFEST, JSON.stringify({...next, artworks: next.artworks.map(({local: _local, ...rest}) => rest)}));
    else localStorage.removeItem(MANIFEST);
    prune();
  }, [prune]);

  useEffect(() => {
    if (!creds) return;
    let ws: WebSocket | null = null, stopped = false, delay = 1000, heartbeat = 0, retry = 0;
    const send = (data: object) => {if (ws?.readyState === WebSocket.OPEN) ws.send(JSON.stringify(data));};
    const serverNow = () => Date.now() / 1000 + offset.current;
    const currentId = () => {const m = current.current; return m ? position(m, serverNow(), prefs.current.settings)?.item.id ?? null : null;};

    async function requestPairing() {
      try {
        const response = await fetch(apiUrl(`/api/v1/devices/${creds!.id}/pairing`), {method: 'POST', headers: {...headers(creds!), 'Content-Type': 'application/json'}, body: '{}', credentials: 'omit'});
        if (response.status === 409) {setPairCode(null); return;}
        if (response.status === 401) {setStatus('revoked'); stopped = true; ws?.close(); return;}
        if (response.ok) {const body = await response.json(); setPairCode(body.pair_code); window.setTimeout(() => {if (!stopped) void requestPairing();}, (body.expires_in - 5) * 1000);}
      } catch {/* retried on reconnect */}
    }

    function apply(message: Message, artworks: Item[]) {
      show({command_id: message.command_id, artworks, matte_style: message.matte_style || 'museum_white', interval_seconds: message.interval_seconds || 30,
        started_at: message.activate_at ?? serverNow(), fit: message.fit || 'contain', deployment_id: message.deployment_id, access_until: message.access_until});
      prepared.current = null; setPairCode(null);
      send({type: 'ack', command_id: message.command_id, status: 'applied'});
    }

    const savePlays = () => {try {localStorage.setItem(PLAYS, JSON.stringify(plays.current.map(({sent_at: _sent, ...e}) => e)));} catch {/* storage full */}};
    function closeSpan(s: Span, end: number) {
      const duration = Math.round(end - s.start);
      if (duration >= 1) plays.current.push({type: 'playback', event_id: randomId(), command_id: s.command_id, artwork_id: s.artwork_id,
        duration_seconds: Math.min(3600, duration), continues: s.continues, ended_at: Math.round(end * 10) / 10, sent_at: 0});
    }
    // Every second: close the span when the visible work changes, the tab was hidden or asleep, or it reached PLAY_PART.
    function sample() {
      const now = serverNow(), m = current.current;
      const id = document.visibilityState === 'visible' && m ? position(m, now, prefs.current.settings)?.item.id : undefined;
      const key = id && m ? {command_id: m.command_id, artwork_id: id} : null;
      let s = span.current;
      const before = plays.current.length;
      if (s && (!key || s.command_id !== key.command_id || s.artwork_id !== key.artwork_id || now - s.last > 15)) {
        closeSpan(s, now - s.last > 15 ? s.last : now); s = null;
      } else if (s && now - s.start >= PLAY_PART) {
        closeSpan(s, now); s = {...s, start: now, continues: true};
      }
      if (!s && key) s = {...key, start: now, last: now, continues: false};
      if (s) s.last = now;
      span.current = s;
      if (plays.current.length !== before) {plays.current = plays.current.filter(e => e.ended_at > now - PLAY_KEEP).slice(-5000); savePlays();}
    }
    function flushPlays() {
      const due = plays.current.filter(e => Date.now() / 1000 - (e.sent_at || 0) > 60).slice(0, 200);
      for (const e of due) {e.sent_at = Date.now() / 1000; const {sent_at: _sent, ...event} = e; send(event);}
    }

    async function handle(message: Message & {type?: string; server_time?: number; event_id?: string; paired?: boolean}) {
      if (message.type === 'heartbeat_ack') {offset.current = (message.server_time ?? Date.now() / 1000) - Date.now() / 1000; if (message.paired) setPairCode(null); return;}
      if (message.type === 'playback_ack') {
        const before = plays.current.length;
        plays.current = plays.current.filter(e => e.event_id !== message.event_id);
        if (plays.current.length !== before) savePlays();
        return;
      }
      if (message.action === 'SETTINGS') {
        if (Number.isInteger(message.version) && message.settings) keepPrefs({version: message.version!, settings: {...DEFAULTS, ...message.settings, sleep: {...DEFAULTS.sleep, ...message.settings.sleep}}});
        return;
      }
      if (message.action === 'UNPAIRED') {
        plays.current = []; span.current = null; localStorage.removeItem(PLAYS); keepPrefs(null);
        if (activation.current) window.clearTimeout(activation.current.timer);
        activation.current = null; prepared.current = null; show(null); void requestPairing(); return;
      }
      if (message.action === 'CANCEL_SCENE') {
        const pending = activation.current;
        if (pending && pending.deployment === message.deployment_id) {window.clearTimeout(pending.timer); activation.current = null;}
        if (prepared.current?.message.deployment_id === message.deployment_id) prepared.current = null;
        return;
      }
      if (message.action !== 'DISPLAY_PLAYLIST') return;
      if (current.current?.command_id === message.command_id) {send({type: 'ack', command_id: message.command_id, status: 'applied'}); return;}
      if (activation.current?.command === message.command_id) return;
      if (activation.current) {window.clearTimeout(activation.current.timer); activation.current = null;}
      try {
        const artworks = await download(creds!, message.artworks);
        if (message.phase === 'prepare') {
          prepared.current = {message, artworks};
          send({type: 'ack', command_id: message.command_id, status: 'prepared'}); return;
        }
        if (message.phase === 'activate') {
          const wait = Math.max(0, Math.min(10, (message.activate_at ?? serverNow()) - serverNow())) * 1000;
          activation.current = {command: message.command_id, deployment: message.deployment_id, timer: window.setTimeout(() => {activation.current = null; apply(message, artworks);}, wait)};
          return;
        }
        apply(message, artworks);
      } catch (error) {
        send({type: 'ack', command_id: message.command_id, status: 'failed', error: error instanceof Error ? error.message : 'failed'});
      }
    }

    function connect() {
      if (stopped) return;
      setStatus(s => s === 'revoked' ? s : 'connecting');
      const base = (apiBase() || window.location.origin).replace(/^http/, 'ws');
      ws = new WebSocket(`${base}/ws/device/${encodeURIComponent(creds!.id)}`);
      ws.onopen = () => {
        send({type: 'auth', token: creds!.token});
        const beat = () => {send({type: 'heartbeat', lan_ip: '', firmware: FIRMWARE, capabilities: CAPABILITIES, current_artwork_id: currentId(), settings_version: prefs.current.version}); flushPlays();};
        beat(); heartbeat = window.setInterval(beat, 10000);
        delay = 1000; setStatus('online'); void requestPairing();
      };
      ws.onmessage = event => {try {void handle(JSON.parse(event.data));} catch {/* ignore malformed */}};
      ws.onclose = event => {
        window.clearInterval(heartbeat);
        if (event.code === 4401) {setStatus('revoked'); stopped = true; return;}
        if (stopped) return;
        setStatus('offline');
        retry = window.setTimeout(connect, delay); delay = Math.min(delay * 2, 30000);
      };
    }

    // Resume the last manifest (media is re-fetched; the browser HTTP cache usually serves it).
    const saved = localStorage.getItem(MANIFEST);
    if (saved) {
      try {const m: Manifest = JSON.parse(saved); void download(creds, m.artworks).then(artworks => show({...m, artworks})).catch(() => {});}
      catch {localStorage.removeItem(MANIFEST);}
    }
    // Closing or hiding the tab ends the span at once (the 1 s sampler may never run again).
    const endSpan = () => {if (span.current) {closeSpan(span.current, serverNow()); span.current = null; savePlays();}};
    const onVisibility = () => {if (document.visibilityState !== 'visible') endSpan();};
    plays.current = loadPlays();
    const sampler = window.setInterval(sample, 1000);
    document.addEventListener('visibilitychange', onVisibility);
    window.addEventListener('pagehide', endSpan);
    connect();
    return () => {
      stopped = true; window.clearTimeout(retry); window.clearInterval(heartbeat); window.clearInterval(sampler); ws?.close();
      document.removeEventListener('visibilitychange', onVisibility); window.removeEventListener('pagehide', endSpan);
      endSpan();
    };
  }, [creds, download, headers, show, keepPrefs]);

  const asleep = asleepNow(settings.sleep, new Date(now * 1000));
  const playing = manifest ? position(manifest, now + offset.current, settings) : null;
  const item = playing?.item;
  const video = item?.media_type === 'video';

  // Keep video in step with the shared timeline (matters for screen walls).
  useEffect(() => {
    const element = videoRef.current;
    if (!video || !element || !playing) return;
    if (Number.isFinite(element.duration) && element.duration > 0 && Math.abs(element.currentTime - playing.elapsed % element.duration) > 1) element.currentTime = playing.elapsed % element.duration;
    if (element.paused) void element.play().catch(() => {});
  });

  function fullscreen() {
    setChrome(true);
    if (!document.fullscreenElement) void document.documentElement.requestFullscreen?.().catch(() => {});
  }
  function forget() {
    if (!window.confirm(t('frameForgetConfirm'))) return;
    localStorage.removeItem(STORE); localStorage.removeItem(MANIFEST); localStorage.removeItem(PLAYS); localStorage.removeItem(SETTINGS); window.location.reload();
  }

  if (creds === undefined) return <main className="bframe"/>;
  if (creds === null) return <main className="bframe"><div className="bframe-setup"><h1>Miowl ArtFrame</h1><p>{t('frameNoLink')}</p></div></main>;

  const matte = manifest?.matte_style === 'none' ? 'none' : manifest?.matte_style === 'gallery_black' ? 'black' : 'white';
  const label = t(`frameStatus_${status}`);
  // A wall decides for its screens. Otherwise the frame's own setting: whole on a mat, cropped to fill, or whichever loses least;
  // a work is only cropped when its artist allows it, and then around its focal point.
  const box = typeof window === 'undefined' ? 16 / 9 : window.innerWidth / Math.max(1, window.innerHeight);
  const fills = manifest?.deployment_id ? manifest.fit === 'cover'
    : !!item && fillsOpening(settings.fit, {width: item.width || 0, height: item.height || 0, allow_crop: item.allow_crop, media_type: item.media_type}, box);
  const look = {objectFit: fills ? 'cover' : 'contain', objectPosition: fills && item ? `${item.focus_x ?? 50}% ${item.focus_y ?? 50}%` : undefined,
    filter: settings.brightness < 100 ? `brightness(${Math.max(20, settings.brightness)}%)` : undefined} as const;
  // A living picture: a very slow move around the focal point, where the artist allows it and the picture fills its opening.
  const live = !!item && !video && !manifest?.deployment_id && settings.motion === 'gentle' && item.allow_motion !== false && item.allow_motion !== 0
    && (fills || cropLoss(item.width || 0, item.height || 0, box) <= 0.02);
  const fade = settings.transition === 'fade' && !manifest?.deployment_id ? 'bframe-fade' : '';
  const caption = item && settings.caption && !manifest?.deployment_id ? (locale === 'zh' ? item.title_zh : item.title_en) : '';
  if (asleep && manifest) return <main className="bframe bframe-asleep" onClick={fullscreen}>
    {chrome && <footer className="bframe-bar" onClick={e => e.stopPropagation()}><span>{creds.id} · {t('frameAsleep', {time: settings.sleep.end})}</span>
      <button type="button" onClick={fullscreen}>{t('frameFullscreen')}</button></footer>}
  </main>;
  return <main className={`bframe ${item ? `matte-${matte}` : ''}`} onClick={fullscreen}>
    {item ? (video
      ? <video ref={videoRef} key={item.local} className={fade} src={item.local} muted playsInline autoPlay loop style={look}/>
      : <div className="bframe-stage"><img key={item.local} className={`${fade} ${live ? 'bframe-live' : ''}`} src={item.local} alt=""
          style={{...look, transformOrigin: `${item.focus_x ?? 50}% ${item.focus_y ?? 50}%`}}/></div>)
      : <div className="bframe-setup">
        <h1>Miowl ArtFrame</h1>
        {status === 'revoked' ? <p>{t('frameRevoked')}</p> : pairCode ? <><p>{t('frameEnterCode')}</p><div className="bframe-code">{pairCode}</div>{setupUrl && <p className="bframe-url">{setupUrl}</p>}</> : <p>{t('frameReady')}</p>}
        <small>{creds.id} · {label}</small>
      </div>}
    {caption && <p className="bframe-caption"><strong>{caption}</strong>{item?.creator ? <span>{item.creator}</span> : null}</p>}
    {(chrome || status !== 'online') && <footer className="bframe-bar" onClick={e => e.stopPropagation()}>
      <span>{creds.id} · {label}</span>
      <button type="button" onClick={fullscreen}>{t('frameFullscreen')}</button>
      <button type="button" onClick={forget}>{t('frameForget')}</button>
    </footer>}
  </main>;
}

/** Same rotation as the agent: videos use their duration, images the interval, on the shared server clock.
 *  The frame's own pace and shuffle apply to a single frame only: the screens of a wall stay in step. Asleep: nothing. */
function position(m: Manifest, serverNow: number, settings: FrameSettings = DEFAULTS): {item: Item; elapsed: number} | null {
  if (m.access_until != null && serverNow >= m.access_until) return null;
  if (!m.artworks.length || asleepNow(settings.sleep)) return null;
  const wall = Boolean(m.deployment_id);
  const interval = wall || !settings.interval_seconds ? m.interval_seconds : settings.interval_seconds;
  const durations = m.artworks.map(a => a.media_type === 'video' ? Math.max(1, a.duration_seconds || 1) : interval);
  const total = durations.reduce((a, b) => a + b, 0), since = Math.max(0, serverNow - m.started_at);
  let elapsed = since % total;
  const order = settings.shuffle && !wall && durations.length > 2 ? playOrder(durations.length, Math.floor(since / total), m.command_id) : durations.map((_, i) => i);
  for (const index of order) {
    if (elapsed < durations[index]) return {item: m.artworks[index], elapsed};
    elapsed -= durations[index];
  }
  return {item: m.artworks[0], elapsed: 0};
}
