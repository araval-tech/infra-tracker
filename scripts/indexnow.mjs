#!/usr/bin/env node
// IndexNow: tell Bing, Yandex, Seznam, Naver and the other IndexNow search engines which pages changed, right after a
// deploy (docs/seo.md). Google does not read IndexNow; it uses the sitemap.
//
//   node scripts/indexnow.mjs [--dry-run] [--all] [outDir=app/out]
//
// What is sent: the site's host, the key, and the list of changed page addresses. Nothing else.
// "Changed" = a project, corridor, rail, metro-line or road page whose <lastmod> in the built sitemap differs from the
// one remembered from the last successful run (data/indexnow/last.json), or that is new; the home page and /changes/
// go with them. List pages are rebuilt daily and are sent only on the first run and with --all.
// The first run sends every page once.
// The key is the name of the one 32-hex-character .txt file in app/public/ (served at https://<host>/<key>.txt).
// Fails soft: any problem is printed and the exit code stays 0, so the daily job never fails because of this.
import {readFileSync, writeFileSync, readdirSync, existsSync, mkdirSync} from 'node:fs';
import {join, dirname} from 'node:path';
import {fileURLToPath} from 'node:url';

const ROOT = join(dirname(fileURLToPath(import.meta.url)), '..');
const args = process.argv.slice(2);
const DRY = args.includes('--dry-run');
const ALL = args.includes('--all');
const OUT = join(ROOT, args.find((a) => !a.startsWith('--')) ?? 'app/out');
const STATE = join(ROOT, 'data', 'indexnow', 'last.json');
const ENDPOINT = 'https://api.indexnow.org/indexnow';
const MAX = 10000; // per request, by the protocol

try {
  const key = readdirSync(join(ROOT, 'app', 'public')).map((f) => /^([0-9a-f]{32})\.txt$/.exec(f)?.[1]).find(Boolean);
  if (!key) throw new Error('no key file (app/public/<32 hex>.txt)');
  if (!existsSync(join(OUT, key + '.txt')) || readFileSync(join(OUT, key + '.txt'), 'utf8').trim() !== key) throw new Error(`the export has no ${key}.txt with the key in it`);
  const robots = existsSync(join(OUT, 'robots.txt')) ? readFileSync(join(OUT, 'robots.txt'), 'utf8') : '';
  if (/^Disallow:\s*\/\s*$/m.test(robots)) throw new Error('robots.txt closes the site: nothing to announce');
  const index = readFileSync(join(OUT, 'sitemap.xml'), 'utf8');
  const now = {};
  let host = null;
  for (const m of index.matchAll(/<loc>([^<]+)<\/loc>/g)) {
    const u = new URL(m[1].replace(/&amp;/g, '&'));
    host ??= u.host;
    const xml = readFileSync(join(OUT, u.pathname), 'utf8');
    for (const x of xml.matchAll(/<url><loc>([^<]+)<\/loc>(?:<lastmod>([^<]+)<\/lastmod>)?<\/url>/g)) now[x[1].replace(/&amp;/g, '&')] = x[2] ?? '';
  }
  const urls = Object.keys(now);
  if (!host || !urls.length) throw new Error('the sitemap lists no pages');
  if (!/^[a-z0-9.-]+\.[a-z]{2,}$/.test(host)) throw new Error(`the sitemap is for "${host}", not a public host (build with SITE_URL)`);
  const last = existsSync(STATE) ? JSON.parse(readFileSync(STATE, 'utf8')) : null;
  // record pages carry the date of their own last change; list pages carry the data date (see the top of the file)
  const isRecord = (u) => /\/(p|c|r|m|s)\/[^/]+\/$/.test(new URL(u).pathname);
  const changed = ALL || !last ? urls : urls.filter((u) => isRecord(u) && last.urls?.[u] !== now[u]);
  const home = `https://${host}/`;
  const send = (changed.length && !ALL && last ? [home, `https://${host}/changes/`, ...changed] : changed).filter((u, i, a) => a.indexOf(u) === i && u in now).slice(0, MAX);
  console.log(`indexnow: ${urls.length} pages in the sitemap, ${send.length} to announce (${!last ? 'first run: all' : ALL ? '--all' : 'changed since ' + last.at})${changed.length > MAX ? `; capped at ${MAX}` : ''}`);
  if (!send.length) process.exit(0);
  if (DRY) {
    console.log('indexnow: dry run, nothing sent. First few:\n  ' + send.slice(0, 8).join('\n  '));
    process.exit(0);
  }
  // the key file must be live, or the engines reject the list (and would for 24 h)
  const live = await fetch(`https://${host}/${key}.txt`, {redirect: 'error'}).then((r) => (r.ok ? r.text() : ''), () => '');
  if (live.trim() !== key) throw new Error(`https://${host}/${key}.txt is not live yet (deploy first)`);
  const res = await fetch(ENDPOINT, {method: 'POST', headers: {'Content-Type': 'application/json; charset=utf-8'}, body: JSON.stringify({host, key, keyLocation: `https://${host}/${key}.txt`, urlList: send}), signal: AbortSignal.timeout(30000)});
  if (res.status !== 200 && res.status !== 202) throw new Error(`IndexNow answered ${res.status} ${(await res.text()).slice(0, 200)}`);
  mkdirSync(dirname(STATE), {recursive: true});
  writeFileSync(STATE, JSON.stringify({at: new Date().toISOString().slice(0, 10), host, urls: now}));
  console.log(`indexnow: ${send.length} addresses accepted (${res.status})`);
} catch (e) {
  console.log(`indexnow: skipped: ${e.message}`);
}
