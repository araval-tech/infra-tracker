// Keep the R2 bucket in step with the export, for the folders in scripts/offload.mjs (docs/r2.md).
//   node scripts/r2-sync.mjs push <out> <stage>   upload new and changed files to R2, then make <stage>: <out> without
//                                                  those folders (hard links, so nothing is copied) for the Pages deploy
//   node scripts/r2-sync.mjs check <site>          after the Pages deploy: a few offloaded files answer 200 on <site>
//   node scripts/r2-sync.mjs prune <out>           then delete objects that are no longer in <out>
//   node scripts/r2-sync.mjs seed [site]           once: copy this machine's manifest to R2 (see "The manifest" below)
//   node scripts/r2-sync.mjs verify [site] [n]     compare n random manifest entries with the live objects' ETags
//   node scripts/r2-sync.mjs lock | renew | unlock the deploy lease (below; scripts/deploy-site.sh holds it per deploy)
// What is in the bucket is remembered as key -> md5 (the manifest), so a run uploads only what changed. Pushing never
// deletes: old pages that are still cached keep working until prune runs after the new deploy is live. Prune refuses to
// delete more than PRUNE_MAX objects (or PRUNE_SHARE of the build, if more) at once (a broken build must not empty the bucket) and deletes PRUNE_PARALLEL at a
// time.
//
// The manifest. Its shared copy is the object _deploy/r2-manifest.json in the bucket itself (R2_MANIFEST_KEY), so every
// deployer reads the same one: push reads it first, then writes it
// back after every batch; prune writes it before and after deleting. .cache/r2-manifest.json is the working copy. The
// manifest never claims an object that may be missing: uploads are recorded after they succeed, and keys about to be
// deleted are first marked "deleting" (re-uploaded if built again, deleted again by the next prune).
// No copy in R2: push uses the working copy if there is one (the machine that deployed before) and writes it to R2;
// with no copy at all it refuses, because it would upload every file again (about 29,000, hours of API calls), unless
// R2_FULL_UPLOAD=1. Only the holder of the deploy lease (_deploy/lock.json, below) reads and writes it. The middleware
// never serves _deploy/ (functions/_middleware.js).
//
// Login: locally wrangler runs with the Araval login only (XDG_CONFIG_HOME=~/.config/araval-cf; any CLOUDFLARE_API_TOKEN
// in the environment is dropped), like scripts/deploy-site.sh. In GitHub Actions (or CF_AUTH=token) it uses
// CLOUDFLARE_API_TOKEN + CLOUDFLARE_ACCOUNT_ID instead, and refuses an account other than ACCOUNT_ID.
// DRY_RUN=1: everything except writes to Cloudflare (no upload, no delete, no manifest or lease written); reads still
// happen. R2_STATE=local: the _deploy/ objects (manifest copy, lease) live in .cache/r2-state/ (offline tests).
import {createHash, randomUUID} from 'node:crypto';
import {hostname} from 'node:os';
import {readFileSync, writeFileSync, existsSync, mkdirSync, readdirSync, statSync, rmSync, linkSync, renameSync} from 'node:fs';
import {join, dirname, relative, extname, sep, resolve} from 'node:path';
import {spawnSync, spawn} from 'node:child_process';
import {fileURLToPath} from 'node:url';
import {OFFLOAD, BUCKET, TYPES} from './offload.mjs';

