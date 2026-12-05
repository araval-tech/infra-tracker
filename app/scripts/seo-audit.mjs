// Search-engine checks over the built export (docs/seo.md). Reads only; writes seo-audit-out/report.txt.
//
// Every page must have: exactly one <h1>; a <title> no other page has; a description; a canonical that is its own
// address; Open Graph and Twitter card tags with an image file that exists; JSON-LD that parses, with a breadcrumb
// trail of real pages; a line in the sitemap; and at least one plain <a href> to it from another page (so it can be
// reached without JavaScript). Also reported: title / description lengths, repeated descriptions, images without alt
// text, click depth from the home page, and what robots.txt says.
//
// usage: SITE_URL=https://kaamchaluhai.in node scripts/seo-audit.mjs [outDir]      exit code 1 when a check fails
import {readFileSync, writeFileSync, readdirSync, statSync, existsSync, mkdirSync} from 'node:fs';
import {join, dirname, relative, sep} from 'node:path';
import {fileURLToPath} from 'node:url';
import {offloadedIn} from './offload.mjs';
import {ON_SERVER} from './hosting.mjs';

const ROOT = join(dirname(fileURLToPath(import.meta.url)), '..');
const OUT = join(ROOT, process.argv[2] ?? process.env.EXPORT_DIR ?? 'out');
const SITE = (process.env.SITE_URL ?? 'http://localhost:4173').replace(/\/$/, '');
const TITLE_MAX = 60, TITLE_HARD = 70, DESC_MAX = 160, DESC_MIN = 50;

const SKIP = new Set(['_next', 'data', 'd', 'vendor', 'og', 'geo', 'sitemaps', '404', '_not-found']);
// languages (docs/i18n/site.md): a page under /hi/, /bn/, … is that language's copy of the English page at the rest
// of the path; its <html lang>, its own canonical, hreflang alternates that name each other, no raw string keys and no
// English heading or summary (names excepted) are checked below
const LANG_TAG = {hi: 'hi-IN', bn: 'bn-IN', mr: 'mr-IN', te: 'te-IN', ta: 'ta-IN', gu: 'gu-IN'};
const SCRIPT = {hi: /[\u0900-\u097F]/, mr: /[\u0900-\u097F]/, bn: /[\u0980-\u09FF]/, gu: /[\u0A80-\u0AFF]/, te: /[\u0C00-\u0C7F]/, ta: /[\u0B80-\u0BFF]/};
const langOf = (p) => /^\/(hi|bn|mr|te|ta|gu)\//.exec(p)?.[1] ?? 'en';
const enPath = (p) => (langOf(p) === 'en' ? p : p.slice(3));
// a raw string key on the page: "tenders.sector.x" where "tenders" is a top level of the site's strings
const EN_TOP = new Set(Object.keys(JSON.parse(readFileSync(join(ROOT, 'src', 'i18n', 'en.json'), 'utf8'))));
const rawKeys = (text) => [...text.matchAll(/(?<![\w.\/@-])([a-z_]+)((?:\.[a-z0-9_]+){1,4})(?![\w.\/@-])/g)].filter((m) => EN_TOP.has(m[1]) && /[a-z_]{2}/.test(m[2])).map((m) => m[0]);
const alternates = new Map(); // path -> {tag: url}
const h1s = new Map();
const paths = [];
let files = 0;
(function walk(dir, pagesHere) {
  for (const f of readdirSync(dir)) {
    const p = join(dir, f);
    if (statSync(p).isDirectory()) walk(p, pagesHere && !(dir === OUT && SKIP.has(f)));
    else {
      files++;
      if (pagesHere && f === 'index.html') paths.push('/' + relative(OUT, dir).split(sep).join('/') + (dir === OUT ? '' : '/'));
    }
  }
})(OUT, true);
paths.sort();
const pageSet = new Set(paths);
const pageOf = new Map(paths.map((p) => [p, p])); // a link's page as the walk found it (not a cut from the page's HTML)

