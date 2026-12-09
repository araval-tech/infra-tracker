"""Metro contract packages, curated facts, the staleness report and the 2026-11-25 catalogue additions (GMRC Phase 3,
Surat HSR extension, Noida Sector 51 – Greater Noida Sector 4). Offline: synthetic facts and tenders, no network."""

import json
from datetime import date

import pytest
from sqlalchemy import select

from infra_tracker import db
from infra_tracker.sources import metro_catalogue as mc
from infra_tracker.sources import metro_curated as mcur
from infra_tracker.sources import metro_export as mx_export
from infra_tracker.sources import metro_extract as mx
from infra_tracker.sources import metro_osm as mo
from infra_tracker.sources import metro_packages as mp
from infra_tracker.sources import metro_registry as mr
from infra_tracker.sources import metro_staleness as mst
from infra_tracker.sources import metro_store as ms


@pytest.fixture(scope="module")
def cat():
    return mc.load()


@pytest.fixture
def meng(engine):
    ms.ensure_tables(engine)
    return engine


# --- classification ---------------------------------------------------------------------------------------------

@pytest.mark.parametrize("title,kind", [
    ("Construction of 7.553 kms elevated viaduct and 7 nos. of stations (incl. E&M, Architectural Finishing) from "
     "Sector-1 to Mahatma Mandir", "civil"),
    ("CONSTRUCTION OF 11.6 KM ELEVATED VIADUCT FROM KADARSHA NI NAL TO DREAM CITY DEAD END INCLUDING RAMP FOR DEPOT "
     "ENTRY AND 10 STATIONS", "civil"),
    ("Design and Construction of Underground Stations and Tunnel including Finishes", "civil"),
    ("Construction of Metro Train Depot cum Workshop at Apparel Park on East-West Corridor", "depot"),
    ("Development and Construction of stabling yard (Indroda depot) including associated E&M works", "depot"),
    ("SUPPLY & EXECUTION OF E & M WORKS FOR 10 ELEVATED STATIONS – KADARSHA NI NAL, MAJURA GATE", "systems"),
    ("Design, Manufacture, Supply, Installation, Testing and Commissioning of Signalling and Train Control Systems",
     "systems"),
    ("Design, Manufacture, Supply, Installation, Testing and Commissioning of Automated Fare Collection Systems",
     "systems"),
    ("Design, Supply, Installation, Testing and Commissioning of Ballastless Track from Bhesan to Saroli", "track"),
    ("Design, Manufacture, Supply, Testing and Commissioning of Rolling Stock (72 metro cars)", "rolling_stock"),
    # routine work, consultancy and site services are never packages
    ("Annual Rate Contract for Supply of Batteries with Buyback for a Period of One Year", None),
    ("Track Maintenance Work of EW Corridor (Thaltej Gam Station to Vastral Gam Station) including Depot", None),
    ("Facilities Management and Housekeeping Services at Gyaspur Depot", None),
    ("Comprehensive Annual Maintenance Contract of DG Set installed at 27 Nos of Elevated stations", None),
    ("Customer Facilitation Services of 18 nos. of Metro stations and 01 Depot (Package – 1)", None),
    ("Detailed Design Consultancy Services for Metro corridor, Elevated viaduct (12.527km), Elevated station", None),
    ("Selection of General Engineering Consultants for Depots, Staff quarters, Part Elevated Corridor", None),
    ("Engagement of Agency for Geotechnical Investigation Work for 12.576 Km Elevated Viaduct", None),
    ("Utility Identification & diversion / shifting of utilities for 12.576 km Elevated Viaduct", None),
    ("Anti-carbonation painting of Piers, Pier Caps, Portals and Viaduct Segments", None),
    ("Licensing of Bare Space for commercial utilization at mezzanine Level of Thaltej Metro Station", None),
    ("Supply of Computer Display (43 Inch)", None),
    ("", None),
    ("Package M15: Design, Manufacturing, Supply, Installation, Testing & Commissioning of Travellators / Moving Walk "
     "for FOB connecting Ghaziabad Namo Bharat Station", "systems"),
])
def test_classify(title, kind):
    assert mp.classify(title) == kind


