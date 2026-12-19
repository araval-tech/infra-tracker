"""Drawn pictures of highway packages, corridors and rail projects (owner, 12 December 2026: "we need to draw up all
railway or highways similar to metro"): the national context (picture_context), routing a rail project along the
railway (rail_route) and the pictures in the export (route_pictures, contract 2.44)."""
import gzip
import json
import re

import pytest

from infra_tracker import picture_context as PC
from infra_tracker import rail_route as RR
from infra_tracker import route_pictures as RP

E5 = PC.E5


def _f(pts):
    return PC.flat(pts)


# ---------------------------------------------------------------------------------------------- national context
def test_rail_edges_split_at_junctions():
    # a main line 1-2-3-4-5 and a branch 3-6-7: the main line splits at 3, its ends stay
    ways = [(0, [1, 2, 3, 4, 5], [(77.0, 28.0), (77.01, 28.0), (77.02, 28.0), (77.03, 28.0), (77.04, 28.0)]),
            (0, [3, 6, 7], [(77.02, 28.0), (77.02, 28.01), (77.02, 28.02)])]
    edges = PC.rail_edges(ways)
    assert sorted((u, v) for u, v, *_ in edges) == [(1, 3), (3, 5), (3, 7)]
    by = {(u, v): m for u, v, _k, m, _p in edges}
    assert 1900 < by[(1, 3)] < 2000          # two hundredths of a degree of longitude at 28 N: ~1.96 km


def test_train_stations_and_duplicates():
    assert PC.is_train_station({"railway": "station"})
    assert PC.is_train_station({"railway": "stop", "train": "yes"})
    assert not PC.is_train_station({"railway": "stop"})
    assert PC.is_train_station({"public_transport": "station", "network": "IR"})
    assert not PC.is_train_station({"public_transport": "station", "bus": "yes"})
    assert PC.is_metro({"railway": "station", "station": "subway"})
    rows = [["Katpadi Junction", "", "KPD", 7913000, 1296000, None, -55],       # the station's outline
            ["Katpadi Junction", "", "", 7913100, 1296050, "stop", 7],         # a stop position in it
            ["Katpadi Junction", "", "KPD", 7913050, 1296010, "station", 8],   # its node: kept
            ["Katpadi Junction", "", "", 8013000, 1296000, "station", 9]]      # another place of the same name
    kept = PC.dedupe_stations(rows)
    assert [r[6] for r in kept] == [8, 9]


def _context(tmp_path):
    """A small country: a railway A - B - C with a branch, a national highway across it, two towns, a river."""
    blob = {"source": "test.osm.pbf", "made_at": "2026-12-12T00:00:00+00:00",
            "places": [["Alpha Town", 1, round(77.0 * E5), round(28.01 * E5), {"hi": "अल्फा"}],
                       ["Bravo", 3, round(77.1 * E5), round(28.01 * E5), {}],
                       ["Charlie City", 0, round(77.2 * E5), round(27.99 * E5), {"hi": "चार्ली"}]],
            "roads": [[0, "NH 48", "", _f([(77.1, 27.9), (77.1, 28.1)])],
                      [0, "NH 148N", "", _f([(77.0, 28.0), (77.2, 28.0)])]],
            "rivers": [["Yamuna", _f([(77.15, 27.9), (77.15, 28.1)])]],
            "areas": [["water", [_f([(77.05, 28.05), (77.07, 28.05), (77.07, 28.07), (77.05, 28.07), (77.05, 28.05)])]]],
            "airports": [["Charlie Airport", round(77.17 * E5), round(28.012 * E5)],
                         ["Bravo Airstrip", round(77.13 * E5), round(27.99 * E5)]],
            "rail": {"edges": [[1, 2, 0, 9800, _f([(77.0, 28.0), (77.1, 28.0)])],
                               [2, 3, 0, 9800, _f([(77.1, 28.0), (77.2, 28.0)])],
                               [2, 4, 0, 5000, _f([(77.1, 28.0), (77.1, 27.95)])]],
                     "stations": [["Alpha Junction", "Alpha", "ALP", round(77.0 * E5), round(28.0 * E5), "station", 11],
                                  ["Bravo", "", "BRV", round(77.1 * E5), round(28.0005 * E5), "halt", 12],
                                  ["Charlie City", "Charlie", "CHC", round(77.2 * E5), round(28.0 * E5), "station", 13]]}}
    p = tmp_path / "context.json.gz"
    with gzip.open(p, "wt", encoding="utf-8") as f:
        json.dump(blob, f)
    PC._LOADED.pop(str(p), None)
    return p


