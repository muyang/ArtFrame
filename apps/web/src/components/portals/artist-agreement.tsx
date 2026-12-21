'use client';
/**
 * Artist studio > Agreement: the cooperation agreement between an artist and the platform. It is read here, signed once
 * (legal name, on whose behalf), and signed again only when a new version is published. Works can be uploaded as drafts
 * at any time; submitting one for review needs the current version signed.
 */
import {useCallback, useEffect, useState} from 'react';
import {useLocale, useTranslations} from 'next-intl';
import {BadgeCheck, FileSignature, PenLine} from 'lucide-react';
import {api, errorKey} from '@/lib/api';
import {formatDay} from '../shell/gallery';

export type AgreementDoc = {version: number; title_zh: string; title_en: string; body_zh: string; body_en: string; published_at: number};
type Party = 'individual' | 'organization';
type Signature = {version: number; legal_name: string; party_type: Party; signed_at: number};
type State = {agreement: AgreementDoc; signature: Signature | null; current_version: number; signed_version: number | null; signed_at: number | null; up_to_date: boolean};

/** Agreement text: blocks separated by blank lines; the first line of a block is its heading. */
export function AgreementText({body}: {body: string}) {
  return <div className="agr-text">{body.split(/\n\s*\n/).filter(block => block.trim()).map((block, i) => {
    const [head, ...rest] = block.trim().split('\n');
    return <section key={i}><h3>{head}</h3>{rest.map((line, j) => <p key={j}>{line}</p>)}</section>;
  })}</div>;
}

export function AgreementSheet({doc}: {doc: AgreementDoc}) {
  const t = useTranslations();
  const locale = useLocale();
  return <article className="agr-sheet">
    <header><p className="g-eyebrow">Miowl ArtFrame</p><h2>{locale === 'zh' ? doc.title_zh : doc.title_en}</h2>
      <p className="muted">{t('agrVersion', {version: doc.version, date: formatDay(locale, doc.published_at)})}</p></header>
    <AgreementText body={locale === 'zh' ? doc.body_zh : doc.body_en}/>
  </article>;
}

export function AgreementView({suspended, defaultName, onNotice, onSigned}: {suspended: boolean; defaultName: string; onNotice: (key: string) => void; onSigned: () => Promise<void>}) {
  const t = useTranslations();
  const locale = useLocale();
  const [state, setState] = useState<State | null>(null);
  const [name, setName] = useState(''), [party, setParty] = useState<Party>('individual'), [accept, setAccept] = useState(false);
  const [busy, setBusy] = useState(false), [error, setError] = useState('');
  const load = useCallback(async () => {
    try {const next = await api<State>('/api/artist/agreement'); setState(next); setName(old => old || next.signature?.legal_name || defaultName);
      if (next.signature) setParty(next.signature.party_type);}
    catch (e) {onNotice(errorKey(e));}
  }, [onNotice, defaultName]);
  useEffect(() => {void load();}, [load]);
  if (!state) return <div className="empty"><p>{t('loading')}</p></div>;
  async function sign(event: React.FormEvent) {
    event.preventDefault(); setBusy(true); setError('');
    try {
      setState(await api<State>('/api/artist/agreement/sign', {version: state!.agreement.version, legal_name: name.trim(), party_type: party, accept}));
      setAccept(false); onNotice('agrSigned'); await onSigned();
    } catch (e) {setError(errorKey(e)); if (errorKey(e) === 'agreement_outdated') void load();} finally {setBusy(false);}
  }
  const signed = state.signature;
  return <div className="agr-layout">
    <AgreementSheet doc={state.agreement}/>
    <aside className="agr-side">
      {state.up_to_date && signed ? <div className="agr-card agr-done">
        <span className="mb-seal large"><BadgeCheck size={30} strokeWidth={1.4}/></span>
        <h3>{t('agrSignedTitle')}</h3>
        <p>{t('agrSignedBody', {version: signed.version, date: formatDay(locale, signed.signed_at)})}</p>
        <dl><div><dt>{t('agrSignedAs')}</dt><dd>{signed.legal_name}</dd></div><div><dt>{t('agrPartyLabel')}</dt><dd>{t(`agrParty_${signed.party_type}`)}</dd></div></dl>
        <p className="help-text">{t('agrSignedHint')}</p>
      </div> : <form className="agr-card" onSubmit={sign}>
        <span className="mb-seal large agr-pen">{signed ? <FileSignature size={28} strokeWidth={1.4}/> : <PenLine size={28} strokeWidth={1.4}/>}</span>
        <h3>{t(signed ? 'agrUpdateTitle' : 'agrNeedTitle')}</h3>
        <p>{signed ? t('agrUpdateBody', {signed: signed.version, current: state.current_version}) : t('agrNeedBody')}</p>
        {suspended ? <p className="form-error">{t('agrSuspended')}</p> : <>
          <label className="field-label">{t('agrLegalName')}<input required minLength={2} maxLength={80} value={name} onChange={e => setName(e.target.value)} autoComplete="name"/>
            <span className="help-text">{t('agrLegalNameHint')}</span></label>
          <fieldset className="agr-party"><legend>{t('agrPartyLabel')}</legend>
            {(['individual', 'organization'] as const).map(kind => <label key={kind} className={party === kind ? 'chosen' : ''}>
              <input type="radio" name="party" checked={party === kind} onChange={() => setParty(kind)}/>{t(`agrParty_${kind}`)}</label>)}</fieldset>
          <label className="check-row"><input type="checkbox" checked={accept} onChange={e => setAccept(e.target.checked)}/>{t('agrAccept')}</label>
          {error && <p className="form-error" role="alert">{t(t.has(error) ? error : 'requestError')}</p>}
          <button className="button primary" disabled={busy || !accept || name.trim().length < 2}><PenLine size={16}/>{t(busy ? 'sending' : 'agrSign')}</button>
        </>}
      </form>}
    </aside>
  </div>;
}
