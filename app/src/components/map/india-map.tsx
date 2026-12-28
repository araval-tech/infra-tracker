'use client';
// India map drawn only from official layers (Survey of India outline, internal state lines) plus our project lines,
// over our own detail basemap (OpenStreetMap roads, railways, water and towns: ./detail.ts). No third-party tiles, no keys. MapLibre is imported natively from /vendor/maplibre so the page and its worker
// share one cached copy. Lines are GPU layers; labels (states, cities, towns) are a DOM overlay with our own collision
// pass (labels.ts) so Indic scripts will shape correctly when Hindi / Telugu labels arrive.
import {useEffect, useLayoutEffect, useRef, useState} from 'react';
import type * as ML from 'maplibre-gl';
import 'maplibre-gl/dist/maplibre-gl.css';
import {asset} from '@/lib/paths';
import type {Geometry} from '@/lib/model';
import {loadLines} from './lines';
import {LabelLayer, type LabelItem, type MarkerLabel} from './labels';
import {loadPlaces, segKm, loadPlaceNames} from './places';
import {loadMetroLayer, loadRailLayer, loadFastLayer, loadStateLayer} from './layers';
import {DETAIL_SOURCE, addShieldImage, detailLayers, detailUrl, fontFaces, geoIndex, paintDetail, shieldLayer, tilePlaces, type GeoIndex} from './detail';
import {useT} from '../i18n-client';
import {num} from '@/i18n';
import {Plus, Minus} from '../icons';
import {currentTier, type Tier} from '@/lib/tier';
import {previousCamera, saveCamera} from '@/lib/camera';
import {TERRAIN} from '@/lib/terrain';
import {ease, lerp, seg, frameLoop, type FrameLoop} from '@/lib/motion';
import {createTimeline, loadShell, type Timeline, type ShellData} from './timeline';

export type MapApi = {
  fit: (b: [number, number, number, number] | null) => void;
  replay: () => void;
  /** the time machine (home): a day to show (days since 1970), or null for today's map; `fill` 0..1 draws NHAI's
   *  work-done share along the routes being built (only at today: the data has no history of it) */
  setTime: (day: number | null, fill?: number) => void;
  /** the living map's data (d/shell.json), loaded on first use */
  shell: () => Promise<ShellData>;
  /** the MapLibre map itself, for a page's own effect layers (metro / rail pages: components/transit) */
  map?: () => ML.Map | null;
  /** wave 2 (state hubs): the routes draw themselves in by status where they are, without moving the camera, the
   *  state lines or the labels; nothing under reduced motion or on the low tier */
  drawIn?: () => void;
  /** the MapLibre map itself, for a page's own layers and camera paths (wave 2: corridor fly-through, progress fill) */
  raw?: () => ML.Map | null;
};
/** How the map arrives: the visit's opening shot (globe -> India with relief, high tier; the camera settling with
 *  routes drawing in, mid tier), a flight from the previous page's camera, or no motion at all. */
export type Opening = 'globe' | 'settle' | 'return' | 'none';
export type StateLabel = {name: string; label: [number, number]; bbox: [number, number, number, number]};
/**
 * Lines drawn over the national picture on corridor, metro and rail pages. Feature properties: id, a (1 = approximate:
 * dashed and faded, never the alignment), d (1 = dashed: being built), s (status index, colour 'status') or c (hex
 * colour, colour 'own'), tip (tooltip text). Points: stations {n, c, o}.
 */
export type Overlay = {lines: GeoJSON.FeatureCollection; points?: GeoJSON.FeatureCollection | null; colour: 'status' | 'own'; attribution?: string};
/** a tapped metro / rail / fast-train line, or a station (name + the lines it serves) */
export type PickInfo = {kind: 'highway' | 'metro' | 'rail' | 'station' | 'state'; label?: string; id: string; name?: string; status?: string | number; city?: string; late?: number; lines?: {id: string; name: string; colour: string}[]; open?: boolean};
/** what is highlighted while its card is open */
export type Picked = {id: string; kind: 'highway' | 'metro' | 'rail' | 'fast' | 'overlay' | 'station' | 'state'; at: [number, number]};
type At = [number, number];
type Props = {
  variant: 'home' | 'project';
  cue: number[] | null;
  focusIds: string[] | null;
  hoverId?: string | null;
  showOlder?: boolean;
  selected?: {geometry: Geometry; approximate: boolean} | null;
  fitTo: [number, number, number, number] | null;
  intro: boolean;
  reduced: boolean;
  ariaLabel: string;
  onApi?: (api: MapApi) => void;
  onReady?: () => void;
  onIntroStatus?: (statusIndex: number) => void;
  onIntroDone?: () => void;
  onPick?: (id: string | null, at?: At) => void;
  onError?: () => void;
  /** extra buttons for the map's control stack (below zoom in / out) */
  tools?: React.ReactNode;
  /** a state whose internal edges and label are emphasised (state search) */
  highlightState?: string | null;
  /** a label placed first and emphasised: 'p:<place index>' or 's:<state name>' */
  pinLabel?: string | null;
  /**
   * home layers: highways (NHAI, default on), split by the map filters into roads and expressways (feature `x`, both
   * default on); metro, rail and fast trains (lazy: their data loads only once a filter that needs it is on)
   */
  /** home, Metro mode: below CITY_ZOOM one marker per metro city (sized by its lines, a red share for those past
   *  their target; a tap or Enter zooms to the city) instead of lines too small to see at India scale */
  metroCities?: boolean;
  layers?: {highways?: boolean; roads?: boolean; expressways?: boolean; metro?: boolean; rail?: boolean; fast?: boolean; /** state highways and city roads: off unless asked for */ state?: boolean; /** maintenance, safety and other contracts that lead their stretch (feature `m`): off unless asked for */ maint?: boolean};
  /** corridor / metro / rail pages: lines (and stations) drawn over the national picture */
  overlay?: Overlay | null;
  overlayHover?: string | null;
  onOverlayPick?: (id: string | null, at?: At) => void;
  /** home: a lazy layer finished loading or could not load (the chip shows it) */
  onLayerState?: (layer: 'state', state: 'ready' | 'failed') => void;
  /** home: a metro or rail line or a station was tapped (highways go through onPick) */
  onPickOther?: (info: PickInfo | null, at?: At) => void;
  /** the card for what was tapped, anchored next to it (phones: full width above or below it, with a pointer) */
  popup?: React.ReactNode;
  /** the tapped feature: lit in NH yellow while its card is open; `at` anchors the card */
  picked?: Picked | null;
  /** Escape, or a tap on empty map */
  onClosePopup?: () => void;
  /** station names: 'always' on metro pages (from zoom 10.5), 'zoom' on the home map (from zoom 11.5) */
  stationLabels?: 'always' | 'zoom' | null;
  /** locality names around a line mapped station by station (its street context): placed with the towns, from
   *  zoom 11 (rank 0) to 12.5 (rank 2) */
  contextPlaces?: {name: string; rank: number; lon: number; lat: number; cls?: number; sub?: string; minZoom?: number; dotR?: number; icon?: string}[] | null;
  /** how far in the reader may zoom (default 12.5: there is no street basemap; a page that draws its own streets
   *  allows more) */
  maxZoom?: number;
  /** device tier (src/lib/tier.ts): 'high' with `relief` adds the globe and terrain */
  tier?: Tier;
  /** globe projection, terrain and hillshade (high tier only; the living map on the home page) */
  relief?: boolean;
  /** how the map arrives (default: 'settle' when `intro`, else 'none'); reduced motion is always 'none' */
  opening?: Opening;
  /** start at the camera the previous page left (sessionStorage), then fly to this map's own view (default on) */
  continuity?: boolean;
  /** room the page's own panels take over the map (px): camera fits keep the subject clear of them */
  insets?: {top?: number; right?: number; bottom?: number; left?: number} | null;
  /** the height the page's own overlays take at the map's top (px; the home's mode switch, chips and note: one to three
   *  rows): a fit keeps its subject below it. Read when the map frames something, never a reason to move by itself */
  topClear?: number;
  /** a change re-frames the map's view once (the home's mode), unless the reader has moved the map */
  refitKey?: string;
  /** the part of a full-bleed map's box under the shell's sheet and bar (components/shell/map-shell.tsx). It is the
   *  map's own padding (MapLibre's transform padding), so every camera move lands in the part left in view, ours and
   *  the pages' own (cameraForBounds, flyTo, easeTo); tapped cards keep to that part too */
  stage?: {top: number; right: number; bottom: number; left: number} | null;
  /** the map box's view-transition-name (cross-document navigation morphs it into the next page's map) */
  vtName?: string;
  /** home: an in-page panel shows a highway item; metro, rail and fast-train lines step back like under a cue */
  quiet?: boolean;
  /** approximate highway lines (a package placed on its corridor's chainage): drawn dotted and faded (default), or
   *  left off the map ('hide') */
  approx?: 'show' | 'hide';
  /** project, corridor and news maps: the other tracked works in view (rail, fast trains, metro and state roads, as
   *  well as the other highways) drawn faintly and tappable, so the map around the subject is one map; metro lines and
   *  state roads load only once the camera is close enough to show them */
  neighbours?: boolean;
  /** the closest a fit may frame its box (default 9.6: a highway package; a news story's short stretch goes nearer) */
  fitMaxZoom?: number;
  /** the detail basemap (roads, railways, water, towns: ./detail.ts); default on, except on the low tier */
  detail?: boolean;
  /** a map inside an article (a news story's): one finger and a plain wheel scroll the page, two fingers or ctrl /
   *  ⌘ + wheel move the map (MapLibre's cooperative gestures, with their hint), so reading on never gets stuck */
  cooperative?: boolean;
};

const INDIA: [number, number, number, number] = [68.1, 6.7, 97.45, 37.1];
const SOLID = [0, 1, 2, 3, 8];
const DRAW_ORDER = [3, 8, 7, 6, 5, 4, 2, 1, 0]; // bottom -> top: late is drawn last, on top
const INTRO_ORDER = [3, 8, 2, 1, 0, 4, 5, 6, 7]; // completed (and work done) first, then open, on time, late; then not started
const STYLE: Record<number, {color: string; w: number; dash?: number[]; op: number; hollow?: boolean}> = {
  0: {color: '--late', w: 2.6, op: 1},
  1: {color: '--ontime', w: 2, op: 0.95},
  2: {color: '--open', w: 2, op: 0.95},
  3: {color: '--done', w: 1.3, op: 0.8},
  4: {color: '--notstarted', w: 1.5, dash: [2.4, 1.6], op: 0.85, hollow: true},
  5: {color: '--notstarted-2', w: 1.5, dash: [1.2, 1.8], op: 0.85, hollow: true},
  6: {color: '--notstarted', w: 1.6, dash: [0.1, 2.2], op: 0.85, hollow: true},
  7: {color: '--notstarted-2', w: 1.4, dash: [0.1, 2.4], op: 0.7, hollow: true},
  // work done (NHAI: 99–100%) but not marked complete: the completed grey, a little heavier
  8: {color: '--done', w: 1.9, op: 0.9},
};
const TRANSPARENT = 'rgba(0,0,0,0)';
const STATUS_VARS = ['--late', '--ontime', '--open', '--done', '--notstarted', '--notstarted-2', '--notstarted', '--notstarted-2', '--done'];
const HIGHWAY_LAYERS = [...[0, 1, 2, 3, 4, 5, 6, 7, 8].flatMap((i) => ['ax' + i, 'l' + i, 'c' + i]), 'focus-casing', 'hover-casing', 'hover-pt'];
// a package with no published route, drawn on its corridor's chainage (`a: 1`): dotted, a little fainter, under the rest
const APPROX_OP = 0.9;
const STATION_PICK = ['ov-pts', 'mx-stn', 'ft-stn'];
/** metro pages: interchanges and end stations are named from this zoom (a city fit is ~9.5–11), all stations from 10.5 */
const KEY_STATION_ZOOM = 8.5;
const OV_LINES = ['ov-line', 'ov-dash', 'ov-approx'];
const METRO_LAYERS = ['mx-casing', 'mx-open', 'mx-build', 'mx-unk', 'mx-approx', 'mx-stn', 'mx-credit'];
/** the metro lines drawn as lines (Metro mode: from CITY_ZOOM; below it, the city markers) */
const METRO_LINE_LAYERS = ['mx-casing', 'mx-open', 'mx-build', 'mx-unk', 'mx-approx'];
const CITY_ZOOM = 8;
type Box4 = [number, number, number, number];
type CityGroup = {names: string[]; n: number; late: number; b: Box4};
/** a metro city marker's diameter (px) for its number of lines: 34 px for one line, at most 52 (a marker standing for
 *  several cities must not grow over its neighbours) */
const cityD = (n: number) => Math.round(Math.min(52, 34 + 5 * Math.sqrt(n - 1)));
const boxMid = (b: Box4): [number, number] => [(b[0] + b[2]) / 2, (b[1] + b[3]) / 2];
const boxUnion = (a: Box4, b: Box4): Box4 => [Math.min(a[0], b[0]), Math.min(a[1], b[1]), Math.max(a[2], b[2]), Math.max(a[3], b[3])];
const METRO_PICK = ['mx-open', 'mx-build', 'mx-unk', 'mx-approx'];
const RAIL_LAYERS = ['rl-done', 'rl-other', 'rl-build', 'rl-build-x', 'rl-late'];
const RAIL_PICK = ['rl-build', 'rl-build-x', 'rl-late', 'rl-other', 'rl-done'];
// fast trains (HSR, semi-high-speed, Namo Bharat RRTS): the railway symbol, a thick --fast line with --surface ties
const FAST_LAYERS = ['ft-casing', 'ft-line', 'ft-plan', 'ft-ties', 'ft-stn'];
const FAST_PICK = ['ft-line', 'ft-plan'];
// state highways and city roads (off by default): thin lines in the status colours, a surface casing so they read
// apart from the national highways; approximate lines dashed
const SROAD_LAYERS = ['sr-casing', 'sr-line', 'sr-approx'];
const SROAD_PICK = ['sr-line', 'sr-approx'];
/** home: metro, rail and fast trains, faded while the map lights one highway status (key pick or story chapter) */
const OTHER_LAYERS = [...METRO_LAYERS, ...RAIL_LAYERS, ...FAST_LAYERS, ...SROAD_LAYERS];
const OTHER_FADE = 0.06;
/** project, corridor and news maps (`neighbours`): the other works drawn at this share of their usual opacity */
const NEIGHBOUR_OP = 0.3;
/** ...and metro lines and state roads only from this zoom (a city or a district in view): less to load for a rural road */
const NEIGHBOUR_NEAR = 8;
const RAIL_STATUS_CODE: Record<string, number> = {under_construction: 0, partly_commissioned: 1, sanctioned: 2, sanctioned_not_started: 2, commissioned: 3, not_published: 4};
const EXTRA = ['r-morth', 'r-nhidcl'];
const EXTRA_OP = 0.5;
const MAX_ZOOM = 12.5; // no street basemap: past this there is nothing more to see
const MAX_BOUNDS = [40, -15, 125, 52]; // w, s, e, n: the camera never leaves this box
const mercY = (lat: number) => Math.log(Math.tan(Math.PI / 4 + (lat * Math.PI) / 360));
/** The lowest zoom the map can reach: its min zoom, or where MAX_BOUNDS just fills the container if that's higher. */
function floorZoom(map: ML.Map) {
  const el = map.getContainer();
  const zw = Math.log2((el.clientWidth * 360) / ((MAX_BOUNDS[2] - MAX_BOUNDS[0]) * 512));
  const zh = Math.log2((el.clientHeight * 2 * Math.PI) / ((mercY(MAX_BOUNDS[3]) - mercY(MAX_BOUNDS[1])) * 512));
  return Math.max(map.getMinZoom(), zw, zh);
}
// intro, ms from start: the outline is already there (first-paint silhouette), state lines fade in, then state names
// and capitals, then the other cities, then the routes draw in by status
const INTRO = {states: 250, statesDur: 600, labels1: 650, labels2: 950, routes: 1100};
const STATE_LAYERS = ['states-band', 'states'];
const STATE_OP: Record<string, number> = {'states-band': 1, states: 1};
// a state boundary is a thin dash-dot line over a soft band: no route uses either, so the two never read alike
const STATE_DASH = [4, 1.8, 1, 1.8];
const NEAR_ROUTE_KM = 12;

