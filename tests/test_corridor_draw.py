"""Corridor drawing (corridor_draw.py): name matching, routing and its straight-line fallback, package cuts and length
checks, on small synthetic data (never the real OpenStreetMap extract)."""
import json

import pytest

from infra_tracker import corridor_draw as D
from infra_tracker import corridor_viaduct as V
from infra_tracker import corridor_pictures as Pic

X0, Y0 = 72.50, 23.00          # synthetic area; 0.01 deg is about 1.02 km east-west and 1.11 km north-south


def pt(name, lon, lat, kind="place", tag="place=suburb", pid=None, names=()):
    return {"id": pid or f"node/{abs(hash((name, lon, lat))) % 10**9}", "name": name, "names": list(names),
            "kind": kind, "tag": tag, "lon": lon, "lat": lat}


_ids = iter(range(1, 10**6))


def road(coords, hw="primary", name="", ref="", ids=None):
    ids = ids or [next(_ids) for _ in coords]
    return {"id": next(_ids), "hw": hw, "name": name, "ref": ref,
            "nodes": [[i, x, y] for i, (x, y) in zip(ids, coords)]}


def straight_road(x0, y0, x1, y1, n=11, **kw):
    return road([(x0 + (x1 - x0) * k / (n - 1), y0 + (y1 - y0) * k / (n - 1)) for k in range(n)], **kw)


# ------------------------------------------------------------------------------------------------ names
def test_names_ignore_spacing_spelling_and_added_words():
    assert D.squash("Bapu Nagar") == D.squash("Bapunagar")
    assert D.squash("Veer Sawarkar Sports Complex") == D.squash("Vir Savarkar Sports Complex")
    assert D.squash("New Faizal Nagar") == D.squash("New Faisal Nagar")
    v = dict(D.variants("Bapu Nagar North"))
    assert "bapu nagar" in v and v["bapu nagar"] == "north"
    assert [x for x, _c in D.variants("Godhavi Dead End")][-1] == "godhavi"
    assert "faisal nagar" in [x for x, _c in D.variants("New Faisal Nagar")]


def test_full_name_beats_a_shortened_one_and_kind_breaks_ties():
    gaz = D.Gazetteer([pt("Maninagar East", X0, Y0),
                       pt("Maninagar Bus stop", X0 + 0.02, Y0, kind="amenity", tag="amenity=bus_station")])
    best = gaz.match("Maninagar East")[0]
    assert best.point["name"] == "Maninagar East" and best.confidence == "locality"
    gaz = D.Gazetteer([pt("Naranpura", X0, Y0), pt("Naranpura Cross Road", X0 + 0.004, Y0, kind="junction",
                                                       tag="junction=yes")])
    best = gaz.match("Naranpura")[0]
    assert best.point["name"] == "Naranpura Cross Road" and best.confidence == "landmark"


def test_addresses_are_the_last_resort_and_longer_names_match_by_words():
    gaz = D.Gazetteer([pt("Sagar Hospital, Bapunagar", X0, Y0, kind="amenity", tag="amenity=hospital"),
                       pt("Bapunagar Approach", X0 + 0.01, Y0, kind="public_transport",
                          tag="public_transport=platform")])
    assert gaz.match("Bapu Nagar")[0].point["name"] == "Bapunagar Approach"
    only_addr = D.Gazetteer([pt("Sagar Hospital, Bapunagar", X0, Y0, kind="amenity", tag="amenity=hospital")])
    c = only_addr.match("Bapu Nagar")[0]
    assert c.rank == 6 and c.confidence == "locality"
    gaz = D.Gazetteer([pt("DPS - Delhi Public School, Bopal", X0, Y0, kind="amenity", tag="amenity=school")])
    c = gaz.match("DPS Bopal")[0]
    assert c.tier == 3 and c.confidence == "landmark"
    assert D.Gazetteer([pt("Arihant Agency", X0, Y0, kind="shop", tag="shop=convenience")]).match("Arihant Nagar") == []


def _line_points(names_specs):
    return [D.Point(name=s["name"], pkg=0, spec=s) for s in names_specs]


