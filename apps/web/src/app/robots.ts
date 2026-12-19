import type {MetadataRoute} from 'next';
import {connection} from 'next/server';
import {getSeo, isConsoleSite, storeBase} from '@/lib/website-server';

/** Crawlers of AI assistants and answer engines; allowed or refused together from the console (Search & AI answers). */
const AI_CRAWLERS = ['GPTBot', 'OAI-SearchBot', 'ChatGPT-User', 'ClaudeBot', 'Claude-SearchBot', 'Claude-User', 'PerplexityBot', 'Perplexity-User', 'Google-Extended',
  'Applebot-Extended', 'Bytespider', 'CCBot', 'Amazonbot', 'meta-externalagent'];
/** Signed-in and one-off pages nobody should find through a search engine. */
const PRIVATE = ['/api/', '/media/', '/*/owner', '/*/setup', '/*/buy', '/*/signin', '/*/reset', '/*/invite', '/*/frame', '/*/console', '/*/artist', '/*/admin', '/*/ops'];

export default async function robots(): Promise<MetadataRoute.Robots> {
  await connection();
  if (isConsoleSite()) return {rules: {userAgent: '*', disallow: '/'}};
  const seo = await getSeo();
  if (!seo.indexing) return {rules: {userAgent: '*', disallow: '/'}};
  const base = await storeBase(seo);
  return {
    rules: [
      {userAgent: '*', allow: '/', disallow: PRIVATE},
      seo.ai_crawlers === 'allow' ? {userAgent: AI_CRAWLERS, allow: '/', disallow: PRIVATE} : {userAgent: AI_CRAWLERS, disallow: '/'},
    ],
    ...(base ? {sitemap: `${base}/sitemap.xml`, host: base} : {}),
  };
}
