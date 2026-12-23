/** `premium`: a work from an artist or the platform (beyond the built-in samples); showing it needs a running membership. */
export type Artwork = {id: string; ai_use?: AiUse | ''; ai_note?: string; allow_motion?: boolean; title_zh: string; title_en: string; category: string; image_url: string; creator: string; color: string; rights: string; orientation: string; description: string; is_favorite: boolean; source: string; width: number; height: number; created_at: number; version: number; checksum: string;media_type:'image'|'video';duration_seconds:number;premium?:boolean;editable?:boolean;
  /** Shared works come as a preview (`original` false); the original file goes to frames and to homes that collected the work. */
  original?:boolean;
  /** May a frame crop the work to fill its screen, and the focal point (percent) a crop keeps in view. */
  allow_crop?:boolean;focus_x?:number;focus_y?:number;allow_derivatives?:boolean;
  /** Set while a published work is in its withdrawal notice period: the moment it leaves the catalogue. */
  withdraw_at?:number|null;
  /** The limited edition on offer, if any; and the edition this home owns. */
  edition?:{size:number;price_cents:number;left:number}|null;
  collected?:{id:string;number:string;edition_no:number;edition_size:number;acquired_at:number}|null};
export type Aspect='16:9'|'4:3'|'3:2'|'1:1';
export const ASPECTS:Aspect[]=['16:9','4:3','3:2','1:1'];
export type FitMode='auto'|'mat'|'fill';
const RATIO:Record<Aspect,number>={'16:9':16/9,'4:3':4/3,'3:2':3/2,'1:1':1};
/** A screen's width / height from its format and the way it hangs. */
export const screenRatio=(aspect:string|undefined,orientation:string|undefined)=>{const r=RATIO[(aspect as Aspect)]||RATIO['16:9'];return orientation==='portrait'?1/r:r;};
/** The share of a picture (0-1) that is cut away when it is cropped to fill an opening of another shape. */
export const cropLoss=(width:number,height:number,boxRatio:number)=>width&&height&&boxRatio?1-Math.min((width/height)/boxRatio,boxRatio/(width/height)):0;
export const AUTO_FILL_LOSS=0.12;
/** Does a work fill the opening (cropped around its focal point), or is it shown whole on a mat? Same rule as the frame's player. */
export function fillsOpening(mode:FitMode|undefined,work:{width:number;height:number;allow_crop?:boolean|number;media_type?:string},boxRatio:number):boolean{
  const allowed=work.media_type!=='video'&&work.allow_crop!==false&&work.allow_crop!==0;
  return allowed&&(mode==='fill'||((mode||'auto')==='auto'&&cropLoss(work.width,work.height,boxRatio)<=AUTO_FILL_LOSS));
}
/** How a work sits on a screen of the given shape: `exact` same shape, `fill` cropped a little, `mat` shown whole on a mat. */
export function fitOf(work:{width:number;height:number;allow_crop?:boolean|number;media_type?:string},boxRatio:number,mode:FitMode='auto'):'exact'|'fill'|'mat'{
  if(cropLoss(work.width,work.height,boxRatio)<=0.02)return 'exact';
  return fillsOpening(mode,work,boxRatio)?'fill':'mat';
}
/** How a frame shows art: set by its home, kept by the frame. `interval_seconds` null = the pace of what is playing. */
export type FrameSettings = {brightness: number; sleep: {enabled: boolean; start: string; end: string}; caption: boolean; shuffle: boolean; transition: 'fade' | 'none'; interval_seconds: number | null;
  /** A work of another shape than the screen: shown whole on a mat, cropped to fill, or whichever loses least (auto). */
  fit?: FitMode;
  /** A living picture: frames move very slowly across stills whose artist allows it. */
  motion?: 'off' | 'gentle'};
/** The collection a frame follows (it updates itself when the collection changes). */
export type Following = {device_id: string; collection_id: string; title_zh: string; title_en: string; synced_at: number | null; last_error: string};
export type Device = {id: string; name: string; model: string; is_bound: boolean; is_online: boolean; orientation: string; aspect?: Aspect; last_seen: number | null; current_artwork_id: string | null; group_name: string; firmware: string; lan_ip: string;capabilities:string[];
  settings?: FrameSettings; settings_supported?: boolean; following?: Following | null; activated_at?: number | null; created_at?: number};
