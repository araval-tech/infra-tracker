"""How an elevated viaduct runs, for corridor drawing (corridor_draw.py): wide roads, few turns, gentle curves.

  wide roads     trunk and primary roads, and secondary roads that are clearly wide: OSM lanes 4 or more, width 30 m
                 or more, a dual carriageway (dual_carriageway=yes, or a one-way carriageway with an opposite one
                 running beside it), or a named ring road or highway. Other secondary and tertiary roads cost
                 narrow_factor times their length, so they are used only where no wide road connects two stations
                 without a detour, and every stretch on them is marked.
  turns          the route search is over (node, previous node) states, so every turn costs by its angle and every
                 change from one named road to another costs too: the line keeps to one road instead of hopping
                 between parallel ones.
  curves         after routing, the line is resampled and smoothed where it bends tighter than min_radius_m (cutting
                 junction corners as a viaduct does); stations stay on the line, existing stations and owner
                 corrections do not move.

Every number is a default a spec can change in its [routing] table.
"""
from __future__ import annotations

import heapq
import math
import re
from dataclasses import dataclass, field

ROUTING = {
    "wide_classes": ["trunk", "trunk_link", "primary", "primary_link"],
    "wide_secondary": {"classes": ["secondary", "secondary_link"], "lanes": 4, "width_m": 30.0,
                       "dual_carriageway": True, "names": ["ring road", "highway"]},
    "fallback_classes": ["trunk", "trunk_link", "primary", "primary_link", "secondary", "secondary_link",
                         "tertiary", "tertiary_link"],
    "narrow_factor": 2.5,           # a km of narrower road costs this many km of wide road
    "max_detour_ratio": 1.5,        # a road path longer than this times the straight distance ...
    "max_detour_extra_km": 0.5,     # ... and this much more does not connect two stations for a viaduct
    "turn_penalty_km": [[20, 0.05], [45, 0.25], [90, 0.6], [150, 2.0]],   # [deflection over (degrees), km]
    "road_change_penalty_km": 0.3,  # leaving one named road for another
    "min_radius_m": 300.0,
    "station_radius_km": 0.4,       # a station may be passed this far from where its name was found
    "exact_radius_km": 0.3,         # ... an existing station or an owner's point
    "rail_radius_km": 1.0,
    "step_m": 20.0,                 # resampling step for smoothing
    "max_shift_m": 200.0,           # smoothing moves the line at most this far from the road it follows
    "existing_shift_m": 150.0,      # ... and an interchange station at most this far from the existing station
    "max_iterations": 6000,
}


@dataclass
class Routing:
    wide_classes: list = field(default_factory=lambda: list(ROUTING["wide_classes"]))
    wide_secondary: dict = field(default_factory=lambda: dict(ROUTING["wide_secondary"]))
    fallback_classes: list = field(default_factory=lambda: list(ROUTING["fallback_classes"]))
    narrow_factor: float = ROUTING["narrow_factor"]
    max_detour_ratio: float = ROUTING["max_detour_ratio"]
    max_detour_extra_km: float = ROUTING["max_detour_extra_km"]
    turn_penalty_km: list = field(default_factory=lambda: [list(x) for x in ROUTING["turn_penalty_km"]])
    road_change_penalty_km: float = ROUTING["road_change_penalty_km"]
    min_radius_m: float = ROUTING["min_radius_m"]
    station_radius_km: float = ROUTING["station_radius_km"]
    exact_radius_km: float = ROUTING["exact_radius_km"]
    rail_radius_km: float = ROUTING["rail_radius_km"]
    step_m: float = ROUTING["step_m"]
    max_shift_m: float = ROUTING["max_shift_m"]
    existing_shift_m: float = ROUTING["existing_shift_m"]
    max_iterations: int = ROUTING["max_iterations"]

    @classmethod
    def from_spec(cls, spec: dict | None) -> "Routing":
        r = cls()
        for k, v in (spec or {}).items():
            if not hasattr(r, k):
                raise ValueError(f"unknown [routing] setting {k!r}")
            if k == "wide_secondary":
                v = {**ROUTING["wide_secondary"], **v}
            setattr(r, k, v)
        return r

    def turn(self, deflection: float) -> float:
        km = 0.0
        for over, cost in sorted(self.turn_penalty_km):
            if deflection > over:
                km = cost
        return km

    def detour(self, km: float, straight: float) -> bool:
        return km > self.max_detour_ratio * straight and km > straight + self.max_detour_extra_km

    def as_dict(self) -> dict:
        return {k: getattr(self, k) for k in ROUTING}


