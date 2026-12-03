// Runs only on the paths listed in public/_routes.json: the R2 files (BLOB below), the two .pmtiles files (Range),
// the translated pages (the lost-copy redirect at the end) and /api/*. Every other request is a static file that
// Pages serves without a Function, so it does not count against the free plan's 100,000 Functions requests a day
// (before 03-Dec-2026 this ran on every request and came near that limit; docs/deploy.md). Something new here that
// must see other paths needs a line in _routes.json too. On the paths it covers:
//  1. Private-preview gate: HTTP Basic Auth (user "preview", password = Pages secret PREVIEW_PASSWORD) unless
//     PREVIEW_GATE is "off" (wrangler.toml [vars]). Fails closed: a missing PREVIEW_GATE counts as on, and a
//     missing password locks everyone out. Gated responses get X-Robots-Tag and private caching.
//     The gate is off (PREVIEW_GATE = "off" in wrangler.toml). Turning it back on also needs "/*" in the include
//     list of public/_routes.json, or only the paths listed there would be gated.
//  2. HTTP Range (single range -> 206), which the Pages asset server ignores behind Functions and PMTiles needs
//     (/data/geo/*.pmtiles). This part stays when the gate is off: keep this middleware unless the .pmtiles files
//     move to a host that serves ranges itself.
// Plain JS on purpose: app/tsconfig.json only covers src/.
const USER = 'preview';
const ROBOTS = 'noindex, nofollow';
const enc = new TextEncoder();

const digest = async (s) => crypto.subtle.digest('SHA-256', enc.encode(s));

function deny(status, message) {
  const headers = {'Content-Type': 'text/plain; charset=utf-8', 'Cache-Control': 'no-store', 'X-Robots-Tag': ROBOTS};
  if (status === 401) headers['WWW-Authenticate'] = 'Basic realm="Kaam Chalu Hai preview", charset="UTF-8"';
  return new Response(message + '\n', {status, headers});
}

function credentials(request) {
  const m = /^Basic +([A-Za-z0-9+/]+=*) *$/i.exec(request.headers.get('Authorization') ?? '');
  if (!m) return null;
  try {
    return new TextDecoder().decode(Uint8Array.from(atob(m[1]), (c) => c.charCodeAt(0)));
  } catch {
    return null;
  }
}

// bytes [start, end] of a stream, without buffering the rest
function sliceStream(body, start, end) {
  const reader = body.getReader();
  let pos = 0;
  return new ReadableStream({
    async pull(ctrl) {
      for (;;) {
        const {done, value} = await reader.read();
        if (done) return ctrl.close();
        const from = pos;
        pos += value.byteLength;
        if (pos <= start) continue;
        const a = Math.max(0, start - from);
        const b = Math.min(value.byteLength, end + 1 - from);
        if (b > a) ctrl.enqueue(value.subarray(a, b));
        if (pos > end) {
          reader.cancel().catch(() => {});
          return ctrl.close();
        }
        return;
      }
    },
    cancel(reason) {
      return reader.cancel(reason);
    },
  });
}

// The asset response seen here carries no Content-Length, so the first range request for a file reads it whole
// (Pages files are <= 25 MiB) and remembers its size per path + ETag; later ones stream only up to the range end.
const sizes = new Map();

// 200 asset response + "Range: bytes=a-b" -> 206 (or 416); anything else is returned unchanged (allowed by RFC 9110)
async function ranged(request, res) {
  const range = request.headers.get('Range');
  if (!range || request.method !== 'GET' || res.status !== 200 || !res.body || res.headers.has('Content-Encoding')) return res;
  const etag = res.headers.get('ETag');
  const ifRange = request.headers.get('If-Range');
  if (ifRange && ifRange !== etag) return res;
  const m = /^bytes=(\d*)-(\d*)$/.exec(range.trim());
  if (!m || (!m[1] && !m[2])) return res;
  const key = new URL(request.url).pathname + '|' + etag;
  let size = Number(res.headers.get('Content-Length')) || (etag && sizes.get(key)) || 0;
  let buf = null;
  if (!size) {
    buf = await res.arrayBuffer();
    size = buf.byteLength;
    if (etag) {
      if (sizes.size > 200) sizes.clear();
      sizes.set(key, size);
    }
    if (!size) return new Response(buf, res);
  }
  let start, end;
  if (m[1]) {
    start = Number(m[1]);
    end = m[2] ? Math.min(Number(m[2]), size - 1) : size - 1;
  } else {
    start = Math.max(0, size - Number(m[2]));
    end = size - 1;
  }
  const headers = new Headers(res.headers);
  if (start >= size || start > end) {
    if (!buf) res.body.cancel().catch(() => {});
    headers.set('Content-Range', `bytes */${size}`);
    headers.delete('Content-Length');
    return new Response(null, {status: 416, headers});
  }
  const length = end - start + 1;
  headers.set('Content-Range', `bytes ${start}-${end}/${size}`);
  headers.set('Content-Length', String(length));
  headers.set('Accept-Ranges', 'bytes');
  if (buf) return new Response(buf.slice(start, end + 1), {status: 206, headers});
  const {readable, writable} = new FixedLengthStream(length);
  sliceStream(res.body, start, end).pipeTo(writable).catch(() => {});
  return new Response(readable, {status: 206, headers});
}

