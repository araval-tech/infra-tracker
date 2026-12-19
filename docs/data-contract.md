# Citizen data contract v2.46

Written by the backend (`uv run tracker citizen-export`, daily via `scripts/daily.sh`) into `app/public/data/`.
This document is kept in git as `docs/data-contract.md`; every export copies it to `app/public/data/DATA_CONTRACT.md`
(its heading names the `contract_version` the export writes).
The app only reads these files. Everything here is public data from government sources; contact numbers and
personal names are removed at ingest and never reach these files.

Stability: field names and meanings below are stable within `2.x`. New fields may be added in a minor version
(`2.1`); a removed or renamed field bumps the major version. Check `contract_version` before reading.
2.1 (2026-11-08) added `geo/places.geojson` and `index.files.geo.places`.
2.2 (2026-11-08) added `tenders/` (tenders by state from CPPP and the state / UT eProcurement portals) and
`index.files.tenders`; on 2026-11-09, before any reader used them, large states' rows moved to per-district files
(`split`) and `tenders/index.json` `states[].districts` became objects.
2.3 (2026-11-09) added the rail registry: `rail/index.json`, `rail/projects.min.json`, `rail/projects/<id>.json`,
`geo/rail.geojson` and `index.files.rail` (Indian Railways new lines / doubling / multi-tracking / gauge conversion,
the Dedicated Freight Corridors and the Mumbai–Ahmedabad HSR; see "Rail"). Nothing else changed.
2.4 (2026-11-09) added the metro / RRTS registry: `metro/index.json`, `metro/lines.min.json`,
`metro/lines/<id>.json`, `geo/metro.geojson`, `geo/metro-stations.geojson` and `index.files.metro` (see "Metro and
RRTS"). Nothing else changed.
2.5 (2026-11-09) the rail section described in 2.3 is exported for the first time (no reader saw rail files before),
with three additions: `facts.sanction_fy` (sanction year from Parliament when no Cabinet date is known), the data-quality
flag `cost_spread`, `plain.cost.revision.comparable` / `note` (min rows: `revision_comparable`), and `attribution` /
`files.geo.attribution` as lists of credits (OpenStreetMap and / or GeoNames, depending on where the lines and station
points came from). Nothing else changed.
2.6 (2026-11-09) added corridors and enrichment (see "Corridors and enrichment (2.6)"): corridor cards
`projects/corridor-<slug>.json`, `corridors.min.json`, `geo/approx.geojson`, `index.files.corridors`,
`index.files.geo.approx` and `index.enrichment`; NHAI / MoRTH / NHIDCL cards gain `corridor`, `costs`,
`cost_summary`, `tenders`, `reconciliation`, `story`, `sources` and `route_approx`, and their `events` also carry
sourced events (PIB, Parliament, news, tenders, curated corrections) with extra keys; `projects.min.json` rows gain
`corridor`, `corridor_name`, `route_approx`, `events_sourced`, `recon`. Existing fields are unchanged.
2.7 (2026-11-09) added map filter flags (see "Map filter categories (2.7)"): `projects.min.json` rows and NHAI /
MoRTH / NHIDCL cards gain `expressway` (bool), `expressway_via` and `expressway_unit`; `corridors.min.json` rows and
corridor cards gain `expressway` (bool); features of expressway packages
in `geo/nhai.geojson`, `geo/approx.geojson` and the `routes.pmtiles` `nhai` layer gain `x: 1` (absent = not an
expressway); `rail/projects.min.json` rows and `geo/rail.geojson` features gain `cat` ("rail" | "fast");
`metro/lines.min.json` rows, `geo/metro.geojson` and `geo/metro-stations.geojson` features gain `cat` ("metro" |
"fast"); `rail/index.json` and `metro/index.json` `totals` gain `by_cat` / `by_cat_drawn`; `index.enrichment` gains
`expressways`. `config/corridors.toml` gained the Kanpur–Lucknow Expressway (NHAI code N/01006, NE-6) and
`[[access_controlled]]` (MoRTH's list of greenfield expressways / access-controlled corridors, with sources). Existing
fields are unchanged.
2.8 (2026-11-09) added state-built expressways (see "State-built expressways (2.8)"): rows in `projects.min.json` and
cards in `projects/<id>.json` for expressways (and their published packages) built by state agencies (agency
`UPEIDA`, `HSIIDC`, `MSRDC`, …; ids `<agency lower>-<slug>`), every one an expressway (`expressway_via:
"state_agency"`); `sx/index.json`, `sx/projects.min.json`, `geo/state_expressways.geojson`, `index.files.state_expressways`
and `index.files.geo.state_expressways`; `index.totals` / `agencies` / `states` / `enrichment.expressways` include
them. Rows and cards gain `pkg_parent`, cards gain `agency_long` and `sx`. Existing fields are unchanged.
2.9 (2026-11-25) sourced events gain type `bid_l1` (a lowest bidder declared: never an award or opening), curated
`extra` {claim, contractor?, period_months?}, `promoted` and `attached_from`, and reconciliation kind
`terminated_bid_l1` (info); see "Additions to projects/<id>.json". Also in 2.9 (2026-11-25), from the metro
corporations' own tender pages (backend `sources/metro_corp_tenders.py`): `metro/awards.json` (contract awards),
metro cards gain `metro.awards` and `metro.awards_wider`, `metro/index.json` gains `files.awards` / `totals.awards`
and `index.files.metro.awards`; tender rows' `portal` can be a corporation's website (`gmrc`, `punemetro`), listed in
`tenders/index.json` `portals` like a portal (see "Metro contract awards (2.9)" and "Tenders"). Existing fields are
unchanged.
2.10 (2026-11-25) added the change feed for Follow: `changes/recent.json` (and `changes/<YYYY-MM>.json` when it
grows), RSS 2.0 feeds `feeds/all.xml`, `feeds/state/<slug>.xml`, `feeds/c/<slug>.xml`, and `index.files.changes`
{path, entries, feeds, window_days} (see "Changes and feeds (2.10)"). Existing files and fields are unchanged.
2.11 (2026-11-25) added normalised NH numbers beside the published `nh` field (which is unchanged): rows and card
`facts` gain `nh_numbers` (the field's numbers: "NH-16" / "016" -> "16", "753 L" -> "753L", "NE-II" -> "NE2", none for
"TBD" / "NH No to be declared" / "SH-10") and `nh_from_name` [{nh, old}] (old numbers the field gives, "NH-18 (Old
NH-33)", and numbers the project's own name gives that the field lacks, "old" when the name says so or the field gives
another number, e.g. Jalandhar–Amritsar "of NH-1" filed as NH-3). Source: src/infra_tracker/nh.py.
2.12 (2026-11-25) NHAI / MoRTH / NHIDCL cards' `tenders` became the project's tender history, oldest first: every
linked tender whatever its age or status (before: live ones and those closed in the last 60 days in full, older ones
as bare rows), the contracts NHAI's MIS award lists give for the project or its stretch, and curated awards / lowest
bids; one road section's records (construction, overlay, maintenance, risk-and-cost repair) now all get a tender of
that stretch (backend `tender_link` same-stretch rule). Rows keep every earlier key and gain `entry`, `date`, `work`,
`work_label`, `km`, `award`, `outcome`, `sources` (see "Additions to projects/<id>.json"). Corridor cards' `tenders`
are ordered oldest first too. Nothing else changed.
2.13 (2026-11-25) metro lines carry their contract packages (see "Metro contract packages (2.13)"): line cards gain
`metro.packages`, `metro/lines.min.json` rows gain `packages` (count) and `target_passed`, `status` gains
`target_passed`, `metro/awards.json` rows gain `lines` and `package`, and there is a new file `metro/packages.json`
(`metro/index.json` `files.packages`, `totals.packages`). Nothing else changed.
2.14 (2026-11-25) "where it stands": rail project cards and metro line cards gain `milestones` (one step per stage,
see "Milestones (2.14)"), their min rows gain `ms` (a summary), `rail/index.json` and `metro/index.json` gain
`milestones` (counts by step reached / next). Rail gains two statuses, `announced` and `dpr` (before `sanctioned`
in the order), never late and never with a target date, and eleven high-speed corridors that are announced or in the
project-report stage (`hsr-nhsrcl-…`, see "Rail"). Rail cards' `facts` gain `dpr_agency`, `length_tentative`,
`estimate_combined`; `plain.cost` gains `estimate_combined`; rail card `events` include sourced corrections
(`source: "curated"`, `extra.curated: true`). Nothing else changed.
2.15 (2026-11-26) added state highways and major city road projects, data only (no new pages, no rows in
`projects.min.json`, no `projects/<id>.json` cards): `sh/index.json`, `sh/projects.min.json`, `sh/cards/<state>.json`,
`geo/state_highways.geojson` (layer `state_highway`), `cr/index.json`, `cr/projects.min.json`, `cr/cards/<city>.json`,
`geo/city_roads.geojson` (layer `city_road`), the "state & city roads" grouping `state-city/index.json` (with the
state expressways of 2.8), `index.files.state_city_roads`, and `index.files.geo.state_highways` / `.city_roads`. Map
categories `sh` and `city` (`cat` on their features). See "State highways and city roads (2.15)". Existing files and
fields are unchanged.
2.16 (2026-11-26) "where it stands" on roads (mode `road`, see "Road milestones (2.16)"): highway cards
(`projects/<id>.json`, NHAI / MoRTH / NHIDCL and the state expressways), corridor cards
(`projects/corridor-<slug>.json`, a roll-up over the packages, plus `milestones_packages`), state-highway and city-road
cards (`sh/cards/…`, `cr/cards/…`) gain `milestones`; rows of `projects.min.json`, `corridors.min.json`,
`sx/projects.min.json`, `sh/projects.min.json`, `cr/projects.min.json` and a corridor card's `packages[]` gain `ms`;
`index.json` gains `milestones.road`, `sx/index.json`, `sh/index.json`, `cr/index.json` gain `milestones` (counts per
step). Nothing else changed.
2.17 (2026-11-26) no names of individuals (see "Contractor names (2.17)"): a contractor / builder field that may be a
person's own name now holds the constant text "name withheld (may be an individual)" (strings `contractor.withheld`)
and gains a sibling flag `<field>_withheld: true` (`facts.contractor_withheld`, `plain.who.contractor_withheld`,
`tenders[].award.contractor_withheld`, `tenders[].outcome.contractor_withheld`, event `extra.contractor_withheld`);
the same names are removed from every other exported string (quotes, raw fields). Change-feed entries gain `tier` and
`headline`, a first status is no longer a "status change", metro entries are dated by the opening / the source's own
date, and the RSS feeds carry the headline entries only (see "Changes and feeds"). `index.files.changes` gains
`headline`. Nothing else changed.
2.18 (2026-11-26) four changes, all additive except the change feed's `tier` values:
(1) Tender titles: a private person named in a location phrase ("from the house of Shri X to ...", "X ke ghar se",
"near X's shop") is replaced by the constant text "[name withheld]" in every tender title, in the store and in every
file (`tenders/…`, `tenders[]` on cards, milestone `items[].title`, records made from a tender). The portal link
still leads to the original notice. Public figures used as names of roads, places, schemes or institutions are
never changed. See "Tender titles (2.18)".
(2) Change feed: `tier` is now `official` | `reported` (was official | verified | news). Only `official` entries
can be a `headline`. A `reported` entry carries `reported_by` (the outlet's host, e.g. "deshgujarat.com") and
`reported_note` ("Reported by deshgujarat.com, not yet confirmed officially"; strings `changes.reported`,
`changes.reported.tier`). The home strip, the /changes/ headlines and the RSS feeds show `headline` entries only;
`reported` entries belong in a separate, clearly labelled list. See "Changes and feeds".
(3) Road milestones: the `land` and `clearances` steps are now filled where an official source states them
(Parliament answer tables linked by place names and length; curated entries citing PIB / a Parliament answer).
Shape unchanged; new figure texts `ms.fig.land_all_available`, `ms.fig.land_3d`.
(4) State highways and city roads: work records made from tenders and curated registry entries, with new fields on
`sh/projects.min.json`, `cr/projects.min.json` rows and on cards. See "Records made from tenders (2.18)".
2.19 (2026-11-29) structured params for translation, additive only (see "Plain text and translation (2.19)"):
every plain field `{key, params, text}` (and every change-feed entry `{tkey, params, text}`) gains `args`
{param: spec} for the params that were made in English by code (dates, durations, date moves, lists, nested
sentences and labels from the strings file) and `count` when its key was chosen by plural (`….one` / `….other`);
beside every other exported string made from the strings file (a label, a note, `late_text`, `headline`,
`constituencies_text`, a story section `label`, a milestone step `label` / `note` / `figure_text`, a source label, a
map credit, an event `title` the backend wrote, a corridor `rollup` …) a sibling `<name>_i18n` (a list beside a list);
a field whose `text` is not its own key's sentence gains `text_i18n`; `strings.<lang>.json` for every locale file
(hi, bn, mr, te, ta, gu) and `index.files.strings_by_locale`. Field names, types and English `text` are unchanged,
except deliberate wording in a few strings: a planned event is named by its own label ("Opening to traffic
(planned)", not "Opened to traffic (planned)": `enrich.ev.planned`, `story.when.planned`, `story.next.planned` filled
from `enrich.ev_planned.<type>`), and a contract award reads "Contract awarded …" (was "Contract signed …":
`changes.event.award`, `changes.event.award.with`, `changes.metro.award`, `sh.when.award`, `sh.ev.award`).
2.20 (2026-11-30) added `nh/index.json`, one row per National Highway number in MoRTH's own lists (route description,
length, states and union territories, each with its source) with the ids of the live road and bridge tenders whose
title names that NH, and `index.files.nh` {path, <the file's totals>}. The site gives every NH a page from it, also the
NHs no project record names (see "National highways (2.20)"). Nothing else changed.
2.21 (2026-11-30) added `agencies/index.json` (one row per agency page: the records of NHAI, NHIDCL, the larger state
road bodies, the metro corporations and the rail bodies by plain status, km, lateness, contracts cancelled, live
tenders, NHAI's own contract lists and NHIDCL's register; MoRTH's 2016-18 records as a note outside every figure) and
`builders/index.json` (one row per builder that gets a page, with its contracts from official lists, each with its
source and date; every other contract counted in aggregate only), and `index.files.agencies` / `index.files.builders`.
See "Agencies and builders (2.21)". Nothing else changed.
2.22 (2026-11-30), stretch groups, additive only (see "Stretch groups (2.22)"): every highway row of
`projects.min.json` (NHAI, MoRTH, NHIDCL and the state expressway rows) gains `wc` (the kind of work: "construction" |
"maintenance" | "safety" | "other"), and a row in a group of two or more records of the same stretch gains `grp` (the
group's id = its lead's id) and `lead` (bool); every highway card gains `work_class`, and a card in a group gains
`stretch` (on the lead the other records, on the others the lead); package entries of corridor cards gain
`work_class`. Also in 2.22: `tenders/d/<id>.json`, one curated detail file per listed tender, and `tenders/index.json`
`files.detail` / `details` (see "Tender details (2.22)"); the per-project files as served at `/data/projects/` and
`/data/rail/projects/` leave out the day's stamps (see "Served per-project files (2.22)").
2.23 (2026-12-02), additive only (see "Contract package rosters (2.23)"): `package_roster` on the corridor and
state-expressway cards of six roads and on their section cards. Nothing else changed: no list row, count, roll-up, total
or map layer reads it.
2.24 (2026-12-02), additive only (see "Contract package rosters (2.23, 2.24)"): roster totals carry `also`, `parts`,
`table`, `not_in`, `unexplained`; roster packages carry `agreement`, `started`, `parts`, `listed_by` and the `listed`
value `completed`; source kinds `audit`, `appraisal`, `exchange_filing`, `rating`. Nothing else changed.
2.25 (2026-12-02), additive only (see "2.25: package lists of the other corridors"): `package_roster` on the other corridor cards
that NHAI's and NHIDCL's lists cover; no new field, new values of `listed` and `why`.
2.27 (2026-12-02), additive only (see "2.27 — rail"): rail `budget_fy`, printed `progress_pct`, survey events.
2.28 (2026-12-02), additive only (see "2.28: metro packages from other sources"): metro package `source.tier`, `source.quote`, `also`, `by_tier`. 2.26 was not used.
2.29 (2026-12-03), additive only (see "2.29: when the tenders were last read"): `tenders/index.json`, its `states[]` and
the `tenders/<state>.json` / `tenders/<state>/<district>.json` files gain `last_read` and `outage`; `portals[]` gain
`last_read` and `outage`; portal `status` gains the value `maintenance`.
2.30 (2026-12-04), additive only (see "2.30: an NH number from MoSPI's report"): highway rows and cards gain
`nh_from_report`.
2.31 (2026-12-05), additive only (see "2.31: MoSPI's Flash Report on rail and metro"): rail facts, events and cost
lineage with source `mospi_flash`, metro facts with source `mospi`, `metro.projects[].targets_from_report`.
2.32 (2026-12-06) (see "2.32: rail, one page per work"): `rail/index.json` gains `merged`; rail `status_key` gains
`survey` and `dropped`; the data-quality flag `report_date_set_aside`.
2.33 (2026-12-06) (see "2.33: metro open length, status, targets, costs" under "Metro and RRTS"): metro `open_basis`,
`open_tier`, city `open_km_approx` / `open_unknown`, `progress_part`, cost scope `part`, status `on_hold`.
2.34 (2026-12-06), additive only (see "2.34: readable tender titles"): tender rows, `most_extended`, project-card
tender rows and `tenders/d/<id>.json` gain `title_plain` {en?, hi?}.
2.35 (2026-12-06) (see "2.35: Parliament's count, tenders, builders, corridor lengths"): `index.official`,
tender `extended_live` and `own_portal_not_read`, builder `share` / `cr_own` / `jv_n` / `jv_cr` (and `value.cr` is the
builder's own value), corridor `official_length`, an agency row for MoRTH; changed meanings: an agency site's tender
past its closing day is `closed`, a portal that refused us for two days is down, the index's `outage.reason` is voted
per portal.
2.36 (2026-12-06), additive only (see "2.36: names in the site's other languages"): `i18n/names.<lang>.json`,
`i18n/places.<lang>.json` and `index.files.i18n` for hi bn mr te ta gu, `geo/places.geojson` names in every language;
`title_plain` may gain bn / mr / te / ta / gu (off by default).
2.37 (2026-12-06), additive only (see "2.37: tender titles in the site's other languages"): `title_plain` gains
bn / mr / te / ta / gu (and hi where there was no checked Hindi title) by default; more names and places in
`i18n/names.<lang>.json`.
2.38 (2026-12-09), changed meaning (issue #65): a tender is `live` only while its closing date has not passed on the
run date (`today`), whatever its source last gave; a tender with no closing date is `live` only when published in the
last 90 days (`tender_status.py`). Every count of live tenders follows (index / state / district `live`,
`extended_live`, agency pages, NH pages, project stories, milestones, metro packages `tendered`, state-highway works
`tender_out`). Project tender history gains the outcome `bids_closed` (the closing date passed; an award, lowest bid
or re-tender still comes first); `closed` now means the source delisted the tender before its closing date (or gave
none). The site says "Bids closed <date>" and keeps the closing date.
News 2.3 (2026-12-19), additive only, the citizen contract's version unchanged: a rail or road news article's map is
traced where the road or railway runs (owner, 19 December 2026: "Maps are bad", "I would prefer traced maps", "Like with
metro guy"): picture kind `route_map`, a PNG (`news/img/<id>-route_map-<fingerprint>.png`), map only and sized for a
phone, in place of the older `map` / `estimated_map`; the article gains `share` {src, w, h}, the link preview's card
(1200 x 630: the same traced map beside the story's facts), which is never among its `pictures`. The news files carry
`note: "news 2.3"`. A reader of 2.2 shows the pictures as before and ignores `share` (see "News" in 2.39).
2.46 (2026-12-19), additive only (see "2.46: the Railway Board's Pink Book"): `pinkbook/index.json` and
`pinkbook/works.json` (every itemised work of the Works, Machinery & Rolling Stock Programme 2024-25, the owner's decision
of 19-Dec-2026 to use it, credited on every page that shows it), `index.files.pinkbook`; rail cards gain `pink_book`
(the linked work's figures) and, from it, a `cost_lineage` row and a `sources` entry with source `rail_pinkbook`.
2.45 (2026-12-17), additive only (see "2.45: the agencies' own lists: documents and NIT details"): tender rows
from four more publishers' own lists (`portal` cmrl_web, hridc_web, brpnnl_web, msrdc_web); a tender detail file of an agency's
own list (`source` "site") lists its documents as links on the publisher's website (`docs` [{name, url, kb}],
`docs_public` true), and its `money.value` (`value_basis` "approx_cost"), `money.emd` and `terms.period_days` may come
from the notice inviting tenders (NIT) the list links, read once per document. Rows may show extensions found by
comparing the agency's page with the portal's frozen copy (`extensions_basis` "diff"). Tender rows read from
FreeTender's open data (CC BY 4.0; the owner's decision of 17-Dec-2026): `portal` "freetender", a row `aggregator`
object (who gave it, its licence, its notice page, the portal it was read from, the day we last read it, not checked
against the portal), the detail file's `source` "aggregator" and `aggregator`, project tender history outcome
`closing_passed`, totals `via_aggregator` / `via_aggregator_live`, `tenders/index.json` `aggregators`, and the portals
list's status "aggregator".
2.44 (2026-12-12), additive only: a drawn picture of every highway package, highway corridor and rail project the
data allows (owner, 12 December 2026: "we need to draw up all railway or highways similar to metro"): WebP files
`projects/<id>.webp`, `projects/corridor-<slug>.webp` and `rail/projects/<id>.webp`, named on the card as `picture`
(see "2.44: drawn pictures of highways and rail").
2.43 (2026-12-10), additive only: a news article about a metro line drawn station by station leads with the line's
style-v2 map (owner, 10 December 2026: "why is this old map"): picture kind `line_map`, a PNG
(`news/img/<id>-line_map-<fingerprint>.png`), in place of the older `map` / `estimated_map`; the news files carry `note: "news 2.2"`.
2.42 (2026-12-10), additive only: links inside the news articles (owner, 10 December 2026: "add links when we are
using bidder's name, for better interconnectivity"; "packages can link back to the packages page"). The news files carry
`note: "news 2.1"`: `news/s/<slug>.json` gains `links`, `news/index.json` gains `by_builder` (see "News" in 2.39).
2.41 (2026-12-09), additive only: the maps' style v2 (owner, 9 December 2026). `metro/context/<line>.json` gains
the street map's other layers (`roads_minor`, `areas`, `waterways`, `landmarks`, `local_names`, `lang`, `metro`,
`level`) within about 150 KB gzipped; a corridor drawn package by package (Ahmedabad Phase 3) gains `stations` and
`context` too; `metro.route.corridor.pictures` {package code: path} names `metro/pictures/<line>-<package>.png`, one
picture of each contract package (`corridor_style2.py`).
2.40 (2026-12-09), additive only: metro lines mapped station by station (`corridor_mapped.py`, owner: "redo his
way"): `metro.route.corridor` gains `track`, `stations`, `marks`, `packages` and `context`, and the export gains
`metro/context/<line>.json` (see "Metro and RRTS (2.4)", `route`). Lines held back by their spec (`publish = false`)
are not exported as routes.
2.39 (2026-12-09), additive only (see "2.39: news articles and drawn metro corridors"): `news/` (the news articles
the owner approved, their pictures; contract "news 2.0"), and metro routes drawn from `data/corridors/` where
OpenStreetMap maps no line (`route` "corridor", `metro.route.corridor`).
The NHAI records change (no version change) is in "NHAI records (no version change)".

New values in existing fields on 2026-11-26 (no new field, no version change):
- NHIDCL rows / cards may come from NHIDCL's monthly status register alone (projects the Data Lake layer of 2016-18
  does not hold): `source.key` "nhidcl_status", `source.layer` "nhidcl_status_register", `source.url` = the report PDF,
  `source.snapshot_date` = the report's "as on" date; `native_id` is NHIDCL's PMIS project id where the register
  printed one, else the PMP UPN (id `nhidcl-dn-09013-01010-ar`). They carry `status_source`, no `geometry` (a
  `route_approx` when the NH and end places could be placed), and `raw` holds the register's own row (UPN, sanction
  date, likely / actual completion, awarded cost beside the project cost, `possible_duplicate_of` when an older
  record may be the same stretch). The site lists them without a page of their own.
- `status_source` (2.6, NHIDCL overlay) can also be on a MoRTH card when a register row is that record's project.
- Sourced events gain type `tolling` (`event_type` "enrich_tolling", `date_kind` "reported"): a fee plaza is listed
  on the stretch in IHMCL's list of NH fee plazas. Evidence that the stretch is tolled; never an opening, never a
  status. Events from Parliament annexure tables (extractor `sansad_annexure`) use the existing types; a revised
  target is `completion` / `planned`.

Conventions
- Dates are ISO `YYYY-MM-DD` (a few event dates are `YYYY-MM` or `YYYY-MM-DDTHH:MM`). Show them as DD-MMM-YYYY.
- Money: `cost_cr` is ₹ crore (2 decimals); `amount_inr` is whole rupees. Never add up figures with different `basis`.
- Coordinates are `[lon, lat]` (EPSG:4326). `bbox` is `[minLon, minLat, maxLon, maxLat]`.
- `null` means "not published by the source", never zero.
- Writes are atomic per file; `index.json` is written last, so every file it names exists when you read it.

## Files

| File | Size (2026-11-07) | What |
|---|---|---|
| `index.json` | ~125 KB | freshness, national counts, late and data-quality totals, states, constituencies, districts, file map |
| `projects.min.json` | ~1.7 MB | one compact row per project (search, lists, map legend) |
| `projects/<id>.json` | ~8 KB each, 3,617 files | the full card for one project |
| `strings.en.json` | ~72 KB | every citizen-facing string, keyed (see "Plain text") |
| `strings.<lang>.json` | ~105–135 KB each | the same keys in `hi`, `bn`, `mr`, `te`, `ta`, `gu` (2.19): every locale file the backend holds, in the same format as `strings.en.json` (with its `_meta`); `index.files.strings_by_locale` {locale: path} lists them, English included. A locale file may lack keys: use English for those |
| `geo/nhai.geojson` | ~4.1 MB | NHAI routes, simplified for national view (912 of 1,809 projects have a route) |
| `geo/morth.geojson` | ~1.3 MB | MoRTH routes (works by state PWDs / MoRTH offices) |
| `geo/nhidcl.geojson` | ~0.4 MB | NHIDCL routes |
| `geo/states.geojson` | ~1 MB | 36 state / UT boundaries (NHAI's `tbl_india_state_boundary`, current incl. Ladakh) |
| `geo/places.geojson` | ~0.57 MB (~90 KB gzip) | 2,968 cities and towns for map labels and search (GeoNames, CC BY 4.0). Present only when `index.files.geo.places` is set |
| `geo/routes.pmtiles` | ~4.2 MB | vector tiles z2–9 (overzoom beyond 9), layers `nhai`, `morth`, `nhidcl`, `states`; detail-scale routes. Present only when `index.files.pmtiles` is non-null |
| `tenders/index.json` | ~70 KB (2026-11-09) | tender totals by sector / kind / state, per-portal coverage, most-extended tenders (2.2, see "Tenders") |
| `tenders/<state-slug>.json` | ~30 KB median, largest ~360 KB, 37 files | the state's transport tenders (rows inline unless the state is `split`) and districts (2.2) |
| `tenders/<state-slug>/<district-slug>.json` | ~20 KB median, largest ~180 KB, 136 files | rows of one district of a `split` state (today Uttar Pradesh, Madhya Pradesh) (2.2) |
| `rail/index.json` | ~10 KB (2026-11-09) | rail totals by agency / kind / status / state, late and cost-revision counts, source coverage (2.3 / 2.5, see "Rail") |
| `rail/projects.min.json` | ~490 KB | one compact row per rail project (2.3) |
| `rail/projects/<id>.json` | ~12 KB median, largest ~88 KB, 845 files | the full card for one rail project, every fact with its source (2.3) |
| `geo/rail.geojson` | ~240 KB | rail lines: OSM corridors and **approximate** station-to-station lines, flag `approximate` (2.3) |
| `metro/index.json` | ~13 KB (2026-11-09) | metro / RRTS totals by status, kind and city, late count, figure coverage, systems, sources (2.4, see "Metro and RRTS") |
| `metro/lines.min.json` | ~53 KB | one compact row per metro line / RRTS corridor, 101 rows (2.4) |
| `metro/lines/<id>.json` | ~24 KB median, 101 files | the full card for one line, every figure with its source and quote (2.4) |
| `metro/awards.json` | ~640 KB, 712 rows (2026-11-25) | contract awards from the metro corporations' awarded-tenders pages, newest first (2.9, see "Metro contract awards") |
| `geo/metro.geojson` | ~150 KB | metro / RRTS line geometry from OpenStreetMap (**ODbL**), 58 of 101 lines (2.4) |
| `geo/metro-stations.geojson` | ~260 KB | metro / RRTS stations from OpenStreetMap (**ODbL**) (2.4) |
| `corridors.min.json` | ~0.3 MB (2026-11-09) | one compact row per corridor, for search and lists (2.6, see "Corridors and enrichment") |
| `projects/corridor-<slug>.json` | ~5–200 KB, ~310 files | one card per corridor: packages, rollup, union geometry, events, costs, tenders, story (2.6) |
| `geo/approx.geojson` | ~40 KB | approximate routes of packages NHAI publishes no route for; draw dashed (2.6) |
| `state-city/index.json` | ~10 KB (2026-11-26) | the "state & city roads" grouping: state expressways (2.8), state highways and city roads, counts by state / city (2.15) |
| `sh/index.json`, `cr/index.json` | ~15 KB each | state-highway / city-road totals by kind, status, state or city, agency survey, lateness, coverage, tender links (2.15) |
| `sh/projects.min.json`, `cr/projects.min.json` | ~0.4 MB / ~25 KB | one compact row per programme / package / work (2.15; **not** in `projects.min.json`) |
| `sh/cards/<state>.json`, `cr/cards/<city>.json` | one file per state / city | every row's card with its sources, history, events, costs (2.15; data only, no pages) |
| `geo/state_highways.geojson`, `geo/city_roads.geojson` | small | lines with `cat` ("sh" / "city") and `approximate` + `method` (2.15) |
| `nh/index.json` | ~310 KB, 674 rows (2026-11-30) | every NH number in MoRTH's lists: route, length, states, and the live tenders that name it (2.20, see "National highways") |
| `agencies/index.json` | ~65 KB, 38 rows (2026-11-30) | the agency pages: records by plain status, lateness, cancelled contracts, tenders, NHAI's lists, NHIDCL's register (2.21, see "Agencies and builders") |
| `builders/index.json` | ~1 MB, 213 rows (2026-11-30) | the builder pages: each builder's contracts from official lists, with source and date; held-back counts (2.21) |
| `tenders/d/<id>.json` | ~1.7 KB each, 21,839 files (2026-11-30; R2) | one listed tender's curated detail page: dates, money, terms, where, documents, linked project (2.22, see "Tender details") |
| `news/index.json` | small (2026-12-09) | the news articles the owner approved, newest first, and `by_project` (2.39, see "2.39: news articles and drawn metro corridors") |
| `news/s/<slug>.json`, `news/img/<id>-<kind>-<fingerprint>.svg` (or `.png`) | one per article / picture | one article; its pictures drawn by code (2.38) |
| `DATA_CONTRACT.md` | | this file |

Prefer `routes.pmtiles` for the map when present (sharper when zoomed in, one file); fall back to the GeoJSON files.
Feature properties are the same in both:

```
routes:  { id, name, status, late (1 | 0 | null), agency, x (1 on expressway packages, else absent; nhai only, 2.7) }
                                                               id = project id (see below)
states:  { name, slug, type ("State" | "Union Territory") }
```

### geo/places.geojson (2.1)

Point features, one per city or town, ordered capitals first, then by population. From GeoNames
(https://www.geonames.org/, **CC BY 4.0**: credit "Places: GeoNames (CC BY 4.0)" wherever they are shown), read from
the originals that `tracker places-fetch` stores once in `data/originals/geonames/` with their sha256 (the export
never downloads). Kept: populated places in India that are the national or a state capital (`PPLC`, `PPLA`) or a
district headquarters (`PPLA2`), and any other populated place (`PPL`, `PPLA3`, `PPLA4`, `PPLG`) of at least
20,000 people. Sections of cities (`PPLX`), localities and historical places are left out; the same name (or a
spelling variant such as Ramgundam / Ramagundam) within 6 km is one place.

```
feature.id          GeoNames id (integer)
geometry            Point [lon, lat], 4 decimals
properties.name     English name (GeoNames' ASCII name, or its preferred English name when that is plain ASCII)
properties.names    { <ISO 639-1>: name }: local-script names, only the ones GeoNames has ("hi" on 535 places,
                    "te" on 305 today); other locales may be added without a version change
properties.pop      population as GeoNames gives it (mostly Census 2011), or null when unknown or found wrong
properties.code     GeoNames feature code: PPLC national capital, PPLA state / UT capital, PPLA2 district HQ,
                    PPLA3 / PPLA4 / PPLG / PPL other
properties.state    state / UT name (point in NHAI's state polygons, else GeoNames' admin1), as in index.states
source              { name, url, licence, licence_url, attribution, files {<original>: {sha256, last_modified}},
                      rule, population_dropped [{id, name, reason}] }
```

`population_dropped` lists populations set to null: GeoNames sometimes carries a district's or a municipal zone's
population on a town (Nowrangapur, Kallakurichi, Najafgarh). A district HQ stays in the file with `pop: null`; any
other place drops out.

## Ids

`<agency>-<native id>`, lower case, every non-alphanumeric run replaced by `-`. URL-safe and stable.

- NHAI: UPC `N/05032/01001/TS` → `nhai-n-05032-01001-ts`
- MoRTH / NHIDCL: PMIS project id `59205` → `morth-59205`, `nhidcl-60018`

`projects/<id>.json` exists for every id in `projects.min.json`, and only for those.

## Status (plain)

`status` is one of these keys, in this order (labels in `strings.en.json` as `status.<key>`; also in `index.statuses`):

| key | label | from NHAI `current_st` |
|---|---|---|
| `approved_not_awarded` | Approved, builder not chosen yet | Balance for Award |
| `awarded_not_started` | Builder chosen, work not started | Awarded, Not Appointed |
| `under_construction` | Under construction | Under Construction (AD issued) |
| `open_to_traffic` | Open to traffic, final completion pending | PCC Issued, CC Pending |
| `completed` | Completed | CC Issued & O&M by Construction Agency; Completed & Agency Demobilised (Civil/O&M); Under O&M through OMT/TOT/O&M Agency at Site; O&M on Project no more required |
| `terminated` | Contract terminated | Terminated |
| `not_published` | Status not published | null / anything else; all MoRTH and NHIDCL records (their layers carry internal stage codes with no published labels) |

The raw value is always kept (`card.status.raw`, `card.facts.status_raw`).

Late: only `under_construction` projects are late or on time. `late_by_days` = today − scheduled completion date
(in NHAI's data) when positive. Always show the caveat with it: *"against the scheduled date in NHAI's data;
extensions may have been granted"* (`late.caveat`). `late_by_days` is `0` when on schedule and `null` when not
applicable or when no date is published.

Data quality: flags never hide a project. When `dq` / `card.data_quality.flagged` is true, show the headline
("NHAI's data may be out of date", or MoRTH's / NHIDCL's) and the flag texts. Flags: `uc_progress_99`
(under construction at ≥ 99% work done), `completed_zero_progress`, `not_started_with_progress`, `uc_no_schedule`,
`schedule_before_start`, `progress_over_100`, `stale_record` (record not updated for 2+ years; nearly all
MoRTH/NHIDCL records were last updated 2016–2018), `cost_unit_unclear` (MoRTH/NHIDCL cost implausibly small for
the length).

## index.json

```
contract_version  "2.1"
generated_at      ISO datetime (UTC)
today             date used for late_by_days
freshness.nhai_datalake
  last_snapshot_date   date of the newest NHAI project-list snapshot  ← show "NHAI data as of …" (text: freshness.text)
  last_snapshot_at, first_snapshot_date, snapshot_days (distinct snapshot dates held)
  layers               { <layer>: {snapshot_date, fetched_at, features, changed} }
  recent_errors        [{layer, at}]
freshness.agencies     { MoRTH: {records_updated_from, records_updated_to}, NHIDCL: {…} }
totals            { projects, by_agency {NHAI, MoRTH, NHIDCL}, by_status {<status>: n}, by_agency_status {<agency>: {<status>: n}} }
late              { count, median_days, under_construction, under_construction_with_date, on_time, caveat_key, caveat }
data_quality      { count, by_flag {<flag>: n}, headline_key, by_agency {<agency>: {count, by_flag}} }
statuses          [{key, label}]                   ordered
agencies          [{key, agency, label, long_label, projects, geo}]
states            [{name, slug, projects, by_status, by_agency, late, cost_cr}]   cost_cr: single-state projects only
constituencies    [{name, key, slug, state, projects, late}]   Lok Sabha seats named in NHAI records (NHAI only)
districts         [{name, state, slug, projects, late}]        state null when a multi-state record leaves it unclear
featured          [<id>]                           projects with a full tracker timeline (today: the seed)
source            {key, label, long_label, url}    url = NHAI's public Data Lake GIS dashboard
files             {projects_min, strings, project ("projects/{id}.json"), geo {<key>: {path, bytes, features, tolerance_deg, decimals}}, pmtiles ({path, bytes, layers} | null), contract}
                  geo.places (2.1, when present): {path, bytes, features, source, licence, attribution}
                  tenders (2.2, when present): "tenders/index.json"
                  rail (2.3, when present): {index: "rail/index.json", projects_min, project ("rail/projects/{id}.json"),
                                             geo {path, bytes, features, exact, approximate, …}, projects}
```

Constituency names are title-cased with the reserved category kept (`Adilabad (ST)`); match user input on
`key` (letters and digits only, upper case). MoRTH / NHIDCL records have a state (worked out from the route on
the map: `card.plain.where.note`) but no districts or constituencies.

## projects.min.json

```
{ contract_version, generated_at, count, rows: [ row ] }
row = {
  id, agency ("NHAI" | "MoRTH" | "NHIDCL"), name,
  status, late_by_days,
  state (first of states), states [ ], districts [ ], constituencies [ ]  (display names),
  nh ("563", "NE-II", …), nh_numbers ["563"], nh_from_name [{nh, old}] (2.11),
  length_km, cost_cr, progress_pct (physical), scheduled_completion,
  lon, lat (a point on the route, halfway along; null without a route), bbox,
  dq (bool: data-quality flags), route (bool: has a route on the map), linked (bool: has a full timeline),
  ms (2.16: {mode "road", reached, next, done, known, total}; see "Road milestones (2.16)"),
  wc (2.22: "construction" | "maintenance" | "safety" | "other", on every highway row),
  grp, lead (2.22: only on a row in a group of two or more records of one stretch: grp = the group's id, which is
             the lead's id; lead = true on the record that stands for the stretch, false on the others)
}
```

See "Stretch groups (2.22)" for what the fields mean and how the site uses them.

### Stretch groups (2.22)

NHAI lists every contract on a stretch as its own record, so one road can carry a 4-laning, its O&M contract, a repair
and a blackspot fix, each with its own line. The backend (`src/infra_tracker/stretch_groups.py`, rules in its module
text) gives every highway record a kind of work and groups the records of one stretch:

- `wc` / `work_class`: "construction" (new road, widening, 2L / 4L / 6L, upgradation, bypass, bridge, ROB,
  expressway, balance works, the main works contract), "maintenance" (O&M, OMT, TOT, PBMC, annual / routine / periodic
  maintenance, incident management, repair, overlay, strengthening, renewal, a repair at risk and cost),
  "safety" (blackspot rectification, road safety works, crash barriers, signage as the whole contract), "other"
  (consultancy, supervision, DPR, toll / ATMS / equipment, wayside amenities, and what is not clearly one of these).
  State expressway rows are all "construction".
- A group: construction records that cover the same stretch both ways (the shorter >= 80 % inside the longer, the
  longer >= 50 % inside the shorter; every two of a group, so a corridor never chains into one group), by route
  geometry when both have a route, else by agency + state + NH (old numbers read as today's: Ahmedabad-Godhra "of
  NH-59" is today's NH-47) + km ranges, or by one NHAI project section with the same length (a re-award after a
  termination); maintenance / safety / other records join the construction group that covers >= 80 % of them; the
  rest group among themselves. State expressway records are not grouped.
- The lead: a construction record first (maintenance / safety leads only a group without one); then being built >
  awarded, not started > open to traffic with work left > the rest (a terminated contract last); then the main
  construction / widening contract; then the latest (award date, else scheduled completion).
- `grp` is the lead's id, so it can change when the lead changes (a re-award starts, a status moves); do not store it.

Map use: draw the lead of a group and the records alone; a maintenance / safety record whose group has no construction
record (or that is alone) is "maintenance on the map" (an opt-in layer). A non-lead member's line is not drawn, but
its own card and search row stay. The lead may have no `route` while a member has one (draw the lead's
`route_approx`, or a member's line, as the app decides).

## projects/<id>.json (card)

```
contract_version, id, registry_id ("nhai:N/05032/01001/TS"), agency, agency_label, agency_long, native_id,
name, package_name, description,
status        { key, label, label_long, raw, late, late_by_days, late_text, late_caveat }
data_quality  { flagged, headline, flags: [{flag, key, params, text}] }
work_class    (2.22) "construction" | "maintenance" | "safety" | "other"  (= the min row's `wc`)
stretch       (2.22) only on a card in a group of two or more records of one stretch ("Stretch groups (2.22)"):
              on the lead   { lead: true, others: [{ id, name, work_class, status (status key),
                                                     year (award year, else scheduled-completion year; null),
                                                     agency }] }        in lead order
              on the others { lead: false, lead_id, lead_name, lead_work_class }
plain {
  what   {key, params, text}                       "Widening 59 km to 4 lanes"
  where  {key, params, text, state, states, districts, constituencies, constituencies_text, note?}
  who    {key, params, text, mode_key, mode_label, mode_explainer, mode_raw, contractor, corridor,
          unit {key, params, text} | null, consultants [{key, params, text}], mode_note? {key, params, text}}
  cost   {key, params, text, cost_cr, amount_inr, basis}
  when   {award, start, scheduled_completion, progress_pct, financial_progress_pct, updated, lines: [{key, params, text}]}
}
facts         { length_km, lanes, lanes_raw, nh, nh_old, scheme, phase, field_type, project_type, piu, ro,
                mode_raw, status_raw, status_codes, corridor, contractor }
history       [{version, kind ("baseline" | "change" | "listed" | "delisted" | "relisted"), snapshot_date, text,
                changes: [{field, label, old, new, text}]}]          oldest first; this is the delay / overrun record
events        [{id, stage, event_type, date, date_kind ("planned" | "actual" | "reported"), title, source, source_url, extra}]
geometry      GeoJSON LineString / MultiLineString (detail scale, ~20 m) | null
centroid      [lon, lat] | null,  bbox
raw           the record's fields as published by NHAI (contact fields removed); for a "Details" section
source        { key "nhai_dl", label, url (dashboard), layer, snapshot_date, first_seen, last_seen, record_updated, raw_note }
linked_project  null, or for featured projects the tracker timeline:
  { slug, project {slug, name, state, agency, division, mode, length_km, nh_numbers, …},
    current_stage, completion, slip_signals, stages, events, extension_summaries, tenders, costs,
    cost_summary, cost_lineage, counts, last_event_at,
    cost_comparisons { registry: [comparison], latest_vs_sanctioned, notes } }
```

`linked_project` fields are the same objects as `web/public/data/projects/<slug>.json` (contract 1.2, public mode)
for the keys listed. `cost_comparisons.registry[]` compares the sanctioned figure with the NHAI Data Lake figure,
like-for-like only:

```
{ registry_id, label, comparable (bool: same basis), sanctioned {…}, registry {…},
  delta_inr, delta_cr, pct          (sanctioned − registry; pct of the registry figure)
  registry_mode, project_mode, mode_changed? {from, to, from_family, to_family}, note }
```

Seed today: sanctioned ₹2,394.68 cr (PIB, Cabinet, 03-Jun-2026, BOT (Toll)) vs NHAI Data Lake ₹2,151.35 cr (HAM):
`delta_cr` +243.33, `pct` +11.3, `comparable` true, with a note that the contract type changed. Only call a
difference an overrun when `comparable` is true.

Event stages: `concept_dpr`, `sanction`, `land_clearances`, `tender`, `award`, `appointed_date`, `construction`,
`completion`. Registry event types: `registry_status_changed`, `scheduled_completion_changed`,
`registry_cost_changed`, `progress_reported`, `financial_progress_reported`, `appointed_date_changed`,
`registry_listed`, `registry_delisted`, `registry_relisted`, `registry_observed`.

## Tenders (2.2)

`tenders/index.json` is the entry point (also `index.files.tenders`); one file per state lists the rows, or, for a
state whose file would exceed ~400 KB (`split: true`; UP and MP today), one file per district does. Source: the
live tender lists of the infrastructure organisations selected on CPPP (etenders.gov.in and eprocure.gov.in) and on
the state / UT eProcurement portals that run NIC's GePNIC software, crawled daily. Only transport tenders are listed
(`sector` road, bridge, metro, rail, other_transport); the selected organisations' other tenders (e.g. a PWD's
buildings) are only counted (`non_transport`). Tenders stay listed for `closed_days` (60) after they leave the live
list, as `status: "closed"`. Contact numbers and e-mail addresses are removed at ingest.

```
tenders/index.json
contract_version, generated_at, today, rules_version (classification rules in force), closed_days,
last_read, outage (2.29: see "2.29: when the tenders were last read")
totals         { tenders, live, non_transport, by_sector {road, bridge, metro, rail, other_transport},
                 by_kind {works, consultancy, om, supply, other}, extended, extensions_verified,
                 days_slipped_median, with_est_cost, est_cost_estimated, est_cost_cr_total, linked }
sectors        [{key, label}]     kinds [{key, label}]     (sector keys include non_transport, which rows never carry)
states         [{name (null: state not known), slug, file, bytes, split, last_read, outage (2.29), <the totals keys>,
                 districts [{name (null: not known), slug, tenders (live + closed in the last closed_days), live}]}]
portals        [{key, name, state (null: central portal), url, status, reason, note, enabled, orgs_total,
                 orgs_selected, tenders_total, tenders_kept, tenders, with_corrigenda_history, checked_at, last_ok_at,
                 last_read, outage (2.29)}]
                 status: open | partial (time budget or errors; the rest follows next run) | unreachable | blocked |
                 robots (robots.txt disallows) | maintenance (2.29: the portal served its maintenance notice) |
                 unsupported (no open organisation list) | not_run
most_extended  [{id, portal, state, org, title, sector, extensions, days_slipped, closing_original, closing_current,
                 project}]   top 20 by extensions, then days slipped
files          { state: "tenders/{slug}.json" }

tenders/<state-slug>.json  { contract_version, generated_at, today, state, slug, count, last_read, outage (2.29), split,
                             districts: [{name, slug, tenders, live, extended, file?, bytes?}],
                             rows: [row] }      newest first; rows is [] when split (then each district has a file)
tenders/<state-slug>/<district-slug>.json   (split states only)
                           { contract_version, generated_at, today, state, last_read, outage (2.29: the state's),
                             state_slug, district, slug, count, rows }
                           district null / slug "district-unknown": rows whose district is not known
row = {
  id                 URL-safe and stable: portal key + the portal's Tender ID ("rj-2026-cepwd-605686-1";
                     CPPP: "cppp-2026-nhai-283507-1")
  tender_id, ref     the portal's Tender ID and the tender reference number, as published
  portal             index.portals[].key; besides CPPP / GePNIC portal keys, a metro corporation's own tender page
                     (2.9): gmrc (GMRC, Ahmedabad / Gandhinagar / Surat), punemetro (Maha-Metro, Pune); their `url`
                     is the corporation's live tenders page; and an agency's own list or portal
                     (config/state_tender_pages.toml): cgpwd, apcrda, nhai_web, nhidcl_web, nhsrcl_web, rvnl_web,
                     kride_web, rites_web, kppp, and since 2.45 cmrl_web (CMRL's notices inviting tenders), hridc_web
                     (HRIDC, Haryana Orbital Rail Corridor), brpnnl_web (Bihar's bridge corporation, its list's first
                     page), msrdc_web (MSRDC, Maharashtra, its list's first page); and (2.45) freetender: rows read from FreeTender's open data, each with `aggregator`
  org                the organisation (for an umbrella org such as "Haryana Government", the department)
  title
  sector             road | bridge | metro | rail | other_transport
  kind               works | consultancy | om (operation and maintenance, tolling, routine maintenance) | supply | other
  mode               EPC | HAM | BOT | DBFOT | TOT | consultancy | item_rate | percentage | lump_sum | fixed_rate | ... | other
  state, district    district is null when the location, title or division does not name one
  published          date
  closing_original   bid due date as first published (corrigendum history), "YYYY-MM-DDTHH:MM"
  closing_current    the current bid due date
  extensions         deadline extensions; null when not verified (see extensions_basis)
  extensions_basis   history (from the corrigendum history: exact) | none_listed (no date corrigendum: 0) |
                     diff (seen by the daily crawl) | detail_titles (a date corrigendum is listed but its history is
                     not fetched yet: count unknown, `corrigenda_seen` is the number in its title) | null (detail not
                     fetched yet)
  corrigenda_seen    see above
  days_slipped       closing_current − closing_original, in days (null when not known)
  est_cost_inr, est_cost_cr   estimated cost (whole rupees / ₹ crore), null when not published and not derivable
  est_cost_is_estimate   false: the published Tender Value; true: derived from the EMD with the median EMD / value
                     ratio of tenders of the same portal, organisation and contract mode (show as "≈ … (estimate)")
  est_cost_basis     tender_value | emd_derived | null
  status             live | closed: live while the source lists it and its closing date has not passed on the run date
                     (`today`; no closing date: published in the last 90 days); closed otherwise: bids closed (the
                     closing date passed, whatever the source last said: the site says "Bids closed <date>"), or it
                     left the live list (closed, cancelled or under evaluation; results are not public) (2.38)
  project            the citizen project id (projects/<id>.json) the tender is linked to, or null
  url                the portal's public "Tenders by Organisation" page (GePNIC links only work inside one session); a
                     FreeTender row's: its notice page on freetender.net (it links the portal's notice)
  aggregator         (2.45, only on rows read from FreeTender's open data) { name ("FreeTender"), site
                     ("https://freetender.net"), licence ("CC BY 4.0"), licence_url, credit, page (the notice page there),
                     origin (the portal it read the notice from, as we name it), read (the day we last read the file that
                     holds it), checked (false: we could not check it against the portal, which shows us a captcha),
                     corrigenda (whether its closing dates follow the portals' corrigenda: false) }. Show it on the row:
                     "Via FreeTender (freetender.net, CC BY 4.0), read from <origin>; not checked against the portal",
                     linked; past its closing date say "closing date passed, per FreeTender as last read on <read>",
                     never "bids closed", while `corrigenda` is false
}
```

How the fields are made: `sector` from the title (metro words; a building named before any transport word means not
transport; bridge / ROB / flyover; rail; road words; bus terminals, ropeways, parking), then the detail page's
Product Category, then the organisation's mandate (NHAI: road; a metro corporation: metro). `state`: the portal's for
state portals; for central portals a state named in the title or location, else the pincode (not a head office's),
else a district name. `district`: a district (or a town unique within the state) named in the location, the title or
the division. `project`: NHAI / MoRTH / NHIDCL tenders are matched to registry projects by NH number, chainage
overlap, place names, state and length (accepted at a score of 0.6 or more, clearly ahead of the runner-up), plus the
tenders the tracker links to its deep-tracked projects.

## Tender details (2.22)

`tenders/d/<id>.json`, one file per listed tender (every row of the `tenders/<state>.json` files: transport, live or
closed in the last 60 days; `tender_detail.py`). Served from R2 at `/data/tenders/d/<id>.json` (`docs/r2.md`); read by
a tender row's Details toggle and by `/tenders/t/?id=<id>`. `tenders/index.json` gains `files.detail`
("tenders/d/{id}.json") and `details` (the count).

```
v            shape version (1): changes only with the shape, never with the day
id, tender_id, ref, portal, url (the portal's organisation page), page (a metro corporation's tender page, or the
             agency's own list or tender page, https)
source       "gepnic" | "cppp" | "metro" | "site" (an agency's own list or portal: config/state_tender_pages.toml) |
             "aggregator" (2.45: FreeTender's open data; `page` is its notice page; no documents)
aggregator   (2.45, source "aggregator" only) the row's `aggregator` without `read` (the file stays stable day to day)
title        as in the row (private names withheld); work: the published work description when it differs
org, org_chain [the organisation's units, top first], sector, kind
dates        {published, docs_from, docs_to, prebid, clar_from, clar_to, bids_from, bids_to, open}: ISO dates or
             date-times as the portal gives them (IST), absent when not given
places       {prebid_place, open_place}
closing_original   the first bid deadline when it moved
moves        [{no (corrigendum), on (its publication), <date key>: [from, to], ...}]: the dates each Date
             corrigendum moved, the last 30
corrigenda   [{no, title, type}] as the detail page lists them
money        {value (published: CPPP "Tender Value", an agency list's estimate, or a metro / agency NIT's approximate
             cost; never the EMD-derived estimate, which moves with every crawl: the row has it), value_basis
             (tender_value | approx_cost: the NIT's approximate cost of work), emd (the portal's, the agency list's or
             its NIT's bid security), emd_pct, emd_exempt, fee, fee_exempt, processing_fee}: rupees; absent when not
             given
terms        {tender_type, contract, form, category, product, sub_category, period_days, validity_days, covers,
             tenderer_class}
where        {location, district, state, office (the inviting office's address), office_pin}
docs         [{name, desc, kb}] from "NIT Document" / "Work Item Documents" (names and sizes only: they download on
             the portal behind a captcha), or, for a metro corporation and (2.45) an agency's own list, [{name, url
             (https, on its own website), kb}]; docs_more: how many past the first 40; docs_public: true when the urls
             are direct links
project      null | {id, name}: the linked project (the row's `project`)
```

Never in a file: raw_fields, the inviting officer's name ("Name"), "EMD / Fee Payable To / At", bank and instrument
lists, any string with an e-mail address or a phone number (dropped), the bidders and prices (behind a captcha on
the portal; not read). Free text (work, location, document descriptions, corrigendum titles) goes through
title_mask.mask, names.redact_people and a piece-by-piece person check (two to four words with a name word, no place
or office word, and names.reads_as_person agrees: "from Rajesh Patel to Jetpura" -> "from [name withheld] to
Jetpura"); office addresses and meeting places keep their place names. No "today", no days left, no snapshot or
generation date: a file changes only when its tender does.

### Served per-project files (2.22)

`projects/<id>.json` and `rail/projects/<id>.json` are written in full (the build reads them), but the copies served
at `/data/projects/<id>.json` and `/data/rail/projects/<id>.json` leave out what changes with the day
(`app/scripts/stable-cards.mjs`): `source.snapshot_date` and `source.last_seen` (the day is `index.json`
`freshness.nhai_datalake.last_snapshot_date`), `observed_on` / `as_of` / `date` stamps equal to the export's day,
`story`, `plain`, `late_by_days` / `late_text` (from `scheduled_completion`) and any text printing the day's date.

## Rail (2.3, first exported in 2.5)

`rail/index.json` is the entry point (also `index.files.rail`). Rail projects are a separate registry from NHAI's:
Indian Railways capacity works (new lines, doubling, 3rd / 4th / 5th-6th lines, gauge conversion, bypasses, a few
rail bridges), the Dedicated Freight Corridors (`dfc`) and the Mumbai–Ahmedabad High Speed Rail (`hsr`). Station
redevelopment, electrification-only works, metro and RRTS are not in this section. Built by `tracker rail run`
(daily) from PIB Cabinet / CCEA releases, Lok Sabha answers of the Ministry of Railways (their state- and zone-wise
project tables), NHSRCL, RVNL, IRCON and K-RIDE pages. Every shown fact has a source document, and the quote it was
read from is checked word for word against the stored text (`quote_verified`).

Ids: `rail-<zone>-<slug>` (`zone` is the Indian Railways zone code named by a source, e.g. `scr`, `ecr`, or `ir` when
none is published; the id never changes once given), `hsr-nhsrcl-mumbai-ahmedabad-hsr`,
`dfc-dfccil-western-dfc`, `dfc-dfccil-eastern-dfc`. Agencies: `rail` (Indian Railways), `hsr` (NHSRCL), `dfc` (DFCCIL).

Status (`status`, labels `rail.status.<key>` in `strings.en.json`), in this order:

| key | label | when |
|---|---|---|
| `announced` | Announced, not approved | announced by the government (Budget speech / PIB / Parliament); not sanctioned (2.14) |
| `dpr` | Project report being prepared | an official source says the DPR is being prepared / not finalised; not sanctioned (2.14) |
| `sanctioned` | Sanctioned, start of work not reported | approved by the Cabinet / CCEA; no later official source lists it as taken up |
| `sanctioned_not_started` | Sanctioned, work not started | an official source says work has not started (rare) |
| `under_construction` | Under construction | the newest Lok Sabha answer listing it puts it among projects "taken up" (or "under execution") |
| `partly_commissioned` | Partly commissioned | sections are reported commissioned (`facts.sections`, `commissioned_km`) |
| `commissioned` | Commissioned | the newest official list puts it among completed projects, or all its length is commissioned |
| `not_published` | Status not published | no official status (e.g. a project only on an agency's list) |

`announced` and `dpr` projects have no target and are never late: `late` and `late_by_days` are null, `late_text` is
`rail.late.not_approved`, and they are never counted in `index.late`.

High-speed corridors (2.14): besides the Mumbai–Ahmedabad HSR, the seven corridors of the Union Budget 2026-27
(`hsr-nhsrcl-mumbai-pune-hsr`, `-pune-hyderabad-`, `-hyderabad-bengaluru-`, `-hyderabad-chennai-`,
`-chennai-bengaluru-`, `-delhi-varanasi-`, `-varanasi-siliguri-hsr`) and four from the earlier official DPR list
(`-delhi-ahmedabad-`, `-delhi-amritsar-`, `-mumbai-nagpur-`, `-varanasi-howrah-hsr`). Their facts come from PIB
releases and Lok Sabha answers (corridor lists, "DPR ... being prepared", "None of the above corridor is sanctioned")
and sourced corrections (the Budget speech). No length or cost per corridor is published: `length_km` is null except
Delhi–Varanasi's tentative "about 800 km" (`facts.length_tentative: true`); `plain.cost.estimate_combined` =
{km, cost_cr, n, source, url, as_of, quote} is the seven corridors' combined figure, never one corridor's cost. Their
lines are straight segments through the places the official lists name (`approximate: true`).

`card.status.story` is a sentence such as "Under construction — 46 of 309 km done", "Partly commissioned — 125 of
309 km open" or, for the HSR, piers / girders / track bed km. Late: `late` is true when the project is not
commissioned and the official target has passed; the target is the PIB one ("to be completed by 2029-30" = end of
March 2030; "in 5 years" = approval month + 5 years). `late_by_days` counts from the end of the target month. Always
show `late_caveat` ("against the target in the PIB press release of …; a revised target may have been set since").

```
rail/index.json
contract_version, generated_at, today
freshness    { last_snapshot_date, first_snapshot_date, snapshot_days, text }
totals       { projects, by_agency {rail, hsr, dfc}, by_status {<status>: n}, by_kind {<kind>: n},
               by_cat {rail, fast}, by_cat_drawn {rail, fast} (2.7: all / with a route) }
late         { count, median_days, with_target, caveat_key }
costs        { with_sanctioned, with_latest, with_revision, revised_up, median_revision_pct }
geometry     { exact, approximate, none }
statuses [{key, label}]   kinds [{key, label}]   agencies [{key, label, long_label, projects}]
states       [{name, slug, projects, by_status, by_kind, late}]   a project counts in every state it falls fully or partly in
sources      [{key, label, status (works | partial | blocked | gated | not_built | not_used), note, documents, last_fetched}]
files        {projects_min, project, geo {path, bytes, features, exact, approximate, tolerance_deg, decimals, attribution}, strings}
attribution  [str]   credits to show with rail lines: "© OpenStreetMap contributors (ODbL 1.0)" when any line or station
                     comes from OSM, "GeoNames (CC BY 4.0)" when station points come from GeoNames (also on geo/rail.geojson)

rail/projects.min.json: { contract_version, generated_at, count, rows: [ row ] }
row = { id, agency, name, kind, status, late_by_days, state, states, districts, zone, length_km,
        cost_cr (latest official cost, else the sanctioned one), sanctioned_cr, latest_cr, revision_pct,
        revision_comparable, target_completion, commissioned_km, progress_pct, sanction_date, executing_agency,
        lon, lat, bbox, route ("exact" | "approximate" | null), approximate (bool | null), dq,
        cat ("rail" | "fast", 2.7), ms (2.14: {mode, reached, next, done, known, total} | null) }
```

`kind`: `new_line`, `doubling`, `third_line`, `fourth_line`, `third_fourth_line`, `fifth_sixth_line`, `multitracking`,
`gauge_conversion`, `semi_high_speed`, `high_speed`, `freight_corridor`, `bridge`, `bypass`, `unknown` (labels
`rail.kind.<kind>`).

`rail/projects/<id>.json` has the NHAI card's keys (`status`, `data_quality`, `plain {what, where, who, cost, when}`,
`facts`, `history`, `events`, `geometry`, `centroid`, `bbox`, `source`, `linked_project` = null) plus:

```
facts          { kind, kind_label, length_km, zone, executing_agency, approving_body, sanction_date,
                 sanctioned_cost_cr, latest_cost_cr, latest_cost_as_of, target_completion, commissioned_km,
                 progress_pct, sections [{name, km, status, status_raw, as_of, source, url}],
                 progress_items {<item>: {km, as_of, source, url, quote}}, states_partly, aliases, status_key }
plain.cost     {key, params, text, lines [...], cost_cr, sanctioned_cr, latest_cr,
                revision {delta_cr, pct, comparable, note} | null, combined_cr}
sources        [{source, label, kind (official | news | config | community), url, title, date,
                 facts [{field, value, quote, quote_verified, scope ("project" | "combined" | "release"), unverified}]}]
cost_lineage   [{kind, cost_cr, amount_inr, basis, as_of, source, source_label, source_url, evidence, scope_note,
                 combined, header, list, quote_verified}]        every cost figure, oldest first
geometry_info  { approximate (bool | null), method ("osm_ways" | "station_line"), source, licence, stations [...],
                 text, attribution }
```

Costs: `sanctioned_cr` is the Cabinet / CCEA figure for that project alone. When PIB gave only one total for several
projects approved together, it appears as `plain.cost.combined_cr` / a `combined` lineage row and is **never**
attributed to one project. `latest_cr` is the newest figure in a Lok Sabha answer (column "Cost"); `revision` compares
it with `sanctioned_cr` only when the latest figure is newer and differs by at least ₹1 crore and 0.5%. Cabinet
releases often give the completion cost (with escalation) while Lok Sabha tables list the cost estimate, so only an
increase is a like-for-like revision: `revision.comparable` is true for increases; a decrease comes with
`comparable: false` and `note` (min rows: `revision_comparable`). `index.costs.with_revision` counts increases only.

Map: `geo/rail.geojson` feature properties `{ id, name, status, late (1 | 0 | null), agency, kind, cat, approximate }`
(`cat` 2.7: "fast" for the HSR and semi-high-speed projects, else "rail").
`approximate: true` lines are straight segments through the stations named in the project (station points from
OpenStreetMap, or the GeoNames station list when Overpass is unavailable) and must be drawn as approximate (e.g.
dashed) with the text `rail.geometry.approximate`; they are not the alignment. A project whose stations cannot be
placed consistently with its published length has no line (`route: null`). No boundary is ever taken from OSM.

## Milestones (2.14)

Rail project cards (`rail/projects/<id>.json`) and metro / RRTS line cards (`metro/lines/<id>.json`) carry
`milestones`, where the project stands step by step (model: src/infra_tracker/milestones.py, docs/milestones.md):

```
milestones  { model (1), mode ("rail" | "hsr" | "metro"), next (step key | null), reached (step key | null),
              counts {done, partial, not_yet, unknown},
              steps [{ key, label, state ("done" | "partial" | "not_yet" | "unknown"), state_label, date, date_kind,
                       figure, unit, figure_text, note, source, source_label, url, quote, quote_verified,
                       tier ("official" | "curated" | "specialist" | "derived" | "news" | "community"),
                       basis ("source" | "implied" | "none"), implied_by (step key | null),
                       items (tenders / awarded only, else null), count }] }
```

Steps, in order: `rail` announced, survey, dpr, sanction, land, tenders, awarded, works, sections_open; `hsr`
announced, survey, dpr, dpr_approved, sanction, land, clearances, tenders, awarded, works, sections_open; `metro`
announced, dpr, state_approval, sanction (central approval), land, tenders, awarded, works, sections_open. Labels:
`ms.step.<key>` (`ms.<mode>.step.<key>` first when present), states `ms.state.<state>` ("Done", "Under way", "Not
yet", "Not known"). A step with no evidence is `unknown` and must be shown as "not known", never hidden.
`basis: "implied"` = filled from a neighbouring step (a sanction implies the DPR; "no sanction yet" implies no works):
show "must have happened (no date published)" + that step's source, no date of its own. `next` is the first step not
done, skipping unknown steps before `reached` (kept for the counts). `badge` ({key, kind} | null) is the one step a
page marks: kind "now" = the furthest step under way at or after `reached` (on a corridor roll-up: the first step some
packages are still in); kind "next" = nothing under way, the first later step a source says has not happened; never
an `unknown` step. Rail cards: `facts.expected_opening` ({date, as_of, source, source_label, url, quote} | null) is an
official "first trains expected" date, set only when no `target_completion` is published; `plain.where.note` says
when the states were worked out from a mapped (not approximate) route. Done and partial steps always have a `url` except tier `derived` (our tender links, whose `items`
are the tenders). Land acquisition is only ever an aggregate official figure.
`items`: tenders `[{tender_id, title, org, kind, published_at, closing_at, status, value_cr, url (null: portal links
are session-bound)}]`; awards `[{title, contractor, value_cr, date, url}]`.
Min rows: `ms` = {mode, reached, next, done, known (steps not unknown), total}. Index: `milestones` =
{<mode>: {steps, projects, reached {<step | "none">: n}, next {<step | "none">: n}}} (rail; metro has its own shape).

## Metro and RRTS (2.4)

One card per metro line or corridor (city lines, sanctioned extensions and new corridors) and per Namo Bharat (RRTS)
corridor: 106 today, in 25 cities (27 systems). Entry point `metro/index.json` (also `index.files.metro`). Every figure shown comes
from an official source (PIB release, a Parliament answer, the metro corporation's site) or a news report, with the
exact words it was read from, checked against the stored copy of that source. Figures found only on Wikipedia or
OpenStreetMap are listed under `metro.unverified` and never used in the plain text. Built daily by
`tracker metro daily` (snapshot), written by `tracker citizen-export`.

Ids: `metro-<line id>` / `rrts-<line id>` (e.g. `metro-bmrcl-pink-line`, `rrts-ncrtc-delhi-meerut`); the card is
`metro/lines/<id>.json`. Tender rows (`tenders/…`) whose `project` starts with `metro-` / `rrts-` point to these cards.

Status (`status.key`, labels `metro.status.<key>`), in this order:

| key | label | when |
|---|---|---|
| `awaiting_approval` | Proposed, awaiting approval | an official source says so |
| `approved_not_started` | Approved, construction not started | sanctioned (or "preliminary works under progress"), no construction progress reported |
| `under_construction` | Under construction | physical progress > 0 reported, nothing open yet |
| `partly_open` | Partly open — X of Y km running | a section opened (dated opening, or km operational); `label_long` gives X of Y when both are known, else says the extent is not confirmed |
| `fully_open` | Fully open | the open length reaches the line's length, or an official statement says so |
| `on_hold` | On hold | an official source says paused / dropped |
| `not_confirmed` | Status not confirmed … | no official or news record yet (data_quality `osm_in_service` when OpenStreetMap shows the line running) |

Late: for `approved_not_started`, `under_construction` and `partly_open`, `late_by_days` = today − the latest
official target date (month-only targets count to the month's end; a target derived from "completed in N years" of
a Cabinet release is marked `raw.target_derived`). Always show `late_caveat` with it.

```
metro/index.json
contract_version, generated_at, today
freshness   { last_snapshot_date, first_snapshot_date, snapshot_days, osm {fetched_at, osm_base, sha256}, text }
totals      { lines, by_kind {metro, rrts}, by_status {<key>: n}, by_cat {metro, fast},
              by_cat_drawn {metro, fast} (2.7: all / with a route other than "none") }
late        { count, median_days, caveat_key, caveat }
coverage    { lines, sanction_date, sanction_cost, revised_cost, target_date, progress, length, stations,
              geometry {osm, approximate, none} }          lines with each kind of sourced figure
statuses [{key, label}]   cities [{city, state, lines, by_status, late, open_km}]
systems  [{key, name, city, state, corp, corp_long, kind, lines, by_status}]
sources  [{key, status, detail, checked_at, documents, facts, verified_facts}]   metro_pib | metro_sansad | metro_corp |
          metro_news | metro_osm | metro_wiki | metro_corp_tenders (2.9: the awarded-tenders pages)
geometry { licence "ODbL-1.0", licence_url, attribution "© OpenStreetMap contributors", source_url, note }
files    { lines_min, card ("metro/lines/{id}.json"), geo {lines {path, bytes}, stations {path, bytes}},
           awards ("metro/awards.json", 2.9) }      totals also gain awards (2.9: rows in metro/awards.json)

metro/lines.min.json  { contract_version, generated_at, count, rows: [row] }
row = { id, agency ("metro" | "rrts"), system, city, state, name, corp, status, status_text (label_long),
        open_km, length_km, stations, late_by_days, target (YYYY-MM or YYYY-MM-DD), cost_cr,
        cost_scope ("line" | "project": the figure covers the whole sanctioned project, not this line alone),
        progress_pct, lon, lat, bbox, route ("osm" | "approximate" | "corridor" | "none"), dq, parent (line id of the line this
        extends, or null), verified (false = status not confirmed), cat ("metro" | "fast" = RRTS, 2.7) }
```

`metro/lines/<id>.json` has the same top-level keys as `projects/<id>.json` (`contract_version, id, registry_id,
agency, agency_label, agency_long, native_id, name, package_name, description, status, data_quality, plain, facts,
history, events, geometry, centroid, bbox, raw, source, linked_project`), plus `metro`:

```
status        + source {source, tier, url, title, date, as_of, quote, extractor, fact_id}: what the status rests on
plain.what    {key, params, text, source, type?}         "Metro line, 32 km long" (+ "Built elevated and underground")
plain.where   {key, params, text, city, state, ...}
plain.who     {key, params, text, corp, corp_long, funding {lenders [JICA | ADB | AIIB | EIB | NDB | KfW | AFD |
               World Bank], notes, sources}, lines [{key, params, text}]}
plain.cost    {key, params, text, cost_cr, amount_inr, basis, scope, project, source, revision {text, cost_cr, pct,
               source} | null, lineage [{cost_cr, amount_inr, kind, basis_text, as_of, source, vs_first {delta_cr, pct},
               repeated_in}]}       kind: sanctioned | completion | revised | anticipated | unspecified ("as reported")
plain.when    {sanctioned [dates], first_opened, scheduled_completion, progress_pct, progress_as_of,
               lines [{key, params, text, source}]}      every line carries its source
facts         {length_km, stations, open_km, construction_type, city, state, system, corp, parent, termini,
               progress_pct, progress_as_of, target, sanctioned [dates]}
history       as for highway cards; fields: name, length_km, stations, status_key, open_km,
               scheduled_completion_date, sanction_date, cost_inr, cost_scope, physical_pct, progress_as_of,
               construction_type, funding, opened, route
events        registry_status_changed, scheduled_completion_changed (extra.delta_days), registry_cost_changed,
               progress_reported, metro_section_opened, metro_sanctioned, registry_listed / _delisted / _relisted;
               source_url = the source of the new value
raw           the resolved record: every figure with its source, sanctions, cost, target history, dq, unverified
source        {key "metro", label, url (first source), snapshot_date, first_seen, last_seen, record_updated,
               sources [{source, tier, url, title, date}]}
metro {
  system, system_name, city, kind, parent
  sections        [{date | null, fy ("2018-19") | null, from, to, km, source, also_in?}]   openings
  projects        [{key, name, lines, sanctioned [{date, body, source}], length_km, stations, cost_lineage,
                    progress_pct, progress_as_of, targets, completion_period_years, operational_km, status,
                    funding, construction_type, conflicts {length_km | cost: [values]}}]   the sanctioned packages
                    this line belongs to (Parliament and PIB report on these, not on lines)
  target_history  [{date, text, basis ("sanction": the date in the sanction order | "stated"), stated_on,
                    restated_on?, moved_by_days, source, repeated_in}]   a later document with a later date = a slip
  stations        [{id ("osm:node/…"), name, name_hi, status (open | construction), lon, lat}]   OpenStreetMap
  route           {status, label, source (osm_route | osm_construction | corridor), osm_ids, length_km, licence,
                   attribution, osm_data_as_of, corridor?}   status "corridor": a line OpenStreetMap does not map, drawn
                   from data/corridors/ (corridor_lines.py); corridor {official [[[lon, lat]]] (the agency's tender
                   drawings: solid), estimate [[[lon, lat]]] (our estimate from the stations it names: dashed), agency,
                   official_km, sources, files}; 2.40, a line mapped station by station (corridor_mapped.py) adds
                   track [[[lon, lat]]] (finished track as OpenStreetMap maps it: solid), osm (its works or proposal as
                   OpenStreetMap contributors map them: dashed), stations [{name (from the official document the spec
                   cites), lon, lat, conf ("official" agency coordinates | "osm" an OpenStreetMap station node | "estimate"),
                   km (chainage along the drawn line), x [lines it meets: an interchange], pos (where the position comes
                   from)}] in official order, marks [{id, kind "ramp" | "depot", name, lon, lat, km, on_line}],
                   packages [{code, title, from, to, km (as drawn), record_km (our package record's length), contractor,
                   stations [names], kind, bbox, ends [[lon, lat], [lon, lat]], parts}] and context (the path of
                   metro/context/<line>.json: {bbox, roads [[class 0 trunk … 3 tertiary, name, [[lon, lat]]]],
                   places [[name, rank 0-2, lon, lat]], attribution, source, made_at}, OpenStreetMap, ODbL);
                   2.41 (style v2): the context also has roads_minor [[4, name, [[lon, lat]]]] (streets near the
                   line), areas [["green" | "water", [ring [[lon, lat]]]]], waterways [[name, [[lon, lat]]]],
                   landmarks [[kind hospital | worship | education | sight | mall | bus | rail | airport, name, local
                   name, lon, lat, weight]], local_names {places {name: local name}}, lang, metro {lines [[colour,
                   name, [[lon, lat]]]], stations [[name, lon, lat]]} (the running lines around) and level (0-4: how
                   much was trimmed to keep the file near 150 KB gzipped); a corridor drawn package by package gains
                   stations (conf as above) and context; pictures {package code: "metro/pictures/<line>-<package>.png"}
                   (one picture per contract package, PNG, OpenStreetMap ODbL)
  unverified      [{field, value, source, note}]          Wikipedia / OSM only: not shown as fact
  awards          [award] (2.9)   contracts on this line, newest first (see "Metro contract awards (2.9)")
  awards_wider    {project, system} (2.9)   how many more awards are recorded for the line's whole project(s) and
                  its whole system (they are in metro/awards.json, not here)
}
```

### 2.33: metro open length, status, targets, costs

- `metro/index.json` `cities[]` gain `open_km_approx` (km of `open_km` measured on an OpenStreetMap route, or stated
  only by news; the site says "about N km running") and `open_unknown` (running lines with no length and no open
  figure anywhere; they add nothing to `open_km`). `open_km` is the sum of the running lines' `open_km`.
- `metro/lines.min.json` rows and line cards `facts` gain `open_basis`: `length` (a fully open line's whole length),
  `sections` (the sections a source says opened), `figure` (an operational length a source states), `osm` (measured
  on the map), or null; and `open_tier` (`official` | `news` | `osm`: who states the open length). A fully open
  line's `open_km` is its length.
- Line cards `raw` gain `target_tier` (`official` | `report` | `news`: a news-only date is shown, never counted late),
  `status_since` (the day a source says the status began) and `suspended_km` (a line on hold after services were
  suspended: the length that ran).
- A fully open line's card and row carry no `progress_pct` / `target` (the history keeps them).
- `facts.progress_part` on cards and `progress_part` on rows name the part a work-done figure covers when it is not the
  whole line (Line 5: "Phase I (Thane–Bhiwandi)"); the when-line key is `metro.when.progress_part`.
- `plain.cost` leads with the latest figure on record; `plain.cost.revision`, when the figure changed, now holds the
  first figure (key `metro.cost.first`, `first: true`). Cost scope `part`: an extension's cost ("for X only, a part of
  this line").
- `metro_section_opened` events are openings a source dates (extra `opening`, `section`, `km`); line cards list no
  target change made by source precedence (an official date in place of a news one; history text
  `metro.hist.target_source`) nor a news-only move while an official date leads.
- New status in use: `on_hold` for a line whose operator says services are suspended.

### Metro contract awards (2.9)

Read daily from the metro corporations' own awarded-tenders pages (`tracker metro tenders-crawl`; today GMRC, Pune
Metro and CMRL), one row per award as the page prints it. Each is an official fact whose quote (the table row) was
found in the stored copy of the page. The row is put on a **line** when its work or project names exactly one line, on
a **project** when it names a sanctioned phase (e.g. "Ahmedabad Metro Rail O&M Phase – 1"), else on the **system**
(depot, O&M, housekeeping, legal, works of corridors the catalogue does not hold yet). Contractors that are
individuals are given as "individual (name not stored)".

```
metro/awards.json  { contract_version, generated_at, today, count,
                     cities [{city, count}], sources [{url, title, read_on, corp, rows, with_value}], rows [award] }
award = {
  id            stable fact id
  date          award / work-order / LOA date (ISO), or null (some archive tables print none)
  date_kind     the page's column name for that date ("Work Order Date", "LOA Date", "Contract Awarded Date")
  contractor    as published (joint ventures and lots kept)
  what          the work, as published (cut at 200 characters)
  value_inr, value_cr   the awarded value, or null: GMRC publishes none
  value_basis   what the value covers, from the page ("Awarded Contract Value (Including GST)", "Awarded Amount",
                "awarded value (Including Provisional Sum & Including GST)"); null without a value
  incl_gst      true | false | null (not stated)
  ref_no        the tender number
  scope         line | project | system;  line (card id, e.g. "metro-gmrc-ahd-blue-line") | null;
                project (catalogue key) | null, project_name, project_as_written (the page's project column)
  system, system_name, city (= metro/index.json cities[].city), corp
  source        {source "corp_tenders", tier "official", url (the awarded-tenders page), title, date (last read),
                 fact_id}
}
```

Never add values across rows with different `value_basis`. An award whose tender number matches a tender held in
`tenders/` also appears there as that tender's `contract_awarded` event (backend only today).

2.13: each award row also has `lines` (card ids it is attached to: the lines of its package, else the one line the row
names, else `[]`) and `package` (`{id, code, kind}` when the award is a line package, else null). `line` and `scope`
keep their 2.9 meaning (what the row itself names).

### Metro contract packages (2.13)

The contracts that build or equip a line, derived (nothing new is fetched) from the award rows above and from the
metro corporations' tenders: their own tender pages and the CPPP / state-portal tenders linked to a line.

A row is a package only when its work is **civil** (viaduct, stations, tunnels), a **depot**, **track**, **systems**
(signalling, telecom, fare collection, traction and power, E&M, lifts and escalators, platform doors) or
**rolling_stock**. Supplies, rate contracts, AMC, housekeeping, operation and maintenance, security, licensing,
advertising, consultancy, surveys, soil investigation, utility shifting and the like are never packages: they stay in
`metro/awards.json` / `tenders/` at corporation level.

Lines: the lines the text names by corridor words or reference-number codes, plus lines of which it names two or more
stations (OpenStreetMap station names; one station of another line is an interchange, not a second line). A package
that names only a sanctioned phase ("Ahmedabad Metro Rail Project Phase – 2") is on every line of that project
(`scope: "project"`: usual for systems and trains; show it as shared, never split its value). One that names neither
has `lines: []` (`scope: "system"`) and is on no card.

```
metro/packages.json   { contract_version, generated_at, today, count, kinds, statuses, by_status {status: n},
                        unattached (packages on no line), by_line {card id: [package id]}, rows [package] }
metro/lines/<id>.json metro.packages [package]   (the packages whose `lines` hold this card; newest first)
metro/lines.min.json  rows[].packages            (count)

package = {
  id            "award:<award id>" | "tender:<tender id>"
  code          package code as the corporation writes it ("CS1", "C3", "PKG-4A", "STNS+VDCT-5", "DC-02") | null
                (then `ref_no` names it)
  kind          civil | depot | track | systems | rolling_stock;  kind_label (plain)
  status        awarded | tendered (tender open) | tender_closed (no longer listed, no award published);  status_label
  title         the work, as published (cut at 240 characters);  ref_no  the tender number
  contractor    as published | null (not awarded yet)
  award_date, award_date_kind   as in the award row | null
  value_inr, value_cr           the awarded value, or the tender's published estimate | null (GMRC publishes no
                                awarded values)
  value_kind    "awarded" | "estimate" | null;  incl_gst;  value_note (the page's words for an estimate)
  published_at, closing_at      of the tender | null
  lines         [card id];  scope  line | project | system;  attached_by  corridor | stations | project | null
  system, system_name, city, corp, project (catalogue key | null), project_name
  award_id      id in metro/awards.json | null;  tender_id  id in tenders/ | null
  source        {source ("corp_tenders" or the tender portal key), tier "official", url, fact_id | null, date}
}
```

An award and the tender with the same reference number are one package (status awarded; the tender's id, dates and
estimate are kept when the award has none). Never add `value_cr` across `value_kind`s.

`target_passed` (2.13; `status.target_passed`, min rows `target_passed`): true when the target date shown is in the past
and the line is not fully open, whatever its status. `status.late_text` then says so for lines without a confirmed
status as well ("The target date … has passed; no official record of the opening or of a new date has been found
yet"); `late` / `late_by_days` keep their meaning (only set when the status and open extent are known).

Data quality (`data_quality.flags[].flag`): `conflicting` (official sources give different lengths or costs for the
project), `no_target` (under construction without an official target), `only_unverified`, `osm_in_service`.

`geo/metro.geojson`: one LineString / MultiLineString per line with a route, properties `{id, name, status, late,
agency, cat, system, city, route}`; `geo/metro-stations.geojson`: Point per station, properties `{name, name_hi, lines
[card ids], system, status, cat}` (`cat` 2.7: "fast" on RRTS lines and on stations served only by them; a station
shared with a metro line is "metro"). Both are derived from OpenStreetMap and licensed **ODbL** (credit "© OpenStreetMap
contributors"; foreign members `licence`, `attribution` on each FeatureCollection). No boundary comes from OSM. A line
with `route: "approximate"` is drawn from construction ways or covers much less / more than its official length;
`route: "none"` is not drawn.

## Corridors and enrichment (2.6)

Written by `src/infra_tracker/enrich_export.py` inside `tracker citizen-export`. Two things are added: **corridors**
(parent projects that roll up NHAI / MoRTH / NHIDCL packages, e.g. the four Ahmedabad–Dholera packages) and
**sourced facts** on every NHAI / MoRTH / NHIDCL card and every corridor card (events, cost figures, tenders,
reconciliation notes, a plain-language story). Nothing here ever changes a registry field: when a source disagrees
with NHAI's list, both are shown (`reconciliation`).

How corridors are formed (`source_rule` on each card says which rule made it): NHAI's own corridor code (UPC
`N/<programme><corridor>/…`, e.g. `N/01008` = Ahmedabad–Dholera, with NHAI's corridor name), renamed / merged /
split by `config/corridors.toml`, plus **sections** (child corridors) of packages that share a name stem once package
markers (Pkg / Package / Section / Phase I–XX or 1–99, any hyphen or spacing) and km ranges are removed (e.g. the
Vadodara–Mumbai Expressway inside the Delhi–Mumbai Expressway, or Sangariya–Rasisar inside the Amritsar–Jamnagar
Expressway), and MoRTH / NHIDCL packages of one state and NH with a shared stem. A package belongs to one most specific
corridor (`direct`) and to that corridor's ancestors.

### Road milestones (2.16)

The same `milestones` block as "Milestones (2.14)", mode `road` (src/infra_tracker/road_milestones.py). Steps, in
order: announced, dpr, sanction, land, clearances, tenders, awarded, works (label "Works started"), progress, opened,
completion_certificate.

- Highway cards (NHAI / MoRTH / NHIDCL): announced = the programme the record names; sanction = a sanction date
  (NHIDCL register, Parliament tables, PIB, curated) or the status "Balance for Award" (no date); tenders = linked
  construction tenders published before the award (tier `derived`, with `items`), re-tender / lowest-bid events;
  awarded = LoA date, award events, a named contractor ("Balance for Award" = `not_yet`); works = appointed date
  ("Awarded, Not Appointed" = `not_yet`); progress = physical % with its date; opened = opening events, NHAI's
  completed / PCOD list, "PCC issued" (a status before that = `not_yet`); completion_certificate = status
  `completed`. Events count only when curated or at confidence >= 0.8. A status-derived step has no `date`; its
  `note` quotes the status and the snapshot date. A contractor is shown (`figure_text`) only when the name has a
  company word.
- land and clearances are `unknown` unless a source states an aggregate figure: a Parliament table with "total land
  required" and "possession" columns in hectares, linked at score >= 0.85 ("318.97 of 321.92 ha"). Never land
  notices, 3A / 3D / 3G columns, plot or owner lists.
- Corridor cards: every step is counted over the works packages' own blocks (`milestones_packages` of them):
  `figure` = packages done, `count` = packages counted, `unit` "packages", `figure_text` "24 of 28 packages" /
  "all 28 packages", `note` "3 under way, 2 not known" / "implied by the later steps". All done = `done`, some done or
  under way = `partial`, none but some not yet = `not_yet`, none with evidence = `unknown`. No step is implied
  (`basis` is never "implied"). A corridor-level announcement / sanction event keeps its date; an opening event
  counts only once every works package is done.
- State expressways, state highways, city roads: the row's resolved facts (agency page, PIB, curated, each with its
  quote): approval, award / contractor, work start, progress %, actual completion (progress done), opening. A
  lender's loan dates are never an award or a start (only the board approval, as sanction). An agency row that names
  its stage ("Land Acquisition | 64%", "DPR | 22%") sets that step `partial` and nothing later.
- `index.json` `milestones.road` = {packages, by_agency {NHAI, MoRTH, NHIDCL}, corridors}, each {mode, projects,
  steps {<step>: {done, partial, not_yet, unknown}}, reached {…}, next {…}}; the sx / sh / cr indexes carry the same
  object as `milestones`.

### corridors.min.json

```
{ contract_version, count, rows: [ row ] }      top-level corridors first, then by number of packages
row = {
  id                "corridor-ahmedabad-dholera" (stable, URL-safe; the card is projects/<id>.json)
  name, aliases     display name and other names people use (search: match these before project names)
  search            lower-case name + aliases joined by spaces (for a simple substring search)
  kind              expressway | national_corridor | national_corridor_efficiency | economic_corridor | inter_corridor |
                    feeder_route | connectivity | other_economic_corridor | standalone | section | stem | corridor
                    (labels: strings `corridor.kind.<kind>`)
  parent            the parent corridor's id (sections only) | null;  children [id]
  states, nh        union over the packages (nh as NHAI publishes it, or the expressway number from config)
  packages          all member packages;  works_packages: construction packages (not O&M / study contracts; since
                    2.35 a corridor holding only O&M contracts has none: no status, length or cost from them, rollup
                    text `corridor.rollup.om_only`, never all_complete)
  by_status         {<status key>: n} over works packages;  late: under construction past NHAI's scheduled date
  all_complete      every works package `completed`;  rollup: the rollup sentence ("All 4 packages complete")
  length_km         sum of works packages' lengths (see the card's rollup.length_overlap);  cost_cr: sum of NHAI total
                    capital cost over works packages on the same basis (null when none publishes one)
  scheduled_first / scheduled_last   earliest / latest package scheduled completion in NHAI's data
  opened            earliest sourced opening (trial, opening to traffic or inauguration) of the whole corridor | null
  events_sourced, recon (bool: a reconciliation conflict), bbox, lon, lat
  ms                (2.16) {mode "road", reached, next, done, known, total} of the corridor's roll-up
  expressway        bool (2.7): this corridor or an ancestor has kind expressway or is on MoRTH's access-controlled
                    list as a whole (also on the corridor card); a corridor listed only in part is false, its packages
                    carry the flag
}
```

### projects/corridor-<slug>.json (corridor card)

```
contract_version, id, type "corridor", kind, kind_label, name, aliases, programme (NHAI phase: "Expressways", …),
upc_code ("N/01008"; several comma-separated when merged), nh, states, source_rule {source upc_code|config|name_stem, rule}
parent {id, name} | null;  children [{id, name, packages, rollup}]
packages [{ id (card id), name, package_label ("Pkg VIII"), package_no (8; Roman numerals converted), km_from, km_to,
            chain (main | spur: a "km … of Spur" range is on the spur's own chainage), role (works | om | study),
            direct (bool), section (the section corridor id it sits in, if any), status, status_label, late,
            late_by_days, scheduled_completion, length_km, cost_cr, states, route (NHAI geometry), route_approx,
            events_sourced, ms (2.16), work_class (2.22) }]   ordered main line before spur, by package number then km
            (a corridor card keeps every record; `work_class` is the record's own, "Stretch groups (2.22)")
rollup { packages, works_packages, other_packages, by_status, late, text, parts [{key, params, text}], all_complete,
         length_km, length_packages, length_overlap (bool: some packages' km ranges overlap; show
         `corridor.length_overlap`), cost_inr, cost_cr, cost_basis, cost_packages, cost_packages_missing,
         cost_bases_mixed, scheduled_first, scheduled_last }
length_km, cost {cost_cr, basis, packages, missing, mixed_bases}, scheduled_first, scheduled_last
geometry          MultiLineString: the union of the packages' NHAI routes (exact) | null
geometry_approx   MultiLineString of approximate segments for packages without a route | null — draw dashed and label
                  with geometry_approx_label ("Approximate route: not the real alignment")
bbox, centroid
events, costs, cost_summary, tenders, reconciliation, story, sources    as on project cards (below); corridor tenders
                  include those of its packages (`link.via` = the package card id)
milestones, milestones_packages   (2.16) the roll-up block and how many packages it counts ("Road milestones (2.16)")
source {key "nhai_dl", label, url, snapshot_date}
```

### Additions to projects/<id>.json (NHAI / MoRTH / NHIDCL cards)

```
corridor      null | { id, name, kind, chain [{id, name, kind}] (most specific first, then its parents),
                       package_label, package_no, km_from, km_to, chain_ref (main | spur), role, packages }
events[]      registry events as before, plus sourced events with event_type "enrich_<type>" and extra keys:
              type          sanction | foundation_stone | award | appointed_date | opened_trial | opened | inauguration |
                            completion | termination | retender | bid_l1 | cost_revision | status_under_construction
                            (bid_l1, 2.9: "declared L1" / "lowest bidder": a tender stage, never an award or opening;
                            title "Lowest bidder (L1) declared")
              date_kind     actual | planned | reported (a status stated as of the document date)
              date_basis    stated (the date is in the quote) | document_date (the source's own date, e.g. a same-day
                            release "PM inaugurates …") | curated
              scope         whole | section (corridor events about one named section);  section: its name
              curated       bool (from config/corrections.toml);  confidence 0–1;  extractor rule | llm | curated | tender
              quote         the source's words (copied from the stored text); quote_verified true when found verbatim
              sources       [{source pib|sansad|news|tender|curated, label, url, title?, doc_date?, quote?,
                              quote_verified?, extractor, note?}]   every source that reports the same event
              inherited_from  a corridor id: the corridor's own opening / inauguration / sanction, shown on its packages
              extra         {} for sourced events; curated (2.9): {claim, contractor? (string), period_months? (int)}
              promoted      (2.9) "official" | "corroborated" | absent: a checked AI / news finding that may feed the
                            story (confidence 0.85; rule in app/DESIGN.md "Evidence"); `sources` then lists every
                            corroborating outlet (corroborates: true). On a curated event: its sourced reports qualify too
              attached_from (2.9) {corridor, how (km | places), level (quote | section | document)}: a corridor event
                            copied onto this package because its words name the package's km range or end places;
                            place names alone keep confidence <= 0.7, km elsewhere in the document <= 0.75
costs[]       { id, cost_kind, basis, amount_inr, amount_cr, as_of_date, source (nhai_dl | pib | sansad | news | curated),
                source_label, source_url, evidence, scope_note (set: a combined figure, never compared), extractor,
                curated, confidence, note }        the first row is NHAI's total capital cost when published
cost_summary  { figures, registry (the NHAI row) | null, reported [costs other than NHAI's], comparisons [{a, b,
                comparable, a_amount_cr, b_amount_cr, delta_cr, pct, note}], note }
              comparable is true only when both figures state the same known basis and cover this project alone; only
              then may a difference be called an overrun
tenders[]     tender rows as in tenders/<state>.json (id, title, org, portal, status, published, closing_original,
              closing_current, extensions, days_slipped, est_cost_cr, …) + link {linker, score, reasons, via}
              linkers: nhai_registry, seed, corridors (tender -> corridor), corridor_packages (-> the package a corridor
              tender names by number, km range, end places or "starting point"), metro, rail, …
              2.12: the project's tender history, oldest first (by `date`; an undated contract by `listed_since`).
              Each entry also has:
              entry       tender (a tender we hold; the keys above + link) | award (a contract from NHAI's MIS award
                          lists that no tender of ours matches; title = the list's wording) | curated (an award or
                          lowest bid from config/corrections.toml; title = its claim)
              date        published (tender) | award date (LoA), else work start (award) | the event date (curated)
              work        new_road | widening | upgrade | concrete | structure | repair | maintenance | safety |
                          tolling | consultancy | supply | other  (tender_class.work_type; work_label in English)
              km          [from, to] | null   the km range the title states ("Km 60+000 to 105+000") on this
                          project's own NH (a range written next to another road is left out); never guessed
              award       null | {contractor, date (LoA), start (appointed date), amount_cr, source (nhai_mis |
                          curated), source_label, source_url, list, list_month, lowest_bid?}
              outcome     {key, date?, contractor?, amount_cr?}: open (bids due `date`) | bids_closed (2.38: the
                          closing `date` passed on the run date, whatever the source last said; no result
                          published) | closed (the source delisted it before its closing `date`, or gave none; no
                          result published) | awarded (contract signed `date` with `contractor`) | l1
                          (lowest bid, contract not signed yet) | retendered (put out to bid again: a later tender
                          for the same work, `date`) | to_award (on NHAI's "to be awarded" list; `date`: the
                          latest list month, YYYY-MM, that still shows it)
              sources     [{label, url}]   the tender portal, the NHAI MIS list PDF, the curated source
              listed_since  (award) the first NHAI list month (YYYY-MM) that shows the contract
              A tender reaches a project by its own score, or by the same-stretch rule: its km range overlaps the
              project's on the same NH (or both end places and the NH are named and the project shares its km
              range with another record): link.reasons then include "same stretch of road (km range or both end
              places)". Contracts from NHAI's lists reach every record of their stretch the same way.
reconciliation[] { kind, severity (conflict | info), text {key, params, text}, event, event_date, sources,
                   registry {status, label, raw, as_of} | {rollup, as_of}, note ("Both are shown; …") }
              kinds: opened_vs_registry, opened_trial_vs_registry, inauguration_vs_registry, completion_vs_registry
              (sourced while NHAI says not done), award_vs_registry, foundation_stone_vs_registry, termination_vs_registry
              (conflicts); done_opened_later, terminated_retender, terminated_bid_l1 (2.9) (info);
              corridor_opened_vs_packages (conflict),
              corridor_done_opened_later (info)
story[]       exactly 8 sections in this order, each {key, label, lines [{key, params, text, sources [{source, label,
              url}], gap?, reconciliation?}], gap (bool)}:
              what · where · status · when_ready · late · cost · happened · next
              A section with nothing sourced has one line `story.none` ("No public record found yet") with gap true —
              never omit a section. "late" says "opened N after the scheduled date" only when an opening date is
              sourced; otherwise the registry's late text, "not applicable yet", or "complete in NHAI's data; no
              sourced opening date".
sources       { <story key>: [{source, label, url}] }   the sources behind each story section
route_approx  null | { geometry (LineString, straight), method (corridor_chainage | corridor_sequence |
                endpoints_geonames), note (says how it was placed), confidence, label, attribution }
              only for cards without an NHAI route; never draw it like a real route
```

`projects.min.json` rows also carry `corridor` (most specific corridor id | null), `corridor_name`, `route_approx`
(bool), `events_sourced` (count), `recon` (bool: a reconciliation conflict), and (2.7, also on the card, see "Map
filter categories (2.7)") `expressway` (bool), `expressway_via` (the rule that made it one, or null) and
`expressway_unit` (what it counts as in "N expressways": a corridor id, or the package's own id, or null).

### geo/approx.geojson

FeatureCollection of approximate routes, properties `{id, name, status, late, agency, approx: true, method, corridor}`,
plus `x: 1` on expressway packages (2.7).
`corridor_chainage`: straight segment placed by km chainage between the neighbouring packages that have NHAI routes;
`corridor_sequence`: placed by package order and length between neighbours; `endpoints_geonames`: straight line between
the two end places named in the package (GeoNames, credit "Places: GeoNames (CC BY 4.0)"). Draw dashed, never as the
alignment.

### index.json additions

```
files.corridors       "corridors.min.json"
milestones.road       (2.16) step coverage of packages, per agency, and of corridors ("Road milestones (2.16)")
files.geo.approx      {path "geo/approx.geojson", features, note}
enrichment            { corridors, corridors_top_level, projects_with_sourced_events, entities_with_events_by_type
                        {<type>: n}, reconciliation {conflicts, by_kind}, approx_routes, news_plan {<bucket>: n},
                        last_runs [{kind, started_at, finished_at, stats}],
                        expressways (2.7) {rule, units, packages, with_route, by_via {<rule>: n},
                          groups [{id, name, kind ("package" for a standalone one), packages, with_route, via}]} }
```

Sources of sourced facts: PIB releases (MoRTH, PMO, Cabinet, CCEA and road-keyword searches, about the last 5 years),
Lok Sabha answers of MoRTH (LS 17–18, with their tables), news (Bing News RSS, GDELT) and curated corrections
(`config/corrections.toml`, each with source URLs). Strings: keys `corridor.*`, `route.approx.*`, `enrich.*`,
`recon.*`, `story.*` in `strings.en.json`.

## Map filter categories (2.7)

The national map filters on five categories; one rule per category lives in `src/infra_tracker/map_category.py` and
every exporter stamps it, so the home map, corridor overlays and any later reader filter the same way.

| category | what | flag |
|---|---|---|
| roads | NHAI / MoRTH / NHIDCL highway projects that are not expressways | highway feature without `x`; row `expressway: false` |
| expressways | access-controlled highway packages, by the first rule that holds (`expressway_via`): `corridor_kind` (its `corridor`, or an ancestor through `parent` in `corridors.min.json`, has `kind == "expressway"`), `official_list` (the corridor or an ancestor is on MoRTH's list of greenfield expressways / access-controlled corridors, `[[access_controlled]]` in `config/corridors.toml`, optionally narrowed by package-name patterns), `access_controlled_name` (the package's own name says "access controlled" / "access-controlled" / "access control", not "partial"), `expressway_name` (the package's own name is an expressway, not one it starts at, ends at, meets or runs along) | `x: 1` on features; `expressway: true`, `expressway_via`, `expressway_unit` on rows and cards |
| rail | Indian Railways line work (agency `rail`) and the Dedicated Freight Corridors (`dfc`) | `cat: "rail"` |
| metro | city metro lines (agency `metro`) | `cat: "metro"` |
| fast | fast trains: high-speed rail (agency `hsr`, kind `high_speed`), semi-high-speed (kind `semi_high_speed`) and the Namo Bharat RRTS (agency `rrts`) | `cat: "fast"` (rail and metro files) |

"Greenfield" alone never makes an expressway (greenfield bypasses are ordinary roads). The package's own name is the
part before the first landmark word ("from", "to", "junction", "connecting", "near", "ending", "before", "at", "on",
…): "Dwarka Expressway Pkg-III" is one, "4L Highway … ending before KMP Expressway" is not. MoRTH's list is Lok Sabha
Unstarred Q.3258 (12-Mar-2026), Annexure-I (35 corridors, 10,196 km); `config/corridors.toml` records which rows match
a corridor here and which do not. `expressway_unit` is the corridor that made the package one (its kind or the list),
else its top-level corridor, else the package itself; the map's chip counts distinct units as expressways.

On 09-Nov-2026: 52 expressways · 294 packages (179 with an NHAI route; by rule: corridor kind 107, MoRTH's list 137,
access-controlled name 45, expressway name 5), 1,515 other NHAI packages (roads); 843 rail (384 drawn), 100 metro (57
drawn), 3 fast trains (2 drawn: the Mumbai–Ahmedabad HSR and the Delhi–Meerut Namo Bharat; the Ahmedabad–Dholera
semi-high-speed line has no route yet).

2.15 adds two categories beside these five: `sh` (state highways, `geo/state_highways.geojson`, `cat: "sh"`) and
`city` (city road projects, `geo/city_roads.geojson`, `cat: "city"`); with the state expressways they form the "state &
city roads" grouping (`state-city/index.json`). Not yet on the map (no chip); data only.

## State-built expressways (2.8)

Expressways built by state agencies, not NHAI (NHAI's are in the NHAI Data Lake rows already; none is listed twice).
Backend: `src/infra_tracker/sources/state_expressway_*.py`, catalogue `config/state_expressways.toml`, source survey
`docs/research/state-expressways.md`; `tracker sx run` daily (agency pages re-read at most weekly).

- **Rows and cards.** One row per expressway, plus one per package where the agency publishes packages (Bundelkhand
  6, Ganga 4 concession groups, Gorakhpur Link 2), in `projects.min.json` (all row keys above, with `route` true only
  for a mapped route and `route_approx` for an approximate line) and `projects/<id>.json` (the card shape above). `agency`
  is the state body (`agency.<key>` / `agency.<key>.long` in `strings.en.json`); `agency_long` on the card. Every row is
  an expressway: `expressway: true`, `expressway_via: "state_agency"`, `expressway_unit` = the expressway's own id (a
  package's unit is its expressway), so each state expressway counts once in "N expressways". `pkg_parent: true` marks
  an expressway whose packages are rows too: count it through its packages (it carries the route and the page).
  Packages carry their expressway's status (agencies publish status for the whole road only) and no route.
- **Status** uses the highway keys above, resolved from the agency's own pages and progress reports, PIB releases whose
  title names the expressway, or curated corrections (never news or state press releases): opened (inaugurated) with
  the newest progress report at 100 % or "completed" on the agency page → `completed`; opened otherwise →
  `open_to_traffic`; progress below 100 %, works started or "under progress" → `under_construction`; contracts
  awarded, no start → `awarded_not_started`; approval only → `approved_not_awarded`; listed by the agency as proposed →
  `not_published` with `sx.stage: "proposed"` (label `sx.status.proposed`). Late = not open and past the completion
  date the agency itself published (`sx.late.caveat`); for an opened expressway `sx.opened_vs_target_days` compares the
  opening with that date.
- **Costs.** `costs` / `cost_lineage` keep every figure with its kind and `basis_key`: `total_project_cost` (the agency
  says land is included), `project_cost_excl_land`, `project_cost_land_unstated`, `epc_contract` (a package's
  contracted cost), `not_stated` (PIB / news wording). `cost_summary.comparisons` / `sx.cost_comparisons` pair every
  figure, the sum of package contracts included; only the same `basis_key` and scope is `comparable` (with `pct`),
  anything else carries the "not comparable" sentence and is never called an overrun. A concession group's quoted
  grant (`sx.grant_cr`) is money the state pays the concessionaire, not a cost.
- **Card `sx`.** `kind` (`expressway` | `expressway_package`), `stage`, `parent` {id, name}, `packages` [{id, name,
  length_km, cost_cr, contractor, grant_cr}], `story` (the 8 sections; every line rests on the agency's pages / PDFs, a
  PIB title match or a curated correction and lists its sources; `held_back` counts mentions in news and state press
  releases), `sources` (every fact with its quote and `quote_verified`), `cost_lineage`, `cost_comparisons`,
  `geometry_info` (exact OSM ways, `osm_status` built | construction | proposed, or an approximate place-to-place line),
  `opened`, `opened_vs_target_days`, `progress_history`, `grant_cr`, `expressway_unit`. The top-level `story`, `costs`,
  `cost_summary`, `events` (sourced events as `enrich_<type>`: opened, foundation_stone, award, appointed_date,
  completion (planned), progress, proposed, cost_reported, mention) follow "Corridors and enrichment (2.6)"; mentions
  from news / Mahasamvad have `confidence` ≤ 0.6 and `possible_match: true`, so the evidence gate keeps them in the
  event log ("Possible match, not yet verified").
- **Geometry.** OpenStreetMap ways named after the expressway (overpass.openstreetmap.fr, ODbL) are the card's
  `geometry` and features in `geo/state_expressways.geojson` (`x: 1`, `agency`, `approximate: false`, `osm_status`);
  approximate lines (straight segments through places the agency names, GeoNames CC BY 4.0) are only `route_approx`
  on the card (`approximate: true` in the geo file), never drawn on the national map.
- **sx/index.json**: freshness, totals (by agency / status / stage / state, km), late, coverage (with length, cost,
  progress, dates, route), `expressways.groups` (one per state expressway), `agencies` (the survey: usable or not,
  why), sources, attribution. `sx/projects.min.json` is the same rows on their own.

## State highways and city roads (2.15)

State highways (SH-numbered roads and major state road works) and major city road projects (flyovers, ROBs, bridges,
underpasses, elevated / ring roads, big widening packages), built by state PWDs, state road corporations, lender-aided
programmes, municipal corporations and development authorities. Backend: `src/infra_tracker/sources/sh_*.py`,
catalogues `config/state_highways.toml` and `config/city_roads.toml`, surveys `docs/research/state-highways.md` and
`docs/research/city-roads.md`; `tracker cr run` then `tracker sh run` daily (sources re-read at most weekly). **Data
only**: these rows are not in `projects.min.json` and have no `projects/<id>.json` card or page (the static build is near
Cloudflare Pages' 20,000-file limit); cards are bundled one file per state (`sh/cards/<state-slug>.json`) or city
(`cr/cards/<city-slug>.json`).

- **Grouping `state-city/index.json`.** `layers`: the three layers that make up "state & city roads", each with its own
  rows and ids: `state_expressway` (2.8, `sx/…`, map category `expressways`, also merged into the highway rows),
  `state_highway` (`sh/…`, category `sh`) and `city_road` (`cr/…`, category `city`), with `index`, `projects_min`,
  `cards` (a path pattern with `{area}`), `geo`, `map_category`, `rows`, `by_kind`. `by_state` {state: {state_expressway,
  state_highway, state_highway_programmes, city_road}}, `by_city` {city: {city_road}}, and `sx_cross` (rows of these
  layers whose name a state expressway's own name pattern matches: facts a state-highway source holds about it; empty
  today).
- **Status `partly_open` (29-Nov-2026).** A hand-entered (`curated`) record whose official source says part of it
  carries traffic (`opened_part`) and that has no completion fact: label "Open, some work left", never late (no
  `late_by_days`), whatever target date the source set. The other statuses are the highway vocabulary.
- **Event `verified` (29-Nov-2026).** `false` only when the event's quote was checked against the stored source and
  not found; `null` when no check ran (a first listing, a change between snapshots, a hand-entered fact); `true` when
  found. Same rule for `sx/` events, where a possible match keeps `null` and its `tag`.
- **Kinds.** `programme`: a World Bank / ADB-assisted state road programme (one per lender project; status is the
  lender's: `completed` here means the loan closed, label "Programme closed", with the flag `programme_closed`);
  `package`: a contract package (KSHIP) or an SH-numbered subproject named in the lender's own document titles, with
  `parent` = its programme (an ADB subproject carries its programme's status, flag `status_from_parent`); `work`: a road
  work an agency lists on its own (HSRDC, Jharkhand RCD, RBDCK, HMDA, Surat Bridge Cell, PMRDA). Only major works are
  kept: on a state highway, or a structure / corridor at any cost, or any other work from ₹25 crore.
- **`sh|cr/projects.min.json` rows.** `id` (`<agency lower>-<slug>`, e.g. `kship-wb-p107649-wep-1`,
  `bsrdcl-adb-51180-001-sh-82`, `rbdck-project-55`), `layer`, `kind`, `parent`, `agency`, `agency_label`, `name`,
  `package_name`, `status` (STATUS_KEYS), `stage`, `status_label`, `late_by_days`, `state`, `states`, `city` (city
  roads), `districts`, `sh_numbers` (["82"]), `structure` (flyover | rob | rub | bridge | river_bridge | ring_road |
  coastal_road | grade_separator | corridor | tunnel | road), `length_km`, `cost_cr` + `cost_basis_key` (₹ only),
  `lender_usd_m` {total_project_cost, loan} (US$ million, never converted or added to ₹), `lenders`, `progress_pct`,
  `scheduled_completion` (a package's contract completion date; a programme's current loan closing date),
  `completed`, `closing_original` (programmes), `closing_extension_days` (current or actual closing minus the
  original), `done_vs_target_days` (finished minus the contract date), `lon`, `lat`, `bbox`, `route` (exact |
  approximate | null), `approximate`, `cat` ("sh" | "city"), `tenders` (accepted tender links), `cards` (the card file),
  `dq`.
- **Cards** (`cards[]` in each card file): `id`, `registry_id`, `layer`, `kind`, `name`, `package_name`, `agency`,
  `agency_label`, `agency_long`, `status` {key, stage, label, late, late_by_days, late_text, extension_days,
  done_vs_target_days}, `data_quality` {flagged, headline, flags[]: progress_old, progress_page_date,
  programme_closed, status_from_parent, agency_site_unreadable}, `plain` {what, where, who, cost (+ `lines`: ₹ and
  US$ figures with their labels), when (+ `lines`)}, `facts`, `sources` (every fact grouped by document, with its quote
  and `quote_verified`), `history` (registry versions), `events` (dated facts from the sources and registry changes;
  `verified` false for a fact whose quote was not found), `cost_lineage`, `cost_comparisons` (only like for like:
  same basis key and scope, e.g. a completed contract's final expenditure vs its contract amount, or administrative
  sanction vs revised administrative sanction; administrative approval vs agreement amount are shown but never
  compared), `geometry_info`, `tenders` (linked tenders: id, title, org, dates, score, status accepted | review,
  reasons), `parent`, `packages`, `lender` {lenders, amounts_usd_m, disbursed_pct, awards_pct}, `record`.
- **Lines** (`geo/state_highways.geojson`, `geo/city_roads.geojson`): properties `id`, `name`, `status`, `late`, `agency`,
  `kind`, `cat`, `approximate`, `method`: `osm_sh_whole` (the state highway as mapped, its length within 25 % of the
  published one; exact), `osm_sh_clipped` (its ways between the two places the work's name gives), `osm_sh_on` (the
  whole SH the work is on; the work may cover only part), `place_line` (straight line between the places named),
  `osm_named` (the structure's own name in OSM; exact only when the names agree). Every approximate line must be drawn
  as approximate. Credits in `attribution`.
- **Tender links.** Tenders already in the tenders table whose title names the same state highway as a row (as the road
  worked on, not a landmark), in the same state (central MoRTH CRIF tenders get their state from the regional office),
  scored by SH number, place / district and km overlap; `accepted` from 0.8, `review` from 0.5. Own table
  (`sh_tender_links`); the project tender history of 2.12 is not changed.

### Records made from tenders, curated entries, list-page fields (2.18)

Two kinds of rows are new in `sh/` and `cr/` (same files, same shapes, more fields):

- **A work made from a tender** (`from_tender: true`, `kind: "work"`, `stage: "tender"`, id prefix `tw-`): a road
  known only from its tender notice. State highways: a tender whose title names a state highway as the road worked
  on, in Uttar Pradesh and Karnataka (config `tender_work_states`). City roads: a works tender of a municipal body
  (municipal corporation / council, nagar nigam / palika, development authority, smart-city company) for a road,
  bridge, flyover, elevated road, underpass or ROB with a published tender value of ₹25 crore or more.
  `status` stays `not_published` (no agency publishes a status); **show `tender_status` instead**:
  `tender_out` (live, bids not yet due) | `bids_closed` (bid date passed or no longer listed; the result is not on
  the portal's open pages) | `awarded` (only when an award is held: none today). `status_label` /
  `card.status.label` already say "Tender out" / "Bids closed" (strings `sh.tender.<status>`, long form
  `sh.tender.<status>.long`), `card.status.from_tender` is true, `card.plain.what.text` starts "From a tender
  notice:", `card.plain.who` names the body that invited the tender and no builder, `card.data_quality.flags` holds
  one flag `from_tender`. `name` is the tender's own title (private names withheld). Cost is the tender's published
  value (`cost_basis_key: "tender_value"`: an estimate, not a contract amount). Length only when the title prints a
  chainage (`card.length.basis`). No contractor, start, progress or completion: unknown. No line on the map and no
  centroid (`lon` / `lat` null); use `state` / `district` / `city`. One work per stretch: re-tenders of the same
  stretch are one row with several `tenders`. A stretch an agency record already covers is not created.
- **A curated registry entry** (`curated_entry: true`): a major road entered by hand in config from an official page
  we hold (today: Atal Setu / Mumbai Trans Harbour Link, `mmrda-atal-setu-mumbai-trans-harbour-link`, in `cr/`).
  Every value has its source in `card.sources`; anything the page does not state is null.

New fields on every row of `sh/projects.min.json` and `cr/projects.min.json` (existing fields unchanged):

```
slug              = id (URL-safe, stable)
district          first of `districts`, or null
currency          "INR" when cost_cr is set, else null (lender amounts stay in `lender_usd_m`: US$ million, as
                  published, never converted)
approved, awarded, started     ISO dates or null (administrative approval / award / work start)
from_tender       boolean
tender_status     tender_out | bids_closed | awarded | null
tender_published, tender_closing   ISO dates (first publication; the open tender's bid date) or null
curated_entry     boolean
source_url        the first source link of the row (an agency page, a lender record, or the tender portal's page)
```

New fields on every card in `sh/cards/<state>.json`, `cr/cards/<city>.json`:

```
slug, state, states, district, districts
from_tender, tender_status, curated_entry
dates   {approved, awarded, started, scheduled_completion, completed, tender_published, tender_closing}
cost    {amount_cr, currency: "INR" | null, basis_key, usd: [{usd_m, currency: "USD", what, lender}]}
length  {km, basis, km_from, km_to}      basis: "chainage in the tender title" for tender works, else null
centroid [lon, lat] | null,  bbox
tenders[]   for a tender work, its own tender(s) come first: {tender_id, title, org, portal, published_at,
            closing_at, tender_status: live | closed, state: tender_out | bids_closed, value_cr, currency, url (the
            portal's public page), score: 1.0, status: "accepted", reasons}
sources[]   for a tender work: {source: "tenders", tier: "tender", label, url, title, official: true, facts}
milestones  unchanged shape; a tender work has `tenders` done (with items) and everything else not known
```

Paths (unchanged): `sh/index.json`, `sh/projects.min.json`, `sh/cards/<state-slug>.json`, `cr/index.json`,
`cr/projects.min.json`, `cr/cards/<city-slug>.json`, `geo/state_highways.geojson`, `geo/city_roads.geojson`,
`state-city/index.json`. A row's card is in the file named by its `cards` field; find it there by `id`.

## Tender titles (2.18)

A tender title that locates a small work by a private person's house, shop or field has the person's name replaced
by the constant text `[name withheld]`; the rest of the title is unchanged ("CC road from the house of [name
withheld] to the main road", "[name withheld] ke ghar se [name withheld] ke khet tak"). The rule
(`src/infra_tracker/title_mask.py`) covers "house / residence / shop / field / land / plot / tubewell of <name>",
"h/o <name>", "<name> ke ghar / makan / khet / dukan ...", "<name>'s house", "from / to / via <name> house", and an
honorific with a name (Shri / Sri / Sh. / Smt. / Mr. / Mrs. / Late). It never changes a role without a name
("pradhan ke ghar"), an institution, or a public figure used as the name of a road, place, scheme or institution
(Sardar Patel Ring Road, Dr. Ambedkar Chowk, Rajiv Gandhi Salai, Atal Setu). The app should show the title as
given and may add a note that a name was withheld when the title contains `[name withheld]`; search indexes are
built from these titles, so a withheld name cannot be searched for. The raw title is not kept anywhere.

Since 06-Dec-2026 a model also reviews every transport tender title as the rules leave it
(`src/infra_tracker/title_review.py`) and withholds the private people's names the rules miss (residents listed in
ward and village works, nicknames, a given name or an unusual surname with nothing around it, names in Devanagari),
with the same marker. Private people are residents, owners, farmers, people named by kinship (S/O, W/O, D/O) and
individuals as contractors; not withheld are places (also when named after a person), roads, chowks, schemes and
institutions named after people, public figures named with their office (MLA, MP, Minister), deities and religious
places, companies and shops; when unsure, the name is withheld. The review is done by Claude Code, never a paid model
API: a one-time pass by Claude Code subagents, then a daily step (`tracker tenders review-names`, scripts/daily.sh)
running headless `claude -p` under the machine's Claude subscription login for the titles not reviewed yet (at most
400 a day, 20 minutes; a failure leaves them to the rules and the next day). An answer is used only when it is the
title with some runs of letters replaced by the exact marker (no digit, connecting, road, house or place word in a
run; at most 15 runs); anything else is refused. The store keeps a hash of the title as the rules leave it and the
reviewed text (`title_reviews`), never the name, so a re-crawl of the notice gets the same reviewed title. A title
changed by a review loses its readable title and its translations (they are made again from the reviewed text), and
the new text replaces the old one in the tender's stored detail, versions, corrigenda, events and costs.

## Plain text and translation

Every sentence comes from `strings.en.json`. Plain fields carry `{key, params, text}`: `text` is English; to
translate, look up `key` in another locale file and fill `{placeholders}` from `params`. Params are already
formatted for display (dates DD-MMM-YYYY, ₹ crore with Indian digit grouping, km rounded). Plural forms are
separate keys ending `.one` / `.other`. `strings.hi.json`, `strings.bn.json`, `strings.mr.json`, `strings.te.json`,
`strings.ta.json` and `strings.gu.json` use the same keys (2.19).

### Plain text and translation (2.19)

`params` keep their English values (unchanged, so `text` still re-renders from them), but a value that code made in
English (a date, a duration, a list joined with "and", a label or a whole sentence from the strings file) also has a
**spec** in `args`, so a reader can rebuild every word in its own language. Numbers made with Indian grouping (₹
crore, km, %) stay plain strings: Western digits, the same in every language.

```
field     {key | tkey, params, args?, count?, text, text_i18n?}
args      {param: spec}       only the params that carry one; absent when none does
count     the number a plural key was chosen by: re-select `<key minus .one/.other>.<form>` with your own rule
          (all seven locales: "one" iff count == 1, else "other"; not Intl.PluralRules, which gives "one" for 0 in hi,
          bn and gu)
spec      {"t": "date", "v": "2026-01-30", "p": "day"}       30-Jan-2026; "p": "month" -> v "2027-03", Mar-2027; "year"
          {"t": "days", "n": 465}                             a duration: "1 year and 3 months"
          {"t": "delta", "n": -45}                            a date moved by n days (signed): "1 month earlier"
          {"t": "list", "items": ["Bihar", spec, ...]}        a list joined with list.sep / list.and
          {"t": "msg", "key", "params", "args"?, "count"?}     a sentence or label from the strings file; with
                                                              "count", `key` is the BASE key (no .one / .other)
```

Specs nest (a `msg` spec has its own `params` and `args`). Real examples from the export:

```
{"key": "late.full", "params": {"late_by": "Late by 8 months (243 days)", "caveat": "…"}, "text": "…",
 "args": {"late_by": {"t": "msg", "key": "late.by_human", "params": {"human": "8 months", "days": 243},
                      "args": {"human": {"t": "days", "n": 243}}},
          "caveat": {"t": "msg", "key": "late.caveat", "params": {}}}}
{"t": "msg", "key": "late.by_days", "params": {"days": 29}, "count": 29}
{"t": "list", "items": [{"t": "msg", "key": "enrich.source.nhai_awards", "params": {}}]}
{"t": "delta", "n": 183}          {"t": "date", "v": "2028-12", "p": "month"}
```

How to render (the backend's `plain.render(field_or_spec, locale)` does exactly this; English reproduces `text`
byte for byte, and tests check that for every field of the export):
- a field with `text_i18n`: render `text_i18n` (see below);
- `date`: `date.day` "{d}-{mon}-{y}" (d two digits) / `date.month` "{mon}-{y}" / `date.year` "{y}", `mon` =
  `month.1` … `month.12`;
- `days`: years = n div 365, months = (n mod 365) div 30; `unit.year` / `unit.month` (plural by count), joined with
  `human.join` when both, else `unit.day` (plural) when neither;
- `delta`: 0 -> `delta.same`; else `delta.later` / `delta.earlier` with `human` = the duration of |n|;
- `list`: render each item, join with `list.sep`, the last with " " + `list.and` + " ";
- `msg` / a field: params with every `args` entry replaced by its rendering, then the key's string (`count`: re-select
  the form first); a key the locale file lacks, or whose translation does not fit the params, is English for that
  string only.

**Siblings `<name>_i18n`.** Beside a string field that is not itself a plain field but was made from the strings
file, `<name>_i18n` = `{key, params, args?, count?, text}` (`text` = the field's value), or for a bare date /
duration / list the spec itself plus `text` (`{"t": "date", "v", "p", "text"}`). A list of such strings gets a list
sibling, `null` for items that are data (`"attribution_i18n": [{…}, null]`). Examples:
`status.late_text_i18n`, `status.label_i18n`, `plain.where.constituencies_text_i18n`, `story[].label_i18n`,
`milestones.steps[].label_i18n` / `state_label_i18n` / `note_i18n` / `figure_text_i18n` / `source_label_i18n`,
`sources[].label_i18n`, `geometry_info.attribution_i18n` / `note_i18n`, `rollup_i18n` (corridors.min.json rows),
`rollup.text_i18n`, `costs[].note_i18n` / `scope_note_i18n` / `evidence_i18n`, `tenders[].work_label_i18n`,
`route_approx.note_i18n`, `index.late.caveat_i18n`, `tenders/index.json` `sectors[].label_i18n` / `kinds[].label_i18n`,
`changes/recent.json` `entries[].name_i18n` ("{corridor} · Package {n}") and `reported_note_i18n`. A change-feed entry
`changes.event.scoped` ("{text} ({section})") gains `params.text` (the inner sentence, with its spec in `args`) beside
the existing `params.inner` (the inner key) and its params. No sibling means
the value is data (a name, a title, a quote, a source's own words) and is shown as it is.

**`text_i18n` on a field.** Two story line keys are not string keys and stay as they are because readers test them:
`late` (its text is the status block's `late_text`) and `corridor.rollup` (the roll-up text). Those lines, and fields
whose text wraps their own sentence in another one ("From a tender notice: {what}", "{what} on SH-{sh}",
"{what}. {note}"), carry `text_i18n`: render that.

**Stored sentences.** Event titles the backend wrote at ingest (registry history, rail, metro, state-road events),
and stored notes, labels and credits (cost scope notes, source labels such as "NHIDCL monthly project status report
(as on 2026-09-30)", geometry notes) get `title_i18n` / `<name>_i18n` only when one of today's strings reproduces
them exactly; titles worded on an older day stay data. A document's own title (PIB, news, Parliament) never does.

**Not structured** (shown as they are, English): names of projects, packages, places, agencies, contractors and
sources; tender titles; quotes and source titles; config notes in the `index.json` files (`agencies[].note`,
`portals[].note` / `reason`, `sources[].label` / `note`); raw source values (`raw`, `facts.*_raw`, `status.raw`);
tender link `reasons`; and the analyst timeline inside `linked_project` (stage notes, cost comparison labels,
extension summaries). RSS feeds (`feeds/*.xml`) stay English (`language` en-IN).

## National highways (2.20)

`nh/index.json` (also `index.files.nh`), written by `src/infra_tracker/nh_export.py` inside `tracker citizen-export`
(alone: `tracker nh-export`, from the tender files already in the export). The two lists are MoRTH documents stored
once in `data/originals/morth-nh/` and parsed into `config/nh_list.toml` (never fetched by the export):

- `morth_2019`: "Details of National Highways (NHs) as on 31.03.2019" (MoRTH, hosted on nhai.gov.in): per NH its
  description in the schedule to the NH Act and its length in each state; 599 numbers.
- `morth_2024`: MoRTH Annual Report 2024-25, Appendix-2, "State/UT-wise Details of National Highways" as on
  31.12.2024: per state the NH numbers that pass through it (no length per NH); 671 numbers, NHs declared after 2019
  among them, Ladakh apart from Jammu and Kashmir.

```
contract_version, generated_at, today
sources       {morth_2019: {title, publisher, url, as_of, retrieved, sha256}, morth_2024: {…}}
tender_rule   the rule below, in one sentence
totals        {nhs, numbered, expressways (NE-n), with_route, with_km, km (sum of the 2019 lengths), with_tenders,
               tenders (distinct ids)}
rows [{
  nh             the number as a key, as nh.py writes it ("48", "130CD", "NE4"); numbered first, by number, then NE-n
  lists          the lists that name it: ["morth_2024", "morth_2019"], one of them, in that order
  route          the 2019 list's description, verbatim (typos kept), or null (not in that list)
  route_source   "morth_2019" | null
  km             the NH's length in the 2019 list: the sum of its lengths by state (the list prints no total), or null
  km_source      "morth_2019" | null
  lengths        [{state, km}] as the 2019 list gives them (the states of 2019: Ladakh was part of Jammu and Kashmir);
                 km null for a state it names without a length (NH 19: Delhi, Haryana); [] when not in that list
  states         the states / UTs it runs through: the 2024 list's when it names the number, else the 2019 list's
  states_source  "morth_2024" | "morth_2019" | null
  tenders        ids of the live tenders (`tenders/` rows) that name it, newest first; [] when none
}]
```

Which tenders name an NH: live tenders of sector `road` or `bridge` whose title writes the number as an NH ("NH-913",
"N.H. 44", "National Highway No. 7", "NE-4"). An old number ("(Old NH-28)", "old NH 11", the X of "NH-X (New NH-Y)")
does not count, nor a road the work only meets or starts from ("junction with NH-44", "Jn. of NH 327A", "near NH-48",
"linking NH-27", "starting from NH-27"). The tender's state must be one of the NH's states in either list (titles
often keep pre-2010 numbers: an old "NH-8" in Gujarat is today's NH 48); a tender whose state is not known is left
out. A tender can name more than one NH.

## Agencies and builders (2.21)

Two files written by `src/infra_tracker/builders_export.py` and `agencies_export.py` inside `tracker citizen-export`
(alone: `tracker builders-export`, from the DB and the files already in the export). What is curated is in
`config/agencies.toml` (which agencies get a page, their record keys and tender organisations) and
`config/builders.toml` (the switches, the common-name guard, and which spellings, abbreviations and project companies
are one firm); `tests/test_builders_export.py` checks both.

Plain status buckets (one vocabulary for highways, state roads, metro and rail): `building` (under construction),
`not_started` (awarded / approved, work not started), `open` (open or partly open with work left, partly
commissioned), `done` (completed, fully open, commissioned), `cancelled` (terminated), `planned` (approved, no
contract yet; DPR; sanctioned; awaiting approval; since 2.35 also rail `survey`), `unknown` (no status given; since
2.35 also rail `dropped`, a plan not taken forward, which is no cancelled contract), and for builders' contracts
`awarded` (on an award list, stage not given there).

```
agencies/index.json
contract_version, generated_at, today, buckets [the bucket keys]
older       {morth: {records, from, to}}   MoRTH's GeoServer records (last updated from-to, no status): a note only,
                                           never counted in any row
rows [{
  slug, label, long, kind ("road" | "state" | "metro" | "rail"), state (a state body's), match [record agency keys]
  records     how many records (a state expressway's packages, not the expressway too; a state programme row is
              left out: its packages are listed)
  by_status   {bucket: n}, adding up to records
  km          {km: sum of the lengths given, n: records that give one}
  late        {late: being built past the agency's own date, of: being built with a date, median_days (of the late
               ones), over_a_year, bins: {on_time, lt_6m, m6_12, y1_2, y2_5, gt_5y} the `of` works by how far past
               the date (adding up to of; the agency page's histogram)}
  cost        {cr: the cost of the works being built as the records give it (null for metro: lines share one
               project cost), n: those that give one, of: being built}
  states      [{name, n}]
  terminated  [{id, page ("p" | "s" | "m" | "r"), name}]   records whose contract is cancelled
  late_list   [{id, page, name, days}]   the eight furthest past the date
  lines       metro only: [{id, name, status, bucket, city, late, km}]
  tenders     null (no tender organisation configured) | {seen, live, extended (live with a deadline moved), est_cr
              (estimated value of the live ones), est_n, by_state [{name, n}], orgs [as the portals write them],
              as_of}: rows of tenders/ whose portal and org match the agency
  sources     [{key ("nhai_dl" | "nhidcl_register" | "agency_site" | "tenders" | "metro" | "rail"), label, url,
               as_of}]
  contracts   null | {with_page, held, orders, years: {YYYY: {n, cr, n_cr}}}: works contracts whose builder has a
              page / has none (aggregate only), maintenance and other orders, from builders/index.json; `years`
              counts every works contract by year of award (named or not), with the value where n_cr of them give one
  nhai_lists  NHAI only, the latest MIS lists: {awarded_not_started: {n, km, cr, url, as_of,
              median_days_since_award, over_a_year}, under_implementation: {n, km, cr, url, as_of,
              median_award_to_start_days, award_to_start_n}, balance_for_award: {n, km, url, as_of}}
  register    NHIDCL only, the newest monthly register: {n, by_status, building, building_with_dates, likely_late,
              median_slip_days, awarded_cr, url, as_of}
}]

builders/index.json
contract_version, generated_at, today
sources     {nhai_mis | nhai_completed | nhidcl_register | state | metro: {label, publisher, url, as_of}}
settings    {min_contracts, builder_lateness, person_named_registered}   config/builders.toml as used
totals      {contracts (works contracts crediting a builder with a page), builders, all_contracts, orders}
held_back   {firms: {below_threshold, not_registered, common_name, person_named, not_a_name (business words only)},
             contracts: {the same reasons, withheld_at_source, public_body, no_builder, jv_unclear (a joint venture
             none of whose sides is a whole firm name)},
             left_out: {completed_also_in_mis, withheld_at_source, morth_older_records}}   counts only, never names
by_agency   {agency slug or key: {with_page, held, orders, years: {YYYY: {n, cr, n_cr}}}}
rows [{      most contracts first
  slug, name            the curated name, else the spelling the lists use most (not all in capitals when another is)
  also_written          up to 5 other spellings (each a company name, none reads as a person's)
  project_companies     up to 8 project companies (SPVs) counted as this firm's
  contracts             works contracts (main works and small works; maintenance and orders apart)
  by_status             {bucket: n}
  km                    {km, n}: main works only (EPC, HAM, BOT, TOT, state and NHIDCL and metro packages);
                        item-rate small works count as contracts without km
  value                 {cr, n, jv_n, jv_cr} (2.35): cr = the builder's own value, the published amounts (EPC
                        contract price, HAM / BOT bid project cost: not the same measure) at its share (`cr_own`);
                        a joint venture with no published share is never added (jv_n / jv_cr, shown apart).
                        Before 2.35: every contract in full
  agencies, states      [{key | name, n}]
  jv                    contracts held as a partner of a joint venture
  small                 item-rate small works among the contracts
  orders                {n, cr, agencies}: maintenance (OMT, PBMC) and metro corporations' other awards
  terminated            indexes into items of the cancelled ones
  sources               the source keys its contracts come from
  late                  only when settings.builder_lateness: {late, of} among items being built with a page
  items [{agency, project (the list's own words), id, page, status (bucket), km, cr, mode, work ("works" | "small"),
          date (award / LoA), states, jv, partners [slugs of other partners with a page], partners_other (how
          many partners have no page: never named), src, url (the list), as_of, late (only with the switch)}]
}]
```

Who gets a page (builders): a registered entity (Ltd, Limited, Pvt, Private, LLP, a public company, the known-firms
list of `names.py`, or a firm curated in `config/builders.toml`) whose name does not read as a person's
(`names.reads_as_person`: the words before the first company word are a person's name, "Ram Kumar Singh
Construction Pvt Ltd", "A.B. Sharma Infrastructure Pvt Ltd", "Mohan Lal Gupta & Co"; every partner of a joint venture
is checked), whose name is not too common to tell firms apart (`[guard] common_words`, "Ganesh Constructions"), with
at least `min_contracts` works contracts. Only official lists count (NHAI's MIS lists and completed list, NHIDCL's
register, the state bodies' own contractor fields, the metro corporations' award pages); MoRTH's 2016-18 records and
news or blog reports never do. A joint venture credits each partner and gets no page of its own. A name is split
into partners only where every side is a whole firm name (it ends with its legal word, or is a known firm, an
abbreviation or a curated name): "Megha Engineering & Infrastructures Ltd" and "Prakash Asphaltings and Toll Highways
(India) Ltd" are one firm each; in a declared joint venture a side that is no whole firm is a partner not named.
Names are shown without what they say in brackets (an abbreviation, a person, a project company; "(India)" stays)
and without an address printed after the legal word; a person named in brackets inside a contractor field
("XYZ (Shri A. B. Sharma) Contractors Pvt Ltd") is dropped from every exported file (`names.drop_paren_people`).

## Sources and freshness

NHAI Data Lake (the open GeoServer layers behind https://datalakeg.nhai.gov.in/nhai/MISC/DataLakeGISDashboard),
snapshotted daily at ~06:30 IST: `adv_upc_wise_alignments_wfs_layers` (NHAI projects), `upc_based_allignment_of_nhai_projects`
(routes), `morth_link_projects`, `nhidcl_link_projects`; boundaries and constituency names monthly. The seed's
timeline adds CPPP tenders, PIB, Parliament answers and news. Link each fact to `source.url` (or the event's
`source_url`).

## Contractor names (2.17)

The site stores and publishes no names of individuals. One backend rule decides (src/infra_tracker/names.py,
`classify`): **company** (a company word: Ltd, Pvt, LLP, Infra, Constructions, Engineers, Projects, Builders,
Corporation, JV, & Co, Associates, Enterprises …; a public body; a known firm's trade name such as L&T or Afcons; a
short all-capitals abbreviation), **individual** (any other name: it may be a person, e.g. "M/s Ramesh Kumar"; also a
company named together with a person, and a joint venture one of whose partners reads as a person), or **none** (blank,
"NA", "not appointed"). The store keeps the constant marker "[name withheld]" in place of a possible individual's name
(`tracker redact-names`, run after each day's ingest); the export's last gate (`names.gate_files`, every file) writes
"name withheld (may be an individual)" in every contractor-like field (`contractor`, `concessionaire`, `awardee`,
`winner`, `bidder` …) with `<field>_withheld: true` beside it, and replaces the marker and any known withheld name in
every other string. `consultants` on highway cards lists firms only. Readers of this export should still treat a
contractor field as text to show only when it reads as a company (the app does: app/src/lib/names.ts).

## Changes and feeds (2.10)

New files only; nothing above changed. Written by `src/infra_tracker/changes_export.py` (inside `tracker
citizen-export`, or standalone `uv run python -m infra_tracker.changes_export --out app/public/data`) from the
exported cards, so every entry says what the site itself shows. Read by the app's Follow button (`localStorage`, no
account) and the home "Following" panel; the feeds are for RSS readers. `index.files.changes` names the file.

```
changes/recent.json
{ note "changes 1.0", contract_version, generated_at, today, window_days (120), since (today − window),
  count, by_type {<type>: n}, months [] (see below),
  feeds { all "feeds/all.xml", state [slug], c [slug], path {state "feeds/state/{slug}.xml", c "feeds/c/{slug}.xml"} },
  entries [entry] }          newest first (by date, then seen)
entry = {
  key     12 hex, stable: the RSS guid ("kch-<key>")
  id      the page id: projects/<id> (highway, state expressway, "corridor-…"), metro/lines/<id>, rail/projects/<id>
  kind    highway | corridor | state_expressway | metro | rail          page: /p/<id>/, /c/<slug>/, /m/<id>/, /r/<id>/
  type    status | schedule | cost | progress | event | tender
  event   (type event) opened | opened_trial | inauguration | completion | award | bid_l1 | termination | retender |
          section_opened
  date    when it happened (YYYY-MM-DD, or YYYY-MM); a registry change: the snapshot that saw it
  seen    when this tracker first recorded it (YYYY-MM-DD): "N updates since your last visit" compares this
  text    one plain sentence ("Status changed: being built → open, some work left"); tkey + params re-render it
          (strings.en.json "changes.*")
  url     the source (never empty: a change without a source is not listed)
  name    the page's short title ("Delhi–Vadodara Expressway · Package 31")
  states  state slugs (as index.states[].slug)
  in      (optional) the corridors / state expressway the page belongs to, most specific first: a follower of a
          corridor sees its packages' changes
  via     (optional) the corridor an inherited event comes from (feeds list the corridor's own entry instead)
  tender  (type tender) the tender row id (tenders/…)
  tier    (2.18) official | reported.
          official: a government / agency / PIB / Parliament / tender-portal / stock-exchange page, or the agency's
          own register; and, for a contract award only (`event: "award"`), the winning company's own
          investor-relations page (its exchange filing).
          reported: anything else (a news site, a trade blog, a curated entry that cites one). Never a headline.
          (2.17 had official | verified | news: "verified" and "news" are gone.)
  reported_by   (2.18, tier reported only) the outlet: the source's host without "www." ("deshgujarat.com")
  reported_note (2.18, tier reported only) "Reported by <outlet>, not yet confirmed officially" (strings
          `changes.reported` with {outlet}; section heading: `changes.reported.tier`). `text` stays the plain fact.
  headline (2.17, optional) true: shown in "What changed recently" (home, /changes/) and in the RSS feeds. Since
          2.18 an OFFICIAL entry only, of the page itself (never `via`), and one entry per event: the same event
          from two sources, or one tender linked to two pages, is a headline once. Show `reported` entries, if at
          all, in a separate list under their own heading, each with `reported_note`; never in the home strip
}
```

`date` is the fact's own date, never the build's (2.17): the day a metro section opened; for other metro changes the
date of the source that reports it (a Lok Sabha answer of March read in November is March's news, so it falls outside
the window), else the day we read it; a registry change of a highway: the snapshot that saw the agency's record
change. A first status ("no status given" -> anything) is not a change, and a metro line becoming partly / fully open
is listed once, as its section opening.

What counts (the last 120 days): a status change in a registry (NHAI / MoRTH / NHIDCL, state agencies, metro, rail);
a scheduled or target date moved (both dates published; a first target is not a move); a cost figure changed (same
field and basis = comparable, with the %; a metro figure whose scope changed the same day says "not comparable");
work done up by 10 points or more; a **verified** opening, trial opening, inauguration, completion (actual), award,
lowest bid, termination or re-tender (the evidence gate in app/DESIGN.md "Evidence", the same rule as the story; a
curated correction recorded in the window counts even when the event is older); a metro section opened; a metro
contract signed (line-level rows of `metro/awards.json`); a rail section reported commissioned; a new **live** tender
linked to the page (it stays once listed). `seen` comes from a ledger the backend keeps outside the export
(`data/changes_seen.json`); on its first run an entry is seen on its own date, never before the first snapshot.

When `recent.json` would pass ~300 KB, older months move to `changes/<YYYY-MM>.json` (same head, `month`, `count`,
`entries`) listed in `months` [{month, path, count}]; `count` is then what recent.json holds and `total` all entries.

RSS 2.0 (`<atom:link rel="self">`, `language` en-IN, `ttl` 720, the newest 250 items; item title "<name>: <text>",
link = the page, `guid` kch-<key>, `pubDate` = date, or seen for an older correction, description = text + source):
`feeds/all.xml`; `feeds/state/<slug>.xml` for every state / UT with projects; `feeds/c/<slug>.xml` for every corridor
with 2+ works packages or of kind expressway (its packages included) and every state expressway (`<slug>` = its id).
Absolute links use the backend's `SITE_URL` environment variable (default https://kaam-chalu-hai.pages.dev).

## Contract package rosters (2.23, 2.24)

`package_roster` on `projects/<id>.json` of the roads in `config/package_rosters.toml` (Delhi–Mumbai, Delhi–Amritsar–Katra,
Surat–Solapur, Solapur–Chennai, Samruddhi, Ganga, Purvanchal) and of the corridors' sections; absent everywhere else.

```
package_roster = {
  listed, with_record, without_record   counts of `packages` (listed = with_record + without_record)
  totals    [{count, scope "whole" (of this card's road or section) | "part", kind, publisher, title, url, date, news, quote}]
            every total a source states, also when they disagree; a section's card has only that section's own. 2.24:
            also [source], parts [{name, count}] (the source's own breakdown, adds up to count), table (it states no
            number and lists that many packages one by one; not_in = labels of the packages here it leaves out),
            unexplained (it does not say which packages it counts)
  totals_differ   two sources state different totals for this road (or section)
  no_total        no source states a total for the whole road (never set on a section's card)
  packages  [{
    label     as the source writes it ("Phase-I Pkg-IX")
    section   the section corridor's id, or null
    place     "Gurdaspur – Balsua" | null        km  [[from, to], …]        length_km | null
    contractor, awarded (YYYY-MM-DD), value_cr (NHAI's "Total Awarded Cost", Rs crore)   each null when not published
    agreement, started (2.24)   concession agreement date, the day construction began; null when not published
    parts (2.24)   [{label, place, km, + source fields}] another document's packages on exactly the same km, not counted
    sources   [{kind, publisher, title, url, date, news, quote}]   never empty; `quote` is the source's exact words;
              kind, best first: cabinet | pib | parliament | audit | appraisal | nhai_list | nhai_tender | agency |
              exchange_filing | contractor_filing | rating | specialist | news;
              `date` null when the document states none (never the day it was read);
              news: true for a news report or a specialist site (kind news | specialist), else a primary source
    state     record  one record of the tracker is this package: `record` is its card id
              listed  no record; `listed` says what its source lists it as (balance_for_award | awarded_not_started |
                      tender), as of `listed_on`; or completed (2.24): the builder says so, `listed_on` the day it gives
                      or null, `listed_by` the kind of that source
              none    no record and no status data found (`listed` progress_report: the last progress report found)
    why       null for state record; else none_found | differs (same number, another stretch) | ambiguous |
              record_missing
    tender    the tender's id (tenders/d/<id>.json) when the source is a tender listed there, else null
  }]
}
```

A package without a record has no status, date or lateness and must never be counted as complete, late or under
construction anywhere.

### 2.25: package lists of the other corridors

`package_roster` (2.23, 2.24) is now also on every corridor card that NHAI's monthly lists or NHIDCL's project list
cover (`src/infra_tracker/list_rosters.py`), in the same shape. No new field. New values:

- `packages[].listed`: `under_implementation`, `completed_list` (NHAI's list of completed works and works with a
  completion or provisional completion certificate), beside `balance_for_award` and `awarded_not_started`. A statement
  of the list, as of `listed_on`; counted nowhere.
- `packages[].why`: `overlaps` (a record covers part of the package's km).
- `packages[].label` is the list's name of the work (cut at a word with "…" when longer than 140 characters); `place`
  is null; a package with a record quotes only that name, one without a record the whole row.
- `no_total` is true where no government document's total for the whole corridor was found.

## 2.27 — rail: Railway Budget year, physical progress printed by Parliament, surveys (2026-12-02)

Additive; the files and shapes of 2.24 stay.

- `rail/projects/<id>.json` `facts.budget_fy` (string | null, `"2007-08"`): the Railway Budget the project was included in, as an
  official document prints it (the appendix tables of Lok Sabha answers, or a sentence about the project). A project can be in a
  Budget before it is sanctioned, so it is never shown as a sanction year; `facts.sanction_fy` / `facts.sanction_date` are only set
  from words that say sanctioned / approved.
- `who.lines` may carry `rail.who.budget_fy` (params `fy`), only when no sanction date is known.
- `sources[].facts[].field` gains `budget_fy` (string) and `progress_pct` (number 0-100: "Physical progress - 70%" in a Parliament
  table). `when.progress_pct` and the row's `progress_pct` stay the share of the length that is open; only when no open length is
  published and the project is not commissioned, announced or a project report, they are the newest `progress_pct` fact. Its date is the date
  of that source (`milestones` step `works`, `figure` with unit `%`).
- `status_key` `dpr` also on projects other than high-speed corridors: an official list of surveys "for preparation of Detailed
  Project Report", and nothing that says the project was approved. Projects known only from a list of surveys, or of
  "works/surveys", that says nothing of a project report are `not_published`.
- `sources[].url` of a fact read from the appendix tables of an older answer (2019 to mid-2024) is the answer's PDF.
- `events[].event_type` gains `rail_reported_survey` (stage `concept_dpr`, title `rail.ev.list_survey`, params `source`): the first
  official list of surveys the project's row stands in. `rail_reported_taken_up` (stage `construction`) is only on a card that a
  current fact says is taken up; one written by an earlier reading of a list of surveys is removed.
- `status_key` `sanctioned` / `under_construction` never comes from words about a survey or a project report alone ("DPR prepared",
  "FLS sanctioned", "survey ... has been taken up").

## NHAI records (no version change, 2026-12-02)

- Sourced events gain type `balance_for_award` (`event_type` "enrich_balance_for_award", `date_kind` "reported", dated
  by the list's "status as on" date): a record the Data Lake gives as approved and not awarded is in NHAI's latest
  Balance-for-Award list. Evidence that it is not awarded; never a status, never a tender.
- `award` / `appointed_date` events with source `nhai_completed`: a record's own operation / maintenance contract as
  printed in NHAI's "Completed & PCC/PCOD issued" list, only where the record gives the same date.
- `geometry` of an NHAI card can come from the Data Lake layer `adv_upc_wise_alignments_layers` (a record the first
  layer has no route for; the same source, `source.key` unchanged). No field tells the two apart.

## 2.28: metro packages from other sources

`metro/packages.json` and `metro.packages` on line cards:

- `source.tier`: `official` (award page, tender), `filing` (stock-exchange filing) or `specialist` (The Metro Rail Guy; the page's date, history only, never sets status).
- `source.quote`: the quoted words (specialist: at most 15; may be absent on official rows).
- `also`: list of `{contractor, title, award_date, value_cr, value_kind, incl_gst, source}`: other sources that state the same package, also when they disagree. Empty on packages with one source.
- `packages.json.by_tier`: count per tier.
- `award_date`, `value_*` are null where the source prints none; a specialist table prints neither.
- A contractor name withheld in one metro row is withheld in every field of every metro row (contractor, `also`, quotes, titles), other spellings and joint ventures included.

## 2.29: when the tenders were last read

Additive. While the tender portals cannot be read (on 2026-11-29 the GePNIC portals began to serve a maintenance notice
in place of their pages), the stored tenders stay as they were last read: nothing is delisted or changed, and a row's
`status` "live" means it was on the portal's live list when last read. These fields say how old that is.

```
tenders/index.json, each states[] entry, each tenders/<state>.json and tenders/<state>/<district>.json
  last_read   "YYYY-MM-DD" (IST): the day most of its open tenders from GePNIC portals (CPPP and the state / UT
              portals, not the metro corporations' own sites) were last read; the earlier day on a tie; null when it
              has none. A district file carries its state's.
  outage      null, or (some of its open tenders come from portals that are down; for the index: at least half):
              { reason       maintenance (most of those portals served their maintenance notice) | unread (they
                             could not be read: HTTP 5xx, timeouts, no list)
                read         "YYYY-MM-DD": the day most of those tenders were last read
                tenders      how many of its open tenders come from portals that are down
                others       its other open tenders (metro corporations' own sites, portals that are up)
                others_read  the earliest day those were read, or null }
              With no open tender, "open" counts every listed tender.
portals[]
  last_read   "YYYY-MM-DD" (IST) of last_ok_at, or null
  outage      null, or maintenance | unread: the portal is down
```

A portal is down when its last run read no list (status maintenance, unreachable, unsupported or robots; since 2.35
also any other status but ok, blocked included, once its last good read is two days or more old) and
- that run met its maintenance notice (status maintenance), or
- more than half of the enabled GePNIC portals read no list on their last run (then a 503 or a timeout counts the same
  as the notice), or
- its last good read (`last_ok_at`) is two days or more before that run (`checked_at`).

Everything is worked out from the stored portal statuses on each export; no date is configured. Readers: while
`outage` is set, say when the tenders were last read (until 2.38 also as the page's date where `tenders >= others`;
since 2.38 a live count and the page's date are the export's `today`: the count is of tenders still open that day,
and `outage.read` goes in the outage note). Until 2.38 readers were not to call a tender closed whose deadline fell on or after
its portal's `last_read` and had passed since; since 2.38 (issue #65) the export closes every tender whose closing
date has passed on the run date (`status` closed, history outcome `bids_closed`): show "Bids closed <date>". An export
without the fields (before 2.29) means nothing is known about an outage.

## 2.30: an NH number from MoSPI's report

Additive. `projects.min.json` rows and NHAI / MoRTH / NHIDCL card `facts` gain `nh_from_report` (absent when not
set): `[{nh, source, label, url, as_on}]`, the National Highway number MoSPI's Flash Report gives a record whose own
`nh` field, and name, give none (`sources/mospi_flash.apply_nh_overlay`; held rows that match several records or too
few places give nothing). The published `nh` is never changed. `plain.where.nh_note` (key `where.nh_from_report`) says
where the number comes from.

## 2.31: MoSPI's Flash Report on rail and metro

Additive. The Ministry of Railways' and MoHUA's rows of MoSPI's monthly Flash Report, linked one to one to rail projects
and metro phases / lines (`sources/mospi_transit.py`; a row that is not clear is held, never guessed).

- Rail cards: `sources[]`, `events[]` and the cost lineage can carry facts with source `mospi_flash` (the report's
  edition is the source url). A `target_completion` fact from it has `basis` `original` (the date set at approval) or
  `report` (the report's current date: revised, else original; `of: "original"` when the revised date was set aside,
  see 2.32). The report's dates fill gaps; a target from another official source stays the target.
- Metro cards: `sources[]` facts can have source `mospi` ("MoSPI Flash Report"); `metro.projects[]` gain
  `targets_from_report` (bool: the phase's target is the report's, no other source gives one).

## 2.32: rail, one page per work

- `rail/index.json` gains `merged` {old public id: kept public id}: projects that were the same work under two ids
  (`rail_registry.merge_duplicates`). The old id has no files; the site redirects its address to the kept page.
- `status_key` gains `survey` (in an official list of surveys taken up, nothing approved) and `dropped` (Parliament
  says it is not taken forward); neither is ever late or counted as being built.
- Data-quality flag `report_date_set_aside` (in `data_quality.flags[]`, keys `rail.dq.report_date_before_start`,
  `rail.dq.report_date_at_start`, `rail.dq.report_date_before_approval`, params `date`, `ref`): MoSPI printed a date of
  completion that cannot be one (before or on the start, or before the approval); the page does not use it.
- A target with `basis` `original` reads "MoSPI's original date" in `plain`.

## 2.34: readable tender titles

Additive. Tender rows (`tenders/<state>.json`, `tenders/<state>/<district>.json`), `tenders/index.json`
`most_extended`, the tender rows of project cards (the tender history) and the detail files `tenders/d/<id>.json`
gain `title_plain` {en?, hi?}: a readable title per language beside the official `title` (absent when the official
title is shown as it is). `title` keeps the official wording, with private people's names withheld under today's
`title_mask` rules; the same names are withheld in `title` and in every `title_plain` language
(`tender_titles.withhold`), and the export check fails when their counts of "[name withheld]" differ. A readable title
is an LLM rewrite checked against the official title (`tender_titles.py`), else a rule-based cleanup; English rewrites
of titles written in Hindi are not shown. Pages in Hindi show `hi`, falling back to `en`; the other languages show `en`.

## 2.35: Parliament's count, tenders, builders, corridor lengths

Additive, with four changed meanings marked "Changed".

```
index.json
  official            {nh_under_construction: null | {total: {n, km}, by_state: {<state>: {n, km}},
                       source: {title, url, date, label}}}
                      Parliament's state-wise count of national highway works under construction, every agency and
                      size (the newest stored Lok Sabha answer with that table; official_totals.py). Our own counts
                      cover only the records with a published status: show the two side by side, never as one figure.
tenders/index.json totals, states[], states[].districts[]
  extended_live       the live tenders whose closing date was pushed back (`extended` also counts those closed in the
                      last 60 days)
tenders/index.json states[], tenders/<state>.json (and its district files)
  own_portal_not_read null, or {portal, url, why: custom | login | robots | unsupported}: the state's own tender portal
                      is not read, so its page holds only what CPPP and the agencies' own sites list
builders/index.json rows[].items[]
  share               the builder's share of the contract: 1 on its own, a joint venture's published share
                      (config/builders.toml [[jv_share]]), or null (a joint venture with no published share)
  cr_own              cr x share, or null
builders/index.json rows[].value
  cr                  Changed: the builder's own value (sum of cr_own); a joint venture with no published share is
                      never added
  n                   contracts with an own value
  jv_n, jv_cr         the joint ventures with no published share and their full value, shown apart
projects/corridor-<slug>.json
  official_length     null, or {km, status, note, listed_as, source, url}: MoRTH's listed length of the whole road
                      (Lok Sabha Q.3258 Annexure-I; config/corridors.toml [[access_controlled]]); null where the list's
                      row is a part of the corridor (name_patterns) or the corridor a part of it (part_of_listed).
                      `length_km` stays the sum of the packages on record.
agencies/index.json rows[]
                      a row for MoRTH (its records with a published status)
```

Changed:
- A tender on an agency's own website (metro corporations, state departments) whose closing day had passed on the day
  that page was last read is `status` "closed" (those pages keep old notices).
- A GePNIC portal whose last run was not ok (blocked included) and whose last good read is two days or more old is
  down (`outage`), as in the 2.29 rules.
- `tenders/index.json` `outage.reason` is what most of the down portals met, one vote per portal; a state's or
  district's stays what the portals most of its tenders come from met.
- `builders/index.json` `rows[].value.cr`, above.
- Corridor rollups (`corridors.min.json`, corridor cards): O&M contracts never stand in for works packages; a corridor
  holding only O&M contracts has `works_packages` 0, no `length_km` / `cost_cr` from them, `all_complete` false and the
  rollup text `corridor.rollup.om_only`.
- Agency buckets: rail `survey` counts as `planned`, rail `dropped` as `unknown` (never `cancelled`).
- Highway cards' `plain.what`: in an expressway corridor a "Widening" package becomes `what.new_expressway` only when
  something says it is a new road: NHAI's Green Field type, its own name (new / greenfield / bypass / ring road /
  expressway, not a road named as a junction), or a `[[new_alignment]]` entry of config/corridors.toml (an outside
  source); never when its name, or its corridor entry's `widening_patterns`, says an existing road is widened. Being on
  MoRTH's access-controlled list or carrying a lettered NH number is not enough. NHAI's Expressways phase still makes a
  record a new expressway, except "N laning of <an existing> Expressway", which is `what.upgrade`.

## 2.37: tender titles in the site's other languages

Additive. `title_plain` (every tender row and detail file, as 2.34 and 2.36) carries bn, mr, te, ta and gu, and hi where
`tender_titles.py` made no checked Hindi title, whenever a translation passes its check and a judge's verdict that
counts; the export no longer needs I18N_TITLES=1 (I18N_TITLES=0 turns them off). The translations and the verdicts are
made by headless Claude Code (`i18n_cc.py`, prompt and judge version `cc-2026-12-06.1`), not the paid API; so are the
names and places that the 2.36 run left in English. The daily export translates and judges new texts the same way,
capped; what is not done is absent and the pages show the English, as before. Nothing else changes: same keys, same
checks, same marker rule ([docs/i18n/data.md](i18n/data.md)).

## 2.36: names in the site's other languages

Additive. The names the pages print, in Hindi, Bengali, Marathi, Telugu, Tamil and Gujarati (`name_i18n.py`; how they
are made and checked: [docs/i18n/data.md](i18n/data.md)).

```
i18n/names.<lang>.json          one per language: hi bn mr te ta gu
  contract_version, lang
  places      {<English name>: <name in the language>}   states and union territories, districts, Lok Sabha
              constituencies, metro cities, cities and towns (the map's labels)
  names       {<English name>: <name in the language>}   project, line and corridor names as the rows and cards write
              them (projects.min.json, rail/, metro/, corridors.min.json and a corridor's short name without its
              "(NH-…)", sh/, cr/), and the works of metro contract awards (metro/awards.json `what`)
i18n/places.<lang>.json         the same places as a reviewable table
  rows[]      {name, local, origin, ref?, kind, state}
              origin: strings (a state's name from the site's reviewed strings), lgd (a district's name in its state's
              own language from the Local Government Directory, `ref` its LGD code), model (written in the language's
              script by the LLM: flagged so, checked by its consonants against the English)
index.json files.i18n           {names: "i18n/names.{lang}.json", places: "i18n/places.{lang}.json", langs, coverage:
                                 {<lang>: {place: [shown, wanted], name: [..], title: [..]}}}
geo/places.geojson features[].properties.names
                                {<lang>: name} for every language with one (was GeoNames' Hindi and Telugu only)
title_plain (every tender row and detail file, as 2.34)
                                may gain bn, mr, te, ta, gu, and hi where tender_titles.py made no checked Hindi title
                                (made and checked, but not exported unless the export runs with I18N_TITLES=1: see
                                docs/i18n/data.md; readers must accept them whenever they appear)
```

Only checked translations are exported: every number, NH / SH / NE number, code and short form of the English (kept in
Latin letters) and every name in it (found again by its consonants, read across scripts) is in the translation, in the
language's own script, and a second, independent reading by another model request passed it (meaning, relations,
names not changed), and no reviewer listed it as wrong (`config/i18n_rejected.toml`); a place or name without one is
absent, and the pages show the English, as they do for a text the source cut short with "…". The keys are the
English texts as exported: a page looks a name up by the text it would otherwise print (the app also matches " - " /
" – " spellings and a name it cut short with "…"). A `title_plain` language carries the official title's count of
"[name withheld]" (`tender_titles.withhold` drops one that does not), and the tender export check accepts the seven
language keys. Pages keep the official English name visible beside a translated one (`lang="en"`).

## 2.39: news articles and drawn metro corridors

Additive only (2026-12-09).

**News** (`tracker news export`, `src/infra_tracker/news_export.py`; the files carry `note: "news 2.0"`). Articles are
researched, written and checked by headless Claude Code and stored as drafts; only those the owner approves
(`tracker news approve`) are exported. With none approved, `news/index.json` has no rows and the site builds no News
section (no `/news/` pages, no feed, no "In the news" lists).

```
news/index.json      { note, generated_at, count, rows: [row], by_project: {project id: [slug]},
                       by_builder: {builder slug: [slug]} (2.42: the articles that link a builder), preview_drafts }
row = { id, slug, type, type_label, sector ("road" | "metro" | "rail"), states, date (the event's), published
        (YYYY-MM-DD, the day it was approved), headline, dek, image (its first picture, data/news/img/...),
        projects [{kind, id}] }
news/s/<slug>.json   row + { projects [{kind, id, href, name}], draft_preview (true only in a local preview), lede, sections [{subhead, note (where a block's facts come from, when only reports
        give them) | null, paragraphs, bullets, table {columns, rows} | null}], key_facts [{label, value}],
        timeline [{date, event}], sources [{name, url, tier, date}] (official and primary documents and our own pages
        only; never a news site), sign_off {text, href}, pictures [{kind (line_map | route_map | map | estimated_map |
        chart | timeline), src, caption, w, h}], share {src, w, h} (news 2.3; only with a route_map), size (big | small),
        links [{text, href, kind (builder | package | metro | rail | corridor), name}] (2.42) }
news/img/<id>-<kind>-<fingerprint>.svg   the pictures, drawn by code from our own data (no photos, no map tiles); the
                     name carries a fingerprint of the content, so a redrawn picture gets a new address (read `src`,
                     never build the name); 2.43: news/img/<id>-line_map-<fingerprint>.png, the style-v2 map of the story's drawn metro lines (our own
                     drawing on OpenStreetMap data, as the line pages show it); news 2.3:
                     news/img/<id>-route_map-<fingerprint>.png, a rail or road story's road or railway traced where it
                     runs, in the same style (news_maps.py over the national OpenStreetMap context): the project's own
                     line, the OpenStreetMap road carrying the story's highway number or the railway between the places
                     the record names (kept only within 25 % of the stated length), or a line Kaam Chalu Hai traced from
                     an official document (dashed, credited); the story's places named first, the road's number, a
                     locator of India in a corner; drawn 600-640 px wide and shown at 1.5 times (900-960 px). With no
                     line to trace it names the places and draws none: a rail or road story's two ends are never joined
                     by a straight line (an earlier estimated_map PNG did; it is no longer written).
                     news/img/<id>-share-<fingerprint>.png (news 2.3): the article's `share` card for link previews
```

`links` (2.42, `news_links.py`): the first mention, in reading order (lede, key facts' values, then each section's
paragraphs, bullets and table cells), of each page of ours the text names: a builder with a builder page (its name,
the name without "Ltd", or a spelling `builders/index.json` lists in `also_written`; a firm held back has no page and
is never linked), a package by its number ("Package VIII") when the story's corridor has one package of that number,
the story's own package, line or stretch by its two ends, and the story's corridor by name or alias. `text` is the
words exactly as printed; the site links the first whole-word occurrence of each `text` in the same order, once.

`preview_drafts: true` marks a local preview that includes unapproved drafts (`--preview-drafts`):
`scripts/publish-data.sh` refuses to publish it.

**Metro routes drawn from `data/corridors/`**: see `metro/lines.min.json` `route` "corridor" and the card's
`metro.route.corridor` in "Metro and RRTS (2.4)".

## 2.46: the Railway Board's Pink Book

The Railway Board's "Pink Book", *Works, Machinery & Rolling Stock Programme of Railways 2024-25* (Ministry of
Railways), one PDF per zonal railway and production unit, read by `sources/pinkbook.py` (`tracker pinkbook fetch | parse
| link | status`; docs/architecture.md). 2024-25 is the last edition with one line per work; from 2025-26 the book lists
only umbrella works. The owner decided on 19-Dec-2026 to use it while the Railway Board had not answered the request for
permission (mailed 26-Nov-2026, reminder 04-Dec-2026): every page that shows its figures credits "Ministry of Railways
(Railway Board), Works, Machinery & Rolling Stock Programme 2024-25 (Pink Book)" (`credit`) and links the zone's PDF.

Amounts: the book prints ₹ thousand (Indian grouping, "1751,77,54"); every `*_cr` here is that figure / 10,000, exact to
the thousand (at most 4 decimals), nothing else rounded. A work's figure is the sum of its funding lines (capital, the
railway funds, extra-budgetary resources, deposits), as printed. Works of less than ₹50 crore each are printed only as
lump totals and are not listed; lump sums and the plan heads' totals are not works.

```
pinkbook/index.json
  contract_version, generated_at, today
  edition            "2024-25R" (the book of the July 2024 Budget)
  year               "2024-25"; outlay_year "2024-25"; outlay_prev_year "2023-24"
  spent_upto         "2023-03-31": the expenditure is to the end of March of the year before last
  published          the day the zones' PDFs were last changed on the Railway Board's site ("2024-08-14")
  publisher, title, credit, source_page (the book's index page on the Railway Board's site)
  totals             {works, sanctioned_cr, spent_cr, outlay_cr, outlay_prev_cr, linked (works with a rail page),
                      line_works (new line, gauge conversion, doubling, traffic-facility and metropolitan transport
                      works of the zonal railways: the ones that can be a rail project), over (spent to `spent_upto`
                      more than the sanctioned cost; never for lease payments or investments, plan heads 22 / 62),
                      pending (marked "#": money only after due processes / mandatory approvals), new (a new work or
                      new purchase of the year), unspent (nothing spent by `spent_upto`)}
  zones[]            {code (the book's file code: CR, SER, METRO, ICF, RB ...), name, kind (zone | metro | unit), url
                      (the PDF), file_no, works, sanctioned_cr, spent_cr, outlay_cr, linked, over, pending, new}
  heads[]            {no (plan head number, "15"), label ("Doubling"), works, sanctioned_cr, spent_cr, outlay_cr,
                      linked, over, pending, new}, in the book's order
  checks             {heads_checked, heads_matching}: plan heads whose year's outlay, added up from the items, equals
                      the book's own summary page (budget sources only: no extra-budgetary money, no deposits)
  files              {works: "pinkbook/works.json"}
pinkbook/works.json
  contract_version, edition, count, cols, rows (arrays in the order of cols):
  id                 stable id of the work (sha of the book and its item number)
  zone               the book's code (zones[].code); item the item number as printed ("30")
  head               plan head number; stage in_progress | new (works), programmed | new_acquisition (machinery,
                     rolling stock), or null
  pending            1 when the book marks the item "#"
  title              the work's English name as printed, lines joined (null: printed in Hindi only)
  km                 the length when the name states exactly one
  cost_cr            sanctioned cost; spent_cr expenditure to spent_upto; outlay_prev_cr the year before (revised);
                     outlay_cr the year's outlay (budget); null where the book prints ".."
  page               the PDF page the item starts on (link: zones[].url + "#page=" + page)
  project            the rail project's public id when the work is linked to one (and the export has its card)
  ref                the umbrella / earlier Pink Book item it is sanctioned under ("57/2019-20/NR"), as printed
```

Rail cards (`rail/projects/<id>.json`) gain `pink_book` (null when no work is linked):

```
pink_book  {edition, year, zone, zone_name, item, title, plan_head, plan_head_no, stage, pending_approval, km,
            sanctioned_cr, spent_cr, spent_upto, outlay_prev_cr, outlay_prev_year, outlay_cr, outlay_year,
            lines [{alloc (as printed: "Cap.", "EBR(IF)" ...), sanctioned_cr, spent_cr, outlay_prev_cr, outlay_cr}],
            url (the zone's PDF), page, published, credit, source_page, quote (the printed money lines)}
```

and, from it, a `cost_lineage` row {kind "sanctioned", basis "total_project_cost", as_of the book's `published` day,
source "rail_pinkbook", source_label "Railway Board, Pink Book 2024-25", source_url the PDF, evidence the printed lines}
and a first `sources` entry (kind "official", the PDF, the item and page in `title`). Nothing else on the card changes:
status, the cost the card leads with (`plain.cost`), revisions and the late rules do not read the Pink Book. A site may
show the book's sanctioned cost where the card has no cost of its own, saying where it comes from.

Linking (`tracker pinkbook link`, daily, no network): a work of a zonal railway's new line, gauge conversion, doubling,
traffic facility or metropolitan transport heads is linked to one rail project only when exactly one fits (the MoSPI
report's rules, sources/mospi_transit.match_rail: every place of the project's name in the work's name and half the
work's places in the project's, the kind of work (a plan head names it when the title does not: a bare "Katni-Singrauli"
under Doubling is never the 3rd and 4th line), the length, the zone when the project names one, the cost within 25 %
when both have one); two works on one project are both held. Works without a page stay in `works.json`.

## 2.45: the agencies' own lists: documents and NIT details

Survey of 17-Dec-2026: `docs/research/tender-sources-2026-12-17.md`. Since the GePNIC portals put a captcha in front of
every tender list (24-Nov-2026), the agencies' own lists are the only live tender sources; three more are read:

```
portal       state          what the list gives
cmrl_web     Tamil Nadu     CMRL's notices inviting tenders (Project and O & M, the first page of each category):
                            reference, work, published and last-submission dates, NIT / corrigendum / pre-bid links
hridc_web    Haryana        HRIDC's active tenders (Haryana Orbital Rail Corridor): reference with its Haryana e-tender
                            id, work, start and end date, corrigenda and documents
brpnnl_web   Bihar          the first page of BRPNNL's tender grid (bridges): reference, work, expiry date, notice PDF
msrdc_web    Maharashtra    the first page of MSRDC's tender grid: number, work, publication and last-submission
                            dates, notice PDF (EMD and period from the notice; no single value for a notice that prints
                            the cost of several works)
```

MP Metro's awarded-tenders table (Bhopal, Indore: date of the letter of award, contractor, no amount) is read by the
metro step (corporation `mpmrcl`) as award facts on the metro pages, like CMRL's; it adds no tender row.

What the detail file (`tenders/d/<id>.json`, `source` "site") gains, from the publisher's own pages only:

- `docs`: the documents the list or the tender's own page links (NIT, corrigenda, addenda, BOQ, drawings) as
  [{name, url, kb}] on the publisher's website (https, its own host); `docs_public` true. A portal's session link is
  never a document; a land-acquisition, plot or khasra document is never linked (nor requested).
- `money.value` with `value_basis` "approx_cost", `money.emd` and `terms.period_days` from the NIT when the list prints
  none: the first pages of each open tender's NIT (a PDF on the publisher's site) are read once per document for
  the approximate cost of work, the bid security / EMD and the period of completion. RVNL's list states the bid
  security and the period in its notice summary, NHAI's tender detail sometimes the EMD; they are taken from there.
- the bid opening date where the list gives one (RVNL's notice).

Row fields, no new key: `est_cost_*` follows the NIT's value (basis `tender_value`, not an estimate); `extensions`
(`extensions_basis` "diff") also counts a bid due date the agency's page moved past the portal's copy of the same
tender (same reference or e-tender id; the portal's copy is frozen at its last read of 28-Nov-2026), and a revised
bid due date the agency's own page prints (NHIDCL). Only one copy of such a pair is listed (unchanged since 2.35: the
agency's, unless the portal's copy closes later).

### FreeTender's open data (2.45)

The owner decided on 17-Dec-2026 to use FreeTender's open data (freetender.net/open-data, monthly CSV files, CC BY
4.0): FreeTender read these notices from the GePNIC portals (and PMGSY's), which show us a captcha. `sources/freetender.py`
keeps India's transport works by the original portal's org rules and the title classifier (`config/freetender.toml`).

```
row.portal          "freetender"; row.tender_id the portal's Tender ID ("2026_MPRDC_552830_1"); row.ref null
row.aggregator      see the row above; also on most_extended entries and on project tender history entries
row.closing_*       a day ("2027-01-11"): FreeTender's times mix India's time and UTC under one label, so no time
row.extensions      a later closing date in a later file, or later than the portal's frozen copy (basis "diff")
detail.source       "aggregator"; detail.page FreeTender's notice page; detail.aggregator (no `read`)
history outcome     closing_passed {date, read}: past its closing date, per FreeTender as last read (never
                    bids_closed while FreeTender's dates do not follow every corrigendum)
index.totals        via_aggregator, via_aggregator_live (of the transport rows / the live ones); also on states[]
index.aggregators   [{key, name, site, licence, licence_url, credit, corrigenda, last_read}]
index.portals[]     key "freetender", status "aggregator", last_read: the day its files were last read
```

Copies of one tender (the portal's frozen copy, an agency's own list, FreeTender's) are listed once: the latest closing
day; on a tie the agency's own list, then the portal's copy, then FreeTender's. FreeTender's rows make no news story.

## 2.44: drawn pictures of highways and rail

One picture per highway package card, corridor card and rail card that has a line to draw, in the metro pictures'
style v2 (`route_pictures.py`): the work in its colour on a white casing (highways blue, rail purple), solid where the
line is NHAI's published alignment or runs along OpenStreetMap's railway, dashed where it is approximate; towns and
villages (the larger with their local-language names), national highways with their numbers where they cross or pass,
rivers (named where they cross), lakes, forests, other railways and airports from OpenStreetMap (`picture_context.py`,
the country extract; ODbL); a title chip, a scale bar and a credit line. Our own drawing; nothing is traced from
anyone's map.

```
projects/<id>.webp             a highway package: its route strong, the rest of its corridor paler; the chainage of its
                               ends and km marks where the corridor's neighbouring packages say which end is which and
                               the drawn length agrees with the chainage, else the places its name gives at its ends
projects/corridor-<slug>.webp  a corridor: its drawn packages in two shades, numbered (P1, P2 ...)
rail/projects/<id>.webp        a rail project: along the railway as OpenStreetMap maps it between the stations its name
                               gives (rail_route.py), with the stations on the line; else the registry's straight line
                               between its end stations, dashed

card.picture   { path (the WebP, relative to data/), w, h (pixels), basis }
  basis        nhai         NHAI's published alignment (the card's geometry)
               approximate  the card's route_approx line (not the alignment)
               osm_rail     along OpenStreetMap's railway between the end stations the project's name gives
               straight     the rail registry's straight line between the end stations (not the alignment)
```

A rail line is drawn along the railway only when it is believable: both end stations found by name among
OpenStreetMap's stations and within 600 m of a railway; the route at most 1.45 times the straight distance plus 10 km
(1.8 times where the published length agrees within 0.75-1.3 times), and at most 1.5 times a published length; a new
line or bypass mostly (60 %) on railway mapped as under construction or proposed unless its published length agrees and
it runs fairly straight; a high-speed line or freight corridor always needs the 60 %. A name with several stretches
("A – B & C – D") is drawn stretch by stretch, every stretch found. The card's `geometry` and `geometry_info` are not
changed: the picture may follow the railway where the map still shows the straight line.

Without the national context on the machine that exports (`tracker corridors national-context <extract>`, written to
`data/osm/national/`, not in git), cards carry no `picture`. Pictures are lossy WebP (quality 85; the metro pictures
stay PNG) and cached by everything they are drawn from, so an unchanged card keeps byte-identical bytes from day to day
(`data/corridors/check/pictures-cache`). They live with the per-project files (served from R2, "Served per-project
files (2.22)"), but travel in their own bundle on the release, `site-pictures-<sha12>.tar`, published only when they
change (`docs/deploy.md`, "The data bundle"): a reader of the daily data bundle alone gets cards whose `picture` file is
missing, and should show none.
