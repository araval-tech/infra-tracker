// The one persistent map. Built once; scenes only move the camera and change paint state.
import * as maplibregl from '../vendor/maplibre/maplibre-gl.mjs';
import {EMPTY} from './util.js';
import {PALETTE, ATLAS} from './theme.js';

export {maplibregl};

// Colours come from the active skin (js/theme.js): night highway by default, Field Atlas with ?theme=atlas.
export const C = {...PALETTE};
export {ATLAS};

// Public AWS terrain tiles (terrarium). Fine for a local concept; production self-hosts India DEM tiles.
const DEM = 'https://s3.amazonaws.com/elevation-tiles-prod/terrarium/{z}/{x}/{y}.png';

const PH = ['number', ['feature-state', 'ph'], 0];
const ST_COLOR = ['match', ['get', 'st'], 'uc_late', C.late, 'uc_on_time', C.ontime, 'open_pending', C.open, 'work_done', C.doneHi, 'approved', C.notstarted, 'awarded', C.notstarted, C.done];
// phase: 0 hidden · 1 started, not yet due · 2 past its scheduled date, still being built · 3 past due, finished by today (date not published) · 4 today's status · 5 falls due after today
const PH_COLOR = ['match', PH, 1, C.ontime, 2, C.late, 3, C.done, 5, C.ontime, ST_COLOR];
const ST_WIDTH = ['match', ['get', 'st'], 'uc_late', 2.7, 'uc_on_time', 2.2, 'open_pending', 2, 'work_done', 1.8, 'completed', 1.1, 1.5];
const PH_WIDTH = ['match', PH, 1, 2, 2, 2.7, 3, 1.1, 5, 2.2, ST_WIDTH];
// (Field Atlas keeps every status line at full strength so each stays ≥ 3:1 on paper and sage)
const PH_OPACITY = ['*', ['match', PH, 0, 0, 3, ATLAS ? 1 : 0.5, 4, ['match', ['get', 'st'], 'completed', ATLAS ? 1 : 0.72, 1], 1], ['-', 1, ['number', ['feature-state', 'f'], 0]]];
const zw = (w, k = 2.4) => ['interpolate', ['linear'], ['zoom'], 3, ['*', w, 0.85], 5, w, 9, ['*', w, k], 12, ['*', w, k * 1.6]];

export function gradient(color, p) {
  if (p <= 0.0005) return ['interpolate', ['linear'], ['line-progress'], 0, 'rgba(0,0,0,0)', 1, 'rgba(0,0,0,0)'];
  if (p >= 0.996) return ['interpolate', ['linear'], ['line-progress'], 0, color, 1, color];
  return ['interpolate', ['linear'], ['line-progress'], 0, color, p, color, p + 0.002, 'rgba(0,0,0,0)', 1, 'rgba(0,0,0,0)'];
}

