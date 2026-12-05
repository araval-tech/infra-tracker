# Design

Recorded from the built app (`src/app/globals.css`, components). The world is inherited from the analyst page
(`web/DESIGN.md`: Indian national-highway signage, the kilometre stone with its yellow NH cap), warmed and simplified
for citizens on phones.

## Tokens (`:root`; dark under `prefers-color-scheme` guarded by `:not([data-theme=light])` and `[data-theme=dark]`)

Two themes since 01-Dec-2026 (the motion redesign, `docs/redesign/`): **Field Atlas** is the light theme (survey
paper, sage land, ink, serif headlines, mono caps tags), **Night** the dark one (asphalt, relief, the NH-yellow cap as
the only accent). Contrast checks: `docs/redesign/palettes.md`.

| role | Field Atlas (light) | Night (dark) | use |
|---|---|---|---|
| `--ground` / `--surface` / `--surface-2` | #f5f2e4 / #fbfaf3 / #ecebda | #0e0f0d / #171815 / #20211d | survey paper; asphalt |
| `--ink` / `--ink-2` / `--muted` | #243922 / #3b4c37 / #526247 | #efece4 / #cdc9be / #a8a397 | text; muted ≥ 4.5:1 |
| `--cap` | #e2a400 | #f2b705 | NH yellow: only "today", the selected route, focus (Night) and the brand stone |
| `--late` / `--late-text` | #983d1f / #8f3517 (terracotta) | #e7624b / #f08b78 | late only, always with an icon and words |
| `--ontime`, `--open` | #285994, #3e8651 | #5087e3, #21b58f | under construction on time; open to traffic |
| `--done`, `--notstarted`, `--notstarted-2` | #747b69, #3b4c37, #6a7360 | #7f7e75, #cdc9be, #8f8b80 | completed (recedes); not started (dashed) |
| `--map-sea` / `--map-land` / `--map-outline` | #f5f2e4 / #e5e8d1 / #4a5b44 | #0b0c0a / #1c1e19 / #8a8676 | around India; SoI land, outline |
| `--map-state` / `--map-state-band` | #727d66 / #d6dbc1 | #a6a293 / #33352d | state boundary: dash-dot line over a soft band |
| `--map-label` / `--map-halo` | #3b4c37 / #e5e8d1 | #cdc9be / #1c1e19 | place labels and dots; label halo (= land) |
| `--map-relief-*`, `--map-sky`, `--map-horizon` | sage shading, #e4e0cd, #ece8d7 | black / #8a846c shading, #07080a, #191b17 | high tier: hillshade, globe sky |
| `--rail` | #6a4ea3 | #b49be0 | rail works being built (map, rail mark); never a highway status |
| `--fast` | #243922 | #efece4 | fast trains: the railway symbol (this line with `--surface` ties); neutral, told apart by style |
| `--metro-neutral` | #4f6276 | #9fb1c4 | metro lines whose name gives no colour |
| `--firm` | #2b7440 | #8fcf9c | "verified" tick in the event log |
| `--font-head` / `--tag-font` | Georgia, 'Noto Serif', serif / system mono | Barlow / Barlow | headlines; small caps tags. Indian scripts: their own Noto Sans for both |

The three status hues (late, on time, open) pass `validate_palette.js` all-pairs in both themes, on the land and on
the ground. Everything else on the map is neutral and separated by line style, so the national picture reads as
"colour = being built now".

## Type

Barlow 400/600/700 (self-hosted), Barlow Condensed 700 for money figures and the NH stone. A Noto Sans subset supplies
₹, arrows and ≈, which Barlow lacks. Body 17 px; the home headline 27–44 px, one sentence with the late count in
`--late-text`. Dates DD-MMM-YYYY; money ₹ crore/lakh with Indian grouping.

## Encodings (map, key, chips, share cards)

Solid colour = being built or open; red, thicker = late; grey thin = completed; dashed = not started (long dash:
builder chosen; short: no builder yet); dotted = terminated / no status; dotted grey, off by default = older MoRTH
and NHIDCL records. Routes without published geometry are never drawn. State boundaries are the only band on the
map: a thin dash-dot line on a soft warm band (no route uses either); a searched state's edges get a soft NH-yellow
band. Places: a dot and a label with a land-coloured halo; New Delhi a heavy ring, state capitals a ring, cities a
solid dot, towns a small muted dot; state names small capitals in `--muted`. A searched town gets a yellow dot and
bold label; towns on a project's route are set in `--ink`, 600. Status chips are small stone tablets
(rounded top, square foot) with an icon and words.

