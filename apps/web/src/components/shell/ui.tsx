'use client';
/** Small building blocks shared by every portal. */
import {useCallback, useEffect, useRef, useState} from 'react';
import {useTranslations} from 'next-intl';
import {ChevronLeft, ChevronRight, CircleAlert, CircleCheck, Copy, X} from 'lucide-react';
import {mediaUrl} from '@/lib/api';

/** Notice keys that report success; anything else is shown as an error. */
const SUCCESS = new Set([
  'pairSuccess', 'applied', 'sent', 'queued', 'saveSuccess', 'artworkSaved', 'playlistSaved', 'playlistDeleted', 'creationSaved',
  'wallGroupSaved', 'wallSceneSaved', 'wallDeploymentCreated', 'wallDeleted', 'studioProjectSaved', 'scheduleSaved', 'scheduleDeleted',
  'deviceUnpaired', 'teamInviteCreated', 'teamLinkCopied', 'teamPasswordChanged',
  'artistSubmitted', 'artistUploaded', 'artistWithdrawn', 'artistDeleted',
  'adminApproved', 'adminRejected', 'adminUnpublished', 'artBatchDone',
  'adminUserCreated', 'adminSignedOut', 'adminArtistSuspended', 'adminArtistRestored', 'adminAnnouncementSaved',
  'adminAnnouncementDeleted', 'adminFeedbackSaved', 'adminLinkCreated', 'adminSettingsSaved', 'feedbackSent', 'linkCopied',
  'earnPayoutSaved', 'rightsSaved', 'royaltyMarkedPaid', 'acatSaved', 'acatDeleted', 'labQueued', 'labCancelled', 'labDeleted', 'labKeptNotice', 'aisSaved', 'aisKeyRemoved', 'artistWithdrawScheduled', 'artistWithdrawCancelled', 'aeConfirmed', 'edRequested', 'edCancelled',
  'wePublished', 'weDiscarded', 'weRestored', 'wePageCreated', 'wePageDeleted', 'weImageUploaded', 'weImageDeleted',
  'agrSigned', 'amConfirmed', 'amAdjusted', 'amPlanSaved', 'amPlanDeleted', 'acSaved', 'acDeleted', 'agSaved', 'agDeleted', 'asSaved', 'aaPublished', 'mbCancelled', 'mbRequested', 'colSaved', 'colSubscribed', 'colUnsubscribed', 'fsSaved',
  'orderCancelled', 'productSaved', 'productDeleted', 'ordersMoved_confirmed', 'ordersMoved_shipped', 'ordersMoved_delivered', 'ordersMoved_cancelled',
  'spaceActivated', 'spaceInvoiceCreated', 'spaceInquirySaved', 'spacePausedNotice', 'spaceResumedNotice', 'spaceEndedNotice', 'spaceRecordSaved', 'spaceInviteCreated', 'aiPackPurchased', 'aaDraftSaved', 'aaDraftDiscarded', 'naPricingSaved', 'spacePricingSaved', 'billingStripeSaved', 'billingStripeCleared',
]);

/** A message key that clears itself after a few seconds. */
export function useNotice(timeout = 6500): [string, (key: string) => void] {
  const [notice, setNotice] = useState('');
  useEffect(() => {if (!notice) return; const timer = window.setTimeout(() => setNotice(''), timeout); return () => window.clearTimeout(timer);}, [notice, timeout]);
  return [notice, setNotice];
}

export function Notice({notice, onClose}: {notice: string; onClose?: () => void}) {
  const t = useTranslations();
  if (!notice) return null;
  const ok = SUCCESS.has(notice);
  return <div className={`toast ${ok ? '' : 'toast-error'}`} role={ok ? 'status' : 'alert'}>
    {ok ? <CircleCheck size={18}/> : <CircleAlert size={18}/>}<span>{t(t.has(notice) ? notice : 'requestError')}</span>
    {onClose && <button onClick={onClose} aria-label={t('close')}><X size={17}/></button>}
  </div>;
}

