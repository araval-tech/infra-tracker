# Navigation on the living map

Written 01-Dec-2026 with wave 1 of the motion redesign (branch `redesign/motion`). How "one living map" works on a
static export that must stay on the Cloudflare Pages **free plan**.

## The constraint

- Pages free plan: at most **20,000 files** per deploy (the build's own guard, `seo-audit.mjs`, fails at 17,500, 16,500 until
  01-Dec-2026, and `prepare-i18n.mjs` shares the room under it between the languages). After the R2 offload the deploy is ~11,900
  files (30-Nov-2026).
- Next's client-side navigation needs each page's flight payload (`index.txt`, `__next.*.txt`): one more file per
  page, ~10,900 more. `scripts/postbuild.mjs` deletes them and every in-site link is a plain anchor
  (`src/components/link.tsx`). **That stays.** The living map does not use Next's router or `<Link>` prefetch to move
  between pages.
- Pages Functions free plan: 100,000 requests a day. `functions/_middleware.js` runs in front of the site; nothing
  the living map does adds a request through it per frame or per tile.

## The design: three layers of continuity

### 1. Cross-document view transitions (every same-origin navigation)

`@view-transition { navigation: auto; }` in `src/app/living.css`. Browsers without support navigate normally.

Since the shell wave (`shell.md`) every page is a sheet over the map's stage under one top bar; the names below are
what moves, from the bottom layer up (`::view-transition-group` z-index in `living.css`):

| name | element | when | what it does |
|---|---|---|---|
| `root` | the rest of the page: the sheet and its content | always | the old page goes out 12 px up and fades, the new comes in from 12 px below |
| `map` | the map box (`.map-wrap`, the shell's one map) | always (the old page's on a phone drops it while the sheet covers the map) | the camera is handed over (below); the picture crossfades in place. It lies above `root`, so on wide screens the sheet's shape is cut out of it (`clip-path` polygon, even-odd, its corners following `--r-sheet`) and on phones the sheet's lap |
| `map-ui-1` … (class `map-ui`) | the stage page's map overlays (the slot's own children: legends, chips, the time machine) | wide stage pages, set at `pageswap` / `pagereveal` only | crossfade in place, above the map's picture |
| `page-title` | the new page's `h1` (`.f-title h1`, `.proj-title h1`); on the old page, the title of the card, list row or result that was clicked (`data-vt-title`; list rows in `frame/rows.tsx` carry it) | always | the clicked title morphs into the page's title (the old page's own h1 lets go of the name meanwhile: `html.vt-title`) |
| `site-head`, `tab-bar` | the top bar; the phone tab bar | always | stay put |
| `sec-pill` | the current section's filled pill (from `html[data-sec]`, set before paint) | always | slides from the old section to the new one |
| `seg-highways` … `seg-firms` | each section's name in the switcher / tab bar | always | crossfade above the sliding pill, so the pill passes under the words |

The overlay names are given only for the transition (`lib/vt-script.ts` sets them at `pageswap` / `pagereveal` and
clears them when it ends or on a back/forward-cache restore). Neither the sheet nor the slot is ever named: both hold
the map in the DOM, and in Chromium a named ancestor leaves the map's own picture blank (checked frame by frame with a
CDP screencast, 01-Dec-2026); a name also makes its element a stacking context, and the stage page's map must stay
behind the sheet (z-index -1 in the root's back layer).

The theme switch (Night | Field Atlas) is a same-document transition: `html.theme-vt` takes every name off, so the
page is one picture and the new theme is revealed in a circle from the switch.

- The old page names only the clicked title (`src/lib/vt-script.ts`, a capture-phase click listener inlined in
  `<head>`: elements with `data-vt-title`, or the element a link names in `data-vt-title-from`). Two elements with
  one name would cancel the transition, so the mark is cleared first and on `pageshow` from the back/forward cache.
- The NH-yellow cap wipes once under the top bar when arriving on an item's page (`/p/`, `/c/`, `/m/`, `/r/`) from
  any other page (`pagereveal` adds `html.cap-wipe`), and across the top of an in-page panel as it opens. Nowhere
  else.
- The low tier skips view transitions (`pageswap` / `pagereveal` call `skipTransition()`): each costs two full-page
  snapshots. Reduced motion turns their animations off (CSS).

### 2. The camera is handed over (every page with a map)

On the shell the map runs full bleed under the sheet and the bar on wide screens: the shell gives the map that
covered part as MapLibre's own padding (`map.setPadding`, `stage` in `india-map.tsx`), so the saved centre and every
fit and flight (the shell's, and the pages' own `cameraForBounds` / `flyTo`) refer to the part left in view.


`src/lib/camera.ts`. On `pagehide` the map saves its camera (centre, zoom, bearing, pitch) in sessionStorage. The next
page's map (`india-map.tsx`) is created **at** that camera when it is fresh (30 minutes) and from another page, then
flies to its own view (`opening: 'return'`, 1.3 s; a jump under reduced motion). Project and overlay maps skip their
"India first" pause when there is a hand-over and fly straight to the route. The map's first frame needs only the
style and our own sources (the basemap PMTiles, `d/lines.json`); nothing blocks on the tier probe except on devices
that look high-tier (a ~200 ms frame probe, once per tab).

The tier (`kch:tier`) and the opening shot (`kch:opening`, once per tab) are in sessionStorage too; the theme is in
localStorage as before.

### 3. In-page panels for map-centric moves (the home page)

`src/components/shell/`:

- `map-shell.tsx`: `MapShell` sits in both layouts (`app/(en)/layout.tsx`, `app/[lang]/layout.l10n.tsx`) and owns
  the page's one map. A page asks for it with `<MapSlot/>` (where it appears) and `useMapIntent({...})` (what it
  shows). A page with a slot is a stage page (`shell.md`): wherever the slot sits in the page, CSS fixes it behind
  the sheet; the page need not do anything else.
