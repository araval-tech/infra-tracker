// POST /api/tellus: an anonymous "Tell us" report from a project page, stored in D1 (binding REPORTS).
//   { page_id, page_url, kind, since, link, text, data_date }  ->  201 {ok, id} | 400 {ok:false, error:<field>} |
//   429 {ok:false, error:"rate"}; also 403 "origin", 405 "method", 413 "size", 415 "content-type", 500 "server",
//   503 "config" (binding or secret missing).
// Stores only the fields, a random id and received_at (UTC, truncated to the hour): no IP, user agent, cookie or
// other header. Rate limit: 5 POSTs a minute per client, counted in D1 under a daily-salted SHA-256 of the IP (the
// Workers rate-limiting binding is not available to Pages Functions); the salt is HMAC-SHA-256(RATE_SALT_KEY, UTC
// date) and the counter rows are deleted after a few minutes (see migrations/0001_reports.sql).
// No captcha. Same-origin only (Origin must equal this site's origin). Pulled for review by `tracker reports pull`.
const MAX_BODY = 4096;
const RATE_LIMIT = 5; // per client per minute
const KINDS = new Set(['open', 'stopped', 'finished', 'location', 'other']);
const FIELDS = new Set(['page_id', 'page_url', 'kind', 'since', 'link', 'text', 'data_date']);
const CTRL_LINE = /[\u0000-\u001f\u007f]/; // single-line fields: no control characters at all
const CTRL_TEXT = /[\u0000-\u0008\u000b\u000c\u000e-\u001f\u007f]/; // text: tab and newlines allowed
const enc = new TextEncoder();

const json = (status, body, extra = {}) =>
  new Response(JSON.stringify(body), {
    status,
    headers: {'Content-Type': 'application/json; charset=utf-8', 'Cache-Control': 'no-store', 'X-Content-Type-Options': 'nosniff', ...extra},
  });
export const fail = (status, error, extra) => json(status, {ok: false, error}, extra);
const hex = (buf) => [...new Uint8Array(buf)].map((b) => b.toString(16).padStart(2, '0')).join('');
const len = (s) => [...s].length; // code points

// readCapped, overLimit and fail are also /api/hit's (app/functions/api/hit.js: it reads and rate-limits the same way)
export async function readCapped(request, max = MAX_BODY) {
  const declared = Number(request.headers.get('Content-Length') ?? 0);
  if (declared > max) return null;
  if (!request.body) return '';
  const reader = request.body.getReader();
  const chunks = [];
  let total = 0;
  for (;;) {
    const {done, value} = await reader.read();
    if (done) break;
    total += value.byteLength;
    if (total > max) {
      reader.cancel().catch(() => {});
      return null;
    }
    chunks.push(value);
  }
  const all = new Uint8Array(total);
  let at = 0;
  for (const c of chunks) (all.set(c, at), (at += c.byteLength));
  return new TextDecoder('utf-8', {fatal: true}).decode(all); // throws on invalid UTF-8
}

// true = over the limit. The IP is only hashed here, in memory; the hash (keyed per UTC day) is what D1 sees.
// `scope` keeps another endpoint's counter apart from this one's (/api/hit counts under "hit:", with its own limit).
export async function overLimit(db, env, request, limit = RATE_LIMIT, scope = '') {
  const ip = request.headers.get('CF-Connecting-IP') ?? '';
  const now = Math.floor(Date.now() / 1000);
  const minute = now - (now % 60);
  const day = new Date(now * 1000).toISOString().slice(0, 10);
  const hmacKey = await crypto.subtle.importKey('raw', enc.encode(env.RATE_SALT_KEY), {name: 'HMAC', hash: 'SHA-256'}, false, ['sign']);
  const salt = new Uint8Array(await crypto.subtle.sign('HMAC', hmacKey, enc.encode(day)));
  const ipBytes = enc.encode(ip);
  const material = new Uint8Array(salt.length + ipBytes.length);
  material.set(salt);
  material.set(ipBytes, salt.length);
  const k = scope + hex(await crypto.subtle.digest('SHA-256', material)) + ':' + minute;
  const [, hit] = await db.batch([
    db.prepare('DELETE FROM rate_hits WHERE t < ?').bind(minute - 120),
    db.prepare('INSERT INTO rate_hits (k, n, t) VALUES (?, 1, ?) ON CONFLICT (k) DO UPDATE SET n = n + 1 RETURNING n').bind(k, minute),
  ]);
  return (hit.results?.[0]?.n ?? 0) > limit;
}

