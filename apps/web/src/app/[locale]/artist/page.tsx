import AuthGate from '@/components/auth-gate';
import ArtistPortal from '@/components/portals/artist-portal';
export default function ArtistPage() {return <AuthGate portal="artist"><ArtistPortal/></AuthGate>;}
