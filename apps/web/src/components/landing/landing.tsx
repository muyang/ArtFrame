'use client';
/** The buyer website's galaxy homepage: art to drift through, a few lines about living with art, and the way to a frame.
 *  Texts, times of day and buttons come from the page's galaxy block; blocks after it continue below the galaxy. */
import {useEffect, useRef, useState} from 'react';
import {useLocale, useTranslations} from 'next-intl';
import {ArrowRight, ChevronDown, Move3d, X} from 'lucide-react';
import {api, mediaUrl} from '@/lib/api';
import {CategoryName} from '@/lib/categories';
import {Block, Button, isExternal, L, themeStyle, tx} from '@/lib/website';
import Blocks, {Rich} from '../store/blocks';
import {useLink, useWebsite} from '../store/site-context';
import {AccountLink, Brand, StoreFooter} from '../store/store-shell';
import {useAuthStatus} from '../store/store-data';
import {Galaxy, GalaxyWork} from './galaxy';

type ShowcaseItem = {id: string; title_zh: string; title_en: string; creator: string; category: string; color: string; width: number; height: number; image: string};
type Moment = {time: string; mood: string; text: L};
const MOODS = ['morning', 'afternoon', 'evening', 'night'];
const MOMENT_SECONDS = 8;

export default function Landing({block, rest}: {block: Block; rest: Block[]}) {
  const t = useTranslations();
  const locale = useLocale();
  const link = useLink();
  const {site} = useWebsite();
  const status = useAuthStatus();
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const captionRef = useRef<HTMLDivElement>(null);
  const galaxyRef = useRef<Galaxy | null>(null);
  const heroRef = useRef<HTMLElement>(null);
  const [works, setWorks] = useState<GalaxyWork[]>([]);
  const [hovered, setHovered] = useState<GalaxyWork | null>(null);
  const [focused, setFocused] = useState<GalaxyWork | null>(null);
  const [moment, setMoment] = useState(0);
  const moments: Moment[] = (block.moments || []).filter((m: Moment) => tx(m.text, locale) || m.time);
  const buttons: Button[] = (block.buttons || []).filter((b: Button) => tx(b.label, locale));
  const below = rest.filter(b => !b.hidden && b.type !== 'galaxy');
  const scrolls = below.length > 0;

  // Old links (/zh?view=…, /zh?choose=1) went to the console; keep them working.
  useEffect(() => {
    const query = new URLSearchParams(window.location.search);
    if (query.has('view') || query.has('choose')) window.location.replace(`/${locale}/signin${window.location.search}`);
  }, [locale]);

  useEffect(() => {
    const canvas = canvasRef.current, caption = captionRef.current;
    if (!canvas || !caption) return;
    const reducedMotion = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    const galaxy = new Galaxy(canvas, {reducedMotion, caption, onHover: setHovered, onFocus: setFocused, scrollable: scrolls});
    galaxyRef.current = galaxy;
    return () => {galaxy.destroy(); galaxyRef.current = null;};
  }, [scrolls]);

  useEffect(() => {
    api<{items: ShowcaseItem[]}>('/api/showcase')
      .then(data => setWorks(data.items.map(w => ({id: w.id, title: locale === 'zh' ? w.title_zh : w.title_en, creator: w.creator, category: w.category,
        color: w.color, image: w.image, width: w.width, height: w.height}))))
      .catch(() => setWorks([]));
  }, [locale]);

  useEffect(() => {galaxyRef.current?.setWorks(works, url => mediaUrl(url) || url);}, [works, scrolls]);
  const mood = Math.max(0, MOODS.indexOf(moments[moment % Math.max(moments.length, 1)]?.mood));
  useEffect(() => {galaxyRef.current?.setMood(mood);}, [mood, scrolls]);
  // Keep works from drifting behind the headline and buttons.
  useEffect(() => {
    const hero = heroRef.current;
    if (!hero) return;
    const update = () => {
      const r = hero.getBoundingClientRect(), top = hero.parentElement?.getBoundingClientRect().top || 0;
      galaxyRef.current?.setQuietZone({x0: r.left, y0: r.top - top - 40, x1: r.right, y1: r.bottom - top});
    };
    update();
    const observer = new ResizeObserver(update);
    observer.observe(hero);
    window.addEventListener('resize', update);
    return () => {observer.disconnect(); window.removeEventListener('resize', update);};
  }, [scrolls]);
  useEffect(() => {
    if (moments.length < 2) return;
    const timer = window.setInterval(() => setMoment(m => (m + 1) % moments.length), MOMENT_SECONDS * 1000);
    return () => window.clearInterval(timer);
  }, [moments.length]);
  useEffect(() => {
    if (!focused) return;
    const onKey = (e: KeyboardEvent) => {if (e.key === 'Escape') galaxyRef.current?.release();};
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [focused]);

  const signedIn = Boolean(status?.authenticated);
  const other = locale === 'zh' ? 'en' : 'zh';
  const current = moments[moment % Math.max(moments.length, 1)];
  const ext = (href: string) => (isExternal(href) ? {target: '_blank', rel: 'noopener noreferrer'} : {});

  const galaxy = <main className={`landing ${focused ? 'is-focused' : ''} ${scrolls ? 'scrolls' : ''}`}>
    <canvas ref={canvasRef} className="landing-canvas" tabIndex={0} role="img"
      aria-label={t('landingGalaxyLabel', {count: works.length})}/>
    <div className="landing-scrim" aria-hidden/>
    <header className="landing-header">
      <a className="landing-brand" href={`/${locale}`}><Brand site={site} size={26}/></a>
      <nav className="landing-nav" aria-label={t('storeNavLabel')}>
        {site.nav.items.filter(i => tx(i.label, locale)).map((item, i) =>
          <a key={i} className="landing-link" href={link(item.href)} {...ext(item.href)}>{tx(item.label, locale)}</a>)}
        {site.nav.language && <a className="landing-lang" href={`/${other}`} hrefLang={other}>{other === 'zh' ? '中文' : 'EN'}</a>}
        <AccountLink site={site} status={status} className="landing-ghost"/>
      </nav>
    </header>

    <section ref={heroRef} className="landing-hero" aria-hidden={focused ? true : undefined}>
      {tx(block.eyebrow, locale) && <p className="landing-eyebrow">{tx(block.eyebrow, locale)}</p>}
      <h1 className="landing-title">{tx(block.title, locale)}</h1>
      {tx(block.body, locale) && <div className="landing-body"><Rich text={tx(block.body, locale)} link={link}/></div>}
      {current && <p className="landing-moment" key={moment}>{current.time && <time>{current.time}</time>}<span>{tx(current.text, locale)}</span></p>}
      {buttons.length > 0 && <div className="landing-actions">{buttons.map((b, i) =>
        <a key={i} className={b.style === 'primary' ? 'landing-primary' : 'landing-secondary'} href={link(b.href)} {...ext(b.href)}>
          {tx(b.label, locale)}{b.style === 'primary' && <ArrowRight size={17}/>}</a>)}</div>}
    </section>

    <aside className="landing-meta" aria-hidden>
      {block.showCount && works.length > 0 && <span>{t('landingCount', {count: works.length})}</span>}
      {block.showHint && <span><Move3d size={14}/>{t('landingHint')}</span>}
      {scrolls && <ChevronDown className="landing-more" size={20}/>}
    </aside>

    <div ref={captionRef} className="landing-caption" aria-hidden>
      {hovered && <><strong>{hovered.title}</strong><small>{hovered.creator}</small></>}
    </div>

    {focused && <section className="landing-focus" aria-live="polite">
      <button className="landing-close" onClick={() => galaxyRef.current?.release()} aria-label={t('landingBack')}><X size={18}/></button>
      <p className="landing-eyebrow"><CategoryName k={focused.category}/></p>
      <h2>{focused.title}</h2>
      <p className="landing-focus-by">{focused.creator}</p>
      <p className="landing-focus-text">{t('landingFocusText')}</p>
      <div className="landing-actions">
        <a className="landing-primary" href={signedIn ? `/${locale}/owner?view=library` : `/${locale}/frames`}>{t(signedIn ? 'landingFocusSend' : 'landingFocusBuy')}<ArrowRight size={16}/></a>
        <button className="landing-secondary" onClick={() => galaxyRef.current?.release()}>{t('landingBack')}</button>
      </div>
    </section>}
  </main>;

  if (!scrolls) return galaxy;
  return <>
    {galaxy}
    <div className="store landing-after" style={themeStyle(site.theme) as React.CSSProperties}>
      <main className="store-main"><Blocks blocks={below}/></main>
      <StoreFooter site={site} supportEmail={status?.support_email}/>
    </div>
  </>;
}
