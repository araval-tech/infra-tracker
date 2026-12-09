// The metro, rail and fast-train pages' own layers on the shell's map (wave 2, docs/redesign/motion.md):
//
//   - draw-in: each line sweeps along its length in its own colour (open solid, being built dashed, not confirmed
//     dotted, approximate faded), stations pop as the sweep passes them; a rail project's open share fills after;
//   - ambient (mid and high tiers only, never under reduced motion): small train dots run back and forth along the
//     OPEN stretches only and the stretches being built pulse slowly, at most 30 fps, paused while the tab is hidden or
//     the map is off-screen, and stopped after a short idle period (they fade out; a hand on the map brings them back);
//   - the camera run along a fast-train line.
//
// The overlay the page also gives the map (india-map `ov` layers) stays for taps, hover and station names; its own
// strokes are hidden here so each line is drawn once. Geometry is clipped in script and set on a GeoJSON source at
// most 30 times a second while something moves; nothing ticks when nothing moves.
import type * as ML from 'maplibre-gl';
import {frameLoop, ease, seg, clamp, spring, SPRING, lerp, type FrameLoop} from '@/lib/motion';
import type {Tier} from '@/lib/tier';
import {km, type FxLine, type LL, type TransitData} from '@/lib/transit';

const SRC = {lines: 'w2t-lines', stn: 'w2t-stn', trains: 'w2t-trains'} as const;
const LAYERS = ['w2t-casing', 'w2t-casing-m', 'w2t-done', 'w2t-approx', 'w2t-unk', 'w2t-plan', 'w2t-build', 'w2t-est', 'w2t-drawn', 'w2t-open', 'w2t-ties', 'w2t-stn-x', 'w2t-mark', 'w2t-stn', 'w2t-rnd', 'w2t-rnd-m', 'w2t-trains'];
/** the overlay's own strokes (kept for taps, hover and labels, drawn here instead) */
const OV_HIDE: [string, string[]][] = [
  ['ov-casing', ['line-opacity']],
  ['ov-line', ['line-opacity']],
  ['ov-dash', ['line-opacity']],
  ['ov-approx', ['line-opacity']],
  ['ov-pts', ['circle-opacity', 'circle-stroke-opacity']],
];
/** illustrative train speed (km per second of screen time): calm at city scale */
const SPEED = 0.55;
const IDLE_MS = 18000;
const PULSE_S = 2.6;
const MAX_TRAINS = 40;
const AMBIENT_FPS = 20;

type Expr = ML.ExpressionSpecification;
const cssVar = (n: string) => getComputedStyle(document.documentElement).getPropertyValue(n).trim() || '#888';
// theme tokens resolved once per theme (frames rebuild the data up to 30 times a second): cleared on a theme change
const tokens = new Map<string, string>();
const colourOf = (c: string) => {
  if (!c.startsWith('--')) return c;
  let v = tokens.get(c);
  if (v === undefined) tokens.set(c, (v = cssVar(c)));
  return v;
};
/** a mapped line's station roundel: a white "M" (an estimated position: "≈"), drawn once on a canvas and used as an
 *  icon over the roundel's circle (no glyphs needed). 48 px at twice the pixel ratio; the letter's cap ~14.4 px */
const RND_PX = 48;
function roundelIcon(est: boolean): {width: number; height: number; data: Uint8ClampedArray} | null {
  const c = document.createElement('canvas');
  c.width = c.height = RND_PX * 2;
  const g = c.getContext('2d');
  if (!g) return null;
  g.scale(2, 2);
  const font = getComputedStyle(document.documentElement).getPropertyValue('--font').trim() || 'sans-serif';
  g.fillStyle = '#fff';
  g.textAlign = 'center';
  g.textBaseline = 'alphabetic';
  g.font = `800 20px ${font}`;
  g.fillText('M', RND_PX / 2, RND_PX / 2 + 7.2);
  if (est) {
    // the small "≈" badge at the roundel's upper right
    g.beginPath();
    g.arc(RND_PX - 8, 8, 6.5, 0, Math.PI * 2);
    g.fill();
    g.fillStyle = '#4b4b4b';
    g.font = `800 11px ${font}`;
    g.fillText('≈', RND_PX - 8, 12);
  }
  return {width: c.width, height: c.height, data: g.getImageData(0, 0, c.width, c.height).data};
}

const zw = (w: number) => ['interpolate', ['exponential', 1.6], ['zoom'], 3, ['*', w * 1.35, ['get', 'w']], 6, ['*', w * 1.7, ['get', 'w']], 10, ['*', w * 2.6, ['get', 'w']], 13, ['*', w * 3.6, ['get', 'w']]] as unknown as Expr;

