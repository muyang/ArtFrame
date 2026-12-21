'use client';
/** The buyer website's frame: optional top banner, navigation and account button, the page, and the footer.
 *  Everything here comes from the site settings an administrator edits in the website editor. */
import {useState} from 'react';
import {useLocale, useTranslations} from 'next-intl';
import {GalleryVerticalEnd, Menu, X} from 'lucide-react';
import {AuthStatus, mediaUrl} from '@/lib/api';
import {isExternal, SiteDoc, themeStyle, tx} from '@/lib/website';
import {LanguageSwitch} from '../shell/user-menu';
import {useLink, useWebsite} from './site-context';
import {useAuthStatus, useSignedIn} from './store-data';

/** `current` is the page's website path ('/', '/frames', '/p/about'): its navigation item is highlighted.
 *  Block pages lay out their own full-width sections; `contained` pages (ordering) get the usual centred column. */
export default function StoreShell({current, contained = false, children}: {current?: string; contained?: boolean; children: React.ReactNode}) {
  const {site} = useWebsite();
  const status = useAuthStatus();
  return <div className="store" style={themeStyle(site.theme) as React.CSSProperties}>
    <Banner site={site}/>
    <StoreHeader site={site} current={current} status={status}/>
    <main className={`store-main ${contained ? 'contained' : ''}`}>{children}</main>
    <StoreFooter site={site} supportEmail={status?.support_email}/>
  </div>;
}

export function Brand({site, size = 24}: {site: SiteDoc; size?: number}) {
  if (site.brand.image) return <img className="store-logo" src={mediaUrl(site.brand.image)} alt={site.brand.name || 'Miowl ArtFrame'} style={{height: size + 8}}/>;
  return <><GalleryVerticalEnd size={size} strokeWidth={1.6}/><span>{site.brand.name || 'Miowl ArtFrame'}{site.brand.dot && <span className="brand-dot">.</span>}</span></>;
}

function Banner({site}: {site: SiteDoc}) {
  const locale = useLocale();
  const link = useLink();
  const text = tx(site.banner.text, locale);
  if (!site.banner.enabled || !text) return null;
  return <div className={`store-banner banner-${site.banner.tone}`}>
    {site.banner.href ? <a href={link(site.banner.href)}>{text}</a> : <span>{text}</span>}
  </div>;
}

/** The account button: "Sign in" or "My frames" (wording set in the editor). Hidden until it is known which, so it never flips. */
export function AccountLink({site, status, className}: {site: SiteDoc; status: AuthStatus | null; className: string}) {
  const locale = useLocale();
  const signedIn = useSignedIn(status);
  const label = tx(signedIn ? site.nav.account.signedIn : site.nav.account.signedOut, locale);
  return <a className={className} href={`/${locale}/${signedIn ? 'owner' : 'signin'}`} data-ready={signedIn !== null}
    aria-hidden={signedIn === null ? true : undefined} tabIndex={signedIn === null ? -1 : undefined}>{label}</a>;
}

function StoreHeader({site, current, status}: {site: SiteDoc; current?: string; status: AuthStatus | null}) {
  const t = useTranslations();
  const locale = useLocale();
  const link = useLink();
  const [open, setOpen] = useState(false);
  const items = site.nav.items.filter(item => tx(item.label, locale));
  const active = (href: string) => Boolean(current) && href.split('#')[0] === current;
  const navLinks = items.map((item, i) => <a key={i} href={link(item.href)} className={active(item.href) ? 'active' : ''}
    aria-current={active(item.href) ? 'page' : undefined} {...(isExternal(item.href) ? {target: '_blank', rel: 'noopener noreferrer'} : {})}>{tx(item.label, locale)}</a>);
  return <header className="store-header">
    <div className="store-header-inner">
      <a className="store-brand" href={`/${locale}`}><Brand site={site}/></a>
      <nav className="store-nav" aria-label={t('storeNavLabel')}>{navLinks}</nav>
      <div className="store-actions">
        {site.nav.language && <LanguageSwitch/>}
        <AccountLink site={site} status={status} className="store-account"/>
        {items.length > 0 && <button className="icon-button store-burger" aria-expanded={open} aria-controls="store-drawer" aria-label={t('navMenu')} onClick={() => setOpen(o => !o)}>
          {open ? <X size={20}/> : <Menu size={20}/>}</button>}
      </div>
    </div>
    {open && <nav id="store-drawer" className="store-drawer" aria-label={t('storeNavLabel')}>{navLinks}</nav>}
  </header>;
}

export function StoreFooter({site, supportEmail}: {site: SiteDoc; supportEmail?: string}) {
  const locale = useLocale();
  const link = useLink();
  const note = tx(site.footer.note, locale);
  return <footer className="store-footer">
    <div className="store-footer-inner" style={{'--cols': Math.max(site.footer.columns.length, 1)} as React.CSSProperties}>
      <div className="store-footer-brand"><span className="store-brand"><Brand site={site} size={20}/></span>
        <p>{tx(site.brand.tagline, locale)}</p>
        {site.footer.showEmail && supportEmail && <a className="store-footer-email" href={`mailto:${supportEmail}`}>{supportEmail}</a>}</div>
      {site.footer.columns.map((column, i) => <nav key={i} aria-label={tx(column.title, locale)}><strong>{tx(column.title, locale)}</strong>
        {column.links.filter(l => tx(l.label, locale)).map((l, k) => <a key={k} href={link(l.href)} {...(isExternal(l.href) ? {target: '_blank', rel: 'noopener noreferrer'} : {})}>{tx(l.label, locale)}</a>)}
      </nav>)}
    </div>
    {note && <p className="store-footer-note">{note}</p>}
  </footer>;
}
