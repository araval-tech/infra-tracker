'use client';
import {useEffect, useRef} from 'react';
import {groupIndian} from '@/lib/format';

declare global {
  interface Window {
    __rmwTicked?: boolean;
  }
}

/**
 * A number that ticks up once when `run` turns true (hero numbers only; others show their value at once). The server renders the real value; the DOM text is
 * driven directly (no re-renders), and reduced motion shows the final value at once.
 */
export function Counter({value, run, reduced, hero = false, duration = 0.9, className}: {value: number; run: boolean; reduced: boolean; hero?: boolean; duration?: number; className?: string}) {
  const el = useRef<HTMLSpanElement>(null);
  const done = useRef(false);
  const label = groupIndian(value);
  useEffect(() => {
    const node = el.current;
    if (!node || reduced) return;
    // only the hero counters tick up (they restart from zero as the page comes alive); every other number is on the
    // page as the server wrote it, so nobody scrolling fast, printing or screenshotting ever meets a "0"
    if (hero) node.textContent = '0';
    else done.current = true;
  }, [hero, reduced]);
  useEffect(() => {
    const node = el.current;
    if (!node || done.current) return;
    if (reduced) {
      node.textContent = label;
      done.current = true;
      if (hero) window.__rmwTicked = true;
      return;
    }
    if (!run) return;
    done.current = true;
    if (hero) window.__rmwTicked = true;
    // a tiny rAF tween with an exponential ease-out (no animation library needed for one number)
    const t0 = performance.now();
    let raf = 0;
    const step = (now: number) => {
      const k = Math.min(1, (now - t0) / (duration * 1000));
      const e = 1 - Math.pow(2, -10 * k);
      node.textContent = k >= 1 ? label : groupIndian(Math.round(value * e));
      if (k < 1) raf = requestAnimationFrame(step);
    };
    raf = requestAnimationFrame(step);
    return () => cancelAnimationFrame(raf);
  }, [run, reduced, value, label, duration, hero]);
  return (
    <span ref={el} className={className} data-count={value} data-label={label} data-hero={hero ? '' : undefined} suppressHydrationWarning>
      {label}
    </span>
  );
}
