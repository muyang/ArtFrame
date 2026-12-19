'use client';
/**
 * Set up a new frame: the code on its screen and a name, then whose frame it is. Signed in with a home: add it there.
 * Signed in without one (an artist, say): a home for this account. Nobody signed in: create an account or sign in.
 * The code is what makes someone a frame owner, so it opens an account even when open sign-up is off.
 */
import {useCallback, useEffect, useState} from 'react';
import {useLocale, useTranslations} from 'next-intl';
import {ArrowRight, CircleCheck, Frame, LogIn, UserPlus} from 'lucide-react';
import {api, AuthStatus, errorKey, Me, rememberSignedIn} from '@/lib/api';
import {CountryField} from '../shell/region';
import StoreShell from './store-shell';

type Step = 'code' | 'account' | 'done';
type Found = {code: string; model: string; name: string};

export default function SetupPage() {
  const t = useTranslations();
  const locale = useLocale();
  const [status, setStatus] = useState<AuthStatus | null>(null);
  const [country, setCountry] = useState('');
  const [me, setMe] = useState<Me | null>(null);
  const [step, setStep] = useState<Step>('code');
  const [code, setCode] = useState(''), [frameName, setFrameName] = useState('');
  const [found, setFound] = useState<Found | null>(null);
  const [mode, setMode] = useState<'create' | 'login'>('create');
  const [name, setName] = useState(''), [email, setEmail] = useState(''), [password, setPassword] = useState(''), [home, setHome] = useState('');
  const [busy, setBusy] = useState(false), [error, setError] = useState('');

  const load = useCallback(async () => {
    const next = await api<AuthStatus>('/api/auth/status');
    const account = next.authenticated ? await api<Me>('/api/auth/me') : null;
    rememberSignedIn(Boolean(account?.portals.includes('owner')));
    setStatus(next); setMe(account);
  }, []);
  useEffect(() => {
    // A frame may link here with its code (?code=123456).
    const preset = new URLSearchParams(window.location.search).get('code');
    if (preset && /^\d{6}$/.test(preset)) setCode(preset);
    load().catch(() => setError('connectionError'));
  }, [load]);

  const message = (key: string) => t(t.has(key) ? key : 'requestError');
  async function run(action: () => Promise<void>) {
    setBusy(true); setError('');
    try {await action();} catch (e) {setError(errorKey(e));} finally {setBusy(false);}
  }

  const checkCode = (event: React.FormEvent) => {
    event.preventDefault();
    void run(async () => {
      const {model} = await api<{model: string}>('/api/devices/check-code', {pair_code: code});
      setFound({code, model, name: frameName.trim() || model});
      setStep('account');
    });
  };

  const homeName = (person: string) => (home.trim() || t('authDefaultHome', {name: person.trim()})).slice(0, 80);
  // Put the frame in the signed-in account: its current home, or a new one if it has none.
  async function claimFor(account: Me) {
    if (!found) return;
    if (account.portals.includes('owner')) await api('/api/devices/pair', {pair_code: found.code, device_name: found.name});
    else await api('/api/workspaces', {name: homeName(account.user.name), pair_code: found.code, device_name: found.name});
    rememberSignedIn(true);
    setStep('done');
  }
  const useThisAccount = () => {if (me) void run(() => claimFor(me));};
  const otherAccount = () => void run(async () => {await api('/api/auth/logout', {}); await load(); setMode('login');});
  const submitAccount = (event: React.FormEvent) => {
    event.preventDefault();
    if (!found) return;
    void run(async () => {
      if (mode === 'create') {
        await api('/api/auth/setup', {email, password, name: name.trim(), workspace_name: homeName(name), pair_code: found.code, device_name: found.name, country, locale});
        rememberSignedIn(true);
        setStep('done');
        return;
      }
      await api('/api/auth/login', {email, password});
      const account = await api<Me>('/api/auth/me');
      setMe(account);
      await claimFor(account);
    });
  };

  const homeOf = (account: Me) => account.workspaces.find(w => w.id === account.workspace_id)?.name || account.workspaces[0]?.name || '';
  const steps: Step[] = ['code', 'account', 'done'];

  return <StoreShell contained>
    <div className="setup">
      <ol className="setup-steps" aria-label={t('setupProgress')}>
        {steps.map((s, i) => <li key={s} className={s === step ? 'current' : steps.indexOf(step) > i ? 'done' : ''} aria-current={s === step ? 'step' : undefined}>
          <span>{i + 1}</span>{t(`setupStep_${s}`)}</li>)}
      </ol>

      {step === 'code' && <form className="setup-card" onSubmit={checkCode}>
        <Frame size={30} strokeWidth={1.5} className="setup-icon"/>
        <h1>{t('setupTitle')}</h1>
        <p className="muted">{t('setupIntro')}</p>
        <label className="field-label">{t('setupCode')}
          <input className="setup-code" required autoFocus inputMode="numeric" autoComplete="one-time-code" pattern="[0-9]{6}" maxLength={6}
            value={code} onChange={e => setCode(e.target.value.replace(/\D/g, ''))} placeholder="000000" aria-describedby="setup-code-hint"/>
          <span className="help-text" id="setup-code-hint">{t('setupCodeHint')}</span></label>
        <label className="field-label">{t('setupFrameName')}
          <input maxLength={80} value={frameName} onChange={e => setFrameName(e.target.value)} placeholder={t('setupFrameNamePlaceholder')}/></label>
        {error && <p className="form-error" role="alert">{message(error)}</p>}
        <button className="store-button primary wide" disabled={busy || code.length !== 6}>{t(busy ? 'sending' : 'setupContinue')}<ArrowRight size={17}/></button>
        <details className="setup-help"><summary>{t('setupNoCode')}</summary><p>{t('setupNoCodeBody')}</p>
          <a className="store-link" href={`/${locale}/help#setup`}>{t('setupGuide')}<ArrowRight size={15}/></a></details>
      </form>}

      {step === 'account' && found && <div className="setup-card">
        <p className="setup-found"><CircleCheck size={18}/>{t('setupFound', {model: found.model, name: found.name})}</p>
        {!status ? <p className="muted">{t('loading')}</p>
          : me ? <>
            <h1>{t(me.portals.includes('owner') ? 'setupAddTitle' : 'setupHomeTitle')}</h1>
            <p className="muted">{me.portals.includes('owner') ? t('setupAddBody', {home: homeOf(me)}) : t('setupHomeBody', {home: homeName(me.user.name)})}</p>
            <div className="auth-current"><span className="auth-avatar" aria-hidden>{(me.user.name || me.user.email).charAt(0).toUpperCase()}</span>
              <div className="auth-current-who"><small>{t('authSignedInAs')}</small><strong>{me.user.name}</strong><span>{me.user.email}</span></div></div>
            {error && <p className="form-error" role="alert">{message(error)}</p>}
            <button className="store-button primary wide" disabled={busy} onClick={useThisAccount}>{t(busy ? 'sending' : me.portals.includes('owner') ? 'setupAddButton' : 'setupHomeButton')}</button>
            <button type="button" className="text-button" disabled={busy} onClick={otherAccount}>{t('setupOtherAccount')}</button>
          </>
          : <form onSubmit={submitAccount} className="auth-form">
            <h1>{t(mode === 'create' ? 'setupCreateTitle' : 'setupLoginTitle')}</h1>
            <p className="muted">{t(mode === 'create' ? 'setupCreateBody' : 'setupLoginBody')}</p>
            <div className="segmented setup-mode" role="tablist">
              <button type="button" role="tab" aria-selected={mode === 'create'} className={mode === 'create' ? 'selected' : ''} onClick={() => {setMode('create'); setError('');}}><UserPlus size={16}/>{t('setupNewAccount')}</button>
              <button type="button" role="tab" aria-selected={mode === 'login'} className={mode === 'login' ? 'selected' : ''} onClick={() => {setMode('login'); setError('');}}><LogIn size={16}/>{t('setupHaveAccount')}</button>
            </div>
            {mode === 'create' && <label className="field-label">{t('authName')}<input required maxLength={80} value={name} onChange={e => setName(e.target.value)} autoComplete="name"/></label>}
            <label className="field-label">{t('authEmail')}<input required type="email" maxLength={254} value={email} onChange={e => setEmail(e.target.value)} autoComplete="email"/></label>
            <label className="field-label">{t('authPassword')}<input required type="password" minLength={mode === 'create' ? 10 : 1} maxLength={200} value={password}
              onChange={e => setPassword(e.target.value)} autoComplete={mode === 'create' ? 'new-password' : 'current-password'}/></label>
            {mode === 'create' && <>
              <p className="help-text">{t('authPasswordRule')}</p>
              <CountryField status={status} value={country} onChange={setCountry}/>
              <label className="field-label">{t('authHomeName')}<input maxLength={80} value={home} onChange={e => setHome(e.target.value)} placeholder={t('authHomePlaceholder')}/>
                <span className="help-text">{t('authWorkspaceOptional')}</span></label>
            </>}
            {error && <p className="form-error" role="alert">{message(error)}</p>}
            <button className="store-button primary wide" disabled={busy}>{t(busy ? 'sending' : mode === 'create' ? 'setupCreateButton' : 'setupLoginButton')}</button>
          </form>}
        <button type="button" className="text-button" disabled={busy} onClick={() => {setStep('code'); setError('');}}>{t('setupChangeCode')}</button>
      </div>}

      {step === 'done' && found && <div className="setup-card setup-done">
        <CircleCheck size={40} strokeWidth={1.5} className="setup-icon"/>
        <h1>{t('setupDoneTitle')}</h1>
        <p className="muted">{t('setupDoneBody', {name: found.name})}</p>
        <div className="store-actions-row">
          <a className="store-button primary" href={`/${locale}/owner?view=library`}>{t('setupOpenFrames')}<ArrowRight size={17}/></a>
          <a className="store-button" href={`/${locale}/owner`}>{t('setupToFrames')}</a>
        </div>
      </div>}
    </div>
  </StoreShell>;
}
