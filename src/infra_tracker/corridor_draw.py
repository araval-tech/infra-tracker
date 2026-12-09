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
2. Connect consecutive placed points by the shortest path over trunk, primary, secondary and tertiary roads (elevated
   viaducts run along road medians). A run of stations is routed as one chain (route_chain): the line may pass each
   station anywhere within a few hundred metres, so it does not zig-zag to touch a node beside every stop. A hop the
   roads do not connect, or connect only by a detour (DETOUR_RATIO and DETOUR_EXTRA_KM), gets a straight line,
   listed as `straight` in the feature's segments. A point's `via` in the spec can ask for the railway instead (a
   metro-cum-regional-rail corridor) or for a straight line (a river bridge), with `via_note` saying why.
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

ATTRIBUTION = "Map data © OpenStreetMap contributors"
LICENCE = "ODbL 1.0 (OpenStreetMap); station names from the official documents cited per station"
SPEC_DIR = config.REPO_ROOT / "config" / "corridor_drawings"
TOLERANCE = 0.15            # a package drawn more than 15 % longer or shorter than its tender length fails the check
ROUTE_CLASSES = ("trunk", "trunk_link", "primary", "primary_link", "secondary", "secondary_link", "tertiary",
                 "tertiary_link")
SNAP_KM = 1.2               # a point further than this from a routable road is joined by a straight line
DETOUR_RATIO = 1.3          # a road path longer than 1.3x the straight distance between two stations ...
DETOUR_EXTRA_KM = 0.5       # ... and 0.5 km more than it is not how a viaduct goes: straight line instead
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


class Gazetteer:
    """Named OpenStreetMap points of one area, indexed for name matching."""

    def __init__(self, points: list[dict], bbox: tuple | None = None):
        self.entries: list[tuple[str, frozenset, frozenset, dict, str, str]] = []
        for p in points:
            if bbox and not (bbox[0] <= p["lon"] <= bbox[2] and bbox[1] <= p["lat"] <= bbox[3]):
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

    def __init__(self, roads: list[dict], classes=ROUTE_CLASSES):
        self.xy: dict[int, tuple[float, float]] = {}
        self.adj: dict[int, list[tuple[int, float]]] = defaultdict(list)
        self.names: dict[tuple[int, int], tuple[str, str]] = {}
        self.major: dict[int, list[str]] = defaultdict(list)   # node -> the major roads through it (name, ref or class)
        for r in roads:
            if r["hw"] not in classes:
                continue
            ns = r["nodes"]
            ident = r.get("name") or r.get("ref") or ""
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

    def multi_source(self, starts: dict[int, float], targets: set[int]) -> tuple[dict, dict]:
        """Dijkstra from several start nodes at once (each with a starting cost) until every target is settled."""
        dist = dict(starts)
        pred: dict[int, int | None] = {n: None for n in starts}
        heap = [(c, n) for n, c in starts.items()]
        heapq.heapify(heap)
        left = set(targets)
        done = set()
        while heap and left:
            g, u = heapq.heappop(heap)
            if u in done:
                continue
            done.add(u)
            left.discard(u)
            for v, d in self.adj[u]:
                if g + d < dist.get(v, math.inf):
                    dist[v] = g + d
                    pred[v] = u
                    heapq.heappush(heap, (g + d, v))
        return {t: dist[t] for t in targets if t in done}, pred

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


def connect(g: Graph, a: dict, b: dict, via: str = "road", note: str = "") -> Segment:
    """The drawn stretch between two placed points: a path over g (roads, or the railway for via "rail"), else a
    straight line with the reason. via "straight" asks for the straight line (a river bridge, say)."""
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
    if km > DETOUR_RATIO * straight and km > straight + DETOUR_EXTRA_KM:
        return flat(f"{what} give a {km:.1f} km detour for {straight:.1f} km")
    return Segment(a["name"], b["name"], coords, km, via, note)


CHAIN_RADIUS_KM = {"exact": 0.3, "owner": 0.3}   # how far the line may pass from a point; others: 0.45 km
RAIL_RADIUS_KM = 1.0   # a station of a line along the railway may sit up to 1 km from the track
SNAP_WEIGHT = 2.0   # each km between a point and where the line passes it costs as much as 2 km of road


