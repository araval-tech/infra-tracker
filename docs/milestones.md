# Milestones: where a project stands, step by step

One model for every mode (`src/infra_tracker/milestones.py`). A layer turns what it already holds into **evidence**
(one item per thing a source says about one step) and calls `milestones.build(mode, evidence)`; the result is the
export block `milestones` on the project card, and `milestones.summary(block)` is the `ms` field on list rows. The
front end shows it as "Where it stands": one line per step, terse, the next pending step highlighted, unknown steps
shown as "not known" (`app/src/components/rail/where-it-stands.tsx`).

Status (2026-11-26): wired for **all rail projects** (`sources/rail_milestones.py`), **all metro / RRTS lines**
(`sources/metro_milestones.py`) and, since contract 2.16, **every road layer** (`road_milestones.py`): NHAI / MoRTH /
NHIDCL packages, corridors (a roll-up), state expressways, state highways and city roads. See "Phase 2: done".

## Steps per mode

| mode | steps, in order |
|---|---|
| `road` (NH, expressway, state highway, city road) | announced / in plan → DPR → sanction / approval → land acquisition → clearances → tenders out → contracts awarded → works started (appointed date) → progress → opened (part / full) → completion certificate |
| `rail` (Indian Railways works, DFC) | announced → survey → DPR → sanction → land acquisition → tenders → awarded → works → sections open |
| `hsr` (bullet-train corridors) | announced → survey → DPR → DPR approved → sanction → land acquisition → clearances → tenders → awarded → works → sections open |
| `metro` (metro, RRTS) | announced → DPR → state approval → central approval / sanction → land acquisition → tenders → awarded → works → sections open |

Keys: `announced, survey, dpr, dpr_approved, state_approval, sanction, land, clearances, tenders, awarded, works,
progress, opened, completion_certificate, sections_open`. Labels: `ms.step.<key>` in `strings/en.json` (a mode can
override one: `ms.metro.step.sanction` = "Central approval", `ms.road.step.works` = "Works started").

## States and rules

| state | meaning | must carry |
|---|---|---|
| `done` | the step happened | a date (or "date not known") and a source URL |
| `partial` | under way | a figure when one is published (45 % of land, 30 of 104 km, 24 of 28 packages) and a source URL |
| `not_yet` | a source says it has not happened, or a gate before it is not done | the source URL of that statement |
| `unknown` | no evidence | nothing; never guessed. On the page it gets no row: it is named in one line under the list ("Not known: Land acquired, Clearances"), as is an implied step with no date ("Done, date not published: …") |

- **Choosing among evidence for one step:** done > partial > not yet; then the tier (official > curated > specialist >
  derived > news > community); then the earliest date for a done step (when it happened; later sources restate it)
  and the newest for one under way or not yet.
- **Implied done:** a step that is done or under way implies its predecessors in `IMPLIES` are done (works under way
  ⇒ sanctioned ⇒ DPR ⇒ announced). The implied step borrows the nearest implying step's source, never its date or
  figure, and is marked `basis: "implied"`, `implied_by`.
- **Implied not yet:** a *gate* (announced, survey, DPR, DPR approved, state approval, sanction) that is not yet done,
  or only under way, means the steps that depend on it have not happened either (no sanction ⇒ no land acquisition,
  works or sections open). The nearest gate is cited.
- **Next step:** the first step not done, skipping unknown steps that lie before the furthest step reached (land not
  published on a line already being built is a gap in the record, not the next step).
