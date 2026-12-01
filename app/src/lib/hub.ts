// One state's (or union territory's) numbers across every layer, for the state hubs (/state/, /state/<slug>/).
// Build-time only. Everything is counted from the same build files the layer pages use, so the hub can never
// disagree with them.
import {getBrowse, getCorridorRows, getMetro, getRoads, getTenders, getChanges, hasPage, type BrowseRow, type BrowseRailRow, type ChangeRow} from './data';
import type {CorridorRow, MetroCity, MetroRow, TenderState} from './model-extra';
import type {RoadState} from './roads';
import type {T} from '@/i18n';
import {num} from '@/i18n';
import {isBuilding, isLate} from './status';

export type Hub = {
  name: string;
  slug: string;
  hw: BrowseRow[];
  built: BrowseRow[];
  late: BrowseRow[];
  done: number;
  older: number;
  hwPage: boolean;
  nhs: {nh: string; label: string; slug: string; n: number; here: number}[];
  /** NHs that MoRTH's lists run through the state but no project of the state names (each has its page) */
  nhsOther: {nh: string; label: string; slug: string}[];
  corridors: CorridorRow[];
  rail: BrowseRailRow[];
  railBuilt: BrowseRailRow[];
  railOpen: number;
  railPage: boolean;
  cities: MetroCity[];
  lines: MetroRow[];
  roads: RoadState | null;
  tenders: TenderState | null;
  changes: ChangeRow[];
  /** everything the hub counts: a hub with nothing is not built */
  total: number;
};

const cache = new Map<string, Hub>();
export function getHub(slug: string): Hub | null {
  if (cache.has(slug)) return cache.get(slug)!;
  const b = getBrowse();
  const h = b.hubs?.find((x) => x.slug === slug);
  if (!h) return null;
  const hw = b.rows.filter((r) => r.st.includes(h.name));
  const built = hw.filter((r) => isBuilding(r.s, r.w));
  const late = hw.filter((r) => isLate(r.s, r.w)).sort((a, x) => (x.ld ?? 0) - (a.ld ?? 0) || a.t.localeCompare(x.t));
  const nhCount = new Map<string, number>();
  for (const r of hw) for (const n of r.nh) nhCount.set(n, (nhCount.get(n) ?? 0) + 1);
  const rail = b.rail.rows.filter((r) => r.st.includes(h.name));
  const metro = getMetro();
  const cities = (metro?.cities ?? []).filter((c) => c.state === h.name);
  const lines = (metro?.lines ?? []).filter((l) => l.state === h.name);
  const tenders = hasPage('t', slug) ? getTenders()?.states.find((s) => s.slug === slug) ?? null : null;
  const hub: Hub = {
    name: h.name,
    slug,
    hw,
    built,
    late,
    done: hw.filter((r) => r.s === 'completed').length,
    older: hw.filter((r) => r.o).length,
    hwPage: b.states.some((s) => s.slug === slug),
    nhs: b.nhs.filter((n) => nhCount.has(n.nh)).map((n) => ({...n, here: nhCount.get(n.nh)!})),
    nhsOther: b.nhs.filter((n) => !nhCount.has(n.nh) && n.st?.includes(h.name)).map(({nh, label, slug}) => ({nh, label, slug})),
    corridors: getCorridorRows()
      .filter((c) => c.states.includes(h.name) && hasPage('c', c.slug))
      .sort((a, x) => (a.kind === 'expressway' ? 0 : 1) - (x.kind === 'expressway' ? 0 : 1) || x.works - a.works || a.name.localeCompare(x.name)),
    rail,
    railBuilt: rail.filter((r) => r.s === 'under_construction'),
    railOpen: rail.filter((r) => r.s === 'commissioned' || r.s === 'partly_commissioned').length,
    railPage: b.rail.states.some((s) => s.slug === slug),
    cities,
    lines,
    roads: getRoads().states.find((s) => s.slug === slug) ?? null,
    tenders,
    changes: getChanges().rows.filter((r) => r.type !== 'tender' && r.st?.includes(slug)),
    total: 0,
  };
  hub.total = hub.hw.length + hub.rail.length + hub.lines.length + (hub.roads?.n ?? 0) + (hub.tenders?.live ?? 0);
  cache.set(slug, hub);
  return hub;
}
/** every hub that has something to show */
export const getHubs = (): Hub[] => (getBrowse().hubs ?? []).map((h) => getHub(h.slug)!).filter((h) => h && h.total > 0);

/** "156 national highway projects (10 being built, 7 late)", "49 rail projects" …: only what the state has.
 *  `detail` false: the highway count without the being-built / late counts in brackets. */
export const hubParts = (h: Hub, t: T, detail = true): string[] =>
  [
    h.hw.length
      ? t(!detail || !h.built.length ? 'hub.p_highways' : h.late.length ? 'hub.p_highways_late' : 'hub.p_highways_built', {n: num(h.hw.length), built: num(h.built.length), late: num(h.late.length)})
      : null,
    h.corridors.length ? t('hub.p_corridors', {n: num(h.corridors.length)}) : null,
    h.rail.length ? t('hub.p_rail', {n: num(h.rail.length)}) : null,
    h.lines.length ? t('hub.p_metro', {n: num(h.lines.length)}) : null,
    h.roads?.n ? t('hub.p_roads', {n: num(h.roads.n)}) : null,
    h.tenders?.live ? t('hub.p_tenders', {n: num(h.tenders.live)}) : null,
  ].filter((x): x is string => !!x);
