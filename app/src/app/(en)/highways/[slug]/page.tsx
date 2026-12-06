import type {Metadata} from 'next';
import {isBuilding} from '@/lib/status';
import Link from '@/components/link';
import {OpenOnHash} from '@/components/open-on-hash';
import {notFound} from 'next/navigation';
import {num, date, list} from '@/i18n';
import {getBrowse, getCorridorRows, getMetro, getRail, getMeta, getRoads, getNhList, getOfficialUc, hasPage, type BrowseRow, type NhRow} from '@/lib/data';
import {pageMeta, pageLd, describe} from '@/lib/seo';
import {corridorHref, metroCityHref, tendersHref, placeHref, stateRoadsHref, stateHref, slugOf} from '@/lib/paths';
import {PageFrame, PageHead, Section, NextSteps, About, AsOf, type AnswerPart, type AboutRow} from '@/components/frame/frame';
import {SrcLinks} from '@/components/evidence';
import {TenderList} from '@/components/tenders/tender-list';
import {getHub} from '@/lib/hub';
import {nhRow, nhThin, nhSrc, nhKm} from '@/lib/nh';
import {ProjectLinks, CountChips, countRows, countWords, highwaysHref, railStateHref} from '@/components/browse/browse';
import {pageT, pageLocale} from '@/i18n/page';
import {here} from '@/lib/lang-links';
import {LiveLayout} from '@/components/w2p/live-layout';
import {NhLive, type TallyItem} from '@/components/w2p/nh-live';
import {nhBox, stateIds} from '@/lib/w2p-data';

// One static list per state (/highways/gujarat/) and per NH number (/highways/nh-48/): each project a plain link. An NH
// page also says what MoRTH's lists give for the road (route, length, states, each with its source) and lists the live
// tenders that name it; an NH that no project record names gets its page from those alone (contract 2.20, lib/nh.ts).
export const dynamicParams = false;
const t = pageT;

export function generateStaticParams() {
  const b = getBrowse();
  return [...b.states, ...b.nhs].map((x) => ({slug: x.slug}));
}

const nhLabel = (n: string) => (n.startsWith('NE') ? 'NE-' + n.slice(2) : 'NH ' + n);
const nhOrder = (a: string, b: string) => (a.startsWith('NE') ? 1 : 0) - (b.startsWith('NE') ? 1 : 0) || parseInt(a.replace(/\D/g, ''), 10) - parseInt(b.replace(/\D/g, ''), 10) || a.localeCompare(b);
const BUILDING_MAX = 12;
const byName = (a: BrowseRow, b: BrowseRow) => a.o - b.o || a.t.localeCompare(b.t);

type View = {kind: 'state'; name: string; slug: string; rows: BrowseRow[]} | {kind: 'nh'; name: string; nh: string; slug: string; rows: BrowseRow[]; states: string[]; off: NhRow | null};
type NhView = Extract<View, {kind: 'nh'}>;
function view(slug: string): View | null {
  const b = getBrowse();
  const s = b.states.find((x) => x.slug === slug);
  if (s) return {kind: 'state', name: s.name, slug, rows: b.rows.filter((r) => r.st.includes(s.name))};
  const n = b.nhs.find((x) => x.slug === slug);
  if (!n) return null;
  const rows = b.rows.filter((r) => r.nh.includes(n.nh));
  const off = nhRow(n.nh);
  // the projects' states; with no project, the states MoRTH's lists give
  return {kind: 'nh', name: n.label, nh: n.nh, slug, rows, states: rows.length ? [...new Set(rows.flatMap((r) => r.st))].sort() : off?.states ?? [], off};
}
/** "Assam, Nagaland and Manipur", or "5 states and union territories" for more than 3 */
const statesWords = (states: string[]) => (states.length > 3 ? t('browse.hw_answer_states', {n: states.length}) : list(t, states.map((s) => t.place(s))));
function seo(v: View) {
  const c = countRows(v.rows);
  const parts = countWords(c, t).join(t('list.comma')) || t('browse.hw_answer_total', {n: c.n});
  if (v.kind === 'state') return {h1: t('browse.state_h1', {state: v.name}), titles: [t('seo.hw_state_title', {state: v.name}), t('browse.state_h1', {state: v.name})], description: describe(t('seo.hw_state_description', {n: num(c.n), state: v.name, parts}))};
  if (!v.rows.length) {
    // no project record: what MoRTH's lists give, and the live tenders that name it
    const o = v.off;
    const tn = o?.tenders.length ?? 0;
    const nh = v.name;
    const states = statesWords(v.states);
    const title = o?.route || o?.km ? t(tn ? 'seo.nh_title_route_tenders' : 'seo.nh_title_route', {nh}) : tn ? t('seo.nh_title_tenders', {nh}) : t('seo.nh_title_bare', {nh, states});
    const lead = o?.km ? t('seo.nh_desc_km', {nh, km: nhKm(o.km), states}) : t('seo.nh_desc', {nh, states});
    return {h1: t('browse.nh_h1_none', {nh}), titles: [title, t('browse.nh_h1_none', {nh})], description: describe(lead, [tn ? t('seo.nh_desc_tenders', {n: tn}) : null, t('seo.nh_desc_none')])};
  }
  const where = v.states.length > 3 ? t('browse.hw_answer_states', {n: v.states.length}) : v.states.map((s) => t.place(s)).join(t('list.comma'));
  return {h1: t('browse.nh_h1', {nh: v.name}), titles: [t('seo.hw_nh_title', {nh: v.name, n: num(c.n)}), t('browse.nh_h1', {nh: v.name})], description: describe(t('seo.hw_nh_description', {n: num(c.n), nh: v.name, states: where, parts}))};
}

