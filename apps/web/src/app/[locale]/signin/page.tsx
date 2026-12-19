import {redirect} from 'next/navigation';
import AuthGate from '@/components/auth-gate';
import PortalHome from '@/components/portals/portal-home';

/** Buyer website sign-in or registration (?mode=register); afterwards ?next= or My frames. Artists join on the console. */
export default async function Page({params, searchParams}: {params: Promise<{locale: string}>; searchParams: Promise<{mode?: string}>}) {
  const [{locale}, {mode}] = await Promise.all([params, searchParams]);
  if (mode === 'artist') {
    const console = (process.env.ARTFRAME_CONSOLE_URL || '').trim().replace(/\/$/, '');
    redirect(`${process.env.ARTFRAME_SITE === 'store' && /^https?:\/\/[^\s"'<>]+$/.test(console) ? console : ''}/${locale}/console?mode=artist`);
  }
  // portal="owner": an account without frames (an artist or team account signed in on the console) sees this sign-in page
  // with a note about that account, not a "no access" page.
  return <AuthGate site="store" portal="owner" mode={mode === 'register' ? 'register' : undefined}><PortalHome site="store"/></AuthGate>;
}
