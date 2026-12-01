// The language of the page a server component is rendering, for the few shared components that render links
// without a `t` (components/link.tsx). A [lang] page calls setRequestLocale() first thing; React's cache() keeps the
// value for that one render (each page of the static export is its own render). In client components cache() keeps
// nothing, and Link takes the language from the LocaleProvider instead.
import {cache} from 'react';
import type {Locale} from '@/i18n/locales';

const store = cache(() => ({locale: 'en' as Locale}));
export function setRequestLocale(locale: Locale) {
  store().locale = locale;
}
export const requestLocale = (): Locale => store().locale;
