'use client';
/**
 * Collecting: a home buys one of a limited edition of a work. As with membership, nothing is charged online: the member
 * asks, pays as the payment note says, and an administrator confirms. A collected work is the home's own: it plays
 * without membership, stays after the artist withdraws it, and its original file and certificate can be opened here.
 */
import {useState} from 'react';
import {useLocale, useTranslations} from 'next-intl';
import {Award, Clock3, ExternalLink, FileBadge, X} from 'lucide-react';
import {api, errorKey, formatMoney, mediaUrl} from '@/lib/api';
import {formatDay, Framed, Section, titleOf} from '../shell/gallery';

export type Acquisition = {id: string; number: string; artwork_id: string; title_zh: string; title_en: string; creator: string; price_cents: number;
  edition_no: number | null; edition_size: number; status: 'pending' | 'confirmed' | 'cancelled' | 'rejected'; note: string; admin_note: string;
  created_at: number; decided_at: number | null; image_url: string; color: string; media_type: 'image' | 'video'; width: number; height: number; withdrawn: boolean};
export type Certificate = {ai_use?: 'none' | 'assisted' | 'generated' | ''; certificate_no: string; title_zh: string; title_en: string; artist: string; edition_no: number; edition_size: number; collector: string;
  acquired_at: number; width: number; height: number; sha256: string; issued_at: number; issuer: string};
export type CollectingData = {items: Acquisition[]; payment_note: {zh: string; en: string}; can_collect: boolean};

/** "No. 3 of 30" */
export const editionLabel = (t: ReturnType<typeof useTranslations>, no: number | null, size: number) => no ? t('edNumber', {no, size}) : t('edOf', {size});

/** The collector's certificate, as a sheet of paper. */
export function CertificateSheet({id}: {id: string}) {
  const t = useTranslations();
  const locale = useLocale();
  const [paper, setPaper] = useState<Certificate | null>(null), [open, setOpen] = useState(false), [error, setError] = useState('');
  async function show() {
    setOpen(o => !o);
    if (paper) return;
    try {setPaper(await api<Certificate>(`/api/editions/${id}/certificate`));} catch (e) {setError(errorKey(e));}
  }
  return <>
    <button type="button" className="button small" aria-expanded={open} onClick={() => void show()}><FileBadge size={15}/>{t('edCertificate')}</button>
    {open && error && <p className="form-error" role="alert">{t(t.has(error) ? error : 'requestError')}</p>}
    {open && paper && <div className="ed-paper">
      <p className="g-eyebrow">{t('edCertificateOf')}</p>
      <h4>{titleOf(locale, paper)}</h4>
      <p className="ed-paper-by">{paper.artist}</p>
      <dl>
        <div><dt>{t('edEdition')}</dt><dd>{t('edNumber', {no: paper.edition_no, size: paper.edition_size})}</dd></div>
        <div><dt>{t('edCollector')}</dt><dd>{paper.collector}</dd></div>
        <div><dt>{t('edAcquired')}</dt><dd>{formatDay(locale, paper.acquired_at)}</dd></div>
        <div><dt>{t('edCertificateNo')}</dt><dd>{paper.certificate_no}</dd></div>
        <div><dt>{t('resolution')}</dt><dd>{paper.width} × {paper.height}</dd></div>
        {paper.ai_use && <div><dt>{t('aiMaking')}</dt><dd>{t(`aiUse_${paper.ai_use}`)}</dd></div>}
        <div className="wide"><dt>{t('edFingerprint')}</dt><dd><code>{paper.sha256}</code></dd></div>
      </dl>
      <p className="ed-paper-note">{t('edCertificateNote')}</p>
    </div>}
  </>;
}

/** Account > Orders: the home's collected editions and its requests to collect. */
export function CollectionRequests({data, onChanged, onNotice, onOpen}: {
  data: CollectingData | null; onChanged: () => Promise<void>; onNotice: (key: string) => void; onOpen: (artworkId: string) => void;
}) {
  const t = useTranslations();
  const locale = useLocale();
  const [busy, setBusy] = useState('');
  if (!data?.items.length) return null;
  const note = locale === 'zh' ? data.payment_note.zh : data.payment_note.en;
  async function cancel(item: Acquisition) {
    if (!window.confirm(t('edCancelConfirm', {title: titleOf(locale, item)}))) return;
    setBusy(item.id);
    try {await api(`/api/editions/${item.id}/cancel`, {}); onNotice('edCancelled'); await onChanged();}
    catch (e) {onNotice(errorKey(e)); await onChanged();} finally {setBusy('');}
  }
  const owned = data.items.filter(i => i.status === 'confirmed'), waiting = data.items.filter(i => i.status === 'pending');
  const closed = data.items.filter(i => i.status === 'rejected' || i.status === 'cancelled').slice(0, 5);
  return <Section eyebrow={t('edEyebrow')} title={t('edMyCollection')} body={t('edMyCollectionBody')} className="ed-section">
    {waiting.length > 0 && note && <p className="mb-pay-note">{note}</p>}
    <div className="ed-list">{[...waiting, ...owned, ...closed].map(item => <article key={item.id} className={`ed-row ${item.status}`}>
      <button type="button" className="ed-thumb" onClick={() => onOpen(item.artwork_id)} aria-label={titleOf(locale, item)}>
        <Framed work={item} portrait={item.height > item.width}/></button>
      <div className="ed-row-main">
        <h3>{titleOf(locale, item)}</h3>
        <p className="lib-by">{item.creator}</p>
        <p className="ed-row-facts">{item.status === 'confirmed' ? <><Award size={14}/>{editionLabel(t, item.edition_no, item.edition_size)} · {formatDay(locale, item.decided_at)}</>
          : item.status === 'pending' ? <><Clock3 size={14}/>{t('edWaiting', {number: item.number})}</>
          : <><X size={14}/>{t(`edStatus_${item.status}`)}{item.admin_note ? ` · ${item.admin_note}` : ''}</>}</p>
        {item.status === 'confirmed' && item.withdrawn && <p className="help-text">{t('edKeptAfterWithdrawal')}</p>}
        <div className="ed-row-actions">
          {item.status === 'confirmed' && item.image_url && <a className="button small" href={mediaUrl(item.image_url)} target="_blank" rel="noreferrer"><ExternalLink size={15}/>{t('edOriginal')}</a>}
          {item.status === 'confirmed' && <CertificateSheet id={item.id}/>}
          {item.status === 'pending' && data.can_collect && <button className="button small" disabled={busy === item.id} onClick={() => void cancel(item)}>{t('edCancel')}</button>}
        </div>
      </div>
      <strong className="order-total">{formatMoney(locale, item.price_cents)}</strong>
    </article>)}</div>
  </Section>;
}
