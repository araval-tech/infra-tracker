# The outer shell

01-Dec-2026, the shell wave of the living map (branch `redesign/w2-shell`). Every page now sits in the frame of the
approved concept (`infra-tracker-motion/concepts/living-map/`): the map is the stage, the page is a sheet over it, and
one slim bar runs across the top. How pages move between each other: `navigation.md`.

## The parts

| part | where | what it is |
|---|---|---|
| top bar | `components/chrome.tsx` (`SiteHeader`), `app/shell.css` | the milestone stone (`StoneMark`, kilometre 0) and the wordmark; the section switcher (Highways · Metro · Rail · Tenders · Builders) with the current section a filled pill; search; the language menu and Night \| Field Atlas (+ match device); a 2 px hairline under it |
| bar islands | `components/shell/bar.tsx` | `SearchButton` (and the `/` shortcut), `ThemeSwitch`, `BarTools` (the compact control below 1024 px). The search dialog's code (`shell/search-dialog.tsx`) loads on first open, or when the button is pointed at or focused |
| phone tab bar | `chrome.tsx` (the same `Sections` list), `shell.css` | ≤ 720 px: the sections at the bottom, icon + short name (`w2s.tab.*`), 44 px+ targets, safe-area insets; the top bar keeps the stone, search and the compact control |
| sheet | `components/frame/frame.css` (every `PageFrame` page), `app/living.css` (home) | the page's content: one panel-surface card |
| stage | the page's `MapSlot` / `FrameMap`, placed by the same CSS | the shell's one map, fixed behind the sheet |
| colophon | `chrome.tsx` (`SiteFooter`) | the old footer as a strip at the end of the sheet: the independence line, a "Data as of <date>" pill, About, Glossary, Agencies, Builders, Report a mistake (this page's form or About's), Privacy, Cookie settings (with GA). Still a `<footer>` |

The two firm lists share one place in the switcher: "Builders" links `/builders/` (which links the agencies) and is
lit on `/builders/`, `/builder/…`, `/agencies/` and `/agency/…`. About left the bar: it is in the colophon and in the
compact control.

## Stage pages and reading pages

A page is a **stage page** when it renders the living map anywhere: CSS finds it with
`.frame:has(.map-slot, .f-map, .w2-mapcol)` (and the home page's `.lm-home`), so no page passes anything new and the
2A pages fitted without edits. The markers are in the server HTML, within the first ~24 KB of every such page, so the
layout is known at first paint (`.w2-mapcol` counts because the highways hub makes its map slot only after hydration,
on wide screens).

| | wide (≥ 1024 px) | narrower |
|---|---|---|
| stage page | the sheet floats at the left (`--sheet-w`: 42vw, 440–580 px), inset 16 px, under the bar, **with its own scroll** (named scroll timeline `--sheet`). The map's box runs full bleed under the sheet and the bar; the slot (the page's legends, chips, the time machine, the zoom stack) covers the part left in view | the map keeps a band at the top (`--band`: 46svh; 53svh on home, where the consent banner must stay clear of the search box; 58svh on a metro line, so its stations get names); the sheet starts under it with a grab handle and rises over it as the window scrolls (no script). The map runs on 18 px under the sheet's rounded lap (its overlays and credits stay above it). An open panel lifts the band over the sheet (`html[data-panel-open]`) |
| reading page (tenders, builders, agencies, changes, glossary, about, privacy, 404, the state and highways indexes on phones, …) | a wide centred sheet (up to 1180 px of content) over a faint survey grid and, in Field Atlas, the contour lines (`.frame::before`, CSS only, no WebGL); the window scrolls | the same sheet, full width |

