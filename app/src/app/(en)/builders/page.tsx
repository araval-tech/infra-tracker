import type {Metadata} from 'next';
import {Fragment} from 'react';
import Link from '@/components/link';
import {num, date} from '@/i18n';
import {getMeta} from '@/lib/data';
import {pageMeta, pageLd, fixedDesc} from '@/lib/seo';
import {PageFrame, PageHead, AsOf, NextSteps} from '@/components/frame/frame';
import {SrcLinks} from '@/components/evidence';
import {HBars, InlineBar} from '@/components/firms/viz';
import {TableTools} from '@/components/firms/table-tools';
import {getBuilders, getAgencies, builderHref, agencyHref, latestDate, builderStats} from '@/lib/firms';
import {pageT, pageLocale} from '@/i18n/page';
import {here} from '@/lib/lang-links';
import {withBase} from '@/components/link';
import {BuilderRace, type RaceData} from '@/components/hubs/builder-race';
import {HubMotion} from '@/components/hubs/hub-motion';
import '@/components/hubs/hubs.css';

// Every builder with a page (/builder/<slug>/) as a leaderboard: one row per builder (sortable; a name search and
// agency / state filters), the contracts with an inline bar; two charts above it (most contracts, most work being
// built). Registered companies with at least `min_contracts` works contracts in official lists (config/builders.toml);
// everyone else is a count, never a name. English only, like the NH pages (docs/i18n/site.md).
const t = pageT;
const TOP = 15;
const RACE_YEARS = 11; // the race: the last 11 years of awards (older years are thin in the lists)
const RACE_TOP = 10;

/** The race's frames: per builder, the published value of the contracts awarded to it (award date and value both
 *  in its list), added up year by year over the window. Only builders that reach the top ten in some year run. */
function raceData(asOf: string): RaceData & {used: number; all: number; from: string} {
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
      if (y < 0 || !i.cr) continue;
      per[y] += i.cr;
      used++;
    }
    let acc = 0;
    return {slug: r.slug, name: r.name, href: withBase(t.href(builderHref(r.slug))), v: per.map((x) => Math.round((acc += x) * 100) / 100)};
  });
  const top = new Set<number>();
  years.forEach((_, y) => [...rows.keys()].sort((a, b) => rows[b].v[y] - rows[a].v[y]).slice(0, RACE_TOP).forEach((k) => rows[k].v[y] > 0 && top.add(k)));
  return {years, rows: [...top].map((k) => rows[k]), used, all, from: years[0]};
}
const description = () => {
  const B = getBuilders();
  return fixedDesc(t('firms.builders_desc', {n: num(B.rows.length), min: num(B.settings.min_contracts)}));
};

export async function generateMetadata({params}: {params: Promise<{lang?: string}>}): Promise<Metadata> {
  pageLocale((await params).lang);
  return pageMeta({titles: [t('firms.builders_title'), t('firms.builders_h1')], description: description(), path: builderHref()});
}

