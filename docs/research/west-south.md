# State/UT public data sources: West and South (research 2026-11-07, read-only, light probing)

Caveat: several hosts returned HTTP 000 (timeout/refused) from this machine; this may be geo/rate filtering, not "down". Marked "unreachable". Search tools were low-yield, so many rows are "verified = no".

| state | category | name | URL | what data | access | GePNIC? | freshness | verified |
|---|---|---|---|---|---|---|---|---|
| Maharashtra | tenders | Mahatenders | https://mahatenders.gov.in/nicgep/app?page=FrontEndTendersByOrganisation&service=page | org-wise tender list (PWD, MSRDC, MMRDA, Maha-Metro etc.) | HTML, org listing loads with no captcha (257 KB) | YES | live | yes (listing); detail pages not tested |
| Maharashtra | tenders | maharashtra.etenders.in (dept platform per Hisaab index) | https://maharashtra.etenders.in | dept tenders | unreachable | no | - | no |
| Maharashtra | roads | PWD Maharashtra | https://pwd.maharashtra.gov.in | "project" posts (buildings mostly), no dashboard seen | HTML | n/a | live | yes (homepage only) |
| Maharashtra | roads | MSRDC | https://msrdc.org | corridor pages (Samruddhi etc.); no progress API seen | HTML | n/a | live | yes (reachable only) |
| Maharashtra | roads/metro | MMRDA | https://mmrda.maharashtra.gov.in | metro lines / MTHL | unreachable | n/a | - | no |
| Maharashtra | metro | MMRCL (Mumbai Line 3) | https://mmrcl.com | project/status pages | HTML | n/a | live | yes (reachable only) |
| Maharashtra | metro | Maha-Metro (Pune, Nagpur) | https://www.mahametro.org ; tenders: https://punemetrorail.org/tenders , https://www.metrorailnagpur.com/nagpur-metro-tenders | tender lists; progress not located | HTML | n/a | live | yes (links seen) |
| Gujarat | tenders | nProcure (custom, ASPX) | https://www.nprocure.com ; R&B: https://rnb.nprocure.com | tenders, results; registration for docs | unreachable from here | NO | - | no (search only) |
| Gujarat | roads | R&B Dept "Important Projects" | https://rnb.gujarat.gov.in/ImportantProject/DistrictViewList/... | district-wise "glimpses of works", no cost/dates seen | HTML | n/a | live | yes (thin) |
| Gujarat | monitoring | CM Dashboard | https://cmdashboard.gujarat.gov.in | CM dashboard | 403 to curl; internal/login | n/a | - | yes (403) |
| Gujarat | metro | GMRC (Ahmedabad/Surat) | https://www.gujaratmetrorail.com (tenders/, awarded-tenders/, project-overview2/) | tender + awarded lists, overview; % progress not confirmed | HTML | n/a | live | yes (links seen) |
| Goa | tenders | Goa eProcurement (GePNIC) | https://eprocure.goa.gov.in/nicgep/app?page=FrontEndTendersByOrganisation&service=page | org-wise tenders (PWD etc.) | HTML, no captcha on listing | YES | live | yes (Hisaab index lists etender.goa.gov.in which is unreachable; eprocure.goa.gov.in is the working GePNIC host) |
| Goa | roads | PWD Goa | https://pwd.goa.gov.in | tiny landing (1.6 KB) | HTML | n/a | - | yes |
| DNH & DD | tenders | DNH eProcurement | https://dnhtenders.gov.in/nicgep/app | org-wise tenders | HTML, org page loads | YES | live | yes (page loads; captcha not examined in depth) |
| DNH & DD | tenders | Daman & Diu eProcurement | https://ddtenders.gov.in/nicgep/app (per Hisaab); dddtenders.gov.in unreachable | | unreachable from here | YES (per index) | - | no |
| Karnataka | tenders | KPPP | https://kppp.karnataka.gov.in ; old https://eproc.karnataka.gov.in | custom Java app (/tender, /bid routes), SPA | HTML/JS; search-style, may need captcha/session | NO | live | yes (home only) |
| Karnataka | roads | KSHIP (World Bank packages) | https://kship.in/en/project_present_works.aspx | package no., length, scope table | HTML table | n/a | KSHIP-II ended 2019 | yes |
| Karnataka | roads | KRDCL / PWD | krdcl.karnataka.gov.in | none found | unreachable | n/a | - | no |
| Karnataka | metro | BMRCL | https://english.bmrc.co.in/dpr-project-progress/ | phase progress page; % not confirmed | HTML | n/a | live | yes (link exists, no % extracted). News: Blue Line 52.5% as of 30-Jun-2025 (secondary) |
| Kerala | roads/monitoring | KIIFB Project Status | https://www.kiifb.org/prjStatus.jsp | ~1,400 rows: Department, Project Name, SPV, Approved Amount, Payment Released, Status (e.g. "Project Approved"); drill-down prjInfo.jsp?shw&prj=ID, filter by district/constituency | HTML table in page source, no captcha, no login | n/a | site dated up to Sep 2026 (Annual Report 2025-26) | YES (sampled 4 rows) |
| Kerala | monitoring | KIIFB PMAS / Bill-Track | https://projectupdates.kiifb.org ; https://status.kiifb.org | progress updates, bill status | login (PMAS); status.kiifb.org 13 KB page not inspected | n/a | - | yes (login page seen) |
| Kerala | tenders | Kerala eTenders | https://etenders.kerala.gov.in/nicgep/app?page=FrontEndTendersByOrganisation&service=page | org-wise (PWD, KIIFB SPVs, RBDCK, KMRL) | HTML, no captcha on listing | YES | live | yes |
| Kerala | roads | PWD Kerala | https://www.pwd.kerala.gov.in/IMF_website/index/ (wings list; link to thottariyaampwd.kerala.gov.in/pms/home/project/projects?projectStatusId=2) | PMS project list with status filter (not confirmed) | PMS host unreachable from here | n/a | - | partly |
| Kerala | roads | RBDCK | https://web.rbdck.com | project pages | HTML | n/a | live | yes (reachable only) |
| Kerala | metro | KMRL | kochimetro.org | none | unreachable | n/a | - | no |
| Tamil Nadu | tenders | TN Tenders | https://tntenders.gov.in/nicgep/app?page=FrontEndTendersByOrganisation&service=page | org-wise (Highways, TNRDC, CMRL, TNRIDC) | HTML, no captcha on listing | YES | live | yes |
| Tamil Nadu | roads | TN Highways | https://tnhighways.tn.gov.in | dept site (159 KB); project list not checked | HTML | n/a | live | yes (reachable) |
| Tamil Nadu | roads | TNRDC | tnrdc.com | | 503 | n/a | - | yes (503) |
| Tamil Nadu | metro | CMRL | https://chennaimetrorail.org/project-status-2/ ; /phase-2/ ; /awarded-tenders/ | project status page; tender page links to CPPP org listing | HTML | n/a | live | yes (pages exist; % not extracted). News: Phase II 54.62% (Aug 2026, Parliament reply, secondary) |
| Puducherry | tenders | Puducherry eProcurement | https://pudutenders.gov.in/nicgep/app | org-wise | HTML | YES | live | yes |
| Puducherry | monitoring | PWD works dashboard (news 2023) | not located | | | n/a | | no |
| Andhra Pradesh | tenders | APeProcurement | https://tender.apeprocurement.gov.in ; Hisaab: eprocurement.gov.in | custom login-first app | login/session | NO | - | yes (login redirect) |
| Andhra Pradesh | roads | APRDC | https://aprdc.ap.gov.in/UI/Home.aspx | corp site (39 KB) | HTML | n/a | live | yes (reachable) |
| Andhra Pradesh | monitoring | CORE Dashboard (RTGS) | core.ap.gov.in | KPIs | unreachable; public view uncertain | n/a | - | no |
| Andhra Pradesh | GIS | APSAC | apsac.ap.gov.in | web GIS apps | unreachable | n/a | - | no |
| Telangana | tenders | Telangana eProcurement | https://tender.telangana.gov.in | custom, login.html POST on load | login/session | NO | - | yes |
| Telangana | roads | R&B (roadcutting portal gives inventory) | https://tg-roadcutting.cgg.gov.in/getInfo | road inventory ~24,245 km | HTML | n/a | | no (search only) |
| Telangana | GIS | TGRAC | https://tgrac.telangana.gov.in/trac/ | state geo portal, R&B and NHAI networks | HTML; layers not checked | n/a | live | yes (reachable) |
| Telangana | metro | HMRL | https://hmrl.co.in/phase-ii/ , /tenders/ | Phase II + tenders | HTML | n/a | live | yes |
| Lakshadweep | tenders | Lakshadweep eProcurement | https://tendersutl.gov.in/nicgep/app | org-wise | HTML | YES | live | yes |
| All | open-data | data.gov.in state catalogs | https://www.data.gov.in/catalogs?filters[state]=Kerala | catalog listing; per-state road project datasets not found | HTML | n/a | live | yes (reachable only) |

