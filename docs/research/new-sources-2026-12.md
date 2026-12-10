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

## From the Hisaab registry (04-Dec-2026)

The state-development source registry of [Hisaab](https://github.com/theadiram/Hisaab) (MIT licence, (c) 2026
theadiram and Hisaab contributors; `data/state-development-sources.json` on main, split per state in its open PR #60)
lists department pages for states where we hold no state tenders. Four were checked with the same client and rules as
above (one request per page, robots.txt first: `pwd.cg.nic.in` and `crda.ap.gov.in` have none, `bsrdcl.bihar.gov.in`
says `Allow: /`; no captcha, login or form post-back; nothing about land or plots requested). Hisaab's registry only
pointed to the pages; none of its code is used. Verdicts are also kept in `config/state_tender_pages.toml`.

| Source (Hisaab id) | URL | What it publishes | Verdict |
|---|---|---|---|
| Chhattisgarh PWD road NITs (`cg-pwd-road`) | `pwd.cg.nic.in/TenderNIT/NitRoad.aspx` | one ASP.NET table, no pagination: division, NIT no., tender no., work (English or Hindi), PAC in lakh, time allowed (month-day), contractor class, last day to apply for the form, due date, opening date. The road works up to Rs 10 lakh whose forms are sold at the division office; the department's "Live Tenders" page counts the same 14 road tenders (and 54 building ones, `NitBuilding.aspx`, not read: buildings are not transport). Larger works go to cgeproc | **built** (`cgpwd`) |
| APCRDA notifications (`ap-crda-tenders-awards`) | `crda.ap.gov.in/apcrdav2/views/NotificationsView.aspx` | one page, all departments by default (a department filter needs a post-back, not used): tender / auction notices (number, department, initiated on, valid up to, description, sometimes "Estimate Cost Rs. ...") and "Awarded Works" (AP eProcurement tender id, work, successful bidder; no date or value). Documents are on apeprocurement.gov.in after login | **built** (`apcrda`): transport notices -> tenders, awards -> `award_items` |
| BSRDCL tenders (`bihar-roads`) | `bsrdcl.bihar.gov.in/tenders.aspx` | an Angular shell; its own data calls `/new-api/tenders` (status PUBLISHED, or any) and `/new-api/projects` answered with no rows; `/new-api/notices` holds 9 notices of 2022-2024 (scanned PDFs, two letters of acceptance). The site names Bihar eProc 2.0 (token + captcha) as the official record | not built: nothing to read |
| Arunachal IPR tender notices (`arunachal-ipr-tenders`) | `www.arunachalipr.gov.in/tenders` | newspaper notices as PDFs (mostly scanned), about 20 a page, newest 16-Jun-2026, many titled only "NIT" or "Tender Notice"; no closing date or value on the page | not built: low yield, PDFs only; Arunachal Tenders (GePNIC) is crawled |

Two more pages on `pwd.cg.nic.in`, "Live Tenders" (counts and a year / category / office search) and "Opened Tenders",
need form post-backs per office and year: not used.

**Measured on a copy of the database (04-Dec-2026, one run of `tracker tenders sites`, 4 requests, 6 s):**

| | Chhattisgarh | Andhra Pradesh | Bihar |
|---|---:|---:|---:|
| rows read | 14 | 9 notices + 32 awarded works | 0 |
| live transport tenders added | **13** (12 road, 1 bridge; all with the published estimate, Rs 3.0-10 lakh, Rs 1.06 crore in all) | 0 (an RfP for programme management, housekeeping, cloud services, a district cooling PPP, water-plant O&M, energy stations, data centres, software) | 0 |
| state's live transport tenders in the citizen files | 9 -> 22 (the 9 are MoRTH / NHAI works on CPPP) | 25 (unchanged) | 47 (unchanged) |
| linked to a project of ours | 0 (small works on PWD roads; no NH / SH number, no record of ours) | - | - |
| award evidence | - | 32 awards (10 firms): 18 land-pooling zone infrastructure packages, 14 government buildings; none on a record of ours (`unlinked`) | - |

Hindi titles: two of the 14 rows were classed "not transport" until the classifier learned the Hindi words for road,
bridge and works (`tender_class.RULES_VERSION` 2026-12-04.1); none of the 28,553 stored tenders changed sector or kind.
APCRDA's "District Cooling System ... along Seed Access Road" was classed "road"; a district cooling system or a data
centre is now not transport.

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
NH field plausibly is the same work (e.g. `morth-65465` "Kolde village to Khetia MP border", no NH). The user decided (04-Dec-2026) to take
the NH number from the report where the match is unambiguous; see the next section.

## NH numbers from the report for records that publish none (04-Dec-2026)

A Data Lake record whose own NH field and name give no NH number takes the one the report's row names for the work,
only when the match is unambiguous (`mospi_flash.nh_fill_check`):

* exactly one record: the row's 1:1 match, or for a held row its only plausible record (the held row is then
  `attached` to it and publishes like a matched one; no record is created);
* the report names exactly one NH number for the work (`report_nhs`: old numbers and roads the work only meets, as
  in "from junction with NH-20" or "intersection with ... NH-3", are not the road worked on);
