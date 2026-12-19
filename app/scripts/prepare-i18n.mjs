// Just before `next build`: what each language of this build contains (docs/i18n/site.md).
//
//   NEXT_PUBLIC_LOCALES   the languages to build, a comma list ("en,hi"); default "en" (English only: this script then
//                         writes the English-only files and the export is the same as before languages existed)
//
// Writes
//   .data/strings/<lang>.json      the backend's sentence strings for every language (from the export in public/data,
//                                  strings.<lang>.json; {} when the export lacks one): server components and the
//                                  browser rebuild backend sentences from key + params with them (data contract 2.19)
//   .data/i18n.json                per language, the English paths that get a translated page of their own, in
//                                  priority order, and the file budget behind the choice
//   .data/site-facts.json          facts the shared page frame needs (it also renders in the browser)
//   src/generated/i18n-loaders.ts  the browser's loaders: one chunk per language (its strings and page list), and the
//                                  long-tail and builder page bodies the in-page language choice renders
//
// The file budget. Cloudflare Pages takes 20,000 files a deployment on the Free plan (100,000 on paid plans;
// developers.cloudflare.com/pages/platform/limits/); scripts/seo-audit.mjs fails a build over FILE_GUARD (17,500) to
// leave room for growth. The English export is counted (public/ files, one HTML file per page, Next's own files), and
// whatever is left under the guard (less a margin) is shared by the languages in proportion to their readers
// (SPEAKERS). Each language takes pages in this order until its share is used: the national hubs and the state & city
// roads hub; its own states' hub, highway, state-road, rail and tender lists; every state hub; the agencies (national
// and rail first); its own states' metro cities and lines and corridors; the other states' lists and metro cities;
// corridors and metro lines elsewhere; then the NH pages (its own states' first, the ones with projects before the
// ones from MoRTH's lists alone). Project, rail-project and state/city-road pages and the builder pages are never
// copied: their in-page language choice renders them in the browser from the same data.
//
// SITE_HOSTING=server (our own server, docs/deploy-server.md; scripts/hosting.mjs): there is no file budget. Every
// language gets every English page, in the same order, then the long-tail pages too (the tender detail page, the
// builders, the highway, rail and state/city road projects), so the switcher always leads to the same page and never
// says "Not in <language> yet". The in-page re-render is then not needed: the long-tail pages get the plain body
// (src/generated/long-tail.ts as in an English-only build) and the browser loads no page bodies or page lists
// (a language's list is ["*"]: every site page).
import {readFileSync, writeFileSync, existsSync, mkdirSync, readdirSync, statSync} from 'node:fs';
import {join, dirname} from 'node:path';
import {fileURLToPath} from 'node:url';
import {parseLocales, ALL_LOCALES} from '../src/i18n/locales.ts';
import {offloadedIn} from './offload.mjs';
import {BUILD_HOSTING as HOSTING} from './hosting.mjs';

const ROOT = join(dirname(fileURLToPath(import.meta.url)), '..');
// SITE_HOSTING alone, never the previous build's mode (scripts/hosting.mjs)
const ON_SERVER = HOSTING === 'server';
const DATA = join(ROOT, '.data');
const PUB = join(ROOT, 'public');
const readJson = (p) => JSON.parse(readFileSync(p, 'utf8'));
const readOpt = (p, d) => (existsSync(p) ? readJson(p) : d);

// scripts/seo-audit.mjs (FILE_BUDGET). 16,500 until 01-Dec-2026, when the NH pages and the state & city roads lists got
// their translated copies (about 4,400 files): 2,500 files under Pages' 20,000 stay for the English export to grow
// into, and the translated pages give way first when it does (the order below)
export const FILE_GUARD = 17500;
const MARGIN = 100; // estimate error (Next's own chunks vary by a few between builds)
const NEXT_FILES = 60; // out/_next: 52 in the English-only build of 2026-11-29
const SHARED_EXTRA = 70; // files a multilingual build adds once: chunks for the language routes, the in-page bodies, the switcher (measured 2026-11-29: 56)
const PER_LOCALE_EXTRA = 6; // per language: its strings and page-list chunks, its sitemap, its font files (measured: 4)
// first-language speakers in millions (Census 2011, Statement 4): the page budget is shared in this proportion, so the
// biggest readership gets the most translated pages
const SPEAKERS = {hi: 528, bn: 97, mr: 83, te: 81, ta: 69, gu: 55};

