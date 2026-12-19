'use client';
/**
 * A shared work (an artist's, the platform's, a sample) as a member sees it: the picture in a frame, who made it, how it
 * will sit on each of the home's frames, and - when the artist offers a limited edition - collecting it. Members see a
 * preview; the original file opens once the home has collected the work.
 */
import {useState} from 'react';
import {useLocale, useTranslations} from 'next-intl';
import {Award, Clock3, Crop, ExternalLink, Frame, Hourglass, ImagePlus, Lock, ShieldCheck, Sparkles, Wind} from 'lucide-react';
import {api, Artwork, Device, errorKey, fitOf, formatMoney, mediaUrl, screenRatio} from '@/lib/api';
import {CategoryName} from '@/lib/categories';
import Modal from '../modal';
import {formatDay, Framed, titleOf} from '../shell/gallery';
import {Acquisition, CertificateSheet, editionLabel} from './collecting';

/** The frame format a picture is closest to: "16:9", "4:3", "3:2" or "1:1". */
export function formatOf(width: number, height: number): string {
  if (!width || !height) return '16:9';
  const ratio = Math.max(width, height) / Math.min(width, height);
  return ([['16:9', 16 / 9], ['3:2', 3 / 2], ['4:3', 4 / 3], ['1:1', 1]] as const).reduce((best, next) => Math.abs(next[1] - ratio) < Math.abs(best[1] - ratio) ? next : best)[0];
}

