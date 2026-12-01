// Scene 3 · Project page: Jagtial – Karimnagar, NH-563 (approved, no builder yet), then a real package
// being built and late, to show the progress fill. Everything animated here is a dated record: tender
// corrigenda from CPPP, cost figures on one ₹ scale with "same basis" only where the backend's comparison
// says so, NHAI's milestone steps, NHAI's work-done share.
import {seg, ease, arrive, spring, lerp, clamp, dayNum, fmtDate, humanDays, inGroup, sliceParts, partsOf, asGeom, feature, fc, EMPTY} from '../util.js';
import {C, base, todayRoutes, ATLAS} from '../map.js';

// panel graphic greys: night values as before; Field Atlas swaps them for paper, rule and sage
const G = (night) => (!ATLAS ? night : {
  '#2b2c27': '#d3d8c0', '#8f8b80': '#8d977c', '#cdc9be': '#526247', '#3a3b35': '#a1aa91', '#4a4b44': '#a1aa91',
  '#24251f': '#e5e8d1', '#6b6a62': '#8d977c', '#151613': '#f5f2e4', '#55544d': '#a1aa91', '#0b0c0a': '#f5f2e4',
}[night] || night);

const K = {
  panelA: 0.5, drawA: 0.9, drawB: 2.8,
  dlA: 2.9, dlB: 9.0,
  costA: 9.3, c1: 9.6, c2: 11.2, c3: 13.0, costB: 14.4,
  roadA: 14.6, roadB: 18.6,
  swap: 19.6, flyA: 19.3, flyB: 22.6,
  fillA: 22.4, fillB: 25.4,
  end: 27.6,
};
const TODAY = dayNum('2026-11-30');
const DL0 = dayNum('2025-11-01');
const DL1 = dayNum('2027-01-31');
const SW0 = dayNum('2025-12-08');

let D = null; // data
let els = null;
let geo = null;
let dl = null; // deadline model
let fitA = null, fitB = null;
let srcKeys = {};
let ringData = [];

const ICON = {
  late: '<svg viewBox="0 0 20 20"><circle cx="10" cy="10" r="7.2"/><path d="M10 5.6v4.8l3 1.8"/></svg>',
  ns: '<svg viewBox="0 0 20 20"><path d="M3 10h3M8.5 10h3M14 10h3"/></svg>',
};

const sweepDay = (t) => lerp(SW0, TODAY, ease.inOutSine(seg(t, K.dlA + 0.3, K.dlB - 0.4)));
function tAtSweep(day) {
  let lo = K.dlA, hi = K.dlB;
  for (let k = 0; k < 40; k++) {
    const m = (lo + hi) / 2;
    if (sweepDay(m) < day) lo = m;
    else hi = m;
  }
  return hi;
}
const ROMAN = ['', 'I', 'II', 'III', 'IV', 'V', 'VI', 'VII', 'VIII', 'IX', 'X', 'XI', 'XII', 'XIII', 'XIV'];

