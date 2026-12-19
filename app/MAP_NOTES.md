# Map notes

## What the map is drawn from

The map uses no third-party basemap and no tile service. Every layer comes from an official source, from
OpenStreetMap through our own files, or from the project data:

| Layer | Source | Notes |
|---|---|---|
| India land and outline (international boundary and coastline) | Survey of India, *Outline of India* (`Outline_of_India.zip`, sha256 `bf48477f…`) | The **only** layer that depicts India's international boundary or coast. |
| State and UT lines | NHAI Data Lake `tbl_india_state_boundary` (backend export `public/data/geo/states.geojson`) | Only edges shared by two states are kept, then clipped 2 km inside the SoI polygon, so no non-SoI line touches or duplicates the international boundary. Each edge carries the two states it separates (`a`, `b`). |
| City and town names | GeoNames (CC BY 4.0), via the backend's `public/data/geo/places.geojson` → `public/d/places.json` | 2,968 places: capitals, district headquarters and towns of 20,000+. Labels only; never a boundary. |
| NHAI project routes | NHAI Data Lake `upc_based_allignment_of_nhai_projects`, else `adv_upc_wise_alignments_layers` where that alignment fits the record (backend export) | Simplified for the national view into `public/d/lines.json`; each project page carries its own detailed route. |
| MoRTH and NHIDCL routes | Backend `public/data/geo/routes.pmtiles` (layers `morth`, `nhidcl`) | A separate layer labelled "Older records", **off by default**: these records were last updated 2016–18. |
| Metro and RRTS lines (2.4) | Backend `public/data/geo/metro.geojson` and `geo/metro-stations.geojson`: OpenStreetMap route relations (`route=subway / light_rail / monorail`, the Namo Bharat train routes) and metro ways under construction (**© OpenStreetMap contributors**; this derived layer is licensed **ODbL**) | Property `route`: `osm` = mapped route; `approximate` = only construction ways, or a length far from the official one (draw it so it looks approximate, e.g. dashed). Lines with no OSM geometry (`route: "none"`, 43 of 101 on 09-Nov-2026) are **not drawn**; their pages say so. Credit "© OpenStreetMap contributors" in the attribution control whenever metro lines or stations are shown. Never a boundary. |
| Fast trains (2.7) | `d/fast.json`, written by `scripts/prepare-data.mjs` from the rail export's `cat: "fast"` lines (`geo/rail.geojson`) and the metro export's (`geo/metro.geojson`, `geo/metro-stations.geojson`) (**© OpenStreetMap contributors, ODbL**) | The Mumbai–Ahmedabad HSR and the Delhi–Meerut Namo Bharat, drawn as the railway symbol; a station shared with a metro line stays in the metro layer. Never a boundary. |
| Rail lines (2.3) | Backend `public/data/geo/rail.geojson`: OpenStreetMap ways (**© OpenStreetMap contributors, ODbL**) where a corridor is mapped, else **approximate** straight lines through the stations named in the project (station points from OSM, or GeoNames RSTN, CC BY 4.0) | Every feature has `approximate`; approximate lines must look approximate (e.g. dashed) and never stand in for the alignment. Credit "© OpenStreetMap contributors" in the attribution control whenever rail lines are shown. Never a boundary. |

