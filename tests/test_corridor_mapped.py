"""A metro line mapped station by station (corridor_mapped.py): official names, positions by preference, the line
from OpenStreetMap ways whatever their tag with estimates between, packages and marks. Synthetic data only."""
import json

import pytest

from infra_tracker import corridor_draw as D
from infra_tracker import corridor_lines as L
from infra_tracker import corridor_mapped as M

LAT = 28.5
DX = 0.01  # about 0.98 km of longitude at this latitude


def _xy(k):  # a point k steps east along the line
    return [77.0 + k * DX, LAT]


def _metro():
    return {
        "ways": [
            # proposed, from a stub beyond the first station (an extension the line leaves off) to station 2
            {"id": 1, "tags": {"railway": "proposed", "proposed": "subway", "name": "A to C (Phase 4)"},
             "coords": [_xy(-1), _xy(0), _xy(1), _xy(2)]},
            # works in tunnel, station 2 to the ramp (a way of no stated kind: kept because it is named)
            {"id": 2, "tags": {"railway": "construction", "tunnel": "yes", "name": "A to C (Phase 4)"},
             "coords": [_xy(2), _xy(3)]},
            # works on viaduct, the ramp to a little short of station 5: the last stretch is not mapped
            {"id": 3, "tags": {"railway": "construction", "bridge": "construction", "name": "A to C (Phase 4)"},
             "coords": [_xy(3), _xy(4), _xy(4.5)]},
        ],
        "stations": [
            {"id": "node/10", "tags": {"railway": "construction", "construction": "station", "name": "Alpha"},
             "lon": _xy(0)[0], "lat": LAT},
            {"id": "node/11", "tags": {"railway": "construction", "construction": "station", "name": "Bravo stn"},
             "lon": _xy(1)[0], "lat": LAT},
        ],
    }


def _points():
    return {
        "node/20": {"id": "node/20", "name": "Charlie", "tag": "place=suburb", "lon": _xy(2)[0], "lat": LAT + 0.004},
        "node/21": {"id": "node/21", "name": "Echo", "tag": "place=suburb", "lon": _xy(6)[0], "lat": LAT},
        "way/30": {"id": "way/30", "name": "Echo Depot", "tag": "railway=depot", "lon": _xy(6.3)[0], "lat": LAT - 0.004},
    }


def _spec(**over):
    line = {
        "id": "l", "name": "Golden Line: Alpha – Echo", "metro_line": "test-line", "official_km": 5.9,
        "km_source": "doc", "osm_ways": [1, 2, 3], "structure": "underground",
        "stations": [
            {"name": "Alpha", "source": "doc", "osm": "node/10", "interchange": ["Blue Line"]},
            {"name": "Bravo", "source": "doc", "osm": "node/11"},
            {"name": "Charlie", "source": "doc", "near": "node/20"},
            {"name": "Delta", "source": "doc", "between": True},
            {"name": "Echo", "source": "doc", "near": "node/21"},
        ],
        "marks": [{"id": "ramp", "kind": "ramp", "name": "Charlie ramp", "osm_junction": [2, 3], "source": "doc"},
                  {"id": "depot", "kind": "depot", "name": "Echo Depot", "osm": "way/30", "source": "doc"}],
        "packages": [{"code": "P-1", "from": "Alpha", "to": "Bravo", "km": 1.0, "source": "doc"},
                     {"code": "P-2", "from": "Bravo", "to": "ramp", "km": 2.0, "contractor": "Builder Ltd",
                      "source": "doc"},
                     {"code": "P-3", "from": "ramp", "to": "Echo", "km": 3.0, "source": "doc"}],
        "chainages": [{"what": "ramp", "km": 2.9, "source": "doc"}],
    }
    line.update(over)
    return {"id": "test", "agency": "AG", "sources": [{"id": "doc", "title": "An official answer"}], "lines": [line]}