/** What MoRTH's lists say about the NH: route (verbatim), the states it runs through, its length; each with its list. */
function NhAbout({v}: {v: NhView}) {
  const o = v.off;
  if (!o) return null;
  const km = new Map(o.lengths.map((x) => [x.state, x.km]));
  // the 2019 list's lengths under a state name the current list does not use (Jammu and Kashmir, before Ladakh)
  const other = o.lengths.filter((x) => x.km && !o.states.includes(x.state));
  const chip = (s: string) => {
    const k = km.get(s);
    const label = k ? t('list.paren', {text: t.place(s), note: t('browse.km', {km: nhKm(k)})}) : t.place(s);
    const hub = getHub(slugOf(s));
    return (
      <li key={s}>
        {hub && hub.total > 0 ? (
          <Link prefetch={false} className="chip-btn" href={stateHref(hub.slug)}>
            {label}
          </Link>
        ) : (
          <span className="nh-plain">{label}</span>
        )}
      </li>
    );
  };
  // one source per row, the list that row's fact comes from (the km in the state chips: the Length row's list)
  const src = (k: string | null) => {
    const ss = nhSrc(t, k);
    return ss.length ? (
      <span className="f-src">
        <SrcLinks sources={ss} t={t} max={2} label />
      </span>
    ) : null;
  };
  const route: AboutRow = {
    key: 'route',
    label: t('browse.nh_row_route'),
    body: o.route ? (
      <>
        <blockquote className="nh-route">“{o.route}”</blockquote>
        {src(o.route_source)}
      </>
    ) : (
      <span className="f-about-sub">{t('browse.nh_route_none')}</span>
    ),
  };
  const states: AboutRow | null = o.states.length
    ? {
        key: 'states',
        label: t('browse.nh_row_states'),
        body: (
          <>
            <ul className="chips state-chips nh-states">{o.states.map(chip)}</ul>
            {other.length ? <span className="f-about-sub">{t('browse.nh_len_2019', {list: list(t, other.map((x) => t('list.paren', {text: t.place(x.state), note: t('browse.km', {km: nhKm(x.km!)})})))})}</span> : null}
            {!o.lists.includes('morth_2024') ? <span className="f-about-sub">{t('browse.nh_not_2024', {nh: v.name})}</span> : null}
            {src(o.states_source)}
          </>
        ),
      }
    : null;
  const length: AboutRow | null = o.km
    ? {
        key: 'km',
        label: t('browse.nh_row_km'),
        body: (
          <>
            <span>{t('browse.km', {km: nhKm(o.km)})}</span>
            <span className="f-about-sub">{t('browse.nh_km_note', {date: date(t, getNhList()?.sources[o.km_source ?? '']?.as_of ?? null)})}</span>
            {src(o.km_source)}
          </>
        ),
      }
    : null;
  return (
    <div data-slot="nh-about">
      {/* an NH that only the 2024-25 list names: where it runs first, then that no route is published */}
      <About id="s-nh-about" title={t('browse.nh_about', {nh: v.name})} rows={o.route ? [route, states, length] : [states, route, length]} />
    </div>
  );
}

/** The live tenders whose title names the NH, in a state it runs through (backend nh_export.py). The short rows of the
 *  tender pages: a linked project is the plain "Project page" link, as there (a long project name wraps under the row's
 *  own link). */
