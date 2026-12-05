// The builders' hub body (app/(en)/builders/page.tsx renders it; on a build with other languages the in-page language
// choice renders it again in the browser, components/lang/long-tail.tsx). Reads no build files: the page puts what it
// needs into the model. Firm and agency names are the lists' own and stay as written.
import {Fragment} from 'react';
import Link, {withBase} from '@/components/link';
import {num, date, money, type T} from '@/i18n';
import {PageFrame, PageHead, AsOf, NextSteps} from '@/components/frame/frame';
import {SrcLinks} from '@/components/evidence';
import {HBars, InlineBar} from '@/components/firms/viz';
import {TableTools} from '@/components/firms/table-tools';
import {builderHref, agencyHref, type builderStats} from '@/lib/firms-data';
import {BuilderRace} from '@/components/hubs/builder-race';
import {HubMotion} from '@/components/hubs/hub-motion';
import type {HereProps} from '@/components/chrome';
import '@/components/hubs/hubs.css';

// Every builder with a page (/builder/<slug>/) as a leaderboard: one row per builder (sortable; a name search and
// agency / state filters), the contracts with an inline bar; two charts above it (most contracts, most work being
// built). Registered companies with at least `min_contracts` works contracts in official lists (config/builders.toml);
// everyone else is a count, never a name.
export type BuildersRow = {slug: string; name: string; contracts: number; /** agency keys, most contracts first */ agencies: string[]; /** state names */ states: string[]; s: ReturnType<typeof builderStats>};
export type BuildersModel = {
  /** most contracts first (the data's order) */
  rows: BuildersRow[];
  /** agency key -> its label, for the agencies that have a page (/agency/<key>/) */
  agencies: Record<string, string>;
  /** the lists the builders' contracts come from */
  sources: {key: string; url: string | null; date: string | null; title: string}[];
  /** the latest date of those lists */
  asOf: string | null;
  /** builders.json as_of */
  dataAsOf: string;
  /** contracts held by firms not named here */
  held: number;
  minContracts: number;
  contracts: number;
  /** the race's frames (the page's raceData) */
  race: {years: string[]; rows: {slug: string; name: string; v: number[]}[]; used: number; all: number; from: string};
  /** joint-venture contracts being built with no published share (each once): left out of "being built" values */
  jvApart: {n: number; cr: number} | null;
  meta: {as_of: string; data_mode: string};
  ld: unknown;
  here: HereProps;
};

const TOP = 15;