export type MembershipState = 'none' | 'active' | 'expiring' | 'grace' | 'expired';
/** A home's membership in short (see /api/membership for plans, renewals and history). `entitled`: members' works can be shown. */
export type MembershipSummary = {state: MembershipState; entitled: boolean; member_since: number | null; member_until: number | null; days_left: number | null; grace_until: number | null};
export type SpaceSummary = {name: string; status: string; city: string; currency: string; monthly_fee_cents: number;
  screen_limit: number; screens: number; paid_until: number | null; entitled: boolean; status_note: string;
  paused_at: number | null; ended_at: number | null; period_end: number | null};
export type Entity = 'member' | 'artist' | 'admin';
export type TestAccounts = {accounts: {kind: 'member' | 'artist' | 'duo' | 'admin'; email: string; name: string}[]; password: string};
export type Command = {id: string; device_id: string; status: string; created_at: number; attempts: number; error: string | null};
export type Playlist = {id: string; name: string; artwork_ids: string[]; interval_seconds: number; matte_style: string; version: number; updated_at: number};
export type BatchResult = {results: {device_id: string; status: string; command_id?: string; error?: string}[]};
export type ScreenGroup={id:string;name:string;rows:number;columns:number;cell_width:number;cell_height:number;gap_x:number;gap_y:number;device_ids:string[];version:number;updated_at:number};
export type SceneAssignment={position:number;artwork_ids:string[]};
export type ScreenScene={id:string;name:string;group_id:string;group_version:number;mode:'mapped'|'span';assignments:SceneAssignment[];source_artwork_id:string|null;fit:'cover'|'contain';interval_seconds:number;matte_style:string;version:number;updated_at:number};
export type WallDeployment={id:string;scene_id:string|null;state:string;activate_at:number|null;created_at:number;error:string|null;snapshot:{group:ScreenGroup;scene:ScreenScene};targets:{command_id:string;device_id:string;status:string;attempts:number;error:string|null}[]};
export type ScheduleRun={id:string;schedule_id:string;scheduled_for:number|null;fired_at:number;trigger:'schedule'|'manual';status:'fired'|'partial'|'failed'|'missed';playlist_version:number|null;results:{device_id:string|null;status:string;command_id?:string;error?:string}[]};
export type Schedule={id:string;name:string;playlist_id:string;device_ids:string[];timezone:string;kind:'weekly'|'once';time_of_day:string|null;weekdays:number[];run_at:string|null;enabled:boolean;next_run_at:number|null;version:number;updated_at:number;runs:ScheduleRun[]};
export class ApiError extends Error {
  constructor(message: string, public status: number, public fields: string[] = []) {super(message);}
}
export type Role='owner'|'admin'|'editor'|'viewer';
/** `portals`: what the signed-in account can open ([] when signed out); the website's "My frames" needs 'owner'. */
export type LegalProfile={legal_name:string;legal_name_en:string;registered_address:string;registered_address_en:string;contact_email:string;complaint_email:string;tax_id:string;invoice_note_zh:string;invoice_note_en:string};
export type SpacePrice={currency:string;setup_fee_cents:number;monthly_fee_cents:number};
export type Pricing={space:{cn:SpacePrice;na:SpacePrice};north_america:{currency:string;monthly_cents:number;annual_cents:number;price_version:string}};
export type AuthStatus={needs_setup:boolean;authenticated:boolean;portals?:Portal[];entities?:Entity[];open_signup:boolean;setup_token_required:boolean;features:{local_player?:boolean;commerce_sandbox:boolean;artist_signup:boolean};support_email?:string;legal?:LegalProfile;pricing?:Pricing;
  /** Countries a person can choose, the currency of each, and the reference rates against CNY an administrator set. */
  countries?:string[];currencies?:Record<string,string>;fx_rates?:Record<string,number>;
  /** Development installations only: the seeded test accounts, offered on the sign-in page. */
  test_accounts?:TestAccounts|null};
