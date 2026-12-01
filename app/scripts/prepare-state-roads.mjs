// After prepare-data, before prepare-seo: state highways and city road projects (contract 2.15; the backend's
// public/data/sh, cr and state-city). Reads only; writes build files, never the backend export.
//
//   .data/roads.json          every record as one compact row, the states and cities that get a static list page
//                             (/highways/state-roads/<state>/), totals for the hub page
//   .data/roads/<id>.json     one record's card as exported, plus its line (when one is mapped) and the data date
//   public/d/roads.json       the rows again for the searchable list in the browser
//   public/d/roads-map.json   the mapped lines for the home map's "State & city roads" filter (loaded only when on)
//
// Every field is read defensively: the backend adds records and fields over time, and an older export has neither
// folder (then this writes empty files and the pages are simply not built).
import {existsSync, mkdirSync, readFileSync, readdirSync, rmSync, writeFileSync} from 'node:fs';
import {join, dirname} from 'node:path';
import {fileURLToPath} from 'node:url';
import {bm} from './prepare-extra.mjs';
import {msView} from './prepare-views.mjs';

const ROOT = join(dirname(fileURLToPath(import.meta.url)), '..');
const DATA = join(ROOT, '.data');
const PUB = join(ROOT, 'public', 'data');
const D = join(ROOT, 'public', 'd');
const readOpt = (p, d) => {
  try {
    return existsSync(p) ? JSON.parse(readFileSync(p, 'utf8')) : d;
  } catch {
    return d;
  }
};
const slugify = (s) =>
  String(s ?? '')
    .normalize('NFKD')
    .replace(/[̀-ͯ]/g, '')
    .toLowerCase()
    .replace(/&/g, ' and ')
    .replace(/[^a-z0-9]+/g, '-')
    .replace(/^-+|-+$/g, '');

const meta = readOpt(join(DATA, 'meta.json'), {preview: false, as_of: null});
const LAYERS = [
  ['sh', 'state_highway'],
  ['cr', 'city_road'],
];
/** a preview build keeps a handful of records of each layer */
const PREVIEW_KEEP = 12;
const SAFE_ID = /^[a-z0-9][a-z0-9._-]*$/;

const bboxOf = (g) => {
  const pts = (g.type === 'LineString' ? [g.coordinates] : g.coordinates).flat();
  const xs = pts.map((p) => p[0]), ys = pts.map((p) => p[1]);
  return pts.length ? [Math.min(...xs), Math.min(...ys), Math.max(...xs), Math.max(...ys)] : null;
};

// The card as the page reads it: every sentence the backend wrote is a field {key, params, args?, count?, text} the page
// renders with t.msg in its reader's language. A field whose text is another sentence than its key makes takes the
// structure of `text_i18n`; a string the page shows gets its `<name>_i18n` sibling ({text} when it has none).
const isField = (o) => !!o && typeof o === 'object' && !Array.isArray(o) && typeof o.key === 'string' && typeof o.text === 'string' && o.params && typeof o.params === 'object';
function resolve(o) {
  if (Array.isArray(o)) return o.map(resolve);
  if (!o || typeof o !== 'object') return o;
  const out = {};
  for (const [k, v] of Object.entries(o)) out[k] = resolve(v);
  if (isField(o) && isField(o.text_i18n)) {
    const f = bm(o);
    delete out.args;
    delete out.count;
    Object.assign(out, f);
  }
  return out;
}
function cardView(card) {
  const c = resolve(card);
  const st = card.status, dq = card.data_quality, gi = card.geometry_info, wh = card.plain?.where;
  if (st) c.status = {...c.status, label: bm(st.label, st.label_i18n), label_long: bm(st.label_long, st.label_long_i18n), late_text: bm(st.late_text, st.late_text_i18n)};
  if (dq) c.data_quality = {...c.data_quality, headline: bm(dq.headline, dq.headline_i18n)};
  if (gi) c.geometry_info = {...c.geometry_info, text: bm(gi.text, gi.text_i18n), note: bm(gi.note, gi.note_i18n), attribution: bm(gi.attribution, gi.attribution_i18n)};
  if (wh && c.plain?.where) c.plain.where = {...c.plain.where, constituencies_text: bm(wh.constituencies_text, wh.constituencies_text_i18n)};
  if (Array.isArray(card.events)) c.events = card.events.map((e, i) => ({...c.events[i], title: bm(e.title, e.title_i18n)}));
  if (Array.isArray(card.cost_lineage)) c.cost_lineage = card.cost_lineage.map((x, i) => ({...c.cost_lineage[i], label: bm(x.label, x.label_i18n)}));
  c.milestones = msView(card.milestones);
  return c;
}

rmSync(join(DATA, 'roads'), {recursive: true, force: true});
mkdirSync(join(DATA, 'roads'), {recursive: true});
mkdirSync(D, {recursive: true});