def test_package_code():
    assert mp.package_code("GMRC/CONS/VDCT+STNS/PKG-CS1/PH-1/2020", "x") == "CS1"
    assert mp.package_code("GMRC/CONS/VDCT+STNS/PKG-C3/PH-2/2022", "x") == "C3"
    assert mp.package_code("MEGA/CONS/VDCT/PKG-4A/N-S/2015", "x") == "PKG-4A"
    assert mp.package_code("GMRC/CONS/STNS+VDCT – 5/2026", "x") == "STNS+VDCT-5"
    assert mp.package_code("GMRC/CONS/DC 02/SURAT/PH-1/2022", "x") == "DC-02"
    assert mp.package_code("GEM/2026/B/7773143", "Supply of things") is None


# --- lines of a package -------------------------------------------------------------------------------------------

def _stations(cat):
    rows = [{"name": "Vadaj", "lines": ["gmrc-ahd-red-line"]}, {"name": "Shreyas", "lines": ["gmrc-ahd-red-line"]},
            {"name": "Ranip", "lines": ["gmrc-ahd-red-line"]},
            {"name": "Thaltej Gam", "lines": ["gmrc-ahd-blue-line"]},
            {"name": "Koba Circle", "lines": ["gmrc-ahd-phase-2-mahatma-mandir"]},
            {"name": "Juna Koba", "lines": ["gmrc-ahd-phase-2-mahatma-mandir"]},
            {"name": "Majura Gate", "lines": ["gmrc-surat-line-1", "gmrc-surat-line-2"]},
            {"name": "Stadium", "lines": ["gmrc-ahd-blue-line"]}]
    return mp.station_index(cat, rows)


def test_attach_by_corridor_station_and_project(cat):
    st = _stations(cat)
    a = lambda system, text, project=None: mp.attach(cat, system, text, st, project)
    # corridor words
    assert a("ahmedabad-metro", "Construction of Depot at Gyaspur on North South Corridor")["lines"] == ["gmrc-ahd-red-line"]
    # the reference number carries the corridor
    assert a("ahmedabad-metro", "Underground Stations and Tunnel MEGA/EW/UGSAT/PKG2/CIVIL/2016 from East End "
                                "to Shahpur")["lines"] == ["gmrc-ahd-blue-line"]
    # station names only
    r = a("ahmedabad-metro", "Viaduct Corridor from end of Shreyas Station to Ranip Station")
    assert r == {"lines": ["gmrc-ahd-red-line"], "scope": "line", "by": "stations"}
    # a new corridor that starts at an existing station stays on the new corridor
    assert a("ahmedabad-metro", "Construction of 4.62 km Elevated Viaduct from Dudheshwar to Vadaj")["lines"] == \
        ["gmrc-ahd-3c-ring"]
    assert a("ahmedabad-metro", "Elevated Viaduct from Thaltej Gam Dead End to Godhavi Dead End")["lines"] == \
        ["gmrc-ahd-3a-godhavi"]
    # two stations of another corridor add it (an E&M package heading names one, the list names both)
    r = a("ahmedabad-metro", "E&M works for stations of GNLU to GIFT City: Koba Circle, Juna Koba, GIFT City")
    assert r["lines"] == ["gmrc-ahd-phase-2-gift-city", "gmrc-ahd-phase-2-mahatma-mandir"]
    # the bare Blue Line station "Shahpur" is not Phase 2B; "GIFT City to Shahpur Circle" is
    assert a("ahmedabad-metro", "3 Nos. Stations from GIFT City to Shahpur Circle")["lines"] == ["gmrc-ahd-2b-shahpur"]
    # an extension's text names its parent line: the extension is kept
    assert a("surat-metro", "Viaduct from Saroli Metro Station to Surat HSR Metro Station under Corridor – II in "
                            "connection with Surat Metro Rail Project")["lines"] == ["gmrc-surat-line-2-ext-hsr"]
    # nothing but the project: every line of it, scope project
    r = a("ahmedabad-metro", "Telecommunication System", "ahmedabad-phase-2")
    assert r["scope"] == "project" and len(r["lines"]) == 2
    # generic station names never attach
    assert a("ahmedabad-metro", "Works near the Stadium")["lines"] == []
    assert a("ahmedabad-metro", "Depot near Shela of Ahmedabad Metro Rail Project") == \
        {"lines": [], "scope": "system", "by": None}


