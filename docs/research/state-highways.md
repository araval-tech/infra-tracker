# State highways: source survey (2026-11-25)

Scope: state highways (SH-numbered roads) and major state road projects run by state PWDs, state road development
corporations and externally aided state highway programmes (World Bank / ADB / JICA). Out of scope: PMGSY and the
lenders' rural-connectivity programmes, city roads (see `city-roads.md`), and the state-built expressways
(`state-expressways.md`, layer `state_expressway`).

Method: the project's own client (`http.PoliteClient`: UA `infra-tracker/0.1`, no Referer, robots.txt per origin,
>= 2 s per host), one or two requests per URL, no captcha pages, no logins, certificate checks never disabled, no
undocumented XHR endpoints behind script-only pages. Land material was never requested: land-acquisition, R&R, LAQ,
khasra and plot pages / PDFs are skipped by URL and title, and land tables or columns met on works pages (KSHIP's LAQ
status table, HSRDC's "land for CA / LA" column) are dropped before anything is stored. No personal data is stored:
lender staff names (the World Bank API's team fields), "Responsible ADB Officer" blocks, page-footer contacts and
officials' names are cut, and a contractor named only as an individual ("K. Venkata Raju, Vijayawada") is withheld.
Raw pages are never written to disk: only the parsed rows / key-date lines are.

## Ranking (value × reliability × effort)

| rank | source | covers | access | fields | built |
|---|---|---|---|---|---|
| 1 | **ADB IATI activity file** `https://www.adb.org/iati/iati-activities-in.xml` + **ADB project pages** `https://www.adb.org/projects/<no>/main` | 29 state road programmes in 13 states (Bihar, MP, Rajasthan, Uttarakhand, Jharkhand, Chhattisgarh, Karnataka, Maharashtra, UP, TN, Assam, Sikkim) | robots allows `/iati/` and project pages (only `/projects/csv`, `/rss`, `/search/` disallowed); ADB content CC BY 3.0 IGO; a Cloudflare challenge is served to some clients (curl got one on robots.txt; the project client did not): treated as a gate, never passed | IATI: status, planned / actual start and end, implementing agency. Page: approval, signing, effectivity, **closing original / revised / actual**, project cost and ADB amount (US$), cumulative contract awards and disbursements, and the **SH subprojects named in the project's own document titles** | yes |
| 2 | **World Bank projects API** `https://search.worldbank.org/api/v2/projects` + **documents API** `/api/v2/wds` (ISR / restructuring paper text files on documents.worldbank.org) | 22 state road programmes in 14 states | API: robots 404 (allowed); documents.worldbank.org robots allow `/curated/`; WB datasets CC BY 4.0 | status, approval, closing date, project cost and commitment (US$); ISR key dates per loan (**original vs revised closing**), disbursed %, restructuring papers' closing extensions ("from September 30, 2024 to December 31, 2024") | yes |
| 3 | **KSHIP** (Karnataka) `https://kship.in/en/project_present_works.aspx`, `project_past_works.aspx`, `project_future_works.aspx` | 87 packages (KSHIP-I 45; KSHIP-II World Bank 22 + ADB 20 incl. 3 terminated contracts) + 7 KSHIP-III corridors | robots 404 (allowed); no captcha | per package: contractor, length, contract period, **contract amount, cumulative expenditure, start / contract completion / actual completion dates, status** (completed / in progress / terminated with date) | yes |
| 4 | **HSRDC** (Haryana) "All Works" PDF `https://hsrdc.org.in/DOCs/HSRDC-All-Works-21-05-2025.pdf` (linked from `Projects.aspx`) | 43 major works in progress / pipeline (roads, ROBs / RUBs, flyovers) | robots: none; PDF text-extractable | division, constituency, length, administrative approval, agreement amount, approval date, start, completion date, "% work completed" (report date in the file name); pipeline tables carry a land column (dropped) | yes |
| 5 | **Jharkhand RCD** `https://rcd.jharkhand.gov.in/major_road.php`, `shighs.php` | 53 major road projects; list of 18 SHs | robots: none | length, administrative approval (₹ lakh) and its date, % physical achievement, contractor; SH number / name / route / length | yes |
| 6 | **RBDCK** (Kerala) — see city-roads.md | ROBs / river bridges / roads → state works; flyovers → city roads | robots `Allow: /` | sanctions (AS / TS / revised AS with dates), completion date, % done | yes (crawled by `tracker cr`) |
| 7 | **Mizoram PWD** monthly progress report workbooks `https://pwd.mizoram.gov.in/page/monthly-progress-report-of-projects-under-pwd` | every division, monthly (latest Sep-2026) | reachable | per work: sanctioned / agreement amount (₹ lakh), contractor, commencement, target date, cumulative physical / financial progress | no (small works dominate; next) |
| 8 | **Tripura PWD** ongoing roads `https://pwd.tripura.gov.in/ongoing-roads/` | ~180 works | reachable | scheme, sanctioned length, project cost (₹ cr), achievement, % / status text | no (3 works ≥ ₹25 cr; next) |
| 9 | Odisha Works Dept flagship pages (SHDP, Biju Expressway) `https://works.odisha.gov.in/en/worksdepartmentmoredownloads/…` | programme totals | reachable; site licensed CC BY 4.0 | outlay, km developed (2016-17 text) | no (no project rows) |
| 10 | CPPP `eprocure` MoRTH CRIF tenders (already in our tenders table) | 119 Karnataka SH works (RO Bengaluru, "CRIF-KNT" job codes) | already crawled | SH number, km range, taluk / district in the title | linked (see "Tenders") |
| — | JICA ODA loans | JICA's India road loans are national / NE (NHIDCL) and urban; no state-highway programme found | `jica.go.jp` robots 404; the ODA loan list page moved (404) | — | no |

## Per state / UT (best official sources, one line each)

| state / UT | agency | best sources today | access status |
|---|---|---|---|
| Andhra Pradesh | APRDC / R&B | World Bank P096021 (AP & Telangana Road Sector, closed), P009995 | aprdc.ap.gov.in fails certificate verification |
| Arunachal Pradesh | PWD | none for SHs (NHIDCL is national) | arunachalpwd.org reachable; "acceptance of work" page only |
| Assam | PWD (Roads) | World Bank P096018 (ASRP), ADB 53335-001; ASRP scheme page (PAD, 2017 status PDF) | pwdroads.assam.gov.in reachable |
| Bihar | BSRDCL / RCD / BRPNNL | **ADB** 41127-013, 41629-013, 51180-001, 54364-001, 48373-007 (SH-58/82/84/85/102 … subprojects) | BSRDCL dashboards return the home page; rcd.bihar.gov.in DNS fails; BRPNNL's MPR is a form postback, its completed list has no costs / dates |
| Chhattisgarh | PWD | ADB 44427-013, 52002-001 | pwd.cg.gov.in / pwdcg.gov.in DNS fail; cgrdc.in redirect loop |
| Goa | PWD / GSIDC | none | pwd.goa.gov.in 1.6 KB stub; gsidc.goa.gov.in TLS fails |
| Gujarat | R&B / GSRDC | World Bank P114827 (GSHP II), P010566 | rnb.gujarat.gov.in 5.8 MB home page of photo "glimpses"; GSRDC DNS fails |
| Haryana | HSRDC / PWD (B&R) | **HSRDC All Works PDF**; PWD's SH maps / lengths page (no project data) | reachable |
| Himachal Pradesh | HPRIDC / PWD | World Bank P163328 (active), P096019 | hppwd.hp.gov.in reachable (SH / MDR list, no status) |
| Jharkhand | RCD | **RCD major road projects + SH list**; ADB 40005-013, 49125-001 | reachable |
| Karnataka | KSHIP / PWD | **KSHIP package tables**; World Bank P107649, P070421; ADB 42513-013, 42513-014; CRIF tenders (eprocure) | kship.in reachable; KRDCL DNS fails; KPWD portal has no project data |
| Kerala | PWD / KSTP / RBDCK / KIIFB | World Bank P130339, P072539; **RBDCK** (ROBs / roads) | kstp.kerala.gov.in 403; KIIFB's status form returns an empty table (3 tries, in a session) |
| Madhya Pradesh | MPRDC / PWD | **ADB** 37328-013, 43063-013, 47270-001, 49377-001, 51375-001, 56364-001 | mprdc.gov.in expired self-signed certificate (Progress1.pdf behind it); MP PWD WMS fails TLS (legacy renegotiation) |
| Maharashtra | PWD / MSRDC | ADB 52298-001, 52298-003 (pipeline); DGIPR Mahasamvad (event log, used by sx) | pwd.maharashtra.gov.in DNS fails; msrdc.in wrong-domain certificate; Mahatenders robots `Disallow: /` |
| Manipur | PWD | none | manipurpwd.gov.in / pwd.mn.gov.in DNS fail |
| Meghalaya | PWD / MIDFC | World Bank P168097 (MITP, active) | megpwd.gov.in reachable (scheme names, tender PDFs) |
| Mizoram | PWD | World Bank P145778, P069889; **PWD monthly progress XLSX** (next) | reachable |
| Nagaland | PWD | none | pwd.nagaland.gov.in DNS fails |
| Odisha | Works Dept | World Bank P096023; Works Dept SHDP page (totals, CC BY 4.0) | reachable; osrdc DNS fails |
| Punjab | PWD (B&R) / PRBDB / PIDB | World Bank P090585 | pwdpunjab.gov.in / pwdpb.gov.in DNS fail; PIDB lists PPP / funded project names only |
| Rajasthan | RSHA / PWD / RIDCOR | World Bank P157141 (active), P130164; **ADB** 49228-002/003/004 | PWD portal is an Angular app; RIDCOR lists "Mega Highways" names only; RSRDC DNS fails |
| Sikkim | Roads & Bridges | ADB 52159-003 | sikkimrmdd.gov.in times out |
| Tamil Nadu | Highways Dept / TNRDC | World Bank P143751, P050649; ADB 51337-001 (14 SH subprojects) | tnhighways.tn.gov.in loads content by script; TNRDC robots `Disallow: /` |
| Telangana | R&B | World Bank P096021 (shared with AP) | roadsbuildings / rnb.telangana.gov.in DNS fail |
| Tripura | PWD | **PWD ongoing roads table** (next) | reachable (its SH page is empty) |
| Uttar Pradesh | PWD / UPSHA | World Bank P147864, P067606; ADB 43574-025; 267 SH-numbered tenders in our table | uppwd.gov.in fails certificate verification; upsha.up.gov.in DNS fails |
| Uttarakhand | PWD | ADB 38255-023/033/043 | pwd.uk.gov.in reachable (ADB allotment letters, no status) |
| West Bengal | PWD / WBHDCL | none (World Bank P050650 was dropped) | wbpwd.gov.in TLS fails; wbhdcl.in DNS fails |
| Delhi | PWD | city works only (city-roads.md) | the Project Work Report table is script-loaded: not used |
| Jammu & Kashmir | PWD (R&B) | none public (EPM-JK is login-only) | jkpwdrb.nic.in / jkpwd.nic.in DNS fail |
| Ladakh | PWD | none | — |
| Chandigarh | Engineering Dept | none (city) | — |
| Puducherry | PWD | none | pwd.py.gov.in TLS fails |
| Andaman & Nicobar | APWD | none (3 SH tenders in our table) | apwd.andaman.gov.in DNS fails |
| Lakshadweep | — | none | — |
| Dadra & Nagar Haveli and Daman & Diu | PWD | none | — |

Budget work lists: state budget "list of works" PDFs exist for several states (Haryana PWD admin reports to 2019-20,
BSRDCL's RCD budget PDF) but none were found with per-work status; not built. DIPR releases: only Maharashtra's
Mahasamvad has a public search API (already used by sx); other state DIPR sites are script shells or unreachable.

## OpenStreetMap

State highways are mapped as `highway=primary|secondary|tertiary` ways with `ref` "SH 17" / "SH-17" / "SH17" (some
states prefix: "KA SH", "MSH"). One Overpass query per state for the SH numbers our rows name, via
overpass.openstreetmap.fr (overpass-api.de disallows `/api/`), cached 30 days like the sx Overpass cache. A line is
drawn only when it can be tied to the work: the whole SH when its mapped length is within 25 % of the published length
(exact), or the SH's ways between the two places the work's name gives (approximate, "cut between the places named"),
else a straight place-to-place line (approximate, GeoNames). Programmes are not drawn.

## Tenders already in our table

25,530 tenders. 478 titles name a state highway as the road worked on (SH-n, "State Highway No. n", "राज्य मार्ग n";
"near SH-14" / "junction with SH-1" landmark mentions in NHAI titles and "SH1)" sub-headings excluded): Uttar Pradesh
267, central portals 122 (119 of them MoRTH RO Bengaluru CRIF works on Karnataka SHs), Rajasthan 26, Uttarakhand 24,
Odisha 19, Kerala 5, Madhya Pradesh 4, A&N 3, Tamil Nadu 3, Punjab 2, Haryana 2, Jharkhand 1. Another 67 say "State
Highway(s)" without a number (53 are Tamil Nadu maintenance tenders). No Hindi "राज्य मार्ग" titles were found.
Karnataka (KPPP), Bihar (eproc2), AP / Telangana, Gujarat (nProcure) and Maharashtra (Mahatenders, robots) state
portals are not crawled, so most states with project data have no state-portal tenders to link.

## Blocked / unreachable (retry from another egress)

TLS: APRDC, uppwd.gov.in, wbpwd.gov.in, gsidc.goa.gov.in, pwd.py.gov.in, MPRDC (expired self-signed), MP PWD WMS,
msrdc.in (wrong domain). DNS: rcd.bihar.gov.in, upsha.up.gov.in, osrdc, gsrdc.co.in, pwdpunjab.gov.in, pwd.cg.gov.in,
jshaj.in, wbhdcl.in, pwd.maharashtra.gov.in, roadsbuildings.telangana.gov.in, manipurpwd.gov.in, pwd.nagaland.gov.in,
jkpwdrb.nic.in, apwd.andaman.gov.in. Timeout: sikkimrmdd.gov.in. 403: kstp.kerala.gov.in. robots: TNRDC, Mahatenders.
Script-only (not worked around): TN Highways, Rajasthan PWD, PWD Delhi's report table. Empty: KIIFB project status.

Retried 2026-12-02 with the project client: still refused or down:
aprdc, uppwd, pwd.py, MPRDC, wbpwd (robots), gsidc.goa, msrdc.in, pwdpunjab, jkpwdrb, apwd.andaman, sikkimrmdd,
kstp.kerala (403), and every DNS failure above except pwd.maharashtra. `state.bihar.gov.in/rcd` (the department's other
address) fails the certificate check too. Answering now, no project table found: pwd.maharashtra.gov.in (its "reports"
list holds one habitat study; the rest is circulars and government resolutions), pwdrb.jk.gov.in (service notices),
kpwd.karnataka.gov.in (newest MIS, roads and bridges reports are 2021, newest annual report 2019-20: nothing on the
2026-27 CRIF works), bsrdcl.bihar.gov.in (now a script-only shell, and its "ALL PROJECTS.pdf" is a 404),
tnhighways.tn.gov.in (script-loaded), kiifb.org/prjStatus.jsp (a form; the table is empty as before).

## What the RBDCK percentage means (2026-12-02)

The listing's "Physical Progress" column also carries a number for projects whose "Current Status" is DPR, Land
Acquisition or Tendering (DPR 74%, Land Acquisition 100%). That is not work on the ground: read as construction
progress it had put 35 state works and 4 city flyovers at "under construction" and one at "completed". It is kept only
for projects listed as Under Construction or Completed. Lengths are printed as "704 m", "370.18m", "1.037 km" or a bare
number (metres on the bridge lists); "NOT FINALISED", two lengths on one line and a road's bare "2.8" stay empty.

## ADB completion reports (2026-12-02)

Read as `config/sh_lender_documents.toml` (every quote checked word for word by the crawler; only the quotes are stored):
Bihar State Highways (41127, Aug 2018), Bihar State Highways II (41629 / 44425, Nov 2022) and MP State Roads III (43063,
Jun 2019). They give lengths, and where one contract is one road the rupee contract amount, the company and the
completion date. Bihar II's report says SH-78, SH-87 and SH-88 were not finished in November 2022; the closed loan had
them at "completed". No later official word on them was found, and its expected dates (June / December 2023) are not
used as a schedule, so the rows are not counted as late.

With a published length the map rule can decide: 11 of these roads' OSM lines fit it and are now exact, and 4 (SH-74,
SH-83, SH-86, MP SH-52) lose their approximate line because OSM has tagged only part of the road.

Not taken from them: roads where one figure covers two highways or the report numbers a road differently from page to
page (MP III SH-13, 15, 35, 38, 44, 48), contract amounts of roads built under several contracts, US$ costs, and the
Chhattisgarh report (44427), which names roads and not highway numbers. Fetched but not entered yet: the completion reports
of MP II, MP District Roads and Connectivity, Jharkhand, UP, Rajasthan T1 and Uttarakhand, and the procurement plans of
Bihar III and Tamil Nadu, whose awarded-contract tables parse cleanly (contractor, signing date, US$ amount).

## Where the remaining gaps were looked for (2026-12-02)

- Schedules and % progress of the tender-derived rows (330): the portals' award and result pages are behind a captcha;
  a tender notice prints neither a target date nor progress. Not available without another source.
- JHRCD schedules: major_road.php and major_bridges.php print length, approval, % and contractor, no dates; the annual
  report list ends at 2020-21. HSRDC: the newest list is still the 21-05-2025 PDF. KSHIP-III: corridors, no schedule.
- RBDCK target dates: the project pages print a date only for completed works.
- Chainages whose decimal points the portal dropped ("Km 0 00 to 10 40", "Km 6872 to Km7570") are not decoded: no length.

## Needs a decision

- uppwd.gov.in, pwd.py.gov.in, state.bihar.gov.in (and dda.gov.in, city roads) send a certificate without its issuer.
  With the CA's own intermediate added, as NHIDCL's reader does, their home pages answer (checked once on 2026-12-02;
  nothing from them is stored or used); uppwd.gov.in also sends a malformed header the project client rejects. They are
  on the blocked list and stay unread until someone decides to add the intermediates.
- MoRTH CRIF works on state highways (119 Karnataka tenders on eprocure): link only (done), or also create a
  "CRIF works" row per tender cluster (rows from tenders, not from an agency list).
- Mizoram's monthly XLSX and Tripura's ongoing roads: most works are small; build with the ₹25 cr / SH rule?
- Lender amounts are US$ and are shown as US$; converting to ₹ needs an exchange-rate source and date rule.
