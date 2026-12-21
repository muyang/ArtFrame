'use client';
import {createContext, useCallback, useContext, useEffect, useState} from 'react';
import {useLocale, useTranslations} from 'next-intl';
import {usePathname} from 'next/navigation';
import {ArrowRight, Brush, Frame, GalleryVerticalEnd, LogIn, UserPlus} from 'lucide-react';
import {api, AuthStatus, errorKey, Me, Portal, rememberSignedIn, UNAUTHORIZED_EVENT} from '@/lib/api';
import {PORTAL_SITE, usePortalHref, useSiteHref, useSites} from '@/lib/site';
import {CountryField} from './shell/region';

type Session = {me: Me; status: AuthStatus; reload: () => Promise<void>; signOut: () => Promise<void>};
const SessionContext = createContext<Session | null>(null);

export function useSession(): Session {
  const session = useContext(SessionContext);
  if (!session) throw new Error('useSession outside AuthGate');
  return session;
}

type SiteKind = 'store' | 'console';

/** Shows first-run setup, sign-in or the app. With `portal`, also requires access to that portal: an account without it
 *  (an artist opening My frames, say; both websites share the sign-in) gets the sign-in page for the right account, never a dead end.
 *  `mode` opens the registration form for buyers or artists instead of sign-in. `site` picks which ones are offered:
 *  the buyer website registers buyers, the content console registers artists. */
export default function AuthGate({children, portal, mode, site: siteProp}: {children: React.ReactNode; portal?: Portal; mode?: 'register' | 'artist'; site?: SiteKind}) {
  const t = useTranslations();
  const site: SiteKind | undefined = siteProp ?? (portal ? PORTAL_SITE[portal] : undefined);
  const [status, setStatus] = useState<AuthStatus | null>(null);
  const [me, setMe] = useState<Me | null>(null);
  const [failed, setFailed] = useState(false);
  const reload = useCallback(async () => {
    try {
      const next = await api<AuthStatus>('/api/auth/status');
      // Both before any render: a signed-in status without its account would show the sign-in card for a moment.
      const account = next.authenticated ? await api<Me>('/api/auth/me') : null;
      rememberSignedIn(Boolean(account?.portals.includes('owner')));
      setStatus(next);
      setMe(account);
      setFailed(false);
    } catch {setFailed(true);}
  }, []);
  useEffect(() => {
    void reload();
    const onSignedOut = () => void reload();
    window.addEventListener(UNAUTHORIZED_EVENT, onSignedOut);
    return () => window.removeEventListener(UNAUTHORIZED_EVENT, onSignedOut);
  }, [reload]);
  const signOut = useCallback(async () => {
    try {await api('/api/auth/logout', {});} finally {await reload();}
  }, [reload]);
  if (failed) return <AuthShell site={site}><p className="form-error" role="alert">{t('connectionError')}</p><button className="button" onClick={() => void reload()}>{t('retry')}</button></AuthShell>;
  if (!status) return <GateWait/>;
  const initialMode = portal === 'artist' || mode === 'artist' ? 'artist' : mode === 'register' ? 'setup' : undefined;
  if (!status.authenticated || !me) return <SignIn status={status} onDone={reload} site={site} initialMode={initialMode}/>;
  if (portal && !me.portals.includes(portal)) return <SignIn status={status} onDone={reload} site={site} initialMode={initialMode === 'artist' ? undefined : initialMode}
    current={{me, portal, reload, signOut}}/>;
  return <SessionContext.Provider value={{me, status, reload, signOut}}>{children}</SessionContext.Provider>;
}

/** While the session is checked or a redirect is under way: an empty page (a spinner only if it takes a while),
 *  never a card that looks like another sign-in page. */
export function GateWait() {
  const t = useTranslations();
  return <div className="gate-wait" role="status" aria-live="polite"><span className="gate-spinner"/><span className="sr-only">{t('loading')}</span></div>;
}

