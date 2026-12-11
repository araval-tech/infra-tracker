import type {Metadata} from 'next';
import Link from '@/components/link';
import {notFound} from 'next/navigation';
import {money, duration, num, date, dots} from '@/i18n';
import {getCorridor, getPages, getMeta, getProject} from '@/lib/data';
import {pageMeta, pageLd, describe, sentence, facets, shortName, DESC_MAX} from '@/lib/seo';
import {STATUS_KEYS} from '@/lib/status';
import {addDays} from '@/lib/format';
import type {CorridorPackage, CorridorView, RollupPart, Src} from '@/lib/model-extra';
import {StatusChip, ProgressBar} from '@/components/ui';
import {EventLog, CostLineage, RollupLine, SrcLink, SrcLinks, rollupPartText} from '@/components/evidence';
import {NhStone} from '@/components/marks';
import {fmtParamsClient} from '@/components/project/params';
import {PageFrame, PageHead, KeyFacts, Section, More, Fold, Actions, Tally, About, type KeyFact, type TallyItem, NextSteps, Summary, Questions} from '@/components/frame/frame';
import {corridorSummary, corridorQuestions} from '@/lib/summary';
import {stateSteps} from '@/lib/next-steps';
import {History, type HistoryItem} from '@/components/frame/history';
import {RosterSection} from '@/components/frame/roster';
import {WhereItStands} from '@/components/rail/where-it-stands';
import type {LegendItem, OverlayCard} from '@/components/project/overlay-map';
import {LiveLayout} from '@/components/w2p/live-layout';
import {RoutePicture} from '@/components/project/route-picture';
import {CorridorLive, type TickerItem} from '@/components/w2p/corridor-live';
import {RbRow} from '@/components/w2p/roadbook-row';
import {corridorPath} from '@/lib/w2p-data';
import {Share} from '@/components/project/share';
import {PackageFilter, type PkgFilter} from '@/components/project/package-filter';
import {TenderList} from '@/components/tenders/tender-list';
import {projectHref, corridorHref, NO_PAGE} from '@/lib/paths';
import {Term} from '@/components/term';
import {ArrowRight} from '@/components/icons';
import {showsProgress, cancelledNoBar} from '@/components/project-card';
import type {Overlay} from '@/components/map/india-map';
import {FollowRow} from '@/components/follow/feed-link';
import {TellUs} from '@/components/tellus/tell-us';
import {feedPath} from '@/lib/feeds';
import {pageT, pageLocale} from '@/i18n/page';
import {here} from '@/lib/lang-links';
import {newsFor} from '@/lib/news';
import {InTheNews} from '@/components/news/in-the-news';

export const dynamicParams = false;
const t = pageT;

export function generateStaticParams() {
  return getPages().c.map((slug) => ({slug}));
}

/** the roll-up in one line: "7 done · 6 being built (all late)"; `sep`: another separator (a sentence takes "; ") */
const rollupText = (parts: RollupPart[], sep = t('list.dot')) => parts.map((p) => rollupPartText(t, p)).join(sep);
const shareLine = (c: CorridorView) => t('corridor.share_text', {name: t.named(c.name), rollup: rollupText(c.rollup.parts)});

