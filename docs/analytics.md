# Visitor statistics (Google Analytics 4) and ads (Google AdSense), consent first

Property "kaamchaluhai.in", measurement id `G-J3M058BLHY`. Code: `app/src/lib/analytics.ts`,
`app/src/components/consent/`, words under `consent` and `privacy` in `app/src/i18n/en.json`, the reader's page
`/privacy/`. Ads: `app/src/lib/ads.ts` and the section "Ads (AdSense)" below; contributions: "Support" at the end.

## The switch

The GitHub variable `GA_MEASUREMENT_ID` of the `production` environment, which the deploy workflow passes to the
build as `NEXT_PUBLIC_GA_ID` (`docs/deploy.md`; `off` = statistics off, unset = the deploy refuses). For local test
builds: `app/.env.production`, one line: `NEXT_PUBLIC_GA_ID=G-J3M058BLHY` (`next build` reads it by itself). Empty (or not a `G-…` id): no banner, no "Cookie settings", no Google code path, and `/privacy/` says
statistics are off.

## What happens in the browser

1. A new visitor gets a small banner fixed to the bottom of the window: Reject and Accept, same size and colours,
   and a link to `/privacy/`. It is first in the keyboard order (skip link, link, Reject, Accept), moves nothing on
   the page, and on phones steps aside while a search box has focus.
2. Until Accept, and after Reject: gtag.js is not loaded, no Analytics cookie is set, nothing goes to Google
   Analytics. (With ads switched on, the reading pages load the AdSense script for everyone, non-personalised until
   Accept: "Ads (AdSense)" below. Every other page loads nothing from Google before Accept.)
3. Accept: gtag.js is loaded straight from googletagmanager.com (no Tag Manager). Settings: `send_page_view: false`
   (the page view is sent by hand with the cleaned address), `allow_google_signals: false`,
   `allow_ad_personalization_signals: false`, ad consent types denied, cookies kept 13 months, no user id.
4. The choice is kept in `localStorage` (`kch-consent`). The footer's "Cookie settings" ("Cookie and ad settings"
   when ads are on) opens the banner again. Reject after Accept: Google's own off switch (`ga-disable-<id>`) is set,
   `_ga*` cookies are removed, nothing more is sent.
5. The banner's words follow the build: statistics only (`consent.text`), ads only (`consent.ads_text`) or both
   (`consent.both_text`).

## The gate: what can leave the browser

What gtag.js sends also depends on switches in the Analytics property. With "enhanced measurement" on (the default
for a new property, and how this property was found on 28-Nov-2026) gtag.js by itself sent the full address with
`?place=…&q=…` and a `view_search_results` event carrying the `q` value. So the code does not rely on those
switches: before gtag.js is loaded, `navigator.sendBeacon` and `fetch` are wrapped for Google hosts only, and every
hit passes `gate()` in `analytics.ts`:

- events let through: `page_view`, `site_search` {matched}, `outbound_click` {link_host}, `share` {method},
  `follow` {action, kind}, `tellus_submit`, and Google's `user_engagement` (time on page). Anything else is dropped;
- event details: only the ones in braces above; user properties and user ids are removed;
- page address and referrer: origin + path, never a query string or fragment;
- one `page_view` per address per page load (picking a place or a filter is not a new page);
- any other request gtag.js makes to a Google host is not sent (on a reading page with ads, the AdSense script's own
  requests to `*.googlesyndication.com`, `*.adtrafficquality.google` and `googleads.g.doubleclick.net` pass: gtag.js
  sends nothing there);
- a browser without `sendBeacon` and `fetch` gets no Google Analytics at all.

To send a new event or detail, add it to `EVENTS` in `analytics.ts`, to `/privacy/`, and to the audit's list.

## Referrer policy

