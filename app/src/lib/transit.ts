// Metro, rail and fast-train pages on the living map (wave 2, docs/redesign/): the plain data the map's effect layers
// draw (components/transit/fx.ts). Pure functions over the page's own build data, so a page body rendered again in the
// browser (the in-page language choice, components/lang/long-tail.tsx) gets the same result. No file reads.
//
// Rules (DESIGN.md, Evidence): what animates is only what the data says. A metro line's open parts are its mapped
// route near the stations the station list gives as open, and only on a line officially partly or fully open; a rail
// project fills only up to the officially reported open km; approximate routes stay faded; nothing is invented.
import type {Geometry} from './model';
import type {MetroLine, RailView} from './model-extra';

export type LL = [number, number];
/** how a stretch is drawn: open (solid), being built (dashed), not confirmed (dotted), approximate (faded, dashed),
 *  late (rail being built past its target), planned (announced / study stage), done (rail commissioned, receding),
 *  drawn (solid: the route from the agency's tender drawings), est (dashed: our estimate from the stations it names),
 *  track (solid: finished track as OpenStreetMap maps it), works (long dashes: works or a proposal as OpenStreetMap
 *  contributors map them, on a line mapped station by station) */
export type FxKind = 'open' | 'build' | 'unk' | 'approx' | 'late' | 'plan' | 'done' | 'drawn' | 'est' | 'track' | 'works';
export type FxFam = 'metro' | 'rail' | 'fast';
/** One line of a page, as drawn: `c` is a colour ("#2e9a4a") or a theme token ("--rail"), resolved in the browser. */
export type FxLine = {id: string; k: FxKind; c: string; parts: LL[][]; tip: string; /** draw-in order */ o: number; /** a fast train among other lines (drawn as the railway symbol) */ f?: FxFam};
/** The officially reported open length of a rail project: the line fills to this share of its length. */
export type FxFill = {frac: number; open: number | null; total: number | null};
export type TransitData = {
  fam: FxFam;
  lines: FxLine[];
  /** stations (the overlay's point features: n, c, o, ln, lc, lid, t) */
  points: GeoJSON.FeatureCollection | null;
  fill?: FxFill | null;
};

const R5 = (v: number) => Math.round(v * 1e5) / 1e5;
const rnd = (l: LL[]): LL[] => l.map(([x, y]) => [R5(x), R5(y)] as LL);
export function partsOf(g: Geometry | null | undefined): LL[][] {
  if (!g) return [];
  if (g.type === 'LineString') return [g.coordinates as LL[]];
  if (g.type === 'MultiLineString') return g.coordinates as LL[][];
  return [];
}
/** kilometres between two points (equirectangular; fine at city and corridor scale) */
export function km(a: LL, b: LL): number {
  const k = Math.cos((((a[1] + b[1]) / 2) * Math.PI) / 180);
  return Math.hypot((a[0] - b[0]) * 111.32 * k, (a[1] - b[1]) * 110.57);
}
export function lengthKm(parts: LL[][]): number {
  let s = 0;
  for (const p of parts) for (let i = 1; i < p.length; i++) s += km(p[i - 1], p[i]);
  return s;
}
/** a part with extra points so no step is longer than `step` km (to place a status change between two stations) */
function densify(p: LL[], step: number): LL[] {
  const out: LL[] = [p[0]];
  for (let i = 1; i < p.length; i++) {
    const d = km(p[i - 1], p[i]);
    const n = Math.ceil(d / step);
    for (let j = 1; j < n; j++) out.push([p[i - 1][0] + ((p[i][0] - p[i - 1][0]) * j) / n, p[i - 1][1] + ((p[i][1] - p[i - 1][1]) * j) / n]);
    out.push(p[i]);
  }
  return out;
}

/**
 * The mapped route of a partly open metro line, split into what is open and what is not: each point takes the status
 * of the nearest station within 2 km (the station list's open flag), points far from any station keep their
 * neighbour's. A line whose stations are all open is open where it is mapped.
 */
export function splitByStations(parts: LL[][], stations: [number, number, string, number][]): {open: LL[][]; build: LL[][]} {
  if (!stations.some((s) => !s[3])) return {open: parts, build: []};
  const open: LL[][] = [];
  const build: LL[][] = [];
  for (const raw of parts) {
    if (raw.length < 2) continue;
    const p = densify(raw, 0.25);
    const cls: (number | null)[] = p.map((pt) => {
      let best = 2;
      let o: number | null = null;
      for (const s of stations) {
        const d = km(pt, [s[0], s[1]]);
        if (d < best) (best = d), (o = s[3] ? 1 : 0);
      }
      return o;
    });
    // fill the gaps from the nearest classified neighbour (forward, then backward); none at all: open
    let last: number | null = null;
    for (let i = 0; i < cls.length; i++) (cls[i] ??= last), (last = cls[i]);
    last = null;
    for (let i = cls.length - 1; i >= 0; i--) (cls[i] ??= last), (last = cls[i]);
    let run: LL[] = [p[0]];
    let cur = cls[0] ?? 1;
    const flush = () => {
      if (run.length >= 2) (cur ? open : build).push(run);
    };
    for (let i = 1; i < p.length; i++) {
      const c = cls[i] ?? 1;
      if (c !== cur) {
        const mid: LL = [(p[i - 1][0] + p[i][0]) / 2, (p[i - 1][1] + p[i][1]) / 2];
        run.push(mid);
        flush();
        run = [mid];
        cur = c;
      }
      run.push(p[i]);
    }
    flush();
  }
  return {open, build};
}

