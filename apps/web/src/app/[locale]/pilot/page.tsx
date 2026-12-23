import type {Metadata} from 'next';
import {getTranslations} from 'next-intl/server';
import PilotInvite from '@/components/pilot-invite';

export async function generateMetadata({params}: {params: Promise<{locale: string}>}): Promise<Metadata> {
  const {locale} = await params;
  const t = await getTranslations({locale});
  return {title: `${t('pilotInviteMetaTitle')} · Miowl`, robots: {index: false, follow: false}};
}

/** One-time pilot invitation landing page; the token is read in the client component. */
export default function Page() {return <PilotInvite/>;}
