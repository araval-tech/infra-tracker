// Google AdSense Auto ads, on reading pages only (docs/analytics.md, "Ads"). Build time and browser; no React here.
//
//   NEXT_PUBLIC_ADSENSE_CLIENT unset (or not "ca-pub-" + 16 digits)   ADS_ON is false: no ad script on any page; the
//                                                                     banner keeps its statistics-only words and
//                                                                     /privacy/ says ads are off.
//   set                                                               the ad script loads on the pages in AD_PAGES,
//                                                                     after the page itself has loaded; Auto ads
//                                                                     decides where ads go (no ad boxes are reserved).
//
// Consent (the same choice as visitor statistics, src/lib/analytics.ts): before a choice and after Reject Google is
// asked for non-personalised ads only (`requestNonPersonalizedAds = 1`, set before the ad script runs); after Accept,
// personalised ads. Non-personalised ads still use Google's cookies for delivery, frequency capping, measurement and
// fraud prevention: /privacy/ says so.
import {BASE} from './paths';

export const ADS_CLIENT = (process.env.NEXT_PUBLIC_ADSENSE_CLIENT ?? '').trim();
export const ADS_ON = /^ca-pub-\d{16}$/.test(ADS_CLIENT);
export const ADS_SRC = 'https://pagead2.googlesyndication.com/pagead/js/adsbygoogle.js?client=' + ADS_CLIENT;

// THE PAGES THAT MAY SHOW ADS, and no others. Paths as the English site writes them; the same page in another
// language (/hi/p/…/, or ?lang=hi on a long-tail page) follows its English path. Reading pages about one thing only:
// never the home page or the maps, the tender lists and tender pages (a tool, not reading), search, /privacy/,
// /about/, /glossary/, /support/, the 404 page, or any index or list page not named here. A new page type that should
// carry ads is added here, and to the list on /privacy/ (`privacy.ads_1`) in the same change. (/stories/ is listed
// ahead of the section: name it in `privacy.ads_1` when the first story is published.)
export const AD_PAGES: readonly RegExp[] = [
  /^\/p\/[^/]+\/$/, // a highway project
  /^\/r\/[^/]+\/$/, // a rail project
  /^\/m\/[^/]+\/$/, // a metro line
  /^\/c\/[^/]+\/$/, // a corridor (expressway, economic corridor)
  /^\/s\/[^/]+\/$/, // a state highway or city road (stretch)
  /^\/highways\/n[eh]-[^/]+\/$/, // one NH (or national expressway) number: /highways/nh-48/, /highways/ne-4/
  /^\/state\/[^/]+\/$/, // one state's hub (not the /state/ index)
  /^\/stories\/(?:[^/]+\/)?$/, // stories (a section still to come)
];

const LANG_PREFIX = /^\/(?:hi|bn|mr|te|ta|gu)(?=\/)/;

/** The English path of an address: base path, language prefix and "index.html" taken off, a trailing slash added. */
export function englishPath(pathname: string): string {
  let p = pathname || '/';
  if (BASE && p.startsWith(BASE)) p = p.slice(BASE.length) || '/';
  p = p.replace(/index\.html$/, '').replace(LANG_PREFIX, '');
  return p.endsWith('/') ? p : p + '/';
}

/** True for a page in AD_PAGES (any language). Also what decides the "Support this site" line on a page. */
export const isAdPage = (pathname: string): boolean => AD_PAGES.some((re) => re.test(englishPath(pathname)));

/** AdSense's own hosts. On an ad page the analytics gate (analytics.ts) lets the ad script's requests to these pass
 *  untouched; Google Analytics never sends to them. */
export const isAdHost = (hostname: string): boolean => /(^|\.)(googlesyndication\.com|adtrafficquality\.google)$/.test(hostname) || hostname === 'googleads.g.doubleclick.net';

/**
 * Inline, in <head> of every page (the root layout), when ADS_ON. On an ad page only: set the non-personalised flag
 * from the stored choice before anything else can run, then add the ad script once the page has loaded and the main
 * thread is idle (the page's own content and its hydration first; at most 3 s after load). Never on the 404 page,
 * which can sit at any address. The same logic as `isAdPage` above.
 */
export const ADS_SCRIPT = ADS_ON
  ? `(function(){try{var p=location.pathname,b=${JSON.stringify(BASE)};if(b&&p.indexOf(b)===0)p=p.slice(b.length)||'/';p=p.replace(/index\\.html$/,'').replace(${LANG_PREFIX.toString()},'');if(p.slice(-1)!=='/')p+='/';var r=[${AD_PAGES.map((re) => re.toString()).join(',')}];if(!r.some(function(x){return x.test(p)}))return;var c=null;try{c=localStorage.getItem('kch-consent')}catch(e){}(window.adsbygoogle=window.adsbygoogle||[]).requestNonPersonalizedAds=c==='granted'?0:1;var add=function(){if(document.querySelector('[data-slot="not-found"]')||document.querySelector('script[data-kch="ads"]'))return;var s=document.createElement('script');s.async=true;s.crossOrigin='anonymous';s.src=${JSON.stringify(ADS_SRC)};s.setAttribute('data-kch','ads');document.head.appendChild(s)};var go=function(){window.requestIdleCallback?requestIdleCallback(add,{timeout:3000}):setTimeout(add,500)};if(document.readyState==='complete')go();else window.addEventListener('load',go,{once:true})}catch(e){}})()`
  : '';

/** A new choice on this page: later ad requests follow it (the ones already made keep theirs; the next page is asked
 *  for from the start with the new choice). */
export function setAdConsent(v: 'granted' | 'denied') {
  if (!ADS_ON || typeof window === 'undefined' || !isAdPage(window.location.pathname)) return;
  const w = window as unknown as {adsbygoogle?: unknown[] & {requestNonPersonalizedAds?: number}};
  (w.adsbygoogle = w.adsbygoogle || []).requestNonPersonalizedAds = v === 'granted' ? 0 : 1;
}
