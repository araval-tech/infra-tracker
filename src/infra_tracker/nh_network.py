"""The national highway network as the NHAI Data Lake draws it (GeoServer layer `nh_network_of_india_new`).

    https://datalakew.nhai.gov.in/geoserver/NHAI/ows?service=WFS&version=2.0.0&request=GetFeature
        &typeNames=NHAI:nh_network_of_india_new&outputFormat=application/json&srsName=EPSG:4326&propertyName=...

7,452 segments (6,687 of them `road_type` National Highway), each with its NH number (`road_name`, e.g. "NH-548B"),
state, the agency that develops it (NHAI / Road_Wing / NHIDCL / Others), lane status and length (`len`, km; the
NH segments add up to ~146,800 km, MoRTH's own total is 146,194 km). Same host and rules as the Data Lake source
(robots.txt 404, one GET, no retries); only the fields below are requested (the layer also carries toll rates and
traffic counts, which are not needed). ~120 MB as GeoJSON: read at most monthly, kept gzip-compressed in the raw
store; the table keeps each segment's lines simplified to ~20 m. For routing, every line part is an edge of the NH's
graph and part ends closer than 1 km are one node (the map is digitised in many pieces).

What it is used for: `corridors.approximate_routes` draws a route-less NH work along its own NH between the two end
places its name gives (GeoNames), instead of a straight line between them. Such a line is still approximate (where
exactly the work starts and ends is the gazetteer's guess, and the network is NHAI's map of the road, not the
work's alignment): it is stored with method `nh_network`, drawn dashed and labelled approximate like every other
approximate route. The network itself is not drawn on the site.
"""

from __future__ import annotations

import heapq
import json
import math
import re
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timezone
from urllib.parse import urlencode

from sqlalchemy import Column, Float, Integer, MetaData, String, Table, Text, inspect, select

from . import geo

SOURCE = "nhai_dl"  # the Data Lake: the fetch is recorded under the source it comes from
LAYER = "nh_network_of_india_new"
BASE = "https://datalakew.nhai.gov.in/geoserver/NHAI/ows"
PROPS = ("objectid", "i", "j", "state_ut", "road_name", "road_type", "agency", "lane_statu", "len", "geom")
REFRESH_DAYS = 30
SIMPLIFY_DEG = 0.0002  # ~20 m
SNAP_KM = 8.0  # an end place must lie this close to the NH's line
NODE_KM = 1.0  # line ends closer than this are one node of the network

nh_metadata = MetaData()

nh_network = Table(
    "nh_network", nh_metadata,
    Column("id", Integer, primary_key=True),  # row number (the layer repeats some objectids)
    Column("objectid", Integer),
    Column("nh", String(12), index=True),  # normalised number ("548B", "NE4"); None for non-NH roads
    Column("road_name", String(120)),
    Column("road_type", String(40)),
    Column("state", String(60)),
    Column("agency", String(20)),  # NHAI | Road_Wing | NHIDCL | Others (as printed)
    Column("lanes", String(12)),
    Column("len_km", Float),
    Column("geometry", Text),  # GeoJSON MultiLineString (simplified)
    Column("snapshot", String(10)),  # date the layer was read
)


def ensure_tables(eng) -> None:
    if "nh_network" not in set(inspect(eng).get_table_names()):
        nh_metadata.create_all(eng)


def layer_url() -> str:
    from .sources.nhai_datalake import assert_allowed

    assert_allowed(LAYER)
    q = {"service": "WFS", "version": "2.0.0", "request": "GetFeature", "typeNames": f"NHAI:{LAYER}",
         "outputFormat": "application/json", "srsName": "EPSG:4326", "propertyName": ",".join(PROPS)}
    return BASE + "?" + urlencode(q, safe=":,/")


_NH = re.compile(r"^\s*N\.?\s?H\s*[-.]?\s*0*(\d{1,3})\s*([A-Z]{0,3})\s*$", re.I)
_NE = re.compile(r"^\s*NE\s*-?\s*0*(\d{1,2}[A-Z]?)\s*$", re.I)


