"""The detail basemap (basemap.py; owner, 19 Dec 2026: "can't we be drawing in actual maps so that user can zoom in
and all", "so that everything looks connected"): which road is which kind and carries which number, from which zoom a
river, lake or place shows, the Survey of India land read back from the site's own basemap tiles, the clipping that
keeps OpenStreetMap's features to it, and a daily run that rebuilds only when something changed."""
from __future__ import annotations

import gzip
import json

import pytest

from infra_tracker import basemap as B


def test_road_numbers_are_read_as_the_markers_show_them():
    assert B.short_ref("NH 48") == "48"
    assert B.short_ref("NH48 / SH 5") == "48"         # a road with two numbers shows the first
    assert B.short_ref("NH-227A") == "227A"
    assert B.short_ref("NE-4") == "NE 4"
    assert B.short_ref("SH 17") == "SH 17"
    assert B.short_ref("MDR 12") == "" and B.short_ref("") == "" and B.short_ref("Ring Road") == ""


def test_each_road_gets_its_kind():
    assert B.road_kind(0, "NE 4", "Mumbai Pune Expressway") == B.EXPRESSWAY
    assert B.road_kind(0, "", "Agra Lucknow Expressway") == B.EXPRESSWAY
    assert B.road_kind(1, "NE 3", "") == B.EXPRESSWAY          # numbered NE, whatever its OSM class
    assert B.road_kind(0, "NH 48", "") == B.NATIONAL
    assert B.road_kind(0, "", "") == B.NATIONAL                # a trunk road with no number is still a main highway
    assert B.road_kind(1, "NH 5 / SH 2", "") == B.NATIONAL
    assert B.road_kind(1, "SH 17", "") == B.STATE
    assert B.road_kind(2, "SH-9", "") == B.STATE
    assert B.road_kind(1, "MDR 3", "") == B.MAJOR
    assert B.road_kind(2, "", "") == B.OTHER


def test_bigger_water_shows_from_a_lower_zoom():
    assert B.river_minzoom(2500) == 5 and B.river_minzoom(300) == 7 and B.river_minzoom(60) == 9
    assert B.river_minzoom(5) == 10
    assert B.water_minzoom(400) == 5 and B.water_minzoom(20) == 7 and B.water_minzoom(5) == 9
    assert B.water_minzoom(0.1) == 10
    # a 1 km x 1 km square near the equator is about 1 km2
    d = 1 / B.KM_PER_DEG
    assert abs(B.ring_km2([(0, 0), (d, 0), (d, d), (0, d), (0, 0)]) - 1.0) < 0.01


# ---- a vector tile with a polygon layer, encoded here (Mapbox Vector Tile 2.1)
def _varint(n: int) -> bytes:
    out = b""
    while True:
        b = n & 0x7F
        n >>= 7
        out += bytes([b | (0x80 if n else 0)])
        if not n:
            return out


def _field(num: int, wire: int, payload) -> bytes:
    key = _varint((num << 3) | wire)
    if wire == 0:
        return key + _varint(payload)
    return key + _varint(len(payload)) + payload


def _zz(n: int) -> int:
    return (n << 1) ^ (n >> 31)


def _ring_cmds(ring, cur):
    """MoveTo the first point, LineTo the rest (the closing point left out), ClosePath; returns (ints, cursor)."""
    out = [(1 & 7) | (1 << 3)]
    x0, y0 = cur
    out += [_zz(ring[0][0] - x0), _zz(ring[0][1] - y0)]
    x, y = ring[0]
    rest = ring[1:-1]
    out.append((2 & 7) | (len(rest) << 3))
    for px, py in rest:
        out += [_zz(px - x), _zz(py - y)]
        x, y = px, py
    out.append(7 | (1 << 3))
    return out, (x, y)


def _tile(layer: str, polygons: list[list], extent: int = 4096) -> bytes:
    feats = b""
    for rings in polygons:
        cmds, cur = [], (0, 0)
        for r in rings:
            c, cur = _ring_cmds(r, cur)
            cmds += c
        geom = b"".join(_varint(v) for v in cmds)
        feats += _field(2, 2, _field(3, 0, 3) + _field(4, 2, geom))
    lay = _field(15, 0, 2) + _field(1, 2, layer.encode()) + feats + _field(5, 0, extent)
    return _field(3, 2, lay)


