// Lazy national layers for the home map: metro lines and stations (d/metro.json), rail projects (d/rail.json) and fast
// trains (d/fast.json: HSR, semi-high-speed, Namo Bharat RRTS). All derived from OpenStreetMap (ODbL); most rail lines
// are approximate straight lines.
import {asset} from '@/lib/paths';
import {STATUS_KEYS} from '@/lib/status';
import {roadStatusKey} from '@/lib/roads';

type MetroCompact = {
  attribution: string;
  lines: [id: string, name: string, city: string, status: string, colour: string, approx: 0 | 1, late: 0 | 1, parts: number[][]][];
  /** lines: indices into `lines` (the lines the station serves) */
  stations: [x: number, y: number, name: string, colour: string, open: 0 | 1, lines?: number[]][];
};
type RailCompact = {ids: string[]; n?: string[]; s: number[]; l: number[]; a: number[]; g: number[][][]};

/** metro status -> line style: 0 open (solid), 1 being built / approved (dashed), 2 status not confirmed (dotted) */
export const metroDash = (status: string) => (status === 'partly_open' || status === 'fully_open' ? 0 : status === 'not_confirmed' ? 2 : 1);

let metroP: Promise<{lines: GeoJSON.FeatureCollection; stations: GeoJSON.FeatureCollection}> | null = null;
export function loadMetroLayer() {
  if (!metroP)
    metroP = fetch(asset('d/metro.json'))
      .then((r) => {
        if (!r.ok) throw new Error('metro ' + r.status);
        return r.json() as Promise<MetroCompact>;
      })
      .then((m) => {
        const dec = (flat: number[]) => {
          const pts: number[][] = [];
          for (let k = 0; k < flat.length; k += 2) pts.push([flat[k] / 1e4, flat[k + 1] / 1e4]);
          return pts;
        };
        const lines: GeoJSON.FeatureCollection = {
          type: 'FeatureCollection',
          features: m.lines.map(([id, n, city, st, c, a, late, parts]) => ({
            type: 'Feature',
            properties: {id, n, city, st, c, a, late, d: metroDash(st), kind: 'metro'},
            geometry: parts.length === 1 ? {type: 'LineString', coordinates: dec(parts[0])} : {type: 'MultiLineString', coordinates: parts.map(dec)},
          })),
        };
        const stations: GeoJSON.FeatureCollection = {
          type: 'FeatureCollection',
          features: m.stations.map(([x, y, n, c, o, li]) => ({
            type: 'Feature',
            properties: {n, c, o, kind: 'station', ln: (li ?? []).map((i) => m.lines[i]?.[1]).filter(Boolean).join('|'), lc: (li ?? []).map((i) => m.lines[i]?.[4] ?? '').join('|'), lid: (li ?? []).map((i) => m.lines[i]?.[0]).filter(Boolean).join('|')},
            geometry: {type: 'Point', coordinates: [x / 1e4, y / 1e4]},
          })),
        };
        return {lines, stations};
      })
      .catch((e) => {
        metroP = null;
        throw e;
      });
  return metroP;
}

type FastCompact = {
  attribution: string;
  lines: [id: string, name: string, src: 'rail' | 'metro', status: string, approx: 0 | 1, late: 0 | 1, parts: number[][]][];
  stations: [x: number, y: number, name: string, open: 0 | 1, lines?: string][];
};
/** fast-train status -> 0 running or being built (full symbol), 1 sanctioned / not confirmed (faded) */
const fastFaint = (src: string, st: string) => (src === 'metro' ? st === 'not_confirmed' || st === 'awaiting_approval' : st === 'sanctioned' || st === 'sanctioned_not_started' || st === 'not_published');

/** announced or still at the study (DPR) stage: not approved, no works. Drawn as a dashed line of its own. */
export const fastPlanned = (st: string) => st === 'announced' || st === 'dpr' || st === 'awaiting_approval' || st === 'proposed';

