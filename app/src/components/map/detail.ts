// The detail basemap under the living map (owner, 19-Dec-2026: "can't we be drawing in actual maps so that user can
// zoom in and all", "so that everything looks connected"): OpenStreetMap's roads, railways, rivers, lakes and towns,
// as vector tiles from our own server (data/geo/detail.pmtiles, `tracker basemap build`, src/infra_tracker/basemap.py).
// Zoom 5 to 10 in the file; the map overzooms the zoom-10 tiles, which hold all their detail.
//
//   - It draws no boundary: India's outline and the state lines stay the Survey of India / NHAI basemap's
//     (app/MAP_NOTES.md), and every feature in the file is clipped to that land.
//   - Road numbers are MapLibre text drawn from our own font (`font-faces`: a 4.6 KB subset of Barlow Condensed,
//     SIL OFL; no glyph server). Town names go to the map's DOM labels (labels.ts) with the GeoNames towns, so Indic
//     names shape correctly and one collision pass places them all.
//   - Not on the low device tier (Save-Data, 2 GB, slow networks): those maps stay as light as before.
import type * as ML from 'maplibre-gl';
import {asset} from '@/lib/paths';
import type {LabelItem} from './labels';

type Expr = ML.ExpressionSpecification;
type C = (name: string) => string;

/** the file's version (its sha256, first 12), set at build time when the data has the file; '' when it does not */
export const DETAIL_VERSION = process.env.NEXT_PUBLIC_DETAIL_MAP ?? '';
export const DETAIL_SOURCE = 'detail';
export const SHIELD_FONT = 'KCH Road Numbers';
const SHIELD_IMAGE = 'kch-shield';

/** the source, or null when this build has no detail file */
export function detailUrl(): string | null {
  if (!DETAIL_VERSION) return null;
  return new URL(asset('data/geo/detail.pmtiles'), location.href).href + '?v=' + DETAIL_VERSION;
}

/** the style's `font-faces`: the road numbers' font, fetched only when a number is first drawn */
export function fontFaces(): Record<string, {url: string; 'unicode-range': string[]}[]> {
  return {[SHIELD_FONT]: [{url: new URL(asset('vendor/fonts/barlow-condensed-700-map.woff2'), location.href).href, 'unicode-range': ['U+0020', 'U+002D', 'U+0030-0039', 'U+0041-005A']}]};
}

// road kinds (basemap.py): 0 expressway, 1 national highway, 2 state highway, 3 other main road, 4 other road
const K = ['get', 'k'] as unknown as Expr;
const byZoom = (...stops: number[]) => ['interpolate', ['exponential', 1.5], ['zoom'], ...stops] as unknown as Expr;

