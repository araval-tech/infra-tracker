// The short summary under the key facts of a project, corridor and metro-line page, and the "Common questions" of a
// corridor page (docs/seo.md). Each fact is said once per page: the summary holds only what the answer line, the
// key-fact tiles and the details block do not (rail and state-road pages have none: their details block says it all).
// Rules only, build-time only. Words: src/i18n/en.json, `summary.*` and `faq.*`.
import type {T} from '@/i18n';
import {date, num, list} from '@/i18n';
import type {ProjectView} from './model';
import type {CorridorView, CorridorPackage, MetroLine, Src} from './model-extra';

const kmText = (km: number) => num(km, km % 1 && km < 1000 ? 1 : 0);
/** "Delhi–Mumbai Expressway" → "the Delhi–Mumbai Expressway" in a question; a name that reads as a title stays bare.
 *  English only: no other language has the article. */
export const theName = (t: T, name: string) => (t.locale !== 'en' || /^(the|nh|ne|sh)\b/i.test(name) || /^\d/.test(name) || !/(expressway|corridor|highway|road|bypass|link|section|bridge|tunnel|spur|route)\)?(\s*\([^)]*\))?$/i.test(name) ? name : 'the ' + name);

// ---- highway project -------------------------------------------------------------------------------------------
// The key-fact tiles, "Where it stands", the breadcrumb and the details beside the history already give the status,
// dates, cost, builder, length, place and corridor. The summary adds only what none of them says: that an older
// register entry gives no status, or may be stale. Nothing else is repeated.
export function projectSummary(p: ProjectView, t: T): string[] {
  const out: string[] = [];
  const agency = p.agency_label ?? p.agency;
  if (p.older && p.status === 'unknown') out.push(p.record_updated ? t('summary.p.no_status', {agency, date: date(t, p.record_updated)}) : t('summary.p.no_status_undated', {agency}));
  else if (p.older) out.push(t('summary.p.older', {agency}));
  return out;
}

// ---- corridor --------------------------------------------------------------------------------------------------
/** One sentence: the states it runs through (the tiles give length, packages, dates and cost; the line under the
 *  title gives what kind of road it is and its other names). */
export function corridorSummary(c: CorridorView, t: T): string[] {
  return c.states?.length ? [t('summary.c.through', {where: list(t, c.states)})] : [];
}

export type Qa = {key: string; q: string; a: string; sources: Src[]};
/**
 * Corridor questions the data answers, each in one short sentence with its source. A question the data cannot answer
 * is left out, and so is one the top of the page already answers: "Is it open?" (the line under the key facts), "When
 * will it be finished?" and "What does it cost?" (the tiles). That leaves who builds it.
 * `builders`: company → number of works packages it builds (from the packages' own pages).
 */
export function corridorQuestions(c: CorridorView, t: T, x: {worksPk: CorridorPackage[]; isOpen: (p: CorridorPackage) => boolean; isDone: (p: CorridorPackage) => boolean; reg: Src[]; builders: Map<string, number>; builderKnown: number; builderSrc: Src[]}): Qa[] {
  const out: Qa[] = [];
  const name = theName(t, c.name);
  const n = x.worksPk.length;
  if (x.builders.size) {
    const ranked = [...x.builders].sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]));
    let a: string;
    if (ranked.length === 1 && x.builderKnown === n) a = t('faq.builder_one', {names: ranked[0][0]});
    else {
      const top = ranked.slice(0, 3).map(([name, k]) => t('faq.builder_pk', {name, n: k}));
      const names = ranked.length > 3 ? t('faq.builder_more', {names: top.join(t('list.comma')), n: ranked.length - 3}) : list(t, top);
      a = t('faq.builder_many', {count: num(ranked.length), names, known: num(x.builderKnown), n: num(n)});
      if (ranked.length === 1) a = t('faq.builder_one_some', {names: top[0], known: num(x.builderKnown), n: num(n)});
    }
    out.push({key: 'builder', q: t('faq.builder_q', {name}), a, sources: x.builderSrc.slice(0, 2)});
  }
  return out;
}

// ---- metro line ------------------------------------------------------------------------------------------------
/** How much of the line runs and how many stations: the tiles give status, dates, cost and work done. */
export function metroSummary(l: MetroLine, t: T): string[] {
  const out: string[] = [];
  const f = l.facts;
  if (f.open_km !== null && f.open_km !== undefined && f.length_km) out.push(t('summary.m.open_km', {open: kmText(f.open_km), total: kmText(f.length_km)}));
  else if (f.length_km) out.push(t('summary.m.length', {km: kmText(f.length_km)}));
  if (f.stations) out.push(t('summary.m.stations', {n: f.stations}));
  return out;
}
