# Performance of the living map

01-Dec-2026, wave 1. Harness: `app/scripts/perf-check.mjs` (Playwright, Chromium 1254 with SwiftShader WebGL). Each
run loads the page at **390×844** (phone, DPR 2) with **CDP CPU throttling 4× and 6×** and a **Fast 4G** network
(9 Mbps down, 1.5 Mbps up, 150 ms RTT), per device tier (`?tier=low|mid|high`), and measures:

- JS: gzip size of every script the page loads (once per file), split into the page's own JS and the map engine
  (MapLibre, self-hosted in `/vendor/`, loaded after the page is up);
- **search usable**: navigation start to the search box being hydrated (React has attached its handlers); then the
  first suggestion after typing "karim" (that includes the 1.1 MB search index); project page: hydrated = its map
  component mounted;
- long tasks: count, total blocking time until search is usable, and over the whole run (opening, replay);
- fps of the page's frames during the opening (from the map's first frame, 6–9 s) and 5 s of time-machine replay;
- **idle**: after motion ends and the network is quiet, CDP `TaskDuration` over 5 s as a share of wall time, and the
  number of frames drawn in that window;
- terrain requests (DEM tiles).

Run it: `node scripts/serve.mjs out 4173 & node scripts/perf-check.mjs` (env: `BASE_URL`, `EXPORT_DIR`, `PROJECT_ID`,
`RATES`, `TIERS`, `OUT`). It exits 1 when a budget fails. The JSON report goes to `app/perf-out/` (not in git).

## Budget

| | budget | result |
|---|---|---|
| home: search usable, 4× CPU, Fast 4G | < 3 s | **1.6 s** (all tiers); 1.8 s at 6× |
| idle main thread after animations end | ≈ 0 (≤ 2%, ≤ 2 frames in 5 s) | **0.0%, 0 frames** on every tier and page |
| low tier never loads terrain | 0 DEM requests | **0** (mid: 0; high: ~50, from S3, not through Functions) |

All budgets met.

## Results (full build, 01-Dec-2026; home `/`, project `/p/nhai-n-05032-01001-ts/`)

| page | tier | CPU | JS gz: page + map engine | search usable | first suggestion | long tasks / TBT to usable / TBT whole run | opening fps | replay fps | idle main thread / frames | terrain req |
|---|---|---|---|---|---|---|---|---|---|---|
| home | low | 4× | 312 + 300 KB | 1,612 ms | 1,685 ms | 14 / 80 / 830 ms | 17.8 | 1.6 * | 0.0% / 0 | 0 |
| home | mid | 4× | 312 + 300 KB | 1,616 ms | 1,707 ms | 23 / 72 / 1,105 ms | 48.9 | 56.2 | 0.0% / 0 | 0 |
| home | high | 4× | 312 + 300 KB | 1,616 ms | 1,712 ms | 24 / 79 / 3,455 ms | 11.7 † | 2.1 † | 0.0% / 0 | 51 |
| project | mid | 4× | 301 + 300 KB | 1,929 ms ‡ | – | 12 / 111 / 632 ms | – | – | 0.0% / 0 | 0 |
| home | low | 6× | 312 + 300 KB | 1,800 ms | 1,938 ms | 18 / 187 / 1,764 ms | 10.9 | 1.4 * | 0.0% / 0 | 0 |
| home | mid | 6× | 312 + 300 KB | 1,796 ms | 1,993 ms | 26 / 206 / 2,222 ms | 39.1 | 54.5 | 0.0% / 0 | 0 |
| home | high | 6× | 312 + 300 KB | 1,804 ms | 1,975 ms | 31 / 206 / 5,113 ms | 10.4 † | 2.1 † | 0.0% / 0 | 50 |
| project | mid | 6× | 301 + 300 KB | 2,092 ms ‡ | – | 12 / 164 / 1,154 ms | – | – | 0.1% / 0 | 0 |

\* The low tier replays a year a second on a timer, with no frame loop: one frame per step is the design.
† SwiftShader renders the globe, hillshade and 3D terrain in software on the CPU; these fps are a floor, far below a
phone GPU, and the high tier is only chosen on devices with ≥ 6 GB, ≥ 6 cores, WebGL 2 with 8k textures, a hardware
renderer and a passing frame probe. TBT over the whole high-tier run is that software rendering too (the time to a
usable search box is the same as on the other tiers).
‡ Project page: no search box; time to hydration (its map component mounted).

## Against the live site (30-Nov-2026 build, same harness, mid tier)

