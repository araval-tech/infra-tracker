// Download the real site data (app/public/data: the backend's citizen export, contract 2.x) from the repository's
// public release "data-latest", which the maintainer's daily job refreshes (scripts/publish-data.sh, docs/deploy.md).
// With it, `npm run build` makes the same site as kaamchaluhai.in instead of the sample one from app/fixtures/.
//
//   npm run data:fetch                          from app/: replace app/public/data with the latest bundle
//   node scripts/fetch-data.mjs --check         say what the latest bundle is; download nothing
//   node scripts/fetch-data.mjs --max-age-days=3   refuse a bundle exported more than 3 days ago (the deploy uses this)
//   node scripts/fetch-data.mjs --force         replace app/public/data even if this script did not write it
//   node scripts/fetch-data.mjs --pictures-sha  print the pictures bundle's sha256 ("none": no bundle); download nothing
//   node scripts/fetch-data.mjs --no-pictures   the data only
//   --pictures-cache=<dir>                       where the unpacked pictures are kept (default app/.cache/site-pictures;
//                                                the workflows cache it with actions/cache, keyed by that sha256)
//
// The release holds dated bundles (site-data-<UTC stamp>.tar.zst, a few kept) and a small pointer, site-data.json,
// that names the newest one with its sha256. The pointer moves only after its bundle is fully uploaded and checked, so
// a reader never gets a half-uploaded file; this script checks the sha256 and the file count before it swaps the folder
// in. Needs `tar` on the PATH (Linux, macOS, Windows 10+); Node decompresses zstd and gzip itself.
// The drawn pictures of the highway, corridor and rail cards (contract 2.44: data/projects/*.webp,
// data/rail/projects/*.webp) come in their own bundle, site-pictures-<sha12>.tar with its pointer site-pictures.json,
// refreshed only when they change: after the data, this script takes it from the pictures cache when the cache holds
// that bundle, else downloads it (sha256 and size checked, then every file against the bundle's manifest), and links
// the pictures into app/public/data. No pictures bundle yet: a warning, the data alone.
// Env: DATA_REPO (default araval-tech/infra-tracker), DATA_TAG (default data-latest), DATA_BASE_URL (instead of both).
// The bundle's own description is kept in app/.cache/site-data.json (export time, contract version, sha256).
import {createHash} from 'node:crypto';
import {copyFileSync, createReadStream, createWriteStream, existsSync, linkSync, lstatSync, mkdirSync, readdirSync, readFileSync, renameSync, rmSync, writeFileSync} from 'node:fs';
import {dirname, join} from 'node:path';
import {Readable, Transform} from 'node:stream';
import {pipeline} from 'node:stream/promises';
import {spawn} from 'node:child_process';
import {fileURLToPath} from 'node:url';
import zlib from 'node:zlib';

const ROOT = join(dirname(fileURLToPath(import.meta.url)), '..');
const DEST = join(ROOT, 'public', 'data');
const WORK = join(ROOT, '.cache', 'fetch-data');
const INFO = join(ROOT, '.cache', 'site-data.json');
const REPO = process.env.DATA_REPO ?? 'araval-tech/infra-tracker';
const TAG = process.env.DATA_TAG ?? 'data-latest';
// DATA_BASE_URL: another place that serves the same files (a local copy, for testing this script)
const BASE = process.env.DATA_BASE_URL ?? `https://github.com/${REPO}/releases/download/${TAG}/`;
const args = process.argv.slice(2);
const CHECK = args.includes('--check');
const FORCE = args.includes('--force');
const MAX_AGE = Number(args.find((a) => a.startsWith('--max-age-days='))?.split('=')[1] ?? NaN);
const PICS_SHA = args.includes('--pictures-sha');
const NO_PICS = args.includes('--no-pictures');
const PIC_CACHE = args.find((a) => a.startsWith('--pictures-cache='))?.split('=')[1] ?? join(ROOT, '.cache', 'site-pictures');

const die = (msg) => {
  console.error('fetch-data: ' + msg);
  process.exit(1);
};
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const mb = (n) => (n / 1024 / 1024).toFixed(1) + ' MB';

