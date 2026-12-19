'use client';

import {useCallback, useEffect, useReducer, useRef, useState} from 'react';
import {useLocale, useTranslations} from 'next-intl';
import {Download, FolderOpen, ImagePlus, Plus, Redo2, RotateCcw, Save, Send, Undo2} from 'lucide-react';
import {api, apiFetch, ApiError, type Artwork, type Device, errorKey, mediaCrossOrigin, mediaUrl, uploadArtwork, CSRF_HEADERS} from '@/lib/api';
import {CategoryOptions} from '@/lib/categories';
import {appearance, type Design, type Layout, newDesign, type Project, renderDesign, studioSizes} from '@/lib/studio';
import StudioAI from './studio-ai-panel';

type Props = {artworks: Artwork[]; devices: Device[]; initialArtwork?: Artwork; onSaved: (art: Artwork) => void;
  onNotice: (key: string) => void; onRefresh: () => void; onDirty: (dirty: boolean) => void};
type History = {design: Design; past: Design[]; future: Design[]};
type Action = {type: 'undo' | 'redo'} | {type: 'load'; design: Design} | {type: 'change'; fields: Partial<Design>};
function historyReducer(state: History, action: Action): History {
  if (action.type === 'load') return {design: action.design, past: [], future: []};
  if (action.type === 'undo') {
    const design = state.past.at(-1);
    return design ? {design, past: state.past.slice(0, -1), future: [state.design, ...state.future]} : state;
  }
  if (action.type === 'redo') {
    const [design, ...future] = state.future;
    return design ? {design, past: [...state.past, state.design], future} : state;
  }
  if (action.type !== 'change') return state;
  const design = {...state.design, ...action.fields};
  if (JSON.stringify(design) === JSON.stringify(state.design)) return state;
  return {design, past: [...state.past.slice(-99), state.design], future: []};
}
const sliders = [
  {key: 'brightness', label: 'brightness', min: 40, max: 160, unit: '%'},
  {key: 'contrast', label: 'contrast', min: 40, max: 160, unit: '%'},
  {key: 'saturation', label: 'saturation', min: 0, max: 180, unit: '%'},
  {key: 'zoom', label: 'studioZoom', min: 100, max: 200, unit: '%'},
  {key: 'crop', label: 'cropPosition', min: -100, max: 100, unit: ''},
  {key: 'crop_y', label: 'studioVerticalCrop', min: -100, max: 100, unit: ''},
] as const;