/** the layers, bottom to top; `under` goes before the state lines, `over` after them (roads cross state lines) */
export function detailLayers(c: C): {under: ML.LayerSpecification[]; over: ML.LayerSpecification[]} {
  const src = {source: DETAIL_SOURCE};
  const under = [
    {id: 'bm-water', type: 'fill', ...src, 'source-layer': 'water', paint: {'fill-color': c('--map-water'), 'fill-antialias': true}},
    {
      id: 'bm-river',
      type: 'line',
      ...src,
      'source-layer': 'river',
      layout: {'line-join': 'round', 'line-cap': 'round'},
      paint: {'line-color': c('--map-river'), 'line-width': byZoom(5, 0.6, 8, 0.9, 10, 1.4, 13, 2.6)},
    },
  ] as ML.LayerSpecification[];
  const roadColour = (): Expr => ['match', K, [0, 1], c('--map-road-nh'), 2, c('--map-road-sh'), c('--map-road')] as unknown as Expr;
  // widths in px: national roads and expressways first, then state highways, then the rest; thin enough that the
  // tracked projects (2-7 px, in their status colours) stay the subject
  const roadWidth = (): Expr =>
    ['interpolate', ['exponential', 1.5], ['zoom'], 5, ['match', K, 0, 0.9, 1, 0.6, 0.4], 8, ['match', K, [0, 1], 1.3, 2, 0.9, 0.6], 10, ['match', K, [0, 1], 2.2, 2, 1.6, 3, 1.2, 0.8], 12.5, ['match', K, [0, 1], 4.6, 2, 3.4, 3, 2.6, 1.8]] as unknown as Expr;
  const casingWidth = (): Expr =>
    ['interpolate', ['exponential', 1.5], ['zoom'], 9, ['match', K, [0, 1], 2.4, 2, 1.7, 1.3], 10, ['match', K, [0, 1], 3.4, 2, 2.6, 3, 2, 1.5], 12.5, ['match', K, [0, 1], 6.6, 2, 5.2, 3, 4.2, 3.2]] as unknown as Expr;
  const over = [
    // from zoom 9 the roads get an edge, so they read as roads and not as lines on the map
    {id: 'bm-road-edge', type: 'line', ...src, 'source-layer': 'road', minzoom: 9, layout: {'line-join': 'round', 'line-cap': 'round'}, paint: {'line-color': c('--map-road-edge'), 'line-width': casingWidth(), 'line-opacity': byZoom(9, 0, 9.6, 1)}},
    {id: 'bm-road', type: 'line', ...src, 'source-layer': 'road', layout: {'line-join': 'round', 'line-cap': 'round'}, paint: {'line-color': roadColour(), 'line-width': roadWidth()}},
    // railways: a thin line, with ties from zoom 9; lines being built dashed
    {id: 'bm-rail-ties', type: 'line', ...src, 'source-layer': 'rail', minzoom: 9, filter: ['==', K, 0], paint: {'line-color': c('--map-rail'), 'line-width': byZoom(9, 3, 12.5, 6), 'line-dasharray': [0.18, 2.6], 'line-opacity': byZoom(9, 0, 9.6, 0.8)}},
    {id: 'bm-rail', type: 'line', ...src, 'source-layer': 'rail', filter: ['==', K, 0], layout: {'line-join': 'round'}, paint: {'line-color': c('--map-rail'), 'line-width': byZoom(6, 0.5, 9, 0.9, 12.5, 1.8)}},
    {id: 'bm-rail-new', type: 'line', ...src, 'source-layer': 'rail', filter: ['==', K, 1], layout: {'line-join': 'round'}, paint: {'line-color': c('--map-rail'), 'line-width': byZoom(8, 0.8, 12.5, 1.6), 'line-dasharray': [3, 2], 'line-opacity': 0.8}},
    // never seen: it only makes the tiles keep their places, which tilePlaces() hands to the DOM labels
    {id: 'bm-place', type: 'circle', ...src, 'source-layer': 'place', minzoom: 9, paint: {'circle-radius': 0.5, 'circle-opacity': 0, 'circle-stroke-opacity': 0}},
  ] as ML.LayerSpecification[];
  return {under, over};
}

/** the road numbers (above the tracked lines, under the map's own labels): national highways and expressways from
 *  zoom 8, state highways from zoom 10, in a small marker like the kilometre stones' */
export function shieldLayer(c: C): ML.LayerSpecification {
  return {
    id: 'bm-shield',
    type: 'symbol',
    source: DETAIL_SOURCE,
    'source-layer': 'road',
    minzoom: 8,
    filter: ['all', ['has', 'r'], ['any', ['<=', K, 1], ['>=', ['zoom'], 10]]],
    layout: {
      'symbol-placement': 'line',
      'symbol-spacing': ['interpolate', ['linear'], ['zoom'], 8, 260, 12, 420],
      'text-field': ['get', 'r'],
      'text-font': [SHIELD_FONT],
      'text-size': ['interpolate', ['linear'], ['zoom'], 8, 10, 12, 12.5],
      'text-rotation-alignment': 'viewport',
      'text-padding': 6,
      'icon-image': SHIELD_IMAGE,
      'icon-text-fit': 'both',
      'icon-text-fit-padding': [1, 4, 0, 4],
      'icon-rotation-alignment': 'viewport',
    },
    paint: {'text-color': c('--map-shield-ink')},
  } as unknown as ML.LayerSpecification;
}

/** the marker behind a road number: a small rounded tablet, stretched to the number (drawn here: no sprite file) */
export function shieldImage(c: C): {data: ImageData; opts: {pixelRatio: number; stretchX: [number, number][]; stretchY: [number, number][]; content: [number, number, number, number]}} | null {
  const W = 40, H = 30, R = 7;
  const cv = document.createElement('canvas');
  cv.width = W;
  cv.height = H;
  const g = cv.getContext('2d');
  if (!g) return null;
  g.beginPath();
  g.roundRect(1.5, 1.5, W - 3, H - 3, R);
  g.fillStyle = c('--map-shield');
  g.fill();
  g.lineWidth = 2;
  g.strokeStyle = c('--map-shield-edge');
  g.stroke();
  return {data: g.getImageData(0, 0, W, H), opts: {pixelRatio: 2, stretchX: [[R + 2, W - R - 2]], stretchY: [[R + 2, H - R - 2]], content: [5, 4, W - 5, H - 4]}};
}

