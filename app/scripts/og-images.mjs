// Open Graph share cards (1200×630 PNG), made at build time with satori (text → paths) and sharp.
// One per generated project page plus og/home.png. Cached by content hash in .cache/og/, so rebuilds are quick.
import {existsSync, mkdirSync, readFileSync, writeFileSync, rmSync, copyFileSync, readdirSync} from 'node:fs';
import {createHash} from 'node:crypto';
import {dirname, join} from 'node:path';
import {fileURLToPath} from 'node:url';
import satori from 'satori';
import sharp from 'sharp';
import {moneyParts, moneyShortParts, yearsMonths, yearsMonthsRounded, formatDate, groupIndian, addDays, movedBy} from '../src/lib/format.ts';
import {STATUS_KEYS} from '../src/lib/status.ts';

const ROOT = join(dirname(fileURLToPath(import.meta.url)), '..');
const OUT = join(ROOT, 'public', 'og');
const CACHE = join(ROOT, '.cache', 'og');
const VERSION = 'og-5c'; // og-5: plain status words, no progress on open or done projects
mkdirSync(CACHE, {recursive: true});
rmSync(OUT, {recursive: true, force: true});
mkdirSync(OUT, {recursive: true});

const en = JSON.parse(readFileSync(join(ROOT, 'src/i18n/en.json'), 'utf8'));
const get = (k) => k.split('.').reduce((o, p) => (o ? o[p] : undefined), en);
const t = (k, params = {}) => {
  let v = get(k);
  if (v && typeof v === 'object') v = Number(params.n) === 1 ? v.one : v.other;
  return String(v ?? k).replace(/\{(\w+)\}/g, (m, p) => (params[p] ?? m));
};
const money = (inr, short = true) => {
  if (inr == null) return t('money.unknown');
  const p = short ? moneyShortParts(inr) : moneyParts(inr);
  return t('money.' + p.unit, {value: p.value});
};
const dur = (from, to, round = false) => {
  const {years: y, months: m, days} = (round ? yearsMonthsRounded : yearsMonths)(from, to);
  if (y && m) return t('duration.short.ym', {y, m});
  if (y) return t('duration.short.y', {n: y});
  if (m) return t('duration.short.m', {n: m});
  return t('duration.short.d', {n: days});
};

const fontsDir = join(ROOT, 'node_modules/@fontsource');
const fonts = [
  {name: 'Barlow', weight: 400, data: readFileSync(join(fontsDir, 'barlow/files/barlow-latin-400-normal.woff'))},
  {name: 'Barlow', weight: 600, data: readFileSync(join(fontsDir, 'barlow/files/barlow-latin-600-normal.woff'))},
  {name: 'Barlow', weight: 700, data: readFileSync(join(fontsDir, 'barlow/files/barlow-latin-700-normal.woff'))},
  {name: 'Barlow Condensed', weight: 700, data: readFileSync(join(fontsDir, 'barlow-condensed/files/barlow-condensed-latin-700-normal.woff'))},
  {name: 'Symbols', weight: 400, data: readFileSync(join(ROOT, 'scripts/assets/symbols-400.ttf'))},
  {name: 'Symbols', weight: 700, data: readFileSync(join(ROOT, 'scripts/assets/symbols-700.ttf'))},
];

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
const brand = () =>
  h('div', {display: 'flex', alignItems: 'center', gap: 14}, [
    {type: 'img', props: {src: 'data:image/svg+xml;base64,' + Buffer.from(readFileSync(join(ROOT, 'public/icon.svg'))).toString('base64'), width: 30, height: 37}},
    h('div', {fontSize: 26, fontWeight: 700, color: C.ink}, t('site.name')),
  ]);

async function render(left, map, file) {
  const svg = await satori(
    h('div', {width: 1200, height: 630, display: 'flex', background: C.ground, fontFamily: 'Barlow, Symbols'}, [
      h('div', {display: 'flex', flexDirection: 'column', justifyContent: 'space-between', width: 700, padding: '50px 30px 46px 60px'}, left),
      h('div', {display: 'flex', width: 500, height: 630, alignItems: 'center', justifyContent: 'center'}, [
        {type: 'img', props: {src: 'data:image/svg+xml;base64,' + Buffer.from(map).toString('base64'), width: MAP_W, height: MAP_H}},
      ]),
    ]),
    {width: 1200, height: 630, fonts: fonts.map((f) => ({...f, style: 'normal'}))},
  );
  await sharp(Buffer.from(svg)).png({compressionLevel: 9, palette: true, quality: 90}).toFile(file);
}

