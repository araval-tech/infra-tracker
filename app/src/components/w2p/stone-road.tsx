'use client';
// The milestone road: "Where it stands" (components/rail/where-it-stands.tsx, unchanged) with the NH kilometre stone
// travelling down its steps and stopping at today's step (the one marked Now / Next, else the last one reached). The
// steps' own track is already solid behind and dashed ahead; the stone draws the solid part as it goes, pausing a beat
// on each step passed. At rest (and under reduced motion, on the low tier, without JavaScript) the tracker is exactly
// as the server rendered it.
import {useEffect, useRef} from 'react';
import {DUR, ease, frameLoop, seg} from '@/lib/motion';
import {useOnceInView} from './use-play';

export function StoneRoad({nh, children}: {nh: string | null; children: React.ReactNode}) {
  const {ref, state, run} = useOnceInView<HTMLDivElement>({threshold: 0.3});
  const stone = useRef<HTMLSpanElement | null>(null);
  const ink = useRef<HTMLSpanElement | null>(null);
  useEffect(() => {
    const el = ref.current, st = stone.current, ln = ink.current;
    if (!el || !st || !ln || state === 'static') return;
    const lis = [...el.querySelectorAll<HTMLElement>('[data-slot="where-it-stands"] ol > li')];
    if (lis.length < 2) return;
    let target = lis.findIndex((li) => li.dataset.badge);
    if (target < 0) for (let i = lis.length - 1; i >= 0; i--) if (lis[i].dataset.state === 'done' || lis[i].dataset.state === 'partial') {
      target = i;
      break;
    }
    if (target <= 0) return;
    const box = el.getBoundingClientRect();
    const at = lis.map((li) => {
      const m = (li.querySelector(':scope > span') as HTMLElement | null) ?? li;
      const r = m.getBoundingClientRect();
      return {x: r.left - box.left + r.width / 2, y: r.top - box.top + r.height / 2};
    });
    // travel: ~0.32 s a step, a short stop on each step passed
    const legs = at.slice(0, target + 1);
    const LEG = DUR.panel / 1000, STOP = DUR.press / 1000;
    const total = (legs.length - 1) * (LEG + STOP);
    const apply = (tt: number) => {
      const k = Math.min(legs.length - 2, Math.floor(tt / (LEG + STOP)));
      const f = ease.inOut(seg(tt - k * (LEG + STOP), 0, LEG));
      const a = legs[k], b = legs[k + 1];
      const y = a.y + (b.y - a.y) * (tt >= total ? 1 : f);
      const x = a.x + (b.x - a.x) * (tt >= total ? 1 : f);
      st.style.transform = `translate3d(${(x - 12).toFixed(1)}px, ${(y - 15).toFixed(1)}px, 0)`;
      ln.style.left = (legs[0].x - 1).toFixed(1) + 'px';
      ln.style.top = legs[0].y.toFixed(1) + 'px';
      ln.style.height = Math.max(0, y - legs[0].y).toFixed(1) + 'px';
      // the steps passed light up as the stone reaches them
      lis.forEach((li, i) => (li.dataset.w2Passed = i <= target && (i === 0 || tt >= i * (LEG + STOP) - STOP) ? 'true' : 'false'));
    };
    if (state === 'armed') {
      el.dataset.w2Road = 'armed';
      apply(0);
      return;
    }
    el.dataset.w2Road = 'play';
    let tt = 0;
    const end = total + 0.6;
    const loop = frameLoop(
      (dt) => {
        tt += dt;
        apply(Math.min(tt, total));
        if (tt < end) return true;
        el.dataset.w2Road = 'done';
        return false;
      },
      {el},
    );
    apply(0);
    loop.wake();
    return () => {
      loop.destroy();
      el.dataset.w2Road = 'done';
      lis.forEach((li) => delete li.dataset.w2Passed);
    };
  }, [state, run, ref]);
  return (
    <div ref={ref} className="w2-road">
      {children}
      <span ref={ink} className="w2-road-ink" aria-hidden="true" />
      <span ref={stone} className="w2-road-stone" aria-hidden="true">
        <svg viewBox="0 0 24 30">
          <path className="body" d="M1.5 29V10C1.5 4.8 6.2 1 12 1s10.5 3.8 10.5 9v19Z" />
          <path className="cap" d="M2 10.6C2 5.3 6.5 1.5 12 1.5S22 5.3 22 10.6Z" />
          {nh ? (
            <text x="12" y="23" textAnchor="middle" fontSize={nh.length > 3 ? 6.5 : 8.5}>
              {nh}
            </text>
          ) : null}
        </svg>
      </span>
    </div>
  );
}
