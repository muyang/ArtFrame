/**
 * Server side: the published website from the API, fetched when a page is rendered so the first paint already has the
 * edited content (no flash of the defaults). Cached in memory for a few seconds; if the API cannot be reached, the last
 * good copy (or the built-in defaults) is used so the website never fails because of it.
 */
import {headers} from 'next/headers';
import type {PageDoc, SiteDoc, Website} from './website';
import {resolveWebsite} from './website-defaults';

type Raw = {site: Partial<SiteDoc> | null; pages: Record<string, PageDoc | null>};
const TTL_MS = 5000;
let cache: {at: number; raw: Raw | null} = {at: 0, raw: null};
let pending: Promise<Raw | null> | null = null;

/** Where this server reaches the API: an internal address in Docker (ARTFRAME_INTERNAL_API_URL), else the proxy or public one. */
function apiOrigin(): string {
  for (const value of [process.env.ARTFRAME_INTERNAL_API_URL, process.env.API_ORIGIN, process.env.ARTFRAME_PUBLIC_API_URL]) {
    const clean = (value || '').trim().replace(/\/$/, '');
    if (/^https?:\/\/[^\s"'<>]+$/.test(clean)) return clean;
  }
  return 'http://127.0.0.1:8000';
}

async function load(): Promise<Raw | null> {
  try {
    const response = await fetch(`${apiOrigin()}/api/v1/website`, {cache: 'no-store', signal: AbortSignal.timeout(2500)});
    if (!response.ok) throw new Error(String(response.status));
    const raw = await response.json() as Raw;
    cache = {at: Date.now(), raw};
    return raw;
  } catch {
    cache = {at: Date.now() - TTL_MS + 1000, raw: cache.raw};   // retry in a second, keep the last good copy
    return cache.raw;
  }
}

export async function getWebsite(): Promise<Website> {
  if (Date.now() - cache.at < TTL_MS) return resolveWebsite(cache.raw);
  pending ??= load().finally(() => {pending = null;});
  return resolveWebsite(await pending);
}

/** Search and AI-answer settings from the console (Search & AI answers), with the same short cache. */
export type Seo = {site_url: string; indexing: boolean; keywords_zh: string; keywords_en: string; og_image: string; verification: {google: string; bing: string; baidu: string};
  ai_crawlers: 'allow' | 'disallow'; llms_txt: boolean; organization: {name: string; legal_name: string; founded: string; region: string; same_as: string[]};
  facts_zh: string; facts_en: string; qa: {q_zh: string; a_zh: string; q_en: string; a_en: string}[]};
const SEO_DEFAULT: Seo = {site_url: '', indexing: true, keywords_zh: '', keywords_en: '', og_image: '', verification: {google: '', bing: '', baidu: ''}, ai_crawlers: 'allow', llms_txt: true,
  organization: {name: 'Miowl ArtFrame', legal_name: '', founded: '', region: '', same_as: []}, facts_zh: '', facts_en: '', qa: []};
let seoCache: {at: number; value: Seo} = {at: 0, value: SEO_DEFAULT};

export async function getSeo(): Promise<Seo> {
  if (Date.now() - seoCache.at < TTL_MS) return seoCache.value;
  try {
    const response = await fetch(`${apiOrigin()}/api/v1/seo`, {cache: 'no-store', signal: AbortSignal.timeout(2500)});
    if (!response.ok) throw new Error(String(response.status));
    seoCache = {at: Date.now(), value: {...SEO_DEFAULT, ...(await response.json() as Seo)}};
  } catch {
    seoCache = {at: Date.now() - TTL_MS + 1000, value: seoCache.value};
  }
  return seoCache.value;
}

/** Public JSON from the API for server-rendered extras (products for structured data); null when unreachable. */
export async function apiJson<T>(path: string): Promise<T | null> {
  try {
    const response = await fetch(`${apiOrigin()}/api/v1${path}`, {cache: 'no-store', signal: AbortSignal.timeout(2500)});
    return response.ok ? await response.json() as T : null;
  } catch {return null;}
}

/** The store's public origin: the console setting, else ARTFRAME_STORE_URL, else the address this request came to. */
export async function storeBase(seo: Seo): Promise<string> {
  const env = (process.env.ARTFRAME_STORE_URL || '').trim().replace(/\/$/, '');
  if (seo.site_url) return seo.site_url;
  if (/^https?:\/\/[^\s"'<>]+$/.test(env)) return env;
  const h = await headers();
  const host = (h.get('x-forwarded-host') || h.get('host') || '').split(',')[0].trim();
  const proto = (h.get('x-forwarded-proto') || 'http').split(',')[0].trim();
  return /^[A-Za-z0-9.:\[\]-]+$/.test(host) && /^https?$/.test(proto) ? `${proto}://${host}` : '';
}
export const isConsoleSite = () => process.env.ARTFRAME_SITE === 'console';
