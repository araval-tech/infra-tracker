// After prepare-firms (it imports this file last): build files for the hub, list and directory pages of the living
// map (wave 2, docs/redesign/). Reads only; never writes the backend export.
//
//   .data/hubs-map.json   the state directory's India map as SVG paths (Web Mercator, 1000 units wide):
//                         land     the Survey of India outline (public/geo/india-lo.geojson `land`): India's outer
//                                  boundary and coast come ONLY from here (geo-manifest.json legal_rule)
//                         states   each state's shape from the export's state layer (geo/states.geojson). Pages draw
//                                  them clipped to `land` and never stroke them, so no line of theirs depicts the coast
//                                  or the international boundary
//                         edges    the internal state lines (india-lo `states`, each edge with the two states it
//                                  separates): the only lines drawn between states
//   .data/receipts.json   the change feed's "previous" side (/changes/, the Change Receipt): for a status or work-done
//                         change, the date NHAI's record held the old value (the project's own history: the version
//                         before the change) and NHAI's own words for both; keyed by the change's key
import {existsSync, readFileSync, writeFileSync} from 'node:fs';
import {join, dirname} from 'node:path';
import {fileURLToPath} from 'node:url';

const ROOT = join(dirname(fileURLToPath(import.meta.url)), '..');
const DATA = join(ROOT, '.data');
const PUB = join(ROOT, 'public', 'data');
const readOpt = (p, d) => {
  try {
    return existsSync(p) ? JSON.parse(readFileSync(p, 'utf8')) : d;
  } catch {
    return d;
  }
};

// ------------------------------------------------------------------------------------------------ the India map
const W = 1000;
// simplification tolerance in map units (1 unit ≈ 3 km; the map is drawn 320–640 px wide). State shapes are fills under
// the drawn lines (and offset when lifted), so they can be coarser than the lines themselves.
const TOL = {land: 1.1, state: 1.8, edge: 1};
const R = Math.PI / 180;
const mercY = (lat) => Math.log(Math.tan(Math.PI / 4 + (lat * R) / 2)) / R;

function bounds(coords, b = [180, 90, -180, -90]) {
  for (const c of coords) {
    if (typeof c[0] === 'number') {
      b[0] = Math.min(b[0], c[0]);
      b[1] = Math.min(b[1], c[1]);
      b[2] = Math.max(b[2], c[0]);
      b[3] = Math.max(b[3], c[1]);
    } else bounds(c, b);
  }
  return b;
}
/** Douglas–Peucker on projected points */
function simplify(pts, tol) {
  if (pts.length < 3) return pts;
  const keep = new Uint8Array(pts.length);
  keep[0] = keep[pts.length - 1] = 1;
  const stack = [[0, pts.length - 1]];
  const t2 = tol * tol;
  while (stack.length) {
    const [a, b] = stack.pop();
    const [ax, ay] = pts[a], [bx, by] = pts[b];
    const dx = bx - ax, dy = by - ay;
    const len = dx * dx + dy * dy;
    let best = -1, bi = -1;
    for (let i = a + 1; i < b; i++) {
      const [px, py] = pts[i];
      let d;
      if (!len) d = (px - ax) ** 2 + (py - ay) ** 2;
      else {
        const u = Math.max(0, Math.min(1, ((px - ax) * dx + (py - ay) * dy) / len));
        d = (px - ax - u * dx) ** 2 + (py - ay - u * dy) ** 2;
      }
      if (d > best) (best = d), (bi = i);
    }
    if (best > t2) {
      keep[bi] = 1;
      stack.push([a, bi], [bi, b]);
    }
  }
  return pts.filter((_, i) => keep[i]);
}

