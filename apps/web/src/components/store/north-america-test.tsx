'use client';
/** North America membership price test: a waitlist, never a checkout. */
import {useState} from 'react';
import {useLocale, useTranslations} from 'next-intl';
import {ArrowRight, Check, Globe2} from 'lucide-react';
import {api, errorKey, formatCurrency} from '@/lib/api';
import {useLink} from './site-context';
import {useAuthStatus} from './store-data';

export default function NorthAmericaPriceTest() {
  const t = useTranslations();
  const locale = useLocale();
  const link = useLink();
  const status = useAuthStatus();
  const pricing = status?.pricing?.north_america ?? {currency: 'USD', monthly_cents: 699, annual_cents: 6900, price_version: 'na-2026-12'};
  const monthly = formatCurrency(locale, pricing.monthly_cents, pricing.currency);
  const annual = formatCurrency(locale, pricing.annual_cents, pricing.currency);
  const [name, setName] = useState('');
  const [email, setEmail] = useState('');
  const [city, setCity] = useState('');
  const [country, setCountry] = useState<'US' | 'CA' | 'MX' | 'other'>('US');
  const [plan, setPlan] = useState<'month' | 'year'>('month');
  const [note, setNote] = useState('');
  const [consent, setConsent] = useState(false);
  const [busy, setBusy] = useState(false);
  const [sent, setSent] = useState<{name: string; email: string} | null>(null);
  const [error, setError] = useState('');
  const message = (key: string) => t(t.has(key) ? key : 'requestError');
  function choose(next: 'month' | 'year') {
    setPlan(next);
    document.getElementById('north-america-form')?.scrollIntoView({behavior: 'smooth'});
  }
  async function submit(event: React.FormEvent) {
    event.preventDefault(); setBusy(true); setError('');
    try {
      await api('/api/north-america/interest', {name: name.trim(), email: email.trim(), city: city.trim(), country, plan,
        note: note.trim(), consent});
      setSent({name: name.trim(), email: email.trim()});
    } catch (e) {setError(errorKey(e));} finally {setBusy(false);}
  }
  return <div className="na-page">
    <section className="na-hero">
      <div className="na-section">
        <p className="na-eyebrow">{t('naEyebrow')}</p>
        <h1>{t('naTitle')}</h1>
        <p className="na-lede">{t('naBody')}</p>
        <p className="na-note">{t('naPlanNote')}</p>
      </div>
    </section>
    <section className="na-section">
      <h2>{t('naPlansTitle')}</h2>
      <div className="na-price-grid">
        <article className="na-price-card">
          <p className="na-card-label">{t('naMonthly')}</p>
          <p className="na-price">{t('naMonthlyPrice', {price: monthly})}<small>{t('naMonthlySuffix')}</small></p>
          <button type="button" className="store-button primary" onClick={() => choose('month')}>{t('naChooseMonthly')}<ArrowRight size={16}/></button>
        </article>
        <article className="na-price-card">
          <p className="na-card-label">{t('naAnnual')}</p>
          <p className="na-price">{t('naAnnualPrice', {price: annual})}<small>{t('naAnnualSuffix')}</small></p>
          <button type="button" className="store-button primary" onClick={() => choose('year')}>{t('naChooseAnnual')}<ArrowRight size={16}/></button>
        </article>
      </div>
      <p className="na-note">{t('naNoPayment')} {t('naTrialNote')}</p>
      <p className="na-note"><a href={link('/membership')}>{t('naMembershipLink')}</a></p>
    </section>
    <section className="na-section na-form-section" id="north-america-form">
      <div className="na-form-intro">
        <Globe2 size={26}/>
        <h2>{t('naFormTitle')}</h2>
        <p className="na-lede">{t('naFormBody')}</p>
      </div>
      {sent ? <div className="na-success" role="status"><Check size={22}/><div><strong>{t('naSuccessTitle')}</strong><p>{t('naSuccessBody', sent)}</p></div></div>
        : <form className="na-form" onSubmit={submit}>
          <label className="field-label">{t('naName')}<input required maxLength={80} value={name} onChange={e => setName(e.target.value)} autoComplete="name"/></label>
          <label className="field-label">{t('naEmail')}<input required type="email" maxLength={254} value={email} onChange={e => setEmail(e.target.value)} autoComplete="email"/></label>
          <label className="field-label">{t('naCity')}<input required maxLength={80} value={city} onChange={e => setCity(e.target.value)} autoComplete="address-level2"/></label>
          <label className="field-label">{t('naCountry')}<select value={country} onChange={e => setCountry(e.target.value as typeof country)}>
            <option value="US">{t('naCountry_US')}</option><option value="CA">{t('naCountry_CA')}</option><option value="MX">{t('naCountry_MX')}</option><option value="other">{t('naCountry_other')}</option></select></label>
          <label className="field-label na-wide">{t('naPlan')}<select value={plan} onChange={e => setPlan(e.target.value as 'month' | 'year')}><option value="month">{t('naPlanMonth', {price: monthly})}</option><option value="year">{t('naPlanYear', {price: annual})}</option></select></label>
          <label className="field-label na-wide">{t('naNote')}<textarea rows={3} maxLength={500} value={note} onChange={e => setNote(e.target.value)} placeholder={t('naNotePlaceholder')}/></label>
          <label className="check-row na-wide"><input type="checkbox" required checked={consent} onChange={e => setConsent(e.target.checked)}/><span>{t('naConsent')} <a href={link('/privacy')}>{t('naPrivacy')}</a></span></label>
          {error && <p className="form-error na-wide" role="alert">{message(error)}</p>}
          <div className="na-wide na-form-actions"><button className="store-button primary" disabled={busy}>{t(busy ? 'naSending' : 'naSubmit')}</button></div>
        </form>}
    </section>
  </div>;
}
