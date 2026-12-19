'use client';
// The map on metro city, metro line and rail project pages, on the living map's shell (components/shell): the shell's
// one map, framed on this page's lines, with the transit effect layers (./fx.ts) over it.
//
// Arrival: from another page's map the camera flies straight here (the shell hands the camera over); a direct visit
// shows India for a moment and then eases into the city or the route (mid and high tiers; low tier and reduced motion
// jump). Then the lines sweep in, stations pop, a rail project's open share fills, and on mid / high tiers small dots
// run along the open stretches (illustrative, capped at 30 fps, paused when idle) while stretches being built pulse.
// A fast-train page rides the line once. Hovering a list row lights its line; tapping a line opens its card.
//
// Phones: the key folds into one Key button (its list opens under it, with the trains' note), the trains keep only
// their pause / play button on the map, and the credits stay behind the (i) button, so the band is all map. Any width:
// a full-screen button beside the zoom (./full-screen.ts, ?map=full in the URL; Close, Esc or Back end it).
import {useEffect, useId, useMemo, useRef, useState} from 'react';
import {MapSlot, useMapIntent} from '../shell/map-shell';
import {useT} from '../i18n-client';
import {useMapPick, type LegendItem, type OverlayCard} from '../project/overlay-map';
import type {MapApi, Overlay} from '../map/india-map';
import {Close, Fit, FullScreen, FullScreenExit, India, KeyList} from '../icons';
import {previousCamera} from '@/lib/camera';
import {currentTier, type Tier} from '@/lib/tier';
import {prefersReduced} from '@/lib/motion';
import type {TransitData} from '@/lib/transit';
import type {MappedPackage} from '@/lib/model-extra';
import {asset} from '@/lib/paths';
import {TransitScene} from './fx';
import {useMapFull} from './full-screen';
import './transit.css';

type BBox = [number, number, number, number];

let hoverBus: ((id: string | null) => void) | null = null;
/** List rows call this to light their line on the map (hover or keyboard focus). */
export function transitHover(id: string | null) {
  hoverBus?.(id);
}

const PlayIcon = () => (
  <svg viewBox="0 0 24 24" width="18" height="18" aria-hidden="true">
    <path d="M8 5.5v13l10.5-6.5L8 5.5Z" fill="currentColor" />
  </svg>
);
const PauseIcon = () => (
  <svg viewBox="0 0 24 24" width="18" height="18" aria-hidden="true">
    <path d="M7.5 5.5h3v13h-3zM13.5 5.5h3v13h-3z" fill="currentColor" />
  </svg>
);
/** the railway symbol: a rail with ties (the fast-train "ride the line" control) */
export const RideIcon = () => (
  <svg viewBox="0 0 24 24" width="22" height="22" fill="none" stroke="currentColor" strokeWidth="1.75" strokeLinecap="round" aria-hidden="true">
    <path d="M4 18 20 6" />
    <path d="m6.2 13.4 2.6 3.4M9.4 11l2.6 3.4M12.6 8.6l2.6 3.4M15.8 6.2l2.6 3.4" />
  </svg>
);

/** The overlay the map keeps for taps, hover and station names: this page's lines (their strokes are drawn by fx). */
function overlayOf(d: TransitData, attribution: string): Overlay {
  const by = new Map<string, {parts: number[][][]; a: number; tip: string; d: number}>();
  for (const l of d.lines) {
    const x = by.get(l.id) ?? {parts: [], a: l.k === 'approx' ? 1 : 0, tip: l.tip, d: l.k === 'open' ? 0 : 1};
    x.parts.push(...l.parts);
    if (l.k === 'open') x.d = 0;
    by.set(l.id, x);
  }
  return {
    colour: 'own',
    lines: {
      type: 'FeatureCollection',
      features: [...by].map(([id, x]) => ({type: 'Feature', properties: {id, c: 'rgba(0,0,0,0)', a: x.a, d: x.d, tip: x.tip}, geometry: {type: 'MultiLineString', coordinates: x.parts}})),
    },
    points: d.points,
    attribution,
  };
}

export type TransitMapProps = {
  data: TransitData | null;
  bbox: BBox | null;
  name: string;
  legend: LegendItem[];
  cards?: Record<string, OverlayCard>;
  stations?: boolean;
  /** national highways dimmed under the page's lines (rail pages); metro pages leave them off */
  highways?: boolean;
  /** fast-train pages: ride the line once after it draws in, and a control to ride it again */
  run?: boolean;
  /** a line under the map (the rail fill's figure and its source) */
  caption?: React.ReactNode;
  /** over the map: why nothing is drawn */
  banner?: string | null;
  /** extra room (px) kept clear at the foot when framing the lines, for a caption over the map's foot */
  footRoom?: number;
  /** a line mapped station by station: the streets and locality names around it (data path of the export) */
  context?: string | null;
  /** its contract packages: a close-up of each (in the URL as ?pkg=<code>), its ends named on the map */
  packages?: MappedPackage[];
  /** the line's own colour (the package close-up's highlight) */
  colour?: string | null;
};

