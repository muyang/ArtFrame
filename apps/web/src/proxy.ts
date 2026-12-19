import createMiddleware from 'next-intl/middleware';
import {NextRequest, NextResponse} from 'next/server';
import {routing} from './i18n/routing';

const intl = createMiddleware(routing);
/** First path segment after the locale -> the website that serves it. Anything else (home, reset) is served by both. */
const CONSOLE_PAGES = new Set(['console', 'artist', 'admin', 'ops']);
const STORE_PAGES = new Set(['frames', 'buy', 'art', 'artists', 'help', 'membership', 'terms', 'privacy', 'setup', 'p', 'owner', 'frame', 'invite']);

/**
 * Keeps the buyer website and the content console apart when ARTFRAME_SITE is set (read per request, so one build
 * serves both): a page that belongs to the other site redirects there (ARTFRAME_STORE_URL / ARTFRAME_CONSOLE_URL),
 * and the console's home and sign-in are its own.
 */
export default function proxy(request: NextRequest) {
  const site = process.env.ARTFRAME_SITE;
  if (site !== 'store' && site !== 'console') return intl(request);
  const {pathname, search} = request.nextUrl;
  const match = pathname.match(/^\/(zh|en)(?:\/([^/]*))?/);
  if (!match) return intl(request);
  const [, locale, section = ''] = match;
  const elsewhere = (base: string | undefined) => {
    const origin = (base || '').trim().replace(/\/$/, '');
    return /^https?:\/\//.test(origin) ? NextResponse.redirect(origin + pathname + search, 307) : new NextResponse('Not found', {status: 404});
  };
  if (site === 'store' && CONSOLE_PAGES.has(section)) return elsewhere(process.env.ARTFRAME_CONSOLE_URL);
  if (site === 'console') {
    if (STORE_PAGES.has(section)) return elsewhere(process.env.ARTFRAME_STORE_URL);
    if (section === '' || section === 'signin') return NextResponse.redirect(new URL(`/${locale}/console${search}`, request.url), 307);
  }
  return intl(request);
}
export const config = {matcher: ['/((?!api|media|_next|.*\\..*).*)']};
