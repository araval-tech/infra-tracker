// Google Analytics 4, consent first (docs/analytics.md). Browser only; no React here.
//
//   NEXT_PUBLIC_GA_ID unset (or not a "G-…" id)   GA_ON is false: no banner, no script, every function below returns
//                                                 at once (the bundler drops the rest).
//   set                                           nothing is loaded and no cookie is set until the reader taps Accept.
//
// What is sent, and what never is:
//   - page_view with the page's address WITHOUT its query string or #fragment (a "?place=…" or "?q=…" value never
//     leaves the browser: the "Use my location" promise), the page title and the referrer cut the same way;
//   - site_search {matched}: that the search box was used and whether it found something. Never the words typed;
//   - outbound_click {link_host}: the host of an outside link (the official source), never its path;
//   - share {method}, follow {action, kind}, tellus_submit: a count each, no text;
//   - no user id, no Google signals, no ad signals, no coordinates.
//
// The same Accept / Reject also decides whether the ads on reading pages may be personalised (src/lib/ads.ts): the
// banner is there when either is switched on (CONSENT_ON). Google Analytics itself is unchanged by ads: nothing of it
// loads before Accept.
import {ADS_ON, isAdHost, isAdPage, setAdConsent} from './ads';

export const GA_ID = (process.env.NEXT_PUBLIC_GA_ID ?? '').trim();
export const GA_ON = /^G-[A-Z0-9]{4,20}$/.test(GA_ID);
/** a choice to ask for: visitor statistics, ads, or both */
export const CONSENT_ON = GA_ON || ADS_ON;

const KEY = 'kch-consent';
/** inline, in <head>: put a stored choice on <html data-consent> before anything is painted */
export const CONSENT_SCRIPT = `try{var c=localStorage.getItem('${KEY}');if(c==='granted'||c==='denied')document.documentElement.setAttribute('data-consent',c)}catch(e){}`;
/** fired on window to open the banner again (the footer's "Cookie settings") */
export const CONSENT_OPEN = 'kch:consent-open';
/** fired on window after a choice */
export const CONSENT_CHANGE = 'kch:consent-change';
export type Consent = 'granted' | 'denied';
const COOKIE_DAYS = 395; // 13 months, not GA's default of 2 years

type Win = Window & {dataLayer?: unknown[]; gtag?: (...a: unknown[]) => void} & Record<string, unknown>;
let loaded = false;

export function getConsent(): Consent | null {
  if (!CONSENT_ON || typeof window === 'undefined') return null;
  try {
    const v = window.localStorage.getItem(KEY);
    return v === 'granted' || v === 'denied' ? v : null;
  } catch {
    return null;
  }
}

/** The address sent to Google: origin + path only. */
export function cleanUrl(href: string): string {
  try {
    const u = new URL(href, window.location.href);
    return u.origin + u.pathname;
  } catch {
    return '';
  }
}

/** Remove every Google Analytics cookie (_ga, _ga_<id>, _gid, _gat…) on this host and its parent domains. */
export function clearGaCookies() {
  if (typeof document === 'undefined') return;
  const names = document.cookie
    .split(';')
    .map((c) => c.split('=')[0].trim())
    .filter((n) => /^_(ga|gid|gat|gac|gcl)/.test(n));
  const host = window.location.hostname;
  const parts = host.split('.');
  const domains = ['', host, '.' + host];
  for (let i = 1; i < parts.length - 1; i++) domains.push('.' + parts.slice(i).join('.'));
  for (const n of names) for (const d of domains) document.cookie = `${n}=; Max-Age=0; path=/${d ? '; domain=' + d : ''}`;
}

// ---- the gate: the last thing between this page and Google -----------------------------------------------------------
// gtag.js is Google's code, and what it sends also depends on switches in the Analytics property ("enhanced
// measurement" adds its own page views, scrolls, clicks with the link's address, and reads "?q=" as a search term).
// So nothing is left to those switches: every hit gtag.js tries to send passes through here first, and only what is on
// these lists leaves the browser.
//   - events: the six this site sends, plus Google's own "user_engagement" (time on page, no content);
//   - event details: only the ones named below; user properties and user ids are removed;
//   - addresses (page, referrer): origin + path, never a "?query" or "#fragment";
//   - one page_view per page address per page load (a filter or place picked on the page is not a new page);
//   - anything else gtag.js tries to send to a Google host (ads, audiences, signals) is not sent at all.
// The one exception: on a page that carries ads (src/lib/ads.ts), the ad script's own requests to AdSense's hosts pass
// untouched (gtag.js sends nothing there).
const EVENTS: Record<string, string[]> = {
  page_view: [],
  user_engagement: [],
  site_search: ['matched'],
  outbound_click: ['link_host'],
  share: ['method'],
  follow: ['action', 'kind'],
  tellus_submit: [],
};
const GOOGLE_HOST = /(^|\.)(google-analytics\.com|analytics\.google\.com|googletagmanager\.com|doubleclick\.net|googleadservices\.com|googlesyndication\.com|google\.[a-z.]{2,6})$/;
const viewed = new Set<string>();
type Pairs = [string, string][];
const parse = (q: string): Pairs =>
  q
    .split('&')
    .filter(Boolean)
    .map((kv) => {
      const i = kv.indexOf('=');
      const dec = (x: string) => {
        try {
          return decodeURIComponent(x.replace(/\+/g, ' '));
        } catch {
          return x;
        }
      };
      return [dec(i < 0 ? kv : kv.slice(0, i)), i < 0 ? '' : dec(kv.slice(i + 1))] as [string, string];
    });
