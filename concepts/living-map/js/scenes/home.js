// Scene 1 · Opening shot + time machine.
// Globe turns to India, the relief rises, routes draw in, the headline counts up; then the years replay:
// each route appears on its start date (NHAI appointed date, else contract date) and turns red the day its
// scheduled date (NHAI) passes while it is still being built today. NHAI's work-done share is only known
// as of today, so the progress fill lands when the playhead reaches today.
import {seg, ease, arrive, spring, lerp, clamp, dayNum, monthParts, fmtDate, inGroup} from '../util.js';
import {C, gradient, setRelief, dimRoutes} from '../map.js';
import {partsOf, fc, feature, EMPTY} from '../util.js';

const TODAY = dayNum('2026-11-30');
const T0 = dayNum('2015-01-01');
const T1 = dayNum('2029-12-31');
const GLOW_DAYS = 260;

const K = {
  traceA: 1.0, traceB: 3.9,
  globeB: 4.6,
  reliefA: 3.4, reliefB: 7.4,
  drawA: 6.0, drawB: 9.3,
  countA: 6.8, countB: 9.5,
  barA: 9.2,
  rewindA: 10.3, rewindB: 11.1,
  playA: 11.2, playB: 19.6,
  holdB: 21.2,
  futureB: 23.9,
  backB: 25.1,
  end: 25.6,
};

let R = null; // precomputed route arrays
let tm = null; // interactive time machine state
let fit = null; // camera fit for this viewport
let els = null;

function dateAt(t) {
  if (t < K.rewindA) return TODAY;
  if (t < K.rewindB) return lerp(TODAY, T0, ease.inOutCubic(seg(t, K.rewindA, K.rewindB)));
  if (t < K.playA) return T0;
  if (t < K.playB) {
    const u = seg(t, K.playA, K.playB);
    return lerp(T0, TODAY, 1 - Math.pow(1 - u, 1.45));
  }
  if (t < K.holdB) return TODAY;
  if (t < K.futureB) return lerp(TODAY, T1, ease.inOutSine(seg(t, K.holdB, K.futureB)));
  if (t < K.backB) return lerp(T1, TODAY, ease.inOutCubic(seg(t, K.futureB, K.backB)));
  return TODAY;
}

function countBefore(sorted, v) {
  let lo = 0, hi = sorted.length;
  while (lo < hi) {
    const m = (lo + hi) >> 1;
    if (sorted[m] < v) lo = m + 1;
    else hi = m;
  }
  return lo;
}