const OPEN = new Set(['partly_open', 'fully_open']);
const NOT_STARTED = new Set(['approved_not_started', 'awaiting_approval']);

/** a metro line's stretches: open, being built, not confirmed or approximate (its own colour, DESIGN.md) */
export function metroLines(l: MetroLine, tip: string, order: number, fam: FxFam = 'metro'): FxLine[] {
  const parts = partsOf(l.geometry);
  if (!parts.length || l.route.status === 'none') return [];
  const c = fam === 'fast' ? '--fast' : l.colour ?? '--metro-neutral';
  const base = {id: l.id, c, tip};
  if (l.route.status === 'corridor' && l.route.corridor) {
    // a drawn corridor: the agency's tender drawings solid, our estimate dashed (no trains: nothing runs yet)
    const out: FxLine[] = [];
    const cor = l.route.corridor;
    if (cor.official.length) out.push({...base, k: 'drawn', parts: cor.official.map(rnd), o: order + 50});
    if (cor.stations?.length) {
      // mapped station by station: finished track solid, mapped works long-dashed, our estimate dashed; the open
      // stretch (OpenStreetMap's route of it, which the drawing replaced) drawn as open, over them
      if (cor.open?.length && OPEN.has(l.status.key)) out.push({...base, k: 'open', parts: cor.open.map(rnd), o: order});
      if (cor.track?.length) out.push({...base, k: 'track', parts: cor.track.map(rnd), o: order + 60});
      if (cor.osm?.length) out.push({...base, k: 'works', parts: cor.osm.map(rnd), o: order + 100});
      if (cor.estimate.length) out.push({...base, k: 'est', parts: cor.estimate.map(rnd), o: order + 150});
      if (out.length) return out;
    }
    const est = [...cor.estimate, ...(cor.osm ?? [])];
    if (est.length) out.push({...base, k: 'est', parts: est.map(rnd), o: order + 150});
    if (out.length) return out;
  }
  if (l.route.status === 'approximate') return [{...base, k: 'approx', parts: parts.map(rnd), o: order + 200}];
  if (l.status.key === 'not_confirmed') return [{...base, k: 'unk', parts: parts.map(rnd), o: order + 300}];
  if (!OPEN.has(l.status.key)) return [{...base, k: NOT_STARTED.has(l.status.key) ? 'plan' : 'build', parts: parts.map(rnd), o: order + 100}];
  // fully open: open wherever mapped; partly open: split by the stations' open flags
  const {open, build} = l.status.key === 'fully_open' ? {open: parts, build: []} : splitByStations(parts, l.stations_geo);
  const out: FxLine[] = [];
  if (open.length) out.push({...base, k: 'open', parts: open.map(rnd), o: order});
  if (build.length) out.push({...base, k: 'build', parts: build.map(rnd), o: order + 100});
  return out;
}

/** A rail project's line: its status style, with the officially reported open share filled (components/transit/fx). */
export function railData(r: RailView, tip: string, fast: boolean): TransitData {
  const parts = partsOf(r.geometry).map(rnd);
  const approx = r.geometry_info?.approximate !== false;
  const st = r.status.key;
  const total = r.facts.length_km;
  // the open share: the reported commissioned km over the length; a commissioned project is open end to end
  const open = r.facts.commissioned_km ?? (st === 'commissioned' ? total : null);
  const frac = st === 'commissioned' ? 1 : open !== null && total ? Math.max(0, Math.min(1, open / total)) : 0;
  const k: FxKind = approx ? 'approx' : st === 'not_published' || st === 'dropped' ? 'unk' : st === 'announced' || st === 'survey' || st === 'dpr' || st === 'sanctioned' || st === 'sanctioned_not_started' ? 'plan' : r.late ? 'late' : 'build';
  const c = fast ? '--fast' : r.late ? '--late' : st === 'not_published' || k === 'plan' ? '--notstarted-2' : '--rail';
  return {
    fam: fast ? 'fast' : 'rail',
    lines: parts.length ? [{id: r.id, k, c, parts, tip, o: 0}] : [],
    points: null,
    fill: parts.length ? {frac, open, total} : null,
  };
}

/** The box around a set of lines' boxes. */
export function unionBox(boxes: ([number, number, number, number] | null | undefined)[]): [number, number, number, number] | null {
  let b: [number, number, number, number] | null = null;
  for (const x of boxes) if (x) b = b ? [Math.min(b[0], x[0]), Math.min(b[1], x[1]), Math.max(b[2], x[2]), Math.max(b[3], x[3])] : [x[0], x[1], x[2], x[3]];
  return b;
}
