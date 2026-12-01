#!/usr/bin/env node
// Performance harness for the living map (docs/redesign/perf.md). Loads the home page and one project page at phone
// size (390x844) in headless Chromium with CPU throttling (4x and 6x, CDP) and a Fast-4G network, per device tier,
// and reports:
//   - JS: bytes transferred and gzip size of every script the page loads (the static server sends them unzipped)
//   - search usable: time from navigation start until the search box is hydrated (React has attached its handlers),
//     and until typing shows the first suggestion (that includes the search index download)
//   - long tasks (> 50 ms): count and total blocking time until the page settles
//   - fps during the opening (home) and the time-machine replay (home)
//   - idle main thread after motion ends: CDP TaskDuration over a 5 s window, as a share of wall time, and frames
//     drawn in that window (animate-then-idle: both should be ~0)
//   - terrain requests: the low and mid tiers must never ask for a DEM tile
//
// Run (from app/, with an export served):
//   node scripts/serve.mjs out 4173 &
//   node scripts/perf-check.mjs                      # BASE_URL=http://127.0.0.1:4173 EXPORT_DIR=out
// Environment: PLAYWRIGHT (playwright package dir or module name, default: playwright, resolved from app/; it is not a
//   project dependency, so install it anywhere and point PLAYWRIGHT at it),
//   CHROME_PATH (default ~/.cache/ms-playwright/chromium-1254/chrome-linux64/chrome), BASE_URL, EXPORT_DIR,
//   PROJECT_ID (default: the first /p/ page in the export), RATES (default 4,6), TIERS (default low,mid,high),
//   OUT (JSON report; default perf-out/perf.json), METRO_CITY (wave 2: also a metro city page, e.g. bengaluru, with its
//   illustrative trains: fps and main thread while they run, then idle once they pause), SKIP_HOME=1 (only the metro
//   city page),
//   PAGES (more pages, wave 2: "path|ready selector|scroll-to selector"
//   comma-separated, e.g. "/builders/|[data-slot=race-play]|.br,/state/telangana/|.map-wrap|": each at the mid tier, its
//   hydration = the ready element owned by React; the scroll target is brought into view so its motion plays first), WebGL runs in SwiftShader (software): fps numbers are a floor,
//   far below a phone GPU; CPU throttling slows only the page's main thread, not SwiftShader.
// Exit code 1 when a budget fails.
import {createRequire} from 'node:module';
import {existsSync, mkdirSync, readdirSync, writeFileSync} from 'node:fs';
import {dirname, join, resolve} from 'node:path';
import {fileURLToPath} from 'node:url';
import {homedir} from 'node:os';
import {gzipSync} from 'node:zlib';

const APP = resolve(dirname(fileURLToPath(import.meta.url)), '..');
const env = process.env;
const require = createRequire(import.meta.url);
const PW = env.PLAYWRIGHT ?? 'playwright';
let chromium;
try {
  ({chromium} = require(PW));
} catch (e) {
  console.error(`Cannot load playwright from "${PW}" (${e.message.split('\n')[0]}).\nSet PLAYWRIGHT=/path/to/node_modules/playwright`);
  process.exit(2);
}
const CHROME = env.CHROME_PATH ?? join(homedir(), '.cache/ms-playwright/chromium-1254/chrome-linux64/chrome');
const BASE = (env.BASE_URL ?? 'http://127.0.0.1:4173').replace(/\/$/, '');
const EXPORT = resolve(env.EXPORT_DIR ?? join(APP, 'out'));
const RATES = (env.RATES ?? '4,6').split(',').map(Number);
const TIERS = (env.TIERS ?? 'low,mid,high').split(',').filter(Boolean);
const OUT = resolve(env.OUT ?? join(APP, 'perf-out', 'perf.json'));
const PROJECT = env.PROJECT_ID ?? (existsSync(join(EXPORT, 'p')) ? readdirSync(join(EXPORT, 'p')).sort()[0] : null);
const METRO_CITY = env.METRO_CITY ?? null;
// Fast 4G (Chrome DevTools' preset): 9 Mbps down, 1.5 Mbps up, 150 ms round trip
const NET = {offline: false, latency: 150, downloadThroughput: (9e6 / 8) | 0, uploadThroughput: (1.5e6 / 8) | 0};
const TERRAIN_RE = /elevation-tiles-prod|terrarium|india-dem/;
const BUDGET = {searchMs: 3000, idleShare: 0.02, idleFrames: 2};

const browser = await chromium.launch({
  executablePath: CHROME,
  args: ['--use-angle=swiftshader', '--enable-unsafe-swiftshader', '--ignore-gpu-blocklist', '--enable-webgl'],
});

