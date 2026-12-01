'use client';
// The living map's shell (docs/redesign/navigation.md). It sits in both layouts (app/(en)/layout.tsx and
// app/[lang]/layout.l10n.tsx) and owns the page's ONE map instance and the in-page panels.
//
//   - A page asks for the map by rendering <MapSlot/> where the map should appear and declaring what it wants to see
//     with useMapIntent({...}) (or <MapIntent intent={...}/> from a server page). No slot: no shell map (pages with
//     their own map, wave 1's project / corridor / metro / rail pages, simply opt out).
//   - The map is rendered by the shell (a portal into a box the slot adopts), so panels opening and closing inside
//     the page never reload it. Between pages (plain anchors, full loads) the camera is handed over in sessionStorage
//     and a cross-document view transition morphs the map box (lib/camera.ts, globals.css).
//   - Panels: usePanel().open({kind, id}) shows a project / corridor / metro / rail panel over the page and pushes the
//     item's real URL; back / forward restore; a reload of that URL gets the full static page.
//   - The stage (docs/redesign/shell.md): a page with a slot is a stage page. CSS fixes the slot over the part of the
//     window the sheet leaves free and lets the map's box run on under the sheet and the bar (full bleed); the room the
//     sheet and the bar take is measured here (slot box against map box) and becomes the map's own padding, so every
//     fit and flight (the shell's and the pages' own) lands in the visible part of the map.
import {createContext, useCallback, useContext, useEffect, useLayoutEffect, useMemo, useRef, useState} from 'react';
import {createPortal} from 'react-dom';
import dynamic from 'next/dynamic';
import type {MapApi, Opening} from '../map/india-map';
import {decideTier, staticTier, type Tier} from '@/lib/tier';
import {openingSeen, markOpeningSeen} from '@/lib/camera';
import {prefersReduced} from '@/lib/motion';
import {PanelHost, panelHref, type PanelTarget, type PanelView} from './panel';
import {useT} from '../i18n-client';
import {withBase} from '../link';

const IndiaMap = dynamic(() => import('../map/india-map'), {ssr: false});
type MapProps = React.ComponentProps<typeof IndiaMap>;
type BBox = [number, number, number, number];

/** What a page wants the shell's map to show. Everything but `map` is plain data (a server page can send it). */
export type MapIntent = {
  /** where the camera goes: all of India (default), a box [w, s, e, n] */
  camera?: 'india' | {bounds: BBox};
  /** ids of the lines to light (the others stay as they are) */
  highlight?: string[] | null;
  /** which layers are on (home: the filter chips) */
  layers?: MapProps['layers'];
  /** approximate routes: shown dashed and faded ('show', corridor and project pages) or left off the map */
  approx?: 'show' | 'hide';
  /** how the map arrives on this page: the visit's opening shot (home) or a flight from the previous camera */
  opening?: 'auto' | 'none';
  /** anything else of the map's own props (callbacks, the card a tap opens, extra tools) */
  map?: Partial<MapProps>;
};

type Shell = {
  setIntent: (owner: string, intent: MapIntent | null) => void;
  setSlot: (el: HTMLElement | null) => void;
  panel: {open: (t: PanelTarget, view?: PanelView | null) => void; close: () => void};
  /** the map's API once it is ready (fit, replay, the time machine) */
  api: () => MapApi | null;
  onApi: (f: (api: MapApi | null) => void) => () => void;
  tier: () => Tier;
};
const ShellCtx = createContext<Shell | null>(null);
/** the panel open right now (re-renders only its readers) */
const PanelCtx = createContext<PanelTarget | null>(null);

