"""State-built expressways: parsers (saved UPEIDA pages / progress reports), guards, status mapping, cost lineage,
registry versioning and the standalone export (all offline)."""

from __future__ import annotations

import json
from datetime import date

import pytest

from infra_tracker import db
from infra_tracker.sources import state_expressway_common as sc
from infra_tracker.sources import state_expressway_parse as sp
from infra_tracker.sources import state_expressway_registry as sr

from conftest import FIX, fixture_text

BUNDELKHAND = "https://upeida.up.gov.in/en/page/bundelkhand-expressway"


# ---------------------------------------------------------------------------
# guards
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("url,title,land", [
    ("https://upeida.up.gov.in/downloadmedia/siteContent/202108021713556006Ganga%20Expressway%20land.pdf", "", True),
    ("https://upeida.up.gov.in/en/page/land-acquisition-details-of-purvanchal-expressway", "", True),
    ("https://upeida.up.gov.in/hi/article/the-purvanchal-expressway", "Land Acquisition Details of Purvanchal Expressway", True),
    ("https://upeida.up.gov.in/en/article/allotment-of-plot", "", True),
    ("https://x.gov.in/khasra/123.pdf", "", True),
    ("https://upeida.up.gov.in/downloadmedia/siteContent/202108311430071978Ganga%20Exp%20LS.pdf", "", True),
    ("https://upeida.up.gov.in/downloadmedia/siteContent/202604271802004244Ganga%20Pdf.pdf",
     "Progress Report of Ganga Expressway", False),
    ("https://upeida.up.gov.in/en/page/ganga-expressway", "", False),
])
def test_land_material_is_never_fetched(url, title, land):
    assert sc.is_land_material(url, title) is land


def test_redact_removes_contacts_and_the_name_next_to_them():
    footer = ('For any query regarding this website, please contact the "Web Information Manager" Shri Test Person , '
              'Contact No.: +91-522-0000001, +91-522-0000002 Email ID: someone[at]example[dot]gov[dot]in. '
              'Toll free 18001234567, CUG No. 9876543210.')
    clean, n = sc.redact(footer)
    assert n >= 5
    for bad in ("Test Person", "0000001", "[at]", "18001234567", "9876543210"):
        assert bad not in clean
    assert "Web Information Manager" in clean
    assert sc.redact("Rs. 22,494.66 crore for 340.824 KM, 27-04-2026")[1] == 0  # amounts, lengths, dates survive


def test_alias_matching_with_exclusions():
    cfg = sc.load_config()
    by = {e["id"]: e for e in sc.expressways(cfg)}
    assert sc.names_expressway("PM lays the foundation stone of Ganga Expressway in Shahjahanpur", by["ganga-expressway"])
    assert not sc.names_expressway("Link Expressway from Jewar Airport to Ganga Expressway via Bulandshahr", by["ganga-expressway"])
    assert sc.names_expressway("PM inaugurates Maharashtra Samriddhi Mahamarg, Nagpur", by["samruddhi-mahamarg"])
    assert not sc.names_expressway("DND-KMP Expressway works", by["kmp-expressway"])


def test_config_ids_and_agencies_are_consistent():
    cfg = sc.load_config()
    ags = sc.agencies(cfg)
    for e in sc.expressways(cfg):
        assert e["agency"] in ags
        assert sc.public_id(sc.registry_id(e["agency"], e["id"])).startswith(e["agency"].lower() + "-")
        for u in e.get("pages") or []:
            assert not sc.is_land_material(u), u  # a configured page must never be land material


# ---------------------------------------------------------------------------
# parsers
# ---------------------------------------------------------------------------

