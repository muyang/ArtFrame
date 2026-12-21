'use client';
/** Website blocks as edited in the content console: each type renders one section of a page. */
import {Fragment, ReactNode, useMemo, useState} from 'react';
import {useLocale, useTranslations} from 'next-intl';
import {ArrowRight, PackageCheck, Plug, Images, Wifi, Monitor, MonitorSmartphone, Smartphone, Palette, Brush, Frame, Layers, Sparkles, Star, Heart, Sun, Moon, Clock, Leaf, Gift, House, Truck, ShieldCheck, MessageCircle, Mail, Phone, MapPin, ChartLine, Wallet, type LucideIcon} from 'lucide-react';
import {formatMoney, mediaUrl} from '@/lib/api';
import {useCategories} from '@/lib/categories';
import {Block, Button, isExternal, L, SAFE_LINK, tx} from '@/lib/website';
import Modal from '../modal';
import FrameMockup from './frame-mockup';
import {useLink} from './site-context';
import {pick, Product, ShowcaseItem, specLines, useAuthStatus, useProducts, useShowcase} from './store-data';

type LinkFn = (href: string | undefined) => string;
const external = (href: string) => (isExternal(href) ? {target: '_blank', rel: 'noopener noreferrer'} : {});

/** The icons an editor can choose (lib/website.ts ICONS). */
export const ICON_COMPONENTS: Record<string, LucideIcon> = {PackageCheck, Plug, Images, Wifi, Monitor, MonitorSmartphone, Smartphone, Palette, Brush, Frame, Layers, Sparkles, Star, Heart, Sun, Moon, Clock, Leaf, Gift, House, Truck, ShieldCheck, MessageCircle, Mail, Phone, MapPin, ChartLine, Wallet};

export function Icon({name, size = 24}: {name?: string; size?: number}) {
  const Component = name ? ICON_COMPONENTS[name] : undefined;
  return Component ? <Component size={size} strokeWidth={1.5} aria-hidden/> : null;
}

/** Light formatting for long texts: blank line = paragraph, "- " lines = list, **bold**, *italic*, [label](/link). */
export function Rich({text, link}: {text: string; link: LinkFn}) {
  if (!text.trim()) return null;
  const inline = (line: string) => {
    const out: ReactNode[] = [];
    const re = /\*\*(.+?)\*\*|\*(.+?)\*|\[([^\]]+)\]\(([^)\s]+)\)/g;
    let last = 0, match: RegExpExecArray | null;
    while ((match = re.exec(line))) {
      if (match.index > last) out.push(line.slice(last, match.index));
      if (match[1]) out.push(<strong key={match.index}>{match[1]}</strong>);
      else if (match[2]) out.push(<em key={match.index}>{match[2]}</em>);
      else if (SAFE_LINK.test(match[4])) out.push(<a key={match.index} href={link(match[4])} {...external(match[4])}>{match[3]}</a>);
      else out.push(match[3]);
      last = re.lastIndex;
    }
    if (last < line.length) out.push(line.slice(last));
    return out;
  };
  return <div className="rich">{text.trim().split(/\n\s*\n/).map((chunk, i) => {
    const lines = chunk.split('\n');
    if (lines.every(l => /^\s*[-•]\s+/.test(l))) return <ul key={i}>{lines.map((l, k) => <li key={k}>{inline(l.replace(/^\s*[-•]\s+/, ''))}</li>)}</ul>;
    return <p key={i}>{lines.map((l, k) => <Fragment key={k}>{k > 0 && <br/>}{inline(l)}</Fragment>)}</p>;
  })}</div>;
}

export function Buttons({buttons, className = ''}: {buttons?: Button[]; className?: string}) {
  const locale = useLocale();
  const link = useLink();
  const shown = (buttons || []).filter(b => tx(b.label, locale));
  if (!shown.length) return null;
  return <div className={`wb-buttons ${className}`}>{shown.map((b, i) => b.style === 'link'
    ? <a key={i} className="store-link" href={link(b.href)} {...external(b.href)}>{tx(b.label, locale)}<ArrowRight size={16}/></a>
    : <a key={i} className={`store-button ${b.style === 'secondary' ? '' : 'primary'}`} href={link(b.href)} {...external(b.href)}>
      {tx(b.label, locale)}{b.style !== 'secondary' && <ArrowRight size={17}/>}</a>)}</div>;
}

function Section({block, className = '', children}: {block: Block; className?: string; children: ReactNode}) {
  return <section id={block.anchor || undefined} className={`wb wb-${block.type} tone-${block.tone || 'plain'} ${className}`}>
    <div className="wb-inner">{children}</div>
  </section>;
}