let mlPromise: Promise<typeof ML> | null = null;
function loadMapLibre(): Promise<typeof ML> {
  if (!mlPromise) {
    const url = new URL(asset('vendor/maplibre/maplibre-gl.mjs'), location.href).href;
    mlPromise = (import(/* webpackIgnore: true */ /* turbopackIgnore: true */ url) as Promise<typeof ML>).then((m) => (mlMod = m));
  }
  return mlPromise;
}

function cssVar(name: string) {
  return getComputedStyle(document.documentElement).getPropertyValue(name).trim() || '#888';
}
type Expr = ML.ExpressionSpecification;
// base filters of the highway layers; the map filters (roads / expressways) are added to them with ['all', …]
const lineBase = (i: number) => ['all', ['!=', ['geometry-type'], 'Point'], ['==', ['get', 's'], i], ['!=', ['get', 'a'], 1]];
const approxBase = (i: number) => ['all', ['!=', ['geometry-type'], 'Point'], ['==', ['get', 's'], i], ['==', ['get', 'a'], 1]];
const pointBase = (i: number) => ['all', ['==', ['geometry-type'], 'Point'], ['==', ['get', 's'], i]];
const hoverBase = (id: string | null, point: boolean) => ['all', [point ? '==' : '!=', ['geometry-type'], 'Point'], ['==', ['get', 'id'], id ?? '']];
type Layers = NonNullable<Props['layers']>;
const roadsOn = (L?: Layers | null) => L?.highways !== false && L?.roads !== false;
const xwOn = (L?: Layers | null) => L?.highways !== false && L?.expressways !== false;
const maintOn = (L?: Layers | null) => L?.highways !== false && !!L?.maint;
/** the clause that keeps only the highway categories that are on (null: all on, or roads and expressways both off
 *  and hidden). Maintenance-type lines (`m`) show only with their own filter on. */
function hwClause(L?: Layers | null): unknown[] | null {
  const r = roadsOn(L), x = xwOn(L), mOn = maintOn(L);
  if (!r && !x) return mOn ? ['==', ['get', 'm'], 1] : null;
  const m = mOn ? null : ['!=', ['get', 'm'], 1];
  const rx = r === x ? null : r ? ['!=', ['get', 'x'], 1] : ['==', ['get', 'x'], 1];
  if (rx && m) return ['all', rx, m];
  return rx ?? m;
}
const withHw = (base: unknown[], L?: Layers | null) => {
  const cl = hwClause(L);
  return (cl ? ['all', base, cl] : base) as ML.FilterSpecification;
};
/** A station's name on the map: short enough to fit beside its dot. The card a tap opens keeps the full name. */
function stationLabel(n: string): string {
  // OSM names some stations once per line ("Rajouri Garden (Pink Line)"): the dot already says which line
  let s = n.replace(/\s*\((?:[A-Za-z]+\s+)?line\)\s*$/i, '').replace(/\s+(?:metro\s+)?(?:railway\s+)?station$/i, '') || n;
  // "Dr. B. R. Ambedkar Station, Vidhana Soudha": the part after the comma is the place people know it by
  if (s.length > 26 && s.includes(', ')) {
    const tail = s.slice(s.lastIndexOf(', ') + 2);
    if (tail.length >= 5) s = tail;
  }
  return s.length > 28 ? s.slice(0, 26).replace(/[\s,.-]+$/, '') + '…' : s;
}
const widthExpr = (w: number) => ['interpolate', ['exponential', 1.6], ['zoom'], 3, w * 1.35, 6, w * 1.7, 10, w * 2.6, 13, w * 3.6] as unknown as Expr;
const gradient = (color: string, p: number) =>
  (p >= 1 ? ['interpolate', ['linear'], ['line-progress'], 0, color, 1, color] : ['step', ['line-progress'], color, Math.max(p, 1e-4), TRANSPARENT]) as unknown as Expr;
const easeOut = (x: number) => 1 - Math.pow(1 - x, 3);

function expand(b: [number, number, number, number]): [number, number, number, number] {
  const [w, s, e, n] = b;
  const pad = 0.12;
  return e - w < pad || n - s < pad ? [w - pad, s - pad, e + pad, n + pad] : b;
}

/** the box the camera keeps to: a panel over the map's left side needs room west of India to centre it beside the
 *  panel (MapLibre clamps the camera to maxBounds without regard to padding) */
function boundsFor(ins?: Props['insets'], stage?: Props['stage'], clear = 0): [[number, number], [number, number]] {
  const west = ins?.left || stage?.left ? MAX_BOUNDS[0] - 40 : MAX_BOUNDS[0];
  return [
    [west, MAX_BOUNDS[1] - (ins?.bottom || stage?.bottom ? 8 : 0)],
    // a top row over the map (topClear) frames India lower: the view needs that much more room to the north (else
    // the intro's jump-out is clamped)
    [MAX_BOUNDS[2], MAX_BOUNDS[3] + (ins?.top || stage?.top ? 4 : 0) + (clear ? 8 : 0)],
  ];
}
const NO_PAD = {top: 0, right: 0, bottom: 0, left: 0};
/** padding with the page's own panels added */
function padOf(p: {top: number; right: number; bottom: number; left: number}, ins?: Props['insets'], clear = 0) {
  return {top: Math.max(p.top + (ins?.top ?? 0), clear), right: p.right + (ins?.right ?? 0), bottom: p.bottom + (ins?.bottom ?? 0), left: p.left + (ins?.left ?? 0)};
}
/** relief strength per theme (--map-relief-strength: Night stronger, Field Atlas a soft survey shading) */
const reliefStrength = () => Number(cssVar('--map-relief-strength')) || 0.4;
/** sky and atmosphere around the globe, from the theme */
function skyOf(c: (n: string) => string): ML.SkySpecification {
  return {
    'sky-color': c('--map-sky'),
    'horizon-color': c('--map-horizon'),
    'fog-color': c('--map-sea'),
    'sky-horizon-blend': 0.55,
    'horizon-fog-blend': 0.7,
    'fog-ground-blend': 0.85,
    'atmosphere-blend': ['interpolate', ['linear'], ['zoom'], 0, 0.8, 2.5, 0.6, 3.6, 0.22, 5, 0.06, 7, 0],
  } as ML.SkySpecification;
}
/** the relief layers: hillshade over the land, then the world outside India dimmed (Survey of India outline) */
function withRelief(layers: ML.LayerSpecification[], c: (n: string) => string, hidden: boolean): ML.LayerSpecification[] {
  const at = layers.findIndex((l) => l.id === 'land') + 1;
  const relief: ML.LayerSpecification[] = [
    {
      id: 'hillshade',
      type: 'hillshade',
      source: 'dem',
      paint: {
        'hillshade-shadow-color': c('--map-relief-shadow'),
        'hillshade-highlight-color': c('--map-relief-highlight'),
        'hillshade-accent-color': c('--map-relief-accent'),
        'hillshade-exaggeration': hidden ? 0 : reliefStrength(),
        'hillshade-illumination-direction': 315,
      },
    },
    {id: 'mask', type: 'fill', source: 'mask', paint: {'fill-color': c('--map-sea'), 'fill-opacity': 0.92, 'fill-antialias': false}},
  ];
  return [...layers.slice(0, at), ...relief, ...layers.slice(at)];
}
let mlMod: typeof ML | null = null;
/** the loaded MapLibre module (after loadMapLibre) */
const ml = () => mlMod!;

