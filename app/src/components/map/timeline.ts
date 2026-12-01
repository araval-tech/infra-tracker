// The time machine on the living map (home). NHAI's routes, replayed: each appears on its start date (NHAI's appointed
// date, else the contract date), turns late the day its scheduled date passes if it is still being built today, and
// at today NHAI's work-done share fills it. Only what the data says: progress is known only as of today (nothing is
// interpolated back in time), "scheduled" is NHAI's date (it may be the original one, before extensions), and a route
// past its date that is not being built today is grey, not "on time" (no finish dates are published).
//
// Drawn with its own layers over the `projects` source (feature state `ph` per route, `g` a short glow on Night,
// `f` the fade of a filled route's base line); the status layers are hidden while it runs. Data: d/shell.json
// (scripts/prepare-shell.mjs), aligned with d/lines.json.
import type * as ML from 'maplibre-gl';
import {asset} from '@/lib/paths';

export type ShellData = {
  as_of: string;
  today: number;
  range: [number, number] | null;
  start: number[];
  due: number[];
  pct: number[];
  hl: {late: number; total: number; due: [number, number][]};
  cor: Record<string, [number, number, number, number, number[]]>;
};

let shellPromise: Promise<ShellData> | null = null;
export function loadShell(): Promise<ShellData> {
  if (!shellPromise)
    shellPromise = fetch(asset('d/shell.json'))
      .then((r) => {
        if (!r.ok) throw new Error('shell ' + r.status);
        return r.json() as Promise<ShellData>;
      })
      .catch((e) => {
        shellPromise = null;
        throw e;
      });
  return shellPromise;
}

/** how many of a sorted list are below v */
export function countBelow(sorted: number[], v: number) {
  let lo = 0, hi = sorted.length;
  while (lo < hi) {
    const m = (lo + hi) >> 1;
    if (sorted[m] < v) lo = m + 1;
    else hi = m;
  }
  return lo;
}

type Expr = ML.ExpressionSpecification;
type Props = {id: string; s: number; a: number; x: number};
const GLOW_DAYS = 260;
const PH = ['number', ['feature-state', 'ph'], 0] as unknown as Expr;
const zw = (w: unknown) => ['interpolate', ['exponential', 1.6], ['zoom'], 3, ['*', w, 1.35], 6, ['*', w, 1.7], 10, ['*', w, 2.6], 13, ['*', w, 3.6]] as unknown as Expr;
const TRANSPARENT = 'rgba(0,0,0,0)';
const grad = (color: string, p: number) =>
  (p <= 0.0005
    ? ['interpolate', ['linear'], ['line-progress'], 0, TRANSPARENT, 1, TRANSPARENT]
    : p >= 0.999
      ? ['interpolate', ['linear'], ['line-progress'], 0, color, 1, color]
      : ['step', ['line-progress'], color, p, TRANSPARENT]) as unknown as Expr;

export type Timeline = {
  /** null: off (the status layers are back) */
  set: (day: number | null, fill: number) => void;
  recolor: () => void;
  filter: (clause: unknown[] | null) => void;
  readonly on: boolean;
  destroy: () => void;
};

/**
 * @param css     a CSS custom property's value (the theme's colours)
 * @param base    the status layers hidden while the replay runs
 * @param before  the layer the time machine's layers go under (the hover / pick highlights stay on top)
 */
