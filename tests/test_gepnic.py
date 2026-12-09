"""GePNIC multi-portal crawl: config, org selection, classification, location, and a mock-portal crawl."""

from urllib.parse import urljoin

import httpx
import pytest
from conftest import fixture_text
from sqlalchemy import select

from infra_tracker import db
from infra_tracker.sources import gepnic
from infra_tracker.sources.base import CrawlContext
from infra_tracker.sources.cppp_parse import parse_org_list, parse_tender_list
from infra_tracker.tender_class import RULES_VERSION, SECTORS, SIMPLE_KINDS, sector, simple_kind, simple_mode
from infra_tracker.tender_geo import STATES, Gazetteer, locate, pincode_state


@pytest.fixture(scope="module")
def cfg():
    return gepnic.load_portals()


# ---------------------------------------------------------------------------
# multi-portal config
# ---------------------------------------------------------------------------

def test_portals_config(cfg):
    keys = list(cfg.portals)
    assert len(keys) == len(set(keys)) >= 30
    for p in cfg.portals.values():
        assert p.app.startswith("https://") and p.app.endswith("/app"), p.key
        assert p.min_interval >= 1.5
        assert p.state is None or p.state in STATES, p.key
        assert p.status in ("open", "robots", "unreachable", "unsupported", "captcha"), p.key
        # behind a captcha since ~24-Nov-2026: every enabled portal, CPPP's too (probed daily, not crawled)
        assert (p.status == "captcha") == bool(p.captcha_since) == p.enabled, p.key
    assert cfg.portals["cppp"].state is None and cfg.portals["eprocure"].state is None
    assert cfg.portals["mh"].enabled is False and cfg.portals["mh"].status == "robots"
    assert cfg.portals["mn"].enabled is False
    assert cfg.portals["cppp"].captcha_since == cfg.portals["up"].captcha_since == "2026-11-24"
    assert cfg.portals["dnh"].state == cfg.portals["dd"].state == "Dadra and Nagar Haveli and Daman and Diu"
    # CPPP keeps its own ids (existing NHAI rows); other portals' ids are prefixed (unique only per portal)
    assert cfg.portals["cppp"].tender_id("2026_NHAI_283507_1") == "2026_NHAI_283507_1"
    rj = cfg.portals["rj"]
    assert rj.tender_id("2026_CEPWD_605686_1") == "rj:2026_CEPWD_605686_1"
    assert rj.native_id("rj:2026_CEPWD_605686_1") == "2026_CEPWD_605686_1"
    assert rj.source == "gepnic_rj" and cfg.portals["cppp"].source == "cppp"
    assert rj.org_page == "https://eproc.rajasthan.gov.in/nicgep/app?page=FrontEndTendersByOrganisation&service=page"
    assert {r.id for r in cfg.rules} >= {"water", "local_body", "metro", "rail", "road_agency", "pwd", "mixed_mandate"}


def test_parse_portals_rejects_bad_config():
    with pytest.raises(ValueError):
        gepnic.parse_portals({"rule": [{"id": "x", "decision": "maybe", "pattern": "x"}]})
    with pytest.raises(ValueError, match="captcha_since"):
        gepnic.parse_portals({"portal": [{"key": "a", "name": "A", "app": "https://a/app", "captcha_since": "Nov"}]})
    with pytest.raises(ValueError):
        gepnic.parse_portals({"portal": [{"key": "a", "name": "A", "app": "https://a/app"},
                                         {"key": "a", "name": "B", "app": "https://b/app"}]})


# ---------------------------------------------------------------------------
# org selection (real org names from the 2026-11-08 org pages)
# ---------------------------------------------------------------------------

