"""Metro / RRTS geometry and stations from OpenStreetMap, read from a local extract. Data © OpenStreetMap
contributors, ODbL.

The source is the metro scan of a country extract on disk (`tracker corridors osm-metro <india.osm.pbf>` writes
data/osm/metro-<extract>.json.gz; corridor_osm.extract_metro): every metro, light-rail, monorail and RRTS way, route
relation (with its members' roles) and station node, with their names in other languages (name:*). An adapter
(`from_extract`) turns the scan into the shape an Overpass response had and keeps the selection the Overpass query made
(route relations subway | light_rail | monorail, the RRTS train routes, ways tagged as metro under construction or
proposed, and stations), so the line matching below is unchanged. One addition: a relation the catalogue names by id
(`osm_ids`) is read whatever its route tag (a line whose service is suspended keeps its route as `disused:route`).
A station mapped as an area is read at the centre of its box, as the query's `center` gave it; one mapped as a
relation is not read.

Each read is recorded in `metro_osm` (the scan's path, the sha256 of its uncompressed bytes, the extract's data
timestamp); `--offline` re-parses the newest recorded copy. Nothing else is taken from OSM: never boundaries, never
facts. A line with no OSM geometry gets none (the export says "no route"); one drawn only from construction ways, or
whose geometry length is far from its official length, is marked "route approximate". No line is ever invented.

Refresh, by hand, about once a month: download the India extract (Geofabrik's india-latest.osm.pbf; Geofabrik and
download.openstreetmap.fr disallow *.osm.pbf for robots, so no job downloads it), then run
`uv run --frozen tracker corridors osm-metro <path to the .osm.pbf>` (a few minutes) and the metro step. The newest
data/osm/metro-*.json.gz is read. With no scan on disk the step keeps the last recorded copy.

Until 9 December 2026 the step queried overpass.openstreetmap.fr; that server now serves approved users only and its
robots.txt disallows /api/ (overpass-api.de and its mirrors disallow /api/ too), so no Overpass server is used.
"""

from __future__ import annotations

import gzip
import hashlib
import json
import math
import re
from pathlib import Path

from sqlalchemy import select

from .. import config, db, geo
from . import metro_catalogue as mc
from . import metro_store as ms

SOURCE = "metro_osm"
ENDPOINT = "local extract"   # metro_osm.endpoint: "local extract: <the extract's file name>"
KINDS = ("subway", "light_rail", "monorail")
RRTS_ROUTE = re.compile(r"RapidX|Namo Bharat|RRTS|NCRTC", re.I)
RRTS_STATION = re.compile(r"RapidX|Namo Bharat|RRTS", re.I)
ROUTE_ROLES = ("", "forward", "backward", "route", "main")
STATION_MAX_M = 300
STATION_TAGS = ("railway", "station", "network", "operator", "ref", "wikidata", "start_date", "construction",
                "subway", "light_rail", "public_transport")


# ---------------------------------------------------------------------------
# the local extract, in the shape of an Overpass response
# ---------------------------------------------------------------------------

def wanted_relation(tags: dict, rid: int, ids: set[int] | frozenset = frozenset()) -> bool:
    """The Overpass query's relations: route subway | light_rail | monorail, an RRTS train route; and a relation the
    catalogue names by id, whatever its route tag."""
    return (tags.get("route") in KINDS or (tags.get("route") == "train" and bool(RRTS_ROUTE.search(tags.get("network") or "")))
            or rid in ids)


def wanted_way(tags: dict) -> bool:
    """The Overpass query's ways: metro works (railway=construction + construction=<kind>, construction:railway=<kind>)
    and proposals (railway=proposed + proposed=<kind>)."""
    return ((tags.get("railway") == "construction" and tags.get("construction") in KINDS)
            or tags.get("construction:railway") in KINDS
            or (tags.get("railway") == "proposed" and tags.get("proposed") in KINDS))


def wanted_station(tags: dict) -> bool:
    """The Overpass query's stations."""
    return ((tags.get("railway") == "station" and tags.get("station") in KINDS)
            or (tags.get("public_transport") == "station" and tags.get("subway") == "yes")
            or (tags.get("railway") == "station" and bool(RRTS_STATION.search(tags.get("network") or "")))
            or (tags.get("railway") == "construction" and tags.get("construction") == "station"))


