'use client';
/** Campaign links (?ref=code): remember the code for later sign-ups and orders, and count the visit once per browser session. */
import {useEffect} from 'react';
import {api, REF_PATTERN, rememberRef} from '@/lib/api';

export default function RefCapture() {
  useEffect(() => {
    const code = (new URLSearchParams(window.location.search).get('ref') || '').toLowerCase();
    if (!REF_PATTERN.test(code)) return;
    rememberRef(code);
    try {
      if (window.sessionStorage.getItem('artframe.ref.seen') === code) return;
      window.sessionStorage.setItem('artframe.ref.seen', code);
    } catch {/* private mode: count it anyway */}
    api('/api/track/visit', {code}).catch(() => undefined);
  }, []);
  return null;
}
