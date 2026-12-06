import type {Metadata} from 'next';
import {notFound} from 'next/navigation';
import {num, date} from '@/i18n';
import {getRoads, getBrowse, getMeta, hasPage} from '@/lib/data';
import {pageMeta, pageLd, describe} from '@/lib/seo';
import {stateRoadsHref, tendersHref} from '@/lib/paths';
import {ROAD_STATUS_ORDER, type RoadRow} from '@/lib/roads';
import {PageFrame, PageHead, Section, NextSteps, type AnswerPart} from '@/components/frame/frame';
import {CountChips, ListGroup, highwaysHref, railStateHref} from '@/components/browse/browse';
import {RoadLinks} from '@/components/roads/road-links';
import {pageT, pageLocale} from '@/i18n/page';
import {here} from '@/lib/lang-links';
import {LiveLayout} from '@/components/w2p/live-layout';
import {NhLive, type TallyItem} from '@/components/w2p/nh-live';
import {roadsBox} from '@/lib/w2p-data';

// One static list of state highway and city road records per state (/highways/state-roads/kerala/), each a plain link,
// grouped by status with the works being built first.
export const dynamicParams = false;
const t = pageT;

export function generateStaticParams() {
  const s = getRoads().states;
  return s.length ? s.map((x) => ({area: x.slug})) : [{area: '_none'}];
}

function view(slug: string) {
  const b = getRoads();
  const s = b.states.find((x) => x.slug === slug);
  if (!s) return null;
  const rows = b.rows.filter((r) => (s.name ? r.st === s.name : !r.st)).sort((a, x) => b2n(x.late) - b2n(a.late) || a.n.localeCompare(x.n));
  const n = (k: string) => rows.filter((r) => r.s === k).length;
  const built = n('under_construction');
  const done = n('completed');
  const late = rows.filter((r) => r.late).length;
  const h1 = s.name ? t('roads.state_h1', {state: s.name}) : t('roads.other_h1');
  const parts = [built ? t('browse.being_built', {n: num(built)}) : null, late ? t('browse.late', {n: num(late)}) : null, done ? t('browse.done', {n: num(done)}) : null].filter(Boolean).join(t('list.comma')) || t('roads.count', {n: rows.length});
  const description = describe(s.name ? t('roads.seo_state_description', {n: num(rows.length), state: s.name, parts}) : t('roads.seo_other_description', {n: num(rows.length), parts}), [t('seo.tail')]);
  return {s, rows, built, done, late, h1, description, titles: [s.name ? t('roads.seo_state_title', {state: s.name}) : null, h1]};
}
const b2n = (x: number) => (x ? 1 : 0);

export async function generateMetadata({params}: {params: Promise<{area: string; lang?: string}>}): Promise<Metadata> {
  const {area, lang} = await params;
  pageLocale(lang);
  const v = view(area);
  if (!v) return {title: t('notfound.title'), robots: {index: false}};
  return pageMeta({titles: v.titles, description: v.description, path: stateRoadsHref(area), image: 'og/state-roads.png'});
}