export default function BuildersBody({m, t}: {m: BuildersModel; t: T}) {
  const {rows} = m;
  const label = (k: string) => m.agencies[k] ?? k;
  const sources = m.sources.map((s) => ({label: t('firms.src.' + s.key), url: s.url, date: s.date, title: s.title}));
  const maxContracts = Math.max(0, ...rows.map((r) => r.contracts));
  const byValue = rows.filter((r) => r.s.crBuilding).sort((a, b) => (b.s.crBuilding ?? 0) - (a.s.crBuilding ?? 0)).slice(0, TOP);
  // the filters: the agencies and states the builders work in, most builders first
  const agencyN = new Map<string, number>();
  const stateN = new Map<string, number>();
  for (const r of rows) {
    for (const a of r.agencies) agencyN.set(a, (agencyN.get(a) ?? 0) + 1);
    for (const s of r.states) stateN.set(s, (stateN.get(s) ?? 0) + 1);
  }
  const agencyOpts = [...agencyN].sort((a, b) => b[1] - a[1]).map(([k]) => ({value: k, label: label(k)}));
  // a state filter value is its index in this list (short attributes on 200 rows)
  const stateNames = [...stateN.keys()].sort((a, b) => a.localeCompare(b));
  const stateIx = new Map(stateNames.map((k, i) => [k, String(i)]));
  const stateOpts = stateNames.map((k) => ({value: stateIx.get(k)!, label: t.place(k)}));
  const race = {years: m.race.years, rows: m.race.rows.map((r) => ({...r, href: withBase(t.href(builderHref(r.slug)))}))};
  const cols = [
    {key: 'contracts', label: t('firms.v.col_contracts')},
    {key: 'building', label: t('firms.v.col_building')},
    {key: 'done', label: t('firms.v.col_done')},
    {key: 'cancelled', label: t('firms.v.col_cancelled')},
    {key: 'km', label: t('firms.v.col_km')},
    {key: 'cr', label: t('firms.v.col_cost')},
  ];
  return (
    <PageFrame here={m.here} t={t} asOf={m.dataAsOf || m.meta.as_of} fixture={m.meta.data_mode === 'fixture'} ld={m.ld}>
      <PageHead t={t} crumbs={[]} here={t('firms.nav_builders')} title={t('firms.builders_h1')} answer={[{text: t('firms.builders_count', {n: rows.length})}, {text: t('firms.contracts', {n: m.contracts})}]} />
      <HubMotion count="main .f-answer > span > span > span" />
      <AsOf>
        {t('frame.source')}: <SrcLinks sources={sources} t={t} max={5} label />
        {m.asOf ? t('list.dot') + t('frame.note.as_of', {date: date(t, m.asOf)}) : null}
      </AsOf>
      {race.rows.length >= 3 ? (
        <>
          <BuilderRace data={race} unit={t('w2h.br.unit', {from: m.race.from})} />
          <p className="fv-note br-note" data-slot="race-note">
            {t('w2h.br.note', {used: num(m.race.used), all: num(m.race.all), from: m.race.from})}
          </p>
        </>
      ) : null}
      <div className="fv-grid" data-slot="builders-charts">
        <HBars id="c-top-contracts" title={t('firms.v.top_contracts')} rows={rows.slice(0, TOP).map((r) => ({key: r.slug, label: r.name, href: builderHref(r.slug), value: r.contracts, text: num(r.contracts)}))} />
        <HBars
          id="c-top-value"
          title={t('firms.v.top_value')}
          rows={byValue.map((r) => ({key: r.slug, label: r.name, href: builderHref(r.slug), value: r.s.crBuilding ?? 0, text: num(Math.round(r.s.crBuilding ?? 0))}))}
          note={[t('firms.v.top_value_note'), m.jvApart ? t('firms.v.top_value_jv', {n: num(m.jvApart.n), amount: money(t, m.jvApart.cr * 1e7, true)}) : null].filter(Boolean).join(' ')}
        />
      </div>
      <section className="f-sec" aria-labelledby="s-builders" data-slot="builders">
        <h2 id="s-builders">
          {t('firms.builders_list')} <span className="count">{num(rows.length)}</span>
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
              {rows.map((r) => (
                <tr
                  key={r.slug}
                  data-row=""
                  data-agencies={r.agencies.join(' ')}
                  data-states={r.states.map((x) => stateIx.get(x)).join(' ')}
                  data-v-contracts={r.contracts}
                  data-v-building={r.s.building}
                  data-v-done={r.s.done}
                  data-v-cancelled={r.s.cancelled}
                  data-v-km={r.s.km ? Math.round(r.s.km) : -1}
                  data-v-cr={r.s.crBuilding ? Math.round(r.s.crBuilding) : -1}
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
                  <td>{num(r.s.building)}</td>
                  <td>{num(r.s.done)}</td>
                  <td className={r.s.cancelled ? 'is-late' : undefined}>{num(r.s.cancelled)}</td>
                  <td>{r.s.km ? num(Math.round(r.s.km)) : '–'}</td>
                  <td>{r.s.crBuilding ? num(Math.round(r.s.crBuilding)) : '–'}</td>
                  <td>
                    {r.agencies.slice(0, 2).map((a, i) => (
                      <Fragment key={a}>
                        {i ? t('list.comma') : null}
                        {m.agencies[a] ? (
                          <Link prefetch={false} href={agencyHref(a)} className="fv-plain">
                            {m.agencies[a]}
                          </Link>
                        ) : (
                          a
                        )}
                      </Fragment>
                    ))}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        {m.held ? (
          <p className="fv-note" data-slot="builders-held">
            {t('firms.v.not_named_line', {contracts: num(m.held), min: num(m.minContracts)})}
          </p>
        ) : null}
        <p className="fv-note" data-slot="builders-rule">
          {t('firms.builders_rule', {min: num(m.minContracts)})} {t('firms.v.top_value_note')}
          {m.jvApart ? <> {t('firms.v.top_value_jv', {n: num(m.jvApart.n), amount: money(t, m.jvApart.cr * 1e7, true)})}</> : null}
        </p>
      </section>
      <NextSteps t={t} items={[Object.keys(m.agencies).length ? {href: agencyHref(), label: t('firms.next_agencies')} : null, {href: '/highways/', label: t('browse.footer_link')}, {href: '/metro/', label: t('nav.metro')}]} />
    </PageFrame>
  );
}