def test_the_land_layer_is_read_from_a_vector_tile():
    # y down: the outer ring clockwise on screen (positive area), the hole the other way
    outer = [(0, 0), (4096, 0), (4096, 4096), (0, 4096), (0, 0)]
    hole = [(1000, 1000), (1000, 2000), (2000, 2000), (2000, 1000), (1000, 1000)]
    tile = _tile("states", [[outer]]) + _tile("land", [[outer, hole]])
    extent, rings = B.mvt_rings(tile, "land")
    assert extent == 4096 and rings == [outer, hole]
    assert B._signed_area(rings[0]) > 0 > B._signed_area(rings[1])
    assert B.mvt_rings(tile, "water") == (4096, [])


def test_the_land_comes_from_the_site_s_own_basemap(tmp_path):
    pytest.importorskip("shapely")
    pytest.importorskip("pmtiles")
    from pmtiles.tile import Compression, TileType, zxy_to_tileid
    from pmtiles.writer import write
    full = [(0, 0), (4096, 0), (4096, 4096), (0, 4096), (0, 0)]
    half = [(0, 0), (2048, 0), (2048, 4096), (0, 4096), (0, 0)]
    path = tmp_path / "basemap.pmtiles"
    with write(str(path)) as w:      # two z8 tiles side by side over central India: a full one, then half of the next
        for x, ring in ((180, full), (181, half)):
            w.write_tile(zxy_to_tileid(8, x, 112), gzip.compress(_tile("land", [[ring]]), mtime=0))
        w.finalize({"tile_type": TileType.MVT, "tile_compression": Compression.GZIP, "min_zoom": 8, "max_zoom": 8,
                    "min_lon_e7": 0, "min_lat_e7": 0, "max_lon_e7": 0, "max_lat_e7": 0, "center_zoom": 8,
                    "center_lon_e7": 0, "center_lat_e7": 0}, {})
    land = B.land(path)
    w_, s_, e_, n_ = land.bounds
    assert abs(w_ - (180 / 256 * 360 - 180)) < 1e-6 and abs(e_ - (181.5 / 256 * 360 - 180)) < 1e-6
    assert land.geom_type == "Polygon"          # the two tiles joined in one piece
    assert s_ < n_ and 20 < s_ < 25


def _context():
    e5 = B.E5

    def f(pts):
        return [round(v * e5) for p in pts for v in p]
    return {
        "made_at": "2026-12-13T00:00:00+00:00", "source": "test.osm.pbf",
        "roads": [[0, "NH 27", "", f([(80.0, 26.0), (80.1, 26.0)])],
                  [0, "NH 27", "", f([(80.1, 26.0), (80.2, 26.0)])],          # joins the piece before
                  [1, "SH 9", "", f([(80.0, 26.1), (80.2, 26.1)])],
                  [2, "", "", f([(80.0, 26.2), (80.2, 26.2)])],
                  [0, "NH 27", "", f([(80.0, 27.0), (80.1, 27.0)])]],         # out at sea: clipped away
        "rail": {"edges": [[1, 2, 0, 1000, f([(80.0, 26.3), (80.2, 26.3)])],
                           [2, 3, 3, 200, f([(80.0, 26.31), (80.01, 26.31)])],   # a yard: not drawn
                           [3, 4, 1, 900, f([(80.0, 26.4), (80.2, 26.4)])]]},
        "rivers": [["Ganga", f([(80.0, 26.5), (80.2, 26.5)])], ["Ganga", f([(80.2, 26.5), (87.0, 26.5)])],
                   ["", f([(80.0, 26.6), (80.05, 26.6)])]],
        "areas": [["water", [f([(80.0, 26.7), (80.05, 26.7), (80.05, 26.75), (80.0, 26.75), (80.0, 26.7),
                                (80.0, 26.7), (80.0, 26.7), (80.0, 26.7)])]],
                  ["green", [f([(80.0, 26.7), (80.1, 26.7), (80.1, 26.8), (80.0, 26.8), (80.0, 26.7)] * 2)]]],
        "places": [["Alpha", 0, round(80.0 * e5), round(26.0 * e5), {"hi": "अल्फा", "kn": "x"}],
                   ["Kheri", 3, round(80.1 * e5), round(26.05 * e5), {}],
                   ["Sea Town", 1, round(80.0 * e5), round(27.0 * e5), {}]],
    }


