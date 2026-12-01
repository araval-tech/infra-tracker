"""Map filter categories (contract 2.7): expressway packages by corridor kind, fast trains by agency / kind."""

import json
import re

import pytest
from test_corridors import FIX, TODAY, load_fixture

from infra_tracker import corridors as C
from infra_tracker import enrich_export as EX
from infra_tracker import map_category as MC
from infra_tracker import registry


@pytest.mark.parametrize("agency,kind,cat", [
    ("hsr", "high_speed", "fast"),
    ("rail", "semi_high_speed", "fast"),
    ("rail", "new_line", "rail"),
    ("rail", "doubling", "rail"),
    ("dfc", "freight_corridor", "rail"),  # the Dedicated Freight Corridors are rail, not fast trains
    ("rail", None, "rail"),
])
def test_rail_category(agency, kind, cat):
    assert MC.rail_category(agency, kind) == cat


def test_metro_category():
    assert MC.metro_category("rrts") == "fast" and MC.metro_category("metro") == "metro"


def test_expressway_corridors_follow_parents_and_survive_cycles():
    kind = {"dme": "expressway", "vme": "section", "vme-x": "section", "nc": "national_corridor", "a": "section",
            "b": "section"}
    parent = {"vme": "dme", "vme-x": "vme", "a": "b", "b": "a"}
    got = MC.expressway_corridors(kind, kind.get, parent.get)
    assert got == {"dme", "vme", "vme-x"}


@pytest.mark.parametrize("name,ac,xw", [
    # the package's own name is an expressway
    ("Dwarka Expressway Pkg-III (Delhi/HR Border to Start of RoB Gurugram)", False, True),
    ("8L of Dwarka Expressway Pkg-II (RuB near Dwarka Sector 21-DL/HR Border) from 5.300 Km.to 9.500 Km.", False, True),
    ("6L Elevated Kanpur - Lucknow (Exeressway) Pkg-1 from Km. 10+980 to Km. 28+500", False, True),
    ("6/8 lane Green Field Expressways form Sanchore to Ahmedabad-Package IV (Udalpur to Giyod)", False, True),
    # an expressway named only as a landmark the package starts at, ends at, meets or runs along: not an expressway
    ("4L Highway from Sohna Road ending before KMP Expressway", False, False),
    ("Construction of Interchange at junction with Delhi-Mumbai Expressway near Km 23", False, False),
    ("6L of Agra Bypass (Northern) connecting Km. 174.500 of NH-2 to Km. 141.000 of Yamuna Expressways", False, False),
    ("Operations of Way Side Amenities at Km. 23.00 (RHS) of Ahmedabad - Vadodra Expressway", False, False),
    ("Greenfield connectivity from Govindsar village on Delhi Amritsar Katra Expressway to Talwara village", False, False),
    ("Construction of Greenfield Connectivity to Jewar Airport - Spur to Delhi Mumbai Expressway", False, False),
    # access-controlled by name (any spelling), not "partial"
    ("6L Access controlled Amritsar-Bhatinda Greenfield highway starting from Delhi-Amritsar Expressway", True, False),
    ("6L access-controlled highway from (Ganeshpur) to(near Mohand) of Ganeshpur – Dehradun section", True, False),
    ("6L access control Greenfield highway of Vill-Lohadda to Vill-Karaunda Mahajan (Pkg-2)", True, False),
    ("Development of Four Lane Partial Access Controlled Highway from Marikal", False, False),
    # "Greenfield" alone is an ordinary road
    ("Development of 6-lane Greenfield Southern Ludhiana Bypass from intersection with NH-44", False, False),
    ("4L Greenfield Alignment of Amas to Shivrampur from 0.000 Km. to 55.002 Km. of NH 119 D (Pkg-I)", False, False),
])
def test_name_rules(name, ac, xw):
    assert MC.name_access_controlled(name) is ac
    assert MC.name_is_expressway(name) is xw


