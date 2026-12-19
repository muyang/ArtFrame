'use client';
import {useEffect, useRef, useState} from 'react';
import {useLocale, useTranslations} from 'next-intl';
import {usePathname} from 'next/navigation';
import {ArrowLeftRight, ChevronDown, Globe2, LifeBuoy, LogOut} from 'lucide-react';
import {countryName, Portal} from '@/lib/api';
import {usePortalHref} from '@/lib/site';
import {useSession} from '../auth-gate';
import FeedbackDialog from './feedback';
import {RegionDialog} from './region';

const LAST_PORTAL = 'artframe:portal';
export const lastPortal = (): string | null => {try {return window.localStorage.getItem(LAST_PORTAL);} catch {return null;}};
export function rememberPortal(portal: Portal) {try {window.localStorage.setItem(LAST_PORTAL, portal);} catch {/* private mode */}}

/** Closes a popup on outside click or Escape. */
export function useDismiss(open: boolean, close: () => void) {
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!open) return;
    const onPointer = (event: PointerEvent) => {if (ref.current && !ref.current.contains(event.target as Node)) close();};
    const onKey = (event: KeyboardEvent) => {if (event.key === 'Escape') close();};
    document.addEventListener('pointerdown', onPointer);
    document.addEventListener('keydown', onKey);
    return () => {document.removeEventListener('pointerdown', onPointer); document.removeEventListener('keydown', onKey);};
  }, [open, close]);
  return ref;
}

/** 中文 / EN, keeping the current page and query. */
export function LanguageSwitch() {
  const locale = useLocale();
  const pathname = usePathname() || `/${locale}`;
  const href = (target: string) => pathname.replace(/^\/(zh|en)(?=\/|$)/, `/${target}`);
  const go = (event: React.MouseEvent<HTMLAnchorElement>, target: string) => {
    event.preventDefault();
    window.location.assign(href(target) + window.location.search);
  };
  return <div className="language">
    <a href={href('zh')} onClick={e => go(e, 'zh')} className={locale === 'zh' ? 'chosen' : ''} hrefLang="zh">中文</a>
    <a href={href('en')} onClick={e => go(e, 'en')} className={locale === 'en' ? 'chosen' : ''} hrefLang="en">EN</a>
  </div>;
}

/** Account menu: who is signed in, portal-specific items, help, other portals, sign out. */
export default function UserMenu({portal, children, feedback = false, confirmLeave}: {
  portal: Portal; children?: (close: () => void) => React.ReactNode; feedback?: boolean; confirmLeave?: () => boolean;
}) {
  const t = useTranslations();
  const {me, signOut, status, reload} = useSession();
  const locale = useLocale();
  const [region, setRegion] = useState(false);
  const portalHref = usePortalHref();
  const [open, setOpen] = useState(false);
  const [help, setHelp] = useState(false);
  const close = () => setOpen(false);
  const ref = useDismiss(open, close);
  useEffect(() => rememberPortal(portal), [portal]);
  const name = me.user.name || me.user.email;
  const leave = () => !confirmLeave || confirmLeave();
  return <div className="user-menu" ref={ref}>
    <button className="user-menu-button" aria-haspopup="menu" aria-expanded={open} onClick={() => setOpen(o => !o)}>
      <span className="avatar" aria-hidden="true">{name.slice(0, 1).toUpperCase()}</span>
      <span className="user-menu-name">{name}</span><ChevronDown size={15}/>
    </button>
    {open && <div className="menu-panel" role="menu">
      <div className="menu-identity"><strong>{name}</strong><small>{me.user.email}</small>
        {me.entities && me.entities.length > 0 && <span className="menu-entities">{me.entities.map(e => <span key={e} className="tag tag-muted">{t(`entity_${e}`)}</span>)}</span>}</div>
      {children?.(close)}
      {(status.countries?.length ?? 0) > 0 && <button role="menuitem" className="menu-item" onClick={() => {close(); setRegion(true);}}><Globe2 size={17}/>
        {me.user.country ? `${countryName(locale, me.user.country)} · ${me.money?.currency || 'CNY'}` : t('regionMenu')}</button>}
      {feedback && <button role="menuitem" className="menu-item" onClick={() => {close(); setHelp(true);}}><LifeBuoy size={17}/>{t('feedbackMenu')}</button>}
      {me.portals.length > 1 && <>
        <p className="menu-label">{t('portalSwitch')}</p>
        {me.portals.map(p => <a key={p} role="menuitem" className={`menu-item ${p === portal ? 'current' : ''}`} aria-current={p === portal ? 'page' : undefined}
          href={portalHref(p)} onClick={e => {if (!leave()) e.preventDefault();}}><ArrowLeftRight size={17}/>{t(`portal_${p}`)}</a>)}
      </>}
      <hr/>
      <button role="menuitem" className="menu-item" onClick={() => {if (leave()) void signOut();}}><LogOut size={17}/>{t('authSignOut')}</button>
    </div>}
    {region && <RegionDialog status={status} country={me.user.country || ''} onClose={() => setRegion(false)} onSaved={reload}/>}
    {help && <FeedbackDialog portal={portal === 'artist' ? 'artist' : 'owner'} onClose={() => setHelp(false)}/>}
  </div>;
}
