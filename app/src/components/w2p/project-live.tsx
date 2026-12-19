'use client';
// The project page's view of the living map (components/shell/map-shell.tsx): the route lit in NH yellow with its
// end towns, the camera flown in from the last page's view (or from India on a first visit), neighbouring roads
// tappable for their cards. While work is under way, NHAI's work-done share fills the route from its start and the
// rest stays a faint dashed ghost; the legend says the fill shows the share, not where on the road the work is.
// Low tier: no flight, no fill animation (the fill is simply there); reduced motion: jump cuts, the fill at once.
import {useEffect, useMemo, useState} from 'react';
import type * as ML from 'maplibre-gl';
import type {Geometry} from '@/lib/model';
import type {StatusKey} from '@/lib/status';
import {previousCamera} from '@/lib/camera';
import {DUR, ease, frameLoop, seg} from '@/lib/motion';
import {useT} from '../i18n-client';
import {MapSlot, useMapIntent, useShell} from '../shell/map-shell';
import {useMapPick} from '../project/overlay-map';
import {Fit, India} from '../icons';
import {cssVar, multi, onThemeChange, sliceLines, useRawMap, widthAt} from './map-hooks';
import {motionAllowed} from './use-play';

type BBox = [number, number, number, number];
const FILL_COLOUR: Partial<Record<StatusKey, string>> = {uc_late: '--late', uc_on_time: '--ontime', terminated: '--done', unknown: '--ink-2'};

export function ProjectLive({geometry, bbox, approximate, name, fill, className}: {geometry: Geometry | null; bbox: BBox | null; approximate: boolean; name: string; fill: {pct: number; s: StatusKey} | null; className?: string}) {
  const t = useT();
  const shell = useShell();
  const pick = useMapPick(t);
  const [cam, setCam] = useState<BBox | null>(null);
  const [ready, setReady] = useState(false);
  const [failed, setFailed] = useState(false);
  // a direct visit shows India for a beat, then flies to the route; from another page's map it flies straight there
  useEffect(() => {
    const prev = previousCamera();
    if (!bbox) return;
    if ((prev && !prev.samePage) || !motionAllowed()) setCam(bbox);
  }, [bbox]);
  useEffect(() => {
    if (!ready || !bbox || cam) return;
    const id = setTimeout(() => setCam(bbox), 450);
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
    // the works around it too, faintly: the corridor's other packages, other highways, railways, metro lines
    layers: {highways: true, metro: true, rail: true, fast: true, state: true},
    approx: 'show',
    opening: 'none',
    map: {
      variant: 'project',
      neighbours: true,
      selected: geometry ? {geometry, approximate} : null,
      ariaLabel: t('list.label', {label: t('project.on_map'), text: name}),
      tools,
      popup: pick.popup,
      picked: pick.picked,
      ...pick.handlers,
      onReady: () => setReady(true),
      onError: () => setFailed(true),
    },
  });

  // ---- the work-done fill on the route (mid and high tiers animate it once the camera has arrived)
  const parts = useMemo(() => (!geometry || geometry.type === 'Point' ? null : geometry.type === 'LineString' ? [geometry.coordinates] : geometry.coordinates), [geometry]);
  useRawMap(
    (map: ML.Map) => {
      if (!fill || !parts || approximate) return;
      const colour = () => cssVar(FILL_COLOUR[fill.s] ?? '--ink');
      const [done0, rest0] = sliceLines(parts, fill.pct / 100);
      map.addSource('w2-rest', {type: 'geojson', data: multi(rest0)});
      map.addSource('w2-done', {type: 'geojson', data: multi(done0)});
      const before = map.getLayer('sel-pt') ? 'sel-pt' : undefined;
      map.addLayer({id: 'w2-rest', type: 'line', source: 'w2-rest', layout: {'line-join': 'round'}, paint: {'line-color': colour(), 'line-width': widthAt(2.2), 'line-opacity': 0.5, 'line-dasharray': [1.2, 1.4]}}, before);
      map.addLayer({id: 'w2-done', type: 'line', source: 'w2-done', layout: {'line-join': 'round', 'line-cap': 'round'}, paint: {'line-color': colour(), 'line-width': widthAt(3.2)}}, before);
      // the selected line steps back under the fill: the ghost is the rest, not the ink line
      const selOp = map.getLayer('sel-line') ? map.getPaintProperty('sel-line', 'line-opacity') : undefined;
      if (map.getLayer('sel-line')) map.setPaintProperty('sel-line', 'line-opacity', 0.22);
      const set = (k: number) => {
        const [d, r] = sliceLines(parts, (fill.pct / 100) * k);
        (map.getSource('w2-done') as ML.GeoJSONSource | undefined)?.setData(multi(d));
        (map.getSource('w2-rest') as ML.GeoJSONSource | undefined)?.setData(multi(r));
      };
      const off = onThemeChange(() => {
        if (map.getLayer('w2-done')) map.setPaintProperty('w2-done', 'line-color', colour());
        if (map.getLayer('w2-rest')) map.setPaintProperty('w2-rest', 'line-color', colour());
      });
      let loop: ReturnType<typeof frameLoop> | null = null;
      if (motionAllowed()) {
        set(0);
        let tt = -0.2;
        loop = frameLoop(
          (dt) => {
            tt += dt;
            set(ease.inOut(seg(tt, 0, DUR.flight / 1000)));
            return tt < DUR.flight / 1000 + 0.05;
          },
          {el: map.getContainer(), fps: 30},
        );
        // start once the flight to the route has landed (or now, if there is no flight)
        const go = () => loop?.wake();
        if (map.isMoving()) map.once('moveend', go);
        else setTimeout(() => (map.isMoving() ? map.once('moveend', go) : go()), 600);
      }
      return () => {
        loop?.destroy();
        off();
        for (const id of ['w2-done', 'w2-rest']) if (map.getLayer(id)) map.removeLayer(id);
        for (const id of ['w2-done', 'w2-rest']) if (map.getSource(id)) map.removeSource(id);
        if (map.getLayer('sel-line')) map.setPaintProperty('sel-line', 'line-opacity', (selOp as number | undefined) ?? 1);
      };
    },
    [fill?.pct, fill?.s, parts, approximate],
  );

  return (
    <MapSlot className={'proj-map w2-map' + (className ? ' ' + className : '')}>
      <div className="map-legend w2-legend">
        <span className="legend-pill">
          <svg width="22" height="8" viewBox="0 0 22 8" aria-hidden="true">
            <line x1="2" y1="4" x2="20" y2="4" stroke="var(--cap)" strokeWidth="6" strokeLinecap="round" />
            <line x1="2" y1="4" x2="20" y2="4" stroke="var(--ink)" strokeWidth="2" strokeLinecap="round" strokeDasharray={approximate ? '3 2.5' : undefined} />
          </svg>
          {approximate ? t('project.approx_route') : t('project.on_map')}
        </span>
        {fill && !approximate && parts ? (
          <span className="legend-pill w2-fill-pill" data-s={fill.s}>
            <svg width="22" height="8" viewBox="0 0 22 8" aria-hidden="true">
              <line x1="2" y1="4" x2="12" y2="4" strokeWidth="3" strokeLinecap="round" className="w2-pill-done" />
              <line x1="13" y1="4" x2="20" y2="4" strokeWidth="2" strokeDasharray="1.6 2" className="w2-pill-rest" />
            </svg>
            {t('w2p.fill.map')}
          </span>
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
