// Open Graph share cards (1200×630 PNG), made at build time with satori (text → paths) and sharp.
// One per generated project page plus og/home.png. Cached by content hash in .cache/og/, so rebuilds are quick.
//
// Cards in the page's language (docs/i18n/site.md, "Share images"): for every other language of the build
// (NEXT_PUBLIC_LOCALES), the same card in that language, og/<name>.<lang>.png, for each page that language has a copy
// of (scripts/prepare-i18n.mjs, plan) whose name has a checked translation (data contract 2.36); the shared cards
// (home, older, rail, state-roads) wherever the language's own strings have their words. .data/og.json lists them;
// a translated page's og:image and twitter:image name its own card, any other page the English one
// (src/lib/seo.ts, ogImage). Names, places, strings and plurals come as on the pages (scripts/og-lang.mjs); numbers
// keep Western digits with Indian grouping, as the pages do. A SITE_HOSTING=server build has every page in every
// language, so every translated name gets its card; a Pages build copies hubs, lists, corridors and metro lines only
// (its og/ files are served from R2 and do not count against the Pages file budget: scripts/offload.mjs).
//
// Cards render several at a time (OG_CONCURRENCY, default the CPU count up to 8): sharp's PNG work runs off the main
// thread, on libuv's pool of 4 threads, so a 4-core machine renders about 3.5 times faster than one card at a time.
import {existsSync, mkdirSync, readFileSync, writeFileSync, rmSync, copyFileSync, readdirSync, renameSync} from 'node:fs';
import {createHash} from 'node:crypto';
import {availableParallelism} from 'node:os';
import {dirname, join} from 'node:path';
import {fileURLToPath, pathToFileURL} from 'node:url';
import sharp from 'sharp';
import {groupIndian} from '../src/lib/format.ts';
import {STATUS_KEYS} from '../src/lib/status.ts';
import {parseLocales} from '../src/i18n/locales.ts';
import {plan as i18nPlan} from './prepare-i18n.mjs';
import {language} from './og-lang.mjs';

// sharp encodes on libuv's thread pool (4 threads unless UV_THREADPOOL_SIZE says more), so a few more cards than that are
// in flight while this thread lays the next ones out
const CONCURRENCY = Math.max(1, Number(process.env.OG_CONCURRENCY) || Math.min(availableParallelism(), 8));

const ROOT = join(dirname(fileURLToPath(import.meta.url)), '..');
const OUT = join(ROOT, 'public', 'og');
const CACHE = join(ROOT, '.cache', 'og');
const VERSION = 'og-5c'; // og-5: plain status words, no progress on open or done projects
const VERSION_L = 'og-l1'; // cards in other languages (keyed by the words and map they show)
mkdirSync(CACHE, {recursive: true});
rmSync(OUT, {recursive: true, force: true});
mkdirSync(OUT, {recursive: true});

// satori shapes text with HarfBuzz, so Indic conjuncts, reordered vowel signs and reph come out as in a browser, but it
// draws a glyph's vertical offset with the wrong sign (HarfBuzz's offsets point up, SVG's y down). Latin text has no
// such offsets; the Noto Indic fonts place many marks with them (Bengali হৃ and স্ত্র, Telugu and Tamil vowel signs), which
// came out displaced. The fixed copy goes to .cache/og-satori/ (node_modules stays as installed). If satori's code no
// longer has that line (an upgrade), the build stops here: compare a Bengali card with the browser and drop or adjust
// this (docs/i18n/site.md, "Share images").
async function loadSatori() {
  const file = fileURLToPath(import.meta.resolve('satori'));
  const src = readFileSync(file, 'utf8');
  const re = /(\w+)=(\w+)\+(\w+)\.dx\*(\w+),(\w+)=(\w+)\+\3\.dy\*\4/g;
  const hits = src.match(re) ?? [];
  if (hits.length !== 1) throw new Error(`og: satori's glyph-offset code is not as expected (${hits.length} matches in ${file}): see loadSatori in scripts/og-images.mjs`);
  const dir = join(ROOT, '.cache', 'og-satori');
  mkdirSync(dir, {recursive: true});
  const out = join(dir, 'satori.mjs');
  const fixed = src.replace(re, '$1=$2+$3.dx*$4,$5=$6-$3.dy*$4');
  if (!existsSync(out) || readFileSync(out, 'utf8') !== fixed) writeFileSync(out, fixed);
  return (await import(pathToFileURL(out).href)).default;
}
const satori = await loadSatori();

const fontsDir = join(ROOT, 'node_modules/@fontsource');
const font = (name, weight, data) => ({name, weight, style: 'normal', data});
const LATIN = [
  font('Barlow', 400, readFileSync(join(fontsDir, 'barlow/files/barlow-latin-400-normal.woff'))),
  font('Barlow', 600, readFileSync(join(fontsDir, 'barlow/files/barlow-latin-600-normal.woff'))),
  font('Barlow', 700, readFileSync(join(fontsDir, 'barlow/files/barlow-latin-700-normal.woff'))),
  font('Barlow Condensed', 700, readFileSync(join(fontsDir, 'barlow-condensed/files/barlow-condensed-latin-700-normal.woff'))),
  font('Symbols', 400, readFileSync(join(ROOT, 'scripts/assets/symbols-400.ttf'))),
  font('Symbols', 700, readFileSync(join(ROOT, 'scripts/assets/symbols-700.ttf'))),
];
// Each Indic script's Noto Sans, the script's own fontsource subset as on the site (src/app/indic.css), in the static
// 400 / 600 / 700 weights: satori draws a variable font at its default weight only. Latin, digits and ₹ stay in Barlow,
// which comes first in every stack, as on the pages.
const SCRIPT = {hi: 'devanagari', mr: 'devanagari', bn: 'bengali', te: 'telugu', ta: 'tamil', gu: 'gujarati'};
const notoName = (s) => 'Noto Sans ' + s[0].toUpperCase() + s.slice(1);
// one font list per script, made once: satori keeps the fonts it has parsed for the same list
const FONTS = {en: LATIN};
for (const s of new Set(Object.values(SCRIPT)))
  FONTS[s] = [...LATIN, ...[400, 600, 700].map((w) => font(notoName(s), w, readFileSync(join(fontsDir, `noto-sans-${s}/files/noto-sans-${s}-${s}-${w}-normal.woff`))))];

