// Scene 2 · Corridor fly-through: Delhi–Mumbai Expressway.
// The camera flies the real alignment (a smoothed line through the packages' published routes). Each
// package lights as it is passed, the ticker logs it with its status, the tally counts up, and the flight
// ends on the whole road with the corridor's rollup. Statuses are the live site's (after verified events).
import {seg, ease, arrive, lerp, clamp, fmtDate, humanDays, inGroup, bearingOf, angLerp, fmtMonth, partsOf, spring, fc, feature, EMPTY} from '../util.js';
import {C, base, todayRoutes} from '../map.js';

const K = {flyA: 2.6, flyB: 21.2, outB: 24.2, end: 25.4};
const ROW = 76;

let P = null; // packages in ticker order
let path = null;
let els = null;
let fitCam = null;
let calls = null;

const STATUS = {
  completed: {cls: 'done', word: 'Done', tally: 'Done'},
  open_pending: {cls: 'open', word: 'Open, some work left', tally: 'Open, work left'},
  work_done: {cls: 'done', word: 'Work done, awaiting sign-off', tally: 'Work done'},
  uc_late: {cls: 'late', word: 'Being built · late', tally: 'Being built, late'},
  uc_on_time: {cls: 'ontime', word: 'Being built · on time', tally: 'Being built'},
  awarded: {cls: 'notstarted', word: 'Builder chosen, not started', tally: 'Re-awarded'},
  terminated: {cls: 'done', word: 'Contract cancelled', tally: 'Cancelled'},
  approved: {cls: 'notstarted', word: 'Approved, no builder yet', tally: 'Approved'},
};
const TALLY = ['completed', 'open_pending', 'uc_late', 'awarded', 'work_done', 'terminated'];
const ICON = {
  late: '<svg viewBox="0 0 20 20"><circle cx="10" cy="10" r="7.2"/><path d="M10 5.6v4.8l3 1.8"/></svg>',
  open: '<svg viewBox="0 0 20 20"><path d="M4 10.5l3.6 3.6L16 6"/></svg>',
  done: '<svg viewBox="0 0 20 20"><path d="M4 10.5l3.6 3.6L16 6"/></svg>',
  notstarted: '<svg viewBox="0 0 20 20"><path d="M3 10h3M8.5 10h3M14 10h3"/></svg>',
  ontime: '<svg viewBox="0 0 20 20"><circle cx="10" cy="10" r="7.2"/><path d="M10 5.6v4.8"/></svg>',
  cancelled: '<svg viewBox="0 0 20 20"><path d="M5.5 5.5l9 9M14.5 5.5l-9 9"/></svg>',
};

function statusLine(p) {
  const s = STATUS[p.status] || STATUS.completed;
  let w = s.word;
  const L = p.lead;
  if (p.status === 'uc_late' && p.late) w = `Being built · late by ${humanDays(p.late)}`;
  if (L?.kind === 'opened') w = `Opened ${fmtDate(L.first)}${L.trial === L.first ? ' (trial)' : ''}${L.delay ? `, ${humanDays(L.delay)} after the scheduled date` : ''}`;
  if (L?.kind === 'reawarded') w = `Remaining work re-awarded to ${L.contractor}, ${fmtDate(L.date)}`;
  if (L?.kind === 'work_done') w = `Work done (${L.pct}%), awaiting sign-off`;
  const icon = p.status === 'terminated' ? ICON.cancelled : ICON[s.cls] || '';
  return {cls: s.cls, html: `${icon}<span>${w}</span>`, word: w};
}

function pathAt(u) {
  const n = path.length - 1;
  const x = clamp(u) * n;
  const i = Math.min(n - 1, Math.floor(x));
  const f = x - i;
  return [lerp(path[i][0], path[i + 1][0], f), lerp(path[i][1], path[i + 1][1], f)];
}
function headingAt(u) {
  // averaged look-ahead heading for a calm camera
  let b = bearingOf(pathAt(u - 0.012), pathAt(u + 0.03));
  const b2 = bearingOf(pathAt(u), pathAt(u + 0.06));
  return angLerp(b, b2, 0.5);
}
const flyU = (t) => ease.inOutSine(seg(t, K.flyA, K.flyB));
function tAtU(u) {
  let lo = K.flyA, hi = K.flyB;
  for (let k = 0; k < 40; k++) {
    const m = (lo + hi) / 2;
    if (flyU(m) < u) lo = m;
    else hi = m;
  }
  return hi;
}
function midOf(g) {
  const parts = partsOf(g);
  const longest = parts.reduce((a, b) => (b.length > a.length ? b : a), parts[0]);
  return longest[Math.floor(longest.length / 2)];
}

