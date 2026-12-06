// The search itself, with nothing of the browser in it (node can run it: scripts/search-check.mjs): how a name is
// normalised, old and new city names, a forgiving match for typos, and the ranking. search-index.ts loads the data.
import type {SearchIndex, SearchPlace, SearchProject, SearchCorridor, SearchMetro, SearchCity, SearchRail} from '@/lib/model';

export type Prepared = SearchIndex & {
  placeKeys: string[];
  projectKeys: string[];
  byId: Map<string, number>;
  corridorKeys: string[][];
  metroKeys: string[];
  cityKeys: string[][];
  railKeys: string[];
  /** the same place as a city, a district and MP seats: groupKey -> its kinds (city first, then district, seats) */
  groups: Map<string, SearchPlace[]>;
  railById: Map<string, number>;
  metroById: Map<string, number>;
  /** every word of every name, for the typo-forgiving pass */
  vocab: Vocab;
  /** a package's project index -> its parent's ("Samruddhi Mahamarg – Package 4" -> the expressway) */
  parentOf: Map<number, number>;
  /** the names are also searched in the page's language (contract 2.36) */
  hasLocal?: boolean;
};

export const norm = (s: string) =>
  s
    .normalize('NFKD')
    .replace(/[̀-ͯ]/g, '')
    .toLowerCase()
    .replace(/\((sc|st)\)/g, '')
    .replace(/[^a-z0-9ऀ-෿]+/g, ' ')
    .trim();

// ---------------------------------------------------------------- one place, several kinds
// "Vadodara" is a city, a district and an MP seat: search shows it once and the place view switches between them.
// Same state, same name once renamed cities are folded (Bangalore -> Bengaluru) and a seat's or district's direction /
// "Urban" suffix is dropped ("Ahmedabad East", "Bengaluru Urban").
// Old and new names of the same place (and the common other spelling): both find it. One word each.
export const ALIAS: Record<string, string> = {
  bangalore: 'bengaluru', gurgaon: 'gurugram', bombay: 'mumbai', calcutta: 'kolkata', madras: 'chennai', baroda: 'vadodara',
  poona: 'pune', mysore: 'mysuru', trivandrum: 'thiruvananthapuram', cochin: 'kochi', mangalore: 'mangaluru', belgaum: 'belagavi',
  gulbarga: 'kalaburagi', allahabad: 'prayagraj', banaras: 'varanasi', benares: 'varanasi', kashi: 'varanasi',
  orissa: 'odisha', pondicherry: 'puducherry', uttaranchal: 'uttarakhand', simla: 'shimla', vizag: 'visakhapatnam',
  waltair: 'visakhapatnam', trichy: 'tiruchirappalli', tiruchi: 'tiruchirappalli', gauhati: 'guwahati', bellary: 'ballari',
  shimoga: 'shivamogga', hubli: 'hubballi', tumkur: 'tumakuru', osmanabad: 'dharashiv',
  faizabad: 'ayodhya', hoshangabad: 'narmadapuram', calicut: 'kozhikode', trichur: 'thrissur', quilon: 'kollam',
  alleppey: 'alappuzha', palghat: 'palakkad', cannanore: 'kannur', tanjore: 'thanjavur', tuticorin: 'thoothukudi',
  ooty: 'udhagamandalam', cawnpore: 'kanpur', rajahmundry: 'rajamahendravaram',
  panjim: 'panaji', mewat: 'nuh', ahmednagar: 'ahilyanagar', chikmagalur: 'chikkamagaluru', cuddapah: 'kadapa',
};
/** a normalised name with every old city name folded to the new one ("bangalore metro" -> "bengaluru metro") */
export const canon = (n: string) => n.split(' ').map((w) => ALIAS[w] ?? w).join(' ');
const GROUPED = new Set<SearchPlace['t']>(['city', 'district', 'pc']);
export function groupKey(p: SearchPlace): string | null {
  if (!GROUPED.has(p.t)) return null;
  let n = norm(p.n);
  if (p.t !== 'city') n = n.replace(/ (north|south|east|west|central|urban|sahib)$/, '');
  n = n.split(' ').map((w) => ALIAS[w] ?? w).join(' ');
  return n + '|' + (p.s ?? '').toLowerCase();
}
const KIND_ORDER: Record<string, number> = {city: 0, district: 1, pc: 2};
function groupPlaces(places: SearchPlace[]) {
  const g = new Map<string, SearchPlace[]>();
  for (const p of places) {
    const k = groupKey(p);
    if (k) g.set(k, [...(g.get(k) ?? []), p]);
  }
  for (const [k, v] of g) {
    // a town of the same name a long way off is another place: keep one city per group (the biggest)
    const cities = v.filter((p) => p.t === 'city').sort((a, b) => (a.cl ?? 4) - (b.cl ?? 4));
    const rest = v.filter((p) => p.t !== 'city').sort((a, b) => KIND_ORDER[a.t] - KIND_ORDER[b.t] || b.p.length - a.p.length || a.n.localeCompare(b.n));
    g.set(k, [...cities.slice(0, 1), ...rest]);
  }
  return g;
}
/** the kinds this place exists as (city first), or just itself */
export function placeGroup(ix: Prepared, p: SearchPlace): SearchPlace[] {
  const k = groupKey(p);
  const g = k ? ix.groups.get(k) : null;
  return g && g.includes(p) ? g : g && g.some((x) => x.t === p.t && x.n === p.n) ? g : [p];
}