// ---------------------------------------------------------------- geometry
type Prep = {
  line: FxLine;
  /** parts with each point's position along the sweep axis, 0..1 */
  parts: {p: LL[]; s: number[]}[];
  len: number;
  /** sweep value where the reported open share ends (rail fill) */
  fillAt: number;
  ax: {o: LL; u: LL; min: number; max: number; k: number};
};
function axisOf(parts: LL[][]): Prep['ax'] {
  const pts = parts.flat();
  let cx = 0, cy = 0;
  for (const p of pts) (cx += p[0]), (cy += p[1]);
  cx /= pts.length || 1;
  cy /= pts.length || 1;
  const k = Math.cos((cy * Math.PI) / 180);
  const d = (a: LL, b: LL) => Math.hypot((a[0] - b[0]) * k, a[1] - b[1]);
  let a: LL = pts[0] ?? [cx, cy], far = -1;
  for (const p of pts) if (d(p, [cx, cy]) > far) (far = d(p, [cx, cy])), (a = p);
  let b: LL = a;
  far = -1;
  for (const p of pts) if (d(p, a) > far) (far = d(p, a)), (b = p);
  // sweep west to east (or north to south on a north-south line): the same feel on every page
  const ux = (b[0] - a[0]) * k, uy = b[1] - a[1];
  const n = Math.hypot(ux, uy) || 1;
  let u: LL = [ux / n, uy / n];
  if (Math.abs(u[0]) >= Math.abs(u[1]) ? u[0] < 0 : u[1] > 0) u = [-u[0], -u[1]];
  let min = Infinity, max = -Infinity;
  for (const p of pts) {
    const v = p[0] * k * u[0] + p[1] * u[1];
    min = Math.min(min, v);
    max = Math.max(max, v);
  }
  return {o: [0, 0], u, min, max: max > min ? max : min + 1e-9, k};
}
const sOf = (ax: Prep['ax'], p: LL) => (p[0] * ax.k * ax.u[0] + p[1] * ax.u[1] - ax.min) / (ax.max - ax.min);
const lenOf = (parts: LL[][]) => parts.reduce((s, p) => s + p.slice(1).reduce((t, q, i) => t + km(p[i], q), 0), 0);

/** the stretches of a line on one side of the sweep value `at` (below: what has been drawn by then) */
function clip(pr: Prep, at: number, below = true): LL[][] {
  if (below && at >= 1) return pr.parts.map((x) => x.p);
  if (!below && at <= 0) return pr.parts.map((x) => x.p);
  const out: LL[][] = [];
  const keep = (s: number) => (below ? s <= at : s >= at);
  for (const {p, s} of pr.parts) {
    let run: LL[] = [];
    for (let i = 0; i < p.length; i++) {
      if (i > 0 && keep(s[i - 1]) !== keep(s[i])) {
        const f = (at - s[i - 1]) / (s[i] - s[i - 1] || 1e-9);
        const x: LL = [lerp(p[i - 1][0], p[i][0], f), lerp(p[i - 1][1], p[i][1], f)];
        run.push(x);
        if (keep(s[i])) run = [x];
        else {
          if (run.length > 1) out.push(run);
          run = [];
        }
      }
      if (keep(s[i])) run.push(p[i]);
    }
    if (run.length > 1) out.push(run);
  }
  return out;
}
/** the sweep value up to which `frac` of the line's length lies (bisection on the clipped length) */
function sweepFor(pr: Prep, frac: number) {
  if (frac <= 0) return 0;
  if (frac >= 1) return 1;
  let lo = 0, hi = 1;
  for (let i = 0; i < 22; i++) {
    const mid = (lo + hi) / 2;
    if (lenOf(clip(pr, mid)) / (pr.len || 1) < frac) lo = mid;
    else hi = mid;
  }
  return (lo + hi) / 2;
}

/** join parts whose ends meet (OSM route relations come in pieces), for trains and the camera run */
export function chain(parts: LL[][], gap = 0.08): LL[][] {
  const left = parts.filter((p) => p.length > 1).map((p) => p.slice());
  const out: LL[][] = [];
  while (left.length) {
    let cur = left.shift()!;
    for (let grew = true; grew; ) {
      grew = false;
      for (let i = 0; i < left.length; i++) {
        const q = left[i];
        const end = cur[cur.length - 1], start = cur[0];
        if (km(end, q[0]) < gap) cur = cur.concat(q.slice(1));
        else if (km(end, q[q.length - 1]) < gap) cur = cur.concat(q.slice(0, -1).reverse());
        else if (km(start, q[q.length - 1]) < gap) cur = q.slice(0, -1).concat(cur);
        else if (km(start, q[0]) < gap) cur = q.slice(1).reverse().concat(cur);
        else continue;
        left.splice(i, 1);
        grew = true;
        break;
      }
    }
    out.push(cur);
  }
  return out;
}

type Path = {p: LL[]; d: number[]; len: number};
function pathOf(p: LL[]): Path {
  const d = [0];
  for (let i = 1; i < p.length; i++) d.push(d[i - 1] + km(p[i - 1], p[i]));
  return {p, d, len: d[d.length - 1]};
}
function at(path: Path, dist: number): LL {
  const x = clamp(dist, 0, path.len);
  let lo = 0, hi = path.d.length - 1;
  while (hi - lo > 1) {
    const m = (lo + hi) >> 1;
    if (path.d[m] <= x) lo = m;
    else hi = m;
  }
  const f = (x - path.d[lo]) / (path.d[hi] - path.d[lo] || 1);
  return [lerp(path.p[lo][0], path.p[hi][0], f), lerp(path.p[lo][1], path.p[hi][1], f)];
}

