"""A rail project's line along the railway as OpenStreetMap maps it, for its picture (route_pictures.py).

The rail registry knows a project by its name ("Ajmer – Chanderiya doubling") and, where its stations were found,
a straight line between them (rail_geo.approximate_line). Doubling, third and fourth lines and gauge conversion run
along a railway that is already there, and a new line under construction is often mapped as one: so the project's
end stations are looked up among OpenStreetMap's railway stations (picture_context.py, the national context) and
the line is routed between them over OpenStreetMap's railway network.

A route is kept only when it is believable:
  - both end stations are found by name (their spellings and old names, else the same consonants: "Swaroop Ganj" is
    "Swarupganj"; the registry's own station points, when it has them, pick the right one of several of the same
    name) and lie within 600 m of a railway;
  - the route is at most 1.45 times the straight distance plus 10 km (up to 1.8 times where the published length
    agrees within 0.75-1.3 times: a line through hills winds), and with a published length at most 1.5 times it
    (plus 5 km): a longer one went round by another line. The published length chooses between candidate
    stations but does not reject a shorter route (a figure may count track-km or more than the named stretch);
  - a new line or a bypass must run mostly (60 %) on railway OpenStreetMap maps as under construction or proposed,
    unless its published length agrees (0.8-1.2 times) and the route runs fairly straight (1.25 times the straight
    distance plus 5 km): a new line already open is mapped as railway. A high-speed line or a freight corridor runs
    beside the old railway, so it needs the 60 % in any case.
Otherwise there is no route, and the picture draws the registry's straight line, dashed, as our estimate.

Map data © OpenStreetMap contributors (ODbL).
"""
from __future__ import annotations

import heapq
import math
import re
from dataclasses import dataclass

from . import picture_context as PC
from .sources import rail_common as rc
from .sources.rail_geo import haversine_km, norm_station

SNAP_KM = 0.6
STATION_ON_LINE_KM = 0.3
NEW_KINDS = {"new_line", "bypass", "high_speed", "semi_high_speed", "freight_corridor"}
# lines that run beside the old railway, not on it: never drawn along it, whatever the lengths say
STRICT = {"high_speed", "semi_high_speed", "freight_corridor"}


@dataclass
class Route:
    coords: list            # [[lon, lat]...], or a list of such lines (a name with several stretches)
    km: float
    stations: list          # [{name, lon, lat, km, ref, end}] in order along the line
    ends: tuple             # (name, name) as found
    share_new: float        # share of the length on railway under construction or proposed


