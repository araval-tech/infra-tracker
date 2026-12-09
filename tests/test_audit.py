"""Data-gap audit (infra_tracker.audit): each check on a small hand-built fixture, the NH parser, merging, and one
end-to-end run over a tiny SQLite file that must stay unchanged (the audit is read-only)."""

from __future__ import annotations

import hashlib
import json
import sqlite3
from datetime import date

import pytest

from infra_tracker import audit as A
from infra_tracker import geo

TODAY = date(2026, 11, 25)


def reg(rid, **kw):
    agency = kw.pop("agency", "NHAI")
    pub = kw.pop("public_id", rid.replace(":", "-").replace("/", "-").lower())
    row = {"id": rid, "agency": agency, "native_id": rid.split(":", 1)[-1], "public_id": pub,
           "layer": kw.pop("layer", "adv_upc_wise_alignments_wfs_layers"), "name": kw.pop("name", rid),
           "length_km": kw.pop("length_km", 30.0), "states": kw.pop("states", ["Karnataka"]), "nh": kw.pop("nh", "150C"),
           "status_key": kw.pop("status_key", "under_construction"), "physical_pct": kw.pop("physical_pct", 50.0),
           "scheduled_completion_date": kw.pop("sched", "2027-01-01"), "loa_date": kw.pop("loa_date", "2022-01-01"),
           "appointed_date": kw.pop("appointed_date", None), "has_geom": kw.pop("has_geom", 1),
           "centroid_lon": kw.pop("lon", None), "centroid_lat": kw.pop("lat", None), "first_seen": "2026-11-07",
           "last_seen": "2026-11-25", "attrs": kw.pop("attrs", {})}
    row.update(kw)
    return row


def member(cid, rid, no=None, km=(None, None), label=None, chain="main"):
    return {"corridor_id": cid, "registry_id": rid, "public_id": None, "role": "works", "package_label": label,
            "package_no": no, "km_from": km[0], "km_to": km[1], "chain": chain, "direct": True}


def box(x0, y0, x1, y1):
    return {"type": "Polygon", "coordinates": [[[x0, y0], [x1, y0], [x1, y1], [x0, y1], [x0, y0]]]}


def data(**kw) -> A.AuditData:
    d = A.AuditData(today=TODAY)
    for k, v in kw.items():
        setattr(d, k, v)
    return d.index()


def rules(findings, check=None):
    return {(f.entity_id, r) for f in findings if check is None or f.check == check for r in (f.rules or [f.rule])}


# ---------------------------------------------------------------------------
# NH numbers
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("raw, nhs, nes, status", [
    ("150-C", ["150C"], [], "ok"),
    ("NH-148N", ["148N"], [], "ok"),
    ("347BG & 753L", ["347BG", "753L"], [], "ok"),
    ("62,125", ["62", "125"], [], "ok"),
    ("NH 044", ["44"], [], "ok"),
    ("130 CD", ["130CD"], [], "ok"),
    ("44 (Old NH-7)", ["44"], [], "ok"),
    ("NE-4", [], ["NE4"], "ok"),
    ("NE-II", [], ["NE2"], "ok"),
    ("NE4C", [], ["NE4C"], "ok"),
    ("TBD", [], [], "placeholder"),
    ("NH No to be declared", [], [], "placeholder"),
    ("RING ROAD", [], [], "unparsed"),
    (None, [], [], "missing"),
    ("  ", [], [], "missing"),
])
def test_parse_nh(raw, nhs, nes, status):
    assert A.parse_nh(raw) == (nhs, nes, status)


def test_nh_from_name_drops_old_numbers_and_words():
    assert A.nh_from_name("Six laning of Pkg-2 of NH-20 in Jharkhand") == ["20"]
    assert A.nh_from_name("4L Boregaon Buzurg to Shahpur of NH 753L") == ["753L"]
    assert A.nh_from_name("Four Laning of Kadapa to Kurnool of NH-40 (Old NH-18)") == ["40"]
    assert A.nh_from_name("Satara to Pune of NH - 4 (New NH - 48)") == ["4", "48"]
    assert A.nh_from_name(None) == []


def test_name_states_and_endpoints():
    assert set(A.name_states("MH/KN Border to KN/TS Border")) == {"Maharashtra", "Karnataka", "Telangana"}
    assert A.name_states("Delhi–Meerut Expressway") == {}  # a city-state named as a city
    assert A.endpoints("Indore–Hyderabad Economic Corridor") == ["Indore", "Hyderabad"]
    assert A.endpoints("Chandigarh–Rupnagar–Mandi–Manali") == ["Chandigarh", "Rupnagar", "Mandi", "Manali"]


def test_pick_place_prefers_the_corridors_own_states():
    cands = [("Tamil Nadu", 50_000, (80.2, 13.1)), ("Himachal Pradesh", 8_000, (77.2, 32.2))]
    assert A.pick_place(cands, None, {"Himachal Pradesh"})[0] == "Himachal Pradesh"
    assert A.pick_place(cands, (77.0, 31.5), set())[0] == "Himachal Pradesh"
    assert A.pick_place(cands, None, {"Punjab"}) is None  # two namesakes, nothing to choose by
    # only a far-away namesake (Pratapgarh, Rajasthan) for a corridor whose packages are all in Uttar Pradesh
    assert A.pick_place([("Rajasthan", 42_000, (74.78, 24.03))], [(80.7, 26.3), (81.9, 25.9)], {"Uttar Pradesh"}) is None


# ---------------------------------------------------------------------------
# corridor completeness
# ---------------------------------------------------------------------------

def _solapur_fixture():
    parent, sec = "corridor-skc", "corridor-skc--mh-kn-border-to-kn-ts-border"
    r = {x["id"]: x for x in [
        reg("nhai:N/1/KA2", name="MH/KN Border to KN/TS Border Pkg II", states=["Karnataka"], length_km=71),
        reg("nhai:N/1/KA3", name="MH/KN Border to KN/TS Border Pkg III", states=["Karnataka"], length_km=65.5),
        reg("nhai:N/1/KA4", name="MH/KN Border to KN/TS Border Pkg IV", states=["Karnataka"], length_km=40.6),
        reg("nhai:N/1/TS1", name="Nandinne to Julekal Pkg 1", states=["Telangana"], length_km=39.3),
    ]}
    corridors = {
        parent: {"id": parent, "name": "Solapur–Kurnool–Chennai Economic Corridor", "kind": "economic_corridor",
                 "parent_id": None, "upc_code": "N/04008", "members": [
                     member(parent, "nhai:N/1/KA2", 2, (26, 97)), member(parent, "nhai:N/1/KA3", 3, (97, 162.5)),
                     member(parent, "nhai:N/1/KA4", 4, (162.5, 203.1)), member(parent, "nhai:N/1/TS1", 1, (202.9, 242.2))]},
        sec: {"id": sec, "name": "MH/KN Border to KN/TS Border", "kind": "section", "parent_id": parent,
              "upc_code": "N/04008", "members": [
                  member(sec, "nhai:N/1/KA2", 2, (26, 97)), member(sec, "nhai:N/1/KA3", 3, (97, 162.5)),
                  member(sec, "nhai:N/1/KA4", 4, (162.5, 203.1))]},
    }
    return data(registry=r, corridors=corridors)