def test_parse_upeida_page_rows_and_facts():
    page = sp.parse_page(fixture_text("sx_upeida_bundelkhand.html"), BUNDELKHAND)
    assert page["title"].startswith("Bundelkhand")
    kinds = {r["kind"] for r in page["rows"]}
    assert "land" in kinds and "progress_report" in kinds
    pr = [r for r in page["rows"] if r["kind"] == "progress_report"]
    assert any(r["href"].startswith("https://upeida.up.gov.in/downloadmedia/") and r["date"] == "2022-07-13" for r in pr)
    facts = sp.page_facts(page["text"], page["title"])
    by = {}
    for f in facts:
        by.setdefault(f["field"], []).append(f)
    assert by["length_km"][0]["value"] == 296.07
    assert "Chitrakoot" in by["districts"][0]["value"] and len(by["districts"][0]["value"]) == 7
    assert by["opened"][0]["value"] == "2022-07-16"
    assert by["lanes"][0]["value"] == 4
    assert by["mode"][0]["value"] == "EPC"
    pk = by["packages"][0]["value"]
    assert len(pk) == 6
    assert pk[0]["cost_cr"] == 1268.6 and pk[0]["km"] == 50.49 and "Apco" in pk[0]["party"]
    assert round(sum(p["cost_cr"] for p in pk), 2) == 7766.81
    for f in facts:  # every value is read from words that are on the page
        assert sc.quote_in(f["quote"][:300], page["text"]), f


def test_parse_gorakhpur_cost_land_and_prose_packages():
    page = sp.parse_page(fixture_text("sx_upeida_gorakhpur_link.html"), "https://upeida.up.gov.in/en/page/gorakhpur-link-expressway")
    facts = sp.page_facts(page["text"], page["title"])
    cost = next(f for f in facts if f["field"] == "cost")
    assert cost["value"]["cost_cr"] == 7283.28 and cost["value"]["land"] == "included" and cost["value"]["kind"] == "sanctioned"
    assert next(f for f in facts if f["field"] == "work_start")["value"] == "2020-02-10"
    assert next(f for f in facts if f["field"] == "opened")["value"] == "2025-06-20"
    pk = next(f for f in facts if f["field"] == "packages")["value"]
    assert [p["no"] for p in pk] == ["1", "2"] and "APCO" in pk[0]["party"]


def test_cost_land_treatment_and_deadline_sentences():
    text = ("Total Cost of Project: Rs.11526.73 crores (excluding cost of land)\n"
            "Project Cost – Rs. 22,494.66 crore (Including the cost of land).\n"
            "The project has to be completed in 36 months and the deadline is October 2021.\n"
            "The cost of this prestigious project is approx. of INR. 2500 crore.")
    fs = [f for f in sp.page_facts(text) if f["field"] in ("cost", "scheduled_completion")]
    costs = [f["value"] for f in fs if f["field"] == "cost"]
    assert {(c["cost_cr"], c["land"], c["approx"]) for c in costs} == {(11526.73, "excluded", False), (22494.66, "included", False),
                                                                      (2500.0, None, True)}
    assert next(f for f in fs if f["field"] == "scheduled_completion")["value"] == "2021-10"


def test_concession_table():
    text = ("| S.No. | Group | Name of Selected Bidders quoting Lowest Grant | Amount of Grant (Rs. in Crores) |\n"
            "| 1 | Group-I | M/s IRB Infrastructure Developers Ltd. | 1746.00 |\n"
            "| 2 | Group-II | M/s Adani Enterprises Ltd. | 1720.00 |\n"
            "| Amount of Total Grant | 3466.00 |")
    f = sp.package_tables(text)[0]
    assert f["field"] == "concessions" and [p["grant_cr"] for p in f["value"]] == [1746.0, 1720.0]
    assert sp.package_key("Group-II") == "group-2" and sp.package_key("package-3") == "package-3"


def test_progress_pdf_text_and_quad_date():
    from infra_tracker.sources.state_expressway_agency import pdf_text
    t = pdf_text((FIX / "sx_upeida_progress_purvanchal.pdf").read_bytes())
    p = sp.parse_progress_pdf(t)
    assert p["overall_pct"] == 100.0 and p["as_of"] == "2021-11-15" and p["structures_total"] == 934
    g = sp.parse_progress_pdf(fixture_text("sx_upeida_progress_gorakhpur.txt"))
    assert g["overall_pct"] == 98.0 and g["as_of"] == "2025-01-07" and g["items"]["wmm"] == 99.0
    assert sp._quad_date("13 13 13 13----07 07 07 07----20 20 20 2022 2222 22") == "2022-07-13"
    assert sp.parse_progress_pdf("no progress table here") is None


