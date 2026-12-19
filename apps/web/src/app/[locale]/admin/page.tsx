import AuthGate from '@/components/auth-gate';
import AdminPortal from '@/components/portals/admin-portal';
export default function AdminPage() {return <AuthGate portal="admin"><AdminPortal/></AuthGate>;}
