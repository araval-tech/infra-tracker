"""The country's OpenStreetMap context for the style-v2 pictures of highway packages, highway corridors and rail
projects (route_pictures.py; owner, 12 December 2026: "we need to draw up all railway or highways similar to metro").

A metro line's picture is a street map of a few kilometres (corridor_basemap.py, per line). A highway package runs for
10 to 100 km and a corridor or a rail project for hundreds, so their pictures need the country at a regional scale
instead: towns and villages, the national and state highways (with their numbers), rivers, lakes and reservoirs,
forests and protected areas, airports, and the railway network with its stations (the rail pictures also route along
it, rail_route.py). One pass over the country extract keeps exactly that:

    uv run --frozen tracker corridors national-context ~/Downloads/india-261208.osm.pbf

writes data/osm/national/context.json.gz (git-ignored, like data/osm/basemap; about 15 minutes):

    {source, made_at, licence, attribution,
     places    [[name, rank 0 city | 1 town | 2 suburb | 3 village, lon, lat, {lang: local name}]],
     roads     [[class 0 motorway / trunk | 1 primary | 2 secondary, ref, name, [lon, lat, lon, lat ...]]],
     rivers    [[name, [lon, lat ...]]],
     areas     [["water" | "green", [[lon, lat ...] ring ...]]],
     airports  [[name, lon, lat]],
     rail      {edges [[u, v, kind 0 rail | 1 construction | 2 proposed | 3 yard or siding, metres, [lon, lat ...]]],
                stations [[name, alt names "a|b", ref, lon, lat, kind "station" | "halt", osm node id]]}}

Coordinates are integers in units of 1e-5 degree (about a metre), lines flattened (lon, lat, lon, lat ...) and simplified
(roads 15 m, rails 10 m, rivers 25 m, areas 25-80 m). Rail edges run between junctions (a node two railway ways share,
or a way's end), so routing needs no other file. No network: the extract is downloaded by hand. Map data ©
OpenStreetMap contributors (ODbL). Never administrative boundaries, land parcels or anything else.
"""
from __future__ import annotations

import gzip
import json
import math
from array import array
from datetime import datetime, timezone
from pathlib import Path

from . import config

OUT = config.DATA_DIR / "osm" / "national" / "context.json.gz"
E5 = 100_000          # coordinates are stored as round(degrees * E5)

PLACE_RANK = {"city": 0, "town": 1, "suburb": 2, "village": 3}
ROAD_CLASS = {"motorway": 0, "trunk": 0, "primary": 1, "secondary": 2}
RAIL_KIND = {"rail": 0, "narrow_gauge": 0, "construction": 1, "proposed": 2}
STATION_TAGS = ("station", "halt", "stop")
SERVICE = {"yard", "siding", "crossover", "spur"}   # kept for routing (junctions join through them), never drawn
LOCAL_LANGS = ("hi", "mr", "gu", "bn", "te", "ta", "kn", "ml", "or", "pa", "as", "ur", "ne", "kok")
# what each simplification keeps (metres)
TOL = {"road": 15.0, "rail": 10.0, "river": 25.0, "water": 25.0, "green": 80.0}
WATER_HA, GREEN_HA = 8.0, 400.0          # the smallest lake / forest or protected area kept
AREA_TAGS = (("natural", "water"), ("landuse", "reservoir"), ("waterway", "riverbank"), ("landuse", "forest"),
             ("natural", "wood"), ("boundary", "protected_area"), ("boundary", "national_park"),
             ("leisure", "nature_reserve"))
GREEN = {("landuse", "forest"), ("natural", "wood"), ("boundary", "protected_area"), ("boundary", "national_park"),
         ("leisure", "nature_reserve")}


def _local_xy(pts):
    lat0 = math.radians(sum(p[1] for p in pts) / len(pts))
    kx, ky = 111_320 * math.cos(lat0), 110_574.0
    return [(x * kx, y * ky) for x, y in pts]


def simplify(pts: list, tol_m: float) -> list:
    """Douglas-Peucker in metres; the first and last points always stay."""
    from .corridor_viaduct import simplify as dp
    if len(pts) <= 2:
        return list(pts)
    keep = dp(_local_xy(pts), tol_m)
    return [pts[i] for i in keep]


