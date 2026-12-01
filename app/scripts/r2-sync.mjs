// Keep the R2 bucket in step with the export, for the folders in scripts/offload.mjs (docs/r2.md).
//   node scripts/r2-sync.mjs push <out> <stage>   upload new and changed files to R2, then make <stage>: <out> without
//                                                  those folders (hard links, so nothing is copied) for the Pages deploy
//   node scripts/r2-sync.mjs check <site>          after the Pages deploy: a few offloaded files answer 200 on <site>
//   node scripts/r2-sync.mjs prune <out>           then delete objects that are no longer in <out>
// What is in the bucket is remembered in .cache/r2-manifest.json (key -> md5), so a daily run uploads only what changed.
// Lose that file and the next push uploads everything again, which is safe. Pushing never deletes: old pages that are
// still cached keep working until prune runs after the new deploy is live. Prune refuses to delete more than PRUNE_MAX
// objects at once (a broken build must not empty the bucket) and deletes PRUNE_PARALLEL at a time.
// wrangler runs with the Araval login only (XDG_CONFIG_HOME=~/.config/araval-cf), like scripts/deploy-site.sh.
import {createHash} from 'node:crypto';
import {readFileSync, writeFileSync, existsSync, mkdirSync, readdirSync, statSync, rmSync, linkSync} from 'node:fs';
import {join, dirname, relative, extname, sep, resolve} from 'node:path';
import {spawnSync, spawn} from 'node:child_process';
import {fileURLToPath} from 'node:url';
import {OFFLOAD, BUCKET, TYPES} from './offload.mjs';

const ROOT = join(dirname(fileURLToPath(import.meta.url)), '..');
const CACHE = join(ROOT, '.cache');
const MANIFEST = join(CACHE, 'r2-manifest.json');
const ACCOUNT_ID = 'f9fcd80ec9fe59254877a684452eb5ee';
const WRANGLER = 'wrangler@4.168.0';
// Prune refuses above this many deletions at once (a broken build must not empty the bucket). A day removes the tender
// details that left the 60-day window (tender_export.CLOSED_DAYS: as many as close in a day, 600 to 1,200 on a
// working day in Nov-2026) plus a few project files and share images; a broken build would remove 20,000 or more.
const PRUNE_MAX = Number(process.env.PRUNE_MAX ?? 3000);
const PRUNE_PARALLEL = Number(process.env.PRUNE_PARALLEL ?? 6); // deletions in flight (one wrangler call each)
const PACE_S = Number(process.env.PACE_S ?? 60); // seconds per batch of 200 uploads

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
const readManifest = () => (existsSync(MANIFEST) ? JSON.parse(readFileSync(MANIFEST, 'utf8')) : {});
const writeManifest = (m) => {
  mkdirSync(CACHE, {recursive: true});
  writeFileSync(MANIFEST, JSON.stringify(m, Object.keys(m).sort(), 0) + '\n');
};

