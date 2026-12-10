"""Corridor drawing: estimated alignments for lines that are tendered but not mapped, drawn once from the stations the
official documents name, then reused by every story and project page (`tracker corridors draw <spec>`).

A spec (config/corridor_drawings/<id>.toml) lists each line's packages and their points in order: the stations an
official document names (each with its source), the line's ends, and the owner's corrections. Drawing:

1. Place each point, most trusted first:
     owner      `lonlat` in the spec: a correction by hand
     exact      `existing`: a station already in our metro data (geo/metro-stations.geojson) where the new line meets it
     landmark   a named OpenStreetMap object that is a station or stop, a junction, a depot, a hospital, a school,
                a sports centre ..., matched by name
     locality   a place node (suburb, locality, village), a named residential area, or a locality that addresses name
     estimate   `estimate` in the spec: no name match; put at the tender's length along a named road (flagged)
   Names are compared without case, spaces and punctuation ("Bapu Nagar" = "Bapunagar"), with spelling variants
   (Savarkar / Sawarkar, Veer / Vir, Faisal / Faizal), then without the words a tender adds ("Dead End", "North",
   "Circle", "Sports Complex", "Lake" ...); a compass word then picks the candidate furthest that way. Among equally
   good candidates the one nearest the line between the point's placed neighbours wins; a candidate that would pull
   the line more than MAX_DETOUR_KM (or the neighbours' own distance) off that line is a namesake elsewhere and is
   skipped for the next-best match. A point with no acceptable match is left unplaced and never drawn.
2. Join consecutive placed points as an elevated viaduct runs (corridor_viaduct.py): along wide roads (trunk,
   primary, and secondary roads with 4+ lanes, 30 m+ width, two carriageways or a ring-road / highway name), each
   run of stations as one turn-aware chain (every turn and every change of named road costs), so the line keeps
   to one road and may pass a station anywhere within a few hundred metres of where its name was found. Where no
   wide road connects two stations without a detour (Routing.max_detour_ratio), narrower roads are used and the
   stretch is marked `road_fallback`; where none does, a straight line, marked `straight`. A point's `via` in the
   spec asks for the railway (a metro-cum-regional-rail corridor) or a straight line (a river bridge), with
   `via_note` saying why. Then the line is smoothed so no bend is tighter than min_radius_m (300 m), cutting
   junction corners as a viaduct does; existing stations, owner points and estimates stay exactly where they are,
   other stations stay on the line (their `lon`/`lat` is where the line passes them, `found_at` where the name was).
3. Cut the line into its packages; a boundary station that is not placed is put by official chainage when the spec
   gives one (`ch`, metres), else halfway along the drawn stretch between its placed neighbours.
4. Check each package's drawn length against its tender length (TOLERANCE); `checks` compare stretches between two
   points with official chainages the same way.

Output: one GeoJSON Feature per package (estimated: true, "Map data © OpenStreetMap contributors"), and owner-check
PNGs (corridor_pictures.py). Nothing here uses the network: places and roads come from the extract on disk
(corridor_osm.py).
"""
from __future__ import annotations

import heapq
import json
import math
import re
import tomllib
import unicodedata
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path

from . import config
from . import corridor_viaduct as V

ATTRIBUTION = "Map data © OpenStreetMap contributors"
LICENCE = "ODbL 1.0 (OpenStreetMap); station names from the official documents cited per station"
SPEC_DIR = config.REPO_ROOT / "config" / "corridor_drawings"
TOLERANCE = 0.15            # a package drawn more than 15 % longer or shorter than its tender length fails the check
ROUTE_CLASSES = ("trunk", "trunk_link", "primary", "primary_link", "secondary", "secondary_link", "tertiary",
                 "tertiary_link")
SNAP_KM = 1.2               # a point further than this from a routable road is joined by a straight line
MAX_DETOUR_KM = 3.0         # a match adding more than this (or the neighbours' distance) to the line is rejected
JUNCTION_CLASSES = ("trunk", "primary", "secondary")

# ------------------------------------------------------------------------------------------------ names
GENERIC = {"station", "metro", "railway", "rail", "brts", "bus", "stop", "terminal", "depot", "approach", "circle",
           "chowk", "chowkdi", "chokdi", "char", "rasta", "cross", "crossroad", "crossroads", "road", "junction",
           "gam", "village", "lake", "talav", "police", "water", "tank", "works", "substation", "area", "industrial",
           "the", "of", "and", "ahmedabad", "dead", "end"}
SUFFIXES = ("dead end", "metro station", "station", "north", "south", "east", "west", "circle", "sports complex",
            "complex", "lake", "gam", "cross roads", "cross road", "char rasta", "chowk", "junction", "ahmedabad")
COMPASS = ("north", "south", "east", "west")
CANON = {"sawarkar": "savarkar", "veer": "vir", "faizal": "faisal", "dudheswar": "dudheshwar"}
JOIN_NEXT = ("nagar", "pura", "pur")  # "bapu nagar" -> "bapunagar"


def norm(s) -> str:
    s = unicodedata.normalize("NFKD", str(s or ""))
    s = re.sub(r"[̀-ͯ]", "", s).lower()
    return re.sub(r"[^a-z0-9]+", " ", s).strip()


def words(s) -> list[str]:
    """Normalised words with spellings made canonical and "X nagar" joined into one word."""
    out: list[str] = []
    for w in norm(s).split():
        w = CANON.get(w, w)
        if w in JOIN_NEXT and out:
            out[-1] = out[-1] + w
        else:
            out.append(w)
    return out


def squash(s) -> str:
    return "".join(words(s))


def tokens(s, drop_generic: bool = True) -> frozenset:
    ws = words(s)
    return frozenset(w for w in ws if not (drop_generic and w in GENERIC))


def variants(name: str) -> list[tuple[str, str | None]]:
    """[(variant, compass word or None)], most specific first: the name, then without the words a tender adds."""
    base = norm(name)
    out = [(base, None)]
    cur, compass = base, None
    changed = True
    while changed:
        changed = False
        for suf in SUFFIXES:
            if cur.endswith(" " + suf) and len(cur) > len(suf) + 3:
                cur = cur[: -len(suf) - 1].strip()
                if suf in COMPASS:
                    compass = compass or suf
                out.append((cur, compass))
                changed = True
    for v, c in list(out):
        if v.startswith(("new ", "old ")):
            out.append((v[4:], c))
    seen, res = set(), []
    for v, c in out:
        if v and v not in seen:
            seen.add(v)
            res.append((v, c))
    return res


# kinds, best first: what a matched object is says how good a stand-in for a station it is
def kind_rank(p: dict, form: str) -> int:
    if form == "part" or p.get("kind") == "address":
        return 6
    tag = p.get("tag") or ""
    k = p.get("kind") or ""
    if k in ("railway", "public_transport") or tag in ("highway=bus_stop", "amenity=bus_station"):
        return 1
    if k == "junction" or tag in ("highway=traffic_signals", "highway=junction", "highway=crossing",
                                  "highway=motorway_junction"):
        return 2
    if k == "place":
        return 3
    if k == "landuse":
        return 5
    return 4


RANK_CONFIDENCE = {1: "landmark", 2: "landmark", 3: "locality", 4: "landmark", 5: "locality", 6: "locality"}


@dataclass
class Candidate:
    point: dict
    tier: int          # 1 same name, 2 same name but generic words, 3 all the query's words in a longer name
    rank: int          # kind_rank
    variant: int       # index of the name variant that matched
    compass: str | None
    matched: str       # the OSM name (or part) that matched

    @property
    def lon(self) -> float:
        return self.point["lon"]

    @property
    def lat(self) -> float:
        return self.point["lat"]

    def key(self) -> tuple:
        """Sort order: a whole-word name match before a looser one, the fullest form of the name before a shortened
        one ("Maninagar East" before "Maninagar"), then the kind of object, then the closeness of the name."""
        return (0 if self.tier <= 2 else 1, self.variant, self.rank, self.tier)

    @property
    def confidence(self) -> str:
        if self.compass:  # "Bapu Nagar North": which of the Bapunagar objects is a guess
            return "locality"
        return RANK_CONFIDENCE[self.rank]


LINEAR_TAGS = {"waterway=river", "waterway=canal", "waterway=stream", "waterway=drain", "waterway=ditch"}


