'use client';
/** Form controls for the website editor. Every text is edited in both languages side by side. */
import {useEffect, useId, useRef, useState} from 'react';
import {useTranslations} from 'next-intl';
import {ArrowDown, ArrowUp, ImagePlus, Images, Link2, Plus, Trash2, Upload, X} from 'lucide-react';
import {api, errorKey, mediaUrl, uploadArtwork} from '@/lib/api';
import {Button, ButtonStyle, Field, ICONS, L, PAGE_LINKS, SAFE_LINK} from '@/lib/website';
import Modal from '../../modal';
import {ICON_COMPONENTS} from '../../store/blocks';

export type Asset = {id: string; url: string; name: string; width: number; height: number; bytes: number; color: string; created_at: number; used: boolean};
export type ProductOption = {id: string; name_zh: string; name_en: string; active: boolean};
/** What forms need from the editor: notices, the frame line-up, and the custom pages (for link suggestions). */
export type FormContext = {notice: (key: string) => void; products: ProductOption[]; customPages: string[]};

export function LText({label, value, onChange, multiline = false, hint}: {label: string; value: L | undefined; onChange: (next: L) => void; multiline?: boolean; hint?: string}) {
  const t = useTranslations();
  const id = useId();
  const v = value || {};
  const input = (lang: 'zh' | 'en') => multiline
    ? <textarea id={`${id}-${lang}`} rows={3} maxLength={8000} value={v[lang] || ''} onChange={e => onChange({...v, [lang]: e.target.value})}/>
    : <input id={`${id}-${lang}`} maxLength={2000} value={v[lang] || ''} onChange={e => onChange({...v, [lang]: e.target.value})}/>;
  return <div className="we-field">
    <span className="we-label">{label}</span>
    <div className="we-pair">
      <label className="we-lang" htmlFor={`${id}-zh`}><span>{t('weLang_zh')}</span>{input('zh')}</label>
      <label className="we-lang" htmlFor={`${id}-en`}><span>{t('weLang_en')}</span>{input('en')}</label>
    </div>
    {hint && <span className="help-text">{hint}</span>}
  </div>;
}

export function Plain({label, value, onChange, placeholder, maxLength = 200}: {label: string; value: string | undefined; onChange: (next: string) => void; placeholder?: string; maxLength?: number}) {
  return <label className="we-field"><span className="we-label">{label}</span>
    <input value={value || ''} maxLength={maxLength} placeholder={placeholder} onChange={e => onChange(e.target.value)}/></label>;
}

export function Toggle({label, value, onChange}: {label: string; value: boolean | undefined; onChange: (next: boolean) => void}) {
  return <label className="we-toggle"><input type="checkbox" checked={Boolean(value)} onChange={e => onChange(e.target.checked)}/><span>{label}</span></label>;
}

export function Choice({label, value, options, onChange, names}: {label: string; value: string | undefined; options: string[]; onChange: (next: string) => void; names?: (o: string) => string}) {
  const t = useTranslations();
  const name = names || ((o: string) => (/^\d+$/.test(o) ? o : t.has(`weOpt_${o}`) ? t(`weOpt_${o}`) : o));
  return <div className="we-field"><span className="we-label">{label}</span>
    <div className="segmented" role="radiogroup" aria-label={label}>{options.map(o =>
      <button key={o} type="button" role="radio" aria-checked={(value || options[0]) === o} className={(value || options[0]) === o ? 'selected' : ''} onClick={() => onChange(o)}>{name(o)}</button>)}</div>
  </div>;
}

export function NumberField({label, value, min, max, onChange}: {label: string; value: number | undefined; min: number; max: number; onChange: (next: number) => void}) {
  return <label className="we-field"><span className="we-label">{label}</span>
    <input type="number" min={min} max={max} value={value ?? 0} onChange={e => onChange(Math.max(min, Math.min(max, Number(e.target.value) || 0)))}/></label>;
}

