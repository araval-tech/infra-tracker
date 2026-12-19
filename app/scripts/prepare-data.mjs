// Turns the backend export (public/data/, if its DATA_CONTRACT.md is there) or app/fixtures/ into the app's view
// model: .data/ (read at build time by the pages) and public/d/ (fetched by the browser, lazily).
//   node scripts/prepare-data.mjs            full build: every project gets a page
//   node scripts/prepare-data.mjs --preview  seed + ~20 representative projects get pages (≤ 200 files total)
import {existsSync, mkdirSync, readFileSync, rmSync, writeFileSync, readdirSync} from 'node:fs';
import {createHash} from 'node:crypto';
import {dirname, join} from 'node:path';
import {fileURLToPath} from 'node:url';
import {daysBetween, addDays} from '../src/lib/format.ts';
import {STATUS_KEYS, CUES, statusFromNhai, modeKey} from '../src/lib/status.ts';
import {companyName, nameWithheld, WITHHELD} from '../src/lib/names.ts';
import {createExtra, bm} from './prepare-extra.mjs';
import {buildCorridors, buildMetro, buildRail, corridorSlug, humanTitle, msView, rosterView, pictureOf} from './prepare-views.mjs';
import {officialOrCurated, pickCompletion, pickReportedStatus, reportTarget} from './lead-rules.mjs';

const ROOT = join(dirname(fileURLToPath(import.meta.url)), '..');
const PREVIEW = process.argv.includes('--preview');
let SEED_ID = 'jagtial-karimnagar-nh563';
const SEED_UPC = 'N/05032/01001/TS';
const DATA_OUT = join(ROOT, '.data');
const PUB_OUT = join(ROOT, 'public', 'd');
const CHANGES_MAX = 400; // rows on /changes/ (one page, no extra files): about 120 days of changes fit
const DROP_PROJECT = ['aliases', 'primary_patterns', 'secondary_patterns', 'conflict_terms', 'unique_tokens', 'ref_prefixes', 'queries', 'notes'];

const readJson = (p) => JSON.parse(readFileSync(p, 'utf8'));
const hash = (s) => createHash('sha256').update(s).digest('hex').slice(0, 10);
const round = (v, k = 1e4) => Math.round(v * k) / k;
// Search places for a record's NH numbers (contract 2.11, backend nh.py): the published field's numbers normalised
// ("NH-1" / "01" / "1" are one place, "NH 1"), the numbers its own name gives that the field lacks, and old numbers
// as "NH 1 (old)" (Jalandhar–Amritsar "of NH-1", now filed as NH-3). Older exports: the raw field, split on commas.
function nhPlaces(f) {
  if (!f || !Array.isArray(f.nh_numbers)) return null;
  const label = (n) => (/^NE\d/.test(n) ? 'NE-' + n.slice(2) : 'NH ' + n);
  const out = f.nh_numbers.map(label);
  for (const x of f.nh_from_name ?? []) out.push(label(x.nh) + (x.old ? ' (old)' : ''));
  for (const x of f.nh_from_report ?? []) out.push(label(x.nh)); // MoSPI's Flash Report, for a record that gives none
  return [...new Set(out)];
}
// The NH numbers a page shows: the agency's own field, else the number MoSPI's Flash Report gives a record that
// publishes none (contract 2.30, facts.nh_from_report; the page says where it comes from, flag `note`).
function nhShown(f) {
  const own = String(f?.nh ?? '').split(',').map((x) => x.trim()).filter(Boolean);
  return own.length ? own : (f?.nh_from_report ?? []).map((x) => x.nh);
}
const slug = (s) =>
  s
    .normalize('NFKD')
    .replace(/[̀-ͯ]/g, '')
    .toLowerCase()
    .replace(/&/g, ' and ')
    .replace(/[^a-z0-9]+/g, '-')
    .replace(/^-+|-+$/g, '')
    .slice(0, 56)
    .replace(/-+$/, '');

// ---------------------------------------------------------------- source
function loadFixtures() {
  const nhai = readJson(join(ROOT, 'fixtures', 'nhai-projects.json'));
  const pcs = readJson(join(ROOT, 'fixtures', 'source', 'parliament-centroids.json'));
  const rich = new Map();
  const richDir = join(ROOT, 'fixtures', 'rich');
  for (const f of readdirSync(richDir)) if (f.endsWith('.json')) rich.set(f.replace(/\.json$/, ''), readJson(join(richDir, f)));
  return {
    mode: 'fixture',
    as_of: nhai.as_of,
    nhaiSource: nhai.source,
    rows: nhai.rows,
    places: pcs.places,
    placesSource: pcs.source,
    rich,
    routes: new Map(), // upc -> geometry, none in the fixture layer
  };
}

function loadBackendSrc(dir) {
  try {
    const ix = readJson(join(dir, 'index.json'));
    if (!String(ix.contract_version ?? '').startsWith('2.')) {
      console.warn(`prepare-data: backend contract ${ix.contract_version} not supported (need 2.x); using fixtures`);
      return null;
    }
    const min = readJson(join(dir, ix.files?.projects_min ?? 'projects.min.json'));
    const pcs = readJson(join(ROOT, 'fixtures', 'source', 'parliament-centroids.json'));
    return {
      mode: 'backend',
      as_of: ix.today,
      index: ix,
      rows: min.rows,
      dir,
      places: pcs.places,
      placesSource: pcs.source,
      nhaiSource: {
        label: ix.source?.label ?? 'NHAI Data Lake',
        url: ix.source?.url ?? null,
        layer: 'adv_upc_wise_alignments_wfs_layers',
        pulled_at: ix.freshness?.nhai_datalake?.last_snapshot_date ?? ix.today,
      },
      rich: new Map(),
      routes: new Map(),
    };
  } catch (e) {
    console.warn('prepare-data: could not read the backend export (' + e.message + '); using fixtures');
    return null;
  }
}

const contract = join(ROOT, 'public', 'data', 'DATA_CONTRACT.md');
let src = existsSync(contract) ? loadBackendSrc(join(ROOT, 'public', 'data')) : null;
if (!src) src = loadFixtures();
const AS_OF = src.as_of;
const BACKEND = src.mode === 'backend';
const SEED_ALIAS = 'jagtial-karimnagar-nh563';
if (BACKEND) SEED_ID = 'nhai-' + SEED_UPC.toLowerCase().replace(/[^a-z0-9]+/g, '-');
// contract 2.6: story, evidence gate, corridors, metro, rail, tenders (scripts/prepare-extra.mjs, prepare-views.mjs)
let X = null;
const xStatusIndex = (k) => STATUS_KEYS.indexOf(k);

// ---------------------------------------------------------------- sources
// a source with no label of its own is named by its kind in the site's words (src.long.<kind> in src/i18n/en.json):
// `lk` / `lp` let a page say it in its language, `label` keeps the English for code that needs it
const EN = readJson(join(ROOT, 'src', 'i18n', 'en.json'));
const enLong = (k, p = {}) => String(EN.src?.long?.[k] ?? k).replace(/\{(\w+)\}/g, (m, x) => p[x] ?? m);
const LONG_KINDS = new Set(['pib', 'sansad', 'cppp', 'nhai', 'news']);
function sourceFor(kind, url, as_of, label, deep = true) {
  const id = kind + '-' + hash((url ?? '') + (label ?? '') + (as_of ?? ''));
  if (label) return {id, label, kind, url: url ?? null, as_of: as_of ?? null, deep_link: deep};
  let lk = LONG_KINDS.has(kind) ? kind : 'other', lp = {};
  if (kind === 'news' && url) {
    try {
      lp = {host: new URL(url).hostname.replace(/^www\./, '')};
      lk = 'news_host';
    } catch {}
  }
  return {id, label: enLong(lk, lp), lk: 'src.long.' + lk, ...(lk === 'news_host' ? {lp} : {}), kind, url: url ?? null, as_of: as_of ?? null, deep_link: deep};
}
function nhaiRecordUrl(upc) {
  const q = new URLSearchParams({
    service: 'WFS',
    version: '2.0.0',
    request: 'GetFeature',
    typeNames: 'NHAI:adv_upc_wise_alignments_wfs_layers',
    outputFormat: 'application/json',
    CQL_FILTER: `upc='${upc}'`,
  });
  return 'https://datalakew.nhai.gov.in/geoserver/NHAI/ows?' + q.toString();
}

// ---------------------------------------------------------------- geometry
const pcIndex = new Map(src.places.map((p) => [p.key, p]));
function pcPoint(name) {
  return pcIndex.get(name.toUpperCase())?.point ?? null;
}
// Order placeholder points along their main axis so the stand-in line doesn't zigzag.
function orderAlongAxis(pts) {
  if (pts.length < 3) return pts;
  const mx = pts.reduce((a, p) => a + p[0], 0) / pts.length;
  const my = pts.reduce((a, p) => a + p[1], 0) / pts.length;
  let sxx = 0, syy = 0, sxy = 0;
  for (const [x, y] of pts) {
    sxx += (x - mx) ** 2;
    syy += (y - my) ** 2;
    sxy += (x - mx) * (y - my);
  }
  const angle = 0.5 * Math.atan2(2 * sxy, sxx - syy);
  const [ux, uy] = [Math.cos(angle), Math.sin(angle)];
  return [...pts].sort((a, b) => (a[0] - mx) * ux + (a[1] - my) * uy - ((b[0] - mx) * ux + (b[1] - my) * uy));
}
const SEED_ENDPOINTS = [
  [78.9168, 18.7948], // Jagtial bypass start (approximate town centre)
  [79.1288, 18.4386], // Karimnagar bypass end (approximate town centre)
];
function geometryFor(row, id) {
  const route = src.routes.get(row.upc);
  if (route) return {geometry: route, basis: 'route'};
  if (id === SEED_ID) return {geometry: {type: 'LineString', coordinates: SEED_ENDPOINTS}, basis: 'endpoints'};
  const pts = [];
  for (const c of row.constituencies) {
    const p = pcPoint(c);
    if (p && !pts.some((q) => q[0] === p[0] && q[1] === p[1])) pts.push(p);
  }
  if (!pts.length) return {geometry: null, basis: 'none'};
  if (pts.length === 1) return {geometry: {type: 'Point', coordinates: pts[0]}, basis: 'constituency_centres'};
  return {geometry: {type: 'LineString', coordinates: orderAlongAxis(pts)}, basis: 'constituency_centres'};
}
function bboxOf(geom) {
  if (!geom) return null;
  const pts = geom.type === 'Point' ? [geom.coordinates] : geom.type === 'LineString' ? geom.coordinates : geom.coordinates.flat();
  let [w, s, e, n] = [180, 90, -180, -90];
  for (const [x, y] of pts) {
    w = Math.min(w, x);
    s = Math.min(s, y);
    e = Math.max(e, x);
    n = Math.max(n, y);
  }
  return [round(w), round(s), round(e), round(n)];
}
function mergeBbox(a, b) {
  if (!a) return b;
  if (!b) return a;
  return [Math.min(a[0], b[0]), Math.min(a[1], b[1]), Math.max(a[2], b[2]), Math.max(a[3], b[3])];
}
// Douglas–Peucker for the national overview file (real routes only)
function simplify(pts, tol) {
  if (pts.length <= 2) return pts;
  const keep = new Uint8Array(pts.length);
  keep[0] = keep[pts.length - 1] = 1;
  const stack = [[0, pts.length - 1]];
  while (stack.length) {
    const [a, b] = stack.pop();
    let best = -1, idx = -1;
    const [ax, ay] = pts[a], [bx, by] = pts[b];
    const dx = bx - ax, dy = by - ay, len = Math.hypot(dx, dy) || 1e-12;
    for (let i = a + 1; i < b; i++) {
      const d = Math.abs(dy * pts[i][0] - dx * pts[i][1] + bx * ay - by * ax) / len;
      if (d > best) (best = d), (idx = i);
    }
    if (best > tol) {
      keep[idx] = 1;
      stack.push([a, idx], [idx, b]);
    }
  }
  return pts.filter((_, i) => keep[i]);
}

// deriveLead (below) runs inside buildBackend, before the module body reaches its definition
const OPEN_TYPES = ['opened_trial', 'opened', 'inauguration'];
const UC = ['uc_late', 'uc_on_time'];
const dayOf = (d) => (d ? String(d).slice(0, 10) : null);
const firstDay = (d) => (!d ? null : d.length === 4 ? d + '-01-01' : d.length === 7 ? d + '-01' : d.slice(0, 10));
const leadStats = {opened: 0, opened_uc: 0, completed: 0, reported: 0, reported_target: 0, reported_target_late: 0, reawarded: 0, l1: 0, retendered: 0, work_done: 0};

