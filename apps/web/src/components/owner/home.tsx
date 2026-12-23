'use client';
/**
 * Member home: the home's frames as pictures on a wall (what each one shows, in plain words), the membership at a
 * glance, the collections it follows, and what is new in the library. Technical history sits behind a disclosure.
 */
import {useLocale, useTranslations} from 'next-intl';
import {ArrowRight, BellRing, Building2, Columns3, Images, Moon, Plus, Send, SlidersHorizontal} from 'lucide-react';
import {Artwork, Command, Device, MembershipSummary, ScreenGroup, SpaceSummary} from '@/lib/api';
import {asleepNow, formatDay, Framed, Plaque, Section, titleOf, useRelativeTime} from '../shell/gallery';
import {Activity} from './frames';
import {MembershipCard} from './membership';

type Go = (view: 'library' | 'devices' | 'playlists' | 'collections' | 'membership' | 'walls') => void;

export function HomeView({devices, artworks, commands, groups, loading, canAdmin, membership, space, pendingRenewal, onGo, onPair, onDetail, onSettings}: {
  devices: Device[]; artworks: Artwork[]; commands: Command[]; groups: ScreenGroup[]; loading: boolean; canAdmin: boolean;
  membership: MembershipSummary | null | undefined; space?: SpaceSummary | null; pendingRenewal: boolean;
  onGo: Go; onPair: () => void; onDetail: (art: Artwork) => void; onSettings: (device: Device) => void;
}) {
  const t = useTranslations();
  const locale = useLocale();
  const ago = useRelativeTime();
  const bound = devices.filter(d => d.is_bound);
  const latest = [...artworks].sort((a, b) => b.created_at - a.created_at).slice(0, 4);
  const following = bound.filter(d => d.following);
  const state = (d: Device, current: Artwork | undefined) => {
    if (!d.is_online) return {tone: 'off', text: d.last_seen ? t('galOffline', {when: ago(d.last_seen)}) : t('galNeverOnline')};
    if (asleepNow(d.settings?.sleep)) return {tone: 'sleep', text: t('galAsleep', {time: d.settings?.sleep.end || ''})};
    return {tone: 'on', text: t(current ? 'galOn' : 'galReady')};
  };
  return <>
    {!loading && !bound.length ? <section className="g-start">
      <p className="g-eyebrow">{t('homeStartEyebrow')}</p>
      <h2>{t('homeStartTitle')}</h2>
      <ol>
        <li><span>1</span><div><strong>{t('homeStep1')}</strong><p>{t('homeStep1Body')}</p>
          {canAdmin ? <button className="button primary small" onClick={onPair}><Plus size={15}/>{t('pair')}</button> : <p className="muted">{t('homeAskAdmin')}</p>}</div></li>
        <li><span>2</span><div><strong>{t('homeStep2')}</strong><p>{t('homeStep2Body')}</p>
          <button className="button small" onClick={() => onGo('library')}><Images size={15}/>{t('nav_library')}</button></div></li>
        <li><span>3</span><div><strong>{t('homeStep3')}</strong><p>{t('homeStep3Body')}</p>
          <button className="button small" onClick={() => onGo('playlists')}><Send size={15}/>{t('nav_playlists')}</button></div></li>
      </ol>
    </section> : <section className="g-wall" aria-label={t('homeFramesTitle')}>
      <div className="g-wall-row">
        {bound.map(d => {
          const current = artworks.find(a => a.id === d.current_artwork_id);
          const {tone, text} = state(d, current);
          const wall = groups.find(g => g.device_ids.includes(d.id));
          return <article key={d.id} className={`g-hang g-hang-${tone} ${d.orientation === 'portrait' ? 'tall' : ''}`}>
            <button className="g-hang-picture" onClick={() => onGo('devices')} aria-label={`${d.name}: ${current ? t('galShowing', {title: titleOf(locale, current)}) : text}`}>
              <Framed work={tone === 'sleep' ? null : current} portrait={d.orientation === 'portrait'} tone="oak">
                {tone === 'sleep' ? <Moon size={26} strokeWidth={1.2}/> : <span className="g-hang-blank">{t('galBlank')}</span>}</Framed>
            </button>
            <div className="g-hang-label">
              <Plaque title={d.name} by={current ? `${titleOf(locale, current)} · ${current.creator}` : undefined} note={<><span className={`dot ${tone === 'on' ? '' : 'off'}`}/>{text}</>}/>
              <div className="g-chips">
                {d.following && <button className="g-chip" onClick={() => onGo('collections')}><BellRing size={12}/>{titleOf(locale, d.following)}</button>}
                {wall && <button className="g-chip" onClick={() => onGo('walls')}><Columns3 size={12}/>{wall.name}</button>}
                {canAdmin && <button className="g-chip quiet" onClick={() => onSettings(d)} aria-label={t('fsTitle', {name: d.name})}><SlidersHorizontal size={12}/>{t('fsOpen')}</button>}
              </div>
            </div>
          </article>;
        })}
      </div>
    </section>}

    <div className="g-home-cards">
      {space ? <SpaceCard space={space} onOpen={() => onGo('devices')}/> : <MembershipCard membership={membership} pending={pendingRenewal} onOpen={() => onGo('membership')}/>}
      <button type="button" className="mb-card col-teaser" onClick={() => onGo('collections')}>
        <span className="mb-seal"><BellRing size={22} strokeWidth={1.5}/></span>
        <span className="mb-card-text"><small>{t('nav_collections')}</small>
          <strong>{following.length ? t('galFollowing', {count: following.length}) : t('galFollowNone')}</strong>
          <span>{following.length ? following.map(d => `${d.name} · ${titleOf(locale, d.following!)}`).join(locale === 'zh' ? '；' : '; ') : t('galFollowHint')}</span></span>
        <span className="mb-card-go">{t('galBrowse')}</span>
      </button>
    </div>

    {latest.length > 0 && <Section eyebrow={t('galNewEyebrow')} title={t('homeNewArtTitle')} body={t('homeNewArtBody')}
      action={<button className="text-button" onClick={() => onGo('library')}>{t('explore')}<ArrowRight size={15}/></button>}>
      <div className="g-minis">{latest.map(art => <button key={art.id} className="g-mini" onClick={() => onDetail(art)}>
        <Framed work={art} portrait={art.orientation === 'portrait'}/><Plaque title={titleOf(locale, art)} by={art.creator}/></button>)}</div>
    </Section>}

    {commands.length > 0 && <details className="g-details"><summary>{t('galActivity')}</summary><Activity devices={devices} commands={commands}/></details>}
  </>;
}


function SpaceCard({space, onOpen}: {space: SpaceSummary; onOpen: () => void}) {
  const t = useTranslations();
  const locale = useLocale();
  const status = t.has(`spaceStatus_${space.status}`) ? t(`spaceStatus_${space.status}`) : space.status;
  const line = space.paid_until
    ? t('spaceCardLine', {screens: space.screens, limit: space.screen_limit, date: formatDay(locale, space.paid_until)})
    : t('spaceCardNoPeriod');
  return <button type="button" className={`mb-card space-card space-${space.status}`} onClick={onOpen}>
    <span className="mb-seal"><Building2 size={22} strokeWidth={1.5}/></span>
    <span className="mb-card-text"><small>{t('spaceCardTitle')} · {status}</small><strong>{space.name}</strong>
      <span>{line}{space.entitled ? '' : ` · ${t('spaceCardPaused')}`}</span></span>
    <span className="mb-card-go">{t('spaceCardOpen')}</span>
  </button>;
}
