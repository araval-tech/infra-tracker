"""Traced routes for the news maps (owner, 19-Dec-2026: "Maps are bad" -> "I would prefer traced maps" -> "Like with
metro guy"): a story's road or railway drawn where it really runs, never a straight line between its two ends.

A route comes from, in this order (news_maps.plan):
  a. the project's own line (the agency's alignment we hold: NHAI's Data Lake, a corridor drawing);
  b. a road that is already there (a widening, an upgrade): along the OpenStreetMap road that carries the story's
     highway number, between the two places the record names (trace_road);
  c. a railway that is already there: along OpenStreetMap's railway between two stations (trace_rail);
  d. a new road or railway OpenStreetMap does not have: the points stored with the story (map.trace), traced by
     Kaam Chalu Hai from an official document (a DPR, an ESIA, a gazette's villages), credited and drawn dashed;
  e. none of these: the named places alone, no line.

A traced length is checked against the length or chainage the record states: within LENGTH_TOLERANCE (25 %) the line
is drawn, else nothing is and the reason is logged. The national OpenStreetMap context (picture_context.py) is the
only map data used; never Google, never Nominatim. Map data © OpenStreetMap contributors (ODbL).
"""
from __future__ import annotations

import heapq
import math
import re
from dataclasses import dataclass

from . import picture_context as PC

LENGTH_TOLERANCE = 0.25          # a traced length within 25 % of the stated one is believed
SNAP_REF_KM = 6.0                # a named place is joined to its highway within this distance
SNAP_ANY_KM = 2.0                # ... or to any road within this one when the highway is not mapped near it
JOIN_M = 40.0                    # a road's end this close to another road's line meets it (simplification drops nodes)
OFF_REF = {0: 2.5, 1: 2.5, 2: 3.5}   # cost per metre off the story's highway, by road class (on it: 1)
MIN_ON_REF = 0.6                 # a route must run mostly on the story's highway


@dataclass
class Trace:
    coords: list                 # [[lon, lat] ...]
    km: float
    basis: str                   # "project" | "osm_road" | "osm_rail" | "document"
    on_ref: float = 1.0          # share of the length on the story's highway (a road trace)
    dashed: bool = False
    note: str = ""


# ------------------------------------------------------------------------------------------------ helpers
def km_between(a, b) -> float:
    k = math.cos(math.radians((a[1] + b[1]) / 2))
    return math.hypot((a[0] - b[0]) * k, a[1] - b[1]) * 111.2


def line_km(coords) -> float:
    return sum(km_between(a, b) for a, b in zip(coords, coords[1:]))


def ref_keys(ref: str | None) -> set[str]:
    """The highway numbers in a ref, normalized: 'NH202 / 102A' -> {'NH202', 'NH102A'}; 'NH-31D' -> {'NH31D'};
    'NE-4' -> {'NE4'}; '31D' (a record's bare number) -> {'NH31D'}."""
    out, prefix = set(), "NH"
    for part in re.split(r"[/;,&]| and ", str(ref or ""), flags=re.I):
        p = re.sub(r"[\s\-.]", "", part).upper()
        if not p:
            continue
        m = re.match(r"^(NH|NE|SH|MDR|AH)?(\d{1,4}[A-Z]{0,3})$", p)
        if not m:
            continue
        if m.group(1):
            prefix = m.group(1)
        out.add((m.group(1) or prefix) + m.group(2))
    return out


def ref_label(key: str) -> str:
    """'NH31D' -> 'NH 31D' (the way a sign reads)"""
    m = re.match(r"^(NH|NE|SH|MDR|AH)(.+)$", key)
    return f"{m.group(1)} {m.group(2)}" if m else key


def _xy(lat0: float):
    kx, ky = 111_320 * math.cos(math.radians(lat0)), 110_574.0
    return kx, ky


def cut_line(coords: list, from_km: float, to_km: float) -> list:
    """The piece of a line between two distances along it (km)."""
    out, acc = [], 0.0
    lo, hi = sorted((from_km, to_km))
    for a, b in zip(coords, coords[1:]):
        d = km_between(a, b)
        if acc + d >= lo and acc <= hi and d > 0:
            t0, t1 = max(0.0, (lo - acc) / d), min(1.0, (hi - acc) / d)
            p0 = [a[0] + (b[0] - a[0]) * t0, a[1] + (b[1] - a[1]) * t0]
            p1 = [a[0] + (b[0] - a[0]) * t1, a[1] + (b[1] - a[1]) * t1]
            if not out:
                out.append(p0)
            out.append(p1)
        acc += d
    return [[round(x, 5), round(y, 5)] for x, y in out]


