'use client';
/** Accounts: search and filter, create accounts with a setup link, and a detail panel with reset links, sign-out, staff roles and disable. */
import {useCallback, useEffect, useState} from 'react';
import {useLocale, useTranslations} from 'next-intl';
import {ChevronRight, KeyRound, LogOut, Search, UserCheck, UserPlus, UserX} from 'lucide-react';
import {api, errorKey, formatTime} from '@/lib/api';
import {useSession} from '../auth-gate';
import Modal from '../modal';
import {CopyField, Drawer, Pager, StatusBadge, useDebounced} from '../shell/ui';

const KINDS = ['all', 'owners', 'artists', 'staff', 'disabled'] as const;
const PAGE = 50;
type AdminUser = {id: string; email: string; name: string; created_at: number; disabled: boolean; workspaces: number; last_active_at: number | null;
  artist_name: string | null; artist_status: string | null; staff_roles: string[]};
type UserDetail = {id: string; email: string; name: string; created_at: number; password_changed_at: number | null; disabled: boolean; staff_roles: string[];
  memberships: {id: string; name: string; role: string; joined_at: number}[];
  artist: {display_name: string; website: string; status: string; status_note: string; works: Record<string, number>} | null;
  sessions: {active: number; last_seen_at: number | null; last_ip: string; last_user_agent: string};
  pending_link: {purpose: string; expires_at: number} | null;
  activity: {id: string; action: string; target: string; ip: string; created_at: number; workspace_name: string | null}[]};
type Link = {token: string; purpose: 'reset' | 'setup'; expires_at: number};

export const accountLink = (locale: string, token: string) => `${window.location.origin}/${locale}/reset#token=${encodeURIComponent(token)}`;

export function UsersPanel({onNotice, createOpen, onCreateOpen}: {onNotice: (k: string) => void; createOpen: boolean; onCreateOpen: (open: boolean) => void}) {
  const t = useTranslations();
  const locale = useLocale();
  const [query, setQuery] = useState(''), [kind, setKind] = useState<typeof KINDS[number]>('all'), [offset, setOffset] = useState(0);
  const [data, setData] = useState<{total: number; items: AdminUser[]} | null>(null);
  const [openId, setOpenId] = useState<string | null>(null);
  const q = useDebounced(query);
  const load = useCallback(async () => {
    const params = new URLSearchParams({q, kind, limit: String(PAGE), offset: String(offset)});
    try {setData(await api(`/api/admin/users?${params}`));} catch (e) {onNotice(errorKey(e));}
  }, [q, kind, offset, onNotice]);
  useEffect(() => {void load();}, [load]);
  useEffect(() => {setOffset(0);}, [q]);
  return <section>
    <div className="toolbar">
      <label className="search-field"><Search size={17}/><input value={query} onChange={e => setQuery(e.target.value)} placeholder={t('adminSearchUsers')} aria-label={t('adminSearchUsers')}/></label>
      <div className="segmented">{KINDS.map(k => <button key={k} className={kind === k ? 'selected' : ''} onClick={() => {setKind(k); setOffset(0);}}>{t(`adminUserKind_${k}`)}</button>)}</div>
      <button className="button primary toolbar-end" onClick={() => onCreateOpen(true)}><UserPlus size={16}/>{t('adminCreateUser')}</button>
    </div>
    <div className="list-table" role="table" style={{'--cols': 'minmax(0,2fr) minmax(0,1.6fr) minmax(0,1fr) minmax(0,.8fr) 28px'} as React.CSSProperties}>
      <div className="list-row head" role="row"><span>{t('adminUser')}</span><span>{t('adminRoles')}</span><span>{t('adminLastActive')}</span><span>{t('adminStatus')}</span><span/></div>
      {data?.items.map(user => <button className={`list-row ${user.disabled ? 'muted-row' : ''}`} role="row" key={user.id} onClick={() => setOpenId(user.id)}>
        <span><strong>{user.name}</strong><small>{user.email}</small></span>
        <span className="chip-row">
          {user.workspaces > 0 && <span className="tag">{t('adminTagOwner', {count: user.workspaces})}</span>}
          {user.artist_name && <span className={`tag ${user.artist_status === 'suspended' ? 'tag-bad' : ''}`}>{t('portal_artist')}</span>}
          {user.staff_roles.map(r => <span key={r} className="tag tag-staff">{t(`portal_${r}`)}</span>)}
        </span>
        <span>{formatTime(locale, user.last_active_at)}</span>
        <span>{user.disabled ? <StatusBadge status="disabled" prefix="adminAccount_"/> : <StatusBadge status="active" prefix="adminAccount_"/>}</span>
        <ChevronRight size={16}/>
      </button>)}
      {data && !data.items.length && <div className="list-empty">{t('adminNoMatches')}</div>}
    </div>
    {data && <Pager total={data.total} offset={offset} size={PAGE} onOffset={setOffset}/>}
    {openId && <UserDrawer id={openId} onClose={() => setOpenId(null)} onChanged={load} onNotice={onNotice}/>}
    {createOpen && <CreateUser onClose={() => onCreateOpen(false)} onCreated={load} onNotice={onNotice}/>}
  </section>;
}

