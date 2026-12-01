'use client';
// /builders/: a bar-chart race of the published value of works contracts each builder has been awarded, added up
// year by year (wave 2). Real award data only (builders.json: contracts with an award date and a value in their
// list); one series colour. The server draws the final year (complete without JavaScript, under reduced motion and
// on the low tier, where the slider steps through the years without motion). With motion on it plays once as it
// comes into view; Play / Pause, Replay and the year slider are always there. Frames come from motion.ts frameLoop:
// it stops when the race ends and pauses while the chart is off-screen or the tab is hidden.
import {useEffect, useRef, useState} from 'react';
import {useT} from '../i18n-client';
import {num} from '@/i18n';
import {frameLoop, ease, type FrameLoop} from '@/lib/motion';
import {groupIndian} from '@/lib/format';
import {motionOn} from './hub-motion';
import './race.css';
import {Reset} from '../icons';

export type RaceData = {years: string[]; rows: {slug: string; name: string; href: string; v: number[]}[]};
const TOP = 10;
const PER_YEAR = 1.05; // seconds a year takes

/** the standings at a fractional year index: each row's value and rank */
function standings(d: RaceData, at: number) {
  const i = Math.min(d.years.length - 1, Math.floor(at));
  const f = Math.min(1, at - i);
  const vals = d.rows.map((r) => (i + 1 < d.years.length ? r.v[i] + (r.v[i + 1] - r.v[i]) * ease.inOut(f) : r.v[i]));
  const order = vals.map((v, k) => [v, k] as const).sort((a, b) => b[0] - a[0] || d.rows[a[1]].name.localeCompare(d.rows[b[1]].name));
  const rank = new Array<number>(vals.length);
  order.forEach(([, k], r) => (rank[k] = r));
  return {vals, rank, max: Math.max(1, order[0]?.[0] ?? 1)};
}

