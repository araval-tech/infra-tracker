#!/usr/bin/env node
// Deterministic recorder: steps a scene frame by frame (window.__lm.seek), waits until the map has drawn
// every tile, screenshots, then encodes with ffmpeg. Software WebGL (SwiftShader) is far too slow for a
// real-time capture, so the film is rendered, not filmed.
//
//   node tools/record.cjs --scene home --w 1440 --h 900 --fps 30 --out recordings/home-1440x900.mp4
//   node tools/record.cjs --scene home --stills 4.2,9.8 --out recordings/still-home   (PNG stills)
//   options: --port 8794  --dpr 1  --from 0 --to <dur>  --rm (reduced motion)  --theme atlas  --jpeg 90
const path = require('path');
const fs = require('fs');
const {execFileSync} = require('child_process');
// playwright is not a dependency of this repo: PLAYWRIGHT names its package dir (default: resolved by name)
const PW = process.env.PLAYWRIGHT || 'playwright';
let chromium;
try {
  ({chromium} = require(PW));
} catch (e) {
  console.error(`Cannot load playwright from "${PW}" (${e.message.split('\n')[0]}).\nSet PLAYWRIGHT=/path/to/node_modules/playwright`);
  process.exit(2);
}

const argv = process.argv.slice(2);
const opt = (k, d) => {
  const i = argv.indexOf('--' + k);
  if (i < 0) return d;
  const v = argv[i + 1];
  return v === undefined || v.startsWith('--') ? true : v;
};
const scene = opt('scene', 'home');
const W = +opt('w', 1440), H = +opt('h', 900);
const fps = +opt('fps', 30);
const port = opt('port', '8794');
const dpr = +opt('dpr', 1);
const out = opt('out', `recordings/${scene}-${W}x${H}.mp4`);
const stills = opt('stills', null);
const rm = opt('rm', false);
const theme = opt('theme', null);
const quality = +opt('jpeg', 92);
const exe = process.env.CHROME || path.join(process.env.HOME, '.cache/ms-playwright/chromium-1254/chrome-linux64/chrome');

(async () => {
  const browser = await chromium.launch({
    executablePath: exe,
    headless: true,
    args: ['--use-gl=angle', '--use-angle=swiftshader', '--enable-unsafe-swiftshader', '--ignore-gpu-blocklist', '--hide-scrollbars'],
  });
  const ctx = await browser.newContext({viewport: {width: W, height: H}, deviceScaleFactor: dpr, reducedMotion: rm ? 'reduce' : 'no-preference', isMobile: W < 600, hasTouch: W < 600});
  const page = await ctx.newPage();
  const errors = [];
  page.on('console', (m) => {
    if (m.type() === 'error' || m.type() === 'warning') errors.push(`${m.type()}: ${m.text()}`);
  });
  page.on('pageerror', (e) => errors.push('pageerror: ' + e.message));
  const url = `http://127.0.0.1:${port}/index.html?record=1&dpr=${dpr}${rm ? '&rm=1' : ''}${theme ? '&theme=' + theme : ''}#${scene}`;
  await page.goto(url, {waitUntil: 'load'});
  try {
    await page.waitForFunction(() => window.__lmReady === true, null, {timeout: 90000});
  } catch (e) {
    console.error('page never became ready:\n  ' + [...new Set(errors)].join('\n  '));
    await browser.close();
    process.exit(2);
  }
  await page.evaluate(() => document.fonts.ready);
  const dur = await page.evaluate(() => window.__lm.duration());
  const from = +opt('from', 0), to = +opt('to', dur);
  const t0 = Date.now();

  if (stills) {
    const times = String(stills).split(',').map(Number);
    for (const t of times) {
      await page.evaluate((t) => window.__lm.seek(t), t);
      const f = `${out}-${String(t).replace('.', '_')}s.png`;
      await page.screenshot({path: f});
      console.log('still', f);
    }
  } else {
    const dir = out.replace(/\.mp4$/, '') + '.frames';
    fs.rmSync(dir, {recursive: true, force: true});
    fs.mkdirSync(dir, {recursive: true});
    const n = Math.round((to - from) * fps) + 1;
    for (let k = 0; k < n; k++) {
      const t = from + k / fps;
      await page.evaluate((t) => window.__lm.seek(t), t);
      await page.screenshot({path: path.join(dir, String(k).padStart(5, '0') + '.jpg'), type: 'jpeg', quality});
      if (k % 30 === 0) process.stdout.write(`\r${scene} ${W}x${H} frame ${k}/${n}  ${((Date.now() - t0) / 1000).toFixed(0)}s`);
    }
    process.stdout.write('\n');
    execFileSync('ffmpeg', ['-y', '-loglevel', 'error', '-framerate', String(fps), '-i', path.join(dir, '%05d.jpg'),
      '-c:v', 'libx264', '-preset', 'slow', '-crf', '19', '-pix_fmt', 'yuv420p', '-movflags', '+faststart',
      '-vf', `scale=${W * dpr}:${H * dpr}:flags=lanczos`, out], {stdio: 'inherit'});
    if (!opt('keep', false)) fs.rmSync(dir, {recursive: true, force: true});
    console.log('video', out);
  }
  console.log(`done in ${((Date.now() - t0) / 1000).toFixed(1)}s`);
  const uniq = [...new Set(errors)];
  if (uniq.length) console.log('console:\n  ' + uniq.slice(0, 30).join('\n  '));
  await browser.close();
})().catch((e) => {
  console.error(e);
  process.exit(1);
});