// ---------------------------------------------------------------- projects
const projects = [];
const details = new Map();
if (BACKEND) X = createExtra({dir: src.dir, AS_OF, simplify, bboxOf, statusIndex: xStatusIndex});
if (BACKEND) buildBackend();
else {
for (const row of src.rows) {
  const id = row.upc === SEED_UPC ? SEED_ID : `${slug(row.name || row.upc)}-${row.nhai_id}`;
  const nhaiSrc = sourceFor('nhai', nhaiRecordUrl(row.upc), AS_OF, `NHAI project data (UPC ${row.upc})`);
  const sources = {[nhaiSrc.id]: nhaiSrc};
  const base = statusFromNhai(row.nhai_status);
  let late = null;
  let status = base;
  if (base === 'uc') {
    if (row.scheduled_completion && row.scheduled_completion < AS_OF) {
      status = 'uc_late';
      late = {days: daysBetween(row.scheduled_completion, AS_OF), since: row.scheduled_completion, as_of: AS_OF, source: nhaiSrc.id};
    } else status = 'uc_on_time';
  }
  const {geometry, basis} = geometryFor(row, id);
  const d = (date) => (date ? {date, precision: 'day', source: nhaiSrc.id} : null);
  const pct = row.physical_progress_pct;
  const view = {
    id,
    name: (row.name || row.upc).replace(/\s+-\s+/g, ' – ').replace(/\s{2,}/g, ' '),
    kind: 'highway',
    agency: 'NHAI',
    upc: row.upc,
    nh: row.nh,
    states: row.states,
    districts: row.districts,
    constituencies: row.constituencies,
    length_km: row.length_km,
    lanes: row.lanes,
    field: row.field,
    scheme: row.scheme,
    project_type: row.project_type,
    mode: {raw: row.mode, key: modeKey(row.mode), source: nhaiSrc.id},
    mode_conflict: null,
    status,
    status_raw: row.nhai_status,
    status_source: nhaiSrc.id,
    progress:
      pct === null && row.financial_progress_pct === null
        ? null
        : {physical_pct: pct, financial_pct: row.financial_progress_pct, as_of: AS_OF, source: nhaiSrc.id},
    dates: {loa: d(row.loa_date), appointed: d(row.appointed_date), scheduled_completion: d(row.scheduled_completion), approved: null},
    late,
    ready:
      status === 'completed'
        ? {kind: 'done', date: null, source: nhaiSrc.id}
        : row.scheduled_completion && status !== 'terminated'
          ? {kind: 'scheduled', date: row.scheduled_completion, source: nhaiSrc.id}
          : {kind: 'none', date: null, source: null},
    slip: null,
    cost: {
      headline: null,
      trail: [],
      comparable: null,
      overrun_inr: null,
      overrun_pct: null,
      per_km_inr: null,
    },
    timeline: [],
    happened: [],
    next: [],
    flags: [],
    sources,
    geometry,
    geometry_basis: basis,
    bbox: bboxOf(geometry),
    rich: false,
    as_of: AS_OF,
    details: null,
  };
  if (row.total_capital_cost_inr) {
    const step = {
      key: 'nhai_listed',
      amount_inr: row.total_capital_cost_inr,
      basis: 'total_capital_cost_nhai',
      as_of: AS_OF,
      is_estimate: false,
      source: nhaiSrc.id,
      comparable_to_previous: null,
    };
    view.cost.headline = step;
    view.cost.trail = [step];
    if (row.length_km) view.cost.per_km_inr = Math.round(row.total_capital_cost_inr / row.length_km);
  }
  // timeline + story from the NHAI row
  const tl = view.timeline;
  if (row.loa_date) tl.push({date: row.loa_date, precision: 'day', kind: 'actual', key: 'loa', source: nhaiSrc.id});
  if (row.appointed_date) tl.push({date: row.appointed_date, precision: 'day', kind: 'actual', key: 'appointed', source: nhaiSrc.id});
  if (row.scheduled_completion && status !== 'completed')
    tl.push({date: row.scheduled_completion, precision: 'day', kind: 'planned', key: 'planned_finish', source: nhaiSrc.id});
  if (row.scheduled_completion && status === 'completed')
    tl.push({date: row.scheduled_completion, precision: 'day', kind: 'planned', key: 'planned_finish_was', source: nhaiSrc.id});
  tl.push({date: AS_OF, precision: 'day', kind: 'now', key: 'today', source: null});

  const hp = view.happened;
  if (row.loa_date) hp.push({date: row.loa_date, precision: 'day', key: 'loa', source: nhaiSrc.id, kind: 'actual'});
  if (row.appointed_date) hp.push({date: row.appointed_date, precision: 'day', key: 'appointed', source: nhaiSrc.id, kind: 'actual'});
  if (pct !== null && status !== 'approved' && status !== 'awarded')
    hp.push({date: null, precision: 'month', key: 'progress', params: {pct: pct.toFixed(pct % 1 ? 1 : 0)}, source: nhaiSrc.id, kind: 'reported'});
  if (status === 'completed' || status === 'open_pending' || status === 'terminated')
    hp.push({date: null, precision: 'day', key: 'status_' + status, params: {raw: row.nhai_status}, source: nhaiSrc.id, kind: 'reported'});

  const nx = view.next;
  const nextKey = {
    approved: 'tender',
    awarded: 'appointed',
    uc_on_time: 'finish',
    uc_late: 'late',
    open_pending: 'cc',
    completed: 'maintenance',
    terminated: 'terminated',
    unknown: 'unknown',
  }[status];
  nx.push({
    date: row.scheduled_completion ?? null,
    precision: 'day',
    key: nextKey,
    params: row.scheduled_completion ? {date: row.scheduled_completion} : undefined,
    source: nhaiSrc.id,
    kind: 'planned',
  });

  const fl = view.flags;
  if ((status === 'completed' || status === 'open_pending') && pct !== null && pct < 95)
    fl.push({key: 'progress_behind_status', params: {pct: pct.toFixed(pct % 1 ? 1 : 0)}, source: nhaiSrc.id});
  if (status.startsWith('uc') && pct !== null && pct >= 99.5) fl.push({key: 'progress_full', params: {pct: pct.toFixed(0)}, source: nhaiSrc.id});
  if (status === 'uc_late') fl.push({key: 'late_no_new_date', params: {date: row.scheduled_completion}, source: nhaiSrc.id});
  if (row.appointed_date && row.scheduled_completion && row.scheduled_completion < row.appointed_date)
    fl.push({key: 'dates_inconsistent', source: nhaiSrc.id});
  if (!row.total_capital_cost_inr) fl.push({key: 'no_cost', source: nhaiSrc.id});
  if (basis === 'constituency_centres') fl.push({key: geometry?.type === 'Point' ? 'location_point' : 'location_approximate'});
  if (basis === 'endpoints') fl.push({key: 'location_endpoints'});
  if (basis === 'none') fl.push({key: 'location_none'});

  const rich = src.rich.get(id);
  if (rich) mergeRich(view, rich, row);

  details.set(id, buildDetails(view, row, rich));
  projects.push(view);
}
}

// ---------------------------------------------------------------- rich (contract v1.2 project export)
function mergeRich(view, p, row) {
  view.rich = true;
  if (p.project?.name) view.name = p.project.name.replace(/(\S)–(\S)/g, '$1 – $2');
  const S = view.sources;
  const add = (kind, url, as_of, label, deep = true) => {
    const s = sourceFor(kind, url, as_of, label, deep);
    S[s.id] = s;
    return s.id;
  };
  const evSource = (e) => add(e.source, e.source_url, e.date?.slice(0, 10) ?? null, e.source === 'news' ? null : undefined, e.deep_link !== false);
  const cpppId = add('cppp', 'https://etenders.gov.in/eprocure/app?page=FrontEndTendersByOrganisation&service=page', AS_OF, 'CPPP eTenders: NHAI tender list (search the tender ID)', false);

  // mode: the Cabinet approved BOT (Toll); NHAI's list says HAM
  const sanctionEv = p.events.find((e) => e.stage === 'sanction' && e.source === 'pib' && e.date_kind === 'actual' && /BOT/i.test(e.title));
  if (sanctionEv) {
    const sid = evSource(sanctionEv);
    if (view.mode.key !== 'bot_toll') view.mode_conflict = {raw: view.mode.raw, key: view.mode.key, source: view.mode.source};
    view.mode = {raw: 'BOT (Toll), DBFOT', key: 'bot_toll', source: sid};
    view.dates.approved = {date: sanctionEv.date.slice(0, 10), precision: 'day', source: sid};
  }
  const civil = p.tenders.find((t) => t.kind === 'civil_works');
  const ie = p.tenders.find((t) => t.kind === 'consultancy');
  const ss = p.slip_signals ?? {};
  view.slip = {extensions: ss.extensions ?? 0, days: ss.days_slipped ?? 0, worst_kind: ss.worst_tender_kind ?? null, tenders: p.tenders.length};

  // when ready: the backend's floor (no completion target is published)
  const floor = p.completion?.floor;
  if (p.completion?.planned?.date) view.ready = {kind: 'scheduled', date: p.completion.planned.date, source: null};
  else if (floor?.date) view.ready = {kind: 'floor', date: floor.date, source: cpppId, note_key: 'floor'};

  // costs: the backend lineage, plus the figure NHAI's list carries (same amount news reported in Jul 2025)
  const cs = p.cost_summary ?? {};
  const costRows = new Map(p.costs.map((c) => [c.id, c]));
  const trail = [];
  const nhaiFigure = view.cost.headline;
  const early = p.costs.find((c) => nhaiFigure && c.amount_inr === nhaiFigure.amount_inr && c.as_of_date < (cs.sanctioned?.as_of_date ?? '9999'));
  if (nhaiFigure) {
    trail.push({
      ...nhaiFigure,
      key: early ? 'reported_early' : 'nhai_listed',
      as_of: early?.as_of_date ?? nhaiFigure.as_of,
      source: early ? add(early.source, early.source_url, early.as_of_date, null) : nhaiFigure.source,
      basis: 'unknown',
      also_nhai: true,
    });
  }
  for (const step of p.cost_lineage?.steps ?? []) {
    if (step.amount_inr === null) continue;
    const row0 = costRows.get(step.cost_id);
    const parts = (step.components ?? [])
      .map((cid) => (typeof cid === 'string' ? costRows.get(cid) : cid))
      .filter(Boolean)
      .map((c) => ({key: c.basis, amount_inr: c.amount_inr}));
    if (!parts.length && step.kind === 'sanctioned') {
      for (const c of p.costs)
        if (c.as_of_date === step.as_of_date && c.source === step.source && (c.basis === 'civil_cost' || c.basis === 'land') && c.scope_km === row0?.scope_km)
          parts.push({key: c.basis, amount_inr: c.amount_inr});
    }
    trail.push({
      key: step.kind,
      amount_inr: step.amount_inr,
      basis: step.basis,
      as_of: step.as_of_date,
      is_estimate: !!step.is_estimate,
      source: add(step.source, step.source_url, step.as_of_date, null, step.source !== 'cppp'),
      comparable_to_previous: step.comparable ?? null,
      note_key: step.comparable === false ? 'not_like_for_like' : null,
      parts: parts.length ? parts : undefined,
    });
  }
  trail.sort((a, b) => (a.as_of ?? '').localeCompare(b.as_of ?? ''));
  for (let i = 1; i < trail.length; i++) {
    const prev = trail[i - 1], cur = trail[i];
    if (cur.comparable_to_previous === null) cur.comparable_to_previous = prev.basis && prev.basis === cur.basis && prev.basis !== 'unknown';
  }
  const sanctioned = trail.find((s) => s.key === 'sanctioned');
  view.cost = {
    headline: sanctioned ?? trail[trail.length - 1] ?? null,
    trail,
    comparable: cs.bases_comparable ?? null,
    overrun_inr: cs.bases_comparable ? cs.overrun_inr ?? null : null,
    overrun_pct: cs.bases_comparable ? cs.overrun_pct ?? null : null,
    per_km_inr: cs.cost_per_km_inr ?? view.cost.per_km_inr,
  };

  // what happened so far: milestones, near-duplicate reprints collapsed (PIB > Parliament > NHAI > news)
  const rank = {pib: 0, sansad: 1, nhai: 2, cppp: 0, news: 3};
  const kept = [];
  const ms = p.events.filter((e) => e.milestone && !e.superseded && e.event_type !== 'extension_summary');
  ms.sort((a, b) => a.date.localeCompare(b.date));
  for (const e of ms) {
    const dup = kept.find((k) => k.stage === e.stage && Math.abs(daysBetween(k.date.slice(0, 10), e.date.slice(0, 10).padEnd(10, '-01').slice(0, 10))) <= 25 && k.event_type === e.event_type);
    if (dup) {
      const better = (rank[e.source] ?? 9) - (rank[dup.source] ?? 9) || (dup.date.length < e.date.length ? -1 : 0);
      if (better < 0) kept[kept.indexOf(dup)] = e;
      continue;
    }
    kept.push(e);
  }
  const happened = [];
  for (const e of kept) {
    const date = e.date.length >= 10 ? e.date.slice(0, 10) : e.date;
    const precision = e.date_precision === 'datetime' ? 'day' : e.date_precision;
    const source = evSource(e);
    let key = 'source_title', params;
    if (e.event_type === 'nit_published') {
      const t = p.tenders.find((t) => t.tender_id === e.item_id);
      key = t?.kind === 'civil_works' ? 'tender_civil' : 'tender_consultant';
      if (t?.tender_value_inr) params = {amount: t.tender_value_inr};
    } else if (e.stage === 'sanction' && e.source === 'pib' && e.date_kind === 'actual' && /CCEA|Cabinet/i.test(e.title)) key = 'cabinet';
    else if (e.event_type === 'nhai_project_list_status') key = 'nhai_dpr_list';
    happened.push({date, precision, key, params, title: bm(e.title), source, kind: e.date_kind === 'planned' ? 'planned' : e.date_kind});
  }
  for (const x of p.extension_summaries ?? []) {
    const t = p.tenders.find((t) => x.title.includes(t.kind === 'civil_works' ? 'civil works' : 'IE/AE')) ?? null;
    happened.push({
      date: x.date.slice(0, 10),
      precision: 'day',
      key: t?.kind === 'civil_works' ? 'extended_civil' : 'extended_consultant',
      params: {n: x.extra?.extensions ?? 0, days: x.extra?.days_slipped ?? 0, from: t?.original_closing?.slice(0, 10) ?? '', to: t?.current_closing?.slice(0, 10) ?? ''},
      title: bm(x.title),
      source: cpppId,
      kind: 'actual',
    });
  }
  happened.sort((a, b) => (a.date ?? '').localeCompare(b.date ?? ''));
  view.happened = happened.filter((h) => h.kind !== 'planned');

  // what's next: from the tenders and the backend's planned stage windows
  const next = [];
  if (civil?.current_closing && civil.current_closing.slice(0, 10) >= AS_OF)
    next.push({date: civil.current_closing.slice(0, 10), precision: 'day', key: 'bids_due_civil', params: {opening: civil.opening_at?.slice(0, 10) ?? ''}, source: cpppId, kind: 'planned'});
  if (ie?.current_closing && ie.current_closing.slice(0, 10) >= AS_OF)
    next.push({date: ie.current_closing.slice(0, 10), precision: 'day', key: 'bids_due_consultant', source: cpppId, kind: 'planned'});
  const award = p.stages.find((s) => s.key === 'award');
  if (award?.planned_end) next.push({date: award.planned_end, precision: 'day', key: 'award_expected', source: cpppId, kind: 'planned'});
  next.push({date: null, precision: 'day', key: 'appointed_after_award', source: null, kind: 'planned'});
  if (floor?.date) next.push({date: floor.date, precision: 'day', key: 'earliest_finish', params: {days: civil?.period_days ?? ''}, source: cpppId, kind: 'planned'});
  view.next = next;

  // timeline: the milestones a citizen needs, oldest first, with the planned ones ahead of "today"
  const tl = [];
  const pick = (k) => view.happened.find((h) => h.key === k);
  const first = view.happened[0];
  if (first) tl.push({date: first.date, precision: first.precision, kind: 'reported', key: first.key === 'nhai_dpr_list' ? 'dpr' : 'first_record', source: first.source});
  for (const k of ['tender_consultant', 'cabinet', 'tender_civil']) {
    const h = pick(k);
    if (h) tl.push({date: h.date, precision: h.precision, kind: 'actual', key: k, params: h.params, source: h.source});
  }
  tl.push({date: AS_OF, precision: 'day', kind: 'now', key: 'today', source: null});
  for (const n of next) if (n.date && n.key !== 'bids_due_consultant') tl.push({date: n.date, precision: 'day', kind: n.key === 'earliest_finish' ? 'floor' : 'planned', key: n.key, source: n.source});
  tl.sort((a, b) => a.date.localeCompare(b.date) || (a.kind === 'now' ? -1 : 1));
  view.timeline = tl;

  // honest flags
  const fl = view.flags.filter((f) => f.key !== 'no_cost');
  if (view.mode_conflict) fl.unshift({key: 'mode_conflict', params: {nhai: view.mode_conflict.raw ?? '', cabinet: 'BOT (Toll)'}, source: view.mode_conflict.source});
  const dprList = p.events.find((e) => e.event_type === 'nhai_project_list_status');
  if (dprList) fl.push({key: 'nhai_stage_list_old', params: {date: dprList.date.slice(0, 10)}, source: evSource(dprList)});
  if ((ss.extensions ?? 0) > 0) fl.push({key: 'deadline_moved', params: {n: ss.extensions, days: ss.days_slipped ?? 0}, source: cpppId});
  fl.push({key: 'awards_hidden', source: cpppId});
  view.flags = fl;
}

