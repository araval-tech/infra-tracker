import type {Metadata} from 'next';
import {notFound} from 'next/navigation';
import {num, date} from '@/i18n';
import {getBrowse, getMeta, getRoads, hasPage, type BrowseRailRow} from '@/lib/data';
import {pageMeta, pageLd, describe} from '@/lib/seo';
import {PageFrame, PageHead, Section, NextSteps, FrameMap} from '@/components/frame/frame';
import {RailStateMap, HoverZone} from '@/components/transit/rail-state-map';
import {HubFacts} from '@/components/transit/hub-facts';
import type {OverlayCard} from '@/components/project/overlay-map';
import {railHref} from '@/lib/paths';
import {readFileSync} from 'node:fs';
import {join} from 'node:path';
import {placeHref, stateRoadsHref, tendersHref} from '@/lib/paths';
import {RailLinks, CountChips, ListGroup, highwaysHref, railStateHref} from '@/components/browse/browse';
import {pageT, pageLocale} from '@/i18n/page';

// One static list of rail projects per state (/rail/gujarat/), each a plain link; /rail/other/ holds the projects
// whose sources name no state. The searchable list on /rail/ is drawn in the browser, so these are the crawlable path.
export const dynamicParams = false;
const t = pageT;
const ORDER = ['under_construction', 'partly_commissioned', 'commissioned', 'sanctioned', 'sanctioned_not_started', 'dpr', 'survey', 'announced', 'dropped', 'not_published'];

export function generateStaticParams() {
  return getBrowse().rail.states.map((x) => ({state: x.slug}));
}

function view(slug: string) {
  const b = getBrowse();
  const s = b.rail.states.find((x) => x.slug === slug);
  if (!s) return null;
  const rows = b.rail.rows.filter((r) => (s.name ? r.st.includes(s.name) : !r.st.length)).sort((a, x) => a.t.localeCompare(x.t));
  const n = (k: string) => rows.filter((r) => r.s === k).length;
  const built = n('under_construction');
  const open = n('commissioned') + n('partly_commissioned');
  const late = rows.filter((r) => r.late).length;
  const parts = [built ? t('browse.being_built', {n: num(built)}) : null, open ? t('browse.open', {n: num(open)}) : null, late ? t('browse.late', {n: num(late)}) : null].filter(Boolean).join(t('list.comma')) || t('browse.rail_answer_total', {n: rows.length});
  const h1 = s.name ? t('browse.rail_h1', {state: s.name}) : t('browse.rail_other_h1');
  const description = describe(s.name ? t('seo.rail_state_description', {n: num(rows.length), state: s.name, parts}) : t('seo.rail_other_description', {n: num(rows.length), parts}));
  return {s, rows, built, open, late, h1, description, titles: [s.name ? t('seo.rail_state_title', {state: s.name}) : null, h1]};
}

export async function generateMetadata({params}: {params: Promise<{state: string; lang?: string}>}): Promise<Metadata> {
  const {state, lang} = await params;
  pageLocale(lang);
  const v = view(state)!;
  return pageMeta({titles: v.titles, description: v.description, path: railStateHref(state), image: 'og/rail.png'});
}