/** Card layout for sign-in and account pages. On the content console the brand says so and leads to the console home. */
export function AuthShell({children, title, site}: {children: React.ReactNode; title?: string; site?: SiteKind}) {
  const t = useTranslations();
  const locale = useLocale();
  const sites = useSites();
  const pathname = usePathname() || `/${locale}`;
  const consoleSite = (site ?? (sites.site === 'all' ? 'store' : sites.site)) === 'console';
  const switchTo = (next: string) => pathname.replace(/^\/(zh|en)(?=\/|$)/, `/${next}`);
  return <div className={`auth-page ${consoleSite ? 'auth-console' : ''}`}><div className="auth-card">
    <a className="brand" href={consoleSite ? `/${locale}/console` : `/${locale}`}><GalleryVerticalEnd size={28} strokeWidth={1.6}/><span>Miowl ArtFrame<span className="brand-dot">.</span></span>
      {consoleSite && <span className="console-tag">{t('consoleName')}</span>}</a>
    {title && <h1>{title}</h1>}
    {children}
    <div className="auth-language"><a href={switchTo('zh')} className={locale === 'zh' ? 'chosen' : ''}>中文</a><a href={switchTo('en')} className={locale === 'en' ? 'chosen' : ''}>EN</a></div>
  </div></div>;
}

type Current = {me: Me; portal: Portal; reload: () => Promise<void>; signOut: () => Promise<void>};

/** Who is signed in now, and why that account cannot open this area. */
function CurrentAccount({me, portal}: Current) {
  const t = useTranslations();
  return <div className="auth-current" role="status">
    <span className="auth-avatar" aria-hidden>{(me.user.name || me.user.email).trim().charAt(0).toUpperCase()}</span>
    <div className="auth-current-who"><small>{t('authSignedInAs')}</small><strong>{me.user.name}</strong><span>{me.user.email}</span></div>
    <p>{t(`authSwitchWhy_${portal}`)}</p>
  </div>;
}

/** Below the sign-in form, when another account is signed in: what it can do instead, and signing out. */
function CurrentOptions({me, portal, reload, signOut, status}: Current & {status: AuthStatus}) {
  const t = useTranslations();
  const locale = useLocale();
  const portalHref = usePortalHref();
  const href = useSiteHref();
  const [displayName, setDisplayName] = useState(me.user.name);
  const [busy, setBusy] = useState(false), [error, setError] = useState('');
  async function run(action: () => Promise<unknown>) {
    setBusy(true); setError('');
    try {await action(); await reload();} catch (e) {setError(errorKey(e));} finally {setBusy(false);}
  }
  const message = (key: string) => t(t.has(key) ? key : 'requestError');
  const others = me.portals.filter(p => p !== portal);
  return <div className="auth-other">
    <p className="auth-or"><span>{t('authOrThisAccount', {name: me.user.name})}</span></p>
    {portal === 'owner' && <a className="auth-option" href={href('store', `/${locale}/setup`)}><Frame size={18}/>
      <span><strong>{t('authOptionSetup')}</strong><small>{t('authOptionSetupHint')}</small></span><ArrowRight size={16}/></a>}
    {portal === 'owner' && status.open_signup && <button type="button" className="auth-option" disabled={busy}
      onClick={() => void run(() => api('/api/workspaces', {name: t('authDefaultHome', {name: me.user.name}).slice(0, 80)}))}><UserPlus size={18}/>
      <span><strong>{t('authOptionHome')}</strong><small>{t('authOptionHomeHint')}</small></span><ArrowRight size={16}/></button>}
    {portal === 'artist' && status.features.artist_signup && <form className="auth-form" onSubmit={e => {e.preventDefault(); void run(() => api('/api/artist/profile', {display_name: displayName.trim()}));}}>
      <label className="field-label">{t('artistDisplayName')}<input required maxLength={80} value={displayName} onChange={e => setDisplayName(e.target.value)}/></label>
      <button className="button" disabled={busy}><Brush size={17}/>{t('artistBecome')}</button>
    </form>}
    {others.map(p => <a key={p} className="auth-option" href={portalHref(p)}><span><strong>{t('authOpenPortal', {portal: t(`portal_${p}`)})}</strong></span><ArrowRight size={16}/></a>)}
    {error && <p className="form-error" role="alert">{message(error)}</p>}
    <button type="button" className="text-button" onClick={() => void signOut()}>{t('authSignOut')}</button>
  </div>;
}

