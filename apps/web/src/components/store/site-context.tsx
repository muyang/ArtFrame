'use client';
/** The buyer website's settings (theme, navigation, footer...) for every store component, and link resolution. */
import {createContext, useCallback, useContext} from 'react';
import {useLocale} from 'next-intl';
import {siteHref, useSites} from '@/lib/site';
import {resolveHref, SiteDoc} from '@/lib/website';

type Value = {site: SiteDoc; preview: boolean};
const WebsiteContext = createContext<Value | null>(null);

export function WebsiteProvider({site, preview = false, children}: {site: SiteDoc; preview?: boolean; children: React.ReactNode}) {
  return <WebsiteContext.Provider value={{site, preview}}>{children}</WebsiteContext.Provider>;
}

export function useWebsite(): Value {
  const value = useContext(WebsiteContext);
  if (!value) throw new Error('useWebsite outside WebsiteProvider');
  return value;
}

/** Editor link -> address on this website (with the language) or on the content console. */
export function useLink() {
  const locale = useLocale();
  const sites = useSites();
  return useCallback((href: string | undefined) => resolveHref(href, locale, path => siteHref(sites, 'console', path)), [locale, sites]);
}