@pytest.mark.parametrize("title,event", [
    ("PM inaugurates Purvanchal Expressway", "opened"),
    ("PM to visit UP on 16th November and inaugurate Purvanchal Expressway", None),
    ("English rendering of PM’s address at inauguration of Purvanchal Expressway", None),
    ("PM lays the foundation stone of Ganga Expressway in Shahjahanpur, Uttar Pradesh", "foundation_stone"),
    ("Prime Minister to lay foundation stone for the Bundelkhand Expressway on 29th February, 2020", None),
    ("Prime Minister lauds Maharashtra NDA Government on inauguration of Hinduhrudaysamrat Balasaheb Thackeray "
     "Maharashtra Samruddhi Mahamarg", "opened"),
    ("IAF Landing Operations on Agra-Lucknow Expressway", None),
    ("English rendering of PM’s address at laying the foundation stone of Ganga Expressway in Shahjahanpur", None),
])
def test_pib_title_events(title, event):
    assert sp.pib_title_event(title) == event


def test_pib_facts_scope_cost_and_length():
    fs = sp.pib_facts("PM inaugurates Maharashtra Samriddhi Mahamarg, Nagpur",
                      "The Prime Minister inaugurated Phase - I of the Mahamarg today, which covers a distance of 520 "
                      "kilometres. The 701 Km expressway - being built at a cost of about Rs 55,000 crore - is one of India's "
                      "longest.", "2022-12-11")
    opened = next(f for f in fs if f["field"] == "opened")
    assert opened["scope"] == "section" and opened["section"] == "Phase I, 520 km"
    cost = next(f for f in fs if f["field"] == "cost")
    assert cost["value"]["cost_cr"] == 55000.0 and cost["value"]["approx"] is True
    assert next(f for f in fs if f["field"] == "length_km")["value"] == 701.0
    assert not [f for f in sp.pib_facts("IAF Landing Operations on Agra-Lucknow Expressway",
                                        "landing operations on the Lucknow-Agra Expressway, about 60 km from Lucknow", None)
                if f["field"] == "length_km"]


# ---------------------------------------------------------------------------
# status mapping and cost lineage
# ---------------------------------------------------------------------------

def _f(field, value, tier="agency", as_of=None, **data):
    return {"project_key": "upeida:x", "field": field, "value": value, "quote": "q", "as_of": as_of, "tier": tier,
            "source": {"agency": "sx_agency", "pib": "pib", "news": "news", "dipr": "sx_dipr", "curated": "curated"}[tier],
            "url": "https://x", "doc_title": "t", "doc_id": None, "confidence": 0.9, "data": data, "quote_verified": True}


@pytest.mark.parametrize("facts,status,stage", [
    ([_f("opened", "2022-07-16"), _f("progress", {"pct": 100.0}, as_of="2022-07-13")], "completed", "open"),
    ([_f("opened", "2026-04-29", tier="pib"), _f("progress", {"pct": 98.0}, as_of="2026-04-27")], "open_to_traffic", "open"),
    ([_f("status_hint", "completed")], "completed", "open"),
    ([_f("progress", {"pct": 62.0}, as_of="2026-01-01")], "under_construction", "construction"),
    ([_f("work_start", "2020-02-10")], "under_construction", "construction"),
    ([_f("opened", "2022-12-11", tier="pib", scope="section", section="520 km")], "under_construction", "construction"),
    ([_f("award_date", "2021-12-16")], "awarded_not_started", "award"),
    ([_f("listed", {"as": "proposed"})], "not_published", "proposed"),
    ([_f("opened", "2025-01-01", tier="news")], "not_published", None),  # news never sets a status
    ([], "not_published", None),
])
def test_status_mapping(facts, status, stage):
    st, sg, _f_, _x = sr.resolve_status(facts)
    assert (st, sg) == (status, stage)
    from infra_tracker import plain
    assert st in plain.STATUS_KEYS


