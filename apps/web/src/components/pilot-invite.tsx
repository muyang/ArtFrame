'use client';
/** Accept a one-time pilot invitation: create a household account or sign in with an existing one. */
import {useEffect, useState} from 'react';
import {useLocale, useTranslations} from 'next-intl';
import {UserPlus} from 'lucide-react';
import {api, errorKey} from '@/lib/api';
import {AuthShell} from './auth-gate';

type Preview = {email: string; name: string; city: 'shanghai' | 'hangzhou'; cohort_days: number; has_account: boolean; already_member: boolean};

export default function PilotInvite() {
  const t = useTranslations();
  const locale = useLocale();
  const [token, setToken] = useState('');
  const [preview, setPreview] = useState<Preview | null>(null);
  const [name, setName] = useState(''), [homeName, setHomeName] = useState(''), [password, setPassword] = useState('');
  const [busy, setBusy] = useState(false), [error, setError] = useState('');

  useEffect(() => {
    const value = new URLSearchParams(window.location.search).get('token') || '';
    setToken(value);
    window.history.replaceState({}, '', window.location.pathname);
    if (!value) {setError('invitation_not_found'); return;}
    api<Preview>(`/api/pilot/invites/${encodeURIComponent(value)}`).then(data => {
      setPreview(data);
      setName(data.name || '');
    }).catch(e => setError(errorKey(e)));
  }, []);

  async function accept(event: React.FormEvent) {
    event.preventDefault();
    setBusy(true); setError('');
    try {
      await api(`/api/pilot/invites/${encodeURIComponent(token)}/accept`, {
        name: preview?.has_account ? '' : name.trim(),
        password,
        home_name: preview?.has_account ? '' : homeName.trim(),
        locale,
      });
      window.location.assign(`/${locale}/owner`);
    } catch (e) {setError(errorKey(e)); setBusy(false);}
  }

  const message = (key: string) => t(t.has(key) ? key : 'requestError');
  return <AuthShell title={t('pilotInviteTitle')}>
    {!preview ? <p className={error ? 'form-error' : 'muted'} role={error ? 'alert' : undefined}>{error ? message(error) : t('loading')}</p> : <>
      <p className="muted">{t('pilotInviteBody', {city: t(`pilotCity_${preview.city}`), days: preview.cohort_days})}</p>
      <p className="help-text">{t('pilotInviteNote')}</p>
      {preview.already_member ? <p className="form-error" role="alert">{t('pilot_already_member')}</p> : <form className="auth-form" onSubmit={accept}>
        <p className="muted">{t(preview.has_account ? 'pilotInviteHasAccount' : 'pilotInviteNoAccount')}</p>
        <label className="field-label">{t('authEmail')}<input value={preview.email} readOnly/></label>
        {!preview.has_account && <>
          <label className="field-label">{t('authName')}<input required maxLength={80} value={name} onChange={e => setName(e.target.value)} autoComplete="name" autoFocus/></label>
          <label className="field-label">{t('pilotInviteHomeName')}<input maxLength={80} value={homeName} onChange={e => setHomeName(e.target.value)} placeholder={t('pilotInviteHomePlaceholder')}/></label>
        </>}
        <label className="field-label">{t(preview.has_account ? 'inviteExistingPassword' : 'authPassword')}<input required type="password" minLength={preview.has_account ? 1 : 10} maxLength={200} value={password} onChange={e => setPassword(e.target.value)} autoComplete={preview.has_account ? 'current-password' : 'new-password'}/></label>
        {!preview.has_account && <p className="help-text">{t('authPasswordRule')}</p>}
        {error && <p className="form-error" role="alert">{message(error)}</p>}
        <button className="button primary" disabled={busy}><UserPlus size={17}/>{t(busy ? 'sending' : 'pilotInviteAccept')}</button>
      </form>}
    </>}
  </AuthShell>;
}