# ------------------------------------------------------------------------------------------------ wide roads
def _num(s) -> float | None:
    m = re.match(r"\s*(\d+(?:\.\d+)?)", str(s or ""))
    return float(m.group(1)) if m else None


def _bearing(a, b) -> float:
    k = math.cos(math.radians((a[1] + b[1]) / 2))
    return math.degrees(math.atan2(b[1] - a[1], (b[0] - a[0]) * k)) % 360


def _local_bearing(nodes, i) -> float:
    """Bearing of the way's segment i -> i+1 (clamped to the way)."""
    i = max(0, min(i, len(nodes) - 2))
    return _bearing(nodes[i][1:], nodes[i + 1][1:])


def dual_carriageways(roads: list[dict], classes, gap_m: float = 60.0) -> set:
    """One-way ways of these classes with an opposite one-way way running beside them (within gap_m): the two
    carriageways of a divided road."""
    ones = [r for r in roads if r["hw"] in classes and r.get("oneway") in ("yes", "1", "-1") and len(r["nodes"]) >= 2]
    grid: dict[tuple, list] = {}
    for idx, r in enumerate(ones):
        for k, (_n, x, y) in enumerate(r["nodes"]):
            grid.setdefault((int(x * 2000), int(y * 2000)), []).append((idx, k))   # ~50 m cells
    out = set()
    deg = gap_m / 111_320
    for idx, r in enumerate(ones):
        ns = r["nodes"]
        mid = len(ns) // 2
        _n, x, y = ns[mid]
        b = _local_bearing(ns, max(0, mid - 1))
        found = False
        for gx in range(int((x - deg) * 2000), int((x + deg) * 2000) + 1):
            for gy in range(int((y - deg) * 2000), int((y + deg) * 2000) + 1):
                for jdx, k in grid.get((gx, gy), ()):
                    if jdx == idx:
                        continue
                    o = ones[jdx]["nodes"]
                    if math.hypot((o[k][1] - x) * 111_320 * math.cos(math.radians(y)), (o[k][2] - y) * 111_320) > gap_m:
                        continue
                    ob = _local_bearing(o, max(0, min(k, len(o) - 2)))
                    diff = abs((ob - b + 180) % 360 - 180)
                    if diff > 135:
                        found = True
                        break
                if found:
                    break
            if found:
                break
        if found:
            out.add(r["id"])
    return out


def wide_road_ids(roads: list[dict], rt: Routing) -> set:
    """Way ids of the roads a viaduct follows (see the module docstring)."""
    ws = rt.wide_secondary or {}
    sec = set(ws.get("classes") or ())
    keep = {r["id"] for r in roads if r["hw"] in rt.wide_classes}
    duals = dual_carriageways(roads, sec) if ws.get("dual_carriageway") else set()
    pats = [p.lower() for p in ws.get("names") or ()]
    for r in roads:
        if r["hw"] not in sec:
            continue
        lanes, width = _num(r.get("lanes")), _num(r.get("width"))
        name = (r.get("name") or "").lower()
        if ((ws.get("lanes") and lanes and lanes >= ws["lanes"]) or (ws.get("width_m") and width and width >= ws["width_m"])
                or r.get("dual_carriageway") == "yes" or r["id"] in duals or any(p in name for p in pats)):
            keep.add(r["id"])
    return keep


# ------------------------------------------------------------------------------------------------ turn-aware search
def deflection(a, b, c) -> float:
    """Degrees the line turns at b going a -> b -> c (0 straight on, 180 back)."""
    k = math.cos(math.radians(b[1]))
    v1 = ((b[0] - a[0]) * k, b[1] - a[1])
    v2 = ((c[0] - b[0]) * k, c[1] - b[1])
    n1, n2 = math.hypot(*v1), math.hypot(*v2)
    if n1 == 0 or n2 == 0:
        return 0.0
    cos = max(-1.0, min(1.0, (v1[0] * v2[0] + v1[1] * v2[1]) / (n1 * n2)))
    return math.degrees(math.acos(cos))


def same_road(a: str, b: str) -> bool:
    return not a or not b or a == b or a in b or b in a


