// The living map's data (docs/redesign/navigation.md, motion.md): public/d/shell.json and public/d/india-mask.json.
// Runs after prepare-data.mjs (it reads d/lines.json, .data/ and the per-project files) and adds two files to the
// export.
//
// shell.json, aligned with d/lines.json's `ids`:
//   start  the day the work started: NHAI's appointed date, else the contract (LoA) date (day number, -1 = neither)
//   due    the scheduled completion date in NHAI's list (day number, -1 = none). It may be the original date, before
//          extensions: the time machine calls it "scheduled (NHAI)"
//   pct    NHAI's work-done share ×10, only while work is under way (being built, work done awaiting sign-off), else -1
//   hl     the home headline's own records (prepare-data.mjs, .data/headline-due.json): [scheduled day, late today]
//   cor    corridor pages: [w, s, e, n, line indices of its drawn packages] (the in-page panel frames and lights them)
// india-mask.json: the world minus the Survey of India outline, so relief outside India is dimmed (high tier only).
// Nothing here is shown as a fact on its own: dates feed the replay, which is labelled with what they are.
import {existsSync, readFileSync, writeFileSync, readdirSync} from 'node:fs';
import {join, dirname} from 'node:path';
import {fileURLToPath} from 'node:url';

const ROOT = join(dirname(fileURLToPath(import.meta.url)), '..');
const DATA = join(ROOT, '.data');
const PUB = join(ROOT, 'public', 'data');
const D = join(ROOT, 'public', 'd');
const readJson = (p) => JSON.parse(readFileSync(p, 'utf8'));
const readOpt = (p, d) => (existsSync(p) ? readJson(p) : d);
const DAY = 86400000;
const dayOf = (iso) => {
  if (!iso || typeof iso !== 'string') return -1;
  const m = /^(\d{4})-(\d{2})-(\d{2})/.exec(iso);
  return m ? Math.floor(Date.UTC(+m[1], +m[2] - 1, +m[3]) / DAY) : -1;
};
/** '14-10-2024' (NHAI's raw format) -> '2024-10-14' */
const dmy = (s) => {
  const m = /^(\d{1,2})-(\d{1,2})-(\d{4})$/.exec(String(s ?? '').trim());
  return m ? `${m[3]}-${m[2].padStart(2, '0')}-${m[1].padStart(2, '0')}` : null;
};

const lines = readOpt(join(D, 'lines.json'), null);
if (!lines) {
  console.log('prepare-shell: no d/lines.json, nothing to do');
  process.exit(0);
}
const meta = readOpt(join(DATA, 'meta.json'), {});
const asOf = lines.as_of ?? meta.as_of ?? new Date().toISOString().slice(0, 10);
const rows = new Map((readOpt(join(PUB, 'projects.min.json'), {rows: []}).rows ?? []).map((r) => [r.id, r]));
const UNDER_WAY = new Set([0, 1, 8]); // uc_late, uc_on_time, work_done (src/lib/status.ts)

const start = [], due = [], pct = [];
let fromView = 0, fromRaw = 0, none = 0;
for (let i = 0; i < lines.ids.length; i++) {
  const id = lines.ids[i];
  const view = readOpt(join(DATA, 'projects', id + '.json'), null);
  let s = view?.dates?.appointed?.date ?? view?.dates?.loa?.date ?? null;
  let d = view?.dates?.scheduled_completion?.date ?? null;
  if (s) fromView++;
  else {
    // no page of its own: NHAI's raw record (the per-project file the page would be built from)
    const raw = readOpt(join(PUB, 'projects', id + '.json'), null)?.raw ?? null;
    s = dmy(raw?.adv_appointed_date) ?? dmy(raw?.loa_date);
    if (s) fromRaw++;
    else none++;
    d ??= dmy(raw?.adv_scheduled_completion_date);
  }
  const row = rows.get(id);
  d ??= row?.scheduled_completion ?? null;
  start.push(dayOf(s));
  due.push(dayOf(d));
  const p = row?.progress_pct;
  pct.push(UNDER_WAY.has(lines.s[i]) && typeof p === 'number' && p >= 0 ? Math.round(Math.min(100, p) * 10) : -1);
}

// the headline's own set, so the replay's count meets the home page's number at today
const hlRows = readOpt(join(DATA, 'headline-due.json'), []);
const hlDue = hlRows.map(([d, late]) => [dayOf(d), late]).sort((a, b) => a[0] - b[0]);
const hl = {late: hlRows.filter((r) => r[1]).length, total: hlRows.length, due: hlDue};
const summary = readOpt(join(DATA, 'summary.json'), null);
if (summary && (summary.uc_late !== hl.late || summary.uc_total !== hl.total))
  console.warn(`prepare-shell: headline set ${hl.late}/${hl.total} differs from the summary's ${summary.uc_late}/${summary.uc_total}`);

