# New sources for openings, awards, packages, tenders, progress and cost (survey 2026-11-25)

Why: the NHAI Data Lake lags by months, and several agency sites cannot be read (certificates, captcha, JavaScript
shells, robots / terms). This survey looks for more independent, preferably official sources for six gaps:

* (a) openings / "open to traffic";
* (b) awards, re-awards and terminations;
* (c) package lists per corridor / state expressway;
* (d) tenders, including maintenance and later works;
* (e) progress % and revised target dates;
* (f) cost revisions.

**Method.** The project's own client: UA `infra-tracker/0.1`, no Referer, robots.txt first per origin, at least 2 s
per host (3 s for themetrorailguy.com). We made a few requests per source, sent no logins, solved or bypassed no
captcha, and sent no other headers after a refusal. We never requested land-acquisition, plot or khasra material.

**Certificates.** Verification was never switched off. Where a server sends the wrong or incomplete intermediate,
the chain was completed with the intermediate that the leaf certificate itself names (AIA, from the CA's own URL).
It still had to verify to a certifi root, with partial chains refused. Three hosts are fixable this way: NHIDCL
(Sectigo DV R36, pinned in `config/tls/`), MMRDA (eMudhra "EM DV TLS CA - G2A-1" → emSign Root CA - G1) and
eGazette (Let's Encrypt YR1 → Root YR).

**Samples.** Kept in a local working folder (`newsrc/samples/<source>/`), not in the repo or the DB.

## Ranked table (value × reliability × effort)

Value and reliability are H / M / L; effort is S / M / L. "Built" means it is ingested now (see "What was built").

| # | Source | URL pattern | Access | Format / fields | Gaps | Sample fact (URL) | Approach | V | R | E |
|---|---|---|---|---|---|---|---|---|---|---|
| 1 | **NHIDCL monthly status register** — **built** | `www.nhidcl.com/en/current-status` → `nhidcl.com/sites/default/files/YYYY-MM/…status….pdf` | **works with AIA completion** (wrong intermediates sent). robots allows. Copyright policy: reproduce free with prominent acknowledgement, third-party material excluded | PDF table (pdfplumber), 409 projects, monthly. UPN, PMIS id (≤ Feb-2026), stage, NH, length, TPC, awarded cost, sanction / award / appointed dates, physical / financial %, scheduled / likely / actual completion, contractor; contractor e-mail column (dropped) | a, b, e, f | Zojila tunnel + Z-Morh connector (UPN DN/09023/02001/SR): Ongoing, 68.8 % physical, scheduled 30-09-2026, likely 28-02-2028, TPC ₹6,808.69 cr (`…/2026-10/nhidcl-completed_and_ongoing_projects_status_per_pmp_data_lake_portal_30-09-2026.pdf`) | `sources/nhidcl_status.py`: status overlay on matched NHIDCL records + events / costs | H | H | S |
| 2 | **NHAI MIS "Completed & PCC/PCOD Issue" list** — **built** | `POST nhai.gov.in/nhai/api/rest_api` (nid `project-informations-mis`) → `mix_file/OandM_PCC_mis_<Month>_<YYYY>-<MON><YYYY>.pdf` | **works** (robots 404). NHAI copyright: acknowledge, don't reproduce the PDF | PDF, 317 pp, ~1,740 rows, monthly. Project, NH, length, LoA date, appointed date, lanes, concessionaire, state; **no completion date** (being listed = PCC / PCOD issued by the "status as on" date) | a | Bangalore–Chennai Expressway Ph-II Pkg-II, km 96–127, first listed "status as on 01-Aug-2026" (`mix_file/MIS_august_O_AND_M_PCC.pdf`) | `sources/nhai_completed.py`: reported `completion` per linked package, first-listed month | H | H | S |
| 3 | Rajya Sabha MoRTH answers + annexures | `integration.rajyasabha.digital/rsdebate/api/question/search-questions?searchOn=title…` → `bucketapi.rajyasabha.digital/…/<id>.pdf` | works | JSON + PDF; annexures in the same PDF. State / corridor package tables: TPC, scheduled and **revised** dates | e, c, f | RS USQ 3618 (02-04-2025), Punjab annexure: "DAK Expressway (Phase-I Pkg-IX) 43.04 km, ₹2,337.33 cr, schedule 16.07.2024, revised 30.09.2025" | add an RS MoRTH title search to `enrich_sources` (we hold 3 RS answers against ~99 highway-titled ones in sessions 263–267). MP names: drop as for Lok Sabha | H | H | S |
| 4 | IHMCL "NH Fee Plazas" list | `ihmcl.co.in/nh-toll-plaza/` → `wp-content/uploads/YYYY/MM/NH-Fee-Plazas-N.pdf` | works. robots allows; Content-Signal `search=yes, ai-train=no, use=reference` | Excel → PDF, 17 pp, ~1,230 plazas. NETC code, plaza, state, district, highway section, NH, PIU, RO | a | "Khalilpur Plaza (for Delhi Mumbai Expressway closed tolling)", Nuh, Haryana, NE-4 | diff each edition: a new plaza on a section = tolled = open; `opened` reported at 0.6–0.7 unless corroborated | H | M–H | S–M |
| 5 | MMRDA project pages (metro lines, MTHL …) | `mmrda.maharashtra.gov.in/en/projects/transport/metro-line-N/overview` | **works with AIA completion** (was listed as blocked: "certificate chain") | HTML: length, stations, base cost, activity progress % "as on" a date | c, e, f | Metro Line 4: 32.32 km, 30 stations, base cost ₹14,549 cr, piers 95 % as on 31-Aug-2026 | metro_web-style reader with the pinned intermediate (metro layer's call) | H | H | S–M |
| 6 | **The Metro Rail Guy** (specialist, user-designated reliable) — **built** | `themetrorailguy.com/wp-json/wp/v2/posts` and `/pages` (the site's public REST API) | works. robots: all but `/wp-admin/`. `/sitemap.xml` answered 503; `/sitemap.rss` lists only the 50 latest info pages. "© Copyright - The Metro Rail Guy", no reuse licence published (About / Privacy pages only) → facts + ≤ 15-word quote + link, attributed | 3,569 posts (11-Jul-2015 → **01-Nov-2026**, the latest post) + 268 info pages (last modified 24-Dec-2025). Headlines in a strict style ("X Wins …'s Package C7" = lowest bidder; "X Awarded …"; "5 Bidders for …") | b, c, d, a (history) | "SYSTRA – DB JV Awarded Mumbai-Ahmedabad Bullet Train's PMC Contract for Systems", 03-Feb-2026, ₹612.13 cr (`themetrorailguy.com/2026/02/03/systra-db-jv-awarded-…`) | `sources/tmrg*.py`: archive backfilled once (raw store), weekly check; tier `specialist` | H | M–H | M |
| 7 | CAG Report 19 of 2023 (Bharatmala Phase-I audit) | `cag.gov.in/en/audit-report/details/119177` → CloudFront PDF | works | PDF, 264 pp, text layer. Annex 2: 66 sample projects (sanctioned cost, award / agreement / appointed date, scheduled completion); Annex 7–9: bids, award and appointed-date delays | f, b, e (2021–22 snapshot) | "₹15.37 crore/km" approved vs "₹32.17 crore/km" sanctioned | one-time annexure parse into enrich_costs, or curated notes | M | H | M |
| 8 | Contractors' investor presentations | Ashoka `ashokabuildcon.com/presentations.php` → `files/investors/presentations/*.pdf` | Ashoka works. HG / GR / KNR pages 404 at the URLs tried; IRB PDFs robots-disallowed; PNC terms forbid; Afcons Sucuri challenge | PDF: COD / provisional COD, order book, bids | a, b, e | H1 FY27 deck: "Receipt of Commercial Operation Date (COD) … Tumkur Shivamogga Section HAM" | add `presentation_urls` + COD patterns to exchange_filings | M | M | M |
| 9 | MoSPI PAIMANA (flash reports on projects ≥ ₹150 cr) | `paimana-proj.mospi.gov.in/Home/GetDashboardTileDataforChart` | **partly**: aggregate dashboard works; Flash Report / QPISR downloads fail (`ViewPdf`, `/ReportPage/Report` HTTP 500, `/Content/PDF/*` 404). `ipm.mospi.gov.in` and `cspm.gov.in` no longer resolve. `www.mospi.gov.in/api/main-site/global-search` 403 (not retried) | JSON aggregates by ministry / sector / state; site banner says beta | f, e (programme level) | Oct-2026, MoRTH roads: 972 projects, original ₹9,40,731 cr, revised ₹9,55,245 cr, spent ₹4,87,364 cr | monthly aggregate snapshot; retry the PDFs monthly | M (H if PDFs) | M | S |
| 10 | Railways Pink Book (Works, Machinery & RS Programme) / CBS — **built 19-Dec-2026** (`sources/pinkbook.py`, owner's decision to go ahead without the Railway Board's reply) | `ir.indianrailways.gov.in/railwayboard/uploads/directorate/finance_budget/PINK_BOOK_2024-25R/<k>_<ZONE>.pdf` | reachable (old site needs TLS 1.2 + `DEFAULT` ciphers; full verification). New site has no budget pages. **Terms: "may be reproduced … after taking proper permission by sending a mail"** → **needs user decision** | text PDF; per work: sanctioned cost, expenditure to 31-Mar-2023, outlays (₹ thousand, summed over funding lines). From 2025-26 only umbrella works, no project rows | f (history) | SER item 30 "Narayangarh - Bhadrak - 3rd line (155 km)": sanctioned ₹1,866.31 cr (3 funding lines), spent ₹955.89 cr to Mar-2023 (`…/PINK_BOOK_2024-25R/8_SER.pdf`) | one-off backfill of 2024-25R (+ older years for a revision series) after the permission mail | M | H | M |
| 11 | IRB InvIT projects page | `irbinvit.co.in/projects/` | HTML works; PDFs under /wp-content/ robots-disallowed | table: project, client, mode, lane-km, cost, status, concession end | a (TOT / BOT) | "Amritsar Pathankot NH54 … BOT 410 1,445 Operational January 2038" | small page parser | L | H | S |
| 12 | NHAI Data Lake `NHAI:toll_plaza` layer | same GeoServer, typeName `NHAI:toll_plaza` | works, stale (2017). **Carries plaza-manager names and phone numbers as numbers**: whitelist fields only | WFS JSON, 678 plazas: fee-start date, notification date, gazette file | a (history) | Nandgaon Peth, NH-53: fee from 26-04-2013, notification 19-07-2012 | whitelist safe fields | L–M | M | S |
| 13 | NHAI annual reports | `rest_api commontype tid=annual-reports` → `sites/default/files/2025-09/NHAI-Annual_Report_2023-24_English.pdf` | works; latest 2023-24 (~1.5 yr behind) | PDF | c, a (history) | — | one-off reading | L | H | M |
| 14 | NHAI commercial operations | `POST nhai/api/commercial-operations` | works | JSON + PDFs, 591 items, mostly 2014–19 | d | "Details of Toll Plazas of NHAI" (2016) | low priority | L | H | S |
| 15 | Lok Sabha (coverage gap) | sansad.in LS API | works; annexures are inside the .docx / PDF already read (219 of 520 held answers have one) | — | e, c | LS-18 subject "National Highway" = 172 answers | widen search terms; `_SUBJECT_DROP` drops fastag / toll questions | M | H | S |
| 16 | NCRTC reports page | `ncrtc.in/reports/` | works now (WordPress, robots allow) | HTML / PDF | c, e | — | add to the metro corporation pages | L–M | H | S |
| 17 | Maharashtra finance / budget | `finance.maharashtra.gov.in` | works (WordPress; budget annexures not yet checked for works lists) | PDF | c, f | — | check budget annexures | L–M | M | M |

### Blocked / unreachable / needs a decision

| Source | Status | Why |
|---|---|---|
| e-Gazette (NH fee notifications, the strongest opening evidence) | **blocked in practice** | TLS fixable via AIA, but every page except home returns `error.aspx` on a direct GET (session-in-URL ASP.NET postback flow; we send no Referer). Captcha status unknown |
| NHAI TIS (toll plaza fee / COD pages) | **unreachable** | TCP timeout on 80 and 443 (three tries on 25-Nov-2026); retry from another egress |
| MoRTH site (annual reports, Monthly Summary for the Cabinet) | **blocked** | Angular SPA whose content API needs a `generate-token` call with credentials embedded in its JS; we send none. PIB Year End Reviews already in the DB |
| CPPP Results of Tenders (AOC) | **blocked: captcha** | `etenders.gov.in/eprocure/app?page=ResultOfTenders` lists nothing without a captcha; `eprocure.gov.in/cppp/resultoftenders` is 404 |
| data.gov.in | **built 26-Nov-2026 (API only)** | www.data.gov.in: robots.txt `User-agent: * / Disallow: /`, never fetched. api.data.gov.in (robots 404) with the user's registered key: see "data.gov.in (OGD)" below |
| MSRDC (msrdc.in) | blocked: TLS | certificate is for `*.mahaonline.gov.in` (wrong host; not an intermediate problem); http times out |
| MPRDC | blocked: TLS | expired self-signed certificate |
| maharashtra.gov.in | unreachable | DNS failure on 25-Nov-2026 |
| BSE / NSE / J Kumar / Afcons / HCC / Sadbhav / IRB PDFs | blocked | see `award-sources.md` (403, terms, token API, JS challenge, robots) |
| Nagpur Metro / MMRCL / Patna / KMRC | blocked | captcha / JavaScript-only / robots / stale (see `metro-corp-tenders.md`) |
| nhaiinvit.in | **do not link** | serves gambling spam links (compromised or lapsed); `raajmarginvit.in` parked; `bhinvit.in` does not resolve |
| Railways Pink Book | **built 19-Dec-2026** | permission mailed 26-Nov-2026, reminder 04-Dec-2026, no reply; the owner decided on 19-Dec-2026 to go ahead, credited on every page (row 10) |
| Hisaab PRs #56 / #58 / #59 | low priority, not ingested | Telangana local-body works (HMDA financial statement, Rangareddy / Medchal project headers). #51 (8 hand-entered Delhi NCR records, homepage-only sources) and #57 (Hyderabad land acquisition) skipped |

## What was built

### NHIDCL monthly status register (`sources/nhidcl_status.py`, `tracker nhidcl run | relink | status`)

* **Fetching.** The status page is read at most weekly; a report PDF only when its URL is new. The PDF is never
  written to disk: it carries contractor e-mail addresses. The raw store keeps the cleaned table as JSON
  (e-mail column dropped, phone numbers / e-mails cut from every cell), with the PDF's sha256 and URL. A contractor
  cell without a company word may be a proprietor's own name and is withheld (22 rows).
* **Parsing.** pdfplumber reads the ruled 20- / 22-column table. This follows the approach of Hisaab's
  `workers/nhidcl_card_review.py` (MIT, © 2026 theadiram and Hisaab contributors). Date order is decided per edition
  (Sep-2026 prints M/D/Y, Feb-2026 D-M-Y).
* **Matching.**
  * Exact: the PMIS id equals the GeoServer record's bpid. It is printed up to the Feb-2026 edition and carried to
    later editions by UPN; 54 records match this way.
  * Otherwise a score on state, NH, place names, km range, length, TPC / awarded cost and contractor. Only a 1:1
    match is published; a bridge or slope work on a longer stretch is kept as `part`.
* **Published.**
  * enrich_events / enrich_costs at 0.9: award, appointed date, actual completion, the likely completion date as the
    planned date (with the slip against the previous edition), termination, ongoing status; TPC and awarded cost.
  * A read-time overlay in `registry.load_rows` gives matched records the report's status, dates, progress, TPC and
    contractor. The stored row and the NHAI Data Lake diff are untouched. The card carries `status_source`; the story
    and the "late" caveat say "NHIDCL's monthly report".

### NHAI "Completed & PCC/PCOD Issue" list (`sources/nhai_completed.py`, `tracker nhai-completed run [--months N]`)

* **Parsing.** The MIS page is shared with `tracker awards` (cached weekly). Rows are parsed with nhai_awards'
  helpers.
* **Linking.** Linked with `award_link.Index`. O&M / TOT / tolling / way-side amenity / maintenance / building /
  consultancy rows and works much smaller than the package are never published as the package's completion.
* **Published.** One `completion` event per package (reported, dated by the first list that shows it, with the last
  list that did not) at 0.9 (accepted link) / 0.6 (weak).

### The Metro Rail Guy (`sources/tmrg_fetch.py`, `sources/tmrg.py`, `config/tmrg.toml`, `tracker tmrg …`)

* **Fetching.** The archive was backfilled once through the site's REST API: 78 requests, kept gzip-compressed in
  the raw store, so it is never re-fetched. `tracker tmrg check` is self-limited to once a week (posts / pages
  modified since the newest stored copy); the daily job calls it, and it returns at once on the other six days.
* **Last post: 01-Nov-2026**, about a sewage tunnel, outside our scope. The last post we drew facts from was
  03-Feb-2026; the info pages were last modified on 24-Dec-2025. It is recorded in `source_status` (`tmrg`).
* **Facts.**
  * From the headline (dated by the post) and from body sentences that state their own date (history: "invited bids
    … in July 2022").
  * Body sentences about other projects ("Prior to this, X had won …") are skipped.
  * Quotes are at most 15 words, verbatim, with personal names after titles cut ("Shri [name] inaugurated").
  * Every fact carries the post's date as `as_of`.
* **Tier `specialist`** (config): 0.8 when the quote is verified and the date is explicit; otherwise 0.7.
* **Staleness guard** (`can_set_current`, tested):
  * Status / progress never set a current field.
  * Any other fact may do so only when it is newer than the project's latest official update.
  * Events of types that can move a status chip (opening, award, L1, termination, completion) and fail the guard are
    capped at 0.7, so a newer official fact always wins.
* **Shared path.** Published to enrich_events / enrich_costs (extractor `tmrg`) for metro lines, RRTS, HSR and road
  corridors / packages. `bids_received` and `progress` stay in `tmrg_facts` (no shared event type yet).

## Run counts (25-Nov-2026)

### NHIDCL

* **Records with a status.** 73 of 224 NHIDCL records moved from "No status given" to a status: 62 done, 6 being
  built, 5 contract cancelled.
* **Rows.** 409 report rows: 71 matched 1:1, 62 parts, 276 without a 1:1 record (newer projects, packages of longer
  stretches).
* **Published.** 234 events, 152 cost figures.
* **Target slips Feb → Sep 2026** (likely completion), e.g. nhidcl-60096 31-Mar-2026 → 31-Oct-2026.

### NHAI completed list

Six monthly lists were read (status as on 01-Jun to 01-Nov-2026, 1,590–1,741 rows each).

* **Opening evidence.** 1,018 packages have opening evidence (accepted links). By their Data Lake status today:
  * 896 completed;
  * 116 open to traffic;
  * 5 "no status";
  * 1 terminated;
  * 0 under construction.

  So the Data Lake's status agrees with NHAI's own list. The new information is:
  * a completion-month window for 54 packages first listed in Jul–Nov 2026;
  * official completion evidence for 6 packages the Data Lake does not show as done, e.g. the Delhi–Dehradun
    Ganeshpur–Mohand Pkg-1, which has no status in the Data Lake.
* **Not yet in NHAI's completed list.** None of the 17 "≥ 99 % but under construction" packages are in it (e.g. DVE
  Pkg 29–31).

### The Metro Rail Guy

3,569 posts and 268 pages were read, giving 3,691 facts.

**Facts by type:**

| Type | Facts |
|---|---|
| tender invited | 1,135 |
| award | 833 |
| bids received | 675 |
| lowest bid (L1) | 459 |
| sanction | 161 |
| inauguration | 143 |
| trial run | 125 |
| groundbreaking | 92 |
| opened | 35 |
| termination | 26 |
| progress | 7 |

* **Published.** 1,596 facts on 91 of our projects:

  | Project type | Facts |
  |---|---|
  | metro lines | 1,245 |
  | HSR | 140 |
  | RRTS | 110 |
  | road corridors | 101 |

  This gives 1,318 events and 195 award values. Projects gaining a fact:
  * a contractor: 71;
  * an award: 62;
  * an opening event: 44.
* **Held.** 2,095 facts (no entity of ours): 427 road posts with no corridor / package match, and city-level metro
  posts (Chennai 206, Bengaluru 138, Mumbai 115, Delhi 113; projects such as CMRL Phase 2, Patna, Kanpur, Agra,
  DMRC Phase 4 priority corridors). These are the mapping candidates (`tracker tmrg status --held`).
* **Date range.** 12-Jul-2015 → 03-Feb-2026.
* **Conflicts.** 0 found by the award-contractor and opening-vs-status checks.

## Follow-ups built on 26-Nov-2026

### NHIDCL register-only records (`sources/nhidcl_records.py`, part of `tracker nhidcl run | relink`)

* **What.** A register row with no 1:1 record of ours becomes a registry record: agency NHIDCL, layer
  `nhidcl_status_register`, key = NHIDCL's PMIS id where an edition printed it (220 records), else the PMP UPN (42).
  No geometry; `tracker enrich corridors` drew an approximate line for 6. History starts on the day we recorded them;
  later editions are diffed like Data Lake snapshots. A Data Lake snapshot never delists them (`registry.FOREIGN_LAYERS`).
* **Counts.** 262 records: 116 done, 106 being built, 13 contract cancelled, 11 approved, 10 awarded, 6 open with work
  left. The 60 `part` rows (a bridge or slope work on a longer record) stay stored only.
* **De-duplication.** 3 rows are the same work as a MoRTH record and were merged into it (morth-50299, morth-50300,
  morth-52319: they take the register's status). 88 new records carry `possible_duplicate_of` (73 weak NHIDCL
  matches, the rest plausible MoRTH / NHAI records): `tracker nhidcl status` and the card's raw block list them.
  No NHAI record met the merge rule.
* **Site.** They are list-only (no page): with pages the build would be about 19,540 files. They are left out of
  the stem corridors (their names are long work descriptions) and of the change feed (nothing to link to).

### MMRDA project pages (`sources/metro_mmrda.py`, `config/metro_mmrda.toml`, `tracker metro mmrda`)

* 11 pages (lines 1, 2A, 2B, 4, 4A, 5, 6, 7, 9 + 7A, 12, monorail); only the Overview / Project Features / Details /
  Present Status tabs are stored. 213 facts, all quote-verified, tier official.
* MMRDA publishes progress per civil activity (piers 95 %, deck slab 92 %), not one figure per line: stored as
  `works_progress` facts (164 rows), never as `progress_pct`. The pages give no target dates and no package /
  contractor details.

### Rajya Sabha answers and annexure tables (`enrich_sources.crawl_rajya_sabha`, `sansad_annexures.py`)

* 190 Rajya Sabha answers of the road ministry (sessions 263-267; the title search returns nothing newer than
  session 267, April 2025). PDF tables are kept as `| cell | cell |` rows.
* `tracker enrich annexures` reads the tables of every stored answer (both houses): 4,498 rows in 140 answers, 683
  linked to 312 of our packages / corridors. 71 have a revised target date (23 of them only from the Rajya Sabha).

### IHMCL fee plazas (`sources/ihmcl_plazas.py`, `tracker ihmcl run | relink | status`)

* 1,221 plazas (edition of 07-Jul-2026). 272 linked to 203 packages with the section pinned (km range, package
  number or both end places), 289 weak, 660 unlinked. One `tolling` event per plaza and package; no status is changed.
* `tracker audit` check `tolling_vs_status`: 21 packages shown as being built / awarded / approved with a plaza
  (4 on greenfield packages, 7 on widening jobs where the old road stays tolled, 10 unclear; 5 firm links, 16 weak).

### data.gov.in (OGD) project tables (`sources/datagov.py`, `config/datagov.toml`, `tracker datagov run | relink | status`)

* **Access.** Only `api.data.gov.in` (`/lists` catalogue search, `/resource/<index_name>` rows), with the registered
  key from `~/.config/datagovin.key`. The key is read at run time and is never printed, logged or stored: requests
  go through a non-storing client, the cleaned copy is stored under the key-free reference
  `https://api.data.gov.in/resource/<index_name>`, and `api-key=` is scrubbed from every error text (tested).
  `www.data.gov.in` is refused in code. 2 s between requests; catalogue searches at most weekly; a dataset is
  re-read only when the catalogue's `updated` stamp changes.
* **Catalogue.** The title filter matches whole words, any of them, and ignores phrases and hyphenated words (it
  then lists all ~131,000 datasets), so the config holds 29 single words. 26-Nov-2026: 1,538 datasets catalogued,
  **140 kept** (96 highway, 35 rail, 9 metro; 23 updated in 2026), 1,398 skipped with a reason: aggregate tables
  (state / year / category-wise) 602, no project-name column 307, no fact column 150, tables about people 132, not
  works 98, other subjects 89, land acquisition 20 (never fetched, like the tables about people).
* **Rows.** 3,894 rows in the raw store as cleaned JSON (phones, e-mails, names after honorifics cut; person
  columns dropped; a contractor cell without a company word withheld). Columns are mapped by their titles with
  the Parliament-annexure rules plus three cost kinds. Dates arrive three ways (text, ISO timestamps, spreadsheet
  serial numbers such as 45626 = 30-11-2024); the quote shows a serial number with the date it stands for.
* **Linking.** Highways: `award_link.Index`, accepted links only, plus NHAI's own project code when the row prints
  it; a match below 0.85 needs the length to agree; a works row never takes a maintenance record. Metro: the
  catalogue's line or single-line project, lengths agreeing. Rail: every place of both names, kind and length
  compatible. A record matched by two rows of one table is held. No record is created.
* **Published** (extractor / source `datagov`, 0.85 or 0.7, costs 0.1 lower): 1,148 events and 797 costs on 739
  records (630 highway, 98 rail, 11 metro): 452 planned completion dates (332 records with a revised date), 346
  "being built" reports, 133 sanction and 120 appointed dates, 41 dated completions, 30 reported completions,
  24 awards, 5 terminations. 206 linked rows were duplicates of facts already held from Parliament answers (same
  project, event type and date, or same amount) and were not published again. **2,544 rows are held**
  (`datagov_held`): rail projects we do not hold 388, weak or ambiguous highway matches about 900, blank / total
  rows 152, lengths that differ 96.
* **After the no-link rule (26-Nov-2026, later the same day).** The counts above are what links to our records.
  What is published is less: 49 of the 140 kept datasets are tied to a Rajya Sabha answer (46 highway, 3 rail
  whose rows were already known), giving 736 events and 399 costs on 413 highway records. 636 linked rows of the
  other 91 datasets are withheld (398 highway, 189 rail, 49 metro): 54 datasets have no date in their title, 14
  are dated 2026 (after the Rajya Sabha search's last session), and for the rest no answer of that day carries
  the table or its PDF is gone (27 answer files return 404; 23 dated datasets remain untied). 916 answer PDFs were read once for this.
* **Source link: no link, no fact** ("a source behind every fact").
  * The catalogue and the dataset JSON give no page address or slug. Without a key `/resource/<index_name>`
    answers "Authorization field missing". The only keyless page is `api.data.gov.in/swagger/<index_name>` (JSON:
    title, columns, licence, no rows), kept as `data.reference` only.
  * Tried by hand on 26-Nov-2026 and dead: `www.data.gov.in/search?title=<title>` returns unrelated datasets, and
    a `/resource/<slug>` guessed from the title is "not found". Neither is used.
  * So a dataset's facts are published only when the table is tied to the Parliament answer it is the annexure of:
    same house, same date as in the dataset title, at least 60 % of the table's project names in the answer's
    text (of twin answers of that day carrying the same table, the fuller one, then the lower question number). The link is the answer PDF; the label "Rajya Sabha Unstarred Q.286 of
    2024-07-24 (table published on data.gov.in: …)".
  * Every other dataset's linked rows stay in `datagov_rows` with state `withheld` (why `no_source_link`); nothing
    of them is in enrich_events / enrich_costs or any export. `tracker datagov status` counts them.
  * `tracker datagov answers` (also called by `run`, each date once) reads the Rajya Sabha answers given on the
    dates in kept dataset titles (road, railway and urban ministries' answers of that day; the ministry field is
    often wrong or empty, so the question title counts too) and keeps those that carry a dataset's table
    (`documents`, source `datagov_sansad`, read by no other layer).
  * **Why the held Rajya Sabha answers stopped at April 2025.** The house's search API
    (`integration.rajyasabha.digital`) holds sessions 225 to 267, 13-Mar-2012 to 04-Apr-2025; sessions 268 and
    later return nothing for any term or ministry. It is a source cutoff, not our search terms. (The older
    crawlers were also narrow: road ministry with highway words from session 263, and "Metro / RRTS" titles; no
    railway answers.) The 14 kept datasets dated 2026 therefore cannot be tied yet; their dates are asked again
    on later runs. All 140 kept datasets are Rajya Sabha tables; no held Lok Sabha answer has the same date as
    one of them (22 share most rows with a Lok Sabha answer of another date, whose facts the Parliament parsers
    already read). 54 kept datasets have no date in their title and cannot be tied by this rule.
* **Cards.** Highway cards get the facts through `enrich_export`. The rail and metro exports read only their own
  registry events, so `datagov.card_events` / `card_costs` hand them the facts in their shapes: rail card `events`
  and `cost_lineage`, metro card `events` (cost figures as "Cost reported" events).
* **Caveats.**
  * About 40 kept datasets have no date in their title: their dated facts are published, but status reports are not
    (nothing to date them by), and their costs carry no as-of date.
  * A table whose title says "completed" marks its rows completed as of the title's date (highways and rail only).
  * A status is read from a remark only when the cell is short and plain ("Final location survey completed" is
    not a completed line).
  * One table prints ₹5,801.05 crore for both Lucknow Metro Phase 1B and a Noida extension: an amount with paise
    that two projects of one table share is not published.