def _geom(coords) -> list[dict]:
    return [{"lon": c[0], "lat": c[1]} for c in coords]


def _platform(tags: dict) -> bool:
    return tags.get("railway") == "platform" or tags.get("public_transport") == "platform"


def from_extract(scan: dict, ids: set[int] | frozenset = frozenset()) -> dict:
    """The adapter: a metro scan (corridor_osm.extract_metro) as an Overpass response {elements, osm3s}, holding what
    the Overpass query selected. A scan written before member roles were kept gives every member the role "" and
    drops platform ways (their role would have been "platform")."""
    ways = {w["id"]: w for w in scan.get("ways") or []}
    els: list[dict] = []
    for r in scan.get("relations") or []:
        t = r.get("tags") or {}
        if not wanted_relation(t, r["id"], ids):
            continue
        roles = r.get("roles")
        members = []
        for k, wid in enumerate(r.get("ways") or []):
            w = ways.get(wid)
            if not w or len(w.get("coords") or []) < 2:
                continue
            if roles is None and _platform(w.get("tags") or {}):
                continue
            members.append({"type": "way", "ref": wid, "role": roles[k] if roles is not None else "",
                            "geometry": _geom(w["coords"])})
        els.append({"type": "relation", "id": r["id"], "tags": t, "members": members})
    for w in scan.get("ways") or []:
        if wanted_way(w.get("tags") or {}) and len(w.get("coords") or []) >= 2:
            els.append({"type": "way", "id": w["id"], "tags": w["tags"], "geometry": _geom(w["coords"])})
    for s in scan.get("stations") or []:
        t = s.get("tags") or {}
        if wanted_station(t):
            kind, _, num = str(s["id"]).partition("/")
            els.append({"type": kind or "node", "id": int(num or kind), "lon": s["lon"], "lat": s["lat"], "tags": t})
    return {"elements": els, "osm3s": {"timestamp_osm_base": scan.get("osm_base")},
            "generator": f"{ENDPOINT}: {scan.get('source')}"}


def newest_scan() -> Path | None:
    from .. import corridor_osm
    found = sorted(corridor_osm.OSM_DIR.glob("metro-*.json.gz"), key=lambda p: p.stat().st_mtime)
    return found[-1] if found else None


def _rel(p: Path) -> str:
    try:
        return str(p.resolve().relative_to(config.REPO_ROOT))
    except ValueError:
        return str(p)


def read_extract(eng, path: Path | None = None, log=print) -> dict:
    """Read the newest metro scan on disk (or `path`) and record it in metro_osm: {status, detail, snapshot_id, scan}."""
    p = Path(path) if path else newest_scan()
    if p is None or not p.exists():
        return {"status": "skipped", "detail": "no metro scan of a local extract in data/osm/ (download the India "
                                               "extract by hand, then run `tracker corridors osm-metro <pbf>`)"}
    raw = p.read_bytes()
    data = gzip.decompress(raw) if p.suffix == ".gz" else raw
    scan = json.loads(data)
    sha = hashlib.sha256(data).hexdigest()
    base = scan.get("osm_base") or scan.get("made_at")
    rid = hashlib.sha256(f"{db.now_iso()}{sha}".encode()).hexdigest()[:32]
    n = {k: len(scan.get(k) or []) for k in ("ways", "relations", "stations")}
    with eng.begin() as conn:
        conn.execute(ms.metro_osm.insert().values(
            id=rid, fetched_at=db.now_iso(), endpoint=f"{ENDPOINT}: {scan.get('source')}", query_sha=None, sha256=sha,
            bytes=len(raw), path=_rel(p), osm_base=base, elements=sum(n.values()), status="ok",
            stats=db.dumps({"source": scan.get("source"), "made_at": scan.get("made_at"), **n})))
    log(f"[metro_osm] {p.name}: {n['relations']} relations, {n['ways']} ways, {n['stations']} stations, data as of {base}")
    return {"status": "works", "detail": f"local extract {scan.get('source')} (data as of {base})", "snapshot_id": rid,
            "scan": scan}