// ---------------------------------------------------------------- the scene
export type SceneOpts = {tier: Tier; reduced: boolean; el: HTMLElement; trains: boolean; /** the lines' credit (OSM, ODbL) */ attribution?: string; onTrains?: (state: 'running' | 'paused' | 'none') => void; onDrawn?: () => void};

export class TransitScene {
  private map: ML.Map;
  private data: TransitData;
  private opts: SceneOpts;
  private preps: Prep[] = [];
  private stations: {f: GeoJSON.Feature; s: number; line: number}[] = [];
  private paths: {path: Path; c: string; n: number}[] = [];
  /** per line, how far its sweep has got (0..1); the fill's own sweep */
  private prog: number[] = [];
  private fillProg = 0;
  private stnAt: number[] = [];
  private loop: FrameLoop | null = null;
  private ambient: FrameLoop | null = null;
  private runLoop: FrameLoop | null = null;
  private t0 = 0;
  private lastPoke = 0;
  private trainsOn = false;
  private trainFade = 0;
  private clock = 0;
  private paused = false;
  // a switch inside the theme's view transition (components/shell/bar.tsx) asks for the new colours at once, so the
  // new picture has them; the system's own switch waits for the next frame
  private onTheme = (e?: Event) => ((e as CustomEvent | undefined)?.detail?.sync ? this.recolor() : requestAnimationFrame(() => this.recolor()));
  private mq: MediaQueryList | null = null;
  private poke = () => this.wakeAmbient();
  private io: IntersectionObserver | null = null;
  private dead = false;
  private pulse = false;
  private lastPulse = -1;
  private reported = '';
  /** tell the page (its pause / play button) only when the state changes, never per frame */
  private report(state: 'running' | 'paused' | 'none') {
    if (state === this.reported) return;
    this.reported = state;
    this.opts.onTrains?.(state);
  }

  constructor(map: ML.Map, data: TransitData, opts: SceneOpts) {
    this.map = map;
    this.data = data;
    this.opts = opts;
    this.preps = data.lines.map((line) => {
      const ax = axisOf(line.parts);
      const parts = line.parts.map((p) => ({p, s: p.map((q) => sOf(ax, q))}));
      const pr: Prep = {line, parts, len: lenOf(line.parts), fillAt: 0, ax};
      if (data.fill) pr.fillAt = sweepFor(pr, data.fill.frac);
      return pr;
    });
    // stations: revealed when the sweep of the first line they serve passes them
    const idx = new Map(data.lines.map((l, i) => [l.id, i]));
    for (const f of data.points?.features ?? []) {
      if (f.geometry.type !== 'Point') continue;
      const lid = String((f.properties as Record<string, unknown>)?.lid ?? '').split('|')[0];
      const li = idx.get(lid) ?? -1;
      const s = li >= 0 ? clamp(sOf(this.preps[li].ax, f.geometry.coordinates as LL)) : 0;
      this.stations.push({f, s, line: li});
    }
    // trains: along the open stretches only (never approximate, being built or unconfirmed)
    if (opts.trains) {
      const open = data.lines.filter((l) => l.k === 'open' && data.fam !== 'rail');
      let total = 0;
      const all: {path: Path; c: string; n: number}[] = [];
      for (const l of open)
        for (const p of chain(l.parts)) {
          const path = pathOf(p);
          if (path.len < 0.8) continue;
          const n = Math.max(1, Math.min(4, Math.round(path.len / 6)));
          all.push({path, c: l.c, n});
          total += n;
        }
      // a big network keeps to a budget: fewer trains per stretch, longest first
      if (total > MAX_TRAINS) {
        all.sort((a, b) => b.path.len - a.path.len);
        let left = MAX_TRAINS;
        for (const x of all) (x.n = Math.max(left > 0 ? 1 : 0, Math.min(x.n, Math.round((x.n * MAX_TRAINS) / total)))), (left -= x.n);
      }
      this.paths = all.filter((x) => x.n > 0);
    }
    this.install();
  }

  get hasTrains() {
    return this.paths.length > 0;
  }