def nearest_on_line(coords: list, p) -> tuple[float, float]:
    """(km off the line, km along it) of the point of the line nearest p."""
    kx, ky = _xy(p[1])
    best, acc = (math.inf, 0.0), 0.0
    for a, b in zip(coords, coords[1:]):
        ax, ay = (a[0] - p[0]) * kx, (a[1] - p[1]) * ky
        bx, by = (b[0] - p[0]) * kx, (b[1] - p[1]) * ky
        dx, dy = bx - ax, by - ay
        L2 = dx * dx + dy * dy
        t = 0.0 if L2 == 0 else max(0.0, min(1.0, -(ax * dx + ay * dy) / L2))
        d = math.hypot(ax + t * dx, ay + t * dy) / 1000
        if d < best[0]:
            best = (d, acc + t * math.sqrt(L2) / 1000)
        acc += math.sqrt(L2) / 1000
    return best


# ------------------------------------------------------------------------------------------------ roads
class RoadNet:
    """The national context's roads in a box as a graph: a node per vertex (ways that share an OpenStreetMap node
    share its coordinates), an edge per segment; a way's end within JOIN_M of another way's line is joined to that
    line's nearest vertex (the 15 m simplification may have dropped the node they share)."""

    def __init__(self, pc: PC.Context, box: tuple, classes=(0, 1, 2)):
        self.pc = pc
        self.pos: list[tuple[float, float]] = []
        self.idx: dict[tuple[int, int], int] = {}
        self.adj: list[list[tuple[int, float, bool]]] = []     # (node, metres, on the story's highway?) per way below
        self.ways: list[tuple[int, set[str], list[int]]] = []  # (class, ref keys, node ids)
        lat0 = (box[1] + box[3]) / 2
        self.kx, self.ky = _xy(lat0)
        for i in pc._ids("roads", box):
            cl, ref, _nm, pts = pc.roads[i]
            if cl not in classes:
                continue
            xs, ys = pts[0::2], pts[1::2]
            if max(xs) / PC.E5 < box[0] or min(xs) / PC.E5 > box[2] or max(ys) / PC.E5 < box[1] \
                    or min(ys) / PC.E5 > box[3]:
                continue
            ids = [self._node(x, y) for x, y in zip(xs, ys)]
            self.ways.append((cl, ref_keys(ref), ids))
        self.grid: dict[tuple[int, int], set[int]] = {}
        for _cl, _refs, ids in self.ways:
            for n in ids:
                self.grid.setdefault(self._cell(n), set()).add(n)
        self.edges: list[dict[int, tuple[float, int]]] = [dict() for _ in self.pos]   # n -> {m: (metres, way)}
        for w, (_cl, _refs, ids) in enumerate(self.ways):
            for a, b in zip(ids, ids[1:]):
                if a != b:
                    self._edge(a, b, self._m(a, b), w)
        # joins at a way's end the shared node of which simplification dropped
        for w, (_cl, _refs, ids) in enumerate(self.ways):
            for end in (ids[0], ids[-1]):
                if len(self.edges[end]) > 1:
                    continue
                q = self.nearest(self.pos[end], JOIN_M / 1000, exclude_way=w)
                if q is not None and q != end:
                    self._edge(end, q, self._m(end, q), w)

    def _node(self, x: int, y: int) -> int:
        k = (x, y)
        i = self.idx.get(k)
        if i is None:
            i = self.idx[k] = len(self.pos)
            self.pos.append((x / PC.E5, y / PC.E5))
        return i

    def _cell(self, n: int) -> tuple[int, int]:
        x, y = self.pos[n]
        return int(math.floor(x / 0.005)), int(math.floor(y / 0.005))

    def _m(self, a: int, b: int) -> float:
        (x1, y1), (x2, y2) = self.pos[a], self.pos[b]
        return math.hypot((x1 - x2) * self.kx, (y1 - y2) * self.ky)

    def _edge(self, a: int, b: int, m: float, w: int) -> None:
        for u, v in ((a, b), (b, a)):
            old = self.edges[u].get(v)
            if old is None or m < old[0]:
                self.edges[u][v] = (m, w)

    def nearest(self, p, max_km: float, refs: set[str] | None = None, exclude_way: int | None = None) -> int | None:
        """The vertex nearest p within max_km: on a way carrying one of `refs` when given."""
        on = None
        if refs is not None or exclude_way is not None:
            on = set()
            for w, (_cl, rk, ids) in enumerate(self.ways):
                if w == exclude_way:
                    continue
                if refs is None or rk & refs:
                    on.update(ids)
        cx, cy = int(math.floor(p[0] / 0.005)), int(math.floor(p[1] / 0.005))
        r = int(max_km / 0.5) + 1
        best = None
        for dx in range(-r, r + 1):
            for dy in range(-r, r + 1):
                for n in self.grid.get((cx + dx, cy + dy), ()):
                    if on is not None and n not in on:
                        continue
                    d = math.hypot((self.pos[n][0] - p[0]) * self.kx, (self.pos[n][1] - p[1]) * self.ky) / 1000
                    if d <= max_km and (best is None or d < best[0]):
                        best = (d, n)
        return best[1] if best else None

    def route(self, a: int, b: int, refs: set[str]) -> tuple[list, float, float] | None:
        """The cheapest way from node a to node b, a metre on the story's highway costing 1 and off it OFF_REF:
        (coords, km, share of the length on the highway)."""
        on_ref = [bool(rk & refs) for _cl, rk, _ids in self.ways]
        cls = [cl for cl, _rk, _ids in self.ways]
        tx, ty = self.pos[b]

        def h(n):
            return math.hypot((self.pos[n][0] - tx) * self.kx, (self.pos[n][1] - ty) * self.ky)
        dist, prev = {a: 0.0}, {}
        heap = [(h(a), 0.0, a)]
        while heap:
            _f, c, n = heapq.heappop(heap)
            if n == b:
                break
            if c > dist.get(n, math.inf):
                continue
            for m, (metres, w) in self.edges[n].items():
                nc = c + metres * (1.0 if on_ref[w] else OFF_REF.get(cls[w], 3.5))
                if nc < dist.get(m, math.inf):
                    dist[m] = nc
                    prev[m] = (n, metres, on_ref[w])
                    heapq.heappush(heap, (nc + h(m), nc, m))
        if b not in dist:
            return None
        chain, n, total, on = [b], b, 0.0, 0.0
        while n != a:
            p, metres, r = prev[n]
            total += metres
            on += metres if r else 0.0
            chain.append(p)
            n = p
        chain.reverse()
        coords = [[round(self.pos[n][0], 5), round(self.pos[n][1], 5)] for n in chain]
        return coords, total / 1000, (on / total if total else 1.0)


