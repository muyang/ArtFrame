import type {Metadata} from 'next';
import WebsitePage, {websiteMetadata} from '@/components/store/website-page';

export async function generateMetadata({params}: {params: Promise<{locale: string}>}): Promise<Metadata> {
  return websiteMetadata('membership', (await params).locale);
}

/** Built-in website page; its blocks are edited in the content console (Website). */
export default function Page() {return <WebsitePage slug="membership"/>;}
