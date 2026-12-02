# State-built expressways: source survey (2026-11-09)

Scope: expressways built by state agencies, not NHAI (NHAI's expressways are already in the NHAI Data Lake registry).
Method: the project's own client (`http.PoliteClient`: UA `infra-tracker/0.1`, no Referer, robots.txt per origin,
>= 2.5 s per host), one or two requests per URL, no captcha pages, no logins, certificate checks never disabled.
Land-acquisition, plot, khasra and land-record pages / PDFs were never requested (UPEIDA's expressway pages link
130 of them; they are skipped by URL and title before any request). Contact blocks (the web manager's name, phone
and e-mail in every UPEIDA page footer) were never stored: pages are cleaned before they reach the raw store.
Scratch copies used for this survey were deleted afterwards.

## Verdicts

| state | body | URL | publishes | robots.txt | freshness | usable |
|---|---|---|---|---|---|---|
| Uttar Pradesh | UPEIDA | https://upeida.up.gov.in/en/page/<slug> | per-expressway pages: length, project cost (with "including / excluding land"), districts, start / end points, lanes, contract mode, packages (Bundelkhand: 6 packages with chainage, length, developer, contracted cost; Ganga: 4 groups with concessionaire and quoted grant; Gorakhpur Link: 2 packages with developers), works start, deadline, foundation-stone and inauguration dates; "Progress Report" PDFs (item-wise % and overall %, report date in a legacy Hindi font); tenders, corrigenda; "Proposed Plans" list (8 proposed link / new expressways, names only) | allows all but `/en/article/proposed-plans-project-4` | progress PDFs 13-Jul-2022 (Bundelkhand), 15-Nov-2021 (Purvanchal), 07-Jan-2025 (Gorakhpur Link), 27-Apr-2026 (Ganga); proposed list 27-May-2026 | **yes** |
| Uttar Pradesh | UPEIDA "Proposed Plans" detail pages | `/post/en/proposed-plans-project-N` | 2008-era text about other roads (Greater Noida–Ballia, Bijnore–Moradabad–Fatehgarh …) under the new titles | project 4 listed in robots.txt | stale | no (names from the list only) |
| Uttar Pradesh | YEIDA (Yamuna Expressway authority) | https://www.yamunaexpresswayauthority.com/ | land / plot allotment, citizen services; nothing on the expressway as a project | no rules | — | no |
| Maharashtra | MSRDC | https://msrdc.in/ | (Samruddhi, Mumbai–Pune, Shaktipeeth, Pune Ring Road, Jalna–Nanded, Virar–Alibaug …) | — | — | **blocked: TLS** (the server presents a `*.mahaonline.gov.in` certificate; hostname mismatch; plain http times out) |
| Maharashtra | msrdc.org | https://msrdc.org/ | **not MSRDC**: a real-estate blog on that domain (Alibaug / Ayodhya plot posts) | WordPress default | — | no (never use) |
| Maharashtra | MMRDA | https://mmrda.maharashtra.gov.in/ | — | — | — | blocked: TLS (eMudhra DV chain not trusted here) |
| Maharashtra | DGIPR Mahasamvad | https://mahasamvad.in/wp-json/wp/v2/posts?search=… | state press releases (mostly Marathi), WordPress REST search | only `/wp-admin/` disallowed | daily | **yes, event log only** (Marathi titles naming Samruddhi, Shaktipeeth, Pune Ring Road, Virar–Alibaug, Missing Link) |
| Maharashtra | Mahatenders (GePNIC) | https://mahatenders.gov.in/ | tenders | `Disallow: /` | — | no (robots) |
| Haryana | HSIIDC | https://hsiidc.org.in/activities-and-services/infrastructure-mega-projects/kundli-manesar-palwal-expressway | one static paragraph: completed, 135.65 km, six-lane, "approx. INR 2500 crore" | robots.txt returns the home page (no rules) | undated | **yes** (one project) |
| Haryana | HSRDC / PR Haryana | hsrdc.haryana.gov.in; prharyana.gov.in | — | — | — | unreachable (DNS); prharyana TLS chain error |
| Rajasthan | RSRDC / PWD / RIDCOR | rsrdc.rajasthan.gov.in; https://pwd.rajasthan.gov.in/; https://ridcor.in/ | the 2025-26 budget's greenfield expressways are not published as data: PWD is an Angular shell, RIDCOR a brochure site | PWD: no rules | — | no (RSRDC DNS fails) |
| Rajasthan | DIPR | https://dipr.rajasthan.gov.in/ | 8 KB script shell | `/search/` disallowed | — | no |
| Madhya Pradesh | MPRDC | https://mprdc.gov.in/ (Progress1.pdf) | progress PDF linked from mppwd.gov.in | — | — | **blocked: TLS** (self-signed certificate, expired 16-Jan-2024) |
| Madhya Pradesh | MP PWD / MP DPR | https://mppwd.gov.in/; https://www.mpinfo.org/ | PWD: links only; mpinfo: news (robots allows) | allows | — | not built (no expressway pages found in the time-box) |
| Tamil Nadu | TNRDC | https://tnrdc.com/ | — | `Disallow: /` | — | no (robots) |
| Tamil Nadu | TN Highways (Chennai Peripheral Ring Road) | https://tnhighways.tn.gov.in/ | content loaded by script into one page (`page_con(...)` fragments) | — | — | no (not data; watched through PIB / news) |
| Tamil Nadu | TN DIPR | https://www.tndipr.gov.in/ | — | — | — | unreachable (timeout) |
| Karnataka | KRDCL | krdcl.karnataka.gov.in | — | — | — | unreachable (DNS) |
| Karnataka | KPWD / BDA (Peripheral Ring Road) | https://kpwd.karnataka.gov.in/; bdabangalore.org | KPWD: department portal, nothing on expressways; BDA timed out | — | — | no |
| Telangana | HMDA / HGCL (Outer Ring Road) | https://www.hmda.gov.in/orr/ | toll-rate PDFs only; the home page names the RRR (354 km, NHAI north part) | robots.txt 404 | 2024 toll rates | no (no length / cost / dates as text) |
| Telangana | I&PR | https://ipr.telangana.gov.in/ | press releases | — | — | not built |
| Andhra Pradesh | APRDC | https://aprdc.ap.gov.in/UI/Home.aspx | "Progress Reports" link is a script postback | — | — | no |
| Odisha | Works Dept | https://works.odisha.gov.in/ | department portal; the GIS dashboard was not found | — | — | no |
| Punjab | PWD | pwdpunjab.gov.in | — | — | — | unreachable (DNS) |
| Bihar | BSRDCL | https://bsrdcl.bihar.gov.in/ | home page, corrigenda; project pages return the home page | — | — | no (Bihar's expressways are NHAI's) |
| West Bengal | WBHDCL | wbhdcl.in | — | — | — | unreachable (DNS) |
| Gujarat | R&B / GSRDC | https://rnb.gujarat.gov.in/ (5.8 MB home page, 26 s); gsrdc.co.in | photo "glimpses"; GSRDC DNS fails | — | — | no |
| Kerala | KIIFB / PWD | https://www.kiifb.org/ | KIIFB project table (no expressways; hill / coastal highways are not access-controlled) | — | — | no expressway data |
| all | PIB | https://www.pib.gov.in (Advanced Search JSON) | PM inaugurations / foundation stones of state expressways, with length and cost wording | no rules | daily | **yes** (title must name the expressway) |
| all | OpenStreetMap | https://overpass.openstreetmap.fr/api/interpreter | named motorway / trunk / construction ways | 404 (allowed); overpass-api.de disallows `/api/` | live | **yes, routes only** (ODbL) |
| all | News | Bing News RSS, GDELT DOC | headlines | allowed (Google News disallowed) | daily | **yes, event log only** |