/** Title and description from the page's own facts: the package roll-up, the length, the names it also goes by. */
function seo(slug: string) {
  const c = getCorridor(slug);
  const opened = c.events.some((e) => e.firm && OPEN_TYPES.has(e.type) && e.date_kind === 'actual' && e.scope !== 'section' && e.date);
  const what = facets(['status', opened ? 'opening' : c.scheduled_last ? 'completion' : null, c.cost?.cost_cr ? 'cost' : null]);
  // the other name people search by ("NE-4", "DME"): a road number first, else a short abbreviation; only if the name lacks it
  const aka = [...c.aliases.filter((a) => /^(NE|NH)[- ]?\d/i.test(a)), ...c.aliases.filter((a) => a.length <= 12)].find((a) => !c.name.toLowerCase().includes(a.toLowerCase())) ?? null;
  // the name in the page's language (data contract 2.36; the English name on English pages)
  const cn = t.named(c.name);
  const named = aka ? `${cn} (${aka})` : null;
  const titles = [named && `${named}: ${what}`, named && what.includes(t('list.comma')) && `${named}: ${what.split(t('list.comma')).slice(0, 2).join(t('list.comma'))}`, `${cn}: ${what}`, named && `${named}: ${t('seo.facet.status')}`, `${cn}: ${t('seo.facet.status')}`, cn === c.name ? shortName(c.name) : cn];
  const km = c.length_km ? ` (${t('frame.list.km', {km: num(c.length_km, 0)})})` : '';
  const head = `${cn}${km}: `;
  // as many of the roll-up's parts as fit, whole
  const parts = c.rollup.parts.map((p) => rollupPartText(t, p));
  let roll = '';
  for (const p of parts) {
    const next = roll ? roll + t('list.semi') + p : p;
    if (head.length + next.length + 1 > DESC_MAX) break;
    roll = next;
  }
  const description = describe(head + sentence(roll || t('search.corridor_meta', {n: c.package_count})), [
    c.parent ? sentence(t('seo.c_section', {parent: t.named(c.parent.name)})) : null,
    c.aliases.length ? sentence(t('corridor.aka', {names: c.aliases.join(', ')})) : null,
    t('seo.tail'),
  ]);
  return {c, titles, description};
}

export async function generateMetadata({params}: {params: Promise<{slug: string; lang?: string}>}): Promise<Metadata> {
  const {slug, lang} = await params;
  pageLocale(lang);
  const {titles, description} = seo(slug);
  return pageMeta({titles, description, path: corridorHref(slug), image: `og/c-${slug}.png`, type: 'article'});
}

const kmText = (p: CorridorPackage, approx = false) => {
  const [a, b] = p.km;
  if (a === null || b === null) return t('corridor.km_unknown');
  const f = (x: number) => (x % 1 ? num(x, x * 10 % 1 ? 2 : 1) : num(x));
  return t(approx ? 'corridor.km_about' : 'corridor.km', {from: f(a), to: f(b)});
};
/** "Package III" from NHAI's "Pkg III"; another label as given; a spur its branch name */
const pkgLabel = (label: string) => {
  const m = /^Pkg\s*0*(.+)$/i.exec(label);
  return m ? t('related.package_n', {n: m[1]}) : label;
};
const pkgWord = (p: CorridorPackage) => (p.label ? pkgLabel(p.label) : p.chain === 'spur' ? p.branch ?? t('corridor.spur') : null);
/** the package's short name: "Phase I" in the page's words when the build kept only its phase number */
const pkgShort = (p: CorridorPackage) => (p.phase ? t('corridor.phase', {n: p.phase}) : t.official(p.name) ? t.named(p.name) : p.short);
/** the chip's label and the one fact that goes with it, after the verified events (as on the package's own page) */
function pkgState(p: CorridorPackage, asOf: string): {label?: string; fact: string | null; late: boolean; days?: number} {
  const span = (d: number, round = false) => duration(t, addDays(asOf, -d), asOf, 'short', round);
  if (p.lead?.kind === 'opened' && p.status === 'open_pending') return {label: t('status_short.opened'), fact: p.lead.delay !== null ? (p.lead.delay > 30 ? t('card.opened_late', {duration: span(p.lead.delay, true)}) : t('card.opened_on_time')) : null, late: (p.lead.delay ?? 0) > 30};
  if (p.lead?.kind === 'reawarded') return {label: t('status_short.reawarded'), fact: p.lead.date ? date(t, p.lead.date) : null, late: false};
  if (p.lead?.kind === 'l1' || p.lead?.kind === 'retendered') return {fact: t('card.retendered'), late: false};
  if (p.status === 'work_done') return {fact: t('card.not_marked_complete'), late: false};
  if (isLate(p) && p.late_days) return {fact: t('card.late_by', {duration: span(p.late_days)}), late: true, days: p.late_days};
  return {fact: null, late: false};
}

/** which filters a package's row answers to (frame.css hides the rest): "done" is NHAI's completed, nothing else */
const isDone = (p: CorridorPackage) => p.status === 'completed';
/** the packages that build the road: works packages that are construction contracts (contract 2.22: a maintenance,
 *  safety or other contract is named apart, never "being built" or "late"; scripts/prepare-views.mjs isWorksPkg) */
