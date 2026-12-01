// The site's languages. English lives at the root (/c/x/); every other language under its own prefix (/hi/c/x/).
// Which languages a build contains is decided at build time by NEXT_PUBLIC_LOCALES (a comma list, default "en"), so a
// language stays off until it has been checked; docs/i18n/site.md says how to switch one on. Client-safe: no imports.

export const ALL_LOCALES = ['en', 'hi', 'bn', 'mr', 'te', 'ta', 'gu'] as const;
export type Locale = (typeof ALL_LOCALES)[number];
export const DEFAULT_LOCALE: Locale = 'en';

export type LocaleInfo = {
  /** the language's name in its own script, as the language switcher shows it */
  name: string;
  /** BCP 47 tag for <html lang>, hreflang, JSON-LD inLanguage and Intl */
  tag: string;
  /** Open Graph locale */
  og: string;
  /** ISO 15924 script, for the fonts (src/app/indic.css) */
  script: 'Latn' | 'Deva' | 'Beng' | 'Telu' | 'Taml' | 'Gujr';
  /** writing direction, for <html dir> (every language of the site so far runs left to right) */
  dir: 'ltr' | 'rtl';
};

export const LOCALE_INFO: Record<Locale, LocaleInfo> = {
  en: {name: 'English', tag: 'en-IN', og: 'en_IN', script: 'Latn', dir: 'ltr'},
  hi: {name: 'हिन्दी', tag: 'hi-IN', og: 'hi_IN', script: 'Deva', dir: 'ltr'},
  bn: {name: 'বাংলা', tag: 'bn-IN', og: 'bn_IN', script: 'Beng', dir: 'ltr'},
  mr: {name: 'मराठी', tag: 'mr-IN', og: 'mr_IN', script: 'Deva', dir: 'ltr'},
  te: {name: 'తెలుగు', tag: 'te-IN', og: 'te_IN', script: 'Telu', dir: 'ltr'},
  ta: {name: 'தமிழ்', tag: 'ta-IN', og: 'ta_IN', script: 'Taml', dir: 'ltr'},
  gu: {name: 'ગુજરાતી', tag: 'gu-IN', og: 'gu_IN', script: 'Gujr', dir: 'ltr'},
};

export const isLocale = (x: unknown): x is Locale => typeof x === 'string' && (ALL_LOCALES as readonly string[]).includes(x);

/** "en,hi,ta" -> ['en', 'hi', 'ta']: English always first, unknown codes and repeats dropped, the switcher's order. */
export function parseLocales(raw: string | undefined | null): Locale[] {
  const want = new Set(String(raw ?? '').split(',').map((s) => s.trim().toLowerCase()).filter(isLocale));
  return ALL_LOCALES.filter((l) => l === 'en' || want.has(l));
}

/** The languages this build contains (always English). */
export const LOCALES: Locale[] = parseLocales(process.env.NEXT_PUBLIC_LOCALES);
/** The languages besides English this build contains. */
export const OTHER_LOCALES: Locale[] = LOCALES.filter((l) => l !== 'en');
/** More than one language: the switcher, the in-page language choice and the translated pages exist only then. */
export const MULTI = OTHER_LOCALES.length > 0;

/** A site path in a language: "/c/x/" -> "/hi/c/x/" (English stays at the root). */
export const localePath = (locale: Locale, path: string) => (locale === 'en' ? path : `/${locale}${path.startsWith('/') ? path : '/' + path}`);

/** The language of a site path and the path without its prefix: "/hi/c/x/" -> ['hi', '/c/x/']. */
export function splitLocale(path: string): [Locale, string] {
  const m = /^\/([a-z]{2})(\/.*|$)/.exec(path);
  if (m && isLocale(m[1]) && m[1] !== 'en') return [m[1], m[2] || '/'];
  return ['en', path];
}
