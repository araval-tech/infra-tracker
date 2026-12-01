// After prepare-state-roads, before prepare-seo: the agency and builder pages (contract 2.21; the backend's
// public/data/agencies/index.json and builders/index.json). Reads only; writes build files, never the backend export.
//
//   .data/agencies.json   every agency page's row (its records, lateness, cancelled contracts, tenders, NHAI's lists,
//                         NHIDCL's register) with each linked record's page and short title, and the builders with a
//                         page that hold its contracts; MoRTH's older records as a note
//   .data/builders.json   every builder page's row with its contracts (each linked record's page and short title), the
//                         held-back counts (aggregate only), and project id -> builder slugs for the project pages
//
// The app's own name rule (src/lib/names.ts companyName) is a second line of defence: a builder whose name, or any
// spelling it lists, does not read as a company here is dropped with a warning. An older export without these files
// writes empty ones, and the pages are simply not built.
import {existsSync, readFileSync, writeFileSync} from 'node:fs';
import {join, dirname} from 'node:path';
import {fileURLToPath} from 'node:url';
import {companyName} from '../src/lib/names.ts';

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
const meta = readOpt(join(DATA, 'meta.json'), {preview: false, as_of: null});
const pages = readOpt(join(DATA, 'pages.json'), {p: [], c: [], m: [], mc: [], r: [], t: []});
const browse = readOpt(join(DATA, 'browse.json'), {rows: []});
const roads = readOpt(join(DATA, 'roads.json'), {rows: []});
const metro = readOpt(join(DATA, 'metro.json'), {lines: []});
const rail = readOpt(join(DATA, 'rail.json'), {rows: []});
const A = readOpt(join(PUB, 'agencies', 'index.json'), null);
const B = readOpt(join(PUB, 'builders', 'index.json'), null);

// a linked record: its page (only when this build has it) and the short title the lists use
const P = new Set(pages.p), M = new Set(pages.m), R = new Set(pages.r);
const S = new Set(roads.rows.map((r) => r.id));
const bt = new Map(browse.rows.map((r) => [r.id, r]));
const rt = new Map(roads.rows.map((r) => [r.id, r]));
const mt = new Map((metro.lines ?? []).map((l) => [l.id, l]));
const rlt = new Map((rail.rows ?? []).map((r) => [r.id, r]));
function link(page, id) {
  if (!id) return null;
  if (page === 'p' && P.has(id)) return {href: `/p/${id}/`, t: bt.get(id)?.t ?? null, tk: bt.get(id)?.tk ?? null};
  if (page === 's' && S.has(id)) return {href: `/s/${id}/`, t: rt.get(id)?.n ?? null};
  if (page === 'm' && M.has(id)) return {href: `/m/${id}/`, t: mt.get(id)?.name ?? null};
  if (page === 'r' && R.has(id)) return {href: `/r/${id}/`, t: rlt.get(id)?.name ?? null};
  return null;
}

let dropped = 0;
const builders = [];
const byProject = {};
if (B) {
  for (const r of B.rows ?? []) {
    if (!companyName(r.name)) {
      dropped++;
      console.warn(`prepare-firms: builder ${r.slug} left out: its name does not read as a company here`);
      continue;
    }
    // a spelling that does not read as a company here is not shown (the builder still is)
    const keep = (vs) => (vs ?? []).filter((v) => companyName(v) || (console.warn(`prepare-firms: ${r.slug}: spelling "${v}" not shown`), false));
    builders.push({...r, also_written: keep(r.also_written), project_companies: keep(r.project_companies)});
  }
  // a preview build shows a handful only (scripts/prepare-data.mjs --preview)
  if (meta.preview) builders.splice(4);
  const have = new Set(builders.map((r) => r.slug));
  for (const r of builders) {
    r.items = r.items.map((i) => ({...i, link: link(i.page, i.id), partners: (i.partners ?? []).filter((s) => have.has(s))}));
    for (const i of r.items) if (i.link && i.page === 'p') (byProject[i.id] ??= []).includes(r.slug) || byProject[i.id].push(r.slug);
  }
}
const names = Object.fromEntries(builders.map((r) => [r.slug, r.name]));

