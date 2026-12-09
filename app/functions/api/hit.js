// POST /api/hit: one visit that arrived through a shared link, counted per day and page in D1 (binding REPORTS).
//   { via: "wa" | "link", path }  ->  204 | 400 {ok:false, error:"body"|"fields"|"via"|"path"} | 429 "rate"; also
//   403 "origin", 405 "method", 413 "size", 415 "content-type", 500 "server", 503 "config" (as /api/tellus).
// The share buttons tag the links they hand out (src/components/project/share.tsx: ?via=wa for WhatsApp, ?via=link
// for "Copy link"); the page that opens with the tag sends this once and takes the tag out of the address bar
// (src/components/share-arrival.tsx). What is stored is a counter: share_hits(day, via, section, path, n), the UTC
// day only (migrations/0002_share_hits.sql). No IP address, user agent, cookie, referrer, id or time of day.
// Rate limit: 10 a minute per client, with Tell-us's counter (tellus.js overLimit: a daily-salted SHA-256 of the IP,
// deleted after a few minutes) under its own "hit:" keys, so arrivals never use up anyone's Tell-us reports.
// Same-origin only. The Worker (deploy/worker/src/index.js) imports this file, as it does tellus.js.
import {fail, overLimit, readCapped} from './tellus.js';

const MAX_BODY = 512;
const RATE_LIMIT = 10; // per client per minute
const VIA = new Set(['wa', 'link']);
const PATH_MAX = 200;
const LANGS = new Set(['hi', 'bn', 'mr', 'te', 'ta', 'gu']);
// the site's top-level routes (app/src/app/(en)/*; deploy/worker/test/api.test.mjs fails when one is missing here)
export const SECTIONS = new Set([
  'about', 'agencies', 'agency', 'builder', 'builders', 'c', 'changes', 'glossary', 'highways', 'm', 'metro', 'news', 'p',
  'privacy', 'r', 'rail', 's', 'state', 'support', 'tenders',
]);

// a page path as the browser's location.pathname gives it -> {path, section} or null. The path keeps its language
// prefix ("/hi/c/x/"); the section is the first part after it ("c"), "home" for "/" and "/hi/".
export function pagePath(v) {
  if (typeof v !== 'string' || v.length > PATH_MAX || !/^\/[A-Za-z0-9._~%/-]*$/.test(v)) return null;
  const path = v.endsWith('/') ? v : v + '/';
  const parts = path.split('/').slice(1, -1); // "/hi/c/x/" -> ["hi", "c", "x"]
  if (parts.some((p) => p === '' || p === '.' || p === '..')) return null;
  const rest = LANGS.has(parts[0]) ? parts.slice(1) : parts;
  if (!rest.length) return {path, section: 'home'};
  return SECTIONS.has(rest[0]) ? {path, section: rest[0]} : null;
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
    raw = await readCapped(request, MAX_BODY);
  } catch {
    return fail(400, 'body');
  }
  if (raw === null) return fail(413, 'size');

  try {
    if (await overLimit(env.REPORTS, env, request, RATE_LIMIT, 'hit:')) return fail(429, 'rate', {'Retry-After': '60'});
  } catch (e) {
    console.error('hit rate limit:', e?.message);
    return fail(500, 'server');
  }

  let body;
  try {
    body = JSON.parse(raw);
  } catch {
    return fail(400, 'body');
  }
  if (body === null || typeof body !== 'object' || Array.isArray(body)) return fail(400, 'body');
  const keys = Object.keys(body);
  if (keys.length !== 2 || !keys.every((k) => k === 'via' || k === 'path')) return fail(400, 'fields');
  if (typeof body.via !== 'string' || !VIA.has(body.via)) return fail(400, 'via');
  const page = pagePath(body.path);
  if (!page) return fail(400, 'path');

  const day = new Date().toISOString().slice(0, 10);
  try {
    await env.REPORTS.prepare(
      'INSERT INTO share_hits (day, via, section, path, n) VALUES (?, ?, ?, ?, 1) ON CONFLICT (day, via, path) DO UPDATE SET n = n + 1',
    )
      .bind(day, body.via, page.section, page.path)
      .run();
  } catch (e) {
    console.error('hit insert:', e?.message);
    return fail(500, 'server');
  }
  return new Response(null, {status: 204, headers: {'Cache-Control': 'no-store', 'X-Content-Type-Options': 'nosniff'}});
}
