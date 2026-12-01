# Product

<!-- impeccable:product-schema 1 -->

> Written from the coordinator's brief (2026-11-07). No interview was possible in this session, so facts
> marked *(inferred)* come from the brief and the repository, not from the user.

## Platform

web

## Stack

Single self-contained static HTML file (`web/dist/tracker.html`), vanilla JS, inline SVG charts, data
embedded as `<script type="application/json" id="data">`. Rendered by `src/infra_tracker/export.py` from
`web/template.html`. No build step, no npm dependencies. Published as a hosted page. (User decision,
relayed by the coordinator.)

## Users

Analysts and market-intelligence readers following Indian metro and highway projects: people who want to
know where a project really stands, and which tenders keep slipping, without reading CPPP, PIB, Parliament
answers and news one by one. *(inferred: exact roles not stated)*

## Product Purpose

infra-tracker scrapes government sources (CPPP/etenders.gov.in NHAI tenders and corrigenda, PIB press
releases, Lok Sabha / Rajya Sabha Q&A, news, nhai.gov.in), links records to tracked projects, and builds a
lifecycle timeline from concept/DPR to completion with planned vs actual dates. Success: a reader sees the
current stage, the planned vs latest-known dates, and the slippage signals (bid-date extensions,
retenders) in seconds, and can follow every claim back to its source.

## Positioning

Every date on screen is traceable to a public record (source URL, evidence snippet, confidence, extractor).
Gaps are shown as gaps. Bid-deadline extensions from corrigenda are the leading signal of slippage.

## Operating Context

Seed project: Jagtial–Karimnagar 4-laning, NH-563, Telangana (58.866 km, BOT/DBFOT, NHAI). Tenders
`2025_NHAI_255546_1` (IE services, published 14-Nov-2025, still closing 03-Dec-2026 after 12 date
corrigenda) and `2026_NHAI_283507_1` (civil works). The wider crawl covers every live NHAI tender on CPPP.
Source portals show dates as DD-MMM-YYYY; money is read in ₹ crore / lakh.

## Capabilities and Constraints

- Read-only presentation of the JSON contract in `web/DATA_CONTRACT.md`; the review queue is read-only.
- CPPP deep links are session-bound; tender events link to the portal entry page, not the tender.
- CPPP awards/AOC, archive and search are captcha-gated: awards are not visible from CPPP.
- Backend is mid-build: documents, links and source status may be empty; the UI must make missing data
  look intentional ("not yet published", "no public record found").

## Evidence on Hand

Live SQLite at `data/tracker.db` (tenders, tender_versions, corrigenda, events). No customers,
testimonials or benchmarks exist and none may be invented.

## Product Principles

1. Traceable or absent: no date without a source; no filler where a record is missing.
2. Slippage first: extensions and moved deadlines are the headline, not a footnote.
3. Dense and calm: an analyst's tool, read daily, not a marketing page.
4. Honest gaps: unknown stages are shown as unknown, never smoothed over.

## Accessibility & Inclusion

WCAG AA contrast in light and dark; works at 390px; identity never by colour alone. *(inferred)*
