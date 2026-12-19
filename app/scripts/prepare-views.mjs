// Corridor, metro and rail view models (read at build time by /c/, /m/, /metro/, /r/ and /rail/), plus their compact
// map layers in public/d/ and their search rows. Called by prepare-data.mjs after the highway projects are built.
import {existsSync, readFileSync} from 'node:fs';
import {dirname, join} from 'node:path';
import {fileURLToPath} from 'node:url';
import {formatDate, plainTitle} from '../src/lib/format.ts';
import {companyName, nameWithheld, WITHHELD} from '../src/lib/names.ts';
import {bm, bmList} from './prepare-extra.mjs';

export const corridorSlug = (id) => id.replace(/^corridor-/, '');
const slugify = (s) =>
  String(s ?? '')
    .normalize('NFKD')
    .replace(/[̀-ͯ]/g, '')
    .toLowerCase()
    .replace(/&/g, ' and ')
    .replace(/[^a-z0-9]+/g, '-')
    .replace(/^-+|-+$/g, '');
export const citySlug = slugify;
const normKey = (s) => String(s ?? '').normalize('NFKD').replace(/[̀-ͯ]/g, '').toLowerCase().replace(/[^a-z0-9]+/g, ' ').trim();
const ROLLUP_ORDER = ['completed', 'open_to_traffic', 'work_done', 'under_construction', 're_awarded', 'awarded_not_started', 'approved_not_awarded', 'terminated', 'not_published'];
const APP_STATUS = {approved_not_awarded: 'approved', awarded_not_started: 'awarded', open_to_traffic: 'open_pending', completed: 'completed', terminated: 'terminated', not_published: 'unknown'};
const appStatus = (key, lateDays) => (key === 'under_construction' ? (lateDays && lateDays > 0 ? 'uc_late' : 'uc_on_time') : APP_STATUS[key] ?? 'unknown');

// map filter category (contract 2.7 stamps `cat`; older exports fall back to the same rule, map_category.py)
export const isFastRail = (p) => (p?.cat ? p.cat === 'fast' : p?.agency === 'hsr' || p?.kind === 'high_speed' || p?.kind === 'semi_high_speed');
export const isFastMetro = (p) => (p?.cat ? p.cat === 'fast' : p?.agency === 'rrts');
const q4 = (parts) => parts.map((l) => l.flatMap(([x, y]) => [Math.round(x * 1e4), Math.round(y * 1e4)]));