// ---------------------------------------------------------------- backend contract 2.x -> view
// NHAI routes arrive as many 2-point segments; chain segments that share an endpoint before simplifying.
function lineMerge(parts) {
  const key = (p) => p[0].toFixed(4) + ',' + p[1].toFixed(4);
  const ends = new Map();
  parts.forEach((l, i) => {
    for (const k of [key(l[0]), key(l[l.length - 1])]) {
      if (!ends.has(k)) ends.set(k, []);
      ends.get(k).push(i);
    }
  });
  const used = new Uint8Array(parts.length);
  const out = [];
  const nextFrom = (k) => (ends.get(k) ?? []).find((j) => !used[j]);
  for (let i = 0; i < parts.length; i++) {
    if (used[i]) continue;
    used[i] = 1;
    let chain = parts[i].slice();
    for (const dir of ['fwd', 'back']) {
      for (;;) {
        const tip = dir === 'fwd' ? chain[chain.length - 1] : chain[0];
        const j = nextFrom(key(tip));
        if (j === undefined) break;
        used[j] = 1;
        let seg = parts[j];
        if (dir === 'fwd') {
          if (key(seg[0]) !== key(tip)) seg = [...seg].reverse();
          chain = chain.concat(seg.slice(1));
        } else {
          if (key(seg[seg.length - 1]) !== key(tip)) seg = [...seg].reverse();
          chain = seg.slice(0, -1).concat(chain);
        }
      }
    }
    out.push(chain);
  }
  return out;
}
function simplifyGeom(g, tol) {
  const r5 = (pt) => [Math.round(pt[0] * 1e5) / 1e5, Math.round(pt[1] * 1e5) / 1e5];
  if (g.type === 'LineString') return {type: 'LineString', coordinates: simplify(g.coordinates, tol).map(r5)};
  if (g.type === 'MultiLineString') {
    const lines = lineMerge(g.coordinates.map((l) => l.map((p) => [p[0], p[1]])))
      .map((l) => simplify(l, tol).map(r5))
      .filter((l) => l.length > 1);
    if (lines.length > 40) {
      const len = (l) => l.reduce((a, pt, k) => (k ? a + Math.hypot(pt[0] - l[k - 1][0], pt[1] - l[k - 1][1]) : 0), 0);
      lines.sort((a, b) => len(b) - len(a));
      lines.length = 40 + lines.slice(40).filter((l) => len(l) > tol * 20).length;
      lines.splice(120);
    }
    return lines.length === 1 ? {type: 'LineString', coordinates: lines[0]} : {type: 'MultiLineString', coordinates: lines};
  }
  return g;
}
function buildBackend() {
  const BACKEND_STATUS = {
    approved_not_awarded: 'approved',
    awarded_not_started: 'awarded',
    open_to_traffic: 'open_pending',
    completed: 'completed',
    terminated: 'terminated',
    not_published: 'unknown',
  };
  const BACKEND_MODE = {bot: 'bot_toll', tbd: null, unknown: null};
  for (const r of src.rows) {
    const c = readJson(join(src.dir, 'projects', r.id + '.json'));
    const w = c.plain?.when ?? {};
    // state-built expressways (contract 2.8): the agency's own website is the record's source, not NHAI's Data Lake
    const stateAgency = c.source?.key === 'state_expressways';
    const rec = sourceFor(
      stateAgency ? 'agency' : 'nhai',
      c.source?.url ?? (stateAgency ? null : src.nhaiSource.url),
      c.source?.snapshot_date ?? AS_OF,
      stateAgency ? (c.source?.label ?? c.agency_label ?? c.agency) : `${c.source?.label ?? 'NHAI Data Lake'}: ${c.agency} record ${c.native_id}`,
      stateAgency,
    );
    rec.kind = c.agency === 'NHAI' ? 'nhai' : stateAgency ? 'agency' : 'other';
    const sources = {[rec.id]: rec};
    const late_by = c.status?.late_by_days ?? null;
    const status =
      c.status?.key === 'under_construction' ? (late_by && late_by > 0 ? 'uc_late' : 'uc_on_time') : (BACKEND_STATUS[c.status?.key] ?? 'unknown');
    const late = status === 'uc_late' && w.scheduled_completion ? {days: late_by, since: w.scheduled_completion, as_of: AS_OF, source: rec.id} : null;
    let geometry = null;
    let basis = 'none';
    const where = c.plain?.where ?? {};
    if (c.geometry) {
      let tol = 0.0002;
      geometry = simplifyGeom(c.geometry, tol);
      const count = (g) => (g.type === 'LineString' ? g.coordinates.length : g.coordinates.reduce((a, l) => a + l.length, 0));
      while (count(geometry) > 600 && tol < 0.02) geometry = simplifyGeom(c.geometry, (tol *= 2));
      basis = 'route';
    } else if (Array.isArray(c.centroid) && c.centroid.length === 2) {
      geometry = {type: 'Point', coordinates: c.centroid}; // a published location, never an invented line
      basis = 'centroid';
    }
    const mk = c.plain?.who?.mode_key ?? null;
    const name = (c.name || c.package_name || `${c.agency} ${c.native_id}`).replace(/[\u200b-\u200d\ufeff]/g, '').replace(/\s+-\s+/g, ' – ').replace(/\s{2,}/g, ' ').trim();
    const d = (date) => (date ? {date, precision: 'day', source: rec.id} : null);
    const pct = w.progress_pct ?? null;
    const view = {
      id: c.id,
      name,
      kind: 'highway',
      agency: c.agency,
      // the kind of work (contract 2.22, stretch_groups.py): construction, maintenance, safety or other; only
      // construction contracts count as "being built" and "late" (one definition: home, hubs, agency pages)
      wc: r.wc ?? c.work_class ?? null,
      // records on one stretch: the group and whether this one is drawn for it (its lead); the card's lists
      stretch: c.stretch ? {grp: r.grp ?? null, lead: !!c.stretch.lead, others: c.stretch.others ?? null, lead_id: c.stretch.lead_id ?? null, lead_name: c.stretch.lead_name ?? null, lead_wc: c.stretch.lead_work_class ?? null} : null,
      upc: c.native_id,
      nh: nhShown(c.facts),
      nh_places: nhPlaces(c.facts),
      states: where.states ?? (where.state ? [where.state] : []),
      districts: where.districts ?? [],
      constituencies: where.constituencies ?? [],
      length_km: c.facts?.length_km || null,
      lanes: c.facts?.lanes_raw ?? null,
      field: c.facts?.field_type ?? null,
      scheme: c.facts?.scheme ?? null,
      project_type: c.facts?.project_type ?? null,
      mode: {raw: c.facts?.mode_raw ?? null, key: mk in BACKEND_MODE ? BACKEND_MODE[mk] : modeKey(mk), source: rec.id},
      mode_conflict: null,
      status,
      status_raw: c.status?.raw ?? null,
      status_source: rec.id,
      progress: pct === null && (w.financial_progress_pct ?? null) === null ? null : {physical_pct: pct, financial_pct: w.financial_progress_pct ?? null, as_of: (stateAgency && w.progress_as_of) || AS_OF, source: rec.id},
      dates: {loa: d(w.award), appointed: d(w.start), scheduled_completion: d(w.scheduled_completion), approved: null},
      late,
      ready:
        status === 'completed'
          ? {kind: 'done', date: null, source: rec.id}
          : w.scheduled_completion && status !== 'terminated'
            ? {kind: 'scheduled', date: w.scheduled_completion, source: rec.id}
            : {kind: 'none', date: null, source: null},
      slip: null,
      cost: {headline: null, trail: [], comparable: null, overrun_inr: null, overrun_pct: null, per_km_inr: null},
      timeline: [],
      happened: [],
      next: [],
      flags: [],
      sources,
      geometry,
      geometry_basis: basis,
      bbox: Array.isArray(c.bbox) && c.bbox.length === 4 ? c.bbox : bboxOf(geometry),
      rich: false,
      as_of: AS_OF,
      details: `data/projects/${c.id}.json`,
      // contract 2.44: the drawn picture of the route (data/projects/<id>.png), when the export made one
      picture: pictureOf(c, src.dir),
      unit: bm(c.plain?.who?.unit),
      contractor: companyName(c.facts?.contractor),
    };
    const cost = c.plain?.cost;
    if (cost?.amount_inr) {
      const step = {key: 'listed', agency: c.agency, amount_inr: cost.amount_inr, basis: cost.basis ?? 'unknown', as_of: c.source?.snapshot_date ?? AS_OF, is_estimate: false, source: rec.id, comparable_to_previous: null};
      view.cost.headline = step;
      view.cost.trail = [step];
      if (view.length_km) view.cost.per_km_inr = Math.round(cost.amount_inr / view.length_km);
    }
    const tl = view.timeline;
    if (w.award) tl.push({date: w.award, precision: 'day', kind: 'actual', key: 'loa', source: rec.id});
    if (w.start) tl.push({date: w.start, precision: 'day', kind: 'actual', key: 'appointed', source: rec.id});
    if (w.scheduled_completion) tl.push({date: w.scheduled_completion, precision: 'day', kind: 'planned', key: status === 'completed' ? 'planned_finish_was' : 'planned_finish', source: rec.id});
    tl.push({date: AS_OF, precision: 'day', kind: 'now', key: 'today', source: null});
    tl.sort((a, b) => a.date.localeCompare(b.date));

    const hp = view.happened;
    if (w.award) hp.push({date: w.award, precision: 'day', key: 'loa', source: rec.id, kind: 'actual'});
    if (w.start) hp.push({date: w.start, precision: 'day', key: 'appointed', source: rec.id, kind: 'actual'});
    if (pct !== null && status !== 'approved' && status !== 'awarded')
      hp.push({date: null, precision: 'month', key: 'progress', params: {pct: pct.toFixed(pct % 1 ? 1 : 0)}, source: rec.id, kind: 'reported'});
    if ((status === 'completed' || status === 'open_pending' || status === 'terminated') && c.status?.raw)
      hp.push({date: null, precision: 'day', key: 'status_' + status, params: {raw: c.status.raw}, source: rec.id, kind: 'reported'});
    for (const h of c.history ?? []) {
      if (h.kind === 'baseline') hp.push({date: h.snapshot_date, precision: 'day', key: 'first_seen', source: rec.id, kind: 'actual'});
      else for (const ch of h.changes?.length ? h.changes : [{text: h.text, text_i18n: h.text_i18n}]) hp.push({date: h.snapshot_date, precision: 'day', key: 'source_title', title: bm(ch.text, ch.text_i18n) ?? bm(h.text, h.text_i18n), source: rec.id, kind: 'actual'});
    }
    hp.sort((a, b) => (a.date ?? '9999').localeCompare(b.date ?? '9999'));
    // NHAI's own wording ("NHAI chose the builder", "NHAI reported …") is for NHAI records; a state expressway's card
    // tells the same steps in its story, each with the agency's or PIB's source
    if (stateAgency) view.happened = hp.filter((x) => !['loa', 'appointed', 'progress'].includes(x.key) && !String(x.key).startsWith('status_'));

    const nextKey = {approved: 'tender', awarded: 'appointed', uc_on_time: w.scheduled_completion ? 'finish' : 'unknown', uc_late: 'late', open_pending: 'cc', completed: 'maintenance', terminated: 'terminated', unknown: 'unknown'}[status];
    view.next.push({date: w.scheduled_completion ?? null, precision: 'day', key: nextKey, params: w.scheduled_completion ? {date: w.scheduled_completion} : undefined, source: rec.id, kind: 'planned'});

    const fl = view.flags;
    if (c.data_quality?.flagged) {
      if (c.data_quality.headline) fl.push({key: 'dq_headline', msg: bm(c.data_quality.headline, c.data_quality.headline_i18n), source: rec.id});
      for (const f of c.data_quality.flags ?? []) fl.push({key: 'dq', msg: bm(f) ?? {text: ''}, source: rec.id});
    }
    if (status === 'uc_late') fl.push({key: 'late_no_new_date', params: {date: w.scheduled_completion}, source: rec.id});
    if (!cost?.amount_inr) fl.push({key: 'no_cost', params: {agency: c.agency}, source: rec.id});
    if (where.note) fl.push({key: 'note', msg: bm(where.note, where.note_i18n), source: rec.id});
    // the NH number comes from MoSPI's Flash Report, not the agency's record: said beside the report it comes from
    const nhRep = (c.facts?.nh_from_report ?? [])[0];
    if (where.nh_note && nhRep) {
      const ns = sourceFor('other', nhRep.url ?? null, nhRep.as_on ?? null, nhRep.label ?? 'MoSPI Flash Report');
      sources[ns.id] = ns;
      fl.push({key: 'note', msg: bm(where.nh_note, where.nh_note_i18n), source: ns.id});
      view.nh_note = {msg: bm(where.nh_note, where.nh_note_i18n), source: ns.id}; // shown with the page's notes
    }
    if (basis === 'none') fl.push({key: 'location_none', params: {agency: c.agency}});
    // MoRTH / NHIDCL Data Lake records (last updated 2016–18) carry no status and stay "older": off the default map,
    // lists and counts. One with a real, sourced status is a normal record: the status comes from NHIDCL's monthly
    // status register (card.status_source) or a curated, sourced status fact stands beside it. State agencies'
    // expressways are current records.
    const curatedStatus = (c.events ?? []).some((e) => e.curated && e.date_kind !== 'planned' && /^enrich_(opened|opened_trial|inauguration|completion|termination|status_under_construction)$/.test(e.event_type));
    view.older = (c.agency === 'MoRTH' || c.agency === 'NHIDCL') && !(status !== 'unknown' && (!!c.status_source || curatedStatus));
    // a project only NHIDCL's register or MoSPI's Flash Report lists (no Data Lake record, no published route): in
    // lists and search, no page of its own (Cloudflare Pages' 20,000-file limit: a page costs 3-4 files)
    view.list_only = c.source?.layer === 'nhidcl_status_register' || c.source?.layer === 'mospi_flash_register';
    // where the status comes from when it is not the record's own registry: shown beside the status on the page
    view.status_from = c.status_source?.label ? {label: c.status_source.label, url: c.status_source.url ?? null, as_on: c.status_source.as_on ?? null, quote: c.status_source.quote ?? null} : null;
    // a record with no status is dated by its own last update (2016-18), not by the day its registry was read
    view.record_updated = view.older && status === 'unknown' && w.updated ? w.updated.slice(0, 10) : null;
    view.agency_label = c.agency_label ?? c.agency;
    if (stateAgency) {
      view.state_agency = true;
      view.agency_long = c.agency_long ?? null;
      view.pkg_parent = !!c.pkg_parent; // an expressway whose packages are listed too: counted through its packages
    }
    view.dq = !!c.data_quality?.flagged;

    if (c.linked_project) {
      view.name = c.linked_project.project?.name ? c.linked_project.project.name.replace(/(\S)–(\S)/g, '$1 – $2') : view.name;
      view.cost.headline = view.cost.headline ? {...view.cost.headline, key: 'nhai_listed', basis: cost.basis ?? 'unknown'} : null;
      mergeRich(view, c.linked_project, null);
      view.alias = c.linked_project.slug ?? null;
      const cmp = c.linked_project.cost_comparisons?.registry?.[0];
      if (cmp) {
        const reg = view.cost.trail.find((x) => x.also_nhai);
        if (reg) reg.basis = cmp.registry?.basis ?? reg.basis;
        const sanc = view.cost.trail.find((x) => x.key === 'sanctioned');
        if (sanc && reg && view.cost.trail.indexOf(sanc) === view.cost.trail.indexOf(reg) + 1) {
          sanc.comparable_to_previous = !!cmp.comparable;
          sanc.note_key = cmp.comparable ? null : 'not_like_for_like';
        }
        view.cost.comparable = !!cmp.comparable;
        if (cmp.comparable) {
          view.cost.overrun_inr = cmp.delta_inr;
          view.cost.overrun_pct = cmp.pct;
          view.cost.compare = {a_key: 'sanctioned', b_key: 'nhai_listed', a: cmp.sanctioned?.amount_inr, b: cmp.registry?.amount_inr, note: cmp.note ?? null};
        }
      }
    }
    enrichView(view, c);
    projects.push(view);
  }
}
function enrichView(view, c) {
  // "where it stands" (contract 2.16, road_milestones.py): the card's road block as exported; null on older exports
  view.milestones = msView(c.milestones);
  if (c.package_roster) view.roster = rosterView(c.package_roster);
  if (!X) return;
  const chain = c.corridor?.chain ?? [];
  // map filter (contract 2.7): an expressway package (backend rule: corridor kind, MoRTH's access-controlled list or
  // the package's own name) and what it counts as in "N expressways"; older exports: the corridor kind only
  view.expressway = typeof c.expressway === 'boolean' ? c.expressway : chain.some((x) => x.kind === 'expressway');
  view.expressway_unit = view.expressway ? (c.expressway_unit ?? chain.find((x) => x.kind === 'expressway')?.id ?? c.id) : null;
  view.crumbs = [...chain].reverse().map((x) => ({slug: corridorSlug(x.id), name: x.name}));
  view.pkg = c.corridor
    ? {label: c.corridor.package_label ?? null, km: [c.corridor.km_from ?? null, c.corridor.km_to ?? null], chain: c.corridor.chain_ref ?? 'main', role: c.corridor.role ?? null, of: c.corridor.packages ?? null}
    : null;
  // a package's own events must name the package; events inherited from its corridor may name the corridor
  const names = [c.name, c.package_name];
  const chainNames = chain.flatMap((x) => [x.name, ...(X.corridorRow.get(x.id)?.aliases ?? [])]);
  const pr = X.processCard(c, {
    names,
    chainNames,
    scheduled: c.plain?.when?.scheduled_completion ?? null,
    done: view.status === 'completed' || view.status === 'open_pending',
    late: view.status === 'uc_late',
  });
  view.story = pr.story;
  view.recon = pr.recon;
  view.events_log = pr.events;
  view.costs_log = pr.costs;
  view.tenders = pr.tenders;
  deriveLead(view, c, pr);
  view.builder = builderOf(view);
  const th = humanTitle(view.name, c.corridor);
  view.title = th.title;
  view.title_k = th.title_k;
  view.subtitle = th.subtitle;
  view.official = th.official;
  if (c.route_approx?.geometry && view.geometry_basis !== 'route')
    view.approx = {geometry: c.route_approx.geometry, note: bm(c.route_approx.note, c.route_approx.note_i18n), method: c.route_approx.method ?? null, bbox: bboxOf(c.route_approx.geometry)};
  if (view.approx) for (const f of view.flags) if (f.key === 'location_none') f.key = 'location_approx';
  view.area = {state: view.states[0] ?? null, district: view.districts.length === 1 ? view.districts[0] : null, districts: view.districts};
}

