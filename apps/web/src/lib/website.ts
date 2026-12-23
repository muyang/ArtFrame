/**
 * The buyer website's editable content (edited in the content console, stored by the API's `website` module).
 *
 * - SiteDoc: theme, brand, navigation and account button, footer, top banner, SEO, and text overrides (labels).
 * - PageDoc: a page as an ordered list of blocks. Built-in pages: home, frames, art, help; custom pages at /p/<slug>.
 *
 * Every text is bilingual ({zh, en}). The block catalogue below drives both the website renderer and the editor's forms,
 * so a new block type is added here, in blocks.tsx (rendering) and in the messages (names), with no API change.
 * Built-in defaults (website-defaults.ts) reproduce the original pages, so an unedited website looks as designed.
 */

export type Locale = 'zh' | 'en';
export type L = {zh?: string; en?: string};
export type ButtonStyle = 'primary' | 'secondary' | 'link';
export type Button = {label: L; href: string; style?: ButtonStyle};
export type Tone = 'plain' | 'soft' | 'card' | 'dark' | 'accent';
export type BlockType = 'galaxy' | 'hero' | 'text' | 'image_text' | 'image' | 'gallery' | 'products' | 'art' | 'steps' | 'features'
  | 'faq' | 'cta' | 'quote' | 'contact' | 'spacer';
// eslint-disable-next-line @typescript-eslint/no-explicit-any
export type Block = {id: string; type: BlockType; hidden?: boolean; anchor?: string; tone?: Tone; [field: string]: any};
export type PageDoc = {title: L; description: L; blocks: Block[]};

export type Theme = {preset?: string; background: string; surface: string; ink: string; accent: string; button: string;
  headingFont: 'serif' | 'sans'; bodyFont: 'sans' | 'serif'; radius: 'square' | 'soft' | 'round'};
export type NavItem = {label: L; href: string};
export type SiteDoc = {
  theme: Theme;
  brand: {name: string; dot: boolean; image: string; tagline: L};
  nav: {items: NavItem[]; account: {signedOut: L; signedIn: L}; language: boolean};
  footer: {columns: {title: L; links: NavItem[]}[]; showEmail: boolean; note: L};
  banner: {enabled: boolean; text: L; href: string; tone: 'accent' | 'dark' | 'soft'};
  seo: {title: L; description: L};
  labels: Record<string, L>;
};
/** What the website renders with: the resolved site settings and page. */
export type Website = {site: SiteDoc; pages: Record<string, PageDoc | null>};

// ---------------------------------------------------------------- block catalogue (renderer + editor)

export type Field =
  | {name: string; kind: 'text' | 'textarea' | 'plain' | 'image' | 'href' | 'icon' | 'toggle' | 'products'}
  | {name: string; kind: 'select'; options: string[]}
  | {name: string; kind: 'number'; min: number; max: number}
  | {name: string; kind: 'buttons'; max: number}
  | {name: string; kind: 'list'; fields: Field[]; max: number};

