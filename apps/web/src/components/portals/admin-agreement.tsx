'use client';
/**
 * The artist agreement in the console: the version in force, who has signed it, and publishing a new version.
 * Publishing never changes what artists already signed; they confirm the new version before submitting new works.
 */
import {useCallback, useEffect, useState} from 'react';
import {useLocale, useTranslations} from 'next-intl';
import {FilePen, Send} from 'lucide-react';
import {api, errorKey} from '@/lib/api';
import {Kpi} from '../shell/ui';
import {formatDay} from '../shell/gallery';
import {AgreementDoc, AgreementSheet} from './artist-agreement';

type Version = {version: number; title_zh: string; title_en: string; published_at: number; published_by_email: string | null; signatures: number};
type AgreementDraft = Pick<AgreementDoc, 'title_zh' | 'title_en' | 'body_zh' | 'body_en'> & {updated_at: number;
  updated_by_email: string | null; next_version: number};
type Data = {agreement: AgreementDoc; versions: Version[]; artists: number; signed_current: number; draft: AgreementDraft | null};

export function AgreementPanel({onNotice, onChanged}: {onNotice: (k: string) => void; onChanged: () => Promise<void>}) {
  const t = useTranslations();
  const locale = useLocale();
  const [data, setData] = useState<Data | null>(null);
  const [draft, setDraft] = useState<Pick<AgreementDoc, 'title_zh' | 'title_en' | 'body_zh' | 'body_en'> | null>(null);
  const [busy, setBusy] = useState(false);
  const load = useCallback(async () => {try {setData(await api<Data>('/api/admin/agreement'));} catch (e) {onNotice(errorKey(e));}}, [onNotice]);
  useEffect(() => {void load();}, [load]);
  if (!data) return <div className="empty"><p>{t('loading')}</p></div>;
  const a = data.agreement;
  async function publish(event: React.FormEvent) {
    event.preventDefault();
    if (!draft || !window.confirm(t('aaDraftPublishConfirm', {version: data!.agreement.version + 1}))) return;
    setBusy(true);
    try {
      await api('/api/admin/agreement/draft', draft, 'PUT');
      await api('/api/admin/agreement/draft/publish', {});
      setDraft(null); onNotice('aaPublished'); await load(); await onChanged();
    } catch (e) {onNotice(errorKey(e));} finally {setBusy(false);}
  }
  async function saveDraft() {
    if (!draft) return;
    setBusy(true);
    try {await api('/api/admin/agreement/draft', draft, 'PUT'); setDraft(null); onNotice('aaDraftSaved'); await load();}
    catch (e) {onNotice(errorKey(e));} finally {setBusy(false);}
  }
  async function discardDraft() {
    if (!data?.draft || !window.confirm(t('aaDraftDiscardConfirm'))) return;
    setBusy(true);
    try {await api('/api/admin/agreement/draft', {}, 'DELETE'); onNotice('aaDraftDiscarded'); await load();}
    catch (e) {onNotice(errorKey(e));} finally {setBusy(false);}
  }
  const set = (key: keyof NonNullable<typeof draft>, value: string) => setDraft(old => old && {...old, [key]: value});
  return <section>
    <section className="kpi-grid">
      <Kpi label={t('aaVersion')} value={t('aaVersionN', {version: a.version})} sub={formatDay(locale, a.published_at)}/>
      <Kpi label={t('aaSigned')} value={`${data.signed_current} / ${data.artists}`} sub={t('aaSignedSub')} tone={data.signed_current < data.artists ? 'warn' : undefined}/>
    </section>
    {draft ? <form className="panel aa-editor" onSubmit={publish}>
      <h2>{t('aaNewTitle', {version: a.version + 1})}</h2><p className="muted">{t('aaNewBody')}</p>
      <div className="form-grid">
        <label className="field-label">{t('productsNameZh')}<input required maxLength={120} value={draft.title_zh} onChange={e => set('title_zh', e.target.value)}/></label>
        <label className="field-label">{t('productsNameEn')}<input required maxLength={120} value={draft.title_en} onChange={e => set('title_en', e.target.value)}/></label>
        <label className="field-label">{t('aaBodyZh')}<textarea required rows={22} value={draft.body_zh} onChange={e => set('body_zh', e.target.value)}/></label>
        <label className="field-label">{t('aaBodyEn')}<textarea required rows={22} value={draft.body_en} onChange={e => set('body_en', e.target.value)}/></label>
      </div>
      <p className="help-text">{t('aaFormatHint')}</p>
      <div className="order-actions">
        <button type="button" className="button" disabled={busy} onClick={() => void saveDraft()}>{t('aaSaveDraft')}</button>
        <button className="button primary" disabled={busy}><Send size={16}/>{t('aaPublish', {version: a.version + 1})}</button>
        <button type="button" className="button" disabled={busy} onClick={() => setDraft(null)}>{t('cancel')}</button>
      </div>
    </form> : <div className="agr-layout">
      <AgreementSheet doc={a}/>
      <aside className="agr-side"><div className="agr-card">
        <h2>{t('aaVersions')}</h2>
        <ul className="am-renewals">{data.versions.map(v => <li key={v.version}>
          <span><strong>{t('aaVersionN', {version: v.version})}</strong><small>{formatDay(locale, v.published_at)}{v.published_by_email ? ` · ${v.published_by_email}` : ''}</small></span>
          <span className="tag tag-muted">{t('aaSignatures', {count: v.signatures})}</span>
        </li>)}</ul>
        <button className="button primary" onClick={() => setDraft(data.draft ? {title_zh: data.draft.title_zh, title_en: data.draft.title_en, body_zh: data.draft.body_zh, body_en: data.draft.body_en} : {title_zh: a.title_zh, title_en: a.title_en, body_zh: a.body_zh, body_en: a.body_en})}><FilePen size={16}/>{t(data.draft ? 'aaEditDraft' : 'aaEdit')}</button>
        <p className="help-text">{t('aaEditHint')}</p>
        {data.draft && <div className="aa-draft-box">
          <h3>{t('aaDraftTitle')}</h3>
          <p>{t('aaDraftHint', {version: data.draft.next_version, current: a.version})}</p>
          <p className="muted">{t('aaDraftUpdated', {date: formatDay(locale, data.draft.updated_at), who: data.draft.updated_by_email ? ` · ${data.draft.updated_by_email}` : ''})}</p>
          <div className="order-actions">
            <button type="button" className="button small" disabled={busy} onClick={() => void discardDraft()}>{t('aaDraftDiscard')}</button>
          </div>
        </div>}
      </div></aside>
    </div>}
  </section>;
}
