"""Corridor drawings as metro line routes (corridor_lines.py): which parts are the agency's own, which ours, and when a
drawing stands in for OpenStreetMap."""
import json

from infra_tracker import corridor_lines as L


def _fc(tmp_path, name="city.geojson"):
    feats = [
        {"type": "Feature", "geometry": {"type": "LineString", "coordinates": [[72.40, 23.0], [72.45, 23.0]]},
         "properties": {"metro_line": "line-a", "agency": "GMRC", "estimated": False, "package": 1,
                        "source": "GMRC tender drawing a.dwg", "drawn_km": 5.1, "tender_km": 5.0,
                        "stations": [{"name": "One", "lon": 72.41, "lat": 23.0, "placed": True, "role": "station",
                                      "confidence": "official"}]}},
        {"type": "Feature", "geometry": {"type": "LineString", "coordinates": [[72.45, 23.0], [72.50, 23.0]]},
         "properties": {"metro_line": "line-a", "agency": "GMRC", "estimated": True, "package": 2,
                        "stations": [{"name": "Two", "lon": 72.47, "lat": 23.0, "placed": True, "role": "station"},
                                     {"name": "Three", "placed": False, "role": "station"},
                                     {"name": "Dead End", "lon": 72.5, "lat": 23.0, "placed": True, "role": "end"}]}},
        {"type": "Feature", "geometry": None, "properties": {"metro_line": "line-b", "estimated": True}},
        {"type": "Feature", "geometry": {"type": "LineString", "coordinates": [[0, 0], [1, 1]]}, "properties": {}},
    ]
    (tmp_path / name).write_text(json.dumps({"type": "FeatureCollection", "features": feats}), encoding="utf-8")
    (tmp_path / "city-official.geojson").write_text(json.dumps({"type": "FeatureCollection", "features": [
        {"type": "Feature", "geometry": {"type": "LineString", "coordinates": [[1, 1], [2, 2]]},
         "properties": {"metro_line": "line-z"}}]}), encoding="utf-8")
    return tmp_path


def test_official_and_estimated_parts_kept_apart(tmp_path):
    out = L.load(_fc(tmp_path))
    assert set(out) == {"line-a"}                       # no geometry, no line, and the *-official extracts are inputs
    a = out["line-a"]
    assert len(a["official"]) == 1 and len(a["estimate"]) == 1 and a["agency"] == "GMRC"
    assert a["sources"] == ["GMRC tender drawing a.dwg"]
    assert [s["name"] for s in a["stations"]] == ["One", "Two"]        # placed stations only, no ends
    assert 9.5 < a["length_km"] < 10.8 and 4.7 < a["official_km"] < 5.4


def test_drawing_stands_in_only_where_osm_has_no_route(tmp_path):
    corr = L.load(_fc(tmp_path))
    geoms, stations = {}, {}
    L.merge(geoms, stations, corr)
    assert geoms["line-a"]["source"] == "corridor" and geoms["line-a"]["corridor"]["official"]
    assert geoms["line-a"]["geometry"]["type"] == "MultiLineString" and len(geoms["line-a"]["geometry"]["coordinates"]) == 2
    assert [s["name"] for s in stations["line-a"]] == ["One", "Two"]
    osm = {"line-a": {"source": "osm_route", "geometry": {"type": "LineString", "coordinates": [[0, 0], [1, 1]]}}}
    L.merge(osm, {}, corr)
    assert osm["line-a"]["source"] == "osm_route"          # a mapped route is kept
    works = {"line-a": {"source": "osm_construction"}}
    L.merge(works, {}, corr)
    assert works["line-a"]["source"] == "corridor"         # only works mapped, the agency's drawing goes first


def test_specs_hold_back_unpublished_drawings(tmp_path):
    d = _fc(tmp_path)
    (d / "other.geojson").write_text(json.dumps({"type": "FeatureCollection", "features": [
        {"type": "Feature", "geometry": {"type": "LineString", "coordinates": [[72.4, 23.1], [72.5, 23.1]]},
         "properties": {"metro_line": "line-c", "estimated": True}},
        {"type": "Feature", "geometry": {"type": "LineString", "coordinates": [[72.4, 23.2], [72.5, 23.2]]},
         "properties": {"metro_line": "line-d", "estimated": True}}]}), encoding="utf-8")
    specs = tmp_path / "specs"
    specs.mkdir()
    (specs / "city.toml").write_text('out = "data/corridors/city.geojson"\npublish = false\n', encoding="utf-8")
    (specs / "other.toml").write_text('out = "data/corridors/other.geojson"\n[[lines]]\nmetro_line = "line-c"\n'
                                      'publish = false\n[[lines]]\nmetro_line = "line-d"\n', encoding="utf-8")
    assert set(L.load(d)) == {"line-a", "line-c", "line-d"}          # no spec dir given: nothing held back
    assert set(L.load(d, spec_dir=specs)) == {"line-d"}               # the whole file and one line held back
    assert L.held_back(specs) == ({"city.geojson"}, {"line-c"})


