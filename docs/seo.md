# Search engines: what the site does

The site has been public and open to search engines since 28-Nov-2026: `robots.txt` allows crawling and names
`/sitemap.xml`; `www` redirects (301) to the apex; copies on `*.pages.dev` carry `X-Robots-Tag: noindex`
(`app/functions/_middleware.js`). The daily job builds with `SITE_URL=https://kaamchaluhai.in SITE_INDEXABLE=1`.
Without `SITE_INDEXABLE=1` a build writes a closed `robots.txt` (for previews).

## Owner's checklist (manual, once)

1. Google Search Console: add the **domain** property `kaamchaluhai.in` (DNS TXT record at the registrar /
   Cloudflare DNS), then Sitemaps → submit `https://kaamchaluhai.in/sitemap.xml`.
2. Bing Webmaster Tools: add the site (it can import from Search Console) and submit the same sitemap. IndexNow
   needs nothing there: the key file is already on the site.
3. Google Analytics admin: the three settings in `docs/analytics.md`.
4. A week later, in Search Console → Pages, look at "Crawled, currently not indexed" and "Duplicate without
   user-selected canonical"; in Bing, the IndexNow report.

## Checks from outside (run 28-Nov-2026, all as expected)

```
curl -s https://kaamchaluhai.in/robots.txt                       # Allow: /, Sitemap: …/sitemap.xml
curl -sI https://kaamchaluhai.in/sitemap.xml                     # 200 application/xml; so are the six files it names
curl -sI https://www.kaamchaluhai.in/c/delhi-mumbai-expressway/  # 301 to the apex, path and query kept
curl -sI https://kaamchaluhai.in/c/delhi-mumbai-expressway       # 308 to the address with its trailing slash
curl -sI https://kaam-chalu-hai.pages.dev/                       # 200 with x-robots-tag: noindex, nofollow
curl -sI https://kaamchaluhai.in/no-such-page/                   # 404 (the page itself is noindex)
curl -sI https://kaamchaluhai.in/ | grep -i x-robots             # nothing
```

There is no Content-Security-Policy header; none was added.

## What each page carries

Everything comes from `src/lib/seo.ts` (`pageMeta`, `pageLd`), with the words in `src/i18n/en.json` under `seo`.

- **Title**: the richest of a few candidates that fits 60 characters, built from the record: name, NH number,
  state, and only the things the page really shows ("status", "completion date", "cost"). The site name follows
  when the whole stays within 70. Records that share a name get a short tail (district, or the NHAI code) so no
  two pages have the same title.
- **Description**: at most 155 characters, the same facts as the answer line under the page heading.
- **Canonical**: the page's own address with its trailing slash. Filter and view addresses (`?show=`, `?place=`,
  `?state=`, `?d=`, `?q=`) are handled in the browser and share the canonical of the page they sit on. The one alias
  address (`/p/jagtial-karimnagar-nh563/`) points at its NHAI-id page and is left out of the sitemap.
- **Open Graph / Twitter**: title, description, address and a 1200×630 image: the page's own card for highway
  projects, corridors and metro lines, the rail card for rail pages, the home card for the rest. No new images.
- **JSON-LD**: one graph per page: `WebPage` (or `CollectionPage`, `AboutPage`) with `dateModified`, the
  `BreadcrumbList` the page shows, `WebSite` and `Organization`. Road, line and corridor pages add
  `about: Place` with the name, the other names the page states, and the state.
  Corridor pages add `FAQPage` with exactly the questions and answers printed under "Common questions".
  Left out on purpose: `SearchAction` (the search box has no results address), `Dataset` (a page about a road is
  not a downloadable dataset and no data licence is declared), ratings, reviews.
  `npm run seo:audit` holds the list of types the site publishes (`LD_TYPES`); a type not on it fails the audit,
  and so does an FAQ question or answer that is not in the page's visible text.
- **Answer line or tiles, not both** (declutter pass 2026-11-29): record pages (project, corridor, metro line, rail,
  state road) and the rail / metro indexes keep the key-fact tiles (each with its source) and drop the answer line;
  the state hub and the tender pages keep the answer line and drop the tiles, with one "Source · as of" line under
  it. The meta description still uses the same facts.
- **Summary** (terse pass 2026-11-29): each fact is said once per page, so the summary under the key facts holds only
  what the tiles and the details block do not: a project's older-record caveat (its corridor is the breadcrumb and
  the "Part of" row); a corridor's states ("Runs through …"); a metro line's km running and stations. Rail and state / city road
  pages have none (their details block already says what, where, who and when). Rules only, no LLM
  (`src/lib/summary.ts`, words under `summary` in `en.json`).