Open-data portals tried and unreachable: opendata.telangana.gov.in, data.telangana.gov.in, opendata.maharashtra.gov.in, opendata.gujarat.gov.in.

## GePNIC summary (listing "Organisation Name" present, no captcha seen on listing page)
mahatenders.gov.in, tntenders.gov.in, etenders.kerala.gov.in, eprocure.goa.gov.in, pudutenders.gov.in, tendersutl.gov.in, dnhtenders.gov.in (Daman host unreachable). Hisaab's index lists Goa as etender.goa.gov.in (unreachable); use eprocure.goa.gov.in. Hisaab's index treats Andhra/Telangana as "shared_cppp" (www.eprocurement.gov.in, unreachable); the live hosts are custom non-GePNIC.

## Verdicts
- Gujarat: Poor. nProcure is non-GePNIC and unreachable; R&B pages are photo glimpses; CM dashboard 403.
- Maharashtra: Partial. Mahatenders (GePNIC) covers PWD/MSRDC/MMRDA/Maha-Metro tenders; no project dashboard or progress API found.
- Goa: Partial. GePNIC works; PWD site is a stub.
- DNH & DD: Partial. GePNIC only, no project data.
- Karnataka: Poor. Custom KPPP, no live road monitoring found, BMRCL progress page unverified.
- Kerala: Good. KIIFB table gives project-wise amount, payments, status, no captcha; plus GePNIC and RBDCK/PWD PMS.
- Tamil Nadu: Partial. GePNIC plus CMRL status pages; no TN highways project data seen.
- Puducherry: Partial. GePNIC only.
- Andhra Pradesh: Poor. Custom login-first eProcurement; CORE and APSAC unreachable.
- Telangana: Poor. Custom eProcurement; TGRAC GIS is a lead but unchecked.
- Lakshadweep: Partial (tenders only, GePNIC, small volume).

## Best 5 to integrate first
1. KIIFB prjStatus.jsp (Kerala): only state source with project-wise cost, spend and status.
2. Mahatenders org listings (Maharashtra): largest GePNIC state; covers MSRDC, MMRDA, PWD, Maha-Metro.
3. TN Tenders + Kerala eTenders (GePNIC, near-zero scraper change; CMRL/KMRL/TN Highways tenders).
4. Metro tender and status pages: CMRL (project-status-2, awarded-tenders), BMRCL (dpr-project-progress), GMRC awarded-tenders, HMRL phase-ii; verify % fields next.
5. Remaining GePNIC: Goa (eprocure.goa.gov.in), Puducherry, Lakshadweep, DNH.