function UserDrawer({id, onClose, onChanged, onNotice}: {id: string; onClose: () => void; onChanged: () => Promise<void>; onNotice: (k: string) => void}) {
  const t = useTranslations();
  const locale = useLocale();
  const {me} = useSession();
  const [user, setUser] = useState<UserDetail | null>(null);
  const [link, setLink] = useState<Link | null>(null);
  const [busy, setBusy] = useState(false);
  const load = useCallback(async () => {try {setUser(await api<UserDetail>(`/api/admin/users/${id}`));} catch (e) {onNotice(errorKey(e));}}, [id, onNotice]);
  useEffect(() => {void load();}, [load]);
  async function act(action: () => Promise<unknown>, done = 'saveSuccess') {
    setBusy(true);
    try {await action(); onNotice(done); await load(); await onChanged();} catch (e) {onNotice(errorKey(e));} finally {setBusy(false);}
  }
  if (!user) return <Drawer title={t('loading')} onClose={onClose}><p className="muted">{t('loading')}</p></Drawer>;
  const self = user.id === me.user.id;
  const toggleRole = (role: string) => {
    const roles = user.staff_roles.includes(role) ? user.staff_roles.filter(r => r !== role) : [...user.staff_roles, role];
    void act(() => api(`/api/admin/users/${user.id}/staff-roles`, {roles}, 'PUT'));
  };
  const footer = <>
    <button className="button" disabled={busy || user.disabled} onClick={() => void act(async () => setLink(await api<Link>(`/api/admin/users/${user.id}/reset-link`, {})), 'adminLinkCreated')}>
      <KeyRound size={16}/>{t('adminResetLink')}</button>
    {!self && <button className="button" disabled={busy || !user.sessions.active} onClick={() => {if (window.confirm(t('adminSignOutConfirm', {email: user.email}))) void act(() => api(`/api/admin/users/${user.id}/sign-out`, {}), 'adminSignedOut');}}>
      <LogOut size={16}/>{t('adminSignOutAll')}</button>}
    {!self && (user.disabled
      ? <button className="button" disabled={busy} onClick={() => void act(() => api(`/api/admin/users/${user.id}/enable`, {}))}><UserCheck size={16}/>{t('adminEnable')}</button>
      : <button className="button danger" disabled={busy} onClick={() => {if (window.confirm(t('adminDisableConfirm', {email: user.email}))) void act(() => api(`/api/admin/users/${user.id}/disable`, {}));}}><UserX size={16}/>{t('adminDisable')}</button>)}
  </>;
  return <Drawer title={user.name} subtitle={user.email} onClose={onClose} footer={footer}>
    {link && <div className="callout callout-info"><div><strong>{t(link.purpose === 'setup' ? 'adminSetupLinkTitle' : 'adminResetLinkTitle')}</strong>
      <p>{t('adminLinkHint', {time: formatTime(locale, link.expires_at)})}</p><CopyField value={accountLink(locale, link.token)} label={t('adminResetLink')}/></div></div>}
    <dl className="meta-list">
      <dt>{t('adminStatus')}</dt><dd><StatusBadge status={user.disabled ? 'disabled' : 'active'} prefix="adminAccount_"/></dd>
      <dt>{t('adminCreated')}</dt><dd>{formatTime(locale, user.created_at)}</dd>
      <dt>{t('adminPasswordChanged')}</dt><dd>{formatTime(locale, user.password_changed_at)}</dd>
      <dt>{t('adminSessions')}</dt><dd>{t('adminSessionsActive', {count: user.sessions.active})}{user.sessions.last_seen_at ? ` · ${formatTime(locale, user.sessions.last_seen_at)}` : ''}
        {user.sessions.last_ip && <small>{user.sessions.last_ip} · {user.sessions.last_user_agent.slice(0, 80)}</small>}</dd>
      {user.pending_link && <><dt>{t('adminPendingLink')}</dt><dd>{t(user.pending_link.purpose === 'setup' ? 'adminSetupLinkTitle' : 'adminResetLinkTitle')} · {formatTime(locale, user.pending_link.expires_at)}</dd></>}
    </dl>
    <h3 className="drawer-section">{t('adminWorkspaces')}</h3>
    {user.memberships.length ? <ul className="plain-list">{user.memberships.map(m => <li key={m.id}><strong>{m.name}</strong><span>{t(`role_${m.role}`)} · {formatTime(locale, m.joined_at)}</span></li>)}</ul>
      : <p className="muted">{t('adminNoWorkspaces')}</p>}
    {user.artist && <>
      <h3 className="drawer-section">{t('portal_artist')}</h3>
      <dl className="meta-list">
        <dt>{t('artistDisplayName')}</dt><dd>{user.artist.display_name}</dd>
        <dt>{t('adminStatus')}</dt><dd><StatusBadge status={user.artist.status} prefix="adminArtistStatus_"/>{user.artist.status_note && <small>{user.artist.status_note}</small>}</dd>
        <dt>{t('adminWorks')}</dt><dd>{Object.entries(user.artist.works).map(([s, n]) => `${t(`catalogStatus_${s}`)} ${n}`).join(' · ') || '—'}</dd>
      </dl>
    </>}
    <h3 className="drawer-section">{t('adminStaffRoles')}</h3>
    <div className="chip-row">{(['admin', 'ops'] as const).map(role => <label key={role} className="check-chip">
      <input type="checkbox" disabled={busy} checked={user.staff_roles.includes(role)} onChange={() => toggleRole(role)}/>{t(`portal_${role}`)}</label>)}</div>
    <p className="help-text">{t('adminStaffRolesHint')}</p>
    <h3 className="drawer-section">{t('adminRecentActivity')}</h3>
    {user.activity.length ? <ul className="activity-list">{user.activity.map(a => <li key={a.id}><code>{a.action}</code><span>{a.workspace_name || a.target || ''}</span><time>{formatTime(locale, a.created_at)}</time></li>)}</ul>
      : <p className="muted">{t('adminNoActivity')}</p>}
  </Drawer>;
}

