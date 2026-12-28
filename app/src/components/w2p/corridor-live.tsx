'use client';
// The corridor page's view of the living map, and its fly-through (docs/redesign/, concept scene 2). The corridor's
// packages are drawn over the national picture (approximate lines faded and dashed); a roadbook row lights its line.
// Mid and high tiers fly the real alignment once per tab (scripts/prepare-w2p.mjs: a smoothed path along the packages'
// lines): each package lights as it is passed, a ticker names it with its status and the tally counts up, and the
// flight ends on the whole road with the roll-up and the summed cost. A hand on the map, "Skip", the low tier and
// reduced motion all go straight to that end state. Packages with no published line are named in the ticker, never
// drawn.
import {useCallback, useEffect, useMemo, useRef, useState} from 'react';
import type * as ML from 'maplibre-gl';
import type {Overlay} from '../map/india-map';
import {previousCamera} from '@/lib/camera';
import {DUR, ease, frameLoop, lerp, seg} from '@/lib/motion';
import {useT} from '../i18n-client';
import {MapSlot, useMapIntent, useShell, revealMap, mapCovered} from '../shell/map-shell';
import {useMapPick, type LegendItem, type OverlayCard} from '../project/overlay-map';
import {Fit, India, Reset} from '../icons';
import {cssVar, useRawMap, widthAt} from './map-hooks';
import {motionAllowed} from './use-play';
import type {W2Corridor} from './types';

type BBox = [number, number, number, number];
/** one package in the order the flight passes it */
export type TickerItem = {id: string; label: string; place: string | null; word: string; s: string; drawn: 'exact' | 'approx' | 'none'; tally: string | null};

// ---- the roadbook's rows light their line (and can ask the camera to frame it) through this bus
let bus: {hover: (id: string | null) => void; show: (id: string) => void} | null = null;
export const roadbookHover = (id: string | null) => bus?.hover(id);
export const roadbookShow = (id: string) => bus?.show(id);

const OV = ['ov-line', 'ov-dash', 'ov-approx', 'ov-casing'];
const BASE_OP: Record<string, number> = {'ov-line': 1, 'ov-dash': 1, 'ov-approx': 0.75, 'ov-casing': 0.92};
const DIM = 0.1;

function boxOf(g: GeoJSON.Geometry): BBox | null {
  const pts = g.type === 'LineString' ? g.coordinates : g.type === 'MultiLineString' ? g.coordinates.flat() : g.type === 'Point' ? [g.coordinates] : [];
  if (!pts.length) return null;
  let b: BBox = [180, 90, -180, -90];
  for (const [x, y] of pts) b = [Math.min(b[0], x), Math.min(b[1], y), Math.max(b[2], x), Math.max(b[3], y)];
  return b;
}
const bearingOf = (a: number[], b: number[]) => {
  const y = Math.sin(((b[0] - a[0]) * Math.PI) / 180) * Math.cos((b[1] * Math.PI) / 180);
  const x = Math.cos((a[1] * Math.PI) / 180) * Math.sin((b[1] * Math.PI) / 180) - Math.sin((a[1] * Math.PI) / 180) * Math.cos((b[1] * Math.PI) / 180) * Math.cos(((b[0] - a[0]) * Math.PI) / 180);
  return (Math.atan2(y, x) * 180) / Math.PI;
};
const angLerp = (a: number, b: number, t: number) => a + ((((b - a) % 360) + 540) % 360 - 180) * t;