export const project = {
  id: 'project',
  duration: K.end,
  rmTime: K.roadB + 0.5, // reduced motion: the project page at rest; the progress example sits behind "Next"
  blend: 0.01,

  init(ctx) {
    D = ctx.data.nh563;
    const Q = D.progress_example;
    geo = {
      p: partsOf(D.geometry),
      qLine: partsOf(Q.line),
      qDone: partsOf(Q.done),
      qRest: Q.rest,
    };
    const root = document.querySelector('.ui-project');
    const q = (s) => root.querySelector(s);
    els = {
      root, scroll: q('.pp-scroll'), head: q('.pp-head'), stoneNum: q('.stone-num'), tag: q('.pp-tag'), badge: q('.pp-badge'), title: q('.pp-title'), sub: q('.pp-sub'), chip: q('.pp-chip'), verdict: q('.pp-verdict'),
      secDl: q('.sec-deadline'), secCost: q('.sec-cost'), secRoad: q('.sec-road'), secPg: q('.sec-progress'),
      dl: q('.dl'), odo: q('.odo'), bars: q('.cost-bars'), road: q('.road'), pg: q('.pg'),
    };
    buildDeadline();
    buildCost();
    buildRoad();
    buildProgress();
    // page links: the film can also be stepped by hand (and is the only way in reduced motion)
    const go = (t) => {
      const eng = ctx.engine;
      eng.st.t = t;
      eng.st.from = null;
      if (!ctx.RM) eng.setPlaying(true);
      eng.render(true);
    };
    const next = document.createElement('button');
    next.type = 'button';
    next.className = 'pp-next';
    next.innerHTML = 'Next: a package being built, late <span aria-hidden="true">→</span>';
    next.addEventListener('click', () => go(ctx.RM ? K.end : K.swap - 0.4));
    els.secRoad.appendChild(next);
    const back = document.createElement('button');
    back.type = 'button';
    back.className = 'pp-next';
    back.innerHTML = '<span aria-hidden="true">←</span> Back to Jagtial – Karimnagar';
    back.addEventListener('click', () => go(ctx.RM ? project.rmTime : 0));
    els.secPg.appendChild(back);
  },

  enter(ctx) {
    const {map} = ctx;
    const phone = ctx.phone();
    const pad = phone ? {top: 110, bottom: ctx.H() * 0.58, left: 30, right: 30} : {top: 140, bottom: 80, left: 80, right: 560};
    const a = map.cameraForBounds([[D.bbox[0], D.bbox[1]], [D.bbox[2], D.bbox[3]]], {padding: pad});
    const Q = D.progress_example;
    const b = map.cameraForBounds([[Q.bbox[0], Q.bbox[1]], [Q.bbox[2], Q.bbox[3]]], {padding: pad});
    fitA = {center: [a.center.lng, a.center.lat], zoom: a.zoom, phone, pad};
    fitB = {center: [b.center.lng, b.center.lat], zoom: b.zoom};
    todayRoutes(ctx);
    base(ctx, {terrain: 1.8, routesDim: 0.35});
    srcKeys = {};
    map.getSource('p-full').setData(feature(D.geometry));
    map.getSource('q-full').setData(feature(Q.line));
    map.getSource('q-rest').setData(Q.rest ? feature(Q.rest) : EMPTY);
    if (ctx.atlas) {
      // ring markers at the selected routes' ends (ink for NH-563, terracotta for the late package)
      const ends = (parts) => [parts[0][0], parts[parts.length - 1][parts[parts.length - 1].length - 1]];
      const [pa, pb] = ends(geo.p);
      const [qa0, qb0] = ends(geo.qLine);
      ringData = [
        feature({type: 'Point', coordinates: pa}, {id: 'pa', c: C.ink, r: 6, w: 2.4}),
        feature({type: 'Point', coordinates: pb}, {id: 'pb', c: C.ink, r: 6, w: 2.4}),
        feature({type: 'Point', coordinates: qa0}, {id: 'qa', c: C.late, r: 6, w: 2.4}),
        feature({type: 'Point', coordinates: qb0}, {id: 'qb', c: C.late, r: 6, w: 2.4}),
      ];
      ctx.ringState.reset();
      map.getSource('rings').setData(fc(ringData));
    }
    const towns = {Jagtial: 'p', Karimnagar: 'p', Gaya: 'q', Sherghati: 'q', Aurangabad: 'q'};
    for (const p of ctx.data.places.places) if (towns[p.name]) ctx.labels.add(`p${towns[p.name]}:${p.name}`, p.c, `<i class="dot"></i><span class="t">${p.name}</span>`, 'town lbl-on');
    measure();
  },
  resize(ctx) {
    buildDeadline();
    this.enter(ctx);
  },
  leave(ctx) {
    const P = ctx.paint;
    for (const id of ['p-ghost', 'p-case', 'p-line', 'q-halo', 'q-rest', 'q-case', 'q-done']) P(id, 'line-opacity', 0);
    if (ctx.atlas) {
      ctx.ringState.reset();
      ctx.map.getSource('rings').setData(EMPTY);
    }
    P('q-head', 'circle-opacity', 0);
    P('q-head', 'circle-stroke-opacity', 0);
    ctx.labels.clear('pp:');
    ctx.labels.clear('pq:');
  },

  camera(t, ctx) {
    const ph = fitA.phone;
    const start = {center: [79.4, 21.4], zoom: ph ? 3.9 : 4.6, pitch: 12, bearing: 0};
    const A = {center: fitA.center, zoom: fitA.zoom - 0.6, pitch: ph ? 44 : 50, bearing: 10};
    const B = {center: fitB.center, zoom: fitB.zoom - 0.55, pitch: ph ? 44 : 48, bearing: -12};
    const nop = fitA.pad;
    if (t < K.flyA) {
      const w = ease.inOutCubic(seg(t, 0, 2.6));
      const orbit = lerp(0, 16, ease.inOutSine(seg(t, 2.6, K.flyA)));
      return {
        center: [lerp(start.center[0], A.center[0], w), lerp(start.center[1], A.center[1], w)],
        zoom: lerp(start.zoom, A.zoom, ease.inOutSine(w)) + lerp(0, 0.18, ease.inOutSine(seg(t, 2.6, K.flyA))),
        pitch: lerp(start.pitch, A.pitch, w),
        bearing: lerp(start.bearing, A.bearing, w) + orbit,
        padding: nop,
      };
    }
    const w = ease.inOutCubic(seg(t, K.flyA, K.flyB));
    const fromB = A.bearing + 16;
    return {
      center: [lerp(A.center[0], B.center[0], w), lerp(A.center[1], B.center[1], w)],
      zoom: lerp(A.zoom + 0.18, B.zoom, w) - 3.6 * Math.sin(Math.PI * w) + lerp(0, 0.2, ease.inOutSine(seg(t, K.flyB, K.end))),
      pitch: lerp(A.pitch, B.pitch, w) - 22 * Math.sin(Math.PI * w),
      bearing: lerp(fromB, B.bearing, w) + lerp(0, 8, ease.inOutSine(seg(t, K.flyB, K.end))),
      padding: nop,
    };
  },

  render(t, ctx) {
    const P = ctx.paint;
    const {map} = ctx;
    const RM = ctx.RM;
    const second = t >= K.swap;

    // ---- map: NH-563 draws in (selected = NH yellow; dashed = no builder yet)
    const draw = RM ? 1 : arrive(seg(t, K.drawA, K.drawB));
    const away = seg(t, K.flyA, K.flyA + 1.2);
    const setSrc = (id, key, make) => {
      if (srcKeys[id] === key) return;
      srcKeys[id] = key;
      map.getSource(id).setData(make());
      ctx.touch();
    };
    setSrc('p-line', draw.toFixed(4), () => (draw > 0 ? feature(asGeom(sliceParts(geo.p, draw))) : EMPTY));
    P('p-line', 'line-opacity', draw > 0 ? 1 - away * 0.6 : 0);
    // Field Atlas: the selected route in ink on a paper casing, drawn like a surveyor's pen; rings at its ends
    P('p-case', 'line-opacity', ctx.atlas && draw > 0 ? 1 - away * 0.6 : 0);
    if (ctx.atlas) {
      const R = ctx.ringState;
      const pop = (t0) => (RM ? 1 : Math.max(0, spring(t - t0, {stiffness: 240, damping: 13})));
      const gone = 1 - away;
      R.set('pa', {pop: pop(K.drawA) * gone});
      R.set('pb', {pop: pop(K.drawB - 0.1) * gone});
      const qOn = RM ? 1 : seg(t, K.flyB - 0.4, K.flyB);
      R.set('qa', {pop: qOn > 0 ? pop(K.flyB - 0.4) : 0});
      R.set('qb', {pop: qOn > 0 ? pop(K.flyB - 0.1) : 0});
      // the pen's nib rides the head of the line while it is drawn
      const nibOn = !RM && draw > 0.002 && draw < 0.998;
      const nk = nibOn ? draw.toFixed(4) : 'off';
      if (srcKeys.nib !== nk) {
        srcKeys.nib = nk;
        const parts = nibOn ? sliceParts(geo.p, draw) : [];
        const last = parts[parts.length - 1];
        const feats = [...ringData];
        if (last) feats.push(feature({type: 'Point', coordinates: last[last.length - 1]}, {id: 'nib', c: C.ink, r: 2.4, w: 3}));
        map.getSource('rings').setData(fc(feats));
        ctx.touch();
      }
      R.set('nib', {pop: nibOn ? 1 : 0});
    }
    P('p-ghost', 'line-opacity', 0.35 * arrive(seg(t, K.drawA, K.drawB + 0.5)) * (1 - away * 0.7));
    // the progress package: yellow halo = selected; red = late; fill = NHAI's work-done share
    const qa = RM ? 1 : arrive(seg(t, K.flyB - 0.6, K.flyB + 0.4));
    const fill = RM ? 1 : ease.inOutCubic(seg(t, K.fillA, K.fillB));
    P('q-halo', 'line-opacity', 0.22 * qa);
    P('q-rest', 'line-opacity', 0.8 * qa);
    P('q-case', 'line-opacity', 0.7 * qa);
    P('q-done', 'line-opacity', qa);
    const fk = fill.toFixed(4);
    if (srcKeys['q-done'] !== fk) {
      const done = sliceParts(geo.qDone, fill);
      const last = done.length ? done[done.length - 1] : null;
      setSrc('q-done', fk, () => (fill > 0.002 && done.length ? feature(asGeom(done)) : EMPTY));
      setSrc('q-head', fk, () => (last && fill > 0.002 ? feature({type: 'Point', coordinates: last[last.length - 1]}) : EMPTY));
    }
    P('q-head', 'circle-opacity', qa);
    P('q-head', 'circle-stroke-opacity', qa);

    // ---- panel
    const pin = RM ? 1 : spring(t - K.panelA, {stiffness: 150, damping: 20});
    els.root.style.opacity = clamp((t - K.panelA) * 3).toFixed(3);
    els.root.style.transform = ctx.phone() ? `translate3d(0, ${((1 - pin) * 60).toFixed(1)}px, 0)` : `translate3d(${((1 - pin) * 70).toFixed(1)}px, 0, 0)`;
    // page swap: NH-563 → the package being built
    const out = seg(t, K.swap - 0.35, K.swap);
    const inn = seg(t, K.swap, K.swap + 0.5);
    const pageOp = second ? arrive(inn) : 1 - out;
    els.scroll.style.opacity = pageOp.toFixed(3);
    setPage(second);
    // scroll the page to the section in focus
    let y = 0;
    if (!second && !RM) {
      const s1 = M.cost - 96, s2 = M.road - 96;
      y = lerp(0, s1, ease.inOutCubic(seg(t, K.costA - 0.5, K.costA + 0.3)));
      y = lerp(y, s2, ease.inOutCubic(seg(t, K.roadA - 0.5, K.roadA + 0.3)));
      y = Math.max(0, Math.min(y, M.max));
    }
    els.scroll.style.transform = `translate3d(0, ${(-y).toFixed(1)}px, 0)`;

    if (!second) {
      renderDeadline(RM ? K.dlB + 2 : t);
      renderCost(RM ? K.costB + 2 : t);
      renderRoad(RM ? K.roadB + 2 : t);
    } else {
      renderProgress(RM ? K.end : t, fill);
    }
  },

  labels(t, ctx) {
    const L = ctx.labels;
    const a = arrive(seg(t, 1.6, 2.6)) * (1 - seg(t, K.flyA, K.flyA + 0.6));
    L.place('pp:Jagtial', a);
    L.place('pp:Karimnagar', a);
    const b = arrive(seg(t, K.flyB - 0.4, K.flyB + 0.6));
    for (const n of ['Gaya', 'Sherghati', 'Aurangabad']) L.place('pq:' + n, b);
  },
};