export function MapShell({children}: {children: React.ReactNode}) {
  const t = useT();
  const [intent, setIntentState] = useState<MapIntent | null>(null);
  const [slot, setSlotState] = useState<HTMLElement | null>(null);
  const [tier, setTier] = useState<Tier | null>(null);
  const [panel, setPanel] = useState<{target: PanelTarget; view: PanelView | null} | null>(null);
  const [panelCam, setPanelCam] = useState<{fitTo: BBox | null; picked: MapProps['picked']; focusIds: string[] | null} | null>(null);
  const [host, setHost] = useState<HTMLDivElement | null>(null);
  const apiRef = useRef<MapApi | null>(null);
  const apiSubs = useRef(new Set<(api: MapApi | null) => void>());
  const owners = useRef(new Map<string, MapIntent>());
  const tierRef = useRef<Tier>('mid');
  const returnFocus = useRef<HTMLElement | null>(null);
  // the room the sheet and the bar take over the map's box (full bleed on wide screens; none on phones)
  const [stageIns, setStageIns] = useState<Insets | null>(null);

  // the device tier: static signals now, a short frame probe only when they say "high"
  useEffect(() => {
    const s = staticTier();
    const apply = (v: Tier) => {
      tierRef.current = v;
      document.documentElement.dataset.tier = v;
      setTier(v);
    };
    if (s.tier !== 'high' || s.forced) apply(s.tier);
    else decideTier().then((v) => apply(v.tier));
  }, []);

  const shell = useMemo<Shell>(
    () => ({
      setIntent(owner, i) {
        if (i) owners.current.set(owner, i);
        else owners.current.delete(owner);
        // the latest page intent wins (one page, usually one owner)
        const all = [...owners.current.values()];
        setIntentState(all.length ? all[all.length - 1] : null);
      },
      setSlot(el) {
        setSlotState(el);
      },
      panel: {
        open(target, view = null) {
          if (!document.querySelector('.lm-panel[data-open="true"]')) returnFocus.current = document.activeElement as HTMLElement | null;
          const href = panelHref(target, view);
          // the item's real URL; a reload of it gets the full static page
          if (href) {
            const url = withBase(t.href(href));
            if (history.state?.kchPanel) history.replaceState({kchPanel: target, kchView: view}, '', url);
            else history.pushState({kchPanel: target, kchView: view}, '', url);
          }
          setPanel({target, view});
          apiRef.current?.setTime(null);
        },
        close() {
          if (history.state?.kchPanel) history.back();
          else setPanel(null);
        },
      },
      api: () => apiRef.current,
      onApi(f) {
        apiSubs.current.add(f);
        f(apiRef.current);
        return () => void apiSubs.current.delete(f);
      },
      tier: () => tierRef.current,
    }),
    [t],
  );

  // back / forward: the panel follows the history entry
  useEffect(() => {
    const onPop = () => {
      const st = history.state as {kchPanel?: PanelTarget; kchView?: PanelView | null} | null;
      setPanel(st?.kchPanel ? {target: st.kchPanel, view: st.kchView ?? null} : null);
    };
    addEventListener('popstate', onPop);
    return () => removeEventListener('popstate', onPop);
  }, []);
  // closing gives focus back to where the reader was
  useEffect(() => {
    if (!panel && returnFocus.current?.isConnected) {
      returnFocus.current.focus({preventScroll: true});
      returnFocus.current = null;
    }
  }, [panel]);

  // the map's box: created once, adopted by whichever slot the page renders
  useLayoutEffect(() => {
    if (!slot) return;
    let el = host;
    if (!el) {
      el = document.createElement('div');
      el.className = 'shell-map';
      setHost(el);
    }
    slot.appendChild(el);
    // measured now, before the map is made, so its first frame is already framed for the visible part
    const box = slot.parentElement;
    if (!box) return;
    const measure = () => setStageIns((prev) => {
      const next = coverOf(box, el!);
      return prev && sameIns(prev, next) ? prev : next;
    });
    measure();
    const ro = new ResizeObserver(measure);
    ro.observe(box);
    ro.observe(el);
    addEventListener('resize', measure);
    return () => {
      ro.disconnect();
      removeEventListener('resize', measure);
    };
  }, [slot, host]);

  // phones: an open panel lifts the map's band over the sheet (shell.css), so the item it flies to is in view
  useEffect(() => {
    const on = !!panel;
    document.documentElement.toggleAttribute('data-panel-open', on);
    return () => document.documentElement.removeAttribute('data-panel-open');
  }, [panel]);

  const reduced = useMemo(() => (typeof window === 'undefined' ? false : prefersReduced()), []);
  const opening: Opening = useMemo(() => {
    if (!tier || reduced || intent?.opening === 'none' || openingSeen()) return 'none';
    return tier === 'high' ? 'globe' : tier === 'mid' ? 'settle' : 'none';
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [tier]);

  const page = intent?.map ?? {};
  // the sheet and the bar over a full-bleed map: the map's own padding (india-map.tsx `stage`)
  const stage = stageIns && (stageIns.top || stageIns.right || stageIns.bottom || stageIns.left) ? stageIns : null;
  const camera = intent?.camera && intent.camera !== 'india' ? intent.camera.bounds : null;
  const props: MapProps = {
    variant: 'home',
    cue: null,
    focusIds: intent?.highlight ?? null,
    fitTo: camera,
    intro: false,
    reduced,
    ariaLabel: '',
    layers: intent?.layers,
    ...(intent?.approx ? {approx: intent.approx} : {}),
    ...page,
    // an open panel takes the camera and lights its item; closing it gives the page its view back
    ...(panelCam ? {fitTo: panelCam.fitTo ?? page.fitTo ?? camera, picked: panelCam.picked ?? null, focusIds: panelCam.focusIds ?? page.focusIds ?? null, popup: null, quiet: panel?.target.kind === 'project' || panel?.target.kind === 'corridor'} : {}),
    stage,
    tier: tier ?? 'mid',
    relief: tier === 'high',
    opening,
    vtName: 'map',
    onApi: (api) => {
      apiRef.current = api;
      apiSubs.current.forEach((f) => f(api));
      page.onApi?.(api);
    },
    onReady: () => {
      // the bar's hairline plays the map's arrival: the opening shot, or the flight from the last page's camera
      if (opening === 'globe' || opening === 'settle') film(opening === 'globe' ? 6300 : 4400, true);
      else if (!reduced && tierRef.current !== 'low') film(1300, false);
      markOpeningSeen();
      page.onReady?.();
    },
    onIntroDone: () => {
      endFilm(true);
      page.onIntroDone?.();
    },
  };
  const mapReady = !!slot && !!host && !!tier && !!intent;

  return (
    <ShellCtx.Provider value={shell}>
      <PanelCtx.Provider value={panel?.target ?? null}>
        {children}
        {mapReady ? createPortal(<IndiaMap {...props} />, host!) : null}
        <PanelHost
          target={panel?.target ?? null}
          view={panel?.view ?? null}
          onClose={shell.panel.close}
          onCamera={setPanelCam}
          reduced={reduced}
        />
      </PanelCtx.Provider>
    </ShellCtx.Provider>
  );
}

type Insets = {top: number; right: number; bottom: number; left: number};
/** How far the map's box runs past the slot on each side (the sheet and the bar over it); 0 when they match. */
function coverOf(slot: Element, map: Element): Insets {
  const s = slot.getBoundingClientRect();
  const m = map.getBoundingClientRect();
  const d = (v: number) => Math.max(0, Math.round(v));
  return {top: d(s.top - m.top), right: d(m.right - s.right), bottom: d(m.bottom - s.bottom), left: d(s.left - m.left)};
}
const sameIns = (a: Insets, b: Insets) => a.top === b.top && a.right === b.right && a.bottom === b.bottom && a.left === b.left;

// The bar's hairline (shell.css) shows the map's opening while it plays: html[data-opening] with its length
let filmTimer = 0;
let filmIsOpening = false;
function film(ms: number, isOpening: boolean) {
  const root = document.documentElement;
  root.style.setProperty('--film-dur', ms + 'ms');
  root.dataset.opening = '';
  filmIsOpening = isOpening;
  clearTimeout(filmTimer);
  filmTimer = window.setTimeout(() => endFilm(false), ms + 200);
}
function endFilm(onlyOpening: boolean) {
  if (onlyOpening && !filmIsOpening) return;
  clearTimeout(filmTimer);
  delete document.documentElement.dataset.opening;
}

/** Below 1024 px the map keeps a band at the top and the sheet scrolls up over it: is the band covered now? */
export function mapCovered(): boolean {
  return typeof window !== 'undefined' && !matchMedia('(min-width: 1024px)').matches && window.scrollY > 24;
}
/** Before the reader is asked to watch the map (a fly-through, "show on map"): below 1024 px, bring the sheet back to
 *  rest so the map's band is in view, and resolve once it is (at once on wide screens or when the band is clear). */
export function revealMap(): Promise<void> {
  if (!mapCovered()) return Promise.resolve();
  const reduced = prefersReduced();
  return new Promise((res) => {
    let done = false;
    let timer = 0;
    const end = () => {
      if (done) return;
      done = true;
      removeEventListener('scrollend', end);
      clearTimeout(timer);
      res();
    };
    addEventListener('scrollend', end);
    timer = window.setTimeout(end, reduced ? 60 : 900);
    window.scrollTo({top: 0, behavior: reduced ? 'auto' : 'smooth'});
  });
}

/** The shell, for pages: intents, slots, panels, the map's API. Null outside a MapShell. */
export function useShell(): Shell | null {
  return useContext(ShellCtx);
}
/** The panel open right now, if any. */
export function useOpenPanel(): PanelTarget | null {
  return useContext(PanelCtx);
}

let ownerSeq = 0;
/** Declare what the shell's map should show while this component is mounted (updated on every render). */
export function useMapIntent(intent: MapIntent | null) {
  const shell = useContext(ShellCtx);
  const id = useRef<string>('');
  if (!id.current) id.current = 'o' + ++ownerSeq;
  useEffect(() => {
    shell?.setIntent(id.current, intent);
  });
  useEffect(() => () => shell?.setIntent(id.current, null), [shell]);
}

/** For server pages: the same, as a component with plain data. */
export function MapIntentDecl({intent}: {intent: MapIntent}) {
  useMapIntent(intent);
  return null;
}

/** Where the shell's map appears on this page (sized by CSS). The map never renders without a slot. */
export function MapSlot({className, children}: {className?: string; children?: React.ReactNode}) {
  const shell = useContext(ShellCtx);
  const ref = useCallback(
    (el: HTMLDivElement | null) => {
      shell?.setSlot(el);
    },
    [shell],
  );
  return (
    <div className={'map-slot' + (className ? ' ' + className : '')}>
      <div ref={ref} className="map-slot-host" />
      {children}
    </div>
  );
}
