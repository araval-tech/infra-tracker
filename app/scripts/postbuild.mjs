// After `next build`: drop Next's navigation payloads — the per-navigation payload files (__next.*.txt) and each page's
// index.txt. Every in-site link is a plain anchor (src/components/link.tsx), so nothing ever asks for them, and without
// them the full export stays well under Cloudflare Pages' 20,000-file limit (one file per page instead of two).
// (Font preload links were tried here on 28-Nov-2026 and taken out: measured, they made first paint 0.2 s slower on a
// slow phone connection and gained nothing, since the fonts swap in over width-matched fallbacks. docs/seo.md, "Speed".)
//
// Pages in another language (out/hi/, out/ta/, …; app/[lang]/): the one root layout writes <html lang="en-IN">, so
// each of their files gets its language's own here (lang="hi-IN"); a route type a language has no page of left a
// "_none" placeholder (src/i18n/route.ts), a 404 page that is removed.
import {readdirSync, rmSync, statSync, existsSync, readFileSync, writeFileSync} from 'node:fs';
import {join, dirname} from 'node:path';
import {fileURLToPath} from 'node:url';
import {LOCALE_INFO} from '../src/i18n/locales.ts';
import {stabilizeDir} from './stable-cards.mjs';
import {offloadedIn} from './offload.mjs';
import {ON_SERVER, PAGES_FILE_LIMIT} from './hosting.mjs';
const OUT = join(dirname(fileURLToPath(import.meta.url)), '..', process.argv[2] ?? process.env.EXPORT_DIR ?? 'out');
// A page a language does not have (a static route like /hi/privacy/ when that language shows its strings in English,
// src/i18n/fallback.json) is rendered by Next as a 404 at that address: removed too, so only the pages
// .data/i18n.json names exist.
const PLAN = existsSync(join(OUT, '..', '.data', 'i18n.json')) ? JSON.parse(readFileSync(join(OUT, '..', '.data', 'i18n.json'), 'utf8')) : {locales: {}};
let relang = 0, placeholders = 0;
for (const [l, info] of Object.entries(LOCALE_INFO)) {
  const dir = join(OUT, l);
  if (l === 'en' || !existsSync(dir)) continue;
  const keep = new Set(PLAN.locales?.[l]?.pages ?? []);
  const fix = (d) => {
    for (const f of readdirSync(d)) {
      const p = join(d, f);
      if (statSync(p).isDirectory()) {
        if (f === '_none') (rmSync(p, {recursive: true, force: true}), placeholders++);
        else {
          fix(p);
          if (!readdirSync(p).length) rmSync(p, {recursive: true, force: true});
        }
      } else if (f === 'index.html' && !keep.has('/' + d.slice(dir.length + 1).split(/[\\/]/).filter(Boolean).join('/') + (d === dir ? '' : '/'))) {
        rmSync(p);
        placeholders++;
      } else if (f.endsWith('.html')) {
        const html = readFileSync(p, 'utf8');
        const out = html.replace(/<html lang="en-IN"/, `<html lang="${info.tag}"`);
        if (out !== html) (writeFileSync(p, out), relang++);
      }
    }
  };
  fix(dir);
}
// the agency / builder routes of an export without that data (src/app/(en)/agency, builder: one "_none" 404)
for (const r of ['agency', 'builder']) if (existsSync(join(OUT, r, '_none'))) (rmSync(join(OUT, r), {recursive: true, force: true}), placeholders++);
// no approved news article yet (/news/<slug>/ built only its "_none" placeholder): no News section at all, so the
// /news/ index, the placeholder and any feed go (the sitemap is written after this and lists nothing there)
if (existsSync(join(OUT, 'news', '_none'))) (rmSync(join(OUT, 'news'), {recursive: true, force: true}), placeholders++);
if (relang || placeholders) console.log(`postbuild: lang set on ${relang} translated pages; ${placeholders} placeholder pages removed (not in .data/i18n.json)`);
let removed = 0, files = 0, bytes = 0;
const walk = (d, prune) => {
  for (const f of readdirSync(d)) {
    const p = join(d, f);
    const s = statSync(p);
    if (s.isDirectory()) walk(p, prune && f !== '_next' && f !== 'data' && f !== 'vendor');
    else if (prune && (/^__next\..*\.txt$/.test(f) || f === 'index.txt')) (rmSync(p), removed++);
    else (files++, (bytes += s.size));
  }
};
walk(OUT, true);
if (ON_SERVER) {
  // our own server (SITE_HOSTING=server, docs/deploy-server.md) serves the whole export: no file limit, no R2
  console.log(`postbuild: removed ${removed} navigation payload files; ${files} files, ${(bytes / 1024 / 1024).toFixed(0)} MB in ${OUT} (for our own server)`);
} else {
  const inR2 = offloadedIn(OUT); // served from R2, not deployed to Pages (scripts/offload.mjs)
  console.log(`postbuild: removed ${removed} navigation payload files; ${files} files (${files - inR2} for Pages, ${inR2} for R2), ${(bytes / 1024 / 1024).toFixed(0)} MB in ${OUT}`);
  if (files - inR2 > PAGES_FILE_LIMIT) console.warn('postbuild: over Cloudflare Pages\' 20,000-file limit');
}

// The per-project files as served (R2): without the day-stamped parts, so a daily push uploads only the projects that
// changed (scripts/stable-cards.mjs; the pages were rendered from the full cards above)
const IDX = join(OUT, 'data', 'index.json');
if (existsSync(IDX)) {
  const day = JSON.parse(readFileSync(IDX, 'utf8')).today;
  if (day) {
    const n = stabilizeDir(join(OUT, 'data', 'projects'), day) + stabilizeDir(join(OUT, 'data', 'rail', 'projects'), day);
    console.log(`postbuild: ${n} per-project files without the day's stamps (${day})`);
  }
}

// Rail projects found to be one work under two ids (rail/index.json `merged`, contract 2.32): the old page address
// redirects to the kept one (Cloudflare Pages reads out/_redirects; public/_redirects is copied there by next build).
const RAIL_IDX = join(OUT, 'data', 'rail', 'index.json');
if (existsSync(RAIL_IDX)) {
  const merged = Object.entries(JSON.parse(readFileSync(RAIL_IDX, 'utf8')).merged ?? {});
  if (merged.length) {
    const red = join(OUT, '_redirects');
    const head = existsSync(red) ? readFileSync(red, 'utf8').replace(/\n*$/, '\n') : '';
    const lines = merged.map(([from, to]) => `/r/${from}/ /r/${to}/ 301`);
    writeFileSync(red, head + '# Rail projects merged into the same work under another id (rail/index.json merged)\n' + lines.join('\n') + '\n');
    console.log(`postbuild: ${merged.length} redirects for merged rail pages`);
  }
}
