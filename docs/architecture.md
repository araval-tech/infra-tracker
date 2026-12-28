# Architecture and technical reference

How [kaamchaluhai.in](https://kaamchaluhai.in) is built, end to end: the crawler and exporter (Python, `src/infra_tracker/`,
`config/`, `tests/`) and the static site (Next.js, `app/`). This is the detail that used to live in the README: every
command, source, registry and table. For what the project is and a quick start, see the [README](../README.md); for
setup, branching, the checks CI runs and the project rules, see [CONTRIBUTING.md](../CONTRIBUTING.md).

The site's own documents are in `app/` (`DESIGN.md`, `MAP_NOTES.md`, `TELLUS.md`, `PRODUCT.md`) and `docs/` (analytics,
SEO, R2, languages, the redesign and its performance budgets).

## Contents

- [Overview](#overview)
- [Where the data comes from](#where-the-data-comes-from)
- [The backend in brief](#the-backend-in-brief)
- [Setup](#setup)
- [Commands](#commands)
- [Sources](#sources)
- [GePNIC tender portals (CPPP + state / UT eProcurement)](#gepnic-tender-portals-cppp--state--ut-eprocurement)
- [NHAI Data Lake registry](#nhai-data-lake-registry)
- [Rail registry (Indian Railways, DFC, high-speed rail)](#rail-registry-indian-railways-dfc-high-speed-rail)
- [State-built expressways (UPEIDA, HSIIDC, MSRDC, …)](#state-built-expressways-upeida-hsiidc-msrdc-)
- [Metro and RRTS registry](#metro-and-rrts-registry)
- [Citizen export (contract v2)](#citizen-export-contract-v2)
- [Agencies and builders (contract 2.21)](#agencies-and-builders-contract-221)
- [Hosting (Cloudflare Pages) and "Tell us" reports](#hosting-cloudflare-pages-and-tell-us-reports)
- [Corridors and enrichment (every project, not just the seed)](#corridors-and-enrichment-every-project-not-just-the-seed)
- [Contract awards (NHAI MIS lists + contractors' exchange filings)](#contract-awards-nhai-mis-lists--contractors-exchange-filings)
- [NHIDCL monthly status register](#nhidcl-monthly-status-register)
- [MoSPI monthly Flash Report (road works of Rs 150 crore and above)](#mospi-monthly-flash-report-road-works-of-rs-150-crore-and-above)
- [NH network map (approximate routes along the NH)](#nh-network-map-approximate-routes-along-the-nh)
- [Traced lines for every project](#traced-lines-for-every-project)
- [NHAI "Completed & PCC/PCOD Issue" list (opening evidence)](#nhai-completed--pccpcod-issue-list-opening-evidence)
- [The Metro Rail Guy (specialist tier)](#the-metro-rail-guy-specialist-tier)
- [Daily schedule (the maintainer's machine)](#daily-schedule-the-maintainers-machine)
- [Data model (SQLite at `data/tracker.db`; SQLAlchemy Core, Postgres-portable)](#data-model-sqlite-at-datatrackerdb-sqlalchemy-core-postgres-portable)
- [Linking](#linking)
- [Costs](#costs)
- [Model calls: headless Claude Code, never a paid API](#model-calls-headless-claude-code-never-a-paid-api)
- [LLM step (opt-in)](#llm-step-opt-in)
- [Layout](#layout)
- [What's next](#whats-next)

## Overview

```
official sources ──► tracker crawl ──► data/  (raw store: every response by sha256, plus a SQLite DB)
 (NHAI, CPPP, PIB,                       │
  Parliament, …)                         ├─ parse, diff, rule extraction ──► registry snapshots, events, costs
                                         ├─ link ──► tenders and documents matched to projects
                                         └─ tracker citizen-export ──► app/public/data/  (JSON + GeoJSON, contract v2)

app/  (Next.js 16 static export) ── npm run build ──► app/out/ ──► Cloudflare Pages (+ R2 for per-project files)
```

- **Backend** (`src/infra_tracker/`, `config/`, `tests/`): Python 3.13 managed with [uv](https://docs.astral.sh/uv/),
  httpx, SQLAlchemy Core on SQLite, pdfplumber, a Typer CLI called `tracker`. Crawling is rule-based and polite
  (robots.txt, at least 1.5 s between requests to a host, one honest User-Agent, nothing behind a login or captcha).
  The daily run's model work (readable tender titles, award filings, enrichment) is headless Claude Code (`claude -p`),
  capped in runs, never a paid API ("Model calls").
- **Site** (`app/`): Next.js 16 (`output: 'export'`), React 19, TypeScript, MapLibre GL 6 with self-hosted PMTiles.
  No server runtime and no third-party tile service; Cloudflare Pages Functions handle the "Tell us" form, map range
  requests and the per-project files kept in R2. Analytics are consent-first (nothing loads before a reader accepts).
- **Daily run**: `scripts/daily.sh`, run by a systemd timer on the maintainer's machine, crawls, links, exports and
  publishes the data as a bundle on the release `data-latest`. **Deploy**: GitHub Actions builds `master` with the
  newest bundle and deploys it, on every merge and after each daily bundle (`docs/deploy.md`).

## Where the data comes from

Every fact on the site links to the record it came from. The main sources:

| Source | What it gives |
|---|---|
| [NHAI Data Lake](https://datalakeg.nhai.gov.in/nhai/MISC/DataLakeGISDashboard) (open GeoServer layers) | the national registry: NHAI, MoRTH and NHIDCL projects, stage, cost, scheduled completion, progress, routes, internal state lines, constituency centre points |
| [CPPP](https://etenders.gov.in) and state / UT e-procurement portals (GePNIC) | tenders, their values and every corrigendum (bid-date extensions, re-tenders) |
| [PIB](https://pib.gov.in) press releases | sanctions, Cabinet approvals, openings, costs |
| Parliament answers ([Lok Sabha](https://sansad.in/ls), Rajya Sabha) | status, revised dates and costs, from the answers and their annexure tables |
| NHAI MIS lists, the NHIDCL status register, IHMCL's fee-plaza list | contract awards, completions and openings, status of NHIDCL works |
| [MoSPI's monthly Flash Report](https://www.mospi.gov.in/) (PAIMANA, projects of Rs 150 crore and above) | road works the state PWD NH wings build for MoRTH; approval month, original / revised target month and cost, progress for NHAI, MoRTH and NHIDCL works, rail projects and metro phases / lines |
| Metro corporations, NHSRCL / RVNL / IRCON / K-RIDE, state road and expressway agencies, data.gov.in | metro, rail, state expressway, state highway and city road records |
| Contractors' stock-exchange filings, news reports | awards and events, each with its quoted words; which of them a page may state as fact is set by the evidence rules in `app/DESIGN.md` ("Evidence") |

The full list of sources, how each is read and which ones are blocked or skipped is below
(["Sources"](#sources) and the per-registry sections).

### Data and map credits

- **Survey of India**: India's international boundary and coastline come only from the Survey of India
  *Outline of India*, used under its notice (individual, internal, educational, research and website use; no
  commercial use). No other source draws the border or the coast. See `app/MAP_NOTES.md`.
- **The basemap** (`app/public/geo/basemap.pmtiles`, `india-lo.geojson`) is built by `app/scripts/geo/build_basemap.py`
  from that Survey of India outline and the internal state edges of the NHAI Data Lake's state layer, clipped 2 km
  inside the outline. It contains no OpenStreetMap data. Provenance and hashes: `app/public/geo/geo-manifest.json`.
- **The detail basemap** (`app/public/data/geo/detail.pmtiles`, 19-Dec-2026): OpenStreetMap's roads, railways,
  rivers, lakes and towns under the map, built by `tracker basemap build` (`src/infra_tracker/basemap.py`) from the
  national OpenStreetMap context and clipped to the Survey of India land of the basemap above (widened by 1 km). It
  draws no boundary. Credit: © OpenStreetMap contributors (ODbL). See `app/MAP_NOTES.md`.
- **Routes**: NHAI, MoRTH and NHIDCL highway routes come from the NHAI Data Lake. Approximate lines are drawn dashed
  and labelled as approximate; a project with no published route is not drawn. Some approximate lines follow the NH on
  the Data Lake's own NH network map (`nh_network_of_india_new`) between two places named in the work's title (places:
  GeoNames); they are still approximate and say so.
- **MoSPI**: the monthly Flash Report (Ministry of Statistics and Programme Implementation, generated from its PAIMANA
  portal from what the line ministries report) is reused under MoSPI's copyright policy: reuse allowed with prominent
  attribution, data marked as modified where it is, never presented as MoSPI's official statistics. The site cites the
  report and quotes the row.
- **OpenStreetMap**: rail lines and stations, state expressway routes and state highway / city road lines are derived
  from OpenStreetMap through Overpass queries, metro / RRTS lines and stations from a local extract (see "OpenStreetMap
  extract, monthly" below):
  **© OpenStreetMap contributors**, licensed under the [Open Database License (ODbL) 1.0](https://opendatacommons.org/licenses/odbl/1-0/);
  these derived layers are ODbL too (see [openstreetmap.org/copyright](https://www.openstreetmap.org/copyright)).
- **GeoNames**: city and town names and positions for map labels and town search, from [GeoNames](https://www.geonames.org/),
  licensed under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).
- **AWS Terrain Tiles** (SRTM, GMTED2010, ETOPO1; public domain): relief on capable devices only.
- Government records (NHAI, MoRTH, NHIDCL, CPPP and state portals, PIB, Parliament, ministries, metro corporations)
  are public documents; the site quotes and links them.

Fonts, libraries and the rest of the credits: `app/THIRD_PARTY_NOTICES.md`.

## The backend in brief

The backend has two layers:

- **Registry** (national): every NHAI, MoRTH and NHIDCL project in the NHAI Data Lake, snapshotted daily; field-level
  change history between snapshots (status, scheduled completion, cost, progress, appointed date) is the delay /
  overrun signal over time. Exported for the citizen site (`app/`, Next.js) as contract v2 in `app/public/data/`.
  Metro / RRTS, rail, state expressways, state highways and city roads have registries of their own (below).
- **Deep tracking** (per project): one project followed across government sources (tenders, corrigenda, PIB,
  Parliament, news) into a single timeline from concept to completion, with planned vs actual dates and a cost
  lineage (every cost figure with its kind, basis and date; overruns only computed between matching bases).

Seed project: **Jagtial–Karimnagar 4-laning, NH-563, Telangana** (58.866 km, NHAI Telangana Division,
BOT (Toll) under NH(O) / DBFOT). Configured in `config/projects.toml`.

```
crawl  ──► raw store (data/raw/<source>/<date>/<sha256>.<ext>, deduped by hash) + fetches table
   │
   ├─ parse ─► tenders + tender_versions (versioned snapshots) + corrigenda │ documents
   ├─ diff  ─► change events (bid date extended, new corrigendum, delisted, value revised)
   └─ extract (rules) ─► stage events + cost figures
link   ──► rule score per (project, item) ─► accepted │ review │ rejected   [+ optional LLM step]
       ──► tender costs (Tender Value; EMD-derived with calibrated ratio; balance-work signals)
timeline / report ──► terminal table │ reports/<slug>.html
```

## Setup

```bash
uv sync                      # Python 3.13 venv (.venv) + deps
uv run pytest -q             # offline tests against saved real fixtures and synthetic snapshots (LLM mocked)
```

No browser is needed: every implemented source works with plain HTTP (httpx). Optional settings (data and config
locations, the LLM step) are environment variables, listed by name in `.env.example`; the site's are in
`app/.env.example`.

The tests need no data and no network. The sample data is the NHAI Data Lake project list of 07-Nov-2026 (no metro,
rail or tenders); a full local dataset means running the crawlers (`uv run tracker crawl`, then
`uv run tracker citizen-export`), which reads public government sites for an hour or more. Please do not run full
crawls over and over: the sources are public services. [CONTRIBUTING.md](../CONTRIBUTING.md) has the checks CI runs.

## Commands

```bash
uv run tracker crawl                     # all sources (cppp, pib, sansad, news, nhai, nhai_dl, egazette, mospi, bse, cag)
uv run tracker crawl -s cppp             # one source; repeat -s for several
uv run tracker crawl -s cppp --details all --corrigenda all   # re-fetch every detail page + every corrigendum history
uv run tracker link                      # rule-based linking (no LLM)
uv run tracker link --llm                # + LLM step (opt-in; see below)
uv run tracker timeline jagtial-karimnagar-nh563   # terminal tables
uv run tracker report jagtial-karimnagar-nh563     # -> reports/jagtial-karimnagar-nh563.html
uv run tracker review jagtial-karimnagar-nh563     # list the review queue
uv run tracker review jagtial-karimnagar-nh563 --accept <item-id-prefix> --reject <item-id-prefix>
uv run tracker reextract                 # re-run rule extraction over stored documents (offline) + re-link
uv run tracker export --out web/public/data   # DB -> JSON for the web UI + web/dist/tracker.html (public mode)
uv run tracker snapshot nhai             # NHAI Data Lake only: every layer -> registry tables (also part of crawl)
uv run tracker snapshot nhai --offline   # re-ingest the latest stored snapshot of each layer (no network)
uv run tracker places-fetch              # once: GeoNames India places + alternate names -> data/originals/geonames (CC BY 4.0)
uv run tracker citizen-export            # citizen site data -> app/public/data (contract v2; PMTiles when tippecanoe is available)
uv run python -m infra_tracker.citizen_export --check   # validate app/public/data against the contract
scripts/daily.sh                         # what the daily timer runs: crawl, link, export, citizen-export (model steps: `claude -p` only)
uv run tracker sources                   # each source: last run, short reason, records held, last successful fetch
uv run tracker dedupe-costs              # migration: whole-rupee amounts, one row per duplicated figure (backs up the DB first)
uv run tracker awards daily              # contract awards: NHAI MIS lists (weekly) + company filings (new), <= 20 `claude -p` runs
uv run tracker awards backfill           # one-time: 24 months of lists and filings (<= 300 `claude -p` runs, cached)
uv run tracker nhidcl run                # NHIDCL monthly status register (page weekly, new report PDFs) -> NHIDCL record status
uv run tracker awards status --notable   # counts, unlinked reasons, LLM spend; re-awards the Data Lake does not show
uv run tracker awards relink             # offline: re-extract filings (rules), re-link, re-publish events / costs
uv run tracker tenders crawl             # every GePNIC state / central portal except CPPP etenders, in parallel (see below)
uv run tracker tenders crawl -p rj -p tn # some portals; `-p all` adds cppp; --max-minutes N per portal (default 110)
uv run tracker tenders sites             # agencies' own tender pages, not GePNIC (CG PWD, APCRDA, NHAI, NHIDCL, NHSRCL, RVNL, K-RIDE)
uv run tracker tenders portals           # per portal: status, orgs total / selected, tenders kept, corrigendum histories
uv run tracker tenders orgs -p hr        # every org seen with its tender count and include / exclude decision (review)
uv run tracker tenders classify          # re-run sector / kind / mode / state / district rules over stored tenders (offline)
uv run tracker tenders link              # tenders -> registry projects (NHAI / MoRTH / NHIDCL + configured providers)
uv run tracker tenders titles            # readable titles: new titles to `claude -p` (cached per title; --llm-calls, default 40), counts
uv run tracker tenders titles --no-llm --report   # only the counts: how many titles the check accepted, and why not
uv run tracker tenders titles --batch --llm-budget 6   # paid API only (TRACKER_LLM_BACKEND=api): a backfill through the Message Batches API
uv run tracker tenders titles --dump F / --import F    # carry stored rewrites to another copy of the database (JSON lines)
uv run tracker tenders export            # only the citizen tender files (also written by citizen-export)
uv run tracker tenders stats             # totals by portal, sector, state; most-extended tenders outside NHAI
uv run tracker nh-export                 # only nh/index.json: MoRTH's NH list + the live tenders naming each NH (also written by citizen-export)
uv run tracker builders-export           # only agencies/ + builders/ (agency and builder pages; also written by citizen-export)
uv run tracker enrich corridors          # corridors from NHAI corridor codes + config/corridors.toml + name stems; approx routes
uv run tracker enrich daily              # corridors, PIB / Parliament / news-plan crawls, tender links, corrections, rules, <= 100 `claude -p` runs
uv run tracker enrich backfill           # one-off: PIB from 2021-11, 500 MoRTH answers, the whole news plan, <= 1,000 `claude -p` runs
uv run tracker enrich extract            # offline: rule events + costs from every stored PIB / Parliament / news document
uv run tracker enrich llm --calls 100    # the model on candidate documents only (quote-verified; stops at the first usage-limit error)
uv run tracker enrich corrections --check   # validate config/corrections.toml (applied by daily / extract)
uv run tracker enrich rosters            # validate config/package_rosters.toml (read by citizen-export)
uv run tracker enrich link-tenders       # tenders -> corridors (tender_link hook) -> the package they name
uv run tracker enrich status             # table counts, events by type, last runs, news query budget
uv run tracker rail run                  # rail: PIB + Lok Sabha + agency pages -> rail snapshot -> "rail" tender links (daily)
uv run tracker rail crawl -s sansad --max-answers 450   # one rail source, larger backfill
uv run tracker rail snapshot --offline-geo               # rebuild rail projects from stored documents only
uv run tracker rail show rail-ecr-dhanbad-sonnagar-3rd-line   # one project: resolved fields + every fact and source
uv run tracker rail llm --pending                       # documents the rail rules could not read ("LLM pending")
uv run tracker rail llm && uv run tracker rail snapshot --offline-geo   # opt-in LLM pass (stops at the first credit error), then use it
uv run tracker sx run                    # state-built expressways: agency pages (weekly) + PDFs, PIB, Mahasamvad, news -> snapshot
uv run tracker sx show upeida-ganga-expressway   # one state expressway: fields, cost comparisons, every fact + source
uv run tracker datagov run               # data.gov.in (OGD) project tables: catalogue (weekly) -> kept datasets (when `updated` changes) -> link -> publish
uv run tracker datagov status            # datasets catalogued / kept / skipped, rows, facts published by domain, rows held (relink: offline)
uv run tracker mospi run                 # MoSPI Flash Report: publications list (weekly), the newest PDF when new -> link -> MoRTH records -> publish
uv run tracker mospi status --held       # road, railway and metro rows of the newest edition without a 1:1 record (and why); relink: offline
uv run tracker mospi nh-network          # NHAI Data Lake NH network map (monthly) -> nh_network (approximate routes along the NH)
uv run tracker traces run                # a traced line for every project without one (route_traces.py; ~2 min, no network)
uv run tracker traces status             # per group: traced, rejected by the checks, not traced and why (also: rejects, show <id>)
uv run tracker metro daily               # metro / RRTS: crawl (rules only) -> facts -> registry snapshot (daily)
uv run tracker metro crawl -s pib -s sansad   # some metro sources (pib sansad corp news osm wiki); --offline re-parses OSM
uv run tracker metro extract --force     # re-run the deterministic extractors over every stored metro document
uv run tracker metro extract --llm       # + the LLM pass (cached; 150 calls in total over all runs)
uv run tracker metro snapshot            # resolve facts -> one registry row per line, versions + change events
uv run tracker metro link-tenders        # tenders -> metro lines (also run by `tracker tenders link` as a provider)
uv run tracker metro tenders-crawl       # metro corporations' own tender pages (GMRC, Pune Metro, CMRL awards; daily)
uv run tracker metro status              # documents, facts, sources, lines by status
```

Timing on the maintainer's machine (2026-11-07): first full crawl **908 s** (CPPP 660 s for the org list, the 434-row
NHAI listing, 434 detail pages and 4 corrigendum histories; news 154 s; Parliament 63 s; PIB 21 s; NHAI 9 s).
A re-crawl of everything took **250 s** (CPPP 13.5 s: listing + the 2 seed tenders' details and histories,
because no listing row had changed; most of the rest is Bing/GDELT backoff and PIB/sansad searches) and
emitted 0 new events. It also reported 6 spurious "changed" events caused by a bookkeeping flag; that was
fixed (with a test), and a CPPP re-crawl after the fix reported 0 new / 0 changed in ~14 s.
The first CPPP crawl with `--corrigenda auto` (2026-11-07) backfilled the corrigendum history of every tender that
lists one: **959 s** for 238 detail pages and 399 history pages, no errors; 238 tenders now hold a history (193 with
date corrigenda, all 193 of which moved the deadline later: median slip 38 days, median single extension 15 days).

`crawl` is idempotent: events have deterministic ids, so a re-run prints only events that are new or
whose content changed (e.g. a corrigendum history superseding a diff-detected extension). Each CPPP
fetch writes a new `tender_versions` row only when the tracked fields change.

CPPP detail-page policy (`--details auto`, the default): fetch detail pages for tenders that are new,
whose listing row changed, that match a seed project, or whose corrigendum history the DB does not hold
yet. Corrigendum histories (`--corrigenda auto`, the default): every NHAI tender whose detail page lists a
corrigendum gets its full history (one page per corrigendum type), so slip watch counts every extension
exactly; a history is re-fetched only when the newest listed corrigendum is not in it, or (Date type) when
the listing row's dates moved. The first run fetches all ~434 detail pages; the first run with `auto`
histories backfilled 236 tenders (see Timing); later daily runs fetch only changes. If a history page fails,
that tender falls back to the corrigendum number in its title (shown as "~n" and said so on the page).

## Sources

| # | Source | Status | How / why |
|---|--------|--------|-----------|
| 1 | **CPPP etenders.gov.in — NHAI and other central infrastructure orgs** | **works** | Since 2026-11-08 the `cppp` source is the generic GePNIC crawler (`sources/gepnic.py`) on etenders.gov.in: every selected org (NHAI, DMRC, BMRCL, MPMRCL, UPMRC, NCRTC, NHSRCL, IRCON, K-RIDE, Indian Port Rail, …), NHAI exactly as before. Org list → NHAI listing (all 434 rows on one page, no pagination) → each detail page → "View Corrigendum History" popups. No captcha on these pages. Tapestry links are session-bound (`session=T&sp=…`): one cookie jar, links followed from the page just fetched, never stored; a "Stale Session" page triggers one re-walk from the org list. The history popup has a JS `window.name` check that only redirects browsers; the HTML is served as-is. |
| 1b | **GePNIC eProcurement portals: CPPP eprocure.gov.in + state / UT portals** | **works** (see "GePNIC tender portals") | Same software and crawl as CPPP, one config entry per portal in `config/portals.toml`; infrastructure orgs only (org selection reviewable in `portal_orgs`). Maharashtra (robots.txt disallows all) and Manipur (no open org list) are not crawled; AP, Telangana, Bihar, Chhattisgarh, Gujarat and Karnataka are not GePNIC (Chhattisgarh PWD's and APCRDA's own lists are read: "State departments' own tender pages"; Karnataka's KPPP since 10-Dec-2026: "Karnataka's KPPP"). |
| 1a | CPPP results / AOC, Tender Status, Archive, Cancelled/Retendered, Latest Corrigendums search, site search, document downloads | **gated** | Captcha on every one of these (server-side captcha component on the GeM-CPPP "Results of Tenders" SPA too). Not scraped. So **awards/AOC are not visible from CPPP** in this MVP. The portal's "Awards" page is the portal's own prizes, not contract awards. |
| 2 | **PIB press releases** | **works** | `AdvanceSearch.aspx` ASP.NET postback (form serialised like a browser), keyword search 2017→today (matches titles only), then `PressReleasePage.aspx?PRID=…`. No captcha. robots.txt returns an HTML page (no rules). |
| 3 | **Parliament Q&A (sansad.in)** | **works** | Lok Sabha JSON API `api_ls/question/qetFilteredQuestionsAns` (LS 17 + 18); its keyword only matches the *subject*, so we search "563", "Telangana" and place names, keep road-ministry highway questions, download the answer PDF (pypdf) and look for the project inside. Rajya Sabha: `integration.rajyasabha.digital/rsdebate/api/question/search-questions` (title search). The rsdoc.nic.in full-text endpoint takes a raw SQL WHERE fragment from the browser; deliberately **not used**. No robots.txt on these hosts. |
| 4 | **News** | **works (Bing)** | **Google News RSS is disallowed by news.google.com/robots.txt** (`Disallow: /`, no allow for `/rss`), so that backend stops at the robots check and is recorded as blocked. Bing News RSS (`/news/search?format=rss`) is allowed by bing.com/robots.txt and is the default; note its feed text says results are for "personal, non-commercial use" in an RSS aggregator — check that before any commercial use. GDELT DOC API is a second backend (≤1 request / 5 s; we wait 6 s); it returned 429 on early probes and worked in the full crawl; it only covers ~3 months. For candidate items the publisher article is fetched (robots checked per host) to give extraction more than the headline. |
| 5 | **NHAI Data Lake** (GeoServer WFS behind NHAI's public GIS dashboard) | **works** | `datalakew.nhai.gov.in/geoserver/NHAI/ows` GetFeature → GeoJSON, no auth or captcha; robots.txt is 404 (= allowed). One GET per layer per run, ≥ 2.5 s apart, no retries. Layers: `adv_upc_wise_alignments_wfs_layers` (1,809 NHAI projects by UPC, attributes), `upc_based_allignment_of_nhai_projects` (routes, 1,010 UPCs, 912 of them in the project list), `adv_upc_wise_alignments_layers` (an alignment for all 1,809 UPCs, only `upc` and `geom` requested, ~200 MB, monthly: the route of a record the first layer has none for, drawn only when it fits the record), `morth_link_projects` (4,535 features = 1,584 PMIS projects), `nhidcl_link_projects` (1,089 = 224), `tbl_india_state_boundary` (36 current states/UTs) and `Adv_India_Parliament_Info` (543 constituency names, no polygons) monthly. Never fetched: land / plot / arbitration / owner layers and `_UAT` layers (guarded in code + test). See "NHAI Data Lake" below. |
| 5a | nhai.gov.in | **partial** | SPA. Works without captcha: static `assets/json/get_<stage>_projects.json` (DPR in progress / to be awarded / under implementation / O&M / target in CFY) — but **Last-Modified 2024-02-09**, so it is a stale snapshot (shown as such); and `POST /nhai/api/press-release` (titles + PDF links; none mention NH-563). The tender/news API calls carry captcha fields and are not used. |
| 5b | eGazette (NH Act 3A/3D) | **skipped** | Server sends an incomplete TLS chain (missing Let's Encrypt intermediate), so strict clients fail; search is an ASP.NET postback flow not yet mapped; captcha status unknown. A per-run probe records the outcome. |
| 5c | MoSPI PAIMANA (ipm.mospi.gov.in) + flash reports (www.mospi.gov.in) | **unreachable / skipped** | ipm.mospi.gov.in: TLS certificate expired (checked 2026-11-07); we don't disable certificate checks. www.mospi.gov.in is a React SPA whose bundle exposes no public flash-report endpoint. The seed project isn't under implementation, so it would not be in the ≥ ₹150 cr flash reports yet. |
| 6 | BSE / NSE corporate announcements (contractor LoA disclosures) | **blocked** | `api.bseindia.com` (the API the BSE site uses) answers HTTP 403 (Akamai "Access Denied") to our client (re-checked 2026-11-25); recorded as blocked, never retried with other headers. NSE's API answers without cookies, but NSE's terms of use prohibit "any systematic or automated data collection activities (including scraping ...)", so it is not used. The same disclosures are read from the companies' own sites instead (6b). See docs/research/award-sources.md. |
| 6a | **NHAI MIS award lists** (nhai.gov.in → Project Information → MIS) | **works** | `POST /nhai/api/rest_api` (nid=project-informations-mis; no captcha) returns the page linking monthly PDFs: awarded but not started, projects awarded in the FY, balance for award, under implementation, completed. robots.txt 404 (allowed); NHAI's copyright policy asks for acknowledgement, so the site shows extracted facts + a row quote + the link, never the PDFs. Page and latest-month PDFs re-read at most weekly, re-parsed only when the hash changes; every copy's rows kept. See "Contract awards" below. |
| 6b | **Contractors' stock-exchange filings** (their own IR pages, `config/contractors.toml`) | **works for 11 of 17 (IRB: titles only)** | Ashoka, H.G. Infra, Ceigall, NCC, Welspun, RVNL, IRCON, Dilip Buildcon, KEC: listing + PDFs; G R Infra: listing + PDFs (some without a text layer: title only); IRB: titles only (robots.txt disallows its PDFs). Blocked / not usable: Sadbhav (robots Disallow: /), Afcons (bot challenge), J Kumar (API needs an Authorization header), HCC (session-cookie form + restrictive terms), PNC (no regulation-30 page), KNR (list stops at FY 2023-24). |
| 6c | **MoSPI monthly Flash Report** (www.mospi.gov.in, PAIMANA) | **works** | `POST /api/publications-reports/get-web-publications-report-list` (the JSON the ministry's Publications page reads; anonymous, no captcha; robots.txt is the site's HTML shell, no rules) at most weekly; the newest edition's PDF (~6.5 MB, Reporting Services layout) only when its URL is new. Road and railway ministry rows and MoHUA's urban public transport (metro) rows of Table 6 (all ongoing) and Table 3 (completed in the month). See "MoSPI monthly Flash Report" below. |
| 5d | **NHAI Data Lake NH network map** (`nh_network_of_india_new`) | **works** | Same GeoServer and rules as row 5; ~120 MB GeoJSON at most monthly (`tracker mospi nh-network`). Used only for approximate routes along the NH (below). |
| 7 | CAG audit reports (cag.gov.in) | **skipped** | Reachable, no captcha on the audit-report listing; report discovery + PDF parsing (e.g. Bharatmala cost escalation) not built in the MVP. |

Politeness: ≥1.5 s between requests per host (6 s for GDELT), retries with exponential backoff on
429/5xx/connection errors (honours `Retry-After`), robots.txt checked per origin (RFC 9309: 4xx = allow,
5xx = disallow). One identity everywhere: User-Agent `infra-tracker/0.1` and no Referer; the HTTP client
refuses any attempt to override either header. A source that blocks us (HTTP 401/403/451, a robots.txt
disallow, or an API that redirects us away) is recorded as blocked and is not retried with spoofed headers.
No captcha is solved or bypassed. Downloaded content is treated as data only.

## GePNIC tender portals (CPPP + state / UT eProcurement)

**Behind a captcha since ~24-Nov-2026.** The redesigned portals (eprocure.gov.in / etenders.gov.in, an Angular app at
`/nggepnic/#/ActiveTenders`, and every state `/nicgep/app`) put a captcha in front of every published tender list; the
old list URLs answer "session expired", a maintenance notice or 403. Every portal is marked `captcha_since =
"2026-11-24"` in `config/portals.toml`: not crawled; each run only probes it (`PortalCrawler.probe`: home page and
organisation list, two requests; a portal that refused us is not probed, `--retry-blocked` to probe it) and records
portal_status `captcha`; the log says "N portals behind a captcha since 2026-11-24, not crawled: … the list still not
served on …, captcha gone on none" (a probe that finds the list says "CAPTCHA GONE?"; remove the mark to crawl again).
The stored tenders stay as last read (28-Nov-2026); the tender files count a `captcha` portal as not read ("could not
be read"). The agencies that publish their own lists are read from their websites instead (next section but one).

CPPP and about 30 state / UT portals run NIC's GePNIC software, so one crawler (`sources/gepnic.py`) serves them all,
configured in `config/portals.toml` (key, base URL, state, per-portal org overrides; global org rules). Source names:
`cppp` (etenders.gov.in, in the main crawl, tender ids unchanged) and `gepnic_<key>` (every other portal, tender ids
`<key>:<Tender ID>` because GePNIC ids are unique only per portal). Per portal and run: organisation list → listing
of each selected org (one page per org, all rows) → detail pages of new / changed tenders → corrigendum histories in
`auto` mode (only where missing, a new corrigendum is listed, or the listing's dates moved), then change events,
`tender_versions`, `tender_meta` and delisting (a tender gone from a complete listing). Same politeness as CPPP:
UA `infra-tracker/0.1`, robots.txt per host, ≥ 1.5 s between requests to one host, one thread per host, a 401 / 403 /
451 recorded as blocked and not retried (`--retry-blocked` to try again), no captcha pages (search, archive, results,
documents). A portal that serves its maintenance notice in place of a page (a redirect to `/Announcement.html`, the
title "Portal Maintenance", or an organisation page with no list that says "Portal Under Maintenance") is recorded as
`maintenance` with the reason: the run stops there, no stored tender is delisted or changed, `last_ok_at` keeps the
last good read, the next daily run tries it as usual, and the crawl summary says "N under maintenance".
Phone numbers and e-mail addresses are cut out of every text field before storing (`nhai_datalake.redact_text`).
No names of individuals: a contractor / consultant value that may be a person's own name (a proprietor: "M/s Ramesh
Kumar", not "M/s RKC Infrabuilt Pvt Ltd") is replaced by the constant marker `[name withheld]`. One rule decides,
`names.classify` (src/infra_tracker/names.py); `tracker redact-names` applies it to the store (contractor columns, the
rows' quotes, the lists' texts; run by scripts/daily.sh after each ingest), `nhai_datalake.scrub` to the Data Lake
snapshots, and the citizen export's last gate (`names.gate_files`) to every exported file.
Tender titles: private people named in them are withheld by rules (`title_mask.py`) and then by a model review
(`title_review.py`: Claude Code subagents once, then headless `claude -p` daily under the Claude subscription login,
never a paid API; reviews stored by a hash of the title, never a name; docs/data-contract.md, "Tender titles").
Listing / detail copies of the state portals are gzip-compressed in the raw store.

**Org selection** (`portal_orgs`, `tracker tenders orgs`): every org on each org page is stored with its tender count
and a decision: `include` (NHAI, MoRTH, NHIDCL, PWDs / R&B, highways and road-development agencies, rural roads /
works, bridge corporations, metro / RRTS corporations, rail companies, urban-transport infrastructure),
`transport_only` (development authorities, industrial / urban development, construction corporations, rural
development, mandi boards, district / UT administrations: only transport titles kept), `umbrella` (Haryana,
Chandigarh, Lakshadweep, DNH, Daman / Diu list one org for many departments: the org chain's second level is decided
with the same rules, an unnamed department gets transport_only) or `exclude` (water / irrigation, power, housing, local
bodies and panchayats, bus operators, ports, airports, everything unmatched). Rules are ordered regexes; the first
match wins; each decision stores the rule id and reason. After editing rules, `tracker tenders classify` re-applies
them to the stored orgs and tenders.

**Classification** (`tender_class.py`, `tender_geo.py`; `tender_meta`): sector road | bridge | metro | rail |
other_transport | non_transport (title words; a building named before any transport word is non-transport; then the
detail page's Product Category; then the org's mandate), kind works | consultancy | om | supply | other, mode (title
PPP / EPC words, else the Form of Contract), state (state portals: the portal's; central portals: a state named in
the title / location, then the pincode unless it is a head office's, then district names) and district (GeoNames
districts + NHAI district names in the location, title or division; a town unique within the state from the location).

**Costs**: the EMD / Tender Value calibration is per portal + org + mode (`costs.calibration_org`: CPPP orgs keep
their plain names, other portals' orgs are `<source>|<org>`), so an EMD-only tender is estimated from its own
organisation's ratio; the citizen rows flag those as estimates.

**Time budget and resuming**: `max_minutes` (110) per portal per run. Listings always finish; then detail pages in
priority order (seed matches, new / changed transport tenders, other tenders of included orgs); a corrigendum history
is fetched with its detail only while the remaining details still fit; history-only backfills come last. Whatever does
not fit is picked up next run (a tender without a detail page, or with a listed corrigendum whose history is not held,
is fetched again), so a first crawl that runs out of time resumes over the following days.

**Tender linking hook** (`tender_link.py`, table `tender_project_links`, read by the citizen export's `project`
field). Built in: `seed` (tenders the main link step accepted for a tracker project → its registry record) and
`nhai_registry` (NHAI / MoRTH / NHIDCL tenders → their registry projects by NH number, chainage overlap, place names,
state and length; accepted ≥ 0.6 and 0.15 ahead of the runner-up). Other registries (METRO, RAIL) describe their
projects as targets and either call the linker after their own ingest:

```python
from infra_tracker.tender_link import Target, link_tenders
targets = [Target(project_id="metro-dmrc-phase-4",            # the citizen project id rows will carry
                  orgs=[r"Delhi Metro Rail"],                  # regexes on the tender's org chain (empty = any org)
                  terms=[r"phase[- ]?iv", r"magenta line", r"majlis park"],   # corridor / line / station names
                  sectors=["metro"], states=["Delhi"])]        # optional hard filters (also portals=[...])
link_tenders(engine, linker="metro", targets=targets)          # replaces the "metro" rows: removed targets unlink
```

or put a provider `"infra_tracker.sources.metro_registry:tender_targets"` (a function `(engine) -> list[Target]`) under
`[linking] providers` in `config/portals.toml`, and `tracker tenders link` (daily) runs it. Score: org 0.35 (0.15
without org patterns), first term 0.25, each further term 0.10 (max 0.20), +0.10 per state / sector filter; accepted at
≥ 0.6 when 0.15 ahead of the next target, else `review`.

**Citizen files**: `tenders/index.json` + `tenders/<state-slug>.json` (contract 2.2, `app/public/data/DATA_CONTRACT.md`
"Tenders"), written by `tracker citizen-export` (or `tracker tenders export`). Transport tenders only (non-transport
ones of selected orgs are counted), live plus those closed in the last 60 days. A state whose file would exceed
~400 KB (UP, MP) is split into `tenders/<state>/<district>.json` so phones load one district at a time.
When the tenders were last really read (contract 2.29, `tender_export.portals_out` / `reading`): the index, its states
and the state / district files carry `last_read` and `outage`, the portals `last_read` and `outage`. A portal is down
when its last run read no list and that run met its maintenance notice, or more than half of the enabled portals read
no list on their last run (then a 503 or a timeout counts the same), or its last good read is two days or more before
that run. While some of a page's open tenders come from portals that are down, the tender pages say so and give the
day they were last read (the outage note and the source line). Since contract 2.38 (issue #65) a tender whose closing
date has passed on the run date is closed whatever its source last gave ("Bids closed <date>"; no closing date: open
only if published in the last 90 days; `src/infra_tracker/tender_status.py`), so every live count is of tenders still
open that day and is dated by the export's run date ("1,949 live tenders as of 09-Dec-2026"); until then a deadline
that passed after the last read read "may have been extended", the tender stayed live and the count was dated by the
last read.
`tenders/d/<id>.json` (contract 2.22, `src/infra_tracker/tender_detail.py`; served from R2, `docs/r2.md`) holds one
listed tender's curated detail page: key dates and the dates corrigenda moved, EMD / fees, terms, location and the
inviting office's address, documents by name (direct links only for the metro corporations' own pages), the linked
project. Never raw_fields, the officer's name, payee or bank fields, phone numbers or e-mail addresses; no "today", so a
file changes only when its tender does. The tender lists' Details toggle and the share page `/tenders/t/?id=` read it.

**First crawl and runtime (2026-11-08/09).** 32 portals configured, 30 crawled (Maharashtra: robots.txt disallows
everything; Manipur: no open org list); 1,504 orgs seen, 256 selected (87 include, 239 transport-only and 7 umbrella
decisions across orgs and departments). The first full crawl ran 21:43–23:33 IST (110 min): every portal but UP,
which timed out twice that evening; MP (slow, timeouts) used its whole budget and finished the next morning; Kerala
was re-crawled after a Tender ID parsing fix (its reference numbers contain id-like runs). The 06:30 daily run on
2026-11-09 crawled UP for the first time (4,322 tenders, 6,575 s, 787 corrigendum histories deferred): its tenders
step took 6,594 s beside a 427 s main crawl; link 11 s, tenders link 3 s, citizen export 28 s. Held after it: 11,664
tenders (9,088 transport tenders exported, 2,568 non-transport counted), corrigendum histories for 1,124. Expected
daily from here: the tenders step is bound by UP (61 listing pages plus ~300 new and ~200 changed tenders a day at
≥ 1.5 s per request): about 15–25 min, beside the main crawl, so the whole job takes ~25–30 min; the next run or two
are longer while UP's deferred histories catch up (~1,600 requests, ~45 min), within the 110-min budget.

### State departments' own tender pages (not GePNIC)

`sources/state_tender_pages.py`, `config/state_tender_pages.toml`, `tracker tenders sites` (daily, after the metro
corporations' pages and before `tracker tenders link`). For states whose e-procurement portal is not GePNIC or not open
(Chhattisgarh's cgeproc, Andhra Pradesh's login-first portal, Bihar's eProc 2.0), a department's own list page is read
instead. The pages came from the state-development source registry of Hisaab (github.com/theadiram/Hisaab, MIT,
`data/state-development-sources.json`); no Hisaab code is used. One GET per page (a page holding two tables is fetched
once), no form post-back, login, captcha or document download; the shared client (UA `infra-tracker/0.1`, robots.txt per
origin, ≥ 2 s per host, retries with backoff, TLS verified); a refusal or robots.txt stops that site for the run. The
table the config names is read by header text, and only the configured columns are read from a row (a whitelist: no
official's name or phone number is ever read); only the tables, phone numbers and e-mail addresses cut, reach the raw
store.

- **Chhattisgarh PWD** (`cgpwd`, `pwd.cg.nic.in/TenderNIT/NitRoad.aspx`): the road works notices up to ₹10 lakh, whose
  forms are sold at the division office (larger works are on cgeproc, not crawled). Row: division, NIT no., tender no.,
  work (often in Hindi), PAC in lakh, time allowed (month-day), contractor class, last day to apply for the form, due
  date, opening date; no published date. Id `cgpwd:<division>-<nit>-<tender no>` (tender numbers repeat across
  divisions); reference shown "NIT 4 / T0073"; the division is the org chain's second level (district from it).
- **APCRDA** (`apcrda`, `crda.ap.gov.in/apcrdav2/views/NotificationsView.aspx`, all departments on one page): tender /
  auction notices (number, department, initiated on, valid up to, description; the estimate when the description prints
  one, "Estimate Cost Rs.4,77,00,000/-") and awarded works (AP eProcurement tender id, work, successful bidder; no date
  or value). APCRDA is a development authority (`transport_only`): only transport notices are kept.

Live rows become tenders like a metro corporation's (source = site key, `tender_versions`, events, `tender_meta` through
the same classifier and org rules, status `live` until the row leaves a list read whole, then `not_listed`); the
published estimate is `detail.tender_value` plus a `tender_estimate` cost with the list's wording and page
(`costs.derive_tender_costs` leaves `detail.source_kind = "site"` tenders alone). A page without the configured
`list_marker` is not the list (layout change, maintenance notice): nothing is delisted; the marker with no table is an
empty list. Award rows go to `award_documents` (kind `site_awards`) and `award_items` (event `award`, contractor as
published, an individual not by name; upserted, never deleted) with the reason they link to no record
(`awards status` lists them). The citizen tender files treat each site like a metro corporation's page (a portal of its
own, never counted in a portal outage); the detail file's `source` is `site` (the reference, the list page, the
division in `org_chain`; no documents). The classifier reads Hindi road / bridge / works words since
`RULES_VERSION` 2026-12-04.1 (no stored GePNIC tender changed sector or kind). Read and not built (verdicts kept in the
config): BSRDCL (Bihar: an Angular site whose tender API answers with no rows), Arunachal IPR (newspaper notices as
scanned PDFs). First run 2026-12-04: CG PWD 14 rows (13 transport, all with the published estimate), APCRDA 9 notices
(none transport) and 32 awarded works (none on a record of ours); `docs/research/new-sources-2026-12.md`, "From the
Hisaab registry".

### Central agencies' own tender pages (since 09-Dec-2026)

Same module, config and step as the state departments' pages, for the central agencies whose tenders the captcha
hid (survey of 09-Dec-2026; every verdict, built or not, is a `[[site]]` note in `config/state_tender_pages.toml`).
`central = true`: no state of their own (a row's state column, else the title, as for CPPP). Readers besides HTML
tables: `nhai_api` (the JSON NHAI's Angular Tenders page loads, `POST /nhai/api/tenderlist` with the page's own form,
`captcha_page=0`: the list and its paging carry no captcha, only its search form does; plus the detail call for open
tenders: publication day, documents by name), `rvnl_api` (the page's JSON; only tender code / number / work / type /
sale dates are read, the estimate and bid due date from the notice summary, which is never stored; the record's
uploader and contact names, e-mail and phone are never read), `nhsrcl_list` (the Active Tenders tab's items),
`rites_api` (the DataTables JSON `www.rites.com/tender` loads via `POST /Home/GetTenderForPublic`; only the tender
id, ref, CPPP id, English work description, dates, estimate and document labels are read; uploader / IP fields are
never read), and for tables, the row's own link (`link_text`) and the corrigenda / addenda by link text, also from
the continuation rows a merged-cell table puts under a row (K-RIDE). NHIDCL's and RITES's servers leave out their
intermediates: `tls = "pinned"` (config/tls, as for NHIDCL's status register). Lists that keep old notices: a row
past its closing day, or with no closing
day and published over 90 days ago (or not dated), is stored as closed. `org_match` finds the same tender held from
CPPP / GePNIC (CPPP tender id or reference number): stored with `same_as`, and the tender files list one copy, the
website's, unless the portal's last read gave a later closing date (NHAI's website keeps a tender's first closing
date). ≥ 2.5 s between requests to one host; about 30 requests a day.

- **NHAI** (`nhai_web`): 289 listed on 09-Dec-2026, 7 open; the website's own notices (NIQs, PIU / RO works,
  services), not the e-tenders NHAI puts on CPPP (448 live there on 28-Nov-2026). No value published.
- **NHIDCL** (`nhidcl_web`, www.nhidcl.com/en/tender): 5 current (state, bid due date, CPPP tender id); each open
  tender's page gives the NIT date, revised dates and the corrigenda by name.
- **NHSRCL** (`nhsrcl_web`): 2 active (date of NIT, last date of submission, addenda). **RVNL** (`rvnl_web`): 3 active
  (never on CPPP: IREPS / rvnl.ewizard.in). **K-RIDE** (`kride_web`): 43 listed, 6 open, K-RIDE's and Bi-RIDE's
  (Bengaluru suburban rail), with their corrigenda. **RITES** (`rites_web`, `tls = "pinned"`): 26 active on
  09-Dec-2026 (14 non-transport dropped under `mixed_mandate`; 4 of the 12 transport titles are its own overseas
  partner EOIs (Europe, the Americas, the SADC region, Central & West Africa), dropped too: 8 works kept).
- Not built (links to CPPP / GePNIC only, robots, TLS, stale, no list): MoRTH, IRCON, NCRTC (live tenders), UPEIDA,
  DFCCIL (robots), KRCL (no list of its own: IREPS), MRVC, GSRDC, TNRDC, KRDCL (moved to `krdcl.in`, stale 2021; its tenders are on KPPP,
  below), APRDC (certificate expired), MPRDC (its list needs a CSRF-token POST; held from MP Tenders), HSRDC, RSRDC, RBDCK, KSHIP (links out; KPPP); metro corporations
  in `config/metro_tender_pages.toml` (KMRL usable, not built; Bhubaneswar's API needs a key).

### Karnataka's KPPP (since 10-Dec-2026)

KPPP (kppp.karnataka.gov.in), the Karnataka Public Procurement Portal, is not GePNIC and was not read before; KRDCL,
KSHIP and Karnataka PWD publish no current list of their own. Same module, config and step as the agencies' pages:
site `kppp` (state Karnataka), reader `kppp_api`. Its Angular "Live Tenders" search loads
`POST /supplier-registration-service/v1/api/portal-service/{works,services}/search-eproc-tenders?page=&size=` with a
JSON form (status `PUBLISHED`; the reader leaves department and tender type empty, so one search lists every
department's open, reserved and restricted tenders) and gives the total in an `X-Total-Count` header. robots.txt
allows all; no captcha, login or cookie. The page's script adds a fixed bearer token to every call (a development
realm's, expired April 2023); the search answers without it and the reader sends none. 500 rows a request (the page
asks 20): about 13 requests a day, ≥ 2.5 s apart. A tender published or withdrawn while paging shifts the pages, so
an incomplete read (fewer distinct tenders than the header's total) is read once more; if still incomplete nothing
is delisted that run.

Only the tender number, title (the description when the title is empty), department, office, category (Works /
Services), published and closing date-times (IST) and the ECV are read; the list has no officer, phone or e-mail
field. The tender's full view (contact person, publishing officer, office and mobile numbers) and the per-tender
corrigendum call are never used, so KPPP tenders carry no corrigenda (date moves show as diffs between daily reads).
A null ECV (the department hid it; the full view may still carry it) is no estimate. There is no per-tender address:
`source_page` is the public Live Tenders page. Each row's org is its department as KPPP names it (the reader's `org`
field), its office the org chain's second level; `config/portals.toml`'s rules decide per department after the
site's own overrides (`include` KSHIP; `transport_only` B-SMILE, DULT; `exclude` Bengaluru's city corporations,
BBMP and the slum board). `org_match` (BMRCL, K-RIDE) links a tender held from CPPP with the same reference.
Karnataka left `[[state_portal_not_read]]`.

First read, 10-Dec-2026 15:15 IST (a throwaway database): 5,236 listed (3,702 works, 1,534 services: the searches'
own totals), 314 kept (PWD 288, BMRCL 6, B-SMILE 5, KIADB 4, development authorities 8, KRRDA 3), 310 of them live
and 4 stored closed (RFIs with no closing date, published 2023-25), 204 transport (the other 110 buildings and electrical
works, PWD 109 and BMRCL 1: kept, not listed), 264 with the ECV; 4,922 dropped by the org rules (municipal administration
and RDPR as local bodies 1,292, Bengaluru's city corporations and the slum board 606, no rule 1,551 (forest, health,
education ...), water 575, bus corporations 465, power and housing 375, non-transport titles of mixed-mandate
departments 58); no CPPP twin. KRDCL, KSHIP, K-RIDE and "National Highways" had no live tender that day. KPPP's home
page counted 5,902 live tenders (goods included) a minute later, when the searches listed 3,703 works, 1,535
services and 868 goods.

### More own lists and the tender details they publish (since 17-Dec-2026, contract 2.45)

Survey of 17-Dec-2026 (`docs/research/tender-sources-2026-12-17.md`; every verdict is a `[[site]]` note in
`config/state_tender_pages.toml`, the metro corporations' in `config/metro_tender_pages.toml`). Same module, config
and step. Three more sites:

- **CMRL** (`cmrl_web`, reader `cmrl_nit`): CMRL's e-tenders run on CPPP (behind the captcha), but its own
  "Notice Inviting Tenders (NIT)" pages list them too. Two index pages (Project, O & M) link one WordPress page per
  category (31 in all); the first page of each (newest first) is read: cards with the heading (reference and work),
  "Published Date" and "Last Submission Date & Time" (month first: `metro_corp_tenders.parse_dates` reads
  "December 29, 2026 3:00 pm"), and the documents named by the heading they sit under ("NIT Tender", "Corrigendum 1",
  "Pre Bid"). Identity: the WordPress post id (a quotation has no number). `complete = false`: older pages are never
  read, so nothing is delisted (the closing date decides). The awards stay with the metro step (site `cmrl` there).
- **HRIDC** (`hridc_web`, a table): the Haryana Orbital Rail Corridor's packages and other works; the reference cell
  also prints the Haryana e-tender id (`split_ref`: "Tender No. HORC/C-7/Tender/2026/01 Tender ID: 2026_HBC_563454_1").
  Haryana's portal files HRIDC under the umbrella "Haryana Board Corporation", so `org_match` is also tried on a held
  tender's org chain.
- **BRPNNL** (`brpnnl_web`, a table): the first page of Bihar's bridge corporation's grid (its page 2 and its
  "[See Corrigendum!]" links are form post-backs, never sent: the marker becomes a corrigendum by name);
  `complete = false`; an `include` override as a bridge corporation.
- **MSRDC** (`msrdc_web`, a table, since the TLS follow-up of 17-Dec-2026): the first page of MSRDC's ASP.NET grid
  (number, name, publication and last-submission dates, notice PDF; page 2 is a post-back, never sent),
  `complete = false`. msrdc.in serves its hosting platform's certificate (`*.mahaonline.gov.in`): read under
  `config/tls/hosts.toml`'s `cert_name` (below). The notices are found by file name ("T2973NIT.pdf"); a notice that
  prints the cost of several works in one table ("Cost of Work (in Rs. Millions)", 17 packages) gives no single value,
  and a fee printed after "Bid Security" is not taken for the EMD.
- A document link that the site's robots.txt disallows is dropped before it is stored, linked or fetched
  (`SiteCrawler._robots_docs`).

Details, for every own-website site:

- **Documents** (`detail.documents`, `site_documents`): the links a row (or its own page) gives, kept when they are on
  the publisher's own website (https, its host), a document file or an upload folder; a portal's session link is not
  a document; a land, plot or khasra document is never linked or requested (`LAND`, by name and address). The detail
  file lists them with their links (`docs_public`).
- **NIT** (`nit_pdf = true`, `_nits`): for each open row, its notice (a revised NIT first, then a link named or filed
  as NIT / SPN / notice, then the link on the reference number) is read once per document: the first `pdf_pages`
  pages, at most `max_pdfs` a site a run, at most `pdf_max_bytes`; `metro_corp_tenders.parse_nit` gives the
  approximate cost (with its GST basis), the EMD and the period ("Duration of Contract 456 days"; an amount split
  as "INR 1, 50,00,000/-" is one amount). They fill what the list does not print (`tender_value_from` "NIT", a
  `tender_estimate` cost citing the NIT). Only the text, phones and e-mail addresses cut, is stored; a scanned NIT is
  remembered and not fetched again.
- **RVNL**: the notice summary's bid security, period of completion and bid opening date-time. **NHAI**: the detail
  call's documents (file links and sizes) and "EMD Value" when filled. **RITES**: the "View" links of its documents.
  **NHSRCL**: the addenda's links, and its "Awarded Tenders" tab (same GET, reader `nhsrcl_awards`, the five newest:
  firm and awarded amount) into `award_items` with `value_cr`. **NHIDCL**: the tender page's document links, and a
  bid due date printed with a later revised date is a `bid_due_extended` event (extractor `page`).
- **Extensions across copies** (`_move_events`): a row with `same_as` whose closing date is later than the portal's
  frozen copy gets a `bid_due_extended` event (extractor `twin`, the copy and both dates in its data), so the row's
  extensions count it (`extensions_basis` "diff").
- **Awards on tenders**: an award row whose reference names a held tender of the publisher (its own list's or the
  portal's copy) becomes a `contract_awarded` event on it, with an `awarded_bid` cost when the amount is printed.

### FreeTender's open data (since 17-Dec-2026, contract 2.45)

The owner's decision of 17-Dec-2026 ("use its data"). `sources/freetender.py`, `config/freetender.toml`,
`tracker tenders freetender` (daily after `tracker tenders sites`, before `tracker tenders link`; fails soft). FreeTender
(freetender.net) publishes the notices it collects as one gzipped CSV per month under CC BY 4.0 and asks for the files,
not its search pages. A run reads its list of files (`/svc/open-data/`), then this month's and last month's file (it
rewrites past months too), each only when the list shows a new size or row count; robots.txt first, the shared
client, `Accept-Encoding: identity` (the file as stored), ≥ 2.5 s apart; the CSV is read as a stream.

A row is kept when it is India's, comes from one of 21 mapped sources (20 GePNIC portals and PMGSY; not GeM, Defence,
PSUs, banks, the World Bank), invites bids (not an award, grant or auction) and passes the original portal's org rules
(config/portals.toml, its overrides first) and the title classifier as a tender read from that portal would; PMGSY rows
take their state from the buyer agency (`states`). Title and buyer (FreeTender's " · "-joined org chain) are cleaned
(`gepnic.scrub`) before anything is stored; the raw store keeps the kept rows that are new or changed, cleaned.
Duplicates: the Tender ID at the end of FreeTender's notice address against the GePNIC copies and the agencies' printed
CPPP ids, else title and closing day: stored with `same_as` (the export lists one copy of a group: the latest closing
day; on a tie the agency's list, then the portal's copy, then FreeTender's). Only the closing **day** is kept
(FreeTender's times mix India's time and UTC under one "+00:00"). Rows -> `tenders` (source `freetender`, id
`freetender:<its id>`), versions (a later closing date in a later file is a `bid_due_extended` diff event), a
`bid_due_extended` "twin" event when it closes later than the portal's frozen copy, `tender_meta` (portal `freetender`,
native id the portal's Tender ID), the stated value as a `tender_estimate` cost; `detail.freetender` keeps its id,
file, first / last seen day and every closing date seen. No award is read from it (its Indian rows have none).

Export (contract 2.45): `row.aggregator` (licence, link, the portal it was read from, the day last read, not checked);
the site says so on every row, detail panel, history entry and count, and, since its dates do not follow every
corrigendum (`carries_corrigenda = false`, measured 17-Dec-2026), "closing date passed, per FreeTender as last read
on <day>", never "bids closed"; no news story is built from its rows (`news_detect._tender_rows`).

### Readable tender titles (contract 2.34)

`tender_titles.py`, word lists in `tender_title_words.py`, `tender_words.txt` (English) and `tender_words_hi.txt`
(Hindi), `tracker tenders titles` (daily, after `tracker tenders link`). Portals publish titles as typed: ALL CAPS,
short forms ("SR of", "Imp. By Pdg. Wdg. and Stg."), Hindi in Latin letters ("Gram Kheri me ... CC road nirman karya"),
Devanagari mixed with English and typos ("जोबा मुख्य मार्ग रुद्रसेन से dongriguda karanjipani marg lenght 7.175 me DGPS
सर्वे कार्य"). Every tender row, `most_extended` entry, project card tender row and detail file gains `title_plain`
`{en?, hi?}`: a readable title per language. `title` stays the official title (private people's names withheld,
below) and the pages show it: on the details panel ("Official title: … · Open on <portal>"), in small type under the
title on rows without a panel (project tender histories, metro / rail / corridor tender lists, the most-extended
list), in the row's tooltip; the change feed and RSS keep the official title. Search reads the official, English and
Hindi titles. Pages in Hindi show `hi`, falling back to `en`; the other five languages show `en` for now.

1. **The rewrite.** Each official title (a hash of it, per prompt version: table `tender_title_rewrites`) is sent once:
   Claude Haiku 5.5 (thinking off, effort low, structured output) for titles written in English, Claude Sonnet 5.5 for
   titles written in Hindi (Devanagari, or two Hindi words in Latin letters). Twenty titles a request; the daily run
   sends new titles only (direct calls, budget-capped), a backfill uses the Message Batches API (half price). The
   prompt asks for a rewrite only: every number as written, every name kept, Hindi words translated, typos in
   ordinary words fixed, sentence case, only the listed short forms spelled out, "[name withheld]" kept, nothing added.
2. **The check** (`problems`, run at export time on what is stored, so a rule change needs no new call): the same
   numbers as written; every name of the official title (a word in none of the word lists; *purva / purwa*, a hamlet,
   is a name, never "east") found again, compared by consonant skeleton across scripts (Rudrasen = रुद्रसेन; a short
   name or one read as an ordinary word must match exactly); no name the official title does not have; the same kinds
   of work, place words (near, in front of, behind, beside), directions and schemes; **relations** (`_relations`): no
   "to" / "from" / "via" (तक / होते हुए) where the official title has no route word, none lost where it has one; the
   two ends of "A to B" / "A se B" on their own side; the place before *hote hue* (or after "via") is the via place
   ("A se B hote hue C tak" is "from A via B to C", never "A to B via C"); "X marg ke km N se Y" never becomes "X road
   from km N to Y"; "SR on X road km 57 to Y road" (the link road from km 57 of X) never puts the work on X ("repair
   of X road, km 57 to Y", "X मार्ग की विशेष मरम्मत, किमी 57 से Y"); "SH C/O R/wall" (SH = the estimate's sub-head)
   never "construction of SH" or a state highway; abbreviations other than the listed ones kept; the withheld-name
   marker as often; the right script; a sane length.
3. **What is shown.** English: the checked rewrite for titles written in English; for titles written in Hindi the
   rule-based cleanup (`clean_en`: spacing, labels, listed short forms and typos, case; codes such as OR2407 and A2
   and letter-spaced capitals kept as written), itself checked, else the official title. **English rewrites of titles
   written in Hindi are not shown** (`EN_FROM_HINDI`): an independent check on 06-Dec-2026 found 7 of 50 wrong
   (mostly the "hote hue" swap), and after the relation checks a fresh sample of 100 (seed 20261207) still had 4
   wrong (4 %, 95 % CI 1.6–9.8 %: a stretch made a point, a work moved onto the main road, an end read as the via,
   *abadi bhag* read as "remaining part"). Hindi: the checked Hindi rewrite, else the English title (a Devanagari
   official title: itself, spacing tidied).
4. **Private names.** `title_mask` withholds more private people's names (06-Dec-2026: a bare name before house /
   tubewell after "by / in / road / or", Hindi possessions such as *ghota, gonda, gher*, "X wali gali", two or three
   words ending in a surname at the ends of "to / se / tak", and names listed next to a withheld one), and leaves
   offices, states, institutions, squares, villages on a route or at the ends of a link road, and anything inside
   Devanagari alone. The export masks every official title with today's rules before its readable titles are made,
   so a rewrite never repeats a name; `tracker tenders titles` (and `tracker redact-names`) delete stored rewrites of
   titles no tender has any more. **One set of names** (`tender_titles.withhold`, in `build_rows` and again in the
   export gate): the rules read the cleaner English title better ("Vijay Gupta hous" is "Vijay Gupta house" there),
   so a name they find in the official or the English title is withheld in the official, English and Hindi titles
   alike (found again by its letters, or in Devanagari by its consonants); a readable title in which it cannot be
   found is not shown. `tender_export.check` fails when `title`, `title_plain.en` and `title_plain.hi` carry
   different counts of "[name withheld]" (rows, `most_extended`, detail files).

First run (05-Dec-2026, on a copy of the database): 20,908 distinct transport titles, 1,046 batch requests (959
Haiku, 87 Sonnet), **$2.37** at batch prices (~$0.09 per 1,000 English titles and ~$1.75 per 1,000 Hindi ones at
direct prices); the 328 titles the new name rules changed were sent again for $0.13. With the checks of 06-Dec-2026
(20,906 titles): English shows 17,649 checked rewrites (84.4 %), 2,095 rule-based cleanups (10.0 %) and 1,162
official titles (5.6 %); 18,194 (87.0 %) differ from the official title. Hindi shows 15,260 checked rewrites (73.0 %);
the other 5,646 show the English title. The new name rules withhold names in 302 more transport titles (341 of all
27,347 stored titles; three samples of 50 read for places named after people, which stay). After the second check of
06-Dec-2026 (one set of names, the link-road and sub-head checks, tighter rules): English 17,555 checked rewrites,
2,178 rule-based cleanups, 1,173 official titles; Hindi 15,239; 345 transport titles have a name withheld that the
rules before this change left (44 of them found through their English title); every exported title, English and Hindi
title carries the same count of markers (44,428 objects checked). The 43 titles whose withheld words changed were
sent again for $0.05. The Hindi word list was
learned from the rewrites (words in two titles or more that are no name of their official title, reviewed), so new
titles pass somewhat less often until it is refreshed (`scripts/build_tender_words.py` rebuilds the English one).
Daily: 400–1,260 new transport titles on a crawl day (20–28 Nov 2026), about $0.09–0.29 a day.

**Reality check of 05-Dec-2026 (tenders).** An agency's own page keeps old notices: a listing whose closing day had
passed when the page was read is stored and exported `closed` (`metro_corp_tenders.expired`,
`tender_export.site_closed`). A GePNIC portal whose last good read is `STALE_AFTER` old counts as down whatever its
status ("blocked" included), so its tenders show the day they were last read. `totals.extended_live` (pushed back,
live only) sits beside the live count. States whose own portal is not read (`[[state_portal_not_read]]` in
config/portals.toml, and disabled portals) carry `own_portal_not_read`; their pages say so. Audit: `tender_status`.

## NHAI Data Lake registry

`sources/nhai_datalake.py` fetches, `registry.py` normalises and diffs, `plain.py` turns rows into plain language.

**Privacy at ingest.** The layers carry phone numbers (`adv_ro_contact_no`, `adv_pd_contact_no`; in MoRTH/NHIDCL
`pd_ee_cont`, `concessi_1` = concessionaire contact, `dpr_cons_1` = DPR-consultant contact), names of individual
officers / consultant staff (`pd_ee_name`, `ae_ie_rep_`, `ae_ie_team`, `teamleader`) and editor ids (`userlogini`,
`userid`, `updated_by`, `owner`). The response is cleaned in memory before anything is written: those fields are
dropped (plus any field whose name or values look like phone numbers / e-mails), and phone numbers / e-mails inside
other values are cut out (some MoRTH company names carry "M/s X Ltd (98…)"; 136 such values on 2026-11-07). The
raw store keeps only the cleaned response (gzip on disk; the sha256 is of the cleaned JSON, from which GeoServer's
volatile `timeStamp` and random `fid-` feature ids are also removed, so identical data hashes identically). Dropped field names (never values)
are recorded per snapshot in `registry_snapshots.dropped_fields`. `nhai_datalake.rescrub_stored(engine)` re-applies
the rules to stored snapshots if they ever change (then `tracker snapshot nhai --offline`).

**Normalisation** (`registry_projects`, one row per `<agency>:<native id>`): name, length, lanes, mode, scheme,
phase, PIU/RO, states, NH, raw + plain status, dates (DD-MM-YYYY → ISO; MoRTH's `updated_da` M/D/YYYY detected per
layer), progress, cost (₹ crore → whole rupees, Decimal), districts, constituencies, contractor (MoRTH/NHIDCL
`concession`), consultants, MoRTH/NHIDCL stage codes (no labels are published, so their plain status is "not
published"), data-quality flags, and a display geometry (Douglas-Peucker ~20 m, 5 decimals; the full geometry
stays in the raw store). MoRTH/NHIDCL records have no state field: it is worked out by point-in-polygon of the route
midpoint on the state boundaries (`state_source = map`). Duplicate features for one id (MoRTH/NHIDCL split routes
into segments) are merged.

**History.** Each snapshot is diffed field by field against the stored row. Any tracked change writes a
`registry_project_versions` row (`baseline | change | listed | delisted | relisted`, with `[{field, old, new}]`);
a change to status, scheduled completion, cost, physical/financial progress or appointed date also writes an
`events` row (`item_type = registry`, extractor `diff`): status → stage of the new status, date_kind `reported`;
scheduled completion → `completion`/`planned` at the new date with `delta_days`; cost → `sanction`/`reported` with
Δ and %; progress → `construction`/`reported`; appointed date → `concession`/`actual`. The first snapshot is the
baseline (no events). A route change is a version, not an event. An unchanged snapshot (same hash) only updates
`last_seen`. Projects missing from a complete snapshot are delisted (never on a failed fetch).

**Plain language** (`plain.py`, strings in `src/infra_tracker/strings/en.json`): `current_st` → seven citizen
statuses (raw kept); under-construction projects get late/on-time against NHAI's scheduled date with the caveat
"against the scheduled date in NHAI's data; extensions may have been granted"; data-quality flags (e.g. under
construction at ≥ 99%, completed at 0%, MoRTH/NHIDCL records not updated since 2016–18) are shown as "<agency>'s data
may be out of date"; what / where / who / cost / when come from deterministic templates. No sentence is built in
logic: every string is a dictionary key with `{params}`, so the site can be translated.

**Linking.** `[[project]] registry_ids = ["nhai:N/05032/01001/TS"]` in `config/projects.toml` links a registry row to
a tracker project (`tracker link`, also after each snapshot): an accepted `links` row (`item_type registry`,
`linked_by manual`), the registry events move onto the project's timeline, and the registry's total capital cost
becomes a cost figure (`cost_kind sanctioned`, basis `total_project_cost` — this codebase's key for Total Capital
Cost — source `nhai_dl`, undated because NHAI does not date it; later changes are `revised` dated by the snapshot).
`cost_summary.registry_comparisons` compares it like-for-like with the project's sanctioned figure and never lets it
replace that figure. Seed: Cabinet TCC ₹2,394.68 cr (PIB, 03-Jun-2026, BOT (Toll)) vs NHAI Data Lake ₹2,151.35 cr
(HAM): **+₹243.33 cr (+11.3%)**, comparable, with a note that the mode changed from HAM to BOT. Remove an id from
config and the next `tracker link` unlinks it.

**First snapshot (2026-11-07).** NHAI 1,809 projects: completed 1,144, under construction 376, open to traffic
(final completion pending) 125, approved but builder not chosen 100, terminated 25, builder chosen but not started
20, not published 19. 250 of the 376 under-construction projects are past NHAI's scheduled completion date (median
564 days; 125 on schedule, 1 without a date). Data-quality flags on 271 NHAI projects (251 completed at 0% work
done, 18 under construction at ≥ 99%, 2 others) and on 1,758 MoRTH/NHIDCL records (not updated since 2016–2018;
130 with a cost that looks too small for the length). Geometry: the NHAI route layer is 124 MB as JSON (4.39 M
points); 912 of the 1,809 NHAI projects have a route; display geometry 358 k points; national map file 4.1 MB.

## Rail registry (Indian Railways, DFC, high-speed rail)

`sources/rail_*.py`, `config/rail.toml`, `tracker rail …`. Scope: Indian Railways capacity works (new lines,
doubling / 3rd / 4th / 5th-6th lines, gauge conversion, bypasses), the Dedicated Freight Corridors (DFCCIL) and the
Mumbai–Ahmedabad HSR (NHSRCL); the USBRL (incl. the Chenab bridge) as a completed reference. Not yet: station
redevelopment, electrification-only works; metro and RRTS are the metro registry's.

```
rail_pib      PIB title search (JSON endpoint behind Advanced Search) -> Cabinet / CCEA approvals 2017→, HSR / DFC /
              USBRL releases and explainers -> documents (source rail_pib), structured text keeps <ol>/<table> lists
rail_sansad   Lok Sabha API (LS 17 + 18, ministry RAILWAYS, project / line / corridor subjects) -> the answer's .docx
              (real tables; PDF fallback) -> documents (rail_sansad); member and minister names are dropped. Answers of
              2019 to mid-2024 have no tables in their .docx: the tables come from the answer's PDF (below)
rail_official NHSRCL overview, RVNL's JSON project lists, IRCON's project page, K-RIDE pages; robots checks for
              DFCCIL and IREPS (both `Disallow: /`: not crawled)
rail_registry observations -> projects (fuzzy place-name match + kind + length; existing projects first, so ids stay
              put) -> rail_facts (one row per fact + source + quote, quote checked verbatim) -> registry_projects
              (agency rail | hsr | dfc) + registry_project_versions + events + costs
rail_geo      OSM via Overpass (cached in the raw store, sha256) for corridors and stations; when Overpass is down,
              GeoNames railway stations (RSTN, already stored by places-fetch) -> approximate station-to-station lines
rail_export   app/public/data/rail/ + geo/rail.geojson (contract 2.3), called by citizen-export
rail_tenders  [[tender_org]] org -> agency map; every project as a tender_link.Target -> link_tenders(linker "rail")
```

**Parsing (deterministic, no LLM).** Cabinet releases: list items ("Arakkonam – Renigunta 3rd and 4th Line – 77
kms"), tables (name / length / cost / districts / states columns), "(a) … (b) …" prose and single-project sentences;
release totals ("total cost of Rs. 10,021 crore") are kept as *combined* figures and never split across projects;
targets "completed up to 2029-30" (= end of March 2030) or "in 5 years" (approval + 5 years). Lok Sabha answers: the
Ministry's standard state / zone replies ("recently completed projects" / "projects … taken up" tables with
"Name (km) | Cost"), per-project blocks with `| Section | Status |` tables and "sanctioned at a cost of" /
"expenditure of … up to" sentences, the bullet-train progress table (piers, girders, track bed km). A table's state
comes from the sentence just above it (or an unambiguous state heading); when an answer names several states the
state is left blank rather than guessed.

**Status** (`rail_plain.py`, strings `rail.*`): `announced` (announced, not sanctioned: the Budget 2026-27
high-speed corridors), `dpr` (an official source says the DPR is being prepared; not sanctioned), both never late
and never given a target date; `sanctioned` (Cabinet approval, no later listing),
`under_construction` (newest answer lists it as taken up), `partly_commissioned` (sections commissioned),
`commissioned` (newest official list: completed), `not_published`. Late = not commissioned and the PIB target has
passed, always with the caveat that a revised target may exist. Cost: sanctioned (PIB, per project only), latest
(newest Lok Sabha figure), revision % between them when the latest is newer; every figure is in `costs` (item_type
`registry`) and on the card's `cost_lineage`.

**High-speed corridors and milestones (2026-11-25).** Besides the MAHSR, eleven HSR corridors are configured as
flagships in `config/rail.toml` (the seven of the Union Budget 2026-27 and four from the earlier DPR list);
`rail_hsr.py` reads their facts from the PIB releases and Lok Sabha answers already crawled (corridor lists, "DPR
... being prepared", "None of the above corridor is sanctioned", the combined "nearly 4,000 km / ₹16 lakh crore").
Every rail card has a `milestones` block ("where it stands", `rail_milestones.py` on the shared model in
`milestones.py`; see docs/milestones.md).

**Older answers, status cells, surveys (2026-12-02).** The .docx of a 2019 to mid-2024 answer has lost its tables; a
run reads the ruled tables of the answer's own PDF instead (`rail_sansad.pdf_tables`, at most `max_tables` stored
answers per run) and keeps them in the stored body after a marker line, with the PDF's address in
`meta.tables_url`. Rows of these appendices only add to projects the registry already has (same kind, length within
5 km or 10 %, every place of the shorter name; a row that fits two projects is left out) and never make a project, a
name or a status from the list's heading; money is read only where the table says crore. They give the cost, the
expenditure, the Railway Budget the project entered (`budget_fy`: a project can enter a Budget before it is
sanctioned, so it is never shown as a sanction year) and status cells. A status cell that names open sections with
their lengths gives the open length (added up only when every open section has one), "Physical progress - 70%" gives
`progress_pct`, "Project is sanctioned at a cost of ..." the sanction and its cost. Sentences on one project named
with its length give the sanction year or day, the Budget year and the cost at sanction. A list of surveys is not a
list of works: its rows are `dpr` when the list or the row says the survey is for a Detailed Project Report, and
without a status when it does not; a list of "works/surveys" gives no status beyond a row's own words, and a row of a
works list whose own cell says only "DPR prepared" is not a work taken up (`says_only_survey`; the same for a stored LLM
reading whose quote is about a survey). The events follow: a row of a list of surveys gives `rail_reported_survey`
("Listed among surveys (not a work taken up)", stage `concept_dpr`), a row of a "works/surveys" list no list event unless
its own cell says the work is taken up or complete. A change that comes from a source older than what the project already
had is a version, not an event.

**What the Railways does not publish (2026-12-02).** In the stored answers the Ministry gives no physical progress
percentage and no completion date for an ordinary project, also when it is asked for them. Lok Sabha unstarred Q.2969 of 5 August 2026
asked for the "percentage of physical progress and expected date of completion of each project": the answer lists
structures completed and cost, no percentage and no date. LS17 starred Q.347 (18 March 2020): "As such no confirmed
time line can be given for completion of these projects at this stage."; LS17 unstarred Q.1789 (13 December 2023):
"As such confirmed time line for completion of project/s cannot be ascertained at this stage."; LS18 unstarred Q.4572
(20 August 2025): "Zonal Railway wise details of Railway projects including cost, expenditure and outlay are made
available in public domain on Indian Railway's website." So a missing progress % or target on a rail page is the
source's gap. Exceptions found in 1,083 stored answers: the bullet train, the freight corridors, one answer on coal
lines (LS17 unstarred Q.4748, 29 March 2023) with a percentage for three lines, and "about 80%" for Jiribam - Imphal
(LS17 starred Q.344, 18 March 2020; a sentence that names no length, not read). Targets are in Cabinet releases.
Looked at and not used: Rajya Sabha answers (11 of 2016-2025 sampled: 7 are scans without text, none has a ruled
table), RVNL's and IRCON's project pages (one scheduled completion, no percentages), IRCON's annual report 2025-26 (no
progress percentage per project found), DFCCIL (robots.txt `Disallow: /`), NHSRCL (progress pages not found), BSE / NSE
(docs/research/award-sources.md), zonal railway sites (documents' reuse terms not stated on the page read: a decision
for the owner, like the Pink Book).

**Reality check of 05-Dec-2026 (rail).** Duplicates: `rail_registry.merge_duplicates` merges projects that are one
work under two ids (the same places by `rail_common.canon_places`: one spelling per place, fused words split, order
ignored; the same kind, or one not known; lengths within 10 % or 3 km); the kept id has no length suffix or spelling
artefact, a zone's own id before `ir`; the other is delisted with `attrs.merged_into`, exported as `rail/index.json`
`merged` and redirected by `app/scripts/postbuild.mjs`. Lengths far apart (Ramganjmandi - Bhopal 189 / 277 km) stay
apart. Statuses: `survey` (listed among surveys taken up), a "delayed due to land acquisition" list -> `sanctioned`,
a status cell that says only "Under land acquisition" -> `sanctioned_not_started` until a source reports work, and
`dropped` when the newest answer says "not taken forward" (never late). Prose: "the section from A to B (N km) has
been commissioned" after a sentence naming the project gives its open km. Money: a column in hectares ("Balance Land
to be acquired (in ha)") is never an outlay. Audit: `rail_late_basis`, `rail_duplicates`.

**History.** Each `tracker rail run` rebuilds every project from the stored documents and diffs it field by field
with the stored row (`attrs.tracked`): status, target date, sanctioned / latest cost and km commissioned changes
become `registry_project_versions` rows and events (`registry_status_changed`, `scheduled_completion_changed`,
`registry_cost_changed`, `progress_reported`); dated facts from the sources themselves become events too
(`rail_sanctioned`, `rail_target`, `rail_cost_reported` with the change from the previous Parliament figure,
`rail_section_commissioned`, `rail_reported_taken_up` / `_completed` / `_survey`, `rail_milestone`). An event read from a
list or a section stands only while a current fact gives it (`CORRECTABLE`): after a corrected reading the next snapshot
removes or re-dates it, with no change event; so does a status change to "sanctioned" or "being built" that no fact says
any more (`_unsaid_status_changes`). Snapshots are logged in `rail_snapshots`.

**First build (2026-11-09).** Documents: 101 PIB releases (42 Cabinet / CCEA rail approvals 2019–2026, 25 HSR,
25 DFC, 9 USBRL), 510 Lok Sabha answers (back to Aug 2023, all .docx), 7 agency pages. ~5,850 observations ->
**845 projects** (842 Indian Railways, 2 DFC, 1 HSR): 274 doubling, 222 new lines, 82 third lines, 75 third + fourth,
39 fourth, 60 gauge conversion, 46 bypasses / chords, 7 bridges, 5 fifth + sixth, 4 multi-tracking, 27 unclassified,
plus the DFCs, the HSR and Ahmedabad–Dholera semi-HSR. Status: 475 under construction, 311 commissioned, 3 partly
commissioned, 18 sanctioned without later news, 38 not published. ~32,900 facts, 21 with a quote not found verbatim
(flagged on the card). Sanctioned cost (per project, Cabinet) on 29, latest Lok Sabha cost on 682, combined-only
Cabinet totals on 67; official target on 70, 4 of them passed; 723 with states (22 states); zone named by a source on
151 (the rest `ir`); builder named on 30. Geometry: 4 OSM corridors (HSR, WDFC, EDFC, USBRL; overpass.openstreetmap.fr,
cached) and 381 approximate lines through OSM stations (12,284 station / halt nodes, 10,568 inside India); 460 without
a line. Tender links ("rail" linker): 802 targets, 10 accepted, 6 review. Timing: crawl PIB 408 s first / 114 s
daily, Lok Sabha 1,236 s first backfill / 288 s daily (60 new answers), snapshot 130–330 s. The baseline was rebuilt
once on day 1 (zone attribution and duplicate-merge fixes, before any reader saw the ids; backup
`data/tracker.db.bak-pre-rail-rebuild-20261109T160819`); a second snapshot then gave 845 unchanged, 0 versions.

**LLM (opt-in, never daily).** `tracker rail llm --pending` lists what the rules could not read: 193 items on
2026-11-09 (1 PIB release that names no project, 192 prose-only Lok Sabha answers about one line). `tracker rail llm`
sends them through `llm.LLM.call` (cached; total cap 200 calls; quotes checked, unverified figures dropped) and stops
at the first credit / key error; then `tracker rail snapshot --offline-geo`. On 2026-11-09 the key had no credit: one
call, HTTP 400 "credit balance is too low" (not billed), pass stopped; all 193 remain pending. No other key is used.

**Gaps.** Railway Board budget documents (Pink Book / Demands for Grants): rb.indianrailways.gov.in moved to a new
CMS and links no works-programme PDFs; not built. DFCCIL (robots `Disallow: /`) and IREPS (robots `Disallow: /`,
login / captcha) are not crawled; zonal works tenders on IREPS are therefore not linkable. NHSRCL media briefs are
postback-only. News for commissioning dates is not wired for rail. Lok Sabha answers before Aug 2023 (most of LS 17)
were not read in the first backfill (cap 450; `tracker rail crawl -s sansad --max-answers N` continues it). Zone codes: a table takes a zone only from its own heading
sentence, so 694 projects use `ir`.

## State-built expressways (UPEIDA, HSIIDC, MSRDC, …)

`config/state_expressways.toml` (agencies, the expressways each builds, the pages to read, title aliases, OSM name
patterns), `sources/state_expressway_*.py`, `tracker sx run | crawl | snapshot | show | status`; source survey in
`docs/research/state-expressways.md` (usable: UPEIDA, HSIIDC, PIB; event log only: Mahasamvad, news; blocked by TLS:
MMRDA, MPRDC (both readable since 17-Dec-2026, not built for expressway facts); MSRDC's site is readable since
17-Dec-2026 under `config/tls/hosts.toml` (its tender list is read; its project pages are not); blocked by robots.txt: TNRDC, Mahatenders; most other states publish nothing usable).

```
state_expressway_agency       agency pages (fetched unstored, cleaned of navigation / footer / contact data, then
                              stored) + Progress Report PDFs that name the expressway; land-acquisition / plot /
                              khasra / land-record rows are never requested (URL + title); pages re-read <= weekly
state_expressway_corroborate  PIB title searches (shared `pib` documents), Mahasamvad WordPress search (sx_dipr),
                              a rotating share of Bing News / GDELT queries (shared `news` documents)
state_expressway_parse        rules: length, cost (+ land included / excluded), districts, lanes, mode, start / end,
                              opened / foundation / award / works start / deadline dates, package and concession
                              tables; progress PDFs (legacy-font report date); PIB title verbs + cost / length wording
state_expressway_registry     facts (sx_facts, quote-checked) -> registry_projects (layer state_expressway, agency =
                              the state body) per expressway and per published package; versions + events + costs
state_expressway_geo          OSM ways by name (overpass.openstreetmap.fr only, cached 30 days, ODbL) or an
                              approximate line through configured places (GeoNames), flagged
state_expressway_export       rows / cards / sx/ / geo/state_expressways.geojson, merged into the citizen files
                              (contract 2.8) by citizen_export.main
state_expressway_tenders      tender-link provider (linker state_expressways; UPEIDA tenders on the UP portal)
```

Only official facts set fields: the agency's own pages / PDFs, PIB releases whose title names the expressway, curated
corrections (`config/corrections.toml` entries whose entity is a state-expressway id). Mahasamvad and news give
"mention" events only (event log, "Possible match, not yet verified"). An expressway in the catalogue gets a row only
when an official source (agency page / list, PIB, Mahasamvad) names it; the others are searched but not shown.
Costs keep their basis (`total_project_cost` = land included as the agency says, `project_cost_excl_land`,
`project_cost_land_unstated`, `epc_contract` for package contracts, `not_stated` for PIB wording) and are compared only
like for like. Contact names / numbers / e-mails are never stored (value-level redaction before the raw store).

## Metro and RRTS registry

`config/metro.toml` is the catalogue: 31 systems, 61 sanctioned projects (the packages PIB and Parliament report on:
"Bangalore Metro Rail Project Phase-2A & 2B", "Delhi Metro Phase IV (03 Priority Corridors)", …) and 111 lines /
corridors (city lines, sanctioned extensions, new corridors; ids such as `bmrcl-pink-line`). It holds identity and
matching only (names, termini, which project a line belongs to, OSM relation keys, regex aliases, tender
organisations); 10 entries are `only_if_sanctioned` (Nashik Neo, Gorakhpur / Jammu / Srinagar Metrolite, Mumbai lines
11 and 14, Bengaluru Phase 3A, Jaipur 1C, the Delhi–Gurugram–SNB and Delhi–Panipat RRTS) and stay out of the registry
until a source records a sanction. Lines were discovered from Wikipedia and OpenStreetMap; nothing from the
catalogue is shown as fact.

Sources (`sources/metro_*.py`; polite client, UA `infra-tracker/0.1`, robots.txt, ≥ 2 s per host, raw store):

| Source | What | Notes |
|---|---|---|
| PIB (`metro_pib`) | Cabinet approvals (date, approving body, length, stations, cost, completion period, lenders, corridor lengths), revised-cost decisions, inaugurations | JSON endpoint behind Advanced Search "Show more" (titles, 2017 →); releases parsed with their tables (`release_text`); one PRID per (title, date) |
| Parliament (`metro_sansad`) | MoHUA / Railways answers: annexure tables (cost, length, physical progress as of a month, operational km, sanction and expected-completion dates, sections opened by year) and narrative ("likely to be completed by …") | LS 17–18 subject search + RS title search; 328 answers read; tables parsed deterministically (`metro_tables.py`: rows by serial number, columns from the header, values from the row's end; fund-release tables skipped) |
| Corporation pages (`metro_corp`) | status / progress pages in `[[corp_page]]` | 12 of 13 read (NMRC: TLS error); most are script-rendered shells with little text |
| News (`metro_news`) | Bing News RSS per system (`news` queries), publisher article when robots allows | 34 queries, 253 items kept, 40 articles |
| OpenStreetMap (`metro_osm`) | geometry + stations: route relations subway / light_rail / monorail (and a relation `osm_ids` names, whatever its route tag), Namo Bharat routes, metro construction ways, stations (with name:*) | the metro scan of a local India extract (`data/osm/metro-<extract>.json.gz`, `tracker corridors osm-metro`), read through an adapter in the shape the Overpass query gave (`metro_osm.from_extract`; until 9 December 2026 one Overpass query on overpass.openstreetmap.fr, now for approved users only); each read recorded with its path, sha256 and the extract's date in `metro_osm`; `--offline` re-parses the newest recorded copy. Refreshed by hand about monthly (below) |
| Wikipedia (`metro_wiki`) | discovery only | system articles' line tables; facts stored with tier `wikipedia`, never shown as verified |

**OpenStreetMap extract, monthly (by hand).** Geofabrik and download.openstreetmap.fr disallow `*.osm.pbf` for robots,
so no job downloads an extract. About once a month: download India's extract by hand
(https://download.geofabrik.de/asia/india-latest.osm.pbf, about 1.7 GB; keep the date in its name, e.g.
`india-261208.osm.pbf`), then run `uv run --frozen tracker corridors osm-metro ~/Downloads/india-<yymmdd>.osm.pbf`
(a few minutes: every metro, light-rail, monorail and RRTS way, route relation with its members' roles, and station,
with name:* tags, into `data/osm/metro-<extract>.json.gz`, git-ignored) and the metro step (`tracker metro crawl
--source osm`). The step reads the newest scan; with none on disk it keeps the last recorded copy. The corridor
drawings (`config/corridor_drawings/`) read the same scan and the street maps read the extract itself
(`tracker corridors basemap`).
The same extract feeds the national context (`uv run --frozen tracker corridors national-context
~/Downloads/india-<yymmdd>.osm.pbf`, about 15 minutes, `data/osm/national/context.json.gz`) that the route pictures,
the news maps and the site's **detail basemap** read: the next daily run sees the new context and builds
`app/public/data/geo/detail.pmtiles` again (`tracker basemap build --if-changed`, about a minute with tippecanoe;
`--force` by hand), and the data bundle carries it to both hosts.

**Facts** (`metro_facts`): subject (`line:` / `project:` / `system:`), field, value, the exact quote, `verified` (the
quote occurs in the stored source, whitespace-insensitive, and the figure / date occurs in the quote), tier (official
| news | wikipedia | osm), extractor (rule | llm). Rule facts are derived data, replaced per document on re-extraction.
Phone numbers and e-mail addresses are cut from stored document text. The LLM pass (`metro_extract.llm_extract_batch`,
reusing `llm.LLM`: cached, capped at 150 calls across runs, quote-verified, a fact's line / project must be named in
its quote) is opt-in; it has **not** run yet: the API key on the maintainer's machine returned "credit balance is too low", so every
fact today is from the deterministic rules.

**Resolution and snapshot** (`metro_registry.py`): one `registry_projects` row per line (agency `metro` | `rrts`, id
`metro:<line id>`, public id `metro-<line id>`), resolved from shown facts (verified, official or news): length and
station counts by consensus across documents (a PIB figure counts double; a line-level length far from the OSM
route's length is treated as a section's); a project's sanction, cost, progress and target apply to the line when the
project has only that line, else they are shown as the project's ("₹63,246 crore for the whole Chennai Metro Phase
II"); status from openings (dated sections, operational km), then construction progress, then sanction; a running
OSM route with no official opening record makes the status "not confirmed" rather than "under construction".

**Open length** (`metro_registry.open_length`, contract 2.33): what a running line adds to its city's "N km running"
(`metro/index.json` `cities[].open_km`, summed from the lines). A fully open line counts its whole length; without a
sourced length, the open length a source states (an operational figure or the sections opened) when it covers at
least 85 % of the line's OpenStreetMap route, else that route's measured length (`open_basis` "osm": the city figure
then reads "about N km", with the measured part in `open_km_approx`; the line page shows no km for it). A partly open
line counts the sections or operational length a source states, never more than its length. A line-level operational
figure longer than the line (its length x 1.05, else its route x 1.5) is a network or city total filed under it and is
not used ("280 kilometers ... operational in Delhi", read for the Green Line); a project's or system's figure goes to
its only running line when it fits that line (its length, else its route x 1.3), also for a line stated running with
no section of its own (Lucknow's 22.87 km). A running line with no length and no figure anywhere adds nothing and is
counted in `open_unknown`. A change of open length that is the same openings counted another way (a line already fully
open getting its length read or measured) writes a version, not a `metro_section_opened` event. Lengths and running
status that no extractor reads are added to `config/metro_curated.toml` with their quotes (a document is listed once:
its facts are replaced as a set). The audit's `metro_open_km` check compares each city's running length with the
newest official city-wise operational length held (MoHUA's tables in answers to Parliament, as `system:`
`operational_km` facts; "Delhi & NCR" and Mumbai rows cover several systems), allowing max(2 km, 5 %) plus the km
our sources say opened after that figure's date, and lists running lines with no figure.

**Status, targets and costs** (review of 2026-12-05): a line whose recorded openings (or its
own operational figures with their two ends) reach both catalogued termini is fully open, whatever its length
(`reaches_both_ends`; the termini must be the line's real ends: Line 9's is Subhash Chandra Bose Stadium, not the Phase
I end Kashigaon). A partly open line past its target is late even when the open length is not known
(`target_passed_extent_unknown` still says so). Targets: the newest official date (the line's, else its project's)
leads, then MoSPI's report, then news; a date only news gives is shown, never counted late (`target_tier`). A project
marked `part = true` in the catalogue (an extension: Dilshad Garden - Ghaziabad, Washermanpet - Wimco Nagar, Kochi 1A/1B)
is never the line's own: its cost is shown as that project's, its sanction is not the line's, and its first project's
length is not the line's. A line's cost leads with the latest figure on record; when it changed, the first one (usually
the approval's) is said beside it with the change. A work-done figure a source gives for one phase only names the phase
(`part` on the curated value: Line 5's 97.25 % is Phase I, Thane - Bhiwandi). A target that changed only because an
official date now leads over a news one is no re-dating: the line page and the change feed leave it out, and the
record's history says "Due date now X from an official source, in place of Y from news" (`target_correction`). A cost one document gives to two projects is held back where every other document's cost
for that project differs by more than 5 % (`repeated_costs`: LS Q.845 printing 6,230.99 for two Phase IV rows). A newer
status `on_hold` (the operator's "suspended until further notice") takes a running line off the running length
(`suspended_km`; the audit adds it back when comparing with an older official table). Rules: a stretch whose two ends
both lie on another line of the system is that line's (`metro_openings.stretch_of_another_line`: the Blue Line's
Baranagar - Dakshineswar under the Pink corridor's row); "4 Elevated & 4 Underground stations" counts 8; a decorated
or special train inaugurated is not a section opened. When a rule changes, bumping `metro_run.RULES_VERSION` makes the next run
read every stored document again once (no manual `extract --force`). A fully open line carries no works progress and no
target on its card (the history keeps them).

**Events are what a source reports, never our counting** (review of 2026-12-06). A `metro_section_opened` event is one
section a source says opened on a day (`opening_events`: its stretch and km as the source states them, dated that
day; openings within 180 days of the snapshot); every other section-opened event of the line is dropped at each
snapshot (an earlier rule wrote them from changes in the counted length: "72 km now open, was 30"). A changed open
length is never an event; neither are a work-done or cost figure appearing or disappearing, a cost whose scope changed,
a cost stated no later than the one it replaces (a copied figure set aside), a rounding change, a removed target, or a
status from a document dated more than 60 days before the last snapshot (an old document newly read). A status the
source dates ("suspension of Monorail services from 20th September 2025", status value `date`) is dated that day. An
earlier "now partly / fully open" on a line nothing of which is recorded open is dropped. Who states the open length is
kept (`open_tier`: official | news | osm); a city's running length says "about" when part of it is measured on the map
or stated only by news. A line's OpenStreetMap route length counts one direction of each service its relations name
(`metro_osm.route_km`: a branch adds its own track, a reverse direction or a short-turn nothing; until 06-Dec-2026 only
the longest relation counted, so Delhi's Blue and Green lines lost their branches). An extension's cost (catalogue
`part`, or a one-line project that is not the whole line) is shown as that stretch's: "for X only, a part of this line"
(cost scope `part`). A line's own cost statements join its project's lineage when the project is the whole line, so a
newer official figure leads. The audit's `metro_open_km` check also flags `opening_not_recorded`: held documents whose
titles report an opening in a city (official, or news from two publishers) newer than every opening we record there.

Target dates keep their history (the date in the sanction order, then each later document's expected date; a later
date in a later document is a slip). Costs keep their lineage (first sanctioned figure, later figures with kind and
Δ%) and go to the shared `costs` table as `item_type metro_project`. Each daily snapshot is diffed with the stored
row: a change writes a `registry_project_versions` row and an `events` row for status, target date, cost, progress,
open length or sanction (`metro_section_opened`, `metro_sanctioned`, `scheduled_completion_changed` with
`delta_days`, …), with the source of the new value. Baseline: 2026-11-09 (101 lines, no events).

**Tenders**: `sources/metro_tenders.py:tender_targets` is listed under `[linking] providers` in `config/portals.toml`,
so `tracker tenders link` links metro tenders daily (linker `metro_tenders`: the system's organisations from
`[[tender_org]]`, the line's distinctive aliases and `[[tender_hint]]` patterns, sector metro); first run 19
accepted, 14 review. Maharashtra's portal is not crawled (robots.txt), so MMRCL / MMRDA tenders appear only when they
are on CPPP; Pune Metro's are read from its own page (below).

**Corporation tender pages** (`sources/metro_corp_tenders.py`, `config/metro_tender_pages.toml`, `tracker metro
tenders-crawl`, daily after `tracker metro daily`): GMRC (live + awarded), Pune Metro (live + awards on one page) and
CMRL (awards; its live tenders are on CPPP). Every `<table>` whose header names a tender number and a work column is
read; columns are recognised by header text. Live rows go to `tenders` (source = corporation key, id
`<key>:<reference slug>`), with `tender_versions`, events and `tender_meta`, as the GePNIC crawl does; the citizen tender
files list them as one more "portal". A reference number another source already holds for the same corporation is not
stored twice. NIT PDFs (first 3 pages, once each) give the approximate cost of work (a `tender_estimate` cost with its
GST basis), the completion period and the EMD; only their cleaned text is stored. Award rows become `metro_facts` (field
`award`: contractor, value and basis when published, award / work-order date; tier official, source `corp_tenders`)
on the line, project or system they name; an award matching a held tender also adds a `contract_awarded` event. Only
the tables, with phone numbers / e-mails removed, reach the raw store; an individual named as contractor is not stored
by name. Survey of the other 15 corporations (JavaScript-only, TLS errors, stale, already covered by CPPP / GePNIC):
`docs/research/metro-corp-tenders.md`. First run 2026-11-25: GMRC 86 live tenders (14 linked to a line) + 352 awards,
Pune Metro 54 + 141 awards, CMRL 219 awards.

**Packages from other sources** (`sources/metro_package_sources.py`, `config/metro_packages.toml`, contract 2.28). The
corporations' award pages and tenders give packages for few lines, so `metro_packages.load` adds (a) the "Contract |
Contractor" tables on The Metro Rail Guy's information pages (`tmrg_posts`, tier specialist: at most 15 quoted words, the
page's date, history only; a lowest bidder, a cancelled tender or a terminated contract is not an award), (b) awards that a
stock-exchange filing (tier filing) or a post of that site states (each kept only while its words are in the stored
document), and (c) tenders named by a `[[tender]]` rule (DMRC tenders for Patna). A package several sources state is one
row: the best tier first, the others in `also`. No money figure is read from the tables: they print none, and the site's
"X wins" headlines often report a lowest bid. `builders/index.json` counts official packages only. The
line pages list them (`app/src/components/metro/packages.tsx`), each with its tier.
A contractor name withheld in one metro row is withheld in every other one (`sources/metro_names.py`): the withheld names,
read in memory from the rows of the award facts and the specialist cells, are matched to every contractor value, `also`
statement and quote of the metro files, spelled another way or inside a joint venture too, and removed from their texts.

**First run (2026-11-08/09).** Crawl: PIB 140 releases (120 s), Parliament 328 answers (~10 min over two runs),
corporation pages 12 (95 s), news 253 items (258 s), Wikipedia 26 pages (65 s), OSM 2,139 elements / 4.2 MB (106 s;
data as of 2026-08-22). 971 facts (930 verified: PIB 162, Parliament 755 of 795, news 2, corporation 1; Wikipedia 11
unverified). Registry: 101 lines in 25 cities, 27 systems (100 metro, 1 RRTS): under construction 40, partly open 30, fully open
1, approved not started 6, not confirmed 24 (mostly long-running lines with no official opening record yet, e.g.
Delhi Yellow Line, Hyderabad, Kolkata Blue); 22 late against an official target (median 313 days). Coverage: sanction
date 47 lines, cost 72 (revised 2), target date 56, progress 61, length 40, stations 14, OSM route 49 + approximate
9 (43 none). Export: `metro/` 2.3 MB (101 cards, median 20 KB), `geo/metro.geojson` 150 KB, `geo/metro-stations.geojson`
261 KB (1,005 stations).

## Citizen export (contract v2)

`tracker citizen-export` → `app/public/data/` (documented in `docs/data-contract.md`, which every export copies to
`app/public/data/DATA_CONTRACT.md`): `index.json`
(freshness, counts by plain status and agency, late count + median days late, data-quality counts, states,
constituencies, districts), `projects.min.json` (one compact row per project), `projects/<id>.json` (full card:
plain fields, change history, events, raw NHAI fields minus contacts; for linked projects the whole tracker
timeline via `build_timeline` + the existing export: tenders, extensions, events, costs, cost_summary),
`strings.en.json`, `geo/{nhai,morth,nhidcl,states}.geojson` (simplified, < 5 MB each), `geo/places.geojson`
(cities and towns for map labels from the GeoNames originals that `tracker places-fetch` stores once, with their
sha256, in `data/originals/geonames/`; the export never downloads them) and `geo/routes.pmtiles`
(z2–9, when tippecanoe is available: a local binary, or the docker image `infra-tracker/tippecanoe:2.79.0`, built
from the official felt/tippecanoe repo at tag 2.79.0 with
`docker build -t infra-tracker/tippecanoe:2.79.0 https://github.com/felt/tippecanoe.git#2.79.0`; it runs with
`--network none`). Ids are URL-safe: `nhai-n-05032-01001-ts`, `morth-59205`. Writes are atomic per file,
`index.json` last; cards that no longer exist are removed. Read-only on the DB (in-memory copy).

## Agencies and builders (contract 2.21)

`agencies/index.json` and `builders/index.json` (`src/infra_tracker/agencies_export.py`, `builders_export.py`; written
by `tracker citizen-export`, alone by `tracker builders-export`) give the site its agency pages (`/agencies/`,
`/agency/<slug>/`, translated) and builder pages (`/builders/`, `/builder/<slug>/`, no copy per language: the language
switcher re-renders them in place, docs/i18n/site.md). Agency figures
are counted from the rows the export writes (so an agency page says what the record pages say) plus NHAI's latest MIS
lists and NHIDCL's register from the DB; which agencies get a page, their record keys and tender organisations are in
`config/agencies.toml`. MoRTH's 1,584 GeoServer records (last updated 2016-18, no status) have no page: `/agencies/`
names them in a note outside every figure.

The pages lead with figures and keep the words as notes under them (`app/src/components/firms/viz.tsx`): stat tiles,
a status bar in the map's status colours, ranked bars, a delay histogram and contracts per year, all HTML and inline
SVG rendered at build time (no chart library, no extra files, each chart with its figures as text). The two hubs are
tables, sortable by any column and filtered by group, name, agency or state (`table-tools.tsx`, the only client code).

Builders come from official lists only (NHAI MIS lists, the completed list, NHIDCL's register, state bodies' own
contractor fields, metro corporations' award pages), one contract per package and builder. `config/builders.toml`
holds the switches (`min_contracts` 3, `person_named_registered` false, `builder_lateness` false), the common-name
guard and the curated firms (spellings, abbreviations, project companies that are one firm). A builder gets a page
only when it is a registered entity, its name does not read as a person's (`names.reads_as_person`, every partner of
a joint venture checked) and it holds at least 3 works contracts; joint ventures credit each partner, and a name is
split into partners only where every side is a whole firm name (a legal word, a known firm, a curated name). Every other
contract is counted in aggregate, never named. 30-Nov-2026: 38 agency pages, 213 builder pages; 1,675 of 3,563
works contracts credit a builder with a page; 177 firms (334 contracts) held back as named after a person.

**Reality check of 05-Dec-2026 (builders, agencies, counts).** A joint venture's contract counts as a contract for
every partner, but its value only at a published share (config/builders.toml `[[jv_share]]`, the firm's own
statement); otherwise it is shown apart (`value.jv_cr`) and never added. A metro package listed twice by its
corporation counts once. MoRTH has an agency row with its records that carry a published status. The home tiles, the
state hubs and /highways/<state>/ count every record with a published status, also those only a register lists
(browse rows `np`, no page), and show Parliament's state-wise count of works under construction beside them
(`official_totals.py`, `index.official`; audit `official_totals`); "Most late in" is counted from the same rows as the
tiles. Audit: `builder_value`.

## Hosting (Cloudflare Pages) and "Tell us" reports

The site is the Cloudflare Pages project `kaam-chalu-hai` (production branch `main`), served at
https://kaamchaluhai.in, with the per-project files in R2 (`docs/r2.md`). The GitHub workflow `deploy.yml` deploys
it (`docs/deploy.md`): `scripts/deploy-site.sh [dir]` checks the export (index.html, ≤ 20,000 files, ≤ 25 MiB a file,
data age, page count against the live sitemap), uploads the changed R2 files and runs `wrangler pages deploy …
--project-name kaam-chalu-hai --branch main` from `app/`, which is where wrangler finds `app/wrangler.toml` (vars,
D1 and R2 bindings) and `app/functions/`. It uses the API token of the `production` environment. The daily
job never builds or deploys the site on the operator's machine. Contributors never need Cloudflare access: pull requests are built but not deployed, and `npm run dev` / `npm run build` run without it.

- `functions/_middleware.js`: an optional private-preview gate, HTTP Basic Auth on every path (user `preview`;
  password = Pages secret `PREVIEW_PASSWORD`) while `PREVIEW_GATE` in `wrangler.toml` is not `off` (it is `off`: the
  site has been public since 28-Nov-2026); `www` redirects to the apex and `*.pages.dev` copies get
  `X-Robots-Tag: noindex, nofollow` (`docs/seo.md`); HTTP Range (206) for PMTiles, which the Pages asset server
  ignores behind Functions; and the per-project files from R2.
- `functions/api/tellus.js`: `POST /api/tellus` (same-origin JSON ≤ 4 KB, strict fields) → D1
  `kaam-chalu-hai-reports` (binding `REPORTS`, schema `app/migrations/`, apply with
  `wrangler d1 migrations apply kaam-chalu-hai-reports --remote`). Stores the fields, a random id and the hour
  received; no IP or header. 5 POSTs a minute per client via a D1 counter keyed by a daily-salted SHA-256 of the IP
  (salt = HMAC of the UTC date under the secret `RATE_SALT_KEY`; rows deleted within minutes), because Pages
  Functions cannot use the Workers rate-limiting binding.
- `functions/api/hit.js`: `POST /api/hit` {via, path} (same-origin JSON ≤ 512 bytes) → the D1 counter `share_hits`
  (day, via, section, path, n): one visit that arrived through a shared link (`?via=wa` from the WhatsApp button,
  `?via=link` from "Copy link"; `src/components/share-arrival.tsx` sends it once and drops the tag from the address
  bar). Nothing about the visitor; 10 a minute per client on the same counter as Tell-us, under its own keys.
  `docs/analytics.md`, "Shared links".
- `public/_redirects` (old `/p/corridor-*` ids → `/c/*`) and `public/_headers` are copied into `out/` by the build.

`tracker reports pull` copies rows after the last pulled one (`data/reports-pull-state.json`) to
`data/reports/<date>.json` (contract fields + `id`, `received_at`) for `tracker reports import`, and purges expired
rate-limit rows.

## Corridors and enrichment (every project, not just the seed)

Modules `corridors.py`, `enrich_store.py` (tables), `enrich_sources.py` (crawls), `enrich_plan.py` (news plan),
`enrich_match.py` (document -> project / corridor), `enrich_extract.py` (rules, corrections, LLM), `enrich_export.py`
(citizen files, contract 2.6), `enrich_run.py` / `enrich_cli.py` (`tracker enrich …`); config `config/corridors.toml`,
`config/corrections.toml`; tests `tests/test_corridors.py`, `tests/test_enrich.py` (Dholera + Vadodara–Mumbai fixtures).

**Corridors** (`corridor_corridors`, `corridor_members`). NHAI's UPC is `N/<programme><corridor>/<package>/<state>`:
every package of one corridor code carries NHAI's corridor name (`concession`, e.g. `N/01008` "Ahmedabad - Dholera
EXP"), so a code with 2+ packages is a corridor (kind from the programme digits: 01 expressway, 02 national
corridor, 04 economic corridor, 05 inter-corridor route, 06 feeder route, 08 other corridor, 09 standalone, …).
`config/corridors.toml` renames / merges codes and defines sections (`parent` + regexes on package names), e.g.
Delhi–Mumbai Expressway (`N/01001`) → Delhi–Vadodara (32 packages) and Vadodara–Mumbai (Pkg I–XVII + the
Borivali–Kirawali spur, 18). Inside each corridor, packages sharing a **name stem** (package markers Pkg / Package /
Section / Phase with Roman or Arabic numbers in any hyphen / spacing, km ranges, brackets and work words removed;
spelling variants merged) form sections when there are 3+ (or 2+ with distinct package numbers) and they are not
(nearly) the whole corridor; MoRTH / NHIDCL packages of one state and NH sharing a stem with package markers or km
ranges also group. Per corridor: package rows (label, number, km range, main / spur chain, role works | om | study),
rollup ("All 4 packages complete", "6 of 18 packages under construction, 6 late; …"), length and NHAI total capital
cost summed over works packages on one basis, earliest / latest scheduled completion, union geometry. Hand check
(2026-11-09): 30 random corridors, 88 sampled memberships, all consistent with the corridor (2 debatable: a road
safety package in Chitoor–Ranipet and the Patna Ring Road in Aurangabad–Darbhanga, both as NHAI files them).

**Approximate routes** (`corridor_routes`, `geo/approx.geojson`, never shown as the alignment): for route-less works
packages, a straight segment placed by km chainage between the neighbouring packages that have NHAI routes (the gap's
two ends are the closest end points of the neighbours; rejected when the straight distance does not fit the chainage),
else by package order and length, else along the work's own NH on the Data Lake's NH network map between two places
of its name (see "NH network map" below), else a straight line between the two end places in the name found in
GeoNames (same state, distance 0.35–1.1 × the length). Not done: OpenStreetMap linear referencing (needed for spurs whose
villages GeoNames does not have, e.g. the VME spur Pkg XIV–XVII). Since 20 December 2026 the export draws none of the
straight ones (chainage, sequence, end places): a traced line instead where one passes its checks (see "Traced lines
for every project"), else no line.

**Sources** (documents shared with the seed crawlers: same `documents` rows, source names and keys). PIB: the JSON
search behind Advanced Search, one year window at a time, every release of MoRTH (69), PMO (3), Cabinet / CCD / CCEA /
CCI (61, 62, 63, 70) since 2021-11 that passes a title filter, plus road-keyword title searches across all
ministries (backgrounders); release pages rendered with lists and tables. Parliament: Lok Sabha 17–18 subject
searches, MoRTH answers on highway subjects, Word file (tables) else PDF, newest first. News: a rotating plan
(`enrich_news_plan`): every corridor (Bing + GDELT), late / under-construction / awaiting-award projects and projects
completed in the last 24 months (Bing), each due 7 days after its last query → ~83 Bing + ~45 GDELT queries a day
(`tracker enrich status`); items kept only when the title / snippet names the entity; articles fetched (robots
checked) for those with an event word. ≥ 2.5 s per request to PIB / sansad.in, 3 s Bing, 6 s GDELT, 2 s publishers.
newindiasamachar.pib.gov.in disallows robots, so it is never fetched (it is cited as a curated source only).

**Matching + extraction** (rules first). A passage (sentence, list item, table row; PDF rows re-joined) is matched to
corridors by their names / aliases with the corridor word (any separator), expressway numbers (NE-8) and acronyms
(VME), and to packages by their two end places next to each other (+ NH, km range, package number + phase).
Several packages of one corridor named by the same places → the corridor; "Package VIII of the Vadodara–Mumbai
Expressway" → that package; "<X> section / stretch of <corridor>" → the corridor with `scope: section`. Event cues
(sanction, foundation stone, award, appointed date, opened on trial / to traffic, inauguration, completion,
termination, re-tender, cost revision; under-construction statuses for reconciliation) take the date right after the
cue or the nearest stated date (day-month without a year takes the document's year); a same-day PIB / news report
("today", "PM inaugurates …") takes the document date; future dates are `planned`; defect / accident tables, questions,
rail / metro / airport passages, arbitration "awards" and "projects worth …" bundles yield no events. Every quote is
the stored text itself. Cost figures (≥ ₹10 cr) only from passages about one entity, kind / basis from the words
(basis `unknown` unless stated), combined figures marked and never compared. Tenders: balance-work / re-tender / 2nd
call tenders linked to a project or corridor become `retender` events.

**LLM** (`tracker enrich llm --calls N`, daily `--llm-calls 100`): only candidate documents (linked, but no dated rule
event for the entity), Sonnet via `llm.py` (headless Claude Code, cached; see "Model calls"), structured output; an
event is kept only when its quote is
found verbatim in the stored text and its date is in the quote or is the document date; a figure must appear in its
quote. The run stops at the first usage-limit / credit / auth error (or two failed calls in a row) and reports the
rest as "LLM pending". On 2026-11-09 the key had no credit: 1 call refused (HTTP 400, not billed), $0 spent.

**Corrections** (`config/corrections.toml`, `tracker enrich corrections --check`): id, entity (project or corridor id),
claim, event type, date and ≥ 1 source URL (+ optional quote, costs). Applied as `curated` events / figures beside the
crawled ones; an entry with an unknown entity or a missing source is rejected and reported.

**Contract package rosters** (contract 2.24, 2.25; `config/package_rosters.toml`, `src/infra_tracker/package_roster.py`,
`tracker enrich rosters`; tests `tests/test_package_roster.py`): for each road in the file (Delhi–Mumbai, Delhi–Amritsar–Katra,
Surat–Solapur + Solapur–Chennai, and nine state expressways) the contract packages published sources list, each with
its source and exact words. The check fails on a package without a source or quote, or with a fact (label, km, length,
builder, award date, value) that is in no quote of its own. `citizen-export` matches each package to the tracker's
records (inside one road, or the section the roster names, one to one): same package number and an agreeing stretch
(km range, else length or both end places), or both km ends when one side has no number; an expressway of one series
(state expressways) by number when nothing contradicts. Anything else stays unmatched with `why`: `none_found`,
`differs`, `ambiguous`, `record_missing`. The road's card and its section cards get `package_roster`: `listed`,
`with_record`, `without_record`, `totals` (every total a source states, with its quote; `also` further quotes, `parts`
its own breakdown, `table` it lists the packages one by one and `not_in` those it leaves out, `unexplained` it does not
say which packages it counts), `totals_differ`, `no_total`,
and `packages` [label, section, place, km, length_km, contractor, awarded, value_cr, agreement, started, parts, sources,
state, record, why, listed, listed_on, listed_by, tender]. `state`: `record`; `listed` (no record, but the source is
NHAI's balance-for-award or awarded-not-started list, or a tender, or the builder says the package is done: `listed` =
`completed`, `listed_by` the kind of source); `none` (no status data found). Source kinds are ranked (government, then
exchange filings, the builder's own documents, rating notes, specialist sites, news); the page names the
kinds that are not government. A Samruddhi package takes its facts from MSRDC's archived project pages and is matched by rule; its
corrections entry only fills gaps and must reach the same record. `parts` of a package are another document's packages
on the same km, shown and not counted. The block is attached after every count,
rollup, map layer and list row is made and nothing reads it but the two card pages, so a package without a record is
counted nowhere. The export's output lists `not_in_roster`: works records on the card that the roster does not name.

Every other corridor takes its block from the status lists the store holds whole (contract 2.25;
`src/infra_tracker/list_rosters.py`, `tests/test_list_rosters.py`): NHAI's four monthly lists (under implementation,
awarded but not started, balance for award, completed) and NHIDCL's project list. A row a list reader had linked for
certain to one of the corridor's works records is that package when its stretch or length and number agree with the
record (newest list first, one row per record; the quote is the row's name of the work); a row that contradicts its
record is set aside. A row of the newest lists with no such link joins when it carries a package number, is construction, lies in the
corridor's states and names the corridor, or a stretch ("A-B") one of its works records names; it is matched by the
same rule and, with no record, shown as `listed` (`under_implementation`, `awarded_not_started`, `completed_list`,
`balance_for_award`) with the whole row as its quote. `why` gains `overlaps` (a record covers part of its km);
`ambiguous` also when the list's own linker left two records that fit equally well. The lists give no totals: those of
government documents, and reviewed rows the rule cannot place, are `[[corridor]]` entries of the same config file. The
export's output gives `without_record`, `set_aside` and `no_list`; where it was looked: docs/research/award-sources.md.

**Reconciliation** (export, never an override): a sourced opening / inauguration / completion while NHAI's list says
not done, an award while it says "builder not chosen", a termination it does not show → conflict notes ("Opened
31-Mar-2026 (PIB and news). NHAI's list shows “Under construction” as of 09-Nov-2026."); MoRTH / NHIDCL records with
no published status get the sourced milestone as information; NHAI "complete" with an opening reported after the
scheduled date, and terminated contracts with a re-tender → information notes. "Opened N after the scheduled date"
is only said when the opening date is sourced.

**Tender linking**: corridors are a `tender_link` provider (`infra_tracker.corridors:tender_targets` in
config/portals.toml → linker `corridors`, run by `tracker tenders link`); `tracker enrich link-tenders` then links a
corridor tender to the package it names (package number, km range, both end places, "starting / end point") as
linker `corridor_packages`. Dholera: the SPRR interchange (`cppp-2026-nhai-290099-1`) → corridor + Pkg I (start
point); the street-lighting O&M (`cppp-2026-nhai-290192-1`, km 0–109) → the corridor. VME Pkg VIII's AE-for-balance-work
2nd call → Pkg VIII (+ a re-tender event).

**First run (2026-11-09, backfill still running).** 311 corridors (259 top level: 235 from NHAI codes incl. 16
config entries, 11 MoRTH / NHIDCL stems; 52 sections), 1,755 of 3,617 registry projects in a corridor (1,722 of
1,809 NHAI). Approximate routes for 121 of the 897 route-less NHAI projects (43 by chainage, 1 by package order, 77 by
GeoNames end places). Backfill crawls (PIB 25,185 search records → 1,661 releases to read at ≥ 2.5 s; 500 MoRTH
Lok Sabha answers; the whole news plan once) take ~4 h; when this paragraph was written 1,432 PIB / Parliament / news
documents were held, 517 of them linked to a project or corridor; 166 projects and 26 corridors had sourced events.
Dholera, found by the rules on their own (PIB 27-Feb-2026 "opened to the public for testing purposes", PMO release and
news 31-Mar-2026, Lok Sabha "Ahmedabad - Dholera EXP | 109 | Completed") and by the curated entry: "Opened to traffic
on a trial / testing basis on 27-Feb-2026: about 2 years and 1 month after the last of the packages' scheduled
completion dates in NHAI's data (scheduled 19-Jul-2023 to 21-Jan-2024)"; costs ₹4,929.14 cr (NHAI, sum of 4 package
TCCs) · ₹5,800 cr (PIB, "total project cost") · ₹5,100 cr (news, basis not stated), not called an overrun.

## Contract awards (NHAI MIS lists + contractors' exchange filings)

NHAI's Data Lake lags on contract changes (a terminated package keeps its old contractor and LoA date for months), so
two primary sources of awards are read (`sources/nhai_awards.py`, `sources/exchange_filings.py`; CLI `tracker awards`;
daily step `awards`, before `enrich`). Route verdicts (robots.txt, terms, what was tried): `docs/research/award-sources.md`.

* **NHAI MIS lists.** The MIS page lists, per month, PDFs whose names follow no pattern (`Awarded_year_01-04-2024.pdf`,
  `Awarded_not_appointed-OCT2026.pdf`, `MIS_Report-May_BFA-1-05-2026.pdf`, ...); a month's set appears in the first
  days of the next month ("Status as on 01-Nov-2026"). Rows are split on the serial numbers and parsed from the right
  (states, contractor, lanes, mode, cost, dates, length, NH; the rest is the project name) → `award_rows`, one row per
  (PDF copy, serial number), so the history across months is kept. "Projects awarded in FY" lists stop at FY 2024-25.
* **Company filings.** Each company's own listing (`adapter` html / kec_json / rvnl_api) → order-like entries in the
  window → PDF → text (phone numbers, e-mails, signatories and membership numbers / DINs cut out before storing;
  listing pages and RVNL's JSON are cleaned before they reach the raw store; the PDFs themselves are kept as published).
  Rules read the SEBI "Annexure I" table and the letter: "declared L1" / "lowest bidder" → `bid_l1` (never `award`),
  "received Letter of Acceptance / Award" → `award`, appointed date, termination; value + basis (quoted / accepted price,
  bid project cost), GST, duration. The model (llm.py path: headless Claude Code, cached) reads only letters the rules
  could not settle (tables, several projects), <= 20 `claude -p` runs a day / 300 for the backfill; every quote, figure
  and date it returns must be in the
  stored text. Event date: the date the text states for the event, else the letter's own date, else the listing's;
  without one the item stays staged (`award_items`), unpublished.
* **Linking** (`sources/award_link.py`): km range vs the package's chainage, corridor alias + package number ("Pkg-IX",
  "Phase-I Package-VIII"), place names (corridor names blanked), NH, state, length; LoA date / cost / mode break ties
  between registry records of one stretch. Accepted (≥ 0.60, 0.15 clear of the runner-up) → confidence 0.9; weak →
  0.6; else unlinked with the reason (kept in `award_rows` / `award_items`).
* **Publishing.** Linked items → `enrich_events` (extractor `nhai_awards` / `exchange_filing`, `curated = False`) and
  `enrich_costs` (cost_kind `awarded_bid`, or `balance_work` for "Balance work ..."; basis `epc_contract` for EPC /
  item rate, `bid_project_cost` for HAM / BOT / TOT). NHAI events: LoA dates (and appointed dates of the
  under-implementation list) of the last 24 months, and older ones where the linked record gives the same date itself;
  a record approved and not awarded that the latest Balance-for-Award list shows: `balance_for_award`, reported.

## NHIDCL monthly status register

The NHAI GeoServer's 224 NHIDCL records (`nhidcl-<bpid>`) carry no status labels and date from 2016–18, so they used
to show "No status given". NHIDCL publishes a monthly PDF register on https://www.nhidcl.com/en/current-status
(409 projects as on 30-09-2026: stage, NH, length, TPC, awarded cost, award / appointed dates, physical and financial
progress, scheduled / likely / actual completion, contractor). `sources/nhidcl_status.py`, CLI `tracker nhidcl run |
relink | status [--unmatched]`, daily step `nhidcl` (before `enrich`). Survey and other candidate sources:
`docs/research/new-sources-2026-11.md`.

* **Access.** robots.txt allows it; NHIDCL's copyright policy allows reproduction with prominent acknowledgement. The
  server sends the wrong intermediate certificates; the Sectigo DV R36 intermediate its leaf names (AIA) is pinned in
  `config/tls/` and the chain must still reach a certifi root (partial chains refused; verification never disabled).
  The same folder's `hosts.toml` lists per-host exceptions read by every `PoliteClient` (`http.tls_hosts`), each
  with its reason and the day it was checked: `legacy_renegotiation` (a server without RFC 5746 secure
  renegotiation: KRCL, MP Metro, MPRDC) sets `OP_LEGACY_SERVER_CONNECT` and nothing else; `cert_name` (msrdc.in →
  `mahaonline.gov.in`, the hosting platform's certificate) verifies the chain as always and then requires exactly that
  name in the certificate's subjectAltName instead of the URL's host. Both are mounted for the listed hosts only; a
  caller's own transport (tests, the pinned-intermediate sources) serves every host itself.
* **Privacy.** The e-mail column is dropped while the table is read, every cell is cleaned of phone numbers / e-mails,
  and the PDF is never written to disk: the raw store keeps the cleaned table (JSON). A contractor cell without a
  company word may be a proprietor's own name and is withheld (22 rows on 30-09-2026).
* **Matching.** NHIDCL's PMIS id (printed up to the Feb-2026 edition, carried to later editions by UPN) is the record's
  bpid: an exact match. Otherwise state, NH, place names, km range, length, TPC / awarded cost and contractor; only a
  1:1 match (same stretch) is published; a bridge or slope work on a longer stretch is kept as `part`.
* **Published.** `enrich_events` / `enrich_costs` (extractor `nhidcl_status`, confidence 0.9): award, appointed date,
  actual completion, the likely completion date as the planned date (with the slip against the previous edition),
  termination, ongoing status; TPC (sanctioned, total project cost) and awarded cost. `registry.load_rows` overlays the
  newest report's status, dates, progress, TPC and contractor on the matched records at read time
  (`row["status_source"]`, exported as `status_source` on the project card); the stored registry row is not changed.
  First run 25-Nov-2026 (editions 28-02-2026 + 30-09-2026): 73 of 224 records moved from "No status given" to a status
  (62 done, 6 being built, 5 contract cancelled); 265 report rows have no 1:1 record (newer projects, packages).

## MoSPI monthly Flash Report (road works of Rs 150 crore and above)

Most national highways we held no record for (253 of 660 on 03-Dec-2026, e.g. NH-548B, 753F, 516E) are built by the
state PWDs' NH wings for MoRTH, which the NHAI Data Lake's `morth_link_projects` layer (2015-18) barely covers. MoSPI's
monthly Flash Report on central sector infrastructure projects costing Rs 150 crore and above lists every ongoing one
(generated from PAIMANA from what the ministries enter on CRIP). `sources/mospi_flash.py`, CLI `tracker mospi run |
relink | status [--held]`, daily step `mospi` (before `enrich`). Survey: `docs/research/new-sources-2026-12.md`.

* **Access.** The publications list is the anonymous JSON the ministry's own page reads; the newest edition's PDF is
  fetched only when its URL is new. MoSPI's copyright policy (2026) allows reuse with prominent attribution.
* **Parsing.** pdfplumber words with their positions and fonts: the column edges come from each page's header row; a
  row is its name lines, the agency line (bold italic), the PAIMANA project code and the "(legacy code) (PMGID)" line;
  ministry / sector headings are told apart by the wider gap above the name. The road ministry's rows (October 2026:
  972 ongoing, 21 completed), the railway ministry's and MoHUA's urban public transport rows are kept (below); every
  other ministry is skipped. The PDF is not stored; the raw store keeps the parsed rows (JSON). `PARSER` (2) is stored
  with each edition: an edition read by an older parser is fetched and read once more.
* **Fields.** name, agency (NHAI / MoRTH / NHIDCL), project code, state(s), approval and start month, original /
  revised target month, original / revised cost, cumulative expenditure, physical progress %, (table 3) the month of
  completion; NH numbers ("NH-60 new NH-14" gives 14), length from the km ranges in the name.
* **Matching.** The NHIDCL scorer (state, NH, place names, km range, length, cost) against every NHAI, MoRTH and
  NHIDCL record; only a clear 1:1 match is `accepted`, and a match whose NH numbers disagree with the record's (no two
  places and no km overlap to explain a renumbering) is only `weak`. October 2026: 608 of 993 rows accepted.
* **Records of our own** (layer `mospi_flash_register`, key `paimana-<code>`, list-only like NHIDCL's register-only
  records, `registry.REGISTER_LAYERS`): a MoRTH row of table 6 with an NH number and no record of ours that even
  plausibly is the same work (a candidate scoring >= 0.40 with a shared place, overlapping km or the same cost and no NH
  disagreement). Rows with such a candidate are held (`tracker mospi status --held`), never created; NHAI and NHIDCL
  rows never create records (their own registers are held in full). Each later edition is diffed like a Data Lake
  snapshot (versions, change events); a work the report no longer lists is delisted.
* **Published** (extractor / source `mospi_flash`, 0.85) for accepted rows and the records of our own: the approval
  month (`sanction`), the revised (else original) target month as the planned completion with the slip against the
  previous edition, "being built" as of the report month, the completion month (table 3); original and revised cost
  (total project cost). Dates are month-precision ("2027-08").
* **First run (03-Dec-2026, October 2026 edition):** 111 MoRTH works became records (114 NH numbers); 2,146 events
  and 1,151 cost figures on 703 records; missing NH numbers 253 -> 212, NH km covered (each NH up to its length)
  61 % -> 63 %. 115 MoRTH rows are held with a plausible record, 47 NHAI rows unmatched.
* **NH numbers for records that publish none** (`nh_fill_check`, `apply_nh_overlay`): a record whose own NH field and
  name give no number takes the one the report's row names, only on an unambiguous match (one record, one NH number,
  same agency (a MoRTH row may be an NHAI or NHIDCL record) and state, two shared places or overlapping km or the record's own description naming that NH, cost
  within 10 % of a usable record cost, length within 0.67-1.5 x, no conflicting row). A held row that passes is
  `attached` to its one plausible record (no record is created). The stored `nh` field is never changed: the number is
  added at read time as `nh_report` with `nh_source` (registry.load_rows, the audit's `by_report`), exported as
  `facts.nh_from_report` (contract 2.30) and shown with the note "NH-x per MoSPI Flash Report <month>; the agency's own
  record gives no NH number". First run (04-Dec-2026): 5 records, missing NH numbers 212 -> 210; the 63 held rows that
  stay held and why: `docs/research/new-sources-2026-12.md`.
* **The page's status box** (`app/scripts/lead-rules.mjs` `pickReportedStatus`, app/DESIGN.md "What the page leads
  with"): on a stale record (no status, or a record older than the report) the report's "being built as of <month>"
  for a 1:1 matched or attached row leads the status box beside the agency's own status. Where the agency publishes no
  completion date the finish tile shows the report's target month, late once that month has passed (`reportTarget`);
  the home and list counts keep the record's own status. 35 pages on 04-Dec-2026 (29 MoRTH, 6 NHIDCL), all with a
  report target, 15 of them past it.
* **Railway and metro rows** (`sources/mospi_transit.py`, added 05-Dec-2026). The Ministry of Railways' rows and
  MoHUA's urban public transport rows (metro / RRTS) are kept beside the road ones (other MoHUA sectors and every
  other ministry are skipped), and linked 1:1, never guessed:
  * railway rows -> our rail projects (`rail_registry`): every place of the record's name (or an alias) in the row's
    name and at least half of the row's places in the record's (references such as "Umbrella work PB57/2019-20/NR",
    the zone's name, lengths and excluded sections taken out first), the same state, a compatible kind of work and
    length, the same zone when both give one, and the cost agreeing within 25 % where the record holds one (or our
    figure lying between the report's original and revised cost: projects are re-costed over the years). A record
    without a cost needs all of the row's places or the length within 10 %. A candidate is ruled out only by a stated
    disagreement; two left, the row is held. Signalling (TCAS, Kavach), workshops, factories, station redevelopment,
    test tracks and electrification-only works (CORE) are skipped: no rail project of ours is one.
  * metro rows -> the catalogue's project (phase) the name names (`metro_catalogue.match_projects` within the row's
    state), else the one line whose name or two ends it names (Kolkata's lines, which the railway ministry builds);
    the corporation must not be another city's and the cost must agree where we hold one. A phase of several lines
    keeps its figures at the phase (scope "project", as for PIB's phase figures), never on one line or a package.
  * no rail project or metro line is created from a row (the rail registry's projects come from Parliament's and
    PIB's lists, the metro lines from the catalogue): unmatched rows are held, with the reason
    (`tracker mospi status --held`).
* **Into the rail and metro pages.** Nothing is stored in the rail or metro tables: the rail snapshot reads the linked
  rows as observations routed to their project by id (`mospi_transit.rail_observations`, source `mospi_flash`,
  official), the metro snapshot as facts on the phase or line (`metro_facts`, source `mospi`, official). Both
  registries then apply their own rules, with the road pages' rules for a second-hand register (`app/DESIGN.md`):
  a newer "ongoing" listing (with a start month) leads over an older sanctioned or unpublished status and never
  undoes a completion; metro: the original date of completion (the promise) and the revised one are the target only
  where no other official source gives one, else they are listed beside it (metro target history); rail (06-Dec-2026):
  every project is late or not against one basis, the newest official statement of its completion date
  (`rail_registry.current_target`): the report's current date (revised, else original) is dated by the report's month,
  so where the report lists a work it is the target and an older Cabinet "completed in N years" promise stays beside
  it as an event ("by <date> (MoSPI's original date)"). A date the report prints that cannot be one (at or before
  the month work started, or before the approval; October 2026: Hathua - Bhatni start 01/2022, revised 03/2015) is
  never a target (`mospi_transit.current_doc`): the original date is used and the card carries a data-quality note. A
  revised date earlier than the original one is possible (a work brought forward) and is used. The audit's
  `rail_late_basis` check flags any page measured against an impossible or an older target. The original cost fills a missing sanctioned cost, a revised cost
  is the latest cost when not below the newest figure another official source gives (the report can raise the cost
  shown, never lower it); the approval month fills a missing sanction date; progress and (rail) expenditure are the
  newest. A metro line the catalogue shows only once sanctioned is not revealed by the report alone.
* **First run (05-Dec-2026, October 2026 edition, on a copy of the database):** railway rows 177 of 284 linked, 77 held,
  30 skipped; metro rows 31 of 35 linked (29 MoHUA phases and projects, 2 Kolkata lines), 2 held, 2 skipped (station
  precinct works). 177 rail pages and 48 metro line pages change. Rail: 145 projects get a target where none was
  published (40 of them past it, so the rail late count goes 12 -> 52), 131 an approval month, 10 move from
  sanctioned / not published to being built; metro: 11 lines get a target, 6 a published date in place of one worked
  out from "completed in N years", 5 move from approved to being built; no metro line becomes late. Held rows and
  the alternatives: `docs/research/new-sources-2026-12.md`.

## NH network map (approximate routes along the NH)

The Data Lake layer `nh_network_of_india_new` is NHAI's map of the national highway network: 7,452 segments, 641 NH
numbers, about 146,800 km of NH (MoRTH's total: 146,194 km), each with state, developing agency (NHAI / Road_Wing /
NHIDCL / Others) and lane status. `nh_network.py` reads it at most monthly (`tracker mospi nh-network`, daily step
`nh-network`) into `nh_network` (lines simplified to ~20 m; the layer repeats some features, kept once).

`corridors.approximate_routes` uses it before the straight-line fallback: for a route-less NHAI / MoRTH / NHIDCL work
with an NH number and two places in its name (`place_pairs`: the existing end-place rule, then "A - B section",
"Km x A to Km y B", "A to B"), both places found in GeoNames in the record's state(s) and within 8 km of that NH's
line, the line is the shortest way along the NH between the two points (line ends closer than 1 km are joined). It
must fit the published length (0.5-1.6 x; works shorter than 2 km, i.e. structures, are never drawn this way) or,
without a length, be at most 2.5 x the straight distance. Method `nh_network`, confidence 0.45 (0.35 when a place
name had several candidates), note "Approximate line along NH-x on NHAI's map of the NH network, A to B": dashed and
labelled approximate like every other approximate route; the network itself is not drawn. First run: 28 routes (of
463 route-less NH works; most work names give no two places).

## Traced lines for every project

Owner, 20 December 2026: "Yes trace all the lines". Every project should show its real route the way the metro lines
are traced station by station, and never a straight line between two ends. `route_traces.py`, `tracker traces run |
status | rejects | show`, daily step `traces` (after `enrich`, before the exports; ~2 minutes, ~1.3 GB, no network).
It reads the DB and the national OpenStreetMap context (`data/osm/national/context.json.gz`, picture_context.py;
made by hand from an India extract) and writes only the table `route_traces`: one row per project tried, the line
kept or the reason there is none. Without the context it changes nothing.

The owner's rules, in order:

1. **Project geometry we hold.** NHAI's alignment (Data Lake) stays as it is. A state expressway's packages
   (`Expressways`) are cut from the expressway's own mapped line (OpenStreetMap ways by its name,
   state_expressway_geo.py; one carriageway, the shortest way over its pieces between its farthest ends, loose ends
   within 1.5 km joined) at each package's chainage as the agency or its builder publishes it (`sx_facts`; never a
   figure from The Metro Rail Guy), gaps filled from the neighbours and the package's length, scaled to the drawn
   length; chainage 0 at the end nearest the expressway's published start place.
2. **The OpenStreetMap road with the NH / SH number** between the two places the record's name gives
   (`Highways`; `end_pairs`: "from km 0+800 (Kandulijan Gaon) to km 27+701 (Simen Chapori)", "A to B section",
   corridors.place_pairs, news_maps.stretch_sections; states, road words and OCR's "lmphal" mended). The places are
   looked up only along that road (cells of ~5 km around it): OpenStreetMap's towns, villages and stations by every
   name, then GeoNames' populated places with their alternate spellings, then a spelling of the name (`similar`:
   same first letter, 0.8 alike, a short name's last letter the same), inside the record's states (the Data Lake's
   state outlines). The way is news_trace.RoadNet's: a metre on the record's highway costs 1, off it more, and at
   least 60 % of it must run on the highway. Where OpenStreetMap does not tag the road with its number, NHAI's own NH
   network map (nh_network.py) gives the corridor and the line (basis `nh_network`).
3. **OpenStreetMap's railway** between the stations a rail project's name gives (`Rail`; rail_route.route_card: a
   new line only on railway OpenStreetMap maps as being built or planned, unless the record says it is
   commissioned). A name the stations' own spellings do not give is looked for as a spelling of a station's name in
   the project's states ("Godhara" is Godhra, "Kayankulam" Kayamkulam), then as a town or village with a station
   within 4 km.
4. **Waypoints from official documents** (a DPR, an ESIA, a gazette's villages, a press release), marked
   approximate: not automated; the metro lines mapped station by station (corridor_mapped.py) are this rule.
5. Else **no line**: a rail card keeps its end stations (`geometry_info.method` "ends") and its picture draws them
   alone; a highway card says the route is not published.

**Checks** (`check`), every new line, a failure stored with its reason (`tracker traces rejects`): its length within
20 % of the official length where one is held (without one, at most 1.8 x the straight distance between its ends);
each end within 6 km of the place named for it (a station: 3 km); no gap over 1 km between its pieces (stretches a
name gives apart excepted) and no step over 25 km; no part running back over itself (an out-and-back spike at an end
is cut away first, `despike`), and at most 3.2 x the straight distance even where the length agrees. A highway whose
named places lie farther apart than its length allows names a longer stretch than the work (a package of a section):
rejected by the length check, not traced.

**The exports.** Highway cards: `route_approx` with `traced: true`, its `note` saying what it follows and between
which places, drawn solid (app: `approx.traced`; national map `a: 0`) and credited to OpenStreetMap (and GeoNames
where a place came from it); a record traced without a kept line has no line, and a record never traced keeps an
NH-network line. Rail cards: `geometry` the traced line (`geometry_info.method` "osm_route", the stations along it),
used by the picture too (route_pictures.card_route). State expressway packages: `geometry` (`parent_cut`). A
straight line between two ends is no longer exported anywhere (corridor_routes' corridor_chainage, corridor_sequence
and endpoints_geonames, rail station lines, state expressways' place-to-place lines).

**What stays without a line, and why** (first run, see `tracker traces status`): highway records that name only a km
range (no place), or a stretch longer than the work (a package of a section), or places OpenStreetMap and GeoNames do
not have, or roads OpenStreetMap does not tag with the NH number on the stretch; structures (bridges, tunnels, spots
under 1.5 km) are places, not lines; rail projects whose new line OpenStreetMap does not map yet (it would follow
another railway), whose name gives one place (a bypass, a yard, a bridge), or whose published length counts something
else (track-km of a 3rd and 4th line); expressway packages with no published chainage or length (Ganga Expressway's
groups, Gorakhpur Link's packages); metro lines with no official station positions (Hyderabad Phase II, Jaipur
Phase 2, Nagpur Phase 2, Bhubaneswar, the Golden Line's Kalindi Kunj extension). Kanpur Metro Line 2, drawn station
by station from UPMRC's documents and held since 9 December under the drawings' 15 % check, is shown since
20 December under the owner's 20 % (-17.7 %).

## NHAI "Completed & PCC/PCOD Issue" list (opening evidence)

The MIS page (shared with `tracker awards`) links one completed-projects PDF a month (~1,740 rows, no completion
date: a row means the PCC / PCOD was issued by the list's "status as on" date). `sources/nhai_completed.py`, CLI
`tracker nhai-completed run [--months N] | relink | status`, daily step `completed` (latest list re-read weekly).
Rows are parsed with nhai_awards' helpers and linked with `award_link.Index`; O&M / TOT / amenity / maintenance /
building / consultancy rows and much smaller works are never the package's completion. One `completion` event per
package (date_kind `reported`, dated by the first list showing it; `absent_in` = the last list without it), 0.9 /
0.6. First run 25-Nov-2026 (6 lists, Jun–Nov 2026): 1,018 packages; 896 completed and 116 open in the Data Lake,
6 not shown as done there; 54 first listed in Jul–Nov 2026.

## The Metro Rail Guy (specialist tier)

`sources/tmrg_fetch.py` (archive via the site's REST API, raw store, `tmrg_posts`), `sources/tmrg.py` (facts,
`tmrg_facts`), `config/tmrg.toml` (tier, thresholds, extra mappings), CLI `tracker tmrg backfill | check | extract |
status [--held]`; daily step `tmrg-weekly` returns at once unless 7 days have passed. Privately owned site: only facts,
a quote of at most 15 words and the post link leave the tables; attributed "The Metro Rail Guy". Every fact is as of
its post's date and is history: status / progress never set current fields, and other facts only when newer than
the project's latest official update (`can_set_current`; stale chip-moving events capped at 0.7). Published to
enrich_events / enrich_costs (extractor `tmrg`) for metro lines, RRTS, HSR and road corridors. Backfill 25-Nov-2026:
3,569 posts (Jul-2015 → 01-Nov-2026), 268 pages, 3,691 facts, 1,596 on 91 of our projects.

## Daily schedule (the maintainer's machine)

`scripts/daily.sh` runs `tracker tenders crawl` in the background beside the main crawl (every other GePNIC portal;
own log `data/logs/tenders-YYYY-MM-DD.log`; waited for before linking), then `tracker tenders link` after
`tracker link`. It runs `tracker crawl` (CPPP with auto corrigenda, the NHAI Data Lake snapshot and the other
sources), `tracker link` (rule-based; the LLM step is never run by the job: `LLM_ENABLED` and the key are unset),
`tracker tenders titles` (readable titles for new tender titles only, <= 40 `claude -p` runs),
`tracker metro daily` (metro / RRTS crawl with rules only, then the registry snapshot), `tracker metro tenders-crawl`
(metro corporations' own tender pages), `tracker awards daily` (NHAI's MIS award lists, re-read at most weekly, and
new contractor filings; before `tracker enrich daily`), `tracker mospi run` (MoSPI's Flash Report, list weekly; right
after `tracker link`, before the metro and rail snapshots that read its railway and metro rows, so a new edition reaches
those pages the same day) and `tracker mospi nh-network` (the NH network map, monthly; before `tracker enrich daily`),
`tracker traces run` (traced lines, after `tracker enrich daily` and the rail and sx snapshots, before the exports),
`tracker export` and
`tracker citizen-export`, under a lock (`data/daily.lock`), logging to
`data/logs/daily-YYYY-MM-DD.log` (kept 60 days). A failed step does not stop the later ones. Installed as a systemd
user timer (no sudo). The unit assumes the checkout is at `~/infra-tracker`; the `sed` writes your own path into it.
Then it publishes the export (`scripts/publish-data.sh`, release `data-latest`), starts the GitHub deploy and waits
for it (when GitHub cannot deploy, the live site stays as it is), and runs IndexNow after a deploy
(`docs/deploy.md`); at the start it fast-forwards `master` to `origin/master`.
Its publish, deploy and `reports pull` steps need the operator's GitHub and Cloudflare logins, so elsewhere they fail;
contributors do not need to run this job.

```bash
sed "s#%h/infra-tracker#$PWD#g" scripts/systemd/infra-tracker-daily.service > ~/.config/systemd/user/infra-tracker-daily.service
cp scripts/systemd/infra-tracker-daily.timer ~/.config/systemd/user/
systemctl --user daemon-reload && systemctl --user enable --now infra-tracker-daily.timer
systemctl --user list-timers infra-tracker-daily.timer      # next run: daily 06:30 IST (+ up to 5 min), Persistent=true
systemctl --user start infra-tracker-daily.service          # run now
journalctl --user -u infra-tracker-daily.service            # step results; details in data/logs/
loginctl show-user "$USER" -p Linger                        # Linger=yes: runs even when not logged in
```

## Data model (SQLite at `data/tracker.db`; SQLAlchemy Core, Postgres-portable)

- `fetches` — every HTTP response: url, fetched_at, status, sha256, path in the raw store.
- `projects` — seed config (aliases, NH no., chainage ranges, state, agency).
- `tenders`, `tender_versions` (snapshot + fingerprint per change), `corrigenda` (full corrigendum chain).
- `documents` — PIB releases, Parliament answers (PDF text), news items, NHAI list rows.
- `links` — (project, item) → score, reasons, status `accepted|review|rejected`, `linked_by rule|llm|manual`.
- `events` — project_id, stage, event_type, event_date, date_kind `planned|actual|reported`, title,
  source_url, evidence snippet, confidence, linked_by, extractor `rule|diff|corrigendum|llm`.
- `costs` — every cost figure: project_id, item_type/item_id, cost_kind, amount_inr (whole rupees), basis,
  as_of_date, incl_gst, scope_km, scope_note, raw_text, source, source_url, evidence, confidence, extractor
  (`rule|llm|derived`), linked_by, data (JSON: EMD ratio used, calibration n, LLM basis claim, `copies` of the
  same figure in other copies of a release, `contract_kind`/`related_contract` for consultancy tenders, …).
- `registry_snapshots` (one row per layer fetch: date, hash, features, dropped field names, ingest stats),
  `registry_projects` (normalised NHAI / MoRTH / NHIDCL projects + display geometry), `registry_project_versions`
  (field-level history). Adding tables to an existing SQLite file backs it up first (`<db>.bak-premigrate-<ts>`).
- `portal_status` (one row per GePNIC portal: status open | partial | blocked | robots | unreachable | maintenance |
  unsupported, reason, orgs total / selected, tenders, last run's counts, last_ok_at = the last run that read a list),
  `portal_orgs` (every org seen per portal, with its tender count, decision, rule, reason, rows listed / kept),
  `tender_meta` (per tender: portal, sector, kind, mode, state + basis, district + basis, rules version),
  `tender_project_links` (tender -> citizen project id, per linker, score, reasons, accepted | review).
- `route_traces` — one row per project tried by `tracker traces run`: kept or not, basis (osm_road | nh_network |
  osm_rail | project), what it follows, the line (GeoJSON), km against the official km, the named ends found, the
  stage and reason when there is no line, the checks' measures, the context it was traced on.
- `corridor_corridors`, `corridor_members`, `corridor_routes` (corridors, their packages, approximate routes) and
  `enrich_doc_links`, `enrich_events`, `enrich_costs` (the `events` / `costs` model per project or corridor, many to
  many: the link step re-assigns the shared `events` / `costs` to one tracker project per item), `enrich_news_plan`,
  `enrich_runs` (query counts, documents, events, LLM calls / tokens / $ per run). See "Corridors and enrichment".
- `tender_title_rewrites` — the LLM's readable English and Hindi title per official title (hash) and prompt version
  (`tender_titles.py`; checked at export time, never shown unchecked).
- `llm_cache`, `runs` (per-source counts and short reason of each crawl in `stats`), `source_status` (last
  run). `pipeline.source_overview()` / `tracker sources` add the cumulative state: records held from each
  source and its last successful fetch, so a run that found nothing new does not read as "0 fetched".
- Dates are ISO strings; month-only values (`YYYY-MM`) are first-class: `dates.to_date()` returns a
  `PreciseDate` (a `date` with `.precision` = `month|day|datetime`) so they sort and subtract like dates while
  keeping their precision (`.iso()`, `fmt()` print `2027-03` / `Mar 2027`).

Set `TRACKER_DB_URL=postgresql+psycopg://…` to use Postgres (needs a driver installed; untested).

## Linking

`linking.score_text()` adds up: distinctive alias (Jagtial/Jagityal/Jagitial), the other endpoint
(Karimnagar), both together, NH-563, the 58.866 km length or a chainage range overlapping the project,
state, NHAI/MoRTH, the `TGDIV/` ref prefix, road/infrastructure context. It subtracts for sibling-section
endpoints (Warangal, Mancherial, …) without Jagtial, caps items with no infrastructure context, and caps
accident/crime headlines at the review band. ≥0.60 accepted, 0.30–0.60 review, lower = rejected but kept.
Sentence-level extraction additionally requires *this* project (Jagtial + Karimnagar/NH-563, or 58.866),
so "Jagtial to Rayapatnam" or "Karimnagar–Warangal" sentences don't produce events.

## Costs

Every figure is kept (never overwritten), in whole rupees. The same figure from duplicate copies of one release
(e.g. a PIB release published under two ministries, or a news reprint of it: same project, kind, basis, amount,
date and scope) is stored once: the better copy (higher confidence, then PIB over news) is kept and the others
are listed in its `data.copies`. This is checked when a figure is written and again by the link step
(`costs.dedupe_costs`, also `tracker dedupe-costs`). Each figure has:
- `cost_kind`: dpr_estimate | sanctioned | tender_estimate | emd_derived_estimate | awarded_bid | revised |
  anticipated | final | land_compensation | balance_work | unspecified (when the text doesn't say).
- `basis`: total_project_cost (total capital cost, incl. land) | civil_cost | epc_contract | bid_project_cost |
  land | unknown. Rule extraction sets a basis only when the words say so ("Total Capital Cost", "civil
  cost", …); LLM-claimed bases are downgraded to `unknown` unless the quoted text supports them.
- scope: per-project vs combined figures (e.g. one Cabinet total for several sections) with `scope_km`.

Amounts are normalised to rupees from "₹2,345.67 crore", "Rs 23.4 cr", "500 lakh", "₹1.2 lakh crore",
"करोड़/लाख", plain Indian-grouped rupees. Sources: PIB per-section appendix tables and sentences, Parliament
answer windows, news sentences, CPPP Tender Value, EMD-derived estimates, balance-work tenders.

**EMD-derived estimates** use no fixed percentage: the EMD / Tender-Value ratio is calibrated from tenders in
the DB that publish both, per (organisation, contract mode). From the 434 NHAI tenders on 2026-11-07:
BOT/TOT 1.00 % (n=11), HAM 1.00 % (n=21), EPC 1.00 % (n=62), Item Rate 2.00 % (n=37), O&M/fee 2.00 % (n=60);
consultancy tenders form their own group (2.00 %, n=3) and are never used to calibrate works.
The ratio used and the sample size are stored on each estimate (confidence 0.3); no calibration → no estimate.

**Consultancy contracts** (IE / AE / DPR / supervision, classified in `tender_class.py`): their tender value is the
consultancy contract's own price. It is stored with `data.related_contract = true` and `cost_summary` lists it under
`related_contracts`, never as the project's cost. Their contract mode is `consultancy`, with the underlying
project's mode alongside (e.g. "Consultancy · project BOT"), so they are not calibrated or counted as BOT works.

**Derived metrics** (`timeline.build_timeline(...)["cost_summary"]`, shown in the report and `tracker timeline`):
sanctioned figure, latest known figure, latest vs sanctioned (₹, %), award vs tender estimate, approval
lineage over time, cost per km, and an *indicative* tender-value vs (capital cost − land) comparison for
NHAI BOT/HAM. A difference is called an overrun only when both figures share a known basis and scope;
otherwise the output says the bases differ.

**Overrun signals**: tenders whose title says "balance work" / "risk and cost", and re-tenders (tender-id
suffix > 1), are listed (dataset-wide and per linked project).

## Model calls: headless Claude Code, never a paid API

The owner's rule (06-Dec-2026): language-model work is done by Claude Code, never by paid model API calls, until the
owner asks for the API. One setting, `TRACKER_LLM_BACKEND` (`claude_cli.py`), chooses the backend of every model
call: `llm.LLM` (the awards' filings, `tracker enrich`, `tracker link --llm`, the rail and metro passes) and the
readable tender titles (`tender_titles.py`).

- Unset (the default) or `claude-cli`: each request is one headless Claude Code run, `claude -p --safe-mode --tools ""
  --no-session-persistence --output-format json --effort low --max-turns 3 --system-prompt <the step's prompt>
  --json-schema <the step's schema> --model <alias>`, the request on stdin, in an empty temporary directory, 300 s at
  most. The API-key and cloud-provider variables are removed from its environment and it runs only when `claude auth
  status` shows a Claude subscription login, so it can never become a paid call. A usage limit or a login problem
  stops the asking for the rest of the step; nothing fails the daily run (what is not asked is asked on a later day).
- `api`: the paid Anthropic API with the key below (dollar budgets: `--llm-budget`). Set it only when the owner
  has asked for the API.

Models: each step keeps its model through Claude Code's alias (`--model`): Haiku (`haiku`) for tender titles written
in English and for news triage, Sonnet (`sonnet`) for tender titles written in Hindi and for the extraction of events,
costs, awards and link decisions. Prompts, schemas, the quote / date / figure checks and the caches are the same on
both backends: an answer is cached in `llm_cache` (or `tender_title_rewrites`) under the same key whichever backend
gave it (`model` says which: `claude-code/<alias>` for Claude Code), so an earlier API answer is reused, never asked
again.

Budgets are call caps: daily `tracker tenders titles --llm-calls 40` (20 titles a run), `tracker awards daily
--llm-calls 20`, `tracker enrich daily --llm-calls 100`; in each step at most 3 runs at a time and none started after
20 minutes, so the three add at most about an hour to the daily run (usually a few minutes: most answers are cached).

## LLM step (opt-in)

Off by default. `tracker link --llm` (or `LLM_ENABLED=1`) enables it (through the backend above):

- `claude-haiku-5-5`: yes/no relevance triage of review-band **news** items.
- `claude-sonnet-5-5`: link decisions for other review-band items, and event + cost extraction from
  accepted PIB / Parliament / news documents (exact-quote evidence; quotes not found in the source are
  flagged and down-weighted ×0.5; costs come back as amount + unit + kind + basis + as_of + scope + quote
  and are normalised to rupees in code).
- API path: structured JSON output (`output_config.format` json_schema), `effort: low` (Sonnet 5.5 rejects
  `thinking: disabled`; low effort is the documented way to keep thinking short), generous `max_tokens`,
  `stop_reason` checked, one retry with a doubled budget on `max_tokens`. Sonnet calls use the server-side
  refusal fallback (`fallbacks: "default"`, beta `server-side-fallback-2026-07-01`); set `LLM_FALLBACKS=0`
  to turn it off. Haiku has no server-side fallback.
- Results cached in `llm_cache` by a hash of (prompt version, purpose, model, input) — re-runs don't re-bill.
- Hard cap: `--max-calls` (default 200) per run. A token/cost tally is printed at the end of the run.
- Key (paid API only, `TRACKER_LLM_BACKEND=api`): `ANTHROPIC_API_KEY` from the environment, else
  `~/.config/infra-tracker/anthropic.env` (`ANTHROPIC_API_KEY=…`, mode 0600). Never printed or logged. With no key (or,
  on the default backend, no Claude Code subscription login) the step prints one line and
  continues rule-based. Models are configurable via `LLM_EXTRACT_MODEL` / `LLM_TRIAGE_MODEL`.

Live run on 2026-11-07 (seed project): 26 API calls — Sonnet 5.5: 20 calls, 72,431 in / 5,409 out tokens;
Haiku 5.5: 6 calls, 5,228 in / 572 out — est. **$0.20**. A re-run is served from `llm_cache` (0 calls).

## Layout

```
config/projects.toml          seed project(s)
src/infra_tracker/
  cli.py pipeline.py          Typer CLI, crawl orchestration, link step
  http.py                     polite client + raw store
  db.py                       schema + upsert helpers
  linking.py extract.py       rule-based scoring and stage/date extraction
  money.py costs.py           amount normalisation, cost extraction, EMD calibration, cost metrics
  llm.py                      the model calls (cached, capped; Claude Code by default, the paid API on request)
  claude_cli.py               headless Claude Code (`claude -p`) runs and the backend setting (TRACKER_LLM_BACKEND)
  tender_class.py             tender kind and contract mode (consultancy vs the works it serves); sector, simple kind
  tender_geo.py               tender state (portal / pincode / text) and district (GeoNames + NHAI district names)
  tender_link.py              tenders -> registry projects (NHAI / MoRTH / NHIDCL linker + generic hook)
  tender_titles.py            readable tender titles: LLM rewrite (cached per title), the check, the rule-based cleanup
  tender_title_words.py       their word lists (+ tender_words.txt, tender_words_hi.txt)
  tender_export.py tender_cli.py   citizen tender files (tenders/), `tracker tenders ...`
  sources/gepnic.py           GePNIC multi-portal crawler (config/portals.toml); sources/cppp.py: its pure helpers
  sources/rail_*.py           rail registry (config/rail.toml): pib, sansad, official, registry, geo, plain, export,
                              tenders, run, cli (`tracker rail ...`); see "Rail registry"
  sources/metro_*.py          metro / RRTS registry (config/metro.toml): catalogue, store, pib, sansad, web (corp, news,
                              wiki), osm, extract + tables (rules, optional LLM), registry, export, tenders, run, cli
                              (`tracker metro ...`); see "Metro and RRTS registry"
  timeline.py report.py       timeline assembly, static HTML
  sources/                    one module per source (cppp, pib, sansad, news, nhai, nhai_datalake, probes: egazette/mospi/bse/cag)
  registry.py                 NHAI Data Lake normalisation, snapshot diff -> versions + events, registry linking
  plain.py strings/en.json    plain-language status / late / data-quality / what-where-who-cost-when (keyed strings)
  geo.py                      pure-Python simplification, midpoint, bbox, point-in-polygon
  citizen_export.py           DB -> app/public/data (contract v2) + PMTiles
  corridors.py enrich_*.py    corridors, approximate routes, enrichment crawls / matching / extraction / export (2.6)
  route_traces.py traces_cli.py  traced lines for every project (NH road, railway, expressway package; checks; 2.46)
  places.py                   GeoNames originals (fetched once) -> geo/places.geojson for map labels
  export.py                   DB -> JSON for the analyst web UI (web/)
scripts/daily.sh, scripts/systemd/   daily job + its systemd user units
tests/ + tests/fixtures/      trimmed real HTML/JSON/XML/PDF-text samples
data/                         raw store + SQLite (git-ignored)
reports/                      generated HTML
```

## What's next

- **Awards**: AOC is captcha-gated on CPPP. Options: NHAI's own award announcements / monthly progress
  PDFs, PIB "work awarded" releases, Parliament answers, or a human-in-the-loop step that saves AOC pages.
- **Earlier tender attempts**: the CPPP archive is gated. Other records point to earlier rounds: a Lok Sabha
  answer (Aug 2024) puts the stretch "at bidding stage", and Nov 2025 news says tenders would be finalised
  in Dec 2025, yet the only live civil-works tender was published on 09 Jul 2026 (after the Jun 2026 Cabinet
  approval switched the stretch to BOT (Toll)). Track tender-ID suffixes (`_1` → `_2` = retender) across
  crawls from now on; the archive would confirm the earlier NITs.
- **eGazette** land notifications (3A/3D): fix the TLS chain with a pinned intermediate bundle, map the
  postback search, and check for a captcha.
- Registry: MoRTH / NHIDCL stage codes (`stage_of_p`, `detailed_s`, `constructi`, `stage_id`) have no published
  labels, so their plain status is "not published"; find the PMIS code book. Their records were last updated 2016–18.
  897 NHAI projects have no route in `upc_based_allignment_of_nhai_projects` (98 routes there have no project row):
  807 are drawn from `adv_upc_wise_alignments_layers` (`registry.fill_geometry`, 02-Dec-2026), 90 are held because the
  alignment there does not fit the record (length under 2/3 or over 3/2 of the record's, or in none of its states).
  The NHIDCL monthly status PDF (docs/research) would add status, dates and progress for NHIDCL.
- Link more tracker projects to registry rows (add `registry_ids`), and consider auto-suggesting links by NH number,
  state and length.
- Fetch corrigendum PDFs? Downloads are captcha-gated; corrigendum metadata is enough for dates.
- More seed projects: add `[[project]]` blocks (aliases, `primary_patterns`/`secondary_patterns`,
  chainages, conflict terms, queries). With several projects, an item accepted by two projects is
  currently attached to one (events/costs carry a `project_hint`, but the link step needs a many-to-many pass).
- Costs: CAG report discovery + PDF tables; MoSPI flash reports once a reachable endpoint is found; award
  figures (LoA) from NHAI/PIB/news once the BOT tender is decided (BOT bids are on grant/premium, not price).
- GDELT backoff/quota handling; more news backends (publisher RSS feeds).
