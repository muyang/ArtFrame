import type {Metadata} from 'next';
import WebsitePreview from '@/components/portals/website/preview';

export const metadata: Metadata = {title: 'Preview · Miowl ArtFrame', robots: {index: false, follow: false}};

/** Website editor preview (content console only). Shows the editor's unpublished drafts from this browser. */
export default function Page() {return <WebsitePreview/>;}