def test_corridor_section_missing_package_one_and_neighbour_states():
    d = _solapur_fixture()
    fs = A.merge(A.check_corridor_completeness(d))
    sec = "corridor-skc--mh-kn-border-to-kn-ts-border"
    got = rules(fs)
    assert (sec, "package_number_gap") in got  # Pkg II-IV held, Pkg I missing
    assert (sec, "state_missing") in got
    f = next(f for f in fs if f.entity_id == sec)
    ev = f.evidence["by_rule"]["state_missing"][0]["missing_states"]
    found = {x["state"]: x["found"] for x in ev}
    assert set(found) == {"Maharashtra", "Telangana"}
    assert found["Telangana"] == "in another section of this corridor"  # Pkg 1 (TS) sits in the parent
    assert found["Maharashtra"] == "nowhere in our data"
    gap = f.evidence["by_rule"]["package_number_gap"][0]
    assert gap["numbers_missing"] == [1]


def test_corridor_internal_chainage_hole_and_no_hole_when_contiguous():
    cid = "corridor-x"
    r = {x["id"]: x for x in [reg("nhai:A", nh="161", length_km=47.7), reg("nhai:B", nh="161", length_km=42.3),
                              reg("nhai:C", nh="161", length_km=40)]}
    corr = {cid: {"id": cid, "name": "Akola–Nanded", "kind": "economic_corridor", "parent_id": None, "members": [
        member(cid, "nhai:A", None, (0, 47.7)), member(cid, "nhai:B", None, (92.2, 134.5)),
        member(cid, "nhai:C", None, (134.5, 174.6))]}}
    fs = A.check_corridor_completeness(data(registry=r, corridors=corr))
    holes = [f for f in fs if f.rule == "chainage_hole"]
    assert len(holes) == 1 and holes[0].evidence["holes_km"] == [(47.7, 92.2)]
    corr[cid]["members"][1]["km_from"] = 47.7
    assert not [f for f in A.check_corridor_completeness(data(registry=r, corridors=corr)) if f.rule == "chainage_hole"]


def test_corridor_few_packages_and_length_shortfall_against_listed_length():
    cid = "corridor-indore-hyderabad"
    r = {x["id"]: x for x in [reg("nhai:P1", nh="347BG", states=["Madhya Pradesh"], length_km=40),
                              reg("nhai:P2", nh="347BG", states=["Madhya Pradesh"], length_km=33)]}
    corr = {cid: {"id": cid, "name": "Indore–Hyderabad Economic Corridor", "kind": "economic_corridor",
                  "parent_id": None, "members": [member(cid, "nhai:P1"), member(cid, "nhai:P2")]}}
    stated = A.load_stated_lengths({"access_controlled": [
        {"corridor": "indore-hyderabad", "listed_as": "13 | Indore – Hyderabad | 527 km | Partially completed",
         "source": "MoRTH LS Q.3258", "source_url": "https://sansad.in/x.pdf"}]})
    assert stated[cid]["km"] == 527
    fs = A.check_corridor_completeness(data(registry=r, corridors=corr, stated_lengths=stated))
    got = rules(fs)
    assert (cid, "few_packages") in got and (cid, "length_shortfall") in got
    f = fs[0] if len(fs) == 1 else next(f for f in A.merge(fs) if f.entity_id == cid)
    assert "https://sansad.in/x.pdf" in [s["url"] for s in f.evidence["sources"]]


def test_corridor_state_from_alignment_line():
    """Indore (MP) -> Hyderabad (TS): the straight line crosses Maharashtra, which holds no package."""
    cid = "corridor-ih"
    idx = geo.AreaIndex([("Madhya Pradesh", box(74, 21, 80, 26)), ("Maharashtra", box(74, 18, 80, 21)),
                         ("Telangana", box(77, 16, 80, 18))])
    places = {"indore": [("Madhya Pradesh", 2_000_000, (75.86, 22.72))],
              "hyderabad": [("Telangana", 6_000_000, (78.47, 17.38))]}
    r = {x["id"]: x for x in [reg("nhai:I1", nh="347BG", states=["Madhya Pradesh"], lon=75.9, lat=22.0),
                              reg("nhai:H1", nh="161", states=["Telangana"], lon=78.2, lat=17.8)]}
    corr = {cid: {"id": cid, "name": "Indore–Hyderabad Economic Corridor", "kind": "economic_corridor",
                  "parent_id": None, "members": [member(cid, "nhai:I1"), member(cid, "nhai:H1")]}}
    fs = A.check_corridor_completeness(data(registry=r, corridors=corr, places=places, state_index=idx))
    f = next(f for f in fs if f.rule == "state_missing")
    assert [x["state"] for x in f.evidence["missing_states"]] == ["Maharashtra"]


# ---------------------------------------------------------------------------
# big projects without packages
# ---------------------------------------------------------------------------

def test_big_state_expressway_without_packages():
    sx = dict(layer="state_expressway", agency="MSRDC", states=["Maharashtra"], nh=None, attrs={"kind": "expressway"})
    r = {x["id"]: x for x in [
        reg("msrdc:samruddhi-mahamarg", length_km=701, status_key="open_to_traffic", **sx),
        reg("upeida:bundelkhand-expressway", length_km=296, status_key="completed",
            **{**sx, "agency": "UPEIDA"}),
        reg("upeida:bundelkhand-expressway/package-1", length_km=50, status_key="completed",
            **{**sx, "agency": "UPEIDA", "attrs": {"kind": "expressway_package"}}),
        reg("msrdc:small-link", length_km=40, status_key="open_to_traffic", **sx),
    ]}
    fs = A.check_big_no_packages(data(registry=r, sx_agencies=[{"key": "MSRDC", "usable": False, "note": "TLS"}]))
    assert [(f.entity_id, f.severity) for f in fs] == [("msrdc-samruddhi-mahamarg", 80)]
    assert "not read" in fs[0].evidence["agency_source"]


# ---------------------------------------------------------------------------
# status freshness
# ---------------------------------------------------------------------------

def test_status_freshness_opened_and_overdue_merge():
    pkg31 = reg("nhai:N/01001/05007/GJ", public_id="nhai-n-01001-05007-gj", physical_pct=100.0, sched="2023-05-18")
    done = reg("nhai:DONE", status_key="completed")
    planned = reg("nhai:PLAN", physical_pct=40.0)
    events = [
        {"entity_id": "nhai-n-01001-05007-gj", "entity_kind": "project", "event_type": "opened_trial",
         "event_date": "2026-04-13", "date_kind": "actual", "scope": "whole", "source": "curated",
         "source_url": "https://deshgujarat.com/x"},
        {"entity_id": "nhai-done", "entity_kind": "project", "event_type": "opened", "event_date": "2025-01-01",
         "date_kind": "actual", "scope": "whole", "source": "pib", "source_url": "https://pib.gov.in/y"},
        {"entity_id": "nhai-plan", "entity_kind": "project", "event_type": "completion", "event_date": "2026-01-01",
         "date_kind": "planned", "scope": "whole", "source": "sansad", "source_url": "https://sansad.in/z"},
    ]
    d = data(registry={x["id"]: x for x in (pkg31, done, planned)}, events=events)
    fs = A.merge(A.check_status_freshness(d))
    assert [f.entity_id for f in fs] == ["nhai-n-01001-05007-gj"]
    f = fs[0]
    assert set(f.rules) == {"opened_evidence", "progress_overdue"}
    assert f.severity == 90  # 85 (official / curated, whole) + 5 for the second rule
    assert "https://deshgujarat.com/x" in [s["url"] for s in f.evidence["sources"]]


