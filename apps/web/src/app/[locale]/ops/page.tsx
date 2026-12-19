import AuthGate from '@/components/auth-gate';
import OpsPortal from '@/components/portals/ops-portal';
export default function OpsPage() {return <AuthGate portal="ops"><OpsPortal/></AuthGate>;}
