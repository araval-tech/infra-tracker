// The per-project files as served (data/projects/<id>.json, data/rail/projects/<id>.json; R2, docs/r2.md) without
// the day-stamped parts, so a file changes only when its project does and a daily push uploads only those.
//
// The build reads the full cards from public/data (prepare-data.mjs renders every page from them, with the day's date
// on the page); after `next build`, scripts/postbuild.mjs rewrites the export's copies through `stabilize`. What goes:
//   - the snapshot stamps: source.snapshot_date / last_seen (the day of the export: it is in data/index.json
//     `freshness` and on every page) and the day in "observed_on" / "as_of" / "date" fields (a cost or a milestone
//     "seen on" that day; an event dated that very day loses its date in that day's copy only)
//   - the presentational text rendered for that day: `story`, `plain`, the late-by figures and texts (late_by_days,
//     late_text: the days since the due date, which grow by one every day; `scheduled_completion` stays, so anyone can
//     compute them) and any string that prints the day's date ("… as on 30-Nov-2026")
// Everything else (identity, raw fields, statuses, dates of events, costs, history, tenders, milestones) stays.
//   node scripts/stable-cards.mjs <dir> <YYYY-MM-DD>   rewrite every card in <dir> (testing / measuring)
import {readdirSync, readFileSync, writeFileSync, rmSync, existsSync} from 'node:fs';
import {join} from 'node:path';
import {fileURLToPath} from 'node:url';

const DROP = new Set(['story', 'plain', 'late_by_days', 'late_text', 'late_text_i18n', 'generated_at', 'today']);
// fields that stamp the day something was last seen (a project's own dates use other keys or other days)
const STAMP_KEYS = new Set(['observed_on', 'as_of', 'snapshot', 'date', 'v', 'last_observed', 'checked_at']);
const MON = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
/** the ways a card prints a day: 2026-11-30, 30-Nov-2026, 30 Nov 2026 */
const forms = (d) => {
  const [y, m, day] = d.split('-');
  return [d, `${day}-${MON[+m - 1]}-${y}`, `${+day} ${MON[+m - 1]} ${y}`, `${day} ${MON[+m - 1]} ${y}`];
};

/** A copy of `card` without what changes every day (see the top of this file). `days`: the stamps to drop
 *  (YYYY-MM-DD): the day of the export. */
export function stabilize(card, days) {
  const iso = [...new Set(days.filter(Boolean))];
  const printed = iso.flatMap(forms).filter((x) => !/^\d{4}-/.test(x));
  const stamp = (k, s) => STAMP_KEYS.has(k) && typeof s === 'string' && iso.some((d) => s === d || s.startsWith(d + 'T'));
  const dated = (s) => typeof s === 'string' && printed.some((x) => s.includes(x));
  const walk = (o) => {
    if (Array.isArray(o)) return o.map(walk);
    if (!o || typeof o !== 'object') return o;
    const out = {};
    for (const [k, v] of Object.entries(o)) {
      if (DROP.has(k)) continue;
      if (stamp(k, v) || dated(v)) continue; // a day stamp, or a text that prints the day
      // a structured message (contract 2.19) whose text prints the day goes with its plain sibling
      if (k.endsWith('_i18n') && v && typeof v === 'object' && dated(v.text)) continue;
      out[k] = walk(v);
    }
    return out;
  };
  const out = walk(card);
  // the record's own snapshot stamps (a change's date in `history` keeps its snapshot_date)
  if (out.source && typeof out.source === 'object') for (const k of ['snapshot_date', 'last_seen']) delete out.source[k];
  return out;
}

/** Rewrite every card in `dir` (a fresh file: the export's copy may be a hard link to public/data). */
export function stabilizeDir(dir, asOf) {
  if (!existsSync(dir)) return 0;
  let n = 0;
  for (const f of readdirSync(dir)) {
    if (!f.endsWith('.json')) continue;
    const p = join(dir, f);
    const card = JSON.parse(readFileSync(p, 'utf8'));
    const out = JSON.stringify(stabilize(card, [asOf]));
    rmSync(p);
    writeFileSync(p, out);
    n++;
  }
  return n;
}

if (process.argv[1] === fileURLToPath(import.meta.url)) {
  const [dir, asOf] = process.argv.slice(2);
  if (!dir || !asOf) {
    console.error('usage: node scripts/stable-cards.mjs <dir> <YYYY-MM-DD>');
    process.exit(1);
  }
  console.log(`stable-cards: ${stabilizeDir(dir, asOf)} cards in ${dir}`);
}