def test_opening_before_the_award_is_a_mislink_not_an_opening():
    r = reg("nhai:N/09106/01001/JK", public_id="nhai-n-09106-01001-jk", loa_date="2024-03-11", physical_pct=64.0)
    ev = [{"entity_id": "nhai-n-09106-01001-jk", "entity_kind": "project", "event_type": "inauguration",
           "event_date": "2017-04-02", "date_kind": "actual", "scope": "whole", "source": "news",
           "source_url": "https://example.org/tunnel"}]
    fs = A.check_status_freshness(data(registry={r["id"]: r}, events=ev))
    assert [(f.rule, f.severity) for f in fs] == [("event_before_award", 40)]


def test_progress_overdue_needs_95_pct_and_six_months():
    r = {x["id"]: x for x in [reg("nhai:A", physical_pct=94.9, sched="2020-01-01"),
                              reg("nhai:B", physical_pct=99.0, sched="2026-07-01"),
                              reg("nhai:C", physical_pct=99.0, sched="2026-04-01")]}
    fs = A.check_status_freshness(data(registry=r))
    assert [f.entity_id for f in fs] == ["nhai-c"]


# ---------------------------------------------------------------------------
# awards vs Data Lake
# ---------------------------------------------------------------------------

def test_award_vs_datalake_reaward_and_skips():
    pkg8 = reg("nhai:N/01001/11007/GJ", public_id="nhai-n-01001-11007-gj", status_key="terminated",
               loa_date="2023-11-23", name="Vadodara Mumbai Expressway (Jujuwa - Gandeva) Package-VIII")
    om = reg("nhai:OM", status_key="completed", loa_date="2015-01-01", name="Four laning of X - Y")
    new = reg("nhai:NEW", status_key="under_construction", loa_date="2025-03-01", appointed_date=None)
    pkg9 = reg("nhai:IX", status_key="under_construction", loa_date="2023-11-23")
    items = [
        {"id": "1", "source": "exchange_filing", "doc_id": "d1", "company": "ashoka", "event_type": "award",
         "event_date": "2026-11-20", "project": "Balance Work ... (Pkg-VIII)", "balance_work": 1,
         "entity_id": "nhai-n-01001-11007-gj", "entity_kind": "project", "link_status": "accepted"},
        {"id": "2", "source": "nhai_awards", "doc_id": "d2", "event_type": "award", "event_date": "2025-06-01",
         "project": "Operation & Maintenance of X - Y", "entity_id": "nhai-om", "entity_kind": "project",
         "link_status": "accepted"},
        {"id": "3", "source": "nhai_awards", "doc_id": "d2", "event_type": "appointed_date", "event_date": "2025-11-12",
         "project": "4L X", "entity_id": "nhai-new", "entity_kind": "project", "link_status": "accepted"},
    ]
    rows = [{"id": "r1", "doc_id": "d3", "url": "https://nhai.gov.in/bfa.pdf", "list_kind": "balance_for_award",
             "status_as_on": "2026-11-01", "project": "Balance work km 128 to 154.6", "balance_work": 1,
             "entity_id": "nhai-ix", "link_status": "accepted"}]
    docs = {"d1": {"id": "d1", "url": "https://ashokabuildcon.com/f.pdf", "kind": "filing", "status": "ok"},
            "d3": {"id": "d3", "url": "https://nhai.gov.in/bfa.pdf", "kind": "balance_for_award", "status": "ok",
                   "status_as_on": "2026-11-01"}}
    d = data(registry={x["id"]: x for x in (pkg8, om, new, pkg9)}, award_items=items, award_rows=rows, award_docs=docs,
             contractors=[{"key": "ashoka", "name": "Ashoka Buildcon Ltd"}])
    got = rules(A.check_award_vs_datalake(d))
    assert ("nhai-n-01001-11007-gj", "reaward") in got
    assert ("nhai-ix", "balance_for_award") in got
    assert not [g for g in got if g[0] in ("nhai-om", "nhai-new")]  # O&M on a finished road; normal appointed lag


# ---------------------------------------------------------------------------
# terminated without re-tender, tender coverage, geometry
# ---------------------------------------------------------------------------

def test_terminated_without_later_tender():
    r = {x["id"]: x for x in [reg("nhai:T1", status_key="terminated", physical_pct=95.0, loa_date="2020-06-30"),
                              reg("nhai:T2", status_key="terminated", loa_date="2020-06-30")]}
    links = [{"linker": "nhai_registry", "tender_id": "cppp:1", "project_id": "nhai-t2", "registry_id": "nhai:T2",
              "status": "accepted"}]
    tenders = {"cppp:1": {"tender_id": "cppp:1", "published_at": "2026-11-10T10:00", "status": "live"}}
    fs = A.check_terminated_no_retender(data(registry=r, tender_links=links, tenders=tenders))
    assert [f.entity_id for f in fs] == ["nhai-t1"]


def test_tender_coverage_package_and_portal():
    r = {x["id"]: x for x in [reg("nhai:A", status_key="approved_not_awarded", length_km=60),
                              reg("nhai:B", status_key="under_construction"),
                              reg("nhai:C", status_key="completed")]}
    links = [{"linker": "nhai_registry", "tender_id": "t1", "project_id": "nhai-b", "registry_id": "nhai:B",
              "status": "review"}]
    tenders = {f"gmrc:{i}": {"tender_id": f"gmrc:{i}", "source": "gmrc", "status": "live", "portal": "gmrc",
                             "org": "GMRC"} for i in range(10)}
    ps = [{"portal": "gmrc", "name": "GMRC", "status": "open", "tenders_total": 86, "tenders_selected": 86,
           "checked_at": "2026-11-25T11:00:00+00:00"}]
    fs = A.check_tender_coverage(data(registry=r, tender_links=links, tenders=tenders, portal_status=ps))
    got = {(f.entity_id, f.rule, f.severity) for f in fs}
    assert ("nhai-a", "no_tender", 40) in got
    assert ("portal:gmrc", "portal_shortfall") in {(f.entity_id, f.rule) for f in fs}
    assert not [f for f in fs if f.entity_id in ("nhai-b", "nhai-c")]


def test_geometry_counts_approximate_routes_as_drawn():
    r = {f"nhai:{i}": reg(f"nhai:{i}", has_geom=0, states=["Bihar"]) for i in range(12)}
    r["nhai:0"]["has_geom"] = 1
    approx = {"nhai:1": {"registry_id": "nhai:1", "method": "interpolated"}}
    fs = A.check_geometry(data(registry=r, approx_routes=approx))
    per = [f for f in fs if f.rule == "no_line"]
    assert len(per) == 10
    summary = next(f for f in fs if f.rule == "agency_state")
    assert summary.evidence["no_line"] == 10 and summary.evidence["records"] == 12