export function WorkDialog({art, devices, canCollect, entitled, request, paymentNote, onClose, onChanged, onNotice, onOrders, onMembership, onCreate}: {
  art: Artwork; devices: Device[]; canCollect: boolean; entitled: boolean; request?: Acquisition; paymentNote?: {zh: string; en: string};
  onClose: () => void; onChanged: () => Promise<void>; onNotice: (key: string) => void; onOrders: () => void; onMembership: () => void; onCreate?: () => void;
}) {
  const t = useTranslations();
  const locale = useLocale();
  const [asking, setAsking] = useState(false), [note, setNote] = useState(''), [busy, setBusy] = useState(false), [error, setError] = useState('');
  const bound = devices.filter(d => d.is_bound);
  const portrait = art.height > art.width;
  const format = formatOf(art.width, art.height);
  const locked = !!art.premium && !entitled && !art.collected;
  const payment = paymentNote ? (locale === 'zh' ? paymentNote.zh : paymentNote.en) : '';
  async function collect(event: React.FormEvent) {
    event.preventDefault(); setBusy(true); setError('');
    try {await api('/api/editions', {artwork_id: art.id, note: note.trim()}); setAsking(false); onNotice('edRequested'); await onChanged();}
    catch (e) {setError(errorKey(e));} finally {setBusy(false);}
  }
  return <Modal title={titleOf(locale, art)} onClose={onClose} wide>
    <div className="wd">
      <div className="wd-picture">
        <Framed work={art} portrait={portrait}/>
        <p className="wd-under">{art.original ? t('wdOriginal') : t('wdPreview')}</p>
        {art.collected && art.image_url && <a className="button small" href={mediaUrl(art.image_url)} target="_blank" rel="noreferrer"><ExternalLink size={15}/>{t('edOriginal')}</a>}
      </div>
      <div className="wd-text">
        <p className="g-eyebrow"><CategoryName k={art.category}/> · {t(art.premium ? 'libMemberWork' : 'sample')}</p>
        <h3 className="wd-by">{art.creator}</h3>
        {art.description && <p className="wd-description">{art.description}</p>}
        {art.ai_note && (art.ai_use === 'assisted' || art.ai_use === 'generated') && <p className="wd-ai-note"><Sparkles size={13}/>{art.ai_note}</p>}
        <div className="g-chips">
          {art.collected && <span className="g-chip seal"><Award size={12}/>{editionLabel(t, art.collected.edition_no, art.collected.edition_size)}</span>}
          {locked && <button type="button" className="g-chip" onClick={onMembership}><Lock size={12}/>{t('membership_required')}</button>}
          {art.withdraw_at && !art.collected && <span className="g-chip warn"><Hourglass size={12}/>{t('wdLeaving', {date: formatDay(locale, art.withdraw_at)})}</span>}
          {(art.ai_use === 'assisted' || art.ai_use === 'generated') && <span className="g-chip ai" title={art.ai_note || undefined}><Sparkles size={12}/>{t(`aiUse_${art.ai_use}`)}</span>}
          {art.media_type === 'image' && art.allow_motion && <span className="g-chip quiet"><Wind size={12}/>{t('wdMotionAllowed')}</span>}
          <span className="g-chip quiet"><Crop size={12}/>{t(art.allow_crop ? 'wdCropAllowed' : 'wdCropNotAllowed')}</span>
          {art.premium && <span className="g-chip quiet"><ShieldCheck size={12}/>{t(art.allow_derivatives ? 'wdDerivativesAllowed' : 'wdDerivativesNotAllowed')}</span>}
        </div>
        <dl className="wd-facts">
          <div><dt>{t('wdFormat')}</dt><dd>{format === '1:1' ? t('wdSquare') : `${format} · ${t(portrait ? 'portrait' : 'landscape')}`}</dd></div>
          <div><dt>{t('resolution')}</dt><dd>{art.width} × {art.height}</dd></div>
        </dl>
        {art.media_type === 'image' && bound.length > 0 && <div className="wd-frames">
          <h4><Frame size={15}/>{t('wdOnYourFrames')}</h4>
          <ul>{bound.map(d => {
            const fit = fitOf(art, screenRatio(d.aspect, d.orientation), d.settings?.fit);
            return <li key={d.id}><strong>{d.name}</strong><span className="wd-frame-format">{d.aspect || '16:9'}</span><span className={`wd-fit ${fit}`}>{t(`fit_${fit}`)}</span></li>;
          })}</ul>
        </div>}

        {art.collected ? <div className="wd-edition owned">
          <p><Award size={16}/><strong>{t('edYours', {date: formatDay(locale, art.collected.acquired_at)})}</strong></p>
          <p className="muted">{t('edYoursBody')}</p>
          <CertificateSheet id={art.collected.id}/>
        </div>
        : request ? <div className="wd-edition">
          <p><Clock3 size={16}/><strong>{t('edWaiting', {number: request.number})}</strong></p>
          {payment && <p className="mb-pay-note">{payment}</p>}
          <button type="button" className="button small" onClick={onOrders}>{t('edSeeRequest')}</button>
        </div>
        : art.edition ? <div className="wd-edition">
          <div className="wd-edition-head"><div><p className="g-eyebrow">{t('edLimited')}</p>
            <strong className="wd-price">{formatMoney(locale, art.edition.price_cents)}</strong></div>
            <p className="muted">{art.edition.left > 0 ? t('edLeft', {left: art.edition.left, size: art.edition.size}) : t('edSoldOut', {size: art.edition.size})}</p></div>
          <p className="muted">{t('edWhatYouGet')}</p>
          {!asking ? <button type="button" className="button primary" disabled={!canCollect || art.edition.left < 1} title={canCollect ? undefined : t('edOwnerOnly')}
            onClick={() => setAsking(true)}><Award size={16}/>{t('edCollect')}</button>
          : <form onSubmit={collect} className="wd-ask">
            <p className="help-text">{t('edHowItWorks')}</p>
            {payment && <p className="mb-pay-note">{payment}</p>}
            <label>{t('edNote')}<textarea rows={2} maxLength={500} value={note} onChange={e => setNote(e.target.value)} placeholder={t('edNotePlaceholder')}/></label>
            {error && <p className="form-error" role="alert">{t(t.has(error) ? error : 'requestError')}</p>}
            <div className="modal-actions"><button type="button" className="button" onClick={() => setAsking(false)}>{t('cancel')}</button>
              <button className="button primary" disabled={busy}>{t(busy ? 'sending' : 'edConfirmRequest')}</button></div>
          </form>}
        </div> : null}
        {onCreate && art.media_type === 'image' && (art.allow_derivatives || !art.premium) && <button className="text-button" onClick={onCreate}><ImagePlus size={15}/>{t('editInStudio')}</button>}
      </div>
    </div>
  </Modal>;
}
