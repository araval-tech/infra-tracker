// Lazy search over places (MP seats, districts, states, NH numbers, cities and towns) and project names. Loaded on
// first intent. Cities come from the map's places file; the projects near a city are worked out in the browser from
// the national route lines (routes within its radius) plus, for a district headquarters, its district's projects.
import {asset} from '@/lib/paths';
import {getT, type Locale} from '@/i18n';
import {loadNames} from '@/lib/names-client';
import type {SearchIndex, SearchPlace, SearchProject, SearchCorridor, SearchMetro, SearchCity, SearchRail, NearAwards} from '@/lib/model';
import {loadPlaces, segKm} from '../map/places';
import {loadLines, type Collection} from '../map/lines';
import {loadRailLayer, loadMetroLayer, loadFastLayer} from '../map/layers';

const promises = new Map<string, Promise<Prepared>>();


export {norm, groupKey, placeGroup, canon, type Prepared, type Hit} from './search-core';
import {norm, canon, placeGroup, prepare, queryCore, skeleton, ALIAS, type Prepared, type Hit, type Found} from './search-core';

/** The search index; on another language's pages (`locale`) every name is also found by its name in that language
 *  (data contract 2.36, lib/names-client.ts), which is what the results show. */
export function loadSearch(locale: Locale = 'en'): Promise<Prepared> {
  let promise = promises.get(locale);
  if (!promise) {
    promise = Promise.all([
      fetch(asset('d/search.json')).then((r) => {
        if (!r.ok) throw new Error('search ' + r.status);
        return r.json() as Promise<SearchIndex>;
      }),
      loadPlaces().catch(() => null),
      loadNames(locale),
    ])
      .then(([ix, pl, named]) => {
        const places = [...ix.places];
        if (pl)
          for (let i = 0; i < pl.count; i++) {
            const x = pl.lon[i], y = pl.lat[i], r = pl.radius[i];
            // frame a little more than the search radius, so the neighbouring towns show too
            const dy = (1.5 * r) / 111.32, dx = (1.5 * r) / (111.32 * Math.cos((y * Math.PI) / 180));
            places.push({t: 'city', n: pl.name[i], s: pl.state[i] ?? undefined, b: [x - dx, y - dy, x + dx, y + dy], p: [], i, c: [x, y], r, k: pl.kind[i], cl: pl.cls[i]});
          }
        loadLines()
          .then((c) => (lines = c))
          .catch(() => {});
        const t = getT(locale);
        // a name's form in the page's language, when it has one (null: the English one only)
        const local = named ? (x: string) => {
          const y = t.named(x);
          return y !== x ? y : null;
        } : undefined;
        return prepare(ix, places, local);
      })
      .catch((e) => {
        promises.delete(locale);
        throw e;
      });
    promises.set(locale, promise);
  }
  return promise;
}

/** The results for what was typed; `corrected` is set when a misspelling was read as another word ("godra" -> Godhra). */
export function search(ix: Prepared, raw: string, limit = 8): Found {
  const found = queryCore(ix, raw, limit);
  if (lines) for (const h of found.hits) if (h.kind === 'place' && h.place.t === 'city' && !h.place.near) computeNear(ix, h.place, lines);
  return found;
}
export const query = (ix: Prepared, raw: string, limit = 8): Hit[] => search(ix, raw, limit).hits;

/** i18n key for a place's kind ("District", "City", "Town", …) */
export const placeTypeKey = (p: SearchPlace) => (p.t === 'city' ? ((p.cl ?? 4) <= 3 ? 'search.type.city' : 'search.type.town') : 'search.type.' + p.t);

export function findPlace(ix: Prepared, t: string, n: string): SearchPlace | null {
  const key = canon(t === 'nh' ? norm(n.replace(/^NH\s*/i, 'nh ')) : norm(n));
  // the same name can be filed under two states (a multi-state record): the one with more projects wins
  let best: SearchPlace | null = null;
  ix.places.forEach((p, i) => {
    if (p.t === t && ix.placeKeys[i] === key && (!best || (t === 'city' ? (p.cl ?? 4) < (best.cl ?? 4) : p.p.length > best.p.length))) best = p;
  });
  return best;
}

// ---------------------------------------------------------------- cities: projects nearby
let lines: Collection | null = null;
const boxes = new WeakMap<object, [number, number, number, number]>();

