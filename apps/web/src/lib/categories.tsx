'use client';
/**
 * Artwork categories. They used to be a fixed list named in the message files; administrators now edit them (Art
 * management > Categories), so names come from the API. Until the list has loaded, and for the built-in keys if it
 * cannot be loaded, the message files still name them.
 */
import {useSyncExternalStore} from 'react';
import {useLocale, useTranslations} from 'next-intl';
import {api} from './api';

export type Category = {key: string; name_zh: string; name_en: string; active: boolean; sort?: number; works?: number};
const BUILT_IN = ['avant_garde', 'illustration', 'photography', 'guofeng', 'kids_doodle', 'antiques', 'motion'];
let cache: Category[] | null = null, pending: Promise<void> | null = null;
const listeners = new Set<() => void>();
const subscribe = (listener: () => void) => {listeners.add(listener); return () => {listeners.delete(listener);};};

/** Replace the list (after an administrator's edit) or load it again. */
export function setCategories(items?: Category[]) {
  if (items) {cache = items; listeners.forEach(l => l()); return Promise.resolve();}
  pending = api<{items: Category[]}>('/api/categories').then(data => {cache = data.items; listeners.forEach(l => l());}).catch(() => {}).finally(() => {pending = null;});
  return pending;
}

export function useCategories() {
  const t = useTranslations();
  const locale = useLocale();
  const list = useSyncExternalStore(subscribe, () => cache, () => null);
  if (!cache && !pending && typeof window !== 'undefined') void setCategories();
  const known = list ? new Map(list.map(c => [c.key, c])) : null;
  /** The name of a category in the reader's language ('all' is the "everything" filter). */
  const name = (key: string) => {
    if (key === 'all') return t('all');
    const found = known?.get(key);
    return found ? (locale === 'zh' ? found.name_zh : found.name_en) : t.has(key) ? t(key) : key;
  };
  /** Categories on offer when uploading or filtering, in order. */
  const keys = list ? list.filter(c => c.active).map(c => c.key) : BUILT_IN;
  return {keys, name, loaded: Boolean(list)};
}

export function CategoryName({k}: {k: string}) {
  return <>{useCategories().name(k)}</>;
}

/** `<option>`s for a category select. `keep` is the current value: offered even when its category is hidden now. */
export function CategoryOptions({keep}: {keep?: string}) {
  const {keys, name} = useCategories();
  const all = keep && !keys.includes(keep) ? [...keys, keep] : keys;
  return <>{all.map(key => <option key={key} value={key}>{name(key)}</option>)}</>;
}