export default async function BuildersIndex({params}: {params: Promise<{lang?: string}>}) {
  pageLocale((await params).lang);
  const B = getBuilders();
  const meta = getMeta();
  const A = getAgencies();
  const label = (k: string) => A.rows.find((a) => a.slug === k)?.label ?? k;
  const sources = Object.entries(B.sources)
    .filter(([k]) => B.rows.some((r) => r.sources.includes(k)))
    .map(([k, s]) => ({label: t('firms.src.' + k), url: s.url, date: s.as_of, title: s.label}));
  const asOf = latestDate(Object.values(B.sources).map((s) => s.as_of)) ?? B.as_of;
  const h = B.held_back.contracts;
  const heldContracts = (h.below_threshold ?? 0) + (h.not_registered ?? 0) + (h.common_name ?? 0) + (h.person_named ?? 0);
  const rows = B.rows.map((r) => ({r, s: builderStats(r)}));
  const race = raceData(B.as_of || meta.as_of);
  const maxContracts = Math.max(0, ...rows.map((x) => x.r.contracts));
  const byValue = rows.filter((x) => x.s.crBuilding).sort((a, b) => (b.s.crBuilding ?? 0) - (a.s.crBuilding ?? 0)).slice(0, TOP);
  // the filters: the agencies and states the builders work in, most builders first
  const agencyN = new Map<string, number>();
  const stateN = new Map<string, number>();
  for (const {r} of rows) {
    for (const a of r.agencies) agencyN.set(a.key, (agencyN.get(a.key) ?? 0) + 1);
    for (const s of r.states) stateN.set(s.name, (stateN.get(s.name) ?? 0) + 1);
  }
  const agencyOpts = [...agencyN].sort((a, b) => b[1] - a[1]).map(([k]) => ({value: k, label: label(k)}));
  // a state filter value is its index in this list (short attributes on 200 rows)
  const stateNames = [...stateN.keys()].sort((a, b) => a.localeCompare(b));
  const stateIx = new Map(stateNames.map((k, i) => [k, String(i)]));
  const stateOpts = stateNames.map((k) => ({value: stateIx.get(k)!, label: k}));
  const ag = new Map(A.rows.map((a) => [a.slug, a]));
  const cols = [
    {key: 'contracts', label: t('firms.v.col_contracts')},
    {key: 'building', label: t('firms.v.col_building')},
    {key: 'done', label: t('firms.v.col_done')},
    {key: 'cancelled', label: t('firms.v.col_cancelled')},
    {key: 'km', label: t('firms.v.col_km')},
    {key: 'cr', label: t('firms.v.col_cost')},
  ];
  return (
    <PageFrame here={here(builderHref())} t={t} asOf={B.as_of || meta.as_of} fixture={meta.data_mode === 'fixture'} ld={pageLd({path: builderHref(), name: t('firms.builders_h1'), description: description(), type: 'CollectionPage'})}>
      <PageHead t={t} crumbs={[]} here={t('firms.nav_builders')} title={t('firms.builders_h1')} answer={[{text: t('firms.builders_count', {n: B.rows.length})}, {text: t('firms.contracts', {n: B.totals.contracts})}]} />
      <HubMotion count="main .f-answer > span > span > span" />
      <AsOf>
        {t('frame.source')}: <SrcLinks sources={sources} t={t} max={5} label />
        {asOf ? t('list.dot') + t('frame.note.as_of', {date: date(t, asOf)}) : null}
      </AsOf>
      {race.rows.length >= 3 ? (
        <>
          <BuilderRace data={race} unit={t('w2h.br.unit', {from: race.from})} />
          <p className="fv-note br-note" data-slot="race-note">
            {t('w2h.br.note', {used: num(race.used), all: num(race.all), from: race.from})}
          </p>
        </>
      ) : null}
      <div className="fv-grid" data-slot="builders-charts">
        <HBars id="c-top-contracts" title={t('firms.v.top_contracts')} rows={rows.slice(0, TOP).map(({r}) => ({key: r.slug, label: r.name, href: builderHref(r.slug), value: r.contracts, text: num(r.contracts)}))} />
        <HBars
          id="c-top-value"
          title={t('firms.v.top_value')}
          rows={byValue.map(({r, s}) => ({key: r.slug, label: r.name, href: builderHref(r.slug), value: s.crBuilding ?? 0, text: num(Math.round(s.crBuilding ?? 0))}))}
          note={t('firms.v.top_value_note')}
        />
      </div>
      <section className="f-sec" aria-labelledby="s-builders" data-slot="builders">
        <h2 id="s-builders">
          {t('firms.builders_list')} <span className="count">{num(B.rows.length)}</span>
        </h2>
        <TableTools table="builders-table" total={rows.length} label={t('firms.v.search_label')} search agencies={agencyOpts} states={stateOpts} />
        <div className="fv-scroll" role="region" tabIndex={0} aria-label={t('firms.v.table_scroll', {name: t('firms.builders_list')})}>
          <table className="fv-table" id="builders-table">
            <thead>
              <tr>
                <th scope="col" data-key="name" aria-sort="none">
                  <button type="button" className="fv-sort">
                    {t('firms.v.col_builder')}
                  </button>
                </th>
                {cols.map((c) => (
                  <th key={c.key} scope="col" data-key={c.key} aria-sort={c.key === 'contracts' ? 'descending' : 'none'}>
                    <button type="button" className="fv-sort">
                      {c.label}
                    </button>
                  </th>
                ))}
                <th scope="col">{t('firms.v.col_works_for')}</th>
              </tr>
            </thead>
            <tbody>
              {rows.map(({r, s}) => (
                <tr
                  key={r.slug}
                  data-row=""
                  data-agencies={r.agencies.map((a) => a.key).join(' ')}
                  data-states={r.states.map((x) => stateIx.get(x.name)).join(' ')}
                  data-v-contracts={r.contracts}
                  data-v-building={s.building}
                  data-v-done={s.done}
                  data-v-cancelled={s.cancelled}
                  data-v-km={s.km ? Math.round(s.km) : -1}
                  data-v-cr={s.crBuilding ? Math.round(s.crBuilding) : -1}
                >
                  <td>
                    <Link prefetch={false} href={builderHref(r.slug)}>
                      {r.name}
                    </Link>
                  </td>
                  <td>
                    <span className="fv-barcell">
                      <span>{num(r.contracts)}</span>
                      <InlineBar value={r.contracts} max={maxContracts} />
                    </span>
                  </td>
                  <td>{num(s.building)}</td>
                  <td>{num(s.done)}</td>
                  <td className={s.cancelled ? 'is-late' : undefined}>{num(s.cancelled)}</td>
                  <td>{s.km ? num(Math.round(s.km)) : '–'}</td>
                  <td>{s.crBuilding ? num(Math.round(s.crBuilding)) : '–'}</td>
                  <td>
                    {r.agencies.slice(0, 2).map((a, i) => (
                      <Fragment key={a.key}>
                        {i ? ', ' : null}
                        {ag.has(a.key) ? (
                          <Link prefetch={false} href={agencyHref(a.key)} className="fv-plain">
                            {ag.get(a.key)!.label}
                          </Link>
                        ) : (
                          a.key
                        )}
                      </Fragment>
                    ))}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        {heldContracts ? (
          <p className="fv-note" data-slot="builders-held">
            {t('firms.v.not_named_line', {contracts: num(heldContracts), min: num(B.settings.min_contracts)})}
          </p>
        ) : null}
        <p className="fv-note" data-slot="builders-rule">
          {t('firms.builders_rule', {min: num(B.settings.min_contracts)})} {t('firms.v.top_value_note')}
        </p>
      </section>
      <NextSteps t={t} items={[A.rows.length ? {href: agencyHref(), label: t('firms.next_agencies')} : null, {href: '/highways/', label: t('browse.footer_link')}, {href: '/metro/', label: t('nav.metro')}]} />
    </PageFrame>
  );
}