def flat(pts) -> list[int]:
    out = []
    for x, y in pts:
        out += [round(x * E5), round(y * E5)]
    return out


def unflat(a) -> list[tuple[float, float]]:
    return [(a[i] / E5, a[i + 1] / E5) for i in range(0, len(a) - 1, 2)]


def metres(pts) -> float:
    xy = _local_xy(pts) if len(pts) > 1 else []
    return sum(math.dist(a, b) for a, b in zip(xy, xy[1:]))


def ring_ha(ring) -> float:
    if len(ring) < 3:
        return 0.0
    xy = _local_xy(ring)
    a = sum(x1 * y2 - x2 * y1 for (x1, y1), (x2, y2) in zip(xy, xy[1:] + xy[:1]))
    return abs(a) / 2 / 10_000


def is_metro(tags) -> bool:
    kinds = ("subway", "light_rail", "monorail", "tram")
    return (tags.get("station") in kinds or any(tags.get(k) == "yes" for k in kinds)
            or "metro" in (tags.get("network") or "").lower())


def extract(pbf: Path, out: Path | None = None, log=print) -> dict:
    """One pass over the extract -> the context file. Returns counts."""
    import tempfile
    import osmium

    out = Path(out or OUT)
    places, roads, rivers, areas, airports, stations = [], [], [], [], [], []
    rail_ways = []          # (kind, [node ids], [(lon, lat)])
    pairs = [("place", v) for v in PLACE_RANK] + [("highway", v) for v in ROAD_CLASS] \
        + [("railway", v) for v in (*RAIL_KIND, *STATION_TAGS)] + [("public_transport", "station")] \
        + [("waterway", "river"), ("aeroway", "aerodrome")] + list(AREA_TAGS)

    def name_of(tags):
        return tags.get("name:en") or tags.get("name") or ""

    def add_station(tags, lon, lat, oid):
        if is_metro(tags) or not is_train_station(tags):
            return
        nm = name_of(tags)
        if not nm:
            return
        alts = {tags.get(k) for k in ("name", "alt_name", "old_name", "official_name", "short_name")} - {None, nm}
        stations.append([nm, "|".join(sorted(a for a in alts if a)), tags.get("railway:ref") or tags.get("ref") or "",
                         round(lon * E5), round(lat * E5), tags.get("railway"), oid])

    def add_place(tags, lon, lat):
        nm = name_of(tags)
        rank = PLACE_RANK.get(tags.get("place"))
        if not nm or rank is None:
            return
        local = {l: tags.get(f"name:{l}") for l in LOCAL_LANGS if tags.get(f"name:{l}")} if rank <= 1 else {}
        places.append([nm, rank, round(lon * E5), round(lat * E5), local])

    seen_ways = 0
    with tempfile.TemporaryDirectory() as td:
        fp = (osmium.FileProcessor(str(pbf))
              .with_locations(f"sparse_file_array,{td}/nodes.idx")
              .with_areas(osmium.filter.TagFilter(*AREA_TAGS, ("railway", "station"), ("railway", "halt"),
                                                  ("public_transport", "station")))
              .with_filter(osmium.filter.TagFilter(*pairs)))
        for o in fp:
            tags = o.tags
            if o.is_node():
                if not o.location.valid():
                    continue
                lon, lat = o.location.lon, o.location.lat
                if tags.get("railway") in STATION_TAGS or tags.get("public_transport") == "station":
                    add_station(tags, lon, lat, o.id)
                if tags.get("place"):
                    add_place(tags, lon, lat)
                if tags.get("aeroway") == "aerodrome" and name_of(tags):
                    airports.append([name_of(tags), round(lon * E5), round(lat * E5)])
            elif o.is_way():
                seen_ways += 1
                hw, rw, ww = tags.get("highway"), tags.get("railway"), tags.get("waterway")
                try:
                    nodes = [(n.ref, n.lon, n.lat) for n in o.nodes if n.location.valid()]
                except osmium.InvalidLocationError:
                    continue
                if len(nodes) < 2:
                    continue
                pts = [(x, y) for _r, x, y in nodes]
                if hw in ROAD_CLASS and tags.get("area") != "yes":
                    ref = (tags.get("ref") or "").replace(";", " / ")
                    roads.append([ROAD_CLASS[hw], ref, name_of(tags), flat(simplify(pts, TOL["road"]))])
                elif rw in RAIL_KIND and not is_metro(tags):
                    kind = RAIL_KIND[rw]
                    if kind == 1 and (tags.get("construction") or "rail") not in ("rail", "narrow_gauge", "yes"):
                        continue
                    if kind == 0 and tags.get("service") in SERVICE:
                        kind = 3
                    rail_ways.append((kind, [r for r, _x, _y in nodes], pts))
                elif ww == "river":
                    rivers.append([name_of(tags), flat(simplify(pts, TOL["river"]))])
                elif tags.get("place") and o.is_closed():
                    add_place(tags, sum(p[0] for p in pts) / len(pts), sum(p[1] for p in pts) / len(pts))
            elif o.is_area():
                kind = None
                for k, v in tags:
                    if (k, v) in AREA_TAGS:
                        kind = "green" if (k, v) in GREEN else "water"
                        if kind == "water":
                            break
                if not kind:
                    if tags.get("railway") in STATION_TAGS or tags.get("public_transport") == "station":
                        try:   # a station mapped as its outline (a closed way or a multipolygon): its middle
                            ring = [(n.lon, n.lat) for n in next(iter(o.outer_rings()))]
                            add_station(tags, sum(p[0] for p in ring) / len(ring), sum(p[1] for p in ring) / len(ring),
                                        -o.orig_id())
                        except (StopIteration, osmium.InvalidLocationError):
                            pass
                    elif tags.get("aeroway") == "aerodrome" and name_of(tags):
                        try:
                            ring = [(n.lon, n.lat) for n in next(iter(o.outer_rings()))]
                            airports.append([name_of(tags), round(sum(p[0] for p in ring) / len(ring) * E5),
                                             round(sum(p[1] for p in ring) / len(ring) * E5)])
                        except (StopIteration, osmium.InvalidLocationError):
                            pass
                    continue
                try:
                    rings = [[(n.lon, n.lat) for n in r] for r in o.outer_rings()]
                except osmium.InvalidLocationError:
                    continue
                rings = [r for r in rings if len(r) >= 4]
                ha = sum(ring_ha(r) for r in rings)
                if ha < (WATER_HA if kind == "water" else GREEN_HA):
                    continue
                kept = [flat(s) for s in (simplify(r, TOL[kind]) for r in rings) if len(s) >= 4]
                if kept:
                    areas.append([kind, kept])
    edges = rail_edges(rail_ways)
    rail_stations = dedupe_stations(stations)
    # an airport mapped as both a node and an area: once
    ap, seen = [], set()
    for a in airports:
        if a[0] not in seen:
            seen.add(a[0])
            ap.append(a)
    blob = {"source": Path(pbf).name, "made_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "licence": "ODbL 1.0", "attribution": "Map data © OpenStreetMap contributors",
            "places": places, "roads": roads, "rivers": rivers, "areas": areas, "airports": ap,
            "rail": {"edges": edges, "stations": rail_stations}}
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_name(out.name + ".tmp")
    with gzip.open(tmp, "wt", encoding="utf-8", compresslevel=6) as f:
        json.dump(blob, f, ensure_ascii=False, separators=(",", ":"))
    tmp.replace(out)
    counts = {"places": len(places), "roads": len(roads), "rivers": len(rivers), "areas": len(areas),
              "airports": len(ap), "rail_edges": len(edges), "stations": len(rail_stations), "ways_read": seen_ways,
              "bytes": out.stat().st_size, "out": str(out)}
    log(json.dumps(counts))
    return counts