def _build(**over):
    fc, built = M.build(_spec(**over), _metro(), _points())
    return fc, built[0]


def test_curve_passes_through_every_station():
    ctrl = [[77.0, 28.5], [77.01, 28.505], [77.02, 28.5], [77.03, 28.507]]
    c = M.catmull_rom(ctrl)
    for p in ctrl:
        assert min(D.km_between(p, q) for q in c) < 0.001
    assert D.line_km(c) < 1.3 * D.line_km(ctrl)


def test_line_from_ways_whatever_the_tag_then_estimated_to_the_end():
    fc, b = _build()
    s = b["summary"]
    kinds = [p["kind"] for p in b["pieces"]]
    assert kinds[:-1] == ["osm"] * (len(kinds) - 1) and kinds[-1] == "estimate"
    assert b["pieces"][-1]["from"].startswith("end of OpenStreetMap way") and b["pieces"][-1]["to"] == "Echo"
    # the stub beyond Alpha is left off: the line starts at its first station
    assert b["stations"][0]["chainage_km"] == 0.0
    assert s["gaps"] == [] and s["check"] == "ok" and abs(s["diff_pct"]) < 15
    assert s["km_by_kind"]["estimate"] == pytest.approx(1.47, abs=0.05)


def test_positions_by_preference_and_sources_kept():
    _fc, b = _build()
    st = {s["name"]: s for s in b["stations"]}
    assert st["Alpha"]["confidence"] == "osm" and "node/10" in st["Alpha"]["position_source"]
    assert "Bravo stn" in st["Bravo"]["position_source"]       # OSM's own name kept beside the official one
    assert st["Charlie"]["confidence"] == "estimate" and "put on the mapped line" in st["Charlie"]["position_source"]
    assert st["Charlie"]["lat"] == pytest.approx(LAT, abs=1e-6)  # moved onto the way, not left at the suburb
    assert st["Delta"]["confidence"] == "estimate"
    lo, hi = st["Charlie"]["chainage_km"], st["Echo"]["chainage_km"]
    assert st["Delta"]["chainage_km"] == pytest.approx((lo + hi) / 2, abs=0.002)
    assert [s["order"] for s in b["stations"]] == [1, 2, 3, 4, 5]
    assert st["Alpha"]["interchange"] == ["Blue Line"]


def test_every_name_needs_an_official_source():
    sp = _spec()
    sp["lines"][0]["stations"][1]["source"] = "blog"
    with pytest.raises(ValueError, match="unknown source"):
        M.build(sp, _metro(), _points())
    sp = _spec()
    del sp["lines"][0]["stations"][1]["source"]
    with pytest.raises(ValueError, match="no official source"):
        M.build(sp, _metro(), _points())


def test_marks_packages_and_chainage_checks():
    fc, b = _build()
    marks = {m["id"]: m for m in b["marks"]}
    assert marks["ramp"]["chainage_km"] == pytest.approx(3 * 0.977, abs=0.03)   # where tunnel way meets viaduct way
    assert "way 2" in marks["ramp"]["position_source"] and "tunnel=yes" in marks["ramp"]["position_source"]
    assert marks["depot"]["on_line"] is False
    pk = {p["code"]: p for p in b["packages"]}
    # a station at a boundary belongs to the package that ends there; the first station to the first package
    assert pk["P-1"]["stations"] == ["Alpha", "Bravo"]
    assert pk["P-2"]["stations"] == ["Charlie"]
    assert pk["P-2"]["to_name"] == "Charlie ramp" and pk["P-2"]["contractor"] == "Builder Ltd"
    assert pk["P-3"]["stations"][-1] == "Echo"
    assert sum(p["drawn_km"] for p in b["packages"]) == pytest.approx(b["summary"]["drawn_km"], abs=0.01)
    c = b["summary"]["chainage_checks"][0]
    assert c["what"] == "ramp" and c["diff_km"] == pytest.approx(c["drawn_km"] - 2.9)
    feats = {f["properties"]["feature"] for f in fc["features"]}
    assert feats == {"segment", "station", "mark", "package"}


