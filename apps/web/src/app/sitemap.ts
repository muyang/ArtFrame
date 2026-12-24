import type {MetadataRoute} from 'next';
import {connection} from 'next/server';
import {pagePath} from '@/lib/website';
import {getSeo, getWebsite, isConsoleSite, storeBase} from '@/lib/website-server';

/** Every public page of the store in both languages. Empty on the console and while indexing is switched off. */
export default async function sitemap(): Promise<MetadataRoute.Sitemap> {
  await connection();
  if (isConsoleSite()) return [];
  const [{pages}, seo] = await Promise.all([getWebsite(), getSeo()]);
  const base = await storeBase(seo);
  if (!base || !seo.indexing) return [];
  const at = (locale: string, slug: string) => `${base}/${locale}${pagePath(slug) === '/' ? '' : pagePath(slug)}`;
  return Object.entries(pages).filter(([slug, page]) => page && slug !== 'membership').map(([slug]) => ({
    url: at('zh', slug), changeFrequency: slug === 'home' || slug === 'art' ? 'weekly' as const : 'monthly' as const, priority: slug === 'home' ? 1 : slug === 'frames' ? 0.9 : 0.6,
    alternates: {languages: {'zh-CN': at('zh', slug), en: at('en', slug)}},
  }));
}
