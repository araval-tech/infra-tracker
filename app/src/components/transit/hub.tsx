'use client';
// The national overview on /metro/ and /rail/ (wave 2): a list of cities or states beside the shell's map. Pointing at
// a row (or focusing it, or tapping its pin on a phone) eases the camera to that city or state; the list is plain
// links and works without the map. On the map, a tapped line opens its panel (components/shell/panel.tsx) with its
// own address, as on the home page; a station opens its small card.
import {useEffect, useRef, useState} from 'react';
import {MapSlot, useMapIntent, useShell} from '../shell/map-shell';
import {useT} from '../i18n-client';
import type {MapApi, PickInfo, Picked} from '../map/india-map';
import {CardShell, StationCard} from '../map/map-cards';
import {loadSearch, type Prepared} from '../search/search-index';
import type {PanelTarget} from '../shell/panel';
import {India, Pin} from '../icons';
import Link from '../link';
import {prefersReduced} from '@/lib/motion';
import './transit.css';

type BBox = [number, number, number, number];
export type HubRow = {key: string; name: string; href: string | null; bbox: BBox | null; meta: string; late: string | null; state?: string | null};

export function HubOverview({kind, rows, label, hint}: {kind: 'metro' | 'rail'; rows: HubRow[]; label: string; hint: string}) {
  const t = useT();
  const shell = useShell();
  const [focus, setFocus] = useState<HubRow | null>(null);
  const [ready, setReady] = useState(false);
  const [failed, setFailed] = useState(false);
  const [api, setApi] = useState<MapApi | null>(null);
  const [picked, setPicked] = useState<Picked | null>(null);
  const [station, setStation] = useState<PickInfo | null>(null);
  const [ix, setIx] = useState<Prepared | null>(null);
  const timer = useRef(0);
  const slot = useRef<HTMLDivElement>(null);

  // hover moves the camera only after the pointer rests a moment, so sweeping down the list is not a ride
  const aim = (r: HubRow | null, now = false) => {
    clearTimeout(timer.current);
    if (r && !r.bbox) return;
    if (now) setFocus(r);
    else timer.current = window.setTimeout(() => setFocus(r), 240);
  };
  useEffect(() => () => clearTimeout(timer.current), []);

  const closeCard = () => {
    setPicked(null);
    setStation(null);
  };
  const pageOf = (index: Prepared, target: PanelTarget) => (target.kind === 'metro' ? index.metro?.find((m) => m[0] === target.id)?.[4] : index.rail?.[index.railById.get(target.id) ?? -1]?.[4]);
  const openLine = (target: PanelTarget) => {
    closeCard();
    if (!shell) return;
    if (ix) return shell.panel.open(target, {page: pageOf(ix, target) ? 1 : 0});
    shell.panel.open(target, {});
    loadSearch(t.locale)
      .then((index) => {
        setIx(index);
        if (pageOf(index, target)) shell.panel.open(target, {page: 1});
      })
      .catch(() => {});
  };

  useMapIntent({
    camera: focus?.bbox ? {bounds: focus.bbox} : 'india',
    layers: kind === 'metro' ? {highways: false, metro: true, fast: true} : {highways: false, rail: true, fast: true},
    opening: 'none',
    map: {
      variant: 'home',
      highlightState: kind === 'rail' ? focus?.state ?? null : null,
      pinLabel: kind === 'rail' && focus?.state ? 's:' + focus.state : null,
      stationLabels: kind === 'metro' ? 'zoom' : null,
      ariaLabel: label,
      onApi: setApi,
      onReady: () => setReady(true),
      onError: () => setFailed(true),
      popup: station ? (
        <CardShell onClose={closeCard} t={t}>
          <StationCard info={station} t={t} />
        </CardShell>
      ) : null,
      picked,
      onClosePopup: closeCard,
      onPick: () => closeCard(),
      onPickOther: (info, at) => {
        if (!info) return closeCard();
        if (info.kind === 'metro' || info.kind === 'rail') return openLine({kind: info.kind, id: info.id});
        if (info.kind === 'station' && at) {
          setStation(info);
          setPicked({id: info.id, kind: 'station', at});
        }
      },
      tools: (
        <button type="button" className="map-tool" onClick={() => (focus ? aim(null, true) : api?.fit(null))} aria-label={t('search.back')} title={t('search.back')}>
          <India />
        </button>
      ),
    },
  });

  return (
    <div className="w2t-hub">
      <div className="w2t-hub-map" ref={slot}>
        <MapSlot className="w2t-hubslot">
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
          {focus && ready ? (
            <p className="place-pill w2t-hub-pill">
              <Pin />
              <span>{focus.name}</span>
            </p>
          ) : null}
        </MapSlot>
      </div>
      <div className="w2t-hub-list">
        <p className="w2t-hub-hint">{hint}</p>
        <ul className="w2t-rows" onMouseLeave={() => clearTimeout(timer.current)}>
          {rows.map((r) => (
            <li key={r.key} data-on={focus?.key === r.key ? 'true' : undefined} onMouseEnter={() => aim(r)} onFocus={() => aim(r, true)}>
              {r.href ? (
                <Link prefetch={false} className="w2t-row" href={r.href}>
                  <span className="w2t-row-name">{r.name}</span>
                  <span className="w2t-row-meta">
                    {r.meta}
                    {r.late ? <span className="w2t-row-late">{t('list.dot')}{r.late}</span> : null}
                  </span>
                </Link>
              ) : (
                <span className="w2t-row">
                  <span className="w2t-row-name">{r.name}</span>
                  <span className="w2t-row-meta">{r.meta}</span>
                </span>
              )}
              {r.bbox ? (
                <button
                  type="button"
                  className="w2t-row-pin"
                  aria-label={t('w2t.hub.show_on_map', {name: r.name})}
                  title={t('w2t.hub.show_on_map', {name: r.name})}
                  aria-pressed={focus?.key === r.key}
                  onClick={() => {
                    aim(r, true);
                    // phones: the map sits above the list; bring it into view
                    if (matchMedia('(max-width: 1023px)').matches) slot.current?.scrollIntoView({behavior: prefersReduced() ? 'auto' : 'smooth', block: 'start'});
                  }}
                >
                  <Pin />
                </button>
              ) : null}
            </li>
          ))}
        </ul>
      </div>
    </div>
  );
}
