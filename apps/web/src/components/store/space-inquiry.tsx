'use client';
/** The public B2B space page: offer, pricing, process and an inquiry form. No order or payment is created here. */
import {useState} from 'react';
import {useLocale, useTranslations} from 'next-intl';
import {ArrowRight, Building2, Check, Monitor, Send, ShieldCheck} from 'lucide-react';
import {api, errorKey, formatCurrency} from '@/lib/api';
import {useLink} from './site-context';
import {useAuthStatus} from './store-data';

export default function SpaceInquiry() {
  const t = useTranslations();
  const locale = useLocale();
  const link = useLink();
  const status = useAuthStatus();
  const pricing = status?.pricing?.space ?? {
    cn: {currency: 'CNY', setup_fee_cents: 169900, monthly_fee_cents: 69900},
    na: {currency: 'USD', setup_fee_cents: 24900, monthly_fee_cents: 9900},
  };
  const [company, setCompany] = useState('');
  const [contact, setContact] = useState('');
  const [email, setEmail] = useState('');
  const [phone, setPhone] = useState('');
  const [city, setCity] = useState('');
  const [market, setMarket] = useState<'cn' | 'na'>(locale === 'zh' ? 'cn' : 'na');
  const [venue, setVenue] = useState('');
  const [screens, setScreens] = useState(1);
  const [message, setMessage] = useState('');
  const [consent, setConsent] = useState(false);
  const [busy, setBusy] = useState(false);
  const [sent, setSent] = useState(false);
  const [error, setError] = useState('');
  const messageOf = (key: string) => t(t.has(key) ? key : 'requestError');
  async function submit(event: React.FormEvent) {
    event.preventDefault(); setBusy(true); setError('');
    try {
      await api('/api/space-inquiries', {company: company.trim(), contact_name: contact.trim(), email: email.trim(),
        phone: phone.trim(), city: city.trim(), market, venue_type: venue.trim(), screens, message: message.trim(), consent});
      setSent(true);
    } catch (e) {setError(errorKey(e));} finally {setBusy(false);}
  }
  return <div className="spaces-page">
    <section className="spaces-hero">
      <div className="spaces-section">
        <p className="spaces-eyebrow">{t('spacesEyebrow')}</p>
        <h1>{t('spacesTitle')}</h1>
        <p className="spaces-lede">{t('spacesBody')}</p>
        <div className="spaces-actions">
          <a className="store-button primary" href="#spaces-inquiry">{t('spacesFormTitle')}<ArrowRight size={16}/></a>
          <a className="store-button" href="#spaces-pricing">{t('spacesPilotTitle')}</a>
        </div>
      </div>
    </section>

    <section className="spaces-section">
      <div className="spaces-features">
        {([['Monitor', 'spacesFeature1Title', 'spacesFeature1Body'], ['Building2', 'spacesFeature2Title', 'spacesFeature2Body'],
          ['ShieldCheck', 'spacesFeature3Title', 'spacesFeature3Body']] as const).map(([icon, title, body]) => {
          const Icon = icon === 'Monitor' ? Monitor : icon === 'Building2' ? Building2 : ShieldCheck;
          return <article key={title} className="spaces-feature"><Icon size={24}/><h2>{t(title)}</h2><p>{t(body)}</p></article>;
        })}
      </div>
    </section>

    <section className="spaces-section spaces-pricing" id="spaces-pricing">
      <h2>{t('spacesPilotTitle')}</h2>
      <p className="spaces-lede">{t('spacesPilotBody')}</p>
      <div className="spaces-price-grid">
        <article className="spaces-price-card">
          <p className="spaces-card-label">{t('spacesCnLabel')}</p>
          <p className="spaces-price">{t('spacesCnSetup', {price: formatCurrency(locale, pricing.cn.setup_fee_cents, pricing.cn.currency)})}</p>
          <p className="spaces-monthly">{t('spacesCnMonthly', {price: formatCurrency(locale, pricing.cn.monthly_fee_cents, pricing.cn.currency)})}</p>
          <p className="spaces-note">{t('spacesCnNote')}</p>
        </article>
        <article className="spaces-price-card waitlist">
          <p className="spaces-card-label">{t('spacesNaLabel')}</p>
          <p className="spaces-price">{t('spacesNaSetup', {price: formatCurrency(locale, pricing.na.setup_fee_cents, pricing.na.currency)})}</p>
          <p className="spaces-monthly">{t('spacesNaMonthly', {price: formatCurrency(locale, pricing.na.monthly_fee_cents, pricing.na.currency)})}</p>
          <p className="spaces-note">{t('spacesNaNote')}</p>
        </article>
      </div>
      <p className="spaces-small">{t('spacesPriceNote')}</p>
    </section>

    <section className="spaces-section spaces-process">
      <h2>{t('spacesProcessTitle')}</h2>
      <ol>{[1, 2, 3].map(n => <li key={n}><span>{n}</span><p>{t(`spacesProcess${n}`)}</p></li>)}</ol>
      <p className="spaces-small">{t('spacesInquiryNote')}</p>
    </section>

    <section className="spaces-section spaces-inquiry" id="spaces-inquiry">
      <div className="spaces-inquiry-intro">
        <p className="spaces-eyebrow">{t('spacesFormEyebrow')}</p>
        <h2>{t('spacesFormTitle')}</h2>
        <p className="spaces-lede">{t('spacesFormBody')}</p>
      </div>
      {sent ? <div className="spaces-success" role="status">
        <Check size={22}/><div><strong>{t('spacesSentTitle')}</strong><p>{t('spacesSentBody')}</p></div>
      </div> : <form className="spaces-form" onSubmit={submit}>
        <label className="field-label">{t('spacesCompany')}<input required maxLength={120} value={company} onChange={e => setCompany(e.target.value)} autoComplete="organization"/></label>
        <label className="field-label">{t('spacesContact')}<input required maxLength={80} value={contact} onChange={e => setContact(e.target.value)} autoComplete="name"/></label>
        <label className="field-label">{t('spacesEmail')}<input required type="email" maxLength={160} value={email} onChange={e => setEmail(e.target.value)} autoComplete="email"/></label>
        <label className="field-label">{t('spacesPhone')}<input maxLength={50} value={phone} onChange={e => setPhone(e.target.value)} autoComplete="tel"/></label>
        <label className="field-label">{t('spacesMarket')}<select value={market} onChange={e => setMarket(e.target.value as 'cn' | 'na')}><option value="cn">{t('spacesMarket_cn')}</option><option value="na">{t('spacesMarket_na')}</option></select></label>
        <label className="field-label">{t('spacesCity')}<input required={market === 'cn'} maxLength={80} value={city} onChange={e => setCity(e.target.value)} autoComplete="address-level2"/></label>
        <label className="field-label">{t('spacesVenue')}<input maxLength={80} value={venue} onChange={e => setVenue(e.target.value)} placeholder={t('spacesVenuePlaceholder')}/></label>
        <label className="field-label">{t('spacesScreens')}<select value={screens} onChange={e => setScreens(Number(e.target.value))}>{[1, 2, 3].map(n => <option key={n} value={n}>{n}</option>)}</select></label>
        <label className="field-label spaces-wide">{t('spacesMessage')}<textarea rows={4} maxLength={1000} value={message} onChange={e => setMessage(e.target.value)} placeholder={t('spacesMessagePlaceholder')}/></label>
        <label className="check-row spaces-wide"><input type="checkbox" required checked={consent} onChange={e => setConsent(e.target.checked)}/><span>{t('spacesConsent')} <a href={link('/privacy')}>{t('storePrivacy')}</a></span></label>
        {error && <p className="form-error spaces-wide" role="alert">{messageOf(error)}</p>}
        <div className="spaces-wide spaces-form-actions"><button className="store-button primary" disabled={busy}><Send size={16}/>{t(busy ? 'sending' : 'spacesSubmit')}</button></div>
      </form>}
    </section>
  </div>;
}