// ------------------------------------------------------------------ page content
let page = null;
function setPage(second) {
  const want = second ? 'q' : 'p';
  if (page === want) return;
  page = want;
  const Q = D.progress_example;
  if (second) {
    els.stoneNum.textContent = Q.nh;
    els.tag.textContent = `${Q.state} / Highway`;
    els.badge.textContent = `NH ${Q.nh}`;
    els.stoneNum.setAttribute('font-size', '17');
    els.title.textContent = Q.title;
    els.sub.textContent = `${Q.sub} · ${Q.district}, ${Q.state}`;
    els.chip.className = 'chip pp-chip chip-late';
    els.chip.innerHTML = `${ICON.late}Being built · late`;
    els.verdict.innerHTML = `Due <b>${fmtDate(Q.scheduled)}</b> (scheduled, NHAI) · <span class="late nw">late by ${humanDays(Q.late_days)} (${inGroup(Q.late_days)} days)</span>`;
  } else {
    els.stoneNum.textContent = D.nh;
    els.tag.textContent = 'Telangana / Highway';
    els.badge.textContent = `NH ${D.nh}`;
    els.stoneNum.setAttribute('font-size', '21');
    els.title.textContent = 'Jagtial – Karimnagar';
    els.sub.textContent = `${D.what} · ${D.where}`;
    els.chip.className = 'chip pp-chip chip-notstarted';
    els.chip.innerHTML = `${ICON.ns}${D.status_label}`;
    const works = D.tenders.find((x) => x.kind === 'civil_works');
    els.verdict.innerHTML = `Bids for the civil works due <b>${fmtDate(works.current)}</b> · no completion date published yet`;
  }
  els.secDl.style.display = second ? 'none' : '';
  els.secCost.style.display = second ? 'none' : '';
  els.secRoad.style.display = second ? 'none' : '';
  els.secPg.style.display = second ? '' : 'none';
}

