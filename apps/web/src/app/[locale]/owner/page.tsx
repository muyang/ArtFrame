import AuthGate from '@/components/auth-gate';
import OwnerPortal from '@/components/owner/owner-portal';
export default function OwnerPage() {return <AuthGate portal="owner"><OwnerPortal/></AuthGate>;}