/** GET with retries; a 404 on the pointer is retried too (the publisher replaces it in one short step) */
async function get(url, what) {
  let last = '';
  for (let attempt = 1; attempt <= 6; attempt++) {
    if (attempt > 1) await sleep(3000 * attempt);
    const res = await fetch(url, {redirect: 'follow', headers: {'User-Agent': 'kaam-chalu-hai-fetch-data'}, signal: AbortSignal.timeout(10 * 60 * 1000)}).catch((e) => ({ok: false, status: 0, statusText: e.message}));
    if (res.ok) return res;
    last = `${res.status} ${res.statusText}`;
  }
  die(`could not download ${what} (${url}): ${last}. Is there a "${TAG}" release with site-data.json? (docs/deploy.md)`);
}

/** the pictures bundle's pointer, or null when the release has none (yet) */
async function picturesPointer() {
  for (let attempt = 1; attempt <= 3; attempt++) {
    if (attempt > 1) await sleep(3000 * attempt);
    const res = await fetch(BASE + 'site-pictures.json', {redirect: 'follow', headers: {'User-Agent': 'kaam-chalu-hai-fetch-data'}, signal: AbortSignal.timeout(60 * 1000)}).catch(() => null);
    if (res?.ok) {
      const p = await res.json().catch(() => null);
      if (p?.format !== 1 || !/^site-pictures-[0-9a-f]{12}\.tar$/.test(p.asset ?? '') || !/^[0-9a-f]{64}$/.test(p.sha256 ?? '')) die('site-pictures.json is not a pictures pointer this script understands (format 1)');
      return p;
    }
    if (res && res.status === 404 && attempt === 3) return null;
  }
  return null;
}

if (PICS_SHA) {
  const p = await picturesPointer();
  console.log(p ? p.sha256 : 'none');
  process.exit(0);
}

/** The pictures (contract 2.44) into app/public/data: from the cache when it holds the pointer's bundle, else
 *  downloaded and checked into the cache first. Pictures of an earlier bundle are taken out. */