/** A language's words (scripts/og-lang.mjs) and its type: English as before; an Indic script with its Noto face after
 *  Barlow, no negative letter-spacing or capitals, taller lines and a little smaller headlines (src/app/indic.css). */
function lang(l) {
  const words = language(ROOT, l);
  if (l === 'en') return {...words, fonts: FONTS.en, fam: 'Barlow, Symbols', cond: 'Barlow Condensed, Symbols', ls: -1, lh: 1.08, sizes: [62, 52, 44], eyebrow: (s) => s.toUpperCase(), eyebrowLs: 1};
  const noto = notoName(SCRIPT[l]);
  return {...words, fonts: FONTS[SCRIPT[l]], fam: `Barlow, ${noto}, Symbols`, cond: `Barlow Condensed, ${noto}, Symbols`, ls: 0, lh: 1.3, sizes: [56, 48, 40], eyebrow: (s) => s, eyebrowLs: 0};
}
const EN = lang('en');
const t = EN.t;
// the other languages of this build, and the pages each one has (the plan prepare-i18n.mjs writes next)
const OTHERS = parseLocales(process.env.NEXT_PUBLIC_LOCALES).filter((l) => l !== 'en' && SCRIPT[l]);
const PLAN = OTHERS.length ? i18nPlan(['en', ...OTHERS]) : {locales: {}};
const LANGS = Object.fromEntries(OTHERS.map((l) => [l, lang(l)]));
const PAGES = Object.fromEntries(OTHERS.map((l) => [l, new Set(PLAN.locales[l]?.pages ?? [])]));
const hasPage = (l, path) => PAGES[l].has(path);

// light theme tokens (see globals.css)
const C = {
  ground: '#f3efe6', surface: '#fbf9f4', ink: '#1c1a16', ink2: '#45413a', muted: '#625c51', line: '#d6cebd',
  cap: '#f2b705', late: '#c4302b', lateText: '#a8231f', lateWash: '#f6dcd6', ontime: '#2667c9', open: '#0f8b74', done: '#8f897c',
  land: '#e8e1d1', outline: '#8a816d', state: '#cbc1ab', ns: '#45413a', ns2: '#7d7668',
};
const STATUS_COLOR = {uc_late: C.late, uc_on_time: C.ontime, open_pending: C.open, completed: C.done, awarded: C.ns, approved: C.ns2, terminated: C.ns, unknown: C.ns2, work_done: C.done};

// India in Web Mercator, framed like the map's INDIA bounds
const INDIA = [68.1, 6.7, 97.45, 37.1];
const my = (lat) => Math.log(Math.tan(Math.PI / 4 + (lat * Math.PI) / 360));
function projector(w, h, box = INDIA, pad = 0) {
  const kx = (w - 2 * pad) / (((box[2] - box[0]) * Math.PI) / 180);
  const ky = (h - 2 * pad) / (my(box[3]) - my(box[1]));
  const k = Math.min(kx, ky);
  const ox = (w - (((box[2] - box[0]) * Math.PI) / 180) * k) / 2;
  const oy = (h - (my(box[3]) - my(box[1])) * k) / 2;
  return ([x, y]) => [ox + (((x - box[0]) * Math.PI) / 180) * k, oy + (my(box[3]) - my(y)) * k];
}
const lo = existsSync(join(ROOT, 'public/geo/india-lo.geojson')) ? JSON.parse(readFileSync(join(ROOT, 'public/geo/india-lo.geojson'), 'utf8')) : null;
function landPath(px) {
  if (!lo) return '';
  let d = '';
  for (const f of lo.features) {
    if (f.properties?.layer !== 'land') continue;
    const polys = f.geometry.type === 'Polygon' ? [f.geometry.coordinates] : f.geometry.coordinates;
    for (const poly of polys) for (const ring of poly) d += 'M' + ring.map((p) => px(p).map((v) => v.toFixed(1)).join(' ')).join('L') + 'Z';
  }
  return d;
}
function statePath(px) {
  if (!lo) return '';
  let d = '';
  for (const f of lo.features) {
    if (f.properties?.layer !== 'states') continue;
    const lines = f.geometry.type === 'LineString' ? [f.geometry.coordinates] : f.geometry.coordinates;
    for (const l of lines) d += 'M' + l.map((p) => px(p).map((v) => v.toFixed(1)).join(' ')).join('L');
  }
  return d;
}
const geomLines = (g) => (!g ? [] : g.type === 'LineString' ? [g.coordinates] : g.type === 'MultiLineString' ? g.coordinates : []);

const MAP_W = 470, MAP_H = 560;
const pxIndia = projector(MAP_W, MAP_H, INDIA, 10);
const LAND = landPath(pxIndia);
const STATES = statePath(pxIndia);

