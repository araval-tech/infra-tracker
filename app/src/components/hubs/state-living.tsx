'use client';
// A state's hub on the living map (/state/<slug>/, wave 2). The shell's one map (components/shell/map-shell.tsx)
// frames the state, lights its edges and its highway routes (the rest of India steps back), and the routes draw
// themselves in. The page's highway list has filters and a search box and works without the map; pointing at a row
// (or focusing it) lights its route, the pin button opens its panel over the map, a tapped route opens its panel.
import {createContext, useContext, useEffect, useMemo, useRef, useState} from 'react';
import {MapSlot, useMapIntent, useShell, useOpenPanel} from '../shell/map-shell';
import type {MapApi, PickInfo} from '../map/india-map';
import {useT} from '../i18n-client';
import {num, daySpan} from '@/i18n';
import {latinless} from '../frame/list-bar';
import {StatusIcon, Pin, Fit} from '../icons';
import {isBuilding, isLate, type StatusKey} from '@/lib/status';

type BBox = [number, number, number, number];
type Ctx = {hover: (id: string | null) => void; locate: (id: string) => void};
const HubMap = createContext<Ctx | null>(null);

/** Owns the page's map intent: the state's box, its routes lit, the row being pointed at. */
export function StateMapProvider({bbox, state, ids, children}: {bbox: BBox | null; state: string; ids: string[]; children: React.ReactNode}) {
  const t = useT();
  const shell = useShell();
  const panel = useOpenPanel();
  const [hoverId, setHoverId] = useState<string | null>(null);
  const [api, setApi] = useState<MapApi | null>(null);
  const drawn = useRef(false);
  const open = (kind: 'project' | 'metro' | 'rail', id: string) => shell?.panel.open({kind, id}, {page: 1});
  const ctx = useMemo<Ctx>(
    () => ({
      hover: setHoverId,
      locate: (id) => {
        // phones: the map sits above the list; bring it into view first so the reader sees the route light up
        const slot = document.querySelector('.sh-map');
        if (slot && matchMedia('(max-width: 1023px)').matches) {
          const r = slot.getBoundingClientRect();
          if (r.bottom < 80 || r.top > innerHeight * 0.5) scrollTo({top: scrollY + r.top - 64, behavior: matchMedia('(prefers-reduced-motion: reduce)').matches ? 'auto' : 'smooth'});
        }
        open('project', id);
      },
    }),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [shell],
  );
  useMapIntent({
    camera: bbox ? {bounds: bbox} : 'india',
    highlight: ids,
    layers: {roads: true, expressways: true, metro: true, rail: true, fast: true},
    approx: 'hide',
    opening: 'none',
    map: {
      variant: 'home',
      hoverId,
      highlightState: state,
      pinLabel: 's:' + state,
      ariaLabel: t('w2h.sh.map_label', {state}),
      onPick: (id) => {
        if (id) open('project', id);
        else if (panel) shell?.panel.close();
      },
      onPickOther: (info: PickInfo | null) => {
        if (info && (info.kind === 'metro' || info.kind === 'rail')) open(info.kind, info.id);
      },
      onApi: (a) => {
        setApi(a);
        // the routes draw in once, as the camera arrives (nothing under reduced motion or on the low tier)
        if (!drawn.current) {
          drawn.current = true;
          a.drawIn?.();
        }
      },
      tools: (
        <button type="button" className="map-tool" onClick={() => api?.fit(bbox)} aria-label={t('w2h.sh.fit', {state})} title={t('w2h.sh.fit', {state})}>
          <Fit />
        </button>
      ),
    },
  });
  return <HubMap.Provider value={ctx}>{children}</HubMap.Provider>;
}

/** Where the map sits on the page (states.css: a band on phones, the right half held in view on wide screens). */
export function StateMapSlot() {
  return <MapSlot className="sh-map proj-map" />;
}

/** m: 1 when the map draws its route (the pin button lights it), 0 when no route is published */
/** w: not a construction contract (m maintenance, s safety, o other; contract 2.22): never counted as being built or
 *  late (lib/status.ts isBuilding) */
export type HwRow = {id: string; title: string; s: StatusKey; km: number | null; d: string | null; ld: number | null; nh: string[]; href: string | null; m: 0 | 1; w?: 'm' | 's' | 'o' | null};
type Filter = 'built' | 'late' | 'open' | 'not_started' | 'done' | 'all';
const MATCH: Record<Filter, (s: StatusKey, w?: string | null) => boolean> = {
  built: (s, w) => isBuilding(s, w) || (s === 'work_done' && !w),
  late: (s, w) => isLate(s, w),
  open: (s) => s === 'open_pending',
  not_started: (s) => s === 'awarded' || s === 'approved',
  done: (s) => s === 'completed',
  all: () => true,
};
const ORDER: StatusKey[] = ['uc_late', 'uc_on_time', 'work_done', 'open_pending', 'awarded', 'approved', 'terminated', 'completed', 'unknown'];
const PAGE = 15;
const norm = (s: string) => s.toLowerCase().normalize('NFKD').replace(/[̀-ͯ]/g, '').replace(/[^\p{L}\p{N}]+/gu, ' ').trim();