class Network:
    """OpenStreetMap's railway network (picture_context rail edges) as a graph."""

    def __init__(self, ctx: PC.Context):
        self.ctx = ctx
        self.idx: dict[int, int] = {}
        self.adj: list[list[tuple[int, int]]] = []
        self.pos: list[tuple[float, float]] = []
        for k, (u, v, _kind, _m, pts) in enumerate(ctx.rail_edges):
            a, b = self._node(u, pts[0], pts[1]), self._node(v, pts[-2], pts[-1])
            self.adj[a].append((b, k))
            self.adj[b].append((a, k))
        self.by_name: dict[str, list[int]] = {}
        self.by_skel: dict[str, list[int]] = {}
        for i, st in enumerate(ctx.stations):
            for nm in [st[0], *(st[1].split("|") if st[1] else [])]:
                k = norm_station(nm)
                if len(k) >= 3:
                    self.by_name.setdefault(k, []).append(i)
                    sk = skeleton(k)
                    if len(sk) >= 4:
                        self.by_skel.setdefault(sk, []).append(i)

    def _node(self, osm_id: int, x: int, y: int) -> int:
        i = self.idx.get(osm_id)
        if i is None:
            i = self.idx[osm_id] = len(self.adj)
            self.adj.append([])
            self.pos.append((x / PC.E5, y / PC.E5))
        return i

    # ------------------------------------------------------------------ snapping
    def snap(self, lon: float, lat: float) -> tuple[int, float, float, list] | None:
        """(edge, metres from the edge's u end, metres off the line, the point on the line) of the nearest edge."""
        box = (lon - 0.02, lat - 0.02, lon + 0.02, lat + 0.02)
        best = None
        kx = 111_320 * math.cos(math.radians(lat))
        ky = 110_574.0
        for k in self.ctx._ids("rail", box):
            pts = PC.unflat(self.ctx.rail_edges[k][4])
            along = 0.0
            for (x1, y1), (x2, y2) in zip(pts, pts[1:]):
                ax, ay = (x1 - lon) * kx, (y1 - lat) * ky
                bx, by = (x2 - lon) * kx, (y2 - lat) * ky
                dx, dy = bx - ax, by - ay
                L2 = dx * dx + dy * dy
                t = 0.0 if L2 == 0 else max(0.0, min(1.0, -(ax * dx + ay * dy) / L2))
                px, py = ax + t * dx, ay + t * dy
                d = math.hypot(px, py)
                seg = math.sqrt(L2)
                if best is None or d < best[2]:
                    best = (k, along + t * seg, d, [lon + px / kx, lat + py / ky])
                along += seg
        if best is None or best[2] > SNAP_KM * 1000:
            return None
        # the edge's own measured length may differ a little from the simplified line's: scale to it
        k, at, d, p = best
        drawn = PC.metres(PC.unflat(self.ctx.rail_edges[k][4]))
        return k, at * (self.ctx.rail_edges[k][3] / drawn if drawn else 1.0), d, p

    # ------------------------------------------------------------------ routing
    def route(self, a: tuple, b: tuple, prefer_new: bool, max_km: float) -> tuple[list, float, float] | None:
        """The cheapest way between two snapped points: (coords, km, share on new railway)."""
        ka, ma, _da, pa = a
        kb, mb, _db, pb = b
        ea, eb = self.ctx.rail_edges[ka], self.ctx.rail_edges[kb]
        factor = {0: 1.0, 1: 0.85, 2: 0.95, 3: 1.3} if prefer_new else {0: 1.0, 1: 2.0, 2: 4.0, 3: 1.3}
        if ka == kb:   # both on one edge
            pts = PC.unflat(ea[4])
            return self._cut(pts, ma, mb, ea[3]), abs(mb - ma) / 1000, 1.0 if ea[2] in (1, 2) else 0.0
        ua, va = self.idx[ea[0]], self.idx[ea[1]]
        ub, vb = self.idx[eb[0]], self.idx[eb[1]]
        start = {ua: ma * factor[ea[2]], va: (ea[3] - ma) * factor[ea[2]]}
        goal = {ub: mb * factor[eb[2]], vb: (eb[3] - mb) * factor[eb[2]]}
        tx, ty = pb
        kx = 111_320 * math.cos(math.radians(ty))

        def h(n):
            x, y = self.pos[n]
            return math.hypot((x - tx) * kx, (y - ty) * 110_574.0) * 0.98

        dist = dict(start)
        prev: dict[int, tuple[int, int]] = {}
        heap = [(c + h(n), c, n) for n, c in start.items()]
        heapq.heapify(heap)
        best, best_end = math.inf, None
        limit = max_km * 1000 * 1.2
        while heap:
            f, c, n = heapq.heappop(heap)
            if c > dist.get(n, math.inf) or f >= best:
                if f >= best:
                    break
                continue
            if n in goal and c + goal[n] < best:
                best, best_end = c + goal[n], n
            if c > limit:
                break
            for m, k in self.adj[n]:
                e = self.ctx.rail_edges[k]
                nc = c + e[3] * factor[e[2]]
                if nc < dist.get(m, math.inf):
                    dist[m] = nc
                    prev[m] = (n, k)
                    heapq.heappush(heap, (nc + h(m), nc, m))
        if best_end is None:
            return None
        # walk back: edges from the goal's node to the start's
        chain, n = [], best_end
        while n in prev:
            p, k = prev[n]
            chain.append((p, n, k))
            n = p
        chain.reverse()
        first = n
        coords: list = []
        total = new = 0.0
        # the start edge's piece: from the snapped point to the node the route leaves by
        pts_a = PC.unflat(ea[4])
        piece = self._cut(pts_a, ma, 0.0 if first == ua else ea[3], ea[3])
        coords += piece
        part = ma if first == ua else ea[3] - ma
        total += part
        new += part if ea[2] in (1, 2) else 0.0
        for p, q, k in chain:
            e = self.ctx.rail_edges[k]
            pts = PC.unflat(e[4])
            if self.idx[e[0]] != p:
                pts = pts[::-1]
            coords += pts[1:] if coords else pts
            total += e[3]
            new += e[3] if e[2] in (1, 2) else 0.0
        pts_b = PC.unflat(eb[4])
        piece = self._cut(pts_b, 0.0 if best_end == ub else eb[3], mb, eb[3])
        coords += piece[1:] if coords else piece
        part = mb if best_end == ub else eb[3] - mb
        total += part
        new += part if eb[2] in (1, 2) else 0.0
        return [[round(x, 5), round(y, 5)] for x, y in coords], total / 1000, (new / total if total else 0.0)

    @staticmethod
    def _cut(pts: list, m0: float, m1: float, length: float) -> list:
        """The piece of a line between two distances along it (metres, by the edge's measured length)."""
        drawn = PC.metres(pts)
        scale = drawn / length if length else 1.0
        a, b = m0 * scale, m1 * scale
        rev = a > b
        lo, hi = (b, a) if rev else (a, b)
        out, along = [], 0.0
        for (x1, y1), (x2, y2) in zip(pts, pts[1:]):
            seg = PC.metres([(x1, y1), (x2, y2)])
            s0, s1 = along, along + seg
            if s1 >= lo and s0 <= hi:
                t0 = 0.0 if seg == 0 else max(0.0, (lo - s0) / seg)
                t1 = 1.0 if seg == 0 else min(1.0, (hi - s0) / seg)
                p0 = (x1 + (x2 - x1) * t0, y1 + (y2 - y1) * t0)
                p1 = (x1 + (x2 - x1) * t1, y1 + (y2 - y1) * t1)
                if not out:
                    out.append(p0)
                out.append(p1)
            along = s1
        if len(out) < 2:
            out = [pts[0], pts[-1]] if not out else out + out
        return out[::-1] if rev else out

    # ------------------------------------------------------------------ stations
    # route_traces.py sets this: stations for a name the stations' own spellings do not give (a spelling of it near
    # the project's states, the station of the town of that name); None keeps the pictures' own matching
    fallback = None

    def candidates(self, token: str, near: tuple | None = None) -> list[int]:
        """Stations named like the token: the ones nearest the registry's own point first (within 25 km)."""
        found = []
        for name in (token, *ALIASES.get(rc.PLACE_SAME.get(token, token), ())):   # Ahilyanagar is Ahmednagar
            found += self.by_name.get(norm_station(name), [])
        found = list(dict.fromkeys(found))
        k = norm_station(token)
        if not found and len(skeleton(k)) >= 4:
            found = list(dict.fromkeys(self.by_skel.get(skeleton(k), [])))
        if not found and self.fallback is not None:
            found = list(dict.fromkeys(self.fallback(self, token, near)))
        if near:
            found = [i for i in found if haversine_km(near, self.station_lonlat(i)) <= 25]
            found.sort(key=lambda i: haversine_km(near, self.station_lonlat(i)))
        else:
            found.sort(key=lambda i: (self.ctx.stations[i][5] != "station", i))
        return found[:4]

    def station_lonlat(self, i: int) -> tuple[float, float]:
        st = self.ctx.stations[i]
        return st[3] / PC.E5, st[4] / PC.E5

    def along(self, coords: list, ends: tuple[int, int]) -> list[dict]:
        """OpenStreetMap stations on the line (within 300 m), in order along it; the two ends marked."""
        xs, ys = [c[0] for c in coords], [c[1] for c in coords]
        box = (min(xs) - 0.01, min(ys) - 0.01, max(xs) + 0.01, max(ys) + 0.01)
        lat0 = sum(ys) / len(ys)
        kx, ky = 111_320 * math.cos(math.radians(lat0)), 110_574.0
        xy = [((x - box[0]) * kx, (y - box[1]) * ky) for x, y in coords]
        cum = [0.0]
        for a, b in zip(xy, xy[1:]):
            cum.append(cum[-1] + math.dist(a, b))
        grid: dict = {}
        for i, (a, b) in enumerate(zip(xy, xy[1:])):
            for g in {(int(a[0] // 500), int(a[1] // 500)), (int(b[0] // 500), int(b[1] // 500))}:
                grid.setdefault(g, []).append(i)
        out, seen = [], set()
        end_ids = {self.ctx.stations[i][6] for i in ends}
        for st in self.ctx.stations_in(box):
            p = ((st[3] / PC.E5 - box[0]) * kx, (st[4] / PC.E5 - box[1]) * ky)
            gx, gy = int(p[0] // 500), int(p[1] // 500)
            best = None
            for dx in (-1, 0, 1):
                for dy in (-1, 0, 1):
                    for i in grid.get((gx + dx, gy + dy), ()):
                        a, b = xy[i], xy[i + 1]
                        vx, vy = b[0] - a[0], b[1] - a[1]
                        L2 = vx * vx + vy * vy
                        t = 0.0 if L2 == 0 else max(0.0, min(1.0, ((p[0] - a[0]) * vx + (p[1] - a[1]) * vy) / L2))
                        d = math.hypot(a[0] + t * vx - p[0], a[1] + t * vy - p[1])
                        if best is None or d < best[0]:
                            best = (d, cum[i] + t * math.sqrt(L2))
            is_end = st[6] in end_ids
            if best is None or (best[0] > STATION_ON_LINE_KM * 1000 and not is_end):
                continue
            key = norm_station(st[0])
            if key in seen and not is_end:
                continue
            seen.add(key)
            out.append({"name": st[0], "lon": round(st[3] / PC.E5, 5), "lat": round(st[4] / PC.E5, 5),
                        "km": round(best[1] / 1000, 2), "ref": st[2] or None, "end": is_end})
        out.sort(key=lambda s: s["km"])
        return out


def skeleton(key: str) -> str:
    """A station key's consonants, doubled letters once ('swaroopganj' and 'swarupganj' -> 'swrpgnj'): a looser
    match, tried only when the spelling itself finds nothing."""
    s = key[:1] + re.sub(r"[aeiouy]", "", key[1:])
    s = s.replace("w", "v").replace("z", "j").replace("ph", "f")
    s = re.sub(r"([bcdgjkpt])h", r"\1", s)
    return re.sub(r"(.)\1+", r"\1", s)


ALIASES: dict[str, set[str]] = {}
for _a, _b in rc.PLACE_SAME.items():
    ALIASES.setdefault(_b, {_b}).add(_a)
_ORDINALS = re.compile(r"\b\d(?:st|nd|rd|th)\s*(?:&|and)\s*\d(?:st|nd|rd|th)\b", re.I)
_VIA = re.compile(r"\(\s*via\s+([^)]*)\)|\bvia\s+([A-Za-z .]+?)(?=\s+(?:new|doubling|3rd|third|4th|gauge|line)\b|$)", re.I)


def sections(card: dict) -> list[list[str]]:
    """The stretches a project's name gives, each its places in order (vias between the ends):
    'Jhansi – Manikpur & Khairar – Bhimsen Doubling' -> [['jhansi', 'manikpur'], ['khairar', 'bhimsen']];
    'Ernakulam – Kayankulam 3rd Line (via Kottayam)' -> [['ernakulam', 'kottayam', 'kayankulam']]."""
    name = rc.ascii_fold(rc.unfuse(card.get("name") or ""))
    name = _ORDINALS.sub(" ", re.sub(r"(?i)\bguage\b", "gauge", name))
    vias = [rc.place_tokens(a or b) for a, b in _VIA.findall(name)]
    name = _VIA.sub(" ", name)
    # a bracket that names the stretch ("Eastern DFC (Ludhiana–Sonnagar)") is the stretch; any other is dropped
    inner = [m for m in re.findall(r"\(([^)]*)\)", name) if len(rc.place_tokens(m)) >= 2 and re.search(r"[–—-]", m)]
    if inner:
        name = inner[0]
    name = re.sub(r"\([^)]*\)", " ", name)
    out = []
    for chunk in re.split(r"\s*,\s*|\s+(?:&|and)\s+|&", name):
        toks = [c for c in (clean(t) for t in rc.place_tokens(chunk)) if c and c not in rc._NOT_A_PLACE]
        if len(toks) >= 2:
            out.append(toks)
    if not out:
        toks = [c for c in (clean(t) for t in rc.place_tokens(name)) if c and c not in rc._NOT_A_PLACE]
        out = [toks] if len(toks) >= 2 else []
    if len(out) == 1 and vias and vias[0]:
        out[0] = [out[0][0], *[v for v in vias[0] if v not in out[0]], *out[0][1:]]
    return out


_TAIL = re.compile(r"\s+(?:with|along|incl(?:uding)?|by ?passing|bypassing|at|on|near|for|to)\s.*$")
_JUNK = re.compile(r"\b(?:from|new|cum|flyover|fly over|bridge|corridor|orbital|alignment|overhead|grade|separator|"
                   r"link|elevated|suburban|connectivity|works?|haryana|punjab|rajasthan|gujarat|bihar|odisha|assam|"
                   r"kerala|karnataka|maharashtra|tripura)\b")


def clean(token: str) -> str:
    """A place token without the description that follows it ('nergundi along flyover at nergundi' -> 'nergundi',
    'from tori' -> 'tori', 'sonipat haryana orbital corridor' -> 'sonipat')."""
    t = _TAIL.sub("", " " + token).strip()
    t = " ".join(_JUNK.sub(" ", t).split())
    return t if len(t) >= 3 else ""


def tokens(card: dict) -> list[str]:
    """The places of a project's name, in order (its stretches one after another)."""
    return [t for sec in sections(card) for t in sec]


def _leg(net: Network, a: list[int], b: list[int], prefer_new: bool):
    """The best route between any of the candidate stations a and b: (score, coords, km, km new, (i, j), straight)."""
    best = None
    for i in a[:3]:
        for j in b[:3]:
            if i == j:
                continue
            pa, pb = net.station_lonlat(i), net.station_lonlat(j)
            straight = haversine_km(pa, pb)
            if straight < 1:
                continue
            sa, sb = net.snap(*pa), net.snap(*pb)
            if not sa or not sb:
                continue
            r = net.route(sa, sb, prefer_new, straight * 1.6 + 12)
            if not r:
                continue
            coords, rkm, share = r
            if rkm > 1.8 * straight + 10:       # route_card holds a winding leg to the published length
                continue
            if best is None or rkm / straight < best[0]:
                best = (rkm / straight, coords, rkm, rkm * share, (i, j), straight)
    return best


def trim(line: list, a, b, km: float = 1.5, tail_km: float = 3.0) -> list:
    """The route from where it last leaves station a to where it first reaches station b (within `km`), when the rest
    is a detour of more than `tail_km`: a station on a yard loop, or a junction OpenStreetMap does not join, can make
    the route run past a station and come back on another track."""
    def near(p, q):
        return haversine_km(p, q) <= km

    def length(pts):
        return sum(haversine_km(p, q) for p, q in zip(pts, pts[1:]))
    if haversine_km(a, b) <= 2 * km + tail_km:      # a short stretch: nothing to tell apart
        return line
    half = len(line) // 2
    i = max((k for k, p in enumerate(line[: half + 1]) if near(p, a)), default=0)
    if length(line[: i + 1]) <= tail_km:
        i = 0
    j = min((k for k, p in enumerate(line) if k > i and near(p, b)), default=len(line) - 1)
    if length(line[j:]) <= tail_km:
        j = len(line) - 1
    out = line[i:j + 1]
    return out if len(out) >= 2 else line


def route_card(net: Network, card: dict, why: list | None = None, *, built: bool = False) -> Route | None:
    """The project's line along OpenStreetMap's railway, or None (see the module's rules). A name with several
    stretches is routed stretch by stretch, every stretch must be found; a stretch through vias leg by leg. `why`
    gets the reason there is no route; `built` (a new line its record says is commissioned: OpenStreetMap maps it as
    railway, not as one being built) lets a new line run on the railway as long as it is about as long as published
    (0.8-1.2 times) and no more than 1.6 times the straight distance plus 10 km."""
    def no(reason: str) -> None:
        if why is not None:
            why.append(reason)
    secs = sections(card)
    if not secs:
        no("the name gives no two places")
        return None
    facts = card.get("facts") or {}
    km = facts.get("length_km")
    kind = facts.get("kind") or ""
    new = kind in NEW_KINDS
    hint = (card.get("geometry") or {}).get("coordinates") or []
    parts, total, total_new, straight, ends, stations = [], 0.0, 0.0, 0.0, [], []
    winding = False
    for n, sec in enumerate(secs):
        near_a = tuple(hint[0]) if len(hint) >= 2 and n == 0 else None
        near_b = tuple(hint[-1]) if len(hint) >= 2 and n == len(secs) - 1 else None
        cands = [net.candidates(t, near_a if k == 0 else near_b if k == len(sec) - 1 else None)
                 for k, t in enumerate(sec)]
        if not cands[0] or not cands[-1]:
            no("no station found for " + " / ".join(t for t, c in ((sec[0], cands[0]), (sec[-1], cands[-1])) if not c))
            return None
        stops = [c for k, c in enumerate(cands) if c or k in (0, len(sec) - 1)]   # a via not found is left out
        line: list = []
        first = last = None
        for k in range(len(stops) - 1):
            a = [first_pick] if k and (first_pick := last) is not None else stops[k]
            leg = _leg(net, a, stops[k + 1], new)
            if leg is None:
                no(f"no railway joins {sec[k] if k < len(sec) else '?'} and {sec[k + 1] if k + 1 < len(sec) else '?'} "
                   "without going round")
                return None
            _sc, coords, rkm, rnew, (i, j), st = leg
            line += coords[1:] if line else coords
            winding = winding or rkm > 1.45 * st + 10
            total += rkm
            total_new += rnew
            straight += st
            first = i if first is None else first
            last = j
        cut = trim(line, net.station_lonlat(first), net.station_lonlat(last))
        if len(cut) != len(line):
            total -= sum(haversine_km(p, q) for p, q in zip(line, line[1:])) - \
                sum(haversine_km(p, q) for p, q in zip(cut, cut[1:]))
            line = cut
        parts.append(line)
        ends.append((first, last))
        got = net.along(line, (first, last))
        for k, i in ((0, first), (1, last)):     # an end station a little off the drawn line is still its end
            st = net.ctx.stations[i]
            if not any(g["name"] == st[0] for g in got):
                lon, lat = net.station_lonlat(i)
                got.insert(0 if k == 0 else len(got), {"name": st[0], "lon": round(lon, 5), "lat": round(lat, 5),
                                                       "km": 0.0 if k == 0 else got[-1]["km"] if got else 0.0,
                                                       "ref": st[2] or None, "end": True})
        stations += got
    if km and total > 1.5 * km + 5:
        no(f"{total:.0f} km along the railway against {km:g} km published: it goes round by another line")
        return None
    if winding and not (km and 0.75 * km <= total <= 1.3 * km):   # a hill line winds: only as long as published
        no(f"the railway winds ({total:.0f} km for {straight:.0f} km straight) and no published length agrees")
        return None
    share = total_new / total if total else 0.0
    straight_enough = total <= (1.6 * straight + 10 if built else 1.25 * straight + 5)
    if new and share < 0.6 and (kind in STRICT or not (km and 0.8 * km <= total <= 1.2 * km and straight_enough)):
        no(f"a new line: only {share:.0%} of the route is railway OpenStreetMap maps as being built or planned, "
           "and the rest would follow another line")
        return None
    seen: dict[str, dict] = {}
    sts = []
    for st in stations:
        if st["name"] in seen:      # a junction one stretch passes and the next starts from: an end
            seen[st["name"]]["end"] = seen[st["name"]]["end"] or st["end"]
            continue
        seen[st["name"]] = st
        sts.append(st)
    names = [net.ctx.stations[i][0] for pair in ends for i in pair]
    return Route(coords=parts[0] if len(parts) == 1 else parts, km=round(total, 1), stations=sts,
                 ends=tuple(dict.fromkeys(names)), share_new=round(share, 2))
