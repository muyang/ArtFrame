'use client';
/**
 * Store management in the content console. Orders: requests from the buyer website, worked through
 * new -> confirmed (payment arranged) -> shipped (tracking) -> delivered. Products: what the website sells, at what price.
 */
import {useCallback, useEffect, useState} from 'react';
import {useLocale, useTranslations} from 'next-intl';
import {Ban, Check, ChevronRight, Download, PackageCheck, Plus, Save, Search, Trash2, Truck} from 'lucide-react';
import {api, downloadFile, errorKey, formatMoney, formatTime} from '@/lib/api';
import {Drawer, Kpi, useDebounced} from '../shell/ui';
import FrameMockup from '../store/frame-mockup';
import {Order, OrderStatus, pick, Product, ShowcaseItem} from '../store/store-data';

type StaffOrder = Order & {admin_note: string; buyer_email: string; buyer_name: string};
type Orders = {currency: string; counts: Record<OrderStatus, number>; confirmed_cents: number; items: StaffOrder[]};
type Filter = 'open' | OrderStatus | 'all';
const FILTERS: Filter[] = ['open', 'new', 'confirmed', 'shipped', 'delivered', 'cancelled', 'all'];
const NEXT: Record<OrderStatus, OrderStatus[]> = {new: ['confirmed', 'cancelled'], confirmed: ['shipped', 'cancelled'], shipped: ['delivered'], delivered: [], cancelled: []};
const TAG: Record<OrderStatus, string> = {new: 'tag-pending', confirmed: 'tag-info', shipped: 'tag-info', delivered: 'tag-approved', cancelled: 'tag-muted'};

export function OrdersPanel({onNotice, onChanged}: {onNotice: (k: string) => void; onChanged: () => Promise<void>}) {
  const t = useTranslations();
  const locale = useLocale();
  const [status, setStatus] = useState<Filter>('open'), [query, setQuery] = useState('');
  const [data, setData] = useState<Orders | null>(null);
  const [open, setOpen] = useState<StaffOrder | null>(null);
  const q = useDebounced(query);
  const load = useCallback(async () => {
    try {setData(await api<Orders>(`/api/admin/orders?${new URLSearchParams({status, q})}`));} catch (e) {onNotice(errorKey(e));}
  }, [status, q, onNotice]);
  useEffect(() => {void load();}, [load]);
  const money = (cents: number) => formatMoney(locale, cents);
  const exportCsv = () => downloadFile(`/api/admin/orders.csv?${new URLSearchParams({status, q})}`, `artframe-orders-${status}.csv`).catch(e => onNotice(errorKey(e)));
  return <section>
    {data && <section className="kpi-grid">
      <Kpi label={t('orderStatus_new')} value={data.counts.new} sub={t('ordersNewSub')} tone={data.counts.new ? 'warn' : undefined} onClick={() => setStatus('new')}/>
      <Kpi label={t('orderStatus_confirmed')} value={data.counts.confirmed} sub={t('ordersConfirmedSub')} onClick={() => setStatus('confirmed')}/>
      <Kpi label={t('orderStatus_shipped')} value={data.counts.shipped} onClick={() => setStatus('shipped')}/>
      <Kpi label={t('orderStatus_delivered')} value={data.counts.delivered} onClick={() => setStatus('delivered')}/>
      <Kpi label={t('ordersConfirmedValue')} value={money(data.confirmed_cents)} sub={t('ordersConfirmedValueSub')}/>
    </section>}
    <div className="toolbar">
      <label className="search-field"><Search size={17}/><input value={query} onChange={e => setQuery(e.target.value)} placeholder={t('ordersSearch')} aria-label={t('ordersSearch')}/></label>
      <select value={status} onChange={e => setStatus(e.target.value as Filter)} aria-label={t('earnStatusCol')}>{FILTERS.map(f => <option key={f} value={f}>{t(`ordersFilter_${f}`)}</option>)}</select>
      <button className="button toolbar-end" onClick={() => void exportCsv()}><Download size={16}/>{t('usageExport')}</button>
    </div>
    <div className="list-table" style={{'--cols': 'minmax(130px,1fr) minmax(190px,1.6fr) minmax(170px,1.5fr) minmax(90px,.8fr) minmax(100px,.9fr) 18px'} as React.CSSProperties}>
      <div className="list-row head"><span>{t('orderNumber')}</span><span>{t('ordersBuyer')}</span><span>{t('orderItem')}</span><span>{t('orderTotal')}</span><span>{t('earnStatusCol')}</span><span/></div>
      {!data ? <p className="list-empty">{t('loading')}</p> : data.items.length === 0 ? <p className="list-empty">{t(status === 'open' ? 'ordersNoneOpen' : 'ordersNoneFound')}</p>
        : data.items.map(o => <button key={o.id} className="list-row" onClick={() => setOpen(o)}>
          <span><strong>{o.number}</strong><small>{formatTime(locale, o.created_at)}</small></span>
          <span><strong>{o.contact_name}</strong><small>{o.buyer_email}</small></span>
          <span>{pick(locale, o.product_name_zh, o.product_name_en)} × {o.quantity}</span>
          <span className="num"><strong>{money(o.total_cents)}</strong></span>
          <span><span className={`tag ${TAG[o.status]}`}>{t(`orderStatus_${o.status}`)}</span></span>
          <ChevronRight size={16}/>
        </button>)}
    </div>
    {open && <OrderDrawer order={open} onClose={() => setOpen(null)} onNotice={onNotice}
      onSaved={async saved => {setOpen(saved); await load(); await onChanged();}}/>}
  </section>;
}

