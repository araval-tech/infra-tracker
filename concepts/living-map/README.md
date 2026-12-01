# Living map + Time machine (visual concept)

A throwaway, clickable concept for a motion-first Kaam Chalu Hai. It is not the product and is not wired to the
build. One persistent MapLibre globe that never reloads; every view is a camera move plus a sliding panel; time is
the signature control. Night-highway look: asphalt ground, relief from real elevation inside the Survey of India
outline, the NH kilometre stone's yellow cap as the only accent, status colours as on the live site.

## Open it

```bash
cd concepts/living-map
python3 -m http.server 8794 --bind 127.0.0.1
# open http://127.0.0.1:8794/            (#home, #corridor or #project picks a scene)
```

Needs internet only for the relief tiles (and, in Field Atlas, the contour plugin); MapLibre, fonts and data are
local. `?theme=atlas` (or the Night / Field Atlas toggle in the header) switches the skin; `?rm=1` forces the
reduced-motion version. Space plays or pauses; a hand on the map pauses the film and hands the camera over.

Films, if you'd rather not run it (rendered frame by frame with `tools/record.cjs`, 30 fps, so they are smooth even
though this machine renders WebGL in software; kept out of git):

| scene | night | Field Atlas |
|---|---|---|
| 1 Opening · time machine, 1440×900 | `recordings/1-opening-time-machine-1440x900.mp4` | `…-1440x900-atlas.mp4` |
| 1 Opening · time machine, phone 390×844 (@2x) | `recordings/1-opening-time-machine-390x844.mp4` | `…-390x844-atlas.mp4` |
| 2 Delhi–Mumbai fly-through, 1440×900 | `recordings/2-delhi-mumbai-flythrough-1440x900.mp4` | `…-1440x900-atlas.mp4` |
| 3 Project page, 1440×900 | `recordings/3-project-page-1440x900.mp4` | `…-1440x900-atlas.mp4` |

Stills: `recordings/still-{1-opening,2-headline,3-time-machine,4-flythrough,5-moving-deadline,6-progress-fill}.png`
and the same names with `-atlas`. The night films were rendered just before the skin toggle was added to the header;
that toggle is the only difference.

## The three scenes

1. **Opening · time machine** (25 s). A dark globe turns to India; the Survey of India outline traces itself in
   NH yellow; the relief rises (terrain + pitch); NHAI's routes draw in by status while the headline counts to
   **231 of 354** NHAI highway projects being built past their scheduled date. Then the years rewind to 2015 and
   replay: each route appears on its start date, turns red on the day its scheduled date passes if it is still
   being built today, and at the yellow "today" marker NHAI's work-done share fills each line (rest = faint dashed
   ghost). Past today, the count holds and "+121 more fall due by Dec-2029 (scheduled, NHAI)" ticks up; on-time
   routes glow as their date passes, never red. After the film the slider is yours (drag, arrow keys, Play).