def trace_road(pc: PC.Context, a, b, refs: set[str], *, stated_km: float | None = None, log=print,
               name: str = "") -> Trace | None:
    """A road that is already there, between two places ([lon, lat]), along the road carrying one of `refs`:
    None (and the reason logged) when either place is not near that road, no way joins them, the way leaves the
    highway for most of its length, or its length is not within LENGTH_TOLERANCE of the stated one."""
    span = km_between(a, b)
    pad = max(6.0, 0.35 * span) / 111.0
    box = (min(a[0], b[0]) - pad * 1.2, min(a[1], b[1]) - pad, max(a[0], b[0]) + pad * 1.2, max(a[1], b[1]) + pad)
    net = RoadNet(pc, box)
    ends = []
    for p in (a, b):
        n = net.nearest(p, SNAP_REF_KM, refs=refs) if refs else None
        if n is None:
            n = net.nearest(p, SNAP_ANY_KM)
        ends.append(n)
    if None in ends:
        log(f"trace {name}: an end is not near {'/'.join(sorted(refs)) or 'a road'} ({SNAP_REF_KM:g} km); no line")
        return None
    got = net.route(ends[0], ends[1], refs)
    if not got:
        log(f"trace {name}: no road joins the two ends; no line")
        return None
    coords, km, on = got
    if refs and on < MIN_ON_REF:
        log(f"trace {name}: only {on:.0%} of the way runs on {'/'.join(sorted(refs))}; no line")
        return None
    if stated_km and not (1 - LENGTH_TOLERANCE <= km / stated_km <= 1 + LENGTH_TOLERANCE):
        log(f"trace {name}: {km:.1f} km along the road against {stated_km:g} km stated (outside "
            f"{LENGTH_TOLERANCE:.0%}); no line")
        return None
    return Trace(coords=_simplify(coords), km=round(km, 2), basis="osm_road", on_ref=round(on, 3))


