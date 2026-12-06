'use client';
// A visit that arrived through a shared link. The share buttons tag the links they hand out (project/share.tsx:
// ?via=wa from the WhatsApp button, ?via=link from "Copy link"). A page opened with the tag sends one POST /api/hit
// {via, path} (functions/api/hit.js: a counter per day and page, nothing about the visitor), then takes the tag out of
// the address bar, so an address copied from there later does not count again. The request carries no cookie and no
// referrer. Crawlers and link-preview fetchers are skipped (most never run this script anyway). Mounted once, in the
// root layout: every page, every language, the Pages and the server builds. Renders nothing.
import {useEffect} from 'react';

const VIA = new Set(['wa', 'link']);
const BOT = /bot|crawl|spider|slurp|preview|externalhit|whatsapp|headless|lighthouse|pagespeed|google-|ia_archiver|curl|wget|python|httpclient/i;

export function ShareArrival() {
  useEffect(() => {
    const url = new URL(window.location.href);
    const via = url.searchParams.get('via');
    if (!via || !VIA.has(via)) return;
    url.searchParams.delete('via');
    try {
      window.history.replaceState(window.history.state, '', url.pathname + url.search + url.hash);
    } catch {
      /* the address keeps the tag; the count is still right */
    }
    if (navigator.webdriver || BOT.test(navigator.userAgent) || typeof fetch !== 'function') return;
    fetch('/api/hit', {
      method: 'POST',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({via, path: url.pathname}),
      keepalive: true,
      credentials: 'omit',
      referrerPolicy: 'no-referrer',
      cache: 'no-store',
    }).catch(() => {});
  }, []);
  return null;
}