def test_cost_basis_and_like_for_like_only():
    incl = _f("cost", {"cost_cr": 7283.28, "land": "included", "kind": "sanctioned"})
    excl = _f("cost", {"cost_cr": 11526.73, "land": "excluded", "kind": "unspecified"})
    pib = _f("cost", {"cost_cr": 14850.0, "land": None, "kind": "unspecified", "approx": True}, tier="pib")
    unstated = _f("cost", {"cost_cr": 2500.0, "land": None, "kind": "unspecified"})
    assert [sr.basis_key(x) for x in (incl, excl, pib, unstated)] == [
        "total_project_cost", "project_cost_excl_land", "not_stated", "project_cost_land_unstated"]
    assert sr.costs_basis("total_project_cost") == "total_project_cost" and sr.costs_basis("not_stated") == "unknown"
    assert not sr.comparable(incl, excl) and not sr.comparable(pib, pib) and not sr.comparable(unstated, unstated)
    later = _f("cost", {"cost_cr": 8000.0, "land": "included", "kind": "revised"}, as_of="2026-01-01")
    assert sr.comparable(incl, later)
    cmps = sr.cost_comparisons([incl, later, pib], [{"cost_cr": 1000.0, "url": "u"}, {"cost_cr": 1500.5, "url": "u"}])
    same = [c for c in cmps if c["comparable"]]
    assert len(same) == 1 and same[0]["pct"] == pytest.approx(9.8, abs=0.1)
    pkg = [c for c in cmps if "epc_contracts_sum" in (c["a"]["basis_key"], c["b"]["basis_key"])]
    assert pkg and not any(c["comparable"] for c in pkg)  # a sum of construction contracts is never an overrun measure
    assert next(c for c in pkg)["why"] == "bases_differ"


def test_current_cost_prefers_agency_whole_project_figure():
    incl = _f("cost", {"cost_cr": 7283.28, "land": "included", "kind": "sanctioned"})
    pib = _f("cost", {"cost_cr": 9000.0, "land": None, "kind": "unspecified"}, tier="pib")
    pkg = _f("cost", {"cost_cr": 100.0, "kind": "awarded_bid", "basis_key": "epc_contract"}, scope="package")
    assert sr.current_cost([pib, pkg, incl]) is incl
    assert sr.current_cost([pib, pkg]) is pib
    assert sr.current_cost([pkg]) is None


# ---------------------------------------------------------------------------
# registry versioning + export (synthetic agency page in a temporary DB)
# ---------------------------------------------------------------------------

CFG = {
    "settings": {},
    "agency": [{"key": "UPEIDA", "name": "Uttar Pradesh Expressways Industrial Development Authority",
                "state": "Uttar Pradesh", "site": "https://upeida.up.gov.in/", "usable": True}],
    "expressway": [
        {"id": "test-expressway", "name": "Test Expressway", "agency": "UPEIDA", "states": ["Uttar Pradesh"],
         "pages": ["https://upeida.up.gov.in/en/page/test-expressway"], "aliases": [r"test\s+expressway"]},
        {"id": "watched-expressway", "name": "Watched Expressway", "agency": "UPEIDA", "states": ["Uttar Pradesh"],
         "aliases": [r"watched\s+expressway"]},
    ],
}
PAGE_V1 = ("Total length of the expressway is 120.5 KM.\n"
           "Approved project cost – Rs. 5,000.00 Crore (Including Land cost).\n"
           "Districts covered – Agra, Firozabad, Etawah\n"
           "Work is under progress since 01.04.2024\n"
           "The project has to be completed in 30 months and the deadline is October 2026.")