const isWorks = (p: CorridorPackage) => p.role === 'works' && (!p.wc || p.wc === 'construction');
const isLate = (p: CorridorPackage) => p.status === 'uc_late' && isWorks(p);
const isBuilding = (p: CorridorPackage) => (p.status === 'uc_late' || p.status === 'uc_on_time') && isWorks(p);
/** open to traffic, going by the package's status: finished, or open with some work left */
const isOpen = (p: CorridorPackage) => p.status === 'completed' || p.status === 'open_pending';
const pkClass = (p: CorridorPackage) => [isDone(p) ? 'pk-done' : null, isLate(p) ? 'pk-late' : null, isBuilding(p) ? 'pk-building' : null].filter(Boolean).join(' ') || undefined;

/** One row of the roadbook: where it lies (km), its status with the one fact that goes with it, cost and length,
 *  the work-done bar while it is being built, and how its line is drawn. Hovering lights its line on the map. */
function PackageRow({p, asOf}: {p: CorridorPackage; asOf: string}) {
  const st = pkgState(p, asOf);
  const name = dots(t, [pkgWord(p), p.sub ? t.named(p.sub) : pkgShort(p)]);
  const tags = [
    p.chain === 'spur' && p.label ? p.branch ?? t('corridor.spur') : null,
    p.role !== 'works' && t.has('corridor.role.' + p.role) ? t('corridor.role.' + p.role) : p.role === 'works' && p.wc && p.wc !== 'construction' ? t('wc.' + p.wc) : null,
    p.route !== 'exact' ? t('corridor.route.' + p.route) : null,
    !p.page ? t(NO_PAGE) : null,
  ];
  const body = (
    <>
      <span className="f-row-name" title={p.name}>
        {name}
      </span>
      <span className="w2-rb-status">
        <StatusChip s={p.status} t={t} short label={st.label} />
        {st.fact ? <span className={st.late ? 'w2-rb-late' : 'w2-rb-fact'}>{st.days !== undefined ? t('card.late_by', {duration: duration(t, addDays(asOf, -(st.days ?? 0)), asOf, 'short')}) : st.fact}</span> : null}
      </span>
      <span className="w2-rb-nums">{dots(t, [p.cost_cr !== null ? money(t, p.cost_cr * 1e7, true) : null, p.len ? t('frame.list.km', {km: num(p.len, p.len % 1 ? 1 : 0)}) : null])}</span>
      {p.pct !== null && showsProgress(p.status, p.lead?.kind) ? (
        <span className="f-row-prog">
          {cancelledNoBar(p.status, p.lead?.kind) ? null : <ProgressBar pct={p.pct} s={p.status} label={t('a11y.progress', {pct: p.pct.toFixed(0)})} />}
          <span>{t(cancelledNoBar(p.status, p.lead?.kind) ? 'card.progress_cancelled' : 'card.progress', {pct: p.pct % 1 ? p.pct.toFixed(1) : p.pct.toFixed(0)})}</span>
        </span>
      ) : null}
      {dots(t, tags) ? <span className="w2-rb-tags">{dots(t, tags)}</span> : null}
    </>
  );
  return (
    <RbRow id={p.id} className={pkClass(p)} drawn={p.route !== 'none'} name={name || pkgShort(p)} s={p.status}>
      <span className="w2-rb-km">{kmText(p, !!p.km_approx && p.km[0] !== null)}</span>
      <span className="w2-rb-mark" aria-hidden="true" data-route={p.route} />
      {p.page ? (
        <Link prefetch={false} className="w2-rb-link" href={projectHref(p.id)}>
          {body}
        </Link>
      ) : (
        <div className="w2-rb-link">{body}</div>
      )}
    </RbRow>
  );
}
const OPEN_TYPES = new Set(['opened_trial', 'opened', 'inauguration']);
/** the tally's label for each roll-up status: the status words alone ("Being built"), from the status labels */
const TALLY: Record<string, string> = {
  completed: 'status_short.completed',
  open_to_traffic: 'status_short.open_pending',
  under_construction: 'frame.being_built',
  awarded_not_started: 'status.awarded',
  approved_not_awarded: 'status.approved',
  terminated: 'status_short.terminated',
  work_done: 'status.work_done',
};

