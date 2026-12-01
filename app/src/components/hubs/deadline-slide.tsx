'use client';
// "Extended N times", drawn (the tender hubs' rows, wave 2): a small time axis from the tender's publication to its
// current bid deadline (or today), with the first deadline as a hollow mark and the current one as a solid mark.
// As the row scrolls into view, once, the deadline slides from the first date to the current one while its count
// ticks 1…N. The list files carry only the first and the current deadline (the per-tender files with every move are
// served through Pages Functions and are not fetched here), so the slide makes no stops: nothing in between is
// drawn as a date. Reduced motion and the low tier show the final state; without JavaScript it is drawn final too.
import {useEffect, useRef} from 'react';
import type {T} from '@/i18n';
import {date, num} from '@/i18n';
import {motionOn} from './hub-motion';
import './tenders.css';

const DAY = 86400000;
const dayOf = (s: string) => Math.floor(Date.parse(s.slice(0, 10) + 'T00:00:00Z') / DAY);

let io: IntersectionObserver | null = null;
const plays = new WeakMap<Element, () => void>();
function watch(el: Element, play: () => void) {
  if (!io)
    io = new IntersectionObserver(
      (es) => {
        for (const e of es)
          if (e.isIntersecting) {
            io!.unobserve(e.target);
            plays.get(e.target)?.();
          }
      },
      {threshold: 0.6},
    );
  plays.set(el, play);
  io.observe(el);
  return () => {
    io?.unobserve(el);
    plays.delete(el);
  };
}

export function DeadlineSlide({t, published, due0, due, ext, slip, asOf}: {t: T; published: string | null; due0: string; due: string; ext: number; slip: number | null; asOf: string}) {
  const ref = useRef<HTMLDivElement>(null);
  const countRef = useRef<HTMLSpanElement>(null);
  const d0 = dayOf(due0), d1 = dayOf(due), today = dayOf(asOf);
  const start = Math.min(published ? dayOf(published) : d0 - 14, d0);
  const end = Math.max(d1, today);
  const span = Math.max(1, end - start);
  const pos = (d: number) => Math.max(0, Math.min(100, ((d - start) / span) * 94 + 3));
  const p0 = pos(d0), p1 = pos(d1), pt = pos(today);
  const days = slip ?? Math.max(0, d1 - d0);
  const ms = Math.min(1500, 520 + ext * 90);

  useEffect(() => {
    const el = ref.current;
    if (!el || !motionOn()) return;
    el.dataset.dl = 'wait';
    return watch(el, () => {
      el.dataset.dl = 'play';
      // the count rides on the deadline mark: 1 … N while it slides
      const c = countRef.current;
      if (c && ext > 1) {
        const t0 = performance.now();
        const step = (now: number) => {
          const k = Math.min(1, (now - t0) / ms);
          c.textContent = '×' + num(Math.max(1, Math.round(1 + (ext - 1) * k)));
          if (k < 1) requestAnimationFrame(step);
        };
        requestAnimationFrame(step);
      }
      window.setTimeout(() => (el.dataset.dl = 'done'), ms + 200);
    });
  }, [ext, ms]);

  if (!(d1 > d0)) return null;
  const tip = t('w2h.tn.slide_tip', {first: date(t, due0.slice(0, 10)), now: date(t, due.slice(0, 10)), n: ext});
  return (
    <div className="dl" ref={ref} style={{'--p0': p0 + '%', '--p1': p1 + '%', '--pt': pt + '%', '--dl-ms': ms + 'ms'} as React.CSSProperties} data-slot="deadline-slide">
      <div className="dl-track" aria-hidden="true" title={tip}>
        <span className="dl-rail" />
        <span className="dl-slip" />
        {today >= start && today <= end ? <span className="dl-today" /> : null}
        <span className="dl-first" />
        <span className="dl-now">
          {ext > 1 ? (
            <span className="dl-x" ref={countRef}>
              {'×' + num(ext)}
            </span>
          ) : null}
        </span>
      </div>
      <p className="dl-text">
        {t('w2h.tn.first_due', {date: date(t, due0.slice(0, 10))})}
        <span className="dl-plus">{t('w2h.tn.plus_days', {n: days, days: num(days)})}</span>
      </p>
    </div>
  );
}
