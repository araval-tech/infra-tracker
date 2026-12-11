// Tiny static server for the export: trailing-slash index.html, 404.html, gzip off, and HTTP Range (PMTiles needs it).
//   node scripts/serve.mjs [dir=out] [port=4173]
import {createServer} from 'node:http';
import {createReadStream, existsSync, statSync} from 'node:fs';
import {extname, join, normalize} from 'node:path';

const dir = process.argv[2] ?? 'out';
const port = Number(process.argv[3] ?? 4173);
const base = (process.env.BASE_PATH ?? '').replace(/\/$/, '');
const TYPES = {
  '.html': 'text/html; charset=utf-8', '.js': 'text/javascript', '.mjs': 'text/javascript', '.css': 'text/css', '.json': 'application/json',
  '.png': 'image/png', '.webp': 'image/webp', '.svg': 'image/svg+xml', '.woff2': 'font/woff2', '.txt': 'text/plain; charset=utf-8', '.geojson': 'application/geo+json',
  '.pmtiles': 'application/octet-stream', '': 'text/plain; charset=utf-8', '.md': 'text/markdown; charset=utf-8', '.ico': 'image/x-icon',
};
createServer((req, res) => {
  let url = decodeURIComponent((req.url ?? '/').split('?')[0]);
  if (base && url.startsWith(base)) url = url.slice(base.length) || '/';
  // the same redirect as public/_redirects: old corridor ids live at /c/<slug>/
  const old = /^\/p\/corridor-(.+)$/.exec(url);
  if (old) return res.writeHead(301, {location: base + '/c/' + old[1]}).end();
  let file = normalize(join(dir, url));
  if (!file.startsWith(normalize(dir))) return res.writeHead(403).end();
  if (existsSync(file) && statSync(file).isDirectory()) file = join(file, 'index.html');
  if (!existsSync(file)) {
    const nf = join(dir, '404.html');
    res.writeHead(404, {'content-type': TYPES['.html']});
    return existsSync(nf) ? createReadStream(nf).pipe(res) : res.end('not found');
  }
  const size = statSync(file).size;
  const type = TYPES[extname(file)] ?? 'application/octet-stream';
  const range = /bytes=(\d*)-(\d*)/.exec(req.headers.range ?? '');
  if (range) {
    const start = range[1] ? Number(range[1]) : size - Number(range[2]);
    const end = range[1] && range[2] ? Math.min(Number(range[2]), size - 1) : size - 1;
    res.writeHead(206, {'content-type': type, 'content-range': `bytes ${start}-${end}/${size}`, 'content-length': end - start + 1, 'accept-ranges': 'bytes'});
    return createReadStream(file, {start, end}).pipe(res);
  }
  res.writeHead(200, {'content-type': type, 'content-length': size, 'accept-ranges': 'bytes', 'cache-control': 'no-cache'});
  createReadStream(file).pipe(res);
}).listen(port, '127.0.0.1', () => console.log(`serving ${dir} on http://127.0.0.1:${port}${base}/`));
