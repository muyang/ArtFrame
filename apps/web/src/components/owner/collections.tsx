'use client';
/**
 * Collections: sets of works chosen by the ArtFrame team. A home subscribes to a collection and picks the frames that
 * follow it; those frames change by themselves whenever the collection is updated. Putting anything else on a frame
 * (a work, a playlist, a wall scene) ends its following. Collections with artists' works need a running membership.
 */
import {useCallback, useEffect, useState} from 'react';
import {useLocale, useTranslations} from 'next-intl';
import {BellPlus, BellRing, Check, Lock, Monitor, RefreshCw} from 'lucide-react';
import {api, Artwork, Device, errorKey} from '@/lib/api';
import Modal from '../modal';
import {Framed, Plaque, titleOf, useRelativeTime} from '../shell/gallery';

type Channel = {device_id: string; interval_seconds: number; matte_style: string; synced_at: number | null; last_error: string};
export type Collection = {id: string; title_zh: string; title_en: string; summary_zh: string; summary_en: string; cadence: 'weekly' | 'monthly' | 'seasonal' | 'occasional';
  updated_at: number; count: number; premium: boolean; covers: Artwork[]; subscribed: boolean; frames: Channel[]; works?: Artwork[]};
export type Shelf = {entitled: boolean; items: Collection[]};
const PACES = [300, 600, 1800, 3600];

export function CollectionsView({devices, canEdit, onNotice, onRefresh, onMembership}: {
  devices: Device[]; canEdit: boolean; onNotice: (key: string) => void; onRefresh: () => void; onMembership: () => void;
}) {
  const t = useTranslations();
  const locale = useLocale();
  const ago = useRelativeTime();
  const [shelf, setShelf] = useState<Shelf | null>(null);
  const [open, setOpen] = useState<Collection | null>(null);
  const load = useCallback(async () => {try {setShelf(await api<Shelf>('/api/collections'));} catch (e) {onNotice(errorKey(e));}}, [onNotice]);
  useEffect(() => {void load();}, [load]);
  const frames = devices.filter(d => d.is_bound);
  const name = (id: string) => frames.find(d => d.id === id)?.name || id;
  if (!shelf) return <div className="empty"><p>{t('loading')}</p></div>;
  if (!shelf.items.length) return <div className="empty"><BellPlus size={30} strokeWidth={1.4}/><p>{t('colNone')}</p></div>;
  return <>
    {!shelf.entitled && shelf.items.some(c => c.premium) && <button className="g-banner" onClick={onMembership}><Lock size={17}/>
      <span>{t('colNeedsMembership')}</span><strong>{t('mbRenew')}</strong></button>}
    <div className="col-grid">{shelf.items.map(c => {
      const locked = c.premium && !shelf.entitled;
      return <article key={c.id} className={`col-card ${c.subscribed ? 'subscribed' : ''}`}>
        <button className="col-covers" onClick={() => setOpen(c)} aria-label={titleOf(locale, c)}>
          {c.covers.slice(0, 3).map((work, i) => <span key={work.id} className={`col-cover col-cover-${i} ${work.orientation === 'portrait' ? 'tall' : ''}`}><Framed work={work} portrait={work.orientation === 'portrait'}/></span>)}
        </button>
        <div className="col-body">
          <p className="g-eyebrow">{t(`colCadence_${c.cadence}`)} · {t('colCount', {count: c.count})}{locked ? <> · <Lock size={11}/> {t('colMembers')}</> : null}</p>
          <h3>{titleOf(locale, c)}</h3>
          <p className="muted">{locale === 'zh' ? c.summary_zh : c.summary_en}</p>
          {c.subscribed && <p className="col-following"><BellRing size={15}/>{c.frames.length
            ? t('colOnFrames', {frames: c.frames.map(f => name(f.device_id)).join(locale === 'zh' ? '、' : ', ')}) : t('colNoFrames')}</p>}
          <div className="col-actions">
            <button className={`button ${c.subscribed ? '' : 'primary'}`} onClick={() => setOpen(c)}>{c.subscribed ? <Monitor size={16}/> : <BellPlus size={16}/>}
              {t(c.subscribed ? 'colChooseFrames' : 'colSubscribe')}</button>
            <small className="muted">{t('colUpdated', {when: ago(c.updated_at)})}</small>
          </div>
        </div>
      </article>;
    })}</div>
    {open && <SubscribeDialog collection={open} frames={frames} entitled={shelf.entitled} canEdit={canEdit} onClose={() => setOpen(null)} onMembership={onMembership}
      onDone={async key => {setOpen(null); onNotice(key); await load(); onRefresh();}}/>}
  </>;
}

