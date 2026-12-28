"""Traced lines for every project (owner, 20 December 2026: "Yes trace all the lines"): a project's route drawn
where it runs, the way the metro lines are traced station by station, never a straight line between two ends.

A line comes from, in this order (the owner's rules):
  1. project geometry we already hold: the agency's alignment (NHAI's Data Lake) as it is; a state expressway's
     packages cut from the expressway's own mapped line at their published chainage (Expressways);
  2. the OpenStreetMap road that carries the record's NH / SH number, between the two places its name gives
     (Highways; where OpenStreetMap does not tag the road with its number, NHAI's own NH network map, nh_network.py);
  3. OpenStreetMap's railway between the stations a rail project's name gives (Rail, rail_route.py);
  4. a line through waypoints an official document names (a DPR, an ESIA, a gazette's villages, a press release),
     marked approximate: not automated here; the metro lines mapped station by station (corridor_mapped.py) are this;
  5. else no line: a rail card keeps its end stations only (overlay_rail), a highway card none.
Never a straight line between two ends; never Google Maps, Nominatim or another site's map (the national OpenStreetMap
extract on this machine, picture_context.py, NHAI's NH network map and GeoNames are the only map data); never an
agency's drawing; never a land, plot or khasra layer; never a figure from The Metro Rail Guy.

Every new line is checked before it is kept, and a line that fails is not drawn (the reason is stored and reported):
  length   within LENGTH_TOLERANCE (20 %) of the official length, where there is one; without one the line may be at
           most SINUOUS_NO_LENGTH times the straight distance between its ends;
  ends     each end within END_KM of the place the record names for it (a station: STATION_END_KM);
  jumps    no gap between the pieces of a line of more than JUMP_KM, and no single step longer than STEP_KM;
  zigzag   the line never runs back over itself (RETRACE_M within RETRACE_GAP_M along it), and is at most
           SINUOUS_MAX times the straight distance even where the length agrees.

`tracker traces run` writes the table route_traces (one row per project: the line or the reason there is none);
the exports draw a kept line where the project has none of its own: highway cards as `route_approx` with
`traced: true` (drawn solid, with the basis in words), rail cards' `geometry` (geometry_info.method "osm_route"),
state expressway packages' `geometry`. Map data © OpenStreetMap contributors (ODbL); GeoNames (CC BY 4.0).
"""
from __future__ import annotations

import json
import math
import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field

from sqlalchemy import Boolean, Column, Float, Integer, MetaData, String, Table, Text, inspect, select

from . import picture_context as PC

LENGTH_TOLERANCE = 0.20      # the owner's "~20 % off the official length"
END_KM = 6.0                 # a road's end within this of the place the record names for it
STATION_END_KM = 3.0         # a railway's end within this of its station
JUMP_KM = 1.0                # a gap between two pieces of one line
STEP_KM = 25.0               # one step of a line (a railway in the plains runs straight for ~19 km)
RETRACE_M = 30.0             # a line back within this of itself ...
RETRACE_GAP_M = 600.0        # ... after running on for this much: it went along a road and came back
SINUOUS_NO_LENGTH = 1.8      # no official length: at most this times the straight distance
SINUOUS_MAX = 3.2            # a hill road winds, but not more than this, whatever the length says
MIN_KM = 1.5                 # shorter works (a bridge, a spot, a junction) are a place, not a line
CITY_END_KM = {0: 15.0, 1: 8.0}   # a city's or a town's point is its centre: a road meets it farther out
VERSION = 1                  # stored with each trace: the rules it was traced by


# ------------------------------------------------------------------------------------------------ geometry helpers
def km_between(a, b) -> float:
    k = math.cos(math.radians((a[1] + b[1]) / 2))
    return math.hypot((a[0] - b[0]) * k, a[1] - b[1]) * 111.2


def line_km(coords) -> float:
    return sum(km_between(a, b) for a, b in zip(coords, coords[1:]))


def lines_km(lines) -> float:
    return sum(line_km(c) for c in lines)


def far_ends(lines: list[list]) -> tuple | None:
    """The two ends of a drawn line (several pieces: the pair of piece ends farthest apart)."""
    ends = [tuple(c[0]) for c in lines if c] + [tuple(c[-1]) for c in lines if c]
    if len(ends) < 2:
        return None
    return max(((a, b) for i, a in enumerate(ends) for b in ends[i + 1:]), key=lambda ab: km_between(*ab))


def _xy(coords: list) -> list[tuple[float, float]]:
    lat0 = sum(c[1] for c in coords) / len(coords)
    kx, ky = 111_320 * math.cos(math.radians(lat0)), 110_574.0
    return [(c[0] * kx, c[1] * ky) for c in coords]