class Gazetteer:
    """Named OpenStreetMap points of one area, indexed for name matching."""

    def __init__(self, points: list[dict], bbox: tuple | None = None):
        self.entries: list[tuple[str, frozenset, frozenset, dict, str, str]] = []
        for p in points:
            if bbox and not (bbox[0] <= p["lon"] <= bbox[2] and bbox[1] <= p["lat"] <= bbox[3]):
                continue
            if p.get("tag") in LINEAR_TAGS:  # a river or canal is a line: its middle is no place for a station
                continue
            names = [p["name"], *(p.get("names") or [])]
            for nm in names:
                for alt in re.split(r"\s*[/;]\s*", nm):  # "Bimanagar / Jhansi Ki Rani": two names of one stop
                    if not alt:
                        continue
                    parts = [x for x in re.split(r"\s*,\s*|\s+-\s+", alt) if x]
                    own = parts[0] if parts else alt
                    self._add(own, p, "full")
                    if len(parts) > 1:
                        self._add(alt, p, "full")
                        for x in parts[1:]:  # "Sagar Hospital, Bapunagar": a locality the name mentions
                            self._add(x, p, "part")

    def _add(self, s: str, p: dict, form: str) -> None:
        sq = squash(s)
        if sq:
            self.entries.append((sq, tokens(s), tokens(s, drop_generic=False), p, form, s))

    def match(self, name: str) -> list[Candidate]:
        out: dict[tuple, Candidate] = {}
        for vi, (v, compass) in enumerate(variants(name)):
            sq, tk = squash(v), tokens(v)
            tk_all = tokens(v, drop_generic=False)
            for esq, etk, etk_all, p, form, s in self.entries:
                if esq == sq:
                    tier = 1
                elif etk and etk == tk:
                    tier = 2
                elif form == "full" and len(tk_all) >= 2 and tk_all <= etk_all:
                    tier = 3
                else:
                    continue
                c = Candidate(p, tier, kind_rank(p, form), vi, compass, s)
                k = (p.get("id"), p["name"], p.get("kind"))
                if k not in out or c.key() < out[k].key():
                    out[k] = c
        return sorted(out.values(), key=lambda c: c.key())


# ------------------------------------------------------------------------------------------------ geometry
def km_between(a, b) -> float:
    lon1, lat1, lon2, lat2 = map(math.radians, (a[0], a[1], b[0], b[1]))
    h = math.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    return 2 * 6371.0088 * math.asin(math.sqrt(min(1.0, h)))


def line_km(coords) -> float:
    return sum(km_between(coords[i], coords[i + 1]) for i in range(len(coords) - 1))


def detour_km(prev, p, nxt) -> float:
    return km_between(prev, p) + km_between(p, nxt) - km_between(prev, nxt)


class Graph:
    """Undirected road graph (viaducts ignore one-way rules) over the routable classes, for A* paths."""

    def __init__(self, roads: list[dict], classes=ROUTE_CLASSES, keep: set | None = None, wide: set | None = None):
        """keep: only these way ids; wide: the way ids of wide roads (the edges of every other road are `narrow`)."""
        self.xy: dict[int, tuple[float, float]] = {}
        self.adj: dict[int, list[tuple[int, float]]] = defaultdict(list)
        self.names: dict[tuple[int, int], tuple[str, str]] = {}
        self.ident: dict[tuple[int, int], str] = {}             # edge -> the road's name (or ref), normalised
        self.narrow: set[tuple[int, int]] = set()               # edges of roads that are not wide (when `wide` given)
        self.major: dict[int, list[str]] = defaultdict(list)   # node -> the major roads through it (name, ref or class)
        for r in roads:
            if r["hw"] not in classes or (keep is not None and r["id"] not in keep):
                continue
            ns = r["nodes"]
            ident = r.get("name") or r.get("ref") or ""
            road_id = norm(ident)
            for nid, lon, lat in ns:
                self.xy[nid] = (lon, lat)
                if r["hw"] in JUNCTION_CLASSES:
                    self.major[nid].append(ident)
            for (a, ax, ay), (b, bx, by) in zip(ns, ns[1:]):
                if a == b:
                    continue
                d = km_between((ax, ay), (bx, by))
                self.adj[a].append((b, d))
                self.adj[b].append((a, d))
                self.names[(a, b)] = self.names[(b, a)] = (r.get("name") or "", r.get("ref") or "")
                self.ident[(a, b)] = self.ident[(b, a)] = road_id
                if wide is not None and r["id"] not in wide:
                    self.narrow.update(((a, b), (b, a)))
        self.comp = self._components()
        self.grid: dict[tuple[int, int], list[int]] = defaultdict(list)
        for n, (x, y) in self.xy.items():
            self.grid[(int(x * 100), int(y * 100))].append(n)

    def _components(self) -> dict[int, int]:
        comp: dict[int, int] = {}
        sizes: dict[int, int] = {}
        for start in self.xy:
            if start in comp:
                continue
            cid = len(sizes)
            stack, n = [start], 0
            comp[start] = cid
            while stack:
                u = stack.pop()
                n += 1
                for v, _d in self.adj[u]:
                    if v not in comp:
                        comp[v] = cid
                        stack.append(v)
            sizes[cid] = n
        self.main = max(sizes, key=sizes.get) if sizes else -1
        return comp

    def nearest(self, p, max_km: float = SNAP_KM, main_only: bool = True) -> tuple[int, float] | None:
        cx, cy = int(p[0] * 100), int(p[1] * 100)
        r = max(1, math.ceil(max_km / 1.0))
        best = None
        for i in range(cx - r, cx + r + 1):
            for j in range(cy - r, cy + r + 1):
                for n in self.grid.get((i, j), ()):
                    if main_only and self.comp.get(n) != self.main:
                        continue
                    d = km_between(p, self.xy[n])
                    if d <= max_km and (best is None or d < best[1]):
                        best = (n, d)
        return best

    def within(self, p, r_km: float) -> list[tuple[int, float]]:
        """Nodes of the main network within r_km of p: [(node, km)]."""
        cx, cy = int(p[0] * 100), int(p[1] * 100)
        k = max(1, math.ceil(r_km))
        out = []
        for i in range(cx - k, cx + k + 1):
            for j in range(cy - k, cy + k + 1):
                for n in self.grid.get((i, j), ()):
                    if self.comp.get(n) == self.main:
                        d = km_between(p, self.xy[n])
                        if d <= r_km:
                            out.append((n, d))
        return out

    def junction_roads(self, n: int) -> set[str]:
        return {x for x in self.major.get(n, ()) if x}

    def is_junction(self, n: int) -> bool:
        """Two differently named major roads meet here, or three major road ends do."""
        if self.comp.get(n) != self.main:
            return False
        return len(self.junction_roads(n)) >= 2 or len(self.major.get(n, ())) >= 3

    def nearest_junction(self, p, max_km: float = SNAP_KM) -> tuple[int, float] | None:
        cx, cy = int(p[0] * 100), int(p[1] * 100)
        r = max(1, math.ceil(max_km))
        best = None
        for i in range(cx - r, cx + r + 1):
            for j in range(cy - r, cy + r + 1):
                for n in self.grid.get((i, j), ()):
                    if n in self.major and self.is_junction(n):
                        d = km_between(p, self.xy[n])
                        if d <= max_km and (best is None or d < best[1]):
                            best = (n, d)
        return best

    def path(self, a: int, b: int, allowed=None) -> tuple[list[int], float] | None:
        """A* shortest path a -> b; `allowed(u, v)` limits the edges used."""
        tgt = self.xy[b]
        dist = {a: 0.0}
        prev: dict[int, int] = {}
        heap = [(km_between(self.xy[a], tgt), 0.0, a)]
        done = set()
        while heap:
            _f, g, u = heapq.heappop(heap)
            if u in done:
                continue
            if u == b:
                nodes = [b]
                while nodes[-1] != a:
                    nodes.append(prev[nodes[-1]])
                return nodes[::-1], g
            done.add(u)
            for v, d in self.adj[u]:
                if allowed and not allowed(u, v):
                    continue
                ng = g + d
                if ng < dist.get(v, math.inf):
                    dist[v] = ng
                    prev[v] = u
                    heapq.heappush(heap, (ng + km_between(self.xy[v], tgt), ng, v))
        return None

    def reach(self, a: int, allowed) -> dict[int, float]:
        """Distances from a to every node reachable over the allowed edges (Dijkstra)."""
        dist = {a: 0.0}
        heap = [(0.0, a)]
        while heap:
            g, u = heapq.heappop(heap)
            if g > dist.get(u, math.inf):
                continue
            for v, d in self.adj[u]:
                if allowed(u, v) and g + d < dist.get(v, math.inf):
                    dist[v] = g + d
                    heapq.heappush(heap, (g + d, v))
        return dist


