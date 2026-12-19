import {getLocale, getTranslations} from 'next-intl/server';

/** Not-found page in the gallery style: an empty frame on the wall and the way back. */
export default async function NotFound() {
  const [t, locale] = await Promise.all([getTranslations(), getLocale()]);
  return <main className="lost-page">
    <div className="g-frame g-frame-oak lost-frame" aria-hidden="true"><div className="g-mat"><span>404</span></div></div>
    <h1>{t('notFoundTitle')}</h1>
    <p>{t('notFoundBody')}</p>
    <a className="button primary" href={`/${locale}`}>{t('notFoundHome')}</a>
  </main>;
}
