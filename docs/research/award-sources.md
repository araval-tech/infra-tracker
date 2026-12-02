# Contract awards: NHAI's own lists and contractors' exchange disclosures (2026-11-25)

Why: the NHAI Data Lake lags on contract changes. Vadodara–Mumbai Expressway Pkg-IX (`nhai-n-01001-11008-gj`) still
shows its 2023 contract as "under construction" after the balance work was re-let; Pkg-VIII
(`nhai-n-01001-11007-gj`) shows "terminated" with no word of the new contractor. Two primary sources were added:
NHAI's monthly MIS lists and the contractors' own regulation-30 disclosures.

Method: the project's own client identity (User-Agent `infra-tracker/0.1`, no Referer, no cookies carried between
sites, robots.txt fetched first per host, >= 1.5–2 s between requests to a host). One or a few requests per URL; no
captcha pages, no logins, no challenge solving, no header changes after a refusal. Land-acquisition / plot / khasra
material was never requested. Where a site refused or its terms forbid automated collection, the route was dropped.

## Verdicts

| route | URL | robots.txt | terms | result | used |
|---|---|---|---|---|---|
| NHAI MIS page | `POST https://nhai.gov.in/nhai/api/rest_api` (multipart `nid=project-informations-mis`, `language=en`) — the call the SPA page `/#/project-informations-mis` makes | 404 (allowed) | copyright policy: content "should not be reproduced partially or fully, without due permission … the content-source must be appropriately acknowledged" | JSON with the page HTML; ~290 PDF links by FY / month / list | **yes** — facts + short row quote + link to NHAI's PDF, never the PDFs |
| NHAI "Bid Awarded in the Year" | `POST /nhai/api/commontype` (`tid=bid-awarded-in-year`, `vid=common_type`) | 404 | as above | only FY 2017-18 … 2019-20 PDFs | no (stale) |
| NHAI list PDFs | `https://nhai.gov.in/nhai/sites/default/files/mix_file/<name>.pdf` | 404 | as above | text PDFs (pypdf), "Status as on <date>" on every page | **yes** |
| BSE announcements API | `https://api.bseindia.com/BseIndiaAPI/api/AnnSubCategoryGetData/w?...` | `api.bseindia.com/robots.txt` itself answers 403 | bseindia.com disclaimer: "Any reproduction, redistribution or transmission … of any such information contained on the Website is strictly prohibited" (no explicit scraping clause) | **HTTP 403** (Akamai "Access Denied") for our client | **no — blocked** (not retried with other headers) |
| NSE announcements | `https://www.nseindia.com/api/corporate-announcements?...` (redirects to www.nseindia.in) | `User-agent: * / Allow: / / Disallow: /market-data-test` | terms of use: "User is prohibited to conduct any systematic or automated data collection activities (including scraping, data mining, data extraction and data harvesting) on or in relation to our Website" | one probe answered JSON without cookies | **no — terms prohibit automated collection** (the probe's data was not used or kept) |
| Company IR pages | see the table below / `config/contractors.toml` | per site | per site | | **11 of 17** (IRB: titles only) |

### Company investor-relations pages (regulation-30 intimations)

| company | listing | robots.txt | terms | format | used |
|---|---|---|---|---|---|
| Ashoka Buildcon | https://www.ashokabuildcon.com/company-anouncements.php | allows (Disallow /backup/ /beta/ /testing/) | none linked | static list "Announcement dtd. DD.MM.YYYY reg. …"; some entries undated; some filings missing (e.g. the 09-Nov-2026 Pkg-IX LoA) | **yes** |
| PNC Infratech | (none) https://www.pncinfratech.com/financials.html | allows | footer links IndiaMART's terms ("Systematic retrieval … through robots, spiders … prohibited") | no regulation-30 announcements published | no |
| KNR Constructions | https://www.knrcl.com/announcements-under-reg-30.html | 404 | none | per-year pages; stops at FY 2023-24 (later pages 404) | no (stale) |
| H.G. Infra Engineering | https://www.hginfra.com/announcements | `Allow: /` | disclaimer: no scraping / reproduction clause | one static page, ~630 entries, "Title - Month DD, YYYY"; tables in letters | **yes** |
| G R Infraprojects | https://www.grinfra.com/intimations-under-regulation-30/ | `Allow: /` | none | static accordion by FY, dated titles; some PDFs have **no text layer** (print-to-PDF, glyphs drawn as curves; 6 of 28 in the backfill) → title only | **yes, partly** |
| Dilip Buildcon | https://dilipbuildcon.com/investors/intimation-to-stock-exchanges/ (+ /2/ …) | allows | Privacy-2020.pdf: no overloading / no obtaining material "not intentionally made available"; no scraping clause | Elementor loop grid; selective (no FY 2026-27 regulation-30 group) | **yes** |
| IRB Infrastructure | https://www.irb.co.in/home/disclosurescorp-announcements/ | listing allowed; **`Disallow: /home/wp-content/uploads/`** (every PDF) | privacy policy only | static table, dated headlines | **titles only** |
| Ceigall India | https://ceigall.com/regulation-46-of-sebi-lodr/ | allows (/wp-admin/ only) | none found | one static Elementor page, dates in titles | **yes** |
| NCC | https://ncclimited.com/announcements-disclosures.html | `Allow: /` | "for personal and non-commercial purposes" (this site is non-commercial) | static table "DD-MM-YYYY - Title"; monthly order summaries without project names | **yes** |
| J. Kumar Infraprojects | https://www.jkumar.com/investor-corner/… | 404 | none | list only via `jkumar.com/jkumar-api`, **HTTP 401** without an `Authorization` header (a token embedded in their JS) | **no — blocked** (no credentials sent) |
| Afcons Infrastructure | https://afcons.com/corporate-announcement-stock-exchange-announcement-and-disclosure/ | allows | not read | **Sucuri JavaScript challenge** on every page | **no — blocked** |
| HCC | https://www.hccindia.com/investors (form) | allows | "No material from this site may be copied, … reproduced … without prior written permission from HCC" | form POST needing a session cookie + CSRF token (HTTP 500 without) | **no — blocked** |
| Welspun Enterprises | https://www.welspunenterprises.com/company-disclosure.php | no rules ("Disalow" misspelt) | privacy policy only | static accordion, no dates (dates from the letters; `cd_<unix time>` used only to window) | **yes** |
| Sadbhav Engineering | https://www.sadbhaveng.com/ | **`User-agent: * / Disallow: /`** (googlebot only) | not checked | — | **no — robots** |
| RVNL | https://rvnl.org/Intimation_to_stock_exchange → `RVNL_cms/frontend/getGeneralDisclosures/en/<FY>` | SPA page (no rules) | none (footer Terms link is `#`) | the page's own JSON; uploader names dropped before storing | **yes** |
| IRCON | https://www.ircon.org/investor-relations/notices-and-other-announcements/other-announcements | 404 | none (privacy policy only) | static Drupal table, `<time datetime>`; uploads lag filings | **yes** |
| KEC International | https://www.kecrpg.com/stock-exchange-intimations | empty | "No material from this site may be copied … reproduced, republished … without prior written permission" (fair use excepted) | JSON embedded in the page; order filings are multi-order press releases without project names | **yes, facts only** (little road / rail content) |

## NHAI MIS lists: where, naming, frequency

* Page: nhai.gov.in → Project Information → MIS (`/#/project-informations-mis`), filled from the `rest_api` call above.
  Two tabs (Current = FY 2024-25 onwards, Archive = FY 2020-21 … 2023-24), one accordion per month.
* Lists per month (labels on the page → kind): "Awarded But not Start" (`awarded_not_started`; the PDFs are titled
  "Awarded but not start" / "Awarded not appointed"), "Project Awarded in FY …" (`awarded_in_fy`; the last one is FY
  2024-25, `Awarded_Projects_2024-25.pdf`, re-linked under every month since April 2025), "Balance For Award
  Projects" (`balance_for_award`), "Under Implementation" (`under_implementation`), "Completed Projects".
* Names follow no pattern: `Awarded_year_01-04-2024.pdf`, `awarded_but_not_start.pdf`, `Balance_for_award_04-25.pdf`,
  `MIS_Report-May_BFA-1-05-2026.pdf`, `Awarded_not_appointed-OCT2026.pdf`, `Balance_for_award_November-OCT2026.pdf`
  … — so the page is read for the links, never guessed.
* Frequency: monthly; a month's set is posted in the first days of the next month ("Status as on 01-Nov-2026",
  Last-Modified 05-Nov-2026 for October 2026). Some months lack a list (e.g. Nov / Dec 2025 have only "Awarded But
  not Start").
* Columns differ by list and drift over time (2025-26 "awarded but not started" lists dropped the cost and mode
  columns, dates wrap as "28-03-\n2025"): the parser reads rows from the right and keeps the row text as printed.
* Crawl: MIS page at most weekly; a PDF when its URL is new, and the latest month's PDFs at most weekly; re-parsed only
  when the sha256 changes; every copy's rows kept (`award_rows`).

## Notes

* Filing PDFs carry the company secretary's name and membership number and office phone numbers: the extracted text
  is stored only after those are cut out; the PDFs themselves are kept unchanged in the local raw store (evidence,
  never published). Listing pages and RVNL's JSON are cleaned before they reach the raw store.
* Company IR pages are incomplete mirrors of the exchange feeds (Ashoka's page lacks its 09-Nov-2026 LoA for VME
  Pkg-IX; H.G. Infra and Dilip Buildcon lack some L1 letters). What is missing there stays missing here.

## First run (backfill of 24 months, 2026-11-25)

* NHAI: 51 list PDFs (23 awarded-but-not-started, 23 balance-for-award, 4 awarded-in-FY, 1 under-implementation)
  → 24,342 rows (93 % parsed fully); 761 award and 629 appointed-date items dated since 2024-11-25, of which 404 / 357
  linked (accepted or weak); linked rows that are smaller or ancillary works on a stretch (FOBs, black spots,
  lighting, maintenance) are kept but not shown as the project's award; 340 events and 70 cost figures published.
* Filings: 389 PDFs from 10 companies (376 with text, 8 without a text layer, plus IRB's robots-disallowed titles)
  → 286 items: 187 awards, 70 L1s, 26 appointed dates, 3 terminations; 29 linked (15 accepted, 14 weak; 28 events, 20 cost figures published); most of the
  rest are not road / metro / rail work tracked here (power transmission, water, buildings, abroad) or name projects
  not in the registry. LLM: 92 calls, $0.77 (cached in llm_cache).

## Package lists of the NHAI corridors (2026-12-02)

319 corridors; 4 road pages and their 7 sections had a package list (read by hand). Sources that list many corridors'
packages at once, looked for in the store first:

| source | what it gives | used |
|---|---|---|
| NHAI's monthly lists, as on 01-Nov-2026 (and earlier editions, for records the newest no longer carries) | one row per work, 3,923 rows | **yes**: 283 corridors (`list_rosters.py`) |
| NHIDCL's project list, 30-Sep-2026 | one row per work, with the PMIS id | **yes**: 5 corridors with no NHAI row |
| Parliament annexures (4,498 rows, 966 name a package) | tables of one state or one road; no table of corridors with their packages | no new package found by name and number that is certain; stated totals used (below) |
| Rajya Sabha Q.2453 (2023-03-22), 150 NHAI project codes | 144 are records already; 6 codes unknown, without a package list | no |
| CAG Report 19 of 2023, annexes | 66 sampled projects, not by corridor | no |
| data.gov.in tables | 173 rows with a project code, all known | no |

Totals, from Parliament answers and PIB releases: 13 corridors have one for the whole, 11 more one for a part (hand-read
ones included). A count of packages a release opens or lays the foundation stone of is no total.

Found by the lists and in no record: Jabalpur Outer Ring Road V, Kanpur–Lucknow Expressway II, Varanasi–Ranchi–Kolkata
16 and 17, Dahod–Bodeli–Vapi VI, Mahabalipuram–Puducherry III, Pathankot–Mandi 4, Tharad–Ahmedabad 2, Shimla–Mataur III;
not certain (a record of the same road, number or km): Shimla–Mataur I and II, Badvel–Nellore I, Pathankot–Mandi IIB,
Lucknow–Ayodhya–Gorakhpur 4 and 5, Rameshwar–Paradeep I and II, Sambalpur–Ranchi III and V, Pinjore–Nalagarh 1,
Dahod–Bodeli–Vapi IV, three NH-2 packages of 2001.

No list found for 20 corridors: 11 have only maintenance or toll contracts as records; 9 have works records (3 NHAI, 5
MoRTH, 1 NHIDCL) that no list row is linked to for certain. Searched besides: PIB, both Houses' answers and the tenders
in the store, by the corridor's name and "package" (toll-bundle rows and one 2021 annexure row found, no list).
NHAI rows with a package number that are on none of the 319 corridors are left out (Jevargi–Shorapur,
Aryankavu–Edamon–Kadambattukonam, Marutharoad–Karimba, Hyderabad Regional Expressway, Ghazipur–Manikpur, Patna Ring Road
IV and others).

Works given out by MoRTH through state PWDs are on none of these lists; no public list of their packages was found.