2. **Delhi–Mumbai fly-through** (25 s). The camera flies the real alignment, pitched, Delhi to Mumbai. Each
   package lights as it is passed (white flash, then its status colour), notable ones get a map callout, the panel
   ticks "Package N of 54", tallies statuses and logs each package with its words ("Opened 13-Apr-2026 (trial),
   2 yr 11 mo after the scheduled date", "Remaining work re-awarded to Ashoka Buildcon, 20-Nov-2026"). It ends on
   the whole road: 38 done · 5 open, some work left · 1 work done, awaiting sign-off · 6 being built (all late) ·
   2 re-awarded · 1 cancelled · ₹94,236 crore (NHAI, sum of 53 packages).
3. **Project page: Jagtial – Karimnagar, NH-563** (28 s). Camera flies in, the route draws in yellow (selected)
   and dashed (no builder yet), the panel springs in, then:
   - *Moving deadline*: one date cursor sweeps Dec-2025 → today; each real corrigendum moves its tender's bid
     deadline right with a spring and adds its days. Supervision consultant (IE): 13 times, +370 days
     (18-Dec-2025 → 23-Dec-2026). Civil works: 4 times, +125 days (27-Aug-2026 → 30-Dec-2026).
   - *Rising cost*: a station-board figure rolls through the lineage on one ₹ scale: NHAI's ₹2,151.35 crore
     (undated) → Cabinet approval ₹2,394.68 crore (03-Jun-2026, PIB; +₹243.33 crore, +11.3%, coloured as a rise
     because the backend says same basis) → tender value ₹1,979.11 crore (09-Jul-2026, CPPP; "different basis,
     not a cut", neutral).
   - *Milestone road*: the NH stone rolls down NHAI's 11 steps and stops at "Tenders out"; "Contracts awarded"
     waits as next (bids due 30-Dec-2026).
   - *Progress fill*: a cut to Aurangabad–Darbhanga Inter-Corridor Route · Package I (Bihar), being built, late by
     611 days against its scheduled date (NHAI) of 29-Mar-2025. The route fills to NHAI's 56.5% work done, the
     rest a dashed ghost; the bar and the date line count with it.

## Two skins

**Night highway** (default): asphalt ground, 3D terrain with relief inside the Survey of India outline, pitched
cinematic cameras, the NH stone's yellow as the only accent (selected route, "today", the stone).

**Field Atlas** (`?theme=atlas`): survey paper #f5f2e4, India in sage #e5e8d1, real contour lines generated in a
worker from the same DEM (`maplibre-contour` 0.2.0 from jsDelivr, #73876b at about 0.5) over a very soft sage
hillshade; no 3D terrain, no glow; pitch ≤ 25 (≤ 44 in the fly-through). Gelasio (a Georgia-metric serif)
headlines with tight tracking, Overpass Mono caps tags ("TELANGANA / HIGHWAY"), the NH number as a boxed mono
badge; the NH yellow survives only in the logo stone. Status: terracotta #a2402b means late and nothing else; on
time ink blue #2c4f86, open deep green #2f6a3c, done grey-green, not started dashed ink; the selected route is ink
on a paper casing. Contrast of every status line against paper / sage: late 5.7 / 5.1, on time 7.3 / 6.5, open
5.8 / 5.2, done 3.9 / 3.5, ink 11.1 / 10.0. **Changed**: the suggested grey-green #8a917f was 2.9 / 2.6, so done is
#747b69, and done lines are drawn at full opacity (the night skin fades them). Exception, on purpose: the national
routes behind the corridor and project scenes are faded context, below 3:1; the routes in focus pass.
Motion vocabulary: lines draw like a surveyor's pen (line-progress reveal, an ink nib riding NH-563's head);
contours sketch in from low to high ground before the India outline inks itself and the land is cut out of the
sheet; ring markers pop at route ends (late routes on the national map, every package start on the expressway,
both ends of the selected routes); each corrigendum lands a "REVISED" rubber stamp on the deadline line, earlier
stamps left as ghosts; cost figures are typeset as a ledger, row by row, the same-basis rise underlined in ink
(not terracotta, which is reserved for late).

## What is real, what is simplified

Real: every number above, the routes, the corridor packages and their statuses, the corrigenda, the cost figures,
the milestone steps, the progress figure. `tools/extract.py` reads the live build's inputs read-only
(`app/public/data/**`, the SoI outline in `app/public/geo/india-lo.geojson`) and the live build's derived view
(`app/.data/projects|corridors`, for statuses after verified openings, the work-done rule and re-awards, and human
titles), and writes the small files in `data/`. Headline cross-check it prints: NHAI's own list 249 of 372 → after
the work-done rule 232 of 355 → after the verified-opening and re-award rules 231 of 354 (the live site's number).

Simplified or chosen, stated plainly:

- **Start date** = NHAI's appointed date, else the contract (LoA) date (892 + 5 of the 912 drawn routes; 15 have
  neither and appear only at today). 197 routes started before 2015, so they are already on the map at the start.
- **Before today**, a route is blue ("started, not yet due") until its scheduled date. After it, only projects
  that are **still being built today** turn red (provably not finished then). Done and open projects turn grey
  ("done or open by today"): NHAI publishes no finish dates, so the grey does not claim they finished on time.
- **Progress** is known only as of today (the data has no history yet), so the fill lands at today; nothing is
  interpolated back in time. Drawing the share along the line is a visual device: the caption says it is work done,
  not which kilometres are finished.
- **"Scheduled (NHAI)"** is labelled as such everywhere; it may be the original date before extensions.
- **Corridor camera path**: a smoothed line through the packages' published routes. Packages XIV–XVII and the
  Borivali–Kirawali spur have no published route: listed in the ticker ("route not published"), never drawn.
  VIII and IX are approximate lines: dashed and faded.
- **Cost "same basis"**: NH-563's top-level `cost_summary.comparisons` is empty; the backend's comparison lives in
  `linked_project.cost_comparisons` (NHAI Data Lake vs the PIB approval: same basis, comparable, +11.3%, with a
  HAM → BOT note). The live page shows the same +11.3%. Only that step is coloured; the tender value is not
  compared.
- The sanction step's date (Cabinet, 03-Jun-2026) comes from the live build's gated timeline; the other milestone
  dates from NHAI's steps.
- **Relief** is exaggerated (7× at national scale, about 2× on the corridor and the project) so it reads at
  these zooms; relief outside the SoI outline is dimmed to near-black. Borders: only the SoI outline and the
  NHAI state lines from the project's own files. No third-party basemap.
- Not built: the optional metro-trains scene.

## What production would need

- **Self-hosted DEM tiles for India on R2** (terrarium or Mapbox-RGB, z0–11, clipped to India plus a margin)
  instead of the public AWS tiles, with the same caching as the rest of the site.
- **Contours** for Field Atlas pre-built as vector tiles (from the same India DEM) and served from R2, instead of
  being computed in the browser from public tiles.
- **Device tiering**: globe + terrain + pitch only on capable devices; a flat 2D map and the same scenes as calm
  cuts on low-end phones, `Save-Data`, and `prefers-reduced-motion` (already handled here: final states, jump cuts,
  the slider steps a year at a time, and the project page has Next / Back buttons instead of the film).
- **A MapLibre caveat**: with terrain on, MapLibre caches the draped layers per tile and does not redraw them when
  paint or GeoJSON data change; the concept bumps a feature state after such changes (`invalidateDrape` in
  `js/map.js`) and turns style transitions off. Needs a proper fix or an upstream issue before shipping.
- **History to animate honestly**: keep the daily snapshots' progress and status so the fill and the colours can
  move through time; finish/opening dates where sources give them.
- Lists stay first-class: every scene needs its non-map equivalent (the panels are a start), keyboard paths,
  translations for every string, and a performance budget per scene.

## Files

`index.html`, `css/app.css`, `js/main.js` (engine: one clock, scenes are pure functions of time), `js/map.js`
(style, layers), `js/scenes/{home,corridor,project}.js`, `js/labels.js` (DOM labels in Barlow, no glyph server),
`js/util.js`, `data/*.json` (1.2 MB, from `tools/extract.py`), `tools/record.cjs` (deterministic recorder),
`js/theme.js` (the two palettes), `vendor/` (MapLibre GL 6.12, BSD-3; Barlow, Gelasio, Overpass Mono and the live
site's Noto symbol subset, all OFL). Field Atlas loads `maplibre-contour` (BSD-3) from jsDelivr at runtime.
