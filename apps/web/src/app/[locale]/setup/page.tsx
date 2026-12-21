import type {Metadata} from 'next';
import {getTranslations} from 'next-intl/server';
import SetupPage from '@/components/store/setup-page';
import {WebsiteProvider} from '@/components/store/site-context';
import {getWebsite} from '@/lib/website-server';

export async function generateMetadata({params}: {params: Promise<{locale: string}>}): Promise<Metadata> {
  const {locale} = await params;
  const [t, {site}] = await Promise.all([getTranslations({locale}), getWebsite()]);
  return {title: `${t('setupTitle')} · ${site.brand.name || 'Miowl ArtFrame'}`, robots: {index: false}};
}

/** Set up a new frame with the code on its screen (and the account it belongs to). */
export default async function Page() {
  const {site} = await getWebsite();
  return <WebsiteProvider site={site}><SetupPage/></WebsiteProvider>;
}