def test_track_and_works_ways_join_into_one_line_kept_apart_by_kind():
    """A line under works whose finished stretches contributors re-tagged (subway between construction ways): the
    ways are followed end to end, nothing is estimated between them, and each stretch keeps its kind."""
    metro = _metro()
    metro["ways"][1]["tags"] = {"railway": "subway", "tunnel": "yes", "name": "A to C (Phase 4)"}   # re-tagged
    _fc, built = M.build(_spec(), metro, _points())
    b = built[0]
    kinds = [p["kind"] for p in b["pieces"]]
    assert "track" in kinds and kinds[-1] == "estimate" and kinds.count("estimate") == 1
    track = [p for p in b["pieces"] if p["kind"] == "track"]
    assert sum(D.line_km(p["coords"]) for p in track) == pytest.approx(0.977, abs=0.02)   # way 2 only
    assert all(p["ways"] == [2] for p in track)
    assert b["summary"]["gaps"] == []
    # the whole line is as long as when every way had one kind
    _fc, b0 = _build()
    assert b["summary"]["drawn_km"] == pytest.approx(b0["summary"]["drawn_km"], abs=0.005)


def test_station_at_an_official_distance_from_the_one_before():
    st = _spec()["lines"][0]["stations"]
    st[3] = {"name": "Delta", "source": "doc", "between": True, "after_km": 0.4, "after_source": "doc"}
    _fc, b = _build(stations=st)
    s = {x["name"]: x for x in b["stations"]}
    assert s["Delta"]["chainage_km"] == pytest.approx(s["Charlie"]["chainage_km"] + 0.4, abs=0.002)
    assert "0.4 km along the drawn line after Charlie" in s["Delta"]["position_source"]
    st[3]["after_km"] = 50.0          # never past the next station
    _fc, b = _build(stations=st)
    s = {x["name"]: x for x in b["stations"]}
    assert s["Delta"]["chainage_km"] < s["Echo"]["chainage_km"] and "held short of Echo" in s["Delta"]["position_source"]


def test_package_boundary_at_a_station_and_stations_of_another_package():
    marks = [{"id": "b", "kind": "boundary", "name": "Charlie station", "station": "Charlie", "offset_km": -0.1,
              "source": "doc"}]
    packages = [{"code": "P-1", "from": "Alpha", "to": "b", "source": "doc", "not_stations": ["Alpha"]},
                {"code": "P-2", "from": "b", "to": "Echo", "source": "doc"}]
    _fc, b = _build(marks=marks, packages=packages)
    m = b["marks"][0]
    charlie = next(x for x in b["stations"] if x["name"] == "Charlie")
    assert m["chainage_km"] == pytest.approx(charlie["chainage_km"] - 0.1, abs=0.001)
    assert "100 m short of its centre" in m["position_source"]
    pk = {p["code"]: p for p in b["packages"]}
    assert pk["P-1"]["stations"] == ["Bravo"]                     # Alpha is another package's (an extension's)
    assert pk["P-2"]["stations"] == ["Charlie", "Delta", "Echo"]   # the package that builds the station has it


def test_visible_gaps_are_flagged():
    a = [[77.0, LAT], [77.01, LAT]]
    b = [[77.016, LAT], [77.03, LAT]]     # about 590 m on
    g = M.gaps([a, b])
    assert len(g) == 1 and 550 < g[0]["m"] < 650
    assert M.gaps([a, [[77.0101, LAT], [77.02, LAT]]]) == []


