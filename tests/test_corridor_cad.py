"""Official alignments from CAD drawings (corridor_cad.py) and their use in the drawing: coordinates, labels,
centre-line choice, station placement and the official / estimated split; synthetic data only (no ezdxf, no DWG)."""
import json
import math

import pytest

from infra_tracker import corridor_cad as C
from infra_tracker import corridor_draw as D


def utm_forward(lon, lat, zone=43):
    """Snyder's forward transverse Mercator (WGS84), only to round-trip the inverse."""
    a, f = C.WGS84
    k0, e2 = 0.9996, f * (2 - f)
    ep2 = e2 / (1 - e2)
    lon0 = math.radians((zone - 1) * 6 - 180 + 3)
    p, l = math.radians(lat), math.radians(lon)
    N = a / math.sqrt(1 - e2 * math.sin(p) ** 2)
    T, Cc, A = math.tan(p) ** 2, ep2 * math.cos(p) ** 2, math.cos(p) * (l - lon0)
    M = a * ((1 - e2 / 4 - 3 * e2 ** 2 / 64 - 5 * e2 ** 3 / 256) * p - (3 * e2 / 8 + 3 * e2 ** 2 / 32 + 45 * e2 ** 3 / 1024) * math.sin(2 * p)
             + (15 * e2 ** 2 / 256 + 45 * e2 ** 3 / 1024) * math.sin(4 * p) - (35 * e2 ** 3 / 3072) * math.sin(6 * p))
    x = k0 * N * (A + (1 - T + Cc) * A ** 3 / 6 + (5 - 18 * T + T * T + 72 * Cc - 58 * ep2) * A ** 5 / 120) + 500000
    y = k0 * (M + N * math.tan(p) * (A * A / 2 + (5 - T + 9 * Cc + 4 * Cc * Cc) * A ** 4 / 24
                                     + (61 - 58 * T + T * T + 600 * Cc - 330 * ep2) * A ** 6 / 720))
    return x, y


def test_utm_43n_inverse():
    lon, lat = C.utm_to_lonlat(500000, 2544000)
    assert lon == pytest.approx(75.0) and 22.9 < lat < 23.1
    for lon0, lat0 in ((72.40, 23.02), (72.51, 23.05), (72.48, 22.95)):
        back = C.utm_to_lonlat(*utm_forward(lon0, lat0))
        assert back[0] == pytest.approx(lon0, abs=1e-6) and back[1] == pytest.approx(lat0, abs=1e-6)
    lon, lat = C.utm_to_lonlat(240000, 2550000)      # GMRC's package 1 drawing: around Bopal / Thaltej
    assert 72.45 < lon < 72.52 and 23.02 < lat < 23.08


def test_station_and_chainage_labels():
    assert C.parse_station_label("6\nCanal Road Station\nCH: -3695.953m") == {"name": "Canal Road", "ch": -3695.953}
    assert C.parse_station_label("2\nShilaj Circle\nCH: (-)2397.986m") == {"name": "Shilaj Circle", "ch": -2397.986}
    assert C.parse_station_label("4\nISRO BOPAL \nCH: -6077.961m")["name"] == "ISRO Bopal"
    assert C.parse_station_label("7\nBadrabad\nCH: 11799.985m")["ch"] == 11799.985
    assert C.parse_station_label("Radius =1500.000m") is None
    assert C.parse_chainage("-10+785.610") == pytest.approx(-10785.61)
    assert C.parse_chainage("2+050.000") == pytest.approx(2050.0)
    assert C.parse_chainage("Curve No.=1") is None


def test_middle_of_parallel_lines_is_the_centre_line():
    base = [(0.0, 0.0), (1000.0, 0.0)]
    lines = [[(x, y + off) for x, y in base] for off in (-4.0, 2.0, 0.0, -2.0, 4.0)] + [[(0, 50), (10, 50)]]
    assert C.pick_line(lines, "middle")[0][1] == 0.0
    assert C.length(C.pick_line(lines, "longest")) == pytest.approx(1000.0)


