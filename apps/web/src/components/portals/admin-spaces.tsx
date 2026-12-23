'use client';
/** The B2B inquiry pipeline: what venues asked for, and the follow-up state. */
import {useCallback, useEffect, useState} from 'react';
import {useLocale, useTranslations} from 'next-intl';
import {Download} from 'lucide-react';
import {api, downloadFile, errorKey, formatTime} from '@/lib/api';
import Modal from '../modal';
import {Kpi} from '../shell/ui';

const STATUSES = ['new', 'contacted', 'qualified', 'won', 'lost'] as const;
type SpaceInquiry = {id: string; company: string; contact_name: string; email: string; phone: string; city: string;
  market: 'cn' | 'na'; venue_type: string; screens: number; message: string; status: typeof STATUSES[number]; notes: string;
  source: string; consent_at: number; created_at: number; updated_at: number};
type Spaces = {items: SpaceInquiry[]; counts: Record<string, number>; total: number};

export function SpacesPanel({onNotice, onChanged}: {onNotice: (k: string) => void; onChanged: () => void}) {
  const t = useTranslations();
  const locale = useLocale();
  const [data, setData] = useState<Spaces | null>(null);
  const [filter, setFilter] = useState('');
  const [selected, setSelected] = useState<SpaceInquiry | null>(null);
  const load = useCallback(async () => {
    try {setData(await api<Spaces>('/api/admin/space-inquiries'));} catch (e) {onNotice(errorKey(e));}
  }, [onNotice]);
  useEffect(() => {void load();}, [load]);
  const shown = data ? (filter ? data.items.filter(row => row.status === filter) : data.items) : [];
  const tone = (status: string) => status === 'new' ? 'pending' : status === 'won' ? 'approved' : status === 'lost' ? 'bad' : 'muted';
  return <section>
    <div className="toolbar">
      <p className="muted toolbar-note">{t('adminIntro_spaces')}</p>
      <label className="toolbar-filter"><span className="visually-hidden">{t('spaceInquiryStatus')}</span>
        <select value={filter} onChange={e => setFilter(e.target.value)}><option value="">{t('allStatuses')}</option>{STATUSES.map(s => <option key={s} value={s}>{t(`spaceStatus_${s}`)}</option>)}</select></label>
      <button className="button primary toolbar-end" onClick={() => void downloadFile('/api/admin/space-inquiries.csv', 'miowl-space-inquiries.csv').catch(e => onNotice(errorKey(e)))}>
        <Download size={16}/>{t('usageExport')}</button>
    </div>
    {data && <section className="kpi-grid">
      <Kpi label={t('spacesNew')} value={data.counts.new || 0}/>
      <Kpi label={t('spacesQualified')} value={data.counts.qualified || 0}/>
      <Kpi label={t('spacesWon')} value={data.counts.won || 0}/>
    </section>}
    <div className="list-table" style={{'--cols': 'minmax(112px,.7fr) minmax(200px,1.5fr) minmax(150px,1.1fr) minmax(70px,.45fr) minmax(120px,.8fr) minmax(84px,.5fr)'} as React.CSSProperties}>
      <div className="list-row head"><span>{t('spaceInquiryWhen')}</span><span>{t('spaceInquiryCompany')}</span><span>{t('spaceInquiryMarket')} / {t('spaceInquiryCity')}</span><span>{t('spaceInquiryScreens')}</span><span>{t('spaceInquiryStatus')}</span><span/></div>
      {!data ? <p className="list-empty">{t('loading')}</p>
        : shown.length === 0 ? <p className="list-empty">{t('spaceInquiryEmpty')}</p>
        : shown.map(row => <div key={row.id} className="list-row">
          <span>{formatTime(locale, row.created_at)}<small>{row.id}</small></span>
          <span>{row.company}<small>{row.contact_name} · {row.email}</small></span>
          <span>{t(`spacesMarket_${row.market}`)}<small>{row.city || '—'}{row.venue_type ? ` · ${row.venue_type}` : ''}</small></span>
          <span className="num">{row.screens}</span>
          <span><span className={`tag tag-${tone(row.status)}`}>{t(`spaceStatus_${row.status}`)}</span></span>
          <span><button type="button" className="button small" onClick={() => setSelected(row)}>{t('spaceInquiryOpen')}</button></span>
        </div>)}
    </div>
    {selected && <InquiryDialog inquiry={selected} onClose={() => setSelected(null)} onChanged={async () => {setSelected(null); await load(); onChanged();}} onNotice={onNotice}/>}
  </section>;
}

