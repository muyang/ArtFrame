/** Server side of a website page: load the published website, then render the page with its site settings and structured data. */
import type {Metadata} from 'next';
import {notFound} from 'next/navigation';
import {getLocale} from 'next-intl/server';
import {pagePath, PageDoc, tx} from '@/lib/website';
import {apiJson, getSeo, getWebsite, Seo, storeBase} from '@/lib/website-server';
import {WebsiteProvider} from './site-context';
import StorePage from './store-page';

const LOCALES = ['zh', 'en'] as const;
const url = (base: string, locale: string, slug: string) => `${base}/${locale}${pagePath(slug) === '/' ? '' : pagePath(slug)}`;
const absolute = (base: string, value: string) => (/^https?:/.test(value) ? value : base && value ? base + value : '');

export async function websiteMetadata(slug: string, locale: string): Promise<Metadata> {
  const [{site, pages}, seo] = await Promise.all([getWebsite(), getSeo()]);
  const page = pages[slug];
  if (!page) return {};
  const brand = site.brand.name || 'Miowl ArtFrame';
  const title = tx(page.title, locale);
  const fullTitle = slug === 'home' ? tx(site.seo.title, locale) || title || brand : title ? `${title} · ${brand}` : brand;
  const description = tx(page.description, locale) || tx(site.seo.description, locale) || undefined;
  const base = await storeBase(seo);
  const image = absolute(base, seo.og_image);
  const keywords = (locale === 'zh' ? seo.keywords_zh : seo.keywords_en).split(/[,，]/).map(k => k.trim()).filter(Boolean);
  const other: Record<string, string> = {};
  if (seo.verification.bing) other['msvalidate.01'] = seo.verification.bing;
  if (seo.verification.baidu) other['baidu-site-verification'] = seo.verification.baidu;
  return {
    title: fullTitle, description,
    ...(keywords.length ? {keywords} : {}),
    ...(base ? {metadataBase: new URL(base), alternates: {canonical: url(base, locale, slug),
      languages: {'zh-CN': url(base, 'zh', slug), en: url(base, 'en', slug), 'x-default': url(base, 'zh', slug)}}} : {}),
    openGraph: {title: fullTitle, description, siteName: brand, type: 'website', locale: locale === 'zh' ? 'zh_CN' : 'en_US',
      ...(base ? {url: url(base, locale, slug)} : {}), ...(image ? {images: [image]} : {})},
    twitter: {card: image ? 'summary_large_image' : 'summary', title: fullTitle, description},
    robots: seo.indexing ? {index: true, follow: true} : {index: false, follow: false},
    ...(seo.verification.google ? {verification: {google: seo.verification.google}} : {}),
    ...(Object.keys(other).length ? {other} : {}),
  };
}

type ProductRow = {id: string; name_zh: string; name_en: string; summary_zh: string; summary_en: string; price_cents: number; stock: string; concept?: boolean};

/** schema.org data that search engines and AI answer engines read: who we are, what we sell, the questions we answer. */
async function structuredData(slug: string, locale: string, page: PageDoc, brand: string, seo: Seo): Promise<object[]> {
  const base = await storeBase(seo), zh = locale === 'zh';
  const org = seo.organization, data: object[] = [];
  if (slug === 'home') {
    data.push({'@context': 'https://schema.org', '@type': 'Organization', name: org.name || brand, ...(org.legal_name ? {legalName: org.legal_name} : {}),
      ...(base ? {url: base} : {}), ...(org.founded ? {foundingDate: org.founded} : {}), ...(org.region ? {areaServed: org.region} : {}),
      ...(org.same_as.length ? {sameAs: org.same_as} : {}), ...((zh ? seo.facts_zh : seo.facts_en) ? {description: zh ? seo.facts_zh : seo.facts_en} : {})});
    data.push({'@context': 'https://schema.org', '@type': 'WebSite', name: brand, ...(base ? {url: `${base}/${locale}`} : {}), inLanguage: zh ? 'zh-CN' : 'en'});
  }
  if (slug === 'frames') {
    const products = await apiJson<{currency: string; items: ProductRow[]}>('/store/products');
    for (const p of products?.items || []) {
      const item: Record<string, unknown> = {'@context': 'https://schema.org', '@type': 'Product', name: zh ? p.name_zh : p.name_en,
        description: zh ? p.summary_zh : p.summary_en, brand: {'@type': 'Brand', name: brand}};
      // A concept prototype has no price or availability to advertise. Search engines should not treat
      // a trial registration as a purchasable offer.
      if (!p.concept) item.offers = {'@type': 'Offer', price: (p.price_cents / 100).toFixed(2), priceCurrency: products?.currency || 'CNY',
        availability: `https://schema.org/${p.stock === 'sold_out' ? 'OutOfStock' : p.stock === 'preorder' ? 'PreOrder' : 'InStock'}`,
        ...(base ? {url: `${base}/${locale}/buy?product=${p.id}`} : {})};
      data.push(item);
    }
  }
  if (slug === 'help') {
    const asked = page.blocks.filter(b => b.type === 'faq' && !b.hidden).flatMap(b => (b.items || []) as {q: unknown; a: unknown}[])
      .map(item => ({q: tx(item.q as string, locale), a: tx(item.a as string, locale)}));
    const extra = seo.qa.map(item => ({q: zh ? item.q_zh : item.q_en, a: zh ? item.a_zh : item.a_en}));
    const all = [...asked, ...extra].filter(item => item.q && item.a);
    if (all.length) data.push({'@context': 'https://schema.org', '@type': 'FAQPage',
      mainEntity: all.map(item => ({'@type': 'Question', name: item.q, acceptedAnswer: {'@type': 'Answer', text: item.a}}))});
  }
  return data;
}

export default async function WebsitePage({slug}: {slug: string}) {
  const locale = await getLocale();
  const [{site, pages}, seo] = await Promise.all([getWebsite(), getSeo()]);
  const page = pages[slug];
  if (!page) notFound();
  const data = await structuredData(slug, locale, page, site.brand.name || 'Miowl ArtFrame', seo);
  return <WebsiteProvider site={site}>
    {data.map((item, index) => <script key={index} type="application/ld+json" dangerouslySetInnerHTML={{__html: JSON.stringify(item).replace(/</g, '\\u003c')}}/>)}
    <StorePage page={page} slug={slug}/>
  </WebsiteProvider>;
}
