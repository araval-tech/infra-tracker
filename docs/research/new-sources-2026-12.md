# New sources for missing highways, map lines and tenders (survey 2026-12-03)

Why: the data-gap audit of 03-Dec-2026 (`data/audit/2026-12-03.md`) names three big gaps:

* **(1) highways not covered**: 253 of 660 numbered national highways have no record of ours; NH km covered (each NH
  counted up to its own length) 61 %, Maharashtra 43 %. The biggest missing ones (NH-548B, 753F, 516E, 752G, 544F,
  927A, 312, 752K, 753C, 505) are built by the state PWDs' NH wings for MoRTH, not by NHAI;
* **(2) projects with no line on the map**: 1,636 of 3,926 (rail 552, tender-derived state works 341, NHIDCL 257,
  RBDCK 125, NHAI 76, ...);
* **(3) tenders**: the 31 GePNIC portals answer "Portal Under Maintenance" since 28-Nov-2026.

The November survey (`new-sources-2026-11.md`) and the regional / state-highway / city-road / award / metro-tender
surveys were read first; sources built or judged blocked there were not surveyed again, except where something may
have changed (NHAI TIS, PAIMANA, the non-GePNIC state portals, Mahatenders, the CPPP aggregator).

**Method.** The project's own client (`http.PoliteClient`: UA `infra-tracker/0.1`, no Referer, robots.txt first per
origin, at least 2 s between requests to one host), a handful of requests per candidate, no logins, no captcha, no
other headers after a refusal. Certificate verification was never switched off; the AIA-completion approach of the
November survey (the intermediate the leaf certificate itself names, chain still to a certifi root) was used once, to
see what Bihar's portal serves. No land-acquisition, plot or khasra material was requested. Samples were kept in a
local working folder, not in the repo or the DB.

## Ranked table (value × reliability × effort)

Value and reliability are H / M / L; effort is S / M / L. "Built" means it is ingested in this change.

