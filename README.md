<div align="center">

<img src="app/public/icon.svg" width="44" alt="">

# Kaam Chalu Hai

**Everyone in India has seen the roadside sign: _Kaam chalu hai_, work in progress.<br>
This project asks the two questions the sign never answers: since when, and until when?**

[![CI](https://github.com/araval-tech/infra-tracker/actions/workflows/ci.yml/badge.svg)](https://github.com/araval-tech/infra-tracker/actions/workflows/ci.yml)
[![MIT license](https://img.shields.io/badge/license-MIT-3b82f6)](LICENSE)
[![7 languages](https://img.shields.io/badge/languages-7-e8590c)](https://kaamchaluhai.in/hi/)
[![Live site](https://img.shields.io/badge/live-kaamchaluhai.in-f2b705)](https://kaamchaluhai.in)
[![Data updated daily](https://img.shields.io/badge/data-updated%20daily-2f9e44)](https://kaamchaluhai.in/changes/)

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/readme/hero-night.webp">
  <source media="(prefers-color-scheme: light)" srcset="docs/readme/hero-field-atlas.webp">
  <img src="docs/readme/hero-field-atlas.webp" alt="The kaamchaluhai.in home page: a map of India with every highway project being built drawn in, late ones in red, beside the headline that 217 of 339 NHAI highway projects under construction are past their deadline." width="100%">
</picture>

<sub>The <a href="https://kaamchaluhai.in">live home page</a> in <b>Night</b> or <b>Field Atlas</b>, whichever matches your GitHub theme.</sub>

</div>

**[kaamchaluhai.in](https://kaamchaluhai.in)** is a free map of India's highway, expressway, metro and rail projects and
the tenders behind them: what is being built, what is late, what it costs, in plain words and in seven languages. Every
fact links to the official record it came from. Run by Araval Technologies as a free public service; no account, no paywall,
works on low-end phones.

## The numbers right now

As of **01-Dec-2026**, from the live site. The data is rebuilt every morning, so these will have moved on.

<table>
<tr>
<td width="50%" valign="top">
<h3>217 of 339</h3>
NHAI highway projects under construction are past their scheduled completion date. Half of them by more than
1 year and 5 months.<br>
<sub>Source: <a href="https://kaamchaluhai.in/">home page</a></sub>
</td>
<td width="50%" valign="top">
<h3>17 of 65</h3>
metro and Namo Bharat lines being built or partly open are past their latest official target. Half of them by more
than 8 months.<br>
<sub>Source: <a href="https://kaamchaluhai.in/metro/">metro</a></sub>
</td>
</tr>
<tr>
<td width="50%" valign="top">
<h3>70 of 989</h3>
rail projects have an official target date at all. 494 are being built, most of them with no target date on
record.<br>
<sub>Source: <a href="https://kaamchaluhai.in/rail/">rail</a></sub>
</td>
<td width="50%" valign="top">
<h3>8,307</h3>
live transport tenders on central and state portals, read daily. 4,252 tenders on the site have had their deadline
pushed back.<br>
<sub>Source: <a href="https://kaamchaluhai.in/tenders/">tenders</a></sub>
</td>
</tr>
</table>

## Watch the deadlines pass

Press play on the home map and the years run from 1995 to today: each NHAI project appears on the day its work started
and turns red the day its scheduled date passes while it is still being built.

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/readme/replay-night.webp">
    <source media="(prefers-color-scheme: light)" srcset="docs/readme/replay-field-atlas.webp">
    <img src="docs/readme/replay-field-atlas.webp" alt="The time machine replaying 1995 to December 2026: highway routes appear in blue as work starts, then turn red as they pass their scheduled dates." width="840">
  </picture>
</p>

## What you can do on the site

- **Is my road on time?** Search a town, district, MP seat or NH number on the [home map](https://kaamchaluhai.in/),
  or open a state: [Kerala](https://kaamchaluhai.in/state/kerala/), [Bihar](https://kaamchaluhai.in/state/bihar/),
  [all states](https://kaamchaluhai.in/state/). No location permission needed.
- **Follow a whole corridor**, package by package: the
  [Delhi–Mumbai Expressway](https://kaamchaluhai.in/c/delhi-mumbai-expressway/) on one page, with its length, cost and
  which packages are done, open or late.
- **Metro, city by city**: [Mumbai](https://kaamchaluhai.in/metro/mumbai/),
  [Bengaluru](https://kaamchaluhai.in/metro/bengaluru/), [every city](https://kaamchaluhai.in/metro/): lines, km
  running, and how far past its official target each late line is.
- **Rail and the bullet train**: the [Mumbai–Ahmedabad high-speed rail](https://kaamchaluhai.in/r/hsr-nhsrcl-mumbai-ahmedabad-hsr/)
  milestone by milestone, and [rail projects by state](https://kaamchaluhai.in/rail/).
- **Tenders before they become roads**: [live transport tenders](https://kaamchaluhai.in/tenders/) from CPPP and the
  state portals. Sort by "Pushed back most".
- **Who builds it**: [builders](https://kaamchaluhai.in/builders/) and their contracts year by year, and the
  [agencies](https://kaamchaluhai.in/agencies/) that award them.
- **What changed**: [recent changes](https://kaamchaluhai.in/changes/), also as an
  [RSS feed](https://kaamchaluhai.in/data/feeds/all.xml).
- **In your language**: [हिन्दी](https://kaamchaluhai.in/hi/) · [বাংলা](https://kaamchaluhai.in/bn/) ·
  [मराठी](https://kaamchaluhai.in/mr/) · [తెలుగు](https://kaamchaluhai.in/te/) · [தமிழ்](https://kaamchaluhai.in/ta/) ·
  [ગુજરાતી](https://kaamchaluhai.in/gu/)

<p align="center">
  <img src="docs/readme/phone-night.webp" alt="The home page on a phone in the Night theme" width="230">
  &nbsp;&nbsp;
  <img src="docs/readme/phone-field-atlas.webp" alt="The home page on a phone in the Field Atlas theme" width="230">
  <br>
  <sub>Phone first: the same page at 390 px, in Night and Field Atlas.</sub>
</p>

## How it works

```mermaid
flowchart LR
  subgraph backend["Python backend · daily run"]
    direction TB
    src["Official sources<br/>NHAI Data Lake · CPPP and state portals<br/>PIB · Lok Sabha · metro corporations"]
    crawl["tracker crawl<br/>robots.txt · 1.5 s per host · no captchas"]
    db[("SQLite + raw store<br/>every response by sha256")]
    export["tracker citizen-export<br/>JSON · GeoJSON · PMTiles"]
    src --> crawl --> db --> export
  end
  subgraph web["Static site"]
    direction TB
    site["Next.js 16 static export<br/>MapLibre GL · 7 languages"]
    cf["Cloudflare Pages + R2<br/>kaamchaluhai.in"]
    site --> cf
  end
  backend -->|"data bundle · GitHub Actions"| web
```

A daily job crawls the sources, links tenders and documents to projects and publishes the citizen data; GitHub Actions
builds the site from `master` with it and deploys it, after every merge and each morning. A few choices shape
everything else:

- **Static and free-tier.** No server at request time and no third-party tile service: a static export on Cloudflare
  Pages, per-project files in R2, self-hosted PMTiles.
- **Animate, then idle.** All script motion runs through one frame loop that stops when nothing moves; once the intro
  ends, the main thread is idle.
- **Device tiers.** Low-end phones get a flat map and CSS-only motion, mid-range devices a 2D map whose routes draw
  themselves, capable ones the globe and terrain. The budget: search usable in under 3 s on a throttled phone.
- **Evidence rule.** Every fact links to its public record and quoted words. Gaps stay gaps ("not published"), and a
  cost difference is only called an overrun when both figures share a basis.

<p align="center">
  <img src="docs/readme/theme-switch.webp" alt="Switching from Night to Field Atlas and back: the new theme spreads in a circle from the switch." width="760">
  <br>
  <sub>Two themes, both checked for WCAG AA contrast; the switch reveals the new one in a circle.</sub>
</p>

Every command, source, registry, table and the hosting setup: **[docs/architecture.md](docs/architecture.md)**.

## Quick start

You need [uv](https://docs.astral.sh/uv/) and Node.js 24 (`.nvmrc`).

```bash
git clone https://github.com/araval-tech/infra-tracker.git && cd infra-tracker
uv sync && uv run pytest -q                              # backend: Python 3.13, offline tests
uv run tracker --help                                    # the crawler / exporter CLI
cd app && nvm use && npm ci
NEXT_PUBLIC_LOCALES=en,hi,bn,mr,te,ta,gu npm run dev     # http://127.0.0.1:3000
```

Without the backend's export the site runs on the sample data in `app/fixtures/` (the NHAI list of 07-Nov-2026), which
is enough for most UI work. Please don't run full crawls in a loop: the sources are public services.
[CONTRIBUTING.md](CONTRIBUTING.md) has the rest of the setup and the checks CI runs.

## Contribute

Corrections, translations, sources and code are all welcome. Start with [CONTRIBUTING.md](CONTRIBUTING.md): it has the
project rules that every change follows.

- **Spotted a wrong fact?** Open a
  [Data correction](https://github.com/araval-tech/infra-tracker/issues/new?template=data-correction.yml) with a link to
  the official source that shows it. No GitHub account? Every project page has a "Tell us" form.
- **Read Hindi, Bengali, Marathi, Telugu, Tamil or Gujarati?** No native speaker has reviewed any of the six Indic
  translations yet, down to the names of the two themes (रात and एटलस in Hindi). Begin with the strings the
  translators were least sure of in [docs/i18n/notes.md](docs/i18n/notes.md) and the terms in
  [docs/i18n/glossary.md](docs/i18n/glossary.md).
- **Know a state e-procurement portal we don't read yet?** A portal running NIC's GePNIC is one entry in
  [config/portals.toml](config/portals.toml); others need a reader of their own. Say what its robots.txt and terms
  allow in a [Feature idea](https://github.com/araval-tech/infra-tracker/issues/new?template=feature.yml).
- **Map and UI polish.** Both themes, 390 px phones, keyboard, reduced motion: [app/DESIGN.md](app/DESIGN.md) and
  [docs/redesign/](docs/redesign/) set the rules. Found something off? File a
  [Bug report](https://github.com/araval-tech/infra-tracker/issues/new?template=bug.yml).

Security problems go to [SECURITY.md](SECURITY.md), never to a public issue. Conduct:
[CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md).

## Data and credits

| Data | Source and licence |
|---|---|
| India's international boundary and coastline | Survey of India, *Outline of India*, used under its notice (individual, internal, educational, research and website use; no commercial use). No other source draws the border or the coast. |
| Basemap | Built from that outline and the internal state edges of the NHAI Data Lake's state layer, clipped 2 km inside it. No OpenStreetMap data. |
| Highway projects and routes | [NHAI Data Lake](https://datalakeg.nhai.gov.in/nhai/MISC/DataLakeGISDashboard) (NHAI, MoRTH, NHIDCL). Approximate lines are drawn dashed and labelled; a project with no published route is not drawn. |
| Tenders and corrigenda | [CPPP](https://etenders.gov.in) and state / UT e-procurement portals |
| Sanctions, costs, dates, openings | [PIB](https://pib.gov.in), Parliament answers ([Lok Sabha](https://sansad.in/ls), Rajya Sabha), NHAI and NHIDCL lists, metro corporations, state agencies |
| Rail, metro / RRTS, state expressway, state highway and city road lines and stations | © OpenStreetMap contributors, [ODbL 1.0](https://opendatacommons.org/licenses/odbl/1-0/); the derived layers are ODbL too ([copyright](https://www.openstreetmap.org/copyright)) |
| City and town names and positions | [GeoNames](https://www.geonames.org/), [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) |
| Relief, on capable devices only | AWS Terrain Tiles (SRTM, GMTED2010, ETOPO1), public domain |

Government records are public documents; the site quotes and links them. The full list of sources, and which ones are
blocked or skipped and why: [docs/architecture.md](docs/architecture.md#where-the-data-comes-from). Map notes:
[app/MAP_NOTES.md](app/MAP_NOTES.md). Fonts and libraries:
[app/THIRD_PARTY_NOTICES.md](app/THIRD_PARTY_NOTICES.md).

## Licence

Code: [MIT](LICENSE), © 2026 Araval Technologies. Data and map: credited above. Contact: contact@araval.in.
