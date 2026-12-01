// The motion system, for script-driven motion (map camera, counters, the time machine). CSS has the same tokens
// (--dur-*, --ease-*, globals.css). Rules (docs/redesign/motion.md):
//  - animate, then idle: nothing runs a frame loop when nothing moves; loops stop when the tab is hidden or their
//    element is off-screen, and ambient effects (pulses, glows) are capped at 30 fps;
//  - reduced motion: jump cuts, final values, no camera flights, the time machine steps a year at a time;
//  - device tiers (src/lib/tier.ts) decide how much moves: low = CSS-only UI motion, mid = route drawing, high = globe
//    and terrain.

export const DUR = {press: 120, small: 200, panel: 320, page: 520, count: 900, flight: 1700, opening: 4200} as const;

/** cubic-bezier(0.16, 1, 0.3, 1): the confident arrival curve (CSS --ease-out) */
export function bezier(x1: number, y1: number, x2: number, y2: number) {
  const cx = 3 * x1, bx = 3 * (x2 - x1) - cx, ax = 1 - cx - bx;
  const cy = 3 * y1, by = 3 * (y2 - y1) - cy, ay = 1 - cy - by;
  const sx = (t: number) => ((ax * t + bx) * t + cx) * t;
  const sy = (t: number) => ((ay * t + by) * t + cy) * t;
  const dsx = (t: number) => (3 * ax * t + 2 * bx) * t + cx;
  return (x: number) => {
    if (x <= 0) return 0;
    if (x >= 1) return 1;
    let t = x;
    for (let i = 0; i < 8; i++) {
      const e = sx(t) - x;
      const d = dsx(t);
      if (Math.abs(e) < 1e-5 || !d) break;
      t -= e / d;
    }
    return sy(Math.min(1, Math.max(0, t)));
  };
}
export const ease = {
  out: bezier(0.16, 1, 0.3, 1),
  inOut: bezier(0.65, 0, 0.35, 1),
  outExpo: (t: number) => (t >= 1 ? 1 : 1 - Math.pow(2, -10 * t)),
  inOutSine: (t: number) => -(Math.cos(Math.PI * t) - 1) / 2,
};

export type Spring = {stiffness: number; damping: number; mass?: number};
export const SPRING = {
  /** panels and sheets: settles without a visible bounce */
  panel: {stiffness: 170, damping: 26},
  /** small things that arrive (the time bar, a ring marker): one soft overshoot */
  pop: {stiffness: 260, damping: 18},
} satisfies Record<string, Spring>;

/** Analytical damped spring, 0 -> 1, `t` in seconds. */
export function spring(t: number, {stiffness, damping, mass = 1}: Spring): number {
  if (t <= 0) return 0;
  const w0 = Math.sqrt(stiffness / mass);
  const zeta = damping / (2 * Math.sqrt(stiffness * mass));
  if (zeta < 1) {
    const wd = w0 * Math.sqrt(1 - zeta * zeta);
    return 1 - Math.exp(-zeta * w0 * t) * (Math.cos(wd * t) + ((zeta * w0) / wd) * Math.sin(wd * t));
  }
  return 1 - Math.exp(-w0 * t) * (1 + w0 * t);
}

export const clamp = (v: number, a = 0, b = 1) => Math.min(b, Math.max(a, v));
export const lerp = (a: number, b: number, t: number) => a + (b - a) * t;
/** where t is between a and b, 0..1 */
export const seg = (t: number, a: number, b: number) => clamp((t - a) / (b - a));

/** prefers-reduced-motion (the URL switch ?rm=1 forces it, for reviews and the perf harness) */
export function prefersReduced(): boolean {
  if (typeof window === 'undefined') return false;
  try {
    if (new URLSearchParams(location.search).has('rm')) return true;
  } catch {}
  return matchMedia('(prefers-reduced-motion: reduce)').matches;
}

/**
 * A frame loop that runs only while `step` says it is busy, pauses while the tab is hidden or `el` is off-screen, and
 * can be capped (ambient effects: 30 fps). `step(dt, now)` returns false when it has nothing more to do; the loop then
 * stops until `wake()` is called. Nothing ticks while idle.
 */
export function frameLoop(step: (dt: number, now: number) => boolean, {fps = 60, el}: {fps?: number; el?: Element | null} = {}) {
  let raf = 0;
  let last = 0;
  let running = false;
  let visible = typeof document === 'undefined' ? true : document.visibilityState !== 'hidden';
  let onScreen = true;
  const minDt = 1000 / fps - 2;
  const frame = (now: number) => {
    raf = 0;
    if (!running) return;
    if (!visible || !onScreen) return; // resumes on wake from the observers below
    if (last && now - last < minDt) {
      raf = requestAnimationFrame(frame);
      return;
    }
    const dt = last ? Math.min(0.1, (now - last) / 1000) : 0;
    last = now;
    if (step(dt, now)) raf = requestAnimationFrame(frame);
    else running = false;
  };
  const wake = () => {
    running = true;
    if (!raf && visible && onScreen) {
      last = 0;
      raf = requestAnimationFrame(frame);
    }
  };
  const onVis = () => {
    visible = document.visibilityState !== 'hidden';
    if (visible && running) wake();
  };
  document.addEventListener('visibilitychange', onVis);
  const io = el && 'IntersectionObserver' in window
    ? new IntersectionObserver((es) => {
        onScreen = es.some((e) => e.isIntersecting);
        if (onScreen && running) wake();
      })
    : null;
  if (io && el) io.observe(el);
  return {
    wake,
    stop() {
      running = false;
      if (raf) cancelAnimationFrame(raf);
      raf = 0;
    },
    get running() {
      return running;
    },
    destroy() {
      this.stop();
      document.removeEventListener('visibilitychange', onVis);
      io?.disconnect();
    },
  };
}
export type FrameLoop = ReturnType<typeof frameLoop>;
