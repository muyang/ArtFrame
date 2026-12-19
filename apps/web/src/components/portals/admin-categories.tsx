'use client';
/**
 * Art management > Categories: the list artists and members pick from. Add, rename (both languages), reorder, hide
 * (a hidden category keeps its works but is no longer offered) and delete (its works move to another category).
 */
import {useCallback, useEffect, useState} from 'react';
import {useLocale, useTranslations} from 'next-intl';
import {ArrowDown, ArrowUp, Check, Eye, EyeOff, Plus, Trash2} from 'lucide-react';
import {api, errorKey} from '@/lib/api';
import {Category, setCategories} from '@/lib/categories';
import {Drawer} from '../shell/ui';

type Row = Category & {works: number};

export function CategoriesDrawer({onClose, onNotice, onChanged}: {onClose: () => void; onNotice: (k: string) => void; onChanged: () => void}) {
  const t = useTranslations();
  const locale = useLocale();
  const [rows, setRows] = useState<Row[] | null>(null);
  const [busy, setBusy] = useState(false);
  const [draft, setDraft] = useState({name_zh: '', name_en: ''});
  const [editing, setEditing] = useState<{key: string; name_zh: string; name_en: string} | null>(null);
  const [removing, setRemoving] = useState<{row: Row; to: string} | null>(null);
  const apply = useCallback((items: Row[]) => {setRows(items); void setCategories(items);}, []);
  useEffect(() => {api<{items: Row[]}>('/api/admin/categories').then(d => apply(d.items)).catch(e => onNotice(errorKey(e)));}, [apply, onNotice]);
  async function run(action: () => Promise<{items: Row[]}>, done = 'acatSaved') {
    setBusy(true);
    try {apply((await action()).items); onNotice(done); onChanged(); return true;}
    catch (e) {onNotice(errorKey(e)); return false;} finally {setBusy(false);}
  }
  const move = (index: number, by: number) => {
    if (!rows) return;
    const keys = rows.map(r => r.key), target = index + by;
    if (target < 0 || target >= keys.length) return;
    [keys[index], keys[target]] = [keys[target], keys[index]];
    void run(() => api('/api/admin/categories/order', {keys}, 'PUT'));
  };
  const name = (r: {name_zh: string; name_en: string}) => locale === 'zh' ? r.name_zh : r.name_en;
  return <Drawer title={t('acatTitle')} subtitle={t('acatHint')} onClose={onClose}>
    {!rows ? <p className="muted">{t('loading')}</p> : <ul className="acat-list">{rows.map((r, index) => <li key={r.key} className={r.active ? '' : 'off'}>
      {editing?.key === r.key ? <form className="acat-edit" onSubmit={e => {e.preventDefault();
        void run(() => api(`/api/admin/categories/${r.key}`, {name_zh: editing.name_zh, name_en: editing.name_en, active: r.active}, 'PUT')).then(ok => {if (ok) setEditing(null);});}}>
        <input required maxLength={40} value={editing.name_zh} onChange={e => setEditing({...editing, name_zh: e.target.value})} aria-label="中文"/>
        <input required maxLength={40} value={editing.name_en} onChange={e => setEditing({...editing, name_en: e.target.value})} aria-label="English"/>
        <button className="button small primary" disabled={busy}><Check size={14}/>{t('save')}</button>
        <button type="button" className="button small" onClick={() => setEditing(null)}>{t('cancel')}</button>
      </form> : <>
        <button type="button" className="acat-name" onClick={() => setEditing({key: r.key, name_zh: r.name_zh, name_en: r.name_en})} title={t('edit')}>
          <strong>{name(r)}</strong><small>{locale === 'zh' ? r.name_en : r.name_zh} · {t('acatWorks', {count: r.works})}{r.active ? '' : ` · ${t('acatHidden')}`}</small></button>
        <span className="acat-actions">
          <button className="icon-button" disabled={busy || index === 0} onClick={() => move(index, -1)} aria-label={t('acatUp')} title={t('acatUp')}><ArrowUp size={15}/></button>
          <button className="icon-button" disabled={busy || index === rows.length - 1} onClick={() => move(index, 1)} aria-label={t('acatDown')} title={t('acatDown')}><ArrowDown size={15}/></button>
          <button className="icon-button" disabled={busy} title={t(r.active ? 'acatHide' : 'acatShow')} aria-label={t(r.active ? 'acatHide' : 'acatShow')}
            onClick={() => void run(() => api(`/api/admin/categories/${r.key}`, {name_zh: r.name_zh, name_en: r.name_en, active: !r.active}, 'PUT'))}>{r.active ? <Eye size={15}/> : <EyeOff size={15}/>}</button>
          <button className="icon-button" disabled={busy || rows.length < 2} title={t('delete')} aria-label={t('delete')}
            onClick={() => r.works ? setRemoving({row: r, to: rows.find(o => o.key !== r.key)!.key})
              : window.confirm(t('acatDeleteConfirm', {name: name(r)})) && void run(() => api(`/api/admin/categories/${r.key}`, {}, 'DELETE'), 'acatDeleted')}><Trash2 size={15}/></button>
        </span>
      </>}
      {removing?.row.key === r.key && <form className="acat-move" onSubmit={e => {e.preventDefault();
        void run(() => api(`/api/admin/categories/${r.key}?move_to=${encodeURIComponent(removing.to)}`, {}, 'DELETE'), 'acatDeleted').then(ok => {if (ok) setRemoving(null);});}}>
        <label>{t('acatMoveWorks', {count: r.works})}
          <select value={removing.to} onChange={e => setRemoving({...removing, to: e.target.value})}>{rows.filter(o => o.key !== r.key).map(o => <option key={o.key} value={o.key}>{name(o)}</option>)}</select></label>
        <button className="button small danger" disabled={busy}><Trash2 size={14}/>{t('acatDeleteMove')}</button>
        <button type="button" className="button small" onClick={() => setRemoving(null)}>{t('cancel')}</button>
      </form>}
    </li>)}</ul>}
    <form className="acat-new" onSubmit={e => {e.preventDefault(); void run(() => api('/api/admin/categories', draft)).then(ok => {if (ok) setDraft({name_zh: '', name_en: ''});});}}>
      <h3 className="drawer-section">{t('acatNew')}</h3>
      <div className="form-grid">
        <label className="field-label">{t('acatNameZh')}<input required maxLength={40} value={draft.name_zh} onChange={e => setDraft({...draft, name_zh: e.target.value})} placeholder="雕塑与装置"/></label>
        <label className="field-label">{t('acatNameEn')}<input required maxLength={40} value={draft.name_en} onChange={e => setDraft({...draft, name_en: e.target.value})} placeholder="Sculpture"/></label>
      </div>
      <button className="button" disabled={busy || !draft.name_zh.trim() || !draft.name_en.trim()}><Plus size={15}/>{t('acatAdd')}</button>
    </form>
  </Drawer>;
}