function InquiryDialog({inquiry, onClose, onChanged, onNotice}: {inquiry: SpaceInquiry; onClose: () => void; onChanged: () => Promise<void>; onNotice: (k: string) => void}) {
  const t = useTranslations();
  const locale = useLocale();
  const [status, setStatus] = useState(inquiry.status);
  const [notes, setNotes] = useState(inquiry.notes);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  async function save(event: React.FormEvent) {
    event.preventDefault(); setBusy(true); setError('');
    try {
      await api(`/api/admin/space-inquiries/${inquiry.id}`, {status, notes: notes.trim()}, 'PATCH');
      onNotice('spaceInquirySaved'); await onChanged();
    } catch (e) {setError(errorKey(e)); setBusy(false);}
  }
  return <Modal title={t('spaceInquiryModalTitle')} onClose={() => !busy && onClose()} wide>
    <form className="space-inquiry-form" onSubmit={save}>
      <dl className="space-details">
        <div><dt>{t('spaceInquiryCompany')}</dt><dd>{inquiry.company}</dd></div>
        <div><dt>{t('spaceInquiryContact')}</dt><dd>{inquiry.contact_name}</dd></div>
        <div><dt>{t('spaceInquiryEmail')}</dt><dd><a href={`mailto:${inquiry.email}`}>{inquiry.email}</a></dd></div>
        <div><dt>{t('spaceInquiryPhone')}</dt><dd>{inquiry.phone || '—'}</dd></div>
        <div><dt>{t('spaceInquiryMarket')}</dt><dd>{t(`spacesMarket_${inquiry.market}`)}</dd></div>
        <div><dt>{t('spaceInquiryCity')}</dt><dd>{inquiry.city || '—'}</dd></div>
        <div><dt>{t('spaceInquiryVenue')}</dt><dd>{inquiry.venue_type || '—'}</dd></div>
        <div><dt>{t('spaceInquiryScreens')}</dt><dd>{t('spaceInquiryScreensCount', {count: inquiry.screens})}</dd></div>
        <div><dt>{t('spaceInquiryWhen')}</dt><dd>{formatTime(locale, inquiry.created_at)}</dd></div>
      </dl>
      {inquiry.message && <><h3 className="g-sub">{t('spaceInquiryMessage')}</h3><p className="dialog-copy space-copy">{inquiry.message}</p></>}
      <div className="field-grid space-followup">
        <label className="field-label">{t('spaceInquiryStatus')}<select value={status} onChange={e => setStatus(e.target.value as SpaceInquiry['status'])}>{STATUSES.map(s => <option key={s} value={s}>{t(`spaceStatus_${s}`)}</option>)}</select></label>
        <label className="field-label">{t('spaceInquiryNotes')}<textarea rows={3} maxLength={2000} value={notes} onChange={e => setNotes(e.target.value)} placeholder={t('spaceInquiryNotesPlaceholder')}/></label>
      </div>
      {error && <p className="form-error" role="alert">{t(t.has(error) ? error : 'requestError')}</p>}
      <div className="modal-actions"><button type="button" className="button" disabled={busy} onClick={onClose}>{t('cancel')}</button><button type="submit" className="button primary" disabled={busy}>{t(busy ? 'sending' : 'spaceInquirySave')}</button></div>
    </form>
  </Modal>;
}
