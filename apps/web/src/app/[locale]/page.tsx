import type {Metadata} from 'next';
import WebsitePage, {websiteMetadata} from '@/components/store/website-page';

export async function generateMetadata({params}: {params: Promise<{locale: string}>}): Promise<Metadata> {
  return websiteMetadata('home', (await params).locale);
}

/** Public homepage (the galaxy, as edited in the content console). Sign-in lives at /[locale]/signin. */
export default function Page() {return <WebsitePage slug="home"/>;}