function singleLine(v, max) {
  return typeof v === 'string' && v.length > 0 && v.isWellFormed() && !CTRL_LINE.test(v) && v.trim() === v && len(v) <= max;
}

// -> [error field, null] or [null, clean record]
function validate(body, origin) {
  if (body === null || typeof body !== 'object' || Array.isArray(body)) return ['body', null];
  if (Object.keys(body).some((k) => !FIELDS.has(k))) return ['fields', null];
  const {page_id, page_url, kind, text, data_date} = body;
  const since = body.since ?? null;
  const link = body.link ?? null;

  if (!singleLine(page_id, 120)) return ['page_id', null];

  if (!singleLine(page_url, 300) || /\s/.test(page_url)) return ['page_url', null];
  const isPath = page_url.startsWith('/') && !page_url.startsWith('//') && !page_url.startsWith('/\\');
  if (!isPath && !/^https?:\/\//i.test(page_url)) return ['page_url', null];
  try {
    if (new URL(page_url, origin).origin !== origin) return ['page_url', null];
  } catch {
    return ['page_url', null];
  }

  if (typeof kind !== 'string' || !KINDS.has(kind)) return ['kind', null];

  if (since !== null) {
    const m = typeof since === 'string' && /^(\d{4})-(0[1-9]|1[0-2])$/.exec(since);
    if (!m || +m[1] < 1900 || +m[1] > 2100) return ['since', null];
  }

  if (link !== null) {
    if (!singleLine(link, 500) || /\s/.test(link)) return ['link', null];
    let u;
    try {
      u = new URL(link);
    } catch {
      return ['link', null];
    }
    if ((u.protocol !== 'http:' && u.protocol !== 'https:') || !u.hostname || u.username || u.password) return ['link', null];
  }

  if (typeof text !== 'string' || !text.isWellFormed() || CTRL_TEXT.test(text) || len(text) > 500) return ['text', null];

  const d = typeof data_date === 'string' && /^(\d{4})-(\d{2})-(\d{2})$/.exec(data_date);
  if (!d || +d[1] < 2000 || +d[1] > 2100) return ['data_date', null];
  const dt = new Date(Date.UTC(+d[1], +d[2] - 1, +d[3]));
  if (dt.getUTCMonth() !== +d[2] - 1 || dt.getUTCDate() !== +d[3]) return ['data_date', null];

  return [null, {page_id, page_url, kind, since, link, text, data_date}];
}

export async function onRequest({request, env}) {
  if (request.method !== 'POST') return fail(405, 'method', {Allow: 'POST'});

  const origin = new URL(request.url).origin;
  if (request.headers.get('Origin') !== origin) return fail(403, 'origin');

  const ctype = (request.headers.get('Content-Type') ?? '').split(';')[0].trim().toLowerCase();
  if (ctype !== 'application/json') return fail(415, 'content-type');

  if (!env.REPORTS || !env.RATE_SALT_KEY) return fail(503, 'config');

  let raw;
  try {
    raw = await readCapped(request);
  } catch {
    return fail(400, 'body');
  }
  if (raw === null) return fail(413, 'size');

  try {
    if (await overLimit(env.REPORTS, env, request)) return fail(429, 'rate', {'Retry-After': '60'});
  } catch (e) {
    console.error('tellus rate limit:', e?.message);
    return fail(500, 'server');
  }

  let body;
  try {
    body = JSON.parse(raw);
  } catch {
    return fail(400, 'body');
  }
  const [error, r] = validate(body, origin);
  if (error) return fail(400, error);

  const id = crypto.randomUUID();
  const receivedAt = new Date().toISOString().slice(0, 13) + ':00:00Z';
  try {
    await env.REPORTS.prepare(
      'INSERT INTO reports (id, received_at, page_id, page_url, kind, since, link, text, data_date) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)',
    )
      .bind(id, receivedAt, r.page_id, r.page_url, r.kind, r.since, r.link, r.text, r.data_date)
      .run();
  } catch (e) {
    console.error('tellus insert:', e?.message);
    return fail(500, 'server');
  }
  return json(201, {ok: true, id});
}