const ROOT = join(dirname(fileURLToPath(import.meta.url)), '..');
const CACHE = join(ROOT, '.cache');
const MANIFEST = join(CACHE, 'r2-manifest.json');
const REMOTE_KEY = process.env.R2_MANIFEST_KEY ?? '_deploy/r2-manifest.json';
const DRY = process.env.DRY_RUN === '1';
const SITE = process.env.SITE_URL ?? 'https://kaamchaluhai.in';
const ACCOUNT_ID = 'f9fcd80ec9fe59254877a684452eb5ee';
const WRANGLER = 'wrangler@4.168.0';
const TOKEN_AUTH = (process.env.CF_AUTH ?? (process.env.GITHUB_ACTIONS === 'true' ? 'token' : 'login')) === 'token';
const DELETING = 'deleting'; // manifest value of a key whose object is being deleted
// Prune refuses above this many deletions at once (a broken build must not empty the bucket). A day removes the tender
// details that left the 60-day window (tender_export.CLOSED_DAYS: as many as close in a day, 600 to 1,200 on a
// working day in Nov-2026) plus a few project files and share images; a broken build would remove 20,000 or more.
const PRUNE_MAX = Number(process.env.PRUNE_MAX ?? 3000);
// ... or this share of the offloaded files built, whichever is more: FreeTender's tenders (Dec-2026) turn over a few
// thousand detail pages a day, and a prune skipped after a failed deploy doubles the next one; a broken build that
// drops the tender details (28,000 or more) is still refused
const PRUNE_SHARE = Number(process.env.PRUNE_SHARE ?? 0.15);
const PRUNE_PARALLEL = Number(process.env.PRUNE_PARALLEL ?? 6); // deletions in flight (one wrangler call each)
const PACE_S = Number(process.env.PACE_S ?? 60); // seconds per batch of 200 uploads
const VERIFY_SAMPLE = Number(process.env.VERIFY_SAMPLE ?? 40); // manifest entries checked against the live ETags per push

const die = (msg) => {
  console.error('r2-sync: ' + msg);
  process.exit(1);
};

function walk(dir, out = []) {
  if (!existsSync(dir)) return out;
  for (const f of readdirSync(dir)) {
    const p = join(dir, f);
    if (statSync(p).isDirectory()) walk(p, out);
    else out.push(p);
  }
  return out;
}

const keyOf = (root, file) => relative(root, file).split(sep).join('/');
const md5 = (file) => createHash('md5').update(readFileSync(file)).digest('hex');
const isSum = (v) => /^[0-9a-f]{32}$/.test(v);
const present = (m) => Object.keys(m).filter((k) => isSum(m[k])); // keys the manifest says are in the bucket
const readManifest = () => (existsSync(MANIFEST) ? JSON.parse(readFileSync(MANIFEST, 'utf8')) : {});
const writeManifest = (m) => {
  mkdirSync(CACHE, {recursive: true});
  writeFileSync(MANIFEST + '.tmp', JSON.stringify(m, Object.keys(m).sort(), 0) + '\n');
  renameSync(MANIFEST + '.tmp', MANIFEST);
};

function wranglerEnv() {
  const env = {...process.env, WRANGLER_SEND_METRICS: 'false'};
  delete env.CLOUDFLARE_API_KEY;
  delete env.CLOUDFLARE_EMAIL;
  if (TOKEN_AUTH) {
    if (!env.CLOUDFLARE_API_TOKEN) die('CLOUDFLARE_API_TOKEN is not set (GitHub environment "production", docs/deploy.md)');
    if (env.CLOUDFLARE_ACCOUNT_ID !== ACCOUNT_ID) die(`CLOUDFLARE_ACCOUNT_ID is not the Araval account this repository deploys to (${ACCOUNT_ID})`);
    return env;
  }
  delete env.CLOUDFLARE_API_TOKEN;
  return {...env, XDG_CONFIG_HOME: join(process.env.HOME, '.config/araval-cf'), CLOUDFLARE_ACCOUNT_ID: ACCOUNT_ID};
}
/** wrangler, asynchronously (prune runs several at once) */
function wranglerAsync(args) {
  return new Promise((done) => {
    const p = spawn('npx', ['--yes', WRANGLER, ...args], {cwd: ROOT, env: wranglerEnv(), stdio: ['ignore', 'pipe', 'pipe']});
    let out = '';
    p.stdout.on('data', (d) => (out += d));
    p.stderr.on('data', (d) => (out += d));
    p.on('close', (code) => done({ok: code === 0, out}));
    p.on('error', (e) => done({ok: false, out: String(e)}));
  });
}

function wrangler(args) {
  const r = spawnSync('npx', ['--yes', WRANGLER, ...args], {cwd: ROOT, env: wranglerEnv(), stdio: ['ignore', 'pipe', 'pipe'], encoding: 'utf8'});
  return {ok: r.status === 0, out: (r.stdout ?? '') + (r.stderr ?? '')};
}
const sleep = (s) => spawnSync('sleep', [String(Math.ceil(s))]);