  private install() {
    const map = this.map;
    for (const [id, props] of OV_HIDE) if (map.getLayer(id)) for (const p of props) map.setPaintProperty(id, p as 'line-opacity', 0);
    const empty: GeoJSON.FeatureCollection = {type: 'FeatureCollection', features: []};
    for (const s of Object.values(SRC)) if (!map.getSource(s)) map.addSource(s, {type: 'geojson', data: empty, ...(s === SRC.lines && this.opts.attribution ? {attribution: this.opts.attribution} : {})});
    const before = map.getLayer('hover-casing') ? 'hover-casing' : undefined;
    const add = (spec: object) => {
      const id = (spec as {id: string}).id;
      if (!map.getLayer(id)) map.addLayer(spec as ML.LayerSpecification, before);
    };
    const sf = cssVar('--surface');
    const kIs = (...k: string[]) => ['in', ['get', 'k'], ['literal', k]];
    // a station of a line mapped station by station (a roundel)
    const M = ['==', ['get', 'm'], 1];
    for (const est of [false, true]) {
      const id = est ? 'w2t-rnd-est' : 'w2t-rnd-m';
      const img = map.hasImage(id) ? null : roundelIcon(est);
      if (img) map.addImage(id, img, {pixelRatio: 2});
    }
    add({id: 'w2t-casing', type: 'line', source: SRC.lines, filter: ['all', kIs('open', 'build', 'late'), ['!=', ['get', 'a'], 1]], layout: {'line-cap': 'round', 'line-join': 'round'}, paint: {'line-color': sf, 'line-width': zw(3.6), 'line-opacity': 0.92}});
    // a drawn or mapped line (tender drawings, or station by station): thicker, on a wider casing
    add({id: 'w2t-casing-m', type: 'line', source: SRC.lines, filter: ['all', kIs('drawn', 'est', 'track', 'works'), ['!=', ['get', 'a'], 1]], layout: {'line-cap': 'round', 'line-join': 'round'}, paint: {'line-color': sf, 'line-width': zw(4.6), 'line-opacity': 0.95}});
    add({id: 'w2t-done', type: 'line', source: SRC.lines, filter: kIs('done'), layout: {'line-join': 'round'}, paint: {'line-color': ['get', 'c'], 'line-width': zw(1), 'line-dasharray': [2.5, 2.5], 'line-opacity': 0.55}});
    add({id: 'w2t-approx', type: 'line', source: SRC.lines, filter: kIs('approx'), layout: {'line-join': 'round'}, paint: {'line-color': ['get', 'c'], 'line-width': zw(1.6), 'line-dasharray': [0.9, 1.4], 'line-opacity': 0.6}});
    add({id: 'w2t-unk', type: 'line', source: SRC.lines, filter: kIs('unk'), layout: {'line-cap': 'round', 'line-join': 'round'}, paint: {'line-color': ['get', 'c'], 'line-width': zw(1.5), 'line-dasharray': [0.1, 2], 'line-opacity': 0.85}});
    add({id: 'w2t-plan', type: 'line', source: SRC.lines, filter: kIs('plan'), layout: {'line-join': 'round'}, paint: {'line-color': ['get', 'c'], 'line-width': zw(1.5), 'line-dasharray': [3.2, 2.4], 'line-opacity': 0.8}});
    add({id: 'w2t-build', type: 'line', source: SRC.lines, filter: kIs('build', 'late'), layout: {'line-join': 'round'}, paint: {'line-color': ['get', 'c'], 'line-width': zw(2), 'line-dasharray': [2, 1.3], 'line-opacity': ['case', ['==', ['get', 'a'], 1], 0.55, 0.95]}});
    // a drawn corridor: the agency's tender drawings solid, our estimate dashed (corridor_lines.py)
    add({id: 'w2t-est', type: 'line', source: SRC.lines, filter: kIs('est'), layout: {'line-join': 'round'}, paint: {'line-color': ['get', 'c'], 'line-width': zw(2.6), 'line-dasharray': [1.8, 1.1], 'line-opacity': 0.95}});
    // solid wherever the route is drawn (tender drawings) or mapped (OpenStreetMap's track, works or proposal): only
    // our own estimate is dashed
    add({id: 'w2t-drawn', type: 'line', source: SRC.lines, filter: kIs('drawn', 'track', 'works'), layout: {'line-cap': 'round', 'line-join': 'round'}, paint: {'line-color': ['get', 'c'], 'line-width': zw(2.8)}});
    add({id: 'w2t-open', type: 'line', source: SRC.lines, filter: kIs('open'), layout: {'line-cap': 'round', 'line-join': 'round'}, paint: {'line-color': ['get', 'c'], 'line-width': zw(2), 'line-opacity': ['case', ['==', ['get', 'a'], 1], 0.6, 1]}});
    // the railway symbol on fast-train lines: --surface ties along the middle of the open stretch
    add({id: 'w2t-ties', type: 'line', source: SRC.lines, filter: ['all', kIs('open'), ['==', ['get', 'fam'], 'fast'], ['!=', ['get', 'a'], 1]], layout: {'line-join': 'round'}, paint: {'line-color': sf, 'line-width': zw(0.75), 'line-dasharray': [2, 2]}});
    // interchanges (a line mapped station by station): an ink ring around the station's own
    add({
      id: 'w2t-stn-x',
      type: 'circle',
      source: SRC.stn,
      filter: ['==', ['get', 'x'], 1],
      paint: {
        'circle-radius': ['interpolate', ['linear'], ['zoom'], 8, ['*', ['case', M, 3.8, 3], ['get', 'r']], 10.5, ['*', ['case', M, 6.8, 4.6], ['get', 'r']], 12, ['*', ['case', M, 9.6, 6.16], ['get', 'r']], 13.5, ['*', ['case', M, 12, 7.2], ['get', 'r']], 15, ['*', ['case', M, 13.6, 7.2], ['get', 'r']]],
        'circle-color': sf,
        'circle-stroke-color': colourOf('--ink'),
        'circle-stroke-width': ['interpolate', ['linear'], ['zoom'], 8, 1.2, 12, 2],
      },
    });
    // ramps (a filled ink dot on the line) and depots (an ink ring beside it), where official documents give them
    add({
      id: 'w2t-mark',
      type: 'circle',
      source: SRC.stn,
      filter: ['has', 'mk'],
      paint: {
        'circle-radius': ['interpolate', ['linear'], ['zoom'], 8, ['*', 1.6, ['get', 'r']], 12, ['*', 3.4, ['get', 'r']], 14, ['*', 5, ['get', 'r']]],
        'circle-color': ['case', ['==', ['get', 'mk'], 'ramp'], colourOf('--ink'), sf],
        'circle-stroke-color': ['case', ['==', ['get', 'mk'], 'ramp'], sf, colourOf('--ink')],
        'circle-stroke-width': ['case', ['==', ['get', 'mk'], 'ramp'], 1.5, 2.4],
        'circle-opacity': ['step', ['zoom'], 0, 10.5, 1],
        'circle-stroke-opacity': ['step', ['zoom'], 0, 10.5, 1],
      },
    });
    add({
      id: 'w2t-stn',
      type: 'circle',
      source: SRC.stn,
      filter: ['all', ['!', ['has', 'mk']], ['!', M]],
      paint: {
        // interchanges and end stations from the city view, every station from 10 (the names follow the same zooms)
        'circle-radius': ['interpolate', ['linear'], ['zoom'], 8, ['*', 1.8, ['get', 'r']], 10.5, ['*', 2.8, ['get', 'r']], 13, ['*', 4.8, ['get', 'r']]],
        'circle-color': sf,
        'circle-stroke-color': ['get', 'c'],
        'circle-stroke-width': ['interpolate', ['linear'], ['zoom'], 8, 1.1, 12, 2],
        'circle-opacity': ['step', ['zoom'], ['get', 'kz'], 10, 1],
        'circle-stroke-opacity': ['step', ['zoom'], ['*', ['get', 'kz'], ['get', 'so']], 10, ['get', 'so']],
      },
    });
    // a mapped line's stations: one roundel each in the line's colour with a white "M"; an estimated position paler,
    // with a small "≈" (style v2, 9 December 2026)
    const est = ['==', ['get', 'e'], 1];
    add({
      id: 'w2t-rnd',
      type: 'circle',
      source: SRC.stn,
      filter: ['all', ['!', ['has', 'mk']], M],
      paint: {
        'circle-radius': ['interpolate', ['linear'], ['zoom'], 8, ['*', 2.4, ['get', 'r']], 10.5, ['*', 4.6, ['get', 'r']], 12, ['*', 7, ['get', 'r']], 13.5, ['*', 9, ['get', 'r']], 15, ['*', 10.5, ['get', 'r']]],
        'circle-color': ['get', 'c'],
        'circle-stroke-color': '#ffffff',
        'circle-stroke-width': ['interpolate', ['linear'], ['zoom'], 8, 1, 12, 2.2, 15, 2.8],
        'circle-opacity': ['step', ['zoom'], ['*', ['get', 'kz'], ['case', est, 0.5, 1]], 10, ['case', est, 0.5, 1]],
        'circle-stroke-opacity': ['step', ['zoom'], ['get', 'kz'], 10, 1],
      },
    });
    add({
      id: 'w2t-rnd-m',
      type: 'symbol',
      source: SRC.stn,
      filter: ['all', ['!', ['has', 'mk']], M],
      layout: {
        'icon-image': ['case', est, 'w2t-rnd-est', 'w2t-rnd-m'],
        // the letter's cap about the roundel's radius
        'icon-size': ['interpolate', ['linear'], ['zoom'], 10.5, ['*', 0.32, ['get', 'r']], 12, ['*', 0.49, ['get', 'r']], 13.5, ['*', 0.63, ['get', 'r']], 15, ['*', 0.73, ['get', 'r']]],
        'icon-allow-overlap': true,
        'icon-ignore-placement': true,
      },
      paint: {'icon-opacity': ['step', ['zoom'], 0, 11.2, 1]},
    });
    // trains: small dots, a dark car (light at night) with a --surface rim: on the line, not a gap in it, and never a
    // station's hollow ring. Circles, not icons: no symbol placement on every frame
    add({
      id: 'w2t-trains',
      type: 'circle',
      source: SRC.trains,
      paint: {
        'circle-radius': ['interpolate', ['linear'], ['zoom'], 7, 2.3, 10, 3.5, 13, 5],
        'circle-color': colourOf('--ink'),
        'circle-stroke-color': sf,
        'circle-stroke-width': ['interpolate', ['linear'], ['zoom'], 7, 1, 11, 1.6],
        'circle-opacity': ['get', 'op'],
        'circle-stroke-opacity': ['get', 'op'],
      },
    });
    window.addEventListener('themechange', this.onTheme);
    this.mq = matchMedia('(prefers-color-scheme: dark)');
    this.mq.addEventListener('change', this.onTheme);
  }

