'use client';
// The map on corridor, metro and rail pages: the national picture dimmed, with this page's lines over it. Exact routes
// solid, approximate ones dashed, faded, labelled in the legend and in a tooltip. Hovering a list row lights its line;
// tapping a line opens its card next to it (with a link to its page), and the line stays lit while the card is open.
import {useEffect, useState} from 'react';
import dynamic from 'next/dynamic';
import {previousCamera} from '@/lib/camera';
import Link from '@/components/link';
import {useReducedMotion} from 'motion/react';
import {useT} from '../i18n-client';
import type {MapApi, Overlay, PickInfo, Picked} from '../map/india-map';
import {Fit, India} from '../icons';
import {CardShell, LineCard, StationCard} from '../map/map-cards';
import {ProjectCard} from '../project-card';
import {StatusChip, MetroChip, RailChip, ProgressBar} from '../ui';
import {loadSearch, type Prepared} from '../search/search-index';
import type {StatusKey} from '@/lib/status';
import {NO_PAGE} from '@/lib/paths';
import type {T} from '@/i18n';

const IndiaMap = dynamic(() => import('../map/india-map'), {ssr: false});

export type LegendItem = {kind: 'exact' | 'approx' | 'dash' | 'long' | 'dot' | 'station' | 'station-est' | 'roundel' | 'roundel-est' | 'interchange' | 'ramp' | 'depot'; label: string; colour?: string};

/** A card for one overlay line, built on the server (plain data): what a tap on that line shows. */
export type OverlayCard = {
  title: string;
  sub?: string | null;
  chip: {kind: 'status'; s: StatusKey; label?: string | null} | {kind: 'metro' | 'rail'; status: string; late: boolean};
  /** the one fact that goes with the chip ("Late by 3 yr", "Opened 2 yr 11 mo late") */
  fact?: string | null;
  late?: boolean;
  cost?: string | null;
  pct?: number | null;
  href?: string | null;
  /** this page's own line: no link, no "not in this preview" note */
  self?: boolean;
};

let hoverBus: ((id: string | null) => void) | null = null;
/** List rows call this on hover / focus to light their line on the map. */
export function hoverOverlay(id: string | null) {
  hoverBus?.(id);
}

function OverlayCardView({c, t}: {c: OverlayCard; t: T}) {
  const body = (
    <>
      <div className="pcard-top">
        {c.chip.kind === 'status' ? (
          <StatusChip s={c.chip.s} t={t} short label={c.chip.label ?? undefined} />
        ) : c.chip.kind === 'metro' ? (
          <MetroChip status={c.chip.status} late={c.chip.late} t={t} />
        ) : (
          <RailChip status={c.chip.status} late={c.chip.late} t={t} short />
        )}
        {c.fact ? <span className={c.late ? 'late-by' : 'meta'}>{c.fact}</span> : null}
      </div>
      <h3>{c.title}</h3>
      {c.sub ? <p className="pcard-sub">{c.sub}</p> : null}
      {c.cost ? (
        <div className="pcard-row">
          <span />
          <span className="cost">{c.cost}</span>
        </div>
      ) : null}
      {c.pct !== null && c.pct !== undefined && c.chip.kind === 'status' ? (
        <div className="pcard-prog">
          <ProgressBar pct={c.pct} s={c.chip.s} label={t('a11y.progress', {pct: c.pct.toFixed(0)})} />
          <span>{t('card.progress', {pct: c.pct % 1 ? c.pct.toFixed(1) : c.pct.toFixed(0)})}</span>
        </div>
      ) : null}
      {!c.href && !c.self ? <span className="note">{t(NO_PAGE)}</span> : null}
    </>
  );
  return c.href ? (
    <Link prefetch={false} className="pcard" href={c.href}>
      {body}
    </Link>
  ) : (
    <div className="pcard">{body}</div>
  );
}

/**
 * What a tap on the map opens, shared by the corridor / metro / rail map and the project map: this page's own lines
 * (cards from the server), neighbouring highway projects (from the search index, loaded on the first tap), metro and
 * rail lines, and stations.
 */
