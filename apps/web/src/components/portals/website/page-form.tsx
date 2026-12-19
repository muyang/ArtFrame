'use client';
/** A page in the website editor: its settings and its blocks (add, edit, reorder by dragging or arrows, hide, duplicate, delete). */
import {useState} from 'react';
import {useLocale, useTranslations} from 'next-intl';
import {ArrowDown, ArrowUp, ChevronDown, ChevronRight, Copy, Eye, EyeOff, GripVertical, Plus, Trash2, TriangleAlert} from 'lucide-react';
import {Block, BLOCK_TYPES, BLOCKS, BlockType, newBlock, PageDoc, Tone, tx, uid} from '@/lib/website';
import Modal from '../../modal';
import {Choice, FieldInput, FormContext, LText, Plain} from './fields';

function blockSummary(block: Block, locale: string): string {
  for (const key of ['title', 'heading', 'text', 'eyebrow', 'caption']) {
    const value = tx(block[key], locale);
    if (value) return value;
  }
  return '';
}

export default function PageForm({page, onChange, ctx, slug}: {page: PageDoc; onChange: (next: PageDoc) => void; ctx: FormContext; slug: string}) {
  const t = useTranslations();
  const locale = useLocale();
  const [open, setOpen] = useState<string | null>(null);
  const [adding, setAdding] = useState<number | null>(null);
  const [dragging, setDragging] = useState<number | null>(null);
  const [over, setOver] = useState<number | null>(null);
  const [settings, setSettings] = useState(false);
  const blocks = page.blocks;
  const setBlocks = (next: Block[]) => onChange({...page, blocks: next});
  const update = (i: number, block: Block) => setBlocks(blocks.map((b, k) => (k === i ? block : b)));
  const move = (from: number, to: number) => {
    if (to < 0 || to >= blocks.length || from === to) return;
    const next = [...blocks];
    const [b] = next.splice(from, 1);
    next.splice(to, 0, b);
    setBlocks(next);
  };
  const add = (type: BlockType) => {
    const block = newBlock(type);
    const at = type === 'galaxy' ? 0 : adding ?? blocks.length;
    setBlocks([...blocks.slice(0, at), block, ...blocks.slice(at)]);
    setOpen(block.id); setAdding(null);
  };
  const hasGalaxy = blocks.some(b => b.type === 'galaxy');
  const misplaced = blocks.findIndex(b => b.type === 'galaxy' && !b.hidden) > 0 && blocks.filter(b => !b.hidden)[0]?.type !== 'galaxy';

  return <div className="we-page">
    <section className={`we-card we-settings ${settings ? 'open' : ''}`}>
      <button type="button" className="we-card-head" onClick={() => setSettings(s => !s)} aria-expanded={settings}>
        {settings ? <ChevronDown size={16}/> : <ChevronRight size={16}/>}<strong>{t('wePageSettings')}</strong>
        <span className="muted">{tx(page.title, locale)}</span></button>
      {settings && <div className="we-card-body">
        <LText label={t('wePageTitle')} value={page.title} onChange={title => onChange({...page, title})}/>
        <LText label={t('wePageDescription')} value={page.description} onChange={description => onChange({...page, description})} multiline/>
      </div>}
    </section>

    {misplaced && <p className="we-warning"><TriangleAlert size={16}/>{t('weGalaxyFirst')}</p>}
    {!blocks.length && <p className="we-empty">{t('weNoBlocks')}</p>}

    <ol className="we-blocks">{blocks.map((block, i) => {
      const expanded = open === block.id;
      return <li key={block.id} className={`we-card we-block ${expanded ? 'open' : ''} ${block.hidden ? 'is-hidden' : ''} ${over === i && dragging !== null && dragging !== i ? 'drop-target' : ''}`}
        onDragOver={e => {if (dragging !== null) {e.preventDefault(); setOver(i);}}} onDragLeave={() => setOver(o => (o === i ? null : o))}
        onDrop={e => {e.preventDefault(); if (dragging !== null) move(dragging, i); setDragging(null); setOver(null);}}>
        <div className="we-card-head">
          <span className="we-grip" draggable onDragStart={e => {setDragging(i); e.dataTransfer.effectAllowed = 'move'; e.dataTransfer.setData('text/plain', block.id);}}
            onDragEnd={() => {setDragging(null); setOver(null);}} title={t('weDrag')} aria-hidden><GripVertical size={16}/></span>
          <button type="button" className="we-block-title" onClick={() => setOpen(expanded ? null : block.id)} aria-expanded={expanded}>
            <strong>{t(`weBlock_${block.type}`)}</strong><span className="muted">{blockSummary(block, locale)}</span>
            {block.hidden && <span className="tag tag-muted">{t('weBlockHidden')}</span>}
          </button>
          <span className="we-tools">
            <button type="button" className="icon-button small" onClick={() => update(i, {...block, hidden: !block.hidden})} aria-label={t(block.hidden ? 'weShow' : 'weHide')} title={t(block.hidden ? 'weShow' : 'weHide')}>
              {block.hidden ? <EyeOff size={15}/> : <Eye size={15}/>}</button>
            <button type="button" className="icon-button small" disabled={i === 0} onClick={() => move(i, i - 1)} aria-label={t('weMoveUp')}><ArrowUp size={15}/></button>
            <button type="button" className="icon-button small" disabled={i === blocks.length - 1} onClick={() => move(i, i + 1)} aria-label={t('weMoveDown')}><ArrowDown size={15}/></button>
            {block.type !== 'galaxy' && <button type="button" className="icon-button small" aria-label={t('weDuplicate')} title={t('weDuplicate')}
              onClick={() => {const copy = {...structuredClone(block), id: uid()}; setBlocks([...blocks.slice(0, i + 1), copy, ...blocks.slice(i + 1)]); setOpen(copy.id);}}><Copy size={15}/></button>}
            <button type="button" className="icon-button small danger" aria-label={t('weDelete')} title={t('weDelete')}
              onClick={() => {if (window.confirm(t('weDeleteBlockConfirm'))) setBlocks(blocks.filter((_, k) => k !== i));}}><Trash2 size={15}/></button>
          </span>
        </div>
        {expanded && <div className="we-card-body">
          <p className="help-text">{t(`weBlockHint_${block.type}`)}</p>
          {BLOCKS[block.type].fields.map(field => <FieldInput key={field.name} field={field} value={block[field.name]} ctx={ctx}
            onChange={value => update(i, {...block, [field.name]: value})}/>)}
          {BLOCKS[block.type].tones.length > 1 && <Choice label={t('weField_tone')} value={block.tone} options={BLOCKS[block.type].tones}
            onChange={tone => update(i, {...block, tone: tone as Tone})}/>}
          {block.type !== 'galaxy' && <Plain label={t('weField_anchor')} value={block.anchor} maxLength={40} placeholder="faq"
            onChange={anchor => update(i, {...block, anchor: anchor.toLowerCase().replace(/[^a-z0-9_-]/g, '')})}/>}
        </div>}
        <button type="button" className="we-insert" onClick={() => setAdding(i + 1)} aria-label={t('weAddBlockHere')} title={t('weAddBlockHere')}><Plus size={14}/></button>
      </li>;
    })}</ol>
    <button type="button" className="button we-add" onClick={() => setAdding(blocks.length)}><Plus size={16}/>{t('weAddBlock')}</button>
    {slug !== 'home' && hasGalaxy && <p className="help-text">{t('weGalaxyAnyPage')}</p>}

    {adding !== null && <Modal title={t('weAddBlock')} onClose={() => setAdding(null)} wide>
      <div className="we-picker">{BLOCK_TYPES.map(type => {
        const disabled = type === 'galaxy' && hasGalaxy;
        return <button key={type} type="button" className="we-pick" disabled={disabled} onClick={() => add(type)}>
          <strong>{t(`weBlock_${type}`)}</strong><span>{t(`weBlockHint_${type}`)}</span></button>;
      })}</div>
    </Modal>}
  </div>;
}
