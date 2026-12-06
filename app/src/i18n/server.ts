// Every language's files for server components (build time): pages import getT from here. Client components never
// import this module (it would put every language into the browser bundle); they get theirs from the LocaleProvider.
// The backend's strings (src/infra_tracker/strings/<lang>.json, exported as public/data/strings.<lang>.json) are
// copied to .data/strings/ by scripts/prepare-i18n.mjs, an empty {} for any language the export lacks.
import hi from './hi.json';
import bn from './bn.json';
import mr from './mr.json';
import te from './te.json';
import ta from './ta.json';
import gu from './gu.json';
import beEn from '../../.data/strings/en.json';
import beHi from '../../.data/strings/hi.json';
import beBn from '../../.data/strings/bn.json';
import beMr from '../../.data/strings/mr.json';
import beTe from '../../.data/strings/te.json';
import beTa from '../../.data/strings/ta.json';
import beGu from '../../.data/strings/gu.json';
import plan from '../../.data/i18n.json';
// names of data (contract 2.36: places and project / line / corridor names), from the export's i18n/names.<lang>.json
// (scripts/prepare-i18n.mjs writes {} for a language the export lacks)
import nmHi from '../../.data/names/hi.json';
import nmBn from '../../.data/names/bn.json';
import nmMr from '../../.data/names/mr.json';
import nmTe from '../../.data/names/te.json';
import nmTa from '../../.data/names/ta.json';
import nmGu from '../../.data/names/gu.json';
import {registerLocale, getT, OTHER_LOCALES, type Locale, type DataNames} from './index';

type Dict = Record<string, unknown>;
type Be = Record<string, string>;
const UI: Record<Exclude<Locale, 'en'>, Dict> = {hi, bn, mr, te, ta, gu};
const BE: Record<Exclude<Locale, 'en'>, Be> = {hi: beHi as Be, bn: beBn as Be, mr: beMr as Be, te: beTe as Be, ta: beTa as Be, gu: beGu as Be};
// the pages each language of this build has (scripts/prepare-i18n.mjs); a language the build lacks has none
const PAGES = (plan as {locales?: Record<string, {pages: string[]}>}).locales ?? {};
const NAMES: Record<Exclude<Locale, 'en'>, DataNames> = {hi: nmHi, bn: nmBn, mr: nmMr, te: nmTe, ta: nmTa, gu: nmGu};
for (const l of Object.keys(UI) as Exclude<Locale, 'en'>[]) registerLocale(l, UI[l], BE[l], beEn as Be, OTHER_LOCALES.includes(l) ? PAGES[l]?.pages ?? [] : [], OTHER_LOCALES.includes(l) ? NAMES[l] : null);

const HAS = new Map(OTHER_LOCALES.map((l) => [l, new Set(PAGES[l]?.pages ?? [])]));
/** Every page is in every language of this build (SITE_HOSTING=server, our own server: no file budget), so nothing is
 *  re-rendered in place (scripts/prepare-i18n.mjs). */
export const EVERY_PAGE = (plan as {everyPage?: boolean}).everyPage === true && OTHER_LOCALES.length > 0;

/** The English paths a language has its own page for, in the order prepare-i18n chose them. */
export const translatedPages = (l: Locale): string[] => (l === 'en' ? [] : PAGES[l]?.pages ?? []);
/** Whether a language has its own page for an English path. */
export const hasTranslation = (l: Locale, path: string): boolean => !!HAS.get(l)?.has(path);
/** The languages (English first) that have a page for an English path. */
export const pageLocales = (path: string): Locale[] => ['en', ...OTHER_LOCALES.filter((l) => HAS.get(l)!.has(path))];

export * from './index';
export {getT};