export default function StudioPanel({artworks: allArtworks, devices, initialArtwork, onSaved, onNotice, onRefresh, onDirty}: Props) {
  const t = useTranslations(), locale = useLocale();
  const artworks = allArtworks.filter(art => art.media_type !== 'video');
  const firstSource = initialArtwork?.image_url ?? null;
  const initialName = initialArtwork ? (locale === 'zh' ? initialArtwork.title_zh : initialArtwork.title_en) : '';
  const [history, dispatch] = useReducer(historyReducer, {design: newDesign(firstSource), past: [], future: []});
  const {design} = history;
  const [name, setName] = useState(initialName);
  const [projects, setProjects] = useState<Project[]>([]);
  const [project, setProject] = useState<Project | null>(null);
  const [baseline, setBaseline] = useState(() => JSON.stringify([initialName, newDesign(firstSource)]));
  const [density, setDensity] = useState(1);
  const [target, setTarget] = useState('');
  const [confirmed, setConfirmed] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [loadError, setLoadError] = useState(false);
  const [bitmap, setBitmap] = useState<{source: string; image: HTMLImageElement} | null>(null);
  const canvas = useRef<HTMLCanvasElement>(null);
  const input = useRef<HTMLInputElement>(null);
  const [width, height] = studioSizes[design.layout];
  const signature = JSON.stringify([name, design]);
  const dirty = baseline !== signature;
  const ready = !!bitmap && bitmap.source === design.source;

  const listProjects = useCallback(async () => {
    try {setProjects(await api<Project[]>('/api/studio/projects'));}
    catch (err) {setError(errorKey(err));}
  }, []);
  useEffect(() => {void listProjects();}, [listProjects]);
  useEffect(() => {onDirty(dirty); return () => onDirty(false);}, [dirty, onDirty]);
  useEffect(() => {
    let active = true;
    const source = design.source;
    setConfirmed(false);
    setLoadError(false);
    if (!source) {setBitmap(null); return;}
    const image = new Image();
    const crossOrigin = mediaCrossOrigin();
    if (crossOrigin && !source.startsWith('blob:') && !source.startsWith('data:')) image.crossOrigin = crossOrigin;
    image.onload = () => {if (active) setBitmap({source, image});};
    image.onerror = () => {if (active) setLoadError(true);};
    image.src = mediaUrl(source) || source;
    return () => {active = false;};
  }, [design.source]);
  useEffect(() => {
    let active = true;
    if (ready) void document.fonts.ready.then(() => {
      if (active && canvas.current) renderDesign(canvas.current, bitmap.image, design);
    });
    return () => {active = false;};
  }, [bitmap, design, ready]);
  useEffect(() => {
    function keyboard(event: KeyboardEvent) {
      if (!(event.ctrlKey || event.metaKey) || event.key.toLowerCase() !== 'z' ||
        event.target instanceof HTMLElement && (event.target.isContentEditable || ['INPUT', 'TEXTAREA', 'SELECT'].includes(event.target.tagName))) return;
      event.preventDefault();
      dispatch({type: event.shiftKey ? 'redo' : 'undo'});
    }
    window.addEventListener('keydown', keyboard);
    return () => window.removeEventListener('keydown', keyboard);
  }, []);

  function change(fields: Partial<Design>) {dispatch({type: 'change', fields});}
  function openProject(next: Project | null) {
    if (dirty && !window.confirm(t('discardChanges'))) return;
    const nextDesign = next?.document || newDesign();
    const nextName = next?.name || '';
    setProject(next);
    setName(nextName);
    setBaseline(JSON.stringify([nextName, nextDesign]));
    setConfirmed(false);
    setError('');
    dispatch({type: 'load', design: nextDesign});
  }

  async function saveProject() {
    setBusy(true);
    setError('');
    const title = name.trim();
    try {
      const saved = project
        ? await api<Project>(`/api/studio/projects/${project.id}`, {name: title, document: design, version: project.version}, 'PUT')
        : await api<Project>('/api/studio/projects', {name: title, document: design});
      setProject(saved);
      setName(title);
      setBaseline(JSON.stringify([title, design]));
      await listProjects();
      onNotice('studioProjectSaved');
    } catch (err) {
      setError(errorKey(err));
      if (err instanceof ApiError && err.status === 409) await listProjects();
    } finally {setBusy(false);}
  }

  async function chooseFile(file: File | undefined) {
    if (!file) return;
    if (!['image/jpeg', 'image/png', 'image/webp'].includes(file.type)) {setError('unsupported_image'); return;}
    if (file.size > 8 * 1024 * 1024) {setError('image_too_large'); return;}
    setBusy(true);
    setError('');
    try {
      const response = await apiFetch('/api/studio/media', {method: 'POST', headers: {'Content-Type': file.type, ...CSRF_HEADERS}, body: file});
      const result = await response.json();
      if (!response.ok) throw new Error(typeof result.detail === 'string' ? result.detail : 'requestError');
      change({source: result.url});
      if (!name.trim()) setName(file.name.replace(/\.[^.]+$/, '').slice(0, 120));
    } catch (err) {setError(errorKey(err));}
    finally {setBusy(false);}
  }

  async function exportImage(type: 'image/png' | 'image/jpeg') {
    if (!bitmap || !ready) throw new Error('export_failed');
    await document.fonts.ready;
    const output = document.createElement('canvas');
    renderDesign(output, bitmap.image, design, density);
    return new Promise<Blob>((resolve, reject) => output.toBlob(value => value ? resolve(value) : reject(new Error('export_failed')), type, 0.9));
  }

  async function download() {
    try {
      const url = URL.createObjectURL(await exportImage('image/png'));
      const link = document.createElement('a');
      link.href = url;
      link.download = (name.trim() || 'artframe-creation') + '.png';
      link.click();
      window.setTimeout(() => URL.revokeObjectURL(url), 1000);
    } catch (err) {setError(errorKey(err));}
  }

  async function publish(push: boolean) {
    if (busy || !ready || !confirmed || !name.trim()) return;
    setBusy(true);
    setError('');
    try {
      const art = await uploadArtwork(await exportImage('image/jpeg'), {title_zh: name.trim(), title_en: name.trim(),
        category: design.category, creator: t('myCreation'), rights_confirmed: 'true', source: 'editor'});
      onSaved(art);
      if (push && target) {
        try {
          const result = await api<{status: string}>('/api/devices/push', {device_id: target, artwork_id: art.id, matte_style: 'none'});
          onNotice(result.status);
          onRefresh();
        } catch {setError('savedButPushFailed');}
      } else onNotice('creationSaved');
    } catch (err) {setError(errorKey(err));}
    finally {setBusy(false);}
  }

  const sourceInLibrary = artworks.some(art => art.image_url === design.source);
  return <div className="studio-phase-two">
    <section className="studio-project-bar" aria-label={t('studioProjects')}>
      <div className="field-grid"><label>{t('studioProjects')}<select disabled={busy} value={project?.id || ''} onChange={e => openProject(projects.find(item => item.id === e.target.value) || null)}>
        <option value="">{t('studioUnsavedProject')}</option>{projects.map(item => <option value={item.id} key={item.id}>{item.name}</option>)}
      </select></label></div>
      <div className="field-grid"><label>{t('artworkTitle')}<input value={name} disabled={busy} onChange={e => setName(e.target.value)} maxLength={120} placeholder={t('studioNamePlaceholder')}/></label></div>
      <div className="studio-project-actions">
        <button className="button" disabled={busy} onClick={() => openProject(null)}><Plus size={16}/>{t('studioNewProject')}</button>
        <button className="button" disabled={busy || !project} onClick={() => {
          const latest = projects.find(item => item.id === project?.id);
          if (latest) openProject(latest);
        }}><FolderOpen size={16}/>{t('studioReopenProject')}</button>
        <button className="button primary" disabled={busy || !name.trim()} onClick={() => void saveProject()}><Save size={16}/>{t('studioSaveProject')}</button>
      </div>
      <span role="status" className="help-text">{dirty ? t('unsavedChanges') : project ? t('studioProjectVersion', {version: project.version}) : ''}</span>
    </section>
    {error && <p className="form-error studio-main-error" role="alert">{t(t.has(error) ? error : 'requestError')}</p>}
    <div className="studio-workspace">
      <section className="studio-preview-panel">
        <div className="section-heading"><div><h2>{t('livePreview')}</h2><p>{width} × {height} px</p></div>
          <div className="studio-history-controls">
            <button className="button small" aria-label={t('studioUndo')} title={t('studioUndo')} disabled={!history.past.length} onClick={() => dispatch({type: 'undo'})}><Undo2 size={17}/></button>
            <button className="button small" aria-label={t('studioRedo')} title={t('studioRedo')} disabled={!history.future.length} onClick={() => dispatch({type: 'redo'})}><Redo2 size={17}/></button>
            <button className="button small" onClick={() => change(appearance)}><RotateCcw size={15}/>{t('reset')}</button>
          </div>
        </div>
        <div className={`studio-canvas-stage ${design.layout}`}><canvas ref={canvas} aria-label={t('creationPreview')} style={{aspectRatio: `${width}/${height}`, visibility: ready ? 'visible' : 'hidden'}}/>
          {!ready && <div className="canvas-empty"><ImagePlus size={40}/><p>{t(loadError ? 'image_load_failed' : design.source ? 'loading' : 'studioChooseImage')}</p>
            <button className="button" disabled={busy} onClick={() => input.current?.click()}>{t('chooseLocalImage')}</button>
          </div>}
        </div>
        <div className="studio-format-note"><label className="field-label">{t('studioExportSize')}<select value={density} onChange={e => setDensity(Number(e.target.value))}>
          {[1, 2].map(scale => <option value={scale} key={scale}>{width * scale} × {height * scale}</option>)}
        </select></label><button className="button small" disabled={!ready} onClick={() => void download()}><Download size={16}/>{t('exportPng')}</button></div>
      </section>
      <section className="studio-controls">
        <div className="control-section"><h3>{t('sourceImage')}</h3>
          <label className="field-label">{t('fromLibrary')}<select value={sourceInLibrary ? design.source || '' : ''} onChange={e => e.target.value && change({source: e.target.value})}>
            <option value="">{t(design.source && !sourceInLibrary ? 'studioProjectImage' : 'chooseArtwork')}</option>
            {artworks.map(art => <option key={art.id} value={art.image_url}>{locale === 'zh' ? art.title_zh : art.title_en}</option>)}
          </select></label>
          <button className="button full-width" disabled={busy} onClick={() => input.current?.click()}><ImagePlus size={16}/>{t('chooseLocalImage')}</button>
          <input ref={input} type="file" accept="image/jpeg,image/png,image/webp" className="visually-hidden" onChange={e => {const file = e.target.files?.[0]; e.target.value = ''; void chooseFile(file);}}/>
        </div>
        <div className="control-section"><h3>{t('canvasTemplate')}</h3>
          <div className="segmented">{(Object.keys(studioSizes) as Layout[]).map(layout => <button className={design.layout === layout ? 'selected' : ''} aria-pressed={design.layout === layout} key={layout} onClick={() => change({layout})}>{t(layout)}</button>)}</div>
          <div className="template-options">{(['gallery', 'caption', 'fullBleed'] as const).map(template => <button className={design.template === template ? 'selected' : ''} aria-pressed={design.template === template} key={template} onClick={() => change({template})}><span className={`template-mini ${template}`}/>{t(template)}</button>)}</div>
          <label className="color-field">{t('matColor')}<input type="color" value={design.background} onChange={e => change({background: e.target.value})}/></label>
        </div>
        <div className="control-section"><h3>{t('imageAdjustments')}</h3>{sliders.map(({key, label, min, max, unit}) => <label className="range-field" key={key}>
          <span>{t(label)}<output>{design[key]}{unit}</output></span><input type="range" min={min} max={max} value={design[key]} onChange={e => change({[key]: Number(e.target.value)})}/>
        </label>)}</div>
        <div className="control-section field-grid"><h3>{t('textOverlay')}</h3>
          <label>{t('headline')}<input maxLength={60} value={design.headline} onChange={e => change({headline: e.target.value})}/></label>
          <label>{t('subtitle')}<input maxLength={100} value={design.subtitle} onChange={e => change({subtitle: e.target.value})}/></label>
          <label>{t('studioAlignment')}<select value={design.alignment} onChange={e => change({alignment: e.target.value as Design['alignment']})}>
            {['left', 'center', 'right'].map(alignment => <option key={alignment} value={alignment}>{t(`studioAlign_${alignment}`)}</option>)}
          </select></label>
          <label className="checkbox-label"><input type="checkbox" checked={design.show_headline} onChange={e => change({show_headline: e.target.checked})}/><span>{t('studioShowHeadline')}</span></label>
          <label className="checkbox-label"><input type="checkbox" checked={design.show_subtitle} onChange={e => change({show_subtitle: e.target.checked})}/><span>{t('studioShowSubtitle')}</span></label>
        </div>
        <StudioAI source={design.source} layout={design.layout} onApply={(source, layout) => {setConfirmed(false); change({source, layout});}}/>
        <div className="control-section field-grid"><h3>{t('saveCreation')}</h3>
          <label>{t('filter')}<select value={design.category} onChange={e => change({category: e.target.value})}><CategoryOptions keep={design.category}/></select></label>
          <label className="checkbox-label"><input type="checkbox" checked={confirmed} onChange={e => setConfirmed(e.target.checked)}/><span>{t('rightsConfirmation')}</span></label>
          <button className="button" disabled={busy || !ready || !confirmed || !name.trim()} onClick={() => void publish(false)}><Save size={16}/>{t('saveToLibrary')}</button>
          <label>{t('selectFrame')}<select value={target} onChange={e => setTarget(e.target.value)}><option value="">{t('chooseFrame')}</option>
            {devices.filter(device => device.is_bound).map(device => <option key={device.id} value={device.id}>{device.name} · {t(device.is_online ? 'online' : 'offline')}</option>)}
          </select></label>
          <button className="button primary" disabled={busy || !ready || !confirmed || !name.trim() || !target} onClick={() => void publish(true)}><Send size={16}/>{t('saveAndPush')}</button>
        </div>
      </section>
    </div>
  </div>;
}
