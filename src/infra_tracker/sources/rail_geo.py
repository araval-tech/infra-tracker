"""Rail geometry from OpenStreetMap (© OpenStreetMap contributors, ODbL) — lines and stations only, never boundaries.

Overpass: overpass-api.de's robots.txt disallows /api/, so the main instance is not used; queries go to the public
instance at overpass.kumi.systems (robots.txt: 404 = allowed), a handful of scoped queries, each cached: the response
is kept in the raw store (data/raw/rail_osm/<date>/<sha256>.json + a `fetches` row) and re-used for CACHE_DAYS days.

  stations   every railway=station / halt node in a box around India (name, name:en, railway:ref = station code);
             points outside India are dropped by point-in-polygon on NHAI's state boundaries (never OSM's)
  corridors  ways for the Mumbai–Ahmedabad HSR (box around the corridor, name / highspeed tags), the Western and
             Eastern DFC (name / operator tags) and the Udhampur–Srinagar–Baramulla line (route relation)

Per project:
  exact        a corridor matched by tags above (flagships only): drawn from OSM, `approximate: false`
  approximate  otherwise, a straight polyline through the stations named in the project name ('A – B – C'), only
               when every station is found inside the project's states and the straight-line distance between the
               ends is consistent with the published length (0.35–1.05 × km + 5 km). `approximate: true`, method
               `station_line`. No alignment is ever invented beyond that; projects that fail the checks get none.
"""

from __future__ import annotations

import json
import math
import re
from datetime import datetime, timedelta, timezone
from urllib.parse import quote

from sqlalchemy import select

from .. import config, db, geo, plain
from ..http import FetchError, RobotsDisallowed
from . import rail_common as rc

SOURCE = "rail_osm"
# public instances whose robots.txt allows /api/ (both 404 = allowed), tried in order; overpass-api.de disallows /api/
INSTANCES = (("overpass.openstreetmap.fr", "https://overpass.openstreetmap.fr/api/interpreter"),
             ("overpass.kumi.systems", "https://overpass.kumi.systems/api/interpreter"))
OVERPASS = INSTANCES[0][1]
HOST = INSTANCES[0][0]
CACHE_DAYS = 30
INDIA_BOX = (6.0, 68.0, 37.5, 97.6)  # S, W, N, E
LICENCE = "ODbL 1.0"
ATTRIBUTION = "© OpenStreetMap contributors"

Q_STATIONS = ('[out:json][timeout:300];(node["railway"~"^(station|halt)$"]({s},{w},{n},{e}););'
              'out body qt;')
Q_HSR = ('[out:json][timeout:180];(way["railway"~"^(construction|proposed|rail)$"]["highspeed"="yes"]({bbox});'
         'way["railway"~"^(construction|proposed|rail)$"]["name"~"high.?speed|bullet|MAHSR|shinkansen",i]({bbox});'
         'way["construction:railway"]["name"~"high.?speed|bullet|MAHSR",i]({bbox}););out geom qt;')
Q_DFC = ('[out:json][timeout:180];(way["railway"]["name"~"dedicated freight corridor|DFC",i]({bbox});'
         'way["railway"]["operator"~"dedicated freight corridor|DFCCIL",i]({bbox}););out geom qt;')
# north of Udhampur the USBRL is the only railway, so every railway=rail way in its box is the corridor
Q_USBRL = '[out:json][timeout:120];(way["railway"="rail"]({bbox}););out geom qt;'


# ---------------------------------------------------------------------------
# cached Overpass
# ---------------------------------------------------------------------------

def _query_url(q: str, endpoint: str = OVERPASS) -> str:
    return f"{endpoint}?data={quote(q, safe='')}"


