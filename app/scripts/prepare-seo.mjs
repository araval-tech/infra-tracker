// After prepare-data: the two small build files search-engine work needs (docs/seo.md).
//
//   .data/browse.json   one compact row per highway project page, the states and NH numbers that get a static list
//                       page (/highways/<state>/, /highways/nh-<n>/: every NH with a project and every NH in MoRTH's
//                       lists, .data/nh.json), and rail projects by state (/rail/<state>/).
//                       These list pages are plain <a> links, so every project page can be reached without JavaScript.
//   .data/seo.json      lastmod: the last real change we know of for each page (for the sitemap and dateModified);
//                       distinct: a few words that tell apart records that share one name (for unique <title>s).
//
// Reads .data/ (written by prepare-data) and, for change history, the backend export in public/data/ when present.
// Writes nothing outside .data/.
import {readFileSync, writeFileSync, existsSync, readdirSync} from 'node:fs';
import {join, dirname} from 'node:path';
import {fileURLToPath} from 'node:url';

const ROOT = join(dirname(fileURLToPath(import.meta.url)), '..');
const DATA = join(ROOT, '.data');
const PUB = join(ROOT, 'public', 'data');
const readJson = (p) => JSON.parse(readFileSync(p, 'utf8'));
const readOpt = (p, d) => (existsSync(p) ? readJson(p) : d);

/** NH numbers with at least this many project pages get their own list page (1 file each; mind Cloudflare's 20,000).
 *  1 since 2026-11-28: every NH with a project has its page ("NH 548 work status" is a real search). */
const NH_MIN = 1;

const slugify = (s) =>
  String(s ?? '')
    .normalize('NFKD')
    .replace(/[̀-ͯ]/g, '')
    .toLowerCase()
    .replace(/&/g, ' and ')
    .replace(/[^a-z0-9]+/g, '-')
    .replace(/^-+|-+$/g, '');

/** "044" → "44", "NE4" → "NE4"; null for "TBD", "-", "11/148B" and the like. */
const cleanNh = (n) => {
  const x = String(n ?? '').trim().toUpperCase().replace(/^NH[\s-]*/, '').replace(/^NE[\s-]*/, 'NE').replace(/^0+(?=\d)/, '');
  return /^(NE)?\d{1,4}[A-Z]{0,2}$/.test(x) ? x : null;
};
const nhSlug = (n) => (n.startsWith('NE') ? 'ne-' + n.slice(2).toLowerCase() : 'nh-' + n.toLowerCase());
const nhLabel = (n) => (n.startsWith('NE') ? 'NE-' + n.slice(2) : 'NH ' + n);

const meta = readJson(join(DATA, 'meta.json'));
const pages = readOpt(join(DATA, 'pages.json'), {p: readJson(join(DATA, 'ids.json')), c: [], m: [], mc: [], r: [], t: []});
const TODAY = meta.as_of;

// ---- lastmod: the latest dated fact or recorded change, never later than the data date ---------------------------
const ISO = /^\d{4}-\d{2}-\d{2}/;
const DATE_KEYS = new Set(['date', 'as_of', 'last', 'published', 'observed', 'stated_on', 'record_updated']);
/** Dated facts strictly before the data date (a value equal to it is the day the list was pulled, not a change). */
function datedFacts(o, out) {
  if (Array.isArray(o)) for (const v of o) datedFacts(v, out);
  else if (o && typeof o === 'object') {
    const planned = o.kind === 'planned' || o.kind === 'floor' || o.date_kind === 'planned';
    for (const [k, v] of Object.entries(o)) {
      if (k === 'geometry' || k === 'map') continue;
      if (typeof v === 'string') {
        if (!planned && DATE_KEYS.has(k) && ISO.test(v) && v.slice(0, 10) < TODAY) out.push(v.slice(0, 10));
      } else datedFacts(v, out);
    }
  }
  return out;
}
/** The backend's own change record: first listed, each recorded change, the registry's "last updated". */
function recorded(pubPath) {
  const d = readOpt(pubPath, null);
  if (!d) return {first: null, dates: []};
  const dates = [];
  for (const h of d.history ?? []) if (ISO.test(h.snapshot_date ?? '') && h.snapshot_date <= TODAY) dates.push(h.snapshot_date.slice(0, 10));
  const first = d.source?.first_seen && ISO.test(d.source.first_seen) ? d.source.first_seen.slice(0, 10) : null;
  if (first && first <= TODAY) dates.push(first);
  return {first, dates};
}
const maxDate = (xs) => xs.reduce((a, b) => (a && a > b ? a : b), null);
function lastmodOf(view, pubPath) {
  const rec = recorded(pubPath);
  const facts = datedFacts(view, []);
  // a fact older than the day the record first appeared on the site is not a change to the page
  return maxDate([...rec.dates, ...(rec.first ? facts.filter((x) => x > rec.first) : facts)]);
}