function SubscribeDialog({collection: c, frames, entitled, canEdit, onClose, onDone, onMembership}: {
  collection: Collection; frames: Device[]; entitled: boolean; canEdit: boolean; onClose: () => void; onDone: (key: string) => Promise<void>; onMembership: () => void;
}) {
  const t = useTranslations();
  const locale = useLocale();
  const [works, setWorks] = useState<Artwork[]>(c.covers);
  const [chosen, setChosen] = useState<string[]>(c.frames.map(f => f.device_id));
  const [pace, setPace] = useState(c.frames[0]?.interval_seconds || 600);
  const [busy, setBusy] = useState(false), [error, setError] = useState('');
  useEffect(() => {api<Collection>(`/api/collections/${c.id}`).then(full => setWorks(full.works || full.covers)).catch(() => {/* the covers are enough */});}, [c.id]);
  const locked = c.premium && !entitled;
  const toggle = (id: string) => setChosen(old => old.includes(id) ? old.filter(x => x !== id) : [...old, id]);
  async function run(action: () => Promise<unknown>, done: string) {
    setBusy(true); setError('');
    try {await action(); await onDone(done);} catch (e) {setError(errorKey(e));} finally {setBusy(false);}
  }
  const save = () => run(() => api(`/api/collections/${c.id}/subscription`, {device_ids: chosen, interval_seconds: pace, matte_style: c.frames[0]?.matte_style || 'gallery_white'}, 'PUT'),
    c.subscribed ? 'colSaved' : 'colSubscribed');
  const stop = () => {if (window.confirm(t('colUnsubscribeConfirm', {title: titleOf(locale, c)}))) void run(() => api(`/api/collections/${c.id}/subscription`, {}, 'DELETE'), 'colUnsubscribed');};
  return <Modal title={titleOf(locale, c)} onClose={onClose} wide>
    <div className="col-dialog">
      <p className="g-lede">{locale === 'zh' ? c.summary_zh : c.summary_en}</p>
      <div className="col-strip">{works.map(work => <figure key={work.id} className={work.orientation === 'portrait' ? 'tall' : ''}><Framed work={work} portrait={work.orientation === 'portrait'}/>
        <figcaption><Plaque title={titleOf(locale, work)} by={work.creator}/></figcaption></figure>)}</div>
      {locked ? <div className="g-banner static"><Lock size={17}/><span>{t('colLocked')}</span>
        <button className="button small primary" onClick={() => {onClose(); onMembership();}}>{t('mbRenew')}</button></div> : <>
        <h3 className="col-dialog-title">{t('colPickFrames')}</h3>
        {frames.length === 0 ? <p className="muted">{t('colNoFramesYet')}</p> : <div className="col-frames">{frames.map(d => {
          const other = d.following && d.following.collection_id !== c.id ? titleOf(locale, d.following) : '';
          return <label key={d.id} className={`col-frame ${chosen.includes(d.id) ? 'chosen' : ''}`}>
            <input type="checkbox" checked={chosen.includes(d.id)} disabled={!canEdit} onChange={() => toggle(d.id)}/>
            <span className="col-frame-check">{chosen.includes(d.id) && <Check size={14}/>}</span>
            <span><strong>{d.name}</strong><small>{other ? t('colFrameFollows', {title: other}) : t(d.is_online ? 'online' : 'offline')}</small></span>
          </label>;
        })}</div>}
        <label className="field-label col-pace">{t('colPace')}<select value={pace} disabled={!canEdit} onChange={e => setPace(Number(e.target.value))}>
          {PACES.map(seconds => <option key={seconds} value={seconds}>{t('colPaceMinutes', {minutes: seconds / 60})}</option>)}</select></label>
        <p className="help-text"><RefreshCw size={13}/> {t('colFollowHint')}</p>
      </>}
      {error && <p className="form-error" role="alert">{t(t.has(error) ? error : 'requestError')}</p>}
      <div className="modal-actions">
        {c.subscribed && canEdit && <button type="button" className="button danger" disabled={busy} onClick={stop}>{t('colUnsubscribe')}</button>}
        <span className="spacer"/>
        <button type="button" className="button" onClick={onClose}>{t('close')}</button>
        {!locked && canEdit && <button type="button" className="button primary" disabled={busy} onClick={() => void save()}>
          <Check size={16}/>{t(busy ? 'sending' : c.subscribed ? 'colSave' : chosen.length ? 'colSubscribeFollow' : 'colSubscribe')}</button>}
      </div>
    </div>
  </Modal>;
}