export function CorridorLive({slug, overlay, bbox, name, legend, cards, fly, ticker, tallyKeys, summary}: {
  slug: string;
  overlay: Overlay;
  bbox: BBox | null;
  name: string;
  legend: LegendItem[];
  cards: Record<string, OverlayCard>;
  fly: W2Corridor | null;
  ticker: TickerItem[];
  /** the tally's statuses, in the roll-up's order: [key, label] */
  tallyKeys: [string, string][];
  /** the end card: the roll-up line, the due line, the summed cost */
  summary: {rollup: string; due: string | null; cost: string | null; count: string};
}) {
  const t = useT();
  const shell = useShell();
  const pick = useMapPick(t, cards);
  const [hover, setHover] = useState<string | null>(null);
  const [cam, setCam] = useState<BBox | null>(null);
  const [ready, setReady] = useState(false);
  const [failed, setFailed] = useState(false);
  const [phase, setPhase] = useState<'idle' | 'fly' | 'done'>('done');
  const [canFly, setCanFly] = useState(false);
  const hud = useRef<HTMLDivElement | null>(null);
  const card = useRef<HTMLDivElement | null>(null);
  const [inset, setInset] = useState(0);
  // the camera's fits keep the corridor clear of the card at the map's foot
  useEffect(() => {
    const el = card.current;
    if (!el || typeof ResizeObserver === 'undefined') return;
    // (not while flying: a refit then would fight the flight's camera)
    const ro = new ResizeObserver(() => el.dataset.phase !== 'fly' && setInset(Math.round(el.offsetHeight + 10)));
    ro.observe(el);
    return () => ro.disconnect();
  }, []);
  const flyRef = useRef<{start: () => void; stop: () => void; skip: () => void} | null>(null);

  // the camera: straight to the corridor from another page's map; a beat of India first on a direct visit
  useEffect(() => {
    const prev = previousCamera();
    if (bbox && ((prev && !prev.samePage) || !motionAllowed())) setCam(bbox);
    setCanFly(!!fly && fly.path.length > 3 && motionAllowed());
  }, [bbox, fly]);
  useEffect(() => {
    if (!ready || !bbox || cam) return;
    const id = setTimeout(() => setCam(bbox), 400);
    return () => clearTimeout(id);
  }, [ready, bbox, cam]);
  useEffect(() => {
    // a row's hover / focus lights its line on the next frame, and only when it changes: a blur fired while React
    // commits (a row hidden by the package filter, a fold opening) must not set state inside that commit
    let want: string | null = null;
    let raf = 0;
    bus = {
      hover: (id) => {
        if (id === want) return;
        want = id;
        cancelAnimationFrame(raf);
        raf = requestAnimationFrame(() => setHover(want));
      },
      show: (id) => {
        const f = overlay.lines.features.find((x) => x.properties?.id === id);
        const b = f ? boxOf(f.geometry) : null;
        if (!b) return;
        flyRef.current?.stop();
        setHover(id);
        // phones: the sheet back to rest first, so the band shows the camera framing the line (shell.md)
        void revealMap().then(() => shell?.api()?.fit(b));
      },
    };
    return () => {
      cancelAnimationFrame(raf);
      bus = null;
    };
  }, [overlay, shell]);

  const tools = useMemo(
    () => (
      <button type="button" className="map-tool" onClick={() => (flyRef.current?.stop(), shell?.api()?.fit(bbox))} aria-label={bbox ? t('project.reset_view') : t('project.reset_india')} title={bbox ? t('project.reset_view') : t('project.reset_india')}>
        {bbox ? <Fit /> : <India />}
      </button>
    ),
    [shell, bbox, t],
  );
  useMapIntent({
    camera: cam ? {bounds: cam} : 'india',
    // the works around the corridor too, faintly (other highways, railways, metro lines, state roads)
    layers: {highways: true, metro: true, rail: true, fast: true, state: true},
    approx: 'show',
    opening: 'none',
    map: {
      variant: 'project',
      neighbours: true,
      overlay,
      overlayHover: hover,
      ariaLabel: t('list.label', {label: t('project.on_map'), text: name}),
      insets: inset ? {bottom: inset} : null,
      tools,
      popup: pick.popup,
      picked: pick.picked,
      ...pick.handlers,
      onReady: () => setReady(true),
      onError: () => setFailed(true),
    },
  });

  // ---- the fly-through
  const order = useMemo(() => {
    const u = fly?.u ?? {};
    return ticker.map((x, i) => ({...x, u: u[x.id] ?? 1, i})).sort((a, b) => a.u - b.u || a.i - b.i);
  }, [ticker, fly]);
  const idx = useMemo(() => new Map(overlay.lines.features.map((f, i) => [f.properties?.id as string, (f.id as number) ?? i])), [overlay]);

  const renderHud = useCallback(
    (k: number, cur: (typeof order)[number] | null, frac: number) => {
      const el = hud.current;
      if (!el) return;
      const n = el.querySelector<HTMLElement>('[data-n]');
      if (n) n.textContent = t('w2p.fly.ticker', {k: k, n: order.length});
      const counts: Record<string, number> = {};
      for (let i = 0; i < k; i++) {
        const s = order[i].tally;
        if (s) counts[s] = (counts[s] ?? 0) + 1;
      }
      el.querySelectorAll<HTMLElement>('[data-tally]').forEach((b) => (b.textContent = String(counts[b.dataset.tally!] ?? 0)));
      const now = el.querySelector<HTMLElement>('[data-now]');
      if (now && cur) {
        if (now.dataset.id !== cur.id) {
          now.dataset.id = cur.id;
          now.dataset.s = cur.s;
          now.querySelector('[data-label]')!.textContent = cur.label + (cur.place ? ' · ' + cur.place : '');
          now.querySelector('[data-word]')!.textContent = cur.word + (cur.drawn === 'none' ? ' · ' + t('w2p.fly.no_route') : cur.drawn === 'approx' ? ' · ' + t('w2p.fly.approx') : '');
          now.animate?.([{opacity: 0, transform: 'translateY(6px)'}, {opacity: 1, transform: 'none'}], {duration: 260, easing: 'cubic-bezier(.16,1,.3,1)'});
        }
      }
      const bar = el.querySelector<HTMLElement>('[data-bar]');
      if (bar) bar.style.transform = `scaleX(${frac.toFixed(4)})`;
    },
    [order, t],
  );

  useRawMap(
    (map: ML.Map) => {
      if (!fly || fly.path.length < 4) return;
      const path = fly.path;
      const tier = document.documentElement.dataset.tier;
      const pathAt = (u: number) => {
        const x = Math.max(0, Math.min(1, u)) * (path.length - 1);
        const i = Math.min(path.length - 2, Math.floor(x));
        const f = x - i;
        return [lerp(path[i][0], path[i + 1][0], f), lerp(path[i][1], path[i + 1][1], f)] as [number, number];
      };
      const headingAt = (u: number) => angLerp(bearingOf(pathAt(u - 0.012), pathAt(u + 0.03)), bearingOf(pathAt(u), pathAt(u + 0.06)), 0.5);
      let loop: ReturnType<typeof frameLoop> | null = null;
      let running = false;
      const setOp = (on: boolean) => {
        for (const id of OV) {
          if (!map.getLayer(id)) continue;
          map.setPaintProperty(id, 'line-opacity', on ? (['interpolate', ['linear'], ['coalesce', ['feature-state', 'lit'], 0], 0, DIM * BASE_OP[id], 1, BASE_OP[id]] as unknown as ML.ExpressionSpecification) : BASE_OP[id]);
        }
      };
      const lit = (i: number, v: number, flash = 0) => {
        try {
          map.setFeatureState({source: 'ov', id: i}, {lit: v, flash});
        } catch {}
      };
      const flashOn = () => {
        if (map.getLayer('w2-flash') || !map.getSource('ov')) return;
        map.addLayer(
          {id: 'w2-flash', type: 'line', source: 'ov', layout: {'line-cap': 'round', 'line-join': 'round'}, paint: {'line-color': cssVar('--cap'), 'line-width': widthAt(6), 'line-blur': 1.5, 'line-opacity': ['coalesce', ['feature-state', 'flash'], 0] as unknown as ML.ExpressionSpecification}},
          map.getLayer('ov-casing') ? 'ov-casing' : undefined,
        );
      };
      // 'end': the flight is over (or skipped): fly back to the whole road, flat; 'hand': the reader took the map:
      // leave the camera to them, flat again once they let go; 'yield': another control moves the camera next
      const finish = (how: 'end' | 'hand' | 'yield') => {
        if (!running) return;
        running = false;
        loop?.destroy();
        loop = null;
        setOp(false);
        if (map.getLayer('w2-flash')) map.removeLayer('w2-flash');
        try {
          map.removeFeatureState({source: 'ov'});
        } catch {}
        map.off('dragstart', onHand);
        map.off('wheel', onHand);
        map.off('touchstart', onHand);
        renderHud(order.length, order[order.length - 1] ?? null, 1);
        setPhase('done');
        if (how === 'yield') return void map.jumpTo({pitch: 0, bearing: 0});
        if (how === 'hand') {
          map.once('moveend', () => (map.getPitch() || map.getBearing()) && map.easeTo({pitch: 0, bearing: 0, duration: DUR.page, essential: true}));
          return;
        }
        if (bbox) {
          const c = map.cameraForBounds([[bbox[0], bbox[1]], [bbox[2], bbox[3]]], {padding: {top: 60, left: 50, right: 70, bottom: 30 + (card.current?.offsetHeight ?? 0)}});
          if (c) map.flyTo({center: c.center, zoom: c.zoom, bearing: 0, pitch: 0, duration: 2200, essential: true});
        }
      };
      const onHand = (e: {originalEvent?: unknown}) => {
        if (e.originalEvent) finish('hand');
      };
      const start = () => {
        if (running) return;
        running = true;
        setPhase('fly');
        try {
          sessionStorage.setItem('kch:fly:' + slug, '1');
        } catch {}
        map.stop();
        setOp(true);
        flashOn();
        for (const i of idx.values()) lit(i, 0);
        map.on('dragstart', onHand);
        map.on('wheel', onHand);
        map.on('touchstart', onHand);
        const box = map.getContainer();
        const W = box.clientWidth, H = box.clientHeight;
        const phone = W < 560;
        const lat = path[Math.floor(path.length / 2)][1];
        const degW = (phone ? 110 : 160) / 111 / Math.cos((lat * Math.PI) / 180);
        const Z = Math.min(9.2, Math.max(6.2, Math.log2((W * 360) / (degW * 512))));
        const P = tier === 'high' ? 52 : 38;
        const from = {center: map.getCenter().toArray() as [number, number], zoom: map.getZoom(), pitch: map.getPitch(), bearing: map.getBearing()};
        const A = 2.2;
        const D = Math.min(22, Math.max(10, fly.km / 70));
        const end = A + D;
        let tt = 0;
        let k = 0;
        const fades = new Map<number, number>();
        renderHud(0, null, 0);
        loop = frameLoop(
          (dt) => {
            tt += dt;
            const u = ease.inOut(seg(tt, A, end));
            // the camera
            const look = pathAt(u + 0.02);
            const brg = headingAt(u);
            if (tt < A) {
              const w = ease.inOut(seg(tt, 0, A));
              const to = {center: pathAt(0.02), zoom: Z, pitch: P, bearing: headingAt(0)};
              map.jumpTo({center: [lerp(from.center[0], to.center[0], w), lerp(from.center[1], to.center[1], w)], zoom: lerp(from.zoom, to.zoom, w) - 0.9 * Math.sin(Math.PI * w), pitch: lerp(from.pitch, to.pitch, w), bearing: angLerp(from.bearing, to.bearing, w)});
            } else {
              map.jumpTo({center: look, zoom: Z + 0.12 * Math.sin(Math.PI * u), pitch: P, bearing: brg});
            }
            // packages light as they are passed
            while (k < order.length && (order[k].u <= u + 0.005 || tt >= end)) {
              const p = order[k];
              const i = idx.get(p.id);
              if (i !== undefined && p.drawn !== 'none') fades.set(i, tt);
              k++;
              renderHud(k, p, u);
            }
            // each package lights in its status colour with a short NH-yellow flash as it is passed
            for (const [i, t0] of fades) {
              const v = Math.min(1, (tt - t0) / (DUR.page / 1000));
              const fl = Math.max(0, 1 - (tt - t0) / (DUR.count / 1000)) * 0.85;
              lit(i, v, fl);
              if (v >= 1 && fl <= 0) fades.delete(i);
            }
            const bar = hud.current?.querySelector<HTMLElement>('[data-bar]');
            if (bar) bar.style.transform = `scaleX(${u.toFixed(4)})`;
            if (tt < end + 0.5 || fades.size) return true;
            finish('end');
            return false;
          },
          {el: box, fps: tier === 'high' ? 60 : 30},
        );
        loop.wake();
      };
      // "Fly the route": on phones the sheet comes back to rest first, so the map's band is in view (shell.md)
      flyRef.current = {start: () => void revealMap().then(start), stop: () => finish('yield'), skip: () => finish('end')};
      // once per tab per corridor, when the camera has reached the corridor
      let seen = false;
      try {
        seen = sessionStorage.getItem('kch:fly:' + slug) === '1';
      } catch {}
      let timer = 0;
      // the once-per-tab flight waits until the map's band is in view (phones: the sheet at rest), never moving the page
      const whenSeen = () => {
        if (!mapCovered()) return start();
        const onScroll = () => {
          if (mapCovered()) return;
          removeEventListener('scroll', onScroll);
          start();
        };
        addEventListener('scroll', onScroll, {passive: true});
        unseen = () => removeEventListener('scroll', onScroll);
      };
      let unseen = () => {};
      if (motionAllowed() && !seen) {
        const go = () => (timer = window.setTimeout(whenSeen, 500));
        const wait = () => (map.isMoving() ? map.once('moveend', go) : go());
        timer = window.setTimeout(wait, 1200);
      }
      return () => {
        clearTimeout(timer);
        unseen();
        finish('yield');
        flyRef.current = null;
      };
    },
    [fly, order, idx, slug, bbox, renderHud],
  );

  return (
    <MapSlot className="proj-map w2-map">
      <div className="map-legend w2-legend">
        {legend.map((l, i) => (
          <span key={i} className="legend-pill">
            <svg width="22" height="8" viewBox="0 0 22 8" aria-hidden="true">
              <line x1="2" y1="4" x2="20" y2="4" stroke={l.colour ?? 'var(--ink)'} strokeWidth={l.kind === 'approx' ? 2 : 3} strokeLinecap="round" strokeOpacity={l.kind === 'approx' ? 0.75 : 1} strokeDasharray={l.kind === 'approx' ? '1.6 3' : undefined} />
            </svg>
            {l.label}
          </span>
        ))}
      </div>
      <div ref={card} className="w2-hud" data-phase={phase} data-fly={canFly ? 'true' : undefined}>
        <div ref={hud} className="w2-hud-live" aria-hidden="true">
          <p className="w2-hud-top">
            <span className="lm-tag" data-n>
              {t('w2p.fly.ticker', {k: order.length, n: order.length})}
            </span>
            <span className="w2-hud-track">
              <span data-bar />
            </span>
          </p>
          <p className="w2-hud-now" data-now>
            <b data-label />
            <span data-word />
          </p>
          <ul className="w2-hud-tally">
            {tallyKeys.map(([k, label]) => (
              <li key={k} data-k={k}>
                <b data-tally={k}>{order.filter((x) => x.tally === k).length}</b> {label}
              </li>
            ))}
          </ul>
        </div>
        <div className="w2-hud-end">
          <p className="w2-hud-count">{summary.count}</p>
          <p className="w2-hud-rollup">{summary.rollup}</p>
          {summary.due ? <p className="w2-hud-due">{summary.due}</p> : null}
          {summary.cost ? <p className="w2-hud-cost">{summary.cost}</p> : null}
        </div>
        {canFly ? (
          <div className="w2-hud-ctl">
            {phase === 'fly' ? (
              <button type="button" className="w2-hud-btn" onClick={() => flyRef.current?.skip()}>
                {t('w2p.fly.skip')}
              </button>
            ) : (
              <button type="button" className="w2-hud-btn" onClick={() => flyRef.current?.start()} disabled={!ready}>
                <Reset />
                {t('w2p.fly.play')}
              </button>
            )}
          </div>
        ) : null}
      </div>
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
    </MapSlot>
  );
}
