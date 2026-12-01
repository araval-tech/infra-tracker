// Device tiers: how much the living map does on this device (docs/redesign/motion.md).
//   low  = a flat 2D map, no terrain, no route drawing; UI motion is CSS only
//   mid  = 2D map, routes draw themselves, the time machine replays
//   high = globe and terrain (relief rises in the opening), everything else as mid
// Decided once per tab from what the browser tells us (Save-Data, device memory, CPU cores, WebGL limits and
// renderer) and a short frame-time probe, then kept in sessionStorage so every page of the visit agrees.
// `?tier=low|mid|high` overrides it (kept for the visit too; `?tier=auto` clears it).

export type Tier = 'low' | 'mid' | 'high';
const KEY = 'kch:tier';
const TIERS: Tier[] = ['low', 'mid', 'high'];

type NavExtra = Navigator & {deviceMemory?: number; connection?: {saveData?: boolean; effectiveType?: string}};

function stored(): {tier: Tier; why: string; forced: boolean} | null {
  try {
    const raw = sessionStorage.getItem(KEY);
    if (!raw) return null;
    const v = JSON.parse(raw);
    return TIERS.includes(v.tier) ? v : null;
  } catch {
    return null;
  }
}
function store(v: {tier: Tier; why: string; forced: boolean}) {
  try {
    sessionStorage.setItem(KEY, JSON.stringify(v));
  } catch {}
}

/** WebGL: none -> low; a software renderer or small limits -> at most mid (or low for software). */
function webgl(): {cap: Tier; why: string} {
  try {
    const c = document.createElement('canvas');
    const gl = (c.getContext('webgl2') || c.getContext('webgl')) as WebGLRenderingContext | null;
    if (!gl) return {cap: 'low', why: 'no WebGL'};
    const max = gl.getParameter(gl.MAX_TEXTURE_SIZE) as number;
    const dbg = gl.getExtension('WEBGL_debug_renderer_info');
    const renderer = String(dbg ? gl.getParameter(dbg.UNMASKED_RENDERER_WEBGL) : gl.getParameter(gl.RENDERER));
    gl.getExtension('WEBGL_lose_context')?.loseContext();
    if (/swiftshader|llvmpipe|software|basic render/i.test(renderer)) return {cap: 'low', why: 'software WebGL (' + renderer.slice(0, 40) + ')'};
    if (!('WebGL2RenderingContext' in window) || max < 4096) return {cap: 'mid', why: 'WebGL limits (' + max + ')'};
    if (max < 8192) return {cap: 'mid', why: 'max texture ' + max};
    return {cap: 'high', why: 'WebGL ok'};
  } catch {
    return {cap: 'low', why: 'WebGL error'};
  }
}

/** The tier from static signals (synchronous). */
export function staticTier(): {tier: Tier; why: string; forced: boolean} {
  if (typeof window === 'undefined') return {tier: 'mid', why: 'server', forced: false};
  let q: string | null = null;
  try {
    q = new URLSearchParams(location.search).get('tier');
  } catch {}
  if (q === 'auto') {
    try {
      sessionStorage.removeItem(KEY);
    } catch {}
  } else if (q && TIERS.includes(q as Tier)) {
    const v = {tier: q as Tier, why: '?tier=' + q, forced: true};
    store(v);
    return v;
  }
  const s = stored();
  if (s) return s;
  const nav = navigator as NavExtra;
  const save = !!nav.connection?.saveData || matchMedia('(prefers-reduced-data: reduce)').matches;
  if (save) return {tier: 'low', why: 'Save-Data', forced: false};
  if (nav.connection?.effectiveType && /(^|-)2g$/.test(nav.connection.effectiveType)) return {tier: 'low', why: 'slow connection', forced: false};
  const mem = nav.deviceMemory; // Chromium only; undefined elsewhere
  const cores = nav.hardwareConcurrency || 4;
  const gl = webgl();
  let tier: Tier = 'high';
  let why = gl.why;
  if (mem !== undefined && mem <= 2) (tier = 'low'), (why = mem + ' GB memory');
  else if (cores <= 2) (tier = 'low'), (why = cores + ' cores');
  else if ((mem !== undefined && mem < 6) || cores < 6) (tier = 'mid'), (why = (mem ?? '?') + ' GB, ' + cores + ' cores');
  if (TIERS.indexOf(gl.cap) < TIERS.indexOf(tier)) (tier = gl.cap), (why = gl.why);
  return {tier, why, forced: false};
}

/** Static tier, then (once per tab, unless forced or stored) a ~200 ms frame-time probe that may step it down. */
export async function decideTier(): Promise<{tier: Tier; why: string; forced: boolean}> {
  const s = staticTier();
  if (s.forced || stored() || s.tier === 'low') {
    store(s);
    return s;
  }
  const times: number[] = [];
  await new Promise<void>((res) => {
    let prev = 0;
    let n = 0;
    const f = (now: number) => {
      if (prev) times.push(now - prev);
      prev = now;
      if (++n < 13 && document.visibilityState !== 'hidden') requestAnimationFrame(f);
      else res();
    };
    requestAnimationFrame(f);
    setTimeout(res, 600); // a background tab never sends frames
  });
  times.sort((a, b) => a - b);
  const med = times.length ? times[times.length >> 1] : 16;
  let v = s;
  if (times.length >= 6 && med > 40) v = {tier: 'low', why: 'frames ' + med.toFixed(0) + ' ms', forced: false};
  else if (times.length >= 6 && med > 22 && s.tier === 'high') v = {tier: 'mid', why: 'frames ' + med.toFixed(0) + ' ms', forced: false};
  store(v);
  return v;
}

/** The tier this tab settled on, without probing (the map reads it at start; CSS reads html[data-tier]). */
export function currentTier(): Tier {
  return stored()?.tier ?? staticTier().tier;
}