function makeProjection(b) {
  const [w, s, e, n] = b;
  const k = W / (e - w);
  const top = mercY(n);
  return {k, h: Math.ceil((top - mercY(s)) * k), p: ([lon, lat]) => [(lon - w) * k, (top - mercY(lat)) * k]};
}
/** a compact path: the first point absolute, the rest relative, one decimal */
function pathOf(lines, closed, dec = 10) {
  let out = '';
  for (const l of lines) {
    if (l.length < 2) continue;
    const r = l.map(([x, y]) => [Math.round(x * dec), Math.round(y * dec)]);
    const parts = [`M${r[0][0] / dec} ${r[0][1] / dec}`];
    let seq = '';
    for (let i = 1; i < r.length; i++) {
      const dx = (r[i][0] - r[i - 1][0]) / dec, dy = (r[i][1] - r[i - 1][1]) / dec;
      if (!dx && !dy) continue;
      const sx = String(dx), sy = String(dy);
      seq += (seq && !sx.startsWith('-') ? ' ' : '') + sx + (sy.startsWith('-') ? '' : ' ') + sy;
    }
    if (!seq) continue; // a speck that rounds to one point
    out += parts[0] + 'l' + seq + (closed ? 'z' : '');
  }
  return out;
}
const rings = (g) => (g.type === 'Polygon' ? g.coordinates : g.type === 'MultiPolygon' ? g.coordinates.flat() : []);
const linesOf = (g) => (g.type === 'LineString' ? [g.coordinates] : g.type === 'MultiLineString' ? g.coordinates : []);

function buildMap() {
  const lo = readOpt(join(ROOT, 'public', 'geo', 'india-lo.geojson'), null);
  const index = readOpt(join(PUB, 'index.json'), {});
  const st = readOpt(join(PUB, index.files?.geo?.states?.path ?? 'geo/states.geojson'), null);
  if (!lo || !st) return null;
  const land = lo.features.find((f) => f.properties?.layer === 'land');
  if (!land) return null;
  const b = bounds(land.geometry.coordinates);
  const P = makeProjection(b);
  const proj = (ring) => ring.map(P.p);
  // a ring too small to see at this scale (a speck of an island) is left out
  const big = (ring) => {
    const bb = bounds(ring);
    return bb[2] - bb[0] >= 0.9 || bb[3] - bb[1] >= 0.9;
  };
  const ringPath = (rs, tol, dec) => pathOf(rs.map(proj).filter(big).map((r) => simplify(r, tol)).filter((r) => r.length >= 4), true, dec);
  const states = st.features
    .map((f) => ({slug: f.properties.slug, name: f.properties.name, d: ringPath(rings(f.geometry), TOL.state, 1)}))
    .filter((x) => x.d)
    .sort((a, x) => a.slug.localeCompare(x.slug));
  const edges = lo.features
    .filter((f) => f.properties?.layer === 'states')
    .map((f) => ({a: f.properties.a, b: f.properties.b, d: pathOf(linesOf(f.geometry).map(proj).map((l) => simplify(l, TOL.edge)), false, 2)}))
    .filter((x) => x.d);
  return {w: W, h: P.h, land: ringPath(rings(land.geometry), TOL.land, 10), states, edges};
}

// ------------------------------------------------------------------------------------------------ change receipts
const FIELD = {status: 'status_raw', progress: 'physical_pct'};
function buildReceipts() {
  const feed = readOpt(join(PUB, 'changes', 'recent.json'), null);
  const shown = readOpt(join(DATA, 'changes.json'), {rows: []});
  if (!feed) return {};
  const keys = new Set(shown.rows.map((r) => r.key));
  const out = {};
  for (const e of feed.entries ?? []) {
    if (!keys.has(e.key) || !FIELD[e.type] || !e.id) continue;
    const p = readOpt(join(PUB, 'projects', e.id + '.json'), null);
    const hist = p?.history ?? [];
    const field = FIELD[e.type];
    // the version that made this change (its date is the entry's date or the day it was seen), and the one before
    const at = hist.findIndex((h) => (h.snapshot_date === e.date || h.snapshot_date === e.seen) && (h.changes ?? []).some((c) => c.field === field));
    if (at <= 0) continue;
    const ch = hist[at].changes.find((c) => c.field === field);
    out[e.key] = {
      prev: hist[at - 1].snapshot_date,
      at: hist[at].snapshot_date,
      src: p.source?.label ?? null,
      // NHAI's own words (status), shown in the value's tooltip
      ...(e.type === 'status' ? {raw: [ch.old ?? null, ch.new ?? null]} : {}),
    };
  }
  return out;
}

const map = buildMap();
if (map) writeFileSync(join(DATA, 'hubs-map.json'), JSON.stringify(map));
const receipts = buildReceipts();
writeFileSync(join(DATA, 'receipts.json'), JSON.stringify(receipts));
console.log(
  `prepare-hubs: ${map ? `India map ${map.states.length} states, ${map.edges.length} state lines, ${(JSON.stringify(map).length / 1024).toFixed(1)} KB` : 'no India map (geo files missing)'}; ${Object.keys(receipts).length} change receipts with a previous record`,
);
