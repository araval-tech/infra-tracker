// Small, pure helpers: easing, springs, dates, Indian money. Every animation in the concept is a pure
// function of scene time, so the same frame can be rendered live or stepped for a recording.

export const clamp = (v, a = 0, b = 1) => Math.min(b, Math.max(a, v));
export const lerp = (a, b, t) => a + (b - a) * t;
export const seg = (t, a, b) => clamp((t - a) / (b - a));
export const smooth = (t) => t * t * (3 - 2 * t);

export const ease = {
  outExpo: (t) => (t >= 1 ? 1 : 1 - Math.pow(2, -10 * t)),
  outCubic: (t) => 1 - Math.pow(1 - t, 3),
  outQuart: (t) => 1 - Math.pow(1 - t, 4),
  inOutCubic: (t) => (t < 0.5 ? 4 * t * t * t : 1 - Math.pow(-2 * t + 2, 3) / 2),
  inOutSine: (t) => -(Math.cos(Math.PI * t) - 1) / 2,
  inOutQuint: (t) => (t < 0.5 ? 16 * t ** 5 : 1 - Math.pow(-2 * t + 2, 5) / 2),
  inCubic: (t) => t * t * t,
};

// cubic-bezier(.16,1,.3,1): the confident arrival curve
export function bezier(x1, y1, x2, y2) {
  const cx = 3 * x1, bx = 3 * (x2 - x1) - cx, ax = 1 - cx - bx;
  const cy = 3 * y1, by = 3 * (y2 - y1) - cy, ay = 1 - cy - by;
  const sx = (t) => ((ax * t + bx) * t + cx) * t;
  const sy = (t) => ((ay * t + by) * t + cy) * t;
  const dsx = (t) => (3 * ax * t + 2 * bx) * t + cx;
  return (x) => {
    if (x <= 0) return 0;
    if (x >= 1) return 1;
    let t = x;
    for (let i = 0; i < 8; i++) {
      const e = sx(t) - x;
      const d = dsx(t);
      if (Math.abs(e) < 1e-5 || !d) break;
      t -= e / d;
    }
    return sy(clamp(t));
  };
}
export const arrive = bezier(0.16, 1, 0.3, 1);

// Analytical damped spring, 0 -> 1. `t` in seconds since release.
export function spring(t, {stiffness = 170, damping = 22, mass = 1} = {}) {
  if (t <= 0) return 0;
  const w0 = Math.sqrt(stiffness / mass);
  const zeta = damping / (2 * Math.sqrt(stiffness * mass));
  if (zeta < 1) {
    const wd = w0 * Math.sqrt(1 - zeta * zeta);
    return 1 - Math.exp(-zeta * w0 * t) * (Math.cos(wd * t) + ((zeta * w0) / wd) * Math.sin(wd * t));
  }
  return 1 - Math.exp(-w0 * t) * (1 + w0 * t);
}

// ------------------------------------------------------------------ dates
const MON = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
const DAY = 86400000;
export const dayNum = (iso) => (iso ? Math.floor(Date.UTC(+iso.slice(0, 4), +iso.slice(5, 7) - 1, +iso.slice(8, 10)) / DAY) : null);
export const fromDay = (d) => new Date(d * DAY);
export const fmtDate = (iso) => {
  if (!iso) return '';
  const d = typeof iso === 'number' ? fromDay(iso) : new Date(iso.slice(0, 10) + 'T00:00:00Z');
  return `${String(d.getUTCDate()).padStart(2, '0')}-${MON[d.getUTCMonth()]}-${d.getUTCFullYear()}`;
};
export const fmtMonth = (iso) => {
  const d = typeof iso === 'number' ? fromDay(iso) : new Date(iso.slice(0, 10) + 'T00:00:00Z');
  return `${MON[d.getUTCMonth()]}-${d.getUTCFullYear()}`;
};
export const monthParts = (day) => {
  const d = fromDay(day);
  return {m: MON[d.getUTCMonth()], y: d.getUTCFullYear(), d: d.getUTCDate()};
};
export function humanDays(n) {
  const y = Math.floor(n / 365.25);
  const m = Math.floor((n - y * 365.25) / 30.44);
  if (y && m) return `${y} yr ${m} mo`;
  if (y) return `${y} yr`;
  if (m) return `${m} mo`;
  return `${n} days`;
}