const SIZE = ['small', 'medium', 'large'];
export const BLOCKS: Record<BlockType, {fields: Field[]; tones: Tone[]; single?: boolean}> = {
  galaxy: {tones: ['dark'], single: true, fields: [
    {name: 'eyebrow', kind: 'text'}, {name: 'title', kind: 'text'}, {name: 'body', kind: 'textarea'},
    {name: 'moments', kind: 'list', max: 6, fields: [{name: 'time', kind: 'plain'}, {name: 'mood', kind: 'select', options: ['morning', 'afternoon', 'evening', 'night']}, {name: 'text', kind: 'text'}]},
    {name: 'buttons', kind: 'buttons', max: 3}, {name: 'showCount', kind: 'toggle'}, {name: 'showHint', kind: 'toggle'}]},
  hero: {tones: ['plain', 'soft', 'card', 'dark', 'accent'], fields: [
    {name: 'eyebrow', kind: 'text'}, {name: 'title', kind: 'text'}, {name: 'body', kind: 'textarea'}, {name: 'buttons', kind: 'buttons', max: 3},
    {name: 'image', kind: 'image'}, {name: 'layout', kind: 'select', options: ['left', 'center', 'split', 'cover']}, {name: 'size', kind: 'select', options: SIZE}]},
  text: {tones: ['plain', 'soft', 'card', 'dark', 'accent'], fields: [
    {name: 'heading', kind: 'text'}, {name: 'body', kind: 'textarea'}, {name: 'buttons', kind: 'buttons', max: 3},
    {name: 'align', kind: 'select', options: ['left', 'center']}, {name: 'width', kind: 'select', options: ['narrow', 'wide']}]},
  image_text: {tones: ['plain', 'soft', 'card', 'dark', 'accent'], fields: [
    {name: 'image', kind: 'image'}, {name: 'eyebrow', kind: 'text'}, {name: 'heading', kind: 'text'}, {name: 'body', kind: 'textarea'},
    {name: 'buttons', kind: 'buttons', max: 2}, {name: 'side', kind: 'select', options: ['left', 'right']}]},
  image: {tones: ['plain', 'soft', 'dark'], fields: [
    {name: 'image', kind: 'image'}, {name: 'alt', kind: 'text'}, {name: 'caption', kind: 'text'}, {name: 'href', kind: 'href'},
    {name: 'size', kind: 'select', options: ['normal', 'wide', 'full']}]},
  gallery: {tones: ['plain', 'soft', 'card', 'dark'], fields: [
    {name: 'heading', kind: 'text'}, {name: 'body', kind: 'textarea'}, {name: 'columns', kind: 'select', options: ['2', '3', '4']},
    {name: 'images', kind: 'list', max: 24, fields: [{name: 'image', kind: 'image'}, {name: 'caption', kind: 'text'}, {name: 'href', kind: 'href'}]}]},
  products: {tones: ['plain', 'soft'], fields: [
    {name: 'heading', kind: 'text'}, {name: 'body', kind: 'textarea'}, {name: 'show', kind: 'products'},
    {name: 'layout', kind: 'select', options: ['list', 'grid']}, {name: 'showSpecs', kind: 'toggle'}]},
  art: {tones: ['plain', 'soft', 'dark'], fields: [
    {name: 'heading', kind: 'text'}, {name: 'body', kind: 'textarea'}, {name: 'categories', kind: 'toggle'},
    {name: 'limit', kind: 'number', min: 0, max: 60}, {name: 'layout', kind: 'select', options: ['masonry', 'grid']}, {name: 'buttons', kind: 'buttons', max: 2}]},
  steps: {tones: ['plain', 'soft', 'card', 'dark'], fields: [
    {name: 'heading', kind: 'text'}, {name: 'body', kind: 'textarea'}, {name: 'style', kind: 'select', options: ['cards', 'numbered']},
    {name: 'items', kind: 'list', max: 8, fields: [{name: 'icon', kind: 'icon'}, {name: 'title', kind: 'text'}, {name: 'body', kind: 'textarea'}]},
    {name: 'buttons', kind: 'buttons', max: 3}]},
  features: {tones: ['plain', 'soft', 'card', 'dark', 'accent'], fields: [
    {name: 'heading', kind: 'text'}, {name: 'body', kind: 'textarea'}, {name: 'columns', kind: 'select', options: ['2', '3', '4']},
    {name: 'items', kind: 'list', max: 12, fields: [{name: 'icon', kind: 'icon'}, {name: 'title', kind: 'text'}, {name: 'body', kind: 'textarea'}]}]},
  faq: {tones: ['plain', 'soft', 'card'], fields: [
    {name: 'heading', kind: 'text'}, {name: 'body', kind: 'textarea'},
    {name: 'items', kind: 'list', max: 40, fields: [{name: 'q', kind: 'text'}, {name: 'a', kind: 'textarea'}]}]},
  cta: {tones: ['dark', 'card', 'soft', 'accent', 'plain'], fields: [
    {name: 'icon', kind: 'icon'}, {name: 'heading', kind: 'text'}, {name: 'body', kind: 'textarea'}, {name: 'buttons', kind: 'buttons', max: 3}]},
  quote: {tones: ['plain', 'soft', 'card', 'dark', 'accent'], fields: [
    {name: 'text', kind: 'textarea'}, {name: 'author', kind: 'plain'}, {name: 'role', kind: 'text'}, {name: 'image', kind: 'image'}]},
  contact: {tones: ['plain', 'soft', 'card', 'dark'], fields: [
    {name: 'heading', kind: 'text'}, {name: 'body', kind: 'textarea'}, {name: 'fallback', kind: 'textarea'}, {name: 'showEmail', kind: 'toggle'},
    {name: 'buttons', kind: 'buttons', max: 2}]},
  spacer: {tones: ['plain'], fields: [{name: 'size', kind: 'select', options: SIZE}, {name: 'line', kind: 'toggle'}]},
};
export const BLOCK_TYPES = Object.keys(BLOCKS) as BlockType[];

