// The `t` of the page being rendered, for page modules (app/(en)/**/page.tsx, shared with app/[lang]/). A page's
// module-level helpers (seo(), shareLine(), …) call `t` like any other; `pageT` looks up the language of the page
// in progress each time (lib/request-locale: React's cache(), one value per page render), so one module serves every
// language. A page sets its language first thing, in the page function and in generateMetadata: `pageLocale(lang)`.
// Server components only; client components use useT().
import {getT, isLocale, type Locale, type T} from './server';
import {requestLocale, setRequestLocale} from '@/lib/request-locale';

const cur = () => getT(requestLocale());

export const pageT = ((key: string, params?: Parameters<T>[1]) => cur()(key, params)) as T;
Object.defineProperties(pageT, {
  locale: {get: () => cur().locale},
  tag: {get: () => cur().tag},
});
pageT.has = (k) => cur().has(k);
pageT.own = (k) => cur().own(k);
pageT.raw = (k) => cur().raw(k);
pageT.first = (k, p) => cur().first(k, p);
pageT.msg = (m) => cur().msg(m);
pageT.href = (p) => cur().href(p);
pageT.hasPage = (p) => cur().hasPage(p);
pageT.place = (n) => cur().place(n);
pageT.named = (n) => cur().named(n);
pageT.official = (n) => cur().official(n);

/** Set the page's language from its route (`lang` is undefined on English pages) and return it. */
export function pageLocale(lang?: string | null): Locale {
  const l: Locale = isLocale(lang) ? lang : 'en';
  setRequestLocale(l);
  return l;
}