const rows = [];
const features = [];
const attribution = new Set();
let asOf = null;
let skipped = 0;
for (const [key, layer] of LAYERS) {
  const index = readOpt(join(PUB, key, 'index.json'), null);
  const min = readOpt(join(PUB, key, 'projects.min.json'), null);
  if (!min?.rows?.length) continue;
  const today = index?.today ?? index?.freshness?.last_snapshot_date ?? meta.as_of;
  if (today && (!asOf || today > asOf)) asOf = today;
  const geo = readOpt(join(PUB, 'geo', key === 'sh' ? 'state_highways.geojson' : 'city_roads.geojson'), {features: []});
  for (const a of [].concat(geo.attribution ?? [])) attribution.add(a);
  const lineOf = new Map((geo.features ?? []).filter((f) => f?.properties?.id && f.geometry).map((f) => [f.properties.id, f]));
  const cards = new Map();
  const cardDir = join(PUB, key, 'cards');
  for (const f of existsSync(cardDir) ? readdirSync(cardDir) : []) for (const c of readOpt(join(cardDir, f), {cards: []}).cards ?? []) if (c?.id) cards.set(c.id, c);
  let kept = 0;
  for (const r of min.rows) {
    const card = cards.get(r.id);
    // a row with no card has nothing a page could show with its source: leave it out rather than invent a page
    if (!r?.id || !SAFE_ID.test(r.id) || !card) {
      skipped++;
      continue;
    }
    if (meta.preview && kept >= PREVIEW_KEEP) continue;
    kept++;
    const line = lineOf.get(r.id) ?? null;
    const st = card.status ?? {};
    const usd = r.lender_usd_m ?? null;
    const row = {
      id: r.id,
      n: card.name ?? r.name ?? r.id,
      l: key,
      k: r.kind ?? card.kind ?? 'work',
      s: st.key ?? r.status ?? 'not_published',
      sl: st.label ?? r.status_label ?? null,
      late: r.late_by_days > 0 || st.late === true ? 1 : 0,
      ld: r.late_by_days > 0 ? r.late_by_days : null,
      st: r.state ?? card.plain?.where?.state ?? null,
      sts: r.states?.length ? r.states : r.state ? [r.state] : [],
      ci: r.city ?? null,
      di: r.districts ?? [],
      ag: card.agency_label ?? r.agency_label ?? r.agency ?? null,
      km: typeof r.length_km === 'number' ? r.length_km : null,
      cr: typeof r.cost_cr === 'number' ? r.cost_cr : null,
      // US$ figures stay US$: never converted, never added to rupees
      usd: usd && typeof (usd.total_project_cost ?? usd.loan) === 'number' ? {m: usd.total_project_cost ?? usd.loan, w: usd.total_project_cost != null ? 'total' : 'loan'} : null,
      sh: r.sh_numbers ?? [],
      str: r.structure ?? null,
      due: r.scheduled_completion ?? null,
      done: r.completed ?? null,
      t: typeof r.tenders === 'number' ? r.tenders : (card.tenders ?? []).length,
      r: line ? (line.properties.approximate === false ? 'exact' : 'approx') : null,
      p: r.parent ?? card.parent?.id ?? null,
    };
    rows.push(row);
    writeFileSync(join(DATA, 'roads', r.id + '.json'), JSON.stringify({...cardView(card), layer_key: key, as_of: today, row, bbox: Array.isArray(r.bbox) && r.bbox.length === 4 && r.bbox.every((x) => typeof x === 'number') ? r.bbox : line ? bboxOf(line.geometry) : null, lon: r.lon ?? null, lat: r.lat ?? null, geometry: line?.geometry ?? null, geo_method: line?.properties?.method ?? card.geometry_info?.method ?? null}));
    if (line) {
      const parts = (line.geometry.type === 'LineString' ? [line.geometry.coordinates] : line.geometry.coordinates).map((pts) => pts.flatMap(([x, y]) => [Math.round(x * 1e4), Math.round(y * 1e4)]));
      features.push([r.id, row.n.length > 90 ? row.n.slice(0, 88) + '…' : row.n, key, row.s, row.sl, row.late, line.properties.approximate === false ? 0 : 1, parts]);
    }
  }
}

const ids = new Set(rows.map((r) => r.id));
for (const r of rows) if (r.p && !ids.has(r.p)) r.p = null;

const stateMap = new Map();
for (const r of rows) {
  const s = r.st ?? '';
  const e = stateMap.get(s) ?? {name: s || null, slug: s ? slugify(s) : 'other', n: 0, sh: 0, cr: 0, cities: new Set()};
  e.n++;
  e[r.l]++;
  if (r.ci) e.cities.add(r.ci);
  stateMap.set(s, e);
}
const states = [...stateMap.values()].map((e) => ({...e, cities: [...e.cities].sort()})).sort((a, b) => (a.name === null ? 1 : b.name === null ? -1 : a.name.localeCompare(b.name)));
const count = (f) => rows.filter(f).length;
const out = {
  as_of: asOf ?? meta.as_of,
  total: rows.length,
  sh: count((r) => r.l === 'sh'),
  cr: count((r) => r.l === 'cr'),
  building: count((r) => r.s === 'under_construction'),
  late: count((r) => r.late),
  done: count((r) => r.s === 'completed'),
  mapped: features.length,
  rows,
  states,
};
writeFileSync(join(DATA, 'roads.json'), JSON.stringify(out));
writeFileSync(join(D, 'roads.json'), JSON.stringify({as_of: out.as_of, rows}));
writeFileSync(join(D, 'roads-map.json'), JSON.stringify({attribution: [...attribution], lines: features}));
console.log(`prepare-state-roads: ${rows.length} records (${out.sh} state highway, ${out.cr} city road), ${states.length} state lists, ${features.length} mapped lines${skipped ? `, ${skipped} rows without a card left out` : ''}`);
