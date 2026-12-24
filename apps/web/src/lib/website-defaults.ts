/**
 * The buyer website as designed, used whenever the site settings or a built-in page have not been edited (or were reset).
 * Texts come from the message files, so both languages stay in one place. Imported by server pages and the editor only.
 */
import en from '../../messages/en.json';
import zh from '../../messages/zh.json';
import {Block, L, PageDoc, PRESETS, SiteDoc, Website} from './website';

type Key = keyof typeof en & keyof typeof zh;
const m = (key: Key): L => ({zh: zh[key], en: en[key]});
const button = (key: Key, href: string, style: 'primary' | 'secondary' | 'link' = 'primary') => ({label: m(key), href, style});

export const DEFAULT_SITE: SiteDoc = {
  theme: {preset: 'gallery', ...PRESETS.gallery},
  brand: {name: 'Miowl', dot: true, image: '', tagline: m('storeFooterTagline')},
  nav: {
    items: [{label: m('storeNav_frames'), href: '/frames'}, {label: m('storeNav_art'), href: '/art'}, {label: m('storeNav_artists'), href: '/artists'},
      {label: m('storeNav_spaces'), href: '/spaces'},
      {label: {zh: '北美价格测试', en: 'North America'}, href: '/en/north-america'}, {label: m('storeNav_help'), href: '/help'}],
    account: {signedOut: m('storeSignIn'), signedIn: m('storeMyFrames')},
    language: true,
  },
  footer: {
    columns: [
      {title: m('storeFooterShop'), links: [{label: m('storeNav_frames'), href: '/frames'}, {label: m('storeNav_art'), href: '/art'}, {label: m('storeNav_spaces'), href: '/spaces'}, {label: {zh: '北美会员价格测试', en: 'North America price test'}, href: '/en/north-america'}, {label: m('storeTryScreen'), href: '/frame'}]},
      {title: m('storeFooterHelp'), links: [{label: m('storeSetupLink'), href: '/setup'}, {label: m('helpSetupTitle'), href: '/help#setup'}, {label: m('helpFaqTitle'), href: '/help#faq'}]},
      {title: m('storeFooterArtists'), links: [{label: m('storeFooterProgramme'), href: '/artists'}, {label: m('storeFooterJoin'), href: 'console:/console?mode=artist'},
        {label: m('storeFooterConsole'), href: 'console:/console'}]},
      {title: m('storeFooterLegal'), links: [{label: m('storeNav_membership'), href: '/frames#membership'}, {label: m('storeTerms'), href: '/terms'}, {label: m('storePrivacy'), href: '/privacy'}]},
    ],
    showEmail: true,
    note: {},
  },
  banner: {enabled: false, text: {}, href: '', tone: 'accent'},
  seo: {title: {zh: 'Miowl · 让艺术，住进生活', en: 'Miowl · Art for every space'}, description: m('landingMetaDescription')},
  labels: {},
};

const intro = (id: string, eyebrow: Key, title: Key, body?: Key): Block =>
  ({id, type: 'hero', tone: 'plain', layout: 'left', size: 'small', eyebrow: m(eyebrow), title: m(title), body: body ? m(body) : {}, buttons: [], image: ''});

/** The membership explanation and its steps; shared by the old membership page and the frames page. */
const membershipGives = (): Block => ({
  id: 'gives', type: 'features', tone: 'soft', heading: m('memGivesTitle'), body: {}, columns: '3', items: [
    {icon: 'Brush', title: m('memGive1Title'), body: m('memGive1Body')},
    {icon: 'Sparkles', title: m('memGive2Title'), body: m('memGive2Body')},
    {icon: 'Images', title: m('memGive3Title'), body: m('memGive3Body')}],
});
const membershipHow = (): Block => ({
  id: 'how', type: 'steps', tone: 'plain', heading: m('memHowTitle'), body: {}, style: 'numbered', buttons: [],
  items: ([1, 2, 3] as const).map(n => ({icon: '', title: m(`memHow${n}Title`), body: m(`memHow${n}Body`)})),
});
const membershipBand = (): Block => ({
  id: 'band', type: 'cta', tone: 'dark', icon: '', heading: m('memBandTitle'), body: m('memBandBody'), buttons: [button('artGetFrame', '/frames')],
});