def route_chain(g: Graph, pts: list[dict], radius: float = 0.45) -> tuple[list[int | None], list[list[int] | None]]:
    """The shortest road line passing near each point in turn (layered multi-source Dijkstra): each point may be
    passed at any road node within its radius, so the line does not zig-zag to touch a node beside each station.
    Returns (the node chosen per point, the node path per hop); None where the roads do not connect."""
    layers = [dict(g.within((p["lon"], p["lat"]), min(radius, CHAIN_RADIUS_KM.get(p.get("confidence"), radius)))
                   or ([g.nearest((p["lon"], p["lat"]))] if g.nearest((p["lon"], p["lat"])) else []))
              for p in pts]
    chosen: list[int | None] = [None] * len(pts)
    paths: list[list[int] | None] = [None] * (len(pts) - 1)
    start = 0
    while start < len(pts) - 1:
        if not layers[start]:
            start += 1
            continue
        cost = {n: d * SNAP_WEIGHT for n, d in layers[start].items()}
        preds, k = [], start
        while k + 1 < len(pts) and layers[k + 1]:
            reached, pred = g.multi_source(cost, set(layers[k + 1]))
            if not reached:
                break
            preds.append(pred)
            cost = {t: c + layers[k + 1][t] * SNAP_WEIGHT for t, c in reached.items()}
            k += 1
        if k > start:  # backtrack the chain start..k
            node = min(cost, key=cost.get)
            chosen[k] = node
            for h in range(k - 1, start - 1, -1):
                pred = preds[h - start]
                path = [node]
                while pred.get(path[-1]) is not None:
                    path.append(pred[path[-1]])
                paths[h] = path[::-1]
                node = path[-1]
                chosen[h] = node
        start = max(k, start + 1)
    return chosen, paths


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


def draw_line(line: dict, graphs: dict[str, Graph], gaz: Gazetteer, existing: dict) -> Drawn:
    """graphs: {"road": the road graph, "rail": the railway graph (for points with via = "rail")}."""
    g = graphs["road"]
    pts = line_points(line)
    head = pts[:-1] if line.get("closed") else pts
    place_points(head, gaz, existing, g)
    if line.get("closed"):
        c, f = pts[-1], pts[0]
        c.lon, c.lat, c.confidence, c.how, c.reason = f.lon, f.lat, f.confidence, f.how, f.reason
    pre: dict[int, Segment] = {}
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
        pre[i] = Segment(pts[prev_i].name, pt.name, coords, line_km(coords), "road",
                         f"along {est['along']} for the tender length")
    placed = [i for i, p in enumerate(pts) if p.placed]
    hops = list(zip(placed, placed[1:]))
    mode = {h: ("estimate" if h[1] in pre else pts[h[1]].spec.get("via", "road")) for h in hops}
    # road (or rail) hops in runs: one chain each, so a station is passed where the roads go, not touched by a spur
    chained = ("road", "rail")
    anchor: dict[tuple[int, int], tuple[list, list]] = {}   # hop -> (coords, [method, note])
    run: list[tuple[int, int]] = []
    for h in hops + [None]:
        if h is not None and mode[h] in chained and (not run or (run[-1][1] == h[0] and mode[run[-1]] == mode[h])):
            run.append(h)
            continue
        if run:
            seq = [run[0][0]] + [x[1] for x in run]
            via = mode[run[0]]
            what = "railway" if via == "rail" else "roads"
            chosen, paths = route_chain(graphs.get(via, g),
                                        [{**pts[i].as_dict(), "confidence": pts[i].confidence} for i in seq],
                                        radius=RAIL_RADIUS_KM if via == "rail" else 0.45)
            gg = graphs.get(via, g)
            for k, hop in enumerate(run):
                a, b = pts[hop[0]], pts[hop[1]]
                path = paths[k]
                pa = list(gg.xy[chosen[k]]) if chosen[k] is not None else [a.lon, a.lat]
                pb = list(gg.xy[chosen[k + 1]]) if chosen[k + 1] is not None else [b.lon, b.lat]
                straight = km_between(a.xy, b.xy)
                note = b.spec.get("via_note", "") if via == "rail" else ""
                if path:
                    coords = [list(gg.xy[n]) for n in path]
                    km = line_km(coords)
                    if km > DETOUR_RATIO * straight and km > straight + DETOUR_EXTRA_KM:
                        anchor[hop] = ([pa, pb], ["straight", f"{what} give a {km:.1f} km detour for {straight:.1f} km"])
                    else:
                        anchor[hop] = (coords, [via, note])
                else:
                    anchor[hop] = ([pa, pb], ["straight", f"the {what} do not connect"])
        run = [h] if h is not None and mode[h] in chained else []
    coords: list = []
    cum: list = []
    pos: dict = {}
    segments, spans = [], []

    def extend(cs: list) -> None:
        for c in cs:
            if coords and abs(c[0] - coords[-1][0]) < 1e-9 and abs(c[1] - coords[-1][1]) < 1e-9:
                continue
            cum.append(cum[-1] + km_between(coords[-1], c) if coords else 0.0)
            coords.append([round(c[0], 7), round(c[1], 7)])

    if placed:
        extend([[pts[placed[0]].lon, pts[placed[0]].lat]])
        pos[placed[0]] = 0.0
    for n, hop in enumerate(hops):
        j, i = hop
        if hop in anchor:
            cs, (method, note) = anchor[hop]
        else:
            via = mode[hop]
            seg = pre.get(i) or connect(graphs.get(via, g), pts[j].as_dict(), pts[i].as_dict(), via,
                                        pts[i].spec.get("via_note", ""))
            cs, method, note = seg.coords, seg.method, seg.note
        start = cum[-1]
        extend(cs)
        pos[i] = cum[-1]
        if hop in anchor and (n == len(hops) - 1 or mode[hops[n + 1]] != mode[hop]):
            extend([[pts[i].lon, pts[i].lat]])  # back onto the point where the run of roads (or rail) ends
            pos[i] = cum[-1]
        segments.append(Segment(pts[j].name, pts[i].name, cs, cum[-1] - start, method, note))
        spans.append((start, cum[-1]))
    d = Drawn(line, pts, coords, cum, pos, segments, spans, [], [])
    d.packages = _cut_packages(d)
    d.checks = _checks(d)
    return d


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
        tender = float(pkg["km"])
        off = (drawn - tender) / tender * 100 if drawn else None
        own = [i for i, p in enumerate(d.points) if p.pkg == k and not p.closing]
        straight = []
        for sg, (x, y) in zip(d.segments, d.seg_span):
            if sg.method == "straight" and a is not None and b is not None and y > a and x < b:
                part = slice_line(d.coords, d.cum, max(x, a), min(y, b))
                if len(part) >= 2:
                    straight.append(part)
        by_estimate = any(d.points[i].confidence == "estimate" for i in own)
        out.append({"index": k, "spec": pkg, "start": si, "end": ei, "a": a, "b": b, "how_a": how_a, "how_b": how_b,
                    "drawn_km": round(drawn, 2), "tender_km": tender,
                    "off_pct": None if off is None else round(off, 1),
                    "length_ok": None if off is None or by_estimate else abs(off) <= TOLERANCE * 100,
                    "length_by_construction": by_estimate,
                    "coords": slice_line(d.coords, d.cum, a, b) if drawn else [],
                    "own": own, "straight": straight})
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
        out.update({"lon": p.lon, "lat": p.lat, "confidence": p.confidence, "placed_by": p.how})
    else:
        out["why_not_placed"] = p.reason or "not placed"
    if p.spec.get("ch") is not None:
        out["chainage_m"] = p.spec["ch"]
    out["sources"] = [_source(spec, s) for s in _as_list(p.spec.get("source"))]
    if p.spec.get("note"):
        out["note"] = p.spec["note"]
    return out