/** The states whose people read each language most: their pages come first in that language. */
const HOME = {
  hi: ['uttar-pradesh', 'madhya-pradesh', 'rajasthan', 'bihar', 'haryana', 'delhi', 'uttarakhand', 'himachal-pradesh', 'jharkhand', 'chhattisgarh', 'chandigarh'],
  bn: ['west-bengal', 'tripura'],
  mr: ['maharashtra', 'goa'],
  te: ['andhra-pradesh', 'telangana'],
  ta: ['tamil-nadu', 'puducherry'],
  gu: ['gujarat', 'dadra-and-nagar-haveli-and-daman-and-diu'],
};
/** The national pages every language gets first. */
const HUBS = ['/', '/highways/', '/state/', '/metro/', '/rail/', '/tenders/', '/changes/', '/glossary/', '/about/', '/privacy/', '/support/'];

const slugify = (s) =>
  String(s ?? '')
    .normalize('NFKD')
    .replace(/[̀-ͯ]/g, '')
    .toLowerCase()
    .replace(/&/g, ' and ')
    .replace(/[^a-z0-9]+/g, '-')
    .replace(/^-+|-+$/g, '');

function countFiles(dir) {
  if (!existsSync(dir)) return 0;
  let n = 0;
  for (const f of readdirSync(dir)) {
    const p = join(dir, f);
    n += statSync(p).isDirectory() ? countFiles(p) : 1;
  }
  return n;
}