function chip(status, label) {
  const late = status === 'uc_late';
  const color = {uc_late: C.lateText, uc_on_time: C.ontime, open_pending: C.open}[status] ?? C.ink2;
  return h(
    'div',
    {display: 'flex', alignSelf: 'flex-start', padding: '8px 18px', borderRadius: '16px 16px 5px 5px', border: `2px solid ${late ? C.late : C.line}`, background: late ? C.lateWash : C.surface, color, fontSize: 26, fontWeight: 600},
    label ?? t('status.' + status),
  );
}

async function projectCard(p, file) {
  // the human title ("Delhi–Vadodara Expressway · Package 31") and what the page leads with (a verified opening, …)
  const title = p.title ?? p.name;
  const name = title.length > 90 ? title.slice(0, 87).replace(/\s+\S*$/, '') + '…' : title;
  const size = name.length > 60 ? 44 : name.length > 34 ? 52 : 62;
  const L = p.lead;
  const sched = p.dates?.scheduled_completion?.date;
  const lateLine = p.late
    ? t('card.late_by', {duration: dur(p.late.since, p.late.as_of)})
    : L?.kind === 'opened' && L.delay > 30 && sched
      ? t('card.opened_late', {duration: dur(sched, L.first, true)})
      : null;
  const label = L?.kind === 'opened' && L.flip ? t('status.opened') : L?.kind === 'reawarded' ? t('status.reawarded') : L?.kind === 'work_done' ? t('status.work_done') : null;
  const pct = p.progress?.physical_pct;
  const facts = [];
  if (p.cost.headline) facts.push(h('div', {display: 'flex', flexDirection: 'column'}, [h('div', {fontSize: 20, color: C.muted}, t('card.cost')), h('div', {fontSize: 40, fontWeight: 700, fontFamily: 'Barlow Condensed, Symbols', color: C.ink}, money(p.cost.headline.amount_inr))]));
  // no progress figure on what is open or done (NHAI leaves 0% on old completed records), as on the site
  const showPct = L?.kind !== 'opened' && ['uc_late', 'uc_on_time', 'work_done', 'terminated', 'unknown'].includes(p.status);
  if (pct != null && (showPct || L?.kind === 'reawarded'))
    facts.push(
      h('div', {display: 'flex', flexDirection: 'column', width: 250}, [
        h('div', {fontSize: 20, color: C.muted}, t('card.progress', {pct: pct % 1 ? pct.toFixed(1) : pct.toFixed(0)})),
        h('div', {display: 'flex', marginTop: 14, height: 12, borderRadius: 6, background: '#e0d9ca', width: 250}, [h('div', {width: Math.max(4, (Math.min(100, pct) / 100) * 250), height: 12, borderRadius: 6, background: STATUS_COLOR[p.status] ?? C.ink2})]),
      ]),
    );
  // only real NH numbers ("TBD", "-" and the like are the register's placeholders, not a road)
  const nhs = p.nh.map((n) => String(n).replace(/^0+(?=\d)/, '')).filter((n) => /^\d{1,4}[A-Z]{0,2}$/i.test(n));
  const where = [nhs.length ? 'NH ' + nhs.join(', ') : null, p.states.join(', ')].filter(Boolean).join(' · ');
  const left = [
    brand(),
    h('div', {display: 'flex', flexDirection: 'column', gap: 18}, [
      h('div', {fontSize: size, fontWeight: 600, lineHeight: 1.08, color: C.ink, letterSpacing: -1}, name),
      h('div', {fontSize: 24, color: C.ink2}, [p.subtitle, where].filter(Boolean).join(' · ')),
      h('div', {display: 'flex', gap: 16, alignItems: 'center', flexWrap: 'wrap'}, [chip(p.status, label), lateLine ? h('div', {fontSize: 30, fontWeight: 700, color: C.lateText}, lateLine) : null].filter(Boolean)),
    ]),
    h('div', {display: 'flex', gap: 44, alignItems: 'flex-end'}, facts.length ? facts : [h('div', {fontSize: 22, color: C.muted}, showPct ? t('card.progress_unknown') : t('money.unknown'))]),
  ];
  await render(left, mapSvg(p), file);
}

