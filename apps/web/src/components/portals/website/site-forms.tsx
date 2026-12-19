'use client';
/** Site-wide settings in the website editor: theme, header and navigation, footer, top banner, texts, search and sharing. */
import {useMemo, useState} from 'react';
import {useTranslations} from 'next-intl';
import {Search, TriangleAlert} from 'lucide-react';
import {contrast, L, LABEL_GROUPS, NavItem, placeholders, PRESETS, SiteDoc, Theme} from '@/lib/website';
import {MESSAGES} from '@/lib/website-defaults';
import {Choice, FormContext, HrefField, ImageField, ListField, LText, Plain, Toggle} from './fields';

export type SiteSection = 'theme' | 'nav' | 'footer' | 'banner' | 'labels' | 'seo';
export const SITE_SECTIONS: SiteSection[] = ['theme', 'nav', 'footer', 'banner', 'labels', 'seo'];

type Props = {site: SiteDoc; onChange: (next: SiteDoc) => void; ctx: FormContext};

export default function SiteForm({section, ...props}: Props & {section: SiteSection}) {
  switch (section) {
    case 'theme': return <ThemeForm {...props}/>;
    case 'nav': return <NavForm {...props}/>;
    case 'footer': return <FooterForm {...props}/>;
    case 'banner': return <BannerForm {...props}/>;
    case 'labels': return <LabelsForm {...props}/>;
    case 'seo': return <SeoForm {...props}/>;
  }
}

const COLORS = ['background', 'surface', 'ink', 'accent', 'button'] as const;