def norm_nh(road_name: str | None) -> str | None:
    """'NH-548B' / 'NH 143 H' / 'NH-04' -> '548B' / '143H' / '4'; 'NE7' -> 'NE7'; corridor names -> None."""
    s = road_name or ""
    m = _NH.match(s)
    if m:
        return f"{int(m.group(1))}{m.group(2).upper()}"
    m = _NE.match(s)
    return f"NE{m.group(1).upper()}" if m else None


def _km(a, b) -> float:
    lon1, lat1, lon2, lat2 = map(math.radians, (a[0], a[1], b[0], b[1]))
    h = math.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    return 2 * 6371.0 * math.asin(math.sqrt(min(1.0, h)))


def rows_from_layer(payload: dict, snapshot: str) -> list[dict]:
    out, seen = [], set()
    for f in (payload or {}).get("features") or []:
        p = f.get("properties") or {}
        parts = [s for s in (geo.simplify_line(pt, SIMPLIFY_DEG, 5) for pt in geo.line_parts(f.get("geometry")))
                 if len(s) >= 2 and s[0] != s[-1] or len(s) > 2]
        key = (p.get("objectid"), p.get("road_name"), json.dumps(parts[0][:3]) if parts else None)
        if not parts or key in seen:  # the layer lists some features twice
            continue
        seen.add(key)
        out.append({"id": len(out) + 1, "objectid": p.get("objectid"), "nh": norm_nh(p.get("road_name")),
                    "road_name": (p.get("road_name") or "")[:120] or None, "road_type": p.get("road_type"),
                    "state": p.get("state_ut"), "agency": p.get("agency"), "lanes": p.get("lane_statu"),
                    "len_km": round(float(p["len"]), 3) if p.get("len") is not None else None,
                    "geometry": json.dumps({"type": "MultiLineString", "coordinates": parts}, separators=(",", ":")),
                    "snapshot": snapshot})
    return out


def _age_days(iso: str | None) -> float | None:
    if not iso:
        return None
    try:
        t = datetime.fromisoformat(iso)
    except ValueError:
        return None
    if t.tzinfo is None:
        t = t.replace(tzinfo=timezone.utc)
    return (datetime.now(timezone.utc) - t).total_seconds() / 86400


def fetch(eng, *, force: bool = False, run_id: str | None = None, log=print) -> dict:
    """Read the layer (at most monthly) into the nh_network table. The response is kept gzip-compressed in the raw
    store under the Data Lake source."""
    from .http import Blocked, FetchError, PoliteClient, RobotsDisallowed

    ensure_tables(eng)
    with eng.connect() as conn:
        last = conn.execute(select(nh_network.c.snapshot).limit(1)).scalar()
    age = _age_days(last)
    if not force and age is not None and age < REFRESH_DAYS:
        return {"status": "fresh", "snapshot": last}
    cl = PoliteClient(SOURCE, run_id, store=False, engine=eng, timeout=600, max_retries=0)
    try:
        try:
            f = cl.get(layer_url())
        except (FetchError, Blocked, RobotsDisallowed) as exc:
            log(f"[nh-network] {exc}")
            return {"status": "unreachable", "error": str(exc)[:300]}
        cl.store_content(f.url, f.content, content_type=f.content_type, ext="json", compress=True)
    finally:
        cl.close()
    snap = datetime.now(timezone.utc).date().isoformat()
    rows = rows_from_layer(json.loads(f.content), snap)
    if len(rows) < 1000:  # a broken or truncated answer never replaces the stored network
        return {"status": "partial", "segments": len(rows)}
    with eng.begin() as conn:
        conn.execute(nh_network.delete())
        for i in range(0, len(rows), 500):
            conn.execute(nh_network.insert(), rows[i:i + 500])
    st = {"status": "works", "segments": len(rows), "nh_numbers": len({r["nh"] for r in rows if r["nh"]}),
          "bytes": len(f.content)}
    log(f"[nh-network] {st}")
    return st


