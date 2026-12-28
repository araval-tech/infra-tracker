'use client';
// The NH, state and state-road list pages on the living map: the camera fits the road (or the state), its projects
// draw themselves in along their lines by status while the counts in the column tick up, then the projects stay lit
// over the dimmed national picture; a list row lights its line. Low tier and reduced motion: the camera is simply
// there, the lines lit, the numbers final. Only published routes are drawn (the national rule).
import {useEffect, useMemo, useRef, useState} from 'react';
import type * as ML from 'maplibre-gl';
import {previousCamera} from '@/lib/camera';
import {DUR, ease, frameLoop, seg} from '@/lib/motion';
import {useT} from '../i18n-client';
import {MapSlot, useMapIntent, useShell} from '../shell/map-shell';
import {useMapPick} from '../project/overlay-map';
import {Counter} from '../counter';
import {StatusIcon, Fit, India} from '../icons';
import type {StatusKey} from '@/lib/status';
import {cssVar, useRawMap, widthAt} from './map-hooks';
import {motionAllowed} from './use-play';

type BBox = [number, number, number, number];
const STATUS_VARS = ['--late', '--ontime', '--open', '--done', '--notstarted', '--notstarted-2', '--notstarted', '--notstarted-2', '--done'];

export type TallyItem = {key: string; label: string; n: number; s?: StatusKey};

