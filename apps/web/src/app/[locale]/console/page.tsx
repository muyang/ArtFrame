import AuthGate from '@/components/auth-gate';
import PortalHome from '@/components/portals/portal-home';

/** Content console home: sign in (or join as an artist with ?mode=artist), then continue to the artist, admin or ops portal. */
export default async function Page({searchParams}: {searchParams: Promise<{mode?: string}>}) {
  const {mode} = await searchParams;
  return <AuthGate site="console" mode={mode === 'artist' ? 'artist' : undefined}><PortalHome site="console"/></AuthGate>;
}
