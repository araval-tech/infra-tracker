// Wave 2 of the living map (docs/redesign/): what the highway project, corridor, NH, highways hub and state-road pages
// need beyond their view models. Runs after prepare-seo (it reads browse.json). Reads only: the views in .data/ and
// the backend export in public/data/ (never changed); writes one build file, .data/w2p.json:
//
//   moves      bid-deadline changes per tender row, one per corrigendum ([published on, old due, new due]): from the
//              tender's own detail file (public/data/tenders/d/<id>.json, `moves`) when the export has it, else from the
//              project record's linked tender history (linked_project.tenders[].corrigenda). A tender with neither keeps
//              only its first and current dates (the page then slides once, saying how many times it moved).
//   corridors  the fly-through: a camera path along the real alignment (the packages' published or approximate lines,
//              chained end to end, resampled and smoothed) and where each package sits on it (0..1)
//   nh         per NH number with project pages: the box around its drawn projects and their ids
//   roads      per state-roads list page: the box around its mapped lines and their ids
//   window     the highways hub's "Opening window": verified openings, scheduled dates in the next 12 months (NHAI's
//              target, never an opening), and works with no published date
//
// Tender records (0.8) and NHAI's own dates pass the evidence rule (DESIGN.md); verified openings are the `lead`
// that prepare-data already gated. Nothing here is a new claim: it is the same facts, arranged for motion.
import {existsSync, readFileSync, readdirSync, writeFileSync} from 'node:fs';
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
const meta = readOpt(join(DATA, 'meta.json'), {as_of: null});
const AS_OF = meta.as_of ?? new Date().toISOString().slice(0, 10);
const ids = new Set(readOpt(join(DATA, 'ids.json'), []));

// ------------------------------------------------------------------------------------------------ project views
const PDIR = join(DATA, 'projects');
const views = new Map();
for (const f of existsSync(PDIR) ? readdirSync(PDIR) : []) {
  if (!f.endsWith('.json')) continue;
  const v = readOpt(join(PDIR, f), null);
  if (v?.id) views.set(v.id, v);
}

// ------------------------------------------------------------------------------------------------ 1. deadline moves
const day = (s) => (s ? String(s).slice(0, 16) : null);
const moves = {};
let fromDetail = 0, fromLinked = 0;
for (const v of views.values()) {
  const rows = (v.tenders ?? []).filter((x) => x.tid && (x.ext ?? 0) > 0);
  if (!rows.length) continue;
  let linked = null;
  for (const row of rows) {
    // the tender's own detail file (written by the tender export; absent on exports without it)
    const det = readOpt(join(PUB, 'tenders', 'd', row.id + '.json'), null);
    let list = [];
    if (Array.isArray(det?.moves)) {
      list = det.moves
        .filter((m) => Array.isArray(m.bids_to) && m.bids_to[0] && m.bids_to[1] && m.bids_to[0] !== m.bids_to[1])
        .map((m) => [day(m.on), day(m.bids_to[0]), day(m.bids_to[1])]);
      if (list.length) fromDetail++;
    }
    if (!list.length) {
      linked ??= readOpt(join(PUB, 'projects', v.id + '.json'), null)?.linked_project?.tenders ?? [];
      const t = linked.find((x) => x.tender_id === row.tid);
      list = (t?.corrigenda ?? [])
        .filter((c) => c.old_due && c.new_due && c.old_due !== c.new_due)
        .map((c) => [day(c.published_at), day(c.old_due), day(c.new_due)]);
      if (list.length) fromLinked++;
    }
    list.sort((a, b) => String(a[0] ?? a[1]).localeCompare(String(b[0] ?? b[1])));
    if (list.length) moves[row.id] = list;
  }
}