// ---------------------------------------------------------------- what the page leads with
// NHAI's status stays NHAI's (shown, briefly), but a verified event that is newer than it decides the headline, the
// map colour and the national counts (DESIGN.md, "Evidence"):
//   opened     a verified opening, trial opening or inauguration of this package (or of its corridor, when NHAI already
//              shows the package done: the Ahmedabad–Dholera rule). NHAI "under construction" -> open to traffic; the
//              delay is measured to the first opening, not to today.
//   reawarded  the old contract ended (terminated in NHAI's data, a verified termination or a balance-work figure) and a
//              verified award came well after NHAI's own: the old contract's delay is history, not a running counter.
//   l1         re-tendered; a lowest bidder declared, no award yet.
//   retendered terminated, and a verified re-tender (tender portal).
//   work_done  under construction in NHAI's data at >= 99% work done: no running "late by" (we don't know when the
//              work finished).
// ---------------------------------------------------------------- who is building it
// A builder is named only when the name carries a company word (Ltd, Pvt, JV, Infra, Construction ...): a bare name
// may be a proprietor's own, and personal names are not shown. The backend decides first (names.py, the export's
// last gate); companyName (src/lib/names.ts) is the app's second line of defence.
/** The page's "Builder" line: {name, was, basis, src}. In order: the builder the remaining work was awarded to (a
 *  verified event), the agency record's own contractor field, else the contract in NHAI's award list signed on the
 *  record's own award date (only when that names one company). Nothing else is guessed. */
function builderOf(view) {
  const L = view.lead;
  const reg = view.sources[view.status_source ?? ''] ?? null;
  const regSrc = reg ? [{label: reg.label.split(':')[0].replace(/ \(.*\)$/, ''), url: reg.url, kind: reg.kind, date: reg.as_of}] : [];
  if (L?.kind === 'reawarded' && companyName(L.contractor)) return {name: companyName(L.contractor), was: view.contractor ?? null, basis: 'reawarded', src: (L.src ?? []).slice(0, 2)};
  if (view.contractor) return {name: view.contractor, was: null, basis: 'record', src: regSrc};
  const loa = view.dates.loa?.date ?? null;
  const rows = (view.tenders ?? []).filter((x) => x.h && x.h.entry !== 'tender' && loa && x.h.date === loa && companyName(x.h.outcome?.contractor));
  const names = [...new Set(rows.map((x) => companyName(x.h.outcome.contractor)))];
  if (names.length !== 1) return null;
  return {name: names[0], was: null, basis: 'award_list', src: (rows[0].h.sources ?? []).filter((s) => s.url).slice(0, 2).map((s) => ({label: (s.label ?? 'NHAI').split(':')[0].replace(/ \(.*\)$/, ''), url: s.url, kind: 'official', title: s.label ?? null}))};
}

function deriveLead(view, c, pr) {
  view.lead = null;
  if (view.rich) return;
  const sched = view.dates.scheduled_completion?.date ?? null;
  const firm = (pr.events ?? []).filter((e) => e.firm && e.date && e.scope !== 'section' && e.date_kind !== 'planned');
  const own = firm.filter((e) => !e.inherited);
  const byDate = (a, b) => String(a.date).localeCompare(String(b.date));
  // the agency's own record, kept for the line that says what it still shows (`updated`: an older record's own date)
  const nhai = {status: view.status, raw: view.status_raw, as_of: view.as_of, pct: view.progress?.physical_pct ?? null, due: sched, late_days: view.late?.days ?? null, agency: view.agency_label ?? c.agency ?? null, updated: view.record_updated ?? null};
  // an older MoRTH / NHIDCL record (no status published, last updated 2016-18) leads only with a firm opening or
  // completion; nothing else below applies to it
  const unknown = view.status === 'unknown';
  const costRows = (pr.costs?.rows ?? []).filter((r) => r.firm && !r.registry);
  const costFor = (e, kinds) => {
    const urls = new Set(e.sources.map((s) => s.url).filter(Boolean));
    const hit = costRows.filter((r) => kinds.includes(r.kind) && (r.sources.some((s) => urls.has(s.url)) || dayOf(r.as_of) === dayOf(e.date)));
    hit.sort((a, b) => Number(b.kind === 'balance_work') - Number(a.kind === 'balance_work'));
    return hit[0]?.amount_cr ?? null;
  };
  const was = UC.includes(view.status) || view.status === 'work_done';
  // 1. opened
  const opens = firm.filter((e) => OPEN_TYPES.includes(e.type) && e.date_kind === 'actual' && (!e.inherited || ['completed', 'open_pending'].includes(view.status)) && (!unknown || officialOrCurated(e))).sort(byDate);
  if (opens.length && (was || unknown || ['completed', 'open_pending'].includes(view.status))) {
    const first = opens[0];
    const trial = opens.find((e) => e.type === 'opened_trial') ?? null;
    const inaug = [...opens].reverse().find((e) => e.type === 'inauguration') ?? null;
    const opened = opens.find((e) => e.type === 'opened') ?? null;
    view.lead = {
      kind: 'opened',
      flip: was || unknown,
      first: dayOf(first.date),
      first_precision: first.precision,
      trial: trial ? dayOf(trial.date) : null,
      opened: opened ? dayOf(opened.date) : null,
      inaugurated: inaug ? dayOf(inaug.date) : null,
      inherited: first.inherited ?? null,
      delay: sched ? daysBetween(sched, firstDay(first.date)) : null,
      src: {first: first.sources.slice(0, 3), trial: trial?.sources.slice(0, 3) ?? [], opened: opened?.sources.slice(0, 3) ?? [], inaugurated: inaug?.sources.slice(0, 3) ?? []},
      nhai,
    };
    leadStats.opened++;
    if (was) {
      leadStats.opened_uc++;
      view.status = 'open_pending';
      view.late = null;
      view.ready = {kind: 'done', date: null, source: null};
    }
    return;
  }
  // 1b. completed: a firm completion of the whole work stated by an official source (a Parliament answer, PIB,
  // NHIDCL's register) or a curated entry, on a record the agency does not show as open (no status, being built, or a
  // cancelled contract): the page leads with it, as with an opening; the agency's own status stays in the note under
  // the lead. Not when the work was awarded or re-tendered again after that date (a newer story, below).
  const done = pickCompletion(pr.events, view.status);
  if (done) {
    view.lead = {kind: 'completed', flip: was || unknown, date: dayOf(done.date), precision: done.precision, delay: sched ? daysBetween(sched, firstDay(done.date)) : null, src: done.sources.slice(0, 3), nhai};
    leadStats.completed++;
    if (was) {
      view.status = 'open_pending';
      view.late = null;
      view.ready = {kind: 'done', date: null, source: null};
    }
    return;
  }
  // 1c. a newer official periodic register's status (MoSPI's Flash Report, NHIDCL's register) on a stale record: the
  // status box leads with it and its month; the agency's own status stays beside it. view.status is not changed.
  const recordDate = view.record_updated ?? (view.older ? c.plain?.when?.updated?.slice(0, 10) ?? null : view.as_of);
  const rep = pickReportedStatus(pr.events, view.status, recordDate ?? '0000', view.status_from?.as_on ?? null, view.as_of);
  if (rep) {
    // the register's target month fills the finish-date tile only when the agency publishes no date; the home and list
    // counts keep the record's own status (as for every register status lead)
    const target = reportTarget(rep.due, sched, view.as_of);
    view.lead = {kind: 'reported', status: rep.status, date: String(rep.event.date).slice(0, 7), precision: 'month', due: rep.due, target, src: rep.event.sources.slice(0, 3), nhai};
    leadStats.reported++;
    if (target) leadStats.reported_target++;
    if (target?.late) leadStats.reported_target_late++;
    return;
  }
  if (view.older || unknown) return;
  // 2. the old contract ended and the balance work was awarded again
  const regAward = view.dates.loa?.date ?? view.dates.appointed?.date ?? null;
  const ended = view.status === 'terminated' || own.some((e) => e.type === 'termination') || costRows.some((r) => r.kind === 'balance_work');
  // an award for the works themselves: not a consultant, right-of-way, survey, toll or maintenance contract on the stretch
  const SIDE_CONTRACT = /\b(securing of row|right of way|consultan|authority engineer|independent engineer|supervision|dpr|feasibility|survey|user fee|toll plaza|o\s*&\s*m\b|maintenance)/i;
  const reawards = own.filter((e) => e.type === 'award' && (!regAward || dayOf(e.date) > addDays(regAward, 180)) && !SIDE_CONTRACT.test(e.quote ?? '')).sort(byDate);
  const re = reawards[reawards.length - 1];
  if (re && ended && (was || view.status === 'terminated')) {
    const amount = costFor(re, ['balance_work', 'awarded_bid', 'epc_contract', 'unspecified']);
    // the builder: the award's own (curated), else the lowest bidder declared shortly before it for the same amount
    const l1For = own.filter((e) => e.type === 'bid_l1' && e.extra?.contractor && e.date <= re.date && daysBetween(dayOf(e.date), dayOf(re.date)) <= 90).sort(byDate).pop();
    const l1Amount = l1For ? costFor(l1For, ['balance_work', 'awarded_bid', 'tender_estimate', 'unspecified']) : null;
    const contractor = companyName(re.extra?.contractor ?? (l1For && (amount === null || l1Amount === null || Math.abs(l1Amount - amount) <= Math.max(1, amount * 0.01)) ? l1For.extra.contractor : null));
    view.lead = {kind: 'reawarded', date: dayOf(re.date), contractor, months: re.extra?.period_months ?? null, amount_cr: amount, src: re.sources.slice(0, 3), nhai};
    leadStats.reawarded++;
    view.status = 'awarded';
    view.late = null;
    view.ready = {kind: 'none', date: null, source: null};
    return;
  }
  // 3. re-tendered: a lowest bidder, no award yet; or just the re-tender
  const lastAward = own.filter((e) => e.type === 'award').sort(byDate).pop();
  const l1 = own.filter((e) => (e.type === 'bid_l1' || (e.type === 'retender' && e.extra?.contractor)) && (!lastAward || e.date > lastAward.date) && (!regAward || dayOf(e.date) > regAward)).sort(byDate).pop();
  if (l1 && (view.status === 'terminated' || (ended && was))) {
    view.lead = {kind: 'l1', date: dayOf(l1.date), date_kind: l1.date_kind, contractor: companyName(l1.extra?.contractor), amount_cr: costFor(l1, ['balance_work', 'awarded_bid', 'tender_estimate', 'unspecified']), src: l1.sources.slice(0, 3), nhai};
    leadStats.l1++;
    if (was) {
      view.late = null;
      view.status = 'terminated';
    }
    return;
  }
  const rt = own.filter((e) => e.type === 'retender' && (!regAward || dayOf(e.date) > regAward)).sort(byDate).pop();
  if (rt && view.status === 'terminated') {
    view.lead = {kind: 'retendered', date: dayOf(rt.date), src: rt.sources.slice(0, 3), nhai};
    leadStats.retendered++;
    return;
  }
  // 4. work done in NHAI's own numbers, not marked complete
  const pct = view.progress?.physical_pct;
  if (was && pct !== null && pct !== undefined && pct >= 99) {
    view.lead = {kind: 'work_done', pct, due: sched, nhai};
    leadStats.work_done++;
    view.status = 'work_done';
    view.late = null;
  }
}

