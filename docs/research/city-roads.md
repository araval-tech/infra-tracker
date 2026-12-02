# Major city road projects: source survey (2026-11-25)

Scope (layer `city_road`, `tracker cr`): flyovers, elevated corridors, ring / peripheral roads, coastal roads, sea
links, big bridges, grade separators, underpasses, ROBs in cities, signal-free corridors and big road-widening packages,
built by municipal corporations, development authorities, state PWDs' city works and Smart City SPVs. Structures and
corridors count at any cost; any other work only from ₹25 crore (`major_min_cost_cr` in config/city_roads.toml), so
routine repairs, potholes, footpaths and resurfacing stay out.

Method: as in `state-highways.md` (project client, robots.txt, >= 2 s per host, no captcha / login, no work-around of
script-only portals or undocumented XHR endpoints, never a land-acquisition page or column, no personal data, raw
pages never stored). About 85 URLs were probed for the 15 biggest metros and Kerala's towns.

## Ranking (value × reliability × effort)

| rank | source | city | access | fields | built |
|---|---|---|---|---|---|
| 1 | **RBDCK** `https://web.rbdck.com/index.php/projectslisting?category={1-4}&stage={ongoing,completed}` + `project-description?project_id=N` | Kerala towns (Kochi, Thiruvananthapuram, Kozhikode, Kannur, Thrissur, …) | 200; robots `Allow: /` | listing: name, status, % done; detail: administrative / technical / revised administrative sanction (order, date, ₹ cr), district, LAC, completion date, funding, category (1 ROB, 2 river bridge, 3 flyover, 4 roads, 5 buildings: never read), length, lanes | yes: flyovers → city_road, ROBs / bridges / roads → state_highway |
| 2 | **HMDA** `https://www.hmda.gov.in/flyovers/`, `/bridges/` | Hyderabad | 200 | name, connectivity, length, width, project cost, expenditure incurred, completed & inaugurated | yes (13, all completed 1998–2013) |
| 3 | **SMC Bridge Cell** `https://www.suratmunicipal.gov.in/Departments/BridgeCellWIP` (+ one PDF per bridge, `<n>T.pdf` drawings skipped) | Surat | 200 | location, lanes, "Year of Construction : Started August-2022", "Cost : Rs. 62,84,10,000", part-opening note | yes (13 in progress) |
| 4 | **PMRDA** `https://www.pmrda.gov.in/en/bridges/`, `/en/double-decker-flyover-pune-university/` | Pune | 200 (2 MB pages) | administrative approval (total; its land-acquisition component is never kept), length, status prose | yes (2) |
| 5 | PIB (title must name the project, sx rule) | Mumbai, Bengaluru, Delhi, Kolkata (agency sites blocked) | allowed | events and cost wording | not yet |
| — | GCC budget PDFs `/gcc/Budget_2026-2027/…DEPARTMENT EXPENDITURE.pdf` | Chennai | 200 | possible work list | no (table not checked) |
| — | LDA flyover news posts | Lucknow | 200 | names / lengths in news posts | no (event log material) |

Sample facts: Chirayinkeezhu ROB — administrative sanction ₹10 cr (27.09.2016) → revised ₹26.21 cr (25.06.2017),
completed 22.02.2026 (RBDCK project 55); Hitech City Junction flyover — project cost ₹37.85 cr, expenditure ₹23.67 cr,
inaugurated 02-10-2010 (HMDA); Ratnamala–Gajera flyovers, Surat — ₹62.84 cr, started Aug-2022, one side open
22-01-2026 (SMC Bridge Cell PDF 31); Pune University double-decker flyover — "estimated project cost is Rs. 277 Cr"
(PMRDA).

## Per city

