// Files served from the R2 bucket instead of Cloudflare Pages, at the same addresses (docs/r2.md). Pages takes at most
// 20,000 files a deploy and these per-project files were about half the export; the tender details (data/tenders/d,
// one per listed tender, 2.22) would not fit at all. functions/_middleware.js answers them
// from the bucket (its BLOB pattern must list the same folders); scripts/r2-sync.mjs uploads them and leaves them out
// of the Pages deploy; prepare-i18n.mjs and seo-audit.mjs do not count them against the Pages file budget.
import {existsSync, readdirSync, statSync} from 'node:fs';
import {join} from 'node:path';

export const OFFLOAD = ['data/projects', 'data/rail/projects', 'data/tenders/d', 'og'];
export const BUCKET = 'kaam-chalu-hai-blobs';

// what each kind of file is served as (the object keeps these, the middleware passes them on; same as public/_headers)
export const TYPES = {
  '.json': {ct: 'application/json', cc: 'public, max-age=600, stale-while-revalidate=86400'},
  '.png': {ct: 'image/png', cc: 'public, max-age=86400, stale-while-revalidate=604800'},
  // the drawn pictures of highway, corridor and rail cards (contract 2.44): data/projects/<id>.webp, data/rail/projects/
  '.webp': {ct: 'image/webp', cc: 'public, max-age=86400, stale-while-revalidate=604800'},
};

export function countFiles(dir) {
  if (!existsSync(dir)) return 0;
  let n = 0;
  for (const f of readdirSync(dir)) {
    const p = join(dir, f);
    n += statSync(p).isDirectory() ? countFiles(p) : 1;
  }
  return n;
}

// files of an export directory that live in R2
export const offloadedIn = (root) => OFFLOAD.reduce((n, d) => n + countFiles(join(root, d)), 0);