def test_corridor_lines_reads_a_mapped_line(tmp_path):
    fc, _b = _build()
    D.write(fc, tmp_path / "mapped.geojson")
    c = L.load(tmp_path)["test-line"]
    assert c["mapped"] and len(c["osm"]) >= 3 and len(c["estimate"]) == 1
    assert [s["name"] for s in c["stations"]] == ["Alpha", "Bravo", "Charlie", "Delta", "Echo"]
    assert [p["code"] for p in c["packages"]] == ["P-1", "P-2", "P-3"] and len(c["marks"]) == 2
    g = L.as_geom("test-line", c)
    assert g["corridor"]["mapped"] and g["corridor"]["stations"][0]["interchange"] == ["Blue Line"]


def test_street_context_keeps_roads_and_places_near_the_line():
    osm = {"roads": [{"id": 1, "hw": "primary", "name": "Main Road", "nodes": [[1, 77.0, 28.49], [2, 77.05, 28.49]]},
                     {"id": 2, "hw": "residential", "name": "Lane", "nodes": [[3, 77.0, 28.5], [4, 77.01, 28.5]]},
                     {"id": 3, "hw": "trunk", "name": "Far Road", "nodes": [[5, 78.0, 29.0], [6, 78.1, 29.0]]}],
           "points": [{"name": "Charlie", "tag": "place=suburb", "lon": 77.02, "lat": 28.5},
                      {"name": "Cafe", "tag": "amenity=cafe", "lon": 77.02, "lat": 28.5}]}
    ctx = M.context([_xy(0), _xy(5)], osm)
    assert [r[1] for r in ctx["roads"]] == ["Main Road"] and ctx["roads"][0][0] == 1
    assert ctx["places"] == [["Charlie", 0, 77.02, 28.5]]


def test_write_context(tmp_path):
    p = M.write_context("x", {"roads": [], "places": []}, tmp_path)
    assert json.loads(p.read_text()) == {"roads": [], "places": []}


def test_stations_under_works_tagged_with_lifecycle_prefixes():
    """Namma Metro's stations under works carry construction:railway=station and no railway=* tag: the metro scan keeps
    them (a suburban railway's, which names no metro, it does not), and a spec credits the tag it has."""
    from infra_tracker import corridor_osm as O
    uc = {"construction:railway": "station", "construction:public_transport": "station", "construction": "station",
          "subway": "yes", "name": "Horamavu (u/c)", "network": "Namma Metro"}
    assert O.metro_station(uc)
    assert O.metro_station({"proposed:railway": "station", "proposed": "station", "name": "Kadabagere",
                            "network": "Namma Metro"})
    assert not O.metro_station({"construction:railway": "station", "train": "yes", "name": "Kanakanagar",
                                "network": "Bengaluru Suburban Railway"})
    metro = _metro()
    metro["stations"].append({"id": "node/12", "tags": {**uc, "name": "Charlie (u/c)"}, "lon": _xy(2)[0], "lat": LAT})
    st = _spec()["lines"][0]["stations"]
    st[2] = {"name": "Charlie", "source": "doc", "osm": "node/12"}
    _fc, built = M.build(_spec(stations=st), metro, _points())
    c = next(x for x in built[0]["stations"] if x["name"] == "Charlie")
    assert c["confidence"] == "osm" and "construction:railway=station" in c["position_source"]


def test_propose_matches_lifecycle_nodes_and_other_names():
    metro = _metro()
    metro["stations"] += [
        {"id": "node/12", "tags": {"construction:railway": "station", "name": "Charlie (u/c)", "subway": "yes"},
         "lon": _xy(2)[0], "lat": LAT},
        {"id": "node/13", "tags": {"railway": "station", "station": "subway", "name": "S.G. Palya",
                                   "alt_name": "Delta"}, "lon": _xy(3)[0], "lat": LAT},
    ]
    res = M.propose(["Alpha", "Charlie", "Delta"], metro, {}, (76.9, 28.4, 77.2, 28.6))
    rows = {r["name"]: r for r in res["stations"]}
    assert rows["Charlie"]["osm"] == "node/12" and rows["Charlie"]["kind"] == "works" and rows["Charlie"]["score"] == 0
    assert rows["Delta"]["osm"] == "node/13" and rows["Delta"]["kind"] == "running" and rows["Delta"]["score"] == 1