// ---- one definition of "being built" and "late" (src/lib/status.ts isBuilding / isLate): an agency whose records
// are exactly the highway records the home page and the hubs count (NHAI: every NHAI record is a highway view) takes its
// status figures from those rows, so its late figure is the home page's; the views have applied the verified openings,
// the 99-100% "work done" rule, the re-awards and the construction-only rule (contract 2.22). Other agencies keep the
// backend's figures (their records are not all highway views: NHIDCL's register, state bodies' packages).
const UC = new Set(['uc_late', 'uc_on_time']);
const OTHER = new Set(['m', 's', 'o']);
const VIEW_BUCKET = {uc_late: 'building', uc_on_time: 'building', open_pending: 'open', opened: 'open', completed: 'done', work_done: 'done', awarded: 'not_started', reawarded: 'not_started', approved: 'planned', terminated: 'cancelled', unknown: 'unknown'};
const LATE_BINS = [['on_time', 0], ['lt_6m', 1], ['m6_12', 183], ['y1_2', 366], ['y2_5', 731], ['gt_5y', 1826]]; // agencies_export.LATE_BINS
// prepare-data.mjs's statuses (this runs before prepare-seo writes the browse rows): {id, s, ld, w, o}
const hwStatus = (readOpt(join(DATA, 'hw-status.json'), {rows: []}).rows ?? []).map(([id, s, ld, w, o]) => ({id, s, ld, w: w || undefined, o}));
const minCost = new Map((readOpt(join(PUB, 'projects.min.json'), {rows: []}).rows ?? []).map((r) => [r.id, r.cost_cr ?? null]));
function fromViews(a) {
  const keys = (a.match ?? []).map((k) => k.toLowerCase() + '-');
  if (!keys.length || a.kind !== 'road') return null;
  const rows = hwStatus.filter((r) => keys.some((k) => r.id.startsWith(k)) && !r.o);
  if (!rows.length || rows.length !== a.records) return null; // not the same records: keep the backend's figures
  const by = {};
  for (const r of rows) {
    const b = UC.has(r.s) && r.w && OTHER.has(r.w) ? 'other_work' : VIEW_BUCKET[r.s] ?? 'unknown';
    by[b] = (by[b] ?? 0) + 1;
  }
  const built = rows.filter((r) => UC.has(r.s) && !(r.w && OTHER.has(r.w)));
  const late = built.filter((r) => r.s === 'uc_late');
  const days = late.map((r) => r.ld ?? 0).sort((x, y) => x - y);
  const median = days.length ? (days.length % 2 ? days[(days.length - 1) / 2] : Math.round((days[days.length / 2 - 1] + days[days.length / 2]) / 2)) : null;
  const bins = Object.fromEntries(LATE_BINS.map(([k]) => [k, 0]));
  bins.on_time = built.length - late.length;
  for (const d of days) {
    const k = [...LATE_BINS].reverse().find(([key, min]) => key !== 'on_time' && d >= min)?.[0] ?? 'lt_6m';
    bins[k]++;
  }
  const costs = built.map((r) => minCost.get(r.id)).filter((x) => x);
  const lateIds = new Set(late.map((r) => r.id));
  return {
    by_status: by,
    late: {late: late.length, of: built.length, median_days: median, over_a_year: days.filter((d) => d >= 365).length, bins, basis: 'views'},
    cost: a.cost?.cr === null ? a.cost : {cr: Math.round(costs.reduce((x, y) => x + y, 0) * 100) / 100 || null, n: costs.length, of: built.length},
    late_list: (a.late_list ?? []).filter((x) => lateIds.has(x.id)),
  };
}

const agencies = [];
if (A) {
  // the builders with a page that hold each agency's works contracts, most contracts first
  const held = new Map();
  for (const r of builders) for (const a of r.agencies ?? []) held.set(a.key, [...(held.get(a.key) ?? []), {slug: r.slug, name: r.name, n: a.n}]);
  for (const a0 of A.rows ?? []) {
    const v = fromViews(a0);
    const a = v ? {...a0, ...v} : a0;
    if (v) console.log(`prepare-firms: ${a.slug} counted from the highway views: ${a.late.late} of ${a.late.of} being built late (backend ${a0.late.late} of ${a0.late.of})`);
    agencies.push({
      ...a,
      terminated: a.terminated.map((x) => ({...x, link: link(x.page, x.id)})),
      late_list: a.late_list.map((x) => ({...x, link: link(x.page, x.id)})),
      lines: a.lines.map((x) => ({...x, link: link('m', x.id)})),
      builders: (held.get(a.slug) ?? []).sort((x, y) => y.n - x.n || x.name.localeCompare(y.name)),
    });
  }
  if (meta.preview) agencies.splice(3);
}

writeFileSync(
  join(DATA, 'agencies.json'),
  JSON.stringify({as_of: A?.today ?? meta.as_of ?? '', older: A?.older ?? {}, rows: agencies}),
);
writeFileSync(
  join(DATA, 'builders.json'),
  JSON.stringify({
    as_of: B?.today ?? meta.as_of ?? '',
    settings: B?.settings ?? {min_contracts: 3, builder_lateness: false, person_named_registered: false},
    totals: B?.totals ?? {contracts: 0, builders: 0, all_contracts: 0},
    held_back: B?.held_back ?? {firms: {}, contracts: {}, left_out: {}},
    sources: B?.sources ?? {},
    rows: builders,
    by_project: byProject,
    names,
  }),
);
console.log(`prepare-firms: ${agencies.length} agency pages, ${builders.length} builder pages${dropped ? `, ${dropped} builders left out by the name check` : ''}`);

// the living map's hub, list and directory pages (wave 2): the state directory's India map and the change receipts
await import('./prepare-hubs.mjs');