/** A link: website pages are suggested; anything unsafe is flagged and refused by the API. */
export function HrefField({label, value, onChange, ctx}: {label: string; value: string | undefined; onChange: (next: string) => void; ctx: FormContext}) {
  const t = useTranslations();
  const id = useId();
  const v = value || '';
  const bad = Boolean(v) && !SAFE_LINK.test(v);
  return <label className="we-field"><span className="we-label">{label}</span>
    <span className={`we-href ${bad ? 'invalid' : ''}`}><Link2 size={15}/><input list={`${id}-pages`} value={v} maxLength={500} placeholder="/frames" onChange={e => onChange(e.target.value.trim())} aria-invalid={bad}/></span>
    <datalist id={`${id}-pages`}>{[...PAGE_LINKS, ...ctx.customPages.map(s => `/p/${s}`)].map(p => <option key={p} value={p}/>)}</datalist>
    <span className={bad ? 'form-error' : 'help-text'}>{t(bad ? 'weLinkInvalid' : 'weLinkHint')}</span>
  </label>;
}

export function IconField({label, value, onChange}: {label: string; value: string | undefined; onChange: (next: string) => void}) {
  const t = useTranslations();
  return <div className="we-field"><span className="we-label">{label}</span>
    <div className="we-icons" role="radiogroup" aria-label={label}>
      <button type="button" role="radio" aria-checked={!value} className={!value ? 'active' : ''} onClick={() => onChange('')} title={t('weNoIcon')}><X size={16}/></button>
      {ICONS.map(name => {const Icon = ICON_COMPONENTS[name]; return <button key={name} type="button" role="radio" aria-checked={value === name} title={name}
        className={value === name ? 'active' : ''} onClick={() => onChange(name)}><Icon size={18}/></button>;})}
    </div>
  </div>;
}

function moveItem<T>(list: T[], from: number, to: number): T[] {
  if (to < 0 || to >= list.length) return list;
  const next = [...list];
  const [item] = next.splice(from, 1);
  next.splice(to, 0, item);
  return next;
}

/** Repeated items (moments, steps, questions, images...) with add, reorder and remove. */
export function ListField<T>({label, items, max, blank, render, onChange, summary}: {
  label: string; items: T[] | undefined; max: number; blank: () => T; onChange: (next: T[]) => void;
  render: (item: T, update: (next: T) => void) => React.ReactNode; summary: (item: T, index: number) => string;
}) {
  const t = useTranslations();
  const list = items || [];
  const [open, setOpen] = useState<number | null>(null);
  return <div className="we-field"><span className="we-label">{label}</span>
    <div className="we-list">{list.map((item, i) => <div key={i} className={`we-item ${open === i ? 'open' : ''}`}>
      <div className="we-item-head">
        <button type="button" className="we-item-title" onClick={() => setOpen(open === i ? null : i)} aria-expanded={open === i}>{summary(item, i) || t('weItem', {n: i + 1})}</button>
        <button type="button" className="icon-button small" disabled={i === 0} onClick={() => {onChange(moveItem(list, i, i - 1)); setOpen(open === i ? i - 1 : open);}} aria-label={t('weMoveUp')}><ArrowUp size={15}/></button>
        <button type="button" className="icon-button small" disabled={i === list.length - 1} onClick={() => {onChange(moveItem(list, i, i + 1)); setOpen(open === i ? i + 1 : open);}} aria-label={t('weMoveDown')}><ArrowDown size={15}/></button>
        <button type="button" className="icon-button small" onClick={() => {onChange(list.filter((_, k) => k !== i)); setOpen(null);}} aria-label={t('weDelete')}><Trash2 size={15}/></button>
      </div>
      {open === i && <div className="we-item-body">{render(item, next => onChange(list.map((x, k) => (k === i ? next : x))))}</div>}
    </div>)}</div>
    {list.length < max && <button type="button" className="text-button with-icon" onClick={() => {onChange([...list, blank()]); setOpen(list.length);}}><Plus size={15}/>{t('weAddItem')}</button>}
  </div>;
}