/** Optional heading and text above a block's content. */
function Head({block, level = 2}: {block: Block; level?: 2 | 1}) {
  const locale = useLocale();
  const link = useLink();
  const heading = tx(block.heading, locale), body = tx(block.body, locale);
  if (!heading && !body) return null;
  const H = level === 1 ? 'h1' : 'h2';
  return <div className="wb-head">{heading && <H>{heading}</H>}{body && <Rich text={body} link={link}/>}</div>;
}

const img = (src: string | undefined) => (src ? mediaUrl(src) : undefined);

export default function Blocks({blocks}: {blocks: Block[]}) {
  let headingUsed = false;
  return <>{blocks.filter(b => !b.hidden && b.type !== 'galaxy').map(block => {
    // The page's first hero carries its main heading (h1).
    const first = block.type === 'hero' && !headingUsed;
    if (block.type === 'hero') headingUsed = true;
    return <BlockView key={block.id} block={block} first={first}/>;
  })}</>;
}

function BlockView({block, first}: {block: Block; first: boolean}) {
  switch (block.type) {
    case 'hero': return <Hero block={block} first={first}/>;
    case 'text': return <TextBlock block={block}/>;
    case 'image_text': return <ImageText block={block}/>;
    case 'image': return <ImageBlock block={block}/>;
    case 'gallery': return <Gallery block={block}/>;
    case 'products': return <Products block={block}/>;
    case 'art': return <ArtWall block={block}/>;
    case 'steps': return <Steps block={block}/>;
    case 'features': return <Features block={block}/>;
    case 'faq': return <Faq block={block}/>;
    case 'cta': return <Cta block={block}/>;
    case 'quote': return <Quote block={block}/>;
    case 'contact': return <Contact block={block}/>;
    case 'spacer': return <div className={`wb-spacer size-${block.size || 'medium'} ${block.line ? 'line' : ''}`} id={block.anchor || undefined}><div className="wb-inner"/></div>;
    default: return null;
  }
}

function Hero({block, first}: {block: Block; first: boolean}) {
  const locale = useLocale();
  const link = useLink();
  const H = first ? 'h1' : 'h2';
  const image = img(block.image);
  const layout = block.layout === 'cover' && !image ? 'left' : block.layout || 'left';
  return <Section block={block} className={`layout-${layout} size-${block.size || 'medium'}`}>
    {layout === 'cover' && <img className="wb-cover" src={image} alt=""/>}
    <div className="wb-hero-text">
      {tx(block.eyebrow, locale) && <p className="store-eyebrow">{tx(block.eyebrow, locale)}</p>}
      {tx(block.title, locale) && <H>{tx(block.title, locale)}</H>}
      <Rich text={tx(block.body, locale)} link={link}/>
      <Buttons buttons={block.buttons}/>
    </div>
    {image && layout !== 'cover' && <img className="wb-hero-image" src={image} alt=""/>}
  </Section>;
}

function TextBlock({block}: {block: Block}) {
  const locale = useLocale();
  const link = useLink();
  return <Section block={block} className={`align-${block.align || 'left'} width-${block.width || 'narrow'}`}>
    {tx(block.heading, locale) && <h2>{tx(block.heading, locale)}</h2>}
    <Rich text={tx(block.body, locale)} link={link}/>
    <Buttons buttons={block.buttons}/>
  </Section>;
}

function ImageText({block}: {block: Block}) {
  const locale = useLocale();
  const link = useLink();
  return <Section block={block} className={`side-${block.side || 'left'}`}>
    <div className="wb-media">{block.image ? <img src={img(block.image)} alt=""/> : <span className="wb-media-empty"/>}</div>
    <div className="wb-copy">
      {tx(block.eyebrow, locale) && <p className="store-eyebrow">{tx(block.eyebrow, locale)}</p>}
      {tx(block.heading, locale) && <h2>{tx(block.heading, locale)}</h2>}
      <Rich text={tx(block.body, locale)} link={link}/>
      <Buttons buttons={block.buttons}/>
    </div>
  </Section>;
}

function ImageBlock({block}: {block: Block}) {
  const locale = useLocale();
  const link = useLink();
  if (!block.image) return null;
  const picture = <img src={img(block.image)} alt={tx(block.alt, locale)}/>;
  return <Section block={block} className={`size-${block.size || 'wide'}`}>
    <figure>{block.href ? <a href={link(block.href)} {...external(block.href)}>{picture}</a> : picture}
      {tx(block.caption, locale) && <figcaption>{tx(block.caption, locale)}</figcaption>}</figure>
  </Section>;
}