// ------------------------------------------------------------------------------------------------ geometry helpers
const partsOf = (g) => (!g ? [] : g.type === 'LineString' ? [g.coordinates] : g.type === 'MultiLineString' ? g.coordinates : []);
const dist = (a, b) => {
  const kx = Math.cos((((a[1] + b[1]) / 2) * Math.PI) / 180) * 111.32;
  return Math.hypot((b[0] - a[0]) * kx, (b[1] - a[1]) * 110.57);
};
const lenOf = (l) => {
  let s = 0;
  for (let i = 1; i < l.length; i++) s += dist(l[i - 1], l[i]);
  return s;
};
/** a package's parts chained into one line where their ends meet (gaps under 3 km are bridged), longest first */
function chain(parts) {
  const ps = parts.filter((p) => p.length > 1).map((p) => p.slice());
  if (!ps.length) return [];
  ps.sort((a, b) => lenOf(b) - lenOf(a));
  let line = ps.shift();
  let grew = true;
  while (grew && ps.length) {
    grew = false;
    for (let i = 0; i < ps.length; i++) {
      const p = ps[i];
      const s = line[0], e = line[line.length - 1];
      const opts = [
        [dist(e, p[0]), () => line.concat(p)],
        [dist(e, p[p.length - 1]), () => line.concat(p.slice().reverse())],
        [dist(s, p[p.length - 1]), () => p.concat(line)],
        [dist(s, p[0]), () => p.slice().reverse().concat(line)],
      ].sort((a, b) => a[0] - b[0]);
      if (opts[0][0] < 3) {
        line = opts[0][1]();
        ps.splice(i, 1);
        grew = true;
        break;
      }
    }
  }
  return line;
}
function bboxOf(lines, into) {
  const b = into ?? [180, 90, -180, -90];
  for (const l of lines) for (const [x, y] of l) (b[0] = Math.min(b[0], x)), (b[1] = Math.min(b[1], y)), (b[2] = Math.max(b[2], x)), (b[3] = Math.max(b[3], y));
  return b;
}
const r4 = (n) => Math.round(n * 1e4) / 1e4;
const goodBox = (b) => b && b[0] <= b[2] && b[1] <= b[3];

