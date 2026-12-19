'use client';
/** Live preview for the website editor: renders the drafts the editor hands over (localStorage, same origin) with the real
 *  website components. Links do not navigate away; nothing here is public until the editor publishes. */
import {useEffect, useState} from 'react';
import {NextIntlClientProvider, useLocale, useMessages} from 'next-intl';
import {PageDoc, SiteDoc, withLabels} from '@/lib/website';
import {GateWait} from '../../auth-gate';
import {WebsiteProvider} from '../../store/site-context';
import StorePage from '../../store/store-page';
import {PREVIEW_KEY} from './editor';

type Draft = {site: SiteDoc; page: PageDoc; slug: string; at: number};

function read(): Draft | null {
  try {return JSON.parse(window.localStorage.getItem(PREVIEW_KEY) || 'null');} catch {return null;}
}

export default function WebsitePreview() {
  const locale = useLocale();
  const messages = useMessages();
  const [draft, setDraft] = useState<Draft | null>(null);
  useEffect(() => {
    setDraft(read());
    const onStorage = (e: StorageEvent) => {if (e.key === PREVIEW_KEY) setDraft(read());};
    // Stay on the preview: links are shown but not followed (in-page anchors still scroll).
    const onClick = (e: MouseEvent) => {
      const link = (e.target as Element | null)?.closest?.('a');
      const target = link?.getAttribute('href') || '';
      if (!link) return;
      e.preventDefault();
      if (target.includes('#')) document.getElementById(target.split('#')[1])?.scrollIntoView({behavior: 'smooth'});
    };
    window.addEventListener('storage', onStorage);
    document.addEventListener('click', onClick, true);
    return () => {window.removeEventListener('storage', onStorage); document.removeEventListener('click', onClick, true);};
  }, []);
  if (!draft) return <GateWait/>;
  return <NextIntlClientProvider locale={locale} messages={withLabels(messages as Record<string, unknown>, draft.site.labels, locale) as typeof messages}>
    <WebsiteProvider site={draft.site} preview><StorePage key={draft.slug} page={draft.page} slug={draft.slug}/></WebsiteProvider>
  </NextIntlClientProvider>;
}
