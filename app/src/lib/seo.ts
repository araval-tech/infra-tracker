// Search-engine metadata shared by every page type (docs/seo.md): a title that fits a results line, a description
// built only from facts the page shows, one canonical URL, Open Graph / Twitter cards and truthful JSON-LD.
// Build-time only (server components). Every helper works in the language of the page being rendered (pageT,
// src/i18n/page.ts): a translated page's canonical is its own address, and a page that exists in more than one
// language lists every version (hreflang, x-default = English); long-tail pages (rendered in the browser in another
// language, same address) list none.
import type {Metadata} from 'next';
import {pageT as t} from '@/i18n/page';
import {pageLocales, EVERY_PAGE, namesIn} from '@/i18n/server';
import {LOCALE_INFO, LOCALES, OTHER_LOCALES, MULTI, localePath, type Locale, type DataNames} from '@/i18n';
import {SITE_URL} from './paths';
import {getSeo, getOg} from './data';
import {requestLocale, setRequestLocale} from './request-locale';

const BRAND = t('site.name');
const SEP = ' · ';
export const TITLE_MAX = 60;
export const TITLE_HARD = 70;
export const DESC_MAX = 155;
const INDIC = /[\u0900-\u0DFF]/;

/** Cut at a word, with an ellipsis. */
export function clip(s: string, max: number): string {
  if (s.length <= max) return s;
  const cut = s.slice(0, max - 1);
  const sp = cut.lastIndexOf(' ');
  return (sp > max * 0.6 ? cut.slice(0, sp) : cut).replace(/[\s,;:·–(।-]+$/, '') + '…';
}

type Maybe = string | null | false | undefined;

/**
 * The richest candidate that fits a results line (60 characters); failing that the last one, which callers keep short
 * (`shortName`, `distinctName`). `text` is the title without the site name.
 */
export function fitTitle(candidates: Maybe[]): {title: Metadata['title']; text: string} {
  const list = candidates.filter((x): x is string => !!x);
  // the richest candidate that fits on its own; the site name follows when the whole stays near a results line
  // (cut off there it costs nothing, and the search engine shows the site's name beside the result anyway)
  let text = list.find((x) => x.length <= TITLE_MAX) ?? clip(list[list.length - 1], TITLE_HARD + 20);
  // a page in another language: a title in its words, not the bare English name its English page also has (the two
  // would share one title); a little longer is better than the same
  if (t.locale !== 'en' && !INDIC.test(text)) {
    const own = list.filter((x) => INDIC.test(x));
    if (own.length) text = own.find((x) => x.length <= TITLE_HARD) ?? clip(own[0], TITLE_HARD + 20);
  }
  return text.length + SEP.length + BRAND.length <= TITLE_HARD ? {title: text, text} : {title: {absolute: text}, text};
}

/** The document title `fitTitle` makes, as the browser shows it: with the site's name after it (the layouts' title
 *  template, in the page's language: app/[lang]/layout.l10n.tsx) unless it is a whole title already. */
export function docTitle(candidates: Maybe[]): string {
  const {title} = fitTitle(candidates);
  return typeof title === 'string' ? `${title}${SEP}${t('site.name')}` : (title as {absolute: string}).absolute;
}

/** A page without copies per language (IN_PAGE: the long-tail and builder pages): its title in every other language
 *  of the build, made the way a translated page makes its own, for the in-page language choice to show
 *  (components/lang/long-tail.tsx). `titles` is the page's own candidate list, called once per language with the
 *  page's helpers in that language. */
export function inPageTitles(titles: () => Maybe[]): Partial<Record<Locale, string>> {
  // a build with every page in every language re-renders nothing in place (the page has its own copies)
  if (!MULTI || EVERY_PAGE) return {};
  const was = requestLocale();
  const out: Partial<Record<Locale, string>> = {};
  try {
    for (const l of OTHER_LOCALES) {
      setRequestLocale(l);
      out[l] = docTitle(titles());
    }
  } finally {
    setRequestLocale(was);
  }
  return out;
}

/** The names of data a page re-rendered in place shows, in each other language of the build (data contract 2.36):
 *  the few its model holds, so the browser needs no names file to switch (components/lang/long-tail.tsx). */
export function inPageNames(model: unknown): Partial<Record<Locale, DataNames>> {
  if (!MULTI || EVERY_PAGE) return {};
  const out: Partial<Record<Locale, DataNames>> = {};
  for (const l of OTHER_LOCALES) {
    const n = namesIn(l, model);
    if (n) out[l] = n;
  }
  return out;
}

/** The lead sentence, then as many of the others (in order) as fit in a description. */
export function describe(lead: string, more: Maybe[] = []): string {
  let out = clip(lead, DESC_MAX);
  for (const m of more) if (m && out.length + 1 + m.length <= DESC_MAX) out += ' ' + m;
  return out;
}

/** A fixed description from the strings: as written in English (each fits); cut at a word in a language whose
 *  translation runs longer than a results snippet. */
export const fixedDesc = (s: string) => (t.locale === 'en' ? s : clip(s, DESC_MAX));

/** A name that ends a clause: no trailing full stop to double up; the language's own stop (`list.stop`: "।" in Hindi). */
export const sentence = (s: string) => (/[.!?…।]$/.test(s) ? s : s + t('list.stop'));

/** "a, b and c" for a title's list of what the page gives (the language's own comma: `list.comma`). */
export const facets = (keys: Maybe[]) => keys.filter((k): k is string => !!k).map((k) => t('seo.facet.' + k)).join(t('list.comma'));

/** The few words that tell apart records sharing one name ("… · Package I (Sagar, Madhya Pradesh)"). */
export const distinctName = (kind: 'p' | 'r' | 's', id: string, name: string) => {
  const d = getSeo().distinct[`${kind}/${id}`];
  // a long name is cut first, so the tail that tells it apart always survives in the title
  if (!d) return shortName(name);
  const room = TITLE_HARD - d.length - 3;
  const dot = name.lastIndexOf(' · ');
  // "Long Corridor Name · Package 1 (code)": shorten the corridor's name, keep the package and the code
  if (name.length > room && dot > 0 && name.length - dot < room - 12) return `${clip(name.slice(0, dot), room - (name.length - dot))}${name.slice(dot)} (${d})`;
  return `${name.length > Math.min(TITLE_MAX, room) ? clip(name, Math.min(TITLE_MAX + 4 - d.length - 3, room)) : name} (${d})`;
};
/** A name for the end of the candidate list: long official names are cut at a word. */
export const shortName = (name: string) => clip(name, TITLE_MAX + 5);

export const absUrl = (path: string) => SITE_URL + path;
/** lastmod of a page; a translated page shares its English page's (the facts are the same). */
export const lastmod = (path: string): string | null => getSeo().lastmod[path] ?? null;

/** The languages a page exists in, as hreflang alternates: {"en-IN": "/c/x/", "hi-IN": "/hi/c/x/", "x-default": "/c/x/"}.
 *  Only for a page with a translated copy (full pages); none for a page in English alone or a long-tail page. */
export function hreflang(path: string): Record<string, string> | null {
  if (!MULTI) return null;
  const ls = pageLocales(path);
  if (ls.length < 2) return null;
  const out: Record<string, string> = {};
  for (const l of ls) out[LOCALE_INFO[l].tag] = localePath(l, path);
  out['x-default'] = path;
  return out;
}

const ogCards = new Map<Locale, Set<string>>();
/** A share card in the page's language: og/<name>.<lang>.png where scripts/og-images.mjs made one (a page that language
 *  has, whose name has its checked translation: .data/og.json), else the English card `image` names. */
export function ogImage(image: string, locale: Locale = t.locale): string {
  const m = /^og\/([^/]+)\.png$/.exec(image);
  if (locale === 'en' || !m) return image;
  let made = ogCards.get(locale);
  if (!made) ogCards.set(locale, (made = new Set(getOg().langs[locale] ?? [])));
  return made.has(m[1]) ? `og/${m[1]}.${locale}.png` : image;
}

/** Everything a page's <head> needs. `path` is the page's one English address, with its trailing slash; a page in
 *  another language is at /<lang>/ + path. */
export function pageMeta({titles, description, path, image = 'og/home.png', type = 'website', noindex = false}: {titles: Maybe[]; description: string; path: string; image?: string; type?: 'website' | 'article'; /** a page too thin to be worth a search result: kept for readers, left out of search engines and the sitemap */ noindex?: boolean}): Metadata {
  const {title, text} = fitTitle(titles);
  // the share card in the page's language where there is one (docs/i18n/site.md, "Share images")
  image = ogImage(image);
  const images = [{url: image, width: 1200, height: 630, alt: text}];
  const here = localePath(t.locale, path);
  const languages = hreflang(path);
  return {
    title,
    description,
    alternates: {canonical: here, ...(languages ? {languages} : {})},
    ...(noindex ? {robots: {index: false, follow: true}} : {}),
    openGraph: {title: text, description, url: here, siteName: BRAND, locale: LOCALE_INFO[t.locale].og, type, images, ...(languages ? {alternateLocale: Object.keys(languages).filter((k) => k !== 'x-default' && k !== LOCALE_INFO[t.locale].tag).map((k) => k.replace('-', '_'))} : {})},
    twitter: {card: 'summary_large_image', title: text, description, images: [image]},
  };
}

// ---- JSON-LD --------------------------------------------------------------------------------------------------------
const ORG = () => ({'@type': 'Organization', '@id': absUrl('/#publisher'), name: BRAND, url: absUrl('/'), logo: absUrl('/icon.svg'), description: t('seo.org_description')});
const SITE = () => ({'@type': 'WebSite', '@id': absUrl('/#website'), name: BRAND, url: absUrl('/'), description: t('site.description'), inLanguage: MULTI ? LOCALES.map((l) => LOCALE_INFO[l].tag) : 'en-IN', publisher: {'@id': absUrl('/#publisher')}});

export type LdCrumb = {name: string; path?: string | null};
export type LdAbout = {name: string; alternateName?: string[]; region?: string | null; description?: string | null};

/**
 * One graph per page: the page itself (WebPage / CollectionPage / AboutPage), the breadcrumb trail the page shows,
 * the site and its publisher. `about` names the road, line or corridor as a Place, only with what the page states.
 * No SearchAction: the site's search box has no results URL. No ratings or reviews. `faq` (corridor pages) adds a
 * FAQPage whose questions and answers are exactly the ones printed on the page.
 */
export function pageLd({path, name, description, crumbs = [], type = 'WebPage', about, faq}: {path: string; name: string; description: string; crumbs?: LdCrumb[]; type?: 'WebPage' | 'CollectionPage' | 'AboutPage'; about?: LdAbout; /** the page's visible "Common questions", word for word */ faq?: {q: string; a: string}[]}) {
  const url = absUrl(localePath(t.locale, path));
  const mod = lastmod(path);
  const lang = LOCALE_INFO[t.locale].tag;
  const trail: LdCrumb[] = path === '/' ? [] : [{name: t('nav.home'), path: '/'}, ...crumbs.filter((c) => c.path), {name, path}];
  const graph: Record<string, unknown>[] = [
    {
      '@type': type,
      '@id': url + '#page',
      url,
      name,
      description,
      inLanguage: lang,
      isPartOf: {'@id': absUrl('/#website')},
      publisher: {'@id': absUrl('/#publisher')},
      ...(mod ? {dateModified: mod} : {}),
      ...(trail.length ? {breadcrumb: {'@id': url + '#crumbs'}} : {}),
      ...(about
        ? {
            about: {
              '@type': 'Place',
              name: about.name,
              ...(about.alternateName?.length ? {alternateName: about.alternateName} : {}),
              ...(about.description ? {description: about.description} : {}),
              address: {'@type': 'PostalAddress', ...(about.region ? {addressRegion: about.region} : {}), addressCountry: 'IN'},
            },
          }
        : {}),
    },
  ];
  if (trail.length)
    graph.push({
      '@type': 'BreadcrumbList',
      '@id': url + '#crumbs',
      itemListElement: trail.map((c, i) => ({'@type': 'ListItem', position: i + 1, name: c.name, item: absUrl(t.href(c.path!))})),
    });
  if (faq?.length)
    graph.push({
      '@type': 'FAQPage',
      '@id': url + '#faq',
      url,
      isPartOf: {'@id': url + '#page'},
      inLanguage: lang,
      mainEntity: faq.map((x) => ({'@type': 'Question', name: x.q, acceptedAnswer: {'@type': 'Answer', text: x.a}})),
    });
  graph.push(SITE(), ORG());
  return {'@context': 'https://schema.org', '@graph': graph};
}
