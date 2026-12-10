// A builder's page body (app/(en)/builder/[slug]/page.tsx renders it; on a build with other languages the in-page
// language choice renders it again in the browser, components/lang/long-tail.tsx). Reads no build files: the page puts
// what it needs into the model. Firm, project and agency names are the lists' own and stay as written.
import Link from '@/components/link';
import {num, date, money, list, dots, type T} from '@/i18n';
import {PageFrame, PageHead, AsOf, NextSteps, More, Fold} from '@/components/frame/frame';
import {SrcLinks} from '@/components/evidence';
import {External} from '@/components/icons';
import {linkTitle} from '@/components/firms/firms';
import {Tiles, StatusBar, segments, Columns, HBars, type Tile, type HRow, type Col} from '@/components/firms/viz';
import {agencyHref, builderHref, latestDate, perYear, yearSeries, builderStats, ownCr, BUCKETS, type Builder, type Builders, type BuilderItem} from '@/lib/firms-data';
import {HubMotion} from '@/components/hubs/hub-motion';
import type {HereProps} from '@/components/chrome';
import type {NewsRow} from '@/lib/news-types';
import {InTheNews} from '@/components/news/in-the-news';
import '@/components/hubs/hubs.css';

// One builder (contract 2.21, builders_export.py) as figures first: stat tiles, where its contracts stand, the
// agencies it works for, its states and its contracts per year; then the contracts, grouped by status (being built
// open, the rest folded), each with a link to its list. Lateness only when config/builders.toml says so.
export type BuilderModel = {
  b: Builder;
  /** the lists its contracts come from (builders.json `sources`, the ones this builder's contracts name) */
  sources: Builders['sources'];
  /** its joint-venture partners' names (builders.json `names`) */
  names: Record<string, string>;
  settings: Builders['settings'];
  /** builders.json as_of */
  asOf: string;
  /** agency key -> its label, for the agencies that have a page (/agency/<key>/) */
  agencies: Record<string, string>;
  /** state name -> its hub page, when it has one */
  states: Record<string, string | null>;
  meta: {as_of: string; data_mode: string};
  ld: unknown;
  here: HereProps;
  /** the approved news articles that name this builder (lib/news.ts newsForBuilder; English only for now) */
  news?: NewsRow[] | null;
};

const BARS = 10;
const YEARS = 10;

const agencyLabel = (m: BuilderModel, k: string) => m.agencies[k] ?? k;

/** One contract, compact: the project (a link when it has a page), one meta line, and its list as a small link. */
function Contract({m, i, t}: {m: BuilderModel; i: BuilderItem; t: T}) {
  const src = m.sources[i.src];
  const partners = i.partners.map((s) => m.names[s]).filter(Boolean);
  const jv = i.jv ? (partners.length ? t('firms.jv_with', {names: list(t, partners)}) : t('firms.jv')) : null;
  const name = linkTitle(t, i.link, i.project);
  // a joint venture's contract: its full value, and the builder's own share where the firm has published one
  const share = i.jv && i.share && i.cr ? t('firms.jv_share', {pct: num(Math.round(i.share * 100)), amount: money(t, Math.round(i.cr * i.share * 1e7), true)}) : null;
  const meta = [agencyLabel(m, i.agency), i.states.length ? i.states.map((s) => t.place(s)).join(t('list.comma')) : null, i.km ? t('browse.km', {km: num(i.km, i.km % 1 ? 1 : 0)}) : null, i.cr ? money(t, Math.round(i.cr * 1e7), true) : null, share, i.date ? t('firms.awarded_on', {date: date(t, i.date)}) : null, i.work === 'small' ? t('firms.small') : null, jv];
  const url = i.url ?? src?.url ?? null;
  const srcName = t('firms.v.src_link', {source: t('firms.src.' + i.src), date: i.as_of ? date(t, i.as_of) : '–'});
  return (
    <li className="fv-citem" data-slot="contract">
      <span className="fv-cname" title={name.length > 110 ? name : undefined}>
        {i.link ? (
          <Link prefetch={false} href={i.link.href}>
            {name}
          </Link>
        ) : (
          name
        )}
      </span>
      <span className="fv-cmeta">{dots(t, meta)}</span>
      {url ? (
        <span className="fv-csrc">
          <a href={url} target="_blank" rel="noopener noreferrer" aria-label={srcName} title={srcName} data-slot="contract-source">
            <External />
          </a>
        </span>
      ) : null}
    </li>
  );
}