// ---------------------------------------------------------------- details (lazy analyst view)
function stripRich(p) {
  const c = structuredClone(p);
  for (const k of DROP_PROJECT) delete c.project?.[k];
  delete c.llm_usage;
  delete c.review_queue;
  const walk = (o) => {
    if (Array.isArray(o)) return o.forEach(walk);
    if (o && typeof o === 'object') {
      delete o.saved_copy;
      delete o.history_saved_copy;
      for (const v of Object.values(o)) walk(v);
    }
  };
  walk(c);
  for (const s of c.sources ?? []) delete s.detail;
  return c;
}
function buildDetails(view, row, rich) {
  const raw = {...row.raw};
  delete raw.adv_ro_contact_no;
  delete raw.adv_pd_contact_no;
  return {
    id: view.id,
    as_of: AS_OF,
    data_mode: src.mode,
    nhai: {source: {label: src.nhaiSource?.label ?? 'NHAI', url: nhaiRecordUrl(row.upc), layer: src.nhaiSource?.layer ?? null, pulled_at: src.nhaiSource?.pulled_at ?? AS_OF}, fields: raw},
    history: row.history ?? [],
    rich: rich ? stripRich(rich) : null,
  };
}

// ---------------------------------------------------------------- preview selection
function pickPreview() {
  const chosen = new Set([SEED_ID]);
  const by = (st) => projects.filter((p) => p.status === st);
  const near = projects.filter((p) => !p.older && (p.constituencies.some((c) => /^karimnagar$/i.test(c)) || p.districts.some((d) => /^(karimnagar|jagitial|jagtial)$/i.test(d))));
  for (const st of ['uc_late', 'uc_on_time', 'open_pending', 'completed']) {
    const p = near.find((x) => x.status === st && !chosen.has(x.id));
    if (p) chosen.add(p.id);
  }
  const late = by('uc_late').filter((p) => p.geometry_basis === 'route').sort((a, b) => b.late.days - a.late.days);
  chosen.add(late[0].id);
  for (const f of [0.2, 0.5, 0.8]) chosen.add(late[Math.floor(late.length * f)].id);
  const want = {uc_on_time: 2, open_pending: 1, completed: 1, approved: 1, awarded: 1, terminated: 1};
  for (const [st, n] of Object.entries(want)) {
    const pool = by(st).filter((p) => !chosen.has(p.id) && !p.older && p.geometry_basis !== 'none');
    const step = Math.max(1, Math.floor(pool.length / (n + 1)));
    for (let i = 0; i < n && i * step < pool.length; i++) chosen.add(pool[i * step + Math.floor(step / 2)]?.id ?? pool[i].id);
  }
  // corridor examples: one package each (the corridor pages list the rest as "not in this preview")
  for (const id of PREVIEW_PACKAGES) if (projects.some((p) => p.id === id)) chosen.add(id);
  return [...chosen].filter(Boolean);
}
const PREVIEW_CORRIDORS = ['corridor-ahmedabad-dholera', 'corridor-vadodara-mumbai-expressway', 'corridor-delhi-saharanpur-dehradun-expressway', 'corridor-delhi-mumbai-expressway'];
// + state-built expressways (contract 2.8): one opened (with packages), one proposed (the preview has a 200-file budget)
const PREVIEW_PACKAGES = ['nhai-n-01008-01002-gj', 'nhai-n-01001-11007-gj', 'upeida-ganga-expressway', 'upeida-jhansi-link-expressway'];
if (BACKEND && PREVIEW) {
  const dd = existsSync(join(src.dir, 'projects/corridor-delhi-saharanpur-dehradun-expressway.json')) ? readJson(join(src.dir, 'projects/corridor-delhi-saharanpur-dehradun-expressway.json')) : null;
  const pk = dd?.packages?.find((p) => p.status === 'under_construction') ?? dd?.packages?.[0];
  if (pk) PREVIEW_PACKAGES.push(pk.id);
}
const PREVIEW_METRO = ['metro-bmrcl-pink-line', 'metro-bmrcl-purple-line'];
const PREVIEW_CITIES = ['bengaluru'];
const PREVIEW_RAIL = ['rail-ser-narayangarh-bhadrak-3rd-line', 'hsr-nhsrcl-mumbai-ahmedabad-hsr', 'rail-nr-ferozpur-patti-new-line', 'rail-ir-ahmedabad-sarkhej-dholera-semi-high-speed-semi-hsr'];
const PREVIEW_TENDER_STATES = ['telangana'];
const pageIds = PREVIEW ? pickPreview() : projects.filter((p) => !p.list_only).map((p) => p.id);
const seedView = projects.find((p) => p.id === SEED_ID);
if (BACKEND && seedView && SEED_ALIAS !== SEED_ID && !PREVIEW) pageIds.push(SEED_ALIAS); // the showcase's tracker slug also works
const hasPage = new Set(pageIds);

// ---------------------------------------------------------------- corridors, metro, rail, tenders (contract 2.6)
const viewsById = new Map(projects.map((p) => [p.id, p]));
let corridors = [], metro = null, rail = null, tenderSum = null, tenderDir = null, tenderSearch = null;
const pages = {c: [], m: [], mc: [], r: [], t: []};
if (BACKEND && X) {
  corridors = buildCorridors(X, {dir: src.dir, views: viewsById, hasProjectPage: (id) => hasPage.has(id)});
  X.setNoPage(projects.filter((p) => p.list_only).map((p) => p.id));
  const tendersFor = X.tendersByProject(['metro-', 'rrts-', 'rail-', 'hsr-', 'dfc-']);
  metro = buildMetro(X, {dir: src.dir, tendersFor});
  rail = buildRail(X, {dir: src.dir, tendersFor});
  X.checkTenderCounts();
  tenderSum = X.tenderSummary();
  tenderDir = X.tenderDirectory();
  tenderSearch = X.tenderSearchIndex();
  pages.c = (PREVIEW ? corridors.filter((c) => PREVIEW_CORRIDORS.includes(c.id)) : corridors).map((c) => c.slug);
  pages.m = (metro?.lines ?? []).filter((l) => !PREVIEW || PREVIEW_METRO.includes(l.id)).map((l) => l.id);
  pages.mc = (metro?.cities ?? []).filter((c) => !PREVIEW || PREVIEW_CITIES.includes(c.slug)).map((c) => c.slug);
  pages.r = (rail?.views ?? []).filter((r) => !PREVIEW || PREVIEW_RAIL.includes(r.id)).map((r) => r.id);
  pages.t = (tenderSum?.states ?? []).filter((s) => s.name && (!PREVIEW || PREVIEW_TENDER_STATES.includes(s.slug))).map((s) => s.slug);
  // links between them, resolved now that every page set is known
  const cPage = new Set(pages.c), mPage = new Set(pages.m), rPage = new Set(pages.r), mcPage = new Set(pages.mc);
  for (const c of corridors) {
    if (c.parent) c.parent.page = cPage.has(c.parent.slug);
    for (const ch of c.children) ch.page = cPage.has(ch.slug);
    for (const g of c.groups) g.page = g.slug ? cPage.has(g.slug) : false;
    for (const e of c.roster?.found ?? []) e.page = hasPage.has(e.id);
  }
  for (const p of projects) for (const cr of p.crumbs ?? []) cr.page = cPage.has(cr.slug);
  for (const l of metro?.lines ?? []) {
    l.city_page = mcPage.has(l.city_slug);
    if (l.parent) l.parent.page = mPage.has(l.parent.id);
    for (const ch of l.children) ch.page = mPage.has(ch.id);
  }
  void rPage;
}

// ---------------------------------------------------------------- write
rmSync(DATA_OUT, {recursive: true, force: true});
rmSync(PUB_OUT, {recursive: true, force: true});
mkdirSync(join(DATA_OUT, 'projects'), {recursive: true});
mkdirSync(join(PUB_OUT, 'p'), {recursive: true});

for (const p of projects) {
  if (!hasPage.has(p.id)) continue;
  // the stretch block links only to pages this build has (the page body renders in the browser too: no file reads)
  if (p.stretch) {
    p.stretch.lead_page = !!(p.stretch.lead_id && hasPage.has(p.stretch.lead_id));
    for (const o of p.stretch.others ?? []) o.page = hasPage.has(o.id);
  }
  for (const e of p.roster?.found ?? []) e.page = hasPage.has(e.id);
  if (!BACKEND) {
    p.details = `d/p/${p.id}.json`;
    writeFileSync(join(PUB_OUT, 'p', p.id + '.json'), JSON.stringify(details.get(p.id)));
  }
  writeFileSync(join(DATA_OUT, 'projects', p.id + '.json'), JSON.stringify(p));
}
if (hasPage.has(SEED_ALIAS) && seedView && SEED_ALIAS !== SEED_ID)
  writeFileSync(join(DATA_OUT, 'projects', SEED_ALIAS + '.json'), JSON.stringify({...seedView, canonical: SEED_ID}));