def _award(conn, fid, subject, text, ref, contractor="M/s Builder Ltd", amount=None, when="2022-10-20"):
    conn.execute(ms.metro_facts.insert().values(
        id=fid, subject=subject, field="award", value=json.dumps({
            "contractor": contractor, "text": text, "ref_no": ref, "date": when, "date_kind": "Work Order Date",
            "amount_inr": amount, "project": None}),
        as_of=when, doc_id="aw", source="corp_tenders", tier="official",
        source_url="https://www.gujaratmetrorail.com/awarded-tenders/", published_at="2026-11-25", quote=text,
        verified=True, mapping="line", extractor="rule", confidence=0.95, created_at="2026-11-25"))


def _tender(conn, tid, title, ref, detail, status="live"):
    conn.execute(db.tenders.insert().values(
        tender_id=tid, source="gmrc", org="Gujarat Metro Rail Corporation (GMRC) Limited", ref_no=ref, title=title,
        published_at="2026-10-07", closing_at="2026-12-01", status=status, first_seen_at="2026-11-25",
        last_seen_at="2026-11-25", current_version=1, detail=json.dumps(detail)))


def test_packages_on_cards_and_awards(meng, cat, tmp_path):
    with meng.begin() as conn:
        _award(conn, "a1", "line:gmrc-ahd-phase-2-mahatma-mandir",
               "Construction of 7.553 kms elevated viaduct and 7 nos. of stations from Sector-1 to Mahatma Mandir",
               "GMRC/CONS/VDCT+STNS/PKG-C3/PH-2/2022", amount=5_000_000_000)
        _award(conn, "a2", "project:ahmedabad-phase-2", "Design, Manufacture, Supply, Installation, Testing and "
               "Commissioning of Telecommunication System for Ahmedabad Metro Rail Project Phase-II",
               "GMRC/S&T/TELE/PH-II/2023")
        _award(conn, "a3", "line:gmrc-ahd-blue-line", "Track Maintenance Work of EW Corridor", "GMRC/O&M/TRACK/2026")
        _award(conn, "a4", "project:ahmedabad-phase-1", "Annual Rate Contract for Supply of Batteries", "GEM/2026/B/1")
        _tender(conn, "gmrc:t1", "Construction of 12.527 km Elevated Viaduct from Shilaj Circle to Badrabad Dead End, "
                "including 7 Nos. elevated Stations of Ahmedabad Metro Rail Project", "GMRC/CONS/STNS+VDCT – 2/2026",
                {"metro_system": "ahmedabad-metro", "approx_cost_inr": 9_864_100_000,
                 "location": "Ahmedabad Metro Rail Project"})
        _tender(conn, "gmrc:t2", "Supply of Computer Display (43 Inch)", "GEM/2026/B/2",
                {"metro_system": "ahmedabad-metro"})
        # status of the Phase 3 corridor comes from a source, like any other fact
        conn.execute(ms.metro_facts.insert().values(
            id="s1", subject="line:gmrc-ahd-3b-badrabad", field="status", value=json.dumps({"text": "awaiting_approval"}),
            doc_id="n1", source="news", tier="news", source_url="https://example.org/n", published_at="2026-10-02",
            quote="awaiting final approval", verified=True, mapping="curated", extractor="curated", confidence=0.9,
            created_at="2026-11-25"))
    with meng.connect() as conn:
        pk = mp.load(conn, cat, today=date(2026, 11, 25))  # the run date: the tender closes on 01-Dec-2026
        later = {p["id"]: p for p in mp.load(conn, cat, today=date(2026, 12, 9))}
    assert later["tender:gmrc:t1"]["status"] == "tender_closed"  # its closing date passed on the run date (#65)
    assert {p["id"] for p in pk} == {"award:a1", "award:a2", "tender:gmrc:t1"}  # routine rows are not packages
    by_id = {p["id"]: p for p in pk}
    assert by_id["award:a1"]["code"] == "C3" and by_id["award:a1"]["kind"] == "civil"
    assert by_id["award:a1"]["value_kind"] == "awarded" and by_id["award:a1"]["value_cr"] == 500.0
    assert by_id["award:a2"]["scope"] == "project" and len(by_id["award:a2"]["lines"]) == 2
    t = by_id["tender:gmrc:t1"]
    assert t["status"] == "tendered" and t["lines"] == ["gmrc-ahd-3b-badrabad"] and t["value_kind"] == "estimate"
    assert t["code"] == "STNS+VDCT-2" and t["contractor"] is None

    mr.snapshot(meng, cat, today=date(2026, 11, 25), log=lambda *a: None)
    files = mx_export.build(meng, today=date(2026, 11, 25), cat=cat)
    out = tmp_path / "data"
    mx_export.write(files, out)
    assert mx_export.check(out) == []
    card = json.loads((out / "metro/lines/metro-gmrc-ahd-phase-2-mahatma-mandir.json").read_text())
    got = {p["id"]: p for p in card["metro"]["packages"]}
    assert set(got) == {"award:a1", "award:a2"}
    p = got["award:a1"]
    assert p["contractor"] == "M/s Builder Ltd" and p["award_date"] == "2022-10-20" and p["status"] == "awarded"
    assert p["source"]["url"].endswith("/awarded-tenders/") and p["kind_label"] and p["status_label"] == "Awarded"
    assert p["lines"] == ["metro-gmrc-ahd-phase-2-mahatma-mandir"]
    ring = json.loads((out / "metro/lines/metro-gmrc-ahd-3b-badrabad.json").read_text())
    assert [x["id"] for x in ring["metro"]["packages"]] == ["tender:gmrc:t1"]
    assert ring["status"]["key"] == "awaiting_approval"
    blue = json.loads((out / "metro/lines/metro-gmrc-ahd-blue-line.json").read_text())
    assert blue["metro"]["packages"] == []  # its only award is track maintenance
    assert [x["id"] for x in blue["metro"]["awards"]] == ["a3"]  # still listed as an award of the line
    aw = {x["id"]: x for x in json.loads((out / "metro/awards.json").read_text())["rows"]}
    assert aw["a1"]["package"] == {"id": "award:a1", "code": "C3", "kind": "civil"}
    assert len(aw["a2"]["lines"]) == 2 and aw["a2"]["line"] is None
    assert aw["a3"]["package"] is None and aw["a3"]["lines"] == ["metro-gmrc-ahd-blue-line"]
    assert aw["a4"]["package"] is None and aw["a4"]["lines"] == []
    pf = json.loads((out / "metro/packages.json").read_text())
    assert pf["count"] == 3 and pf["by_status"] == {"awarded": 2, "tendered": 1}
    assert pf["by_line"]["metro-gmrc-ahd-3b-badrabad"] == ["tender:gmrc:t1"]
    mn = {r["id"]: r for r in json.loads((out / "metro/lines.min.json").read_text())["rows"]}
    assert mn["metro-gmrc-ahd-phase-2-mahatma-mandir"]["packages"] == 2
    idx = json.loads((out / "metro/index.json").read_text())
    assert idx["files"]["packages"] == "metro/packages.json" and idx["totals"]["packages"] == 3
    rep = mst.report(meng, cat, today=date(2026, 11, 25))
    c = rep["cities"]["Ahmedabad and Gandhinagar"]
    assert c["awards"] == 4 and c["awards_no_line"] == 1 and c["packages"] == 3 and c["packages_no_line"] == 0
    assert "Ahmedabad and Gandhinagar" in mst.table(rep)