def trace_centred(pc: PC.Context, centre, refs: set[str], km: float, *, log=print, name: str = "") -> Trace | None:
    """A stretch the record places in a town ("2.88 km in Peren town"): `km` of the highway, half each way from the
    point of it nearest the town (within 1.5 km)."""
    pad = (km + 4) / 111.0
    box = (centre[0] - pad, centre[1] - pad, centre[0] + pad, centre[1] + pad)
    net = RoadNet(pc, box)
    n = net.nearest(centre, 1.5, refs=refs)
    if n is None:
        log(f"trace {name}: {'/'.join(sorted(refs))} does not pass within 1.5 km of the town; no line")
        return None
    on = [bool(rk & refs) for _cl, rk, _ids in net.ways]
    walks = sorted((_walk(net, n, m, on, km * 500) for m, (_mm, w) in net.edges[n].items() if on[w]),
                   key=lambda t: -t[0])
    if len(walks) < 2 or walks[1][0] < km * 500 * 0.6:
        log(f"trace {name}: the highway does not run {km / 2:g} km both ways from the town; no line")
        return None
    one, two = walks[0][1], walks[1][1]
    coords = one[::-1] + two[1:]
    return Trace(coords=coords, km=round(line_km(coords), 2), basis="osm_road", on_ref=1.0)


def _walk(net: RoadNet, start: int, first: int, on: list[bool], limit_m: float) -> tuple[float, list]:
    """Along the highway from `start` through `first`, the straightest way on at each junction, for `limit_m`:
    (metres walked, [[lon, lat] ...] cut at the limit)."""
    def ang(a, b):
        return math.atan2((net.pos[b][1] - net.pos[a][1]) * net.ky, (net.pos[b][0] - net.pos[a][0]) * net.kx)
    path, prev, cur, acc = [start, first], start, first, net.edges[start][first][0]
    seen = {start, first}
    while acc < limit_m:
        nxt = [(q, mm) for q, (mm, w) in net.edges[cur].items() if on[w] and q not in seen]
        if not nxt:
            break
        heading = ang(prev, cur)
        q, mm = min(nxt, key=lambda t: abs((ang(cur, t[0]) - heading + math.pi) % (2 * math.pi) - math.pi))
        path.append(q)
        seen.add(q)
        prev, cur, acc = cur, q, acc + mm
    coords = [[net.pos[i][0], net.pos[i][1]] for i in path]
    return acc, cut_line(coords, 0.0, limit_m / 1000)


def _simplify(coords: list, tol_m: float = 12.0) -> list:
    pts = PC.simplify([tuple(c) for c in coords], tol_m)
    return [[round(x, 5), round(y, 5)] for x, y in pts]


# ------------------------------------------------------------------------------------------------ railways
def trace_rail(pc: PC.Context, a, b, *, stated_km: float | None = None, net=None, log=print,
               name: str = "") -> Trace | None:
    """A railway that is already there, between two points (stations, [lon, lat]), along OpenStreetMap's railway
    network (rail_route.Network): None when either is not on a railway (600 m) or the length is off."""
    from . import rail_route as RR
    net = net or RR.Network(pc)
    sa, sb = net.snap(a[0], a[1]), net.snap(b[0], b[1])
    if not sa or not sb:
        log(f"trace {name}: an end is not on a railway; no line")
        return None
    straight = km_between(a, b)
    got = net.route(sa, sb, prefer_new=False, max_km=max(stated_km or 0, straight * 1.6 + 10))
    if not got:
        log(f"trace {name}: no railway joins the two stations; no line")
        return None
    coords, km, _new = got
    if stated_km and not (1 - LENGTH_TOLERANCE <= km / stated_km <= 1 + LENGTH_TOLERANCE):
        log(f"trace {name}: {km:.1f} km along the railway against {stated_km:g} km stated; no line")
        return None
    if km > straight * 1.6 + 10:
        log(f"trace {name}: the railway goes round ({km:.0f} km for {straight:.0f} km straight); no line")
        return None
    return Trace(coords=coords, km=round(km, 2), basis="osm_rail")


# ------------------------------------------------------------------------------------------------ stored traces
def stored(trace: dict | None) -> Trace | None:
    """A trace stored with the story (map.trace): {points [[lon, lat] ...], source, basis, km?, dashed?}. A trace
    from a document is drawn dashed (our tracing of a drawing, not the surveyed line); one along OpenStreetMap solid."""
    if not trace or len(trace.get("points") or []) < 2:
        return None
    pts = [[round(float(x), 5), round(float(y), 5)] for x, y, *_ in trace["points"]]
    kind = trace.get("kind") or "document"
    return Trace(coords=pts, km=round(line_km(pts), 2), basis=kind,
                 dashed=bool(trace.get("dashed", kind == "document")), note=trace.get("basis") or "")


def checked(tr: Trace, stated_km: float | None, *, log=print, name: str = "") -> Trace | None:
    """A trace whose length agrees with the stated one (LENGTH_TOLERANCE), else None, logged."""
    if tr and stated_km and not (1 - LENGTH_TOLERANCE <= tr.km / stated_km <= 1 + LENGTH_TOLERANCE):
        log(f"trace {name}: {tr.km:.1f} km traced against {stated_km:g} km stated; no line")
        return None
    return tr
