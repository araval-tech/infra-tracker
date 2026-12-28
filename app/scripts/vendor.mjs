// Copies MapLibre's ESM build (main + shared + worker) into public/vendor/maplibre/. The browser imports it
// natively, so the page and the map worker share one cached copy of maplibre-gl-shared.mjs.
import {mkdirSync, copyFileSync} from 'node:fs';
import {join, dirname} from 'node:path';
import {fileURLToPath} from 'node:url';
const root = join(dirname(fileURLToPath(import.meta.url)), '..');
const out = join(root, 'public/vendor/maplibre');
mkdirSync(out, {recursive: true});
for (const f of ['maplibre-gl.mjs', 'maplibre-gl-shared.mjs', 'maplibre-gl-worker.mjs'])
  copyFileSync(join(root, 'node_modules/maplibre-gl/dist', f), join(out, f));
copyFileSync(join(root, 'node_modules/maplibre-gl/LICENSE.txt'), join(out, 'LICENSE.txt'));
// the road numbers' font on the map (components/map/detail.ts `font-faces`): Barlow Condensed 700 cut to A-Z, 0-9,
// space and hyphen (4.6 KB, SIL OFL 1.1 like the site's other Barlow files in src/fonts/)
const fonts = join(root, 'public/vendor/fonts');
mkdirSync(fonts, {recursive: true});
copyFileSync(join(root, 'src/fonts/barlow-condensed-700-map.woff2'), join(fonts, 'barlow-condensed-700-map.woff2'));
console.log('vendor: maplibre-gl copied to public/vendor/maplibre, the map font to public/vendor/fonts');
