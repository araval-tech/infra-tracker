// The NH pages (/highways/nh-<n>/): what MoRTH's lists say about one national highway (contract 2.20, .data/nh.json),
// with each fact's source, and the rule that decides which pages search engines see (docs/seo.md, "Thin pages").
// Build-time only.
import type {T} from '@/i18n';
import {date, num} from '@/i18n';
import type {Src} from './model-extra';
import {getNhList, type NhRow} from './data';

export const nhRow = (nh: string): NhRow | null => getNhList()?.rows[nh] ?? null;

/**
 * A page too thin for a search result: no project record, no route, no length and no live tender, so all it holds is
 * the NH's number and the names of the states it runs through (an NH declared after 31-Mar-2019, which only the
 * 2024-25 list names, and which no tender names). Kept for readers and linked from the lists; `noindex`, so it is out
 * of the sitemap. A page with a project, a route, a length or a live tender is indexed.
 */
export const nhThin = (projects: number, o: NhRow | null | undefined) => projects === 0 && !o?.route && !o?.km && !o?.tenders.length;

const LABEL: Record<string, string> = {morth_2019: 'browse.nh_src_2019', morth_2024: 'browse.nh_src_2024'};
/** A list as a source link: "MoRTH list of national highways, as on 31-Mar-2019 ↗" (the document's own title in the tooltip). */
export function nhSrc(t: T, key: string | null | undefined): Src[] {
  const s = key ? getNhList()?.sources[key] : null;
  if (!key || !s || !LABEL[key]) return [];
  return [{label: t(LABEL[key], {date: s.as_of ? date(t, s.as_of) : ''}), url: s.url, title: s.title, date: s.as_of, kind: null}];
}

/** km as the lists print them, rounded for reading: "1,326", "12.5", "0.6". */
export const nhKm = (km: number) => (km >= 100 ? num(Math.round(km)) : num(km, km % 1 ? 1 : 0));