def is_train_station(tags) -> bool:
    """a railway station or halt (a stop position only where it has a train), not a bus station"""
    rw = tags.get("railway")
    if rw in ("station", "halt"):
        return True
    if rw == "stop":
        return tags.get("train") == "yes"
    if tags.get("public_transport") == "station":
        return (tags.get("train") == "yes" or (tags.get("network") or "").upper() in ("IR", "INDIAN RAILWAYS")
                or "railway station" in (tags.get("wikipedia") or "").lower())
    return False


def dedupe_stations(rows: list[list]) -> list[list]:
    """One row per station: a node, an outline and the stop positions of one station (same name within 2 km) are
    one; a station or halt is kept before a stop position."""
    import re
    rank = {"station": 0, "halt": 1, None: 2, "stop": 3}
    out, seen = [], {}
    for r in sorted(rows, key=lambda r: (rank.get(r[5], 2), r[6] < 0)):
        key = re.sub(r"[^a-z]", "", r[0].lower())
        near = seen.setdefault(key, [])
        if any(abs(r[3] - x) < 2000 and abs(r[4] - y) < 2000 for x, y in near):   # 2,000 x 1e-5 degree: ~2 km
            continue
        near.append((r[3], r[4]))
        out.append(r)
    return out


def rail_edges(ways: list[tuple[int, list[int], list]]) -> list[list]:
    """Railway ways split at junctions (a node two ways share, or a way's end) into edges between junctions:
    [u, v, kind, metres, flat coordinates]. u and v are OpenStreetMap node ids."""
    from collections import Counter
    uses = Counter()
    for _k, ids, _pts in ways:
        uses.update(set(ids[1:-1]))
        uses[ids[0]] += 2
        uses[ids[-1]] += 2
    out = []
    for kind, ids, pts in ways:
        start = 0
        for i in range(1, len(ids)):
            if uses[ids[i]] >= 2 or i == len(ids) - 1:
                seg = pts[start:i + 1]
                if len(seg) >= 2:
                    out.append([ids[start], ids[i], kind, round(metres(seg)), flat(simplify(seg, TOL["rail"]))])
                start = i
    return out


