'use client';
/**
 * Customer-facing layout (frame owners and artists): a top navigation bar with the main sections,
 * a "More" menu for occasional tools, the account menu, live announcements and a footer.
 * Website administration and operations use the sidebar console instead (portals/portal-shell.tsx).
 */
import {useCallback, useEffect, useState} from 'react';
import {useLocale, useTranslations} from 'next-intl';
import {ChevronDown, GalleryVerticalEnd, Info, Menu, TriangleAlert, X, type LucideIcon} from 'lucide-react';
import {api, Portal} from '@/lib/api';
import {useSession} from '../auth-gate';
import UserMenu, {LanguageSwitch, useDismiss} from './user-menu';

export type NavItem<K extends string> = {key: K; label: string; icon: LucideIcon; count?: number};

export default function SiteShell<K extends string>({portal, items, more = [], tabs = [], active, section, onNav, title, subtitle, actions, menu, confirmLeave, children}: {
  portal: Extract<Portal, 'owner' | 'artist'>; items: NavItem<K>[]; more?: NavItem<K>[]; active: K; onNav: (key: K) => void;
  /** The pages inside the open section, shown as tabs under the heading; `section` is the main item they belong to. */
  tabs?: NavItem<K>[]; section?: K;
  title: React.ReactNode; subtitle?: React.ReactNode; actions?: React.ReactNode;
  menu?: (close: () => void) => React.ReactNode; confirmLeave?: () => boolean; children: React.ReactNode;
}) {
  const t = useTranslations();
  const locale = useLocale();
  const {status} = useSession();
  const [drawer, setDrawer] = useState(false);
  const go = (key: K) => {setDrawer(false); onNav(key);};
  const moreActive = more.some(item => item.key === active);
  const current = section ?? active;
  return <div className={`site-shell portal-${portal}`}>
    <header className="site-header">
      <div className="site-header-inner">
        <button className="icon-button site-burger" aria-expanded={drawer} aria-controls="site-drawer" aria-label={t('navMenu')} onClick={() => setDrawer(d => !d)}>
          {drawer ? <X size={20}/> : <Menu size={20}/>}</button>
        <a className="brand" href={portal === 'owner' ? `/${locale}` : `/${locale}/console?choose=1`}><GalleryVerticalEnd size={26} strokeWidth={1.6}/><span>Miowl ArtFrame<span className="brand-dot">.</span></span></a>
        {portal === 'artist' && <span className="shell-area">{t('portal_artist')}</span>}
        <nav className="site-nav" aria-label={t(`portal_${portal}`)}>
          {items.map(item => <NavLink key={item.key} item={item} active={item.key === current} onClick={() => go(item.key)}/>)}
          {more.length > 0 && <MoreMenu items={more} active={active} highlighted={moreActive} onPick={go}/>}
        </nav>
        <div className="site-actions"><LanguageSwitch/><UserMenu portal={portal} feedback confirmLeave={confirmLeave}>{menu}</UserMenu></div>
      </div>
      {drawer && <nav id="site-drawer" className="site-drawer" aria-label={t(`portal_${portal}`)}>
        {[...items, ...more].map(item => <NavLink key={item.key} item={item} active={item.key === current} onClick={() => go(item.key)} withIcon/>)}
      </nav>}
    </header>
    <Announcements portal={portal}/>
    <main className="site-main">
      <div className="page-heading"><div><h1>{title}</h1>{subtitle && <p className="muted">{subtitle}</p>}</div>
        {actions && <div className="heading-actions">{actions}</div>}</div>
      {tabs.length > 1 && <nav className="site-tabs" aria-label={typeof title === 'string' ? title : undefined}>
        {tabs.map(({key, label, icon: Icon, count}) => <button key={key} className={key === active ? 'active' : ''} aria-current={key === active ? 'page' : undefined} onClick={() => go(key)}>
          <Icon size={15}/>{label}{count ? <span className="nav-count">{count}</span> : null}</button>)}</nav>}
      {children}
    </main>
    <footer className="site-footer"><span>Miowl ArtFrame<span className="brand-dot">.</span></span>
      <p>{t(`portal_${portal}`)}{status.support_email ? <> · {t('footerSupport')} <a href={`mailto:${status.support_email}`}>{status.support_email}</a></> : null}</p></footer>
  </div>;
}

