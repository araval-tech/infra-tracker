'use client';
// The map on metro city, metro line and rail project pages, on the living map's shell (components/shell): the shell's
// one map, framed on this page's lines, with the transit effect layers (./fx.ts) over it.
//
// Arrival: from another page's map the camera flies straight here (the shell hands the camera over); a direct visit
// shows India for a moment and then eases into the city or the route (mid and high tiers; low tier and reduced motion
// jump). Then the lines sweep in, stations pop, a rail project's open share fills, and on mid / high tiers small dots
// run along the open stretches (illustrative, capped at 30 fps, paused when idle) while stretches being built pulse.
// A fast-train page rides the line once. Hovering a list row lights its line; tapping a line opens its card.
import {useEffect, useMemo, useRef, useState} from 'react';
import {MapSlot, useMapIntent} from '../shell/map-shell';
import {useT} from '../i18n-client';
import {useMapPick, type LegendItem, type OverlayCard} from '../project/overlay-map';
import type {MapApi, Overlay} from '../map/india-map';
import {Fit, India} from '../icons';
import {previousCamera} from '@/lib/camera';
import {currentTier, type Tier} from '@/lib/tier';
import {prefersReduced} from '@/lib/motion';
import type {TransitData} from '@/lib/transit';
import {TransitScene} from './fx';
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
};

export function TransitMap({data, bbox, name, legend, cards, stations, highways = false, run, caption, banner, footRoom = 0}: TransitMapProps) {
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
  const env = useRef<{tier: Tier; reduced: boolean; handOver: boolean}>({tier: 'mid', reduced: false, handOver: false});
  const pick = useMapPick(t, cards);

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

  /** frame the lines closely (the shell's own fit stops at zoom 9.6, too far out for a short metro line) */
  const frameLines = (how: 'ease' | 'jump') => {
    const map = api?.map?.();
    if (!map || !bbox) return;
    const wide = map.getContainer().clientWidth >= 700;
    // phones: room at the sides for the end stations' names (the map is in view from the start on the shell's band)
    const pad = wide ? {top: 64, bottom: 64 + footRoom, left: 72, right: 84} : {top: 52, bottom: 56 + footRoom * 1.4, left: 64, right: 96};
    const cam = map.cameraForBounds(
      [
        [bbox[0], bbox[1]],
        [bbox[2], bbox[3]],
      ],
      {padding: pad, maxZoom: 12},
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

  const tools = (
    <>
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
    layers: {highways},
    opening: 'none',
    map: {
      variant: 'project',
      overlay,
      overlayHover: hover,
      popup: pick.popup,
      picked: pick.picked,
      ...pick.handlers,
      stationLabels: stations ? 'always' : null,
      tools,
      ariaLabel: t('list.label', {label: t('project.on_map'), text: name}),
      onApi: setApi,
      onReady: () => setReady(true),
      onError: () => setFailed(true),
    },
  });

  const legendEl = useMemo(
    () => (
      <div className="map-legend">
        {legend.map((l, i) => (
          <span key={i} className="legend-pill">
            <svg width="22" height="8" viewBox="0 0 22 8" aria-hidden="true">
              {l.kind === 'station' ? (
                <circle cx="11" cy="4" r="3" fill="var(--surface)" stroke={l.colour ?? 'var(--ink-2)'} strokeWidth="1.6" />
              ) : (
                <line x1="2" y1="4" x2="20" y2="4" stroke={l.colour ?? 'var(--ink)'} strokeWidth={l.kind === 'approx' ? 2 : 3} strokeLinecap="round" strokeOpacity={l.kind === 'approx' ? 0.7 : 1} strokeDasharray={l.kind === 'approx' ? '1.6 3' : l.kind === 'dash' ? '5 3' : l.kind === 'dot' ? '0.5 3' : undefined} />
              )}
            </svg>
            {l.label}
          </span>
        ))}
      </div>
    ),
    [legend],
  );

  return (
    <MapSlot className="w2t-slot">
      {legendEl}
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
      {caption || trains !== 'none' ? (
        <div className="w2t-mapfoot">
          {trains !== 'none' ? (
            <p className="w2t-trains">
              <button type="button" className="w2t-trains-btn" aria-pressed={trains === 'running'} onClick={() => scene.current?.setPaused(trains === 'running')} aria-label={trains === 'running' ? t('w2t.trains_pause') : t('w2t.trains_play')} title={trains === 'running' ? t('w2t.trains_pause') : t('w2t.trains_play')}>
                {trains === 'running' ? <PauseIcon /> : <PlayIcon />}
              </button>
              <span>{t('w2t.trains_note')}</span>
            </p>
          ) : null}
          {caption ? <div className="w2t-caption">{caption}</div> : null}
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
