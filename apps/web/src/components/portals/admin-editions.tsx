'use client';
/**
 * Limited editions in the console: members ask to collect a work, pay outside ArtFrame, and an administrator confirms
 * the payment here. Confirming gives the home the next number of the edition and the original file, and credits the
 * artist's share to that month's statement.
 */
import {useCallback, useEffect, useState} from 'react';
import {useLocale, useTranslations} from 'next-intl';
import {Ban, Check, ChevronRight, Search} from 'lucide-react';
import {api, errorKey, formatMoney, formatTime} from '@/lib/api';
import {Drawer, Kpi, useDebounced, WorkMedia} from '../shell/ui';

type Status = 'pending' | 'confirmed' | 'rejected' | 'cancelled';
type Request = {id: string; number: string; artwork_id: string; title_zh: string; title_en: string; creator: string; price_cents: number; artist_share_cents: number;
  edition_no: number | null; edition_size: number; status: Status; note: string; admin_note: string; payment_reference: string; created_at: number; decided_at: number | null;
  image_url: string; media_type: 'image' | 'video'; home: string; requester_email: string | null; requester_name: string | null; withdrawn: boolean};
type Queue = {share_percent: number; counts: Record<Status, number>; confirmed_cents: number; artist_share_cents: number; items: Request[]};
const TAG: Record<Status, string> = {pending: 'tag-pending', confirmed: 'tag-approved', rejected: 'tag-bad', cancelled: 'tag-muted'};

export function EditionsPanel({onNotice, onChanged}: {onNotice: (k: string) => void; onChanged: () => Promise<void>}) {
  const t = useTranslations();
  const locale = useLocale();
  const [status, setStatus] = useState<Status | 'all'>('pending'), [query, setQuery] = useState('');
  const [data, setData] = useState<Queue | null>(null);
  const [open, setOpen] = useState<Request | null>(null);
  const q = useDebounced(query);
  const load = useCallback(async () => {
    try {setData(await api<Queue>(`/api/admin/editions?${new URLSearchParams({status, q})}`));} catch (e) {onNotice(errorKey(e));}
  }, [status, q, onNotice]);
  useEffect(() => {void load();}, [load]);
  const title = (r: Request) => locale === 'zh' ? r.title_zh : r.title_en;
  return <section>
    {data && <section className="kpi-grid">
      <Kpi label={t('aeStatus_pending')} value={data.counts.pending} sub={t('aePendingSub')} tone={data.counts.pending ? 'warn' : undefined} onClick={() => setStatus('pending')}/>
      <Kpi label={t('aeStatus_confirmed')} value={data.counts.confirmed} onClick={() => setStatus('confirmed')}/>
      <Kpi label={t('aeSales')} value={formatMoney(locale, data.confirmed_cents)} sub={t('aeSalesSub')}/>
      <Kpi label={t('aeArtistShare')} value={formatMoney(locale, data.artist_share_cents)} sub={t('aeArtistShareSub', {share: data.share_percent})}/>
    </section>}
    <div className="toolbar">
      <label className="search-field"><Search size={17}/><input value={query} onChange={e => setQuery(e.target.value)} placeholder={t('aeSearch')} aria-label={t('aeSearch')}/></label>
      <select value={status} onChange={e => setStatus(e.target.value as Status | 'all')} aria-label={t('earnStatusCol')}>
        {(['pending', 'confirmed', 'rejected', 'cancelled', 'all'] as const).map(s => <option key={s} value={s}>{t(s === 'all' ? 'amAllRequests' : `aeStatus_${s}`)}</option>)}</select>
    </div>
    <div className="list-table" style={{'--cols': 'minmax(130px,1fr) minmax(200px,1.8fr) minmax(170px,1.4fr) minmax(90px,.7fr) minmax(100px,.8fr) 18px'} as React.CSSProperties}>
      <div className="list-row head"><span>{t('mbColNumber')}</span><span>{t('usageWork')}</span><span>{t('amHome')}</span><span>{t('mbColPrice')}</span><span>{t('earnStatusCol')}</span><span/></div>
      {!data ? <p className="list-empty">{t('loading')}</p> : data.items.length === 0 ? <p className="list-empty">{t(status === 'pending' ? 'aeNoPending' : 'amNoRequests')}</p>
        : data.items.map(r => <button key={r.id} className="list-row" onClick={() => setOpen(r)}>
          <span><strong>{r.number}</strong><small>{formatTime(locale, r.created_at)}</small></span>
          <span><strong>{title(r)}</strong><small>{r.creator} · {r.edition_no ? t('edNumber', {no: r.edition_no, size: r.edition_size}) : t('aeEditionOf', {size: r.edition_size})}</small></span>
          <span><strong>{r.home}</strong><small>{r.requester_email}</small></span>
          <span className="num"><strong>{formatMoney(locale, r.price_cents)}</strong></span>
          <span><span className={`tag ${TAG[r.status]}`}>{t(`aeStatus_${r.status}`)}</span></span>
          <ChevronRight size={16}/>
        </button>)}
    </div>
    {open && <RequestDrawer request={open} share={data?.share_percent ?? 70} onClose={() => setOpen(null)} onNotice={onNotice}
      onDone={async saved => {setOpen(saved); await load(); await onChanged();}}/>}
  </section>;
}

