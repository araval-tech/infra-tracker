// Every UI string lives in a locale file (src/i18n/<locale>.json; English is en.json, the six translations are kept
// by the translation review, docs/i18n/). Pages and components take a `t` and look strings up by key with named
// params; nothing reader-facing is glued together from English words in code. This module is client-safe: it holds
// only English. Server components get the other languages from '@/i18n/server'; client components from the
// LocaleProvider (src/components/i18n-client.tsx), which loads a language's files once, on that language's pages only.
//
//   t(key, {name, n})     a string; {n} picks the plural form (Intl.PluralRules; 0 counts as "other" in every
//                         language, so Hindi reads "0 महीने", not "0 महीना"); a key missing in the language falls back
//                         to English for that string only, never to the raw key
//   t.msg(field)          a backend sentence ({key, params, args, count, text}, data contract 2.19) in this language,
//                         rebuilt from its key with the backend's strings; English prints `text` as exported
//   date(), duration(), daySpan(), list(), money(), num()   the formatting helpers below
import en from './en.json';
import fallbackList from './fallback.json';
import {moneyParts, moneyShortParts, formatDate, yearsMonths, yearsMonthsRounded, groupIndian, type Precision} from '@/lib/format';
import {DEFAULT_LOCALE, LOCALE_INFO, type Locale} from './locales';

export * from './locales';

export type Messages = typeof en;
type Dict = Record<string, unknown>;
/** The backend's strings file: flat keys ("unit.year.one"). */
type BeDict = Record<string, string>;
type Params = Record<string, string | number | null | undefined>;

/** One typed argument of a backend sentence (contract 2.19, `args`): what the English `params` value was made from. */
export type BeSpec =
  | {t: 'date'; v: string; p?: 'day' | 'month' | 'year' | null}
  | {t: 'days'; n: number}
  | {t: 'delta'; n: number}
  | {t: 'list'; items: (string | BeSpec)[]}
  | {t: 'msg'; key: string; params?: Record<string, unknown> | null; args?: Record<string, BeSpec> | null; count?: number | null};
/** A backend sentence as exported: `text` is the English; key + params (+ args, count) rebuild it in any language.
 *  `tkey` is the key where `key` names something else (change-feed entries); `text_i18n` is the sentence to render
 *  when `text` is not the key's own (a story line keyed "late"); a `<name>_i18n` sibling of a bare date / duration /
 *  list is the spec itself plus `text` (contract 2.19, "Plain text and translation"). */
export type BeMsg = {key?: string | null; tkey?: string | null; params?: Record<string, unknown> | null; args?: Record<string, BeSpec> | null; count?: number | null; text: string; text_i18n?: BeMsg | null; t?: string};

export type T = ((key: string, params?: Params) => string) & {
  locale: Locale;
  /** BCP 47 tag of the language ("hi-IN") */
  tag: string;
  /** whether the key exists (in this language or in English) */
  has: (key: string) => boolean;
  /** whether this language's own file has the key (no English fallback) */
  own: (key: string) => boolean;
  /** the raw value (a list, a plural object), English when the language lacks it */
  raw: (key: string) => unknown;
  /** the first of `keys` this language's own file has, else the first that English has */
  first: (keys: string[], params?: Params) => string;
  /** a backend sentence in this language (English: its exported text) */
  msg: (m: BeMsg | string | null | undefined) => string;
  /** an English site path in this language: its translated page when the build has one ("/hi/c/x/"); a long-tail
   *  page keeps its English address and opens in this language (`?lang=hi`); anything else is left alone */
  href: (path: string) => string;
  /** whether this language has its own page for an English site path */
  hasPage: (path: string) => boolean;
  /** a place's name in this language's script: a state's or union territory's from the reviewed strings ("Gujarat"
   *  -> "ગુજરાત", `state_name`), any other place's (district, city, constituency) from the export's checked names
   *  (data contract 2.36, i18n/names.<lang>.json); a list of them ("Gujarat, Maharashtra") too; any other text as it
   *  is. Params of t() and of backend sentences get the same, so "{state}" needs no call. */
  place: (name: string | null | undefined) => string;
  /** a project's, line's or corridor's name in this language (contract 2.36: the checked translation of the official
   *  English name), else a place's, else the name as it is */
  named: (name: string | null | undefined) => string;
  /** the official English name to show beside `named` when this language shows it translated; null when it does not
   *  (English pages, a name with no translation) */
  official: (name: string | null | undefined) => string | null;
};

