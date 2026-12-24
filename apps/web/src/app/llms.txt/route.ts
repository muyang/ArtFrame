import {connection} from 'next/server';
import {pagePath, tx} from '@/lib/website';
import {apiJson, getSeo, getWebsite, isConsoleSite, storeBase} from '@/lib/website-server';

type ProductRow = {name_zh: string; name_en: string; summary_zh: string; summary_en: string; price_cents: number; concept?: boolean};

/** llms.txt: a plain summary of the store for AI assistants (brand facts, products, pages, questions and answers). */
export async function GET(request: Request) {
  await connection();
  const seo = await getSeo();
  if (isConsoleSite() || !seo.llms_txt || !seo.indexing || seo.ai_crawlers !== 'allow') return new Response('Not found', {status: 404});
  const [{site, pages}, products] = await Promise.all([getWebsite(), apiJson<{items: ProductRow[]}>('/store/products')]);
  const base = (await storeBase(seo)) || new URL(request.url).origin;
  const brand = seo.organization.name || site.brand.name || 'Miowl';
  const lines = [`# ${brand}`, '', `> ${tx(site.seo.description, 'en')}`, '', tx(site.seo.description, 'zh'), ''];
  const org = seo.organization;
  const about = [org.legal_name && `Legal name: ${org.legal_name}`, org.founded && `Founded: ${org.founded}`, org.region && `Region: ${org.region}`].filter(Boolean);
  if (about.length || seo.facts_en || seo.facts_zh) lines.push('## About', '', ...about.map(line => `- ${line}`), '', seo.facts_en, '', seo.facts_zh, '');
  if (products?.items.length) lines.push('## Products', '', ...products.items.map(p =>
    p.concept
      ? `- ${p.name_en} / ${p.name_zh}: concept prototype, not on sale; trial registration only. ${p.summary_en} ${p.summary_zh}`
      : `- ${p.name_en} / ${p.name_zh}: CNY ${(p.price_cents / 100).toFixed(2)}. ${p.summary_en} ${p.summary_zh}`), '');
  lines.push('## Pages', '');
  for (const [slug, page] of Object.entries(pages)) if (page && slug !== 'membership') {
    const path = pagePath(slug) === '/' ? '' : pagePath(slug);
    lines.push(`- [${tx(page.title, 'en') || slug}](${base}/en${path}): ${tx(page.description, 'en')}`, `- [${tx(page.title, 'zh') || slug}](${base}/zh${path}): ${tx(page.description, 'zh')}`);
  }
  const faq = (pages.help?.blocks || []).filter(b => b.type === 'faq' && !b.hidden).flatMap(b => (b.items || []) as {q: string; a: string}[]);
  const qa = [...faq.map(item => [tx(item.q, 'en'), tx(item.a, 'en'), tx(item.q, 'zh'), tx(item.a, 'zh')]), ...seo.qa.map(item => [item.q_en, item.a_en, item.q_zh, item.a_zh])];
  if (qa.length) {
    lines.push('', '## Questions and answers', '');
    for (const [qEn, aEn, qZh, aZh] of qa) {
      if (qEn && aEn) lines.push(`### ${qEn}`, '', aEn, '');
      if (qZh && aZh) lines.push(`### ${qZh}`, '', aZh, '');
    }
  }
  if (org.same_as.length) lines.push('## Official accounts', '', ...org.same_as.map(link => `- ${link}`), '');
  return new Response(lines.join('\n').replace(/\n{3,}/g, '\n\n'), {headers: {'Content-Type': 'text/plain; charset=utf-8', 'Cache-Control': 'public, max-age=300'}});
}