def latest_stored(eng) -> tuple[str | None, dict | None]:
    """The newest recorded copy (a metro scan, or an Overpass response stored before 10 December 2026), checked
    against its sha256."""
    with eng.connect() as conn:
        row = conn.execute(select(ms.metro_osm).where(ms.metro_osm.c.status == "ok")
                           .order_by(ms.metro_osm.c.fetched_at.desc()).limit(1)).first()
    if row is None or not row.path:
        return None, None
    p = Path(row.path)
    p = p if p.is_absolute() else config.REPO_ROOT / p
    if not p.exists():
        return None, None
    raw = p.read_bytes()
    data = gzip.decompress(raw) if p.suffix == ".gz" else raw
    if hashlib.sha256(data).hexdigest() != row.sha256:
        raise ValueError(f"stored OpenStreetMap copy {p} does not match its sha256")
    return row.id, json.loads(data)


def as_payload(stored: dict, ids: set[int] | frozenset = frozenset()) -> dict:
    """An Overpass response as it is; a metro scan through the adapter."""
    return stored if "elements" in stored else from_extract(stored, ids)


# ---------------------------------------------------------------------------
# parse + match
# ---------------------------------------------------------------------------

def _norm(s) -> str:
    return re.sub(r"[\s\-–—_]+", " ", str(s or "").lower()).strip()


def _way_lines(member) -> list:
    g = member.get("geometry") or []
    return [[p["lon"], p["lat"]] for p in g if p and "lon" in p]


def km_of(parts: list[list]) -> float:
    tot = 0.0
    for part in parts:
        for a, b in zip(part, part[1:]):
            tot += _hav(a, b)
    return tot / 1000


def _hav(a, b) -> float:
    lon1, lat1, lon2, lat2 = map(math.radians, (a[0], a[1], b[0], b[1]))
    h = math.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    return 2 * 6371000 * math.asin(min(1.0, math.sqrt(h)))


def match_relations(cat: mc.Catalogue, relations: list[dict]) -> dict[str, list[dict]]:
    """line id -> matched route relations (by explicit relation id, else network|ref from the catalogue)."""
    by_id = {r["id"]: r for r in relations}
    out: dict[str, list[dict]] = {}
    for l in cat.lines.values():
        rels = [by_id[i] for i in l.osm_ids if i in by_id]
        if not rels and l.osm:
            keys = {(_norm(k.split("|", 1)[0]), _norm(k.split("|", 1)[1])) for k in l.osm if "|" in k}
            for r in relations:
                t = r.get("tags") or {}
                k = (_norm(t.get("network")), _norm(t.get("ref")))
                if k in keys:
                    rels.append(r)
            # an explicit id list on another line claims those relations
        if rels:
            out[l.id] = rels
    claimed = {i for l in cat.lines.values() for i in l.osm_ids}
    for lid, rels in out.items():
        if not cat.lines[lid].osm_ids:
            out[lid] = [r for r in rels if r["id"] not in claimed]
    return {k: v for k, v in out.items() if v}


def _first_point(w: dict) -> tuple[float, float] | None:
    g = [p for p in (w.get("geometry") or []) if p and "lon" in p]
    return (g[0]["lon"], g[0]["lat"]) if g else None


def systems_at(cat: mc.Catalogue, w: dict) -> list[str]:
    """Systems whose `osm_bbox` (config/metro.toml) holds the way's first point."""
    p = _first_point(w)
    if p is None:
        return []
    return [s.key for s in cat.systems.values() if s.osm_bbox
            and s.osm_bbox[0] <= p[0] <= s.osm_bbox[2] and s.osm_bbox[1] <= p[1] <= s.osm_bbox[3]]


def match_construction(cat: mc.Catalogue, ways: list[dict], taken: set[str]) -> dict[str, list[dict]]:
    """line id -> construction ways whose tags name exactly one catalogue line of a system the tags name.
    A way inside a system's `osm_bbox` is read for that system only (GMRC builds a "Red Line" in two cities), and
    there a line's `osm_names` (exact way names) match as well as its aliases."""
    out: dict[str, list[dict]] = {}
    for w in ways:
        t = w.get("tags") or {}
        text = " ".join(str(t.get(k) or "") for k in ("name", "ref", "line", "network", "operator", "description",
                                                       "construction:name", "construction:ref", "route_name", "colour"))
        if not text.strip():
            continue
        here = systems_at(cat, w)
        systems = here or cat.systems_in_text(text) or [s.key for s in cat.systems.values()
                                                        if any(_norm(n) in _norm(text) for n in s.osm_networks)]
        if not systems:
            continue
        name = _norm(t.get("name"))
        cands = [l for l in cat.lines.values() if l.system in systems and (
            (here and name and name in {_norm(n) for n in l.osm_names}) or mc.line_mentioned(cat, l.id, text))]
        if len(cands) > 1 and here and name:  # an exact way name beats a looser alias hit
            exact = [l for l in cands if name in {_norm(n) for n in l.osm_names}]
            cands = exact if len(exact) == 1 else cands
        if len(cands) == 1 and cands[0].id not in taken:
            out.setdefault(cands[0].id, []).append(w)
    return out


