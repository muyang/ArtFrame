import type {Metadata} from 'next';
import {getTranslations} from 'next-intl/server';
import {getWebsite} from '@/lib/website-server';
import {WebsiteProvider} from '@/components/store/site-context';
import StoreShell from '@/components/store/store-shell';
import SpaceInquiry from '@/components/store/space-inquiry';

type Params = {params: Promise<{locale: string}>};

export async function generateMetadata({params}: Params): Promise<Metadata> {
  const {locale} = await params;
  const t = await getTranslations({locale});
  return {title: `${t('spacesMetaTitle')} · Miowl`, description: t('spacesMetaDescription')};
}

/** B2B space offer and inquiry form. */
export default async function Page() {
  const {site} = await getWebsite();
  return <WebsiteProvider site={site}><StoreShell current="/spaces"><SpaceInquiry/></StoreShell></WebsiteProvider>;
}