def retraces(coords: list, near_m: float = RETRACE_M, gap_m: float = RETRACE_GAP_M) -> float:
    """Metres of the line that run back over an earlier part of it (within near_m of a point more than gap_m back
    along it): a route that went down a road and came back, a spike at a badly placed end."""
    if len(coords) < 3:
        return 0.0
    # resample every 50 m, then a grid
    xy = _xy(coords)
    pts, along = [xy[0]], [0.0]
    for (x1, y1), (x2, y2) in zip(xy, xy[1:]):
        d = math.hypot(x2 - x1, y2 - y1)
        n = max(1, int(d // 50))
        for k in range(1, n + 1):
            pts.append((x1 + (x2 - x1) * k / n, y1 + (y2 - y1) * k / n))
            along.append(along[-1] + d / n)
    cell = max(near_m, 50.0)
    grid: dict[tuple[int, int], list[int]] = defaultdict(list)
    back = 0.0
    for i, (x, y) in enumerate(pts):
        gx, gy = int(x // cell), int(y // cell)
        hit = False
        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                for j in grid.get((gx + dx, gy + dy), ()):
                    if along[i] - along[j] > gap_m and math.hypot(pts[j][0] - x, pts[j][1] - y) <= near_m:
                        hit = True
                        break
                if hit:
                    break
            if hit:
                break
        if hit and i:
            back += along[i] - along[i - 1]
        grid[(gx, gy)].append(i)
    return back


def despike(coords: list, near_m: float = RETRACE_M, gap_m: float = RETRACE_GAP_M) -> list:
    """The line without its out-and-back spikes: where it comes back within near_m of a point more than gap_m back
    along it, the part between goes (a station snapped to a yard track, a road end placed past the junction)."""
    if len(coords) < 4 or not retraces(coords, near_m, gap_m):
        return coords
    dense = [list(coords[0])]
    for a, b in zip(coords, coords[1:]):
        n = max(1, int(km_between(a, b) * 1000 // 50))
        dense += [[a[0] + (b[0] - a[0]) * k / n, a[1] + (b[1] - a[1]) * k / n] for k in range(1, n + 1)]
    out = [dense[0]]
    for c in dense[1:]:
        out.append(list(c))
        if len(out) < 4:
            continue
        # look back along the line for a point within near_m that lies more than gap_m before this one
        acc, j, cut = 0.0, len(out) - 2, None
        while j >= 0:
            acc += km_between(out[j], out[j + 1]) * 1000
            if acc > gap_m and km_between(out[j], c) * 1000 <= near_m:
                cut = j
            if acc > 20_000:
                break
            j -= 1
        if cut is not None:
            out = out[:cut + 1] + [list(c)]
    if len(out) == len(dense):
        return coords
    return [[round(x, 5), round(y, 5)] for x, y in PC.simplify([tuple(p) for p in out], 5.0)]


@dataclass
class Check:
    ok: bool
    reason: str = ""
    metrics: dict = field(default_factory=dict)


def check(lines: list[list], official_km: float | None, named: list[tuple[str, tuple]] | None = None, *,
          end_km: float = END_KM, sinuous_max: float = SINUOUS_MAX, pieces: bool = False) -> Check:
    """The owner's checks on a new line (module docstring): length against the official one, ends at the named
    places, no jumps, no zigzag. `named` = [(name, (lon, lat))] of the places the record names for the ends;
    `pieces`: the record names several stretches apart (gaps between them are not jumps, nor is the distance between
    the far ends the measure of a zigzag)."""
    lines = [c for c in lines if len(c) >= 2]
    if not lines:
        return Check(False, "no line")
    km = lines_km(lines)
    ends = far_ends(lines)
    straight = km_between(*ends) if ends else 0.0
    m = {"km": round(km, 2), "official_km": official_km, "straight_km": round(straight, 2),
         "sinuosity": round(km / straight, 2) if straight else None}
    if official_km:
        m["length_ratio"] = round(km / official_km, 3)
        if abs(km / official_km - 1) > LENGTH_TOLERANCE:
            return Check(False, f"length {km:.1f} km against {official_km:g} km official "
                                f"({km / official_km - 1:+.0%}, more than {LENGTH_TOLERANCE:.0%} off)", m)
    if straight and not pieces and km > 3 \
            and km / straight > (sinuous_max if official_km else min(sinuous_max, SINUOUS_NO_LENGTH)):
        return Check(False, f"zigzag: {km:.1f} km of line for {straight:.1f} km between its ends", m)
    # jumps: gaps between pieces, long single steps
    if len(lines) > 1 and not pieces:
        gaps = []
        for i, c in enumerate(lines):
            others = [p for j, o in enumerate(lines) if j != i for p in (o[0], o[-1])]
            gaps.append(min(min(km_between(c[0], p) for p in others), min(km_between(c[-1], p) for p in others)))
        m["max_gap_km"] = round(max(gaps), 2)
        if max(gaps) > JUMP_KM:
            return Check(False, f"jump: a {max(gaps):.1f} km gap between the line's pieces", m)
    step = max(km_between(a, b) for c in lines for a, b in zip(c, c[1:]))
    m["max_step_km"] = round(step, 2)
    if step > STEP_KM:
        return Check(False, f"jump: one step of {step:.1f} km", m)
    back = sum(retraces(c) for c in lines)
    m["retrace_m"] = round(back)
    if back > 150:
        return Check(False, f"zigzag: {back:.0f} m of the line runs back over itself", m)
    if named:
        pts = [p for c in lines for p in (c[0], c[-1])]
        worst = 0.0
        for nm, xy, *tol in named:
            lim = tol[0] if tol else end_km
            d = min(km_between(xy, p) for p in pts)
            worst = max(worst, d)
            if d > lim:
                m["end_km"] = round(d, 2)
                return Check(False, f"end: no end of the line within {lim:g} km of {nm} ({d:.1f} km)", m)
        m["end_km"] = round(worst, 2)
    return Check(True, "", m)


# ------------------------------------------------------------------------------------------------ places
def key(s: str | None) -> str:
    """A place name's letters, lower case ('Simen Chapori' -> 'simenchapori')."""
    import unicodedata
    s = unicodedata.normalize("NFKD", str(s or ""))
    return re.sub(r"[^a-z]", "", re.sub(r"[\u0300-\u036f]", "", s).lower())


# words a record adds to a place's name ("Kandulijan Gaon", "Ranikor Bazar", "Sitapur City", "Kharagpur Jn")
_TAIL_WORDS = ("gaon", "goan", "village", "bazar", "bazaar", "town", "city", "junction", "jn", "jct", "road", "rd",
               "chowk", "more", "mor", "tiniali", "chariali", "bridge", "crossing", "bypass", "checkpost", "gate",
               "station", "halt", "cabin", "yard", "ghat", "sahar", "bazar")
_HEAD_WORDS = ("new", "old", "near", "upper", "lower", "north", "south", "east", "west")


def name_variants(name: str) -> list[str]:
    """The keys to look a name up by, most specific first: the name, its bracketed part ('Dekargaon (Tezpur)'), the
    name without a word a record adds ('Kandulijan Gaon' -> 'Kandulijan', 'New Jalpaiguri' -> 'Jalpaiguri')."""
    raw = str(name or "").strip()
    out = []
    m = re.match(r"\s*(.+?)\s*\((.+?)\)\s*$", raw)
    bases = [m.group(1), m.group(2)] if m else [raw]
    for b in bases:
        out.append(key(b))
        words = re.sub(r"[^\w\s]", " ", b.lower()).split()
        while len(words) > 1 and words[-1] in _TAIL_WORDS:
            words = words[:-1]
            out.append(key(" ".join(words)))
        if len(words) > 1 and words[0] in _HEAD_WORDS:
            out.append(key(" ".join(words[1:])))
    res = []
    for v in out:
        if len(v) >= 3 and v not in res:
            res.append(v)
    return res


def ocr_fix(s: str) -> str:
    """A capital I read as a small l at a word's start ('lmphal' -> 'Imphal', 'lslampur' -> 'Islampur')."""
    return re.sub(r"\bl(?=[mnst][a-z])(?!td\b)", "I", str(s or ""))


def similar(a: str, b: str) -> bool:
    """Two spellings of one place name ('Karimgani' / 'Karimganj', 'Elkathurthy' / 'Elkathurthi', 'Tinsukhia' /
    'Tinsukia'): the same first letter and at least 0.8 alike (difflib), names of five letters or more."""
    from difflib import SequenceMatcher
    if a == b:
        return True
    if min(len(a), len(b)) < 5 or a[0] != b[0] or abs(len(a) - len(b)) > 3:
        return False
    if min(len(a), len(b)) < 7 and a[-1] != b[-1]:     # a short name's last letter makes another place (Bahali, Bhadli)
        return False
    return SequenceMatcher(None, a, b).ratio() >= (0.8 if min(len(a), len(b)) >= 7 else 0.86)


@dataclass
class Place:
    name: str
    lon: float
    lat: float
    rank: int            # 0 city, 1 town, 2 suburb, 3 village (OpenStreetMap); 1 a station; 4 GeoNames
    src: str             # "osm" | "osm_station" | "geonames"
    state: str | None = None

    @property
    def xy(self) -> tuple[float, float]:
        return (self.lon, self.lat)


CELL = 0.05      # degrees (~5.5 km): the grid places and roads are looked up on


def _cell(x: float, y: float) -> tuple[int, int]:
    return int(math.floor(x / CELL)), int(math.floor(y / CELL))


def line_cells(lines, pad: int = 1) -> set[tuple[int, int]]:
    """The grid cells a set of lines passes, grown by `pad` cells (a corridor ~5-10 km either side)."""
    cells = set()
    for c in lines:
        for (x1, y1), (x2, y2) in zip(c, c[1:]):
            n = max(1, int(km_between((x1, y1), (x2, y2)) / 2))
            for k in range(n + 1):
                cells.add(_cell(x1 + (x2 - x1) * k / n, y1 + (y2 - y1) * k / n))
        if len(c) == 1:
            cells.add(_cell(*c[0]))
    if pad:
        cells = {(cx + dx, cy + dy) for cx, cy in cells for dx in range(-pad, pad + 1) for dy in range(-pad, pad + 1)}
    return cells


class Gazetteer:
    """Place names to points: the national OpenStreetMap context's cities, towns, suburbs and villages and its
    railway stations (by every name they carry), and GeoNames' populated places (CC BY 4.0, data/originals). Looked up
    along a line (a highway's corridor): the places of that name, or a spelling of it, near the road. A record's
    states keep only the places inside them (the NHAI Data Lake's state outlines, when stored). Never a geocoding
    service."""

    def __init__(self, pc: PC.Context, states_index=None, *, geonames: bool = True):
        self.pc = pc
        self.states_index = states_index
        self.by_key: dict[str, list[Place]] = defaultdict(list)
        self.cells: dict[tuple[int, int], list[tuple[str, Place]]] = defaultdict(list)
        for nm, rank, x, y, _loc in pc.places:
            self._add(nm, Place(nm, x / PC.E5, y / PC.E5, rank, "osm"))
        for st in pc.stations:
            p = Place(st[0], st[3] / PC.E5, st[4] / PC.E5, 1, "osm_station")
            for nm in dict.fromkeys([st[0], *(st[1].split("|") if st[1] else [])]):
                self._add(re.sub(r"(?i)\b(?:junction|jn|jct|railway station|station|halt)\b\.?", " ", nm), p)
        if geonames:
            self._load_geonames()
        self._state_cache: dict[tuple, str | None] = {}

    def _add(self, nm: str, p: Place) -> None:
        k = key(nm)
        if len(k) < 3:
            return
        self.by_key[k].append(p)
        self.cells[_cell(p.lon, p.lat)].append((k, p))

    def _load_geonames(self) -> None:
        """Every populated place (class P) in GeoNames' India file, by its name, ASCII name and alternate spellings."""
        import io
        import zipfile
        from . import places
        from .corridors import _canon_state
        zp = places.ORIGINALS / "IN.zip"
        if not zp.exists():
            return
        admin1 = {}
        a1 = zp.parent / "admin1CodesASCII.txt"
        if a1.exists():
            for line in a1.read_text(encoding="utf-8").splitlines():
                f = line.split("\t")
                if len(f) >= 2 and f[0].startswith("IN."):
                    admin1[f[0][3:]] = f[1]
        with zipfile.ZipFile(zp) as z, z.open("IN.txt") as fh:
            for raw in io.TextIOWrapper(fh, encoding="utf-8"):
                f = raw.rstrip("\n").split("\t")
                if len(f) < 11 or f[6] != "P":
                    continue
                p = Place(f[1], float(f[5]), float(f[4]), 4, "geonames", _canon_state(admin1.get(f[10])))
                names = [f[1], f[2], *[a for a in f[3].split(",") if a and len(a) < 40 and a.isascii()]]
                for nm in dict.fromkeys(names):
                    self._add(nm, p)

    def state_of(self, p: Place) -> str | None:
        if self.states_index is None:
            return p.state
        k = (round(p.lon, 3), round(p.lat, 3))
        if k not in self._state_cache:
            self._state_cache[k] = self.states_index.lookup([p.lon, p.lat])
        return self._state_cache[k] or p.state

    def _in_states(self, p: Place, states: list[str]) -> bool:
        return not states or self.state_of(p) in states

    @staticmethod
    def _one_each(cands: list[Place]) -> list[Place]:
        """places of one name closer than 2 km are one place (a village's node, its station, GeoNames' point)"""
        out: list[Place] = []
        for p in sorted(cands, key=lambda p: (p.rank if p.src != "geonames" else 3.5, p.src != "osm")):
            if all(km_between(p.xy, q.xy) > 2.0 for q in out):
                out.append(p)
        return out

    def find(self, name: str, states: list[str] | None = None) -> list[Place]:
        """Places of the name inside the states, most specific variant first."""
        states = [s for s in states or [] if s]
        for v in name_variants(name):
            cands = [p for p in self.by_key.get(v, []) if self._in_states(p, states)]
            if cands:
                return self._one_each(cands)
        return []

    def along(self, name: str, cells: set[tuple[int, int]], states: list[str] | None = None,
              wide: set[tuple[int, int]] | None = None) -> list[Place]:
        """Places of the name in the given cells (a road's corridor), inside the states: the name or a variant of it,
        else a spelling of it (similar()); a city or a town (OpenStreetMap's rank 0-1) also in the `wide` cells (its
        point is its centre, the road may pass at its edge)."""
        states = [s for s in states or [] if s]
        here = [(k, p) for c in cells for k, p in self.cells.get(c, ())]
        if wide:
            here += [(k, p) for c in wide - cells for k, p in self.cells.get(c, ()) if p.src == "osm" and p.rank <= 1]
        for v in name_variants(name):
            got = [p for k, p in here if k == v and self._in_states(p, states)]
            if got:
                return self._one_each(got)
        for v in name_variants(name)[:2]:
            got = [p for k, p in here if similar(v, k) and self._in_states(p, states)]
            if got:
                return self._one_each(got)
        return []


# ------------------------------------------------------------------------------------------------ roads (rule 2)
class RefRoads:
    """The national context's roads by highway number, for a quick 'is this place near NH x' before routing."""

    CELL = 0.05

    def __init__(self, pc: PC.Context):
        from .news_trace import ref_keys
        self.pc = pc
        self.by_ref: dict[str, list[int]] = defaultdict(list)
        for i, (_cl, ref, _nm, _pts) in enumerate(pc.roads):
            if ref:
                for k in ref_keys(ref):
                    self.by_ref[k].append(i)
        self._grid: dict[str, dict] = {}

    def _cells(self, ref: str) -> dict:
        g = self._grid.get(ref)
        if g is None:
            g = defaultdict(list)
            for i in self.by_ref.get(ref, []):
                pts = self.pc.roads[i][3]
                for j in range(0, len(pts) - 1, 2):
                    x, y = pts[j] / PC.E5, pts[j + 1] / PC.E5
                    g[(int(x // self.CELL), int(y // self.CELL))].append((x, y))
            self._grid[ref] = g
        return g


def road_between(pc: PC.Context, a, b, refs: set[str], *, snap_km=END_KM, min_on_ref: float = 0.6):
    """Along the road carrying one of `refs` from point a to point b (news_trace.RoadNet, a metre off the highway
    costing more): (coords, km, share on the highway) or a reason (str)."""
    from .news_trace import RoadNet, _simplify
    span = km_between(a, b)
    pad = max(8.0, 0.35 * span) / 111.0
    box = (min(a[0], b[0]) - pad * 1.2, min(a[1], b[1]) - pad, max(a[0], b[0]) + pad * 1.2, max(a[1], b[1]) + pad)
    net = RoadNet(pc, box)
    snaps = snap_km if isinstance(snap_km, (tuple, list)) else (snap_km, snap_km)
    ends = [net.nearest(p, sk, refs=refs) for p, sk in zip((a, b), snaps)]
    if None in ends:
        return f"an end is more than {max(snaps):g} km from {'/'.join(sorted(refs))} as OpenStreetMap maps it"
    if ends[0] == ends[1]:
        return "both ends meet the highway at one point"
    got = net.route(ends[0], ends[1], refs)
    if not got:
        return f"OpenStreetMap's roads do not join the two ends"
    coords, km, on = got
    if on < min_on_ref:
        return f"only {on:.0%} of the way runs on {'/'.join(sorted(refs))}"
    return _simplify(coords, 8.0), km, on


# ------------------------------------------------------------------------------------------------ highway records
_NOT_END = re.compile(
    r"(?i)^(?:km|ch|design|existing|chainage|lane|lanes|paved|shoulders?|section|construction|widening|strengthening|"
    r"rehabilitation|upgradation|up|gradation|improvement|reconstruction|four|two|six|eight|new|nh|national|highway|"
    r"road|raod|the|and|with|of|from|to|bypass|bridge|major|minor|state|district|package|pkg|phase|epc|ham|bot|mode|"
    r"configuration|carriageway|service|provision|providing|development|balance|work|works|part|left|right|side|"
    r"hand|border|tunnel|approach|approaches|junction|stretch|corridor|expressway|greenfield|brownfield|"
    r"access|controlled|intermediate|hard|earthen|rigid|flexible|pavement|paveemnt|length|total|existing|"
    r"start|end|near|including|incl|via|upto|till|operation|maintenance|management|high|speed|spur|link|"
    r"in|on|at|for|under|basis|item|rate|repair|repairs|restoration|protection|slope|landslide|culvert|"
    r"km\.|no|sh|mdr|ner|nhdp|sard|bharatmala|pariyojana|lot|group|contract|project)$")
_STATES = None


def _state_words() -> set[str]:
    global _STATES
    if _STATES is None:
        from .audit import STATE_NAMES
        _STATES = {key(s) for s in STATE_NAMES} | {"india", "nepal", "bhutan", "bangladesh", "myanmar", "jk"}
    return _STATES


def clean_end(name: str | None) -> str | None:
    """A place's name out of a record's words, or None ('Saharanpur bypass' -> 'Saharanpur', 'Nagaland' -> None,
    'Rehabilitation and up' -> None)."""
    s = ocr_fix(str(name or "")).strip(" .,;:-–()…")
    s = re.sub(r"(?i)\b(?:start|end|beginning)\s+of\s+(?:the\s+)?", "", s)
    s = re.sub(r"(?i)^\s*(?:near|at|from|of|the)\s+", "", s)
    s = re.sub(r"(?i)\s+(?:bypass|section|town|village|city|road|raod|upto|up to|till|in the state.*|in\s+[A-Z].*)$",
               "", s).strip(" .,;:-–()…")
    words = s.split()
    if not words or len(words) > 4 or re.search(r"\d", s):
        return None
    if all(_NOT_END.match(w.strip(".'")) for w in words) or any(_NOT_END.match(w.strip(".'")) and w.islower()
                                                                for w in words):
        return None
    if key(s) in _state_words() or len(key(s)) < 3:
        return None
    return s


def end_pairs(name: str | None) -> list[tuple[str, str]]:
    """The two ends a highway record's name gives, best first ('from km 0+800 (Kandulijan Gaon) to km 27+701 (Simen
    Chapori)', 'Choithar to Marrem Khullen section', 'Siddipet-Elkathurthy section')."""
    from .corridors import place_pairs
    from .news_maps import stretch_sections
    out: list[tuple[str, str]] = []

    def add(a, b):
        a, b = clean_end(a), clean_end(b)
        if a and b and key(a) != key(b) and (a, b) not in out:
            out.append((a, b))
    # "from km x (A) to km y (B)" names the work's own ends: first
    for m in re.finditer(r"(?i)\bkm\.?\s*[\d./+ ]+\s*\(([^)]{3,40})\)\s*(?:to|-|–)\s*(?:design\s+)?km\.?\s*[\d./+ ]+\s*"
                         r"\(([^)]{3,40})\)", name or ""):
        add(m.group(1), m.group(2))
    for m in re.finditer(r"(?i)\bfrom\s+([A-Z][\w.' ]{2,30}?)\s+at\s+km\.?\s*[\d./+ ]+\s*to\s+([A-Z][\w.' ]{2,30}?)\s+"
                         r"at\s+km", name or ""):
        add(m.group(1), m.group(2))
    for a, b in place_pairs(name):
        add(a, b)
    for sec in stretch_sections(name or ""):
        if len(sec) >= 2:
            add(sec[0], sec[-1])
    return out[:6]


def highway_refs(r: dict) -> tuple[set[str], list[str]]:
    """(OpenStreetMap ref keys {'NH515'}, NH numbers as NHAI's NH network map keys them ['515']) of a record: its NH
    field, else the NH its name gives (corridors.record_nhs); a state highway its name gives ('SH-04') too."""
    from .corridors import record_nhs
    from .news_trace import ref_keys
    nhs = [n for n in record_nhs(r) if n and not str(n).upper().endswith("TBD")]
    refs: set[str] = set()
    for n in nhs:
        refs |= ref_keys(n if re.match(r"(?i)^(NH|SH|NE)", str(n)) else f"NH{n}")
    for m in re.finditer(r"(?i)\b(SH|NH)[\s\-.]*(?:no\.?\s*)?0*(\d{1,3}[A-Z]{0,2})\b", f"{r.get('nh') or ''} {r.get('name') or ''}"):
        refs.add(f"{m.group(1).upper()}{m.group(2).upper()}")
    return refs, [n for n in nhs if re.match(r"^\d", str(n))]


@dataclass
class Result:
    id: str                       # registry id
    public_id: str
    group: str                    # nhai | morth | nhidcl | rail | sx | metro
    ok: bool
    basis: str = ""               # project | osm_road | nh_network | osm_rail | document
    lines: list = field(default_factory=list)
    km: float | None = None
    official_km: float | None = None
    ends: list = field(default_factory=list)      # [{name, lon, lat, src}]
    via: str = ""                 # what the line follows ("NH515", "railway", parent's id)
    approximate: bool = False     # rule 4 (waypoints) and a package cut by order and lengths
    reason: str = ""              # why there is no line (ok False), or "" 
    stage: str = ""               # where it stopped: structure | no_ref | no_places | places | route | check
    metrics: dict = field(default_factory=dict)
    note: str = ""


class Highways:
    """Rule 2 for NHAI / MoRTH / NHIDCL records without NHAI's alignment: the road with the record's NH number between
    the two places its name gives. The places are looked up along that road (its corridor, ~5-10 km either side):
    OpenStreetMap's road with the NH number where OpenStreetMap tags it, else NHAI's own NH network map
    (nh_network.py) for the corridor and the line."""

    def __init__(self, pc: PC.Context, gaz: Gazetteer, nhnet=None):
        self.pc, self.gaz, self.nhnet = pc, gaz, nhnet
        self.roads = RefRoads(pc)

    def corridor(self, refs: set[str], nhs: list[str]) -> tuple[set, set, set, set]:
        """(OpenStreetMap corridor, NH-map corridor, and the two widened for a city's or a town's centre)."""
        base = set()
        for ref in refs:
            base |= set(self.roads._cells(ref))

        def grow(cells, n):
            return {(cx + dx, cy + dy) for cx, cy in cells for dx in range(-n, n + 1) for dy in range(-n, n + 1)}
        nn_base = set()
        if self.nhnet is not None:
            for nh in nhs:
                nn_base |= line_cells([s.line for s in self.nhnet.by_nh.get(nh, [])], pad=0)
        return grow(base, 1), grow(nn_base, 1), grow(base, 3), grow(nn_base, 3)

    def trace(self, r: dict, group: str) -> Result:
        res = Result(r["id"], r["public_id"], group, False, official_km=r.get("length_km"))
        off = r.get("length_km")
        if off is not None and off < MIN_KM:
            res.stage, res.reason = "structure", f"a work of {off:g} km (a structure or a spot): its place, not a line"
            return res
        refs, nhs = highway_refs(r)
        if not refs and not nhs:
            res.stage, res.reason = "no_ref", "no highway number to follow"
            return res
        pairs = end_pairs(r.get("name"))
        if not pairs:
            res.stage, res.reason = "no_places", "the record names no two places (only a km range, or one place)"
            return res
        osm_cells, nn_cells, osm_wide, nn_wide = self.corridor(refs, nhs)
        if not osm_cells and not nn_cells:
            res.stage, res.reason = "no_ref", f"{'/'.join(sorted(refs))} is on no map we hold"
            return res
        states = r.get("states") or []
        tried: list[str] = []
        best = None
        for a, b in pairs:
            for cells, wide, via in ((osm_cells, osm_wide, "osm"), (nn_cells, nn_wide, "nh_network")):
                if not cells:
                    continue
                ca, cb = self.gaz.along(a, cells, states, wide)[:4], self.gaz.along(b, cells, states, wide)[:4]
                if not ca or not cb:
                    tried.append(f"{a if not ca else b} not found near {'/'.join(sorted(refs))}"
                                 f"{' (OpenStreetMap)' if via == 'osm' else ' (NHAI NH map)'}")
                    continue
                for x in ca:
                    for y in cb:
                        s = km_between(x.xy, y.xy)
                        if s < 0.8:
                            tried.append(f"{a} and {b} are {s:.1f} km apart: one place")
                            continue
                        if off and s > off * (1 + LENGTH_TOLERANCE) + 2:
                            tried.append(f"length: {a} and {b} are {s:.0f} km apart in a straight line, the work "
                                         f"{off:g} km (the record names a longer stretch than the work)")
                            continue
                        tx, ty = (CITY_END_KM.get(x.rank, END_KM) if x.src == "osm" else END_KM,
                                  CITY_END_KM.get(y.rank, END_KM) if y.src == "osm" else END_KM)
                        got = self._route(via, x.xy, y.xy, refs, nhs, (tx, ty))
                        if isinstance(got, str):
                            tried.append(got)
                            continue
                        coords, km, on, used = got
                        coords = despike(coords)
                        km = line_km(coords)
                        ck = check([coords], off, [(a, x.xy, tx), (b, y.xy, ty)])
                        if not ck.ok:
                            tried.append(ck.reason)
                            continue
                        score = (abs(km / off - 1) if off else 0.0) + (0.02 if via == "nh_network" else 0.0) \
                            + 0.01 * (x.src == "geonames") + 0.01 * (y.src == "geonames")
                        if best is None or score < best[0]:
                            best = (score, coords, km, used, (a, x), (b, y), ck.metrics, via, on)
            if best is not None:
                break
        if best is None:
            checks = [t for t in tried if t.startswith(("length", "zigzag", "jump", "end:"))]
            res.stage = "check" if checks else "places" if all("not found" in t for t in tried) else "route"
            res.reason = Counter(checks or tried).most_common(1)[0][0] if tried else "no candidate"
            res.metrics = {"tried": dict(Counter(tried).most_common(5))}
            return res
        _s, coords, km, used, (a, x), (b, y), metrics, via, on = best
        res.ok, res.lines, res.km = True, [coords], round(km, 2)
        res.basis = "osm_road" if via == "osm" else "nh_network"
        res.via = used
        res.ends = [{"name": a, "lon": round(x.lon, 5), "lat": round(x.lat, 5), "src": x.src},
                    {"name": b, "lon": round(y.lon, 5), "lat": round(y.lat, 5), "src": y.src}]
        res.metrics = {**metrics, "on_ref": round(on, 3)}
        return res

    def _route(self, via, a, b, refs, nhs, snap=(END_KM, END_KM)):
        if via == "osm":
            got = road_between(self.pc, a, b, refs, snap_km=snap)
            if isinstance(got, str):
                return got
            coords, km, on = got
            return coords, km, on, "/".join(sorted(refs))
        for nh in nhs:
            rt = self.nhnet.route(nh, a, b) if self.nhnet is not None else None
            if rt is None:
                continue
            if rt["snap_km"][0] > snap[0] or rt["snap_km"][1] > snap[1]:
                continue
            coords = [[round(c[0], 5), round(c[1], 5)] for c in rt["coordinates"]]
            return coords, rt["km"], 1.0, f"NH{nh}"
        return f"NH{'/'.join(nhs)} on NHAI's NH map does not join the two places"


# ------------------------------------------------------------------------------------------------ rail (rule 3)
BUILT = ("commissioned", "partly_commissioned")


class Rail:
    """Rule 3 for rail projects: OpenStreetMap's railway between the stations the name gives (rail_route.route_card:
    a new line only on railway OpenStreetMap maps as being built or planned, unless it is commissioned). A name the
    stations' own spellings do not give is looked for as a spelling of a station's name in the project's states
    ('Godhara' is Godhra), then as a town or village of that name with a station within STATION_TOWN_KM."""

    STATION_TOWN_KM = 4.0

    def __init__(self, pc: PC.Context, gaz: Gazetteer):
        from . import rail_route as RR
        self.RR = RR
        self.pc, self.gaz = pc, gaz
        self.net = RR.Network(pc)
        self.net.fallback = self._fallback
        self.states: list[str] = []
        self._st_state: dict[int, str | None] = {}

    def _station_state(self, i: int) -> str | None:
        if i not in self._st_state:
            lon, lat = self.net.station_lonlat(i)
            self._st_state[i] = self.gaz.state_of(Place("", lon, lat, 1, "osm_station"))
        return self._st_state[i]

    def _fallback(self, net, token: str, near) -> list[int]:
        from .sources.rail_geo import norm_station
        token = ocr_fix(token)
        k = norm_station(token)
        if len(k) < 4:
            return []
        hits = list(net.by_name.get(k, []))
        hits += [i for kk, ids in net.by_name.items() if kk != k and similar(k, kk) for i in ids]
        hits = [i for i in dict.fromkeys(hits) if not self.states or self._station_state(i) in self.states]
        if near:     # the registry's own point first (it may be wrong: a straight line to a via)
            hits.sort(key=lambda i: km_between(near, net.station_lonlat(i)))
        if hits:
            return hits[:4]
        out = []
        for p in self.gaz.find(token, self.states)[:4]:
            box = (p.lon - 0.06, p.lat - 0.06, p.lon + 0.06, p.lat + 0.06)
            sts = []
            for j in self.pc._ids("stations", box):
                st = self.pc.stations[j]
                d = km_between(p.xy, (st[3] / PC.E5, st[4] / PC.E5))
                if d <= self.STATION_TOWN_KM:
                    sts.append((d, j))
            out += [j for _d, j in sorted(sts)[:1]]
        return out

    def _ends(self, card: dict) -> list[dict]:
        """A project's two end stations, where the name gives two and each is one station (rule 5: its places with no
        line between them); [] otherwise."""
        secs = self.RR.sections(card)
        if not secs:
            return []
        out = []
        for tok in (secs[0][0], secs[-1][-1]):
            c = self.net.candidates(tok)
            if not c:
                return []
            pts = [self.net.station_lonlat(i) for i in c]
            if any(km_between(pts[0], q) > 3.0 for q in pts[1:]):
                return []           # several stations of the name: which one is not known
            st = self.pc.stations[c[0]]
            out.append({"name": st[0], "lon": round(pts[0][0], 5), "lat": round(pts[0][1], 5), "src": "osm_station"})
        return out if km_between((out[0]["lon"], out[0]["lat"]), (out[1]["lon"], out[1]["lat"])) > 1.0 else []

    def trace(self, r: dict) -> Result:
        res = Result(r["id"], r["public_id"], "rail", False, official_km=r.get("length_km"))
        geom = r.get("geometry")
        geom = json.loads(geom) if isinstance(geom, str) else geom
        card = {"name": r.get("name"), "facts": {"length_km": r.get("length_km"), "kind": r.get("kind")},
                "geometry": geom if (r.get("geometry_info") or {}).get("approximate") else None}
        self.states = [s for s in r.get("states") or [] if s]
        why: list[str] = []
        try:
            rt = self.RR.route_card(self.net, card, why, built=r.get("status_key") in BUILT)
        except Exception as exc:  # noqa: BLE001 - one odd name must not stop the run
            rt, why = None, [f"error: {exc}"]
        if rt is None:
            res.stage = "places" if any(w.startswith(("no station", "the name gives")) for w in why) else "route"
            res.reason = why[0] if why else "no route"
            res.ends = self._ends(card)
            return res
        lines = rt.coords if rt.coords and isinstance(rt.coords[0][0], (list, tuple)) else [rt.coords]
        lines = [despike(c) for c in lines]
        ends = [s for s in rt.stations if s.get("end")]
        named = [(s["name"], (s["lon"], s["lat"])) for s in ends]
        ck = check(lines, r.get("length_km"), named, end_km=STATION_END_KM, pieces=len(lines) > 1)
        res.metrics = ck.metrics
        if not ck.ok:
            res.stage, res.reason = "check", ck.reason
            res.ends = [{"name": s["name"], "lon": s["lon"], "lat": s["lat"], "src": "osm_station"} for s in ends]
            return res
        res.ok, res.basis, res.lines, res.km = True, "osm_rail", lines, round(lines_km(lines), 2)
        res.via = "railway"
        res.ends = [{"name": s["name"], "lon": s["lon"], "lat": s["lat"], "src": "osm_station"} for s in ends]
        res.metrics["stations"] = [{k: s.get(k) for k in ("name", "lon", "lat", "km", "end")} for s in rt.stations]
        res.metrics["share_new"] = rt.share_new
        return res


# ------------------------------------------------------------------------------------------------ expressway packages
_KM_RANGE = re.compile(r"(?i)(?:\bkm|\bch(?:ainage)?)\.?\s*\(?-?\)?\s*(\d{1,3})(?:[+.](\d{1,3}))?\s*(?:km)?\s*(?:to|-|–)\s*"
                       r"(?:km\.?|ch(?:ainage)?\.?)?\s*(\d{1,3})(?:[+.](\d{1,3}))?")
_PLACE_WORDS = r"[A-Z][\w.']*(?:\s+[A-Z][\w.']*){0,2}"
_SECTION = re.compile(r"\((?:[Ss]ection\s*[-–:]?\s*)?(?:[Vv]illage\s+)?(" + _PLACE_WORDS + r")(?:,\s*district\s+\w+)?\s+"
                      r"[Tt][Oo]\s+(?:[Vv]illage\s+)?(" + _PLACE_WORDS + r")(?:,\s*(?:up\s+to\s+)?district\s+\w+)?\)|"
                      r"[Ss]ection\s*[-–:]?\s*[Vv]illage\s+(" + _PLACE_WORDS + r")\s+[Tt][Oo]\s+(?:[Vv]illage\s+)?("
                      + _PLACE_WORDS + r")|"
                      r"\b[Ff]rom\s+(" + _PLACE_WORDS + r")\s+to\s+(" + _PLACE_WORDS + r")")
NOT_A_SOURCE = ("themetrorailguy.com",)    # another site's work: its figures never place a line


def _km(whole: str, frac: str | None) -> float:
    return float(whole) + (float(frac) / 10 ** len(frac) if frac else 0.0)


def package_facts(evidence: str) -> dict:
    """km range and end places of an expressway package from its fact's words: 'Chainage (-)0+790 to Chainage 49+700
    (Gonda, district Chitrakoot to Manokhar, up to district Banda)' -> {km: (0.79, 49.7), places: (Gonda, Manokhar)}."""
    out: dict = {}
    m = _KM_RANGE.search(evidence or "")
    if m:
        a, b = _km(m.group(1), m.group(2)), _km(m.group(3), m.group(4))
        if b > a:
            out["km"] = (a, b)
    s = _SECTION.search(evidence or "")
    if s:
        g = [x for x in s.groups() if x]
        g = [re.sub(r"\s+(?:in|at|on|of)$", "", re.sub(r"\s+in\s+[Dd]istrict.*$", "", x)).strip(" .,") for x in g]
        if len(g) >= 2 and not re.search(r"\d", g[0] + g[1]):
            out["places"] = (g[0], g[1])
    return out


JOIN_GAP_KM = 1.5


def centreline(geom: dict) -> list | None:
    """One line along an expressway OpenStreetMap maps as many ways (both carriageways, pieces in no order): the
    shortest way over its pieces between its two farthest ends (one carriageway)."""
    import heapq
    from .geo import line_parts
    parts = [p for p in line_parts(geom) if len(p) >= 2]
    if not parts:
        return None
    nodes: dict[tuple, int] = {}
    pos: list[tuple] = []

    def node(p) -> int:
        k = (round(p[0], 4), round(p[1], 4))     # ~10 m: pieces that meet share their end
        if k not in nodes:
            nodes[k] = len(pos)
            pos.append(tuple(p[:2]))
        return nodes[k]
    adj: dict[int, list] = defaultdict(list)
    for i, p in enumerate(parts):
        a, b = node(p[0]), node(p[-1])
        w = line_km(p)
        adj[a].append((b, w, i, False))
        adj[b].append((a, w, i, True))
    ends = [n for n, e in adj.items() if len(e) == 1] or list(adj)
    # the two carriageways' ends at a terminus, a piece OpenStreetMap does not join or names otherwise (an
    # interchange): loose ends within JOIN_GAP_KM meet
    for i, a in enumerate(ends):
        for b in ends[i + 1:]:
            d = km_between(pos[a], pos[b])
            if d <= JOIN_GAP_KM:
                adj[a].append((b, d, -1, False))
                adj[b].append((a, d, -1, False))
    if len(ends) > 80:
        ends = sorted(ends, key=lambda n: -max(km_between(pos[n], pos[m]) for m in ends[:: max(1, len(ends) // 40)]))[:40]
    s, t = max(((a, b) for i, a in enumerate(ends) for b in ends[i + 1:]), key=lambda ab: km_between(pos[ab[0]], pos[ab[1]]))
    dist, prev = {s: 0.0}, {}
    heap = [(0.0, s)]
    while heap:
        d, n = heapq.heappop(heap)
        if n == t:
            break
        if d > dist.get(n, math.inf):
            continue
        for m, w, i, rev in adj[n]:
            if d + w < dist.get(m, math.inf):
                dist[m] = d + w
                prev[m] = (n, i, rev)
                heapq.heappush(heap, (d + w, m))
    if t not in dist:
        return None
    chain, n = [], t
    while n != s:
        p, i, rev = prev[n]
        chain.append(([list(pos[p]), list(pos[n])] if i < 0 else parts[i][::-1] if rev else parts[i]))
        n = p
    line: list = []
    for piece in reversed(chain):
        line += [list(c[:2]) for c in (piece[1:] if line else piece)]
    return line


class Expressways:
    """Rule 1 for a state expressway's packages: the expressway's own mapped line (OpenStreetMap ways by its name,
    state_expressway_geo.py), cut at each package's chainage as the agency or its builder publishes it (the gaps
    filled from the neighbouring packages and the package's length), scaled to the drawn length; chainage 0 at the
    end nearest the expressway's published start (or the first package's first place)."""

    def __init__(self, gaz: Gazetteer):
        self.gaz = gaz

    def trace(self, parent: dict, packages: list[dict], facts: list[dict]) -> list[Result]:
        from .news_trace import cut_line
        out = [Result(p["id"], p["public_id"], "sx", False, official_km=p.get("length_km")) for p in packages]
        by = {p["id"]: r for p, r in zip(packages, out)}
        geom = parent.get("geometry")
        geom = json.loads(geom) if isinstance(geom, str) else geom
        line = centreline(geom) if geom else None

        def fail(stage, reason):
            for r in out:
                if not r.ok and not r.reason:
                    r.stage, r.reason = stage, reason
            return out
        if not line:
            return fail("no_parent", "the expressway itself has no mapped line")
        info: dict[str, dict] = {p["id"]: {} for p in packages}
        start_names: list[str] = []
        for f in facts:
            if any(h in (f.get("source_url") or "") for h in NOT_A_SOURCE):
                continue
            ev = f.get("evidence") or ""
            if f.get("field") in ("package", "length_km") and f.get("project_key") in info:
                got = package_facts(ev)
                for k, v in got.items():
                    info[f["project_key"]].setdefault(k, v)
            if f.get("field") == "package":
                pk = str(f.get("value") or "").strip('"')
                if pk in info:
                    for k, v in package_facts(ev).items():
                        info[pk].setdefault(k, v)
            if f.get("field") == "start_point" and f.get("project_key") == parent["id"]:
                v = re.sub(r"(?i)^\W*(?:near\s+)?(?:village\s+)?", "", str(f.get("value") or ""))
                m = re.match(r"([A-Z][a-z]+(?:\s+[A-Z][a-z]+)?)", v)
                if m:
                    start_names.append(m.group(1))
        order = sorted(packages, key=lambda p: _pkg_no((p.get("attrs") or {}).get("package_no")))
        # chainage: as published, else from the neighbours, else the previous end plus the length
        kms: dict[str, list] = {}
        for i, p in enumerate(order):
            k = list(info[p["id"]].get("km") or (None, None))
            kms[p["id"]] = k
        for i, p in enumerate(order):
            k = kms[p["id"]]
            prev_ = kms[order[i - 1]["id"]] if i else [0.0, 0.0]
            nxt = kms[order[i + 1]["id"]] if i + 1 < len(order) else [None, None]
            if k[0] is None:
                k[0] = prev_[1] if prev_[1] is not None else None
            if k[1] is None:
                k[1] = nxt[0] if nxt[0] is not None else (k[0] + p["length_km"] if k[0] is not None and p.get("length_km")
                                                          else None)
        total = parent.get("length_km") or max((k[1] for k in kms.values() if k[1] is not None), default=None)
        if not total:
            return fail("no_chainage", "no published length or chainage to place the packages by")
        drawn = line_km(line)
        if abs(drawn / total - 1) > LENGTH_TOLERANCE:
            return fail("check", f"the expressway's mapped line is {drawn:.0f} km against {total:g} km published")
        # which end is chainage 0
        first = order[0]
        names = start_names + list((info[first["id"]].get("places") or ())[:1])
        states = parent.get("states") or []
        cells = line_cells([line])
        end0 = None
        for nm in names:
            cands = self.gaz.along(nm, cells, states)
            if cands:
                d0, d1 = km_between(cands[0].xy, line[0]), km_between(cands[0].xy, line[-1])
                if min(d0, d1) <= 25 and abs(d0 - d1) > 0.3 * drawn:
                    end0 = 0 if d0 < d1 else 1
                    break
        if end0 is None:
            return fail("no_start", "where its chainage 0 is: its start place was not found on the line")
        if end0 == 1:
            line = line[::-1]
        scale = drawn / total
        for p in order:
            r = by[p["id"]]
            a, b = kms[p["id"]]
            if a is None or b is None or b <= a:
                r.stage, r.reason = "no_chainage", "no chainage or length to place it by"
                continue
            piece = cut_line(line, max(0.0, a) * scale, min(b, total) * scale)
            named = []
            for nm in info[p["id"]].get("places") or ():
                c = self.gaz.along(nm, line_cells([piece]), states)
                if c:
                    named.append((nm, min(c, key=lambda q: min(km_between(q.xy, piece[0]), km_between(q.xy, piece[-1]))).xy))
            ck = check([piece], p.get("length_km") or (b - a), named, end_km=END_KM)
            r.metrics = {**ck.metrics, "chainage": [a, b], "scale": round(scale, 4),
                         "places": list(info[p["id"]].get("places") or ()), "places_found": [n for n, _ in named]}
            if not ck.ok:
                r.stage, r.reason = "check", ck.reason
                continue
            r.ok, r.basis, r.lines, r.km = True, "project", [piece], round(line_km(piece), 2)
            r.via = parent["public_id"]
            r.ends = [{"name": n, "lon": round(xy[0], 5), "lat": round(xy[1], 5), "src": "osm"} for n, xy in named]
        return out


def _pkg_no(v) -> tuple:
    s = str(v or "")
    m = re.search(r"\d+", s)
    if m:
        return (0, int(m.group()))
    roman = {"I": 1, "II": 2, "III": 3, "IV": 4, "V": 5, "VI": 6, "VII": 7, "VIII": 8, "IX": 9, "X": 10}
    m = re.search(r"\b([IVX]+)\b", s.upper())
    return (0, roman.get(m.group(1), 99)) if m else (1, 0)


# ------------------------------------------------------------------------------------------------ the table

trace_metadata = MetaData()

route_traces = Table(
    "route_traces", trace_metadata,
    Column("registry_id", String(120), primary_key=True),
    Column("public_id", String(160), index=True),
    Column("grp", String(12), index=True),          # nhai | morth | nhidcl | rail | sx
    Column("ok", Boolean, nullable=False),
    Column("basis", String(16)),                      # osm_road | nh_network | osm_rail | project | document
    Column("via", String(120)),                       # the road's number, "railway", the parent expressway
    Column("approximate", Boolean, nullable=False, default=False),
    Column("geometry", Text),                         # GeoJSON LineString | MultiLineString (ok only)
    Column("km", Float),
    Column("official_km", Float),
    Column("ends", Text),                             # JSON [{name, lon, lat, src}]
    Column("stage", String(16)),                      # why not: structure | no_ref | no_places | places | route | check ...
    Column("reason", Text),
    Column("metrics", Text),                          # JSON: the checks' measures, the stations along a railway
    Column("context", String(120)),                   # the national context it was traced on
    Column("version", Integer),
    Column("made_at", String(32)),
)

GROUP_OF = {"NHAI": "nhai", "MoRTH": "morth", "NHIDCL": "nhidcl"}


def ensure_tables(eng) -> None:
    trace_metadata.create_all(eng)


def _geometry(lines: list) -> dict | None:
    lines = [[[round(x, 5), round(y, 5)] for x, y, *_ in c] for c in lines if len(c) >= 2]
    if not lines:
        return None
    return {"type": "LineString", "coordinates": lines[0]} if len(lines) == 1 else \
        {"type": "MultiLineString", "coordinates": lines}


def stored(conn) -> dict[str, dict]:
    """{registry id: row} of the stored traces ({} when the table was never made)."""
    if not inspect(conn).has_table("route_traces"):
        return {}
    out = {}
    for r in conn.execute(select(route_traces)).mappings():
        d = dict(r)
        d["geometry"] = json.loads(d["geometry"]) if d.get("geometry") else None
        d["ends"] = json.loads(d["ends"]) if d.get("ends") else []
        d["metrics"] = json.loads(d["metrics"]) if d.get("metrics") else {}
        out[d["registry_id"]] = d
    return out


def _states_index(conn):
    from . import geo
    from .sources.nhai_datalake import load_snapshot, state_name
    try:
        sb = load_snapshot(conn, "tbl_india_state_boundary")
    except Exception:  # noqa: BLE001 - no Data Lake snapshot on this machine: no state filter
        sb = None
    if not sb:
        return None
    return geo.AreaIndex([(state_name(f.get("properties") or {}), f.get("geometry")) for f in sb.get("features") or []])


def run(eng, *, context_path=None, only: set[str] | None = None, log=print) -> dict:
    """Trace every project that has no line of its own (rules 1-3) and store each result, kept or rejected with its
    reason, in route_traces (the table is replaced for the groups traced). Without the national context nothing
    changes. Returns counts per group."""
    import time
    from datetime import datetime, timezone
    from . import nh_network as NN, registry
    from .sources import rail_export as RX, state_expressway_export as SXE
    t0 = time.monotonic()
    pc = PC.load(context_path)
    if pc is None:
        log("traces: no national OpenStreetMap context (tracker corridors national-context <extract>): stored traces "
            "kept")
        return {"state": "no_context"}
    ensure_tables(eng)
    groups = only or {"nhai", "morth", "nhidcl", "rail", "sx"}
    with eng.connect() as conn:
        sidx = _states_index(conn)
        hw_rows = [r for r in registry.load_rows(conn) if r["agency"] in GROUP_OF and not r.get("geometry")
                   and GROUP_OF[r["agency"]] in groups]
        nhnet = NN.load(conn) if hw_rows else None
        rail_rows = RX.load(conn) if "rail" in groups else []
        sx_rows = SXE.load(conn) if "sx" in groups else []
        try:
            sx_facts = [dict(r) for r in conn.execute(select(Table("sx_facts", MetaData(), autoload_with=conn)))
                        .mappings()] if sx_rows else []
        except Exception:  # noqa: BLE001 - no sx tables on a fresh DB
            sx_facts = []
    gaz = Gazetteer(pc, sidx)
    log(f"traces: context {pc.key()}, gazetteer ready in {time.monotonic() - t0:.0f} s")
    results: list[Result] = []
    if hw_rows:
        hw = Highways(pc, gaz, nhnet)
        for r in hw_rows:
            results.append(hw.trace(r, GROUP_OF[r["agency"]]))
        log(f"traces: highways {sum(x.ok for x in results)} of {len(hw_rows)} traced, {time.monotonic() - t0:.0f} s")
    if rail_rows:
        rl = Rail(pc, gaz)
        n0 = len(results)
        for r in rail_rows:
            gi = r.get("geometry_info") or {}
            if r.get("geometry") and gi.get("approximate") is False:
                continue        # an OpenStreetMap corridor of its own (the HSR, the freight corridors, the USBRL)
            results.append(rl.trace(r))
        log(f"traces: rail {sum(x.ok for x in results[n0:])} of {len(results) - n0} traced, "
            f"{time.monotonic() - t0:.0f} s")
    if sx_rows:
        ex = Expressways(gaz)
        kids = defaultdict(list)
        for r in sx_rows:
            par = (r.get("attrs") or {}).get("parent")
            if par and not r.get("geometry"):
                kids[par].append(r)
        n0 = len(results)
        for r in sx_rows:
            if r["id"] in kids:
                fs = [f for f in sx_facts if (f.get("project_key") or "") == r["id"]
                      or (f.get("project_key") or "").startswith(r["id"] + "/")]
                results += ex.trace(r, kids[r["id"]], fs)
        log(f"traces: expressway packages {sum(x.ok for x in results[n0:])} of {len(results) - n0} traced")
    made = datetime.now(timezone.utc).isoformat(timespec="seconds")
    with eng.begin() as conn:
        conn.execute(route_traces.delete().where(route_traces.c.grp.in_(sorted(groups))))
        for x in results:
            conn.execute(route_traces.insert().values(
                registry_id=x.id, public_id=x.public_id, grp=x.group, ok=x.ok, basis=x.basis or None,
                via=x.via or None, approximate=x.approximate, geometry=json.dumps(_geometry(x.lines)) if x.ok else None,
                km=x.km, official_km=x.official_km, ends=json.dumps(x.ends, ensure_ascii=False) if x.ends else None,
                stage=x.stage or None, reason=x.reason or None,
                metrics=json.dumps(x.metrics, ensure_ascii=False, default=str), context=pc.key(), version=VERSION,
                made_at=made))
    stats: dict = {"state": "ok", "seconds": round(time.monotonic() - t0, 1), "context": pc.key()}
    for g in sorted({x.group for x in results}):
        xs = [x for x in results if x.group == g]
        stats[g] = {"tried": len(xs), "traced": sum(x.ok for x in xs),
                    "by_basis": dict(Counter(x.basis for x in xs if x.ok)),
                    "rejected_by_checks": sum(1 for x in xs if not x.ok and x.stage == "check"),
                    "not_traced": dict(Counter(x.stage for x in xs if not x.ok))}
    log(f"traces: {json.dumps(stats)}")
    return stats


# ------------------------------------------------------------------------------------------------ for the exports
STRAIGHT = {"endpoints_geonames", "corridor_chainage", "corridor_sequence"}   # corridor_routes' straight lines


def _ref_label(via: str | None) -> str:
    from .news_trace import ref_label
    return " / ".join(ref_label(x) for x in (via or "").split("/") if x) or "the highway"


def _credit(basis: str | None, ends: list[dict]) -> str:
    from . import plain
    osm = plain.t("attr.osm_odbl")
    if any(e.get("src") == "geonames" for e in ends or []):
        return plain.t("attr.join", a=osm, b=plain.t("attr.geonames"))
    return osm


def highway_routes(conn) -> dict[str, dict]:
    """The lines the export draws for NHAI / MoRTH / NHIDCL records without NHAI's alignment, by registry id, in the
    shape of corridor_routes rows (enrich_export reads them): a kept trace (`traced`: drawn solid), else no line
    for a record traced without one; a record never traced (no traces stored yet) keeps an approximate line along
    NHAI's NH network map. A straight line between two ends is never drawn (owner, 20-Dec-2026)."""
    from . import enrich_store as es, plain
    traces = {k: v for k, v in stored(conn).items() if v["grp"] in GROUP_OF.values()}
    out: dict[str, dict] = {}
    if inspect(conn).has_table("corridor_routes"):
        for r in conn.execute(select(es.corridor_routes)):
            d = dict(r._mapping)
            if d["method"] in STRAIGHT or d["registry_id"] in traces:
                continue
            out[d["registry_id"]] = d
    for rid, t in traces.items():
        if not t["ok"] or not t.get("geometry"):
            continue
        a, b = ((t["ends"] or [{}, {}]) + [{}, {}])[:2]
        key = "route.traced.nh_network" if t["basis"] == "nh_network" else "route.traced.osm_road"
        out[rid] = {"registry_id": rid, "public_id": t["public_id"], "method": t["basis"],
                    "geometry": json.dumps(t["geometry"]), "confidence": None, "traced": True,
                    "note": plain.t(key, ref=_ref_label(t.get("via")), a=a.get("name") or "?", b=b.get("name") or "?"),
                    "attribution": _credit(t["basis"], t["ends"]),
                    "ends": [{k: e.get(k) for k in ("name", "lon", "lat")} for e in t["ends"] or []]}
    return out


def _bbox(geom: dict) -> list | None:
    from .geo import bbox
    return bbox(geom, 4)


def overlay_rail(conn, rows: list[dict]) -> dict:
    """Rail export rows (rail_export.load) with their traced lines: a kept trace becomes the row's geometry
    (geometry_info method "osm_route", not approximate); a row traced without a kept line, and any straight
    station-to-station line, has no line: its end stations alone (`geometry_info` method "ends", `ends`)."""
    from . import plain
    traces = {k: v for k, v in stored(conn).items() if v["grp"] == "rail"}
    n = Counter()
    for r in rows:
        t = traces.get(r["id"])
        gi = r.get("geometry_info") or {}
        if t and t["ok"] and t.get("geometry"):
            sts = (t["metrics"] or {}).get("stations") or []
            ends = [s for s in sts if s.get("end")] or t["ends"]
            names = " – ".join(dict.fromkeys(s["name"] for s in ends))
            r["geometry"] = json.dumps(t["geometry"])
            r["bbox"] = _bbox(t["geometry"])
            r["geometry_info"] = {
                "approximate": False, "method": "osm_route", "source": "OpenStreetMap (railway, stations)",
                "licence": "ODbL 1.0", "km": t["km"],
                "note": plain.t("geo.note.rail_traced", stations=names),
                "stations": [{"name": s["name"], "source": "osm", "kind": "station"} for s in ends],
                "along": [{k: s.get(k) for k in ("name", "lon", "lat", "km", "end")} for s in sts]}
            n["traced"] += 1
        elif t is not None or (r.get("geometry") and gi.get("approximate")):
            # no line kept: its end stations alone, where they are known (the tracer's, else the straight line's)
            ends = [{k: e.get(k) for k in ("name", "lon", "lat")} for e in (t or {}).get("ends") or []]
            if not ends and r.get("geometry") and gi.get("approximate"):
                try:
                    pts = json.loads(r["geometry"])["coordinates"]
                except (TypeError, ValueError, KeyError):
                    pts = []
                sts = gi.get("stations") or []
                if len(sts) == len(pts) >= 2:
                    ends = [{"name": s.get("name"), "lon": round(p[0], 5), "lat": round(p[1], 5)}
                            for s, p in ((sts[0], pts[0]), (sts[-1], pts[-1]))]
            n["straight_dropped"] += bool(r.get("geometry"))
            r["geometry"] = None
            r["geometry_info"] = {**gi, "approximate": None, "method": "ends", "ends": ends,
                                  "note": plain.t("geo.note.rail_ends"), "reason": (t or {}).get("reason")}
            n["ends"] += bool(ends)
    return dict(n)


def overlay_sx(conn, rows: list[dict]) -> dict:
    """State expressway export rows (state_expressway_export.load) with their traced packages: the package's piece of
    the expressway's mapped line (geometry_info method "parent_cut"); an approximate place-to-place line is dropped
    (a straight line between named places is never drawn)."""
    from . import plain
    traces = {k: v for k, v in stored(conn).items() if v["grp"] == "sx"}
    n = Counter()
    for r in rows:
        t = traces.get(r["id"])
        a = dict(r.get("attrs") or {})
        gi = a.get("geometry") or {}
        if t and t["ok"] and t.get("geometry") and not r.get("geometry"):
            ch = (t["metrics"] or {}).get("chainage") or [None, None]
            r["geometry"] = json.dumps(t["geometry"])
            r["bbox"] = _bbox(t["geometry"])
            a["geometry"] = {"approximate": False, "method": "parent_cut", "source": "OpenStreetMap",
                             "licence": "ODbL 1.0", "osm_status": "built", "km": t["km"],
                             "note": plain.t("sx.geometry.package_cut", a=f"{ch[0]:g}" if ch[0] is not None else "?",
                                             b=f"{ch[1]:g}" if ch[1] is not None else "?")}
            r["attrs"] = a
            n["traced"] += 1
        elif r.get("geometry") and gi.get("approximate"):
            r["geometry"] = None
            a["geometry"] = {**gi, "approximate": None, "method": "dropped_straight"}
            r["attrs"] = a
            n["straight_dropped"] += 1
    return dict(n)