PAGE_V2 = PAGE_V1.replace("5,000.00", "5,600.00").replace("October 2026", "March 2027")


def _store(eng, body, kind="agency_page", key="https://upeida.up.gov.in/en/page/test-expressway", meta=None, pub=None):
    from infra_tracker.sources.base import CrawlContext
    from infra_tracker.sources.docs import store_document
    ctx = CrawlContext(run_id="t", engine=eng, projects=[])
    store_document(ctx, source=sc.SRC_AGENCY, kind=kind, key=key, url=key, title="Test Expressway", published_at=pub,
                   body=body, meta=meta or {"expressway": "test-expressway", "agency": "UPEIDA", "rows": []})


@pytest.fixture
def sx_engine(engine):
    sc.ensure_tables(engine)
    return engine


def test_registry_baseline_versions_and_events(sx_engine):
    eng = sx_engine
    _store(eng, PAGE_V1)
    s1 = sr.snapshot(eng, CFG, today=date(2026, 11, 9), run_id="s1", geometry={}, log=lambda *_: None)
    assert s1["projects"] == 1 and s1["watched_only"] == 1  # the catalogue alone never makes a row
    with eng.connect() as conn:
        r = conn.execute(db.registry_projects.select().where(db.registry_projects.c.id == "upeida:test-expressway")).mappings().first()
        assert r["public_id"] == "upeida-test-expressway" and r["layer"] == sc.LAYER and r["agency"] == "UPEIDA"
        assert r["status_key"] == "under_construction" and r["length_km"] == 120.5 and r["cost_cr"] == 5000.0
        assert r["cost_basis"] == "total_project_cost" and r["scheduled_completion_date"] == "2026-10"
        assert r["late_by_days"] == 9  # 9-Nov-2026 vs the end of Oct-2026
        assert json.loads(r["districts"]) == ["Agra", "Firozabad", "Etawah"]
        v = conn.execute(db.registry_project_versions.select()).mappings().all()
        assert [x["kind"] for x in v] == ["baseline"]
        costs = conn.execute(db.costs.select().where(db.costs.c.item_id == "upeida:test-expressway")).mappings().all()
        assert len(costs) == 1 and costs[0]["cost_kind"] == "sanctioned" and costs[0]["basis"] == "total_project_cost"
        facts = conn.execute(sc.sx_facts.select()).mappings().all()
        assert facts and all(f["quote_verified"] for f in facts if f["tier"] == "agency")
    # same documents again: nothing changes
    s2 = sr.snapshot(eng, CFG, today=date(2026, 11, 9), run_id="s2", geometry={}, log=lambda *_: None)
    assert s2.get("versions", 0) == 0 and s2["unchanged"] == 1
    # the agency revises cost and target: a version with both changes, and events for each
    _store(eng, PAGE_V2)
    s3 = sr.snapshot(eng, CFG, today=date(2026, 11, 10), run_id="s3", geometry={}, log=lambda *_: None)
    assert s3["versions"] == 1 and s3["changed"] == 1
    with eng.connect() as conn:
        v = conn.execute(db.registry_project_versions.select().where(
            db.registry_project_versions.c.version == 2)).mappings().first()
        fields = {c["field"] for c in json.loads(v["changes"])}
        assert {"cost_inr", "scheduled_completion"} <= fields
        evs = {e["event_type"]: e for e in conn.execute(db.events.select().where(
            db.events.c.item_id == "upeida:test-expressway")).mappings().all()}
        assert "registry_cost_changed" in evs and json.loads(evs["registry_cost_changed"]["data"])["pct"] == 12.0
        assert json.loads(evs["scheduled_completion_changed"]["data"])["delta_days"] == 151
        assert "sx_work_started" in evs and "sx_target" in evs