type LL2 = [number, number];
/** the street context of a mapped line (corridor_mapped.context); style v2 adds the street map's other layers */
type Ctx = {
  roads: [number, string, LL2[]][];
  places: [string, number, number, number][];
  roads_minor?: [number, string, LL2[]][];
  areas?: [string, LL2[][]][];
  waterways?: [string, LL2[]][];
  /** category, name, local name, lon, lat, weight */
  landmarks?: [string, string, string, number, number, number][];
  local_names?: {places?: Record<string, string>; roads?: Record<string, string>};
  /** the running metro lines around it, each in its colour, and their stations */
  metro?: {lines: [string, string, LL2[]][]; stations: [string, number, number][]};
};
type CtxPlace = {name: string; rank: number; lon: number; lat: number; cls?: number; sub?: string; minZoom?: number; dotR?: number; icon?: string};
const CTX_LAYERS = ['w2t-ctx-green', 'w2t-ctx-water', 'w2t-ctx-river', 'w2t-ctx-minor-case', 'w2t-ctx-minor', 'w2t-ctx-case', 'w2t-ctx-road', 'w2t-ctx-metro-case', 'w2t-ctx-metro', 'w2t-ctx-metro-stn'];
const CTX_SRC = ['w2t-ctx', 'w2t-ctx-area', 'w2t-ctx-river', 'w2t-ctx-minor', 'w2t-ctx-metro', 'w2t-ctx-metro-stn'];
/** landmarks, most important first (their icons: globals.css .ml.lm-<category>, shown with their names) */
const LM_RANK: Record<string, number> = {hospital: 0, sight: 1, rail: 1, airport: 1, education: 2, worship: 3, mall: 3, bus: 4};
const isDark = () => document.documentElement.dataset.theme === 'dark' || (!document.documentElement.dataset.theme && matchMedia('(prefers-color-scheme: dark)').matches);
/** street-map colours (light, dark): parks and forests green, water blue, trunk roads orange, main roads yellow */
const V2 = {
  green: ['#cfe5bf', '#22382a'],
  water: ['#a9d4ea', '#1c3447'],
  trunk: ['#f2a541', '#8a6430'],
  primary: ['#fbd36b', '#7a6a38'],
  road: ['#ffffff', '#4a4d4a'],
  roadCase: ['#c6bea9', '#2a2c2a'],
};
const v2 = (k: keyof typeof V2) => V2[k][isDark() ? 1 : 0];
const PKG_LAYERS = ['w2t-pkg-glow'];
const cssVar = (n: string) => getComputedStyle(document.documentElement).getPropertyValue(n).trim() || '#888';

type GMap = NonNullable<ReturnType<NonNullable<MapApi['map']>>>;
const fc = (features: GeoJSON.Feature[]): GeoJSON.FeatureCollection => ({type: 'FeatureCollection', features});
const lineF = (coords: LL2[], properties: Record<string, unknown> = {}): GeoJSON.Feature => ({type: 'Feature', properties, geometry: {type: 'LineString', coordinates: coords}});

/** the streets under a mapped line, under every line. Style v2 (the context has `areas`): a street map's worth of
 *  OpenStreetMap: parks and water, trunk roads orange and main roads yellow, streets white near the line, the running
 *  metro lines in their colours with their stations, and landmarks with our own icons. Before: the major roads only,
 *  light lines with a soft edge. */