export const DEFAULT_PAGES: Record<string, PageDoc> = {
  home: {title: m('landingMetaTitle'), description: m('landingMetaDescription'), blocks: [{
    id: 'galaxy', type: 'galaxy', tone: 'dark', eyebrow: m('landingEyebrow'), title: m('landingTitle'), body: m('landingBody'),
    moments: [{time: '07:30', mood: 'morning', text: m('landingMoment_morning')}, {time: '15:00', mood: 'afternoon', text: m('landingMoment_afternoon')},
      {time: '19:30', mood: 'evening', text: m('landingMoment_evening')}, {time: '23:00', mood: 'night', text: m('landingMoment_night')}],
    buttons: [button('landingShop', '/frames'), button('landingBrowseArt', '/art', 'secondary')], showCount: true, showHint: true,
  }]},
  frames: {title: m('storeNav_frames'), description: m('framesBody'), blocks: [
    intro('intro', 'framesEyebrow', 'framesTitle', 'framesBody'),
    {id: 'products', type: 'products', tone: 'plain', heading: {}, body: {}, show: [], layout: 'list', showSpecs: true},
    {id: 'membership', type: 'hero', tone: 'soft', layout: 'left', size: 'small', anchor: 'membership', eyebrow: m('memEyebrow'),
      title: m('memTitle'), body: m('memBody'), buttons: [], image: ''},
    membershipGives(),
    membershipHow(),
    {id: 'steps', type: 'steps', tone: 'plain', heading: m('stepsTitle'), body: {}, style: 'cards', items: [
      {icon: 'PackageCheck', title: m('step1Title'), body: m('step1Body')}, {icon: 'Plug', title: m('step2Title'), body: m('step2Body')},
      {icon: 'Images', title: m('step3Title'), body: m('step3Body')}],
    buttons: [button('framesSeeArt', '/art', 'link'), button('framesQuestions', '/help', 'link')]},
  ]},
  art: {title: m('storeNav_art'), description: m('artBody'), blocks: [
    intro('intro', 'artEyebrow', 'artTitle', 'artBody'),
    {id: 'art', type: 'art', tone: 'plain', heading: {}, body: {}, categories: true, limit: 0, layout: 'masonry', buttons: []},
    // Where the art comes from: signed artists (PGC), the ArtFrame team's picks, and owners' own photos and creations (UGC).
    {id: 'sources', type: 'features', tone: 'soft', heading: m('artSourcesTitle'), body: {}, columns: '3', items: [
      {icon: 'Brush', title: m('artSourceArtistsTitle'), body: m('artSourceArtistsBody')},
      {icon: 'Sparkles', title: m('artSourceTeamTitle'), body: m('artSourceTeamBody')},
      {icon: 'Images', title: m('artSourceOwnTitle'), body: m('artSourceOwnBody')}]},
    {id: 'band', type: 'cta', tone: 'dark', icon: '', heading: m('artBandTitle'), body: m('artBandBody'), buttons: [button('artGetFrame', '/frames')]},
    {id: 'artists', type: 'cta', tone: 'card', icon: 'Brush', heading: m('artArtistTitle'), body: m('artArtistBody'),
      buttons: [button('artArtistLearn', '/artists', 'secondary'), button('storeFooterJoin', 'console:/console?mode=artist', 'link')]},
  ]},
  artists: {title: m('storeNav_artists'), description: m('artistsDescription'), blocks: [
    {id: 'intro', type: 'hero', tone: 'plain', layout: 'left', size: 'medium', eyebrow: m('artistsEyebrow'), title: m('artistsTitle'), body: m('artistsBody'),
      buttons: [button('storeFooterJoin', 'console:/console?mode=artist'), button('artistsSignIn', 'console:/console', 'secondary')], image: ''},
    {id: 'how', type: 'steps', tone: 'plain', anchor: 'how', heading: m('artistsHowTitle'), body: {}, style: 'numbered', buttons: [],
      items: ([1, 2, 3, 4] as const).map(n => ({icon: '', title: m(`artistsHow${n}Title`), body: m(`artistsHow${n}Body`)}))},
    {id: 'keep', type: 'features', tone: 'soft', heading: m('artistsKeepTitle'), body: {}, columns: '3', items: [
      {icon: 'ShieldCheck', title: m('artistsKeep1Title'), body: m('artistsKeep1Body')},
      {icon: 'ChartLine', title: m('artistsKeep2Title'), body: m('artistsKeep2Body')},
      {icon: 'Wallet', title: m('artistsKeep3Title'), body: m('artistsKeep3Body')}]},
    {id: 'studio', type: 'cta', tone: 'dark', icon: 'Palette', heading: m('artistsBandTitle'), body: m('artistsBandBody'),
      buttons: [button('artistsOpenStudio', 'console:/console')]},
  ]},
  help: {title: m('storeNav_help'), description: m('helpTitle'), blocks: [
    intro('intro', 'helpEyebrow', 'helpTitle'),
    {id: 'setup', type: 'steps', tone: 'plain', anchor: 'setup', heading: m('helpSetupTitle'), body: {}, style: 'numbered', buttons: [button('helpSetupButton', '/setup')],
      items: ([1, 2, 3, 4] as const).map(n => ({icon: '', title: m(`helpSetup${n}Title`), body: m(`helpSetup${n}Body`)}))},
    {id: 'screen', type: 'cta', tone: 'card', icon: 'MonitorSmartphone', heading: m('helpScreenTitle'), body: m('helpScreenBody'),
      buttons: [button('storeTryScreen', '/frame', 'secondary')]},
    {id: 'faq', type: 'faq', tone: 'plain', anchor: 'faq', heading: m('helpFaqTitle'), body: {},
      items: (['pay', 'ship', 'cancel', 'art', 'photos', 'artists'] as const).map(k => ({q: m(`faq_${k}_q`), a: m(`faq_${k}_a`)}))},
    {id: 'contact', type: 'contact', tone: 'plain', anchor: 'contact', heading: m('helpContactTitle'), body: m('helpContactEmail'),
      fallback: m('helpContactInApp'), showEmail: true, buttons: []},
  ]},
  membership: {title: m('storeNav_membership'), description: m('memBody'), blocks: [
    {id: 'intro', type: 'hero', tone: 'plain', layout: 'left', size: 'medium', eyebrow: m('memEyebrow'), title: m('memTitle'), body: m('memBody'),
      buttons: [button('landingShop', '/frames'), button('storeSetupLink', '/setup', 'secondary')], image: ''},
    membershipGives(),
    membershipHow(),
    membershipBand(),
  ]},
  terms: {title: m('termsTitle'), description: m('termsIntro'), blocks: [
    intro('intro', 'storeFooterLegal', 'termsTitle', 'termsIntro'),
    ...([1, 2, 3, 4, 5] as const).map(n => ({id: `s${n}`, type: 'text' as const, tone: 'plain' as const, heading: m(`terms${n}Title`), body: m(`terms${n}Body`), buttons: [], align: 'left', width: 'narrow'})),
  ]},
  privacy: {title: m('privacyTitle'), description: m('privacyIntro'), blocks: [
    intro('intro', 'storeFooterLegal', 'privacyTitle', 'privacyIntro'),
    ...([1, 2, 3, 4, 5] as const).map(n => ({id: `s${n}`, type: 'text' as const, tone: 'plain' as const, heading: m(`privacy${n}Title`), body: m(`privacy${n}Body`), buttons: [], align: 'left', width: 'narrow'})),
  ]},
};