const M = {cost: 0, road: 0, max: 0};
function measure() {
  page = null;
  setPage(false);
  const top = els.scroll.getBoundingClientRect().top;
  M.cost = els.secCost.getBoundingClientRect().top - top;
  M.road = els.secRoad.getBoundingClientRect().top - top;
  M.max = Math.max(0, els.scroll.scrollHeight - els.root.clientHeight + 10);
}

// ------------------------------------------------------------------ moving deadline
function buildDeadline() {
  const W = Math.max(280, (els.dl.clientWidth || 404));
  const x = (day) => 6 + ((day - DL0) / (DL1 - DL0)) * (W - 12);
  const lanes = D.tenders.slice().sort((a, b) => (a.kind === 'civil_works' ? 1 : -1)).map((T) => {
    const name = T.kind === 'civil_works' ? 'Civil works' : 'Supervision consultant (IE)';
    const cs = T.corrigenda.map((c) => ({...c, old: dayNum(c.old_due), nu: dayNum(c.new_due), pub: dayNum(c.published_at), t: 0}));
    return {T, name, cs, orig: dayNum(T.original), pub: dayNum(T.published), cur: dayNum(T.current)};
  });
  for (const L of lanes) for (const c of L.cs) c.t = tAtSweep(c.pub);
  let html = '';
  for (const [k, L] of lanes.entries()) {
    html += `<div class="dl-lane" data-k="${k}">
      <p class="dl-name"><span>${L.name}</span><span class="dl-ct"><span class="dl-days">+0</span> days<small class="dl-times">0 times</small></span></p>
      <svg class="dl-svg" viewBox="0 0 ${W} 52" preserveAspectRatio="none">
        <line x1="${x(L.pub)}" x2="${W - 6}" y1="30" y2="30" stroke="${G('#2b2c27')}" stroke-width="2"/>
        <line class="dl-window" x1="${x(L.pub)}" x2="${x(L.orig)}" y1="30" y2="30" stroke="${G('#8f8b80')}" stroke-width="2"/>
        <circle cx="${x(L.pub)}" cy="30" r="3" fill="${G('#8f8b80')}"/>
        <rect class="dl-push" x="${x(L.orig)}" y="27" height="6" width="0" rx="1" fill="${C.late}" opacity="0.85"/>
        <g class="dl-ticks">${L.cs.map((c) => `<line x1="${x(c.old)}" x2="${x(c.old)}" y1="23" y2="37" stroke="${C.late}" stroke-width="1.2" opacity="0"/>`).join('')}</g>
        <g class="dl-orig"><line x1="${x(L.orig)}" x2="${x(L.orig)}" y1="18" y2="42" stroke="${G('#cdc9be')}" stroke-width="1.5" stroke-dasharray="2 2"/></g>
        ${ATLAS ? `<g class="dl-stamps">${L.cs.map((c, i) => `<g class="dl-stamp" data-x="${(x(c.nu) - 34).toFixed(1)}" data-r="${[-8, 5, -4, 7, -6, 3, -9, 6, -3, 8, -5, 4, -7][i % 13]}"><rect x="-27" y="-8.5" width="54" height="17" stroke-width="1.6"/><rect x="-24.5" y="-6" width="49" height="12" stroke-width="0.6"/><text x="0" y="3.4" text-anchor="middle">REVISED</text></g>`).join('')}</g>` : ''}
        <g class="dl-mark" transform="translate(${x(L.orig)},0)">
          <line x1="0" x2="0" y1="10" y2="40" stroke="${C.ink}" stroke-width="2"/>
          <path d="M0 10h13l-3 4.5 3 4.5H0z" fill="${C.late}"/>
          <circle cx="0" cy="30" r="5" fill="${C.ink}" stroke="${G('#0b0c0a')}" stroke-width="2"/>
        </g>
        <text class="svg-label dl-first" x="${x(L.orig) + 3}" y="50" text-anchor="start">first due ${fmtDate(L.T.original)}</text>
      </svg>
    </div>`;
  }
  // shared month axis with today
  const months = [];
  for (let y = 2025; y <= 2027; y++) for (let m = 1; m <= 12; m += 3) {
    const d = dayNum(`${y}-${String(m).padStart(2, '0')}-01`);
    if (d >= DL0 && d <= DL1) months.push([d, `${['Jan', 'Apr', 'Jul', 'Oct'][(m - 1) / 3]}-${String(y).slice(2)}`]);
  }
  html += `<svg class="dl-axis" viewBox="0 0 ${W} 34" preserveAspectRatio="none">
    <line x1="6" x2="${W - 6}" y1="8" y2="8" stroke="${G('#3a3b35')}" stroke-width="1"/>
    ${months.map(([d, l]) => `<line x1="${x(d)}" x2="${x(d)}" y1="4" y2="12" stroke="${G('#4a4b44')}"/><text class="svg-label" x="${x(d)}" y="27" text-anchor="middle">${l}</text>`).join('')}
    <rect x="${x(TODAY) - 21}" y="-8" width="42" height="14" rx="3" fill="${C.cap}"/><text class="svg-today" x="${x(TODAY)}" y="2.5" text-anchor="middle">TODAY</text>
  </svg>
  <p class="dl-cursor-note"></p>
  <p class="src">Corrigenda as published on CPPP (etenders.gov.in), tenders ${D.tenders.map((T) => T.id).join(' and ')}</p>`;
  els.dl.innerHTML = html;
  // today line across the lanes
  els.dl.style.position = 'relative';
  const today = document.createElement('div');
  today.className = 'dl-todayline';
  today.style.cssText = `position:absolute;top:22px;bottom:68px;left:${x(TODAY) - 0.5}px;width:1px;background:repeating-linear-gradient(${C.cap} 0 3px, transparent 3px 6px);opacity:.75;pointer-events:none`;
  els.dl.appendChild(today);
  const cursor = document.createElement('div');
  cursor.className = 'dl-cursor';
  cursor.style.cssText = `position:absolute;top:22px;bottom:68px;left:0;width:1px;background:${C.ink};opacity:0;pointer-events:none`;
  els.dl.appendChild(cursor);
  dl = {lanes, x, W, cursor, note: els.dl.querySelector('.dl-cursor-note'),
    lanesEl: [...els.dl.querySelectorAll('.dl-lane')]};
  for (const [k, L] of lanes.entries()) {
    const el = dl.lanesEl[k];
    L.el = {stamps: [...el.querySelectorAll('.dl-stamp')], lane: el, days: el.querySelector('.dl-days'), times: el.querySelector('.dl-times'), push: el.querySelector('.dl-push'), mark: el.querySelector('.dl-mark'), ticks: [...el.querySelectorAll('.dl-ticks line')]};
  }
}