// ------------------------------------------------------------------ numbers
export function inGroup(n, frac = 0) {
  // Indian grouping: 12,34,567.89
  const neg = n < 0;
  const s = Math.abs(n).toFixed(frac);
  const [i, f] = s.split('.');
  let head = i.slice(0, -3);
  const tail = i.slice(-3);
  head = head.replace(/\B(?=(\d{2})+(?!\d))/g, ',');
  return (neg ? '−' : '') + (head ? head + ',' + tail : tail) + (f ? '.' + f : '');
}
export const crore = (n, frac = 2) => `₹${inGroup(n, frac)} crore`;

// ------------------------------------------------------------------ geometry
const R = 6371;
export function hav(a, b) {
  const la1 = (a[1] * Math.PI) / 180, la2 = (b[1] * Math.PI) / 180;
  const dla = la2 - la1, dlo = ((b[0] - a[0]) * Math.PI) / 180;
  const h = Math.sin(dla / 2) ** 2 + Math.cos(la1) * Math.cos(la2) * Math.sin(dlo / 2) ** 2;
  return 2 * R * Math.asin(Math.min(1, Math.sqrt(h)));
}
export function cumulative(line) {
  const c = [0];
  for (let i = 1; i < line.length; i++) c.push(c[i - 1] + hav(line[i - 1], line[i]));
  return c;
}
export function pointAt(line, cum, km) {
  if (km <= 0) return line[0];
  const L = cum[cum.length - 1];
  if (km >= L) return line[line.length - 1];
  let lo = 0, hi = cum.length - 1;
  while (hi - lo > 1) {
    const m = (lo + hi) >> 1;
    if (cum[m] <= km) lo = m;
    else hi = m;
  }
  const t = (km - cum[lo]) / (cum[hi] - cum[lo] || 1);
  return [lerp(line[lo][0], line[hi][0], t), lerp(line[lo][1], line[hi][1], t)];
}
export function bearingOf(a, b) {
  const la1 = (a[1] * Math.PI) / 180, la2 = (b[1] * Math.PI) / 180;
  const dlo = ((b[0] - a[0]) * Math.PI) / 180;
  const y = Math.sin(dlo) * Math.cos(la2);
  const x = Math.cos(la1) * Math.sin(la2) - Math.sin(la1) * Math.cos(la2) * Math.cos(dlo);
  return ((Math.atan2(y, x) * 180) / Math.PI + 360) % 360;
}
export const angLerp = (a, b, t) => {
  let d = ((b - a + 540) % 360) - 180;
  return a + d * t;
};
// slice a list of line parts to the first `frac` of total length
export function sliceParts(parts, frac) {
  const lens = parts.map((p) => cumulative(p));
  const total = lens.reduce((s, c) => s + c[c.length - 1], 0);
  let left = total * clamp(frac);
  const out = [];
  for (let i = 0; i < parts.length; i++) {
    const L = lens[i][lens[i].length - 1];
    if (left >= L) {
      out.push(parts[i]);
      left -= L;
      continue;
    }
    if (left > 0) {
      const p = parts[i], c = lens[i];
      const res = [p[0]];
      for (let k = 1; k < p.length; k++) {
        if (c[k] <= left) res.push(p[k]);
        else {
          const t = (left - c[k - 1]) / (c[k] - c[k - 1] || 1);
          res.push([lerp(p[k - 1][0], p[k][0], t), lerp(p[k - 1][1], p[k][1], t)]);
          break;
        }
      }
      if (res.length > 1) out.push(res);
    }
    break;
  }
  return out;
}
export const partsOf = (g) => (!g ? [] : g.type === 'LineString' ? [g.coordinates] : g.coordinates);
export const asGeom = (parts) => (parts.length === 1 ? {type: 'LineString', coordinates: parts[0]} : {type: 'MultiLineString', coordinates: parts});
export const feature = (geometry, properties = {}) => ({type: 'Feature', properties, geometry});
export const fc = (features) => ({type: 'FeatureCollection', features});
export const EMPTY = fc([]);
