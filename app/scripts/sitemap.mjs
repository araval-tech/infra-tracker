// After `next build` (and postbuild): write the sitemaps and robots.txt into the export (docs/seo.md).
//
//   out/sitemap.xml            the sitemap index
//   out/sitemaps/<type>.xml    one per page type, split again before 45,000 URLs or 45 MB (limits: 50,000 / 50 MB)
//   out/robots.txt             SITE_INDEXABLE=1: allow crawling and name the sitemap index
//                              otherwise (the default): "Disallow: /" — the site stays closed to search engines
//
// A URL is listed only if its built page names itself as canonical and is not marked noindex, so the sitemap can
// never name a page that does not exist or an alias. lastmod is the record's last real change (.data/seo.json, from
// scripts/prepare-seo.mjs); list and index pages, which are rebuilt from each data pull, carry the data date.
//
// usage: SITE_URL=https://kaamchaluhai.in [SITE_INDEXABLE=1] node scripts/sitemap.mjs [outDir]
import {readFileSync, writeFileSync, readdirSync, statSync, mkdirSync, rmSync, existsSync} from 'node:fs';
import {join, dirname, relative, sep} from 'node:path';
import {fileURLToPath} from 'node:url';
import {offloadedIn} from './offload.mjs';
import {ON_SERVER, PAGES_FILE_LIMIT} from './hosting.mjs';

const ROOT = join(dirname(fileURLToPath(import.meta.url)), '..');
const OUT = join(ROOT, process.argv[2] ?? process.env.EXPORT_DIR ?? 'out');
const SITE = (process.env.SITE_URL ?? 'http://localhost:4173').replace(/\/$/, '');
const INDEXABLE = process.env.SITE_INDEXABLE === '1';
const MAX_URLS = 45000;
const MAX_BYTES = 45 * 1024 * 1024;

if (INDEXABLE && !/^https:\/\/[^/]+$/.test(SITE)) throw new Error(`sitemap: SITE_INDEXABLE=1 needs SITE_URL set to the public https origin (got "${SITE}")`);

const seo = existsSync(join(ROOT, '.data', 'seo.json')) ? JSON.parse(readFileSync(join(ROOT, '.data', 'seo.json'), 'utf8')) : {lastmod: {}, as_of: null};
const meta = JSON.parse(readFileSync(join(ROOT, '.data', 'meta.json'), 'utf8'));

const SKIP = new Set(['_next', 'data', 'd', 'vendor', 'og', 'geo', 'sitemaps', '404', '_not-found']);
const pages = [];
(function walk(dir) {
  for (const f of readdirSync(dir)) {
    const p = join(dir, f);
    if (statSync(p).isDirectory()) {
      if (!(dir === OUT && SKIP.has(f))) walk(p);
    } else if (f === 'index.html') pages.push('/' + relative(OUT, dir).split(sep).join('/') + (dir === OUT ? '' : '/'));
  }
})(OUT);

