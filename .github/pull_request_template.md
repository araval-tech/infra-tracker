## What and why

<!-- What this changes for readers or for the code, and why. Link the issue: "Fixes #123". One concern per PR. -->

## How it was checked

<!-- Commands run, pages looked at, before / after numbers for performance changes. -->

## Checklist

- [ ] Branched from `master` as `feat/…`, `fix/…`, `data/…`, `docs/…` or `chore/…`; the title says what changes
- [ ] Tests added or updated, and the CI commands pass locally (`uv run --frozen pytest -q`; in `app/`, `npm run typecheck`)
- [ ] Every new or changed reader-facing string is in all 7 languages (en, hi, bn, mr, te, ta, gu) and
      `python3 scripts/i18n/check_all.py --live-en` passes (say if the translations are machine-made)
- [ ] UI checked in both themes (Field Atlas light and Night dark), at phone width (390 px) and on desktop: AA
      contrast, targets of at least 44 px, works with a keyboard and with reduced motion
- [ ] Screenshots for UI changes (before and after, phone and desktop)
- [ ] New facts or data link to their official source; no captcha-gated or login-only page is fetched; no personal data
- [ ] No new tracker or analytics event outside the consent gate (`docs/analytics.md`); the Survey of India boundary is untouched
- [ ] Docs updated where behaviour changed (README, `docs/architecture.md`, `app/DESIGN.md`, `docs/`)

## Screenshots

<!-- UI changes only. -->