export function createTimeline(
  map: ML.Map,
  lines: GeoJSON.FeatureCollection<GeoJSON.Geometry, Props>,
  data: ShellData,
  {css, base, before, glow, changed}: {css: (name: string) => string; base: () => string[]; before: string; glow: () => boolean; changed?: () => void},
): Timeline {
  const feats = lines.features;
  const n = feats.length;
  const today = data.today;
  const sts = new Array<string>(n).fill('');
  let on = false;
  let lastFill = -1;
  let hw: unknown[] | null = null;
  let hidden: string[] = [];

  // ---- fill pieces (work done / remaining), cut once along each route at NHAI's work-done share
  const done: GeoJSON.Feature[] = [];
  const rest: GeoJSON.Feature[] = [];
  const filled = new Uint8Array(n);
  for (let i = 0; i < n; i++) {
    const f = feats[i];
    const p = data.pct[i];
    if (p === undefined || p < 0 || f.properties.a === 1 || (f.geometry.type !== 'LineString' && f.geometry.type !== 'MultiLineString')) continue;
    const parts = f.geometry.type === 'LineString' ? [f.geometry.coordinates] : f.geometry.coordinates;
    const [d, r] = split(parts, p / 1000);
    const props = {s: f.properties.s, x: f.properties.x};
    if (d.length) done.push({type: 'Feature', properties: props, geometry: d.length === 1 ? {type: 'LineString', coordinates: d[0]} : {type: 'MultiLineString', coordinates: d}});
    if (r.length) rest.push({type: 'Feature', properties: props, geometry: r.length === 1 ? {type: 'LineString', coordinates: r[0]} : {type: 'MultiLineString', coordinates: r}});
    filled[i] = 1;
  }
  map.addSource('tm-done', {type: 'geojson', data: {type: 'FeatureCollection', features: done}, lineMetrics: true});
  map.addSource('tm-rest', {type: 'geojson', data: {type: 'FeatureCollection', features: rest}});

  const C = () => ({late: css('--late'), ontime: css('--ontime'), open: css('--open'), done: css('--done'), ns: css('--notstarted'), ns2: css('--notstarted-2'), ground: css('--map-land')});
  const stColor = (c: ReturnType<typeof C>) => ['match', ['get', 's'], 0, c.late, 1, c.ontime, 2, c.open, 3, c.done, 4, c.ns, 5, c.ns2, 6, c.ns, 7, c.ns2, 8, c.done, c.done];
  const phColor = (c: ReturnType<typeof C>) => ['match', PH, 1, c.ontime, 2, c.late, 3, c.done, stColor(c)] as unknown as Expr;
  const stWidth = ['match', ['get', 's'], 0, 2.6, 1, 2, 2, 2, 3, 1.3, 8, 1.9, 1.5];
  const phWidth = ['match', PH, 1, 2, 2, 2.9, 3, 1.1, stWidth];
  const fade = ['-', 1, ['number', ['feature-state', 'f'], 0]];
  const phOpacity = ['*', ['match', PH, 0, 0, 3, 0.75, 4, ['match', ['get', 's'], 3, 0.8, 1], 1], fade] as unknown as Expr;
  const atToday = (op: number) => ['case', ['==', PH, 4], op, 0] as unknown as Expr;
  const notPoint = ['!=', ['geometry-type'], 'Point'];
  const solidSt = ['in', ['get', 's'], ['literal', [0, 1, 2, 3, 8]]];
  const F: Record<string, unknown[]> = {
    'tm-glow': ['all', notPoint, ['!=', ['get', 'a'], 1]],
    'tm-case': ['all', notPoint, ['!=', ['get', 'a'], 1], solidSt],
    'tm-line': ['all', notPoint, ['!=', ['get', 'a'], 1], solidSt],
    'tm-approx': ['all', notPoint, ['==', ['get', 'a'], 1]],
    'tm-dash-long': ['all', notPoint, ['!=', ['get', 'a'], 1], ['==', ['get', 's'], 4]],
    'tm-dash-short': ['all', notPoint, ['!=', ['get', 'a'], 1], ['==', ['get', 's'], 5]],
    'tm-dot': ['all', notPoint, ['!=', ['get', 'a'], 1], ['in', ['get', 's'], ['literal', [6, 7]]]],
    'tm-pt': ['==', ['geometry-type'], 'Point'],
    'tm-rest': ['all'],
    'tm-fcase': ['all'],
    'tm-f0': ['==', ['get', 's'], 0],
    'tm-f1': ['==', ['get', 's'], 1],
    'tm-f8': ['==', ['get', 's'], 8],
  };
  const withHw = (f: unknown[]) => (hw ? ['all', f, hw] : f) as unknown as ML.FilterSpecification;
  const c = C();
  const L = (spec: Record<string, unknown>) => map.addLayer({...spec, filter: withHw(F[spec.id as string]), layout: {visibility: 'none', ...((spec.layout as object) ?? {})}} as unknown as ML.LayerSpecification, before);
  L({id: 'tm-glow', type: 'line', source: 'projects', layout: {'line-cap': 'round', 'line-join': 'round'}, paint: {'line-color': ['match', PH, 2, c.late, c.ontime], 'line-width': zw(7), 'line-blur': 5, 'line-opacity': ['*', 0.8, ['number', ['feature-state', 'g'], 0]]}});
  L({id: 'tm-case', type: 'line', source: 'projects', layout: {'line-cap': 'round', 'line-join': 'round'}, paint: {'line-color': c.ground, 'line-width': zw(['+', phWidth, 1.4]), 'line-opacity': ['*', 0.55, phOpacity]}});
  L({id: 'tm-line', type: 'line', source: 'projects', layout: {'line-cap': 'round', 'line-join': 'round'}, paint: {'line-color': phColor(c), 'line-width': zw(phWidth), 'line-opacity': phOpacity}});
  L({id: 'tm-approx', type: 'line', source: 'projects', layout: {'line-join': 'round'}, paint: {'line-color': phColor(c), 'line-width': zw(2.2), 'line-dasharray': [1, 1], 'line-opacity': ['*', 0.8, phOpacity]}});
  L({id: 'tm-dash-long', type: 'line', source: 'projects', paint: {'line-color': c.ns, 'line-width': zw(1.5), 'line-dasharray': [2.4, 1.6], 'line-opacity': atToday(0.85)}});
  L({id: 'tm-dash-short', type: 'line', source: 'projects', paint: {'line-color': c.ns2, 'line-width': zw(1.5), 'line-dasharray': [1.2, 1.8], 'line-opacity': atToday(0.85)}});
  L({id: 'tm-dot', type: 'line', source: 'projects', layout: {'line-cap': 'round'}, paint: {'line-color': c.ns2, 'line-width': zw(1.5), 'line-dasharray': [0.1, 2.3], 'line-opacity': atToday(0.75)}});
  L({id: 'tm-pt', type: 'circle', source: 'projects', paint: {'circle-radius': ['interpolate', ['linear'], ['zoom'], 3, 2.6, 7, 4.4, 11, 6], 'circle-color': phColor(c), 'circle-stroke-color': c.ground, 'circle-stroke-width': 0.8, 'circle-opacity': phOpacity, 'circle-stroke-opacity': phOpacity}});
  L({id: 'tm-rest', type: 'line', source: 'tm-rest', paint: {'line-color': stColor(c), 'line-width': zw(1.6), 'line-dasharray': [1.2, 1.4], 'line-opacity': 0}});
  L({id: 'tm-fcase', type: 'line', source: 'tm-done', layout: {'line-cap': 'round', 'line-join': 'round'}, paint: {'line-color': c.ground, 'line-width': zw(4.2), 'line-opacity': 0}});
  for (const [id, col, w] of [['tm-f0', c.late, 2.9], ['tm-f1', c.ontime, 2.4], ['tm-f8', c.done, 1.9]] as const)
    L({id, type: 'line', source: 'tm-done', layout: {'line-cap': 'round', 'line-join': 'round'}, paint: {'line-width': zw(w), 'line-gradient': grad(col, 0)}});
  const TM = Object.keys(F);
  const vis = (ids: string[], v: boolean) => ids.forEach((id) => map.getLayer(id) && map.setLayoutProperty(id, 'visibility', v ? 'visible' : 'none'));

  const setSt = (i: number, ph: number, g: number, f: number) => {
    const key = ph + ',' + g + ',' + f;
    if (sts[i] === key) return;
    sts[i] = key;
    map.setFeatureState({source: 'projects', id: feats[i].properties.id}, {ph, g, f});
  };

  function set(day: number | null, fill: number) {
    if (day === null) {
      if (!on) return;
      on = false;
      vis(TM, false);
      vis(hidden, true);
      hidden = [];
      for (let i = 0; i < n; i++) if (sts[i]) setSt(i, 4, 0, 0);
      lastFill = -1;
      changed?.();
      return;
    }
    if (!on) {
      on = true;
      // the status layers that are showing now step aside; they come back as they were
      hidden = base().filter((id) => map.getLayer(id) && map.getLayoutProperty(id, 'visibility') !== 'none');
      vis(hidden, false);
      vis(TM.filter((id) => id !== 'tm-glow' || glow()), true);
    } else {
      // a lazy layer (metro, rail) that arrived while the replay runs steps aside too
      const late = base().filter((id) => !hidden.includes(id) && map.getLayer(id) && map.getLayoutProperty(id, 'visibility') !== 'none');
      if (late.length) {
        hidden.push(...late);
        vis(late, false);
      }
    }
    const g = glow();
    const atNow = day >= today - 0.5;
    for (let i = 0; i < n; i++) {
      const pr = feats[i].properties;
      const st = data.start[i] ?? -1;
      const du = data.due[i] ?? -1;
      let ph = 4, gl = 0;
      if (atNow) {
        // after today: what falls due (on time today) glows once as its scheduled date passes; never red
        if (g && day > today && pr.s === 1 && du >= 0 && day >= du && day - du < GLOW_DAYS) gl = 1 - (day - du) / GLOW_DAYS;
      } else if (st < 0 || day < st || pr.s === 4 || pr.s === 5 || pr.s === 7) ph = 0;
      else if (du < 0 || day < du) {
        ph = 1;
        if (g && day - st < GLOW_DAYS) gl = 0.7 * (1 - (day - st) / GLOW_DAYS);
      } else if (pr.s === 0) {
        ph = 2;
        if (g && day - du < GLOW_DAYS) gl = 1 - (day - du) / GLOW_DAYS;
      } else ph = 3;
      setSt(i, ph, Math.round(gl * 20) / 20, atNow && filled[i] && fill > 0 ? Math.round(Math.min(1, fill / 0.25) * 20) / 20 : 0);
    }
    const k = atNow ? fill : 0;
    const q = Math.round(k * 60) / 60;
    if (q !== lastFill) {
      lastFill = q;
      const cc = C();
      const p = Math.min(1, Math.max(0, (q - 0.08) / 0.92));
      map.setPaintProperty('tm-rest', 'line-opacity', 0.55 * Math.min(1, q / 0.3));
      map.setPaintProperty('tm-fcase', 'line-opacity', 0.6 * Math.min(1, q / 0.2));
      map.setPaintProperty('tm-f0', 'line-gradient', grad(cc.late, 1 - Math.pow(1 - p, 3)));
      map.setPaintProperty('tm-f1', 'line-gradient', grad(cc.ontime, 1 - Math.pow(1 - p, 3)));
      map.setPaintProperty('tm-f8', 'line-gradient', grad(cc.done, 1 - Math.pow(1 - p, 3)));
    }
    changed?.();
  }

  function recolor() {
    const cc = C();
    map.setPaintProperty('tm-glow', 'line-color', ['match', PH, 2, cc.late, cc.ontime] as unknown as Expr);
    map.setPaintProperty('tm-case', 'line-color', cc.ground);
    map.setPaintProperty('tm-line', 'line-color', phColor(cc));
    map.setPaintProperty('tm-approx', 'line-color', phColor(cc));
    map.setPaintProperty('tm-dash-long', 'line-color', cc.ns);
    map.setPaintProperty('tm-dash-short', 'line-color', cc.ns2);
    map.setPaintProperty('tm-dot', 'line-color', cc.ns2);
    map.setPaintProperty('tm-pt', 'circle-color', phColor(cc));
    map.setPaintProperty('tm-pt', 'circle-stroke-color', cc.ground);
    map.setPaintProperty('tm-rest', 'line-color', stColor(cc) as unknown as Expr);
    map.setPaintProperty('tm-fcase', 'line-color', cc.ground);
    lastFill = -1;
    if (on) map.setLayoutProperty('tm-glow', 'visibility', glow() ? 'visible' : 'none');
  }

  function filter(clause: unknown[] | null) {
    hw = clause;
    for (const id of TM) if (map.getLayer(id)) map.setFilter(id, withHw(F[id]));
  }

  return {
    set,
    recolor,
    filter,
    get on() {
      return on;
    },
    destroy() {
      for (const id of TM) if (map.getLayer(id)) map.removeLayer(id);
      for (const id of ['tm-done', 'tm-rest']) if (map.getSource(id)) map.removeSource(id);
    },
  };
}

