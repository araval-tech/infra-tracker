// Engine: one persistent map, three scenes. A scene is a pure function of its own time `t` (seconds):
// camera, paint state and panel UI are all computed from t, so playback is smooth live and exactly
// repeatable when a recorder steps it frame by frame.
import {createMap, painter, stater, invalidateDrape, maplibregl} from './map.js';
import {ATLAS, THEME} from './theme.js';
import {Labels} from './labels.js';
import {clamp, lerp, seg, arrive, angLerp, fc, feature} from './util.js';
import {home} from './scenes/home.js';
import {corridor} from './scenes/corridor.js';
import {project} from './scenes/project.js';

const params = new URLSearchParams(location.search);
const RECORD = params.has('record');
const RM = params.has('rm') || matchMedia('(prefers-reduced-motion: reduce)').matches;
const app = document.getElementById('app');
if (RECORD) app.classList.add('recording');
if (RM) app.classList.add('rm');

const SCENES = {home, corridor, project};

async function getJSON(name) {
  const r = await fetch(`data/${name}.json`);
  if (!r.ok) throw new Error(`data/${name}.json: ${r.status}`);
  return r.json();
}

async function boot() {
  const [india, routes, fills, headline, dme, nh563, places] = await Promise.all(
    ['india', 'routes', 'fills', 'headline', 'dme', 'nh563', 'places'].map(getJSON),
  );
  const dmeFc = fc(dme.packages.filter((p) => p.geometry).map((p, k) => feature(p.geometry, {i: p.order, st: p.status, kind: p.kind})));
  const routesAll = fc([...routes.features, ...fills.features.map((f) => ({...f, properties: {...f.properties, base: f.properties.i, i: 100000 + f.properties.i * 2 + (f.properties.k === 'done' ? 0 : 1)}}))]);
  const data = {india, routes, fills, routesAll, headline, dme, dmeFc, nh563, places};
  if (ATLAS) data.contourUrl = await contourSource().catch((e) => (console.warn('contours unavailable:', e.message), null));

  const map = createMap('map', data, {dpr: params.get('dpr') ? +params.get('dpr') : undefined});
  window.__map = map;
  await new Promise((res) => map.on('load', res));

  const ctx = {
    map,
    data,
    RM,
    RECORD,
    app,
    paint: painter(map, () => (ctx.dirty = true)),
    dirty: false,
    touch: () => (ctx.dirty = true),
    routeState: stater(map, 'routes'),
    dmeState: stater(map, 'dme'),
    ringState: stater(map, 'rings'),
    labels: new Labels(map, document.getElementById('labels')),
    atlas: ATLAS,
    phone: () => innerWidth <= 720,
    W: () => innerWidth,
    H: () => innerHeight,
  };

  const st = {id: null, scene: null, t: 0, playing: false, from: null, last: performance.now()};
  const film = document.querySelector('.film-fill');
  const btnPlay = document.getElementById('btn-play');

  function currentCam() {
    const c = map.getCenter();
    return {center: [c.lng, c.lat], zoom: map.getZoom(), pitch: map.getPitch(), bearing: map.getBearing()};
  }

  function applyCamera(cam, t) {
    if (!cam) return;
    let c = cam;
    if (st.from && !RM) {
      // persistent map: the first moments of a scene blend from wherever the camera was
      const w = arrive(seg(t, 0, st.scene.blend ?? 1.6));
      if (w < 1) {
        const f = st.from;
        const arc = Math.sin(Math.PI * w) * Math.min(2.2, Math.abs(f.zoom - cam.zoom) * 0.35 + 0.6);
        c = {
          center: [lerp(f.center[0], cam.center[0], w), lerp(f.center[1], cam.center[1], w)],
          zoom: lerp(f.zoom, cam.zoom, w) - arc,
          pitch: lerp(f.pitch, cam.pitch, w),
          bearing: angLerp(f.bearing, cam.bearing, w),
          padding: cam.padding,
        };
      }
    }
    // Field Atlas is mostly flat: pitch ≤ 25, up to 45 only in the fly-through
    const pitch = ATLAS ? Math.min(c.pitch * (st.scene.atlasPitch?.[0] ?? 0.5), st.scene.atlasPitch?.[1] ?? 25) : c.pitch;
    map.jumpTo({center: c.center, zoom: c.zoom, pitch, bearing: c.bearing, padding: c.padding || {top: 0, bottom: 0, left: 0, right: 0}});
  }

  function render(force = false) {
    const s = st.scene;
    if (!s) return;
    const t = clamp(st.t, 0, s.duration);
    s.render(t, ctx);
    // the film owns the camera only while its time moves; once paused, the reader can pan freely
    if (force || t !== st.camT) {
      applyCamera(s.camera(t, ctx), t);
      st.camT = t;
      // redraw the whole drape for a moved camera at once (MapLibre would otherwise refresh one tile per frame)
      ctx.dirty = true;
    }
    s.labels?.(t, ctx);
    if (ctx.dirty) {
      invalidateDrape(map);
      ctx.dirty = false;
    }
    film.style.transform = `scaleX(${(t / s.duration).toFixed(4)})`;
  }

  function enter(id, {fromCurrent = false} = {}) {
    if (!SCENES[id]) id = 'home';
    if (st.scene) st.scene.leave(ctx);
    st.from = fromCurrent ? currentCam() : null;
    st.id = id;
    st.scene = SCENES[id];
    app.dataset.scene = id;
    document.querySelectorAll('.picker button').forEach((b) => b.setAttribute('aria-pressed', String(b.dataset.go === id)));
    st.scene.enter(ctx);
    st.t = RM ? st.scene.rmTime ?? st.scene.duration : 0;
    setPlaying(!RM && !RECORD);
    render(true);
    if (!RECORD) history.replaceState(null, '', `${location.pathname}${location.search}#${id}`);
  }

  function setPlaying(p) {
    st.playing = p;
    app.classList.toggle('paused', !p);
    btnPlay.setAttribute('aria-label', p ? 'Pause' : 'Play');
    st.last = performance.now();
  }

  // live clock
  function tick(now) {
    const dt = Math.min(0.1, (now - st.last) / 1000);
    st.last = now;
    if (st.playing && st.scene) {
      st.t += dt;
      if (st.t >= st.scene.duration) {
        st.t = st.scene.duration;
        setPlaying(false);
        st.scene.ended?.(ctx);
      }
    }
    if (st.scene) {
      st.scene.tick?.(dt, ctx, st); // interactive bits (the time machine after the film ends)
      render();
    }
    requestAnimationFrame(tick);
  }

  // controls
  for (const skin of document.querySelectorAll('.skin')) skin.addEventListener('click', () => {
    const q = new URLSearchParams(location.search);
    if (ATLAS) q.delete('theme');
    else q.set('theme', 'atlas');
    const qs = q.toString();
    location.href = `${location.pathname}${qs ? '?' + qs : ''}#${st.id}`;
  });
  document.querySelectorAll('.picker button').forEach((b) => b.addEventListener('click', () => enter(b.dataset.go, {fromCurrent: true})));
  btnPlay.addEventListener('click', () => {
    if (!st.playing && st.t >= st.scene.duration) st.t = 0;
    setPlaying(!st.playing);
  });
  document.getElementById('btn-replay').addEventListener('click', () => {
    st.t = 0;
    st.from = null;
    st.scene.enter(ctx);
    setPlaying(!RM);
    render(true);
  });
  // a hand on the map pauses the film and hands the camera over
  const canvas = map.getCanvasContainer();
  ['pointerdown', 'wheel'].forEach((ev) => canvas.addEventListener(ev, () => {
    if (st.playing && !RECORD) setPlaying(false);
    st.scene.handOver?.(ctx, st);
  }, {passive: true}));
  addEventListener('keydown', (e) => {
    if (e.target.closest('input, textarea, [role=slider]')) return;
    if (e.key === ' ') {
      e.preventDefault();
      btnPlay.click();
    }
  });
  addEventListener('resize', () => {
    st.scene?.resize?.(ctx);
    render(true);
  });

  ctx.engine = {st, render, setPlaying, enter};
  for (const s of Object.values(SCENES)) s.init?.(ctx);

  const first = (location.hash || '#home').slice(1);
  enter(first);
  app.classList.add('ready');
  if (!RECORD) requestAnimationFrame(tick);

  // recording hooks: step any scene to any time and wait until the frame is fully drawn
  window.__lm = {
    enter: (id) => enter(id),
    duration: () => st.scene.duration,
    seek: (t) => {
      st.t = t;
      render(true);
      return frameReady(map);
    },
  };
  window.__lmReady = true;
}