  // ---------------------------------------------------------------- data for the current state
  private lineData(): GeoJSON.FeatureCollection {
    const feats: GeoJSON.Feature[] = [];
    const fill = this.data.fill;
    this.preps.forEach((pr, i) => {
      const p = this.prog[i] ?? 1;
      if (p <= 0) return;
      const l = pr.line;
      const fam = l.f ?? this.data.fam;
      const c = colourOf(l.c);
      const a = l.k === 'approx' ? 1 : 0;
      const w = fam === 'fast' ? 1.45 : fam === 'rail' ? (l.k === 'late' ? 1.05 : 0.85) : l.k === 'open' ? 1 : 0.95;
      const props = (k: string, col: string, ww = w) => ({id: l.id, k, c: col, a, w: ww, fam});
      if (fill && fill.frac > 0) {
        // a rail project: its status style beyond the reported open share, the open share filled over it
        const head = Math.min(p, 1);
        const rest = clip(pr, pr.fillAt, false);
        const restDrawn = head >= 1 ? rest : rest.length ? clip({...pr, parts: rest.map((x) => ({p: x, s: x.map((q) => sOf(pr.ax, q))}))}, head) : [];
        if (restDrawn.length) feats.push({type: 'Feature', properties: props(l.k === 'approx' ? 'approx' : l.k, c), geometry: {type: 'MultiLineString', coordinates: restDrawn}});
        const f = Math.min(this.fillProg, 1) * pr.fillAt;
        if (f > 0) {
          const open = clip(pr, f);
          if (open.length) feats.push({type: 'Feature', properties: {...props('open', fam === 'fast' ? c : colourOf('--open'), fam === 'fast' ? w : 1.05), a}, geometry: {type: 'MultiLineString', coordinates: open}});
        }
        return;
      }
      const parts = clip(pr, p);
      if (parts.length) feats.push({type: 'Feature', properties: props(l.k, c), geometry: {type: 'MultiLineString', coordinates: parts}});
    });
    return {type: 'FeatureCollection', features: feats};
  }
  private stationData(now: number): GeoJSON.FeatureCollection {
    const feats: GeoJSON.Feature[] = [];
    const fast = this.data.fam === 'fast' ? colourOf('--fast') : null;
    const neutral = colourOf('--metro-neutral');
    this.stations.forEach((st, i) => {
      const t = this.stnAt[i];
      if (t === undefined) return;
      const k = t === Infinity ? 1 : spring((now - t) / 1000, SPRING.pop);
      const pr = (st.f.properties ?? {}) as Record<string, unknown>;
      const lines = String(pr.ln ?? '').split('|').filter(Boolean).length;
      const x = Number(pr.x ?? 0) === 1;
      const key = Number(pr.t ?? 0) === 1 || lines > 1 || x || this.data.fam === 'fast';
      const col = fast ?? (String(pr.c ?? '') || neutral);
      // a mapped line's estimated station positions: a fainter ring (the legend says so)
      const so = pr.e === 1 ? 0.45 : Number(pr.o ?? 1) === 1 ? 1 : 0.5;
      const props: Record<string, unknown> = {c: col, r: Math.max(0, k), kz: key ? 1 : 0, so, x: x ? 1 : 0, m: pr.m === 1 ? 1 : 0, e: pr.e === 1 ? 1 : 0};
      if (pr.mk) props.mk = pr.mk;
      feats.push({type: 'Feature', properties: props, geometry: st.f.geometry});
    });
    return {type: 'FeatureCollection', features: feats};
  }
  private set(src: string, fc: GeoJSON.FeatureCollection) {
    (this.map.getSource(src) as ML.GeoJSONSource | undefined)?.setData(fc);
  }