const build = (p: Pairs) => p.map(([k, v]) => encodeURIComponent(k) + '=' + encodeURIComponent(v)).join('&');
/** One event's fields, cleaned; null when the event is not ours to send. `name`: the event, when the fields carry none. */
function cleanFields(p: Pairs, name: string | null): Pairs | null {
  const en = p.find(([k]) => k === 'en')?.[1] ?? name;
  const allowed = en ? EVENTS[en] : undefined;
  const out: Pairs = [];
  for (const [k, v] of p) {
    if (k === 'uid' || /^(up|upn)\./.test(k)) continue;
    if (/^(ep|epn)\./.test(k)) {
      if (allowed?.includes(k.replace(/^epn?\./, ''))) out.push([k, v]);
      continue;
    }
    if (k === 'dl' || k === 'dr') {
      const u = v ? cleanUrl(v) : '';
      if (u || k === 'dl') out.push([k, u || cleanUrl(window.location.href)]);
      continue;
    }
    out.push([k, v]);
  }
  return en && !allowed ? null : out;
}
/** A hit as gtag.js built it → the hit that may leave ({url, body}), or null when nothing of it may. */
export function gate(url: string, body: string | null): {url: string; body: string | null} | null {
  let u: URL;
  try {
    u = new URL(url, window.location.href);
  } catch {
    return null;
  }
  if (!/\/g\/collect$/.test(u.pathname) || !/(^|\.)(google-analytics\.com|analytics\.google\.com)$/.test(u.hostname)) return null;
  const head = parse(u.search.slice(1));
  const tid = head.find(([k]) => k === 'tid')?.[1];
  if (tid !== GA_ID || (window as unknown as Win)['ga-disable-' + GA_ID]) return null; // not ours, or consent withdrawn
  const dl = cleanUrl(head.find(([k]) => k === 'dl')?.[1] || window.location.href);
  const once = (fields: Pairs) => {
    // a second page_view for the same address in one page load is the same page (a filter, a place, a scroll)
    if (fields.find(([k]) => k === 'en')?.[1] !== 'page_view') return true;
    let at = fields.find(([k]) => k === 'dl')?.[1] ?? dl;
    try {
      const x = new URL(at);
      at = x.hostname + x.pathname;
    } catch {
      /* keep the text as the key */
    }
    if (viewed.has(at)) return false;
    viewed.add(at);
    return true;
  };
  const lines = body ? body.split(/\r?\n/).filter(Boolean) : [];
  if (!lines.length) {
    // one event, all of it in the address
    const one = cleanFields(head, null);
    if (!one || !one.some(([k]) => k === 'en') || !once(one)) return null;
    return {url: u.origin + u.pathname + '?' + build(one), body: body === null ? null : ''};
  }
  // several events: shared fields in the address, one line per event
  const shared = cleanFields(head.filter(([k]) => k !== 'en'), 'page_view') ?? [];
  const kept = lines.map((l) => cleanFields(parse(l), null)).filter((x): x is Pairs => !!x && x.some(([k]) => k === 'en') && once(x));
  if (!kept.length) return null;
  return {url: u.origin + u.pathname + '?' + build(shared), body: kept.map(build).join('\r\n')};
}