function addContext(map: GMap, ctx: Ctx) {
  if (!map || map.getSource('w2t-ctx')) return;
  const rich = !!ctx.areas;
  const feats: GeoJSON.Feature[] = ctx.roads.map(([cls, name, coords]) => lineF(coords, {cls, name}));
  map.addSource('w2t-ctx', {type: 'geojson', data: fc(feats)});
  const before = ['w2t-casing', 'ov-casing', 'hover-casing'].find((id) => map.getLayer(id));
  // widths by class (0 trunk ... 3 tertiary) and zoom; the casing a little wider than the road
  const w = (k: number) => ['interpolate', ['linear'], ['zoom'], 10, ['match', ['get', 'cls'], 0, 1.6 * k, 1, 1.2 * k, 2, 0.8 * k, 0.4 * k], 13, ['match', ['get', 'cls'], 0, 5 * k, 1, 4 * k, 2, 3 * k, 1.8 * k], 15, ['match', ['get', 'cls'], 0, 11 * k, 1, 9 * k, 2, 7 * k, 5 * k]];
  if (rich) {
    map.addSource('w2t-ctx-area', {type: 'geojson', data: fc((ctx.areas ?? []).map(([kind, rings]) => ({type: 'Feature', properties: {kind}, geometry: {type: 'Polygon', coordinates: rings}})))});
    map.addSource('w2t-ctx-river', {type: 'geojson', data: fc((ctx.waterways ?? []).map(([name, coords]) => lineF(coords, {name})))});
    map.addSource('w2t-ctx-minor', {type: 'geojson', data: fc((ctx.roads_minor ?? []).map(([, name, coords]) => lineF(coords, {name})))});
    map.addLayer({id: 'w2t-ctx-green', type: 'fill', source: 'w2t-ctx-area', filter: ['==', ['get', 'kind'], 'green'], paint: {'fill-color': v2('green'), 'fill-opacity': ['interpolate', ['linear'], ['zoom'], 10, 0.55, 13, 0.9]}} as never, before);
    map.addLayer({id: 'w2t-ctx-water', type: 'fill', source: 'w2t-ctx-area', filter: ['==', ['get', 'kind'], 'water'], paint: {'fill-color': v2('water'), 'fill-opacity': 0.95}} as never, before);
    map.addLayer({id: 'w2t-ctx-river', type: 'line', source: 'w2t-ctx-river', layout: {'line-cap': 'round', 'line-join': 'round'}, paint: {'line-color': v2('water'), 'line-width': ['interpolate', ['linear'], ['zoom'], 10, 1.2, 14, 3.5]}} as never, before);
    // streets near the line, from the close-up zooms
    map.addLayer({id: 'w2t-ctx-minor-case', type: 'line', source: 'w2t-ctx-minor', minzoom: 11.8, layout: {'line-cap': 'round', 'line-join': 'round'}, paint: {'line-color': v2('roadCase'), 'line-width': ['interpolate', ['linear'], ['zoom'], 11.8, 1.1, 13, 2.2, 15, 5]}} as never, before);
    map.addLayer({id: 'w2t-ctx-minor', type: 'line', source: 'w2t-ctx-minor', minzoom: 11.8, layout: {'line-cap': 'round', 'line-join': 'round'}, paint: {'line-color': v2('road'), 'line-width': ['interpolate', ['linear'], ['zoom'], 11.8, 0.5, 13, 1.2, 15, 3.6]}} as never, before);
    const road = ['match', ['get', 'cls'], 0, v2('trunk'), 1, v2('primary'), v2('road')];
    map.addLayer({id: 'w2t-ctx-case', type: 'line', source: 'w2t-ctx', layout: {'line-cap': 'round', 'line-join': 'round'}, paint: {'line-color': v2('roadCase'), 'line-width': w(1.3) as never}} as never, before);
    map.addLayer({id: 'w2t-ctx-road', type: 'line', source: 'w2t-ctx', layout: {'line-cap': 'round', 'line-join': 'round'}, paint: {'line-color': road as never, 'line-width': w(1) as never}} as never, before);
    // the running metro lines around, in their colours, with their stations
    const m = ctx.metro;
    if (m?.lines.length) {
      map.addSource('w2t-ctx-metro', {type: 'geojson', data: fc(m.lines.map(([c, name, coords]) => lineF(coords, {c, name})))});
      map.addLayer({id: 'w2t-ctx-metro-case', type: 'line', source: 'w2t-ctx-metro', layout: {'line-cap': 'round', 'line-join': 'round'}, paint: {'line-color': '#ffffff', 'line-width': ['interpolate', ['linear'], ['zoom'], 10, 3, 14, 8]}} as never, before);
      map.addLayer({id: 'w2t-ctx-metro', type: 'line', source: 'w2t-ctx-metro', layout: {'line-cap': 'round', 'line-join': 'round'}, paint: {'line-color': ['get', 'c'], 'line-width': ['interpolate', ['linear'], ['zoom'], 10, 1.6, 14, 5]}} as never, before);
    }
    if (m?.stations.length) {
      map.addSource('w2t-ctx-metro-stn', {type: 'geojson', data: fc(m.stations.map(([n, x, y]) => ({type: 'Feature', properties: {n}, geometry: {type: 'Point', coordinates: [x, y]}})))});
      map.addLayer({id: 'w2t-ctx-metro-stn', type: 'circle', source: 'w2t-ctx-metro-stn', minzoom: 11, paint: {'circle-radius': ['interpolate', ['linear'], ['zoom'], 11, 2.6, 14, 5.5], 'circle-color': '#ffffff', 'circle-stroke-color': '#3b3f45', 'circle-stroke-width': ['interpolate', ['linear'], ['zoom'], 11, 1.2, 14, 2.2]}} as never, before);
    }
    return;
  }
  map.addLayer({id: 'w2t-ctx-case', type: 'line', source: 'w2t-ctx', layout: {'line-cap': 'round', 'line-join': 'round'}, paint: {'line-color': cssVar('--map-relief-shadow'), 'line-width': w(1.35) as never, 'line-opacity': ['interpolate', ['linear'], ['zoom'], 10, 0.35, 13, 0.75]}} as never, before);
  map.addLayer({id: 'w2t-ctx-road', type: 'line', source: 'w2t-ctx', layout: {'line-cap': 'round', 'line-join': 'round'}, paint: {'line-color': cssVar('--map-relief-highlight'), 'line-width': w(1) as never, 'line-opacity': ['interpolate', ['linear'], ['zoom'], 10, 0.55, 13, 1]}} as never, before);
}
/** a theme change: the street map's colours for the other theme */
function recolorContext(map: GMap) {
  if (!map.getLayer('w2t-ctx-green')) return;
  map.setPaintProperty('w2t-ctx-green', 'fill-color', v2('green'));
  map.setPaintProperty('w2t-ctx-water', 'fill-color', v2('water'));
  map.setPaintProperty('w2t-ctx-river', 'line-color', v2('water'));
  for (const id of ['w2t-ctx-minor-case', 'w2t-ctx-case']) map.setPaintProperty(id, 'line-color', v2('roadCase'));
  map.setPaintProperty('w2t-ctx-minor', 'line-color', v2('road'));
  map.setPaintProperty('w2t-ctx-road', 'line-color', ['match', ['get', 'cls'], 0, v2('trunk'), 1, v2('primary'), v2('road')]);
}

/** a name as compared for repeats: "Chhattarpur" = "Chhatarpur" = "Chattarpur" */
const nameKey = (s: string) => s.toLowerCase().replace(/[^a-z]/g, '').replace(/h/g, '').replace(/(.)\1+/g, '$1');