@dataclass
class Segment:
    a: str
    b: str
    coords: list
    km: float
    method: str        # road | straight
    note: str = ""


def connect(g: Graph, a: dict, b: dict, via: str = "road", note: str = "", rt: V.Routing | None = None) -> Segment:
    """One stretch between two placed points by the plain shortest path over g (roads, or the railway for via
    "rail"), else a straight line with the reason; via "straight" asks for the straight line (a river bridge, say).
    draw_line routes runs of stations with corridor_viaduct.chain instead; this is the simple single-hop form."""
    rt = rt or V.Routing()
    pa, pb = (a["lon"], a["lat"]), (b["lon"], b["lat"])
    straight = km_between(pa, pb)
    what = "railway" if via == "rail" else "roads"

    def flat(why: str) -> Segment:
        return Segment(a["name"], b["name"], [list(pa), list(pb)], straight, "straight", why)

    if via == "straight":
        return flat(note or "the spec asks for a straight line")
    if straight < 0.05:
        return Segment(a["name"], b["name"], [list(pa), list(pb)], straight, via, "same place")
    na, nb = g.nearest(pa), g.nearest(pb)
    if not na or not nb:
        return flat(f"no {'railway' if via == 'rail' else 'major road'} within {SNAP_KM} km")
    res = g.path(na[0], nb[0])
    if not res:
        return flat(f"the {what} do not connect")
    nodes, _g = res
    coords = [list(pa)] + [list(g.xy[n]) for n in nodes] + [list(pb)]
    km = line_km(coords)
    if rt.detour(km, straight):
        return flat(f"{what} give a {km:.1f} km detour for {straight:.1f} km")
    return Segment(a["name"], b["name"], coords, km, via, note)


def walk_along(g: Graph, start: tuple, road: str, km: float, heading: str) -> tuple[list, float] | None:
    """The point `km` along the road whose name (or ref) contains `road`, from the node of that road nearest
    `start`, the one furthest toward `heading` among those that far. Unnamed or other roads may bridge gaps in the
    naming but cost OFF_ROAD_COST times their length. Returns (path coords from start, km) or None."""
    want = norm(road)

    def on_road(u, v):  # "Sardar Patel Ring Road", "... Ring Road Flyover", its service roads, or the ref
        nm, ref = g.names.get((u, v), ("", ""))
        return want in norm(nm) or want in [norm(x) for x in ref.split(";")]

    nodes = [n for n in g.xy if g.comp.get(n) == g.main and any(on_road(n, v) for v, _d in g.adj[n])]
    if not nodes:
        return None
    s0 = min(nodes, key=lambda n: km_between(start, g.xy[n]))
    if km_between(start, g.xy[s0]) > SNAP_KM:
        return None
    cost, phys, onr = {s0: 0.0}, {s0: 0.0}, {s0: 0.0}
    pred: dict[int, int] = {}
    heap = [(0.0, s0)]
    done = set()
    while heap:
        c, u = heapq.heappop(heap)
        if u in done:
            continue
        done.add(u)
        if phys[u] > km + 1.0:
            continue
        for v, d in g.adj[u]:
            named = on_road(u, v)
            nc = c + d * (1.0 if named else OFF_ROAD_COST)
            if nc < cost.get(v, math.inf):
                cost[v], phys[v], onr[v] = nc, phys[u] + d, onr[u] + (d if named else 0.0)
                pred[v] = u
                heapq.heappush(heap, (nc, v))
    near = [n for n in done if abs(phys[n] - km) <= 0.3 and onr[n] >= 0.8 * phys[n]]
    if not near:
        return None
    sx, sy = {"north": (0, 1), "south": (0, -1), "east": (1, 0), "west": (-1, 0)}[heading]
    end = max(near, key=lambda n: sx * g.xy[n][0] + sy * g.xy[n][1])
    path = [end]
    while path[-1] != s0:
        path.append(pred[path[-1]])
    coords = [list(start)] + [list(g.xy[n]) for n in reversed(path)]
    return coords, line_km(coords)


OFF_ROAD_COST = 4.0


# ------------------------------------------------------------------------------------------------ the spec
def load_spec(path: Path) -> dict:
    spec = tomllib.loads(Path(path).read_text(encoding="utf-8"))
    spec["_path"] = str(path)
    srcs = {s["id"]: s for s in spec.get("sources", [])}
    for line in spec.get("lines", []):
        for pkg in line.get("packages", []):
            for pt in pkg.get("points", []):
                for sid in _as_list(pt.get("source")):
                    if sid not in srcs:
                        raise ValueError(f"{path}: point {pt.get('name')!r} cites unknown source {sid!r}")
    return spec


def _as_list(x) -> list:
    return [] if x is None else list(x) if isinstance(x, (list, tuple)) else [x]


def existing_stations(export_dir: Path | None, system: str | None) -> dict[str, dict]:
    """Our metro stations by normalised name (geo/metro-stations.geojson of the citizen export)."""
    out: dict[str, dict] = {}
    if not export_dir:
        return out
    p = Path(export_dir) / "geo" / "metro-stations.geojson"
    if not p.exists():
        return out
    for f in json.loads(p.read_text(encoding="utf-8")).get("features") or []:
        pr = f.get("properties") or {}
        if system and pr.get("system") != system:
            continue
        g = f.get("geometry") or {}
        if g.get("type") == "Point":
            out[squash(pr.get("name"))] = {"name": pr.get("name"), "lon": g["coordinates"][0],
                                           "lat": g["coordinates"][1], "id": f.get("id"), "lines": pr.get("lines")}
    return out


# ------------------------------------------------------------------------------------------------ placing
@dataclass
class Point:
    name: str
    pkg: int                       # index of the package in its line
    spec: dict
    role: str = "station"          # station | end
    lon: float | None = None
    lat: float | None = None
    confidence: str | None = None  # owner | exact | landmark | locality | estimate
    how: dict = field(default_factory=dict)
    reason: str = ""
    candidates: list = field(default_factory=list)
    closing: bool = False

    @property
    def placed(self) -> bool:
        return self.lon is not None

    @property
    def xy(self) -> tuple:
        return (self.lon, self.lat)

    def as_dict(self) -> dict:
        return {"name": self.name, "lon": self.lon, "lat": self.lat}


def _set(pt: Point, lon, lat, confidence: str, how: dict) -> None:
    pt.lon, pt.lat, pt.confidence, pt.how, pt.reason = round(lon, 6), round(lat, 6), confidence, how, ""


def place_points(points: list[Point], gaz: Gazetteer, existing: dict[str, dict], g: "Graph | None" = None) -> None:
    """Fix every point of one line in place (see the module docstring, step 1)."""
    for pt in points:
        s = pt.spec
        if s.get("lonlat"):
            _set(pt, s["lonlat"][0], s["lonlat"][1], "owner", {"method": "owner", "note": s.get("note", "")})
        elif s.get("existing"):
            st = existing.get(squash(s["existing"]))
            if st:
                _set(pt, st["lon"], st["lat"], "exact",
                     {"method": "existing station", "station": st["name"], "id": st.get("id")})
            else:
                pt.reason = f"existing station {s['existing']!r} not in our metro data"
        elif s.get("skip"):
            pt.reason = "not placed: named for the record only"
        elif not s.get("estimate"):
            for q in _as_list(s.get("match")) or [pt.name]:
                pt.candidates = gaz.match(q)
                if pt.candidates:
                    pt.how = {"query": q}
                    break
            if not pt.candidates:
                pt.reason = "no OpenStreetMap object of this name in the area"
    named = [pt for pt in points if pt.candidates and not pt.placed]
    # first pass: each name's best candidate, the one nearest the line between the fixed points around it
    for pt in named:
        _choose(pt, *_neighbours(points, pt, fixed_only=True), skip=set())
    # second pass: a match far off the line between its placed neighbours is a namesake; drop the worst, try that
    # name's next candidate, and look again until every match sits on the line
    skipped: dict[int, set] = defaultdict(set)
    for _round in range(4 * len(named) + 4):
        worst, worst_off = None, 0.0
        for pt in named:
            if not pt.placed:
                continue
            prev, nxt = _neighbours(points, pt)
            if not (prev and nxt):
                continue
            off = detour_km(prev.xy, pt.xy, nxt.xy)
            if off > max(MAX_DETOUR_KM, km_between(prev.xy, nxt.xy)) and off > worst_off:
                worst, worst_off = pt, off
        if worst is None:
            break
        skipped[id(worst)].add(worst.how.get("osm_id"))
        worst.how.setdefault("rejected", [])
        note = f"{worst.how.get('matched')} ({worst.how.get('tag')}) {worst_off:.1f} km off the line"
        rejected = worst.how["rejected"] + [note]
        worst.lon = worst.lat = worst.confidence = None
        if not _choose(worst, *_neighbours(points, worst), skip=skipped[id(worst)]):
            worst.how = {"rejected": rejected}
            worst.reason = "only namesakes off the line: " + "; ".join(rejected[:4])
        else:
            worst.how["rejected"] = rejected
    if g is not None:
        for pt in named:
            if pt.placed:
                _junction(pt, g)


