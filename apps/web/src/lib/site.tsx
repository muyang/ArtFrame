'use client';
/**
 * One build serves two websites, chosen per process by ARTFRAME_SITE:
 *   store   - the buyer website: home, frames, art, help, ordering and "My frames" (owner portal)
 *   console - the content console: artists, website administration and operations
 *   (unset) - both on one address (development with `next dev`, tests)
 * The server layout passes the site and both public addresses in; links that cross sites become absolute.
 */
import {createContext, useCallback, useContext} from 'react';
import {useLocale} from 'next-intl';
import type {Portal} from './api';

export type SiteName = 'store' | 'console' | 'all';
export type Sites = {site: SiteName; store: string; console: string};
export const PORTAL_SITE: Record<Portal, 'store' | 'console'> = {owner: 'store', artist: 'console', admin: 'console', ops: 'console'};

const SitesContext = createContext<Sites>({site: 'all', store: '', console: ''});
export function SitesProvider({value, children}: {value: Sites; children: React.ReactNode}) {
  return <SitesContext.Provider value={value}>{children}</SitesContext.Provider>;
}
export const useSites = () => useContext(SitesContext);

/** `path` on the given site: relative when this page is already there, absolute otherwise. */
export function siteHref(sites: Sites, target: 'store' | 'console', path: string): string {
  if (sites.site === 'all' || sites.site === target) return path;
  return (target === 'store' ? sites.store : sites.console) + path;
}

export function useSiteHref() {
  const sites = useSites();
  return useCallback((target: 'store' | 'console', path: string) => siteHref(sites, target, path), [sites]);
}

/** Address of a portal: /owner on the buyer website, the others on the console. */
export function usePortalHref() {
  const sites = useSites();
  const locale = useLocale();
  return useCallback((portal: Portal) => siteHref(sites, PORTAL_SITE[portal], `/${locale}/${portal}`), [sites, locale]);
}

/** Portals that live on this site. */
export const portalsHere = (site: SiteName, portals: readonly Portal[]) => portals.filter(p => site === 'all' || PORTAL_SITE[p] === site);

/** A same-site page to return to after signing in (?next=/zh/buy?product=...); anything else is ignored. */
export const safeNext = (value: string | null | undefined): string | null =>
  value && /^\/(zh|en)(\/|\?|$)/.test(value) && !value.includes('//') && !value.includes('\\') ? value : null;