// ------------------------------------------------------------------------------------------------ 2. corridor paths
function corridorPath(c) {
  const geo = new Map((c.map?.features ?? []).map((f) => [f.properties.id, f.geometry]));
  const pkgs = (c.groups ?? []).flatMap((g, gi) => g.packages.map((p) => ({...p, gi})));
  const nodes = [];
  for (const p of pkgs) {
    const g = geo.get(p.id);
    if (!g) continue;
    const line = chain(partsOf(g));
    if (line.length < 2) continue;
    const L = lenOf(line);
    // the point halfway along the line
    let acc = 0, mid = line[0];
    for (let i = 1; i < line.length; i++) {
      const d = dist(line[i - 1], line[i]);
      if (acc + d >= L / 2) {
        const f = d ? (L / 2 - acc) / d : 0;
        mid = [line[i - 1][0] + (line[i][0] - line[i - 1][0]) * f, line[i - 1][1] + (line[i][1] - line[i - 1][1]) * f];
        break;
      }
      acc += d;
    }
    nodes.push({id: p.id, p, line, mid, spur: p.chain === 'spur'});
  }
  if (nodes.length < 2) return null;
  const spine = nodes.filter((n) => !n.spur).length >= 2 ? nodes.filter((n) => !n.spur) : nodes;
  // principal axis of the spine's mid points: the corridor's general direction
  const mx = spine.reduce((s, n) => s + n.mid[0], 0) / spine.length, my = spine.reduce((s, n) => s + n.mid[1], 0) / spine.length;
  let sxx = 0, sxy = 0, syy = 0;
  for (const n of spine) {
    const dx = n.mid[0] - mx, dy = n.mid[1] - my;
    sxx += dx * dx;
    sxy += dx * dy;
    syy += dy * dy;
  }
  const ang = 0.5 * Math.atan2(2 * sxy, sxx - syy);
  const proj = (pt) => (pt[0] - mx) * Math.cos(ang) + (pt[1] - my) * Math.sin(ang);
  const ps = spine.map((n) => proj(n.mid));
  const lo = Math.min(...ps), hi = Math.max(...ps);
  // start where the corridor's own chainage starts (its first group's lowest km), when that package is at one end;
  // else at the nearer end of the axis
  const first = spine.filter((n) => n.p.gi === spine[0].p.gi && n.p.km?.[0] !== null && n.p.km?.[0] !== undefined).sort((a, b) => a.p.km[0] - b.p.km[0])[0];
  let start = first && (proj(first.mid) - lo) / (hi - lo || 1) < 0.2 ? first : first && (hi - proj(first.mid)) / (hi - lo || 1) < 0.2 ? first : null;
  if (!start) {
    const ref = first ? proj(first.mid) : lo;
    start = spine.reduce((a, n) => (Math.abs(proj(n.mid) - (ref - lo < hi - ref ? lo : hi)) < Math.abs(proj(a.mid) - (ref - lo < hi - ref ? lo : hi)) ? n : a), spine[0]);
  }
  // greedy nearest neighbour from the start, then 2-opt (the start fixed)
  const order = [start];
  const left = new Set(spine.filter((n) => n !== start));
  while (left.size) {
    const last = order[order.length - 1].mid;
    let best = null, bd = Infinity;
    for (const n of left) {
      const d = dist(last, n.mid);
      if (d < bd) (bd = d), (best = n);
    }
    order.push(best);
    left.delete(best);
  }
  for (let pass = 0, improved = true; improved && pass < 30; pass++) {
    improved = false;
    for (let i = 1; i < order.length - 1; i++)
      for (let k = i + 1; k < order.length; k++) {
        const a = order[i - 1].mid, b = order[i].mid, cc = order[k].mid, d = order[k + 1]?.mid;
        const before = dist(a, b) + (d ? dist(cc, d) : 0);
        const after = dist(a, cc) + (d ? dist(b, d) : 0);
        if (after < before - 0.5) {
          order.splice(i, k - i + 1, ...order.slice(i, k + 1).reverse());
          improved = true;
        }
      }
  }
  // the alignment: each package's line, turned to run in the direction of travel
  const pts = [];
  const at = new Map();
  for (const n of order) {
    let l = n.line;
    const prev = pts.length ? pts[pts.length - 1] : null;
    const next = order[order.indexOf(n) + 1]?.mid;
    if (prev ? dist(prev, l[l.length - 1]) < dist(prev, l[0]) : next && dist(next, l[0]) < dist(next, l[l.length - 1])) l = l.slice().reverse();
    at.set(n.id, pts.length);
    pts.push(...l);
  }
  // resample by distance and smooth (a calm camera); keep the index of each package's start
  const cum = [0];
  for (let i = 1; i < pts.length; i++) cum.push(cum[i - 1] + dist(pts[i - 1], pts[i]));
  const total = cum[cum.length - 1];
  if (!(total > 1)) return null;
  const N = Math.max(40, Math.min(220, Math.round(total / 3)));
  const samples = [];
  for (let k = 0, j = 0; k <= N; k++) {
    const s = (total * k) / N;
    while (j < cum.length - 2 && cum[j + 1] < s) j++;
    const f = cum[j + 1] > cum[j] ? (s - cum[j]) / (cum[j + 1] - cum[j]) : 0;
    samples.push([pts[j][0] + (pts[j + 1][0] - pts[j][0]) * f, pts[j][1] + (pts[j + 1][1] - pts[j][1]) * f]);
  }
  const W = Math.max(2, Math.round(N / 40));
  const path = samples.map((_, i) => {
    let x = 0, y = 0, w = 0;
    for (let k = -2 * W; k <= 2 * W; k++) {
      const q = samples[i + k];
      if (!q) continue;
      const g = Math.exp(-(k * k) / (2 * W * W));
      x += q[0] * g;
      y += q[1] * g;
      w += g;
    }
    return [r4(x / w), r4(y / w)];
  });
  const u = {};
  for (const n of order) u[n.id] = Math.round((cum[at.get(n.id)] / total) * 1e4) / 1e4;
  // spurs (and anything left off the spine): where their middle is nearest the path
  for (const n of nodes) {
    if (n.id in u) continue;
    let bi = 0, bd = Infinity;
    path.forEach((q, i) => {
      const d = dist(q, n.mid);
      if (d < bd) (bd = d), (bi = i);
    });
    u[n.id] = Math.round((bi / (path.length - 1)) * 1e4) / 1e4;
  }
  // packages with no line: beside their nearest drawn neighbour in the same group (by list order), never drawn
  for (const g of c.groups ?? []) {
    g.packages.forEach((p, i) => {
      if (p.id in u) return;
      let best = null;
      for (let d = 1; d < g.packages.length && !best; d++) best = [g.packages[i - d], g.packages[i + d]].find((q) => q && q.id in u && geo.has(q.id)) ?? null;
      u[p.id] = best ? Math.min(1, u[best.id] + 0.0001) : 1;
    });
  }
  return {path, km: Math.round(total), u};
}
const corridors = {};
const CDIR = join(DATA, 'corridors');
for (const f of existsSync(CDIR) ? readdirSync(CDIR) : []) {
  if (!f.endsWith('.json')) continue;
  const c = readOpt(join(CDIR, f), null);
  if (!c?.slug) continue;
  const r = corridorPath(c);
  if (r) corridors[c.slug] = r;
}

