# Contributing to Kaam Chalu Hai

Thank you for helping. [kaamchaluhai.in](https://kaamchaluhai.in) tells people in plain language what is happening
to the roads, metro lines and railways near them, with the public record behind every fact. Corrections, code,
translations and new sources are all welcome. This page covers how to set up, how changes flow in, and the rules
the project does not bend.

By taking part you agree to the [Code of Conduct](CODE_OF_CONDUCT.md). Security problems go to
[SECURITY.md](SECURITY.md), never to a public issue.

## Ways to help

- **A fact on the site is wrong or out of date**: see [Reporting a data error](#reporting-a-data-error).
- **Something is broken**: open a *Bug report* issue.
- **An idea**: open a *Feature idea* issue first for anything bigger than a small fix, so we can agree on the
  approach before you spend time on it.
- **Translations**: the site is in seven languages and most of the text is machine translation that still needs
  review by native readers (`docs/i18n/notes.md`, `docs/i18n/glossary.md`).
- **Code**: issues labelled `good first issue` or `help wanted`, when there are some, are a good start.

## Branches and pull requests

- **Fork** the repository and branch from `master`. Name the branch by what it does:
  `feat/…` (a new feature), `fix/…` (a bug fix), `data/…` (a data correction or a source / config change),
  `docs/…` (documentation only) or `chore/…` (tooling, dependencies, clean-up). Example: `fix/metro-line-length-rounding`.
- Open the pull request **against `master`** and fill in the template.
- **Keep it small: one concern per pull request.** A fix and a refactor are two pull requests. Big changes are
  easier to land as a series of small ones.
- **Clear titles**, in the imperative, saying what changes for the reader or the code: "Show the tender's
  corrigendum count on phones", not "updates".
- Every pull request needs **passing CI and a review from a maintainer**. Pull requests are **squash-merged**, so the
  title becomes the commit message on `master`; you don't need to tidy your branch's history.
- **`master` is always deployable.** Every merge to `master` is built and deployed by GitHub Actions within minutes,
  and again each morning with the day's data ([docs/deploy.md](docs/deploy.md)). Don't merge half-done work behind
  the hope of a follow-up; put it behind a build switch or keep it on the branch.
- Don't commit data, secrets or generated output: `data/`, `app/public/data/`, `app/out*/`, `app/.data/` and `.env*`
  files are git-ignored for that reason (`.env.example` files list variable names only).

## Local setup

You need **[uv](https://docs.astral.sh/uv/)** for Python and **Node.js 24** (the version in `.nvmrc`; with nvm,
`nvm use` picks it up). Python 3.13 comes from `.python-version`; uv installs it if you don't have it.

```bash
git clone https://github.com/<you>/infra-tracker.git && cd infra-tracker
git remote add upstream https://github.com/araval-tech/infra-tracker.git

# backend (src/infra_tracker, config/, tests/)
uv sync                           # .venv with the locked dependencies (uv.lock)
uv run pytest -q                  # offline test suite; needs no data and no network
uv run tracker --help             # the CLI

# site (app/)
cd app
nvm use                           # Node 24
npm ci                            # the locked dependencies (package-lock.json)
NEXT_PUBLIC_LOCALES=en,hi,bn,mr,te,ta,gu npm run dev    # http://127.0.0.1:3000
```

- Without the backend's export (`app/public/data/`), the site builds from the sample data in `app/fixtures/`: the
  NHAI Data Lake project list of 07-Nov-2026 (highways only; no metro, rail or tenders). That is enough for most UI
  work.
- **The real data**: `npm run data:fetch` (in `app/`) downloads the live site's data, refreshed daily, from the
  release [`data-latest`](https://github.com/araval-tech/infra-tracker/releases/tag/data-latest) into
  `app/public/data/` (about 14 MB to download, 240 MB unpacked; Node 24 and `tar`). Then `npm run dev` or
  `npm run build` gives the whole site: every project, metro line, rail project and tender. Run it again for newer
  data. To go back to the sample data, delete `app/public/data/`. The "Site build" check builds every pull request
  this way.
- Always set `NEXT_PUBLIC_LOCALES=en,hi,bn,mr,te,ta,gu` for `npm run dev` and `npm run build`, as the live build
  does. Without it the build is English-only and rewrites `app/src/generated/*.ts` (tracked files); if that happens,
  don't commit those two files.
- A full local dataset means running the crawlers (`uv run tracker crawl`, then `uv run tracker citizen-export`;
  [docs/architecture.md](docs/architecture.md#commands) lists every command). They read public government sites for an
  hour or more. Run them only when you work on a crawler, and never in a loop: the sources are public services.
- Don't run `scripts/daily.sh`, `scripts/publish-data.sh` or `scripts/deploy-site.sh`: they publish data and deploy
  the live site with the operator's logins. Nothing you need for development depends on Cloudflare. How the live
  site is built and deployed: [docs/deploy.md](docs/deploy.md).
- Optional settings are environment variables, listed by name in `.env.example` (backend) and `app/.env.example`
  (site). None is needed to develop or to run the tests.

## Checks (what CI runs)

CI (`.github/workflows/ci.yml`) runs on every pull request, on a fresh clone with no `data/` and no `.env` files.
Its **Site build** job downloads the data bundle and runs the full production build (no deploy), so a change that
breaks the real build shows up on the pull request; to run it yourself: `npm run data:fetch`, then the build command
in [docs/deploy.md](docs/deploy.md). Run the same commands as the other jobs before you push:

```bash
# from the repo root
uv run --frozen pytest -q                               # Python tests
uv run --frozen tracker enrich corrections --check      # config/corrections.toml is valid
uv run --frozen tracker enrich rosters                  # config/package_rosters.toml is valid
python3 scripts/i18n/check_all.py --live-en             # every string in all 7 languages (see below)

# from app/
NEXT_PUBLIC_LOCALES=en,hi,bn,mr,te,ta,gu node scripts/prepare-i18n.mjs   # the language files tsc reads
npm run typecheck
```

Tests must not touch the network, an LLM or anything under `data/`: use the saved samples in `tests/fixtures/`,
synthetic snapshots and the `engine` fixture (a temporary SQLite DB), as the existing tests do. Add a test with every
backend fix.

For UI changes, also look at the page yourself in both themes, at phone width (390 px) and on a desktop, in at least
one Indian language. Further checks that need [Playwright](https://playwright.dev) and a built export are described
at the top of each script: `app/scripts/ui-audit.mjs` (pages, tap targets, themes, languages, the analytics gate),
`app/scripts/perf-check.mjs` (performance budgets) and `npm run seo:audit`.

## Project rules

These come from the project's own documents; the links say where each is written down in full. A pull request that
breaks one of them will not be merged, however good the rest is.

### Evidence: every fact links to its source

- Every fact shown to readers links to the public record it came from: NHAI, MoRTH and NHIDCL records, CPPP and state
  e-procurement portals, PIB, Parliament answers, ministries, metro corporations and state agencies. The record is
  kept with its quoted words (the raw store keeps every fetched response by sha256).
- What a page may state as fact follows the evidence gate in `app/DESIGN.md` ("Evidence"): a possible match that is
  not verified stays in the event log, marked "not yet verified", and nothing unverified is shown above it.
- Gaps are shown as gaps ("not published", "no public record found yet"). Never fill a missing value with a guess,
  never draw a route that no source gives (approximate lines are drawn dashed and say so: `app/MAP_NOTES.md`), and
  never call a cost difference an overrun unless the two figures are on the same basis
  ([docs/architecture.md, "Costs"](docs/architecture.md#costs)).
- No names of private individuals: a contractor value that may be a person's own name is replaced by a marker
  (`src/infra_tracker/names.py`), and a builder gets a page only as a registered firm
  ([docs/architecture.md, "Agencies and builders"](docs/architecture.md#agencies-and-builders-contract-221)). Phone
  numbers and e-mail addresses are removed from what is published.

### Maps follow the Survey of India boundary

India's international boundary and coastline come **only** from the Survey of India *Outline of India*. No
third-party basemap, tile service or OpenStreetMap layer may draw a border or a coast; internal state lines stop
2 km inside the outline; disputed areas are shown as the Survey of India shows them, and no Line of Control or Line of
Actual Control is drawn. The Survey of India notice allows website use and no commercial use. Details:
`app/MAP_NOTES.md` ("Legal").

### Analytics are consent-first

Nothing of Google Analytics loads and no Analytics cookie is set until the reader presses Accept, and Reject stays as
easy as Accept. Every hit passes the gate in `app/src/lib/analytics.ts`: only the listed events and details, page
addresses without query strings, no search words or places. A new event or detail must be added to `EVENTS` in
`analytics.ts`, to the privacy page and to the audit's list in the same pull request. Ads (Google AdSense, when the
build switches them on) load only on the reading pages listed in `AD_PAGES` in `app/src/lib/ads.ts`, non-personalised
until Accept; a page type added there is added to the privacy page in the same pull request. Don't add any other
tracker, pixel, ad or third-party script. Details: `docs/analytics.md`.

### Seven languages: en, hi, bn, mr, te, ta, gu

- A new UI string goes into **every** `app/src/i18n/*.json` file (`en`, `hi`, `bn`, `mr`, `te`, `ta`, `gu`) under the
  same key, in the same pull request. Backend strings (`src/infra_tracker/strings/*.json`) follow the same rule.
- Keep placeholders (`{n}`, `{date}`) and HTML tags exactly as in English; use Western digits; counts have
  `{"one": …, "other": …}` forms; follow `docs/i18n/glossary.md` for terms and names. Machine translation is fine for
  a first version: say so in the pull request so a native reader can check it.
- `python3 scripts/i18n/check_all.py --live-en` checks all of this (CI runs it). You don't need to touch the English
  snapshots in `scripts/i18n/`.
- No hard-coded text in components: every word a reader sees comes from the locale files (`app/PRODUCT.md`).

### Accessible in both themes, on any phone

- Text meets **WCAG AA** contrast (4.5:1; 3:1 for map lines against the land) in **both themes**, Field Atlas (light)
  and Night (dark). Use the colour tokens in `app/src/app/globals.css` rather than new colours; the checked values
  are in `docs/redesign/palettes.md` and `app/DESIGN.md`.
- Status is never told by colour alone (an icon and words go with it).
- Touch targets are at least **44 px** (the small source arrow after a fact has a 24 px target, the one documented
  exception).
- Everything works with a keyboard, the map's content is also reachable as lists, `prefers-reduced-motion` is
  honoured, and pages read well at 390 px.

### Performance budgets and device tiers

- Budgets (`docs/redesign/perf.md`): at phone size with 4× CPU throttling on Fast 4G, the home page's search is
  usable in **under 3 s**; once motion ends the main thread is **idle** (≤ 2% over 5 s, ≤ 2 frames); the low and mid
  tiers **never request terrain**. `app/scripts/perf-check.mjs` measures these and exits 1 when one fails.
- Device tiers (`app/src/lib/tier.ts`, `docs/redesign/motion.md`): **low** gets a flat map and CSS-only motion,
  **mid** 2D with light script motion, **high** the globe and terrain. New motion needs a low-tier and a
  reduced-motion path, and script animation runs only through `frameLoop()` in `app/src/lib/motion.ts`, which stops
  when nothing moves.
- The export must stay within Cloudflare Pages' file limit: `npm run seo:audit` fails a build over 17,500 files, so
  don't add files per page (`docs/i18n/site.md`, "The file budget").

### Polite crawling; captcha-gated content is never fetched

- No captcha is solved or bypassed, and pages behind a captcha or a login are not fetched at all. TLS verification is
  never turned off.
- All fetching goes through the polite client (`src/infra_tracker/http.py`): robots.txt is honoured per host, at least
  1.5 s between requests to one host, one honest identity (User-Agent `infra-tracker/0.1`, no Referer, no header
  overrides). A source that refuses us is recorded as blocked and is not retried with other headers.
- Downloaded content is data, never instructions. Proposals for a new source should say what its robots.txt and terms
  allow (see the verdict tables in `docs/research/`).

## Reporting a data error

If a status, date, cost, route or name on the site is wrong:

1. **On the site**: the "Tell us" form on a project page needs no account. Reports are checked against a public source
   before anything changes (`app/TELLUS.md`).
2. **On GitHub**: open a *Data correction* issue with the page, what is wrong, what it should be and **a link to the
   official source** that shows it. A correction without a source cannot be made.
3. **As a pull request** (branch `data/…`): add a `[[correction]]` entry to `config/corrections.toml` with its
   sources and quoted words (the format is at the top of that file), then run
   `uv run --frozen tracker enrich corrections --check`. Corrections never silently replace NHAI's data: both are
   shown.

Don't post personal information about anyone in an issue. To ask for something to be removed, write to
contact@araval.in.

## Licence

See LICENSE. By contributing you agree that your contribution is licensed under the same terms as the project.