def _is_station(t: dict) -> bool:
    return (t.get("railway") == "station" or t.get("public_transport") == "station"
            or (t.get("railway") == "construction" and t.get("construction") == "station"))


def _is_construction_way(t: dict) -> bool:
    """Ways of a line being built or (railway=proposed) planned: both give an approximate route only."""
    if _is_station(t):
        return False
    return t.get("railway") in ("construction", "proposed") or "construction:railway" in t


_ARROW = re.compile(r"\s*(?:→|⇒|[-–—]+>|=+>)\s*|\s+(?:to|[-–—])\s+", re.I)


def _ends(name: str | None) -> frozenset | None:
    """The two ends a route relation's name gives: 'Purple Line (Whitefield (Kadugodi) → Challaghatta)' -> {whitefield,
    challaghatta}; None when the name gives no two ends."""
    n = name or ""
    if "(" not in n or not n.rstrip().endswith(")"):
        return None
    inner = n[n.index("(") + 1: n.rstrip().rindex(")")]
    parts = [p for p in _ARROW.split(inner) if p.strip()]
    if len(parts) != 2:
        return None
    ends = frozenset(_norm(re.sub(r"\([^()]*\)", " ", p)) for p in parts)
    return ends if len(ends) == 2 and all(ends) else None


def _rel_ways(r: dict) -> list[dict]:
    return [m for m in r.get("members", []) if m.get("type") == "way" and m.get("role", "") in ROUTE_ROLES
            and len(_way_lines(m)) >= 2]


def route_km(rels: list[dict]) -> float | None:
    """A line's route length from its OSM route relations: one direction of each service, a branch adding only its own
    track. Relations are grouped by the two ends their names give ('Blue Line (Noida Electronic City → Dwarka Sector 21)'
    and its reverse are one service, 'Blue Line (Yamuna Bank → Vaishali)' another); each group's longest relation
    counts, less the ways an already counted group runs on. Names without two ends: the longest relation (one service).
    (Until 06-Dec-2026 only the longest relation counted: Delhi's Blue Line lost its Vaishali branch, the Green Line
    its Kirti Nagar branch.)"""
    groups: dict[object, list[dict]] = {}
    for r in rels:
        groups.setdefault(_ends((r.get("tags") or {}).get("name")), []).append(r)
    # a name written another way ('Green Line: Chennai Central → St. Thomas Mount' beside 'Green Line (St. Thomas Mount
    # → Chennai Central)') joins the service whose two ends it names
    for r in list(groups.get(None, [])):
        n = _norm((r.get("tags") or {}).get("name"))
        key = next((k for k in groups if k is not None and all(e in n for e in k)), None)
        if key is not None:
            groups[key].append(r)
            groups[None].remove(r)
    best = sorted(((max(((km_of([_way_lines(w) for w in _rel_ways(r)]), r) for r in g), key=lambda t: t[0]), g)
                   for g in groups.values() if g), key=lambda x: -x[0][0])
    if not best:
        return None
    total, counted = 0.0, set()
    for (km, r), g in best:
        own = [w for w in _rel_ways(r) if w["ref"] not in counted]
        total += km_of([_way_lines(w) for w in own])
        counted |= {w["ref"] for rr in g for w in _rel_ways(rr)}
    return total


