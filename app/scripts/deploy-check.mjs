// Checks a production export before it is deployed (scripts/deploy-site.sh runs it; the CI "Site build" job runs it
// with --warn-only on every pull request).
//   node scripts/deploy-check.mjs <out> [--warn-only]
// Refuses (exit 1) when:
//   - out/index.html, 404.html, data/index.json, sitemap.xml or robots.txt is missing;
//   - the files for Pages (all but the R2 folders, scripts/offload.mjs) are over 20,000, or one is over 25 MiB (not
//     for our own server, SITE_HOSTING=server: it serves the whole export and has neither limit);
//   - robots.txt closes the site, or the sitemap names another origin: built without SITE_INDEXABLE=1 / SITE_URL;
//   - the data is older than MAX_DATA_AGE_DAYS (default 3) by out/data/index.json's export time: the daily job has
//     stopped publishing (docs/deploy.md);
//   - the data is older than the live site's (SITE_URL/data/index.json): a deploy never rolls the data back
//     (ALLOW_OLDER_DATA=1 to do it on purpose);
//   - the sitemap lists fewer than MIN_PAGE_RATIO (default 0.9) of the English URLs in the live sitemap: a broken
//     bundle or build lost pages (ALLOW_SHRINK=1 when the drop is meant). English only: a Pages build has fewer
//     translated pages than a server build (SITE_HOSTING), and either may be live while the other deploys.
// --warn-only turns the last three (the data's age and the comparisons with the live site) into warnings.
// When the live site does not answer (down, or blocked from this runner) the two comparisons with it are skipped with
// a warning, so a broken live site can still be fixed by a deploy.
import {existsSync, readFileSync, readdirSync, statSync} from 'node:fs';
import {join, resolve} from 'node:path';
import {OFFLOAD} from './offload.mjs';
import {ON_SERVER, PAGES_FILE_LIMIT} from './hosting.mjs';

const args = process.argv.slice(2);
const OUT = resolve(args.find((a) => !a.startsWith('--')) ?? 'out');
const WARN_ONLY = args.includes('--warn-only');
const SITE = (process.env.SITE_URL ?? 'https://kaamchaluhai.in').replace(/\/$/, '');
const MAX_AGE = Number(process.env.MAX_DATA_AGE_DAYS || 3);
const MIN_RATIO = Number(process.env.MIN_PAGE_RATIO || 0.9);
const UA = {'User-Agent': 'kaam-chalu-hai-deploy-check'};

const problems = []; // [message, soft]
const say = (msg) => console.log('deploy-check: ' + msg);
const fail = (msg) => problems.push([msg, false]);
const soft = (msg) => problems.push([msg, WARN_ONLY]); // data and live-site checks: warnings with --warn-only

const live = async (path, as = 'text') => {
  for (let attempt = 0; attempt < 3; attempt++) {
    if (attempt) await new Promise((r) => setTimeout(r, 3000));
    const res = await fetch(SITE + path, {headers: UA, redirect: 'follow', signal: AbortSignal.timeout(30000)}).catch(() => null);
    if (res?.ok) return as === 'json' ? res.json().catch(() => null) : res.text();
  }
  return null;
};
// English URLs in a sitemap index and its sitemaps, read with `read(path)` (each language's pages are in a sitemap of
// their own, sitemaps/<lang>.xml: left out)
const LANG_SITEMAP = /^\/sitemaps\/(?:hi|bn|mr|te|ta|gu)(?:-\d+)?\.xml$/;
async function urlCount(read) {
  const index = await read('/sitemap.xml');
  if (!index) return null;
  let n = 0;
  for (const m of index.matchAll(/<loc>([^<]+)<\/loc>/g)) {
    const path = new URL(m[1].replace(/&amp;/g, '&')).pathname;
    if (LANG_SITEMAP.test(path)) continue;
    const xml = await read(path);
    if (xml == null) return null;
    n += (xml.match(/<url>/g) ?? []).length;
  }
  return n;
}
const local = (path) => (existsSync(join(OUT, path)) ? readFileSync(join(OUT, path), 'utf8') : null);