function ThemeForm({site, onChange}: Props) {
  const t = useTranslations();
  const theme = site.theme;
  const set = (patch: Partial<Theme>) => onChange({...site, theme: {...theme, ...patch, preset: 'preset' in patch ? patch.preset : ''}});
  const ratio = contrast(theme.ink, theme.background);
  return <div className="we-form">
    <div className="we-field"><span className="we-label">{t('wePresets')}</span>
      <div className="we-presets">{Object.entries(PRESETS).map(([name, preset]) =>
        <button key={name} type="button" className={`we-preset ${theme.preset === name ? 'active' : ''}`} onClick={() => set({...preset, preset: name})}>
          <span className="we-swatches">{COLORS.map(c => <i key={c} style={{background: preset[c]}}/>)}</span>{t(`wePreset_${name}`)}</button>)}</div>
    </div>
    <div className="we-field"><span className="we-label">{t('weColors')}</span>
      <div className="we-colors">{COLORS.map(c => <label key={c} className="we-color">
        <input type="color" value={theme[c]} onChange={e => set({[c]: e.target.value})}/>
        <span>{t(`weColor_${c}`)}</span>
        <input className="we-hex" value={theme[c]} maxLength={7} onChange={e => {const v = e.target.value.trim(); if (/^#[0-9a-fA-F]{6}$/.test(v)) set({[c]: v.toLowerCase()});}}/>
      </label>)}</div>
      {ratio < 4.5 && <p className="we-warning"><TriangleAlert size={16}/>{t('weContrastLow', {ratio: ratio.toFixed(1)})}</p>}
    </div>
    <Choice label={t('weHeadingFont')} value={theme.headingFont} options={['serif', 'sans']} onChange={v => set({headingFont: v as Theme['headingFont']})}/>
    <Choice label={t('weBodyFont')} value={theme.bodyFont} options={['sans', 'serif']} onChange={v => set({bodyFont: v as Theme['bodyFont']})}/>
    <Choice label={t('weCorners')} value={theme.radius} options={['square', 'soft', 'round']} onChange={v => set({radius: v as Theme['radius']})} names={o => t(`weRadius_${o}`)}/>
    <p className="help-text">{t('weThemeHomeNote')}</p>
  </div>;
}

function NavItems({label, items, onChange, ctx, max = 8}: {label: string; items: NavItem[]; onChange: (next: NavItem[]) => void; ctx: FormContext; max?: number}) {
  const t = useTranslations();
  return <ListField<NavItem> label={label} items={items} max={max} onChange={onChange} blank={() => ({label: {zh: '新链接', en: 'New link'}, href: '/'})}
    summary={item => [item.label?.zh, item.label?.en].filter(Boolean).join(' / ')}
    render={(item, update) => <>
      <LText label={t('weField_label')} value={item.label} onChange={label => update({...item, label})}/>
      <HrefField label={t('weField_href')} value={item.href} onChange={href => update({...item, href})} ctx={ctx}/>
    </>}/>;
}

function NavForm({site, onChange, ctx}: Props) {
  const t = useTranslations();
  const {brand, nav} = site;
  return <div className="we-form">
    <h3 className="we-subhead">{t('weBrand')}</h3>
    <Plain label={t('weBrandName')} value={brand.name} maxLength={40} onChange={name => onChange({...site, brand: {...brand, name}})}/>
    <Toggle label={t('weBrandDot')} value={brand.dot} onChange={dot => onChange({...site, brand: {...brand, dot}})}/>
    <ImageField label={t('weBrandLogo')} value={brand.image} onChange={image => onChange({...site, brand: {...brand, image}})} ctx={ctx}/>
    <LText label={t('weTagline')} value={brand.tagline} onChange={tagline => onChange({...site, brand: {...brand, tagline}})}/>
    <h3 className="we-subhead">{t('weNavItems')}</h3>
    <NavItems label={t('weNavItemsHint')} items={nav.items} onChange={items => onChange({...site, nav: {...nav, items}})} ctx={ctx}/>
    <h3 className="we-subhead">{t('weAccountButton')}</h3>
    <p className="help-text">{t('weAccountHint')}</p>
    <LText label={t('weAccountSignedOut')} value={nav.account.signedOut} onChange={signedOut => onChange({...site, nav: {...nav, account: {...nav.account, signedOut}}})}/>
    <LText label={t('weAccountSignedIn')} value={nav.account.signedIn} onChange={signedIn => onChange({...site, nav: {...nav, account: {...nav.account, signedIn}}})}/>
    <Toggle label={t('weLanguageSwitch')} value={nav.language} onChange={language => onChange({...site, nav: {...nav, language}})}/>
  </div>;
}

function FooterForm({site, onChange, ctx}: Props) {
  const t = useTranslations();
  const footer = site.footer;
  type Column = SiteDoc['footer']['columns'][number];
  return <div className="we-form">
    <ListField<Column> label={t('weFooterColumns')} items={footer.columns} max={5} onChange={columns => onChange({...site, footer: {...footer, columns}})}
      blank={() => ({title: {zh: '栏目', en: 'Column'}, links: []})} summary={c => [c.title?.zh, c.title?.en].filter(Boolean).join(' / ')}
      render={(column, update) => <>
        <LText label={t('weColumnTitle')} value={column.title} onChange={title => update({...column, title})}/>
        <NavItems label={t('weLinks')} items={column.links} onChange={links => update({...column, links})} ctx={ctx} max={10}/>
      </>}/>
    <Toggle label={t('weShowEmail')} value={footer.showEmail} onChange={showEmail => onChange({...site, footer: {...footer, showEmail}})}/>
    <LText label={t('weFooterNote')} value={footer.note} onChange={note => onChange({...site, footer: {...footer, note}})}/>
  </div>;
}

function BannerForm({site, onChange, ctx}: Props) {
  const t = useTranslations();
  const banner = site.banner;
  const set = (patch: Partial<SiteDoc['banner']>) => onChange({...site, banner: {...banner, ...patch}});
  return <div className="we-form">
    <Toggle label={t('weBannerOn')} value={banner.enabled} onChange={enabled => set({enabled})}/>
    <LText label={t('weBannerText')} value={banner.text} onChange={text => set({text})}/>
    <HrefField label={t('weField_href')} value={banner.href} onChange={href => set({href})} ctx={ctx}/>
    <Choice label={t('weBannerTone')} value={banner.tone} options={['accent', 'dark', 'soft']} onChange={tone => set({tone: tone as SiteDoc['banner']['tone']})}/>
  </div>;
}

function LabelsForm({site, onChange}: Props) {
  const t = useTranslations();
  const [query, setQuery] = useState('');
  const labels = site.labels;
  const set = (key: string, value: L) => {
    const next = {...labels};
    if (value.zh?.trim() || value.en?.trim()) next[key] = value; else delete next[key];
    onChange({...site, labels: next});
  };
  const q = query.trim().toLowerCase();
  const groups = useMemo(() => LABEL_GROUPS.map(g => ({...g, keys: g.keys.filter(k => MESSAGES.en[k] !== undefined && (!q
    || [MESSAGES.zh[k], MESSAGES.en[k], labels[k]?.zh, labels[k]?.en].some(v => v?.toLowerCase().includes(q))))})).filter(g => g.keys.length), [q, labels]);
  const changed = Object.keys(labels).length;
  return <div className="we-form">
    <p className="help-text">{t('weLabelsHint')}</p>
    <label className="search we-search"><Search size={16}/><input value={query} onChange={e => setQuery(e.target.value)} placeholder={t('weLabelsSearch')}/></label>
    {changed > 0 && <p className="muted">{t('weLabelsChanged', {count: changed})}</p>}
    {groups.map(g => <section key={g.group} className="we-labels">
      <h3 className="we-subhead">{t(`weLabelGroup_${g.group}`)}</h3>
      {g.keys.map(key => {
        const value = labels[key] || {};
        const bad = (['zh', 'en'] as const).filter(lang => value[lang]?.trim() && placeholders(value[lang]!) !== placeholders(MESSAGES[lang][key]));
        return <div key={key} className={`we-label-row ${labels[key] ? 'changed' : ''}`}>
          <span className="we-label-original">{MESSAGES.zh[key]}<small>{MESSAGES.en[key]}</small></span>
          <div className="we-pair">{(['zh', 'en'] as const).map(lang => <label key={lang} className="we-lang"><span>{t(`weLang_${lang}`)}</span>
            <input value={value[lang] || ''} placeholder={MESSAGES[lang][key]} maxLength={2000} onChange={e => set(key, {...value, [lang]: e.target.value})}/></label>)}</div>
          {bad.length > 0 && <span className="form-error">{t('weLabelPlaceholderWarn', {list: placeholders(MESSAGES.en[key])})}</span>}
        </div>;
      })}
    </section>)}
  </div>;
}

function SeoForm({site, onChange}: Props) {
  const t = useTranslations();
  const seo = site.seo;
  return <div className="we-form">
    <LText label={t('weSeoTitle')} value={seo.title} onChange={title => onChange({...site, seo: {...seo, title}})}/>
    <LText label={t('weSeoDescription')} value={seo.description} onChange={description => onChange({...site, seo: {...seo, description}})} multiline/>
    <p className="help-text">{t('weSeoHint')}</p>
  </div>;
}