function mapSvg(p) {
  const color = STATUS_COLOR[p.status] ?? C.ink;
  let route = '';
  const lines = geomLines(p.geometry);
  const pts = p.geometry?.type === 'Point' ? [p.geometry.coordinates] : lines.flat();
  const [cx, cy] = pts.length ? pxIndia([pts.reduce((a, q) => a + q[0], 0) / pts.length, pts.reduce((a, q) => a + q[1], 0) / pts.length]) : [MAP_W / 2, MAP_H / 2];
  // national silhouette with a locator ring; an inset shows the route's own shape
  let inset = '';
  if (lines.length && p.bbox) {
    const [w, s, e, n] = p.bbox;
    const padDeg = Math.max(e - w, n - s) * 0.12 + 0.01;
    const px2 = projector(200, 200, [w - padDeg, s - padDeg, e + padDeg, n + padDeg], 12);
    const d = lines.map((l) => 'M' + l.map((q) => px2(q).map((v) => v.toFixed(1)).join(' ')).join('L')).join('');
    const dash = p.geometry_basis !== 'route' ? ' stroke-dasharray="7 6"' : '';
    inset = `<g transform="translate(${MAP_W - 214} ${MAP_H - 214})"><rect x="0" y="0" width="204" height="204" rx="14" fill="${C.surface}" stroke="${C.line}" stroke-width="2"/><path d="${d}" fill="none" stroke="${C.cap}" stroke-width="13" stroke-linecap="round" stroke-linejoin="round" opacity="0.9"/><path d="${d}" fill="none" stroke="${C.ink}" stroke-width="4.5" stroke-linecap="round" stroke-linejoin="round"${dash}/></g>`;
    route = lines.map((l) => 'M' + l.map((q) => pxIndia(q).map((v) => v.toFixed(1)).join(' ')).join('L')).join('');
  }
  return `<svg xmlns="http://www.w3.org/2000/svg" width="${MAP_W}" height="${MAP_H}" viewBox="0 0 ${MAP_W} ${MAP_H}">
<path d="${LAND}" fill="${C.land}" stroke="${C.outline}" stroke-width="1.1" stroke-linejoin="round"/>
<path d="${STATES}" fill="none" stroke="${C.state}" stroke-width="0.9"/>
${route ? `<path d="${route}" fill="none" stroke="${color}" stroke-width="5" stroke-linecap="round"/>` : ''}
<circle cx="${cx.toFixed(1)}" cy="${cy.toFixed(1)}" r="22" fill="none" stroke="${C.ink}" stroke-width="3"/>
<circle cx="${cx.toFixed(1)}" cy="${cy.toFixed(1)}" r="6" fill="${C.cap}" stroke="${C.ink}" stroke-width="2"/>
${inset}
</svg>`;
}

function homeMapSvg(lines) {
  const order = [3, 7, 6, 5, 4, 2, 1, 0];
  let body = '';
  for (const s of order) {
    const st = STATUS_KEYS[s];
    let d = '';
    let dots = '';
    lines.s.forEach((si, i) => {
      if (si !== s) return;
      const g = lines.g[i];
      if (typeof g[0] === 'number') {
        const [x, y] = pxIndia([g[0] / 1000, g[1] / 1000]);
        dots += `<circle cx="${x.toFixed(1)}" cy="${y.toFixed(1)}" r="${s === 0 ? 2.6 : 1.8}"/>`;
      } else
        for (const flat of g) {
          const pts = [];
          for (let k = 0; k < flat.length; k += 2) pts.push(pxIndia([flat[k] / 1000, flat[k + 1] / 1000]));
          d += 'M' + pts.map((q) => q[0].toFixed(1) + ' ' + q[1].toFixed(1)).join('L');
        }
    });
    const w = s === 0 ? 3 : s === 3 ? 1.4 : 2;
    const op = s === 3 ? 0.6 : s >= 4 ? 0.55 : 1;
    body += `<g opacity="${op}"><path d="${d}" fill="none" stroke="${STATUS_COLOR[st]}" stroke-width="${w}" stroke-linecap="round" stroke-linejoin="round"/><g fill="${STATUS_COLOR[st]}">${dots}</g></g>`;
  }
  return `<svg xmlns="http://www.w3.org/2000/svg" width="${MAP_W}" height="${MAP_H}" viewBox="0 0 ${MAP_W} ${MAP_H}"><path d="${LAND}" fill="${C.land}" stroke="${C.outline}" stroke-width="1.1"/><path d="${STATES}" fill="none" stroke="${C.state}" stroke-width="0.9"/>${body}</svg>`;
}

function linesMapSvg(features, {box, colourOf, inset = true}) {
  // national silhouette, plus an inset framing these lines; approximate ones dashed
  let route = '';
  let insetD = '';
  const all = [];
  for (const f of features) for (const l of geomLines(f.geometry)) all.push([f, l]);
  for (const [f, l] of all) route += `<path d="M${l.map((q) => pxIndia(q).map((v) => v.toFixed(1)).join(' ')).join('L')}" fill="none" stroke="${colourOf(f)}" stroke-width="4" stroke-linecap="round"${f.properties?.a ? ' stroke-dasharray="6 6" opacity="0.8"' : ''}/>`;
  const pts = all.flatMap(([, l]) => l);
  const [cx, cy] = pts.length ? pxIndia([pts.reduce((a, q) => a + q[0], 0) / pts.length, pts.reduce((a, q) => a + q[1], 0) / pts.length]) : [MAP_W / 2, MAP_H / 2];
  if (inset && box && pts.length) {
    const [w, s, e, n] = box;
    const padDeg = Math.max(e - w, n - s) * 0.12 + 0.01;
    const px2 = projector(200, 200, [w - padDeg, s - padDeg, e + padDeg, n + padDeg], 12);
    for (const [f, l] of all) insetD += `<path d="M${l.map((q) => px2(q).map((v) => v.toFixed(1)).join(' ')).join('L')}" fill="none" stroke="${colourOf(f)}" stroke-width="6" stroke-linecap="round" stroke-linejoin="round"${f.properties?.a ? ' stroke-dasharray="8 7" opacity="0.8"' : ''}/>`;
  }
  return `<svg xmlns="http://www.w3.org/2000/svg" width="${MAP_W}" height="${MAP_H}" viewBox="0 0 ${MAP_W} ${MAP_H}">
<path d="${LAND}" fill="${C.land}" stroke="${C.outline}" stroke-width="1.1" stroke-linejoin="round"/>
<path d="${STATES}" fill="none" stroke="${C.state}" stroke-width="0.9"/>
${route}
<circle cx="${cx.toFixed(1)}" cy="${cy.toFixed(1)}" r="22" fill="none" stroke="${C.ink}" stroke-width="3"/>
${insetD ? `<g transform="translate(${MAP_W - 214} ${MAP_H - 214})"><rect x="0" y="0" width="204" height="204" rx="14" fill="${C.surface}" stroke="${C.line}" stroke-width="2"/>${insetD}</g>` : ''}
</svg>`;
}
const STATUS_BY_INDEX = (i) => STATUS_COLOR[STATUS_KEYS[i]] ?? C.ink2;