# ---------------------------------------------------------------------------
# source health
# ---------------------------------------------------------------------------

def test_source_health_stale_blocked_failed(tmp_path):
    (tmp_path / "daily-2026-11-24.log").write_text(
        "2026-11-24T06:40:00+05:30 crawl ok (900 s)\n2026-11-24T07:10:00+05:30 awards FAILED (exit 1, 30 s); see x\n")
    d = data(source_status=[{"source": "pib", "status": "works", "detail": "", "checked_at": "2026-11-25"},
                            {"source": "bse", "status": "blocked", "detail": "HTTP 403", "checked_at": "2026-11-25"}],
             fetch_stats={"pib": {"source": "pib", "fetches_30d": 40, "ok_30d": 40, "errors_30d": 0,
                                  "last_ok": "2026-11-10T01:00:00+00:00"}},
             new_rows={"documents:pib": 3},
             failed_steps=A.parse_daily_logs(tmp_path, TODAY))
    got = rules(A.check_source_health(d))
    assert ("source:pib", "stale") in got
    assert ("source:bse", "blocked") in got
    assert ("step:awards", "failed") in got


def test_metro_osm_is_as_fresh_as_its_local_extract():
    # the metro OpenStreetMap step reads an extract downloaded by hand about monthly: stale only past 40 days
    fresh = data(fetch_stats={"metro_osm": {"last_ok": "2026-11-01T21:21:32Z"}})
    assert ("source:metro_osm", "stale") not in rules(A.check_source_health(fresh))
    old = data(fetch_stats={"metro_osm": {"last_ok": "2026-10-01T21:21:32Z"}})
    assert ("source:metro_osm", "stale") in rules(A.check_source_health(old))


# ---------------------------------------------------------------------------
# NH coverage
# ---------------------------------------------------------------------------

NH_LIST = {
    "source": {"title": "Details of National Highways as on 31.03.2019", "url": "https://nhai.gov.in/nh.pdf",
               "as_of": "2019-03-31"},
    "nh": [{"number": "161", "km": 300.0, "states": [{"state": "Maharashtra", "km": 200.0},
                                                     {"state": "Telangana", "km": 100.0}]},
           {"number": "548B", "km": 573.0, "states": [{"state": "Maharashtra", "km": 500.0},
                                                      {"state": "Karnataka", "km": 73.0}]},
           {"number": "NE1", "km": 93.0, "states": [{"state": "Gujarat", "km": 93.0}]}],
    "supplement": {"title": "Annual Report 2024-25, Appendix-2", "url": "https://morth.gov.in/ar.pdf",
                   "as_of": "2024-12-31", "stated_total_nh": 3},
    "supplement_state": [{"state": "Maharashtra", "km": 750.0, "nh": ["161", "548B", "150C"]},
                         {"state": "Telangana", "km": 100.0, "nh": ["161"]},
                         {"state": "Karnataka", "km": 73.0, "nh": ["548B"]}],
}


def test_nh_coverage_missing_numbers_capped_km_and_field_gaps():
    r = {x["id"]: x for x in [
        reg("nhai:A", nh="161", states=["Maharashtra"], length_km=150),
        reg("nhai:B", nh="NH-161", states=["Maharashtra"], length_km=150),   # overlapping work: capped at 200
        reg("morth:1", agency="MoRTH", nh=None, states=["Telangana"], length_km=40, name="Repairs on NH-161", has_geom=0),
        reg("nhai:C", nh="TBD", states=["Karnataka"], length_km=10),
    ]}
    d = data(registry=r, nh_list=NH_LIST)
    s = A.nh_summary(d)
    assert s["official_total"] == 3 and s["missing"] == 2  # 548B and 150C (declared after 2019: no km)
    assert s["biggest_missing"][0]["nh"] == "548B"
    mh = next(x for x in s["per_state"] if x["state"] == "Maharashtra")
    assert mh["our_km"] == 300 and mh["capped_km"] == 200 and mh["capped_base_km"] == 700
    ts = next(x for x in s["per_state"] if x["state"] == "Telangana")
    assert ts["capped_km"] == 40 and ts["capped_km_with_line"] == 0  # from the name; no line drawn
    fs = A.check_nh_coverage(d)
    got = rules(fs)
    assert ("nh:548B", "nh_missing") in got and ("nh:150C", "nh_missing") in got
    assert ("agency:NHAI", "nh_field_missing") in got and ("agency:MoRTH", "nh_field_missing") in got
    assert ("nh:161", "nh_missing") not in got


def test_nh_coverage_without_list_says_so():
    fs = A.check_nh_coverage(data(registry={}))
    assert [f.rule for f in fs] == ["no_official_list"]


# ---------------------------------------------------------------------------
# merge + end to end (read-only)
# ---------------------------------------------------------------------------

def test_merge_keeps_one_finding_per_entity_and_check():
    a = A.Finding("c", "r1", "e", "project", "n", 60, "one", {"sources": [{"url": "u1"}]}, "s")
    b = A.Finding("c", "r2", "e", "project", "n", 70, "two", {"sources": [{"url": "u2"}]}, "s")
    other = A.Finding("c2", "r1", "e", "project", "n", 10, "x", {}, "s")
    out = A.merge([a, b, other])
    assert len(out) == 2
    m = out[0]
    assert m.severity == 75 and m.rules == ["r2", "r1"] and {s["url"] for s in m.evidence["sources"]} == {"u1", "u2"}


SCHEMA = """
CREATE TABLE registry_projects (id TEXT, agency TEXT, native_id TEXT, public_id TEXT, layer TEXT, name TEXT,
  package_name TEXT, length_km REAL, states TEXT, nh TEXT, status_key TEXT, status_raw TEXT,
  scheduled_completion_date TEXT, appointed_date TEXT, loa_date TEXT, physical_pct REAL, cost_cr REAL, contractor TEXT,
  source_updated_at TEXT, geometry TEXT, geom_points INTEGER, corridor TEXT, first_seen TEXT, last_seen TEXT,
  project_type TEXT, mode_key TEXT, centroid_lon REAL, centroid_lat REAL, attrs TEXT, present BOOLEAN);
CREATE TABLE enrich_events (id TEXT, entity_id TEXT, entity_kind TEXT, event_type TEXT, stage TEXT, event_date TEXT,
  date_kind TEXT, scope TEXT, section TEXT, title TEXT, source TEXT, source_url TEXT, publisher TEXT,
  confidence REAL, curated BOOLEAN, quote_verified BOOLEAN);
CREATE TABLE fetches (id TEXT, run_id TEXT, source TEXT, url TEXT, method TEXT, fetched_at TEXT, status INTEGER,
  content_type TEXT, bytes INTEGER, sha256 TEXT, path TEXT, error TEXT);
CREATE TABLE source_status (source TEXT, status TEXT, detail TEXT, checked_at TEXT);
"""


