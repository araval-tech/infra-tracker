# The two themes: palettes and their checks

01-Dec-2026, wave 1. The light / dark switch (and the system preference) now picks **Field Atlas** (light) or
**Night** (dark). Tokens: `app/src/app/globals.css`. Status hues were chosen with the dataviz `validate_palette.js`
(OKLCH lightness band, chroma floor, CVD separation under protan / deutan simulation with all pairs, the normal-vision
floor, ≥ 3:1 against the surface), on both map surfaces: the land the lines sit on and the paper / asphalt around it.
Terracotta (Atlas) and coral (Night) mean **late only**; lateness is never colour alone (a heavier line, the chip's
icon and words, the counts).

## Field Atlas (light)

Survey paper `#f5f2e4`, ink `#243922`, sage land `#e5e8d1`, contour green `#9aa585`; headlines in a system serif
(`Georgia, 'Noto Serif', serif`, no download; Indian scripts keep their own Noto Sans), tags in mono caps, the road
number in a boxed badge.

| token | value | against land `#e5e8d1` / paper `#f5f2e4` |
|---|---|---|
| `--late` (map lines, late only) | `#983d1f` | 5.56 / 6.2 |
| `--ontime` | `#285994` | 5.70 / 6.35 |
| `--open` | `#3e8651` | 3.55 / 3.95 |
| `--done` | `#747b69` | 3.51 / 3.91 |
| `--notstarted` / `--notstarted-2` | `#3b4c37` / `#6a7360` | 7.38 / 3.97 (on land) |
| `--rail`, `--metro-neutral`, `--fast` | `#6a4ea3`, `#4f6276`, `#243922` | 5.20, 5.03, 9.98 |
| `--map-state` (dash-dot) | `#727d66` | 3.47 / 3.86 |

`validate_palette.js "#983d1f,#285994,#3e8651" --mode light --pairs all`, surface `#e5e8d1`, `#f5f2e4` and
`#fbfaf3`: **all checks PASS** (lightness band, chroma ≥ 0.10, CVD worst pair green↔terracotta ΔE 8.1 deutan, tritan
9.6; normal-vision floor ΔE 20.0; contrast ≥ 3:1). The board's first suggestion (`#a2402b` / `#2c4f86` / `#2f6a3c`)
failed three checks (blue below the lightness band, green below the chroma floor, CVD 5.6), and the first fix
(`#ad411c` / `#285994` / `#2b7440`) passed only with a CVD warning (6.2); the green was lightened until the pair
cleared 8.

Text (WCAG AA ≥ 4.5:1 on paper / surface `#fbfaf3` / surface-2 `#ecebda`): ink 11.11 / 11.92 / 10.37, ink-2 8.22 /
8.82 / 7.68, muted `#526247` 5.85 / 6.28 / 5.46, late-text `#8f3517` 6.95 / 7.46 / 6.49, ontime-text `#245189`
7.16 / 7.68 / 6.68, open-text `#246539` 6.24 / 6.70 / 5.83, firm `#2b7440` 5.09 / 5.46 / 4.75.

The NH-yellow cap stays the brand stone, "today" and the selected route's halo (`#e2a400`, never text).

## Night (dark)

Asphalt `#0e0f0d` (map ground `#0b0c0a`, land `#1c1e19`), relief from the DEM on the high tier, the NH-yellow cap
`#f2b705` as the only accent.

| token | value | against land `#1c1e19` / ground `#0e0f0d` |
|---|---|---|
| `--late` | `#e7624b` | 5.00 / 5.72 |
| `--ontime` | `#5087e3` | 4.74 / 5.41 |
| `--open` | `#21b58f` | 6.46 / 7.39 |
| `--done` | `#7f7e75` | 4.12 / 4.71 |
| `--notstarted` / `--notstarted-2` | `#cdc9be` / `#8f8b80` | 10.16 / 4.94 |
| `--rail`, `--metro-neutral`, `--fast` | `#b49be0`, `#9fb1c4`, `#efece4` | 6.97, 7.65, 14.24 |
| `--map-state` | `#a6a293` | 6.57 / 7.51 |

`validate_palette.js "#e7624b,#5087e3,#21b58f" --mode dark --pairs all`, surface `#1c1e19` and `#0b0c0a`: **all
checks PASS** (CVD worst green↔coral ΔE 9.0 deutan, tritan 7.9; normal-vision floor 20.9; contrast ≥ 3:1).

Text on ground / surface `#171815` / surface-2 `#20211d`: ink 16.28 / 15.10 / 13.72, ink-2 11.62 / 10.78 / 9.79,
muted 7.64 / 7.09 / 6.44, late-text `#f08b78` 7.93 / 7.36 / 6.69, ontime-text `#8fb5f2` 9.21 / 8.54 / 7.76,
open-text `#4fcfa9` 9.91 / 9.19 / 8.35.

## The time machine's own key

The replay draws three states with the same hues: being built, not yet due (`--ontime`, 2 px); past its scheduled
date and still being built today (`--late`, 2.9 px, the heaviest line); past its scheduled date and not being built
today (`--done`, 1.1 px). The key under the slider says each in words.