// each language's pages in a sitemap of their own (app/[lang]/: /hi/…, /ta/…), before the English page types
const LANGS = ['hi', 'bn', 'mr', 'te', 'ta', 'gu'];
const TYPES = [
  ...LANGS.map((l) => [l, new RegExp('^/' + l + '/')]),
  ['highway-projects', /^\/p\//],
  ['corridors', /^\/c\//],
  ['rail-projects', /^\/r\//],
  ['metro-lines', /^\/m\//],
  ['state-city-roads', /^\/s\//],
  ['pages', /./], // home, about, the indexes and every list page
];
const esc = (s) => s.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;').replace(/'/g, '&apos;');
const groups = new Map(TYPES.map(([k]) => [k, []]));
let skipped = 0;
for (const path of pages.sort()) {
  const html = readFileSync(join(OUT, path, 'index.html'), 'utf8');
  const canonical = /<link rel="canonical" href="([^"]+)"/.exec(html)?.[1];
  const noindex = /<meta name="robots" content="[^"]*noindex/.test(html);
  if (noindex || canonical !== SITE + path) {
    skipped++;
    continue;
  }
  const record = seo.lastmod[path];
  const lastmod = record ?? (path === '/about/' ? null : meta.as_of);
  groups.get(TYPES.find(([, re]) => re.test(path))[0]).push({loc: SITE + path, lastmod});
}

rmSync(join(OUT, 'sitemaps'), {recursive: true, force: true});
mkdirSync(join(OUT, 'sitemaps'), {recursive: true});
const files = [];
for (const [name, urls] of groups) {
  if (!urls.length) continue;
  // a translated page has no record of its own: its English page's lastmod (the facts are the same)
  if (LANGS.includes(name)) for (const u of urls) u.lastmod = seo.lastmod[u.loc.slice(SITE.length + name.length + 1)] ?? u.lastmod;
  const chunks = [];
  let cur = [], bytes = 0;
  for (const u of urls) {
    const row = `<url><loc>${esc(u.loc)}</loc>${u.lastmod ? `<lastmod>${u.lastmod}</lastmod>` : ''}</url>\n`;
    if (cur.length >= MAX_URLS || bytes + row.length > MAX_BYTES) (chunks.push(cur), (cur = []), (bytes = 0));
    cur.push({...u, row});
    bytes += Buffer.byteLength(row);
  }
  chunks.push(cur);
  chunks.forEach((chunk, i) => {
    const file = `sitemaps/${name}${chunks.length > 1 ? '-' + (i + 1) : ''}.xml`;
    writeFileSync(join(OUT, file), `<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n${chunk.map((u) => u.row).join('')}</urlset>\n`);
    files.push({file, n: chunk.length, lastmod: chunk.map((u) => u.lastmod).filter(Boolean).sort().pop() ?? null});
  });
}
writeFileSync(
  join(OUT, 'sitemap.xml'),
  `<?xml version="1.0" encoding="UTF-8"?>\n<sitemapindex xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n${files.map((f) => `<sitemap><loc>${esc(SITE + '/' + f.file)}</loc>${f.lastmod ? `<lastmod>${f.lastmod}</lastmod>` : ''}</sitemap>\n`).join('')}</sitemapindex>\n`,
);
writeFileSync(
  join(OUT, 'robots.txt'),
  INDEXABLE
    ? `# Kaam Chalu Hai: open to all crawlers.\nUser-agent: *\nAllow: /\nDisallow: /api/\n\nSitemap: ${SITE}/sitemap.xml\n`
    : `# Not launched: closed to all crawlers. Build with SITE_INDEXABLE=1 to open (docs/seo.md).\nUser-agent: *\nDisallow: /\n`,
);

let total = 0;
(function count(dir) {
  for (const f of readdirSync(dir)) statSync(join(dir, f)).isDirectory() ? count(join(dir, f)) : total++;
})(OUT);
// the per-project and per-tender files are served from R2 (scripts/offload.mjs): only the rest goes to Pages; our own
// server (SITE_HOSTING=server) serves the whole export and has no file limit
const inR2 = ON_SERVER ? 0 : offloadedIn(OUT);
const where = ON_SERVER ? 'for our own server' : `${total - inR2} for Pages, ${inR2} for R2`;
console.log(`sitemap: ${files.reduce((a, f) => a + f.n, 0)} URLs in ${files.length} files (${files.map((f) => `${f.file.replace('sitemaps/', '')} ${f.n}`).join(', ')}); ${skipped} pages left out (alias or noindex); robots.txt ${INDEXABLE ? 'OPEN, names the sitemap' : 'closed (SITE_INDEXABLE is off)'}; ${total} files in the export (${where})`);
if (!ON_SERVER && total - inR2 > PAGES_FILE_LIMIT) {
  console.error("sitemap: the export is over Cloudflare Pages' 20,000-file limit");
  process.exitCode = 1;
}
