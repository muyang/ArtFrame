'use client';
/**
 * Back-office layout for website administration and operations: a grouped sidebar, a top bar with
 * the account menu, and the page heading. Owners and artists use the top-navigation SiteShell instead.
 */
import {useState} from 'react';
import {useLocale, useTranslations} from 'next-intl';
import {GalleryVerticalEnd, Menu, RefreshCw, X, type LucideIcon} from 'lucide-react';
import {Portal} from '@/lib/api';
import {Announcements} from '../shell/site-shell';
import UserMenu, {LanguageSwitch} from '../shell/user-menu';

export {lastPortal, rememberPortal} from '../shell/user-menu';

/** A sidebar entry. Entries with the same `group` are listed together under that heading. */
export type Tab<K extends string> = {key: K; icon: LucideIcon; count?: number; group?: string};

export default function PortalShell<K extends string>({portal, tabs, active, onTab, title, subtitle, actions, onRefresh, children}: {
  portal: Extract<Portal, 'admin' | 'ops'>; tabs: Tab<K>[]; active: K; onTab: (key: K) => void; title: string; subtitle?: string;
  actions?: React.ReactNode; onRefresh?: () => void; children: React.ReactNode;
}) {
  const t = useTranslations();
  const locale = useLocale();
  const [open, setOpen] = useState(false);
  const label = (key: string): string => t(`${portal}Tab_${key}`);
  const groups: {name?: string; tabs: Tab<K>[]}[] = [];
  for (const tab of tabs) {
    const last = groups[groups.length - 1];
    if (last && last.name === tab.group) last.tabs.push(tab);
    else groups.push({name: tab.group, tabs: [tab]});
  }
  const pick = (key: K) => {setOpen(false); onTab(key);};
  return <div className={`app-shell console-shell portal-${portal} ${open ? 'sidebar-open' : ''}`}>
    <aside className="sidebar">
      <a className="brand" href={`/${locale}/console?choose=1`}><GalleryVerticalEnd size={26} strokeWidth={1.6}/><span>Miowl ArtFrame<span className="brand-dot">.</span></span></a>
      <div className="console-name">{t(`portal_${portal}`)}</div>
      <nav aria-label={t(`portal_${portal}`)}>
        {groups.map((group, index) => <div className="nav-group" key={group.name || index}>
          {group.name && <p className="nav-label">{t(group.name)}</p>}
          {group.tabs.map(({key, icon: Icon, count}) => <button key={key} className={`nav-item ${active === key ? 'active' : ''}`} aria-current={active === key ? 'page' : undefined} onClick={() => pick(key)}>
            <Icon size={18}/>{label(key)}{count ? <span className="nav-count">{count}</span> : null}</button>)}
        </div>)}
      </nav>
    </aside>
    {open && <button className="sidebar-scrim" aria-label={t('close')} onClick={() => setOpen(false)}/>}
    <div className="main-shell">
      <header className="topbar">
        <div className="topbar-start">
          <button className="icon-button console-burger" aria-label={t('navMenu')} aria-expanded={open} onClick={() => setOpen(o => !o)}>{open ? <X size={19}/> : <Menu size={19}/>}</button>
          <span className="breadcrumb">{t(`portal_${portal}`)} <span>/</span> <strong>{label(active)}</strong></span>
        </div>
        <div className="top-actions">
          {onRefresh && <button className="icon-button" onClick={onRefresh} aria-label={t('retry')} title={t('retry')}><RefreshCw size={17}/></button>}
          <LanguageSwitch/>
          <UserMenu portal={portal}/>
        </div>
      </header>
      <Announcements portal={portal}/>
      <main>
        <div className="page-heading"><div><h1>{title}</h1>{subtitle && <p className="muted">{subtitle}</p>}</div>
          {actions && <div className="heading-actions">{actions}</div>}</div>
        {children}
      </main>
    </div>
  </div>;
}

/** Tab state mirrored in ?tab= so links and the back button work. */
export function readTab<K extends string>(keys: readonly K[], fallback: K): K {
  if (typeof window === 'undefined') return fallback;
  const value = new URLSearchParams(window.location.search).get('tab') as K | null;
  return value && keys.includes(value) ? value : fallback;
}
export function writeTab(key: string, extra: Record<string, string> = {}) {
  const url = new URL(window.location.href);
  url.search = '';
  url.searchParams.set('tab', key);
  for (const [k, v] of Object.entries(extra)) url.searchParams.set(k, v);
  window.history.pushState({}, '', url);
}
