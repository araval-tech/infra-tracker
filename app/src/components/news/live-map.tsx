'use client';
// A rail or road story's map, live (news 2.4; owner, 19-Dec-2026: "can't we be drawing in actual maps so that user
// can zoom in and all", "so that everything looks connected"). The page is built with the drawn map (the PNG), which
// stays the first paint, the share card's map and what the low device tier, old phones and pages without script show.
// Then, on the mid and high tiers, once the page has loaded and the figure is in view (or on any tier when the reader
// taps "Zoom in on the map"), the map's JavaScript, the story's plan (data/news/map/<id>-<fingerprint>.json), the
// basemap tiles and the road numbers' font load, and the living map takes the picture's place in the same box: the
// story's lines and places over the detail basemap, with the other tracked works around them drawn faintly and
// tappable. It starts at the camera the previous page left and saves its own for the next (lib/camera.ts), so a story,
// a project and a corridor read as one map.
import {useEffect, useMemo, useRef, useState} from 'react';
import dynamic from 'next/dynamic';
import type * as ML from 'maplibre-gl';
import {asset} from '@/lib/paths';
import {currentTier} from '@/lib/tier';
import {prefersReduced} from '@/lib/motion';
import type {NewsLivePlan, NewsLiveRef} from '@/lib/news-types';
import {useT} from '../i18n-client';
import {useMapPick} from '../project/overlay-map';
import type {MapApi} from '../map/india-map';
import {Fit} from '../icons';
import {cssVar, onThemeChange, widthAt} from '../w2p/map-hooks';

const IndiaMap = dynamic(() => import('../map/india-map'), {ssr: false});
const LINE_LAYERS = ['nw-other', 'nw-today-casing', 'nw-today', 'nw-story-casing', 'nw-story', 'nw-story-dash', 'nw-ends'];
const ALL_ON = {highways: true, metro: true, rail: true, fast: true, state: true};