/** Icons an editor can pick (lucide names, mapped to components in blocks.tsx). */
export const ICONS = ['PackageCheck', 'Plug', 'Images', 'Wifi', 'Monitor', 'MonitorSmartphone', 'Smartphone', 'Palette', 'Brush', 'Frame', 'Layers',
  'Sparkles', 'Star', 'Heart', 'Sun', 'Moon', 'Clock', 'Leaf', 'Gift', 'House', 'Truck', 'ShieldCheck', 'MessageCircle', 'Mail', 'Phone', 'MapPin',
  'ChartLine', 'Wallet'] as const;

/** A fresh block of a type, with sensible empty values. */
export function newBlock(type: BlockType): Block {
  const base: Block = {id: uid(), type, tone: BLOCKS[type].tones[0]};
  const values: Record<BlockType, Partial<Block>> = {
    galaxy: {eyebrow: {}, title: {zh: '标题', en: 'Title'}, body: {}, moments: [], buttons: [], showCount: true, showHint: true},
    hero: {eyebrow: {}, title: {zh: '新的标题', en: 'A new headline'}, body: {}, buttons: [], image: '', layout: 'left', size: 'medium'},
    text: {heading: {zh: '小标题', en: 'Heading'}, body: {zh: '在这里写正文。', en: 'Write the text here.'}, buttons: [], align: 'left', width: 'narrow'},
    image_text: {image: '', eyebrow: {}, heading: {zh: '小标题', en: 'Heading'}, body: {}, buttons: [], side: 'left'},
    image: {image: '', alt: {}, caption: {}, href: '', size: 'wide'},
    gallery: {heading: {}, body: {}, columns: '3', images: []},
    products: {heading: {}, body: {}, show: [], layout: 'grid', showSpecs: false},
    art: {heading: {}, body: {}, categories: true, limit: 12, layout: 'masonry', buttons: []},
    steps: {heading: {zh: '怎么做', en: 'How it works'}, body: {}, style: 'cards', items: [], buttons: []},
    features: {heading: {}, body: {}, columns: '3', items: []},
    faq: {heading: {zh: '常见问题', en: 'Questions'}, body: {}, items: []},
    cta: {icon: '', heading: {zh: '准备好了吗？', en: 'Ready?'}, body: {}, buttons: [{label: {zh: '选购画框', en: 'Shop frames'}, href: '/frames', style: 'primary'}]},
    quote: {text: {}, author: '', role: {}, image: ''},
    contact: {heading: {zh: '联系我们', en: 'Contact us'}, body: {}, fallback: {}, showEmail: true, buttons: []},
    spacer: {size: 'medium', line: false},
  };
  return {...base, ...values[type]};
}

export const uid = () => Math.random().toString(36).slice(2, 10);

// ---------------------------------------------------------------- text and links

/** Text in the page's language, falling back to the other one. */
export const tx = (value: L | string | undefined | null, locale: string): string =>
  typeof value === 'string' ? value : !value ? '' : (locale === 'zh' ? value.zh || value.en : value.en || value.zh) || '';