export function useMapPick(t: T, cards?: Record<string, OverlayCard>) {
  const [picked, setPicked] = useState<Picked | null>(null);
  const [what, setWhat] = useState<{kind: 'overlay' | 'project'; id: string} | {kind: 'other'; info: PickInfo} | null>(null);
  const [ix, setIx] = useState<Prepared | null>(null);
  const close = () => {
    setPicked(null);
    setWhat(null);
  };
  const handlers = {
    onClosePopup: close,
    onOverlayPick: (id: string | null, at?: [number, number]) => {
      if (!id || !at || !cards?.[id]) return close();
      setWhat({kind: 'overlay', id});
      setPicked({id, kind: 'overlay', at});
    },
    onPick: (id: string | null, at?: [number, number]) => {
      if (!id || !at) return close();
      setWhat({kind: 'project', id});
      setPicked({id, kind: 'highway', at});
      if (!ix) loadSearch(t.locale).then(setIx).catch(() => {});
    },
    onPickOther: (info: PickInfo | null, at?: [number, number]) => {
      if (!info || !at) return close();
      setWhat({kind: 'other', info});
      setPicked({id: info.id, kind: info.kind === 'station' ? 'station' : info.kind === 'metro' ? 'metro' : 'rail', at});
    },
  };
  let content: React.ReactNode = null;
  if (what?.kind === 'overlay' && cards?.[what.id]) content = <OverlayCardView c={cards[what.id]} t={t} />;
  else if (what?.kind === 'project') {
    const p = ix ? ix.projects[ix.byId.get(what.id) ?? -1] : null;
    content = p ? <ProjectCard p={p} t={t} asOf={ix!.as_of} /> : <p className="pcard map-pop-wait">{t('map.card_loading')}</p>;
  } else if (what?.kind === 'other') content = what.info.kind === 'station' ? <StationCard info={what.info} t={t} /> : <LineCard info={what.info} t={t} />;
  const popup = content ? (
    <CardShell onClose={close} t={t}>
      {content}
    </CardShell>
  ) : null;
  return {picked: content ? picked : null, popup, handlers};
}

export function OverlayMap({overlay, bbox, name, legend, highways = true, cards, stations}: {overlay: Overlay; bbox: [number, number, number, number] | null; name: string; legend: LegendItem[]; highways?: boolean; cards?: Record<string, OverlayCard>; stations?: boolean}) {
  const t = useT();
  const reduced = !!useReducedMotion();
  const [mounted, setMounted] = useState(false);
  const [ready, setReady] = useState(false);
  const [failed, setFailed] = useState(false);
  const [target, setTarget] = useState<[number, number, number, number] | null>(null);
  const [api, setApi] = useState<MapApi | null>(null);
  const [hover, setHover] = useState<string | null>(null);
  const pick = useMapPick(t, cards);
  useEffect(() => {
    // arriving from another page's map: start at its camera and fly straight to this page's lines
    const prev = previousCamera();
    if (prev && !prev.samePage && bbox) setTarget(bbox);
    setMounted(true);
    hoverBus = setHover;
    return () => {
      hoverBus = null;
    };
  }, []);
  useEffect(() => {
    if (!ready || !bbox) return;
    const id = setTimeout(() => setTarget(bbox), reduced ? 0 : 450);
    return () => clearTimeout(id);
  }, [ready, bbox, reduced]);
  return (
    <>
      <div className="map-legend">
        {legend.map((l, i) => (
          <span key={i} className="legend-pill">
            <svg width="22" height="8" viewBox="0 0 22 8" aria-hidden="true">
              {l.kind === 'station' ? (
                <circle cx="11" cy="4" r="3" fill="var(--surface)" stroke={l.colour ?? 'var(--ink-2)'} strokeWidth="1.6" />
              ) : (
                <line
                  x1="2"
                  y1="4"
                  x2="20"
                  y2="4"
                  stroke={l.colour ?? 'var(--ink)'}
                  strokeWidth={l.kind === 'approx' ? 2 : 3}
                  strokeLinecap="round"
                  strokeOpacity={l.kind === 'approx' ? 0.75 : 1}
                  strokeDasharray={l.kind === 'approx' ? '1.6 3' : l.kind === 'dash' ? '5 3' : l.kind === 'dot' ? '0.5 3' : undefined}
                />
              )}
            </svg>
            {l.label}
          </span>
        ))}
      </div>
      {mounted && !failed ? (
        <IndiaMap
          variant="project"
          vtName="map"
          cue={null}
          focusIds={null}
          selected={null}
          fitTo={target}
          intro={false}
          reduced={reduced}
          ariaLabel={t('list.label', {label: t('project.on_map'), text: name})}
          onApi={setApi}
          overlay={overlay}
          overlayHover={hover}
          layers={{highways}}
          popup={pick.popup}
          picked={pick.picked}
          {...pick.handlers}
          stationLabels={stations ? 'always' : null}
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

/** A list row that lights its line on the map while hovered or focused. */
export function HoverRow({id, children, className, as = 'li'}: {id: string; children: React.ReactNode; className?: string; as?: 'li' | 'div'}) {
  const El = as;
  return (
    <El className={className} onMouseEnter={() => hoverOverlay(id)} onMouseLeave={() => hoverOverlay(null)} onFocus={() => hoverOverlay(id)} onBlur={() => hoverOverlay(null)}>
      {children}
    </El>
  );
}
