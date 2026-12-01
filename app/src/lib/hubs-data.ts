// Build files of the hub, list and directory pages (scripts/prepare-hubs.mjs). Build-time only.
import {existsSync, readFileSync} from 'node:fs';
import {join} from 'node:path';

const DIR = join(process.cwd(), '.data');
const cache = new Map<string, unknown>();
function readOpt<X>(name: string, fallback: X): X {
  if (!cache.has(name)) cache.set(name, existsSync(join(DIR, name)) ? JSON.parse(readFileSync(join(DIR, name), 'utf8')) : fallback);
  return cache.get(name) as X;
}

/** The state directory's India map: SVG paths in a w × h box (Web Mercator). `land` is the Survey of India outline
 *  (the only outer boundary and coast drawn); `states` are fills clipped to it; `edges` the internal state lines. */
export type HubsMap = {w: number; h: number; land: string; states: {slug: string; name: string; d: string}[]; edges: {a: string; b: string; d: string}[]};
export const getHubsMap = () => readOpt<HubsMap | null>('hubs-map.json', null);

/** A change's previous record (status and work-done changes): when NHAI's record held the old value, NHAI's words. */
export type Receipt = {prev: string; at: string; src: string | null; raw?: [string | null, string | null]};
export const getReceipts = () => readOpt<Record<string, Receipt>>('receipts.json', {});

/** A state's box [w, s, e, n] on the map (public/geo/states.json: the state ∩ the Survey of India land). */
export function stateBox(name: string): [number, number, number, number] | null {
  const rows = (() => {
    const key = '__states';
    if (!cache.has(key)) {
      const p = join(process.cwd(), 'public', 'geo', 'states.json');
      cache.set(key, existsSync(p) ? JSON.parse(readFileSync(p, 'utf8')) : []);
    }
    return cache.get(key) as {name: string; bbox: [number, number, number, number]}[];
  })();
  return rows.find((r) => r.name === name)?.bbox ?? null;
}

/** Highway records the national map draws with a published route (public/d/lines.json; approximate lines left out,
 *  as on the state hubs' map). */
export function drawnIds(): Set<string> {
  const key = '__drawn';
  if (!cache.has(key)) {
    const p = join(process.cwd(), 'public', 'd', 'lines.json');
    const c = existsSync(p) ? (JSON.parse(readFileSync(p, 'utf8')) as {ids: string[]; a: number[]}) : {ids: [], a: []};
    cache.set(key, new Set(c.ids.filter((_, i) => c.a[i] !== 1)));
  }
  return cache.get(key) as Set<string>;
}