/** locality names, and each long named major road once (at its middle), for the map's own label layer: a name the
 *  line's stations already carry, or one spelt twice, is named once */
function contextPlaces(ctx: Ctx, stationNames: string[]): CtxPlace[] {
  const seen = new Set(stationNames.map(nameKey));
  const out: CtxPlace[] = [];
  const rich = !!ctx.areas;
  const local = ctx.local_names?.places ?? {};
  for (const [name, rank, lon, lat] of ctx.places) {
    const k = nameKey(name);
    if (!k || seen.has(k) || /^(sector|pocket|block|phase)\b|^[a-z]{1,2}[- ]?\d+[a-z]?$/i.test(name)) continue;
    seen.add(k);
    // style v2: locality names in capitals, the local-language name under them
    out.push(rich ? {name, rank, lon, lat, cls: 7, sub: local[name] || undefined} : {name, rank, lon, lat});
  }
  if (rich) {
    // the running metro lines' stations, then landmarks (the map draws their icons), most important first
    for (const [name, lon, lat] of ctx.metro?.stations ?? []) {
      const k = nameKey(name);
      if (!k || seen.has(k)) continue;
      seen.add(k);
      out.push({name, rank: 1, lon, lat, cls: 6, minZoom: 11.5, dotR: 5});
    }
    const lms = [...(ctx.landmarks ?? [])].sort((a, b) => (LM_RANK[a[0]] ?? 5) - (LM_RANK[b[0]] ?? 5) || b[5] - a[5]);
    for (const [cat, name, loc, lon, lat] of lms) {
      const k = nameKey(name);
      if (!k || seen.has(cat + k)) continue;
      seen.add(cat + k);
      out.push({name, rank: 3, lon, lat, cls: 6, sub: loc && loc !== name ? loc : undefined, minZoom: 12.2, dotR: 9, icon: cat});
    }
  }
  const best = new Map<string, {len: number; at: [number, number]}>();
  for (const [cls, name, coords] of ctx.roads) {
    if (cls > 1 || !name || coords.length < 2) continue;
    let len = 0;
    for (let i = 1; i < coords.length; i++) len += Math.hypot(coords[i][0] - coords[i - 1][0], coords[i][1] - coords[i - 1][1]);
    const mid = coords[Math.floor(coords.length / 2)];
    if (len > (best.get(name)?.len ?? 0)) best.set(name, {len, at: mid});
  }
  for (const [name, b] of best) if (b.len > 0.006) out.push(rich ? {name, rank: 2, lon: b.at[0], lat: b.at[1], cls: 8} : {name, rank: 2, lon: b.at[0], lat: b.at[1]});
  return out;
}

/** the package of the URL (?pkg=dc-09), when the line has it */
function urlPackage(pkgs: MappedPackage[] | undefined): string | null {
  if (!pkgs?.length || typeof location === 'undefined') return null;
  const q = new URLSearchParams(location.search).get('pkg');
  return q ? pkgs.find((k) => k.code.toLowerCase() === q.toLowerCase())?.code ?? null : null;
}

