import type {Metadata} from 'next';
import {notFound} from 'next/navigation';
import Link from '@/components/link';
import {num, date, money, daySpan, list} from '@/i18n';
import {getMeta} from '@/lib/data';
import {pageMeta, pageLd, describe} from '@/lib/seo';
import {PageFrame, PageHead, AsOf, NextSteps, More, Fold} from '@/components/frame/frame';
import {SrcLink, SrcLinks} from '@/components/evidence';
import {RecordRow, linkTitle} from '@/components/firms/firms';
import {Tiles, StatusBar, segments, Columns, HBars, type Tile, type HRow, type Col} from '@/components/firms/viz';
import {getAgencies, getAgency, getBuilders, agencyHref, builderHref, bucketParts, agencySources, latestDate, yearSeries, type Agency} from '@/lib/firms';
import {getHub} from '@/lib/hub';
import {hasPage} from '@/lib/data';
import {slugOf, stateHref, stateRoadsHref, tendersHref} from '@/lib/paths';
import {pageT, pageLocale} from '@/i18n/page';
import {here} from '@/lib/lang-links';
import {HubMotion} from '@/components/hubs/hub-motion';
import '@/components/hubs/hubs.css';

// One agency (config/agencies.toml, contract 2.21), as figures first: stat tiles, where its projects stand (a status
// bar), how far past the due date its works are (a histogram), contracts per year, who builds for it, its states, its
// tenders; NHAI's own lists and NHIDCL's register where they exist. The lists that remain sit below the charts and the
// words are notes. Every block names its source and date.
export const dynamicParams = false;
const t = pageT;
const BARS = 10; // rows in a ranked bar chart before "other"
const YEARS = 10; // years in the awards-per-year charts

export function generateStaticParams() {
  // an export without agency data still needs one path: a placeholder 404 that scripts/postbuild.mjs removes
  const rows = getAgencies().rows.map((a) => ({slug: a.slug}));
  return rows.length ? rows : [{slug: '_none'}];
}

const words = (a: Agency) => (a.kind === 'metro' ? t('firms.lines', {n: a.records}) : t('firms.projects', {n: a.records}));
function seo(a: Agency) {
  const parts = [words(a), ...bucketParts(t, a.by_status, ['building', 'done', 'cancelled'])];
  return {
    titles: [t('firms.agency_title', {label: a.label}), t('firms.agency_title_short', {label: a.label}), a.label],
    description: describe(t('firms.agency_desc', {long: a.long, parts: list(t, parts)})),
  };
}
/** A page with one record and nothing else to say: kept for readers, out of search results (docs/seo.md). */
const thin = (a: Agency) => a.records <= 1 && !a.tenders?.live && !a.builders.length && !a.terminated.length;
const crore = (cr: number) => money(t, cr * 1e7, true);
const short = (days: number) => daySpan(t, days);

export async function generateMetadata({params}: {params: Promise<{slug: string; lang?: string}>}): Promise<Metadata> {
  const {slug, lang} = await params;
  pageLocale(lang);
  const a = getAgency(slug);
  if (!a) return {};
  return pageMeta({...seo(a), path: agencyHref(slug), noindex: thin(a)});
}

/** The contracts awarded per year (every works contract in the lists, named or not): the last YEARS years. */
function awards(a: Agency, asOf: string) {
  const y = yearSeries(a.contracts?.years ?? {}, asOf, YEARS);
  const counts: Col[] = y.keys.map((k) => ({key: k, label: k, value: y.count(k)}));
  const values: Col[] = y.keys.map((k) => ({key: k, label: k, value: Math.round(y.value(k)), text: num(Math.round(y.value(k)))}));
  return {...y, counts, values};
}