* the same agency and state(s) (a row the report files under MoRTH may be an NHAI or NHIDCL record: they build for
  the ministry; added 04-Dec-2026 on the user's decision, everything else unchanged);
* a strong name match: two places of the record's name in the row's name, or its one place and overlapping km, or the
  record's own full description (PMIS name) giving the same NH number;
* the same cost within 10 % (the record must publish one of at least Rs 15 crore: the report lists works of Rs 150
  crore and above, and smaller figures turned out to be DPR study fees or other units), and the length within
  0.67–1.5 x where both give one;
* no other row of the edition gives the record a different number.

The record's own `nh` field is never changed or read over: `registry.load_rows` (and the audit) add `nh_report` with
its provenance (`nh_source`: the report, its month, URL, row). The card exports it as `facts.nh_from_report`
(contract 2.30) beside `nh_numbers` / `nh_from_name`, and the page shows the number with the note "NH-x per MoSPI
Flash Report, October 2026; the agency's own record gives no NH number", linked to the report.

**Result (October 2026 edition).** 5 records take an NH number:

| Record | NH | From |
|---|---|---|
| `morth-50066` Mhaswad to Tembhurni (Maharashtra) | 548C | matched row |
| `morth-50371` Aramgarh to Shamshabad Section (Telangana) | 44 | matched row |
| `morth-91702` Odisha border to Narasamapeta (Andhra Pradesh) | 326A | matched row |
| `nhai-n-02021-10004-up` 4/6L Southern Ayodhya Bypass (Uttar Pradesh) | 27 | matched row |
| `morth-91703` Anantapur – Kalyandurg (Andhra Pradesh) | 544DD | held row, attached (its PMIS name gives NH-544DD; cost within 6 %) |

Of the 249 held road rows (no 1:1 match), 240 have a plausible record; for 64 of them a plausible record has no NH
number. One was attached (above); the other 63 stay held. Most single candidates were cost coincidences with a
different road ("Jintur-Parbhani" against the report's "Sautada to Shirapur", both about Rs 350 crore and 39 km), or
DPR-study records whose cost is the consultancy fee (`morth-50384`, Rs 0.41 crore). Of 46 matched rows whose record
has no NH number, 4 gave one; 36 rows name none themselves, 3 records publish no usable cost, 2 costs and 1 length
differ.

Letting a MoRTH row match an NHAI or NHIDCL record changed nothing: all 7 rows held for "agency differs" fail the
place test as well (another road with a similar cost, e.g. NH-61 "km 101 to 125" against NHIDCL's Pfutsero–Phek, km
19.9 to 40.1; NH-135A's Mirzapur bypass against the Kanpur ring road), so they stay held, now with that reason.

Held rows whose plausible record has no NH number (`tracker mospi status --held` lists them with the same reasons):

| State | Report row (agency, PAIMANA code) | NH in the report | Plausible record(s) | Why held |
|---|---|---|---|---|
| Andhra Pradesh | Rehabilitation and Upgradation to 2-lane with paved shoulders… (MoRTH, 618257) | 516E | `nhai-n-07068-01001-ap` | the names share fewer than two places |
| Arunachal Pradesh | Construction of road from Bile-Migging section of Frontier Highway… (MoRTH, 619268) | 913 | `nhidcl-dn-09013-04002-ar`, `nhidcl-60012` | several plausible records |
| Assam | Construction of Mangaldoi Bypass NH-15 starting at Ch 26400 and… (MoRTH, 617895) | 15 | `morth-55556`, `morth-55566`, `morth-55567` | several plausible records |
| Assam | Construction of 4 lane Gauripur Bypass Starting bfrom Km 852.56 of… (MoRTH, 617896) | 31 | `morth-55556` | the record publishes no usable cost (none) |
| Assam | 4-Laning of Jamugurihat to end of Biswanath Chariali By-Pass from Km… (NHIDCL, 618436) | 52 | `nhidcl-60044`, `nhidcl-155289`, `nhidcl-91259` | several plausible records |
| Bihar | Construction of 4 Lane ROB and its approaches at the level crossing… (MoRTH, 617969) | — | `nhai-n-02025-07004-wb`, `morth-50617` | several plausible records |
| Bihar | Ara Bypass (NHAI, 618775) | — | `morth-62906` | the report names no NH number for the work |
| Bihar, Jharkhand | 6L Greenfield Varanasi-Ranchi-Kolkata Highway from Anarbansalea… (NHAI, 618724) | — | `nhai-n-04044-01001-br`, `nhai-n-04044-04004-jh`, `nhai-n-04044-01004-br` | several plausible records |
| Chhattisgarh | Upgradation of Bilaspur-Takhatpur-Mungeli-Pandariya-Pondi Road on… (MoRTH, 618018) | 130A | `morth-54054`, `nhai-n-04010-03002-cg`, `nhai-n-04010-04001-cg` | several plausible records |
| Chhattisgarh | Upgradation to Two lane with Paved Shoulder Configuration of… (MoRTH, 617972) | 130D | `morth-52133`, `morth-64949`, `nhai-n-04010-02002-cg` | several plausible records |
| Chhattisgarh | Bemetara Bypass NH 30 (MoRTH, 617908) | 30 | `morth-52097`, `morth-52175` | several plausible records |
| Chhattisgarh | Upgradation of Ambikapur-Ramanujganj-Garwa road of NH-343,… (MoRTH, 618014) | 343 | `morth-52114`, `nhai-n-04010-03002-cg`, `morth-64939` | several plausible records |
| Chhattisgarh | Upgradation of Ambikapur Ramanujganj - Garhwa Road NH 343 of… (MoRTH, 618016) | 343 | `morth-64939` | the record publishes no usable cost (none) |
| Chhattisgarh | Upgradation of Keonchi - Ratanpur Road of NH 45 Package-I, from… (MoRTH, 618015) | 45 | `morth-64944` | the record publishes no usable cost (none) |
| Chhattisgarh | Upgradation of Keonchi - Ratanpur Road of NH 45 Package-II, from… (MoRTH, 618017) | 45 | `morth-64944` | the record publishes no usable cost (none) |
| Jammu and Kashmir | Up-gradation to 2-lane with Paved Shoulder from Km 12.850 to… (NHIDCL, 618394) | — | `nhai-n-02007-01001-jk`, `nhidcl-151430`, `nhidcl-66765` | several plausible records |
| Jammu and Kashmir | Up-gradation to 4-lane with Paved Shoulder of Jammu-Akhnoor road… (NHIDCL, 618406) | 144A | `nhidcl-60058`, `nhidcl-102178`, `nhai-n-02007-01001-jk` | several plausible records |
| Jammu and Kashmir | Widening and Up-gradation to 2-Lane with Paved Shoulder of… (NHIDCL, 618397) | 244 | `nhidcl-dn-09008-02027-jm`, `nhai-n-02007-01001-jk`, `nhai-n-09106-01001-jk` | several plausible records |
| Jammu and Kashmir | Up-gradation to 2-lane with Paved Shoulder from Km 20.300 to Km… (NHIDCL, 618398) | 244 | `nhai-n-02007-01001-jk`, `nhidcl-151430` | several plausible records |
| Jharkhand | Construction of bypass around Chatra Town on NH-22 old NH-99 in the… (MoRTH, 619005) | 22 | `nhai-n-04044-04004-jh` | the names share fewer than two places |
| Karnataka | Widening to Two Lane with Paved Shoulders from KB Cross to… (MoRTH, 618086) | 150A | `morth-50456`, `morth-61479`, `nhai-n-04025-07002-ka` | several plausible records |
| Karnataka | Widening to intermediate/two lane to 2 lane with paved shoulder from… (MoRTH, 618087) | 150A | `morth-61479`, `morth-54098` | several plausible records |
| Karnataka | Widening to 4 lane from Km 51.60 to 76.20 Hebri to Parkala and from… (MoRTH, 618109) | 169A | `morth-50475`, `morth-54082`, `morth-61467` | several plausible records |
| Karnataka | Widening to 2LPS from Km 67 to Km 115 on Kadur-Hosadurga section NH… (MoRTH, 617999) | 173 | `morth-61123` | the record publishes no usable cost (4.0) |
| Madhya Pradesh | Indore - Edlabad Pkg-II [Tejajinagar to Balwara] (NHAI, 618621) | — | `nhai-n-04005-01003-mp`, `nhai-n-04006-05001-mp`, `nhai-n-08085-01002-mp` | several plausible records |
| Madhya Pradesh | Outer Ring Road of Jabalpur Town from Amjhar Road including Airport… (NHAI, 618688) | — | `morth-50233`, `nhai-n-04019-11003-mp`, `nhai-n-02008-19001-mp` | several plausible records |
| Maharashtra | Kopargaon to Savali Vihir section (MoRTH, 617965) | — | `morth-50082`, `nhai-n-09024-01002-mh` | several plausible records |
| Maharashtra | Nandurshingote to Kolhar (MoRTH, 618088) | — | `morth-101774`, `morth-50110`, `nhai-n-04001-07001-mh` | several plausible records |
| Maharashtra | Paithan - Shirur section 2LPS Km 0.0 to 55.00 (MoRTH, 618172) | — | `morth-101760`, `morth-65261`, `nhai-n-04001-13001-mh` | several plausible records |
| Maharashtra | Shirur-Kharda section from 55937 km to 114486 km to 2LPS/4L (MoRTH, 618173) | — | `morth-64591`, `morth-64979`, `morth-65262` | several plausible records |
| Maharashtra | Rehabilitation and upgradation from ch km 50/200 to 56/800 and km… (MoRTH, 618176) | — | `morth-65465`, `nhai-n-04001-13001-mh`, `nhai-n-04001-29001-mh` | several plausible records |
| Maharashtra | Rehabilitation and upgradation of Patur - Balapur - Shegaon section… (MoRTH, 619260) | — | `morth-101785`, `nhai-n-04005-05001-mh` | several plausible records |
| Maharashtra | Construction of RoB in view of Railway Level Crossing No.20 near… (MoRTH, 619349) | 161H | `morth-64623`, `morth-65468` | several plausible records |
| Maharashtra | Strengthening and Widening of road Sakoli-… (MoRTH, 618133) | 353C | `morth-67623`, `morth-50013`, `morth-101787` | several plausible records |
| Maharashtra | Rehabilitation /Upgradation from Lagam to Alapalli section Desing… (MoRTH, 618134) | 353C | `morth-50013`, `morth-67623`, `morth-64588` | several plausible records |
| Maharashtra | Rehabilitation and Up-gradation of Gangakhed Loha section of NH-361F… (MoRTH, 618139) | 361F | `morth-64595`, `morth-65469`, `nhai-n-04014-04001-mh` | several plausible records |
| Maharashtra | Construction of a 6-Lane Elevated Corridor from Km 593766 to Km… (NHAI, 619299) | 48 | `morth-64595`, `morth-65469`, `nhai-n-02002-03001-mh` | several plausible records |
| Maharashtra | Rehabilitation and Up-gradation of i. Deogaon phata to Digras phata… (MoRTH, 618150) | 548B | `morth-64636`, `nhai-n-05015-05004-mh`, `nhai-n-05015-07001-mh` | several plausible records |
| Maharashtra | Rehabilitation & upgradation of Jamkhed to Sautada Section of NH548… (MoRTH, 618154) | 548D | `morth-65265` | the names share fewer than two places |
| Maharashtra | Widening, Reconstruction & Up-gradation to 2 lane with Paved… (MoRTH, 618047) | 561 | `nhai-n-04008-09005-mh`, `morth-50024`, `nhai-n-04013-02003-mh` | several plausible records |
| Maharashtra | Widening, Reconstruction & Up-gradation to 2 lane with Paved… (MoRTH, 618138) | 561 | `morth-65469` | the names share fewer than two places |
| Maharashtra | Up-gradation to 2/4 lane with paved shoulder configuration of NH-652… (MoRTH, 618049) | 652 | `nhai-n-04008-09004-mh`, `nhai-n-04008-09008-mh`, `nhai-n-04014-01001-mh` | several plausible records |
| Maharashtra | Kante - Wakad section of NH-66 4L PS from Km.281/300 to 332/200 (MoRTH, 617948) | 66 | `morth-60261`, `morth-60262`, `nhai-n-04008-09005-mh` | several plausible records |
| Maharashtra | Pune raigarh District Border To Mangaon Ch 69000 to 103775 NH-753F (MoRTH, 618180) | 753F | `morth-65467` | the names share fewer than two places |
| Maharashtra | Capacity Augmentation in the stretch of Pimpri Sado Vadape section… (NHAI, 619204) | 848 | `nhai-n-02008-21002-mh`, `morth-64595` | several plausible records |
| Maharashtra | Upgradation of 2L/4L with Paved Shoulder of Shirwal-Lonand Section… (NHAI, 618754) | 965DD, 965D | `morth-50078` | the report names several NH numbers (965DD, 965D) |
| Meghalaya | Improvement and Widening two lannig with paved Shoulder of NH 127B… (MoRTH, 618076) | 127B | `nhidcl-152814` | the names share fewer than two places |
| Nagaland | Widening of existing Single lane / Intermediate lane road to 2 lane… (MoRTH, 617886) | 61 | `nhidcl-122657` | the names share fewer than two places |
| Odisha | Widening & strengthenlng to 2LPS from km 0,000 to 40.000 Dhaugaon-… (MoRTH, 618012) | 326 | `morth-52174` | the names share fewer than two places |
| Telangana | Widening to 2 lane with paved shoulders from Km 62/920 to km 106/830… (MoRTH, 618183) | — | `morth-50391` | the report names no NH number for the work |
| Telangana | Construction of 4-lane flyover at Amberpet-X road, Hyderabad on… (MoRTH, 618001) | 202 | `morth-80640` | cost differs (report 216.53 / 265.88 cr, record 186.7 cr) |
| Telangana | Widening to two/four lane with paved shoulders from Km.34.250 to… (MoRTH, 618140) | 365A | `morth-50367`, `nhai-n-09058-01001-ts`, `nhai-n-05011-02003-ts` | several plausible records |
| Telangana | Widening to 2 lane with Paved Shoulders of Medak - Siddipet section… (MoRTH, 618197) | 765DG | `morth-50390` | the names share fewer than two places |
| Uttar Pradesh | Construction of 4 lane Mirzapur bypass including bridge over river… (MoRTH, 618247) | 135A | `nhai-n-02005-23002-up` | the names share fewer than two places |
| Uttar Pradesh | Improvement and Up-gradation to two Lane with Paved Shoulder/Four… (MoRTH, 618252) | 227A | `nhai-n-08024-02002-up`, `nhai-n-09086-01003-up`, `nhai-n-11009-02001-up` | several plausible records |
| Uttar Pradesh | Improvement and up-gradation of NH-227B 84 Kosi Parikrama Marg… (MoRTH, 618114) | 227B | `nhai-n-11009-02002-up` | the names share fewer than two places |
| Uttar Pradesh | Construction of two lane with paved shoulders bypass to… (NHAI, 618843) | 319D, 31 | `nhai-n-02021-10003-up`, `nhai-n-02021-10004-up`, `nhai-n-08026-03006-up` | several plausible records |
| Uttar Pradesh | 4 -Laning of MP/UP Border to Kabarai section of NH-34&35 from km… (NHAI, 618669) | 34 | `nhai-n-04021-03001-up`, `nhai-n-04017-11003-up`, `nhai-n-11009-01001-up` | several plausible records |
| Uttar Pradesh | Construction of Deoria Bypass from existing Km. 27.140 to existing… (MoRTH, 618262) | 727A | `nhai-n-02005-23002-up` | the names share fewer than two places |
| Uttar Pradesh | Construction of Salempur bypass to 4LPS from km 64.000 of NH-727A Km… (MoRTH, 618260) | 727A, 727B | `nhai-n-09086-01003-up`, `nhai-n-11009-02001-up` | several plausible records |
| Uttar Pradesh | Construction of four lane highway with paved shoulder from Km.74.700… (MoRTH, 618164) | 731A | `nhai-n-08024-02003-up`, `nhai-n-11009-02002-up` | several plausible records |
| Uttar Pradesh | Construction of 4-lane highway with paved shoulder from km 112.950… (MoRTH, 619182) | 731A | `nhai-n-11009-01001-up`, `nhai-n-01005-01006-up`, `nhai-n-09086-01003-up` | several plausible records |
| Uttar Pradesh | Widening/Upgradation to four lane configuration of… (MoRTH, 618267) | 731K | `nhai-n-02005-23001-up`, `nhai-n-08024-01001-up` | several plausible records |

Re-measured on a copy of the 04-Dec database with the report's numbers (`tracker audit run`):

| | before | after |
|---|---:|---:|
| official NH numbers with no record | 212 | **210** (326A and 544DD now covered) |
| NH km covered, each NH up to its length | 81,071 (63 %) | 81,264 (63 %) |
| the same with a line drawn | 76,287 | 76,441 |
| Maharashtra, NH km covered (each NH up to its length) | 7,798 of 17,681 (44 %), 42 of 101 NHs missing | 7,857 (44 %), 42 of 101 |

`report_nhs` also reads "NH-347 C", "NH 752 I" and "NH 131 A" as 347C, 752I and 131A, and no longer takes a road the
work only meets as its NH; two more MoRTH works became records of our own (113).

## Railway and metro rows (05-Dec-2026)

The same report lists the Ministry of Railways' ongoing projects (288 rows in the October 2026 edition) and MoHUA's
urban public transport projects (31 rows: metro phases and lines, two station precinct works). They are now read and
linked 1:1 to our rail projects and metro phases / lines (`sources/mospi_transit.py`; rules in the architecture
section "MoSPI monthly Flash Report"). No rail project or metro line is created from a row.

| October 2026 edition | rows | linked | held | skipped |
|---|---:|---:|---:|---:|
| Ministry of Railways, rail works (the other 4 rows are Kolkata Metro lines) | 284 | **177** | 77 | 30 (signalling / TCAS, workshops and factories, stations, test tracks, electrification-only works) |
| metro (MoHUA's 31 urban public transport rows, the railway ministry's 4 Kolkata Metro rows) | 35 | **31** (29 phases / projects, 2 Kolkata lines) | 2 | 2 (station precinct works) |

Every MoHUA metro row names a catalogue project (one name pattern added: "DMRTS Phase - IV [3 Priority
Corridors]"); 28 of them agree with the cost we hold, one (Jaipur Phase 1C) has no cost of ours. Phases of several lines
(Bengaluru Phase 2: four lines; Chennai Phase II: three) keep their figures at the phase, as PIB's phase figures do.

Measured on a copy of the 05-Dec database (rail and metro snapshots and the export run before and after; nothing else
changed):

| | rail | metro |
|---|---:|---:|
| pages that change | 177 of 993 | 48 of 106 |
| status: sanctioned / not published -> being built (newer "ongoing" listing with a start month) | 10 | 5 (approved -> being built: progress above 0 %) |
| a target where none was published | 145 | 11 |
| a published date in place of one worked out from "completed in N years" | - | 6 |
| a target replaced by the report's | 0 (the report's dates fill gaps only) | 0 |
| newly late against the report's date | **40** (37 against its revised date, 3 against the original; median 248 days, 2 over five years) | 0 |
| late count on the home and list pages | 12 -> 52 | 16 -> 16 |
| approval month where none was published | 131 | 8 |
| latest cost changed (63 up, 9 by rounding only, 4 new) | 76 | 14 |

Held rows by reason:

| kind | reason | rows |
|---|---|---:|
| rail | no rail project of ours has these places | 40 |
| rail | the row names much more than the record (a larger or combined project) | 10 |
| rail | cost differs from ours | 7 |
| rail | another kind of work | 6 |
| rail | length differs | 5 |
| rail | the name gives fewer than two places | 4 |
| rail | more than one record fits | 3 |
| rail | no cost to compare and the names only partly agree | 2 |
| metro | more than one record fits | 2 |

| sl | kind | state | row (as printed, cut) | why held |
|---:|---|---|---|---|
| 816 | metro | West Bengal | Dum Dum Airport-New Garia via Rajerhat - Construction of Metro Railway 32 km | fits more than one line: kolkata-yellow-line, kolkata-orange-line |
| 820 | metro | West Bengal | Baranagar-Barrackpore & Dakshineswar - Construction of Metro Railway 14.5 km | fits more than one line: kolkata-blue-line, kolkata-pink-line |
| 535 | rail | Andhra Pradesh | South Central Railway - Rail road over double line between Guntakal West-Mallapa Gate 9.64 | no rail project of ours has these places |
| 536 | rail | Andhra Pradesh | Flyover between Pendurthi-Simhachalam North to avoid surface crossing at Simhachalam 7.135 | no rail project of ours has these places |
| 537 | rail | Andhra Pradesh | 3rd & 4 th line Vadlapudi-Gate Jn. incl. tie line between Gangavaram Port- Visakhapatnam S | no rail project of ours has these places |
| 542 | rail | Assam | Agthori-Kamakhya section with construction of new Rail-cum-Road bridge at Saraighat 7.20 k | 'Agthori – Kamakhya Doubling with New Rail cum Road Bridge at Sarighat' is another kind of work (doubling); 'Agthori – Kamakhya with new Rai |
| 546 | rail | Assam | Guwahati-Dibrugarh via Tinsukia & Simaluguri-Dibrugarh 656 rkm | no rail project of ours has these places |
| 547 | rail | Assam | Mariani-Jorhat Town-Furkating & Tinsukia Jn -Makum-Tirap & Makum-Dangri single line 174 rk | only 29% of the row's places are in 'Furkating – Tinsukia Doubling' |
| 548 | rail | Assam | Harmuty-Murkongselek incl branch line 230 rkm Northeast Frontier Railway PB135/2018-19/COR | no rail project of ours has these places |
| 552 | rail | Bihar | East Central Railway - Construction of Bulb line at Nabinagar Ankorah 17.49Km PB45/ECoR/20 | the name gives fewer than two places |
| 558 | rail | Bihar | Fatuah-Islampur incl. material modification for extension of new line from Neora to Daniaw | only 33% of the row's places are in 'Daniawan – Biharsharif new line' |
| 563 | rail | Bihar | Rampur Dumra-Tal-Rajendrapul - Addl bridge and doubling 14 km | no cost to compare and not all places agree with 'Rampur Dumra – Tal – Rajendrapul Doubling including Ganga Bridge' |
| 572 | rail | Chhattisgarh | Boridand-Ambikapur 118.81 km Umbrella work PB57/2019-20/NR | 'Boridand – Ambikapur Doubling' is 80 km, the row 118.81 km |
| 574 | rail | Chhattisgarh | 3rd & 4th line - Saragbundia & Madwarani 12.2 km PB72/NR/2022-23 | no rail project of ours has these places |
| 576 | rail | Delhi | Anand Vihar-Tilak Bridge - 3rd & 4th line 9.77 km | cost differs from 'Anand Vihar – Tilak Bridge 3rd & 4th line' (37%) |
| 577 | rail | Goa | Chandorgaon-Cansaulim rail flyover 16 km Umbrella work PB57/2019-20/NR | no rail project of ours has these places |
| 580 | rail | Gujarat | Bhildi-Viramgam 157 km with new material modification for Mehsana-Taranga Hill 57.4 km - g | cost differs from 'Bhildi – Viramgam Gauge Conversion' (65%) |
| 582 | rail | Gujarat | Petlad-Bhadran 22.5 km | no rail project of ours has these places |
| 583 | rail | Gujarat | Samlaya-Timba Road 53.53 km | no rail project of ours has these places |
| 584 | rail | Gujarat | Samni-Jambusar 24.08 km | no rail project of ours has these places |
| 594 | rail | Gujarat | Miyagam-Karjan-Dabhoi-Samlaya 96.46 km- Gauge conversion with electrification | no rail project of ours has these places |
| 597 | rail | Gujarat | Nadiad-Petlad 37.26 km | no rail project of ours has these places |
| 598 | rail | Gujarat | New BG line intersection 5 nos between Geratpur-Sanand & Botad-Ahmedabad 16.51 km PB29/NR/ | 'Ahmedabad – Botad Gauge Conversion' is another kind of work (gauge_conversion) |
| 599 | rail | Haryana | Doubling between Bhiwani - Dobh Bahali PB73/2023-24/NR | no rail project of ours has these places |
| 602 | rail | Jharkhand | Pradhankhunta Jn-Patherdih Bazar-Bhojudih 17.1 km Umbrella work PB57/2019- 20/NR | no rail project of ours has these places |
| 604 | rail | Jharkhand | Koderma-Ranchi 189 km | no rail project of ours has these places |
| 606 | rail | Jharkhand | Gomoh - Flyover for down trains 20 km | no rail project of ours has these places |
| 609 | rail | Jharkhand | Permanent diversion of fire affected Dhanbad-Chandrapura line by Dhanbad- Ispatnagar line  | no rail project of ours has these places |
| 611 | rail | Karnataka | Toranagallu-Ranjitpura doubling 23 Km | cost differs from 'Toranagallu – Ranjithpura Doubling' (68%) |
| 612 | rail | Karnataka | Yeshvanthpur Channasandra 21.7 km | the name gives fewer than two places |
| 616 | rail | Karnataka | Hubli-Ankola 167 km | no rail project of ours has these places |
| 619 | rail | Karnataka | Bangalore-Whitefield-Bangalore City-Krishnarajapuram 23.08 km - Quadrupling | no rail project of ours has these places |
| 625 | rail | Kerala | Kumbalam-Turavur - Patch doubling 15.59 km | cost differs from 'Kumbalam – Thuravur doubling' (32%) |
| 626 | rail | Kerala | Ernakulam-Kumbalam - Patch doubling 7.71 km | cost differs from 'Ernakulam – Kumbalam doubling' (26%) |
| 631 | rail | Madhya Pradesh | Katni-Singrauli (261 km) | more than one rail project fits: 'Katni – Singrauli Doubling', 'Katni – Singrauli 3rd and 4th line' |
| 632 | rail | Madhya Pradesh | Katni - Grade separator / bypass 21.50 km | 'Katni – Grade separator / Bypass' is 35 km, the row 21.5 km |
| 633 | rail | Madhya Pradesh | Indore - Jabalpur 342 km | 'Indore – Budni New Line' is 205 km, the row 342 km |
| 644 | rail | Maharashtra | Central Railway - Double chord line between Nilaje and Kopar 4.495 km PB34/CR/2023-24 | no rail project of ours has these places |
| 657 | rail | Maharashtra | Nagbhir - Nagpur 106.15 km | no rail project of ours has these places |
| 658 | rail | Maharashtra | Mumbai Urban Transport Project Phase-III/A | no rail project of ours has these places |
| 659 | rail | Maharashtra | Mumbai Urban Transport Project Phase-III | no rail project of ours has these places |
| 661 | rail | Meghalaya | Byrnihat-Shillong 108.4 km | cost differs from 'Byrnihat – Shillong' (51%) |
| 662 | rail | Andhra Pradesh, Karnataka | Cuddapah-Bangalore Bangarapet 255.4 km | no rail project of ours has these places |
| 667 | rail | Andhra Pradesh, Maharashtra, Telangana | Akola-Dhone via Purna, Mudkhed, Secunderabad, Mehboobnagar excl. Purna- Mudkhed & Bolarum- | only 33% of the row's places are in 'Secunderabad – Mehboobnagar Doubling' |
| 668 | rail | Andhra Pradesh, Odisha | Vizianagaram-SambalpurTitlagarh - 3rd line 264.60 km | no rail project of ours has these places |
| 673 | rail | Andhra Pradesh, Tamil Nadu | Renigunta 9.60 km, Wadi 7.60 km & Gooty 3.8 km - Bypass | no rail project of ours has these places |
| 676 | rail | Andhra Pradesh, Telangana | South Central Railway- Rail connectivity to Amaravati, Capital of Andhra Pradesh Errupalem | no rail project of ours has these places |
| 679 | rail | Andhra Pradesh, Telangana | Vijayawada19.50 km & Kazipet10.65 km -Byepass line | 'Kazipet – Vijaywada 3rd line' is another kind of work (third_line) |
| 683 | rail | Assam, Tripura | Badarpur-Jiribam, Katakhal-Bhairabi & Badarpur-Karimganj-Sabroom incl Karimganj- Maishasan | only 18% of the row's places are in 'Agartala – Sabroom New Line'; only 18% of the row's places are in 'Agartala – Akhaura New Line' |
| 692 | rail | Bihar, Uttar Pradesh | Construction of surface traingle between Bhadaura and new crossing station Karma Dildarnag | no rail project of ours has these places |
| 697 | rail | Chhattisgarh, Maharashtra | 4th line - Bhilai-Bhilai nagar 8.8 km PB72/NR/2022-23 | more than one rail project fits: '4th line – Bhilai – Durg link cabin', '4th line – Bhilai – Bhilainagar' |
| 709 | rail | Gujarat, Rajasthan | Ahmedabad-Himmatnagar-Udaipur 299.2 km incl. Modasa-Shamlaji Road 22.53 km | no cost to compare and not all places agree with 'Ahmedabad – Himmatnagar – Udaipur gauge conversion' |
| 719 | rail | Jharkhand, West Bengal | Dankuni-Chandanpur- 4th line25.41 km as 1st phase of Dankuni-Saktigarh 4th line with new m | only 40% of the row's places are in 'Saktigarh – Chandanpur 4th line' |
| 730 | rail | Madhya Pradesh, Maharashtra | Ratlam-Mhow-Khandwa-Akola 472.64 km including material modification for Fatehabad-Chandraw | 'Ratlam – Akola Gauge Conversion' is another kind of work (gauge_conversion); only 25% of the row's places are in 'Ratlam – Khandwa Gauge Co |
| 732 | rail | Madhya Pradesh, Maharashtra | Mumbai Urban Transport Project Phase-II | the name gives fewer than two places |
| 745 | rail | Puducherry, Tamil Nadu | Tiruchchirappalli-Nagore-Karaikal with extension of Nagapattinam-Velankani- Tiruthiraipund | only 33% of the row's places are in 'Karaikal – Peralam new line' |
| 748 | rail | Uttar Pradesh, West Bengal | Sainthia, Sitarampur, Mughalsarai, Allahabad & Etawah - Bypass 35 km | only 40% of the row's places are in 'Mughalsarai – Allahabad 3rd line' |
| 749 | rail | Odisha | Bondamunda - Rourkela - 4th line 9.3 km | no rail project of ours has these places |
| 750 | rail | Odisha | Brundamal - Jharsuguda - Fly-over connection for joining down line 6.6 km | no rail project of ours has these places |
| 751 | rail | Odisha | 3rd & 4th line between Sarla - Sason 8 km PB73/2023-24/NR | no rail project of ours has these places |
| 752 | rail | Odisha | Rourkela-Bondamunda A-Cabin 5th line 10 km Umbrella work PB57/2019-20/NR | no rail project of ours has these places |
| 754 | rail | Odisha | Construction of Paradeep- Badabandha 3rd & 4th line 18.51 km PB34/ECOR/2023-24 | 'Cuttack – Paradeep (Badabandha) 3rd and 4th Line' is 72 km, the row 18.51 km |
| 763 | rail | Odisha | Jarapaada-Budhapank with flyover at Talcher Road - 3rd & 4th line 47 44 km | 'Jarapada – Budhapank 3rd & 4th Line with flyover at Talcher' is 101 km, the row 44 km |
| 767 | rail | Odisha | Talcher-Angul - New line with Y-connection at Talcher 14.475 km umbrella work PB23/2018-19 | no rail project of ours has these places |
| 768 | rail | Odisha | Baghuapal-Fly-over 20 km | no rail project of ours has these places |
| 770 | rail | Odisha | Gandhamardan iron ore mines to Goaldih railway Station 12.76 km PB29/NR/2022-23 | no rail project of ours has these places |
| 774 | rail | Rajasthan | Ajmer-Chittaurgarh-Udaipur 300 km, incl. material modifications for extension from Udaipur | no rail project of ours has these places |
| 776 | rail | Rajasthan | North Western Railway- New broad gauge line between Merta city- Ras 51.40 km & Bypass at M | 'Merta City – Ras & Bypass at Merta Road new line' is another kind of work (new_line) |
| 780 | rail | Rajasthan | Dholpur-Sirmuttra with extension to Gangapur City 144.6 km | more than one rail project fits: 'Dholpur – Sirmuttra Gauge Conversion with new line extension upto Gangapur City', 'Dholpur – Sirmuttra Gau |
| 784 | rail | Rajasthan | Sawaimadhopur - Bypass line 6.98 km Umbrella work PB57/2019-20/NR | the name gives fewer than two places |
| 787 | rail | Tamil Nadu | Mayiladuturai-Tiruvarur-Karaikkudi & Tiruturaipundi-Agastiyampalli, incl restoration of Ne | only 22% of the row's places are in 'Mannargudi – Pattukkottai new line'; only 33% of the row's places are in 'Mayiladuturai – Karaikkudi ga |
| 791 | rail | Tamil Nadu | Rameswaram-Dhanushkodi - New line 17.2 km umbrella work PB23/2018-19/NR | no rail project of ours has these places |
| 804 | rail | Uttar Pradesh | Lalitpur - Birari with flyover at Lalitpur 15.80 km | 'Lalitpur – Birari Doubling' is another kind of work (doubling) |
| 805 | rail | Uttar Pradesh | Allahabad-Bamhrauli - 4th line 10 km with fly-over at Subedarganj | no rail project of ours has these places |
| 807 | rail | Uttar Pradesh | Aligarh-Daud Khan - 3rd line 6.9 km & construction of flyover at Daud Khan | cost differs from 'Aligarh – Daud Khan 3rd line' (40%) |
| 808 | rail | Uttar Pradesh | Bhandai - Flyover for Etawah bound down trains 10 km | no rail project of ours has these places |
| 812 | rail | Uttar Pradesh | Aligarh-Harduaganj flyover 22 km | no rail project of ours has these places |
| 814 | rail | West Bengal | Kalinarayanpur-Krishnanagar with Krishnanagar-Shantipur-Nabadwipghat - GC, Krishnanagar-Ch | only 15% of the row's places are in 'Nabadwipghat – Nabadwipdham new line'; only 15% of the row's places are in 'Naihati – Ranaghat 3rd line |
| 815 | rail | West Bengal | Tarakeswar-Bishnupur with extension upto Dhaniakhali, Arambagh-Irphala, Irphala- Ghatal 11 | only 27% of the row's places are in 'Tarakeshwar – Bishnupur New Line' |

Not done, for a decision:

* **Rail statuses and late counts follow the report.** Rail and metro pages have no agency record, so the report is
  one more official source in their registries and its "ongoing" listing moves 10 rail and 5 metro statuses (chips,
  counts and the map too) and 40 rail pages become late. On road pages the counts keep the agency's own status;
  doing the same here would need the road pages' separate "reported" lead on the rail and metro pages.
* **The report's dates replace no target.** Letting the newest official date win (the rail registry's own rule for
  Parliament answers) would change 32 rail and 25 metro targets, some earlier than the one shown (Patna: Sep-2030 per
  Parliament, Jun-2027 per the report), and end "late" on 6 rail and 10 metro pages; not done.
* **Jaipur Metro Phase 1C** is in the report as approved; the catalogue shows that line only once a sanction is
  published, and the report alone does not reveal it.
* **Held rows with no rail project of ours (40)**: the rail registry makes projects from Parliament's and PIB's lists;
  these rows could become rail projects the same way, not done without a decision.

## Next

1. KPPP (row 3): a tender source of its own (not GePNIC), road departments only (PWD, KRDCL, KSHIP, BBMP, BMRCL,
   K-RIDE, "National Highways"). **Built 10-Dec-2026** (site `kppp` in config/state_tender_pages.toml): every
   department is read and the org rules decide, BBMP and Bengaluru's city corporations excluded as local bodies
   (docs/architecture.md, "Karnataka's KPPP").
2. Approximate lines for works that name one place ("X bypass", "at X"): centred on the place along the NH with the
   published length. Not built: a bypass leaves the old road, so the line would sit on the wrong road.
3. Retry morth.gov.in's legacy document paths and NHAI TIS from another egress.