const lastmod = {};
const distinct = {};
/** Records of one kind that share a display name: give each a short tail so page titles stay unique. */
// Long names are cut in a title, so they are compared by their opening words. `taken`: names another page type
// already uses (a corridor and one of its packages can share a name); a record that meets one always gets a tail.
const nameKey = (s) => (s.length > 60 ? s.slice(0, 36) : s).toLowerCase();
function tellApart(kind, rows, taken = []) {
  const by = new Map();
  for (const r of rows) by.set(nameKey(r.name), [...(by.get(nameKey(r.name)) ?? []), r]);
  const reserved = new Set(taken.map(nameKey));
  for (const [key, list] of by) {
    if (list.length < 2 && !reserved.has(key)) continue;
    for (const pick of [(r) => r.a, (r) => r.b, (r) => r.c]) {
      const vals = list.map(pick);
      if (vals.every((v) => v && v.length <= 24) && new Set(vals).size === list.length) {
        list.forEach((r, i) => (distinct[`${kind}/${r.id}`] = vals[i]));
        break;
      }
    }
  }
}

// ---- highway project pages -----------------------------------------------------------------------------------------
const rows = [];
const names = [];
for (const id of pages.p) {
  const p = readJson(join(DATA, 'projects', id + '.json'));
  if (p.canonical && p.canonical !== id) continue; // an alias URL: its page points at the canonical one
  const lm = lastmodOf(p, join(PUB, 'projects', id + '.json'));
  if (lm) lastmod[`/p/${id}/`] = lm;
  const L = p.lead;
  const status = L?.kind === 'opened' && L.flip ? 'opened' : L?.kind === 'reawarded' ? 'reawarded' : p.status;
  const nh = [...new Set((p.nh ?? []).map(cleanNh).filter(Boolean))];
  const title = p.title ?? p.name;
  const km = p.length_km ? Math.round(p.length_km * 10) / 10 : null;
  rows.push({id, t: title.length > 140 ? title.slice(0, 137).replace(/\s+\S*$/, '') + '…' : title, nh, st: p.states ?? [], s: status, km, d: p.area?.district ?? null, o: p.older ? 1 : 0, ld: status === 'uc_late' ? p.late?.days ?? null : null, ...(p.title_k ? {tk: p.title_k} : {}), ...(p.wc && p.wc !== 'construction' ? {w: p.wc[0]} : {})});
  names.push({id, name: title, a: p.subtitle ?? null, b: [p.area?.district, p.area?.state].filter(Boolean).join(', ') || null, c: p.upc ? String(p.upc) : id});
}
tellApart('p', names, readOpt(join(DATA, 'corridors.json'), []).map((c) => c.name));
// records only a register lists (prepare-data.mjs list-only.json): in the lists and counts, not linked (`np`)
for (const p of readOpt(join(DATA, 'list-only.json'), [])) {
  const title = p.title ?? p.id;
  const km = p.length_km ? Math.round(p.length_km * 10) / 10 : null;
  rows.push({id: p.id, t: title.length > 140 ? title.slice(0, 137).replace(/\s+\S*$/, '') + '…' : title, nh: [...new Set((p.nh ?? []).map(cleanNh).filter(Boolean))], st: p.states ?? [], s: p.status, km, d: p.district ?? null, o: p.older ? 1 : 0, ld: p.status === 'uc_late' ? p.late_days ?? null : null, np: 1, ...(p.title_k ? {tk: p.title_k} : {}), ...(p.wc && p.wc !== 'construction' ? {w: p.wc[0]} : {})});
}

