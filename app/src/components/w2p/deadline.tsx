'use client';
// Promise replay: the moving deadline (docs/redesign/infra-wireframes.html #1). One lane per promise that moved: the
// completion target (NHAI's scheduled date, then each verified target in the order the sources gave it) and each
// tender whose bid deadline was pushed back (one slide per corrigendum). The final state is in the HTML; the replay
// sweeps one date cursor from the first record to today and slides each pin once per real change, adding up the
// days, with a "REVISED" stamp in Field Atlas (CSS keeps the stamps off at night). An export that knows only the
// first and the latest date of a tender slides once and says so.
import {useEffect, useMemo, useRef} from 'react';
import {useT} from '../i18n-client';
import {date} from '@/i18n';
import {ease, frameLoop, seg, spring, SPRING} from '@/lib/motion';
import {SrcLinks} from '../evidence';
import {Reset} from '../icons';
import type {Lane} from './types';
import {daysBetween, netWords} from './facts';
import {useOnceInView} from './use-play';

const ms = (iso: string) => Date.parse((iso.length === 7 ? iso + '-01' : iso.slice(0, 10)) + 'T00:00:00Z');

export function PromiseReplay({lanes, asOf}: {lanes: Lane[]; asOf: string}) {
  const t = useT();
  const {ref, state, run, replay, allowed} = useOnceInView<HTMLElement>();
  // one time axis for every lane: the first record to today (or the latest promise, if later)
  const axis = useMemo(() => {
    const all = lanes.flatMap((L) => L.points.flatMap((p) => [p.date, p.on].filter((x): x is string => !!x))).concat(asOf);
    let lo = Math.min(...all.map(ms)), hi = Math.max(...all.map(ms));
    const pad = Math.max(20 * 864e5, (hi - lo) * 0.06);
    lo -= pad;
    hi += pad;
    const x = (iso: string) => ((ms(iso) - lo) / (hi - lo)) * 100;
    // ticks: quarters on a short axis, years on a long one
    const span = (hi - lo) / 864e5;
    const ticks: {iso: string; label: string}[] = [];
    const d0 = new Date(lo), d1 = new Date(hi);
    const stepM = span < 540 ? 3 : span < 1600 ? 12 : span < 3600 ? 24 : 60;
    for (let k = d0.getUTCFullYear() * 12; k <= d1.getUTCFullYear() * 12 + 11; k++) {
      if (k % stepM) continue;
      const y = Math.floor(k / 12), m = k % 12;
      const iso = `${y}-${String(m + 1).padStart(2, '0')}-01`;
      const v = ms(iso);
      if (v > lo && v < hi) ticks.push({iso, label: stepM < 12 ? date(t, iso, 'month') : String(y)});
    }
    return {lo, hi, x, ticks};
  }, [lanes, asOf, t]);

  // ---- the replay: a cursor over the dates, each pin springs once per change
  const root = useRef<HTMLDivElement | null>(null);
  useEffect(() => {
    const el = root.current;
    if (!el || state === 'static') return;
    const laneEls = [...el.querySelectorAll<HTMLElement>('[data-lane]')];
    const starts = lanes.map((L) => L.points.find((p) => p.on)?.on ?? L.points[0].date);
    const c0 = Math.min(...starts.map(ms)), c1 = ms(asOf);
    const maxTimes = Math.max(...lanes.map((L) => L.points.length - 1));
    const D = Math.min(6.5, Math.max(2.4, 1.6 + 0.32 * maxTimes));
    const A = 0.35;
    const cursorAt = (tt: number) => c0 + (c1 - c0) * ease.inOutSine(seg(tt, A, A + D));
    const tAt = (v: number) => {
      let lo = A, hi = A + D;
      for (let k = 0; k < 36; k++) {
        const m = (lo + hi) / 2;
        if (cursorAt(m) < v) lo = m;
        else hi = m;
      }
      return hi;
    };
    const plan = lanes.map((L, li) => {
      const lane = laneEls[li];
      return {
        L,
        pin: lane?.querySelector<HTMLElement>('[data-pin]'),
        push: lane?.querySelector<HTMLElement>('[data-push]'),
        days: lane?.querySelector<HTMLElement>('[data-days]'),
        times: lane?.querySelector<HTMLElement>('[data-times]'),
        cursor: lane?.querySelector<HTMLElement>('[data-cursor]'),
        stamps: [...(lane?.querySelectorAll<HTMLElement>('[data-stamp]') ?? [])],
        ghosts: [...(lane?.querySelectorAll<HTMLElement>('[data-ghost]') ?? [])],
        tk: L.points.slice(1).map((p) => (p.on ? tAt(ms(p.on)) : A + D)),
      };
    });
    const end = A + D + 1.3;
    const apply = (tt: number) => {
      const cur = cursorAt(tt);
      for (const P of plan) {
        const pts = P.L.points;
        let pos = axis.x(pts[0].date);
        let days = 0;
        let n = 0;
        P.tk.forEach((tk, k) => {
          const since = tt - tk;
          if (since < 0) return;
          n++;
          pos += (axis.x(pts[k + 1].date) - axis.x(pts[k].date)) * spring(since, SPRING.pop);
          days += daysBetween(pts[k].date, pts[k + 1].date) * ease.out(seg(since, 0, 0.55));
        });
        const x0 = axis.x(pts[0].date);
        if (P.pin) P.pin.style.left = pos.toFixed(2) + '%';
        if (P.push) {
          P.push.style.left = Math.min(x0, pos).toFixed(2) + '%';
          P.push.style.width = Math.abs(pos - x0).toFixed(2) + '%';
        }
        if (P.days) P.days.textContent = n ? netWords(t, Math.round(days)) : netWords(t, 0);
        if (P.times) P.times.textContent = t('w2p.lane.moved', {n});
        if (P.cursor) {
          P.cursor.style.left = (((cur - axis.lo) / (axis.hi - axis.lo)) * 100).toFixed(2) + '%';
          P.cursor.style.opacity = tt < A + D + 0.2 ? '1' : String(Math.max(0, 1 - (tt - A - D - 0.2) / 0.5));
        }
        P.stamps.forEach((s, k) => {
          const on = tt >= P.tk[k];
          s.dataset.on = on ? (k === n - 1 ? 'now' : 'was') : 'off';
        });
        P.ghosts.forEach((g, k) => (g.dataset.on = tt >= P.tk[k] ? 'true' : 'false'));
      }
    };
    if (state === 'armed') {
      apply(0);
      return;
    }
    let tt = 0;
    const loop = frameLoop(
      (dt) => {
        tt += dt;
        apply(Math.min(tt, end));
        if (tt < end) return true;
        el.removeAttribute('data-playing');
        return false;
      },
      {el},
    );
    el.setAttribute('data-playing', '');
    apply(0);
    loop.wake();
    return () => {
      loop.destroy();
      el.removeAttribute('data-playing');
      apply(end);
    };
  }, [state, run, lanes, asOf, axis, t]);

  if (!lanes.length) return null;
  const today = axis.x(asOf);
  return (
    <section ref={ref} className="f-sec w2-replay" aria-labelledby="s-replay" data-slot="promise-replay">
      <div className="w2-sec-head">
        <div>
          <p className="lm-tag">{t('w2p.replay.kicker')}</p>
          <h2 id="s-replay">{t('w2p.replay.title')}</h2>
        </div>
      </div>
      <div className="w2-lede-row">
        <p className="w2-lede">{t('w2p.replay.lede')}</p>
        {allowed ? (
          <button type="button" className="w2-replay-btn" onClick={replay}>
            <Reset />
            {t('w2p.replay.play')}
          </button>
        ) : null}
      </div>
      <div ref={root} className="w2-lanes">
        {lanes.map((L) => {
          const pts = L.points;
          const x0 = axis.x(pts[0].date);
          const xn = axis.x(pts[pts.length - 1].date);
          return (
            <div key={L.key} className="w2-lane" data-lane={L.key} data-kind={L.kind} data-net={L.net > 0 ? 'later' : L.net < 0 ? 'earlier' : 'same'}>
              <div className="w2-lane-top">
                <h3>
                  {L.title}
                  {L.sub ? <span className="w2-lane-sub">{L.sub}</span> : null}
                </h3>
                <p className="w2-lane-count">
                  <b data-days>{netWords(t, L.net)}</b>
                  <span data-times>{t('w2p.lane.moved', {n: L.times})}</span>
                </p>
              </div>
              <div className="w2-track" aria-hidden="true">
                <span className="w2-rail" />
                {axis.ticks.map((k) => (
                  <span key={k.iso} className="w2-tick" style={{left: axis.x(k.iso) + '%'}}>
                    <span>{k.label}</span>
                  </span>
                ))}
                <span className="w2-push" data-push style={{left: Math.min(x0, xn) + '%', width: Math.abs(xn - x0) + '%'}} />
                {pts.slice(0, -1).map((p, i) => (
                  <span key={'g' + i} className="w2-ghost" data-ghost data-on="true" style={{left: axis.x(p.date) + '%'}} />
                ))}
                <span className="w2-first" style={{left: x0 + '%'}} />
                <span className="w2-today" style={{left: today + '%'}}>
                  <span>{t('w2p.replay.today')}</span>
                </span>
                <span className="w2-cursor" data-cursor />
                {pts.slice(1).map((p, i) => (
                  <span key={'s' + i} className="w2-stamp" data-stamp data-on={i === pts.length - 2 ? 'now' : 'was'} style={{left: axis.x(p.date) + '%'}}>
                    {t('w2p.replay.stamp')}
                  </span>
                ))}
                <span className="w2-pin" data-pin style={{left: xn + '%'}}>
                  <i />
                </span>
              </div>
              <p className="w2-lane-sum">
                {L.summary} {L.aggregate ? <span className="w2-agg">{t('w2p.lane.aggregate')}</span> : null}
              </p>
              <p className="w2-lane-links">
                {pts[pts.length - 1].id ? (
                  <a className="w2-to-rcpt" href={'#' + pts[pts.length - 1].id}>
                    {t('w2p.rcpt.see')}
                  </a>
                ) : null}
                <SrcLinks sources={pts[pts.length - 1].src} t={t} max={1} label />
              </p>
            </div>
          );
        })}
      </div>
    </section>
  );
}