def test_end_to_end_run_is_read_only(tmp_path):
    db = tmp_path / "t.db"
    with sqlite3.connect(db) as c:
        c.executescript(SCHEMA)
        c.execute("INSERT INTO registry_projects (id, agency, native_id, public_id, layer, name, length_km, states, nh,"
                  " status_key, physical_pct, scheduled_completion_date, present, geometry) VALUES"
                  " ('nhai:N/01001/05007/GJ', 'NHAI', 'N/01001/05007/GJ', 'nhai-n-01001-05007-gj',"
                  " 'adv_upc_wise_alignments_wfs_layers', 'Pkg-31', 19.46, '[\"Gujarat\"]', 'NE-4',"
                  " 'under_construction', 100.0, '2023-05-18', 1, NULL)")
        c.execute("INSERT INTO enrich_events (id, entity_id, entity_kind, event_type, event_date, date_kind, scope,"
                  " source, source_url) VALUES ('e1', 'nhai-n-01001-05007-gj', 'project', 'inauguration',"
                  " '2026-05-20', 'actual', 'whole', 'curated', 'https://deshgujarat.com/x')")
        c.execute("INSERT INTO fetches VALUES ('f1', 'r', 'pib', 'https://pib.gov.in', 'GET',"
                  " '2026-11-25T01:00:00+00:00', 200, 'text/html', 10, 'x', NULL, NULL)")
        c.execute("INSERT INTO source_status VALUES ('pib', 'works', 'ok', '2026-11-25T01:00:00+00:00')")
    before = hashlib.sha256(db.read_bytes()).hexdigest()
    cfg = tmp_path / "config"
    cfg.mkdir()
    d = A.load(db, TODAY, config_dir=cfg, geo_dir=tmp_path / "geo", log_dir=tmp_path / "logs")
    findings, errors = A.run_checks(d)
    assert errors == {}
    jp, mp = A.write_reports(d, findings, errors, tmp_path / "audit")
    assert hashlib.sha256(db.read_bytes()).hexdigest() == before
    doc = json.loads(jp.read_text())
    assert doc["date"] == "2026-11-25" and doc["counts"]["status_freshness"] == 1
    top = doc["findings"][0]
    assert top["entity_id"] == "nhai-n-01001-05007-gj" and top["check"] == "status_freshness"
    assert {"check", "rule", "rules", "entity_id", "name", "severity", "evidence", "next_step"} <= set(top)
    md = mp.read_text()
    assert "## Top 50 by severity" in md and "nhai-n-01001-05007-gj" in md
    assert any("skipped query" in n for n in doc["load_notes"])  # tables this DB does not have are skipped
    with pytest.raises(sqlite3.OperationalError):
        with A.connect_ro(db) as c:
            c.execute("DELETE FROM fetches")


def test_tolling_vs_status_flags_without_changing_status():
    """A fee plaza on a package shown as being built is a flag whose weight depends on what the package is."""
    new = reg("nhai:NEW", public_id="nhai-new", name="6L access controlled Greenfield highway Pkg-16", physical_pct=97.0)
    widen = reg("nhai:WIDE", public_id="nhai-wide", name="Six laning of Surat - Dahisar section", physical_pct=60.0)
    plain_ = reg("nhai:PLAIN", public_id="nhai-plain", name="Bareilly - Sitapur section", physical_pct=40.0)
    done = reg("nhai:DONE", public_id="nhai-done", status_key="completed", name="Greenfield expressway Pkg-1")

    def ev(pub, plaza, conf=0.9):
        return {"entity_id": pub, "entity_kind": "project", "event_type": "tolling", "event_date": "2026-07-07",
                "date_kind": "reported", "scope": "whole", "source": "ihmcl", "confidence": conf,
                "title": f"Fee plaza listed on this stretch: {plaza}",
                "source_url": "https://ihmcl.co.in/wp-content/uploads/2026/07/NH-Fee-Plazas-5.pdf"}
    events = [ev("nhai-new", "Chechat Toll Plaza"), ev("nhai-wide", "Boriach Toll Plaza"),
              ev("nhai-plain", "Maigalganj", conf=0.6), ev("nhai-done", "Somewhere")]
    d = data(registry={x["id"]: x for x in (new, widen, plain_, done)}, events=events)
    fs = {f.entity_id: f for f in A.check_tolling_vs_status(d)}
    assert set(fs) == {"nhai-new", "nhai-wide", "nhai-plain"}  # a completed package with a plaza is as expected
    assert (fs["nhai-new"].rule, fs["nhai-new"].severity) == ("tolled_new_road", 80)  # 70 + 10 (>= 90 % built)
    assert (fs["nhai-wide"].rule, fs["nhai-wide"].severity) == ("tolled_widening", 25)  # the old road stays tolled
    assert (fs["nhai-plain"].rule, fs["nhai-plain"].severity) == ("tolled_not_open", 35)  # 50 - 15 (weak link)
    assert "Chechat Toll Plaza" in fs["nhai-new"].summary and fs["nhai-new"].evidence["status"] == "under_construction"
    assert all(x["status_key"] == "under_construction" for x in (new, widen, plain_))  # nothing was changed
    assert ("tolling_vs_status", A.check_tolling_vs_status) in A.CHECKS
    # the opening check does not read tolling events: they are not openings
    assert not A.check_status_freshness(d)


# ---------------------------------------------------------------------------
# held_doc_newer_than_status
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("text, done", [
    ("In WDFC, 1404 RKm out of total 1506 RKm has been completed and commissioned.", True),
    ("Both the DFCs i.e. Eastern DFC (1337 Km) and Western DFC (1506 Km) have been completed and commissioned.", True),
    ("PM inaugurates Namo Bharat RRTS and dedicates Delhi–Meerut Namo Bharat Corridor to the Nation", True),
    ("Phase-I in Kochi from Aluva to Petta is fully operational.", True),
    ("(a) whether the Western Dedicated Freight Corridor has been commissioned and if so, the details thereof;", False),
    ("The corridor is targeted to be commissioned by December 2027.", False),
    ("The line has not been commissioned.", False),
    ("In the Rishikesh-Karnaprayag new line, tunnel excavation of 94 % has been completed.", False),
    ("The narrow gauge railway line was constructed in 1916-17 and was operational till 2019.", False),
    ("The balance work on WDFC from Vaitarna-JNPT section (102 Rkm) has been taken up.", False),
    # a service feature launched on a running line, and a country-wide count, say nothing about a line opening
    ("Minister inaugurates the Driverless Train Operations on the Pink Line of the Delhi Metro", False),
    ("At present, metro projects with a total length of 370 kms are operational in 8 cities viz., Delhi (217 kms), "
     "Jaipur-9.00 kms and Gurugram (Rapid Metro-1.60 km).", False),
    ("Delhi Meerut RRTS) are operational in 25 different cities.", False),
    ("At present, metro rail is operational across 18 cities of the country namely Delhi, Noida and Gurugram.", False),
    ("Namo Bharat Regional Rapid Transit System) are operational in 25", False),
    ("The Delhi-Ghaziabad-Meerut Namo Bharat RRTS corridor is fully operational since February, 2026.", True),
])
def test_says_done(text, done):
    assert A.says_done(text) is done