/** every colour of these layers, again (a theme switch) */
export function paintDetail(map: ML.Map, c: C) {
  if (!map.getLayer('bm-road')) return;
  const set = (id: string, p: string, v: unknown) => map.getLayer(id) && map.setPaintProperty(id, p as 'line-color', v as string);
  set('bm-water', 'fill-color', c('--map-water'));
  set('bm-river', 'line-color', c('--map-river'));
  set('bm-road-edge', 'line-color', c('--map-road-edge'));
  set('bm-road', 'line-color', ['match', K, [0, 1], c('--map-road-nh'), 2, c('--map-road-sh'), c('--map-road')]);
  for (const id of ['bm-rail', 'bm-rail-ties', 'bm-rail-new']) set(id, 'line-color', c('--map-rail'));
  set('bm-shield', 'text-color', c('--map-shield-ink'));
  const img = shieldImage(c);
  if (img && map.hasImage(SHIELD_IMAGE)) map.updateImage(SHIELD_IMAGE, img.data);
}

export function addShieldImage(map: ML.Map, c: C) {
  const img = shieldImage(c);
  if (img && !map.hasImage(SHIELD_IMAGE)) map.addImage(SHIELD_IMAGE, img.data, img.opts);
}

// ---- towns and villages from the tiles, for the DOM labels (after the GeoNames places, which win a clash)
const LANGS = ['hi', 'bn', 'mr', 'te', 'ta', 'gu'] as const;
/** the zoom from which a place of each OpenStreetMap rank is named: city / town, suburb, village */
const NAME_ZOOM = [9.4, 9.8, 11.6, 11.4];
export type GeoIndex = {near: (lon: number, lat: number, km: number, name?: string) => boolean};

/** a grid of the GeoNames places the map already labels: an OpenStreetMap place this close to one is left out */
export function geoIndex(items: LabelItem[]): GeoIndex {
  const cells = new Map<string, LabelItem[]>();
  const key = (x: number, y: number) => Math.floor(x / 0.1) + ':' + Math.floor(y / 0.1);
  for (const it of items) {
    const k = key(it.lon, it.lat);
    const a = cells.get(k);
    if (a) a.push(it);
    else cells.set(k, [it]);
  }
  const norm = (s: string) => s.toLowerCase().replace(/[^a-z]/g, '');
  return {
    near(lon, lat, km, name) {
      const cx = Math.floor(lon / 0.1), cy = Math.floor(lat / 0.1);
      const k = Math.cos((lat * Math.PI) / 180);
      const n = name ? norm(name) : '';
      for (let dx = -1; dx <= 1; dx++)
        for (let dy = -1; dy <= 1; dy++)
          for (const it of cells.get(cx + dx + ':' + (cy + dy)) ?? []) {
            const d = Math.hypot((it.lon - lon) * k, it.lat - lat) * 111.32;
            if (d <= km || (n && d <= 6 && norm(it.text) === n)) return true;
          }
      return false;
    },
  };
}

/** the places in the tiles the map holds now, as labels (deduplicated; the GeoNames ones left out) */
export function tilePlaces(map: ML.Map, geo: GeoIndex | null): LabelItem[] {
  if (!map.getSource(DETAIL_SOURCE)) return [];
  let fs: GeoJSON.Feature[];
  try {
    fs = map.querySourceFeatures(DETAIL_SOURCE, {sourceLayer: 'place'});
  } catch {
    return [];
  }
  const seen = new Set<string>();
  const out: LabelItem[] = [];
  // tippecanoe may join two places of the same name and rank in one feature (a MultiPoint)
  const pts = fs.flatMap((f) => (f.geometry.type === 'Point' ? [{f, c: f.geometry.coordinates}] : f.geometry.type === 'MultiPoint' ? f.geometry.coordinates.map((c) => ({f, c})) : []));
  for (const {f, c} of pts) {
    const p = f.properties as Record<string, string | number>;
    const [lon, lat] = c as [number, number];
    const name = String(p.n ?? '');
    const id = name + '@' + lon.toFixed(3) + ',' + lat.toFixed(3);
    if (!name || seen.has(id)) continue;
    seen.add(id);
    const rank = Number(p.r ?? 3);
    // the same place in GeoNames (a few hundred metres off, or the same name nearby) is labelled once, from there
    if (geo?.near(lon, lat, rank <= 1 ? 1.5 : 0.6, name)) continue;
    const local: Record<string, string> = {};
    for (const l of LANGS) if (p[l]) local[l] = String(p[l]);
    out.push({id: 'o:' + id, kind: 'place', text: name, local, lon, lat, minZoom: NAME_ZOOM[rank] ?? 11.6, cls: 4, order: 100000 + rank * 10000 + out.length});
  }
  return out;
}