export function BuilderRace({data, unit}: {data: RaceData; unit: string}) {
  const t = useT();
  const last = data.years.length - 1;
  const box = useRef<HTMLDivElement>(null);
  const bars = useRef<(HTMLLIElement | null)[]>([]);
  const vals = useRef<(HTMLSpanElement | null)[]>([]);
  const yearEl = useRef<HTMLSpanElement>(null);
  const slider = useRef<HTMLInputElement>(null);
  const loop = useRef<FrameLoop | null>(null);
  const st = useRef({at: last, playing: false, y: new Map<number, number>()});
  const [playing, setPlaying] = useState(false);
  const [year, setYear] = useState(last);
  const [calm, setCalm] = useState(false);

  // the stage's measures, read once per play (and on resize), never per frame: a row's height (race.css --rowh), the
  // bars' room (race.css: 62% of the width, 46% on phones) and the gap before a bar's label
  const geo = useRef({H: 34, room: 0});
  const measure = () => {
    const el = box.current;
    if (!el) return;
    const w = el.clientWidth;
    geo.current = {H: parseFloat(getComputedStyle(el).getPropertyValue('--rowh')) || 34, room: w * (matchMedia('(max-width: 719px)').matches ? 0.46 : 0.62)};
  };
  // lay the bars out for a (fractional) year; `glide`: positions ease towards their rank (while playing). Only
  // transforms and the value text change per frame (no layout of the bars); returns whether every bar is in place
  const draw = (at: number, glide: boolean) => {
    const s = standings(data, at);
    const {H, room} = geo.current;
    let settled = true;
    data.rows.forEach((_, k) => {
      const el = bars.current[k];
      if (!el) return;
      const target = s.rank[k] * H;
      const prev = st.current.y.get(k) ?? target;
      const y = glide ? prev + (target - prev) * 0.22 : target;
      if (Math.abs(y - target) >= 0.5) settled = false;
      st.current.y.set(k, y);
      const frac = s.vals[k] / s.max;
      el.style.transform = `translateY(${y.toFixed(1)}px)`;
      el.style.opacity = s.vals[k] > 0 && s.rank[k] < TOP ? '1' : '0';
      el.dataset.live = '';
      el.style.setProperty('--f', frac.toFixed(4));
      el.style.setProperty('--x', (frac * room).toFixed(1) + 'px');
      const v = vals.current[k];
      if (v) v.textContent = groupIndian(Math.round(s.vals[k]));
    });
    if (yearEl.current) yearEl.current.textContent = data.years[Math.min(last, Math.floor(at + 0.0001))];
    return settled;
  };

  useEffect(() => {
    const on = motionOn();
    setCalm(!on);
    measure();
    draw(last, false);
    const onResize = () => (measure(), draw(st.current.at, false));
    addEventListener('resize', onResize);
    if (!on || !box.current) return () => removeEventListener('resize', onResize);
    let started = false;
    const L = frameLoop(
      (dt) => {
        const S = st.current;
        if (!S.playing) return false;
        S.at = Math.min(last, S.at + dt / PER_YEAR);
        // glide the last positions home after the final year
        const settled = draw(S.at, true);
        if (slider.current) slider.current.value = String(S.at);
        if (S.at >= last && settled) {
          S.playing = false;
          setPlaying(false);
          setYear(last);
          return false;
        }
        return true;
      },
      {el: box.current, fps: document.documentElement.dataset.tier === 'high' ? 60 : 30},
    );
    loop.current = L;
    // plays once as the chart comes into view
    const io = new IntersectionObserver(
      (es) => {
        if (started || !es.some((e) => e.isIntersecting)) return;
        started = true;
        io.disconnect();
        play(true);
      },
      {threshold: 0.45},
    );
    io.observe(box.current);
    return () => {
      io.disconnect();
      L.destroy();
      removeEventListener('resize', onResize);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const play = (fromStart: boolean) => {
    const S = st.current;
    measure();
    if (fromStart || S.at >= last) {
      S.at = 0;
      S.y.clear();
      draw(0, false);
    }
    S.playing = true;
    setPlaying(true);
    loop.current?.wake();
  };
  const pause = () => {
    st.current.playing = false;
    setPlaying(false);
    setYear(Math.round(st.current.at));
  };
  const scrub = (v: number) => {
    const S = st.current;
    S.playing = false;
    setPlaying(false);
    S.at = v;
    setYear(Math.round(v));
    draw(v, false);
  };

  // the server's frame: the final year
  const fin = standings(data, last);
  const H = 34;
  return (
    <figure className="br" aria-labelledby="br-title" data-slot="builder-race">
      <figcaption className="br-head">
        <span id="br-title" className="fv-title">
          {t('w2h.br.title')}
        </span>
        <span className="br-unit">{unit}</span>
      </figcaption>
      <div className="br-stage" ref={box} aria-hidden="true">
        <span className="br-year" ref={yearEl}>
          {data.years[year]}
        </span>
        <ol className="br-bars">
          {data.rows.map((r, k) => (
            <li
              key={r.slug}
              ref={(el) => void (bars.current[k] = el)}
              className="br-bar"
              style={{transform: `translateY(${fin.rank[k] * H}px)`, opacity: fin.rank[k] < TOP && fin.vals[k] > 0 ? 1 : 0, '--w': ((fin.vals[k] / fin.max) * 100).toFixed(2) + '%'} as React.CSSProperties}
            >
              <span className="br-fill" />
              <a className="br-name" href={r.href} tabIndex={-1}>
                {r.name}
              </a>
              <span className="br-val" ref={(el) => void (vals.current[k] = el)}>
                {num(Math.round(fin.vals[k]))}
              </span>
            </li>
          ))}
        </ol>
      </div>
      <div className="br-ctl">
        <button type="button" className="br-btn" onClick={() => (playing ? pause() : play(false))} aria-label={playing ? t('tm.pause') : t('tm.play')} title={playing ? t('tm.pause') : t('tm.play')} hidden={calm || undefined} data-slot="race-play">
          {playing ? (
            <svg viewBox="0 0 24 24" aria-hidden="true">
              <path d="M7 5h3.5v14H7zM13.5 5H17v14h-3.5z" />
            </svg>
          ) : (
            <svg viewBox="0 0 24 24" aria-hidden="true">
              <path d="M7 4.5v15l12.5-7.5z" />
            </svg>
          )}
        </button>
        <button type="button" className="br-btn is-ghost" onClick={() => play(true)} aria-label={t('w2h.br.replay')} title={t('w2h.br.replay')} hidden={calm || undefined} data-slot="race-replay">
          <Reset />
        </button>
        <label className="br-slider">
          <span className="sr-only">{t('w2h.br.year')}</span>
          <input ref={slider} type="range" min={0} max={last} step={calm ? 1 : 0.01} defaultValue={last} onChange={(e) => scrub(Number(e.target.value))} aria-valuetext={data.years[year]} />
          <span className="br-ticks" aria-hidden="true">
            <span>{data.years[0]}</span>
            <span>{data.years[last]}</span>
          </span>
        </label>
      </div>
      {/* the final standings as text (the moving bars are hidden from screen readers); no links here, so no keyboard
          stop is invisible: every builder is a link in the table below */}
      <ol className="sr-only">
        {data.rows
          .map((r, k) => ({r, v: fin.vals[k], rank: fin.rank[k]}))
          .filter((x) => x.rank < TOP && x.v > 0)
          .sort((a, b) => a.rank - b.rank)
          .map((x) => (
            <li key={x.r.slug}>
              {x.r.name}: {num(Math.round(x.v))} {unit}
            </li>
          ))}
      </ol>
    </figure>
  );
}
