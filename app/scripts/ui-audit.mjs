#!/usr/bin/env node
// UI click-through audit for the static export: drives every interactive control on the home page, a highway
// project page, a corridor page, a metro line page, a rail page and the tenders pages in headless Chromium, at a
// desktop size (1440x900) and a phone size (390x844), and writes a PASS / FAIL list with screenshots of failures.
// Read-only: it never submits "Tell us" (POSTs to /api/tellus are blocked) and only talks to BASE_URL.
//
// Run (from app/, with the export served, e.g. `npm run serve`, which serves out/ on :4173):
//
//   PLAYWRIGHT_CORE=/path/to/node_modules/playwright-core node scripts/ui-audit.mjs
//
// playwright-core is not a project dependency; point PLAYWRIGHT_CORE at any install (`npm i playwright-core` in a
// scratch folder works). Chromium needs WebGL for MapLibre, so it is launched with SwiftShader.
//
// Environment:
//   PLAYWRIGHT_CORE   playwright-core package dir or module name           (default: playwright-core)
//   CHROME_PATH       Chromium binary  (default: ~/.cache/ms-playwright/chromium-1254/chrome-linux64/chrome)
//   BASE_URL          site under test                                      (default: http://localhost:4173)
//   EXPORT_DIR        the export being served, used to pick page ids       (default: app/out)
//   UI_AUDIT_OUT      report + screenshots                                 (default: app/ui-audit-out)
//   VIEWPORTS         desktop,phone                                        (default: both)
//   ONLY              comma list of groups: home,search,project,corridor,metro,rail,tenders,pages,hydration,r3,r4,ga,i18n,firms,shell
//   FIRMS_SHOTS       with the firms group: save screenshots of the agency and builder pages there
//   I18N_SHOTS        with ONLY=i18n on a multilingual export: save the language review screenshots there
//   GA_EXPORT, GA_PORT, SEO2_SHOTS   see "analytics" below
//   R3_SHOTS, WITHHELD_NAMES   see "round 3" below (screenshots folder; a scratch list of withheld names)
//   PROJECT_IDS       /p/ ids to audit       (default: nhai-n-01001-05007-gj (DVE Pkg 31), nhai-n-01001-10001-gj (VME Pkg V))
//   CORRIDOR, METRO_LINE, RAIL_IDS, METRO_CITY   page ids for the other page types
//   HYDRATION_REPEAT  loads per hydration variant on project pages        (default: 2)
//   HEADED=1          show the browser
//
// Output: UI_AUDIT_OUT/report.txt (summary), report.json (everything), <check>.png for each FAIL. Exit code 1 when
// any check fails, 2 when the audit could not run.
import {createRequire} from 'node:module';
import {existsSync, mkdirSync, readFileSync, readdirSync, rmSync, statSync, writeFileSync} from 'node:fs';
import {dirname, join, relative, resolve} from 'node:path';
import {fileURLToPath} from 'node:url';
import {homedir} from 'node:os';
import {crc32, deflateSync, inflateSync} from 'node:zlib';

const APP = resolve(dirname(fileURLToPath(import.meta.url)), '..');
const env = process.env;
const BASE = (env.BASE_URL ?? 'http://localhost:4173').replace(/\/$/, '');
const PW = env.PLAYWRIGHT_CORE ?? 'playwright-core';
const CHROME = env.CHROME_PATH ?? join(homedir(), '.cache/ms-playwright/chromium-1254/chrome-linux64/chrome');
const EXPORT = resolve(env.EXPORT_DIR ?? join(APP, 'out'));
const OUT = resolve(env.UI_AUDIT_OUT ?? join(APP, 'ui-audit-out'));
const VIEWPORTS = (env.VIEWPORTS ?? 'desktop,phone').split(',').map((s) => s.trim()).filter(Boolean);
const ONLY = env.ONLY ? new Set(env.ONLY.split(',').map((s) => s.trim())) : null;
const HYDRATION_REPEAT = Number(env.HYDRATION_REPEAT ?? 2);
const want = (g) => !ONLY || ONLY.has(g);

// ------------------------------------------------------------------------------------------------ setup
const require = createRequire(import.meta.url);
let chromium;
try {
  ({chromium} = require(PW));
} catch (e) {
  console.error(`Cannot load playwright-core from "${PW}" (${e.message.split('\n')[0]}).\nSet PLAYWRIGHT_CORE=/path/to/node_modules/playwright-core`);
  process.exit(2);
}
if (!existsSync(CHROME)) {
  console.error(`Chromium not found at ${CHROME}. Set CHROME_PATH.`);
  process.exit(2);
}
try {
  const r = await fetch(BASE + '/');
  if (!r.ok) throw new Error('HTTP ' + r.status);
} catch (e) {
  console.error(`${BASE} is not reachable (${e.message}). Serve the export first (npm run serve).`);
  process.exit(2);
}

// labels and status order from the app's own sources, so the audit follows renames
const EN = JSON.parse(readFileSync(join(APP, 'src/i18n/en.json'), 'utf8'));
const statusSrc = readFileSync(join(APP, 'src/lib/status.ts'), 'utf8');
const STATUS_KEYS = [...(/STATUS_KEYS = \[([\s\S]*?)\]/.exec(statusSrc)?.[1] ?? '').matchAll(/'([a-z_]+)'/g)].map((m) => m[1]);
const CUES = Object.fromEntries([...statusSrc.matchAll(/\{key: '([a-z_]+)', statuses: \[([^\]]*)\]\}/g)].map((m) => [m[1], [...m[2].matchAll(/'([a-z_]+)'/g)].map((x) => x[1])]));
const STATUS_BY_LABEL = Object.fromEntries(Object.entries(EN.status).map(([k, v]) => [v, k]));

const pickIds = (dir, wanted) => {
  const have = existsSync(join(EXPORT, dir)) ? new Set(readdirSync(join(EXPORT, dir))) : new Set();
  const ok = wanted.filter((id) => have.has(id));
  return ok.length ? ok : [...have].filter((x) => !x.includes('.')).slice(0, 1);
};
const PROJECTS = pickIds('p', (env.PROJECT_IDS ?? 'nhai-n-01001-05007-gj,nhai-n-01001-10001-gj').split(','));
const CORRIDOR = pickIds('c', [env.CORRIDOR ?? 'delhi-vadodara-expressway'])[0];
const METRO_LINE = pickIds('m', [env.METRO_LINE ?? 'metro-bmrcl-purple-line'])[0];
const RAILS = pickIds('r', (env.RAIL_IDS ?? 'hsr-nhsrcl-mumbai-ahmedabad-hsr,rail-ecr-kiul-gaya-doubling').split(','));
const METRO_CITY = pickIds('metro', [env.METRO_CITY ?? 'delhi'])[0];

const stamp = () => {
  try {
    return statSync(join(EXPORT, 'index.html')).mtimeMs + ':' + readdirSync(join(EXPORT, '_next/static/chunks')).length;
  } catch {
    return 'n/a';
  }
};
const exportStamp = stamp();

mkdirSync(OUT, {recursive: true});
for (const f of readdirSync(OUT)) if (f.endsWith('.png') || f.startsWith('report.')) rmSync(join(OUT, f));

// ------------------------------------------------------------------------------------------------ results
const results = [];
const hydration = []; // {path, variant, details[]}
const words = []; // {page, total, blocks: [...]}
const notes = [];
class Fail extends Error {}
const must = (cond, msg) => {
  if (!cond) throw new Fail(msg);
};
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const slug = (s) => s.toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '').slice(0, 90);
const rel = (p) => relative(APP, p);

function record(status, T, name, detail = '', shot = null) {
  results.push({status, page: T.page, vp: T.vp, name, detail, shot: shot ? rel(shot) : null});
  console.log(`${status} [${T.page}] [${T.vp}] ${name}${detail ? ' :: ' + detail : ''}${shot ? '  (' + rel(shot) + ')' : ''}`);
}
async function shoot(pg, name) {
  if (!pg || pg.isClosed()) return null;
  const file = join(OUT, slug(name) + '.png');
  try {
    await pg.screenshot({path: file, timeout: 15000});
    return file;
  } catch {
    return null;
  }
}
/** one check: PASS when fn resolves (its string result is the detail), FAIL with a screenshot when it throws */
async function step(T, name, fn, timeout = 45000) {
  let timer;
  try {
    const detail = await Promise.race([fn(), new Promise((_, rej) => (timer = setTimeout(() => rej(new Fail(`timed out after ${timeout / 1000}s`)), timeout)))]);
    record('PASS', T, name, typeof detail === 'string' ? detail : '');
    return true;
  } catch (e) {
    const shot = await shoot(T.pg, `${T.page}-${T.vp}-${name}`);
    const msg = e instanceof Fail ? e.message : 'error: ' + String(e?.message ?? e).split('\n')[0];
    record('FAIL', T, name, msg, shot);
    return false;
  } finally {
    clearTimeout(timer);
  }
}

// ------------------------------------------------------------------------------------------------ in-page helpers
// Runs before any page script. Finds the MapLibre instance through React's fiber tree (IndiaMap keeps it in a ref),
// records hydration errors with the fiber that failed, and holds the DOM probes the checks below use.
function auditInit() {
  if (window.__audit) return;
  const A = (window.__audit = {errors: [], rejections: [], hydration: []});
  // the shell (docs/redesign/shell.md): on a wide stage page the sheet has its own scroll and the window does not
  // scroll; the checks scroll and read through these
  A.sc = () => {
    if (innerWidth >= 1024) {
      let el = null;
      try {
        el = document.querySelector('.lm-home, .frame:has(.map-slot, .f-map, .w2-mapcol)');
      } catch {}
      if (el && /(auto|scroll)/.test(getComputedStyle(el).overflowY)) return el;
    }
    return document.scrollingElement || document.documentElement;
  };
  A.y = () => A.sc().scrollTop;
  A.scrollTo = (x, y) => A.sc().scrollTo(x, y);
  A.scrollBy = (x, y) => A.sc().scrollBy(x, y);
  addEventListener('error', (e) => A.errors.push({message: String(e.message || ''), stack: e.error && e.error.stack ? String(e.error.stack).slice(0, 3000) : null}));
  addEventListener('unhandledrejection', (e) => {
    const r = e.reason;
    A.rejections.push(String((r && (r.stack || r.message)) || r).slice(0, 1500));
  });

  // React (production) records each hydration mismatch as a captured value {value: error, source: fiber, stack:
  // component stack} in a WeakMap; reading it there gives the fiber and the server DOM it failed to match.
  const nameOf = (f) => (!f ? '?' : typeof f.type === 'string' ? f.type : f.type && (f.type.displayName || f.type.name) ? f.type.displayName || f.type.name : f.tag === 6 ? '#text' : 'tag' + f.tag);
  const hostDesc = (f) => {
    const p = f.memoizedProps || f.pendingProps || {};
    let s = f.type;
    if (p.id) s += '#' + p.id;
    if (typeof p.className === 'string' && p.className.trim()) s += '.' + p.className.trim().split(/\s+/).join('.');
    return s;
  };
  const textOf = (p) => {
    if (p == null) return '';
    if (typeof p === 'string' || typeof p === 'number') return String(p);
    const c = p.children;
    if (typeof c === 'string' || typeof c === 'number') return String(c);
    if (Array.isArray(c)) return c.filter((x) => typeof x === 'string' || typeof x === 'number').join('');
    return '';
  };
  const nodeDesc = (n) => (n.nodeType === 3 ? JSON.stringify(n.data.slice(0, 80)) : n.nodeType === 1 ? n.nodeName.toLowerCase() + (n.id ? '#' + n.id : '') + (typeof n.className === 'string' && n.className ? '.' + n.className.trim().split(/\s+/).join('.') : '') + (n.textContent ? ' "' + n.textContent.trim().replace(/\s+/g, ' ').slice(0, 50) + '"' : '') : n.nodeName);
  const describe = (err, cv) => {
    const f = cv.source;
    const path = [];
    let dom = null;
    for (let p = f, i = 0; p && i < 80; i++, p = p.return)
      if (typeof p.type === 'string') {
        path.push(hostDesc(p));
        if (!dom && p !== f && p.stateNode && p.stateNode.nodeType === 1) dom = p.stateNode;
      }
    const comps = [];
    for (let p = f, i = 0; p && i < 80 && comps.length < 10; i++, p = p.return) if (p.type && typeof p.type !== 'string') comps.push(nameOf(p));
    return {
      message: String(err.message).slice(0, 300),
      at: location.pathname + location.search,
      fiber: nameOf(f),
      clientText: textOf(f && (f.pendingProps ?? f.memoizedProps)).slice(0, 200),
      domPath: path.reverse().slice(-9).join(' > '),
      components: comps.join(' < '),
      serverParent: dom ? nodeDesc(dom) : null,
      serverChildren: dom ? [...dom.childNodes].slice(0, 24).map(nodeDesc) : null,
      componentStack: String(cv.stack || '').split('\n').filter(Boolean).slice(0, 16).join('\n'),
    };
  };
  const wmSet = WeakMap.prototype.set;
  WeakMap.prototype.set = function (k, v) {
    try {
      if (k instanceof Error && v && typeof v === 'object' && v.value === k && 'source' in v && /Minified React error #(418|419|421|422|423|425)\b|[Hh]ydrat/.test(k.message)) A.hydration.push(describe(k, v));
    } catch (e) {
      A.hydration.push({message: 'capture failed: ' + e.message});
    }
    return wmSet.call(this, k, v);
  };

  // ---- the map
  A.map = () => {
    if (A._m && !A._m._removed && A._m.getContainer().isConnected) return A._m;
    A._m = null;
    const el = document.querySelector('.map-wrap');
    if (!el) return null;
    const key = Object.keys(el).find((k) => k.startsWith('__reactFiber$'));
    let f = key ? el[key] : null;
    for (let d = 0; f && d < 30; d++, f = f.return) {
      let s = f.memoizedState;
      for (let n = 0; s && typeof s === 'object' && n < 400; n++, s = s.next) {
        const v = s.memoizedState;
        if (v && typeof v === 'object' && 'current' in v && v.current && typeof v.current.queryRenderedFeatures === 'function') return (A._m = v.current);
      }
    }
    return null;
  };
  const HWL = [0, 1, 2, 3, 4, 5, 6, 7, 8].map((i) => 'l' + i);
  const HWC = [0, 1, 2, 3, 4, 5, 6, 7, 8].map((i) => 'c' + i);
  // approximate highway lines (a: 1, dashed): the map picks them too (india-map.tsx statusLayers)
  const HWA = [0, 1, 2, 3, 4, 5, 6, 7, 8].map((i) => 'ax' + i);
  const MX = ['mx-casing', 'mx-open', 'mx-build', 'mx-unk', 'mx-approx', 'mx-stn'];
  const MXP = ['mx-open', 'mx-build', 'mx-unk', 'mx-approx'];
  const RL = ['rl-done', 'rl-other', 'rl-build', 'rl-build-x', 'rl-late'];
  const FT = ['ft-casing', 'ft-line', 'ft-plan', 'ft-ties', 'ft-stn'];
  const SR = ['sr-casing', 'sr-line', 'sr-approx'];
  const OV = ['ov-line', 'ov-dash', 'ov-approx'];
  const STN = ['mx-stn', 'ft-stn', 'ov-pts'];
  A.L = {HWL, HWC, MX, RL, FT, OV};
  const shown = (m, id) => !!m.getLayer(id) && m.getLayoutProperty(id, 'visibility') !== 'none';
  const vis = (m, ids) => ids.filter((id) => shown(m, id));
  const q = (m, pt, r, layers) => {
    const ls = vis(m, layers);
    return ls.length ? m.queryRenderedFeatures([[pt.x - r, pt.y - r], [pt.x + r, pt.y + r]], {layers: ls}) : [];
  };
  A.count = (cat) => {
    const m = A.map();
    if (!m) return -1;
    const L = {roads: [...HWL, ...HWC], expressways: [...HWL, ...HWC], maint: [...HWL, ...HWC], rail: RL, metro: MX, fast: FT, state: SR, overlay: OV, selected: ['sel-line'], older: ['r-morth', 'r-nhidcl'], stations: ['mx-stn'], ovstations: ['ov-pts']}[cat];
    const ids = vis(m, L);
    if (!ids.length) return 0;
    let fs = m.queryRenderedFeatures({layers: ids});
    // maintenance-type lines (`m`, contract 2.22) are their own filter, not roads or expressways
    if (cat === 'roads') fs = fs.filter((f) => f.properties.x !== 1 && f.properties.m !== 1);
    if (cat === 'expressways') fs = fs.filter((f) => f.properties.x === 1 && f.properties.m !== 1);
    if (cat === 'maint') fs = fs.filter((f) => f.properties.m === 1);
    return fs.length;
  };
  A.layersLoaded = (ids) => {
    const m = A.map();
    return !!m && ids.every((id) => !!m.getLayer(id));
  };
  A.opac = () => {
    const m = A.map();
    const o = {};
    if (!m) return o;
    for (const id of [...HWL, ...MX, ...RL, ...FT]) {
      const ly = m.getLayer(id);
      if (!ly) continue;
      o[id] = m.getPaintProperty(id, ly.type === 'line' ? 'line-opacity' : 'circle-opacity');
    }
    return o;
  };
  A.zoom = () => A.map()?.getZoom() ?? null;
  A.jump = (center, zoom) => {
    const m = A.map();
    m.stop();
    m.jumpTo({center, zoom});
  };
  A.idle = (ms = 6000) =>
    new Promise((res) => {
      const m = A.map();
      if (!m) return res(false);
      let done = false;
      const fin = (v) => !done && ((done = true), res(v));
      m.once('idle', () => fin(true));
      m.triggerRepaint();
      setTimeout(() => fin(false), ms);
    });
  A.toScreen = (ll) => {
    const m = A.map();
    const p = m.project(ll);
    const r = m.getCanvas().getBoundingClientRect();
    return {x: r.left + p.x, y: r.top + p.y};
  };
  A.bg = () => A.map()?.getPaintProperty('bg', 'background-color') ?? null;
  A.pickedCount = async () => {
    const s = A.map()?.getSource('picked');
    if (!s) return -1;
    try {
      const d = await s.getData();
      return (d.features || []).length;
    } catch {
      return -2;
    }
  };
  // a point on a rendered feature of `kind` that a click resolves to that feature only: inside the canvas, not under
  // any UI, and with no feature that the map's click handler would rank first within its hit radius
  A.findTarget = (kind) => {
    const m = A.map();
    if (!m) return {err: 'no map instance'};
    const target = vis(m, {highway: HWL, metro: MXP, rail: ['rl-build', 'rl-build-x', 'rl-late', 'rl-other', 'rl-done'], station: ['mx-stn'], overlay: OV}[kind]);
    if (!target.length) return {err: `no visible ${kind} layers`};
    const comp = {
      highway: [...STN, ...OV, 'sel-line'],
      metro: [...HWL, ...HWC, ...HWA, 'ft-line', 'ft-plan', ...STN, ...OV, 'sel-line'],
      rail: [...HWL, ...HWC, ...HWA, ...MXP, 'ft-line', 'ft-plan', ...STN, ...OV, 'sel-line'],
      station: ['ft-stn', 'ov-pts'],
      overlay: [...STN],
    }[kind];
    const canvas = m.getCanvas();
    const cr = canvas.getBoundingClientRect();
    const feats = m.queryRenderedFeatures({layers: target});
    const cands = [];
    for (const f of feats) {
      const g = f.geometry;
      const cs = g.type === 'Point' ? [g.coordinates] : g.type === 'LineString' ? g.coordinates : g.type === 'MultiLineString' ? g.coordinates.flat() : g.type === 'MultiPoint' ? g.coordinates : [];
      for (let i = 0; i < cs.length; i++) {
        cands.push({f, c: cs[i]});
        if (i + 1 < cs.length && g.type !== 'MultiLineString') cands.push({f, c: [(cs[i][0] + cs[i + 1][0]) / 2, (cs[i][1] + cs[i + 1][1]) / 2]});
      }
    }
    const cx0 = cr.width / 2, cy0 = cr.height / 2;
    const pts = cands.map((k) => ({...k, p: m.project(k.c)})).filter(({p}) => p.x > 40 && p.y > 40 && p.x < cr.width - 40 && p.y < cr.height - 40);
    pts.sort((a, b) => Math.hypot(a.p.x - cx0, a.p.y - cy0) - Math.hypot(b.p.x - cx0, b.p.y - cy0));
    let tried = 0;
    for (const {f, c, p} of pts) {
      if (tried++ > 6000) break;
      const x = cr.left + p.x, y = cr.top + p.y;
      if (x < 0 || y < 0 || x > innerWidth || y > innerHeight) continue;
      if (document.elementFromPoint(x, y) !== canvas) continue;
      const own = q(m, p, 3, target);
      if (!own.length) continue;
      // stations only win a tap within 8 px of their dot (india-map.tsx otherAt); lines and highways within the box
      if (q(m, p, 15, comp).some((h) => !STN.includes(h.layer.id) || (h.geometry.type === 'Point' && Math.hypot(m.project(h.geometry.coordinates).x - p.x, m.project(h.geometry.coordinates).y - p.y) <= 10))) continue;
      if (kind === 'station' && q(m, p, 12, ['mx-stn']).length !== 1) continue;
      if (kind === 'overlay' && new Set(q(m, p, 12, OV).map((h) => h.properties.id)).size !== 1) continue;
      // overlapping lines (a 3rd and a 4th line on one corridor) resolve to either: keep to spots with one line
      if ((kind === 'rail' || kind === 'metro') && new Set(q(m, p, 12, target).map((h) => h.properties.id)).size !== 1) continue;
      const hit = kind === 'highway' ? q(m, p, 14, [...HWL, ...HWC])[0] : kind === 'station' ? f : own[0];
      const ids = kind === 'highway' ? [...new Set(q(m, p, 14, [...HWL, ...HWC, ...HWA]).map((h) => String(h.properties.id)))] : [String(hit.properties.id ?? '')];
      return {x, y, ll: c, id: String(hit.properties.id ?? ''), ids, name: String(hit.properties.n ?? ''), layer: hit.layer.id, src: hit.properties.src ?? null};
    }
    return {err: `no clean spot among ${feats.length} rendered ${kind} features (${pts.length} candidate points)`};
  };
  A.emptySpot = () => {
    const m = A.map();
    const canvas = m.getCanvas();
    const cr = canvas.getBoundingClientRect();
    const all = m.getStyle().layers.filter((l) => !['bg', 'land', 'states-band', 'states', 'states-hl', 'outline'].includes(l.id)).map((l) => l.id);
    for (let gy = 0.15; gy < 0.95; gy += 0.07)
      for (let gx = 0.1; gx < 0.95; gx += 0.07) {
        const p = {x: cr.width * gx, y: cr.height * gy};
        const x = cr.left + p.x, y = cr.top + p.y;
        if (y < 0 || y > innerHeight || document.elementFromPoint(x, y) !== canvas) continue;
        if (!q(m, p, 18, all).length) return {x, y};
      }
    return null;
  };
  A.state = () => {
    const m = A.map();
    const o = m ? A.opac() : {};
    const f = (v) => (typeof v === 'number' ? v.toFixed(2) : v === undefined ? '-' : 'expr');
    return `zoom ${m ? m.getZoom().toFixed(1) : '?'}, scrollY ${Math.round(scrollY)}, story chapter lit: ${document.querySelector('article.cue[data-active="true"]')?.dataset.cue ?? 'none'}, key pinned: ${document.querySelector('.key-row[aria-pressed="true"] .lab')?.textContent ?? 'none'}, l0 ${f(o.l0)}, mx-open ${f(o['mx-open'])}, rl-build ${f(o['rl-build'])}`;
  };
  A.stationLabels = () => [...document.querySelectorAll('.map-labels .ml-stn')].filter((e) => e.style.opacity === '1').map((e) => e.textContent.trim());

  // ---- DOM probes
  const desc = (el) => {
    if (!el) return 'nothing';
    if (el.nodeType !== 1) return el.nodeName;
    const c = typeof el.className === 'string' && el.className.trim() ? '.' + el.className.trim().split(/\s+/).slice(0, 3).join('.') : '';
    return el.tagName.toLowerCase() + (el.id ? '#' + el.id : '') + c;
  };
  A.desc = desc;
  const isShown = (el) => {
    if (!el.getClientRects().length) return false;
    const cs = getComputedStyle(el);
    return cs.visibility !== 'hidden' && !el.closest('[hidden],[inert]');
  };
  const accName = (el) => {
    const lb = el.getAttribute('aria-labelledby');
    if (lb) {
      const t = lb.split(/\s+/).map((id) => document.getElementById(id)?.textContent || '').join(' ').trim();
      if (t) return t;
    }
    const al = el.getAttribute('aria-label');
    if (al && al.trim()) return al.trim();
    if (el.labels && el.labels.length) {
      const t = [...el.labels].map((l) => l.textContent).join(' ').trim();
      if (t) return t;
    }
    const txt = (el.textContent || '').replace(/\s+/g, ' ').trim();
    if (txt && !(el.tagName === 'SELECT')) return txt;
    const img = el.querySelector && el.querySelector('img[alt]');
    if (img && img.alt.trim()) return img.alt.trim();
    const st = el.querySelector && el.querySelector('svg title');
    if (st && st.textContent.trim()) return st.textContent.trim();
    const ti = el.getAttribute('title');
    if (ti && ti.trim()) return ti.trim();
    if (el.tagName === 'INPUT' && ['button', 'submit', 'reset'].includes(el.type)) return el.value || '';
    return '';
  };
  A.nameless = () => {
    const sel = 'button, [role="button"], summary, a[href], input:not([type=hidden]), select, textarea, [role="checkbox"], [role="switch"], [role="tab"], [role="menuitem"]';
    const bad = [];
    let n = 0;
    for (const el of document.querySelectorAll(sel)) {
      if (!isShown(el) || el.closest('[aria-hidden="true"]')) continue;
      n++;
      if (!accName(el)) bad.push(desc(el) + ' ' + el.outerHTML.replace(/\s+/g, ' ').slice(0, 140));
    }
    return {n, bad};
  };
  const FOCUSABLE = 'a[href], button, input:not([type=hidden]), select, textarea, summary, [tabindex]:not([tabindex="-1"]), canvas';
  const sig = (el) => {
    const out = [];
    for (let e = el, i = 0; e && i < 3; i++, e = e.parentElement) {
      const cs = getComputedStyle(e);
      out.push([cs.outlineStyle === 'none' || parseFloat(cs.outlineWidth) === 0 ? 'no-outline' : cs.outlineStyle + cs.outlineWidth + cs.outlineColor, cs.boxShadow, cs.borderTopColor + cs.borderBottomColor + cs.borderTopWidth, cs.backgroundColor, cs.textDecorationLine, cs.color].join('|'));
    }
    return out;
  };
  A.captureFocusBase = () => {
    A._base = new Map();
    for (const el of document.querySelectorAll(FOCUSABLE)) A._base.set(el, sig(el));
  };
  A.focusInfo = () => {
    const el = document.activeElement;
    if (!el || el === document.body || el === document.documentElement) return null;
    const now = sig(el);
    const base = A._base && A._base.get(el);
    const ownOutline = now[0].split('|')[0] !== 'no-outline';
    const changed = !base || now.some((s, i) => s !== base[i]);
    const r = el.getBoundingClientRect();
    const onScreen = r.bottom > 0 && r.top < innerHeight && r.right > 0 && r.left < innerWidth;
    let obscuredBy = null;
    if (onScreen && r.width > 0) {
      const x = Math.min(innerWidth - 1, Math.max(0, r.left + Math.min(8, r.width / 2)));
      const y = Math.min(innerHeight - 1, Math.max(0, r.top + r.height / 2));
      const top = document.elementFromPoint(x, y);
      if (top && !el.contains(top) && !top.contains(el) && !(el.labels && [...el.labels].some((l) => l.contains(top)))) {
        const box = top.closest('.stage, .proj-map, .site-head, header, .map-pop, .map-top, .map-tools');
        obscuredBy = desc(top) + (box && box !== top ? ' in ' + desc(box) : '');
      }
    }
    return {key: desc(el) + ':' + Math.round(r.left) + ',' + Math.round(r.top + scrollY), desc: desc(el) + ' "' + accName(el).slice(0, 40) + '"', visible: ownOutline || (base ? changed : true), fv: el.matches(':focus-visible'), onScreen, obscuredBy};
  };
  A.hscroll = () => {
    const W = document.documentElement.clientWidth;
    const sw = document.documentElement.scrollWidth;
    const y = scrollY;
    window.scrollTo(400, y);
    const sx = scrollX;
    window.scrollTo(0, y);
    const off = [];
    if (sx > 0 || sw > W + 1)
      for (const el of document.body.querySelectorAll('*')) {
        const r = el.getBoundingClientRect();
        if (!(r.right > W + 1 && r.width > 0 && r.height > 0)) continue;
        let clipped = false;
        for (let p = el.parentElement; p && p !== document.body; p = p.parentElement) {
          const cs = getComputedStyle(p);
          if (/(hidden|clip|auto|scroll)/.test(cs.overflowX) && p.getBoundingClientRect().right <= W + 1) {
            clipped = true;
            break;
          }
        }
        if (!clipped && !off.some((o) => o.el.contains(el))) off.push({el, s: desc(el) + ' (right ' + Math.round(r.right) + 'px)'});
      }
    return {W, sw, sx, off: off.slice(0, 6).map((o) => o.s)};
  };
  // is the heading of `el` (or el itself) visible: on screen and not under another element (the sticky map)
  A.covered = (el) => {
    if (!el) return {visible: false, why: 'target missing'};
    const h = el.matches('h1,h2,h3,h4') ? el : el.querySelector('h1,h2,h3,h4,summary') || el;
    const r = h.getBoundingClientRect();
    if (r.bottom <= 0 || r.top >= innerHeight) return {visible: false, why: `off-screen (top ${Math.round(r.top)}px)`};
    for (const [x, y] of [[r.left + Math.min(12, r.width / 2), r.top + r.height / 2], [r.left + Math.min(12, r.width / 2), r.top + Math.min(3, r.height / 2)]]) {
      const t = document.elementFromPoint(Math.max(0, Math.min(innerWidth - 1, x)), Math.max(0, Math.min(innerHeight - 1, y)));
      if (!t || !(h.contains(t) || t.contains(h))) {
        const cov = t && t.closest('.stage, .proj-map, .site-head, header, .map-wrap');
        return {visible: false, why: `"${h.textContent.trim().slice(0, 40)}" covered by ${desc(cov || t)} (heading top ${Math.round(r.top)}px)`};
      }
    }
    return {visible: true, top: Math.round(r.top)};
  };
  // visible words: the page's rendered text without the map (labels, credits); blocks are the innermost block-level
  // elements that hold text, so a paragraph counts once
  A.words = () => {
    const count = (s) => (s.match(/[\p{L}\p{N}][\p{L}\p{N}'’.,:%/-]*/gu) || []).length;
    const skip = (el) => el.closest('.map-wrap, .stage, .proj-map, script, style, noscript, [aria-hidden="true"], .sr-only');
    const mapText = [...document.querySelectorAll('.map-wrap, .map-top, .map-legend, .map-note, select')].map((e) => e.innerText || '').join(' ');
    const total = Math.max(0, count(document.body.innerText || '') - count(mapText));
    const ctl = (el) => [...el.querySelectorAll('button, select, [role="button"]')].reduce((n, c) => n + count(c.innerText || ''), 0);
    const BLOCK = /^(block|list-item|table-cell|table-caption|flex|grid|flow-root)$/;
    const cands = [];
    for (const el of document.body.querySelectorAll('p, li, dd, dt, td, th, summary, h1, h2, h3, h4, figcaption, blockquote, label, legend, div, section, article, aside, details, ul, ol, dl, table, header, footer, nav, main, form, fieldset')) {
      if (skip(el)) continue;
      const cs = getComputedStyle(el);
      if (!BLOCK.test(cs.display)) continue;
      const r = el.getBoundingClientRect();
      if (r.width <= 1 || r.height <= 1) continue;
      cands.push(el);
    }
    const set = new Set(cands);
    const blocks = [];
    for (const el of cands) {
      // innermost: no descendant block holds text of its own
      let inner = true;
      for (const d of el.querySelectorAll('*')) if (set.has(d) && (d.innerText || '').trim()) {
        inner = false;
        break;
      }
      if (!inner) continue;
      if (/^(NAV|FIELDSET|FORM)$/.test(el.tagName)) continue;
      const all = count(el.innerText || '');
      const controls = ctl(el);
      // prose only: skip chip bars, filter rows and other blocks made mostly of buttons / selects
      if (all < 1 || controls / all > 0.5) continue;
      let text = (el.innerText || '').replace(/\s+/g, ' ').trim();
      for (const sel of el.querySelectorAll('select')) text = text.replace((sel.innerText || '').replace(/\s+/g, ' ').trim(), '');
      const n = count(text);
      if (n < 1) continue;
      let ctx = '';
      for (let p = el; p && !ctx; p = p.parentElement) {
        const h = p.querySelector(':scope > h1, :scope > h2, :scope > h3, :scope > summary h2, :scope > .cue-head h3');
        if (h && h !== el) ctx = h.textContent.trim().slice(0, 50);
      }
      blocks.push({n, sel: desc(el), under: ctx, text: text.slice(0, 110)});
    }
    blocks.sort((a, b) => b.n - a.n);
    return {total, blocks: blocks.slice(0, 12)};
  };
  // sections on detail pages: each needs a heading and something under it. Closed <details> are opened first.
  A.sections = () => {
    const out = [];
    for (const s of document.querySelectorAll('main section, main details')) {
      if (s.closest('.map-wrap, .proj-map, .stage') || !isShown(s)) continue;
      const head = s.querySelector(':scope > h2, :scope > h3, :scope > summary, :scope > header h2, :scope > div > h2') || s.querySelector('h2, h3');
      const name = (s.getAttribute('aria-label') || head?.textContent || desc(s)).replace(/\s+/g, ' ').trim().slice(0, 50);
      const all = (s.innerText || '').replace(/\s+/g, ' ').trim();
      const headText = (head?.innerText || '').replace(/\s+/g, ' ').trim();
      const body = all.replace(headText, '').trim();
      const media = s.querySelectorAll('li, tr, img, canvas, svg:not([aria-hidden="true"]), input, select, a[href]').length;
      out.push({name, heading: !!head || !!s.getAttribute('aria-label'), bodyChars: body.length, media, empty: body.length < 3 && !media});
    }
    return out;
  };
  A.links = () => [...document.querySelectorAll('a[href]')].map((a) => ({href: a.href, raw: a.getAttribute('href'), text: (a.textContent || a.getAttribute('aria-label') || '').replace(/\s+/g, ' ').trim().slice(0, 50)}));
}

// ------------------------------------------------------------------------------------------------ browser plumbing
const browser = await chromium.launch({
  executablePath: CHROME,
  headless: env.HEADED !== '1',
  args: ['--use-angle=swiftshader', '--enable-unsafe-swiftshader', '--ignore-gpu-blocklist', '--enable-webgl'],
});
const VP = {
  desktop: {viewport: {width: 1440, height: 900}, deviceScaleFactor: 1},
  phone: {viewport: {width: 390, height: 844}, deviceScaleFactor: 2, isMobile: true, hasTouch: true},
  tablet: {viewport: {width: 820, height: 1180}, deviceScaleFactor: 1, isMobile: true, hasTouch: true},
};
const external = new Set();
const tellusPosts = [];
async function newCtx(vp, extra = {}, storage = null) {
  const ctx = await browser.newContext({...VP[vp], ...extra});
  // only the site under test; "Tell us" is never sent
  await ctx.route((u) => !u.href.startsWith(BASE + '/'), (r) => (external.add(new URL(r.request().url()).origin), r.abort('blockedbyclient')));
  await ctx.route(/\/api\/tellus/, (r) => (tellusPosts.push(r.request().method() + ' ' + r.request().url()), r.abort('blockedbyclient')));
  await ctx.addInitScript(auditInit);
  // a build with visitor statistics shows the consent banner to a new visitor; every check but the consent ones
  // (auditAnalytics, its own contexts) runs as a visitor who has already said no, so the banner is not in the way
  await ctx.addInitScript(() => {
    try {
      if (!localStorage.getItem('kch-consent')) localStorage.setItem('kch-consent', 'denied');
    } catch {}
  });
  if (storage) await ctx.addInitScript((kv) => Object.entries(kv).forEach(([k, v]) => localStorage.setItem(k, v)), storage);
  return ctx;
}
async function open(ctx, path) {
  const pg = await ctx.newPage();
  pg.__log = {console: [], pageerrors: []};
  pg.on('console', (m) => {
    if (m.type() === 'error' && !/ERR_BLOCKED_BY_CLIENT/.test(m.text())) pg.__log.console.push(m.text().slice(0, 400));
  });
  pg.on('pageerror', (e) => pg.__log.pageerrors.push(String(e.stack || e.message || e).slice(0, 2000)));
  await pg.goto(BASE + path, {waitUntil: 'load', timeout: 60000});
  return pg;
}
const ev = (pg, fn, arg) => pg.evaluate(fn, arg);
/** a flat terrarium DEM tile (elevation 0 everywhere): the high tier's terrain without the network */
let flatDemPng = null;
function flatDem() {
  if (flatDemPng) return flatDemPng;
  const W = 256;
  const row = Buffer.alloc(1 + W * 3);
  for (let x = 0; x < W; x++) row[1 + x * 3] = 128;
  const chunk = (type, data) => {
    const td = Buffer.concat([Buffer.from(type), data]);
    const len = Buffer.alloc(4);
    len.writeUInt32BE(data.length);
    const crc = Buffer.alloc(4);
    crc.writeUInt32BE(crc32(td));
    return Buffer.concat([len, td, crc]);
  };
  const ihdr = Buffer.alloc(13);
  ihdr.writeUInt32BE(W, 0);
  ihdr.writeUInt32BE(W, 4);
  ihdr[8] = 8;
  ihdr[9] = 2;
  const raw = Buffer.concat(Array.from({length: W}, () => row));
  return (flatDemPng = Buffer.concat([Buffer.from([137, 80, 78, 71, 13, 10, 26, 10]), chunk('IHDR', ihdr), chunk('IDAT', deflateSync(raw)), chunk('IEND', Buffer.alloc(0))]));
}
/** reload, keeping what the first load recorded (hydration and script errors) */
async function reloadKeep(pg) {
  const a = await ev(pg, () => ({h: window.__audit.hydration, e: window.__audit.errors, r: window.__audit.rejections}));
  (pg.__saved ??= {h: [], e: [], r: []}).h.push(...a.h);
  pg.__saved.e.push(...a.e);
  pg.__saved.r.push(...a.r);
  await pg.reload({waitUntil: 'load'});
}
async function waitFor(pg, fn, arg, timeout = 8000) {
  try {
    await pg.waitForFunction(fn, arg, {timeout, polling: 150});
    return true;
  } catch {
    return false;
  }
}
const press = (T, loc) => (T.vp === 'phone' ? loc.tap({timeout: 10000}) : loc.click({timeout: 10000}));
/** the language menu: in the bar on wide screens, behind the bar's compact control below 1024 px (shell.md) */
async function openLangMenu(T) {
  const sum = T.pg.locator('.lang-pick > summary');
  if (!(await sum.isVisible())) await press(T, T.pg.locator('.bar-more-btn'));
  await press(T, sum);
}
async function tapAt(T, x, y) {
  if (T.vp === 'phone') await T.pg.touchscreen.tap(x, y);
  else await T.pg.mouse.click(x, y);
}
async function mapReady(pg, timeout = 60000) {
  await pg.waitForSelector('.map-wrap[data-zoom]', {timeout});
  must(await waitFor(pg, () => !!window.__audit.map(), null, Math.max(15000, timeout / 4)), 'map instance not reachable through React fibers');
}
const idle = (pg) => ev(pg, () => window.__audit.idle());
const zoomOf = (pg) => ev(pg, () => window.__audit.zoom());
/** home: the intro has run and metro / rail / fast layers have loaded */
async function homeSettled(pg) {
  await waitFor(pg, (lab) => {
    const b = document.querySelector(`.map-tools button[aria-label="${lab}"]`);
    return !b || !b.hasAttribute('aria-disabled');
  }, EN.home.replay, 15000);
  await waitFor(pg, () => window.__audit.layersLoaded(['mx-open', 'rl-done', 'ft-line']), null, 12000);
  await idle(pg);
}
/** bring the map on screen. The shell (docs/redesign/shell.md): the map is fixed behind the sheet; on phones it keeps
 *  a band at the top that the sheet covers as the page scrolls, so the top of the page shows it whole */
async function showMap(pg) {
  await ev(pg, () => {
    window.scrollTo(0, 0);
    window.__audit.scrollTo(0, 0);
  });
  await sleep(400);
}
const num = (v) => (typeof v === 'number' ? v : NaN);
// a tap on a line opens its card next to it, or (home, the living map) its in-page panel (components/shell/panel.tsx)
const CARD = '.map-pop, .lm-panel[data-open="true"]';
async function popGone(pg, ms = 3000) {
  return waitFor(pg, (sel) => !document.querySelector(sel), CARD, ms);
}

/** tap a feature of `kind` on the map, check the card that opens names it, then close the card `how` */
async function lineCard(T, kind, how, verify) {
  const pg = T.pg;
  const tgt = await ev(pg, (k) => window.__audit.findTarget(k), kind);
  must(!tgt.err, tgt.err);
  await tapAt(T, tgt.x, tgt.y);
  if (!(await waitFor(pg, (sel) => !!document.querySelector(sel), CARD, 4000))) throw new Fail(`tap on ${kind} "${tgt.name || tgt.id}" (${tgt.layer}) opened no card [${await ev(pg, () => window.__audit.state())}]`);
  await waitFor(pg, () => !!document.querySelector('.map-pop h3') || !!document.querySelector('.lm-panel[data-open="true"] .lm-open'), null, 8000);
  const card = await ev(pg, () => {
    const p = document.querySelector('.map-pop');
    if (p) return {panel: false, h3: p.querySelector('h3')?.textContent.trim() ?? '', href: p.querySelector('a.pcard')?.getAttribute('href') ?? null, kind: p.querySelector('.pcard-kind')?.textContent.trim() ?? '', text: (p.innerText ?? '').replace(/\s+/g, ' ').slice(0, 120)};
    const q = document.querySelector('.lm-panel[data-open="true"]');
    // the panel's address is the item's page (pushed into history); its link opens the full page
    return {panel: true, h3: q?.querySelector('h2')?.textContent.trim() ?? '', href: q?.querySelector('a.lm-open')?.getAttribute('href') ?? null, kind: q?.querySelector('.lm-kind')?.textContent.trim() ?? '', text: (q?.innerText ?? '').replace(/\s+/g, ' ').slice(0, 120), url: location.pathname};
  });
  if (card.panel) must(!card.href || card.url === card.href, `panel open, but the address is ${card.url}, not ${card.href}`);
  verify(tgt, card);
  const lit = await ev(pg, () => window.__audit.pickedCount());
  must(lit > 0, `card opened but the ${kind} is not lit on the map (picked features: ${lit})`);
  if (how === 'button') await press(T, pg.locator(card.panel ? '.lm-panel .lm-close' : '.map-pop .pop-close'));
  else if (how === 'escape') await pg.keyboard.press('Escape');
  else {
    const e = await ev(pg, () => window.__audit.emptySpot());
    must(e, 'no empty map spot to tap');
    await tapAt(T, e.x, e.y);
  }
  must(await popGone(pg), `card did not close on ${how}`);
  if (card.panel) must((await ev(pg, () => location.pathname)) === '/', `panel closed by ${how}, but the address is still ${await ev(pg, () => location.pathname)}`);
  must((await ev(pg, () => window.__audit.pickedCount())) === 0, `highlight stayed after the card closed (${how})`);
  return `${kind} "${card.h3}" ${card.href ?? ''}; closed by ${how}`;
}

// ------------------------------------------------------------------------------------------------ generic page checks
async function consoleCheck(T) {
  await step(T, 'no console errors', async () => {
    const pg = T.pg;
    const a = await ev(pg, () => ({errors: window.__audit.errors, rej: window.__audit.rejections}));
    a.rej.push(...(pg.__saved?.r ?? []));
    const errs = [...pg.__log.pageerrors.map((e) => 'pageerror: ' + e.split('\n')[0]), ...pg.__log.console.map((c) => 'console: ' + c), ...a.rej.map((r) => 'unhandled rejection: ' + r.split('\n')[0])];
    const uniq = [...new Set(errs)];
    must(!uniq.length, `${uniq.length} error(s): ${uniq.slice(0, 3).join(' | ')}`);
  });
}
async function hydrationCheck(T) {
  await step(T, 'no React hydration errors', async () => {
    const h = [...(T.pg.__saved?.h ?? []), ...(await ev(T.pg, () => window.__audit.hydration))];
    const fromErrors = T.pg.__log.pageerrors.filter((e) => /#418|#419|#423|#425|[Hh]ydrat/.test(e));
    if (!h.length && !fromErrors.length) return;
    hydration.push({path: T.path, variant: T.vp + ' (audit run)', details: h, errors: fromErrors.map((e) => e.split('\n').slice(0, 4).join(' / '))});
    throw new Fail(`${h.length || fromErrors.length} hydration error(s): ${h[0] ? `${h[0].message} at ${h[0].domPath} (client "${h[0].clientText}")` : fromErrors[0].split('\n')[0]}`);
  });
}
async function hscrollCheck(T) {
  await step(T, 'no horizontal scroll', async () => {
    const r = await ev(T.pg, () => window.__audit.hscroll());
    must(r.sx === 0 && r.sw <= r.W + 1, `page scrolls sideways (scrollWidth ${r.sw} > ${r.W}); widest: ${r.off.join(', ') || 'n/a'}`);
  });
}
/** Phones: the things people tap most (header links, chips, breadcrumb and footer links, list filters) are at least
 * 44 px tall, and a source mark (24 px to the eye) takes a tap over 44 px. */
async function tapCheck(T) {
  await step(T, 'tap targets are at least 44 px', async () => {
    const r = await ev(T.pg, () => {
      const shown = (e) => { const b = e.getBoundingClientRect(); return b.width > 0 && b.height > 0 && getComputedStyle(e).visibility !== 'hidden'; };
      const bad = [];
      let n = 0;
      for (const e of document.querySelectorAll('.site-head .head-link, .hero-metro a, .chip-btn, .crumbs a, .foot-links a, .f-bar select, .f-pk-chips button, .mf-chip, .map-tool, .fv-sort, .fv-tools select, .fv-tools input, .fv-csrc a, .fv-group > summary')) {
        if (!shown(e)) continue;
        n++;
        const h = e.getBoundingClientRect().height;
        if (h < 43.5) bad.push(`${(e.textContent || e.getAttribute('aria-label') || '').trim().slice(0, 30)} (${e.className}) ${Math.round(h)}px`);
      }
      let marks = 0;
      for (const e of document.querySelectorAll('.src-mark')) {
        if (!shown(e)) continue;
        marks++;
        const a = getComputedStyle(e, '::after');
        const w = parseFloat(a.width), h = parseFloat(a.height);
        if (!(w >= 43.5 && h >= 43.5)) bad.push(`source mark hit area ${Math.round(w)}x${Math.round(h)}px`);
      }
      return {n, marks, bad: [...new Set(bad)]};
    });
    must(!r.bad.length, `${r.bad.length} under 44 px: ${r.bad.slice(0, 5).join(' | ')}`);
    return `${r.n} controls, ${r.marks} source marks`;
  });
}
async function namesCheck(T, label = 'every control has an accessible name') {
  await step(T, label, async () => {
    const r = await ev(T.pg, () => window.__audit.nameless());
    must(!r.bad.length, `${r.bad.length} of ${r.n} unnamed: ${r.bad.slice(0, 4).join(' || ')}`);
    return `${r.n} controls named`;
  });
}
async function focusCheck(T, maxTabs = 140) {
  await step(T, 'keyboard focus is visible', async () => {
    const pg = T.pg;
    // start tabbing from the top of the document: focus a throwaway element placed before everything else
    await ev(pg, () => {
      document.activeElement?.blur?.();
      window.scrollTo(0, 0);
      const s = document.createElement('span');
      s.id = '__audit_start';
      s.tabIndex = -1;
      document.body.prepend(s);
      s.focus();
      window.__audit.captureFocusBase();
    });
    await pg.mouse.move(0, 0);
    const seen = new Set();
    const invisible = [], obscured = [];
    let n = 0;
    for (let i = 0; i < maxTabs; i++) {
      await pg.keyboard.press('Tab');
      const r = await ev(pg, () => window.__audit.focusInfo());
      if (!r) {
        if (n) break;
        continue;
      }
      if (seen.has(r.key)) break;
      seen.add(r.key);
      n++;
      if (!r.visible) invisible.push(r.desc);
      else if (r.obscuredBy) obscured.push(`${r.desc} under ${r.obscuredBy}`);
    }
    await ev(pg, () => document.getElementById('__audit_start')?.remove());
    const problems = [...invisible.map((d) => 'no focus style: ' + d), ...obscured.map((d) => 'focus hidden: ' + d)];
    must(!problems.length, `${problems.length} of ${n} tab stops: ${problems.slice(0, 5).join(' | ')}`);
    return `${n} tab stops checked`;
  }, 120000);
}
const linkCache = new Map();
async function linksCheck(T, ctx) {
  await step(T, 'links work', async () => {
    const pg = T.pg;
    const links = await ev(pg, () => window.__audit.links());
    const here = new URL(pg.url());
    const bad = [];
    let local = 0, ext = 0;
    for (const l of links) {
      if (/^(mailto|tel|javascript):/i.test(l.raw ?? '')) continue;
      let u;
      try {
        u = new URL(l.href);
      } catch {
        bad.push(`bad href "${l.raw}"`);
        continue;
      }
      if (u.origin !== BASE) {
        ext++;
        if (!/^https?:$/.test(u.protocol)) bad.push(`odd external link ${l.raw}`);
        continue;
      }
      local++;
      if (u.pathname === here.pathname && u.hash && (l.raw ?? '').startsWith('#')) {
        const ok = await ev(pg, (id) => !!document.getElementById(decodeURIComponent(id)), u.hash.slice(1));
        if (!ok) bad.push(`${l.raw} -> no element with that id ("${l.text}")`);
        continue;
      }
      const key = u.origin + u.pathname + u.search;
      if (!linkCache.has(key)) {
        try {
          const r = await ctx.request.get(key, {maxRedirects: 5, timeout: 20000});
          linkCache.set(key, r.status());
        } catch (e) {
          linkCache.set(key, 'ERR ' + e.message.split('\n')[0]);
        }
      }
      const st = linkCache.get(key);
      if (st !== 200) bad.push(`${u.pathname}${u.search} -> ${st} ("${l.text}")`);
    }
    must(!bad.length, `${bad.length} broken: ${[...new Set(bad)].slice(0, 5).join(' | ')}`);
    return `${local} local links OK, ${ext} external not fetched`;
  }, 180000);
}
async function sectionsCheck(T) {
  await step(T, 'every section has a heading and content', async () => {
    const pg = T.pg;
    await ev(pg, () => document.querySelectorAll('main details:not([open])').forEach((d) => (d.dataset.auditOpened = '1', (d.open = true))));
    await ev(pg, () => document.querySelectorAll('main details[data-audit-opened]').forEach((d) => d.scrollIntoView()));
    await sleep(2500);
    const s = await ev(pg, () => window.__audit.sections());
    await ev(pg, () => document.querySelectorAll('main details[data-audit-opened]').forEach((d) => ((d.open = false), delete d.dataset.auditOpened)));
    await ev(pg, () => window.scrollTo(0, 0));
    const empty = s.filter((x) => x.empty).map((x) => `"${x.name}" is empty`);
    const nohead = s.filter((x) => !x.heading).map((x) => `"${x.name}" has no heading`);
    must(s.length, 'no sections found');
    must(!empty.length && !nohead.length, [...empty, ...nohead].slice(0, 6).join('; '));
    return `${s.length} sections`;
  }, 60000);
}
async function anchorsCheck(T, scope = 'body') {
  await step(T, 'in-page links land on a visible heading (not under the sticky map)', async () => {
    const pg = T.pg;
    const hrefs = await ev(pg, (sc) => [...new Set([...document.querySelectorAll(`${sc} a[href^="#"]`)].filter((a) => a.getClientRects().length && (a.checkVisibility?.() ?? true) && !a.closest('details:not([open]) > :not(summary)') && !a.closest('.map-wrap')).map((a) => a.getAttribute('href')))].filter((h) => h.length > 1 && h !== '#main'), scope);
    if (!hrefs.length) return 'no in-page links';
    const bad = [];
    for (const h of hrefs.slice(0, 12)) {
      // the first one a reader can see (a folded earlier receipt keeps its own link hidden)
      const loc = pg.locator(`${scope} a[href="${h}"]`).filter({visible: true}).first();
      try {
        await press(T, loc);
      } catch (e) {
        bad.push(`${h}: link not clickable (${e.message.split('\n')[0].slice(0, 80)})`);
        continue;
      }
      await sleep(900);
      const r = await ev(pg, (id) => window.__audit.covered(document.getElementById(decodeURIComponent(id))), h.slice(1));
      if (!r.visible) bad.push(`${h}: ${r.why}`);
    }
    must(!bad.length, `${bad.length} of ${Math.min(12, hrefs.length)}: ${bad.slice(0, 4).join(' | ')}`);
    return `${hrefs.length} in-page links`;
  });
}
async function wordsCheck(T) {
  const w = await ev(T.pg, () => window.__audit.words());
  words.push({page: T.page, path: T.path, total: w.total, blocks: w.blocks});
}
/** the per-page checks every page gets; run last so errors from the interactions count too */
async function commonChecks(T, ctx, {links = true, focus = true, sections = false} = {}) {
  // a page that closed under it (a crashed renderer on a loaded machine) fails here instead of stopping the audit
  if (!T.pg || T.pg.isClosed()) return record('FAIL', T, 'common checks', 'the page closed before the common checks ran');
  if (sections && T.vp === 'desktop') await sectionsCheck(T);
  if (T.vp === 'phone') await hscrollCheck(T);
  if (T.vp === 'phone') await tapCheck(T);
  await namesCheck(T);
  if (T.vp === 'desktop') {
    await wordsCheck(T);
    if (focus) await focusCheck(T);
    if (links) await linksCheck(T, ctx);
  }
  await hydrationCheck(T);
  await consoleCheck(T);
}

// ------------------------------------------------------------------------------------------------ home
const CITIES = [
  ['Delhi', [77.209, 28.6139]],
  ['Bengaluru', [77.5946, 12.9716]],
  ['Mumbai', [72.8777, 19.076]],
  ['Chennai', [80.2707, 13.0827]],
  ['Hyderabad', [78.4867, 17.385]],
  ['Kolkata', [88.3639, 22.5726]],
];
async function auditHome(vp) {
  const ctx = await newCtx(vp);
  // the combined view (mode All): every layer and chip, as the home page was before the mode switch
  const T = {page: 'home', vp, path: '/?mode=all'};
  T.pg = await open(ctx, '/?mode=all');
  const pg = T.pg;
  const ok = await step(T, 'map renders with highways, rail, metro and fast trains (mode All)', async () => {
    await mapReady(pg);
    await homeSettled(pg);
    const c = await ev(pg, () => Object.fromEntries(['roads', 'expressways', 'rail', 'metro', 'fast'].map((k) => [k, window.__audit.count(k)])));
    must(Object.values(c).every((n) => n > 0), 'a layer drew nothing: ' + JSON.stringify(c));
    return JSON.stringify(c);
  });
  if (!ok) {
    await consoleCheck(T);
    await ctx.close();
    return;
  }
  const home = await ev(pg, () => {
    const m = window.__audit.map();
    return {c: m.getCenter().toArray(), z: m.getZoom()};
  });
  const national = async () => {
    await ev(pg, (h) => window.__audit.jump(h.c, h.z), home);
    await idle(pg);
  };
  await showMap(pg);

  // ---- tapping lines (national view: highway, rail)
  // dense national views (a phone at zoom 3) may have no spot where one line is alone under a fingertip: zoom in
  const findAt = async (kind) => {
    let t;
    for (const dz of [0, 1.5, 3]) {
      await ev(pg, ({c, z}) => window.__audit.jump(c, z), {c: home.c, z: home.z + dz});
      await idle(pg);
      t = await ev(pg, (k) => window.__audit.findTarget(k), kind);
      if (!t.err) return t;
    }
    return t;
  };
  await step(T, 'tap a highway line opens its card; close button closes it', async () => {
    const t = await findAt('highway');
    must(!t.err, t.err);
    return lineCard(T, 'highway', 'button', (tgt, card) => {
      must(card.h3, 'highway card has no title');
      must(!card.href || tgt.ids.some((id) => card.href.includes('/p/' + id + '/')), `card links to ${card.href}, tapped ${tgt.ids.join(' / ')}`);
    });
  });
  const railTarget = await findAt('rail');
  await step(T, 'tap a rail line opens its card; tap on empty map closes it', () =>
    lineCard(T, 'rail', 'empty', (tgt, card) => {
      const fast = tgt.layer.startsWith('ft');
      must(card.href === `/r/${tgt.id}/` || (fast && card.href?.startsWith('/m/')), `card links to ${card.href}, tapped rail ${tgt.id}`);
      must(card.h3 === tgt.name || (card.panel && card.h3.includes(tgt.name)), `card says "${card.h3}", tapped "${tgt.name}"`);
    }),
  );

  // ---- Highway status key
  const rows = await ev(pg, () => [...document.querySelectorAll('.key-row')].map((b) => b.querySelector('.lab')?.textContent.trim() ?? b.textContent.trim()));
  let first = true;
  for (const [k, lab] of rows.entries()) {
    await step(T, `status key "${lab}" pins it and fades the rest incl. rail/metro`, async () => {
      const key = STATUS_BY_LABEL[lab];
      must(key, `no status key for label "${lab}"`);
      const idx = STATUS_KEYS.indexOf(key);
      await press(T, pg.locator('.key-row').nth(k));
      must(await waitFor(pg, (i) => document.querySelectorAll('.key-row')[i]?.getAttribute('aria-pressed') === 'true', k, 3000), 'row not pressed after tap');
      await sleep(400);
      const o = await ev(pg, () => window.__audit.opac());
      const lit = Object.keys(o).filter((id) => /^l\d$/.test(id) && num(o[id]) > 0.1);
      must(lit.length === 1 && lit[0] === 'l' + idx, `expected only ${key} (l${idx}) lit, lit: [${lit.join(',')}]`);
      const others = Object.entries(o).filter(([id]) => !/^l\d$/.test(id));
      must(others.length, 'metro / rail layers not loaded');
      const notFaded = others.filter(([, v]) => !(num(v) <= 0.07)).map(([id, v]) => `${id}=${JSON.stringify(v)}`);
      must(!notFaded.length, `not faded: ${notFaded.slice(0, 5).join(', ')}`);
      must(await pg.locator('.key-all').isVisible(), '"Show all" not shown');
      if (first && !railTarget.err) {
        first = false;
        await showMap(pg);
        const p = await ev(pg, (ll) => window.__audit.toScreen(ll), railTarget.ll);
        await tapAt(T, p.x, p.y);
        await sleep(900);
        const popped = await ev(pg, (sel) => document.querySelector(sel)?.innerText.replace(/\s+/g, ' ').slice(0, 80) ?? null, CARD);
        if (popped) {
          await ev(pg, () => (document.querySelector('.map-pop .pop-close') ?? document.querySelector('.lm-panel .lm-close'))?.click());
          // a lit highway right under the same spot may open its own card: only the faded rail line must not
          if (popped.includes(railTarget.name) || !/^\s*(PROJECT|Project)\b/.test(popped)) throw new Fail(`faded rail line "${railTarget.name}" still opens a card: ${popped}`);
        }
        return `l${idx} lit; ${others.length} other layers at <=0.07; faded rail line not tappable`;
      }
      return `l${idx} lit; ${others.length} other layers at <=0.07`;
    });
  }
  await step(T, 'status key: tapping the pinned row again unpins it', async () => {
    const loc = pg.locator('.key-row[aria-pressed="true"]');
    must((await loc.count()) === 1, 'no pinned row');
    await press(T, loc.first());
    must(await waitFor(pg, () => !document.querySelector('.key-row[aria-pressed="true"]'), null, 3000), 'still pressed');
    await press(T, pg.locator('.key-row').first());
  });
  await step(T, '"Show all" restores every status and rail/metro', async () => {
    await press(T, pg.locator('.key-all'));
    must(await waitFor(pg, () => !document.querySelector('.key-row[aria-pressed="true"]') && !document.querySelector('.key-all'), null, 3000), 'a row is still pinned or "Show all" still shown');
    await ev(pg, () => window.scrollTo(0, 0));
    await sleep(900);
    const o = await ev(pg, () => window.__audit.opac());
    const dim = Object.keys(o).filter((id) => /^l\d$/.test(id) && !(num(o[id]) > 0.1));
    const faded = Object.entries(o).filter(([id, v]) => !/^l\d$/.test(id) && num(v) <= 0.07).map(([id]) => id);
    must(!dim.length && !faded.length, `still dim: [${dim.join(',')}] still faded: [${faded.join(',')}]`);
  });

  // ---- story chapters light the map
  const cues = await ev(pg, () => [...document.querySelectorAll('article.cue[data-cue]')].map((a) => a.dataset.cue));
  for (const key of cues) {
    await step(T, `scrolling to story chapter "${key}" lights the map`, async () => {
      const frac = vp === 'phone' ? 0.63 : 0.39;
      await ev(pg, ({key, frac}) => {
        const el = document.querySelector(`article.cue[data-cue="${key}"]`);
        window.__audit.scrollBy(0, el.getBoundingClientRect().top - innerHeight * frac);
      }, {key, frac});
      must(await waitFor(pg, (k) => document.querySelector(`article.cue[data-cue="${k}"]`)?.dataset.active === 'true', key, 3000), 'chapter not marked active');
      await sleep(400);
      const o = await ev(pg, () => window.__audit.opac());
      const expect = (CUES[key] ?? []).map((s) => 'l' + STATUS_KEYS.indexOf(s)).sort();
      const lit = Object.keys(o).filter((id) => /^l\d$/.test(id) && num(o[id]) > 0.1).sort();
      must(expect.length && lit.join() === expect.join(), `lit [${lit}] expected [${expect}]`);
      const notFaded = Object.entries(o).filter(([id, v]) => !/^l\d$/.test(id) && !(num(v) <= 0.07)).map(([id]) => id);
      must(!notFaded.length, `rail/metro not faded: ${notFaded.slice(0, 4).join(',')}`);
      return `lit ${lit.join(',')}`;
    });
  }
  await step(T, 'scrolling back up from the story clears the lit chapter', async () => {
    // a reader's wheel / swipe, over the text (on wide screens the wheel over the map zooms it)
    await ev(pg, () => {
      const el = document.querySelector('article.cue[data-cue]');
      window.__audit.scrollBy(0, el.getBoundingClientRect().top - innerHeight * (innerWidth < 1024 ? 0.63 : 0.39));
    });
    await waitFor(pg, () => !!document.querySelector('article.cue[data-active="true"]'), null, 3000);
    const lit = await ev(pg, () => document.querySelector('article.cue[data-active="true"]')?.dataset.cue ?? 'none');
    await pg.mouse.move(vp === 'phone' ? 195 : 240, vp === 'phone' ? 760 : 640);
    for (let i = 0; i < 80 && (await ev(pg, () => window.__audit.y())) > 0; i++) {
      await pg.mouse.wheel(0, -160);
      await sleep(50);
    }
    await sleep(900);
    const st = await ev(pg, () => ({y: window.__audit.y(), chapter: document.querySelector('article.cue[data-active="true"]')?.dataset.cue ?? null, mx: window.__audit.opac()['mx-open'], hero: (() => { const r = document.querySelector('.hero').getBoundingClientRect(); return [Math.round(r.top), Math.round(r.bottom)]; })(), band: innerWidth < 1024 ? [Math.round(innerHeight * 0.62), Math.round(innerHeight * 0.82)] : [Math.round(innerHeight * 0.38), Math.round(innerHeight * 0.58)]}));
    must(!st.chapter, `back at the top (scrollY ${st.y}) chapter "${st.chapter}" still lights the map; metro opacity ${st.mx}, so metro / rail stay faded, untappable and without station names (hero spans ${st.hero[0]}-${st.hero[1]}px, the observer band is ${st.band[0]}-${st.band[1]}px)`);
    return `"${lit}" cleared`;
  });
  // start the rest from a clean page, so one stuck state does not fail every check after it
  await reloadKeep(pg);
  await mapReady(pg);
  await homeSettled(pg);

  // ---- map filter chips
  await national();
  await showMap(pg);
  const chips = await ev(pg, () => [...document.querySelectorAll('.mf-chip[data-cat]')].map((c) => ({cat: c.dataset.cat, lab: c.querySelector('.mf-lab')?.textContent.trim(), disabled: c.getAttribute('aria-disabled') === 'true'})));
  must(chips.length, 'no filter chips');
  // "State & city roads" is the one chip that starts off (its data loads only when asked for): it has its own check
  const stateChip = chips.find((c) => c.cat === 'state');
  if (stateChip)
    await step(T, 'filter chip "State & city roads" is off by default, loads its layer only when tapped, sets ?show=', async () => {
      const loc = pg.locator('.mf-chip[data-cat="state"]');
      must((await loc.getAttribute('aria-pressed')) === 'false', 'on by default');
      must(!(await ev(pg, () => performance.getEntriesByType('resource').some((r) => /\/d\/roads-map\.json/.test(r.name)))), 'd/roads-map.json was fetched before the chip was tapped');
      must((await ev(pg, () => window.__audit.count('state'))) === 0, 'state roads drawn while the chip is off');
      const others = await ev(pg, () => ['roads', 'expressways', 'rail', 'metro', 'fast'].map((k) => [k, window.__audit.count(k)]));
      await press(T, loc);
      must((await loc.getAttribute('aria-pressed')) === 'true', 'not pressed after tap');
      must(await waitFor(pg, () => window.__audit.count('state') > 0, null, 15000), 'nothing drawn after switching on');
      const n = await ev(pg, () => window.__audit.count('state'));
      const show = new URL(pg.url()).searchParams.get('show');
      must(show !== null && show.split(',').includes('state'), `URL show=${show} after switching state roads on`);
      const after = await ev(pg, () => ['roads', 'expressways', 'rail', 'metro', 'fast'].map((k) => [k, window.__audit.count(k)]));
      must(after.every(([k, c], i) => c > 0 === others[i][1] > 0), `switching state roads on changed another layer: ${JSON.stringify(others)} -> ${JSON.stringify(after)}`);
      must(await waitFor(pg, (lab) => [...document.querySelectorAll('.line-key li')].some((li) => li.textContent.includes(lab)), EN.home.filter.state, 3000), 'no line-style entry for state & city roads in the key');
      await press(T, loc);
      must(await waitFor(pg, () => window.__audit.count('state') === 0, null, 6000), 'still drawn after switching off');
      must(new URL(pg.url()).searchParams.get('show') === null, `URL still has show= after back to the default: ${pg.url()}`);
      return `${n} features drawn; show=${show}`;
    });
  // "Maintenance" starts off too (contract 2.22): on, it draws only maintenance-type lines that lead their stretch
  if (chips.some((c) => c.cat === 'maint'))
    await step(T, 'filter chip "Maintenance" is off by default and draws only maintenance-type lines when on', async () => {
      const loc = pg.locator('.mf-chip[data-cat="maint"]');
      must((await loc.getAttribute('aria-pressed')) === 'false', 'on by default');
      must((await ev(pg, () => window.__audit.count('maint'))) === 0, 'maintenance lines drawn while the chip is off');
      if (await loc.getAttribute('aria-disabled')) return 'chip disabled (nothing drawn)';
      await press(T, loc);
      must(await waitFor(pg, () => window.__audit.count('maint') > 0, null, 8000), 'nothing drawn after switching on');
      const n = await ev(pg, () => window.__audit.count('maint'));
      await press(T, loc);
      must(await waitFor(pg, () => window.__audit.count('maint') === 0, null, 6000), 'still drawn after switching off');
      return `${n} maintenance-type features when on`;
    });
  for (const ch of chips.filter((c) => c.cat !== 'state' && c.cat !== 'maint')) {
    await step(T, `filter chip "${ch.lab}" toggles ${ch.cat} and ?show=`, async () => {
      if (ch.disabled) return 'chip disabled (nothing drawn)';
      const loc = pg.locator(`.mf-chip[data-cat="${ch.cat}"]`);
      const before = await ev(pg, (c) => window.__audit.count(c), ch.cat);
      must(before > 0, `${ch.cat} drew nothing before the toggle`);
      await press(T, loc);
      must((await loc.getAttribute('aria-pressed')) === 'false', 'chip still pressed');
      must(await waitFor(pg, (c) => window.__audit.count(c) === 0, ch.cat, 6000), `${ch.cat} still drawn after switching off (${await ev(pg, (c) => window.__audit.count(c), ch.cat)} features)`);
      const show = new URL(pg.url()).searchParams.get('show');
      must(show !== null && !show.split(',').includes(ch.cat), `URL show=${show} after switching ${ch.cat} off`);
      const rest = await ev(pg, (c) => ['roads', 'expressways', 'rail', 'metro', 'fast'].filter((k) => k !== c).map((k) => [k, window.__audit.count(k)]), ch.cat);
      must(rest.every(([, n]) => n > 0), `switching ${ch.cat} off also hid: ${rest.filter(([, n]) => !n).map(([k]) => k)}`);
      await press(T, loc);
      must(await waitFor(pg, (c) => window.__audit.count(c) > 0, ch.cat, 8000), `${ch.cat} not drawn again after switching on`);
      must(new URL(pg.url()).searchParams.get('show') === null, `URL still has show= after all on: ${pg.url()}`);
      return `${before} features -> 0 -> back; show=${show}`;
    });
  }
  await step(T, '?show=metro,rail in the URL opens All with those chips and layers', async () => {
    // the same page, navigated (one map in the browser at a time), then back to the combined view for the checks below
    try {
      await pg.goto(BASE + '/?show=metro,rail', {waitUntil: 'load'});
      await mapReady(pg, 150000);
      await homeSettled(pg);
      const mode = await ev(pg, () => document.querySelector('[data-slot="mode-switch"] [aria-checked="true"]')?.dataset.mode ?? null);
      must(mode === 'all', `a show list spanning metro and rail opened mode "${mode}", not All`);
      must(await waitFor(pg, () => window.__audit.count('metro') > 0 && window.__audit.count('rail') > 0, null, 40000), 'metro or rail not drawn');
      const st = await ev(pg, () => Object.fromEntries([...document.querySelectorAll('.mf-chip[data-cat]')].map((c) => [c.dataset.cat, [c.getAttribute('aria-pressed'), window.__audit.count(c.dataset.cat)]])));
      const bad = Object.entries(st).filter(([c, [pr, n]]) => (['metro', 'rail'].includes(c) ? pr !== 'true' || !(n > 0) : pr !== 'false' || n !== 0));
      must(!bad.length, 'wrong: ' + bad.map(([c, v]) => `${c} pressed=${v[0]} drawn=${v[1]}`).join(', '));
      await pg.goto(BASE + '/?show=none', {waitUntil: 'load'});
      await mapReady(pg, 150000);
      await homeSettled(pg);
      const none = await ev(pg, () => [...document.querySelectorAll('.mf-chip[data-cat]')].filter((c) => c.getAttribute('aria-pressed') === 'true' || window.__audit.count(c.dataset.cat) > 0).map((c) => c.dataset.cat));
      must(!none.length, `show=none still shows ${none}`);
    } finally {
      await pg.goto(BASE + '/?mode=all', {waitUntil: 'load'}).catch(() => {});
      await mapReady(pg, 150000).catch(() => {});
      await homeSettled(pg).catch(() => {});
      await ev(pg, (h) => window.__audit.jump(h.c, h.z), home).catch(() => {});
    }
  }, 480000);

  // ---- metro: line card, station card, station names on zoom
  let city = null;
  await step(T, 'tap a metro line opens its card; Escape closes it', async () => {
    let last = '';
    for (const [name, c] of CITIES) {
      await ev(pg, (c) => window.__audit.jump(c, 10.6), c);
      await idle(pg);
      const t = await ev(pg, () => window.__audit.findTarget('metro'));
      if (t.err) {
        last = `${name}: ${t.err}`;
        continue;
      }
      city = [name, c];
      return lineCard(T, 'metro', 'escape', (tgt, card) => {
        must(card.href === `/m/${tgt.id}/` || (tgt.src === 'metro' && card.href?.startsWith('/m/')), `card links to ${card.href}, tapped metro ${tgt.id}`);
        must(card.h3 === tgt.name || (card.panel && (card.h3.includes(tgt.name) || card.h3.includes(tgt.name.replace(/^.*?:\s*/, '')))), `card says "${card.h3}", tapped "${tgt.name}"`);
      });
    }
    throw new Fail('no tappable metro line in any city: ' + last);
  }, 150000);
  await step(T, 'zoom in on a metro city shows station names', async () => {
    const [name, c] = city ?? CITIES[0];
    await ev(pg, (c) => window.__audit.jump(c, 10.7), c);
    await idle(pg);
    const atCity = await ev(pg, () => window.__audit.stationLabels().length);
    const zin = pg.locator(`.map-tools button[aria-label="${EN.map.zoom_in}"]`);
    await press(T, zin);
    await waitFor(pg, () => window.__audit.zoom() >= 11.6, null, 3000);
    await idle(pg);
    await sleep(600);
    const z = await zoomOf(pg);
    const names = await ev(pg, () => window.__audit.stationLabels());
    must(z >= 11.5, `zoom-in button reached only zoom ${z.toFixed(2)}`);
    const stations = await ev(pg, () => window.__audit.count('stations'));
    if (names.length < 3) throw new Fail(`${name}: ${stations} station dots, ${names.length} station names [${await ev(pg, () => window.__audit.state())}]`);
    return `${name} z${z.toFixed(1)}: ${names.length} names (${atCity} before zoom-in), e.g. ${names.slice(0, 4).join(', ')}`;
  });
  await step(T, 'tap a metro station opens its card; close button closes it', async () => {
    const [, c] = city ?? CITIES[0];
    await ev(pg, (c) => window.__audit.jump(c, 12), c);
    await idle(pg);
    return lineCard(T, 'station', 'button', (tgt, card) => {
      must(card.h3 === tgt.name, `station card says "${card.h3}", tapped "${tgt.name}"`);
      must(/station/i.test(card.kind), `card kind "${card.kind}" is not a station`);
    });
  });

  // ---- map tools
  await national();
  await step(T, 'zoom in / zoom out buttons', async () => {
    const z0 = await zoomOf(pg);
    await press(T, pg.locator(`.map-tools button[aria-label="${EN.map.zoom_in}"]`));
    must(await waitFor(pg, (z) => window.__audit.zoom() > z + 0.8, z0, 3000), 'zoom in did nothing');
    await idle(pg);
    const z1 = await zoomOf(pg);
    await press(T, pg.locator(`.map-tools button[aria-label="${EN.map.zoom_out}"]`));
    must(await waitFor(pg, (z) => window.__audit.zoom() < z - 0.8, z1, 3000), 'zoom out did nothing');
    return `${z0.toFixed(2)} -> ${z1.toFixed(2)} -> ${(await zoomOf(pg)).toFixed(2)}`;
  });
  await step(T, '"Back to all of India" button refits India', async () => {
    await ev(pg, (c) => window.__audit.jump(c, 9), CITIES[0][1]);
    await idle(pg);
    await press(T, pg.locator(`.map-tools button[aria-label="${EN.search.back}"]`));
    must(await waitFor(pg, (z) => Math.abs(window.__audit.zoom() - z) < 0.35, home.z, 5000), `zoom ${(await zoomOf(pg)).toFixed(2)}, India is ${home.z.toFixed(2)}`);
  });
  await step(T, '"Replay intro" replays the intro', async () => {
    await idle(pg);
    await press(T, pg.locator(`.map-tools button[aria-label="${EN.home.replay}"]`));
    must(await waitFor(pg, (z) => window.__audit.zoom() < z - 0.3, home.z, 1500), 'camera did not jump out');
    must(await waitFor(pg, (z) => Math.abs(window.__audit.zoom() - z) < 0.2, home.z, 9000), 'camera did not settle back on India');
    await homeSettled(pg);
  });
  await step(T, 'theme switch (Night | Field Atlas | match device) sets each and recolours the map', async () => {
    // wide screens: in the bar; phones: behind the compact control (components/shell/bar.tsx)
    const seen = [];
    for (const k of ['light', 'dark', 'system']) {
      if (!(await pg.locator(`.tsw-opt[data-k="${k}"]`).first().isVisible())) await press(T, pg.locator('.bar-more-btn'));
      await press(T, pg.locator(`.tsw-opt[data-k="${k}"]`).first());
      await sleep(700);
      seen.push([await ev(pg, () => document.documentElement.dataset.theme ?? 'system'), JSON.stringify(await ev(pg, () => window.__audit.bg()))]);
    }
    if (await pg.locator('.bar-more[data-open]').count()) await pg.keyboard.press('Escape');
    const themes = seen.map((s) => s[0]).join('>');
    must(new Set(seen.map((s) => s[0])).size === 3, `themes ${themes}`);
    const light = seen.find((s) => s[0] === 'light'), dark = seen.find((s) => s[0] === 'dark');
    must(light && dark && light[1] !== dark[1], `map background did not change: ${light?.[1]} / ${dark?.[1]}`);
    return themes;
  });
  await step(T, '"What this means" opens and closes', async () => {
    const b = pg.locator('.caveat-btn[aria-controls="caveat"]');
    await press(T, b);
    must((await b.getAttribute('aria-expanded')) === 'true' && (await pg.locator('#caveat').isVisible()), 'did not open');
    await press(T, b);
    must((await b.getAttribute('aria-expanded')) === 'false' && !(await pg.locator('#caveat').isVisible()), 'did not close');
  });
  if (await pg.locator('.older-row input').count())
    await step(T, 'older MoRTH / NHIDCL checkbox draws and hides them', async () => {
      await showMap(pg);
      const cb = pg.locator('.older-row input');
      await press(T, cb);
      must(await waitFor(pg, () => window.__audit.count('older') > 0, null, 10000), 'nothing drawn after ticking');
      await press(T, cb);
      must(await waitFor(pg, () => window.__audit.count('older') === 0, null, 5000), 'still drawn after unticking');
    });
  if (await pg.locator('.folded .caveat-btn').count())
    await step(T, '"records with no published status" fold opens', async () => {
      const b = pg.locator('.folded .caveat-btn').first();
      const before = await pg.locator('.folded li').count();
      await press(T, b);
      must(await waitFor(pg, (n) => document.querySelectorAll('.folded li').length > n, before, 8000), 'no list appeared');
    });
  await step(T, 'top-state chip in the story opens that state', async () => {
    const chip = pg.locator('.cue .chips .chip-btn').first();
    const lab = (await chip.innerText()).trim();
    await press(T, chip);
    must(await waitFor(pg, () => new URLSearchParams(location.search).get('place')?.startsWith('state:'), null, 8000), `URL ${pg.url()}`);
    must(await waitFor(pg, () => !!document.querySelector('h1.place-h1'), null, 5000), 'no place headline');
    await press(T, pg.locator('.back-btn'));
    must(await waitFor(pg, () => !new URLSearchParams(location.search).get('place') && !document.querySelector('h1.place-h1'), null, 5000), 'back did not return to India');
    return lab;
  });
  await ev(pg, () => window.scrollTo(0, 0));
  await step(T, 'deep-linked story chapters (#cue-…) land visible', async () => {
    must(await waitFor(pg, (n) => document.querySelectorAll('article.cue[data-cue]').length >= n, cues.length, 8000), 'story did not come back');
    const bad = [];
    for (const key of cues) {
      const r = await ev(pg, (k) => {
        const el = document.getElementById('cue-' + k);
        el.scrollIntoView();
        return window.__audit.covered(el);
      }, key);
      if (!r.visible) bad.push(`#cue-${key}: ${r.why}`);
    }
    must(!bad.length, bad.slice(0, 3).join(' | '));
  });
  await ev(pg, () => window.scrollTo(0, 0));
  await commonChecks(T, ctx);
  await ctx.close();
}

// ------------------------------------------------------------------------------------------------ home: search + place view
async function auditSearch(vp) {
  const ctx = await newCtx(vp);
  const search = async (T, q) => {
    T.pg = await open(ctx, '/');
    const pg = T.pg;
    await mapReady(pg);
    const input = pg.locator('.search input[role="combobox"]');
    await press(T, input);
    await input.fill(q);
    must(await waitFor(pg, () => !!document.querySelector('.suggest li[role="option"]:not(.s-empty)'), null, 12000), `no suggestions for "${q}": ${await ev(pg, () => document.querySelector('.suggest')?.innerText.slice(0, 80) ?? 'list not shown')}`);
    const firstHit = (await pg.locator('.suggest li[role="option"]').first().innerText()).replace(/\s+/g, ' ').trim();
    await input.press('Enter');
    await waitFor(pg, () => /[?&]place=/.test(location.search) || location.pathname !== '/', null, 10000);
    return firstHit;
  };
  // Vadodara: place view, area switch, back
  {
    const T = {page: 'home-search', vp, path: '/?place=…'};
    await step(T, 'search "Vadodara" opens the place view', async () => {
      const hit = await search(T, 'Vadodara');
      const pg = T.pg;
      must(/place=/.test(pg.url()), `URL ${pg.url()} (first suggestion: ${hit})`);
      must(await waitFor(pg, () => /Vadodara/.test(document.querySelector('h1.place-h1')?.textContent ?? ''), null, 8000), 'no "Vadodara" place headline');
      must(await waitFor(pg, () => !!document.querySelector('.results .place-sec, .results .near-h'), null, 12000), 'place results did not load');
      must(await waitFor(pg, () => window.__audit.zoom() > 6, null, 6000), `map did not fly to Vadodara (zoom ${(await zoomOf(pg))?.toFixed(2)})`);
      return `first suggestion "${hit}"`;
    }, 60000);
    if (T.pg) {
      const pg = T.pg;
      await step(T, 'place view: area switch changes the area', async () => {
        const btns = pg.locator('.area-switch button');
        must((await btns.count()) > 1, 'no area switch for Vadodara');
        const before = new URL(pg.url()).searchParams.get('place');
        const other = pg.locator('.area-switch button[aria-pressed="false"]').first();
        const lab = (await other.innerText()).trim();
        await press(T, other);
        must(await waitFor(pg, (b) => new URLSearchParams(location.search).get('place') !== b, before, 5000), 'URL place did not change');
        must(await waitFor(pg, (l) => [...document.querySelectorAll('.area-switch button')].find((b) => b.textContent.trim() === l)?.getAttribute('aria-pressed') === 'true', lab, 5000), `"${lab}" not pressed after tap`);
        return `${before} -> ${new URL(pg.url()).searchParams.get('place')} ("${lab}")`;
      });
      await waitFor(pg, () => !!document.querySelector('.results .place-sec'), null, 12000);
      // the previous area's sections are still in the DOM while the new area's results load: tapping a jump link
      // then measures a heading that is about to be replaced (seen as "#pl-hw off-screen" now and then). Let the
      // switched area's data arrive and the sections settle before the links are tried.
      await pg.waitForLoadState('networkidle').catch(() => {});
      await sleep(1000);
      await anchorsCheck(T, '.home');
      if (vp === 'phone') await hscrollCheck(T);
      await namesCheck(T, 'place view: every control has an accessible name');
      if (vp === 'desktop') await wordsCheck({...T, page: 'home place view (Vadodara)'});
      await step(T, 'place view: back returns to India', async () => {
        await press(T, pg.locator('.back-btn'));
        must(await waitFor(pg, () => !new URLSearchParams(location.search).get('place') && !document.querySelector('h1.place-h1') && !!document.querySelector('.story'), null, 6000), `still in the place view (${pg.url()})`);
        must(await waitFor(pg, () => window.__audit.zoom() < 5, null, 6000), `map stayed zoomed in (${(await zoomOf(pg)).toFixed(2)})`);
      });
      await step(T, 'place view: browser Back reopens the previous view', async () => {
        await pg.goBack();
        must(await waitFor(pg, () => !!document.querySelector('h1.place-h1'), null, 8000), `Back after leaving the place did not reopen it (${pg.url()})`);
        await pg.goForward();
        must(await waitFor(pg, () => !document.querySelector('h1.place-h1') && !!document.querySelector('.story'), null, 6000), 'Forward did not return to India');
      });
      await hydrationCheck(T);
      await consoleCheck(T);
      await pg.close();
      // a fresh search, then the browser's Back, then the map's own India button
      await step(T, 'place view: browser Back returns to India', async () => {
        await search(T, 'Vadodara');
        must(await waitFor(T.pg, () => !!document.querySelector('h1.place-h1'), null, 8000), 'place not open');
        await T.pg.goBack();
        must(await waitFor(T.pg, () => !document.querySelector('h1.place-h1') && !!document.querySelector('.story'), null, 6000), `Back did not return to India (${T.pg.url()})`);
      }, 60000);
      await step(T, 'place view: map "Back to all of India" button closes the place', async () => {
        await T.pg.goForward();
        must(await waitFor(T.pg, () => !!document.querySelector('h1.place-h1'), null, 8000), 'Forward did not reopen the place');
        await showMap(T.pg);
        await press(T, T.pg.locator(`.map-tools button[aria-label="${EN.search.back}"]`));
        must(await waitFor(T.pg, () => !document.querySelector('h1.place-h1'), null, 6000), 'still in the place view');
      });
      const pg2 = T.pg;
      await step(T, 'search: clear button empties the box', async () => {
        await ev(pg2, () => window.scrollTo(0, 0));
        const input = pg2.locator('.search input[role="combobox"]');
        await input.fill('Pune');
        await press(T, pg2.locator(`.search button[aria-label="${EN.search.clear}"]`));
        must((await input.inputValue()) === '', 'box not cleared');
      });
      await hydrationCheck(T);
      await consoleCheck(T);
      await pg2.close();
    }
  }
  for (const [q, check] of [
    ['NH 44', (pg, hit) => {
      const u = new URL(pg.url());
      must(/^nh:/i.test(u.searchParams.get('place') ?? ''), `went to ${u.pathname}${u.search} (first suggestion: ${hit})`);
    }],
    ['Bengaluru metro', (pg, hit) => {
      const u = new URL(pg.url());
      must(/bengaluru/i.test(hit), `first suggestion "${hit}"`);
      must(/place=/.test(u.search) || /^\/(metro|m)\//.test(u.pathname), `went to ${u.pathname}${u.search}`);
    }],
  ]) {
    const T = {page: 'home-search', vp, path: '/'};
    await step(T, `search "${q}" opens the right view`, async () => {
      const hit = await search(T, q);
      check(T.pg, hit);
      const pg = T.pg;
      const u = new URL(pg.url());
      if (u.searchParams.get('place')) must(await waitFor(pg, () => !!document.querySelector('h1.place-h1'), null, 8000), 'no place headline');
      else must(await waitFor(pg, () => /Bengaluru/i.test(document.querySelector('h1')?.textContent ?? ''), null, 10000), `page h1: ${await ev(pg, () => document.querySelector('h1')?.textContent)}`);
      const where = u.searchParams.get('place') ? `place view ${u.searchParams.get('place')}` : `navigated to ${u.pathname}`;
      return `first suggestion "${hit}" -> ${where}`;
    }, 60000);
    if (T.pg) {
      await hydrationCheck(T);
      await T.pg.close();
    }
  }
  await ctx.close();
}

// ------------------------------------------------------------------------------------------------ detail pages
async function followAndTellUs(T, ctx, {panel = false} = {}) {
  const pg = T.pg;
  if (await pg.locator('[data-follow] button').count())
    await step(T, 'Follow toggles on and off', async () => {
      const b = pg.locator('[data-follow] button').first();
      const t0 = (await b.innerText()).trim();
      await press(T, b);
      must(await waitFor(pg, (lab) => document.querySelector('[data-follow] button')?.textContent.trim() === lab, EN.follow.button_on, 3000), `button says "${(await b.innerText()).trim()}" after tap`);
      const stored = await ev(pg, () => JSON.parse(localStorage.getItem('kch-follow') || '{}').items?.length ?? 0);
      must(stored > 0, 'nothing saved in this browser');
      if (panel) {
        const home = await open(ctx, '/');
        try {
          must(await waitFor(home, () => !!document.querySelector('#following li[data-follow-item]'), null, 8000), 'home has no "Following" panel');
          const n = await home.locator('#following li[data-follow-item]').count();
          await press({...T, pg: home}, home.locator('#following button').filter({hasText: EN.follow.unfollow}).first());
          must(await waitFor(home, () => !document.querySelector('#following'), null, 4000), 'Unfollow on home did not remove the panel');
          await pg.reload({waitUntil: 'load'});
          must(await waitFor(pg, (lab) => document.querySelector('[data-follow] button')?.textContent.trim() === lab, EN.follow.button, 5000), 'page still says Following after Unfollow on home');
          return `"${t0}" -> Following; home panel listed ${n}, Unfollow there cleared it`;
        } finally {
          await home.close();
        }
      }
      await press(T, b);
      must(await waitFor(pg, (lab) => document.querySelector('[data-follow] button')?.textContent.trim() === lab, EN.follow.button, 3000), 'did not switch back to Follow');
      return `"${t0}" -> Following -> Follow`;
    });
  if (await pg.locator('details[data-tellus]').count())
    await step(T, '"Tell us": the footer\'s "Report a mistake" opens this page\'s form; it closes again (not submitted)', async () => {
      const d = pg.locator('details[data-tellus]');
      const s = d.locator('summary');
      if ((await d.getAttribute('data-tucked')) !== null) {
        must(!(await d.isVisible()), 'the tucked form still shows a row of its own');
        const a = pg.locator('.site-foot [data-slot="foot-report"]');
        must(await waitFor(pg, () => document.querySelector('.site-foot [data-slot="foot-report"]')?.getAttribute('href')?.endsWith('#tellus-form'), null, 3000), 'the footer link does not point at this page\'s form');
        await press(T, a);
      } else await press(T, s);
      must(await waitFor(pg, () => document.querySelector('details[data-tellus]')?.open && !!document.querySelector('details[data-tellus] form input[type=radio]'), null, 3000), 'form did not open');
      const radio = d.locator('input[type=radio]').first();
      await press(T, radio);
      must(await radio.isChecked(), 'a report kind cannot be picked');
      await press(T, s);
      must(await waitFor(pg, () => !document.querySelector('details[data-tellus]').open, null, 3000), 'did not close');
      must(!tellusPosts.length, 'a report was sent: ' + tellusPosts.join(', '));
    });
}
async function overlayCard(T) {
  await step(T, 'tap a line on the map opens its card and it closes', async () => {
    const pg = T.pg;
    await showMap(pg);
    // stations sit every few pixels at the fitted zoom, and a tap within 8 px of one opens the station: zoom in
    let tgt = await ev(pg, () => window.__audit.findTarget('overlay'));
    for (const dz of [1.5, 3]) {
      if (!tgt.err) break;
      await ev(pg, (dz) => {
        const m = window.__audit.map();
        window.__audit.jump(m.getCenter().toArray(), m.getZoom() + dz);
      }, dz);
      await idle(pg);
      tgt = await ev(pg, () => window.__audit.findTarget('overlay'));
    }
    must(!tgt.err, tgt.err);
    await tapAt(T, tgt.x, tgt.y);
    must(await waitFor(pg, () => !!document.querySelector('.map-pop h3'), null, 5000), `tap on "${tgt.id}" opened no card`);
    const h3 = await ev(pg, () => document.querySelector('.map-pop h3').textContent.trim());
    await press(T, pg.locator('.map-pop .pop-close'));
    must(await popGone(pg), 'card did not close');
    return `"${h3}"`;
  });
}
/**
 * The milestones tracker ("Where it stands") on highway and corridor pages (contract 2.16, road milestones): one tracker per page, beside
 * the map, with the eleven road steps in order; a step that is done, under way or not yet links its source (a tender
 * step may list its tenders instead), an unknown step says "Not known", at most one step is "Next"; a corridor's
 * steps count its packages.
 */
const ROAD_STEPS = ['announced', 'dpr', 'sanction', 'land', 'clearances', 'tenders', 'awarded', 'works', 'progress', 'opened', 'completion_certificate'];
async function trackerChecks(T, kind) {
  const pg = T.pg;
  const read = () =>
    ev(pg, () => {
      const secs = [...document.querySelectorAll('main [data-slot="where-it-stands"]')];
      const sec = secs[0];
      return {
        n: secs.length,
        old: document.querySelectorAll('main .f-steps, main .f-tally').length,
        // beside the map: the frame's map row, or the living-map layout's text column next to the held map (wave 2)
        inSplit: !!sec?.closest('.f-split-map, .w2-live'),
        h2: sec?.querySelector('h2')?.textContent.trim() ?? null,
        count: sec?.querySelector('.f-stands-count')?.textContent.replace(/\s+/g, ' ').trim() ?? null,
        steps: [...(sec?.querySelectorAll('ol > li') ?? [])].map((li) => ({
          state: li.dataset.state,
          basis: li.dataset.basis,
          next: li.dataset.next === 'true',
          badge: li.dataset.badge ?? null,
          text: (li.querySelector(':scope > div') ?? li).innerText.replace(/\s+/g, ' ').trim(), // without the marker glyph
          links: [...li.querySelectorAll('a[href]')].map((a) => a.getAttribute('href')),
          list: !!li.querySelector('details'),
          term: !!li.querySelector('button.term'),
        })),
        // steps with no row of their own, named once under the list ("Done, date not published: …", "Not known: …")
        folded: Object.fromEntries([...(sec?.querySelectorAll('[data-slot="ms-folded"] [data-fold]') ?? [])].map((e) => [e.dataset.fold, e.textContent.replace(/\s+/g, ' ').trim()])),
      };
    });
  let d = null;
  await step(T, 'one milestones tracker beside the map', async () => {
    d = await read();
    must(d.n === 1, `${d.n} trackers on the page`);
    must(d.old === 0, 'the old step list / status tally is still on the page');
    must(d.inSplit, 'the tracker is not in the map row');
    must(d.h2 === EN.ms.title, `heading "${d.h2}"`);
    return d.h2;
  });
  if (!d?.steps?.length) return;
  await step(T, 'tracker gives all eleven road steps in order: a row each, or named once in the folded line', async () => {
    const labels = ROAD_STEPS.map((k) => EN.ms.road?.step?.[k] ?? EN.ms.step[k]);
    const foldText = Object.values(d.folded).join(' | ');
    const rowAt = labels.map((l) => d.steps.findIndex((s) => s.text.startsWith(l)));
    const missing = labels.filter((l, i) => rowAt[i] < 0 && !foldText.includes(l));
    must(!missing.length, `steps neither listed nor folded: ${missing.join(', ')}`);
    must(d.steps.length + labels.filter((l, i) => rowAt[i] < 0).length === ROAD_STEPS.length, `${d.steps.length} rows + folded != ${ROAD_STEPS.length}`);
    const order = rowAt.filter((i) => i >= 0);
    must(order.every((x, i) => !i || x > order[i - 1]), 'listed steps are out of order');
    if (d.folded.unknown) must(d.folded.unknown.startsWith(EN.ms.folded_unknown.split('{')[0].trim()), `folded line "${d.folded.unknown.slice(0, 40)}"`);
    if (d.folded.implied) must(d.folded.implied.startsWith(EN.ms.folded_implied.split('{')[0].trim()), `folded line "${d.folded.implied.slice(0, 40)}"`);
    must(d.steps.filter((s) => s.next).length <= 1, 'more than one step marked next');
    // "Now" sits on a step under way, "Next" on one that has not happened; never on a step nobody knows about
    const badged = d.steps.filter((s) => s.badge);
    must(badged.length <= 1, `${badged.length} steps carry a Now / Next badge`);
    for (const s of badged) must(s.state !== 'unknown' && (s.badge === 'now' ? s.state === 'partial' : s.state === 'not_yet'), `"${s.badge}" badge on a step that is ${s.state}: "${s.text.slice(0, 50)}"`);
    const by = (st) => d.steps.filter((s) => s.state === st).length;
    return `${d.steps.length} rows (${by('done')} done, ${by('partial')} under way, ${by('not_yet')} not yet, ${by('unknown')} not known)${Object.keys(d.folded).length ? '; folded: ' + Object.keys(d.folded).join(', ') : ''}`;
  });
  await step(T, 'every listed step links its source; no step without evidence or date gets a row', async () => {
    for (const s of d.steps) {
      if (s.state === 'unknown') must(s.text.includes(EN.ms.state.unknown) && !s.links.length, `unknown step is not plain: "${s.text.slice(0, 70)}"`);
      else must(s.links.some((h) => /^https?:/.test(h)) || s.list, `no source on "${s.text.slice(0, 70)}"`);
      if (s.state !== 'done') must(s.text.includes(EN.ms.state[s.state]), `state word missing on "${s.text.slice(0, 70)}"`);
      if (s.basis === 'implied') must(s.list, `implied step with no list has a row of its own: "${s.text.slice(0, 70)}"`);
    }
    return `${d.steps.filter((s) => s.links.length).length} steps with a source link`;
  });
  if (kind === 'corridor')
    await step(T, 'corridor tracker counts packages and keeps the status count', async () => {
      const counted = d.steps.filter((s) => s.state !== 'unknown');
      const withCount = counted.filter((s) => /\b(?:\d+ of \d+|all \d+|none of \d+) packages\b/.test(s.text));
      must(counted.length && withCount.length >= counted.length - 3, `${withCount.length} of ${counted.length} known steps give a package count`);
      must(d.steps.every((s) => s.basis !== 'implied'), 'a roll-up step is marked implied');
      must(d.count && d.count.length > EN.corridor.rollup_title.length + 2, 'the status count line is missing');
      return `${withCount.length} steps counted; ${d.count.slice(0, 90)}`;
    });
}

async function auditDetail(vp, kind, path, label) {
  const ctx = await newCtx(vp);
  const T = {page: label, vp, path};
  T.pg = await open(ctx, path);
  const pg = T.pg;
  await step(T, 'page loads with a heading', async () => {
    const h1 = await ev(pg, () => document.querySelector('h1')?.textContent.trim());
    must(h1, 'no h1');
    return h1.slice(0, 80);
  });
  const ok = await step(T, kind === 'project' ? 'map renders and draws the route' : 'map renders and draws this page\'s lines', async () => {
    await mapReady(pg);
    if (kind === 'project') {
      must(await waitFor(pg, () => window.__audit.zoom() > 5.5, null, 9000), `map never flew to the route (zoom ${(await zoomOf(pg))?.toFixed(2)})`);
      await idle(pg);
      const n = await ev(pg, () => window.__audit.count('selected'));
      must(n > 0, 'route not drawn');
      return `zoom ${(await zoomOf(pg)).toFixed(1)}, route drawn`;
    }
    await sleep(2500);
    await idle(pg);
    const n = await ev(pg, () => window.__audit.count('overlay'));
    must(n > 0, 'no overlay lines drawn');
    return `${n} line features, zoom ${(await zoomOf(pg)).toFixed(1)}`;
  });
  if (ok) {
    await showMap(pg);
    if (kind === 'project') {
      await step(T, 'tap a neighbouring highway opens its card', async () => {
        await ev(pg, () => window.__audit.jump(window.__audit.map().getCenter().toArray(), Math.max(6, window.__audit.zoom() - 1.5)));
        await idle(pg);
        return lineCard(T, 'highway', 'button', (tgt, card) => must(card.h3, 'card has no title'));
      });
    } else await overlayCard(T);
    await step(T, 'zoom buttons and "show the whole route" button', async () => {
      const fit = pg.locator('.map-tools .map-tool').nth(2);
      const lab = await fit.getAttribute('aria-label');
      await press(T, fit);
      await sleep(2300);
      await idle(pg);
      const zf = await zoomOf(pg);
      const zout = pg.locator(`.map-tools button[aria-label="${EN.map.zoom_out}"]`);
      await press(T, zout);
      must(await waitFor(pg, (z) => window.__audit.zoom() < z - 0.5, zf, 3000), 'zoom out did nothing');
      await idle(pg);
      await press(T, zout);
      await sleep(500);
      await idle(pg);
      const zo = await zoomOf(pg);
      await press(T, fit);
      if (!(await waitFor(pg, (z) => Math.abs(window.__audit.zoom() - z) < 0.3, zf, 6000))) throw new Fail(`"${lab}" did not refit (zoom ${(await zoomOf(pg)).toFixed(2)}, fitted ${zf.toFixed(2)})`);
      return `"${lab}": ${zf.toFixed(1)} -> ${zo.toFixed(1)} -> ${(await zoomOf(pg)).toFixed(1)}`;
    });
    if (kind === 'metro')
      await step(T, 'station names show on the line map', async () => {
        await idle(pg);
        await sleep(600);
        const names = await ev(pg, () => window.__audit.stationLabels());
        must(names.length >= 2, `${names.length} station names at zoom ${(await zoomOf(pg)).toFixed(1)}`);
        return `${names.length} names at zoom ${(await zoomOf(pg)).toFixed(1)}, e.g. ${names.slice(0, 4).join(', ')}`;
      });
    if (kind === 'metro')
      await step(T, 'zooming in names most stations', async () => {
        const zin = pg.locator(`.map-tools button[aria-label="${EN.map.zoom_in}"]`);
        for (let i = 0; i < 4 && (await zoomOf(pg)) < 11; i++) {
          await press(T, zin);
          await sleep(450);
          await idle(pg);
        }
        await sleep(600);
        const dots = await ev(pg, () => window.__audit.count('ovstations'));
        const names = await ev(pg, () => window.__audit.stationLabels());
        must(dots > 0, 'no station dots in view');
        must(names.length >= Math.max(3, Math.ceil(dots / 3)), `zoom ${(await zoomOf(pg)).toFixed(1)}: ${names.length} names for ${dots} station dots in view`);
        return `zoom ${(await zoomOf(pg)).toFixed(1)}: ${names.length} names / ${dots} dots`;
      });
  }
  if (kind === 'project' || kind === 'corridor') await trackerChecks(T, kind);
  if (kind === 'project')
    await step(T, 'the builder is named near the top when the record names one', async () => {
      const f = join(APP, '.data', 'projects', path.split('/')[2] + '.json');
      const want = existsSync(f) ? JSON.parse(readFileSync(f, 'utf8')).builder?.name ?? null : null;
      const got = await ev(pg, () => document.querySelector('[data-slot="builder"]')?.innerText ?? null);
      if (!want) {
        must(!got, `the record names no builder, the page shows "${got}"`);
        return 'no builder on record';
      }
      must(got && got.includes(want), `the record's builder is "${want}", the page shows ${got ? `"${got}"` : 'no builder line'}`);
      must(await ev(pg, () => !!document.querySelector('[data-slot="builder"] a[href]')), 'the builder line has no source link');
      return want;
    });
  if (kind === 'corridor')
    await step(T, 'packages: done ones are folded, the rest listed first; one sentence says how much is open', async () => {
      const r = await ev(pg, () => {
        const shown = (e) => e.getClientRects().length > 0;
        const rows = [...document.querySelectorAll('main .f-rows li')];
        return {open: document.querySelector('[data-slot="openness"]')?.innerText ?? null, filter: document.querySelector('[data-slot="package-filter"]')?.dataset.filter ?? null, rows: rows.length, shown: rows.filter(shown).length, doneShown: rows.filter((e) => e.classList.contains('pk-done') && shown(e)).length, done: rows.filter((e) => e.classList.contains('pk-done')).length};
      });
      must(r.open, 'no sentence on whether the road is open end to end');
      if (r.filter === null) return `${r.open.slice(0, 80)}; no filter (nothing to fold)`;
      must(r.doneShown === 0, `${r.doneShown} done packages are listed before "Show done packages" is pressed`);
      must(r.shown > 0 && r.rows === r.shown + r.done, `${r.rows} rows in the page, ${r.shown} shown + ${r.done} done`);
      await press(T, pg.locator('[data-slot="show-done"]').first());
      const all = await ev(pg, () => [...document.querySelectorAll('main .f-rows li')].filter((e) => e.getClientRects().length > 0).length);
      must(all === r.rows, `"Show done packages" shows ${all} of ${r.rows} rows`);
      return `${r.shown} of ${r.rows} listed first; ${r.open.slice(0, 70)}`;
    });
  await ev(pg, () => window.scrollTo(0, 0));
  await followAndTellUs(T, ctx, {panel: kind === 'project' && vp === 'desktop' && path === '/p/' + PROJECTS[0] + '/'});
  if (await pg.locator('details.details summary').count())
    await step(T, 'details panel opens and loads', async () => {
      const s = pg.locator('details.details summary').first();
      await press(T, s);
      must(await waitFor(pg, () => {
        const d = document.querySelector('details.details');
        return d.open && (d.innerText || '').replace(/\s+/g, ' ').length > (d.querySelector('summary')?.innerText.length ?? 0) + 20;
      }, null, 8000), 'opened empty');
      await press(T, s);
    });
  await anchorsCheck(T, 'main');
  await commonChecks(T, ctx, {sections: true});
  await ctx.close();
}

// ------------------------------------------------------------------------------------------------ list pages
/** the count line plus the first rows: changes whenever a filter, sort or search changes the list */
function listSig(pg, itemSel, countSel) {
  return ev(pg, ({i, c}) => (document.querySelector(c)?.textContent.trim() ?? '') + '|' + [...document.querySelectorAll(i)].slice(0, 8).map((e) => e.textContent.replace(/\s+/g, ' ').trim().slice(0, 60)).join('|'), {i: itemSel, c: countSel});
}
/** wait until the list stops changing (filters may fetch a state's rows first) */
async function stableSig(pg, itemSel, countSel, ms = 6000) {
  let prev = await listSig(pg, itemSel, countSel);
  const end = Date.now() + ms;
  for (;;) {
    await sleep(350);
    const cur = await listSig(pg, itemSel, countSel);
    const busy = await ev(pg, () => !!document.querySelector('[aria-busy="true"], .tenders [role="status"]'));
    if (cur === prev && !busy) return cur;
    if (Date.now() > end) return cur;
    prev = cur;
  }
}
async function selectChanges(T, selectSel, itemSel, countSel) {
  const pg = T.pg;
  const sel = pg.locator(selectSel);
  const opts = (await sel.locator('option').evaluateAll((os) => os.map((o) => ({v: o.value, t: o.textContent.trim()})))).slice(0, 8);
  const start = await sel.inputValue();
  const base = await stableSig(pg, itemSel, countSel);
  const same = [];
  for (const o of opts) {
    if (o.v === start) continue;
    await sel.selectOption(o.v);
    if ((await stableSig(pg, itemSel, countSel)) === base) same.push(o.t);
  }
  await sel.selectOption(start);
  const back = await stableSig(pg, itemSel, countSel);
  must(back === base, 'list did not return to the start after resetting');
  must(same.length < opts.length - 1 || opts.length < 2, `no option changed the list (${opts.map((o) => o.t).join(', ')})`);
  return {opts: opts.length, same};
}
/** every control of a tender list: search box, sort chips, selects, checkboxes, "Show more" */
async function listControls(T, scope) {
  const pg = T.pg;
  // the count sits in the shared list bar (.f-bar-count) on /tenders/, above the rows (.tn-count) on a state page
  const items = `${scope} .tn-list > li`, count = `${scope} .f-bar-count > span, ${scope} .tn-count`;
  const FILTERS = `${scope} .tn-filters select, ${scope} .f-bar-filters > select`;
  const CHECKS = `${scope} .tn-filters input[type="checkbox"], ${scope} .f-bar input[type="checkbox"]`;
  await ev(pg, () => document.querySelector('.tenders')?.scrollIntoView());
  await waitFor(pg, (i) => document.querySelectorAll(i).length > 0, items, 10000);
  const input = pg.locator(`${scope} input[type="search"]`).first();
  if (await input.count())
    await step(T, 'search box filters the list', async () => {
      const base = await stableSig(pg, items, count);
      // a word from the first row that some other row lacks, so the search has something to drop
      const word = await ev(pg, (i) => {
        const rows = [...document.querySelectorAll(i)].map((li) => li.textContent.toLowerCase());
        const ws = (rows[0] ?? '').match(/[a-z]{5,}/g) ?? [];
        return ws.find((w) => rows.some((r) => !r.includes(w))) ?? ws[0] ?? 'bridge';
      }, items);
      await input.fill(word);
      const got = await stableSig(pg, items, count);
      must(got !== base, `typing "${word}" did not change the list`);
      const miss = await ev(pg, ({i, w}) => [...document.querySelectorAll(i)].filter((li) => !li.textContent.toLowerCase().includes(w.toLowerCase())).length, {i: items, w: word});
      await input.fill('');
      const after = await stableSig(pg, items, count);
      must(after !== got, 'clearing the box left the search applied');
      return `"${word}": ${miss} shown rows without the word (other fields may match)${after !== base ? '; after clearing, the list differs from the first view' : ''}`;
    });
  const chips = await pg.locator(`${scope} [role="group"] button[aria-pressed]`).count();
  if (chips > 1)
    await step(T, 'sort chips change the order', async () => {
      const loc = pg.locator(`${scope} [role="group"] button[aria-pressed]`);
      const first = await ev(pg, (s) => [...document.querySelectorAll(`${s} [role="group"] button[aria-pressed]`)].findIndex((b) => b.getAttribute('aria-pressed') === 'true'), scope);
      let prev = await stableSig(pg, items, count);
      const same = [];
      for (let i = 0; i < chips; i++) {
        if (i === first) continue;
        const lab = (await loc.nth(i).innerText()).trim();
        await press(T, loc.nth(i));
        must((await loc.nth(i).getAttribute('aria-pressed')) === 'true', `"${lab}" not pressed`);
        const cur = await stableSig(pg, items, count);
        if (cur === prev) same.push(lab);
        prev = cur;
      }
      if (first >= 0) await press(T, loc.nth(first));
      must(!same.length, `order unchanged after: ${same.join(', ')}`);
      return `${chips} sorts`;
    });
  // the sort is a select in the shared list bar (it was a row of chips before the page frame)
  if (await pg.locator(`${scope} .f-bar-sort select`).count())
    await step(T, 'sort select changes the order', async () => {
      await pg.locator(`${scope} .f-bar-sort select`).first().evaluate((e) => e.setAttribute('data-audit-sel', 'sort'));
      const r = await selectChanges(T, `${scope} select[data-audit-sel="sort"]`, items, count);
      must(!r.same.length, `order unchanged after: ${r.same.join(', ')}`);
      return `${r.opts} sorts`;
    }, 90000);
  const sels = await pg.locator(FILTERS).count();
  for (let i = 0; i < sels; i++) {
    const lab = (await pg.locator(FILTERS).nth(i).getAttribute('aria-label')) ?? `select ${i + 1}`;
    await step(T, `"${lab}" changes the list`, async () => {
      await pg.locator(FILTERS).nth(i).evaluate((e, i) => e.setAttribute('data-audit-sel', String(i)), i);
      const r = await selectChanges(T, `${scope} select[data-audit-sel="${i}"]`, items, count);
      return `${r.opts} options tried${r.same.length ? '; no change for: ' + r.same.join(', ') : ''}`;
    }, 90000);
  }
  if (await pg.locator(CHECKS).count())
    await step(T, '"deadline pushed back only" keeps those tenders', async () => {
      const cb = pg.locator(CHECKS).first();
      const base = await stableSig(pg, items, count);
      await press(T, cb);
      await stableSig(pg, items, count);
      const r = await ev(pg, (i) => ({n: document.querySelectorAll(i).length, ext: [...document.querySelectorAll(i)].filter((li) => li.dataset.ext === 'true').length}), items);
      await press(T, cb);
      must(r.n === r.ext, `${r.n - r.ext} of ${r.n} shown rows were never pushed back`);
      must((await stableSig(pg, items, count)) === base, 'unticking did not restore the list');
      return `${r.n} rows, all pushed back`;
    });
  if (await pg.locator(`${scope} .more-btn`).count())
    await step(T, '"Show more" adds rows', async () => {
      const n0 = await pg.locator(items).count();
      await press(T, pg.locator(`${scope} .more-btn`).first());
      must(await waitFor(pg, ({i, n}) => document.querySelectorAll(i).length > n, {i: items, n: n0}, 4000), 'no rows added');
      return `${n0} -> ${await pg.locator(items).count()}`;
    });
}
const innerHeightOf = (T) => VP[T.vp].viewport.height;
async function auditTenders(vp) {
  const ctx = await newCtx(vp);
  const T = {page: 'tenders', vp, path: '/tenders/'};
  T.pg = await open(ctx, '/tenders/');
  const pg = T.pg;
  let state = null;
  await step(T, 'tenders index loads with a list and state links', async () => {
    must(await ev(pg, () => document.querySelector('h1')?.textContent.trim()), 'no h1');
    const links = await ev(pg, () => [...document.querySelectorAll('main a[href^="/tenders/"]')].map((a) => a.getAttribute('href')).filter((h) => h !== '/tenders/'));
    must(links.length, 'no state links');
    state = links[0];
    await ev(pg, () => document.querySelector('.tenders, .tn-list')?.scrollIntoView());
    must(await waitFor(pg, () => document.querySelectorAll('main .tn-list > li, main .city-grid li, main table tr').length > 0, null, 15000), 'no tenders listed');
    return `${links.length} state links; ${await ev(pg, () => document.querySelector('main .f-bar-count > span, main .tn-count')?.textContent.trim() ?? '')}`;
  });
  if (await pg.locator('main .tn-list').count()) await listControls(T, 'main');
  if (await pg.locator('main details.ev-fold').count())
    await step(T, 'folded list opens and closes', async () => {
      const d = pg.locator('main details.ev-fold').first();
      await press(T, d.locator('summary'));
      must(await d.evaluate((e) => e.open && (e.innerText || '').length > 40), 'did not open with content');
      await press(T, d.locator('summary'));
      must(!(await d.evaluate((e) => e.open)), 'did not close');
    });
  await commonChecks(T, ctx);
  await pg.close();
  if (!state) return ctx.close();

  const S = {page: 'tenders-state', vp, path: state};
  S.pg = await open(ctx, state);
  const sp = S.pg;
  const DSEL = '.f-state-tenders .f-bar select[aria-label="' + EN.tenders.district_label + '"]';
  const loaded = await step(S, 'state tender list loads', async () => {
    let picked = '';
    if (!(await waitFor(sp, () => document.querySelectorAll('.tn-list > li').length > 0, null, 8000))) {
      // the biggest states are split by district: nothing is listed until a district is picked
      const sel = sp.locator(DSEL);
      if (await sel.count()) {
        const opt = await sel.evaluate((e) => [...e.options].find((o) => o.value)?.value ?? null);
        must(opt, 'the district list has no district');
        await sel.selectOption(opt);
        picked = opt;
      }
      must(await waitFor(sp, () => document.querySelectorAll('.tn-list > li').length > 0, null, 15000), 'no tenders listed' + (picked ? ` after picking "${picked}"` : ''));
    }
    return `${state}${picked ? ` (split by district; picked "${picked}")` : ''}: ${await sp.locator('.tn-count').first().innerText()}`;
  });
  // before any chip is pressed: the counts the page states about itself agree (on the first state and on the
  // biggest one that is split by district, where the "pick a district" line also states a count)
  const dirStates = JSON.parse(readFileSync(join(EXPORT, 'd', 'tenders.json'), 'utf8')).states ?? [];
  const biggest = dirStates.filter((x) => x.sp).sort((a, b) => b.c - a.c)[0];
  for (const path of [...new Set([state.replace(/\?.*$/, ''), ...(biggest ? [`/tenders/${biggest.s}/`] : [])])]) {
    const C = {page: 'tenders-state', vp, path};
    C.pg = await open(ctx, path);
    await tenderStateCountCheck(C);
    await C.pg.close();
  }
  if (loaded) {
    if ((await sp.locator(DSEL + ' option').count()) > 2)
      await step(S, 'the district list filters the tenders, and its count is the list\'s count', async () => {
        const items = 'main .tn-list > li', count = 'main .tn-count';
        const sel = sp.locator(DSEL);
        const before = await stableSig(sp, items, count);
        const cur = await sel.inputValue();
        const opts = await sel.evaluate((e) => [...e.options].filter((o) => o.value).map((o) => ({v: o.value, text: o.textContent})));
        const o = opts.find((x) => x.v !== cur);
        await sel.selectOption(o.v);
        must(/[?&]d=/.test(sp.url()), `URL has no ?d= (${sp.url()})`);
        const after = await stableSig(sp, items, count, 12000);
        must(after !== before, 'list unchanged');
        // "Lucknow · 127 open" in the list of districts and "Showing 20 of 127 open tenders" over the rows: one number
        const line = (await sp.locator(count).first().innerText()).trim();
        const said = firstInt(o.text.split('·')[1]), listed = firstInt(/of\s+([\d,]+)/.exec(line)?.[1] ?? line);
        must(said === listed, `the district list says "${o.text.trim()}", the rows say "${line}"`);
        // the results start right under the bar, on screen without scrolling past anything
        const gap = await ev(sp, (q) => Math.round(document.querySelector('[data-slot="tenders-results"]').getBoundingClientRect().top - document.querySelector(q).getBoundingClientRect().bottom), DSEL);
        must(gap >= 0 && gap < 120, `the results heading is ${gap}px below the district list`);
        const inView = await ev(sp, () => { const r = document.querySelector('[data-slot="tenders-results"]').getBoundingClientRect(); return r.top >= 0 && r.bottom <= innerHeight * 0.6; });
        must(inView, 'after picking a district the results are not in the upper part of the screen');
        await sel.selectOption(cur);
        must((await stableSig(sp, items, count, 12000)) === before, 'going back did not restore the list');
        return `"${o.text.trim()}" = "${line}"; results ${gap}px under the bar`;
      });
    await listControls(S, 'main');
  }
  await commonChecks(S, ctx);
  await ctx.close();
}
const firstInt = (s) => {
  const m = /\d[\d,]*/.exec(s ?? '');
  return m ? Number(m[0].replace(/,/g, '')) : null;
};
/** The headline count of a list page ("106 lines in 25 cities") equals the list's own count before any filter is set:
 * the rows listed plus the rows the count line says it leaves out ("93 lines · 13 more with no published status"). */
async function headlineCountCheck(T, count) {
  await step(T, 'headline count equals the list count', async () => {
    const pg = T.pg;
    must(await waitFor(pg, (c) => /\d/.test(document.querySelector(c)?.textContent ?? ''), count, 15000), 'the list shows no count');
    // index pages whose tiles carry the counts have no answer line: then there is no headline count to disagree
    if (!(await pg.locator('.f-answer').count())) return 'no headline count (the key-fact tiles carry the numbers)';
    const got = await ev(pg, (c) => ({head: document.querySelector('.f-answer span span span')?.textContent ?? document.querySelector('.f-answer')?.textContent ?? '', list: document.querySelector(c)?.textContent ?? ''}), count);
    const head = firstInt(got.head);
    const [listed, hidden = ''] = got.list.split('·');
    const n = firstInt(listed), h = firstInt(hidden) ?? 0;
    must(head !== null && n !== null, `no number in "${got.head}" / "${got.list}"`);
    must(head === n + h, `headline says ${head} ("${got.head.trim()}"), the list says ${n}${h ? ` + ${h} left out` : ''} ("${got.list.trim()}")`);
    return `${head} = ${n}${h ? ` listed + ${h} left out` : ''}`;
  });
}
/** A state's tenders page: "N live tenders" on top = the district list's counts added up = the "pick a district" line. */
async function tenderStateCountCheck(S) {
  await step(S, 'headline live count equals the district counts', async () => {
    const pg = S.pg;
    const sel = '.f-state-tenders .f-bar select[aria-label="' + EN.tenders.district_label + '"]';
    must(await waitFor(pg, (q) => document.querySelectorAll(q + ' option').length > 1, sel, 15000), 'no district list');
    const got = await ev(pg, (q) => ({
      head: document.querySelector('.f-answer span span span')?.textContent ?? '',
      opts: [...document.querySelectorAll(q + ' option')].filter((o) => o.value).map((e) => e.textContent),
      pick: [...document.querySelectorAll('.f-state-tenders p.sub')].map((e) => e.textContent).find((x) => /\d/.test(x)) ?? null,
    }), sel);
    const head = firstInt(got.head);
    const sum = got.opts.reduce((a, x) => a + (firstInt(x.split('·').pop()) ?? 0), 0);
    must(head !== null, `no number in the headline "${got.head}"`);
    must(sum === head, `headline says ${head} live ("${got.head.trim()}"), the ${got.opts.length} districts add up to ${sum}`);
    must(!got.opts.some((x) => firstInt(x.split('·').pop()) === 0), 'a district with 0 open tenders is listed');
    const odd = got.opts.filter((x) => !x.startsWith(EN.tenders.district_unknown)).find((x) => /^\s*District\s/.test(x));
    must(!odd, `a district name starts with "District": ${odd}`);
    if (got.pick !== null) must(firstInt(got.pick.replace(/^\D*?(?=\d)/, '')) === head, `headline says ${head} live, the line under the bar says "${got.pick.trim()}"`);
    return `${head} live = ${got.opts.length} districts${got.pick !== null ? ' = the "pick a district" line' : ''}`;
  });
}
/** index pages with filter selects (rail, metro): every select changes the list */
async function auditIndex(vp, path, label, {items = 'main .f-rows li .f-row-name', count = 'main .f-bar-count > span', ready = null} = {}) {
  const ctx = await newCtx(vp);
  const T = {page: label, vp, path};
  T.pg = await open(ctx, path);
  const pg = T.pg;
  await step(T, 'page loads with a heading', async () => {
    const h1 = await ev(pg, () => document.querySelector('h1')?.textContent.trim());
    must(h1, 'no h1');
    return h1.slice(0, 80);
  });
  if (ready) {
    await ev(pg, () => (document.querySelector('main .f-bar, main .tn-filters') || document.querySelector('main ol, main ul'))?.scrollIntoView());
    await step(T, 'list loads', async () => must(await waitFor(pg, (r) => !!document.querySelector(r), ready, 15000), `${ready} never appeared`));
  }
  await headlineCountCheck(T, count);
  // the shared list bar's search box (rail and metro indexes)
  if (await pg.locator('main .f-bar input[type="search"]').count())
    await step(T, 'search box filters the list', async () => {
      const input = pg.locator('main .f-bar input[type="search"]').first();
      const base = await stableSig(pg, items, count);
      const word = await ev(pg, (i) => {
        const rows = [...document.querySelectorAll(i)].map((e) => e.textContent.toLowerCase());
        const ws = (rows[0] ?? '').match(/[a-z]{5,}/g) ?? [];
        return ws.find((w) => rows.some((r) => !r.includes(w))) ?? ws[0] ?? 'line';
      }, items);
      await input.fill(word);
      const got = await stableSig(pg, items, count);
      must(got !== base, `typing "${word}" did not change the list`);
      const n = await pg.locator(items).count();
      must(n > 0, `typing "${word}" (a word from the first row) left no rows`);
      await input.fill('');
      must((await stableSig(pg, items, count)) === base, 'clearing the box did not restore the list');
      return `"${word}": ${n} rows`;
    });
  const selects = await pg.locator('main select').count();
  for (let i = 0; i < selects; i++) {
    const lab = (await pg.locator('main select').nth(i).getAttribute('aria-label')) ?? `select ${i + 1}`;
    await step(T, `"${lab}" changes the list`, async () => {
      await pg.locator('main select').nth(i).evaluate((e, i) => e.setAttribute('data-audit-sel', String(i)), i);
      const r = await selectChanges(T, `main select[data-audit-sel="${i}"]`, items, count);
      return `${r.opts} options${r.same.length ? '; no change for: ' + r.same.join(', ') : ''}`;
    });
  }
  if (await pg.locator('main .more-btn').count())
    await step(T, '"Show more" adds rows', async () => {
      const n0 = await pg.locator('main .f-rows li').count();
      await press(T, pg.locator('main .more-btn').first());
      must(await waitFor(pg, (n) => document.querySelectorAll('main .f-rows li').length > n, n0, 3000), 'no rows added');
    });
  await commonChecks(T, ctx);
  await ctx.close();
}
async function auditPlain(vp, path, label) {
  const ctx = await newCtx(vp);
  const T = {page: label, vp, path};
  T.pg = await open(ctx, path);
  await step(T, 'page loads with a heading', async () => {
    const h1 = await ev(T.pg, () => document.querySelector('h1')?.textContent.trim());
    must(h1, 'no h1');
    return h1.slice(0, 80);
  });
  if (await T.pg.locator('.map-wrap').count()) await step(T, 'map renders', () => mapReady(T.pg));
  await commonChecks(T, ctx);
  await ctx.close();
}

/** A bad address: the real "not found" page, with the search box and the four lists. */
async function auditNotFound(vp) {
  const ctx = await newCtx(vp);
  for (const path of ['/this-page-does-not-exist/', '/p/does-not-exist/']) {
    const T = {page: 'not found', vp, path};
    T.pg = await open(ctx, path);
    await step(T, '"We couldn\'t find that page", with search and the lists', async () => {
      const got = await ev(T.pg, () => ({h1: [...document.querySelectorAll('h1')].map((h) => h.textContent.trim()), search: !!document.querySelector('main input[type="search"]'), links: [...document.querySelectorAll('main a')].map((a) => a.getAttribute('href')), text: document.body.innerText}));
      must(got.h1.length === 1 && got.h1[0] === EN.notfound.title, `h1 is ${JSON.stringify(got.h1)}`);
      must(!/not (included )?in this preview/i.test(got.text), 'the page still says "not in this preview"');
      must(got.search, 'no search box');
      for (const h of ['/highways/', '/metro/', '/rail/', '/tenders/']) must(got.links.includes(h), `no link to ${h}`);
      return got.h1[0];
    });
    if (vp === 'phone') await hscrollCheck(T);
    await T.pg.close();
  }
  await ctx.close();
}
/** Tablet (820 px): no page scrolls sideways. */
async function auditTablet() {
  const ctx = await newCtx('tablet');
  for (const path of ['/', '/rail/', '/metro/', '/tenders/', '/highways/', '/about/', `/p/${PROJECTS[0]}/`, `/c/${CORRIDOR}/`, `/m/${METRO_LINE}/`, `/r/${RAILS[0]}/`, `/metro/${METRO_CITY}/`]) {
    const T = {page: 'tablet 820px', vp: 'tablet', path};
    T.pg = await open(ctx, path);
    await sleep(1200);
    await step(T, `no horizontal scroll at 820 px: ${path}`, async () => {
      const r = await ev(T.pg, () => window.__audit.hscroll());
      must(r.sx === 0 && r.sw <= r.W + 1, `page scrolls sideways (scrollWidth ${r.sw} > ${r.W}); widest: ${r.off.join(', ') || 'n/a'}`);
    });
    await T.pg.close();
  }
  await ctx.close();
}
/** Home, as a page of words and numbers: no counter waits at "0", the map filters are all in view and clear of the
 * map buttons, the two "being built" counts say what each covers, and on phones the map lets go after the key. */
async function auditHomeLayout(vp) {
  const ctx = await newCtx(vp);
  const T = {page: 'home layout', vp, path: '/'};
  T.pg = await open(ctx, '/');
  const pg = T.pg;
  await step(T, 'status counters show their number before they are scrolled to', async () => {
    await sleep(800);
    const bad = await ev(pg, () => [...document.querySelectorAll('[data-count]:not([data-hero])')].filter((e) => e.textContent !== e.dataset.label).map((e) => `${e.textContent} (should be ${e.dataset.label})`));
    must(!bad.length, `${bad.length} counters not at their value: ${bad.slice(0, 4).join(', ')}`);
  });
  // wide screens: every chip in view at once; phones (≤ 720 px, shell.md): one row that scrolls sideways, each chip
  // 44 px tall and wholly in view once it is focused, the row clear of the map buttons
  await step(T, vp === 'phone' ? 'the map filter chips are one sideways row: 44 px chips, each in view when focused, clear of the map buttons' : 'every map filter chip is in view, clear of the map buttons', async () => {
    must(await waitFor(pg, () => document.querySelectorAll('.mf-chip').length >= 3 && !!document.querySelector('.map-tools'), null, 30000), 'no filter chips');
    const r = await ev(pg, async (phone) => {
      const stage = document.querySelector('.stage').getBoundingClientRect();
      const row = document.querySelector('.map-filters');
      const tools = [...document.querySelectorAll('.map-tools .map-tool')].map((e) => e.getBoundingClientRect());
      const hits = (b) => tools.some((t) => b.left < t.right && b.right > t.left && b.top < t.bottom && b.bottom > t.top);
      const bad = [];
      const chips = [...document.querySelectorAll('.mf-chip')];
      if (phone) {
        if (new Set(chips.map((c) => Math.round(c.getBoundingClientRect().top))).size > 1) bad.push('the chips wrap');
        if (getComputedStyle(row).overflowX !== 'auto') bad.push('the row does not scroll');
        const rb = row.getBoundingClientRect();
        if (hits({left: rb.left, right: rb.right - 6, top: rb.top + 6, bottom: rb.bottom - 10})) bad.push('the row runs under a map button');
      }
      for (const c of chips) {
        if (phone) {
          c.focus();
          await new Promise((res) => setTimeout(res, 250));
          if (c.getBoundingClientRect().height < 43.5) bad.push(c.dataset.cat + ' is under 44 px');
        }
        const b = c.getBoundingClientRect();
        const box = phone ? row.getBoundingClientRect() : stage;
        if (b.left < box.left - 1 || b.right > box.right + 1) bad.push(c.dataset.cat + ' is cut off');
        if (hits(b)) bad.push(c.dataset.cat + ' is under a map button');
      }
      document.activeElement?.blur();
      row.scrollLeft = 0;
      return {n: chips.length, bad};
    }, vp === 'phone');
    must(!r.bad.length, r.bad.join('; '));
    return `${r.n} chips`;
  });
  await step(T, 'the colour key says how its counts differ from the headline', async () => {
    const r = await ev(pg, () => ({basis: document.querySelector('[data-slot="count-basis"]')?.textContent ?? null, head: [...document.querySelectorAll('#hero-h [data-count], .lm-hl [data-count]')].map((e) => Number(e.dataset.count)), rows: [...document.querySelectorAll('.key-row')].slice(0, 2).map((e) => Number(e.querySelector('.count').textContent.replace(/,/g, '')))}));
    if (r.rows[0] + r.rows[1] === r.head[1]) return 'the two counts agree';
    must(r.basis, `headline ${r.head.join(' of ')}, key ${r.rows.join(' + ')}, and nothing says why they differ`);
    const nums = (r.basis.match(/\d[\d,]*/g) ?? []).map((x) => Number(x.replace(/,/g, '')));
    must(nums[0] === r.rows[0] && nums[1] === r.rows[1] && nums[2] === r.head[0] && nums[3] === r.head[1] && nums[4] === r.rows[0] - r.head[0] && nums[4] + nums[5] === r.rows[0] + r.rows[1] - r.head[1], `the caption's numbers do not add up: "${r.basis}"`);
    return r.basis.slice(0, 90);
  });
  if (vp === 'phone')
    // the shell (shell.md): the map keeps its band and the sheet rises over it, covering it as the reader goes on
    await step(T, 'the sheet covers the map once the reader is into the story', async () => {
      const r = await ev(pg, async () => {
        const story = document.querySelector('.story');
        window.scrollTo(0, story.getBoundingClientRect().top + scrollY + 600);
        await new Promise((res) => setTimeout(res, 300));
        const b = document.querySelector('.stage').getBoundingClientRect();
        const hit = (y) => document.elementFromPoint(innerWidth / 2, y);
        const ys = [b.top + 20, (b.top + b.bottom) / 2, b.bottom - 20].map(Math.round);
        return {seen: ys.filter((y) => hit(y)?.closest('.stage')).length, ys, top: Math.round(b.top), bottom: Math.round(b.bottom)};
      });
      must(r.seen === 0, `600 px into the story the map still shows at ${r.seen} of 3 points of its band (${r.top}-${r.bottom}px)`);
      await ev(pg, () => window.scrollTo(0, 0));
    });
  await ctx.close();
}

// ------------------------------------------------------------------------------------------------ hydration: try to reproduce #418
const VARIANTS = [
  {name: 'desktop', vp: 'desktop'},
  {name: 'phone', vp: 'phone'},
  {name: 'reduced motion', vp: 'desktop', ctx: {reducedMotion: 'reduce'}},
  {name: 'dark + stored theme', vp: 'desktop', ctx: {colorScheme: 'dark'}, storage: {'rmw-theme': 'dark'}},
  {name: 'TZ America/Los_Angeles', vp: 'desktop', ctx: {timezoneId: 'America/Los_Angeles'}},
  {name: 'TZ Pacific/Kiritimati', vp: 'desktop', ctx: {timezoneId: 'Pacific/Kiritimati'}},
  {name: 'locale hi-IN', vp: 'desktop', ctx: {locale: 'hi-IN'}},
  {name: 'phone, CPU 6x slower', vp: 'phone', cpu: 6},
  {name: 'following pages', vp: 'desktop', follow: true},
  {name: 'warm reload x2', vp: 'desktop', reloads: 2},
  {name: 'early click (before hydration)', vp: 'desktop', early: true},
];
async function hydrationProbe(path, variant) {
  const follow = variant.follow ? {'kch-follow': JSON.stringify({v: 1, items: [{id: PROJECTS[0], kind: 'project', title: 'x', href: '/p/' + PROJECTS[0] + '/', seen: '2020-01-01', at: '2020-01-01T00:00:00Z'}, {id: 'corridor-' + CORRIDOR, kind: 'corridor', title: 'y', href: '/c/' + CORRIDOR + '/', seen: '2020-01-01', at: '2020-01-01T00:00:00Z'}]})} : null;
  const ctx = await newCtx(variant.vp, variant.ctx ?? {}, {...(variant.storage ?? {}), ...(follow ?? {})});
  const found = [];
  try {
    const pg = await ctx.newPage();
    const errs = [];
    pg.on('pageerror', (e) => /#418|#419|#423|#425|[Hh]ydrat/.test(String(e.message)) && errs.push(String(e.stack || e.message).split('\n').slice(0, 5).join(' / ')));
    if (variant.cpu) {
      const cdp = await ctx.newCDPSession(pg);
      await cdp.send('Emulation.setCPUThrottlingRate', {rate: variant.cpu});
    }
    const loads = 1 + (variant.reloads ?? 0);
    for (let i = 0; i < loads; i++) {
      if (i === 0) {
        if (variant.early) {
          // open a <details> and type into the search box as soon as the HTML is parsed, before React hydrates
          await pg.goto(BASE + path, {waitUntil: 'commit'});
          await pg.waitForSelector('body', {timeout: 20000});
          await pg.evaluate(() => {
            document.querySelectorAll('details').forEach((d) => (d.open = true));
            const i = document.querySelector('input[type=search]');
            if (i) i.value = 'Pune';
          }).catch(() => {});
          await pg.waitForLoadState('load');
        } else await pg.goto(BASE + path, {waitUntil: 'load', timeout: 60000});
      } else await pg.reload({waitUntil: 'load'});
      await sleep(variant.cpu ? 6000 : 2500);
      const h = await pg.evaluate(() => window.__audit.hydration.splice(0));
      if (h.length || errs.length) found.push({load: i + 1, details: h, errors: errs.splice(0)});
    }
  } finally {
    await ctx.close();
  }
  return found;
}
async function auditHydration() {
  const pages = [...PROJECTS.map((id) => ['/p/' + id + '/', HYDRATION_REPEAT]), ['/', 1], ['/c/' + CORRIDOR + '/', 1], ['/m/' + METRO_LINE + '/', 1], ...RAILS.map((id) => ['/r/' + id + '/', 1])];
  const T = {page: 'hydration', vp: 'variants', path: ''};
  for (const [path, repeat] of pages) {
    const runs = [];
    for (const v of VARIANTS) for (let r = 0; r < repeat; r++) runs.push(v);
    const hits = [];
    let n = 0;
    // three contexts at a time
    for (let i = 0; i < runs.length; i += 3) {
      const batch = runs.slice(i, i + 3);
      const res = await Promise.all(batch.map((v) => hydrationProbe(path, v).catch((e) => [{load: 0, details: [], errors: ['probe failed: ' + e.message.split('\n')[0]]}])));
      res.forEach((r, k) => {
        n++;
        for (const f of r) {
          if (f.errors.some((e) => e.startsWith('probe failed'))) {
            notes.push(`hydration probe ${path} (${batch[k].name}): ${f.errors[0]}`);
            continue;
          }
          hits.push({variant: batch[k].name, ...f});
          hydration.push({path, variant: batch[k].name + (f.load > 1 ? ` (load ${f.load})` : ''), details: f.details, errors: f.errors});
        }
      });
    }
    record(hits.length ? 'FAIL' : 'PASS', {...T, page: 'hydration ' + path}, `no hydration error in ${n} loads (${VARIANTS.length} variants)`, hits.length ? `${hits.length} load(s) hit: ${[...new Set(hits.map((h) => h.variant))].join(', ')}; first: ${h1(hits[0])}` : '');
  }
}
const h1 = (h) => {
  const d = h.details?.[0];
  return d ? `${d.message} at ${d.domPath} (client "${d.clientText}")` : (h.errors?.[0] ?? '').slice(0, 160);
};

// ------------------------------------------------------------------------------------------------ round 3
// Forgiving search, "Use my location", "What changed recently" and the withheld-names rule.
//   R3_SHOTS      a folder: screenshots of each new thing are written there (phone and desktop)
//   WITHHELD_NAMES a scratch file, one withheld name per line: no exported / built file may contain one
const R3_SHOTS = env.R3_SHOTS ? resolve(env.R3_SHOTS) : null;
const r3shot = async (pg, name, opts = {}) => {
  if (!R3_SHOTS) return;
  mkdirSync(R3_SHOTS, {recursive: true});
  await pg.screenshot({path: join(R3_SHOTS, name + '.png'), ...opts}).catch(() => {});
};
const SEARCH_CASES = [
  ['godra', /^Godhra/],
  ['samrudhi', /Samruddhi Mahamarg \(/],
  ['Samruddhi', /Samruddhi Mahamarg \(/],
  ['bangalore metro', /Metro in Bengaluru/],
  ['nh48', /^NH 48/],
  ['NH-48', /^NH 48/],
  ['nh 48', /^NH 48/],
  ['calcutta', /^Kolkata/],
  ['allahabad', /^Prayagraj/],
  ['gurgaon', /^Gurugram/],
];
async function auditRound3(vp) {
  // ---- search that forgives
  {
    const ctx = await newCtx(vp);
    const T = {page: 'search (forgiving)', vp, path: '/'};
    T.pg = await open(ctx, '/');
    const pg = T.pg;
    const input = pg.locator('.search input[role="combobox"]');
    const names = async (q) => {
      await input.fill('');
      await input.fill(q);
      await waitFor(pg, () => !!document.querySelector('.suggest li[role="option"]') && !/Loading/.test(document.querySelector('.suggest')?.textContent ?? ''), null, 15000);
      return ev(pg, () => [...document.querySelectorAll('.suggest li[role="option"]')].map((li) => (li.querySelector('.s-name')?.textContent ?? li.textContent).trim()));
    };
    await press(T, input);
    for (const [q, top] of SEARCH_CASES)
      await step(T, `search "${q}" puts the expected result first`, async () => {
        const l = await names(q);
        must(l.length && top.test(l[0]), `got ${JSON.stringify(l.slice(0, 4))}`);
        return l[0].slice(0, 70);
      });
    await step(T, 'search "Samruddhi": the expressway, then Package 1, 2, 3 (natural order)', async () => {
      const l = await names('Samruddhi');
      must(/Package 1$/.test(l[1] ?? '') && /Package 2$/.test(l[2] ?? '') && /Package 3$/.test(l[3] ?? ''), `got ${JSON.stringify(l.slice(0, 5))}`);
      return l.slice(0, 4).map((x) => x.slice(-12)).join(' | ');
    });
    await step(T, 'a corrected misspelling says what it was read as', async () => {
      await names('godra');
      const note = await ev(pg, () => document.querySelector('.suggest .s-corrected')?.textContent.trim() ?? '');
      must(/godhra/i.test(note), `no "showing results for" line (got "${note}")`);
      await r3shot(pg, `search-godra-${vp}`);
      return note;
    });
    await step(T, 'no match: a helpful empty state (English names only for now)', async () => {
      const l = await names('zzzzqq');
      const text = await ev(pg, () => document.querySelector('.suggest .s-empty')?.textContent.trim() ?? '');
      must(l.length === 1 && /No match/.test(text) && /NH 48/.test(text) && /English names only/.test(text), `got "${text}"`);
      await r3shot(pg, `search-empty-${vp}`);
      return text.slice(0, 90);
    });
    if (vp === 'phone') await hscrollCheck(T);
    await names('Samruddhi');
    await r3shot(pg, `search-samruddhi-${vp}`);
    await ctx.close();
  }
  // ---- "Use my location": granted (Godhra), denied, outside India; the coordinates never leave the browser
  {
    const GODHRA = {latitude: 22.7788, longitude: 73.6143};
    // counts geolocation calls, so "never on load" is checked and not assumed
    const counter = () => {
      const g = navigator.geolocation;
      if (!g) return;
      const orig = g.getCurrentPosition.bind(g);
      window.__geoCalls = 0;
      g.getCurrentPosition = (...a) => ((window.__geoCalls += 1), orig(...a));
    };
    const run = async (label, ctxOpts, check) => {
      const ctx = await newCtx(vp, ctxOpts);
      await ctx.addInitScript(counter);
      const T = {page: 'near me', vp, path: '/'};
      const reqs = [];
      ctx.on('request', (r) => reqs.push(r.url() + ' ' + (r.postData() ?? '')));
      T.pg = await open(ctx, '/');
      const pg = T.pg;
      await step(T, `near me (${label})`, async () => {
        must((await pg.locator('.near-btn').count()) === 1, 'no "Use my location" button');
        // the hint beside the button says what it does; the privacy page says the position stays in the browser
        must((await pg.locator('.near-note').innerText()).trim() === EN.search.near.privacy, 'no hint beside the button');
        must(/stays in your browser/i.test(await (await fetch(BASE + '/privacy/')).text()), 'the privacy page does not say the position stays in the browser');
        await pg.waitForTimeout(1500);
        const asked = await ev(pg, () => window.__geoCalls);
        must(asked === 0, `the page asked for the location before any tap (${asked} call(s))`);
        await press(T, pg.locator('.near-btn'));
        const detail = await check(pg);
        must((await ev(pg, () => window.__geoCalls)) === 1, 'the tap did not ask the browser for the location exactly once');
        const coord = /22\.77|73\.61|22%2E77|51\.50|-0\.12/;
        const leak = reqs.filter((u) => coord.test(u));
        must(!leak.length, `a request carried the coordinates: ${leak[0]?.slice(0, 120)}`);
        const stored = await ev(pg, () => JSON.stringify([Object.entries(localStorage), Object.entries(sessionStorage), document.cookie, location.href]));
        must(!coord.test(stored) && !/godhra/i.test(stored), `the location was stored or put in the address: ${stored.slice(0, 160)}`);
        return detail;
      }, 60000);
      if (label === 'granted') {
        await r3shot(pg, `near-me-granted-${vp}`);
        if (vp === 'phone') await hscrollCheck(T);
      } else await r3shot(pg, `near-me-${label.replace(/\W+/g, '-')}-${vp}`);
      await ctx.close();
    };
    await run('granted', {geolocation: GODHRA, permissions: ['geolocation']}, async (pg) => {
      must(await waitFor(pg, () => /Godhra/.test(document.querySelector('h1.place-h1')?.textContent ?? ''), null, 30000), `no "Near Godhra" place view (message: "${await pg.locator('.near-msg').innerText()}")`);
      must(await waitFor(pg, () => !!document.querySelector('.results .place-sec, .results .near-h, .results .results-note'), null, 15000), 'the place view did not load');
      return (await pg.locator('.near-msg').innerText()).trim();
    });
    await run('denied', {}, async (pg) => {
      must(await waitFor(pg, () => document.querySelector('.near-msg')?.dataset.kind === 'error', null, 20000), 'no message after the location was refused');
      const m = (await pg.locator('.near-msg').innerText()).trim();
      must(/blocked|could not/i.test(m), `message "${m}"`);
      must(!(await pg.locator('h1.place-h1').count()), 'a place view opened without a location');
      return m;
    });
    await run('outside India', {geolocation: {latitude: 51.5072, longitude: -0.1276}, permissions: ['geolocation']}, async (pg) => {
      must(await waitFor(pg, () => document.querySelector('.near-msg')?.dataset.kind === 'error', null, 20000), 'no message for a location outside India');
      const m = (await pg.locator('.near-msg').innerText()).trim();
      must(/outside India/i.test(m), `message "${m}"`);
      return m;
    });
  }
  // ---- "What changed recently": the home strip and /changes/
  {
    const ctx = await newCtx(vp);
    const T = {page: 'what changed', vp, path: '/'};
    T.pg = await open(ctx, '/');
    const pg = T.pg;
    await step(T, 'home strip: at least one change with a date, a project link and a source', async () => {
      const rows = await ev(pg, () => [...document.querySelectorAll('.home-changes .chg-list li')].map((li) => ({d: li.querySelector('time')?.getAttribute('datetime') ?? '', link: li.querySelector('a.chg-name')?.getAttribute('href') ?? '', src: li.querySelector('a.chg-src')?.getAttribute('href') ?? '', text: li.querySelector('.chg-text')?.textContent ?? ''})));
      must(rows.length >= 1 && rows.length <= 8, `${rows.length} rows`);
      must(rows.some((r) => r.link) && rows.every((r) => /^https?:\/\//.test(r.src) && r.text && /^\d{4}-\d{2}/.test(r.d)), `a row lacks a date, text or source: ${JSON.stringify(rows.find((r) => !r.src || !r.text))}`);
      const ds = rows.map((r) => r.d.padEnd(10, '-00'.slice(0, 3)));
      must(ds.every((d, i) => i === 0 || d <= ds[i - 1]), `not newest first: ${ds.join(', ')}`);
      const today = new Date(Date.now() + 5.5 * 3600e3).toISOString().slice(0, 10);
      must(rows.every((r) => r.d.slice(0, 10) <= today), 'a change dated in the future');
      must(new Set(rows.map((r) => r.link + '|' + r.text)).size === rows.length, 'the same change twice');
      must((await pg.locator('.home-changes a.go-link[href$="/changes/"]').count()) === 1, 'no "See all changes" link');
      return `${rows.length} rows, newest ${rows[0].d}`;
    });
    await step(T, 'home strip: the first project link opens its page', async () => {
      const href = await ev(pg, () => document.querySelector('.home-changes a.chg-name')?.getAttribute('href'));
      must(href, 'no linked row');
      const r = await pg.request.get(BASE + href);
      must(r.ok(), `${href} -> HTTP ${r.status()}`);
      return href;
    });
    if (vp === 'desktop')
      await step(T, 'desktop: the map is still in the first view', async () => {
        await pg.waitForSelector('.stage .map-wrap', {timeout: 30000}).catch(() => {});
        const b = await ev(pg, () => {
          // the shell: the map's own box runs full bleed behind the sheet and the bar (the slot is the part in view)
          const r = (document.querySelector('.stage .map-wrap') || document.querySelector('.stage'))?.getBoundingClientRect();
          return r ? {top: r.top, h: Math.min(r.bottom, innerHeight) - Math.max(r.top, 0), vh: innerHeight} : null;
        });
        must(b && b.top < 10 && b.h > b.vh * 0.9, `map box ${JSON.stringify(b)}`);
        return `map fills ${Math.round((b.h / b.vh) * 100)}% of the first view`;
      });
    await pg.locator('.home-changes').scrollIntoViewIfNeeded().catch(() => {});
    await pg.waitForTimeout(400);
    await r3shot(pg, `home-changes-${vp}`);
    await ev(pg, () => scrollTo(0, 0));
    await pg.waitForTimeout(300);
    await r3shot(pg, `home-top-${vp}`);
    if (vp === 'phone') await hscrollCheck(T);
    await ctx.close();
    const ctx2 = await newCtx(vp);
    const T2 = {page: 'changes page', vp, path: '/changes/'};
    T2.pg = await open(ctx2, '/changes/');
    await step(T2, '/changes/: one h1, rows newest first, every row has a source', async () => {
      const a = await ev(T2.pg, () => ({h1: document.querySelectorAll('h1').length, rows: [...document.querySelectorAll('.chg-list:not(.chg-reported) li')].map((li) => [li.querySelector('time')?.getAttribute('datetime') ?? '', !!li.querySelector('a.chg-src[href^="http"]')])}));
      must(a.h1 === 1, `${a.h1} h1`);
      must(a.rows.length >= 1 && a.rows.every((r) => r[1]), 'a row without a source');
      const ds = a.rows.map((r) => (r[0].length === 7 ? r[0] + '-00' : r[0]));
      must(ds.every((d, i) => i === 0 || d <= ds[i - 1]), 'not newest first');
      return `${a.rows.length} rows, ${ds[ds.length - 1]} … ${ds[0]}`;
    });
    // contract 2.18: what an outlet reports and no official source confirms sits apart, folded, each row saying who reports it
    if (await T2.pg.locator('#reported').count())
      await step(T2, '/changes/: "Reported, not yet confirmed officially" is a separate list, closed until asked for, each row naming who reports it', async () => {
        const r = await ev(T2.pg, () => {
          const d = document.querySelector('details#reported');
          const rows = [...d.querySelectorAll('.chg-reported li')];
          return {open: d.open, n: rows.length, named: rows.filter((li) => /reported by \S/i.test(li.querySelector('a.chg-src')?.textContent ?? '')).length, note: !!d.querySelector('[data-slot="reported-note"]'), inMain: document.querySelectorAll('.chg-list:not(.chg-reported) a.chg-src').length && [...document.querySelectorAll('.chg-list:not(.chg-reported) a.chg-src')].filter((a) => /reported by/i.test(a.textContent)).length, title: d.querySelector('summary')?.textContent ?? ''};
        });
        must(!r.open, 'the reported list is open on arrival');
        must(r.n > 0 && r.named === r.n, `${r.n - r.named} of ${r.n} reported rows do not say who reports them`);
        must(r.note, 'no line saying what "reported" means');
        must(!r.inMain, `${r.inMain} reported rows are in the main list`);
        await T2.pg.locator('details#reported > summary').click();
        must(await waitFor(T2.pg, () => document.querySelector('details#reported').open && document.querySelector('.chg-reported li')?.offsetParent), 'the list did not open');
        return `"${r.title.trim().slice(0, 60)}": ${r.n} rows, closed on arrival, each "Reported by <outlet>"; none in the main list`;
      });
    await r3shot(T2.pg, `changes-page-${vp}`);
    await commonChecks(T2, ctx2);
    await ctx2.close();
  }
}
/** No exported or built file contains a withheld name (WITHHELD_NAMES: a scratch list, never kept in the repo).
 *  A name that only opens a company's own name ("X Infracon Pvt. Ltd.") is that company, not a hit; tender titles
 *  ("road to the house of …") are another matter and are counted apart. */
function auditWithheld() {
  const T = {page: 'privacy', vp: 'files', path: EXPORT};
  const listFile = env.WITHHELD_NAMES;
  if (!listFile || !existsSync(listFile)) return record('PASS', T, 'withheld names: no list given (WITHHELD_NAMES), marker check only', markerCheck());
  const names = readFileSync(listFile, 'utf8').split('\n').map((x) => x.trim()).filter(Boolean);
  const esc = (x) => x.replace(/[.*+?^${}()|[\]\\]/g, '\\$&').replace(/ /g, '\\s+');
  const rx = new RegExp('(?<![A-Za-z])(?:' + names.sort((a, b) => b.length - a.length).map(esc).join('|') + ')(?![A-Za-z])', 'gi');
  const firm = /(?<![A-Za-z])(?:ltd|limited|pvt|private|llp|llc|infr\w*|construction\w*|constructions?|const|engineer\w*|builders?|buildcon|projects?|company|co|corporation|enterprises?|associates?|contractors|consultants?|developers?|sons|industries|group|works|india|jv)(?![A-Za-z])/i;
  const low = names.map((n) => n.toLowerCase());
  let files = 0, hits = 0, tenderTitles = 0;
  const where = new Map();
  const walk = (d) => {
    for (const f of readdirSync(d)) {
      const p = join(d, f);
      const st = statSync(p);
      if (st.isDirectory()) walk(p);
      else if (/\.(html|json|txt|xml|geojson|js|md)$/.test(f) && st.size < 40e6) {
        files++;
        const text = readFileSync(p, 'utf8');
        const lt = text.toLowerCase();
        if (!low.some((n) => lt.includes(n.split(' ')[0]) && lt.includes(n))) continue;
        // a quote cut off inside a company's name ("X Infra works LLP" shown as "X I…"): that company, when the
        // same file gives the name in full with its company word
        const asFirm = new Set();
        for (const m of text.matchAll(rx)) if (firm.test(text.slice(m.index + m[0].length, m.index + m[0].length + 30).split(/[|;(,<"]/)[0])) asFirm.add(m[0].toLowerCase());
        for (const m of text.matchAll(rx)) {
          if (asFirm.has(m[0].toLowerCase()) && /^\s*\w{0,10}…/.test(text.slice(m.index + m[0].length, m.index + m[0].length + 14))) continue;
          const tail = text.slice(m.index + m[0].length, m.index + m[0].length + 44).replace(/^\s*\((?:india|i|p|pvt)\)/i, ' ').split(/[|;\n(,/&]|\s[-–—]\s|–|—|\.-|\\n|<|"/)[0];
          if (/^\s*[A-Za-z]/.test(tail) && firm.test(tail)) continue; // the company's own name
          // "X (India), Pvt. Ltd." / "X & Y Consultants Pvt. Ltd": a registered company's name runs on to its legal form
          if (/^[\w\s.,&()'-]{0,44}?\b(?:pvt|ltd|limited|llp|llc)\b/i.test(text.slice(m.index + m[0].length, m.index + m[0].length + 50).replace(/&amp;|\\u0026/g, '&'))) continue;
          if (/^\s*(?:&amp;|\\u0026|&|and)\s*(?:sons?|co|company|bros|brothers|associates?)\b/i.test(text.slice(m.index + m[0].length, m.index + m[0].length + 30))) continue;
          const rel = relative(EXPORT, p);
          if (/(^|\/)(tenders|tsearch|d\/t)/.test(rel) || /"title":"[^"]*$/.test(text.slice(Math.max(0, m.index - 300), m.index))) {
            tenderTitles++;
            continue;
          }
          hits++;
          if (env.WITHHELD_DEBUG && hits <= 12) console.error('withheld hit:', rel, JSON.stringify(text.slice(Math.max(0, m.index - 40), m.index + m[0].length + 50)));
          where.set(rel.replace(/\/[^/]+$/, '/*'), (where.get(rel.replace(/\/[^/]+$/, '/*')) ?? 0) + 1);
        }
      }
    }
  };
  walk(EXPORT);
  record(hits ? 'FAIL' : 'PASS', T, `no exported or built file contains a withheld name (${names.length} names, ${files} files)`, hits ? `${hits} hit(s): ${[...where].slice(0, 6).map(([k, v]) => `${k} ${v}`).join(', ')}` : `0 hits; ${tenderTitles} match(es) are inside tender titles (other people of the same name); ${markerCheck()}`);
}
/** The store's marker for a withheld name in a tender title ("[name withheld]", contract 2.18) never reaches a reader
 *  as is: pages and the app's own build files (d/) show "(name withheld)". The backend's files under data/ are the
 *  contract itself and keep the marker; the tender list swaps it when it draws them (checked in the tenders audit). */
function markerCheck() {
  const MARK = '[name withheld]';
  let n = 0, contract = 0, shown = 0;
  const bad = [];
  const walk = (d, inData) => {
    for (const f of readdirSync(d)) {
      const p = join(d, f);
      const st = statSync(p);
      if (st.isDirectory()) {
        if (!/^(_next|vendor|og|geo)$/.test(f)) walk(p, inData || (d === EXPORT && f === 'data'));
      } else if (/\.(html|json|xml|txt)$/.test(f) && st.size < 40e6) {
        const text = readFileSync(p, 'utf8');
        if (text.includes(MARK)) inData ? contract++ : (n++, bad.length < 4 && bad.push(relative(EXPORT, p)));
        else if (!inData && text.includes('(name withheld)')) shown++;
      }
    }
  };
  walk(EXPORT, false);
  // the app's own JavaScript must not print it either (it only names it to swap it)
  record(n ? 'FAIL' : 'PASS', {page: 'privacy', vp: 'files', path: EXPORT}, 'the raw "[name withheld]" marker is on no page and in no app build file', n ? `${n} file(s): ${bad.join(', ')}` : `0 pages or build files with the raw marker; ${shown} show "(name withheld)"; ${contract} backend contract file(s) under data/ keep it`);
  return `${n} file(s) carry the raw store marker`;
}


/** A tender title with a withheld name, as the reader sees it in the tender list (drawn in the browser from the
 *  backend's own file, which carries the raw marker): "(name withheld)", never "[name withheld]". */
async function auditWithheldTitles() {
  const dir = join(EXPORT, 'data/tenders');
  const file = existsSync(dir) ? readdirSync(dir).filter((f) => f.endsWith('.json') && f !== 'index.json').find((f) => { const d = JSON.parse(readFileSync(join(dir, f), 'utf8')); return (d.rows ?? []).some((r) => String(r.title).includes('[name withheld]') && r.status !== 'closed'); }) : null;
  const T = {page: 'tender titles', vp: 'phone', path: file ? `/tenders/${file.replace('.json', '')}/` : '/tenders/'};
  if (!file) return record('PASS', T, 'withheld name in a tender title: no live tender carries one in an unsplit state today', '');
  const ctx = await browser.newContext(VP.phone);
  T.pg = await ctx.newPage();
  await step(T, 'a tender title with a withheld name reads "(name withheld)", not the raw marker', async () => {
    await T.pg.goto(BASE + T.path, {waitUntil: 'load'});
    // the search box sits in the shared list bar above the list (not inside .tenders since the redesign)
    const input = T.pg.locator('input[type="search"]:visible').first();
    await input.waitFor({timeout: 15000});
    await input.fill('withheld');
    must(await waitFor(T.pg, () => [...document.querySelectorAll('.tn-title')].some((e) => e.textContent.includes('(name withheld)')), null, 15000), 'no title with "(name withheld)" after searching for it');
    const raw = await ev(T.pg, () => document.body.innerText.includes('[name withheld]'));
    must(!raw, 'the raw marker "[name withheld]" is on the page');
    return `${await T.pg.locator('.tn-title').count()} title(s) shown, e.g. "${(await ev(T.pg, () => [...document.querySelectorAll('.tn-title')].find((e) => e.textContent.includes('(name withheld)')).textContent)).slice(0, 90)}"`;
  });
  await ctx.close();
}

// ------------------------------------------------------------------------------------------------ analytics (ONLY=ga)
// Google Analytics is consent-first (src/lib/analytics.ts, docs/analytics.md). Two cases:
//   the export under test has no GA id   no banner, no "Cookie settings", no request to Google: checked on BASE_URL;
//   and no AdSense client
//   a build made with NEXT_PUBLIC_GA_ID  (`npm run build:ga-test` -> out-ga, served here on GA_PORT, or the main export
//                                        once the owner has set the id): nothing goes to Google Analytics before Accept
//                                        or after Reject; Accept loads gtag.js and sends a page_view whose address has no
//                                        query string; no typed text or place leaves the browser; withdrawing clears
//                                        cookies.
//   ... and NEXT_PUBLIC_ADSENSE_CLIENT   (build:ga-test has a test client) the AdSense script on the reading pages of
//                                        AD_PAGES (src/lib/ads.ts) only, added after the page's load, non-personalised
//                                        (requestNonPersonalizedAds = 1) before a choice and after Reject, personalised
//                                        after Accept; no Google host at all on the home page, tenders, privacy and the
//                                        other pages before Accept. With NEXT_PUBLIC_SUPPORT_URL: the footer's support
//                                        link, the line at the end of reading pages only, the button on /support/.
// Hits to Google's collection hosts are read and answered here (204): nothing is really sent. gtag.js itself is fetched;
// the AdSense script is answered by a stub (ADS_STUB) that records the flag it found, so no ad request is ever made.
//   GA_EXPORT   the build made with an id (default app/out-ga, used when it exists)      GA_PORT (default 4174)
//   SEO2_SHOTS  folder for screenshots of the banner and the privacy page
const GOOGLE_RE = /(^|\.)(google-analytics\.com|googletagmanager\.com|analytics\.google\.com|doubleclick\.net|googleadservices\.com|googlesyndication\.com|adtrafficquality\.google|google\.[a-z.]{2,6})$/;
// Google Analytics' own hosts: nothing reaches them before Accept, on any page
const GA_RE = /(^|\.)(google-analytics\.com|googletagmanager\.com|analytics\.google\.com)$/;
// the AdSense script as src/lib/ads.ts adds it
const ADS_JS = /^https:\/\/pagead2\.googlesyndication\.com\/pagead\/js\/adsbygoogle\.js\?client=ca-pub-\d{16}$/;
const ADS_STUB = 'window.__kchAd={npa:(window.adsbygoogle||{}).requestNonPersonalizedAds,at:performance.now(),load:(performance.getEntriesByType("navigation")[0]||{}).loadEventStart||0,src:(document.currentScript||{}).src||""};';
const fileText = (dir, path) => {
  const f = join(dir, path.replace(/^\//, ''), 'index.html');
  return existsSync(f) ? readFileSync(f, 'utf8') : '';
};
/** the AdSense client a build was made with (the loader is in every page's <head>), or null */
const adsClient = (dir) => /adsbygoogle\.js\?client=(ca-pub-\d{16})/.exec(fileText(dir, '/'))?.[1] ?? null;
/** the support address a build was made with (the button on /support/), or null */
const supportUrl = (dir) => /<a [^>]*href="([^"]+)"[^>]*data-slot="support-contribute"/.exec(fileText(dir, '/support/'))?.[1]?.replace(/&amp;/g, '&') ?? null;
/** the first page under `sub` whose name matches `re` in an export */
const firstPage = (dir, sub, re = /./) => {
  const d = join(dir, sub);
  const x = existsSync(d) ? readdirSync(d).filter((f) => re.test(f) && !f.includes('.') && existsSync(join(d, f, 'index.html'))).sort()[0] : null;
  return x ? `/${sub}/${x}/` : null;
};
const hasGa = (dir) => {
  const d = join(dir, '_next/static/chunks');
  return existsSync(d) && readdirSync(d).some((f) => f.endsWith('.js') && /googletagmanager\.com\/gtag\/js/.test(readFileSync(join(d, f), 'utf8')) && /G-[A-Z0-9]{4,20}/.test(readFileSync(join(d, f), 'utf8')));
};
/** Ads on a build with an AdSense client (`dir`, served at `base`): which pages load the script, with which flag, and
 *  when; nothing from Google anywhere else before a choice. With a support address: where the support links show. */
async function auditAdPages(dir, base, support) {
  const vp = VIEWPORTS[0];
  const T = {page: 'ads', vp, path: '(reading pages)'};
  const has = (p) => p && existsSync(join(dir, p.split('?')[0].replace(/^\//, ''), 'index.html'));
  // the pages of AD_PAGES (src/lib/ads.ts), one of each kind, in English and in another language
  const adPages = [
    `/p/${PROJECTS[0]}/`,
    `/p/${PROJECTS[0]}/?lang=hi`,
    RAILS[0] && `/r/${RAILS[0]}/`,
    METRO_LINE && `/m/${METRO_LINE}/`,
    CORRIDOR && `/c/${CORRIDOR}/`,
    CORRIDOR && `/hi/c/${CORRIDOR}/`,
    firstPage(dir, 's'),
    firstPage(dir, 'highways', /^nh-/),
    firstPage(dir, 'state', /^[a-z]/),
    firstPage(join(dir, 'ta'), 'state', /^[a-z]/)?.replace(/^/, '/ta'),
  ].filter(has);
  // and pages that must stay free of anything from Google before Accept
  const plainPages = ['/', '/hi/', '/tenders/', firstPage(dir, 'tenders', /^[a-z]/), '/privacy/', '/hi/privacy/', '/about/', '/glossary/', '/support/', '/highways/', '/metro/', '/state/', '/rail/', '/highways/state-roads/'].filter(has);
  const ctx = await browser.newContext(VP[vp]);
  const google = [];
  const adRefs = []; // the Referer header each request for the ad script carried
  await ctx.route((u) => !u.href.startsWith(base + '/'), async (r) => {
    const u = new URL(r.request().url());
    if (!GOOGLE_RE.test(u.hostname)) return r.abort('blockedbyclient');
    google.push(u.href);
    if (ADS_JS.test(u.href)) adRefs.push((await r.request().allHeaders())['referer'] ?? '');
    if (ADS_JS.test(u.href)) return r.fulfill({status: 200, contentType: 'text/javascript', body: ADS_STUB});
    return r.fulfill({status: 204, body: ''});
  });
  await ctx.route(/\/api\/tellus/, (r) => r.abort('blockedbyclient'));
  const pg = (T.pg = await ctx.newPage());
  const errs = [];
  pg.on('pageerror', (e) => errs.push(String(e.message)));
  const visit = async (path) => {
    const g0 = google.length;
    await pg.goto(base + path, {waitUntil: 'load'});
    return g0;
  };
  try {
    await step(T, 'before a choice: the ad script on each reading page, after load, non-personalised; no Google Analytics', async () => {
      const seen = [];
      for (const path of adPages) {
        const g0 = await visit(path);
        must(await waitFor(pg, () => !!window.__kchAd, null, 8000), `${path}: the ad script was not added`);
        const a = await ev(pg, () => ({...window.__kchAd, tags: document.querySelectorAll('script[data-kch="ads"]').length, cross: document.querySelector('script[data-kch="ads"]')?.crossOrigin, async: document.querySelector('script[data-kch="ads"]')?.async}));
        const got = google.slice(g0);
        must(a.npa === 1, `${path}: requestNonPersonalizedAds = ${a.npa} before a choice`);
        must(a.at >= a.load && a.load > 0, `${path}: the ad script ran before the page's load event (${Math.round(a.at)} < ${Math.round(a.load)} ms)`);
        must(a.tags === 1 && a.cross === 'anonymous' && a.async, `${path}: ${a.tags} ad script tag(s), crossorigin ${a.cross}, async ${a.async}`);
        must(got.filter((u) => ADS_JS.test(u)).length === 1, `${path}: the ad script was asked for ${got.filter((u) => ADS_JS.test(u)).length} times`);
        must(!got.some((u) => GA_RE.test(new URL(u).hostname)), `${path}: a Google Analytics request before a choice`);
        must(!got.some((u) => !ADS_JS.test(u)), `${path}: other Google requests: ${got.filter((u) => !ADS_JS.test(u))[0]}`);
        if (support) must(await pg.locator('main [data-slot="support-line"] a[href$="/support/"]').count(), `${path}: no support line at the end of the page`);
        seen.push(path);
      }
      must(!(await ctx.cookies()).length, `cookies before a choice: ${(await ctx.cookies()).map((c) => c.name).join(', ')}`);
      return `${seen.length} reading pages (${seen.join(' ')}): one ad script each, added after load, requestNonPersonalizedAds = 1, 0 Google Analytics requests${support ? ', support line at the end' : ''}`;
    }, 300000);
    await step(T, 'before a choice: nothing from Google on the home page, tenders, privacy, support, the lists and a 404', async () => {
      const g0 = google.length;
      for (const path of [...plainPages, '/p/no-such-project/', '/c/no-such-corridor/']) {
        await visit(path);
        await sleep(3500); // past the ad loader's idle wait (at most 3 s after load)
        must(!(await pg.locator('script[data-kch="ads"], script[src*="adsbygoogle"]').count()), `${path}: an ad script is on the page`);
        if (support) {
          must(!(await pg.locator('[data-slot="support-line"]').count()), `${path}: the support line is on a page that is not a reading page`);
          if (!path.includes('no-such')) must(await pg.locator('.site-foot [data-slot="foot-support"]').count(), `${path}: no "Support this site" link in the footer`);
        }
      }
      must(google.length === g0, `requests to Google: ${google.slice(g0, g0 + 3).join(', ')}`);
      return `${plainPages.length + 2} pages (${plainPages.join(' ')}, two 404s at reading-page addresses): 0 requests to Google, no ad script${support ? '; footer support link, no support line' : ''}`;
    }, 300000);
    await step(T, 'a search typed or a place picked never leaves as a referrer: the next page and the ad script see the site\'s origin only', async () => {
      const out = [];
      // (the search must match something, so the filtered list still links a project page)
      for (const from of ['/tenders/?q=bridge', `/?place=${encodeURIComponent('district:Ahmedabad')}&q=secretword`]) {
        await visit(from);
        await sleep(3000); // the list settles on the address's filter first
        must((await ev(pg, () => document.querySelector('meta[name="referrer"]')?.getAttribute('content'))) === 'strict-origin', `${from}: no <meta name="referrer" content="strict-origin">`);
        must(await waitFor(pg, () => !!document.querySelector('a[href*="/p/"]'), null, 15000), `${from}: no link to a project page`);
        const r0 = adRefs.length;
        await Promise.all([pg.waitForNavigation({waitUntil: 'load', timeout: 30000}), ev(pg, () => document.querySelector('a[href*="/p/"]').click())]);
        must(await waitFor(pg, () => !!window.__kchAd, null, 8000), `${from} -> ${pg.url()}: the ad script was not added`);
        const ref = await ev(pg, () => document.referrer);
        must(ref === base + '/', `${from} -> ${pg.url()}: document.referrer is "${ref}"`);
        const sent = adRefs.slice(r0);
        must(sent.length === 1 && sent[0] === base + '/', `${from}: the ad script request's Referer was "${sent.join(', ')}"`);
        out.push(`${from} -> ${new URL(pg.url()).pathname}: document.referrer and the ad request's Referer "${ref}"`);
      }
      return out.join('; ');
    }, 120000);
    await step(T, 'Accept on a reading page: later ad requests are personalised; the next reading page starts personalised', async () => {
      await visit(`/p/${PROJECTS[0]}/`);
      await waitFor(pg, () => !!window.__kchAd, null, 8000);
      await pg.locator('[data-consent-btn="accept"]').click();
      must((await ev(pg, () => window.adsbygoogle?.requestNonPersonalizedAds)) === 0, 'requestNonPersonalizedAds is not 0 after Accept');
      await visit(adPages.find((p) => p.startsWith('/c/')) ?? `/p/${PROJECTS[0]}/`);
      must(await waitFor(pg, () => !!window.__kchAd, null, 8000), 'the ad script was not added on the next page');
      must((await ev(pg, () => window.__kchAd.npa)) === 0, 'the next page asked for non-personalised ads after Accept');
      await pg.locator('.site-foot [data-consent-open]').click();
      await pg.locator('[data-consent-btn="reject"]').click();
      must((await ev(pg, () => window.adsbygoogle?.requestNonPersonalizedAds)) === 1, 'requestNonPersonalizedAds is not 1 after Reject');
      must(!errs.length, `page errors: ${errs[0]}`);
      return 'Accept: flag 0 on the page and 0 on the next page; Reject: flag 1 again';
    });
    if (support)
      await step(T, '/support/: the Contribute button opens the payment page; who receives it is said before it', async () => {
        await visit('/support/');
        const g = await ev(pg, () => {
          const a = document.querySelector('[data-slot="support-contribute"]');
          const who = document.querySelector('[data-slot="support"] #who');
          return {href: a?.getAttribute('href'), target: a?.target, rel: a?.rel, before: !!(a && who && who.compareDocumentPosition(a) & Node.DOCUMENT_POSITION_FOLLOWING), soon: !!document.querySelector('[data-slot="support-soon"]'), h: a ? Math.round(a.getBoundingClientRect().height) : 0};
        });
        must(g.href === support, `the button goes to ${g.href}`);
        must(g.target === '_blank' && /noopener/.test(g.rel), `target ${g.target}, rel ${g.rel}`);
        must(g.before, '"Who receives it" does not come before the button');
        must(!g.soon, 'the page still says "coming soon"');
        must(g.h >= 44, `the button is ${g.h}px tall`);
        must(!/<meta name="robots" content="[^"]*noindex/.test(fileText(dir, '/support/')), '/support/ is noindex with a payment page set');
        await visit('/privacy/');
        must(await pg.locator('main h2#contributions').count(), 'the privacy page has no "Contributions (Razorpay)" section');
        must(await pg.locator('[data-slot="contrib"] a[href="https://razorpay.com/privacy/"]').count(), "the contributions paragraph does not link Razorpay's privacy policy");
        return `button -> ${g.href} (new tab), ${g.h}px; "Who receives it" first; /privacy/ has "Contributions (Razorpay)" with Razorpay's policy`;
      });
  } finally {
    await ctx.close();
  }
}

async function auditAnalytics() {
  const shots = env.SEO2_SHOTS ? resolve(env.SEO2_SHOTS) : null;
  if (shots) mkdirSync(shots, {recursive: true});
  // 1. the export under test, when it has no id and no ads: nothing at all
  if (!hasGa(EXPORT) && !adsClient(EXPORT)) {
    const T = {page: 'analytics-off', vp: 'phone', path: '/'};
    const ctx = await browser.newContext(VP.phone);
    const seen = [];
    await ctx.route((u) => !u.href.startsWith(BASE + '/'), (r) => (seen.push(r.request().url()), r.abort('blockedbyclient')));
    await step(T, 'no Google Analytics id and no AdSense client in this build: no banner, no "Cookie settings", no ad script, no request to Google', async () => {
      T.pg = await ctx.newPage();
      for (const path of ['/', `/p/${PROJECTS[0]}/`, `/c/${CORRIDOR}/`, '/privacy/']) {
        await T.pg.goto(BASE + path, {waitUntil: 'load'});
        await sleep(path === '/' || path === '/privacy/' ? 1500 : 3500); // reading pages: past the ad loader's 3 s
        must((await T.pg.locator('.consent, [data-consent-open]').count()) === 0, `${path}: a consent control is on the page`);
        must(!(await T.pg.locator('script[data-kch="ads"], script[src*="adsbygoogle"]').count()), `${path}: an ad script is on the page`);
      }
      must(await T.pg.locator('[data-slot="stats-off"]').count(), 'the privacy page does not say statistics are off');
      must(await T.pg.locator('[data-slot="ads-off"]').count(), 'the privacy page does not say ads are off');
      must((await T.pg.locator('meta[name="referrer"][content="strict-origin"]').count()) === 1, 'no <meta name="referrer" content="strict-origin">');
      const g = seen.filter((u) => GOOGLE_RE.test(new URL(u).hostname));
      must(!g.length, `requests to Google: ${g.slice(0, 3).join(', ')}`);
      must(!(await ctx.cookies()).length, 'a cookie was set');
      return `4 pages, 0 requests to Google, no ad script, 0 cookies; the privacy page says statistics and ads are not switched on`;
    });
    if (!supportUrl(EXPORT))
      await step(T, 'no support address in this build: /support/ says "coming soon", no support link in the footer or on reading pages', async () => {
        await T.pg.goto(BASE + '/support/', {waitUntil: 'load'});
        must(await T.pg.locator('[data-slot="support-soon"]').count(), '/support/ does not say contributions open soon');
        must(!(await T.pg.locator('[data-slot="support-contribute"]').count()), '/support/ has a Contribute button');
        must(/<meta name="robots" content="[^"]*noindex/.test(fileText(EXPORT, '/support/')), '/support/ is not noindex while it only says "coming soon"');
        await T.pg.goto(BASE + '/privacy/', {waitUntil: 'load'});
        must(!(await T.pg.locator('[data-slot="contrib"]').count()), '/privacy/ has a contributions section with no payment page');
        for (const path of ['/', `/p/${PROJECTS[0]}/`]) {
          await T.pg.goto(BASE + path, {waitUntil: 'load'});
          must(!(await T.pg.locator('[data-slot="foot-support"], [data-slot="support-line"]').count()), `${path}: a support link is shown`);
        }
        return '/support/ says "coming soon" (noindex); no support link on the home or a project page';
      });
    await ctx.close();
  }
  // 2. a build with an id
  const gaDir = hasGa(EXPORT) ? EXPORT : resolve(env.GA_EXPORT ?? join(APP, 'out-ga'));
  if (!hasGa(gaDir)) return record('PASS', {page: 'analytics', vp: 'files', path: gaDir}, 'consent checks skipped: no build with a Google Analytics id', 'make one with `npm run build:ga-test`');
  let server = null;
  let GB = BASE;
  if (gaDir !== EXPORT) {
    const port = Number(env.GA_PORT ?? 4174);
    const {spawn} = await import('node:child_process');
    server = spawn(process.execPath, [join(APP, 'scripts/serve.mjs'), gaDir, String(port)], {stdio: 'ignore'});
    GB = `http://localhost:${port}`;
    for (let i = 0; i < 40; i++) {
      if (await fetch(GB + '/').then((r) => r.ok, () => false)) break;
      await sleep(250);
    }
  }
  const id = /G-[A-Z0-9]{4,20}/.exec(readdirSync(join(gaDir, '_next/static/chunks')).map((f) => (f.endsWith('.js') ? readFileSync(join(gaDir, '_next/static/chunks', f), 'utf8') : '')).find((x) => /googletagmanager\.com\/gtag\/js/.test(x)) ?? '')?.[0];
  const ads = adsClient(gaDir);
  const support = supportUrl(gaDir);
  try {
    if (ads) await auditAdPages(gaDir, GB, support);
    for (const vp of VIEWPORTS) {
      const T = {page: 'analytics', vp, path: '/?place=…'};
      const ctx = await browser.newContext(VP[vp]);
      const google = []; // every request to a Google host: {url, body}
      const hits = []; // collection hits only
      await ctx.route((u) => !u.href.startsWith(GB + '/'), async (r) => {
        const u = new URL(r.request().url());
        if (!GOOGLE_RE.test(u.hostname)) return r.abort('blockedbyclient');
        const rec = {url: u.href, body: r.request().postData() ?? ''};
        google.push(rec);
        if (ADS_JS.test(u.href)) return r.fulfill({status: 200, contentType: 'text/javascript', body: ADS_STUB});
        if (u.hostname.endsWith('googletagmanager.com') && u.pathname === '/gtag/js') return r.continue();
        hits.push(rec);
        return r.fulfill({status: 204, body: ''});
      });
      /** requests to Google since `from` that are not the ad script */
      const notAds = (from = 0) => google.slice(from).filter((g) => !ADS_JS.test(g.url));
      /** on a reading page: the ad script ran (the stub), and what it found */
      const adRan = async (label) => {
        must(await waitFor(pg, () => !!window.__kchAd, null, 8000), `${label}: the ad script was not added`);
        return ev(pg, () => window.__kchAd);
      };
      await ctx.route(/\/api\/tellus/, (r) => r.abort('blockedbyclient'));
      const pg = (T.pg = await ctx.newPage());
      const gaCookies = async () => (await ctx.cookies()).filter((c) => /^_g/.test(c.name)).map((c) => c.name);
      const events = () => hits.flatMap((h) => [h.url, ...h.body.split('\n')]).map((x) => /(?:^|[?&])en=([^&]+)/.exec(x)?.[1]).filter(Boolean);
      const all = () => decodeURIComponent(google.map((h) => h.url + '\n' + h.body).join('\n')).toLowerCase();
      const PLACE = 'Karimnagar';
      await step(T, 'before a choice: the banner shows, and nothing goes to Google', async () => {
        await pg.goto(`${GB}/?place=${encodeURIComponent('district:' + PLACE)}`, {waitUntil: 'load'});
        await pg.waitForSelector('.consent', {timeout: 8000});
        await sleep(2500);
        const b = await ev(pg, () => {
          const [r, a] = ['reject', 'accept'].map((k) => document.querySelector(`[data-consent-btn="${k}"]`));
          const look = (el) => {
            const c = getComputedStyle(el), q = el.getBoundingClientRect();
            return [Math.round(q.width), Math.round(q.height), c.backgroundColor, c.color, c.fontWeight, c.fontSize, c.borderTopColor].join('|');
          };
          const box = document.querySelector('.consent-in').getBoundingClientRect();
          return {same: look(r) === look(a), look: look(r), link: !!document.querySelector('.consent a[href$="/privacy/"]'), h: Math.round(box.height), vh: innerHeight, tag: !!document.querySelector('script[src*="googletagmanager"]')};
        });
        must(b.same, 'Accept and Reject do not look the same');
        must(b.link, 'the banner does not link the privacy page');
        must(b.h < b.vh * 0.4, `the banner covers ${b.h}px of ${b.vh}px`);
        must(!b.tag && !google.length, `requests to Google before a choice: ${google.slice(0, 2).map((g) => g.url.slice(0, 80)).join(', ')}`);
        must(!(await gaCookies()).length, 'a Google cookie before a choice');
        if (ads) {
          const words = await ev(pg, () => document.querySelector('.consent-text')?.textContent ?? '');
          must(words.includes(EN.consent.both_text), `the banner does not mention ads: "${words.slice(0, 90)}"`);
          must((await pg.locator('.site-foot [data-consent-open]').innerText()).trim() === EN.consent.settings_ads, 'the footer button is not "Cookie and ad settings"');
        }
        if (shots) await pg.screenshot({path: join(shots, `consent-banner-${vp}.png`)});
        return `Accept = Reject (${b.look.split('|').slice(0, 2).join('x')} px, same colours and weight); banner ${b.h}px of ${b.vh}px; 0 requests to Google; 0 cookies`;
      });
      await step(T, 'the banner moves nothing, does not cover the search box, and works from the keyboard', async () => {
        // a fresh load, so the first Tab starts at the top of the page
        await pg.goto(`${GB}/`, {waitUntil: 'load'});
        await pg.waitForSelector('.consent', {timeout: 8000});
        await pg.waitForSelector('.search input[role="combobox"]', {timeout: 8000});
        await sleep(1200);
        const geo = () =>
          ev(pg, () => {
            const q = (sel) => {
              const r = document.querySelector(sel)?.getBoundingClientRect();
              return r ? [Math.round(r.left), Math.round(r.top + scrollY), Math.round(r.width), Math.round(r.height)].join(',') : 'none';
            };
            const c = document.querySelector('.consent-in')?.getBoundingClientRect();
            const sb = document.querySelector('.search input[role="combobox"]').getBoundingClientRect();
            return {
              pos: document.querySelector('.consent') ? getComputedStyle(document.querySelector('.consent')).position : null,
              boxes: [q('h1'), q('.search'), q('main'), q('.site-foot'), String(document.documentElement.scrollHeight)].join(' | '),
              covers: !!c && !(sb.bottom <= c.top || sb.top >= c.bottom || sb.right <= c.left || sb.left >= c.right),
              gap: c ? Math.round(c.top - sb.bottom) : null,
            };
          });
        const withBanner = await geo();
        must(withBanner.pos === 'fixed', `the banner is position: ${withBanner.pos}`);
        must(!withBanner.covers, 'the banner covers the search box');
        // typing in the search box on a phone: the banner steps aside, and comes back afterwards
        let aside = '';
        if (vp === 'phone') {
          await pg.locator('.search input[role="combobox"]').focus();
          must((await ev(pg, () => getComputedStyle(document.querySelector('.consent')).visibility)) === 'hidden', 'the banner stays over the page while the search box has focus');
          await ev(pg, () => document.activeElement?.blur());
          must((await ev(pg, () => getComputedStyle(document.querySelector('.consent')).visibility)) === 'visible', 'the banner did not come back after the search box lost focus');
          aside = '; steps aside while the search box has focus';
        }
        // keyboard: skip link, then the banner's link, Reject, Accept, before anything else on the page
        await pg.reload({waitUntil: 'load'});
        await pg.waitForSelector('.consent', {timeout: 8000});
        await sleep(800);
        const order = [];
        for (let i = 0; i < 4; i++) {
          await pg.keyboard.press('Tab');
          order.push(await ev(pg, () => {
            const a = document.activeElement;
            return a?.dataset?.consentBtn ?? (a?.closest('.consent') ? 'banner-link' : a?.classList.contains('skip') ? 'skip' : a?.tagName.toLowerCase());
          }));
        }
        must(order.join('>') === 'skip>banner-link>reject>accept', `Tab order is ${order.join(' > ')}`);
        const ring = await ev(pg, () => getComputedStyle(document.activeElement).outlineStyle);
        must(ring !== 'none', 'the focused button shows no focus ring');
        await pg.keyboard.press('Shift+Tab');
        await pg.keyboard.press('Enter'); // Reject, from the keyboard
        must(await waitFor(pg, () => !document.querySelector('.consent')), 'Enter on Reject did not close the banner');
        must((await ev(pg, () => localStorage.getItem('kch-consent'))) === 'denied', 'Enter on Reject was not remembered');
        const without = await geo();
        must(without.boxes === withBanner.boxes, `the page moved when the banner went: ${withBanner.boxes} -> ${without.boxes}`);
        must(!google.length, 'requests to Google');
        // back to "no choice yet" for the steps that follow
        await ev(pg, () => localStorage.removeItem('kch-consent'));
        await pg.goto(`${GB}/?place=${encodeURIComponent('district:' + PLACE)}`, {waitUntil: 'load'});
        await pg.waitForSelector('.consent', {timeout: 8000});
        return `fixed to the window; heading, search box, main and footer in the same place with and without it; ${withBanner.gap}px clear of the search box${aside}; Tab: skip link > What is collected > Reject > Accept; Enter on Reject works`;
      });
      await step(T, 'Reject: banner goes, nothing goes to Google on this page or the next', async () => {
        await pg.locator('[data-consent-btn="reject"]').click();
        must(await waitFor(pg, () => !document.querySelector('.consent')), 'the banner stayed');
        must((await ev(pg, () => localStorage.getItem('kch-consent'))) === 'denied', 'the choice is not remembered');
        await pg.goto(`${GB}/p/${PROJECTS[0]}/`, {waitUntil: 'load'});
        await sleep(2500);
        must(!(await pg.locator('.consent').count()), 'the banner came back on the next page');
        let npa = '';
        if (ads) {
          const a = await adRan('a project page after Reject');
          must(a.npa === 1, `after Reject the ad script found requestNonPersonalizedAds = ${a.npa}`);
          npa = '; the project page loaded the ad script, non-personalised (requestNonPersonalizedAds = 1)';
        }
        must(!notAds().length, `requests to Google after Reject: ${notAds()[0]?.url.slice(0, 80)}`);
        must(!(await gaCookies()).length, 'a Google cookie after Reject');
        return `2 pages, 0 requests to Google Analytics or any other Google host but the ad script, 0 cookies; choice kept in localStorage${npa}`;
      });
      await step(T, '"Cookie settings" in the footer opens the banner again; Accept loads gtag.js and sends one page_view without a query string', async () => {
        await pg.goto(`${GB}/?place=${encodeURIComponent('district:' + PLACE)}&q=secretword`, {waitUntil: 'load'});
        await pg.locator('.site-foot [data-consent-open]').click();
        await pg.waitForSelector('.consent[data-consent="denied"]', {timeout: 5000});
        await pg.locator('[data-consent-btn="accept"]').click();
        must(await waitFor(pg, () => !document.querySelector('.consent')), 'the banner stayed');
        const got = await (async () => {
          for (let i = 0; i < 60; i++) {
            if (events().includes('page_view')) return true;
            await sleep(250);
          }
          return false;
        })();
        const tag = google.find((g) => /\/gtag\/js\?id=/.test(g.url));
        must(tag, 'gtag.js was not asked for');
        must(got, `no page_view hit (gtag.js ${tag ? 'requested' : 'missing'}; ${hits.length} hits; is www.googletagmanager.com reachable?)`);
        const pv = hits.find((h) => /[?&]en=page_view/.test(h.url) || /(^|\n|&)en=page_view/.test(h.body));
        const q = new URL(pv.url).searchParams;
        const dl = q.get('dl');
        // (gtag.js writes a local address without its port)
        must(new URL(dl).hostname === new URL(GB).hostname && new URL(dl).pathname === '/', `page_view address is "${dl}", expected "${GB}/"`);
        must(!/[?#]/.test(dl), 'page_view address carries a query string');
        must(q.get('tid') === id, `measurement id ${q.get('tid')} != ${id}`);
        must(!q.has('uid'), 'a user id was sent');
        must(events().filter((e) => e === 'page_view').length === 1, 'more than one page_view');
        const text = all();
        must(!text.includes(PLACE.toLowerCase()) && !text.includes('secretword') && !text.includes('place='), 'the place or the search text reached Google');
        const ck = await gaCookies();
        must(ck.some((n) => n === '_ga'), 'no _ga cookie after Accept');
        return `gtag.js loaded for ${id}; page_view dl=${dl}; dr=${q.get('dr') ?? 'none'}; gcs=${q.get('gcs')}; npa=${q.get('npa') ?? 'unset'}; no uid; cookies ${ck.join(', ')}`;
      });
      await step(T, 'a place picked on the page (address changes without a reload), a scroll and a typed search send no place, coordinates or words', async () => {
        const n0 = google.length;
        await ev(pg, () => {
          history.pushState(null, '', '/?place=' + encodeURIComponent('near:23.0225,72.5714') + '&q=secretword2');
          window.dispatchEvent(new PopStateEvent('popstate'));
          window.scrollTo(0, document.documentElement.scrollHeight);
        });
        await sleep(3500);
        await ev(pg, () => (history.replaceState(null, '', '/?show=late&state=gujarat'), window.scrollTo(0, 0)));
        await sleep(2500);
        const sent = google.slice(n0);
        const text = decodeURIComponent(sent.map((h) => h.url + '\n' + h.body).join('\n')).toLowerCase();
        for (const w of ['secretword2', '23.0225', '72.5714', 'place=', 'near:', 'show=late']) must(!text.includes(w), `"${w}" reached Google after the address changed (${sent.length} request(s))`);
        const dls = sent.flatMap((h) => [new URL(h.url).searchParams.get('dl'), ...h.body.split('\n').map((x) => new URLSearchParams(x).get('dl'))]).filter(Boolean);
        must(dls.every((d) => !/[?#]/.test(d)), `an address with a query string was sent: ${dls.find((d) => /[?#]/.test(d))}`);
        const names = sent.flatMap((h) => [h.url, ...h.body.split('\n')]).map((x) => /(?:^|[?&])en=([^&]+)/.exec(x)?.[1]).filter(Boolean);
        return `${sent.length} request(s) to Google after two address changes and a scroll (${names.join(', ') || 'no events'}); none carries a query string, a place, coordinates or typed words`;
      });
      await step(T, 'search, outbound link and share are counted without their text', async () => {
        const input = pg.locator('.search input[role="combobox"]');
        await input.click();
        await input.fill('Godhra bypass');
        const want = async (name) => {
          for (let i = 0; i < 60; i++) {
            if (events().includes(name)) return true;
            await sleep(250);
          }
          return false;
        };
        must(await want('site_search'), 'no site_search event');
        await pg.goto(`${GB}/p/${PROJECTS[0]}/`, {waitUntil: 'load'});
        await sleep(800);
        if (ads) {
          const a = await adRan('a project page after Accept');
          must(a.npa === 0, `after Accept the ad script found requestNonPersonalizedAds = ${a.npa}`);
        }
        const host = await ev(pg, () => {
          const a = [...document.querySelectorAll('main a[href^="http"]')].find((x) => x.host !== location.host && x.offsetParent);
          if (!a) return null;
          a.addEventListener('click', (e) => e.preventDefault());
          a.click();
          return a.hostname.replace(/^www\./, '');
        });
        must(host, 'no outside link on the project page');
        must(await want('outbound_click'), 'no outbound_click event');
        const text = all();
        must(!text.includes('godhra'), 'the words typed in the search box reached Google');
        const out = hits.flatMap((h) => [h.url, ...h.body.split('\n')]).find((x) => /en=outbound_click/.test(x)) ?? '';
        const lh = decodeURIComponent(/ep\.link_host=([^&]+)/.exec(out)?.[1] ?? '');
        must(lh === host, `outbound_click host "${lh}" != "${host}"`);
        must(!/ep\.link_url|ep\.link_path/.test(out), 'the outside link\'s address was sent');
        const dls = hits.map((h) => new URL(h.url).searchParams.get('dl')).filter(Boolean);
        must(dls.every((d) => !/[?#]/.test(d)), `an address with a query string was sent: ${dls.find((d) => /[?#]/.test(d))}`);
        // Follow and "Copy link": a count each
        const follow = pg.locator('[data-follow] button').first();
        if (await follow.count()) {
          await follow.scrollIntoViewIfNeeded();
          await follow.click();
          must(await want('follow'), 'no follow event');
        }
        const copy = pg.locator('.share button').first();
        await copy.scrollIntoViewIfNeeded();
        await copy.click();
        must(await want('share'), 'no share event');
        // nothing but the events this site sends on purpose (Google's own automatic ones would mean "enhanced
        // measurement" is on in the property: it must be off, see docs/analytics.md)
        const OURS = new Set(['page_view', 'site_search', 'outbound_click', 'share', 'follow', 'tellus_submit', 'user_engagement', 'session_start', 'first_visit']);
        const extra = [...new Set(events())].filter((e) => !OURS.has(e));
        must(!extra.length, `events this site does not send: ${extra.join(', ')}`);
        const urls = decodeURIComponent(hits.map((h) => h.url + '\n' + h.body).join('\n'));
        must(!/ep\.(link_url|search_term|file_name|form_)/.test(urls), 'a link address, search term or form detail was sent');
        return `site_search (matched only), outbound_click link_host=${lh}, follow, share; ${hits.length} hits, events: ${[...new Set(events())].join(', ')}; none with a query string, typed text or place`;
      });
      await step(T, 'withdrawing consent removes the Google cookies and stops further hits', async () => {
        must((await gaCookies()).length, 'no cookies to remove');
        await pg.locator('.site-foot [data-consent-open]').click();
        await pg.waitForSelector('.consent[data-consent="granted"]', {timeout: 5000});
        await sleep(1200); // let anything already queued leave first
        await pg.locator('[data-consent-btn="reject"]').click();
        await sleep(600);
        const left = await gaCookies();
        must(!left.length, `cookies left: ${left.join(', ')}`);
        const n = hits.length;
        // more activity on this page, then a new page: nothing more may leave
        await ev(pg, () => {
          const a = [...document.querySelectorAll('main a[href^="http"]')].find((x) => x.host !== location.host && x.offsetParent);
          a?.addEventListener('click', (e) => e.preventDefault());
          a?.click();
        });
        await sleep(2500);
        const afterSame = hits.length - n;
        const g0 = google.length;
        await pg.goto(`${GB}/c/${CORRIDOR}/`, {waitUntil: 'load'});
        await sleep(2500);
        let npa = '';
        if (ads) {
          const a = await adRan('a corridor page after withdrawing');
          must(a.npa === 1, `after withdrawing the ad script found requestNonPersonalizedAds = ${a.npa}`);
          npa = ' but the ad script, non-personalised again';
        }
        must(!notAds(g0).length, `requests to Google on the next page: ${notAds(g0)[0]?.url.slice(0, 80)}`);
        must(afterSame === 0, `${afterSame} hit(s) left after withdrawing`);
        must(!(await gaCookies()).length, 'cookies came back');
        return `cookies removed; 0 hits after withdrawing on the same page; 0 requests to Google on the next page${npa}`;
      });
      await step(T, 'no console errors', async () => {
        const errs = [];
        pg.on('pageerror', (e) => errs.push(String(e.message)));
        await pg.goto(`${GB}/privacy/`, {waitUntil: 'load'});
        await sleep(500);
        must(await pg.locator('main [data-consent-open]').count(), 'the privacy page has no "Cookie settings" button');
        must(!(await pg.locator('[data-slot="stats-off"]').count()), 'the privacy page says statistics are off');
        if (ads) {
          must(await pg.locator('main h2#ads').count(), 'the privacy page has no advertising section');
          must(!(await pg.locator('[data-slot="ads-off"]').count()), 'the privacy page says ads are off');
          must((await pg.locator('main a[href="https://www.google.com/settings/ads"]').count()) === 1, "the privacy page does not link Google's ad settings");
          must(await pg.locator('[data-slot="ads-vendors"] a[href="https://www.aboutads.info/choices/"]').count(), 'the privacy page does not say other ad vendors may set cookies, with the aboutads.info opt-out');
        }
        must(!errs.length, errs[0]);
        if (shots) await pg.screenshot({path: join(shots, `privacy-${vp}.png`), fullPage: true});
        return `privacy page: "Cookie settings" button present${ads ? '; the advertising section, ads on' : ''}`;
      });
      await ctx.close();
    }
  } finally {
    server?.kill();
  }
}

// ------------------------------------------------------------------------------------------------ round 4
// State & city road pages (hub, a state list, three kinds of record), the glossary, plain-anchor navigation (no
// navigation payloads: back / forward, scroll restoration and the theme must still hold), the web font on weight-500
// text, the home page's start block, /changes/ filters, the highways index, "where to go next" on every page type,
// the status-source note, planned fast-train lines and station names on a phone.
async function auditRound4(vp) {
  const roads = existsSync(join(APP, '.data/roads.json')) ? JSON.parse(readFileSync(join(APP, '.data/roads.json'), 'utf8')) : {rows: [], states: []};
  const built = (path) => existsSync(join(EXPORT, path.replace(/^\//, ''), 'index.html'));
  const ctx = await newCtx(vp);
  const requests = [];
  ctx.on('request', (r) => requests.push(r.url()));
  const page = async (label, path) => {
    const T = {page: label, vp, path};
    T.pg = await open(ctx, path);
    return T;
  };
  const one = (T) => ev(T.pg, () => ({h1: [...document.querySelectorAll('h1')].map((h) => h.textContent.trim()), next: [...document.querySelectorAll('[data-slot="next-steps"] a')].map((a) => a.getAttribute('href')), crumbs: [...document.querySelectorAll('.crumbs a')].map((a) => a.getAttribute('href'))}));
  const nextOk = async (T) => {
    const a = await one(T);
    must(a.h1.length === 1, `${a.h1.length} h1`);
    must(a.next.length >= 1, 'no "where to go next" links');
    for (const h of a.next) must(built(h.split(/[?#]/)[0]), `next step ${h} is not a built page`);
    return a;
  };

  // ---- state & city roads
  if (roads.rows.length) {
    const T = await page('state roads hub', '/highways/state-roads/');
    await step(T, 'hub: heading, list loads, search and filters change it, rows link to record pages', async () => {
      const a = await nextOk(T);
      must(a.crumbs.includes('/highways/'), 'no breadcrumb to Highways');
      must(await waitFor(T.pg, () => document.querySelectorAll('[data-slot="road-list"] .f-rows li').length > 0, null, 15000), 'list did not load');
      const count = () => ev(T.pg, () => document.querySelector('[data-slot="road-list"] .f-bar-count')?.textContent.trim() ?? '');
      const c0 = await count();
      must(c0.includes(String(roads.rows.length)), `count line "${c0}" does not give ${roads.rows.length}`);
      const input = T.pg.locator('[data-slot="road-list"] input[type="search"]');
      await input.fill('zzzz-no-such-road');
      must(await waitFor(T.pg, () => !document.querySelector('[data-slot="road-list"] .f-rows li'), null, 3000), 'a nonsense search still lists rows');
      must((await T.pg.locator('[data-slot="road-list"] .f-list-msg').count()) > 0, 'no "nothing matches" message');
      await input.fill('');
      const sel = T.pg.locator('[data-slot="road-list"] select[aria-label="' + EN.rail.filter_state + '"]');
      const st = roads.states.find((x) => x.name && x.n < roads.rows.length);
      await sel.selectOption(st.name);
      must(await waitFor(T.pg, (c) => (document.querySelector('[data-slot="road-list"] .f-bar-count')?.textContent.trim() ?? '') !== c, c0, 3000), 'state filter did not change the count');
      const hrefs = await ev(T.pg, () => [...document.querySelectorAll('[data-slot="road-list"] .f-rows a.f-row')].map((x) => x.getAttribute('href')));
      must(hrefs.length && hrefs.every((h) => /^\/s\/[^/]+\/$/.test(h)), `rows do not link to /s/: ${hrefs[0]}`);
      for (const h of hrefs.slice(0, 5)) must(built(h), `${h} is not built`);
      const chips = await ev(T.pg, () => [...document.querySelectorAll('main .state-chips a[href^="/highways/state-roads/"]')].length);
      must(chips === roads.states.length, `${chips} state links for ${roads.states.length} states`);
      return `${c0}; ${st.name}: ${await count()}`;
    });
    if (vp === 'phone') await hscrollCheck(T);
    await r3shot(T.pg, `r4-state-roads-hub-${vp}`);
    await commonChecks(T, ctx);
    await T.pg.close();

    const st = [...roads.states].filter((x) => x.name).sort((a, b) => b.n - a.n)[0];
    const T2 = await page('state roads list', `/highways/state-roads/${st.slug}/`);
    await step(T2, `state list (${st.name}): every record of the state is a plain link`, async () => {
      const a = await nextOk(T2);
      must(a.h1[0].includes(st.name), `h1 "${a.h1[0]}"`);
      const links = await ev(T2.pg, () => [...document.querySelectorAll('main .b-list a.b-row')].map((x) => x.getAttribute('href')));
      const want = roads.rows.filter((r) => r.st === st.name).map((r) => `/s/${r.id}/`);
      const missing = want.filter((h) => !links.includes(h));
      must(!missing.length, `${missing.length} of ${want.length} records not linked, e.g. ${missing[0]}`);
      return `${links.length} links`;
    });
    if (vp === 'phone') await hscrollCheck(T2);
    await commonChecks(T2, ctx);
    await T2.pg.close();

    const withLine = roads.rows.find((r) => r.r);
    const noLine = roads.rows.find((r) => !r.r && r.cr);
    const usd = roads.rows.find((r) => r.usd && !r.cr);
    for (const [kind, r] of [['with a mapped line', withLine], ['no route mapped', noLine], ['US$ programme', usd]]) {
      if (!r) continue;
      const T3 = await page(`state road record (${kind})`, `/s/${r.id}/`);
      await step(T3, `record page (${kind}): frame, where it stands, sources, honest notes`, async () => {
        const a = await nextOk(T3);
        must(a.crumbs.includes('/highways/state-roads/'), 'no breadcrumb to the hub');
        const g = await ev(T3.pg, () => ({
          facts: document.querySelectorAll('.f-facts .f-fact').length,
          // a row per step with something to show, plus the steps named once in the folded line under the list
          stands: document.querySelectorAll('[data-slot="where-it-stands"] ol > li').length + [...document.querySelectorAll('[data-slot="where-it-stands"] [data-slot="ms-folded"] [data-fold]')].reduce((n, e) => n + (e.textContent.split(':').slice(1).join(':').split(',').filter((x) => x.trim()).length), 0),
          map: !!document.querySelector('.f-map, .w2-map'),
          noRoute: !!document.querySelector('[data-slot="road-notes"] [data-note="no-route"]'),
          approx: !!document.querySelector('[data-slot="road-notes"] [data-note="approx"]'),
          sources: [...document.querySelectorAll('#s-sources a[href^="http"]')].length,
          text: document.querySelector('main').innerText,
          usd: !!document.querySelector('[data-slot="usd"]'),
        }));
        must(g.facts >= 3, `${g.facts} key facts`);
        must(g.stands >= 5, `the milestones tracker gives ${g.stands} steps (rows + folded)`);
        must(g.sources >= 1, 'no source link in the Sources fold');
        if (r.r) must(g.map, 'a mapped record shows no map');
        else must(!g.map && g.noRoute, 'a record with no route must say so and show no empty map');
        if (r.r === 'approx') must(g.approx, 'an approximate line is not called approximate');
        if (r.usd && !r.cr) {
          must(/US\$\s?[\d,.]+ million/.test(g.text), 'the US$ figure is not shown as published');
          must(g.usd, 'no US$ block in the cost fold');
          must(!/US\$[^.]*₹|₹[^.]*\(US\$/.test(g.text.split('\n').find((l) => /US\$/.test(l)) ?? ''), 'a US$ figure appears converted to rupees');
        }
        return `${g.facts} facts, ${g.stands} steps, ${g.sources} source links${r.r ? ', map' : ', no map + note'}`;
      });
      if (r.r) await step(T3, 'map renders', () => mapReady(T3.pg));
      if (vp === 'phone') await hscrollCheck(T3);
      await r3shot(T3.pg, `r4-state-road-${kind.replace(/\W+/g, '-')}-${vp}`);
      await commonChecks(T3, ctx, {links: kind === 'with a mapped line'});
      await T3.pg.close();
    }
  }

  // ---- glossary
  {
    const T = await page('glossary', '/glossary/');
    await step(T, 'glossary: every word has an anchor, the jump links land on it, the footer links here', async () => {
      await nextOk(T);
      const g = await ev(T.pg, () => ({ids: [...document.querySelectorAll('[data-slot="glossary"] > div')].map((d) => d.id), jumps: [...document.querySelectorAll('.gl-jump a')].map((a) => a.getAttribute('href')), foot: !!document.querySelector('.site-foot a[href="/glossary/"]')}));
      must(g.ids.length >= 20, `${g.ids.length} words`);
      must(new Set(g.ids).size === g.ids.length && g.ids.every((i) => /^term-[a-z-]+$/.test(i)), 'ids not unique or malformed');
      must(g.jumps.length === g.ids.length && g.jumps.every((h) => g.ids.includes(h.slice(1))), 'a jump link has no target');
      must(g.foot, 'the footer does not link to /glossary/');
      await T.pg.goto(BASE + '/glossary/#' + g.ids[g.ids.length - 1], {waitUntil: 'load'});
      await sleep(500);
      const vis = await ev(T.pg, (id) => { const r = document.getElementById(id).getBoundingClientRect(); return r.top >= 0 && r.top < innerHeight; }, g.ids[g.ids.length - 1]);
      must(vis, 'a deep link to a word does not land on it');
      return `${g.ids.length} words`;
    });
    if (vp === 'phone') await hscrollCheck(T);
    await commonChecks(T, ctx);
    await T.pg.close();
    const T2 = await page('glossary popover', `/p/${PROJECTS[0]}/`);
    await step(T2, 'a word popover links to its glossary entry', async () => {
      const hrefs = await ev(T2.pg, () => [...document.querySelectorAll('.gloss a.gloss-all')].map((a) => a.getAttribute('href')));
      must(hrefs.length > 0, 'no popover has an "all words" link');
      const ids = new Set((await (await ctx.request.get(BASE + '/glossary/')).text()).match(/id="term-[a-z-]+"/g).map((x) => x.slice(4, -1)));
      const bad = hrefs.filter((h) => !/^\/glossary\/#term-/.test(h) || !ids.has(h.split('#')[1]));
      must(!bad.length, `no such glossary entry: ${bad[0]}`);
      return `${hrefs.length} popovers`;
    });
    await T2.pg.close();
  }

  // ---- navigation without payload files: links, back / forward, scroll, theme
  {
    const T = await page('navigation', '/highways/');
    await step(T, 'links load whole pages: back / forward, scroll position and the theme survive; no payload is requested', async () => {
      const pg = T.pg;
      must(!existsSync(join(EXPORT, 'highways', 'index.txt')) && !existsSync(join(EXPORT, 'p', PROJECTS[0], 'index.txt')), 'the export still ships index.txt navigation payloads');
      if (!(await pg.locator('.tsw-opt[data-k="dark"]').first().isVisible())) await press(T, pg.locator('.bar-more-btn'));
      await press(T, pg.locator('.tsw-opt[data-k="dark"]').first());
      await sleep(700);
      if (await pg.locator('.bar-more[data-open]').count()) await pg.keyboard.press('Escape');
      must((await ev(pg, () => document.documentElement.dataset.theme)) === 'dark', 'could not switch to dark');
      const link = pg.locator('#b-states').locator('xpath=..').locator('a.chip-btn').nth(8);
      await link.scrollIntoViewIfNeeded();
      await ev(pg, () => window.__audit.scrollBy(0, 120));
      await sleep(300);
      const y0 = await ev(pg, () => Math.round(window.__audit.y()));
      const href = await link.getAttribute('href');
      await Promise.all([pg.waitForURL((u) => u.pathname === href, {timeout: 15000}), press(T, link)]);
      await pg.waitForLoadState('load');
      must((await ev(pg, () => document.querySelectorAll('h1').length)) === 1, 'no page after following a link');
      must((await ev(pg, () => document.documentElement.dataset.theme)) === 'dark', 'the theme was lost on the next page');
      must((await ev(pg, () => Math.round(window.__audit.y()))) < 50, 'a new page did not start at its top');
      await pg.goBack({waitUntil: 'load'});
      await sleep(700);
      must(new URL(pg.url()).pathname === '/highways/', `back went to ${pg.url()}`);
      const y1 = await ev(pg, () => Math.round(window.__audit.y()));
      must(y0 > 100 && Math.abs(y1 - y0) < 80, `scroll position not restored on back: was ${y0}, now ${y1}`);
      must((await ev(pg, () => document.documentElement.dataset.theme)) === 'dark', 'the theme was lost on back');
      await pg.goForward({waitUntil: 'load'});
      must(new URL(pg.url()).pathname === href, `forward went to ${pg.url()}`);
      const payload = requests.filter((u) => /index\.txt|[?&]_rsc=/.test(u));
      must(!payload.length, `${payload.length} navigation payload request(s), e.g. ${payload[0]}`);
      if (!(await pg.locator('.tsw-auto').first().isVisible())) await press(T, pg.locator('.bar-more-btn'));
      await press(T, pg.locator('.tsw-auto').first());
      return `${href}: back to scroll ${y1} (was ${y0}), theme kept`;
    });
    await T.pg.close();
  }

  // ---- fonts: text at weight 500 must be Barlow, not the local fallback
  {
    const T = await page('fonts', '/highways/');
    await step(T, 'weight-500 text (header nav) is set in Barlow: no symbol-only face claims a weight Barlow lacks', async () => {
      const f = await ev(T.pg, async () => {
        await document.fonts.ready;
        const faces = [...document.fonts].filter((x) => /^["']?Barlow( Condensed)?["']?$/.test(x.family)).map((x) => ({family: x.family.replace(/["']/g, ''), weight: x.weight, range: x.unicodeRange}));
        const full = faces.filter((x) => /U\+0-10FFFF/i.test(x.range));
        const partial = faces.filter((x) => !/U\+0-10FFFF/i.test(x.range));
        // a partial (symbols) face must carry exactly the weight of a full face of the same family
        const bad = partial.filter((p) => !full.some((q) => q.family === p.family && q.weight === p.weight)).map((p) => `${p.family} ${p.weight}`);
        // and the nav's width must match Barlow's, not the fallback's
        const el = document.querySelector('.head-link');
        const cs = getComputedStyle(el);
        const c = document.createElement('canvas').getContext('2d');
        const w = (fam) => ((c.font = `${cs.fontWeight} ${cs.fontSize} ${fam}`), c.measureText(el.textContent).width);
        return {bad, weight: cs.fontWeight, real: el.getBoundingClientRect().width, barlow: w('Barlow'), fallback: w('"Barlow Fallback"'), n: faces.length};
      });
      must(!f.bad.length, `symbol faces with no matching Barlow weight: ${f.bad.join(', ')}`);
      must(f.n >= 5, `${f.n} Barlow faces registered`);
      return `${f.n} faces; nav weight ${f.weight}`;
    });
    await T.pg.close();
  }

  // ---- home: the answer first, then one start block; the site says once (in the footer) that it is independent
  {
    const T = await page('home start', '/');
    await mapReady(T.pg);
    await step(T, 'home leads with the headline; search and "Use my location" come straight after it; independence is said once, in the footer', async () => {
      const g = await ev(T.pg, () => {
        const top = (sel) => { const e = document.querySelector(sel); return e ? Math.round(e.getBoundingClientRect().top + scrollY) : null; };
        return {foot: document.querySelector('.site-foot')?.textContent ?? '', body: document.body.innerText, yH1: top('.hero h1'), ySearch: top('.hero .search input'), yNear: top('.hero .near-btn'), yMetro: top('.hero-metro'), map: !!document.querySelector('.stage canvas, .stage .maplibregl-map'), h1: document.querySelector('.hero h1').textContent, hl: document.querySelector('.lm-hl')?.textContent ?? '', yHl: top('.lm-hl'), vh: innerHeight};
      });
      // the living map (01-Dec-2026, docs/redesign/ui-ux-redesign.md): the h1 is the journey, "Find infrastructure
      // projects near you"; the late count follows the search block
      must(/\d/.test(g.h1) || (g.h1 === EN.home.find_title && /\d/.test(g.hl) && g.yHl > g.yNear), 'the headline number is gone');
      must(g.yH1 < g.ySearch && g.ySearch < g.yNear, `order is wrong: h1 ${g.yH1}, search ${g.ySearch}, location ${g.yNear}`);
      must(g.yMetro === null || g.yMetro > g.yNear, 'the metro sentence still sits between the headline and the search box');
      must(g.ySearch < g.vh * 0.72, `the search box starts at ${g.ySearch}px of a ${g.vh}px screen`);
      must(g.foot.includes(EN.site.footer), 'the footer does not say the site is independent');
      must(g.body.split(EN.site.footer).length === 2, 'the independence line appears more than once');
      must(g.map, 'no map on the page');
      return `search box at ${g.ySearch}px of ${g.vh}`;
    });
    await r3shot(T.pg, `r4-home-top-${vp}`);
    await T.pg.close();
  }

  // ---- /changes/: filters
  {
    const T = await page('changes filters', '/changes/');
    await step(T, '/changes/: starts on status and contract changes, "New tenders" and the state filter change the list', async () => {
      await nextOk(T);
      const types = () => ev(T.pg, () => [...document.querySelectorAll('.chg-list:not(.chg-reported) li')].map((li) => li.dataset.type));
      const t0 = await types();
      const hasMain = (await T.pg.locator('.chg-bar [data-show="main"]').count()) > 0;
      if (hasMain) must(t0.length && t0.every((x) => x !== 'tender'), 'the default list shows tenders');
      must((await T.pg.locator('.chg-month h2').count()) >= 1, 'no month heading');
      if (await T.pg.locator('.chg-bar [data-show="tender"]').count()) {
        await press(T, T.pg.locator('.chg-bar [data-show="tender"]'));
        await sleep(300);
        const t1 = await types();
        must(t1.every((x) => x === 'tender'), '"New tenders" lists other entries');
        must(/show=tender/.test(T.pg.url()), 'the filter is not in the address');
      }
      await press(T, T.pg.locator('.chg-bar [data-show="all"]'));
      await sleep(300);
      const all = (await ev(T.pg, () => document.querySelector('.chg-browse .f-bar-count')?.textContent.trim())) ?? '';
      const sel = T.pg.locator('.chg-state select');
      let stateMsg = 'one state only';
      if (await sel.count()) {
        const v = await ev(T.pg, () => document.querySelector('.chg-state select').options[1].value);
        await sel.selectOption(v);
        await sleep(300);
        const now = (await ev(T.pg, () => document.querySelector('.chg-browse .f-bar-count')?.textContent.trim())) ?? '';
        must(now !== all, 'the state filter did not change the count');
        stateMsg = `${v}: ${now}`;
      }
      const h = await ev(T.pg, () => document.documentElement.scrollHeight);
      must(h < 16000, `the page is ${h}px tall`);
      return `${t0.length} shown first; all: ${all}; ${stateMsg}`;
    });
    await T.pg.close();
  }

  // ---- highways index and a state list
  {
    const T = await page('highways index', '/highways/');
    await step(T, '/highways/: jump links, "Go to an NH number", state & city roads above the corridor list, folded long lists', async () => {
      const a = await nextOk(T);
      const g = await ev(T.pg, () => {
        const top = (sel) => { const e = document.querySelector(sel); return e ? Math.round(e.getBoundingClientRect().top + scrollY) : null; };
        return {jump: [...document.querySelectorAll('[data-slot="jump"] a')].map((x) => x.getAttribute('href')), yRoads: top('[data-slot="state-roads-link"]'), yCorr: top('#b-corridors'), nhAll: document.querySelectorAll('[data-slot="nh-all"] a').length, corrAll: document.querySelectorAll('[data-slot="corridors-all"] a').length, h: document.documentElement.scrollHeight};
      });
      must(g.jump.length >= 3 && g.jump.every((h) => h.startsWith('#')), 'no jump links');
      for (const h of g.jump) must(await ev(T.pg, (id) => !!document.getElementById(id), h.slice(1)), `jump link ${h} has no target`);
      if (roads.rows.length) must(g.yRoads !== null && g.yRoads < g.yCorr, 'state & city roads sits below the corridor list');
      must(g.nhAll >= 20 && g.corrAll >= 20, `folded lists lost their links (NH ${g.nhAll}, corridors ${g.corrAll})`);
      if (vp === 'phone') must(g.h < 9000, `the page is ${g.h}px tall on a phone`);
      const nh = await ev(T.pg, () => document.querySelector('[data-slot="nh-all"] a')?.getAttribute('href'));
      const n = /nh-(\w+)\/$/.exec(nh)[1];
      await T.pg.locator('[data-slot="nh-jump"] input').fill('NH ' + n);
      await Promise.all([T.pg.waitForURL((u) => u.pathname === nh, {timeout: 15000}), T.pg.locator('[data-slot="nh-jump"] button[type="submit"]').click()]);
      const b = await nextOk(T);
      return `${g.h}px tall; "NH ${n}" -> ${nh} (${b.h1[0]})`;
    });
    await T.pg.close();
    const state = existsSync(join(EXPORT, 'highways', 'gujarat')) ? 'gujarat' : readdirSync(join(EXPORT, 'highways')).find((f) => !f.includes('.') && !/^(nh|ne)-|^state-roads$/.test(f));
    const T2 = await page('highways state', `/highways/${state}/`);
    await step(T2, 'state list: what is being built comes first, late ones on top; NH jump links; next steps', async () => {
      await nextOk(T2);
      const g = await ev(T2.pg, () => {
        const sec = document.querySelector('[data-slot="being-built"]');
        const first = document.querySelector('main section.b-group');
        return {has: !!sec, isFirst: sec === first, metas: sec ? [...sec.querySelectorAll('.b-meta > span:first-child')].map((x) => x.className) : [], jump: [...document.querySelectorAll('[data-slot="jump"] a')].map((x) => x.getAttribute('href'))};
      });
      if (!g.has) return 'nothing being built in this state';
      must(g.isFirst, '"Being built now" is not the first list');
      const lastLate = g.metas.lastIndexOf('is-late'), firstOn = g.metas.findIndex((c) => c !== 'is-late');
      must(firstOn === -1 || lastLate < firstOn, 'late projects are not on top');
      for (const h of g.jump) must(await ev(T2.pg, (id) => !!document.getElementById(id), h.slice(1)), `jump link ${h} has no target`);
      return `${g.metas.length} being built (${g.metas.filter((c) => c === 'is-late').length} late), ${g.jump.length} jump links`;
    });
    if (vp === 'phone') await hscrollCheck(T2);
    await commonChecks(T2, ctx, {links: false});
    await T2.pg.close();
  }

  // ---- NH pages from MoRTH's list of national highways (contract 2.20): every NH has a page, also those no project
  // record names; a page with only its number and states is noindex (src/lib/nh.ts nhThin, docs/seo.md)
  {
    const browse = existsSync(join(APP, '.data/browse.json')) ? JSON.parse(readFileSync(join(APP, '.data/browse.json'), 'utf8')) : {nhs: []};
    const nhData = existsSync(join(APP, '.data/nh.json')) ? JSON.parse(readFileSync(join(APP, '.data/nh.json'), 'utf8')) : {rows: {}};
    const off = (x) => nhData.rows[x.nh] ?? null;
    const isBuilt = (x) => built(`/highways/${x.slug}/`);
    const none = browse.nhs.filter((x) => !x.n && isBuilt(x));
    const withTenders = none.filter((x) => off(x)?.route && (off(x)?.tenders.length ?? 0) >= 2).sort((a, b) => off(b).tenders.length - off(a).tenders.length)[0];
    const thin = none.find((x) => !off(x)?.route && !off(x)?.km && !off(x)?.tenders.length);
    const busy = browse.nhs.find((x) => x.nh === '48' && isBuilt(x)) ?? browse.nhs.filter((x) => x.n && off(x)?.route && isBuilt(x)).sort((a, b) => b.n - a.n)[0];
    const facts = (T) =>
      ev(T.pg, () => {
        const about = document.querySelector('[data-slot="nh-about"]');
        return {
          robots: document.querySelector('meta[name="robots"]')?.getAttribute('content') ?? '',
          none: document.querySelector('[data-slot="nh-none"]')?.textContent.trim() ?? '',
          route: about?.querySelector('blockquote.nh-route')?.textContent.trim() ?? '',
          srcs: [...(about?.querySelectorAll('a.src') ?? [])].map((a) => a.getAttribute('href')),
          states: [...(about?.querySelectorAll('.nh-states li') ?? [])].map((li) => li.textContent.trim()),
          stateLinks: [...(about?.querySelectorAll('.nh-states a') ?? [])].map((a) => a.getAttribute('href')),
          tenders: document.querySelectorAll('[data-slot="nh-tenders"] [data-slot="tender-row"]').length,
          tenderCount: document.querySelector('[data-slot="nh-tenders"] [data-slot="tenders-count"]')?.textContent.trim() ?? '',
          projects: document.querySelectorAll('main .b-list a.b-row[href^="/p/"]').length,
          // (the living-map layout holds the sections in its text column: .w2-head / .w2-body)
          order: [...document.querySelectorAll('main > section, main > div[data-slot], main > p[data-slot], main .w2-live > div > section, main .w2-live > div > div[data-slot], main .w2-live > div > p[data-slot]')].map((e) => e.dataset.slot || e.className),
        };
      });
    if (none.length) {
      const T = await page('highways index NH list', '/highways/');
      await step(T, '/highways/: the NHs with no project record are a folded list of plain links to their pages', async () => {
        const g = await ev(T.pg, () => [...document.querySelectorAll('[data-slot="nh-none"] a')].map((a) => a.getAttribute('href')));
        must(g.length === none.length, `${g.length} links for ${none.length} NHs with no project`);
        for (const h of g.slice(0, 5)) must(built(h), `${h} is not built`);
        return `${g.length} NHs with no project record`;
      });
      await T.pg.close();
    }
    if (withTenders) {
      const o = off(withTenders);
      const T = await page('NH page, no project', `/highways/${withTenders.slug}/`);
      await step(T, `${withTenders.label} (no project record): says so, quotes MoRTH's route with its source, lists its states and live tenders; indexed`, async () => {
        await nextOk(T);
        const f = await facts(T);
        must(!/noindex/.test(f.robots), `robots "${f.robots}"`);
        must(f.none.includes(withTenders.label) && /no project record/i.test(f.none), `no "no project record" line ("${f.none}")`);
        must(f.route.replace(/^“|”$/g, '') === o.route, 'the route is not MoRTH\'s text word for word');
        must(f.srcs.length >= 2 && f.srcs.every((h) => /^https:\/\/[a-z.]*(morth|nhai)\.gov\.in\//.test(h)), `source links: ${f.srcs.join(', ')}`);
        must(f.states.length === o.states.length, `${f.states.length} states shown for ${o.states.length}`);
        for (const h of f.stateLinks) must(built(h), `state link ${h} is not built`);
        must(f.tenders === Math.min(8, o.tenders.length) && new RegExp(`\\b${o.tenders.length}$`).test(f.tenderCount), `${f.tenders} tender rows, count "${f.tenderCount}", for ${o.tenders.length}`);
        must(f.projects === 0, `${f.projects} project links`);
        return `${f.states.length} states, ${o.tenders.length} tenders, sources ${f.srcs.length}`;
      });
      if (vp === 'phone') await hscrollCheck(T);
      await r3shot(T.pg, `nh-none-${vp}`, {fullPage: true});
      await commonChecks(T, ctx, {links: vp === 'desktop'});
      await T.pg.close();
    }
    if (thin) {
      const T = await page('NH page, thin', `/highways/${thin.slug}/`);
      await step(T, `${thin.label} (only its number and states): kept for readers, noindex, not in the sitemap`, async () => {
        await nextOk(T);
        const f = await facts(T);
        must(/noindex/.test(f.robots) && /follow/.test(f.robots), `robots "${f.robots}"`);
        must(/no project record/i.test(f.none), `no "no project record" line ("${f.none}")`);
        must(f.states.length >= 1 && !f.route && f.tenders === 0, `states ${f.states.length}, route "${f.route.slice(0, 40)}", tenders ${f.tenders}`);
        const sm = readdirSync(join(EXPORT, 'sitemaps')).filter((x) => x.endsWith('.xml')).map((x) => readFileSync(join(EXPORT, 'sitemaps', x), 'utf8')).join('');
        must(!sm.includes(`/highways/${thin.slug}/<`), 'listed in the sitemap');
        return f.states.join(', ');
      });
      if (vp === 'phone') await hscrollCheck(T);
      await T.pg.close();
    }
    if (busy && off(busy)) {
      const T = await page('NH page, projects', `/highways/${busy.slug}/`);
      await step(T, `${busy.label} (projects): the project lists come first, then MoRTH's route and states, then the tenders that name it`, async () => {
        await nextOk(T);
        const f = await facts(T);
        must(f.projects >= Math.min(busy.n, 1), 'no project links');
        must(!/noindex/.test(f.robots), `robots "${f.robots}"`);
        must(!f.none, 'says "no project record" on a page with projects');
        must(f.route && f.srcs.length >= 1, 'no route or no source');
        const i = f.order.indexOf('nh-about');
        must(i > 0 && f.order.slice(0, i).some((c) => /b-group|being-built/.test(c)), `the NH facts sit above the projects (${f.order.join(' > ')})`);
        if (off(busy).tenders.length) must(f.tenders >= 1, 'no tender rows');
        return `${f.projects} project links, ${f.states.length} states, ${f.tenders} tender rows shown`;
      });
      if (vp === 'phone') await hscrollCheck(T);
      await r3shot(T.pg, `nh-busy-${vp}`, {fullPage: true});
      await T.pg.close();
    }
    // a state hub links the NHs through it that no project of the state names
    const hubState = withTenders && off(withTenders).states.map((s) => s.toLowerCase().replace(/&/g, ' and ').replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '')).find((s) => built(`/state/${s}/`));
    if (hubState) {
      const T = await page('state hub NH list', `/state/${hubState}/`);
      await step(T, `/state/${hubState}/: "By NH number" also links ${withTenders.label}, which no project there names`, async () => {
        const hrefs = await ev(T.pg, () => [...document.querySelectorAll('[data-slot="hub-nh"] a')].map((a) => a.getAttribute('href')));
        must(hrefs.includes(`/highways/${withTenders.slug}/`), `no link to /highways/${withTenders.slug}/ among ${hrefs.length}`);
        return `${hrefs.length} NH links`;
      });
      await T.pg.close();
    }
    if (!none.length) notes.push('NH pages: no built page of an NH with no project record; the NH checks did not run');
  }

  // ---- "where to go next" on every page type; About's form; the 404's lists
  for (const [label, path] of [['project', `/p/${PROJECTS[0]}/`], ['corridor', `/c/${CORRIDOR}/`], ['metro line', `/m/${METRO_LINE}/`], ['rail project', `/r/${RAILS[0]}/`], ['rail state', '/rail/gujarat/'], ['tenders state', '/tenders/gujarat/'], ['about', '/about/']]) {
    if (!built(path)) continue;
    const T = await page('next steps: ' + label, path);
    await step(T, 'the page ends with where to go next', async () => (await nextOk(T)).next.join(' '));
    if (label === 'about')
      await step(T, 'About: the report form is open, with its jump links', async () => {
        const g = await ev(T.pg, () => ({open: !!document.querySelector('.about-tellus details[open]'), area: !!document.querySelector('.about-tellus textarea'), jump: [...document.querySelectorAll('.b-jump a')].map((a) => a.getAttribute('href'))}));
        must(g.open && g.area, 'the report form is folded away');
        for (const h of g.jump) must(await ev(T.pg, (id) => !!document.getElementById(id), h.slice(1)), `jump link ${h} has no target`);
        return `${g.jump.length} jump links`;
      });
    await T.pg.close();
  }
  {
    const T = await page('not found lists', '/this-page-does-not-exist/');
    await step(T, 'the 404 page also offers state & city roads, what changed and the glossary', async () => {
      const links = await ev(T.pg, () => [...document.querySelectorAll('main a')].map((a) => a.getAttribute('href')));
      for (const h of ['/highways/state-roads/', '/changes/', '/glossary/', '/']) must(links.includes(h), `no link to ${h}`);
    });
    await T.pg.close();
  }

  // ---- a status read from another source names it
  {
    let id = null;
    const dir = join(APP, '.data/projects');
    for (const f of existsSync(dir) ? readdirSync(dir) : []) {
      if (!/^(nhidcl|morth)-/.test(f) || !existsSync(join(EXPORT, 'p', f.replace(/\.json$/, ''), 'index.html'))) continue;
      const p = JSON.parse(readFileSync(join(dir, f), 'utf8'));
      if (p.status_from?.label && !p.lead) {
        id = p.id;
        break;
      }
    }
    if (id) {
      const T = await page('status source', `/p/${id}/`);
      await step(T, 'a status taken from another source says which (NHIDCL\'s monthly report)', async () => {
        const txt = await ev(T.pg, () => [...document.querySelectorAll('.f-facts .f-fact')].find((f) => f.querySelector('dt')?.textContent.trim() === 'Status')?.innerText ?? '');
        must(/monthly/i.test(txt) && /NHIDCL/.test(txt), `the Status tile reads "${txt.replace(/\s+/g, ' ').slice(0, 160)}"`);
        return txt.replace(/\s+/g, ' ').slice(0, 120);
      });
      await T.pg.close();
    } else notes.push('round 4: no built page carries status_from; the status-source check did not run');
  }

  // ---- map: planned fast trains dashed and in the key
  {
    const T = await page('fast trains planned', '/?mode=rail'); // fast trains are in the Rail (and All) mode
    await mapReady(T.pg);
    await homeSettled(T.pg);
    await step(T, 'planned (study-stage) fast-train corridors have their own dashed layer and a key entry', async () => {
      must(await waitFor(T.pg, () => window.__audit.layersLoaded(['ft-line', 'ft-plan']), null, 15000), 'no ft-plan layer');
      const g = await ev(T.pg, () => {
        const m = window.__audit.map();
        const seen = new Map();
        for (const f of m.querySourceFeatures('fast')) seen.set(f.properties.id, [f.properties.st, f.properties.p]);
        const feats = [...seen.values()];
        return {dash: m.getPaintProperty('ft-plan', 'line-dasharray'), feats, key: [...document.querySelectorAll('.line-key li')].map((li) => li.textContent.trim())};
      });
      must(Array.isArray(g.dash) && g.dash.length >= 2, 'ft-plan is not dashed');
      const planned = g.feats.filter(([st]) => st === 'dpr' || st === 'announced');
      if (g.feats.length) must(planned.every(([, p]) => p === 1) && g.feats.filter(([st]) => st !== 'dpr' && st !== 'announced' && st !== 'awaiting_approval' && st !== 'proposed').every(([, p]) => p === 0), 'planned flag does not follow the status');
      must(g.key.some((k) => k === EN.home.linekey.fast_plan), 'no key entry for planned fast trains');
      return `${planned.length} planned of ${g.feats.length} lines`;
    });
    await T.pg.close();
  }

  // ---- metro line page on a phone: station names at high zoom
  if (vp === 'phone') {
    const T = await page('station names', `/m/${METRO_LINE}/`);
    await mapReady(T.pg);
    await step(T, 'phone: zoomed in, at least half the stations in view are named and no two names overlap', async () => {
      await showMap(T.pg);
      // let the opening fit finish: a tap on "+" during it would stop the camera short
      await sleep(2500);
      await idle(T.pg);
      const z0 = await ev(T.pg, () => window.__audit.map().getZoom());
      const plus = T.pg.locator('.map-tools button').first();
      for (let i = 0; i < Math.max(1, Math.round(11.5 - z0)); i++) {
        await plus.tap();
        await sleep(1500);
      }
      // the buttons step a whole zoom level from wherever the page's framing left the camera: settle on 11.5 itself,
      // the view this check was written for (about the city centre's stations)
      await ev(T.pg, () => {
        const m = window.__audit.map();
        if (Math.abs(m.getZoom() - 11.5) > 0.15) m.jumpTo({zoom: 11.5});
      });
      await sleep(800);
      await idle(T.pg);
      const g = await ev(T.pg, () => {
        const m = window.__audit.map();
        const stations = m.queryRenderedFeatures({layers: ['ov-pts']}).length;
        const boxes = [...document.querySelectorAll('.ml-stn')].filter((e) => getComputedStyle(e).opacity !== '0').map((e) => e.querySelector('.ml-t').getBoundingClientRect());
        let overlap = 0;
        for (let i = 0; i < boxes.length; i++) for (let j = i + 1; j < boxes.length; j++) if (boxes[i].left < boxes[j].right && boxes[j].left < boxes[i].right && boxes[i].top < boxes[j].bottom && boxes[j].top < boxes[i].bottom) overlap++;
        return {stations, names: boxes.length, overlap, zoom: m.getZoom().toFixed(1)};
      });
      must(g.overlap === 0, `${g.overlap} pairs of station names overlap`);
      must(g.stations >= 4, `only ${g.stations} stations in view at zoom ${g.zoom}: the check did not reach a zoomed-in view`);
      // the bar: at least half the stations in view (those under the map's buttons or at its edge cannot take a name);
      // before the corner anchors and the taller map this view named 4 of 11
      must(g.names >= Math.min(g.stations, Math.max(5, Math.ceil(g.stations * 0.5))), `${g.names} of ${g.stations} stations in view are named at zoom ${g.zoom}`);
      return `${g.names} of ${g.stations} named at zoom ${g.zoom}`;
    });
    await r3shot(T.pg, 'r4-station-names-phone');
    await T.pg.close();
  }
  await ctx.close();
}


// ------------------------------------------------------------------------------------------------ languages (i18n)
// Only on an export built with other languages (NEXT_PUBLIC_LOCALES, docs/i18n/site.md): the switcher keeps the
// reader on the same page; Hindi pages render in Devanagari with the machine-translation notice and no sideways
// scroll; a long-tail page and a builder page re-render in Hindi in place, with <html lang> and the title (and the
// project's Tell-us report says so); Tamil, the longest
// language, does not overflow its tiles. I18N_SHOTS=<dir> also saves the review screenshots there.
const LANG_DIRS = ['hi', 'bn', 'mr', 'te', 'ta', 'gu'].filter((l) => existsSync(join(EXPORT, l, 'index.html')));
const I18N_SHOTS = env.I18N_SHOTS ? resolve(env.I18N_SHOTS) : null;
const firstIn = (dir, wanted) => {
  const have = existsSync(join(EXPORT, dir)) ? readdirSync(join(EXPORT, dir)).filter((x) => !x.includes('.')) : [];
  return wanted.find((x) => have.includes(x)) ?? have.sort()[0] ?? null;
};
const SCRIPT_RE = {hi: /[ऀ-ॿ]/, mr: /[ऀ-ॿ]/, bn: /[ঀ-৿]/, gu: /[઀-૿]/, te: /[ఀ-౿]/, ta: /[஀-௿]/};
const FONT = {hi: 'Noto Sans Devanagari', mr: 'Noto Sans Devanagari', bn: 'Noto Sans Bengali', gu: 'Noto Sans Gujarati', te: 'Noto Sans Telugu', ta: 'Noto Sans Tamil'};
async function i18nShot(pg, name) {
  if (!I18N_SHOTS) return;
  mkdirSync(I18N_SHOTS, {recursive: true});
  await pg.evaluate(() => window.scrollTo(0, 0));
  await sleep(300);
  await pg.screenshot({path: join(I18N_SHOTS, name + '.png'), timeout: 20000});
}
async function fontLoaded(pg, family) {
  return ev(pg, async (f) => {
    await document.fonts.ready;
    return [...document.fonts].some((x) => x.family.replace(/["']/g, '') === f && x.status === 'loaded');
  }, family);
}
async function langPage(vp, lang, path, label, shot) {
  const ctx = await newCtx(vp);
  const T = {page: `${lang} ${label}`, vp, path: `/${lang}${path}`};
  T.pg = await open(ctx, T.path);
  await step(T, `<html lang> is ${lang}-IN, heading in the language's script`, async () => {
    const got = await ev(T.pg, () => ({lang: document.documentElement.lang, h1: document.querySelector('h1')?.textContent.trim() ?? '', main: document.querySelector('main')?.innerText ?? ''}));
    must(got.lang === `${lang}-IN`, `lang="${got.lang}"`);
    must(SCRIPT_RE[lang].test(got.main), 'no text in the language on the page');
    return got.h1.slice(0, 60);
  });
  await step(T, 'machine-translation notice near the top, with the English page and Tell us', async () => {
    const n = await ev(T.pg, () => {
      const a = document.querySelector('[data-slot="machine-notice"]');
      if (!a) return null;
      const h = document.querySelector('h1');
      return {before: !!h && !!(a.compareDocumentPosition(h) & Node.DOCUMENT_POSITION_FOLLOWING), en: a.querySelector('[data-slot="mt-english"]')?.getAttribute('href'), report: a.querySelector('[data-slot="mt-report"]')?.getAttribute('href'), text: a.textContent.trim()};
    });
    must(n, 'no notice');
    must(n.before, 'notice is not above the page heading');
    must(n.en === path, `English link is ${n.en}, not ${path}`);
    must(!!n.report, 'no Tell-us link');
    return n.text.slice(0, 60);
  });
  await step(T, `${FONT[lang]} loaded`, async () => must(await fontLoaded(T.pg, FONT[lang]), `${FONT[lang]} not loaded`));
  await step(T, 'no raw i18n keys on the page', async () => {
    const txt = await ev(T.pg, () => document.body.innerText);
    const raw = txt.match(/\b(?:[a-z_]+\.){1,4}[a-z_]+\b/g)?.filter((k) => /^(home|search|project|frame|corridor|metro|rail|tenders|roads|hub|browse|summary|faq|status|verdict|story|ms|place|card|related|changes|i18n|glossary|about|privacy|consent|nav|site|seo|map|follow|tellus|money|duration|list|lead|note|facts|events|costlog|recon|timeline|cost|flags|happened|next|mode|a11y|fold|src|event_short|status_short|notfound)\.[a-z_]/.test(k)) ?? [];
    must(!raw.length, 'raw keys: ' + [...new Set(raw)].slice(0, 5).join(', '));
  });
  if (vp === 'phone') await hscrollCheck(T);
  await hydrationCheck(T);
  await consoleCheck(T);
  if (shot && vp === 'phone') await i18nShot(T.pg, shot);
  await ctx.close();
}
async function auditI18n(vp) {
  if (!LANG_DIRS.length) return;
  const corridor = firstIn('hi/c', ['delhi-mumbai-expressway', 'delhi-vadodara-expressway', 'kanpur-lucknow-expressway']);
  const line = firstIn('hi/m', ['metro-dmrc-blue-line', 'rrts-ncrtc-delhi-meerut']);
  // 1. the switcher keeps the reader on the same page, both ways
  if (corridor) {
    const ctx = await newCtx(vp);
    const T = {page: 'language switcher', vp, path: `/c/${corridor}/`};
    T.pg = await open(ctx, T.path);
    await step(T, 'English page -> हिन्दी keeps the page, and back', async () => {
      const pg = T.pg;
      await openLangMenu(T);
      const hi = pg.locator('.lang-list a[hreflang="hi-IN"]');
      must(await hi.isVisible(), 'switcher did not open / no हिन्दी');
      must((await hi.textContent()).includes('हिन्दी'), 'not named in its own script');
      await Promise.all([pg.waitForNavigation({waitUntil: 'load'}), press(T, hi)]);
      must(new URL(pg.url()).pathname === `/hi/c/${corridor}/`, `landed on ${pg.url()}`);
      await openLangMenu(T);
      await Promise.all([pg.waitForNavigation({waitUntil: 'load'}), press(T, pg.locator('.lang-list a[hreflang="en-IN"]'))]);
      must(new URL(pg.url()).pathname === `/c/${corridor}/`, `back to ${pg.url()}`);
      return `/c/${corridor}/ -> /hi/c/${corridor}/ -> back`;
    });
    await consoleCheck(T);
    await ctx.close();
  }
  // 2. Hindi pages
  await langPage(vp, 'hi', '/', 'home', 'hi-home-390');
  if (corridor) await langPage(vp, 'hi', `/c/${corridor}/`, 'corridor', 'hi-corridor-390');
  if (line) await langPage(vp, 'hi', `/m/${line}/`, 'metro line', 'hi-metro-line-390');
  if (existsSync(join(EXPORT, 'hi/state/uttar-pradesh'))) await langPage(vp, 'hi', '/state/uttar-pradesh/', 'state hub', 'hi-state-hub-390');
  // an NH page and the state & city roads hub (translated since 01-Dec-2026)
  const nh = firstIn('hi/highways', ['nh-44', 'nh-48']);
  if (nh?.startsWith('nh-')) await langPage(vp, 'hi', `/highways/${nh}/`, 'NH page', 'hi-nh-390');
  if (existsSync(join(EXPORT, 'ta/highways/state-roads'))) await langPage(vp, 'ta', '/highways/state-roads/', 'state & city roads', 'ta-state-roads-390');
  // a state's name in the language's script (state_name), in the heading, the breadcrumb and the page title
  for (const [lang, slug, name, en] of [['hi', 'uttar-pradesh', 'उत्तर प्रदेश', 'Uttar Pradesh'], ['gu', 'gujarat', 'ગુજરાત', 'Gujarat']]) {
    if (!existsSync(join(EXPORT, `${lang}/state/${slug}`))) continue;
    const ctx = await newCtx(vp);
    const T = {page: `${lang} state name`, vp, path: `/${lang}/state/${slug}/`};
    T.pg = await open(ctx, T.path);
    await step(T, `state name in the language's script: ${name}`, async () => {
      const got = await ev(T.pg, () => ({h1: document.querySelector('h1')?.textContent ?? '', crumb: document.querySelector('.crumbs [aria-current="page"]')?.textContent ?? '', title: document.title}));
      must(got.h1.includes(name) && !got.h1.includes(en), `h1 "${got.h1}"`);
      must(got.crumb.includes(name), `breadcrumb "${got.crumb}"`);
      must(got.title.includes(name), `title "${got.title}"`);
      return got.h1.slice(0, 60);
    });
    await ctx.close();
  }
  // the search box on a Hindi page: English names still work; Devanagari input says "search in English letters"
  {
    const ctx = await newCtx(vp);
    const T = {page: 'hi search', vp, path: '/hi/'};
    T.pg = await open(ctx, '/hi/');
    const HI = JSON.parse(readFileSync(join(APP, 'src/i18n/hi.json'), 'utf8'));
    const latin = [HI.i18n?.search_latin, EN.i18n?.search_latin].filter(Boolean);
    await step(T, 'English-name search works on /hi/; Hindi letters get the "English letters" hint', async () => {
      const pg = T.pg;
      await mapReady(pg);
      const input = pg.locator('.search input[role="combobox"]');
      await press(T, input);
      await input.fill('Karimnagar');
      must(await waitFor(pg, () => !!document.querySelector('.suggest li[role="option"]:not(.s-empty)'), null, 20000), 'no suggestions for "Karimnagar"');
      const first = (await pg.locator('.suggest li[role="option"]').first().innerText()).replace(/\s+/g, ' ').trim();
      await input.fill('करीमनगर');
      await sleep(800);
      const txt = await ev(pg, () => document.querySelector('.search')?.innerText ?? '');
      must(latin.some((h) => txt.includes(h)), 'no "search in English letters" hint for Devanagari input');
      return `"Karimnagar" -> ${first.slice(0, 50)}`;
    });
    await consoleCheck(T);
    await ctx.close();
  }
  // 3. a long-tail page in Hindi, in place
  {
    const ctx = await newCtx(vp);
    const id = PROJECTS[0];
    const T = {page: 'project in Hindi (in place)', vp, path: `/p/${id}/`};
    T.pg = await open(ctx, T.path);
    const sent = [];
    await T.pg.route(/\/api\/tellus/, (r) => (sent.push(r.request().postData() ?? ''), r.fulfill({status: 201, contentType: 'application/json', body: '{"ok":true,"id":"audit"}'})));
    let enDoc = null;
    await step(T, 'switcher re-renders the page in Hindi, same address with ?lang=hi; <html lang> and the title follow', async () => {
      const pg = T.pg;
      const en = await ev(pg, () => document.querySelector('.f-facts')?.textContent ?? '');
      enDoc = await ev(pg, () => ({lang: document.documentElement.lang, title: document.title}));
      await openLangMenu(T);
      await press(T, pg.locator('.lang-list button.lang-item', {hasText: 'हिन्दी'}));
      must(await waitFor(pg, () => document.querySelector('[data-lt="hi"] .f-facts'), null, 15000), 'page did not re-render');
      const got = await ev(pg, () => ({url: location.pathname + location.search, ans: document.querySelector('.f-facts')?.textContent ?? '', lang: document.querySelector('[data-lt]')?.getAttribute('lang'), notice: !!document.querySelector('[data-lt] [data-slot="machine-notice"]'), doc: document.documentElement.lang, title: document.title}));
      must(got.url === `/p/${id}/?lang=hi`, `address ${got.url}`);
      must(got.lang === 'hi-IN', `container lang ${got.lang}`);
      must(got.doc === 'hi-IN', `<html lang="${got.doc}">`);
      must(SCRIPT_RE.hi.test(got.title), `title still "${got.title}"`);
      must(SCRIPT_RE.hi.test(got.ans) && got.ans !== en, `answer still "${got.ans.slice(0, 50)}"`);
      must(got.notice, 'no machine-translation notice');
      must(await fontLoaded(pg, FONT.hi), 'Devanagari font not loaded');
      return got.ans.slice(0, 60);
    });
    if (vp === 'phone') await hscrollCheck(T);
    if (vp === 'phone') await i18nShot(T.pg, 'hi-project-in-place-390');
    await step(T, 'a Tell-us report from the Hindi page records ?lang=hi', async () => {
      const pg = T.pg;
      const d = pg.locator('[data-lt] details[data-tellus]');
      if (!(await d.count())) return 'no form on this page';
      await d.evaluate((el) => (el.open = true));
      await press(T, d.locator('input[type=radio]').first());
      await press(T, d.locator('button[type=submit]'));
      must(await waitFor(pg, () => !!document.querySelector('[data-tellus-done]'), null, 5000), 'no thanks after submit');
      const body = JSON.parse(sent[0] ?? '{}');
      must(body.page_url === `/p/${id}/?lang=hi`, `page_url ${body.page_url}`);
      return body.page_url;
    });
    await step(T, 'back to English in place', async () => {
      const pg = T.pg;
      await openLangMenu(T);
      await press(T, pg.locator('.lang-list button.lang-item', {hasText: 'English'}));
      must(await waitFor(pg, () => !document.querySelector('[data-lt]'), null, 8000), 'still translated');
      must(!new URL(pg.url()).search.includes('lang='), 'address still has ?lang=');
      const doc = await ev(pg, () => ({lang: document.documentElement.lang, title: document.title}));
      must(doc.lang === enDoc.lang && doc.title === enDoc.title, `<html lang="${doc.lang}">, title "${doc.title}"`);
    });
    await hydrationCheck(T);
    await consoleCheck(T);
    await ctx.close();
  }
  // 3b. a builder page in Hindi, in place (English-only pages: no copy per language)
  const firstBuilder = existsSync(join(APP, '.data/builders.json')) ? JSON.parse(readFileSync(join(APP, '.data/builders.json'), 'utf8')).rows?.[0]?.slug : null;
  if (firstBuilder && existsSync(join(EXPORT, 'builder', firstBuilder))) {
    const ctx = await newCtx(vp);
    const T = {page: 'builder in Hindi (in place)', vp, path: `/builder/${firstBuilder}/`};
    T.pg = await open(ctx, T.path);
    let enDoc = null;
    await step(T, 'switcher re-renders the builder page in Hindi with ?lang=hi; <html lang> and the title follow, and back', async () => {
      const pg = T.pg;
      enDoc = await ev(pg, () => ({lang: document.documentElement.lang, title: document.title}));
      await openLangMenu(T);
      must(!(await pg.locator('.lang-list a.lang-item').count()), 'the switcher still links away from the page');
      await press(T, pg.locator('.lang-list button.lang-item', {hasText: 'हिन्दी'}));
      must(await waitFor(pg, () => document.querySelector('[data-lt="hi"] [data-slot="builder-contracts"] h2'), null, 15000), 'page did not re-render');
      const got = await ev(pg, () => ({url: location.pathname + location.search, h2: document.querySelector('[data-lt] [data-slot="builder-contracts"] h2')?.textContent ?? '', doc: document.documentElement.lang, title: document.title}));
      must(got.url === `/builder/${firstBuilder}/?lang=hi`, `address ${got.url}`);
      must(SCRIPT_RE.hi.test(got.h2), `heading still "${got.h2}"`);
      must(got.doc === 'hi-IN', `<html lang="${got.doc}">`);
      must(SCRIPT_RE.hi.test(got.title), `title still "${got.title}"`);
      if (vp === 'phone') await i18nShot(pg, 'hi-builder-in-place-390');
      await openLangMenu(T);
      await press(T, pg.locator('.lang-list button.lang-item', {hasText: 'English'}));
      must(await waitFor(pg, () => !document.querySelector('[data-lt]'), null, 8000), 'still translated');
      const doc = await ev(pg, () => ({lang: document.documentElement.lang, title: document.title}));
      must(doc.lang === enDoc.lang && doc.title === enDoc.title, `<html lang="${doc.lang}">, title "${doc.title}"`);
      return got.title.slice(0, 60);
    });
    if (vp === 'phone') await hscrollCheck(T);
    await hydrationCheck(T);
    await consoleCheck(T);
    await ctx.close();
  }
  // 4. visitor statistics on a translated page: after Accept, the page_view's address keeps the language path
  if (vp === 'desktop' && hasGa(EXPORT)) {
    const T = {page: 'hi analytics', vp, path: '/hi/'};
    const ctx = await browser.newContext(VP[vp]);
    const hits = [];
    await ctx.route((u) => !u.href.startsWith(BASE + '/'), async (r) => {
      const u = new URL(r.request().url());
      if (!GOOGLE_RE.test(u.hostname)) return r.abort('blockedbyclient');
      if (u.hostname.endsWith('googletagmanager.com') && u.pathname === '/gtag/js') return r.continue();
      hits.push(u.href + '\n' + (r.request().postData() ?? ''));
      return r.fulfill({status: 204, body: ''});
    });
    T.pg = await ctx.newPage();
    await step(T, 'page_view from /hi/ keeps the language path (and no query)', async () => {
      await T.pg.goto(`${BASE}/hi/?x=1`, {waitUntil: 'load'});
      await T.pg.waitForSelector('[data-consent-btn="accept"]', {timeout: 8000});
      await T.pg.click('[data-consent-btn="accept"]');
      const ok = await waitFor(T.pg, () => true, null, 100);
      for (let i = 0; i < 40 && !hits.some((h) => /en=page_view/.test(h)); i++) await sleep(250);
      const pv = hits.map((h) => decodeURIComponent(h)).find((h) => /en=page_view/.test(h));
      must(ok && pv, 'no page_view sent (gtag.js could not be fetched?)');
      const dl = /[?&]dl=([^&\s]+)/.exec(pv)?.[1] ?? '';
      must(new URL(dl).pathname === '/hi/' && !new URL(dl).search, `page_location ${dl}`);
      return dl;
    });
    await ctx.close();
  }
  // 5. Tamil: the longest words, in narrow tiles
  if (vp === 'phone' && existsSync(join(EXPORT, 'ta'))) {
    const tc = firstIn('ta/c', ['bengaluru-chennai-expressway', 'chennai-madurai-economic-corridor', corridor]);
    if (tc) {
      await langPage(vp, 'ta', `/c/${tc}/`, 'corridor', 'ta-corridor-390');
      const ctx = await newCtx(vp);
      const T = {page: 'ta corridor tiles', vp, path: `/ta/c/${tc}/`};
      T.pg = await open(ctx, T.path);
      await step(T, 'Tamil key-fact tiles, chips and rows do not overflow at 390 px', async () => {
        const over = await ev(T.pg, () =>
          [...document.querySelectorAll('.f-fact, .f-fact dd, .f-fact dt, .chip, .chip-btn, .f-answer, .b-row, .f-rows li, .lang-item, .mt-notice')]
            .filter((el) => el.getBoundingClientRect().width > 0 && el.scrollWidth > el.clientWidth + 1 && getComputedStyle(el).overflowX === 'visible')
            .map((el) => el.className + ': ' + el.textContent.trim().slice(0, 40)),
        );
        must(!over.length, `${over.length} overflow: ${over.slice(0, 3).join(' | ')}`);
      });
      await ctx.close();
    }
  }
}

// ------------------------------------------------------------------------------------------------ tender details
// A tender row's Details (contract 2.22: data/tenders/d/<id>.json, R2): opens in place without following the row's
// portal link, shows the key dates with past / next / coming, the portal steps with the Tender ID, a copy button that
// says "Copied" and a link to the share page; the share page renders the same groups for ?id=, is out of search
// results, and a metro corporation's tender links its documents directly. The served files carry nothing that changes
// with the day (tender details; per-project files without the snapshot stamp).
async function auditTenderDetails(vp) {
  const dir = join(EXPORT, 'data/tenders/d');
  if (!existsSync(dir)) {
    notes.push('tender details: the build has no data/tenders/d; the checks did not run');
    return;
  }
  const ctx = await newCtx(vp);
  try {
    await ctx.grantPermissions(['clipboard-read', 'clipboard-write'], {origin: BASE});
  } catch {}
  const T = {page: 'tender details', vp, path: '/tenders/'};
  T.pg = await open(ctx, '/tenders/');
  const pg = T.pg;
  let share = null, rowTitle = '';
  await step(T, 'a tender row opens its Details in place: key dates (past / next / coming), portal steps, Tender ID, captcha line', async () => {
    await ev(pg, () => document.querySelector('.tenders, .tn-list')?.scrollIntoView());
    must(await waitFor(pg, () => document.querySelectorAll('main .tn-list > li [data-slot="tender-details-toggle"]').length > 0, null, 15000), 'no Details toggle on the rows');
    const li = pg.locator('main .tn-list > li').filter({has: pg.locator('[data-slot="tender-details-toggle"]')}).first();
    rowTitle = (await li.locator('h3').textContent())?.trim() ?? '';
    const btn = li.locator('[data-slot="tender-details-toggle"]');
    must((await btn.getAttribute('aria-expanded')) === 'false', 'starts open');
    const before = pg.url();
    const pages = ctx.pages().length;
    await press(T, btn);
    must(await waitFor(pg, () => !!document.querySelector('main .tn-list [data-slot="tender-detail"]'), null, 12000), 'the panel did not load');
    must(pg.url() === before && ctx.pages().length === pages, 'the toggle followed the row\'s portal link');
    must((await btn.getAttribute('aria-expanded')) === 'true', 'aria-expanded not true');
    const r = await ev(pg, () => {
      const d = document.querySelector('main .tn-list [data-slot="tender-detail"]');
      const steps = [...d.querySelectorAll('[data-slot="tender-timeline"] li')];
      return {n: steps.length, states: steps.map((x) => x.dataset.state ?? ''), captcha: d.querySelector('[data-slot="tender-captcha"]')?.textContent ?? '', id: d.querySelector('[data-slot="tender-id"]')?.textContent ?? '', share: d.querySelector('[data-slot="tender-share"]')?.getAttribute('href') ?? '', portal: d.querySelectorAll('.td-steps li').length};
    });
    must(r.n >= 1, 'no key dates');
    must(r.states.every((x) => ['past', 'next', 'later'].includes(x)), `a date without past / next / coming: ${r.states.join(',')}`);
    must(r.captcha.trim() === EN.tenders.detail.captcha, 'the captcha line is missing or changed');
    must(r.id.trim(), 'no Tender ID');
    must(r.portal >= 3, `${r.portal} steps to open it on the portal`);
    must(/^\/tenders\/t\/\?id=[a-z0-9-]+$/.test(r.share), `share link "${r.share}"`);
    share = r.share;
    return `${r.n} dates (${r.states.join(' ')}); ID ${r.id.trim()}`;
  });
  await step(T, 'the copy button copies the Tender ID and says so', async () => {
    const b = pg.locator('main .tn-list [data-slot="tender-copy"]').first();
    await press(T, b);
    must(await waitFor(pg, (w) => document.querySelector('main .tn-list [data-slot="tender-copy"]')?.textContent.includes(w), EN.tenders.detail.copied, 4000), 'no "Copied" after the tap');
    const id = (await pg.locator('main .tn-list [data-slot="tender-id"]').first().textContent())?.trim();
    const clip = await ev(pg, () => navigator.clipboard?.readText?.().catch(() => null) ?? null).catch(() => null);
    if (clip !== null && clip !== undefined) must(clip === id, `clipboard has "${clip}", not "${id}"`);
    return clip ? `copied ${clip}` : 'said Copied (clipboard not readable here)';
  });
  if (vp === 'phone') await hscrollCheck(T);
  await r3shot(pg, `tender-row-open-${vp}`);
  await pg.close();

  if (share) {
    const S = {page: 'tender share page', vp, path: share};
    S.pg = await open(ctx, share);
    await step(S, 'the share page renders the same tender, out of search results', async () => {
      must(await waitFor(S.pg, () => !!document.querySelector('[data-slot="tender-share-title"]'), null, 12000), 'the tender did not load');
      const r = await ev(S.pg, () => ({title: document.querySelector('[data-slot="tender-share-title"]').textContent.trim(), robots: document.querySelector('meta[name="robots"]')?.getAttribute('content') ?? '', dates: document.querySelectorAll('[data-slot="tender-timeline"] li').length, share: document.querySelectorAll('[data-slot="tender-share"]').length}));
      must(r.title === rowTitle, `title "${r.title.slice(0, 60)}" is not the row's "${rowTitle.slice(0, 60)}"`);
      must(/noindex/.test(r.robots), `robots "${r.robots}"`);
      must(r.dates >= 1, 'no key dates');
      must(!r.share, 'the share page links to itself');
      return r.title.slice(0, 70);
    });
    if (vp === 'phone') await hscrollCheck(S);
    await r3shot(S.pg, `tender-share-${vp}`);
    await commonChecks(S, ctx);
    await S.pg.close();
  }
  // a metro corporation's tender: its own documents, linked directly
  const metroId = readdirSync(dir).filter((f) => /^(gmrc|punemetro)-/.test(f)).map((f) => f.replace(/\.json$/, '')).find((id) => {
    try {
      const d = JSON.parse(readFileSync(join(dir, id + '.json'), 'utf8'));
      return d.docs_public && d.docs.some((x) => x.url);
    } catch {
      return false;
    }
  });
  if (metroId) {
    const M = {page: 'tender share page (metro)', vp, path: `/tenders/t/?id=${metroId}`};
    M.pg = await open(ctx, M.path);
    await step(M, 'a metro corporation\'s tender links its documents on the corporation\'s own website', async () => {
      must(await waitFor(M.pg, () => document.querySelectorAll('[data-slot="tender-doc-link"]').length > 0, null, 12000), 'no document links');
      const hrefs = await ev(M.pg, () => [...document.querySelectorAll('[data-slot="tender-doc-link"]')].map((a) => a.getAttribute('href')));
      must(hrefs.every((h) => /^https:\/\//.test(h)), `a document link that is not https: ${hrefs.join(' ')}`);
      return `${hrefs.length} documents`;
    });
    await M.pg.close();
  }
  // the living map: a stage page's sheet (an NH page: the map is the stage) opens a tender's Details in place too
  const nhWithTenders = ['nh-48', 'nh-44', 'nh-27'].map((x) => `/highways/${x}/`).find((x) => built(x) && readFileSync(join(EXPORT, x.slice(1), 'index.html'), 'utf8').includes('tender-details-toggle'));
  if (nhWithTenders) {
    const H = {page: 'tender details on a stage page', vp, path: nhWithTenders};
    H.pg = await open(ctx, nhWithTenders);
    await step(H, 'a tender row in a stage page\'s sheet opens its Details in place (the map stays behind the sheet)', async () => {
      const btn = H.pg.locator('[data-slot="tender-details-toggle"]').first();
      await btn.scrollIntoViewIfNeeded();
      const before = H.pg.url();
      await press(H, btn);
      must(await waitFor(H.pg, () => !!document.querySelector('[data-slot="tender-detail"]'), null, 12000), 'the panel did not load');
      must(H.pg.url() === before, 'the toggle left the page');
      const r = await ev(H.pg, () => {
        const d = document.querySelector('[data-slot="tender-detail"]');
        const b = d.getBoundingClientRect();
        const map = document.querySelector('.map-wrap');
        const z = map ? getComputedStyle(map.closest('.map-slot, .f-map, .w2-mapcol') ?? map).zIndex : '';
        return {w: b.width, inView: b.top < innerHeight && b.bottom > 0, dates: d.querySelectorAll('[data-slot="tender-timeline"] li').length, mapZ: z, stage: !!document.querySelector('.frame:has(.map-slot, .f-map, .w2-mapcol)')};
      });
      must(r.stage, 'not a stage page');
      must(r.dates >= 1, 'no key dates');
      must(r.w > 200 && r.inView, `panel ${Math.round(r.w)}px wide, in view ${r.inView}`);
      return `${r.dates} dates; panel ${Math.round(r.w)}px`;
    });
    if (vp === 'phone') await hscrollCheck(H);
    await H.pg.close();
  }
  const N = {page: 'tender share page (no id)', vp, path: '/tenders/t/'};
  N.pg = await open(ctx, '/tenders/t/');
  await step(N, 'the share page without an id says how to get one', async () => {
    must(await waitFor(N.pg, () => !!document.querySelector('[data-slot="tender-share-none"]'), null, 8000), 'no message');
  });
  await N.pg.close();
  const F = {page: 'served files', vp, path: '/data/'};
  F.pg = await open(ctx, '/tenders/');
  await step(F, 'served tender details and project files carry nothing that changes with the day', async () => {
    const id = share?.split('=')[1] ?? readdirSync(dir)[0].replace(/\.json$/, '');
    const r = await ev(F.pg, async ([tid, pid]) => {
      const d = await (await fetch(`/data/tenders/d/${tid}.json`)).json();
      const c = await (await fetch(`/data/projects/${pid}.json`)).json();
      return {dkeys: Object.keys(d), raw: JSON.stringify(d).includes('raw_fields'), src: Object.keys(c.source ?? {}), story: 'story' in c, plain: 'plain' in c};
    }, [id, PROJECTS[0]]);
    for (const k of ['today', 'generated_at', 'status', 'snapshot_date']) must(!r.dkeys.includes(k), `tender detail has "${k}"`);
    must(!r.raw, 'tender detail carries raw_fields');
    must(!r.src.includes('snapshot_date') && !r.src.includes('last_seen'), `project file source has ${r.src.join(',')}`);
    must(!r.story && !r.plain, 'project file still has the day\'s story / plain text');
    return `${id}; ${PROJECTS[0]}`;
  });
  await F.pg.close();
  await ctx.close();
}

// ------------------------------------------------------------------------------------------------ home modes
// Highways | Metro | Rail | All: the panel and the map agree. Each mode shows only its own chips, layers and colour
// key; ?mode= round-trips (and an old ?show= opens the mode it belongs to); a search pick switches the mode; NHAI's
// late figure is the same on the home page and /agency/nhai/.
const MODE_EXPECT = {
  highways: {chips: ['roads', 'expressways', 'maint', 'state'], on: ['roads', 'expressways'], key: ['key-highways'], drawn: ['roads', 'expressways'], hidden: ['rail', 'metro', 'fast']},
  // Metro at India scale: one marker per city (the lines from zoom 8: its own step below)
  metro: {chips: ['metro'], on: ['metro'], key: ['key-metro'], drawn: [], hidden: ['roads', 'expressways', 'rail', 'fast'], cities: true},
  rail: {chips: ['rail', 'fast'], on: ['rail', 'fast'], key: ['key-rail'], drawn: ['rail'], hidden: ['roads', 'expressways', 'metro']},
  all: {chips: ['roads', 'expressways', 'maint', 'rail', 'metro', 'fast', 'state'], on: ['roads', 'expressways', 'rail', 'metro', 'fast'], key: ['key-highways', 'key-metro', 'key-rail'], drawn: ['roads', 'expressways', 'rail', 'metro'], hidden: []},
};
async function auditModes(vp) {
  const ctx = await newCtx(vp);
  const T = {page: 'home modes', vp, path: '/'};
  T.pg = await open(ctx, '/');
  const pg = T.pg;
  await mapReady(pg);
  await homeSettled(pg);
  const view = () =>
    ev(pg, () => ({
      mode: document.querySelector('[data-slot="mode-switch"] [aria-checked="true"]')?.dataset.mode ?? null,
      radios: document.querySelectorAll('[data-slot="mode-switch"][role="radiogroup"] [role="radio"]').length,
      chips: [...document.querySelectorAll('.mf-chip[data-cat]')].map((c) => c.dataset.cat),
      on: [...document.querySelectorAll('.mf-chip[data-cat][aria-pressed="true"]')].map((c) => c.dataset.cat),
      key: [...document.querySelectorAll('[data-slot="key"] [data-slot]')].map((x) => x.dataset.slot).filter((x) => /^key-(highways|metro|rail)$/.test(x)),
      // the living map: the answer sits in the sheet's headline block ([data-slot="headline"]); #hero-h is the search title
      h1: (document.querySelector('[data-slot="headline"]') ?? document.querySelector('#hero-h'))?.dataset.mode ?? null,
      search: location.search,
    }));
  const check = async (m) => {
    const E = MODE_EXPECT[m];
    must(await waitFor(pg, (x) => document.querySelector('[data-slot="mode-switch"] [aria-checked="true"]')?.dataset.mode === x, m, 5000), `mode ${m} not checked`);
    for (const c of E.drawn) must(await waitFor(pg, (k) => window.__audit.count(k) > 0, c, 40000), `${m}: ${c} not drawn`);
    for (const c of E.hidden) must(await waitFor(pg, (k) => window.__audit.count(k) === 0, c, 8000), `${m}: ${c} still drawn`);
    const cities = await waitFor(pg, () => document.querySelectorAll('.mx-city:not([hidden])').length > 0, null, E.cities ? 40000 : 1500);
    must(E.cities ? cities : !cities, E.cities ? `${m}: no metro city markers at India scale` : `${m}: metro city markers shown`);
    // the note under the map and the map's credits follow the mode (the credits update a moment after a source's data
    // arrives: wait for them)
    const CREDIT = {highways: 'NHAI', metro: 'OpenStreetMap', rail: 'OpenStreetMap', all: 'OpenStreetMap'}[m];
    await waitFor(pg, (w) => (document.querySelector('.maplibregl-ctrl-attrib-inner')?.textContent ?? '').includes(w), CREDIT, 6000);
    const note = await ev(pg, () => ({text: document.querySelector('[data-slot="map-note"]')?.textContent ?? '', mode: document.querySelector('[data-slot="map-note"]')?.dataset.mode, credit: document.querySelector('.maplibregl-ctrl-attrib-inner')?.textContent ?? ''}));
    must(note.mode === m, `${m}: the map note is for ${note.mode}`);
    const NOTE = {highways: /NHAI/, metro: /^Metro:.*OpenStreetMap/, rail: /^Rail:.*approximate/, all: /NHAI.*metro.*rail/i};
    must(NOTE[m].test(note.text), `${m}: map note "${note.text.slice(0, 90)}"`);
    must(m === 'highways' ? /NHAI/.test(note.credit) : m === 'all' ? /NHAI/.test(note.credit) && /OpenStreetMap/.test(note.credit) : /OpenStreetMap/.test(note.credit), `${m}: map credits "${note.credit.slice(0, 120)}"`);
    const v = await view();
    must(v.radios === 4, `${v.radios} options in the switch`);
    must(v.chips.every((c) => E.chips.includes(c)) && E.on.every((c) => !v.chips.length || v.chips.includes(c) || c === 'fast'), `${m}: chips ${v.chips.join(',')}`);
    must(v.on.filter((c) => c !== 'fast').sort().join() === E.on.filter((c) => v.chips.includes(c) && c !== 'fast').sort().join(), `${m}: chips on ${v.on.join(',')}`);
    must(v.key.sort().join() === [...E.key].sort().join(), `${m}: colour key shows ${v.key.join(',')}`);
    must(v.h1 === m, `${m}: the headline is for ${v.h1}`);
    const q = new URLSearchParams(v.search).get('mode');
    must(m === 'highways' ? q === null : q === m, `${m}: URL ${v.search}`);
    return `${v.chips.join(',')}; key ${v.key.join(',')}`;
  };
  await step(T, 'home opens in Highways: highway chips, lines and colour key only', () => check('highways'));
  for (const m of ['metro', 'rail', 'all', 'highways'])
    await step(T, `the switch to ${m} changes the panel, the chips and the layers together`, async () => {
      await press(T, pg.locator(`[data-slot="mode-switch"] [data-mode="${m}"]`));
      return check(m);
    }, 120000);
  await step(T, 'Metro at India scale: one marker per city; Enter on one zooms to its lines (from zoom 8), the markers go', async () => {
    await press(T, pg.locator('[data-slot="mode-switch"] [data-mode="metro"]'));
    must(await waitFor(pg, () => document.querySelectorAll('.mx-city:not([hidden])').length > 0, null, 40000), 'no city markers');
    // the camera settles first (a mode switch re-frames India); on a phone's national view every marker may stand for
    // several cities: a step in until one stands for one city
    await idle(pg);
    for (let i = 0; i < 4 && !(await ev(pg, () => !!document.querySelector('.mx-city:not([hidden]):not(.is-group)'))); i++) {
      await ev(pg, () => {
        const m = window.__audit.map();
        window.__audit.jump(m.getCenter().toArray(), m.getZoom() + 0.8);
      });
      await idle(pg);
      await sleep(300);
    }
    const r = await ev(pg, () => {
      const b = [...document.querySelectorAll('.mx-city:not([hidden])')];
      // the biggest marker for one city (a marker standing for several cities zooms in until they part: next step)
      const big = b.filter((x) => !x.classList.contains('is-group')).sort((x, y) => Number(y.textContent) - Number(x.textContent))[0] ?? b[0];
      return {n: b.length, city: big.dataset.city, lines: Number(big.textContent), label: big.getAttribute('aria-label') ?? '', late: big.classList.contains('is-late'), size: big.getBoundingClientRect().width};
    });
    must(/\d/.test(r.label) && r.label.includes(r.city), `marker label "${r.label}"`);
    must(r.size >= 34, `marker is ${r.size}px`);
    // every name reads whole: no visible map label runs under a marker, and the markers carry their own names
    await sleep(800);
    const lab = await ev(pg, () => {
      const marks = [...document.querySelectorAll('.mx-city:not([hidden])')].map((m) => m.getBoundingClientRect());
      const shown = [...document.querySelectorAll('.map-labels .ml')].filter((l) => l.style.opacity === '1');
      const hit = (a, b) => a.left < b.right - 1 && b.left < a.right - 1 && a.top < b.bottom - 1 && b.top < a.bottom - 1;
      const under = shown.filter((l) => {
        const t = l.querySelector('.ml-t')?.getBoundingClientRect();
        return t && marks.some((m) => hit(t, m));
      }).map((l) => l.textContent);
      return {named: shown.filter((l) => l.classList.contains('ml-mk')).length, under};
    });
    must(lab.named > 0, 'no city names beside the markers');
    must(!lab.under.length, `names under a marker: ${lab.under.slice(0, 5).join(', ')}`);
    await pg.locator(`.mx-city[data-city="${r.city}"]`).focus();
    await pg.keyboard.press('Enter');
    must(await waitFor(pg, () => window.__audit.map().getZoom() >= 8, null, 10000), 'Enter did not zoom in');
    must(await waitFor(pg, () => window.__audit.count('metro') > 0 && !document.querySelector('.mx-city:not([hidden])'), null, 20000), 'the lines did not replace the markers');
    // the city is framed clear of the map's top row (the mode switch, chips and note): its lines start below it
    await idle(pg);
    await sleep(300);
    const fr = await ev(pg, (city) => {
      const m = window.__audit.map();
      const src = m.getSource('metro');
      const data = src?.serialize?.().data ?? src?._data;
      const fs = (typeof data === 'object' && data ? data.features : []).filter((f) => f.properties?.city === city);
      const cr = m.getCanvas().getBoundingClientRect();
      let top = Infinity, bottom = -Infinity;
      for (const f of fs) {
        const g = f.geometry;
        for (const l of g.type === 'LineString' ? [g.coordinates] : g.coordinates)
          for (const c of l) {
            const q = m.project(c);
            top = Math.min(top, cr.top + q.y);
            bottom = Math.max(bottom, cr.top + q.y);
          }
      }
      const row = document.querySelector('.lm-home .map-top')?.getBoundingClientRect();
      return {n: fs.length, top, bottom, row: row ? row.bottom : null, h: innerHeight};
    }, r.city);
    must(fr.n > 0, `no ${r.city} lines in the metro data`);
    must(fr.row === null || fr.top >= fr.row - 1, `${r.city}'s lines start at ${Math.round(fr.top)}px, under the map's top row (to ${Math.round(fr.row)}px)`);
    must(await ev(pg, () => !!document.querySelector('[data-slot="metro-hint"]')), 'no "Tap a city" hint');
    await ev(pg, (h) => window.__audit.jump(h.c, h.z), await ev(pg, () => ({c: [80, 22], z: 3.6})));
    await press(T, pg.locator('[data-slot="mode-switch"] [data-mode="highways"]'));
    return `${r.n} cities; ${r.city}: ${r.lines} lines${r.late ? ', some late' : ''}; its lines from ${Math.round(fr.top)}px, the top row ends ${Math.round(fr.row ?? 0)}px`;
  }, 120000);
  // the living map frames India smaller than the old boxed map: cities whose circles would touch share one marker
  await step(T, 'Metro at India scale: no two city markers overlap; a marker for several cities parts when tapped', async () => {
    await ev(pg, () => window.__audit.jump([80, 22], 3.6));
    await press(T, pg.locator('[data-slot="mode-switch"] [data-mode="metro"]'));
    must(await waitFor(pg, () => document.querySelectorAll('.mx-city:not([hidden])').length > 0, null, 40000), 'no city markers');
    await sleep(600);
    const r = await ev(pg, () => {
      const ms = [...document.querySelectorAll('.mx-city:not([hidden])')].map((m) => ({c: m.dataset.city, g: m.classList.contains('is-group'), n: Number(m.textContent), b: m.getBoundingClientRect()}));
      const hits = [];
      for (let i = 0; i < ms.length; i++)
        for (let j = i + 1; j < ms.length; j++) {
          const a = ms[i].b, b = ms[j].b;
          const d = Math.hypot(a.x + a.width / 2 - (b.x + b.width / 2), a.y + a.height / 2 - (b.y + b.height / 2));
          if (d < (a.width + b.width) / 2 - 1) hits.push(ms[i].c + '/' + ms[j].c);
        }
      const total = ms.reduce((a, m) => a + m.n, 0);
      const group = ms.filter((m) => m.g).sort((a, b) => b.n - a.n)[0] ?? null;
      return {n: ms.length, hits, total, group: group && {c: group.c, n: group.n}, small: ms.filter((m) => m.b.width < 34).length};
    });
    must(!r.hits.length, `overlapping markers: ${r.hits.slice(0, 4).join(', ')}`);
    must(!r.small, `${r.small} markers under 34 px`);
    if (!r.group) return `${r.n} markers, ${r.total} lines, none for several cities at this zoom`;
    const z0 = await ev(pg, () => window.__audit.map().getZoom());
    await pg.locator(`.mx-city.is-group[data-city="${r.group.c}"]`).focus();
    await pg.keyboard.press('Enter');
    must(await waitFor(pg, (z) => window.__audit.map().getZoom() > z + 0.5, z0, 10000), 'Enter did not zoom in');
    await idle(pg);
    await sleep(400);
    const after = await ev(pg, () => ({z: window.__audit.map().getZoom(), n: document.querySelectorAll('.mx-city:not([hidden])').length, lines: window.__audit.count('metro')}));
    must(after.z < 8 ? after.n > 1 : after.lines > 0, `after the tap: zoom ${after.z.toFixed(1)}, ${after.n} markers`);
    await ev(pg, () => window.__audit.jump([80, 22], 3.6));
    await press(T, pg.locator('[data-slot="mode-switch"] [data-mode="highways"]'));
    return `${r.n} markers for ${r.total} lines; ${r.group.c} (${r.group.n} lines) parted: zoom ${after.z.toFixed(1)}, ${after.n} markers`;
  }, 120000);
  await step(T, 'the mode switch leads the map\'s chip row (one control); its pill sits under the option picked', async () => {
    const r = await ev(pg, () => {
      const sw = document.querySelector('[data-slot="mode-switch"]');
      const row = sw?.closest('.map-filters');
      const on = sw?.querySelector('[aria-checked="true"]');
      const pill = sw ? getComputedStyle(sw, '::before') : null;
      const opts = [...(sw?.querySelectorAll('[role="radio"]') ?? [])].map((o) => o.getBoundingClientRect().height);
      return {inRow: !!row && row.firstElementChild === sw, chips: row ? row.querySelectorAll('.mf-chip').length : 0, pl: pill?.transform ?? '', left: on ? on.offsetLeft : -1, width: on ? on.offsetWidth : -1, pw: pill?.width ?? '', minH: Math.min(...opts)};
    });
    must(r.inRow, 'the switch is not first in the map\'s chip row');
    must(Math.abs(parseFloat(r.pw) - r.width) < 1.5, `pill ${r.pw} wide, the option ${r.width}`);
    const tx = /matrix\(([^)]+)\)/.exec(r.pl)?.[1]?.split(',').map(Number)[4] ?? NaN;
    must(Math.abs(tx - r.left) < 1.5, `pill at ${tx}, the option at ${r.left}`);
    if (vp === 'phone') must(r.minH >= 44, `options ${r.minH}px tall on a phone`);
    return `${r.chips} chips beside it; options ${Math.round(r.minH)}px`;
  });
  await step(T, 'the time machine replays highways only: it shows in Highways and All, not in Metro or Rail', async () => {
    const seen = {};
    for (const m of ['metro', 'rail', 'all', 'highways']) {
      await press(T, pg.locator(`[data-slot="mode-switch"] [data-mode="${m}"]`));
      await sleep(500);
      seen[m] = await ev(pg, () => !!document.querySelector('.lm-home .tm'));
    }
    must(!seen.metro && !seen.rail, `shown in ${['metro', 'rail'].filter((m) => seen[m]).join(', ')}`);
    must(seen.all && seen.highways, `missing in ${['all', 'highways'].filter((m) => !seen[m]).join(', ')}`);
    return Object.entries(seen).map(([k, v]) => k + (v ? ' yes' : ' no')).join(', ');
  }, 60000);
  await step(T, 'the switch is a radio group: arrow keys move the choice', async () => {
    await pg.locator('[data-slot="mode-switch"] [aria-checked="true"]').focus();
    await pg.keyboard.press('ArrowRight');
    must(await waitFor(pg, () => document.activeElement?.getAttribute('aria-checked') === 'true' && document.activeElement?.dataset.mode === 'metro', null, 4000), 'ArrowRight did not move to Metro');
    await pg.keyboard.press('ArrowLeft');
    must(await waitFor(pg, () => document.activeElement?.dataset.mode === 'highways' && document.activeElement?.getAttribute('aria-checked') === 'true', null, 4000), 'ArrowLeft did not move back');
  });
  await step(T, '?mode= round-trips: a rail link opens Rail, a reload keeps it; ?show=metro opens Metro', async () => {
    await pg.goto(BASE + '/?mode=rail', {waitUntil: 'load'});
    await mapReady(pg);
    await check('rail');
    await pg.reload({waitUntil: 'load'});
    await mapReady(pg);
    await check('rail');
    await pg.goto(BASE + '/?show=metro', {waitUntil: 'load'});
    await mapReady(pg);
    must(await waitFor(pg, () => document.querySelector('[data-slot="mode-switch"] [aria-checked="true"]')?.dataset.mode === 'metro', null, 5000), '?show=metro did not open Metro');
    return 'rail, rail after reload, metro from show=';
  }, 180000);
  // a search pick switches the mode: a metro line (its page opens; back on the home page the mode is Metro)
  const S = existsSync(join(EXPORT, 'd/search.json')) ? JSON.parse(readFileSync(join(EXPORT, 'd/search.json'), 'utf8')) : null;
  const line = (S?.metro ?? []).find((m) => m[4] && /^[A-Za-z]/.test(m[1]) && m[1].length > 12);
  if (line)
    await step(T, 'picking a metro line in the search switches to Metro', async () => {
      await pg.goto(BASE + '/', {waitUntil: 'load'});
      await mapReady(pg);
      const input = pg.locator('.hero .search input[role="combobox"]');
      await input.fill(line[1]);
      const opt = pg.locator('.search [role="option"]').filter({hasText: line[1]}).first();
      must(await opt.waitFor({timeout: 8000}).then(() => true, () => false), `no result for "${line[1]}"`);
      await press(T, opt);
      must(await waitFor(pg, () => location.pathname.startsWith('/m/'), null, 10000), 'the metro page did not open');
      await pg.goBack({waitUntil: 'load'});
      await mapReady(pg);
      must(await waitFor(pg, () => document.querySelector('[data-slot="mode-switch"] [aria-checked="true"]')?.dataset.mode === 'metro', null, 6000), `back on home the mode is ${await ev(pg, () => document.querySelector('[data-slot="mode-switch"] [aria-checked="true"]')?.dataset.mode)}`);
      return line[1];
    }, 60000);
  if (vp === 'phone') await hscrollCheck(T);
  await commonChecks(T, ctx);
  // NHAI's late figure: one definition, so one number
  await step(T, 'NHAI\'s late figure is the same on the home page and /agency/nhai/', async () => {
    await pg.goto(BASE + '/', {waitUntil: 'load'});
    const home = await ev(pg, () => [...document.querySelectorAll('[data-slot="headline"] [data-count], #hero-h [data-count]')].map((e) => Number(e.dataset.count)));
    must(home.length >= 2, 'no headline numbers');
    if (!built('/agency/nhai/')) return 'no /agency/nhai/ in this build';
    await pg.goto(BASE + '/agency/nhai/', {waitUntil: 'load'});
    const note = await ev(pg, () => document.querySelector('[data-tile="late"] .fv-tnote')?.textContent ?? '');
    const nums = (note.match(/\d[\d,]*/g) ?? []).map((x) => Number(x.replace(/,/g, '')));
    must(nums[0] === home[0] && nums[1] === home[1], `home says ${home[0]} of ${home[1]}, the agency page "${note}"`);
    return `${home[0]} of ${home[1]} on both`;
  });
  await ctx.close();
}
function built(path) {
  return existsSync(join(EXPORT, path.replace(/^\//, ''), 'index.html'));
}

// ------------------------------------------------------------------------------------------------ stretches
// Records on one stretch (stretch_groups.py, contract 2.22): one line per stretch on the map, the lead's card and page
// list the others, the others' pages point to the lead. Ahmedabad–Godhra (NH-47 / old NH-59, km 4.2–122.42) is the
// worked case: four NHAI records, one line.
const AHMEDABAD_GODHRA = ['nhai-n-04006-03001-gj', 'nhai-n-04006-03002-gj', 'nhai-n-04006-03005-gj', 'nhai-n-04006-03006-gj'];
async function auditStretches(vp) {
  const L = existsSync(join(EXPORT, 'd/lines.json')) ? JSON.parse(readFileSync(join(EXPORT, 'd/lines.json'), 'utf8')) : null;
  const S = existsSync(join(EXPORT, 'd/search.json')) ? JSON.parse(readFileSync(join(EXPORT, 'd/search.json'), 'utf8')) : null;
  if (!L || !S) return notes.push('stretches: no d/lines.json or d/search.json; the checks did not run');
  const T0 = {page: 'stretches', vp, path: '/d/lines.json'};
  const drawn = new Set(L.ids);
  const under = new Map(S.projects.filter((p) => p[18]).map((p) => [p[0], p[18]]));
  let lead = null;
  await step(T0, 'Ahmedabad–Godhra draws one line', async () => {
    const on = AHMEDABAD_GODHRA.filter((id) => drawn.has(id));
    must(on.length === 1, `${on.length} lines: ${on.join(', ')}`);
    lead = on[0];
    must(AHMEDABAD_GODHRA.filter((id) => id !== lead).every((id) => under.get(id) === lead), 'the other three are not under the drawn one');
    return lead;
  });
  await step(T0, 'no two drawn road lines from one stretch', async () => {
    const bad = L.ids.filter((id) => under.has(id));
    must(!bad.length, `${bad.length} drawn records sit under another: ${bad.slice(0, 4).join(', ')}`);
    const leads = new Set(under.values());
    return `${L.ids.length} lines; ${under.size} records drawn under ${leads.size} others`;
  });
  if (!lead) return;
  const ctx = await newCtx(vp);
  if (built(`/p/${lead}/`)) {
    const P = {page: `stretch lead ${lead}`, vp, path: `/p/${lead}/`};
    P.pg = await open(ctx, P.path);
    await step(P, 'the lead\'s page lists the other contracts on its stretch', async () => {
      const n = await ev(P.pg, () => document.querySelectorAll('[data-slot="stretch-others"] li').length);
      must(n === 3, `${n} listed`);
      return `${n} others`;
    });
    await P.pg.close();
  }
  const other = AHMEDABAD_GODHRA.find((id) => id !== lead && built(`/p/${id}/`));
  if (other) {
    const O = {page: `stretch member ${other}`, vp, path: `/p/${other}/`};
    O.pg = await open(ctx, O.path);
    await step(O, 'another record\'s page links to the line its stretch is drawn as', async () => {
      const href = await ev(O.pg, () => document.querySelector('[data-slot="stretch-lead"] a')?.getAttribute('href') ?? null);
      must(href === `/p/${lead}/`, `links to ${href}`);
    });
    await O.pg.close();
  }
  if (vp === 'desktop') {
    const H = {page: 'stretch card', vp, path: '/'};
    H.pg = await open(ctx, '/');
    const pg = H.pg;
    await step(H, 'the stretch\'s map card lists the other 3 contracts', async () => {
      await mapReady(pg);
      await homeSettled(pg);
      const g = L.g[L.ids.indexOf(lead)];
      const flat = Array.isArray(g[0]) ? g[0] : g;
      const k = Math.floor(flat.length / 4) * 2;
      const at = [flat[k] / 1000, flat[k + 1] / 1000];
      await ev(pg, (c) => window.__audit.jump(c, 10), at);
      await idle(pg);
      const pt = await ev(pg, (c) => {
        const m = window.__audit.map();
        const p = m.project(c);
        const r = m.getCanvas().getBoundingClientRect();
        return [r.left + p.x, r.top + p.y];
      }, at);
      await pg.mouse.click(pt[0], pt[1]);
      must(await waitFor(pg, () => document.querySelectorAll('[data-slot="stretch-others"] li').length > 0, null, 8000), 'no list under the card');
      const n = await ev(pg, () => document.querySelectorAll('[data-slot="stretch-others"] li').length);
      must(n === 3, `${n} listed`);
      return `${n} other contracts under the card`;
    }, 60000);
    await H.pg.close();
  }
  await ctx.close();
}

// ------------------------------------------------------------------------------------------------ agencies and builders
// The agency and builder pages (contract 2.21): every agency and builder of the build's data is a row and a plain link
// in its hub's table; a page's tiles and table cells are the data's; every chart has a caption, its figures as text
// (bar rows, or a hidden table under the columns) and bars within their track, others / not-named rows off the scale;
// status bars carry their text; the tables sort both ways by a column (aria-sort follows) and the group chips, name
// search and agency / state filters narrow rows and charts together with a live count; contracts are grouped by status
// (being built open) with their sources once per group; no name that reads as a person's is shown (the backend's own
// rule, names.reads_as_person, run over every builder name the pages show); the per-builder lateness line appears only
// when config/builders.toml switches it on; project pages link the builder's page.
//   FIRMS_SHOTS   a folder: screenshots of the hubs and a page of each kind (phone and desktop)
const FIRMS_SHOTS = env.FIRMS_SHOTS ? resolve(env.FIRMS_SHOTS) : null;
async function firmsShot(pg, name) {
  if (!FIRMS_SHOTS) return;
  mkdirSync(FIRMS_SHOTS, {recursive: true});
  await pg.screenshot({path: join(FIRMS_SHOTS, name + '.png'), fullPage: true}).catch(() => {});
}
/** The backend's person-name rule over a list of names: those that read as a person's (empty when all are firms). */
async function personNamed(list) {
  const {spawnSync} = await import('node:child_process');
  const r = spawnSync('uv', ['run', '--frozen', 'python', '-c', 'import json,sys\nfrom infra_tracker import names\nprint(json.dumps([n for n in json.load(sys.stdin) if names.reads_as_person(n) or names.classify(n) != "company"]))'], {cwd: resolve(APP, '..'), input: JSON.stringify(list), encoding: 'utf8'});
  if (r.status !== 0) throw new Fail('could not run the backend name rule: ' + (r.stderr || r.error?.message || '').split('\n').slice(-2).join(' '));
  return JSON.parse(r.stdout.trim().split('\n').pop());
}
async function auditFirms(vp) {
  const A = existsSync(join(APP, '.data/agencies.json')) ? JSON.parse(readFileSync(join(APP, '.data/agencies.json'), 'utf8')) : {rows: []};
  const B = existsSync(join(APP, '.data/builders.json')) ? JSON.parse(readFileSync(join(APP, '.data/builders.json'), 'utf8')) : {rows: []};
  if (!A.rows.length && !B.rows.length) {
    notes.push('agencies / builders: the build has no agency or builder data; the checks did not run');
    return;
  }
  const built = (path) => existsSync(join(EXPORT, path.replace(/^\//, ''), 'index.html'));
  const ctx = await newCtx(vp);
  const page = async (label, path) => {
    const T = {page: label, vp, path};
    T.pg = await open(ctx, path);
    return T;
  };
  const basics = (T) => ev(T.pg, () => ({h1: [...document.querySelectorAll('h1')].map((h) => h.textContent.trim()), answer: document.querySelector('.f-answer')?.textContent.replace(/\s+/g, ' ').trim() ?? '', asOf: document.querySelector('[data-slot="as-of"]')?.textContent.trim() ?? '', next: [...document.querySelectorAll('[data-slot="next-steps"] a')].map((a) => a.getAttribute('href')), crumbs: [...document.querySelectorAll('.crumbs a')].map((a) => a.getAttribute('href')), text: document.querySelector('main')?.innerText ?? ''}));
  const num = (n) => new Intl.NumberFormat('en-IN').format(n);
  const lateLine = /past the original due date/;

  // ---- the charts and tables (components/firms/viz.tsx, table-tools.tsx)
  // every figure: a caption that names it; columns: the SVG hidden from screen readers and a table with the same
  // figures; bars: each row a label and a value as text, the bar no longer than the largest
  const charts = (T) =>
    ev(T.pg, () =>
      [...document.querySelectorAll('main figure.fv-fig')].map((f) => {
        const cap = document.getElementById(f.getAttribute('aria-labelledby') ?? '')?.textContent.trim() ?? '';
        const svg = f.querySelector('svg.fv-colsvg');
        const tr = [...f.querySelectorAll('table.sr-only tbody tr')].map((r) => [r.querySelector('th')?.textContent.trim() ?? '', r.querySelector('td')?.textContent.trim() ?? '']);
        const hrows = [...f.querySelectorAll('.fv-hrow')].map((r) => ({label: r.querySelector('.fv-hlabel')?.textContent.trim() ?? '', val: r.querySelector('.fv-hval')?.textContent.trim() ?? '', href: r.querySelector('.fv-hlabel a')?.getAttribute('href') ?? null, hidden: r.hidden, total: r.classList.contains('is-total'), w: r.querySelector('.fv-ibar > span')?.getBoundingClientRect().width ?? 0, track: r.querySelector('.fv-htrack')?.getBoundingClientRect().width ?? 0}));
        return {slot: f.dataset.slot, cap, cols: svg ? svg.querySelectorAll(':scope > svg').length : 0, svgHidden: svg ? svg.getAttribute('aria-hidden') === 'true' : true, tr, hrows};
      }),
    );
  const chartsOk = async (T, want) => {
    const cs = await charts(T);
    for (const w of want) must(cs.some((c) => c.slot === 'chart-' + w), `no chart ${w} (have ${cs.map((c) => c.slot).join(', ')})`);
    for (const c of cs) {
      must(c.cap.length > 3, `${c.slot}: no caption naming it`);
      if (c.cols) {
        must(c.svgHidden, `${c.slot}: the SVG is not hidden from screen readers`);
        must(c.tr.length === c.cols && c.tr.every(([l, v]) => l && v), `${c.slot}: ${c.tr.length} table rows for ${c.cols} columns`);
      } else {
        must(c.hrows.length > 0, `${c.slot}: no rows`);
        must(c.hrows.every((r) => r.label && r.val), `${c.slot}: a row without its label or value`);
        must(c.hrows.every((r) => r.w <= r.track + 0.5), `${c.slot}: a bar longer than its track`);
        const bars = c.hrows.filter((r) => !r.total && !r.hidden);
        must(bars.every((r) => r.w > 0), `${c.slot}: a row with a value and no bar`);
        must(c.hrows.filter((r) => r.total).every((r) => r.w === 0), `${c.slot}: an others / not-named row drawn on the scale`);
      }
    }
    return cs;
  };
  const statusOk = (T) =>
    ev(T.pg, () => [...document.querySelectorAll('main [data-slot="status-bar"] [role="img"]')].map((x) => ({label: x.getAttribute('aria-label') ?? '', parts: x.children.length})));
  const tiles = (T) => ev(T.pg, () => Object.fromEntries([...document.querySelectorAll('main [data-slot="tiles"] [data-tile]')].map((x) => [x.dataset.tile, x.querySelector('.fv-tval')?.textContent.trim() ?? ''])));
  // the table tools work after hydration: wait until React owns the tools
  const toolsReady = (T) => waitFor(T.pg, () => {
    const el = document.querySelector('[data-slot="table-tools"]');
    return !!el && Object.keys(el).some((k) => k.startsWith('__reactFiber$') || k.startsWith('__reactProps$'));
  }, undefined, 20000);
  const visibleRows = (T, table, key) => ev(T.pg, ([tb, k]) => [...document.querySelectorAll(`#${tb} tbody tr[data-row]`)].filter((r) => !r.hidden).map((r) => (k === 'name' ? (r.querySelector('a')?.textContent ?? '').trim().toLowerCase() : Number(r.getAttribute('data-v-' + k)))), [table, key]);
  const sortOk = async (T, table, key, desc) => {
    const btn = T.pg.locator(`#${table} thead th[data-key="${key}"] button.fv-sort`);
    await press(T, btn);
    const want = desc ? 'descending' : 'ascending';
    must(await waitFor(T.pg, ([tb, k, w]) => document.querySelector(`#${tb} thead th[data-key="${k}"]`)?.getAttribute('aria-sort') === w, [table, key, want]), `${key}: aria-sort is not ${want} after a click`);
    const v = await visibleRows(T, table, key);
    for (let i = 1; i < v.length; i++) {
      const c = typeof v[i] === 'string' ? v[i - 1].localeCompare(v[i]) : v[i - 1] - v[i];
      must(desc ? c >= 0 : c <= 0, `${key} ${want}: row ${i} (${v[i - 1]} then ${v[i]}) out of order`);
    }
    const others = await ev(T.pg, ([tb, k]) => [...document.querySelectorAll(`#${tb} thead th[data-key]`)].filter((x) => x.dataset.key !== k && x.getAttribute('aria-sort') !== 'none').length, [table, key]);
    must(!others, `${others} other headings still marked sorted`);
    return `${key} ${want === 'descending' ? '↓' : '↑'}`;
  };
  const countText = (T) => ev(T.pg, () => document.querySelector('[data-slot="table-count"]')?.textContent.trim() ?? '');

  // ---- /agencies/
  {
    const T = await page('agencies hub', '/agencies/');
    const late = A.rows.filter((r) => r.late.of >= 10);
    const pct = (r) => Math.round((r.late.late / r.late.of) * 100);
    await step(T, 'agencies hub: one heading, a table row and plain link per agency, the counts, MoRTH outside every figure', async () => {
      const a = await basics(T);
      must(a.h1.length === 1, `${a.h1.length} h1`);
      const rows = await ev(T.pg, () => [...document.querySelectorAll('#agencies-table tbody tr[data-row]')].map((r) => ({href: r.querySelector('td a')?.getAttribute('href'), cells: [...r.querySelectorAll('td')].map((c) => c.textContent.trim())})));
      const hrefs = rows.map((r) => r.href);
      must(rows.length === A.rows.length, `${rows.length} table rows for ${A.rows.length} agencies`);
      for (const r of A.rows) must(hrefs.includes(`/agency/${r.slug}/`), `no link to /agency/${r.slug}/`);
      for (const h of hrefs) must(built(h), `${h} is not built`);
      must(!hrefs.some((h) => /morth/.test(h)), 'MoRTH has an agency page link');
      const nh = A.rows.find((r) => r.slug === 'nhai');
      if (nh) {
        const c = rows.find((r) => r.href === '/agency/nhai/').cells;
        must(c[1] === num(nh.records) && c[3] === num(nh.late.late), `NHAI row "${c.slice(1, 4).join(' | ')}" does not match ${nh.records} / ${nh.late.late}`);
        if (nh.late.of) must(c[4] === num(pct(nh)) + '%', `NHAI % late "${c[4]}" is not ${pct(nh)}%`);
      }
      must(a.answer.includes(num(A.rows.length)), `answer "${a.answer}" does not give ${A.rows.length} agencies`);
      if (A.older?.morth) must(await T.pg.locator('[data-slot="older-morth"]').count(), 'no MoRTH older-records note');
      must(/as of|Status as of/.test(a.asOf), `no as-of line ("${a.asOf}")`);
      for (const h of a.next) must(built(h.split(/[?#]/)[0]), `next step ${h} is not a built page`);
      return `${rows.length} agencies`;
    });
    await step(T, 'agencies hub charts: the late-share chart (agencies with 10+ being built), a status bar per row, text alternatives', async () => {
      const cs = await chartsOk(T, ['late-share']);
      const c = cs.find((x) => x.slot === 'chart-late-share');
      must(c.hrows.length === late.length, `${c.hrows.length} bars for ${late.length} agencies with 10+ being built`);
      for (const r of late) {
        const row = c.hrows.find((x) => x.href === `/agency/${r.slug}/`);
        must(row, `${r.slug} missing from the chart`);
        must(row.val.startsWith(num(pct(r)) + '%'), `${r.slug}: "${row.val}" is not ${pct(r)}%`);
      }
      const sb = await statusOk(T);
      must(sb.length === A.rows.length, `${sb.length} status bars for ${A.rows.length} rows`);
      must(sb.every((x) => x.label.length > 10 && x.parts > 0), 'a status bar without its text alternative');
      return `${c.hrows.length} bars, ${sb.length} status bars`;
    });
    await step(T, 'agencies table sorts by a column (both ways) and by name', async () => {
      must(await toolsReady(T), 'the table tools never hydrated');
      const out = [await sortOk(T, 'agencies-table', 'late_pct', true), await sortOk(T, 'agencies-table', 'late_pct', false), await sortOk(T, 'agencies-table', 'name', false), await sortOk(T, 'agencies-table', 'km', true), await sortOk(T, 'agencies-table', 'records', true)];
      return out.join(', ');
    });
    await step(T, 'agency group chips filter the table and the chart together, with a live count', async () => {
      must(await toolsReady(T), 'the table tools never hydrated');
      const kinds = [...new Set(A.rows.map((r) => r.kind))];
      const out = [];
      for (const k of kinds) {
        await press(T, T.pg.locator(`[data-kind-filter="${k}"]`));
        const n = A.rows.filter((r) => r.kind === k).length;
        must(await waitFor(T.pg, (n) => document.querySelectorAll('#agencies-table tbody tr[data-row]:not([hidden])').length === n, n), `${k}: the table does not show ${n} rows`);
        const r = await ev(T.pg, (k) => ({rows: [...document.querySelectorAll('#agencies-table tbody tr[data-row]:not([hidden])')].every((x) => x.dataset.kind === k), bars: [...document.querySelectorAll('[data-slot="chart-late-share"] .fv-hrow:not([hidden])')].every((x) => x.dataset.kind === k), pressed: document.querySelector(`[data-kind-filter="${k}"]`)?.getAttribute('aria-pressed')}), k);
        must(r.rows && r.bars, `${k}: a row or bar of another group is still shown`);
        must(r.pressed === 'true', `${k}: the chip is not marked pressed`);
        const ct = await countText(T);
        must(ct.startsWith(num(n) + ' of ' + num(A.rows.length)), `${k}: count "${ct}"`);
        out.push(`${k} ${n}`);
      }
      await press(T, T.pg.locator('[data-kind-filter=""]'));
      must(await waitFor(T.pg, (n) => document.querySelectorAll('#agencies-table tbody tr[data-row]:not([hidden])').length === n, A.rows.length), '"All" does not bring every row back');
      return out.join(', ');
    });
    if (vp === 'phone') await hscrollCheck(T);
    await firmsShot(T.pg, `agencies-${vp}`);
    await commonChecks(T, ctx);
    await T.pg.close();
  }
  // ---- /agency/nhai/ (the richest) and one metro corporation with lines
  const nhai = A.rows.find((r) => r.slug === 'nhai');
  const metroAg = A.rows.filter((r) => r.kind === 'metro').sort((x, y) => y.records - x.records)[0];
  for (const ag of [nhai, metroAg].filter(Boolean)) {
    const T = await page(`agency ${ag.slug}`, `/agency/${ag.slug}/`);
    await step(T, `agency ${ag.slug}: heading, tiles as in the data, source and date, links to built pages`, async () => {
      const a = await basics(T);
      must(a.h1.length === 1 && a.h1[0] === ag.long, `h1 "${a.h1[0]}"`);
      must(a.crumbs.includes('/agencies/'), 'no breadcrumb to Agencies');
      const tl = await tiles(T);
      must(tl.projects === num(ag.records), `projects tile "${tl.projects}" is not ${ag.records}`);
      must(tl.building === num(ag.by_status.building ?? 0), `being-built tile "${tl.building}"`);
      if (ag.late.of) must(tl.late === num(Math.round((ag.late.late / ag.late.of) * 100)) + '%', `late tile "${tl.late}"`);
      must(/Source/.test(a.asOf) && /as of/.test(a.asOf), `source line "${a.asOf}"`);
      const links = await ev(T.pg, () => [...document.querySelectorAll('main a[href^="/"]')].map((x) => x.getAttribute('href').split(/[?#]/)[0]).filter((h) => h !== '/'));
      for (const h of [...new Set(links)]) must(built(h), `${h} is not built`);
      if (ag.kind === 'metro') {
        const lines = await ev(T.pg, () => document.querySelectorAll('[data-slot="agency-lines"] li').length);
        must(lines === ag.lines.length, `${lines} lines shown for ${ag.lines.length}`);
      }
      if (ag.slug === 'nhai') {
        must(await T.pg.locator('#s-nhai-lists').count(), "no NHAI's own lists section");
        must(await T.pg.locator('[data-slot="agency-late"]').count(), 'no lateness section');
        if (ag.terminated.length) must((await ev(T.pg, () => document.querySelectorAll('[data-slot="agency-cancelled"] li').length)) === ag.terminated.length, 'cancelled list does not match the data');
      }
      return Object.entries(tl).map(([k, v]) => `${k} ${v}`).join(', ');
    });
    await step(T, `agency ${ag.slug} charts: status bar, delay histogram, awards per year, builders, states; each with its text`, async () => {
      const want = [];
      if (ag.late.of && ag.late.bins) want.push('c-late');
      const y0 = Number((A.as_of ?? '').slice(0, 4)) - 9; // the page shows the last 10 years
      if (Object.entries(ag.contracts?.years ?? {}).some(([y, v]) => Number(y) >= y0 && v.n > 0)) want.push('c-awards');
      if (ag.builders.length) want.push('c-builders');
      if (ag.states.length > 1) want.push('c-states');
      const cs = await chartsOk(T, want);
      const sb = await statusOk(T);
      must(sb.length === 1 && sb[0].label.includes(num(ag.records)), `status bar "${sb[0]?.label}"`);
      const hist = cs.find((c) => c.slot === 'chart-c-late');
      if (hist) {
        const sum = hist.tr.reduce((s, [, v]) => s + Number(v.replace(/,/g, '')), 0);
        must(sum === ag.late.of, `the histogram adds to ${sum}, not ${ag.late.of} being built with a due date`);
      }
      const bl = cs.find((c) => c.slot === 'chart-c-builders');
      if (bl) {
        const named = bl.hrows.filter((r) => r.href);
        must(named.length === Math.min(10, ag.builders.length), `${named.length} builder bars for ${ag.builders.length} builders`);
        must(named.every((r) => /^\/builder\/[^/]+\/$/.test(r.href) && built(r.href)), 'a builder bar without a built builder page');
        if (ag.contracts?.held) must(bl.hrows.some((r) => r.total && r.val === num(ag.contracts.held)), 'no "not named here" row with the held count');
      }
      return cs.map((c) => c.slot.replace('chart-', '') + ` ${c.cols || c.hrows.length}`).join(', ');
    });
    if (vp === 'phone') await hscrollCheck(T);
    await firmsShot(T.pg, `agency-${ag.slug}-${vp}`);
    await commonChecks(T, ctx);
    await T.pg.close();
  }
  // ---- /builders/ and the builder with the most contracts
  if (B.rows.length) {
    const T = await page('builders hub', '/builders/');
    let shown = [];
    await step(T, 'builders hub: a table row and plain link per builder, most contracts first, held-back counts without names', async () => {
      const a = await basics(T);
      must(a.h1.length === 1, `${a.h1.length} h1`);
      const rows = await ev(T.pg, () => [...document.querySelectorAll('#builders-table tbody tr[data-row]')].map((r) => ({href: r.querySelector('td a')?.getAttribute('href'), name: r.querySelector('td a')?.textContent.trim(), contracts: r.querySelectorAll('td')[1]?.textContent.trim()})));
      must(rows.length === B.rows.length, `${rows.length} rows for ${B.rows.length} builders`);
      must(rows.every((r, i) => r.href === `/builder/${B.rows[i].slug}/`), 'not in the data order (most contracts first)');
      must(rows.every((r, i) => r.contracts === num(B.rows[i].contracts)), 'a contract count that differs from the data');
      for (const r of rows.slice(0, 30)) must(built(r.href), `${r.href} is not built`);
      for (let i = 1; i < B.rows.length; i++) must(B.rows[i - 1].contracts >= B.rows[i].contracts, 'builders are not sorted by contract count');
      must(await T.pg.locator('[data-slot="builders-held"]').count(), 'no held-back line');
      shown = rows.map((r) => r.name);
      return `${rows.length} builders`;
    });
    await step(T, 'builders hub charts: top 15 by contracts and by work being built, linked, with inline bars in the table', async () => {
      const cs = await chartsOk(T, ['c-top-contracts', 'c-top-value']);
      const top = cs.find((c) => c.slot === 'chart-c-top-contracts');
      must(top.hrows.length === Math.min(15, B.rows.length), `${top.hrows.length} bars in the top-by-contracts chart`);
      must(top.hrows[0].href === `/builder/${B.rows[0].slug}/` && top.hrows[0].val === num(B.rows[0].contracts), `first bar ${top.hrows[0].href} ${top.hrows[0].val}`);
      const val = cs.find((c) => c.slot === 'chart-c-top-value');
      must(val.hrows.length > 0 && val.hrows.length <= 15, `${val.hrows.length} bars in the top-by-value chart`);
      const vs = val.hrows.map((r) => Number(r.val.replace(/,/g, '')));
      must(vs.every((v, i) => !i || vs[i - 1] >= v), 'the value chart is not largest first');
      const ibars = await ev(T.pg, () => document.querySelectorAll('#builders-table tbody tr[data-row] .fv-ibar').length);
      must(ibars === B.rows.length, `${ibars} inline bars for ${B.rows.length} rows`);
      return `${top.hrows.length} + ${val.hrows.length} bars`;
    });
    await step(T, 'builders table sorts, and the name search, agency and state filters narrow it with a live count', async () => {
      must(await toolsReady(T), 'the table tools never hydrated');
      const out = [await sortOk(T, 'builders-table', 'done', true), await sortOk(T, 'builders-table', 'done', false), await sortOk(T, 'builders-table', 'cr', true), await sortOk(T, 'builders-table', 'name', false), await sortOk(T, 'builders-table', 'contracts', true)];
      // search: a word from the top builder's name
      const word = (B.rows[0].name.split(/\s+/).find((w) => w.length > 4) ?? B.rows[0].name).toLowerCase();
      const n = B.rows.filter((r) => r.name.toLowerCase().includes(word)).length;
      await T.pg.locator('[data-slot="table-search"]').fill(word);
      must(await waitFor(T.pg, (n) => document.querySelectorAll('#builders-table tbody tr[data-row]:not([hidden])').length === n, n), `search "${word}" does not leave ${n} rows`);
      must((await countText(T)).startsWith(num(n) + ' of '), `count "${await countText(T)}" after the search`);
      await T.pg.locator('[data-slot="table-search"]').fill('');
      // agency filter: the second-most-common agency (NHAI is nearly everyone)
      const opts = await ev(T.pg, () => [...document.querySelectorAll('[data-slot="table-agency"] option')].map((o) => o.value).filter(Boolean));
      const ag = opts[1] ?? opts[0];
      const nAg = B.rows.filter((r) => r.agencies.some((a) => a.key === ag)).length;
      await T.pg.locator('[data-slot="table-agency"]').selectOption(ag);
      must(await waitFor(T.pg, (n) => document.querySelectorAll('#builders-table tbody tr[data-row]:not([hidden])').length === n, nAg), `agency ${ag} does not leave ${nAg} rows`);
      // and a state on top of it
      const st = await ev(T.pg, () => [...document.querySelectorAll('#builders-table tbody tr[data-row]:not([hidden])')][0]?.dataset.states.split(' ')[0] ?? '');
      if (st) {
        await T.pg.locator('[data-slot="table-state"]').selectOption(st);
        const ok = await waitFor(T.pg, ([a, s]) => {
          const v = [...document.querySelectorAll('#builders-table tbody tr[data-row]:not([hidden])')];
          return v.length > 0 && v.every((r) => r.dataset.agencies.split(' ').includes(a) && r.dataset.states.split(' ').includes(s));
        }, [ag, st]);
        must(ok, `agency ${ag} + state ${st}: a row that does not match`);
        await T.pg.locator('[data-slot="table-state"]').selectOption('');
      }
      await T.pg.locator('[data-slot="table-agency"]').selectOption('');
      must(await waitFor(T.pg, (n) => document.querySelectorAll('#builders-table tbody tr[data-row]:not([hidden])').length === n, B.rows.length), 'clearing the filters does not bring every row back');
      return `${out.join(', ')}; "${word}" ${n}; ${ag} ${nAg}${st ? ' + ' + st : ''}`;
    }, 90000);
    await step(T, 'no builder name on the hub reads as a person (backend rule)', async () => {
      const bad = await personNamed(shown);
      must(!bad.length, `${bad.length}: ${bad.slice(0, 3).join(' | ')}`);
      return `${shown.length} names checked`;
    }, 120000);
    if (vp === 'phone') await hscrollCheck(T);
    await firmsShot(T.pg, `builders-${vp}`);
    await commonChecks(T, ctx);
    await T.pg.close();

    const b = B.rows[0];
    const T2 = await page(`builder ${b.slug}`, `/builder/${b.slug}/`);
    await step(T2, `builder ${b.slug}: tiles and contracts as in the data, grouped by status, sources once per group, lateness only when switched on`, async () => {
      const a = await basics(T2);
      must(a.h1.length === 1 && a.h1[0] === b.name, `h1 "${a.h1[0]}"`);
      must(a.crumbs.includes('/builders/'), 'no breadcrumb to Builders');
      const tl = await tiles(T2);
      must(tl.contracts === num(b.contracts), `contracts tile "${tl.contracts}" is not ${b.contracts}`);
      const g = await ev(T2.pg, () => [...document.querySelectorAll('[data-slot="builder-contracts"] details.fv-group')].map((d) => ({k: d.dataset.slot.replace('group-', ''), open: d.open, n: d.querySelectorAll('[data-slot="contract"]').length, src: d.querySelector('.fv-gsrc')?.textContent.trim() ?? '', links: [...d.querySelectorAll('[data-slot="contract-source"]')].map((x) => x.getAttribute('aria-label') ?? ''), pages: [...d.querySelectorAll('.fv-cname a')].map((x) => x.getAttribute('href'))})));
      const total = g.reduce((s, x) => s + x.n, 0);
      must(total === b.contracts, `${total} contracts shown for ${b.contracts}`);
      for (const x of g) {
        must(x.n === b.items.filter((i) => i.status === x.k).length, `${x.k}: ${x.n} shown`);
        must(/^Sources: .+/.test(x.src), `${x.k}: no sources line`);
        must(x.links.every((l) => /^Source: .+, as of .+/.test(l)), `${x.k}: a source link without its name and date`);
        must(x.open === (x.k === 'building' || g.length === 1), `${x.k}: ${x.open ? 'open' : 'folded'}`);
        for (const h of x.pages) must(built(h), `${h} is not built`);
      }
      must(!(await ev(T2.pg, () => /as of .+as of /s.test(document.querySelector('[data-slot="contract"] .fv-cmeta')?.textContent ?? ''))), 'the per-contract "as of" repeat is back');
      must(B.settings.builder_lateness ? true : !lateLine.test(a.text) && !tl.late, 'lateness is shown though builder_lateness is off');
      return g.map((x) => `${x.k} ${x.n}${x.open ? ' (open)' : ''}`).join(', ');
    });
    await step(T2, `builder ${b.slug} charts: status bar, agencies (linked), states, awards per year`, async () => {
      const want = ['c-agencies'];
      if (b.states.length) want.push('c-states');
      const y0 = Number((B.as_of ?? '').slice(0, 4)) - 9;
      if (b.items.some((i) => Number((i.date ?? '').slice(0, 4)) >= y0)) want.push('c-awards');
      const cs = await chartsOk(T2, want);
      const sb = await statusOk(T2);
      must(sb.length === 1 && sb[0].label.includes(num(b.contracts)), `status bar "${sb[0]?.label}"`);
      const ag = cs.find((c) => c.slot === 'chart-c-agencies');
      must(ag.hrows.length === Math.min(10, b.agencies.length), `${ag.hrows.length} agency bars for ${b.agencies.length}`);
      must(ag.hrows.every((r) => !r.href || built(r.href)), 'an agency bar linking to a page that is not built');
      return cs.map((c) => c.slot.replace('chart-', '') + ` ${c.cols || c.hrows.length}`).join(', ');
    });
    await step(T2, 'no name on the builder page reads as a person (backend rule)', async () => {
      const names = await ev(T2.pg, () => [document.querySelector('h1')?.textContent.trim(), ...[...document.querySelectorAll('#s-about dd span')].flatMap((s) => s.textContent.split(/,\s*| and /))].filter((x) => x && /[A-Za-z]{3}/.test(x) && !/\d/.test(x)));
      const bad = await personNamed([...new Set([b.name, ...b.also_written, ...b.project_companies])]);
      must(!bad.length, `${bad.length}: ${bad.slice(0, 3).join(' | ')}`);
      return `${names.length} names on the page`;
    }, 120000);
    if (vp === 'phone') await hscrollCheck(T2);
    await firmsShot(T2.pg, `builder-${b.slug}-${vp}`);
    await commonChecks(T2, ctx);
    await T2.pg.close();

    // ---- a project page names its builder with a link to the builder's page
    // a project page whose builder has a page (the build's own HTML says which do)
    const pid = Object.keys(B.by_project ?? {}).find((id) => built(`/p/${id}/`) && readFileSync(join(EXPORT, 'p', id, 'index.html'), 'utf8').includes('data-slot="builder-link"')) ?? Object.keys(B.by_project ?? {}).find((id) => built(`/p/${id}/`));
    if (pid) {
      const T3 = await page(`project ${pid} (builder link)`, `/p/${pid}/`);
      await step(T3, 'project page: the builder is a link to its builder page', async () => {
        const h = await ev(T3.pg, () => document.querySelector('[data-slot="builder-link"]')?.getAttribute('href') ?? null);
        if (!h) {
          const named = await ev(T3.pg, () => document.querySelector('[data-slot="builder"] b')?.textContent.trim() ?? '');
          must(!named, `builder "${named}" shown without a link`);
          return 'this project names no builder with a page';
        }
        must(/^\/builder\/[^/]+\/$/.test(h) && built(h), `builder link ${h}`);
        return h;
      });
      await T3.pg.close();
    }
  }
  await ctx.close();
}


// ------------------------------------------------------------------------------------------------ the shell
// docs/redesign/shell.md: the top bar on every page; on phones the sections in a bottom tab bar that never covers
// the end of the page; stage pages (the map behind, the sheet over it, its own scroll on wide screens) and reading
// pages; the colophon's links; the theme switch; the bar's search and its "/" shortcut.
/** A PNG (8-bit RGB or RGBA, as Chromium writes screenshots) as {w, h, px: RGB triplets}. */
function decodePng(buf) {
  let p = 8, w = 0, h = 0, ct = 0;
  const idat = [];
  while (p < buf.length) {
    const len = buf.readUInt32BE(p), type = buf.toString('latin1', p + 4, p + 8), data = buf.subarray(p + 8, p + 8 + len);
    if (type === 'IHDR') (w = data.readUInt32BE(0)), (h = data.readUInt32BE(4)), (ct = data[9]);
    else if (type === 'IDAT') idat.push(data);
    else if (type === 'IEND') break;
    p += 12 + len;
  }
  const bpp = ct === 6 ? 4 : 3, stride = w * bpp, raw = inflateSync(Buffer.concat(idat)), out = Buffer.alloc(stride * h);
  for (let y = 0; y < h; y++) {
    const f = raw[y * (stride + 1)], row = raw.subarray(y * (stride + 1) + 1, (y + 1) * (stride + 1));
    for (let x = 0; x < stride; x++) {
      const a = x >= bpp ? out[y * stride + x - bpp] : 0, b = y ? out[(y - 1) * stride + x] : 0, c = x >= bpp && y ? out[(y - 1) * stride + x - bpp] : 0;
      const pa = Math.abs(b - c), pb = Math.abs(a - c), pc = Math.abs(a + b - 2 * c);
      const pred = f === 1 ? a : f === 2 ? b : f === 3 ? (a + b) >> 1 : f === 4 ? (pa <= pb && pa <= pc ? a : pb <= pc ? b : c) : 0;
      out[y * stride + x] = (row[x] + pred) & 255;
    }
  }
  const px = Buffer.alloc(w * h * 3);
  for (let i = 0; i < w * h; i++) (px[i * 3] = out[i * bpp]), (px[i * 3 + 1] = out[i * bpp + 1]), (px[i * 3 + 2] = out[i * bpp + 2]);
  return {w, h, px};
}

// The top bar and the phone tab bar read as solid: page text scrolled under them never shows through. A reading page
// (/tenders/) scrolled so its text runs under both bars; each bar's surface photographed with the page's content and
// again with it hidden: the two must match (opaque below the high tier; the high tier's frosting, under a surface of
// 0.98, may leave a trace of it). Night and Field Atlas, mid and high tier.
async function auditBars(vp) {
  for (const theme of ['dark', 'light'])
    for (const tier of ['mid', 'high']) {
      const ctx = await newCtx(vp, {colorScheme: theme});
      await ctx.addInitScript((th) => {
        try {
          localStorage.setItem('rmw-theme', th);
        } catch {}
      }, theme);
      const T = {page: `bars ${theme === 'dark' ? 'Night' : 'Field Atlas'} ${tier}`, vp, path: `/tenders/?tier=${tier}`};
      T.pg = await open(ctx, T.path);
      const pg = T.pg;
      await step(T, 'the top bar' + (vp === 'phone' ? ' and the tab bar read' : ' reads') + ' as solid over scrolled text', async () => {
        await ev(pg, () => scrollTo(0, 640));
        await sleep(900);
        const boxes = await ev(pg, (phone) => {
          const head = document.querySelector('.site-head').getBoundingClientRect();
          const tab = phone ? document.querySelector('.tab-bar')?.getBoundingClientRect() : null;
          // the bar's surface condenses to 86% of its height on wide screens once the page scrolls: only that part
          const out = [{name: 'top bar', x: 0, y: 0, width: innerWidth, height: Math.floor(head.height * 0.86) - 3}];
          if (tab) out.push({name: 'tab bar', x: 0, y: Math.ceil(tab.top) + 3, width: innerWidth, height: Math.floor(tab.height) - 6});
          return out;
        }, vp === 'phone');
        const shots = async () => Promise.all(boxes.map((b) => pg.screenshot({clip: {x: b.x, y: b.y, width: b.width, height: b.height}}).then(decodePng)));
        const under = await ev(pg, () => {
          // text sits under the bars: the page's own words, not the bars'
          const at = (y) => document.elementsFromPoint(innerWidth / 2, y).some((e) => e.closest('main') && e.textContent.trim());
          return at(30);
        });
        const a = await shots();
        await ev(pg, () => document.querySelectorAll('main, footer').forEach((e) => (e.style.visibility = 'hidden')));
        await sleep(400);
        const b = await shots();
        await ev(pg, () => document.querySelectorAll('main, footer').forEach((e) => (e.style.visibility = '')));
        const high = await ev(pg, () => document.documentElement.dataset.tier === 'high');
        const out = [];
        boxes.forEach((box, i) => {
          let max = 0, n = 0;
          for (let k = 0; k < a[i].px.length; k++) {
            const d = Math.abs(a[i].px[k] - b[i].px[k]);
            if (d > max) max = d;
            if (d > 4) n++;
          }
          out.push({name: box.name, max, n});
        });
        must(under, 'no page text under the top bar to test with');
        // opaque: identical; frosted (high): a trace of 2% at most (a blurred one in a browser that frosts)
        const bad = out.filter((o) => (high ? o.max > 8 : o.n > 0));
        must(!bad.length, bad.map((o) => `${o.name}: text shows through (max ${o.max} levels, ${o.n} channels over 4)`).join('; '));
        return out.map((o) => `${o.name} max ${o.max}`).join(', ') + (high ? ' (frosted)' : ' (opaque)');
      });
      await pg.close();
      await ctx.close();
    }
}

async function auditShell(vp) {
  const ctx = await newCtx(vp);
  const phone = vp === 'phone';
  const SECS = ['highways', 'metro', 'rail', 'tenders', 'firms'];
  const pages = [
    {path: '/', label: 'shell home', stage: true, sec: null},
    {path: `/metro/${METRO_CITY}/`, label: 'shell metro city', stage: true, sec: 'metro'},
    {path: '/state/telangana/', label: 'shell state hub', stage: true, sec: null},
    {path: '/tenders/', label: 'shell tenders', stage: false, sec: 'tenders'},
  ];
  const hi = existsSync(join(EXPORT, 'hi', 'metro', METRO_CITY, 'index.html'));
  if (hi) pages.push({path: `/hi/metro/${METRO_CITY}/`, label: 'shell hi metro city', stage: true, sec: 'metro', lang: 'hi'});
  for (const P of pages) {
    const T = {page: P.label, vp, path: P.path};
    T.pg = await open(ctx, P.path);
    const pg = T.pg;
    await sleep(1200);
    await step(T, 'top bar: fixed, the stone and wordmark home link, five sections, search; the current section lit', async () => {
      const g = await ev(pg, (secs) => {
        const head = document.querySelector('.site-head');
        const cs = head && getComputedStyle(head);
        const sw = document.querySelector(innerWidth <= 720 ? '.tab-bar' : '.sec-switch');
        const segs = sw ? [...sw.querySelectorAll('a.seg')] : [];
        const lit = segs.filter((a) => getComputedStyle(a.querySelector('.seg-pill')).opacity === '1').map((a) => a.dataset.sec);
        const cur = segs.filter((a) => a.hasAttribute('aria-current')).map((a) => a.dataset.sec);
        const vt = segs.map((a) => getComputedStyle(a.querySelector('.seg-pill')).viewTransitionName).filter((n) => n && n !== 'none');
        const r = head?.getBoundingClientRect();
        const brand = head?.querySelector('a.brand');
        return {
          fixed: cs?.position, top: r ? Math.round(r.top) : null, h: r ? Math.round(r.height) : 0, vtHead: cs?.viewTransitionName,
          brand: brand ? new URL(brand.href).pathname : null, stone: !!brand?.querySelector('svg.stone-mark'), word: brand?.textContent.trim() ?? '',
          segs: segs.map((a) => a.dataset.sec), shown: !!sw && sw.getClientRects().length > 0, lit, cur, vt, sec: document.documentElement.dataset.sec ?? null,
          search: !!head?.querySelector('.bar-search'), other: innerWidth <= 720 ? getComputedStyle(document.querySelector('.sec-switch')).display : getComputedStyle(document.querySelector('.tab-bar')).display,
          about: [...(head?.querySelectorAll('a') ?? [])].filter((a) => /\/about\/$/.test(new URL(a.href).pathname) && a.getClientRects().length).length,
        };
      }, SECS);
      must(g.fixed === 'fixed' && g.top === 0, `the bar is ${g.fixed} at ${g.top}px`);
      must(g.vtHead === 'site-head', `the bar's view-transition-name is ${g.vtHead}`);
      must(/\/$/.test(g.brand) && g.stone && g.word, `brand link ${g.brand}, stone ${g.stone}, wordmark "${g.word}"`);
      must(g.shown && g.segs.join() === SECS.join(), `sections ${g.segs.join()} (shown: ${g.shown})`);
      must(g.other === 'none', phone ? 'the bar\'s switcher is also shown on a phone' : 'the tab bar is shown on a wide screen');
      must(g.search, 'no search button in the bar');
      must(!g.about, 'About is still a link in the bar');
      must(g.sec === P.sec, `html[data-sec] is ${g.sec}, expected ${P.sec}`);
      must(g.lit.join() === (P.sec ?? ''), `lit pill on [${g.lit}], expected [${P.sec ?? ''}]`);
      if (P.sec) must(g.cur.join() === P.sec && g.vt.join() === 'sec-pill', `aria-current on [${g.cur}], pill name [${g.vt}]`);
      return `bar ${g.h}px; ${P.sec ?? 'no section'} lit`;
    });
    if (phone)
      await step(T, 'phone tab bar: icons and names, 44 px targets, inside the safe area; nothing at the page\'s end sits under it', async () => {
        const g = await ev(pg, async () => {
          const bar = document.querySelector('.tab-bar');
          const r = bar.getBoundingClientRect();
          const links = [...bar.querySelectorAll('a.seg')].map((a) => { const q = a.getBoundingClientRect(); return {w: Math.round(q.width), h: Math.round(q.height), ico: !!a.querySelector('svg'), lab: a.querySelector('.seg-lab')?.textContent.trim()}; });
          // to the very end (a list that grows as it nears the end grows first)
          for (let i = 0, h = -1; i < 8 && h !== document.documentElement.scrollHeight; i++) {
            h = document.documentElement.scrollHeight;
            window.scrollTo(0, h);
            await new Promise((res) => setTimeout(res, 600));
          }
          const last = [...document.querySelectorAll('.site-foot a, .site-foot button, main a, main button')].filter((e) => e.getClientRects().length && (!e.checkVisibility || e.checkVisibility({contentVisibilityAuto: true, visibilityProperty: true})) && !e.closest('.site-head, .tab-bar, .stage, .map-slot, .f-map, details:not([open])')).map((e) => e.getBoundingClientRect()).sort((a, b) => b.bottom - a.bottom)[0];
          const foot = document.querySelector('.site-foot')?.getBoundingClientRect();
          return {top: Math.round(r.top), bottom: Math.round(r.bottom), vh: innerHeight, links, lastBottom: last ? Math.round(last.bottom) : null, footBottom: foot ? Math.round(foot.bottom) : null, fixed: getComputedStyle(bar).position, vt: getComputedStyle(bar).viewTransitionName};
        });
        must(g.fixed === 'fixed' && g.bottom === g.vh, `tab bar ${g.fixed}, bottom at ${g.bottom} of ${g.vh}`);
        must(g.vt === 'tab-bar', `tab bar view-transition-name ${g.vt}`);
        const small = g.links.filter((l) => l.w < 44 || l.h < 44 || !l.ico || !l.lab);
        must(!small.length, `tabs too small or without icon / name: ${JSON.stringify(small)}`);
        must(g.lastBottom !== null && g.lastBottom <= g.top, `the page's last control ends at ${g.lastBottom}px, under the tab bar at ${g.top}px`);
        must(g.footBottom !== null && g.footBottom <= g.top + 2, `the colophon ends at ${g.footBottom}px, under the tab bar at ${g.top}px`);
        await ev(pg, () => window.scrollTo(0, 0));
        return `${g.links.length} tabs; page ends at ${g.lastBottom}px above the bar at ${g.top}px`;
      });
    await step(T, P.stage ? 'stage page: the map is fixed behind the sheet; the sheet scrolls over it' : 'reading page: no map, a sheet over the survey-grid backdrop', async () => {
      if (P.stage) await mapReady(pg);
      await ev(pg, () => (window.scrollTo(0, 0), window.__audit.scrollTo(0, 0)));
      await sleep(300);
      const g = await ev(pg, async (isPhone) => {
        const sheet = document.querySelector('.lm-home') || document.querySelector('.frame');
        const box = sheet.querySelector('.f-map') || sheet.querySelector('.map-slot');
        const rect = (e) => { const r = e.getBoundingClientRect(); return [Math.round(r.left), Math.round(r.top), Math.round(r.right), Math.round(r.bottom)]; };
        const sc = window.__audit.sc();
        const before = {sheet: rect(sheet), box: box ? rect(box) : null, y: sc.scrollTop, win: scrollY};
        sc.scrollTop = Math.min(sc.scrollHeight - sc.clientHeight, 400);
        await new Promise((res) => setTimeout(res, 400));
        const after = {sheet: rect(sheet), box: box ? rect(box) : null, y: sc.scrollTop, win: scrollY};
        // what is on top just above the sheet's top edge (phones) / right of the sheet (wide): the map, or its overlays
        const m = window.__audit.map();
        const pad = m?.getPadding?.() ?? null;
        const canvas = document.querySelector('.map-wrap canvas')?.getBoundingClientRect();
        sc.scrollTop = 0;
        await new Promise((res) => setTimeout(res, 300));
        // the middle of the part of the map in view (overlays keep to its edges)
        const probe = isPhone ? document.elementFromPoint(Math.round(innerWidth * 0.6), Math.round(((before.box?.[1] ?? 0) + (before.box?.[3] ?? 0)) / 2)) : document.elementFromPoint(innerWidth - 160, Math.round(innerHeight / 2));
        return {
          before, after, own: sc !== document.scrollingElement, pos: box ? getComputedStyle(box).position : null, z: box ? getComputedStyle(box).zIndex : null,
          pad: pad ? [pad.left, pad.top] : null, canvas: canvas ? [Math.round(canvas.left), Math.round(canvas.top), Math.round(canvas.width), Math.round(canvas.height)] : null,
          probe: probe ? (probe.closest('.map-wrap') ? 'map' : window.__audit.desc(probe)) : null, vw: innerWidth, vh: innerHeight,
          backdrop: getComputedStyle(document.querySelector('.frame') || document.body, '::before').position,
        };
      }, phone);
      if (!P.stage) {
        must(!g.before.box, 'a reading page has a map box');
        must(!g.own && g.after.win > 0, `the window does not scroll (${g.after.win})`);
        must(g.backdrop === 'fixed', `no fixed backdrop behind the sheet (${g.backdrop})`);
        return `window scrolls to ${g.after.win}`;
      }
      must(g.pos === 'fixed' && g.z === '-1', `the map's box is ${g.pos}, z-index ${g.z}`);
      must(g.after.y > g.before.y, `the sheet did not scroll (${g.before.y} -> ${g.after.y})`);
      must(JSON.stringify(g.before.box) === JSON.stringify(g.after.box), `the map moved with the page: ${g.before.box} -> ${g.after.box}`);
      must(g.probe === 'map', `the map is not what a tap there reaches: ${g.probe}`);
      if (phone) {
        must(!g.own, 'a phone sheet has its own scroll');
        must(g.after.sheet[1] < g.before.sheet[1], `the sheet did not rise over the map (${g.before.sheet[1]} -> ${g.after.sheet[1]})`);
        must(g.before.sheet[1] > g.vh * 0.3 && g.before.sheet[1] < g.vh * 0.65, `the sheet starts at ${g.before.sheet[1]}px of ${g.vh}`);
      } else {
        must(g.own && g.after.win === 0, `wide: the sheet must scroll, not the window (own ${g.own}, window ${g.after.win})`);
        must(JSON.stringify(g.before.sheet) === JSON.stringify(g.after.sheet), 'the sheet itself moved');
        must(g.canvas && g.canvas[0] <= 0 && g.canvas[1] <= 0 && g.canvas[2] >= g.vw - 1, `the map is not full bleed: ${g.canvas}`);
        must(g.pad && Math.abs(g.pad[0] - g.before.box[0]) <= 2 && Math.abs(g.pad[1] - g.before.box[1]) <= 2, `the map's padding ${g.pad} does not match the part in view (${g.before.box})`);
      }
      return `sheet ${g.before.sheet} scrolls ${g.after.y}px; map box ${g.before.box}${g.pad ? ', padding ' + g.pad : ''}`;
    });
    await step(T, 'colophon: a <footer> at the end of the sheet with every link, the report link, the data date', async () => {
      const g = await ev(pg, () => {
        const f = document.querySelector('.site-foot');
        const paths = [...(f?.querySelectorAll('a[href]') ?? [])].map((a) => new URL(a.href).pathname.replace(/^\/(hi|bn|mr|te|ta|gu)\//, '/'));
        const sheet = document.querySelector('.lm-home') || document.querySelector('.frame');
        return {tag: f?.tagName, inSheet: !!f && sheet.contains(f), paths, report: !!f?.querySelector('[data-slot="foot-report"]'), asof: f?.querySelector('[data-slot="data-asof"]')?.textContent.trim() ?? '', who: f?.querySelector('.foot-who')?.textContent.trim() ?? ''};
      });
      must(g.tag === 'FOOTER' && g.inSheet, `footer ${g.tag}, in the sheet ${g.inSheet}`);
      for (const want of ['/about/', '/glossary/', '/agencies/', '/builders/', '/privacy/']) must(g.paths.includes(want), `no ${want} link in the colophon (${g.paths.join(' ')})`);
      must(g.report, 'no report link');
      must(/\d{4}/.test(g.asof), `no data date pill ("${g.asof}")`);
      must(g.who.length > 20, 'no independence line');
      return g.asof;
    });
    if (P.lang)
      await step(T, 'a translated page keeps the machine-translation notice and the language menu', async () => {
        const g = await ev(pg, () => ({notice: !!document.querySelector('.frame [data-slot="machine-notice"]'), menu: !!document.querySelector('.site-head [data-slot="lang-pick"]'), lab: document.querySelector('.tab-bar .seg[data-sec="metro"] .seg-lab, .sec-switch .seg[data-sec="metro"] .seg-lab')?.textContent ?? ''}));
        must(g.notice && g.menu, `notice ${g.notice}, menu ${g.menu}`);
        must(/[ऀ-ॿ]/.test(g.lab), `the section names are not translated ("${g.lab}")`);
        return g.lab;
      });
    await T.pg.close();
  }
  // the theme switch: each choice, stored, the map recoloured; the circular reveal runs and leaves nothing behind
  {
    const T = {page: 'shell theme', vp, path: '/state/telangana/'};
    T.pg = await open(ctx, T.path);
    const pg = T.pg;
    await mapReady(pg);
    await step(T, 'theme switch: Field Atlas, Night, match device; remembered; the map recolours', async () => {
      const seen = [];
      for (const k of ['light', 'dark', 'system']) {
        if (!(await pg.locator(`.tsw-opt[data-k="${k}"]`).first().isVisible())) await press(T, pg.locator('.bar-more-btn'));
        await press(T, pg.locator(`.tsw-opt[data-k="${k}"]`).first());
        await sleep(900);
        seen.push(await ev(pg, () => ({theme: document.documentElement.dataset.theme ?? 'system', stored: localStorage.getItem('rmw-theme'), ground: getComputedStyle(document.documentElement).getPropertyValue('--ground').trim(), bg: JSON.stringify(window.__audit.bg()), vt: document.documentElement.classList.contains('theme-vt'), pressed: [...document.querySelectorAll('.tsw-opt')].filter((b) => b.getClientRects().length).map((b) => b.dataset.k + '=' + b.getAttribute('aria-pressed')).join(' ')})));
        if (await pg.locator('.bar-more[data-open]').count()) await pg.keyboard.press('Escape');
      }
      const [l, d, s] = seen;
      must(l.theme === 'light' && l.stored === 'light' && d.theme === 'dark' && d.stored === 'dark' && s.theme === 'system' && s.stored === null, `themes ${seen.map((x) => x.theme + '/' + x.stored).join(' > ')}`);
      must(l.ground !== d.ground && l.bg !== d.bg, `colours did not change: ${l.ground} ${l.bg} / ${d.ground} ${d.bg}`);
      must(!seen.some((x) => x.vt), 'html.theme-vt left behind after the reveal');
      must(/light=true/.test(l.pressed) && /dark=true/.test(d.pressed) && /system=true/.test(s.pressed), `aria-pressed: ${seen.map((x) => x.pressed).join(' / ')}`);
      return seen.map((x) => x.theme).join(' > ');
    });
    await step(T, 'search: "/" opens the dialog with the cursor in it; Escape closes it and gives focus back', async () => {
      await ev(pg, () => document.activeElement?.blur());
      await pg.keyboard.press('/');
      must(await waitFor(pg, () => !!document.querySelector('dialog.search-dlg[open]'), null, 8000), 'no dialog after "/"');
      must(await waitFor(pg, () => document.activeElement?.matches('dialog.search-dlg input[type="search"]'), null, 4000), 'the search field is not focused');
      await pg.keyboard.type('karimn');
      must(await waitFor(pg, () => document.querySelectorAll('dialog .suggest li[role="option"]:not(.s-empty)').length > 0, null, 12000), 'no suggestions');
      await pg.keyboard.press('Escape');
      await pg.keyboard.press('Escape');
      must(await waitFor(pg, () => !document.querySelector('dialog[open]'), null, 3000), 'Escape did not close the dialog');
      must(await waitFor(pg, () => document.activeElement?.classList.contains('bar-search'), null, 3000), `focus went to ${await ev(pg, () => window.__audit.desc(document.activeElement))}`);
      return 'opened, searched, closed';
    });
    await T.pg.close();
  }
  // a live theme switch on stage pages: the map's ground, land and lines must follow it (canvas pixels, the map's own
  // paint values) and so must its labels, both ways, with the reveal transition. Twice per page: while the map moves
  // (the metro trains, the corridor's flight, the openings) and once everything has gone idle (no frame drawn for
  // 1.5 s), since each broke differently: a source loading skipped the repaint; an idle map with terrain kept the
  // first frame of the colour fade in MapLibre's cached drape. High tier (terrain, a flat DEM served here), and the
  // metro city at mid too.
  if (vp === 'desktop') {
    const runs = [
      ['high', '/'],
      ['high', `/metro/${METRO_CITY}/`],
      ['mid', `/metro/${METRO_CITY}/`],
      ['high', `/c/${CORRIDOR}/`],
      ['high', `/p/${PROJECTS[0]}/`],
      ['high', '/state/telangana/'],
      ...(existsSync(join(EXPORT, 'rail/gujarat/index.html')) ? [['high', '/rail/gujarat/']] : []),
    ];
    const ctxs = {};
    for (const tier of ['mid', 'high']) {
      const ctx = (ctxs[tier] = await newCtx(vp));
      await ctx.addInitScript((t) => {
        try {
          sessionStorage.setItem('kch:tier', JSON.stringify({tier: t, why: 'audit', forced: true}));
        } catch {}
      }, tier);
      await ctx.route(/elevation-tiles-prod\/terrarium\//, (r) => r.fulfill({status: 200, contentType: 'image/png', body: flatDem()}));
    }
    for (const [tier, path] of runs) {
      const T = {page: `shell live theme ${path} (${tier})`, vp, path};
      T.pg = await open(ctxs[tier], path);
      const pg = T.pg;
      await step(T, 'live theme switch (both ways, while the map moves and once it is idle) recolours the map: ground pixels, its paint and its labels', async () => {
        await mapReady(pg);
        // the map's land in a screenshot: the median brightness of a grid of points over the map's part in view
        const land = async () => {
          const box = await ev(pg, () => { const r = (document.querySelector('.frame .f-map') || document.querySelector('.map-slot')).getBoundingClientRect(); return {x: Math.round(r.left), y: Math.round(r.top), width: Math.round(r.width), height: Math.round(Math.min(r.height, innerHeight - r.top))}; });
          const png = await pg.screenshot({clip: box});
          return ev(pg, async (b64) => {
            const img = new Image();
            img.src = 'data:image/png;base64,' + b64;
            await img.decode();
            const c = document.createElement('canvas');
            c.width = img.width;
            c.height = img.height;
            const x = c.getContext('2d');
            x.drawImage(img, 0, 0);
            const ls = [];
            for (let i = 1; i < 10; i++) for (let j = 1; j < 10; j++) {
              const d = x.getImageData(Math.round((c.width * i) / 10), Math.round((c.height * j) / 10), 1, 1).data;
              ls.push(0.2126 * d[0] + 0.7152 * d[1] + 0.0722 * d[2]);
            }
            ls.sort((a, b) => a - b);
            return Math.round(ls[ls.length >> 1]);
          }, png.toString('base64'));
        };
        const state = () => ev(pg, () => {
          const m = window.__audit.map();
          const css = (n) => getComputedStyle(document.documentElement).getPropertyValue(n).trim();
          const norm = (v) => { const e = document.createElement('i'); e.style.color = v; document.body.appendChild(e); const r = getComputedStyle(e).color; e.remove(); return r; };
          const lab = [...document.querySelectorAll('.map-labels .ml:not(.ml-stn) .ml-t')].find((e) => e.parentElement.style.opacity === '1');
          return {
            theme: document.documentElement.dataset.theme ?? 'system',
            land: norm(m.getPaintProperty('land', 'fill-color')) === norm(css('--map-land')),
            bg: norm(m.getPaintProperty('bg', 'background-color')) === norm(css('--map-sea')),
            label: lab ? getComputedStyle(lab).color : null,
            terrain: !!m.getTerrain(),
          };
        });
        // frames the map draws in `ms`
        const frames = (ms) => ev(pg, (ms) => new Promise((res) => {
          const m = window.__audit.map();
          let n = 0;
          const f = () => n++;
          m.on('render', f);
          setTimeout(() => (m.off('render', f), res(n)), ms);
        }), ms);
        const lum = (rgb) => { const m = /(\d+), (\d+), (\d+)/.exec(rgb ?? ''); return m ? 0.2126 * m[1] + 0.7152 * m[2] + 0.0722 * m[3] : null; };
        const out = [];
        const both = async (phase) => {
          for (const k of ['dark', 'light']) {
            await press(T, pg.locator(`.tsw-opt[data-k="${k}"]`).first());
            await sleep(400);
            // the reveal ends (slow under a software renderer), then the colours' own fade
            must(await waitFor(pg, () => !document.documentElement.classList.contains('theme-vt'), null, 30000), `the theme reveal never ended (${phase}, ${k})`);
            await sleep(1500);
            const st = await state();
            const l = await land();
            const lab = lum(st.label);
            out.push(`${phase} ${k}: land ${l}, label ${lab === null ? '-' : Math.round(lab)}`);
            must(st.theme === k, `the theme is ${st.theme} after choosing ${k} (${phase})`);
            must(st.land && st.bg, `the map's paint did not follow (${phase}, ${k}): land ${st.land}, ground ${st.bg}`);
            must(k === 'dark' ? l < 90 : l > 150, `the map's land is ${l} (brightness) after switching to ${k} (${phase})`);
            if (lab !== null) must(k === 'dark' ? lab > 150 : lab < 110, `place labels are ${st.label} after switching to ${k} (${phase})`);
          }
        };
        // 1. while it moves: the trains run, the corridor flies (it holds still at each stop: wait for a frame), an
        // opening plays; a page whose own motion is over by now gets a slow camera move instead
        const corridor = path.startsWith('/c/') ? path.split('/')[2] : null;
        if (path.startsWith('/metro/')) must(await waitFor(pg, () => document.querySelector('.w2t-trains-btn')?.getAttribute('aria-pressed') === 'true', null, 20000), 'the trains never ran');
        else if (corridor) must(await waitFor(pg, () => document.querySelector('.w2-hud')?.dataset.phase === 'fly', null, 60000), 'the corridor never flew');
        let moving = false;
        for (const t0 = Date.now(); !moving && Date.now() - t0 < 8000; ) moving = (await frames(400)) > 0;
        if (!moving) await ev(pg, () => { const m = window.__audit.map(); m.easeTo({zoom: m.getZoom() + 0.5, duration: 8000}); });
        await both(moving ? 'moving' : 'camera moving');
        // 2. once all of it has stopped by itself (the corridor: after its flight)
        const calm = () => ev(pg, (corridor) => document.querySelector('.w2t-trains-btn')?.getAttribute('aria-pressed') !== 'true' && document.querySelector('.w2-hud')?.dataset.phase !== 'fly' && (!corridor || sessionStorage.getItem('kch:fly:' + corridor) === '1') && !document.documentElement.hasAttribute('data-opening') && !document.querySelector('.tm[data-playing]'), corridor);
        const t0 = Date.now();
        let idle = false;
        while (!idle && Date.now() - t0 < 150000) idle = (await calm()) && (await frames(1500)) === 0;
        must(idle, `the map never went idle (frames still drawn after ${Math.round((Date.now() - t0) / 1000)} s)`);
        await both('idle');
        const st = await state();
        await press(T, pg.locator('.tsw-auto').first());
        return (tier === 'high' ? `terrain ${st.terrain ? 'on' : 'OFF'}; ` : '') + out.join('; ');
      }, 300000);
      await T.pg.close();
    }
    for (const c of Object.values(ctxs)) await c.close();
  }
  {
    const T = {page: 'shell home search', vp, path: '/'};
    T.pg = await open(ctx, '/');
    await step(T, 'home: "/" and the bar\'s search go to the page\'s own search box (its results open in place)', async () => {
      await sleep(800);
      await T.pg.keyboard.press('/');
      must(await waitFor(T.pg, () => document.activeElement?.matches('.lm-home .hero .search input'), null, 4000), `focus went to ${await ev(T.pg, () => window.__audit.desc(document.activeElement))}`);
      must(!(await T.pg.locator('dialog[open]').count()), 'a dialog opened on the home page');
      return 'home search focused';
    });
    await T.pg.close();
  }
  await ctx.close();
}

// ------------------------------------------------------------------------------------------------ run
const t0 = Date.now();
console.log(`ui-audit: ${BASE}, export ${EXPORT}, viewports ${VIEWPORTS.join('+')}, projects ${PROJECTS.join(', ')}`);
try {
  for (const vp of VIEWPORTS) {
    if (want('home')) await auditHome(vp);
    if (want('search')) await auditSearch(vp);
    if (want('project')) for (const id of PROJECTS) await auditDetail(vp, 'project', `/p/${id}/`, `project ${id}`);
    if (want('corridor')) await auditDetail(vp, 'corridor', `/c/${CORRIDOR}/`, `corridor ${CORRIDOR}`);
    if (want('metro')) {
      await auditDetail(vp, 'metro', `/m/${METRO_LINE}/`, `metro ${METRO_LINE}`);
      await auditPlain(vp, `/metro/${METRO_CITY}/`, `metro city ${METRO_CITY}`);
      await auditIndex(vp, '/metro/', 'metro index');
    }
    if (want('rail')) {
      for (const id of RAILS) await auditDetail(vp, 'rail', `/r/${id}/`, `rail ${id}`);
      await auditIndex(vp, '/rail/', 'rail index', {ready: '.f-rows li'});
    }
    if (want('tenders')) await auditTenders(vp);
    if (want('tenders')) await auditTenderDetails(vp);
    if (want('pages')) await auditPlain(vp, '/about/', 'about');
    if (want('pages')) await auditPlain(vp, '/privacy/', 'privacy');
    if (want('pages')) await auditNotFound(vp);
    if (want('home')) await auditHomeLayout(vp);
    if (want('home')) await auditModes(vp);
    if (want('home')) await auditStretches(vp);
    if (want('r3')) await auditRound3(vp);
    if (want('r4')) await auditRound4(vp);
    if (want('i18n')) await auditI18n(vp);
    if (want('firms')) await auditFirms(vp);
    if (want('shell')) await auditShell(vp);
    if (want('shell')) await auditBars(vp);
  }
  if (want('r3')) auditWithheld();
  if (want('r3')) await auditWithheldTitles();
  if (want('ga')) await auditAnalytics();
  if (want('pages')) await auditTablet();
  if (want('hydration')) await auditHydration();
} finally {
  await browser.close();
}

// ------------------------------------------------------------------------------------------------ report
const pass = results.filter((r) => r.status === 'PASS').length;
const fail = results.filter((r) => r.status === 'FAIL');
const changed = stamp() !== exportStamp;
const allBlocks = words.flatMap((w) => w.blocks.map((b) => ({...b, page: w.page})));
const seenText = new Set();
const top = allBlocks.sort((a, b) => b.n - a.n).filter((b) => (seenText.has(b.text) ? false : (seenText.add(b.text), true))).slice(0, 5);
const lines = [];
lines.push(`UI audit ${new Date().toISOString()}  ${BASE}  (${Math.round((Date.now() - t0) / 1000)}s)`);
if (changed) lines.push('WARNING: app/out changed during the run (a build ran); re-run for a clean result.');
lines.push(`PASS ${pass}  FAIL ${fail.length}`);
lines.push('');
lines.push('FAILURES');
for (const f of fail) lines.push(`- [${f.page}] [${f.vp}] ${f.name}: ${f.detail}${f.shot ? '  (' + f.shot + ')' : ''}`);
lines.push('');
lines.push('HYDRATION');
if (!hydration.length) lines.push('- none captured');
// one entry per distinct mismatch, with every page / variant it was seen on
const groups = new Map();
for (const h of hydration) {
  const ds = h.details?.length ? h.details : [{message: (h.errors?.[0] ?? 'unknown').split(' / ')[0]}];
  for (const d of ds) {
    const key = [d.message, d.domPath, d.clientText, (d.serverChildren ?? []).slice(0, 3).join()].join('|');
    if (!groups.has(key)) groups.set(key, {d, seen: [], errors: h.errors ?? []});
    groups.get(key).seen.push(`${h.path} [${h.variant}]`);
  }
}
for (const {d, seen, errors} of groups.values()) {
  lines.push(`- ${d.message.replace(/; visit .*/, '')} (args: ${/args\[\]=([^&\s]*)/.exec(d.message)?.[1] ?? '-'}), ${seen.length} load(s): ${seen.join(', ')}`);
  if (d.fiber) lines.push(`    failed fiber: <${d.fiber}>; client expected: ${JSON.stringify(d.clientText)}`);
  if (d.domPath) lines.push(`    DOM path: ${d.domPath}`);
  if (d.serverParent) lines.push(`    server DOM there: ${d.serverParent} > [${(d.serverChildren ?? []).join(' , ').slice(0, 600)}]`);
  if (d.components) lines.push(`    components (minified): ${d.components}`);
  if (d.componentStack) lines.push('    component stack:\n' + d.componentStack.split('\n').slice(0, 8).map((l) => '      ' + l.trim()).join('\n'));
  if (errors[0]) lines.push(`    thrown: ${errors[0].slice(0, 300)}`);
}
lines.push('');
lines.push('WORDIEST BLOCKS (desktop, visible without clicking)');
for (const b of top) lines.push(`- ${b.n} words  [${b.page}] ${b.sel}${b.under ? ` under "${b.under}"` : ''}: "${b.text}…"`);
lines.push('');
lines.push('VISIBLE WORDS PER PAGE (desktop, map labels excluded)');
for (const w of words) lines.push(`- ${w.total}  ${w.page}`);
if (external.size) lines.push('', 'External requests blocked: ' + [...external].join(', '));
if (tellusPosts.length) lines.push('', 'Tell us requests (blocked): ' + tellusPosts.join(', '));
if (notes.length) lines.push('', 'Notes:', ...notes.map((n) => '- ' + n));
lines.push('', 'ALL CHECKS');
for (const r of results) lines.push(`${r.status} [${r.page}] [${r.vp}] ${r.name}${r.detail ? ' :: ' + r.detail : ''}`);
writeFileSync(join(OUT, 'report.txt'), lines.join('\n') + '\n');
writeFileSync(join(OUT, 'report.json'), JSON.stringify({base: BASE, exportChanged: changed, pass, fail: fail.length, results, hydration, words, notes, external: [...external]}, null, 1));
console.log('\n' + lines.slice(0, lines.indexOf('ALL CHECKS')).join('\n'));
console.log(`\nreport: ${rel(join(OUT, 'report.txt'))}`);
process.exit(fail.length ? 1 : 0);