def _mapped_fc(tmp_path, check="ok", lines=None):
    """a line mapped station by station, about 10 km, with its length check"""
    feats = [{"type": "Feature", "geometry": {"type": "LineString", "coordinates": [[77.40, 23.2], [77.50, 23.2]]},
              "properties": {"feature": "segment", "metro_line": "line-m", "kind": "track", "agency": "AG",
                             "source": "OpenStreetMap contributors (finished track)"}},
             {"type": "Feature", "geometry": {"type": "Point", "coordinates": [77.40, 23.2]},
              "properties": {"feature": "station", "metro_line": "line-m", "name": "First", "confidence": "osm"}}]
    fc = {"type": "FeatureCollection", "method": "stations", "features": feats,
          "lines": lines or [{"id": "m", "metro_line": "line-m", "check": check}]}
    (tmp_path / "m.geojson").write_text(json.dumps(fc), encoding="utf-8")
    return L.load(tmp_path)


def test_a_mapped_line_replaces_a_route_of_its_open_stretch_only(tmp_path):
    corr = _mapped_fc(tmp_path)
    route = {"type": "LineString", "coordinates": [[77.40, 23.2], [77.43, 23.2]]}       # about 3 km: the open stretch
    geoms = {"line-m": {"source": "osm_route", "geometry": route, "length_km": 3.07}}
    stations = {"line-m": [{"name": "First (OSM)", "status": "open"}]}
    replaced = L.merge(geoms, stations, corr)
    g = geoms["line-m"]
    assert g["source"] == "corridor" and g["corridor"]["open"] == [route["coordinates"]]
    assert replaced == [{"line": "line-m", "route_km": 3.07, "drawn_km": corr["line-m"]["length_km"]}]
    assert stations["line-m"][0]["name"] == "First (OSM)"          # the line's own stations (and open states) stay
    # a route as long as the drawing stays; so does any route when the drawing fails its length check
    full = {"line-m": {"source": "osm_route", "geometry": {"type": "LineString", "coordinates": [[77.40, 23.2],
                                                                                                 [77.50, 23.2]]}}}
    assert L.merge(full, {}, corr) == [] and full["line-m"]["source"] == "osm_route"
    failing = _mapped_fc(tmp_path, check="fail")
    short = {"line-m": {"source": "osm_route", "geometry": route, "length_km": 3.07}}
    assert L.merge(short, {}, failing) == [] and short["line-m"]["source"] == "osm_route"


def test_a_mapped_line_replaces_a_route_far_off_its_official_length(tmp_path):
    # a loop line's route runs out and back (Rapid Metro Gurugram: 19.5 km for 11.6 km): the drawing that passes its
    # check replaces it, though it is shorter; a route within the band stays
    corr = _mapped_fc(tmp_path, lines=[{"id": "m", "metro_line": "line-m", "check": "ok", "official_km": 10.2}])
    assert corr["line-m"]["line_official_km"] == 10.2
    loop = {"type": "LineString", "coordinates": [[77.40, 23.2], [77.60, 23.2], [77.40, 23.2]]}   # about 41 km
    geoms = {"line-m": {"source": "osm_route", "geometry": loop, "length_km": 20.5}}
    assert [r["line"] for r in L.merge(geoms, {}, corr)] == ["line-m"]
    assert geoms["line-m"]["source"] == "corridor"
    near = {"line-m": {"source": "osm_route", "geometry": loop, "length_km": 12.0}}
    assert L.merge(near, {}, corr) == [] and near["line-m"]["source"] == "osm_route"


def test_a_line_drawn_in_reaches_passes_only_if_every_reach_does(tmp_path):
    reaches = [{"id": "r1", "metro_line": "line-m", "check": "ok", "official_km": 4.0},
               {"id": "r2", "metro_line": "line-m", "check": "fail", "official_km": 6.0}]
    corr = _mapped_fc(tmp_path, lines=reaches)
    assert corr["line-m"]["check"] == "fail" and corr["line-m"]["line_official_km"] == 10.0
    corr = _mapped_fc(tmp_path, lines=[{**r, "check": "ok"} for r in reaches])
    assert corr["line-m"]["check"] == "ok"