ORG_CASES = [
    ("cppp", "National Highways Authority of India", "include", "road"),
    ("cppp", "Delhi Metro Rail Corporation Limited", "include", "metro"),
    ("cppp", "National Capital Region Transport Corporation", "include", "metro"),
    ("cppp", "National High Speed Rail Corporation Limited", "include", "rail"),
    ("cppp", "Indian Port Rail Corporation Ltd.", "include", "rail"),
    ("cppp", "Rail Infrastructure Development Company (Karnataka) Limited - K-RIDE", "include", "rail"),
    ("cppp", "IRCON International Limited", "include", "rail"),
    ("cppp", "RITES Ltd.", "transport_only", None),
    ("cppp", "Airports Authority of India", "exclude", None),
    ("cppp", "Visakhapatnam Port Trust", "exclude", None),
    ("cppp", "Municipal Corporation of Delhi", "exclude", None),
    ("cppp", "Oil and Natural Gas Corporation Limited", "exclude", None),
    ("eprocure", "Ministry of Road Transport and Highways", "include", "road"),
    ("eprocure", "National Highways and Infrastructure Development Corporation", "include", "road"),
    ("eprocure", "Chennai Metro Rail Limited", "include", "metro"),
    ("eprocure", "Delhi Development Authority", "transport_only", None),
    ("rj", "PWD - CE AND AS", "include", None),
    ("rj", "RSRDCC-GM", "include", "road"),
    ("rj", "Jaipur Metro Rail Corporation Ltd.", "include", "metro"),
    ("rj", "Jaipur Development Authority", "transport_only", None),
    ("rj", "UIT Kota", "transport_only", None),
    ("rj", "DLB", "exclude", None),
    ("rj", "PHED-Chief Engineer(HQ),Jaipur", "exclude", None),
    ("rj", "RSRTC - CMD", "exclude", None),
    ("jh", "RCD EinC", "include", "road"),
    ("jh", "RWD EinC", "include", "road"),
    ("jh", "JRDA Chairman", "exclude", None),
    ("hp", "Ropeway and Rapid Transport System Development Corporation", "include", "other_transport"),
    ("hp", "HP Irrigation and Public Health", "exclude", None),
    ("hp", "HP-HRTC-Manging Director", "exclude", None),
    ("dl", "Delhi Transport Infrastructure Devlopment Corp Ltd", "include", "other_transport"),
    ("dl", "Delhi Transport Corporation", "exclude", None),
    ("hr", "Haryana Government", "umbrella", None),
    ("tn", "Highways", "include", "road"),
    ("tn", "PWD", "transport_only", None),
    ("tn", "Metropolitan Transport Corporation(Chennai) Ltd.", "exclude", None),
    ("tn", "Directorate of Town Panchayats", "exclude", None),
    ("tn", "Chennai Metropolitan Development Authority", "transport_only", None),
    ("kl", "PWD", "include", None),
    ("kl", "Kochi Metro Rail Ltd", "include", "metro"),
    ("kl", "Kerala Road Fund Board", "include", "road"),
    ("kl", "Local Self Government Department", "exclude", None),
    ("kl", "State Water Transport Department", "exclude", None),
    ("tr", "Chief Engineer, PWD (R and B)", "include", None),
    ("tr", "Chief Engineer, PWD (DWS)", "exclude", None),
    ("as", "Bodoland Territorial Council-PWD", "include", None),
    ("as", "Bodoland Territorial Council", "transport_only", None),
    ("as", "Inland Water Transport", "exclude", None),
    ("up", "Chief Engineer PWD Central Zone,Lucknow", "include", None),
    ("up", "UP STATE BRIDGE CORPORATION LIMITED", "include", "bridge"),
    ("up", "Noida Metro Rail Corporation Ltd.", "include", "metro"),
    ("up", "U.P. Expressways Industrial Development Authority", "include", "road"),
    ("up", "Yamuna Expressway Industrial Development Authority", "transport_only", None),
    ("up", "Directorate of Local Bodies UP", "exclude", None),
    ("up", "U.P. State Road Transport Corporation", "exclude", None),
    ("uk", "CEO (Uttarakhand Rural Roads Development Agency)", "include", "road"),
    ("uk", "MD - BRIDCUL", "include", "bridge"),
    ("od", "CE RW I", "include", "road"),
    ("od", "Orissa Bridge and Construction Corporation Ltd", "include", "bridge"),
    ("od", "Rourkela Develpoment Authority", "transport_only", None),
    ("pb", "CE-PWD(B and R)", "include", None),
    ("wb", "HOOGHLY RIVER BRIDGE COMMISSIONERS", "include", "bridge"),
    ("wb", "NORTH BENGAL DEVELOPMENT DEPARTMENT", "transport_only", None),
    ("wb", "KOLKATA MUNICIPAL CORPORATION", "exclude", None),
    ("pb", "Department of Power", "exclude", None),
    ("ld", "Lakshadweep District", "umbrella", None),
    ("ch", "Chandigarh Administration", "umbrella", None),
    ("dd", "Diu District", "umbrella", None),
]


@pytest.mark.parametrize("portal,org,decision,sec", ORG_CASES)
def test_org_selection(cfg, portal, org, decision, sec):
    d = gepnic.decide_org(org, cfg.portals[portal], cfg.rules)
    assert (d.decision, d.sector) == (decision, sec), (org, d)
    assert d.rule and d.reason


def test_unmatched_org_is_excluded_with_a_reason(cfg):
    d = gepnic.decide_org("Tamil Nadu Newsprint and Papers Limited", cfg.portals["tn"], cfg.rules)
    assert d == gepnic.DEFAULT_EXCLUDE and not d.selected