export default async function AgencyPage({params}: {params: Promise<{slug: string; lang?: string}>}) {
  const {slug, lang} = await params;
  pageLocale(lang);
  const a = getAgency(slug);
  if (!a) notFound();
  const A = getAgencies();
  const meta = getMeta();
  const b = a.by_status;
  const sources = agencySources(t, a);
  const asOf = latestDate(a.sources.map((s) => s.as_of)) ?? A.as_of;
  const desc = seo(a).description;
  const sub = [a.label !== a.long ? a.label : null, a.state ? t.place(a.state) : null].filter(Boolean).join(t('list.dot')) || null;
  const pct = a.late.of ? Math.round((a.late.late / a.late.of) * 100) : null;
  // ---- the headline figures
  const tiles: Tile[] = [
    {key: 'projects', label: a.kind === 'metro' ? t('firms.v.col_projects') : t('firms.v.t_projects'), value: num(a.records), note: words(a)},
    {key: 'building', label: t('firms.v.t_building'), value: num(b.building ?? 0)},
    ...(a.late.of ? [{key: 'late', label: t('firms.v.t_late'), value: num(pct ?? 0) + '%', note: t(a.late.basis === 'views' ? 'firms.v.t_late_note_all' : 'firms.v.t_late_note', {late: num(a.late.late), of: num(a.late.of)}), tone: (a.late.late ? 'late' : undefined) as 'late' | undefined}] : []),
    ...(a.late.median_days ? [{key: 'median', label: t('firms.v.t_median'), value: short(a.late.median_days), note: t('firms.v.t_median_note', {n: num(a.late.late)})}] : []),
    ...(a.km.km ? [{key: 'km', label: t('firms.v.t_km'), value: t('browse.km', {km: num(a.km.km)}), note: t('firms.v.t_km_note', {n: num(a.km.n), total: num(a.records)})}] : []),
    ...(a.cost.cr ? [{key: 'cost', label: t('firms.v.t_cost'), value: crore(a.cost.cr), note: t('firms.v.t_cost_note', {n: num(a.cost.n), of: num(a.cost.of)})}] : []),
  ];
  // SITE_SRC: a source that is the site's own page (metro, rail, the tender portals list) is a plain in-site link
  const SITE_SRC: Record<string, string> = {metro: '/metro/', rail: '/rail/', tenders: '/tenders/#t-portals'};
  const own = a.sources.filter((x) => SITE_SRC[x.key]);
  // ---- charts
  const bins = a.late.bins;
  const hist: Col[] = bins
    ? (['on_time', 'lt_6m', 'm6_12', 'y1_2', 'y2_5', 'gt_5y'] as const).map((k) => ({key: k, label: t('firms.v.h.' + k), value: bins[k] ?? 0, tone: k === 'on_time' ? ('ontime' as const) : ('late' as const)}))
    : [];
  const aw = awards(a, A.as_of);
  const named = a.builders.slice(0, BARS);
  const restNamed = Math.max(0, (a.contracts?.with_page ?? 0) - named.reduce((s, x) => s + x.n, 0));
  const builderRows: HRow[] = [
    ...named.map((x) => ({key: x.slug, label: x.name, href: builderHref(x.slug), value: x.n, text: num(x.n)})),
    ...(a.builders.length > BARS && restNamed ? [{key: '_other', label: t('firms.v.other_named'), value: restNamed, text: num(restNamed), tone: 'muted' as const, total: true}] : []),
    ...(a.contracts?.held ? [{key: '_held', label: t('firms.v.not_named'), value: a.contracts.held, text: num(a.contracts.held), tone: 'muted' as const, total: true}] : []),
  ];
  const stateRow = (s: {name: string; n: number}, link: (slug: string) => string | null): HRow => ({key: s.name, label: t.place(s.name), href: link(slugOf(s.name)), value: s.n, text: num(s.n)});
  const hubLink = (sl: string) => (getHub(sl)?.total ? stateHref(sl) : null);
  const states = a.states.slice(0, BARS).map((s) => stateRow(s, hubLink));
  const otherStates = a.states.slice(BARS).reduce((x, s) => x + s.n, 0);
  if (otherStates) states.push({key: '_other', label: t('firms.v.other_states'), value: otherStates, text: num(otherStates), tone: 'muted', total: true});
  const tenderStates = (a.tenders?.by_state ?? []).slice(0, BARS).map((s) => stateRow(s, (sl) => (hasPage('t', sl) ? tendersHref(sl) : null)));
  // ---- NHAI's lists, NHIDCL's register: tiles with their own source
  const nh = a.nhai_lists;
  const reg = a.register;
  const listTiles: Tile[] = nh
    ? [
        ...(nh.awarded_not_started ? [{key: 'ans', label: t('firms.v.nhai_ans'), value: num(nh.awarded_not_started.n), note: nh.awarded_not_started.median_days_since_award ? t('firms.v.nhai_ans_note', {median: short(nh.awarded_not_started.median_days_since_award)}) : null}] : []),
        ...(nh.under_implementation?.median_award_to_start_days ? [{key: 'start', label: t('firms.v.nhai_start'), value: short(nh.under_implementation.median_award_to_start_days), note: t('firms.v.nhai_start_note', {n: num(nh.under_implementation.award_to_start_n)})}] : []),
        ...(nh.balance_for_award ? [{key: 'bfa', label: t('firms.v.nhai_bfa'), value: num(nh.balance_for_award.n), note: nh.balance_for_award.km ? t('firms.v.nhai_bfa_note', {km: num(nh.balance_for_award.km)}) : null}] : []),
      ]
    : [];
  const listSrc = nh?.under_implementation ?? nh?.awarded_not_started ?? nh?.balance_for_award;
  const regTiles: Tile[] = reg && reg.building_with_dates ? [{key: 'reg', label: t('firms.v.reg_late'), value: num(reg.likely_late), tone: 'late', note: t('firms.v.reg_late_note', {likely: num(reg.likely_late), n: num(reg.building_with_dates), median: short(reg.median_slip_days ?? 0)})}] : [];
  const tn = a.tenders;
  const tenderTiles: Tile[] = tn && tn.seen ? [
    {key: 'live', label: t('firms.v.tenders_live'), value: num(tn.live)},
    {key: 'moved', label: t('firms.v.tenders_moved'), value: num(tn.extended), tone: tn.extended ? 'late' : undefined},
    ...(tn.est_cr ? [{key: 'value', label: t('firms.v.tenders_value'), value: crore(tn.est_cr), note: t('firms.v.tenders_value_note', {n: num(tn.est_n), live: num(tn.live)})}] : []),
  ] : [];
  const min = getBuilders().settings.min_contracts;
  const srcLine = (date_: string | null, children: React.ReactNode) => (
    <p className="fv-note">
      {t('frame.source')}: {children}
      {date_ ? t('list.dot') + t('frame.note.as_of', {date: date(t, date_)}) : null}
    </p>
  );
  return (
    <PageFrame here={here(agencyHref(slug))} t={t} asOf={A.as_of || meta.as_of} fixture={meta.data_mode === 'fixture'} ld={pageLd({path: agencyHref(slug), name: a.long, description: desc, crumbs: [{name: t('firms.nav_agencies'), path: agencyHref()}], type: 'CollectionPage'})}>
      <PageHead t={t} crumbs={[{slug: '', name: t('firms.nav_agencies'), href: agencyHref()}]} here={a.label} title={a.long} sub={sub} answer={[]} />
      <HubMotion />
      <Tiles t={t} tiles={tiles} label={t('frame.facts_label')} />
      <AsOf>
        {t('frame.source')}: <SrcLinks sources={sources.filter((x) => x.kind !== 'site')} t={t} max={3} label />
        {own.map((x) => (
          <Link key={x.key} prefetch={false} href={SITE_SRC[x.key]}>
            {t('firms.src.' + (x.key === 'tenders' ? 'tenders' : x.key + '_sources'))}
          </Link>
        ))}
        {t('list.dot') + t('frame.note.as_of', {date: date(t, asOf)})}
      </AsOf>
      <section className="f-sec" aria-labelledby="s-standing" data-slot="agency-standing">
        <h2 id="s-standing">{t('firms.status_title')}</h2>
        <StatusBar t={t} segs={segments(b, a.late.late)} />
      </section>
      <div className="fv-grid" data-slot="agency-charts">
        {a.late.of ? <Columns id="c-late" t={t} title={t('firms.v.hist_title')} cols={hist} note={<>{t('firms.v.hist_note', {n: num(a.late.of)})} {t('firms.late_caveat', {agency: a.label})}</>} /> : null}
        {aw.total ? (
          <Columns id="c-awards" t={t} title={t('firms.v.awards_title')} cols={aw.counts} note={t('firms.v.awards_note', {n: num(aw.total), before: num(aw.before), year: String(aw.first)})} />
        ) : null}
        {aw.withValue >= 5 ? <Columns id="c-award-value" t={t} title={t('firms.v.awards_value_title')} cols={aw.values} note={t('firms.v.awards_value_note', {n: num(aw.withValue), total: num(aw.inRange)})} /> : null}
        {builderRows.length ? (
          <HBars id="c-builders" title={t('firms.v.builders_chart')} rows={builderRows} note={a.contracts?.held ? t('firms.builders_held', {n: a.contracts.held, min: num(min)}) : null} />
        ) : null}
        {a.states.length > 1 ? <HBars id="c-states" title={t('firms.v.states_chart')} rows={states} /> : null}
      </div>
      {listTiles.length && listSrc ? (
        <section className="f-sec" aria-labelledby="s-nhai-lists" data-slot="agency-nhai-lists">
          <h2 id="s-nhai-lists">{t('firms.nhai_title')}</h2>
          <Tiles t={t} tiles={listTiles} label={t('firms.nhai_title')} />
          {srcLine(listSrc.as_of, <SrcLink s={{label: t('firms.src.nhai_mis'), url: listSrc.url, date: listSrc.as_of}} t={t} />)}
        </section>
      ) : null}
      {regTiles.length && reg ? (
        <section className="f-sec" aria-labelledby="s-register" data-slot="agency-register">
          <h2 id="s-register">{t('firms.register_title')}</h2>
          <Tiles t={t} tiles={regTiles} label={t('firms.register_title')} />
          {srcLine(reg.as_of, <SrcLink s={{label: t('firms.src.nhidcl_register'), url: reg.url, date: reg.as_of}} t={t} />)}
        </section>
      ) : null}
      {tenderTiles.length && tn ? (
        <section className="f-sec" aria-labelledby="s-tenders" data-slot="agency-tenders">
          <h2 id="s-tenders">{t('firms.tenders_title')}</h2>
          <Tiles t={t} tiles={tenderTiles} label={t('firms.tenders_title')} />
          {tenderStates.length > 1 ? (
            <div className="fv-grid">
              <HBars id="c-tender-states" title={t('firms.tenders_by_state')} rows={tenderStates} />
            </div>
          ) : null}
          {srcLine(
            tn.as_of,
            <Link prefetch={false} href="/tenders/#t-portals">
              {t('frame.tenders.source')}
            </Link>,
          )}
        </section>
      ) : null}
      {a.lines.length ? (
        <section className="f-sec b-group" aria-labelledby="s-lines" data-slot="agency-lines">
          <h2 id="s-lines">
            {t('firms.lines_title')} <span className="count">{num(a.lines.length)}</span>
          </h2>
          <ul className="b-list">
            {a.lines.map((x) => (
              <RecordRow key={x.id} t={t} link={x.link} name={x.name} meta={[t('firms.s.' + x.bucket), x.late && x.late > 0 ? t('frame.note.after_due', {duration: daySpan(t, x.late)}) : null, x.km ? t('browse.km', {km: num(x.km, x.km % 1 ? 1 : 0)}) : null, x.city]} late={!!x.late && x.late > 0} />
            ))}
          </ul>
        </section>
      ) : null}
      {a.late_list.length ? (
        <section className="f-sec b-group" aria-labelledby="s-late" data-slot="agency-late">
          <h2 id="s-late">{t('firms.late_longest')}</h2>
          <ul className="b-list">
            {a.late_list.slice(0, 5).map((x) => (
              <RecordRow key={x.id} t={t} link={x.link} name={linkTitle(t, x.link, x.name)} meta={[t('frame.note.after_due', {duration: daySpan(t, x.days)})]} late />
            ))}
          </ul>
        </section>
      ) : null}
      {a.terminated.length ? (
        <details className="f-sec b-group b-fold" id="s-cancelled" data-slot="agency-cancelled">
          <summary>
            <h2>
              {t('firms.cancelled_title')} <span className="count">{num(a.terminated.length)}</span>
            </h2>
          </summary>
          <p className="fb-sub">{t('firms.cancelled_note', {agency: a.label})}</p>
          <ul className="b-list">
            {a.terminated.map((x) => (
              <RecordRow key={x.id} t={t} link={x.link} name={linkTitle(t, x.link, x.name)} meta={[]} />
            ))}
          </ul>
        </details>
      ) : null}
      <More t={t}>
        <Fold title={t('frame.more.notes')}>
          <ul className="f-notes">
            {a.late.of ? <li>{t('firms.late_caveat', {agency: a.label})}</li> : null}
            {a.late.basis === 'views' ? <li data-slot="agency-basis">{t('firms.v.views_basis')}</li> : null}
            <li>{t('firms.agencies_lede')}</li>
          </ul>
        </Fold>
      </More>
      <NextSteps
        t={t}
        items={[
          {href: agencyHref(), label: t('firms.next_agencies')},
          getBuilders().rows.length ? {href: builderHref(), label: t('firms.next_builders')} : null,
          a.kind === 'metro' ? {href: '/metro/', label: t('nav.metro')} : a.kind === 'rail' ? {href: '/rail/', label: t('nav.rail')} : a.kind === 'state' ? {href: stateRoadsHref(), label: t('roads.hub_title')} : {href: '/highways/', label: t('browse.footer_link')},
        ]}
      />
    </PageFrame>
  );
}