function OrderDrawer({order: o, onClose, onSaved, onNotice}: {order: StaffOrder; onClose: () => void; onSaved: (o: StaffOrder) => Promise<void>; onNotice: (k: string) => void}) {
  const t = useTranslations();
  const locale = useLocale();
  const [tracking, setTracking] = useState(o.tracking), [note, setNote] = useState(o.admin_note), [busy, setBusy] = useState(false);
  useEffect(() => {setTracking(o.tracking); setNote(o.admin_note);}, [o]);
  async function save(status?: OrderStatus) {
    if (status === 'cancelled' && !window.confirm(t('ordersCancelConfirm', {number: o.number}))) return;
    setBusy(true);
    try {
      const saved = await api<StaffOrder>(`/api/admin/orders/${o.id}`, {...(status ? {status} : {}), tracking: tracking.trim(), admin_note: note.trim()}, 'PATCH');
      onNotice(status ? `ordersMoved_${status}` : 'saveSuccess'); await onSaved(saved);
    } catch (e) {onNotice(errorKey(e));} finally {setBusy(false);}
  }
  const ICON = {confirmed: Check, shipped: Truck, delivered: PackageCheck, cancelled: Ban, new: Check};
  const steps = NEXT[o.status];
  const needsTracking = steps.includes('shipped') && !tracking.trim();
  return <Drawer title={o.number} subtitle={`${t(`orderStatus_${o.status}`)} · ${formatTime(locale, o.created_at)}`} onClose={onClose}
    footer={<div className="order-actions">
      {steps.filter(s => s !== 'cancelled').map(s => {const Icon = ICON[s]; return <button key={s} className="button primary" disabled={busy || (s === 'shipped' && needsTracking)}
        title={s === 'shipped' && needsTracking ? t('tracking_required') : undefined} onClick={() => void save(s)}><Icon size={16}/>{t(`ordersMoveTo_${s}`)}</button>;})}
      <button className="button" disabled={busy} onClick={() => void save()}><Save size={16}/>{t('save')}</button>
      {steps.includes('cancelled') && <button className="button danger" disabled={busy} onClick={() => void save('cancelled')}><Ban size={16}/>{t('ordersCancel')}</button>}
    </div>}>
    <dl className="meta-list">
      <div><dt>{t('orderItem')}</dt><dd>{pick(locale, o.product_name_zh, o.product_name_en)} × {o.quantity}<small>{formatMoney(locale, o.unit_price_cents)} / {t('ordersEach')}</small></dd></div>
      <div><dt>{t('orderTotal')}</dt><dd><strong>{formatMoney(locale, o.total_cents)}</strong></dd></div>
      <div><dt>{t('ordersBuyer')}</dt><dd>{o.buyer_name}<small>{o.buyer_email}</small></dd></div>
      <div><dt>{t('ordersDeliverTo')}</dt><dd>{o.contact_name} · <a href={`tel:${o.phone.replace(/[^+0-9]/g, '')}`}>{o.phone}</a><small>{o.address}</small></dd></div>
      {o.note && <div><dt>{t('buyNote')}</dt><dd>{o.note}</dd></div>}
      {o.status === 'cancelled' && <div><dt>{t('orderStatus_cancelled')}</dt><dd>{formatTime(locale, o.cancelled_at)}<small>{t(o.cancelled_by === 'admin' ? 'ordersCancelledByAdmin' : 'ordersCancelledByBuyer')}</small></dd></div>}
    </dl>
    {o.status === 'new' && <p className="help-text">{t('ordersNewHelp')}</p>}
    <label className="field-label">{t('orderTracking')}<input maxLength={120} value={tracking} onChange={e => setTracking(e.target.value)} placeholder={t('ordersTrackingHint')}
      disabled={o.status === 'cancelled'}/></label>
    <label className="field-label">{t('ordersAdminNote')}<textarea rows={3} maxLength={1000} value={note} onChange={e => setNote(e.target.value)} placeholder={t('ordersAdminNoteHint')}/></label>
  </Drawer>;
}