def test_a_namesake_off_the_line_is_rejected_and_left_unplaced():
    existing = {D.squash("A"): {"name": "A", "lon": X0, "lat": Y0}, D.squash("C"): {"name": "C", "lon": X0 + 0.03, "lat": Y0}}
    gaz = D.Gazetteer([pt("Civil Hospital", X0 + 0.30, Y0 + 0.20, kind="amenity", tag="amenity=hospital")])
    pts = _line_points([{"name": "A", "existing": "A"}, {"name": "Civil Hospital"}, {"name": "C", "existing": "C"}])
    D.place_points(pts, gaz, existing)
    assert not pts[1].placed and "namesake" in pts[1].reason
    # with a second candidate on the line, that one is used
    gaz = D.Gazetteer([pt("Civil Hospital", X0 + 0.30, Y0 + 0.20, kind="amenity", tag="amenity=hospital"),
                       pt("Civil Hospital", X0 + 0.015, Y0 + 0.002, kind="amenity", tag="amenity=hospital")])
    pts = _line_points([{"name": "A", "existing": "A"}, {"name": "Civil Hospital"}, {"name": "C", "existing": "C"}])
    D.place_points(pts, gaz, existing)
    assert pts[1].placed and pts[1].lon == pytest.approx(X0 + 0.015)


def test_compass_word_picks_the_candidate_furthest_that_way():
    gaz = D.Gazetteer([pt("Bapunagar Water Tank", X0, Y0, kind="man_made", tag="man_made=water_tower"),
                       pt("Bapunagar Police Station", X0 + 0.002, Y0 + 0.008, kind="amenity", tag="amenity=police")])
    pts = _line_points([{"name": "Bapu Nagar South"}, {"name": "Bapu Nagar North"}])
    D.place_points(pts, gaz, {})
    assert pts[0].lat == pytest.approx(Y0) and pts[1].lat == pytest.approx(Y0 + 0.008)
    assert pts[0].confidence == pts[1].confidence == "locality"


def test_owner_correction_and_existing_station_win():
    existing = {D.squash("APMC"): {"name": "APMC", "lon": X0, "lat": Y0}}
    pts = _line_points([{"name": "APMC", "existing": "APMC"}, {"name": "Piplaj", "lonlat": [X0 + 0.01, Y0]}])
    D.place_points(pts, D.Gazetteer([pt("Piplaj", X0 + 0.5, Y0)]), existing)
    assert pts[0].confidence == "exact" and pts[1].confidence == "owner" and pts[1].lon == X0 + 0.01


def test_a_circle_matched_only_by_its_place_moves_to_the_nearest_major_junction():
    roads = [straight_road(X0 - 0.02, Y0, X0 + 0.02, Y0, name="Thaltej Road", hw="secondary"),
             straight_road(X0 + 0.006, Y0 - 0.02, X0 + 0.006, Y0 + 0.02, name="SP Ring Road", hw="trunk")]
    # make the crossing one shared node
    cross = 777001
    roads[0]["nodes"].insert(6, [cross, X0 + 0.006, Y0])
    roads[1]["nodes"].insert(5, [cross, X0 + 0.006, Y0])
    g = D.Graph(roads)
    pts = _line_points([{"name": "Shilaj Circle"}])
    D.place_points(pts, D.Gazetteer([pt("Shilaj", X0, Y0 + 0.001)]), {}, g)
    assert pts[0].lon == pytest.approx(X0 + 0.006) and pts[0].lat == pytest.approx(Y0)
    assert pts[0].how["method"].startswith("name, then the nearest major-road junction")


# ------------------------------------------------------------------------------------------------ routing
def _grid():
    """An L of roads: east along y=Y0 then north along x=X0+0.03."""
    return [straight_road(X0, Y0, X0 + 0.03, Y0, ids=list(range(100, 111))),
            straight_road(X0 + 0.03, Y0, X0 + 0.03, Y0 + 0.03, ids=[110] + list(range(111, 121)))]


def test_road_path_follows_the_roads():
    g = D.Graph(_grid())
    seg = D.connect(g, {"name": "a", "lon": X0, "lat": Y0}, {"name": "b", "lon": X0 + 0.03, "lat": Y0 + 0.006})
    assert seg.method == "road"
    by_road = D.km_between((X0, Y0), (X0 + 0.03, Y0)) + D.km_between((X0 + 0.03, Y0), (X0 + 0.03, Y0 + 0.006))
    assert seg.km == pytest.approx(by_road, rel=0.02)
    assert [X0 + 0.03, Y0] in seg.coords                     # it turns the corner


