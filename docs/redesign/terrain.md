# Terrain under the living map

Written 01-Dec-2026 with wave 1 of the motion redesign. What the relief is, where it comes from today, and how to
self-host an India-only DEM later. Nothing here has been uploaded.

## Today (wave 1)

- Only the **high tier** draws relief (`src/lib/tier.ts`): globe projection, a `hillshade` layer and 3D terrain on the
  home page's living map. Low and mid tiers never request a DEM tile (checked by `app/scripts/perf-check.mjs`).
- The tiles come from **one constant**, `TERRAIN` in `app/src/lib/terrain.ts`: the public AWS Terrain Tiles
  (`https://s3.amazonaws.com/elevation-tiles-prod/terrarium/{z}/{x}/{y}.png`, terrarium encoding, z0–11; the same
  tiles the concept used). They load straight from S3 in the reader's browser: **never through Pages Functions**.
- Relief outside India is dimmed by a mask built from the Survey of India outline (`d/india-mask.json`, written by
  `scripts/prepare-shell.mjs` from `public/geo/india-lo.geojson`). The DEM draws no line of any kind, so the boundary
  rule holds: India's outline and the state lines still come only from the project's own files.
- Attribution in the map's credit line while relief is on: "Relief: AWS Terrain Tiles (SRTM and others)".
- `TERRAIN.exaggeration` sets how strong the relief reads: 6× at national scale, 1.6× nearer (it is a picture of
  India's shape, not a measurement).

## Self-hosting an India-only DEM (later)

### What to build

One PMTiles archive of terrarium-encoded PNG tiles (MapLibre reads raster-dem from `pmtiles://` with the `pmtiles`
library the site already ships), clipped to India plus a margin.

- **Extent**: the SoI outline's bounding box with ~50 km margin, about 66.5–98.0° E, 5.5–37.5° N. Tiles wholly
  outside the outline + margin are dropped (the mask hides them anyway); that removes roughly 45% of the box (sea,
  Tibet, Myanmar, Pakistan).
- **Zoom range**: z0–10 is enough. The national view sits near z4–5 and the closest a page flies is z9.6; MapLibre
  over-zooms the DEM beyond its maxzoom, and the hillshade at z12 from z10 data still reads as terrain at the site's
  exaggeration. z11 would quadruple the size for detail nobody sees.
- **Encoding**: terrarium (what `TERRAIN.encoding` says today) so nothing else changes. Lossless WebP of the same
  RGB values is ~25–30% smaller and MapLibre decodes it; PNG is the safe default.

### Size estimate

Tiles per zoom for the box ≈ 0.0092 × 4^z (33° of longitude, the Mercator height of 5.5–37.5° N), before clipping:

| zoom | tiles in the box | after clipping (~55%) |
|---|---|---|
| 0–7 | ~200 | ~110 |
| 8 | 600 | 330 |
| 9 | 2,400 | 1,320 |
| 10 | 9,600 | 5,300 |
| **z0–10** | **~12,800** | **~7,000** |
| (z11, not recommended) | 38,500 | 21,000 |

Terrarium PNGs of land at these zooms average 50–90 KB (the low bits are noise, so PNG compresses poorly; flat
Gangetic plain tiles are smaller, Himalayan ones larger). **z0–10: about 7,000 tiles × ~70 KB ≈ 0.5 GB** (≈ 0.35 GB as
lossless WebP). z0–9 alone is ~1,700 tiles, ~120 MB, if a lighter first step is wanted. Either fits the R2 free tier
(10 GB; the bucket holds ~205 MB of detail files today) as a single object.

### How

1. List the tiles: every z0–10 tile intersecting the SoI land polygon buffered by 50 km
   (`public/geo/india-lo.geojson`, shapely, as `scripts/geo/build_basemap.py` already does).
2. Fetch them once from the AWS bucket (or rebuild from SRTM / Copernicus GLO-90 with `rio rgbify`-style tooling if
   a newer source is wanted), write an MBTiles, then `pmtiles convert india-dem.mbtiles india-dem-v1.pmtiles`
   (go-pmtiles CLI). Version the file name; never overwrite a published archive in place.
3. Put it on R2 behind a **public custom domain** (for example `tiles.kaamchaluhai.in`, an R2 public bucket or a
   second bucket for public assets), not behind `functions/_middleware.js`:
   - R2's public endpoints answer HTTP Range themselves, which PMTiles needs; the middleware's Range code would then
     not be involved.
   - Every request through Pages Functions counts against the free plan's 100,000 a day. A national view loads
     ~20–40 DEM tiles (one range read each plus a directory read); through the middleware a few thousand visits a day
     would use the whole allowance. Directly from R2 they are Class B reads (10 million a month free).
   - CORS on the bucket: `GET, HEAD` from `https://kaamchaluhai.in`, `Range` allowed as a request header,
     `Content-Range`, `Content-Length`, `ETag` exposed. Cache-Control `public, max-age=31536000, immutable` (the name is
     versioned).
4. Point the constant at it: `TERRAIN.tiles` becomes `pmtiles://https://tiles.kaamchaluhai.in/india-dem-v1.pmtiles`
   (register the archive with the pmtiles `Protocol` as `india-map.tsx` does for the basemap) and `maxzoom: 10`.
   Nothing else in the app changes.
5. Update the attribution line and `app/THIRD_PARTY_NOTICES.md`.

### Licence and attribution

- AWS Terrain Tiles are the Mapzen "joerd" tiles; over India they are built from **SRTM** (NASA, public domain),
  **GMTED2010** (USGS, public domain) and **ETOPO1** (NOAA, public domain) for the sea floor. Redistribution is
  allowed; the dataset asks for attribution of its sources: "Terrain: SRTM (NASA), GMTED2010 (USGS), ETOPO1 (NOAA),
  via Mapzen / AWS Terrain Tiles".
- If rebuilt from **Copernicus DEM GLO-90** instead: free to use and redistribute with the notice "© DLR e.V.
  2010-2014 and © Airbus Defence and Space GmbH 2014-2018 provided under COPERNICUS by the European Union and ESA; all
  rights reserved" (its licence allows this for derived products).
- A DEM shows height, not borders; the Survey of India rule (outline and state lines only from the project's own
  files) is untouched. Keep the mask: relief outside India stays dimmed.