- **Common questions** (corridor pages only): who is building it, one short sentence with its source link, only
  when the data answers it. When it will be finished and what it costs are the tiles, so they are not asked again. "Is it open?" is left out: the line under the
  key facts answers it at the top of the page.
- **Thin pages**: a highway page is `noindex, follow` and out of the sitemap when it is an older register entry with
  no status, no cost, no award / start / scheduled / approval date, no builder, no sourced event, no linked tender
  and no opening or re-award record (`isThin` in `src/components/project/related.tsx`). 244 pages on 28-Nov-2026 (of
  1,763 pages with no status; the other 1,519 give at least a cost or a builder). They stay linked from lists and
  the map.
- **Thin NH pages** (since 30-Nov-2026): every NH number in MoRTH's lists has a page (`/highways/nh-<n>/`), also the
  NHs no project record names; those pages carry MoRTH's route description, length and states (each with its list as
  source) and the live tenders whose title names the NH. The rule (`nhThin` in `src/lib/nh.ts`): a page is
  `noindex, follow` and out of the sitemap when it has **no project, no route description, no length and no live
  tender**, so all it holds is the NH's number and the names of the states it runs through (an NH that only the
  2024-25 list names, declared after the 2019 list, and that no tender names). Any of a project, a route, a length or
  a live tender makes the page indexable. States alone do not: one line of state names, the same on every such page
  but for the number, is the thin page this rule is for. 30-Nov-2026: 711 NH pages (404 with projects, 307 without);
  of the 307, 276 indexed and 31 `noindex`. They stay linked from `/highways/` and the state hubs.
- **Agency and builder pages** (since 30-Nov-2026, contract 2.21): hub pages answer line + one "Source · as of" line,
  no tiles. An agency page with one record and nothing else (no live tender, no builder, no cancelled contract: 7
  small metro operators on 30-Nov-2026) is `noindex, follow`. Builder pages exist only for registered companies with
  3 or more works contracts in official lists whose name does not read as a person's; one English URL each (the
  language switcher re-renders them in place, like the long-tail pages; no hreflang), `CollectionPage`, no `Organization` or other new JSON-LD type. Project, state road, metro line and rail pages link
  their agency's page under "Where to go next", and a project page's builder name links its builder page.
- **Related pages** (highway project pages): its corridor(s), its NH number's page, its state's hub and highway
  list, live tenders in its district, the neighbouring packages of its corridor, other projects in the district
  (or on the same NH in the state). Folded (a `<details>` with the page's other extras): the links are in the HTML,
  the words are off the first reading.
- **Long lists** (state highway lists, state / city road lists, rail state lists): the first group shows its first 25
  rows (state highway lists: the first 12 being built) and the other groups fold under their heading and count; folded
  rows are plain links in the HTML, so every record stays reachable without JavaScript.
- `lang="en-IN"` on English pages. A build with other languages (`NEXT_PUBLIC_LOCALES`, [i18n/site.md](i18n/site.md))
  adds `/hi/…`, `/ta/…` pages with their own `lang` (`hi-IN`, …), a self-referencing canonical and hreflang
  alternates (every language the page exists in, `x-default` = English) on both the English and the translated
  copies; long-tail pages (projects, rail projects, state and city roads) and the builder pages stay single-language
  URLs with no hreflang. The NH pages and the state & city roads hub and lists have translated copies since
  01-Dec-2026.

## Sitemaps

`scripts/sitemap.mjs` runs at the end of `npm run build` and writes `out/sitemap.xml` (the index) and
`out/sitemaps/{highway-projects,corridors,rail-projects,metro-lines,state-city-roads,pages}.xml`, and one
`out/sitemaps/<lang>.xml` per other language in the build. A file is split before 45,000
addresses or 45 MB. A page is listed only when its built HTML names itself as canonical and is not `noindex`.

`lastmod` comes from `scripts/prepare-seo.mjs`: the latest of the day the record first appeared on the site, each
change the backend recorded for it, and any dated fact after that. The data-pull date alone is not a change. List
and index pages, rebuilt from every pull, carry the data date.

## Reaching every page without JavaScript

The map, the search box and the rail and tender lists are drawn in the browser, so they give a crawler nothing to
follow. These static pages do, as ordinary links:

| Address | Lists |
|---|---|
| `/highways/` | every state, every NH number with a project (404 pages; `NH_MIN = 1` in `scripts/prepare-seo.mjs`) and, folded, every other NH in MoRTH's lists (307 with no project record), every corridor |
| `/state/`, `/state/<state>/` | the state hubs (35): one state's highways, expressways and corridors, state and city roads, rail, metro and live tenders with counts, what is late (longest first), what changed lately, its NH numbers (and, under them, the NHs MoRTH's lists run through the state that no project of the state names) and its busiest tender districts |
| `/highways/<state>/` | every highway project in the state, under its NH number |
| `/highways/nh-<n>/` | every project on that NH, under its state; MoRTH's route, length and states for it; the live tenders that name it (an NH with no project record: those alone) |
| `/rail/<state>/`, `/rail/other/` | every rail project in the state; "other" = no state in the sources |
| `/highways/state-roads/` | every state with state highway or city road records (the searchable list is drawn in the browser) |
| `/highways/state-roads/<state>/` | every state highway and city road record of the state (`/s/<id>/`), by status |
| `/glossary/` | every word the site explains, each with its own anchor (`#term-epc`) |
| `/agencies/` | every agency page (`/agency/<slug>/`, 38 on 30-Nov-2026): NHAI, NHIDCL, the state road bodies with 20 or more records, the metro corporations, the rail bodies |
| `/builders/` | every builder page (`/builder/<slug>/`, 213 on 30-Nov-2026), most contracts first (the first 50 open, the rest folded as plain links) |