// Contour lines generated in a worker from the same terrarium DEM (maplibre-contour, BSD-3, jsDelivr).
async function contourSource() {
  if (!window.mlcontour) {
    await new Promise((res, rej) => {
      const sc = document.createElement('script');
      sc.src = 'https://cdn.jsdelivr.net/npm/maplibre-contour@0.2.0/dist/index.min.js';
      sc.onload = res;
      sc.onerror = () => rej(new Error('maplibre-contour did not load'));
      document.head.appendChild(sc);
    });
  }
  const dem = new window.mlcontour.DemSource({
    url: 'https://s3.amazonaws.com/elevation-tiles-prod/terrarium/{z}/{x}/{y}.png',
    encoding: 'terrarium',
    maxzoom: 11,
    worker: true,
  });
  dem.setupMaplibre(maplibregl);
  return dem.contourProtocolUrl({
    // metres per zoom: [minor, major]
    thresholds: {1: [1000, 3000], 3: [500, 2000], 5: [250, 1000], 7: [100, 500], 9: [50, 250], 11: [20, 100]},
    contourLayer: 'contours',
    elevationKey: 'ele',
    levelKey: 'level',
    extent: 4096,
    buffer: 1,
  });
}

function frameReady(map, timeout = 60000) {
  return new Promise((res) => {
    let done = false;
    const fin = () => {
      if (done) return;
      done = true;
      requestAnimationFrame(() => requestAnimationFrame(() => res(true)));
    };
    map.once('idle', fin);
    map.triggerRepaint();
    setTimeout(fin, timeout);
  });
}

boot().catch((e) => {
  console.error(e);
  document.querySelector('.loading span').textContent = 'Could not load the concept: ' + e.message;
});

export {maplibregl};