| Detail basemap: roads, railways, rivers, lakes, towns (19-Dec-2026) | `public/data/geo/detail.pmtiles` (backend `tracker basemap build`, `basemap.py`): OpenStreetMap through the national context (**© OpenStreetMap contributors, ODbL**), clipped to the SoI land widened by 1 km | Zoom 5-10 (overzoomed past 10), about 17 MiB, read by range requests, under the state lines and the tracked lines (`components/map/detail.ts`). Layers `water`, `river`, `rail` (k 0 in use, 1 being built), `road` (k 0 expressway, 1 national highway, 2 state highway, 3 other main road, 4 other road; `r` the number, from zoom 8), `place` (towns and villages from zoom 9 / 10, with names in the site's languages where mapped). Road numbers are MapLibre text in a 4.6 KB cut of Barlow Condensed (`font-faces`, no glyph server); town names go to the DOM labels after the GeoNames places. **Never a boundary**: OSM's administrative boundaries are never read. Not on the low device tier. |

| Approximate highway routes (2.6) | Backend `public/data/geo/approx.geojson` / each card's `route_approx`: straight segments placed by kilometre chainage between neighbouring packages, or between two named end places (GeoNames) | Drawn **only on corridor and project pages**, dashed and faded, with a legend pill and a tooltip ("Approximate line: not the real alignment"). Never on the national map. |

Projects without a published route that fits their record (90 of 1,809 NHAI projects on 02-Dec-2026) are **not drawn**
on the national map. They appear in search and lists, and their pages say the route isn't published. No line is ever invented between places.
A search for an MP seat frames the camera on the seat's centre point (NHAI's `Parliament_Centroid_Points`),
but that point is never drawn as a project.

## Files

- `public/geo/basemap.pmtiles`: vector tiles z2–8 (the source is generalised to 1:16M; the client overzooms), layers
  `land` (SoI polygon) and `states` (internal lines, one feature per pair of neighbouring states with properties
  `kind`, `a`, `b`). About 265 KB, read by HTTP range requests.