// in the page from the first script on: long tasks and a frame counter
const INIT = () => {
  window.__perf = {long: [], frames: [], t0: performance.timeOrigin};
  try {
    new PerformanceObserver((l) => {
      for (const e of l.getEntries()) window.__perf.long.push([e.startTime, e.duration]);
    }).observe({type: 'longtask', buffered: true});
  } catch {}
  // count frames the page draws (rAF callbacks: only while something on the page asks for a frame)
  // (every callback of one frame gets the same timestamp: count each frame once)
  const orig = window.requestAnimationFrame.bind(window);
  let lastTs = -1;
  window.requestAnimationFrame = (cb) =>
    orig((ts) => {
      if (ts !== lastTs) {
        lastTs = ts;
        window.__perf.frames.push(ts);
      }
      cb(ts);
    });
};

const fpsIn = (frames, a, b) => {
  const f = frames.filter((t) => t >= a && t <= b);
  if (f.length < 2) return 0;
  return Math.round(((f.length - 1) / ((f[f.length - 1] - f[0]) / 1000)) * 10) / 10;
};

async function run({path, rate, tier, home, metro = false, ready = null, scrollTo = null}) {
  const ctx = await browser.newContext({viewport: {width: 390, height: 844}, deviceScaleFactor: 2, isMobile: true, hasTouch: true, colorScheme: 'dark'});
  // accept the consent banner up front (no analytics id is reached from here; it only keeps the banner off the map)
  await ctx.addInitScript(() => {
    try {
      localStorage.setItem('kch-consent', 'denied');
    } catch {}
  });
  await ctx.addInitScript(INIT);
  const page = await ctx.newPage();
  const cdp = await ctx.newCDPSession(page);
  await cdp.send('Network.enable');
  await cdp.send('Network.emulateNetworkConditions', NET);
  await cdp.send('Emulation.setCPUThrottlingRate', {rate});
  await cdp.send('Performance.enable');
  const js = [];
  const terrain = [];
  let lastResponse = Date.now();
  page.on('response', async (r) => {
    lastResponse = Date.now();
    const u = r.url();
    if (TERRAIN_RE.test(u)) terrain.push(u);
    const type = r.request().resourceType();
    if (type === 'script' || /\.m?js(\?|$)/.test(u)) {
      try {
        const b = await r.body();
        // one entry per file (the map worker imports the shared MapLibre module the page already has)
        if (!js.some((x) => x.u === u)) js.push({u, bytes: b.length, gz: gzipSync(b).length});
      } catch {}
    }
  });
  const url = BASE + path + (path.includes('?') ? '&' : '?') + 'tier=' + tier;
  const t0 = Date.now();
  await page.goto(url, {waitUntil: 'commit', timeout: 120000});
  // search usable (home): the input exists and React has attached its props. Project page (no search box): the
  // page is hydrated when its map component has mounted (.map-wrap renders only on the client)
  let searchMs = null, suggestMs = null;
  try {
    await page.waitForFunction(([isHome, sel]) => {
      if (sel) {
        const el = document.querySelector(sel);
        return !!el && Object.keys(el).some((k) => k.startsWith('__react'));
      }
      if (!isHome) return !!document.querySelector('.map-wrap');
      const el = document.querySelector('.search input');
      return !!el && Object.keys(el).some((k) => k.startsWith('__reactProps'));
    }, [home, ready], {timeout: 60000, polling: 50});
    searchMs = await page.evaluate(() => Math.round(performance.now()));
    if (home) {
      await page.fill('.search input', 'karim');
      await page.waitForSelector('.suggest li', {timeout: 60000});
      suggestMs = await page.evaluate(() => Math.round(performance.now()));
      await page.fill('.search input', '');
      await page.keyboard.press('Escape');
    }
  } catch (e) {
    searchMs ??= -1;
  }
  // the opening (home): from first map frame until the intro is over
  let openingFps = null, replayFps = null;
  // a wave-2 page: bring its motion (the race, a chart) into view and let it play out before the idle window
  if (scrollTo) {
    await page.evaluate((sel) => document.querySelector(sel)?.scrollIntoView({block: 'center'}), scrollTo);
    await page.waitForTimeout(14000);
  }
  if (!ready || ready.includes('map-wrap')) await page.waitForSelector('.map-wrap canvas', {timeout: 90000}).catch(() => {});
  const mapAt = await page.evaluate(() => performance.now());
  await page.waitForTimeout(home ? (tier === 'high' ? 9000 : 6000) : 4000);
  const afterOpening = await page.evaluate(() => performance.now());
  if (home) openingFps = await page.evaluate(([a, b]) => {
    const f = window.__perf.frames.filter((t) => t >= a && t <= b);
    return f.length < 2 ? 0 : Math.round(((f.length - 1) / ((f[f.length - 1] - f[0]) / 1000)) * 10) / 10;
  }, [mapAt, afterOpening]);
  // the replay: Play, 5 s of film
  if (home && (await page.$('.tm-play'))) {
    const a = await page.evaluate(() => performance.now());
    await page.click('.tm-play');
    await page.waitForTimeout(5000);
    const b = await page.evaluate(() => performance.now());
    replayFps = await page.evaluate(([x, y]) => {
      const f = window.__perf.frames.filter((t) => t >= x && t <= y);
      return f.length < 2 ? 0 : Math.round(((f.length - 1) / ((f[f.length - 1] - f[0]) / 1000)) * 10) / 10;
    }, [a, b]);
    // let it finish (or stop it), then leave the replay so the map is at rest
    if (await page.$('.tm[data-playing]')) await page.click('.tm-play');
    if (await page.$('.tm-exit')) await page.click('.tm-exit');
  }
  // a metro city page (wave 2): 5 s while the illustrative trains run, then wait for them to pause on their own (no
  // input: they stop after an idle period) before the idle window below
  let trainsFps = null, trainsShare = null, trainsPausedS = null;
  if (metro) {
    await page.waitForTimeout(3000);
    const running = await page.waitForSelector('.w2t-trains-btn[aria-pressed="true"]', {timeout: 20000}).then(() => true, () => false);
    if (running) {
      const a = await page.evaluate(() => performance.now());
      const q0 = Object.fromEntries((await cdp.send('Performance.getMetrics')).metrics.map((m) => [m.name, m.value]));
      const w = Date.now();
      await page.waitForTimeout(5000);
      const q1 = Object.fromEntries((await cdp.send('Performance.getMetrics')).metrics.map((m) => [m.name, m.value]));
      const b = await page.evaluate(() => performance.now());
      trainsShare = Math.round(((q1.TaskDuration - q0.TaskDuration) / ((Date.now() - w) / 1000)) * 1000) / 1000;
      trainsFps = await page.evaluate(([x, y]) => {
        const f = window.__perf.frames.filter((t) => t >= x && t <= y);
        return f.length < 2 ? 0 : Math.round(((f.length - 1) / ((f[f.length - 1] - f[0]) / 1000)) * 10) / 10;
      }, [a, b]);
      const p0 = Date.now();
      await page.waitForSelector('.w2t-trains-btn[aria-pressed="false"]', {timeout: 60000}).catch(() => {});
      trainsPausedS = Math.round((Date.now() - p0) / 100) / 10 + 5;
    }
  }
  // idle: wait for the network to go quiet (terrain tiles on a throttled line) and everything to settle, then 5 s with
  // nothing happening
  await page.waitForTimeout(3000);
  for (let i = 0; i < 60 && Date.now() - lastResponse < 2500; i++) await page.waitForTimeout(500);
  const m0 = Object.fromEntries((await cdp.send('Performance.getMetrics')).metrics.map((m) => [m.name, m.value]));
  const f0 = await page.evaluate(() => window.__perf.frames.length);
  const w0 = Date.now();
  await page.waitForTimeout(5000);
  const m1 = Object.fromEntries((await cdp.send('Performance.getMetrics')).metrics.map((m) => [m.name, m.value]));
  const f1 = await page.evaluate(() => window.__perf.frames.length);
  const wall = (Date.now() - w0) / 1000;
  const idleShare = Math.round(((m1.TaskDuration - m0.TaskDuration) / wall) * 1000) / 1000;
  const idleFrames = f1 - f0;
  const long = await page.evaluate(() => window.__perf.long);
  const tbt = Math.round(long.reduce((s, [, d]) => s + Math.max(0, d - 50), 0));
  // blocking time while the page loads (until the search box is usable / the page is hydrated)
  const tbtLoad = Math.round(long.filter(([st]) => searchMs > 0 && st < searchMs).reduce((s, [, d]) => s + Math.max(0, d - 50), 0));
  await ctx.close();
  const sum = (k) => js.reduce((s, x) => s + x[k], 0);
  return {
    page: home ? 'home' : metro ? 'metro' : ready ? path : 'project',
    path,
    tier,
    rate,
    js: {
      files: js.length,
      kb: Math.round(sum('bytes') / 1024),
      gzKb: Math.round(sum('gz') / 1024),
      // the map engine (MapLibre, self-hosted in /vendor) loads after the page is up; the rest is the page's own JS
      mapGzKb: Math.round(js.filter((x) => /\/vendor\//.test(x.u)).reduce((s, x) => s + x.gz, 0) / 1024),
      list: js.map((x) => [x.u.replace(BASE, ''), Math.round(x.gz / 1024)]),
    },
    searchMs,
    suggestMs,
    longTasks: long.length,
    tbtMs: tbt,
    tbtLoadMs: tbtLoad,
    openingFps,
    replayFps,
    trainsFps,
    trainsShare,
    trainsPausedS,
    idleShare,
    idleFrames,
    terrainRequests: terrain.length,
    wallSeconds: Math.round((Date.now() - t0) / 1000),
  };
}

const results = [];
for (const rate of RATES) {
  for (const tier of env.SKIP_HOME ? [] : TIERS) {
    const r = await run({path: '/', rate, tier, home: true});
    results.push(r);
    console.log(JSON.stringify(r));
  }
  if (METRO_CITY)
    for (const tier of TIERS) {
      const r = await run({path: `/metro/${METRO_CITY}/`, rate, tier, home: false, metro: true});
      results.push(r);
      console.log(JSON.stringify(r));
    }
  if (PROJECT && !env.SKIP_HOME) {
    const r = await run({path: `/p/${PROJECT}/`, rate, tier: 'mid', home: false});
    results.push(r);
    console.log(JSON.stringify(r));
  }
  for (const spec of (env.PAGES ?? '').split(',').filter(Boolean)) {
    const [path, ready, scrollTo] = spec.split('|');
    const r = await run({path, rate, tier: 'mid', home: false, ready: ready || '.map-wrap', scrollTo: scrollTo || null});
    results.push(r);
    console.log(JSON.stringify(r));
  }
}
await browser.close();

// budgets
const fails = [];
for (const r of results) {
  if (r.page === 'home' && r.rate === 4 && !(r.searchMs > 0 && r.searchMs < BUDGET.searchMs)) fails.push(`${r.page} ${r.tier} 4x: search usable at ${r.searchMs} ms (budget ${BUDGET.searchMs})`);
  if (r.idleShare > BUDGET.idleShare) fails.push(`${r.page} ${r.tier} ${r.rate}x: main thread ${Math.round(r.idleShare * 100)}% busy while idle`);
  if (r.idleFrames > BUDGET.idleFrames) fails.push(`${r.page} ${r.tier} ${r.rate}x: ${r.idleFrames} frames drawn while idle`);
  if ((r.tier === 'low' || r.tier === 'mid') && r.terrainRequests) fails.push(`${r.page} ${r.tier} ${r.rate}x: ${r.terrainRequests} terrain requests`);
}
mkdirSync(dirname(OUT), {recursive: true});
writeFileSync(OUT, JSON.stringify({base: BASE, project: PROJECT, network: NET, budget: BUDGET, results, fails}, null, 2));
const row = (r) => `| ${r.page} | ${r.tier} | ${r.rate}x | ${r.js.gzKb - r.js.mapGzKb} + ${r.js.mapGzKb} KB (${r.js.files}) | ${r.searchMs} | ${r.suggestMs ?? '-'} | ${r.longTasks} / ${r.tbtLoadMs} / ${r.tbtMs} | ${r.openingFps ?? '-'} | ${r.replayFps ?? '-'} | ${(r.idleShare * 100).toFixed(1)}% / ${r.idleFrames} | ${r.terrainRequests} |`;
console.log('\n| page | tier | CPU | JS gz: page + map engine (files) | search usable ms (project: hydrated) | first suggestion ms | long tasks / TBT to usable / TBT whole run (ms) | opening fps | replay fps | idle main thread / frames | terrain req |');
console.log('|---|---|---|---|---|---|---|---|---|---|---|');
for (const r of results) console.log(row(r));
for (const r of results.filter((x) => x.page === 'metro')) console.log(`metro ${r.tier} ${r.rate}x: trains ${r.trainsFps ?? '-'} fps, main thread ${r.trainsShare === null ? '-' : (r.trainsShare * 100).toFixed(1) + '%'} while running; paused on their own after ~${r.trainsPausedS ?? '-'} s; then idle ${(r.idleShare * 100).toFixed(1)}% / ${r.idleFrames} frames`);
console.log(fails.length ? '\nBUDGET FAILS:\n- ' + fails.join('\n- ') : '\nall budgets met');
process.exit(fails.length ? 1 : 0);
