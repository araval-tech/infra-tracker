'use client';
// A state highway or city road record on the living map: its own line over the national picture (approximate lines
// faded and dashed), the camera flown in from the last page or from India, a tap on the line opening its card.
// The corridor page's view without the fly-through.
import {useEffect, useMemo, useState} from 'react';
import type {Overlay} from '../map/india-map';
import {previousCamera} from '@/lib/camera';
import {useT} from '../i18n-client';
import {MapSlot, useMapIntent, useShell} from '../shell/map-shell';
import {useMapPick, type LegendItem, type OverlayCard} from '../project/overlay-map';
import {Fit, India} from '../icons';
import {motionAllowed} from './use-play';

type BBox = [number, number, number, number];

export function OverlayLive({overlay, bbox, name, legend, cards}: {overlay: Overlay; bbox: BBox | null; name: string; legend: LegendItem[]; cards?: Record<string, OverlayCard>}) {
  const t = useT();
  const shell = useShell();
  const pick = useMapPick(t, cards);
  const [cam, setCam] = useState<BBox | null>(null);
  const [ready, setReady] = useState(false);
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    const prev = previousCamera();
    if (bbox && ((prev && !prev.samePage) || !motionAllowed())) setCam(bbox);
  }, [bbox]);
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
    layers: {highways: true, metro: true, rail: true, fast: true, state: true},
    approx: 'show',
    opening: 'none',
    map: {variant: 'project', neighbours: true, overlay, ariaLabel: t('list.label', {label: t('project.on_map'), text: name}), tools, popup: pick.popup, picked: pick.picked, ...pick.handlers, onReady: () => setReady(true), onError: () => setFailed(true)},
  });
  return (
    <MapSlot className="proj-map w2-map">
      <div className="map-legend w2-legend">
        {legend.map((l, i) => (
          <span key={i} className="legend-pill">
            <svg width="22" height="8" viewBox="0 0 22 8" aria-hidden="true">
              <line x1="2" y1="4" x2="20" y2="4" stroke={l.colour ?? 'var(--ink)'} strokeWidth={l.kind === 'approx' ? 2 : 3} strokeLinecap="round" strokeOpacity={l.kind === 'approx' ? 0.75 : 1} strokeDasharray={l.kind === 'approx' ? '1.6 3' : l.kind === 'dash' ? '5 3' : undefined} />
            </svg>
            {l.label}
          </span>
        ))}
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
