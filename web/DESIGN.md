# Design

Recorded from the built page (`web/template.html`). The visual world comes from Indian national-highway signage: the
kilometre stone with its yellow NH cap, black lettering on a white body, and road-marking dashes. It is applied with
an analyst tool's restraint: calm, dense, readable.

## Tokens (all on `:root`; dark redefined under `prefers-color-scheme` and `[data-theme="dark"]`)

| role | light | dark | use |
|---|---|---|---|
| `--ground` | #eef0ec limestone | #111315 asphalt | page |
| `--surface` / `-2` / `-3` | #fbfbf9 / #e7e9e4 / #dde0da | #191c1f / #212529 / #2a2f34 | panels, table heads, hover |
| `--ink` / `--ink-2` / `--muted` | #16191c / #454b52 / #5d636a | #eceeec / #c0c5ca / #979ea5 | text (muted ≥ 4.5:1) |
| `--cap` | #f2b705 | #e2ad0a | NH yellow, only for **now**: current stage, the "as of" line, nav underline |
| `--s1` / `--s2` | #2a78d6 / #eb6834 | #3987e5 / #d95926 | series 1 / 2 (recorded activity, official figures; second tender) |
| `--crit` / `--crit-text` | #d03b3b / #b3261e | #e05a5a / #f08a84 | slip and overrun, always with an icon and label |
| `--good-text`, `--warn-text` | #006300, #8a5a00 | #45c045, #f3c35b | source status text |

The categorical pair (blue, red) passed `validate_palette.js` in both modes. Yellow is an accent with a text
label, not a data series.

## Type

Barlow (400–700), a grotesk drawn from highway signage, with Barlow Condensed (700) for the stone mark and brand.
The scale is fixed and rem-free: body 15, tables 13.5, labels 12–13, h1 22–28, lede 22. Tables and axes use
tabular figures. Dates are `DD-MMM-YYYY`. Money is ₹ crore or lakh with 2 dp, and estimates get `≈`, muted
dotted text and a tooltip giving the basis.

## Encodings (same everywhere)

- Dashed line = planned window. Solid bar = recorded activity (wash = reported only). Red line = deadline slip.
- Markers: ● actual · ○ reported · ◇ planned date. Dense lanes switch to ticks.
- Status vocabulary, icon + word: Done · Under way · Not started · No public record. Sources: Works · Partial ·
  Captcha-gated · Skipped · Unreachable · Not checked yet.
- Costs: solid bar = official, wash = estimate. A delta between bases reads "≠ not like-for-like", never red.
  The backend's indicative comparisons are labelled "Indicative only … Not a verdict".

## Components

Panels are 1px hairline rectangles with 6px radius, never nested. Chips are 3px-radius tablets. The stage track is
eight stone-shaped cells, and only the current one gets the yellow cap. Tables scroll inside their own container on
desktop and stack into label/value grids below 640px. Every chart has a table or list twin, keyboard-focusable
marks with tooltips, and a crosshair on the lifecycle. Motion is limited to 150–180ms state transitions and
respects `prefers-reduced-motion`.
