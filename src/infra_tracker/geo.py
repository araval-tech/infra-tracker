"""Small pure-Python geometry helpers for GeoJSON (lon/lat, EPSG:4326).

Simplification is Douglas-Peucker per line part (iterative, so long routes don't hit the recursion limit) followed
by rounding to a fixed number of decimals and dropping repeated points; Z values are dropped. Good enough for
display: routes are drawn at national or district scale, never measured from the simplified copy (the full
geometry stays in the raw store).
"""

from __future__ import annotations

import hashlib
import json
import math
from typing import Iterable

# tolerances in degrees (1e-4 deg ~ 11 m at the equator)
DETAIL_TOLERANCE = 2e-4  # per-project display geometry (~20 m), 5 decimals
DETAIL_DECIMALS = 5
NATIONAL_TOLERANCE = 1e-3  # national map files (~110 m), 4 decimals
NATIONAL_DECIMALS = 4
BOUNDARY_TOLERANCE = 2e-3  # state boundaries for the map (~220 m)
BOUNDARY_DECIMALS = 3


def _perp_sq(p, a, b) -> float:
    """Squared distance from p to segment a-b (planar, in degrees; fine at these tolerances)."""
    ax, ay = a[0], a[1]
    dx, dy = b[0] - ax, b[1] - ay
    if dx == 0 and dy == 0:
        return (p[0] - ax) ** 2 + (p[1] - ay) ** 2
    t = ((p[0] - ax) * dx + (p[1] - ay) * dy) / (dx * dx + dy * dy)
    t = 0.0 if t < 0 else 1.0 if t > 1 else t
    return (p[0] - (ax + t * dx)) ** 2 + (p[1] - (ay + t * dy)) ** 2


def rdp(points: list, tolerance: float) -> list:
    """Douglas-Peucker on one line (list of [x, y, ...]); keeps both ends."""
    n = len(points)
    if n < 3 or tolerance <= 0:
        return list(points)
    tol_sq = tolerance * tolerance
    keep = [False] * n
    keep[0] = keep[-1] = True
    stack = [(0, n - 1)]
    while stack:
        i, j = stack.pop()
        if j <= i + 1:
            continue
        a, b = points[i], points[j]
        best, idx = -1.0, -1
        for k in range(i + 1, j):
            d = _perp_sq(points[k], a, b)
            if d > best:
                best, idx = d, k
        if best > tol_sq:
            keep[idx] = True
            stack.append((i, idx))
            stack.append((idx, j))
    return [p for p, k in zip(points, keep) if k]


def _round_line(points: Iterable, decimals: int) -> list:
    out: list = []
    for p in points:
        q = [round(float(p[0]), decimals), round(float(p[1]), decimals)]
        if not out or out[-1] != q:
            out.append(q)
    return out


def simplify_line(points: list, tolerance: float, decimals: int) -> list:
    return _round_line(rdp([[float(p[0]), float(p[1])] for p in points], tolerance), decimals)


def simplify_ring(points: list, tolerance: float, decimals: int) -> list | None:
    """A closed ring; None when it collapses below a triangle."""
    ring = simplify_line(points, tolerance, decimals)
    if len(ring) < 3:
        return None
    if ring[0] != ring[-1]:
        ring.append(ring[0])
    return ring if len(ring) >= 4 else None


def line_parts(geom: dict | None) -> list[list]:
    """Line parts of a LineString / MultiLineString (other types: [])."""
    if not geom:
        return []
    t, c = geom.get("type"), geom.get("coordinates") or []
    if t == "LineString":
        return [c] if c else []
    if t == "MultiLineString":
        return [part for part in c if part]
    if t == "GeometryCollection":
        return [p for g in geom.get("geometries") or [] for p in line_parts(g)]
    return []


def count_points(geom: dict | None) -> int:
    if not geom:
        return 0
    t, c = geom.get("type"), geom.get("coordinates")
    if t == "Point":
        return 1
    if t in ("LineString", "MultiPoint"):
        return len(c or [])
    if t in ("MultiLineString", "Polygon"):
        return sum(len(x) for x in c or [])
    if t == "MultiPolygon":
        return sum(len(r) for poly in c or [] for r in poly)
    if t == "GeometryCollection":
        return sum(count_points(g) for g in geom.get("geometries") or [])
    return 0


def merge_lines(geoms: Iterable[dict | None]) -> dict | None:
    parts = [p for g in geoms for p in line_parts(g)]
    if not parts:
        return None
    return {"type": "MultiLineString", "coordinates": parts}


def simplify_lines(geom: dict | None, tolerance: float, decimals: int) -> dict | None:
    """LineString/MultiLineString -> simplified LineString (one part) or MultiLineString; None when empty."""
    parts = []
    for part in line_parts(geom):
        s = simplify_line(part, tolerance, decimals)
        if len(s) >= 2:
            parts.append(s)
        elif len(s) == 1 and not parts:
            parts.append([s[0], s[0]])  # a very short route: keep it visible as a degenerate segment
    if not parts:
        return None
    if len(parts) == 1:
        return {"type": "LineString", "coordinates": parts[0]}
    return {"type": "MultiLineString", "coordinates": parts}