// satori element helpers
const h = (type, style, children) => ({type, props: {style, children}});
const ICON = 'data:image/svg+xml;base64,' + Buffer.from(readFileSync(join(ROOT, 'public/icon.svg'))).toString('base64');
const brand = () =>
  h('div', {display: 'flex', alignItems: 'center', gap: 14}, [
    {type: 'img', props: {src: ICON, width: 30, height: 37}},
    // the brand stays in Latin letters in every language
    h('div', {fontSize: 26, fontWeight: 700, color: C.ink}, t('site.name')),
  ]);
/** a name's type size: shorter names larger (a name's length in graphemes in an Indic script) */
const sizeOf = (L, name) => (L.length(name) > 60 ? L.sizes[2] : L.length(name) > 34 ? L.sizes[1] : L.sizes[0]);
/** a headline: the name */
const headline = (L, name, size) => h('div', {fontSize: size, fontWeight: 600, lineHeight: L.lh, color: C.ink, letterSpacing: L.ls}, name);

/** An element with every font size in it times k. */
const scaled = (el, k) =>
  !el || typeof el !== 'object' ? el : {...el, props: {...el.props, style: el.props.style?.fontSize ? {...el.props.style, fontSize: Math.round(el.props.style.fontSize * k)} : el.props.style, children: Array.isArray(el.props.children) ? el.props.children.map((c) => scaled(c, k)) : scaled(el.props.children, k)}};
const page = (L, left, map, size, gap) =>
  h('div', {width: 1200, ...size, display: 'flex', background: C.ground, fontFamily: L.fam}, [
    h('div', {display: 'flex', flexDirection: 'column', justifyContent: 'space-between', width: 700, padding: '50px 30px 46px 60px', ...(gap ? {gap} : {})}, left),
    h('div', {display: 'flex', width: 500, height: 630, alignItems: 'center', justifyContent: 'center'}, [
      {type: 'img', props: {src: 'data:image/svg+xml;base64,' + Buffer.from(map).toString('base64'), width: MAP_W, height: MAP_H}},
    ]),
  ]);

/**
 * English cards are laid out as they always were. A card in another language says the same in longer words (Tamil
 * most), and its script needs taller lines, so it is laid out with no fixed height and at least 24 px between the
 * brand, the text and the bottom line: when that comes out taller than the card, its text is set a step smaller (the
 * brand stays), down to 72%. A card that still does not fit is not made (its pages keep the English card).
 */
async function render(L, left, map, file) {
  let svg = null;
  if (L.lang === 'en') svg = await satori(page(L, left, map, {height: 630}), {width: 1200, height: 630, fonts: L.fonts});
  else
    for (const k of [1, 0.92, 0.85, 0.78, 0.72]) {
      const out = await satori(page(L, [left[0], ...left.slice(1).map((x) => scaled(x, k))], map, {minHeight: 630}, 24), {width: 1200, fonts: L.fonts});
      if (Number(/height="([\d.]+)"/.exec(out)?.[1] ?? Infinity) <= 630) {
        svg = out;
        break;
      }
    }
  if (!svg) throw new Error('its words do not fit the card');
  await sharp(Buffer.from(svg)).png({compressionLevel: 9, palette: true, quality: 90}).toFile(file);
}

function chip(L, status, label) {
  const late = status === 'uc_late';
  const color = {uc_late: C.lateText, uc_on_time: C.ontime, open_pending: C.open}[status] ?? C.ink2;
  return h(
    'div',
    {display: 'flex', alignSelf: 'flex-start', padding: '8px 18px', borderRadius: '16px 16px 5px 5px', border: `2px solid ${late ? C.late : C.line}`, background: late ? C.lateWash : C.surface, color, fontSize: 26, fontWeight: 600},
    label ?? L.t('status.' + status),
  );
}

/** A highway package's title in a language, as its page heads it (src/lib/titles.ts, titleOf); English: as exported. */
const projectTitle = (L, p) => (L.lang === 'en' ? p.title ?? p.name : p.title_k ? [L.named(p.title_k.name), L.t('pkgtitle.' + p.title_k.w, {n: p.title_k.n})].join(L.t('list.dot')) : L.named(p.title ?? p.name));
/** The name a project's card in another language needs translated (its page shows it translated, with the official
 *  English beside it): the corridor's name of a package title, else the title or name. */
const projectNameOf = (p) => (p.title_k ? p.title_k.name : p.title ?? p.name);