const tl = (name, max = 90) => (name.length > max ? name.slice(0, max - 3).replace(/\s+\S*$/, '') + '…' : name);
async function corridorCard(c, file) {
  const name = tl(c.name);
  const size = name.length > 60 ? 44 : name.length > 34 ? 52 : 62;
  const parts = c.rollup.parts.map((p) => t('corridor.rollup.' + p.k, {n: groupIndian(p.n)}) + (p.late ? ' ' + (p.late === p.n ? t('corridor.all_late') : t('corridor.some_late', {n: p.late})) : ''));
  const left = [
    brand(),
    h('div', {display: 'flex', flexDirection: 'column', gap: 16}, [
      h('div', {fontSize: 22, fontWeight: 600, color: C.muted, letterSpacing: 1}, (c.kind_label?.text ?? '').toUpperCase()),
      h('div', {fontSize: size, fontWeight: 600, lineHeight: 1.08, color: C.ink, letterSpacing: -1}, name),
      h('div', {fontSize: 24, color: C.ink2}, [c.length_km ? Math.round(c.length_km) + ' km' : null, c.package_count + ' packages', c.states.join(', ')].filter(Boolean).join(' · ')),
      h('div', {display: 'flex', flexWrap: 'wrap', gap: '6px 14px', fontSize: 28, fontWeight: 600, color: C.ink}, parts.map((x) => h('span', {color: /late/.test(x) ? C.lateText : C.ink}, x))),
    ]),
    h('div', {fontSize: 22, color: C.muted}, t('home.source_line', {source: 'NHAI Data Lake', date: formatDate(c.as_of)})),
  ];
  await render(left, linesMapSvg(c.map.features, {box: c.bbox, colourOf: (f) => STATUS_BY_INDEX(f.properties.s)}), file);
}
async function metroCard(l, file) {
  const name = tl(l.name);
  const size = name.length > 60 ? 44 : name.length > 34 ? 52 : 62;
  // "Late by 11 months", from the count of days (the share image is English; nothing is cut out of a sentence)
  const late = l.status.late && l.status.late_days ? t('metro.late_by', {duration: movedBy(l.status.late_days)}) : null;
  const left = [
    brand(),
    h('div', {display: 'flex', flexDirection: 'column', gap: 16}, [
      h('div', {fontSize: 22, fontWeight: 600, color: C.muted, letterSpacing: 1}, (l.system + ' · ' + l.city).toUpperCase()),
      h('div', {fontSize: size, fontWeight: 600, lineHeight: 1.08, color: C.ink, letterSpacing: -1}, name),
      h('div', {display: 'flex', gap: 16, alignItems: 'center', flexWrap: 'wrap'}, [
        h('div', {display: 'flex', padding: '8px 18px', borderRadius: '16px 16px 5px 5px', border: `2px solid ${late ? C.late : C.line}`, background: late ? C.lateWash : C.surface, color: late ? C.lateText : C.ink2, fontSize: 26, fontWeight: 600}, l.status.long?.text ?? ''),
        late ? h('div', {fontSize: 28, fontWeight: 700, color: C.lateText}, late) : null,
      ].filter(Boolean)),
    ]),
    h('div', {fontSize: 22, color: C.muted}, l.cost?.cost_cr ? t('card.cost') + ': ' + money(l.cost.cost_cr * 1e7) + (l.cost.scope === 'project' ? ' (' + t('metro.cost_scope_project') + ')' : '') : ' '),
  ];
  const feats = l.geometry ? [{properties: {a: l.route.status === 'approximate' ? 1 : 0}, geometry: l.geometry}] : [];
  await render(left, linesMapSvg(feats, {box: l.bbox, colourOf: () => l.colour ?? '#56677a'}), file);
}
async function sharedCard(title, line, sub, map, file) {
  const left = [
    brand(),
    h('div', {display: 'flex', flexDirection: 'column', gap: 18}, [
      h('div', {fontSize: 58, fontWeight: 600, lineHeight: 1.1, color: C.ink, letterSpacing: -1}, title),
      h('div', {fontSize: 28, color: C.ink2, lineHeight: 1.3}, line),
    ]),
    h('div', {fontSize: 22, color: C.muted}, sub),
  ];
  await render(left, map, file);
}

