'use client';
import {useTranslations} from 'next-intl';

/** Shown when a page fails to render; offers a retry instead of a blank screen. */
export default function ErrorPage({reset}: {error: Error; reset: () => void}) {
  const t = useTranslations();
  return <main className="lost-page">
    <h1>{t('errorTitle')}</h1>
    <p>{t('errorBody')}</p>
    <button className="button primary" onClick={reset}>{t('retry')}</button>
  </main>;
}