  // ---------------------------------------------------------------- draw-in
  /** Everything at once, no motion (low tier, reduced motion, or the end of the draw-in). */
  final() {
    this.loop?.stop();
    this.prog = this.preps.map(() => 1);
    this.fillProg = 1;
    this.stnAt = this.stations.map(() => Infinity);
    this.set(SRC.lines, this.lineData());
    this.set(SRC.stn, this.stationData(0));
  }

  /** The lines sweep in by order (open first), stations pop as the sweep passes them, then the open share fills. */
  play() {
    if (this.dead) return;
    if (this.opts.reduced || this.opts.tier === 'low') {
      this.final();
      this.opts.onDrawn?.();
      return;
    }
    const orders = [...new Set(this.preps.map((p) => p.line.o))].sort((a, b) => a - b);
    const rank = this.preps.map((p) => orders.indexOf(p.line.o));
    const STAG = Math.min(160, 900 / Math.max(1, orders.length));
    const DUR = this.data.fam === 'rail' || this.data.fam === 'fast' ? 1500 : 1100;
    const FILL = 1300;
    const start = this.preps.map((_, i) => rank[i] * STAG);
    const drawnBy = Math.max(0, ...start) + DUR;
    const fill = this.data.fill && this.data.fill.frac > 0;
    const end = drawnBy + (fill ? FILL + 150 : 0);
    this.prog = this.preps.map(() => 0);
    this.fillProg = 0;
    this.stnAt = [];
    // the clock starts on the first frame actually drawn: a map below the fold draws in as it scrolls into view
    this.t0 = 0;
    this.loop?.destroy();
    this.loop = frameLoop(
      () => {
        if (this.dead) return false;
        const now = performance.now();
        if (!this.t0) this.t0 = now;
        const t = now - this.t0;
        this.prog = this.preps.map((_, i) => ease.out(seg(t, start[i], start[i] + DUR)));
        if (fill) this.fillProg = ease.inOut(seg(t, drawnBy + 150, drawnBy + 150 + FILL));
        this.stations.forEach((st, i) => {
          if (this.stnAt[i] !== undefined) return;
          const p = st.line >= 0 ? this.prog[st.line] : t >= drawnBy ? 1 : 0;
          if (p >= st.s - 1e-6 && (st.line < 0 || p > 0)) this.stnAt[i] = now;
        });
        this.set(SRC.lines, this.lineData());
        this.set(SRC.stn, this.stationData(now));
        // the last station's pop settles ~0.6 s after it appears
        const popping = this.stnAt.some((x) => x !== undefined && x !== Infinity && now - x < 650);
        if (t < end || popping) return true;
        this.final();
        this.opts.onDrawn?.();
        return false;
      },
      {fps: 30, el: this.opts.el},
    );
    this.loop.wake();
  }

