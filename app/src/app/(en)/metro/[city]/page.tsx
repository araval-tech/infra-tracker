import type {Metadata} from 'next';
import {pageMeta, pageLd, describe, sentence} from '@/lib/seo';
import Link from '@/components/link';
import {notFound} from 'next/navigation';
import {num, money, duration, date, dots} from '@/i18n';
import {getMetroCity, getPages, getMeta} from '@/lib/data';
import {addDays} from '@/lib/format';
import type {MetroLine} from '@/lib/model-extra';
import {MetroChip} from '@/components/ui';
import {MetroMark} from '@/components/marks';
import type {OverlayCard} from '@/components/project/overlay-map';
import {TransitMap, TransitRow} from '@/components/transit/transit-map';
import {transitLegend} from '@/components/transit/legend';
import {Reveal} from '@/components/transit/reveal';
import {metroLines, unionBox, type TransitData} from '@/lib/transit';
import {TendersNear} from '@/components/tenders/tenders-near';
import {metroOverlay} from '@/components/metro/metro-map';
import {AwardList} from '@/components/metro/awards';
import {metroHref, metroCityHref} from '@/lib/paths';
import {PageFrame, PageHead, KeyFacts, Section, More, Fold, FrameMap, Tally} from '@/components/frame/frame';
import {RowsHead, RowCells} from '@/components/frame/rows';
import {pageT, pageLocale} from '@/i18n/page';
import {here} from '@/lib/lang-links';
import {Official} from '@/components/lang/official';

export const dynamicParams = false;
const t = pageT;

export function generateStaticParams() {
  return getPages().mc.map((city) => ({city}));
}
const seo = (city: string) => {
  const c = getMetroCity(city);
  const counts = ['fully_open', 'partly_open', 'under_construction', 'approved_not_started', 'awaiting_approval']
    .map((k) => [k, c.lines.filter((l) => l.status.key === k).length] as const)
    .filter(([, n]) => n)
    .map(([k, n]) => t('metro.count.' + k, {n}))
    .join(t('list.comma'));
  const late = c.lines.filter((l) => l.status.late).length;
  return {
    titles: [t('seo.metro_city_title', {city: c.city}), t('metro.city_title', {city: c.city})],
    description: describe(sentence(t(counts ? 'seo.metro_city_counts' : 'metro.city_intro', {n: c.ids.length, city: c.city, state: c.state, counts})), [late ? sentence(t('seo.metro_city_late', {n: late})) : null, t('seo.metro_city_more')]),
  };
};
export async function generateMetadata({params}: {params: Promise<{city: string; lang?: string}>}): Promise<Metadata> {
  const {city, lang} = await params;
  pageLocale(lang);
  return pageMeta({...seo(city), path: metroCityHref(city)});
}

/** a line's short name (without its system's), or in another language its translated full name (contract 2.36) */
const lineShort = (l: MetroLine) => (t.official(l.name) ? t.named(l.name) : l.short);

function LineRow({l, asOf}: {l: MetroLine & {page: boolean}; asOf: string}) {
  const f = l.facts;
  const late = !!(l.status.late && l.status.late_days);
  const km = (n: number) => num(n, n % 1 ? 1 : 0);
  const route = l.route.status === 'osm' ? null : t('corridor.route.' + (l.route.status === 'approximate' ? 'approx' : 'none'));
  const cells = (
    <RowCells
      name={
        <>
          <span className="line-sw" style={{background: l.colour ?? 'var(--metro-neutral)'}} aria-hidden="true" /> {t.named(l.name)}
          <Official t={t} name={l.name} block />
        </>
      }
      sub={dots(t, [f.open_km !== null && f.length_km ? t('metro.open_km', {open: num(f.open_km, 0), total: num(f.length_km, 0)}) : null, f.stations ? t('metro.stations_n', {n: f.stations}) : null, f.target ? t(l.status.past ? (f.target_project ? 'metro.target_passed_project' : 'metro.target_passed') : 'metro.when_target', {date: date(t, f.target)}) : null, route, !l.page ? t('search.not_in_preview') : null])}
      status={<MetroChip status={l.status.key} late={l.status.late} t={t} />}
      note={late ? duration(t, addDays(asOf, -(l.status.late_days ?? 0)), asOf) : null}
      noteLate={late}
      notePrefix={t('frame.list.col.late')}
      cost={l.cost?.cost_cr ? money(t, l.cost.cost_cr * 1e7, true) : null}
      costNote={l.cost?.cost_cr && l.cost.scope === 'project' ? (l.cost.project_name ? t('metro.cost_project_named', {project: l.cost.project_name}) : t('metro.cost_project_short')) : l.cost?.cost_cr && l.cost.scope === 'part' ? t('metro.cost_part_short') : null}
      len={f.length_km ? t('frame.list.km', {km: km(f.length_km)}) : null}
      notKnown={t('frame.not_known')}
    />
  );
  return (
    <TransitRow id={l.id}>
      {l.page ? (
        <Link prefetch={false} className="f-row" href={metroHref(l.id)}>
          {cells}
        </Link>
      ) : (
        <div className="f-row">{cells}</div>
      )}
    </TransitRow>
  );
}
const COLS = (): [string, string, string, string, string] => [t('frame.list.col.line'), t('frame.list.col.status'), t('frame.list.col.late'), t('frame.list.col.cost'), t('frame.list.col.length')];
const STATUS_ORDER = ['under_construction', 'partly_open', 'fully_open', 'approved_not_started', 'awaiting_approval', 'on_hold', 'not_confirmed'];