const stateMap = new Map();
const nhMap = new Map();
for (const r of rows) {
  for (const s of r.st) stateMap.set(s, (stateMap.get(s) ?? 0) + 1);
  for (const n of r.nh) nhMap.set(n, (nhMap.get(n) ?? 0) + 1);
}
const nhOrder = (a, b) => (a.startsWith('NE') ? 1 : 0) - (b.startsWith('NE') ? 1 : 0) || parseInt(a.replace(/\D/g, ''), 10) - parseInt(b.replace(/\D/g, ''), 10) || a.localeCompare(b);
const states = [...stateMap].map(([name, n]) => ({name, slug: slugify(name), n})).sort((a, b) => a.name.localeCompare(b.name));
// Every NH number in MoRTH's lists gets its page as well, also the ones no project record names (contract 2.20,
// .data/nh.json from prepare-data): its route, length, states and the live tenders that name it. `n` counts project
// pages (0 for those), `tn` the live tenders, `st` the states the lists give (for the state hubs' NH chips).
const nhOff = readOpt(join(DATA, 'nh.json'), null)?.rows ?? {};
for (const nh of Object.keys(nhOff)) if (!nhMap.has(nh)) nhMap.set(nh, 0);
const nhs = [...nhMap]
  .filter(([nh, n]) => n >= NH_MIN || nhOff[nh])
  .map(([nh, n]) => ({nh, label: nhLabel(nh), slug: nhSlug(nh), n, ...(nhOff[nh] ? {tn: nhOff[nh].tenders.length, st: nhOff[nh].states} : {})}))
  .sort((a, b) => nhOrder(a.nh, b.nh));
const clash = states.find((s) => nhs.some((n) => n.slug === s.slug));
if (clash) throw new Error(`prepare-seo: state slug ${clash.slug} collides with an NH slug`);
const noState = rows.filter((r) => !r.st.length).length;

// ---- rail ----------------------------------------------------------------------------------------------------------
const rail = readOpt(join(DATA, 'rail.json'), null);
const railSet = new Set(pages.r);
const railRows = [];
const railNames = [];
for (const r of rail?.rows ?? []) {
  if (!railSet.has(r.id)) continue;
  const v = readJson(join(DATA, 'rail', r.id + '.json'));
  const lm = lastmodOf(v, join(PUB, 'rail', 'projects', r.id + '.json'));
  if (lm) lastmod[`/r/${r.id}/`] = lm;
  railRows.push({id: r.id, t: r.name, st: r.states ?? [], s: r.status, k: r.kind_label ?? null, km: r.length_km ?? null, late: r.late_days ? 1 : 0});
  railNames.push({id: r.id, name: r.name, a: v.zone ?? null, b: (v.where?.text && v.where.text.length < 40 ? v.where.text : null) ?? null, c: r.id.replace(/^rail-/, '').split('-')[0].toUpperCase() + ' ' + r.id.split('-').slice(-2).join(' ')});
}
tellApart('r', railNames);
const railStateMap = new Map();
for (const r of railRows) for (const s of r.st.length ? r.st : ['']) railStateMap.set(s, (railStateMap.get(s) ?? 0) + 1);
// "other": projects whose sources name no state
const railStates = [...railStateMap].map(([name, n]) => ({name: name || null, slug: name ? slugify(name) : 'other', n})).sort((a, b) => (a.name === null ? 1 : b.name === null ? -1 : a.name.localeCompare(b.name)));

// ---- state highways and city roads (scripts/prepare-state-roads.mjs) --------------------------------------------------
const roads = readOpt(join(DATA, 'roads.json'), {rows: []});
const roadNames = [];
for (const r of roads.rows) {
  const v = readOpt(join(DATA, 'roads', r.id + '.json'), null);
  if (!v) continue;
  // the latest dated fact the sources give (events, cost figures), or the day the record was last seen to change
  const dates = [...(v.events ?? []).filter((e) => e.date_kind !== 'planned').map((e) => e.date), ...(v.cost_lineage ?? []).map((x) => x.as_of), v.record?.first_seen, v.record?.updated].filter((x) => typeof x === 'string' && ISO.test(x) && x.slice(0, 10) <= TODAY).map((x) => x.slice(0, 10));
  const lm = maxDate(dates);
  if (lm) lastmod[`/s/${r.id}/`] = lm;
  roadNames.push({id: r.id, name: r.n, a: [r.ci ?? r.di?.[0], r.st].filter(Boolean).join(', ') || null, b: r.ag ?? null, c: r.id.split('-').slice(-2).join(' ').toUpperCase()});
}
tellApart('s', roadNames, [...names.map((n) => n.name), ...railNames.map((n) => n.name)]);

