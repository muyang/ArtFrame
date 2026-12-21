import type {Metadata} from 'next';
import {connection} from 'next/server';
import {NextIntlClientProvider, hasLocale} from 'next-intl';
import {getMessages, setRequestLocale} from 'next-intl/server';
import {notFound} from 'next/navigation';
import {routing} from '@/i18n/routing';
import {Sites, SitesProvider} from '@/lib/site';
import RefCapture from '@/components/shell/ref-capture';
import '../globals.css';
import '../gallery.css';

/** Absolute http(s) origin from the environment, or '' (read per request so one build can be deployed anywhere). */
function origin(value: string | undefined): string {
  const clean = (value || '').trim().replace(/\/$/, '');
  return /^https?:\/\/[^\s"'<>]+$/.test(clean) ? clean : '';
}

/** Which website this process serves (ARTFRAME_SITE) and where the other one lives. */
function sites(): Sites {
  const site = process.env.ARTFRAME_SITE;
  return {site: site === 'store' || site === 'console' ? site : 'all', store: origin(process.env.ARTFRAME_STORE_URL), console: origin(process.env.ARTFRAME_CONSOLE_URL)};
}

export async function generateMetadata(): Promise<Metadata> {
  await connection();
  return sites().site === 'console'
    ? {title: 'Miowl ArtFrame Console · 内容管理后台', description: 'Content console for artists and the Miowl ArtFrame team', robots: {index: false, follow: false}}
    : {title: 'Miowl ArtFrame · Art for every space', description: 'Miowl ArtFrame 数字艺术相框 · Digital art frames and a living art library'};
}

export default async function LocaleLayout({children, params}: {children: React.ReactNode; params: Promise<{locale: string}>}) {
  const {locale} = await params;
  if (!hasLocale(routing.locales, locale)) notFound();
  setRequestLocale(locale);
  await connection();
  const messages = await getMessages();
  const config = `window.__ARTFRAME_API__=${JSON.stringify(origin(process.env.ARTFRAME_PUBLIC_API_URL))};`;
  return <html lang={locale}><head><script dangerouslySetInnerHTML={{__html: config}}/></head>
    <body><NextIntlClientProvider messages={messages}><SitesProvider value={sites()}><RefCapture/>{children}</SitesProvider></NextIntlClientProvider></body></html>;
}