def cached(engine, q: str) -> dict | None:
    """The newest stored response for this exact query (any instance), if younger than CACHE_DAYS."""
    cutoff = (datetime.now(timezone.utc) - timedelta(days=CACHE_DAYS)).isoformat()
    urls = [_query_url(q, ep) for _, ep in INSTANCES]
    with engine.connect() as conn:
        r = conn.execute(select(db.fetches.c.path, db.fetches.c.sha256, db.fetches.c.fetched_at).where(
            db.fetches.c.source == SOURCE, db.fetches.c.url.in_(urls), db.fetches.c.status == 200,
            db.fetches.c.fetched_at >= cutoff).order_by(db.fetches.c.fetched_at.desc())).first()
    if r is None or not r.path:
        return None
    p = config.REPO_ROOT / r.path
    if not p.exists():
        return None
    try:
        return {"payload": json.loads(p.read_bytes()), "sha256": r.sha256, "fetched_at": r.fetched_at, "path": r.path}
    except ValueError:
        return None


_DOWN: dict[str, str] = {}  # instance -> reason, for the rest of this process once a request failed


def overpass(engine, q: str, run_id: str | None = None, *, offline: bool = False, log=print) -> dict | None:
    hit = cached(engine, q)
    if hit or offline:
        return hit
    for host, endpoint in INSTANCES:
        if host in _DOWN:
            continue
        try:
            with rc.polite_client(SOURCE, run_id, engine, hosts=(host,), timeout=200, max_retries=0) as client:
                f = client.get(_query_url(q, endpoint), ext="json")
        except RobotsDisallowed:
            _DOWN[host] = "robots.txt"
            log(f"[rail_osm] robots.txt disallows {host}")
            continue
        except FetchError as exc:
            _DOWN[host] = str(exc)[:120]
            log(f"[rail_osm] {host}: query failed ({str(exc)[:80]}); not retried this run")
            continue
        try:
            payload = json.loads(f.content)
        except ValueError:
            continue
        if payload.get("remark") and not payload.get("elements"):  # Overpass timeout / runtime error inside a 200
            log(f"[rail_osm] {host}: {str(payload['remark'])[:100]}")
            continue
        return {"payload": payload, "sha256": f.sha256, "fetched_at": db.now_iso(), "path": f.path, "instance": host}
    return None


# ---------------------------------------------------------------------------
# stations
# ---------------------------------------------------------------------------

_SUFFIX = re.compile(r"\b(?:junction|jn|jct|road|rd|cantt|cantonment|city|town|halt|terminus|terminal|central|"
                     r"railway station|station|ph|h)\b\.?", re.I)


_CITY_SPELLING = {"bengaluru": "bangalore", "mysuru": "mysore", "nashik": "nasik"}


def norm_station(name: str) -> str:
    s = rc.ascii_fold(name or "").lower()
    s = re.sub(r"\([^)]*\)", " ", s)
    s = _SUFFIX.sub(" ", s)
    s = re.sub(r"[^a-z]", "", s)
    return _CITY_SPELLING.get(s, s)  # one key for a city's old and new spelling ("Bengaluru" = "Bangalore")


def station_index(payload: dict, states_index) -> dict[str, list[dict]]:
    """norm name -> [{id, name, lat, lon, ref, state}] for station nodes inside India (NHAI state polygons)."""
    idx: dict[str, list[dict]] = {}
    for el in (payload or {}).get("elements", []):
        if el.get("type") != "node":
            continue
        tags = el.get("tags") or {}
        names = {tags.get("name:en"), tags.get("name"), tags.get("alt_name"), tags.get("old_name"), tags.get("official_name")}
        names = {n for n in names if n and re.search(r"[A-Za-z]", n)}
        if not names:
            continue
        pt = [el["lon"], el["lat"]]
        st = states_index.lookup(pt) if states_index else None
        if states_index and st is None:
            continue
        rec = {"id": el["id"], "name": tags.get("name:en") or tags.get("name"), "lat": el["lat"], "lon": el["lon"],
               "ref": tags.get("railway:ref") or tags.get("ref"), "state": st, "kind": tags.get("railway")}
        for n in names:
            for part in re.split(r"\s*[;/]\s*", n):
                k = norm_station(part)
                if len(k) >= 3:
                    idx.setdefault(k, []).append(rec)
    return idx


