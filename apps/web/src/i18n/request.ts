import {getRequestConfig} from 'next-intl/server';
import {hasLocale} from 'next-intl';
import {routing} from './routing';
import {withLabels} from '@/lib/website';
import {getWebsite} from '@/lib/website-server';

export default getRequestConfig(async ({requestLocale}) => {
  const requested = await requestLocale;
  const locale = hasLocale(routing.locales, requested) ? requested : routing.defaultLocale;
  const messages = (await import(`../../messages/${locale}.json`)).default;
  // The buyer website applies the texts an administrator changed in the website editor ("Words & buttons").
  if (process.env.ARTFRAME_SITE === 'console') return {locale, messages};
  const {site} = await getWebsite();
  return {locale, messages: withLabels(messages, site.labels, locale)};
});