/** Pages that are not copied per language: their in-page language choice re-renders them in the browser. The
 *  long-tail pages (projects, rail projects, state and city roads: too many to copy within the file budget) and the
 *  builder pages and their hub (English-only pages: firm names are the content; docs/i18n/site.md). */
export const IN_PAGE = /^\/(?:(?:p|r|s|builder)\/[^/]+|builders)\/$/;

function lookup(dict: unknown, key: string): unknown {
  if (!dict) return undefined;
  let cur: unknown = dict;
  for (const part of key.split('.')) {
    if (cur && typeof cur === 'object' && part in (cur as Record<string, unknown>)) cur = (cur as Record<string, unknown>)[part];
    else return undefined;
  }
  return cur;
}

const pluralCache = new Map<string, Intl.PluralRules>();
/** The plural form of n in a language: CLDR's rules, except that 0 is "other" everywhere (CLDR puts 0 with 1 in
 *  Hindi, Bengali and Gujarati; the site's strings want the plural there, as the backend does: one only for 1). */
export function pluralForm(locale: Locale, n: number): Intl.LDMLPluralRule {
  if (n === 0) return 'other';
  const tag = LOCALE_INFO[locale]?.tag ?? 'en-IN';
  let r = pluralCache.get(tag);
  if (!r) pluralCache.set(tag, (r = new Intl.PluralRules(tag)));
  return r.select(n);
}

export function interpolate(s: string, params?: Params) {
  if (!params) return s;
  return s.replace(/\{(\w+)\}/g, (m, k) => (params[k] === undefined || params[k] === null ? m : String(params[k])));
}

// ---- the languages a running page knows ---------------------------------------------------------------------------
// keys a language shows in English though its file has them (src/i18n/fallback.json: review recommendations)
const FALLBACK = fallbackList as Record<string, string | string[]>;
const fbCache = new Map<Locale, (key: string) => boolean>();
/** Whether a language shows this key in English (src/i18n/fallback.json). */
export function inEnglish(locale: Locale, key: string): boolean {
  if (locale === 'en') return false;
  let f = fbCache.get(locale);
  if (!f) {
    const list = [...((FALLBACK['*'] as string[]) ?? []), ...((FALLBACK[locale] as string[]) ?? [])];
    const exact = new Set(list.filter((x) => !x.endsWith('.')));
    const prefixes = list.filter((x) => x.endsWith('.'));
    f = (key: string) => exact.has(key) || exact.has(key.replace(/\.(one|other|zero)$/, '')) || prefixes.some((p) => key.startsWith(p));
    fbCache.set(locale, f);
  }
  return f(key);
}

const tCache = new Map<Locale, T>();
/** A language's names of data (contract 2.36): places and project / line / corridor names, English -> this language. */
export type DataNames = {places?: Record<string, string>; names?: Record<string, string>};
type Loaded = {ui: Dict; be: BeDict | null; beEn: BeDict | null; pages: Set<string>; data: {places: Map<string, string>; names: Map<string, string>}};
const noData = () => ({places: new Map<string, string>(), names: new Map<string, string>()});
/** A name as the pages and the export may both write it: no zero-width characters, one space, " – " between the ends
 *  of a stretch (the build turns "A - B" into "A – B": scripts/prepare-data.mjs). */
export const nameKey = (s: string) =>
  s
    .replace(/[\u200b-\u200d\ufeff]/g, '')
    .replace(/\s+-\s+|\s*–\s*/g, ' – ')
    .replace(/\s+/g, ' ')
    .trim();
