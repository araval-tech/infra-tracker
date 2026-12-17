# Tender sources and tender details (survey 2026-12-17)

Why: the 30 NIC GePNIC portals (CPPP and the states') have put every tender list behind a captcha since 24-Nov-2026;
their copies in our store are frozen at the last read of 28-Nov-2026. Since then live tenders come only from the
agencies' own lists (`config/state_tender_pages.toml`, `config/metro_tender_pages.toml`). The owner asked (17-Dec-2026)
for "tender details, new portals". This survey looks for more official lists of road, bridge, metro, RRTS and rail
works that any visitor can read with no captcha or login, and for the details the lists we read publish openly and we
did not keep (estimate, EMD, due and opening dates, corrigenda, documents, award results). On the same day the owner
decided to use FreeTender's open data as well ("use its data"): see "FreeTender's open data" below.

The earlier surveys were read first and not redone: `new-sources-2026-11.md`, `new-sources-2026-12.md`,
`metro-corp-tenders.md`, `award-sources.md`, `state-highways.md`, `city-roads.md`, `west-south.md`,
`north-central.md`, `east-ne-national.md`, `state-expressways.md`, and the verdicts in the two config files. Sources
judged blocked or unreachable weeks ago were asked once more where something might have changed (Gujarat nProcure,
MSRDC, BRO, MMRDA, KMRL, MPMRCL, KRCL, NMRC, DFCCIL, Patna, UPEIDA, TNRDC).

**Method.** The project's own client (`http.PoliteClient`: UA `infra-tracker/0.1`, no Referer or other borrowed
header, robots.txt first per origin and obeyed, at least 2.5 s between requests to one host, retries with backoff), one
to three requests per candidate, no login, no captcha, no session, no form post-back. Certificate verification was never
switched off: where a server omits an intermediate, the one its certificate names (AIA, from the CA's own URL) was
added for the probe, the chain still ending at a certifi root (the repo's `config/tls/` pattern). No land-acquisition,
plot, khasra or land-record page or PDF was requested (skipped by address and title; MMRDA's only valid notice, a lease
of commercial plots, was not opened). Samples were kept in a local working folder, not in the repo or the DB.

## Ranked table (value × reliability × effort)

Value = ₹ volume of transport works not already held fresh; reliability and value H / M / L; effort S / M / L.
"Built" = read daily from this change on. Yield = live transport tenders on 17-Dec-2026, measured on a copy of the
database (below).

| # | Source | URL | Access (17-Dec-2026) | Format / fields | Yield | V | R | E | Verdict |
|---|---|---|---|---|---:|---|---|---|---|
| 1 | **FreeTender open data** (aggregator; the owner's decision) | `freetender.net/svc/open-data/` → `/media/open-data/freetender-tenders-YYYY-MM.csv.gz` | works; robots allows (`Disallow: /*?` and login paths only); CC BY 4.0 | monthly gzipped CSV (17 columns: id, url, title, buyer, region, notice type, published, closing, value, source portal ...); India: 95,004 rows in Dec (51,093 GeM), 91,207 in Nov | 5,526 | H | M | M | **built** (`freetender`) |
| 2 | **CMRL** notices inviting tenders | `chennaimetrorail.org/nit-project/`, `/nit-o-and-m/` → 31 category pages | works; robots allows all; contact form's captcha never used | WordPress cards: reference + work, published and last-submission date-time, NIT / corrigendum / pre-bid links; NITs state approximate value (with GST basis), EMD, duration | 4 | M | H | M | **built** (`cmrl_web`) |
| 3 | **HRIDC** active tenders (Haryana Orbital Rail Corridor) | `hridc.co.in/active-tender.php` | works; robots allows | one table: tender no. + Haryana e-tender id, work, start / end date, corrigenda, documents; the press notice gives total cost, EMD, period | 2 (₹151 cr + C-6B) | M | H | S | **built** (`hridc_web`) |
| 4 | **BRPNNL** tenders (Bihar's bridge corporation) | `brpnnl.bihar.gov.in/Tenders.aspx` | works (first page); page 2 and "[See Corrigendum!]" are post-backs, never sent | grid: tender no., description (English or Hindi), expiry date, notice PDF | 10 | L–M | M | S | **built** (`brpnnl_web`, first page, never delisted) |
| 5 | NHSRCL "Awarded Tenders" tab | `www.nhsrcl.in/active-tender` (same GET as the active list) | works | firm name, awarded amount (five newest without a post-back) | 5 awards (3 with an amount) | L | H | S | **built** (award evidence) |
| 6 | MMRCL tender API | `portal.mmrcl.com/en/api/v2/search-tenders-list/` | answers without credentials; robots.txt is Cloudflare's content-signals preamble with no rule and no signal; the website's disclaimer forbids storing and disseminating its contents (below) | 1,014 rows, 10 a page; closing / sale / opening dates mostly empty; documents on an S3 bucket "mmrcl-development" | – | M–H | L–M | M | **blocked** (terms) |
| 6a | **MSRDC** tenders (Maharashtra; Samruddhi, Eastern expressways, Pune Ring Road) | `msrdc.in/site/common/TenderView.aspx` | works with its hosting platform's certificate name pinned (below); robots.txt (UTF-16) has no rule; page 2 is a post-back, never sent | ASP.NET grid: tender no., department, name, publication and last-submission dates, notice PDF; NITs give EMD and period (cost when one work) | 8 (10 listed) | M–H | M | S | **built** (`msrdc_web`, first page, never delisted) |
| 6b | **MP Metro** awarded tenders (Bhopal, Indore) | `mpmetrorail.com/awarded-tenders` | works with legacy renegotiation (below); robots.txt disallows `/uploads/`, `/api/`, `/manage/` | plain table: tender no., work, mode, NIT date, bid system, date of the letter of award, contractor (no amount); the letters are PDFs under `/uploads/`: never fetched or linked | 51 awards (49 dated) | L–M | H | S | **built** (award facts, `mpmrcl`) |
| 7 | KMRL live tenders | `kochimetro.org/tenders/tender_data.php?action=view_tenders&tender_status=New` | works; robots allows `/tenders/` | table per row with EMD, fees, deadline, opening, documents | 12 (store purchases, an EOI of 2017) | L | H | M | usable, not built |
| 8 | K-Rail (KRDCL) active tenders | `keralarail.com/active-tenders/` | works with the pinned intermediates | 100 notices, newest closing 29-Sep-2026 | 0 | L | M | S | usable later |
| 9 | BRO tenders by project | `bro.gov.in/tenders/18..40` | reachable again (certificate valid; robots.txt answers 403 = none) | NIT / enquiry numbers with PDFs, in Hindi; no work, no date on the page | ? | M | L | L | not built (PDFs only) |
| 10 | HP PWD NITs | `hppwd.hp.gov.in/tenders` | works | one NIT PDF per division and date | ? | M | L | L | not built (works inside PDFs) |
| 11 | Meghalaya PWD (roads & bridges) | `megpwd.gov.in` home tab | works | ~20 road NITs by work, no date at all | ? | L | L | M | not built (no date) |
| 12 | HMRL tenders | `hmrl.co.in/tenders/` | works | Elementor list, 3 pages | 1 (O&M IE RFP) | L | H | M | not built |

### Blocked / unreachable / needs a decision

| Source | Status | Why |
|---|---|---|
| Gujarat nProcure | **blocked** | `www.nprocure.com`: no route to host (again). `tender.nprocure.com` answers once the Sectigo OV R36 intermediate its certificate names is added: its public home counts tenders in progress per client (Roads and Buildings 538, GMRC 9, GSRDC 0, G-RIDE 0), but the list is an Angular view whose calls carry a Spring CSRF token tied to the session cookie, and its search has a captcha. Not used |
| IREPS (zonal railways, RVNL) | **robots** | `www.ireps.gov.in/robots.txt` disallows our agent |
| Rajasthan SPPP | **robots** | disallows our agent |
| DFCCIL, NHLML, WB PWD, Patna Metro (pmrcl.in), KMRC's e-tender site (kmrcl.ewizard.in) | **robots** | disallow our agent |
| KRCL | readable (TLS fixed), **no list** | with legacy renegotiation (below): "Tenders and bills" points to IREPS (robots); its monthly "contracts awarded" PDFs per department hold small non-transport works (AMC, petty works, a club renovation) and name every bidder in jumbled columns: not built |
| MPRDC | readable (TLS fixed), **token POST** | with legacy renegotiation: `/tender` is an empty table filled by a POST carrying a CSRF token (not sent); its tenders are on MP Tenders, held from there (GePNIC copy and FreeTender) |
| MP Metro live list | readable (TLS fixed), **token POST** | `/tender` is filled the same way (not sent); its live tenders are on CPPP, held from there. Its awards are built (row 6b) |
| MMRCL | **blocked (terms)** | the disclaimer (`mmrcl.com/en/passenger/pages/disclaimer`): "The access to this website does not license the user to reproduce or transmit or store anywhere or disseminate the contents" |
| APRDC | **TLS** | certificate expired (15-Nov-2026): stays blocked |
| NMRC (Noida), UP PWD | **unreachable** | malformed HTTP header (refused by the client) |
| UPMRC, TN Highways | JavaScript-only | 3.2 KB shell; content by script |
| DMRC | not asked again | its tender API refused us (403) on 2-Dec-2026: a refusal is not retried |
| MMRDA | not transport | answers with the pinned eMudhra intermediates; its notice view holds one valid row (a lease of plots, never opened); works go to Mahatenders (robots) |
| CG eProc | login | the home page redirects to the sign-in action |
| BMRCL | no list | english.bmrc.co.in/tenders and bmrc.co.in answer 404 (BMRCL is read from KPPP) |
| IRCON, UPEIDA, UK PWD, Maharashtra PWD | links out | to CPPP / GeM, UP eTender, uktenders, Mahatenders (captcha or robots) |
| RailTel | not transport | GeM bids for services and IT supply |
| TNRDC, HSIIDC, Haryana PWD, Delhi PWD, Assam PWD (Roads), Odisha Works | empty | no list in the page, "No content available", "Records not found" (fed by GePNIC), "Content Not Available" |
| Kerala PWD | not transport | a few supply notices; works on Kerala eTenders |
| RLDA | unreachable | /tenders answers an error page |
| MRVC, MSIDC | unreachable | timed out |
| MahaRail, GSRDC, KRFB, UP Bridge Corporation, Telangana R&B, AP R&B, Bihar RCD, Jharkhand RCD, Punjab PWD, J&K PWD | unreachable | DNS does not resolve |

Every verdict is also a `[[site]]` / `[[corp_tender_page]]` note (`enabled = false`, `status`, `note`) in the two
config files.

## TLS exceptions per host (follow-up, 17-Dec-2026)

Three servers that this survey first marked "TLS" had valid certificates: they only lack RFC 5746 secure
renegotiation, which OpenSSL 3 refuses by default. MSRDC's site serves the certificate of the platform that hosts it.
`config/tls/hosts.toml` now lists each such host with its reason and the day it was checked by hand
(`openssl s_client`), and `http.PoliteClient` mounts a transport for those hosts alone:

- **legacy_renegotiation** (konkanrailway.com, mpmetrorail.com and www., mprdc.gov.in and www.): `OP_LEGACY_SERVER_CONNECT`
  is set, nothing else: `CERT_REQUIRED`, `check_hostname`, certifi's roots plus the pinned intermediates, partial chains
  refused.
- **cert_name** (msrdc.in → `mahaonline.gov.in`): msrdc.in is hosted on Maharashtra's MahaOnline platform and serves
  its GlobalSign certificate (GlobalSign GCC R46 DV TLS CA 2025, valid 19-Sep-2026 to 06-Apr-2027, names
  `*.mahaonline.gov.in` and `mahaonline.gov.in`). The chain is verified as always; OpenSSL's host check is replaced by
  an exact subjectAltName check, run right after each handshake, that requires `mahaonline.gov.in`. Any other
  certificate fails; SNI and Host stay `msrdc.in`. www.msrdc.in answers 404; msrdc.org (in its robots.txt's Sitemap
  line) is not MSRDC and is ignored.
- Every other host keeps httpx's defaults, and APRDC (expired) stays blocked. Tests (`tests/test_http_tls.py`) run a
  real handshake against a local server: the configured name passes, a wrong name fails, the right name under an
  untrusted root fails, and a non-listed host gets no special context.
- robots.txt is now decoded by its byte-order mark (msrdc.in's is UTF-16; read as UTF-8 it would have meant "no rule").

## What was built

**New lists** (`sources/state_tender_pages.py`, `config/state_tender_pages.toml`; `tracker tenders sites`, daily):

- `cmrl_web`, reader `cmrl_nit`: CMRL's two NIT index pages and the first page of each of their 31 categories (newest
  first, so every open notice is there; `complete = false`: a card leaving a first page is never delisted). Identity:
  the WordPress post id (a quotation has no number). Dates are month first ("December 29, 2026 3:00 pm": the shared
  date parser learned it, and that 12 am is midnight). CPPP's frozen copies are twins (`same_as`).
- `hridc_web`: the active-tender table; the reference cell's Haryana e-tender id is split off (`split_ref`); Haryana's
  portal files HRIDC under "Haryana Board Corporation", so twins are looked for in a held tender's org chain too.
- `brpnnl_web`: the grid's first page; "[See Corrigendum!]" becomes a corrigendum by name; an `include` override as a
  bridge corporation (the Hindi bridge works are classified "bridge").

**Details, for every own-website list:**

| Detail | Where it comes from | Before | After |
|---|---|---|---|
| Documents as links on the publisher's own site (https, its host; never a portal's session link, never a land / plot / khasra document) | table rows' links, NHAI's detail call (file + size), NHIDCL's tender page, NHSRCL's `data-pdfs`, RITES's "View" links, CMRL's cards, HRIDC's and BRPNNL's rows | names only (NHAI, NHSRCL, K-RIDE corrigenda) | links in the detail file (`docs`, `docs_public`) |
| Approximate cost, EMD, period from the NIT | each open row's NIT (revised NIT first) read once per document, first 3 pages, ≤ 20 a site a run; parsers for the label style ("Approximate Value of Work (including GST) INR 152.03 Crores"), NHIDCL's EPC table ("Estimated Cost exclusive of GST (Rs. In Crore) ... 2765.71 27.66 48 months"), HRIDC's press-notice table ("Total Cost ... INR 151.02 Cr. INR 3,02,04,600/- ... 18 (Eighteen) Months"), split amounts ("INR 1, 50,00,000/-") | – | stored on the row (`tender_value_from` "NIT", a `tender_estimate` cost citing the NIT) |
| Bid security, period, opening | RVNL's notice summary ("Bid Security: ₹ 1,52,980", "Period of completion: 06 months", "Date of opening of bids : 15:30 hrs on 22/12/2026"), NHAI's "EMD Value", RITES's `emd` | – | stored |
| Extensions | a bid due date later than the portal's frozen copy of the same tender (`bid_due_extended`, extractor `twin`), and NHIDCL's printed revised date (extractor `page`) | crawl diffs only | + 10 twin events on own-site rows |
| Award results | NHSRCL's Awarded Tenders tab: firm and amount → `award_items` with `value_cr`; an award naming a held tender's reference → `contract_awarded` event + `awarded_bid` cost | – | 5 awards (3 with an amount); none named a tender we hold |

A stored NIT text is parsed again (no new request) when the parsing rules change (`NIT_RULES`).

## Measured on a copy of the database

The copy is the production database of 14-Dec-2026, read on 17-Dec-2026: `tracker tenders sites` (twice: the second
run applied the final NIT rules to the stored texts), `tracker tenders freetender`, `tracker tenders link`, then the
citizen export's rows on run date 17-Dec-2026. The existing own-website sources were last read on 14-Dec in the copy,
so their changes include three days of new and closed notices (KPPP 92 → 197 live is that, not this change).

| Live transport tenders | 14-Dec copy | after the own lists | after FreeTender | after the TLS fixes |
|---|---:|---:|---:|---:|
| in all | 843 | 971 | 6,487 | **6,495** |
| listed (live + closed in the last 60 days) | 21,994 | 22,129 | 28,466 | 28,474 |
| from the agencies' own lists | 136 | 267 | 267 | 275 |
| new lists: CMRL / HRIDC / BRPNNL / MSRDC | 0 / 0 / 0 / 0 | 4 / 2 / 10 / 0 | 4 / 2 / 10 / 0 | 4 / 2 / 10 / 8 |
| via FreeTender | – | – | 5,526 | 5,526 |

After the TLS fixes (`tracker tenders sites -s msrdc_web`, `tracker metro tenders-crawl -c mpmrcl` on the same copy):
MSRDC lists 10, of which 8 count as transport (road 6, bridge 2; computer accessories and an office renovation are not
transport); Maharashtra 85 → 93 live. On MSRDC's 8: EMD 2, period 1, notice links 8, no single value (the expressways RFP
covers 17 packages; the others print none). MP Metro: 51 award facts (49 with the date of the letter of award, none with
an amount), none matched to a tender we hold (CPPP's copies use other numbers); they are metro facts, not live tenders.

By sector: road 637 → 744 → 5,714; bridge 122 → 138 → 551; metro 53 → 56 → 84; rail 24 → 26 → 80; other transport
7 → 7 → 58. By state (14-Dec copy / own lists / FreeTender): Uttar Pradesh 39 / 39 / 2,066; Madhya Pradesh 341 / 340 /
934; Tamil Nadu 10 / 13 / 447; Himachal Pradesh 9 / 9 / 320; Karnataka 161 / 266 / 310; West Bengal 25 / 25 / 303;
Odisha 14 / 14 / 273; Chhattisgarh 12 / 12 / 190; Rajasthan 43 / 43 / 173; Jharkhand 14 / 14 / 171; Assam 1 / 1 / 157;
Kerala 6 / 6 / 146; Haryana 8 / 10 / 145; Delhi 17 / 17 / 142; Jammu and Kashmir 18 / 20 / 137; Tripura 0 / 0 / 118;
Maharashtra 31 / 31 / 85; Bihar 16 / 26 / 46; Gujarat 25 / 25 / 42; state not known 12 / 13 / 80.

Details on the live transport rows (all sources / the agencies' own lists):

| | 14-Dec copy | after the own lists | after FreeTender |
|---|---:|---:|---:|
| a published value (not EMD-derived) | 682 / 85 | 787 / 192 | 5,874 / 192 |
| EMD | 682 / 4 | 689 / 14 | 679 / 14 (681 / 16 after MSRDC) |
| bid opening date | 736 / 29 | 737 / 33 | 727 / 33 |
| corrigenda listed | 141 / 12 | 151 / 23 | 151 / 23 |
| documents with a public link | 17 / 17 | 57 / 57 | 57 / 57 (65 / 65 after MSRDC) |
| period of work | 659 / 8 | 664 / 16 | 654 / 16 |

(The own-list value count rises mostly with KPPP's refreshed ECVs; from NITs: CMRL 2, HRIDC 1, NHIDCL 3, BRPNNL 1 open
tenders. The all-source EMD, opening and period counts fall slightly after FreeTender because a FreeTender copy that
closes later replaces a portal copy that had them: FreeTender's file has no EMD, opening or period column.)

## FreeTender's open data

FreeTender (freetender.net) collects notices from government and development-bank portals and publishes them as one
gzipped CSV per month under **CC BY 4.0** ("Please credit FreeTender (freetender.net) with a link"). Its developers page
asks for the files, not its search pages ("No scraping of search pages is needed"), one poll per 15 minutes at most,
cached. Its terms keep the notices the authorities' property, shown with attribution; its own content may not be
reproduced systematically without permission: we use only the CC BY files. It asks clients to identify themselves with
a contact address in the User-Agent; ours is fixed to `infra-tracker/0.1` (the project's rule), so that is not done.

**Built** (`sources/freetender.py`, `config/freetender.toml`, `tracker tenders freetender`, daily after the agencies'
lists, failing soft like the other tender steps): the list of files, then this month's and last month's file
(FreeTender rewrites past months too: on 17-Dec-2026 the November file had been rewritten that day), each fetched only
when FreeTender's list shows a new size or row count. India's rows from 21 mapped sources (20 GePNIC portals and PMGSY;
not GeM, Defence, PSUs, banks, the World Bank) are kept when they invite bids (not awards, grants, auctions) and pass
the original portal's org rules and the title classifier, exactly as a tender read from that portal would; titles and
buyers are cleaned (phones, e-mails, private names) before anything is stored. PMGSY names no state: the state of the
buyer agency (UPRRDA, CGRRDA, WBSRDA ...) is used where plain.

| 17-Dec-2026 run (files 2026-11 and 2026-12) | rows |
|---|---:|
| India's rows | 186,211 |
| dropped: other sources (GeM bids 110,701) | 121,702 |
| dropped: not a notice inviting tenders | 395 |
| dropped: org not selected (local bodies, health, education, power ...) | 43,226 |
| dropped: not transport (a PWD's buildings, a development authority's other works) | 8,336 |
| **kept: transport works** | **12,552** (Nov 5,114, Dec 7,438) |
| of which also held (`same_as`): by Tender ID / by title and closing day | 4,477: 4,470 / 7 |
| listed in the export (live + closed in the last 60 days; one copy of each twin group) | 8,202 |
| live on 17-Dec-2026 | 5,526 (5,092 with a value, 641 ≥ ₹5 crore; road 4,973, bridge 415, rail 54, metro 33, other 51) |

**Duplicates.** FreeTender's notice address ends with the portal's Tender ID ("...-2026_uprrd_150191_1"), so a row
is matched to the GePNIC copy we hold by its id (4,470); the 7 others by title and closing day. The export lists one
copy of a group: the latest closing day, the agency's own list or the portal's copy first on a tie.

**Does FreeTender carry corrigenda?** Measured on the November file against the 4,489 tenders it shares with our
portal copies of 28-Nov-2026 (our copies hold every corrigendum read until then): FreeTender's closing date is later
for 2,532 (56 %), the same day for 1,857, and earlier for 100 (2 %); of the tenders our copy shows extended, 65 still
carry their first closing date in FreeTender's file. So it follows most extensions, not all. Within one day it did not move: the
coordinator's copy of the December file (16:43 IST) and the run's (about 17:20 IST) give the same closing date for all
7,438 kept rows. Hence `carries_corrigenda = false` in the config: a FreeTender row past its closing date reads
"closing date passed {date}, per FreeTender as last read on {date}", never "bids closed", and no news story is built
from FreeTender's rows. A later date in a later file is a `bid_due_extended` event (as a portal's corrigendum read by
the crawl); a FreeTender copy closing later than our frozen portal copy is one too (2,526 such on the first run;
737 live rows show an extension).

**Times.** FreeTender labels every time "+00:00", but against our portal copies a third are the portal's own time in
India (10:30 for 10:30) and two thirds are UTC (05:30 for 11:00 in India), and a row does not say which: only the
closing **day** is kept (the printed date is India's day for both, except a UTC time from 18:30 on, which none of the
portals' usual deadlines is).

**Attribution** (the licence and our own rules): every FreeTender row, in every list, in the detail panel, on a
project's tender history and under every count built from them, says "Via FreeTender (freetender.net, CC BY 4.0), read
from <the portal>; not checked against the portal, which shows us a captcha", linked to FreeTender's notice page and the
licence. The export's portals list carries it with status "aggregator" and its last read day (contract 2.45).

**Not read from it:** awards (its Indian rows have none: December's 93 award notices are the World Bank's), EMD,
bid opening and documents (not columns of its file).

**For the owner to know.** The GePNIC portals have shown us a captcha before every tender list since 24-Nov-2026, yet
FreeTender's files carry those portals' notices published after that day (Uttar Pradesh's 9,500 in December, CPPP's
and the states'). We do not know how FreeTender reads them; we did not ask it to read anything for us, and we never
request the portals ourselves.

## Site changes (for the owner's review before merge)

Only what attribution needs, in all seven languages: a line on every FreeTender row (list, search, most-extended, a
project's tender history: "Via FreeTender (freetender.net, CC BY 4.0), read from <portal>; not checked against the
portal, which shows us a captcha"), "Closing date passed <date>, per FreeTender as last read on <date>" in place of
"Bids closed" on those rows, a "Where this tender comes from" note and three "open it" steps in the detail panel and
page, a count line ("Of these, N come via FreeTender ...") under the tender counts of the tenders page, the state
tender pages, the lists and the state pages' tender section, and the portals list's status "an aggregator's open
data". The state page's "N had deadlines pushed back" now counts the open tenders only (`extended_live`, as the
tenders page does since 2.35), beside the open count. Portal labels for the three new lists and FreeTender. Rendered
from the measured copy's export on the local dev server, desktop 1440×900 and phone 390×844:
`~/Documents/kaam-chalu-hai/screenshots/tender-sources-2026-12-17/` (1 tenders page count, 2 a state's list,
3 a row's details, 4 the detail page, 5 a closed FreeTender row, 6 a state page's tenders section, 7 the portals list).

## Spot checks (read by hand, 17-Dec-2026)

| Tender | The publisher's own page | Stored / exported |
|---|---|---|
| MSRDC T 2971 (JJ flyover expansion joints) | list: published 10/12/2026, last submission 05/01/2027; NIT: "Period of Contract 3 months", "Bid Security (EMD) Rs. 86,000/-", online submission to 05.01.2027 | published 2026-12-10; closing 2027-01-05; EMD ₹86,000; 90 days |
| MSRDC T 2950 to T 2966 (Eastern expressways, Pune Ring Road East) | NIT: one RFP for 17 EPC packages, "Cost of Work (in Rs. Millions)" per package (NG-01 ₹12,004.71 million ... PRR E6 26,246.20); bids due 23-Dec-2026 15:00 | closing 2026-12-23; no single value (a notice for several works); the "RFP Fee Rs. 10,00,000" is not taken for an EMD |
| MP Metro IN-05R (Indore underground, twin tunnels) | awarded table: NIT 11-03-2024, letter of award 13-03-2025, M/s HCC- TPL Indore Metro Joint Venture | award fact: date 2025-03-13, NIT date 2024-03-11, contractor as printed, no amount |
| CMRL TDR-80 (Kattupakkam grade separator) | card: last submission December 29, 2026 3:00 pm; NIT: "Duration of Contract 456 days", "Approximate Value of Work (including GST) INR 152.03 Crores", "EMD amount ... INR 1, 50,00,000/-" | closing 2026-12-29T15:00; value ₹1,520,300,000 (incl. GST, from the NIT); EMD ₹15,000,000; 456 days |
| HRIDC C-7 (Dhulawat – New Taoru BG line) | table: end date 12.01.2027; revised NIT: "INR 151.02 Cr.", "INR 3,02,04,600/-", "18 (Eighteen) Months" | closing 2027-01-12; value ₹1,510,200,000; EMD ₹30,204,600; 540 days |
| FreeTender 1464731 (MPRDC SH-72 Seoni – Balaghat) | FreeTender's notice page: Value INR 15,630,200,000; Closes 11 Jan 2027; Tender ID 2026_MPRDC_552830_1 | value ₹15,630,200,000; closing 2027-01-11; Tender ID 2026_MPRDC_552830_1; state Madhya Pradesh |
| FreeTender 1486189 (RSRDC Kotputli – Kishangarh expressway) | Value INR 59,513,653,549; Closes 15 Feb 2027 (05:30 UTC); Tender ID 2026_RSRDC_606871_1 | value ₹59,513,653,549; closing 2027-02-15; same Tender ID |
| FreeTender 1518097 (PMGSY, Surguja LSB) | Value INR 171,583,000; Closes 28 Dec 2026; Tender ID 2026_CRRDA_150639_1 | value ₹171,583,000; closing 2026-12-28; state Chhattisgarh (from the buyer CGRRDA) |

## Not done / decisions

- **MMRCL** (row 6): one request for the disclaimer, `mmrcl.com/en/passenger/pages/disclaimer`, returned the same
  4.4 KB JavaScript shell as every page of that site, with no text. The disclaimer's text, as a web search indexes that
  page, says: "The access to this website does not license the user to reproduce or transmit or store anywhere or
  disseminate the contents". Storing and republishing the list is exactly that: **blocked**, not built. (Read through a
  search engine's copy, because the page itself needs JavaScript. A written permission from MMRCL would reopen it.)
- MSRDC's rows follow the existing road-agency rule (`road_agency` in config/portals.toml: every tender of a road
  agency is kept, as on Mahatenders): its social-media and HR-agency notices count as road works there, as they would
  from any portal. Its project pages (Samruddhi and the others) are not read for expressway facts yet.
- **nProcure** (Gujarat R&B's 538 tenders in progress): only through a session-bound CSRF token and a captcha: not
  used. A decision only if Gujarat publishes another list.
- KMRL, K-Rail, HMRL: usable, low value today (store purchases, nothing open, one RFP).
- BRO, HP PWD, Meghalaya PWD: the works are only inside PDFs (BRO's often scanned); a PDF reader per notice is a
  bigger job.
- FreeTender's rows are linked to projects like any tender (99 live ones linked on the first run); they never make a
  news story. Its classifier outcome follows our rules: e.g. "Remodeling of Drain ... Marg" is classed road, as it
  would be from the portal.