let gated = false;
/** Put the gate on the two ways gtag.js sends (sendBeacon, fetch). False when the browser has neither: then GA is not started. */
function installGate(): boolean {
  if (gated) return true;
  const nav = window.navigator;
  if (typeof nav.sendBeacon !== 'function' || typeof window.fetch !== 'function') return false;
  const adPage = ADS_ON && isAdPage(window.location.pathname);
  const isGoogle = (href: string) => {
    try {
      const host = new URL(href, window.location.href).hostname;
      return GOOGLE_HOST.test(host) && !(adPage && isAdHost(host));
    } catch {
      return false;
    }
  };
  const beacon = nav.sendBeacon.bind(nav);
  const doFetch = window.fetch.bind(window);
  try {
    const gb = (url: string | URL, data?: BodyInit | null) => {
      const href = String(url);
      if (!isGoogle(href)) return beacon(url, data);
      if (data != null && typeof data !== 'string') return true; // not text we can read: not sent
      const g = gate(href, data ?? null);
      return g ? beacon(g.url, g.body ?? undefined) : true;
    };
    const gf = (input: RequestInfo | URL, init?: RequestInit) => {
      const href = typeof input === 'string' ? input : input instanceof URL ? input.href : input.url;
      if (!isGoogle(href)) return doFetch(input, init);
      const b = init?.body;
      const g = typeof input !== 'string' && !(input instanceof URL) ? null : b != null && typeof b !== 'string' ? null : gate(href, (b as string | undefined) ?? null);
      if (!g) return Promise.resolve(new Response(null, {status: 204}));
      return doFetch(g.url, {...init, ...(g.body !== null && init?.body != null ? {body: g.body} : {})});
    };
    nav.sendBeacon = gb;
    window.fetch = gf;
    // the gate is only as good as its hold on both doors
    gated = nav.sendBeacon === gb && window.fetch === gf;
  } catch {
    gated = false;
  }
  return gated;
}

function start() {
  if (!GA_ON || typeof window === 'undefined') return;
  const w = window as unknown as Win;
  if (!loaded && !installGate()) return; // a browser where the gate cannot be put up gets no Google Analytics
  w['ga-disable-' + GA_ID] = false;
  if (loaded) return;
  loaded = true;
  w.dataLayer = w.dataLayer || [];
  // gtag reads `arguments` objects, not arrays
  w.gtag = function gtag() {
    // eslint-disable-next-line prefer-rest-params
    w.dataLayer!.push(arguments);
  };
  const page = {page_location: cleanUrl(window.location.href), page_title: document.title, page_referrer: document.referrer ? cleanUrl(document.referrer) : ''};
  w.gtag('consent', 'default', {analytics_storage: 'granted', ad_storage: 'denied', ad_user_data: 'denied', ad_personalization: 'denied'});
  w.gtag('js', new Date());
  w.gtag('set', page);
  w.gtag('config', GA_ID, {
    send_page_view: false,
    allow_google_signals: false,
    allow_ad_personalization_signals: false,
    anonymize_ip: true,
    cookie_expires: COOKIE_DAYS * 86400,
    cookie_flags: 'SameSite=Lax' + (window.location.protocol === 'https:' ? ';Secure' : ''),
    ...page,
  });
  w.gtag('event', 'page_view', page);
  const s = document.createElement('script');
  s.async = true;
  s.src = 'https://www.googletagmanager.com/gtag/js?id=' + encodeURIComponent(GA_ID);
  s.dataset.kch = 'ga';
  document.head.appendChild(s);
}

function stop() {
  if (!GA_ON || typeof window === 'undefined') return;
  const w = window as unknown as Win;
  // Google's own off switch: with this set, gtag.js sends nothing more from this page
  w['ga-disable-' + GA_ID] = true;
  if (loaded && w.gtag) w.gtag('consent', 'update', {analytics_storage: 'denied'});
  clearGaCookies();
}

/** Remember the choice (this browser only) and act on it at once. */
export function setConsent(v: Consent) {
  if (!CONSENT_ON || typeof window === 'undefined') return;
  try {
    window.localStorage.setItem(KEY, v);
  } catch {
    /* private mode: the choice lasts for this page only */
  }
  if (v === 'granted') start();
  else stop();
  setAdConsent(v);
  window.dispatchEvent(new CustomEvent(CONSENT_CHANGE, {detail: v}));
}

/** On page load: start only when this browser has already said yes. */
export function resume() {
  if (getConsent() === 'granted') start();
}

type Params = Record<string, string | number | boolean>;
/** Count something. Does nothing without an id, without consent, or after consent was withdrawn. */
export function track(name: 'site_search' | 'outbound_click' | 'share' | 'follow' | 'tellus_submit', params: Params = {}) {
  if (!GA_ON || typeof window === 'undefined' || !loaded) return;
  const w = window as unknown as Win;
  if (w['ga-disable-' + GA_ID] || !w.gtag) return;
  w.gtag('event', name, params);
}

/** One listener for links that leave the site: only the host is counted ("morth.nic.in"), never the address. */
export function watchOutbound(): () => void {
  if (!GA_ON || typeof document === 'undefined') return () => {};
  const on = (e: MouseEvent) => {
    const a = (e.target as Element | null)?.closest?.('a[href]') as HTMLAnchorElement | null;
    if (!a || !/^https?:$/.test(a.protocol) || a.host === window.location.host) return;
    if (a.host === 'wa.me') return; // counted as a share
    track('outbound_click', {link_host: a.hostname.replace(/^www\./, '')});
  };
  document.addEventListener('click', on, true);
  return () => document.removeEventListener('click', on, true);
}