// ---- geometry: cut line parts at a share of their length
const R = 6371;
function hav(a: number[], b: number[]) {
  const la1 = (a[1] * Math.PI) / 180, la2 = (b[1] * Math.PI) / 180;
  const dla = la2 - la1, dlo = ((b[0] - a[0]) * Math.PI) / 180;
  const h = Math.sin(dla / 2) ** 2 + Math.cos(la1) * Math.cos(la2) * Math.sin(dlo / 2) ** 2;
  return 2 * R * Math.asin(Math.min(1, Math.sqrt(h)));
}
function split(parts: number[][][], frac: number): [number[][][], number[][][]] {
  let total = 0;
  for (const p of parts) for (let i = 1; i < p.length; i++) total += hav(p[i - 1], p[i]);
  const target = total * Math.min(1, Math.max(0, frac));
  const done: number[][][] = [];
  const rest: number[][][] = [];
  let acc = 0;
  let cut = false;
  for (const p of parts) {
    if (cut) {
      rest.push(p);
      continue;
    }
    const cur = [p[0]];
    for (let i = 1; i < p.length; i++) {
      const d = hav(p[i - 1], p[i]);
      if (!cut && acc + d >= target) {
        const t = d ? (target - acc) / d : 0;
        const m = [p[i - 1][0] + (p[i][0] - p[i - 1][0]) * t, p[i - 1][1] + (p[i][1] - p[i - 1][1]) * t];
        cur.push(m);
        done.push(cur);
        rest.push([m, ...p.slice(i)]);
        cut = true;
        break;
      }
      acc += d;
      cur.push(p[i]);
    }
    if (!cut) done.push(cur);
  }
  return [done.filter((p) => p.length >= 2), rest.filter((p) => p.length >= 2)];
}