let fastP: Promise<{lines: GeoJSON.FeatureCollection; stations: GeoJSON.FeatureCollection}> | null = null;
/** d/fast.json: the HSR, semi-high-speed rail and the Namo Bharat RRTS (the "Fast trains" filter), ~7 KB */
export function loadFastLayer() {
  if (!fastP)
    fastP = fetch(asset('d/fast.json'))
      .then((r) => {
        if (!r.ok) throw new Error('fast ' + r.status);
        return r.json() as Promise<FastCompact>;
      })
      .then((c) => {
        const dec = (flat: number[]) => {
          const pts: number[][] = [];
          for (let k = 0; k < flat.length; k += 2) pts.push([flat[k] / 1e4, flat[k + 1] / 1e4]);
          return pts;
        };
        const lines: GeoJSON.FeatureCollection = {
          type: 'FeatureCollection',
          features: c.lines.map(([id, n, src, st, a, late, parts]) => ({
            type: 'Feature',
            properties: {id, n, src, st, a, late, f: fastFaint(src, st) ? 1 : 0, p: fastPlanned(st) ? 1 : 0, kind: 'fast'},
            geometry: parts.length === 1 ? {type: 'LineString', coordinates: dec(parts[0])} : {type: 'MultiLineString', coordinates: parts.map(dec)},
          })),
        };
        const stations: GeoJSON.FeatureCollection = {
          type: 'FeatureCollection',
          features: c.stations.map(([x, y, n, o, ln]) => ({type: 'Feature', properties: {n, o, kind: 'station', ln: ln ?? '', lc: '', lid: ''}, geometry: {type: 'Point', coordinates: [x / 1e4, y / 1e4]}})),
        };
        return {lines, stations};
      })
      .catch((e) => {
        fastP = null;
        throw e;
      });
  return fastP;
}

let railP: Promise<GeoJSON.FeatureCollection> | null = null;
export function loadRailLayer() {
  if (!railP)
    railP = fetch(asset('d/rail.json'))
      .then((r) => {
        if (!r.ok) throw new Error('rail ' + r.status);
        return r.json() as Promise<RailCompact>;
      })
      .then((c) => ({
        type: 'FeatureCollection' as const,
        features: c.ids.map((id, i) => {
          const parts = c.g[i].map((flat) => {
            const pts: number[][] = [];
            for (let k = 0; k < flat.length; k += 2) pts.push([flat[k] / 1000, flat[k + 1] / 1000]);
            return pts;
          });
          return {
            type: 'Feature' as const,
            properties: {id, n: c.n?.[i] ?? '', s: c.s[i], late: c.l[i], a: c.a[i], kind: 'rail'},
            geometry: parts.length === 1 ? {type: 'LineString' as const, coordinates: parts[0]} : {type: 'MultiLineString' as const, coordinates: parts},
          };
        }),
      }))
      .catch((e) => {
        railP = null;
        throw e;
      });
  return railP;
}

type StateCompact = {attribution: string[]; lines: [id: string, name: string, layer: 'sh' | 'cr', status: string, label: string | null, late: 0 | 1, approx: 0 | 1, parts: number[][]][]};
let stateP: Promise<GeoJSON.FeatureCollection> | null = null;
/** d/roads-map.json: the mapped state highway and city road works (the "State & city roads" filter, off until asked
 *  for). `s` is the site's status index, so the lines take the same colours as the highways. */
export function loadStateLayer() {
  if (!stateP)
    stateP = fetch(asset('d/roads-map.json'))
      .then((r) => {
        if (!r.ok) throw new Error('state roads ' + r.status);
        return r.json() as Promise<StateCompact>;
      })
      .then((c) => ({
        type: 'FeatureCollection' as const,
        features: (c.lines ?? []).map(([id, n, l, st, sl, late, a, parts]) => {
          const pts = parts.map((flat) => {
            const out: number[][] = [];
            for (let k = 0; k < flat.length; k += 2) out.push([flat[k] / 1e4, flat[k + 1] / 1e4]);
            return out;
          });
          return {
            type: 'Feature' as const,
            properties: {id, n, l, st, sl: sl ?? '', late, a, s: STATUS_KEYS.indexOf(roadStatusKey(st, !!late)), kind: 'state'},
            geometry: pts.length === 1 ? {type: 'LineString' as const, coordinates: pts[0]} : {type: 'MultiLineString' as const, coordinates: pts},
          };
        }),
      }))
      .catch((e) => {
        stateP = null;
        throw e;
      });
  return stateP;
}