export function ButtonsField({label, value, max, onChange, ctx}: {label: string; value: Button[] | undefined; max: number; onChange: (next: Button[]) => void; ctx: FormContext}) {
  const t = useTranslations();
  return <ListField<Button> label={label} items={value} max={max} onChange={onChange}
    blank={() => ({label: {zh: '了解更多', en: 'Learn more'}, href: '/frames', style: 'primary'})}
    summary={b => [b.label?.zh, b.label?.en].filter(Boolean).join(' / ')}
    render={(b, update) => <>
      <LText label={t('weField_label')} value={b.label} onChange={label => update({...b, label})}/>
      <HrefField label={t('weField_href')} value={b.href} onChange={href => update({...b, href})} ctx={ctx}/>
      <Choice label={t('weButtonStyle')} value={b.style || 'primary'} options={['primary', 'secondary', 'link']} onChange={style => update({...b, style: style as ButtonStyle})}/>
    </>}/>;
}

export function ProductsField({label, value, onChange, ctx}: {label: string; value: string[] | undefined; onChange: (next: string[]) => void; ctx: FormContext}) {
  const t = useTranslations();
  const chosen = value || [];
  const toggle = (id: string) => onChange(chosen.includes(id) ? chosen.filter(x => x !== id) : [...chosen, id]);
  return <div className="we-field"><span className="we-label">{label}</span>
    <div className="we-checks">{ctx.products.map(p => <label key={p.id} className="checkbox-row">
      <input type="checkbox" checked={chosen.includes(p.id)} onChange={() => toggle(p.id)}/>
      <span>{chosen.includes(p.id) && <b className="we-order">{chosen.indexOf(p.id) + 1}</b>}{p.name_zh} / {p.name_en}{!p.active && <small className="muted"> · {t('weProductHidden')}</small>}</span>
    </label>)}</div>
    <span className="help-text">{t('weProductsHint')}</span>
  </div>;
}

/** An image: upload, pick from the website's image library, paste an https address, or remove. */
export function ImageField({label, value, onChange, ctx}: {label: string; value: string | undefined; onChange: (next: string) => void; ctx: FormContext}) {
  const t = useTranslations();
  const [busy, setBusy] = useState(false);
  const [library, setLibrary] = useState(false);
  const input = useRef<HTMLInputElement>(null);
  async function upload(file: File | undefined) {
    if (!file) return;
    setBusy(true);
    try {const asset = await uploadArtwork(file, {name: file.name}, '/api/admin/website/assets') as unknown as Asset; onChange(asset.url); ctx.notice('weImageUploaded');}
    catch (e) {ctx.notice(errorKey(e));} finally {setBusy(false); if (input.current) input.current.value = '';}
  }
  const external = value?.startsWith('https://') ? value : '';
  return <div className="we-field"><span className="we-label">{label}</span>
    <div className="we-image">
      <span className="we-thumb">{value ? <img src={mediaUrl(value)} alt=""/> : <ImagePlus size={22}/>}</span>
      <div className="we-image-actions">
        <button type="button" className="button small" disabled={busy} onClick={() => input.current?.click()}><Upload size={15}/>{t(busy ? 'weUploading' : 'weUpload')}</button>
        <button type="button" className="button small" onClick={() => setLibrary(true)}><Images size={15}/>{t('weLibrary')}</button>
        {value && <button type="button" className="text-button" onClick={() => onChange('')}>{t('weRemove')}</button>}
        <input ref={input} type="file" accept="image/jpeg,image/png,image/webp,image/gif" hidden onChange={e => void upload(e.target.files?.[0])}/>
      </div>
    </div>
    <input className="we-image-url" placeholder={t('weImageUrl')} value={external} onChange={e => onChange(e.target.value.trim())}/>
    {library && <AssetLibrary onClose={() => setLibrary(false)} onPick={url => {onChange(url); setLibrary(false);}} ctx={ctx}/>}
  </div>;
}