# --- curated facts -----------------------------------------------------------------------------------------------

def test_curated_fact_needs_its_quote_in_the_stored_source(meng, cat, tmp_path):
    url = "https://www.gujaratmetrorail.com/project-overview2/"
    body = ("An additional 1.43 km stretch from Thaltej to Thaltej Gam opened for public in December 2024 , bringing "
            "the total span of Ahmedabad Metro Phase-I to 40.03 km with 31 stations.\nEast –West\n21.16")
    ms.store_doc(meng, source="metro_corp", kind="corp_page", key=url, url=url, title="Project Overview",
                 published_at="2026-11-08", body=body)
    cfg = tmp_path / "curated.toml"
    cfg.write_text('''
[[doc]]
url = "https://www.gujaratmetrorail.com/project-overview2/"
  [[doc.fact]]
  subject = "line:gmrc-ahd-blue-line"
  field = "status"
  value = { text = "operational" }
  quote = "bringing the total span of Ahmedabad Metro Phase-I to 40.03 km with 31 stations"
  [[doc.fact]]
  subject = "line:gmrc-ahd-blue-line"
  field = "length_km"
  value = { number = 21.16 }
  quote = "East –West 21.16"
  [[doc.fact]]
  subject = "line:gmrc-ahd-red-line"
  field = "length_km"
  value = { number = 18.87 }
  quote = "North – South 18.87"
[[doc]]
url = "https://example.org/not-held"
  [[doc.fact]]
  subject = "line:gmrc-ahd-red-line"
  field = "status"
  value = { text = "operational" }
  quote = "all of it is running"
''', encoding="utf-8")
    st = mcur.apply(meng, cat, "r1", fetch=False, path=cfg, log=lambda *a: None)
    assert st["facts"] == 3 and st["verified"] == 2 and st["missing_docs"] == ["https://example.org/not-held"]
    assert st["unverified"] == [f"{url} line:gmrc-ahd-red-line/length_km"]  # that quote is not on the page
    mr.snapshot(meng, cat, today=date(2026, 11, 25), log=lambda *a: None)
    with meng.connect() as conn:
        rows = {r.id: db.loads(r.attrs, {}) for r in conn.execute(select(db.registry_projects)).fetchall()}
    blue = rows["metro:gmrc-ahd-blue-line"]
    assert blue["status"] == "fully_open" and blue["length_km"] == 21.16
    assert blue["status_source"]["url"] == url and blue["status_source"]["extractor"] == "curated"
    assert rows["metro:gmrc-ahd-red-line"]["length_km"] is None  # the unverified figure is not used
    # the page changes: the quote is gone, the fact is no longer shown; an entry dropped from the file is removed
    ms.store_doc(meng, source="metro_corp", kind="corp_page", key=url, url=url, title="Project Overview",
                 published_at="2026-11-08", body="Rewritten page.")
    st = mcur.apply(meng, cat, "r2", fetch=False, path=cfg, log=lambda *a: None)
    assert st["verified"] == 0
    cfg.write_text("", encoding="utf-8")
    assert mcur.apply(meng, cat, "r3", fetch=False, path=cfg, log=lambda *a: None)["removed"] == 3


