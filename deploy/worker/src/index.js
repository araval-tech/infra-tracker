// The Tell-us API on Cloudflare's edge in front of our own server (deploy/worker/wrangler.toml: route
// kaamchaluhai.in/api/*, D1 binding REPORTS, secret RATE_SALT_KEY). The handler is the Pages Function's own code
// (app/functions/api/tellus.js), so the two cannot drift apart while both exist; it reads only `request` and `env`.
//   POST /api/tellus   -> the handler (201, 4xx, 429, 5xx as documented there)
//   anything else under /api/ -> 404 (nothing else lives there; the origin never sees /api/*)
import {onRequest as tellus} from '../../../app/functions/api/tellus.js';

export default {
  async fetch(request, env) {
    const {pathname} = new URL(request.url);
    if (pathname === '/api/tellus') return tellus({request, env});
    return new Response(JSON.stringify({ok: false, error: 'not_found'}) + '\n', {
      status: 404,
      headers: {'Content-Type': 'application/json; charset=utf-8', 'Cache-Control': 'no-store', 'X-Content-Type-Options': 'nosniff'},
    });
  },
};