def test_mentions_never_set_fields(sx_engine):
    eng = sx_engine
    from infra_tracker.sources.base import CrawlContext
    from infra_tracker.sources.docs import store_document
    ctx = CrawlContext(run_id="t", engine=eng, projects=[])
    store_document(ctx, source="news", kind="news", key="https://news.example/a", url="https://news.example/a",
                   title="Watched Expressway inaugurated, cost Rs 9,999 crore", published_at="2026-10-01", body="",
                   meta={"publisher": "Example"})
    _store(eng, PAGE_V1)
    sr.snapshot(eng, CFG, today=date(2026, 11, 9), run_id="m1", geometry={}, log=lambda *_: None)
    with eng.connect() as conn:
        ids = {r.id for r in conn.execute(db.registry_projects.select())}
    assert "upeida:watched-expressway" not in ids  # news alone is not an official source naming it


def test_export_rows_cards_and_check(sx_engine, tmp_path):
    from infra_tracker.sources import state_expressway_export as sx
    eng = sx_engine
    _store(eng, PAGE_V1 + "\nTotal Cost of Project: Rs.4,200.00 crores (excluding cost of land)")
    geom = {"upeida:test-expressway": {"geometry": {"type": "LineString", "coordinates": [[78.0, 27.2], [79.0, 26.8]]},
                                       "approximate": True, "method": "place_line", "source": "GeoNames (stations and towns)",
                                       "licence": "CC BY 4.0", "points": 2, "points_raw": 2, "sha": "x",
                                       "centroid": [78.5, 27.0], "bbox": [78.0, 26.8, 79.0, 27.2]}}
    sr.snapshot(eng, CFG, today=date(2026, 11, 9), run_id="e1", geometry=geom, log=lambda *_: None)
    files = sx.build_files(eng, date(2026, 11, 9), "2.8")
    rows = files["sx/projects.min.json"]["rows"]
    assert len(rows) == 1
    r = rows[0]
    assert r["expressway"] is True and r["expressway_via"] == "state_agency" and r["expressway_unit"] == r["id"]
    # 2.46: a straight line through the agency's places is never exported (route_traces.overlay_sx): no route
    assert r["agency"] == "UPEIDA" and r["agency_label"] == "UPEIDA" and r["route"] is None
    card = files[f"projects/{r['id']}.json"]
    assert card["agency_long"].startswith("Uttar Pradesh Expressways") and card["geometry"] is None
    lines = [ln for s in card["sx"]["story"] for ln in s["lines"] if not ln.get("gap")]
    assert lines and all(ln["sources"] for ln in lines if not ln.get("held_back"))
    assert files["_features"] == []
    out = tmp_path / "out"
    for rel, obj in files.items():
        if rel.startswith("_"):
            continue
        p = out / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(obj if isinstance(obj, (bytes, bytearray)) else json.dumps(obj).encode())
    (out / "strings.en.json").write_text(json.dumps(__import__("infra_tracker.plain", fromlist=["strings"]).strings()))
    assert sx.check(out) == []
    cmps = card["sx"]["cost_comparisons"]
    assert cmps and not cmps[0]["comparable"] and "not comparable" in cmps[0]["text"]


