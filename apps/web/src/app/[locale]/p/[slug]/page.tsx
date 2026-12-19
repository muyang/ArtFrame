import type {Metadata} from 'next';
import WebsitePage, {websiteMetadata} from '@/components/store/website-page';

type Params = {params: Promise<{locale: string; slug: string}>};

export async function generateMetadata({params}: Params): Promise<Metadata> {
  const {locale, slug} = await params;
  return websiteMetadata(slug, locale);
}

/** A custom page made in the website editor (published pages only). */
export default async function Page({params}: Params) {
  const {slug} = await params;
  if (!/^[a-z0-9](?:[a-z0-9-]{0,38}[a-z0-9])?$/.test(slug) || ['home', 'frames', 'art', 'artists', 'membership', 'help', 'terms', 'privacy'].includes(slug)) return <WebsitePage slug="-"/>;
  return <WebsitePage slug={slug}/>;
}
