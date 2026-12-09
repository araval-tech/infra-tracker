"""Style v2 of the line pictures (owner, 9 December 2026): the street map's data (corridor_basemap), the richer street
context of a mapped line (corridor_mapped.context with a basemap) and the picture (corridor_style2)."""
import json

from infra_tracker import corridor_basemap as B
from infra_tracker import corridor_mapped as M
from infra_tracker import corridor_style2 as S2


def test_landmark_categories():
    assert B.category({"amenity": "hospital"}) == "hospital"
    assert B.category({"amenity": "place_of_worship"}) == "worship"
    assert B.category({"amenity": "college"}) == "education"
    assert B.category({"historic": "tomb"}) == "sight"
    assert B.category({"shop": "mall"}) == "mall"
    assert B.category({"amenity": "bus_station"}) == "bus"
    assert B.category({"railway": "station"}) == "rail"
    # a metro station is the metro layer's, not a landmark
    assert B.category({"railway": "station", "station": "subway"}) is None
    assert B.category({"railway": "station", "network": "Delhi Metro"}) is None
    assert B.category({"amenity": "cafe"}) is None


def test_area_kinds_and_size():
    assert B.area_kind([("leisure", "park")]) == "green"
    assert B.area_kind([("natural", "water"), ("leisure", "park")]) == "water"
    assert B.area_kind([("building", "yes")]) is None
    # a square of ~111 m a side near the equator: ~1.2 ha
    ring = [(77.0, 0.0), (77.001, 0.0), (77.001, 0.001), (77.0, 0.001)]
    assert 1.1 < B._area_ha(ring) < 1.35


def _line():
    return [[77.0, 28.5], [77.02, 28.5], [77.04, 28.5]]


def test_richer_context_from_the_basemap():
    osm = {"roads": [{"id": 1, "hw": "primary", "name": "Main Road", "nodes": [[1, 77.0, 28.49], [2, 77.05, 28.49]]}],
           "points": [{"name": "Charlie", "tag": "place=suburb", "lon": 77.02, "lat": 28.5}]}
    bm = {"lang": "hi",
          "roads": [[4, "Lane", "", [[77.01, 28.501], [77.012, 28.501]]],          # near the line: kept
                    [4, "Far Lane", "", [[77.02, 28.53], [77.021, 28.53]]],        # 3 km off: dropped
                    [1, "Main Road", "मेन रोड", [[77.0, 28.49], [77.05, 28.49]]]],  # a major road: not a street
          "areas": [["green", [[[77.01, 28.49], [77.02, 28.49], [77.02, 28.495], [77.01, 28.495], [77.01, 28.49]]]]],
          "waterways": [["Canal", [[77.0, 28.51], [77.04, 28.51]]]],
          "landmarks": [["hospital", "City Hospital", "सिटी अस्पताल", 77.03, 28.502, 1.0],
                        ["mall", "Far Mall", "", 79.0, 20.0, 3.0]],
          "places": [["Charlie", 0, 77.02, 28.5, "चार्ली"]]}
    metro = {"relations": [{"tags": {"name": "Yellow Line", "colour": "#ffdf00"}, "ways": [10]},
                           {"tags": {"name": "Pink Line (A - B)"}, "ways": [11]}],
             "ways": [{"id": 10, "tags": {"railway": "subway"}, "coords": [[77.02, 28.49], [77.02, 28.51]]},
                      {"id": 11, "tags": {"railway": "subway"}, "coords": [[77.03, 28.49], [77.03, 28.51]]},
                      {"id": 12, "tags": {"railway": "subway"}, "coords": [[77.0, 28.5], [77.04, 28.5]]},
                      {"id": 13, "tags": {"railway": "construction"}, "coords": [[77.0, 28.5], [77.04, 28.5]]}],
             "stations": [{"tags": {"name": "Hauz Khas", "railway": "station"}, "lon": 77.02, "lat": 28.5}]}
    ctx = M.context(_line(), osm, basemap=bm, metro=metro, skip_ways={12})
    assert [r[1] for r in ctx["roads_minor"]] == ["Lane"]
    assert [a[0] for a in ctx["areas"]] == ["green"] and [w[0] for w in ctx["waterways"]] == ["Canal"]
    assert [lm[1] for lm in ctx["landmarks"]] == ["City Hospital"] and ctx["landmarks"][0][2] == "सिटी अस्पताल"
    assert ctx["local_names"] == {"places": {"Charlie": "चार्ली"}}
    # the running lines in their colours (the route's colour, else the colour its name gives), not our own line's ways
    assert sorted(m[0] for m in ctx["metro"]["lines"]) == ["#e0558f", "#ffdf00"]
    assert ctx["metro"]["stations"] == [["Hauz Khas", 77.02, 28.5]]
    # without a basemap: the context as before
    assert set(M.context(_line(), osm)) == {"bbox", "roads", "places", "attribution", "source", "made_at"}


