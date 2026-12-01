import type {Metadata} from 'next';
import {notFound} from 'next/navigation';
import Link from '@/components/link';
import {num, date, money, list, dots} from '@/i18n';
import {getMeta} from '@/lib/data';
import {pageMeta, pageLd, describe} from '@/lib/seo';
import {PageFrame, PageHead, AsOf, NextSteps, More, Fold} from '@/components/frame/frame';
import {SrcLinks} from '@/components/evidence';
import {External} from '@/components/icons';
import {linkTitle} from '@/components/firms/firms';
import {Tiles, StatusBar, segments, Columns, HBars, type Tile, type HRow, type Col} from '@/components/firms/viz';
import {getBuilders, getBuilder, getAgencies, builderHref, agencyHref, bucketParts, latestDate, perYear, yearSeries, builderStats, BUCKETS, type Builder, type BuilderItem} from '@/lib/firms';
import {getHub} from '@/lib/hub';
import {slugOf, stateHref} from '@/lib/paths';
import {pageT, pageLocale} from '@/i18n/page';
import {here} from '@/lib/lang-links';
import {HubMotion} from '@/components/hubs/hub-motion';
import '@/components/hubs/hubs.css';

// One builder (contract 2.21, builders_export.py) as figures first: stat tiles, where its contracts stand, the
// agencies it works for, its states and its contracts per year; then the contracts, grouped by status (being built
// open, the rest folded), each with a link to its list. Lateness only when config/builders.toml says so. English only,
// like the NH pages (docs/i18n/site.md).
export const dynamicParams = false;
const t = pageT;
const BARS = 10;
const YEARS = 10;

export function generateStaticParams() {
  // an export without builder data still needs one path: a placeholder 404 that scripts/postbuild.mjs removes
  const rows = getBuilders().rows.map((b) => ({slug: b.slug}));
  return rows.length ? rows : [{slug: '_none'}];
}

const agencyLabel = (k: string) => getAgencies().rows.find((r) => r.slug === k)?.label ?? k;
function seo(b: Builder) {
  const parts = [t('firms.contracts', {n: b.contracts}), ...bucketParts(t, b.by_status, ['building', 'done'])];
  return {
    titles: [t('firms.builder_title', {name: b.name}), t('firms.builder_title_short', {name: b.name}), b.name],
    description: describe(t('firms.builder_desc', {name: b.name, parts: list(t, parts), agencies: list(t, b.agencies.slice(0, 3).map((a) => agencyLabel(a.key)))})),
  };
}

export async function generateMetadata({params}: {params: Promise<{slug: string; lang?: string}>}): Promise<Metadata> {
  const {slug, lang} = await params;
  pageLocale(lang);
  const b = getBuilder(slug);
  if (!b) return {};
  return pageMeta({...seo(b), path: builderHref(slug)});
}

/** One contract, compact: the project (a link when it has a page), one meta line, and its list as a small link. */
function Contract({i}: {i: BuilderItem}) {
  const B = getBuilders();
  const src = B.sources[i.src];
  const partners = i.partners.map((s) => B.names[s]).filter(Boolean);
  const jv = i.jv ? (partners.length ? t('firms.jv_with', {names: list(t, partners)}) : t('firms.jv')) : null;
  const name = linkTitle(t, i.link, i.project);
  const meta = [agencyLabel(i.agency), i.states.length ? i.states.map((s) => t.place(s)).join(', ') : null, i.km ? t('browse.km', {km: num(i.km, i.km % 1 ? 1 : 0)}) : null, i.cr ? money(t, Math.round(i.cr * 1e7), true) : null, i.date ? t('firms.awarded_on', {date: date(t, i.date)}) : null, i.work === 'small' ? t('firms.small') : null, jv];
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

export default async function BuilderPage({params}: {params: Promise<{slug: string; lang?: string}>}) {
  const {slug, lang} = await params;
  pageLocale(lang);
  const b = getBuilder(slug);
  if (!b) notFound();
  const B = getBuilders();
  const meta = getMeta();
  const st = builderStats(b);
  const sources = b.sources.map((k) => {
    const src = B.sources[k];
    const mine = b.items.filter((i) => i.src === k);
    const urls = new Map<string, number>();
    for (const i of mine) if (i.url) urls.set(i.url, (urls.get(i.url) ?? 0) + 1);
    const url = [...urls].sort((x, y) => y[1] - x[1])[0]?.[0] ?? src?.url ?? null;
    return {label: t('firms.src.' + k), url, date: latestDate(mine.map((i) => i.as_of)), title: src?.label ?? null};
  });
  const asOf = latestDate(sources.map((x) => x.date));
  const desc = seo(b).description;
  const tiles: Tile[] = [
    {key: 'contracts', label: t('firms.v.t_contracts'), value: num(b.contracts), note: b.jv ? t('firms.jv') + ': ' + num(b.jv) : null},
    {key: 'building', label: t('firms.v.t_building'), value: num(st.building)},
    {key: 'done', label: t('firms.v.t_done'), value: num(st.done)},
    ...(b.km.km ? [{key: 'km', label: t('firms.v.t_km'), value: t('browse.km', {km: num(Math.round(b.km.km))}), note: t('firms.v.t_km_note', {n: num(b.km.n), total: num(b.contracts)})}] : []),
    ...(b.value.cr ? [{key: 'value', label: t('firms.v.t_value'), value: money(t, b.value.cr * 1e7, true), note: t('firms.v.t_value_note', {n: num(b.value.n), total: num(b.contracts)})}] : []),
    ...(B.settings.builder_lateness && b.late && b.late.of ? [{key: 'late', label: t('firms.late_title'), value: num(b.late.late), note: t('firms.late_builder', {late: num(b.late.late), of: num(b.late.of)}), tone: 'late' as const}] : []),
  ];
  const agencyRows: HRow[] = b.agencies.slice(0, BARS).map((a) => {
    const ag = getAgencies().rows.find((r) => r.slug === a.key);
    return {key: a.key, label: ag?.label ?? a.key, href: ag ? agencyHref(ag.slug) : null, value: a.n, text: num(a.n)};
  });
  const stateRows: HRow[] = b.states.slice(0, BARS).map((s) => {
    const sl = slugOf(s.name);
    return {key: s.name, label: t.place(s.name), href: getHub(sl)?.total ? stateHref(sl) : null, value: s.n, text: num(s.n)};
  });
  const restStates = b.states.slice(BARS).reduce((x, s) => x + s.n, 0);
  if (restStates) stateRows.push({key: '_other', label: t('firms.v.other_states'), value: restStates, text: num(restStates), tone: 'muted', total: true});
  const y = yearSeries(perYear(b.items), B.as_of, YEARS);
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
  const topAgency = getAgencies().rows.find((a) => a.slug === b.agencies[0]?.key);
  return (
    <PageFrame here={here(builderHref(slug))} t={t} asOf={B.as_of || meta.as_of} fixture={meta.data_mode === 'fixture'} ld={pageLd({path: builderHref(slug), name: b.name, description: desc, crumbs: [{name: t('firms.nav_builders'), path: builderHref()}], type: 'CollectionPage'})}>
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
                <Contract key={n} i={i} />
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
      <More t={t}>
        <Fold title={t('frame.more.notes')}>
          <ul className="f-notes">
            <li>{t('firms.builders_rule', {min: num(B.settings.min_contracts)})}</li>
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
