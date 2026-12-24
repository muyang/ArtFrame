import {permanentRedirect} from 'next/navigation';

/** Membership now lives on the frames page; keep old links working. */
export default async function Page({params}: {params: Promise<{locale: string}>}) {
  const {locale} = await params;
  permanentRedirect(`/${locale}/frames#membership`);
}
