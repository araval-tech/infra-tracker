'use client';
// The time machine on the home map: a slider and Play, from the earliest start date to the latest scheduled date of
// the work being built, with today marked. The map (components/map/timeline.ts) draws each route from its start
// date, turns it late when its scheduled date (NHAI) passes while it is still being built today, and at today fills it
// to NHAI's work-done share. The count beside the date is the home headline's own set (d/shell.json `hl`).
//
// Motion: one frame loop while playing (paused when the tab is hidden or the map off-screen), nothing after; under
// reduced motion or on the low tier the years step once a second and the fill appears at once.
import {useEffect, useMemo, useRef, useState} from 'react';
import type {MapApi} from '../map/india-map';
import {countBelow, type ShellData} from '../map/timeline';
import {useT} from '../i18n-client';
import {date, num} from '@/i18n';
import {frameLoop, type FrameLoop} from '@/lib/motion';
import type {Tier} from '@/lib/tier';

const DAY = 86400000;
const iso = (d: number) => new Date(Math.round(d) * DAY).toISOString().slice(0, 10);
const yearOf = (d: number) => new Date(d * DAY).getUTCFullYear();

type Props = {
  api: MapApi | null;
  reduced: boolean;
  tier: Tier;
  /** when this changes (a place, a panel, a filter), the map goes back to today's picture */
  resetKey: string;
  onActive?: (on: boolean) => void;
};