def test_the_layers_keep_what_the_map_draws(tmp_path):
    pytest.importorskip("shapely")
    from shapely.geometry import box
    keep = B.clipper(box(79.0, 25.0, 86.0, 26.9), km=1.0)
    out = B.layers(_context(), keep, log=lambda *_: None)
    roads = out["road"]
    nh = [f for f in roads if f["properties"].get("r") == "27"]
    assert len(nh) == 1 and nh[0]["geometry"]["type"] == "LineString"     # two pieces merged, the sea one gone
    assert nh[0]["tippecanoe"] == {"minzoom": 8}                            # numbers from zoom 8
    low = [f for f in roads if "maxzoom" in f["tippecanoe"]]
    assert {f["properties"]["k"] for f in low} == {B.NATIONAL}              # below 8: no number, merged by kind
    assert all("r" not in f["properties"] and f["tippecanoe"]["maxzoom"] == 7 for f in low)
    sh = [f for f in roads if f["properties"].get("r") == "SH 9"]
    assert sh and sh[0]["properties"]["k"] == B.STATE and sh[0]["tippecanoe"]["minzoom"] == 8
    other = [f for f in roads if f["properties"]["k"] == B.OTHER]
    assert other and "r" not in other[0]["properties"] and other[0]["tippecanoe"]["minzoom"] == 10
    assert sorted((f["properties"]["k"], f["tippecanoe"]["minzoom"]) for f in out["rail"]) == [(0, 6), (1, 8)]
    rivers = sorted(f["tippecanoe"]["minzoom"] for f in out["river"])
    assert rivers == [5, 5, 10]                                             # the whole Ganga is long; a nameless stub
    assert len(out["water"]) == 1 and out["water"][0]["tippecanoe"]["minzoom"] == 7   # 28 km2; forests are not drawn
    places = {f["properties"]["n"]: f for f in out["place"]}
    assert set(places) == {"Alpha", "Kheri"}                                # Sea Town lies outside the land
    assert places["Alpha"]["properties"] == {"n": "Alpha", "r": 0, "hi": "अल्फा"}   # the site's languages only
    assert places["Alpha"]["tippecanoe"]["minzoom"] == 9 and places["Kheri"]["tippecanoe"]["minzoom"] == 10


def test_a_line_leaving_the_land_is_cut_where_it_leaves():
    pytest.importorskip("shapely")
    from shapely.geometry import LineString, Point, Polygon, box
    keep = B.clipper(box(0, 0, 1, 1), km=0.0)
    cut = keep("line", LineString([(0.5, 0.5), (2.0, 0.5)]))
    assert cut is not None and abs(cut.bounds[2] - 1.0) < 1e-6
    assert keep("line", LineString([(2, 2), (3, 3)])) is None
    assert keep("point", Point(0.5, 0.5)) is not None and keep("point", Point(1.5, 0.5)) is None
    lake = Polygon([(0.9, 0.4), (1.3, 0.4), (1.3, 0.6), (0.9, 0.6)])
    assert keep("area", lake) is None          # its middle is out
    # widened by a kilometre: a coastal road just off the 1:16M outline still shows
    assert B.clipper(box(0, 0, 1, 1), km=1.0)("point", Point(1.005, 0.5)) is not None


def test_the_daily_run_rebuilds_only_when_something_changed(tmp_path, monkeypatch):
    ctx_file = tmp_path / "context.json.gz"
    soi = tmp_path / "basemap.pmtiles"
    out = tmp_path / "data"
    # no context on this machine: a note, not a failure, in the daily run
    res = B.build(out, context=ctx_file, soi=soi, if_changed=True, log=lambda *_: None)
    assert res["state"] == "skipped"
    with pytest.raises(FileNotFoundError):
        B.build(out, context=ctx_file, soi=soi, log=lambda *_: None)
    ctx_file.write_bytes(gzip.compress(json.dumps(_context()).encode()))
    soi.write_bytes(b"land")
    # no tippecanoe either: the same
    monkeypatch.setattr(B, "tippecanoe_cmd", lambda: None)
    assert B.build(out, context=ctx_file, soi=soi, if_changed=True, log=lambda *_: None)["state"] == "skipped"
    # a file built from these inputs: unchanged, nothing is run
    (out / "geo").mkdir(parents=True)
    (out / B.OUT_TILES).write_bytes(b"x" * 10)
    want = B.inputs(ctx_file, soi)
    (out / B.OUT_INFO).write_text(json.dumps({"inputs": want, "bytes": 10}))
    assert B.up_to_date(out, want)
    assert B.build(out, context=ctx_file, soi=soi, if_changed=True, log=lambda *_: None)["state"] == "unchanged"
    # a new context (or new rules: VERSION) is a rebuild
    monkeypatch.setattr(B, "VERSION", B.VERSION + 1)
    assert not B.up_to_date(out, B.inputs(ctx_file, soi))
    assert B.build(out, context=ctx_file, soi=soi, if_changed=True, log=lambda *_: None)["state"] == "skipped"