function geomParts(g) {
  if (!g) return [];
  if (g.type === 'LineString') return [g.coordinates];
  if (g.type === 'MultiLineString') return g.coordinates;
  return [];
}
function simpleGeom(g, simplify, tol, maxPts = 400) {
  const parts = geomParts(g);
  if (!parts.length) return null;
  const r = (p) => [Math.round(p[0] * 1e4) / 1e4, Math.round(p[1] * 1e4) / 1e4];
  let t = tol;
  let out;
  for (;;) {
    out = parts.map((l) => simplify(l.map((p) => [p[0], p[1]]), t).map(r)).filter((l) => l.length > 1);
    const n = out.reduce((a, l) => a + l.length, 0);
    if (n <= maxPts || t > 0.05) break;
    t *= 2;
  }
  if (!out.length) return null;
  return out.length === 1 ? {type: 'LineString', coordinates: out[0]} : {type: 'MultiLineString', coordinates: out};
}
const placesOf = (name) => {
  // "Vadodara Mumbai Expressway (Jujuwa - Gandeva) from Km…" -> "Jujuwa – Gandeva"; "(Ankleshwar to Manubar)";
  // "[Sardar Patel Ring Road - Sindhrej Village]". Groups naming a package or phase are not places.
  const re = /[([]([^()[\]]*?(?:\s[-–]\s|\sto\s)[^()[\]]*?)[)\]]/gi;
  const CHAIN = /\b(?:km|ch)\b\.?\s*\d|\d+\s*\+\s*\d|\d+\.\d+\s*(?:to|-)/i;
  const clip = (x) => (x.length > 72 ? x.slice(0, 69).replace(/\s+\S*$/, '') + '…' : x);
  for (const m of String(name ?? '').matchAll(re)) {
    if (CHAIN.test(m[1]) || /\b(pkg|package|phase|section)\b/i.test(m[1])) continue;
    return clip(m[1].replace(/\s+(?:[-–]|to)\s+/gi, ' – ').trim());
  }
  // the trailing "[…]" description, which may hold parentheses ("[Sohna-Gurugram Road (NH-248A) near Alipur Village …]")
  const b = /\[([^\]]{6,})\]\s*$/.exec(String(name ?? ''));
  if (b && !CHAIN.test(b[1]) && !/\b(pkg|package|phase)\b/i.test(b[1])) return clip(b[1].replace(/\s+(?:[-–]|to)\s+/gi, ' – ').trim());
  // "… highway of Vill-Lohadda to Vill-Karaunda Mahajan from km 27.000 …"
  const v = '(?:[Vv]ill(?:age)?[-.\\s]+)?';
  const m2 = new RegExp(`\\bof\\s+${v}([A-Z][A-Za-z .'-]{2,40}?)\\s+to\\s+${v}([A-Z][A-Za-z .'-]{2,40}?)(?=\\s+(?:from|at|on|km|in|section)\\b|\\s*[([,]|$)`).exec(String(name ?? ''));
  if (m2 && !/\d/.test(m2[1] + m2[2])) return m2[1].trim() + ' – ' + m2[2].trim();
  return null;
};
// ---------------------------------------------------------------- human titles
// "Delhi-Vadodara Greenfield Alignment (NH-148N) (Pkg-31) (Ch.824+920 to Ch.844+382) [Junction near Pratap nagar
// Village - Junction near Dodka Village]" -> title "Delhi–Vadodara Expressway · Package 31", subtitle "Pratapnagar –
// Dodka"; the official name stays on the page in small type. Only when the corridor and the package label are known.
const titleCase = (w) => (/^[a-z][a-z'-]*$/.test(w) && !/^(of|and|the|to|on|at|in)$/.test(w) ? w[0].toUpperCase() + w.slice(1) : w);
/** A line drawn as a corridor (backend corridor_lines.py): the agency's tender-drawing parts, our estimated parts and
 *  parts as OpenStreetMap contributors propose them, each a list of [lon, lat] runs at 1e-5. */
function corridorParts(c) {
  if (!c) return null;
  const r = (xs) => (xs ?? []).map((p) => p.map(([x, y]) => [Math.round(x * 1e5) / 1e5, Math.round(y * 1e5) / 1e5]));
  const out = {official: r(c.official), estimate: r(c.estimate), osm: r(c.osm), agency: c.agency ?? null};
  if (!c.mapped && !c.stations?.length) return out;
  // a line mapped station by station (backend corridor_mapped.py): finished track, its stations (where each
  // position comes from), ramps and depots, contract packages (ends, length, contractor) and the streets around it
  const num = (v) => (typeof v === 'number' ? v : null);
  return {
    ...out,
    track: r(c.track),
    // the open stretch: OpenStreetMap's route of it, which the drawing replaced (backend corridor_lines.merge)
    open: r(c.open),
    stations: (c.stations ?? []).filter((s) => typeof s.lon === 'number').map((s) => ({name: String(s.name), lon: s.lon, lat: s.lat, conf: s.conf ?? null, km: num(s.km), x: Array.isArray(s.x) ? s.x.map(String) : []})),
    marks: (c.marks ?? []).filter((m) => typeof m.lon === 'number').map((m) => ({id: String(m.id), kind: m.kind === 'depot' ? 'depot' : 'ramp', name: String(m.name ?? ''), lon: m.lon, lat: m.lat, on_line: !!m.on_line})),
    packages: (c.packages ?? []).filter((k) => k.code && Array.isArray(k.bbox)).map((k) => ({code: String(k.code), title: k.title ?? null, from: k.from ?? null, to: k.to ?? null, km: num(k.km), record_km: num(k.record_km), contractor: k.contractor ?? null, stations: (k.stations ?? []).map(String), bbox: k.bbox, ends: k.ends ?? [], parts: r(k.parts)})),
    context: typeof c.context === 'string' ? c.context : null,
  };
}

export function cleanPlace(raw) {
  let s = String(raw ?? '')
    .replace(/\([^)]*\)/g, ' ')
    .replace(/^.*\bfrom\s+/i, '')
    .replace(/\s+section\s*$/i, '')
    .replace(/\b(?:junction|jn)\.?\s+(?:near|nr\.?|with|of)\s+/gi, '')
    .replace(/^\s*(?:starting|ending|start|end)\s+(?:near|at|from)\s+/i, '')
    .replace(/^\s*(?:near|nr\.?)\s+/i, '')
    .replace(/^\s*(?:vill(?:age)?|vil)[-.\s]+/i, '')
    .replace(/\s+of\s+[A-Z][a-z]+\s+district\s*$/i, '')
    .replace(/\s+(?:village|vill\.?|town)\b\.?/gi, '')
    .replace(/\s+near\s+.+$/i, '')
    .replace(/\s{2,}/g, ' ')
    .trim();
  // "Pratap nagar" (lower-case suffix: the source split one word) -> "Pratapnagar"
  s = s.replace(/\b([A-Z][a-z]+) (nagar|pur|puram|wadi|gaon|garh|bad|abad)\b/g, '$1$2');
  return s.split(' ').map(titleCase).join(' ');
}
const LEAD_PAIR = /^([A-Z][a-z]+(?: [A-Z][a-z]+){0,2})\s*[-–]\s*([A-Z][a-z]+(?: [A-Z][a-z]+){0,2})(?=\s*(?:\(|\[|\bfrom\b|\bkm\b|\bsection\b|$))/;
export function packagePlaces(name, corridorName = '') {
  let p = placesOf(name);
  if (!p) {
    const m = LEAD_PAIR.exec(String(name ?? '').trim());
    if (m) p = m[1].trim() + ' – ' + m[2].trim();
  }
  if (!p) return null;
  const ends = p.split(' – ').map(cleanPlace).filter((x) => x && x.length > 1 && !/\d/.test(x) && !/\b(package|pkg|laning|lane|expressway)\b/i.test(x));
  if (ends.length !== 2 || ends[0] === ends[1]) return null;
  const out = ends.join(' – ');
  const k = (x) => normKey(x).replace(/\bto\b/g, '').replace(/\s+/g, '');
  return corridorName && k(corridorName).includes(k(ends[0]) + k(ends[1])) ? null : out;
}
export function corridorShort(name) {
  let s = String(name ?? '').replace(/\s*\((?:NH|NE|SH)[-\s]?[^)]*\)\s*$/i, '').trim();
  if ((s.match(/\(/g) ?? []).length > (s.match(/\)/g) ?? []).length) s = s.slice(0, s.lastIndexOf('(')).trim();
  return s;
}
/** NHAI's package label ("Pkg-31", "Section 2") as its word and number: {w: 'package' | 'section', n: '31'} */
export function packageNo(label) {
  if (!label) return null;
  const m = /^(?:pkg|package)\s*[-–]?\s*0*([0-9]+[A-Z]?|[IVX]+[AB]?|[AB])$/i.exec(String(label).trim());
  if (m) return {w: 'package', n: m[1].toUpperCase()};
  const s = /^section\s*0*(\d+)$/i.exec(String(label).trim());
  return s ? {w: 'section', n: s[1]} : null;
}
// the title's English form (search rows, share images) from the site's own strings (src/i18n/en.json pkgtitle.package,
// pkgtitle.section, corridor.phase); pages print the parts with t() in their language
const EN = JSON.parse(readFileSync(join(dirname(fileURLToPath(import.meta.url)), '..', 'src', 'i18n', 'en.json'), 'utf8'));
const EN_WORD = {package: EN.pkgtitle?.package, section: EN.pkgtitle?.section, phase: EN.corridor?.phase};
const enWord = (k) => (k ? String(EN_WORD[k.w] ?? k.n).replace('{n}', k.n) : null);
export const packageWord = (label) => enWord(packageNo(label));
/** {title, title_k, subtitle, official}: a short human title where the corridor and package are known, else the official
 *  name. title_k = its parts {name, w, n}: a page shows them in its language ("{name} · Package {n}") */
export function humanTitle(official, corridor) {
  const k = packageNo(corridor?.package_label);
  const cname = corridorShort(corridor?.name);
  if (!k || !cname) return {title: official, title_k: null, subtitle: null, official: null};
  return {title: `${cname} · ${enWord(k)}`, title_k: {name: cname, ...k}, subtitle: packagePlaces(official, cname), official};
}

const phaseNo = (name) => {
  const m = /\bphase[-\s]*([IVX]+[AB]?|\d+[AB]?)\b/i.exec(name ?? '');
  return m ? m[1].toUpperCase() : null;
};
const phaseOf = (name) => enWord(phaseNo(name) ? {w: 'phase', n: phaseNo(name)} : null);
const shortName = (name) => {
  const s = String(name ?? '').split(/\s+from\s+(?:km|ch)|\s+\[|\(\s*(?:pkg|package|phase)|\s+km\.?\s*\d/i)[0].replace(/\s+/g, ' ').trim();
  return s.length > 70 ? s.slice(0, 67).replace(/\s+\S*$/, '') + '…' : s;
};
// ---------------------------------------------------------------- corridors
/** A card's drawn picture (contract 2.44, backend route_pictures.py) as the pages use it: {src, w, h, basis}. The
 *  pictures come in their own bundle (scripts/publish-data.sh, site-pictures-<sha12>.tar), which may be a day apart
 *  from the data: a card whose picture is not in `dir` shows none rather than a broken image. */
export function pictureOf(c, dir) {
  const p = c?.picture;
  if (!(p?.path && p.w && p.h)) return null;
  if (dir && !existsSync(join(dir, p.path))) return null;
  return {src: `data/${p.path}`, w: p.w, h: p.h, basis: p.basis ?? 'nhai'};
}

export function buildCorridors(X, {dir, views, hasProjectPage}) {
  const out = [];
  const minById = X.corridorRow;
  for (const row of X.corridorsMin) {
    const f = join(dir, 'projects', row.id + '.json');
    if (!existsSync(f)) continue;
    const card = X.readJson(f);
    const parentRow = card.parent ? minById.get(card.parent.id) : null;
    // a section's own names (an alias that is the parent's name, e.g. VME's "Delhi Mumbai Expressway", is the parent's)
    const parentKeys = new Set(parentRow ? [parentRow.name, ...(parentRow.aliases ?? [])].map(normKey) : []);
    const names = [card.name, ...(card.aliases ?? []).filter((a) => !parentKeys.has(normKey(a)))];
    const chainNames = parentRow ? [parentRow.name, ...(parentRow.aliases ?? [])] : [];
    const ru = card.rollup ?? {};
    const pr = X.processCard(card, {names, chainNames, scheduled: card.scheduled_last, done: !!ru.all_complete, late: (ru.late ?? 0) > 0});

    const sectionName = new Map((card.children ?? []).map((c) => [c.id, c.name]));
    const pkgs = (card.packages ?? []).map((p) => {
      const v = views.get(p.id);
      const route = p.route ? 'exact' : p.route_approx ? 'approx' : 'none';
      return {
        id: p.id,
        page: hasProjectPage(p.id),
        label: p.package_label ?? null,
        no: p.package_no ?? null,
        // km the record states; else the km derived from its neighbours (shown as approximate)
        km: p.km_from != null || p.km_to != null ? [p.km_from ?? null, p.km_to ?? null] : p.km_derived ? [p.km_derived[0], p.km_derived[1]] : [null, null],
        km_approx: p.km_from == null && p.km_to == null && !!p.km_derived,
        order: p.order ?? null,
        branch: p.branch ?? null,
        chain: p.chain ?? 'main',
        role: p.role ?? 'works',
        // the kind of work (contract 2.22, stretch_groups.py): a maintenance, safety or other contract is never one of
        // the packages that build the road (works), so never "being built" or "late" (src/lib/status.ts isBuilding)
        wc: p.work_class ?? v?.wc ?? null,
        section: p.section ?? null,
        section_name: p.section ? sectionName.get(p.section) ?? minById.get(p.section)?.name ?? null : null,
        status: v?.status ?? appStatus(p.status, p.late_by_days),
        // after the verified events (prepare-data.mjs, deriveLead): an opened or re-awarded package is not "late"
        late_days: v ? (v.late?.days ?? null) : (p.late_by_days ?? null),
        lead: v?.lead ? {kind: v.lead.kind, delay: v.lead.delay ?? null, date: v.lead.date ?? v.lead.first ?? null, contractor: v.lead.contractor ?? null} : null,
        sub: v?.subtitle ?? null,
        sched: p.scheduled_completion ?? null,
        len: p.length_km ?? null,
        cost_cr: p.cost_cr ?? null,
        pct: v?.progress?.physical_pct ?? null,
        route,
        approx_note: route === 'approx' ? v?.approx?.note ?? null : null,
        places: placesOf(p.name),
        short: p.short_name ?? placesOf(p.name) ?? (normKey(shortName(p.name)).startsWith(normKey(card.name).split(' ').slice(0, 2).join(' ')) ? phaseOf(p.name) ?? shortName(p.name) : shortName(p.name)),
        // a package named only by its phase ("Phase I"): the number, for the page's own word (corridor.phase)
        phase: !p.short_name && !placesOf(p.name) && normKey(shortName(p.name)).startsWith(normKey(card.name).split(' ').slice(0, 2).join(' ')) ? phaseNo(p.name) ?? undefined : undefined,
        name: p.name,
      };
    });
    // the backend's order (contract 2.11): package number in the direction the corridor is named, each spur after
    // the main line. Rows without it (older exports) keep the order they came in; km never re-sorts packages
    const kmOrder = (list) => (list.every((p) => p.order !== null) ? [...list].sort((a, b) => a.order - b.order) : list);
    const groups = [];
    const bySection = new Map();
    for (const p of pkgs) {
      const k = p.section ?? '';
      if (!bySection.has(k)) bySection.set(k, []);
      bySection.get(k).push(p);
    }
    const order = [...(card.children ?? []).map((c) => c.id), ''];
    for (const k of [...order, ...[...bySection.keys()].filter((k) => !order.includes(k))]) {
      const list = bySection.get(k);
      if (!list?.length) continue;
      groups.push({section: k || null, name: k ? sectionName.get(k) ?? minById.get(k)?.name ?? k : null, slug: k ? corridorSlug(k) : null, packages: kmOrder(list)});
    }

    // map: exact NHAI routes by status, approximate segments dashed; the rest listed as "not on the map"
    const features = [];
    let bbox = null;
    const grow = (g) => {
      for (const l of geomParts(g)) for (const [x, y] of l) bbox = bbox ? [Math.min(bbox[0], x), Math.min(bbox[1], y), Math.max(bbox[2], x), Math.max(bbox[3], y)] : [x, y, x, y];
    };
    const tol = pkgs.length > 20 ? 0.003 : 0.0015;
    for (const p of pkgs) {
      const v = views.get(p.id);
      let g = null, a = 0;
      if (p.route === 'exact' && v?.geometry_basis === 'route') g = simpleGeom(v.geometry, X.simplify, tol, pkgs.length > 20 ? 120 : 300);
      else if (p.route === 'approx' && v?.approx?.geometry) (g = v.approx.geometry), (a = 1);
      if (!g) continue;
      grow(g);
      features.push({type: 'Feature', properties: {id: p.id, s: X.statusIndex(p.status), a, l: p.label ?? p.short, k: p.route}, geometry: g});
    }
    const offMap = pkgs.filter((p) => p.route === 'none').map((p) => ({id: p.id, label: p.label, places: p.places, short: p.short, name: p.name, page: p.page, reason: p.km[0] === null ? 'no_km' : 'no_neighbours'}));

    // combined timeline: package completion dates (grouped by year when there are many), sourced events, today
    const tl = [];
    const dated = pkgs.filter((p) => p.sched && p.role === 'works');
    if (dated.length <= 12)
      for (const p of dated) tl.push({date: p.sched, precision: 'day', kind: 'planned', key: 'pkg_due', params: {pkg: p.label ?? p.short}, source: null});
    else {
      const byYear = new Map();
      for (const p of dated) {
        const y = p.sched.slice(0, 4);
        const e = byYear.get(y) ?? {n: 0, last: p.sched};
        e.n++;
        if (p.sched > e.last) e.last = p.sched;
        byYear.set(y, e);
      }
      for (const [y, e] of byYear) tl.push({date: e.last, precision: 'year', kind: 'planned', key: 'pkgs_due_year', params: {n: e.n, year: y}, source: null});
    }
    // one row per event: the same opening reported under three spellings of a section is one row; a planned event
    // drops the "(planned)" in its title (the row carries a "Planned" tag) and a planned completion reads as a due
    // date, not as "Reported complete"
    const evSeen = new Set();
    for (const e of pr.events) {
      if (!e.firm || !e.date) continue;
      const planned = e.date_kind === 'planned';
      const msg = planned ? X.unplanned(e.title) : e.title;
      // "Reported complete" (the export's wording for a completion that happened) said of a planned one: a due date
      const inner = msg.key === 'enrich.ev.section' ? msg.args?.event : msg;
      const due = planned && msg !== e.title && ['enrich.ev.completion', 'enrich.ev_planned.completion'].includes(inner?.key);
      const section = due && msg.key === 'enrich.ev.section' ? msg.params?.section ?? null : null;
      const norm = (x) => String(x ?? '').toLowerCase().replace(/[^a-z0-9]+/g, '');
      const k = e.date.slice(0, 10) + '|' + (due ? '\u0000due|' + norm(section) : norm(msg.text));
      if (evSeen.has(k)) continue;
      evSeen.add(k);
      const row = {date: e.date.slice(0, 10), precision: e.precision === 'datetime' ? 'day' : e.precision, kind: planned ? 'planned' : 'actual', key: 'event', source: null, src: e.sources[0] ?? null};
      tl.push(due ? {...row, key: section ? 'due_complete_section' : 'due_complete', params: section ? {section} : undefined} : {...row, msg});
    }
    tl.push({date: X.AS_OF, precision: 'day', kind: 'now', key: 'today', source: null});
    tl.sort((a, b) => a.date.localeCompare(b.date) || (a.kind === 'now' ? 1 : -1));

    // other names people use: acronyms and route numbers (NE-08 = NE-8), and names that aren't the display name reworded
    const nk = (x) => normKey(x).replace(/\b0+(\d)/g, '$1').replace(/\b(expressway|exp|greenfield|corridor)\b/g, '').replace(/\s+/g, ' ').trim();
    const nameKey = nk(card.name);
    const aliasSeen = new Set([nameKey, ...(card.parent ? [nk(card.parent.name)] : [])]);
    const aliases = [];
    for (const a of card.aliases ?? []) {
      const k = nk(a);
      if (!k || aliasSeen.has(k) || nameKey.includes(k) || k.includes(nameKey)) continue;
      aliasSeen.add(k);
      aliases.push(a);
    }
    const v = {
      id: card.id,
      slug: corridorSlug(card.id),
      name: card.name,
      kind: card.kind,
      kind_label: X.labelMsg(card.kind_label, 'corridor.kind.' + card.kind, card.kind_label_i18n),
      aliases: aliases.slice(0, 5),
      programme: card.programme ?? null,
      upc: card.upc_code ?? null,
      nh: card.nh ?? [],
      states: card.states ?? [],
      parent: card.parent ? {slug: corridorSlug(card.parent.id), name: card.parent.name} : null,
      children: (card.children ?? []).map((c) => ({slug: corridorSlug(c.id), name: c.name, packages: c.packages, rollup: minById.get(c.id) ? rollupParts(minById.get(c.id)) : null})),
      rollup: appRollup(pkgs, ru),
      length_km: card.length_km ?? null,
      // contract 2.35: MoRTH's listed length and status for the corridor (Lok Sabha Q.3258), beside the package sum
      official_length: card.official_length ?? null,
      length_overlap: !!ru.length_overlap,
      cost: card.cost ? {...card.cost, packages_of: ru.works_packages ?? null} : null,
      // the backend's range spans its works packages; when one of them is a maintenance, safety or other contract
      // (contract 2.22), the range is the construction packages' own (scheduledRange)
      ...scheduledRange(card, pkgs),
      groups,
      package_count: pkgs.length,
      off_map: offMap,
      map: {type: 'FeatureCollection', features},
      bbox: bbox ? bbox.map((x) => Math.round(x * 1e4) / 1e4) : card.bbox ?? null,
      approx_label: card.geometry_approx_label ?? null,
      picture: pictureOf(card, dir),
      timeline: tl,
      story: pr.story,
      recon: pr.recon,
      events: pr.events,
      costs: pr.costs,
      tenders: pr.tenders,
      // "where it stands" (2.16): the works packages' steps counted ("24 of 28 packages"); null on older exports
      milestones: msView(card.milestones),
      roster: rosterView(card.package_roster),
      source: card.source ?? null,
      as_of: X.AS_OF,
      search: row.search ?? '',
    };
    out.push(v);
  }
  const bySlug = new Map(out.map((c) => [c.slug, c]));
  for (const c of out) for (const ch of c.children) if (bySlug.has(ch.slug)) ch.rollup = bySlug.get(ch.slug).rollup.parts;
  return out;
}
// the rollup counts the works packages by their status on this site (NHAI's, unless a verified event is newer: see
// deriveLead in prepare-data.mjs), so the corridor's top line agrees with its package rows
const APP_TO_ROLLUP = {completed: 'completed', open_pending: 'open_to_traffic', uc_late: 'under_construction', uc_on_time: 'under_construction', work_done: 'work_done', awarded: 'awarded_not_started', approved: 'approved_not_awarded', terminated: 'terminated', unknown: 'not_published'};
/** {scheduled_first, scheduled_last}: the backend's, or, when a works package is not a construction contract, the
 *  first and last scheduled dates of the construction packages */
function scheduledRange(card, pkgs) {
  const set = {scheduled_first: card.scheduled_first ?? null, scheduled_last: card.scheduled_last ?? null};
  if (!pkgs.some((p) => p.role === 'works' && !isWorksPkg(p))) return set;
  const d = pkgs.filter(isWorksPkg).map((p) => p.sched).filter(Boolean).sort();
  return d.length ? {scheduled_first: d[0], scheduled_last: d[d.length - 1]} : set;
}
/** the packages that build the road: works packages that are construction contracts (contract 2.22) */
export const isWorksPkg = (p) => p.role === 'works' && (!p.wc || p.wc === 'construction');
function appRollup(pkgs, ru) {
  const works = pkgs.filter(isWorksPkg);
  if (!works.length) return {parts: rollupParts({by_status: ru.by_status, late: ru.late}), other: ru.other_packages ?? 0, works: ru.works_packages ?? 0, all_complete: !!ru.all_complete, late: ru.late ?? 0, text: ru.text ?? null};
  const by = {};
  for (const p of works) {
    const k = p.lead?.kind === 'reawarded' ? 're_awarded' : APP_TO_ROLLUP[p.status] ?? 'not_published';
    by[k] = (by[k] ?? 0) + 1;
  }
  const late = works.filter((p) => p.status === 'uc_late').length;
  return {parts: rollupParts({by_status: by, late}), other: pkgs.length - works.length, works: works.length, all_complete: works.every((p) => p.status === 'completed'), late, text: null, by_status: by};
}
export function rollupParts(r) {
  const bs = r.by_status ?? {};
  return ROLLUP_ORDER.filter((k) => bs[k]).map((k) => ({k, n: bs[k], late: k === 'under_construction' ? r.late ?? 0 : undefined}));
}

// ---------------------------------------------------------------- metro
// Line colours: the official colour when the line's name gives it ("Purple Line", "Line 1 (Yellow)"); otherwise neutral.
const METRO_COLOURS = {
  red: '#d6332e', blue: '#2f6fc0', yellow: '#d9a400', green: '#2e9a4a', violet: '#7d3fb8', purple: '#86379d', pink: '#e0558f',
  magenta: '#b8317b', orange: '#e57d25', grey: '#8a8a8a', gray: '#8a8a8a', aqua: '#1aa2bf', brown: '#8b5a2b', gold: '#b8902a', golden: '#b8902a', silver: '#9a9ea3',
};
export function metroColour(name) {
  const m = /\b(red|blue|yellow|green|violet|purple|pink|magenta|orange|grey|gray|aqua|brown|golden|gold|silver)\s+line\b/i.exec(name) ?? /\((red|blue|yellow|green|violet|purple|pink|magenta|orange|grey|gray|aqua|brown|golden|gold|silver)\)/i.exec(name);
  return m ? {hex: METRO_COLOURS[m[1].toLowerCase()], word: m[1].toLowerCase()} : null;
}
/** a plain text field: a string, or {key, params, text} */
const txt = (x) => (typeof x === 'string' ? x : typeof x?.text === 'string' ? x.text : null);
const mSrc = (s) => (s ? {kind: s.source ?? null, tier: s.tier ?? null, url: s.url ?? null, title: s.title ?? null, date: s.date ?? s.as_of ?? null, as_of: s.as_of ?? null, quote: s.quote ?? null} : null);
/** "Where it stands" (milestones.py build(), docs/milestones.md): the steps as exported, quotes capped; null when absent */
const MS_STATES = new Set(['done', 'partial', 'not_yet', 'unknown']);
const msItem = (x) => ({tender_id: x.tender_id ?? null, title: String(x.title ?? x.what ?? ''), published_at: x.published_at ?? null, closing_at: x.closing_at ?? null, status: x.status ?? null, value_cr: x.value_cr ?? null, org: x.org ?? null, contractor: x.contractor ?? null, date: x.date ?? null, url: x.url ?? null});
/**
 * The contract package roster (contract 2.24, package_roster.py; 2.25: the other corridors, list_rosters.py; absent on older exports and other roads): the
 * packages published sources list, split into those with no record here (`missing`, with their sourced facts) and those
 * with one (`found`, a link). Nothing else reads it: no count, roll-up, status or map layer. 2.24: totals with the
 * source's own breakdown, lists that name the packages one by one, what a builder says is done, agreement and start dates.
 */
const ROSTER_NOTE = new Set(['exchange_filing', 'contractor_filing', 'rating']); // not government: named on the page
export function rosterView(r) {
  if (!r || !Array.isArray(r.packages) || !r.packages.length) return null;
  const src = (s) => ({label: s.publisher, url: s.url ?? null, title: s.title ?? null, date: s.date ?? null});
  const sources = (e) => {
    const seen = new Set();
    return (e.sources ?? []).filter((s) => s.url && !seen.has(s.url) && seen.add(s.url)).map(src);
  };
  const base = (e) => ({
    label: e.label, place: e.place ?? null, km: e.km ?? [], len: e.length_km ?? null, src: sources(e), news: (e.sources ?? []).length > 0 && e.sources.every((s) => s.news), kinds: [...new Set((e.sources ?? []).map((s) => s.kind))].filter((k) => ROSTER_NOTE.has(k)),
    builder: e.contractor && !nameWithheld(e.contractor) ? companyName(e.contractor) : null,
    awarded: e.awarded ?? null,
    cost_cr: e.value_cr ?? null,
    agreement: e.agreement ?? null,
    started: e.started ?? null,
    parts: (e.parts ?? []).map((x) => ({label: x.label, place: x.place, km: x.km})),
  });
  return {
    listed: r.packages.length,
    totals: (r.totals ?? []).map((t) => ({n: t.count, whole: t.scope !== 'part', quote: t.quote, more: (t.also ?? []).filter((a) => a.show).map((a) => a.quote), src: sources({sources: [t, ...(t.also ?? [])]}), parts: t.parts ?? [], table: !!t.table, not_in: t.not_in ?? [], unexplained: !!t.unexplained})),
    differ: !!r.totals_differ,
    no_total: !!r.no_total,
    missing: r.packages
      .filter((e) => e.state !== 'record')
      .map((e) => ({
        ...base(e),
        state: e.state,
        why: e.why ?? null,
        listed: e.listed ?? null,
        listed_on: e.listed_on ?? null,
        listed_by: e.listed_by ?? null,
        tender: e.tender ?? null,
      })),
    found: r.packages.filter((e) => e.state === 'record').map((e) => ({...base(e), id: e.record, page: true})),
  };
}

export function msView(m) {
  if (!m || !Array.isArray(m.steps) || !m.steps.length) return null;
  return {
    model: m.model ?? 1,
    mode: m.mode ?? 'rail',
    next: m.next ?? null,
    badge: m.badge ?? null,
    reached: m.reached ?? null,
    counts: m.counts ?? {},
    steps: m.steps.map((s) => ({
      key: s.key,
      label: bm(s.label ?? s.key, s.label_i18n),
      state: MS_STATES.has(s.state) ? s.state : 'unknown',
      state_label: s.state_label ?? null,
      date: s.date ?? null,
      date_kind: s.date_kind ?? null,
      figure: typeof s.figure === 'number' ? s.figure : null,
      unit: s.unit ?? null,
      figure_text: bm(s.figure_text, s.figure_text_i18n),
      note: bm(s.note, s.note_i18n),
      source: s.source ?? null,
      source_label: bm(s.source_label, s.source_label_i18n),
      url: s.url ?? null,
      quote: s.quote ? String(s.quote).slice(0, 420) : null,
      quote_verified: s.quote_verified ?? null,
      tier: s.tier ?? null,
      basis: s.basis === 'implied' || s.basis === 'source' ? s.basis : 'none',
      implied_by: s.implied_by ?? null,
      items: Array.isArray(s.items) ? s.items.map(msItem) : null,
      count: typeof s.count === 'number' ? s.count : null,
    })),
  };
}
/** a contract award from a metro corporation's awarded-tenders page (contract 2.9) */
const mAward = (a) => ({id: a.id, date: a.date ?? null, date_kind: a.date_kind ?? null, contractor: companyName(a.contractor) ?? (nameWithheld(a.contractor) ? WITHHELD : ''), what: a.what ?? '', value_inr: a.value_inr ?? null, incl_gst: a.incl_gst ?? null, basis: a.value_basis ?? null, line: a.line ?? null, scope: a.scope, src: mSrc(a.source)});

/** how a package is listed: newest award first, then the undated ones (official, filing, specialist), then the tenders */
const PK_TIER = ['official', 'filing', 'specialist'];
const PK_STATUS = ['awarded', 'tendered', 'tender_closed'];
const pkTier = (s) => (PK_TIER.includes(s?.tier) ? s.tier : 'official');
/** the tender pages' id of a stored tender (tender_export.py tender_slug) */
const pkTender = (id) => (id ? (id.includes(':') ? id : 'cppp:' + id).toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-+|-+$/g, '') : null);
const pkFirm = (c) => ({contractor: companyName(c), withheld: nameWithheld(c)});
/**
 * A contract package of a metro line (metro/packages.json, card metro.packages; contract 2.13, `also` and the tiers
 * from 2.28). Only listed: no status, count, date or map of the line reads it.
 */
const mPackage = (p) => ({
  id: p.id,
  code: p.code ?? null,
  kind: bm(p.kind_label, p.kind_label_i18n),
  status: p.status,
  status_label: bm(p.status_label, p.status_label_i18n),
  title: p.title ?? '',
  ...pkFirm(p.contractor),
  date: p.award_date ?? null,
  date_kind: p.award_date_kind ?? null,
  value_inr: p.value_inr ?? null,
  value_kind: p.value_kind ?? null,
  incl_gst: p.incl_gst ?? null,
  // a value the source states but that is not one rupee figure (rupees plus euro), in the source's own words
  value_text: p.value_inr == null && /^INR\s/i.test(p.value_note ?? '') ? p.value_note : null,
  closing: p.closing_at ?? null,
  tender: pkTender(p.tender_id),
  tier: pkTier(p.source),
  src: mSrc(p.source),
  also: (p.also ?? []).map((a) => ({...pkFirm(a.contractor), value_inr: typeof a.value_cr === 'number' ? Math.round(a.value_cr * 1e7) : null, tier: pkTier(a.source), src: mSrc(a.source)})),
});
/** the order of a line's packages; the list folds after the first few */
const pkOrder = (a, b) =>
  PK_STATUS.indexOf(a.status) - PK_STATUS.indexOf(b.status) ||
  (b.date ?? '').localeCompare(a.date ?? '') ||
  PK_TIER.indexOf(a.tier) - PK_TIER.indexOf(b.tier) ||
  a.title.localeCompare(b.title);

export function buildMetro(X, {dir, tendersFor}) {
  const ixPath = join(dir, 'metro/index.json');
  if (!existsSync(ixPath)) return null;
  const ix = X.readJson(ixPath);
  const min = X.readJson(join(dir, ix.files?.lines_min ?? 'metro/lines.min.json'));
  const lines = [];
  const byId = new Map(min.rows.map((r) => [r.id, r]));
  const awFile = join(dir, ix.files?.awards ?? 'metro/awards.json');
  // a metro corporation's awards by id, newest first (metro/awards.json)
  const awardRows = new Map((existsSync(awFile) ? X.readJson(awFile).rows ?? [] : []).map((a) => [a.id, a]));
  for (const r of min.rows) {
    const f = join(dir, 'metro/lines', r.id + '.json');
    if (!existsSync(f)) continue;
    const c = X.readJson(f);
    const m = c.metro ?? {};
    const col = metroColour(c.name);
    const st = c.status ?? {};
    const pl = c.plain ?? {};
    // a contract shows once: an award that is one of the line's packages is in the packages list only, also in the
    // "more contracts" count of its project / network
    const packages = (m.packages ?? []).map(mPackage).sort(pkOrder);
    const packed = new Set((m.packages ?? []).map((p) => p.award_id).filter(Boolean));
    const projectKeys = new Set((m.projects ?? []).map((p) => p.key));
    const wider = m.awards_wider ? {...m.awards_wider} : null;
    for (const id of wider ? packed : []) {
      const a = awardRows.get(id);
      if (a?.scope === 'project' && projectKeys.has(a.project)) wider.project = Math.max(0, wider.project - 1);
      else if (a?.scope === 'system' && a.system === m.system) wider.system = Math.max(0, wider.system - 1);
    }
    lines.push({
      id: c.id,
      name: c.name,
      short: c.name.replace(/^.*?(Metro|Namo Bharat|RRTS)\s+/i, '').trim() || c.name,
      kind: m.kind ?? r.agency,
      cat: isFastMetro(r) ? 'fast' : 'metro',
      city: r.city,
      city_slug: citySlug(r.city),
      state: r.state,
      system: m.system_name ?? r.system,
      corp: pl.who?.corp ?? r.corp,
      corp_long: pl.who?.corp_long ?? null,
      colour: col?.hex ?? null,
      colour_word: col?.word ?? null,
      status: {
        key: st.key,
        label: X.labelMsg(st.label, 'metro.status.' + st.key, st.label_i18n),
        long: X.labelMsg(st.label_long ?? st.label, 'metro.status.' + st.key, st.label_long ? st.label_long_i18n : st.label_i18n),
        late: !!st.late,
        late_days: st.late_by_days ?? null,
        late_text: bm(st.late_text, st.late_text_i18n),
        // "Late by 11 months (333 days)", the first part of late_text: its own structure, never cut from the English
        late_by: st.late && st.late_by_days ? X.lateBy(st.late_by_days, st.late_text_i18n) : null,
        caveat: X.labelMsg(st.late_caveat, 'metro.late.caveat', st.late_caveat_i18n),
        past: !!st.target_passed && !st.late,
        src: mSrc(st.source),
      },
      what: [bm(pl.what), bm(pl.what?.type, pl.what?.type_i18n)].filter(Boolean),
      what_src: mSrc(pl.what?.source),
      where: bm(pl.where),
      who: bm(pl.who),
      who_lines: (pl.who?.lines ?? []).map((l) => ({msg: bm(l), src: mSrc(l.source)})).filter((l) => l.msg),
      funding: pl.who?.funding?.lenders ?? [],
      cost: pl.cost
        ? {
            msg: bm(pl.cost) ?? {text: ''},
            cost_cr: pl.cost.cost_cr ?? null,
            scope: pl.cost.scope ?? null,
            // the project a shared figure belongs to ("Bangalore Metro Rail Project Phase 2"), so the page can name it
            project_name: pl.cost.scope === 'project' || pl.cost.scope === 'part' ? pl.cost.params?.project ?? null : null,
            src: mSrc(pl.cost.source),
            // the headline is the latest figure; revision (when the figure changed) holds the first one
            revision: pl.cost.revision ? {msg: bm(pl.cost.revision) ?? {text: ''}, cost_cr: pl.cost.revision.cost_cr, pct: pl.cost.revision.pct, src: mSrc(pl.cost.revision.source)} : null,
            lineage: (pl.cost.lineage ?? []).map((x) => ({cost_cr: x.cost_cr, kind: x.kind, basis: bm(x.basis_text, x.basis_text_i18n), as_of: x.as_of ?? null, src: mSrc(x.source), vs_first: x.vs_first ?? null, repeated: (x.repeated_in ?? []).length})),
          }
        : null,
      when: (pl.when?.lines ?? []).map((l) => ({msg: bm(l), src: mSrc(l.source)})).filter((l) => l.msg),
      facts: {length_km: c.facts?.length_km ?? null, stations: c.facts?.stations ?? null, open_km: c.facts?.open_basis === 'osm' ? null : c.facts?.open_km ?? null, open_tier: c.facts?.open_tier ?? null, termini: c.facts?.termini ?? [], progress_pct: c.facts?.progress_pct ?? null, progress_as_of: c.facts?.progress_as_of ?? null, progress_part: c.facts?.progress_part ?? null, target: c.facts?.target ?? null, target_project: c.facts?.target_scope === 'project' ? c.facts?.target_project ?? null : null, construction: c.facts?.construction_type ?? null, sanctioned: c.facts?.sanctioned ?? []},
      sections: (m.sections ?? []).map((s) => ({date: s.date ?? null, fy: s.fy ?? null, from: s.from ?? null, to: s.to ?? null, km: s.km ?? null, src: mSrc(s.source)})),
      targets: (m.target_history ?? []).map((x) => ({date: x.date, text: x.text ?? null, basis: x.basis ?? null, stated_on: x.stated_on ?? null, moved: x.moved_by_days ?? null, src: mSrc(x.source), repeated: (x.repeated_in ?? []).length})),
      stations: (m.stations ?? []).map((s) => ({name: s.name, status: s.status})),
      route: {status: m.route?.status ?? r.route ?? 'none', label: m.route?.label ?? null, km: m.route?.length_km ?? null, corridor: corridorParts(m.route?.corridor)},
      unverified: (m.unverified ?? []).map((u) => ({field: u.field, value: typeof u.value === 'object' ? JSON.stringify(u.value) : String(u.value), note: bm(u.note, u.note_i18n), kind: u.source?.source ?? u.source ?? null, url: u.source?.url ?? null})),
      dq: c.data_quality?.flagged ? {headline: bm(c.data_quality.headline, c.data_quality.headline_i18n), flags: (c.data_quality.flags ?? []).map((x) => bm(x)).filter(Boolean)} : null,
      sources: (c.source?.sources ?? []).map((s) => ({kind: s.source, tier: s.tier, url: s.url, title: s.title, date: s.date})),
      events: (c.events ?? []).map((e) => ({date: e.date, type: e.event_type, title: bm(plainTitle(e.title), e.title_i18n) ?? {text: ''}, kind: e.source, url: e.source_url ?? null, date_kind: e.date_kind})),
      geometry: simpleGeom(c.geometry, X.simplify, 0.0002, 500),
      stations_geo: (m.stations ?? []).filter((s) => typeof s.lon === 'number').map((s) => [Math.round(s.lon * 1e4) / 1e4, Math.round(s.lat * 1e4) / 1e4, s.name, s.status === 'open' ? 1 : 0]),
      bbox: Array.isArray(r.bbox) && r.bbox.length === 4 ? r.bbox : null,
      parent: m.parent && byId.get(m.parent) ? {id: m.parent, name: byId.get(m.parent).name} : null,
      children: min.rows.filter((x) => x.parent === c.id).map((x) => ({id: x.id, name: x.name})),
      tenders: tendersFor.get(c.id) ?? [],
      awards: (m.awards ?? []).filter((a) => !packed.has(a.id)).map(mAward),
      awards_wider: wider,
      packages,
      milestones: msView(c.milestones),
      // contract 2.46: the linked work of the Railway Board's Pink Book (figures, its zone's PDF and page, the credit)
      pink_book: c.pink_book ? {year: c.pink_book.year, zone: c.pink_book.zone, zone_name: c.pink_book.zone_name ?? null, item: c.pink_book.item, title: c.pink_book.title ?? null, plan_head: c.pink_book.plan_head ?? null, plan_head_no: c.pink_book.plan_head_no ?? null, stage: c.pink_book.stage ?? null, pending: !!c.pink_book.pending_approval, sanctioned_cr: c.pink_book.sanctioned_cr ?? null, spent_cr: c.pink_book.spent_cr ?? null, spent_upto: c.pink_book.spent_upto, outlay_prev_cr: c.pink_book.outlay_prev_cr ?? null, outlay_prev_year: c.pink_book.outlay_prev_year, outlay_cr: c.pink_book.outlay_cr ?? null, outlay_year: c.pink_book.outlay_year, lines: (c.pink_book.lines ?? []).map((l) => ({alloc: l.alloc ?? null, sanctioned_cr: l.sanctioned_cr ?? null, spent_cr: l.spent_cr ?? null, outlay_cr: l.outlay_cr ?? null})), url: c.pink_book.url, page: c.pink_book.page ?? null, published: c.pink_book.published ?? null, credit: c.pink_book.credit, source_page: c.pink_book.source_page ?? null} : null,
      as_of: ix.today,
      row: r,
    });
  }
  // a line with no mapped route is framed on its city (the union of its city's lines)
  const cityBox = new Map();
  for (const l of lines) if (l.bbox) {
    const b = cityBox.get(l.city);
    cityBox.set(l.city, b ? [Math.min(b[0], l.bbox[0]), Math.min(b[1], l.bbox[1]), Math.max(b[2], l.bbox[2]), Math.max(b[3], l.bbox[3])] : l.bbox);
  }
  for (const l of lines) if (!l.bbox || l.route.status === 'none') l.bbox = cityBox.get(l.city) ?? l.bbox;
  // cities
  const cities = (ix.cities ?? []).map((ct) => ({
    city: ct.city,
    slug: citySlug(ct.city),
    state: ct.state,
    lines: ct.lines,
    by_status: ct.by_status,
    late: ct.late,
    open_km: ct.open_km,
    // 2.33: the part of open_km measured on OpenStreetMap (fully open lines with no sourced length): said "about"
    open_km_approx: ct.open_km_approx ?? 0,
    ids: lines.filter((l) => l.city === ct.city).map((l) => l.id),
    systems: [...new Set(lines.filter((l) => l.city === ct.city).map((l) => l.system))],
  }));
  // contract awards per city (metro/awards.json, newest first): the city page lists them, folded after the latest few
  const cityAwards = {};
  for (const a of awardRows.values()) {
    const c = (cityAwards[citySlug(a.city)] ??= {count: 0, with_value: 0, corps: [], rows: []});
    c.rows.push(mAward(a));
    c.count += 1;
    if (a.value_inr) c.with_value += 1;
    if (a.corp && !c.corps.includes(a.corp)) c.corps.push(a.corp);
  }
  const ucOrPartly = min.rows.filter((r) => r.status === 'under_construction' || r.status === 'partly_open');
  const summary = {
    as_of: ix.today,
    lines: min.rows.length,
    cities: cities.length,
    by_status: ix.totals?.by_status ?? {},
    building: ucOrPartly.length,
    building_late: ucOrPartly.filter((r) => (r.late_by_days ?? 0) > 0).length,
    late_all: ix.late?.count ?? null,
    late_median: ix.late?.median_days ?? null,
    caveat: ix.late?.caveat ?? null,
    drawn: min.rows.filter((r) => r.route && r.route !== 'none').length,
    not_drawn: min.rows.filter((r) => !r.route || r.route === 'none').length,
    attribution: ix.geometry?.attribution ?? '© OpenStreetMap contributors',
    licence: ix.geometry?.licence ?? 'ODbL-1.0',
    statuses: ix.statuses ?? [],
  };
  // d/metro.json: line geometry for the home layer (colour, status, approximate) and stations (shown when zoomed in).
  // Fast trains (Namo Bharat RRTS) go to the fast layer instead (d/fast.json, written with the rail ones).
  const layer = {lines: [], stations: []};
  const fast = {lines: [], stations: []};
  for (const l of lines) {
    if (!l.geometry || l.route.status === 'none') continue;
    const parts = q4(geomParts(simpleGeom(l.geometry, X.simplify, 0.0004, 220)));
    // a drawn corridor counts as approximate here while any part of it is our estimate (the line page tells them apart)
    const approx = l.route.status === 'approximate' || (l.route.status === 'corridor' && (l.route.corridor?.estimate?.length || l.route.corridor?.osm?.length)) ? 1 : 0;
    if (l.cat === 'fast') fast.lines.push([l.id, l.name, 'metro', l.status.key, approx, l.status.late ? 1 : 0, parts]);
    else layer.lines.push([l.id, l.short, l.city, l.status.key, l.colour ?? '', approx, l.status.late ? 1 : 0, parts]);
  }
  const fastIds = new Set(lines.filter((l) => l.cat === 'fast').map((l) => l.id));
  const colourOf = new Map(lines.map((l) => [l.id, l.colour ?? '']));
  // stations name the lines they serve (hover / tap shows them): indices into layer.lines, or names for fast trains
  const layerIdx = new Map(layer.lines.map((l, i) => [l[0], i]));
  const nameOf = new Map(lines.map((l) => [l.id, l.short]));
  const stPath = join(dir, ix.files?.geo?.stations?.path ?? 'geo/metro-stations.geojson');
  if (existsSync(stPath))
    for (const f of X.readJson(stPath).features ?? []) {
      const [x, y] = f.geometry?.coordinates ?? [];
      if (typeof x !== 'number') continue;
      const ls = f.properties?.lines ?? [];
      const onlyFast = f.properties?.cat ? f.properties.cat === 'fast' : ls.length > 0 && ls.every((id) => fastIds.has(id));
      if (onlyFast) fast.stations.push([Math.round(x * 1e4), Math.round(y * 1e4), f.properties?.name ?? '', f.properties?.status === 'open' ? 1 : 0, ls.map((id) => nameOf.get(id)).filter(Boolean).join('|')]);
      else layer.stations.push([Math.round(x * 1e4), Math.round(y * 1e4), f.properties?.name ?? '', colourOf.get(ls[0]) ?? '', f.properties?.status === 'open' ? 1 : 0, ls.map((id) => layerIdx.get(id)).filter((i) => i !== undefined)]);
    }
  return {lines, cities, summary, layer, fast, cityAwards};
}

// ---------------------------------------------------------------- rail
const RAIL_CODE = {under_construction: 0, partly_commissioned: 1, sanctioned: 2, sanctioned_not_started: 2, commissioned: 3, not_published: 4};
export function buildRail(X, {dir, tendersFor}) {
  const ixPath = join(dir, 'rail/index.json');
  if (!existsSync(ixPath)) return null;
  const ix = X.readJson(ixPath);
  const min = X.readJson(join(dir, ix.files?.projects_min ?? 'rail/projects.min.json'));
  const views = [];
  for (const r of min.rows) {
    const f = join(dir, 'rail/projects', r.id + '.json');
    if (!existsSync(f)) continue;
    const c = X.readJson(f);
    const st = c.status ?? {};
    const pl = c.plain ?? {};
    const combinedLine = (pl.cost?.lines ?? []).find((l) => l.key === 'rail.cost.combined');
    const combinedRow = (c.cost_lineage ?? []).find((x) => x.combined);
    // cost lineage: repeated figures from the same kind of source collapse into one row ("repeated in 12 answers")
    const lineage = [];
    for (const x of c.cost_lineage ?? []) {
      const last = lineage[lineage.length - 1];
      if (last && last.cost_cr === x.cost_cr && last.source === x.source && last.combined === !!x.combined) {
        last.repeated++;
        last.last = x.as_of ?? last.last;
        continue;
      }
      lineage.push({kind: x.kind, cost_cr: x.cost_cr, basis: x.basis ?? null, as_of: x.as_of ?? null, last: x.as_of ?? null, source: x.source, label: x.source_label ?? x.source, url: x.source_url ?? null, quote: x.evidence ?? null, header: x.header ?? null, combined: !!x.combined, scope_note: x.scope_note ?? null, verified: x.quote_verified ?? null, repeated: 0});
    }
    views.push({
      id: c.id,
      name: c.name,
      agency: c.agency,
      agency_label: c.agency_label ?? null,
      kind: c.facts?.kind ?? r.kind,
      kind_label: X.labelMsg(c.facts?.kind_label, 'rail.kind.' + (c.facts?.kind ?? r.kind), c.facts?.kind_label_i18n),
      cat: isFastRail({cat: r.cat, agency: c.agency ?? r.agency, kind: c.facts?.kind ?? r.kind}) ? 'fast' : 'rail',
      zone: c.plain?.who?.zone ?? r.zone ?? null,
      status: {
        key: st.key,
        label: X.labelMsg(st.label, 'rail.status.' + st.key, st.label_i18n),
        long: X.labelMsg(st.label_long ?? st.label, st.label_long ? 'rail.status.' + st.key + '.long' : 'rail.status.' + st.key, st.label_long ? st.label_long_i18n : st.label_i18n),
        story: bm(st.story),
        as_of: st.as_of ?? null,
        url: st.source_url ?? null,
      },
      // late_by: "Late by 1 year and 5 months (517 days)", the first part of the late text, as its own sentence
      late: st.late && st.late_by_days ? {days: st.late_by_days, msg: bm(st.late_text, st.late_text_i18n), late_by: X.lateBy(st.late_by_days, st.late_text_i18n), caveat: bm(st.late_caveat, st.late_caveat_i18n)} : null,
      late_text: bm(st.late_text, st.late_text_i18n),
      what: bm(pl.what),
      // no place published and none worked out from a mapped route: no "Where" line at all (never "not published"
      // above a map)
      where: pl.where?.key === 'where.unknown' ? null : bm(pl.where),
      where_note: bm(pl.where?.note, pl.where?.note_i18n),
      states: pl.where?.states ?? r.states ?? [],
      districts: pl.where?.districts ?? r.districts ?? [],
      who: (pl.who?.lines ?? []).map((l) => bm(l)).filter(Boolean),
      cost: {
        lines: (pl.cost?.lines ?? []).filter((l) => l.key !== 'rail.cost.combined' && txt(l)).map((l) => ({key: l.key, msg: bm(l)})),
        cost_cr: pl.cost?.cost_cr ?? null,
        sanctioned_cr: pl.cost?.sanctioned_cr ?? null,
        latest_cr: pl.cost?.latest_cr ?? null,
        revision: pl.cost?.revision ? {...pl.cost.revision, note: bm(pl.cost.revision.note, pl.cost.revision.note_i18n)} : null,
        combined: combinedRow ? {cost_cr: combinedRow.cost_cr, n: combinedLine?.params?.n ?? null, date: combinedRow.as_of ?? null, label: combinedRow.source_label ?? null, url: combinedRow.source_url ?? null, quote: combinedRow.evidence ?? null} : null,
      },
      when: (pl.when?.lines ?? []).map((l) => bm(l)).filter(Boolean),
      facts: {length_km: c.facts?.length_km ?? r.length_km ?? null, target: c.facts?.target_completion ?? null, expected: c.facts?.expected_opening?.date ? {date: c.facts.expected_opening.date, url: c.facts.expected_opening.url ?? null, label: c.facts.expected_opening.source_label ?? null, as_of: c.facts.expected_opening.as_of ?? null, quote: c.facts.expected_opening.quote ?? null} : null, sanction_date: c.facts?.sanction_date ?? null, sanction_fy: c.facts?.sanction_fy ?? null, commissioned_km: c.facts?.commissioned_km ?? null, progress_pct: c.facts?.progress_pct ?? null, executing: c.facts?.executing_agency ?? null, approving: c.facts?.approving_body ?? null},
      sections: (c.facts?.sections ?? []).map((s) => ({name: s.name, km: s.km ?? null, status: s.status ?? null, raw: s.status_raw ?? null, as_of: s.as_of ?? null, url: s.url ?? null})),
      progress: Object.entries(c.facts?.progress_items ?? {}).map(([k, v]) => ({item: k, km: v.km ?? null, as_of: v.as_of ?? null, url: v.url ?? null, quote: v.quote ?? null})),
      lineage,
      dq: c.data_quality?.flagged ? {headline: bm(c.data_quality.headline, c.data_quality.headline_i18n), flags: (c.data_quality.flags ?? []).map((x) => ({flag: x.flag, msg: bm(x) ?? {text: ''}}))} : null,
      sources: (c.sources ?? []).map((s) => ({label: bm(s.label, s.label_i18n) ?? {text: ''}, kind: s.kind, url: s.url, title: s.title ?? null, date: s.date ?? null, facts: (s.facts ?? []).filter((x) => !x.unverified).slice(0, 8).map((x) => ({field: x.field, quote: x.quote ?? null, ok: x.quote_verified !== false}))})),
      geometry_info: c.geometry_info ? {approximate: c.geometry_info.approximate ?? null, method: c.geometry_info.method ?? null, text: bm(c.geometry_info.text, c.geometry_info.text_i18n), note: bm(c.geometry_info.note, c.geometry_info.note_i18n), stations: (c.geometry_info.stations ?? []).map((s) => s.name), attribution: bm(c.geometry_info.attribution, c.geometry_info.attribution_i18n)} : null,
      picture: pictureOf(c, dir),
      geometry: simpleGeom(c.geometry, X.simplify, 0.0003, 500),
      bbox: Array.isArray(r.bbox) && r.bbox.length === 4 ? r.bbox : null,
      events: (c.events ?? []).map((e) => ({date: e.date, type: e.event_type, title: bm(plainTitle(e.title), e.title_i18n) ?? {text: ''}, label: e.source_label ?? e.source, url: e.source_url ?? null, date_kind: e.date_kind})).sort((a, b) => String(a.date).localeCompare(String(b.date))),
      tenders: tendersFor.get(c.id) ?? [],
      milestones: msView(c.milestones),
      // contract 2.46: the linked work of the Railway Board's Pink Book (figures, its zone's PDF and page, the credit)
      pink_book: c.pink_book ? {year: c.pink_book.year, zone: c.pink_book.zone, zone_name: c.pink_book.zone_name ?? null, item: c.pink_book.item, title: c.pink_book.title ?? null, plan_head: c.pink_book.plan_head ?? null, plan_head_no: c.pink_book.plan_head_no ?? null, stage: c.pink_book.stage ?? null, pending: !!c.pink_book.pending_approval, sanctioned_cr: c.pink_book.sanctioned_cr ?? null, spent_cr: c.pink_book.spent_cr ?? null, spent_upto: c.pink_book.spent_upto, outlay_prev_cr: c.pink_book.outlay_prev_cr ?? null, outlay_prev_year: c.pink_book.outlay_prev_year, outlay_cr: c.pink_book.outlay_cr ?? null, outlay_year: c.pink_book.outlay_year, lines: (c.pink_book.lines ?? []).map((l) => ({alloc: l.alloc ?? null, sanctioned_cr: l.sanctioned_cr ?? null, spent_cr: l.spent_cr ?? null, outlay_cr: l.outlay_cr ?? null})), url: c.pink_book.url, page: c.pink_book.page ?? null, published: c.pink_book.published ?? null, credit: c.pink_book.credit, source_page: c.pink_book.source_page ?? null} : null,
      as_of: ix.today,
      row: r,
    });
  }
  const statusN = ix.totals?.by_status ?? {};
  const summary = {
    as_of: ix.today,
    projects: views.length,
    by_status: statusN,
    by_kind: ix.totals?.by_kind ?? {},
    late: ix.late?.count ?? 0,
    late_median: ix.late?.median_days ?? null,
    with_target: ix.late?.with_target ?? 0,
    geometry: ix.geometry ?? {},
    costs: ix.costs ?? {},
    attribution: ix.attribution ?? [],
    statuses: ix.statuses ?? [],
    kinds: ix.kinds ?? [],
    states: (ix.states ?? []).map((s) => ({name: s.name, slug: s.slug, projects: s.projects, late: s.late, by_status: s.by_status})),
    sources: (ix.sources ?? []).map((s) => ({key: s.key, label: s.label, status: s.status, note: s.note, documents: s.documents})),
  };
  // d/rail.json: [id, status code, late, approximate, quantized parts]; fast trains (HSR, semi-high-speed) go to the
  // fast layer instead (d/fast.json: [id, name, 'rail', status key, approximate, late, parts at 1e4])
  const layer = {ids: [], n: [], s: [], l: [], a: [], g: []};
  const fast = {lines: [], stations: []};
  const nameOf = new Map(views.map((v) => [v.id, v.name]));
  const geoPath = join(dir, ix.files?.geo?.path ?? 'geo/rail.geojson');
  if (existsSync(geoPath))
    for (const f of X.readJson(geoPath).features ?? []) {
      const g = simpleGeom(f.geometry, X.simplify, 0.002, 160);
      if (!g) continue;
      if (isFastRail(f.properties)) {
        fast.lines.push([f.properties.id, nameOf.get(f.properties.id) ?? f.properties.name ?? '', 'rail', f.properties.status ?? 'not_published', f.properties.approximate ? 1 : 0, f.properties.late ? 1 : 0, q4(geomParts(g))]);
        continue;
      }
      layer.ids.push(f.properties.id);
      layer.n.push(nameOf.get(f.properties.id) ?? f.properties.name ?? '');
      layer.s.push(RAIL_CODE[f.properties.status] ?? 4);
      layer.l.push(f.properties.late ? 1 : 0);
      layer.a.push(f.properties.approximate ? 1 : 0);
      layer.g.push(geomParts(g).map((p) => p.flatMap(([x, y]) => [Math.round(x * 1000), Math.round(y * 1000)])));
    }
  return {views, summary, layer, fast};
}
export {formatDate};