// ---------------------------------------------------------------- the deploy's own state: _deploy/ in the bucket
// R2_STATE=local keeps those objects in .cache/r2-state/ instead (offline tests of the manifest and the lease)
const STATE_DIR = process.env.R2_STATE === 'local' ? join(CACHE, 'r2-state') : null;

/** an object under _deploy/ as text, or null when there is none; dies on any other error (never guesses "missing") */
function getState(key) {
  if (STATE_DIR) return existsSync(join(STATE_DIR, key)) ? readFileSync(join(STATE_DIR, key), 'utf8') : null;
  const tmp = join(CACHE, 'r2-get.tmp');
  mkdirSync(CACHE, {recursive: true});
  for (let attempt = 1; ; attempt++) {
    rmSync(tmp, {force: true});
    const r = wrangler(['r2', 'object', 'get', `${BUCKET}/${key}`, '--remote', '--file', tmp]);
    const text = r.ok ? readFileSync(tmp, 'utf8') : null;
    rmSync(tmp, {force: true}); // on a miss wrangler leaves an empty file behind
    if (r.ok) return text;
    if (/specified key does not exist/i.test(r.out)) return null;
    if (attempt >= 3) die(`could not read ${BUCKET}/${key}:\n${r.out.slice(-1000)}`);
    sleep(20 * attempt);
  }
}

/** write `file` to an object under _deploy/, or delete it (file = null); never in a dry run */
function setState(key, file, note = '') {
  if (DRY) return;
  if (STATE_DIR) {
    const p = join(STATE_DIR, key);
    mkdirSync(dirname(p), {recursive: true});
    if (file) writeFileSync(p, readFileSync(file));
    else rmSync(p, {force: true});
    return;
  }
  const args = file
    ? ['r2', 'object', 'put', `${BUCKET}/${key}`, '--remote', '--file', file, '--ct', 'application/json', '--cc', 'no-store']
    : ['r2', 'object', 'delete', `${BUCKET}/${key}`, '--remote'];
  for (let attempt = 1; ; attempt++) {
    const r = wrangler(args);
    if (r.ok || (!file && /does not exist|not found/i.test(r.out))) return;
    if (attempt >= 3) die(`could not ${file ? 'write' : 'delete'} ${BUCKET}/${key}${note}:\n${r.out.slice(-1000)}`);
    sleep(20 * attempt);
  }
}

// The deploy lease, _deploy/lock.json: one deployer at a time touches the bucket and the manifest, whether it is the
// GitHub workflow or this machine. scripts/deploy-site.sh takes it before its first write (DEPLOY_LOCK_ID names the
// holder), every manifest save renews it, and it is released when the deploy ends; a holder that dies leaves it to
// expire LOCK_TTL_MIN after its last renewal. Another deployer waits up to LOCK_WAIT_MIN for it, then refuses. R2 has
// no compare-and-set through wrangler, so taking it is write, wait LOCK_SETTLE_S, read back: of two deployers that
// write at the same moment, the one whose write did not stick sees the other's and waits.
const LOCK_KEY = '_deploy/lock.json';
const LOCK_TTL_MIN = Number(process.env.LOCK_TTL_MIN ?? 30);
const LOCK_WAIT_MIN = Number(process.env.LOCK_WAIT_MIN ?? 30);
const LOCK_SETTLE_S = Number(process.env.LOCK_SETTLE_S ?? 15);
const OWNER = process.env.GITHUB_RUN_ID ? `GitHub Actions run ${process.env.GITHUB_RUN_ID}` : `local deploy on ${hostname()}`;
let LOCK_ID = process.env.DEPLOY_LOCK_ID ?? '';