export const home = {
  id: 'home',
  duration: K.end,
  blend: 0.01,

  init(ctx) {
    const {routes, fills, headline} = ctx.data;
    const filled = new Set(fills.features.filter((f) => f.properties.k === 'done').map((f) => f.properties.i));
    R = routes.features.map((f) => ({
      i: f.properties.i,
      st: f.properties.st,
      s: dayNum(f.properties.s),
      d: dayNum(f.properties.d),
      filled: filled.has(f.properties.i),
    }));
    // Field Atlas: ring markers at both ends of every late route
    R.rings = [];
    routes.features.filter((f) => f.properties.st === 'uc_late').forEach((f, k) => {
      const parts = partsOf(f.geometry);
      const a = parts[0][0], b = parts[parts.length - 1][parts[parts.length - 1].length - 1];
      R.rings.push(feature({type: 'Point', coordinates: a}, {id: `h${k}a`, c: C.late, r: 2.6, w: 1.4, k}));
      R.rings.push(feature({type: 'Point', coordinates: b}, {id: `h${k}b`, c: C.late, r: 2.6, w: 1.4, k}));
    });
    const recs = headline.records.filter((r) => r[0]);
    R.allDue = recs.map((r) => dayNum(r[0])).sort((a, b) => a - b);
    R.onTimeDue = recs.filter((r) => r[1] === 'T').map((r) => dayNum(r[0])).sort((a, b) => a - b);
    R.late = headline.late;
    R.total = headline.total;

    const q = (s) => document.querySelector(s);
    els = {
      lead: q('.hl-lead'), num: q('.hl-num .num'), rest: q('.hl-rest'), total: q('.hl-total'), more: q('.hl-more'),
      headline: q('.headline'), bar: q('.timebar'), m: q('.tb-m'), y: q('.tb-y'), note: q('.tb-note'),
      track: q('.tb-track'), past: q('.tb-past'), ticks: q('.tb-ticks'), today: q('.tb-today'), head: q('.tb-head'), play: q('.tb-play'),
    };
    els.total.textContent = inGroup(R.total);
    // year ticks
    let html = '';
    for (let y = 2015; y <= 2029; y++) {
      const x = ((dayNum(`${y}-01-01`) - T0) / (T1 - T0)) * 100;
      const major = y % 5 === 0 || y === 2029;
      html += `<i style="left:${x}%"></i><span class="${major ? '' : 'minor'}" style="left:${x}%">${y}</span>`;
    }
    const xt = ((TODAY - T0) / (T1 - T0)) * 100;
    html += `<div class="future" style="left:${xt}%;right:0"></div>`;
    els.ticks.innerHTML = html;
    els.today.style.left = xt + '%';
    els.note.textContent = `Map: NHAI routes with a published line. Count: all ${R.total} projects being built.`;

    tm = {manual: false, date: TODAY, playing: false, fillT: 1, wasPast: false};
    const setFromX = (clientX) => {
      const r = els.track.getBoundingClientRect();
      const u = clamp((clientX - r.left) / r.width);
      tm.date = lerp(T0, T1, u);
      tm.playing = false;
    };
    const takeOver = () => {
      const eng = ctx.engine;
      if (!tm.manual) {
        tm.manual = true;
        eng.st.t = home.duration;
        eng.setPlaying(false);
      }
    };
    els.track.addEventListener('pointerdown', (e) => {
      takeOver();
      els.track.setPointerCapture(e.pointerId);
      setFromX(e.clientX);
      const move = (ev) => setFromX(ev.clientX);
      const up = () => {
        els.track.removeEventListener('pointermove', move);
        els.track.removeEventListener('pointerup', up);
      };
      els.track.addEventListener('pointermove', move);
      els.track.addEventListener('pointerup', up);
    });
    els.track.addEventListener('keydown', (e) => {
      const step = {ArrowRight: 30.44, ArrowLeft: -30.44, PageUp: 365.25, PageDown: -365.25}[e.key];
      if (step || e.key === 'Home' || e.key === 'End') {
        e.preventDefault();
        takeOver();
        tm.playing = false;
        if (e.key === 'Home') tm.date = T0;
        else if (e.key === 'End') tm.date = T1;
        else tm.date = clamp(tm.date + step, T0, T1);
      }
    });
    els.play.addEventListener('click', () => {
      takeOver();
      if (tm.playing) {
        tm.playing = false;
        return;
      }
      if (tm.date >= T1 - 20 || Math.abs(tm.date - TODAY) < 2) tm.date = T0;
      tm.playing = true;
    });
  },

  enter(ctx) {
    tm.manual = false;
    tm.playing = false;
    tm.date = TODAY;
    ctx.routeState.reset();
    dimRoutes(ctx, 1);
    const {map} = ctx;
    if (ctx.atlas) {
      ctx.ringState.reset();
      map.getSource('rings').setData(fc(R.rings));
    }
    const phone = ctx.phone();
    const pad = phone
      ? {top: 210, bottom: 190, left: 12, right: 12}
      : {top: 96, bottom: 170, left: 400, right: 40};
    const cam = map.cameraForBounds([[68.2, 7.0], [97.4, 35.8]], {padding: pad});
    fit = {center: [cam.center.lng, cam.center.lat], zoom: cam.zoom, phone};
    for (const p of ctx.data.places.places) {
      if (['New Delhi', 'Mumbai', 'Kolkata', 'Chennai', 'Bengaluru', 'Hyderabad'].includes(p.name)) {
        const cls = (p.code === 'PPLC' ? 'city lbl-capital' : 'city') + (p.name === 'Bengaluru' || p.name === 'Mumbai' ? ' lbl-left' : '');
        ctx.labels.add('h:' + p.name, p.c, `<i class="dot"></i><span class="t">${p.name}</span>`, cls);
      }
    }
  },

  resize(ctx) {
    this.enter(ctx);
  },

  leave(ctx) {
    const P = ctx.paint;
    for (const id of ['r-glow', 'r-case', 'r-solid', 'r-dash-long', 'r-dash-short', 'r-dot']) {
      /* hidden through feature state */
    }
    ctx.routeState.reset();
    for (const id of ['f-rest', 'f-case', 'f-late', 'f-ontime', 'f-wd', 'i-done', 'i-open', 'i-ontime', 'i-late', 'i-late-glow', 'graticule', 'outline-glow', 'outline']) P(id, 'line-opacity', 0);
    ctx.labels.clear('h:');
    if (ctx.atlas) {
      ctx.ringState.reset();
      ctx.map.getSource('rings').setData(EMPTY);
    }
    tm.playing = false;
  },

  tick(dt, ctx) {
    if (tm.manual && tm.playing) {
      const before = tm.date;
      if (ctx.RM) {
        // calm fallback: the years step, one per second, no sweep and no glow
        tm.acc = (tm.acc || 0) + dt;
        if (tm.acc >= 1) {
          tm.acc = 0;
          tm.date = Math.min(T1, tm.date + 365.25);
        }
      } else tm.date = Math.min(T1, tm.date + dt * 520);
      if (before < TODAY && tm.date >= TODAY) tm.fillT = 0;
      if (tm.date >= T1) tm.playing = false;
    }
    if (tm.manual && tm.fillT < 1) tm.fillT = ctx.RM ? 1 : Math.min(1, tm.fillT + dt / 1.1);
  },

  camera(t, ctx) {
    if (!fit) return null;
    const P = fit.phone;
    // globe: from over Africa, turn east to India and come down
    const g = seg(t, 0, K.globeB);
    const lon = lerp(-2, fit.center[0], ease.inOutCubic(g));
    const lat = lerp(6, fit.center[1], ease.inOutCubic(g));
    let zoom = lerp(P ? 0.85 : 1.25, fit.zoom - 0.35, ease.inOutSine(seg(t, 0.3, K.globeB)));
    // relief: tilt up, settle in
    const r = arrive(seg(t, K.reliefA, K.reliefB + 0.6));
    const pitch = lerp(0, P ? 34 : 46, r);
    const bearing = lerp(0, -9, r) + lerp(0, 5, ease.inOutSine(seg(t, K.reliefB, K.end)));
    zoom += lerp(0, P ? 0.3 : 0.62, r) + lerp(0, 0.1, ease.inOutSine(seg(t, K.reliefB, K.end)));
    const center = [lon, lat - lerp(0, P ? 1.4 : 1.8, r)];
    return {center, zoom, pitch, bearing};
  },

  render(t, ctx) {
    const {map, paint: P} = ctx;
    const done = tm.manual; // interactive: intro finished
    const ti = done ? K.end : t;

    // ---- globe and relief
    P('graticule', 'line-opacity', 0.6 * (1 - seg(ti, 2.6, K.globeB)));
    const A = ctx.atlas;
    if (A) {
      // Field Atlas: the survey's contours sketch in from the lowlands up, then India is cut out and inked
      const H = lerp(-300, 7600, ease.inOutSine(seg(ti, 0.5, 3.9)));
      const rise = (op) => ['interpolate', ['linear'], ['-', H, ['get', 'ele']], -50, 0, 350, op];
      P('contour-minor', 'line-opacity', rise(0.45));
      P('contour-major', 'line-opacity', rise(0.6));
      P('mask', 'fill-opacity', lerp(0.35, 1, ease.inOutSine(seg(ti, 3.6, 5.8))));
      P('land', 'fill-opacity', ease.outCubic(seg(ti, 3.9, 5.8)));
    }
    const trace = arrive(A ? seg(ti, 3.3, 5.6) : seg(ti, K.traceA, K.traceB));
    P('outline', 'line-gradient', gradient(C.cap, trace));
    P('outline-glow', 'line-gradient', gradient(C.cap, trace));
    const capFade = 1 - seg(ti, K.traceB + 0.2, K.reliefB);
    P('outline', 'line-opacity', capFade);
    P('outline-glow', 'line-opacity', 0.55 * capFade);
    P('outline-rest', 'line-opacity', 0.85 * seg(ti, K.traceB - 0.4, K.reliefB));
    P('relief', 'color-relief-opacity', A ? 0 : ease.outCubic(seg(ti, 2.4, 5.2)));
    P('hillshade', 'hillshade-exaggeration', C.hillMax * ease.outCubic(seg(ti, A ? 4.6 : K.reliefA, K.reliefB)));
    setRelief(map, ctx.RECORD && ctx.lowTerrain ? 0 : 7 * arrive(seg(ti, K.reliefA, K.reliefB)));
    P('state-band', 'line-opacity', 0.45 * seg(ti, 5.4, 7.2));
    P('state-line', 'line-opacity', 0.55 * seg(ti, 5.6, 7.4));

    // ---- the opening draw-in (today's picture), then handed to the time-machine layers
    const intro = ti < K.rewindA;
    const pd = arrive(seg(ti, K.drawA, K.drawA + 1.7));
    const po = arrive(seg(ti, K.drawA + 0.35, K.drawA + 2.0));
    const pt = arrive(seg(ti, K.drawA + 0.7, K.drawA + 2.4));
    const pl = arrive(seg(ti, K.drawA + 1.0, K.drawB));
    P('i-done', 'line-gradient', gradient(C.done, pd));
    P('i-open', 'line-gradient', gradient(C.open, po));
    P('i-ontime', 'line-gradient', gradient(C.ontime, pt));
    P('i-late', 'line-gradient', gradient(C.late, pl));
    P('i-late-glow', 'line-gradient', gradient(C.late, pl));
    P('i-done', 'line-opacity', intro ? (A ? 1 : 0.72) : 0);
    P('i-open', 'line-opacity', intro ? 1 : 0);
    P('i-ontime', 'line-opacity', intro ? 1 : 0);
    P('i-late', 'line-opacity', intro ? 1 : 0);
    P('i-late-glow', 'line-opacity', intro ? 0.5 * Math.sin(Math.PI * seg(ti, K.drawA + 1.0, K.drawB + 0.9)) : 0);

    // ---- time machine
    const D = done ? tm.date : dateAt(t);
    const showTM = !intro;
    let fillP;
    if (done) fillP = D >= TODAY ? tm.fillT : 0;
    else fillP = t >= K.playB ? arrive(seg(t, K.playB + 0.05, K.playB + 1.5)) : 0;
    const playing = done ? tm.playing : t > K.rewindB && t < K.backB;
    const glowOn = playing && !ctx.RM;
    const S = ctx.routeState;
    for (const r of R) {
      let ph = 0, g = 0;
      if (!showTM) ph = 0;
      else if (D >= TODAY - 0.5) {
        ph = 4;
        if (glowOn && D > TODAY && r.st === 'uc_on_time' && r.d != null && D >= r.d && D - r.d < GLOW_DAYS) g = 1 - (D - r.d) / GLOW_DAYS;
      } else if (r.s == null || D < r.s) ph = 0;
      else if (r.d == null || D < r.d) {
        ph = 1;
        if (glowOn && D - r.s < GLOW_DAYS) g = 0.7 * (1 - (D - r.s) / GLOW_DAYS);
      } else if (r.st === 'uc_late') {
        ph = 2;
        if (glowOn && D - r.d < GLOW_DAYS) g = 1 - (D - r.d) / GLOW_DAYS;
      } else ph = 3;
      const f = r.filled && ph === 4 ? smoothF(fillP) : 0;
      S.set(r.i, {ph, g, f});
    }
    if (A) {
      // ring markers pop at the ends of late routes: after the draw-in, and again when the years reach today
      for (const f of R.rings) {
        const k = f.properties.k;
        let pop;
        if (done) pop = D >= TODAY - 0.5 ? 1 : 0;
        else if (t < K.rewindA) pop = spring(t - (K.drawB - 0.3 + k * 0.008), {stiffness: 260, damping: 14});
        else if (t < K.playB) pop = Math.max(0, 1 - (t - K.rewindA) / 0.25);
        else pop = D >= TODAY - 0.5 ? spring(t - (K.playB + 0.6 + k * 0.006), {stiffness: 260, damping: 14}) : 0;
        if (ctx.RM) pop = pop > 0.01 ? 1 : 0;
        ctx.ringState.set(f.properties.id, {pop: Math.max(0, pop)});
      }
    }
    const showFill = showTM && D >= TODAY - 0.5 ? 1 : 0;
    const fd = ease.outCubic(seg(fillP, 0.08, 1));
    P('f-rest', 'line-opacity', showFill * 0.5 * seg(fillP, 0, 0.3));
    P('f-case', 'line-opacity', showFill * 0.6 * seg(fillP, 0, 0.2));
    P('f-late', 'line-opacity', showFill);
    P('f-ontime', 'line-opacity', showFill);
    P('f-wd', 'line-opacity', showFill);
    P('f-late', 'line-gradient', gradient(C.late, fd));
    P('f-ontime', 'line-gradient', gradient(C.ontime, fd));
    P('f-wd', 'line-gradient', gradient(C.doneHi, fd));

    // ---- words
    const hlIn = seg(ti, K.countA - 0.4, K.countA + 0.5);
    els.headline.style.opacity = arrive(hlIn).toFixed(3);
    els.headline.style.transform = `translate3d(0, ${(1 - arrive(hlIn)) * 18}px, 0)`;
    let n;
    if (intro) n = Math.round(R.late * ease.outExpo(seg(ti, K.countA, K.countB)));
    else n = D >= TODAY ? R.late : countBefore(R.allDue, D);
    els.num.textContent = inGroup(n);
    const mp = monthParts(Math.round(D));
    let lead = '', rest, more = '';
    if (intro || Math.abs(D - TODAY) < 1) {
      lead = `On ${fmtDate('2026-11-30')}`;
      rest = 'NHAI highway projects being built are past their scheduled date.';
      more = '“Scheduled” is the date NHAI lists, which may be the original one, before extensions.';
    } else if (D < TODAY) {
      lead = `By ${mp.m}-${mp.y}`;
      rest = 'NHAI projects being built today had already passed their scheduled date.';
      more = '“Scheduled” is the date NHAI lists, which may be the original one, before extensions.';
    } else {
      lead = `By ${mp.m}-${mp.y}`;
      rest = 'NHAI highway projects being built are past their scheduled date today.';
      const due = countBefore(R.onTimeDue, D + 1);
      more = `<b>+${inGroup(due)}</b> more fall due by ${mp.m}-${mp.y} (scheduled, NHAI). Whether they finish is not known yet.`;
    }
    if (els.lead.textContent !== lead) els.lead.textContent = lead;
    const restHtml = `of <b class="num hl-total">${inGroup(R.total)}</b> ${rest}`;
    if (els.rest.innerHTML !== restHtml) els.rest.innerHTML = restHtml;
    if (els.more.innerHTML !== more) els.more.innerHTML = more;

    // ---- the time bar
    const barIn = done ? 10 : t - K.barA;
    const sp = ctx.RM ? 1 : spring(barIn, {stiffness: 120, damping: 17});
    els.bar.style.opacity = clamp(barIn * 3).toFixed(3);
    els.bar.style.transform = `translate3d(0, ${((1 - sp) * 60).toFixed(1)}px, 0)`;
    els.bar.classList.toggle('playing', !!playing);
    els.m.textContent = mp.m;
    els.y.textContent = mp.y;
    const u = (D - T0) / (T1 - T0);
    const w = els.track.clientWidth;
    els.head.style.transform = `translate3d(${(u * w).toFixed(1)}px, 0, 0)`;
    els.past.style.transform = `scaleX(${Math.min(u, (TODAY - T0) / (T1 - T0)).toFixed(4)})`;
    els.track.setAttribute('aria-valuenow', String(mp.y));
    els.track.setAttribute('aria-valuetext', `${mp.m} ${mp.y}`);
    // today marker pulses when the playhead arrives
    const pulseT = done ? (D >= TODAY ? (1 - tm.fillT) : 1) : seg(t, K.playB, K.playB + 1.3);
    const pulse = done ? (D >= TODAY && tm.fillT < 1 ? 1 - tm.fillT : 0) : (t >= K.playB ? 1 - pulseT : 0);
    els.today.style.setProperty('--pulse', pulse.toFixed(3));
    els.today.style.setProperty('--pulse-s', (1 + (1 - pulse) * 1.6).toFixed(3));
  },

  labels(t, ctx) {
    const ti = tm.manual ? K.end : t;
    const names = ['New Delhi', 'Mumbai', 'Kolkata', 'Chennai', 'Hyderabad', 'Bengaluru'];
    names.forEach((n, k) => {
      const a = arrive(seg(ti, K.drawA + 0.6 + k * 0.12, K.drawA + 1.4 + k * 0.12));
      ctx.labels.place('h:' + n, a * 0.95, (1 - a) * 6);
    });
  },

  ended() {},
  handOver() {},
};

function smoothF(p) {
  return clamp(p / 0.25);
}
