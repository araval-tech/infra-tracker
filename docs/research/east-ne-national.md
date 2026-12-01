# East + NE + national infra data sources (research 2026-11-07, read-only)

| Scope | Category | Name | URL | Data | Access | GePNIC? | Freshness | Verified |
|---|---|---|---|---|---|---|---|---|
| National | roads | NHAI GeoServer morth_link_projects | https://datalakew.nhai.gov.in/geoserver/NHAI/ows (typeName NHAI:morth_link_projects) | 4,535 features. pid, fullname, piu, lanes, NH no, length, concessionaire + cost, DPR consultant, stage, updated_da, lat/long, project_ty, chainage | open WFS JSON, no auth | n/a | per-record updated_da; sample rows UP 2015-17 | yes (hits + 3 rows) |
| National | roads | NHAI GeoServer nhidcl_link_projects | same, NHAI:nhidcl_link_projects | 1,089 features. Same schema; piu = "BO Arunachal Pradesh" etc, nhdpphase_ SARDP-NE, stage_of_p, roadfrom/roadto, start/end lat-lon. Sample row updated_da 2018 = stale in places | open WFS JSON | n/a | mixed, some 2018 | yes |
| National | roads | NHAI GeoServer india_nh | same, NHAI:india_nh | 3,558 features, only name + description (NH geometry, no project data) | open WFS | n/a | n/a | yes |
| National / NE | roads | NHIDCL monthly status PDF (state-wise summary + project-wise table from "PMP Data Lake") | https://www.nhidcl.com/sites/default/files/2026-03/nhidcl_projects_status_as_on_28.02.2026_for_website_0.pdf (new one monthly, path /sites/default/files/YYYY-MM/) | per project: state, PMU, PMIS ID, status, NH no, sanctioned length, cost/TPC, dates of sanction/award/appointed, physical + financial %, scheduled vs likely vs actual completion, contractor | PDF (text-extractable, 634 KB) | n/a | as on 28-02-2026 | yes (downloaded, parsed header) |
| National | roads | NHIDCL site | https://nhidcl.com/ | project pages, tenders | HTML 200 | n/a | live | yes (reachable only) |
| National | rural roads | PMGSY / OMMAS | omms.nic.in, pmgsy.nic.in | work-level rows | curl 000 from here (unreachable this session); coordinator's repo already pulled 211,049 rows / 32 states on 28 Oct via workers/pmgsy_national.py; OMMAS policy allows attributed reuse | no | 28 Oct pull | not re-checked |
| National | central projects | MoSPI IPMD / PAIMANA | https://ipm.mospi.gov.in/ | projects >= Rs150 cr | curl 000 (cert/unreachable) | no | - | no |
| National | planning | PM Gati Shakti | https://pmgatishakti.gov.in/ | NMP map | 404 at root; no public project-level layer found | no | - | partial |
| National | roads | MoRTH | https://morth.nic.in/ | reports, no open project API found | HTML 200 | no | - | reachable only |
| National | catalogue | data.gov.in | https://data.gov.in/ | catalogue (road/highway status datasets not checked in detail); API needs key | HTML 200 | no | - | reachable only |
| National | metro | MoHUA metro statements | Lok Sabha/Rajya Sabha replies, mohua.gov.in | 34 projects ~1,230 km under implementation (undated reply); no machine-readable dashboard found | PDF/HTML | no | varies | no (web search only) |
| National | procurement | CPPP | https://etenders.gov.in/eprocure/app?page=FrontEndTendersByOrganisation&service=page | central orgs; state portals separate | HTML | yes | live | not re-fetched (known) |
| Assam | procurement | assamtenders.gov.in | https://assamtenders.gov.in/nicgep/app | 50 org links on org listing | HTML, listing has no captcha | yes | live | yes |
| Arunachal | procurement | arunachaltenders.gov.in | https://arunachaltenders.gov.in/nicgep/app | 6 org entries | HTML | yes | live | yes |
| Manipur | procurement | manipurtenders.gov.in | https://manipurtenders.gov.in/nicgep/app | org-listing URL redirects to UnauthorisedAccessPage; older "eTender System" skin | HTML, listing not reachable by direct URL | yes (per directory) | - | partial |
| Meghalaya | procurement | meghalayatenders.gov.in | https://meghalayatenders.gov.in/nicgep/app | 5 orgs | HTML | yes | live | yes |
| Mizoram | procurement | mizoramtenders.gov.in | https://mizoramtenders.gov.in/nicgep/app | 1 org | HTML | yes | live | yes |
| Nagaland | procurement | nagalandtenders.gov.in | https://nagalandtenders.gov.in/nicgep/app | 4 orgs | HTML | yes | live | yes |
| Sikkim | procurement | sikkimtender.gov.in | https://sikkimtender.gov.in/nicgep/app | 4 orgs | HTML | yes | live | yes |
| Tripura | procurement | tripuratenders.gov.in | https://tripuratenders.gov.in/nicgep/app | 40 orgs | HTML | yes | live | yes |
| A&N | procurement | eprocure.andamannicobar.gov.in | https://eprocure.andamannicobar.gov.in/nicgep/app | org listing renders | HTML (directory lists A&N as ePublishing only; this route is supplemental) | yes | live | yes |
| West Bengal | procurement | wbtenders.gov.in | https://wbtenders.gov.in/ | homepage 200 serves a "KPPP Portal" JS shell (140 bytes of HTML); /nicgep/app returned 503 / 000 | unclear; looks migrated to a new SPA, API not found | directory says yes; unconfirmed | - | partial |
| Odisha | procurement | tendersodisha.gov.in | https://tendersodisha.gov.in/ | same "KPPP Portal" shell; /nicgep/app 000 | unclear; likely the same migration | directory says yes; unconfirmed | - | partial |
| West Bengal | roads | PWD (Roads) SAMIKSHA + PWIMS | pwd.wb.gov.in (curl 000) | internal project monitoring, fortnightly updates; road condition monitoring (March 2026 order) | login / unreachable; no public API found | n/a | - | no |
| West Bengal | roads | WBHDCL | not located | - | - | - | - | no |
| Odisha | roads | Works Dept GIS Project Monitoring Dashboard | URL not found; launched ~Apr 2025 per news | district/block project view, issue tracker (land, forest, encroachment) | reported public; not verified | n/a | 2025 launch | no |
| Odisha | monitoring | CM Dashboard | https://cmdashboard.odisha.gov.in/ | schemes monitoring | HTML 200, 2 KB shell | n/a | - | reachable only |
| Assam | roads | PWD (Roads) | pwdassam.in, pwd.assam.gov.in unreachable; no portal found in search | - | none found | - | - | no |
| Assam | metro | Guwahati metro (GMDA) | https://gmda.assam.gov.in/ | DPR (2016) stage; no construction | HTML 200 | - | planning | yes (reachable) |
| NE states (Arunachal, Manipur, Meghalaya, Mizoram, Nagaland, Sikkim, Tripura) | roads | State PWDs | not located in this pass | - | none found | - | - | no |
| West Bengal | metro | Kolkata Metro Orange Line (RVNL) / Metro Railway | rvnl.org (200); mtp.indianrailways.gov.in (000) | news only: Kavi Subhash-Beleghata open, Beleghata-IT Centre target Dec 2026, earlier June 2026 target slipped | news/HTML; tenders on CPPP / IREPS | CPPP | Oct 2026 news | partial |
| Odisha | metro | Bhubaneswar metro (Phase 1, 26 km, 20 stations) | news only (newsonair, indianinfrastructure) | approved Nov 2023, cost ~Rs 5,926-6,256 cr, target Dec 2027 | news; no project portal found | - | 2025-26 | no |