function NhTenders({v}: {v: NhView}) {
  const o = v.off;
  if (!o?.tenders.length) return null;
  const asOf = getNhList()?.as_of ?? '';
  return (
    <section className="f-sec" aria-labelledby="s-nh-tenders" data-slot="nh-tenders">
      <h2 id="s-nh-tenders">
        {t('browse.nh_tenders_title', {nh: v.name})}
      </h2>
      <p className="f-small f-sec-lede">{t('browse.nh_tenders_note', {nh: v.name, date: date(t, asOf)})}</p>
      <TenderList rows={o.tenders} asOf={asOf} limit={8} filters={o.tenders.length > 8} initialSort="closing" short />
    </section>
  );
}

export async function generateMetadata({params}: {params: Promise<{slug: string; lang?: string}>}): Promise<Metadata> {
  const {slug, lang} = await params;
  pageLocale(lang);
  const v = view(slug)!;
  const {titles, description} = seo(v);
  return pageMeta({titles, description, path: highwaysHref(slug), noindex: v.kind === 'nh' && nhThin(v.rows.length, v.off)});
}

export default async function HighwaysList({params}: {params: Promise<{slug: string; lang?: string}>}) {
  const {slug, lang} = await params;
  pageLocale(lang);
  const v = view(slug);
  if (!v) notFound();
  const b = getBrowse();
  const meta = getMeta();
  const official = getOfficialUc();
  const {h1, description} = seo(v);
  if (v.kind === 'nh' && !v.rows.length) return <NhOnly v={v} h1={h1} description={description} />;
  const c = countRows(v.rows);
  const answer: AnswerPart[] = [{text: t('browse.hw_answer_total', {n: c.n})}, ...(c.built ? [{text: t('browse.being_built', {n: num(c.built)})}] : []), ...(c.late ? [{text: t('browse.late', {n: num(c.late)}), tone: 'late' as const}] : []), ...(c.done ? [{text: t('browse.done', {n: num(c.done)})}] : [])];
  // a state's projects under each NH number; an NH's projects under each state
  const groups = new Map<string, BrowseRow[]>();
  for (const r of v.rows) {
    const keys = v.kind === 'state' ? [r.nh[0] ?? ''] : r.st.length ? r.st : [''];
    for (const k of keys) groups.set(k, [...(groups.get(k) ?? []), r]);
  }
  const keys = [...groups.keys()].sort((a, x) => (a === '' ? 1 : x === '' ? -1 : v.kind === 'state' ? nhOrder(a, x) : a.localeCompare(x)));
  const nhPage = new Map(b.nhs.map((x) => [x.nh, x]));
  const statePage = new Map(b.states.map((x) => [x.name, x]));
  const also =
    v.kind === 'state'
      ? [
          ...(hasPage('t', v.slug) ? [{key: 't', href: tendersHref(v.slug), label: t('browse.also_tenders', {state: v.name})}] : []),
          ...(getRail() && b.rail.states.some((x) => x.slug === v.slug) ? [{key: 'r', href: railStateHref(v.slug), label: t('browse.also_rail', {state: v.name})}] : []),
          ...(getMetro()?.cities ?? []).filter((x) => x.state === v.name && hasPage('mc', x.slug)).map((x) => ({key: 'm-' + x.slug, href: metroCityHref(x.slug), label: t('browse.also_metro', {city: x.city})})),
        ]
      : [];
  // more than this many projects: the groups below "Being built now" are folded
  const fold = v.rows.length > 40;
  const building = v.rows.filter((r) => isBuilding(r.s, r.w)).sort((a, x) => (a.s === 'uc_late' ? 0 : 1) - (x.s === 'uc_late' ? 0 : 1) || a.t.localeCompare(x.t));
  const roadsState = v.kind === 'state' ? getRoads().states.find((x) => x.slug === v.slug) : null;
  // the living map: this road's (or state's) drawn projects, and its counts as the map's key
  const live = v.kind === 'nh' ? nhBox(slug) : stateIds(slug);
  const drawn = live?.n ?? live?.ids.length ?? 0;
  const tally: TallyItem[] = [
    {key: 'all', label: t('w2p.tally.projects', {n: c.n}), n: c.n},
    {key: 'ontime', label: t('w2p.tally.ontime'), n: c.built - c.late, s: 'uc_on_time' as const},
    {key: 'late', label: t('w2p.tally.late'), n: c.late, s: 'uc_late' as const},
    {key: 'done', label: t('w2p.tally.done'), n: c.done, s: 'completed' as const},
  ].filter((x) => x.key === 'all' || x.n > 0);
  if (drawn < c.n) tally.push({key: 'drawn', label: t('w2p.tally.drawn', {n: drawn}), n: drawn});
  const corridors = v.kind === 'state' ? getCorridorRows().filter((x) => x.states.includes(v.name) && hasPage('c', x.slug)).sort((a, x) => a.name.localeCompare(x.name)) : [];
  return (
    <PageFrame here={here(`/highways/${slug}/`)}
      t={t}
      asOf={b.as_of || meta.as_of}
      fixture={meta.data_mode === 'fixture'}
      ld={pageLd({path: highwaysHref(slug), name: h1, description, crumbs: [{name: t('browse.crumb'), path: highwaysHref()}], type: 'CollectionPage', about: v.kind === 'state' ? {name: v.name, region: v.name} : undefined})}
    >
      <LiveLayout
        kind={v.kind === 'nh' ? 'nh' : 'state-list'}
        head={
          <>
            <PageHead t={t} crumbs={[{slug: '', name: t('browse.crumb'), href: highwaysHref()}]} here={v.name} title={h1} answer={answer} />
            <p className="f-small">{t('browse.list_note', {date: date(t, b.as_of || meta.as_of)})}</p>
            {/* what the counts cover (lib/status.ts isBuilding: construction contracts only), and Parliament's count for
                the state beside it: our records are not every work (05-Dec-2026 reality check) */}
            <p className="f-small" data-slot="counts-basis">{t('browse.counts_basis')}</p>
            {v.kind === 'state' && official?.by_state[v.name] ? (
              <p className="f-small" data-slot="official-uc">
                {t('browse.official_uc', {state: t.place(v.name), n: num(official.by_state[v.name].n), date: date(t, official.source.date)})}{' '}
                <a href={official.source.url} target="_blank" rel="noopener noreferrer">
                  {t('home.official_uc_src')}
                </a>
              </p>
            ) : null}
          </>
        }
        map={live?.ids.length ? <NhLive ids={live.ids} bbox={live.bbox ?? null} name={v.name} tally={tally} tallyLabel={t('w2p.tally.label', {name: v.name})} /> : null}
      >
        {/* the answer most visitors came for, first: what is being built now, late ones on top */}
        {building.length ? (
          <section className="f-sec b-group" aria-labelledby="g-building" data-slot="being-built">
            <h2 id="g-building">
              {t('browse.building_now')} <span className="count">{num(building.length)}</span>
            </h2>
            <ProjectLinks rows={building.slice(0, BUILDING_MAX)} t={t} place={v.kind === 'state' ? 'district' : 'state'} />
            {building.length > BUILDING_MAX ? <p className="b-more">{t('browse.building_more', {n: num(building.length - BUILDING_MAX)})}</p> : null}
          </section>
        ) : null}
        {/* folded groups are their own index (heading + count); the jump chips are for an open list only */}
        {keys.length > 3 && !fold ? (
          <nav className="f-sec b-jump" aria-labelledby="g-jump" data-slot="jump">
            <h2 id="g-jump">{t(v.kind === 'state' ? 'browse.all_by_nh' : 'browse.all_by_state')}</h2>
            <CountChips items={keys.map((k) => ({key: k || '-', href: '#g-' + (k || 'none').replace(/\W+/g, '-'), label: k === '' ? t(v.kind === 'state' ? 'browse.no_nh' : 'browse.no_state') : v.kind === 'state' ? nhLabel(k) : t.place(k), n: groups.get(k)!.length}))} />
          </nav>
        ) : null}
        {keys.map((k) => {
          const rows = [...groups.get(k)!].sort(byName);
          const link = v.kind === 'state' ? (nhPage.has(k) ? {href: highwaysHref(nhPage.get(k)!.slug), text: t('browse.all_on_nh', {n: num(nhPage.get(k)!.n), nh: nhLabel(k)})} : null) : statePage.has(k) ? {href: highwaysHref(statePage.get(k)!.slug), text: t('browse.state_h1', {state: k})} : null;
          const title = k === '' ? t(v.kind === 'state' ? 'browse.no_nh' : 'browse.no_state') : v.kind === 'state' ? nhLabel(k) : t.place(k);
          const gid = 'g-' + (k || 'none').replace(/\W+/g, '-');
          const body = (
            <>
              <ProjectLinks rows={rows} t={t} place={v.kind === 'state' ? 'district' : undefined} />
              {link && rows.length < (v.kind === 'state' ? nhPage.get(k)!.n : statePage.get(k)!.n) ? (
                <p className="b-more">
                  <Link prefetch={false} href={link.href}>
                    {link.text}
                  </Link>
                </p>
              ) : null}
            </>
          );
          // a long list folds each group: the heading and count show, the rows stay in the page as plain links
          // (crawlers and a reader who opens the group reach every project); a jump link opens its group
          return fold ? (
            <details className="f-sec b-group b-fold" key={k || '-'} id={gid}>
              <summary>
                <h2>
                  {title} <span className="count">{num(rows.length)}</span>
                </h2>
              </summary>
              {body}
              <OpenOnHash id={gid} hash={'#' + gid} />
            </details>
          ) : (
            <section className="f-sec b-group" key={k || '-'} aria-labelledby={gid}>
              <h2 id={gid}>
                {title} <span className="count">{num(rows.length)}</span>
              </h2>
              {body}
            </section>
          );
        })}
        {v.kind === 'nh' ? (
          <>
            <NhAbout v={v} />
            <NhTenders v={v} />
          </>
        ) : null}
        {corridors.length ? (
          <Section id="b-corridors" title={t('browse.corridors')}>
            <CountChips items={corridors.map((x) => ({key: x.slug, href: corridorHref(x.slug), label: t.named(x.name), title: t.official(x.name)}))} />
          </Section>
        ) : null}
        {also.length ? (
          <Section id="b-also" title={t('browse.also', {state: v.name})}>
            <CountChips items={also} />
          </Section>
        ) : null}
        <NextSteps
          t={t}
          items={[
            {href: placeHref(v.kind === 'state' ? 'state' : 'nh', v.name), label: t('browse.next_map', {name: v.name})},
            roadsState ? {href: stateRoadsHref(roadsState.slug), label: t('roads.state_h1', {state: v.name})} : null,
            v.kind === 'state' && hasPage('t', v.slug) ? {href: tendersHref(v.slug), label: t('browse.also_tenders', {state: v.name})} : null,
            {href: highwaysHref(), label: t(v.kind === 'state' ? 'browse.next_other_state' : 'browse.next_other_nh')},
          ]}
        />
      </LiveLayout>
    </PageFrame>
  );
}