function computeNear(ix: Prepared, place: SearchPlace, col: Collection) {
  if (!place.c) return place;
  const [x, y] = place.c;
  const r = place.r ?? 15;
  const dy = r / 111.32, dx = r / (111.32 * Math.cos((y * Math.PI) / 180));
  const near = new Set<number>();
  for (const f of col.features) {
    const g = f.geometry;
    const parts = g.type === 'LineString' ? [g.coordinates] : g.type === 'MultiLineString' ? g.coordinates : [];
    let b = boxes.get(f);
    if (!b) {
      b = [180, 90, -180, -90];
      for (const l of parts) for (const [px, py] of l) (b[0] = Math.min(b[0], px)), (b[1] = Math.min(b[1], py)), (b[2] = Math.max(b[2], px)), (b[3] = Math.max(b[3], py));
      boxes.set(f, b);
    }
    if (b[0] > x + dx || b[2] < x - dx || b[1] > y + dy || b[3] < y - dy) continue;
    hit: for (const l of parts) for (let k = 1; k < l.length; k++) if (segKm(x, y, l[k - 1][0], l[k - 1][1], l[k][0], l[k][1]) <= r) {
      const i = ix.byId.get(f.properties.id);
      if (i !== undefined) near.add(i);
      break hit;
    }
  }
  // a capital or district headquarters also lists the projects NHAI files under its district (spellings vary:
  // Jagtial / Jagitial), routes or not
  if (place.k === 1 || place.k === 2) {
    const key = skeleton(place.n);
    ix.places.forEach((q) => {
      if (q.t === 'district' && (q.s ?? '') === (place.s ?? '') && skeleton(q.n) === key) for (const i of q.p) near.add(i);
    });
  }
  place.p = [...near].sort((a, b) => a - b);
  place.near = true;
  return place;
}

/** Fills a city's project list (needs the national route lines; already loaded by the home map). */
export async function ensureNear(ix: Prepared, place: SearchPlace): Promise<SearchPlace> {
  if (place.t !== 'city' || place.near) return place;
  try {
    lines = lines ?? (await loadLines());
  } catch {
    return place;
  }
  return computeNear(ix, place, lines);
}

// ---------------------------------------------------------------- the place view: everything near one place
/**
 * What one place lists, every type: highways and expressways (a city: routes within its radius plus, for a district
 * headquarters, the district's; a district or MP seat: what NHAI files under it), rail works, metro lines and fast
 * trains (routes within the radius of the city, or of the seat's centre; a route-less rail project whose name or
 * districts name the place), and the area the tenders come from.
 */
export type Area = {
  place: SearchPlace;
  group: SearchPlace[];
  /** the point and radius the rail, metro and fast-train routes are matched around; null: no point known */
  centre: [number, number] | null;
  radius: number;
  /** the name they are matched around ("Vadodara") */
  around: string;
  hw: number[];
  rail: number[];
  metro: number[];
  fast: {src: 'rail' | 'metro'; i: number}[];
  /** live tenders: the district (display name) or null for the whole state */
  district: string | null;
  state: string | null;
  /** metro cities (ix.cities[].city) in the area: their contract awards */
  metroCities: string[];
  /** a city that is a district headquarters: the district whose NHAI projects it also lists (computeNear) */
  hqDistrict: string | null;
};

type FC = GeoJSON.FeatureCollection;
function idsNear(fc: FC | null, x: number, y: number, r: number): Set<string> {
  const out = new Set<string>();
  if (!fc) return out;
  const dy = r / 111.32, dx = r / (111.32 * Math.cos((y * Math.PI) / 180));
  for (const f of fc.features) {
    const g = f.geometry;
    const parts = g.type === 'LineString' ? [g.coordinates] : g.type === 'MultiLineString' ? g.coordinates : [];
    let b = boxes.get(f);
    if (!b) {
      b = [180, 90, -180, -90];
      for (const l of parts) for (const [px, py] of l) (b[0] = Math.min(b[0], px)), (b[1] = Math.min(b[1], py)), (b[2] = Math.max(b[2], px)), (b[3] = Math.max(b[3], py));
      boxes.set(f, b);
    }
    if (b[0] > x + dx || b[2] < x - dx || b[1] > y + dy || b[3] < y - dy) continue;
    hit: for (const l of parts) for (let k = 1; k < l.length; k++) if (segKm(x, y, l[k - 1][0], l[k - 1][1], l[k][0], l[k][1]) <= r) {
      out.add(String(f.properties?.id ?? ''));
      break hit;
    }
  }
  return out;
}
/** "Vadodara" as a whole word in a name ("Vadodara – Ratlam 3rd and 4th line", "Ahmedabad and Gandhinagar") */
const namesWord = (name: string, word: string) => !!word && (' ' + norm(name) + ' ').includes(' ' + word + ' ');