export function AssetLibrary({onClose, onPick, ctx}: {onClose: () => void; onPick?: (url: string) => void; ctx: FormContext}) {
  const t = useTranslations();
  const [assets, setAssets] = useState<Asset[] | null>(null);
  const load = () => api<Asset[]>('/api/admin/website/assets').then(setAssets).catch(e => {ctx.notice(errorKey(e)); setAssets([]);});
  useEffect(() => {void load();}, []); // eslint-disable-line react-hooks/exhaustive-deps
  async function remove(asset: Asset) {
    if (!window.confirm(t('weImageDeleteConfirm'))) return;
    try {await api(`/api/admin/website/assets/${asset.id}`, {}, 'DELETE'); ctx.notice('weImageDeleted'); await load();} catch (e) {ctx.notice(errorKey(e));}
  }
  return <Modal title={t('weImageLibrary')} onClose={onClose} wide>
    {!assets ? <p className="muted">{t('loading')}</p> : !assets.length ? <p className="muted">{t('weNoImages')}</p>
      : <div className="we-library">{assets.map(a => <figure key={a.id}>
        <button type="button" className="we-library-pick" onClick={() => onPick?.(a.url)} disabled={!onPick} style={{background: a.color}}><img src={mediaUrl(a.url)} alt={a.name}/></button>
        <figcaption><span title={a.name}>{a.name || `${a.width} × ${a.height}`}</span>
          {a.used ? <small className="tag tag-info">{t('weImageInUse')}</small>
            : <button type="button" className="icon-button small" onClick={() => void remove(a)} aria-label={t('weImageDelete')}><Trash2 size={14}/></button>}</figcaption>
      </figure>)}</div>}
  </Modal>;
}

/** One field of a block, from the block catalogue (lib/website.ts). */
// eslint-disable-next-line @typescript-eslint/no-explicit-any
export function FieldInput({field, value, onChange, ctx}: {field: Field; value: any; onChange: (next: any) => void; ctx: FormContext}) {
  const t = useTranslations();
  const label = t(`weField_${field.name}`);
  switch (field.kind) {
    case 'text': return <LText label={label} value={value} onChange={onChange}/>;
    case 'textarea': return <LText label={label} value={value} onChange={onChange} multiline hint={t('weRichHint')}/>;
    case 'plain': return <Plain label={label} value={value} onChange={onChange}/>;
    case 'image': return <ImageField label={label} value={value} onChange={onChange} ctx={ctx}/>;
    case 'href': return <HrefField label={label} value={value} onChange={onChange} ctx={ctx}/>;
    case 'icon': return <IconField label={label} value={value} onChange={onChange}/>;
    case 'toggle': return <Toggle label={label} value={value} onChange={onChange}/>;
    case 'products': return <ProductsField label={label} value={value} onChange={onChange} ctx={ctx}/>;
    case 'select': return <Choice label={label} value={value} options={field.options} onChange={onChange}/>;
    case 'number': return <NumberField label={label} value={value} min={field.min} max={field.max} onChange={onChange}/>;
    case 'buttons': return <ButtonsField label={label} value={value} max={field.max} onChange={onChange} ctx={ctx}/>;
    case 'list': return <ListField label={label} items={value} max={field.max} onChange={onChange}
      // eslint-disable-next-line @typescript-eslint/no-explicit-any
      blank={() => Object.fromEntries(field.fields.map(f => [f.name, f.kind === 'text' || f.kind === 'textarea' ? {} : f.kind === 'select' ? f.options[0] : '']))}
      // eslint-disable-next-line @typescript-eslint/no-explicit-any
      summary={(item: any) => {const first = field.fields.find(f => f.kind === 'text' || f.kind === 'textarea'); const v = first ? item[first.name] : null; return v ? v.zh || v.en || '' : item.time || item.caption?.zh || '';}}
      // eslint-disable-next-line @typescript-eslint/no-explicit-any
      render={(item: any, update) => field.fields.map(f => <FieldInput key={f.name} field={f} value={item[f.name]} onChange={v => update({...item, [f.name]: v})} ctx={ctx}/>)}/>;
  }
}