def test_curated_config_is_valid(cat):
    docs = mcur.load()
    assert docs and mcur.validate(docs, cat) == []
    bad = [{"url": "http://x", "fact": [{"subject": "line:nope", "field": "colour", "value": {}, "quote": "x"}]}]
    assert len(mcur.validate(bad, cat)) >= 3


# --- catalogue additions and rule fixes ---------------------------------------------------------------------------

def test_new_corridors_in_catalogue(cat):
    for lid in ("gmrc-ahd-3a-godhavi", "gmrc-ahd-3b-badrabad", "gmrc-ahd-3c-ring", "gmrc-surat-line-2-ext-hsr",
                "nmrc-aqua-ext-51-gn-sector-4"):
        assert lid in cat.lines
    title = ("Cabinet Approves extension of Aqua Line Metro Rail Corridor from Noida Sector-51 to Greater Noida "
             "Sector-04 of route length of 8.449 Km")
    assert mc.best_project(cat, title, ["noida-metro"]) == "noida-51-gn-sector-4"
    assert mc.best_project(cat, "Noida - Greater Noida Metro Rail Project", ["noida-metro"]) == "noida-aqua"
    assert mc.best_project(cat, "Surat Metro Rail Project", ["surat-metro"]) == "surat-metro"
    assert mc.best_project(cat, "Ahmedabad Metro Rail Project, Phase – 3(A)", ["ahmedabad-metro"]) == "ahmedabad-phase-3"
    assert mc.best_project(cat, "Ahmedabad Metro Phase 2B", ["ahmedabad-metro"]) == "ahmedabad-2b"
    assert not mc.line_mentioned(cat, "gmrc-ahd-2b-shahpur", "Underground stations from East End to Shahpur")