export function TimeMachine({api, reduced, tier, resetKey, onActive}: Props) {
  const t = useT();
  const [data, setData] = useState<ShellData | null>(null);
  const [day, setDay] = useState<number | null>(null); // null: today's map (the time machine is off)
  const [playing, setPlaying] = useState(false);
  const [fill, setFill] = useState(0);
  const track = useRef<HTMLDivElement>(null);
  const root = useRef<HTMLElement>(null);
  const loop = useRef<FrameLoop | null>(null);
  const timer = useRef(0);
  const st = useRef({day: 0, fill: 0, phase: 'past' as 'past' | 'fill' | 'future'});
  const calm = reduced || tier === 'low';

  // the data loads once the map is up (17 KB gzipped)
  useEffect(() => {
    if (!api) return;
    let live = true;
    const go = () => api.shell().then((d) => live && setData(d)).catch(() => {});
    const w = window as Window & {requestIdleCallback?: (f: () => void, o?: {timeout: number}) => number};
    if (w.requestIdleCallback) w.requestIdleCallback(go, {timeout: 3000});
    else setTimeout(go, 800);
    return () => {
      live = false;
    };
  }, [api]);

  const today = data?.today ?? 0;
  const range = data?.range ?? null;
  // records with no scheduled date are counted at today only (the headline's own number), never in the replay
  const onTime = useMemo(() => (data ? data.hl.due.filter((r) => !r[1] && r[0] >= 0).map((r) => r[0]) : []), [data]);
  const allDue = useMemo(() => (data ? data.hl.due.filter((r) => r[0] >= 0).map((r) => r[0]) : []), [data]);

  // ---- the map follows the state (one call per frame while playing)
  useEffect(() => {
    if (!api) return;
    api.setTime(day, day === null ? 0 : fill);
  }, [api, day, fill]);
  useEffect(() => onActive?.(day !== null), [day, onActive]);

  const stop = () => {
    loop.current?.stop();
    clearInterval(timer.current);
    setPlaying(false);
  };
  const exit = () => {
    stop();
    setDay(null);
    setFill(0);
  };
  // something else took the map: back to today's picture
  const first = useRef(true);
  useEffect(() => {
    if (first.current) {
      first.current = false;
      return;
    }
    exit();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [resetKey]);
  // gone mid-replay (a place, a panel or another mode took the map): the map goes back to today's picture
  const latest = useRef({api, day, onActive});
  latest.current = {api, day, onActive};
  useEffect(
    () => () => {
      loop.current?.destroy();
      clearInterval(timer.current);
      const L = latest.current;
      if (L.day !== null) {
        L.api?.setTime(null, 0);
        L.onActive?.(false);
      }
    },
    [],
  );

  if (!data || !range) return null;

  /** days per second of film: the sparse early years go faster */
  const speed = (d: number) => (d < Date.UTC(2012, 0, 1) / DAY ? 1500 : 620);
  const play = () => {
    if (playing) return stop();
    let from = day ?? range[0];
    // from today, Play goes on into what falls due; from the end (or today on a second visit), from the start
    st.current.phase = from >= today - 0.5 && from < range[1] - 30 && day !== null ? 'future' : 'past';
    if (st.current.phase === 'past' && (day === null || from >= today - 0.5)) from = range[0];
    st.current.day = from;
    st.current.fill = 0;
    setFill(0);
    setDay(from);
    setPlaying(true);
    loop.current?.destroy();
    clearInterval(timer.current);
    const step = (dt: number) => {
        const s = st.current;
        if (s.phase === 'past') {
          s.day = Math.min(today, s.day + (calm ? 365.25 : speed(s.day) * dt));
          if (s.day >= today) {
            s.day = today;
            s.phase = 'fill';
          }
          setDay(s.day);
          return true;
        }
        if (s.phase === 'fill') {
          s.fill = calm ? 1 : Math.min(1, s.fill + dt / 1.1);
          setFill(s.fill);
          if (s.fill >= 1) {
            setPlaying(false);
            return false;
          }
          return true;
        }
        s.day = Math.min(range[1], s.day + (calm ? 365.25 : 520 * dt));
        setDay(s.day);
        if (s.day >= range[1]) {
          setPlaying(false);
          return false;
        }
        return true;
    };
    if (calm) {
      // reduced motion or the low tier: a year a second, no sweep, and no frame loop at all
      timer.current = window.setInterval(() => {
        if (!step(1)) clearInterval(timer.current);
      }, 1000);
      return;
    }
    loop.current = frameLoop(step, {el: root.current, fps: tier === 'high' ? 60 : 30});
    loop.current.wake();
  };

  const setFromX = (x: number) => {
    const r = track.current!.getBoundingClientRect();
    const u = Math.min(1, Math.max(0, (x - r.left) / r.width));
    stop();
    const d = range[0] + u * (range[1] - range[0]);
    // snapping to today shows the work-done fill
    const near = Math.abs(d - today) < (range[1] - range[0]) * 0.012;
    setDay(near ? today : d);
    setFill(near ? 1 : 0);
  };
  const onKey = (e: React.KeyboardEvent) => {
    const cur = day ?? today;
    const step = {ArrowRight: 30.44, ArrowUp: 30.44, ArrowLeft: -30.44, ArrowDown: -30.44, PageUp: 365.25, PageDown: -365.25}[e.key];
    let next: number | null = null;
    if (step) next = cur + step;
    else if (e.key === 'Home') next = range[0];
    else if (e.key === 'End') next = range[1];
    if (next === null) return;
    e.preventDefault();
    stop();
    next = Math.min(range[1], Math.max(range[0], next));
    // crossing today stops on it
    if ((cur < today && next > today) || (cur > today && next < today)) next = today;
    setDay(next);
    setFill(Math.abs(next - today) < 1 ? 1 : 0);
  };

  const d = day ?? today;
  const atToday = Math.abs(d - today) < 1;
  const u = (x: number) => ((x - range[0]) / (range[1] - range[0])) * 100;
  const when = date(t, iso(d), 'month');
  const late = data.hl.late;
  const n = d < today - 0.5 ? countBelow(allDue, d + 1) : late;
  const more = d > today + 0.5 ? countBelow(onTime, d + 1) : 0;
  const sentence = atToday
    ? t('tm.count_today', {date: date(t, data.as_of), late: num(late), total: num(data.hl.total), n: late})
    : d < today
      ? t('tm.count_past', {date: when, late: num(n), n})
      : t('tm.count_future', {date: when, more: num(more), late: num(late), n: more});
  const y0 = yearOf(range[0]), y1 = yearOf(range[1]);
  const ticks: number[] = [];
  for (let y = Math.ceil(y0 / 5) * 5; y <= y1; y += 5) ticks.push(y);

  return (
    <section ref={root} className="tm" aria-labelledby="tm-h" data-on={day !== null ? 'true' : undefined} data-playing={playing ? 'true' : undefined}>
      <h2 id="tm-h" className="sr-only">
        {t('tm.label')}
      </h2>
      <div className="tm-top">
        <button type="button" className="tm-play" onClick={play} aria-label={playing ? t('tm.pause') : t('tm.play')} title={playing ? t('tm.pause') : t('tm.play')}>
          {playing ? (
            <svg viewBox="0 0 20 20" aria-hidden="true">
              <rect x="5" y="4" width="3.4" height="12" rx="1" />
              <rect x="11.6" y="4" width="3.4" height="12" rx="1" />
            </svg>
          ) : (
            <svg viewBox="0 0 20 20" aria-hidden="true">
              <path d="M6 4.2v11.6c0 .6.7 1 1.2.6l8.6-5.8c.4-.3.4-1 0-1.3L7.2 3.6C6.7 3.3 6 3.6 6 4.2Z" />
            </svg>
          )}
        </button>
        <p className="tm-read" aria-live={playing ? 'off' : 'polite'}>
          <span className="tm-when">{day === null ? t('tm.today') : when}</span>
          <span className="tm-count">{day === null ? t('tm.invite') : sentence}</span>
        </p>
        {day !== null && !playing ? (
          <button type="button" className="chip-btn tm-exit" onClick={exit}>
            {t('tm.back_today')}
          </button>
        ) : null}
      </div>
      <div
        ref={track}
        className="tm-track"
        role="slider"
        tabIndex={0}
        aria-label={t('tm.slider')}
        aria-valuemin={y0}
        aria-valuemax={y1}
        aria-valuenow={yearOf(d)}
        aria-valuetext={day === null ? t('tm.today') + ', ' + date(t, data.as_of) : when}
        onKeyDown={onKey}
        onPointerDown={(e) => {
          (e.currentTarget as HTMLElement).setPointerCapture(e.pointerId);
          setFromX(e.clientX);
        }}
        onPointerMove={(e) => {
          if (e.buttons) setFromX(e.clientX);
        }}
      >
        <div className="tm-rail" aria-hidden="true">
          <span className="tm-past" style={{transform: `scaleX(${(Math.min(u(d), u(today)) / 100).toFixed(4)})`}} />
          <span className="tm-future" style={{left: u(today) + '%'}} />
          {ticks.map((y) => (
            <span key={y} className="tm-tick" style={{left: u(Date.UTC(y, 0, 1) / DAY) + '%'}}>
              <span>{y}</span>
            </span>
          ))}
          <span className="tm-now" style={{left: u(today) + '%'}} data-pulse={atToday && fill > 0 && fill < 1 ? 'true' : undefined}>
            <span className="tm-now-lab">{t('tm.today')}</span>
          </span>
          <span className="tm-head" style={{left: u(d) + '%'}} />
        </div>
      </div>
      {day !== null && !atToday ? (
        <ul className="tm-key" aria-label={t('tm.key_label')}>
          <li>
            <i data-k="building" aria-hidden="true" />
            {t('tm.key.building')}
          </li>
          <li>
            <i data-k="late" aria-hidden="true" />
            {t('tm.key.late')}
          </li>
          <li>
            <i data-k="past" aria-hidden="true" />
            {t('tm.key.past')}
          </li>
        </ul>
      ) : null}
      <p className="tm-note">{day !== null && atToday && fill > 0 ? t('tm.fill_note') : t('tm.note')}</p>
    </section>
  );
}
