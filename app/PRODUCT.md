# Product

<!-- impeccable:product-schema 1 -->

> Written from the coordinator's brief (2026-11-07). No question tool was available to this build agent, so
> facts marked *(inferred)* come from the brief and the repository, not from the user.

## Platform

web

## Stack

Next.js 16 (App Router, `output: 'export'`), React 19, TypeScript, MapLibre GL 6, Motion 14, PMTiles 4.
Static site for Cloudflare Pages later; no server runtime, no analytics, no external tile service. (User decision.)

## Users

Indian citizens on phones, often on mobile data, who want to know about a road or metro project near them: a
voter checking their MP seat, a commuter on a stretch that has been "under construction" for years, a local
reporter. Not analysts; the analyst view lives in `web/` and as a collapsed "Details" section here. *(inferred)*

## Product Purpose

A free public tracker of Indian highway and metro projects: where each one is, what stage it is at, whether it
is late, and what it costs, said in plain language with a source behind every fact. Success: someone types their
constituency, district or NH number and within seconds sees the projects there, which are late and by how much.

## Positioning

Every fact is traceable to a public government record (NHAI, CPPP, PIB, Parliament), gaps are shown as gaps, and
an overrun is only claimed when the backend says the cost figures are on the same basis.

## Operating Context

Data comes from the infra-tracker backend (`app/public/data/`, contract in `app/public/data/DATA_CONTRACT.md`).
NHAI publishes ~1,800 project records (stage, mode, cost, scheduled completion, progress, constituencies,
districts). The seed project Jagtial–Karimnagar NH-563 (UPC N/05032/01001/TS) has the richest record: tenders,
12 bid-deadline extensions, Cabinet approval, cost figures. Indian readers expect ₹ crore/lakh and DD-MMM-YYYY.

## Capabilities and Constraints

- Read-only. No accounts, no comments, no analytics yet.
- Maps must follow the Survey of India outline for any international boundary; no third-party basemap borders.
- English only now; Telugu and Hindi later, so every string is in a locale file.
- Phone-first performance budget; works without the map (lists are first-class).

## Evidence on Hand

NHAI project attributes pulled 2026-11-07 (1,809 rows), the seed project's export (contract v1.2), NHAI
constituency centroid points. No testimonials, users or press exist and none may be invented.

## Product Principles

1. Plain words first, jargon behind a tap.
2. Honest about lateness and about what we don't know.
3. A source link on every fact.
4. Calm, warm and simple: a public notice board, not a dashboard of tiny numbers.

## Accessibility & Inclusion

WCAG AA contrast in light and dark, keyboard reachable, map features also reachable as lists, honours
`prefers-reduced-motion`, readable at 390 px. *(inferred)*