function renderDeadline(t) {
  const {x} = dl;
  const day = sweepDay(t);
  let lastC = null;
  for (const L of dl.lanes) {
    const vis = arrive(seg(t, tAtSweep(L.pub) - 0.3, tAtSweep(L.pub) + 0.3));
    const laneOp = L.pub <= SW0 ? arrive(seg(t, K.dlA - 0.3, K.dlA + 0.3)) : vis;
    L.el.lane.style.opacity = Math.max(0.0, laneOp).toFixed(3);
    let pos = x(L.orig), daysAdded = 0, times = 0;
    L.cs.forEach((c, k) => {
      const since = t - c.t;
      if (since >= 0) {
        const s = spring(since, {stiffness: 210, damping: 19});
        pos += (x(c.nu) - x(c.old)) * s;
        daysAdded += c.delta_days * ease.outCubic(seg(since, 0, 0.5));
        times++;
        L.el.ticks[k].setAttribute('opacity', (0.7 * seg(since, 0.1, 0.4)).toFixed(2));
        if (!lastC || c.t > lastC.t) lastC = {...c, lane: L};
      } else L.el.ticks[k].setAttribute('opacity', '0');
    });
    if (ATLAS) {
      // a "REVISED" rubber stamp lands on the timeline with each corrigendum; earlier ones stay as faint ghosts
      let latest = -1;
      L.cs.forEach((c, k) => {
        if (t >= c.t) latest = k;
      });
      L.cs.forEach((c, k) => {
        const g = L.el.stamps[k];
        const since = t - c.t;
        if (since < 0) {
          g.style.opacity = '0';
          return;
        }
        const land = ease.outCubic(seg(since, 0, 0.16));
        const sc = 1 + 0.75 * (1 - land);
        const op = k === latest ? 0.92 * seg(since, 0, 0.08) : 0.16;
        g.style.opacity = op.toFixed(3);
        g.setAttribute('transform', `translate(${g.dataset.x},30) rotate(${g.dataset.r}) scale(${sc.toFixed(3)})`);
      });
    }
    L.el.mark.setAttribute('transform', `translate(${pos.toFixed(1)},0)`);
    L.el.push.setAttribute('width', Math.max(0, pos - x(L.orig)).toFixed(1));
    L.el.days.textContent = `+${inGroup(Math.round(daysAdded))}`;
    L.el.times.textContent = `${times} time${times === 1 ? '' : 's'}`;
  }
  const curOp = seg(t, K.dlA + 0.2, K.dlA + 0.6) * (1 - seg(t, K.dlB - 0.2, K.dlB + 0.3));
  dl.cursor.style.opacity = (0.55 * curOp).toFixed(3);
  dl.cursor.style.transform = `translate3d(${x(day).toFixed(1)}px,0,0)`;
  let note = '';
  if (t > K.dlB - 0.1) {
    const total = dl.lanes.reduce((s, L) => s + L.cs.length, 0);
    note = `<b>${total} extensions</b> across the two tenders. Both are still open for bids.`;
  } else if (lastC) {
    const n = lastC.corr_no;
    note = `<b>Corrigendum ${ROMAN[n] || n}</b>, ${fmtDate(lastC.published_at)}: ${fmtDate(lastC.old_due)} → ${fmtDate(lastC.new_due)}`;
  } else note = `Bids first due ${fmtDate(dl.lanes[0].T.original)}`;
  if (dl.note.innerHTML !== note) dl.note.innerHTML = note;
  els.secDl.style.opacity = arrive(seg(t, K.dlA - 0.4, K.dlA + 0.2)).toFixed(3);
}

