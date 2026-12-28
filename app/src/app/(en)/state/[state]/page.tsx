import type {Metadata} from 'next';
import Link from '@/components/link';
import {notFound} from 'next/navigation';
import {num, date, daySpan, list, dots} from '@/i18n';
import {getBrowse, getMeta, getChanges, getOfficialUc, hasPage} from '@/lib/data';
import {getHub, getHubs, hubParts, type Hub} from '@/lib/hub';
import {AggCount} from '@/components/tenders/aggregator';
import {getTenders} from '@/lib/data';
import {stateBox, drawnIds} from '@/lib/hubs-data';
import {withBase} from '@/components/link';
import {HBars} from '@/components/firms/viz';
import {StatusStrip} from '@/components/hubs/status-strip';
import {StateMapProvider, StateMapSlot, StateHighways, type HwRow} from '@/components/hubs/state-living';
import {HubMotion} from '@/components/hubs/hub-motion';
import '@/components/hubs/hubs.css';
import '@/components/hubs/states.css';
import type {StatusKey} from '@/lib/status';
import {pageMeta, pageLd, describe, sentence} from '@/lib/seo';
import {corridorHref, metroCityHref, metroHref, placeHref, projectHref, railHref, stateHref, stateRoadsHref, tendersHref} from '@/lib/paths';
import {PageFrame, PageHead, AsOf, Section, NextSteps, type AnswerPart} from '@/components/frame/frame';
import {RailLinks, CountChips, highwaysHref, railStateHref} from '@/components/browse/browse';
import {ChangeList} from '@/components/changes/change-list';
import {pageT, pageLocale} from '@/i18n/page';
import {here} from '@/lib/lang-links';
import {titleOf} from '@/lib/titles';
import {BName} from '@/components/lang/official';

// One state's hub (/state/gujarat/): its national highways and expressways, state and city roads, rail, metro and
// live tenders together, the late ones first and what changed lately (docs/seo.md). Every number is counted from
// the same build files as the layer pages it links to.
// Living map (wave 2, docs/redesign/): the shell's map frames the state, lights its edges and routes and draws them
// in; the counts tick up as tiles and a status bar; the highway list filters, searches and lights each route.
export const dynamicParams = false;
const t = pageT;
const LIST_MAX = 5;

export function generateStaticParams() {
  return getHubs().map((h) => ({state: h.slug}));
}

function seo(h: Hub) {
  const parts = hubParts(h, t);
  const h1 = t('hub.h1', {state: h.name});
  const titles = [t('hub.title_1', {state: h.name}), t('hub.title_2', {state: h.name}), t('hub.title_3', {state: h.name}), h.name];
  const description = describe(sentence(t('hub.desc_lead', {state: h.name, parts: parts.join(t('list.comma'))})), [t('hub.desc_more')]);
  return {h1, titles, description};
}

export async function generateMetadata({params}: {params: Promise<{state: string; lang?: string}>}): Promise<Metadata> {
  const {state, lang} = await params;
  pageLocale(lang);
  const h = getHub(state);
  if (!h) return {};
  const {titles, description} = seo(h);
  return pageMeta({titles, description, path: stateHref(h.slug)});
}