def test_straight_line_when_no_road_is_near_or_roads_do_not_connect_or_detour():
    g = D.Graph(_grid())
    far = D.connect(g, {"name": "a", "lon": X0, "lat": Y0}, {"name": "b", "lon": X0 + 0.5, "lat": Y0 + 0.5})
    assert far.method == "straight" and "within" in far.note
    # two road pieces with no link: only the bigger one is the network, the other point is too far from it
    g2 = D.Graph([straight_road(X0, Y0, X0 + 0.01, Y0), straight_road(X0 + 0.05, Y0 + 0.05, X0 + 0.051, Y0 + 0.05, n=2)])
    gap = D.connect(g2, {"name": "a", "lon": X0, "lat": Y0}, {"name": "b", "lon": X0 + 0.0505, "lat": Y0 + 0.05})
    assert gap.method == "straight"
    # the L detours: corner to corner is 4.3 km straight but 6.4 km by road (more than 1.3x): straight line
    det = D.connect(g, {"name": "a", "lon": X0, "lat": Y0}, {"name": "b", "lon": X0 + 0.03, "lat": Y0 + 0.03},
                    rt=V.Routing(max_detour_ratio=1.3))
    assert det.method == "straight" and "detour" in det.note
    assert D.connect(g, {"name": "a", "lon": X0, "lat": Y0}, {"name": "b", "lon": X0 + 0.03, "lat": Y0},
                     via="straight", note="river bridge").note == "river bridge"


def test_chain_passes_close_stations_without_a_spur():
    g = D.Graph([straight_road(X0, Y0, X0 + 0.05, Y0, n=51)])
    stations = [{"lon": X0, "lat": Y0 + 0.002}, {"lon": X0 + 0.02, "lat": Y0 + 0.003},
                {"lon": X0 + 0.0203, "lat": Y0 - 0.003}, {"lon": X0 + 0.05, "lat": Y0}]
    chosen, paths = V.chain(g, stations, [0.45] * len(stations), V.Routing())
    assert all(p for p in paths)
    total = sum(D.line_km([g.xy[n] for n in p]) for p in paths)
    assert total == pytest.approx(D.km_between((X0, Y0), (X0 + 0.05, Y0)), rel=0.05)


def test_walk_along_a_named_road_for_a_length():
    r = straight_road(X0, Y0, X0, Y0 - 0.2, n=201, name="Sardar Patel Ring Road", hw="trunk")
    g = D.Graph([r, straight_road(X0, Y0, X0 + 0.05, Y0, name="Thaltej Road", ids=[r["nodes"][0][0]] + [next(_ids) for _ in range(10)])])
    coords, km = D.walk_along(g, (X0, Y0), "Sardar Patel Ring Road", 10.0, "south")
    assert km == pytest.approx(10.0, abs=0.35)
    assert coords[-1][1] < Y0 - 0.08


# ------------------------------------------------------------------------------------------------ lines, cuts, checks
def _spec(**over):
    spec = {
        "id": "test", "title": "Test", "sources": [{"id": "s", "title": "Tender", "date": "2026-10-01", "url": "u",
                                                   "where": "clause"}],
        "lines": [{
            "id": "l", "name": "A – D",
            "packages": [
                {"number": 1, "title": "Construction of 2 km Elevated Viaduct from A to B, including 2 stations",
                 "km": 2.0, "stations": 2,
                 "points": [{"name": "A", "existing": "A", "source": "s", "ch": 0.0},
                            {"name": "B", "source": "s", "ch": 2000.0}]},
                {"number": 2, "title": "Construction of 2 km Elevated Viaduct from C to D, including 2 stations",
                 "km": 2.0, "stations": 2,
                 "points": [{"name": "C", "source": "s"}, {"name": "D", "existing": "D", "source": "s", "ch": 4000.0}]},
            ],
            "checks": [{"from": "A", "to": "D", "km": 4.0, "source": "s"}],
        }],
    }
    spec.update(over)
    return spec