// ---- metro, corridors ----------------------------------------------------------------------------------------------
for (const id of pages.m) {
  const lm = lastmodOf(readJson(join(DATA, 'metro', id + '.json')), join(PUB, 'metro', 'lines', id + '.json'));
  if (lm) lastmod[`/m/${id}/`] = lm;
}
for (const slug of pages.mc) {
  const c = readJson(join(DATA, 'metro-city', slug + '.json'));
  const lm = maxDate((c.ids ?? []).map((id) => lastmod[`/m/${id}/`]).filter(Boolean));
  if (lm) lastmod[`/metro/${slug}/`] = lm;
}
for (const slug of pages.c) {
  const c = readJson(join(DATA, 'corridors', slug + '.json'));
  const own = datedFacts({timeline: c.timeline, events: c.events, costs: c.costs, recon: c.recon}, []);
  const pk = c.groups.flatMap((g) => g.packages).map((p) => lastmod[`/p/${p.id}/`]).filter(Boolean);
  const first = maxDate(pk.length ? [pk.reduce((a, b) => (a < b ? a : b))] : []);
  const lm = maxDate([...pk, ...(first ? own.filter((x) => x > first) : own)]);
  if (lm) lastmod[`/c/${slug}/`] = lm;
}

// ---- state hubs (/state/<slug>/): every state or union territory that any layer names ------------------------------
const hubMap = new Map();
const addHub = (name) => {
  if (!name || typeof name !== 'string') return;
  const slug = slugify(name);
  if (slug && !hubMap.has(slug)) hubMap.set(slug, name);
};
states.forEach((s) => addHub(s.name));
railStates.forEach((s) => addHub(s.name));
(roads.states ?? []).forEach((s) => addHub(s.name));
(readOpt(join(DATA, 'tenders.json'), null)?.states ?? []).forEach((s) => s.live && addHub(s.name));
(readOpt(join(DATA, 'metro.json'), null)?.cities ?? []).forEach((c) => addHub(c.state));
const hubs = [...hubMap].map(([slug, name]) => ({name, slug})).sort((a, b) => a.name.localeCompare(b.name));

// ---- tender titles: the store's "[name withheld]" marker becomes the reader's phrase in every build file -------------
// (contract 2.18; the backend's own files in public/data keep the marker, and the pages that read those in the
// browser swap it when they draw: src/lib/names.ts showTitle). Last data step, so it sees every file written before.
{
  const MARK = '[name withheld]';
  const phrase = readJson(join(ROOT, 'src', 'i18n', 'en.json')).tenders.name_withheld;
  let swapped = 0;
  const walk = (dir) => {
    for (const f of readdirSync(dir, {withFileTypes: true})) {
      const p = join(dir, f.name);
      if (f.isDirectory()) walk(p);
      else if (f.name.endsWith('.json')) {
        const text = readFileSync(p, 'utf8');
        if (text.includes(MARK)) (writeFileSync(p, text.split(MARK).join(phrase)), swapped++);
      }
    }
  };
  walk(DATA);
  if (existsSync(join(ROOT, 'public', 'd'))) walk(join(ROOT, 'public', 'd'));
  console.log(`prepare-seo: "${MARK}" shown as "${phrase}" in ${swapped} build file(s)`);
}

writeFileSync(join(DATA, 'browse.json'), JSON.stringify({as_of: TODAY, nh_min: NH_MIN, rows, states, nhs, hubs, no_state: noState, rail: {rows: railRows, states: railStates}}));
writeFileSync(join(DATA, 'seo.json'), JSON.stringify({as_of: TODAY, lastmod, distinct}));
console.log(`prepare-seo: ${rows.length} highway rows, ${states.length} state lists, ${nhs.length} NH pages (${nhs.filter((x) => x.n >= NH_MIN).length} with >= ${NH_MIN} projects, ${nhs.filter((x) => !x.n).length} from MoRTH's NH lists alone); ${railRows.length} rail rows, ${railStates.length} rail state lists; lastmod for ${Object.keys(lastmod).length} pages; ${Object.keys(distinct).length} same-name records told apart`);