export function TransitMap({data, bbox, name, legend, cards, stations, highways = false, run, caption, banner, footRoom = 0, context, packages, colour}: TransitMapProps) {
  const t = useT();
  const [api, setApi] = useState<MapApi | null>(null);
  const [failed, setFailed] = useState(false);
  const [ready, setReady] = useState(false);
  const [target, setTarget] = useState<BBox | null>(null);
  const [overlay, setOverlay] = useState<Overlay | null>(null);
  const [hover, setHover] = useState<string | null>(null);
  const [trains, setTrains] = useState<'running' | 'paused' | 'none'>('none');
  const [riding, setRiding] = useState(false);
  const scene = useRef<TransitScene | null>(null);
  const [ctxPlaces, setCtxPlaces] = useState<CtxPlace[] | null>(null);
  const [pkg, setPkg] = useState<string | null>(null);
  const [ends, setEnds] = useState<{x: number; y: number; text: string; side: 'l' | 'r'; v?: 'b'}[]>([]);
  const endsHost = useRef<HTMLDivElement | null>(null);
  const focus = packages?.find((k) => k.code === pkg) ?? null;
  // phones: the package card names how many stations, not each one (the map names them)
  const [wideView, setWideView] = useState(true);
  useEffect(() => {
    const mq = matchMedia('(min-width: 720px)');
    const on = () => setWideView(mq.matches);
    on();
    mq.addEventListener('change', on);
    return () => mq.removeEventListener('change', on);
  }, []);
  const env = useRef<{tier: Tier; reduced: boolean; handOver: boolean}>({tier: 'mid', reduced: false, handOver: false});
  const pick = useMapPick(t, cards);
  const {full, open: openFull, close: closeFull} = useMapFull();
  // phones: the key's list, opened from its button
  const [keyOpen, setKeyOpen] = useState(false);
  const keyId = useId();
  const keyRef = useRef<HTMLDivElement | null>(null);
  const fsBtn = useRef<HTMLButtonElement | null>(null);
  // the reader moved the camera since the lines were last framed: going full screen and back then keeps their view
  const moved = useRef(false);

  // how the camera arrives: straight here after another page's map, a jump on the low tier or under reduced motion,
  // else India first and an ease into the lines once the map is up
  useEffect(() => {
    const prev = previousCamera();
    env.current = {tier: currentTier(), reduced: prefersReduced(), handOver: !!prev && !prev.samePage};
    const {tier, reduced, handOver} = env.current;
    if (bbox && (handOver || reduced || tier === 'low')) setTarget(bbox);
    hoverBus = setHover;
    return () => {
      hoverBus = null;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  /** frame the lines closely (the shell's own fit stops at zoom 9.6, too far out for a short metro line); with a
   *  package chosen, that package */
  const frameLines = (how: 'ease' | 'jump', only: MappedPackage | null = focus) => {
    const map = api?.map?.();
    const box = only?.bbox ?? bbox;
    if (!map || !box) return;
    const wide = map.getContainer().clientWidth >= 700;
    moved.current = false;
    // phones: room at the sides for the end stations' names (the map is in view from the start on the shell's band);
    // full screen: room for the close and key buttons at the top and the credits at the foot
    const extra = full ? 24 : 0;
    const pad = wide ? {top: 64 + extra, bottom: 64 + footRoom + extra, left: 72, right: 84} : {top: 52 + extra, bottom: 56 + footRoom * 1.4 + extra, left: 64, right: 96};
    const cam = map.cameraForBounds(
      [
        [box[0], box[1]],
        [box[2], box[3]],
      ],
      {padding: only ? (wide ? {top: pad.top + 40, bottom: pad.bottom + 40, left: pad.left + 70, right: pad.right + 70} : {top: 140, bottom: 48 + footRoom, left: 40, right: 72}) : pad, maxZoom: only ? 14.5 : 12},
    );
    if (!cam?.center) return;
    const high = env.current.tier === 'high';
    const dest = {center: cam.center, zoom: cam.zoom ?? map.getZoom(), bearing: 0, pitch: high ? 30 : 0};
    if (how === 'jump' || env.current.reduced) map.jumpTo(dest);
    else map.easeTo({...dest, duration: 800, essential: true});
  };

  // the scene: once the map is up and the page's lines are known
  useEffect(() => {
    const map = api?.map?.();
    if (!map || !data) return;
    const el = map.getContainer();
    const {tier, reduced} = env.current;
    // the credits fold behind the (i) button, as on the living map (they are in the page footer too), so the foot of
    // the map keeps room for the trains' control and the rail fill's caption
    el.querySelector('.maplibregl-ctrl-attrib')?.classList.remove('maplibregl-compact-show');
    let cancelled = false;
    // eslint-disable-next-line prefer-const
    let sc: TransitScene;
    const afterDraw = () => {
      if (cancelled) return;
      sc.startAmbient();
      if (run && !reduced && tier !== 'low') {
        setRiding(true);
        sc.run(() => {
          if (cancelled) return;
          setRiding(false);
          frameLines('ease');
        });
      }
    };
    sc = new TransitScene(map, data, {tier, reduced, el, trains: true, attribution: t('map.osm_credit'), onTrains: setTrains, onDrawn: afterDraw});
    scene.current = sc;
    setOverlay(overlayOf(data, t('map.osm_credit')));
    const go = () => {
      if (!cancelled) sc.play();
    };
    // draw in as the camera settles on the lines (or at once when it is already there)
    let timer = 0;
    if (!bbox || reduced || tier === 'low') {
      frameLines('jump');
      go();
    } else {
      const startFly = () => {
        setTarget(bbox);
        const onEnd = () => {
          clearTimeout(timer);
          // the shell's flight stops a little wide of a short line: settle in while the lines draw
          frameLines('ease');
          go();
        };
        map.once('moveend', onEnd);
        timer = window.setTimeout(() => {
          map.off('moveend', onEnd);
          go();
        }, 2600);
      };
      if (env.current.handOver) startFly();
      else timer = window.setTimeout(startFly, 380);
    }
    return () => {
      cancelled = true;
      clearTimeout(timer);
      sc.destroy();
      if (scene.current === sc) scene.current = null;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [api, data]);

  // the streets around a mapped line: drawn under the lines once the map is up; their names to the label layer
  useEffect(() => {
    const map = api?.map?.();
    if (!map || !context) return;
    let gone = false;
    fetch(asset('data/' + context.replace(/^\/?(data\/)?/, '')))
      .then((r) => (r.ok ? r.json() : null))
      .then((ctx: Ctx | null) => {
        if (gone || !ctx?.roads) return;
        const go = () => {
          if (gone) return;
          addContext(map, ctx);
          const names = (data?.points?.features ?? []).map((f) => String(f.properties?.n ?? ''));
          setCtxPlaces(contextPlaces(ctx, names));
        };
        if (map.isStyleLoaded()) go();
        else map.once('idle', go);
      })
      .catch(() => {});
    const onTheme = () => requestAnimationFrame(() => !gone && recolorContext(map));
    window.addEventListener('themechange', onTheme);
    return () => {
      gone = true;
      window.removeEventListener('themechange', onTheme);
      try {
        for (const id of CTX_LAYERS) if (map.getLayer(id)) map.removeLayer(id);
        for (const id of CTX_SRC) if (map.getSource(id)) map.removeSource(id);
      } catch {}
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [api, context]);

  // the package close-up: from the URL once, then from the chips (kept in the URL)
  useEffect(() => {
    const p = urlPackage(packages);
    if (p) setPkg(p);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);
  const choose = (code: string | null) => {
    setPkg(code);
    const u = new URL(location.href);
    if (code) u.searchParams.set('pkg', code.toLowerCase());
    else u.searchParams.delete('pkg');
    history.replaceState(history.state, '', u.pathname + u.search + u.hash);
    if (!code) frameLines('ease', null);
  };
  useEffect(() => {
    const map = api?.map?.();
    if (!map) return;
    const clear = () => {
      try {
        for (const id of PKG_LAYERS) if (map.getLayer(id)) map.removeLayer(id);
        if (map.getSource('w2t-pkg')) map.removeSource('w2t-pkg');
      } catch {}
    };
    clear();
    if (!focus) {
      setEnds([]);
      return;
    }
    const before = ['w2t-casing', 'ov-casing'].find((id) => map.getLayer(id));
    map.addSource('w2t-pkg', {type: 'geojson', data: {type: 'Feature', properties: {}, geometry: {type: 'MultiLineString', coordinates: focus.parts}}});
    map.addLayer({id: 'w2t-pkg-glow', type: 'line', source: 'w2t-pkg', layout: {'line-cap': 'round', 'line-join': 'round'}, paint: {'line-color': colour || cssVar('--ink'), 'line-width': ['interpolate', ['linear'], ['zoom'], 10, 9, 14, 22], 'line-opacity': 0.24}} as never, before);
    // the package's ends, named beside them; kept in place as the map moves
    const place = () => {
      const [a, b] = focus.ends;
      if (!a || !b) return;
      // the map's box may reach beyond this page's slot (the shell's full-bleed map): place the names in the slot's
      // own coordinates
      const r0 = map.getContainer().getBoundingClientRect();
      const r1 = endsHost.current?.getBoundingClientRect() ?? r0;
      const dx = r0.left - r1.left;
      const dy = r0.top - r1.top;
      const pa = map.project(a as [number, number]);
      const pb = map.project(b as [number, number]);
      const left = pa.x <= pb.x;
      // each name on the package's own side of its end (inside the view, toward the other end); when the two names
      // would cover each other (a short package, a phone), the second goes below its end
      const a1 = {x: pa.x + dx, y: pa.y + dy, text: t('metro.pkg.starts', {code: focus.code, place: focus.from ?? ''}), side: (left ? 'r' : 'l') as 'l' | 'r'};
      const b1 = {x: pb.x + dx, y: pb.y + dy, text: t('metro.pkg.ends', {code: focus.code, place: focus.to ?? ''}), side: (left ? 'l' : 'r') as 'l' | 'r'};
      const box = (e: typeof a1, below: boolean) => {
        const w = 7.4 * e.text.length + 18;
        const x0 = e.side === 'r' ? e.x + 8 : e.x - 8 - w;
        const y0 = below ? e.y + 10 : e.y - 30;
        return [x0, y0, x0 + w, y0 + 22];
      };
      const hit = (p: number[], q: number[]) => !(p[2] < q[0] || q[2] < p[0] || p[3] < q[1] || q[3] < p[1]);
      setEnds([a1, hit(box(a1, false), box(b1, false)) ? {...b1, v: 'b' as const} : b1]);
    };
    // the ends' names go to the map's own label layer (placed first, clear of the station names); the ticks stay here
    if (data) {
      const base = overlayOf(data, t('map.osm_credit'));
      const endPts: GeoJSON.Feature[] = [
        {type: 'Feature', properties: {n: t('metro.pkg.starts', {code: focus.code, place: focus.from ?? ''}), mk: 'end', c: colour ?? '', o: 0, ln: '', lid: ''}, geometry: {type: 'Point', coordinates: focus.ends[0]}},
        {type: 'Feature', properties: {n: t('metro.pkg.ends', {code: focus.code, place: focus.to ?? ''}), mk: 'end', c: colour ?? '', o: 0, ln: '', lid: ''}, geometry: {type: 'Point', coordinates: focus.ends[1]}},
      ];
      setOverlay({...base, points: {type: 'FeatureCollection', features: [...endPts, ...(base.points?.features ?? [])]}});
    }
    place();
    map.on('move', place);
    frameLines('ease', focus);
    return () => {
      map.off('move', place);
      clear();
      if (data) setOverlay(overlayOf(data, t('map.osm_credit')));
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [api, focus, colour]);

  // the reader's own moves: a drag, a pinch, the wheel, or the zoom buttons
  useEffect(() => {
    const map = api?.map?.();
    if (!map) return;
    const onStart = (e: {originalEvent?: unknown}) => {
      if (e.originalEvent) moved.current = true;
    };
    const slot = map.getContainer().closest('.map-slot');
    const onZoom = (e: Event) => {
      if ((e.target as Element | null)?.closest?.('.map-zoom')) moved.current = true;
    };
    map.on('movestart', onStart);
    slot?.addEventListener('click', onZoom);
    return () => {
      map.off('movestart', onStart);
      slot?.removeEventListener('click', onZoom);
    };
  }, [api]);

  // full screen on or off: the map takes its new size (MapLibre needs map.resize()), the lines are framed again unless
  // the reader moved the map, the credits stay folded on phones; leaving it, the URL keeps the package chosen meanwhile
  const wasFull = useRef(false);
  useEffect(() => {
    if (wasFull.current === full) return;
    wasFull.current = full;
    if (!full) {
      const u = new URL(location.href);
      const want = focus?.code.toLowerCase() ?? null;
      if (u.searchParams.get('pkg') !== want) {
        if (want) u.searchParams.set('pkg', want);
        else u.searchParams.delete('pkg');
        history.replaceState(history.state, '', u.pathname + u.search + u.hash);
      }
    }
    const map = api?.map?.();
    if (!map) return;
    let timer = 0;
    const raf = requestAnimationFrame(() => {
      map.resize();
      // after the shell has measured the new box (its padding for the sheet and the bar)
      timer = window.setTimeout(() => {
        map.resize();
        const el = map.getContainer();
        if (el.clientWidth < 720) el.querySelector('.maplibregl-ctrl-attrib')?.classList.remove('maplibregl-compact-show');
        if (!moved.current && !riding) frameLines('ease');
      }, 140);
    });
    return () => {
      cancelAnimationFrame(raf);
      clearTimeout(timer);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [full]);

  // Esc closes the key's list first, then full screen; a tap outside the key closes its list
  useEffect(() => {
    if (!keyOpen && !full) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key !== 'Escape' || e.defaultPrevented) return;
      if (keyOpen) setKeyOpen(false);
      else {
        const back = document.activeElement?.closest?.('.w2t-mapbar');
        closeFull();
        if (back) requestAnimationFrame(() => fsBtn.current?.focus({preventScroll: true}));
      }
    };
    const onDown = (e: PointerEvent) => {
      if (keyOpen && !keyRef.current?.contains(e.target as Node)) setKeyOpen(false);
    };
    addEventListener('keydown', onKey);
    document.addEventListener('pointerdown', onDown, true);
    return () => {
      removeEventListener('keydown', onKey);
      document.removeEventListener('pointerdown', onDown, true);
    };
  }, [keyOpen, full, closeFull]);

  const tools = (
    <>
      <button ref={fsBtn} type="button" className="map-tool w2t-fsbtn" onClick={() => (full ? closeFull() : openFull())} aria-label={full ? t('w2t.full_close') : t('w2t.full_open')} title={full ? t('w2t.full_close') : t('w2t.full_open')}>
        {full ? <FullScreenExit /> : <FullScreen />}
      </button>
      <button type="button" className="map-tool" onClick={() => (bbox ? frameLines('ease') : api?.fit(null))} aria-label={bbox ? t('project.reset_view') : t('project.reset_india')} title={bbox ? t('project.reset_view') : t('project.reset_india')}>
        {bbox ? <Fit /> : <India />}
      </button>
      {run ? (
        <button
          type="button"
          className="map-tool"
          aria-label={t('w2t.ride')}
          title={t('w2t.ride')}
          aria-disabled={riding || undefined}
          onClick={() => {
            const sc = scene.current;
            if (!sc || riding) return;
            setRiding(true);
            sc.run(() => {
              setRiding(false);
              frameLines('ease');
            });
          }}
        >
          <RideIcon />
        </button>
      ) : null}
    </>
  );

  useMapIntent({
    camera: target ? {bounds: target} : 'india',
    // rail pages: the works around the line too, faintly (highways, other railways, metro lines, state roads);
    // metro pages keep to their city's own drawn lines
    layers: highways ? {highways: true, metro: true, rail: true, fast: true, state: true} : {highways},
    opening: 'none',
    map: {
      variant: 'project',
      neighbours: highways,
      overlay,
      overlayHover: hover,
      popup: pick.popup,
      picked: pick.picked,
      ...pick.handlers,
      stationLabels: stations ? 'always' : null,
      contextPlaces: ctxPlaces,
      ...(context ? {maxZoom: 15} : {}),
      tools,
      ariaLabel: t('list.label', {label: t('project.on_map'), text: name}),
      onApi: setApi,
      onReady: () => setReady(true),
      onError: () => setFailed(true),
    },
  });

  // phones: the trains' note is in the key (on the map they keep only their button)
  const hasTrains = trains !== 'none';
  const legendEl = useMemo(
    () => (
      <div className="map-legend" id={keyId}>
        {legend.map((l, i) => (
          <span key={i} className="legend-pill">
            <svg width="22" height={l.kind.startsWith('roundel') ? 14 : 8} viewBox={l.kind.startsWith('roundel') ? '0 -3 22 14' : '0 0 22 8'} aria-hidden="true">
              {l.kind === 'roundel' || l.kind === 'roundel-est' ? (
                <>
                  <circle cx="11" cy="4" r="6" fill={l.colour ?? 'var(--ink-2)'} fillOpacity={l.kind === 'roundel-est' ? 0.5 : 1} stroke="#fff" strokeWidth="1.2" />
                  <text x="11" y="6.6" textAnchor="middle" fontSize="7.4" fontWeight="800" fill="#fff">
                    {l.kind === 'roundel-est' ? '≈' : 'M'}
                  </text>
                </>
              ) : l.kind === 'station' || l.kind === 'station-est' ? (
                <circle cx="11" cy="4" r="3" fill="var(--surface)" stroke={l.colour ?? 'var(--ink-2)'} strokeWidth="1.6" strokeOpacity={l.kind === 'station-est' ? 0.45 : 1} />
              ) : l.kind === 'interchange' ? (
                <>
                  <circle cx="11" cy="4" r="3.6" fill="var(--surface)" stroke="var(--ink)" strokeWidth="1.1" />
                  <circle cx="11" cy="4" r="2" fill="var(--surface)" stroke={l.colour ?? 'var(--ink-2)'} strokeWidth="1.2" />
                </>
              ) : l.kind === 'ramp' ? (
                <circle cx="11" cy="4" r="2.6" fill="var(--ink)" stroke="var(--surface)" strokeWidth="1" />
              ) : l.kind === 'depot' ? (
                <circle cx="11" cy="4" r="2.8" fill="var(--surface)" stroke="var(--ink)" strokeWidth="1.6" />
              ) : (
                <line x1="2" y1="4" x2="20" y2="4" stroke={l.colour ?? 'var(--ink)'} strokeWidth={l.kind === 'approx' ? 2 : 3} strokeLinecap="round" strokeOpacity={l.kind === 'approx' ? 0.7 : 1} strokeDasharray={l.kind === 'approx' ? '1.6 3' : l.kind === 'dash' ? '5 3' : l.kind === 'long' ? '8 2.6' : l.kind === 'dot' ? '0.5 3' : undefined} />
              )}
            </svg>
            {l.label}
          </span>
        ))}
        {hasTrains ? <p className="w2t-keynote">{t('w2t.trains_note')}</p> : null}
      </div>
    ),
    [legend, keyId, hasTrains, t],
  );

  return (
    <MapSlot className="w2t-slot">
      {full || legend.length ? (
        <div className="w2t-mapbar">
          {full ? (
            <button
              type="button"
              className="w2t-fsclose"
              aria-label={t('w2t.full_close')}
              onClick={() => {
                closeFull();
                requestAnimationFrame(() => fsBtn.current?.focus({preventScroll: true}));
              }}
            >
              <Close />
              <span>{t('panel.close')}</span>
            </button>
          ) : null}
          {legend.length ? (
            <div className="w2t-key" ref={keyRef} data-open={keyOpen || undefined}>
              <button type="button" className="w2t-keybtn" aria-expanded={keyOpen} aria-controls={keyId} onClick={() => setKeyOpen((v) => !v)}>
                <KeyList />
                {t('w2t.key')}
              </button>
              {legendEl}
            </div>
          ) : null}
        </div>
      ) : null}
      {!ready && !failed ? (
        <p className="map-loading" role="status">
          {t('home.map_loading')}
        </p>
      ) : null}
      {failed ? (
        <p className="map-loading" role="status">
          {t('home.map_failed')}
        </p>
      ) : null}
      {banner ? <p className="map-banner">{banner}</p> : null}
      <div className="w2t-pkgends" ref={endsHost} aria-hidden="true">
        {ends.map((e, i) => (
          <span key={i} className="w2t-pkgend" data-side={e.side} data-v={e.v} style={{transform: `translate(${Math.round(e.x)}px, ${Math.round(e.y)}px)`}}>
            <i />
          </span>
        ))}
      </div>
      {caption || trains !== 'none' || packages?.length ? (
        <div className="w2t-mapfoot">
          {packages?.length ? (
            <div className="w2t-pkgbar" role="group" aria-label={t('metro.pkg.bar')}>
              <button type="button" className="w2t-pkgchip" aria-pressed={!focus} onClick={() => choose(null)}>
                {t('metro.pkg.whole')}
              </button>
              {packages.map((k) => (
                <button key={k.code} type="button" className="w2t-pkgchip" aria-pressed={focus?.code === k.code} onClick={() => choose(k.code)}>
                  {k.code}
                </button>
              ))}
            </div>
          ) : null}
          {focus ? (
            <div className="w2t-caption w2t-pkgcard">
              <b>{t('metro.pkg.title', {code: focus.code, from: focus.from ?? '', to: focus.to ?? ''})}</b>{' '}
              {[focus.km !== null ? t('metro.pkg.km', {km: focus.km.toFixed(1)}) + (focus.record_km ? ' ' + t('metro.pkg.record', {km: String(focus.record_km)}) : '') : null, focus.stations.length ? (wideView ? t('metro.pkg.stations', {names: focus.stations.join(', ')}) : t('metro.pkg.n_stations', {n: String(focus.stations.length)})) : null, focus.contractor ? t('metro.pkg.contractor', {name: focus.contractor}) : null].filter(Boolean).join(' · ')}. {t('metro.corridor_note.credit')}
            </div>
          ) : null}
          {trains !== 'none' ? (
            <p className="w2t-trains">
              <button type="button" className="w2t-trains-btn" aria-pressed={trains === 'running'} onClick={() => scene.current?.setPaused(trains === 'running')} aria-label={trains === 'running' ? t('w2t.trains_pause') : t('w2t.trains_play')} title={trains === 'running' ? t('w2t.trains_pause') : t('w2t.trains_play')}>
                {trains === 'running' ? <PauseIcon /> : <PlayIcon />}
              </button>
              <span className="w2t-trains-note">{t('w2t.trains_note')}</span>
            </p>
          ) : null}
          {caption && !focus ? <div className="w2t-caption">{caption}</div> : null}
        </div>
      ) : null}
    </MapSlot>
  );
}

/** A list row that lights its line on the map while hovered or focused. */
export function TransitRow({id, children, className}: {id: string; children: React.ReactNode; className?: string}) {
  return (
    <li className={className} onMouseEnter={() => transitHover(id)} onMouseLeave={() => transitHover(null)} onFocus={() => transitHover(id)} onBlur={() => transitHover(null)}>
      {children}
    </li>
  );
}