def build(cat: mc.Catalogue, payload: dict) -> dict:
    """Parse one Overpass response: {geoms {line_id: {...}}, stations [...], stats}."""
    els = payload.get("elements", [])
    relations = [e for e in els if e["type"] == "relation"]
    ways = [e for e in els if e["type"] == "way" and _is_construction_way(e.get("tags") or {})]
    stations = [e for e in els if _is_station(e.get("tags") or {})]
    rel_match = match_relations(cat, relations)
    geoms: dict[str, dict] = {}
    for lid, rels in rel_match.items():
        seen, parts = set(), []
        for r in rels:
            for m in r.get("members", []):
                if m.get("type") != "way" or m.get("role", "") not in ROUTE_ROLES or m["ref"] in seen:
                    continue
                seen.add(m["ref"])
                pl = _way_lines(m)
                if len(pl) >= 2:
                    parts.append(pl)
        if parts:
            # length: one direction of each service the line runs (route_km), never both directions of one
            rel_km = route_km(rels)
            uc = all(re.search(r"\bu/?c\b|under construction|proposed", (r.get("tags") or {}).get("name", ""), re.I)
                     or (r.get("tags") or {}).get("state") in ("construction", "proposed") for r in rels)
            geoms[lid] = {"source": "osm_construction" if uc else "osm_route", "osm_ids": sorted(r["id"] for r in rels),
                          "parts": parts, "ways": len(seen), "rel_km": rel_km}
    # an extension whose OSM route relation is the through service (parent line + extension: Ahmedabad's "Yellow
    # Line" runs APMC - Mahatma Mandir) keeps only the ways its parent line's relations do not have
    for lid, g in geoms.items():
        parent = cat.lines[lid].parent
        if not parent or parent not in rel_match or lid not in rel_match:
            continue
        pways = {m["ref"] for r in rel_match[parent] for m in r.get("members", []) if m.get("type") == "way"}
        own_parts, own_ways, per_rel = [], set(), []
        for r in rel_match[lid]:
            rparts = []
            for m in r.get("members", []):
                if m.get("type") != "way" or m.get("role", "") not in ROUTE_ROLES or m["ref"] in pways:
                    continue
                pl = _way_lines(m)
                if len(pl) < 2:
                    continue
                rparts.append(pl)
                if m["ref"] not in own_ways:
                    own_ways.add(m["ref"])
                    own_parts.append(pl)
            per_rel.append(km_of(rparts))
        if own_parts and len(own_ways) < g["ways"]:
            g.update({"parts": own_parts, "ways": len(own_ways), "rel_km": max(per_rel, default=None),
                      "parent_ways_dropped": True})
    con = match_construction(cat, ways, set(geoms))
    for lid, ws in con.items():
        parts = [[[p["lon"], p["lat"]] for p in w.get("geometry") or [] if p] for w in ws]
        parts = [p for p in parts if len(p) >= 2]
        if parts:
            geoms[lid] = {"source": "osm_construction", "osm_ids": sorted(w["id"] for w in ws), "parts": parts,
                          "ways": len(ws)}
    out_geoms = {}
    for lid, g in geoms.items():
        raw = {"type": "MultiLineString", "coordinates": g["parts"]}
        simp = geo.simplify_lines(raw, geo.DETAIL_TOLERANCE, geo.DETAIL_DECIMALS)
        out_geoms[lid] = {"source": g["source"], "osm_ids": g["osm_ids"], "geometry": simp,
                          "length_km": round(g.get("rel_km") or km_of(g["parts"]), 2), "points": geo.count_points(simp),
                          "geom_sha": geo.geom_sha(raw), "ways": g["ways"]}
    st_rows = assign_stations(cat, stations, out_geoms)
    unmatched = sorted({(r.get("tags") or {}).get("name", "") for r in relations
                        if not any(r in v for v in rel_match.values())
                        and re.search(r"india|delhi|mumbai|bengal|chennai|kolkata|hyderabad|pune|metro",
                                      json.dumps(r.get("tags") or {}), re.I)})
    return {"geoms": out_geoms, "stations": st_rows,
            "stats": {"relations": len(relations), "construction_ways": len(ways), "stations_in": len(stations),
                      "lines_route": sum(1 for g in out_geoms.values() if g["source"] == "osm_route"),
                      "lines_construction": sum(1 for g in out_geoms.values() if g["source"] == "osm_construction"),
                      "stations_assigned": len(st_rows), "relations_unmatched": unmatched[:80]}}


def _dist_m(p, a, b) -> float:
    """Point-to-segment distance in metres (equirectangular, fine at city scale)."""
    k = math.cos(math.radians(p[1]))
    ax, ay = (a[0] - p[0]) * k, a[1] - p[1]
    bx, by = (b[0] - p[0]) * k, b[1] - p[1]
    dx, dy = bx - ax, by - ay
    L = dx * dx + dy * dy
    t = 0.0 if L == 0 else max(0.0, min(1.0, -(ax * dx + ay * dy) / L))
    x, y = ax + t * dx, ay + t * dy
    return math.hypot(x, y) * 111320