def test_context_around_a_box(tmp_path):
    ctx = PC.load(_context(tmp_path))
    got = ctx.around((76.95, 27.95, 77.05, 28.05))
    assert [p[0] for p in got["places"]] == ["Alpha Town"]          # points: exactly those in the box
    assert "NH 148N" in {r[3] for r in got["roads"]}                 # lines: those in its grid cells
    assert [77.0, 28.0] in [e[1][0] for e in got["rail"]]
    assert ctx.around((76.0, 20.0, 76.1, 20.1))["roads"] == []
    assert [p[0] for p in ctx.around((77.05, 27.95, 77.15, 28.05), min_rank=1)["places"]] == []   # a village


# ---------------------------------------------------------------------------------------------- rail routing
def test_rail_name_sections():
    assert RR.sections({"name": "Jhansi – Manikpur & Khairar – Bhimsen Doubling"}) == [["jhansi", "manikpur"],
                                                                                        ["khairar", "bhimsen"]]
    assert RR.sections({"name": "Ernakulam – Kayankulam 3rd Line (via Kottayam)"}) == [["ernakulam", "kottayam",
                                                                                        "kayankulam"]]
    assert RR.sections({"name": "Arakkonam – Jolarpettai 3rd & 4th Line"}) == [["arakkonam", "jolarpettai"]]
    assert RR.sections({"name": "Eastern Dedicated Freight Corridor (Ludhiana–Sonnagar)"}) == [["ludhiana", "sonnagar"]]
    assert RR.sections({"name": "Cuttack – Nergundi 4th line along with Rail flyover at Nergundi"}) == [["cuttack",
                                                                                                         "nergundi"]]
    assert RR.sections({"name": "Bypass line at Churu"}) == []
    assert RR.skeleton("swaroopganj") == RR.skeleton("swarupganj")


def test_rail_route_along_the_railway(tmp_path):
    net = RR.Network(PC.load(_context(tmp_path)))
    card = {"name": "Alpha – Charlie doubling", "facts": {"kind": "doubling", "length_km": 20}}
    r = RR.route_card(net, card)
    assert r is not None and 19 < r.km < 21
    assert [s["name"] for s in r.stations] == ["Alpha Junction", "Bravo", "Charlie City"]
    assert [s["end"] for s in r.stations] == [True, False, True]
    # a published length far shorter than the route: another line was taken, no route
    assert RR.route_card(net, {**card, "facts": {"kind": "doubling", "length_km": 5}}) is None
    # a new line along an existing railway, with no published length: not drawn along it
    assert RR.route_card(net, {"name": "Alpha – Charlie new line", "facts": {"kind": "new_line"}}) is None
    # a high-speed line never follows the old railway
    assert RR.route_card(net, {"name": "Alpha – Charlie High Speed Rail", "facts": {"kind": "high_speed",
                                                                                     "length_km": 20}}) is None
    # a station the map does not have
    assert RR.route_card(net, {"name": "Alpha – Zulu doubling", "facts": {"kind": "doubling"}}) is None


# ---------------------------------------------------------------------------------------------- highway pictures
def test_one_place_mapped_twice_is_labelled_once():
    """OpenStreetMap maps Tauru twice, as Tauru and Taoru 800 m apart (19-Dec-2026): one label; two villages whose
    names differ by a last vowel (Rampur, Rampura) are two places."""
    assert RP.same_spelling("Tauru", "Taoru") and RP.same_spelling("Swaroopganj", "Swarupganj")
    assert not RP.same_spelling("Rampur", "Rampura") and not RP.same_spelling("Kheri", "Khera")
    assert not RP.same_spelling("Tira", "Tauru") and not RP.same_spelling("Sohna", "Sona")
    ctx = PC.Context({"places": [["Tauru", 1, round(76.9506 * E5), round(28.2109 * E5), {}],
                                 ["Taoru", 1, round(76.9447 * E5), round(28.2041 * E5), {}],
                                 ["Rampur", 3, round(76.985 * E5), round(28.222 * E5), {}],
                                 ["Rampura", 3, round(76.990 * E5), round(28.214 * E5), {}]]})
    spec = {"kind": "rail", "id": "t", "title": "A – B", "sub": None, "colour": RP.RAIL, "others": [], "own_nh": [],
            "own": [{"c": [[76.9772, 28.2339], [76.97, 28.2012]], "dash": True}], "stations": [], "lang": None,
            "credit": "test", "legend": [], "chip_w": 80}
    svg, _w, _h = RP.picture(spec, ctx)
    assert (">TAURU<" in svg) != (">TAORU<" in svg)
    assert ">Rampur<" in svg and ">Rampura<" in svg