# ------------------------------------------------------------------------------------------------ reading it
class Context:
    """The national context in memory, with a grid (one cell a quarter degree) for picking what a picture's box
    holds. Lines stay as integer arrays until a picture asks for them."""

    CELL = 0.25

    def __init__(self, blob: dict):
        self.source, self.made_at = blob.get("source"), blob.get("made_at")
        self.places = blob.get("places") or []
        self.roads = [(c, ref, nm, array("i", pts)) for c, ref, nm, pts in blob.get("roads") or []]
        self.rivers = [(nm, array("i", pts)) for nm, pts in blob.get("rivers") or []]
        self.areas = [(k, [array("i", r) for r in rings]) for k, rings in blob.get("areas") or []]
        self.airports = blob.get("airports") or []
        rail = blob.get("rail") or {}
        self.rail_edges = [(u, v, k, m, array("i", pts)) for u, v, k, m, pts in rail.get("edges") or []]
        self.stations = rail.get("stations") or []
        self._grid: dict[str, dict] = {}

    def key(self) -> str:
        return f"{self.source}@{self.made_at}"

    def _cells(self, xs, ys):
        c = self.CELL
        return {(int(math.floor(x / c)), int(math.floor(y / c))) for x, y in zip(xs, ys)}

    def _index(self, layer: str) -> dict:
        if layer in self._grid:
            return self._grid[layer]
        g: dict = {}

        def put(i, flat_pts):
            xs, ys = flat_pts[0::2], flat_pts[1::2]
            step = max(1, len(xs) // 64)
            # every cell a line passes (sampled densely enough for a 0.25 degree grid)
            for cell in self._cells([x / E5 for x in xs[::step]] + [xs[-1] / E5],
                                    [y / E5 for y in ys[::step]] + [ys[-1] / E5]):
                g.setdefault(cell, set()).add(i)
        if layer == "roads":
            for i, r in enumerate(self.roads):
                put(i, r[3])
        elif layer == "rivers":
            for i, r in enumerate(self.rivers):
                put(i, r[1])
        elif layer == "areas":
            for i, (_k, rings) in enumerate(self.areas):
                for r in rings:
                    xs, ys = r[0::2], r[1::2]
                    x0, x1, y0, y1 = min(xs) / E5, max(xs) / E5, min(ys) / E5, max(ys) / E5
                    c = self.CELL
                    for cx in range(int(math.floor(x0 / c)), int(math.floor(x1 / c)) + 1):
                        for cy in range(int(math.floor(y0 / c)), int(math.floor(y1 / c)) + 1):
                            g.setdefault((cx, cy), set()).add(i)
        elif layer == "rail":
            for i, e in enumerate(self.rail_edges):
                put(i, e[4])
        elif layer in ("places", "stations", "airports"):
            rows = {"places": self.places, "stations": self.stations, "airports": self.airports}[layer]
            xi = {"places": 2, "stations": 3, "airports": 1}[layer]
            for i, r in enumerate(rows):
                g.setdefault((int(math.floor(r[xi] / E5 / self.CELL)), int(math.floor(r[xi + 1] / E5 / self.CELL))),
                             set()).add(i)
        self._grid[layer] = g
        return g

    def _ids(self, layer: str, box) -> list[int]:
        g = self._index(layer)
        c = self.CELL
        out = set()
        for cx in range(int(math.floor(box[0] / c)), int(math.floor(box[2] / c)) + 1):
            for cy in range(int(math.floor(box[1] / c)), int(math.floor(box[3] / c)) + 1):
                out |= g.get((cx, cy), set())
        return sorted(out)

    def around(self, box, *, road_classes=(0, 1, 2), min_rank: int = 3, green: bool = True) -> dict:
        """The context inside a lon/lat box, in the shape corridor_style2 draws (its metro street context):
        {roads [[class, name, [[lon, lat]...], ref]], places [[name, rank, lon, lat, {lang: local}]], areas,
        waterways [[name, [[lon, lat]...]]], airports [[name, lon, lat]], rail [[kind, [[lon, lat]...]]]}."""
        w, s, e, n = box

        def inside(x, y):
            return w <= x <= e and s <= y <= n

        roads = []
        for i in self._ids("roads", box):
            c, ref, nm, pts = self.roads[i]
            if c in road_classes:
                roads.append([c, nm, [list(p) for p in unflat(pts)], ref])
        places, seen = [], set()
        for p in (self.places[i] for i in self._ids("places", box)):
            key = (p[0], round(p[2] / 2000), round(p[3] / 2000))     # a node and an outline of one place: once
            if p[1] <= min_rank and inside(p[2] / E5, p[3] / E5) and key not in seen:
                seen.add(key)
                places.append([p[0], p[1], p[2] / E5, p[3] / E5, p[4]])
        areas = [[k, [[list(p) for p in unflat(r)] for r in rings]] for k, rings in
                 (self.areas[i] for i in self._ids("areas", box)) if green or k == "water"]
        rivers = [[nm, [list(p) for p in unflat(pts)]] for nm, pts in (self.rivers[i] for i in self._ids("rivers", box))]
        airports = [[a[0], a[1] / E5, a[2] / E5] for a in (self.airports[i] for i in self._ids("airports", box))
                    if inside(a[1] / E5, a[2] / E5)]
        rail = [[k, [list(p) for p in unflat(pts)]] for _u, _v, k, _m, pts in
                (self.rail_edges[i] for i in self._ids("rail", box)) if k != 3]
        return {"roads": roads, "places": places, "areas": areas, "waterways": rivers, "airports": airports,
                "rail": rail}

    def places_in(self, box) -> list[list]:
        """every place in the box, any rank: [[name, rank, lon, lat, {lang: local}]]"""
        w, s, e, n = box
        return [[p[0], p[1], p[2] / E5, p[3] / E5, p[4]] for p in (self.places[i] for i in self._ids("places", box))
                if w <= p[2] / E5 <= e and s <= p[3] / E5 <= n]

    def stations_in(self, box) -> list[list]:
        w, s, e, n = box
        return [st for st in (self.stations[i] for i in self._ids("stations", box))
                if w <= st[3] / E5 <= e and s <= st[4] / E5 <= n]


_LOADED: dict[str, Context] = {}


def load(path: Path | None = None) -> Context | None:
    """The context file, once per process; None when it has not been made on this machine."""
    p = Path(path or OUT)
    if str(p) in _LOADED:
        return _LOADED[str(p)]
    if not p.exists():
        return None
    with gzip.open(p, "rt", encoding="utf-8") as f:
        ctx = Context(json.load(f))
    _LOADED[str(p)] = ctx
    return ctx
