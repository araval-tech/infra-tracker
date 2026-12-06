// A tender's readable title (contract 2.34, `title_plain`): the backend rewrites each official title once per language
// (tender_titles.py: names, numbers and the kinds of work checked against the official one) and the pages show it,
// with the official title in the tooltip and on the details panel. Each language shows its own (Bengali, Marathi,
// Telugu, Tamil and Gujarati since contract 2.36, name_i18n.py: translated from the readable English or Hindi title and
// checked), else the English one; a title with no readable form is shown as published.
import {showTitle} from '@/lib/names';
import type {T} from '@/i18n';

export type TitlePlain = Partial<Record<'en' | 'hi' | 'bn' | 'mr' | 'te' | 'ta' | 'gu', string>>;

/** The title to show in a language: its own readable title, else the English one, else the official title. */
export function readableTitle(title: string, tp: TitlePlain | null | undefined, locale: string): string {
  return (locale !== 'en' ? tp?.[locale as keyof TitlePlain] : undefined) || tp?.en || title;
}

/** The title as a reader sees it in this page's language (the withheld-name marker in the locale's words). */
export const tenderTitle = (t: T, title: string, tp?: TitlePlain | null) => showTitle(readableTitle(title, tp, t.locale), t('tenders.name_withheld'));

/** The official title when the page shows another one (for the tooltip and the details panel), else null. */
export function officialIfRewritten(t: T, title: string, tp?: TitlePlain | null): string | null {
  const shown = readableTitle(title, tp, t.locale);
  return shown !== title ? showTitle(title, t('tenders.name_withheld')) : null;
}