Metro lines take their **own colour** when the line's name gives one ("Purple Line", "Line 1 (Yellow)"), else
`--metro-neutral`; a surface-coloured casing sets them apart from highway status lines. Open (partly or fully) =
solid, being built or approved = dashed, status not confirmed = dotted, route approximate (OpenStreetMap has only part
of it) = faded and dashed. Stations are small hollow dots from zoom 10.5. Station names: all from zoom 10.5;
on metro line and city pages the interchanges and end stations are named already at the city view (from zoom 8.5,
placed before town names, collision-managed), without OSM's "(Pink Line)" suffix. Rail: works being built `--rail` dashed (the
approximate station-to-station lines; the 4 exact OSM corridors solid), late ones `--late`, commissioned works thin,
faint and dashed in `--done`, sanctioned / no status dotted grey. **Fast trains** (the Mumbai–Ahmedabad HSR, the Delhi–Meerut Namo Bharat, semi-high-speed
rail) take the railway symbol: a thick `--fast` line on a `--surface` casing with `--surface` ties dashed along its
middle (neutral, so it never reads as a status; its width and ties set it apart from the thin dashed "not started"
lines); approximate or sanctioned-only lines are faded without ties; stations hollow `--fast` dots from zoom 10.5.
**Approximate highway routes** (`geo/approx.geojson`,
a package's `route_approx`) appear only on corridor and project pages, dashed and faded, with a legend pill
("Approximate line, not the real alignment") and a tooltip; the national map shows published routes only, because
there dashed already means "not started".

## Evidence (contract 2.6)

The backend attributes PIB / Parliament / news events to projects by rule, which is right about four times in five (the
LLM step is pending). So a plain-language story sentence may only rest on an event that is:

1. **curated** (`curated: true` / extractor `curated`, from `config/corrections.toml`, with source URLs), or
2. **high-confidence**: `confidence >= 0.8`. Today that is tender-portal records (0.8) and curated corrections (0.95);
   rule extraction tops out at 0.75 (PIB / Parliament base 0.6, +0.1 when the date is stated, +0.05 for a strong name
   match, −0.15 when the passage names several projects), so no rule event passes on confidence alone, and an LLM event
   (0.75 with a verified quote) would not either, or
3. a **direct PIB match**: a PIB source with `quote_verified` whose **release title** names this project (or, for an
   event inherited from its corridor, the corridor or one of its aliases): a stem of two or more place words, or an
   acronym such as VME. A quote naming the project does not count on its own: that is what the rule extractor already
   matched on. A name preceded by "on", "along", "near", "across", "over", "under", "at" or "part of" does not count
   ("foot over bridges on the Delhi–Saharanpur–Dehradun Expressway" is about works on the road), and when the title
   says what happened ("dedicates", "approves", "lays foundation", "receives bids"), the event must be of that kind
   ("PM dedicates … section of Delhi Mumbai Expressway" is not a foundation stone for the whole road). On 09-Nov-2026
   this lets 52 of 489 sourced events feed the story (36 tender records, 11 PIB titles, 5 curated).
4. **promoted** (`promoted: "official" | "corroborated"`, confidence 0.85, backend `enrich_export.promote`, 2026-11-25):
   (a) the quote is verified; (b) its date is in the quote (a news award / L1 / termination may use the article's
   date, shown "reported <date>"); (c) the quote has a word that states this event (awarded / LoA / letter of
   acceptance or award, terminated / foreclosed, opened / thrown open, inaugurated / dedicated to the nation,
   commenced / appointed date, completed / CC issued / PCOD, foundation stone, declared L1 / lowest bidder) and none
   that makes it another; (d) not a headerless table row (one cell must hold the word and the date); (e) an LLM
   reading of PIB, a Parliament answer or an NHAI / MoRTH page, or (any verified event) a second independent outlet
   with the same project, type, date ±7 days and amount ±1% (one outlet's URLs count once; curated never
   corroborates). A package match by place names alone stays at 0.7 and is never promoted.

Everything else stays in the **event log** (folded: "12 items, 3 verified") with a dashed "Possible match, not yet
verified" tag, its source link and its quoted words; a page that holds some back says "N possible matches not verified
yet: see the event log" in one line, which opens it. When the gate empties a section, the registry's own answer stands in ("Scheduled completion … (NHAI's data)",
"Complete in NHAI's data; no sourced opening date …"), else "No public record found yet". Story lines are matched to
their events by date, title and source URL (`scripts/prepare-extra.mjs`; the build prints how many pass). Cost figures
follow the same rule (NHAI's own figure always shows); identical figures from several sources collapse into one row
that lists them all, and figures that fail the gate are listed in the event log ("Cost figures found, not yet
verified"), never in the cost section. **Reconciliation notes** ("Where the records disagree" / "Worth knowing" at the
top of a page) appear only when the event they rest on passes the gate; a note resting on an unverified event is shown
only on that event's row in the log ("If this match is right: …"). A tag is not enough: nothing unverified is shown
above the event log (on 09-Nov-2026, 9 of 55 notes qualify for the top box). Headers, rollups, cards, search, share
images and the home teaser use registry data, tender records or gated events only. Metro and rail figures
come from their own pipelines with verified quotes and are shown with those quotes.

**What the page leads with** (`deriveLead`, `scripts/prepare-data.mjs`; decided 2026-12-03/04): a gated opening leads
("Opened 13-Apr-2026"), and so does a gated **completion** of the whole work stated by a Parliament answer, PIB,
NHIDCL's register or a curated entry on a record its agency does not show as open (no status, being built, or a
cancelled contract): "Completed 30-Sep-2024" with its source. The agency's own status is never hidden: it is the line
under the lead ("NHAI's list still shows it as being built …", "MoRTH's own record gives no status (last updated
17-Mar-2018)."). A **curated entry leads even when its only source is news**; the date tile names that source
(the outlet and its date), and `config/corrections.toml` asks for official sources first and a `note` saying when only
news exists. A source link a person found to be about another work is taken off the project in
`config/rejected_links.toml` (it leaves the card, "where it stands", the notes and the audit).

Costs: the lineage draws every figure on one ₹ scale, NHAI's first; "=" / "≠" against NHAI's figure follow the
backend's `cost_summary.comparisons` (a package sum is never the same basis as a whole-road figure), so differing bases
are never called an overrun. Rail: a Cabinet total for several projects reads "Part of a ₹X approval covering N
projects" and is never split; a lower Lok Sabha figure is never called a cut.

## Brevity (25-Nov-2026)

A reader wants the answer, then the proof. Every page follows these rules; the evidence rule above still holds.

1. **Say each fact once.** The status lives in the chip; the scheduled date and the outcome in the one-line verdict;
   every other date in the one timeline. No section repeats another ("Status now", "When will it be ready?", "Is it
   late?" and "What's next" are gone as separate sections on project pages).
2. **Lead with the answer**, in this order: status chip, one-line verdict ("Due 18-May-2023 · Opened to traffic
   13-Apr-2026 (trial), inaugurated 20-May-2026 · 2 yr 11 mo after the scheduled date"), cost, work done. Corridor pages:
   the rollup, "Due Aug-2021 – Nov-2024 · N packages late", the summed cost.
3. **One small source marker per fact**: a 12 px arrow after the fact (a 24 px target that doesn't change the line
   height), linking the source. The publisher and date are in its tooltip and accessible name ("Source: DeshGujarat,
   14-Apr-2026 (opens in a new tab)"); no visible "Source" or "(opens in a new tab)" words. Only the event log keeps
   the publisher's name visible, because there the publisher is the point.
4. **Human titles.** "Delhi–Vadodara Expressway · Package 31", the end places as a subtitle ("Pratapnagar – Dodka"),
   NHAI's official name in small type under "Official name" (`humanTitle` in `scripts/prepare-views.mjs`, where the
   corridor and the package label are known; else the official name). Search, cards, share images and the map use
   the same title.
5. **Words people may not know are inline tooltips** (`Term`: EPC, HAM, PCC, total capital cost, late, …). No glossary
   block on pages; the About page keeps the full list.
6. **At most one note line**, shown only for a real conflict: NHAI's record is older than a verified source ("NHAI's
   list still shows it as being built (100% done) as of 25-Nov-2026.", NHAI's own wording “Under Construction (AD
   issued)” in the line's tooltip), or a verified source disagrees with it. Data-quality flags that the status already
   says (work done 100%, no new date published) are not repeated, and cards carry no "data may be out of date" tag.
7. **Legends are swatches, not sentences** (home line key, map legend pills).
8. **Secondary lists fold**: the event log ("12 items, 3 verified"), nearby tenders, a metro line's sources and
   recorded changes, the tender portals. "N possible matches not verified yet: see the event log" is one line that
   opens it.
9. Words are plain and short; every string is in `src/i18n/en.json` (the backend's sentences in
   `src/infra_tracker/strings/en.json`). See "Words" below.

### Hide contradictions and empty records (25-Nov-2026)

- **No progress on what is open or done.** A work-done figure or bar shows only while work is under way (being built,
  work done awaiting sign-off, a cancelled or re-awarded contract, no status): never on "Done", "Open, some work
  left" or a verified opening. NHAI leaves 0% on old completed records (`showsProgress`, `project-card.tsx`; the OG
  cards follow it).
- **Records with no published status** (NHAI "No status given", rail `not_published`, metro `not_confirmed`) stay out
  of default lists, cards and place views: each list ends with one line, "N more records with no published status",
  that opens to them (home story, place view, corridor packages, rail list, metro index and city pages). Counts next
  to a list count what it shows. The map keeps drawing them in their existing faint dotted styles (not behind the
  older-records toggle): nine of the 24 unconfirmed metro lines are running lines (Delhi Yellow, Hyderabad Blue and
  Green, Pune Aqua and Purple, Kolkata Blue and Orange, Chennai Green, Mumbai Line 1), and hiding them would make the
  map look wrong to people who ride them; the toggle is also a road-only control.

### Words (25-Nov-2026)

Status colours and keys are unchanged; only the words changed. Official terms stay in tooltips (glossary `Term`s,
the note line's tooltip) and in quoted source text.

| was | now |
|---|---|
| Under construction, late / on time | Being built · late / Being built · on time |
| Under construction (alone; metro, rail) | Being built |
| Work done, not marked complete | Work done, awaiting sign-off |
| Open to traffic, final completion pending | Open, some work left |
| Completed | Done |
| Builder chosen, work not started | Builder chosen, not started |
| Approved, builder not chosen yet | Approved, no builder yet |
| Contract terminated | Contract cancelled |
| Status not published / not confirmed | No status given |
| Rail: Commissioned / Partly commissioned / Sanctioned | Open / Partly open / Approved |
| balance work | remaining work |
| appointed date | work start date |
| LoA, Letter of Award / Acceptance | contract signed |
| PCOD, provisional completion | opened provisionally |
| AD issued | work started |
| re-tendered | put out to bid again |
| L1, lowest bidder | lowest bid |

Event titles the backend stored with older words are shown in today's words (`plainTitle`, `src/lib/format.ts`); source
titles and quotes are never rewritten.

Measured on 25-Nov-2026 (visible text in `<main>`, without the map and screen-reader-only text): the Delhi–Vadodara
Package 31 page went from 453 to 323 words (264 without the maintenance tender now linked to it), the home page from
1,172 to 723.

### What the page leads with (`deriveLead`, `scripts/prepare-data.mjs`)

NHAI's status stays NHAI's and is always shown, but a verified event newer than it decides the chip, the verdict, the
map colour and the national counts:

- **Opened**: a verified opening, trial opening or inauguration of the package (curated, or passing the evidence gate).
  NHAI "under construction" becomes open to traffic; the delay is measured from the scheduled date to the first
  opening (to the nearest month), not to today. A corridor's own opening is reused on its packages only where NHAI
  already shows them done (the Ahmedabad–Dholera rule); a package NHAI still shows under construction is not flipped by
  its corridor's inauguration (the corridor page says "NHAI's list still shows N packages not finished").
- **Re-awarded**: the old contract ended (terminated in NHAI's data, a verified termination, or a verified
  remaining-work figure) and a verified award came more than 180 days after NHAI's own: "Old contract ended; remaining
  work re-awarded to Ashoka Buildcon on 09-Nov-2026 (₹866 crore, 18 months)". The old contract's delay is history, not
  a running counter; a remaining-work figure is never compared with the original total capital cost.
- **Lowest bid** (`bid_l1`) / **put out to bid again**: "Put out to bid again; Ashoka Buildcon made the lowest bid
  (₹1,465 crore), contract not signed yet"; the status stays NHAI's ("Contract cancelled").
- **Newer official status** (`pickReportedStatus`, `scripts/lead-rules.mjs`; decided 2026-12-04): on a stale record (no
  status published, or an agency record older than the report) an official periodic register's dated status for the
  whole work leads the status box: "Being built · as of Oct-2026 · MoSPI Flash Report, October 2026" (MoSPI's monthly
  Flash Report, NHIDCL's monthly register). Only when strictly newer than the record and than any status already read
  from a register; never news; a completion still leads first. The agency's own status stays as the tile beside it
  ("MoRTH's record · No update since 2018 · NHAI Data Lake"); the chip, the counts and the map keep the record's status.
  When the agency publishes no completion date, the finish tile shows the register's target month ("Target Aug-2026 ·
  3 mo past the report's target", `reportTarget`); an agency date stays the promise and the register's revision shows
  in the promise replay. The home and list late counts keep the record's own status and date (unchanged).
  Rail and metro pages (added 2026-12-05): there is no agency record there, every fact is a document, so the Flash
  Report's railway and metro rows are one more official source in the rail and metro registries
  (`sources/mospi_transit.py`), under the same rules: a newer "ongoing" listing leads over an older sanctioned or
  unpublished status (never over a completion); the report's dates are the target only where no other official source
  gives one (they are listed beside it otherwise); its revised cost can raise the cost shown, never lower it. The
  status the registry resolves is the page's, so chips, counts and the map follow it.
- **Work done, awaiting sign-off**: under construction at 99–100% work done in NHAI's own numbers. Its own status
  (`work_done`, drawn in the completed grey, a little heavier); "Was due …", no running "late by" counter (we don't
  know when the work finished).

The home headline counts under-construction projects after these rules: on 25-Nov-2026, 231 of 355 (NHAI's own list:
249 of 373). "What this means" says what is left out, in one sentence.

## Components

- Map controls (both pages): a stack at the map's top right, 44 px buttons: zoom in / out as one grouped tile,
  then "Back to all of India" and replay (home) or "Show the whole route" (project). Focus ring 3 px `--focus`;
  a control at its limit is `aria-disabled` and greys out.
- Map filters (home): one chip bar at the map's top left, the only control for what the map shows: Roads,
  Expressways, Rail, Metro, Fast trains. Each chip is a `<button aria-pressed>` (a 38 px pill; on phones 44 px with the
  count under the label) with a swatch that
  mirrors the line encoding (roads and expressways share the status colours: they differ by filter, not style), the
  label and the project count (en-IN; the title and screen-reader text add how many are on the map). Expressways read
  "52 expressways · 294 packages": an expressway is built as several packages (contract 2.7 `expressway_unit`). On: `--surface`,
  solid `--ink` rim; off: see-through, dashed rim, greyed swatch, `--muted` text. A category without projects gets no
  chip; one with nothing drawn is `aria-disabled` with the reason. Phones scroll the bar sideways inside itself (edges
  fade); from 1024 px it wraps. The place pill sits below it; the selection is in the URL (`?show=roads,expressways`,
  `show=none`; no `show` = everything). The bar sits outside MapLibre's container, so pressing or dragging it never
  pans the map. "Older records" stays a checkbox in the key column (they are roads: shown only with Roads on).
- Home (living map, 01-Dec-2026): search first. A mono kicker, the headline "Find infrastructure projects near you",
  one line saying search needs no location permission, the large search combobox, "Use my location", and "Browse by
  state" (a fold listing every state hub with what is being built and how much is late). Then the answer: the late
  sentence with its count ticking up, the metro line, "How this is counted". On wide screens the map fills the window
  behind a 420–500 px text column (the camera keeps India clear of it); on phones it is a sticky band under the
  answer. On the map: the filter chips and the data note at the top left, the control stack at the top right, and the
  time machine along the bottom (Play, the slider with year ticks and a yellow "today" mark, the month and the
  replay's count, its three-state key in words, and the note on what "scheduled (NHAI)" means). Then the status key
  as toggle buttons with counts, the swatch line key, the older-records checkbox, and the story ("Late the longest",
  the top states), changes and footer. A tapped route or a chosen search result opens its in-page panel (side panel
  on wide screens, bottom sheet on phones) with its own address; stations and state roads keep the small card. A place
  search swaps the story for the place view.
- Place view (`components/home/place-view.tsx`, `?place=<kind>:<name>`, client-side; no page per place): a name that
  is a city, a district and MP seats ("Vadodara", "Ahmedabad": city, district, East and West seats) is one search
  result ("City, district and MP seat"); renamed cities and seat suffixes fold together (Bangalore North → Bengaluru,
  Bengaluru Urban, Patna Sahib → Patna). The hero's national sentence becomes the local headline, from statuses after
  the verified events, no-status records left out: "Near Vadodara: 5 projects being built, 1 late · 2 opened since
  Nov-2024 · ₹X crore of highway work being built" (the sum is NHAI's own figures for its highways being built; rail and
  metro figures are on other bases and never added). Under it the area switch (Around the city · Vadodara district · MP
  seat; the city is the default) and one line saying what the area is ("Routes within 30 km of Vadodara."; a district
  or seat: "Highways NHAI files under …; rail, metro and fast trains: routes within 30 km of Vadodara."). Then one line
  per type (linking its group), and the groups: Highways, Expressways (NHAI and state, `x`), Rail works, Metro lines,
  Fast trains (HSR, Namo Bharat), each ordered being built (late first, by days late), being built on time, work done
  awaiting sign-off, opened in the last two years (a verified opening; a metro section's date), open with some work
  left, not started, cancelled / on hold, done; then live tenders (the district's, else the state's) and recent
  contracts (`d/near.json`: the metro corporations' latest awards for the metro cities here, and highway award events
  that pass the evidence gate; a lowest bid is not an award), and the folded no-status line. Rail, metro and fast
  trains match by route within the city's radius (the map's own layers: `d/rail.json`, `d/metro.json`,
  `d/fast.json`), by a station or district named in a route-less rail project, or by the metro city's name. The map
  fits the area; the filter chips work as on the national view.
- Map cards: a tap on any line (home, corridor, metro, rail, project maps) opens its card next to the point, inside
  the map, with a pointer to it (phones: full width above or below the point); the line is lit in `--cap` while the
  card is open; the × sits above the card's link; Escape or a tap on empty map closes it. Stations: hover for "name ·
  lines", tap for a card listing the lines.
- Project (`components/project/brief.tsx`): NH kilometre stone + human title, end places, official name in small type;
  the lead box (status chip, one-line verdict, cost, work done, at most one note line); "N possible matches…" when some
  are held back; Dates: one vertical road timeline of NHAI's dates and the verified events, each with its source marker
  (solid behind today, dashed ahead, red gap: late by, or opened after the scheduled date); Cost figures (the lineage on
  one ₹ scale, only when there are several); Details (what, part of, where, MP seats, paid by, builder, office); the
  project's tenders; other tenders nearby (folded); the event log (folded); share; the analyst Details panel.
- Glossary words are dotted-underline buttons that open native popovers, inline where the word is used. No glossary
  block on pages; the About page keeps the list.
- Corridor (`/c/<slug>/`; old `/p/corridor-<slug>/` ids redirect via `public/_redirects`, `serve.mjs` and the 404
  page): NH / NE stone, kind, name, "912 km · 32 packages · states", other names in small type; the lead box: the
  rollup line ("28 complete · 1 open to traffic · 2 under construction (all late) · 1 terminated", counted from the
  packages' statuses after the verified events), "Due Aug-2021 – Nov-2024 · first opened … · N packages late", the
  summed cost, and one note line when a verified opening meets packages NHAI still shows unfinished; every package in
  kilometre order (grouped by section on parent corridors; a row lights its line on the map, a tap on the line opens
  its card); dates; cost figures; sections; linked tenders; the event log (folded); share.
- Contract packages in published sources (`frame/roster.tsx`, contract 2.23; six roads' corridor and expressway pages,
  after the packages): one count line, the totals the sources state with their words, then every package with no record
  here: its sourced facts and "No status data found", or what its source lists it as. No status chip, no colour, no map
  line, in no count of the page; the packages with a record fold to links.
- Reconciliation: one note line in the lead box, on a soft NH-yellow tint with a yellow rule, only for a real conflict
  (NHAI's record older than a verified source, or a verified source disagreeing with it), with both sources' markers.
  The longer note texts stay on their events in the event log.
- Tender titles (contract 2.33, `components/tenders/title.ts`): rows, the details panel's share page and project
  tender histories show the readable title in the page's language ("Special repair of the Duhauwa link road" for "SR
  of Duhauwa Link Road"; Hindi pages the Hindi one). The official title as published is at the top of the details
  panel (small type, with the portal link), under the title on rows without a panel (`official-line.tsx`: project
  tender histories, metro / rail / corridor tender lists, most extended), and in the row's tooltip. The change feed
  keeps the official title. Search reads the official, English and Hindi titles.
- Tender rows: kind tags, "Bid deadline pushed back 12 times (+350 days)" in `--late-text`, bids-due dates, the value
  (≈ when estimated from the bid security), the portal link and tender ID. Lists filter by kind of work, contract
  type and "deadline pushed back only", and sort by most extended, closing soonest, biggest, newest. Files load lazily
  per state, or per district for split states.
- Tender portals down (contract 2.29, `components/tenders/outage.tsx`, `outage-note.tsx`): one quiet box
  (`.notice-bar.tn-outage`, no colour of its own) under the answer of the tender pages, over a tender list or history,
  at the top of a tender's details: why, the day we last read them, deadlines may have been extended, check the
  portal. The answer and the as-of line give that day ("8,307 live tenders as of 28-Nov-2026"); a stored deadline
  that passed since reads "Deadline … passed; it may have been extended", never "Closed". Nothing changes while no
  portal is down, or on an export without the fields.
- Home: the metro line under the highway headline ("22 of 70 metro lines … past an official target date"), the map
  filters on the map (see above) with "Older records" and the line-style hints above the status key, and a "Bid
  deadlines pushed back" teaser.
- The shell (01-Dec-2026, `docs/redesign/shell.md`): one fixed top bar (the kilometre-zero stone and wordmark; the
  sections Highways · Metro · Rail · Tenders · Builders as a segmented switcher, the current one a filled pill; search
  with "/"; language; Night | Field Atlas). Phones (≤ 720 px): the sections in a bottom tab bar. Pages with the living
  map are a sheet over the map (floating at the left with its own scroll on wide screens; rising over the map's band
  on phones); the others a wide sheet over a survey grid. The footer is a colophon strip at the end of the sheet,
  with the data's date; About lives there.
- Metro contracts (contract 2.9, `components/metro/awards.tsx`): one row per award from the corporation's
  awarded-tenders page: date, contractor, the work (cut at ~110 characters, full text in the tooltip), the value when
  published (money face, GST basis in words), one source marker. The latest 5 show, the rest fold ("All N contracts").
  Line pages: "Contracts awarded" for the line, then one line "N more contracts cover the whole project or network"
  linking the city page; city pages: "Recent contracts (N)" for every line, project and network award, with each
  line-level row linking its line, and one note line when the corporation publishes no values.
- Metro contract packages (contract 2.13, `components/metro/packages.tsx`; tiers and `also` from 2.28): line pages list
  "Contract packages" before the awards: contractor, the work, then one small line with the kind, the status, "Award date
  not published" and "Value not published" where the source prints none, and who states it, on every row: "Official
  source", "Stock exchange filing" or "The Metro Rail Guy (specialist site)". A tender says "Tender open" and links its
  own page, an estimate is called an estimate, and another source that states the same package has its own line, also
  when it disagrees. The latest 5 show, the rest fold. An award that is a package is not repeated under "Other contracts
  awarded", and is not counted again in "N more contracts cover the whole project or network". Nothing else on the page
  reads the packages: no status, count, date or map. No package, no section.
- Follow (contract 2.10, `components/follow/`): a 44 px "Follow" button (bell; filled `--ink` and "Following" when
  on) right under the lead box on project, corridor, metro line and rail pages and at the top of the place view, with
  one muted line beside it; kept in this browser only (`localStorage`, every access guarded; the button is not shown
  when storage is blocked); opening a followed page marks its changes seen. An RSS link sits beside it where a feed
  exists (corridors with 2+ packages or of kind expressway, state expressways, the place's state). Home, under the
  search box: "Following 3 · 2 updates since your last visit", per followed page up to 3 changes (date, a `--cap-soft`
  "New" tag, the sentence, one source arrow), "Unfollow", "Mark all as seen"; nothing when nothing is followed. The
  changes are `changes/recent.json`, built with the same evidence gate as the story.
- Tell us (`components/tellus/`, `TELLUS.md`): a folded section before Share on project, corridor, metro line and rail
  pages: what did you see (five 44 px choices), since when (month + year, optional), a link that shows it (optional,
  with why it helps), up to 500 characters, and on a yellow rule "We check every report against a public source
  before changing anything." No name, phone or e-mail field. The target is one build setting
  (`NEXT_PUBLIC_TELLUS_TARGET`): POST to `/api/tellus` (default), mailto ("Opens your email app; your address is
  visible to us"), or off.

## Motion

The living map (`docs/redesign/`): one map per page that never reloads while you stay on it, a camera handed from page
to page, cross-document view transitions, and motion as the way facts arrive. Tokens: `--dur-1..5`, `--ease-out`,
`--ease-in-out`, `--ease-spring` (CSS) and `src/lib/motion.ts` (script). Rules: animate, then idle (no frame loop
when nothing moves; loops pause when the tab is hidden or the map is off-screen; ambient effects at most 30 fps);
device tiers (`src/lib/tier.ts`): low = flat 2D map and CSS-only UI motion, mid = 2D with routes drawing in and the
time machine, high = globe and terrain; `?tier=low|mid|high` overrides. Nothing unverified animates: the replay uses
NHAI's own dates and the headline's own set, labels "scheduled (NHAI)", and fills work done only at today.

Home: the visit's opening shot plays once per tab: high tier, the globe turns to India and the relief rises; mid tier,
the camera settles on India, state lines fade in, then state names and capitals, then the other cities, then routes
draw in by status while the counts tick up; low tier, a short fade. Coming back from another page, the map starts at
that page's camera and flies home instead. The time machine (slider + Play) replays the years from the earliest start
date to the latest scheduled date of the work being built, with today marked.
Project: the camera flies from the previous page's view (or India) to the route. Timeline and cost bars reveal once,
only if they start below the fold; content is visible by default. Reduced motion: jump cuts, no draw-in, final numbers,
the replay steps a year at a time.

## Hubs, lists and directories on the living map (wave 2, 01-Dec-2026)

- **State directory** (`/state/`, `components/hubs/state-directory.tsx`): one ranked list of every state and union
  territory beside an SVG India map (`scripts/prepare-hubs.mjs`: the Survey of India land is the only outer boundary
  and coast; state shapes are fills clipped to it and never stroked; the internal state lines are the basemap's own
  edges). The reader picks what to rank and shade by (highways being built, late, rail, metro, live tenders; `?by=`);
  the shade is one neutral ramp (late: the terracotta / coral), with its legend. Pointing at a state, or tapping it,
  lifts it in NH yellow with its number; a second tap (or "Open …") goes to its hub. Search, a no-results state, and
  states with none of the picked kind folded at the end. Without the map or JavaScript the list is plain links.
- **State hub** (`/state/<slug>/`): the shell's map frames the state, lights its edges and routes (the rest of India
  steps back) and the routes draw in (`MapApi.drawIn`, nothing on the low tier or under reduced motion). The answer
  line's numbers count up; the highways' statuses are one part-to-whole bar in the map's colours with a worded
  legend. The highway list filters by status (with counts), searches name / NH / district, lights a row's route on
  hover or focus, and its pin button opens the project's panel over the map; rows without a published route have no
  pin. Rail and metro lists put the late ones first; live tenders by district are bars.
- **Tender hubs**: a pushed-back tender's row draws its deadline's slide (first deadline hollow, current one solid,
  today in NH yellow, "+N days"); as the row scrolls in, once, the mark travels from the first date to the current
  one while "×N" ticks. The list files carry only those two dates, so the slide makes no stops. States and districts
  are bar charts of open tenders (every state still a link).
- **Agencies and builders**: tiles count up, bars fill, status bars wipe in, columns grow, once each as they come
  into view (`components/hubs/hub-motion.tsx` plays motion over the server-drawn final state). `/builders/` leads with
  a bar-chart race of the published value of works contracts awarded, added up year by year over the last 11 years
  (contracts with both an award date and a value only; Play / Pause, Replay, a year slider; the final year without
  JavaScript, under reduced motion and on the low tier). Table filters hide rows and recount in one pass; an empty
  result says so, with "Clear filters".
- **Change Receipts** (`/changes/`): each change is a slip: kind and state, date, the record's name, what changed,
  then the previous value (struck through) and the latest one, each with its record's source and date (status and
  work done: NHAI's record before the change, from the project's own history; NHAI's own words in the tooltip). An
  event or a new tender is one dated record. Filters by kind of change and state; receipts slide in as they scroll in.
- **404**: the kilometre stone where the road ends, the search box, the ways back.
