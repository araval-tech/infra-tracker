// Words for state highway and city road records, shared by the list, the list pages and the record page.
import type {T} from '@/i18n';
import {num, money, date} from '@/i18n';
import type {RoadRow} from '@/lib/roads';

/** "Railway over-bridge", "State road programme", "City road project": what kind of thing the record is. */
export function roadType(t: T, r: Pick<RoadRow, 'l' | 'k' | 'str'>): string {
  if (r.str && r.str !== 'road' && t.has('roads.structure.' + r.str)) return t('roads.structure.' + r.str);
  if (r.l === 'cr') return t('roads.kind.city');
  return t.has('roads.kind.' + r.k) ? t('roads.kind.' + r.k) : t('roads.kind.work');
}
/** US$ million, as published: never converted to rupees. */
export const usd = (t: T, m: number) => t('roads.usd', {m: num(m, m % 1 ? 1 : 0)});
/** The one cost a row shows: the rupee figure when there is one, else the lender's US$ figure. */
export const roadCost = (t: T, r: Pick<RoadRow, 'cr' | 'usd'>): string | null => (r.cr ? money(t, r.cr * 1e7, true) : r.usd ? usd(t, r.usd.m) : null);
/** Where: the city, else the districts (a few), else the state. */
/** where a record is: its city, else its one or two districts, and its state; `t` writes them in the page's language */
export const roadPlace = (r: Pick<RoadRow, 'ci' | 'di' | 'st'>, withState = true, t?: T): string => {
  const p = (x: string | null | undefined) => (t ? t.place(x) : x ?? '');
  return [r.ci ? p(r.ci) : r.di.length && r.di.length <= 2 ? r.di.map(p).join(', ') : null, withState ? p(r.st) : null].filter(Boolean).join(', ');
};
/** Dates in this export are a day ("2026-10-31") or only a month ("2008-08"). */
export const roadDate = (t: T, s: string | null | undefined): string | null => (s && /^\d{4}(-\d{2}){0,2}/.test(s) ? date(t, s.slice(0, 10)) || s : s || null);
export const kmText = (t: T, km: number | null | undefined): string | null => (km ? t('frame.list.km', {km: num(km, km % 1 ? 1 : 0)}) : null);
