// Where the export is served from, chosen at build time with SITE_HOSTING:
//   pages   (the default) Cloudflare Pages Free + the R2 bucket: at most 20,000 files on Pages, so each language gets
//           only the pages that fit the file budget (scripts/prepare-i18n.mjs) and the per-project files go to R2
//           (scripts/offload.mjs, docs/r2.md)
//   server  our own server behind Cloudflare (docs/deploy-server.md): no file limit, so every page is in every
//           language and the whole export is served as it is (nothing offloaded)
// prepare-i18n.mjs, which starts a build, takes SITE_HOSTING alone (unset: pages). The scripts after it (postbuild,
// sitemap) and the ones run on their own later (npm run seo:audit, deploy-check.mjs) without SITE_HOSTING take the
// mode the last build was prepared for (.data/i18n.json, `hosting`).
import {existsSync, readFileSync} from 'node:fs';
import {join, dirname} from 'node:path';
import {fileURLToPath} from 'node:url';

const ROOT = join(dirname(fileURLToPath(import.meta.url)), '..');
const MODES = ['pages', 'server'];

function fromEnv() {
  const env = (process.env.SITE_HOSTING ?? '').trim().toLowerCase();
  if (env && !MODES.includes(env)) throw new Error(`SITE_HOSTING must be one of ${MODES.join(', ')} (got "${env}")`);
  return env || null;
}
function lastBuild() {
  const plan = join(ROOT, '.data', 'i18n.json');
  const last = existsSync(plan) ? JSON.parse(readFileSync(plan, 'utf8')).hosting : null;
  return MODES.includes(last) ? last : null;
}

/** The mode a new build is prepared for (prepare-i18n.mjs): SITE_HOSTING, else pages. */
export const BUILD_HOSTING = fromEnv() ?? 'pages';
/** The mode of the build being checked or finished: SITE_HOSTING, else the last prepared build's, else pages. */
export const HOSTING = fromEnv() ?? lastBuild() ?? 'pages';
/** Our own server: no file budget, every page in every language, nothing offloaded to R2. */
export const ON_SERVER = HOSTING === 'server';
/** Cloudflare Pages Free: files a deployment may hold. */
export const PAGES_FILE_LIMIT = 20000;