def test_umbrella_sub_orgs_use_the_same_rules(cfg):
    c = gepnic.PortalCrawler(cfg.portals["hr"], cfg.rules)
    cases = {
        "Haryana Government||Engineer-in-Chief PW(B and R) Department||SE Circle Rohtak": ("include", "Engineer-in-Chief PW(B and R) Department"),
        "Haryana Government||GMDA||Infra I": ("transport_only", "GMDA"),
        "Haryana Government||Urban Local Bodies||MC Faridabad": ("exclude", "Urban Local Bodies"),
        "Haryana Government||Engineer- in- Chief PHED Panchkula": ("exclude", "Engineer- in- Chief PHED Panchkula"),
        "Haryana Government||Haryana Transport": ("exclude", "Haryana Transport"),
        "Haryana Government||Kurukshetra University": ("transport_only", "Kurukshetra University"),  # no rule names it
        "Haryana Board Corporation||HVPNL": ("exclude", "HVPNL"),
        "Haryana Board Corporation||Haryana Police Housing Corporation": ("exclude", "Haryana Police Housing Corporation"),
        "Haryana Board Corporation||Gurugram Metro Rail Limited": ("include", "Gurugram Metro Rail Limited"),
    }
    for chain, (decision, unit) in cases.items():
        d, u = c.decision_for("Haryana Government", chain)
        assert (d.decision, u) == (decision, unit), chain


def test_transport_only_keeps_transport_titles(cfg):
    jda = gepnic.decide_org("Jaipur Development Authority", cfg.portals["rj"], cfg.rules)
    assert gepnic.keep_row(jda, "Construction of ROB at Sodala, Jaipur") == (True, "bridge")
    assert gepnic.keep_row(jda, "Construction of community centre in Sector 7") == (False, "non_transport")
    pwd = gepnic.decide_org("PWD - CE AND AS", cfg.portals["rj"], cfg.rules)
    assert gepnic.keep_row(pwd, "Construction of hostel building at Kota") == (True, "non_transport")


# ---------------------------------------------------------------------------
# classification
# ---------------------------------------------------------------------------

SECTOR_CASES = [
    ("Widening and strengthening of SH-12 from km 10/0 to 25/0", None, None, "road"),
    ("Ordinary Maintenance work for the Other District Roads of Srivilliputtur", None, None, "road"),
    ("IE Services for 4Laning of Jagtial-Karimnagar section of NH-563", None, None, "road"),
    ("Construction of ROB in lieu of LC No 23 on NH-48", None, None, "bridge"),
    ("Construction of 2 lane high level bridge over river Chambal", None, None, "bridge"),
    ("Construction of elevated viaduct and stations for Phase II", None, "metro", "metro"),
    ("Kochi Metro Phase II: depot civil works", None, None, "metro"),
    ("Construction of track and OHE for Sivok-Rangpo new line", None, None, "rail"),
    ("Major bridge on the new line", None, "rail", "rail"),
    ("Construction of bus stand complex at Hisar", None, None, "other_transport"),
    ("Construction of school building at Station Road, Jaipur", None, None, "non_transport"),
    ("Annual maintenance of PWD office building", None, None, "non_transport"),
    ("Special repair work", {"product_category": "Civil Works - Roads"}, None, "road"),
    ("Special repair work", {"product_category": "Civil Works - Building"}, None, "non_transport"),
    ("Engagement of manpower for PIU", None, "road", "road"),
    ("R/I of Chamania Chour to Satkhal M/R under State Sector 2026-27 in Distt Champawat", None, None, "road"),
    ("Construction of staff quarters at depot", None, "metro", "non_transport"),
]


@pytest.mark.parametrize("title,detail,org_sector,expected", SECTOR_CASES)
def test_sector(title, detail, org_sector, expected):
    assert sector(title, detail, org_sector) == expected


KIND_CASES = [
    ("Widening and strengthening of SH-12", None, "works"),
    ("Special repairs to Kota-Bundi road", None, "om"),  # 2026-11-25: repair / renewal of a road is maintenance
    ("Special Repair works at JNV Dibrugarh Assam", None, "works"),  # a building's repairs stay works
    ("Overlay with SMA from village Bhamaiya Ch.780.920 to village Baletia 803.420 section of DVE (NH-148N) "
     "(Package-29) at Risk and Cost of Contractor", None, "om"),
    ("Periodic Renewals of Armoor-Jagtial-Mancherial section of NH-63 from Km 28/000 to 31/000", None, "om"),
    ("Six laning of Panipat-Jalandhar section of NH-1 from 96 to km 387.100 and overlay of the old road", None, "works"),
    ("Ordinary Maintenance work for the Other District Roads", None, "om"),
    ("Operation and Maintenance of the Delhi-Agra section", None, "om"),
    ("Collection of user fee at Ghoti fee plaza", None, "om"),
    ("Rate Contract For Repair Work on Various Roads", None, "om"),
    ("Supply of bitumen VG-30 for road works", None, "supply"),
    ("Supply, installation, testing and commissioning of traffic signals", None, "works"),
    ("Anything", {"tender_category": "Goods"}, "supply"),
    ("R/R Damges on Badhal Pokhri road km 0/00 to 12/330", {"tender_category": "Goods"}, "works"),
    ("A/R and M/O link road Panoh Harlog road", None, "works"),
    ("Authority Engineer services for 4-laning", None, "consultancy"),
    ("Preparation of DPR for Ring Road", None, "consultancy"),
    ("Hiring of vehicle for Executive Engineer", {"tender_category": "Services"}, "other"),
]