The highways hub (`/highways/`) shows its map on wide screens only (2A's choice), so it is a stage page there and a
reading page on phones.

The map's credits (OSM / ODbL, GeoNames, Survey of India) keep a strip of their own at the foot of the stage
(`--credit-h`: 40 px on wide screens, two lines at most within the part of the map in view; 30 px for the (i) button
below 1024 px). The slot ends above it, so every overlay a page puts on the map (legends, the corridor's summary,
the time machine, the trains' control) sits clear of the credits; the map itself runs on under the strip, and the
strip is part of the map's padding.

On phones (≤ 720 px) the overlays a page puts on the band keep to **one row** each, so the band stays a map: the
home layer chips and the legends (metro, rail, corridor, project) scroll sideways with a fade at the edge that has
more (touch, or Tab to a chip; each chip stays 44 px tall; the fade follows the row's scroll position, CSS only); the
corridor's summary is one row (the count over the cost, beside the flight's button); the time machine waits as one
compact card (Play and "Today"), and its invitation shows only once it plays (it is still read out). The rules are in
`app/shell.css` ("phones: the map's band stays a map"). The metro and rail maps (`transit/transit-map.tsx`) go
further: their key folds into one Key button whose list opens under it (with the trains' note), the trains keep only
their pause / play button, and the credits stay behind the (i) button.

Those maps also have a full-screen button under the zoom (`transit/full-screen.ts`): the map's box fills the window,
the sheet, the bars, the consent banner and any panel are hidden (`html[data-map-full]`, `transit/transit.css`), and
Close, Esc or Back end it. It is in the URL as `?map=full` (a reload or a shared link opens the map full screen). CSS,
not the Fullscreen API, which iOS Safari lacks for an element.

Until a stage page's map arrives the stage shows the survey-grid backdrop (the highways hub makes its map only once
the page runs, on wide screens: its map's box then fades in over the grid).

Inside a wide stage sheet the pages' own two-column layouts (`.sh-page`, `.w2-live`, `.w2t-hub`, `.f-split`), the
four-across fact tiles and the five-column list rows fold to one column (frame.css), as they do on a phone.

### Why the map is at z-index -1, and the rules that keep it there

The map element stays where the page put it (inside the sheet's DOM), fixed and drawn in the root's back layer
(`z-index: -1`), so it paints under the sheet's surface and, on phones, the sheet covers it as it scrolls. That only
holds while nothing between the map and the root makes a stacking context or a containing block:

- the wrappers pages put around their maps are flattened on stage pages (`display: contents`, or static);
- the sheet has no `transform`, `filter`, `contain`, `will-change` or `view-transition-name`;
- `html` has no background (the body's ground colour paints the canvas, under the map);
- `body { pointer-events: none }` with `body > * { pointer-events: auto }`: the body's own box would otherwise take
  every tap meant for the map behind it.

Below 1024 px the sheet can cover the map's band. Anything that asks the reader to watch the map calls
`revealMap()` (`map-shell.tsx`): the sheet comes back to rest (the window to its top) and the camera moves once the
band is in view: the corridor's "Fly the route" and its Roadbook pins. The corridor's once-per-tab flight does not
move the page: it waits until the band is in view. (`/metro/` and `/rail/` "show on map" reach the same rest through
a scroll margin on their map's wrapper; a state hub's row pin opens its panel, which lifts the band over the sheet.)

The wide sheet scrolls by itself, so the window never does there: with nothing focused, Page Up / Down, Space, the
arrows and Home / End scroll the sheet (`useSheetKeys`, `shell/bar.tsx`); a click or Tab inside it works natively.

### Camera

`map-shell.tsx` measures how far the map's box runs past the slot on each side (the sheet and the bar on wide
screens, the sheet's lap on phones) and gives it to the map as `stage`. `india-map.tsx` makes that MapLibre's own
transform padding (`map.setPadding`), so every camera move lands in the visible part: the shell's fits and flights,
and the pages' own `cameraForBounds` / `flyTo` / `easeTo` (the metro framing, the corridor fly-through) alike. Tapped
cards keep to the visible part, and the west edge of the camera's box opens up as it does for a left panel.

## Motion

- **Section pill**: the active `.seg-pill` is named `sec-pill`; each section name is its own picture
  (`seg-highways`…), so the pill slides under the words from the old section to the new one.
- **Bar and tab bar**: named `site-head` and `tab-bar`, they stay put across pages.
- **Sheet**: the page (`root`) goes 12 px up and out as the new one comes in. The map's picture lies above it, with
  the sheet's shape cut out on wide screens (a polygon whose corners follow the sheet's radius in 15-degree steps);
  the map's overlays get names for the transition only. The sheet is
  never named (see `navigation.md`: a named ancestor blanks the map's picture).
- **Hairline**: the sheet's (or the window's) reading progress, a CSS scroll-driven animation; while the map arrives
  (the opening shot, or the flight from the last page's camera) it fills over that time (`html[data-opening]`).
- **Condense**: on wide screens the bar's surface and contents tighten a little over the first 120 px of scroll
  (transforms only, scroll-driven).
- **Theme**: Night | Field Atlas switches with a circular reveal from the switch (`document.startViewTransition`, the
  whole page as one picture; the maps repaint inside the update so the new picture already has the new colours).
  Every theme listener (`map/india-map.tsx`, `transit/fx.ts`, `w2p/map-hooks.ts` `onThemeChange`) repaints at once
  for the switch's `themechange` event (`detail.sync`) and on the next frame for the system's own switch. The map's
  repaint is not gated on `map.isStyleLoaded()`: that is false whenever any source is loading (the metro trains
  rewrite theirs many times a second, terrain tiles stream in), and a switch then left the ground, land and relief in
  the old theme while the DOM labels followed. Only a style not yet in refuses a paint change; then it retries.
  With terrain on (high tier) MapLibre drapes the flat layers from cached tile textures that a paint change alone
  never redraws; the map's `touchRef` sets a throwaway feature state on the mask after a change, and now keeps doing
  so each frame while the colours fade (300 ms) and once after. Redrawn only once, an idle map (trains paused,
  flight and opening over) kept the first frame of the fade: a switch to Night left the ground cream.
  ui-audit's `shell` group switches the theme live both ways on the home page, a metro city (high and mid tier), a
  corridor, a project, a state and a rail state, first while the map moves and again once it has drawn no frame for
  1.5 s, and checks the canvas pixels, the map's own paint and the label colours (a flat terrain tile is served
  locally so the high tier's drape is on).
- **Key facts** count up once as they come into view (`frame/facts-count.tsx`, over the number already in the HTML;
  dates and years are left alone).
- Reduced motion: none of the above moves; the low tier: no view transitions, no condense, no count-ups, no theme
  reveal, no frosting. The bar's frosting (`backdrop-filter`) is on the high tier only and never on the sheet. Both bars read as solid: opaque below the high tier (`--bar-solid`, `--tab-solid`), and
  on the high tier frosted under a surface of 0.98 (ui-audit `auditBars` photographs each bar over scrolled text).

## The live site's features on the shell (wave 3)

Merged from the live site on 01-Dec-2026 (branch `redesign/w3-live`); the shell's structure stays, the features and
data rules are the live site's.

- **Home modes** (Highways | Metro | Rail | All, `?mode=`; `?show=` alone still opens the mode it belongs to): the
  switch is the first control in the map's chip row, so the mode and its own layer chips read as one control (Highways:
  roads, expressways, Maintenance (off by default), state & city roads; Metro: metro; Rail: rail, fast trains; All:
  every chip). The sheet's headline (`[data-slot="headline"]`), the colour key and the note under the map follow the
  mode; the time machine replays highways, so it shows in Highways and All only. A search pick switches to its mode
  (a place keeps it). The filled pill slides under the option picked (measured: options are as wide as their words);
  on phones the options are 44 px tall and the row scrolls sideways like the chips. On wide screens the top row
  takes one to three rows (All: three in English); its height is measured and the map frames India below it
  (`topClear`, read only when the map frames something, so chips re-wrapping under an opening panel never move the
  camera; the zoom-out floor and the north bound follow it). A mode change re-frames the map once (`refitKey`) unless
  the reader has moved it. A focused chip or option is scrolled wholly into the row.
- **Metro cities** (Metro mode below zoom 8, `india-map.tsx` `cityLayout`): one marker per city (cities within ~45 km
  are one), and on the full-bleed map, where India is drawn smaller than in the old boxed map, cities whose circles
  would touch at the zoom on screen share one marker (laid out again when a move ends, and every 0.15 of a zoom step
  while a zoom runs, so they never overlap mid-flight). A marker for one city zooms to
  its lines (zoom 8.6+); a marker for several zooms in until they part. Markers are 34–52 px, the red share is the
  lines past their target, the name beside them comes from the label layer.
- **Tender details**: every tender row's Details toggle opens in place on the reading pages (`/tenders/`, a state's
  tenders) and in the sheets of stage pages (an NH page's tenders); the share page `/tenders/t/?id=` is a reading
  page, English only, noindex.
- **Stretch groups** (contract 2.22): one drawn line per stretch. A tapped line's in-page panel lists the other
  contracts on its stretch (or names the line a record is drawn as) and the camera finds a grouped record's line
  through its lead; the project page lists them too.
- **Construction-only counts** (`lib/status.ts` isBuilding / isLate): the home headline and the time machine's set
  (217 of 339 on 01-Dec-2026), the state hubs' list and strip, the highways lists, the corridor pages (works packages
  are construction contracts: a maintenance or safety contract on the road is named apart and never "being built" or
  "late") and the w2p opening window.

## Strings

New strings are in the `w2s` block at the end of each `app/src/i18n/*.json` (all seven languages): the short section
names for the switcher and the tab bar, the search button and dialog, Night / Field Atlas, the compact control's
name, the colophon's date pill and its link list's name.