def geonames_station_index(states_index, dest=None) -> dict[str, list[dict]]:
    """Station index from the GeoNames India dump already stored by `tracker places-fetch` (CC BY 4.0, sha256 in
    data/originals/geonames): railway stations (RSTN), plus towns (PPL*) as a weaker fallback for end points that
    are named after a town rather than a station. Never downloads."""
    import io
    import zipfile
    from .. import places
    path = (dest or places.ORIGINALS) / "IN.zip"
    if not path.exists():
        return {}
    idx: dict[str, list[dict]] = {}
    with zipfile.ZipFile(path) as z, z.open("IN.txt") as fh:
        for line in io.TextIOWrapper(fh, encoding="utf-8"):
            p = line.rstrip("\n").split("\t")
            if len(p) < 15:
                continue
            code = p[7]
            if code == "RSTN":
                kind = "station"
            elif code in ("PPLC", "PPLA", "PPLA2", "PPLA3", "PPL") and int(p[14] or 0) >= 5000:
                kind = "town"
            else:
                continue
            pt = [float(p[5]), float(p[4])]
            st = states_index.lookup(pt) if states_index else None
            if states_index and st is None:
                continue
            rec = {"id": int(p[0]), "name": p[2] or p[1], "lat": pt[1], "lon": pt[0], "ref": None, "state": st,
                   "kind": kind, "source": "geonames"}
            names = {p[1], p[2], *[a for a in (p[3] or "").split(",") if a and re.search(r"[A-Za-z]", a)][:12]}
            for n in names:
                k = norm_station(re.sub(r"(?i)\brail(?:road|way)? station\b", "", n))
                if len(k) >= 3:
                    idx.setdefault(k, []).append(rec)
    return idx


def haversine_km(a, b) -> float:
    lon1, lat1, lon2, lat2 = map(math.radians, (a[0], a[1], b[0], b[1]))
    h = math.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    return 2 * 6371.0 * math.asin(math.sqrt(h))


def approximate_line(row: dict, idx: dict, states_index, places: list[str] | None = None,
                     max_km: float = 400) -> dict | None:
    """Polyline through the stations named in the project name (or `places`), or None when any check fails.
    Without a published length the ends may be at most `max_km` apart (straight line): 400 km for a name read from
    a table, more for a corridor whose end cities are configured (the HSR corridors)."""
    toks = places or rc.place_tokens(row.get("name") or "")
    if len(toks) < 2:
        return None
    states = set(row.get("states") or [])
    cands = []
    for t in toks:
        k = norm_station(t)
        found = [s for s in idx.get(k, []) if not states or s["state"] in states]
        if not found:
            cands.append(None)
            continue
        # prefer stations, then halts, then towns; one candidate per distinct place (within 3 km = the same place)
        found.sort(key=lambda s: ({"station": 0, "halt": 1}.get(s["kind"], 2), str(s["id"])))
        uniq = []
        for s in found:
            if all(haversine_km([s["lon"], s["lat"]], [u["lon"], u["lat"]]) > 3 for u in uniq):
                uniq.append(s)
        cands.append(uniq[:4])
    if cands[0] is None or cands[-1] is None:
        return None
    km = row.get("length_km")
    best = None
    for a in cands[0]:
        for b in cands[-1]:
            d = haversine_km([a["lon"], a["lat"]], [b["lon"], b["lat"]])
            if d < 1:
                continue
            if km:
                if not (0.35 * km <= d <= 1.05 * km + 5):
                    continue
                score = abs(d - 0.8 * km)
            else:
                if d > max_km:
                    continue
                score = d
            if best is None or score < best[0]:
                best = (score, a, b, d)
    if best is None:
        return None
    _, a, b, d = best
    pts = [a]
    for c in cands[1:-1]:
        if not c:
            continue
        # a via station must lie roughly between the ends
        via = min(c, key=lambda s: haversine_km([s["lon"], s["lat"]], [a["lon"], a["lat"]]) +
                  haversine_km([s["lon"], s["lat"]], [b["lon"], b["lat"]]))
        detour = haversine_km([via["lon"], via["lat"]], [a["lon"], a["lat"]]) + haversine_km([via["lon"], via["lat"]], [b["lon"], b["lat"]])
        if detour <= 1.6 * d + 10 and via["id"] not in (a["id"], b["id"]):
            pts.append(via)
    pts.append(b)
    if len(pts) > 2:  # order the via points along the line from a to b
        mid = sorted(pts[1:-1], key=lambda s: haversine_km([s["lon"], s["lat"]], [a["lon"], a["lat"]]))
        pts = [a, *mid, b]
    coords = [[round(s["lon"], 5), round(s["lat"], 5)] for s in pts]
    gn = all(s.get("source") == "geonames" for s in pts)
    mixed = not gn and any(s.get("source") == "geonames" for s in pts)
    return {"geometry": {"type": "LineString", "coordinates": coords}, "approximate": True, "method": "station_line",
            "source": "GeoNames (stations and towns)" if gn else (
                "OpenStreetMap (stations) and GeoNames (towns)" if mixed else "OpenStreetMap (stations)"),
            "licence": "CC BY 4.0" if gn else (f"{LICENCE}; CC BY 4.0" if mixed else LICENCE),
            "stations": [{"name": s["name"], "id": s["id"], "kind": s["kind"], "ref": s.get("ref"),
                          "source": s.get("source", "osm")} for s in pts],
            "straight_km": round(d, 1),
            "note": plain.t("geo.note.rail_stations")}


