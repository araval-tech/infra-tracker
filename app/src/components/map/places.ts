// Cities and towns (GeoNames, CC BY 4.0) from /d/places.json, decoded once per session. Shared by the map labels
// and the search box. Arrays are in label priority order: index 0 (New Delhi) is placed first.
import {asset} from '@/lib/paths';

type Compact = {
  attribution: string;
  licence: string;
  states: string[];
  n: string[];
  xy: number[];
  z: number[];
  c: number[];
  k: number[];
  r: number[];
  s: number[];
  names: Record<string, Record<string, string>>;
};

export type Places = {
  attribution: string;
  count: number;
  name: string[];
  lon: Float64Array;
  lat: Float64Array;
  /** zoom from which the label may show */
  minZoom: Float32Array;
  /** size class: 0 national capital, 1 state capital, 2 city 1M+, 3 city 100k+, 4 town */
  cls: Uint8Array;
  /** 0 national capital, 1 state capital, 2 district headquarters, 3 other */
  kind: Uint8Array;
  /** search radius, km */
  radius: Uint8Array;
  state: (string | null)[];
  /** local-script names by locale ("hi", "te"), sparse */
  local: Record<string, Map<number, string>>;
};

let promise: Promise<Places> | null = null;

export function loadPlaces(): Promise<Places> {
  if (!promise)
    promise = fetch(asset('d/places.json'))
      .then((r) => {
        if (!r.ok) throw new Error('places ' + r.status);
        return r.json() as Promise<Compact>;
      })
      .then((c) => {
        const count = c.n.length;
        const lon = new Float64Array(count);
        const lat = new Float64Array(count);
        for (let i = 0; i < count; i++) {
          lon[i] = c.xy[2 * i] / 1e4;
          lat[i] = c.xy[2 * i + 1] / 1e4;
        }
        const local: Places['local'] = {};
        for (const [l, m] of Object.entries(c.names ?? {})) local[l] = new Map(Object.entries(m).map(([i, n]) => [Number(i), n]));
        return {
          attribution: c.attribution,
          count,
          name: c.n,
          lon,
          lat,
          minZoom: Float32Array.from(c.z),
          cls: Uint8Array.from(c.c),
          kind: Uint8Array.from(c.k),
          radius: Uint8Array.from(c.r),
          state: c.s.map((i) => (i >= 0 ? c.states[i] : null)),
          local,
        };
      })
      .catch((e) => {
        promise = null;
        throw e;
      });
  return promise!;
}

const localLoads = new Map<string, Promise<Map<number, string> | null>>();
/** The places' names in another language (d/places-<lang>.json, data contract 2.36), by index in loadPlaces' order;
 *  null for English, or when the file is missing or was made for another places file. */
export function loadPlaceNames(locale: string, count: number): Promise<Map<number, string> | null> {
  if (locale === 'en') return Promise.resolve(null);
  let p = localLoads.get(locale);
  if (!p) {
    p = fetch(asset(`d/places-${locale}.json`))
      .then((r) => (r.ok ? (r.json() as Promise<{n: number; names: Record<string, string>}>) : null))
      .then((d) => (d && d.n === count ? new Map(Object.entries(d.names).map(([i, n]) => [Number(i), n])) : null))
      .catch(() => null);
    localLoads.set(locale, p);
  }
  return p;
}

/** Distance in km between two lon/lat points (equirectangular; fine below a few hundred km). */
export function km(ax: number, ay: number, bx: number, by: number) {
  const k = Math.cos((((ay + by) / 2) * Math.PI) / 180);
  return Math.hypot((ax - bx) * k, ay - by) * 111.32;
}

/** Distance in km from point p to segment a-b. */
export function segKm(px: number, py: number, ax: number, ay: number, bx: number, by: number) {
  const k = Math.cos((py * Math.PI) / 180);
  const x0 = (ax - px) * k, y0 = ay - py, x1 = (bx - px) * k, y1 = by - py;
  const dx = x1 - x0, dy = y1 - y0, L = dx * dx + dy * dy;
  const t = L ? Math.max(0, Math.min(1, -(x0 * dx + y0 * dy) / L)) : 0;
  return Math.hypot(x0 + t * dx, y0 + t * dy) * 111.32;
}
