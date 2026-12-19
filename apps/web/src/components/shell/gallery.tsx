'use client';
/**
 * Gallery building blocks shared by the member area, the artist studio and the console: a picture in a frame with a
 * mat, a museum label under it, a section heading with a fine rule, a small state seal. Styles: the "gallery" part of
 * globals.css.
 */
import {useLocale} from 'next-intl';
import {Play} from 'lucide-react';
import {mediaUrl} from '@/lib/api';

export type Picture = {id?: string; image_url: string; media_type?: 'image' | 'video'; title_zh: string; title_en: string; creator?: string; color?: string};

export const titleOf = (locale: string, work: {title_zh: string; title_en: string}) => locale === 'zh' ? work.title_zh : work.title_en;

/** A work hanging in a frame. `tone`: the moulding (ink = thin black, oak = light wood, none = just the picture on its mat). */
export function Framed({work, portrait = false, tone = 'ink', children}: {
  work?: Picture | null; portrait?: boolean; tone?: 'ink' | 'oak' | 'none'; children?: React.ReactNode;
}) {
  return <span className={`g-frame g-frame-${tone} ${portrait ? 'portrait' : ''} ${work ? '' : 'empty'}`}>
    <span className="g-mat" style={work?.color ? {background: `color-mix(in srgb, ${work.color} 7%, #fbfaf6)`} : undefined}>
      {work && !work.image_url ? <span className="g-motion" style={work.color ? {background: work.color} : undefined}><Play size={22}/></span>
      : work ? (work.media_type === 'video'
        ? <video src={mediaUrl(work.image_url)} muted playsInline preload="metadata" aria-label={work.title_en}/>
        : <img src={mediaUrl(work.image_url)} alt={work.title_en} loading="lazy"/>) : children}
    </span>
  </span>;
}

/** The little card next to a picture in a museum: title, maker, and a line of small print. */
export function Plaque({title, by, note}: {title: React.ReactNode; by?: React.ReactNode; note?: React.ReactNode}) {
  return <span className="g-plaque"><strong>{title}</strong>{by ? <em>{by}</em> : null}{note ? <small>{note}</small> : null}</span>;
}

/** Section heading: a small-caps eyebrow, a serif title, a sentence, and an action on the right. */
export function Section({eyebrow, title, body, action, children, className = ''}: {
  eyebrow?: string; title: string; body?: React.ReactNode; action?: React.ReactNode; children: React.ReactNode; className?: string;
}) {
  return <section className={`g-section ${className}`}>
    <header className="g-section-head"><div>{eyebrow && <p className="g-eyebrow">{eyebrow}</p>}<h2>{title}</h2>{body && <p className="g-lede">{body}</p>}</div>{action}</header>
    {children}
  </section>;
}

/** "3 hours ago", "in 20 days": plain words for a moment. */
export function useRelativeTime() {
  const locale = useLocale();
  return (seconds: number | null | undefined, now = Date.now() / 1000): string => {
    if (!seconds) return '—';
    const format = new Intl.RelativeTimeFormat(locale === 'zh' ? 'zh-CN' : 'en-US', {numeric: 'auto'});
    const delta = seconds - now, abs = Math.abs(delta);
    if (abs < 90) return format.format(0, 'minute');
    if (abs < 3600) return format.format(Math.round(delta / 60), 'minute');
    if (abs < 86400) return format.format(Math.round(delta / 3600), 'hour');
    if (abs < 86400 * 45) return format.format(Math.round(delta / 86400), 'day');
    return format.format(Math.round(delta / (86400 * 30)), 'month');
  };
}

export const formatDay = (locale: string, seconds: number | null | undefined) => seconds
  ? new Date(seconds * 1000).toLocaleDateString(locale === 'zh' ? 'zh-CN' : 'en-US', {year: 'numeric', month: 'long', day: 'numeric'}) : '—';

/** Is `clock` ("HH:MM", this browser's time) inside the sleep hours? The frame decides by its own clock; this is for the label. */
export function asleepNow(sleep: {enabled: boolean; start: string; end: string} | undefined, date = new Date()): boolean {
  if (!sleep?.enabled) return false;
  const minutes = (value: string) => Number(value.slice(0, 2)) * 60 + Number(value.slice(3, 5));
  const start = minutes(sleep.start), end = minutes(sleep.end), current = date.getHours() * 60 + date.getMinutes();
  if (start === end) return false;
  return start < end ? current >= start && current < end : current >= start || current < end;
}