def test_classify_order_and_units():
    kind = {"dme": "expressway", "vme": "section", "ec": "economic_corridor", "ec-sec": "section", "rv": "economic_corridor"}
    off = [{"corridor": "rv", "patterns": [re.compile(r"130\W{0,3}CD", re.IGNORECASE)]},
           {"corridor": "ec", "patterns": []}]
    assert MC.classify("Vadodara Mumbai Expressway (Pkg I)", ["vme", "dme"], kind.get, off) == ("corridor_kind", "dme")
    assert MC.classify("4L of Raipur to Kodebod of NH-30", ["rv"], kind.get, off) == (None, None)
    assert MC.classify("6L Jakkuva - Korlam Section of NH-130CD Road", ["rv"], kind.get, off) == ("official_list", "rv")
    assert MC.classify("4L of anything", ["ec-sec", "ec"], kind.get, off) == ("official_list", "ec")  # a listed parent
    assert MC.classify("6L Access Controlled Highway (Pkg 2)", ["x"], kind.get, []) == ("access_controlled_name", None)
    assert MC.classify("Kona Expressway from Km 0.1", [], kind.get, []) == ("expressway_name", None)
    assert MC.expressway_unit("dme", ["vme", "dme"], "p1") == "dme"
    assert MC.expressway_unit(None, ["ec-sec", "ec"], "p1") == "ec"  # counted once per top-level corridor
    assert MC.expressway_unit(None, [], "p1") == "p1"  # a standalone package counts on its own


def test_official_list_entries_are_sourced_and_valid():
    off = MC.load_official()
    assert len(off) >= 10
    for e in off:
        assert e["corridor"].startswith("corridor-") and e["source"] and e["source_url"].startswith("https://")
        assert e["listed_as"]


def test_kanpur_lucknow_override_is_an_expressway():
    o = {x.id: x for x in C.load_overrides()}["kanpur-lucknow-expressway"]
    assert o.kind == "expressway" and o.upc_codes == ["N/01006"] and o.nh == ["NE-6"]


def _extra_rows():
    base = next(r for r in FIX["registry"] if r["public_id"] == "nhai-n-01008-01002-gj")
    road = {**base, "id": "nhai:N/04003/15001/PB", "native_id": "N/04003/15001/PB", "public_id": "nhai-n-04003-15001-pb",
            "name": "6L Access controlled Amritsar-Bhatinda Greenfield highway (Pkg-1)", "nh": "754A",
            "corridor": "Amritsar Bhatinda Jamnagar", "phase": "Economic Corridors", "states": ["Punjab"]}
    kl = {**base, "id": "nhai:N/01006/01003/UP", "native_id": "N/01006/01003/UP", "public_id": "nhai-n-01006-01003-up",
          "name": "6L Elevated Kanpur - Lucknow (Exeressway) Pkg-1 from Km. 10+980 to Km. 28+500", "nh": "NE-6",
          "corridor": None, "states": ["Uttar Pradesh"], "geometry": None}
    bypass = {**base, "id": "nhai:N/04011/04005/PB", "native_id": "N/04011/04005/PB", "public_id": "nhai-n-04011-04005-pb",
              "name": "Development of 6-lane Greenfield Southern Ludhiana Bypass from intersection with NH-44 near Village "
                      "Rajgarh to intersection with Delhi Katra Expressway (NE-5)", "nh": "44", "corridor": "Ludhiana Ajmer",
              "phase": "Economic Corridors", "states": ["Punjab"]}
    return [road, kl, bypass]