def test_last_station_where_the_mapped_line_ends():
    """A terminal with no station node or place of its name: at the end of the given way, away from the first
    station (never back at the line's start), marked as an estimate."""
    st = _spec()["lines"][0]["stations"][:4]
    st.append({"name": "Echo", "source": "doc", "at_way_end": 3})
    _fc, b = _build(stations=st, marks=[], packages=[], chainages=[])
    e = b["stations"][-1]
    assert e["confidence"] == "estimate" and "where OpenStreetMap way 3 ends" in e["position_source"]
    assert [e["lon"], e["lat"]] == pytest.approx(_xy(4.5))
    assert e["chainage_km"] == pytest.approx(b["summary"]["drawn_km"], abs=0.01)


def test_line_from_the_agency_drawing_with_stations_at_its_chainage(tmp_path):
    # the drawing's centre line from chainage -20 m, about 5.9 km east; stations and a ramp at the drawing's chainages
    official = tmp_path / "off.geojson"
    official.write_text(json.dumps({"type": "FeatureCollection", "features": [
        {"type": "Feature", "properties": {"ch_start_m": -20.0, "drawing": "plan.dwg"},
         "geometry": {"type": "LineString", "coordinates": [_xy(k / 10) for k in range(0, 61)]}}]}))
    st = [{"name": "Alpha", "source": "doc", "osm": "node/10"},
          {"name": "Bravo", "source": "doc", "chainage_m": 960.0, "position_source": "drawing: CH 0+960"},
          {"name": "Charlie", "source": "doc", "chainage_m": 3900.0}]
    marks = [{"id": "ramp", "kind": "ramp", "name": "Ramp", "chainage_m": 2900.0, "source": "doc"}]
    pk = [{"code": "P", "from": "Alpha", "to": "Charlie", "source": "doc", "not_stations": ["Alpha"]}]
    _fc, built = M.build(_spec(stations=st, marks=marks, packages=pk, official_line=str(official), osm_ways=[]),
                         _metro(), _points())
    b = built[0]
    assert [p["kind"] for p in b["pieces"]] == ["official"]
    by = {s["name"]: s for s in b["stations"]}
    assert by["Bravo"]["confidence"] == "official" and abs(by["Bravo"]["chainage_km"] - 0.98) < 0.005
    assert abs(by["Charlie"]["chainage_km"] - 3.92) < 0.005 and by["Bravo"]["position_source"] == "drawing: CH 0+960"
    assert abs(b["marks"][0]["chainage_km"] - 2.92) < 0.005 and b["marks"][0]["on_line"]
    assert b["packages"][0]["stations"] == ["Bravo", "Charlie"]
    # a chainage off the drawn line is refused; a mark's chainage needs the drawing's line
    with pytest.raises(ValueError, match="off the drawn line"):
        M.build(_spec(stations=st[:2] + [{"name": "Charlie", "source": "doc", "chainage_m": 9000.0}], marks=[],
                      packages=[], official_line=str(official), osm_ways=[]), _metro(), _points())
    with pytest.raises(ValueError, match="official_line"):
        M.build(_spec(marks=marks, packages=[]), _metro(), _points())


def test_first_station_where_the_mapped_line_begins():
    """The line's first station with no node of its name: at the end of the given way away from the next station
    OpenStreetMap places (way 1 begins at the stub before Alpha)."""
    st = [{"name": "Start", "source": "doc", "at_way_end": 1}] + _spec()["lines"][0]["stations"][1:3]
    _fc, b = _build(stations=st, marks=[], packages=[], chainages=[])
    s = b["stations"][0]
    assert s["confidence"] == "estimate" and [s["lon"], s["lat"]] == pytest.approx(_xy(-1))