// ------------------------------------------------------------------ rising cost (odometer + one ₹ scale)
let odo = null;
const LAYOUT = ['d3', ',', 'd2', 'd1', 'd0', '.', 'f1', 'f2'];
const PLACE = {d3: 1000, d2: 100, d1: 10, d0: 1, f1: 0.1, f2: 0.01};
function buildCost() {
  const steps = D.cost.steps;
  const max = 2500;
  els.odo.innerHTML = `<span class="rs">₹</span><span class="digits"></span><span class="unit">crore</span>`;
  const digits = els.odo.querySelector('.digits');
  const strip = [...Array(30).keys()].map((n) => `<span>${n % 10}</span>`).join('');
  digits.innerHTML = LAYOUT.map((k) => (k.length === 1 ? `<span class="sep">${k}</span>` : `<span class="col" data-k="${k}"><span class="strip">${strip}</span></span>`)).join('');
  odo = {cols: [...digits.querySelectorAll('.col')].map((c) => ({k: c.dataset.k, strip: c.firstChild})), cap: null};
  const cap = document.createElement('p');
  cap.className = 'odo-cap';
  els.odo.after(cap);
  odo.cap = cap;
  els.bars.innerHTML = steps.map((s, k) => {
    const pct = (s.amount_cr / max) * 100;
    let note = '';
    let over = '';
    if (s.vs && s.vs.comparable) {
      const prev = steps.find((x) => x.key === s.vs.against);
      over = `<i class="over" style="left:${(prev.amount_cr / max) * 100}%;width:${((s.amount_cr - prev.amount_cr) / max) * 100}%"></i>`;
      note = `<span class="tag tag-same">+₹${inGroup(s.vs.delta_cr, 2)} crore (+${s.vs.pct}%) · same basis</span>NHAI's list says HAM; the approval is for BOT (toll), so the gap may reflect that change.`;
    } else if (s.vs) {
      note = `<span class="tag tag-diff">Different basis</span>Not comparable with the approved figure, so not a cut.`;
    } else note = `Undated in NHAI's Data Lake.`;
    const when = s.date ? `${fmtDate(s.date)} · ` : '';
    const src = s.key === 'tender' ? 'CPPP' : s.source;
    return `<div class="cb" data-k="${k}">
      <div class="cb-top"><span class="l">${s.label} <span class="src">${when}${src}</span></span><span class="v">₹${inGroup(s.amount_cr, 2)} cr</span></div>
      <div class="cb-bar"><i class="base" style="width:${s.vs && s.vs.comparable ? (steps.find((x) => x.key === s.vs.against).amount_cr / max) * 100 : pct}%"></i>${over}</div>
      <p class="cb-note">${note}</p>
    </div>`;
  }).join('') + `<p class="src">One ₹ scale, NHAI's figure first. “Same basis” only where the backend's comparison says so.</p>`;
  odo.rows = [...els.bars.querySelectorAll('.cb')].map((el) => ({el, base: el.querySelector('.base'), over: el.querySelector('.over')}));
  if (ATLAS) buildLedger(steps);
}

// Field Atlas: the same lineage typeset as a ledger, row by row
let ledger = null;
function buildLedger(steps) {
  const rows = [];
  for (const s of steps) {
    const when = s.date ? fmtDate(s.date) : 'undated';
    const src = s.key === 'tender' ? 'CPPP' : s.source;
    rows.push({cls: '', what: s.label, sub: `${when} · ${src}`, amt: inGroup(s.amount_cr, 2)});
    if (s.vs && s.vs.comparable) rows.push({cls: 'sub rise', what: `Rise on the same basis (total capital cost), +${s.vs.pct}%`, amt: `+${inGroup(s.vs.delta_cr, 2)}`});
    else if (s.vs) rows.push({cls: 'sub diff', what: 'Different basis: not compared, so not a cut', amt: ''});
  }
  const html = `<div class="ledger-head"><span>Figure · date · source</span><span>₹ crore</span></div>` +
    rows.map((r) => `<div class="ledger-row ${r.cls}"><span class="what">${r.what}${r.sub ? `<small>${r.sub}</small>` : ''}</span><span class="amt">${r.amt}</span><i class="rule"></i></div>`).join('') +
    `<p class="ledger-note">NHAI's list says HAM; the approval is for BOT (toll), so the rise may reflect that change. “Same basis” only where the backend's comparison says so.</p>`;
  const el = document.createElement('div');
  el.className = 'ledger';
  el.innerHTML = html;
  els.secCost.appendChild(el);
  // when each row is set: a figure, then its comparison line just after
  const at = [K.c1, K.c2, K.c3];
  let si = -1;
  const times = rows.map((r) => (r.cls.includes('sub') ? at[si] + 0.75 : at[++si]));
  ledger = {el, rows: [...el.querySelectorAll('.ledger-row')], times, head: el.querySelector('.ledger-head'), note: el.querySelector('.ledger-note')};
}

function renderLedger(t) {
  ledger.head.style.opacity = seg(t, K.costA - 0.3, K.costA + 0.2).toFixed(3);
  ledger.rows.forEach((row, i) => {
    const t0 = ledger.times[i];
    const type = seg(t, t0, t0 + 0.55); // the line is set left to right
    const what = row.querySelector('.what'), amt = row.querySelector('.amt'), rule = row.querySelector('.rule');
    what.style.clipPath = `inset(0 ${((1 - type) * 100).toFixed(1)}% 0 0)`;
    const a = seg(t, t0 + 0.35, t0 + 0.7);
    amt.style.clipPath = `inset(0 0 0 ${((1 - a) * 100).toFixed(1)}%)`;
    rule.style.transform = `scaleX(${ease.outCubic(seg(t, t0 + 0.1, t0 + 0.8)).toFixed(4)})`;
  });
  ledger.note.style.opacity = seg(t, K.c3 + 1.0, K.c3 + 1.5).toFixed(3);
}