def search(g, starts: dict, targets: set, rt: Routing, narrow_factor: float = 1.0) -> tuple[dict, dict]:
    """Dijkstra over (node, previous node) states from start states {(node, previous or -1): cost} until every
    target node is reached, and on by the largest single penalty so that arrivals from other directions (which may
    turn better onward) are kept too. Each step costs its length (times narrow_factor on a road that is not wide),
    plus the turn penalty for its angle, plus the road-change penalty when it leaves one named road for another.
    Returns ({arrival state at a target: cost}, back pointers)."""
    narrow = getattr(g, "narrow", ())
    slack = max([c for _d, c in rt.turn_penalty_km] or [0.0]) + rt.road_change_penalty_km
    dist = dict(starts)
    back: dict = {}
    heap = [(c, n, p) for (n, p), c in starts.items()]
    heapq.heapify(heap)
    arrived: dict = {}
    reached: set = set()
    bound = math.inf
    while heap:
        c, u, p = heapq.heappop(heap)
        if c > bound:
            break
        if dist.get((u, p), math.inf) < c:
            continue
        if u in targets:
            arrived[(u, p)] = c
            reached.add(u)
            if bound == math.inf and reached >= targets:
                bound = c + slack
        for v, d in g.adj[u]:
            if v == p:
                continue
            nc = c + (d * narrow_factor if (u, v) in narrow else d)
            if p != -1:
                nc += rt.turn(deflection(g.xy[p], g.xy[u], g.xy[v]))
                if not same_road(g.ident.get((p, u), ""), g.ident.get((u, v), "")):
                    nc += rt.road_change_penalty_km
            if nc < dist.get((v, u), math.inf):
                dist[(v, u)] = nc
                back[(v, u)] = (u, p)
                heapq.heappush(heap, (nc, v, u))
    return arrived, back


def unwind(back: dict, state) -> list:
    """The node path ending in `state`, back to the start state it came from (one no step improved on)."""
    nodes = [state[0]]
    while state in back:
        state = back[state]
        nodes.append(state[0])
    return nodes[::-1]


def chain(g, pts: list[dict], radii: list[float], rt: Routing, snap_weight: float = 1.5, narrow_factor: float = 1.0):
    """The cheapest turn-aware line passing near each point in turn: each point may be passed at any node within
    its radius (layered search; the direction the line arrives in is carried on, so turning back at a station costs
    like any U-turn). Returns (node chosen per point, node path per hop); None where nothing connects."""
    layers = [dict(g.within((p["lon"], p["lat"]), r)) for p, r in zip(pts, radii)]
    chosen = [None] * len(pts)
    paths = [None] * (len(pts) - 1)
    start = 0
    while start < len(pts) - 1:
        if not layers[start]:
            start += 1
            continue
        states = {(n, -1): d * snap_weight for n, d in layers[start].items()}
        steps, k = [], start
        while k + 1 < len(pts) and layers[k + 1]:
            arrived, back = search(g, states, set(layers[k + 1]), rt, narrow_factor)
            if not arrived:
                break
            steps.append((states, back))
            states = {s: c + layers[k + 1][s[0]] * snap_weight for s, c in arrived.items()}
            k += 1
        if k > start:
            state = min(states, key=states.get)
            chosen[k] = state[0]
            for h in range(k - 1, start - 1, -1):
                _starts, back = steps[h - start]
                nodes = [state[0]]
                while state in back:  # back to the start state this leg really began from
                    state = back[state]
                    nodes.append(state[0])
                paths[h] = nodes[::-1]
                chosen[h] = state[0]
        start = max(k, start + 1)
    return chosen, paths


# ------------------------------------------------------------------------------------------------ curves
class Local:
    """Metres east / north of a reference point (equirectangular; fine at city scale)."""

    def __init__(self, lon0: float, lat0: float):
        self.lon0, self.lat0 = lon0, lat0
        self.kx = 111_320 * math.cos(math.radians(lat0))
        self.ky = 110_574.0

    def xy(self, p) -> tuple[float, float]:
        return ((p[0] - self.lon0) * self.kx, (p[1] - self.lat0) * self.ky)

    def lonlat(self, q) -> list[float]:
        return [round(self.lon0 + q[0] / self.kx, 7), round(self.lat0 + q[1] / self.ky, 7)]


def resample(pts: list, keep: list[int], step: float) -> tuple[list, dict]:
    """Even spacing of about `step` between the kept vertices (which stay, exactly); returns (points, {old index:
    new index}) for the kept ones."""
    keep = sorted(set(keep) | {0, len(pts) - 1})
    out, where = [pts[0]], {0: 0}
    for a, b in zip(keep, keep[1:]):
        piece = pts[a:b + 1]
        seglen = [math.dist(piece[i], piece[i + 1]) for i in range(len(piece) - 1)]
        total = sum(seglen)
        n = max(1, round(total / step))
        if total > 0:
            for t in range(1, n):
                target, acc = total * t / n, 0.0
                for i, sl in enumerate(seglen):
                    if acc + sl >= target and sl > 0:
                        u = (target - acc) / sl
                        out.append((piece[i][0] + u * (piece[i + 1][0] - piece[i][0]),
                                    piece[i][1] + u * (piece[i + 1][1] - piece[i][1])))
                        break
                    acc += sl
        out.append(pts[b])
        where[b] = len(out) - 1
    return out, where