# ---------------------------------------------------------------------------
# corridors
# ---------------------------------------------------------------------------

def _line_parts(points: list) -> list[list]:
    """Overpass `out geom` gives null for nodes it cannot place: split the way there."""
    out, cur = [], []
    for p in points or []:
        if p and p.get("lon") is not None and p.get("lat") is not None:
            cur.append([p["lon"], p["lat"]])
        elif cur:
            out.append(cur)
            cur = []
    if cur:
        out.append(cur)
    return [c for c in out if len(c) >= 2]


def _ways_geometry(payload: dict) -> dict | None:
    parts = []
    for el in (payload or {}).get("elements", []):
        if el.get("type") == "way" and el.get("geometry"):
            parts.extend(_line_parts(el["geometry"]))
        elif el.get("type") == "relation":
            for m in el.get("members") or []:
                if m.get("type") == "way" and m.get("geometry") and m.get("role") in ("", None, "route", "forward", "backward"):
                    parts.extend(_line_parts(m["geometry"]))
    if not parts:
        return None
    return {"type": "MultiLineString", "coordinates": parts}


def _corridor(engine, q: str, run_id, offline, log, name_filter=None) -> tuple[dict | None, dict | None]:
    res = overpass(engine, q, run_id, offline=offline, log=log)
    if not res:
        return None, None
    payload = res["payload"]
    if name_filter:
        payload = {"elements": [e for e in payload.get("elements", []) if name_filter(e.get("tags") or {})]}
    g = _ways_geometry(payload)
    meta = {"sha256": res["sha256"], "fetched_at": res["fetched_at"], "path": res["path"],
            "elements": len(payload.get("elements", []))}
    return g, meta