  // ---------------------------------------------------------------- ambient: trains and the being-built pulse
  /** Start the ambient motion (mid / high tier, no reduced motion): trains on the open stretches, a slow pulse on the
   *  stretches being built. It fades out after a short idle period; `poke` (a hand on the map) brings it back. */
  startAmbient() {
    if (this.dead || this.opts.reduced || this.opts.tier === 'low') return this.report('none');
    this.pulse = this.preps.some((p) => p.line.k === 'build' || p.line.k === 'late');
    if (!this.paths.length && !this.pulse) return this.report('none');
    const el = this.opts.el;
    for (const ev of ['pointermove', 'pointerdown', 'wheel', 'touchstart', 'keydown']) el.addEventListener(ev, this.poke, {passive: true});
    // coming back into view counts as a visit to the map
    this.io = new IntersectionObserver((es) => es.some((e) => e.isIntersecting) && this.wakeAmbient());
    this.io.observe(el);
    document.addEventListener('visibilitychange', this.onVisible);
    // 20 fps, under the 30 fps cap for ambient motion: a train moves well under a pixel per frame at city scale
    this.ambient = frameLoop((dt, now) => this.ambientStep(dt, now), {fps: AMBIENT_FPS, el});
    this.wakeAmbient();
  }
  private onVisible = () => {
    if (document.visibilityState === 'visible') this.wakeAmbient();
  };
  /** the reader's own pause / play */
  setPaused(p: boolean) {
    this.paused = p;
    if (p) {
      this.trainsOn = false;
      this.ambient?.wake();
    } else this.wakeAmbient(true);
  }
  private wakeAmbient(force = false) {
    if (!this.ambient || this.dead || (this.paused && !force)) return;
    this.lastPoke = performance.now();
    this.trainsOn = true;
    this.ambient.wake();
  }
  private ambientStep(dt: number, now: number): boolean {
    if (this.dead) return false;
    const idle = this.paused || now - this.lastPoke > IDLE_MS;
    if (idle) this.trainsOn = false;
    // trains fade in and out (0.6 s); the clock runs only while they are shown
    this.trainFade = clamp(this.trainFade + (this.trainsOn ? dt : -dt) / 0.6);
    if (this.trainFade > 0) this.clock += dt;
    const op = ease.out(this.trainFade);
    if (this.paths.length) {
      const feats: GeoJSON.Feature[] = [];
      if (op > 0.01)
        for (const {path, n} of this.paths)
          for (let i = 0; i < n; i++) {
            // back and forth along the stretch, spread out, half of them the other way
            const x = (this.clock * SPEED) / path.len + i / n + (i % 2 ? 0.5 / n : 0);
            const tri = 1 - Math.abs((x % 2) - 1);
            feats.push({type: 'Feature', properties: {op}, geometry: {type: 'Point', coordinates: at(path, (i % 2 ? 1 - tri : tri) * path.len)}});
          }
      this.set(SRC.trains, {type: 'FeatureCollection', features: feats});
    }
    // the pulse eases back to its resting opacity as the trains fade (set only when it moves a visible step)
    if (this.pulse) {
      const wave = 0.5 + 0.5 * Math.sin((this.clock * 2 * Math.PI) / PULSE_S);
      const pulse = Math.round(lerp(0.95, 0.5 + 0.45 * wave, this.trainFade) * 50) / 50;
      if (pulse !== this.lastPulse && this.map.getLayer('w2t-build')) {
        this.lastPulse = pulse;
        this.map.setPaintProperty('w2t-build', 'line-opacity', ['case', ['==', ['get', 'a'], 1], 0.55 * pulse, pulse]);
      }
    }
    const running = this.trainFade > 0;
    this.report(this.paths.length ? (this.trainsOn ? 'running' : 'paused') : 'none');
    return running || this.trainsOn;
  }