def _fc(kinds=("osm", "estimate")):
    feats = []
    pts = _line()
    for i, k in enumerate(kinds):
        feats.append({"type": "Feature", "properties": {"feature": "segment", "line": "t", "kind": k,
                                                         "metro_line": "test-line"},
                      "geometry": {"type": "LineString", "coordinates": pts[i:i + 2]}})
    for name, c, conf in (("Alpha", pts[0], "osm"), ("Bravo", pts[1], "estimate"), ("Charlie", pts[2], "osm")):
        feats.append({"type": "Feature", "properties": {"feature": "station", "line": "t", "name": name,
                                                         "confidence": conf, "interchange": []},
                      "geometry": {"type": "Point", "coordinates": c}})
    feats.append({"type": "Feature", "properties": {"feature": "package", "line": "t", "code": "P-1",
                                                     "from_name": "Alpha", "to_name": "Charlie",
                                                     "stations": ["Alpha", "Bravo", "Charlie"]},
                  "geometry": {"type": "LineString", "coordinates": pts}})
    return {"lines": [{"id": "t", "name": "Test Line (Blue Line)"}], "features": feats, "names_credit": "the agency"}


def test_picture_marks_every_station_and_dashes_only_the_estimate():
    ctx = {"roads": [[0, "Ring Road", [[77.0, 28.49], [77.05, 28.49]]]], "places": [["Charlie Town", 0, 77.02, 28.51]],
           "areas": [], "waterways": [], "landmarks": [], "roads_minor": [], "metro": {"lines": [], "stations": []}}
    svg = S2.package_picture(_fc(), ctx, "t", "P-1")
    assert svg.startswith("<svg") and svg.count(">M</text>") == 3       # one roundel per station
    assert svg.count(">≈</text>") == 1                                  # the estimated one, marked
    # the drawn piece solid, the estimated piece dashed (whole line pale, then the package at full strength)
    assert svg.count('stroke-dasharray="12 8"') == 2
    assert "P-1 · Alpha – Charlie" in svg and "Map data © OpenStreetMap contributors" in svg
    assert "CHARLIE TOWN" in svg
    json.dumps(ctx)


def test_similarity_fit_recovers_rotation_scale_and_shift():
    import math
    from infra_tracker import corridor_cad as C
    src = [(0, 0), (1000, 0), (1000, 2000), (-500, 700)]
    th = math.radians(-53.5)

    def f(p):
        return (250000 + 0.001 * (math.cos(th) * p[0] - math.sin(th) * p[1]),
                2556000 + 0.001 * (math.sin(th) * p[0] + math.cos(th) * p[1]))
    fit = C.fit_similarity(src, [f(p) for p in src])
    assert abs(fit["scale"] - 0.001) < 1e-9 and abs(fit["rotation_deg"] + 53.5) < 1e-6
    assert max(fit["residuals_m"]) < 1e-6
    x, y = fit["apply"]((300, 400))
    assert math.dist((x, y), f((300, 400))) < 1e-6