export default async function MetroCityPage({params}: {params: Promise<{city: string; lang?: string}>}) {
  const {city, lang} = await params;
  pageLocale(lang);
  if (!getPages().mc.includes(city)) notFound();
  const c = getMetroCity(city);
  const meta = getMeta();
  const lines = [...c.lines].sort((a, b) => Number(b.status.late) - Number(a.status.late) || a.name.localeCompare(b.name));
  const bbox = unionBox(lines.map((l) => l.bbox));
  // the map: each line in its own colour, open stretches first, then being built, then not confirmed (lib/transit.ts)
  const drawOrder = [...lines].sort((a, b) => Number(b.status.key === 'fully_open' || b.status.key === 'partly_open') - Number(a.status.key === 'fully_open' || a.status.key === 'partly_open'));
  const fx: TransitData = {
    fam: 'metro',
    lines: drawOrder.flatMap((l, i) => metroLines(l, [lineShort(l), t('metro.status.' + l.status.key), l.route.status === 'approximate' ? t('map.approx_tip') : null].filter(Boolean).join(t('list.dot')), i)),
    points: metroOverlay(lines, t).points ?? null,
  };
  const asOf = lines[0]?.as_of ?? meta.as_of;
  const notDrawn = lines.filter((l) => l.route.status === 'none').length;
  // a tap on a line opens its card; a tap on a station shows its name and lines
  const cards: Record<string, OverlayCard> = {};
  for (const l of lines)
    cards[l.id] = {
      title: lineShort(l),
      sub: dots(t, [l.facts.length_km ? t('frame.list.km', {km: num(l.facts.length_km, l.facts.length_km % 1 ? 1 : 0)}) : null, l.facts.stations ? t('metro.stations_n', {n: l.facts.stations}) : null]) || null,
      chip: {kind: 'metro', status: l.status.key, late: l.status.late},
      fact: l.status.late && l.status.late_days ? t('metro.late_by', {duration: duration(t, addDays(asOf, -l.status.late_days), asOf)}) : l.facts.target ? t('metro.when_target', {date: date(t, l.facts.target)}) : null,
      late: !!(l.status.late && l.status.late_days),
      cost: l.cost?.cost_cr ? (l.cost.scope === 'project' || l.cost.scope === 'part' ? t('list.paren', {text: money(t, l.cost.cost_cr * 1e7, true), note: t(l.cost.scope === 'part' ? 'metro.cost_part_short' : 'metro.cost_project_short')}) : money(t, l.cost.cost_cr * 1e7, true)) : null,
      href: l.page ? metroHref(l.id) : null,
    };
  const n = (k: string) => lines.filter((l) => l.status.key === k).length;
  const lateN = lines.filter((l) => l.status.late).length;
  // the rule (metro_export.status_block): a line is late when its target has passed and it is not fully open; a
  // partly open line whose open length is not confirmed is NOT counted, and both the tile and its row say so
  const pastN = lines.filter((l) => l.status.past).length;
  const known = lines.filter((l) => l.status.key !== 'not_confirmed');
  const unknown = lines.filter((l) => l.status.key === 'not_confirmed');
  const notes = [lines.some((l) => l.status.late) ? t('metro.late_short') : null, lines.some((l) => l.cost?.scope === 'project') ? t('frame.metro.cost_scope', {note: t('metro.cost_scope_project')}) : null, notDrawn ? t('metro.not_drawn', {n: notDrawn}) : null, t('metro.osm_credit')].filter((x): x is string => !!x);
  return (
    <PageFrame here={here(metroCityHref(city))} t={t} asOf={asOf} fixture={meta.data_mode === 'fixture'} ld={pageLd({path: metroCityHref(city), name: t('metro.city_title', {city: c.city}), description: seo(city).description, crumbs: [{name: t('nav.metro'), path: '/metro/'}], type: 'CollectionPage', about: {name: c.city, region: c.state}})}>
      <PageHead
        t={t}
        crumbs={[{slug: '', name: t('nav.metro'), href: '/metro/'}]}
        mark={<MetroMark colour={null} label={c.systems.join(', ')} />}
        title={t('metro.city_title', {city: c.city})}
        sub={dots(t, [c.systems.join(t('list.dot')), c.state])}
        /* the tiles below carry every count: no answer line repeating them */
        answer={[]}
      />
      <KeyFacts
        t={t}
        facts={[
          // being built / open: the status count beside the map says them
          {key: 'lines', label: t('metro.lines_title'), value: num(c.ids.length)},
          {key: 'running', label: t('frame.metro.fact.running'), value: c.open_km ? t(c.open_km_approx ? 'frame.list.km_about' : 'frame.list.km', {km: num(c.open_km, c.open_km_approx ? 0 : c.open_km % 1 ? 1 : 0)}) : null, note: c.open_km_approx ? t('metro.running_measured', {km: num(c.open_km_approx, 0)}) : null},
          {key: 'late', label: t('frame.rail.fact.late'), value: num(lateN), note: [lateN ? t('metro.late_short') : null, pastN ? t('metro.past_not_counted', {n: pastN}) : null].filter(Boolean).join(t('summary.join')) || null},
        ]}
      />
      <div className="f-split f-split-map">
        <FrameMap label={t('frame.map_title')}>
          <TransitMap data={fx} bbox={bbox} name={t('metro.city_title', {city: c.city})} legend={transitLegend(fx, t)} cards={cards} stations />
        </FrameMap>
        <Tally id="s-stands" title={t('frame.metro.tally')} items={STATUS_ORDER.filter((k) => n(k)).map((k) => ({key: k, label: t('metro.status.' + k), value: num(n(k))}))} />
      </div>
      <Section id="s-lines" title={t('metro.lines_title')}>
        <RowsHead cols={COLS()} />
        <ol className="f-rows">
          {known.map((l) => (
            <LineRow key={l.id} l={l} asOf={asOf} />
          ))}
        </ol>
        {/* lines no official or news source gives a status for: one folded line at the end */}
        {unknown.length ? (
          <details className="fold-line">
            <summary>{t('fold.no_status', {n: unknown.length})}</summary>
            <ol className="f-rows">
              {unknown.map((l) => (
                <LineRow key={l.id} l={l} asOf={asOf} />
              ))}
            </ol>
          </details>
        ) : null}
      </Section>
      {/* the corporation's latest awards arrive as a ledger, row by row, as the list comes into view */}
      {c.awards?.count ? (
        <section className="f-sec" aria-labelledby="s-awards-h" id="s-awards">
          <h2 id="s-awards-h">{t('metro.awards_recent', {n: num(c.awards.count)})}</h2>
          {!c.awards.with_value && c.awards.corps.length ? <p className="sub">{t('metro.awards_no_values', {corp: c.awards.corps.join(', ')})}</p> : null}
          <Reveal className="w2t-awards">
            <AwardList rows={c.awards.rows} t={t} lines={Object.fromEntries(c.lines.map((l) => [l.id, {name: lineShort(l), page: l.page}]))} />
          </Reveal>
        </section>
      ) : null}
      <More t={t}>
        <Fold id="s-tenders" title={t('metro.s.tenders')}>
          <TendersNear inFold state={c.state} asOf={asOf} sector="metro" title="metro.tenders_near" headingLevel={3} />
        </Fold>
        <Fold title={t('frame.more.notes')} meta={String(notes.length)}>
          <ul className="f-notes">
            {notes.map((x, i) => (
              <li key={i}>{x}</li>
            ))}
          </ul>
        </Fold>
      </More>
    </PageFrame>
  );
}