  // ---------------------------------------------------------------- the camera run (fast-train pages)
  /** Ride the line from end to end, then hand the camera back (`done`). A hand on the map ends it at once. */
  run(done: () => void) {
    if (this.dead || this.opts.reduced || this.opts.tier === 'low') return done();
    const longest = chain(this.preps.flatMap((p) => p.line.parts), 0.3).sort((a, b) => lenOf([b]) - lenOf([a]))[0];
    if (!longest || longest.length < 2) return done();
    let path = pathOf(longest);
    // start from the west / north end, like the draw-in
    const ax = this.preps[0].ax;
    if (sOf(ax, longest[0]) > sOf(ax, longest[longest.length - 1])) path = pathOf(longest.slice().reverse());
    const map = this.map;
    const high = this.opts.tier === 'high';
    const ctr = (d: number) => {
      // a soft camera: the average of points around d, so it never twitches at a bend
      const w = path.len * 0.05;
      let x = 0, y = 0;
      for (let k = -4; k <= 4; k++) {
        const q = at(path, d + (k * w) / 4);
        x += q[0];
        y += q[1];
      }
      return [x / 9, y / 9] as LL;
    };
    const b = longest.reduce((m, q) => [Math.min(m[0], q[0]), Math.min(m[1], q[1]), Math.max(m[2], q[0]), Math.max(m[3], q[1])], [180, 90, -180, -90]);
    const fitZ = map.cameraForBounds([[b[0], b[1]], [b[2], b[3]]], {padding: 40})?.zoom ?? map.getZoom();
    const zoom = Math.min(11.2, fitZ + (path.len > 200 ? 2.2 : 1.4));
    const secs = clamp(path.len / 55, 7, 12);
    let stopped = false;
    const stop = () => {
      stopped = true;
    };
    const cv = map.getCanvasContainer();
    cv.addEventListener('pointerdown', stop, {once: true});
    cv.addEventListener('wheel', stop, {once: true, passive: true});
    const bearingAt = (d: number) => {
      const a = ctr(d - path.len * 0.03), c = ctr(d + path.len * 0.03);
      const k = Math.cos((a[1] * Math.PI) / 180);
      return (Math.atan2((c[0] - a[0]) * k, c[1] - a[1]) * 180) / Math.PI;
    };
    const first = ctr(0);
    map.flyTo({center: first, zoom, pitch: high ? 50 : 0, bearing: high ? bearingAt(0) : 0, duration: 1400, essential: true});
    map.once('moveend', () => {
      if (stopped || this.dead) return done();
      let t = 0;
      let last = performance.now();
      let bear = high ? bearingAt(0) : 0;
      this.runLoop?.destroy();
      this.runLoop = frameLoop(
        () => {
          if (stopped || this.dead) {
            this.runLoop?.destroy();
            return false;
          }
          const now = performance.now();
          t += Math.min(0.1, (now - last) / 1000);
          last = now;
          const k = ease.inOutSine(clamp(t / secs));
          const d = k * path.len;
          if (high) {
            // turn smoothly toward the way the line runs (the short way round)
            const target = bearingAt(d);
            const diff = ((target - bear + 540) % 360) - 180;
            bear += diff * 0.06;
          }
          map.jumpTo({center: ctr(d), zoom, ...(high ? {bearing: bear, pitch: 50} : {})});
          if (t >= secs) {
            this.runLoop?.destroy();
            done();
            return false;
          }
          return true;
        },
        {fps: high ? 60 : 30, el: this.opts.el},
      );
      this.runLoop.wake();
    });
  }
  stopRun() {
    this.runLoop?.destroy();
  }

  // ---------------------------------------------------------------- theme, cleanup
  recolor() {
    tokens.clear();
    if (this.dead || !this.map.getLayer('w2t-casing')) return;
    const sf = cssVar('--surface');
    this.map.setPaintProperty('w2t-casing', 'line-color', sf);
    if (this.map.getLayer('w2t-casing-m')) this.map.setPaintProperty('w2t-casing-m', 'line-color', sf);
    this.map.setPaintProperty('w2t-ties', 'line-color', sf);
    this.map.setPaintProperty('w2t-stn', 'circle-color', sf);
    this.map.setPaintProperty('w2t-stn-x', 'circle-color', sf);
    this.map.setPaintProperty('w2t-stn-x', 'circle-stroke-color', colourOf('--ink'));
    this.map.setPaintProperty('w2t-mark', 'circle-color', ['case', ['==', ['get', 'mk'], 'ramp'], colourOf('--ink'), sf]);
    this.map.setPaintProperty('w2t-mark', 'circle-stroke-color', ['case', ['==', ['get', 'mk'], 'ramp'], sf, colourOf('--ink')]);
    this.map.setPaintProperty('w2t-trains', 'circle-color', colourOf('--ink'));
    this.map.setPaintProperty('w2t-trains', 'circle-stroke-color', sf);
    for (const [id, props] of OV_HIDE) if (this.map.getLayer(id)) for (const p of props) this.map.setPaintProperty(id, p as 'line-opacity', 0);
    this.set(SRC.lines, this.lineData());
    this.set(SRC.stn, this.stationData(performance.now()));
  }
  destroy() {
    this.dead = true;
    this.loop?.destroy();
    this.ambient?.destroy();
    this.runLoop?.destroy();
    this.io?.disconnect();
    for (const ev of ['pointermove', 'pointerdown', 'wheel', 'touchstart', 'keydown']) this.opts.el.removeEventListener(ev, this.poke);
    document.removeEventListener('visibilitychange', this.onVisible);
    window.removeEventListener('themechange', this.onTheme);
    this.mq?.removeEventListener('change', this.onTheme);
    try {
      if (!(this.map as unknown as {_removed?: boolean})._removed) {
        for (const id of LAYERS) if (this.map.getLayer(id)) this.map.removeLayer(id);
        for (const s of Object.values(SRC)) if (this.map.getSource(s)) this.map.removeSource(s);
        for (const id of ['w2t-rnd-m', 'w2t-rnd-est']) if (this.map.hasImage(id)) this.map.removeImage(id);
      }
    } catch {}
  }
}