# ---------------------------------------------------------------------------
# routing along one NH
# ---------------------------------------------------------------------------

@dataclass
class Seg:
    id: int
    nh: str
    state: str | None
    line: list
    km: float
    a: int = -1  # node at line[0]
    b: int = -1  # node at line[-1]


@dataclass
class Graph:
    segs: list[Seg]
    adj: dict[int, list[tuple[int, int]]] = field(default_factory=dict)  # node -> [(seg index, other node)]


def _line_km(line: list) -> float:
    return sum(_km(line[k], line[k + 1]) for k in range(len(line) - 1))


def build_graph(segs: list[Seg]) -> Graph:
    """Nodes are line ends; ends closer than NODE_KM are one node (the map is drawn in pieces)."""
    ends = []
    for s in segs:
        ends += [s.line[0], s.line[-1]]
    parent = list(range(len(ends)))

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x
    cells = defaultdict(list)
    for k, p in enumerate(ends):
        cells[(round(p[0] / 0.01), round(p[1] / 0.01))].append(k)
    for (cx, cy), ks in cells.items():
        near = [k2 for dx in (-1, 0, 1) for dy in (-1, 0, 1) for k2 in cells.get((cx + dx, cy + dy), [])]
        for k in ks:
            for k2 in near:
                if k2 > k and _km(ends[k], ends[k2]) <= NODE_KM:
                    parent[find(k)] = find(k2)
    g = Graph(segs)
    adj: dict[int, list] = defaultdict(list)
    for i, s in enumerate(segs):
        s.a, s.b = find(2 * i), find(2 * i + 1)
        adj[s.a].append((i, s.b))
        adj[s.b].append((i, s.a))
    g.adj = adj
    return g


def project(pt, line: list) -> tuple[float, float, int, list]:
    """(distance km, position km along the line, vertex index before the foot, foot point) of pt on the line."""
    lat0 = math.radians(pt[1])
    kx, ky = 111.320 * math.cos(lat0), 110.574
    best = None
    along = 0.0
    for k in range(len(line) - 1):
        a, b = line[k], line[k + 1]
        ax, ay = (a[0] - pt[0]) * kx, (a[1] - pt[1]) * ky
        bx, by = (b[0] - pt[0]) * kx, (b[1] - pt[1]) * ky
        dx, dy = bx - ax, by - ay
        L2 = dx * dx + dy * dy
        t = 0.0 if L2 == 0 else max(0.0, min(1.0, -(ax * dx + ay * dy) / L2))
        fx, fy = ax + t * dx, ay + t * dy
        d = math.hypot(fx, fy)
        seg_km = math.sqrt(L2)
        if best is None or d < best[0]:
            foot = [round(a[0] + t * (b[0] - a[0]), 6), round(a[1] + t * (b[1] - a[1]), 6)]
            best = (d, along + t * seg_km, k, foot)
        along += seg_km
    return best


def cut(line: list, k1: int, f1: list, k2: int, f2: list) -> list:
    """The part of the line between two feet (vertex index before each foot), in the direction foot 1 -> foot 2."""
    if (k1, _km(line[k1], f1)) <= (k2, _km(line[k2], f2)):
        return [f1] + line[k1 + 1:k2 + 1] + [f2]
    return [f1] + line[k2 + 1:k1 + 1][::-1] + [f2]