// ---------------------------------------------------------------- forgiving match: typos
// "godra" finds Godhra, "samrudhi" Samruddhi: a query word that starts no known word is replaced by the closest word
// of the names we hold (same first letter; one slip for short words, two for long ones; or the same consonant
// skeleton, which is how most misspellings of Indian names differ: h, doubled letters, vowels). Bounded so the
// results stay sensible, and cheap: one pass over the word list, only when the query as typed finds nothing.
export type Vocab = {words: string[]; n: Map<string, number>; skel: Map<string, string[]>};
export const skeleton = (s: string) => norm(s).replace(/[^a-z]/g, '').replace(/[aeiouyh]/g, '').replace(/(.)\1+/g, '$1');
export function buildVocab(keys: Iterable<string>): Vocab {
  const n = new Map<string, number>();
  for (const k of keys) for (const w of k.split(' ')) if (w.length >= 4 && /^[a-z]+$/.test(w)) n.set(w, (n.get(w) ?? 0) + 1);
  const skel = new Map<string, string[]>();
  for (const w of n.keys()) {
    const k = skeleton(w);
    if (k.length >= 2) skel.set(k, [...(skel.get(k) ?? []), w]);
  }
  return {words: [...n.keys()], n, skel};
}
/** Damerau–Levenshtein distance, giving up (max + 1) as soon as it must exceed `max` */
export function editDistance(a: string, b: string, max: number): number {
  const la = a.length, lb = b.length;
  if (Math.abs(la - lb) > max) return max + 1;
  let prev2: number[] = [], prev = Array.from({length: lb + 1}, (_, j) => j);
  for (let i = 1; i <= la; i++) {
    const cur = [i];
    let low = i;
    for (let j = 1; j <= lb; j++) {
      const cost = a[i - 1] === b[j - 1] ? 0 : 1;
      let v = Math.min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + cost);
      if (i > 1 && j > 1 && a[i - 1] === b[j - 2] && a[i - 2] === b[j - 1]) v = Math.min(v, prev2[j - 2] + 1);
      cur[j] = v;
      if (v < low) low = v;
    }
    if (low > max) return max + 1;
    prev2 = prev;
    prev = cur;
  }
  return prev[lb];
}
/** The closest known word for one mistyped word, or null. A word that sounds the same (same consonant skeleton:
 *  "godra" / Godhra) beats one that is merely one letter away ("Godda"); then the commoner word wins. */
