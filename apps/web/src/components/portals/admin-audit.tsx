'use client';
/** Platform audit log: filter by scope and action prefix, load older entries, export CSV. */
import {useCallback, useEffect, useState} from 'react';
import {useLocale, useTranslations} from 'next-intl';
import {Download, Search} from 'lucide-react';
import {api, apiUrl, errorKey, formatTime} from '@/lib/api';
import {useDebounced} from '../shell/ui';

const PAGE = 100;
const PREFIXES = ['auth.', 'user.', 'catalog.', 'artist.', 'announcement.', 'feedback.', 'settings.', 'device.'];
type Entry = {id: string; action: string; target: string; email: string | null; workspace_name: string | null; ip: string; created_at: number; detail: Record<string, unknown>};

export function AuditLog({onNotice}: {onNotice: (k: string) => void}) {
  const t = useTranslations();
  const locale = useLocale();
  const [scope, setScope] = useState<'platform' | 'all'>('platform'), [action, setAction] = useState('');
  const [rows, setRows] = useState<Entry[]>([]), [more, setMore] = useState(false), [busy, setBusy] = useState(false);
  const filter = useDebounced(action);
  const fetchPage = useCallback((before?: number) => {
    const params = new URLSearchParams({scope, action: filter, limit: String(PAGE)});
    if (before) params.set('before', String(before));
    return api<Entry[]>(`/api/admin/audit?${params}`);
  }, [scope, filter]);
  useEffect(() => {fetchPage().then(page => {setRows(page); setMore(page.length === PAGE);}).catch(e => onNotice(errorKey(e)));}, [fetchPage, onNotice]);
  async function older() {
    setBusy(true);
    try {const page = await fetchPage(rows[rows.length - 1]?.created_at); setRows(old => [...old, ...page]); setMore(page.length === PAGE);}
    catch (e) {onNotice(errorKey(e));} finally {setBusy(false);}
  }
  const csv = apiUrl(`/api/admin/audit.csv?${new URLSearchParams({scope, action: filter})}`);
  return <section>
    <div className="toolbar">
      <div className="segmented">{(['platform', 'all'] as const).map(s => <button key={s} className={scope === s ? 'selected' : ''} onClick={() => setScope(s)}>{t(`adminAuditScope_${s}`)}</button>)}</div>
      <label className="search-field"><Search size={17}/><input value={action} onChange={e => setAction(e.target.value)} placeholder={t('adminAuditFilter')} aria-label={t('adminAuditFilter')}/></label>
      <a className="button toolbar-end" href={csv} download><Download size={16}/>{t('adminExportCsv')}</a>
    </div>
    <div className="chip-row filter-chips">{PREFIXES.map(p => <button key={p} className={`tag ${action === p ? 'tag-selected' : ''}`} onClick={() => setAction(action === p ? '' : p)}>{p}</button>)}</div>
    <div className="list-table" role="table" style={{'--cols': 'minmax(0,1.1fr) minmax(0,1.5fr) minmax(0,1.4fr) minmax(0,1.6fr) minmax(0,.8fr)'} as React.CSSProperties}>
      <div className="list-row head" role="row"><span>{t('adminWhen')}</span><span>{t('adminAction')}</span><span>{t('adminUser')}</span><span>{t('adminTarget')}</span><span>IP</span></div>
      {rows.map(r => <div className="list-row" role="row" key={r.id}>
        <span>{formatTime(locale, r.created_at)}</span>
        <span><code>{r.action}</code>{r.workspace_name && <small>{r.workspace_name}</small>}</span>
        <span className="truncate">{r.email || '—'}</span>
        <span className="truncate" title={JSON.stringify(r.detail)}>{r.target || '—'}{Object.keys(r.detail).length > 0 && <small className="truncate">{JSON.stringify(r.detail)}</small>}</span>
        <span>{r.ip || '—'}</span>
      </div>)}
      {!rows.length && <div className="list-empty">{t('adminNoMatches')}</div>}
    </div>
    {more && <div className="pager"><button className="button" disabled={busy} onClick={() => void older()}>{t(busy ? 'loading' : 'adminLoadOlder')}</button></div>}
  </section>;
}