| page | CPU | JS gz page + map | search usable / hydrated | TBT to usable | idle |
|---|---|---|---|---|---|
| home, live | 4× | 308 + 300 KB | 1,608 ms | 96 ms | 0.2% |
| home, wave 1 | 4× | 312 + 300 KB | 1,616 ms | 72 ms | 0.0% |
| home, live | 6× | 308 + 300 KB | 1,766 ms | 181 ms | 0.1% |
| home, wave 1 | 6× | 312 + 300 KB | 1,796 ms | 206 ms | 0.0% |
| project, live | 4× | 298 + 300 KB | 1,902 ms | 53 ms | 0.0% |
| project, wave 1 | 4× | 301 + 300 KB | 1,929 ms | 111 ms | 0.0% |

The shell, the time machine, the panels and the tier logic add about 4 KB gzip to the page's JS; the time machine's
data (`d/shell.json`, 17 KB gzip) loads when the browser is idle after the map is up, the India mask (high tier) and
DEM tiles only on the high tier. Runs vary by ±10–15% between repeats on this machine; an earlier run of the preview
export, with other jobs running, measured 2.2–3.1 s for "search usable" at 4× (one low-tier run at 3.09 s): treat
1.6 s as the quiet-machine figure and the budget as the line to watch.

## What keeps it idle

- Script motion runs only in `frameLoop()` (`src/lib/motion.ts`), which stops itself, pauses with the tab hidden or
  the element off-screen, and caps at 30 fps below the high tier.
- MapLibre draws on demand; with terrain on, paint changes refresh the drape once per frame at most and only while
  something changes.
- The low tier's replay uses a 1 s timer; the opening shot plays once per tab.

## The shell wave (01-Dec-2026, `docs/redesign/shell.md`)

Same harness, same machine and session, the shell build against the build it was cut from (`redesign/motion` at
e2a2d6d, wave 1 + metro / rail + hubs + 2A), both full exports served locally; project page
`/p/hsiidc-kmp-expressway/`, metro city `/metro/bengaluru/` (its trains), state hub `/state/telangana/`. One run each:
runs vary by ±10–15% here, so treat a few tens of milliseconds as noise.

| page | tier | CPU | JS gz page + map, before → shell | usable before → shell | TBT to usable | TBT whole run | idle after motion |
|---|---|---|---|---|---|---|---|
| home | low | 4× | 316 → 322 + 300 KB | 1,680 → 1,752 ms | 84 → 142 ms | 913 → 1,065 ms | 0.0% / 0 frames |
| home | mid | 4× | 316 → 322 + 300 KB | 1,700 → 1,731 ms | 121 → 103 ms | 1,220 → 1,410 ms | 0.0% / 0 |
| home | high | 4× | 316 → 322 + 300 KB | 1,678 → 1,741 ms | 62 → 116 ms | 3,197 → 4,589 ms † | 0.0% / 0 |
| home | mid | 6× | 316 → 322 + 300 KB | 1,879 → 1,901 ms | 236 → 230 ms | 2,177 → 2,851 ms | 0.0% / 0 |
| metro city | mid | 4× | 256 → 262 + 300 KB | 1,812 → 1,803 ms | 63 → 82 ms | 91 → 134 ms | 0.0% / 0 (trains 60 fps, 13.5% while running) |
| metro city | mid | 6× | 256 → 262 + 300 KB | 1,947 → 1,975 ms | 137 → 134 ms | 280 → 316 ms | 0.0% / 0 |
| project | mid | 4× | 316 → 322 + 300 KB | 1,999 → 2,052 ms | 81 → 90 ms | 913 → 1,272 ms | 0.0% / 0 |
| state hub | mid | 4× | 239 → 245 + 300 KB | 1,868 → 1,850 ms | 80 → 90 ms | 658 → 833 ms | 0.0% / 0 |

"usable": home = the search box hydrated; the others = their map component mounted (perf-check's `ready`).
† SwiftShader renders the globe and terrain on the CPU (see above); the high tier's whole-run TBT is that rendering.

- The shell adds **6 KB gzip** of page JS everywhere (the bar's islands: search button and "/" key, the theme switch
  and its reveal, the compact control, the sheet's page keys; the key-fact count-up; the map shell's stage
  measurement). The search dialog's code is a separate chunk loaded on first open or on pointing at the button.
- The time to a usable page is within the noise (+20 to +70 ms on home, ±20 ms elsewhere). The whole-run blocking
  time is higher on most runs (the map now starts in view on phones, so its opening plays inside the measured window
  rather than below the fold), but every page is back to **0% main thread and 0 frames** once motion ends: the
  shell's own motion is CSS (scroll-driven hairline and condense, transforms only) or runs once and stops (count-ups,
  the theme reveal, the arrival hairline).
