# Visitor statistics (Google Analytics 4), consent first

Property "kaamchaluhai.in", measurement id `G-J3M058BLHY`. Code: `app/src/lib/analytics.ts`,
`app/src/components/consent/`, words under `consent` and `privacy` in `app/src/i18n/en.json`, the reader's page
`/privacy/`.

## The switch

The GitHub variable `GA_MEASUREMENT_ID` of the `production` environment, which the deploy workflow passes to the
build as `NEXT_PUBLIC_GA_ID` (`docs/deploy.md`; `off` = statistics off, unset = the deploy refuses). For local test
builds: `app/.env.production`, one line: `NEXT_PUBLIC_GA_ID=G-J3M058BLHY` (`next build` reads it by itself). Empty (or not a `G-…` id): no banner, no "Cookie settings", no Google code path, and `/privacy/` says
statistics are off.

## What happens in the browser

1. A new visitor gets a small banner fixed to the bottom of the window: Reject and Accept, same size and colours,
   and a link to `/privacy/`. It is first in the keyboard order (skip link, link, Reject, Accept), moves nothing on
   the page, and on phones steps aside while a search box has focus.
2. Until Accept, and after Reject: gtag.js is not loaded, no cookie is set, nothing goes to Google.
3. Accept: gtag.js is loaded straight from googletagmanager.com (no Tag Manager). Settings: `send_page_view: false`
   (the page view is sent by hand with the cleaned address), `allow_google_signals: false`,
   `allow_ad_personalization_signals: false`, ad consent types denied, cookies kept 13 months, no user id.
4. The choice is kept in `localStorage` (`kch-consent`). The footer's "Cookie settings" opens the banner again.
   Reject after Accept: Google's own off switch (`ga-disable-<id>`) is set, `_ga*` cookies are removed, nothing more
   is sent.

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
- any other request gtag.js makes to a Google host is not sent;
- a browser without `sendBeacon` and `fetch` gets no Google Analytics at all.

To send a new event or detail, add it to `EVENTS` in `analytics.ts`, to `/privacy/`, and to the audit's list.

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

## Ads (AdSense): verification only

Applying to AdSense needs proof that Araval owns the site. Two files do that, and nothing else:

- `app/public/ads.txt` names the publisher account (`pub-1206272920497963`, the Araval AdSense account that runmail.in also uses).
- `layout.tsx` adds `<meta name="google-adsense-account" content="ca-pub-1206272920497963">` to every page.

No AdSense script loads, no cookie is set and no ad shows, so the privacy page and the consent banner are unchanged.
Showing ads is a separate change after AdSense approves the site: ad spaces on chosen pages, ad cookies in the
consent banner, and the privacy page.

Owner's steps in AdSense: Sites → Add site → `kaamchaluhai.in` → verify with the meta tag (already on every page)
or ads.txt → Request review. The review takes days to a few weeks.
