// After `next build` in preview mode (exported to out-preview/ via EXPORT_DIR): keep only the backend files the preview
// pages use at runtime (their project cards for the Details panel, index.json, a trimmed projects.min.json,
// routes.pmtiles for the older-records layer, rail/projects.min.json for the rail list, and the tender files of the
// states and districts the preview pages show), then check the ≤ 200 file budget.
import {existsSync, readFileSync, readdirSync, rmSync, statSync, writeFileSync} from 'node:fs';
import {join, relative} from 'node:path';
import {fileURLToPath} from 'node:url';
import {dirname} from 'node:path';

const ROOT = join(dirname(fileURLToPath(import.meta.url)), '..');
const OUT = join(ROOT, 'out-preview');
const readJson = (p) => JSON.parse(readFileSync(p, 'utf8'));
const ids = new Set(readJson(join(ROOT, '.data/ids.json')));
const pages = existsSync(join(ROOT, '.data/pages.json')) ? readJson(join(ROOT, '.data/pages.json')) : {m: [], r: [], t: []};
const data = join(OUT, 'data');
if (existsSync(data)) {
  const cards = join(data, 'projects');
  if (existsSync(cards)) for (const f of readdirSync(cards)) if (!ids.has(f.replace(/\.json$/, ''))) rmSync(join(cards, f));
  for (const f of ['nhai.geojson', 'morth.geojson', 'nhidcl.geojson', 'places.geojson', 'states.geojson', 'metro.geojson', 'metro-stations.geojson', 'rail.geojson', 'approx.geojson']) rmSync(join(data, 'geo', f), {force: true});
  for (const f of ['corridors.min.json', 'metro', 'rail/projects', 'rail/index.json']) rmSync(join(data, f), {recursive: true, force: true});
  const minPath = join(data, 'projects.min.json');
  if (existsSync(minPath)) {
    const min = readJson(minPath);
    min.rows = min.rows.filter((r) => ids.has(r.id));
    min.count = min.rows.length;
    min.trimmed_for_preview = true;
    writeFileSync(minPath, JSON.stringify(min));
  }
  // tender files: the preview's state pages, plus the states / districts its project, metro and rail pages list
  const dir = existsSync(join(OUT, 'd/tenders.json')) ? readJson(join(OUT, 'd/tenders.json')) : {states: []};
  const keep = new Set(['tenders/index.json']);
  const want = (state, district) => {
    const st = dir.states.find((s) => s.n === state);
    if (!st) return;
    if (!st.sp) return keep.add(`tenders/${st.s}.json`);
    const sk = (x) => String(x ?? '').toLowerCase().replace(/[^a-z]/g, '').replace(/[aeiouyh]/g, '').replace(/(.)\1+/g, '$1');
    const d = district && st.d.find((x) => sk(x[0]) === sk(district));
    if (d && d[4]) keep.add(`tenders/${st.s}/${d[1]}.json`);
  };
  for (const s of pages.t ?? []) keep.add(`tenders/${s}.json`);
  for (const id of ids) {
    const f = join(ROOT, '.data/projects', id + '.json');
    if (!existsSync(f)) continue;
    const p = readJson(f);
    if (p.area?.state) want(p.area.state, p.area.district);
  }
  for (const id of pages.m ?? []) want(readJson(join(ROOT, '.data/metro', id + '.json')).state, null);
  for (const id of pages.r ?? []) want(readJson(join(ROOT, '.data/rail', id + '.json')).states?.[0], null);
  for (const c of pages.mc ?? []) want(readJson(join(ROOT, '.data/metro-city', c + '.json')).state, null);
  const tdir = join(data, 'tenders');
  const walkT = (d) => {
    for (const f of readdirSync(d)) {
      const p = join(d, f);
      if (statSync(p).isDirectory()) walkT(p);
      else if (!keep.has(relative(data, p))) rmSync(p);
    }
  };
  if (existsSync(tdir)) walkT(tdir);
  for (const f of readdirSync(tdir)) if (statSync(join(tdir, f)).isDirectory() && !readdirSync(join(tdir, f)).length) rmSync(join(tdir, f), {recursive: true});
}

// change feed (contract 2.10): changes/recent.json (the home Following panel) and the feeds of the preview's corridor
// pages; feeds/all.xml (no page links it), month files and the state / other feeds stay in the full build
// (src/lib/feeds.ts links nothing else in a preview, and the place view shows a state feed only when it is there)
{
  const keepFeed = new Set(['changes/recent.json', ...(pages.c ?? []).map((c) => `feeds/c/${c}.xml`)]);
  const prune = (d) => {
    if (!existsSync(d)) return;
    for (const f of readdirSync(d)) {
      const p = join(d, f);
      if (statSync(p).isDirectory()) {
        prune(p);
        if (!readdirSync(p).length) rmSync(p, {recursive: true});
      } else if (!keepFeed.has(relative(data, p))) rmSync(p);
    }
  };
  prune(join(data, 'changes'));
  prune(join(data, 'feeds'));
}
// not used at runtime by the app; the full build keeps them
for (const f of ['DATA_CONTRACT.md', 'strings.en.json']) rmSync(join(data, f), {force: true});
rmSync(join(OUT, 'geo', 'geo-manifest.json'), {force: true});
// Next's per-segment prefetch files: navigation falls back to each page's index.txt / full HTML without them
const dropSegments = (d) => {
  for (const f of readdirSync(d)) {
    const p = join(d, f);
    if (statSync(p).isDirectory()) {
      if (f !== '_next' && f !== 'data' && f !== 'vendor') dropSegments(p);
    } else if (/^__next\..*\.txt$/.test(f) || f === 'index.txt') rmSync(p);
  }
};
if (!process.env.KEEP_SEGMENTS) dropSegments(OUT);

const files = [];
const walk = (d) => {
  for (const f of readdirSync(d)) {
    const p = join(d, f);
    const s = statSync(p);
    if (s.isDirectory()) walk(p);
    else files.push({p: relative(OUT, p), n: s.size});
  }
};
walk(OUT);
const total = files.reduce((a, f) => a + f.n, 0);
const groups = {};
for (const f of files) {
  const g = f.p.split('/')[0];
  groups[g] = groups[g] ?? {files: 0, bytes: 0};
  groups[g].files++;
  groups[g].bytes += f.n;
}
console.log(`preview: ${files.length} files, ${(total / 1024 / 1024).toFixed(2)} MB in out-preview/`);
for (const [g, v] of Object.entries(groups).sort((a, b) => b[1].files - a[1].files)) console.log(`  ${g.padEnd(22)} ${String(v.files).padStart(4)} files  ${(v.bytes / 1024).toFixed(0).padStart(6)} KB`);
writeFileSync(join(ROOT, '.data', 'preview-report.json'), JSON.stringify({files: files.length, bytes: total, groups}, null, 2));
if (files.length > 200) {
  console.error(`preview: ${files.length} files is over the 200-file budget`);
  process.exit(1);
}
