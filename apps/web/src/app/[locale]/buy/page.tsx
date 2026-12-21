import type {Metadata} from 'next';
import {getTranslations} from 'next-intl/server';
import BuyPage from '@/components/store/buy-page';
import {WebsiteProvider} from '@/components/store/site-context';
import {getWebsite} from '@/lib/website-server';

export async function generateMetadata({params}: {params: Promise<{locale: string}>}): Promise<Metadata> {
  const {locale} = await params;
  const [t, {site}] = await Promise.all([getTranslations({locale}), getWebsite()]);
  return {title: `${t('buyMetaTitle')} · ${site.brand.name || 'Miowl ArtFrame'}`};
}

export default async function Page() {
  const {site} = await getWebsite();
  return <WebsiteProvider site={site}><BuyPage/></WebsiteProvider>;
}