- Low tier: no condense, no hairline animation, no count-ups, no theme reveal, no view transitions; 0 DEM requests
  on the low and mid tiers, as before.
- Files: the export is 19,505 files (Pages 11,910 after the R2 folders), against 19,503 / 11,908 for e2a2d6d: two more
  JS chunks. No per-page payload files.

All budgets met (`perf-check.mjs` exits 0 on both builds).

### After the five fixes (same day): home and corridor, mid tier, 4×

| page | JS gz page + map | usable | TBT to usable | idle after motion |
|---|---|---|---|---|
| home | 322 + 300 KB | 1,729 ms | 112 ms | 0.0% / 0 frames |
| corridor `/c/delhi-mumbai-expressway/` | 261 + 300 KB | 2,231 ms | 118 ms | 0.1% / 0 frames, measured once its fly-through is over |

The corridor's once-per-tab fly-through (~2 s approach, ~20 s along 1,404 km) now plays as soon as the page opens on a
phone, because the map's band is in view from the start; `perf-check.mjs` measures a page's idle 4 s after its map
appears, so for this page it reports the flight itself (77% busy, 293 frames). Measured after the flight (the HUD back
to `data-phase="done"` and 4 s for the camera's way back): 0.1% main thread, 0 frames in 5 s.

## After the merge with the live site (wave 3, 01-Dec-2026, branch `redesign/w3-live`)

Same harness and machine, the merged build (live export of 01-Dec-2026, contract 2.22: tender details, stretch
groups, home modes, metro city markers) served locally; project `/p/hsiidc-kmp-expressway/`, metro city
`/metro/bengaluru/`, plus `/tenders/` (ready = a tender row's Details toggle hydrated) and the state hub
`/state/telangana/`. One run each (±10–15% between runs here). Before = the shell wave above, after its five fixes.

| page | tier | CPU | JS gz page + map, shell → merged | usable | TBT to usable / whole run | idle after motion | DEM |
|---|---|---|---|---|---|---|---|
| home | low | 4× | 322 → 333 + 300 KB | 1,817 ms (first suggestion 1,907) | 145 / 1,749 ms | 0.0% / 0 frames | 0 |
| home | mid | 4× | 322 → 333 + 300 KB | 1,817 ms (1,964) | 147 / 1,922 ms | 0.1% / 0 | 0 |
| home | high | 4× | 322 → 333 + 300 KB | 1,816 ms (1,954) | 134 / 4,881 ms † | 0.0% / 0 | 45 |
| home | mid | 6× | 322 → 333 + 300 KB | 1,968 ms (2,210) | 287 / 3,413 ms | 0.0% / 0 | 0 |
| metro city | mid | 4× | 262 → 270 + 300 KB | 1,849 ms | 58 / 121 ms | 0.0% / 0 (trains 60 fps, 11.1% while running) | 0 |
| metro city | mid | 6× | 262 → 270 + 300 KB | 2,001 ms | 155 / 366 ms | 0.0% / 0 | 0 |
| project | mid | 4× | 322 → 330 + 300 KB | 2,097 ms | 106 / 1,206 ms | 0.0% / 0 | 0 |
| state hub | mid | 4× | 245 → 250 + 300 KB | 1,861 ms | 94 / 658 ms | 0.0% / 0 | 0 |
| `/tenders/` | mid | 4× | 226 KB, no map | 1,540 ms | 104 / 104 ms | 0.0% / 0 | 0 |

† SwiftShader renders the globe and terrain on the CPU (see above).

- The live features add **5–11 KB gzip** of page JS (home: the mode switch, the per-mode headline, colour keys and
  map note; the map: the metro city layout; the panel's stretch list). The tender Details code is its own chunk on the
  tender lists.
- The time to a usable page is +50 to +90 ms on home (within this machine's noise band, ~5%), +10 to +50 ms elsewhere;
  every page is back to **0.0–0.1% main thread and 0 frames** once motion ends. The metro city markers are static DOM
  laid out when a move ends (and every 0.15 zoom step while one runs): nothing runs when the map is still.
- Low and mid tiers: 0 DEM requests, as before. `perf-check.mjs` exits 0: all budgets met.