export const BUILTIN_PAGES = ['home', 'frames', 'art', 'artists', 'membership', 'help', 'terms', 'privacy'] as const;

/** Published site settings over the defaults, section by section (so settings added later get their default). */
export function resolveSite(published: Partial<SiteDoc> | null | undefined): SiteDoc {
  if (!published) return DEFAULT_SITE;
  const d = DEFAULT_SITE;
  return {
    theme: {...d.theme, ...published.theme}, brand: {...d.brand, ...published.brand},
    nav: {...d.nav, ...published.nav, account: {...d.nav.account, ...published.nav?.account}},
    footer: {...d.footer, ...published.footer}, banner: {...d.banner, ...published.banner}, seo: {...d.seo, ...published.seo},
    labels: published.labels || {},
  };
}

/** A page: published content, else the built-in default (custom pages have no default). */
export function resolvePage(slug: string, published: PageDoc | null | undefined): PageDoc | null {
  return published || DEFAULT_PAGES[slug] || null;
}

export function resolveWebsite(raw: {site: Partial<SiteDoc> | null; pages: Record<string, PageDoc | null>} | null): Website {
  const pages: Record<string, PageDoc | null> = {};
  for (const slug of BUILTIN_PAGES) pages[slug] = resolvePage(slug, raw?.pages?.[slug]);
  for (const [slug, page] of Object.entries(raw?.pages || {})) if (!(slug in pages)) pages[slug] = page;
  return {site: resolveSite(raw?.site), pages};
}

/** Original texts in both languages, for the editor's "Words & buttons" (shown as placeholders). */
export const MESSAGES = {zh, en} as unknown as Record<'zh' | 'en', Record<string, string>>;
