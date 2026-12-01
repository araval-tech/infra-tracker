# The motion system

01-Dec-2026, wave 1. Motion is how the living map shows facts: routes draw themselves, time replays, numbers tick.
It must stay cheap on the phones most readers have and stop completely when nothing moves.

## Tokens

| | CSS (`globals.css`) | script (`src/lib/motion.ts`) |
|---|---|---|
| durations | `--dur-1` 120 ms (press), `--dur-2` 200 ms (chips, toggles), `--dur-3` 320 ms (panels, sheets), `--dur-4` 520 ms (page morphs), `--dur-5` 900 ms (counters) | `DUR.press … DUR.opening` (map flight 1.7 s, opening shot 4.2–6.3 s) |
| easing | `--ease-out` cubic-bezier(.16, 1, .3, 1), `--ease-in-out`, `--ease-in` | `ease.out`, `ease.inOut`, `ease.outExpo`, `ease.inOutSine` |
| springs | `--ease-spring` (stiffness 170, damping 22, sampled into `linear()`) | `spring(t, SPRING.panel | SPRING.pop)` (analytical) |

## Animate, then idle

- `frameLoop()` (`src/lib/motion.ts`) is the only way script motion gets frames: it runs while its step says it is
  busy and stops itself after; it pauses while the tab is hidden and while its element is off-screen
  (IntersectionObserver), and can be capped (the replay runs at 30 fps below the high tier; ambient effects at 30).
- MapLibre draws on demand: with no camera move, no paint change and no tile arriving, it draws nothing.
- After the opening and after a replay the page should spend ~0% of the main thread and draw no frames
  (`app/scripts/perf-check.mjs` measures both: `docs/redesign/perf.md`).

## Reduced motion

`prefers-reduced-motion` (or `?rm=1`): no opening shot and no camera flights (jump cuts), routes are there at once,
counters show their final number, the replay steps a year a second with no sweep and no glow, the work-done fill
appears at once, panels and view transitions do not animate.

## Device tiers (`src/lib/tier.ts`)

Decided once per tab and kept in sessionStorage (`html[data-tier]` is set before the first paint):

| signal | effect |
|---|---|
| `?tier=low|mid|high` | override for the visit (`?tier=auto` clears it) |
| Save-Data / `prefers-reduced-data`, 2G | low |
| `navigator.deviceMemory` ≤ 2 GB or ≤ 2 cores | low |
| < 6 GB or < 6 cores | at most mid |
| no WebGL, or a software renderer (SwiftShader, llvmpipe) | low |
| WebGL 1 only or `MAX_TEXTURE_SIZE` < 8192 | at most mid |
| a ~200 ms frame probe (only when the rest says high): median frame > 22 ms | mid; > 40 ms: low |

| tier | map | UI motion |
|---|---|---|
| low | flat 2D, no terrain, no route drawing, a short CSS fade in; view transitions skipped | CSS only (counters show their number) |
| mid | 2D; the camera settles on India and routes draw in by status; the time machine replays at 30 fps | CSS + small script motion |
| high | globe projection, hillshade and terrain (relief rises in the opening), tilted national view | as mid, the replay at 60 fps, a glow on events (Night) |

## The time machine (honest replay)

- A route appears on its **start date**: NHAI's appointed date, else the contract (LoA) date (`d/shell.json`, from
  the project pages' dates or NHAI's raw record). 40 drawn records have neither and appear only at today.
- Before today a route is "being built, not yet due" until its **scheduled date (NHAI)**; after it, it turns late
  **only if it is still being built today** (provably not finished then). Done, open, cancelled or awaiting sign-off
  turn grey ("past its scheduled date, not being built today"): NHAI publishes no finish dates, so grey never claims
  a project was on time.
- Builder chosen / approved / no status: shown only at today (a contract date is not a start of work).
- **Work done** is known only as of today (no history yet): the fill along each line lands at today and is labelled
  as NHAI's work-done share, not where on the road the work is.
- After today, the count holds and "+N more fall due by <month> (scheduled, NHAI). Whether they finish is not known
  yet." On-time routes glow as their date passes (Night), never red.
- The count is the home headline's own set (`hl` in `d/shell.json`, written by `prepare-data.mjs`), so the replay
  meets the headline at today: 231 of 354 on 30-Nov-2026.
- Range: from the earliest start (1995) to the latest scheduled date of the work being built (2030). Twelve done
  records list scheduled dates in 2048–51 (completed BOT packages, likely concession ends); they would change nothing
  after today and are left out of the range.