const digitOf = (v, k) => Math.floor(Math.round(v * 100) / Math.round(PLACE[k] * 100)) % 10;
// each column rolls from its old digit to its new one, left to right, like a station board settling
function setOdo(a, b, t0, t) {
  odo.cols.forEach((c, i) => {
    const da = digitOf(a, c.k), db = digitOf(b, c.k);
    const up = b >= a;
    const delta = up ? (db - da + 10) % 10 : -((da - db + 10) % 10);
    const e = ease.outQuart(seg(t, t0 + i * 0.07, t0 + i * 0.07 + 0.75));
    const pos = 10 + da + delta * e;
    c.strip.style.transform = `translate3d(0, ${(-pos).toFixed(3)}em, 0)`;
  });
}

function renderCost(t) {
  if (ATLAS) renderLedger(t);
  const steps = D.cost.steps;
  const at = [K.c1, K.c2, K.c3];
  let k = -1;
  at.forEach((a, i) => {
    if (t >= a) k = i;
  });
  if (k < 0) setOdo(0, 0, 0, t);
  else setOdo(k === 0 ? 0 : steps[k - 1].amount_cr, steps[k].amount_cr, at[k], t);
  const s = steps[Math.max(0, k)];
  const capText = k < 0 ? '' : s.key === 'nhai' ? `NHAI's figure · undated in its Data Lake` : s.key === 'sanctioned' ? `Approved by the Cabinet, ${fmtDate(s.date)} · PIB` : `Tender value for the civil works, ${fmtDate(s.date)} · CPPP`;
  if (odo.cap.textContent !== capText) odo.cap.textContent = capText;
  odo.rows.forEach((r, i) => {
    const a = arrive(seg(t, at[i] - 0.1, at[i] + 0.4));
    r.el.style.opacity = (0.0 + a).toFixed(3);
    r.el.style.transform = `translate3d(0, ${((1 - a) * 10).toFixed(1)}px, 0)`;
    const g = ease.outExpo(seg(t, at[i], at[i] + 1.0));
    r.base.style.transform = `scaleX(${g.toFixed(4)})`;
    if (r.over) {
      const go = ease.outCubic(seg(t, at[i] + 0.35, at[i] + 1.1));
      r.over.style.transformOrigin = '0 0';
      r.over.style.transform = `scaleX(${go.toFixed(4)})`;
    }
  });
  els.secCost.style.opacity = arrive(seg(t, K.costA - 0.5, K.costA + 0.1)).toFixed(3);
}

// ------------------------------------------------------------------ milestone road
let road = null;
function buildRoad() {
  const steps = D.milestones.steps;
  const reached = steps.findIndex((s) => s.key === D.milestones.reached);
  const next = steps.findIndex((s) => s.key === D.milestones.next);
  const tl = Object.fromEntries((D.timeline || []).map((e) => [e.key, e]));
  const works = D.tenders.find((x) => x.kind === 'civil_works');
  const rows = steps.map((s, i) => {
    let st = s.state === 'done' ? 'Done' : s.state === 'unknown' ? 'Not known' : 'Not yet';
    if (s.key === 'sanction' && tl.cabinet) st = `${fmtDate(tl.cabinet.date)} · Cabinet`;
    if (s.key === 'tenders' && s.date) st = `${fmtDate(s.date)} · civil works`;
    if (i === next) st = `Next · bids due ${fmtDate(works.current)}`;
    return `<li class="${s.state}${i === reached ? ' here' : ''}${i === next ? ' next' : ''}" data-i="${i}"><span class="lb">${s.label}</span><span class="st">${st}</span></li>`;
  }).join('');
  els.road.innerHTML = `<svg class="rd-svg" aria-hidden="true"></svg><div class="rd-stone"><svg class="stone" viewBox="0 0 56 70"><path class="body" d="M3 68V24C3 11 14 2 28 2s25 9 25 22v44Z"/><path class="cap" d="M3.8 25C3.8 12 14.5 2.8 28 2.8S52.2 12 52.2 25Z"/><path class="capline" d="M3 25h50"/><text x="28" y="19" text-anchor="middle" font-size="12">NH</text><text x="28" y="53" text-anchor="middle" font-size="19">563</text></svg></div><ol class="rd-list">${rows}</ol><p class="src">NHAI Data Lake steps; land and clearances are not published for this project.</p>`;
  const H = steps.length * 31;
  const yOf = (i) => i * 31 + 15.5;
  const svg = els.road.querySelector('.rd-svg');
  svg.setAttribute('viewBox', `0 0 40 ${H}`);
  svg.style.height = H + 'px';
  svg.innerHTML = `
    <rect x="10" y="0" width="16" height="${H}" rx="3" fill="${G('#24251f')}"/>
    <line class="rd-solid" x1="18" x2="18" y1="0" y2="${yOf(reached)}" stroke="${C.ink2}" stroke-width="2.4"/>
    <line x1="18" x2="18" y1="${yOf(reached)}" y2="${H}" stroke="${G('#6b6a62')}" stroke-width="1.6" stroke-dasharray="4 4"/>
    ${steps.map((s, i) => `<circle class="rd-dot" data-i="${i}" cx="18" cy="${yOf(i)}" r="${s.state === 'done' ? 4.5 : 4}" fill="${s.state === 'done' ? C.ink : G('#151613')}" stroke="${s.state === 'done' ? C.ink : s.state === 'unknown' ? G('#8f8b80') : G('#55544d')}" stroke-width="1.6" ${s.state === 'unknown' ? 'stroke-dasharray="2 2"' : ''}/>`).join('')}
    <line x1="30" x2="44" y1="${yOf(reached)}" y2="${yOf(reached)}" stroke="${C.cap}" stroke-width="2"/>`;
  road = {reached, next, yOf, stone: els.road.querySelector('.rd-stone'), items: [...els.road.querySelectorAll('.rd-list li')], solid: svg.querySelector('.rd-solid'), dots: [...svg.querySelectorAll('.rd-dot')]};
}