def test_line_ends_that_are_not_stations():
    """A dead end past the last station (role "end"): drawn as part of the line, so the length check measures what
    the official length counts, written as a mark of kind "end" and never as a station; stations alone are numbered
    and belong to packages."""
    st = [{"name": "Way start", "role": "end", "source": "doc", "at_way_end": 1, "way_node": "first"}] + \
        _spec()["lines"][0]["stations"][:2]
    pk = [{"code": "P", "from": "Way start", "to": "Bravo", "source": "doc"}]
    fc, b = _build(stations=st, marks=[], packages=pk, chainages=[], official_km=3.0)
    by = {s["name"]: s for s in b["stations"]}
    assert [by["Way start"]["lon"], by["Way start"]["lat"]] == pytest.approx(_xy(-1))
    assert by["Way start"]["order"] is None and [by["Alpha"]["order"], by["Bravo"]["order"]] == [1, 2]
    # the line runs from the way's first node (one step before Alpha) to Bravo: about 2 steps
    assert b["summary"]["drawn_km"] == pytest.approx(2 * D.km_between(_xy(0), _xy(1)), abs=0.02)
    feats = [f["properties"] for f in fc["features"]]
    assert [f["name"] for f in feats if f["feature"] == "station"] == ["Alpha", "Bravo"]
    end = next(f for f in feats if f["feature"] == "mark")
    assert end["kind"] == "end" and end["name"] == "Way start"
    assert b["packages"][0]["stations"] == ["Alpha", "Bravo"]
    # the site's line takes the stations only
    c = L._blank({"agency": "AG"})
    for f in fc["features"]:
        L._mapped(c, f["properties"], f["geometry"], L.config.REPO_ROOT / "x.geojson")
    assert [s["name"] for s in c["stations"]] == ["Alpha", "Bravo"]
    with pytest.raises(ValueError, match="comes first or last"):
        _build(stations=[st[1], st[0], st[2]], marks=[], packages=[], chainages=[])


def test_a_ring_line_closes_where_it_began():
    # Thane's ring metro: two ways that together close on themselves; the drawing runs from a station on the ring all
    # the way round, and an end where it began is at the ring's end, not back at its start
    a = [_xy(0), _xy(2), [77.02, LAT + 0.02]]
    b = [[77.02, LAT + 0.02], [77.0, LAT + 0.02], _xy(0)]
    metro = {"ways": [{"id": 1, "tags": {"railway": "proposed"}, "coords": a},
                      {"id": 2, "tags": {"railway": "proposed"}, "coords": b}],
             "stations": [{"id": "node/10", "tags": {"railway": "proposed", "name": "Start"}, "lon": _xy(0)[0],
                           "lat": LAT},
                          {"id": "node/11", "tags": {"railway": "proposed", "name": "East"}, "lon": _xy(2)[0],
                           "lat": LAT},
                          {"id": "node/12", "tags": {"railway": "proposed", "name": "North"}, "lon": 77.01,
                           "lat": LAT + 0.02}]}
    line = {"id": "ring", "metro_line": "ring-line", "official_km": 8.0, "km_source": "doc", "osm_ways": [1, 2],
            "structure": "elevated",
            "stations": [{"name": "Start", "source": "doc", "osm": "node/10"},
                         {"name": "East", "source": "doc", "osm": "node/11"},
                         {"name": "North", "source": "doc", "osm": "node/12"},
                         {"name": "Ring closes", "role": "end", "source": "doc", "at_way_end": 2, "way_node": "last"}]}
    spec = {"id": "t", "sources": [{"id": "doc", "title": "x"}], "lines": [line]}
    _fc, built = M.build(spec, metro, {})
    ring = D.line_km(a) + D.line_km(b)
    s = built[0]["summary"]
    assert abs(s["drawn_km"] - ring) < 0.02 and s["gaps"] == []
    assert [st["chainage_km"] for st in s["stations"]][-1] == pytest.approx(s["drawn_km"], abs=0.02)
