import type {Metadata} from 'next';
import {getTranslations} from 'next-intl/server';
import {redirect} from 'next/navigation';
import {getWebsite} from '@/lib/website-server';
import {WebsiteProvider} from '@/components/store/site-context';
import StoreShell from '@/components/store/store-shell';
import NorthAmericaPriceTest from '@/components/store/north-america-test';

type Params = {params: Promise<{locale: string}>};

export async function generateMetadata({params}: Params): Promise<Metadata> {
  const {locale} = await params;
  const t = await getTranslations({locale});
  return {title: `${t('naMetaTitle')} · Miowl`, description: t('naMetaDescription')};
}

/** English-language North America membership price test; the Chinese route redirects to it. */
export default async function Page({params}: Params) {
  const {locale} = await params;
  if (locale !== 'en') redirect('/en/north-america');
  const {site} = await getWebsite();
  return <WebsiteProvider site={site}><StoreShell current="/en/north-america"><NorthAmericaPriceTest/></StoreShell></WebsiteProvider>;
}