export function closest(v: Vocab, w: string): string | null {
  if (w.length < 4 || !/^[a-z]+$/.test(w)) return null;
  const max = w.length <= 5 ? 1 : 2;
  const sk = skeleton(w);
  let best: string | null = null, bestD = 99, bestN = 0;
  for (const cand of v.words) {
    if (cand === w || cand[0] !== w[0] || Math.abs(cand.length - w.length) > 3) continue;
    const same = skeleton(cand) === sk;
    let d = Math.abs(cand.length - w.length) <= max ? editDistance(w, cand, max) : max + 1;
    if (d > max && !same) continue;
    d = Math.min(d, 2) - (same ? 0.5 : 0);
    const n = v.n.get(cand) ?? 0;
    if (d < bestD || (d === bestD && n > bestN)) (best = cand), (bestD = d), (bestN = n);
  }
  return best;
}
/** The query with its unknown words corrected, or null when nothing needed (or could be) corrected. With `rare`, a
 *  word we do hold but hardly ever (a misspelling inside one record's name, "Vadodra") is corrected too when a
 *  far commoner word is one slip away. */
export function correct(v: Vocab, q: string, rare = false): string | null {
  let changed = false;
  const out = q.split(' ').map((w) => {
    if (w.length < 4) return w;
    const n = v.n.get(w) ?? 0;
    if (!rare && (n || v.words.some((x) => x.startsWith(w)))) return w;
    if (rare && (!n || n > 2)) return w;
    const c = closest(v, w);
    if (!c || c === w || (rare && (v.n.get(c) ?? 0) < 10 * n)) return w;
    changed = true;
    return c;
  });
  return changed ? out.join(' ') : null;
}

const natural = new Intl.Collator('en', {numeric: true, sensitivity: 'base'});
/** "Package 2" before "Package 10" */
export const naturalCompare = (a: string, b: string) => natural.compare(a, b);

/** Everything the search needs, from d/search.json and the cities (already shaped as places). */
export function prepare(ix: SearchIndex, places: SearchPlace[], local?: (name: string) => string | null): Prepared {
  // `local`: a name in the page's language (contract 2.36); it is searched beside the English one
  const plus = (key: string, ...names: string[]) => {
    if (!local) return key;
    const more = names.map((n) => local(n)).filter((x): x is string => !!x).map(norm).filter(Boolean);
    return more.length ? [key, ...more].join(' ') : key;
  };
  const placeKeys = places.map((p) => plus(canon(norm(p.t === 'nh' ? p.n.replace(/^NH\s*/i, 'nh ') : p.n)), p.n));
  const projectKeys = ix.projects.map((p) => plus(canon(norm(p[1])), p[1]));
  const corridorKeys = (ix.corridors ?? []).map((c) => [...new Set([c[1], ...c[2].split('|')].map((x) => canon(norm(x))).filter(Boolean).concat(local && local(c[1]) ? [norm(local(c[1])!)] : []))]);
  const metroKeys = (ix.metro ?? []).map((m) => plus(canon(norm(`${m[1]} ${m[2]} ${m[7]}`)), m[1], m[2]));
  const cityKeys = (ix.cities ?? []).map((c) => [...new Set([c[1] + ' metro', ...c[5].split('|'), c[1]].map((x) => canon(norm(x))).concat(local && local(c[1]) ? [norm(local(c[1])!)] : []))]);
  const railKeys = (ix.rail ?? []).map((r) => plus(canon(norm(r[1])), r[1]));
  const byId = new Map(ix.projects.map((p, i) => [p[0], i] as [string, number]));
  const parentOf = new Map<number, number>();
  ix.projects.forEach((p, i) => {
    const m = /^(.+?)-(?:package|pkg|section|phase)-[a-z0-9-]+$/.exec(p[0]);
    const parent = m ? byId.get(m[1]) : undefined;
    if (parent !== undefined) parentOf.set(i, parent);
  });
  function* allKeys() {
    yield* placeKeys;
    yield* projectKeys;
    for (const k of corridorKeys) yield* k;
    yield* metroKeys;
    for (const k of cityKeys) yield* k;
    yield* railKeys;
  }
  return {
    ...ix,
    places,
    placeKeys,
    projectKeys,
    byId,
    corridorKeys,
    metroKeys,
    cityKeys,
    railKeys,
    groups: groupPlaces(places),
    railById: new Map((ix.rail ?? []).map((r, i) => [r[0], i] as [string, number])),
    metroById: new Map((ix.metro ?? []).map((m, i) => [m[0], i] as [string, number])),
    vocab: buildVocab(allKeys()),
    parentOf,
    hasLocal: !!local,
  };
}