def test_augment_merges_into_the_highway_files(sx_engine):
    from infra_tracker import plain
    from infra_tracker.sources import state_expressway_export as sx
    eng = sx_engine
    _store(eng, PAGE_V1)
    geom = {"upeida:test-expressway": {"geometry": {"type": "LineString", "coordinates": [[78.0, 27.2], [79.0, 26.8]]},
                                       "approximate": True, "method": "place_line", "source": "GeoNames (stations and towns)",
                                       "licence": "CC BY 4.0", "points": 2, "points_raw": 2, "sha": "x",
                                       "centroid": [78.5, 27.0], "bbox": [78.0, 26.8, 79.0, 27.2]}}
    sr.snapshot(eng, CFG, today=date(2026, 11, 9), run_id="a1", geometry=geom, log=lambda *_: None)
    nhai_row = {"id": "nhai-n-1", "agency": "NHAI", "status": "completed", "expressway": True, "expressway_unit": "corridor-x"}
    result = {"files": {
        "projects.min.json": {"count": 1, "rows": [nhai_row]},
        "index.json": {"totals": {"projects": 1, "by_agency": {"NHAI": 1},
                                  "by_status": {k: int(k == "completed") for k in plain.STATUS_KEYS},
                                  "by_agency_status": {}},
                       "states": [{"name": "Uttar Pradesh", "projects": 3, "by_status": {}, "by_agency": {}, "late": 0}],
                       "agencies": [{"key": "nhai"}], "files": {"geo": {}},
                       "enrichment": {"expressways": {"units": 52, "packages": 294, "with_route": 179, "by_via": {},
                                                      "groups": [{"id": "corridor-x", "name": "X", "kind": "expressway",
                                                                  "packages": 3}]}}}}}
    st = sx.augment(result, eng, date(2026, 11, 9), "2.8")
    files = result["files"]
    assert st["rows_added"] == 1
    mn = files["projects.min.json"]
    assert mn["count"] == 2 and mn["rows"][0] is nhai_row
    row = mn["rows"][1]
    assert row["id"] == "upeida-test-expressway" and row["expressway_via"] == "state_agency"
    # 2.46: its straight place-to-place line is dropped (never a straight line between two ends): no line at all
    assert row["route"] is False and row["route_approx"] is False
    card = files["projects/upeida-test-expressway.json"]
    assert card["geometry"] is None and card["route_approx"] is None
    assert card["expressway"] is True and card["story"] and card["costs"] and card["costs"][0]["basis"] == "total_project_cost"
    sourced = [e for e in card["events"] if e["event_type"].startswith("enrich_")]
    assert sourced and all(e["sources"] and e["confidence"] >= 0.8 for e in sourced if not e["possible_match"])
    ix = files["index.json"]
    assert ix["totals"]["projects"] == 2 and sum(ix["totals"]["by_status"].values()) == 2
    assert ix["totals"]["by_agency"]["UPEIDA"] == 1 and ix["states"][0]["projects"] == 4
    xw = ix["enrichment"]["expressways"]
    assert xw["units"] == 53 and xw["by_via"]["state_agency"] == 1
    assert any(g["id"] == "upeida-test-expressway" for g in xw["groups"])
    assert ix["files"]["state_expressways"]["expressways"] == 1
    # where it stands (2.16): the card's road block from its agency facts, summarised on both rows
    from infra_tracker import milestones
    assert card["milestones"]["mode"] == "road" and milestones.check(card["milestones"]) == []
    assert row["ms"] == milestones.summary(card["milestones"])
    assert files["sx/projects.min.json"]["rows"][0]["ms"] == row["ms"]
    assert files["sx/index.json"]["milestones"]["projects"] == 1


# ---------------------------------------------------------------------------
# curated packages (an agency whose own pages cannot be read: corrections.toml `package = {...}` entries)
# ---------------------------------------------------------------------------

CURATED_PKGS = '''
[[correction]]
id = "test-pkg2-award"
entity = "upeida-test-expressway-package-2"
event_type = "award"
date = "2018-01"
contractor = "Example Infra Ltd"
claim = "Package 2 (Agra to Firozabad, 40.5 km) was awarded to Example Infra Ltd for Rs 1,234.50 crore."
package = { no = "2", stretch = "Agra – Firozabad", length_km = 40.5, quote = "Package 2 from Agra to Firozabad (40.5 km)" }
sources = [{ url = "https://example.org/filing", publisher = "Example Infra Ltd (BSE filing)", quote = "awarded Package 2 to Example Infra Ltd" }]
costs = [{ amount = 1234.5, unit = "crore", cost_kind = "awarded_bid", basis = "epc_contract", as_of = "2018-01", quote = "contract value of Rs 1,234.50 crore", source_url = "https://example.org/filing", publisher = "Example Infra Ltd (BSE filing)" }]

[[correction]]
id = "test-pkg3-record"
entity = "upeida-test-expressway-package-3"
contractor = "Other Builders"
claim = "Package 3 was built by Other Builders."
package = { no = "3" }
sources = [{ url = "https://example.org/news", publisher = "Example News", quote = "Package 3 was built by Other Builders" }]
'''