@pytest.mark.parametrize("title,detail,expected", KIND_CASES)
def test_simple_kind(title, detail, expected):
    assert simple_kind(title, detail) == expected


def test_mode_and_vocabularies():
    assert simple_mode("4-laning of X on HAM") == "HAM"
    assert simple_mode("Strengthening of road", {"form_of_contract": "Percentage"}) == "percentage"
    assert simple_mode("Strengthening of road", {"form_of_contract": "Item Rate"}) == "item_rate"
    assert simple_mode("Strengthening of road") == "other"
    assert "non_transport" in SECTORS and "om" in SIMPLE_KINDS and RULES_VERSION


# ---------------------------------------------------------------------------
# state and district
# ---------------------------------------------------------------------------

def test_pincode_state():
    assert pincode_state("626117") == "Tamil Nadu"
    assert pincode_state("301402") == "Rajasthan"
    assert pincode_state("737102") == "Sikkim"
    assert pincode_state("682555") == "Lakshadweep"
    assert pincode_state("682001") == "Kerala"
    assert pincode_state("834001") == "Jharkhand"
    assert pincode_state("800001") == "Bihar"
    assert pincode_state("248001") == "Uttarakhand"
    assert pincode_state("247001") is None  # shared by UP and Uttarakhand: left to the text
    assert pincode_state("NA") is None and pincode_state(None) is None


def _gaz() -> Gazetteer:
    g = Gazetteer()
    for st, d in (("Rajasthan", "Bundi"), ("Rajasthan", "Jaipur"), ("Rajasthan", "Alwar"), ("Kerala", "Kannur"),
                  ("Tamil Nadu", "Virudhunagar"), ("Uttar Pradesh", "Sitapur"), ("Telangana", "Karimnagar"),
                  ("Uttar Pradesh", "Bara Banki")):
        g.add_district(st, d)
    g.towns["Tamil Nadu"] = {"rajapalayam": "Virudhunagar"}
    return g


def test_locate_state_portal_and_central_portal():
    g = _gaz()
    assert locate(g, portal_state="Rajasthan", title="x", detail={"location": "BUNDI"}, org_chain="PWD") == \
        {"state": "Rajasthan", "state_basis": "portal", "district": "Bundi", "district_basis": "location"}
    r = locate(g, portal_state="Tamil Nadu", title="Ordinary maintenance", detail={"location": "Rajapalayam"},
               org_chain="Highways||Madurai Region||Virudhunagar Circle||Rajapalayam DVN")
    assert (r["district"], r["district_basis"]) == ("Virudhunagar", "location_town")
    r = locate(g, portal_state=None, title="CRIF road in Kannur District", detail={"pincode": "670643"},
               org_chain="Ministry of Road Transport and Highways||RO Thiruvananthapuram - MoRTH")
    assert r == {"state": "Kerala", "state_basis": "pincode", "district": "Kannur", "district_basis": "title"}
    r = locate(g, portal_state=None, title="4-laning of Jagtial-Karimnagar section", detail={"location": "Telangana"},
               org_chain="National Highways Authority of India||RO-Hyderabad")
    assert (r["state"], r["state_basis"], r["district"]) == ("Telangana", "location", "Karimnagar")
    # zone / circle names span several districts: only the division (most local unit) counts
    r = locate(g, portal_state="Rajasthan", title="Repair work", detail={"location": "Bansur"},
               org_chain="PWD - CE AND AS||ACE - JAIPUR II||SE-KOTPUTALI||EE-BANSUR")
    assert r["district"] is None
    r = locate(g, portal_state="Uttar Pradesh", title="x", detail={}, org_chain="CE PWD Central Zone||SE||EE PWD Sitapur")
    assert (r["district"], r["district_basis"]) == ("Sitapur", "org_chain")
    assert g.find_district("Uttar Pradesh", "Road in Barabanki") == "Bara Banki"