const areaCache = new Map<SearchPlace, Promise<Area>>();
export function ensureArea(ix: Prepared, place: SearchPlace): Promise<Area> {
  let p = areaCache.get(place);
  if (!p) {
    p = buildArea(ix, place);
    areaCache.set(place, p);
    p.catch(() => areaCache.delete(place));
  }
  return p;
}
async function buildArea(ix: Prepared, place: SearchPlace): Promise<Area> {
  // a state: everything filed under it; an NH number: its highways
  if (place.t === 'state' || place.t === 'nh') {
    const st = place.t === 'state' ? place.n : null;
    const metroState = new Set((ix.cities ?? []).filter((c) => c[2] === st).map((c) => c[1]));
    const rail: number[] = [], metro: number[] = [], fast: Area['fast'] = [];
    if (st) {
      (ix.rail ?? []).forEach((r, i) => r[2].split(', ').includes(st) && (r[8] === 'fast' ? fast.push({src: 'rail', i}) : rail.push(i)));
      (ix.metro ?? []).forEach((m, i) => metroState.has(m[2]) && (m[8] === 'fast' ? fast.push({src: 'metro', i}) : metro.push(i)));
    }
    return {place, group: [place], centre: null, radius: 0, around: place.n, hw: place.p, rail, metro, fast, district: null, state: st, metroCities: [...metroState], hqDistrict: null};
  }
  const group = placeGroup(ix, place);
  const city = place.t === 'city' ? place : group.find((g) => g.t === 'city') ?? null;
  const seat = place.t === 'pc' ? place : null;
  if (place.t === 'city') await ensureNear(ix, place);
  const centre = city?.c ?? seat?.c ?? group.find((g) => g.t === 'pc' && g.c)?.c ?? null;
  const radius = city?.r ?? 30;
  const aroundPlace = city ?? group[0] ?? place;
  const around = aroundPlace.t === 'city' ? aroundPlace.n : aroundPlace.n.replace(/\s*\((SC|ST)\)$/, '').replace(/ (North|South|East|West|Central|Urban|Sahib)$/, '');
  const word = norm(around).split(' ').map((w) => ALIAS[w] ?? w).join(' ');
  const [rail, metro, fast] = await Promise.all([loadRailLayer().catch(() => null), loadMetroLayer().catch(() => null), loadFastLayer().catch(() => null)]);
  const near = (fc: FC | null | undefined) => (centre && fc ? idsNear(fc, centre[0], centre[1], radius) : new Set<string>());
  const railNear = near(rail), metroNear = near(metro?.lines), fastNear = near(fast?.lines);
  const state = place.s ?? city?.s ?? null;
  const district = place.t === 'district' ? place.n : group.find((g) => g.t === 'district')?.n ?? (city && (city.k === 1 || city.k === 2) ? city.n : null);
  const railOut: number[] = [], metroOut: number[] = [], fastOut: Area['fast'] = [];
  const inState = (states: string) => !state || states.split(', ').includes(state);
  (ix.rail ?? []).forEach((r, i) => {
    const hit = railNear.has(r[0]) || fastNear.has(r[0]) || (inState(r[2]) && (namesWord(r[1], word) || (!!district && (r[9] ?? '').split('|').some((d) => norm(d) === norm(district)))));
    if (!hit) return;
    if (r[8] === 'fast') fastOut.push({src: 'rail', i});
    else railOut.push(i);
  });
  const metroCities = new Set<string>();
  (ix.metro ?? []).forEach((m, i) => {
    const hit = metroNear.has(m[0]) || fastNear.has(m[0]) || ((!state || (ix.cities ?? []).some((c) => c[1] === m[2] && c[2] === state)) && namesWord(m[2], word));
    if (!hit) return;
    if (m[8] === 'fast') fastOut.push({src: 'metro', i});
    else (metroOut.push(i), metroCities.add(m[2]));
  });
  const hqDistrict = place.t === 'city' && (place.k === 1 || place.k === 2) ? ix.places.find((q) => q.t === 'district' && (q.s ?? '') === (place.s ?? '') && skeleton(q.n) === skeleton(place.n))?.n ?? null : null;
  return {place, group, centre, radius, around, hw: place.p, rail: railOut, metro: metroOut, fast: fastOut, district, state, metroCities: [...metroCities], hqDistrict};
}

let nearP: Promise<NearAwards> | null = null;
/** d/near.json: contract awards (metro corporations' pages, and highway award events that pass the evidence gate) */
export function loadNear(): Promise<NearAwards> {
  if (!nearP)
    nearP = fetch(asset('d/near.json'))
      .then((r) => {
        if (!r.ok) throw new Error('near ' + r.status);
        return r.json() as Promise<NearAwards>;
      })
      .catch((e) => {
        nearP = null;
        throw e;
      });
  return nearP;
}