def test_chainage_and_road_numbers():
    assert RP.chainage_ends("Delhi-Vadodara (Pkg-01) (Ch. 0+000 to Ch. 18+461) [Sohna road]") == (0.0, 18.461)
    assert RP.chainage_ends("from Km 12.300 to Km 45.600") == (12.3, 45.6)
    assert RP.chainage_ends("Km 10 to Km 20 and Km 30 to Km 40") is None
    assert RP.chainage_ends("Bedma-Dahikonda") is None
    assert RP.nh_label("NH48 / AH47") == ["NH 48"]
    assert RP.nh_label("NE-4") == ["NE 4"]
    assert RP.nh_label("SH 17") == []
    assert RP.fmt_km(18.461) == "km 18.461" and RP.fmt_km(0.0) == "km 0" and RP.fmt_km(47.0) == "km 47"
    assert RP.short_name("Bedma-Dahikonda") == "Bedma – Dahikonda"
    assert RP.short_name("4L of Purnea - Dalkhola Section (Km 410.7 to Km 447)") == "4L of Purnea – Dalkhola Section"


def _corridor():
    a = {"id": "nhai-a", "name": "Road (Pkg-01) (Ch. 0+000 to Ch. 10+000)", "facts": {"nh_numbers": ["148N"],
                                                                                    "length_km": 10},
         "geometry": {"type": "LineString", "coordinates": [[77.0, 28.0], [77.05, 28.0], [77.1, 28.0]]},
         "corridor": {"id": "corridor-road", "name": "The Road (NH-148N)", "package_label": "Pkg 01",
                      "km_from": 0.0, "km_to": 10.0, "chain_ref": "main"}}
    # the second package is drawn from its far end back: which end is km 10 comes from the first package
    b = {"id": "nhai-b", "name": "Road (Pkg-02) (Ch. 10+000 to Ch. 20+000)", "facts": {"nh_numbers": ["148N"],
                                                                                     "length_km": 10},
         "plain": {"where": {"states": ["Haryana"]}},
         "geometry": {"type": "LineString", "coordinates": [[77.2, 28.0], [77.15, 28.0], [77.1, 28.0]]},
         "corridor": {"id": "corridor-road", "name": "The Road (NH-148N)", "package_label": "Pkg 02",
                      "km_from": 10.0, "km_to": 20.0, "chain_ref": "main"}}
    cor = {"id": "corridor-road", "type": "corridor", "name": "The Road (NH-148N)", "nh": ["148N"],
           "rollup": {"length_km": 20, "packages": 2},
           "packages": [{"id": "nhai-a", "package_label": "Pkg 01", "km_from": 0.0, "km_to": 10.0, "chain": "main",
                         "order": 0},
                        {"id": "nhai-b", "package_label": "Pkg 02", "km_from": 10.0, "km_to": 20.0, "chain": "main",
                         "order": 1}]}
    return a, b, cor


def test_package_ends_oriented_by_the_neighbour():
    a, b, cor = _corridor()
    files = {"projects/nhai-a.json": a, "projects/nhai-b.json": b}
    spec = RP.highway_spec(b, cor, files)
    assert spec["title"] == "The Road (NH-148N) · Pkg 02"
    ends = {e["label"]: (e["lon"], e["lat"]) for e in spec["ends"]}
    assert ends["km 10"] == (77.1, 28.0) and ends["km 20"] == (77.2, 28.0)
    assert [t["label"] for t in spec["ticks"]] == ["km 12", "km 14", "km 16", "km 18"]     # every 2 km: at most 8
    assert 77.11 < spec["ticks"][0]["lon"] < 77.13   # km 12 is next to km 10, at the west end of the second package
    assert spec["others"] == [a["geometry"]["coordinates"]]
    # alone, nothing tells the ends apart: no chainage at either
    alone = RP.highway_spec({**b, "corridor": {}}, None, {})
    assert [e["label"] for e in alone["ends"]] == [None, None] and alone["ticks"] == []