export type Portal='owner'|'artist'|'admin'|'ops';
export const PORTALS:Portal[]=['owner','artist','admin','ops'];
/** The currency a person reads amounts in and how many of its units one CNY is (1 = amounts are shown in CNY). */
export type Money={currency:string;rate:number};
export type Me={user:{id:string;email:string;name:string;country?:string;locale?:string};money?:Money;workspace_id:string|null;role:Role|null;workspaces:{id:string;name:string;role:Role}[];
  workspace:{ui_mode:'auto'|'simple'|'full';experience:'simple'|'full'}|null;staff_roles:('admin'|'ops')[];
  artist:{display_name:string;bio:string;website:string;status:'active'|'suspended';status_note:string;
    agreement?:{current_version:number;signed_version:number|null;signed_at:number|null;up_to_date:boolean}}|null;portals:Portal[];
  /** Who this account is: a member (it has a home for frames), an artist, an administrator. One account can be several. */
  entities?:Entity[];membership?:MembershipSummary|null;space?:SpaceSummary|null};
export type Member={id:string;email:string;name:string;role:Role;created_at:number};
export type Invitation={id:string;email:string;role:Role;created_at:number;expires_at:number};
export type AuditEntry={id:string;action:string;target:string|null;email:string|null;ip:string|null;created_at:number;detail:Record<string,unknown>};
const ROLE_RANK:Record<Role,number>={viewer:0,editor:1,admin:2,owner:3};
export const atLeast=(role:Role|null|undefined,needed:Role)=>!!role&&ROLE_RANK[role]>=ROLE_RANK[needed];
/** Every state-changing request carries this header; the API rejects writes without it (CSRF defence). */
export const CSRF_HEADERS={'X-ArtFrame-CSRF':'1'};
export const UNAUTHORIZED_EVENT='artframe:unauthorized';
function signalSignedOut(status:number){if(status===401&&typeof window!=='undefined')window.dispatchEvent(new Event(UNAUTHORIZED_EVENT));}
declare global {interface Window {__ARTFRAME_API__?: string}}
/** API origin, set at request time by the server layout (ARTFRAME_PUBLIC_API_URL). Empty: same origin via the console's proxy. */
export function apiBase(): string {
  if (typeof window !== 'undefined') return (window.__ARTFRAME_API__ || '').replace(/\/$/, '');
  // Server rendering (e.g. website images): the same origin the layout hands the browser, so the HTML is right before hydration.
  const value = (process.env.ARTFRAME_PUBLIC_API_URL || '').trim().replace(/\/$/, '');
  return /^https?:\/\/[^\s"'<>]+$/.test(value) ? value : '';
}
/** Map an API path to the versioned API on the API origin: '/api/devices' -> 'https://api.example.com/api/v1/devices'. */
export function apiUrl(path: string): string {
  const versioned = path.startsWith('/api/') && !path.startsWith('/api/v1/') ? '/api/v1/' + path.slice(5) : path;
  return apiBase() + versioned;
}
const MEDIA_PREFIXES = ['/uploads/', '/previews/', '/tiles/', '/media/', '/api/'];
/** Media URLs from the API are relative to the API origin; absolute, blob: and data: URLs pass through. */
export function mediaUrl(url: string | null | undefined): string | undefined {
  if (!url) return undefined;
  return MEDIA_PREFIXES.some(prefix => url.startsWith(prefix)) ? apiUrl(url) : url;
}
/** Images drawn into a canvas (studio) need CORS when the API is on another origin. */
export const mediaCrossOrigin = (): 'use-credentials' | undefined => apiBase() ? 'use-credentials' : undefined;
export async function apiFetch(path: string, init: RequestInit = {}): Promise<Response> {
  return fetch(apiUrl(path), {credentials: 'include', cache: 'no-store', ...init});
}
/** The marketing campaign this browser arrived through (a link with ?ref=code), remembered for 30 days so that a later
 *  sign-up or order can be credited to it. Only the code is kept; nothing about the visitor. */
const REF_KEY = 'artframe.ref', REF_DAYS = 30;
export const REF_PATTERN = /^[a-z0-9](?:[a-z0-9-]{0,30}[a-z0-9])?$/;
export function rememberRef(code: string): void {
  try {window.localStorage.setItem(REF_KEY, JSON.stringify({code, at: Date.now()}));} catch {/* private mode */}
}
export function currentRef(): string {
  try {
    const saved = JSON.parse(window.localStorage.getItem(REF_KEY) || 'null');
    return saved && REF_PATTERN.test(saved.code) && Date.now() - saved.at < REF_DAYS * 86400000 ? saved.code : '';
  } catch {return '';}
}
const refHeaders = (): Record<string, string> => {const code = typeof window === 'undefined' ? '' : currentRef(); return code ? {'X-ArtFrame-Ref': code} : {};};
export async function api<T>(path: string, data?: unknown, method = 'POST'): Promise<T> {
  const response = await apiFetch(path, data === undefined ? {} : {method, headers: {'Content-Type': 'application/json', ...CSRF_HEADERS, ...refHeaders()}, body: JSON.stringify(data)});
  if (!response.ok) {
    signalSignedOut(response.status);
    const body = await response.json().catch(() => ({}));
    const detail: unknown = body?.detail;
    const fields = Array.isArray(detail) ? detail.flatMap(issue => {
      const field = issue?.loc?.[1];
      return typeof field === 'string' ? [field] : [];
    }) : [];
    throw new ApiError(typeof detail === 'string' ? detail : 'validationError', response.status, fields);
  }
  return response.status === 204 ? undefined as T : response.json();
}
export async function uploadArtwork(file: Blob, metadata: Record<string, string>, path = '/api/artworks/upload'): Promise<Artwork> {
  const response = await apiFetch(`${path}?${new URLSearchParams(metadata)}`, {method:'POST', headers:{'Content-Type':file.type || 'application/octet-stream', ...CSRF_HEADERS}, body:file});
  const body = await response.json().catch(() => ({}));
  signalSignedOut(response.status);
  if (!response.ok) throw new ApiError(typeof body.detail === 'string' ? body.detail : 'requestError', response.status);
  return body;
}
export const errorKey = (error: unknown) => error instanceof Error ? error.message : 'requestError';
/** Download an authenticated file (CSV exports) through fetch, so it works when the API is on another origin. */
export async function downloadFile(path: string, filename: string): Promise<void> {
  const response = await apiFetch(path);
  if (!response.ok) {signalSignedOut(response.status); throw new ApiError('requestError', response.status);}
  const url = URL.createObjectURL(await response.blob());
  const link = Object.assign(document.createElement('a'), {href: url, download: filename});
  document.body.appendChild(link); link.click(); link.remove();
  window.setTimeout(() => URL.revokeObjectURL(url), 1000);
}
/** Amounts are kept in fen (1/100 CNY): prices, statements and payouts are in CNY. A person in another country reads them
 *  in their own currency, converted at the platform's reference rate and marked as approximate. The area that is open
 *  says which currency to show (the member area and the artist studio: the person's; the console: always CNY). */
let DISPLAY: Money = {currency: 'CNY', rate: 1};
export function setDisplayMoney(money: Money | null | undefined): void {
  DISPLAY = money && money.rate > 0 && money.currency ? money : {currency: 'CNY', rate: 1};
}
export const displayMoney = (): Money => DISPLAY;
export const formatCny = (locale: string, cents: number) =>
  new Intl.NumberFormat(locale === 'zh' ? 'zh-CN' : 'en-US', {style: 'currency', currency: 'CNY', currencyDisplay: 'narrowSymbol', minimumFractionDigits: 2}).format(cents / 100);
export const formatMoney = (locale: string, cents: number) => {
  if (DISPLAY.currency === 'CNY') return formatCny(locale, cents);
  return '≈ ' + new Intl.NumberFormat(locale === 'zh' ? 'zh-CN' : 'en-US', {style: 'currency', currency: DISPLAY.currency}).format(cents / 100 * DISPLAY.rate);
};
/** Format a fixed price in its own currency (site offers are not converted into the viewer's display currency). */
export const formatCurrency = (locale: string, cents: number, currency: string) => new Intl.NumberFormat(locale === 'zh' ? 'zh-CN' : 'en-US', {
  style: 'currency', currency, currencyDisplay: 'narrowSymbol', minimumFractionDigits: cents % 100 ? 2 : 0, maximumFractionDigits: cents % 100 ? 2 : 0,
}).format(cents / 100);
/** The name of a country or region in the reader's language ("United States", "美国"). */
export const countryName = (locale: string, code: string) => {
  try {return new Intl.DisplayNames([locale === 'zh' ? 'zh-CN' : 'en'], {type: 'region'}).of(code) || code;} catch {return code;}
};
/** A first guess at where the visitor is, from the browser: its region tag, else its language. */
export function guessCountry(countries: string[]): string {
  if (typeof navigator === 'undefined') return '';
  for (const tag of navigator.languages || [navigator.language]) {
    const region = tag.split('-').find(part => /^[A-Z]{2}$/.test(part));
    if (region && countries.includes(region)) return region;
  }
  const language = (navigator.language || '').slice(0, 2);
  return ({zh: 'CN', ja: 'JP', ko: 'KR', de: 'DE', fr: 'FR'} as Record<string, string>)[language] || '';
}
/** Seconds as hours with one decimal ("12.5"), or minutes below one hour. */
export const formatHours = (locale: string, seconds: number) => seconds < 3600 && seconds > 0
  ? `${Math.max(1, Math.round(seconds / 60))}${locale === 'zh' ? ' 分钟' : ' min'}`
  : `${(Math.round(seconds / 360) / 10).toLocaleString(locale === 'zh' ? 'zh-CN' : 'en-US')}${locale === 'zh' ? ' 小时' : ' h'}`;

/** Local simulated-player page: NEXT_PUBLIC_PLAYER_URL, else port 8080 on the host the console was opened from. */
export function playerUrl(): string {
  const configured = process.env.NEXT_PUBLIC_PLAYER_URL;
  if (configured) return configured;
  if (typeof window === 'undefined') return 'http://127.0.0.1:8080';
  return `${window.location.protocol}//${window.location.hostname}:8080`;
}

export type ArtistWork={id:string;title_zh:string;title_en:string;category:string;image_url:string;color:string;creator:string;description:string;orientation:string;
  width:number;height:number;media_type:'image'|'video';duration_seconds:number;created_at:number;version:number;
  catalog_status:'draft'|'pending'|'approved'|'rejected'|'withdrawn';review_note:string;submitted_at:number|null;reviewed_at:number|null;
  copyright_owner:string;copyright_year:number|null;copyright_reg:string;allow_derivatives:boolean;allow_showcase:boolean;featured:boolean;
  /** May frames crop the work to fill their screen, and the focal point (percent from the left / top) a crop keeps in view. */
  allow_crop:boolean;focus_x:number;focus_y:number;
  /** Set while a published work is in its withdrawal notice period: when it was asked for and when the work leaves. */
  withdraw_requested_at:number|null;withdraw_at:number|null;
  /** The limited edition on offer (size 0: none), and how many of it were collected. */
  edition_size:number;edition_price_cents:number;editions_sold:number;
  /** How AI was used in making the work ('' = not declared), a sentence about it, and whether frames may move slowly across it. */
  ai_use:AiUse|'';ai_note:string;allow_motion:boolean};
export type AiUse='none'|'assisted'|'generated';
export const portalPath=(locale:string,portal:Portal)=>`/${locale}/${portal}`;
export const formatTime=(locale:string,value:number|null|undefined)=>value?new Date(value*1000).toLocaleString(locale==='zh'?'zh-CN':'en-US'):'—';

/** Remembered sign-in state, so the website's account button shows the right words straight away on the next page
 *  instead of guessing "Sign in" and switching once the session check answers. */
const SIGNED_IN_KEY = 'artframe.signedIn';
export function signedInHint(): boolean | null {
  try {const value = window.localStorage.getItem(SIGNED_IN_KEY); return value === '1' ? true : value === '0' ? false : null;} catch {return null;}
}
/** Fired when the answer changes (a frame was set up, an order made a home, someone signed out), so the header re-checks. */
export const ACCOUNT_CHANGED_EVENT = 'artframe:account-changed';
export function rememberSignedIn(value: boolean): void {
  const changed = signedInHint() !== value;
  try {window.localStorage.setItem(SIGNED_IN_KEY, value ? '1' : '0');} catch {/* private mode */}
  if (changed && typeof window !== 'undefined') window.dispatchEvent(new Event(ACCOUNT_CHANGED_EVENT));
}