def _osm(points):
    return {"roads": [straight_road(X0, Y0, X0 + 0.04, Y0, n=41)], "points": points, "source": "test.pbf",
            "sha256": "x", "bytes": 1, "made_at": "2026-12-09"}


EXISTING = {D.squash("A"): {"name": "A", "lon": X0, "lat": Y0}, D.squash("D"): {"name": "D", "lon": X0 + 0.04, "lat": Y0}}


def test_packages_cut_at_placed_stations_and_lengths_checked():
    osm = _osm([pt("B", X0 + 0.02, Y0 + 0.001), pt("C", X0 + 0.03, Y0 + 0.001)])
    fc, drawn = D.build(_spec(), osm, EXISTING)
    p1, p2 = (f["properties"] for f in fc["features"])
    whole = D.km_between((X0, Y0), (X0 + 0.04, Y0))
    assert p1["drawn_km"] + p2["drawn_km"] == pytest.approx(whole, abs=0.05)
    assert p1["drawn_km"] == pytest.approx(whole / 2, abs=0.1)
    assert p1["length_ok"] is True and p1["off_pct"] == pytest.approx((p1["drawn_km"] - 2) / 2 * 100, abs=0.1)
    assert p1["name"] == "A – B" and p1["estimated"] is True
    assert p1["attribution"] == "Map data © OpenStreetMap contributors"
    st = {s["name"]: s for s in p1["stations"]}
    assert st["A"]["confidence"] == "exact" and st["B"]["confidence"] == "locality"
    assert st["B"]["sources"][0]["title"] == "Tender" and "where" not in st["B"]["sources"][0]
    assert fc["sources"][0]["where"] == "clause"
    assert fc["checks"][0]["ok"] is True and fc["checks"][0]["drawn_km"] == pytest.approx(whole, abs=0.05)


def test_a_package_off_by_more_than_the_tolerance_fails():
    spec = _spec()
    spec["lines"][0]["packages"][0]["km"] = 1.2       # drawn ~2.05 km: +70 %
    fc, _ = D.build(spec, _osm([pt("B", X0 + 0.02, Y0), pt("C", X0 + 0.03, Y0)]), EXISTING)
    p1 = fc["features"][0]["properties"]
    assert p1["length_ok"] is False and p1["off_pct"] > 15
    assert D.summary_rows(fc)[0]["length_ok"] is False


def test_unplaced_boundary_cut_by_chainage_else_halfway():
    osm = _osm([pt("C", X0 + 0.03, Y0)])            # B is in no map data
    fc, drawn = D.build(_spec(), osm, EXISTING)
    p1 = fc["features"][0]["properties"]
    whole = D.km_between((X0, Y0), (X0 + 0.04, Y0))
    assert p1["to"]["placed"] is False and p1["to"]["cut"].startswith("chainage 2000")
    assert p1["drawn_km"] == pytest.approx(whole * 2000 / 4000, abs=0.05)
    assert {s["name"]: s for s in p1["stations"]}["B"]["why_not_placed"]
    spec = _spec()
    del spec["lines"][0]["packages"][0]["points"][1]["ch"]
    fc, _ = D.build(spec, osm, EXISTING)
    p1 = fc["features"][0]["properties"]
    assert p1["to"]["cut"].startswith("halfway between A and C")
    assert p1["drawn_km"] == pytest.approx(D.km_between((X0, Y0), (X0 + 0.03, Y0)) / 2, abs=0.05)


def test_straight_stretches_are_marked_on_the_feature():
    spec = _spec()
    spec["lines"][0]["packages"][1]["points"][0]["via"] = "straight"
    spec["lines"][0]["packages"][1]["points"][0]["via_note"] = "river bridge"
    fc, _ = D.build(spec, _osm([pt("B", X0 + 0.02, Y0), pt("C", X0 + 0.03, Y0 + 0.004)]), EXISTING)
    p2 = fc["features"][1]["properties"]
    p1 = fc["features"][0]["properties"]
    assert any(s["method"] == "straight" and s["note"] == "river bridge" for s in p1["segments"] + p2["segments"])
    assert p1["straight"] or p2["straight"]