function RequestDrawer({request: r, share, onClose, onDone, onNotice}: {request: Request; share: number; onClose: () => void; onDone: (r: Request) => Promise<void>; onNotice: (k: string) => void}) {
  const t = useTranslations();
  const locale = useLocale();
  const [reference, setReference] = useState(''), [note, setNote] = useState(''), [busy, setBusy] = useState(false);
  async function decide(action: 'confirm' | 'reject') {
    setBusy(true);
    try {
      const body = action === 'confirm' ? {payment_reference: reference.trim(), admin_note: note.trim()} : {admin_note: note.trim()};
      const saved = await api<Partial<Request>>(`/api/admin/editions/${r.id}/${action}`, body);
      onNotice(action === 'confirm' ? 'aeConfirmed' : 'aeRejected'); await onDone({...r, ...saved});
    } catch (e) {onNotice(errorKey(e));} finally {setBusy(false);}
  }
  const pending = r.status === 'pending';
  const artist = pending ? Math.round(r.price_cents * share / 100) : r.artist_share_cents;
  return <Drawer title={r.number} subtitle={`${t(`aeStatus_${r.status}`)} · ${formatTime(locale, r.created_at)}`} onClose={onClose}
    footer={pending ? <div className="order-actions">
      <button className="button primary" disabled={busy || !reference.trim()} title={reference.trim() ? undefined : t('reference_required')} onClick={() => void decide('confirm')}><Check size={16}/>{t('aeConfirm')}</button>
      <button className="button danger" disabled={busy || !note.trim()} title={note.trim() ? undefined : t('amRejectNeedsNote')} onClick={() => void decide('reject')}><Ban size={16}/>{t('amReject')}</button>
    </div> : undefined}>
    <div className="dialog-media"><WorkMedia work={r}/></div>
    <dl className="meta-list">
      <div><dt>{t('usageWork')}</dt><dd>{locale === 'zh' ? r.title_zh : r.title_en}<small>{r.creator}{r.withdrawn ? ` · ${t('catalogStatus_withdrawn')}` : ''}</small></dd></div>
      <div><dt>{t('edEdition')}</dt><dd>{r.edition_no ? t('edNumber', {no: r.edition_no, size: r.edition_size}) : t('aeEditionOf', {size: r.edition_size})}</dd></div>
      <div><dt>{t('amHome')}</dt><dd>{r.home}<small>{r.requester_name} · {r.requester_email}</small></dd></div>
      <div><dt>{t('mbColPrice')}</dt><dd><strong>{formatMoney(locale, r.price_cents)}</strong><small>{t('aeShareLine', {artist: formatMoney(locale, artist), platform: formatMoney(locale, r.price_cents - artist)})}</small></dd></div>
      {r.note && <div><dt>{t('amMemberNote')}</dt><dd>{r.note}</dd></div>}
      {r.status === 'confirmed' && <div><dt>{t('amReference')}</dt><dd>{r.payment_reference}</dd></div>}
      {!pending && r.decided_at && <div><dt>{t('amDecided')}</dt><dd>{formatTime(locale, r.decided_at)}</dd></div>}
      {!pending && r.admin_note && <div><dt>{t('amAdminNote')}</dt><dd>{r.admin_note}</dd></div>}
    </dl>
    {pending && <>
      <label className="field-label">{t('amReference')}<input maxLength={120} value={reference} onChange={e => setReference(e.target.value)} placeholder={t('amReferenceHint')}/></label>
      <label className="field-label">{t('amAdminNote')}<textarea rows={3} maxLength={500} value={note} onChange={e => setNote(e.target.value)}/></label>
      <p className="help-text">{t('aeConfirmHelp')}</p>
    </>}
  </Drawer>;
}