| # | Source | URL pattern | Access | Format / fields | Gap | Sample fact (URL) | Expected yield | V | R | E |
|---|---|---|---|---|---|---|---|---|---|---|
| 1 | **MoSPI monthly Flash Report** (PAIMANA, projects of Rs 150 crore and above) — **built** | list: `POST www.mospi.gov.in/api/publications-reports/get-web-publications-report-list` (search "Flash Report"); file: `www.mospi.gov.in/uploads/publications_reports/<ts>_<uuid>_FlashReport_<Month>_<YYYY>.pdf` | **works**: the list is the anonymous JSON the ministry's Publications page reads (no captcha); robots.txt is the site's HTML shell (no rules). MoSPI copyright policy (2026): reuse allowed with prominent attribution, modified data marked, never presented as official statistics | PDF, 158 pp (Reporting Services), monthly; Oct-2026 edition published 25-Nov-2026. Table 6: 972 road rows (NHAI 504, MoRTH 323, NHIDCL 145): name, agency, PAIMANA code, state, approval / start month, original / revised target month, original / revised cost, expenditure, physical %. Table 3: completed in the month (21 road rows) | 1 (+ status, cost) | "Muddanur to B. Kothapalli section of NH-716G from Km. 0/000 to Km. 56/500 …" (MoRTH, code 617990), Andhra Pradesh: target 08/2027 (`…/publications_reports1795599340535_…_FlashReport_October_2026_(1)_.pdf`) | **measured**: 111 MoRTH works become records, missing NHs 253 → 212, NH km covered 61 % → 63 %; 2,146 events and 1,151 costs on 703 records | H | H | M |
| 2 | **NHAI Data Lake `nh_network_of_india_new`** (NH network map) — **built** | `datalakew.nhai.gov.in/geoserver/NHAI/ows?…typeNames=NHAI:nh_network_of_india_new` | **works** (same GeoServer as the registry; robots 404; layer found with `GetCapabilities`, 47 layers) | GeoJSON, 7,452 segments, ~120 MB: NH number (`road_name`), state, agency (NHAI 1,933 / Road_Wing 427 / NHIDCL 107 / Others 4,985), lane status, `len` (km; NH segments sum to ~146,800 km, MoRTH's total 146,194 km), toll rates, traffic counts (not requested) | 2 | NH-505 (Himachal Pradesh): 289 km drawn, agency "Others", 2L | **measured**: 28 route-less NH works drawn along their NH (was 4 of them straight lines); with a line 75,868 → 76,287 NH km. Limited by work names that give no two places | M | H | S–M |
| 3 | **KPPP (Karnataka) public tender search** | `POST kppp.karnataka.gov.in/supplier-registration-service/v1/api/portal-service/works/search-eproc-tenders?page=0&size=…` body `{"category":"WORKS","status":"PUBLISHED","tenderType":"OPEN",…,"deptId":…}`; departments: `GET …/portal-service/departments/activeDepartment` | **works**: robots.txt `Allow: /`; the JSON the portal's own "Search Tender" page reads; no captcha, no login (the page's captcha service is not asked for by the search) | JSON: tender number, title, ECV (₹), department, location (division office), published / closing date and time, work category; 815 departments | 3 | "PWD/2026-27/BR/WORK_INDENT44867 Repair of CD in Haveri-Molakalmuru State highway … SH-02 km 14.69", ECV ₹6.34 lakh, closes 10-12-2026 | 2,618 live works tenders in all; roads: PWD 203, KRDCL 1, "National Highways" dept 0 live; BBMP / BMRCL / K-RIDE / KSHIP besides. The only Karnataka tenders we would hold (not GePNIC) | M–H | M | M |
| 4 | Lok Sabha / Rajya Sabha state statements ("NH works under construction in Tamil Nadu: 66 works") | `eparlib.sansad.in/bitstream/…/AU1642_….pdf` | works (already crawled by `sansad`; annexures read by `tracker enrich annexures`) | annexure tables: work, NH, length, cost, sanction date | 1 | Tamil Nadu, Dec-2024: 66 NH works, 1,197.8 km, ₹41,206.88 cr | rows that link to no record are held today; making "annexure-only" records would add MoRTH works older than PAIMANA's list. No new fetching | M | H | M |
| 5 | Tender-derived NH works | our `tenders` table | held already | MoRTH RO / state PWD NH division tender titles: NH, km range, work | 1 | 86 of the 253 missing NHs are named by at least one tender we hold | at most 86 NHs; tenders are not projects (needs the user's decision, like the state-highway `tw-` rows) | M | M | S |
| 6 | NHIDCL current tenders page | `www.nhidcl.com/en/tender` (Sectigo intermediate pinned in `config/tls/`) | works | HTML table: description, state, bid due date, CPPP tender id | 3 | "Construction of Uni-Directional Singhpora - Vailoo Twin Tube Tunnel … NH-244", bid due 10-12-2026, `2026_NHIDC_925785_1` | 3 live tenders, all also on CPPP: a fallback while CPPP is down | L | H | S |
| 7 | Data Lake corridor layers (`national_corridors`, `economic_corridors`, `bharatmala_corridors`) | same GeoServer | works (DescribeFeatureType only) | corridor code / name / category + line | 2 | — | corridor lines where the packages have none; not checked against our corridors yet | L–M | H | S |
| 8 | Data Lake `nhai_link_projects` (PMIS NHAI projects) | same GeoServer | works; carries officers' names, phone numbers and logins (fields would be whitelisted, as for `morth_link_projects`) | PMIS fields + line | 1, 2 | — | NHAI projects are already held from the UPC layers; little new | L | M | S |
| 9 | MoRTH legacy document paths (Annual Plan NH(O) sanction sheets, e.g. `morth.gov.in/sites/default/files/Sanction/2-OM-dt-NHAI-sanction-Annual-M.pdf`) | `morth.gov.in/sites/default/files/…` (found by a web search) | **timed out** twice on 03-Dec-2026 (robots.txt unreachable as well) | PDF: state-wise NH(O) works, length, TPC | 1 | — | potentially the full list of NH(O) sanctions per year; retry from another egress | H if reachable | ? | M |

### Blocked / unreachable / needs a decision

| Source | Status | Why |
|---|---|---|
| CPPP aggregator `eprocure.gov.in/cppp/` (latest active tenders of all portals) | **down** | serves the same "emergency maintenance" notice as the GePNIC portals (`etenders.gov.in` → `/Announcement.html`) |
| Mahatenders (Maharashtra) | **blocked** | connection reset on 03-Dec-2026; robots.txt was `Disallow: /` on 08-Nov-2026 |
| Bihar eProc 2.0 (`eproc2.bihar.gov.in/EPSV2Web/`) | **blocked: token + captcha** | the server omits the Sectigo OV R36 intermediate (AIA-fixable); the home page is an Angular shell whose tender lists need a JWT from `/rest/login/provideTokenObject`, and the login has a captcha. Not used |
| Andhra Pradesh / Telangana eProcurement | **blocked: login-first** | the home page posts a CSRF form to `login.html` from script; no open list |
| Gujarat nProcure | **unreachable** | no route to host (03-Dec-2026) |
| NHAI TIS (`tis.nhai.gov.in`) | **unreachable** | timed out again (03-Dec-2026, one try) |
| PAIMANA portal (`paimana-proj.mospi.gov.in`) | partly | public dashboard is aggregates only; `/Home/ViewPdf/<n>?path=FlashReport_…pdf` still answers HTTP 500. The same reports are on www.mospi.gov.in (row 1) |
| `ipm.mospi.gov.in` (older Flash Report PDFs) | **unreachable** | DNS failure |
| Border Roads Organisation (`bro.gov.in`) | **blocked: TLS** | certificate expired (`bro.gov.in`) / issued for another name (`www.bro.gov.in`); BRO builds NH-505 and other border NHs |
| morth.gov.in | **unreachable** | time-outs (row 9); the new site is the token-gated SPA of the November survey |

## What was built

* **MoSPI Flash Report** (`sources/mospi_flash.py`, `tracker mospi run | relink | status`): see the architecture
  section "MoSPI monthly Flash Report". New MoRTH works are list-only records (layer `mospi_flash_register`); every
  linked record gets the report's approval month, target month (with the slip between editions), "being built" as of
  the month, completion month and costs.
* **NH network map** (`nh_network.py`, `tracker mospi nh-network`): approximate lines along the work's own NH between
  two places of its name, before the straight-line fallback (method `nh_network`).

## Measured on a copy of the database (03-Dec-2026)

| | before | after |
|---|---:|---:|
| official NH numbers with no record | 253 | **212** |
| of which declared after 2019 | 36 | 27 |
| NH km covered, each NH up to its length (2019 lengths) | 78,926 (61 %) | **81,071 (63 %)** |
| the same with a line drawn | 75,868 (59 %) | 76,287 (59 %) |
| NH km covered (raw) | 125,548 (86 %) | 129,570 (89 %) |
| projects with no line (`geometry/no_line`) | 1,636 | 1,723 (+111 new list-only records, of which 15 are drawn) |
| NHIDCL records with no line | 257 | 248 |
| approximate routes | 19 (10 chainage, 9 straight) | 43 (10 chainage, 28 along the NH, 5 straight) |

Of the ten biggest missing NHs, 548B, 516E, 752K and 505 now have records. Maharashtra moves only from 43 % to 44 %:
its other rows (NH-548B Deogaon phata–Digras, 752G, 753F) are held, because a Data Lake MoRTH record with an empty
NH field plausibly is the same work (e.g. `morth-65465` "Kolde village to Khetia MP border", no NH). Filling those
records' NH numbers from the report's row is a decision for the user (it would change a Data Lake record's field);
`tracker mospi status --held` lists them.

## Next

1. KPPP (row 3): a tender source of its own (not GePNIC), road departments only (PWD, KRDCL, KSHIP, BBMP, BMRCL,
   K-RIDE, "National Highways").
2. Approximate lines for works that name one place ("X bypass", "at X"): centred on the place along the NH with the
   published length. Not built: a bypass leaves the old road, so the line would sit on the wrong road.
3. Retry morth.gov.in's legacy document paths and NHAI TIS from another egress.