Every page has `<meta name="referrer" content="strict-origin">` (root layout) and every response
`Referrer-Policy: strict-origin` (`app/public/_headers`). A page's address never goes further than
`https://kaamchaluhai.in/` as a referrer: not to the next page on the site, not to an official source a reader opens,
and not to Google. Without it, a search typed on `/tenders/?q=…` or a place picked on `/?place=…` reached Google in the
ad request (`ref=`, from `document.referrer`) on the reading page that followed, before any choice (found in the
review of PR #46). Don't loosen it: the ad script reads `document.referrer`, which the analytics gate cannot clean.

## Tests

`ONLY=ga` in `app/scripts/ui-audit.mjs` (it runs with the full audit too). If the export under test has no id it
checks that nothing is there, then uses `app/out-ga` when present. To test against the real property:

```
cd app
EXPORT_DIR=out-ga NEXT_PUBLIC_GA_ID=G-J3M058BLHY SITE_URL=http://localhost:4174 npx next build && node scripts/postbuild.mjs out-ga
ONLY=ga PLAYWRIGHT_CORE=… node scripts/ui-audit.mjs
```

gtag.js is fetched from Google for real (so the property's own settings are in play); the hits it sends are caught
by the test and answered locally, so nothing is recorded. Checked at phone and desktop size: zero requests to Google
before a choice and after Reject; Accept loads gtag.js and sends one `page_view` whose address has no query string
when the page has `?place=…&q=…`; an address change on the page, a scroll and a typed search send no place,
coordinates or words; only the listed events go out; withdrawing removes the cookies and stops hits; the banner is
keyboard-operable, clear of the search box and causes no movement. Not covered by a test: `tellus_submit` (the form
is never really sent in tests).

## Owner's steps in Google Analytics (Admin)

1. Data streams → the web stream → Enhanced measurement: turn it **off**. The gate already drops what it adds; this
   stops the browser doing the wasted work.
2. Data collection and modification → Data retention: **2 months** (what `/privacy/` promises).
3. Data collection: leave **Google signals off**; do not link Google Ads.
4. Optional: Custom definitions → event-scoped dimensions `matched`, `link_host`, `method`, `action`, `kind`, to
   see them in reports.

If any of the above is changed in a way that collects more, change `/privacy/` (and its "last changed" date) first.

## Ads (AdSense)

Auto ads from the Araval AdSense account (publisher `ca-pub-1206272920497963`, the one runmail.in also uses), on
reading pages only. Code: `app/src/lib/ads.ts`; the root layout puts its small loader in every page's `<head>`.

### The switch

`NEXT_PUBLIC_ADSENSE_CLIENT` at build time: the GitHub variable of the same name in the `production` environment,
which the deploy workflow passes to the build (`docs/deploy.md`). Unset, empty or not `ca-pub-` + 16 digits: no ad
script on any page, the banner keeps its statistics-only words and `/privacy/` says ads are off. Set it to
`ca-pub-1206272920497963` (the id in `app/public/ads.txt`) only after AdSense has approved the site.

### Which pages

`AD_PAGES` in `app/src/lib/ads.ts`, the one list: a highway project `/p/…/`, a rail project `/r/…/`, a metro line
`/m/…/`, a corridor `/c/…/`, a state or city road `/s/…/`, an NH (or NE) page `/highways/nh-…/`, a state's hub
`/state/<state>/`, and stories `/stories/…` once that section exists, in every language (`/hi/c/…/`, `?lang=hi`).
Never: the home page and the map, index and list pages, tenders (`/tenders/…`, a tool), search, `/privacy/`,
`/about/`, `/glossary/`, `/support/`, the 404 page (it carries `data-slot="not-found"`, whatever its address). A new
page type is added to `AD_PAGES` and to `privacy.ads_1` in the same pull request.

### What happens in the browser

1. In `<head>`, before anything else runs: on a page in `AD_PAGES`, `(adsbygoogle=window.adsbygoogle||[])
   .requestNonPersonalizedAds` is set to `1` (non-personalised) unless the stored choice is Accept (`0`). Other pages
   stop here: nothing is loaded.
2. After the page's `load` event, when the main thread is idle (at most 3 s later), the loader adds
   `https://pagead2.googlesyndication.com/pagead/js/adsbygoogle.js?client=<id>` (`async`, `crossorigin="anonymous"`).
   No ad boxes are reserved in the layout: Auto ads decides placement and format.
3. Accept or Reject on a reading page sets the flag again for the ad requests still to come; the next page starts
   with the new choice.
4. Google Analytics is untouched: nothing of it loads before Accept, on any page.

Non-personalised ads still use Google's cookies (some first-party on kaamchaluhai.in, such as `__gads` and `__gpi`)
for delivery, frequency capping, measurement and fraud prevention, and Google receives the visitor's IP address and
the page address with every ad request (the referrer it gets is the site's origin only: "Referrer policy" above).
`/privacy/` says all of this ("Advertising (Google AdSense)"), including AdSense's required content: third-party
vendors, including Google, use cookies to serve ads based on earlier visits; other Google-certified ad networks may
also serve ads and set cookies (`privacy.ads_7`, which says third-party ad serving is **not** turned off in AdSense,
with links to Google's list of certified vendors and aboutads.info/choices); the opt-out at Google's Ads Settings.

### Tests

`ONLY=ga` in `app/scripts/ui-audit.mjs`, against `npm run build:ga-test` (`app/out-ga`: a test Analytics id, the
test AdSense client `ca-pub-0000000000000000` and a test support address). The AdSense script is answered locally by
a stub there, so no ad request leaves the machine; the stub records the non-personalised flag it was loaded with.
Checked: no Google Analytics host before Accept anywhere; no Google host at all before Accept on the home page, the
tender pages, `/privacy/`, `/about/`, `/support/`, the lists and a 404; the ad script on each reading page type
(English and translated) with the flag at 1 before a choice and after Reject and at 0 after Accept; the script added
only after `load`; a search typed on `/tenders/?q=…` or a place picked on `/?place=…` reaches neither the next page's
`document.referrer` nor the ad script's request (the site's origin only); the footer's support link, the line at the
end of reading pages, and `/privacy/`'s "Contributions (Razorpay)" section.

### Owner's steps in AdSense

1. Sites → Add site → `kaamchaluhai.in` → verify with the meta tag (already on every page) or `ads.txt` → Request
   review. The review takes days to a few weeks.
2. After approval: Ads → By site → `kaamchaluhai.in` → turn **Auto ads** on. Ad formats are the owner's call;
   vignettes and anchor ads cover part of the screen on phones, so consider them off.
3. Privacy & messaging: don't add Google's own consent message; the site has its own banner. Without one, Google
   serves visitors in the EEA, the UK and Switzerland limited ads or none.
   Blocking controls → Ad serving → Ad networks: left as it is (other certified ad networks allowed), which is what
   `/privacy/` says (`privacy.ads_7`). If they are blocked there, change that sentence first.
4. Set the GitHub variable `NEXT_PUBLIC_ADSENSE_CLIENT` = `ca-pub-1206272920497963` in the `production`
   environment (`docs/deploy.md`, "One-time setup"); the next deploy switches ads on.

## Shared links (WhatsApp and Copy link)

How many shares there are, and how many visits shared links bring, without cookies and without consent: nothing in
it is about a person.

- **The tag.** The share buttons on a page (`app/src/components/project/share.tsx`) add `?via=wa` to the link the
  WhatsApp button sends and `?via=link` to the one "Copy link" copies. The same tag for everyone; pages name their
  canonical address, so search engines ignore it.
- **The count.** A page opened with the tag (`app/src/components/share-arrival.tsx`, in the root layout: every page,
  every language, Pages and server builds) sends one `POST /api/hit` `{via, path}` (the path without its query,
  language prefix kept), with no cookie and no referrer, then takes `via` out of the address bar
  (`history.replaceState`), so an address copied from there later is not counted again. Crawlers, link-preview
  fetchers and automated browsers (`navigator.webdriver`) send nothing. `app/functions/api/hit.js` (the Worker and
  the Pages Function run it) checks the origin, the tag and the path (a known section of the site, at most 200
  characters), rate-limits 10 a minute per client on Tell-us's counter under its own keys, and adds 1 to
  `share_hits(day, via, section, path, n)` in D1 (`app/migrations/0002_share_hits.sql`; day = UTC date). No IP
  address, user agent, cookie, referrer, id or time of day is stored. `/privacy/` says so (`privacy.shared_body`).
- **Shares.** Cloudflare's free plan cannot show query strings in its edge analytics, but a WhatsApp link preview is
  visible there: the request for the page with the user agent `WhatsApp/…`. That is the count of shares into
  WhatsApp (with or without the button).
- **Reading them.** The maintainer's `kch-analytics` report has a section "WhatsApp and shared links": previews per
  day and page from the edge logs, arrivals per day, tag and page from D1 (read-only). Limits: a forwarded message
  reuses its preview, so previews undercount shares; arrivals count first visits that kept the tag (an app that
  strips the query, or a browser without JavaScript, is not counted), and a visitor who opens the same link twice is
  counted twice.
- **Deploy.** The Worker and the D1 table go out with the workflow "Deploy the Tell-us Worker" (it applies the
  migration first); until then `/api/hit` answers 404 and nothing is counted.

## Support (contributions)

`/support/` in every language says why the site needs money, what contributions pay for, that they go to Araval
Technologies (a company: not a charity donation, not tax-deductible), and has one "Contribute" button. Code:
`app/src/lib/support.ts`, `app/src/app/(en)/support/page.tsx`, words under `support` in `app/src/i18n/en.json`.

`NEXT_PUBLIC_SUPPORT_URL` at build time (the GitHub variable of the same name in `production`): an `https://` address
on `rzp.io`, `razorpay.me` or `*.razorpay.com`. Set: the button opens it, the footer of every page links
`/support/`, and every reading page (`AD_PAGES`) ends with one line pointing there. Unset or anything else: the page
says contributions are coming soon (and is `noindex`), and neither link is shown. No payment data passes through the
site; Razorpay's page takes it. The site adds no tracker for it: a click on the button is an ordinary
`outbound_click` (host only) after Accept. With the variable set, `/privacy/` gets a "Contributions (Razorpay)" section:
Razorpay's page asks for name, e-mail and phone and takes the card, UPI or bank details; Araval Technologies receives
name, e-mail, phone and the amount, never card or bank details; a link to Razorpay's privacy policy.

Owner's steps in Razorpay: Payment Pages → Create → "Support Kaam Chalu Hai", amount **decided by the customer**,
the same words as `/support/` (to Araval Technologies, not a charity donation, not tax-deductible), then set the
GitHub variable `NEXT_PUBLIC_SUPPORT_URL` to the page's address (e.g. `https://rzp.io/rzp/…`).