export const corridor = {
  id: 'corridor',
  duration: K.end,
  blend: 2.2,
  atlasPitch: [0.72, 44],

  init(ctx) {
    const d = ctx.data.dme;
    path = d.path;
    P = d.packages.map((p) => ({...p, u: p.param ? p.param[0] : p.param_est ?? 1}));
    P.sort((a, b) => a.u - b.u || a.order - b.order);
    for (const p of P) {
      p.tLit = p.u >= 0.999 ? K.flyB - 0.2 : p.u <= 0 ? K.flyA : tAtU(p.u);
      p.line = statusLine(p);
      p.notable = p.status !== 'completed' || p.lead;
      p.mid = p.geometry ? midOf(p.geometry) : null;
    }
    // notable packages get a callout on the map, held until the next one
    calls = P.filter((p) => p.notable && p.mid && p.status !== 'approved');
    calls.forEach((c, k) => (c.tOff = Math.min((calls[k + 1]?.tLit ?? K.outB) - 0.05, c.tLit + 2.2)));

    const q = (s) => document.querySelector('.ui-corridor ' + s);
    els = {panel: document.querySelector('.ui-corridor'), title: q('.c-title'), meta: q('.c-meta'), n: q('.c-n'), of: q('.c-of'), state: q('.c-state'), tally: q('.c-tally'), ticker: q('.c-ticker'), final: q('.c-final'), rollup: q('.c-rollup'), cost: q('.c-cost'), due: q('.c-due')};
    els.title.textContent = d.name;
    els.meta.textContent = `${inGroup(Math.round(d.length_km))} km · ${d.rollup.packages} packages · ${d.states.join(', ')}`;
    els.of.textContent = d.rollup.packages;
    els.tally.innerHTML = TALLY.map((k) => `<li data-k="${k}"><b class="num">0</b><i class="sw sw-${STATUS[k].cls === 'notstarted' ? 'ns' : STATUS[k].cls}"></i>${STATUS[k].tally}</li>`).join('');
    els.tallyB = [...els.tally.querySelectorAll('b')];
    els.ticker.innerHTML = P.map((p) => {
      const where = p.short ? p.short : '';
      const sec = (p.section_name || '').replace(/ \(.*\)$/, '').replace(' Expressway', '').replace(' National Corridor', '').replace('DND-', '');
      const spur = /spur/i.test(`${p.title} ${p.short}`);
      const label = p.label ? p.label.replace('Pkg', 'Package') : spur ? 'Spur' : sec || 'Link';
      p.tickLabel = label;
      return `<li class="is-${p.line.cls}"><p class="tk-k">${label}${sec && label !== sec ? ` <span class="src">· ${sec}</span>` : ''}</p><p class="tk-p">${where}${p.kind === 'none' ? ' · route not published' : p.kind === 'approx' ? ' · approximate line' : ''}</p><p class="tk-s s-${p.line.cls}">${p.line.word}</p></li>`;
    }).join('');
    els.items = [...els.ticker.children];
    const R = d.rollup_live || {};
    const parts = (R.parts || []).map((x) => {
      const words = {completed: 'done', open_to_traffic: 'open, some work left', work_done: 'work done, awaiting sign-off', under_construction: 'being built', re_awarded: 're-awarded', terminated: 'cancelled'}[x.k] || x.k;
      const late = x.late ? ` <span class="late">(${x.late === x.n ? 'all' : x.late} late)</span>` : '';
      return `<b>${x.n}</b> ${words}${late}`;
    });
    els.rollup.innerHTML = parts.join(' · ');
    els.cost.innerHTML = `₹${inGroup(Math.round(d.cost.cost_cr))} crore<small>NHAI's total capital cost, sum of ${d.cost.packages} packages</small>`;
    els.due.textContent = `Due ${fmtMonth(d.scheduled_first)} – ${fmtMonth(d.scheduled_last)} (scheduled, NHAI) · ${R.late ?? d.rollup.late} packages late`;
  },

  enter(ctx) {
    const {map} = ctx;
    const phone = ctx.phone();
    const pad = phone ? {top: 90, bottom: ctx.H() * 0.5, left: 20, right: 20} : {top: 120, bottom: 60, left: 440, right: 80};
    const c = map.cameraForBounds([[72.75, 19.0], [77.45, 28.7]], {padding: pad});
    fitCam = {center: [c.center.lng, c.center.lat], zoom: c.zoom, phone, pad};
    todayRoutes(ctx);
    base(ctx, {terrain: 2.2, routesDim: 0.22});
    ctx.dmeState.reset();
    for (const p of ctx.data.places.places) {
      if (['New Delhi', 'Gurugram', 'Dausa', 'Jaipur', 'Sawai Madhopur', 'Kota', 'Mandsaur', 'Ratlam', 'Jhabua', 'Godhra', 'Vadodara', 'Bharuch', 'Surat', 'Valsad', 'Virar', 'Mumbai'].includes(p.name)) {
        ctx.labels.add('c:' + p.name, p.c, `<i class="dot"></i><span class="t">${p.name}</span>`, 'town lbl-on');
      }
    }
    for (const c of calls) ctx.labels.add('cc:' + c.id, c.mid, '', 'callout');
    ctx.labels.add('c:me', path[0], '<i class="me"></i>', 'me');
    if (ctx.atlas) {
      // Field Atlas: a ring at the start of every drawn package, popping as the flight passes it
      const col = {uc_late: C.late, uc_on_time: C.ontime, open_pending: C.open, completed: C.done, work_done: C.done, terminated: C.done};
      const rings = P.filter((p) => p.geometry && p.kind === 'route').map((p) => feature({type: 'Point', coordinates: partsOf(p.geometry)[0][0]}, {id: 'c' + p.order, c: col[p.status] || C.ink, r: 3.6, w: 1.6}));
      rings.push(feature({type: 'Point', coordinates: path[0]}, {id: 'c-start', c: C.ink, r: 6, w: 2.4}));
      rings.push(feature({type: 'Point', coordinates: path[path.length - 1]}, {id: 'c-end', c: C.ink, r: 6, w: 2.4}));
      ctx.ringState.reset();
      ctx.map.getSource('rings').setData(fc(rings));
    }
  },
  resize(ctx) {
    this.enter(ctx);
  },
  leave(ctx) {
    ctx.paint('d-ghost', 'line-opacity', 0);
    ctx.dmeState.reset();
    ctx.labels.clear('c:');
    ctx.labels.clear('cc:');
    if (ctx.atlas) {
      ctx.ringState.reset();
      ctx.map.getSource('rings').setData(EMPTY);
    }
  },

  camera(t, ctx) {
    const ph = fitCam.phone;
    const z = ph ? 7.3 : 7.85;
    const pitch = ph ? 55 : 60;
    if (t < K.flyB) {
      const u = flyU(t);
      const look = pathAt(u + 0.022);
      const cam = {center: look, zoom: z, pitch, bearing: headingAt(u), padding: ph ? {top: 60, bottom: ctx.H() * 0.42, left: 0, right: 0} : {top: 80, bottom: 0, left: 380, right: 0}};
      // a breath in the zoom keeps the flight alive
      cam.zoom += 0.12 * Math.sin(Math.PI * seg(t, K.flyA, K.flyB));
      if (t < K.flyA) {
        // approach: from a high national view down onto the start of the road
        const w = ease.inOutCubic(seg(t, 0, K.flyA));
        const s = {center: [78.2, 25.2], zoom: ph ? 4.1 : 4.7, pitch: 18, bearing: 0};
        return {
          center: [lerp(s.center[0], cam.center[0], w), lerp(s.center[1], cam.center[1], w)],
          zoom: lerp(s.zoom, cam.zoom, ease.inOutSine(w)),
          pitch: lerp(s.pitch, cam.pitch, w),
          bearing: angLerp(s.bearing, cam.bearing, w),
          padding: cam.padding,
        };
      }
      return cam;
    }
    // pull back to the whole road
    const w = ease.inOutCubic(seg(t, K.flyB, K.outB));
    const u = 1;
    const from = {center: pathAt(u + 0.022), zoom: z + 0, pitch, bearing: headingAt(1)};
    const to = {center: fitCam.center, zoom: fitCam.zoom - 0.1, pitch: 32, bearing: 0};
    return {
      center: [lerp(from.center[0], to.center[0], w), lerp(from.center[1], to.center[1], w)],
      zoom: lerp(from.zoom, to.zoom, w) - 0.6 * Math.sin(Math.PI * w),
      pitch: lerp(from.pitch, to.pitch, w),
      bearing: angLerp(from.bearing, to.bearing, w) + lerp(0, -6, ease.inOutSine(seg(t, K.outB, K.end))),
      padding: {top: 0, bottom: 0, left: 0, right: 0},
    };
  },

  render(t, ctx) {
    const Pt = ctx.paint;
    const S = ctx.dmeState;
    Pt('d-ghost', 'line-opacity', 0.3 * arrive(seg(t, 0.3, 1.8)));
    let passed = 0;
    const tally = Object.fromEntries(TALLY.map((k) => [k, 0]));
    let current = null;
    for (const p of P) {
      const on = t >= p.tLit;
      if (on) {
        passed++;
        if (p.status in tally) tally[p.status]++;
        current = p;
      }
      if (p.geometry) {
        const lit = ctx.RM ? 1 : arrive(seg(t, p.tLit, p.tLit + 0.5));
        const g = ctx.RM ? 0 : on ? Math.max(0, 1 - (t - p.tLit) / (p.status === 'uc_late' ? 1.8 : 1.1)) : 0;
        S.set(p.order, {lit, g});
        if (ctx.atlas && p.kind === 'route') ctx.ringState.set('c' + p.order, {pop: ctx.RM ? 1 : Math.max(0, spring(t - p.tLit, {stiffness: 280, damping: 15}))});
      }
    }
    if (ctx.atlas) {
      ctx.ringState.set('c-start', {pop: ctx.RM ? 1 : Math.max(0, spring(t - (K.flyA - 0.4), {stiffness: 220, damping: 14}))});
      ctx.ringState.set('c-end', {pop: ctx.RM ? 1 : Math.max(0, spring(t - (K.flyB - 0.3), {stiffness: 220, damping: 14}))});
    }
    els.n.textContent = passed;
    TALLY.forEach((k, i) => (els.tallyB[i].textContent = tally[k]));
    els.state.textContent = current ? current.states.join(' · ') : 'Delhi';

    // ticker: newest on top, older rows slide down
    const lits = P.map((p) => p.tLit);
    for (let i = 0; i < P.length; i++) {
      const p = P[i];
      const li = els.items[i];
      if (t < p.tLit) {
        li.style.visibility = 'hidden';
        continue;
      }
      let slot = 0;
      for (let j = i + 1; j < P.length; j++) if (t >= lits[j]) slot += ease.outCubic(seg(t, lits[j], lits[j] + 0.4));
      const enter = ease.outCubic(seg(t, p.tLit, p.tLit + 0.4));
      const max = ctx.phone() ? 1 : 3;
      const op = enter * (1 - seg(slot, max - 0.6, max));
      if (op <= 0.01) {
        li.style.visibility = 'hidden';
        continue;
      }
      li.style.visibility = 'visible';
      li.style.opacity = op.toFixed(3);
      li.style.transform = `translate3d(0, ${(slot * ROW - (1 - enter) * 14).toFixed(1)}px, 0)`;
    }
    const fin = ctx.RM ? 1 : arrive(seg(t, K.flyB + 0.6, K.outB));
    els.ticker.style.opacity = (1 - seg(fin, 0, 0.5)).toFixed(3);
    els.final.style.opacity = fin.toFixed(3);
    els.final.style.transform = `translate3d(0, ${((1 - fin) * 12).toFixed(1)}px, 0)`;
    const pin = ctx.RM ? 1 : arrive(seg(t, 0.4, 1.4));
    els.panel.style.opacity = pin.toFixed(3);
    els.panel.style.transform = `translate3d(${((1 - pin) * -24).toFixed(1)}px, 0, 0)`;
  },

  labels(t, ctx) {
    const L = ctx.labels;
    // towns near the camera fade in and out as they pass
    const cam = ctx.map.getCenter();
    for (const p of ctx.data.places.places) {
      const key = 'c:' + p.name;
      if (!L.items.has(key)) continue;
      const dx = (p.c[0] - cam.lng) * Math.cos((cam.lat * Math.PI) / 180), dy = p.c[1] - cam.lat;
      const dist = Math.hypot(dx, dy) * 111;
      const overview = ['New Delhi', 'Jaipur', 'Kota', 'Ratlam', 'Vadodara', 'Surat', 'Mumbai'].includes(p.name);
      const out = seg(t, K.flyB + 0.4, K.outB);
      const near = lerp(clamp(1 - (dist - 140) / 120), overview ? 1 : 0, out);
      L.place(key, near * arrive(seg(t, 1.2, 2.4)));
    }
    // where the flight is: a small NH-yellow light on the road
    const u = flyU(t);
    L.items.get('c:me').lngLat = pathAt(u);
    L.place('c:me', ctx.RM ? 0 : seg(t, K.flyA - 0.6, K.flyA) * (1 - seg(t, K.flyB - 0.2, K.flyB + 0.6)));
    for (const c of calls) {
      const key = 'cc:' + c.id;
      const a = ctx.RM ? 0 : arrive(seg(t, c.tLit, c.tLit + 0.35)) * (1 - ease.inCubic(seg(t, c.tOff - 0.3, c.tOff)));
      if (a > 0.01) {
        const lbl = c.tickLabel || 'Spur';
        L.add(key, c.mid, `<i class="callout-pin"></i><div class="callout"><span class="k">${lbl}</span><span class="s s-${c.line.cls}">${c.line.html}</span></div>`, 'callout');
      }
      L.place(key, a, (1 - a) * 8);
    }
  },
};