Summary: **usable 2 agencies** (UPEIDA, HSIIDC) + PIB + Mahasamvad (event log) + news (event log) + OSM (routes);
**blocked 6** (MSRDC and MMRDA by TLS, MPRDC by an expired self-signed certificate, TNRDC and Mahatenders by
robots.txt, Rajasthan DIPR search by robots.txt); **unreachable 7** (RSRDC, HSRDC, KRDCL, WBHDCL, Punjab PWD, GSRDC,
TN DIPR); **reachable but not data 9** (YEIDA, PWD Rajasthan, RIDCOR, TN Highways, KPWD, HMDA ORR, APRDC, Odisha
Works, BSRDCL, Gujarat R&B, KIIFB).

## What this means for coverage

- Uttar Pradesh is the only state that publishes its expressways as checkable data (UPEIDA): 5 built expressways
  (Agra–Lucknow, Purvanchal, Bundelkhand, Gorakhpur Link, Ganga) with 12 published packages / concession groups, and 8
  proposed ones by name.
- Maharashtra builds the most state expressways but its agency site cannot be read with certificate checks on; the
  Samruddhi Mahamarg comes through PIB (phase-1 inauguration 11-Dec-2022, 520 km; full inauguration 05-Jun-2025;
  "701 km … about Rs 55,000 crore"), the others only through Mahasamvad / news mentions (event log, no fields).
