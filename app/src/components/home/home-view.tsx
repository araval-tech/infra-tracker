'use client';
import {useCallback, useEffect, useMemo, useRef, useState} from 'react';
import {AnimatePresence, LazyMotion, m, useReducedMotion} from 'motion/react';
const loadFeatures = () => import('../motion-features').then((m) => m.default);
import type {SearchPlace, SearchProject, Summary} from '@/lib/model';
import {CUES, STATUS_KEYS, type StatusKey} from '@/lib/status';
import {useT} from '../i18n-client';
import {date, duration, num} from '@/i18n';
import {addDays} from '@/lib/format';
import {Counter} from '../counter';
import {rich} from '../rich';
import {Swatch, Chevron, ArrowLeft, ArrowRight, Reset, India, Pin} from '../icons';
import {SearchBox} from '../search/search-box';
import {NearMe} from './near-me';
import {loadSearch, findPlace, ensureNear, ensureArea, placeTypeKey, type Prepared, type Area} from '../search/search-index';
import {ProjectCard, StretchList} from '../project-card';
import {PlaceView, PlaceHeadline, AreaSwitch, areaNote, placeItems, tally, type Item} from './place-view';
import {FollowingPanel} from '../follow/following-panel';
import type {MapApi, PickInfo, Picked} from '../map/india-map';
import Link from '@/components/link';
import {projectHref, stateHref} from '@/lib/paths';
import {CardShell, StationCard, StateRoadCard} from '../map/map-cards';
import {MapSlot, useMapIntent, useShell, useOpenPanel} from '../shell/map-shell';
import type {PanelTarget} from '../shell/panel';
import {TimeMachine} from './time-machine';
import {currentTier, type Tier} from '@/lib/tier';

type Props = {
  summary: Pick<Summary, 'as_of' | 'total' | 'counts' | 'uc_total' | 'uc_late' | 'late_median_days' | 'cue_examples' | 'cue_states' | 'sources' | 'data_mode' | 'geometry' | 'agencies' | 'older' | 'older_years' | 'late_caveat' | 'excluded' | 'with_status' | 'other_work' | 'official_uc'> & {
    metro?: {building: number; building_late: number; drawn: number; lines: number; caveat: string | null; by_status?: Record<string, number>; not_drawn?: number; as_of?: string} | null;
    rail?: {projects: number; late: number; with_target: number; drawn: number; by_status?: Record<string, number>; approx?: number; exact?: number; none?: number; as_of?: string} | null;
    /** map filters: projects per category and how many are drawn (prepare-data.mjs) */
    map?: Partial<Record<Cat, {n: number; drawn: number; units?: number}>> | null;
  };
  silhouette: {d: string; viewBox: string} | null;
  header: React.ReactNode;
  footer: React.ReactNode;
  /** "What changed recently" (server-rendered: components/changes/change-list.tsx) */
  changes?: React.ReactNode;
  /** state highways and city roads: how many records, how many have a mapped line (the map filter, off by default) */
  stateRoads?: {n: number; drawn: number} | null;
  /** browse by state: every state hub with what is being built there and how much of it is late */
  states?: {name: string; slug: string; built: number; late: number; official?: number | null}[];
};

const PAGE = 20;

// ---- map filters (the chip bar on the map); `?show=roads,expressways` keeps the view in shared links
export type Cat = 'roads' | 'expressways' | 'maint' | 'rail' | 'metro' | 'fast' | 'state';
const CATS: Cat[] = ['roads', 'expressways', 'maint', 'rail', 'metro', 'fast', 'state'];
/** on when the URL says nothing. "State & city roads" is off until asked for: its data loads only then. */
const DEFAULT_ON: Cat[] = ['roads', 'expressways', 'rail', 'metro', 'fast'];
// ---- the mode: which part of the network the panel and the map are about (`?mode=metro|rail|all`; highways when
// absent). The panel (headline, colour key) and the map's layers and chips always follow it.
export type Mode = 'highways' | 'metro' | 'rail' | 'all';
const MODES: Mode[] = ['highways', 'metro', 'rail', 'all'];
/** the chips of each mode: only its own layers */
const MODE_CATS: Record<Mode, Cat[]> = {highways: ['roads', 'expressways', 'maint', 'state'], metro: ['metro'], rail: ['rail', 'fast'], all: CATS};
/** what each mode shows before anyone touches a chip */
const MODE_ON: Record<Mode, Cat[]> = {highways: ['roads', 'expressways'], metro: ['metro'], rail: ['rail', 'fast'], all: DEFAULT_ON};
const modeOfCat = (c: Cat): Mode => (c === 'metro' ? 'metro' : c === 'rail' || c === 'fast' ? 'rail' : 'highways');
/** a project id's mode (search picks): metro and RRTS lines, rail works and fast trains, else highways */
export const modeOfId = (id: string): Mode => (/^(?:metro|rrts)-/.test(id) ? 'metro' : /^(?:rail|hsr|dfc)-/.test(id) ? 'rail' : 'highways');
/** mode and chips from the URL: `mode` wins; a `show` list alone opens the mode it belongs to, or All when it spans
 *  several (old links: `?show=metro,rail`) */
function readView(): {mode: Mode; show: Cat[]} {
  const q = new URLSearchParams(location.search);
  const m = q.get('mode');
  const want = readShow();
  if (m && (MODES as string[]).includes(m)) {
    const mode = m as Mode;
    const own = (want ?? MODE_ON[mode]).filter((c) => MODE_CATS[mode].includes(c));
    return {mode, show: want === null ? MODE_ON[mode] : own};
  }
  if (want === null) return {mode: 'highways', show: MODE_ON.highways};
  const modes = new Set(want.map(modeOfCat));
  return {mode: modes.size > 1 ? 'all' : modes.size === 1 ? [...modes][0] : 'highways', show: want};
}
/** the selection in the URL: null = no `show` (the default set), [] = `show=none` */
function readShow(): Cat[] | null {
  const raw = new URLSearchParams(location.search).get('show');
  if (raw === null) return null;
  if (raw === 'none') return [];
  const got = raw.split(',').filter((x): x is Cat => (CATS as string[]).includes(x));
  return got.length ? got : null;
}
/** rewrite the query (place, mode, show) and keep other params, e.g. the ?labels= preview switch */
function writeUrl(next: {place?: string | null; show?: string | null; mode?: Mode | null}, push: boolean) {
  const q = new URLSearchParams(location.search);
  const place = 'place' in next ? next.place : q.get('place');
  const show = 'show' in next ? next.show : q.get('show');
  const mode = 'mode' in next ? next.mode : q.get('mode');
  const parts: string[] = [];
  if (place) parts.push('place=' + encodeURIComponent(place));
  if (mode && mode !== 'highways') parts.push('mode=' + mode); // [a-z] only
  if (show) parts.push('show=' + show); // [a-z,] only
  for (const [k, v] of q) if (k !== 'place' && k !== 'show' && k !== 'mode') parts.push(encodeURIComponent(k) + '=' + encodeURIComponent(v));
  const url = location.pathname + (parts.length ? '?' + parts.join('&') : '') + (push ? '' : location.hash);
  if (push) history.pushState(null, '', url);
  else history.replaceState(history.state, '', url);
}

