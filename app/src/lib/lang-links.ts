// The language switcher's entries for a page (server components): every language of the build, in its own script,
// pointing at this page in that language when the language has it, else at that language's nearest hub (a corridor
// -> its highways hub, a metro line -> the metro hub, anything else -> the home page). Long-tail pages (projects, rail
// projects, state and city roads) and the builder pages are not copied per language (IN_PAGE): their entries
// re-render the page in place. A build with every page in every language (SITE_HOSTING=server, our own server) has
// copies of those too, and their entries are plain links like any other page's.
import {LOCALES, LOCALE_INFO, MULTI, IN_PAGE, localePath, type Locale} from '@/i18n';
import {pageLocales} from '@/i18n/server';
import {pageT} from '@/i18n/page';

export type LangLink = {locale: Locale; name: string; tag: string; /** null: re-render this page in place */ href: string | null; /** the same page (false: the language's hub instead) */ exact: boolean};
/** What a page tells the frame about itself: its English path and the switcher's entries. */
export type Here = {path: string; langs: LangLink[]};

const HUB: Record<string, string> = {c: '/highways/', highways: '/highways/', m: '/metro/', metro: '/metro/', rail: '/rail/', tenders: '/tenders/', state: '/state/', agency: '/agencies/', agencies: '/agencies/'};

export function here(path: string): Here {
  if (!MULTI) return {path, langs: []};
  const has = new Set<Locale>(pageLocales(path));
  // re-rendered in place only while no other language has a copy of its own (on Cloudflare Pages: none has)
  const inPage = IN_PAGE.test(path) && has.size === 1;
  const hub = HUB[path.split('/')[1] ?? ''] ?? '/';
  const langs = LOCALES.map((l): LangLink => {
    const info = LOCALE_INFO[l];
    if (inPage) return {locale: l, name: info.name, tag: info.tag, href: null, exact: true};
    const exact = has.has(l);
    return {locale: l, name: info.name, tag: info.tag, href: localePath(l, exact ? path : hub), exact};
  });
  return {path, langs};
}

/** The current page's language (for components that want it without a `t`). */
export const hereLocale = () => pageT.locale;