export function NewsMapFigure({src, caption, w, h, live, eager}: {src: string; caption: string; w?: number; h?: number; live?: NewsLiveRef; eager: boolean}) {
  const t = useT();
  const fig = useRef<HTMLElement>(null);
  const [mounted, setMounted] = useState(false);
  /** the reader gets the live map (the tier and the view allow it, or they asked) */
  const [want, setWant] = useState(false);
  const [plan, setPlan] = useState<NewsLivePlan | null>(null);
  const [ready, setReady] = useState(false);
  const [failed, setFailed] = useState(false);
  const [api, setApi] = useState<MapApi | null>(null);
  const pick = useMapPick(t);
  const reduced = useMemo(() => (typeof window === 'undefined' ? false : prefersReduced()), []);
  const coarse = useMemo(() => (typeof window === 'undefined' ? true : matchMedia('(pointer: coarse)').matches), []);

  // when: never before the page has loaded (the picture is the first paint); then on the mid and high tiers as soon
  // as the figure is in view, on the low tier only when the reader asks
  useEffect(() => {
    setMounted(true);
    if (!live || currentTier() === 'low') return;
    let io: IntersectionObserver | null = null;
    let idle = 0;
    const watch = () => {
      const el = fig.current;
      if (!el) return;
      io = new IntersectionObserver((es) => {
        if (es.some((e) => e.isIntersecting)) {
          io?.disconnect();
          setWant(true);
        }
      }, {rootMargin: '160px 0px'});
      io.observe(el);
    };
    const afterLoad = () => {
      const ric = (window as Window & {requestIdleCallback?: (f: () => void, o?: {timeout: number}) => number}).requestIdleCallback;
      idle = ric ? ric(watch, {timeout: 2500}) : window.setTimeout(watch, 300);
    };
    if (document.readyState === 'complete') afterLoad();
    else addEventListener('load', afterLoad, {once: true});
    return () => {
      removeEventListener('load', afterLoad);
      io?.disconnect();
      const cic = (window as Window & {cancelIdleCallback?: (id: number) => void}).cancelIdleCallback;
      if (cic) cic(idle);
      clearTimeout(idle);
    };
  }, [live]);

  // the story's plan, once wanted
  useEffect(() => {
    if (!want || !live || plan || failed) return;
    let on = true;
    fetch(asset(live.src))
      .then((r) => (r.ok ? (r.json() as Promise<NewsLivePlan>) : Promise.reject(new Error(String(r.status)))))
      .then((p) => {
        if (on) setPlan(p);
      })
      .catch(() => on && setFailed(true));
    return () => {
      on = false;
    };
  }, [want, live, plan, failed]);

  // the story's own lines over the map: the road's other packages (grey), the roads of today (their colours), the
  // story's line (orange, dashed where it was traced by assumption) and a mark at each end
  useEffect(() => {
    const map = api?.raw?.() ?? null;
    if (!map || !plan) return;
    const ends: GeoJSON.FeatureCollection = {type: 'FeatureCollection', features: plan.ends.map((e) => ({type: 'Feature', properties: {}, geometry: {type: 'Point', coordinates: [e.lon, e.lat]}}))};
    map.addSource('nw-lines', {type: 'geojson', data: plan.lines});
    map.addSource('nw-ends', {type: 'geojson', data: ends});
    const before = map.getLayer('bm-shield') ? 'bm-shield' : undefined;
    const col = ['get', 'colour'] as unknown as ML.ExpressionSpecification;
    const role = (r: string) => ['==', ['get', 'role'], r] as ML.FilterSpecification;
    const lay = (spec: object) => map.addLayer(spec as ML.LayerSpecification, before);
    const surface = () => cssVar('--surface');
    lay({id: 'nw-other', type: 'line', source: 'nw-lines', filter: role('other'), layout: {'line-cap': 'round', 'line-join': 'round'}, paint: {'line-color': col, 'line-width': widthAt(2.8), 'line-opacity': 0.5}});
    lay({id: 'nw-today-casing', type: 'line', source: 'nw-lines', filter: role('today'), layout: {'line-cap': 'round', 'line-join': 'round'}, paint: {'line-color': surface(), 'line-width': widthAt(2.6), 'line-opacity': 0.85}});
    lay({id: 'nw-today', type: 'line', source: 'nw-lines', filter: role('today'), layout: {'line-cap': 'round', 'line-join': 'round'}, paint: {'line-color': col, 'line-width': widthAt(1.5)}});
    lay({id: 'nw-story-casing', type: 'line', source: 'nw-lines', filter: role('story'), layout: {'line-cap': 'round', 'line-join': 'round'}, paint: {'line-color': surface(), 'line-width': widthAt(3.8), 'line-opacity': 0.92}});
    lay({id: 'nw-story', type: 'line', source: 'nw-lines', filter: ['all', role('story'), ['!=', ['get', 'dash'], true]], layout: {'line-cap': 'round', 'line-join': 'round'}, paint: {'line-color': col, 'line-width': widthAt(2.4)}});
    lay({id: 'nw-story-dash', type: 'line', source: 'nw-lines', filter: ['all', role('story'), ['==', ['get', 'dash'], true]], layout: {'line-join': 'round'}, paint: {'line-color': col, 'line-width': widthAt(2.4), 'line-dasharray': [2, 1.4]}});
    lay({id: 'nw-ends', type: 'circle', source: 'nw-ends', paint: {'circle-radius': ['interpolate', ['linear'], ['zoom'], 6, 3, 12, 6], 'circle-color': surface(), 'circle-stroke-color': plan.lines.features.find((f) => f.properties.role === 'story')?.properties.colour ?? cssVar('--ink'), 'circle-stroke-width': 2.4}});
    const off = onThemeChange(() => {
      for (const id of ['nw-today-casing', 'nw-story-casing']) if (map.getLayer(id)) map.setPaintProperty(id, 'line-color', surface());
      if (map.getLayer('nw-ends')) map.setPaintProperty('nw-ends', 'circle-color', surface());
    });
    return () => {
      off();
      try {
        for (const id of LINE_LAYERS) if (map.getLayer(id)) map.removeLayer(id);
        for (const id of ['nw-lines', 'nw-ends']) if (map.getSource(id)) map.removeSource(id);
      } catch {}
    };
  }, [api, plan]);

  // the story's places, named first and largest (the map's own labels place them, in the page's language)
  const places = useMemo(() => (plan ? plan.places.map((p) => ({name: p.name, sub: p.sub, rank: 0, lon: p.lon, lat: p.lat, cls: 1, minZoom: 4})) : null), [plan]);
  const tools = (
    <button type="button" className="map-tool" onClick={() => api?.fit(plan?.bbox ?? null)} aria-label={t('project.reset_view')} title={t('project.reset_view')}>
      <Fit />
    </button>
  );
  const show = !!plan && !failed;
  return (
    <figure ref={fig} className="nw-fig nw-live" data-live={ready && show ? '' : undefined}>
      <div className="nw-live-box">
        {/* tap to open the picture full size (station names on a map are small at phone width) */}
        <a href={asset(src)} target="_blank" rel="noopener" className="nw-live-pic">
          <img src={asset(src)} alt={caption} width={w ?? 1200} height={h ?? 640} loading={eager ? 'eager' : 'lazy'} />
        </a>
        {show ? (
          <div className="nw-live-map" data-on={ready ? '' : undefined}>
            <IndiaMap
              variant="project"
              vtName="map"
              cue={null}
              focusIds={null}
              // from the previous page's camera (a flight), else straight at the picture's view
              fitTo={plan.bbox}
              fitMaxZoom={11.5}
              intro={false}
              reduced={reduced}
              tier={currentTier()}
              // the basemap's roads and towns even on the low tier: there the reader asked for this map
              detail
              layers={ALL_ON}
              neighbours
              cooperative
              approx="show"
              contextPlaces={places}
              ariaLabel={t('map.story_label')}
              onApi={setApi}
              popup={pick.popup}
              picked={pick.picked}
              {...pick.handlers}
              tools={tools}
              onReady={() => setReady(true)}
              onError={() => setFailed(true)}
            />
            {ready && plan.legend.length ? (
              <div className="map-legend nw-live-legend">
                {plan.legend.map((l, i) => (
                  <span key={i} className="legend-pill">
                    <svg width="22" height="8" viewBox="0 0 22 8" aria-hidden="true">
                      <line x1="2" y1="4" x2="20" y2="4" stroke={l.colour} strokeWidth={Math.min(4, (l.width ?? 4) * 0.7)} strokeLinecap="round" strokeOpacity={l.opacity ?? 1} strokeDasharray={l.dash ? '4 3' : undefined} />
                    </svg>
                    {l.text}
                  </span>
                ))}
              </div>
            ) : null}
          </div>
        ) : null}
      </div>
      {/* one row under the picture, of the same height from the first paint on (nothing below it moves): the button
          before the map loads, its progress, then how to move it; never over the picture, whose credit and scale sit
          along its foot */}
      {live ? (
        <div className="nw-live-row" aria-live="polite">
          {!mounted ? null : failed ? (
            <span className="nw-live-failed">{t('map.story_failed')}</span>
          ) : !want ? (
            <button type="button" className="nw-live-open" onClick={() => setWant(true)}>
              {t('map.story_open')}
            </button>
          ) : !ready ? (
            <span>{t('home.map_loading')}</span>
          ) : (
            <span>{t(coarse ? 'map.hint_touch' : 'map.hint_ctrl')}</span>
          )}
        </div>
      ) : null}
      <figcaption>{caption}</figcaption>
    </figure>
  );
}