- `panel.tsx`: tapping a route on the map, or choosing a project, corridor, metro line or rail project in search
  (the page's own box, or the bar's search dialog on a stage page), opens its panel over the page (in the sheet's
  place on wide screens; a bottom sheet above the tab bar on phones, with the map's band lifted over the page's sheet) and `history.pushState`s the
  item's real address (`/p/<id>/`, `/c/<slug>/`, `/m/<id>/`, `/r/<id>/`; the language's copy via `t.href`). Back and
  forward restore the panel or close it; the map flies to the item and lights it, and goes back to the page's view
  on close. A reload or a direct visit of that address gets the full static page, so search engines see exactly what
  they saw before. "Open the full page" is a plain link (a full load with the view transitions above).
- Panel data: the panel shows only what search and cards show (registry data and the status after the verified-event
  rules, from `d/search.json`, which search loads anyway), plus the route from `d/lines.json` / `d/metro.json` /
  `d/rail.json` and corridor boxes from `d/shell.json`. It does **not** fetch `/data/projects/<id>.json`: those files
  carry unverified matches (the evidence rule: nothing unverified above the event log) and are served from R2 through
  Pages Functions, so each would cost a Functions request.
- Next's App Router wraps `history.pushState` and handles `popstate`: entries the panel pushes carry Next's own state
  (it copies `__NA` and the tree), so back / forward restore the same page tree without a reload or a payload fetch.
  Checked with Playwright: open → back → forward, no `index.txt` requests.
- Records with no page of their own (`page: 0`) open their panel without changing the address. Stations and state
  roads keep the small card next to the point.

### Wave 2: building a page type on the shell

```tsx
'use client';
import {MapSlot, useMapIntent, useShell} from '@/components/shell/map-shell';

function CorridorView({bbox, ids, overlay}) {
  useMapIntent({
    camera: {bounds: bbox},          // or 'india'
    highlight: ids,                  // line ids lit on the national picture
    layers: {roads: true, expressways: true, metro: false, rail: false, fast: false},
    approx: 'show',                  // approximate routes dashed + faded (corridor and project pages)
    opening: 'none',                 // only the home page plays the visit's opening shot
    map: {variant: 'project', overlay, onOverlayPick: (id) => ...},   // anything else IndiaMap takes
  });
  return <MapSlot className="proj-map" />;   // where the map sits; CSS sizes it
}
```

`useShell()` gives `panel.open({kind, id}, {page: 1})` (`page: 1` when the item has its own page: its address is
pushed; `0` or omitted: the panel shows without changing the address), `panel.close()`, `api()` (the map's `fit`,
`replay`, `setTime`, `shell`) and `tier()`. `useOpenPanel()` reads the panel that is open. Server pages can declare a plain-data intent with `<MapIntentDecl intent={...}/>`.

## File-count impact

Measured on the full build of 01-Dec-2026, built as the daily job builds it (`SITE_URL=https://kaamchaluhai.in
SITE_INDEXABLE=1 NEXT_PUBLIC_LOCALES=en,hi,bn,mr,te,ta,gu npm run build`), with `scripts/seo-audit.mjs` (every check
passes):

| | files |
|---|---|
| Navigation payloads (`index.txt`, `__next.*.txt`) | 0 (54,350 deleted by `postbuild.mjs`, as before) |
| New data files | +2: `d/shell.json` (44 KB, 17 KB gzip), `d/india-mask.json` (39 KB; fetched on the high tier only) |
| JS chunks (`_next/`) | +2 (143 against 141 in the live export) |
| **Pages files (export minus the R2 folders)** | **11,868** (export 19,463, of which 7,595 in R2) |
| Translated pages | 636 in each of the six languages, as before |

So the shell costs four files. The Pages count stays under the build's own 16,500 guard and the free plan's 20,000.

### After the merge with the live site (wave 3, 01-Dec-2026, branch `redesign/w3-live`)

The live site's working tree (snapshot `live/main-snapshot-20261201`) is merged in: its tender details
(`data/tenders/d/`, 21,839 files) are offloaded to R2 by its own `scripts/offload.mjs`, as on the live site. Built as
the daily job builds it, with the live export of 01-Dec-2026 (contract 2.22):

| | merged build | live (01-Dec-2026 export) |
|---|---|---|
| export | 41,349 files | 41,303 |
| R2 (`data/projects` 4,245, `data/rail/projects` 989, `data/tenders/d` 21,839, `og` 2,361) | 29,434 | 29,434 |
| **Pages files** | **11,915** | 11,869 |
| of which JS chunks (`_next/`) | 189 | 145 |
| `d/` data files | 13 (`shell.json`, `india-mask.json` added) | 11 |
| pages / sitemap URLs | 10,872 / 10,556 | the same sets |

The redesign's own data files stay on Pages: `d/shell.json` and `d/india-mask.json` are fetched by the browser from the
static site (no Functions request); `.data/w2p.json` and the hubs' `.data/` files are build inputs, never deployed.
The Pages count stays under the build's own 16,500 guard and the free plan's 20,000.