def route(graph: Graph, pa, pb, *, snap_km: float = SNAP_KM) -> dict | None:
    """The NH's line from the point nearest to pa to the point nearest to pb (shortest way over the network).
    None when either point is farther than snap_km from the NH or the two are not connected."""
    if not graph.segs:
        return None
    pj_a = min(((project(pa, s.line), i) for i, s in enumerate(graph.segs)), key=lambda x: x[0][0])
    pj_b = min(((project(pb, s.line), i) for i, s in enumerate(graph.segs)), key=lambda x: x[0][0])
    (da, sa_pos, ka, fa), ia = pj_a
    (db_, sb_pos, kb, fb), ib = pj_b
    if da > snap_km or db_ > snap_km:
        return None
    sa, sb = graph.segs[ia], graph.segs[ib]
    if ia == ib:
        line = cut(sa.line, ka, fa, kb, fb)
        return {"coordinates": line, "km": _line_km(line), "snap_km": (round(da, 2), round(db_, 2)), "segments": [sa.id]}
    # Dijkstra from the two ends of segment A (cost: the way from the foot to that end) to the ends of segment B
    start = {sa.a: sa_pos, sa.b: sa.km - sa_pos}
    dist = dict(start)
    prev: dict[int, tuple[int, int] | None] = {n: None for n in start}
    heap = [(d, n) for n, d in start.items()]
    heapq.heapify(heap)
    while heap:
        d, n = heapq.heappop(heap)
        if d > dist.get(n, math.inf):
            continue
        for si, m in graph.adj.get(n, []):
            if si in (ia,):
                continue
            nd = d + graph.segs[si].km
            if nd < dist.get(m, math.inf):
                dist[m] = nd
                prev[m] = (n, si)
                heapq.heappush(heap, (nd, m))
    ends = [(dist.get(sb.a, math.inf) + sb_pos, sb.a), (dist.get(sb.b, math.inf) + sb.km - sb_pos, sb.b)]
    total, entry = min(ends)
    if math.isinf(total):
        return None
    chain = []
    n = entry
    while prev.get(n) is not None:
        p, si = prev[n]
        chain.append((si, p, n))
        n = p
    chain.reverse()
    exit_node = n  # the end of segment A the way leaves from
    coords = list(cut(sa.line, ka, fa, 0, sa.line[0]) if exit_node == sa.a else
                  cut(sa.line, ka, fa, len(sa.line) - 2, sa.line[-1]))
    used = [sa.id]
    for si, frm, to in chain:
        s = graph.segs[si]
        if si == ib:
            break
        pts = s.line if frm == s.a else s.line[::-1]
        coords += pts[1:]
        if s.id not in used:
            used.append(s.id)
    tail = cut(sb.line, 0, sb.line[0], kb, fb) if entry == sb.a else \
        cut(sb.line, len(sb.line) - 2, sb.line[-1], kb, fb)
    coords += tail[1:]
    if sb.id not in used:
        used.append(sb.id)
    return {"coordinates": coords, "km": _line_km(coords), "snap_km": (round(da, 2), round(db_, 2)), "segments": used}


class Network:
    """The stored network, one routing graph per NH number (built on first use)."""

    def __init__(self, rows: list[dict]):
        self.by_nh: dict[str, list[Seg]] = defaultdict(list)
        for r in rows:
            if not r.get("nh") or not r.get("geometry"):
                continue
            for line in geo.line_parts(json.loads(r["geometry"])):
                if len(line) >= 2:
                    self.by_nh[r["nh"]].append(Seg(r["id"], r["nh"], r.get("state"), line, _line_km(line)))
        self._graphs: dict[str, Graph] = {}
        self.snapshot = next((r.get("snapshot") for r in rows if r.get("snapshot")), None)

    def graph(self, nh: str) -> Graph | None:
        if nh not in self.by_nh:
            return None
        if nh not in self._graphs:
            self._graphs[nh] = build_graph(self.by_nh[nh])
        return self._graphs[nh]

    def route(self, nh: str, pa, pb) -> dict | None:
        g = self.graph(nh)
        return route(g, pa, pb) if g else None


def load(conn) -> Network:
    """The stored network (empty when the layer was never read)."""
    if not inspect(conn).has_table("nh_network"):
        return Network([])
    return Network([dict(r) for r in conn.execute(select(nh_network)).mappings()])