- Haryana's KMP: HSIIDC's page + PIB (Kundli–Manesar section inaugurated 19-Nov-2018).
- Rajasthan, MP, Tamil Nadu, Karnataka, Telangana, AP, Odisha, Punjab, Bihar, WB, Gujarat, Kerala: no state
  expressway can be sourced today; entries for the Hyderabad ORR and the Chennai Peripheral Ring Road are watched
  (PIB / news searches) and get a row only once an official source names them.
- Retry from another egress / later: msrdc.in (if the certificate is fixed), mprdc.gov.in, krdcl.karnataka.gov.in,
  tnrdc (robots), RSRDC.

## Package lists (2026-12-02)

`config/package_rosters.toml` lists the contract packages of 9 of the 19 state expressways; Bundelkhand and Gorakhpur
Link have package records of their own. Sources for the six added on this date:

| expressway | packages | source (rank) |
|---|---|---|
| Agra–Lucknow | 5 | UPEIDA's own progress report, 31-May-2017 (agency) |
| Mumbai–Pune | 11 (9 works of the first build, 2 of the Missing Link) | archived copies of MSRDC's pages (agency); no source gives one total |
| Pune Ring Road | 12 | The Metro Rail Guy (specialist); G R Infraprojects' exchange filings for W5 and E6; Acuité's two notes give 5 and 4 for the two MSRDC companies |
| Virar–Alibaug | 11 | The Metro Rail Guy (specialist); the tender was cancelled (Lokmat Times), shown beside the total |
| Kundli–Manesar–Palwal | 2 sections | PIB; no source gives a number of packages |
| Farrukhabad Link | 2 | UPEIDA's e-tender notices (agency); the total from a news report of the Cabinet decision |

No list found for eight:

- Agra–Lucknow–Purvanchal link: UPEIDA tendered it as one work (tender notice 2026_UPEID_1117415_1), no packages.
- Jhansi and Jewar links: a news report gives two packages each, but no readable official document, filing or agency
  page names them (a coaching institute's blog does: not used; another site refused the fetch with 403).
- Chitrakoot Link, Meerut–Haridwar, Vindhya, Vindhya–Purvanchal spur, Shaktipeeth: nothing.

Looked at: UPEIDA's expressway pages, tender, e-tender, what's-new and "Proposed Plans" pages and the archived e-tender
page; archived msrdc.in project and tender pages; Acuité's MSRDC notes; DGIPR Mahasamvad; The Metro Rail Guy; news in
English, Hindi and Marathi; the tenders and award documents in the store. Not readable: msrdc.in (certificate), BSE, NSE
and Afcons' filings (blocked), India Ratings (script-only), mahatenders (robots), PNC Infratech (terms forbid crawling),
environmentclearance.nic.in (certificate). Never link mahasamruddhimahamarg.com (now a gambling site): archive copies only.

Not filled from these sources: scheduled completion (none printed for a whole expressway; Mahasamvad gives June 2029
for the Pune Ring Road's eastern extension only), progress (news only, quoted in no field), routes.