// ------------------------------------------------------------------------------------------------ 3. NH boxes
const browse = readOpt(join(DATA, 'browse.json'), {rows: [], nhs: [], states: []});
// one line per stretch on the national map (stretch_groups.py, contract 2.22): a record on a stretch drawn as another
// record (d/search.json, `under`) lights that record's line; every other record with a published route as before
const linesIds = new Set(readOpt(join(ROOT, 'public', 'd', 'lines.json'), {ids: []}).ids ?? []);
const underOf = new Map((readOpt(join(ROOT, 'public', 'd', 'search.json'), {projects: []}).projects ?? []).filter((p) => p[18]).map((p) => [p[0], p[18]]));
/** the id of the line drawn for a record: its own, or its stretch's */
const drawnAs = (id) => (underOf.has(id) && linesIds.has(underOf.get(id)) ? underOf.get(id) : id);
const nh = {};
for (const n of browse.nhs ?? []) {
  if (!n.n) continue;
  const rows = (browse.rows ?? []).filter((r) => r.nh?.includes(n.nh));
  const drawn = new Set();
  let box = null, records = 0;
  for (const r of rows) {
    const v = views.get(r.id);
    const as = drawnAs(r.id);
    if (!v?.bbox || v.geometry_basis !== 'route') continue;
    drawn.add(as);
    records++;
    const [w, s, e, nn] = v.bbox;
    box = bboxOf([[[w, s], [e, nn]]], box ?? undefined);
  }
  if (goodBox(box)) nh[n.slug] = {bbox: box.map(r4), ids: [...drawn], n: records};
}
// the same for each state's highway list page (/highways/<state>/): its drawn projects
const states = {};
for (const s of browse.states ?? []) {
  const rows = (browse.rows ?? []).filter((r) => r.st?.includes(s.name));
  const drawn = new Set();
  let box = null, records = 0;
  for (const r of rows) {
    const v = views.get(r.id);
    const as = drawnAs(r.id);
    if (v?.geometry_basis !== 'route' || !v.bbox) continue;
    drawn.add(as);
    records++;
    const [w, so, e, n] = v.bbox;
    box = bboxOf([[[w, so], [e, n]]], box ?? undefined);
  }
  states[s.slug] = {ids: [...drawn], n: records, bbox: goodBox(box) ? box.map(r4) : null};
}

