'use client';
/**
 * Where a person is. Chosen when the account is created (a first guess comes from the browser) and changed under the
 * account menu. It decides the currency amounts are shown in: the platform keeps its books in CNY, and someone
 * elsewhere reads prices and earnings in their own currency, converted at the platform's reference rate.
 */
import {useEffect, useState} from 'react';
import {useLocale, useTranslations} from 'next-intl';
import {Check} from 'lucide-react';
import {api, AuthStatus, countryName, errorKey, guessCountry} from '@/lib/api';
import Modal from '../modal';

/** The country select of a sign-up form; `value` '' until the first guess is made. */
export function CountryField({status, value, onChange}: {status: AuthStatus; value: string; onChange: (code: string) => void}) {
  const t = useTranslations();
  const locale = useLocale();
  const countries = status.countries || [];
  useEffect(() => {if (!value && countries.length) onChange(guessCountry(countries) || (locale === 'zh' ? 'CN' : 'US'));}, [value, countries, locale, onChange]);
  if (!countries.length) return null;
  const sorted = [...countries].sort((a, b) => countryName(locale, a).localeCompare(countryName(locale, b), locale === 'zh' ? 'zh-CN' : 'en'));
  const currency = status.currencies?.[value];
  const shown = currency && currency !== 'CNY' && !status.fx_rates?.[currency] ? 'CNY' : currency;
  return <label className="field-label">{t('authCountry')}
    <select required value={value} onChange={e => onChange(e.target.value)} autoComplete="country">
      {sorted.map(code => <option key={code} value={code}>{countryName(locale, code)}</option>)}</select>
    {shown && <span className="help-text">{t(shown === 'CNY' && currency !== 'CNY' ? 'authCountryHintCny' : 'authCountryHint', {currency: shown})}</span>}
  </label>;
}

export function RegionDialog({status, country, onClose, onSaved}: {status: AuthStatus; country: string; onClose: () => void; onSaved: () => Promise<void>}) {
  const t = useTranslations();
  const locale = useLocale();
  const [value, setValue] = useState(country), [busy, setBusy] = useState(false), [error, setError] = useState('');
  async function submit(event: React.FormEvent) {
    event.preventDefault(); setBusy(true); setError('');
    try {await api('/api/auth/region', {country: value, locale}, 'PUT'); await onSaved(); onClose();}
    catch (e) {setError(errorKey(e));} finally {setBusy(false);}
  }
  return <Modal title={t('regionTitle')} onClose={onClose}>
    <form className="auth-form" onSubmit={submit}>
      <p className="muted">{t('regionBody')}</p>
      <CountryField status={status} value={value} onChange={setValue}/>
      {error && <p className="form-error" role="alert">{t(t.has(error) ? error : 'requestError')}</p>}
      <div className="modal-actions"><button type="button" className="button" onClick={onClose}>{t('cancel')}</button>
        <button className="button primary" disabled={busy || !value}><Check size={16}/>{t(busy ? 'sending' : 'save')}</button></div>
    </form>
  </Modal>;
}
