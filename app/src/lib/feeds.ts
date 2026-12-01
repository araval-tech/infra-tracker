// Build-time only (server components): which RSS feeds the backend wrote (public/data/feeds/, changes_export.py), so a
// page links a feed only where one exists. A preview build keeps only its corridor pages' feeds
// (scripts/preview-report.mjs, for the 200-file budget), so here a preview links no other feed either.
import {existsSync} from 'node:fs';
import {join} from 'node:path';
import {getMeta, getPages} from './data';

const DIR = join(process.cwd(), 'public', 'data', 'feeds');
const slugOf = (s: string) => s.toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '');

/** "data/feeds/…xml" for a corridor slug ("delhi-mumbai-expressway"), a state expressway id, a state name or the
 *  whole site; null when that feed was not written (or a preview build leaves it out). */
export function feedPath(kind: 'c' | 'state' | 'all', key?: string): string | null {
  if (kind !== 'all' && !key) return null;
  if (getMeta().preview && !(kind === 'c' && getPages().c.includes(key!))) return null;
  const rel = kind === 'all' ? 'all.xml' : `${kind}/${kind === 'state' ? slugOf(key!) : key}.xml`;
  return existsSync(join(DIR, rel)) ? `data/feeds/${rel}` : null;
}