export function createMap(container, data, {dpr} = {}) {
  const style = {
    version: 8,
    // every paint change is applied at once: the film is a function of time, not of MapLibre's transitions
    transition: {duration: 0, delay: 0},
    projection: {type: 'globe'},
    sky: ATLAS
      ? {
        'sky-color': '#f5f2e4',
        'horizon-color': '#f5f2e4',
        'fog-color': '#f5f2e4',
        'sky-horizon-blend': 0.5,
        'horizon-fog-blend': 0.6,
        'fog-ground-blend': 0.9,
        'atmosphere-blend': 0,
      }
      : {
        'sky-color': '#07080a',
        'horizon-color': '#191b17',
        'fog-color': '#0b0c0a',
        'sky-horizon-blend': 0.55,
        'horizon-fog-blend': 0.7,
        'fog-ground-blend': 0.85,
        'atmosphere-blend': ['interpolate', ['linear'], ['zoom'], 0, 0.8, 2.5, 0.6, 3.6, 0.22, 5, 0.06, 7, 0],
      },
    sources: {
      dem: {type: 'raster-dem', tiles: [DEM], encoding: 'terrarium', tileSize: 256, maxzoom: 11},
      'dem-t': {type: 'raster-dem', tiles: [DEM], encoding: 'terrarium', tileSize: 256, maxzoom: 11},
      mask: {type: 'geojson', data: data.india.mask},
      land: {type: 'geojson', data: data.india.land},
      rings: {type: 'geojson', data: EMPTY, promoteId: 'id'},
      ...(data.contourUrl ? {contours: {type: 'vector', tiles: [data.contourUrl], maxzoom: 13}} : {}),
      graticule: {type: 'geojson', data: data.india.graticule},
      states: {type: 'geojson', data: data.india.states},
      outline: {type: 'geojson', data: data.india.outline, lineMetrics: true},
      // one source for routes and their progress fills (fill pieces carry `k`: done | rest)
      routes: {type: 'geojson', data: data.routesAll, promoteId: 'i', lineMetrics: true},
      dme: {type: 'geojson', data: data.dmeFc, promoteId: 'i'},
      'p-full': {type: 'geojson', data: EMPTY},
      'p-line': {type: 'geojson', data: EMPTY},
      'q-full': {type: 'geojson', data: EMPTY},
      'q-rest': {type: 'geojson', data: EMPTY},
      'q-done': {type: 'geojson', data: EMPTY},
      'q-head': {type: 'geojson', data: EMPTY},
    },
    layers: [
      {id: 'bg', type: 'background', paint: {'background-color': C.ground}},
      {id: 'land', type: 'fill', source: 'land', paint: {'fill-color': C.land, 'fill-opacity': 0, 'fill-antialias': false}},
      {
        id: 'relief', type: 'color-relief', source: 'dem',
        paint: {
          'color-relief-color': ['interpolate', ['linear'], ['elevation'],
            -200, '#121410', 0, '#1a1c17', 150, '#1e201a', 400, '#24261f', 800, '#2b2d25', 1500, '#36372e',
            2500, '#444339', 4000, '#5b584c', 5500, '#837e6c', 7500, '#bdb59e'],
          'color-relief-opacity': 0,
        },
      },
      {
        id: 'hillshade', type: 'hillshade', source: 'dem',
        paint: ATLAS
          ? {'hillshade-shadow-color': '#aeb596', 'hillshade-highlight-color': '#fbfaf2', 'hillshade-accent-color': '#d3d8bf', 'hillshade-exaggeration': 0, 'hillshade-illumination-direction': 315}
          : {
            'hillshade-shadow-color': '#000000',
            'hillshade-highlight-color': '#8a846c',
            'hillshade-accent-color': '#0d0e0b',
            'hillshade-exaggeration': 0,
            'hillshade-illumination-direction': 315,
          },
      },
      ...(data.contourUrl
        ? [
          // real contour lines from the same DEM (maplibre-contour); `ele` drives the opening's sketch-in
          {id: 'contour-minor', type: 'line', source: 'contours', 'source-layer': 'contours', filter: ['==', ['get', 'level'], 0], layout: {'line-join': 'round'}, paint: {'line-color': C.contour, 'line-width': 0.5, 'line-opacity': 0}},
          {id: 'contour-major', type: 'line', source: 'contours', 'source-layer': 'contours', filter: ['>', ['get', 'level'], 0], layout: {'line-join': 'round'}, paint: {'line-color': C.contour, 'line-width': 0.9, 'line-opacity': 0}},
        ]
        : []),
      {id: 'mask', type: 'fill', source: 'mask', paint: {'fill-color': C.ground, 'fill-opacity': 0.9, 'fill-antialias': false}},
      {id: 'graticule', type: 'line', source: 'graticule', paint: {'line-color': C.graticule, 'line-width': 0.7, 'line-opacity': 0}},
      {id: 'state-band', type: 'line', source: 'states', layout: {'line-join': 'round'}, paint: {'line-color': C.stateBand, 'line-width': zw(3.2, 1.6), 'line-opacity': 0}},
      {id: 'state-line', type: 'line', source: 'states', paint: {'line-color': C.state, 'line-width': 0.7, 'line-opacity': 0, 'line-dasharray': [6, 2, 1, 2]}},
      {id: 'outline-glow', type: 'line', source: 'outline', layout: {'line-join': 'round'}, paint: {'line-color': C.cap, 'line-width': 6, 'line-blur': 6, 'line-opacity': 0, 'line-gradient': gradient(C.cap, 0)}},
      {id: 'outline', type: 'line', source: 'outline', layout: {'line-join': 'round', 'line-cap': 'round'}, paint: {'line-width': 1.4, 'line-opacity': 0, 'line-gradient': gradient(C.cap, 0)}},
      {id: 'outline-rest', type: 'line', source: 'outline', layout: {'line-join': 'round'}, paint: {'line-color': C.outline, 'line-width': 1, 'line-opacity': 0}},

      // ---- national routes: the time machine layers (feature-state driven)
      {id: 'r-glow', type: 'line', source: 'routes', layout: {'line-join': 'round', 'line-cap': 'round'}, paint: {'line-color': ['match', PH, 2, C.late, 4, ST_COLOR, C.ontime], 'line-width': zw(9, 1.6), 'line-blur': 7, 'line-opacity': ['*', 0.85, ['number', ['feature-state', 'g'], 0]]}},
      {id: 'r-case', type: 'line', source: 'routes', filter: ['in', ['get', 'st'], ['literal', ['completed', 'open_pending', 'uc_late', 'uc_on_time', 'work_done']]], layout: {'line-join': 'round', 'line-cap': 'round'}, paint: {'line-color': C.ground, 'line-width': zw(['+', PH_WIDTH, 1.6]), 'line-opacity': ['*', 0.55, PH_OPACITY]}},
      {id: 'r-solid', type: 'line', source: 'routes', filter: ['in', ['get', 'st'], ['literal', ['completed', 'open_pending', 'uc_late', 'uc_on_time', 'work_done']]], layout: {'line-join': 'round', 'line-cap': 'round'}, paint: {'line-color': PH_COLOR, 'line-width': zw(PH_WIDTH), 'line-opacity': PH_OPACITY}},
      {id: 'r-dash-long', type: 'line', source: 'routes', filter: ['==', ['get', 'st'], 'awarded'], paint: {'line-color': PH_COLOR, 'line-width': zw(1.3), 'line-opacity': PH_OPACITY, 'line-dasharray': [4, 2]}},
      {id: 'r-dash-short', type: 'line', source: 'routes', filter: ['==', ['get', 'st'], 'approved'], paint: {'line-color': PH_COLOR, 'line-width': zw(1.3), 'line-opacity': PH_OPACITY, 'line-dasharray': [1.6, 1.6]}},
      {id: 'r-dot', type: 'line', source: 'routes', filter: ['in', ['get', 'st'], ['literal', ['terminated', 'unknown']]], layout: {'line-cap': 'round'}, paint: {'line-color': ['match', PH, 1, C.ontime, C.done], 'line-width': zw(1.3), 'line-opacity': PH_OPACITY, 'line-dasharray': [0.2, 2]}},
      // progress fill (NHAI's work-done share, as of the data date)
      {id: 'f-rest', type: 'line', source: 'routes', filter: ['==', ['get', 'k'], 'rest'], paint: {'line-color': ['match', ['get', 'st'], 'uc_late', C.late, 'uc_on_time', C.ontime, C.doneHi], 'line-width': zw(1.7), 'line-opacity': 0, 'line-dasharray': [1.2, 1.4]}},
      {id: 'f-case', type: 'line', source: 'routes', filter: ['==', ['get', 'k'], 'done'], layout: {'line-join': 'round', 'line-cap': 'round'}, paint: {'line-color': C.ground, 'line-width': zw(4.4), 'line-opacity': 0}},
      {id: 'f-late', type: 'line', source: 'routes', filter: ['all', ['==', ['get', 'k'], 'done'], ['==', ['get', 'st'], 'uc_late']], layout: {'line-join': 'round', 'line-cap': 'round'}, paint: {'line-width': zw(2.9), 'line-opacity': 0, 'line-gradient': gradient(C.late, 0)}},
      {id: 'f-ontime', type: 'line', source: 'routes', filter: ['all', ['==', ['get', 'k'], 'done'], ['==', ['get', 'st'], 'uc_on_time']], layout: {'line-join': 'round', 'line-cap': 'round'}, paint: {'line-width': zw(2.4), 'line-opacity': 0, 'line-gradient': gradient(C.ontime, 0)}},
      {id: 'f-wd', type: 'line', source: 'routes', filter: ['all', ['==', ['get', 'k'], 'done'], ['==', ['get', 'st'], 'work_done']], layout: {'line-join': 'round', 'line-cap': 'round'}, paint: {'line-width': zw(1.6), 'line-opacity': 0, 'line-gradient': gradient(C.doneHi, 0)}},

      // ---- the opening draw-in (one gradient per status; swapped for the layers above once drawn)
      ...[
        ['i-done', ['in', ['get', 'st'], ['literal', ['completed', 'work_done']]], C.done, 1.1],
        ['i-open', ['==', ['get', 'st'], 'open_pending'], C.open, 2],
        ['i-ontime', ['==', ['get', 'st'], 'uc_on_time'], C.ontime, 2.2],
        ['i-late', ['==', ['get', 'st'], 'uc_late'], C.late, 2.7],
      ].map(([id, filter, color, w]) => ({id, type: 'line', source: 'routes', filter, layout: {'line-join': 'round', 'line-cap': 'round'}, paint: {'line-width': zw(w), 'line-opacity': 0, 'line-gradient': gradient(color, 0)}})),
      {id: 'i-late-glow', type: 'line', source: 'routes', filter: ['==', ['get', 'st'], 'uc_late'], layout: {'line-join': 'round', 'line-cap': 'round'}, paint: {'line-width': zw(7, 1.5), 'line-blur': 6, 'line-opacity': 0, 'line-gradient': gradient(C.late, 0)}},

      // ---- corridor (Delhi–Mumbai Expressway)
      {id: 'd-ghost', type: 'line', source: 'dme', layout: {'line-join': 'round', 'line-cap': 'round'}, paint: {'line-color': C.ink2, 'line-width': zw(1.3, 1.8), 'line-opacity': 0}},
      {id: 'd-glow', type: 'line', source: 'dme', layout: {'line-join': 'round', 'line-cap': 'round'}, paint: {'line-color': ['match', ['get', 'st'], 'uc_late', C.late, 'open_pending', C.open, C.ink], 'line-width': zw(14, 2), 'line-blur': 10, 'line-opacity': ['*', 0.9, ['number', ['feature-state', 'g'], 0]]}},
      {id: 'd-case', type: 'line', source: 'dme', filter: ['==', ['get', 'kind'], 'route'], layout: {'line-join': 'round', 'line-cap': 'round'}, paint: {'line-color': C.ground, 'line-width': zw(4.4, 2.2), 'line-opacity': ['*', 0.7, ['number', ['feature-state', 'lit'], 0]]}},
      {id: 'd-lit', type: 'line', source: 'dme', filter: ['all', ['==', ['get', 'kind'], 'route'], ['!=', ['get', 'st'], 'awarded'], ['!=', ['get', 'st'], 'terminated']], layout: {'line-join': 'round', 'line-cap': 'round'}, paint: {
        'line-color': ['case', ['>', ['number', ['feature-state', 'g'], 0], 0.55], C.ink, ['match', ['get', 'st'], 'uc_late', C.late, 'uc_on_time', C.ontime, 'open_pending', C.open, 'work_done', C.doneHi, C.doneHi]],
        'line-width': zw(['match', ['get', 'st'], 'uc_late', 3, 'open_pending', 2.6, 2.2], 2.2),
        'line-opacity': ['number', ['feature-state', 'lit'], 0]}},
      {id: 'd-dash', type: 'line', source: 'dme', filter: ['any', ['!=', ['get', 'kind'], 'route'], ['==', ['get', 'st'], 'awarded'], ['==', ['get', 'st'], 'terminated']], paint: {
        'line-color': ['match', ['get', 'st'], 'awarded', C.notstarted, 'terminated', C.done, C.notstarted],
        'line-width': zw(2.2, 2), 'line-opacity': ['*', ['case', ['==', ['get', 'kind'], 'approx'], 0.55, 0.9], ['number', ['feature-state', 'lit'], 0]], 'line-dasharray': [2.2, 1.6]}},

      // ---- project page
      {id: 'p-ghost', type: 'line', source: 'p-full', layout: {'line-join': 'round', 'line-cap': 'round'}, paint: {'line-color': C.cap, 'line-width': 10, 'line-blur': 8, 'line-opacity': 0}},
      {id: 'p-case', type: 'line', source: 'p-line', layout: {'line-join': 'round', 'line-cap': 'round'}, paint: {'line-color': C.ground, 'line-width': ['interpolate', ['linear'], ['zoom'], 8, 7, 12, 10], 'line-opacity': 0}},
      {id: 'p-line', type: 'line', source: 'p-line', layout: {'line-join': 'round'}, paint: {'line-color': C.cap, 'line-width': ['interpolate', ['linear'], ['zoom'], 8, 2.6, 12, 4.5], 'line-opacity': 0, 'line-dasharray': [1.4, 1.2]}},
      {id: 'q-halo', type: 'line', source: 'q-full', layout: {'line-join': 'round', 'line-cap': 'round'}, paint: {'line-color': C.cap, 'line-width': 9, 'line-blur': 5, 'line-opacity': 0}},
      {id: 'q-rest', type: 'line', source: 'q-rest', paint: {'line-color': C.late, 'line-width': ['interpolate', ['linear'], ['zoom'], 8, 2.4, 12, 4], 'line-opacity': 0, 'line-dasharray': [1, 1.3]}},
      {id: 'q-case', type: 'line', source: 'q-done', layout: {'line-join': 'round', 'line-cap': 'round'}, paint: {'line-color': C.ground, 'line-width': ['interpolate', ['linear'], ['zoom'], 8, 6, 12, 9], 'line-opacity': 0}},
      {id: 'q-done', type: 'line', source: 'q-done', layout: {'line-join': 'round', 'line-cap': 'round'}, paint: {'line-color': C.late, 'line-width': ['interpolate', ['linear'], ['zoom'], 8, 3.6, 12, 6], 'line-opacity': 0}},
      // ring markers (Field Atlas): pop at route ends
      {id: 'rings', type: 'circle', source: 'rings', paint: {'circle-radius': ['*', ['coalesce', ['get', 'r'], 5], ['number', ['feature-state', 'pop'], 0]], 'circle-color': C.ring, 'circle-stroke-color': ['coalesce', ['get', 'c'], C.ink], 'circle-stroke-width': ['coalesce', ['get', 'w'], 1.8], 'circle-opacity': ['case', ['>', ['number', ['feature-state', 'pop'], 0], 0.01], 1, 0], 'circle-stroke-opacity': ['case', ['>', ['number', ['feature-state', 'pop'], 0], 0.01], 1, 0], 'circle-pitch-alignment': 'map'}},
      {id: 'q-head', type: 'circle', source: 'q-head', paint: {'circle-radius': 6, 'circle-color': C.late, 'circle-stroke-color': C.cap, 'circle-stroke-width': 2.5, 'circle-opacity': 0, 'circle-stroke-opacity': 0, 'circle-pitch-alignment': 'map'}},
    ],
  };

  // Field Atlas is calm: no glow layers
  if (ATLAS) for (const L of style.layers) if (/glow|^p-ghost|^q-halo/.test(L.id)) L.layout = {...(L.layout || {}), visibility: 'none'};
  // route layers see only the routes; fill layers (f-*) only the fill pieces
  for (const L of style.layers) {
    if (L.source !== 'routes') continue;
    if (L.id.startsWith('f-')) continue;
    L.filter = L.filter ? ['all', ['!', ['has', 'k']], L.filter] : ['!', ['has', 'k']];
  }
  const map = new maplibregl.Map({
    container,
    style,
    center: [20, 12],
    zoom: 1.4,
    attributionControl: false,
    fadeDuration: 0,
    maxPitch: 78,
    pixelRatio: dpr || window.devicePixelRatio,
    canvasContextAttributes: {antialias: true},
    interactive: true,
    cooperativeGestures: false,
    dragRotate: true,
    pitchWithRotate: true,
  });
  return map;
}