function projectCard(p, L) {
  // the human title ("Delhi–Vadodara Expressway · Package 31") and what the page leads with (a verified opening, …)
  const name = L.clip(projectTitle(L, p), 90);
  const size = sizeOf(L, name);
  const Ld = p.lead;
  const sched = p.dates?.scheduled_completion?.date;
  const lateLine = p.late
    ? L.t('card.late_by', {duration: L.dur(p.late.since, p.late.as_of)})
    : Ld?.kind === 'opened' && Ld.delay > 30 && sched
      ? L.t('card.opened_late', {duration: L.dur(sched, Ld.first, true)})
      : null;
  const label = Ld?.kind === 'opened' && Ld.flip ? L.t('status.opened') : Ld?.kind === 'reawarded' ? L.t('status.reawarded') : Ld?.kind === 'work_done' ? L.t('status.work_done') : null;
  const pct = p.progress?.physical_pct;
  // no progress figure on what is open or done (NHAI leaves 0% on old completed records), as on the site
  const showPct = Ld?.kind !== 'opened' && ['uc_late', 'uc_on_time', 'work_done', 'terminated', 'unknown'].includes(p.status);
  // only real NH numbers ("TBD", "-" and the like are the register's placeholders, not a road)
  const nhs = p.nh.map((n) => String(n).replace(/^0+(?=\d)/, '')).filter((n) => /^\d{1,4}[A-Z]{0,2}$/i.test(n));
  const where = [nhs.length ? 'NH ' + nhs.join(', ') : null, p.states.map(L.place).join(L.t('list.comma'))].filter(Boolean).join(L.t('list.dot'));
  // a stretch under the title ("Mancherial – Warangal"): in another language only when its page shows it translated
  const subtitle = L.lang === 'en' || !p.subtitle ? p.subtitle : L.translated(p.subtitle) ? L.named(p.subtitle) : null;
  return {
    name,
    size,
    sub: [subtitle, where].filter(Boolean).join(L.t('list.dot')),
    status: p.status,
    label: label ?? L.t('status.' + p.status),
    lateLine,
    cost: p.cost.headline ? {label: L.t('card.cost'), value: L.money(p.cost.headline.amount_inr)} : null,
    pct: pct != null && (showPct || Ld?.kind === 'reawarded') ? {label: L.t('card.progress', {pct: pct % 1 ? pct.toFixed(1) : pct.toFixed(0)}), pct} : null,
    none: showPct ? L.t('card.progress_unknown') : L.t('money.unknown'),
  };
}
async function drawProject(L, m, p, file) {
  const facts = [];
  if (m.cost) facts.push(h('div', {display: 'flex', flexDirection: 'column'}, [h('div', {fontSize: 20, color: C.muted}, m.cost.label), h('div', {fontSize: 40, fontWeight: 700, fontFamily: L.cond, color: C.ink}, m.cost.value)]));
  if (m.pct)
    facts.push(
      h('div', {display: 'flex', flexDirection: 'column', width: 250}, [
        h('div', {fontSize: 20, color: C.muted}, m.pct.label),
        h('div', {display: 'flex', marginTop: 14, height: 12, borderRadius: 6, background: '#e0d9ca', width: 250}, [h('div', {width: Math.max(4, (Math.min(100, m.pct.pct) / 100) * 250), height: 12, borderRadius: 6, background: STATUS_COLOR[m.status] ?? C.ink2})]),
      ]),
    );
  const left = [
    brand(),
    h('div', {display: 'flex', flexDirection: 'column', gap: 18}, [
      headline(L, m.name, m.size),
      h('div', {fontSize: 24, color: C.ink2}, m.sub),
      h('div', {display: 'flex', gap: 16, alignItems: 'center', flexWrap: 'wrap'}, [chip(L, m.status, m.label), m.lateLine ? h('div', {fontSize: 30, fontWeight: 700, color: C.lateText}, m.lateLine) : null].filter(Boolean)),
    ]),
    h('div', {display: 'flex', gap: 44, alignItems: 'flex-end'}, facts.length ? facts : [h('div', {fontSize: 22, color: C.muted}, m.none)]),
  ];
  await render(L, left, mapSvg(p), file);
}

function corridorCard(c, L) {
  const name = L.clip(L.named(c.name), 90);
  const en = L.lang === 'en';
  // the kind ("Expressway") and the facts line, in English as the card always said them
  const kind = en ? c.kind_label?.text ?? '' : L.msg(c.kind_label) ?? '';
  const facts = en
    ? [c.length_km ? Math.round(c.length_km) + ' km' : null, c.package_count + ' packages', c.states.join(', ')].filter(Boolean).join(' · ')
    : [c.length_km ? L.t('frame.list.km', {km: L.num(Math.round(c.length_km))}) : null, L.t('search.corridor_meta', {n: c.package_count}), c.states.map(L.place).join(L.t('list.comma'))].filter(Boolean).join(L.t('list.dot'));
  // "6 being built (all late)" (components/evidence.tsx, rollupPartText)
  const parts = c.rollup.parts.map((p) => {
    const part = L.t('corridor.rollup.' + p.k, {n: groupIndian(p.n)});
    return {text: p.late ? L.t('corridor.rollup_note', {part, note: p.late === p.n ? L.t('corridor.all_late') : L.t('corridor.some_late', {n: p.late})}) : part, late: !!p.late};
  });
  return {name, size: sizeOf(L, name), kind: L.eyebrow(kind), facts, parts, source: L.t('home.source_line', {source: 'NHAI Data Lake', date: L.date(c.as_of)})};
}
async function drawCorridor(L, m, c, file) {
  const left = [
    brand(),
    h('div', {display: 'flex', flexDirection: 'column', gap: 16}, [
      h('div', {fontSize: 22, fontWeight: 600, color: C.muted, letterSpacing: L.eyebrowLs}, m.kind),
      headline(L, m.name, m.size),
      h('div', {fontSize: 24, color: C.ink2}, m.facts),
      h('div', {display: 'flex', flexWrap: 'wrap', gap: '6px 14px', fontSize: 28, fontWeight: 600, color: C.ink}, m.parts.map((x) => h('span', {color: x.late ? C.lateText : C.ink}, x.text))),
    ]),
    h('div', {fontSize: 22, color: C.muted}, m.source),
  ];
  await render(L, left, linesMapSvg(c.map.features, {box: c.bbox, colourOf: (f) => STATUS_BY_INDEX(f.properties.s)}), file);
}