- **Land acquisition:** only aggregate official figures ("Entire land (1389.5 Ha.) has been acquired", "about 1193 ha
  of 1396 ha", "LA in progress"). Never land notices, gazette 3A / 3D, plot / khasra / survey-number lists, owner
  lists or land layers. When a document mixes aggregate figures with plot tables, keep only the aggregate quote.
- **Tiers:** `official` (PIB, Parliament, ministries, agencies, NHAI Data Lake / MIS), `curated` (sourced entries in
  `config/corrections.toml`; an entry's `milestone.tier` can say `official` when it cites an official document, e.g.
  the Budget speech), `specialist` (a trade source the user trusts, e.g. The Metro Rail Guy: short quote + link only,
  never overrides official), `derived` (our own joins, e.g. tender links), `news`, `community` (Wikipedia / OSM: never
  makes a step on its own).

Evidence item (`milestones.ev(...)`): `step, state, date, date_kind (actual | reported | planned), figure, unit,
figure_text, note, source, source_label, url, quote, quote_verified, tier, items, count`. `items` is the list behind a
count (tenders: `{tender_id, title, org, kind, published_at, closing_at, status, value_cr, url}`; awards:
`{title, contractor, value_cr, date, url}`).

Curated entries can fill any step: `config/corrections.toml` event types `announcement`, `survey`, `dpr_submitted`,
`dpr_approved`, `land_acquisition`, `clearance`, `tender_invited` (curated only, kept out of the LLM prompt) besides
the existing `sanction`, `award`, `bid_l1`, `foundation_stone`, `appointed_date`, `opened_trial`, `opened`,
`inauguration`, `completion`; an optional `milestone = { step, state, figure, unit, figure_text, tier }` table
overrides the default mapping (validated by `tracker enrich corrections --check`).

## Which existing sources fill each step

| step | rail (`rail_milestones.py`) | metro / RRTS (`metro_milestones.py`) | road: what Phase 2 can use |
|---|---|---|---|
| announced | `ms` facts from Budget-2026 corridor lists (`rail_hsr.py`); curated `announcement` (Budget speech); else implied | implied by a sanction | corridors.toml programme (Bharatmala, NH(O)), PIB "announced", curated |
| survey | `ms` facts: "survey and DPR undertaken", LiDAR survey started, MAHSR "Final Location Survey ... completed" | — | consultancy tenders (`tender_meta.kind = consultancy`, "DPR", "feasibility") |
| dpr | `ms` facts: DPR assigned / in different stages / being prepared / not finalised | — | NHAI Data Lake `dpr_in_progress` file (extract `_NHAI_FILE_STAGE`), events stage `concept_dpr` |
| dpr_approved / state_approval | `ms` facts if a source says so; else not yet while the DPR is under way | — (no fact yet) | — |
| sanction | Cabinet / CCEA `sanction_date` + sanctioned cost + target; Parliament `sanction_fy`; `status_hint`; "None of the above ... sanctioned" = not yet | `attrs.sanctioned` (Union Cabinet / GoI via PIB / Parliament), sanctioned cost; "awaiting approval" = not yet | events `sanction` (PIB / Parliament / curated), NHAI status `approved_not_awarded`, cost lineage `sanctioned` |
| land | `ms` land facts (aggregate ha / %), `land_note`, sections "land acquisition in progress" | not known (no aggregate figures in metro facts) | aggregate statements only (PIB / Parliament / NHAI progress); never 3A / 3D notices |
| clearances (hsr, road) | `ms` "All Statutory Clearances ... obtained" | — | events stage `land_clearances` (PIB / Parliament), curated `clearance` |
| tenders | accepted `tender_project_links` (linker `rail`), count + published value + items; curated `tender_invited` (specialist) | accepted links (linker `metro_tenders`), construction / design / systems only | tender history (`tender_history.py`), `tender_link` (linker `nhai_registry`, `corridors`, `corridor_packages`, `state_expressway_tenders`) |
| awarded | `ms` "Out of total 28 tender packages, 24 ... awarded"; curated `award` | `metro/awards.json` rows on the line | NHAI Data Lake award / LoA date + contractor, NHAI MIS award lists (`award_items`), exchange filings, curated `award` / `bid_l1` |
| works | Parliament "taken up" lists (+ progress %, HSR piers / girders km), completed lists, km commissioned | status under construction / partly open + progress % | NHAI appointed date (`appointed_date`), status `under_construction`, events `foundation_stone` / `appointed_date` |
| progress (road) | — | — | NHAI physical / financial progress % (Data Lake), with its date |
| sections_open / opened | sections commissioned, km commissioned ("X of Y km"), completed = done; MAHSR "first service expected in Aug 2027" = not yet | open km / opened sections; fully open = done | events `opened_trial` / `opened` / `inauguration` (PIB, news, curated), NHAI status `open_to_traffic` (PCC) |
| completion_certificate (road) | — | — | NHAI status `completed` (CC issued) |

## Phase 2: done (2026-11-26, contract 2.16)

`road_milestones.py` holds every road layer's rules (its docstring lists the evidence per step). The site shows the
block with the same component as rail / metro on highway pages (`/p/`, replacing the stand-in step list) and corridor
pages (`/c/`, with the status count as one line under it). State highways and city roads carry the block in their
export only (no pages yet).

| step | NH packages (`nh_evidence`) | state layers (`state_evidence`) |
|---|---|---|
| announced | the programme the record names (Bharatmala, NH(O), SARDP-NE); curated `announcement` | a "proposed" list entry (state expressways); else implied |
| dpr | Parliament table status "DPR stage / in progress" (link score >= 0.85); a specialist "DPR tender invited" (under way); else implied | an agency row at stage "DPR" (under way); else implied |
| sanction | sanction events (NHIDCL register, Parliament tables via data.gov.in, PIB, curated), NHIDCL `sanction_date` + project cost; status "Balance for Award" (no date) | administrative approval / sanction date; a lender's board approval (noted as such) |
| land | Parliament tables with "total land required" + "possession" columns in ha, linked at >= 0.85 | an agency row at stage "Land Acquisition" (under way, the agency's words quoted) |
| clearances | nothing stored states them | nothing stored states them |
| tenders | linked construction tenders published before the award / while not awarded or terminated (derived, with items); `tender_invited`, `retender`, `bid_l1` events; Parliament "under bidding" | linked construction tenders (same rule) |
| awarded | LoA / award date, award events (NHAI award lists, NHIDCL, exchange filings, curated), a named contractor, the status; "Balance for Award" = not yet; lowest bidder named = under way | award date, named contractor (never a lender's loan signing) |
| works | appointed date (record or event), status under construction or later; "Awarded, Not Appointed" = not yet | work start date, a status of under construction or later (never a lender's "effective" date) |
| progress | physical % + snapshot date; status completed or an actual-completion event = done | progress % + date; actual completion date = done |
| opened | opening / inauguration events (section = part), NHAI's completed / PCOD list, status "PCC issued", a firm "completed" of the whole work from a Parliament answer, PIB, NHIDCL's register or a curated entry ("reported completed (Parliament answer)", 2026-12-04); earlier statuses = not yet (with the due date) | opening date (state expressways) |
| completion_certificate | status completed (CC issued); "PCC issued, CC pending" and earlier = not yet | nothing stored states it |

Choices made, and why:
- **Story confidence**: an event feeds a step only when curated or at confidence >= 0.8 (the registers, lists and
  Parliament tables linked at >= 0.85, promoted findings). The app's extra "PIB title names the project" rule is not
  applied here, so a few pages lead with an opening the tracker does not show.
- **A status gives no date**: "Balance for Award", "Under Construction" etc. make a step done / not yet with the
  status quoted in the note; the snapshot date is never shown as the step's date.
- **Foundation stones are not a step**: they are often laid before the award and would wrongly imply one.
- **IHMCL fee plazas** (confidence 0.77) and **LLM-extracted events** (0.75) stay below the bar unless promoted.
- **Tenders after an award** belong to another work on the stretch (maintenance, a bridge) and are left out, unless
  the contract was terminated (a re-tender).
- **Contractor names** show only with a company word (a bare name may be a proprietor's).
- **Corridors** use `milestones.build(..., imply=False)`: a count over packages implies nothing; each step line is
  "n of N packages" from the works packages' own blocks, plus corridor-level announcement / sanction events and an
  opening of the whole corridor once every works package is done.
- **Lender facts** (ADB / World Bank loan signing, effectiveness, closing) never make an award, a start or a
  completion; only the board approval counts, as a sanction, noted as the lender's.

Round 4 (2026-11-26, contract 2.18), land acquisition and clearances on NH packages, from what the store holds only:
- `land_tables.py` links the land tables of Parliament answers to packages by the answer's state, the end places a
  row names (spelling-tolerant), the length (within 3 %) and the package number, exactly one package fitting; it
  reads "total land required / in possession" tables and one "required / already available / to be acquired / 3A 3D
  3G 3H" table (only rows that are clear: all land already available = done; a project still "Proposed" with no land
  in hand = under way, with the hectares declared acquired under Section 3D, said in those words).
- curated `land_acquisition` / `clearance` entries (config/corrections.toml) citing an official statement fill the
  steps too (`milestone.tier = "official"`), e.g. PIB on the Bhubaneswar Capital Region Ring Road ("around 96 percent
  of the land acquisition, along with forest, wildlife and environment clearance has been completed") and the Rajya
  Sabha answer on Kadapa-Renigunta (Stage-1 forest clearance obtained, wildlife clearance awaited).
- Coverage stays small (land on 10 packages, clearances on 4, of 3,879): the three answers we hold are the only ones
  with land columns, no table has clearance columns, and the NHIDCL register and data.gov.in rows carry neither.

Still "not known" almost everywhere, and what could fill it:
- **Land acquisition** (NH: 0 packages today; 15 state / city works via RBDCK's stage column): Parliament annexure
  tables do carry hectares required / in possession, but only 1 such row is linked (score 0.75, below the bar) and
  about 15 are unlinked; better linking of those tables, MoRTH / NHAI monthly progress reports, PIB or Parliament
  statements ("92 % land acquired"), or curated `land_acquisition` entries would fill it.
- **Clearances** (0 everywhere): PARIVESH (forest / environment / wildlife clearance register, aggregate status per
  proposal), Parliament answers, curated `clearance` entries.
- **DPR** (direct evidence on a handful; otherwise implied): the NHAI "DPR in progress" MIS list (not in the
  registry tables yet), DPR consultancy tenders, Parliament tables.
- **Tenders out** (direct on about 25 packages; otherwise implied by the award): older tender archives; our tender
  crawl starts in 2025.
- **MoRTH (1,584) and older NHIDCL records** have no status in the Data Lake: works / progress / opened are unknown
  for nearly all; MoRTH's PMIS or state PWD NH-wing reports would be needed.
- **Completion certificate / opened for state layers**: agencies publish "completed", not a certificate.