| city | agencies | status |
|---|---|---|
| Mumbai | BMC / MCGM, MMRDA, MSRDC | BMC portal is a 1.9 KB SAP JavaScript shell (not worked around); coastalroad.mcgm.gov.in DNS fails; MMRDA eMudhra chain not trusted; MSRDC wrong-domain certificate → PIB only |
| Delhi | PWD Delhi, DDA, MCD | PWD Delhi's Project Work Report table is filled by script from an undocumented endpoint (not used); DDA TLS fails; MCD lists notified roads only |
| Bengaluru | GBA / BBMP, BDA, BMRDA, KRDCL | site.bbmp / www.bbmp time out, bbmp.gov.in and GBA fail TLS, BDA times out, KRDCL and B-SMILE DNS fail; BMRDA has budget / annual reports in Kannada only |
| Hyderabad | HMDA, GHMC | **HMDA tables** (built); GHMC has no public SRDP page (SRDP.aspx 404) and its works monitoring needs a login |
| Chennai | GCC, CMDA, TN Highways | GCC budget PDFs (not parsed); CMDA almost empty; TN Highways script-loaded |
| Kolkata | KMC, KMDA, HIDCO | KMC TLS handshake fails / http times out; KMDA DNS fails, kmda.wb.gov.in TLS; HIDCO tourism / buildings only |
| Pune | PMRDA, PMC | **PMRDA pages** (built); PMC JavaScript-only |
| Ahmedabad | AMC, AUDA | AMC TLS (unsafe legacy renegotiation); AUDA names works only (S.P. Ring Road FOB / underpass) |
| Surat | SMC | **Bridge Cell** (built); road-development table stale (to 31-03-2021) |
| Jaipur | JDA | TLS fails; JDA tenders are in our table (Rajasthan eProc) |
| Lucknow | LDA, LMC | names only; flyover news posts |
| Nagpur | NMC, NIT | NMC "project status" = tender volumes; NIT JavaScript-only |
| Indore | IMC, IDA | IMC JavaScript-only; IDA grid renders no data |
| Visakhapatnam | GVMC | engineering menu is JavaScript navigation |
| Kerala towns | RBDCK | **built** |

Smart Cities Mission: smartcities.gov.in and www timed out (4 tries); the MoHUA page is script-only; data.gov.in's
robots.txt is `Disallow: /` for everything and api.data.gov.in needs a registered key (needs a user decision); Smart
City SPV sites (Surat thin, Pune 1.8 KB JS shell, Lucknow timed out). World Bank / ADB urban projects with road
components: none found among the Indian projects in the lenders' records (urban transport projects are metro / bus).

Retried 2026-12-02 with the project client: DDA, MMRDA, AMC, KMDA, KMC, BDA, bbmp.gov.in and
jda.urban.rajasthan.gov.in fail TLS; site.bbmp and smartcities.gov.in time out; B-SMILE does not resolve. jda.rajasthan.gov.in answers now, but its "Physical &
Financial Progress" page has no table. The Surat PDFs print location, lanes, start and cost, no length and no target
date; PMRDA prints no status; HMDA's bridges and flyovers are a list of completed works with no target dates.

## Tenders in our table

`config/portals.toml`'s `local_body` rule excludes municipal organisations, so municipal tenders are not kept. Of
25,530 tenders, 254 titles name a city structure specifically (ring road 71, ROB 60, flyover 47, underpass 38,
elevated 19, grade separator 7, RUB 7, road over bridge 5), mostly NHAI (71), MoRTH (24) and UP PWD (21); urban bodies:
New Okhla IDA 9, JDA 6, Gorakhpur DA 4. Cities named in titles: Delhi 18, Lucknow 17, Noida 14, Varanasi 13, Kanpur 9,
Jaipur 9, Meerut 8, Indore 6, Ahmedabad 3, Chennai 1. The big metros' tenders are on portals we do not crawl
(Mahatenders robots, KPPP, the Telangana portal, nProcure). None of the city rows built today is in a city whose
tenders we hold, so city tender links are 0.

## OpenStreetMap

Flyovers are `highway=*` ways with `bridge=yes` and `layer>=1`; the structure's own name is often in `bridge:name`
while `name` is the road's, and many Indian flyovers carry `name="X Flyover"` directly; sea links carry `name` on
`bridge=yes` motorway / trunk ways; ROBs are often unnamed. One Overpass query per city (`name` / `bridge:name` /
`man_made=bridge` names matching the works' distinctive words, in a box around the city's GeoNames point), cached 30
days; a line is drawn only when the OSM name carries the place word and a structure word of the same kind.

## Needs a decision

- data.gov.in Smart Cities datasets (robots disallow all; the API needs a registered key).
- PWD Delhi's script-loaded project table (undocumented endpoint): use it or not.
- Retry smartcities.gov.in and the Bengaluru / Kolkata sites from another egress.
- Keeping municipal tenders would mean changing `local_body` in config/portals.toml (the tender agent's file).