def test_completion_sentences_skip_the_question_of_a_parliament_answer():
    body = ("(a) whether the Western DFC has been commissioned;\nANSWER\nThe work on EDFC has been completed and commissioned. "
            "In WDFC, 1404 RKm out of total 1506 RKm has been completed and commissioned.")
    assert A.completion_sentences("Lok Sabha Q.1: Dedicated Freight Corridor", body, answer_only=True) == [
        "The work on EDFC has been completed and commissioned.",
        "In WDFC, 1404 RKm out of total 1506 RKm has been completed and commissioned."]


def test_completion_sentences_join_the_wrapped_lines_of_a_pdf_answer():
    body = ("(a) whether the line has been commissioned;\nANSWER\n(a) to (c): Details are as below: \n(iii) New Garia - Belaghata - Dum "
            "Dum Airport (32 km): New Garia - \nBelaghata (9.8 km) has been \ncommissioned and balance work from Belaghata to Dum Dum "
            "\nAirport (22.2 km) has been taken up. \n \n(d): The corridor is targeted to be \ncommissioned by December 2027.")
    # line by line no sentence is whole: 'has been' and 'commissioned' stand on different lines
    assert A.completion_sentences("Q", body, answer_only=True) == []
    got = A.completion_sentences("Q", body, answer_only=True, wrapped=True)
    assert len(got) == 1 and "New Garia - Belaghata (9.8 km) has been commissioned and balance work" in got[0]


def _claim(layer, date_, text, title="Lok Sabha 18 Unstarred Q.2903: Dedicated Freight Corridor", doc="d1"):
    return {"layer": layer, "doc_id": doc, "source": "rail_sansad" if layer == "rail_registry" else "metro_pib",
            "url": f"https://example.gov.in/{doc}", "title": title, "date": date_, "text": text}


def test_held_doc_newer_than_status_rail():
    registry = {
        "dfc:w": reg("dfc:w", agency="dfc", layer="rail_registry", status_key="partly_commissioned",
                     name="Western Dedicated Freight Corridor (JNPT–Dadri)"),
        "dfc:e": reg("dfc:e", agency="dfc", layer="rail_registry", status_key="commissioned",
                     name="Eastern Dedicated Freight Corridor (Ludhiana–Sonnagar)"),
        "rail:kb": reg("rail:kb", agency="rail", layer="rail_registry", status_key="not_published",
                       name="Khurda Road-Bolangir New Line"),
        "rail:sh": reg("rail:sh", agency="rail", layer="rail_registry", status_key="under_construction",
                       name="Sakri – Hasanpur new line"),
        "NHAI:1": reg("NHAI:1"),
    }
    refs = {"dfc:w": {"as_of": "2024-02-09", "url": "https://pib.example/1", "flagship": "dfc:w",
                      "aliases": ["WDFC", "Western DFC", "Western Dedicated Freight Corridor"]},
            "dfc:e": {"as_of": "2024-02-09", "flagship": "dfc:e", "aliases": ["EDFC", "Eastern DFC"]},
            "rail:kb": {"as_of": None, "aliases": ["Khurda Road – Bolangir new line"]},
            "rail:sh": {"as_of": "2026-07-22", "aliases": []}}
    claims = [
        _claim("rail_registry", "2026-04-01", "In WDFC, 1404 RKm out of total 1506 RKm has been completed and commissioned.", doc="q6170"),
        _claim("rail_registry", "2026-08-05", "Both the DFCs i.e. Eastern DFC (1337 Km) and Western DFC (1506 Km) have been "
                                              "completed and commissioned.", doc="q2903"),
        _claim("rail_registry", "2023-12-13", "1176 KM out of 1506 KM of WDFC has been completed.", doc="old"),  # not newer
        _claim("rail_registry", "2022-03-30", "So far, 105 km length (Khurda Road to Nuagaon (90 km) and Bolangir to "
                                              "Bichhupali (15 km)) of the project has been commissioned.", doc="q392"),
        _claim("rail_registry", "2026-03-25", "Sakri – Hasanpur new line has been commissioned.", doc="early"),  # before the status date
        _claim("rail_registry", "2026-08-12", "Sakri – Nirmali gauge conversion has been commissioned.", doc="other"),  # another work
    ]
    fs = A.check_held_doc_newer_than_status(data(registry=registry, status_refs=refs, held_claims=claims))
    assert rules(fs) == {("dfc-w", "newer_completion_doc"), ("rail-kb", "undated_status_completion_doc")}
    w = next(f for f in fs if f.entity_id == "dfc-w")
    assert w.evidence["status_as_of"] == "2024-02-09" and w.evidence["newest_doc_date"] == "2026-08-05"
    assert w.evidence["documents"] == 2 and w.severity > next(f for f in fs if f.entity_id == "rail-kb").severity
    assert "has been completed and commissioned" in w.evidence["newer_documents"][1]["quotes"][0]


def test_held_doc_newer_than_status_metro_needs_the_lines_own_system():
    from infra_tracker.sources import metro_catalogue
    cat = metro_catalogue.cached()
    line = next(l for l in cat.lines.values() if l.id == "nagpur-orange-line")
    rid = line.registry_id(cat)
    registry = {rid: reg(rid, agency="metro", layer="metro_catalogue", status_key="partly_open", name=line.name,
                         native_id=line.id)}
    refs = {rid: {"as_of": "2019-03-07", "line_id": line.id, "aliases": []}}
    bhopal = _claim("metro_catalogue", "2025-12-20", "The first phase of the Bhopal Metro, the Orange Line Priority Corridor, "
                    "was inaugurated today.", title="PM inaugurates Bhopal Metro", doc="bhopal")
    nagpur = _claim("metro_catalogue", "2022-12-11", "The Orange Line of Nagpur Metro has been dedicated to the nation.",
                    title="PM dedicates Nagpur Metro Phase I to the Nation", doc="nagpur")
    d = data(registry=registry, status_refs=refs, held_claims=[bhopal], metro_catalogue=cat)
    assert A.check_held_doc_newer_than_status(d) == []
    d = data(registry=registry, status_refs=refs, held_claims=[bhopal, nagpur], metro_catalogue=cat)
    fs = A.check_held_doc_newer_than_status(d)
    assert [(f.entity_kind, f.rule, f.evidence["newest_doc_date"]) for f in fs] == [("metro_line", "newer_completion_doc", "2022-12-11")]