// The per-project and per-tender files (scripts/offload.mjs: same folders) live in the R2 bucket bound as BLOBS, not in the Pages
// export, which may hold only 20,000 files. Answered here at their usual addresses. A key that is not in the bucket
// falls through to the Pages files (a local or preview build that still has them, else the 404 page).
// _headers does not apply to Function responses: Content-Type and Cache-Control come from the object (r2-sync.mjs).
const BLOB = /^\/(?:data\/projects|data\/rail\/projects|data\/tenders\/d|og)\/[^/]+$/;
// The bucket also holds the deploy's own state under _deploy/ (the R2 manifest, docs/r2.md). BLOB never matches it;
// this keeps it private even if BLOB is widened one day (checked on the decoded key).
const PRIVATE = /^_deploy\//;

async function blob(request, env, url, waitUntil) {
  if (!env.BLOBS || !BLOB.test(url.pathname)) return null;
  if (request.method !== 'GET' && request.method !== 'HEAD') return null;
  const key = decodeURIComponent(url.pathname.slice(1));
  if (PRIVATE.test(key)) return null;
  const headers = new Headers();
  if (request.method === 'HEAD') {
    const head = await env.BLOBS.head(key);
    if (!head) return null;
    head.writeHttpMetadata(headers);
    headers.set('ETag', head.httpEtag);
    headers.set('Content-Length', String(head.size));
    return new Response(null, {headers});
  }
  // the edge cache keeps R2 reads down (it does nothing on *.pages.dev); it answers If-None-Match itself
  const cache = caches.default;
  const hit = await cache.match(request);
  if (hit) return hit;
  const obj = await env.BLOBS.get(key, {onlyIf: request.headers});
  if (!obj) return null;
  obj.writeHttpMetadata(headers);
  headers.set('ETag', obj.httpEtag);
  if (!('body' in obj)) return new Response(null, {status: 304, headers}); // the reader's copy is current
  const res = new Response(obj.body, {headers});
  waitUntil(cache.put(new Request(url.toString()), res.clone()));
  return res;
}

const CANONICAL_HOST = 'kaamchaluhai.in';

export async function onRequest({request, env, next, waitUntil}) {
  const gated = env.PREVIEW_GATE !== 'off';
  const url = new URL(request.url);
  // one public address: www -> apex, permanently (search engines would otherwise list both). Only on the paths in
  // _routes.json now; the other www pages are served as they are and name the apex page as canonical.
  if (!gated && url.hostname === 'www.' + CANONICAL_HOST) {
    url.hostname = CANONICAL_HOST;
    return Response.redirect(url.toString(), 301);
  }
  if (gated) {
    if (!env.PREVIEW_PASSWORD) return deny(503, 'Preview gate is not configured.');
    const given = credentials(request);
    // compare fixed-length digests in constant time
    const ok = given !== null && crypto.subtle.timingSafeEqual(await digest(given), await digest(`${USER}:${env.PREVIEW_PASSWORD}`));
    if (!ok) return deny(401, 'This preview is private.');
  }

  const res = (await blob(request, env, url, waitUntil)) ?? (await ranged(request, await next()));
  // a translated copy that is no longer in the export (the per-language page budget moved, docs/i18n/site.md) sends
  // readers and crawlers to the English page instead of a 404; 302 because the copy may come back in a later build
  const lost = res.status === 404 && /^\/(hi|bn|mr|te|ta|gu)(\/.+)$/.exec(url.pathname);
  if (lost && (request.method === 'GET' || request.method === 'HEAD')) {
    return new Response(null, {status: 302, headers: {Location: lost[2] + url.search, 'Cache-Control': 'public, max-age=3600'}});
  }
  const out = new Response(res.body, res);
  // copies on *.pages.dev (deploy previews) stay out of search engines (static files: the host rules in _headers)
  if (!gated && url.hostname !== CANONICAL_HOST) out.headers.set('X-Robots-Tag', ROBOTS);
  if (gated) {
    out.headers.set('X-Robots-Tag', ROBOTS);
    // authenticated content: never let a shared cache keep it
    const cc = out.headers.get('Cache-Control');
    out.headers.set('Cache-Control', cc ? cc.replace(/\bpublic\b/i, 'private') : 'private, no-cache');
  }
  return out;
}