function readLease() {
  try {
    return JSON.parse(getState(LOCK_KEY) ?? 'null');
  } catch {
    return null; // unreadable: treated as free
  }
}
const heldByOther = (l) => l && l.id !== LOCK_ID && Date.parse(l.expires) > Date.now();
function writeLease(since) {
  const tmp = join(CACHE, 'lock.tmp');
  mkdirSync(CACHE, {recursive: true});
  writeFileSync(tmp, JSON.stringify({id: LOCK_ID, owner: OWNER, since, expires: new Date(Date.now() + LOCK_TTL_MIN * 60e3).toISOString()}));
  setState(LOCK_KEY, tmp);
  rmSync(tmp, {force: true});
}
function lock() {
  if (!LOCK_ID) die('lock: DEPLOY_LOCK_ID is not set');
  const until = Date.now() + LOCK_WAIT_MIN * 60e3;
  for (;;) {
    const l = readLease();
    if (heldByOther(l)) {
      if (DRY) return console.log(`r2-sync: dry run; another deploy holds the lease (${l.owner}, since ${l.since}): a real deploy would wait for it`);
      if (Date.now() > until) die(`another deploy holds the lease (${l.owner}, since ${l.since}, until ${l.expires}); not deploying`);
      console.log(`r2-sync: waiting for the deploy lease (${l.owner}, since ${l.since})`);
      sleep(30);
      continue;
    }
    if (DRY) return console.log('r2-sync: dry run; the deploy lease is free (not taken)');
    writeLease(new Date().toISOString());
    sleep(LOCK_SETTLE_S);
    if (readLease()?.id === LOCK_ID) return console.log(`r2-sync: deploy lease taken (${OWNER}; renewed as the deploy goes)`);
    console.log('r2-sync: another deploy wrote the lease at the same moment; waiting');
  }
}
/** before every write: still ours? (renews it) */
function renew() {
  if (!LOCK_ID || DRY) return;
  const l = readLease();
  if (l?.id !== LOCK_ID) die(`lost the deploy lease${l ? ` to ${l.owner} (since ${l.since})` : ''}; stopping before writing anything else`);
  writeLease(l.since);
}
function unlock() {
  if (!LOCK_ID || DRY) return;
  const l = readLease();
  if (l?.id !== LOCK_ID) return console.log(`r2-sync: the deploy lease is not this deploy's (${l ? l.owner : 'none'}); left as it is`);
  setState(LOCK_KEY, null);
  console.log('r2-sync: deploy lease released');
}
/** push / prune / seed run inside a lease: deploy-site.sh's, or their own when run by hand */
async function withLease(fn) {
  if (LOCK_ID || DRY) return fn();
  LOCK_ID = randomUUID();
  lock();
  try {
    return await fn();
  } finally {
    unlock();
  }
}

// ---------------------------------------------------------------- the manifest's copy in R2
function getRemote() {
  const text = getState(REMOTE_KEY);
  if (text == null) return null;
  let m;
  try {
    m = JSON.parse(text);
  } catch (e) {
    die(`${REMOTE_KEY} is not JSON (${e.message}); delete it and seed again (docs/r2.md)`);
  }
  if (!m || typeof m !== 'object' || Array.isArray(m)) die(`${REMOTE_KEY} is not a manifest`);
  return m;
}

/** working copy + R2 copy (only while holding the lease) */
function saveManifest(m) {
  if (DRY) return;
  writeManifest(m);
  renew();
  setState(REMOTE_KEY, MANIFEST, ' (the uploads are done; the next run uploads them again)');
}

/** the manifest to start from: R2's copy, else this machine's working copy, else (R2_FULL_UPLOAD=1) none */
function loadManifest() {
  const remote = getRemote();
  if (remote) {
    writeManifest(remote); // the working copy check and prune read in the same deploy (a local file, also in a dry run)
    return {manifest: remote, from: STATE_DIR ? `the local state copy (R2_STATE=local)` : `R2 (${REMOTE_KEY})`};
  }
  if (existsSync(MANIFEST)) return {manifest: readManifest(), from: 'this machine (none in R2 yet; this run writes it there)', seed: true};
  if (process.env.R2_FULL_UPLOAD === '1') return {manifest: {}, from: 'nothing (R2_FULL_UPLOAD=1: every file is uploaded)', seed: true};
  die(
    `no manifest in R2 (${BUCKET}/${REMOTE_KEY}) and no working copy (${MANIFEST}). Pushing now would upload every file ` +
      'again (about 29,000, hours of API calls). Seed it once from the machine that deployed last: ' +
      '`node app/scripts/r2-sync.mjs seed` (docs/deploy.md). If the manifest is really lost, run with R2_FULL_UPLOAD=1.',
  );
}