export type Hit =
  | {kind: 'place'; place: SearchPlace; score: number; group?: SearchPlace[]}
  | {kind: 'project'; project: SearchProject; score: number}
  | {kind: 'corridor'; corridor: SearchCorridor; score: number}
  | {kind: 'metro'; metro: SearchMetro; score: number}
  | {kind: 'city'; city: SearchCity; score: number}
  | {kind: 'rail'; rail: SearchRail; score: number};

const TYPE_BOOST: Record<SearchPlace['t'], number> = {pc: 0.3, district: 0.25, state: 0.2, city: 0.15, nh: 0.1};

function score(key: string, q: string): number {
  if (!q) return 0;
  if (key === q) return 10;
  if (key.startsWith(q)) return 7;
  if (key.includes(' ' + q)) return 5;
  if (key.includes(q)) return 2;
  // every word of the query starts a word of the key ("bengaluru pink" -> "namma metro pink line … bengaluru")
  const qs = q.split(' ');
  if (qs.length > 1) {
    const ks = key.split(' ');
    if (qs.every((w) => ks.some((k) => k.startsWith(w)))) return 3;
  }
  return 0;
}
const best = (keys: string[], q: string) => keys.reduce((a, k) => Math.max(a, score(k, q)), 0);
// type order when scores tie: expressways and corridors first, then projects, metro lines, metro cities, places
const CAPS: Record<Hit['kind'], number> = {corridor: 3, project: 4, metro: 6, city: 2, rail: 3, place: 5};

/** NH numbers however they are typed: "nh48", "NH-48", "nh 48", "n.h. 48", "national highway 48", "48" */
const NH_Q = /^(?:(?:nh|n h|national highway|highway)\s*)?0*(\d{1,3}[a-z]?)$/;