if (BACKEND) {
  for (const d of ['corridors', 'metro', 'rail']) mkdirSync(join(DATA_OUT, d), {recursive: true});
  const cSet = new Set(pages.c), mSet = new Set(pages.m), rSet = new Set(pages.r);
  for (const c of corridors) if (cSet.has(c.slug)) writeFileSync(join(DATA_OUT, 'corridors', c.slug + '.json'), JSON.stringify(c));
  for (const l of metro?.lines ?? []) if (mSet.has(l.id)) writeFileSync(join(DATA_OUT, 'metro', l.id + '.json'), JSON.stringify(l));
  mkdirSync(join(DATA_OUT, 'metro-city'), {recursive: true});
  for (const c of metro?.cities ?? []) if (pages.mc.includes(c.slug)) writeFileSync(join(DATA_OUT, 'metro-city', c.slug + '.json'), JSON.stringify({...c, awards: metro.cityAwards?.[c.slug] ?? null, lines: metro.lines.filter((l) => l.city === c.city).map((l) => ({...l, page: mSet.has(l.id)}))}));
  for (const r of rail?.views ?? []) if (rSet.has(r.id)) writeFileSync(join(DATA_OUT, 'rail', r.id + '.json'), JSON.stringify(r));
  // lists for the index pages (every row; links check `pages`)
  const lineRow = (l) => ({id: l.id, name: l.name, short: l.short, city: l.city, city_slug: l.city_slug, state: l.state, system: l.system, status: l.status.key, long: l.status.long, late: l.status.late, late_days: l.status.late_days, open_km: l.facts.open_km, length_km: l.facts.length_km, stations: l.facts.stations, colour: l.colour, route: l.route.status, cost_cr: l.cost?.cost_cr ?? null, cost_scope: l.cost?.scope ?? null, target: l.facts.target, parent: l.parent?.id ?? null, tenders: l.tenders.length});
  writeFileSync(join(DATA_OUT, 'metro.json'), JSON.stringify(metro ? {summary: metro.summary, cities: metro.cities, lines: metro.lines.map(lineRow)} : null));
  const railRow = (r) => ({id: r.id, name: r.name, kind: r.kind, kind_label: r.kind_label, status: r.status.key, states: r.states, late_days: r.late?.days ?? null, length_km: r.facts.length_km, cost_cr: r.cost.cost_cr, combined: !!r.cost.combined, revision: r.cost.revision?.comparable ? r.cost.revision.pct : null, route: r.geometry ? (r.geometry_info?.approximate ? 'approx' : 'exact') : 'none', target: r.facts.target});
  writeFileSync(join(DATA_OUT, 'rail.json'), JSON.stringify(rail ? {summary: rail.summary, rows: rail.views.map(railRow)} : null));
  writeFileSync(join(DATA_OUT, 'tenders.json'), JSON.stringify(tenderSum));
  // every NH in MoRTH's lists (contract 2.20): prepare-seo.mjs gives each its /highways/nh-<n>/ page
  const nhList = PREVIEW ? null : X.nhList();
  if (nhList) writeFileSync(join(DATA_OUT, 'nh.json'), JSON.stringify(nhList));
  writeFileSync(join(DATA_OUT, 'corridors.json'), JSON.stringify(corridors.map((c) => ({slug: c.slug, name: c.name, kind: c.kind, kind_label: c.kind_label, parent: c.parent?.slug ?? null, states: c.states, packages: c.package_count, works: c.rollup.works, parts: c.rollup.parts, late: c.rollup.late, recon: c.recon.some((r) => r.severity === 'conflict'), aliases: c.aliases}))));
  writeFileSync(join(DATA_OUT, 'pages.json'), JSON.stringify({p: pageIds, ...pages}));
  // records only a register lists (NHIDCL's status register, MoSPI's report: `list_only`, no page of their own): the
  // state, NH and hub lists count them like every other record (prepare-seo.mjs browse rows `np`), so a state's
  // "being built" and "late" are counted from the same set as the national ones (05-Dec-2026: 375 records, 219 being
  // built, were in the national totals and in no state's)
  writeFileSync(join(DATA_OUT, 'list-only.json'), JSON.stringify(projects.filter((p) => p.list_only && !hasPage.has(p.id)).map((p) => ({id: p.id, title: p.title ?? p.name, title_k: p.title_k ?? null, nh: p.nh ?? [], states: p.states ?? [], status: p.lead?.kind === 'opened' && p.lead.flip ? 'opened' : p.status, length_km: p.length_km ?? null, district: p.area?.district ?? null, older: !!p.older, late_days: p.late?.days ?? null, wc: p.wc ?? null}))));
  // "What changed recently" (home strip and /changes/): the change feed's headline entries (backend
  // changes_export.py: an official or verified source, one entry per event, dated by the event or its source, never
  // by the build), newest first. Read at build time: the list is in the page's HTML, no request from the browser.
  {
    const cf = existsSync(join(src.dir, 'changes', 'recent.json')) ? readJson(join(src.dir, 'changes', 'recent.json')) : null;
    const pSet = new Set(pageIds);
    const hrefOf = (e) =>
      e.kind === 'corridor' ? (cSet.has(e.id.replace(/^corridor-/, '')) ? `/c/${e.id.replace(/^corridor-/, '')}/` : null)
      : e.kind === 'metro' ? (mSet.has(e.id) ? `/m/${e.id}/` : null)
      : e.kind === 'rail' ? (rSet.has(e.id) ? `/r/${e.id}/` : null)
      : pSet.has(e.id) ? `/p/${e.id}/` : null;
    const hostOf = (u) => {
      try {
        return new URL(u).hostname.replace(/^www\./, '');
      } catch {
        return '';
      }
    };
    const day = (d) => (d.length === 7 ? d + '-00' : d);
    // the entry's sentence (strings.en.json "changes.*": `tkey` + params; an entry's own `key` is its id)
    // the page's short title as a sentence ("{name} · Package {n}": changes.name.*), when the export structures it
    const nameMsg = (e) => (e.name_i18n?.key ? {name_msg: bm(e.name, e.name_i18n)} : {});
    const changeMsg = (e) => bm({tkey: e.tkey, params: e.params ?? {}, args: e.args, count: e.count, text: e.text ?? '', text_i18n: e.text_i18n}) ?? {text: ''};
    const rows = (cf?.entries ?? [])
      // inside the window by its own date: a correction recorded this month about an opening of 2018 is not "recent"
      .filter((e) => e.headline && e.tier !== 'reported' && e.date && e.date <= cf.today && e.url && (!cf.since || e.date >= cf.since.slice(0, e.date.length)))
      .sort((a, b) => day(b.date).localeCompare(day(a.date)) || b.seen.localeCompare(a.seen) || a.key.localeCompare(b.key))
      .map((e) => ({key: e.key, date: e.date, type: e.type, kind: e.kind, name: e.name, ...nameMsg(e), msg: changeMsg(e), href: hrefOf(e), url: e.url, host: hostOf(e.url), tier: e.tier, st: Array.isArray(e.states) ? e.states : []}));
    // contract 2.18: entries a news outlet reports and no official source confirms yet. Never a headline: they go to
    // their own folded list on /changes/ only (not the home strip, not the feeds), each with who reported it.
    const reported = (cf?.entries ?? [])
      .filter((e) => e.tier === 'reported' && !e.headline && !e.via && e.date && e.date <= cf.today && e.url && (!cf.since || e.date >= cf.since.slice(0, e.date.length)))
      .sort((a, b) => day(b.date).localeCompare(day(a.date)) || b.seen.localeCompare(a.seen) || a.key.localeCompare(b.key))
      .map((e) => ({key: e.key, date: e.date, type: e.type, kind: e.kind, name: e.name, ...nameMsg(e), msg: changeMsg(e), href: hrefOf(e), url: e.url, host: e.reported_by ?? hostOf(e.url), tier: 'reported', st: Array.isArray(e.states) ? e.states : []}));
    // the home strip: the newest 8, with at most 3 new tenders among them (tenders are the bulk of any week)
    const home = [];
    let tn = 0;
    for (const r of rows) {
      if (r.type === 'tender' && ++tn > 3) continue;
      home.push(r.key);
      if (home.length === 8) break;
    }
    writeFileSync(join(DATA_OUT, 'changes.json'), JSON.stringify({as_of: cf?.today ?? AS_OF, since: cf?.since ?? null, window_days: cf?.window_days ?? null, total: rows.length, home, rows: rows.slice(0, CHANGES_MAX), reported: reported.slice(0, 100)}));
    console.log(`prepare-data: changes ${rows.length} headline entries of ${cf?.entries?.length ?? 0} (${rows.filter((r) => r.type !== 'tender').length} not tenders); page shows ${Math.min(rows.length, CHANGES_MAX)}`);
  }
  // browser-side layers and directories (lazy)
  if (metro) writeFileSync(join(PUB_OUT, 'metro.json'), JSON.stringify({attribution: metro.summary.attribution, ...metro.layer}));
  if (rail) writeFileSync(join(PUB_OUT, 'rail.json'), JSON.stringify(rail.layer));
  // fast trains (HSR, semi-high-speed, Namo Bharat RRTS): their own small layer, so the "Fast trains" filter loads
  // neither the rail nor the metro file. lines [id, name, 'rail' | 'metro', status key, approximate, late, parts 1e4]
  const fastLines = [...(rail?.fast.lines ?? []), ...(metro?.fast.lines ?? [])];
  if (fastLines.length) writeFileSync(join(PUB_OUT, 'fast.json'), JSON.stringify({attribution: metro?.summary.attribution ?? '© OpenStreetMap contributors', lines: fastLines, stations: metro?.fast.stations ?? []}));
  if (tenderDir) writeFileSync(join(PUB_OUT, 'tenders.json'), JSON.stringify(tenderDir));
  // contract 2.46: the Railway Board's Pink Book 2024-25 (pinkbook/index.json + works.json): the page's numbers and its
  // biggest works (.data/pinkbook.json, /tenders/pink-book/) and every work for its list (d/pinkbook.json); a work
  // links its rail page only when this build has that page
  const pb = preparePinkBook(src.dir, new Set(pages.r));
  if (pb) {
    writeFileSync(join(DATA_OUT, 'pinkbook.json'), JSON.stringify(pb.summary));
    writeFileSync(join(PUB_OUT, 'pinkbook.json'), JSON.stringify(pb.list));
    console.log(`prepare-data: d/pinkbook.json ${pb.list.rows.length} works, ${pb.summary.totals.linked} on a rail page`);
  }
  // /tenders/ search: every tender in one lazily loaded file (kept under ~9 MB raw, ~1.5 MB gzipped, since the readable
  // English titles of contract 2.34 joined it; one file for the 20k-file limit)
  if (tenderSearch) {
    // the readable titles of each other language (contract 2.34: hi; 2.36: bn mr te ta gu) in their own file,
    // d/tsearch-<lang>.json, fetched by that language's pages only
    const {local, ...ix} = tenderSearch;
    const body = JSON.stringify(ix);
    writeFileSync(join(PUB_OUT, 'tsearch.json'), body);
    const sizes = [];
    for (const [l, titles] of Object.entries(local ?? {})) {
      if (l !== 'hi' && !titles.some(Boolean)) continue; // no titles in that language in this export
      // (the Hindi file keeps its 2.34 key `hi`; the others name theirs `titles`)
      const b = JSON.stringify({as_of: ix.as_of, n: ix.rows.length, [l === 'hi' ? 'hi' : 'titles']: titles});
      writeFileSync(join(PUB_OUT, `tsearch-${l}.json`), b);
      sizes.push(`${l} ${(b.length / 1e6).toFixed(2)} MB`);
    }
    console.log(`prepare-data: d/tsearch.json ${tenderSearch.rows.length} tenders, ${(body.length / 1e6).toFixed(2)} MB; d/tsearch-<lang>.json ${sizes.join(', ')}`);
    if (body.length > 9e6) console.warn('prepare-data: d/tsearch.json is over 9 MB: shorten fields or split it by sector');
  }
}

const sIdx = Object.fromEntries(STATUS_KEYS.map((k, i) => [k, i]));
// records on one stretch (stretch_groups.py, 2.22): one line per stretch, the lead's; when the lead has no line of
// its own (no route, no approximate one), the first member that has one is drawn for it. `drawnOf`: group -> the
// record drawn (or, with no line at all, the lead): the search rows point the others at it (map card, place lists)
const hasLine = (p) => !!(p.geometry ?? p.approx?.geometry) && !(BACKEND && p.older);
const drawnOf = new Map();
for (const p of projects) if (p.stretch?.grp && p.stretch.lead && hasLine(p)) drawnOf.set(p.stretch.grp, p.id);
for (const p of projects) if (p.stretch?.grp && !drawnOf.has(p.stretch.grp) && hasLine(p)) drawnOf.set(p.stretch.grp, p.id);
for (const p of projects) if (p.stretch?.grp && p.stretch.lead && !drawnOf.has(p.stretch.grp)) drawnOf.set(p.stretch.grp, p.id);
const underOf = (p) => (p.stretch?.grp && drawnOf.has(p.stretch.grp) && drawnOf.get(p.stretch.grp) !== p.id ? drawnOf.get(p.stretch.grp) : '');
const lineFeatures = {as_of: AS_OF, ids: [], s: [], a: [], x: [], m: [], g: []}; // x: 1 = expressway package, m: 1 = maintenance-type (map filters)
const lineStats = {drawn: 0, hidden_in_group: 0, maint_drawn: 0, stand_in: 0};
for (const p of projects) {
  if (underOf(p) && hasLine(p)) {
    lineStats.hidden_in_group++;
    continue;
  }
  if (p.stretch?.grp && !p.stretch.lead && hasLine(p)) lineStats.stand_in++;
  // a package with no published route but an approximate line from its corridor's chainage (view.approx, the dashed
  // line on its own and its corridor's page) is drawn too, flagged a: 1, so the national map has no gap where it is
  const geometry = p.geometry ?? p.approx?.geometry ?? null;
  if (!geometry) continue;
  if (BACKEND && p.older) continue; // MoRTH / NHIDCL come from the backend's routes.pmtiles
  const q = (pt) => [Math.round(pt[0] * 1000), Math.round(pt[1] * 1000)];
  let parts;
  if (geometry.type === 'Point') parts = [q(geometry.coordinates)];
  else {
    const lines = geometry.type === 'LineString' ? [geometry.coordinates] : geometry.coordinates;
    const len = (l) => l.reduce((a, pt, k) => (k ? a + Math.hypot(pt[0] - l[k - 1][0], pt[1] - l[k - 1][1]) : 0), 0);
    let keep = lines.filter((l) => lines.length === 1 || len(l) > 0.004);
    if (!keep.length) keep = [lines.reduce((a, b) => (len(a) > len(b) ? a : b))];
    parts = keep.map((l) => simplify(l, p.geometry && p.geometry_basis === 'route' ? 0.0025 : 0).map(q).flat()).filter((f) => f.length >= 4);
  }
  lineFeatures.ids.push(p.id);
  lineFeatures.s.push(sIdx[p.status]);
  lineFeatures.a.push(p.geometry && p.geometry_basis === 'route' ? 0 : 1);
  lineFeatures.x.push(p.expressway ? 1 : 0);
  // a maintenance, safety or other contract that leads its stretch (no construction record covers it): off the
  // default Highways view, behind the "Maintenance" chip
  const m = p.wc && p.wc !== 'construction' ? 1 : 0;
  lineFeatures.m.push(m);
  lineStats.drawn++;
  if (m) lineStats.maint_drawn++;
  lineFeatures.g.push(geometry.type === 'Point' ? parts[0] : parts);
}
console.log(`prepare-data: lines.json ${lineStats.drawn} highway lines (${lineStats.maint_drawn} behind the Maintenance chip; ${lineStats.stand_in} drawn for a lead with no line), ${lineStats.hidden_in_group} not drawn: their stretch is drawn as another record`);
writeFileSync(join(PUB_OUT, 'lines.json'), JSON.stringify(lineFeatures));