// ------------------------------------------------------------------------------------------------ 4. state-road boxes
const roads = {};
const roadsData = readOpt(join(DATA, 'roads.json'), {rows: [], states: []});
const roadsMap = readOpt(join(ROOT, 'public', 'd', 'roads-map.json'), {lines: []});
const stateOf = new Map((roadsData.rows ?? []).map((r) => [r.id, r.st ?? null]));
for (const s of roadsData.states ?? []) {
  let box = null;
  const lids = [];
  for (const line of roadsMap.lines ?? []) {
    const [id, , , , , , , parts] = line;
    if ((stateOf.get(id) ?? null) !== (s.name ?? null)) continue;
    lids.push(id);
    box = bboxOf(parts.map((flat) => {
      const out = [];
      for (let k = 0; k < flat.length; k += 2) out.push([flat[k] / 1e4, flat[k + 1] / 1e4]);
      return out;
    }), box ?? undefined);
  }
  roads[s.slug] = {bbox: goodBox(box) ? box.map(r4) : null, ids: lids};
}

// ------------------------------------------------------------------------------------------------ 5. opening window
const addDays = (iso, n) => {
  const d = new Date(iso + 'T00:00:00Z');
  d.setUTCDate(d.getUTCDate() + n);
  return d.toISOString().slice(0, 10);
};
const horizon = addDays(AS_OF, 365);
const since = addDays(AS_OF, -730);
const opened = [], due = [], undated = [];
for (const v of views.values()) {
  if (!ids.has(v.id) || v.older || (v.canonical && v.canonical !== v.id)) continue;
  // a maintenance, safety or other contract opens no road and is never "being built" (contract 2.22)
  if (v.wc && v.wc !== 'construction') continue;
  const row = {id: v.id, t: v.title ?? v.name, tk: v.title_k ?? null, st: v.area?.state ?? v.states?.[0] ?? null, s: v.status};
  const L = v.lead;
  const sched = v.dates?.scheduled_completion?.date ?? null;
  if (L?.kind === 'opened' && L.first && L.first >= since) {
    const src = (L.src?.first ?? [])[0] ?? null;
    opened.push({...row, d: L.first, p: L.first_precision ?? 'day', trial: !!(L.trial && L.trial === L.first), late: L.delay, src: src ? {label: src.label, url: src.url ?? null, date: src.date ?? null} : null});
  } else if (v.status === 'uc_on_time' && sched && sched >= AS_OF && sched <= horizon) {
    const ref = v.sources?.[v.dates.scheduled_completion.source ?? ''] ?? null;
    due.push({...row, d: sched, src: ref ? {label: ref.label, url: ref.url ?? null, date: ref.as_of ?? null} : null, pct: v.progress?.physical_pct ?? null});
  } else if (['uc_on_time', 'uc_late', 'awarded', 'approved'].includes(v.status) && !sched && !L && !v.pkg_parent) {
    undated.push(row);
  }
}
opened.sort((a, b) => b.d.localeCompare(a.d) || a.t.localeCompare(b.t));
due.sort((a, b) => a.d.localeCompare(b.d) || a.t.localeCompare(b.t));
const RANK = {uc_on_time: 0, uc_late: 0, awarded: 1, approved: 2};
undated.sort((a, b) => RANK[a.s] - RANK[b.s] || a.t.localeCompare(b.t));
const window = {as_of: AS_OF, horizon, since, opened, due, undated};

writeFileSync(join(DATA, 'w2p.json'), JSON.stringify({as_of: AS_OF, moves, corridors, nh, states, roads, window}));
console.log(
  `w2p: deadline moves for ${Object.keys(moves).length} tenders (${fromDetail} from tender detail files, ${fromLinked} from project records); ` +
    `${Object.keys(corridors).length} corridor paths; ${Object.keys(nh).length} NH boxes; ${Object.keys(roads).length} state-road areas; ` +
    `opening window: ${opened.length} opened, ${due.length} due by ${horizon}, ${undated.length} with no date`,
);