// ---------------------------------------------------------------- live checks
const urlOf = (site, key) => site.replace(/\/$/, '') + '/' + key.split('/').map(encodeURIComponent).join('/');
const UA = {'User-Agent': 'kaam-chalu-hai-deploy-check'};

/** n random entries of the manifest against the live objects: R2's ETag is the md5 of a single-part upload */
async function sample(manifest, site, n) {
  const keys = present(manifest);
  const pick = new Set();
  while (pick.size < Math.min(n, keys.length)) pick.add(keys[Math.floor(Math.random() * keys.length)]);
  const bad = [];
  let ok = 0, unknown = 0;
  const queue = [...pick];
  await Promise.all(
    Array.from({length: 8}, async () => {
      while (queue.length) {
        const key = queue.pop();
        // a unique query string misses the edge cache, so the ETag is R2's own (functions/_middleware.js answers HEAD
        // from R2); a plain HEAD can be answered by a cached copy that predates the last upload of that file
        const fresh = `${urlOf(site, key)}?verify=${Date.now().toString(36)}${Math.random().toString(36).slice(2, 8)}`;
        const res = await fetch(fresh, {method: 'HEAD', headers: UA, signal: AbortSignal.timeout(20000)}).catch(() => null);
        const etag = (res?.headers.get('etag') ?? '').replace(/^W\//, '').replace(/"/g, '');
        if (res?.status === 404) bad.push(`${key}: missing`);
        else if (res?.status !== 200 || !isSum(etag)) unknown++; // blocked, down, or a multipart ETag: cannot tell
        else if (etag !== manifest[key]) bad.push(`${key}: manifest ${manifest[key]}, live ${etag}`);
        else ok++;
      }
    }),
  );
  return {checked: pick.size, ok, unknown, bad};
}

async function verify(site = SITE, n = VERIFY_SAMPLE, manifest = readManifest()) {
  if (!present(manifest).length || n <= 0) return;
  const s = await sample(manifest, site, n);
  if (s.bad.length)
    die(
      `the manifest disagrees with the bucket for ${s.bad.length} of ${s.checked} sampled objects:\n  ${s.bad.slice(0, 5).join('\n  ')}\n` +
        'Something wrote to R2 without the shared manifest (an old copy of scripts/deploy-site.sh?). See docs/r2.md, "When something goes wrong".',
    );
  console.log(`r2-sync: ${s.ok} of ${s.checked} sampled manifest entries match the live objects${s.unknown ? ` (${s.unknown} could not be checked)` : ''}`);
}

// the offloaded files of an export: key -> path
function offloaded(out) {
  const files = new Map();
  for (const d of OFFLOAD) for (const f of walk(join(out, d))) files.set(keyOf(out, f), f);
  return files;
}

async function push(out, stage) {
  if (!out || !stage) die('usage: push <out> <stage>');
  out = resolve(out);
  stage = resolve(stage);
  if (!existsSync(join(out, 'index.html'))) die(`${out} has no index.html (build incomplete?)`);
  const files = offloaded(out);
  if (files.size < 1000) die(`only ${files.size} offloaded files in ${out}; refusing (build incomplete?)`);
  const {manifest, from, seed} = loadManifest();
  console.log(`r2-sync: manifest from ${from}: ${present(manifest).length} objects`);
  await verify(SITE, VERIFY_SAMPLE, manifest);
  const groups = new Map(); // ext -> [{key, file, sum}]
  const byFolder = {};
  for (const [key, file] of files) {
    const ext = extname(key);
    if (!TYPES[ext]) die(`no content type for ${key} (add it to TYPES in scripts/offload.mjs)`);
    const sum = md5(file);
    if (manifest[key] === sum) continue;
    if (!groups.has(ext)) groups.set(ext, []);
    groups.get(ext).push({key, file, sum});
    const folder = OFFLOAD.find((d) => key.startsWith(d + '/'));
    byFolder[folder] ??= {new: 0, changed: 0};
    byFolder[folder][key in manifest ? 'changed' : 'new']++;
  }
  const todo = [...groups.values()].reduce((n, g) => n + g.length, 0);
  const detail = Object.entries(byFolder).map(([d, c]) => `${d}/ ${c.new} new, ${c.changed} changed`).join('; ');
  console.log(`r2-sync: ${files.size} offloaded files, ${todo} new or changed${detail ? ` (${detail})` : ''}`);
  if (DRY) {
    if (todo) console.log(`r2-sync: dry run, nothing uploaded (about ${Math.ceil(todo / 200) * PACE_S} s of uploads). First few:\n  ${[...groups.values()].flat().slice(0, 5).map((x) => x.key).join('\n  ')}`);
  } else {
    let done = 0;
    for (const [ext, group] of groups) {
      // wrangler uploads through the Cloudflare API, which allows 1,200 requests per 5 minutes per user. Batches of 200,
      // each taking at least PACE_S seconds (200 per 60 s = 1,000 per 5 minutes, leaving room for other calls), each
      // tried again after a 429 or 502 (one failure stops a whole batch). The manifest is written (here and to R2) after
      // every batch, so a run that stops re-uploads only the rest. The per-project files no longer carry the day's date
      // (stable-cards.mjs), so a day uploads the projects and tenders that changed plus the new tenders (docs/r2.md).
      for (let i = 0; i < group.length; i += 200) {
        const part = group.slice(i, i + 200);
        const list = join(CACHE, `r2-put${ext.replace('.', '-')}.json`);
        mkdirSync(CACHE, {recursive: true});
        writeFileSync(list, JSON.stringify(part.map(({key, file}) => ({key, file}))));
        let r;
        for (let attempt = 1; attempt <= 6; attempt++) {
          const t = Date.now();
          r = wrangler(['r2', 'bulk', 'put', BUCKET, '--remote', '--filename', list, '--ct', TYPES[ext].ct, '--cc', TYPES[ext].cc, '--concurrency', '4', '--force']);
          const took = (Date.now() - t) / 1000;
          if (!r.ok) console.error(`r2-sync: batch of ${part.length} ${ext} files failed (attempt ${attempt}): ${(r.out.match(/\d{3}: [A-Za-z ]+/) ?? ['?'])[0]}`);
          // wait out the rest of this batch's share of the rate limit; after a failure, a full window
          const rest = r.ok ? PACE_S - took : 60 * attempt;
          if (rest > 0) sleep(rest);
          if (r.ok) break;
        }
        rmSync(list, {force: true});
        if (!r.ok) die(`upload of ${part.length} ${ext} files failed:\n${r.out.slice(-2000)}`);
        for (const {key, sum} of part) manifest[key] = sum;
        saveManifest(manifest);
        done += part.length;
        console.log(`r2-sync: ${done}/${todo} uploaded`);
      }
    }
    if (seed && !todo) saveManifest(manifest); // the first copy in R2
  }
  // the Pages copy: everything except the offloaded folders, hard-linked
  rmSync(stage, {recursive: true, force: true});
  const skip = new Set(OFFLOAD.map((d) => join(out, d)));
  let n = 0;
  (function link(dir) {
    for (const f of readdirSync(dir)) {
      const p = join(dir, f);
      if (skip.has(p)) continue;
      const q = join(stage, relative(out, p));
      if (statSync(p).isDirectory()) link(p);
      else {
        mkdirSync(dirname(q), {recursive: true});
        linkSync(p, q);
        n++;
      }
    }
  })(out);
  console.log(`r2-sync: ${n} files for Pages in ${stage}`);
}

async function check(site) {
  if (!site) die('usage: check <site>');
  const keys = present(readManifest());
  if (!keys.length) die('the manifest is empty (push first)');
  // one file from each folder, plus two at random
  const pick = new Set(OFFLOAD.map((d) => keys.find((k) => k.startsWith(d + '/'))).filter(Boolean));
  for (let i = 0; i < 2; i++) pick.add(keys[Math.floor(Math.random() * keys.length)]);
  for (const key of pick) {
    const url = urlOf(site, key);
    let status = 0;
    for (let attempt = 0; attempt < 3 && status !== 200; attempt++) {
      if (attempt) await new Promise((r) => setTimeout(r, 5000));
      status = await fetch(url, {headers: UA}).then((r) => r.status, () => 0);
    }
    if (status !== 200) die(`${url} answered ${status || 'nothing'} (R2 binding or upload broken?)`);
  }
  console.log(`r2-sync: ${pick.size} offloaded files answer 200 on ${site}`);
}

async function prune(out) {
  if (!out) die('usage: prune <out>');
  out = resolve(out);
  const files = offloaded(out);
  if (files.size < 1000) die(`only ${files.size} offloaded files in ${out}; refusing (build incomplete?)`);
  const manifest = getRemote() ?? readManifest(); // read inside the lease: nobody else changes it now
  const gone = Object.keys(manifest).filter((k) => !files.has(k));
  if (!gone.length) return console.log('r2-sync: nothing to prune');
  const limit = Math.max(PRUNE_MAX, Math.round(files.size * PRUNE_SHARE));
  if (gone.length > limit)
    die(`${gone.length} objects would be deleted (over ${limit}: PRUNE_MAX=${PRUNE_MAX}, PRUNE_SHARE=${PRUNE_SHARE} of ${files.size}); run with a higher PRUNE_MAX if that is right`);
  if (DRY) return console.log(`r2-sync: dry run, would delete ${gone.length} objects no longer in the export (limit ${limit})`);
  // first mark them, so the manifest in R2 never names an object that may already be gone
  for (const key of gone) manifest[key] = DELETING;
  saveManifest(manifest);
  // one wrangler call per object (no bulk delete without an S3 token), PRUNE_PARALLEL at a time: 1,000 deletions take
  // about 7 minutes instead of 40, within the API's 1,200 requests per 5 minutes
  let done = 0, next = 0;
  const worker = async () => {
    while (next < gone.length) {
      const key = gone[next++];
      const r = await wranglerAsync(['r2', 'object', 'delete', `${BUCKET}/${key}`, '--remote']);
      if (!r.ok && !/not found|does not exist/i.test(r.out)) {
        console.error(`r2-sync: could not delete ${key}: ${r.out.slice(-300)}`);
        continue; // stays marked: the next prune tries again
      }
      delete manifest[key];
      if (++done % 200 === 0) (writeManifest(manifest), renew(), console.log(`r2-sync: ${done}/${gone.length} deleted`));
    }
  };
  await Promise.all(Array.from({length: Math.max(1, PRUNE_PARALLEL)}, worker));
  saveManifest(manifest);
  console.log(`r2-sync: pruned ${done} of ${gone.length} objects no longer in the export`);
}

/** once, on the machine that deployed before: its working copy becomes the manifest in R2 */
async function seedRemote(site = SITE) {
  const remote = getRemote();
  if (remote) return console.log(`r2-sync: R2 already has the manifest (${present(remote).length} objects); nothing to do`);
  if (!existsSync(MANIFEST)) die(`no working copy at ${MANIFEST} to seed from`);
  const m = readManifest();
  console.log(`r2-sync: seeding ${BUCKET}/${REMOTE_KEY} from ${MANIFEST} (${present(m).length} objects)`);
  await verify(site, Math.max(VERIFY_SAMPLE, 100), m);
  if (DRY) return console.log('r2-sync: dry run, nothing written');
  renew();
  setState(REMOTE_KEY, MANIFEST);
  console.log('r2-sync: seeded');
}

const [cmd, a, b] = process.argv.slice(2);
if (cmd === 'push') await withLease(() => push(a, b));
else if (cmd === 'check') await check(a);
else if (cmd === 'prune') await withLease(() => prune(a));
else if (cmd === 'seed') await withLease(() => seedRemote(a));
else if (cmd === 'verify') await verify(a, b ? Number(b) : undefined, getRemote() ?? readManifest());
else if (cmd === 'lock') lock();
else if (cmd === 'renew') renew();
else if (cmd === 'unlock') unlock();
else die('usage: push <out> <stage> | check <site> | prune <out> | seed [site] | verify [site] [n] | lock | renew | unlock');