def _labels_never_overlap(svg: str) -> None:
    # every label text sits in a box the Lab placed; two labels of one picture never share a baseline spot
    spots = re.findall(r'<text x="([\d.]+)" y="([\d.]+)" text-anchor="\w+" font-size="(1[1-9](?:\.\d)?)"', svg)
    assert len(spots) == len(set(spots))


def test_highway_and_corridor_pictures(tmp_path):
    ctx = PC.load(_context(tmp_path))
    a, b, cor = _corridor()
    files = {"projects/nhai-a.json": a, "projects/nhai-b.json": b}
    svg, w, h = RP.picture(RP.highway_spec(b, cor, files), ctx)
    assert svg.startswith("<svg") and (w, h) == (1200, 760)
    for text in ("The Road (NH-148N) · Pkg 02", "km 10", "km 20", "NH 48", "Map data © OpenStreetMap contributors",
                 "route: NHAI Data Lake", "This package", "CHARLIE CITY", "चार्ली", "Charlie Airport"):
        assert text in svg, text
    assert "NH 148N" not in svg.replace("(NH-148N)", "")   # its own road is not labelled as a crossing
    assert "Bravo Airstrip" not in svg                      # airstrips are left out
    _labels_never_overlap(svg)
    svg, *_ = RP.picture(RP.corridor_spec(cor, files), ctx)
    assert "P1" in svg and "P2" in svg and "Its 2 drawn packages" in svg


def test_rail_pictures(tmp_path):
    ctx = PC.load(_context(tmp_path))
    net = RR.Network(ctx)
    card = {"id": "rail-x-alpha-charlie-doubling", "name": "Alpha – Charlie doubling",
            "facts": {"kind": "doubling", "kind_label": "Doubling", "length_km": 20}}
    svg, *_ = RP.picture(RP.rail_spec(card, RR.route_card(net, card)), ctx)
    for text in ("Alpha Junction", "Bravo", "Charlie City", "km along the railway", "line and stations: OpenStreetMap"):
        assert text in svg, text
    # a name of two stretches: both drawn
    two = {**card, "name": "Alpha – Bravo & Bravo – Charlie doubling"}
    r2 = RR.route_card(net, two)
    assert len(r2.coords) == 2 and 19 < r2.km < 21
    svg, *_ = RP.picture(RP.rail_spec(two, r2), ctx)
    assert svg.count('stroke-width="8"') == 1 and "Charlie City" in svg
    straight = {**card, "geometry": {"type": "LineString", "coordinates": [[77.0, 28.0], [77.2, 28.0]]},
                "geometry_info": {"stations": [{"name": "Alpha"}, {"name": "Charlie"}]}}
    svg, *_ = RP.picture(RP.rail_spec(straight, None), ctx)
    assert 'stroke-dasharray="14 9"' in svg and "Straight line between the end stations" in svg
    assert RP.rail_spec({**card, "geometry": None}, None) is None


def _fake_png(svg: str, dest) -> bool:
    """what a renderer makes of an SVG: a PNG of its size (a flat colour; the drawing is tested on the SVG)"""
    from PIL import Image
    m = re.search(r'width="(\d+)" height="(\d+)"', svg)
    Image.new("RGB", (int(m.group(1)), int(m.group(2))), "#f3efe6").save(dest, "PNG")
    return True