// ---------------------------------------------------------------- products

type AdminProduct = Product & {orders: number};
type Draft = Omit<Product, 'id' | 'updated_at'>;
const EMPTY: Draft = {name_zh: '', name_en: '', summary_zh: '', summary_en: '', specs_zh: '', specs_en: '', price_cents: 0, aspect: '16:9',
  orientation: 'landscape', panels: 1, finish: 'black', stock: 'in_stock', concept: true, active: true, sort: 0};

export function ProductsPanel({onNotice}: {onNotice: (k: string) => void}) {
  const t = useTranslations();
  const locale = useLocale();
  const [items, setItems] = useState<AdminProduct[] | null>(null);
  const [works, setWorks] = useState<ShowcaseItem[]>([]);
  const [editing, setEditing] = useState<AdminProduct | 'new' | null>(null);
  const load = useCallback(async () => {try {setItems(await api<AdminProduct[]>('/api/admin/products'));} catch (e) {onNotice(errorKey(e));}}, [onNotice]);
  useEffect(() => {void load(); api<{items: ShowcaseItem[]}>('/api/showcase').then(d => setWorks(d.items)).catch(() => setWorks([]));}, [load]);
  return <section>
    <div className="toolbar">
      <p className="muted toolbar-note">{t('productsHint')}</p>
      <button className="button primary toolbar-end" onClick={() => setEditing('new')}><Plus size={16}/>{t('productsNew')}</button>
    </div>
    {!items ? <div className="empty"><p>{t('loading')}</p></div> : !items.length ? <div className="empty"><p>{t('productsNone')}</p></div>
      : <div className="product-admin-grid">{items.map((p, i) => <button key={p.id} className={`product-admin-card ${p.active ? '' : 'hidden-product'}`} onClick={() => setEditing(p)}>
        <FrameMockup product={p} works={works} offset={i * 3} size="small"/>
        <span className="product-admin-body">
          <strong>{pick(locale, p.name_zh, p.name_en)}</strong>
          <span>{formatMoney(locale, p.price_cents)}</span>
          <span className="product-admin-tags"><span className={`tag ${p.active ? 'tag-approved' : 'tag-muted'}`}>{t(p.active ? 'productsShown' : 'productsHidden')}</span>
            <span className={`stock stock-${p.concept ? 'concept' : p.stock}`}>{t(p.concept ? 'stock_concept' : `stock_${p.stock}`)}</span></span>
          <small>{t('productsOrders', {count: p.orders})}</small>
        </span>
      </button>)}</div>}
    {editing && <ProductDrawer product={editing === 'new' ? null : editing} works={works} onClose={() => setEditing(null)} onNotice={onNotice}
      onSaved={async () => {setEditing(null); await load();}}/>}
  </section>;
}