async function fetchPictures() {
  if (NO_PICS) return;
  const p = await picturesPointer();
  if (!p) {
    console.warn('fetch-data: warning: the release has no pictures bundle (site-pictures.json); the pages show no drawn pictures');
    return;
  }
  const mark = join(PIC_CACHE, '.bundle.json');
  const cached = existsSync(mark) ? JSON.parse(readFileSync(mark, 'utf8')) : null;
  let manifest;
  if (cached?.sha256 === p.sha256 && existsSync(join(PIC_CACHE, 'pictures.json'))) {
    manifest = JSON.parse(readFileSync(join(PIC_CACHE, 'pictures.json'), 'utf8'));
    console.log(`fetch-data: ${p.asset}: ${p.files} pictures, from the cache (${PIC_CACHE})`);
  } else {
    console.log(`fetch-data: ${p.asset}: ${p.files} pictures, ${mb(p.size)} to download`);
    const work = PIC_CACHE + '.new';
    rmSync(work, {recursive: true, force: true});
    mkdirSync(work, {recursive: true});
    const res = await get(BASE + p.asset, p.asset);
    const h = createHash('sha256');
    let n = 0;
    const tar = spawn('tar', ['-x', '-f', '-', '-C', work], {stdio: ['pipe', 'inherit', 'inherit']});
    const exited = new Promise((ok, fail) => tar.on('close', (code) => (code === 0 ? ok() : fail(new Error(`tar exited with ${code}`)))).on('error', fail));
    await pipeline(
      Readable.fromWeb(res.body),
      new Transform({
        transform(chunk, _enc, done) {
          h.update(chunk);
          n += chunk.length;
          done(null, chunk);
        },
      }),
      tar.stdin,
    ).catch((e) => die(`unpacking ${p.asset} failed: ${e.message}`));
    await exited.catch((e) => die(`unpacking ${p.asset} failed: ${e.message} (is tar installed?)`));
    const sum = h.digest('hex');
    if (sum !== p.sha256 || n !== p.size) die(`${p.asset}: got ${n} bytes with sha256 ${sum}, expected ${p.size} bytes with ${p.sha256}`);
    // every file the manifest names, of its size and sha256, under data/projects or data/rail/projects; nothing else
    manifest = JSON.parse(readFileSync(join(work, 'pictures.json'), 'utf8'));
    const named = new Set(['pictures.json']);
    for (const f of manifest.files ?? []) {
      if (!/^data\/(?:projects|rail\/projects)\/[a-z0-9-]+\.webp$/.test(f.path)) die(`${p.asset}: an unexpected path ${f.path}`);
      const st = lstatSync(join(work, f.path), {throwIfNoEntry: false});
      if (!st?.isFile() || st.size !== f.size) die(`${p.asset}: ${f.path} is missing or not ${f.size} bytes`);
      if (createHash('sha256').update(readFileSync(join(work, f.path))).digest('hex') !== f.sha256) die(`${p.asset}: ${f.path} does not match its sha256`);
      named.add(f.path);
    }
    let extra = 0;
    (function walk(dir, rel) {
      for (const f of readdirSync(dir)) {
        const r = rel ? rel + '/' + f : f;
        const st = lstatSync(join(dir, f));
        if (st.isSymbolicLink()) die(`${p.asset} holds a link (${r}); refusing`);
        if (st.isDirectory()) walk(join(dir, f), r);
        else if (!named.has(r)) extra++;
      }
    })(work, '');
    if (extra || (manifest.files ?? []).length !== p.files) die(`${p.asset}: ${extra} files the manifest does not name, or not the ${p.files} files the pointer says`);
    writeFileSync(join(work, '.bundle.json'), JSON.stringify({...p, fetched_at: new Date().toISOString()}, null, 2) + '\n');
    rmSync(PIC_CACHE, {recursive: true, force: true});
    renameSync(work, PIC_CACHE);
  }
  // into app/public/data: a hard link where the cache is on the same disk, else a copy; earlier pictures out
  const want = new Set(manifest.files.map((f) => f.path.slice('data/'.length)));
  for (const sub of ['projects', join('rail', 'projects')]) {
    const d = join(DEST, sub);
    if (!existsSync(d)) continue;
    for (const f of readdirSync(d)) if (f.endsWith('.webp') && !want.has(join(sub, f).split('\\').join('/'))) rmSync(join(d, f));
  }
  let placed = 0;
  for (const rel of want) {
    const to = join(DEST, rel);
    if (existsSync(to)) rmSync(to);
    mkdirSync(dirname(to), {recursive: true});
    try {
      linkSync(join(PIC_CACHE, 'data', rel), to);
    } catch {
      copyFileSync(join(PIC_CACHE, 'data', rel), to);
    }
    placed++;
  }
  console.log(`fetch-data: ${placed} pictures in app/public/data (${p.asset})`);
}

const pointer = await (await get(BASE + 'site-data.json', 'the pointer')).json().catch(() => die('site-data.json is not JSON'));
if (pointer.format !== 1 || !/^site-data-\d{8}T\d{6}Z\.tar\.(zst|gz)$/.test(pointer.asset ?? '') || !/^[0-9a-f]{64}$/.test(pointer.sha256 ?? ''))
  die('site-data.json is not a bundle pointer this script understands (format 1)');
const ageDays = (Date.now() - Date.parse(pointer.exported_at)) / 864e5;
console.log(`fetch-data: ${pointer.asset}: export of ${pointer.exported_at} (${ageDays.toFixed(1)} days ago), contract ${pointer.contract_version}, ${pointer.files} files, ${mb(pointer.size)} to download`);
if (!Number.isFinite(ageDays)) die('the pointer has no export time');
if (Number.isFinite(MAX_AGE) && ageDays > MAX_AGE)
  die(`the newest bundle is ${ageDays.toFixed(1)} days old, over the limit of ${MAX_AGE} (has the daily job stopped publishing? docs/deploy.md)`);
