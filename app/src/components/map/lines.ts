// Loads /d/lines.json (compact national overview) and turns it into GeoJSON once per session.
import {asset} from '@/lib/paths';
import {STATUS_KEYS} from '@/lib/status';

type Compact = {as_of: string; ids: string[]; s: number[]; a: number[]; x?: number[]; m?: number[]; g: (number[] | number[][])[]};
/** x: 1 = expressway package (the map's Expressways filter), 0 = other road */
/** m: 1 = maintenance, safety or other contract leading its stretch (the map's Maintenance filter, off by default) */
export type LineProps = {id: string; s: number; a: number; x: number; m: number};
export type Collection = GeoJSON.FeatureCollection<GeoJSON.Geometry, LineProps>;

let promise: Promise<Collection> | null = null;

export function loadLines(): Promise<Collection> {
  if (!promise)
    promise = fetch(asset('d/lines.json'))
      .then((r) => {
        if (!r.ok) throw new Error('lines ' + r.status);
        return r.json() as Promise<Compact>;
      })
      .then((c) => {
        const features: GeoJSON.Feature<GeoJSON.Geometry, LineProps>[] = [];
        for (let i = 0; i < c.ids.length; i++) {
          const g = c.g[i];
          const props = {id: c.ids[i], s: c.s[i], a: c.a[i], x: c.x?.[i] ?? 0, m: c.m?.[i] ?? 0};
          if (typeof g[0] === 'number') {
            const p = g as number[];
            features.push({type: 'Feature', properties: props, geometry: {type: 'Point', coordinates: [p[0] / 1000, p[1] / 1000]}});
          } else {
            const parts = (g as number[][]).map((flat) => {
              const pts: number[][] = [];
              for (let k = 0; k < flat.length; k += 2) pts.push([flat[k] / 1000, flat[k + 1] / 1000]);
              return pts;
            });
            features.push({
              type: 'Feature',
              properties: props,
              geometry: parts.length === 1 ? {type: 'LineString', coordinates: parts[0]} : {type: 'MultiLineString', coordinates: parts},
            });
          }
        }
        return {type: 'FeatureCollection', features} as Collection;
      })
      .catch((e) => {
        promise = null;
        throw e;
      });
  return promise!;
}

export const statusIndex = (k: string) => STATUS_KEYS.indexOf(k as (typeof STATUS_KEYS)[number]);
