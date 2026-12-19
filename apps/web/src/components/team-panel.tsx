'use client';
import {useCallback, useEffect, useState} from 'react';
import {useLocale, useTranslations} from 'next-intl';
import {Copy, KeyRound, MailPlus, ShieldCheck, Trash2, UserMinus} from 'lucide-react';
import {api, atLeast, AuditEntry, errorKey, Invitation, Member, Role} from '@/lib/api';
import {useSession} from './auth-gate';

const INVITE_ROLES: Role[] = ['viewer', 'editor', 'admin'];
const ALL_ROLES: Role[] = ['viewer', 'editor', 'admin', 'owner'];

export default function TeamPanel({onNotice}: {onNotice: (key: string) => void}) {
  const t = useTranslations();
  const locale = useLocale();
  const {me, reload} = useSession();
  const isAdmin = atLeast(me.role, 'admin');
  const isOwner = me.role === 'owner';
  const [members, setMembers] = useState<Member[]>([]);
  const [invites, setInvites] = useState<Invitation[]>([]);
  const [audit, setAudit] = useState<AuditEntry[]>([]);
  const [email, setEmail] = useState(''), [role, setRole] = useState<Role>('editor');
  const [link, setLink] = useState(''), [busy, setBusy] = useState(false);
  const [workspaceName, setWorkspaceName] = useState(me.workspaces.find(w => w.id === me.workspace_id)?.name || '');
  const [current, setCurrent] = useState(''), [next, setNext] = useState('');
  const load = useCallback(async () => {
    try {
      const data = await api<{members: Member[]; invitations: Invitation[]}>('/api/workspace/members');
      setMembers(data.members); setInvites(data.invitations);
      if (isAdmin) setAudit(await api<AuditEntry[]>('/api/workspace/audit?limit=50'));
    } catch (e) {onNotice(errorKey(e));}
  }, [isAdmin, onNotice]);
  useEffect(() => {void load();}, [load]);
  async function run(action: () => Promise<unknown>, notice = 'saveSuccess') {
    setBusy(true);
    try {await action(); onNotice(notice); await load();}
    catch (e) {onNotice(errorKey(e));}
    finally {setBusy(false);}
  }
  async function invite(event: React.FormEvent) {
    event.preventDefault();
    await run(async () => {
      const created = await api<{path: string}>('/api/workspace/invitations', {email: email.trim(), role});
      setLink(`${window.location.origin}/${locale}${created.path}`); setEmail('');
    }, 'teamInviteCreated');
  }
  const time = (value: number) => new Date(value * 1000).toLocaleString(locale === 'zh' ? 'zh-CN' : 'en-US');
  return <div className="team-layout">
    <section className="team-section">
      <div className="section-heading"><div><h2>{t('teamMembers')}</h2><p>{t('teamMembersHint')}</p></div></div>
      <div className="team-table">{members.map(member => <div className="team-row" key={member.id}>
        <span className="avatar" aria-hidden="true">{(member.name || member.email).slice(0, 1).toUpperCase()}</span>
        <div><strong>{member.name}{member.id === me.user.id && <small className="team-you"> · {t('teamYou')}</small>}</strong><small>{member.email}</small></div>
        {isAdmin && member.id !== me.user.id && (isOwner || member.role !== 'owner')
          ? <select aria-label={t('teamRole')} value={member.role} disabled={busy} onChange={e => void run(() => api(`/api/workspace/members/${member.id}`, {role: e.target.value}, 'PATCH'))}>
              {(isOwner ? ALL_ROLES : INVITE_ROLES).map(r => <option key={r} value={r}>{t(`role_${r}`)}</option>)}
            </select>
          : <span className="status">{t(`role_${member.role}`)}</span>}
        {isAdmin && member.id !== me.user.id && (isOwner || member.role !== 'owner') &&
          <button className="icon-button" disabled={busy} aria-label={t('teamRemove')} title={t('teamRemove')} onClick={() => {if (window.confirm(t('teamRemoveConfirm', {name: member.name}))) void run(() => api(`/api/workspace/members/${member.id}`, {}, 'DELETE'));}}><UserMinus size={17}/></button>}
      </div>)}</div>
    </section>

    {isAdmin && <section className="team-section">
      <div className="section-heading"><div><h2>{t('teamInvite')}</h2><p>{t('teamInviteHint')}</p></div></div>
      <form className="team-invite" onSubmit={invite}>
        <label className="field-label">{t('authEmail')}<input required type="email" maxLength={254} value={email} onChange={e => setEmail(e.target.value)}/></label>
        <label className="field-label">{t('teamRole')}<select value={role} onChange={e => setRole(e.target.value as Role)}>{INVITE_ROLES.map(r => <option key={r} value={r}>{t(`role_${r}`)}</option>)}</select></label>
        <button className="button primary" disabled={busy || !email.trim()}><MailPlus size={16}/>{t('teamInviteSend')}</button>
      </form>
      <p className="help-text">{t('teamRolesHelp')}</p>
      {link && <div className="invite-link"><p>{t('teamInviteLinkOnce')}</p><code>{link}</code><button className="button small" onClick={() => {void navigator.clipboard?.writeText(link); onNotice('teamLinkCopied');}}><Copy size={15}/>{t('teamCopy')}</button></div>}
      {!!invites.length && <div className="team-table">{invites.map(item => <div className="team-row" key={item.id}>
        <MailPlus size={18}/><div><strong>{item.email}</strong><small>{t('teamInviteExpires', {time: time(item.expires_at)})}</small></div>
        <span className="status">{t(`role_${item.role}`)}</span>
        <button className="icon-button" disabled={busy} aria-label={t('teamRevoke')} title={t('teamRevoke')} onClick={() => void run(() => api(`/api/workspace/invitations/${item.id}`, {}, 'DELETE'))}><Trash2 size={17}/></button>
      </div>)}</div>}
    </section>}

    {isOwner && <section className="team-section">
      <div className="section-heading"><div><h2>{t('teamWorkspace')}</h2></div></div>
      <form className="team-invite" onSubmit={e => {e.preventDefault(); void run(async () => {await api('/api/workspace', {name: workspaceName.trim()}, 'PATCH'); await reload();});}}>
        <label className="field-label">{t('authWorkspaceName')}<input required maxLength={80} value={workspaceName} onChange={e => setWorkspaceName(e.target.value)}/></label>
        <button className="button" disabled={busy || !workspaceName.trim()}>{t('rename')}</button>
      </form>
    </section>}

    <section className="team-section">
      <div className="section-heading"><div><h2>{t('teamPassword')}</h2><p>{t('teamPasswordHint')}</p></div><KeyRound size={20}/></div>
      <form className="team-invite" onSubmit={e => {e.preventDefault(); void run(async () => {await api('/api/auth/password', {current_password: current, new_password: next}); setCurrent(''); setNext('');}, 'teamPasswordChanged');}}>
        <label className="field-label">{t('teamCurrentPassword')}<input required type="password" autoComplete="current-password" value={current} onChange={e => setCurrent(e.target.value)}/></label>
        <label className="field-label">{t('teamNewPassword')}<input required type="password" minLength={10} autoComplete="new-password" value={next} onChange={e => setNext(e.target.value)}/></label>
        <button className="button" disabled={busy || !current || next.length < 10}>{t('teamChangePassword')}</button>
      </form>
    </section>

    {isAdmin && <section className="team-section">
      <div className="section-heading"><div><h2>{t('teamAudit')}</h2><p>{t('teamAuditHint')}</p></div><ShieldCheck size={20}/></div>
      {!audit.length ? <div className="history-empty">{t('teamAuditEmpty')}</div> : <div className="history-table">{audit.map(entry => <div className="history-row audit-row" key={entry.id}>
        <code>{entry.action}</code><span>{entry.target || '—'}</span><span className="muted">{entry.email || t('teamSystem')}</span><time>{time(entry.created_at)}</time>
      </div>)}</div>}
    </section>}
  </div>;
}
