'use client';
/** One-time link from a website administrator: set the first password (new account) or a new one (reset). */
import {useEffect, useState} from 'react';
import {useLocale, useTranslations} from 'next-intl';
import {KeyRound} from 'lucide-react';
import {api, errorKey} from '@/lib/api';
import {AuthShell} from './auth-gate';

type Preview = {email: string; name: string; purpose: 'reset' | 'setup'};

export default function ResetPassword() {
  const t = useTranslations();
  const locale = useLocale();
  const [token, setToken] = useState('');
  const [preview, setPreview] = useState<Preview | null>(null);
  const [password, setPassword] = useState(''), [confirm, setConfirm] = useState('');
  const [busy, setBusy] = useState(false), [error, setError] = useState('');
  useEffect(() => {
    // The token travels in the #fragment (never sent to a server); drop it from the address bar and history.
    const value = new URLSearchParams(window.location.hash.slice(1)).get('token') || '';
    setToken(value);
    window.history.replaceState({}, '', window.location.pathname);
    if (!value) {setError('reset_link_invalid'); return;}
    api<Preview>(`/api/auth/password-reset/${encodeURIComponent(value)}`).then(setPreview).catch(e => setError(errorKey(e)));
  }, []);
  async function submit(event: React.FormEvent) {
    event.preventDefault();
    if (password !== confirm) {setError('passwordMismatch'); return;}
    setBusy(true); setError('');
    try {
      await api('/api/auth/password-reset', {token, password});
      window.location.assign(`/${locale}/signin`);
    } catch (e) {setError(errorKey(e)); setBusy(false);}
  }
  const message = (key: string) => t(t.has(key) ? key : 'requestError');
  return <AuthShell title={t(preview?.purpose === 'setup' ? 'resetSetupTitle' : 'resetTitle')}>
    {!preview ? <p className={error ? 'form-error' : 'muted'} role={error ? 'alert' : undefined}>{error ? message(error) : t('loading')}</p> : <>
      <p className="muted">{t(preview.purpose === 'setup' ? 'resetSetupBody' : 'resetBody', {name: preview.name})}</p>
      <form className="auth-form" onSubmit={submit}>
        <label className="field-label">{t('authEmail')}<input value={preview.email} readOnly autoComplete="username"/></label>
        <label className="field-label">{t('resetNewPassword')}<input required type="password" minLength={10} maxLength={200} value={password} onChange={e => setPassword(e.target.value)} autoComplete="new-password" autoFocus/></label>
        <label className="field-label">{t('resetConfirmPassword')}<input required type="password" minLength={10} maxLength={200} value={confirm} onChange={e => setConfirm(e.target.value)} autoComplete="new-password"/></label>
        <p className="help-text">{t('authPasswordRule')}</p>
        {error && <p className="form-error" role="alert">{message(error)}</p>}
        <button className="button primary" disabled={busy}><KeyRound size={17}/>{t(busy ? 'sending' : 'resetSave')}</button>
      </form>
    </>}
  </AuthShell>;
}
