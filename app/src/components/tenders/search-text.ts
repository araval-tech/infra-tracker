// Tender search text: lower case; NH / SH / NE numbers in one spelling ("NH 47", "N.H.-47", "NH47" -> "nh47",
// "SH-41" -> "sh41"); everything else split on characters other than letters, digits and . + / (so chainage text such
// as "60+000" or "122.420" stays one word). A query matches when every one of its words is in the text (AND).
import type {TenderRow} from '@/lib/model-extra';

const ROAD_NO = /\b(n\.?\s?h|s\.?\s?h|n\.?\s?e)\.?\s*(?:no\.?\s*)?[-–.:]?\s*(\d{1,4}[a-z]{0,2})\b/g;

export function norm(s: string | null | undefined): string {
  return (s ?? '')
    .normalize('NFC')
    .toLowerCase()
    .replace(ROAD_NO, (_m, p: string, n: string) => ' ' + p.replace(/[^a-z]/g, '') + n + ' ')
    // Latin letters, digits and . + /, and the letters and signs of the site's Indian scripts (Devanagari, Bengali,
    // Gujarati, Tamil, Telugu: the titles in those languages; the danda । ends a word)
    .replace(/[^a-z0-9.+/\u0900-\u0963\u0966-\u097f\u0980-\u09ff\u0a80-\u0aff\u0b80-\u0bff\u0c00-\u0c7f]+/g, ' ')
    .trim();
}

export function tokens(q: string): string[] {
  return norm(q)
    .split(' ')
    .map((w) => w.replace(/^[.+/]+|[.+/]+$/g, ''))
    .filter(Boolean);
}

// a road number is a whole word ("nh47" is not "nh470"); other words match anywhere (prefixes while typing)
const ROAD_TOKEN = /^(?:nh|sh|ne)\d/;
export const matches = (hay: string, toks: string[]) => toks.every((w) => (ROAD_TOKEN.test(w) ? hay.includes(' ' + w + ' ') : hay.includes(w)));

/** What a tender row is searched by: the official title and its readable forms (English and the page's language:
 *  contract 2.34, 2.36), tender ID / reference, organisation, district and state. */
export const haystack = (r: TenderRow) => ' ' + norm([r.title, ...Object.values(r.tp ?? {}), r.tid, r.ref, r.org, r.district, r.state].filter(Boolean).join(' ')) + ' ';

/** The first road number a title names, for the row's lead ("NH 47", "SH 41", "NE 4"). */
export function roadNo(title: string | null | undefined): string | null {
  const m = /\b(N\.?\s?H|S\.?\s?H|N\.?\s?E)\.?\s*(?:No\.?\s*)?[-–.:]?\s*(\d{1,4}[A-Z]{0,2})\b/i.exec(title ?? '');
  return m ? m[1].replace(/[^a-z]/gi, '').toUpperCase() + ' ' + m[2].toUpperCase() : null;
}