/** The state's national highway projects: filter chips (with counts), a search box, rows that light their route. */
export function StateHighways({rows}: {rows: HwRow[]}) {
  const t = useT();
  const map = useContext(HubMap);
  const counts = useMemo(() => Object.fromEntries((Object.keys(MATCH) as Filter[]).map((f) => [f, rows.filter((r) => MATCH[f](r.s, r.w)).length])) as Record<Filter, number>, [rows]);
  const [filter, setFilter] = useState<Filter>(counts.built ? 'built' : 'all');
  const [q, setQ] = useState('');
  const [shown, setShown] = useState(PAGE);
  useEffect(() => setShown(PAGE), [filter, q]);
  const needle = norm(q);
  const list = useMemo(
    () =>
      rows
        .filter((r) => MATCH[filter](r.s, r.w) && (!needle || norm([r.title, r.d ?? '', ...r.nh.map((n) => 'nh ' + n + ' nh' + n)].join(' ')).includes(needle)))
        .sort((a, b) => ORDER.indexOf(a.s) - ORDER.indexOf(b.s) || (b.ld ?? 0) - (a.ld ?? 0) || a.title.localeCompare(b.title)),
    [rows, filter, needle],
  );
  const chips = (['built', 'late', 'open', 'not_started', 'done', 'all'] as Filter[]).filter((f) => counts[f] > 0 && (f !== 'all' || counts.all !== counts.built));
  const clear = () => {
    setQ('');
    setFilter('all');
  };
  return (
    <div className="sh-hw" data-slot="state-highways">
      <div className="hb-tools">
        <div className="hb-chips" role="group" aria-label={t('w2h.sh.filter_label')}>
          {chips.map((f) => (
            <button key={f} type="button" className="hb-chip" aria-pressed={filter === f} onClick={() => setFilter(f)} data-filter={f}>
              {t('w2h.sh.f_' + f)} <span className="count">{num(counts[f])}</span>
            </button>
          ))}
        </div>
        <input className="hb-input" type="search" value={q} onChange={(e) => setQ(e.target.value)} placeholder={t('w2h.sh.search_ph')} aria-label={t('w2h.sh.search_label')} data-slot="state-hw-search" />
      </div>
      <p className="hb-count" role="status" data-slot="state-hw-count">
        {t('w2h.sh.count', {n: list.length, shown: num(Math.min(shown, list.length))})}
      </p>
      {list.length ? (
        <ul className="sh-list" onPointerLeave={() => map?.hover(null)}>
          {list.slice(0, shown).map((r) => (
            <li key={r.id} data-s={r.s} onPointerEnter={(e) => e.pointerType === 'mouse' && map?.hover(r.m ? r.id : null)}>
              {/* a record only a register lists has no page: the same row, not a link */}
              <a className="sh-row" href={r.href ?? undefined} onFocus={() => map?.hover(r.m ? r.id : null)} onBlur={() => map?.hover(null)}>
                <span className="sh-name" data-vt-title="">
                  {r.title}
                </span>
                <span className="sh-meta">
                  <span className={'sh-st' + (isLate(r.s, r.w) ? ' is-late' : '')}>
                    <StatusIcon s={r.s} />
                    {t('status_short.' + r.s)}
                  </span>
                  {r.w ? <span data-slot="hw-work">{t('wc.' + ({m: 'maintenance', s: 'safety', o: 'other'} as const)[r.w])}</span> : null}
                  {isLate(r.s, r.w) && r.ld ? <span className="is-late">{t('hub.late_by', {duration: daySpan(t, r.ld, 'obl')})}</span> : null}
                  {r.km ? <span>{t('browse.km', {km: num(r.km, r.km % 1 ? 1 : 0)})}</span> : null}
                  {r.d ? <span>{r.d}</span> : null}
                  {r.href ? null : <span>{t('browse.register_only')}</span>}
                </span>
              </a>
              {map && r.m ? (
                <button type="button" className="sh-locate" onClick={() => map.locate(r.id)} aria-label={t('w2h.sh.locate', {name: r.title})} title={t('w2h.sh.locate', {name: r.title})}>
                  <Pin />
                </button>
              ) : (
                <span className="sh-noroute" title={t('panel.no_route')} aria-hidden="true" />
              )}
            </li>
          ))}
        </ul>
      ) : (
        <div className="hb-empty" data-slot="state-hw-empty">
          <strong>{latinless(q) ? t('i18n.search_latin') : t('w2h.sh.none', {q: q.trim()})}</strong>
          <button type="button" className="hb-clear" onClick={clear}>
            {t('frame.list.clear')}
          </button>
        </div>
      )}
      {list.length > shown ? (
        <button type="button" className="more-btn" onClick={() => setShown((n) => n + PAGE * 2)}>
          {t('search.more', {n: Math.min(PAGE * 2, list.length - shown)})}
        </button>
      ) : null}
    </div>
  );
}