function ProductDrawer({product, works, onClose, onSaved, onNotice}: {product: AdminProduct | null; works: ShowcaseItem[]; onClose: () => void;
  onSaved: () => Promise<void>; onNotice: (k: string) => void}) {
  const t = useTranslations();
  const [draft, setDraft] = useState<Draft>(() => product ? {...EMPTY, ...Object.fromEntries(Object.keys(EMPTY).map(k => [k, product[k as keyof Draft]]))} as Draft : EMPTY);
  const [price, setPrice] = useState(product ? (product.price_cents / 100).toFixed(2) : '');
  const [busy, setBusy] = useState(false), [error, setError] = useState('');
  const set = <K extends keyof Draft>(key: K, value: Draft[K]) => setDraft(old => ({...old, [key]: value}));
  async function submit(event: React.FormEvent) {
    event.preventDefault();
    const cents = Math.round(Number(price) * 100);
    if (!Number.isFinite(cents) || cents < 0) {setError('productsPriceInvalid'); return;}
    setBusy(true); setError('');
    try {
      const body = {...draft, price_cents: cents};
      if (product) await api(`/api/admin/products/${product.id}`, body, 'PUT'); else await api('/api/admin/products', body);
      onNotice('productSaved'); await onSaved();
    } catch (e) {setError(errorKey(e));} finally {setBusy(false);}
  }
  async function remove() {
    if (!product || !window.confirm(t('productsDeleteConfirm', {name: product.name_zh}))) return;
    setBusy(true);
    try {await api(`/api/admin/products/${product.id}`, {}, 'DELETE'); onNotice('productDeleted'); await onSaved();}
    catch (e) {setError(errorKey(e));} finally {setBusy(false);}
  }
  const message = (key: string) => t(t.has(key) ? key : 'requestError');
  return <Drawer title={product ? product.name_zh : t('productsNew')} subtitle={product ? product.name_en : t('productsNewHint')} onClose={onClose}
    footer={<div className="order-actions">
      <button className="button primary" form="product-form" disabled={busy}><Save size={16}/>{t('save')}</button>
      {product && product.orders === 0 && <button className="button danger" disabled={busy} onClick={() => void remove()}><Trash2 size={16}/>{t('delete')}</button>}
    </div>}>
    <div className="drawer-preview"><FrameMockup product={draft} works={works} size="small"/></div>
    <form id="product-form" className="product-form" onSubmit={submit}>
      <div className="form-grid">
        <label className="field-label">{t('productsNameZh')}<input required maxLength={80} value={draft.name_zh} onChange={e => set('name_zh', e.target.value)}/></label>
        <label className="field-label">{t('productsNameEn')}<input required maxLength={80} value={draft.name_en} onChange={e => set('name_en', e.target.value)}/></label>
        <label className="field-label">{t('productsSummaryZh')}<textarea rows={2} maxLength={300} value={draft.summary_zh} onChange={e => set('summary_zh', e.target.value)}/></label>
        <label className="field-label">{t('productsSummaryEn')}<textarea rows={2} maxLength={300} value={draft.summary_en} onChange={e => set('summary_en', e.target.value)}/></label>
        <label className="field-label">{t('productsSpecsZh')}<textarea rows={5} maxLength={2000} value={draft.specs_zh} onChange={e => set('specs_zh', e.target.value)} placeholder="屏幕：15.6 英寸"/></label>
        <label className="field-label">{t('productsSpecsEn')}<textarea rows={5} maxLength={2000} value={draft.specs_en} onChange={e => set('specs_en', e.target.value)} placeholder="Screen: 15.6″"/></label>
        <label className="field-label">{t('productsPrice')}<span className="rate-input"><span>¥</span><input required inputMode="decimal" value={price} onChange={e => setPrice(e.target.value)} placeholder="1299.00"/></span></label>
        <label className="field-label">{t('productsStock')}<select value={draft.stock} onChange={e => set('stock', e.target.value as Draft['stock'])}>
          {(['in_stock', 'preorder', 'sold_out'] as const).map(s => <option key={s} value={s}>{t(`stock_${s}`)}</option>)}</select></label>
        <label className="field-label">{t('productsAspect')}<select value={draft.aspect} onChange={e => set('aspect', e.target.value as Draft['aspect'])}>
          {(['16:9', '4:3', '3:2', '1:1'] as const).map(a => <option key={a} value={a}>{a}</option>)}</select></label>
        <label className="field-label">{t('orientation')}<select value={draft.orientation} onChange={e => set('orientation', e.target.value as Draft['orientation'])}>
          {(['landscape', 'portrait'] as const).map(o => <option key={o} value={o}>{t(o)}</option>)}</select></label>
        <label className="field-label">{t('productsPanels')}<input type="number" min={1} max={16} value={draft.panels} onChange={e => set('panels', Math.max(1, Math.min(16, Number(e.target.value) || 1)))}/></label>
        <label className="field-label">{t('productsFinish')}<select value={draft.finish} onChange={e => set('finish', e.target.value as Draft['finish'])}>
          {(['black', 'white', 'walnut', 'oak'] as const).map(f => <option key={f} value={f}>{t(`finish_${f}`)}</option>)}</select></label>
        <label className="field-label">{t('productsSort')}<input type="number" min={0} max={1000} value={draft.sort} onChange={e => set('sort', Math.max(0, Math.min(1000, Number(e.target.value) || 0)))}/></label>
        <label className="switch"><input type="checkbox" checked={draft.active} onChange={e => set('active', e.target.checked)}/><span>{t('productsActive')}</span></label>
        <label className="switch"><input type="checkbox" checked={draft.concept} onChange={e => set('concept', e.target.checked)}/><span>{t('productsConcept')}</span></label>
      </div>
      {draft.concept && <p className="help-text">{t('productsConceptHint')}</p>}
      {product && product.orders > 0 && <p className="help-text">{t('productsPriceNote')}</p>}
      {error && <p className="form-error" role="alert">{message(error)}</p>}
    </form>
  </Drawer>;
}