// Terrain on demand: created once, then only its exaggeration moves.
export function setRelief(map, ex) {
  if (ATLAS) ex = 0; // Field Atlas stays flat: contours carry the relief
  if (ex <= 0.01) {
    if (map.getTerrain()) map.setTerrain(null);
    return;
  }
  const cur = map.getTerrain();
  if (!cur) {
    map.setTerrain({source: 'dem-t', exaggeration: ex});
    return;
  }
  if (Math.abs((cur.exaggeration ?? 0) - ex) > 0.004) map.setTerrain({source: 'dem-t', exaggeration: ex});
}

// Set paint only when the value changed (cheap to call every frame).
export function painter(map, onChange) {
  const cache = new Map();
  return (layer, prop, value) => {
    const key = layer + '|' + prop;
    const s = typeof value === 'number' ? Math.round(value * 1000) / 1000 : JSON.stringify(value);
    if (cache.get(key) === s) return;
    cache.set(key, s);
    map.setPaintProperty(layer, prop, typeof value === 'number' ? Math.round(value * 1000) / 1000 : value);
    onChange?.();
  };
}

// With terrain on, MapLibre caches each terrain tile's drape (render-to-texture) and re-renders it only when
// a source's feature-state revision changes, not when paint or GeoJSON data change. A throwaway feature
// state on the mask (which spans every tile) after any such change keeps the drape in step with the film.
let bump = 0;
export function invalidateDrape(map) {
  map.setFeatureState({source: 'mask', id: 1}, {n: ++bump});
}