def test_attach_in_the_export_and_the_cache(tmp_path, monkeypatch):
    ctx_path = _context(tmp_path)
    monkeypatch.setattr(RP, "CACHE_DIR", tmp_path / "cache")
    drawn = []
    from infra_tracker import corridor_pictures
    monkeypatch.setattr(corridor_pictures, "svg_to_png", lambda svg, dest: drawn.append(1) or _fake_png(svg, dest))
    a, b, cor = _corridor()
    rail = {"id": "rail-x-alpha-charlie-doubling", "name": "Alpha – Charlie doubling",
            "facts": {"kind": "doubling", "length_km": 20}}
    nothing = {"id": "rail-x-bypass-at-alpha", "name": "Bypass line at Alpha", "facts": {"kind": "bypass"}}
    files = {"projects/nhai-a.json": a, "projects/nhai-b.json": b, "projects/corridor-road.json": cor,
             "rail/projects/rail-x-alpha-charlie-doubling.json": rail, "rail/projects/rail-x-bypass-at-alpha.json": nothing,
             "projects.min.json": {"rows": []}}
    stats = RP.attach(files, context_path=ctx_path, workers=2, log=lambda m: None)
    assert stats["highway"] == 2 and stats["corridor"] == 1 and stats["rail"] == 1 and stats["rail_routed"] == 1
    assert stats["no_route"] == 1 and len(drawn) == 4
    assert b["picture"] == {"path": "projects/nhai-b.webp", "w": 1200, "h": 760, "basis": "nhai"}
    assert rail["picture"]["basis"] == "osm_rail" and "picture" not in nothing
    pic = files["rail/projects/rail-x-alpha-charlie-doubling.webp"]
    assert pic[:4] == b"RIFF" and pic[8:12] == b"WEBP"                     # WebP, not the metro pictures' PNG
    # the next day: the same cards draw nothing, every picture from the cache, the same bytes
    files2 = {k: (json.loads(json.dumps({x: y for x, y in v.items() if x != "picture"})) if isinstance(v, dict) else v)
              for k, v in files.items() if k.endswith(".json")}
    stats2 = RP.attach(files2, context_path=ctx_path, workers=2, log=lambda m: None)
    assert len(drawn) == 4 and stats2["cached"] == 4 and stats2["no_route"] == 1
    assert files2["projects/nhai-b.webp"] == files["projects/nhai-b.webp"]
    # no national context: nothing attached, nothing fails
    files3 = {"projects/nhai-a.json": _corridor()[0]}
    assert RP.attach(files3, context_path=tmp_path / "missing.json.gz", log=lambda m: None)["highway"] == 0
    assert "picture" not in files3["projects/nhai-a.json"]


