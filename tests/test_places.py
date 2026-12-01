"""GeoNames places for the citizen map: selection, names, duplicates, state lookup, export wiring."""

import io
import json
import zipfile

import httpx

from infra_tracker import geo, places


def _row(gid, name, ascii_, lat, lon, code, pop, admin1="40", cls="P", cc="IN", admin2=""):
    r = [""] * 19
    r[0], r[1], r[2], r[4], r[5], r[6], r[7], r[8], r[10], r[11], r[14] = (
        str(gid), name, ascii_, str(lat), str(lon), cls, code, cc, admin1, admin2, str(pop))
    return r


def _alt(gid, lang, name, pref="", short="", colloq="", hist=""):
    return ["1", str(gid), lang, name, pref, short, colloq, hist, "", ""]


ROWS = [
    _row(1263780, "Karīmnagar", "Karimnagar", 18.43915, 79.12856, "PPLA2", 289821),
    _row(1269407, "Jagtiāl", "Jagtial", 18.79473, 78.91661, "PPLA2", 103930),
    _row(1258847, "Rāmgundam", "Ramgundam", 18.80084, 79.45206, "PPL", 452261),
    _row(9999001, "Rāmagundam", "Ramagundam", 18.755, 79.474, "PPL", 242979),  # same town, other spelling
    _row(9999002, "Tiny", "Tiny", 18.5, 79.0, "PPL", 5000),  # too small
    _row(9999003, "Old Fort", "Old Fort", 18.5, 79.0, "PPLH", 90000),  # historical
    _row(9999004, "Ward 12", "Ward 12", 18.44, 79.13, "PPLX", 90000),  # a section of a city
    _row(9999005, "Lake", "Lake", 18.5, 79.0, "LK", 0, cls="H"),  # not a populated place
    _row(1261481, "New Delhi", "New Delhi", 28.63576, 77.22445, "PPLC", 317797, admin1="07"),
    _row(1260607, "Panjim", "Panjim", 15.49574, 73.82624, "PPLA", 70991, admin1="33"),
    _row(9999006, "Nowhere", "Nowhere", 10.0, 70.0, "PPLA2", 0, admin1="22"),  # outside every polygon
]
ALT = [
    _alt(1263780, "hi", "करीमनगर"),
    _alt(1263780, "te", "కరీంనగర్", pref="1"),
    _alt(1263780, "te", "కరీం", short="1"),
    _alt(1269407, "te", "జగిత్యాల", hist="1"),  # historic: never used
    _alt(1261481, "en", "New Delhi", pref="1"),
]
SQUARE = {"type": "Polygon", "coordinates": [[[78, 17], [80.5, 17], [80.5, 20], [78, 20], [78, 17]]]}
STATES = geo.AreaIndex([("Telangana", SQUARE)])
ADMIN1 = {"40": "Telangana", "07": "Delhi", "33": "Goa", "22": "Puducherry"}


def _by_name(fc):
    return {f["properties"]["name"]: f for f in fc["features"]}


def test_selection_and_fields():
    fc = places.build(ROWS, ALT, ADMIN1, STATES)
    got = _by_name(fc)
    assert set(got) == {"Karimnagar", "Jagtial", "Ramgundam", "New Delhi", "Panaji", "Nowhere"}
    k = got["Karimnagar"]
    assert k["id"] == 1263780 and k["geometry"]["coordinates"] == [79.1286, 18.4392]
    assert k["properties"] == {"name": "Karimnagar", "names": {"hi": "करीमनगर", "te": "కరీంనగర్"},
                               "pop": 289821, "code": "PPLA2", "state": "Telangana"}
    assert got["Jagtial"]["properties"]["names"] == {}  # the only Telugu name is historic
    assert got["New Delhi"]["properties"]["state"] == "Delhi"  # outside the polygon: GeoNames admin1
    assert got["Nowhere"]["properties"]["pop"] is None
    assert fc["source"]["licence"] == "CC BY 4.0" and "GeoNames" in fc["source"]["attribution"]


def test_duplicate_spellings_merge_into_one_town():
    got = _by_name(places.build(ROWS, ALT, ADMIN1, STATES))
    assert "Ramagundam" not in got and got["Ramgundam"]["properties"]["pop"] == 452261
    assert places.name_key("Ramgundam") == places.name_key("Ramagundam")
    assert places.name_key("Koratla") == places.name_key("Korutla")
    assert places.name_key("Karimnagar") != places.name_key("Kamareddy")


def test_order_capitals_then_population():
    names = [f["properties"]["name"] for f in places.build(ROWS, ALT, ADMIN1, STATES)["features"]]
    assert names == ["New Delhi", "Panaji", "Ramgundam", "Karimnagar", "Jagtial", "Nowhere"]


