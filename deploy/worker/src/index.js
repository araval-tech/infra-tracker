// The Tell-us API on Cloudflare's edge in front of our own server (deploy/worker/wrangler.toml: route
// kaamchaluhai.in/api/*, D1 binding REPORTS, secret RATE_SALT_KEY). The handlers are the Pages Functions' own code
// (app/functions/api/), so the two cannot drift apart while both exist; they read only `request` and `env`.
//   POST /api/tellus   -> a Tell-us report (201, 4xx, 429, 5xx as documented in tellus.js)
//   POST /api/hit      -> one visit through a shared link, counted per day and page (204, 4xx, 429, 5xx: hit.js)
//   anything else under /api/ -> 404 (nothing else lives there; the origin never sees /api/*)
import {onRequest as tellus} from '../../../app/functions/api/tellus.js';
import {onRequest as hit} from '../../../app/functions/api/hit.js';

export default {
  async fetch(request, env) {
    const {pathname} = new URL(request.url);
    if (pathname === '/api/tellus') return tellus({request, env});
    if (pathname === '/api/hit') return hit({request, env});
    return new Response(JSON.stringify({ok: false, error: 'not_found'}) + '\n', {
      status: 404,
      headers: {'Content-Type': 'application/json; charset=utf-8', 'Cache-Control': 'no-store', 'X-Content-Type-Options': 'nosniff'},
    });
  },
};