# ---------------------------------------------------------------------------
# crawl against a mock portal (real Rajasthan pages, trimmed)
# ---------------------------------------------------------------------------

RJ_APP = "https://eproc.rajasthan.gov.in/nicgep/app"


class MockPortal:
    """Serves the saved Rajasthan org page, the PWD listing (4 rows), an empty listing for every other org, and the
    saved detail page for any tender link. Records every URL requested."""

    def __init__(self, status_for_org_page: int = 200, robots: str | None = None, maintenance: str | None = None,
                 captcha: bool = False):
        self.urls: list[str] = []
        self.captcha = captcha  # the redesigned portal: the old org-list URL answers "session expired"
        self.org_html = fixture_text("gepnic_rj_orgs.html")
        self.listing_html = fixture_text("gepnic_rj_listing.html")
        self.empty_html = fixture_text("gepnic_empty_listing.html")
        self.detail_html = fixture_text("gepnic_rj_detail.html")
        org_url = RJ_APP + gepnic.ORG_PAGE_QUERY
        self.org_hrefs = {o["name"]: str(httpx.URL(urljoin(org_url, o["href"]))) for o in parse_org_list(self.org_html)}
        self.detail_urls = {str(httpx.URL(urljoin(org_url, r["href"]))) for r in parse_tender_list(self.listing_html)}
        self.status_for_org_page = status_for_org_page
        self.robots = robots
        # "org": the org page redirects to the maintenance notice; "listing": the org page works, listings redirect;
        # "words": the org page itself serves the notice's words (no redirect, another title)
        self.maintenance = maintenance
        self.notice_html = fixture_text("gepnic_maintenance.html")

    def __call__(self, request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        self.urls.append(url)
        assert request.headers["user-agent"] == "infra-tracker/0.1" and "referer" not in request.headers
        if url.endswith("/robots.txt"):
            return httpx.Response(200, text=self.robots) if self.robots else httpx.Response(404, text="")
        if url == RJ_APP:  # the portal's home page
            return httpx.Response(200, text="<html><title>eProcurement System</title></html>",
                                  headers={"content-type": "text/html"})
        if self.captcha and "FrontEndTendersByOrganisation&service=page" in url:
            return httpx.Response(200, text=fixture_text("cppp_stale.html"), headers={"content-type": "text/html"})
        notice = "https://eproc.rajasthan.gov.in/Announcement.html"
        if url == notice:
            return httpx.Response(200, text=self.notice_html, headers={"content-type": "text/html"})
        if self.maintenance == "org" and "FrontEndTendersByOrganisation&service=page" in url:
            return httpx.Response(302, headers={"location": notice})
        if self.maintenance == "words" and "FrontEndTendersByOrganisation&service=page" in url:
            return httpx.Response(200, text=self.notice_html.replace("Portal Maintenance", "eProcurement System"),
                                  headers={"content-type": "text/html"})
        if self.maintenance == "listing" and url in self.org_hrefs.values():
            return httpx.Response(302, headers={"location": notice})
        if "FrontEndTendersByOrganisation&service=page" in url:
            return httpx.Response(self.status_for_org_page, text=self.org_html, headers={"content-type": "text/html"})
        if url == self.org_hrefs["PWD - CE AND AS"]:
            return httpx.Response(200, text=self.listing_html, headers={"content-type": "text/html"})
        if url in self.org_hrefs.values():
            return httpx.Response(200, text=self.empty_html, headers={"content-type": "text/html"})
        if url in self.detail_urls:
            return httpx.Response(200, text=self.detail_html, headers={"content-type": "text/html"})
        return httpx.Response(404, text="not found")


def _no_captcha(tmp_path):
    """config/portals.toml as it was before the captcha (every portal crawled)."""
    import re as _re
    out = tmp_path / "portals.toml"
    out.write_text(_re.sub(r"(?m)^captcha_since = .*$", "", gepnic.PORTALS_FILE.read_text(encoding="utf-8")),
                   encoding="utf-8")
    return out


def _crawl(engine, cfg, mock, **opts):
    waits: list[float] = []
    crawler = gepnic.PortalCrawler(cfg.portals["rj"], cfg.rules, transport=httpx.MockTransport(mock),
                                   sleep=waits.append, gazetteer=_gaz())
    ctx = CrawlContext(run_id="t-" + str(len(mock.urls)), engine=engine, projects=[], options=opts)
    return crawler.run(ctx), ctx, waits


def test_mock_portal_crawl(engine, cfg):
    mock = MockPortal()
    res, ctx, waits = _crawl(engine, cfg, mock)
    assert res.status == "works", res.detail
    # excluded orgs (DLB, PHED) are never fetched; included / transport-only ones are
    assert mock.org_hrefs["DLB"] not in mock.urls and mock.org_hrefs["PHED-Chief Engineer(HQ),Jaipur"] not in mock.urls
    for org in ("PWD - CE AND AS", "Jaipur Development Authority", "Jaipur Metro Rail Corporation Ltd.", "RSRDCC-GM"):
        assert mock.org_hrefs[org] in mock.urls
    assert res.counts["kept"] == 4 and res.counts["details_fetched"] == 4
    # the polite client waited between requests to the one host (>= 1.5 s, never a burst)
    assert waits and all(w <= 1.5 for w in waits) and len(waits) >= len(mock.urls) - 2
    with engine.connect() as conn:
        tenders = {t.tender_id: t for t in conn.execute(select(db.tenders))}
        meta = {m.tender_id: m for m in conn.execute(select(db.tender_meta))}
        orgs = {o.org: o for o in conn.execute(select(db.portal_orgs).where(db.portal_orgs.c.portal == "rj"))}
        st = conn.execute(select(db.portal_status).where(db.portal_status.c.portal == "rj")).one()
        events = conn.execute(select(db.events.c.event_type, db.events.c.source, db.events.c.title)).fetchall()
    assert set(tenders) == {"rj:2026_CEPWD_605686_1", "rj:2026_CEPWD_605686_3", "rj:2026_CEPWD_605686_2",
                            "rj:2026_CEPWD_605685_7"}
    t = tenders["rj:2026_CEPWD_605686_1"]
    assert t.source == "gepnic_rj" and t.org == "PWD - CE AND AS" and t.status == "live"
    assert db.loads(t.detail)["tender_value"] == 2135000
    m = meta["rj:2026_CEPWD_605686_1"]
    assert (m.portal, m.native_id, m.state, m.state_basis, m.sector, m.kind, m.org_decision) == \
        ("rj", "2026_CEPWD_605686_1", "Rajasthan", "portal", "road", "om", "include")
    assert m.rules_version == RULES_VERSION
    # every org seen is stored with its count and decision; selected orgs with what their listing held
    assert len(orgs) == 6
    assert (orgs["DLB"].decision, orgs["DLB"].tender_count, orgs["DLB"].listed) == ("exclude", 502, None)
    assert (orgs["PWD - CE AND AS"].decision, orgs["PWD - CE AND AS"].listed, orgs["PWD - CE AND AS"].kept) == ("include", 4, 4)
    assert orgs["Jaipur Development Authority"].decision == "transport_only"
    assert (st.status, st.orgs_total, st.orgs_selected, st.tenders_selected) == ("open", 6, 4, 4)
    assert any(e.event_type == "nit_published" and e.source == "gepnic_rj" and "Rajasthan eProc" in e.title for e in events)

    # an unchanged re-run fetches no detail page and emits nothing new
    n = len(mock.urls)
    res2, ctx2, _ = _crawl(engine, cfg, mock)
    assert res2.counts["details_fetched"] == 0 and ctx2.new_events == [] and ctx2.changed_events == []
    assert not any(u in mock.detail_urls for u in mock.urls[n:])


def test_time_budget_keeps_listings_and_defers_details(engine, cfg):
    mock = MockPortal()
    res, _, _ = _crawl(engine, cfg, mock, max_minutes=0.0001)
    assert res.status == "partial" and res.counts["details_deferred"] == 4 and res.counts["details_fetched"] == 0
    with engine.connect() as conn:
        rows = conn.execute(select(db.tenders.c.tender_id, db.tenders.c.detail)).fetchall()
    assert len(rows) == 4 and all(r.detail is None for r in rows)  # listed now, details on the next run
    res2, _, _ = _crawl(engine, cfg, mock)  # the next run resumes: the missing detail pages are fetched
    assert res2.counts["details_fetched"] == 4


def test_robots_disallow_is_respected(engine, cfg):
    mock = MockPortal(robots="User-agent: *\nDisallow: /\n")
    res, _, _ = _crawl(engine, cfg, mock)
    assert res.status == "blocked" and res.reason == "blocked by robots.txt"
    assert all(u.endswith("/robots.txt") for u in mock.urls)
    with engine.connect() as conn:
        assert conn.execute(select(db.portal_status.c.status)).scalar() == "robots"


def test_403_is_recorded_and_not_retried(engine, cfg, tmp_path):
    mock = MockPortal(status_for_org_page=403)
    res, _, _ = _crawl(engine, cfg, mock)
    assert res.status == "blocked"
    assert sum(1 for u in mock.urls if "FrontEndTendersByOrganisation" in u) == 1
    # the multi-portal source skips a portal that refused us before
    src = gepnic.GepnicPortals(transport=httpx.MockTransport(mock), sleep=lambda s: None)
    ctx = CrawlContext(run_id="t2", engine=engine, projects=[], options={"portals": ["rj"]})
    n = len(mock.urls)
    out = src.crawl(ctx)
    assert len(mock.urls) == n and out.counts["portals_skipped"] == 1


def test_contacts_are_scrubbed():
    assert gepnic.scrub({"a": "EE PWD, Ph: 0141-2222333, ee.pwd@rajasthan.gov.in", "b": ["Mob 9876543210 x"], "c": 5}) == \
        {"a": "EE PWD", "b": ["x"], "c": 5}


# ---------------------------------------------------------------------------
# a portal under maintenance (hand-written notice page, tests/fixtures/gepnic_maintenance.html)
# ---------------------------------------------------------------------------

def test_maintenance_notice_is_recognised():
    html = fixture_text("gepnic_maintenance.html")
    assert gepnic.maintenance_notice("https://x.gov.in/Announcement.html", "") is not None
    assert gepnic.maintenance_notice("https://x.gov.in/nicgep/app?page=x", html) is not None  # the title
    other = html.replace("Portal Maintenance", "eProcurement System")
    assert gepnic.maintenance_notice("https://x.gov.in/nicgep/app", other) is None  # a page may announce a window
    assert gepnic.maintenance_notice("https://x.gov.in/nicgep/app", other, no_list=True) is not None
    assert gepnic.maintenance_notice("https://x.gov.in/nicgep/app", fixture_text("gepnic_rj_orgs.html"), no_list=True) is None


def _state(engine):
    with engine.connect() as conn:
        tenders = {t.tender_id: (t.status, t.closing_at, t.current_version) for t in conn.execute(select(db.tenders))}
        versions = conn.execute(select(db.tender_versions.c.id)).fetchall()
        st = conn.execute(select(db.portal_status).where(db.portal_status.c.portal == "rj")).one()
    return tenders, len(versions), st


@pytest.mark.parametrize("where", ["org", "words", "listing"])
def test_maintenance_keeps_the_tenders_and_the_last_good_read(engine, cfg, where, tmp_path):
    res, _, _ = _crawl(engine, cfg, MockPortal())
    assert res.status == "works"
    before, n_versions, ok = _state(engine)
    assert ok.status == "open" and ok.last_ok_at and len(before) == 4
    mock = MockPortal(maintenance=where)
    res, ctx, _ = _crawl(engine, cfg, mock)
    assert (res.status, res.reason) == ("partial", "site under maintenance") and "under maintenance" in res.detail
    after, n_versions2, st = _state(engine)
    # recorded as maintenance with the reason; not an ok run; no tender delisted or changed, no event
    assert st.status == "maintenance" and st.reason.startswith("portal under maintenance: ")
    assert st.last_ok_at == ok.last_ok_at and st.checked_at >= ok.checked_at
    assert (st.orgs_total, st.tenders_selected) == (ok.orgs_total, ok.tenders_selected)
    assert after == before and n_versions2 == n_versions and ctx.new_events == [] and ctx.changed_events == []
    # the notice is read once, never retried; no detail page is asked for
    assert sum(1 for u in mock.urls if u.endswith("/Announcement.html")) <= 1
    assert not any(u in mock.detail_urls for u in mock.urls)
    # the next daily run crawls it as usual (maintenance is not a reason to skip a portal), and it is read again
    src = gepnic.GepnicPortals(transport=httpx.MockTransport(MockPortal()), sleep=lambda s: None,
                               config_path=_no_captcha(tmp_path))
    logs: list[str] = []
    out = src.crawl(CrawlContext(run_id="t3", engine=engine, projects=[], options={"portals": ["rj"]}, log=logs.append))
    assert out.status == "works" and out.counts["portals_skipped"] == 0 and out.counts["portals_maintenance"] == 0
    assert _state(engine)[2].status == "open"


def test_crawl_summary_counts_portals_under_maintenance(engine, cfg, tmp_path):
    src = gepnic.GepnicPortals(transport=httpx.MockTransport(MockPortal(maintenance="org")), sleep=lambda s: None,
                               config_path=_no_captcha(tmp_path))
    logs: list[str] = []
    out = src.crawl(CrawlContext(run_id="t4", engine=engine, projects=[], options={"portals": ["rj"]}, log=logs.append))
    assert out.status == "partial" and out.reason == "1 portal under maintenance"
    assert "1 under maintenance (rj)" in out.detail and "0 partial" in out.detail and "0 failed" in out.detail
    assert out.counts["portals_maintenance"] == 1
    assert any(x.startswith("[gepnic_rj] -> partial: ") and "under maintenance" in x for x in logs)


# ---------------------------------------------------------------------------
# portals behind a captcha (since 24-Nov-2026): probed, never crawled
# ---------------------------------------------------------------------------

def _probe_run(engine, mock, **opts):
    src = gepnic.GepnicPortals(transport=httpx.MockTransport(mock), sleep=lambda s: None)  # the real config
    logs: list[str] = []
    out = src.crawl(CrawlContext(run_id="tp" + str(len(mock.urls)), engine=engine, projects=[],
                                 options={"portals": ["rj"], **opts}, log=logs.append))
    return out, logs


def test_captcha_portal_is_probed_not_crawled(engine, cfg):
    res, _, _ = _crawl(engine, cfg, MockPortal())  # what the portal gave before the captcha
    assert res.status == "works"
    before, n_versions, ok = _state(engine)
    mock = MockPortal(captcha=True)
    out, logs = _probe_run(engine, mock)
    # two requests (home page, organisation list) besides robots.txt; no listing, no detail page
    asked = [u for u in mock.urls if not u.endswith("/robots.txt")]
    assert asked == [RJ_APP, RJ_APP + gepnic.ORG_PAGE_QUERY]
    assert (out.status, out.reason) == ("gated", "captcha-gated")
    assert out.detail.startswith("1 portals behind a captcha since 2026-11-24, not crawled: 1 probed (home page + "
                                 "organisation list): the list still not served on 1, captcha gone on none")
    assert "partial" not in out.detail and out.counts["portals_captcha"] == 1
    assert any(x.startswith("[gepnic_rj] -> gated: Rajasthan eProcurement: captcha (since 2026-11-24), not crawled; "
                            "probe: home page HTTP 200, organisation list not served (a page with no organisation "
                            "list (session expired))") for x in logs), logs
    after, n_versions2, st = _state(engine)
    assert after == before and n_versions2 == n_versions  # the tenders stay as last read; nothing delisted
    assert st.status == "captcha" and st.reason.startswith("captcha (since 2026-11-24); probe: home page HTTP 200")
    assert st.last_ok_at == ok.last_ok_at  # a probe is not a read


def test_probe_notices_when_the_list_is_served_again(engine, cfg):
    mock = MockPortal()  # the organisation list answers without a captcha
    out, logs = _probe_run(engine, mock)
    assert out.status == "partial" and out.reason.startswith("captcha gone?")
    assert "CAPTCHA GONE? the list answered on 1 (rj): remove captcha_since in config/portals.toml" in out.detail
    assert not any(u in mock.org_hrefs.values() for u in mock.urls)  # still not crawled: the config decides
    with engine.connect() as conn:
        st = conn.execute(select(db.portal_status).where(db.portal_status.c.portal == "rj")).one()
        assert conn.execute(select(db.tenders)).fetchall() == []
    assert st.status == "captcha_gone" and "6 organisations" in st.reason


def test_a_captcha_portal_that_refused_us_is_not_probed(engine, cfg):
    with engine.begin() as conn:
        conn.execute(db.portal_status.insert().values(portal="rj", status="blocked", checked_at="2026-12-05T04:27:00",
                                                      reason="HTTP 403 for https://eproc.rajasthan.gov.in/nicgep/app"))
    mock = MockPortal(captcha=True)
    out, logs = _probe_run(engine, mock)
    assert mock.urls == [] and out.status == "gated"
    assert "not probed, they refused us before: rj" in out.detail
    assert any("captcha (since 2026-11-24), not crawled; not probed either: it refused us on 2026-12-05" in x
               for x in logs)
    out, _ = _probe_run(engine, mock, retry_blocked=True)  # the owner's choice: probe it anyway
    assert len([u for u in mock.urls if not u.endswith("/robots.txt")]) == 2 and out.counts["portals_captcha"] == 1


def test_cppp_in_the_main_crawl_is_probed(engine):
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(str(request.url))
        if str(request.url).endswith("/robots.txt"):
            return httpx.Response(404, text="")
        if "FrontEndTendersByOrganisation" in str(request.url):
            return httpx.Response(302, headers={"location": "https://etenders.gov.in/Announcement.html"})
        return httpx.Response(200, text="<html><title>Server Down</title></html>", headers={"content-type": "text/html"})
    src = gepnic.CpppNhai(transport=httpx.MockTransport(handler), sleep=lambda s: None)
    res = src.crawl(CrawlContext(run_id="tc", engine=engine, projects=[]))
    assert (res.status, res.reason) == ("gated", "captcha-gated")
    assert res.detail == ("CPPP etenders.gov.in (central PSUs): captcha (since 2026-11-24), not crawled; probe: home "
                          "page HTTP 200, organisation list not served (its maintenance notice)")
    assert not any("FrontEndListTendersbyDate" in u or "DirectLink" in u for u in calls)