// search index
const states = existsSync(join(ROOT, 'public/geo/states.json')) ? readJson(join(ROOT, 'public/geo/states.json')) : [];
const stateBox = new Map(states.map((s) => [s.name.toLowerCase(), s.bbox]));
const searchProjects = projects.map((p) => [
  p.id,
  p.name.length > 110 ? p.name.slice(0, 107).replace(/\s+\S*$/, '') + '…' : p.name,
  sIdx[p.status],
  p.late?.days ?? null,
  p.cost.headline?.amount_inr ?? null,
  p.progress?.physical_pct ?? null,
  p.nh.join(','),
  p.states.join(', '),
  hasPage.has(p.id) ? 1 : 0,
  p.dq ? 1 : 0,
  p.older ? 1 : 0,
  p.title && p.title !== p.name ? p.title : '',
  p.subtitle ?? '',
  p.lead?.kind ?? '',
  p.lead?.kind === 'opened' ? p.lead.delay : null,
  p.expressway ? 1 : 0, // the map's Expressways filter (contract 2.7); the place view groups by it
  p.lead?.kind === 'opened' ? dayOf(p.lead.first) : null, // first verified opening (place view: "opened since …")
  p.wc && p.wc !== 'construction' ? p.wc[0] : '', // not a construction contract: m maintenance, s safety, o other (2.22)
  underOf(p), // on a stretch drawn as another record: that record ('' when alone or drawn itself)
  Number(String(p.dates?.loa?.date ?? p.dates?.scheduled_completion?.date ?? '').slice(0, 4)) || null, // award (else due) year
]);
const places = new Map();
const addPlace = (t, n, s, i, box) => {
  const k = t + '|' + n.toLowerCase() + '|' + (s ?? '').toLowerCase();
  let pl = places.get(k);
  if (!pl) places.set(k, (pl = {t, n, s, b: null, p: []}));
  pl.p.push(i);
  pl.b = mergeBbox(pl.b, box);
};
projects.forEach((p, i) => {
  const box = p.bbox;
  for (const s of p.states) addPlace('state', s, undefined, i, box);
  for (const d of p.districts) addPlace('district', d, p.states[0], i, box);
  for (const c of p.constituencies) {
    const pt = pcPoint(c); // the seat's centre frames the camera; it is never drawn as a project
    addPlace('pc', c, p.states[0], i, pt ? mergeBbox(box, [pt[0] - 0.25, pt[1] - 0.25, pt[0] + 0.25, pt[1] + 0.25]) : box);
  }
  for (const n of p.nh_places ?? p.nh.map((x) => 'NH ' + x)) addPlace('nh', n, undefined, i, box);
});
const placeList = [...places.values()]
  .map((pl) => {
    let b = pl.t === 'state' ? stateBox.get(pl.n.toLowerCase()) ?? pl.b : pl.b;
    if (!b && pl.s) b = stateBox.get(pl.s.toLowerCase()) ?? null;
    // an MP seat's centre (NHAI's Parliament_Centroid_Points): the place view matches rail and metro routes around it
    const pt = pl.t === 'pc' ? pcPoint(pl.n) : null;
    return {...pl, b: b ? b.map((v) => round(v, 1000)) : null, s: pl.s || undefined, ...(pt ? {c: [round(pt[0], 1000), round(pt[1], 1000)]} : {})};
  })
  .filter(Boolean);

// ---------------------------------------------------------------- cities and towns (GeoNames, via the backend)
// d/places.json: columnar, in label priority order (index = priority), read lazily by the map. Each place has the
// zoom from which its label may show (z); collision decides the rest. Search reads the same file (type 'city'): the
// browser lists the projects whose route passes within r km, plus, for a district headquarters, its district's.
const placesPath = BACKEND ? join(src.dir, src.index.files?.geo?.places?.path ?? 'geo/places.geojson') : null;
const placeFc = placesPath && existsSync(placesPath) ? readJson(placesPath) : null;
let placeCount = 0;
if (placeFc) {
  const KIND = {PPLC: 0, PPLA: 1, PPLA2: 2};
  const rows = placeFc.features
    .filter((f) => f.geometry?.type === 'Point' && f.properties?.name)
    .map((f) => {
      const pr = f.properties;
      const pop = pr.pop ?? 0;
      const k = KIND[pr.code] ?? 3;
      // label tiers: national view = national + state capitals and 1M+ cities; then 500k+ (z5), 100k+ (z6),
      // district HQs and 50k+ (z7.5), 20k+ (z8)
      const z = k <= 1 || pop >= 1e6 ? 0 : pop >= 5e5 ? 5 : pop >= 1e5 ? 6 : k === 2 || pop >= 5e4 ? 7.5 : 8;
      // size class: 0 national capital, 1 state capital, 2 city 1M+, 3 city 100k+, 4 town
      const c = k === 0 ? 0 : k === 1 ? 1 : pop >= 1e6 ? 2 : pop >= 1e5 ? 3 : 4;
      return {n: pr.name, names: pr.names ?? {}, x: f.geometry.coordinates[0], y: f.geometry.coordinates[1], pop, k, z, c, s: pr.state ?? null};
    })
    .sort((a, b) => a.z - b.z || a.c - b.c || b.pop - a.pop);
  const stateNames = [...new Set(rows.map((r) => r.s).filter(Boolean))].sort();
  const sI = new Map(stateNames.map((n, i) => [n, i]));
  const out = {
    attribution: placeFc.source?.attribution ?? 'Places: GeoNames (CC BY 4.0)',
    licence: placeFc.source?.licence ?? 'CC BY 4.0',
    states: stateNames,
    n: rows.map((r) => r.n),
    xy: rows.flatMap((r) => [Math.round(r.x * 1e4), Math.round(r.y * 1e4)]),
    z: rows.map((r) => r.z),
    c: rows.map((r) => r.c),
    k: rows.map((r) => r.k),
    r: rows.map((r) => (r.pop >= 1e6 ? 30 : r.pop >= 1e5 ? 20 : 15)), // search radius, km
    s: rows.map((r) => (r.s ? sI.get(r.s) : -1)),
    // the names in the site's other languages are in their own files (below): English pages never load them
    names: {},
  };
  writeFileSync(join(PUB_OUT, 'places.json'), JSON.stringify(out));
  // d/places-<lang>.json: each place's name in that language ({index: name}, sparse; contract 2.36: the checked names
  // of the export's i18n step, official where an official source gives one), read by the map on that language's pages
  for (const l of ['hi', 'bn', 'mr', 'te', 'ta', 'gu']) {
    const names = Object.fromEntries(rows.flatMap((r, i) => (r.names[l] ? [[i, r.names[l]]] : [])));
    const f = join(PUB_OUT, `places-${l}.json`);
    if (Object.keys(names).length) writeFileSync(f, JSON.stringify({n: rows.length, names}));
    else if (existsSync(f)) rmSync(f);
  }
  placeCount = rows.length;

}
const searchExtra = {};
if (BACKEND) {
  const cSet = new Set(pages.c), mSet = new Set(pages.m), mcSet = new Set(pages.mc), rSet = new Set(pages.r);
  const short = (s, n = 110) => (s.length > n ? s.slice(0, n - 3).replace(/\s+\S*$/, '') + '…' : s);
  // corridors: [slug, name, aliases joined by "|", kind, states, page, under construction, late, parent name]
  searchExtra.corridors = corridors.map((c) => {
    const row = X.corridorRow.get(c.id);
    const uc = c.rollup.parts.find((x) => x.k === 'under_construction');
    return [c.slug, c.name, (row?.aliases ?? []).join('|'), c.kind, c.states.join(', '), cSet.has(c.slug) ? 1 : 0, c.rollup.works, uc?.late ?? 0, c.parent?.name ?? ''];
  });
  // metro lines: [id, name, city, status, page, late, colour, system, cat, late days, last opening, open km, length km,
  // city slug]; the last four feed the place view ("opened since …", "12 of 20 km running")
  const lastOpened = (l) => l.sections.map((s) => dayOf(s.date)).filter(Boolean).sort().pop() ?? null;
  searchExtra.metro = (metro?.lines ?? []).map((l) => [l.id, l.name, l.city, l.status.key, mSet.has(l.id) ? 1 : 0, l.status.late ? 1 : 0, l.colour ?? '', l.system, l.cat, l.status.late_days ?? null, lastOpened(l), l.facts.open_km ?? null, l.facts.length_km ?? null, l.city_slug]);
  // metro cities: [slug, city, state, lines, page, systems]
  searchExtra.cities = (metro?.cities ?? []).map((c) => [c.slug, c.city, c.state, c.lines, mcSet.has(c.slug) ? 1 : 0, c.systems.join('|')]);
  // rail: [id, name, states, status, page, kind label, late days, cost ₹ crore (not a combined approval), cat, districts]
  searchExtra.rail = (rail?.views ?? []).map((r) => [r.id, short(r.name), r.states.join(', '), r.status.key, rSet.has(r.id) ? 1 : 0, r.kind_label?.text ?? '', r.late?.days ?? null, r.cost.combined ? null : r.cost.cost_cr ?? null, r.cat, (r.districts ?? []).join('|')]);
}
writeFileSync(join(PUB_OUT, 'search.json'), JSON.stringify({as_of: AS_OF, projects: searchProjects, places: placeList, ...searchExtra}));

// d/near.json: what the place view adds to the search index, loaded only when a place is open: contract awards. Metro:
// the latest rows per city from the corporations' awarded-tenders pages (metro/awards.json, official). Highways: the
// award events that pass the evidence gate (a lowest bid is not an award), keyed by project id.
{
  const near = {as_of: AS_OF, metro: [], hw: {}};
  if (BACKEND && metro) {
    const mcSet = new Set(pages.mc), mSet = new Set(pages.m);
    const lineName = new Map(metro.lines.map((l) => [l.id, l.short]));
    for (const c of metro.cities) {
      const aw = metro.cityAwards?.[c.slug];
      if (!aw?.rows.length) continue;
      const rows = [...aw.rows].sort((a, b) => String(b.date ?? '').localeCompare(String(a.date ?? ''))).slice(0, 8);
      // [date, contractor, work (cut), value ₹ crore, incl. GST, line id (with a page), line name, source url, read on]
      near.metro.push({city: c.city, slug: c.slug, page: mcSet.has(c.slug) ? 1 : 0, n: aw.count, corp: aw.corps.join(', '), rows: rows.map((a) => [a.date, companyName(a.contractor) ?? (nameWithheld(a.contractor) ? WITHHELD : ''), a.what.length > 110 ? a.what.slice(0, 107).replace(/\s+\S*$/, '') + '…' : a.what, a.value_inr ? Math.round(a.value_inr / 1e5) / 100 : null, a.incl_gst, a.line && mSet.has(a.line) ? a.line : '', a.line ? lineName.get(a.line) ?? '' : '', a.src?.url ?? null, a.src?.date ?? null].map((x) => x ?? null))});
    }
  }
  for (const p of projects) {
    if (p.older) continue;
    const rows = (p.events_log ?? []).filter((e) => e.firm && e.type === 'award' && e.date && e.sources?.length);
    if (!rows.length) continue;
    const L = p.lead?.kind === 'reawarded' ? p.lead : null;
    // [date, contractor, amount ₹ crore, source url, source label, source date]
    near.hw[p.id] = rows.map((e) => {
      const s = e.sources[0];
      const same = L && dayOf(L.date) === dayOf(e.date);
      return [dayOf(e.date), same ? L.contractor : null, same ? L.amount_cr : null, s.url ?? null, s.label ?? null, s.date ?? null];
    });
  }
  writeFileSync(join(PUB_OUT, 'near.json'), JSON.stringify(near));
}

