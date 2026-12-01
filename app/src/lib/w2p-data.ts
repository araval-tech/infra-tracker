// Build-time reader for .data/w2p.json (scripts/prepare-w2p.mjs): what the living-map highway pages need beyond their
// view models. Server components only (static export: runs during `next build`).
import {existsSync, readFileSync} from 'node:fs';
import {join} from 'node:path';
import type {W2Move, W2Corridor, W2Window} from '@/components/w2p/types';

type W2P = {
  as_of: string;
  moves: Record<string, W2Move[]>;
  corridors: Record<string, W2Corridor>;
  /** ids: the lines to light (one per stretch: a record drawn as another record lights that one); n: the records drawn */
  nh: Record<string, {bbox: [number, number, number, number]; ids: string[]; n?: number}>;
  states: Record<string, {ids: string[]; n?: number; bbox?: [number, number, number, number] | null}>;
  roads: Record<string, {bbox: [number, number, number, number] | null; ids: string[]}>;
  window: W2Window;
};
const EMPTY: W2P = {as_of: '', moves: {}, corridors: {}, nh: {}, states: {}, roads: {}, window: {as_of: '', horizon: '', since: '', opened: [], due: [], undated: []}};
let cache: W2P | null = null;
function w2p(): W2P {
  if (!cache) {
    const f = join(process.cwd(), '.data', 'w2p.json');
    cache = existsSync(f) ? {...EMPTY, ...(JSON.parse(readFileSync(f, 'utf8')) as Partial<W2P>)} : EMPTY;
  }
  return cache;
}

/** the bid-deadline moves of a project's tenders, keyed by tender row id (only the ones it has) */
export function movesFor(tenderIds: string[]): Record<string, W2Move[]> {
  const all = w2p().moves;
  const out: Record<string, W2Move[]> = {};
  for (const id of tenderIds) if (all[id]) out[id] = all[id];
  return out;
}
export const corridorPath = (slug: string): W2Corridor | null => w2p().corridors[slug] ?? null;
export const nhBox = (slug: string) => w2p().nh[slug] ?? null;
export const stateIds = (slug: string) => w2p().states[slug] ?? null;
export const roadsBox = (slug: string) => w2p().roads[slug] ?? null;
export const openingWindow = (): W2Window => w2p().window;