def _neighbours(points: list[Point], pt: Point, fixed_only: bool = False) -> tuple[Point | None, Point | None]:
    i = points.index(pt)

    def ok(q: Point) -> bool:
        return q.placed and (not fixed_only or q.confidence in ("owner", "exact"))

    prev = next((q for q in reversed(points[:i]) if ok(q)), None)
    nxt = next((q for q in points[i + 1:] if ok(q)), None)
    return prev, nxt


def _choose(pt: Point, prev: Point | None, nxt: Point | None, skip: set) -> bool:
    """Place pt at its best remaining candidate: the best name / kind group first, then (a compass word aside) the
    one nearest the line between its neighbours."""
    cands = [c for c in pt.candidates if c.point.get("id") not in skip]
    if not cands:
        return False
    best = min(c.key()[:3] for c in cands)
    group = [c for c in cands if c.key()[:3] == best]
    compass = next((c.compass for c in group if c.compass), None)
    if compass:
        pool = [c for c in cands if c.key()[:2] == best[:2] and c.rank <= 4] or group
        c = _by_compass(pool, compass)[0]
    else:
        def cost(c):
            p = (c.lon, c.lat)
            if prev and nxt:
                return detour_km(prev.xy, p, nxt.xy)
            return km_between((prev or nxt).xy, p) if (prev or nxt) else 0.0
        c = min(group, key=cost)
    query = pt.how.get("query")
    _set(pt, c.lon, c.lat, c.confidence,
         {"method": "name", "query": query, "osm_id": c.point.get("id"), "osm_name": c.point["name"],
          "matched": c.matched, "tag": c.point.get("tag"), "tier": c.tier,
          **({"compass": c.compass} if c.compass else {})})
    return True


JUNCTION_WORDS = ("circle", "cross road", "cross roads", "char rasta", "chowk", "chokdi", "chowkdi", "junction")


def _junction(pt: Point, g: "Graph") -> None:
    """A "<place> Circle" matched only by <place>: move it to the major-road junction nearest that place."""
    q = norm(pt.how.get("query") or pt.name)
    matched = norm(pt.how.get("matched"))
    if not any(q.endswith(" " + w) for w in JUNCTION_WORDS) or any(w in matched for w in JUNCTION_WORDS):
        return
    if pt.how.get("tag", "").startswith(("junction", "highway=")):
        return
    j = g.nearest_junction(pt.xy, max_km=SNAP_KM)
    if j:
        lon, lat = g.xy[j[0]]
        pt.how = {**pt.how, "method": "name, then the nearest major-road junction",
                  "junction_km_from_match": round(j[1], 2), "junction_roads": sorted(g.junction_roads(j[0]))}
        pt.lon, pt.lat = round(lon, 6), round(lat, 6)