def circumradius(a, b, c) -> float:
    cross = (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])
    if abs(cross) < 1e-9:
        return math.inf
    return math.dist(a, b) * math.dist(b, c) * math.dist(c, a) / (2 * abs(cross))


def radius_at(pts: list, i: int, k: int) -> float:
    if i - k < 0 or i + k >= len(pts):
        return math.inf
    return circumradius(pts[i - k], pts[i], pts[i + k])


def smooth(pts: list, fixed: set[int], rt: Routing, chord_m: float = 60.0,
           caps: dict[int, float] | None = None) -> tuple[list, dict]:
    """Ease the line where it bends tighter than min_radius_m: a Laplacian smoothing confined to the tight places,
    never moving the fixed points, and never moving a point more than max_shift_m from where the route put it.
    A bend a fixed point forces (an existing station beside the road) is left and reported. Returns (points,
    {iterations, min_radius_m away from fixed points, tightest_at_fixed_m})."""
    pts = list(pts)
    orig = list(pts)
    n = len(pts)
    k = max(2, round(chord_m / rt.step_m))
    lam = 0.5
    near_fixed = {j for f in fixed for j in range(f - k, f + k + 1)}

    def tight_at(idx) -> set:
        return {i for i in idx if i not in near_fixed and radius_at(pts, i, k) < rt.min_radius_m}

    tight = tight_at(range(n))
    it, stall, best = 0, 0, len(tight)
    while tight and it < rt.max_iterations:
        act = set()
        for i in tight:
            act.update(range(max(1, i - k), min(n - 1, i + k + 1)))
        act -= fixed
        if not act:
            break
        new = {}
        for i in act:
            x = pts[i][0] + lam * ((pts[i - 1][0] + pts[i + 1][0]) / 2 - pts[i][0])
            y = pts[i][1] + lam * ((pts[i - 1][1] + pts[i + 1][1]) / 2 - pts[i][1])
            dx, dy = x - orig[i][0], y - orig[i][1]
            far = math.hypot(dx, dy)
            cap = (caps or {}).get(i, rt.max_shift_m)
            if far > cap:  # a viaduct cuts a corner, it does not leave the road (nor its interchange)
                x, y = orig[i][0] + dx * cap / far, orig[i][1] + dy * cap / far
            new[i] = (x, y)
        for i, q in new.items():
            pts[i] = q
        cand = set()
        for i in act:
            cand.update(range(max(0, i - k), min(n, i + k + 1)))
        tight = tight_at(tight | cand)
        it += 1
        if len(tight) < best:
            best, stall = len(tight), 0
        else:
            stall += 1
        if stall > 300:  # what is left cannot be eased within max_shift_m
            break
    free_r = [radius_at(pts, i, k) for i in range(n) if i not in near_fixed]
    fixed_r = [radius_at(pts, i, k) for i in range(n) if i in near_fixed and 0 <= i < n]
    lo = min(free_r) if free_r else math.inf
    lf = min(fixed_r) if fixed_r else math.inf
    info = {"iterations": it, "min_radius_m": None if lo == math.inf else round(lo),
            "tightest_at_fixed_m": None if lf == math.inf else round(lf),
            "tight_points_left": len(tight)}
    return pts, info


def simplify(pts: list, tol: float, keep: set[int] = frozenset()) -> list[int]:
    """Douglas-Peucker indices to keep (tol in the points' units), always keeping `keep`."""
    if len(pts) < 3:
        return list(range(len(pts)))
    out = {0, len(pts) - 1} | {i for i in keep if 0 <= i < len(pts)}
    stack = [(0, len(pts) - 1)]
    while stack:
        a, b = stack.pop()
        if b <= a + 1:
            continue
        ax, ay = pts[a]
        bx, by = pts[b]
        L = math.hypot(bx - ax, by - ay)
        best, bi = -1.0, None
        for i in range(a + 1, b):
            px, py = pts[i]
            d = (abs((bx - ax) * (ay - py) - (ax - px) * (by - ay)) / L) if L else math.hypot(px - ax, py - ay)
            if d > best:
                best, bi = d, i
        if best > tol:
            out.add(bi)
            stack += [(a, bi), (bi, b)]
    return sorted(out)