// summary (inlined into the home page at build time)
// MoRTH / NHIDCL records (2016–18) stay off the national picture; a state expressway whose packages are listed is
// counted through its packages (its own row carries the route and the page)
const national = projects.filter((p) => !p.older && !p.pkg_parent);
// one definition of "being built" and "late" (src/lib/status.ts isBuilding, contract 2.22): construction contracts
// only. A maintenance, safety or other contract (stretch_groups.py `wc`) that is running is counted apart
// (`other_work`), never as being built or late, here, on the hubs (browse rows `w`) and on the agency pages.
const notBuild = (p) => !!p.wc && p.wc !== 'construction';
const running = (p) => notBuild(p) && UC.includes(p.status);
const counts = Object.fromEntries(STATUS_KEYS.map((k) => [k, 0]));
for (const p of national) if (!running(p)) counts[p.status]++;
const otherWork = {running: 0, maintenance: 0, safety: 0, other: 0, total: 0};
for (const p of national) if (notBuild(p)) (otherWork.total++, (otherWork[p.wc] = (otherWork[p.wc] ?? 0) + 1), running(p) && otherWork.running++);
// the home headline ("N of M NHAI highway projects being built are past their scheduled completion date") and its
// late-by figures stay as they were: MoRTH / NHIDCL records that now count as normal records (a sourced status) are
// in `counts`, the lists and the map, but not in the headline's two numbers
const headline = national.filter((p) => p.agency !== 'MoRTH' && p.agency !== 'NHIDCL');
const hCounts = Object.fromEntries(STATUS_KEYS.map((k) => [k, 0]));
for (const p of headline) if (!running(p)) hCounts[p.status]++;
// the living map's time machine (scripts/prepare-shell.mjs): each headline record's scheduled date (NHAI) and whether
// it is late today, so the replay's count is the headline's own set (construction contracts only, 2.22)
writeFileSync(join(DATA_OUT, 'headline-due.json'), JSON.stringify(headline.filter((p) => UC.includes(p.status) && !running(p)).map((p) => [p.dates?.scheduled_completion?.date ?? null, p.status === 'uc_late' ? 1 : 0])));
const lateDays = headline.filter((p) => p.late && !running(p)).map((p) => p.late.days).sort((a, b) => a - b);
// the hero counts come from the views, after the verified events and the work-done rule (deriveLead) have had their
// say; the backend's own NHAI-only counts are kept for the log
const median = lateDays.length ? (lateDays.length % 2 ? lateDays[(lateDays.length - 1) / 2] : Math.round((lateDays[lateDays.length / 2 - 1] + lateDays[lateDays.length / 2]) / 2)) : null;
const excluded = {opened: headline.filter((p) => p.lead?.kind === 'opened' && p.lead.flip).length, work_done: hCounts.work_done ?? 0, reawarded: headline.filter((p) => p.lead?.kind === 'reawarded' && ['uc_late', 'uc_on_time'].includes(p.lead.nhai?.status)).length, l1: national.filter((p) => p.lead?.kind === 'l1' && p.lead.nhai?.status !== 'terminated').length};
const olderCount = projects.filter((p) => p.older).length;
const cue_examples = {};
const cue_states = {};
for (const cue of CUES) {
  const ps = national.filter((p) => cue.statuses.includes(p.status) && !running(p));
  const ordered = cue.key === 'late' ? [...ps].sort((a, b) => b.late.days - a.late.days) : [...ps].sort((a, b) => Number(hasPage.has(b.id)) - Number(hasPage.has(a.id)) || (b.cost.headline?.amount_inr ?? 0) - (a.cost.headline?.amount_inr ?? 0));
  cue_examples[cue.key] = ordered.slice(0, 3).map((p) => ({id: p.id, name: p.title ?? p.name, lateDays: p.late?.days ?? null, page: hasPage.has(p.id)}));
  const st = new Map();
  for (const p of ps) for (const s of p.states) st.set(s, (st.get(s) ?? 0) + 1);
  cue_states[cue.key] = [...st.entries()].sort((a, b) => b[1] - a[1]).slice(0, 5).map(([state, n]) => ({state, n}));
}
let bbox = null;
for (const p of projects) bbox = mergeBbox(bbox, p.bbox);
const geoCount = {route: 0, approximate: 0, none: 0};
for (const p of projects) geoCount[p.geometry_basis === 'route' ? 'route' : p.geometry_basis === 'none' ? 'none' : 'approximate']++;
const summary = {
  as_of: AS_OF,
  generated_at: new Date().toISOString(),
  data_mode: src.mode,
  total: national.length,
  all_total: projects.length,
  older: olderCount,
  counts,
  uc_total: hCounts.uc_late + hCounts.uc_on_time,
  uc_late: hCounts.uc_late,
  with_status: {n: national.length - headline.length, uc_total: counts.uc_late + counts.uc_on_time - hCounts.uc_late - hCounts.uc_on_time, uc_late: counts.uc_late - hCounts.uc_late}, // MoRTH / NHIDCL records with a sourced status
  nhai_only: BACKEND ? {uc_total: src.index.late?.under_construction ?? null, uc_late: src.index.late?.count ?? null} : null,
  excluded,
  other_work: otherWork,
  late_median_days: median,
  late_over_year: lateDays.filter((d) => d >= 365).length,
  bbox,
  cue_examples,
  cue_states,
  sources: [
    sourceFor('nhai', src.nhaiSource?.url ?? null, src.nhaiSource?.pulled_at ?? AS_OF, src.nhaiSource?.label ?? 'NHAI project data', false),
    sourceFor('nhai', src.placesSource?.url ?? null, src.placesSource?.pulled_at ?? AS_OF, src.placesSource?.label ?? 'NHAI constituency centres', false),
  ],
  seed_id: SEED_ID,
  showcase: [SEED_ID, ...pageIds.filter((x) => x !== SEED_ID).slice(0, 4)].map((id) => ({id, name: projects.find((p) => p.id === id)?.name ?? id})),
  geometry: geoCount,
  agencies: BACKEND ? src.index.totals?.by_agency ?? null : {NHAI: projects.length},
  agency_freshness: BACKEND ? src.index.freshness?.agencies ?? null : null,
  // the years the older records themselves were last updated (2016-18), not every agency's newest register (2026)
  older_years: BACKEND
    ? (() => {
        const ys = projects.filter((p) => p.older && p.record_updated).map((p) => Number(p.record_updated.slice(0, 4))).filter((y) => y > 1990);
        return ys.length ? [Math.min(...ys), Math.max(...ys)] : null;
      })()
    : null,
  late_caveat: BACKEND ? src.index.late?.caveat ?? null : null,
};
summary.state_count = new Set(national.flatMap((p) => p.states)).size;
// contract 2.35: Parliament's state-wise count of national highway works under construction (index.official), shown
// beside ours on the home page, the state hubs and /highways/<state>/
const officialUc = BACKEND ? src.index.official?.nh_under_construction ?? null : null;
summary.official_uc = officialUc ? {n: officialUc.total.n, km: officialUc.total.km, source: officialUc.source} : null;
writeFileSync(join(DATA_OUT, 'official.json'), JSON.stringify(officialUc));
if (BACKEND) {
  summary.metro = metro?.summary ?? null;
  summary.rail = rail ? {...rail.summary, states: undefined, sources: undefined} : null;
  summary.tenders = tenderSum ? {as_of: tenderSum.as_of, live: tenderSum.totals.live, extended: tenderSum.totals.extended, median_slip: tenderSum.totals.days_slipped_median, top: tenderSum.most_extended.slice(0, 5), states: tenderSum.states.filter((s) => s.name).length} : null;
  summary.corridors = {count: corridors.length, top_level: corridors.filter((c) => !c.parent).length, approx: projects.filter((p) => p.approx).length};
  summary.evidence = X.stats;
}
// map filters (home chip bar): projects in each category and how many of them are drawn on the national map
{
  const drawnIds = new Set(lineFeatures.ids);
  const hw = national;
  const xw = hw.filter((p) => p.expressway);
  // a state expressway's packages have no route of their own: they are drawn when their expressway is
  for (const p of projects) if (p.state_agency && drawnIds.has(p.id)) drawnIds.add(p.expressway_unit);
  for (const p of hw) if (p.state_agency && drawnIds.has(p.expressway_unit)) drawnIds.add(p.id);
  const cnt = (list, drawn) => ({n: list.length, drawn});
  const railNot = (rail?.views ?? []).filter((v) => v.cat !== 'fast');
  const metroNot = (metro?.lines ?? []).filter((l) => l.cat !== 'fast');
  // roads and expressways: construction contracts (and records not classified); the Maintenance chip: maintenance,
  // safety and other contracts (drawn only where they lead their stretch: no construction record covers it)
  const maint = hw.filter((p) => notBuild(p));
  const main = hw.filter((p) => !notBuild(p));
  const mainXw = main.filter((p) => p.expressway);
  summary.map = {
    roads: cnt(main.filter((p) => !p.expressway), main.filter((p) => !p.expressway && drawnIds.has(p.id)).length),
    expressways: {...cnt(mainXw, mainXw.filter((p) => drawnIds.has(p.id)).length), units: new Set(xw.map((p) => p.expressway_unit ?? p.id)).size},
    ...(maint.length ? {maint: cnt(maint, maint.filter((p) => drawnIds.has(p.id)).length)} : {}),
    rail: cnt(railNot, rail?.layer.ids.length ?? 0),
    metro: cnt(metroNot, metro?.layer.lines.length ?? 0),
    fast: cnt([...(rail?.views ?? []).filter((v) => v.cat === 'fast'), ...(metro?.lines ?? []).filter((l) => l.cat === 'fast')], (rail?.fast.lines.length ?? 0) + (metro?.fast.lines.length ?? 0)),
  };
}
writeFileSync(join(DATA_OUT, 'summary.json'), JSON.stringify(summary));
// every highway record's status as the home page counts it, for the agency pages (prepare-firms.mjs: one definition
// of being built and late): [id, status, days late, w (m / s / o: not construction), older]
writeFileSync(join(DATA_OUT, 'hw-status.json'), JSON.stringify({as_of: AS_OF, rows: projects.map((p) => [p.id, p.status, p.late?.days ?? null, p.wc && p.wc !== 'construction' ? p.wc[0] : '', p.older ? 1 : 0])}));

// India silhouette for first paint (SoI land, Web Mercator, framed exactly like the map's fitBounds of INDIA)
const loPath = join(ROOT, 'public/geo/india-lo.geojson');
if (existsSync(loPath)) {
  const INDIA = [68.1, 6.7, 97.45, 37.1];
  const my = (lat) => Math.log(Math.tan(Math.PI / 4 + (lat * Math.PI) / 360));
  const W = 1000;
  const k = W / (((INDIA[2] - INDIA[0]) * Math.PI) / 180);
  const H = (my(INDIA[3]) - my(INDIA[1])) * k;
  const px = ([x, y]) => [(((x - INDIA[0]) * Math.PI) / 180) * k, (my(INDIA[3]) - my(y)) * k];
  const lo = readJson(loPath);
  const parts = [];
  for (const f of lo.features) {
    if (f.properties?.layer !== 'land') continue;
    const polys = f.geometry.type === 'Polygon' ? [f.geometry.coordinates] : f.geometry.coordinates;
    for (const poly of polys) {
      const ring = poly[0].map(px);
      let area = 0;
      for (let i = 0, j = ring.length - 1; i < ring.length; j = i++) area += (ring[j][0] + ring[i][0]) * (ring[j][1] - ring[i][1]);
      if (Math.abs(area / 2) < 6) continue;
      const pts = simplify(ring, 1.1);
      if (pts.length < 3) continue;
      parts.push('M' + pts.map(([x, y]) => x.toFixed(0) + ' ' + y.toFixed(0)).join('L') + 'Z');
    }
  }
  writeFileSync(join(DATA_OUT, 'silhouette.json'), JSON.stringify({d: parts.join(''), viewBox: `0 0 ${W} ${H.toFixed(0)}`}));
}
writeFileSync(join(DATA_OUT, 'ids.json'), JSON.stringify(pageIds));
writeFileSync(join(DATA_OUT, 'meta.json'), JSON.stringify({preview: PREVIEW, data_mode: src.mode, as_of: AS_OF, pages: pageIds.length}));

const size = (p) => (readFileSync(p).length / 1024).toFixed(0) + ' KB';
console.log(
  `prepare-data: ${src.mode} data as of ${AS_OF}; ${projects.length} projects, ${pageIds.length} pages${PREVIEW ? ' (preview)' : ''}; ` +
    `late ${summary.uc_late}/${summary.uc_total} (headline; MoRTH / NHIDCL with a sourced status: ${summary.with_status.uc_late}/${summary.with_status.uc_total}; NHAI only: ${summary.nhai_only?.uc_late}/${summary.nhai_only?.uc_total}; not counted: ${JSON.stringify(excluded)}; leads ${JSON.stringify(leadStats)}); lines.json ${size(join(PUB_OUT, 'lines.json'))}, search.json ${size(join(PUB_OUT, 'search.json'))}` +
    (placeCount ? `, places.json ${size(join(PUB_OUT, 'places.json'))} (${placeCount} places)` : ', no places'),
);
if (PREVIEW) console.log('preview pages:', pageIds.join(' '));
if (BACKEND)
  console.log(
    `prepare-data: ${corridors.length} corridors (${pages.c.length} pages), ${metro?.lines.length ?? 0} metro lines (${pages.m.length} pages, ${pages.mc.length} city pages), ` +
      `${rail?.views.length ?? 0} rail projects (${pages.r.length} pages), ${pages.t.length} tender state pages; evidence gate: ${X.stats.firm} of ${X.stats.events} sourced events may feed the story ` +
      `(${JSON.stringify(X.stats.why)}), ${X.stats.held} of ${X.stats.lines} story lines held back, ${X.stats.unmatched} event lines unmatched; reconciliation notes up top: ${X.stats.recon_shown} of ${X.stats.recon}`,
  );
void addDays;

/** The Pink Book (contract 2.46) for the site: null without pinkbook/ in the export. Rows as arrays in WORK_COLS' order
 *  minus the id: [zone, item, head, stage, pending, title, km, cost, spent, prev, outlay, page, project]. */
function preparePinkBook(dir, railPages) {
  const ixPath = join(dir, 'pinkbook', 'index.json');
  if (!existsSync(ixPath)) return null;
  const ix = readJson(ixPath);
  const wk = readJson(join(dir, ix.files?.works ?? 'pinkbook/works.json'));
  const c = Object.fromEntries((wk.cols ?? []).map((k, i) => [k, i]));
  const rows = (wk.rows ?? []).map((r) => {
    const project = r[c.project] && railPages.has(r[c.project]) ? r[c.project] : null;
    return [r[c.zone], r[c.item], r[c.head] ?? null, r[c.stage] ?? null, r[c.pending] ? 1 : 0, r[c.title] ?? null, r[c.km] ?? null, r[c.cost_cr] ?? null, r[c.spent_cr] ?? null, r[c.outlay_prev_cr] ?? null, r[c.outlay_cr] ?? null, r[c.page] ?? null, project];
  });
  const obj = (r) => ({zone: r[0], item: r[1], head: r[2], stage: r[3], pending: !!r[4], title: r[5], km: r[6], cost: r[7], spent: r[8], prev: r[9], outlay: r[10], page: r[11], project: r[12]});
  const over = (r) => r[7] > 0 && r[8] > r[7] && !['22', '62'].includes(r[2]);
  const linked = new Map();
  for (const r of rows) if (r[12]) linked.set(r[0], (linked.get(r[0]) ?? 0) + 1);
  const linkedHead = new Map();
  for (const r of rows) if (r[12]) linkedHead.set(r[2], (linkedHead.get(r[2]) ?? 0) + 1);
  const sum = (f) => rows.reduce((a, r) => a + (f(r) ?? 0), 0);
  const money = (x) => ({works: x.works, sanctioned_cr: x.sanctioned_cr ?? 0, spent_cr: x.spent_cr ?? 0, outlay_cr: x.outlay_cr ?? 0, linked: x.linked ?? 0, over: x.over ?? 0, pending: x.pending ?? 0, new: x.new ?? 0});
  const summary = {
    as_of: ix.today,
    year: ix.year,
    edition: ix.edition,
    outlay_year: ix.outlay_year,
    outlay_prev_year: ix.outlay_prev_year,
    spent_upto: ix.spent_upto,
    published: ix.published ?? null,
    credit: ix.credit,
    title: ix.title,
    publisher: ix.publisher,
    source_page: ix.source_page ?? null,
    totals: {...money(ix.totals), linked: rows.filter((r) => r[12]).length, outlay_prev_cr: ix.totals.outlay_prev_cr ?? 0, line_works: ix.totals.line_works ?? 0, unspent: ix.totals.unspent ?? 0, over_cr: sum((r) => (over(r) ? r[8] - r[7] : 0)), pending_cr: sum((r) => (r[4] ? r[7] : 0))},
    zones: (ix.zones ?? []).map((z) => ({...money(z), linked: linked.get(z.code) ?? 0, code: z.code, name: z.name, kind: z.kind, url: z.url})),
    heads: (ix.heads ?? []).filter((h) => h.no).map((h) => ({...money(h), linked: linkedHead.get(h.no) ?? 0, no: h.no, label: h.label})),
    checks: ix.checks ?? {heads_checked: 0, heads_matching: 0},
    top: [...rows].sort((a, b) => (b[7] ?? -1) - (a[7] ?? -1)).slice(0, 10).map(obj),
  };
  return {summary, list: {as_of: ix.today, n: rows.length, rows}};
}