async function homeCard(s, lines, file) {
  const left = [
    brand(),
    h('div', {display: 'flex', flexDirection: 'column', gap: 18}, [
      h('div', {display: 'flex', flexWrap: 'wrap', fontSize: 58, fontWeight: 600, lineHeight: 1.1, color: C.ink, letterSpacing: -1}, [
        h('span', {color: C.lateText, fontWeight: 700, marginRight: 14}, groupIndian(s.uc_late)),
        h('span', {}, t('home.sentence', {late: '', total: groupIndian(s.uc_total)}).trim()),
      ]),
      h('div', {fontSize: 24, color: C.ink2}, t('home.sentence_caveat_label') + ': ' + (s.late_caveat ?? t('flags.late_no_new_date', {date: formatDate(s.as_of)}))),
    ]),
    h('div', {fontSize: 22, color: C.muted}, t('home.source_line', {source: s.sources[0]?.label ?? 'NHAI', date: formatDate(s.as_of)})),
  ];
  await render(left, homeMapSvg(lines), file);
}

const ids = JSON.parse(readFileSync(join(ROOT, '.data/ids.json'), 'utf8'));
const summary = JSON.parse(readFileSync(join(ROOT, '.data/summary.json'), 'utf8'));
const lines = JSON.parse(readFileSync(join(ROOT, 'public/d/lines.json'), 'utf8'));
const geoHash = createHash('sha256').update(LAND + STATES).digest('hex').slice(0, 8);
const started = Date.now();
let made = 0;
const used = new Set(); // cache files this build reads
const one = async (name, payload, fn) => {
  const key = createHash('sha256').update(VERSION + geoHash + JSON.stringify(payload)).digest('hex').slice(0, 16);
  const cached = join(CACHE, `${name}-${key}.png`);
  used.add(`${name}-${key}.png`);
  if (!existsSync(cached)) {
    await fn(cached);
    made++;
  }
  copyFileSync(cached, join(OUT, name + '.png'));
};
await one('home', {s: [summary.uc_late, summary.uc_total, summary.as_of], n: lines.ids.length}, (f) => homeCard(summary, lines, f));
const seen = new Set();
// MoRTH / NHIDCL records (last updated 2016–18) and rail projects share one card each: it keeps the full export under
// Cloudflare Pages' 20,000-file limit (their pages point at og/older.png and og/rail.png)
await one('older', {v: 1, y: summary.older_years}, (f) =>
  sharedCard(t('home.older_toggle'), t('home.older_line', {n: groupIndian(summary.older ?? 0), from: summary.older_years?.[0] ?? '', to: summary.older_years?.[1] ?? ''}), t('home.source_line', {source: 'MoRTH / NHIDCL PMIS', date: formatDate(summary.as_of)}), homeMapSvg({s: [], g: []}), f),
);
if (summary.rail) {
  const rail = existsSync(join(ROOT, 'public/d/rail.json')) ? JSON.parse(readFileSync(join(ROOT, 'public/d/rail.json'), 'utf8')) : {ids: [], g: [], a: [], s: []};
  const feats = rail.ids.map((id, i) => ({properties: {a: rail.a[i], s: rail.s[i]}, geometry: {type: 'MultiLineString', coordinates: rail.g[i].map((flat) => { const pts = []; for (let k = 0; k < flat.length; k += 2) pts.push([flat[k] / 1000, flat[k + 1] / 1000]); return pts; })}}));
  // the high-speed line now sits in d/fast.json (the map's "Fast trains" filter); the rail card still shows it
  const fast = existsSync(join(ROOT, 'public/d/fast.json')) ? JSON.parse(readFileSync(join(ROOT, 'public/d/fast.json'), 'utf8')) : {lines: []};
  for (const [, , src, st, a, , parts] of fast.lines)
    if (src === 'rail') feats.push({properties: {a, s: st === 'commissioned' ? 3 : 0}, geometry: {type: 'MultiLineString', coordinates: parts.map((flat) => { const pts = []; for (let k = 0; k < flat.length; k += 2) pts.push([flat[k] / 1e4, flat[k + 1] / 1e4]); return pts; })}});
  await one('rail', {v: 1, n: summary.rail.projects, l: summary.rail.late, w: summary.rail.with_target, g: feats.length}, (f) =>
    sharedCard(t('rail.title'), t('rail.national', {late: summary.rail.late, with_target: summary.rail.with_target, total: groupIndian(summary.rail.projects)}), t('home.source_line', {source: 'PIB, Lok Sabha', date: formatDate(summary.rail.as_of)}), linesMapSvg(feats, {box: null, inset: false, colourOf: (x) => (x.properties.s === 3 ? C.done : '#6a4ea3')}), f),
  );
}
// state highways and city roads share one card (their pages point at og/state-roads.png)
{
  const roads = existsSync(join(ROOT, '.data/roads.json')) ? JSON.parse(readFileSync(join(ROOT, '.data/roads.json'), 'utf8')) : {total: 0, states: []};
  const rm = existsSync(join(ROOT, 'public/d/roads-map.json')) ? JSON.parse(readFileSync(join(ROOT, 'public/d/roads-map.json'), 'utf8')) : {lines: []};
  const feats = rm.lines.map(([, , , st, , , a, parts]) => ({properties: {a, s: st === 'completed' ? 3 : 0}, geometry: {type: 'MultiLineString', coordinates: parts.map((flat) => { const pts = []; for (let k = 0; k < flat.length; k += 2) pts.push([flat[k] / 1e4, flat[k + 1] / 1e4]); return pts; })}}));
  if (roads.total)
    await one('state-roads', {v: 1, n: roads.total, s: roads.states.length, g: feats.length, d: roads.as_of}, (f) =>
      sharedCard(t('roads.h1'), t('roads.seo_description', {n: groupIndian(roads.total), states: roads.states.filter((x) => x.name).length}), t('home.source_line', {source: 'state agencies, World Bank, ADB', date: formatDate(roads.as_of)}), linesMapSvg(feats, {box: null, inset: false, colourOf: (x) => (x.properties.s === 3 ? C.done : C.ink2)}), f),
    );
  else copyFileSync(join(OUT, 'home.png'), join(OUT, 'state-roads.png'));
}
for (const id of ids) {
  const p = JSON.parse(readFileSync(join(ROOT, '.data/projects', id + '.json'), 'utf8'));
  if (p.older) continue;
  const name = p.canonical ?? id;
  if (seen.has(name)) continue;
  seen.add(name);
  const payload = {n: p.name, s: p.status, l: p.late, c: p.cost.headline?.amount_inr, g: p.geometry, b: p.bbox, pr: p.progress?.physical_pct, nh: p.nh, st: p.states, ...(p.title && p.title !== p.name ? {t: p.title, sub: p.subtitle} : {}), ...(p.lead ? {ld: [p.lead.kind, p.lead.delay ?? null]} : {})};
  try {
    await one(name, payload, (f) => projectCard(p, f));
  } catch (e) {
    console.warn(`og: ${name} failed (${e.message}); using the home card`);
    copyFileSync(join(OUT, 'home.png'), join(OUT, name + '.png'));
  }
}
// corridors and metro lines
const pages = existsSync(join(ROOT, '.data/pages.json')) ? JSON.parse(readFileSync(join(ROOT, '.data/pages.json'), 'utf8')) : {c: [], m: []};
for (const slug of pages.c ?? []) {
  const c = JSON.parse(readFileSync(join(ROOT, '.data/corridors', slug + '.json'), 'utf8'));
  const payload = {n: c.name, r: c.rollup.parts, k: c.kind_label?.text ?? null, f: c.map.features.length, b: c.bbox, len: c.length_km, a: c.as_of.slice(0, 7)};
  try {
    await one('c-' + slug, payload, (f) => corridorCard(c, f));
  } catch (e) {
    console.warn(`og: corridor ${slug} failed (${e.message}); using the home card`);
    copyFileSync(join(OUT, 'home.png'), join(OUT, 'c-' + slug + '.png'));
  }
  seen.add('c-' + slug);
}
for (const id of pages.m ?? []) {
  const l = JSON.parse(readFileSync(join(ROOT, '.data/metro', id + '.json'), 'utf8'));
  const payload = {n: l.name, s: l.status, c: l.colour, g: !!l.geometry, b: l.bbox, cost: l.cost?.cost_cr};
  try {
    await one(id, payload, (f) => metroCard(l, f));
  } catch (e) {
    console.warn(`og: metro ${id} failed (${e.message}); using the home card`);
    copyFileSync(join(OUT, 'home.png'), join(OUT, id + '.png'));
  }
  seen.add(id);
}
// keep the cache from growing without bound: OG_CACHE_PRUNE=1 (the GitHub deploy, whose cache is saved after every run)
// drops the cards this build did not use; a local build keeps them all
let pruned = 0;
if (process.env.OG_CACHE_PRUNE === '1') for (const f of readdirSync(CACHE)) if (!used.has(f)) (rmSync(join(CACHE, f), {force: true}), pruned++);
console.log(`og: ${seen.size + 1} cards (${made} rendered, ${seen.size + 1 - made} cached) in ${((Date.now() - started) / 1000).toFixed(1)} s${pruned ? `; ${pruned} unused cache files removed` : ''}`);
void addDays;