function metroCard(l, L) {
  const name = L.clip(L.named(l.name), 90);
  const en = L.lang === 'en';
  // "Late by 11 months", from the count of days
  const late = l.status.late && l.status.late_days ? L.t('metro.late_by', {duration: L.movedBy(l.status.late_days)}) : null;
  // the status in words: the export's sentence, else (a sentence of its own in English) the status's own words
  const status = en ? l.status.long?.text ?? '' : L.msg(l.status.long) ?? (L.own('metro.status.' + l.status.key) ? L.t('metro.status.' + l.status.key) : '');
  return {
    name,
    size: sizeOf(L, name),
    // the system and the city; in another language the city alone when the system's name has no translation
    eyebrow: en ? (l.system + ' · ' + l.city).toUpperCase() : L.translated(l.system) ? L.t('metro.eyebrow', {system: L.named(l.system), city: l.city}) : L.place(l.city),
    status,
    late,
    cost: l.cost?.cost_cr ? L.t('card.cost') + ': ' + L.money(l.cost.cost_cr * 1e7) + (l.cost.scope === 'project' ? ' (' + L.t('metro.cost_scope_project') + ')' : '') : ' ',
  };
}
async function drawMetro(L, m, l, file) {
  const left = [
    brand(),
    h('div', {display: 'flex', flexDirection: 'column', gap: 16}, [
      h('div', {fontSize: 22, fontWeight: 600, color: C.muted, letterSpacing: L.eyebrowLs}, m.eyebrow),
      headline(L, m.name, m.size),
      h('div', {display: 'flex', gap: 16, alignItems: 'center', flexWrap: 'wrap'}, [
        h('div', {display: 'flex', padding: '8px 18px', borderRadius: '16px 16px 5px 5px', border: `2px solid ${m.late ? C.late : C.line}`, background: m.late ? C.lateWash : C.surface, color: m.late ? C.lateText : C.ink2, fontSize: 26, fontWeight: 600}, m.status),
        m.late ? h('div', {fontSize: 28, fontWeight: 700, color: C.lateText}, m.late) : null,
      ].filter(Boolean)),
    ]),
    h('div', {fontSize: 22, color: C.muted}, m.cost),
  ];
  const feats = l.geometry ? [{properties: {a: l.route.status === 'approximate' ? 1 : 0}, geometry: l.geometry}] : [];
  await render(L, left, linesMapSvg(feats, {box: l.bbox, colourOf: () => l.colour ?? '#56677a'}), file);
}
/** A card shared by many pages: a title, a line and a source line (`m`). */
async function sharedCard(L, m, map, file) {
  const en = L.lang === 'en';
  const left = [
    brand(),
    h('div', {display: 'flex', flexDirection: 'column', gap: 18}, [
      h('div', {fontSize: en ? 58 : 52, fontWeight: 600, lineHeight: en ? 1.1 : 1.3, color: C.ink, letterSpacing: L.ls}, m.title),
      h('div', {fontSize: 28, color: C.ink2, lineHeight: en ? 1.3 : 1.45}, m.line),
    ]),
    h('div', {fontSize: 22, color: C.muted}, m.sub),
  ];
  await render(L, left, map, file);
}

const MARK = '\u0001';
function homeWords(L, s) {
  const en = L.lang === 'en';
  return {
    late: groupIndian(s.uc_late),
    // English leads with the count; another language's sentence puts it where it goes (MARK)
    sentence: en ? t('home.sentence', {late: '', total: groupIndian(s.uc_total)}).trim() : L.t('home.sentence', {late: MARK, total: groupIndian(s.uc_total), n: s.uc_late}),
    caveat: L.t('home.sentence_caveat_label') + ': ' + (en ? s.late_caveat ?? t('flags.late_no_new_date', {date: L.date(s.as_of)}) : L.t('home.sentence_caveat', {date: L.date(s.as_of)})),
    source: L.t('home.source_line', {source: s.sources[0]?.label ?? 'NHAI', date: L.date(s.as_of)}),
  };
}
/** The home card's sentence with the late count in red: English leads with it; another language is laid out word by
 *  word (satori's inline text runs past the edge with a coloured span in it), the count's word in red. */
function homeSentence(L, m) {
  if (L.lang === 'en')
    return h('div', {display: 'flex', flexWrap: 'wrap', fontSize: 58, fontWeight: 600, lineHeight: 1.1, color: C.ink, letterSpacing: -1}, [
      h('span', {color: C.lateText, fontWeight: 700, marginRight: 14}, m.late),
      h('span', {}, m.sentence),
    ]);
  const size = 48;
  return h(
    'div',
    {display: 'flex', flexWrap: 'wrap', columnGap: Math.round(size * 0.26), fontSize: size, fontWeight: 600, lineHeight: 1.3, color: C.ink},
    m.sentence
      .split(/\s+/)
      .filter(Boolean)
      .map((w) => {
        if (!w.includes(MARK)) return h('span', {}, w);
        const [a, b] = w.split(MARK);
        return h('div', {display: 'flex'}, [a ? h('span', {}, a) : null, h('span', {color: C.lateText, fontWeight: 700}, m.late), b ? h('span', {}, b) : null].filter(Boolean));
      }),
  );
}
async function homeCard(L, m, lines, file) {
  const left = [
    brand(),
    h('div', {display: 'flex', flexDirection: 'column', gap: 18}, [homeSentence(L, m), h('div', L.lang === 'en' ? {fontSize: 24, color: C.ink2} : {fontSize: 22, color: C.ink2, lineHeight: 1.45}, m.caveat)]),
    h('div', {fontSize: 22, color: C.muted}, m.source),
  ];
  await render(L, left, homeMapSvg(lines), file);
}

const ids = JSON.parse(readFileSync(join(ROOT, '.data/ids.json'), 'utf8'));
const summary = JSON.parse(readFileSync(join(ROOT, '.data/summary.json'), 'utf8'));
const lines = JSON.parse(readFileSync(join(ROOT, 'public/d/lines.json'), 'utf8'));
const geoHash = createHash('sha256').update(LAND + STATES).digest('hex').slice(0, 8);
const started = Date.now();
let made = 0;
const used = new Set(); // cache files this build reads
const jobs = [];
// the cards made in each other language, by name (.data/og.json)
const madeIn = Object.fromEntries(OTHERS.map((l) => [l, new Set()]));
/** An English card: cached by its record's payload (the key cards have had since og-5). */
const keyEn = (payload) => createHash('sha256').update(VERSION + geoHash + JSON.stringify(payload)).digest('hex').slice(0, 16);
/** A card in another language: cached by the words it shows and what its map is drawn from, so a new day's data that
 *  changes neither does not render it again. */
const keyLang = (l, words, map) => createHash('sha256').update(VERSION_L + geoHash + l + JSON.stringify(words) + JSON.stringify(map)).digest('hex').slice(0, 16);
/** Queue a card: `name` its page's card name (og/<name>.png), `lang` set for a card in another language
 *  (og/<name>.<lang>.png); `fail` what to do when it cannot be made. */