export default function IndiaMap(props: Props) {
  const t = useT();
  const box = useRef<HTMLDivElement>(null);
  const labelBox = useRef<HTMLDivElement>(null);
  const mapRef = useRef<ML.Map | null>(null);
  const labelsRef = useRef<LabelLayer | null>(null);
  const live = useRef(props);
  live.current = props;
  const ready = useRef(false);
  const [isReady, setIsReady] = useState(false);
  /** neighbours: the camera is close enough for metro lines and state roads */
  const [near, setNear] = useState(false);
  const [zoom, setZoom] = useState<{z: number; min: number; max: number}>({z: 0, min: 0, max: props.maxZoom ?? MAX_ZOOM});
  const introState = useRef<{running: boolean; raf: number; timers: number[]}>({running: false, raf: 0, timers: []});
  const routeTowns = useRef<[number, number][]>([]); // project page: towns near the route, framed with it
  const lastFit = useRef<[number, number, number, number] | null>(null);
  const userMoved = useRef(false);
  const olderSource = useRef<null | (() => Promise<ML.SourceSpecification>)>(null);
  const olderAdded = useRef<Promise<void> | null>(null);
  const tipRef = useRef<HTMLDivElement>(null);
  const ovColourRef = useRef<((mode: 'status' | 'own') => ML.ExpressionSpecification) | null>(null);
  const metroAdded = useRef<Promise<void> | null>(null);
  const cityMarkers = useRef<{el: HTMLButtonElement; m: ML.Marker}[] | null>(null);
  /** the metro cities (applyMetroCities), MapLibre's module for their markers, and the grouping on screen now */
  const cityBase = useRef<CityGroup[] | null>(null);
  const cityMl = useRef<typeof ML | null>(null);
  const cityKey = useRef('');
  const cityAt = useRef(-1);
  /** the city markers' names, placed beside them by the label layer (which drops the place names they sit on) */
  const cityLabels = useRef<MarkerLabel[]>([]);
  const cityShown = useRef(false);
  const railAdded = useRef<Promise<void> | null>(null);
  const stateAdded = useRef<Promise<void> | null>(null);
  const fastAdded = useRef<Promise<void> | null>(null);
  const othersBase = useRef(new Map<string, ML.DataDrivenPropertyValueSpecification<number>>());
  const popRef = useRef<HTMLDivElement>(null);
  const placePopRef = useRef<() => void>(() => {});
  const linesRef = useRef<GeoJSON.FeatureCollection | null>(null);
  const tmRef = useRef<Timeline | null>(null);
  const tmPromise = useRef<Promise<Timeline | null> | null>(null);
  const modeRef = useRef<Opening>('none');
  const reliefRef = useRef(false);
  const touchRef = useRef<() => void>(() => {});
  const openingLoop = useRef<FrameLoop | null>(null);
  /** the detail basemap is in the style (./detail.ts); its towns go to the labels from the tiles in view */
  const detailOn = useRef(false);
  const geoIdx = useRef<GeoIndex | null>(null);
  const townsTimer = useRef(0);
  const layerData = useRef<{metro?: GeoJSON.FeatureCollection; metroStn?: GeoJSON.FeatureCollection; rail?: GeoJSON.FeatureCollection; state?: GeoJSON.FeatureCollection; fast?: GeoJSON.FeatureCollection; fastStn?: GeoJSON.FeatureCollection}>({});

  // ---------------------------------------------------------------- create
  useEffect(() => {
    let disposed = false;
    let ro: ResizeObserver | null = null;
    let onTheme: ((e?: Event) => void) | null = null;
    let onLayout: (() => void) | null = null;
    let onHide: (() => void) | null = null;
    let mq: MediaQueryList | null = null;
    let dark: MediaQueryList | null = null;
    (async () => {
      let ml: typeof ML;
      try {
        ml = await loadMapLibre();
      } catch {
        live.current.onError?.();
        return;
      }
      if (disposed || !box.current) return;
      const {Protocol, PMTiles} = await import('pmtiles');
      const protocol = new Protocol();
      try {
        ml.addProtocol('pmtiles', protocol.tile);
      } catch {}
      const pmUrl = new URL(asset('geo/basemap.pmtiles'), location.href).href;
      const pm = new PMTiles(pmUrl);
      protocol.add(pm);
      let base: ML.SourceSpecification;
      let vector = true;
      try {
        await pm.getHeader();
        base = {type: 'vector', url: 'pmtiles://' + pmUrl, attribution: 'India outline: Survey of India (state lines approximate)'};
      } catch {
        vector = false;
        base = {type: 'geojson', data: asset('geo/india-lo.geojson'), attribution: 'India outline: Survey of India (state lines approximate)'};
      }
      // MoRTH / NHIDCL works live in the backend's route tiles; that source is added only when the reader asks
      const rtUrl = new URL(asset('data/geo/routes.pmtiles'), location.href).href;
      olderSource.current = async () => {
        const rt = new PMTiles(rtUrl);
        protocol.add(rt);
        await rt.getHeader();
        return {type: 'vector', url: 'pmtiles://' + rtUrl, attribution: 'Routes: NHAI Data Lake'} as ML.SourceSpecification;
      };
      if (disposed || !box.current) return;

      const reduced = live.current.reduced;
      const P = live.current;
      const c = (n: string) => cssVar(n);
      // how the map arrives: the opening shot once per visit, else a flight from the previous page's camera
      const tier = P.tier ?? currentTier();
      const relief = !!P.relief && tier === 'high';
      // the detail basemap (roads, railways, water, towns), when this build has it; never on the low tier
      const dUrl = (P.detail ?? tier !== 'low') ? detailUrl() : null;
      if (dUrl) protocol.add(new PMTiles(dUrl));
      detailOn.current = !!dUrl;
      reliefRef.current = relief;
      const prev = P.continuity !== false ? previousCamera() : null;
      const handOver = prev && !prev.samePage ? prev : null;
      let mode: Opening = reduced ? 'none' : P.opening ?? (P.intro ? 'settle' : 'none');
      // low tier: no camera flights, the map is simply there (a CSS fade); mid and high fly on from the last camera
      if (tier === 'low' && mode !== 'none') mode = 'none';
      if (handOver && !reduced && tier !== 'low') mode = 'return';
      modeRef.current = mode;
      const introHidden = mode === 'settle' || mode === 'globe';
      // only the edges of the highlighted state (each edge carries the two states it separates)
      const stateFilter = (name: string | null): ML.FilterSpecification => {
        const hit = name ? ['any', ['==', ['get', 'a'], name], ['==', ['get', 'b'], name]] : ['==', ['get', 'a'], '\u0000'];
        return (vector ? hit : ['all', ['==', ['get', 'layer'], 'states'], hit]) as unknown as ML.FilterSpecification;
      };
      stateFilterRef.current = stateFilter;
      const detailParts = detailLayers(c);
      const layers: ML.LayerSpecification[] = [
        {id: 'bg', type: 'background', paint: {'background-color': c('--map-sea')}},
        {
          id: 'land',
          type: 'fill',
          source: 'base',
          ...(vector ? {'source-layer': 'land'} : {filter: ['==', ['get', 'layer'], 'land']}),
          paint: {'fill-color': c('--map-land'), 'fill-antialias': true},
        } as unknown as ML.LayerSpecification,
        ...(dUrl ? detailParts.under : []),
        {
          id: 'states-band',
          type: 'line',
          source: 'base',
          ...(vector ? {'source-layer': 'states'} : {filter: ['==', ['get', 'layer'], 'states']}),
          layout: {'line-join': 'round', 'line-cap': 'round'},
          paint: {
            'line-color': c('--map-state-band'),
            'line-width': ['interpolate', ['linear'], ['zoom'], 3, 4, 6, 6.5, 9, 9, 12, 12],
            'line-blur': 0.5,
            'line-opacity': introHidden ? 0 : STATE_OP['states-band'],
          },
        } as unknown as ML.LayerSpecification,
        ...(dUrl ? detailParts.over : []),
        {
          id: 'states-hl',
          type: 'line',
          source: 'base',
          ...(vector ? {'source-layer': 'states'} : {}),
          filter: stateFilter(null),
          layout: {'line-join': 'round', 'line-cap': 'round'},
          paint: {'line-color': c('--cap'), 'line-width': ['interpolate', ['linear'], ['zoom'], 3, 6, 6, 9, 9, 12, 12, 15], 'line-blur': 1.5, 'line-opacity': 0.42},
        } as unknown as ML.LayerSpecification,
        {
          id: 'states',
          type: 'line',
          source: 'base',
          ...(vector ? {'source-layer': 'states'} : {filter: ['==', ['get', 'layer'], 'states']}),
          layout: {'line-join': 'round', 'line-cap': 'butt'},
          paint: {
            'line-color': c('--map-state'),
            'line-width': ['interpolate', ['linear'], ['zoom'], 3, 1, 6, 1.25, 9, 1.6, 12, 2],
            'line-dasharray': STATE_DASH,
            'line-opacity': introHidden ? 0 : STATE_OP.states,
          },
        } as unknown as ML.LayerSpecification,
        {
          id: 'outline',
          type: 'line',
          source: 'base',
          ...(vector ? {'source-layer': 'land'} : {filter: ['==', ['get', 'layer'], 'land']}),
          paint: {'line-color': c('--map-outline'), 'line-width': ['interpolate', ['linear'], ['zoom'], 3, 0.7, 8, 1.4]},
        } as unknown as ML.LayerSpecification,
        // the tapped line, while its card is open: a wide NH-yellow halo under every line (its own colour stays on top)
        {id: 'pick-glow', type: 'line', source: 'picked', filter: ['!=', ['geometry-type'], 'Point'], layout: {'line-cap': 'round', 'line-join': 'round'}, paint: {'line-color': c('--cap'), 'line-width': widthExpr(8), 'line-opacity': 0.9, 'line-blur': 1.2}},
        {id: 'pick-pt', type: 'circle', source: 'picked', filter: ['==', ['geometry-type'], 'Point'], paint: {'circle-radius': ['interpolate', ['linear'], ['zoom'], 3, 7, 12, 11], 'circle-color': c('--cap'), 'circle-opacity': 0.85, 'circle-blur': 0.3}},
        {
          id: 'focus-casing',
          type: 'line',
          source: 'projects',
          filter: ['in', ['get', 'id'], ['literal', []]],
          layout: {'line-cap': 'round', 'line-join': 'round'},
          paint: {'line-color': c('--surface'), 'line-width': widthExpr(5.5), 'line-opacity': 0.95},
        },
      ];
      for (const i of DRAW_ORDER) {
        const s = STYLE[i];
        layers.push({
          id: 'ax' + i,
          type: 'line',
          source: 'projects',
          filter: withHw(approxBase(i), P.layers),
          layout: {'line-join': 'round'},
          paint: {
            'line-color': c(s.color),
            'line-width': widthExpr(Math.max(2.2, s.w + 0.4)),
            'line-dasharray': [1, 1],
            'line-opacity': P.intro && !reduced ? 0 : s.op * APPROX_OP,
            'line-opacity-transition': {duration: reduced ? 0 : 350, delay: 0},
          },
        } as unknown as ML.LayerSpecification);
      }
      for (const i of DRAW_ORDER) {
        const s = STYLE[i];
        const col = c(s.color);
        layers.push({
          id: 'l' + i,
          type: 'line',
          source: 'projects',
          filter: withHw(lineBase(i), P.layers),
          layout: {'line-cap': 'round', 'line-join': 'round'},
          paint: {
            'line-color': col,
            'line-width': widthExpr(s.w),
            'line-opacity': s.dash && P.intro && !reduced ? 0 : s.op,
            'line-opacity-transition': {duration: reduced ? 0 : 350, delay: 0},
            ...(s.dash ? {'line-dasharray': s.dash} : {'line-gradient': gradient(col, P.intro && !reduced ? 0 : 1)}),
          },
        } as unknown as ML.LayerSpecification);
      }
      for (const i of DRAW_ORDER) {
        const s = STYLE[i];
        const col = c(s.color);
        layers.push({
          id: 'c' + i,
          type: 'circle',
          source: 'projects',
          filter: withHw(pointBase(i), P.layers),
          paint: {
            'circle-radius': ['interpolate', ['linear'], ['zoom'], 3, s.w + 0.6, 7, s.w + 2.4, 11, s.w + 4],
            'circle-color': s.hollow ? c('--map-land') : col,
            'circle-stroke-color': s.hollow ? col : c('--map-land'),
            'circle-stroke-width': s.hollow ? 1.4 : 0.8,
            'circle-opacity': P.intro && !reduced ? 0 : s.op,
            'circle-stroke-opacity': P.intro && !reduced ? 0 : s.op,
            'circle-opacity-transition': {duration: reduced ? 0 : 350, delay: 0},
            'circle-stroke-opacity-transition': {duration: reduced ? 0 : 350, delay: 0},
          },
        } as unknown as ML.LayerSpecification);
      }
      // overlay (corridor / metro / rail pages)
      const ovColour = (mode: 'status' | 'own'): Expr =>
        (mode === 'own'
          ? ['case', ['==', ['coalesce', ['get', 'c'], ''], ''], c('--metro-neutral'), ['to-color', ['get', 'c']]]
          : ['match', ['get', 's'], 0, c(STATUS_VARS[0]), 1, c(STATUS_VARS[1]), 2, c(STATUS_VARS[2]), 3, c(STATUS_VARS[3]), 4, c(STATUS_VARS[4]), 5, c(STATUS_VARS[5]), 6, c(STATUS_VARS[6]), 7, c(STATUS_VARS[7]), 8, c(STATUS_VARS[8]), c('--ink')]) as unknown as Expr;
      ovColourRef.current = ovColour;
      const om = P.overlay?.colour ?? 'status';
      layers.push(
        {id: 'ov-hl', type: 'line', source: 'ov', filter: ['==', ['get', 'id'], ''], layout: {'line-cap': 'round', 'line-join': 'round'}, paint: {'line-color': c('--cap'), 'line-width': widthExpr(7.5), 'line-opacity': 0.85, 'line-blur': 1}},
        {id: 'ov-casing', type: 'line', source: 'ov', filter: ['==', ['get', 'a'], 0], layout: {'line-cap': 'round', 'line-join': 'round'}, paint: {'line-color': c('--surface'), 'line-width': widthExpr(4.4), 'line-opacity': 0.92}},
        {id: 'ov-line', type: 'line', source: 'ov', filter: ['all', ['==', ['get', 'a'], 0], ['!=', ['coalesce', ['get', 'd'], 0], 1]], layout: {'line-cap': 'round', 'line-join': 'round'}, paint: {'line-color': ovColour(om), 'line-width': widthExpr(2.5)}},
        {id: 'ov-dash', type: 'line', source: 'ov', filter: ['all', ['==', ['get', 'a'], 0], ['==', ['coalesce', ['get', 'd'], 0], 1]], layout: {'line-join': 'round'}, paint: {'line-color': ovColour(om), 'line-width': widthExpr(2.5), 'line-dasharray': [2, 1.3]}},
        {id: 'ov-approx', type: 'line', source: 'ov', filter: ['==', ['get', 'a'], 1], layout: {'line-join': 'round'}, paint: {'line-color': ovColour(om), 'line-width': widthExpr(2.2), 'line-dasharray': [0.9, 1.3], 'line-opacity': 0.75}},
        {
          id: 'ov-pts',
          type: 'circle',
          source: 'ov-pts',
          paint: {
            'circle-radius': ['interpolate', ['linear'], ['zoom'], 8, 2, 11, 3.6, 13, 5],
            'circle-color': c('--surface'),
            'circle-stroke-color': ['case', ['==', ['coalesce', ['get', 'o'], 1], 1], ovColour('own'), c('--muted')] as unknown as Expr,
            'circle-stroke-width': ['interpolate', ['linear'], ['zoom'], 8, 1, 12, 2],
          },
        } as unknown as ML.LayerSpecification,
      );
      layers.push(
        {
          id: 'hover-casing',
          type: 'line',
          source: 'projects',
          filter: ['==', ['get', 'id'], ''],
          layout: {'line-cap': 'round', 'line-join': 'round'},
          paint: {'line-color': c('--cap'), 'line-width': widthExpr(6), 'line-opacity': 0.9},
        },
        {
          id: 'hover-pt',
          type: 'circle',
          source: 'projects',
          filter: ['all', ['==', ['geometry-type'], 'Point'], ['==', ['get', 'id'], '']],
          paint: {'circle-radius': 7, 'circle-color': c('--cap'), 'circle-stroke-color': c('--ink'), 'circle-stroke-width': 1.5},
        },
        {
          id: 'sel-glow',
          type: 'line',
          source: 'sel',
          layout: {'line-cap': 'round', 'line-join': 'round'},
          paint: {'line-color': c('--cap'), 'line-width': widthExpr(7), 'line-opacity': 0.85, 'line-blur': 1},
        },
        {
          id: 'sel-line',
          type: 'line',
          source: 'sel',
          layout: {'line-cap': 'round', 'line-join': 'round'},
          paint: {'line-color': c('--ink'), 'line-width': widthExpr(2.4), ...(P.selected?.approximate ? {'line-dasharray': [1.4, 1.1]} : {})},
        },
        {
          id: 'sel-pt',
          type: 'circle',
          source: 'sel-pts',
          paint: {'circle-radius': 5.5, 'circle-color': c('--ink'), 'circle-stroke-color': c('--cap'), 'circle-stroke-width': 3},
        },
      );

      // the road numbers over everything drawn (the labels are the DOM's, above the canvas)
      if (dUrl) layers.push(shieldLayer(c));

      const empty: GeoJSON.FeatureCollection = {type: 'FeatureCollection', features: []};
      const selFeature = (g: Geometry | undefined) =>
        g ? ({type: 'FeatureCollection', features: [{type: 'Feature', properties: {}, geometry: g}]} as GeoJSON.FeatureCollection) : empty;
      const endPoints = (g: Geometry | undefined): GeoJSON.FeatureCollection => {
        if (!g) return empty;
        const pts = g.type === 'Point' ? [g.coordinates] : g.type === 'LineString' ? [g.coordinates[0], g.coordinates[g.coordinates.length - 1]] : g.coordinates.flatMap((l) => [l[0], l[l.length - 1]]);
        return {type: 'FeatureCollection', features: pts.map((p) => ({type: 'Feature', properties: {}, geometry: {type: 'Point', coordinates: p}}))};
      };

      const rect = box.current.getBoundingClientRect();
      const pad = rect.width < 700 ? 22 : 56;
      // dragging always moves the map (mouse or one finger); pinch zooms. On wide screens the map sits beside the text
      // and the wheel zooms it; on narrow screens it sits above / below the text, so a plain wheel scrolls the page and
      // ctrl / ⌘ + wheel (or a trackpad pinch) zooms the map. Phones scroll the page from the text below the map.
      mq = matchMedia('(min-width: 1024px)');
      let created: ML.Map;
      try {
        created = new ml.Map({
        container: box.current,
        style: {
          version: 8,
          sources: {
            base,
            // state-built expressways (contract 2.8) are drawn from OpenStreetMap ways, credited here with the NHAI routes
            projects: {type: 'geojson', data: empty, lineMetrics: true, promoteId: 'id', attribution: `Projects: NHAI | ${t('map.osm_credit_roads')}`},
            ...(relief
              ? {
                  dem: {type: 'raster-dem', tiles: [TERRAIN.tiles], encoding: TERRAIN.encoding, tileSize: TERRAIN.tileSize, maxzoom: TERRAIN.maxzoom, attribution: TERRAIN.attribution},
                  'dem-t': {type: 'raster-dem', tiles: [TERRAIN.tiles], encoding: TERRAIN.encoding, tileSize: TERRAIN.tileSize, maxzoom: TERRAIN.maxzoom},
                  mask: {type: 'geojson', data: asset('d/india-mask.json'), generateId: true},
                }
              : {}),
            sel: {type: 'geojson', data: selFeature(P.selected?.geometry)},
            'sel-pts': {type: 'geojson', data: endPoints(P.selected?.geometry)},
            ov: {type: 'geojson', data: P.overlay?.lines ?? empty, ...(P.overlay?.attribution ? {attribution: P.overlay.attribution} : {})},
            'ov-pts': {type: 'geojson', data: P.overlay?.points ?? empty},
            picked: {type: 'geojson', data: empty},
            ...(dUrl ? {[DETAIL_SOURCE]: {type: 'vector', url: 'pmtiles://' + dUrl, attribution: t('map.osm_credit_base')}} : {}),
          },
          ...(dUrl ? {'font-faces': fontFaces()} : {}),
          layers: relief ? withRelief(layers, c, introHidden) : layers,
          ...(relief ? {projection: {type: 'globe'}, sky: skyOf(c)} : {}),
        },
        ...(handOver
          ? {center: handOver.center, zoom: handOver.zoom, bearing: relief ? handOver.bearing : 0, pitch: relief ? handOver.pitch : 0}
          : mode === 'globe'
            ? {center: [46, 14] as [number, number], zoom: rect.width < 700 ? 0.7 : 1.15}
            : {bounds: INDIA, fitBoundsOptions: {padding: padOf({top: pad, right: pad, bottom: pad, left: pad}, live.current.insets, live.current.topClear)}}),
        attributionControl: {compact: true, customAttribution: `${t('map.places_credit')} <a href="https://www.geonames.org/" target="_blank" rel="noopener">GeoNames</a> (<a href="https://creativecommons.org/licenses/by/4.0/" target="_blank" rel="noopener">CC BY 4.0</a>)`},
        dragRotate: false,
        pitchWithRotate: false,
        touchPitch: false,
        renderWorldCopies: false,
        // the globe turns freely in the opening; the flat map keeps to the box around India
        ...(relief ? {maxPitch: 60} : {maxBounds: boundsFor(live.current.insets, live.current.stage, live.current.topClear)}),
        cooperativeGestures: !!P.cooperative,
        fadeDuration: 0,
        maxZoom: props.maxZoom ?? MAX_ZOOM,
        locale: {
          'CooperativeGesturesHandler.WindowsHelpText': t('map.hint_ctrl'),
          'CooperativeGesturesHandler.MacHelpText': t('map.hint_cmd'),
          'CooperativeGesturesHandler.MobileHelpText': t('map.hint_touch'),
        },
        });
      } catch {
        // no WebGL (or it failed): the page says so and every list still works without the map
        live.current.onError?.();
        return;
      }
      const map = created;
      // the road numbers' marker (./detail.ts) is drawn here, when the style first asks for it
      if (detailOn.current)
        map.setMissingStyleImageResolver((id: string) => {
          if (id === 'kch-shield') addShieldImage(map, c);
        });
      // the shell's sheet and bar over a full-bleed map: the camera's centre is the middle of what is left in view
      if (live.current.stage) map.setPadding(live.current.stage);
      // narrow layouts: a plain wheel over the map scrolls the page (stop it before MapLibre's handler sees it)
      box.current.addEventListener(
        'wheel',
        (e: WheelEvent) => {
          if ((!mq!.matches || live.current.cooperative) && !e.ctrlKey && !e.metaKey) e.stopPropagation();
        },
        {capture: true, passive: true},
      );
      map.touchZoomRotate.disableRotation();
      map.keyboard.disableRotation();
      mapRef.current = map;
      const fitZoom = map.cameraForBounds(INDIA, {padding: padOf({top: pad, right: pad, bottom: pad, left: pad}, live.current.insets, live.current.topClear)})?.zoom ?? map.getZoom();
      if (mode !== 'globe') map.setMinZoom(Math.max(2, Math.min(fitZoom - 0.6, map.getZoom())));

      // intro camera: start a touch wide and off-centre, then settle on India
      if (mode === 'settle') map.jumpTo({center: [84.5, 25.5], zoom: fitZoom - 0.55});
      // with terrain on, MapLibre drapes the flat layers over it from cached tile textures, redrawn only when a
      // source's tiles, the zoom, the visible layers or a feature state change, never when paint does: a throwaway
      // state on the mask after each paint change keeps them in step (once per frame at most). Paint changes fade
      // (300 ms by default; opacities 350 ms), so the drape is redrawn each frame while a fade runs and once more
      // after it: redrawn only once, an idle map (trains paused, opening done) kept the first frame of the fade, and
      // a theme switch left the ground in the old colours.
      let bump = 0, bumpRaf = 0, trail = false;
      const fading = (): boolean | null => {
        const st = (map as unknown as {style?: {hasTransitions?: () => boolean}}).style;
        return typeof st?.hasTransitions === 'function' ? st.hasTransitions() : null;
      };
      const redrape = () => {
        bumpRaf = 0;
        let f: boolean | null;
        try {
          if (!map.getSource('mask') || !map.getTerrain()) return;
          map.setFeatureState({source: 'mask', id: 0}, {n: ++bump});
          f = fading();
        } catch {
          return; // the map is gone
        }
        if (f === null) {
          // no way to ask: once more after the longest fade
          if (!trail) {
            trail = true;
            window.setTimeout(() => {
              trail = false;
              try {
                if (map.getSource('mask') && map.getTerrain()) map.setFeatureState({source: 'mask', id: 0}, {n: ++bump});
              } catch {}
            }, 420);
          }
        } else if (f) (trail = true), (bumpRaf = requestAnimationFrame(redrape));
        else if (trail) (trail = false), (bumpRaf = requestAnimationFrame(redrape));
      };
      touchRef.current = () => {
        if (!relief || bumpRaf) return;
        bumpRaf = requestAnimationFrame(redrape);
      };
      if (relief) {
        // every paint, filter, visibility or data change: refresh the drape (see touchRef above)
        const m = map as unknown as Record<string, (...a: unknown[]) => unknown>;
        for (const k of ['setPaintProperty', 'setFilter', 'setLayoutProperty']) {
          const orig = m[k].bind(map);
          m[k] = (...a: unknown[]) => {
            const r = orig(...a);
            touchRef.current();
            return r;
          };
        }
        map.on('sourcedata', (e) => {
          if (e.sourceId !== 'mask' && e.isSourceLoaded) touchRef.current();
        });
      }
      // the camera goes with the reader to the next page (lib/camera.ts)
      onHide = () => {
        const ctr = map.getCenter();
        saveCamera({center: [ctr.lng, ctr.lat], zoom: map.getZoom(), bearing: map.getBearing(), pitch: map.getPitch()}, relief);
      };
      window.addEventListener('pagehide', onHide);

      ro = new ResizeObserver(() => map.resize());
      ro.observe(box.current);

      // every colour the map takes from the theme. Not gated on map.isStyleLoaded(): that is false whenever any source
      // is still loading tiles (the metro trains rewrite their source many times a second, terrain tiles stream in),
      // and a theme switch then left the ground, land and relief in the old theme. Only a style that is not in yet
      // refuses a paint change (it throws): then try again shortly.
      let colourTries = 0;
      const applyColors = () => {
        try {
          paintTheme();
          colourTries = 0;
        } catch {
          if (++colourTries < 40) window.setTimeout(applyColors, 120);
        }
      };
      const paintTheme = () => {
        map.setPaintProperty('bg', 'background-color', c('--map-sea'));
        map.setPaintProperty('land', 'fill-color', c('--map-land'));
        map.setPaintProperty('states', 'line-color', c('--map-state'));
        map.setPaintProperty('states-band', 'line-color', c('--map-state-band'));
        map.setPaintProperty('states-hl', 'line-color', c('--cap'));
        map.setPaintProperty('outline', 'line-color', c('--map-outline'));
        map.setPaintProperty('focus-casing', 'line-color', c('--surface'));
        map.setPaintProperty('hover-casing', 'line-color', c('--cap'));
        map.setPaintProperty('sel-glow', 'line-color', c('--cap'));
        map.setPaintProperty('sel-line', 'line-color', c('--ink'));
        map.setPaintProperty('sel-pt', 'circle-color', c('--ink'));
        map.setPaintProperty('sel-pt', 'circle-stroke-color', c('--cap'));
        map.setPaintProperty('pick-glow', 'line-color', c('--cap'));
        map.setPaintProperty('pick-pt', 'circle-color', c('--cap'));
        map.setPaintProperty('hover-pt', 'circle-color', c('--cap'));
        map.setPaintProperty('hover-pt', 'circle-stroke-color', c('--ink'));
        for (const id of EXTRA) if (map.getLayer(id)) map.setPaintProperty(id, 'line-color', c('--notstarted-2'));
        const om = live.current.overlay?.colour ?? 'status';
        map.setPaintProperty('ov-hl', 'line-color', c('--cap'));
        map.setPaintProperty('ov-casing', 'line-color', c('--surface'));
        for (const id of OV_LINES) map.setPaintProperty(id, 'line-color', ovColour(om));
        map.setPaintProperty('ov-pts', 'circle-color', c('--surface'));
        map.setPaintProperty('ov-pts', 'circle-stroke-color', ['case', ['==', ['coalesce', ['get', 'o'], 1], 1], ovColour('own'), c('--muted')] as unknown as Expr);
        paintMetro(map);
        paintRail(map);
        paintFast(map);
        paintState(map);
        paintDetail(map, c);
        if (map.getLayer('hillshade')) {
          map.setPaintProperty('hillshade', 'hillshade-shadow-color', c('--map-relief-shadow'));
          map.setPaintProperty('hillshade', 'hillshade-highlight-color', c('--map-relief-highlight'));
          map.setPaintProperty('hillshade', 'hillshade-accent-color', c('--map-relief-accent'));
          if (!openingLoop.current?.running) map.setPaintProperty('hillshade', 'hillshade-exaggeration', reliefStrength());
          map.setPaintProperty('mask', 'fill-color', c('--map-sea'));
          map.setSky(skyOf(c));
        }
        tmRef.current?.recolor();
        touchRef.current();
        for (const i of DRAW_ORDER) {
          const s = STYLE[i];
          const col = c(s.color);
          if (s.dash) map.setPaintProperty('l' + i, 'line-color', col);
          else if (!introState.current.running) map.setPaintProperty('l' + i, 'line-gradient', gradient(col, 1));
          map.setPaintProperty('ax' + i, 'line-color', col);
          map.setPaintProperty('c' + i, 'circle-color', s.hollow ? c('--map-land') : col);
          map.setPaintProperty('c' + i, 'circle-stroke-color', s.hollow ? col : c('--map-land'));
        }
      };
      // a theme switch inside a view transition (components/shell/bar.tsx) asks for the new colours at once, drawn
      // before the new picture is taken; the system's own switch waits for the next frame as before
      onTheme = (e?: Event) => {
        if ((e as CustomEvent | undefined)?.detail?.sync) {
          applyColors();
          try {
            map.redraw();
          } catch {}
        } else requestAnimationFrame(applyColors);
      };
      window.addEventListener('themechange', onTheme);
      dark = matchMedia('(prefers-color-scheme: dark)');
      dark.addEventListener('change', onTheme);

      // labels: state names now, cities and towns once places.json arrives
      const labels = new LabelLayer(labelBox.current!, map);
      labelsRef.current = labels;
      labels.setReveal(introHidden ? 0 : 2);
      // the page's language: places and states in its script (contract 2.36: every city and town's name in each
      // language, d/places.json); ?labels=<lang> still previews another language's labels on any page
      const loc = new URLSearchParams(location.search).get('labels');
      const lab = loc && ['hi', 'bn', 'mr', 'te', 'ta', 'gu'].includes(loc) ? loc : t.locale;
      if (lab !== 'en') labels.setLocale(lab);
      loadLabelData(labels);
      if (detailOn.current) {
        // towns and villages from the detail tiles in view, once the tiles are in (debounced: tiles arrive in bursts)
        const towns = () => {
          clearTimeout(townsTimer.current);
          townsTimer.current = window.setTimeout(() => {
            if (labelsRef.current !== labels) return;
            labels.setItems('town', map.getZoom() >= 9 ? tilePlaces(map, geoIdx.current) : []);
            labels.update(true);
          }, 180);
        };
        map.on('moveend', towns);
        map.on('sourcedata', (e) => {
          if (e.sourceId === DETAIL_SOURCE && e.isSourceLoaded && map.getZoom() >= 9) towns();
        });
      }

      // pick + hover (hit area ±12 px so a thin line is easy to tap)
      // only layers that are shown (a hidden filter category is never picked)
      const statusLayers = () => [...DRAW_ORDER.map((i) => 'l' + i), ...DRAW_ORDER.map((i) => 'ax' + i), ...DRAW_ORDER.map((i) => 'c' + i), ...EXTRA].filter((id) => map.getLayer(id) && map.getLayoutProperty(id, 'visibility') !== 'none');
      const pickAt = (pt: {x: number; y: number}) => {
        const r = 12;
        const ls = statusLayers();
        if (!ls.length) return null;
        const fs = map.queryRenderedFeatures(
          [
            [pt.x - r, pt.y - r],
            [pt.x + r, pt.y + r],
          ],
          {layers: ls},
        );
        const lit = live.current.cue;
        const focus = live.current.focusIds;
        const L = live.current.layers;
        const sOf = (f: ML.MapGeoJSONFeature) => (typeof f.properties.s === 'number' ? f.properties.s : 7);
        const shown = (f: ML.MapGeoJSONFeature) => (f.layer.id.startsWith('r-') || f.properties.x !== 1 ? roadsOn(L) : xwOn(L));
        const ok = fs.filter((f) => shown(f) && (!lit || lit.includes(sOf(f))) && (!focus || focus.includes(f.properties.id)));
        ok.sort((a, b) => sOf(a) - sOf(b));
        return (ok[0]?.properties.id as string | undefined) ?? null;
      };
      // stations, overlay, metro and rail features under the pointer (stations, then the overlay first), with the
      // tooltip text for each
      const otherAt = (pt: {x: number; y: number}) => {
        const r = 10;
        const box: [[number, number], [number, number]] = [
          [pt.x - r, pt.y - r],
          [pt.x + r, pt.y + r],
        ];
        const faded = othersFaded();
        const ls = [...STATION_PICK, ...OV_LINES, 'sel-line', ...FAST_PICK, ...METRO_PICK, ...RAIL_PICK, ...SROAD_PICK].filter((id) => map.getLayer(id) && map.getLayoutProperty(id, 'visibility') !== 'none' && map.getZoom() >= (map.getLayer(id)?.minzoom ?? 0) && !(faded && OTHER_LAYERS.includes(id)));
        if (!ls.length) return null;
        const fs = map.queryRenderedFeatures(box, {layers: ls});
        const near = (f: ML.MapGeoJSONFeature) => {
          if (f.geometry.type !== 'Point') return 0;
          const q = map.project(f.geometry.coordinates as [number, number]);
          return Math.hypot(q.x - pt.x, q.y - pt.y);
        };
        const rank = (f: ML.MapGeoJSONFeature) =>
          STATION_PICK.includes(f.layer.id) ? (near(f) <= 8 ? -1 : 9) : f.layer.id.startsWith('ov') ? 0 : f.layer.id === 'sel-line' ? 1 : f.layer.id.startsWith('ft') ? 2 : f.layer.id.startsWith('mx') ? 3 : f.layer.id.startsWith('sr') ? 6 : 4 + (f.properties.s === 3 ? 1 : 0);
        fs.sort((a, b) => rank(a) - rank(b) || near(a) - near(b));
        const f = fs[0];
        if (!f) return null;
        const pr = f.properties as Record<string, string | number>;
        if (STATION_PICK.includes(f.layer.id)) {
          if (near(f) > 8) return null;
          const names = String(pr.ln ?? '').split('|').filter(Boolean);
          const cols = String(pr.lc ?? '').split('|');
          const ids = String(pr.lid ?? '').split('|');
          const lines = names.map((n, i) => ({id: ids[i] ?? '', name: n, colour: cols[i] ?? ''}));
          const tip = t('map.station_tip', {name: String(pr.n ?? ''), lines: names.join(', ') || t('map.station_lines_unknown')});
          const at = (f.geometry as GeoJSON.Point).coordinates as At;
          return {layer: f.layer.id, id: 'stn:' + String(pr.n ?? ''), tip, at, info: {kind: 'station', id: 'stn:' + String(pr.n ?? '') + ':' + at.join(','), name: String(pr.n ?? ''), lines, open: Number(pr.o ?? 1) === 1} as PickInfo};
        }
        let tip = '';
        if (f.layer.id === 'sel-line') tip = live.current.selected?.approximate ? t('map.approx_tip') : '';
        else if (f.layer.id.startsWith('ov')) tip = String(pr.tip ?? '') || (Number(pr.a) === 1 ? t('map.approx_tip') : '');
        else if (f.layer.id.startsWith('mx')) tip = t('map.metro_tip', {name: String(pr.n), status: t('metro.status.' + pr.st)}) + (Number(pr.a) === 1 ? t('list.dot') + t('map.approx_tip') : '');
        else if (f.layer.id.startsWith('ft')) tip = t('map.metro_tip', {name: String(pr.n), status: t((pr.src === 'metro' ? 'metro.status.' : 'rail.status_short.') + pr.st)}) + (Number(pr.a) === 1 ? t('list.dot') + t('map.approx_tip') : '');
        else tip = String(pr.n || '') + t('list.dot') + t('rail.status_short.' + (['under_construction', 'partly_commissioned', 'sanctioned', 'commissioned', 'not_published'][Number(pr.s)] ?? 'not_published')) + (Number(pr.a) === 1 ? t('list.dot') + t('map.approx_tip') : '');
        if (f.layer.id.startsWith('sr')) {
          tip = t('roads.map_tip', {name: String(pr.n ?? ''), status: String(pr.sl || '')}) + (Number(pr.a) === 1 ? t('list.dot') + t('map.approx_tip') : '');
          return {layer: f.layer.id, id: String(pr.id ?? ''), tip, at: null as At | null, info: {kind: 'state', id: String(pr.id ?? ''), name: String(pr.n ?? ''), status: Number(pr.s), label: String(pr.sl || ''), late: Number(pr.late ?? 0)} as PickInfo};
        }
        // a fast train opens its metro (RRTS) or rail (HSR) card
        const ft = f.layer.id.startsWith('ft');
        const kind: PickInfo['kind'] = f.layer.id.startsWith('mx') || (ft && pr.src === 'metro') ? 'metro' : f.layer.id.startsWith('rl') || ft ? 'rail' : 'highway';
        const status = kind === 'metro' ? String(pr.st) : ft ? (RAIL_STATUS_CODE[String(pr.st)] ?? 4) : (pr.s as number);
        return {layer: f.layer.id, id: String(pr.id ?? ''), tip, at: null as At | null, info: {kind, id: String(pr.id ?? ''), name: String(pr.n ?? ''), status, city: pr.city ? String(pr.city) : undefined, late: Number(pr.late ?? 0)} as PickInfo};
      };
      const showTip = (pt: {x: number; y: number} | null, text: string) => {
        const el = tipRef.current;
        if (!el) return;
        if (!pt || !text) {
          el.hidden = true;
          return;
        }
        el.textContent = text;
        el.hidden = false;
        const W = map.getContainer().clientWidth;
        const w = el.offsetWidth;
        el.style.transform = `translate(${Math.max(6, Math.min(W - w - 6, pt.x - w / 2))}px, ${Math.max(6, pt.y - el.offsetHeight - 14)}px)`;
      };
      // a touch tap waits out the double-tap window, so a double tap zooms instead of opening a card first
      let pickTimer = 0;
      map.on('click', (e) => {
        if ((e.originalEvent?.target as Element | null)?.closest?.('.mx-city')) return; // a metro city marker (its own handler)
        clearTimeout(pickTimer);
        const other = otherAt(e.point);
        const touch = (e.originalEvent as PointerEvent).pointerType === 'touch';
        const at: At = [e.lngLat.lng, e.lngLat.lat];
        const later = (f: () => void) => (touch ? (pickTimer = window.setTimeout(f, 280)) : f());
        showTip(null, '');
        if (other && other.layer === 'sel-line') {
          showTip(e.point, other.tip);
          return;
        }
        if (other && STATION_PICK.includes(other.layer)) {
          const pt = other.at ?? at;
          later(() => (live.current.onPickOther ? live.current.onPickOther(other.info, pt) : showTip(e.point, other.tip)));
          return;
        }
        if (other && other.layer.startsWith('ov')) {
          if (live.current.onOverlayPick) later(() => live.current.onOverlayPick?.(other.id || null, at));
          else showTip(e.point, other.tip);
          return;
        }
        const id = pickAt(e.point);
        if (other && !id) {
          if (live.current.onPickOther) later(() => live.current.onPickOther?.(other.info, at));
          else showTip(e.point, other.tip);
          return;
        }
        if (!id) {
          // a tap on empty map closes the card
          live.current.onClosePopup?.();
          live.current.onPick?.(null);
          return;
        }
        later(() => live.current.onPick?.(id, at));
      });
      map.on('movestart', () => showTip(null, ''));
      map.on('zoomstart', () => clearTimeout(pickTimer));
      let hoverRaf = 0;
      map.on('mousemove', (e) => {
        cancelAnimationFrame(hoverRaf);
        hoverRaf = requestAnimationFrame(() => {
          const other = otherAt(e.point);
          const station = other && STATION_PICK.includes(other.layer);
          const id = station || (other && other.layer !== 'sel-line' && other.layer.startsWith('ov')) ? null : pickAt(e.point);
          map.getCanvas().style.cursor = id || (other && other.layer !== 'sel-line') ? 'pointer' : '';
          setHover(map, id ?? live.current.hoverId ?? null);
          const ovId = other?.layer.startsWith('ov') && !station ? other.id : null;
          if (map.getLayer('ov-hl')) map.setFilter('ov-hl', ['==', ['get', 'id'], ovId ?? live.current.overlayHover ?? '']);
          showTip(e.point, id ? '' : other?.tip ?? '');
        });
      });
      map.on('mouseout', () => {
        setHover(map, live.current.hoverId ?? null);
        showTip(null, '');
        if (map.getLayer('ov-hl')) map.setFilter('ov-hl', ['==', ['get', 'id'], live.current.overlayHover ?? '']);
      });

      map.on('load', async () => {
        if (disposed) return;
        try {
          const data = await loadLines();
          if (disposed) return;
          linesRef.current = data;
          (map.getSource('projects') as ML.GeoJSONSource).setData(data);
        } catch {
          live.current.onError?.();
        }
        ready.current = true;
        setIsReady(true);
        // narrow maps, and the living map with its time machine along the foot, start with the credits folded behind
        // the (i) button (they are also in the page footer)
        if (map.getContainer().clientWidth < 700 || live.current.variant === 'home') map.getContainer().querySelector('.maplibregl-ctrl-attrib')?.classList.remove('maplibregl-compact-show');
        syncZoom(map);
        applyFocus(map);
        applyHighlight(map);
        live.current.onApi?.({
          fit: (b) => fit(map, b),
          replay: () => (reliefRef.current ? runGlobe(map, true) : runIntro(map, true)),
          setTime: (day, fill = 0) => setTime(map, day, fill),
          shell: loadShell,
          map: () => (mapRef.current === map ? map : null),
          drawIn: () => drawRoutes(map),
          raw: () => mapRef.current,
        });
        live.current.onReady?.();
        const m = modeRef.current;
        if (m === 'globe') runGlobe(map, false);
        else if (m === 'settle') runIntro(map, false);
        else {
          live.current.onIntroDone?.();
          // from the previous page's camera to this page's view (a jump under reduced motion or on a first visit)
          fit(map, live.current.fitTo ?? null, m === 'return' ? 'arrive' : 'jump');
        }
        labels.update(true);
      });
      map.on('move', () => {
        labels.update(false);
        placePopRef.current();
      });
      // the metro city markers: shown or hidden as the zoom crosses CITY_ZOOM; laid out again once a move ends
      map.on('zoom', () => {
        const show = map.getZoom() < CITY_ZOOM && !!live.current.metroCities && !!live.current.layers?.metro;
        // shown or hidden as the zoom crosses CITY_ZOOM; while a zoom runs (a flight, a pinch) laid out again every
        // 0.15 of a zoom step, so markers that come to touch merge at once (rebuilt only when the grouping changes)
        if (show !== cityShown.current || (show && Math.abs(map.getZoom() - cityAt.current) > 0.15)) cityZoom(map);
      });
      map.on('moveend', () => live.current.metroCities && cityZoom(map));
      const touched = (e: {originalEvent?: unknown}) => {
        if (e.originalEvent) userMoved.current = true;
      };
      map.on('dragstart', touched);
      map.on('zoomstart', touched);
      map.on('moveend', () => {
        labels.update(true);
        syncZoom(map);
        if (live.current.neighbours) setNear(map.getZoom() >= NEIGHBOUR_NEAR);
      });
      map.on('resize', () => {
        labels.resize();
        labels.update(true);
      });
      map.on('error', (e) => {
        if (e && 'sourceId' in e && (e as {sourceId?: string}).sourceId === 'base') console.warn('basemap failed', e);
      });
    })();
    return () => {
      disposed = true;
      clearTimeout(townsTimer.current);
      cancelAnimationFrame(introState.current.raf);
      introState.current.timers.forEach(clearTimeout);
      ro?.disconnect();
      if (onTheme) window.removeEventListener('themechange', onTheme);
      if (onTheme && dark) dark.removeEventListener('change', onTheme);
      if (onLayout && mq) mq.removeEventListener('change', onLayout);
      if (onHide) window.removeEventListener('pagehide', onHide);
      openingLoop.current?.destroy();
      tmRef.current = null;
      tmPromise.current = null;
      labelsRef.current?.destroy();
      labelsRef.current = null;
      mapRef.current?.remove();
      mapRef.current = null;
      ready.current = false;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // ---------------------------------------------------------------- camera
  function fit(map: ML.Map, b: [number, number, number, number] | null, how: 'fly' | 'arrive' | 'jump' = 'fly') {
    const el = map.getContainer();
    const wide = el.clientWidth >= 700;
    const project = live.current.variant === 'project';
    // the project page leaves room for the town labels at the route's ends (and the legend and the controls)
    const base = project
      ? wide
        ? {top: 90, bottom: 80, left: 110, right: 110}
        : {top: 58, bottom: 36, left: 44, right: 66}
      : wide
        ? {top: 72, bottom: 72, left: 72, right: 72}
        : {top: 30, bottom: 30, left: 24, right: 24};
    const pad = padOf(base, live.current.insets, live.current.topClear);
    let target = b ? expand(b) : INDIA;
    if (b && project)
      for (const [x, y] of routeTowns.current) target = [Math.min(target[0], x), Math.min(target[1], y), Math.max(target[2], x), Math.max(target[3], y)];
    lastFit.current = b;
    userMoved.current = false;
    if (!b) nationalZoom(map);
    map.stop();
    const duration = live.current.reduced || how === 'jump' ? 0 : how === 'arrive' ? 1300 : 1700;
    const bounds: [[number, number], [number, number]] = [
      [target[0], target[1]],
      [target[2], target[3]],
    ];
    if (reliefRef.current) {
      // the living map keeps its tilt and relief: national view tilted more, a route less
      const cam = map.cameraForBounds(bounds, {padding: pad, ...(b ? {maxZoom: live.current.fitMaxZoom ?? 9.6} : {})});
      if (!cam?.center) return;
      const pitch = b ? (wide ? 30 : 20) : wide ? 38 : 24;
      const ctr = ml().LngLat.convert(cam.center);
      const z = (cam.zoom ?? map.getZoom()) + (b ? 0 : pitch / 38) * 0.22;
      const dest = {center: [ctr.lng, ctr.lat - (b ? 0 : (pitch / 38) * 1.2)] as [number, number], zoom: z, pitch, bearing: b ? 0 : -6};
      if (duration) map.flyTo({...dest, duration, essential: true, curve: 1.35});
      else map.jumpTo(dest);
      const ex = z < 6 ? TERRAIN.exaggeration.national : TERRAIN.exaggeration.near;
      if (duration) map.once('moveend', () => setRelief(map, ex));
      else setRelief(map, ex);
      return;
    }
    map.fitBounds(bounds, {padding: pad, ...(b ? {maxZoom: live.current.fitMaxZoom ?? 9.6} : {}), duration, essential: true, curve: 1.35});
  }

  /** the terrain's exaggeration (created once, then only its exaggeration moves) */
  function setRelief(map: ML.Map, ex: number) {
    if (!map.getSource('dem-t')) return;
    const cur = map.getTerrain();
    if (ex <= 0.01) {
      if (cur) map.setTerrain(null);
      return;
    }
    if (!cur || Math.abs((cur.exaggeration ?? 0) - ex) > 0.01) map.setTerrain({source: 'dem-t', exaggeration: ex});
  }

  // ---------------------------------------------------------------- the opening shot (high tier): globe -> India
  // The globe turns to India, the relief rises and the camera tilts, then the state lines, names and routes arrive
  // (runIntro without its camera). One frame loop, stopped when done; a hand on the map ends it at once.
  function runGlobe(map: ML.Map, replay: boolean) {
    const el = map.getContainer();
    const wide = el.clientWidth >= 700;
    openingLoop.current?.destroy();
    const pad = padOf(wide ? {top: 72, bottom: 72, left: 72, right: 72} : {top: 30, bottom: 30, left: 24, right: 24}, live.current.insets, live.current.topClear);
    const cam = map.cameraForBounds([[INDIA[0], INDIA[1]], [INDIA[2], INDIA[3]]], {padding: pad});
    const fc = cam?.center ? ml().LngLat.convert(cam.center) : {lng: 82.8, lat: 22};
    const P0 = wide ? 38 : 24;
    const end = {lng: fc.lng, lat: fc.lat - 1.2, zoom: (cam?.zoom ?? 3.6) + 0.22, pitch: P0, bearing: -6};
    const start = {lng: 46, lat: 14, zoom: wide ? 1.15 : 0.7};
    map.setMinZoom(0);
    map.jumpTo({center: [start.lng, start.lat], zoom: start.zoom, pitch: 0, bearing: 0});
    if (map.getLayer('hillshade')) map.setPaintProperty('hillshade', 'hillshade-exaggeration', 0);
    setRelief(map, 0);
    const HS = reliefStrength();
    const EX = TERRAIN.exaggeration.national;
    let t = 0;
    let routes = false;
    const stopOn = () => {
      t = 99;
    };
    map.getCanvasContainer().addEventListener('pointerdown', stopOn, {once: true});
    map.getCanvasContainer().addEventListener('wheel', stopOn, {once: true, passive: true});
    let last = performance.now();
    const loop = frameLoop(
      () => {
        // the film keeps to its clock on a slow device (fewer frames, same length)
        const now = performance.now();
        t += Math.min(0.25, (now - last) / 1000);
        last = now;
        const w = ease.inOut(seg(t, 0, 3.8));
        const r = ease.out(seg(t, 2.6, 6.2));
        // longitude goes east the short way round; zoom eases in a touch later than the turn
        const zoom = lerp(start.zoom, end.zoom - 0.22, ease.inOutSine(seg(t, 0.3, 3.8))) + 0.22 * r;
        map.jumpTo({center: [lerp(start.lng, end.lng, w), lerp(start.lat, fc.lat, w) - 1.2 * r], zoom, pitch: end.pitch * r, bearing: end.bearing * r});
        if (map.getLayer('hillshade')) map.setPaintProperty('hillshade', 'hillshade-exaggeration', Math.round(HS * ease.out(seg(t, 2.2, 5.2)) * 1000) / 1000);
        setRelief(map, Math.round(EX * r * 100) / 100);
        touchRef.current();
        if (!routes && t >= 3.4) {
          routes = true;
          runIntro(map, replay, {camera: false});
        }
        if (t >= 6.3) {
          map.setMinZoom(Math.max(2, end.zoom - 1.2));
          setRelief(map, EX);
          if (!routes) runIntro(map, replay, {camera: false});
          return false;
        }
        return true;
      },
      {el},
    );
    openingLoop.current = loop;
    loop.wake();
  }

  // ---------------------------------------------------------------- the time machine (home)
  function setTime(map: ML.Map, day: number | null, fill: number) {
    if (day === null) {
      tmRef.current?.set(null, 0);
      return;
    }
    if (tmRef.current) return tmRef.current.set(day, fill);
    if (!tmPromise.current)
      tmPromise.current = Promise.all([loadShell(), loadLines()])
        .then(([data, lines]) => {
          if (mapRef.current !== map) return null;
          const tm = createTimeline(map, lines, data, {
            css: cssVar,
            base: () => [...DRAW_ORDER.flatMap((i) => ['l' + i, 'ax' + i, 'c' + i]), 'focus-casing', ...EXTRA, ...OTHER_LAYERS],
            before: 'hover-casing',
            glow: () => cssVar('--map-glow') === '1' && live.current.tier !== 'low' && !live.current.reduced,
            changed: () => touchRef.current(),
          });
          tm.filter(hwClause(live.current.layers));
          tmRef.current = tm;
          return tm;
        })
        .catch(() => null);
    tmPromise.current.then((tm) => tm?.set(day, fill));
  }

  // ---------------------------------------------------------------- intro: camera settles, lines draw in by status
  /** the national view's zoom with the page's panels and top row now (topClear can grow after the map was made: the
   *  home's mode switch and chips take one to three rows); the zoom-out floor follows it, so India always fits and the
   *  intro's jump-out can start a little wider than that */
  function nationalZoom(map: ML.Map) {
    const w = map.getContainer().clientWidth >= 700;
    const z = map.cameraForBounds(INDIA, {padding: padOf(w ? {top: 72, bottom: 72, left: 72, right: 72} : {top: 30, bottom: 30, left: 24, right: 24}, live.current.insets, live.current.topClear)})?.zoom ?? map.getZoom();
    if (!reliefRef.current) {
      if (map.getMinZoom() > z - 0.6) map.setMinZoom(Math.max(2, z - 0.6));
      map.setMaxBounds(boundsFor(live.current.insets, live.current.stage, live.current.topClear));
    }
    return z;
  }
  function runIntro(map: ML.Map, replay: boolean, {camera = true}: {camera?: boolean} = {}) {
    const P = live.current;
    if (P.reduced) {
      for (const i of DRAW_ORDER) finalPaint(map, i);
      for (const id of STATE_LAYERS) map.setPaintProperty(id, 'line-opacity', STATE_OP[id]);
      labelsRef.current?.setReveal(2);
      labelsRef.current?.update(true);
      P.onIntroDone?.();
      return;
    }
    cancelAnimationFrame(introState.current.raf);
    introState.current.timers.forEach(clearTimeout);
    introState.current.timers = [];
    introState.current.running = true;
    const labels = labelsRef.current;
    // the national view as fit() frames it (with the page's panels): the jump-out starts a little wider than that
    const fitZoom = nationalZoom(map);
    if (replay) {
      if (camera) map.jumpTo({center: [84.5, 25.5], zoom: fitZoom - 0.55});
      for (const i of DRAW_ORDER) {
        const s = STYLE[i];
        map.setPaintProperty('l' + i, 'line-opacity-transition', {duration: 0, delay: 0});
        map.setPaintProperty('c' + i, 'circle-opacity-transition', {duration: 0, delay: 0});
        map.setPaintProperty('c' + i, 'circle-stroke-opacity-transition', {duration: 0, delay: 0});
        if (s.dash) map.setPaintProperty('l' + i, 'line-opacity', 0);
        else map.setPaintProperty('l' + i, 'line-gradient', gradient(cssVar(s.color), 0));
        map.setPaintProperty('ax' + i, 'line-opacity-transition', {duration: 0, delay: 0});
        map.setPaintProperty('ax' + i, 'line-opacity', 0);
        map.setPaintProperty('c' + i, 'circle-opacity', 0);
        map.setPaintProperty('c' + i, 'circle-stroke-opacity', 0);
      }
      for (const id of EXTRA)
        if (map.getLayer(id)) {
          map.setPaintProperty(id, 'line-opacity-transition', {duration: 0, delay: 0});
          map.setPaintProperty(id, 'line-opacity', 0);
        }
      for (const id of STATE_LAYERS) {
        map.setPaintProperty(id, 'line-opacity-transition', {duration: 0, delay: 0});
        map.setPaintProperty(id, 'line-opacity', 0);
      }
      labels?.setReveal(0);
      labels?.update(false);
    }
    if (camera) fit(map, null);
    // state lines, then state names and capitals, then the other cities
    for (const id of STATE_LAYERS) {
      map.setPaintProperty(id, 'line-opacity-transition', {duration: INTRO.statesDur, delay: INTRO.states});
      map.setPaintProperty(id, 'line-opacity', STATE_OP[id]);
    }
    const later = (ms: number, f: () => void) => introState.current.timers.push(window.setTimeout(f, ms));
    later(INTRO.labels1, () => (labels?.setReveal(1), labels?.update(false)));
    later(INTRO.labels2, () => (labels?.setReveal(2), labels?.update(false)));
    const STAGGER = 360;
    const DUR = 820;
    const LEAD = INTRO.routes;
    const t0 = performance.now() + LEAD;
    const started = new Set<number>();
    INTRO_ORDER.forEach((i, k) => {
      const s = STYLE[i];
      const delay = LEAD + k * STAGGER;
      const tr = {duration: 520, delay};
      map.setPaintProperty('c' + i, 'circle-opacity-transition', tr);
      map.setPaintProperty('c' + i, 'circle-stroke-opacity-transition', tr);
      map.setPaintProperty('c' + i, 'circle-opacity', s.op);
      map.setPaintProperty('c' + i, 'circle-stroke-opacity', s.op);
      map.setPaintProperty('ax' + i, 'line-opacity-transition', {duration: 700, delay});
      map.setPaintProperty('ax' + i, 'line-opacity', lineOpacity(i, s.op * APPROX_OP));
      if (s.dash) {
        map.setPaintProperty('l' + i, 'line-opacity-transition', {duration: 700, delay});
        map.setPaintProperty('l' + i, 'line-opacity', lineOpacity(i));
      }
      if (i === 7)
        for (const id of EXTRA)
          if (map.getLayer(id)) {
            map.setPaintProperty(id, 'line-opacity-transition', {duration: 900, delay});
            map.setPaintProperty(id, 'line-opacity', lineOpacity(7, EXTRA_OP));
          }
    });
    const last = new Map<number, number>();
    const tick = (now: number) => {
      let busy = false;
      INTRO_ORDER.forEach((i, k) => {
        const local = (now - t0 - k * STAGGER) / DUR;
        if (local >= 0 && !started.has(i)) {
          started.add(i);
          live.current.onIntroStatus?.(i);
        }
        if (!SOLID.includes(i)) {
          if (local < 1) busy = true;
          return;
        }
        const p = Math.min(1, Math.max(0, local));
        const q = p >= 1 ? 1 : Math.round(easeOut(p) * 60) / 60;
        if (last.get(i) !== q) {
          last.set(i, q);
          map.setPaintProperty('l' + i, 'line-gradient', gradient(cssVar(STYLE[i].color), q));
        }
        if (p < 1) busy = true;
      });
      if (busy) introState.current.raf = requestAnimationFrame(tick);
      else {
        introState.current.running = false;
        for (const i of DRAW_ORDER) {
          map.setPaintProperty('l' + i, 'line-opacity-transition', {duration: 350, delay: 0});
          map.setPaintProperty('ax' + i, 'line-opacity-transition', {duration: 350, delay: 0});
          map.setPaintProperty('c' + i, 'circle-opacity-transition', {duration: 350, delay: 0});
          map.setPaintProperty('c' + i, 'circle-stroke-opacity-transition', {duration: 350, delay: 0});
        }
        for (const id of EXTRA) if (map.getLayer(id)) map.setPaintProperty(id, 'line-opacity-transition', {duration: 350, delay: 0});
        for (const id of STATE_LAYERS) map.setPaintProperty(id, 'line-opacity-transition', {duration: 0, delay: 0});
        applyFocus(map);
        labels?.setReveal(2);
        labels?.update(true);
        live.current.onIntroDone?.();
        // a place chosen (or deep-linked) while the intro ran: go there now
        if (live.current.fitTo) fit(map, live.current.fitTo);
      }
    };
    introState.current.raf = requestAnimationFrame(tick);
  }

  // ---------------------------------------------------------------- wave 2: routes draw in where they are (state hubs)
  function drawRoutes(map: ML.Map) {
    const P = live.current;
    if (P.reduced || (P.tier ?? currentTier()) === 'low' || introState.current.running) return;
    introState.current.timers.forEach(clearTimeout);
    introState.current.timers = [];
    introState.current.running = true;
    const STAGGER = 150, DUR = 900, LEAD = 120;
    INTRO_ORDER.forEach((i, k) => {
      const s = STYLE[i];
      if (s.dash) {
        map.setPaintProperty('l' + i, 'line-opacity', 0);
        introState.current.timers.push(window.setTimeout(() => map.setPaintProperty('l' + i, 'line-opacity', lineOpacity(i)), LEAD + k * STAGGER));
      } else map.setPaintProperty('l' + i, 'line-gradient', gradient(cssVar(s.color), 0));
    });
    const t0 = performance.now() + LEAD;
    const last = new Map<number, number>();
    const tick = (now: number) => {
      let busy = false;
      INTRO_ORDER.forEach((i, k) => {
        if (!SOLID.includes(i)) return;
        const p = Math.min(1, Math.max(0, (now - t0 - k * STAGGER) / DUR));
        const q = p >= 1 ? 1 : Math.round(easeOut(p) * 60) / 60;
        if (last.get(i) !== q) {
          last.set(i, q);
          map.setPaintProperty('l' + i, 'line-gradient', gradient(cssVar(STYLE[i].color), q));
        }
        if (p < 1) busy = true;
      });
      if (busy) introState.current.raf = requestAnimationFrame(tick);
      else {
        introState.current.running = false;
        applyFocus(map);
      }
    };
    introState.current.raf = requestAnimationFrame(tick);
  }

  function finalPaint(map: ML.Map, i: number) {
    const s = STYLE[i];
    if (!s.dash) map.setPaintProperty('l' + i, 'line-gradient', gradient(cssVar(s.color), 1));
    map.setPaintProperty('l' + i, 'line-opacity', lineOpacity(i));
    map.setPaintProperty('ax' + i, 'line-opacity', lineOpacity(i, s.op * APPROX_OP));
  }

  // ---------------------------------------------------------------- cue + focus + selection
  function lineOpacity(i: number, baseOverride?: number): ML.ExpressionSpecification | number {
    const {cue, focusIds, variant} = live.current;
    const base = baseOverride ?? STYLE[i].op;
    const lit = !cue || cue.includes(i);
    const dim = variant === 'project' ? 0.3 : 0.09;
    if (focusIds) return ['case', ['in', ['get', 'id'], ['literal', focusIds]], lit ? base : base * 0.4, 0.07] as ML.ExpressionSpecification;
    return lit ? (variant === 'project' ? base * 0.45 : base) : dim;
  }
  function applyFocus(map: ML.Map) {
    if (!ready.current || introState.current.running) return;
    const {focusIds} = live.current;
    for (const i of DRAW_ORDER) {
      const op = lineOpacity(i);
      map.setPaintProperty('l' + i, 'line-opacity', op);
      map.setPaintProperty('ax' + i, 'line-opacity', lineOpacity(i, STYLE[i].op * APPROX_OP));
      map.setPaintProperty('c' + i, 'circle-opacity', op);
      map.setPaintProperty('c' + i, 'circle-stroke-opacity', op);
    }
    for (const id of EXTRA) if (map.getLayer(id)) map.setPaintProperty(id, 'line-opacity', lineOpacity(7, EXTRA_OP));
    map.setFilter('focus-casing', withHw(['in', ['get', 'id'], ['literal', focusIds ?? []]], live.current.layers));
  }
  function setHover(map: ML.Map, id: string | null) {
    if (!map.getLayer('hover-casing')) return;
    const L = live.current.layers;
    map.setFilter('hover-casing', withHw(hoverBase(id, false), L));
    map.setFilter('hover-pt', withHw(hoverBase(id, true), L));
  }
  // the map filters on the highway layers: roads (no `x`) and expressways (`x: 1`) of the same status layers
  function applyHwFilter(map: ML.Map) {
    const L = live.current.layers;
    for (const i of DRAW_ORDER) {
      if (map.getLayer('l' + i)) map.setFilter('l' + i, withHw(lineBase(i), L));
      if (map.getLayer('ax' + i)) map.setFilter('ax' + i, withHw(approxBase(i), L));
      if (map.getLayer('c' + i)) map.setFilter('c' + i, withHw(pointBase(i), L));
    }
    if (map.getLayer('focus-casing')) map.setFilter('focus-casing', withHw(['in', ['get', 'id'], ['literal', live.current.focusIds ?? []]], L));
    setHover(map, live.current.hoverId ?? null);
  }
  /** older MoRTH / NHIDCL records are roads: shown only with "Show older projects" and the Roads filter on */
  const olderVisible = () => !!live.current.showOlder && roadsOn(live.current.layers);
  /** home: while one highway status is lit (picked in the key, or the story's chapter in view), metro, rail and fast
   *  trains fade like the highways outside it, cannot be tapped, and lose their station names */
  const othersFaded = () => live.current.variant === 'home' && (!!live.current.cue || !!live.current.quiet);
  function applyOthersFade(map: ML.Map) {
    const fade = othersFaded();
    // a project, corridor or news map: the other works stay tappable, at half their opacity (none of these opacities
    // is a zoom expression, so a product is a valid one)
    const faint = !fade && !!live.current.neighbours && live.current.variant === 'project';
    const scaled = (v: ML.DataDrivenPropertyValueSpecification<number>) => (typeof v === 'number' ? v * NEIGHBOUR_OP : (['*', NEIGHBOUR_OP, v] as unknown as Expr));
    for (const id of OTHER_LAYERS) {
      const ly = map.getLayer(id);
      if (!ly) continue;
      const props: ('line-opacity' | 'circle-opacity' | 'circle-stroke-opacity')[] = ly.type === 'line' ? ['line-opacity'] : ly.type === 'circle' ? ['circle-opacity', 'circle-stroke-opacity'] : [];
      for (const p of props) {
        const k = id + '|' + p;
        if (!othersBase.current.has(k)) othersBase.current.set(k, (map.getPaintProperty(id, p) as ML.DataDrivenPropertyValueSpecification<number> | undefined) ?? 1);
        const base = othersBase.current.get(k)!;
        map.setPaintProperty(id, p, fade ? OTHER_FADE : faint ? scaled(base) : base);
      }
    }
  }

  useEffect(() => {
    const map = mapRef.current;
    if (map && isReady) {
      applyOthersFade(map);
      applyStationLabels();
    }
    if (map && ready.current) applyFocus(map);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [props.cue, props.focusIds, props.quiet]);
  useEffect(() => {
    const map = mapRef.current;
    if (map && ready.current) setHover(map, props.hoverId ?? null);
  }, [props.hoverId]);
  useEffect(() => {
    const map = mapRef.current;
    if (!map || !ready.current || !olderVisible()) {
      if (map) for (const id of EXTRA) if (map.getLayer(id)) map.setLayoutProperty(id, 'visibility', 'none');
      return;
    }
    if (!olderAdded.current && olderSource.current)
      olderAdded.current = olderSource.current().then((spec) => {
        if (!map.getSource('routes')) map.addSource('routes', spec);
        for (const id of EXTRA)
          if (!map.getLayer(id))
            map.addLayer(
              {
                id,
                type: 'line',
                source: 'routes',
                'source-layer': id.slice(2),
                layout: {'line-cap': 'round', 'line-join': 'round'},
                paint: {'line-color': cssVar('--notstarted-2'), 'line-width': widthExpr(1.1), 'line-dasharray': [0.1, 2.4], 'line-opacity': lineOpacity(7, EXTRA_OP)},
              } as unknown as ML.LayerSpecification,
              'l3',
            );
      });
    olderAdded.current?.then(() => {
      for (const id of EXTRA) if (map.getLayer(id)) map.setLayoutProperty(id, 'visibility', olderVisible() ? 'visible' : 'none');
    }).catch(() => {});
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [props.showOlder, props.layers?.roads, props.layers?.highways]);
  const insetKey = JSON.stringify(props.insets ?? null);
  useEffect(() => {
    const map = mapRef.current;
    if (!map || !ready.current) return;
    if (!reliefRef.current) map.setMaxBounds(boundsFor(live.current.insets, live.current.stage, live.current.topClear));
    if (!introState.current.running && !openingLoop.current?.running && !userMoved.current) fit(map, lastFit.current, 'arrive');
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [insetKey]);
  // the page's view changed (the home's mode): frame it once more, two frames on, when the page's overlays have their
  // new size (topClear); never while the opening plays or after the reader moved the map
  const firstRefit = useRef(true);
  useEffect(() => {
    if (firstRefit.current) {
      firstRefit.current = false;
      return;
    }
    let raf = requestAnimationFrame(() => {
      raf = requestAnimationFrame(() => {
        const map = mapRef.current;
        if (!map || !ready.current || introState.current.running || openingLoop.current?.running || userMoved.current) return;
        fit(map, lastFit.current, 'arrive');
      });
    });
    return () => cancelAnimationFrame(raf);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [props.refitKey]);
  const stageKey = JSON.stringify(props.stage ?? null);
  useEffect(() => {
    const map = mapRef.current;
    if (!map) return;
    map.setPadding(live.current.stage ?? NO_PAD);
    if (!ready.current) return;
    if (!reliefRef.current) map.setMaxBounds(boundsFor(live.current.insets, live.current.stage, live.current.topClear));
    if (!introState.current.running && !openingLoop.current?.running && !userMoved.current) fit(map, lastFit.current, 'jump');
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [stageKey]);
  const fitKey = props.fitTo ? props.fitTo.join(',') : '';
  useEffect(() => {
    const map = mapRef.current;
    if (map && ready.current && !introState.current.running) fit(map, props.fitTo);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [fitKey]);

  // ---------------------------------------------------------------- home layers: highways, metro, rail
  const OSM = t('map.osm_credit');
  function paintMetro(map: ML.Map) {
    if (!map.getLayer('mx-open') || !ovColourRef.current) return;
    const own = ovColourRef.current('own');
    map.setPaintProperty('mx-casing', 'line-color', cssVar('--surface'));
    for (const id of ['mx-open', 'mx-build', 'mx-unk', 'mx-approx']) map.setPaintProperty(id, 'line-color', own);
    map.setPaintProperty('mx-stn', 'circle-color', cssVar('--surface'));
    map.setPaintProperty('mx-stn', 'circle-stroke-color', own);
  }
  function paintRail(map: ML.Map) {
    if (!map.getLayer('rl-done')) return;
    map.setPaintProperty('rl-done', 'line-color', cssVar('--done'));
    map.setPaintProperty('rl-other', 'line-color', cssVar('--notstarted-2'));
    map.setPaintProperty('rl-build', 'line-color', cssVar('--rail'));
    map.setPaintProperty('rl-build-x', 'line-color', cssVar('--rail'));
    map.setPaintProperty('rl-late', 'line-color', cssVar('--late'));
  }
  function paintFast(map: ML.Map) {
    if (!map.getLayer('ft-line')) return;
    map.setPaintProperty('ft-casing', 'line-color', cssVar('--surface'));
    map.setPaintProperty('ft-line', 'line-color', cssVar('--fast'));
    if (map.getLayer('ft-plan')) map.setPaintProperty('ft-plan', 'line-color', cssVar('--fast'));
    map.setPaintProperty('ft-ties', 'line-color', cssVar('--surface'));
    map.setPaintProperty('ft-stn', 'circle-color', cssVar('--surface'));
    map.setPaintProperty('ft-stn', 'circle-stroke-color', cssVar('--fast'));
  }
  function ensureFast(map: ML.Map) {
    if (!fastAdded.current)
      fastAdded.current = loadFastLayer().then(({lines, stations}) => {
        if (mapRef.current !== map) return;
        layerData.current.fast = lines;
        layerData.current.fastStn = stations;
        if (!map.getSource('fast')) map.addSource('fast', {type: 'geojson', data: lines, attribution: OSM});
        if (!map.getSource('fast-stn')) map.addSource('fast-stn', {type: 'geojson', data: stations});
        const lay = (spec: object) => map.addLayer(spec as ML.LayerSpecification, 'hover-casing');
        // the railway symbol: a surface casing, a thick --fast line, --surface ties along its middle. Approximate
        // routes (a) and sanctioned / unconfirmed lines (f) are faded and dashed, without ties
        const solid = ['all', ['==', ['get', 'a'], 0], ['==', ['get', 'f'], 0]];
        lay({id: 'ft-casing', type: 'line', source: 'fast', filter: solid, layout: {'line-cap': 'round', 'line-join': 'round'}, paint: {'line-color': cssVar('--surface'), 'line-width': widthExpr(4.4), 'line-opacity': 0.95}});
        // announced / study-stage corridors (p): long dashes in --fast, so a plan never reads as a line being built
        lay({id: 'ft-plan', type: 'line', source: 'fast', filter: ['==', ['coalesce', ['get', 'p'], 0], 1], layout: {'line-join': 'round'}, paint: {'line-color': cssVar('--fast'), 'line-width': widthExpr(1.9), 'line-opacity': 0.8, 'line-dasharray': [3.2, 2.4]}});
        lay({id: 'ft-line', type: 'line', source: 'fast', filter: ['!=', ['coalesce', ['get', 'p'], 0], 1], layout: {'line-cap': 'round', 'line-join': 'round'}, paint: {'line-color': cssVar('--fast'), 'line-width': widthExpr(2.8), 'line-opacity': ['case', ['==', ['get', 'f'], 1], 0.5, ['==', ['get', 'a'], 1], 0.6, 1]}});
        lay({id: 'ft-ties', type: 'line', source: 'fast', filter: solid, layout: {'line-join': 'round'}, paint: {'line-color': cssVar('--surface'), 'line-width': widthExpr(1.05), 'line-dasharray': [2, 2]}});
        lay({
          id: 'ft-stn',
          type: 'circle',
          source: 'fast-stn',
          minzoom: KEY_STATION_ZOOM,
          paint: {'circle-radius': ['interpolate', ['linear'], ['zoom'], KEY_STATION_ZOOM, 1.8, 10.5, 2.6, 13, 4.6], 'circle-color': cssVar('--surface'), 'circle-stroke-color': cssVar('--fast'), 'circle-stroke-width': 1.8, 'circle-stroke-opacity': ['case', ['==', ['get', 'o'], 1], 1, 0.55]},
        });
      });
    return fastAdded.current;
  }
  function ensureMetro(map: ML.Map) {
    if (!metroAdded.current)
      metroAdded.current = loadMetroLayer().then(({lines, stations}) => {
        if (mapRef.current !== map) return;
        layerData.current.metro = lines;
        layerData.current.metroStn = stations;
        if (!map.getSource('metro')) map.addSource('metro', {type: 'geojson', data: lines, attribution: OSM});
        if (!map.getSource('metro-stn')) map.addSource('metro-stn', {type: 'geojson', data: stations});
        const own = ovColourRef.current!('own');
        const lay = (spec: object) => map.addLayer(spec as ML.LayerSpecification, 'hover-casing');
        lay({id: 'mx-casing', type: 'line', source: 'metro', filter: ['all', ['==', ['get', 'a'], 0], ['==', ['get', 'd'], 0]], layout: {'line-cap': 'round', 'line-join': 'round'}, paint: {'line-color': cssVar('--surface'), 'line-width': widthExpr(3.4), 'line-opacity': 0.9}});
        lay({id: 'mx-open', type: 'line', source: 'metro', filter: ['all', ['==', ['get', 'a'], 0], ['==', ['get', 'd'], 0]], layout: {'line-cap': 'round', 'line-join': 'round'}, paint: {'line-color': own, 'line-width': widthExpr(1.9)}});
        lay({id: 'mx-build', type: 'line', source: 'metro', filter: ['all', ['==', ['get', 'a'], 0], ['==', ['get', 'd'], 1]], layout: {'line-join': 'round'}, paint: {'line-color': own, 'line-width': widthExpr(1.9), 'line-dasharray': [2, 1.3]}});
        lay({id: 'mx-unk', type: 'line', source: 'metro', filter: ['all', ['==', ['get', 'a'], 0], ['==', ['get', 'd'], 2]], layout: {'line-cap': 'round', 'line-join': 'round'}, paint: {'line-color': own, 'line-width': widthExpr(1.4), 'line-dasharray': [0.1, 2], 'line-opacity': 0.8}});
        lay({id: 'mx-approx', type: 'line', source: 'metro', filter: ['==', ['get', 'a'], 1], layout: {'line-join': 'round'}, paint: {'line-color': own, 'line-width': widthExpr(1.5), 'line-dasharray': [0.9, 1.4], 'line-opacity': 0.6}});
        // never seen, never picked: keeps the metro source in use (its credit in the map's attribution) while Metro
        // mode shows city markers instead of the lines below CITY_ZOOM
        lay({id: 'mx-credit', type: 'line', source: 'metro', paint: {'line-opacity': 0, 'line-width': 0.1}});
        lay({
          id: 'mx-stn',
          type: 'circle',
          source: 'metro-stn',
          minzoom: KEY_STATION_ZOOM,
          paint: {'circle-radius': ['interpolate', ['linear'], ['zoom'], KEY_STATION_ZOOM, 1.5, 10.5, 2.2, 13, 4.2], 'circle-color': cssVar('--surface'), 'circle-stroke-color': own, 'circle-stroke-width': 1.4, 'circle-stroke-opacity': ['case', ['==', ['get', 'o'], 1], 1, 0.55]},
        });
      });
    return metroAdded.current;
  }
  // ---------------------------------------------------------------- metro cities (home, Metro mode)
  /** markers shown only below CITY_ZOOM, and only while Metro mode and the metro layer are on */
  function cityZoom(map: ML.Map) {
    const on = !!live.current.metroCities && !!live.current.layers?.metro;
    const show = on && map.getZoom() < CITY_ZOOM && !!cityBase.current?.length;
    if (show) cityLayout(map);
    for (const c of cityMarkers.current ?? []) c.el.hidden = !show;
    if (show !== cityShown.current) {
      cityShown.current = show;
      labelsRef.current?.setMarkers(show ? cityLabels.current : []);
      labelsRef.current?.update(true);
    }
  }
  /** the metro cities from the drawn lines: lines, how many past their target, the box. Cities a few km apart (Delhi,
   *  Noida, Gurugram; Mumbai, Navi Mumbai, Thane) are one city here: apart they would sit on one another at any scale
   *  the markers show at */
  function cityGroups(): CityGroup[] {
    const by = new Map<string, {n: number; late: number; b: Box4}>();
    for (const f of layerData.current.metro!.features) {
      const p = f.properties as {city: string; late: number};
      const g = f.geometry as GeoJSON.LineString | GeoJSON.MultiLineString;
      const pts = (g.type === 'LineString' ? [g.coordinates] : g.coordinates).flat();
      const c = by.get(p.city) ?? {n: 0, late: 0, b: [180, 90, -180, -90] as Box4};
      c.n++;
      if (p.late) c.late++;
      for (const [x, y] of pts) c.b = [Math.min(c.b[0], x), Math.min(c.b[1], y), Math.max(c.b[2], x), Math.max(c.b[3], y)];
      by.set(p.city, c);
    }
    const groups: CityGroup[] = [];
    for (const [city, c] of [...by].sort((x, y) => y[1].n - x[1].n)) {
      const [x, y] = boxMid(c.b);
      const near = groups.find((g) => {
        const [gx, gy] = boxMid(g.b);
        return Math.hypot((x - gx) * 111 * Math.cos((y * Math.PI) / 180), (y - gy) * 111) < 45;
      });
      if (near) {
        near.names.push(city);
        near.n += c.n;
        near.late += c.late;
        near.b = boxUnion(near.b, c.b);
      } else groups.push({names: [city], n: c.n, late: c.late, b: [...c.b] as Box4});
    }
    return groups;
  }
  /** The markers for the zoom on screen. Cities whose circles would touch at this zoom share one marker (the count of
   *  all their lines, the red share of those past their target); a tap on it zooms in until they part, a tap on one
   *  city zooms to its lines. Laid out again when a move ends, rebuilt only when the grouping changes. */
  function cityLayout(map: ML.Map) {
    const base = cityBase.current;
    const ml = cityMl.current;
    if (!base?.length || !ml) return;
    cityAt.current = map.getZoom();
    type Cl = {g: CityGroup[]; n: number; late: number; b: Box4; at: [number, number]; p: {x: number; y: number}; r: number};
    const centre = (gs: CityGroup[]): [number, number] => {
      const w = gs.reduce((a, g) => a + g.n, 0);
      return [gs.reduce((a, g) => a + boxMid(g.b)[0] * g.n, 0) / w, gs.reduce((a, g) => a + boxMid(g.b)[1] * g.n, 0) / w];
    };
    const cl: Cl[] = base.map((g) => {
      const at = boxMid(g.b);
      return {g: [g], n: g.n, late: g.late, b: g.b, at, p: map.project(at), r: cityD(g.n) / 2};
    });
    for (let merged = true; merged; ) {
      merged = false;
      cl.sort((a, x) => x.n - a.n);
      for (let i = 0; i < cl.length && !merged; i++)
        for (let j = i + 1; j < cl.length && !merged; j++) {
          const a = cl[i], c = cl[j];
          // apart by 4 px, and a tenth more: a zoom may run on by 0.15 of a step before the next layout
          if (Math.hypot(a.p.x - c.p.x, a.p.y - c.p.y) >= (a.r + c.r + 4) * 1.1) continue;
          a.g.push(...c.g);
          a.n += c.n;
          a.late += c.late;
          a.b = boxUnion(a.b, c.b);
          a.at = centre(a.g);
          a.p = map.project(a.at);
          a.r = cityD(a.n) / 2;
          cl.splice(j, 1);
          merged = true;
        }
    }
    const key = cl.map((c) => c.g.map((g) => g.names[0]).join('+')).sort().join('|');
    if (key === cityKey.current) return;
    cityKey.current = key;
    for (const c of cityMarkers.current ?? []) c.m.remove();
    cityMarkers.current = [];
    cityLabels.current = [];
    const nameOf = (g: CityGroup) => (g.names.length > 1 && g.names.includes('Delhi') ? t.place('Delhi NCR') : t.place(g.names[0]));
    for (const c of cl) {
      const city = c.g[0].names[0];
      const where = c.g.flatMap((g) => g.names).map((x) => t.place(x)).join(t('list.comma'));
      const el = document.createElement('button');
      el.type = 'button';
      el.className = 'mx-city' + (c.late ? ' is-late' : '') + (c.g.length > 1 ? ' is-group' : '');
      el.dataset.city = city;
      el.hidden = true;
      el.style.setProperty('--d', cityD(c.n) + 'px');
      el.style.setProperty('--lp', Math.round((c.late / c.n) * 100) + '%');
      const label = document.createElement('span');
      label.textContent = String(c.n);
      label.setAttribute('aria-hidden', 'true');
      el.append(label);
      el.setAttribute('aria-label', t('map.metro_city', {city: where, n: c.n, late: c.late}));
      el.title = where;
      const several = c.g.length > 1;
      const box = c.b;
      el.addEventListener('click', (e) => {
        e.stopPropagation();
        // the city's lines framed like any other fit: clear of the page's panels and its top row (the home's mode
        // switch, chips and note: topClear)
        const p = map.getContainer().clientWidth < 700 ? 36 : 72;
        const pad = padOf({top: p, right: p, bottom: p, left: p}, live.current.insets, live.current.topClear);
        // a tilted map (the high tier) draws the far, northern end higher than a flat fit puts it: more room at the top
        if (map.getPitch() > 5) pad.top += 32;
        const cam = map.cameraForBounds([[box[0], box[1]], [box[2], box[3]]], {padding: pad, maxZoom: 12.5});
        if (!cam) return;
        // several cities: in until they part (never past the zoom the lines take over); one city: to its lines
        const zoom = several ? Math.min(Math.max(cam.zoom ?? 0, map.getZoom() + 1), CITY_ZOOM - 0.1) : Math.max(cam.zoom ?? CITY_ZOOM, CITY_ZOOM + 0.6);
        map.easeTo({...cam, zoom, duration: live.current.reduced ? 0 : 700});
      });
      const m = new ml.Marker({element: el, anchor: 'center'}).setLngLat(c.at).addTo(map);
      cityMarkers.current.push({el, m});
      // its name beside it in the map's label style: the main city (Delhi with its neighbours: "Delhi NCR"); a marker
      // for two cities names both, for more the biggest and how many more (short, so it finds room beside the circle)
      const names = c.g.map(nameOf);
      const text = names.length <= 2 ? names.join(' · ') : names[0] + ' +' + num(names.length - 1);
      cityLabels.current.push({id: city, text, lon: c.at[0], lat: c.at[1], r: c.r + 2});
    }
    if (cityShown.current) {
      labelsRef.current?.setMarkers(cityLabels.current);
      labelsRef.current?.update(true);
    }
  }
  function applyMetroCities(map: ML.Map) {
    const on = !!live.current.metroCities && !!live.current.layers?.metro && !!layerData.current.metro;
    for (const id of METRO_LINE_LAYERS) if (map.getLayer(id)) map.setLayerZoomRange(id, on ? CITY_ZOOM : 0, 24);
    if (on && !cityBase.current) {
      cityBase.current = cityGroups();
      loadMapLibre().then((ml) => {
        if (mapRef.current !== map) return;
        cityMl.current = ml;
        cityZoom(map);
      });
    }
    cityZoom(map);
  }
  useEffect(() => {
    const map = mapRef.current;
    if (map && isReady && layerData.current.metro) applyMetroCities(map);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [props.metroCities, isReady]);

  function paintState(map: ML.Map) {
    if (!map.getLayer('sr-line') || !ovColourRef.current) return;
    map.setPaintProperty('sr-casing', 'line-color', cssVar('--surface'));
    for (const id of SROAD_PICK) map.setPaintProperty(id, 'line-color', ovColourRef.current('status'));
  }
  function ensureState(map: ML.Map) {
    if (!stateAdded.current)
      stateAdded.current = loadStateLayer()
        .then((fc) => {
          if (mapRef.current !== map) return;
          layerData.current.state = fc;
          if (!map.getSource('state-roads')) map.addSource('state-roads', {type: 'geojson', data: fc, attribution: OSM});
          const lay = (spec: object) => map.addLayer(spec as ML.LayerSpecification, 'focus-casing');
          const col = ovColourRef.current!('status');
          lay({id: 'sr-casing', type: 'line', source: 'state-roads', filter: ['==', ['get', 'a'], 0], layout: {'line-cap': 'round', 'line-join': 'round'}, paint: {'line-color': cssVar('--surface'), 'line-width': widthExpr(2.6), 'line-opacity': 0.9}});
          lay({id: 'sr-line', type: 'line', source: 'state-roads', filter: ['==', ['get', 'a'], 0], layout: {'line-cap': 'round', 'line-join': 'round'}, paint: {'line-color': col, 'line-width': widthExpr(1.3)}});
          lay({id: 'sr-approx', type: 'line', source: 'state-roads', filter: ['==', ['get', 'a'], 1], layout: {'line-join': 'round'}, paint: {'line-color': col, 'line-width': widthExpr(1.3), 'line-dasharray': [2.2, 1.6], 'line-opacity': 0.9}});
        })
        .catch((e) => {
          stateAdded.current = null;
          throw e;
        });
    return stateAdded.current;
  }
  function ensureRail(map: ML.Map) {
    if (!railAdded.current)
      railAdded.current = loadRailLayer().then((fc) => {
        if (mapRef.current !== map) return;
        layerData.current.rail = fc;
        if (!map.getSource('rail')) map.addSource('rail', {type: 'geojson', data: fc, attribution: OSM});
        const lay = (spec: object) => map.addLayer(spec as ML.LayerSpecification, 'focus-casing');
        // commissioned works recede; works being built stand out; approximate lines are always dashed
        lay({id: 'rl-done', type: 'line', source: 'rail', filter: ['==', ['get', 's'], 3], layout: {'line-join': 'round'}, paint: {'line-color': cssVar('--done'), 'line-width': widthExpr(0.8), 'line-opacity': 0.45, 'line-dasharray': [2.5, 2.5]}});
        lay({id: 'rl-other', type: 'line', source: 'rail', filter: ['any', ['==', ['get', 's'], 2], ['==', ['get', 's'], 4]], layout: {'line-join': 'round'}, paint: {'line-color': cssVar('--notstarted-2'), 'line-width': widthExpr(1), 'line-opacity': 0.6, 'line-dasharray': [0.6, 2.2]}});
        lay({id: 'rl-build', type: 'line', source: 'rail', filter: ['all', ['<=', ['get', 's'], 1], ['==', ['get', 'a'], 1], ['==', ['get', 'late'], 0]], layout: {'line-join': 'round'}, paint: {'line-color': cssVar('--rail'), 'line-width': widthExpr(1.35), 'line-opacity': 0.85, 'line-dasharray': [3, 1.8]}});
        lay({id: 'rl-build-x', type: 'line', source: 'rail', filter: ['all', ['<=', ['get', 's'], 1], ['==', ['get', 'a'], 0], ['==', ['get', 'late'], 0]], layout: {'line-cap': 'round', 'line-join': 'round'}, paint: {'line-color': cssVar('--rail'), 'line-width': widthExpr(1.5), 'line-opacity': 0.95}});
        lay({id: 'rl-late', type: 'line', source: 'rail', filter: ['==', ['get', 'late'], 1], layout: {'line-join': 'round'}, paint: {'line-color': cssVar('--late'), 'line-width': widthExpr(1.8), 'line-dasharray': [3, 1.8]}});
      });
    return railAdded.current;
  }
  const layerKey = JSON.stringify(props.layers ?? null) + (props.approx ?? '');
  useEffect(() => {
    const map = mapRef.current;
    // the low tier keeps its maps as light as before: no neighbouring works (their data is a few hundred KB)
    const L = props.neighbours && (props.tier ?? currentTier()) === 'low' && props.layers ? {...props.layers, metro: false, rail: false, fast: false, state: false} : props.layers;
    if (!map || !isReady || !L) return;
    const vis = (ids: string[], on: boolean) => ids.forEach((id) => map.getLayer(id) && map.setLayoutProperty(id, 'visibility', on ? 'visible' : 'none'));
    // roads and expressways share the status layers: a filter clause keeps the ones that are on; both off hides them
    applyHwFilter(map);
    vis(HIGHWAY_LAYERS, roadsOn(L) || xwOn(L) || maintOn(L));
    if (live.current.approx === 'hide') vis(DRAW_ORDER.map((i) => 'ax' + i), false);
    vis(EXTRA, olderVisible());
    let retry = 0;
    const later = () => {
      if (introState.current.running) {
        retry = window.setTimeout(later, 500);
        return;
      }
      // neighbours (project, corridor and news maps): metro lines and state roads once a city or district is in view
      const metroNow = !live.current.neighbours || map.getZoom() >= NEIGHBOUR_NEAR || !!metroAdded.current;
      if (L.metro && metroNow)
        ensureMetro(map)
          .then(() => {
            vis(METRO_LAYERS, !!live.current.layers?.metro);
            applyMetroCities(map);
            applyOthersFade(map);
            applyStationLabels();
          })
          .catch(() => {});
      else if (!L.metro) {
        vis(METRO_LAYERS, false);
        applyMetroCities(map);
        applyStationLabels();
      }
      if (L.rail)
        ensureRail(map)
          .then(() => {
            vis(RAIL_LAYERS, !!live.current.layers?.rail);
            applyOthersFade(map);
          })
          .catch(() => {});
      else vis(RAIL_LAYERS, false);
      if (L.state && (!live.current.neighbours || map.getZoom() >= NEIGHBOUR_NEAR || !!stateAdded.current))
        ensureState(map)
          .then(() => {
            vis(SROAD_LAYERS, !!live.current.layers?.state);
            applyOthersFade(map);
            props.onLayerState?.('state', 'ready');
          })
          .catch(() => props.onLayerState?.('state', 'failed'));
      else if (!L.state) vis(SROAD_LAYERS, false);
      if (L.fast)
        ensureFast(map)
          .then(() => {
            vis(FAST_LAYERS, !!live.current.layers?.fast);
            applyOthersFade(map);
            applyStationLabels();
          })
          .catch(() => {});
      else {
        vis(FAST_LAYERS, false);
        applyStationLabels();
      }
    };
    later();
    return () => clearTimeout(retry);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [layerKey, isReady, near]);
  useEffect(() => {
    const map = mapRef.current;
    if (!map || !isReady || !map.getSource('ov')) return;
    (map.getSource('ov') as ML.GeoJSONSource).setData(props.overlay?.lines ?? {type: 'FeatureCollection', features: []});
    (map.getSource('ov-pts') as ML.GeoJSONSource).setData(props.overlay?.points ?? {type: 'FeatureCollection', features: []});
    applyStationLabels();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [props.overlay, isReady]);

  // ---------------------------------------------------------------- the tapped feature + its card
  // the highlight: the tapped feature's whole geometry, looked up in the data the map already holds
  const pickKey = props.picked ? props.picked.kind + ':' + props.picked.id : '';
  useEffect(() => {
    const map = mapRef.current;
    if (!map || !isReady || !map.getSource('picked')) return;
    const pk = props.picked;
    const fc = (feats: GeoJSON.Feature[]): GeoJSON.FeatureCollection => ({type: 'FeatureCollection', features: feats});
    let feats: GeoJSON.Feature[] = [];
    if (pk) {
      const D = layerData.current;
      const pool =
        pk.kind === 'highway' ? linesRef.current : pk.kind === 'overlay' ? live.current.overlay?.lines : pk.kind === 'metro' ? {type: 'FeatureCollection' as const, features: [...(D.metro?.features ?? []), ...(D.fast?.features ?? [])]} : pk.kind === 'rail' || pk.kind === 'fast' ? {type: 'FeatureCollection' as const, features: [...(D.rail?.features ?? []), ...(D.fast?.features ?? [])]} : pk.kind === 'state' ? D.state ?? null : null;
      if (pk.kind === 'station') feats = [{type: 'Feature', properties: {}, geometry: {type: 'Point', coordinates: pk.at}}];
      else feats = (pool?.features ?? []).filter((f) => f.properties?.id === pk.id).map((f) => ({type: 'Feature', properties: {}, geometry: f.geometry}));
    }
    (map.getSource('picked') as ML.GeoJSONSource).setData(fc(feats));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [pickKey, isReady]);
  // the card sits next to the tapped point and stays inside the map: right of it, else left; on narrow maps full
  // width, above or below it. A pointer joins the two. It follows the map while it pans.
  placePopRef.current = () => {
    const map = mapRef.current;
    const el = popRef.current;
    const at = live.current.picked?.at;
    if (!map || !el || !at) return;
    const box = map.getContainer();
    // a full-bleed map: the card keeps to the part of the box the sheet and the bar leave in view
    const st = live.current.stage;
    const L = st?.left ?? 0, T = st?.top ?? 0;
    const W = box.clientWidth - L - (st?.right ?? 0), H = box.clientHeight - T - (st?.bottom ?? 0);
    const q = map.project(at as [number, number]);
    const p = {x: q.x - L, y: q.y - T};
    const w = el.offsetWidth, h = el.offsetHeight;
    const m = 8, gap = 16;
    let x: number, y: number, side: string, arrow: number;
    if (W < 560) {
      x = m;
      const below = p.y < H / 2;
      y = below ? p.y + gap : p.y - gap - h;
      y = Math.max(m, Math.min(H - h - m, y));
      side = below ? 'top' : 'bottom';
      arrow = Math.max(18, Math.min(w - 18, p.x - x));
    } else {
      x = p.x + gap;
      side = 'left';
      if (x + w > W - m) {
        x = p.x - gap - w;
        side = 'right';
      }
      x = Math.max(m, Math.min(W - w - m, x));
      y = Math.max(m, Math.min(H - h - m, p.y - Math.min(h / 2, 56)));
      arrow = Math.max(16, Math.min(h - 16, p.y - y));
    }
    const inView = p.x >= 0 && p.y >= 0 && p.x <= W && p.y <= H;
    el.style.transform = `translate(${Math.round(x + L)}px, ${Math.round(y + T)}px)`;
    el.dataset.side = inView ? side : 'none';
    el.style.setProperty('--arrow', Math.round(arrow) + 'px');
  };
  const popOpen = !!props.popup && !!props.picked;
  useLayoutEffect(() => {
    if (popOpen) placePopRef.current();
  });
  useEffect(() => {
    if (!popOpen) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') live.current.onClosePopup?.();
    };
    window.addEventListener('keydown', onKey);
    // the card's size can change once its content loads
    const ro = popRef.current ? new ResizeObserver(() => placePopRef.current()) : null;
    if (ro && popRef.current) ro.observe(popRef.current);
    return () => {
      window.removeEventListener('keydown', onKey);
      ro?.disconnect();
    };
  }, [popOpen]);

  // ---------------------------------------------------------------- station names (DOM labels, like the towns)
  function applyStationLabels() {
    const labels = labelsRef.current;
    if (!labels) return;
    const mode = live.current.stationLabels ?? null;
    const L = live.current.layers;
    const ov = live.current.overlay?.points?.features?.length ? live.current.overlay.points : null;
    // home: the stations of the layers that are on (metro, fast trains), unless a highway status has faded them
    const feats: GeoJSON.Feature[] = ov
      ? ov.features
      : othersFaded()
        ? []
        : [...((L?.fast && layerData.current.fastStn?.features) || []).map((f) => ({...f, properties: {...f.properties, fast: 1}})), ...((L?.metro && layerData.current.metroStn?.features) || [])];
    // a page's own lines (overlay): station names look for a spot clear of them
    const ovLines = ov ? live.current.overlay?.lines?.features ?? [] : [];
    labels.setLines(ovLines.length ? ovLines.flatMap((f) => (f.geometry.type === 'LineString' ? [f.geometry.coordinates] : f.geometry.type === 'MultiLineString' ? f.geometry.coordinates : [])) : null);
    if (!mode || !feats.length) {
      labels.setItems('station', []);
      labels.update(true);
      return;
    }
    // names sit beside the line: interchanges, end stations and fast-train stations from the city view, every
    // station from 10.5 (metro pages and the home map alike; the home map names the key ones one step later)
    const minZoom = 10.5;
    const keyZoom = mode === 'always' ? KEY_STATION_ZOOM : KEY_STATION_ZOOM + 1;
    const items: LabelItem[] = [];
    const seen = new Set<string>();
    feats.forEach((f, i) => {
      if (f.geometry.type !== 'Point') return;
      const pr = (f.properties ?? {}) as Record<string, string | number>;
      const n = String(pr.n ?? '');
      const [x, y] = f.geometry.coordinates;
      const k = n + '|' + x.toFixed(3) + '|' + y.toFixed(3);
      if (!n || seen.has(k)) return;
      seen.add(k);
      // interchanges first (they matter most), then end stations, then open stations
      const lines = String(pr.ln ?? '').split('|').filter(Boolean).length;
      // a mapped line's interchanges (x) count as key stations; its ramps and depots (mk) are named last, closer in
      const xc = Number(pr.x ?? 0) === 1;
      // a package close-up's two ends ("DC-09 starts: Kishangarh"): named before everything else, at every zoom
      const end = pr.mk === 'end';
      const mk = !!pr.mk && !end;
      const key = end || (!mk && (Number(pr.fast ?? 0) === 1 || lines > 1 || xc || Number(pr.t ?? 0) === 1));
      // OSM names some stations once per line ("Rajouri Garden (Pink Line)"): the dot already says which line
      const text = mk || end ? n : stationLabel(n);
      items.push({id: 'st:' + i, kind: 'station', text, big: Number(pr.m ?? 0) === 1 && !mk && !end, lon: x, lat: y, minZoom: end ? 0 : mk ? 12.5 : key ? keyZoom : minZoom, cls: 5, key, order: end ? -10 + i : mk ? 6000 + i : (lines > 1 || xc ? 0 : Number(pr.t ?? 0) === 1 ? 500 : 1000) + (Number(pr.o ?? 1) === 1 ? 0 : 2000) + i});
    });
    labels.setItems('station', items);
    labels.update(true);
  }
  useEffect(() => {
    const map = mapRef.current;
    if (map && isReady && map.getLayer('ov-hl')) map.setFilter('ov-hl', ['==', ['get', 'id'], props.overlayHover ?? '']);
  }, [props.overlayHover, isReady]);

  // ---------------------------------------------------------------- labels: state names + cities and towns
  const stateFilterRef = useRef<((name: string | null) => ML.FilterSpecification) | null>(null);
  const placeBase = useRef<LabelItem[]>([]);
  /** the towns, and a mapped line's locality names (street context) after them: towns win a clash */
  function withContext(base: LabelItem[]): LabelItem[] {
    const ctx = live.current.contextPlaces ?? [];
    if (!ctx.length) return base;
    const n = base.length;
    return [...base, ...ctx.map((c, i) => ({id: 'cx:' + i, kind: 'place' as const, text: c.name, sub: c.sub, lon: c.lon, lat: c.lat, minZoom: c.minZoom ?? 11 + 0.75 * c.rank, cls: c.cls ?? 4, dotR: c.dotR, icon: c.icon, order: n + i}))];
  }
  useEffect(() => {
    const labels = labelsRef.current;
    if (!labels || !placeBase.current.length) return;
    labels.setItems('place', withContext(placeBase.current));
    labels.update(true);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [props.contextPlaces]);
  function loadLabelData(labels: LabelLayer) {
    fetch(asset('geo/states.json'))
      .then((r) => (r.ok ? r.json() : []))
      .then((rows: StateLabel[]) => {
        if (!Array.isArray(rows) || labelsRef.current !== labels) return;
        const items: LabelItem[] = rows
          .map((l) => ({l, area: (l.bbox[2] - l.bbox[0]) * (l.bbox[3] - l.bbox[1])}))
          .sort((a, b) => b.area - a.area)
          .map(({l, area}, i) => ({id: 's:' + l.name, kind: 'state', text: l.name, local: t.locale !== 'en' && t.place(l.name) !== l.name ? {[t.locale]: t.place(l.name)} : undefined, lon: l.label[0], lat: l.label[1], minZoom: 0, cls: -1, area, order: i}));
        labels.setItems('state', items);
        labels.update(true);
      })
      .catch(() => {});
    // the page's language (or the ?labels= preview): its names of the places, loaded with them
    const lq = new URLSearchParams(location.search).get('labels');
    const lab = lq && ['hi', 'bn', 'mr', 'te', 'ta', 'gu'].includes(lq) ? lq : t.locale;
    loadPlaces()
      .then((pl) => loadPlaceNames(lab, pl.count).then((own) => [pl, own] as const))
      .then(([pl, own]) => {
        if (labelsRef.current !== labels) return;
        const items: LabelItem[] = [];
        for (let i = 0; i < pl.count; i++) {
          const local: Record<string, string> = {};
          for (const l in pl.local) {
            const n = pl.local[l].get(i);
            if (n) local[l] = n;
          }
          const mine = own?.get(i);
          if (mine) local[lab] = mine;
          items.push({id: 'p:' + i, kind: 'place', text: pl.name[i], local, lon: pl.lon[i], lat: pl.lat[i], minZoom: pl.minZoom[i], cls: pl.cls[i], order: i});
        }
        placeBase.current = items;
        geoIdx.current = geoIndex(items);
        labels.setItems('place', withContext(items));
        applyRoute(labels);
        labels.update(true);
      })
      .catch(() => {});
  }
  // project page: towns along the route win and show a zoom step earlier; labels keep off the route when they can
  function applyRoute(labels: LabelLayer) {
    const g = live.current.selected?.geometry;
    const parts = !g ? null : g.type === 'LineString' ? [g.coordinates] : g.type === 'MultiLineString' ? g.coordinates : null;
    labels.setRoute(parts);
    if (!parts) return labels.setBoost([]);
    loadPlaces()
      .then((pl) => {
        let [w, s, e, n] = [180, 90, -180, -90];
        for (const l of parts) for (const [x, y] of l) (w = Math.min(w, x)), (s = Math.min(s, y)), (e = Math.max(e, x)), (n = Math.max(n, y));
        const m = NEAR_ROUTE_KM / 100;
        const near: string[] = [];
        const towns: [number, number][] = [];
        for (let i = 0; i < pl.count; i++) {
          const x = pl.lon[i], y = pl.lat[i];
          if (x < w - m || x > e + m || y < s - m || y > n + m) continue;
          let d = Infinity;
          for (const l of parts) for (let k = 1; k < l.length && d > NEAR_ROUTE_KM; k++) d = Math.min(d, segKm(x, y, l[k - 1][0], l[k - 1][1], l[k][0], l[k][1]));
          if (d <= NEAR_ROUTE_KM) {
            near.push('p:' + i);
            if (pl.cls[i] <= 3 || pl.kind[i] === 2) towns.push([x, y]);
          }
        }
        labels.setBoost(near);
        routeTowns.current = towns;
        labels.update(true);
        // the flight may have started before the towns were known: frame them too, unless the reader has moved
        const map = mapRef.current;
        if (map && lastFit.current && towns.length && !userMoved.current) fit(map, lastFit.current);
      })
      .catch(() => {});
  }
  function applyHighlight(map: ML.Map) {
    const name = live.current.highlightState ?? null;
    if (map.getLayer('states-hl') && stateFilterRef.current) map.setFilter('states-hl', stateFilterRef.current(name));
    const labels = labelsRef.current;
    if (!labels) return;
    labels.setEmphasis(name ? 's:' + name : null);
    labels.setPinned(live.current.pinLabel ?? null);
    labels.update(true);
  }
  useEffect(() => {
    const map = mapRef.current;
    if (map && ready.current) applyHighlight(map);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [props.highlightState, props.pinLabel]);
  useEffect(() => {
    // the control stack renders after the map is ready: labels must keep clear of it
    if (isReady) labelsRef.current?.update(true);
  }, [isReady]);

  // ---------------------------------------------------------------- zoom controls
  function syncZoom(map: ML.Map) {
    setZoom({z: map.getZoom(), min: floorZoom(map), max: map.getMaxZoom()});
  }
  const zoomBy = (d: 1 | -1) => {
    const map = mapRef.current;
    if (!map) return;
    const opts = {duration: live.current.reduced ? 0 : 300, essential: true};
    if (d > 0) map.zoomIn(opts);
    else map.zoomOut(opts);
  };
  const atMax = zoom.z >= zoom.max - 0.01;
  const atMin = zoom.z <= zoom.min + 0.01;

  return (
    <div className="map-wrap" role="region" aria-label={props.ariaLabel} data-zoom={isReady ? zoom.z.toFixed(2) : undefined} data-tier={props.tier} style={props.vtName ? {viewTransitionName: props.vtName} : undefined}>
      <div ref={box} style={{position: 'absolute', inset: 0}} />
      <div ref={labelBox} className="map-labels" aria-hidden="true" />
      <div ref={tipRef} className="map-tip" aria-hidden="true" hidden />
      {popOpen ? (
        <div ref={popRef} className="map-pop" role="dialog" aria-label={t('map.card_label')} data-side="none">
          {props.popup}
        </div>
      ) : null}
      {isReady ? (
        <div className="map-tools">
          <div className="map-zoom" role="group" aria-label={t('map.zoom_group')}>
            <button type="button" className="map-tool" onClick={() => !atMax && zoomBy(1)} aria-label={t('map.zoom_in')} title={t('map.zoom_in')} aria-disabled={atMax || undefined}>
              <Plus />
            </button>
            <button type="button" className="map-tool" onClick={() => !atMin && zoomBy(-1)} aria-label={t('map.zoom_out')} title={t('map.zoom_out')} aria-disabled={atMin || undefined}>
              <Minus />
            </button>
          </div>
          {props.tools}
        </div>
      ) : null}
    </div>
  );
}
