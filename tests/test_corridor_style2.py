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
    # a metro line in several reaches (Nagpur Phase 2): one context around all of them, the streets near any reach and
    # none along the gap between two reaches
    far = [[77.10, 28.50], [77.12, 28.50]]
    bm2 = {**bm, "roads": bm["roads"] + [[4, "Gap Lane", "", [[77.06, 28.501], [77.062, 28.501]]],
                                       [4, "Far Reach Lane", "", [[77.11, 28.501], [77.112, 28.501]]]]}
    two = M.context([_line(), far], osm, basemap=bm2, metro=metro)
    assert sorted(r[1] for r in two["roads_minor"]) == ["Far Reach Lane", "Lane"]
    assert two["bbox"][2] > 77.12 and two["bbox"][0] < 77.0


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


def test_context_keeps_within_its_budget_by_trimming():
    # many streets near and far: a tight budget takes a deeper level (fewer, closer streets)
    import gzip
    osm = {"roads": [], "points": []}
    # zigzag lanes (no simplification removes their points), 0.67 to 1.1 km south of the line
    roads = [[4, f"Lane {i}", "", [[77.0 + i * 0.0004 + (0.0002 if j % 2 else 0.0), 28.490 + j * 0.0001]
                                   for j in range(40)]] for i in range(100)]
    bm = {"lang": "hi", "roads": roads, "areas": [], "waterways": [], "places": [],
          "landmarks": [[k, f"{k} {i}", "", 77.01 + i * 0.0001, 28.501, 0.0] for i in range(30)
                        for k in ("hospital", "worship", "education")]}
    big = M.context(_line(), osm, basemap=bm, budget_kb=10_000)
    small = M.context(_line(), osm, basemap=bm, budget_kb=2)
    assert big["level"] == 0 and small["level"] > 0
    assert len(small["roads_minor"]) < len(big["roads_minor"])
    assert len(gzip.compress(json.dumps(small, separators=(",", ":")).encode(), 9)) <= 2 * 1024 or small["level"] == 4
    # landmarks of every kind, in turn (a city's hospitals alone would fill the list)
    kinds = [lm[0] for lm in big["landmarks"][:6]]
    assert kinds == ["hospital", "education", "worship"] * 2


def test_a_drawn_corridor_in_the_mapped_shape_and_its_pictures(tmp_path, monkeypatch):
    drawn = {"features": [{"type": "Feature", "geometry": {"type": "LineString", "coordinates": _line()},
                           "properties": {"metro_line": "x-ring", "corridor_name": "Ring", "package": 4,
                                          "basis": "estimate", "name": "Alpha – Charlie",
                                          "from": {"name": "Cut A"}, "to": {"name": "Cut B"},
                                          "stations": [{"name": "Alpha", "placed": True, "lon": 77.0, "lat": 28.5,
                                                        "confidence": "exact", "role": "station"},
                                                       {"name": "Bravo", "placed": True, "lon": 77.02, "lat": 28.5,
                                                        "confidence": "locality"},
                                                       {"name": "Gone", "placed": False}]}}]}
    fc = S2.from_drawn(drawn)
    pk = next(f["properties"] for f in fc["features"] if f["properties"]["feature"] == "package")
    assert (pk["code"], pk["from_name"], pk["to_name"]) == ("Package 4", "Alpha", "Charlie")
    conf = {f["properties"]["name"]: f["properties"]["confidence"] for f in fc["features"]
            if f["properties"]["feature"] == "station"}
    assert conf == {"Alpha": "official", "Bravo": "estimate"}
    seg = next(f["properties"] for f in fc["features"] if f["properties"]["feature"] == "segment")
    assert seg["kind"] == "estimate" and S2.slug("Package 4") == "package-4" and S2.slug("P1A-UGC(R)") == "p1a-ugc-r"
    # the export's pictures: rendered once, then from the cache
    (tmp_path / "x-ring.json").write_text(json.dumps({"roads": [], "places": [], "areas": [], "waterways": [],
                                                      "landmarks": [], "roads_minor": []}))
    monkeypatch.setattr(S2, "drawings_by_line", lambda directory=None: {"x-ring": (fc, "x-ring")})
    monkeypatch.setattr(S2, "CACHE_DIR", tmp_path / "cache")
    calls = []

    def fake_png(svg, dest):
        calls.append(dest)
        dest.write_bytes(b"\x89PNG fake")
        return True
    monkeypatch.setattr(S2, "to_png", fake_png)
    out = S2.export_pictures({"x-ring", "other"}, tmp_path)
    assert list(out) == ["x-ring"] and out["x-ring"]["Package 4"] == b"\x89PNG fake" and len(calls) == 1
    S2.export_pictures({"x-ring"}, tmp_path)
    assert len(calls) == 1