export function plan(locales) {
  const browse = readOpt(join(DATA, 'browse.json'), {rows: [], states: [], nhs: [], hubs: [], rail: {rows: [], states: []}});
  const pages = readOpt(join(DATA, 'pages.json'), {p: [], c: [], m: [], mc: [], r: [], t: []});
  const metro = readOpt(join(DATA, 'metro.json'), null);
  const roads = readOpt(join(DATA, 'roads.json'), {rows: [], states: []});
  const tenders = readOpt(join(DATA, 'tenders.json'), null);
  const corridors = readOpt(join(DATA, 'corridors.json'), []);
  // agency pages are translated, builder pages are English only (scripts/prepare-firms.mjs, contract 2.21)
  const agencies = readOpt(join(DATA, 'agencies.json'), {rows: []}).rows ?? [];
  const builders = readOpt(join(DATA, 'builders.json'), {rows: []}).rows ?? [];
  const projectIds = readOpt(join(DATA, 'ids.json'), pages.p); // the /p/ pages that are built (lib/data.ts getPageIds)
  const tPages = new Set(pages.t);
  // the state hubs that are built (src/lib/hub.ts getHubs: a hub with nothing to count is not built)
  const hubs = (browse.hubs ?? []).filter((h) => {
    const hw = browse.rows.filter((r) => r.st.includes(h.name)).length;
    const rail = browse.rail.rows.filter((r) => r.st.includes(h.name)).length;
    const lines = (metro?.lines ?? []).filter((l) => l.state === h.name).length;
    const rd = roads.states.find((s) => s.slug === h.slug)?.n ?? 0;
    const td = tPages.has(h.slug) ? tenders?.states.find((s) => s.slug === h.slug)?.live ?? 0 : 0;
    return hw + rail + lines + rd + td > 0;
  });
  const hwStates = new Set(browse.states.map((s) => s.slug));
  // the state & city roads lists (/highways/state-roads/<state>/; contract 2.15)
  const roadStates = new Set((roads.states ?? []).map((s) => s.slug));
  const railStates = new Set(browse.rail.states.map((s) => s.slug));
  const mcPages = new Set(pages.mc);
  const mPages = new Set(pages.m);
  const cPages = new Set(pages.c);
  const cityState = new Map((metro?.cities ?? []).map((c) => [c.slug, slugify(c.state)]));
  const lines = (metro?.lines ?? []).filter((l) => mPages.has(l.id));
  const corr = corridors.filter((c) => cPages.has(c.slug)).sort((a, b) => b.packages - a.packages || b.works - a.works || a.name.localeCompare(b.name));
  const lineOrder = (a, b) => (b.length_km ?? 0) - (a.length_km ?? 0) || a.id.localeCompare(b.id);
  // an NH's states: its projects' (browse rows), else the ones MoRTH's lists give (`st`)
  const nhStates = new Map((browse.nhs ?? []).map((x) => [x.slug, [...new Set(browse.rows.filter((r) => r.nh.includes(x.nh)).flatMap((r) => r.st))]]));
  for (const x of browse.nhs ?? []) if (!nhStates.get(x.slug).length) nhStates.set(x.slug, x.st ?? []);
  const nhOrder = (a, b) => (a.nh.startsWith('NE') ? 1 : 0) - (b.nh.startsWith('NE') ? 1 : 0) || parseInt(a.nh.replace(/\D/g, ''), 10) - parseInt(b.nh.replace(/\D/g, ''), 10) || a.nh.localeCompare(b.nh);

  // the English export, counted the way postbuild/deploy count it
  const english =
    1 + 9 + 1 + 3 + // home, 9 national pages, the state-roads hub, 404.html + 404/ + _not-found/
    pages.p.length + pages.c.length + pages.m.length + pages.mc.length + pages.r.length + (roads.rows.length || 1) + pages.t.length +
    browse.states.length + browse.nhs.length + hubs.length + browse.rail.states.length + (roads.states.length || 1) +
    (agencies.length ? 1 + agencies.length : 0) + (builders.length ? 1 + builders.length : 0);
  // the per-project files are served from R2 on Pages (docs/r2.md); a server build serves them itself
  const publicFiles = countFiles(PUB) - (ON_SERVER ? 0 : offloadedIn(PUB));
  const others = locales.filter((l) => l !== 'en');
  const sitemaps = 7 + others.length; // sitemap.xml + 6 children, + one per language
  const englishFiles = english + publicFiles + NEXT_FILES + 2 + 6; // + robots.txt, sitemap.xml, 6 child sitemaps
  const room = FILE_GUARD - MARGIN - englishFiles - (others.length ? SHARED_EXTRA : 0) - others.length * PER_LOCALE_EXTRA;
  // our own server: no file limit, so no budget
  const budget = ON_SERVER ? Infinity : Math.max(0, room);

  // a language that shows a whole page's strings in English (src/i18n/fallback.json, e.g. `privacy.`) does not get
  // that page: it would only repeat the English page under another address
  const fb = readOpt(join(ROOT, 'src', 'i18n', 'fallback.json'), {});
  const PAGE_PREFIX = {'/privacy/': 'privacy.', '/support/': 'support.', '/about/': 'about.', '/glossary/': 'glossary.', '/changes/': 'changes.'};
  const out = {};
  for (const l of others) {
    const english = new Set([...(fb['*'] ?? []), ...(fb[l] ?? [])]);
    const skip = new Set(Object.entries(PAGE_PREFIX).filter(([, k]) => english.has(k)).map(([p]) => p));
    const home = new Set(HOME[l] ?? []);
    const order = [];
    const add = (p) => {
      if (!order.includes(p)) order.push(p);
    };
    HUBS.forEach(add);
    // the Railway Board's Pink Book (contract 2.46): a national page beside /tenders/, when the export has the book
    if (existsSync(join(DATA, 'pinkbook.json'))) add('/tenders/pink-book/');
    if (roadStates.size) add('/highways/state-roads/');
    const lists = (s) => [hubs.some((h) => h.slug === s) ? `/state/${s}/` : null, hwStates.has(s) ? `/highways/${s}/` : null, roadStates.has(s) ? `/highways/state-roads/${s}/` : null, railStates.has(s) ? `/rail/${s}/` : null, tPages.has(s) ? `/tenders/${s}/` : null].filter(Boolean);
    for (const s of home) lists(s).forEach(add);
    for (const h of hubs) add(`/state/${h.slug}/`);
    // the agencies: the national bodies and rail first, then the language's own states' bodies, then the rest
    if (agencies.length) {
      add('/agencies/');
      const rank = (a) => (a.kind === 'road' || a.kind === 'rail' ? 0 : a.state && home.has(slugify(a.state)) ? 1 : 2);
      for (const a of [...agencies].sort((x, y) => rank(x) - rank(y) || y.records - x.records)) add(`/agency/${a.slug}/`);
    }
    for (const [city, st] of cityState) if (home.has(st) && mcPages.has(city)) add(`/metro/${city}/`);
    const homeCorr = corr.filter((c) => c.states.some((s) => home.has(slugify(s))));
    const homeLines = lines.filter((x) => home.has(slugify(x.state))).sort(lineOrder);
    // corridors and lines of the reader's own states, the biggest first, a line for every three corridors
    for (let i = 0, j = 0; i < homeCorr.length || j < homeLines.length; ) {
      for (let k = 0; k < 3 && i < homeCorr.length; k++) add(`/c/${homeCorr[i++].slug}/`);
      if (j < homeLines.length) add(`/m/${homeLines[j++].id}/`);
    }
    for (const h of hubs) if (!home.has(h.slug)) lists(h.slug).forEach(add);
    for (const s of [...hwStates, ...roadStates, ...railStates, ...tPages]) if (!home.has(s)) lists(s).forEach(add);
    for (const city of mcPages) add(`/metro/${city}/`);
    const restCorr = corr.filter((c) => !homeCorr.includes(c));
    const restLines = lines.filter((x) => !homeLines.includes(x)).sort(lineOrder);
    for (let i = 0, j = 0; i < restCorr.length || j < restLines.length; ) {
      for (let k = 0; k < 3 && i < restCorr.length; k++) add(`/c/${restCorr[i++].slug}/`);
      if (j < restLines.length) add(`/m/${restLines[j++].id}/`);
    }
    // the NH pages: the language's own states' NHs first, then the rest; in each, the ones with projects (most first)
    // before the ones from MoRTH's lists alone
    const nhRank = (x) => (nhStates.get(x.slug).some((s) => home.has(slugify(s))) ? 0 : 1);
    for (const x of [...browse.nhs].sort((a, b) => nhRank(a) - nhRank(b) || (b.n > 0) - (a.n > 0) || b.n - a.n || nhOrder(a, b))) add(`/highways/${x.slug}/`);
    // our own server: the long-tail pages as well, so that every English page has its copy in every language
    if (ON_SERVER) {
      add('/tenders/t/');
      if (builders.length) {
        add('/builders/');
        for (const b of builders) add(`/builder/${b.slug}/`);
      }
      for (const id of projectIds) add(`/p/${id}/`);
      for (const id of pages.r) add(`/r/${id}/`);
      for (const r of roads.rows) add(`/s/${r.id}/`);
    }
    const kept = order.filter((p) => !skip.has(p));
    out[l] = {candidates: kept.length, kept, english: [...skip]};
  }
  // share the room by readers (SPEAKERS): a language that needs less than its share takes what it needs and the rest
  // goes back to the others, again by readers, until every share is used or every language has all its pages
  const caps = Object.fromEntries(others.map((l) => [l, ON_SERVER ? out[l].kept.length : 0]));
  let left = ON_SERVER ? 0 : budget;
  let open = others.filter((l) => out[l].kept.length > 0);
  while (left > 0 && open.length) {
    const w = open.reduce((a, l) => a + (SPEAKERS[l] ?? 1), 0);
    let used = 0;
    for (const l of open) {
      const want = out[l].kept.length - caps[l];
      const give = Math.min(want, left - used, Math.max(1, Math.floor((left * (SPEAKERS[l] ?? 1)) / w)));
      if (give <= 0) continue;
      caps[l] += give;
      used += give;
    }
    left -= used;
    open = open.filter((l) => caps[l] < out[l].kept.length);
    if (!used) break;
  }
  for (const l of others) {
    out[l] = {candidates: out[l].candidates, pages: out[l].kept.slice(0, caps[l]), english: out[l].english};
  }
  const cap = others.length ? Math.min(...others.map((l) => caps[l])) : 0;
  // everyPage: every language has every English page (a server build with nothing shown in English, fallback.json)
  const everyPage = ON_SERVER && others.every((l) => !out[l].english.length);
  return {hosting: HOSTING, everyPage, englishFiles, english, publicFiles, guard: ON_SERVER ? null : FILE_GUARD, margin: MARGIN, cap, caps, sitemaps, locales: out};
}

