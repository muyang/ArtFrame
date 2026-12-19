'use client';
/**
 * What members' walls look like, for an artist deciding what to make next: the formats of the frames in members'
 * homes (and how much of the catalogue and of the artist's own works fits each), the subjects shown most, and the hours
 * frames are on. Platform-wide totals only: never a home, a frame or a person, and nothing at all until enough homes
 * are behind a figure.
 */
import {useEffect, useState} from 'react';
import {useTranslations} from 'next-intl';
import {Lightbulb} from 'lucide-react';
import {api, errorKey} from '@/lib/api';
import {CategoryName} from '@/lib/categories';
import {Section} from '../shell/gallery';

type FormatShare = {key: string; count: number; share: number; catalogue_share: number; your_works: number};
type Audience = {days: number; min_homes: number;
  frames: {available: boolean; total: number; formats: FormatShare[]};
  subjects: {available: boolean; items: {key: string; display_seconds: number; favorites: number; share: number}[]};
  hours: {available: boolean; items: number[]}};

export function AudienceSection({days, onNotice}: {days: number; onNotice: (key: string) => void}) {
  const t = useTranslations();
  const [data, setData] = useState<Audience | null>(null);
  useEffect(() => {api<Audience>(`/api/artist/audience?days=${days}`).then(setData).catch(e => onNotice(errorKey(e)));}, [days, onNotice]);
  if (!data) return null;
  const formatName = (key: string) => {
    const [ratio, way] = key.split(' ');
    return way ? `${ratio} · ${t(way === 'portrait' ? 'portrait' : 'landscape')}` : t('wdSquare');
  };
  // The widest gap between what hangs on walls and what the catalogue offers: an opening for new work.
  const gap = data.frames.formats.filter(f => f.share - f.catalogue_share >= 10).sort((a, b) => (b.share - b.catalogue_share) - (a.share - a.catalogue_share))[0];
  const peak = Math.max(1, ...data.hours.items);
  const waiting = <p className="aud-waiting">{t('audWaiting', {homes: data.min_homes})}</p>;
  return <Section eyebrow={t('audEyebrow')} title={t('audTitle')} body={t('audBody', {days: data.days})} className="aud">
    <div className="aud-grid">
      <article className="aud-card">
        <h3>{t('audFormats')}</h3><p className="muted">{t('audFormatsBody', {total: data.frames.total})}</p>
        {!data.frames.available ? waiting : <ul className="aud-bars">{data.frames.formats.map(f => <li key={f.key}>
          <div className="aud-bar-head"><strong>{formatName(f.key)}</strong><span>{f.share}%</span></div>
          <span className="aud-track"><span className="aud-fill" style={{width: `${f.share}%`}}/><span className="aud-mark" style={{left: `${f.catalogue_share}%`}} title={t('audCatalogueShare', {share: f.catalogue_share})}/></span>
          <small>{t('audFormatLine', {catalogue: f.catalogue_share, yours: f.your_works})}</small></li>)}</ul>}
        {gap && <p className="aud-tip"><Lightbulb size={15}/>{t('audGap', {format: formatName(gap.key), frames: gap.share, catalogue: gap.catalogue_share})}</p>}
      </article>
      <article className="aud-card">
        <h3>{t('audSubjects')}</h3><p className="muted">{t('audSubjectsBody')}</p>
        {!data.subjects.available ? waiting : !data.subjects.items.length ? <p className="aud-waiting">{t('audNoPlays')}</p>
          : <ol className="aud-rank">{data.subjects.items.map((s, index) => <li key={s.key}>
            <span className="aud-rank-no">{index + 1}</span><strong><CategoryName k={s.key}/></strong>
            <span className="aud-track"><span className="aud-fill" style={{width: `${s.share}%`}}/></span>
            <small>{s.share}% · {t('audFavorites', {count: s.favorites})}</small></li>)}</ol>}
      </article>
      <article className="aud-card">
        <h3>{t('audHours')}</h3><p className="muted">{t('audHoursBody')}</p>
        {!data.hours.available ? waiting : <div className="aud-hours" role="img" aria-label={t('audHours')}>
          {data.hours.items.map((value, hour) => <span key={hour} title={`${String(hour).padStart(2, '0')}:00 · ${value}%`}>
            <i style={{height: `${Math.max(2, value / peak * 100)}%`}}/>{hour % 6 === 0 ? <b>{String(hour).padStart(2, '0')}</b> : null}</span>)}</div>}
      </article>
    </div>
    <p className="help-text">{t('audPrivacy', {homes: data.min_homes})}</p>
  </Section>;
}