def _by_compass(cands: list[Candidate], compass: str) -> list[Candidate]:
    """Candidates of one name ordered furthest toward the compass word first (within the main cluster)."""
    mx = sorted(c.lon for c in cands)[len(cands) // 2]
    my = sorted(c.lat for c in cands)[len(cands) // 2]
    near = [c for c in cands if km_between((mx, my), (c.lon, c.lat)) <= 2.5] or cands
    sx, sy = {"north": (0, 1), "south": (0, -1), "east": (1, 0), "west": (-1, 0)}[compass]
    return sorted(near, key=lambda c: -(sx * c.lon + sy * c.lat))


# ------------------------------------------------------------------------------------------------ drawing a line
@dataclass
class Drawn:
    line: dict
    points: list[Point]
    coords: list             # the whole line
    cum: list                # cumulative km at each vertex
    pos: dict                # point index -> km along the line (placed points)
    segments: list[Segment]
    seg_span: list           # (start km, end km) per segment
    packages: list[dict]
    checks: list[dict]
    station_xy: dict = field(default_factory=dict)   # point index -> where the drawn line passes it
    curves: dict = field(default_factory=dict)       # smoothing: iterations, tightest radius


def line_points(line: dict) -> list[Point]:
    pts = []
    for k, pkg in enumerate(line["packages"]):
        for s in pkg["points"]:
            pts.append(Point(name=s["name"], pkg=k, spec=s, role=s.get("role", "station")))
    if line.get("closed") and pts:
        first = pts[0]
        pts.append(Point(name=first.name, pkg=len(line["packages"]) - 1, spec={**first.spec, "ch": line.get("closing_ch")},
                         role=first.role, closing=True))
    return pts


HARD = ("exact", "owner", "estimate")   # points the route goes through; the others are passed where the road goes
FIXED = ("owner", "estimate")           # points smoothing never moves (an existing station may ease existing_shift_m)


def draw_line(line: dict, graphs: dict[str, Graph], gaz: Gazetteer, existing: dict,
              rt: V.Routing | None = None) -> Drawn:
    """graphs: "road" (every routable road: the fallback), "wide" (the roads a viaduct follows; default: road) and
    "rail" (main railways, for points with via = "rail")."""
    rt = rt or V.Routing()
    g = graphs["road"]
    gw = graphs.get("wide") or g
    pts = line_points(line)
    head = pts[:-1] if line.get("closed") else pts
    place_points(head, gaz, existing, g)
    if line.get("closed"):
        c, f = pts[-1], pts[0]
        c.lon, c.lat, c.confidence, c.how, c.reason = f.lon, f.lat, f.confidence, f.how, f.reason
    pre: dict[int, list] = {}
    for i, pt in enumerate(pts):  # estimates: walk the tender length along a named road from the previous point
        est = pt.spec.get("estimate")
        if not est or pt.placed:
            continue
        prev_i = next((j for j in range(i - 1, -1, -1) if pts[j].placed), None)
        if prev_i is None:
            pt.reason = "estimate: no placed point before it"
            continue
        res = walk_along(g, pts[prev_i].xy, est["along"], float(est["km"]), est.get("heading", "south"))
        if not res:
            pt.reason = f"estimate: {est['along']!r} not found near {pts[prev_i].name}"
            continue
        coords, _km = res
        _set(pt, coords[-1][0], coords[-1][1], "estimate",
             {"method": "estimate", "along": est["along"], "km": est["km"], "from": pts[prev_i].name,
              "note": est.get("note", "")})
        pre[i] = coords
    placed = [i for i, p in enumerate(pts) if p.placed]
    hops = list(zip(placed, placed[1:]))
    mode = {h: ("estimate" if h[1] in pre else pts[h[1]].spec.get("via", "road")) for h in hops}

    def hard(i: int) -> bool:
        return pts[i].confidence in HARD

    def radius(i: int, base: float) -> float:
        return min(base, rt.exact_radius_km) if pts[i].confidence in ("exact", "owner") else base

    def ends(i_a: int, i_b: int, cs: list) -> list:
        """A path between two points, through the points themselves where they are fixed."""
        cs = [list(c) for c in cs]
        if hard(i_a):
            cs = [[pts[i_a].lon, pts[i_a].lat]] + cs
        if hard(i_b):
            cs = cs + [[pts[i_b].lon, pts[i_b].lat]]
        return cs

    res: dict[tuple[int, int], list[tuple[list, str, str]]] = {}   # hop -> pieces (coords, method, note)

    def pieces(gg: Graph, path: list[int], via: str, note: str, why: str = "") -> list[tuple[list, str, str]]:
        """A node path cut where it changes between wide and narrower roads (narrow runs under 150 m are kept
        with the wide road around them: a slip road, a junction)."""
        if len(path) < 2:  # two stations passed at the same node
            return [([list(gg.xy[path[0]]), list(gg.xy[path[0]])], via, note)]
        runs: list[list] = []
        for u, v in zip(path, path[1:]):
            narrow = via == "road" and (u, v) in gg.narrow
            if runs and runs[-1][0] == narrow:
                runs[-1][1].append(v)
            else:
                runs.append([narrow, [u, v]])
        for r in runs:
            if r[0] and line_km([gg.xy[n] for n in r[1]]) < 0.15:
                r[0] = False
        merged: list[list] = []
        for narrow, nodes in runs:
            if merged and merged[-1][0] == narrow:
                merged[-1][1] += nodes[1:]
            else:
                merged.append([narrow, nodes])
        out = []
        for narrow, nodes in merged:
            cs = [list(gg.xy[n]) for n in nodes]
            if narrow:
                out.append((cs, "road_fallback", (why + ": " if why else "") + "no wide road here: narrower roads"))
            else:
                out.append((cs, via, note))
        return out

    def pin(i_a: int, i_b: int, parts: list) -> list:
        """The line passes a fixed point (existing station, owner's point) exactly: the route's first / last node is
        replaced by it."""
        if hard(i_a):
            parts[0][0][0] = [pts[i_a].lon, pts[i_a].lat]
        if hard(i_b):
            parts[-1][0][-1] = [pts[i_b].lon, pts[i_b].lat]
        return parts

    def route_run(run: list[tuple[int, int]]) -> None:
        seq = [run[0][0]] + [x[1] for x in run]
        via = mode[run[0]]
        rail = via == "rail"
        gg = graphs.get("rail") if rail else g
        base = rt.rail_radius_km if rail else rt.station_radius_km
        chosen, paths = V.chain(gg, [pts[i].as_dict() for i in seq], [radius(i, base) for i in seq], rt,
                                narrow_factor=1.0 if rail else rt.narrow_factor)
        for k, (j, i) in enumerate(run):
            straight = km_between(pts[j].xy, pts[i].xy)
            note = pts[i].spec.get("via_note", "") if rail else ""
            path, why = paths[k], ""
            if path:
                km = line_km([gg.xy[n] for n in path])
                if rt.detour(km, straight):
                    why = f"{'the railway gives' if rail else 'wide roads give'} {km:.1f} km for {straight:.1f} km"
                    path = None
                    if not rail:  # the same two places by the shortest roads of any width
                        arrived, back = V.search(gg, {(chosen[k], -1): 0.0}, {chosen[k + 1]}, rt, narrow_factor=1.0)
                        if arrived:
                            p2 = V.unwind(back, min(arrived, key=arrived.get))
                            km2 = line_km([gg.xy[n] for n in p2])
                            if not rt.detour(km2, straight):
                                path = p2
                            else:
                                why += f"; any road gives {km2:.1f} km"
            else:
                why = "no railway near both stations" if rail else "no road near both stations connects them"
            if path:
                res[(j, i)] = pin(j, i, pieces(gg, path, via, note, why))
                continue
            a_xy = list(gg.xy[chosen[k]]) if chosen[k] is not None else [pts[j].lon, pts[j].lat]
            b_xy = list(gg.xy[chosen[k + 1]]) if chosen[k + 1] is not None else [pts[i].lon, pts[i].lat]
            res[(j, i)] = pin(j, i, [([a_xy, b_xy], "straight", why)])

    run: list[tuple[int, int]] = []
    for h in hops + [None]:
        if h is not None and mode[h] in ("road", "rail") and (not run or (run[-1][1] == h[0] and mode[run[-1]] == mode[h])):
            run.append(h)
            continue
        if run:
            route_run(run)
        run = [h] if h is not None and mode[h] in ("road", "rail") else []
    for h in hops:
        if h in res:
            continue
        j, i = h
        if mode[h] == "estimate":
            res[h] = [(pre[i], "road", f"along {pts[i].spec['estimate']['along']} for the tender length")]
        else:  # via = "straight": a river bridge, a railway crossing, open land
            res[h] = [([[pts[j].lon, pts[j].lat], [pts[i].lon, pts[i].lat]], "straight",
                       pts[i].spec.get("via_note") or "the spec asks for a straight line")]
    # one polyline: hops joined end to end (a straight stretch starts where the line is and ends where it goes on)
    verts: list = []
    marks: dict[int, int] = {}
    spans: list[tuple[int, int, str, str, int, int]] = []
    for n, (j, i) in enumerate(hops):
        parts = [([list(c) for c in cs], method, note) for cs, method, note in res[(j, i)]]
        for m, (cs, method, note) in enumerate(parts):
            if method == "straight":
                if verts and not (m == 0 and hard(j)):
                    cs[0] = list(verts[-1])
                last = m == len(parts) - 1
                if last and n + 1 < len(hops) and not hard(i) and res[hops[n + 1]][0][1] != "straight":
                    cs[-1] = list(res[hops[n + 1]][0][0][0])
            if not verts:
                verts.append(cs[0])
                marks[j] = 0
            elif cs[0] != verts[-1]:
                verts.append(cs[0])
            s0 = len(verts) - 1
            for c in cs[1:]:
                if c != verts[-1]:
                    verts.append(c)
            spans.append((s0, len(verts) - 1, method, note, j, i))
        marks[i] = len(verts) - 1
    if placed and not hops:
        verts, marks = [[pts[placed[0]].lon, pts[placed[0]].lat]], {placed[0]: 0}
    fixed = {marks[i] for i in marks if pts[i].confidence in FIXED}
    soft = {marks[i] for i in marks if pts[i].confidence == "exact"}
    coords, where, info = _smooth_line(verts, marks, fixed, soft, spans, rt)
    cum = [0.0]
    for a, b in zip(coords, coords[1:]):
        cum.append(cum[-1] + km_between(a, b))
    pos = {i: cum[where[m]] for i, m in marks.items()}
    station_xy = {i: coords[where[m]] for i, m in marks.items()}
    segments, seg_span = [], []
    for s0, s1, method, note, j, i in spans:
        a, b = cum[where[s0]], cum[where[s1]]
        segments.append(Segment(pts[j].name, pts[i].name, coords[where[s0]:where[s1] + 1], b - a, method, note))
        seg_span.append((a, b))
    d = Drawn(line, pts, coords, cum, pos, segments, seg_span, [], [], station_xy=station_xy, curves=info)
    d.packages = _cut_packages(d)
    d.checks = _checks(d)
    return d


def _smooth_line(verts: list, marks: dict[int, int], fixed: set[int], soft: set[int], spans: list, rt: V.Routing):
    """Resample the joined line, then smooth its tight bends (corridor_viaduct.smooth), holding the fixed points
    and the line's ends, and letting existing stations (soft) ease only existing_shift_m.
    Returns (lon/lat coords, {old vertex index: new index}, smoothing info)."""
    if len(verts) < 2:
        return [list(v) for v in verts], {k: k for k in range(len(verts))}, {}
    loc = V.Local(verts[0][0], verts[0][1])
    xy = [loc.xy(v) for v in verts]
    keep = set(marks.values()) | {s[0] for s in spans} | {s[1] for s in spans} | fixed | soft
    pts, where = V.resample(xy, sorted(keep), rt.step_m)
    hold = {where[i] for i in fixed} | {0, len(pts) - 1}
    pts, info = V.smooth(pts, hold, rt, caps={where[i]: rt.existing_shift_m for i in soft})
    return [loc.lonlat(q) for q in pts], where, info


def _boundary(d: Drawn, i: int) -> tuple[float | None, str]:
    """Km along the line of point i: where it is placed, else by chainage, else halfway between placed neighbours."""
    if i in d.pos:
        return d.pos[i], "station"
    before = [j for j in d.pos if j < i]
    after = [j for j in d.pos if j > i]
    if not before and not after:
        return None, "none"
    if not before:
        return d.pos[min(after)], "first placed point"
    if not after:
        return d.pos[max(before)], "last placed point"
    lo, hi = d.pos[max(before)], d.pos[min(after)]
    ch = d.points[i].spec.get("ch")
    if ch is not None:
        cb = [j for j in before if d.points[j].spec.get("ch") is not None]
        ca = [j for j in after if d.points[j].spec.get("ch") is not None]
        if cb and ca:
            j, k = max(cb), min(ca)
            cj, ck = d.points[j].spec["ch"], d.points[k].spec["ch"]
            if ck != cj:
                x = d.pos[j] + (d.pos[k] - d.pos[j]) * (ch - cj) / (ck - cj)
                return min(max(x, lo), hi), f"chainage {ch:.0f} m between {d.points[j].name} and {d.points[k].name}"
    return (lo + hi) / 2, f"halfway between {d.points[max(before)].name} and {d.points[min(after)].name}"


def slice_line(coords: list, cum: list, a: float, b: float) -> list:
    """The part of the polyline between km a and km b along it."""
    if b <= a or not coords:
        return []

    def at(x):
        for k in range(1, len(cum)):
            if cum[k] >= x:
                t = 0.0 if cum[k] == cum[k - 1] else (x - cum[k - 1]) / (cum[k] - cum[k - 1])
                return [coords[k - 1][0] + t * (coords[k][0] - coords[k - 1][0]),
                        coords[k - 1][1] + t * (coords[k][1] - coords[k - 1][1])]
        return list(coords[-1])

    out = [at(a)] + [list(coords[k]) for k in range(len(coords)) if a < cum[k] < b] + [at(b)]
    return [[round(x, 6), round(y, 6)] for x, y in out]


def _cut_packages(d: Drawn) -> list[dict]:
    pkgs = d.line["packages"]
    last_of = {}
    for i, p in enumerate(d.points):
        if not p.closing:
            last_of[p.pkg] = i
    if d.line.get("closed"):
        last_of[len(pkgs) - 1] = len(d.points) - 1
    out = []
    for k, pkg in enumerate(pkgs):
        si = 0 if k == 0 else last_of[k - 1]
        ei = last_of[k]
        a, how_a = _boundary(d, si)
        b, how_b = _boundary(d, ei)
        drawn = (b - a) if a is not None and b is not None and b > a else 0.0
        tender = float(pkg["km"]) if pkg.get("km") else None  # no official length on record: no check
        off = (drawn - tender) / tender * 100 if drawn and tender else None
        own = [i for i, p in enumerate(d.points) if p.pkg == k and not p.closing]
        straight, fallback = [], []
        for sg, (x, y) in zip(d.segments, d.seg_span):
            if sg.method in ("straight", "road_fallback") and a is not None and b is not None and y > a and x < b:
                part = slice_line(d.coords, d.cum, max(x, a), min(y, b))
                if len(part) >= 2:
                    (straight if sg.method == "straight" else fallback).append(part)
        by_estimate = any(d.points[i].confidence == "estimate" for i in own)
        out.append({"index": k, "spec": pkg, "start": si, "end": ei, "a": a, "b": b, "how_a": how_a, "how_b": how_b,
                    "drawn_km": round(drawn, 2), "tender_km": tender,
                    "off_pct": None if off is None else round(off, 1),
                    "length_ok": None if off is None or by_estimate else abs(off) <= TOLERANCE * 100,
                    "length_by_construction": by_estimate,
                    "coords": slice_line(d.coords, d.cum, a, b) if drawn else [],
                    "own": own, "straight": straight, "fallback": fallback})
    return out


def _checks(d: Drawn) -> list[dict]:
    out = []
    names = defaultdict(list)
    for i, p in enumerate(d.points):
        names[squash(p.name)].append(i)
    for c in d.line.get("checks", []):
        ia = names.get(squash(c["from"]), [None])[0]
        ib_list = names.get(squash(c["to"]), [None])
        ib = ib_list[-1] if c.get("to_closing") else ib_list[0]
        res = {"from": c["from"], "to": c["to"], "official_km": c["km"], "source": c.get("source")}
        if ia is None or ib is None:
            res["drawn_km"] = None
            res["note"] = "point not in the line"
        else:
            a, how_a = _boundary(d, ia)
            b, how_b = _boundary(d, ib)
            if a is None or b is None:
                res["drawn_km"] = None
            else:
                res["drawn_km"] = round(abs(b - a), 2)
                res["off_pct"] = round((abs(b - a) - c["km"]) / c["km"] * 100, 1)
                res["ok"] = abs(res["off_pct"]) <= TOLERANCE * 100
                if how_a != "station" or how_b != "station":
                    res["note"] = "an end is not placed: " + "; ".join(h for h in (how_a, how_b) if h != "station")
        out.append(res)
    return out


# ------------------------------------------------------------------------------------------------ output
def _source(spec: dict, sid: str) -> dict:
    """A station's source: id, title, date, url (the quote is in the collection's `sources`)."""
    s = next((x for x in spec.get("sources", []) if x["id"] == sid), {"id": sid})
    return {k: s[k] for k in ("id", "title", "date", "url") if k in s}


def _station_props(spec: dict, d: Drawn, i: int, order: int) -> dict:
    p = d.points[i]
    out = {"order": order, "name": p.name, "role": p.role, "placed": p.placed}
    if p.placed:
        on = d.station_xy.get(i) or [p.lon, p.lat]
        out.update({"lon": round(on[0], 6), "lat": round(on[1], 6), "confidence": p.confidence,
                    "found_at": {"lon": p.lon, "lat": p.lat}, "off_line_m": round(km_between(on, p.xy) * 1000),
                    "placed_by": p.how})
    else:
        out["why_not_placed"] = p.reason or "not placed"
    if p.spec.get("ch") is not None:
        out["chainage_m"] = p.spec["ch"]
    out["sources"] = [_source(spec, s) for s in _as_list(p.spec.get("source"))]
    if p.spec.get("note"):
        out["note"] = p.spec["note"]
    return out


def features(spec: dict, drawn: list[Drawn], osm_meta: dict, routing: dict | None = None,
             official: dict[int, dict] | None = None) -> dict:
    feats = []
    for d in drawn:
        line = d.line
        for pk in d.packages:
            pkg = pk["spec"]
            st = [_station_props(spec, d, i, n + 1) for n, i in enumerate(pk["own"])]
            ends = {}
            for key, i, how in (("from", pk["start"], pk["how_a"]), ("to", pk["end"], pk["how_b"])):
                p = d.points[i]
                ends[key] = {"name": p.name, "placed": p.placed, "cut": how}
                if p.placed:
                    on = d.station_xy.get(i) or [p.lon, p.lat]
                    ends[key].update({"lon": round(on[0], 6), "lat": round(on[1], 6), "confidence": p.confidence})
                elif pk["coords"]:
                    c = pk["coords"][0 if key == "from" else -1]
                    ends[key].update({"lon": c[0], "lat": c[1], "confidence": "cut"})
            props = {
                "id": f"{spec['id']}-pkg-{pkg['number']}", "corridor": line["id"], "corridor_name": line["name"],
                "metro_line": line.get("metro_line"), "agency": spec.get("agency"),
                "package": pkg["number"], "name": pkg.get("name") or package_name(pkg.get("title")),
                "tender_no": pkg.get("tender_no"), "title": pkg.get("title"),
                "from": ends["from"], "to": ends["to"],
                "stations": st, "stations_official": pkg.get("stations"),
                "stations_named": sum(1 for s in st if s["role"] == "station"),
                "stations_placed": sum(1 for s in st if s["role"] == "station" and s["placed"]),
                "tender_km": pk["tender_km"], "drawn_km": pk["drawn_km"], "off_pct": pk["off_pct"],
                "length_ok": pk["length_ok"], "tolerance_pct": TOLERANCE * 100,
                "segments": [{"from": s.a, "to": s.b, "method": s.method, "km": round(s.km, 2),
                              **({"note": s.note} if s.note else {})}
                             for s, (x, y) in zip(d.segments, d.seg_span)
                             if pk["a"] is not None and y > pk["a"] and x < pk["b"]],
                "straight": pk["straight"],
                "fallback": pk["fallback"],
                "estimated": True, "basis": "estimate",
                "method": "stations from official documents placed by name on OpenStreetMap, joined along wide "
                          "roads with turns penalised, curves eased to the minimum radius (tracker corridors draw)",
                "attribution": ATTRIBUTION, "licence": "ODbL",
                "osm_extract": osm_meta,
            }
            if pk["length_by_construction"]:
                props["length_note"] = ("an end was placed by measuring the tender length along a road, so the drawn "
                                        "length is not a check")
            if pkg.get("note"):
                props["note"] = pkg["note"]
            geometry = {"type": "LineString", "coordinates": pk["coords"]} if pk["coords"] else None
            off = (official or {}).get(pkg["number"])
            if off:
                geometry, props = _official_props(spec, props, off, pk["coords"], d)
            feats.append({"type": "Feature", "id": props["id"], "geometry": geometry, "properties": props})
    return {"type": "FeatureCollection", "name": spec["id"], "title": spec.get("title"),
            "estimated": not official or len(official) < len(feats),
            "attribution": ATTRIBUTION, "licence": LICENCE, "spec": _rel(spec.get("_path")),
            "osm_extract": osm_meta,
            "tolerance_pct": TOLERANCE * 100,
            "routing": routing or {},
            "curves": {d.line["id"]: d.curves for d in drawn},
            "sources": [{k: x[k] for k in ("id", "title", "date", "url", "where") if k in x}
                        for x in spec.get("sources", [])],
            "checks": [_official_check(d, c, feats) for d in drawn for c in d.checks],
            "features": feats}


def _official_check(d: Drawn, c: dict, feats: list[dict]) -> dict:
    """A chainage check on a line GMRC's drawing gives is measured on the drawing (its stations and ends)."""
    out = {"corridor": d.line["id"], **c}
    fs = [f for f in feats if f["properties"]["corridor"] == d.line["id"]]
    if len(fs) != 1 or fs[0]["properties"].get("estimated", True):
        return out
    from .corridor_cad import length, project
    p = fs[0]["properties"]
    coords = fs[0]["geometry"]["coordinates"]
    loc = V.Local(coords[0][0], coords[0][1])
    xy = [loc.xy(c) for c in coords]

    def at(name: str) -> float | None:
        if squash(name) == squash(p["from"]["name"]):
            return 0.0
        if squash(name) == squash(p["to"]["name"]):
            return length(xy) / 1000
        st = next((s for s in p["stations"] if squash(s["name"]) == squash(name)), None)
        return None if not st else project(xy, loc.xy((st["lon"], st["lat"])))[1] / 1000

    a, b = at(c["from"]), at(c["to"])
    if a is None or b is None:
        return {**out, "note": "superseded by GMRC's drawing; a point of the check is not on it"}
    km, ref = abs(b - a), c["official_km"]
    return {**out, "drawn_km": round(km, 2), "off_pct": round((km - ref) / ref * 100, 1),
            "ok": abs(km - ref) / ref <= TOLERANCE, "note": "measured on GMRC's drawing"}


def distances_m(line: list, ref: list, step_m: float = 25.0) -> dict | None:
    """How far one lon/lat line sits from another: median and maximum over points every step_m along it."""
    if not line or not ref or len(ref) < 2:
        return None
    loc = V.Local(ref[0][0], ref[0][1])
    R = [loc.xy(p) for p in ref]
    pts = V.resample([loc.xy(p) for p in line], [], step_m)[0] if len(line) >= 2 else [loc.xy(line[0])]
    ds = []
    for p in pts:
        best = math.inf
        for a, b in zip(R, R[1:]):
            dx, dy = b[0] - a[0], b[1] - a[1]
            L2 = dx * dx + dy * dy
            t = 0.0 if L2 == 0 else max(0.0, min(1.0, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / L2))
            best = min(best, math.hypot(p[0] - a[0] - t * dx, p[1] - a[1] - t * dy))
        ds.append(best)
    ds.sort()
    return {"median_m": round(ds[len(ds) // 2]), "max_m": round(ds[-1]), "samples": len(ds)}


def chain_ways(lines: list[list]) -> list:
    """OpenStreetMap ways joined end to end into one line (each next way turned to start where the line ends)."""
    lines = [list(l) for l in lines if len(l) >= 2]
    if not lines:
        return []
    out = lines.pop(0)
    while lines:
        best = None
        for i, l in enumerate(lines):
            for rev in (False, True):
                cand = l[::-1] if rev else l
                for at_end in (True, False):
                    d = km_between(out[-1] if at_end else out[0], cand[0] if at_end else cand[-1])
                    if best is None or d < best[0]:
                        best = (d, i, cand, at_end)
        _d, i, cand, at_end = best
        lines.pop(i)
        out = out + cand[1:] if at_end else cand[:-1] + out
    return out


def drop_parallel(lines: list[list], gap_m: float = 25.0, share: float = 0.6) -> list[list]:
    """Ways of one line mapped twice (one per track): keep the longest, and drop a way most of whose points lie within
    gap_m of those already kept. A way whose two ends are ends of ways already kept (the same nodes) links them: it is
    dropped only if most of its points lie near one kept way (a parallel track), not merely near the two ends it joins
    (Rapid Metro Gurugram's 58 m of track between its main line and the link to the loop)."""
    kept: list[list] = []
    loc = None

    def node(p):
        return (round(p[0], 7), round(p[1], 7))

    def near(p, k) -> bool:
        for a, b in zip(k, k[1:]):
            a, b = loc.xy(a), loc.xy(b)
            dx, dy = b[0] - a[0], b[1] - a[1]
            L2 = dx * dx + dy * dy
            t = 0.0 if L2 == 0 else max(0.0, min(1.0, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / L2))
            if math.hypot(p[0] - a[0] - t * dx, p[1] - a[1] - t * dy) <= gap_m:
                return True
        return False
    for l in sorted((l for l in lines if len(l) >= 2), key=line_km, reverse=True):
        loc = loc or V.Local(l[0][0], l[0][1])
        pts = V.resample([loc.xy(p) for p in l], [], 20.0)[0]
        if kept:
            ends = {node(k[0]) for k in kept} | {node(k[-1]) for k in kept}
            if node(l[0]) in ends and node(l[-1]) in ends and node(l[0]) != node(l[-1]):
                if any(sum(near(p, k) for p in pts) >= share * len(pts) for k in kept):
                    continue
            elif sum(any(near(p, k) for k in kept) for p in pts) >= share * len(pts):
                continue
        kept.append(l)
    return kept


def join_parts(lines: list[list], gap_km: float = 0.05) -> list[list]:
    """Ways joined where their ends meet (within gap_km): as few parts as the line really has."""
    parts = [list(l) for l in lines]
    joined = True
    while joined and len(parts) > 1:
        joined = False
        for i in range(len(parts)):
            for j in range(len(parts)):
                if i == j:
                    continue
                a, b = parts[i], parts[j]
                # end to start, end to end, and start to start (two ways mapped outward from one point)
                for x, y in ((a, b), (a, b[::-1]), (a[::-1], b)):
                    if km_between(x[-1], y[0]) <= gap_km:
                        parts[i] = x + y[1:]
                        parts.pop(j)
                        joined = True
                        break
                if joined:
                    break
            if joined:
                break
    return parts


def osm_features(spec: dict, metro: dict, existing: dict[str, dict]) -> dict[int, dict]:
    """Packages whose spec lists `osm_ways`: the line as OpenStreetMap contributors map it (railway=construction /
    proposed ways, from the metro scan), with the spec's existing stations on it. Not the agency's and not ours:
    estimated true, basis "osm"."""
    ways = {w["id"]: w for w in metro.get("ways") or []}
    out = {}
    for line in spec.get("lines", []):
        for pkg in line.get("packages", []):
            ids = [int(i) for i in pkg.get("osm_ways") or []]
            if not ids:
                continue
            missing = [i for i in ids if i not in ways]
            raw = [ways[i]["coords"] for i in ids if i in ways]
            parts = join_parts(drop_parallel(raw) if pkg.get("osm_one_track", True) else raw)
            if not parts:
                continue
            geom = ({"type": "LineString", "coordinates": parts[0]} if len(parts) == 1 else
                    {"type": "MultiLineString", "coordinates": parts})
            stations = []
            for pt in pkg.get("points", []):
                st = existing.get(squash(pt["existing"])) if pt.get("existing") else None
                if st and pt.get("role", "station") == "station":
                    stations.append({"name": pt["name"], "chainage_m": None, "lon": st["lon"], "lat": st["lat"],
                                     "placed_by": "existing station", "confidence": "exact"})
            kinds = sorted({ways[i]["tags"].get("railway", "") for i in ids if i in ways})
            out[pkg["number"]] = {"type": "Feature", "geometry": geom,
                                  "properties": {
                                      "package": pkg["number"], "estimated": True, "basis": "osm",
                                      "source": f"OpenStreetMap way{'s' if len(ids) > 1 else ''} "
                                                f"{', '.join(map(str, ids))} (railway={'/'.join(kinds)})",
                                      "drawing": None, "length_km": round(sum(line_km(p) for p in parts), 3),
                                      "stations": stations, "parts": len(parts),
                                      "osm_ways": [{"id": i, **ways[i]["tags"]} for i in ids if i in ways],
                                      "osm_missing": missing, "chainage": {}, "datum_check": {}}}
    return out


def _line_end(end: dict, at: list, osm: bool) -> dict:
    """A line end as the drawing has it; on an OpenStreetMap line only an end placed by name (an existing station)
    keeps its name at the line's end: the way's own end may be short of the terminus (Narela for Kundli)."""
    if osm and not end.get("placed"):
        return {k: v for k, v in end.items() if k not in ("lon", "lat", "confidence")} | {"cut": "osm", "lon": None,
                                                                                        "lat": None}
    return {**end, "lon": at[0], "lat": at[1], "confidence": "osm" if osm else "official",
            "cut": "osm" if osm else "drawing"}


def _official_props(spec: dict, props: dict, off: dict, estimate: list, d: Drawn) -> tuple[dict, dict]:
    """A package GMRC's own drawing gives: its centre line and stations replace the estimate (estimated: false); the
    estimate is kept only as the distance it sat from the drawing."""
    op = off["properties"]
    multi = off["geometry"]["type"] == "MultiLineString"
    coords = off["geometry"]["coordinates"]
    first = props["from"]
    osm = op.get("basis") == "osm"
    last = props["to"]
    # turn the line to run like the spec: from its placed first end (else toward its placed last end); an OSM way's
    # direction says nothing
    ref, at_start = ((first, True) if first.get("placed") and first.get("lon") is not None else
                     (last, False) if last.get("placed") and last.get("lon") is not None else (None, True))
    if ref is not None:
        r = (ref["lon"], ref["lat"])
        head, tail = (coords[0][0], coords[-1][-1]) if multi else (coords[0], coords[-1])
        if (km_between(tail, r) < km_between(head, r)) == at_start:
            coords = [part[::-1] for part in coords[::-1]] if multi else coords[::-1]
    flat = [p for part in coords for p in part] if multi else coords
    total = op["length_km"]
    src = ({"id": "osm", "title": op["source"], "url": "https://www.openstreetmap.org/copyright"} if osm
           else _source(spec, op["source"]) if op.get("source") else {})
    stations = []
    for n, st in enumerate(sorted(op["stations"], key=lambda x: km_between(flat[0], (x["lon"], x["lat"])))):
        stations.append({"order": n + 1, "name": st["name"], "role": "station", "placed": True, "lon": st["lon"],
                         "lat": st["lat"], "confidence": st.get("confidence", "official"), "chainage_m": st["chainage_m"],
                         "placed_by": {"method": st["placed_by"] if osm else f"GMRC drawing ({st['placed_by']})"},
                         "sources": [src]})
    def same(a: str, b: str) -> bool:  # "DPS Bopal" is the drawing's "DPS Bopal Road"
        ta, tb = tokens(a), tokens(b)
        return squash(a) == squash(b) or (bool(ta) and bool(tb) and (ta <= tb or tb <= ta))

    est = [s for s in props["stations"] if s.get("placed") and s["role"] == "station"]
    moved = {}
    for e in est:
        m = next((o for o in stations if same(e["name"], o["name"])), None)
        if m:
            moved[f"{e['name']} → {m['name']}" if e["name"] != m["name"] else e["name"]] = \
                round(km_between((e["lon"], e["lat"]), (m["lon"], m["lat"])) * 1000)
    tender = props["tender_km"]
    off_pct = round((total - tender) / tender * 100, 1) if tender else None
    new = {**props,
           "from": _line_end(props["from"], flat[0], osm),
           "to": _line_end(props["to"], flat[-1], osm),
           "stations": stations, "stations_named": len(stations), "stations_placed": len(stations),
           "drawn_km": total, "off_pct": off_pct, "length_ok": None if off_pct is None else abs(off_pct) <= TOLERANCE * 100,
           "segments": [{"from": props["from"]["name"], "to": props["to"]["name"], "method": "official",
                         "km": total}],
           "straight": [], "fallback": [],
           "estimated": bool(op.get("estimated", False)),
           "basis": "osm" if osm else "official",
           "source": op["source"] if osm else f"GMRC tender drawing {op['drawing']}",
           "source_document": src,
           "method": ("the line as OpenStreetMap contributors map it (proposed / construction ways), not the agency's "
                      "drawing" if osm else
                      "track centre line and stations taken from GMRC's tender CAD drawing (tracker corridors "
                      "cad-extract); OpenStreetMap only for the check of its coordinates"),
           **({"osm_ways": op.get("osm_ways")} if osm else
              {"drawing": {k: op.get(k) for k in ("drawing", "layer", "crs", "length_km", "chainage", "datum_check")}}),
           "estimate_vs_official": {"distance": None if multi else distances_m(estimate, coords), "estimate_km": props["drawn_km"],
                                    "station_moves_m": moved,
                                    "estimate_names_not_in_drawing": sorted(
                                        e["name"] for e in est if not any(same(e["name"], o["name"]) for o in stations))},
           }
    new.pop("length_note", None)
    if osm:
        new.pop("estimate_vs_official", None)  # nothing official to compare with
    return {"type": "MultiLineString" if multi else "LineString", "coordinates": coords}, new


def package_name(title: str | None) -> str | None:
    """"Construction of 4.62 km Elevated Viaduct from Dudheshwar to Vadaj, including ..." -> "Dudheshwar – Vadaj"."""
    m = re.search(r"\bfrom\s+(.+?)\s+to\s+(.+?)(?:,|\s+including\b|$)", title or "", re.I)
    return f"{m.group(1).strip()} – {m.group(2).strip()}" if m else None


def _rel(p) -> str | None:
    if not p:
        return None
    try:
        return str(Path(p).resolve().relative_to(config.REPO_ROOT))
    except ValueError:
        return str(p)


def build(spec: dict, osm: dict, existing: dict[str, dict]) -> tuple[dict, list[Drawn]]:
    """Place, route, cut and check every line of the spec; returns (FeatureCollection, drawn lines)."""
    rt = V.Routing.from_spec(spec.get("routing"))
    wide = V.wide_road_ids(osm["roads"], rt)
    wide_classes = tuple(rt.wide_classes) + tuple((rt.wide_secondary or {}).get("classes") or ())
    graphs = {"road": Graph(osm["roads"], tuple(dict.fromkeys(tuple(rt.fallback_classes) + wide_classes)), wide=wide),
              "rail": Graph(osm["roads"], ("rail",))}
    gaz = Gazetteer(osm["points"], tuple(spec["bbox"]) if spec.get("bbox") else None)
    drawn = [draw_line(line, graphs, gaz, existing, rt) for line in spec["lines"]]
    meta = {k: osm.get(k) for k in ("source", "sha256", "bytes", "made_at")}
    from . import corridor_cad as C
    official = C.load_official(spec) if spec.get("official") else {}
    if any(pkg.get("osm_ways") for line in spec["lines"] for pkg in line["packages"]):
        from . import corridor_osm as O
        official.update(osm_features(spec, O.load_metro(), existing))
    return features(spec, drawn, meta, rt.as_dict(), official), drawn


def write(fc: dict, out: Path) -> None:
    """The collection with one feature per line (readable diffs when a drawing is corrected)."""
    out.parent.mkdir(parents=True, exist_ok=True)
    head = {k: v for k, v in fc.items() if k != "features"}
    lines = [json.dumps(f, ensure_ascii=False, separators=(",", ":")) for f in fc["features"]]
    text = json.dumps(head, ensure_ascii=False, indent=1)[:-2] + ',\n "features": [\n' + ",\n".join(lines) + "\n ]\n}\n"
    json.loads(text)  # still valid JSON
    out.write_text(text, encoding="utf-8")


def summary_rows(fc: dict) -> list[dict]:
    rows = []
    for f in fc["features"]:
        p = f["properties"]
        st = [s for s in p["stations"] if s["role"] == "station"] + [s for s in p["stations"] if s["role"] == "end"]
        low = [s["name"] for s in p["stations"] if s["placed"] and s["confidence"] in ("locality", "estimate")]
        rows.append({"package": p["package"], "corridor": p["corridor_name"], "tender_km": p["tender_km"],
                     "drawn_km": p["drawn_km"], "off_pct": p["off_pct"], "length_ok": p["length_ok"],
                     "placed": sum(1 for s in p["stations"] if s["placed"]), "points": len(p["stations"]),
                     "stations_official": p["stations_official"], "low_confidence": low,
                     "unplaced": [s["name"] for s in st if not s["placed"]],
                     "straight": [f"{s['from']} – {s['to']}" for s in p["segments"] if s["method"] == "straight"]})
    return rows