def _zip(name, text):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("readme.txt", "readme")
        z.writestr(name, text)
    return buf.getvalue()


def _tsv(rows):
    return "".join("\t".join(r) + "\n" for r in rows)


def _write_originals(dest):
    dest.mkdir(parents=True)
    (dest / "IN.zip").write_bytes(_zip("IN.txt", _tsv(ROWS)))
    (dest / "alternatenames-IN.zip").write_bytes(_zip("IN.txt", _tsv(ALT)))
    (dest / "admin1CodesASCII.txt").write_text(_tsv([[f"IN.{k}", v, v, "1"] for k, v in ADMIN1.items()]))


def test_build_from_originals(tmp_path):
    assert places.build_from_originals(tmp_path / "none") is None
    dest = tmp_path / "geonames"
    _write_originals(dest)
    states_fc = {"features": [{"properties": {"name": "Telangana"}, "geometry": SQUARE}]}
    fc = places.build_from_originals(dest, states_fc)
    assert _by_name(fc)["Karimnagar"]["properties"]["state"] == "Telangana"
    assert len(fc["features"]) == 6


def test_fetch_stores_originals_with_sha256(tmp_path):
    bodies = {"/export/dump/IN.zip": _zip("IN.txt", _tsv(ROWS)),
              "/export/dump/alternatenames/IN.zip": _zip("IN.txt", _tsv(ALT)),
              "/export/dump/admin1CodesASCII.txt": b"IN.40\tTelangana\tTelangana\t1\n"}
    calls = []

    def handler(req):
        calls.append(req.url.path)
        return httpx.Response(200, content=bodies[req.url.path], headers={"last-modified": "Sat, 07 Nov 2026 02:50:26 GMT"})

    dest = tmp_path / "geonames"
    rec = places.fetch(dest, transport=httpx.MockTransport(handler))
    assert sorted(rec["files"]) == sorted(places.FILES) and places.verify(dest) == []
    assert rec["licence"] == "CC BY 4.0"
    assert (dest / "IN.zip.sha256").read_text().split()[0] == places.sha256_file(dest / "IN.zip")
    places.fetch(dest, transport=httpx.MockTransport(handler))  # present: not downloaded again
    assert len(calls) == 3
    (dest / "IN.zip").write_bytes(b"tampered")
    assert places.verify(dest) == ["IN.zip: sha256 differs from SOURCE.json"]


def test_citizen_export_writes_places(engine, tmp_path):
    from datetime import date

    from infra_tracker import citizen_export as cx
    from test_citizen_export import _seed_db

    _seed_db(engine)
    _write_originals(places.ORIGINALS)  # the conftest points ORIGINALS into tmp_path
    out = tmp_path / "data"
    cx.main(str(out), pmtiles="no", db_path=str(engine.url).replace("sqlite:///", ""), today=date(2026, 11, 7))
    index = json.loads((out / "index.json").read_text())
    entry = index["files"]["geo"]["places"]
    assert entry["path"] == "geo/places.geojson" and entry["features"] == 6 and entry["licence"] == "CC BY 4.0"
    fc = json.loads((out / "geo" / "places.geojson").read_text())
    assert {f["properties"]["name"] for f in fc["features"]} >= {"Karimnagar", "Jagtial"}
    assert cx.check_dir(out) == []


def test_bad_populations_are_dropped():
    rows = [
        _row(1, "Nabarangpur", "Nabarangpur", 19.2, 82.5, "ADM2", 1220946, admin1="21", cls="A", admin2="599"),
        _row(1261162, "Nowrangapur", "Nowrangapur", 19.23, 82.55, "PPLA2", 1220946, admin1="21", admin2="599"),
        _row(2, "Copytown", "Copytown", 19.3, 82.6, "PPL", 1220946, admin1="21", admin2="599"),
        _row(3, "Realtown", "Realtown", 19.4, 82.7, "PPL", 90000, admin1="21", admin2="599"),
        _row(1258393, "Rasapudipalem", "Rasapudipalem", 17.73, 83.32, "PPL", 1728128, admin1="02"),
    ]
    fc = places.build(rows, [], {"21": "Odisha", "02": "Andhra Pradesh"}, None)
    got = _by_name(fc)
    assert set(got) == {"Nowrangapur", "Realtown"}  # a district HQ stays, with its population unknown
    assert got["Nowrangapur"]["properties"]["pop"] is None and got["Realtown"]["properties"]["pop"] == 90000
    assert {f["name"] for f in fc["source"]["population_dropped"]} == {"Nowrangapur", "Copytown", "Rasapudipalem"}
