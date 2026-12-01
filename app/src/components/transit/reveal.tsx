'use client';
// Small motion islands for the metro and rail pages (docs/redesign/motion.md). Content is in the HTML at once; the CSS
// in transit.css plays over it:
//   - Reveal: its `.w2t-a` children play their CSS entrance when the block first comes into view. A block on screen at
//     load plays it as the page paints; one further down waits (armed) until it scrolls in. Reduced motion: none.
//   - CountUp: a count that ticks up once when seen (mid and high tiers; the low tier and reduced motion show the
//     number as the server wrote it).
import {useEffect, useRef} from 'react';
import {prefersReduced} from '@/lib/motion';
import {currentTier} from '@/lib/tier';
import {num} from '@/i18n';
import './transit.css';

export function Reveal({as = 'div', className, children, id}: {as?: 'div' | 'section' | 'ol' | 'ul'; className?: string; children: React.ReactNode; id?: string}) {
  const ref = useRef<HTMLElement>(null);
  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    if (prefersReduced()) {
      el.dataset.reveal = 'still';
      return;
    }
    const r = el.getBoundingClientRect();
    // on screen (or not laid out: inside a closed fold, where the entrance plays when it opens): leave it be
    if (!r.height || r.top < innerHeight * 0.9) return;
    el.dataset.reveal = 'armed';
    const io = new IntersectionObserver(
      (es) => {
        if (es.some((e) => e.isIntersecting)) {
          el.dataset.reveal = 'in';
          io.disconnect();
        }
      },
      // its top well inside the viewport (a ratio would never be reached by a block taller than the screen)
      {threshold: 0, rootMargin: '0px 0px -12% 0px'},
    );
    io.observe(el);
    return () => io.disconnect();
  }, []);
  const El = as as 'div';
  return (
    <El ref={ref as React.Ref<HTMLDivElement>} className={className} id={id}>
      {children}
    </El>
  );
}

export function CountUp({value, decimals = 0, className}: {value: number; decimals?: number; className?: string}) {
  const ref = useRef<HTMLSpanElement>(null);
  const label = num(value, decimals);
  useEffect(() => {
    const el = ref.current;
    if (!el || !value || prefersReduced() || currentTier() === 'low') return;
    let raf = 0;
    const tick = () => {
      const t0 = performance.now();
      const step = (now: number) => {
        const k = Math.min(1, (now - t0) / 900);
        const e = k >= 1 ? 1 : 1 - Math.pow(2, -10 * k);
        el.textContent = k >= 1 ? label : num(value * e, decimals);
        if (k < 1) raf = requestAnimationFrame(step);
      };
      raf = requestAnimationFrame(step);
    };
    const r = el.getBoundingClientRect();
    if (r.top < innerHeight && r.bottom > 0) {
      el.textContent = num(0, decimals);
      tick();
      return () => cancelAnimationFrame(raf);
    }
    // further down: tick when it comes into view (the server's number stays until then)
    const io = new IntersectionObserver((es) => {
      if (es.some((e) => e.isIntersecting)) {
        io.disconnect();
        el.textContent = num(0, decimals);
        tick();
      }
    });
    io.observe(el);
    return () => {
      io.disconnect();
      cancelAnimationFrame(raf);
    };
  }, [value, decimals, label]);
  return (
    <span ref={ref} className={className} suppressHydrationWarning>
      {label}
    </span>
  );
}
