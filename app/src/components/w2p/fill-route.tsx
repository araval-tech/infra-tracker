'use client';
// The progress fill (docs/redesign/motion.md): the route's own shape, drawn to NHAI's work-done share, the rest a faint
// ghost. The share is drawn along the line to show how much, never where: the caption says so. NHAI publishes the
// figure as of today only (no history), so the fill lands at today and nothing is interpolated back in time.
import {useEffect, useMemo, useRef} from 'react';
import type {Geometry} from '@/lib/model';
import type {StatusKey} from '@/lib/status';
import {DUR, ease, frameLoop, seg} from '@/lib/motion';
import {useOnceInView} from './use-play';

const W = 320, PAD = 10;

/** the route as one SVG path in a small box (equirectangular, north up), parts chained in order; the box's height
 *  follows the route's shape (80–200 px) */
export function routePath(g: Geometry | null): {d: string; parts: number; h: number} | null {
  if (!g || g.type === 'Point') return null;
  const parts = g.type === 'LineString' ? [g.coordinates] : g.coordinates;
  const pts = parts.flat();
  if (pts.length < 2) return null;
  const lat0 = pts.reduce((s, p) => s + p[1], 0) / pts.length;
  const kx = Math.cos((lat0 * Math.PI) / 180);
  const xs = pts.map((p) => p[0] * kx), ys = pts.map((p) => -p[1]);
  const x0 = Math.min(...xs), x1 = Math.max(...xs), y0 = Math.min(...ys), y1 = Math.max(...ys);
  const H = Math.round(Math.max(80, Math.min(200, ((y1 - y0) / (x1 - x0 || 1e-6)) * (W - 2 * PAD) + 2 * PAD)));
  const s = Math.min((W - 2 * PAD) / (x1 - x0 || 1e-6), (H - 2 * PAD) / (y1 - y0 || 1e-6));
  const ox = (W - (x1 - x0) * s) / 2, oy = (H - (y1 - y0) * s) / 2;
  const f = (p: number[]) => `${(ox + (p[0] * kx - x0) * s).toFixed(1)} ${(oy + (-p[1] - y0) * s).toFixed(1)}`;
  // thin the points (a few hundred are plenty at this size); parts whose ends nearly meet are joined into one stroke,
  // so the work-done dash runs on along the road instead of restarting on each part
  let d = '';
  let last: number[] | null = null;
  for (const l of parts) {
    if (l.length < 2) continue;
    const step = Math.max(1, Math.floor(l.length / 160));
    let keep = l.filter((_, i) => i % step === 0 || i === l.length - 1);
    if (last && Math.hypot((keep[keep.length - 1][0] - last[0]) * kx, keep[keep.length - 1][1] - last[1]) < Math.hypot((keep[0][0] - last[0]) * kx, keep[0][1] - last[1])) keep = keep.slice().reverse();
    const near = last && Math.hypot((keep[0][0] - last[0]) * kx, keep[0][1] - last[1]) * s < 12;
    d += (near ? 'L' : 'M') + keep.map(f).join('L');
    last = keep[keep.length - 1];
  }
  return {d, parts: parts.length, h: H};
}

export function FillRoute({geometry, pct, s, caption, label}: {geometry: Geometry | null; pct: number; s: StatusKey; caption: string; label: string}) {
  const path = useMemo(() => routePath(geometry), [geometry]);
  const {ref, state, run} = useOnceInView<HTMLElement>({threshold: 0.5});
  const done = useRef<SVGPathElement | null>(null);
  const head = useRef<SVGCircleElement | null>(null);
  const v = Math.max(0, Math.min(100, pct));
  useEffect(() => {
    const p = done.current;
    if (!p || state === 'static') return;
    const apply = (k: number) => {
      p.style.strokeDasharray = `${(v * k).toFixed(2)} 100`;
      const h = head.current;
      if (h) {
        try {
          const L = p.getTotalLength();
          const pt = p.getPointAtLength((L * v * k) / 100);
          h.setAttribute('cx', pt.x.toFixed(1));
          h.setAttribute('cy', pt.y.toFixed(1));
          h.style.opacity = k > 0.01 && k < 1 ? '1' : '0';
        } catch {}
      }
    };
    if (state === 'armed') return apply(0);
    let tt = 0;
    const loop = frameLoop(
      (dt) => {
        tt += dt;
        apply(ease.inOut(seg(tt, 0.1, 0.1 + DUR.flight / 1000)));
        return tt < 0.15 + DUR.flight / 1000;
      },
      {el: p.ownerSVGElement},
    );
    loop.wake();
    return () => {
      loop.destroy();
      apply(1);
    };
  }, [state, run, v]);
  return (
    <figure ref={ref} className="w2-fill" data-slot="progress-fill" data-s={s}>
      {path ? (
        <svg viewBox={`0 0 ${W} ${path.h}`} role="img" aria-label={label} style={{maxWidth: Math.round(Math.min(560, (200 * W) / path.h)) + 'px'}}>
          <path className="w2-fill-ghost" d={path.d} pathLength={100} />
          <path ref={done} className="w2-fill-done" d={path.d} pathLength={100} style={{strokeDasharray: `${v} 100`}} />
          <circle ref={head} className="w2-fill-head" r="4" cx="0" cy="0" style={{opacity: 0}} />
        </svg>
      ) : null}
      <figcaption>{caption}</figcaption>
    </figure>
  );
}