const card = ({name, lang = null, key, draw, fail}) => {
  const out = lang ? `${name}.${lang}` : name;
  used.add(`${out}-${key}.png`);
  jobs.push({name, lang, out, cached: join(CACHE, `${out}-${key}.png`), draw, fail});
};
async function run(j) {
  try {
    if (!existsSync(j.cached)) {
      // rendered beside the cache under another name, then moved in: a build stopped half-way leaves no broken card
      const tmp = join(CACHE, `.tmp-${j.out}.png`);
      await j.draw(tmp);
      renameSync(tmp, j.cached);
      made++;
    }
    copyFileSync(j.cached, join(OUT, j.out + '.png'));
    if (j.lang) madeIn[j.lang].add(j.name);
  } catch (e) {
    j.fail(e);
  }
}
const homeInstead = (what, name) => (e) => {
  console.warn(`og: ${what} failed (${e.message}); using the home card`);
  copyFileSync(join(OUT, 'home.png'), join(OUT, name + '.png'));
};
/** The same card in every other language that has the page `path` (or passes the test `path(lang)`): `words(L)` gives
 *  everything the card says, null when the language cannot say it (its pages keep the English card); `map` is what the
 *  card's map is drawn from; `keyOf(words)` what of the words its cache key takes (all of them unless said). */
function inLanguages(name, path, words, map, draw, keyOf = (m) => m) {
  for (const l of OTHERS) {
    if (typeof path === 'function' ? !path(l) : !hasPage(l, path)) continue;
    const L = LANGS[l];
    const m = words(L);
    if (m) card({name, lang: l, key: keyLang(l, keyOf(m), map), draw: (f) => draw(L, m, f), fail: (e) => console.warn(`og: ${name} in ${l} failed (${e.message}); its pages keep the English card`)});
  }
}