// Feature-state with a diff cache.
export function stater(map, source) {
  const cache = new Map();
  return {
    set(id, st) {
      let cur = cache.get(id);
      if (!cur) cache.set(id, (cur = {}));
      let changed = null;
      for (const k in st) {
        const v = typeof st[k] === 'number' ? Math.round(st[k] * 100) / 100 : st[k];
        if (cur[k] !== v) {
          cur[k] = v;
          (changed ||= {})[k] = v;
        }
      }
      if (changed) map.setFeatureState({source, id}, changed);
    },
    reset() {
      cache.clear();
      map.removeFeatureState({source});
    },
  };
}

// The shared ground every scene stands on: relief, state lines and the SoI outline at rest.
export function base(ctx, {relief = 1, terrain = 3, states = 1, routesDim = 0.3} = {}) {
  const P = ctx.paint;
  P('graticule', 'line-opacity', 0);
  P('outline', 'line-opacity', 0);
  P('outline-glow', 'line-opacity', 0);
  P('outline-rest', 'line-opacity', 0.85);
  P('relief', 'color-relief-opacity', ATLAS ? 0 : relief);
  P('hillshade', 'hillshade-exaggeration', C.hillMax * relief);
  if (ATLAS) {
    P('land', 'fill-opacity', 1);
    P('mask', 'fill-opacity', 1);
    P('contour-minor', 'line-opacity', 0.45);
    P('contour-major', 'line-opacity', 0.55);
  }
  P('state-band', 'line-opacity', 0.45 * states);
  P('state-line', 'line-opacity', 0.55 * states);
  setRelief(ctx.map, terrain);
  dimRoutes(ctx, routesDim);
}

// National routes as quiet context behind a corridor or project: today's colours, scaled down.
const DIM_LAYERS = ['r-case', 'r-solid', 'r-dash-long', 'r-dash-short', 'r-dot'];
let dimmed = null;
const baseOpacity = {};
export function dimRoutes(ctx, k) {
  if (dimmed === k) return;
  dimmed = k;
  for (const id of DIM_LAYERS) {
    if (!(id in baseOpacity)) baseOpacity[id] = ctx.map.getPaintProperty(id, 'line-opacity');
    ctx.map.setPaintProperty(id, 'line-opacity', k >= 0.999 ? baseOpacity[id] : ['*', k, baseOpacity[id]]);
  }
}
export function todayRoutes(ctx) {
  for (const f of ctx.data.routes.features) ctx.routeState.set(f.properties.i, {ph: 4, g: 0, f: 0});
}
