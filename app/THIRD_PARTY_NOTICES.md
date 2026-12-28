# Third-party notices

No source code was copied from Hisaab (MIT). Its map and motion techniques were studied and re-implemented here,
so no Hisaab notice is needed. If code is ever copied from it, add its MIT notice to this file.

## Shipped to the browser

| Component | Licence | Where |
|---|---|---|
| MapLibre GL JS 6.12.0 | BSD-3-Clause | `public/vendor/maplibre/` (copied from `node_modules` at build, with its `LICENSE.txt`) |
| PMTiles 4.5.0 | BSD-3-Clause | bundled |
| Motion 14.0.0 | MIT | bundled |
| Next.js 16.3.8, React 19.3.0 | MIT | bundled |
| Barlow and Barlow Condensed (Jeremy Tribby), via @fontsource 5.3.0 | SIL Open Font License 1.1 | `src/fonts/` (also `src/fonts/barlow-condensed-700-map.woff2`: Barlow Condensed 700 cut with fontTools to A-Z, 0-9, space and hyphen for the map's road numbers, served as `public/vendor/fonts/`; the OFL allows the subset, and its name is not a Reserved Font Name) |
| Noto Sans subset (₹, arrows, ≈; Google) | SIL Open Font License 1.1 | `src/fonts/symbols-*.woff2`, `scripts/assets/symbols-*.ttf` |
| Noto Sans Devanagari, Bengali and Gujarati (variable, wght), Noto Sans Telugu and Tamil (400, 600, 700); © 2022 The Noto Project Authors (Bengali © 2025), each script's own subset via @fontsource-variable / @fontsource 5.3.0 | SIL Open Font License 1.1 | `src/fonts/noto-sans-*.woff2` (licence text: `node_modules/@fontsource*/noto-sans-*/LICENSE`) |

## Used at build time only

| Component | Licence |
|---|---|
| satori 0.63.2 | MPL-2.0 |
| sharp 0.35.5 (libvips) | Apache-2.0 (libvips LGPL-3.0) |
| TypeScript 5.9.3 | Apache-2.0 |

## Data

- **Survey of India, Outline of India**: individual, internal, educational, research and website use; no commercial
  use (https://www.surveyofindia.gov.in/documents/ibd-vectorformat.pdf). See `MAP_NOTES.md`.
- **GeoNames** (https://www.geonames.org/), licensed under **CC BY 4.0** (https://creativecommons.org/licenses/by/4.0/):
  city and town names, positions and populations for the map labels and town search (`public/d/places.json`, from
  the backend's `public/data/geo/places.geojson`; originals and their sha256 in the backend's
  `data/originals/geonames/`). Changes: filtered to capitals, district headquarters and places of 20,000+; ASCII
  names, a few renamed (Panjim → Panaji, Chanda → Chandrapur); duplicates merged; populations that GeoNames copied
  from a district or municipal zone set to unknown. Credit "Places: GeoNames (CC BY 4.0)" is shown in the map's
  attribution and the site footer.
- **AWS Terrain Tiles** (https://registry.opendata.aws/terrain-tiles/; Mapzen "joerd"), requested in the browser on the
  high device tier only: over India built from **SRTM** (NASA), **GMTED2010** (USGS) and **ETOPO1** (NOAA), all public
  domain; credited "Relief: AWS Terrain Tiles (SRTM and others)" in the map's attribution line.
- **OpenStreetMap** (https://www.openstreetmap.org/copyright), **© OpenStreetMap contributors**, licensed under the
  **Open Database License (ODbL) 1.0** (https://opendatacommons.org/licenses/odbl/1-0/): rail lines and station
  points behind `public/data/geo/rail.geojson` (backend `sources/rail_geo.py`; scoped Overpass queries, originals
  with their sha256 in the backend's raw store). Changes: simplified; approximate station-to-station lines are
  derived from station points and flagged `approximate`. No boundary is taken from OSM. Credit "© OpenStreetMap
  contributors" wherever rail lines are drawn. When Overpass is unavailable, rail station points come from the
  GeoNames dump above (railway stations, feature code RSTN; same CC BY 4.0 credit).
  Also the metro / RRTS layer: `public/data/geo/metro.geojson` (line geometry) and `geo/metro-stations.geojson`
  (stations), and the route / station parts of `public/data/metro/lines/<id>.json` (backend
  `sources/metro_osm.py`: one Overpass query on overpass.openstreetmap.fr, original response with its sha256 in the
  backend's raw store). This derived metro geometry layer is licensed **ODbL 1.0**. Changes: route relations'
  member ways merged per line and simplified (~20 m); lines with only construction ways are flagged "route
  approximate"; stations assigned to the lines they lie within 300 m of. No boundary is taken from OSM; no line is
  drawn where OSM has none. Credit "© OpenStreetMap contributors" wherever metro lines or stations are shown.
  Also the **detail basemap** under the map (`public/data/geo/detail.pmtiles`, backend `basemap.py`, from the
  national context `picture_context.py` makes from the Geofabrik India extract): roads (OSM motorway, trunk, primary
  and secondary ways, with their `ref`), railways in use and being built, rivers, lakes and reservoirs, and named
  places (with their `name:hi` … `name:gu` where mapped). Changes: simplified (roads 15 m, rails 10 m, rivers and
  water 25 m), merged by kind and number, and clipped to the Survey of India land widened by 1 km; nothing else.
  This derived layer is licensed **ODbL 1.0**. No boundary is taken from OSM. Credit "Roads, railways, water and
  towns: © OpenStreetMap contributors (ODbL)" in the map's attribution line wherever it is shown.
- **Metro / RRTS facts** (`public/data/metro/`): PIB press releases, Lok Sabha / Rajya Sabha answers (sansad.in),
  the metro corporations' own pages and news reports, each figure linked to its source with the quoted words.
  Wikipedia (CC BY-SA 4.0) was read only to discover lines; figures found only there are marked unverified.
- **NHAI Data Lake** (open GeoServer layers behind https://datalakeg.nhai.gov.in/nhai/MISC/DataLakeGISDashboard):
  projects, routes, state boundaries and constituency centre points, via the infra-tracker backend export.
- The showcase project's timeline also cites CPPP eTenders, PIB press releases, Parliament answers and news reports;
  each fact links to its source.
