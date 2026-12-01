// render_longtail.mjs  Renders long-tail pages (/p/, /r/, /s/) in each language in a headless browser and writes
// their visible text, cut into segments, for scan_built.py --segments. Long-tail pages are not copied per language:
// `?lang=<lang>` re-renders them in place in the browser (docs/i18n/site.md), so their translated text exists only
// after the page's script has run.
//
//   PLAYWRIGHT_CORE=/path/to/node_modules/playwright-core node scripts/i18n/render_longtail.mjs \
//     <export-dir> <urls.json> <out.json> [langs=hi,bn,mr,te,ta,gu] [port=4189]
//
// urls.json: a list of English paths ("/p/<id>/"). Serves the export with app/scripts/serve.mjs on 127.0.0.1 only.
// CHROME_PATH: Chromium binary (default ~/.cache/ms-playwright/chromium-1254/chrome-linux64/chrome).
import {spawn} from 'node:child_process';
import {createRequire} from 'node:module';
import {readFileSync, writeFileSync} from 'node:fs';
import {dirname, join, resolve} from 'node:path';
import {fileURLToPath} from 'node:url';
import {homedir} from 'node:os';

const here = dirname(fileURLToPath(import.meta.url));
const [exportDir, urlsFile, outFile, langsArg, portArg] = process.argv.slice(2);
if (!exportDir || !urlsFile || !outFile) {
  console.error('usage: node scripts/i18n/render_longtail.mjs <export-dir> <urls.json> <out.json> [langs] [port]');
  process.exit(2);
}
const LANGS = (langsArg ?? 'hi,bn,mr,te,ta,gu').split(',');
const TAG = {hi: 'hi-IN', bn: 'bn-IN', mr: 'mr-IN', te: 'te-IN', ta: 'ta-IN', gu: 'gu-IN'};
const port = Number(portArg ?? 4189);
const urls = JSON.parse(readFileSync(urlsFile, 'utf8'));
const require = createRequire(import.meta.url);
const {chromium} = require(process.env.PLAYWRIGHT_CORE ?? 'playwright-core');
const CHROME = process.env.CHROME_PATH ?? join(homedir(), '.cache/ms-playwright/chromium-1254/chrome-linux64/chrome');

const server = spawn(process.execPath, [join(here, '../../app/scripts/serve.mjs'), resolve(exportDir), String(port)], {stdio: 'ignore'});
await new Promise((r) => setTimeout(r, 800));
const browser = await chromium.launch({executablePath: CHROME, headless: true});
const out = {};
try {
  const ctx = await browser.newContext({viewport: {width: 390, height: 900}});
  // nothing leaves the machine: only the local server is reachable
  await ctx.route('**/*', (route) => (route.request().url().startsWith(`http://127.0.0.1:${port}/`) ? route.continue() : route.abort()));
  const page = await ctx.newPage();
  for (const lang of LANGS) {
    out[lang] = [];
    for (const u of urls) {
      const url = `http://127.0.0.1:${port}${u}?lang=${lang}`;
      try {
        await page.goto(url, {waitUntil: 'load', timeout: 30000});
        // the in-place re-render keeps <html lang> English; the machine notice appears once the page is in the language
        await page.waitForFunction(() => !!document.querySelector('[data-slot="machine-notice"]'), null, {timeout: 20000});
        await page.waitForTimeout(1500);
        const segments = await page.evaluate(() => {
          const segs = [document.title];
          const d = document.querySelector('meta[name="description"]')?.getAttribute('content');
          if (d) segs.push(d);
          for (const line of document.body.innerText.split('\n')) if (line.trim()) segs.push(line.replace(/\s+/g, ' ').trim());
          for (const el of document.body.querySelectorAll('[aria-label],[title],[alt],[placeholder]'))
            for (const a of ['aria-label', 'title', 'alt', 'placeholder']) {
              const v = el.getAttribute(a);
              if (v && v.trim()) segs.push(v.replace(/\s+/g, ' ').trim());
            }
          return segs;
        });
        out[lang].push({url: `${u}?lang=${lang}`, segments});
        process.stdout.write('.');
      } catch (e) {
        console.error(`${lang} ${u}: ${String(e.message).split('\n')[0]}`);
        out[lang].push({url: `${u}?lang=${lang}`, segments: [], error: String(e.message).split('\n')[0]});
      }
    }
    console.log(`${lang}: ${out[lang].filter((x) => x.segments.length).length}/${urls.length} pages rendered`);
  }
} finally {
  await browser.close();
  server.kill();
}
writeFileSync(outFile, JSON.stringify(out));