function NavLink<K extends string>({item, active, onClick, withIcon = false}: {item: NavItem<K>; active: boolean; onClick: () => void; withIcon?: boolean}) {
  const Icon = item.icon;
  return <button className={`site-nav-link ${active ? 'active' : ''}`} aria-current={active ? 'page' : undefined} onClick={onClick}>
    {withIcon && <Icon size={18}/>}{item.label}{item.count ? <span className="nav-count">{item.count}</span> : null}</button>;
}

function MoreMenu<K extends string>({items, active, highlighted, onPick}: {items: NavItem<K>[]; active: K; highlighted: boolean; onPick: (key: K) => void}) {
  const t = useTranslations();
  const [open, setOpen] = useState(false);
  const close = useCallback(() => setOpen(false), []);
  const ref = useDismiss(open, close);
  return <div className="nav-more" ref={ref}>
    <button className={`site-nav-link ${highlighted ? 'active' : ''}`} aria-haspopup="menu" aria-expanded={open} onClick={() => setOpen(o => !o)}>
      {highlighted ? items.find(i => i.key === active)?.label : t('navMore')}<ChevronDown size={15}/></button>
    {open && <div className="menu-panel" role="menu">{items.map(({key, label, icon: Icon}) =>
      <button key={key} role="menuitem" className={`menu-item ${key === active ? 'current' : ''}`} onClick={() => {close(); onPick(key);}}><Icon size={17}/>{label}</button>)}</div>}
  </div>;
}

type Announcement = {id: string; title_zh: string; title_en: string; body_zh: string; body_en: string; level: 'info' | 'warning'; version: number};
const DISMISSED = 'artframe:dismissed-announcements';
const readDismissed = (): string[] => {try {return JSON.parse(window.localStorage.getItem(DISMISSED) || '[]');} catch {return [];}};

/** Live announcements from the website team for this portal; each can be dismissed (until it is edited). */
export function Announcements({portal}: {portal: Portal}) {
  const t = useTranslations();
  const locale = useLocale();
  const [items, setItems] = useState<Announcement[]>([]);
  const [dismissed, setDismissed] = useState<string[]>([]);
  useEffect(() => {
    setDismissed(readDismissed());
    const load = () => api<Announcement[]>(`/api/announcements?portal=${portal}`).then(setItems).catch(() => {/* not essential */});
    void load();
    const timer = window.setInterval(load, 5 * 60 * 1000);
    return () => window.clearInterval(timer);
  }, [portal]);
  const shown = items.filter(a => !dismissed.includes(`${a.id}:${a.version}`));
  if (!shown.length) return null;
  const dismiss = (a: Announcement) => {
    const next = [...readDismissed().slice(-50), `${a.id}:${a.version}`];
    try {window.localStorage.setItem(DISMISSED, JSON.stringify(next));} catch {/* private mode */}
    setDismissed(next);
  };
  return <div className="announcements">{shown.map(a => <div key={a.id} className={`announcement announcement-${a.level}`} role={a.level === 'warning' ? 'alert' : 'status'}>
    {a.level === 'warning' ? <TriangleAlert size={18}/> : <Info size={18}/>}
    <div><strong>{locale === 'zh' ? a.title_zh : a.title_en}</strong>{(locale === 'zh' ? a.body_zh : a.body_en) && <p>{locale === 'zh' ? a.body_zh : a.body_en}</p>}</div>
    <button className="icon-button" onClick={() => dismiss(a)} aria-label={t('close')}><X size={16}/></button>
  </div>)}</div>;
}