// ---------------------------------------------------------------- trial registrations

type Trial = {id: string; product_id: string; product_name_zh: string; product_name_en: string; name: string; email: string; phone: string;
  city: string; note: string; ref_code: string; created_at: number; preorder: number; quantity: number; target_price_cents: number | null;
  target_currency: string; install_mode: string; wall_size: string; delivery_window: string; preorder_status: 'new' | 'qualified' | 'excluded';
  preorder_checked_at: number | null; preorder_checked_by: string | null; preorder_check_note: string; market: 'cn' | 'na'; country: string};
type Trials = {total: number; items: Trial[]};

/** Registrations of interest in a concept prototype. No order, payment or stock; admins qualify preorder intents here. */
export function TrialsPanel({onNotice}: {onNotice: (k: string) => void}) {
  const t = useTranslations();
  const locale = useLocale();
  const [query, setQuery] = useState(''), [preorderOnly, setPreorderOnly] = useState(false), [preorderStatus, setPreorderStatus] = useState('');
  const [market, setMarket] = useState('');
  const [data, setData] = useState<Trials | null>(null), [busyId, setBusyId] = useState('');
  const q = useDebounced(query);
  const load = useCallback(async () => {
    const params: Record<string, string> = {q, limit: '500'};
    if (preorderOnly) params.preorder = 'true';
    if (preorderOnly && preorderStatus) params.preorder_status = preorderStatus;
    if (market) params.market = market;
    try {setData(await api<Trials>(`/api/admin/trials?${new URLSearchParams(params)}`));} catch (e) {onNotice(errorKey(e));}
  }, [q, preorderOnly, preorderStatus, market, onNotice]);
  useEffect(() => {void load();}, [load]);
  const exportCsv = () => downloadFile(`/api/admin/trials.csv?${new URLSearchParams({q, ...(preorderOnly ? {preorder: 'true'} : {}), ...(preorderOnly && preorderStatus ? {preorder_status: preorderStatus} : {}), ...(market ? {market} : {})})}`, 'miowl-trials.csv').catch(e => onNotice(errorKey(e)));
  async function review(item: Trial, status: Trial['preorder_status']) {
    setBusyId(item.id);
    try {await api(`/api/admin/trials/${item.id}/preorder`, {status, note: item.preorder_check_note || ''}, 'PATCH'); await load();}
    catch (e) {onNotice(errorKey(e));} finally {setBusyId('');}
  }
  const target = (item: Trial) => item.target_price_cents === null ? '—' : new Intl.NumberFormat(locale === 'zh' ? 'zh-CN' : 'en-US', {style: 'currency', currency: item.target_currency}).format(item.target_price_cents / 100);
  return <section>
    <div className="toolbar">
      <p className="muted toolbar-note">{t('trialsHint')}</p>
      <button className="button primary toolbar-end" onClick={() => void exportCsv()}><Download size={16}/>{t('usageExport')}</button>
    </div>
    <div className="toolbar">
      <label className="search-field"><Search size={17}/><input value={query} onChange={e => setQuery(e.target.value)} placeholder={t('trialsSearch')} aria-label={t('trialsSearch')}/></label>
      <label className="check-row"><input type="checkbox" checked={preorderOnly} onChange={e => {setPreorderOnly(e.target.checked); if (!e.target.checked) setPreorderStatus('');}}/>{t('trialsFilterPreorder')}</label>
      <label className="toolbar-filter"><span className="visually-hidden">{t('trialsFilterMarket')}</span><select value={market} onChange={e => setMarket(e.target.value)}><option value="">{t('market_all')}</option><option value="cn">{t('market_cn')}</option><option value="na">{t('market_na')}</option></select></label>
      {preorderOnly && <label className="toolbar-filter"><span className="visually-hidden">{t('trialsFilterPreorderStatus')}</span><select value={preorderStatus} onChange={e => setPreorderStatus(e.target.value)}><option value="">{t('trialsFilterStatusAll')}</option><option value="new">{t('preorderStatus_new')}</option><option value="qualified">{t('preorderStatus_qualified')}</option><option value="excluded">{t('preorderStatus_excluded')}</option></select></label>}
      {data && <p className="muted toolbar-end">{t('trialsTotal', {count: data.total})}</p>}
    </div>
    <div className="list-table" style={{'--cols': 'minmax(105px,.7fr) minmax(180px,1.35fr) minmax(85px,.6fr) minmax(135px,1fr) minmax(130px,.95fr) minmax(105px,.8fr) minmax(140px,1.05fr)'} as React.CSSProperties}>
      <div className="list-row head"><span>{t('trialColumnCreated')}</span><span>{t('trialColumnContact')}</span><span>{t('trialColumnCity')}</span><span>{t('trialColumnProduct')}</span><span>{t('trialsPreorder')}</span><span>{t('trialsPreorderStatus')}</span><span>{t('trialColumnNote')}</span></div>
      {!data ? <p className="list-empty">{t('loading')}</p>
        : data.items.length === 0 ? <p className="list-empty">{t(q ? 'trialsSearchEmpty' : 'trialsNone')}</p>
        : data.items.map(item => <div key={item.id} className="list-row">
          <span>{formatTime(locale, item.created_at)}</span>
          <span><strong>{item.name}</strong><small>{item.email}{item.phone ? ` · ${item.phone}` : ''}</small></span>
          <span>{item.city || '—'}<small>{item.market ? t(`market_${item.market}`) : ''}{item.country ? ` · ${item.country}` : ''}</small></span>
          <span>{pick(locale, item.product_name_zh, item.product_name_en)}</span>
          <span>{item.preorder ? <><strong>× {item.quantity} · {target(item)}</strong><small>{item.install_mode ? t(`trialInstall_${item.install_mode}`) : ''}{item.wall_size ? ` · ${item.wall_size}` : ''}{item.delivery_window ? ` · ${item.delivery_window}` : ''}</small></> : '—'}</span>
          <span>{item.preorder ? <select className="preorder-status" aria-label={t('trialsPreorderStatus')} disabled={busyId === item.id} value={item.preorder_status} onChange={e => void review(item, e.target.value as Trial['preorder_status'])}><option value="new">{t('preorderStatus_new')}</option><option value="qualified">{t('preorderStatus_qualified')}</option><option value="excluded">{t('preorderStatus_excluded')}</option></select> : '—'}</span>
          <span>{item.note || '—'}</span>
        </div>)}
    </div>
  </section>;
}