def test_augment_stamps_expressway_on_rows_cards_and_route_files(engine, tmp_path, monkeypatch):
    from infra_tracker import citizen_export as ce
    load_fixture(engine, extra_rows=_extra_rows())
    C.rebuild(engine, log=lambda *_: None)
    with engine.connect() as conn:
        rows = [r for r in registry.load_rows(conn) if r["agency"] == "NHAI"]
    feats = [{"type": "Feature", "properties": {"id": r["public_id"], "status": "x"}, "geometry": json.loads(r["geometry"])}
             for r in rows if r.get("geometry")]
    result = {"files": {"index.json": {"files": {"geo": {"nhai": {"path": "geo/nhai.geojson", "bytes": 0}}},
                                       "freshness": {"nhai_datalake": {"last_snapshot_date": "2026-11-09"}}},
                        "projects.min.json": {"rows": [{"id": r["public_id"]} for r in rows]},
                        "geo/nhai.geojson": ce._dump_geo({"type": "FeatureCollection", "features": feats})},
              "pmtiles": {"layers": {"nhai": {"type": "FeatureCollection",
                                              "features": json.loads(json.dumps(feats))}}}}
    for r in rows:
        result["files"][f"projects/{r['public_id']}.json"] = {"events": []}
    monkeypatch.setattr("infra_tracker.tender_export.build_rows", lambda conn, today: ([], {}))
    EX.augment(result, tmp_path / "test.db", TODAY, ce.CONTRACT_VERSION)  # the engine fixture's file
    f = result["files"]
    mn = {r["id"]: r for r in f["projects.min.json"]["rows"]}
    # a VME package (section under the Delhi–Mumbai Expressway), a Dholera package, the Kanpur–Lucknow NE-6 package
    for pid in ("nhai-n-01001-06001-gj", "nhai-n-01008-01002-gj", "nhai-n-01006-01003-up"):
        assert mn[pid]["expressway"] is True and f[f"projects/{pid}.json"]["expressway"] is True, pid
    assert mn["nhai-n-01006-01003-up"]["corridor"] == "corridor-kanpur-lucknow-expressway"
    assert mn["nhai-n-01001-06001-gj"]["expressway_via"] == "corridor_kind"
    assert mn["nhai-n-01001-06001-gj"]["expressway_unit"] == "corridor-delhi-mumbai-expressway"  # one DME, not its sections
    # "Access controlled" in the package's own name makes it one; "Greenfield" alone does not
    assert mn["nhai-n-04003-15001-pb"]["expressway"] is True
    assert mn["nhai-n-04003-15001-pb"]["expressway_via"] == "access_controlled_name"
    assert mn["nhai-n-04011-04005-pb"]["expressway"] is False and mn["nhai-n-04011-04005-pb"]["expressway_via"] is None
    fc = json.loads(f["geo/nhai.geojson"])
    x = {g["properties"]["id"] for g in fc["features"] if g["properties"].get("x") == 1}
    assert "nhai-n-01001-06001-gj" in x and "nhai-n-04003-15001-pb" in x and "nhai-n-04011-04005-pb" not in x
    assert all("x" not in g["properties"] for g in fc["features"] if g["properties"]["id"] not in x)
    assert result["files"]["index.json"]["files"]["geo"]["nhai"]["bytes"] == len(f["geo/nhai.geojson"])
    pm = {g["properties"]["id"]: g["properties"].get("x") for g in result["pmtiles"]["layers"]["nhai"]["features"]}
    assert pm["nhai-n-01001-06001-gj"] == 1 and pm["nhai-n-04011-04005-pb"] is None
    cm = {r["id"]: r for r in f["corridors.min.json"]["rows"]}
    assert cm["corridor-vadodara-mumbai-expressway"]["expressway"] is True
    assert cm["corridor-kanpur-lucknow-expressway"]["expressway"] is True and cm["corridor-kanpur-lucknow-expressway"]["kind"] == "expressway"
    xs = f["index.json"]["enrichment"]["expressways"]
    assert xs["packages"] == sum(1 for r in mn.values() if r["expressway"]) and xs["with_route"] == len(x)
    assert xs["units"] == len({r["expressway_unit"] for r in mn.values() if r["expressway"]}) == len(xs["groups"])
    assert xs["by_via"]["access_controlled_name"] == 1
