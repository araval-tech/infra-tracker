import type {Metadata} from 'next';
import {num, MULTI} from '@/i18n';
import {getMeta} from '@/lib/data';
import {pageMeta, pageLd, fixedDesc, inPageTitles, inPageNames} from '@/lib/seo';
import {getBuilders, getAgencies, builderHref, latestDate, builderStats, ownCr} from '@/lib/firms';
import {pageT, pageLocale} from '@/i18n/page';
import {here} from '@/lib/lang-links';
import BuildersBody, {type BuildersModel} from '@/views/builders-body';
import {LongTail} from '@/generated/long-tail';

// Every builder with a page (/builder/<slug>/) as a leaderboard: the page body is src/views/builders-body.tsx. No copy
// per language (firm names are the content; docs/i18n/site.md): with other languages in the build, the header's
// language choice renders the body again in the reader's language, in place (components/lang/long-tail.tsx).
const t = pageT;
const RACE_YEARS = 11; // the race: the last 11 years of awards (older years are thin in the lists)
const RACE_TOP = 10;

/** The race's frames: per builder, the published value of the contracts awarded to it (award date and value both
 *  in its list), added up year by year over the window. Only builders that reach the top ten in some year run. */
function raceData(asOf: string): BuildersModel['race'] {
  const B = getBuilders();
  const end = Number(asOf.slice(0, 4)) || new Date().getFullYear();
  const years = Array.from({length: RACE_YEARS}, (_, i) => String(end - RACE_YEARS + 1 + i));
  let used = 0;
  let all = 0;
  const rows = B.rows.map((r) => {
    const per = years.map(() => 0);
    for (const i of r.items) {
      all++;
      const y = years.indexOf((i.date ?? '').slice(0, 4));
      const own = ownCr(i);
      if (y < 0 || !own) continue;
      per[y] += own;
      used++;
    }
    let acc = 0;
    return {slug: r.slug, name: r.name, v: per.map((x) => Math.round((acc += x) * 100) / 100)};
  });
  const top = new Set<number>();
  years.forEach((_, y) => [...rows.keys()].sort((a, b) => rows[b].v[y] - rows[a].v[y]).slice(0, RACE_TOP).forEach((k) => rows[k].v[y] > 0 && top.add(k)));
  return {years, rows: [...top].map((k) => rows[k]), used, all, from: years[0]};
}
/** Joint-venture contracts being built with no published share: never in a builder's "being built" value, so the
 *  ranking says how much is left out (each contract once, though every partner lists it; 06-Dec-2026: Rs 39,663 crore). */
function jvApart(): BuildersModel['jvApart'] {
  const seen = new Map<string, number>();
  for (const r of getBuilders().rows)
    for (const i of r.items)
      if (i.status === 'building' && i.jv && i.cr && ownCr(i) == null) seen.set([i.agency, i.id ?? i.project, i.cr, i.date].join('|'), i.cr);
  const cr = [...seen.values()].reduce((a, b) => a + b, 0);
  return cr ? {n: seen.size, cr: Math.round(cr * 100) / 100} : null;
}
const description = () => {
  const B = getBuilders();
  return fixedDesc(t('firms.builders_desc', {n: num(B.rows.length), min: num(B.settings.min_contracts)}));
};
const titles = () => [t('firms.builders_title'), t('firms.builders_h1')];

export async function generateMetadata({params}: {params: Promise<{lang?: string}>}): Promise<Metadata> {
  pageLocale((await params).lang);
  return pageMeta({titles: titles(), description: description(), path: builderHref()});
}

/** Everything the page body shows, worked out here at build time (the body itself reads no build files). */
function buildersModel(): BuildersModel {
  const B = getBuilders();
  const meta = getMeta();
  const h = B.held_back.contracts;
  return {
    rows: B.rows.map((r) => ({slug: r.slug, name: r.name, contracts: r.contracts, agencies: r.agencies.map((a) => a.key), states: r.states.map((s) => s.name), s: builderStats(r)})),
    agencies: Object.fromEntries(getAgencies().rows.map((a) => [a.slug, a.label])),
    sources: Object.entries(B.sources)
      .filter(([k]) => B.rows.some((r) => r.sources.includes(k)))
      .map(([key, s]) => ({key, url: s.url, date: s.as_of, title: s.label})),
    asOf: latestDate(Object.values(B.sources).map((s) => s.as_of)) ?? B.as_of,
    dataAsOf: B.as_of,
    held: (h.below_threshold ?? 0) + (h.not_registered ?? 0) + (h.common_name ?? 0) + (h.person_named ?? 0),
    minContracts: B.settings.min_contracts,
    contracts: B.totals.contracts,
    race: raceData(B.as_of || meta.as_of),
    jvApart: jvApart(),
    meta: {as_of: meta.as_of, data_mode: meta.data_mode},
    ld: pageLd({path: builderHref(), name: t('firms.builders_h1'), description: description(), type: 'CollectionPage'}),
    here: here(builderHref()),
  };
}

export default async function BuildersIndex({params}: {params: Promise<{lang?: string}>}) {
  pageLocale((await params).lang);
  const m = buildersModel();
  const body = <BuildersBody m={m} t={t} />;
  return MULTI ? (
    <LongTail kind="builders" model={{...m, ld: null}} names={inPageNames(m)} titles={inPageTitles(titles)}>
      {body}
    </LongTail>
  ) : (
    body
  );
}