export default function BuilderBody({m, t}: {m: BuilderModel; t: T}) {
  const {b} = m;
  const st = builderStats(b);
  const sources = b.sources.map((k) => {
    const src = m.sources[k];
    const mine = b.items.filter((i) => i.src === k);
    const urls = new Map<string, number>();
    for (const i of mine) if (i.url) urls.set(i.url, (urls.get(i.url) ?? 0) + 1);
    const url = [...urls].sort((x, y) => y[1] - x[1])[0]?.[0] ?? src?.url ?? null;
    return {label: t('firms.src.' + k), url, date: latestDate(mine.map((i) => i.as_of)), title: src?.label ?? null};
  });
  const asOf = latestDate(sources.map((x) => x.date));
  const tiles: Tile[] = [
    {key: 'contracts', label: t('firms.v.t_contracts'), value: num(b.contracts), note: b.jv ? t('firms.jv') + ': ' + num(b.jv) : null},
    {key: 'building', label: t('firms.v.t_building'), value: num(st.building)},
    {key: 'done', label: t('firms.v.t_done'), value: num(st.done)},
    ...(b.km.km ? [{key: 'km', label: t('firms.v.t_km'), value: t('browse.km', {km: num(Math.round(b.km.km))}), note: t('firms.v.t_km_note', {n: num(b.km.n), total: num(b.contracts)})}] : []),
    ...(b.value.cr || b.value.jv_cr ? [{key: 'value', label: t('firms.v.t_value'), value: b.value.cr ? money(t, b.value.cr * 1e7, true) : null, note: [b.value.cr ? t('firms.v.t_value_note', {n: num(b.value.n), total: num(b.contracts)}) : null, b.value.jv_cr ? t('firms.v.jv_value_note', {n: num(b.value.jv_n ?? 0), amount: money(t, b.value.jv_cr * 1e7, true)}) : null].filter(Boolean).join(t('list.stop') + t('summary.join'))}] : []),
    ...(m.settings.builder_lateness && b.late && b.late.of ? [{key: 'late', label: t('firms.late_title'), value: num(b.late.late), note: t('firms.late_builder', {late: num(b.late.late), of: num(b.late.of)}), tone: 'late' as const}] : []),
  ];
  const agencyRows: HRow[] = b.agencies.slice(0, BARS).map((a) => ({key: a.key, label: agencyLabel(m, a.key), href: m.agencies[a.key] ? agencyHref(a.key) : null, value: a.n, text: num(a.n)}));
  const stateRows: HRow[] = b.states.slice(0, BARS).map((s) => ({key: s.name, label: t.place(s.name), href: m.states[s.name] ?? null, value: s.n, text: num(s.n)}));
  const restStates = b.states.slice(BARS).reduce((x, s) => x + s.n, 0);
  if (restStates) stateRows.push({key: '_other', label: t('firms.v.other_states'), value: restStates, text: num(restStates), tone: 'muted', total: true});
  const y = yearSeries(perYear(b.items.map((i) => ({date: i.date, cr: ownCr(i)}))), m.asOf, YEARS);
  const yearCols: Col[] = y.keys.map((k) => ({key: k, label: k, value: y.count(k)}));
  const valueCols: Col[] = y.keys.map((k) => ({key: k, label: k, value: Math.round(y.value(k)), text: num(Math.round(y.value(k)))}));
  // contracts by where they stand: being built open, the rest folded under their heading and count
  const groups = BUCKETS.map((k) => ({k, items: b.items.filter((i) => i.status === k)})).filter((g) => g.items.length);
  const groupSources = (items: BuilderItem[]) => [...new Set(items.map((i) => i.src))].map((k) => t('firms.src.' + k)).join(t('list.comma'));
  const about = [
    b.also_written.length ? {key: 'also', label: t('firms.also_written'), body: list(t, b.also_written)} : null,
    b.project_companies.length ? {key: 'spv', label: t('firms.project_companies'), body: list(t, b.project_companies)} : null,
    b.orders.n ? {key: 'orders', label: t('firms.orders_label'), body: t('firms.orders_line', {n: num(b.orders.n), amount: money(t, b.orders.cr ? b.orders.cr * 1e7 : null, true)})} : null,
  ].filter((x): x is {key: string; label: string; body: string} => !!x);
  const top = b.agencies[0]?.key;
  const topAgency = top && m.agencies[top] ? {slug: top, label: m.agencies[top]} : null;
  return (
    <PageFrame here={m.here} t={t} asOf={m.asOf || m.meta.as_of} fixture={m.meta.data_mode === 'fixture'} ld={m.ld}>
      <PageHead t={t} crumbs={[{slug: '', name: t('firms.nav_builders'), href: builderHref()}]} here={b.name} title={b.name} answer={[]} />
      <HubMotion />
      <Tiles t={t} tiles={tiles} label={t('frame.facts_label')} />
      <AsOf>
        {t('frame.source')}: <SrcLinks sources={sources} t={t} max={4} label />
        {asOf ? t('list.dot') + t('frame.note.as_of', {date: date(t, asOf)}) : null}
      </AsOf>
      <section className="f-sec" aria-labelledby="s-standing" data-slot="builder-standing">
        <h2 id="s-standing">{t('firms.status_title')}</h2>
        <StatusBar t={t} segs={segments(b.by_status)} />
      </section>
      <div className="fv-grid" data-slot="builder-charts">
        <HBars id="c-agencies" title={t('firms.v.works_for_chart')} rows={agencyRows} />
        {b.states.length ? <HBars id="c-states" title={t('firms.v.states_contracts')} rows={stateRows} /> : null}
        {y.total ? <Columns id="c-awards" t={t} title={t('firms.v.awards_title')} cols={yearCols} note={t('firms.v.awards_note', {n: num(y.total), before: num(y.before), year: String(y.first)})} /> : null}
        {y.withValue >= 3 ? <Columns id="c-award-value" t={t} title={t('firms.v.awards_value_title')} cols={valueCols} note={t('firms.v.awards_value_note', {n: num(y.withValue), total: num(y.inRange)})} /> : null}
      </div>
      <section className="f-sec" aria-labelledby="s-contracts" data-slot="builder-contracts">
        <h2 id="s-contracts">
          {t('firms.contracts_title')} <span className="count">{num(b.contracts)}</span>
        </h2>
        {groups.map((g) => (
          <details key={g.k} className="fv-group" data-slot={'group-' + g.k} open={g.k === 'building' || groups.length === 1 || undefined}>
            <summary>
              <h3>{t('firms.s.' + g.k)}</h3> <span className="count">{num(g.items.length)}</span>
            </summary>
            <p className="fv-gsrc">
              {t('firms.v.group_sources')}: {groupSources(g.items)}
            </p>
            <ul className="fv-clist">
              {g.items.map((i, n) => (
                <Contract key={n} m={m} i={i} t={t} />
              ))}
            </ul>
          </details>
        ))}
      </section>
      {about.length ? (
        <section className="f-sec f-about" aria-labelledby="s-about">
          <h2 id="s-about">{t('firms.about_title')}</h2>
          <dl>
            {about.map((r) => (
              <div key={r.key}>
                <dt>{r.label}</dt>
                <dd>
                  <span>{r.body}</span>
                </dd>
              </div>
            ))}
          </dl>
        </section>
      ) : null}
      <InTheNews rows={m.news} />
      <More t={t}>
        <Fold title={t('frame.more.notes')}>
          <ul className="f-notes">
            <li>{t('firms.builders_rule', {min: num(m.settings.min_contracts)})}</li>
            <li>{t('firms.notes_status')}</li>
            <li>{t('firms.value_line', {amount: money(t, (b.value.cr ?? 0) * 1e7, true), n: num(b.value.n), total: num(b.contracts)})}</li>
            <li>{t('firms.notes_names')}</li>
          </ul>
        </Fold>
      </More>
      <NextSteps
        t={t}
        items={[{href: builderHref(), label: t('firms.next_all_builders')}, topAgency ? {href: agencyHref(topAgency.slug), label: t('firms.next_agency', {agency: topAgency.label})} : null, {href: agencyHref(), label: t('firms.next_agencies')}]}
      />
    </PageFrame>
  );
}