/** A name the build cut short ("…", scripts/prepare-seo.mjs: 140 characters): the one full name it starts, if one. */
const PREFIX = 24;
const prefixes = new WeakMap<Map<string, string>, {size: number; index: Map<string, string[]>}>();
function cutName(m: Map<string, string>, s: string): string | null {
  const head = nameKey(s.replace(/(?:…|\.\.\.)$/, ''));
  if (head.length < PREFIX) return null;
  // the names by their first characters (made again when names were added)
  let ix = prefixes.get(m);
  if (!ix || ix.size !== m.size) {
    const index = new Map<string, string[]>();
    for (const k of m.keys()) {
      const p = k.slice(0, PREFIX);
      const l = index.get(p);
      if (l) l.push(k);
      else index.set(p, [k]);
    }
    prefixes.set(m, (ix = {size: m.size, index}));
  }
  let found: string | null = null;
  for (const k of ix.index.get(head.slice(0, PREFIX)) ?? []) {
    if (k.startsWith(head)) {
      if (found !== null && m.get(found) !== m.get(k)) return null; // two names start so: not this one's to say
      found = k;
    }
  }
  if (found === null) return null;
  const full = m.get(found)!;
  const max = Math.max(head.length + 8, 140);
  return full.length > max ? full.slice(0, max - 3).replace(/\s+\S*$/, '') + '…' : full;
}
const REG = new Map<Locale, Loaded>([['en', {ui: en as Dict, be: null, beEn: null, pages: new Set(), data: noData()}]]);
/** A site page's path (not a data, map or script file): "/", "/c/x/", "/tenders/t/". */
const SITE_PAGE = /^\/(?!(?:_next|api|d|data|geo|og|sitemaps|vendor)\/)(?:[^?#.]*\/)?$/;
/** Whether a language has its own page for an English path. A page list of ["*"] (a build with every page in every
 *  language, SITE_HOSTING=server: scripts/prepare-i18n.mjs) has every site page. */
const hasOwn = (pages: Set<string>, path: string) => pages.has(path) || (pages.has('*') && SITE_PAGE.test(path));
/** Make a language's files known (server: '@/i18n/server'; browser: the LocaleProvider once they have loaded).
 *  `pages`: the English paths this language has its own page for (.data/i18n.json, scripts/prepare-i18n.mjs), or
 *  ["*"] for all of them. */
export function registerLocale(locale: Locale, ui: Dict, be: BeDict | null, beEn: BeDict | null, pages: string[] = [], data?: DataNames | null) {
  const d = REG.get(locale)?.data ?? noData();
  REG.set(locale, {ui, be, beEn, pages: new Set(pages), data: d});
  if (data) addNames(locale, data);
  tCache.delete(locale);
}
/** Add names of data to a language (the server registers all of them; a page gives the browser the few its client
 *  components show, components/lang/names.tsx). Names already known keep theirs. */
export function addNames(locale: Locale, data: DataNames | null | undefined) {
  if (!data || locale === 'en') return;
  let L = REG.get(locale);
  if (!L) {
    L = {ui: {}, be: null, beEn: null, pages: new Set(), data: noData()};
    REG.set(locale, L);
  }
  for (const [k, v] of Object.entries(data.places ?? {})) if (v && !L.data.places.has(k)) L.data.places.set(k, v);
  for (const [k, v] of Object.entries(data.names ?? {})) {
    if (!v) continue;
    if (!L.data.names.has(k)) L.data.names.set(k, v);
    const c = nameKey(k);
    if (!L.data.names.has(c)) L.data.names.set(c, v);
  }
}
/** The names of data a language knows among every string of some data (a page's props for its client components):
 *  the subset the page hands to the browser (components/lang/names.tsx). Lists of places ("A, B") are split. */
export function namesIn(locale: Locale, ...data: unknown[]): DataNames | null {
  if (locale === 'en') return null;
  const seen = new Set<string>();
  const walk = (o: unknown, depth: number) => {
    if (depth > 8 || seen.size > 20000) return;
    if (typeof o === 'string') {
      if (o.length < 400) {
        seen.add(o);
        if (o.includes(', ')) for (const x of o.split(', ')) seen.add(x);
      }
    } else if (Array.isArray(o)) for (const x of o) walk(x, depth + 1);
    else if (o && typeof o === 'object') for (const x of Object.values(o)) walk(x, depth + 1);
  };
  for (const d of data) walk(d, 0);
  return namesFor(locale, [...seen]);
}
/** The names of data a language knows for some English names (a page's subset for the browser). */
export function namesFor(locale: Locale, list: (string | null | undefined)[]): DataNames | null {
  const L = REG.get(locale);
  if (!L || locale === 'en') return null;
  const places: Record<string, string> = {};
  const names: Record<string, string> = {};
  for (const x of list) {
    if (!x) continue;
    const k = x.trim();
    const n = L.data.names.get(k) ?? L.data.names.get(nameKey(k)) ?? (/(?:…|\.\.\.)$/.test(k) ? cutName(L.data.names, k) : null);
    if (n) names[k] = n;
    const p = L.data.places.get(k);
    if (p) places[k] = p;
  }
  return Object.keys(places).length || Object.keys(names).length ? {places, names} : null;
}
export const isRegistered = (locale: Locale) => REG.has(locale);

/** The string function for a language; a language whose files are not known (yet) gets English. */
export function getT(locale: Locale = DEFAULT_LOCALE): T {
  const hit = tCache.get(locale);
  if (hit && (locale === 'en' || REG.has(locale))) return hit;
  const L = REG.get(locale);
  const t = L ? makeT(locale, L) : makeT('en', REG.get('en')!);
  if (L) tCache.set(locale, t);
  return t;
}

// English state / UT name -> its key in `state_name` (the English file's own values)
const STATE_KEY = new Map(Object.entries((en as Dict).state_name as Record<string, string>).map(([k, v]) => [v, k]));

/** A param value with every state / UT name in it in the language's script: an exact name, or a list of names
 *  ("Gujarat, Maharashtra"). Anything else is left alone. */
function placeIn(names: Record<string, string> | undefined, v: string, data?: Loaded['data'] | null): string {
  if (!names && !data) return v;
  const one = (x: string) => {
    const s = x.trim();
    const k = STATE_KEY.get(s);
    const loc = (k && names?.[k]) || data?.places.get(s) || data?.names.get(s);
    return loc ? x.replace(s, loc) : null;
  };
  const whole = one(v);
  if (whole !== null) return whole;
  if (!v.includes(', ')) return v;
  const parts = v.split(', ').map(one);
  return parts.every((x) => x !== null) ? (parts as string[]).join(', ') : v;
}
function placeParams<P extends Record<string, unknown>>(names: Record<string, string> | undefined, params: P | null | undefined, data?: Loaded['data'] | null): P | null | undefined {
  if ((!names && !data) || !params) return params;
  let out: P | null = null;
  for (const [k, v] of Object.entries(params)) {
    if (typeof v !== 'string') continue;
    const w = placeIn(names, v, data);
    if (w !== v) (out ??= {...params} as P)[k as keyof P] = w as P[keyof P];
  }
  return out ?? params;
}

function makeT(locale: Locale, L: Loaded): T {
  const dict = L.ui;
  const base = en as Dict;
  const names = locale === 'en' || inEnglish(locale, 'state_name.') ? undefined : (dict.state_name as Record<string, string> | undefined);
  // names of data (contract 2.36): none on English pages, and none when the review sends `data_names.` to English
  const data = locale === 'en' || inEnglish(locale, 'data_names.') ? null : L.data;
  const resolve = (key: string) => {
    let v = inEnglish(locale, key) ? undefined : lookup(dict, key);
    if (v === undefined && locale !== 'en') v = lookup(base, key);
    return v;
  };
  const fill = (v: unknown, key: string, params?: Params) => {
    if (v && typeof v === 'object' && 'other' in (v as object)) {
      // callers may pass a number or one already grouped for display ("4,158"): the plural form needs the number
      const raw = params?.n ?? 0;
      const n = typeof raw === 'string' ? Number(raw.replace(/[,\s−]/g, '')) : Number(raw);
      const forms = v as Record<string, string>;
      v = (n === 0 ? forms.zero : undefined) ?? forms[pluralForm(locale, n)] ?? forms.other;
      params = {...params, n: typeof raw === 'string' ? raw : groupIndian(n)};
    }
    if (typeof v !== 'string') {
      if (process.env.NODE_ENV !== 'production') console.warn(`i18n: missing key ${key}`);
      return key;
    }
    return interpolate(v, placeParams(names, params, data) ?? undefined);
  };
  const fn = ((key: string, params?: Params) => fill(resolve(key), key, params)) as T;
  fn.locale = locale;
  fn.tag = LOCALE_INFO[locale].tag;
  fn.has = (key) => resolve(key) !== undefined;
  fn.own = (key) => !inEnglish(locale, key) && lookup(dict, key) !== undefined;
  fn.raw = (key) => resolve(key);
  fn.first = (keys, params) => {
    const k = keys.find((x) => fn.own(x)) ?? keys.find((x) => lookup(base, x) !== undefined) ?? keys[0];
    return fill(resolve(k), k, params);
  };
  fn.msg = (m) => renderMsg(fn, L, m);
  fn.hasPage = (path) => locale === 'en' || hasOwn(L.pages, path);
  fn.place = (name) => (name ? placeIn(names, name, data) : '');
  fn.named = (name) => {
    if (!name) return '';
    const s = name.trim();
    const hit =
      data?.names.get(s) ??
      (data?.places.has(s) || STATE_KEY.has(s) ? placeIn(names, name, data) : null) ??
      data?.names.get(nameKey(s)) ??
      (data && /(?:…|\.\.\.)$/.test(s) ? cutName(data.names, s) : null);
    if (hit !== null && hit !== undefined) return hit;
    // the ends of a stretch the pages cut from a name ("Sonauli – Gorakhpur"): each end a place or name it knows
    if (data && /\s[–-]\s|–/.test(s)) {
      const parts = s.split(/(\s*[–]\s*|\s-\s)/);
      const out = parts.map((x, i) => (i % 2 ? x : data.places.get(x.trim()) ?? data.names.get(x.trim()) ?? (STATE_KEY.has(x.trim()) ? placeIn(names, x, data) : null)));
      if (out.every((x) => x !== null && x !== undefined)) return (out as string[]).join('');
    }
    return name;
  };
  fn.official = (name) => {
    if (!name || locale === 'en') return null;
    return fn.named(name) !== name ? name.trim() : null;
  };
  fn.href = (path) => localizeHref(locale, L.pages, path);
  return fn;
}

function localizeHref(locale: Locale, pages: Set<string>, href: string): string {
  if (locale === 'en' || !href.startsWith('/') || href.startsWith('//') || href.startsWith(`/${locale}/`)) return href;
  const m = /^([^?#]*)(\?[^#]*)?(#.*)?$/.exec(href);
  const path = m?.[1] ?? href;
  const query = m?.[2] ?? '';
  const hash = m?.[3] ?? '';
  if (hasOwn(pages, path)) return `/${locale}${path}${query}${hash}`;
  if (IN_PAGE.test(path) && !/[?&]lang=/.test(query)) return `${path}${query ? query + '&' : '?'}lang=${locale}${hash}`;
  return href;
}

export function messages(locale: Locale = DEFAULT_LOCALE): Messages {
  return (REG.get(locale)?.ui ?? en) as Messages;
}

// ---- backend sentences --------------------------------------------------------------------------------------------
function beLookup(L: Loaded, locale: Locale, key: string, count: number | null | undefined, english = false): string | undefined {
  const dicts = english || inEnglish(locale, key) ? [L.beEn] : [L.be, L.beEn];
  const keys: string[] = [];
  const m = /^(.*)\.(one|other|zero)$/.exec(key);
  if (count !== null && count !== undefined && m) keys.push(`${m[1]}.${pluralForm(english ? 'en' : locale, count)}`, `${m[1]}.other`);
  else if (count !== null && count !== undefined) keys.push(`${key}.${pluralForm(english ? 'en' : locale, count)}`, `${key}.other`);
  keys.push(key);
  for (const d of dicts) {
    if (!d) continue;
    for (const k of keys) if (typeof d[k] === 'string') return d[k];
  }
  return undefined;
}

/** "1 year and 3 months" in the backend's own words for a language (plain.human_days). */
function humanDays(t: T, L: Loaded, days: number): string {
  const y = Math.floor(days / 365);
  const mo = Math.floor((days % 365) / 30);
  const unit = (u: string, n: number) => interpolate(beLookup(L, t.locale, `unit.${u}`, n) ?? `{n} ${u}`, {n});
  const parts = [y ? unit('year', y) : '', mo ? unit('month', mo) : ''].filter(Boolean);
  if (!parts.length) return unit('day', days);
  return parts.length === 2 ? interpolate(beLookup(L, t.locale, 'human.join', null) ?? '{a} {b}', {a: parts[0], b: parts[1]}) : parts[0];
}

function renderSpec(t: T, L: Loaded, s: BeSpec | string | number | null | undefined): string {
  if (s === null || s === undefined) return '';
  if (typeof s !== 'object') return String(s);
  switch (s.t) {
    case 'date':
      return date(t, s.v, s.p ?? undefined);
    case 'days':
      return humanDays(t, L, Math.abs(s.n));
    case 'delta':
      if (!s.n) return beLookup(L, t.locale, 'delta.same', null) ?? '';
      return interpolate(beLookup(L, t.locale, s.n > 0 ? 'delta.later' : 'delta.earlier', null) ?? '{human}', {human: humanDays(t, L, Math.abs(s.n))});
    case 'list':
      return list(t, s.items.map((x) => renderSpec(t, L, x)).filter(Boolean));
    case 'msg': {
      const tpl = beLookup(L, t.locale, s.key, s.count);
      return tpl === undefined ? '' : fillBe(t, L, tpl, s.params, s.args);
    }
  }
  return '';
}

function fillBe(t: T, L: Loaded, tpl: string, params?: Record<string, unknown> | null, args?: Record<string, BeSpec> | null): string {
  return tpl.replace(/\{(\w+)\}/g, (whole, k) => {
    if (args && args[k]) return renderSpec(t, L, args[k]);
    const v = params?.[k];
    return v === undefined || v === null ? whole : typeof v === 'string' ? t.place(v) : String(v);
  });
}

function renderMsg(t: T, L: Loaded, m: BeMsg | string | null | undefined): string {
  if (m === null || m === undefined) return '';
  if (typeof m === 'string') return m;
  if (t.locale === 'en' || !L.be) return m.text ?? '';
  if (m.text_i18n) return renderMsg(t, L, {...m.text_i18n, text: m.text_i18n.text ?? m.text});
  // a sibling that is a bare spec (a date, a duration, a list) plus its English text
  if (m.t && !m.key && !m.tkey) return renderSpec(t, L, m as unknown as BeSpec) || m.text || '';
  const key = m.tkey ?? m.key;
  if (!key || inEnglish(t.locale, key)) return m.text ?? '';
  const tpl = beLookup(L, t.locale, key, m.count);
  if (tpl === undefined) return m.text ?? '';
  const out = fillBe(t, L, tpl, m.params, m.args);
  // a placeholder the export did not fill: the English sentence, whole, rather than a broken one
  return /\{\w+\}/.test(out) ? m.text ?? '' : out;
}

// ---- formatting helpers that need words ----------------------------------------------------------------------------

export function money(t: T, inr: number | null | undefined, short = false): string {
  if (inr === null || inr === undefined) return t('money.unknown');
  const p = short ? moneyShortParts(inr) : moneyParts(inr);
  return t('money.' + p.unit, {value: p.value});
}

/** The site's day-month-year date ("30-Jan-2026", "Jan-2026", "2026") with the language's month names. */
export function date(t: T, iso: string | null | undefined, precision?: Precision): string {
  const months = t.raw('locale.months');
  return formatDate(iso, Array.isArray(months) && months.length === 12 ? (months as string[]) : undefined, precision);
}

/** One unit of a duration in a language: `form` "long" ("3 years"), "short" ("3 yr") or "obl", the form a language uses
 *  before a postposition ("3 నెలల తర్వాత"; English and most languages: the same as long). */
function unit(t: T, u: 'y' | 'm' | 'd', n: number, form: 'long' | 'short' | 'obl'): string {
  const p = {n, y: n, m: n};
  if (form === 'obl') return t.first([`duration.obl.${u}`, `duration.long.${u}`], p);
  return t(`duration.${form}.${u}`, p);
}
function joinUnits(t: T, a: string, b: string, form: 'long' | 'short' | 'obl'): string {
  if (form === 'short') return t('duration.short.join', {a, b});
  return t.first(form === 'obl' ? ['duration.obl.ym', 'duration.long.ym'] : ['duration.long.ym'], {y: a, m: b});
}

/** A count of days in words a reader can weigh: "45 days", "11 months 15 days", "1 year 2 months" (a year is 365
 *  days and a month 30 here: the count is of days moved, not a pair of calendar dates). */
export function daySpan(t: T, days: number, form: 'long' | 'obl' = 'long'): string {
  const d = Math.max(0, Math.round(days));
  if (d < 60) return unit(t, 'd', d, form);
  const y = Math.floor(d / 365);
  const m = Math.floor((d - y * 365) / 30);
  const rest = d - y * 365 - m * 30;
  const parts = [y ? unit(t, 'y', y, form) : '', m ? unit(t, 'm', m, form) : '', !y && rest ? unit(t, 'd', rest, form) : ''].filter(Boolean);
  if (!parts.length) return unit(t, 'd', d, form);
  return parts.reduce((a, b) => t('duration.span_join', {a, b}));
}

/** "1 year and 9 months" from a count of days (the backend's plain.human_days): a year 365 days, a month 30. */
export function movedBy(t: T, days: number, form: 'long' | 'obl' = 'long'): string {
  const d = Math.abs(Math.round(days));
  const y = Math.floor(d / 365);
  const m = Math.floor((d % 365) / 30);
  if (y && m) return joinUnits(t, unit(t, 'y', y, form), unit(t, 'm', m, form), form);
  if (y) return unit(t, 'y', y, form);
  if (m) return unit(t, 'm', m, form);
  return unit(t, 'd', d, form);
}

/** "1 yr 7 mo" (short) or "1 year and 7 months" (long) between two ISO dates; `obl` is the long form before a
 *  postposition ("late by …", "… later"). */
export function duration(t: T, from: string, to: string, style: 'short' | 'long' | 'obl' = 'short', round = false): string {
  const {years: y, months: m, days} = (round ? yearsMonthsRounded : yearsMonths)(from, to);
  if (y && m) return joinUnits(t, unit(t, 'y', y, style), unit(t, 'm', m, style), style);
  if (y) return unit(t, 'y', y, style);
  if (m) return unit(t, 'm', m, style);
  return unit(t, 'd', days, style);
}

/** Western digits with Indian grouping, the same in every language ("12,34,567"). */
export function num(n: number, decimals = 0) {
  return groupIndian(n, decimals);
}

/** "a, b and c" in the language's own way (Intl.ListFormat; never glued from English words in code). A language may
 *  set `locale.list` to "unit" for a list with commas only, where its "and" word reads as translationese. */
const listCache = new Map<string, Intl.ListFormat>();
export function list(t: T, items: string[]): string {
  const type = t.raw('locale.list') === 'unit' && t.own('locale.list') ? 'unit' : 'conjunction';
  const key = t.tag + type;
  let f = listCache.get(key);
  if (!f) listCache.set(key, (f = new Intl.ListFormat(t.tag, {style: 'long', type})));
  return f.format(items);
}

/** A list of short parts in one line ("a · b · c"); the separator is the language's own (`list.dot`). */
export function dots(t: T, items: (string | null | undefined | false)[]): string {
  return items.filter((x): x is string => !!x).join(t('list.dot'));
}