export function Kpi({label, value, sub, tone, onClick}: {label: string; value: React.ReactNode; sub?: string; tone?: 'good' | 'warn' | 'bad'; onClick?: () => void}) {
  const body = <><span>{label}</span><strong>{value}</strong>{sub && <small>{sub}</small>}</>;
  return onClick
    ? <button type="button" className={`kpi kpi-link ${tone || ''}`} onClick={onClick}>{body}</button>
    : <article className={`kpi ${tone || ''}`}>{body}</article>;
}

export function StatusBadge({status, prefix = 'catalogStatus_'}: {status: string; prefix?: string}) {
  const t = useTranslations();
  const key = `${prefix}${status}`;
  return <span className={`badge badge-${status}`}>{t.has(key) ? t(key) : status}</span>;
}

export function WorkMedia({work}: {work: {image_url: string; media_type: 'image' | 'video'; title_en: string}}) {
  return work.media_type === 'video'
    ? <video src={mediaUrl(work.image_url)} muted playsInline preload="metadata" controls aria-label={work.title_en}/>
    : <img src={mediaUrl(work.image_url)} alt={work.title_en}/>;
}

/** "1–50 of 120" with previous/next. */
export function Pager({total, offset, size, onOffset}: {total: number; offset: number; size: number; onOffset: (next: number) => void}) {
  const t = useTranslations();
  if (total <= size) return null;
  return <div className="pager">
    <button className="button small" disabled={offset === 0} onClick={() => onOffset(Math.max(0, offset - size))}><ChevronLeft size={15}/>{t('pagePrevious')}</button>
    <span>{t('pageRange', {from: offset + 1, to: Math.min(total, offset + size), total})}</span>
    <button className="button small" disabled={offset + size >= total} onClick={() => onOffset(offset + size)}>{t('pageNext')}<ChevronRight size={15}/></button>
  </div>;
}

/** Read-only link with a copy button (setup links, reset links). */
export function CopyField({value, label}: {value: string; label: string}) {
  const t = useTranslations();
  const [copied, setCopied] = useState(false);
  async function copy() {
    try {await navigator.clipboard.writeText(value); setCopied(true);} catch {window.prompt(label, value);}
  }
  return <div className="copy-field">
    <input readOnly value={value} aria-label={label} onFocus={e => e.currentTarget.select()}/>
    <button type="button" className="button small" onClick={() => void copy()}><Copy size={15}/>{t(copied ? 'browserFrameCopied' : 'browserFrameCopy')}</button>
  </div>;
}

/** Side panel for record details. Closes with Esc, the backdrop or the close button. */
export function Drawer({title, subtitle, onClose, children, footer}: {title: string; subtitle?: string; onClose: () => void; children: React.ReactNode; footer?: React.ReactNode}) {
  const t = useTranslations();
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => {const dialog = ref.current; dialog?.showModal(); return () => dialog?.close();}, []);
  return <dialog ref={ref} className="drawer" aria-labelledby="drawer-title" onCancel={e => {e.preventDefault(); onClose();}} onClick={e => {if (e.target === ref.current) onClose();}}>
    <div className="drawer-inner">
      <header className="drawer-heading"><div><h2 id="drawer-title">{title}</h2>{subtitle && <p className="muted">{subtitle}</p>}</div>
        <button className="icon-button" onClick={onClose} aria-label={t('close')}><X size={20}/></button></header>
      <div className="drawer-body">{children}</div>
      {footer && <footer className="drawer-footer">{footer}</footer>}
    </div>
  </dialog>;
}

/** Debounced value for search boxes. */
export function useDebounced<T>(value: T, delay = 250): T {
  const [current, setCurrent] = useState(value);
  useEffect(() => {const timer = window.setTimeout(() => setCurrent(value), delay); return () => window.clearTimeout(timer);}, [value, delay]);
  return current;
}

/** Load-on-change helper: runs `load` whenever its dependencies change and exposes a manual reload. */
export function useLoader<T>(load: () => Promise<T>, onError: (key: string) => void): [T | null, () => void] {
  const [data, setData] = useState<T | null>(null);
  const run = useCallback(() => {load().then(setData).catch(e => onError(e instanceof Error ? e.message : 'requestError'));}, [load, onError]);
  useEffect(() => {run();}, [run]);
  return [data, run];
}