def features(spec: dict, drawn: list[Drawn], osm_meta: dict) -> dict:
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
                    ends[key].update({"lon": p.lon, "lat": p.lat, "confidence": p.confidence})
                elif pk["coords"]:
                    c = pk["coords"][0 if key == "from" else -1]
                    ends[key].update({"lon": c[0], "lat": c[1], "confidence": "cut"})
            props = {
                "id": f"{spec['id']}-pkg-{pkg['number']}", "corridor": line["id"], "corridor_name": line["name"],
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
                "estimated": True,
                "method": "stations from official documents placed by name on OpenStreetMap, joined by the "
                          "shortest path over major roads (tracker corridors draw)",
                "attribution": ATTRIBUTION, "licence": "ODbL",
                "osm_extract": osm_meta,
            }
            if pk["length_by_construction"]:
                props["length_note"] = ("an end was placed by measuring the tender length along a road, so the drawn "
                                        "length is not a check")
            if pkg.get("note"):
                props["note"] = pkg["note"]
            feats.append({"type": "Feature", "id": props["id"],
                          "geometry": {"type": "LineString", "coordinates": pk["coords"]} if pk["coords"] else None,
                          "properties": props})
    return {"type": "FeatureCollection", "name": spec["id"], "title": spec.get("title"), "estimated": True,
            "attribution": ATTRIBUTION, "licence": LICENCE, "spec": _rel(spec.get("_path")),
            "osm_extract": osm_meta,
            "tolerance_pct": TOLERANCE * 100,
            "sources": [{k: x[k] for k in ("id", "title", "date", "url", "where") if k in x}
                        for x in spec.get("sources", [])],
            "checks": [{"corridor": d.line["id"], **c} for d in drawn for c in d.checks],
            "features": feats}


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
    graphs = {"road": Graph(osm["roads"], tuple(spec.get("road_classes") or ROUTE_CLASSES)),
              "rail": Graph(osm["roads"], ("rail",))}
    gaz = Gazetteer(osm["points"], tuple(spec["bbox"]) if spec.get("bbox") else None)
    drawn = [draw_line(line, graphs, gaz, existing) for line in spec["lines"]]
    meta = {k: osm.get(k) for k in ("source", "sha256", "bytes", "made_at")}
    return features(spec, drawn, meta), drawn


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