for (const f of ['index.html', '404.html', 'data/index.json', 'sitemap.xml', 'robots.txt']) if (!existsSync(join(OUT, f))) fail(`${OUT}/${f} is missing (build incomplete?)`);
if (!problems.length) {
  const ix = JSON.parse(local('data/index.json'));
  const age = (Date.now() - Date.parse(ix.generated_at)) / 864e5;
  say(`data: export of ${ix.generated_at} (${age.toFixed(1)} days old), contract ${ix.contract_version}`);
  if (!(age <= MAX_AGE)) soft(`the data is ${Number.isFinite(age) ? age.toFixed(1) + ' days' : 'of unknown age'} old, over MAX_DATA_AGE_DAYS=${MAX_AGE} (has the daily job stopped publishing?)`);
  const liveIx = await live('/data/index.json', 'json');
  if (!liveIx?.generated_at) say(`warning: could not read ${SITE}/data/index.json; not compared`);
  else {
    say(`live: export of ${liveIx.generated_at}`);
    if (Date.parse(ix.generated_at) < Date.parse(liveIx.generated_at) && process.env.ALLOW_OLDER_DATA !== '1')
      soft(`the data (${ix.generated_at}) is older than the live site's (${liveIx.generated_at}); deploying would roll it back (ALLOW_OLDER_DATA=1 to do that on purpose)`);
  }

  // Cloudflare Pages: at most 20,000 files a deploy and 25 MiB a file (the R2 folders are not uploaded to Pages); our
  // own server takes the whole export and has neither limit
  const skip = new Set(ON_SERVER ? [] : OFFLOAD.map((d) => join(OUT, d)));
  let pagesFiles = 0;
  const big = [];
  (function walk(dir) {
    for (const f of readdirSync(dir)) {
      const p = join(dir, f);
      if (skip.has(p)) continue;
      const st = statSync(p);
      if (st.isDirectory()) walk(p);
      else (pagesFiles++, st.size > 25 * 1024 * 1024 && big.push(p));
    }
  })(OUT);
  if (ON_SERVER) say(`server: ${pagesFiles} files for our own server (SITE_HOSTING=server: no file limit)`);
  else {
    say(`pages: ${pagesFiles} files for Cloudflare Pages (limit 20,000)`);
    if (pagesFiles > PAGES_FILE_LIMIT) fail(`${pagesFiles} files for Pages, over its limit of 20,000`);
    if (big.length) fail(`files over 25 MiB: ${big.slice(0, 5).join(', ')}`);
  }

  const robots = local('robots.txt');
  if (/^Disallow:\s*\/\s*$/m.test(robots)) fail('robots.txt closes the site to search engines (build with SITE_INDEXABLE=1)');
  const firstLoc = /<loc>([^<]+)<\/loc>/.exec(local('sitemap.xml'))?.[1] ?? '';
  if (!firstLoc.startsWith(SITE + '/')) fail(`the sitemap names ${firstLoc || 'nothing'}, not ${SITE} (build with SITE_URL=${SITE})`);
  const mine = await urlCount(async (p) => local(p));
  const theirs = await urlCount((p) => live(p));
  if (mine == null) fail('the sitemap names a sitemap file that is not in the export');
  else if (theirs == null) say(`sitemap: ${mine} English URLs; warning: could not read the live sitemap; not compared`);
  else {
    say(`sitemap: ${mine} English URLs, live ${theirs} (${theirs ? ((100 * mine) / theirs).toFixed(1) : '-'}%)`);
    if (mine < MIN_RATIO * theirs && process.env.ALLOW_SHRINK !== '1')
      soft(`the sitemap lists ${mine} English URLs, under ${MIN_RATIO * 100}% of the live ${theirs}: pages were lost (ALLOW_SHRINK=1 if that is meant)`);
  }
}

for (const [msg, warning] of problems) console.error(`deploy-check: ${warning ? 'warning' : 'REFUSED'}: ${msg}`);
if (problems.some(([, warning]) => !warning)) process.exit(1);
if (!problems.length) say('ok');