function Gallery({block}: {block: Block}) {
  const locale = useLocale();
  const link = useLink();
  const images = ((block.images || []) as {image: string; caption: L; href: string}[]).filter(i => i.image);
  return <Section block={block}>
    <Head block={block}/>
    <div className={`wb-gallery-grid cols-${block.columns || '3'}`}>{images.map((item, i) => {
      const picture = <img src={img(item.image)} alt={tx(item.caption, locale)} loading="lazy"/>;
      return <figure key={i}>{item.href ? <a href={link(item.href)} {...external(item.href)}>{picture}</a> : picture}
        {tx(item.caption, locale) && <figcaption>{tx(item.caption, locale)}</figcaption>}</figure>;
    })}</div>
  </Section>;
}

function Products({block}: {block: Block}) {
  const t = useTranslations();
  const locale = useLocale();
  const [all, failed] = useProducts();
  const works = useShowcase() || [];
  const chosen: string[] = block.show || [];
  const products = !all ? null : chosen.length ? chosen.map(id => all.find(p => p.id === id)).filter((p): p is Product => Boolean(p)) : all;
  const buy = (p: Product) => p.concept
    ? <a className="store-button primary" href={`/${locale}/buy?product=${encodeURIComponent(p.id)}`}>{t('framesTrial')}<ArrowRight size={17}/></a>
    : p.stock === 'sold_out'
      ? <button className="store-button" disabled>{t('stock_sold_out')}</button>
      : <a className="store-button primary" href={`/${locale}/buy?product=${encodeURIComponent(p.id)}`}>{t(p.stock === 'preorder' ? 'framesPreorder' : 'framesBuy')}<ArrowRight size={17}/></a>;
  const price = (p: Product) => p.concept
    ? <p className="product-price"><span className="stock stock-concept">{t('stock_concept')}</span>
      <span className="product-concept-price">{t('framesConceptPrice')}</span></p>
    : <p className="product-price"><strong>{formatMoney(locale, p.price_cents)}</strong>
      <span className={`stock stock-${p.stock}`}>{t(`stock_${p.stock}`)}</span></p>;
  return <Section block={block} className={`layout-${block.layout || 'list'}`}>
    <Head block={block}/>
    {!products ? <p className="store-empty">{t('loading')}</p>
      : failed ? <p className="store-empty">{t('connectionError')}</p>
      : !products.length ? <p className="store-empty">{t('framesNone')}</p>
      : block.layout === 'grid'
        ? <div className="product-grid">{products.map((p, i) => <article key={p.id} className="product-card" id={p.id}>
          <FrameMockup product={p} works={works} offset={i * 3}/>
          <h3>{pick(locale, p.name_zh, p.name_en)}</h3>
          <p className="product-summary">{pick(locale, p.summary_zh, p.summary_en)}</p>
          {price(p)}{buy(p)}{p.concept && <p className="product-concept-note">{t('productConceptSpecs')}</p>}
        </article>)}</div>
        : <div className="product-list">{products.map((p, i) => {
          const specs = block.showSpecs ? specLines(pick(locale, p.specs_zh, p.specs_en)) : [];
          return <article key={p.id} className="product" id={p.id}>
            <FrameMockup product={p} works={works} offset={i * 3}/>
            <div className="product-body">
              <h2>{pick(locale, p.name_zh, p.name_en)}</h2>
              <p className="product-summary">{pick(locale, p.summary_zh, p.summary_en)}</p>
              {price(p)}{buy(p)}
              {specs.length > 0 && <dl className="product-specs">{specs.map(([label, value], k) => <div key={k}>{label && <dt>{label}</dt>}<dd>{value}</dd></div>)}</dl>}
              {p.concept && <p className="product-concept-note">{t('productConceptSpecs')}</p>}
            </div>
          </article>;
        })}</div>}
  </Section>;
}