function renderRoad(t) {
  const u = ease.inOutCubic(seg(t, K.roadA + 0.3, K.roadB - 0.6));
  const pos = u * road.reached;
  const y = road.yOf(pos) - 26;
  road.stone.style.transform = `translate3d(0, ${y.toFixed(1)}px, 0)`;
  road.solid.setAttribute('y2', road.yOf(pos).toFixed(1));
  road.items.forEach((li, i) => {
    const lit = i <= pos + 0.02 ? 1 : 0;
    const isNext = i === road.next;
    let op = i <= road.reached ? 0.45 + 0.55 * lit : 0.55;
    if (isNext) op = 0.55 + 0.45 * arrive(seg(t, K.roadB - 0.6, K.roadB)) * (0.75 + 0.25 * Math.sin((t - K.roadB) * 5));
    li.style.opacity = op.toFixed(3);
  });
  els.secRoad.style.opacity = arrive(seg(t, K.roadA - 0.5, K.roadA + 0.1)).toFixed(3);
}

// ------------------------------------------------------------------ progress fill (package being built)
let pg = null;
function buildProgress() {
  const Q = D.progress_example;
  const d0 = dayNum(Q.loa), d1 = TODAY;
  const W = 404;
  const x = (d) => 8 + ((d - d0) / (d1 - d0)) * (W - 16);
  const pts = [
    [Q.loa, 'Contract signed', 'start', 0],
    [Q.appointed, 'Work started', 'middle', 1],
    [Q.scheduled, 'Due (NHAI)', 'end', 0],
    ['2026-11-30', 'Today', 'end', 0],
  ];
  els.pg.innerHTML = `
    <div class="pg-row"><span class="pg-big num"><span class="pg-n">0.0</span><small>%</small></span><span class="src">NHAI physical progress<br>${fmtDate(Q.source.as_of)} · financial ${Q.financial}%</span></div>
    <div class="pg-bar"><i></i></div>
    <p class="pg-cap">The line on the map fills to the same share. It shows how much work is done, not which kilometres are finished.</p>
    <div class="pg-dates"><svg viewBox="0 0 ${W} 96" preserveAspectRatio="none">
      <line x1="${x(d0)}" x2="${x(dayNum(Q.scheduled))}" y1="44" y2="44" stroke="${C.ink2}" stroke-width="3"/>
      <rect class="pg-gap" x="${x(dayNum(Q.scheduled))}" y="40" height="8" width="0" fill="${C.late}" rx="1"/>
      ${pts.map(([d, l, a, row]) => {
        const X = x(dayNum(d));
        const y1 = row ? 70 : 14, y2 = row ? 84 : 28;
        return `<circle cx="${X}" cy="44" r="${l === 'Today' ? 5 : 4.5}" fill="${l === 'Today' ? C.cap : l.startsWith('Due') ? C.late : C.ink}" stroke="${G('#151613')}" stroke-width="2"/>
        <text class="svg-label-strong" x="${X}" y="${y1}" text-anchor="${a}">${l}</text>
        <text class="svg-label" x="${X}" y="${y2}" text-anchor="${a}">${fmtDate(d)}</text>`;
      }).join('')}
      <text class="pg-gaplabel" x="${(x(dayNum(Q.scheduled)) + x(d1)) / 2}" y="76" text-anchor="middle" fill="${C.late}" style="font-size:12.5px;font-weight:700">late by <tspan class="pg-days">0</tspan> days</text>
    </svg></div>
    <dl class="pg-facts"><dt>Cost</dt><dd>₹${inGroup(Q.cost_cr, 2)} crore (NHAI's total capital cost)</dd><dt>Length</dt><dd>${Q.length_km} km · ${Q.mode}</dd><dt>NHAI status</dt><dd>“${Q.status_raw}”</dd></dl>
    <p class="src" style="margin-top:10px">Source: NHAI Data Lake, ${fmtDate(Q.source.as_of)}</p>`;
  pg = {n: els.pg.querySelector('.pg-n'), bar: els.pg.querySelector('.pg-bar i'), gap: els.pg.querySelector('.pg-gap'), days: els.pg.querySelector('.pg-days'),
    gapW: x(d1) - x(dayNum(Q.scheduled))};
}

function renderProgress(t, fill) {
  const Q = D.progress_example;
  pg.n.textContent = (Q.progress * fill).toFixed(1);
  pg.bar.style.transform = `scaleX(${((Q.progress / 100) * fill).toFixed(4)})`;
  const g = ease.outCubic(seg(t, K.fillB - 0.6, K.fillB + 1.2));
  pg.gap.setAttribute('width', (pg.gapW * g).toFixed(1));
  pg.days.textContent = inGroup(Math.round(Q.late_days * g));
}