def test_curated_packages_create_package_rows(sx_engine, tmp_path, monkeypatch):
    eng = sx_engine
    p = tmp_path / "corrections.toml"
    p.write_text(CURATED_PKGS, encoding="utf-8")
    orig = sr.curated_facts
    monkeypatch.setattr(sr, "curated_facts", lambda cfg, path=None: orig(cfg, path=p))
    assert sr.curated_rid("upeida-test-expressway-package-2", CFG) == "upeida:test-expressway/package-2"
    assert sr.curated_rid("upeida-test-expressway", CFG) == "upeida:test-expressway"
    assert sr.curated_rid("upeida-test-expressway-phase-2", CFG) != "upeida:test-expressway/phase-2"
    _store(eng, PAGE_V1)
    sr.snapshot(eng, CFG, today=date(2026, 11, 9), run_id="c1", geometry={}, log=lambda *_: None)
    with eng.connect() as conn:
        rows = {r["id"]: r for r in conn.execute(db.registry_projects.select()).mappings()}
        costs = conn.execute(db.costs.select().where(db.costs.c.item_id == "upeida:test-expressway/package-2")).mappings().all()
        facts = conn.execute(sc.sx_facts.select().where(sc.sx_facts.c.tier == "curated")).mappings().all()
    parent, p2, p3 = rows["upeida:test-expressway"], rows["upeida:test-expressway/package-2"], rows["upeida:test-expressway/package-3"]
    assert json.loads(parent["attrs"])["n_packages"] == 2
    assert json.loads(parent["attrs"])["packages"] == ["upeida:test-expressway/package-2", "upeida:test-expressway/package-3"]
    assert parent["cost_cr"] == 5000.0  # a package's contract never becomes the whole project's cost
    assert p2["public_id"] == "upeida-test-expressway-package-2" and p2["project_type"] == "expressway_package"
    assert p2["name"] == "Test Expressway – Package 2" and p2["package_name"] == "Agra – Firozabad"
    assert p2["length_km"] == 40.5 and p2["contractor"] == "Example Infra Ltd"
    assert p2["cost_cr"] == 1234.5 and p2["cost_basis"] == "epc_contract" and p2["loa_date"] == "2018-01"
    assert p2["status_key"] == parent["status_key"]  # packages carry their expressway's status
    assert len(costs) == 1 and costs[0]["basis"] == "epc_contract"
    assert p3["contractor"] == "Other Builders" and p3["length_km"] is None and p3["cost_cr"] is None
    assert p3["loa_date"] is None  # no award date published: left empty, never borrowed from another package
    assert all(f["source_url"] and f["evidence"] for f in facts)  # every curated fact keeps its source and words


def test_curated_package_records_validate_without_a_date():
    import tomllib
    from infra_tracker import enrich_extract as X
    entries = tomllib.loads(CURATED_PKGS)["correction"]
    assert [X.validate_correction(c) for c in entries] == [[], []]
    bad = {**entries[1], "package": {"no": "3", "length_km": "forty"}}
    assert any("length_km" in e for e in X.validate_correction(bad))
    plain_entry = {k: v for k, v in entries[1].items() if k != "package"}  # not a package record: a date is required
    assert {"missing event_type", "missing date"} <= set(X.validate_correction(plain_entry))
    cost_only = {**plain_entry, "costs": [{"amount": 10, "quote": "Rs 10 crore"}]}  # a cost alone needs no dated event
    assert X.validate_correction(cost_only) == []
    # entities of curated packages under a configured state expressway are known before their first snapshot
    known = X.curated_packages([{**entries[1], "entity": "msrdc-samruddhi-mahamarg-package-3"},
                                {**entries[1], "entity": "msrdc-not-configured-package-3"}])
    assert known == {"msrdc-samruddhi-mahamarg-package-3"}