type Mode = 'login' | 'setup' | 'artist';

function SignIn({status, onDone, initialMode, site, current}: {status: AuthStatus; onDone: () => Promise<void>; initialMode?: Mode; site?: SiteKind; current?: Current}) {
  const t = useTranslations();
  const locale = useLocale();
  const href = useSiteHref();
  // The buyer website registers buyers (an account with a home for their frames); the console registers artists.
  const buyers = status.open_signup && site !== 'console', artists = status.features.artist_signup && site !== 'store';
  const [mode, setMode] = useState<Mode>(status.needs_setup ? 'setup' : initialMode === 'artist' && artists ? 'artist'
    : initialMode === 'setup' && buyers ? 'setup' : 'login');
  const [email, setEmail] = useState(''), [password, setPassword] = useState(''), [name, setName] = useState('');
  const [workspace, setWorkspace] = useState(''), [token, setToken] = useState(''), [displayName, setDisplayName] = useState('');
  const [busy, setBusy] = useState(false), [error, setError] = useState(''), [country, setCountry] = useState('');
  const setup = mode === 'setup', artist = mode === 'artist', creating = setup || artist;
  async function submit(event: React.FormEvent) {
    event.preventDefault(); setBusy(true); setError('');
    try {
      if (setup) await api('/api/auth/setup', {email, password, name: name.trim(), workspace_name: workspace.trim() || t('authDefaultHome', {name: name.trim()}).slice(0, 80), setup_token: token, country, locale});
      else if (artist) await api('/api/artist/signup', {email, password, name: name.trim(), display_name: (displayName || name).trim(), country, locale});
      else await api('/api/auth/login', {email, password});
      await onDone();
    } catch (e) {setError(errorKey(e));}
    finally {setBusy(false);}
  }
  const switchTo = (next: Mode) => {setMode(next); setError('');};
  // Development only: the seeded test accounts that belong on this website, signed in with one click.
  const tests = (status.test_accounts?.accounts || []).filter(a => site === 'store' ? a.kind === 'member' || a.kind === 'duo' : site === 'console' ? a.kind !== 'member' : true);
  async function quick(address: string) {
    setBusy(true); setError(''); setEmail(address);
    try {await api('/api/auth/login', {email: address, password: status.test_accounts?.password || ''}); await onDone();}
    catch (e) {setError(errorKey(e));} finally {setBusy(false);}
  }
  const message = (key: string) => t(t.has(key) ? key : 'requestError');
  const buyer = site === 'store' && !status.needs_setup;
  const title = status.needs_setup ? 'authSetupTitle' : artist ? 'artistSignupTitle' : setup ? (buyer ? 'authBuyerSignupTitle' : 'authSignupTitle')
    : current ? (current.portal === 'owner' ? 'authSwitchTitle_owner' : 'authSwitchTitle') : site === 'console' ? 'consoleLoginTitle' : 'authLoginTitle';
  const hint = status.needs_setup ? 'authSetupHint' : artist ? 'artistSignupHint' : setup ? (buyer ? 'authBuyerSignupHint' : 'authSignupHint') : site === 'console' ? 'consoleLoginHint' : 'authLoginHint';
  // Buyers may leave the home name empty (a default is used); the installer's first workspace must be named.
  const homeRequired = status.needs_setup || site === 'console';
  return <AuthShell site={site} title={t(title, current ? {portal: t(`portal_${current.portal}`)} : undefined)}>
    {current && mode === 'login' ? <CurrentAccount {...current}/> : <p className="muted">{t(hint)}</p>}
    <form className="auth-form" onSubmit={submit}>
      {creating && <label className="field-label">{t('authName')}<input required maxLength={80} value={name} onChange={e => setName(e.target.value)} autoComplete="name"/></label>}
      {artist && <label className="field-label">{t('artistDisplayName')}<input maxLength={80} value={displayName} onChange={e => setDisplayName(e.target.value)} placeholder={name}/><span className="help-text">{t('artistDisplayNameHint')}</span></label>}
      <label className="field-label">{t('authEmail')}<input required type="email" maxLength={254} value={email} onChange={e => setEmail(e.target.value)} autoComplete="email" autoFocus/></label>
      <label className="field-label">{t('authPassword')}<input required type="password" minLength={creating ? 10 : 1} maxLength={200} value={password} onChange={e => setPassword(e.target.value)} autoComplete={creating ? 'new-password' : 'current-password'}/></label>
      {creating && <p className="help-text">{t('authPasswordRule')}</p>}
      {creating && <CountryField status={status} value={country} onChange={setCountry}/>}
      {creating && <p className="help-text auth-consent">{t.rich('signupConsent', {
        terms: chunks => <a href={href('store', `/${locale}/terms`)} target="_blank" rel="noreferrer">{chunks}</a>,
        privacy: chunks => <a href={href('store', `/${locale}/privacy`)} target="_blank" rel="noreferrer">{chunks}</a>})}</p>}
      {setup && <label className="field-label">{t(buyer ? 'authHomeName' : 'authWorkspaceName')}<input required={homeRequired} maxLength={80} value={workspace} onChange={e => setWorkspace(e.target.value)} placeholder={t(buyer ? 'authHomePlaceholder' : 'authWorkspacePlaceholder')}/>
        {!homeRequired && <span className="help-text">{t('authWorkspaceOptional')}</span>}</label>}
      {setup && status.needs_setup && status.setup_token_required && <label className="field-label">{t('authSetupToken')}<input required value={token} onChange={e => setToken(e.target.value)} autoComplete="off"/><span className="help-text">{t('authSetupTokenHint')}</span></label>}
      {error && <p className="form-error" role="alert">{message(error)}</p>}
      <button className="button primary" disabled={busy}>{artist ? <Brush size={17}/> : setup ? <UserPlus size={17}/> : <LogIn size={17}/>}{t(busy ? 'sending' : creating ? 'authCreate' : 'authSignIn')}</button>
    </form>
    {/* Owners' way in: an account starts with the frame (its code), also when open sign-up is off. */}
    {site === 'store' && !status.needs_setup && !current && mode === 'login' && <a className="auth-setup-link" href={`/${locale}/setup`}><Frame size={17}/>
      <span>{t(buyers ? 'authSetupFrame' : 'authSetupFrameClosed')}</span><ArrowRight size={15}/></a>}
    {!status.needs_setup && <div className="auth-switch">
      {mode !== 'login' && <button className="text-button" onClick={() => switchTo('login')}>{t('authHaveAccount')}</button>}
      {mode !== 'setup' && buyers && <button className="text-button" onClick={() => switchTo('setup')}>{t(site === 'store' ? 'authCreateBuyer' : 'authNewWorkspace')}</button>}
      {mode !== 'artist' && artists && <button className="text-button" onClick={() => switchTo('artist')}>{t('artistJoin')}</button>}
      {site === 'console' && <a className="text-button" href={href('store', `/${locale}`)}>{t('consoleToStore')}</a>}
    </div>}
    {current && mode === 'login' && <CurrentOptions {...current} status={status}/>}
    {mode === 'login' && tests.length > 0 && <div className="auth-tests">
      <strong>{t('testAccountsTitle')}</strong>
      <p>{t('testAccountsHint', {password: status.test_accounts?.password || ''})}</p>
      <div>{tests.map(a => <button type="button" key={a.email} disabled={busy} onClick={() => void quick(a.email)}>
        <span>{t(`testKind_${a.kind}`)}</span><small>{a.name} · {a.email}</small></button>)}</div>
    </div>}
  </AuthShell>;
}