function ArtWall({block}: {block: Block}) {
  const t = useTranslations();
  const locale = useLocale();
  const works = useShowcase();
  const [category, setCategory] = useState('all');
  const [open, setOpen] = useState<ShowcaseItem | null>(null);
  const limit = Number(block.limit) || 0;
  const categories = useMemo(() => ['all', ...Array.from(new Set((works || []).map(w => w.category)))], [works]);
  const shown = (works || []).filter(w => category === 'all' || w.category === category).slice(0, limit || undefined);
  const cat = useCategories();
  const label = (key: string) => (key === 'all' ? t('artAll') : cat.name(key));
  return <Section block={block} className={`layout-${block.layout || 'masonry'}`}>
    <Head block={block}/>
    {block.categories && works && works.length > 0 && categories.length > 2 && <div className="store-chips" role="group" aria-label={t('category')}>
      {categories.map(c => <button key={c} className={category === c ? 'selected' : ''} aria-pressed={category === c} onClick={() => setCategory(c)}>{label(c)}</button>)}
    </div>}
    {!works ? <p className="store-empty">{t('loading')}</p>
      : !works.length ? <p className="store-empty">{t('artNone')}</p>
      : <div className="art-wall">{shown.map(w => <button key={w.id} className="art-tile" onClick={() => setOpen(w)}>
        <span className="art-tile-image" style={{background: w.color, aspectRatio: block.layout === 'grid' ? '1 / 1' : `${w.width || 4} / ${w.height || 3}`}}>
          <img src={mediaUrl(w.image)} alt="" loading="lazy"/></span>
        <strong>{pick(locale, w.title_zh, w.title_en)}</strong><small>{w.creator || label(w.category)}</small>
      </button>)}</div>}
    <Buttons buttons={block.buttons}/>
    {open && <Modal title={pick(locale, open.title_zh, open.title_en)} onClose={() => setOpen(null)}>
      <figure className="art-look">
        <img src={mediaUrl(open.image)} alt={pick(locale, open.title_zh, open.title_en)}/>
        <figcaption><strong>{pick(locale, open.title_zh, open.title_en)}</strong><span>{[open.creator, label(open.category)].filter(Boolean).join(' · ')}</span></figcaption>
      </figure>
      <a className="store-button primary" href={`/${locale}/frames`}>{t('artGetFrame')}<ArrowRight size={17}/></a>
    </Modal>}
  </Section>;
}

type Item = {icon?: string; title: L; body: L};

function Steps({block}: {block: Block}) {
  const locale = useLocale();
  const link = useLink();
  const items: Item[] = block.items || [];
  const numbered = block.style === 'numbered';
  return <Section block={block}>
    <Head block={block}/>
    <ol className={`wb-steps-list ${numbered ? 'numbered' : 'cards'}`} style={{'--cols': Math.min(Math.max(items.length, 1), 4)} as React.CSSProperties}>
      {items.map((item, i) => <li key={i}>{!numbered && <Icon name={item.icon} size={26}/>}<strong>{tx(item.title, locale)}</strong><Rich text={tx(item.body, locale)} link={link}/></li>)}
    </ol>
    <Buttons buttons={block.buttons}/>
  </Section>;
}

function Features({block}: {block: Block}) {
  const locale = useLocale();
  const link = useLink();
  const items: Item[] = block.items || [];
  return <Section block={block}>
    <Head block={block}/>
    <div className={`wb-features-grid cols-${block.columns || '3'}`}>{items.map((item, i) => <div key={i} className="wb-feature">
      <Icon name={item.icon} size={24}/><strong>{tx(item.title, locale)}</strong><Rich text={tx(item.body, locale)} link={link}/>
    </div>)}</div>
  </Section>;
}

function Faq({block}: {block: Block}) {
  const locale = useLocale();
  const link = useLink();
  const items: {q: L; a: L}[] = block.items || [];
  return <Section block={block}>
    <Head block={block}/>
    <div className="faq">{items.filter(i => tx(i.q, locale)).map((item, i) => <details key={i}><summary>{tx(item.q, locale)}</summary>
      <Rich text={tx(item.a, locale)} link={link}/></details>)}</div>
  </Section>;
}

function Cta({block}: {block: Block}) {
  const locale = useLocale();
  const link = useLink();
  return <Section block={block}>
    <div className="wb-band">
      <div>{tx(block.heading, locale) && <h2><Icon name={block.icon} size={22}/>{tx(block.heading, locale)}</h2>}<Rich text={tx(block.body, locale)} link={link}/></div>
      <Buttons buttons={block.buttons}/>
    </div>
  </Section>;
}

function Quote({block}: {block: Block}) {
  const locale = useLocale();
  const link = useLink();
  return <Section block={block}>
    <figure className="wb-quote-figure">
      <blockquote><Rich text={tx(block.text, locale)} link={link}/></blockquote>
      {(block.author || tx(block.role, locale)) && <figcaption>{block.image && <img src={img(block.image)} alt=""/>}
        <span><strong>{block.author}</strong>{tx(block.role, locale) && <small>{tx(block.role, locale)}</small>}</span></figcaption>}
    </figure>
  </Section>;
}

function Contact({block}: {block: Block}) {
  const locale = useLocale();
  const link = useLink();
  const status = useAuthStatus();
  const email = block.showEmail ? status?.support_email : '';
  return <Section block={block}>
    {tx(block.heading, locale) && <h2>{tx(block.heading, locale)}</h2>}
    <Rich text={tx(email ? block.body : block.fallback || block.body, locale)} link={link}/>
    <div className="wb-buttons">{email && <a className="store-button" href={`mailto:${email}`}><Mail size={17}/>{email}</a>}</div>
    <Buttons buttons={block.buttons}/>
  </Section>;
}
