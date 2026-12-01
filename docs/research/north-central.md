# North + Central India state infra data sources (research 2026-11-07, read-only)

Method: curl (UA infra-tracker/0.1-research, >=2s apart), web search. From this machine several hosts timed out (000): marked "unreachable-from-here" (may be geo/IP filtered or just slow; retry from other egress).
GePNIC org listing test: GET `/nicgep/app?page=FrontEndTendersByOrganisation&service=page` returned org rows (DirectLink links) with the captcha only on the page's search box, same as etenders.gov.in => org-wise listing captcha-free. I did NOT click into detail pages (one or two requests per URL only), so detail/corrigendum openness is assumed same as CPPP = unverified.
Portal list cross-checked with the Hisaab project's `workers/jurisdiction_procurement_sources.py` (read only).

| state | category | name | URL | what data | access | GePNIC? | freshness | verified |
|---|---|---|---|---|---|---|---|---|
| J&K | tenders | JK Tenders | https://jktenders.gov.in/nicgep/app | tender list by org | 000/timeout from here on 2 tries; home page loaded on 1st try (200) | yes (home page has nicgep) | - | partial (home 200, org listing timeout) |
| J&K | monitoring | EPM-JK (project mgmt, PWD OMS) | https://epm.jk.gov.in | login-only; the landing page JSON method returns only user counts | login | no | - | yes |
| J&K | monitoring | PRAGATI/ JKPWDOMS (news only) | n/a | no public project dashboard found | none found | - | - | no |
| Ladakh | tenders | Ladakh eProcurement | https://tenders.ladakh.gov.in/nicgep/app | org-wise listing (9 org rows) | open listing, captcha only on search | yes | - | yes |
| Ladakh | roads | none found | - | no PWD/R&B dashboard found | - | - | - | no |
| HP | tenders | HP Tenders | https://hptenders.gov.in/nicgep/app | org listing 46 rows (incl. PWD) | open listing | yes | live | yes |
| HP | roads | HPPWD | https://hppwd.gov.in | not reachable here, no dashboard found | unreachable-from-here | - | - | no |
| Punjab | tenders | Punjab eProc (dept platforms) | http://eprocpbpwd.gov.in ; https://etender.punjabgovt.gov.in ; https://eproc.punjab.gov.in/nicgep/app | per Hisaab index PWD uses own platform. eproc.punjab.gov.in/nicgep/app also serves a GePNIC home (200) | PWD portal not tested; GePNIC home 200 | yes for eproc.punjab.gov.in (org list not tested) | - | partial |
| Punjab | GIS | Punjab Roads GIS portal | http://punjabroads.gis.gov.in (per 2018 launch news) | road classes layer (state/NH/Mandi Board/link roads) | not tested | - | 2018 | no |
| Punjab | monitoring | PWD IMS / CM Dashboard | https://pwdims.pwdpunjab.gov.in ; https://pb.cmdashboard.nic.in | scheme-wise monthly status per newsletter | pwdims timeout; cmdashboard 404 at root | - | - | tried, dead/unreachable |
| Punjab | open-data | data.gov.in "district wise link roads Punjab Mandi Board" | https://www.data.gov.in/resource/district-wise-link-roads-punjab-mandi-board-under-provincial-highways-punjab-2013-2022 | district link-road lengths | open-data CSV | - | 2013-2022 | no (search) |
| Chandigarh | tenders | Chandigarh UT eTenders | https://etenders.chd.nic.in/nicgep/app | org list (4 rows) | open listing | yes | live | yes |
| Haryana | tenders | Haryana eProcurement | https://etenders.hry.nic.in/nicgep/app | org list (2 rows only; many depts on dept platforms e.g. haryanaphed.etenders.in) | open listing | yes | live | yes |
| Haryana | roads | HSRDC | https://hsrdc.org.in | corporation site; /tenders 403 | HTML | - | - | home yes |
| Delhi | tenders | Delhi eTendering | https://govtprocurement.delhi.gov.in/nicgep/app | org list 22 rows | open listing | yes | live | yes |
| Delhi | roads | Delhi PWD | https://pwd.delhi.gov.in | tender page, project photo gallery only | HTML | - | - | home yes |
| Delhi | metro | DMRC | https://www.delhimetrorail.com | React SPA, tenders/projects pages not mapped; tenders.delhimetrorail.com timeout | HTML SPA | no (own) | - | home yes |
| Uttarakhand | tenders | UK Tenders | https://uktenders.gov.in/ | home 200 (GePNIC links present); /nicgep/app and listing timed out 40s | partial | yes | - | partial |
| Uttarakhand | roads | PWD Uttarakhand | https://pwd.uk.gov.in | only a registration Dashboard.aspx link; no public project list found | HTML | - | - | home yes |
| Uttarakhand | monitoring | Unnati / PRAGATI (CM) | n/a | officials only per news | login | - | - | no |
| UP | roads | UPEIDA | https://upeida.up.gov.in/en/page/ganga-expressway (and bundelkhand, gorakhpur-link, agra-lucknow pages) | per-expressway page with "Progress Report" PDF (e.g. downloadmedia/siteContent/202604271802004244Ganga Pdf.pdf), tenders, corrigenda, land acquisition; physical % in PDF | HTML + PDF | no | Jul 2026 (tender page), Apr 2026 (Ganga progress PDF) | yes (PDF content not parsed) |
| UP | tenders | UPEIDA e-tenders | https://upeida.up.gov.in/en/page/e-tenders | bid id, date, scope in text, PDFs, archive | HTML | refs etender.up.nic.in | 20 Jun 2026 | yes |
| UP | tenders | UP eTender | https://etender.up.nic.in | home 200; /nicgep/app timed out 40s from here (x2) | unreachable-from-here | yes (per Hisaab index) | - | partial |
| UP | metro | UPMRC | https://www.upmetrorail.com (/tender.html) | JS shell (3 KB), content loaded by script; not mapped | HTML SPA | no | - | home yes |
| UP | metro | NCRTC (RRTS) | https://www.ncrtc.in | timeout | unreachable-from-here | - | - | no |
| Rajasthan | tenders | Rajasthan eProc | https://eproc.rajasthan.gov.in/nicgep/app | org list 92 rows (PWD CE and AS etc.) | open listing | yes | live | yes |
| Rajasthan | tenders | SPPP | https://sppp.rajasthan.gov.in | state public procurement portal (notices, awards) | HTML | no | - | home yes |
| Rajasthan | roads | PWD Rajasthan sectoral portal | https://pwd.rajasthan.gov.in | Angular app (mapsjs); no public API found in static page | SPA | - | - | home yes |
| Rajasthan | monitoring | Jan Soochna | https://jansoochna.rajasthan.gov.in | citizen-facing scheme info, not mapped for roads | HTML | - | - | home yes |
| Rajasthan | metro | Jaipur Metro (JMRC) | https://www.jmrc.rajasthan.gov.in | timeout | unreachable-from-here | - | - | no |
| MP | tenders | MP Tenders | https://mptenders.gov.in/nicgep/app | home 200 (GePNIC links); /nicgep/app times out 40s x2 | unreachable-from-here | yes | - | partial |
| MP | roads | MP PWD | https://mppwd.gov.in | links to mprdc.gov.in/uploads/menu/Progress1.pdf (MPRDC progress PDF) and pwd.mponline.gov.in dashboards | HTML + PDF | no | - | home yes, PDF not opened |
| MP | metro | MP Metro | https://mpmetrorail.com | timeout | unreachable-from-here | - | - | no |
| Chhattisgarh | tenders | CG eProcurement | https://eproc.cgstate.gov.in (CHIPS e-Tendering; Hisaab lists cgeprocurement.gov.in) | custom platform, not GePNIC | HTML | no | - | home yes |
| Chhattisgarh | roads | CG PWD | https://pwd.cg.gov.in / cgroads.in | timeout | unreachable-from-here | - | - | no |
| Bihar | tenders | Bihar eProcurement | https://eproc2.bihar.gov.in/EPSV2Web/ | custom (EPSV2), not GePNIC | HTML | no | - | home yes |
| Bihar | roads | BRPNNL monthly MPR reports | https://brpnnl.bihar.gov.in (PDFs under /UploadFile/YYYY/DD-Mon-YYYY/Reports/, "Mega MPR Report"/"Non Mega MPR Report") | per-scheme physical and financial progress, funding source (NABARD RCD etc.) | PDF monthly | no | Nov 2025 report (published 10 Dec 2025) | search-found, site home yes, PDFs not opened |
| Bihar | roads | BSRDCL | https://bsrdcl.bihar.gov.in (links all-projects.aspx, project-dashboard.aspx) | those two links returned the home page content (no data) when fetched directly; may need session/postback | ASP.NET | no | - | yes (no data obtained) |
| Bihar | metro | Patna Metro | https://www.patnametrorail.com | marketing/updates site | HTML | no | - | home yes |
| Jharkhand | tenders | Jharkhand Tenders | https://jharkhandtenders.gov.in/nicgep/app | org list 57 rows | open listing | yes | live | yes |
| Jharkhand | roads | Road Construction Dept | https://rcd.jharkhand.gov.in | department site, "Ongoing" menu text; /ongoing-projects 404 | HTML | no | - | home yes, projects page not found |
| all | open-data | data.gov.in / OGD | https://data.gov.in | state catalogues (e.g. Punjab link roads) | open-data | - | - | home yes |
| all | monitoring | PMGSY OMMAS | https://ommas.nic.in , pmgsy.nic.in | timeout from here | unreachable-from-here | - | - | no |