def test_stations_by_chainage_or_marker_and_schematics_dropped():
    line = [(0.0, 0.0), (1000.0, 0.0), (1000.0, 1000.0)]
    ticks = [(-5000.0 + s, (s, 15.0)) for s in (0, 100, 500, 900)]           # chainage labels beside the line
    labels = [{"name": "A", "ch": -4800.0, "label_xy": (200.0, 30.0)},
              {"name": "B", "ch": -3600.0, "label_xy": (1020.0, 380.0)},
              {"name": "A", "ch": -4800.0, "label_xy": (200.0, 30.0)},          # a duplicate
              {"name": "Far", "ch": -4000.0, "label_xy": (5000.0, 5000.0)}]     # a schematic strip elsewhere
    st, info = C.stations_on_line(line, labels, [], ticks)
    assert info["ch0"] == pytest.approx(-5000.0)
    assert [(s["name"], round(s["s"])) for s in st] == [("A", 200), ("B", 1400)]
    assert all(s["how"] == "chainage" for s in st)
    marker = [[(990.0, 600.0), (1010.0, 600.0)]]                              # a station marker across the line
    st, info = C.stations_on_line(line, [{"name": "M", "ch": 1600.0, "label_xy": (1030.0, 610.0)}], marker, [])
    assert st[0]["how"] == "station marker" and st[0]["s"] == pytest.approx(1600.0)


def _official_fc(tmp_path, spec):
    X0, Y0 = 72.50, 23.00
    coords = [[X0 + 0.04, Y0 + 0.0005], [X0, Y0 + 0.0005]]                 # GMRC's line runs the other way
    fc = {"type": "FeatureCollection", "features": [{
        "type": "Feature", "geometry": {"type": "LineString", "coordinates": coords},
        "properties": {"package": 1, "drawing": "test.dwg", "source": "s", "layer": "Horiz Linear", "crs": "utm43n",
                       "length_km": round(D.km_between(*coords), 3), "chainage": {"ch0": 0.0}, "datum_check": {},
                       "stations": [{"name": "B Station Road", "chainage_m": 2000.0, "lon": X0 + 0.02,
                                     "lat": Y0 + 0.0005, "km_from_start": 2.0, "placed_by": "chainage"}]}}]}
    path = tmp_path / "official.geojson"
    path.write_text(json.dumps(fc), encoding="utf-8")
    return path


def test_official_geometry_replaces_the_estimate(tmp_path, monkeypatch):
    from test_corridor_draw import EXISTING, _osm, _spec, pt   # the sibling test module (pytest puts tests/ on the path)
    spec = _spec()
    spec["lines"][0]["packages"] = spec["lines"][0]["packages"][:1]
    spec["lines"][0]["packages"][0]["points"].append({"name": "D", "existing": "D", "source": "s", "role": "end"})
    spec["lines"][0]["checks"] = []
    spec["official"] = [{"package": 1}]
    path = _official_fc(tmp_path, spec)
    monkeypatch.setattr(C, "official_path", lambda sp: path)
    fc, _ = D.build(spec, _osm([pt("B", 72.52, 23.0)]), EXISTING)
    p = fc["features"][0]["properties"]
    g = fc["features"][0]["geometry"]["coordinates"]
    assert p["estimated"] is False and p["source"] == "GMRC tender drawing test.dwg"
    assert g[0][0] < g[-1][0]                                                # turned to run A -> D like the spec
    assert [s["name"] for s in p["stations"]] == ["B Station Road"] and p["stations"][0]["confidence"] == "official"
    assert p["drawn_km"] == pytest.approx(D.km_between(*g), abs=0.01) and p["length_ok"] is False   # tender 2 km
    cmp = p["estimate_vs_official"]
    assert cmp["distance"]["median_m"] == pytest.approx(55, abs=10)          # the estimate ran 55 m south of it
    assert "B → B Station Road" in cmp["station_moves_m"]
    assert p["straight"] == [] and p["fallback"] == []