## NHIDCL state totals (28-02-2026, from PDF, civil road works)
Completed / under construction / awarded-not-appointed (nos): Arunachal 33/9/2; Assam 33/36/1 (+4 MMLP done); Manipur 19/30/1; Meghalaya 7/10/1; Mizoram 20/12/1; Nagaland 20/17/0; Sikkim 7/9/0; Tripura 17/13/0; A&N 6/6/0; West Bengal 2/6/2. Overall: 192 completed (3,801 km, Rs 63,976 cr), 164 under construction (3,340 km, Rs 95,130 cr). Odisha: none listed.

## Per-state verdict
- West Bengal: Poor. Portals unreachable or migrated, SAMIKSHA internal; only NHIDCL (10 projects) and NHAI/MoRTH layers; metro by news.
- Odisha: Partial. Works Dept GIS dashboard and CM dashboard exist but no endpoint found; tender portal unverified.
- Assam: Good. Biggest NHIDCL share (70 projects), GePNIC listing open (50 orgs); state PWD portal not found.
- Arunachal Pradesh: Good. NHIDCL + open GePNIC listing; no state PWD data.
- Manipur: Partial. NHIDCL 50 projects, but GePNIC listing not directly reachable.
- Meghalaya: Good. NHIDCL + open GePNIC.
- Mizoram: Good. NHIDCL 32 projects, GePNIC open but only 1 org.
- Nagaland: Good. NHIDCL + open GePNIC.
- Sikkim: Good. NHIDCL + open GePNIC.
- Tripura: Good. NHIDCL + GePNIC with 40 orgs (best state-side).
- Andaman & Nicobar: Partial. 12 NHIDCL projects, GePNIC route works, directory shows ePublishing only.

## GePNIC count
The coordinator's directory (workers/jurisdiction_procurement_sources.py, 36 jurisdictions) tags about 29 jurisdictions with at least one nic_gepnic route; 7 are state platforms or the shared AP/Telangana portal (AP, Telangana, Bihar, Chhattisgarh, Goa, Gujarat, Karnataka). My own check of the 11 in my scope: 8 verified open org listings (Assam, Arunachal, Meghalaya, Mizoram, Nagaland, Sikkim, Tripura, A&N), Manipur partial, WB and Odisha unverified (new "KPPP" shell). Web sources give 23 (2011 plan), 29 NIC e-GP states (2018 NIC deck). No sample outside my scope was checked.

## Best 5 to integrate first
1. NHIDCL monthly PDF (all NE + WB + A&N): project-wise cost, award/sanction/scheduled/actual dates, physical % — fits lifecycle model best.
2. NHAI GeoServer nhidcl_link_projects + morth_link_projects (5,624 rows, open WFS), with geometry.
3. NE + A&N GePNIC org listings (Assam, Arunachal, Meghalaya, Mizoram, Nagaland, Sikkim, Tripura, A&N): captcha-free tender/corrigendum history.
4. PMGSY/OMMAS pull already held (211,049 rows).
5. Odisha Works Dept dashboard: find its endpoint; or fall back to Kolkata/Bhubaneswar metro via news + CPPP tenders (Orange Line).