def test_completion_period_with_approximately():
    m = mx._PERIOD.search("The project is scheduled to be completed in approximately four years.")
    assert m and m.group(1) == "four"


def test_target_passed_is_flagged_for_any_status(meng, cat):
    with meng.begin() as conn:
        conn.execute(ms.metro_facts.insert().values(
            id="t1", subject="project:surat-c2-hsr-extension", field="target_date",
            value=json.dumps({"date": "2026-06", "text": "June 2026"}), doc_id="d1", source="sansad", tier="official",
            source_url="https://sansad.in/x", published_at="2025-12-01", quote="June 2026", verified=True,
            mapping="pattern", extractor="rule", confidence=0.8, created_at="2026-11-25"))
    res = mr.resolve_all(cat, meng.connect(), date(2026, 11, 25))
    r = res["metro:gmrc-surat-line-2-ext-hsr"]
    assert r["status"] == "not_confirmed" and r["target_passed"] is True and r["late"] is None
    st = mx_export.status_block(mr.card_attrs(r), date(2026, 11, 25))
    assert st["target_passed"] is True and "has passed" in st["late_text"]
    assert mr.resolve_all(cat, meng.connect(), date(2026, 5, 1))["metro:gmrc-surat-line-2-ext-hsr"]["target_passed"] is False


# --- OpenStreetMap ----------------------------------------------------------------------------------------------

def test_osm_extension_drops_parent_ways_and_bbox_names(cat):
    way = lambda i, pts, role="": {"type": "way", "ref": i, "role": role,
                                   "geometry": [{"lon": x, "lat": y} for x, y in pts]}
    red = [way(1, [(72.60, 23.00), (72.60, 23.05)]), way(2, [(72.60, 23.05), (72.60, 23.10)])]
    ext = [way(3, [(72.60, 23.10), (72.62, 23.15)]), way(4, [(72.62, 23.15), (72.64, 23.20)])]
    payload = {"elements": [
        {"type": "relation", "id": 11, "tags": {"route": "subway", "network": "Ahmedabad Metro", "ref": "2"},
         "members": red},
        # the through service: parent line + extension in one relation
        {"type": "relation", "id": 12, "tags": {"route": "subway", "network": "Ahmedabad Metro", "ref": "3"},
         "members": red + ext},
        # GMRC builds a "Red Line" in Surat too: inside Surat's box it is Surat's line 1, never Ahmedabad's
        {"type": "way", "id": 30, "tags": {"railway": "construction", "construction": "subway", "name": "Red Line",
                                           "operator": "GMRC"},
         "geometry": [{"lon": 72.85, "lat": 21.15}, {"lon": 72.86, "lat": 21.20}]},
        {"type": "way", "id": 31, "tags": {"railway": "proposed", "proposed": "subway",
                                           "name": "Surat Metro Green Line"},
         "geometry": [{"lon": 72.80, "lat": 21.17}, {"lon": 72.84, "lat": 21.18}]},
    ]}
    b = mo.build(cat, payload)
    red_km = b["geoms"]["gmrc-ahd-red-line"]["length_km"]
    ext_g = b["geoms"]["gmrc-ahd-phase-2-mahatma-mandir"]
    assert ext_g["ways"] == 2 and 10 < ext_g["length_km"] < 13 and 10 < red_km < 12
    assert b["geoms"]["gmrc-surat-line-1"]["source"] == "osm_construction"
    assert b["geoms"]["gmrc-surat-line-1"]["osm_ids"] == [30]
    assert b["geoms"]["gmrc-surat-line-2"]["osm_ids"] == [31]
