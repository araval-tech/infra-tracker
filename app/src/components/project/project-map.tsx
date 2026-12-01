'use client';
import {useEffect, useState} from 'react';
import dynamic from 'next/dynamic';
import {previousCamera} from '@/lib/camera';
import {useReducedMotion} from 'motion/react';
import type {Geometry} from '@/lib/model';
import {useT} from '../i18n-client';
import type {MapApi} from '../map/india-map';
import {Fit, India} from '../icons';
import {useMapPick} from './overlay-map';

const IndiaMap = dynamic(() => import('../map/india-map'), {ssr: false});

/** The route highlighted, with a camera flight from India down to it (a jump cut under reduced motion). Tapping a
 *  neighbouring road opens its card next to it. */
export function ProjectMap({geometry, bbox, approximate, name}: {geometry: Geometry | null; bbox: [number, number, number, number] | null; approximate: boolean; name: string}) {
  const t = useT();
  const reduced = !!useReducedMotion();
  const [mounted, setMounted] = useState(false);
  const [ready, setReady] = useState(false);
  const [failed, setFailed] = useState(false);
  const [target, setTarget] = useState<[number, number, number, number] | null>(null);
  const [api, setApi] = useState<MapApi | null>(null);
  // a tap on a neighbouring road opens its card, as on the home and corridor maps
  const pick = useMapPick(t);
  useEffect(() => {
    // arriving from another page's map: start at its camera and fly straight to the route (no stop at India)
    const prev = previousCamera();
    if (prev && !prev.samePage && bbox) setTarget(bbox);
    setMounted(true);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);
  useEffect(() => {
    if (!ready || !bbox) return;
    // let the reader see India first, then fly to the route
    const id = setTimeout(() => setTarget(bbox), reduced ? 0 : 450);
    return () => clearTimeout(id);
  }, [ready, bbox, reduced]);
  return (
    <>
      <div className="map-legend">
        <span className="legend-pill">
          <svg width="22" height="8" viewBox="0 0 22 8" aria-hidden="true">
            <line x1="2" y1="4" x2="20" y2="4" stroke="var(--cap)" strokeWidth="6" strokeLinecap="round" />
            <line x1="2" y1="4" x2="20" y2="4" stroke="var(--ink)" strokeWidth="2" strokeLinecap="round" strokeDasharray={approximate ? '3 2.5' : undefined} />
          </svg>
          {approximate ? t('project.approx_route') : t('project.on_map')}
        </span>
      </div>
      {mounted && !failed ? (
        <IndiaMap
          variant="project"
          vtName="map"
          cue={null}
          focusIds={null}
          selected={geometry ? {geometry, approximate} : null}
          fitTo={target}
          intro={false}
          reduced={reduced}
          ariaLabel={t('list.label', {label: t('project.on_map'), text: name})}
          onApi={setApi}
          popup={pick.popup}
          picked={pick.picked}
          {...pick.handlers}
          tools={
            <button type="button" className="map-tool" onClick={() => api?.fit(bbox)} aria-label={bbox ? t('project.reset_view') : t('project.reset_india')} title={bbox ? t('project.reset_view') : t('project.reset_india')}>
              {bbox ? <Fit /> : <India />}
            </button>
          }
          onReady={() => setReady(true)}
          onError={() => setFailed(true)}
        />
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
    </>
  );
}