export default async function StateHub({params}: {params: Promise<{state: string; lang?: string}>}) {
  const {state, lang} = await params;
  pageLocale(lang);
  const h = getHub(state);
  if (!h || !h.total) notFound();
  const official = getOfficialUc();
  const meta = getMeta();
  const b = getBrowse();
  const asOf = b.as_of || meta.as_of;
  const {h1, description} = seo(h);
  const ch = getChanges();
  const answer: AnswerPart[] = [
    ...(h.hw.length ? [{text: t('hub.p_highways', {n: num(h.hw.length)})}] : []),
    ...(h.built.length ? [{text: t('hub.p_built', {n: num(h.built.length)})}] : []),
    ...(h.late.length ? [{text: t('hub.p_late', {n: num(h.late.length)}), tone: 'late' as const}] : []),
    ...(h.rail.length ? [{text: t('hub.p_rail', {n: num(h.rail.length)})}] : []),
    ...(h.lines.length ? [{text: t('hub.p_metro', {n: num(h.lines.length)})}] : []),
  ];
  const railRest = [...h.rail].sort((a, x) => x.late - a.late || Number(x.s === 'under_construction') - Number(a.s === 'under_construction') || (x.km ?? 0) - (a.km ?? 0));
  const aggregator = getTenders()?.aggregators?.[0] ?? null;
  const topDistricts = [...(h.tenders?.districts ?? [])].filter((d) => d.name && d.live).sort((a, x) => x.live - a.live).slice(0, 8);
  // the living map: the state's box and its highway routes (lit; the rest of India steps back)
  const bbox = stateBox(h.name);
  const drawn = drawnIds();
  const ids = h.hw.map((r) => r.id);
  const hwRows: HwRow[] = h.hw.map((r) => ({id: r.id, title: titleOf(t, r.t, r.tk), s: r.s as StatusKey, km: r.km, d: r.d, ld: r.ld ?? null, nh: r.nh, href: r.np ? null : withBase(t.href(projectHref(r.id))), m: drawn.has(r.id) ? 1 : 0, w: r.w ?? null}));
  // the strip counts construction contracts by status; a maintenance, safety or other contract that is running is
  // never "being built" or "late" (lib/status.ts isBuilding, contract 2.22): it is left out of those two
  const statusCounts: Partial<Record<StatusKey, number>> = {};
  for (const r of h.hw) if (!(r.w && (r.s === 'uc_late' || r.s === 'uc_on_time'))) statusCounts[r.s as StatusKey] = (statusCounts[r.s as StatusKey] ?? 0) + 1;
  return (
    <PageFrame here={here(stateHref(h.slug))} t={t} asOf={asOf} fixture={meta.data_mode === 'fixture'} ld={pageLd({path: stateHref(h.slug), name: h1, description, crumbs: [{name: t('hub.crumb'), path: stateHref()}], type: 'CollectionPage', about: {name: h.name, region: h.name}})}>
      <StateMapProvider bbox={bbox} state={h.name} ids={ids}>
      {/* the answer line's numbers tick up over the numbers already on the page; the status bar wipes in */}
      <HubMotion count=".sh-head .f-answer > span > span > span" />
      <div className="sh-page">
      <div className="sh-head">
      <PageHead t={t} crumbs={[{slug: '', name: t('hub.crumb'), href: stateHref()}]} here={h.name} title={h1} answer={answer} />
      <AsOf>{t('hub.sum_asof', {date: date(t, asOf)})}</AsOf>
      <p className="f-small" data-slot="counts-basis">{t('browse.counts_basis')}</p>
      {official?.by_state[h.name] ? (
        <p className="f-small" data-slot="official-uc">
          {t('browse.official_uc', {state: t.place(h.name), n: num(official.by_state[h.name].n), date: date(t, official.source.date)})}{' '}
          <a href={official.source.url} target="_blank" rel="noopener noreferrer">
            {t('home.official_uc_src')}
          </a>
        </p>
      ) : null}
      {h.hw.length ? <StatusStrip t={t} counts={statusCounts} label={t('hub.hw_title')} /> : null}
      </div>
      <div className="sh-mapcol">
        <StateMapSlot />
      </div>
      <div className="sh-body">

      {h.hw.length ? (
        <section className="f-sec b-group" aria-labelledby="s-hw" data-slot="highways">
          <h2 id="s-hw">
            {t('hub.hw_title')} <span className="count">{num(h.hw.length)}</span>
          </h2>
          <StateHighways rows={hwRows} />
          {h.hwPage ? (
            <p className="b-more">
              <Link href={highwaysHref(h.slug)}>{t('hub.hw_all', {n: num(h.hw.length), state: h.name})}</Link>
            </p>
          ) : null}
          {h.nhs.length || h.nhsOther.length ? (
            <details className="fold-line" data-slot="hub-nh">
              <summary>{t('hub.hw_nh')} ({num(h.nhs.length + h.nhsOther.length)})</summary>
              {h.nhs.length ? <CountChips items={h.nhs.map((n) => ({key: n.slug, href: highwaysHref(n.slug), label: n.label, n: n.here}))} /> : null}
              {h.nhsOther.length ? (
                <>
                  <h3 className="b-sub">{t('hub.hw_nh_none', {state: h.name})}</h3>
                  <CountChips items={h.nhsOther.map((n) => ({key: n.slug, href: highwaysHref(n.slug), label: n.label}))} />
                </>
              ) : null}
            </details>
          ) : null}
        </section>
      ) : null}

      <Section id="s-changes" title={t('hub.changes_title', {state: h.name})}>
        {h.changes.length ? (
          <>
            <ChangeList rows={h.changes.slice(0, 5)} t={t} />
            <p className="b-more">
              <Link href={`/changes/?state=${h.slug}`}>{t('hub.changes_more', {state: h.name})}</Link>
            </p>
          </>
        ) : (
          <p className="f-small">{t('hub.changes_none', {state: h.name, days: ch.window_days ?? 120})}</p>
        )}
      </Section>

      {h.corridors.length ? (
        <section className="f-sec b-group" aria-labelledby="s-corridors" data-slot="corridors">
          <h2 id="s-corridors">
            {t('hub.corridors_title', {state: h.name})} <span className="count">{num(h.corridors.length)}</span>
          </h2>
          <ul className="b-list">
            {h.corridors.slice(0, LIST_MAX).map((c) => (
              <li key={c.slug}>
                <Link className="b-row" href={corridorHref(c.slug)}>
                  <BName t={t} name={c.name} />
                  <span className="b-meta">
                    {dots(t, c.parts.slice(0, 3).map((p) => t('corridor.rollup.' + p.k, {n: num(p.n)})))}
                    {c.late ? <span className="is-late">{t('list.dot') + t('hub.p_late', {n: num(c.late)})}</span> : null}
                  </span>
                </Link>
              </li>
            ))}
          </ul>
          {h.corridors.length > LIST_MAX ? (
            <details className="fold-line">
              <summary>{t('search.more', {n: h.corridors.length - LIST_MAX})}</summary>
              <ul className="b-list">
                {h.corridors.slice(LIST_MAX).map((c) => (
                  <li key={c.slug}>
                    <Link className="b-row" href={corridorHref(c.slug)}>
                      <BName t={t} name={c.name} />
                      <span className="b-meta">
                        {dots(t, c.parts.slice(0, 3).map((p) => t('corridor.rollup.' + p.k, {n: num(p.n)})))}
                        {c.late ? <span className="is-late">{t('list.dot') + t('hub.p_late', {n: num(c.late)})}</span> : null}
                      </span>
                    </Link>
                  </li>
                ))}
              </ul>
            </details>
          ) : null}
        </section>
      ) : null}

      {h.roads?.n ? (
        <Section id="s-roads" title={t('hub.roads_title')}>
          <p>{t('hub.roads_line', {n: num(h.roads.n), sh: num(h.roads.sh), cr: num(h.roads.cr)})}</p>
          <p className="b-more">
            <Link href={stateRoadsHref(h.slug)}>{t('hub.roads_all', {state: h.name})}</Link>
          </p>
        </Section>
      ) : null}

      {h.rail.length ? (
        <section className="f-sec b-group" aria-labelledby="s-rail" data-slot="rail">
          <h2 id="s-rail">
            {t('hub.rail_title')} <span className="count">{num(h.rail.length)}</span>
          </h2>
          {railRest.length ? <RailLinks rows={railRest.slice(0, LIST_MAX)} t={t} /> : null}
          {railRest.length > LIST_MAX && !h.railPage ? (
            <details className="fold-line">
              <summary>{t('search.more', {n: railRest.length - LIST_MAX})}</summary>
              <RailLinks rows={railRest.slice(LIST_MAX)} t={t} />
            </details>
          ) : null}
          {h.railPage ? (
            <p className="b-more">
              <Link href={railStateHref(h.slug)}>{t('hub.rail_all', {n: num(h.rail.length), state: h.name})}</Link>
            </p>
          ) : null}
        </section>
      ) : null}

      {h.lines.length ? (
        <section className="f-sec b-group" aria-labelledby="s-metro" data-slot="metro">
          <h2 id="s-metro">
            {t('hub.metro_title')} <span className="count">{num(h.lines.length)}</span>
          </h2>
          <ul className="b-list">
            {h.lines.filter((l) => hasPage('m', l.id)).sort((a, x) => Number(!!x.late) - Number(!!a.late)).slice(0, LIST_MAX).map((l) =>
              hasPage('m', l.id) ? (
                <li key={l.id}>
                  <Link className="b-row" href={metroHref(l.id)}>
                    <BName t={t} name={l.name} />
                    <span className="b-meta">
                      <span className={l.late ? 'is-late' : undefined}>{dots(t, [t('metro.status.' + l.status), l.late ? t('browse.late_word') : null])}</span>
                      {l.length_km ? t('list.dot') + t('browse.km', {km: num(l.length_km, l.length_km % 1 ? 1 : 0)}) : ''}
                    </span>
                  </Link>
                </li>
              ) : null,
            )}
          </ul>
          {/* every line is on its city's page (the chips below) */}
          <CountChips items={h.cities.filter((c) => hasPage('mc', c.slug)).map((c) => ({key: c.slug, href: metroCityHref(c.slug), label: t('hub.metro_city', {city: c.city, n: c.lines})}))} />
        </section>
      ) : null}

      {h.tenders?.live ? (
        <Section id="s-tenders" title={t('hub.tenders_title')}>
          {/* moved: of the open ones (contract 2.35's extended_live), beside the open count */}
          <p>{t('hub.tenders_line', {live: num(h.tenders.live), moved: num(h.tenders.extended_live ?? h.tenders.extended), n: h.tenders.live})}</p>
          {/* contract 2.45: how many of these came via FreeTender, and its licence */}
          {h.tenders.via_agg_live && aggregator ? <AggCount n={h.tenders.via_agg_live} a={aggregator} t={t} /> : null}
          {topDistricts.length ? (
            <>
              <HBars id="c-districts" title={t('hub.tenders_districts')} rows={topDistricts.map((d) => ({key: d.slug, label: t.place(d.name!), href: tendersHref(h.slug, d.slug), value: d.live, text: num(d.live)}))} />
            </>
          ) : null}
          <p className="b-more">
            <Link href={tendersHref(h.slug)}>{t('hub.tenders_all', {state: h.name})}</Link>
          </p>
        </Section>
      ) : null}

      </div>
      </div>
      </StateMapProvider>
      <NextSteps t={t} items={[{href: placeHref('state', h.name), label: t('hub.map', {state: h.name})}, {href: stateHref(), label: t('hub.next_all')}, {href: '/changes/', label: t('nav.changes')}]} />
    </PageFrame>
  );
}