def assign_stations(cat: mc.Catalogue, stations: list[dict], geoms: dict[str, dict]) -> list[dict]:
    index = []
    for lid, g in geoms.items():
        bb = geo.bbox(g["geometry"], 5)
        if bb:
            index.append((lid, bb, geo.line_parts(g["geometry"])))
    out = []
    for s in stations:
        t = s.get("tags") or {}
        lon, lat = (s.get("lon"), s.get("lat")) if "lon" in s else ((s.get("center") or {}).get("lon"),
                                                                     (s.get("center") or {}).get("lat"))
        if lon is None or not t.get("name"):
            continue
        p = [lon, lat]
        near = []
        for lid, bb, parts in index:
            if not (bb[0] - 0.01 <= lon <= bb[2] + 0.01 and bb[1] - 0.01 <= lat <= bb[3] + 0.01):
                continue
            d = min((_dist_m(p, a, b) for part in parts for a, b in zip(part, part[1:])), default=1e9)
            if d <= STATION_MAX_M:
                near.append((d, lid))
        if not near:
            continue
        lines = sorted({lid for _, lid in near})
        sysk = cat.lines[min(near)[1]].system
        status = "construction" if t.get("railway") == "construction" or t.get("construction") == "station" else "open"
        out.append({"id": f"osm:{s['type']}/{s['id']}", "name": t.get("name:en") or t.get("name"),
                    "name_hi": t.get("name:hi"), "system": sysk, "lines": lines, "lon": round(lon, 6),
                    "lat": round(lat, 6), "status": status,
                    "tags": {k: t[k] for k in STATION_TAGS if k in t}})
    return out


def apply(eng, cat: mc.Catalogue, snapshot_id: str, built: dict) -> dict:
    """Store per-line geometry (metro_line_geoms) and stations (metro_stations) from one parsed response."""
    now = db.now_iso()
    with eng.begin() as conn:
        conn.execute(ms.metro_line_geoms.delete())
        for lid, g in built["geoms"].items():
            conn.execute(ms.metro_line_geoms.insert().values(
                line_id=lid, source=g["source"], osm_ids=db.dumps(g["osm_ids"]), geometry=geo.dumps(g["geometry"]),
                length_km=g["length_km"], points=g["points"], geom_sha=g["geom_sha"], snapshot_id=snapshot_id,
                updated_at=now))
        conn.execute(ms.metro_stations.delete())
        for s in built["stations"]:
            conn.execute(ms.metro_stations.insert().values(
                id=s["id"], name=s["name"], name_hi=s.get("name_hi"), system=s["system"], lines=db.dumps(s["lines"]),
                lon=s["lon"], lat=s["lat"], status=s["status"], snapshot_id=snapshot_id, tags=db.dumps(s["tags"])))
    return built["stats"]


def crawl(eng, run_id: str, cat: mc.Catalogue, opts: dict, log=print) -> dict:
    """The newest metro scan on disk (no request); `offline`, or no scan on disk: the newest recorded copy again."""
    ids = {i for l in cat.lines.values() for i in l.osm_ids}
    res = {"status": "skipped", "detail": "offline"} if opts.get("offline") else read_extract(eng, log=log)
    if res["status"] == "works":
        payload, sid = from_extract(res["scan"], ids), res["snapshot_id"]
    else:
        sid, stored = latest_stored(eng)
        if stored is None:
            return {"status": "skipped", "detail": res["detail"] + "; no recorded copy either"}
        payload = as_payload(stored, ids)
        res = {"status": "works", "detail": ("re-parsed the newest recorded copy" if opts.get("offline") else
                                             res["detail"] + "; kept the newest recorded copy")}
    stats = apply(eng, cat, sid, build(cat, payload))
    return {"status": res["status"], "detail": res["detail"] + f"; {stats['lines_route']} lines from route relations, "
            f"{stats['lines_construction']} from construction ways, {stats['stations_assigned']} stations",
            "counts": {k: v for k, v in stats.items() if isinstance(v, int)}, "stats": stats}