// the replay runs from the earliest start to the latest scheduled date of the work being built (whole years). Done
// records can carry far later dates (2048–51 on 30-Nov-2026: completed BOT packages, likely concession ends); they
// change nothing in the replay after today, so they do not stretch it.
const starts = start.filter((x) => x >= 0).sort((a, b) => a - b);
const dues = [...due.filter((x, i) => x >= 0 && UNDER_WAY.has(lines.s[i])), ...hlDue.map((r) => r[0]).filter((x) => x >= 0)].sort((a, b) => a - b);
const skipped = due.filter((x, i) => x >= 0 && !UNDER_WAY.has(lines.s[i]) && x > (dues[dues.length - 1] ?? Infinity)).length;
const yearStart = (d) => Math.floor(Date.UTC(new Date(d * DAY).getUTCFullYear(), 0, 1) / DAY);
const yearEnd = (d) => Math.floor(Date.UTC(new Date(d * DAY).getUTCFullYear(), 11, 31) / DAY);
const range = starts.length && dues.length ? [yearStart(starts[0]), yearEnd(dues[dues.length - 1])] : null;

// corridors: the box and the drawn packages, for the in-page panel's camera and highlight
const idx = new Map(lines.ids.map((id, i) => [id, i]));
const cor = {};
for (const c of readOpt(join(DATA, 'corridors.json'), [])) {
  const v = readOpt(join(DATA, 'corridors', c.slug + '.json'), null);
  if (!v) continue;
  const ids = [...(v.groups ?? []).flatMap((g) => g.packages ?? []), ...(v.off_map ?? [])].map((p) => idx.get(p.id)).filter((x) => x !== undefined);
  const b = Array.isArray(v.bbox) && v.bbox.length === 4 ? v.bbox.map((x) => Math.round(x * 1000) / 1000) : null;
  if (b || ids.length) cor[c.slug] = [...(b ?? [0, 0, 0, 0]), [...new Set(ids)]];
}

writeFileSync(join(D, 'shell.json'), JSON.stringify({as_of: asOf, today: dayOf(asOf), range, start, due, pct, hl, cor}));

// ---- the mask: the world minus India (the SoI land layer), for the relief on the high tier
const lo = readOpt(join(ROOT, 'public', 'geo', 'india-lo.geojson'), null);
let maskInfo = 'no india-lo.geojson';
if (lo) {
  const land = lo.features.find((f) => f.properties?.layer === 'land');
  const polys = land?.geometry?.type === 'MultiPolygon' ? land.geometry.coordinates : land?.geometry?.type === 'Polygon' ? [land.geometry.coordinates] : [];
  const dp = (pts, tol) => {
    if (pts.length < 4) return pts;
    const keep = new Uint8Array(pts.length);
    keep[0] = keep[pts.length - 1] = 1;
    const stack = [[0, pts.length - 1]];
    while (stack.length) {
      const [i, j] = stack.pop();
      const [ax, ay] = pts[i], [bx, by] = pts[j];
      const dx = bx - ax, dy = by - ay, L = dx * dx + dy * dy;
      let best = -1, bi = -1;
      for (let k = i + 1; k < j; k++) {
        const [px, py] = pts[k];
        const t = L ? Math.max(0, Math.min(1, ((px - ax) * dx + (py - ay) * dy) / L)) : 0;
        const d = (px - ax - t * dx) ** 2 + (py - ay - t * dy) ** 2;
        if (d > best) (best = d), (bi = k);
      }
      if (best > tol * tol) {
        keep[bi] = 1;
        stack.push([i, bi], [bi, j]);
      }
    }
    return pts.filter((_, k) => keep[k]).map(([x, y]) => [Math.round(x * 1000) / 1000, Math.round(y * 1000) / 1000]);
  };
  const holes = [];
  for (const poly of polys) {
    const ring = dp(poly[0], 0.01);
    if (ring.length >= 4) holes.push(ring.reverse());
  }
  // the outer ring, densified so it stays a ring on the globe
  const outer = [];
  for (let x = -180; x <= 180; x += 10) outer.push([x, -85]);
  for (let y = -85; y <= 85; y += 10) outer.push([180, y]);
  for (let x = 180; x >= -180; x -= 10) outer.push([x, 85]);
  for (let y = 85; y >= -85; y -= 10) outer.push([-180, y]);
  outer.push([-180, -85]);
  writeFileSync(join(D, 'india-mask.json'), JSON.stringify({type: 'Feature', properties: {}, geometry: {type: 'Polygon', coordinates: [outer, ...holes]}}));
  maskInfo = `india-mask.json ${holes.length} rings`;
}
const kb = (f) => (readFileSync(join(D, f)).length / 1024).toFixed(0) + ' KB';
console.log(
  `prepare-shell: ${lines.ids.length} drawn records: start date from the page ${fromView}, from NHAI's raw record ${fromRaw}, none ${none}; ` +
    `replay ${range ? new Date(range[0] * DAY).toISOString().slice(0, 10) + ' to ' + new Date(range[1] * DAY).toISOString().slice(0, 10) : 'n/a'}; ` +
    `(${skipped} later dates of done records left out); headline ${hl.late}/${hl.total}; ${Object.keys(cor).length} corridors; shell.json ${kb('shell.json')}, ${maskInfo}`,
);