def geometries(engine, rows: dict[str, dict], cfg: dict, *, run_id: str | None = None, offline: bool | None = None,
               log=print) -> dict[str, dict]:
    """rid -> {geometry (display), approximate, method, source, licence, stations | osm, sha, points, centroid, bbox}."""
    from .nhai_datalake import load_snapshot, state_name
    offline = bool(cfg.get("osm", {}).get("offline")) if offline is None else offline
    with engine.connect() as conn:
        states_payload = load_snapshot(conn, "tbl_india_state_boundary")
    states_index = geo.AreaIndex([(state_name(f.get("properties") or {}), f.get("geometry"))
                                  for f in (states_payload or {}).get("features", [])]) if states_payload else None
    s, w, n, e = INDIA_BOX
    out: dict[str, dict] = {}
    st = overpass(engine, Q_STATIONS.format(s=s, w=w, n=n, e=e), run_id, offline=offline, log=log)
    idx = station_index(st["payload"], states_index) if st else {}
    station_source = "osm" if idx else "geonames"
    if not idx:  # Overpass unavailable: the GeoNames station list stored by `tracker places-fetch`
        idx = geonames_station_index(states_index)
    # flagship corridors
    flags = {f["key"]: f for f in cfg.get("flagship", [])}
    corridor_q = {}
    for key, f in flags.items():
        if key.startswith("hsr:") and f.get("osm_bbox"):
            b = f["osm_bbox"]
            corridor_q[key] = (Q_HSR.format(bbox=f"{b[0]},{b[1]},{b[2]},{b[3]}"), None)
        elif key.startswith("dfc:") and f.get("osm_bbox"):
            b = f["osm_bbox"]
            pat = re.compile(f.get("osm_name_re") or "(?!x)x")
            corridor_q[key] = (Q_DFC.format(bbox=f"{b[0]},{b[1]},{b[2]},{b[3]}"),
                               lambda tags, pat=pat: bool(pat.search(" ".join(str(v) for v in tags.values()))))
        elif "usbrl" in key and f.get("osm_bbox"):
            b = f["osm_bbox"]
            corridor_q[key] = (Q_USBRL.format(bbox=f"{b[0]},{b[1]},{b[2]},{b[3]}"), None)
    for key, (q, flt) in corridor_q.items():
        if key not in rows:
            continue
        g, meta = _corridor(engine, q, run_id, offline, log, flt)
        if g:
            out[key] = _finish(g, {"approximate": False, "method": "osm_ways", "source": "OpenStreetMap", "licence": LICENCE,
                                   "osm": meta, "note": plain.t("geo.note.osm_route")})
    city_idx = None  # OSM stations, plus GeoNames towns for a city OSM has no station named after (Hyderabad)
    for rid, row in rows.items():
        if rid in out:
            continue
        f = flags.get(row.get("flagship") or "")
        if f and f.get("stations"):
            use = idx
            if not f.get("progress_sentences", True):
                if city_idx is None:
                    city_idx = {**geonames_station_index(states_index), **idx} if station_source == "osm" else idx
                use = city_idx
            g = approximate_line({**row, "length_km": row.get("length_km")}, use, states_index,
                                 places=[rc.place_tokens(x)[0] if rc.place_tokens(x) else x.lower() for x in f["stations"]],
                                 max_km=400 if f.get("progress_sentences", True) else 2500)
            if g and not f.get("progress_sentences", True):
                g["note"] = plain.t("geo.note.rail_corridor_places")
            if g:
                out[rid] = _finish(g["geometry"], {k: v for k, v in g.items() if k != "geometry"})
            continue
        if row.get("flagship"):
            continue
        g = approximate_line(row, idx, states_index) if idx else None
        if g:
            out[rid] = _finish(g["geometry"], {k: v for k, v in g.items() if k != "geometry"})
    log(f"[rail_osm] {station_source} stations indexed: {sum(len(v) for v in idx.values())}; geometry for {len(out)} of {len(rows)} projects "
        f"({sum(1 for v in out.values() if not v['approximate'])} OSM corridors, "
        f"{sum(1 for v in out.values() if v['approximate'])} approximate)")
    return out


def _finish(geom: dict, meta: dict) -> dict:
    raw_points = geo.count_points(geom)
    simp = geo.simplify_lines(geom, geo.DETAIL_TOLERANCE, geo.DETAIL_DECIMALS) if not meta.get("approximate") else geom
    mid = geo.line_midpoint(simp) if simp else None
    return {**meta, "geometry": simp, "points_raw": raw_points, "points": geo.count_points(simp),
            "sha": geo.geom_sha(geom), "centroid": mid, "bbox": geo.bbox(simp) if simp else None}
