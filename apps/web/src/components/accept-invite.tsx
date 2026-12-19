'use client';
import {useEffect, useState} from 'react';
import {useLocale, useTranslations} from 'next-intl';
import {UserPlus} from 'lucide-react';
import {api, errorKey} from '@/lib/api';
import {AuthShell} from './auth-gate';

type Preview = {email: string; role: string; workspace_name: string; has_account: boolean};

export default function AcceptInvite() {
  const t = useTranslations();
  const locale = useLocale();
  const [token, setToken] = useState('');
  const [preview, setPreview] = useState<Preview | null>(null);
  const [name, setName] = useState(''), [password, setPassword] = useState('');
  const [busy, setBusy] = useState(false), [error, setError] = useState('');
  useEffect(() => {
    // The token stays in the page only; remove it from the address bar and history.
    const value = new URLSearchParams(window.location.search).get('token') || '';
    setToken(value);
    window.history.replaceState({}, '', window.location.pathname);
    if (!value) {setError('invitation_not_found'); return;}
    api<Preview>(`/api/auth/invitations/${encodeURIComponent(value)}`).then(setPreview).catch(e => setError(errorKey(e)));
  }, []);
  async function accept(event: React.FormEvent) {
    event.preventDefault(); setBusy(true); setError('');
    try {
      await api('/api/auth/accept-invite', {token, name: name.trim(), password});
      window.location.assign(`/${locale}/owner`);
    } catch (e) {setError(errorKey(e)); setBusy(false);}
  }
  const message = (key: string) => t(t.has(key) ? key : 'requestError');
  return <AuthShell title={t('inviteTitle')}>
    {!preview ? <p className={error ? 'form-error' : 'muted'} role={error ? 'alert' : undefined}>{error ? message(error) : t('loading')}</p> : <>
      <p className="muted">{t('inviteBody', {workspace: preview.workspace_name, role: t(`role_${preview.role}`)})}</p>
      <form className="auth-form" onSubmit={accept}>
        <label className="field-label">{t('authEmail')}<input value={preview.email} readOnly/></label>
        {!preview.has_account && <label className="field-label">{t('authName')}<input required maxLength={80} value={name} onChange={e => setName(e.target.value)} autoComplete="name" autoFocus/></label>}
        <label className="field-label">{t(preview.has_account ? 'inviteExistingPassword' : 'authPassword')}<input required type="password" minLength={preview.has_account ? 1 : 10} maxLength={200} value={password} onChange={e => setPassword(e.target.value)} autoComplete={preview.has_account ? 'current-password' : 'new-password'}/></label>
        {!preview.has_account && <p className="help-text">{t('authPasswordRule')}</p>}
        {error && <p className="form-error" role="alert">{message(error)}</p>}
        <button className="button primary" disabled={busy}><UserPlus size={17}/>{t(busy ? 'sending' : 'inviteAccept')}</button>
      </form>
    </>}
  </AuthShell>;
}
