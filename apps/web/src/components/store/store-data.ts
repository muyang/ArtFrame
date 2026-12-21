'use client';
/** Data for the buyer website: the frame line-up, the public art showcase, sign-in state and orders. */
import {useEffect, useState} from 'react';
import {ACCOUNT_CHANGED_EVENT, api, AuthStatus, rememberSignedIn, signedInHint} from '@/lib/api';

export type Product = {id: string; name_zh: string; name_en: string; summary_zh: string; summary_en: string; specs_zh: string; specs_en: string;
  price_cents: number; aspect: '16:9' | '4:3' | '3:2' | '1:1'; orientation: 'landscape' | 'portrait'; panels: number;
  finish: 'black' | 'white' | 'walnut' | 'oak'; stock: 'in_stock' | 'preorder' | 'sold_out' | 'concept'; concept: boolean;
  active: boolean; sort: number; updated_at: number};
export type OrderStatus = 'new' | 'confirmed' | 'shipped' | 'delivered' | 'cancelled';
export type Order = {id: string; number: string; product_id: string; product_name_zh: string; product_name_en: string; unit_price_cents: number;
  quantity: number; total_cents: number; contact_name: string; phone: string; address: string; note: string; status: OrderStatus; tracking: string;
  cancelled_by: 'buyer' | 'admin' | null; created_at: number; updated_at: number; confirmed_at: number | null; shipped_at: number | null;
  delivered_at: number | null; cancelled_at: number | null};
export type ShowcaseItem = {id: string; title_zh: string; title_en: string; creator: string; category: string; color: string; width: number; height: number; image: string};

export const ORDER_STEPS: OrderStatus[] = ['new', 'confirmed', 'shipped', 'delivered'];
export const pick = (locale: string, zh: string, en: string) => (locale === 'zh' ? zh : en) || zh || en;

/** "Label: value" lines (either colon) -> pairs; lines without a colon are kept whole. */
export const specLines = (text: string): [string, string][] => text.split('\n').map(line => line.trim()).filter(Boolean).map(line => {
  const at = line.search(/[:：]/);
  return at > 0 ? [line.slice(0, at).trim(), line.slice(at + 1).trim()] : ['', line];
});

export function useAuthStatus(): AuthStatus | null {
  const [status, setStatus] = useState<AuthStatus | null>(null);
  useEffect(() => {
    // Again when the account changes on this page (setting up a frame, ordering one): the re-check stores the same answer, so no loop.
    const check = () => api<AuthStatus>('/api/auth/status').then(next => {setStatus(next); rememberSignedIn(ownsFrames(next));}).catch(() => setStatus(null));
    void check();
    window.addEventListener(ACCOUNT_CHANGED_EVENT, check);
    return () => window.removeEventListener(ACCOUNT_CHANGED_EVENT, check);
  }, []);
  return status;
}

/** Signed in with an account that has My frames (a home). An artist or team account signed in on the console does not count:
 *  for the buyer website that is still "Sign in". */
export const ownsFrames = (status: AuthStatus) => status.authenticated && (status.portals ? status.portals.includes('owner') : true);

/** For the account button: the remembered answer at once, then the session check's. null = not known yet. */
export function useSignedIn(status: AuthStatus | null): boolean | null {
  const [hint, setHint] = useState<boolean | null>(null);
  useEffect(() => setHint(signedInHint()), []);
  return status ? ownsFrames(status) : hint;
}

export function useShowcase(): ShowcaseItem[] | null {
  const [items, setItems] = useState<ShowcaseItem[] | null>(null);
  useEffect(() => {api<{items: ShowcaseItem[]}>('/api/showcase').then(d => setItems(d.items)).catch(() => setItems([]));}, []);
  return items;
}

export function useProducts(): [Product[] | null, boolean] {
  const [items, setItems] = useState<Product[] | null>(null);
  const [failed, setFailed] = useState(false);
  useEffect(() => {api<{items: Product[]}>('/api/store/products').then(d => setItems(d.items)).catch(() => {setItems([]); setFailed(true);});}, []);
  return [items, failed];
}