export default async function CorridorPage({params}: {params: Promise<{slug: string; lang?: string}>}) {
  const {slug, lang} = await params;
  pageLocale(lang);
  if (!getPages().c.includes(slug)) notFound();
  const c = getCorridor(slug);
  const meta = getMeta();
  const statusLabel = (s: number) => t('status_short.' + STATUS_KEYS[s]);
  const pkgs = c.groups.flatMap((g) => g.packages);
  const byId = new Map(pkgs.map((p) => [p.id, p]));
  const overlay: Overlay = {
    colour: 'status',
    lines: {
      type: 'FeatureCollection',
      // numeric ids: the fly-through lights each line through its feature state
      features: c.map.features.map((f, i) => ({
        ...f,
        id: i,
        properties: {...f.properties, tip: dots(t, [pkgWord(byId.get(f.properties.id)!) ?? f.properties.l, statusLabel(f.properties.s), f.properties.a ? t('map.approx_tip') : null])},
      })),
    },
  };
  // a tap on a package's line opens its card (with a link to its page)
  const cards: Record<string, OverlayCard> = {};
  for (const p of pkgs) {
    const st = pkgState(p, c.as_of);
    cards[p.id] = {
      title: dots(t, [pkgWord(p), p.sub ? t.named(p.sub) : p.places ? t.named(p.places) : pkgWord(p) ? null : pkgShort(p)]) || pkgShort(p),
      sub: kmText(p),
      chip: {kind: 'status', s: p.status, label: st.label ?? null},
      fact: st.fact,
      late: st.late,
      cost: p.cost_cr !== null ? money(t, p.cost_cr * 1e7, true) : null,
      pct: showsProgress(p.status, p.lead?.kind) ? p.pct : null,
      href: p.page ? projectHref(p.id) : null,
    };
  }
  const hasApprox = c.map.features.some((f) => f.properties.a === 1);
  const legend: LegendItem[] = [{kind: 'exact', label: t('corridor.map_legend_exact')}];
  if (hasApprox) legend.push({kind: 'approx', label: t('corridor.map_legend_approx')});
  const names: Record<string, string> = {[c.id]: c.name};
  for (const p of pkgs) names[p.id] = dots(t, [pkgWord(p), p.sub ?? pkgShort(p)]);
  const crumbs = c.parent ? [{slug: c.parent.slug, name: c.parent.name, page: c.parent.page}] : [];
  const nh = c.nh.find((x) => /^NE/i.test(x)) ?? c.nh[0];
  const km = c.length_km ? num(c.length_km, 0) : null;
  const reg: Src[] = c.source ? [{label: t('src.nhai_dl'), url: c.source.url, kind: 'nhai_dl', date: c.source.snapshot_date}] : [];
  // the first verified opening of the corridor as a whole, and the one note where a source disagrees with NHAI's list
  const opened = c.events.filter((e) => e.firm && OPEN_TYPES.has(e.type) && e.date_kind === 'actual' && e.scope !== 'section' && e.date).sort((a, b) => String(a.date).localeCompare(String(b.date)))[0];
  const notDone = pkgs.filter((p) => isWorks(p) && !['completed', 'open_pending'].includes(p.status)).length;
  const conflict = c.recon.find((r) => r.firm && r.severity === 'conflict');
  const held = c.events.filter((e) => !e.firm).length;
  const lineage = c.costs && c.costs.rows.filter((r) => r.firm).length > 1 ? <CostLineage log={c.costs} t={t} /> : null;
  const works = pkgs.filter(isWorks).length;
  // one package count on the page: the packages that build the road. Repair / upkeep / study contracts on the same
  // road are named apart (a corridor that holds nothing else keeps the plain count).
  const nPk = works || c.package_count;
  const nOther = works ? pkgs.length - works : 0;
  // can you drive it end to end? Only from the works packages' statuses, in the order they lie along the road.
  const worksPk = pkgs.filter(isWorks);
  const noStatus = worksPk.filter((p) => p.status === 'unknown');
  const shut = worksPk.filter((p) => p.status !== 'unknown' && !isOpen(p));
  const shutNames = shut.map((p) => pkgWord(p) ?? p.sub ?? pkgShort(p)).filter(Boolean);
  const openLine = !worksPk.length
    ? null
    : shut.length === worksPk.length
      ? t('frame.corridor.open.none', {n: worksPk.length})
      : shut.length
        ? t('frame.corridor.open.some', {k: num(shut.length), n: num(worksPk.length)})
        : noStatus.length
          ? t('frame.corridor.open.unknown', {n: noStatus.length})
          : t('frame.corridor.open.all', {n: worksPk.length});
  const openList =
    shut.length && shut.length < worksPk.length && shutNames.length === shut.length
      ? t('frame.corridor.open.list', {names: shut.length > 6 ? t('frame.corridor.open.list_more', {names: shutNames.slice(0, 5).join(t('list.comma')), n: num(shut.length - 5)}) : shutNames.join(t('list.comma'))})
      : null;
  // the summary paragraph and the questions the data answers (src/lib/summary.ts)
  const summary = corridorSummary(c, t);
  const builders = new Map<string, number>();
  let builderKnown = 0;
  const builderSrc: Src[] = [];
  for (const p of worksPk) {
    if (!p.page) continue;
    const b = getProject(p.id).builder;
    if (!b?.name) continue;
    builderKnown++;
    builders.set(b.name, (builders.get(b.name) ?? 0) + 1);
    for (const s of b.src) if (s.url && !builderSrc.some((x) => x.url === s.url)) builderSrc.push(s);
  }
  // the due date and the cost are the tiles; only what the tiles cannot say is asked
  const questions = corridorQuestions(c, t, {worksPk, isOpen, isDone, reg, builders, builderKnown, builderSrc: builderSrc.length ? builderSrc : reg});
  // the package list's filter: finished packages are folded away until asked for
  const listed = pkgs.filter((p) => p.status !== 'unknown');
  const nDone = listed.filter(isDone).length;
  const filterOn = nDone > 0 && nDone < listed.length;
  // the chips count what the page counts everywhere else: the packages that build the road
  const counted = works ? listed.filter(isWorks) : listed;
  const chips: {key: PkgFilter; label: string; n: string}[] = (
    [
      ['open', counted.filter((p) => !isDone(p)).length],
      ['late', counted.filter(isLate).length],
      ['building', counted.filter(isBuilding).length],
      ['all', counted.length],
    ] as [PkgFilter, number][]
  )
    .filter(([k, n]) => n > 0 || k === 'open')
    .map(([k, n]) => ({key: k, label: t('frame.corridor.filter.' + k), n: num(n)}));

  // 2. key facts, each from NHAI's list
  const dueRange = !!(c.scheduled_first && c.scheduled_last && c.scheduled_first.slice(0, 7) !== c.scheduled_last.slice(0, 7));
  const due = c.scheduled_first && c.scheduled_last ? (c.scheduled_first.slice(0, 7) === c.scheduled_last.slice(0, 7) ? date(t, c.scheduled_last) : t('frame.corridor.range', {first: date(t, c.scheduled_first, 'month'), last: date(t, c.scheduled_last, 'month')})) : null;
  const openedOn = opened ? date(t, String(opened.date).slice(0, 10), opened.precision === 'datetime' ? 'day' : opened.precision) : null;
  const facts: KeyFact[] = [
    // the length MoRTH lists for the whole road where it lists one (05-Dec-2026: VRK 639 km, the packages we hold 491 km);
    // the sum of the packages on record beside it, labelled as such
    c.official_length
      ? {key: 'length', label: t('frame.list.col.length'), value: t('frame.list.km', {km: num(c.official_length.km, 0)}), note: dots(t, [c.official_length.status ? t('frame.corridor.listed_status', {status: c.official_length.status}) : null, km ? t('frame.corridor.pkg_sum', {km, n: num(nPk)}) : null]), term: 'PACKAGE', sources: c.official_length.url ? [{label: t('home.official_uc_src'), url: c.official_length.url, kind: 'sansad'}] : reg}
      : {key: 'length', label: t('frame.list.col.length'), value: km ? t('frame.list.km', {km}) : null, note: dots(t, [km ? t('frame.corridor.pkg_sum', {km, n: num(nPk)}) : t('search.corridor_meta', {n: nPk}), nOther ? t('frame.corridor.plus_other', {n: nOther}) : null]), term: 'PACKAGE', sources: reg},
    {key: 'due', label: t(c.scheduled_last && c.scheduled_last < c.as_of ? 'frame.fact.was_due' : 'frame.fact.due'), value: due, note: dots(t, [dueRange ? t('frame.corridor.range_note') : null, openedOn ? t('corridor.first_opened', {date: openedOn}) : null]) || (due ? null : t('frame.note.no_date')), sources: openedOn && opened ? [...reg, ...opened.sources].slice(0, 2) : reg},
    {key: 'cost', label: t('frame.fact.cost'), value: c.cost?.cost_cr ? money(t, c.cost.cost_cr * 1e7, true) : null, note: c.cost?.cost_cr ? (c.cost.packages_of && c.cost.packages < c.cost.packages_of ? t('corridor.cost_of', {k: c.cost.packages, n: c.cost.packages_of}) : t('corridor.cost_sum')) : null, sources: c.cost?.cost_cr ? reg : []},
    {key: 'late', label: t('frame.corridor.fact.late'), value: num(c.rollup.late), note: t('frame.corridor.note.of_works', {n: nPk}), tone: c.rollup.late ? 'late' : undefined, sources: reg},
  ];
  // 3. beside the map: every status the packages are in
  const tally: TallyItem[] = c.rollup.parts.map((p) => {
    return {key: p.k, label: t(TALLY[p.k] ?? 'corridor.tally.' + p.k), value: num(p.n), note: p.late ? (p.late === p.n ? t('frame.corridor.note.all_late') : t('search.late_count', {n: p.late})) : null, tone: 'late'};
  });
  const tallyMore = (
    <>
      {held ? (
        <p className="f-tally-more">
          <a href="#s-events">{t('story.held_short', {n: held})}</a> <Term k="POSSIBLE">{t('glossary.what')}</Term>
        </p>
      ) : null}
    </>
  );
  // 4. the dated history
  const history: HistoryItem[] = c.timeline.map((it) => ({
    date: it.date.slice(0, 10),
    precision: it.precision,
    kind: it.kind === 'floor' ? 'planned' : it.kind,
    text: it.msg ? t.msg(it.msg) : t('timeline.' + it.key, fmtParamsClient(t, it.params)),
    sources: it.src ? [it.src] : [],
  }));
  // 5. caveats and sources
  const notes: {text: string; sources: Src[]}[] = [];
  if (conflict && notDone) notes.push({text: t('corridor.note_not_done', {n: notDone, date: date(t, c.as_of)}), sources: reg});
  if (c.length_overlap) notes.push({text: t('corridor.length_overlap'), sources: []});
  if (c.off_map.length) notes.push({text: t('corridor.off_map_short', {n: c.off_map.length}), sources: []});
  const seen = new Set<string>();
  const sources = [...reg, ...c.timeline.flatMap((it) => (it.src ? [it.src] : [])), ...c.events.filter((e) => e.firm).flatMap((e) => e.sources)].filter((x) => {
    const k = x.url ?? x.label;
    if (seen.has(k)) return false;
    seen.add(k);
    return true;
  });

  // 6. the living map: the fly-through's ticker (the works packages, in the order the flight passes them) and its end
  const ROLL_KEY: Record<string, string> = {completed: 'completed', open_pending: 'open_to_traffic', work_done: 'work_done', uc_late: 'under_construction', uc_on_time: 'under_construction', awarded: 'awarded_not_started', approved: 'approved_not_awarded', terminated: 'terminated', unknown: 'not_published'};
  const drawnIds = new Set(c.map.features.map((f) => f.properties.id));
  const ticker: TickerItem[] = (worksPk.length ? worksPk : pkgs).map((p) => {
    const st = pkgState(p, c.as_of);
    return {
      id: p.id,
      label: pkgWord(p) ?? pkgShort(p),
      place: pkgWord(p) ? p.sub ?? pkgShort(p) : null,
      word: dots(t, [st.label ?? t('status_short.' + p.status), st.fact]),
      s: p.status,
      drawn: !drawnIds.has(p.id) ? 'none' : p.route === 'approx' ? 'approx' : 'exact',
      tally: p.lead?.kind === 'reawarded' ? 're_awarded' : ROLL_KEY[p.status] ?? null,
    };
  });
  const tallyKeys: [string, string][] = c.rollup.parts.map((x) => [x.k, t(TALLY[x.k] ?? 'corridor.tally.' + x.k)]);
  const costFact = facts.find((f) => f.key === 'cost');
  const flySummary = {
    count: dots(t, [t('search.corridor_meta', {n: nPk}), km ? t('frame.list.km', {km}) : null]),
    rollup: rollupText(c.rollup.parts),
    due: due ? t('w2p.fly.due', {range: due}) : null,
    cost: costFact?.value ? dots(t, [costFact.value, costFact.note ?? null]) : null,
  };
  return (
    <PageFrame here={here(corridorHref(slug))}
      t={t}
      asOf={c.as_of}
      fixture={meta.data_mode === 'fixture'}
      ld={pageLd({
        path: corridorHref(slug),
        name: t.named(c.name),
        description: seo(slug).description,
        crumbs: crumbs.map((x) => ({name: t.named(x.name), path: x.page !== false ? corridorHref(x.slug) : null})),
        about: {name: c.name, alternateName: c.aliases, region: c.states?.length === 1 ? c.states[0] : null},
        faq: questions.map((x) => ({q: x.q, a: x.a})),
      })}
    >
      <LiveLayout
        kind="corridor"
        head={
          <>
            <PageHead
              t={t}
              crumbs={crumbs}
              mark={<NhStone nh={nh} t={t} />}
              title={t.named(c.name)}
              official={t.official(c.name)}
              sub={dots(t, [c.parent ? t('corridor.section_of', {name: t.named(c.parent.name)}) : t.msg(c.kind_label), c.aliases.length ? t('corridor.aka', {names: c.aliases.join(', ')}) : null]) || null}
              /* the tiles say it; the status count sits under the milestones */
              answer={[]}
            />
            <KeyFacts facts={facts} t={t} />
            {openLine ? (
              <p className="f-open-line" data-slot="openness">
                <b>{openLine}</b>
                {openList ? ' ' + openList : ''}
              </p>
            ) : null}
            <Summary t={t} lines={summary} />
          </>
        }
        map={<CorridorLive slug={slug} overlay={overlay} bbox={c.bbox} name={c.name} legend={legend} cards={cards} fly={corridorPath(slug)} ticker={ticker} tallyKeys={tallyKeys} summary={flySummary} />}
      >
        {/* one tracker: each step counted over the packages (contract 2.16), the status count as one line under it;
            an export without the block keeps the status tally */}
        {c.milestones?.steps?.length ? (
          <WhereItStands ms={c.milestones} t={t} anchors={{tenders: c.tenders.length ? 's-tenders' : undefined}}>
            <p className="f-tally-more f-stands-count">
              <b>{t('corridor.rollup_title')}:</b> <RollupLine parts={c.rollup.parts} t={t} />
            </p>
            {tallyMore}
          </WhereItStands>
        ) : (
          <Tally id="s-stands" title={t('corridor.rollup_title')} items={tally}>
            {tallyMore}
          </Tally>
        )}

        {/* the road drawn package by package, with the towns, roads and rivers around it (contract 2.44) */}
        <RoutePicture pic={c.picture} name={c.name} t={t} />

        <Section id="s-packages" title={t('corridor.packages_title')} className="w2-rb">
          <p className="w2-lede">{t('w2p.rb.lede')}</p>
          {(() => {
            const list = (
              <>
          {c.groups.map((g, gi) => {
            const shown = g.packages.filter((p) => p.status !== 'unknown');
            return (
              <div key={gi} className="f-group" data-has={['all', shown.some((p) => !isDone(p)) ? 'open' : null, shown.some(isLate) ? 'late' : null, shown.some(isBuilding) ? 'building' : null].filter(Boolean).join(' ')}>
                {g.name ? (
                  <h3 className="f-group-h">
                    {g.page ? (
                      <Link prefetch={false} href={corridorHref(g.slug!)}>
                        {t.named(g.name)}
                        <ArrowRight />
                      </Link>
                    ) : (
                      t.named(g.name)
                    )}
                    <span className="count">{t('list.dot')}{t('search.corridor_meta', {n: shown.length})}</span>
                  </h3>
                ) : null}
                {shown.length ? (
                  <>
                    <ol className="f-rows w2-rb-rows">
                      {shown.map((p) => (
                        <PackageRow key={p.id} p={p} asOf={c.as_of} />
                      ))}
                    </ol>
                  </>
                ) : null}
              </div>
            );
          })}
          {/* packages NHAI publishes no status for: one folded line after the list */}
          {pkgs.some((p) => p.status === 'unknown') ? (
            <details className="fold-line">
              <summary>{t('fold.no_status', {n: pkgs.filter((p) => p.status === 'unknown').length})}</summary>
              <ol className="f-rows w2-rb-rows">
                {pkgs
                  .filter((p) => p.status === 'unknown')
                  .map((p) => (
                    <PackageRow key={p.id} p={p} asOf={c.as_of} />
                  ))}
              </ol>
            </details>
          ) : null}
              </>
            );
            return filterOn ? (
              <PackageFilter chips={chips} label={t('frame.corridor.filter.label')} showDone={t('frame.corridor.filter.show_done', {n: nDone})} hideDone={t('frame.corridor.filter.hide_done')}>
                {list}
              </PackageFilter>
            ) : (
              list
            );
          })()}
        </Section>
        <RosterSection r={c.roster} t={t} />

        <div className={c.children.length ? 'f-split' : undefined}>
          <Section id="s-dates" title={t('frame.history.title')}>
            <History items={history} t={t} />
          </Section>
          {c.children.length ? (
          <aside className="f-aside">
            <About
              id="s-facts"
              title={t('facts.title')}
              rows={[
                // states: the summary line; other names and the parent: the line under the title and the breadcrumb
                c.children.length
                  ? {
                      key: 'children',
                      label: t('corridor.children_title'),
                      body: (
                        <ul className="f-about-list">
                          {c.children.map((ch) => (
                            <li key={ch.slug}>
                              {ch.page ? (
                                <Link prefetch={false} href={corridorHref(ch.slug)}>
                                  {t.named(ch.name)}
                                </Link>
                              ) : (
                                <span>{t.named(ch.name)}</span>
                              )}
                              {ch.rollup ? (
                                <span className="f-about-sub">
                                  <RollupLine parts={ch.rollup} t={t} />
                                </span>
                              ) : null}
                            </li>
                          ))}
                        </ul>
                      ),
                    }
                  : null,
              ]}
            />
          </aside>
          ) : null}
        </div>

        <Questions t={t} items={questions} />

        <More t={t}>
          {lineage ? (
            <Fold id="s-cost" title={t('frame.more.cost')}>
              {lineage}
            </Fold>
          ) : null}
          {c.tenders.length ? (
            <Fold id="s-tenders" title={t('corridor.tenders_title')} meta={String(c.tenders.length)}>
              <TenderList rows={c.tenders} asOf={c.as_of} names={names} limit={6} />
            </Fold>
          ) : null}
          {c.events.length ? <EventLog events={c.events} t={t} costs={c.costs?.rows ?? []} collapsed /> : null}
          {notes.length ? (
            <Fold title={t('frame.more.notes')} meta={String(notes.length)}>
              <ul className="f-notes">
                {notes.map((n, i) => (
                  <li key={i}>
                    {n.text} <SrcLinks sources={n.sources} t={t} />
                  </li>
                ))}
              </ul>
            </Fold>
          ) : null}
          {sources.length ? (
            <Fold title={t('frame.more.sources')} meta={String(sources.length)}>
              <ul className="f-sources">
                {sources.map((x, i) => (
                  <li key={i}>
                    <SrcLink s={x} t={t} />
                    {x.title && x.title !== x.label ? <span>{x.title}</span> : null}
                  </li>
                ))}
              </ul>
            </Fold>
          ) : null}
          {/* opened from the footer\'s "Report a mistake" */}
          <TellUs pageId={`corridor-${slug}`} name={c.name} dataDate={c.as_of} tucked />
        </More>
        <Actions t={t}>
          <FollowRow t={t} follow={{id: `corridor-${slug}`, kind: 'corridor', title: c.name, href: corridorHref(slug), asOf: c.as_of}} feed={feedPath('c', slug)} />
          <Share text={shareLine(c)} path={`c/${slug}/`} ogPath={`og/c-${slug}.png`} />
        </Actions>
        <InTheNews rows={newsFor('corridor-' + slug)} />
        <NextSteps t={t} items={[{href: '/highways/#b-corridors', label: t('frame.next_corridors')}, ...stateSteps(t, c.states?.length === 1 ? c.states[0] : null, ['rail', 'roads', 'map']), {href: '/', label: t('roads.next_map')}]} />
      </LiveLayout>
    </PageFrame>
  );
}