The footer of every page links `/highways/`, `/agencies/` and `/builders/`; `/rail/` links each state. Every page is at most 3 clicks from home.

File budget: a page is 1 file (its `index.html`). The export ships no navigation payloads: every in-site link is a
plain anchor (`app/src/components/link.tsx`) and `scripts/postbuild.mjs` removes Next's `index.txt` and
`__next.*.txt` files, so the browser loads each page whole (its own back / forward cache and scroll restoration do
the rest). Cloudflare Pages allows 20,000 files per deployment; the build prints the count and fails above the
limit, and `npm run seo:audit` fails above `FILE_BUDGET` (17,500; 16,500 until 01-Dec-2026) or if a payload file is back. Do not bring
`next/link` back for in-site links: it would ask for the files that are no longer there. 28-Nov-2026: 14,975 files (6,490 pages, 2,359 share images). 30-Nov-2026, with the per-project files in R2 ([r2.md](r2.md)) and the 307 NH pages of NHs no project record names: 11,369 files on Pages, all 597 translation candidates in each of the six languages still built. 30-Nov-2026, with the agency and builder pages (2 hubs, 38 agency pages translated into all six languages, 221 builder pages in English): 11,869 files on Pages, 636 translated pages per language. 01-Dec-2026, with the 711 NH pages and the state & city roads hub and its 24 lists in all six languages (no new share images: a translated page uses its English page's card): 16,359 files on Pages (11,915 the day before), 1,372 translated pages per language. If the data grows, the
next places to save are the per-project share images (`out/og/`, one per highway project) and `NH_MIN` in
`scripts/prepare-seo.mjs`.

Share images: 2,359 PNGs, 1200×630, 28 KB on average (largest 53 KB), 71 MB in all; unchanged cards come from
`.cache/og/` in under a second, a full re-render takes about 4 minutes. Kept as they are: each shows the page's own
name, status and line on the map, and `og:image` is an absolute address.

## IndexNow

`app/public/<key>.txt` is the key file (served at the site root). `scripts/indexnow.mjs` runs in `scripts/daily.sh`
after a successful deploy: it reads the built sitemap (since the deploy moved to GitHub Actions, the live one, which
`daily.sh` downloads into `data/indexnow/live/` once the workflow has deployed; `docs/deploy.md`), compares each record page's `lastmod` with
`data/indexnow/last.json`, and posts the changed addresses (plus `/` and `/changes/`) to `api.indexnow.org`; the
first run sends every page once. It checks that the key file is live first, never fails the daily job, and has
`--dry-run` and `--all`. Bing, Yandex, Seznam and Naver read IndexNow; Google does not.

## Checks

`npm run seo:audit` reads the built `out/` and fails if any page lacks exactly one `<h1>`, a unique title, a
description (160 or fewer characters, not shared), a self canonical, cards with an image file that exists, JSON-LD
that parses with a breadcrumb of real pages, a sitemap line, or a plain link from another page. Report:
`app/seo-audit-out/report.txt`.

## What people search, and the page that answers

| Search | Page type | Example |
|---|---|---|
| "Delhi Mumbai Expressway status", "when will Vadodara Mumbai expressway open" | corridor `/c/<slug>/` | `/c/delhi-mumbai-expressway/` |
| "<road> package 3 status", "<town> bypass work", a contractor's stretch | highway project `/p/<id>/` | `/p/nhai-n-05032-01001-ts/` |
| "NH 47 work status", "NH 48 projects" | NH list `/highways/nh-<n>/` | `/highways/nh-47/` |
| "NH 913 route", "which states does NH 702 pass through", "NH 309A tender" | NH page `/highways/nh-<n>/` (MoRTH's list, live tenders) | `/highways/nh-309a/` |
| "Gujarat highway projects", "national highway projects in <state>" | state list `/highways/<state>/` | `/highways/gujarat/` |
| "Bengaluru metro purple line status", "<line> opening date" | metro line `/m/<id>/` | `/m/metro-bmrcl-purple-line/` |
| "Bengaluru metro status", "metro in <city>" | metro city `/metro/<city>/` | `/metro/bengaluru/` |
| "Mumbai Ahmedabad bullet train progress", "<A>–<B> new line status" | rail project `/r/<id>/` | `/r/hsr-nhsrcl-mumbai-ahmedabad-hsr/` |
| "railway projects in <state>" | rail state list `/rail/<state>/` | `/rail/gujarat/` |
| "<state> road tenders", "NHAI tenders <state>" | tender state `/tenders/<state>/` | `/tenders/gujarat/` |
| "NHAI projects", "NHAI delayed projects", "<metro corporation> projects" | agency `/agency/<slug>/` | `/agency/nhai/` |
| "<builder> projects", "<builder> NHAI projects list", "road contractors in India" | builder `/builder/<slug>/`, `/builders/` | `/builder/dilip-buildcon/` |
| "highway project delays India", the site's name | home `/` | |
| "metro projects in India", "rail projects in India" | `/metro/`, `/rail/` | |

Other languages: see [i18n/site.md](i18n/site.md) (one sitemap per language, `sitemaps/<lang>.xml`; share images stay
English).

## Speed (measured locally, 28-Nov-2026)

Lighthouse 13, phone profile with the throttling really applied (`--throttling-method=devtools`: slow 4G, 4x slower
CPU), median of 3 runs, against a local server that gzips like Cloudflare. "Before" is the build that was live on
28-Nov evening; "after" has the summaries, hubs, related links and the consent banner.

| Page | LCP before → after | CLS before → after | TBT before → after |
|---|---|---|---|
| `/` | 1.4 s → 1.4 s | 0.049 → 0.055 | 44 ms → 52 ms |
| `/p/nhai-n-04007-06001-mh/` | 1.4 s → 1.4 s | 0.002 → 0.002 | 45 ms → 47 ms |
| `/c/delhi-mumbai-expressway/` (largest page) | 1.4 s → 1.4 s | 0.019 → 0.019 | 54 ms → 57 ms |
| `/highways/maharashtra/` (largest list) | 1.5 s → 1.4 s | 0.017 → 0.017 | 104 ms → 108 ms |

Performance score 99 to 100 on all four, before and after: the pages were already fast, and the new content cost
nothing measurable.

What was tried and what stayed:

- **Cache headers** (`app/public/_headers`): `/_next/static/*` a year, immutable (hashed names); data, map and
  share-image files a few minutes to a day with `stale-while-revalidate`; HTML always revalidated. Pages' default
  had every file asked for again on every visit. Not visible in a first-visit lab run; it helps the second page.
- **Font preload: tried, measured, removed.** Preloading Barlow 400 and 600 made first paint and LCP 0.2 s slower on
  both pages tested (1.4 s → 1.6 s): the fonts compete with the stylesheet on a slow line, and they already swap in
  over width-matched fallback faces without moving anything.
- **Consent banner**: it is in the page's HTML and painted with the first frame. Drawn after the scripts ran it
  became the "largest paint" on list pages and pushed LCP to about 3 s in a simulated run.
- **Map**: MapLibre (about 580 KB gzip) is already loaded on its own, after the page is drawn, and the map box has a
  fixed height; blocking time stays near 50 ms. Left as it is.
- Lighthouse's default simulated throttling gave LCP anywhere from 1.1 s to 3.7 s for the same page and the same
  element (the `<h1>`); use the applied throttling above when comparing.

## Open points

- About half of every page's HTML is Next's copy of the same content for client navigation; the Delhi–Mumbai page
  is the outlier (about 620 KB raw, 67 KB gzip).
- City pages that bring a city's metro lines and city roads together were not built: 52 city road records in all,
  too few per city to make a page with content of its own. `/metro/<city>/` stays the city page.
- Share images are one per highway project (2,359 files). If the file budget gets tight, the 1,400-odd projects that
  are done or have no status could share one card per status.
- Translation: see the list of what is not translation-ready in the hand-over report of 28-Nov-2026; `en.json` holds
  every sentence added in this round, with named parameters, and lists go through `list()` in `src/i18n/index.ts`.