function main() {
  const locales = parseLocales(process.env.NEXT_PUBLIC_LOCALES);
  mkdirSync(join(DATA, 'strings'), {recursive: true});
  for (const l of ALL_LOCALES) {
    const src = join(PUB, 'data', `strings.${l}.json`);
    const raw = existsSync(src) ? readJson(src) : {};
    const flat = Object.fromEntries(Object.entries(raw).filter(([k, v]) => !k.startsWith('_') && typeof v === 'string'));
    writeFileSync(join(DATA, 'strings', `${l}.json`), JSON.stringify(flat));
  }
  // names of data in each language (contract 2.36: i18n/names.<lang>.json of the export; {} without one): the server
  // registers all of them (src/i18n/server.ts); the browser's chunk of a language holds its places except the cities and
  // towns (the map and the search read those from d/places.json), its pages give their client components the
  // project names they show (components/lang/names.tsx)
  mkdirSync(join(DATA, 'names'), {recursive: true});
  for (const l of ALL_LOCALES) {
    if (l === 'en') continue;
    const src = join(PUB, 'data', 'i18n', `names.${l}.json`);
    const raw = existsSync(src) ? readJson(src) : {};
    const names = {places: raw.places ?? {}, names: raw.names ?? {}};
    writeFileSync(join(DATA, 'names', `${l}.json`), JSON.stringify(names));
    const rows = readOpt(join(PUB, 'data', 'i18n', `places.${l}.json`), {rows: []}).rows ?? [];
    const towns = new Set(rows.filter((r) => r.kind === 'city or town').map((r) => r.name));
    const client = Object.fromEntries(Object.entries(names.places).filter(([k]) => !towns.has(k)));
    writeFileSync(join(DATA, 'strings', `places.${l}.json`), JSON.stringify(client));
  }
  // the browser's copy of every name, per language of this build (src/lib/names-client.ts: the search, the client
  // lists, the map's cards load it on first need); none for English or a language the export has no names for
  for (const l of locales) {
    if (l === 'en') continue;
    const names = readJson(join(DATA, 'names', `${l}.json`));
    const out = join(PUB, 'd', `names-${l}.json`);
    if (Object.keys(names.places).length || Object.keys(names.names).length) writeFileSync(out, JSON.stringify(names));
    else if (existsSync(out)) writeFileSync(out, JSON.stringify({places: {}, names: {}}));
  }
  // small facts the shared page frame needs without reading .data at render (it also renders in the browser)
  const roads = readOpt(join(DATA, 'roads.json'), {total: 0});
  writeFileSync(join(DATA, 'site-facts.json'), JSON.stringify({roads: (roads.total ?? 0) > 0}));
  const p = plan(locales);
  writeFileSync(join(DATA, "i18n.json"), JSON.stringify({enabled: locales, ...p}, null, 1));
  // the browser's copy of a language's page list (t.href, t.hasPage); ["*"] when the language has every page
  for (const l of Object.keys(p.locales)) writeFileSync(join(DATA, 'strings', `pages.${l}.json`), JSON.stringify(p.everyPage ? ['*'] : p.locales[l].pages));

  const others = locales.filter((l) => l !== 'en');
  const loaders = others
    .map((l) => `  ${l}: () => Promise.all([import('../i18n/${l}.json'), import('../../.data/strings/${l}.json'), import('../../.data/strings/en.json'), import('../../.data/strings/pages.${l}.json'), import('../../.data/strings/places.${l}.json')]).then(([ui, be, beEn, pages, places]) => ({ui: ui.default as Dict, be: be.default as Record<string, string>, beEn: beEn.default as Record<string, string>, pages: pages.default as string[], places: places.default as Record<string, string>})),`)
    .join('\n');
  // the page bodies the in-page language choice renders (src/views/), for the kinds that have one: the long-tail pages
  // and the builder pages (lib/lang-links.ts, IN_PAGE in src/i18n/index.ts)
  const VIEWS = {p: 'project-body', r: 'rail-body', s: 'road-body', builder: 'builder-body', builders: 'builders-body'};
  // (none when every page has its copy in every language: nothing is re-rendered in place)
  const inPage = others.length > 0 && !p.everyPage;
  const bodies = inPage
    ? Object.entries(VIEWS)
        .filter(([, f]) => existsSync(join(ROOT, 'src', 'views', f + '.tsx')))
        .map(([k, f]) => `  ${k}: () => import('@/views/${f}'),\n`)
        .join('')
    : '';
  const ts = `// Generated by scripts/prepare-i18n.mjs for NEXT_PUBLIC_LOCALES=${locales.join(',')}; the checked-in copy is the English-only build's.
// Each language's UI strings and backend strings load as their own chunk, on that language's pages only.
import type {Locale} from '@/i18n/locales';
import type {InPageKind} from '@/components/lang/in-page';

type Dict = Record<string, unknown>;
export type LocaleFiles = {ui: Dict; be: Record<string, string>; beEn: Record<string, string>; pages: string[]; places?: Record<string, string>};
export const LOADERS: Partial<Record<Locale, () => Promise<LocaleFiles>>> = {${loaders ? '\n' + loaders + '\n' : ''}};
/** Page bodies the in-page language choice re-renders in the browser (long-tail and builder pages); none in an
 *  English-only build. */
export const BODIES: Partial<Record<InPageKind, () => Promise<unknown>>> = {${bodies ? '\n' + bodies : ''}};
`;
  const gen = join(ROOT, 'src', 'generated', 'i18n-loaders.ts');
  if (!existsSync(gen) || readFileSync(gen, 'utf8') !== ts) writeFileSync(gen, ts);
  const lt = inPage
    ? `// Generated by scripts/prepare-i18n.mjs for NEXT_PUBLIC_LOCALES=${locales.join(',')}: the in-page language choice of long-tail and builder pages.\nexport {LongTail} from '@/components/lang/long-tail';\n`
    : `// Generated by scripts/prepare-i18n.mjs for ${others.length ? 'a build with every page in every language (SITE_HOSTING=server)' : 'an English-only build'}: no in-page language choice, the page body as it is.\nimport type {InPageKind} from '@/components/lang/in-page';\n\nexport const LongTail = ({children}: {kind: InPageKind; model: unknown; titles?: unknown; names?: unknown; children: React.ReactNode}) => children;\n`;
  const ltFile = join(ROOT, 'src', 'generated', 'long-tail.ts');
  if (!existsSync(ltFile) || readFileSync(ltFile, 'utf8') !== lt) writeFileSync(ltFile, lt);
  const line = Object.entries(p.locales).map(([l, x]) => `${l} ${x.pages.length}/${x.candidates}`).join(', ');
  const how = ON_SERVER ? 'every page in every language, no file budget (SITE_HOSTING=server)' : 'translated pages by readers';
  console.log(`prepare-i18n: ${locales.join(',')}; English export ~${p.englishFiles} files; ${others.length ? `${how} (${line})` : 'English only'}`);
}

if (process.argv[1] === fileURLToPath(import.meta.url)) main();