def simplify_polygons(geom: dict | None, tolerance: float, decimals: int) -> dict | None:
    if not geom:
        return None
    polys = geom.get("coordinates") or []
    if geom.get("type") == "Polygon":
        polys = [polys]
    elif geom.get("type") != "MultiPolygon":
        return None
    out = []
    for poly in polys:
        rings = []
        for i, ring in enumerate(poly):
            r = simplify_ring(ring, tolerance, decimals)
            if r is None:
                if i == 0:
                    break  # outer ring collapsed: drop the polygon (a tiny island)
                continue
            rings.append(r)
        if rings:
            out.append(rings)
    if not out:
        return None
    return {"type": "MultiPolygon", "coordinates": out} if len(out) > 1 else {"type": "Polygon", "coordinates": out[0]}


def _all_xy(geom: dict | None):
    if not geom:
        return
    t, c = geom.get("type"), geom.get("coordinates")
    if t == "Point":
        yield c
    elif t in ("LineString", "MultiPoint"):
        yield from c or []
    elif t in ("MultiLineString", "Polygon"):
        for part in c or []:
            yield from part
    elif t == "MultiPolygon":
        for poly in c or []:
            for ring in poly:
                yield from ring
    elif t == "GeometryCollection":
        for g in geom.get("geometries") or []:
            yield from _all_xy(g)


def bbox(geom: dict | None, decimals: int = 4) -> list[float] | None:
    xs, ys = [], []
    for p in _all_xy(geom):
        xs.append(p[0])
        ys.append(p[1])
    if not xs:
        return None
    return [round(min(xs), decimals), round(min(ys), decimals), round(max(xs), decimals), round(max(ys), decimals)]


def _seg_len(a, b) -> float:
    # equirectangular length (degrees scaled by cos(lat)); only used to find the midpoint along a route
    k = math.cos(math.radians((a[1] + b[1]) / 2))
    return math.hypot((b[0] - a[0]) * k, b[1] - a[1])


def length_km(geom: dict | None) -> float:
    """Length of a LineString / MultiLineString in km (equirectangular, 1 degree of latitude = 111.195 km)."""
    return sum(_seg_len(a, b) for part in line_parts(geom) for a, b in zip(part, part[1:])) * 111.195


def line_midpoint(geom: dict | None, decimals: int = 5) -> list[float] | None:
    """The point halfway along the route (lies on the line, unlike a centroid of a curved road)."""
    parts = line_parts(geom)
    segs = [(a, b, _seg_len(a, b)) for part in parts for a, b in zip(part, part[1:])]
    total = sum(s[2] for s in segs)
    if not segs:
        pts = [p for part in parts for p in part]
        return [round(pts[0][0], decimals), round(pts[0][1], decimals)] if pts else None
    if total == 0:
        a = segs[0][0]
        return [round(a[0], decimals), round(a[1], decimals)]
    half, run = total / 2, 0.0
    for a, b, d in segs:
        if run + d >= half:
            t = (half - run) / d if d else 0
            return [round(a[0] + t * (b[0] - a[0]), decimals), round(a[1] + t * (b[1] - a[1]), decimals)]
        run += d
    b = segs[-1][1]
    return [round(b[0], decimals), round(b[1], decimals)]


def _in_ring(x: float, y: float, ring: list) -> bool:
    inside = False
    n = len(ring)
    j = n - 1
    for i in range(n):
        xi, yi = ring[i][0], ring[i][1]
        xj, yj = ring[j][0], ring[j][1]
        if (yi > y) != (yj > y) and x < (xj - xi) * (y - yi) / ((yj - yi) or 1e-300) + xi:
            inside = not inside
        j = i
    return inside


def point_in_polygon(pt: list[float], geom: dict | None) -> bool:
    if not geom or not pt:
        return False
    polys = geom.get("coordinates") or []
    if geom.get("type") == "Polygon":
        polys = [polys]
    elif geom.get("type") != "MultiPolygon":
        return False
    x, y = pt[0], pt[1]
    for poly in polys:
        if poly and _in_ring(x, y, poly[0]) and not any(_in_ring(x, y, hole) for hole in poly[1:]):
            return True
    return False


class AreaIndex:
    """Point -> area name lookup over a few dozen polygons (states), with a bbox prefilter."""

    def __init__(self, areas: Iterable[tuple[str, dict]]):
        self.areas = [(name, geom, bbox(geom, 6)) for name, geom in areas if geom]

    def lookup(self, pt: list[float] | None) -> str | None:
        if not pt:
            return None
        for name, geom, bb in self.areas:
            if bb and bb[0] <= pt[0] <= bb[2] and bb[1] <= pt[1] <= bb[3] and point_in_polygon(pt, geom):
                return name
        return None


def geom_sha(geom: dict | None) -> str | None:
    if not geom:
        return None
    return hashlib.sha256(json.dumps(geom, separators=(",", ":"), sort_keys=True).encode()).hexdigest()


def dumps(geom: dict | None) -> str | None:
    return json.dumps(geom, separators=(",", ":")) if geom else None
