'use client';
import {useEffect, useState} from 'react';
import {useLocale, useTranslations} from 'next-intl';
import {ArrowRight, Brush, Monitor, ServerCog, ShieldCheck} from 'lucide-react';
import {Portal, PORTALS} from '@/lib/api';
import {PORTAL_SITE, safeNext, usePortalHref, useSiteHref} from '@/lib/site';
import {AuthShell, GateWait, useSession} from '../auth-gate';
import {lastPortal} from './portal-shell';

const ICONS = {owner: Monitor, artist: Brush, admin: ShieldCheck, ops: ServerCog};

/**
 * After signing in. Buyer website: back to ?next= or on to My frames (which offers to create a home if there is none).
 * Content console: ?next=, the console portal used last, the only one, or a chooser of the artist, admin and ops portals.
 */
export default function PortalHome({site}: {site: 'store' | 'console'}) {
  const t = useTranslations();
  const locale = useLocale();
  const portalHref = usePortalHref();
  const href = useSiteHref();
  const {me, status, signOut} = useSession();
  const [choosing, setChoosing] = useState(false);
  const here = PORTALS.filter(p => PORTAL_SITE[p] === site);
  const mine = me.portals.filter(p => here.includes(p));
  useEffect(() => {
    const params = new URLSearchParams(window.location.search);
    const next = safeNext(params.get('next'));
    if (next) {window.location.replace(next); return;}
    const view = params.get('view');
    if (site === 'store') {window.location.replace(portalHref('owner') + (view ? `?view=${encodeURIComponent(view)}` : '')); return;}
    const last = lastPortal() as Portal | null;
    const target = params.get('choose') ? null : last && mine.includes(last) ? last : mine.length === 1 ? mine[0] : null;
    if (target) window.location.replace(portalHref(target));
    else setChoosing(true);
  }, [site, portalHref, mine.join()]); // eslint-disable-line react-hooks/exhaustive-deps
  if (!choosing) return <GateWait/>;
  const offered: Portal[] = mine.length ? mine : status.features.artist_signup ? ['artist'] : [];
  return <AuthShell site={site} title={t(mine.length ? 'portalChooseTitle' : 'consoleNoneTitle')}>
    <p className="muted">{t(mine.length ? 'portalChooseHint' : 'consoleNoneHint')}</p>
    {offered.length > 0 && <div className="portal-grid">{offered.map(p => {const Icon = ICONS[p]; return <a key={p} className="portal-card" href={portalHref(p)}>
      <Icon size={24}/><strong>{t(`portal_${p}`)}</strong><small>{t(`portalDescription_${p}`)}</small></a>;})}</div>}
    {me.portals.includes('owner') && <a className="text-button with-icon" href={portalHref('owner')}>{t('consoleMyFrames')}<ArrowRight size={15}/></a>}
    {!me.portals.includes('owner') && !mine.length && <a className="text-button with-icon" href={href('store', `/${locale}`)}>{t('consoleToStore')}<ArrowRight size={15}/></a>}
    <button className="text-button" onClick={() => void signOut()}>{t('authSignOut')}</button>
  </AuthShell>;
}
