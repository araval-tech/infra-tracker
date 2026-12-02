# Metro corporations' own tender pages: survey (2026-11-25)

Why: GMRC (Ahmedabad–Gandhinagar, Surat) publishes many small tenders that never reached the tracker. The `tenders`
table held none, because GMRC tenders run on nprocure.com, which the tracker does not crawl. This survey checked each
metro corporation's own tender page: robots.txt, reachability, plain HTML / PDF (no login, no captcha, no page that
only renders in JavaScript), volume, and whether a portal we already crawl (CPPP / GePNIC) already covers it.

Method: one polite session per site with the project client (UA `infra-tracker/0.1`, robots.txt checked, ≥ 2 s per
host, no header overrides). Homepage, then the tender links it shows. Only page structure was inspected; no page with
contact details was saved. The verdicts are also kept as `enabled = false` entries in `config/metro_tender_pages.toml`.

## Verdicts

| Corporation | Page | robots.txt | Verdict | Notes |
|---|---|---|---|---|
| **GMRC** (Ahmedabad, Gandhinagar, Surat) | gujaratmetrorail.com/tenders/, /awarded-tenders/ | allows all | **usable, crawled** | One WordPress table: Tender No., Work Details & Document, Metro Rail Project, Document Sale Date, Submission Date, Opening Date. 86 live tenders with NIT / addendum PDFs; 354 award rows (Tender No., Work, Project, Awarded To, Work Order Date; **no value**). No pagination (the sitemap's 448 tender posts only carry titles). NIT PDFs give "Approximate cost of work" with its GST basis, the completion period and the tender security. |
| **Maha-Metro: Pune** | punemetrorail.org/tenders | allows all | **usable, crawled** | One 6.5 MB page: live tenders (Phase 2 table with NIT / corrigendum lists; Phase 1 table) and two award tables (LOA date + awarded amount; date of award). 54 live, 141 distinct awards (102 with an amount). The page also carries ~270 hidden (`display:none`) placeholder rows with a repeated dummy contractor and amount; they are skipped. NITs state the EMD but no cost; 4 of 6 NITs are scanned (no text). Mahatenders (GePNIC) is robots-blocked, so no other source holds these. |
| **CMRL** (Chennai) | chennaimetrorail.org/awarded-tenders/, /archive-awarded-tenders/ | allows all | **usable for awards, crawled** | 101 awards with contractor, value incl. / excl. GST and award date; the archive adds 118 Phase II awards in five tables (values incl. provisional sum; one table prints dates month-first, read as such). Live tenders: CPPP eprocure (already crawled), so not read here. The page carries a captcha only on its contact form. |
| DMRC (Delhi) | delhimetrorail.com/tenders | allows all | covered | JavaScript-only shell (5.7 KB, no table). CPPP etenders + eprocure hold 64 DMRC tenders. |
| MMRCL (Mumbai Metro 3) | mmrcl.com/tenders | allows all | not usable: JavaScript-only | 4.4 KB shell. Mahatenders is robots-blocked: MMRCL tenders are not held anywhere. |
| MMRDA (Mumbai) | mmrda.maharashtra.gov.in | – | unreachable | TLS certificate does not verify (incomplete chain). Not fetched with verification off. |
| Maha-Metro: Nagpur | metrorailnagpur.com/nagpur-metro-tenders | served as HTML | blocked | JavaScript-only page with a captcha. |
| BMRCL (Bengaluru) | english.bmrc.co.in | 404 (allowed) | covered | No tender page on the English site (/tenders, /tender: 404). BMRCL is on CPPP (held) and Karnataka KPPP. |
| HMRL (Hyderabad Phase II) | hmrl.co.in/tenders/ | allows (wp-admin only) | usable, not built | Elementor list (name, start / close date, PDF), ~6 per page over 2 pages, no `<table>`; awards page has no list. Low volume; left for a later pass. |
| L&T Metro Rail Hyderabad | ltmetro.com | – | unreachable | TLS certificate does not verify. |
| KMRC (Kolkata) | kmrc.in/kmrc_tenders.php | allows all | stale | Plain HTML, but the "active" list (239 rows) ends in 2020, half are discharge notices, no dates; awarded / evaluation lists empty. KMRC now tenders on kmrcl.ewizard.in (not surveyed). |
| UPMRC (Lucknow, Kanpur, Agra) | upmetrorail.com/en/tenders | allows all | covered | JavaScript-only shell (3.2 KB). CPPP holds 13 UPMRC tenders. |
| KMRL (Kochi) | kochimetro.org/tenders/ | timed out | unreachable | robots.txt and page timed out twice. Kerala eTenders holds 12. |
| MPMRCL (Bhopal, Indore) | mpmetrorail.com/tenders | – | unreachable | TLS handshake needs unsafe legacy renegotiation. CPPP / MP Tenders hold MPMRCL tenders. |
| Patna Metro (PMRCL) | patnametro.in, pmrcl.in | disallows our agent | blocked by robots.txt | Parked-domain rules. Tenders are on Bihar eProc. |
| NCRTC (RRTS) | ncrtc.in/tender-awarded-2/ | allows (wp-admin only) | usable, crawled | Live tenders link to CPPP. "Tender Awarded": 10 pages of WordPress posts without a table, read since 2 December 2026 (newest 100, no values). |
| JMRC (Jaipur) | transport.rajasthan.gov.in/…/current-tenders.html | allows | covered | "Current Tenders" links to Rajasthan eProc (held: 12); the Phase 2 tender-status table has only 4 packages. |
| NMRC (Noida) | nmrcnoida.com/Tenders | – | unreachable | The server sends a malformed HTTP header (space before the colon). UP eTenders holds 6. |

## What the crawl added (first run, 2026-11-25)

| Corporation | Live tenders → `tenders` | NITs read | Award rows → `metro_facts` (field `award`) | Linked to a line (accepted) |
|---|---|---|---|---|
| GMRC | 86 (35 works, 13 consultancy, 13 supply, 9 O&M, 16 other) | 43 (36 with approximate cost) | 352 (2014-05 → 2026-08; 88 on a line, 238 on a project, 26 system only) | 14 (4 in review, 68 system level) |
| Pune Metro | 54 | 2 (4 scanned) | 141 (102 with amount) | 3 (5 in review, 46 system level) |
| CMRL | – (CPPP has them) | – | 219 (218 with value) | – |

No cross-source duplicates on the first run: no source we crawl held a GMRC, Pune Metro or CMRL tender with the same
reference number. A later CPPP / GePNIC copy makes the corporation copy step aside (see `org_match`).

## How rows map to lines

- The GMRC "Metro Rail Project" column and the tender number go into each tender's work description, so the metro
  tender linker and `[[tender_hint]]` patterns see them. New hints: Phase 2A / "SVP Airport" → 2A line; Phase 2B /
  Shahpur → 2B line; East–West / North–South corridor → Blue / Red line, except when the text is about Surat; Surat
  Corridor 1 / 2 (and its North–South / East–West corridor) → Surat lines; Pune Corridor 1 / 2 → Purple / Aqua.
- The linker now also uses `[[tender_hint]]` patterns (they were defined but unused). This changed three links among
  tenders already held: DMRC Rithala–Narela rolling stock moved from review to accepted (Red Line extension), and two
  CMRL "Corridor 4" tenders are now linked to Line 4. Five more DMRC Rithala–Kundli tenders still have the extension
  ahead, but within the 0.15 margin, so they stay in review. Two older hints were too broad once they became active:
  BMRCL "Phase 3" (two corridors) and CMRL "Corridor 4 and 5". Both were narrowed.
- Phase 3 works in Ahmedabad (Thaltej Gam–Godhavi, Shilaj–Badrabad, the ring corridor) are not catalogued lines. The
  Blue Line alias `thaltej` now skips texts naming Godhavi or Phase 3, and 2A's alias `koteshwar` needs "airport" too
  (Koteshwar Road station itself is on Phase 2). These tenders stay at system level.
- System-only tenders (depot housekeeping, GeM supply orders, O&M of a whole phase, AFC, insurance) name no single
  line. They stay unlinked, with `detail.metro_system` and, when a phase is named, `detail.metro_project`. The citizen
  tender files list them under the state and district.
- Awards: `metro_facts` subject `line:` when exactly one line is named, `project:` when the project column names a
  phase (a one-line project becomes its line), else `system:`. Facts are tier official, verified (the quote is the
  row as printed in the stored document) and carry confidence 0.95 (0.85 without an award date).

## Not done / follow-ups

- GMRC award values are not published. Pune NITs give no cost, only the EMD.
- HMRL (Elementor list) is readable but not built (time-box). NCRTC awards: built on 2 December 2026 (see the last section).
- MMRCL and DMRC need their sites' JSON APIs (JavaScript-only pages). Tried on 2 December 2026 (see the last section).
- The app labels unknown portal keys "<KEY> eProcurement". The tender list will show "GMRC eProcurement" and
  "PUNEMETRO eProcurement" until `app/src/components/tenders/tender-list.tsx` `PORTAL_LABEL` gets the two names
  (an app change).
- Award facts are stored but no export reads field `award` yet. Line cards and project pages need an export change.

## Update 2026-11-25: packages, Phase 3, curated facts

- **Packages** (`sources/metro_packages.py`, contract 2.13): award rows and tenders that build or equip a line (civil,
  depot, track, systems, rolling stock) are exported as packages on each line card (`metro.packages`) and in
  `metro/packages.json`. Routine rows (supply, rate contracts, AMC, housekeeping, O&M, licensing, consultancy,
  surveys, utility shifting) are never packages. Lines come from corridor words, reference-number codes
  (`MEGA/.../N-S/...`), station names (two or more stations of a line) and, failing those, the phase the row names.
- **Phase 3 is now catalogued** (the note above no longer holds): GMRC tendered seven civil packages and two depots in
  October 2026. Lines `gmrc-ahd-3a-godhavi`, `gmrc-ahd-3b-badrabad`, `gmrc-ahd-3c-ring`; Surat's Saroli – Surat HSR
  extension is `gmrc-surat-line-2-ext-hsr`. None has a Union Cabinet sanction on record; their status comes from sources.
- The alias `shahpur` put Blue Line underground awards (Shahpur station) on Phase 2B; 2B now needs "GIFT City …
  Shahpur" or "Shahpur Circle".
- **Curated facts** (`config/metro_curated.toml`, `sources/metro_curated.py`): official sentences the rules do not read
  (GMRC's project overview: Phase 1 and Phase 2 fully commissioned, section opening dates, corridor lengths) are
  written down with URL and quote, and shown only while the quote is in the stored copy of the source.
- `tracker metro staleness`: per city, targets in the past, lines without a route, awards and packages on no line,
  recent Cabinet approvals that matched nothing or an already-sanctioned project.

## Update 2026-12-02: packages of the other lines (issue #14)

76 of 106 lines listed no package. With `config/metro_packages.toml` 23 still do (same database, export before / after).

| Source | Rank | What it gave |
|---|---|---|
| Contract tables on 30 information pages of The Metro Rail Guy (already stored) | specialist | 342 packages that plainly name a contractor, on 44 lines |
| Stock-exchange filings already held (NCC, RVNL x2, IRCON x2, HG Infra) | filing | 6 packages, 3 with a rupee value |
| Posts of The Metro Rail Guy on lines with no table | specialist | 8 packages (Kolkata Purple and Green, Delhi Red, Yellow, Grey, Pink) |
| Tenders a `[[tender]]` rule ties to a line (DMRC for Patna and named corridors; one JMRC), already held | official | 14 packages: 11 open tenders, 3 closed; none awarded |
| NCRTC "Tender Awarded" | official | 7 packages in 94 awards after removing individuals' names; values not printed |

**No package found** for 23 lines. Looked in: the stored award and tender rows, `award_documents` (filings), The Metro Rail
Guy's pages and posts, and the corporation pages already stored. A gap here is not evidence that no contract was let. By the
status the tracker holds:

- Under construction (5): `bmrcl-p3-hosahalli-kadabagere` and `bmrcl-p3-jp-nagar-kempapura` (The Metro Rail Guy's table lists only
  consultants), `dmrc-p4-inderlok-indraprastha` (D2C-01: one bid, no award seen), `dmrc-golden-ext-kalindi-kunj`, `pune-line-4a`.
- Partly open (9): `dmrc-airport-express`, `dmrc-blue-line`, `dmrc-green-line`, `dmrc-magenta-line`, `dmrc-violet-line`,
  `kolkata-blue-line`, `kolkata-orange-line`, `kolkata-pink-line`, `kolkata-yellow-line`. Posts of The Metro Rail Guy name a
  contractor for the Kolkata Orange Line only as "originally awarded" or as a lowest bidder, so nothing was taken.
- Fully open (2): `mmopl-line-1`, `mmrda-monorail`.
- Approved, not started (4): `upmrc-lucknow-phase-1b`, `nmrc-aqua-ext-boraki`, `nmrc-aqua-ext-142-botanical`,
  `nmrc-aqua-ext-51-gn-sector-4`.
- Not confirmed (3): `hmrl-phase-2-part-a`, `hmrl-phase-2-part-b`, `mmrda-line-10`.

**Sites tried.** DMRC `backend.delhimetrorail.com` refused the tender API (403): stopped. UPMRC: the API paths return the page
shell or 404. MMRCL `portal.mmrcl.com` answers `/en/api/v2/search-tenders-list/` without credentials, ten rows per page:
60 of 883 rows were sampled (NITs, addenda and GeM bids from 2024 on; one line package, the Aarey depot balance civil works
NIT); its terms page needs JavaScript and was not read, so no reader was built. NCRTC's WordPress REST refused a request
(403): only the HTML list pages are read. The Bhubaneswar package BBC-05 contract was terminated
(Ceigall filing, 26 July 2025) and is left out.

Individuals: a contractor that `names.py` takes for a possible person is not stored by name in award rows and is withheld in
specialist rows. The app does not display `metro.packages` yet: it is data for the export and the API only.

## Costs and target dates of the lines (issue #14, 2026-12-02)

28 of 106 lines had no cost and 47 no target date. Looked in the stored PIB releases, Parliament answers and corporation
pages, for each of those lines by its own aliases and end stations. Five figures stated for exactly the catalogued line or
project were added to `config/metro_curated.toml` (kept only while their quote stands in the stored document): lines without
a cost 28 to 24, without a target date 47 to 46.

| Line | Figure | Source |
|---|---|---|
| Jaipur Pink Line (Phase 1) | Rs 3,149 crore, estimated cost at approval | Rajya Sabha answer, 18 March 2020 |
| Mumbai Monorail | Rs 2,460 crore, excluding taxes | MMRDA page |
| Hyderabad Phase II (A) / (B) | Rs 24,269 / 19,579 crore: estimates of proposals, not approved costs (shown "as reported") | HMRL page |
| Pune Swargate - Katraj | target February 2029 | PIB release, 16 August 2024 |

Seen and not taken, because the figure is for something else: Joka - BBD Bag "about Rs 5,000 crore" (PIB, 30 December 2022; the
catalogued Purple Line ends at Esplanade), Ballabhgarh - Mujesar Rs 500 crore (one section of the Violet Line), and August 2021
for Najafgarh - Dhansa Bus Stand (1.2 km of the Grey Line). Wikipedia states costs for the Kolkata lines; it is not an official
source and was not used. News items were searched for a few place names only.