No ArcGIS REST, GeoServer/WFS or JSON project API was found for any state in this region in the time-box (checked page source of UPEIDA, UPMRC, DMRC, PWD Delhi/UK/Rajasthan/MP, BSRDCL, RCD Jharkhand, Patna Metro, BRPNNL, EPM-JK). Nothing comparable to NHAI Data Lake.

## Per-state verdict
- Jammu & Kashmir: Poor. GePNIC tenders only (flaky from here); project systems (EPM-JK, JKPWDOMS) are login-only.
- Ladakh: Partial. GePNIC portal with 9 orgs, verified; no roads dashboard.
- Himachal Pradesh: Partial. Good GePNIC (46 orgs incl. PWD); no project dashboard found.
- Punjab: Poor. Roads GIS / CM dashboard / PWD IMS exist per news but dead or unreachable; tenders split across dept platforms.
- Chandigarh: Partial. Small GePNIC (4 orgs); no project data.
- Haryana: Poor. GePNIC lists only 2 orgs; much procurement on dept platforms; HSRDC site has no project data.
- Delhi: Partial. GePNIC 22 orgs verified; DMRC and PWD pages exist but no structured data found.
- Uttarakhand: Poor. GePNIC unreachable for listing; no public dashboard.
- Uttar Pradesh: Good (for expressways). UPEIDA publishes per-expressway progress PDFs and tender pages dated 2026; eTender GePNIC listing unreachable from here.
- Rajasthan: Partial. GePNIC verified with 92 orgs (best tender coverage); roads portal is an SPA with no found API.
- Madhya Pradesh: Partial. GePNIC existing but unreachable here; MPRDC progress PDF linked from PWD.
- Chhattisgarh: Poor. Custom (non-GePNIC) e-proc, roads sites unreachable.
- Bihar: Partial. Monthly BRPNNL progress PDFs with physical and financial progress (Nov 2025); non-GePNIC e-proc.
- Jharkhand: Partial. GePNIC 57 orgs verified; roads department has no found project list.

## Best 5 to integrate first
1. Rajasthan GePNIC (eproc.rajasthan.gov.in): 92 orgs, org listing open, reuse the CPPP scraper.
2. Jharkhand + HP + Delhi GePNIC (jharkhandtenders.gov.in, hptenders.gov.in, govtprocurement.delhi.gov.in): verified open org listings, config-only.
3. UPEIDA (upeida.up.gov.in): expressway pages with progress PDFs, tenders, corrigenda, 2026 data (cost and % in PDFs; needs PDF parsing).
4. BRPNNL monthly MPR PDFs (brpnnl.bihar.gov.in): per-scheme physical and financial progress, predictable URLs, monthly.
5. MPRDC progress PDF (mprdc.gov.in/uploads/menu/Progress1.pdf, linked from mppwd.gov.in) plus the MP GePNIC (retry from another egress).
(Also add Ladakh, Chandigarh, Haryana GePNIC with the same code; they are cheap.)