function run(ix: Prepared, nq: string): Hit[] {
  let q = nq;
  const nh = NH_Q.exec(q);
  if (nh) q = 'nh ' + nh[1];
  const hits: Hit[] = [];
  ix.places.forEach((p, i) => {
    // "NH 1" also lists "NH 1 (old)" (records whose name or field gives the pre-2010 number) right after "NH 1"
    const s = nh && ix.placeKeys[i] === q + ' old' ? 9 : score(ix.placeKeys[i], q);
    // an exact place name wins over a corridor that only starts with it ("Patna" before "Patna (Bakhtiyarpur)–Barhi…")
    if (s) hits.push({kind: 'place', place: p, score: s + (s === 10 ? 1 : 0) + TYPE_BOOST[p.t] + (p.t === 'city' ? (3 - Math.min(3, p.k ?? 3)) * 0.02 : Math.min(p.p.length, 200) / 1000)});
  });
  if (!nh) {
    const proj = new Map<number, number>();
    ix.projects.forEach((p, i) => {
      const s = score(ix.projectKeys[i], nq);
      // a short query ("VME") inside a longer word ("improvment") is noise
      if (s && (s > 2 || nq.length > 4)) proj.set(i, s - 1.5);
    });
    // a parent ranks above its own packages ("Samruddhi" -> the expressway, then Package 1, 2, …)
    for (const [i, s] of [...proj]) {
      const parent = ix.parentOf.get(i);
      if (parent !== undefined && (proj.get(parent) ?? 0) <= s) proj.set(parent, s + 0.4);
    }
    for (const [i, s] of proj) hits.push({kind: 'project', project: ix.projects[i], score: s});
    (ix.corridors ?? []).forEach((c, i) => {
      const s = best(ix.corridorKeys[i], nq);
      // a corridor's own name or alias outranks a place or package of the same words; whole corridors before sections
      if (s) hits.push({kind: 'corridor', corridor: c, score: s + 3 + (c[8] ? 0 : 0.3) + Math.min(c[6], 60) / 1000});
    });
    (ix.metro ?? []).forEach((m, i) => {
      const s = score(ix.metroKeys[i], nq);
      if (s) hits.push({kind: 'metro', metro: m, score: s - 1 + (/\bline\b/.test(nq) && ix.metroKeys[i].includes(nq + ' ') ? 0.2 : 0) - (/extension/i.test(m[1]) ? 0.3 : 0)});
    });
    (ix.cities ?? []).forEach((c, i) => {
      const s = best(ix.cityKeys[i], nq);
      if (s) hits.push({kind: 'city', city: c, score: s + (/metro|rrts|namo/.test(nq) ? 2.5 : -0.5)});
    });
    (ix.rail ?? []).forEach((r, i) => {
      const s = score(ix.railKeys[i], nq);
      if (s) hits.push({kind: 'rail', rail: r, score: s - 1.2});
    });
  }
  // equal scores: names in natural order (Package 1, 2, … 10), so the list does not read 1, 10, 11
  const label = (h: Hit) => (h.kind === 'place' ? h.place.n : h.kind === 'project' ? h.project[11] || h.project[1] : h.kind === 'corridor' ? h.corridor[1] : h.kind === 'metro' ? h.metro[1] : h.kind === 'city' ? h.city[1] : h.rail[1]);
  hits.sort((a, b) => b.score - a.score || (a.kind === b.kind && a.kind !== 'place' ? naturalCompare(label(a), label(b)) : 0));
  return hits;
}

export type Found = {hits: Hit[]; /** the words the search read the query as, when it corrected a misspelling */ corrected: string | null};

export function queryCore(ix: Prepared, raw: string, limit = 8): Found {
  const nq = canon(norm(raw));
  if (!nq) return {hits: [], corrected: null};
  let hits = run(ix, nq);
  let corrected: string | null = null;
  if (!hits.length) {
    const alt = correct(ix.vocab, nq);
    if (alt) {
      hits = run(ix, alt);
      if (hits.length) corrected = alt;
    }
  } else {
    // the misspelling exists in one record's name ("Vadodra Expressway"): the place it means comes first
    const alt = correct(ix.vocab, nq, true);
    const more = alt ? run(ix, alt) : [];
    if (more.length) {
      corrected = alt;
      const idOf = (h: Hit) => h.kind + ':' + (h.kind === 'place' ? h.place.t + h.place.n + (h.place.s ?? '') : h.kind === 'project' ? h.project[0] : h.kind === 'corridor' ? h.corridor[0] : h.kind === 'metro' ? h.metro[0] : h.kind === 'city' ? h.city[0] : h.rail[0]);
      const seen = new Set(more.map(idOf));
      hits = [...more, ...hits.filter((h) => !seen.has(idOf(h)))];
    }
  }
  // one result per place: its city, district and MP seats collapse into the best-scoring one, shown as the default kind
  const seenGroup = new Set<string>();
  for (let i = 0; i < hits.length; i++) {
    const h = hits[i];
    if (h.kind !== 'place') continue;
    const k = groupKey(h.place);
    const g = k ? ix.groups.get(k) : null;
    if (!k || !g || g.length < 2) continue;
    if (seenGroup.has(k)) {
      hits.splice(i--, 1);
      continue;
    }
    seenGroup.add(k);
    hits[i] = {kind: 'place', place: g[0], score: h.score, group: g};
  }
  const taken: Record<string, number> = {};
  const out: Hit[] = [];
  for (const h of hits) {
    if ((taken[h.kind] ?? 0) >= CAPS[h.kind]) continue;
    taken[h.kind] = (taken[h.kind] ?? 0) + 1;
    out.push(h);
    if (out.length >= limit) break;
  }
  return {hits: out, corrected};
}