/** Same rules as the API: a website path, an anchor, the web, e-mail, phone, or console:/path on the content console. */
export const SAFE_LINK = /^(?:tel:[+0-9 ()-]{3,30}|(?:\/(?![/\\])|#|https?:\/\/|mailto:|console:\/(?![/\\]))[^\s<>"'`\\]*)$/;

/** Turn an editor link into an address: website paths get the language prefix, console: paths go to the console. */
export function resolveHref(href: string | undefined, locale: string, toConsole: (path: string) => string): string {
  if (!href || !SAFE_LINK.test(href)) return '#';
  if (href.startsWith('console:')) return toConsole(`/${locale}${href.slice(8)}`);
  if (/^\/(zh|en)(?=\/|\?|#|$)/.test(href)) return href;
  if (href.startsWith('/')) return `/${locale}${href === '/' ? '' : href}`;
  return href;
}
export const isExternal = (href: string) => /^https?:\/\//.test(href);

/** Pages an editor can link to, for the link picker. */
export const PAGE_LINKS = ['/', '/frames', '/art', '/artists', '/help', '/help#faq', '/help#setup', '/setup', '/frame', '/owner', '/signin', '/north-america', 'console:/console?mode=artist', 'console:/console'];

// ---------------------------------------------------------------- theme

export const PRESETS: Record<string, Omit<Theme, 'preset'>> = {
  gallery: {background: '#f6f3ee', surface: '#ffffff', ink: '#1d2422', accent: '#b86c4b', button: '#1d2422', headingFont: 'serif', bodyFont: 'sans', radius: 'soft'},
  minimal: {background: '#ffffff', surface: '#f4f4f2', ink: '#111111', accent: '#111111', button: '#111111', headingFont: 'sans', bodyFont: 'sans', radius: 'square'},
  warm: {background: '#fbf3e8', surface: '#fffaf2', ink: '#3b2a1e', accent: '#c0622f', button: '#c0622f', headingFont: 'serif', bodyFont: 'sans', radius: 'round'},
  garden: {background: '#f1f4ee', surface: '#ffffff', ink: '#1f3a2e', accent: '#5b8a5f', button: '#2f5d46', headingFont: 'serif', bodyFont: 'sans', radius: 'soft'},
  night: {background: '#11171c', surface: '#1a232a', ink: '#eef0ec', accent: '#e9b48f', button: '#e9b48f', headingFont: 'serif', bodyFont: 'sans', radius: 'soft'},
};

const HEX = /^#[0-9a-fA-F]{6}$/;
const rgb = (hex: string) => [1, 3, 5].map(i => parseInt(hex.slice(i, i + 2), 16) / 255);
/** Relative luminance (WCAG). */
export function luminance(hex: string): number {
  if (!HEX.test(hex)) return 1;
  const [r, g, b] = rgb(hex).map(c => (c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4));
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
}
/** Readable text on a colour: near-black or near-white. */
export const textOn = (hex: string) => (luminance(hex) > 0.4 ? '#141917' : '#ffffff');
export function contrast(a: string, b: string): number {
  const [x, y] = [luminance(a), luminance(b)].sort((m, n) => n - m);
  return (x + 0.05) / (y + 0.05);
}

const SERIF = '"Songti SC","STSong","Noto Serif SC","Source Han Serif SC","Noto Serif CJK SC",Georgia,"Times New Roman",serif';
const SANS = 'var(--font-sans, -apple-system, BlinkMacSystemFont, "PingFang SC", "Microsoft YaHei", "Segoe UI", sans-serif)';
const RADIUS = {square: ['4px', '3px', '6px'], soft: ['22px', '999px', '14px'], round: ['30px', '999px', '20px']};

/** CSS custom properties for the website root, derived from the theme's five colours. */
export function themeStyle(theme: Theme): Record<string, string> {
  const pick = (value: string, fallback: string) => (HEX.test(value) ? value : fallback);
  const d = PRESETS.gallery;
  const bg = pick(theme.background, d.background), ink = pick(theme.ink, d.ink), card = pick(theme.surface, d.surface);
  const accent = pick(theme.accent, d.accent), button = pick(theme.button, d.button);
  const [cardRadius, buttonRadius, smallRadius] = RADIUS[theme.radius] || RADIUS.soft;
  const mix = (share: number) => `color-mix(in srgb, ${ink} ${share}%, ${bg})`;
  return {
    '--bg-c': bg, '--ink-c': ink, '--accent-c': accent,
    '--paper': bg, '--paper-2': mix(5), '--card': card, '--ink-2': ink, '--soft': mix(72), '--faint': mix(50), '--rule': mix(12), '--rule-2': mix(8),
    '--line': mix(20), '--clay': accent, '--accent-ink': textOn(accent), '--btn': button, '--btn-ink': textOn(button),
    '--serif': theme.headingFont === 'sans' ? SANS : SERIF, '--body-font': theme.bodyFont === 'serif' ? SERIF : SANS,
    '--r-card': cardRadius, '--r-button': buttonRadius, '--r-small': smallRadius, 'colorScheme': luminance(bg) < 0.2 ? 'dark' : 'light',
  };
}

// ---------------------------------------------------------------- labels (text overrides)

/** Website texts that are not part of a block, grouped for the editor's "Words & buttons" tab. */
export const LABEL_GROUPS: {group: string; keys: string[]}[] = [
  {group: 'frames', keys: ['framesBuy', 'framesPreorder', 'stock_in_stock', 'stock_preorder', 'stock_sold_out', 'framesNone']},
  {group: 'buy', keys: ['buyMetaTitle', 'buyBack', 'buySummary', 'buyPreorderNote', 'buyQuantity', 'buyUnitPrice', 'buyPayNote', 'buySignInTitle',
    'buySignInBody', 'buyCreateAccount', 'buySignupClosed', 'buyDeliveryTitle', 'buyName', 'buyPhone', 'buyAddress', 'buyNote', 'buyNotePlaceholder',
    'buyPlace', 'buyPlaceHint', 'buyDoneTitle', 'buyDoneBody', 'buyViewOrders', 'buyBackToFrames']},
  {group: 'orders', keys: ['ordersNone', 'ordersShop', 'orderNewHint', 'orderCancel', 'orderCancelConfirm', 'orderStatus_new', 'orderStatus_confirmed',
    'orderStatus_shipped', 'orderStatus_delivered', 'orderCancelledByYou', 'orderCancelledByUs', 'orderTracking']},
  {group: 'signin', keys: ['authLoginTitle', 'authLoginHint', 'authBuyerSignupTitle', 'authBuyerSignupHint', 'authCreateBuyer', 'authHaveAccount',
    'authHomeName', 'authHomePlaceholder', 'authSignIn', 'authCreate', 'authSetupFrame', 'authSetupFrameClosed', 'authSwitchTitle_owner', 'authSwitchWhy_owner']},
  {group: 'setup', keys: ['setupTitle', 'setupIntro', 'setupCode', 'setupCodeHint', 'setupFrameName', 'setupFrameNamePlaceholder', 'setupContinue',
    'setupNoCode', 'setupNoCodeBody', 'setupFound', 'setupAddTitle', 'setupAddBody', 'setupAddButton', 'setupHomeTitle', 'setupHomeBody', 'setupHomeButton',
    'setupCreateTitle', 'setupCreateBody', 'setupLoginTitle', 'setupLoginBody', 'setupCreateButton', 'setupLoginButton', 'setupDoneTitle', 'setupDoneBody',
    'setupOpenFrames']},
  {group: 'galaxy', keys: ['landingCount', 'landingHint', 'landingFocusText', 'landingFocusBuy', 'landingFocusSend', 'landingBack']},
  {group: 'art', keys: ['artAll', 'artNone']},
];

/** Placeholders like {name} that a text must keep. */
export const placeholders = (text: string) => (text.match(/\{[a-zA-Z_]+\}/g) || []).sort().join(',');

/** Messages with the site's text overrides applied (an override that drops a placeholder is ignored). */
export function withLabels<T extends Record<string, unknown>>(messages: T, labels: Record<string, L> | undefined, locale: string): T {
  if (!labels) return messages;
  const out: Record<string, unknown> = {...messages};
  for (const [key, value] of Object.entries(labels)) {
    const text = (locale === 'zh' ? value.zh : value.en)?.trim();
    const base = messages[key];
    if (text && typeof base === 'string' && placeholders(text) === placeholders(base)) out[key] = text;
  }
  return out as T;
}

/** Address of a page without the language: built-in pages have their own, custom ones live under /p/. */
export const pagePath = (slug: string) => (slug === 'home' ? '/' : ['frames', 'art', 'artists', 'membership', 'help', 'terms', 'privacy'].includes(slug) ? `/${slug}` : `/p/${slug}`);