/** The page of an NH that no project record names: MoRTH's facts, the line that says so, the live tenders that name it. */
function NhOnly({v, h1, description}: {v: NhView; h1: string; description: string}) {
  const b = getBrowse();
  const meta = getMeta();
  const nhs = getNhList();
  const o = v.off;
  const tn = o?.tenders.length ?? 0;
  const answer: AnswerPart[] = [...(o?.km ? [{text: t('browse.km', {km: nhKm(o.km)})}] : []), ...(v.states.length ? [{text: statesWords(v.states)}] : []), ...(tn ? [{text: t('tenders.count', {n: tn})}] : [])];
  const lists = (o?.lists ?? []).flatMap((k) => nhSrc(t, k));
  const hubs = v.states.map((s) => getHub(slugOf(s))).filter((h): h is NonNullable<typeof h> => !!h && h.total > 0);
  return (
    <PageFrame here={here(`/highways/${v.slug}/`)}
      t={t}
      asOf={nhs?.as_of || b.as_of || meta.as_of}
      fixture={meta.data_mode === 'fixture'}
      ld={pageLd({path: highwaysHref(v.slug), name: h1, description, crumbs: [{name: t('browse.crumb'), path: highwaysHref()}], about: {name: v.name, region: v.states.length === 1 ? v.states[0] : null}})}
    >
      <PageHead t={t} crumbs={[{slug: '', name: t('browse.crumb'), href: highwaysHref()}]} here={v.name} title={h1} answer={answer} />
      {lists.length ? (
        <AsOf>
          {t('frame.source')}: <SrcLinks sources={lists} t={t} max={2} label />
        </AsOf>
      ) : null}
      <p className="f-lead nh-none" data-slot="nh-none">
        {t(tn ? 'browse.nh_none' : 'browse.nh_none_quiet', {nh: v.name})}
      </p>
      <NhAbout v={v} />
      <NhTenders v={v} />
      <NextSteps
        t={t}
        items={[
          ...hubs.slice(0, 3).map((h) => ({href: stateHref(h.slug), label: t('hub.h1', {state: h.name})})),
          {href: highwaysHref(), label: t('browse.next_other_nh')},
        ]}
      />
    </PageFrame>
  );
}
