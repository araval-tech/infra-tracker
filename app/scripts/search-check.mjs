// Search regression check (no browser): runs the site's own search code (src/components/search/search-core.ts) over
// the prepared index (public/d/search.json + d/places.json) and checks what a reader should get for a few queries.
//   node scripts/search-check.mjs          exit 1 when a case fails
import {readFileSync} from 'node:fs';
import {dirname, join} from 'node:path';
import {fileURLToPath} from 'node:url';
import {prepare, queryCore} from '../src/components/search/search-core.ts';

const ROOT = join(dirname(fileURLToPath(import.meta.url)), '..');
const ix = JSON.parse(readFileSync(join(ROOT, 'public/d/search.json'), 'utf8'));
const pl = JSON.parse(readFileSync(join(ROOT, 'public/d/places.json'), 'utf8'));
const places = [...ix.places];
pl.n.forEach((n, i) => places.push({t: 'city', n, s: pl.states[pl.s[i]] ?? undefined, b: null, p: [], i, c: [pl.xy[2 * i] / 1e4, pl.xy[2 * i + 1] / 1e4], r: pl.r[i], k: pl.k[i], cl: pl.c[i]}));
const t0 = performance.now();
const P = prepare(ix, places);
const prepMs = performance.now() - t0;
const label = (h) => (h.kind === 'place' ? h.place.n : h.kind === 'project' ? h.project[1] : h.kind === 'corridor' ? h.corridor[1] : h.kind === 'metro' ? h.metro[1] : h.kind === 'city' ? 'Metro in ' + h.city[1] : h.rail[1]);
export const CASES = [
  // [query, what the top result must contain, optional check on the whole list]
  ['godra', /^Godhra$/],
  ['godhra', /^Godhra$/],
  ['samrudhi', /Samruddhi Mahamarg \(/],
  ['Samruddhi', /Samruddhi Mahamarg \(/, (l) => l[1] === 'Samruddhi Mahamarg – Package 1' && l[2] === 'Samruddhi Mahamarg – Package 2' && l[3] === 'Samruddhi Mahamarg – Package 3'],
  ['bangalore metro', /Metro in Bengaluru/],
  ['banglore metro', /Metro in Bengaluru/],
  ['nh48', /^NH 48$/],
  ['NH-48', /^NH 48$/],
  ['nh 48', /^NH 48$/],
  ['national highway 48', /^NH 48$/],
  ['calcutta', /^Kolkata$/],
  ['bombay', /^Mumbai$/],
  ['allahabad', /^Prayagraj$/],
  ['gurgaon', /^Gurugram$/],
  ['bangalore', /^Bengaluru$/],
  ['karimnagr', /^Karimnagar$/],
  ['vadodra', /^Vadodara$/],
  ['zzzzqq', null],
  ['xy', null, (l) => l.length <= 8],
];
let fail = 0, worst = 0;
for (const [q, top, extra] of CASES) {
  const t = performance.now();
  const f = queryCore(P, q);
  const ms = performance.now() - t;
  worst = Math.max(worst, ms);
  const l = f.hits.map(label);
  const ok = (top === null ? (extra ? true : l.length === 0) : !!l[0] && top.test(l[0])) && (!extra || extra(l));
  if (!ok) fail++;
  console.log(`${ok ? 'PASS' : 'FAIL'}  ${JSON.stringify(q)}${f.corrected ? ` (read as "${f.corrected}")` : ''} -> ${JSON.stringify(l.slice(0, 5))}  ${ms.toFixed(1)} ms`);
}
console.log(`search-check: ${CASES.length - fail}/${CASES.length} pass; index ${(readFileSync(join(ROOT, 'public/d/search.json')).length / 1024).toFixed(0)} KB, ${P.vocab.words.length} words; prepare ${prepMs.toFixed(0)} ms, slowest query ${worst.toFixed(1)} ms`);
process.exit(fail ? 1 : 0);