const decode = (s) => s.replace(/&amp;/g, '&').replace(/&lt;/g, '<').replace(/&gt;/g, '>').replace(/&quot;/g, '"').replace(/&#x27;|&#39;|&apos;/g, "'").replace(/&#x([0-9a-f]+);/gi, (_, h) => String.fromCodePoint(parseInt(h, 16)));
// a copy of a short string cut from a page: the cut itself (a V8 sliced string) would keep the page's whole HTML alive,
// and the audit keeps a few per page for every page of the export (the 15,000 pages of 01-Dec-2026 ran out of heap)
const copy = (s) => (s == null ? s : JSON.parse(JSON.stringify(s)));
const attr = (html, re) => {
  const m = re.exec(html);
  return m ? copy(decode(m[1])) : null;
};
const typeOf = (p) => (p === '/' ? 'home' : /^\/(p|c|r|m|s)\//.test(p) ? p.split('/')[1] : /^\/highways\/(nh|ne)-/.test(p) ? 'highways/nh' : p.split('/').filter(Boolean).length > 1 ? p.split('/')[1] + '/*' : p.split('/')[1]);

/** JSON-LD node types the site publishes (src/lib/seo.ts). FAQPage since 2026-11-28, checked against the visible page. */
const LD_TYPES = new Set(['WebPage', 'CollectionPage', 'AboutPage', 'BreadcrumbList', 'WebSite', 'Organization', 'FAQPage']);
const norm = (s) => String(s).replace(/\s+/g, ' ').trim();
/** The words a reader sees: tags and comments out, entities decoded, folded panels' text included (it is in the page). */
const visibleText = (body) => norm(decode(body.replace(/<style[\s\S]*?<\/style>/g, ' ').replace(/<!--[\s\S]*?-->/g, '').replace(/<[^>]+>/g, '')));
const fails = new Map(); // check → [path]
const fail = (check, path, note) => fails.set(check, [...(fails.get(check) ?? []), note ? `${path}  (${note})` : path]);
const warns = new Map();
const warn = (check, path, note) => warns.set(check, [...(warns.get(check) ?? []), note ? `${path}  (${note})` : path]);

const info = new Map();
const inbound = new Map(paths.map((p) => [p, 0]));
const links = new Map();
const byType = new Map();
for (const path of paths) {
  const html = readFileSync(join(OUT, path, 'index.html'), 'utf8');
  const type = typeOf(enPath(path));
  const statKey = (langOf(path) === 'en' ? '' : langOf(path) + ' ') + type;
  const T = byType.get(statKey) ?? {n: 0, titleLong: 0, descLong: 0, ld: 0, sample: null};
  byType.set(statKey, T);
  T.n++;
  const title = attr(html, /<title>([^<]*)<\/title>/);
  const desc = attr(html, /<meta name="description" content="([^"]*)"/);
  const canonical = attr(html, /<link rel="canonical" href="([^"]*)"/);
  const noindex = /<meta name="robots" content="[^"]*noindex/.test(html);
  const alias = !!canonical && canonical !== SITE + path && pageSet.has(canonical.replace(SITE, ''));
  info.set(path, {title, desc, canonical, alias, noindex, type});
  if (!T.sample) T.sample = {path, title, desc};

  // one address
  if (!canonical) fail('canonical missing', path);
  else if (!alias && canonical !== SITE + path) fail('canonical is not the page\'s own address', path, canonical);
  const lang = langOf(path);
  const wantTag = lang === 'en' ? 'en-IN' : LANG_TAG[lang];
  if (!new RegExp(`<html[^>]* lang="${wantTag}"`).test(html)) fail(`html lang is not ${wantTag}`, path, /<html[^>]* lang="([^"]*)"/.exec(html)?.[1]);
  const alt = {};
  for (const m of html.matchAll(/<link rel="alternate" hrefLang="([^"]+)" href="([^"]+)"/gi)) alt[copy(m[1])] = copy(decode(m[2]));
  if (Object.keys(alt).length) alternates.set(path, alt);

  // headings
  const body = html.replace(/<script[\s\S]*?<\/script>/g, '');
  const h1 = (body.match(/<h1[\s>]/g) ?? []).length;
  if (h1 !== 1) fail('not exactly one h1', path, `${h1}`);
  h1s.set(path, visibleText(/<h1[^>]*>([\s\S]*?)<\/h1>/.exec(body)?.[1] ?? ''));
  // source links show a host ("money.rediff"): not keys
  const raw = rawKeys(visibleText(body.replace(/<a class="src[^"]*"[^>]*>[\s\S]*?<\/a>/g, ' ')));
  if (raw.length) fail('a raw string key is shown on the page', path, [...new Set(raw)].slice(0, 3).join(', '));
  if (lang !== 'en') {
    // the answer line and the summary must be in the language (names, numbers and dates may stay as they are)
    // (a lead paragraph is checked too but only noted: on metro line pages it is the cost line, whose new strings
    // may wait for their translation)
    for (const [label, re, strict] of [['answer line', /<p class="f-answer"[^>]*>([\s\S]*?)<\/p>/, true], ['summary', /<p class="f-summary"[^>]*>([\s\S]*?)<\/p>/, true], ['lead', /<p class="f-lead"[^>]*>([\s\S]*?)<\/p>/, false]]) {
      const txt = visibleText(re.exec(body)?.[1] ?? '');
      if (!txt) continue;
      if (!SCRIPT[lang].test(txt)) (strict ? fail : warn)(`translated page: ${label} is not in the language`, path, txt.slice(0, 80));
      const english = txt.match(/(?:\b[A-Za-z][a-z]{2,}\b[ ,]+){5,}/g);
      if (english) warn(`translated page: English run in the ${label} (names are fine)`, path, english[0].slice(0, 80));
    }
  }
  if (!/<h2[\s>]/.test(body) && type !== '404') warn('no h2', path);

  // title, description
  if (!title) fail('title missing', path);
  else {
    if (title.length > TITLE_MAX) T.titleLong++;
    if (title.length > TITLE_HARD) warn(`title over ${TITLE_HARD} characters`, path, `${title.length}: ${title}`);
  }
  if (!desc) fail('description missing', path);
  else {
    if (desc.length > DESC_MAX) (T.descLong++, fail(`description over ${DESC_MAX} characters`, path, `${desc.length}`));
    if (desc.length < DESC_MIN) warn(`description under ${DESC_MIN} characters`, path, desc);
  }

  // cards
  for (const [k, re] of [['og:title', /<meta property="og:title" content="([^"]*)"/], ['og:description', /<meta property="og:description" content="([^"]*)"/], ['og:url', /<meta property="og:url" content="([^"]*)"/], ['og:site_name', /<meta property="og:site_name" content="([^"]*)"/], ['twitter:card', /<meta name="twitter:card" content="([^"]*)"/]]) if (!attr(html, re)) fail(k + ' missing', path);
  const ogUrl = attr(html, /<meta property="og:url" content="([^"]*)"/);
  if (ogUrl && canonical && ogUrl !== canonical) fail('og:url differs from canonical', path, ogUrl);
  const img = attr(html, /<meta property="og:image" content="([^"]*)"/);
  if (!img) fail('og:image missing', path);
  else if (!img.startsWith(SITE + '/')) fail('og:image is not an absolute URL on the site', path, img);
  else if (!existsSync(join(OUT, img.slice(SITE.length)))) fail('og:image file does not exist', path, img);

  // structured data
  const blocks = [...html.matchAll(/<script type="application\/ld\+json">([\s\S]*?)<\/script>/g)].map((m) => m[1]);
  if (!blocks.length && !alias) fail('no JSON-LD', path);
  for (const b of blocks) {
    let d;
    try {
      d = JSON.parse(b);
    } catch (e) {
      fail('JSON-LD does not parse', path, String(e.message).slice(0, 80));
      continue;
    }
    T.ld++;
    if (d['@context'] !== 'https://schema.org') fail('JSON-LD without schema.org context', path);
    const nodes = d['@graph'] ?? [d];
    for (const n of nodes) {
      if (!n['@type']) fail('JSON-LD node without @type', path);
      // The types we publish, on purpose (docs/seo.md). Anything else fails: add a type here only with the page that shows it.
      if (!LD_TYPES.has(String(n['@type'])) || n.potentialAction) fail('JSON-LD type we do not publish', path, String(n['@type']));
      // FAQPage: corridor pages only, and only when every question and answer is printed on the page word for word
      if (n['@type'] === 'FAQPage') {
        T.faq = (T.faq ?? 0) + 1;
        if (type !== 'c') fail('FAQPage on a page type that has no "Common questions"', path);
        const seen = visibleText(body);
        const qa = Array.isArray(n.mainEntity) ? n.mainEntity : [];
        if (!qa.length) fail('FAQPage without questions', path);
        for (const q of qa) {
          const a = q?.acceptedAnswer?.text;
          if (q?.['@type'] !== 'Question' || !q.name || !a) fail('FAQPage question malformed', path);
          else if (!seen.includes(norm(q.name)) || !seen.includes(norm(a))) fail('FAQPage question or answer is not visible on the page', path, q.name);
        }
      }
      if (n['@type'] === 'BreadcrumbList') {
        n.itemListElement.forEach((it, i) => {
          if (it.position !== i + 1 || !it.name) fail('breadcrumb item malformed', path);
          if (!pageSet.has(String(it.item).replace(SITE, ''))) fail('breadcrumb names a page that does not exist', path, it.item);
        });
        if (n.itemListElement.at(-1)?.item !== SITE + path && !alias) fail('breadcrumb does not end at the page', path);
      }
      if (/Page$/.test(String(n['@type'])) && n.url !== (alias ? canonical : SITE + path)) fail('JSON-LD page url is not the canonical', path, n.url);
    }
    if (enPath(path) !== '/' && !nodes.some((n) => n['@type'] === 'BreadcrumbList')) fail('no BreadcrumbList', path);
  }

  // images
  const noAlt = (body.match(/<img(?![^>]*\balt=)[^>]*>/g) ?? []).length;
  if (noAlt) fail('img without alt', path, `${noAlt}`);
  const svgImg = (body.match(/<svg(?=[^>]*role="img")(?![^>]*aria-label(ledby)?=)[^>]*>/g) ?? []).filter((s) => !/aria-hidden="true"/.test(s)).length;
  if (svgImg) fail('svg role=img without a label', path, `${svgImg}`);

  // plain links (what a crawler without JavaScript follows)
  const hrefs = new Set();
  for (const m of body.matchAll(/<a\s[^>]*?href="(\/[^"#?]*)(?:[?#][^"]*)?"/g)) {
    const h = m[1].endsWith('/') ? m[1] : m[1] + '/';
    if (pageSet.has(h)) hrefs.add(pageOf.get(h));
    else if (!/\.\w+\/$/.test(h)) fail('link to a page that does not exist', path, m[1]);
  }
  hrefs.delete(path);
  links.set(path, hrefs);
  for (const h of hrefs) inbound.set(h, inbound.get(h) + 1);
}

// languages: each translated page has its English page, a heading in its language (or the English page's heading
// word for word: a name), and hreflang alternates that name one another (with x-default = English) on both sides
for (const path of paths) {
  const lang = langOf(path);
  if (lang === 'en') continue;
  const en = enPath(path);
  if (!pageSet.has(en)) {
    fail('a translated page has no English page', path, en);
    continue;
  }
  const h = h1s.get(path) ?? '';
  if (!SCRIPT[lang].test(h) && h !== h1s.get(en)) fail('translated page: heading is English but not the English page\'s name', path, h.slice(0, 80));
  if (!alternates.has(path)) fail('translated page without hreflang alternates', path);
}
for (const [path, alt] of alternates) {
  // an alias (a project page whose canonical is another record's, in a build where projects have their language
  // copies: SITE_HOSTING=server) carries its canonical page's language versions, not its own address
  const me = info.get(path);
  const self = me?.alias ? me.canonical.slice(SITE.length) : path;
  const en = enPath(self);
  if (alt['x-default'] !== SITE + en) fail('hreflang x-default is not the English page', path, alt['x-default']);
  const own = alt[langOf(path) === 'en' ? 'en-IN' : LANG_TAG[langOf(path)]];
  if (own !== SITE + self) fail('hreflang does not name the page itself', path, own);
  for (const [tag, url] of Object.entries(alt)) {
    const p = url.replace(SITE, '');
    if (!pageSet.has(p)) {
      fail('hreflang names a page that does not exist', path, `${tag} ${url}`);
      continue;
    }
    const back = alternates.get(p);
    if (!back || JSON.stringify(Object.entries(back).sort()) !== JSON.stringify(Object.entries(alt).sort())) fail('hreflang is not reciprocal', path, `${tag} ${p}`);
  }
}
const langs = [...new Set(paths.map(langOf))].filter((l) => l !== 'en');
for (const l of langs) if (!existsSync(join(OUT, 'sitemaps', l + '.xml'))) fail('a language has no sitemap of its own', `/sitemaps/${l}.xml`);

// unique titles and descriptions among the pages that stand for themselves
const own = paths.filter((p) => !info.get(p).alias && !info.get(p).noindex);
const dup = (key) => {
  const m = new Map();
  for (const p of own) {
    const v = info.get(p)[key];
    if (v) m.set(v, [...(m.get(v) ?? []), p]);
  }
  return [...m].filter(([, ps]) => ps.length > 1);
};
// the language versions of one page (hreflang alternates of each other) may share a description or title while a
// string is not translated yet (English for that string only): noted, not failed; different pages never may
const sameEnPage = (ps) => new Set(ps.map(enPath)).size === 1;
for (const [v, ps] of dup('title')) (sameEnPage(ps) ? warn : fail)(sameEnPage(ps) ? 'title shared by the language versions of one page' : 'title shared by several pages', ps.join(' , '), v);
const dupDesc = dup('desc');
for (const [v, ps] of dupDesc) (sameEnPage(ps) ? warn : fail)(sameEnPage(ps) ? 'description shared by the language versions of one page (a string not translated yet)' : 'description shared by several pages', ps.join(' , '), v.slice(0, 90));

// reachability and depth
for (const p of own) if (p !== '/' && !inbound.get(p)) fail('no plain link from any other page', p);
const depth = new Map([['/', 0]]);
for (let queue = ['/']; queue.length; ) {
  const p = queue.shift();
  for (const h of links.get(p) ?? []) if (!depth.has(h)) (depth.set(h, depth.get(p) + 1), queue.push(h));
}
for (const p of own) if (!depth.has(p)) fail('not reachable from the home page by plain links', p);
const depthCount = new Map();
for (const p of own) if (depth.has(p)) depthCount.set(depth.get(p), (depthCount.get(depth.get(p)) ?? 0) + 1);

// sitemap
const inSitemap = new Set();
const sm = [];
if (!existsSync(join(OUT, 'sitemap.xml'))) fail('sitemap.xml missing', '/sitemap.xml');
else {
  const index = readFileSync(join(OUT, 'sitemap.xml'), 'utf8');
  for (const m of index.matchAll(/<loc>([^<]+)<\/loc>/g)) {
    const f = join(OUT, m[1].replace(SITE, ''));
    if (!existsSync(f)) {
      fail('sitemap index names a missing file', m[1]);
      continue;
    }
    const xml = readFileSync(f, 'utf8');
    const urls = [...xml.matchAll(/<url><loc>([^<]+)<\/loc>(?:<lastmod>([^<]+)<\/lastmod>)?<\/url>/g)];
    sm.push({file: m[1].replace(SITE, ''), n: urls.length, bytes: Buffer.byteLength(xml), dated: urls.filter((u) => u[2]).length});
    if (urls.length > 50000 || Buffer.byteLength(xml) > 50 * 1024 * 1024) fail('sitemap file over the 50,000 URL / 50 MB limit', m[1]);
    for (const u of urls) {
      const p = decode(u[1]).replace(SITE, '');
      if (inSitemap.has(p)) fail('URL twice in the sitemap', p);
      inSitemap.add(p);
      if (!pageSet.has(p)) fail('sitemap URL is not a built page', p);
      else if (info.get(p).alias || info.get(p).noindex) fail('sitemap lists an alias or noindex page', p);
      if (u[2] && !/^\d{4}-\d{2}-\d{2}$/.test(u[2])) fail('sitemap lastmod is not a date', p, u[2]);
      if (u[2] && u[2] > new Date().toISOString().slice(0, 10)) fail('sitemap lastmod is in the future', p, u[2]);
    }
  }
  for (const p of own) if (!inSitemap.has(p)) fail('page missing from the sitemap', p);
}
// ---- the file budget and the state & city road pages (round 4)
// Cloudflare Pages refuses more than 20,000 files. The export ships no navigation payloads (one HTML file per page);
// FILE_BUDGET leaves room for the data to grow before anyone has to think about it again: the same number as
// FILE_GUARD in scripts/prepare-i18n.mjs, which fits the translated pages under it (17,500 since 01-Dec-2026, when the
// NH pages and the state & city roads lists got their translated copies; 16,500 before).
// Our own server (SITE_HOSTING=server, docs/deploy-server.md) has no file limit and serves the whole export.
const FILE_BUDGET = ON_SERVER ? Infinity : Number(process.env.FILE_BUDGET ?? 17500);
// the per-project files in scripts/offload.mjs go to R2, not Pages (docs/r2.md)
const inR2 = ON_SERVER ? 0 : offloadedIn(OUT);
files -= inR2;
if (files > FILE_BUDGET) fail(`the export has more than ${FILE_BUDGET} files (Cloudflare Pages stops at 20,000)`, '/', `${files} files`);
let payloads = 0;
(function count(dir) {
  for (const f of readdirSync(dir)) {
    const p = join(dir, f);
    if (statSync(p).isDirectory()) {
      if (!(dir === OUT && SKIP.has(f))) count(p);
    } else if (f === 'index.txt' || /^__next\..*\.txt$/.test(f)) payloads++;
  }
})(OUT);
if (payloads) fail('navigation payload files (index.txt, __next.*.txt) are back in the export', '/', `${payloads} files`);
const roadsFile = join(ROOT, '.data', 'roads.json');
const roads = existsSync(roadsFile) ? JSON.parse(readFileSync(roadsFile, 'utf8')) : {rows: [], states: []};
for (const r of roads.rows) if (!pageSet.has(`/s/${r.id}/`)) fail('a state / city road record has no page', `/s/${r.id}/`);
for (const st of roads.states) if (!pageSet.has(`/highways/state-roads/${st.slug}/`)) fail('a state has state / city road records but no list page', `/highways/state-roads/${st.slug}/`);
if (roads.rows.length && !pageSet.has('/highways/state-roads/')) fail('the state & city roads hub is missing', '/highways/state-roads/');
if (!pageSet.has('/glossary/')) fail('the glossary page is missing', '/glossary/');
// a US$ figure is shown as published: no page may put a rupee figure in the same breath as a converted US$ one
for (const r of roads.rows.filter((x) => x.usd && !x.cr).slice(0, 80)) {
  if (!pageSet.has(`/s/${r.id}/`)) continue;
  const html = readFileSync(join(OUT, 's', r.id, 'index.html'), 'utf8');
  if (!/US\$\s?[\d,.]+ million/.test(html)) fail('a US$-only record does not show its US$ figure', `/s/${r.id}/`);
  if (/US\$\s?[\d,.]+ million\s*\((?:about |≈ ?)?₹/.test(html)) fail('a US$ figure is shown converted to rupees', `/s/${r.id}/`);
}

const robots = existsSync(join(OUT, 'robots.txt')) ? readFileSync(join(OUT, 'robots.txt'), 'utf8') : null;
if (!robots) fail('robots.txt missing', '/robots.txt');
const open = !!robots && !/^Disallow:\s*\/\s*$/m.test(robots);
if (open && !robots.includes(`Sitemap: ${SITE}/sitemap.xml`)) fail('robots.txt is open but does not name the sitemap', '/robots.txt');
const headers = existsSync(join(OUT, '_headers')) ? readFileSync(join(OUT, '_headers'), 'utf8') : '';
// path rules only: the https://…pages.dev host rules (deploy previews) are meant to say noindex
const headerNoindex = /^\s*X-Robots-Tag:.*noindex/im.test(headers.split(/\n\s*\n/).filter((b) => !/^\s*https:\/\/\S*pages\.dev\//m.test(b)).join('\n\n'));

// ---- report
const L = [];
L.push(`SEO audit of ${relative(ROOT, OUT)}/ for ${SITE}`);
L.push(
  ON_SERVER
    ? `${paths.length} pages (${own.length} stand for themselves, ${paths.length - own.length} alias); ${files} files for our own server (SITE_HOSTING=server: no file limit)`
    : `${paths.length} pages (${own.length} stand for themselves, ${paths.length - own.length} alias); ${files} files for Pages, ${inR2} in R2 (Cloudflare Pages limit 20,000; this audit fails above ${FILE_BUDGET})`,
);
if (langs.length) L.push(`languages: English ${paths.filter((p) => langOf(p) === 'en').length} pages; ${langs.map((l) => `${l} ${paths.filter((p) => langOf(p) === l).length}`).join(', ')}; ${alternates.size} pages carry hreflang alternates`);
L.push('');
L.push('page type            pages  title>60  desc>160  JSON-LD');
for (const [k, T] of [...byType].sort()) L.push(`${k.padEnd(20)} ${String(T.n).padStart(5)}  ${String(T.titleLong).padStart(8)}  ${String(T.descLong).padStart(8)}  ${String(T.ld).padStart(7)}`);
L.push('');
L.push('one sample per type');
for (const [k, T] of [...byType].sort()) L.push(`  [${k}] ${T.sample.path}\n     title (${T.sample.title?.length}): ${T.sample.title}\n     description (${T.sample.desc?.length}): ${T.sample.desc}`);
L.push('');
L.push(`sitemap: ${inSitemap.size} URLs in ${sm.length} files: ${sm.map((s) => `${s.file} ${s.n} (${(s.bytes / 1024).toFixed(0)} KB, ${s.dated} dated)`).join('; ')}`);
L.push(`robots.txt: ${robots ? (open ? 'OPEN to crawlers' : 'closed (Disallow: /)') : 'missing'}; _headers X-Robots-Tag noindex: ${headerNoindex ? 'present' : 'absent'}`);
L.push(`click depth from the home page (plain links): ${[...depthCount].sort((a, b) => a[0] - b[0]).map(([d, n]) => `${d}: ${n}`).join(', ')}`);
L.push('');
const total = [...fails.values()].reduce((a, v) => a + v.length, 0);
L.push(total ? `FAIL ${total} in ${fails.size} checks` : 'PASS: every check passed');
for (const [k, v] of fails) L.push(`  FAIL ${k}: ${v.length}`, ...v.slice(0, 12).map((x) => '     ' + x), ...(v.length > 12 ? [`     … ${v.length - 12} more`] : []));
for (const [k, v] of warns) L.push(`  note ${k}: ${v.length}`, ...v.slice(0, 6).map((x) => '     ' + x), ...(v.length > 6 ? [`     … ${v.length - 6} more`] : []));
mkdirSync(join(ROOT, 'seo-audit-out'), {recursive: true});
writeFileSync(join(ROOT, 'seo-audit-out', 'report.txt'), L.join('\n') + '\n');
console.log(L.join('\n'));
process.exitCode = total ? 1 : 0;