# ---------------------------------------------------------------------- drawing processes by memory (OOM, 19 Dec 2026)
def test_pool_size_by_memory():
    W, P = RP.WORKER_MB, RP.PARENT_MB
    # plenty: by the count, as before (one process per 20 pictures, at most `workers` and 8)
    assert RP._pool_size(12, 4000, 64_000) == 8
    assert RP._pool_size(12, 60, 64_000) == 3
    assert RP._pool_size(2, 4000, 64_000) == 2
    assert RP._pool_size(12, 30, 64_000) == 1
    # tight: as many as fit after the parent's share
    assert RP._pool_size(12, 4000, P + 3 * W + W // 2) == 3
    assert RP._pool_size(12, 4000, P + 2 * W) == 2
    # too little for two: drawn in the parent, one after another
    assert RP._pool_size(12, 4000, P + 2 * W - 1) == 1
    assert RP._pool_size(12, 4000, P + W) == 1
    assert RP._pool_size(12, 4000, P // 2) == 1
    assert RP._pool_size(12, 4000, 0) == 1
    # memory unknown (not Linux): by the count alone
    assert RP._pool_size(12, 4000, None) == 8


def test_mem_available_from_proc_meminfo(tmp_path):
    f = tmp_path / "meminfo"
    f.write_text("MemTotal:       14680064 kB\nMemFree:          524288 kB\nMemAvailable:    8388608 kB\n")
    assert RP._mem_available_mb(str(f)) == 8192
    f.write_text("MemTotal:       14680064 kB\n")
    assert RP._mem_available_mb(str(f)) is None
    assert RP._mem_available_mb(str(tmp_path / "missing")) is None


def test_attach_forks_with_the_collector_frozen_and_only_when_memory_allows(tmp_path, monkeypatch):
    import concurrent.futures
    import gc
    ctx_path = _context(tmp_path)
    monkeypatch.setattr(RP, "CACHE_DIR", tmp_path / "cache")
    from infra_tracker import corridor_pictures
    monkeypatch.setattr(corridor_pictures, "svg_to_png", _fake_png)
    seen = {}

    class Pool:     # the process pool, in this process: what attach asked of it, and the collector while it ran
        def __init__(self, max_workers, mp_context):
            seen["procs"] = max_workers

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def map(self, fn, jobs, chunksize=1):
            seen["frozen"] = gc.get_freeze_count()
            if seen.get("fail"):
                raise RuntimeError("a worker died")
            return map(fn, jobs)
    monkeypatch.setattr(concurrent.futures, "ProcessPoolExecutor", Pool)

    def files():
        a, b, cor = _corridor()
        out = {"projects/nhai-a.json": a, "projects/nhai-b.json": b, "projects/corridor-road.json": cor,
               "rail/projects/rail-x-alpha-charlie-doubling.json": {"id": "rail-x-alpha-charlie-doubling",
                                                                    "name": "Alpha – Charlie doubling",
                                                                    "facts": {"kind": "doubling", "length_km": 20}}}
        for i in range(40):     # 40 more to draw: enough for two processes
            out[f"rail/projects/rail-x-bypass-{i}.json"] = {"id": f"rail-x-bypass-{i}", "name": f"Bypass line {i}"}
        return out

    # plenty of memory: two processes, the parent's objects frozen while they draw, thawed after
    lines = []
    monkeypatch.setattr(RP, "_mem_available_mb", lambda: 64_000)
    f1 = files()
    stats = RP.attach(f1, context_path=ctx_path, workers=2, log=lines.append)
    assert seen["procs"] == 2 and seen["frozen"] > 0 and gc.get_freeze_count() == 0
    assert "pictures: drawing 44 in 2 processes (MemAvailable 64000 MB)" in lines
    assert stats["drawn"] == 4 and stats["no_route"] == 40
    # too little for two: drawn in the parent, the same pictures
    seen.clear()
    lines.clear()
    monkeypatch.setattr(RP, "CACHE_DIR", tmp_path / "cache2")
    monkeypatch.setattr(RP, "_mem_available_mb", lambda: RP.PARENT_MB + RP.WORKER_MB)
    f2 = files()
    assert RP.attach(f2, context_path=ctx_path, workers=2, log=lines.append) == stats
    assert seen == {} and f"pictures: drawing 44 in 1 process (MemAvailable {RP.PARENT_MB + RP.WORKER_MB} MB)" in lines
    assert all(f2[k] == f1[k] for k in f1 if k.endswith(RP.EXT)) and sum(k.endswith(RP.EXT) for k in f1) == 4
    # a pool that fails still thaws the collector
    monkeypatch.setattr(RP, "CACHE_DIR", tmp_path / "cache3")
    monkeypatch.setattr(RP, "_mem_available_mb", lambda: 64_000)
    seen["fail"] = True
    with pytest.raises(RuntimeError):
        RP.attach(files(), context_path=ctx_path, workers=2, log=lambda m: None)
    assert seen["frozen"] > 0 and gc.get_freeze_count() == 0


def _webp(dest, w=3, h=2):
    from PIL import Image
    Image.new("RGB", (w, h), "#ffffff").save(dest, "WEBP", quality=85, method=6)


def test_check_finds_a_picture_without_its_card(tmp_path):
    (tmp_path / "projects").mkdir()
    (tmp_path / "projects" / "a.json").write_text(json.dumps({"picture": {"path": "projects/a.webp", "w": 3, "h": 2}}))
    _webp(tmp_path / "projects" / "a.webp")
    assert RP.check(tmp_path) == []
    _webp(tmp_path / "projects" / "gone.webp")
    assert any("without a card" in e for e in RP.check(tmp_path))
    (tmp_path / "projects" / "gone.webp").unlink()
    (tmp_path / "projects" / "a.json").write_text(json.dumps({"picture": {"path": "projects/a.webp", "w": 9, "h": 2}}))
    assert any("size differs" in e for e in RP.check(tmp_path))


@pytest.mark.parametrize("states,lang", [(["Gujarat"], "gu"), (["Bihar"], "hi"), (["Manipur"], None), ([], None)])
def test_local_language_by_state(states, lang):
    assert RP.lang_for(states) == lang


def test_rail_route_trims_a_detour_past_the_station():
    # along to station b at 77.2, on 20 km past it and back on another track: cut where it first reaches b
    out = [[77.0 + i * 0.01, 28.0] for i in range(41)]                 # 77.00 ... 77.40
    back = [[77.4 - i * 0.01, 28.005] for i in range(1, 21)]           # ... back to 77.20
    line = out + back
    cut = RR.trim(line, (77.0, 28.0), (77.2, 28.0))
    assert cut[0] == [77.0, 28.0] and abs(cut[-1][0] - 77.2) <= 0.016 and len(cut) < 22
    # no detour: unchanged
    assert RR.trim(out[:21], (77.0, 28.0), (77.2, 28.0)) == out[:21]