/** a long name cut at a word, with an ellipsis */
const clip72 = (s: string) => (s.length > 72 ? s.slice(0, 71).replace(/[\s,(-]+\S*$/, '') + '…' : s);

export function HomeView({summary, silhouette, header, footer, changes, stateRoads, states = []}: Props) {
  const t = useT();
  const reducedPref = useReducedMotion();
  const reduced = !!reducedPref;
  const [mounted, setMounted] = useState(false);
  useEffect(() => setMounted(true), []);

  // ---- map + intro
  const [mapApi, setMapApi] = useState<MapApi | null>(null);
  const [mapReady, setMapReady] = useState(false);
  const [mapFailed, setMapFailed] = useState(false);
  const [introStarted, setIntroStarted] = useState<Set<number>>(new Set());
  const [introDone, setIntroDone] = useState(false);
  useEffect(() => {
    // if the map is slow (mobile data), tick the numbers anyway
    const id = setTimeout(() => setIntroStarted((s) => (s.size ? s : new Set([1, 0]))), 2600);
    return () => clearTimeout(id);
  }, []);

  // ---- place (search result) + URL
  const [ix, setIx] = useState<Prepared | null>(null);
  const [place, setPlace] = useState<SearchPlace | null>(null);
  const [area, setArea] = useState<Area | null>(null);
  // the mode (server-rendered as Highways) and the map filters; the URL's ?mode= and ?show= are read below
  const [mode, setMode] = useState<Mode>('highways');
  const [show, setShow] = useState<Set<Cat>>(() => new Set(MODE_ON.highways));
  const results = useRef<HTMLElement>(null);
  const readUrl = useCallback(async () => {
    // an in-page panel's entry (its URL is the item's page): the place view underneath stays as it was
    if ((history.state as {kchPanel?: unknown} | null)?.kchPanel) return;
    const v = readView();
    setMode(v.mode);
    setShow(new Set(v.show));
    const raw = new URLSearchParams(location.search).get('place');
    if (!raw) return setPlace(null);
    const i = raw.indexOf(':');
    const index = await loadSearch(t.locale);
    setIx(index);
    const found = findPlace(index, raw.slice(0, i), raw.slice(i + 1));
    setPlace(found ? await ensureNear(index, found) : null);
  }, []);
  useEffect(() => {
    readUrl().catch(() => {});
    const onPop = () => void readUrl().catch(() => {});
    addEventListener('popstate', onPop);
    return () => removeEventListener('popstate', onPop);
  }, [readUrl]);
  const openPlace = (p: SearchPlace, scroll = true, url = true) => {
    loadSearch(t.locale).then(setIx).catch(() => {});
    setPlace(p);
    setKeyPick(null);
    // "Use my location" opens the place without writing it to the address bar: nothing about where the reader is
    // goes into the browser's history
    if (url) writeUrl({place: p.t + ':' + p.n}, true);
    // the local headline replaces the national one at the top: bring it into view
    if (scroll) requestAnimationFrame(() => document.getElementById('hero-h')?.scrollIntoView({behavior: reduced ? 'auto' : 'smooth', block: 'nearest'}));
  };
  // everything near the place, every type (search-index.ts, ensureArea): worked out in the browser, no page per place
  useEffect(() => {
    setArea(null);
    if (!place) return;
    let live = true;
    loadSearch(t.locale)
      .then((index) => {
        setIx(index);
        return ensureArea(index, place);
      })
      .then((a) => live && setArea(a))
      .catch(() => {});
    return () => {
      live = false;
    };
  }, [place]);
  const closePlace = () => {
    setPlace(null);
    setKeyPick(null);
    writeUrl({place: null}, true);
  };

  // ---- cues: scroll position lights the map; the key list can pin one status
  const [cueKey, setCueKey] = useState<string | null>(null);
  const [keyPick, setKeyPick] = useState<number | null>(null);
  useEffect(() => {
    if (place) return;
    const els = [...document.querySelectorAll<HTMLElement>('[data-cue]')];
    const hero = document.querySelector('.hero');
    const wide = matchMedia('(min-width: 1024px)').matches;
    // the lit chapter is the one under a reading line (40% down on wide screens, 64% on phones). Chapters are short
    // (a title and a count), so two can sit in the observer's band at once: the line, not the order of the
    // observer's entries, decides which one is lit.
    const line = () => innerHeight * (wide ? 0.4 : 0.64);
    const io = new IntersectionObserver(
      (entries) => {
        let cue = false;
        for (const e of entries) {
          if (e.target === hero) {
            if (e.isIntersecting) setCueKey(null);
            continue;
          }
          cue = true;
        }
        if (!cue) return;
        const y = line();
        let pick: HTMLElement | null = null;
        for (const el of els) {
          const r = el.getBoundingClientRect();
          if (r.top <= y && r.bottom >= y - 40) pick = el;
        }
        // the last chapter sits near the end of the page, which may stop scrolling before its top reaches the line:
        // inside the band is enough then
        if (!pick) {
          const bandEnd = innerHeight * (wide ? 0.58 : 0.82);
          pick = els.find((el) => { const r = el.getBoundingClientRect(); return r.top < bandEnd && r.bottom > y; }) ?? null;
        }
        if (pick) setCueKey(pick.dataset.cue!);
      },
      {rootMargin: wide ? '-38% 0px -42% 0px' : '-62% 0px -18% 0px'},
    );
    els.forEach((el) => io.observe(el));
    if (hero) io.observe(hero);
    // back at the top: no chapter is lit. (On phones the hero ends just above the chapter band, so the observer
    // above never saw it come back and the last chapter stayed lit, with metro and rail faded.)
    const top = hero
      ? new IntersectionObserver((es) => es.some((e) => e.isIntersecting && e.intersectionRatio >= 0.35) && setCueKey(null), {threshold: [0.35]})
      : null;
    if (hero && top) top.observe(hero);
    // deep link: /#cue-late
    const h = location.hash.replace('#cue-', '');
    if (h && CUES.some((c) => c.key === h)) setCueKey(h);
    return () => {
      io.disconnect();
      top?.disconnect();
    };
  }, [place]);
  const hwMode = mode === 'highways' || mode === 'all';
  const cueStatuses: number[] | null = useMemo(() => {
    if (!hwMode) return null;
    if (keyPick !== null) return [keyPick];
    if (place || !cueKey) return null;
    const c = CUES.find((x) => x.key === cueKey);
    return c ? c.statuses.map((s) => STATUS_KEYS.indexOf(s)) : null;
  }, [cueKey, keyPick, place, hwMode]);

  // ---- results: every record near the place, grouped and ordered (place-view.tsx)
  const items: Item[] = useMemo(() => (area && ix && area.place === place ? placeItems(ix, area, summary.as_of) : []), [area, ix, place, summary.as_of]);
  const tl = useMemo(() => (area && area.place === place ? tally(items) : null), [items, area, place]);
  const placeAll: SearchProject[] = place && ix ? place.p.map((i) => ix.projects[i]).filter(Boolean) : [];
  const focusIds = useMemo(() => (place && ix ? place.p.map((i) => ix.projects[i][0]) : null), [place, ix]);
  const [hoverId, setHoverId] = useState<string | null>(null);
  const [showOlder, setShowOlder] = useState(false);
  // map filters: a category with no projects gets no chip; one with nothing drawn is disabled with the reason
  const catN = (c: Cat) => (c === 'state' ? stateRoads?.n ?? 0 : summary.map?.[c]?.n ?? (c === 'roads' ? summary.total : 0));
  const catDrawn = (c: Cat) => (c === 'state' ? stateRoads?.drawn ?? 0 : summary.map?.[c]?.drawn ?? (c === 'roads' ? summary.total : 0));
  const [stateLayer, setStateLayer] = useState<'idle' | 'loading' | 'ready' | 'failed'>('idle');
  const cats = CATS.filter((c) => catN(c) > 0 && MODE_CATS[mode].includes(c));
  const toggleCat = (c: Cat) => {
    closePop();
    const next = new Set(show);
    if (next.has(c)) next.delete(c);
    else next.add(c);
    setShow(next);
    if (c === 'state') setStateLayer(next.has('state') ? (stateLayer === 'ready' ? 'ready' : 'loading') : stateLayer === 'ready' ? 'ready' : 'idle');
    const on = cats.filter((k) => next.has(k) && catDrawn(k) > 0);
    const all = cats.filter((k) => catDrawn(k) > 0 && MODE_ON[mode].includes(k));
    // no ?show= means the mode's default set (Highways: roads and expressways; state & city roads on request)
    const isDefault = on.length === all.length && on.every((k) => MODE_ON[mode].includes(k));
    writeUrl({show: isDefault ? null : on.length ? on.join(',') : 'none'}, false);
  };
  /** the mode switch (first in the map's chip row): the sheet and the map's layers follow; the chips go back to the mode's own set */
  const switchMode = (m: Mode) => {
    if (m === mode) return;
    closePop();
    setKeyPick(null);
    setMode(m);
    setShow(new Set(MODE_ON[m]));
    writeUrl({mode: m, show: null}, false);
  };
  const isOn = (c: Cat) => show.has(c) && catDrawn(c) > 0;
  // metro, rail and fast-train data load only once their filter is on
  const layers = useMemo(
    () => ({highways: true, roads: isOn('roads'), expressways: isOn('expressways'), maint: isOn('maint'), metro: isOn('metro') && !!summary.metro, rail: isOn('rail') && !!summary.rail, fast: isOn('fast'), state: isOn('state')}),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [show, summary.metro, summary.rail, stateRoads?.drawn],
  );
  const [other, setOther] = useState<PickInfo | null>(null);
  const placeOlder = placeAll.filter((p) => p[10]).length;

  // ---- map pick: a tapped route opens its panel over the map (the item's URL in the address bar, components/shell);
  // a station or a state road opens its small card next to the point, as before
  const shell = useShell();
  const openPanel = useOpenPanel();
  const [popId, setPopId] = useState<string | null>(null);
  const [picked, setPicked] = useState<Picked | null>(null);
  const pop = popId && ix ? ix.projects[ix.byId.get(popId) ?? -1] : null;
  const closePop = () => {
    setPopId(null);
    setOther(null);
    setPicked(null);
  };
  /** a route, or a search result: its panel, at once; its address is pushed when the search index says it has a page */
  const pageOf = (index: Prepared, target: PanelTarget) =>
    target.kind === 'project'
      ? index.projects[index.byId.get(target.id) ?? -1]?.[8]
      : target.kind === 'corridor'
        ? index.corridors?.find((c) => c[0] === target.id)?.[5]
        : target.kind === 'metro'
          ? index.metro?.find((m) => m[0] === target.id)?.[4]
          : index.rail?.[index.railById.get(target.id) ?? -1]?.[4];
  const openItem = (target: PanelTarget) => {
    closePop();
    if (!shell) return false;
    if (ix) {
      shell.panel.open(target, {page: pageOf(ix, target) ? 1 : 0});
      return true;
    }
    shell.panel.open(target, {});
    loadSearch(t.locale)
      .then((index) => {
        setIx(index);
        if (pageOf(index, target)) shell.panel.open(target, {page: 1});
      })
      .catch(() => {});
    return true;
  };
  const onPick = (id: string | null, at?: [number, number]) => {
    if (!id) {
      // a tap on empty map closes the card, or the panel (back to the page's own address)
      if (openPanel) shell?.panel.close();
      return closePop();
    }
    if (shell) {
      openItem({kind: 'project', id});
      return;
    }
    setPopId(id);
    setOther(null);
    setPicked(at ? {id, kind: 'highway', at} : null);
    if (!ix) loadSearch(t.locale).then(setIx).catch(() => {});
  };
  const onPickOther = (info: PickInfo | null, at?: [number, number]) => {
    setPopId(null);
    if (info && shell && (info.kind === 'metro' || info.kind === 'rail')) {
      setOther(null);
      setPicked(null);
      openItem({kind: info.kind, id: info.id});
      return;
    }
    setOther(info);
    setPicked(info && at ? {id: info.id, kind: info.kind === 'station' ? 'station' : info.kind === 'metro' ? 'metro' : info.kind === 'state' ? 'state' : 'rail', at} : null);
    if (info?.kind === 'station' && !ix) loadSearch(t.locale).then(setIx).catch(() => {});
  };
  const metroPage = (id: string) => !ix?.metro || ix.metro.some((m) => m[0] === id && m[4] === 1);
  const popup = popId ? (
    <CardShell onClose={closePop} t={t}>
      {pop ? (
        <>
          <ProjectCard p={pop} t={t} asOf={summary.as_of} olderYears={summary.older_years} go />
          <StretchList p={pop} t={t} others={ix ? ix.projects.filter((x) => x[18] === pop[0]) : []} lead={pop[18] && ix ? ix.projects[ix.byId.get(pop[18]) ?? -1] ?? null : null} />
        </>
      ) : (
        <p className="pcard map-pop-wait">{t('map.card_loading')}</p>
      )}
    </CardShell>
  ) : other ? (
    <CardShell onClose={closePop} t={t}>
      {other.kind === 'station' ? <StationCard info={other} t={t} hasPage={metroPage} /> : <StateRoadCard info={other} t={t} />}
    </CardShell>
  ) : null;

  // ---- the living map: the device tier, the room the text column takes over the map (wide screens), the time machine
  const [tier, setTier] = useState<Tier>('mid');
  useEffect(() => {
    setTier(currentTier());
    const id = setTimeout(() => setTier(currentTier()), 700);
    return () => clearTimeout(id);
  }, []);
  const col = useRef<HTMLDivElement>(null);
  const [inset, setInset] = useState(0);
  useEffect(() => {
    const mq = matchMedia('(min-width: 1024px)');
    const measure = () => setInset(mq.matches && col.current ? Math.round(col.current.getBoundingClientRect().width) : 0);
    measure();
    const ro = new ResizeObserver(measure);
    if (col.current) ro.observe(col.current);
    mq.addEventListener('change', measure);
    return () => {
      ro.disconnect();
      mq.removeEventListener('change', measure);
    };
  }, []);
  // wide screens: the map's top row (the mode switch and its chips, the place pill, the note under them) takes one to
  // three rows by mode and language; the camera frames India below it (topClear)
  const [topH, setTopH] = useState(0);
  const topRo = useRef<ResizeObserver | null>(null);
  const mapTop = useCallback((el: HTMLDivElement | null) => {
    topRo.current?.disconnect();
    if (!el) return;
    const m = () => setTopH(Math.ceil((el.offsetTop + el.offsetHeight) / 8) * 8);
    m();
    topRo.current = new ResizeObserver(m);
    topRo.current.observe(el);
  }, []);
  const [tmOn, setTmOn] = useState(false);
  const tmReset = [mode, place ? place.t + place.n : '', openPanel ? openPanel.kind + openPanel.id : '', keyPick ?? '', cueKey ?? '', [...show].join(',')].join('|');
  const calm = reduced || tier === 'low';

  useMapIntent({
    layers,
    highlight: focusIds,
    map: {
      variant: 'home',
      // Metro mode at India scale: one marker per metro city (a tap zooms in to its lines)
      metroCities: mode === 'metro' && !place,
      cue: tmOn ? null : cueStatuses,
      hoverId,
      showOlder,
      onLayerState: (_l, st) => setStateLayer(st),
      onPickOther,
      popup,
      picked,
      onClosePopup: closePop,
      stationLabels: 'zoom',
      fitTo: place ? place.b : null,
      highlightState: place?.t === 'state' ? place.n : null,
      pinLabel: place?.t === 'state' ? 's:' + place.n : place?.t === 'city' && place.i !== undefined ? 'p:' + place.i : null,
      // wide screens: the text column on the left, the time machine along the bottom
      // phones: the filter chips sit over the band's top; an open panel's sheet over its foot
      // (the bottom 150 px is the time machine's, shown in Highways and All only)
      insets: inset ? {top: 60, bottom: place || openPanel || !hwMode ? 0 : 150} : openPanel ? {top: 110, bottom: 48} : null,
      // India and a metro city framed below the mode switch, its chips and the note (one to three rows on wide screens,
      // the chip row on phones); the map frames again once when the mode changes (not when the rows re-wrap under an
      // opening panel)
      topClear: topH ? topH + 12 : 0,
      refitKey: mode,
      tools: (
        <>
          <button type="button" className="map-tool" onClick={() => (place ? closePlace() : mapApi?.fit(null))} aria-label={t('search.back')} title={t('search.back')}>
            <India />
          </button>
          {!reduced && !place ? (
            <button type="button" className="map-tool" onClick={() => introDone && mapApi?.replay()} aria-label={t('home.replay')} title={t('home.replay')} aria-disabled={!introDone || undefined}>
              <Reset />
            </button>
          ) : null}
        </>
      ),
      reduced,
      ariaLabel: t('home.map_label', {total: summary.total}),
      onApi: setMapApi,
      onReady: () => setMapReady(true),
      onIntroStatus: (i) => setIntroStarted((s) => new Set(s).add(i)),
      onIntroDone: () => setIntroDone(true),
      onPick,
      onError: () => setMapFailed(true),
    },
  });

  const counts = summary.counts;
  const keyOrder: StatusKey[] = ['uc_late', 'uc_on_time', 'work_done', 'open_pending', 'completed', 'awarded', 'approved', 'terminated', 'unknown'];

  return (
    <LazyMotion features={loadFeatures}>
      <div className="home lm-home" data-tm={tmOn ? 'on' : undefined}>
        <div className="home-col lm-col lm-top" ref={col}>
          {header}
          <section className="hero" aria-labelledby="hero-h">
            {place ? (
              <>
                <p className="hero-kind lm-tag">
                  {t(placeTypeKey(place))}
                  {place.s ? ' · ' + place.s : ''}
                </p>
                {/* the local headline: "Near Vadodara: 4 projects being built, 1 late · 2 opened since Nov-2024 · …" */}
                <h1 id="hero-h" className="place-h1" aria-live="polite">
                  <PlaceHeadline t={t} place={place} tl={tl} asOf={summary.as_of} />
                </h1>
                {area ? (
                  <>
                    <AreaSwitch t={t} place={place} group={area.group} onPick={(g) => openPlace(g, false)} />
                    <p className="results-note">{areaNote(t, area)}</p>
                  </>
                ) : null}
              </>
            ) : (
              <>
                {/* the journey first (docs/redesign/ui-ux-redesign.md): find what is near you, no location needed */}
                <p className="lm-tag lm-kicker">{t('home.find_kicker')}</p>
                <h1 id="hero-h" className="lm-find">
                  {t('home.find_title')}
                </h1>
                <p className="lm-find-sub">{t('home.find_sub')}</p>
              </>
            )}
            {/* the start, in one block: search a place or road, or use your location, or browse by state. A project,
                line or work picked here switches the map to its mode (a place keeps the mode) */}
            <SearchBox onPlace={openPlace} onProject={(id) => (switchMode(modeOfId(id)), void onPick(id))} onItem={shell ? openItem : undefined} onKind={(id) => switchMode(modeOfId(id))} initial={place?.n ?? ''} />
            <NearMe onPlace={(p) => openPlace(p, true, false)} />
            {!place && states.length ? <BrowseStates t={t} states={states} /> : null}
          </section>
          {!place ? (
            <section className="lm-headline" aria-labelledby="hl-h" data-mode={mode}>
              <h2 id="hl-h" className="sr-only">
                {t('home.title')}
              </h2>
              {/* the answer for the mode the map shows: highways ("{late} of {total} NHAI highway projects being built
                  are past their scheduled date"), metro lines, rail works, or all three */}
              <p className="lm-hl" key={mode} data-mode={mode} data-slot="headline">
                <Headline t={t} mode={mode} summary={summary} run={mounted} lateRun={mounted && (mode !== 'highways' || introStarted.size > 0 || introDone)} reduced={calm} />
              </p>
              {mode === 'metro' ? (
                <p className="hero-metro">
                  <Link prefetch={false} href="/metro/">
                    {t('home.metro_link')}
                  </Link>
                </p>
              ) : null}
              {mode === 'rail' ? (
                <p className="hero-metro">
                  <Link prefetch={false} href="/rail/">
                    {t('home.mode.rail_link')}
                  </Link>
                </p>
              ) : null}
              {hwMode ? <Caveat t={t} asOf={summary.as_of} medianDays={summary.late_median_days} excluded={summary.excluded ?? null} metro={mode === 'all' && !!summary.metro} other={summary.with_status ?? null} work={summary.other_work ?? null} /> : null}
            </section>
          ) : null}
          {!place ? <FollowingPanel /> : null}
        </div>

        {/* phones and tablets: the map stays in view down to the end of the colour key, then scrolls away with it;
            wide screens: the map fills the window behind the text column (components/shell) */}
        <div className="map-zone">
          <MapSlot className="stage lm-stage">
            {silhouette ? (
              <svg className="map-silhouette" viewBox={silhouette.viewBox} aria-hidden="true" style={{opacity: mapReady ? 0 : undefined, transition: 'opacity 400ms'}}>
                <path d={silhouette.d} />
              </svg>
            ) : null}
            {!mapReady && !mapFailed ? (
              <p className="map-loading" role="status">
                {t('home.map_loading')}
              </p>
            ) : null}
            {mapFailed ? (
              <p className="map-loading" role="status">
                {t('home.map_failed')}
              </p>
            ) : null}
            {mounted && !mapFailed ? (
              <div className="map-top" ref={mapTop}>
                {/* what the map shows, as one control: the mode (Highways | Metro | Rail | All), then that mode's own
                    layer chips (the sheet's headline and colour key follow the mode) */}
                <MapFilters t={t} cats={cats} isOn={isOn} n={catN} drawn={catDrawn} units={summary.map?.expressways?.units ?? null} onToggle={toggleCat} stateLayer={show.has('state') ? stateLayer : 'idle'} lead={<ModeSwitch t={t} mode={mode} onChange={switchMode} has={{metro: !!summary.metro, rail: !!summary.rail}} />} />
                {place && mapReady ? (
                  <p className="place-pill">
                    <Pin />
                    <span style={{overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap'}}>
                      {place.n} · {t(placeTypeKey(place))}
                    </span>
                  </p>
                ) : null}
                <p className="map-note" data-slot="map-note" data-mode={mode}>
                  <MapNote t={t} mode={mode} summary={summary} />
                </p>
              </div>
            ) : null}
            {mounted && mapReady && !mapFailed && !place && !openPanel && hwMode ? <TimeMachine api={mapApi} reduced={reduced} tier={tier} resetKey={tmReset} onActive={setTmOn} /> : null}
          </MapSlot>

        <div className="home-col lm-col home-key">
          <section className="key" aria-labelledby="key-h" data-mode={mode} data-slot="key">
            <h2 id="key-h">{t(mode === 'highways' ? 'home.status_key_title' : 'home.mode.key.' + mode)}</h2>
            {hwMode ? (
              <div className="key-group" data-slot="key-highways">
            {mode === 'all' ? <h3 className="key-gh">{t('home.mode.highways')}</h3> : null}
            <ul className="key-list">
              {keyOrder.map((s) => {
                const i = STATUS_KEYS.indexOf(s);
                // in a place, records with no published status are folded at the end of the list, so the key skips them
                const n = place ? (s === 'unknown' ? 0 : placeAll.filter((p) => p[2] === i && !p[10] && !(p[17] && (s === 'uc_late' || s === 'uc_on_time'))).length) : counts[s];
                if (!n) return null;
                return (
                  <li key={s}>
                    <button type="button" className="key-row" aria-pressed={keyPick === i} onClick={() => setKeyPick(keyPick === i ? null : i)} title={t('home.key_hint')}>
                      <Swatch s={s} />
                      <span className="lab">{t('status.' + s)}</span>
                      <span className="count">{n.toLocaleString('en-IN')}</span>
                    </button>
                  </li>
                );
              })}
            </ul>
            {keyPick !== null ? (
              <button type="button" className="chip-btn key-all" onClick={() => setKeyPick(null)}>
                {t('home.show_all')}
              </button>
            ) : null}
            {(place ? placeOlder : summary.older) ? (
              <label className="older-row">
                <input type="checkbox" checked={showOlder} onChange={(e) => setShowOlder(e.target.checked)} />
                <svg className="sw" viewBox="0 0 30 10" aria-hidden="true">
                  <line x1="3" y1="5" x2="27" y2="5" stroke="var(--notstarted-2)" strokeWidth="2" strokeDasharray="0.5 3.5" strokeLinecap="round" />
                </svg>
                <span className="lab">{summary.older_years ? t('home.layer.older_years', {from: summary.older_years[0], to: summary.older_years[1]}) : t('home.layer.older')}</span>
                <span className="count">{(place ? placeOlder : summary.older ?? 0).toLocaleString('en-IN')}</span>
              </label>
            ) : null}
            {showOlder && !layers.roads ? <p className="key-hint">{t('home.filter.older_needs_roads')}</p> : null}
            {/* the headline counts NHAI's own list; these rows count every agency: say so, with the difference */}
            {!place && summary.with_status?.uc_total ? (
              <p className="key-hint key-basis" data-slot="count-basis">
                {t('home.key_basis', {
                  late: num(summary.counts.uc_late),
                  on_time: num(summary.counts.uc_on_time),
                  h_late: num(summary.uc_late),
                  h_total: num(summary.uc_total),
                  o_late: num(summary.with_status.uc_late),
                  o_on_time: num(summary.with_status.uc_total - summary.with_status.uc_late),
                })}
              </p>
            ) : null}
            {/* what Parliament counts, every agency and size: the set above is smaller (05-Dec-2026: 543 against 1,191) */}
            {!place && summary.official_uc ? (
              <p className="key-hint key-basis" data-slot="official-uc">
                {t('home.official_uc', {n: num(summary.official_uc.n), ours: num(summary.counts.uc_late + summary.counts.uc_on_time), date: date(t, summary.official_uc.source.date)})}{' '}
                <a href={summary.official_uc.source.url} target="_blank" rel="noopener noreferrer">
                  {t('home.official_uc_src')}
                </a>
              </p>
            ) : null}
              </div>
            ) : null}
            {(mode === 'metro' || mode === 'all') && summary.metro ? <ModeKey t={t} kind="metro" summary={summary} heading={mode === 'all'} hint={mode === 'metro' && !place ? t('home.mode.metro_hint') : null} /> : null}
            {(mode === 'rail' || mode === 'all') && summary.rail ? <ModeKey t={t} kind="rail" summary={summary} heading={mode === 'all'} /> : null}
            <LineKey t={t} layers={layers} />
          </section>
        </div>
        </div>

        <div className="home-col lm-col home-rest">
          {!place ? changes : null}

          <AnimatePresence mode="wait" initial={false}>
            {place ? (
              <m.section
                key={'place-' + place.t + place.n}
                ref={results}
                className="results"
                aria-labelledby="res-h"
                initial={{opacity: 0, y: reduced ? 0 : 16}}
                animate={{opacity: 1, y: 0}}
                exit={{opacity: 0, transition: {duration: 0.12}}}
                transition={{duration: 0.3, ease: [0.16, 1, 0.3, 1]}}
              >
                <button type="button" className="back-btn" onClick={closePlace}>
                  <ArrowLeft />
                  {t('search.back')}
                </button>
                <h2 id="res-h" className="sr-only">
                  {t('place.list_title', {place: place.n})}
                </h2>
                {area && ix && area.place === place ? (
                  <PlaceView t={t} ix={ix} area={area} items={items} asOf={summary.as_of} keyPick={keyPick} hoverId={hoverId} onHover={setHoverId} olderYears={summary.older_years} />
                ) : (
                  <p className="results-note" role="status">
                    {t('search.loading_place')}
                  </p>
                )}
              </m.section>
            ) : !hwMode ? null : (
              <m.section key="story" className="story" aria-labelledby="story-h" initial={{opacity: 0}} animate={{opacity: 1}} exit={{opacity: 0, transition: {duration: 0.12}}}>
                {/* the colour key above gives every status with its count; below it only what the key cannot: the
                    projects late the longest and the states with most late (scrolling to it lights the late lines) */}
                {summary.cue_examples.late?.length || summary.cue_states.late?.length ? (
                <article id="cue-late" className="cue cue-plain" data-cue="late" data-active={cueKey === 'late' ? 'true' : undefined} aria-labelledby="story-h">
                  <h2 id="story-h">{t('home.most_late')}</h2>
                  <ul className="cue-links">
                    {(summary.cue_examples.late ?? []).slice(0, 3).map((e) => {
                      const inner = (
                        <>
                          <span className="nm" data-vt-title="" title={t.named(e.name).length > 72 || t.official(e.name) ? e.name : undefined}>
                            {clip72(t.named(e.name))}
                          </span>
                          {e.lateDays ? <span className="meta late">{t('card.late_by', {duration: duration(t, addDays(summary.as_of, -e.lateDays), summary.as_of)})}</span> : null}
                        </>
                      );
                      return <li key={e.id}>{e.page ? <Link prefetch={false} href={projectHref(e.id)}>{inner}</Link> : <span>{inner}</span>}</li>;
                    })}
                  </ul>
                  {(summary.cue_states.late ?? []).length ? (
                    <>
                      <p className="cue-sub lm-tag">{t('home.top_states')}</p>
                      <div className="chips">
                        {(summary.cue_states.late ?? []).slice(0, 3).map((s) => (
                          <button
                            key={s.state}
                            type="button"
                            className="chip-btn"
                            onClick={() =>
                              loadSearch(t.locale).then((index) => {
                                setIx(index);
                                const p = findPlace(index, 'state', s.state);
                                if (p) openPlace(p);
                              })
                            }
                          >
                            {t('home.in_state', {n: s.n, state: s.state})}
                          </button>
                        ))}
                      </div>
                    </>
                  ) : null}
                </article>
                ) : null}
              </m.section>
            )}
          </AnimatePresence>
          {footer}
        </div>
      </div>
    </LazyMotion>
  );
}

/** Browse by state: no search and no location needed. Each state's page has its highways, rail, metro and tenders. */
function BrowseStates({t, states}: {t: ReturnType<typeof useT>; states: {name: string; slug: string; built: number; late: number; official?: number | null}[]}) {
  return (
    <details className="lm-states">
      <summary>
        {t('home.browse_states')}
        <span className="count">{num(states.length)}</span>
      </summary>
      {/* what the tiles count, and what Parliament's figure beside them counts (05-Dec-2026: Assam 2 against 52) */}
      {states.some((s) => s.official) ? <p className="key-hint" data-slot="states-basis">{t('home.states_basis')}</p> : null}
      <ul className="lm-state-list">
        {states.map((s) => (
          <li key={s.slug}>
            <Link prefetch={false} href={stateHref(s.slug)}>
              <span className="nm">{t.place(s.name)}</span>
              <span className="meta">
                {s.built ? t('home.state_built', {n: s.built, built: num(s.built)}) : null}
                {s.late ? (
                  <>
                    {s.built ? t('list.dot') : null}
                    <span className="late">{t('home.state_late', {n: s.late, late: num(s.late)})}</span>
                  </>
                ) : null}
                {s.official ? (
                  <>
                    {s.built || s.late ? t('list.dot') : null}
                    {t('home.state_official', {n: num(s.official)})}
                  </>
                ) : null}
              </span>
            </Link>
          </li>
        ))}
      </ul>
      <Link prefetch={false} className="go-link" href={stateHref()}>
        {t('home.browse_states_all')}
        <ArrowRight />
      </Link>
    </details>
  );
}

/** a control focused in the map's chip row (a sideways row on phones) is brought wholly into the row's view: a
 *  browser leaves a half-visible one where it is, under the fade or the map buttons */
const inRow = (e: React.FocusEvent<HTMLElement>) => e.currentTarget.scrollIntoView({block: 'nearest', inline: 'nearest'});

/** The map filters: one toggle per category, on the map itself. A swatch mirrors the line's encoding; the number
 *  counts every project in the category (those without a published route are not drawn: see the title). */
function MapFilters({t, cats, isOn, n, drawn, units, onToggle, stateLayer, lead}: {t: ReturnType<typeof useT>; cats: Cat[]; isOn: (c: Cat) => boolean; n: (c: Cat) => number; drawn: (c: Cat) => number; units: number | null; onToggle: (c: Cat) => void; stateLayer?: 'idle' | 'loading' | 'ready' | 'failed'; /** the mode switch, first in the row */ lead?: React.ReactNode}) {
  return (
    <div className="map-filters" role="group" aria-label={t('home.filter.label')}>
      {lead}
      {cats.map((c) => {
        const none = drawn(c) === 0;
        const on = isOn(c);
        // expressways: "52 expressways · 294 packages" (an expressway is built as several packages)
        const xw = c === 'expressways' && units ? units : null;
        const desc = none
          ? t('home.filter.none_drawn')
          : xw
            ? t('home.filter.xw_count', {n: n(c), drawn: drawn(c).toLocaleString('en-IN')})
            : t('home.filter.count', {n: n(c), drawn: drawn(c).toLocaleString('en-IN')});
        return (
          <button key={c} type="button" className="mf-chip" data-cat={c} aria-pressed={on} aria-disabled={none || undefined} aria-busy={c === 'state' && stateLayer === 'loading' ? true : undefined} data-load={c === 'state' ? stateLayer : undefined} title={desc} onClick={() => !none && onToggle(c)} onFocus={inRow}>
            <CatSwatch c={c} />
            <span className="mf-txt">
              <span className="mf-lab">{xw ? t('home.filter.xw_units', {n: xw}) : t('home.filter.' + c)}</span>
              <span className="mf-n" aria-hidden="true">
                {xw ? <span className="mf-sep">· </span> : null}
                {xw ? t('home.filter.xw_packages', {n: n(c)}) : n(c).toLocaleString('en-IN')}
              </span>
            </span>
            <span className="sr-only">{t('list.comma') + desc}</span>
          </button>
        );
      })}
      {stateLayer === 'failed' ? (
        <p className="mf-msg" role="alert">
          {t('roads.map_failed')}
        </p>
      ) : null}
    </div>
  );
}

/** The line styles of the layers that are on, as swatches: no sentences. */
function LineKey({t, layers, fastPlanned = true}: {fastPlanned?: boolean; t: ReturnType<typeof useT>; layers: {roads?: boolean; expressways?: boolean; metro?: boolean; rail?: boolean; fast?: boolean; state?: boolean}}) {
  const items: {k: string; sw: React.ReactNode}[] = [];
  const line = (stroke: string, w: number, dash?: string, op = 1) => (
    <svg className="sw" viewBox="0 0 30 10" aria-hidden="true">
      <line x1="3" y1="5" x2="27" y2="5" stroke={stroke} strokeWidth={w} strokeDasharray={dash} strokeOpacity={op} strokeLinecap={dash ? undefined : 'round'} />
    </svg>
  );
  if (layers.metro) {
    items.push({k: 'metro_open', sw: line('var(--metro-neutral)', 3)});
    items.push({k: 'metro_build', sw: line('var(--metro-neutral)', 3, '5 3')});
    items.push({
      k: 'station',
      sw: (
        <svg className="sw" viewBox="0 0 30 10" aria-hidden="true">
          <circle cx="15" cy="5" r="3.2" fill="var(--surface)" stroke="var(--metro-neutral)" strokeWidth="1.6" />
        </svg>
      ),
    });
  }
  // highways (packages on their corridor's chainage) and metro lines both have approximate lines
  if (layers.metro || layers.roads || layers.expressways) items.push({k: 'approx', sw: line('var(--metro-neutral)', 2.4, '1.6 3', 0.7)});
  if (layers.rail) items.push({k: 'rail', sw: line('var(--rail)', 2.4, '5 3')});
  if (layers.fast) items.push({k: 'fast', sw: <CatSwatch c="fast" />});
  if (layers.fast && fastPlanned) items.push({k: 'fast_plan', sw: line('var(--fast)', 2.6, '6 4', 0.85)});
  if (layers.state) items.push({k: 'state', sw: <CatSwatch c="state" />});
  if (!items.length) return null;
  return (
    <ul className="line-key" aria-label={t('home.linekey.label')}>
      {items.map((it) => (
        <li key={it.k}>
          {it.sw}
          {t('home.linekey.' + it.k)}
        </li>
      ))}
    </ul>
  );
}

/** chip swatches, matching the map: highways in their status colours (roads and expressways alike), rail works
 *  dashed in --rail, metro lines in their own colours, fast trains as the railway symbol */
function CatSwatch({c}: {c: Cat}) {
  return (
    <svg className="sw mf-sw" viewBox="0 0 30 10" aria-hidden="true">
      {c === 'maint' ? (
        <line x1="3" y1="5" x2="27" y2="5" stroke="var(--done)" strokeWidth="2.4" strokeDasharray="1.5 3" strokeLinecap="round" />
      ) : c === 'roads' || c === 'expressways' ? (
        <>
          <line x1="3" y1="5" x2="11" y2="5" stroke="var(--late)" strokeWidth="3" strokeLinecap="round" />
          <line x1="11" y1="5" x2="19" y2="5" stroke="var(--ontime)" strokeWidth="3" />
          <line x1="19" y1="5" x2="27" y2="5" stroke="var(--open)" strokeWidth="3" strokeLinecap="round" />
        </>
      ) : c === 'state' ? (
        <>
          <line x1="3" y1="5" x2="27" y2="5" stroke="var(--surface)" strokeWidth="4.4" strokeLinecap="round" />
          <line x1="3" y1="5" x2="11" y2="5" stroke="var(--late)" strokeWidth="1.8" strokeLinecap="round" />
          <line x1="11" y1="5" x2="19" y2="5" stroke="var(--ontime)" strokeWidth="1.8" />
          <line x1="19" y1="5" x2="27" y2="5" stroke="var(--done)" strokeWidth="1.8" strokeDasharray="2.4 1.6" />
        </>
      ) : c === 'rail' ? (
        <line x1="3" y1="5" x2="27" y2="5" stroke="var(--rail)" strokeWidth="2.4" strokeDasharray="5 3" />
      ) : c === 'metro' ? (
        <>
          <line x1="3" y1="5" x2="11" y2="5" stroke="#86379d" strokeWidth="3" strokeLinecap="round" />
          <line x1="11" y1="5" x2="19" y2="5" stroke="#2e9a4a" strokeWidth="3" />
          <line x1="19" y1="5" x2="27" y2="5" stroke="#e0558f" strokeWidth="3" strokeLinecap="round" />
        </>
      ) : (
        <>
          <line x1="3" y1="5" x2="27" y2="5" stroke="var(--fast)" strokeWidth="4.6" strokeLinecap="round" />
          <line x1="5" y1="5" x2="25" y2="5" stroke="var(--surface)" strokeWidth="1.6" strokeDasharray="3 3" />
        </>
      )}
    </svg>
  );
}

function Caveat({t, asOf, medianDays, excluded, metro, other, work}: {t: ReturnType<typeof useT>; asOf: string; medianDays: number | null; excluded: Summary['excluded'] | null; metro?: boolean; other?: {uc_total: number; uc_late: number} | null; work?: Summary['other_work'] | null}) {
  const [open, setOpen] = useState(false);
  return (
    <>
      <button type="button" className="caveat-btn" aria-expanded={open} aria-controls="caveat" onClick={() => setOpen(!open)}>
        {t('home.sentence_caveat_label')}
        <Chevron />
      </button>
      <div id="caveat" className="caveat" hidden={!open}>
        <p>{t('home.sentence_caveat', {date: date(t, asOf)})}</p>
        {excluded && excluded.opened + excluded.work_done + excluded.reawarded ? <p>{t('home.not_counted', {opened: excluded.opened, work_done: excluded.work_done, reawarded: excluded.reawarded})}</p> : null}
        {other?.uc_total ? <p>{t('home.sentence_basis', {o_total: num(other.uc_total), o_late: num(other.uc_late)})}</p> : null}
        {work?.total ? <p data-slot="count-maint">{t('home.mode.maint_counted', {n: num(work.total), running: num(work.running)})}</p> : null}
        {medianDays ? <p>{t('home.half_late', {duration: duration(t, addDays(asOf, -medianDays), asOf, 'obl')})}</p> : null}
        {metro ? <p>{t('home.metro_caveat')}</p> : null}
      </div>
    </>
  );
}

type HomeSummary = Props['summary'];

/** Highways | Metro | Rail | All: a radio group (arrow keys move between the options, as in any radio group). */
function ModeSwitch({t, mode, onChange, has}: {t: ReturnType<typeof useT>; mode: Mode; onChange: (m: Mode) => void; has: {metro: boolean; rail: boolean}}) {
  const modes = MODES.filter((m) => (m === 'metro' ? has.metro : m === 'rail' ? has.rail : true));
  const refs = useRef<(HTMLButtonElement | null)[]>([]);
  const box = useRef<HTMLDivElement>(null);
  // the filled pill sits under the option picked: its place and width are measured (options are as wide as their
  // words), again when the row's size or the fonts change; it slides there with CSS (globals.css .mode-switch::before)
  const at = Math.max(0, modes.indexOf(mode));
  useEffect(() => {
    const el = box.current;
    if (!el) return;
    const place = () => {
      const b = refs.current[at];
      if (!b) return;
      el.style.setProperty('--pl', b.offsetLeft + 'px');
      el.style.setProperty('--pw', b.offsetWidth + 'px');
      // placed at once the first time; it slides from then on
      if (!('ready' in el.dataset)) {
        el.dataset.ready = '';
        requestAnimationFrame(() => requestAnimationFrame(() => (el.dataset.anim = '')));
      }
    };
    place();
    const ro = new ResizeObserver(place);
    ro.observe(el);
    document.fonts?.ready.then(place).catch(() => {});
    return () => ro.disconnect();
  }, [at]);
  const onKey = (e: React.KeyboardEvent, i: number) => {
    const d = e.key === 'ArrowRight' || e.key === 'ArrowDown' ? 1 : e.key === 'ArrowLeft' || e.key === 'ArrowUp' ? -1 : 0;
    if (!d) return;
    e.preventDefault();
    const j = (i + d + modes.length) % modes.length;
    onChange(modes[j]);
    refs.current[j]?.focus();
  };
  return (
    <div ref={box} className="mode-switch" role="radiogroup" aria-label={t('home.mode.label')} data-slot="mode-switch">
      {modes.map((m, i) => (
        <button
          key={m}
          ref={(el) => {
            refs.current[i] = el;
          }}
          type="button"
          role="radio"
          aria-checked={mode === m}
          tabIndex={mode === m ? 0 : -1}
          className="mode-opt"
          data-mode={m}
          onFocus={inRow}
          onClick={() => onChange(m)}
          onKeyDown={(e) => onKey(e, i)}
        >
          {t('home.mode.' + m)}
        </button>
      ))}
    </div>
  );
}

/** The headline of a mode: highways (NHAI's being-built projects past their deadline), metro lines past an official
 *  target, rail works (late only among those with a published target), or all three in one sentence. */
function Headline({t, mode, summary, run, lateRun, reduced}: {t: ReturnType<typeof useT>; mode: Mode; summary: HomeSummary; run: boolean; /** the late counts wait for the map's opening (highways) */ lateRun?: boolean; reduced: boolean}) {
  const C = (v: number, late = false, d = 1.2) => <Counter hero className={late ? 'num num-late' : 'num'} value={v} run={late ? lateRun ?? run : run} reduced={reduced} duration={d} />;
  const M = summary.metro;
  const R = summary.rail;
  const rBuilding = R ? (R.by_status?.under_construction ?? 0) + (R.by_status?.partly_commissioned ?? 0) : 0;
  if (mode === 'metro' && M) return <>{rich(t, 'home.metro_sentence', {late: C(M.building_late, true, 1.6), total: C(M.building)}, {n: M.building_late})}</>;
  if (mode === 'rail' && R)
    return <>{rich(t, 'home.mode.rail_sentence', {building: C(rBuilding), late: C(R.late, true, 1.6), with_target: C(R.with_target)}, {n: rBuilding, late_n: R.late})}</>;
  if (mode === 'all')
    return (
      <>
        {rich(
          t,
          'home.mode.all_sentence',
          {h_late: C(summary.uc_late, true, 1.6), h_total: C(summary.uc_total), m_late: C(M?.building_late ?? 0, true, 1.6), m_total: C(M?.building ?? 0), r_late: C(R?.late ?? 0, true, 1.6), r_target: C(R?.with_target ?? 0)},
          {n: summary.uc_late},
        )}
      </>
    );
  return <>{rich(t, 'home.sentence', {late: C(summary.uc_late, true, 1.6), total: C(summary.uc_total)}, {n: summary.uc_late})}</>;
}

const METRO_ORDER = ['fully_open', 'partly_open', 'under_construction', 'approved_not_started', 'awaiting_approval', 'on_hold', 'not_confirmed'];
const RAIL_ORDER = ['under_construction', 'partly_commissioned', 'commissioned', 'sanctioned', 'sanctioned_not_started', 'dpr', 'survey', 'announced', 'dropped', 'not_published'];
/** The colour key of metro lines or rail works: every status the data has, with its count (lines and works, as the
 *  lists count them), the line style it is drawn in, and the page with all of them. */
function ModeKey({t, kind, summary, heading, hint}: {t: ReturnType<typeof useT>; kind: 'metro' | 'rail'; summary: HomeSummary; heading: boolean; hint?: string | null}) {
  const by = (kind === 'metro' ? summary.metro?.by_status : summary.rail?.by_status) ?? {};
  const order = kind === 'metro' ? METRO_ORDER : RAIL_ORDER;
  const sw = (solid: boolean, colour: string, op = 1) => (
    <svg className="sw" viewBox="0 0 30 10" aria-hidden="true">
      <line x1="3" y1="5" x2="27" y2="5" stroke={colour} strokeWidth="3" strokeDasharray={solid ? undefined : '5 3'} strokeOpacity={op} strokeLinecap={solid ? 'round' : undefined} />
    </svg>
  );
  const style = (k: string) =>
    kind === 'metro'
      ? sw(k === 'fully_open' || k === 'partly_open', 'var(--metro-neutral)', ['fully_open', 'partly_open', 'under_construction'].includes(k) ? 1 : 0.45)
      : sw(k === 'commissioned', k === 'commissioned' ? 'var(--done)' : 'var(--rail)', ['under_construction', 'partly_commissioned', 'commissioned'].includes(k) ? 1 : 0.45);
  const rows = order.filter((k) => (by[k] ?? 0) > 0);
  const drawn = kind === 'metro' ? summary.metro?.drawn ?? 0 : summary.rail?.drawn ?? 0;
  const total = kind === 'metro' ? summary.metro?.lines ?? 0 : summary.rail?.projects ?? 0;
  return (
    <div className="key-group" data-slot={'key-' + kind}>
      {heading ? <h3 className="key-gh">{t('home.mode.' + kind)}</h3> : null}
      {hint ? <p className="key-hint" data-slot="metro-hint">{hint}</p> : null}
      <ul className="key-list key-static">
        {rows.map((k) => (
          <li key={k} className="key-srow" data-status={k}>
            {style(k)}
            <span className="lab">{t((kind === 'metro' ? 'metro.status.' : 'rail.status_short.') + k)}</span>
            <span className="count">{num(by[k])}</span>
          </li>
        ))}
        {kind === 'rail' && summary.rail?.approx ? (
          <li className="key-srow" data-status="approx">
            {sw(false, 'var(--rail)', 0.7)}
            <span className="lab">{t('home.mode.approx_line')}</span>
            <span className="count">{num(summary.rail.approx)}</span>
          </li>
        ) : null}
      </ul>
      <p className="key-hint" data-slot={'key-' + kind + '-drawn'}>
        {t('home.mode.drawn', {drawn: num(drawn), n: num(total)})}{' '}
        <Link prefetch={false} href={kind === 'metro' ? '/metro/' : '/rail/'}>
          {kind === 'metro' ? t('home.metro_link') : t('home.mode.rail_link')}
        </Link>
      </p>
    </div>
  );
}

/** The note under the map, for the mode on screen: its sources, their date, and what has no line to draw. */
function MapNote({t, mode, summary}: {t: ReturnType<typeof useT>; mode: Mode; summary: HomeSummary}) {
  if (summary.data_mode !== 'backend') return <>{t('site.fixture_note', {date: date(t, summary.as_of)})}</>;
  const M = summary.metro;
  const R = summary.rail;
  const hw = summary.geometry.none ?? 0;
  if (mode === 'metro' && M) return <>{t('home.mode.note_metro', {date: date(t, M.as_of ?? summary.as_of), none: num(M.not_drawn ?? M.lines - M.drawn), n: num(M.lines)})}</>;
  if (mode === 'rail' && R) return <>{t('home.mode.note_rail', {date: date(t, R.as_of ?? summary.as_of), approx: num(R.approx ?? 0), exact: num(R.exact ?? 0), none: num(R.none ?? R.projects - R.drawn), n: num(R.projects)})}</>;
  if (mode === 'all') return <>{t('home.mode.note_all', {date: date(t, summary.as_of), h: num(hw), m: num(M ? M.not_drawn ?? M.lines - M.drawn : 0), r: num(R ? R.none ?? R.projects - R.drawn : 0)})}</>;
  return <>{t('site.data_note', {date: date(t, summary.as_of), none: hw.toLocaleString('en-IN'), n: hw})}</>;
}