- `public/geo/india-lo.geojson`: the same two layers at national resolution, used when the host can't serve ranges.
- `public/data/geo/detail.pmtiles` + `detail.json` (in the data bundle, not in git): the detail basemap above and
  what it was built from (inputs' sha256, tiles and bytes per zoom). Built on the data machine by
  `uv run --frozen --group geo tracker basemap build` from `data/osm/national/context.json.gz` and this folder's
  `basemap.pmtiles` (its zoom-8 SoI land is the clip); the daily run calls it with `--if-changed`. The site asks for
  it only when the build saw it (`NEXT_PUBLIC_DETAIL_MAP`, next.config.ts).
- `public/geo/states.json`: state label points (inside each state, on SoI land) and bounding boxes for search.
- `public/geo/geo-manifest.json`: provenance of every input and output (URLs, sha256, tolerances, licences).
- `public/d/places.json` (~135 KB, ~48 KB gzip): written by `scripts/prepare-data.mjs` from the backend's
  `geo/places.geojson`; columnar, in label priority order, with each place's label zoom, size class and search
  radius. Read lazily by the map labels and by search.
- `scripts/geo/build_basemap.py`: rebuilds the basemap files above. From the repo root:

```bash
uv run --no-project --python 3.13 --with shapely==2.2.0 --with pyproj==3.8.0 --with pyshp==3.1.7 \
  --with pmtiles==3.8.1 --with mapbox-vector-tile==2.2.0 \
  python app/scripts/geo/build_basemap.py --states app/public/data/geo/states.geojson --state-name-prop name
```

The share images (`scripts/og-images.mjs`) draw India from the same SoI land layer.

## Legal

- **India's boundary follows the Survey of India outline** everywhere it appears: the map, the first-paint
  silhouette and the share images. Disputed areas (including Pakistan-occupied Kashmir, Gilgit-Baltistan and
  Aksai Chin) are shown as SoI shows them. No Line of Control or Line of Actual Control is drawn.
- The SoI notice (https://www.surveyofindia.gov.in/documents/ibd-vectorformat.pdf) permits individual, internal,
  educational, research and **website** use, and **no commercial use**. This site is free and non-commercial.
  Any commercial use, sponsorship or paid tier needs SoI permission first.
- Attribution "India outline: Survey of India" sits in the map's attribution control and in the footer.
- Internal state boundaries follow NHAI's layer and are approximate; they stop at least 2 km short of the border
  and coast, so small coastal enclaves (Mahe, Daman, Diu, parts of Puducherry) show few or no lines. The same
  lines (and only these) are drawn on the project page and used for the state highlight: a searched state's
  internal edges get a soft yellow band; its coast and international boundary stay the SoI outline, so no state
  shape is ever traced along the border.
- Place names come from GeoNames (CC BY 4.0). Credit "Places: GeoNames (CC BY 4.0)" is in the map's attribution
  control (folded behind the (i) button on narrow maps), the footer and `THIRD_PARTY_NOTICES.md`. Only places
  GeoNames codes as India are used; no names are added in disputed areas.
- The detail basemap's OpenStreetMap features are clipped to the SoI land widened by 1 km (the 1:16M outline
  leaves some coastal roads and ports in the sea; a 1 km margin keeps them without letting the extract's margin
  beyond a land border in). On 19-Dec-2026, 0.35 % of the roads' and railways' points lay outside the SoI land, 0.22 %
  more than 1 km outside: mostly beyond the land borders with Bangladesh, Bhutan and Nepal, and some port roads of the
  Gulf of Kutch that the outline leaves in the sea. Those are dropped.
  Credit "Roads, railways, water and towns: © OpenStreetMap contributors (ODbL)" in the attribution control.
- No external tile service, key or billing for the map itself. MapLibre GL is self-hosted from `public/vendor/maplibre/`.
  One exception since 01-Dec-2026: on the **high device tier only**, the home page's living map draws relief from the
  public AWS Terrain Tiles (terrarium, SRTM / GMTED2010 / ETOPO1, public domain; credited "Relief: AWS Terrain Tiles
  (SRTM and others)" in the attribution control), requested straight from S3, dimmed outside the SoI outline by a mask
  built from `public/geo/india-lo.geojson`. A DEM draws no boundary. One constant (`src/lib/terrain.ts`) holds the
  source; `docs/redesign/terrain.md` is the plan to self-host an India-only DEM on R2. Low and mid tiers never request it.

## Rendering and motion

The living map (01-Dec-2026, `docs/redesign/`): device tiers (`src/lib/tier.ts`) decide the arrival: low, a flat map
with a short CSS fade; mid, the intro below; high, the globe projection turning to India while hillshade and terrain
rise (`runGlobe` in `india-map.tsx`). Every map hands its camera to the next page (`src/lib/camera.ts`); the next map
starts there and flies to its own view. The home page's time machine draws its own layers (`components/map/timeline.ts`,
feature state on the `projects` source, `promoteId: 'id'`) and hides the status layers while it runs. With terrain on,
MapLibre refreshes its draped layers only on a feature-state change, so every paint / filter / layout change bumps a
throwaway feature state on the mask (`touchRef`), at most once per frame.

- One MapLibre style built in code: background, SoI land fill, state lines (a soft band under a thin dash-dot line,
  plus the highlight band, filtered to one state's edges), the SoI outline, then project layers per status (late on
  top). Colours come from the page's CSS tokens (`--map-state`, `--map-state-band`, `--map-label`, `--map-halo`, …),
  so light and dark themes repaint the map. No route uses a band or a dash-dot pattern, so a boundary never reads
  as a route.
- Zoom: `+` / `−` buttons (44 px, keyboard focus ring, `aria-disabled` at the limits) sit at the top of the map's
  control stack, above "Back to all of India" / replay on the home page and "Show the whole route" on a project
  page. They animate 300 ms, or snap under reduced motion. Limits: from the national view minus 0.6 (or wherever
  the pan bounds fill the map, if higher) up to 12.5; with no street basemap there is nothing more to see past that.
  Wheel, trackpad and double-click zoom work where the map sits beside the text (≥ 1024 px). Where it sits above or
  below the text (phones, tablets) MapLibre's cooperative gestures keep the page scrolling: one finger or a plain
  wheel scrolls the page and shows a short hint; two fingers pan and pinch, ctrl / ⌘ + wheel zooms, and double-tap
  still zooms (a tap waits 280 ms before opening a project card so a double tap doesn't open one first).
- Intro (home): the first-paint SoI silhouette is the outline; the camera settles on India, state lines fade in
  (250 ms), state names and capitals appear (650 ms), then the other cities (950 ms), then routes draw in by status
  from 1.1 s (`line-gradient` on `line-progress`, GeoJSON with `lineMetrics`; dashed statuses fade). Replay runs
  the same sequence. Reduced motion: no camera flights, no fades, no draw-in; everything is there at once.
- Phones get `cooperativeGestures` (see Zoom) so the page still scrolls past the sticky map.

## Labels: state names, cities and towns

Labels are a DOM overlay (`src/components/map/labels.ts`), not a MapLibre symbol layer. MapLibre draws text from
glyph PBFs without complex-script shaping, so Devanagari and Telugu come out with broken conjuncts and misplaced
vowel signs. The browser's own text engine shapes them correctly, so the same renderer serves English now and
Hindi / Telugu later (`LabelLayer.setLocale`). Tested on 08-Nov-2026 with `?labels=hi` / `?labels=te` and sample
names (करीमनगर, కరీంనగర్, जगित्याल, జగిత్యాల, …): conjuncts and vowel signs render correctly in Chromium
(screenshots `indic-*-v2.png`). `?labels=hi|te` is a preview switch: it shows a place's local name where GeoNames
has one (Hindi 535, Telugu 305 places today) and English otherwise. Before an Indic UI ships: self-host Noto Sans
Devanagari / Telugu subsets (labels now fall back to system fonts through `:lang()` rules) and fill the missing
names (e.g. from Wikidata, CC0).

Cost: only labels of the current zoom tier inside the viewport (plus 8 %) get a node (about 30–100); each node is
measured once (sizes survive node recycling; re-measured when web fonts load); every camera frame is arithmetic on
a 64 px grid plus a transform per label, no layout. Hidden nodes are dropped when the camera stops.

Placement, greedy in priority order, each frame:

1. reserved first: the control stack, legend, place pill, data note and attribution; then the dots of capitals,
   1M+ cities, the searched place and the towns on the route, so lesser labels can't cover them;
2. national view (zoom < 7): New Delhi, state names (largest first; centred, or nudged a line up or down), state
   capitals, 1M+ cities, 100k+ cities, towns. From zoom 7 the bigger cities go before the state names;
3. a place tries right, left, above, then below its dot; a label that fits nowhere is hidden with its dot;
4. on a project page labels avoid the selected route where they can (towns on the route may sit on it if that is
   the only place left). The towns within 12 km of the route are emphasised, show a zoom step earlier, and are
   framed with the route when the camera flies in.

Label tiers (zoom from which a place may show; collision decides the rest):

| zoom | places |
|---|---|
| national view | New Delhi, state / UT capitals; cities of 1M+ from zoom 3.6 (so a phone's national view keeps to the capitals) |
| 5 | cities of 500k+ |
| 6 | cities of 100k+ |
| 7.5 | district headquarters, towns of 50k+ |
| 8 | towns of 20k+ |

A dot and a label with a halo in the land colour: national capital a heavy ring, state capitals a ring, cities a
solid dot, towns a small muted dot. State names stay small capitals in `--muted`.

**Metro stations** (`geo/metro-stations.geojson`, 997 stations, OSM / ODbL) are labels too (kind `station`, no dot of
their own: the map draws the station circle). Metro city and line pages show them from zoom 10.5; the home map from
zoom 11.5, while the Metro filter is on. Interchanges go first, then open stations. From zoom 11 a station wins over the
GeoNames towns and cities under 1M (not over capitals or 1M+ cities), so inside a city the station names stand.
Hovering a station shows "name · lines"; tapping it opens a small card listing its lines, each linking to the line's
page (`d/metro.json` stations carry the indices of the lines they serve; city pages merge an interchange's lines into
one dot).

## Layers and overlays (2.6)

- Home (contract 2.7): map filters, a chip bar on the map: **Roads** and **Expressways** (both NHAI routes from
  `d/lines.json`; a feature's `x: 1` marks an expressway package: an access-controlled road by its corridor's kind,
  MoRTH's list of access-controlled corridors, or its own name (contract 2.7, "Map filter categories"); one set of
  status layers, split by a filter clause composed with `['all', …]`), **Rail** (`d/rail.json`:
  Indian Railways works and the DFCs), **Metro** (`d/metro.json`: line geometry, colour, status, approximate flag,
  stations) and **Fast trains** (`d/fast.json`, ~7 KB: the HSR from the rail export, the Namo Bharat RRTS and its
  own stations from the metro export, flagged `cat: "fast"` by the backend; semi-high-speed rail counts but has no
  route yet). All on by default; `?show=` keeps a selection in shared links. Older records (MoRTH / NHIDCL from
  `routes.pmtiles`; off) stay a checkbox in the key column and show only with Roads on. Metro, rail and fast-train
  data load after the intro, and only once their chip is on; rail sits under the highway lines, metro and fast trains
  over them. Hit-testing only queries visible layers and skips hidden categories. Hover shows a line's name and status
  in a tooltip.
- **Tapping a line opens its card next to it** (every map: home, corridor, metro, rail and project pages). The card is
  drawn inside the map by `india-map.tsx` (`popup`, `picked`): on a wide map to the right of the point (else the left),
  vertically near it; on a map under 560 px wide, full width above or below the point; always inside the map, with a
  pointer to the point, and it follows the map while it pans. The tapped feature is lit with an NH-yellow halo under the
  lines (`picked` source) while the card is open. It closes with its × button (above the card's own link), Escape, or a
  tap on empty map. Home: a highway's card from the search index (loaded on the first tap), a metro / rail line, a
  station. Corridor pages: the package's card with its status after the verified events and a link to `/p/<id>/`;
  metro and rail pages: the line's card; project pages: a neighbouring road's card. Drag, wheel and pinch are
  unchanged (a click after a drag does not fire).
- Corridor, metro and rail pages draw their lines as an **overlay** over the dimmed national picture (`Overlay` in
  `india-map.tsx`): coloured by status (corridors, rail) or by the line's own colour (metro), exact solid, approximate
  dashed and faded, stations as dots; hovering a package row lights its line. A metro line with no mapped route frames
  its city and says so in a banner.
- Whenever metro or rail lines are on the map, the attribution control adds "© OpenStreetMap contributors (ODbL)"
  (the sources carry it), as does the page footer.

## Search: cities and towns

Search order (`search-index.ts`): an expressway or corridor whose name or alias matches ("VME", "NE-4", "Vadodara
Mumbai", "Dholera") comes first; then projects, metro lines ("Pink line"), metro cities ("Bengaluru metro", "Namma
Metro"), rail projects ("Dholera" also finds the Ahmedabad–Dholera semi high-speed rail project), and places. An exact
place name still wins over a partial corridor match. Choosing a corridor, metro line, metro city or rail project opens
its page; a place opens the result list, which now ends with the live tenders of that state or district.

Searching a city or town flies to it (its search radius × 1.5), pins its label and lists the NHAI projects whose route
(as drawn on the national map) passes within 15 km (towns), 20 km (100k+) or 30 km (1M+) of it; a capital or district
headquarters also lists the projects NHAI files under its district, routes or not (district names are matched
spelling-insensitively: Jagtial / Jagitial). Searching a state highlights its internal edges and its name.

**One result per place (25-Nov-2026).** A name that exists as a city, a district and MP seats in the same state is one
search result (`groupKey` in `search-index.ts`: the state plus the name, with renamed cities folded, Bangalore →
Bengaluru, and a seat's or district's North / South / East / West / Central / Urban / Sahib suffix dropped). The place
view (`?place=city:Vadodara`, client-side) offers the other kinds as a switch; the city is the default. Besides the
highways it lists, worked out in the browser from the map's own layers: rail works, metro lines and fast trains whose
route passes within the city's radius (`d/rail.json`, `d/metro.json`, `d/fast.json`, the same files the chips load),
route-less rail projects whose name or districts name the place (their stations), and metro lines of the metro city of
that name. A district or seat lists the highways NHAI files under it and matches the other types around the city of the
same name (or the seat's centre point); a state lists everything filed under it. Contract awards come from `d/near.json`
(~39 KB). The camera fits the area (the city's box, or the district's / seat's projects); nothing else on the map
changes, so the filter chips and `?show=` work as on the national view.