def test_held_doc_newer_than_status_reads_tables_of_commissioned_stretches():
    """Purple Line (Bengaluru) was shown 'partly open as of 05-Feb-2024' while Lok Sabha Q.496 of 28-Nov-2024 listed
    every commissioned stretch up to both ends: the completion word is in the table's heading ('Date of Commission'),
    the rows name the line only by its stations, so no sentence qualified and the check stayed silent."""
    from infra_tracker.sources import metro_catalogue
    cat = metro_catalogue.cached()
    body = ("(a) the final opening of all the operational reaches;\nANSWER\n(a) Phase II is partially operational in Bengaluru "
            "city. Details are as under: \nPhase Stretch Scheduled \nCompletion \nDate \nDate of \nCommission \nLength in \n(Km) \n"
            "Bangalore \nMetro \nPhase II – \n72 km \nKR Pura to Whitefield 25.03.2023 13.71 \nKrishnarajapura to \nBaiyappanahalli, \n"
            "09.10.2023 2.1 \nKengeri to Challaghatta, 09.10.2023 2.05 \nNagasandra to Madavara 07.11.2024 3.14 \nTotal 34.65 \n*****")
    rows = A.commissioned_table_rows(body)
    assert [r["ends"] for r in rows] == [["KR Pura", "Whitefield"], ["Krishnarajapura", "Baiyappanahalli"],
                                         ["Kengeri", "Challaghatta"], ["Nagasandra", "Madavara"]]
    # why the check missed it: the only sentence with a completion word names no line
    assert not any(metro_catalogue.line_mentioned(cat, "bmrcl-purple-line", t)
                   for t in A.completion_sentences("Q", body, answer_only=True, wrapped=True))
    numbered = ("DETAILS OF METRO RAIL PROJECTS OPERATIONALISED IN LAST 5 YEARS \nSL YEAR METRO RAIL \nPROJECT \nSTRETCH LENGTH \n"
                "(IN KM) \n1.  2023-24 Bangalore Metro Krishnarajapura to Baiyappanahalli, 2.1 \n2.  Kengeri to Challaghatta, 2.05 \n")
    assert [r["ends"][1] for r in A.commissioned_table_rows(numbered)] == ["Baiyappanahalli", "Challaghatta"]
    title = "Lok Sabha 18 Unstarred Q.496: Status of Bengaluru Metro Project"
    claims = [{**_claim("metro_catalogue", "2024-11-28", r["text"], title=title, doc="q496"), "ends": r["ends"]} for r in rows]
    registry, refs = {}, {}
    for lid, as_of in (("bmrcl-purple-line", "2024-02-05"), ("bmrcl-green-line", "2024-11-28"), ("bmrcl-pink-line", "2024-02-05")):
        rid = cat.lines[lid].registry_id(cat)
        registry[rid] = reg(rid, agency="metro", layer="metro_catalogue", status_key="partly_open", name=cat.lines[lid].name,
                            native_id=lid)
        refs[rid] = {"as_of": as_of, "line_id": lid, "aliases": []}
    fs = A.check_held_doc_newer_than_status(data(registry=registry, status_refs=refs, held_claims=claims, metro_catalogue=cat))
    # the Purple Line only: the Green Line's status is as new as the answer, the Pink Line is on no row
    assert [(f.entity_id, f.rule, f.evidence["newest_doc_date"]) for f in fs] == [
        ("metro-bmrcl-purple-line", "newer_completion_doc", "2024-11-28")]
    assert "KR Pura to Whitefield 25.03.2023" in fs[0].evidence["newer_documents"][0]["quotes"][0]


def test_portal_under_maintenance():
    """A portal on its maintenance notice is one source-health finding; its orgs, last seen on its last good read,
    still count for the shortfall check (the maintenance run saw no org list at all)."""
    ps = [{"portal": "rj", "name": "Rajasthan eProcurement", "status": "maintenance", "app_url": "https://x/app",
           "reason": "portal under maintenance: redirects to its maintenance notice (/Announcement.html)",
           "checked_at": "2026-12-03T01:00:00+00:00", "last_ok_at": "2026-11-28T01:03:00+00:00"}]
    fs = [f for f in A.check_source_health(data(portal_status=ps)) if f.entity_id == "portal:rj"]
    assert [(f.rule, f.evidence["last_ok_at"]) for f in fs] == [("maintenance", "2026-11-28T01:03:00+00:00")]
    orgs = [{"portal": "rj", "org": "PWD", "decision": "include", "tender_count": 40, "kept": 40,
             "last_seen": "2026-11-28"}]
    fs = A.check_tender_coverage(data(portal_status=ps, portal_orgs=orgs))
    assert [f.rule for f in fs] == ["org_shortfall"]


def test_status_freshness_leaves_out_records_whose_page_already_leads_with_it():
    """A record whose page already leads with a firm opening or completion is not a finding; the audit says which
    records it left out. A weak link still is one."""
    shown = reg("morth:1", agency="MoRTH", public_id="morth-1", status_key="not_published")
    weak = reg("morth:2", agency="MoRTH", public_id="morth-2", status_key="not_published")
    ev = [{"entity_id": "morth-1", "entity_kind": "project", "event_type": "completion", "event_date": "2022-12-27",
           "date_kind": "actual", "scope": "whole", "source": "curated", "curated": 1, "confidence": 0.95,
           "source_url": "https://sansad.in/getFile/lsapps/loksabhaquestions/annex/184/AU2388.pdf"},
          {"entity_id": "morth-2", "entity_kind": "project", "event_type": "completion", "event_date": "2022-12-01",
           "date_kind": "actual", "scope": "whole", "source": "sansad", "curated": 0, "confidence": 0.6,
           "source_url": "https://sansad.in/getFile/lsapps/loksabhaquestions/annex/188/AU2058.pdf"}]
    d = data(registry={x["id"]: x for x in (shown, weak)}, events=ev)
    fs = A.check_status_freshness(d)
    assert [(f.entity_id, f.rule) for f in fs] == [("morth-2", "opened_evidence")]
    assert d.skipped["status_freshness"] == ["morth-1"]
    # an overdue package whose corridor-wide inauguration is recorded on it (curated) is left out too
    pkg = reg("nhai:P2", public_id="nhai-p2", physical_pct=99.0, sched="2024-09-02")
    ev2 = [{"entity_id": "nhai-p2", "entity_kind": "project", "event_type": "inauguration", "event_date": "2026-04-14",
            "date_kind": "actual", "scope": "whole", "source": "curated", "curated": 1, "confidence": 0.95,
            "source_url": "https://www.pib.gov.in/PressReleasePage.aspx?PRID=2251855"}]
    assert A.check_status_freshness(data(registry={pkg["id"]: pkg}, events=ev2)) == []


def test_rail_late_basis():
    def rail(rid, target, loa=None, st="under_construction"):
        return {"id": rid, "public_id": rid.replace(":", "-"), "layer": "rail_registry", "agency": "rail", "name": rid,
                "status_key": st, "scheduled_completion_date": target, "loa_date": loa, "states": []}
    def fact(rid, field, value, source="mospi_flash", as_of="2026-10"):
        return {"project_key": rid, "field": field, "value": json.dumps(value), "as_of": as_of, "source": source,
                "source_url": "https://x"}
    reg = {r["id"]: r for r in (rail("rail:a", "2015-03", "2006-04"), rail("rail:b", "2022-03", "2018-02"),
                                rail("rail:c", "2033-07", "2018-02"), rail("rail:d", "2021-01", "2022-05"),
                                rail("rail:e", "2015-03", "2016-04"))}
    facts = [fact("rail:a", "report_date_set_aside", {"revised": "2015-03", "why": "before_start"}),
             fact("rail:b", "target_completion", {"date": "2022-03", "basis": "fy_end"}, "rail_pib", "2018-02-20"),
             fact("rail:b", "target_completion", {"date": "2033-07", "basis": "report"}),
             fact("rail:c", "target_completion", {"date": "2022-03", "basis": "fy_end"}, "rail_pib", "2018-02-20"),
             fact("rail:c", "target_completion", {"date": "2033-07", "basis": "report"}),
             # the code before 06-Dec-2026: no set-aside fact; a target before the approval
             fact("rail:e", "target_completion", {"date": "2022-12", "basis": "original"}, as_of="2013-11"),
             fact("rail:e", "target_completion", {"date": "2015-03", "basis": "report"})]
    got = rules(A.check_rail_late_basis(data(registry=reg, rail_facts=facts)))
    assert got == {("rail-a", "impossible_target"), ("rail-b", "target_not_newest"), ("rail-d", "impossible_target"),
                   ("rail-e", "impossible_target")}