export default async function RailState({params}: {params: Promise<{state: string; lang?: string}>}) {
  const {state, lang} = await params;
  pageLocale(lang);
  const v = view(state);
  if (!v) notFound();
  const b = getBrowse();
  const meta = getMeta();
  const groups = ORDER.map((k) => [k, v.rows.filter((r) => r.s === k)] as [string, BrowseRailRow[]]).filter(([, rows]) => rows.length);
  const rest = v.rows.filter((r) => !ORDER.includes(r.s));
  if (rest.length) groups.push(['not_published', rest]);
  const roadsState = v.s.name ? getRoads().states.find((x) => x.slug === v.s.slug) : null;
  // the map: the state's projects that have a line, framed on the state (public/geo/states.json); each line's card
  let box: [number, number, number, number] | null = null;
  try {
    box = (JSON.parse(readFileSync(join(process.cwd(), 'public/geo/states.json'), 'utf8')) as {name: string; bbox: [number, number, number, number]}[]).find((x) => x.name === v.s.name)?.bbox ?? null;
  } catch {}
  const cards: Record<string, OverlayCard> = Object.fromEntries(
    v.rows.map((r) => [r.id, {title: r.t, sub: [r.k ? t.msg(r.k) : null, r.km ? t('frame.list.km', {km: num(r.km, r.km % 1 ? 1 : 0)}) : null].filter(Boolean).join(t('list.dot')) || null, chip: {kind: 'rail' as const, status: r.s, late: !!r.late}, href: railHref(r.id)}]),
  );
  const hw = v.s.name ? b.states.find((x) => x.slug === v.s.slug) : null;
  return (
    <PageFrame t={t} asOf={b.as_of || meta.as_of} fixture={meta.data_mode === 'fixture'} ld={pageLd({path: railStateHref(state), name: v.h1, description: v.description, crumbs: [{name: t('nav.rail'), path: '/rail/'}], type: 'CollectionPage', about: v.s.name ? {name: v.s.name, region: v.s.name} : undefined})}>
      {/* the counts tick up once as the page arrives (the tiles carry them: no answer line repeating them) */}
      <PageHead t={t} crumbs={[{slug: '', name: t('nav.rail'), href: '/rail/'}]} here={v.s.name ?? t('browse.rail_other')} title={v.h1} answer={[]} />
      <HubFacts
        t={t}
        facts={[
          {key: 'all', label: t('w2t.hub.projects_label'), n: v.rows.length},
          {key: 'built', label: t('frame.rail.fact.built'), n: v.built},
          {key: 'open', label: t('frame.rail.fact.open'), n: v.open},
          {key: 'late', label: t('frame.rail.fact.late'), n: v.late},
        ]}
      />
      <p className="f-small">{t('browse.list_note', {date: date(t, b.as_of || meta.as_of)})}</p>
      {v.s.name ? (
        <FrameMap label={t('frame.map_title')}>
          <RailStateMap ids={v.rows.map((r) => r.id)} bbox={box} name={v.h1} cards={cards} />
        </FrameMap>
      ) : null}
      <HoverZone>
      {groups.map(([k, rows], i) => (
        <ListGroup
          key={k}
          id={'g-' + k}
          t={t}
          first={i === 0}
          fold={v.rows.length > 40}
          rows={rows}
          render={(r) => <RailLinks rows={r} t={t} />}
          title={
            <>
              {t('rail.status.' + k)} <span className="count">{num(rows.length)}</span>
            </>
          }
        />
      ))}
      </HoverZone>
      <Section id="b-states" title={t('browse.rail_by_state')}>
        <CountChips items={[...b.rail.states.filter((x) => x.slug !== state).map((x) => ({key: x.slug, href: railStateHref(x.slug), label: x.name ? t.place(x.name) : t('browse.rail_other'), n: x.n})), ...(hw ? [{key: 'hw', href: highwaysHref(hw.slug), label: t('browse.state_h1', {state: hw.name})}] : [])]} />
      </Section>
      <NextSteps
        t={t}
        items={[
          {href: '/rail/' + (v.s.name ? '?state=' + encodeURIComponent(v.s.name) : ''), label: t('browse.next_rail_search')},
          v.s.name ? {href: placeHref('state', v.s.name), label: t('browse.next_map', {name: v.s.name})} : null,
          hw ? {href: highwaysHref(hw.slug), label: t('browse.state_h1', {state: hw.name})} : null,
          roadsState ? {href: stateRoadsHref(roadsState.slug), label: t('roads.state_h1', {state: v.s.name!})} : null,
          v.s.name && hasPage('t', v.s.slug) ? {href: tendersHref(v.s.slug), label: t('browse.also_tenders', {state: v.s.name})} : null,
        ]}
      />
    </PageFrame>
  );
}