def test_spec_sources_must_exist(tmp_path):
    bad = tmp_path / "bad.toml"
    bad.write_text('id = "x"\n[[lines]]\nid = "l"\nname = "l"\n[[lines.packages]]\nnumber = 1\nkm = 1\n'
                   'points = [{ name = "A", source = "nope" }]\n', encoding="utf-8")
    with pytest.raises(ValueError, match="unknown source"):
        D.load_spec(bad)


def test_written_file_is_geojson_with_one_feature_per_line(tmp_path):
    fc, _ = D.build(_spec(), _osm([pt("B", X0 + 0.02, Y0), pt("C", X0 + 0.03, Y0)]), EXISTING)
    out = tmp_path / "c.geojson"
    D.write(fc, out)
    back = json.loads(out.read_text(encoding="utf-8"))
    assert back["type"] == "FeatureCollection" and len(back["features"]) == 2
    assert sum(1 for ln in out.read_text(encoding="utf-8").splitlines() if ln.startswith('{"type":"Feature"')) == 2


def test_package_name_from_the_tender_title():
    assert D.package_name("Construction of 4.62 km Elevated Viaduct from Dudheshwar to Vadaj, including 3 Nos.") == \
        "Dudheshwar – Vadaj"
    assert D.package_name("Construction of 10.26 km Elevated Viaduct from Thaltej Gam Dead End to Godhavi Dead End, "
                          "including 8 Nos.") == "Thaltej Gam Dead End – Godhavi Dead End"


def test_check_picture_has_the_credit_and_hollow_low_confidence_dots():
    fc, _ = D.build(_spec(), _osm([pt("B", X0 + 0.02, Y0), pt("C", X0 + 0.03, Y0)]), EXISTING)
    svg = Pic.picture(fc, _osm([]), [[[X0, Y0 + 0.01], [X0 + 0.04, Y0 + 0.01]]], [], title="Test")
    assert "Map data © OpenStreetMap contributors" in svg and svg.startswith("<svg")
    assert f'fill="{Pic.PAL["panel"]}" stroke="{Pic.colour(1)}"' in svg   # B: locality, hollow


def test_osm_line_mapped_twice_keeps_one_track_and_joins_its_ways():
    a = [[X0, Y0], [X0 + 0.02, Y0]]
    b = [[X0 + 0.02, Y0], [X0 + 0.04, Y0]]
    twin = [[X0, Y0 + 0.0001], [X0 + 0.04, Y0 + 0.0001]]      # the other track, 11 m away
    kept = D.drop_parallel([a, b, twin])
    assert len(kept) == 1 and kept[0] == twin                     # the longest way covers both others
    parts = D.join_parts(D.drop_parallel([a, b]))
    assert len(parts) == 1 and parts[0][0] == [X0, Y0] and parts[0][-1] == [X0 + 0.04, Y0]
    far = [[X0, Y0 + 0.05], [X0 + 0.01, Y0 + 0.05]]
    assert len(D.join_parts([a, far])) == 2


def test_a_short_way_linking_two_kept_ways_is_kept_unless_it_parallels_one():
    # Rapid Metro Gurugram: a 58 m piece of track between the main line's end and the link to the loop lies within
    # 25 m of both ends, but it is the line itself: kept, so the line joins up
    main = [[X0, Y0], [X0 + 0.02, Y0]]
    link = [[X0 + 0.02, Y0], [X0 + 0.02, Y0 + 0.0005]]          # 55 m north
    loop = [[X0 + 0.02, Y0 + 0.0005], [X0 + 0.03, Y0 + 0.0005]]
    parts = D.join_parts(D.drop_parallel([main, link, loop], gap_m=25.0))
    assert len(parts) == 1 and parts[0][-1] == [X0 + 0.03, Y0 + 0.0005]
    # two ways joining the same gap, one per track: the second (its ends the kept ways' ends) parallels the first
    twin = [[X0 + 0.02, Y0], [X0 + 0.02004, Y0 + 0.00025], [X0 + 0.02, Y0 + 0.0005]]
    mid = [[X0 + 0.02003, Y0], [X0 + 0.02003, Y0 + 0.0005]]       # the other track's link, 3 m east
    kept = D.drop_parallel([main, loop, mid, twin])
    assert sum(1 for k in kept if k in (mid, twin)) == 1