const homeKey = {s: [summary.uc_late, summary.uc_total, summary.as_of], n: lines.ids.length};
card({name: 'home', key: keyEn(homeKey), draw: (f) => homeCard(EN, homeWords(EN, summary), lines, f), fail: (e) => {
  throw e;
}});
// the home card first: a card that fails falls back to it
await run(jobs.shift());
inLanguages('home', '/', (L) => (L.own('home.sentence') && L.own('home.sentence_caveat') ? homeWords(L, summary) : null), homeKey, (L, m, f) => homeCard(L, m, lines, f));
const seen = new Set();
// MoRTH / NHIDCL records (last updated 2016–18) and rail projects share one card each: it keeps the full export under
// Cloudflare Pages' 20,000-file limit (their pages point at og/older.png and og/rail.png)
const olderWords = (L) => ({
  title: L.t('home.older_toggle'),
  line: L.t('home.older_line', {n: groupIndian(summary.older ?? 0), from: summary.older_years?.[0] ?? '', to: summary.older_years?.[1] ?? ''}),
  sub: L.t('home.source_line', {source: 'MoRTH / NHIDCL PMIS', date: L.date(summary.as_of)}),
});
const olderMap = () => homeMapSvg({s: [], g: []});
card({name: 'older', key: keyEn({v: 1, y: summary.older_years}), draw: (f) => sharedCard(EN, olderWords(EN), olderMap(), f), fail: homeInstead('older', 'older')});
if (summary.rail) {
  const rail = existsSync(join(ROOT, 'public/d/rail.json')) ? JSON.parse(readFileSync(join(ROOT, 'public/d/rail.json'), 'utf8')) : {ids: [], g: [], a: [], s: []};
  const feats = rail.ids.map((id, i) => ({properties: {a: rail.a[i], s: rail.s[i]}, geometry: {type: 'MultiLineString', coordinates: rail.g[i].map((flat) => { const pts = []; for (let k = 0; k < flat.length; k += 2) pts.push([flat[k] / 1000, flat[k + 1] / 1000]); return pts; })}}));
  // the high-speed line now sits in d/fast.json (the map's "Fast trains" filter); the rail card still shows it
  const fast = existsSync(join(ROOT, 'public/d/fast.json')) ? JSON.parse(readFileSync(join(ROOT, 'public/d/fast.json'), 'utf8')) : {lines: []};
  for (const [, , src, st, a, , parts] of fast.lines)
    if (src === 'rail') feats.push({properties: {a, s: st === 'commissioned' ? 3 : 0}, geometry: {type: 'MultiLineString', coordinates: parts.map((flat) => { const pts = []; for (let k = 0; k < flat.length; k += 2) pts.push([flat[k] / 1e4, flat[k + 1] / 1e4]); return pts; })}});
  const railWords = (L) => ({
    title: L.t('rail.title'),
    line: L.t('rail.national', {late: summary.rail.late, with_target: summary.rail.with_target, total: groupIndian(summary.rail.projects)}),
    sub: L.t('home.source_line', {source: 'PIB, Lok Sabha', date: L.date(summary.rail.as_of)}),
  });
  const railMap = () => linesMapSvg(feats, {box: null, inset: false, colourOf: (x) => (x.properties.s === 3 ? C.done : '#6a4ea3')});
  const railKey = {v: 1, n: summary.rail.projects, l: summary.rail.late, w: summary.rail.with_target, g: feats.length};
  card({name: 'rail', key: keyEn(railKey), draw: (f) => sharedCard(EN, railWords(EN), railMap(), f), fail: homeInstead('rail', 'rail')});
  inLanguages('rail', '/rail/', (L) => (L.own('rail.title') && L.own('rail.national') ? railWords(L) : null), railKey, (L, m, f) => sharedCard(L, m, railMap(), f));
}
// state highways and city roads share one card (their pages point at og/state-roads.png)
{
  const roads = existsSync(join(ROOT, '.data/roads.json')) ? JSON.parse(readFileSync(join(ROOT, '.data/roads.json'), 'utf8')) : {total: 0, states: []};
  const rm = existsSync(join(ROOT, 'public/d/roads-map.json')) ? JSON.parse(readFileSync(join(ROOT, 'public/d/roads-map.json'), 'utf8')) : {lines: []};
  const feats = rm.lines.map(([, , , st, , , a, parts]) => ({properties: {a, s: st === 'completed' ? 3 : 0}, geometry: {type: 'MultiLineString', coordinates: parts.map((flat) => { const pts = []; for (let k = 0; k < flat.length; k += 2) pts.push([flat[k] / 1e4, flat[k + 1] / 1e4]); return pts; })}}));
  const roadsWords = (L) => ({
    title: L.t('roads.h1'),
    line: L.t('roads.seo_description', {n: groupIndian(roads.total), states: roads.states.filter((x) => x.name).length}),
    // the English line names its sources in English words; another language says the page's own coverage note
    sub: L.lang === 'en' ? L.t('home.source_line', {source: 'state agencies, World Bank, ADB', date: L.date(roads.as_of)}) : L.t('roads.coverage', {date: L.date(roads.as_of)}),
  });
  const roadsMap = () => linesMapSvg(feats, {box: null, inset: false, colourOf: (x) => (x.properties.s === 3 ? C.done : C.ink2)});
  const roadsKey = {v: 1, n: roads.total, s: roads.states.length, g: feats.length, d: roads.as_of};
  if (roads.total) {
    card({name: 'state-roads', key: keyEn(roadsKey), draw: (f) => sharedCard(EN, roadsWords(EN), roadsMap(), f), fail: homeInstead('state-roads', 'state-roads')});
    inLanguages('state-roads', '/highways/state-roads/', (L) => (L.own('roads.h1') && L.own('roads.seo_description') && L.own('roads.coverage') ? roadsWords(L) : null), roadsKey, (L, m, f) => sharedCard(L, m, roadsMap(), f));
  } else copyFileSync(join(OUT, 'home.png'), join(OUT, 'state-roads.png'));
}
// whether a language has an older record's page (a server build: every page in every language)
const olderIn = new Set();
for (const id of ids) {
  const p = JSON.parse(readFileSync(join(ROOT, '.data/projects', id + '.json'), 'utf8'));
  const name = p.canonical ?? id;
  if (p.older) {
    for (const l of OTHERS) if (hasPage(l, `/p/${name}/`)) olderIn.add(l);
    continue;
  }
  if (seen.has(name)) continue;
  seen.add(name);
  const payload = {n: p.name, s: p.status, l: p.late, c: p.cost.headline?.amount_inr, g: p.geometry, b: p.bbox, pr: p.progress?.physical_pct, nh: p.nh, st: p.states, ...(p.title && p.title !== p.name ? {t: p.title, sub: p.subtitle} : {}), ...(p.lead ? {ld: [p.lead.kind, p.lead.delay ?? null]} : {})};
  card({name, key: keyEn(payload), draw: (f) => drawProject(EN, projectCard(p, EN), p, f), fail: homeInstead(name, name)});
  // in another language: only where the page shows the name translated (else the page and its card stay English)
  inLanguages(name, `/p/${name}/`, (L) => (L.translated(projectNameOf(p)) ? projectCard(p, L) : null), {g: p.geometry, b: p.bbox, s: p.status, gb: p.geometry_basis}, (L, m, f) => drawProject(L, m, p, f));
}
inLanguages('older', (l) => olderIn.has(l), (L) => (L.own('home.older_toggle') && L.own('home.older_line') ? olderWords(L) : null), {}, (L, m, f) => sharedCard(L, m, olderMap(), f));
// corridors and metro lines
const pages = existsSync(join(ROOT, '.data/pages.json')) ? JSON.parse(readFileSync(join(ROOT, '.data/pages.json'), 'utf8')) : {c: [], m: []};
for (const slug of pages.c ?? []) {
  const c = JSON.parse(readFileSync(join(ROOT, '.data/corridors', slug + '.json'), 'utf8'));
  const payload = {n: c.name, r: c.rollup.parts, k: c.kind_label?.text ?? null, f: c.map.features.length, b: c.bbox, len: c.length_km, a: c.as_of.slice(0, 7)};
  card({name: 'c-' + slug, key: keyEn(payload), draw: (f) => drawCorridor(EN, corridorCard(c, EN), c, f), fail: homeInstead(`corridor ${slug}`, 'c-' + slug)});
  // its source line's date changes every day: the card is made again once a month, as the English one (payload `a`)
  inLanguages('c-' + slug, `/c/${slug}/`, (L) => (L.translated(c.name) ? corridorCard(c, L) : null), {f: c.map.features, b: c.bbox}, (L, m, f) => drawCorridor(L, m, c, f), (m) => ({...m, source: c.as_of.slice(0, 7)}));
  seen.add('c-' + slug);
}
for (const id of pages.m ?? []) {
  const l = JSON.parse(readFileSync(join(ROOT, '.data/metro', id + '.json'), 'utf8'));
  const payload = {n: l.name, s: l.status, c: l.colour, g: !!l.geometry, b: l.bbox, cost: l.cost?.cost_cr};
  card({name: id, key: keyEn(payload), draw: (f) => drawMetro(EN, metroCard(l, EN), l, f), fail: homeInstead(`metro ${id}`, id)});
  inLanguages(id, `/m/${id}/`, (L) => (L.translated(l.name) ? metroCard(l, L) : null), {g: l.geometry, b: l.bbox, c: l.colour, a: l.route?.status}, (L, m, f) => drawMetro(L, m, l, f));
  seen.add(id);
}
// several at a time: satori lays a card out on this thread while sharp encodes others on the thread pool
let next = 0;
await Promise.all(Array.from({length: Math.min(CONCURRENCY, jobs.length)}, async () => {
  while (next < jobs.length) await run(jobs[next++]);
}));
// the cards each language has, for the pages' og:image (src/lib/seo.ts, ogImage)
writeFileSync(join(ROOT, '.data', 'og.json'), JSON.stringify({langs: Object.fromEntries(OTHERS.map((l) => [l, [...madeIn[l]].sort()]))}));
// keep the cache from growing without bound: OG_CACHE_PRUNE=1 (the GitHub deploy, whose cache is saved after every run)
// drops the cards this build did not use; a local build keeps them all
let pruned = 0;
if (process.env.OG_CACHE_PRUNE === '1') for (const f of readdirSync(CACHE)) if (!used.has(f)) (rmSync(join(CACHE, f), {force: true}), pruned++);
const total = jobs.length + 1; // and the home card
const english = jobs.filter((j) => !j.lang).length + 1;
const inLangs = OTHERS.map((l) => `${l} ${madeIn[l].size}`).join(', ');
console.log(`og: ${english} cards${inLangs ? `, in other languages ${inLangs}` : ''} (${made} rendered, ${total - made} cached) in ${((Date.now() - started) / 1000).toFixed(1)} s${pruned ? `; ${pruned} unused cache files removed` : ''}`);