if (!String(pointer.contract_version).startsWith('2.')) die(`contract ${pointer.contract_version}: this site reads 2.x`);
if (CHECK) {
  const p = NO_PICS ? null : await picturesPointer();
  console.log(p ? `fetch-data: ${p.asset}: ${p.files} pictures, ${mb(p.size)}` : 'fetch-data: no pictures bundle');
  process.exit(0);
}

const had = existsSync(INFO) ? JSON.parse(readFileSync(INFO, 'utf8')) : null;
if (existsSync(DEST) && !had && !FORCE)
  die(`${DEST} exists and was not written by this script (a local export?). Move it away or run with --force.`);
if (had?.sha256 === pointer.sha256 && existsSync(join(DEST, 'index.json')) && !FORCE) {
  console.log('fetch-data: app/public/data already holds this bundle');
  await fetchPictures();
  process.exit(0);
}

if (pointer.asset.endsWith('.zst') && typeof zlib.createZstdDecompress !== 'function') die(`Node ${process.version} cannot read zstd; use Node 24 (.nvmrc)`);

// download, hashing as it arrives
rmSync(WORK, {recursive: true, force: true});
mkdirSync(WORK, {recursive: true});
const file = join(WORK, pointer.asset);
const hash = createHash('sha256');
let bytes = 0;
const res = await get(BASE + pointer.asset, pointer.asset);
await pipeline(
  Readable.fromWeb(res.body),
  new Transform({
    transform(chunk, _enc, done) {
      hash.update(chunk);
      bytes += chunk.length;
      done(null, chunk);
    },
  }),
  createWriteStream(file),
);
const sum = hash.digest('hex');
if (sum !== pointer.sha256 || bytes !== pointer.size) die(`${pointer.asset}: got ${bytes} bytes with sha256 ${sum}, expected ${pointer.size} bytes with ${pointer.sha256}`);

// unpack into a fresh folder: bundle.json + data/
const box = join(WORK, 'x');
mkdirSync(box);
const tar = spawn('tar', ['-x', '-f', '-', '-C', box], {stdio: ['pipe', 'inherit', 'inherit']});
const exited = new Promise((ok, fail) => tar.on('close', (code) => (code === 0 ? ok() : fail(new Error(`tar exited with ${code}`)))).on('error', fail));
await pipeline(createReadStream(file), pointer.asset.endsWith('.zst') ? zlib.createZstdDecompress() : zlib.createGunzip(), tar.stdin).catch((e) => die(`unpacking failed: ${e.message}`));
await exited.catch((e) => die(`unpacking failed: ${e.message} (is tar installed?)`));
rmSync(file);

// what came out must be plain files and folders, as many as the pointer says, with the same export inside
let count = 0;
(function walk(dir) {
  for (const f of readdirSync(dir)) {
    const p = join(dir, f);
    const st = lstatSync(p);
    if (st.isSymbolicLink()) die(`the bundle holds a link (${p}); refusing`);
    if (st.isDirectory()) walk(p);
    else count++;
  }
})(join(box, 'data'));
const inner = JSON.parse(readFileSync(join(box, 'bundle.json'), 'utf8'));
const index = JSON.parse(readFileSync(join(box, 'data', 'index.json'), 'utf8'));
if (count !== pointer.files || inner.exported_at !== pointer.exported_at || index.generated_at !== pointer.exported_at)
  die(`the bundle does not match its pointer (${count} files, export ${index.generated_at}; expected ${pointer.files}, ${pointer.exported_at})`);

// swap it in
const old = join(WORK, 'old');
if (existsSync(DEST)) renameSync(DEST, old);
mkdirSync(dirname(DEST), {recursive: true});
renameSync(join(box, 'data'), DEST);
writeFileSync(INFO, JSON.stringify({...inner, asset: pointer.asset, sha256: pointer.sha256, size: pointer.size, fetched_at: new Date().toISOString()}, null, 2) + '\n');
rmSync(WORK, {recursive: true, force: true});
console.log(`fetch-data: app/public/data is the export of ${pointer.exported_at} (${count} files)`);
await fetchPictures();
console.log('fetch-data: now `npm run build` (docs/deploy.md)');