export default async function StateRoadsIn({params}: {params: Promise<{area: string; lang?: string}>}) {
  const {area, lang} = await params;
  pageLocale(lang);
  const v = view(area);
  if (!v) notFound();
  const b = getRoads();
  const meta = getMeta();
  const answer: AnswerPart[] = [{text: t('roads.count', {n: v.rows.length})}, ...(v.built ? [{text: t('browse.being_built', {n: num(v.built)})}] : []), ...(v.late ? [{text: t('browse.late', {n: num(v.late)}), tone: 'late' as const}] : []), ...(v.done ? [{text: t('browse.done', {n: num(v.done)})}] : [])];
  // the living map: the state's mapped roads (the state-roads layer), its counts as the map's key
  const box = roadsBox(area);
  const tally: TallyItem[] = [
    {key: 'all', label: t('w2p.tally.records', {n: v.rows.length}), n: v.rows.length},
    {key: 'built', label: t('w2p.tally.built'), n: v.built},
    {key: 'late', label: t('w2p.tally.late_any'), n: v.late, s: 'uc_late' as const},
    {key: 'done', label: t('w2p.tally.done'), n: v.done, s: 'completed' as const},
  ].filter((x) => x.key === 'all' || x.n > 0);
  if (box && box.ids.length < v.rows.length) tally.push({key: 'drawn', label: t('w2p.tally.drawn', {n: box.ids.length}), n: box.ids.length});
  const groups = ROAD_STATUS_ORDER.map((k) => [k, v.rows.filter((r) => r.s === k)] as [string, RoadRow[]]).filter(([, rows]) => rows.length);
  const rest = v.rows.filter((r) => !ROAD_STATUS_ORDER.includes(r.s));
  if (rest.length) groups.push(['not_published', rest]);
  const br = getBrowse();
  const hw = v.s.name ? br.states.find((x) => x.slug === v.s.slug) : null;
  const rail = v.s.name ? br.rail.states.find((x) => x.slug === v.s.slug) : null;
  const tenders = v.s.name && hasPage('t', v.s.slug) ? v.s.slug : null;
  const crumbs = [
    {slug: '', name: t('nav.highways'), href: highwaysHref()},
    {slug: '', name: t('roads.title'), href: stateRoadsHref()},
  ];
  return (
    <PageFrame here={here(stateRoadsHref(area))} t={t} asOf={b.as_of || meta.as_of} fixture={meta.data_mode === 'fixture'} ld={pageLd({path: stateRoadsHref(area), name: v.h1, description: v.description, crumbs: crumbs.map((c) => ({name: c.name, path: c.href})), type: 'CollectionPage', about: v.s.name ? {name: v.s.name, region: v.s.name} : undefined})}>
      <LiveLayout
        kind="state-roads"
        head={
          <>
            <PageHead t={t} crumbs={crumbs} here={v.s.name ?? t('browse.rail_other')} title={v.h1} answer={answer} />
            <p className="f-small">{t('roads.state_note', {date: date(t, b.as_of || meta.as_of)})}</p>
          </>
        }
        map={box?.bbox ? <NhLive ids={box.ids} bbox={box.bbox} name={v.h1} layers="state" tally={tally} tallyLabel={t('w2p.tally.label', {name: v.h1})} /> : null}
      >
        {groups.map(([k, rows], i) => (
          <ListGroup
            key={k}
            id={'g-' + k}
            t={t}
            first={i === 0}
            fold={v.rows.length > 40}
            rows={rows}
            render={(r) => <RoadLinks rows={r} t={t} />}
            title={
              <>
                {t.has('roads.status.' + k) ? t('roads.status.' + k) : k.replace(/_/g, ' ')} <span className="count">{num(rows.length)}</span>
              </>
            }
          />
        ))}
        {b.states.length > 1 ? (
          <Section id="b-states" title={t('roads.other_states')}>
            <CountChips items={b.states.filter((x) => x.slug !== area).map((x) => ({key: x.slug, href: stateRoadsHref(x.slug), label: x.name ? t.place(x.name) : t('browse.rail_other'), n: x.n}))} />
          </Section>
        ) : null}
        <NextSteps
          t={t}
          items={[
            {href: stateRoadsHref() + (v.s.name ? '?state=' + encodeURIComponent(v.s.name) : ''), label: t('roads.next_search')},
            hw ? {href: highwaysHref(hw.slug), label: t('roads.next_nh_state', {state: hw.name})} : null,
            rail ? {href: railStateHref(rail.slug), label: t('browse.also_rail', {state: v.s.name!})} : null,
            tenders ? {href: tendersHref(tenders), label: t('browse.also_tenders', {state: v.s.name!})} : null,
          ]}
        />
      </LiveLayout>
    </PageFrame>
  );
}