/** The page's counts on the map, as its key: each status with its line swatch, ticking up as the lines draw. */
function Tally({items, label, run, reduced, onSize}: {items: TallyItem[]; label: string; run: boolean; reduced: boolean; onSize: (h: number) => void}) {
  const ref = useRef<HTMLDivElement | null>(null);
  // the camera's fits keep the road clear of this card
  useEffect(() => {
    const el = ref.current;
    if (!el || typeof ResizeObserver === 'undefined') return;
    const ro = new ResizeObserver(() => onSize(Math.round(el.offsetHeight + 10)));
    ro.observe(el);
    return () => ro.disconnect();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);
  return (
    <div ref={ref} className="w2-ntally" role="group" aria-label={label} data-slot="tally">
      <ul>
        {items.map((x) => (
          <li key={x.key} data-s={x.s}>
            {x.s ? <i className="w2-sw" data-s={x.s} aria-hidden="true" /> : null}
            <b>
              <Counter value={x.n} run={run} reduced={reduced} hero />
            </b>
            <span>
              {x.s === 'uc_late' ? <StatusIcon s="uc_late" className="w2-tally-icon" /> : null}
              {x.label}
            </span>
          </li>
        ))}
      </ul>
    </div>
  );
}

export function NhLive({ids, bbox, name, layers = 'roads', tally, tallyLabel}: {ids: string[]; bbox: BBox | null; name: string; layers?: 'roads' | 'state'; tally?: TallyItem[]; tallyLabel?: string}) {
  const t = useT();
  const shell = useShell();
  const pick = useMapPick(t);
  const [cam, setCam] = useState<BBox | null>(null);
  const [lit, setLit] = useState<string[] | null>(null);
  const [ready, setReady] = useState(false);
  const [run, setRun] = useState(false);
  const [reduced, setReduced] = useState(false);
  const [inset, setInset] = useState(0);
  const animate = useRef(false);
  // the numbers start when the lines start drawing (or at once without motion; or after a while if the map never draws)
  const startCounts = () => setRun(true);
  useEffect(() => {
    animate.current = motionAllowed();
    const prev = previousCamera();
    if (bbox && ((prev && !prev.samePage) || !animate.current)) setCam(bbox);
    setReduced(!animate.current);
    if (!animate.current) {
      setLit(ids);
      setRun(true);
    }
    const id = setTimeout(() => setRun(true), 5000);
    return () => clearTimeout(id);
  }, [bbox, ids]);
  useEffect(() => {
    if (!ready || !bbox || cam) return;
    const id = setTimeout(() => setCam(bbox), 400);
    return () => clearTimeout(id);
  }, [ready, bbox, cam]);
  const tools = useMemo(
    () => (
      <button type="button" className="map-tool" onClick={() => shell?.api()?.fit(bbox)} aria-label={bbox ? t('project.reset_view') : t('project.reset_india')} title={bbox ? t('project.reset_view') : t('project.reset_india')}>
        {bbox ? <Fit /> : <India />}
      </button>
    ),
    [shell, bbox, t],
  );
  useMapIntent({
    camera: cam ? {bounds: cam} : 'india',
    highlight: layers === 'state' ? null : lit ?? [],
    layers: layers === 'state' ? {highways: true, metro: false, rail: false, fast: false, state: true} : {highways: true, metro: true, rail: true, fast: true, state: true},
    approx: 'hide',
    opening: 'none',
    map: {
      variant: 'project',
      neighbours: layers !== 'state',
      ariaLabel: t('list.label', {label: t('project.on_map'), text: name}),
      insets: inset ? {bottom: inset} : null,
      tools,
      popup: pick.popup,
      picked: pick.picked,
      ...pick.handlers,
      onReady: () => setReady(true),
      onError: () => setRun(true),
    },
  });
  // the draw-in: one line layer per status over this page's projects, each line revealed along its length
  useRawMap(
    (map: ML.Map) => {
      if (!animate.current || layers === 'state' || !ids.length || !map.getSource('projects')) {
        setLit(ids);
        startCounts();
        return;
      }
      const made: string[] = [];
      for (let i = 0; i < STATUS_VARS.length; i++) {
        const id = 'w2-draw-' + i;
        map.addLayer({
          id,
          type: 'line',
          source: 'projects',
          filter: ['all', ['!=', ['geometry-type'], 'Point'], ['==', ['get', 's'], i], ['in', ['get', 'id'], ['literal', ids]]] as unknown as ML.FilterSpecification,
          layout: {'line-cap': 'round', 'line-join': 'round'},
          paint: {'line-width': widthAt(i === 0 ? 2.8 : 2.2), 'line-gradient': ['step', ['line-progress'], cssVar(STATUS_VARS[i]), 0.0001, 'rgba(0,0,0,0)'] as unknown as ML.ExpressionSpecification},
        });
        made.push(id);
      }
      let tt = 0;
      const set = (k: number) => {
        for (let i = 0; i < made.length; i++) {
          const c = cssVar(STATUS_VARS[i]);
          map.setPaintProperty(made[i], 'line-gradient', (k >= 1 ? ['interpolate', ['linear'], ['line-progress'], 0, c, 1, c] : ['step', ['line-progress'], c, Math.max(k, 1e-4), 'rgba(0,0,0,0)']) as unknown as ML.ExpressionSpecification);
        }
      };
      const loop = frameLoop(
        (dt) => {
          tt += dt;
          set(ease.out(seg(tt, 0, DUR.flight / 1000)));
          if (tt < DUR.flight / 1000 + 0.05) return true;
          setLit(ids);
          setTimeout(() => {
            for (const id of made) if (map.getLayer(id)) map.removeLayer(id);
          }, 250);
          return false;
        },
        {el: map.getContainer(), fps: 30},
      );
      const go = () => {
        startCounts();
        loop.wake();
      };
      const wait = () => (map.isMoving() ? map.once('moveend', go) : go());
      const timer = setTimeout(wait, 900);
      return () => {
        clearTimeout(timer);
        loop.destroy();
        for (const id of made) if (map.getLayer(id)) map.removeLayer(id);
      };
    },
    [ids.join(','), layers],
  );
  return (
    <MapSlot className="proj-map w2-map">
      {tally?.length ? <Tally items={tally} label={tallyLabel ?? name} run={run} reduced={reduced} onSize={setInset} /> : null}
      {!ready ? (
        <p className="map-loading" role="status">
          {t('home.map_loading')}
        </p>
      ) : null}
    </MapSlot>
  );
}