function CreateUser({onClose, onCreated, onNotice}: {onClose: () => void; onCreated: () => Promise<void>; onNotice: (k: string) => void}) {
  const t = useTranslations();
  const locale = useLocale();
  const [kind, setKind] = useState<'owner' | 'artist' | 'staff'>('owner');
  const [form, setForm] = useState({email: '', name: '', workspace_name: '', display_name: ''});
  const [roles, setRoles] = useState<string[]>(['admin']);
  const [link, setLink] = useState<Link | null>(null), [busy, setBusy] = useState(false), [error, setError] = useState('');
  const update = (patch: Partial<typeof form>) => setForm(old => ({...old, ...patch}));
  async function submit(event: React.FormEvent) {
    event.preventDefault(); setBusy(true); setError('');
    try {
      const created = await api<Link>('/api/admin/users', {...form, kind, staff_roles: kind === 'staff' ? roles : []});
      setLink(created); onNotice('adminUserCreated'); await onCreated();
    } catch (e) {setError(errorKey(e));} finally {setBusy(false);}
  }
  return <Modal title={t('adminCreateUser')} onClose={onClose}>
    {link ? <div className="form-stack">
      <p>{t('adminCreatedBody', {email: form.email.trim().toLowerCase()})}</p>
      <CopyField value={accountLink(locale, link.token)} label={t('adminSetupLinkTitle')}/>
      <p className="help-text">{t('adminLinkHint', {time: formatTime(locale, link.expires_at)})}</p>
      <div className="modal-actions"><button className="button" onClick={() => {setLink(null); setForm({email: '', name: '', workspace_name: '', display_name: ''});}}>{t('adminCreateAnother')}</button>
        <button className="button primary" onClick={onClose}>{t('done')}</button></div>
    </div> : <form className="form-stack" onSubmit={submit}>
      <div className="segmented" role="group" aria-label={t('adminAccountType')}>{(['owner', 'artist', 'staff'] as const).map(k =>
        <button type="button" key={k} className={kind === k ? 'selected' : ''} onClick={() => setKind(k)}>{t(`adminAccountType_${k}`)}</button>)}</div>
      <p className="help-text">{t(`adminAccountTypeHint_${kind}`)}</p>
      <label className="field-label">{t('authEmail')}<input required type="email" maxLength={254} value={form.email} onChange={e => update({email: e.target.value})}/></label>
      <label className="field-label">{t('authName')}<input required maxLength={80} value={form.name} onChange={e => update({name: e.target.value})}/></label>
      {kind === 'owner' && <label className="field-label">{t('authWorkspaceName')}<input maxLength={80} value={form.workspace_name} onChange={e => update({workspace_name: e.target.value})} placeholder={t('authWorkspacePlaceholder')}/></label>}
      {kind === 'artist' && <label className="field-label">{t('artistDisplayName')}<input maxLength={80} value={form.display_name} onChange={e => update({display_name: e.target.value})} placeholder={form.name}/></label>}
      {kind === 'staff' && <div className="chip-row">{['admin', 'ops'].map(role => <label key={role} className="check-chip">
        <input type="checkbox" checked={roles.includes(role)} onChange={() => setRoles(old => old.includes(role) ? old.filter(r => r !== role) : [...old, role])}/>{t(`portal_${role}`)}</label>)}</div>}
      {error && <p className="form-error" role="alert">{t(t.has(error) ? error : 'requestError')}</p>}
      <div className="modal-actions"><button type="button" className="button" onClick={onClose}>{t('cancel')}</button>
        <button className="button primary" disabled={busy || !form.email.trim() || !form.name.trim() || (kind === 'staff' && !roles.length)}><UserPlus size={16}/>{t(busy ? 'sending' : 'adminCreateUser')}</button></div>
    </form>}
  </Modal>;
}