def test_rail_duplicates():
    def rail(rid, name, kind, km, st):
        return {"id": rid, "public_id": rid.replace(":", "-"), "layer": "rail_registry", "agency": "rail", "name": name,
                "project_type": kind, "length_km": km, "status_key": st, "states": []}
    reg = {r["id"]: r for r in (
        rail("rail:ir-trivandrum-kanyakumari-doubling", "Trivandrum – Kanyakumari Doubling", "doubling", 87, "under_construction"),
        rail("rail:ir-thiruvananthapuram-kanyakumari-doubling", "Thiruvananthapuram – Kanyakumari doubling", "doubling", 86.6,
             "under_construction"),
        rail("rail:ir-ramganjmandi-bhopal-new-line", "Ramganjmandi – Bhopal New Line", "new_line", 189, "under_construction"),
        rail("rail:ir-ramganjmandi-bhopal-new-line-277km", "Ramganjmandi – Bhopal New Line", "new_line", 277,
             "partly_commissioned"))}
    got = rules(A.check_rail_duplicates(data(registry=reg)))
    assert got == {("rail-ir-trivandrum-kanyakumari-doubling", "same_work_two_pages")}


# ---------------------------------------------------------------------------
# metro running length vs the official city-wise figure
# ---------------------------------------------------------------------------

def _mline(rid, system, status, open_km, basis="length", opened=None):
    return {"id": f"metro:{rid}", "public_id": f"metro-{rid}", "name": rid, "status_key": status, "length_km": None,
            "system": system, "city": system, "open_km": open_km, "open_basis": basis, "opened": opened or []}


def _official(system, km, day, url="https://sansad.in/q1054.pdf"):
    return {"subject": f"system:{system}", "field": "operational_km", "value": json.dumps({"number": km}),
            "as_of": day, "source": "sansad", "tier": "official", "source_url": url, "verified": 1}


def test_metro_open_km_against_the_official_city_figure():
    lines = [
        # Hyderabad: three running lines, one counted short -> below the official 69 km
        _mline("hmrl-red-line", "hyderabad-metro", "partly_open", 16.0, "sections"),
        _mline("hmrl-blue-line", "hyderabad-metro", "fully_open", 29.0),
        _mline("hmrl-green-line", "hyderabad-metro", "fully_open", 11.2),
        # Delhi & NCR is one official row: Noida and Rapid Metro count in it; a line with no figure is listed
        _mline("dmrc-yellow-line", "delhi-metro", "fully_open", 380.0),
        _mline("nmrc-aqua-line", "noida-metro", "fully_open", 30.0),
        _mline("dmrc-blue-line", "delhi-metro", "partly_open", None, None),
        # Bengaluru: 7.5 km opened after the official figure's date: within, not above
        _mline("bmrcl-purple-line", "namma-metro", "fully_open", 96.1),
        _mline("bmrcl-pink-line", "namma-metro", "partly_open", 7.5, "sections",
               opened=[{"date": "2026-11-13", "km": None}]),
        # Kolkata: a city total filed under one line, far above the official figure
        _mline("kolkata-purple-line", "kolkata-metro", "partly_open", 120.0, "figure"),
    ]
    facts = [_official("hyderabad-metro", 69, "2026-02-05"), _official("hyderabad-metro", 30, "2017-11-28"),
             _official("delhi-metro", 395.81, "2026-02-05"), _official("namma-metro", 96.1, "2026-02-05"),
             _official("kolkata-metro", 72.98, "2026-02-05"),
             {**_official("chennai-metro", 54.24, "2026-02-05"), "verified": 0}]  # an unverified figure is not used
    d = data(metro_lines={l["id"]: l for l in lines}, metro_facts=facts)
    table = {r["system"]: r for r in A.metro_open_table(d)}
    assert table["hyderabad-metro"]["official_km"] == 69 and table["hyderabad-metro"]["within"] is False
    assert table["delhi-metro"]["ours_km"] == 410.0 and table["delhi-metro"]["within"] is True
    assert set(table["delhi-metro"]["covers"]) == {"delhi-metro", "noida-metro"}
    assert table["namma-metro"]["opened_since_km"] == 7.5 and table["namma-metro"]["within"] is True
    assert "chennai-metro" not in table
    got = rules(A.check_metro_open_km(d))
    assert ("metro-city-hyderabad-metro", "below_official") in got
    assert ("metro-city-kolkata-metro", "above_official") in got
    assert ("metro-dmrc-blue-line", "open_length_unknown") in got
    assert not any(e.startswith("metro-city-delhi") or e.startswith("metro-city-namma") for e, _ in got)


def test_metro_opening_reported_but_not_recorded():
    from infra_tracker.sources import metro_catalogue as mc

    lines = [_mline("pmrcl-blue-line", "patna-metro", "partly_open", 3.0, "figure",
                    opened=[{"date": "2025-10-06", "km": 3.0}])]
    docs = [{"id": "a", "source": "metro_news", "url": "https://www.aninews.in/a", "published_at": "2026-07-02T01:46",
             "title": "Bihar CM Samrat Choudhary inaugurates extension of Patna Metro services to Malahipakdi"},
            {"id": "b", "source": "metro_news", "url": "https://www.dailypioneer.com/b", "published_at": "2026-07-01T17:00",
             "title": "Bihar CM Samrat Choudhary inaugurates Patna metro extension to Malahi Pakdi"}]
    d = data(metro_lines={l["id"]: l for l in lines}, metro_open_docs=docs, metro_catalogue=mc.load())
    assert ("metro-city-patna-metro", "opening_not_recorded") in rules(A.check_metro_open_km(d))
    # once the opening is recorded, nothing to report
    lines[0]["opened"].append({"date": "2026-07-02", "km": None})
    d = data(metro_lines={l["id"]: l for l in lines}, metro_open_docs=docs, metro_catalogue=mc.load())
    assert ("metro-city-patna-metro", "opening_not_recorded") not in rules(A.check_metro_open_km(d))
    # plans, trials and follow-up stories are not openings
    for t in ("Patna metro to open to Malahi Pakri by July", "Patna metro trial run on Malahi Pakri stretch",
              "Patna Metro ridership doubles after extension opens"):
        assert not (A.METRO_OPENING_TITLE.search(t) and not A.METRO_NOT_OPENING.search(t))
