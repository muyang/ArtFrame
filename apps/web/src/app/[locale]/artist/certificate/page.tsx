import AuthGate from '@/components/auth-gate';
import {CertificatePage} from '@/components/portals/artist-insights';
/** Printable authorship certificate for one of the signed-in artist's works (?id=art_…). */
export default function ArtistCertificate() {return <AuthGate portal="artist"><CertificatePage/></AuthGate>;}
