"""Metro / RRTS geometry and stations from OpenStreetMap (Overpass API). Data © OpenStreetMap contributors, ODbL.

One query (route relations subway | light_rail | monorail, the RRTS train routes, ways tagged as metro under
construction, and stations), one at a time, with a server-side timeout, cached: the original response is stored
in the raw store (gzip; sha256 of the uncompressed bytes) and recorded in `metro_osm`; `--offline` re-parses the
newest stored response without any request. Nothing else is taken from OSM: never boundaries, never facts. A line
with no OSM geometry gets none (the export says "no route"); one drawn only from construction ways, or whose
geometry length is far from its official length, is marked "route approximate". No line is ever invented.

Endpoint: overpass.openstreetmap.fr (robots.txt: none, i.e. allowed). overpass-api.de and its mirrors disallow
/api/ for all user agents in robots.txt, so they are not used.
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
from ..http import Blocked, FetchError, RobotsDisallowed
from . import metro_catalogue as mc
from . import metro_store as ms

SOURCE = "metro_osm"
ENDPOINT = "https://overpass.openstreetmap.fr/api/interpreter"
BBOX = "6.5,68.0,37.2,97.5"  # a box around India (query filter only; neighbours' lines are dropped by matching)
QUERY = f"""[out:json][timeout:600][maxsize:1073741824];
(
  relation["route"~"^(subway|light_rail|monorail)$"]({BBOX});
  relation["route"="train"]["network"~"RapidX|Namo Bharat|RRTS|NCRTC",i]({BBOX});
);
out geom;
(
  way["railway"="construction"]["construction"~"^(subway|light_rail|monorail)$"]({BBOX});
  way["construction:railway"~"^(subway|light_rail|monorail)$"]({BBOX});
  way["railway"="proposed"]["proposed"~"^(subway|light_rail|monorail)$"]({BBOX});
);
out tags geom;
(
  nwr["railway"="station"]["station"~"^(subway|light_rail|monorail)$"]({BBOX});
  nwr["public_transport"="station"]["subway"="yes"]({BBOX});
  nwr["railway"="station"]["network"~"RapidX|Namo Bharat|RRTS",i]({BBOX});
  nwr["railway"="construction"]["construction"="station"]({BBOX});
);
out tags center;
"""
ROUTE_ROLES = ("", "forward", "backward", "route", "main")
STATION_MAX_M = 300
STATION_TAGS = ("railway", "station", "network", "operator", "ref", "wikidata", "start_date", "construction",
                "subway", "light_rail", "public_transport")


# ---------------------------------------------------------------------------
# fetch
# ---------------------------------------------------------------------------

def fetch(eng, run_id: str, log=print) -> dict:
    """One Overpass request; the original response goes to the raw store (gzip) with its sha256."""
    qsha = hashlib.sha256(QUERY.encode()).hexdigest()
    with ms.client(SOURCE, run_id, eng, timeout=700.0, max_retries=1, store=False) as c:
        try:
            f = c.post(ENDPOINT, data={"data": QUERY})
        except (RobotsDisallowed, Blocked) as exc:
            _record(eng, None, qsha, None, "error", {"error": str(exc)[:300]})
            return {"status": "blocked", "detail": str(exc)}
        except FetchError as exc:
            _record(eng, None, qsha, None, "error", {"error": str(exc)[:300]})
            return {"status": "unreachable", "detail": str(exc)}
        stored = c.store_content(f.url, f.content, status=f.status, content_type=f.content_type, method="POST",
                                 ext="json", compress=True, engine=eng)
    try:
        payload = json.loads(f.content)
    except ValueError:
        _record(eng, stored, qsha, None, "error", {"error": "response is not JSON"})
        return {"status": "error", "detail": "Overpass response is not JSON (likely a timeout or rate-limit page)"}
    base = (payload.get("osm3s") or {}).get("timestamp_osm_base")
    _record(eng, stored, qsha, payload, "ok", {"remark": payload.get("remark")}, base)
    log(f"[metro_osm] {len(payload.get('elements', []))} elements, {len(f.content):,} bytes, data as of {base}")
    return {"status": "works", "detail": f"{len(payload.get('elements', []))} OSM elements (data as of {base})",
            "snapshot_id": stored.id, "payload": payload}


def _record(eng, stored, qsha, payload, status, stats, base=None):
    with eng.begin() as conn:
        conn.execute(ms.metro_osm.insert().values(
            id=stored.id if stored else hashlib.sha256(f"{db.now_iso()}{qsha}".encode()).hexdigest()[:32],
            fetched_at=db.now_iso(), endpoint=ENDPOINT, query_sha=qsha, sha256=stored.sha256 if stored else None,
            bytes=len(stored.content) if stored else 0, path=stored.path if stored else None, osm_base=base,
            elements=len((payload or {}).get("elements", [])), status=status, stats=db.dumps(stats)))


def latest_stored(eng) -> tuple[str | None, dict | None]:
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
        raise ValueError(f"stored Overpass response {p} does not match its sha256")
    return row.id, json.loads(data)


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
    if opts.get("offline"):
        sid, payload = latest_stored(eng)
        if payload is None:
            return {"status": "skipped", "detail": "no stored Overpass response (run without --offline once)"}
        res = {"status": "works", "detail": "re-parsed the stored Overpass response", "snapshot_id": sid,
               "payload": payload}
    else:
        res = fetch(eng, run_id, log=log)
        if res["status"] != "works":
            sid, payload = latest_stored(eng)
            if payload is None:
                return res
            res = {**res, "detail": res["detail"] + "; kept the previous response", "snapshot_id": sid,
                   "payload": payload}
    stats = apply(eng, cat, res["snapshot_id"], build(cat, res["payload"]))
    return {"status": res["status"], "detail": res["detail"] + f"; {stats['lines_route']} lines from route relations, "
            f"{stats['lines_construction']} from construction ways, {stats['stations_assigned']} stations",
            "counts": {k: v for k, v in stats.items() if isinstance(v, int)}, "stats": stats}