function wranglerEnv() {
  const env = {...process.env, XDG_CONFIG_HOME: join(process.env.HOME, '.config/araval-cf'), CLOUDFLARE_ACCOUNT_ID: ACCOUNT_ID};
  delete env.CLOUDFLARE_API_TOKEN;
  delete env.CLOUDFLARE_API_KEY;
  delete env.CLOUDFLARE_EMAIL;
  return env;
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

// the offloaded files of an export: key -> path
function offloaded(out) {
  const files = new Map();
  for (const d of OFFLOAD) for (const f of walk(join(out, d))) files.set(keyOf(out, f), f);
  return files;
}

function push(out, stage) {
  if (!out || !stage) die('usage: push <out> <stage>');
  out = resolve(out);
  stage = resolve(stage);
  if (!existsSync(join(out, 'index.html'))) die(`${out} has no index.html (build incomplete?)`);
  const files = offloaded(out);
  if (files.size < 1000) die(`only ${files.size} offloaded files in ${out}; refusing (build incomplete?)`);
  const manifest = readManifest();
  const groups = new Map(); // ext -> [{key, file, sum}]
  for (const [key, file] of files) {
    const ext = extname(key);
    if (!TYPES[ext]) die(`no content type for ${key} (add it to TYPES in scripts/offload.mjs)`);
    const sum = md5(file);
    if (manifest[key] === sum) continue;
    if (!groups.has(ext)) groups.set(ext, []);
    groups.get(ext).push({key, file, sum});
  }
  const todo = [...groups.values()].reduce((n, g) => n + g.length, 0);
  console.log(`r2-sync: ${files.size} offloaded files, ${todo} new or changed`);
  let done = 0;
  for (const [ext, group] of groups) {
    // wrangler uploads through the Cloudflare API, which allows 1,200 requests per 5 minutes per user. Batches of 200,
    // each taking at least PACE_S seconds (200 per 60 s = 1,000 per 5 minutes, leaving room for other calls), each tried
    // again after a 429 or 502 (one failure stops a whole batch). The manifest is written after every batch, so a run
    // that stops re-uploads only the rest. The per-project files no longer carry the day's date (stable-cards.mjs), so a
    // day uploads the projects and tenders that changed plus the new tenders (docs/r2.md).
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
        if (rest > 0) spawnSync('sleep', [String(Math.ceil(rest))]);
        if (r.ok) break;
      }
      rmSync(list, {force: true});
      if (!r.ok) die(`upload of ${part.length} ${ext} files failed:\n${r.out.slice(-2000)}`);
      for (const {key, sum} of part) manifest[key] = sum;
      writeManifest(manifest);
      done += part.length;
      console.log(`r2-sync: ${done}/${todo} uploaded`);
    }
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
  const keys = Object.keys(readManifest());
  if (!keys.length) die('the manifest is empty (push first)');
  // one file from each folder, plus two at random
  const pick = new Set(OFFLOAD.map((d) => keys.find((k) => k.startsWith(d + '/'))).filter(Boolean));
  for (let i = 0; i < 2; i++) pick.add(keys[Math.floor(Math.random() * keys.length)]);
  for (const key of pick) {
    const url = site.replace(/\/$/, '') + '/' + key.split('/').map(encodeURIComponent).join('/');
    let status = 0;
    for (let attempt = 0; attempt < 3 && status !== 200; attempt++) {
      if (attempt) await new Promise((r) => setTimeout(r, 5000));
      status = await fetch(url, {headers: {'User-Agent': 'kaam-chalu-hai-deploy-check'}}).then((r) => r.status, () => 0);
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
  const manifest = readManifest();
  const gone = Object.keys(manifest).filter((k) => !files.has(k));
  if (!gone.length) return console.log('r2-sync: nothing to prune');
  if (gone.length > PRUNE_MAX) die(`${gone.length} objects would be deleted (over PRUNE_MAX=${PRUNE_MAX}); run with a higher PRUNE_MAX if that is right`);
  // one wrangler call per object (no bulk delete without an S3 token), PRUNE_PARALLEL at a time: 1,000 deletions take
  // about 7 minutes instead of 40, within the API's 1,200 requests per 5 minutes
  let done = 0, next = 0;
  const worker = async () => {
    while (next < gone.length) {
      const key = gone[next++];
      const r = await wranglerAsync(['r2', 'object', 'delete', `${BUCKET}/${key}`, '--remote']);
      if (!r.ok && !/not found|does not exist/i.test(r.out)) {
        console.error(`r2-sync: could not delete ${key}: ${r.out.slice(-300)}`);
        continue;
      }
      delete manifest[key];
      if (++done % 200 === 0) (writeManifest(manifest), console.log(`r2-sync: ${done}/${gone.length} deleted`));
    }
  };
  await Promise.all(Array.from({length: Math.max(1, PRUNE_PARALLEL)}, worker));
  writeManifest(manifest);
  console.log(`r2-sync: pruned ${done} of ${gone.length} objects no longer in the export`);
}

const [cmd, a, b] = process.argv.slice(2);
if (cmd === 'push') push(a, b);
else if (cmd === 'check') await check(a);
else if (cmd === 'prune') await prune(a);
else die('usage: push <out> <stage> | check <site> | prune <out>');
