"""State-expressway geometry from OpenStreetMap (© OpenStreetMap contributors, ODbL 1.0), roads only.

Overpass: overpass.openstreetmap.fr only (overpass-api.de's robots.txt disallows /api/). One small query per
expressway that has an `osm` name pattern: ways tagged highway=motorway|trunk, highway=construction with
construction=motorway|trunk, or highway=proposed, whose name matches the pattern, inside the bounding box of the expressway's states (NHAI's state polygons; `osm_bbox` in the config
overrides it). Slip roads (`*_link`) are never queried. Each response is cached in the raw store (source sx_osm,
sha256) and reused for settings.osm_cache_days.

Per expressway:
  exact        OSM ways matched by name: drawn from OSM, `approximate: false`; `osm_status` says whether the ways are
               mapped as built, under construction or proposed (a map note only, never the project's status)
  approximate  otherwise, a straight polyline through the configured `route_places` (GeoNames towns, CC BY 4.0, as
               stored by `tracker places-fetch`), only when every place is found in the expressway's states and the
               end-to-end distance fits the published length; `approximate: true`, method `place_line`
  none         neither: no line is drawn. Packages are not drawn separately.
"""

from __future__ import annotations

import json
import re
from datetime import datetime, timedelta, timezone
from urllib.parse import quote

from sqlalchemy import select

from .. import config, db, geo, plain
from ..http import FetchError, RobotsDisallowed
from . import state_expressway_common as sc

HOST = "overpass.openstreetmap.fr"
ENDPOINT = "https://overpass.openstreetmap.fr/api/interpreter"
LICENCE = "ODbL 1.0"
ATTRIBUTION = "© OpenStreetMap contributors"
# `name` only: a key-regex filter ([~"^(name|alt_name)$"~…]) makes Overpass scan every way in the box and times out
Q = ('[out:json][timeout:180];('
     'way["highway"~"^(motorway|trunk)$"]["name"~"{pat}",i]({bbox});'
     'way["highway"="construction"]["construction"~"^(motorway|trunk)$"]["name"~"{pat}",i]({bbox});'
     'way["highway"="proposed"]["name"~"{pat}",i]({bbox});'
     ');out geom qt;')


def query_for(pattern: str, bbox: list[float]) -> str:
    s, w, n, e = bbox
    pat = pattern.replace('"', "")
    return Q.format(pat=pat, bbox=f"{s:.3f},{w:.3f},{n:.3f},{e:.3f}")


def _url(q: str) -> str:
    return f"{ENDPOINT}?data={quote(q, safe='')}"


def cached(engine, q: str, days: int) -> dict | None:
    cutoff = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
    with engine.connect() as conn:
        r = conn.execute(select(db.fetches.c.path, db.fetches.c.sha256, db.fetches.c.fetched_at).where(
            db.fetches.c.source == sc.SRC_OSM, db.fetches.c.url == _url(q), db.fetches.c.status == 200,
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


_DOWN: dict[str, str] = {}


def overpass(engine, q: str, run_id: str | None, *, days: int = 30, offline: bool = False, log=print) -> dict | None:
    hit = cached(engine, q, days)
    if hit or offline or HOST in _DOWN:
        return hit
    try:
        with sc.polite_client(sc.SRC_OSM, run_id, engine, hosts=(HOST,), timeout=200, max_retries=1) as client:
            f = client.get(_url(q), ext="json")
    except RobotsDisallowed:
        _DOWN[HOST] = "robots.txt"
        log(f"[sx/osm] robots.txt disallows {HOST}")
        return None
    except FetchError as exc:
        _DOWN[HOST] = str(exc)[:120]
        log(f"[sx/osm] {HOST}: {str(exc)[:100]}; not retried this run")
        return None
    try:
        payload = json.loads(f.content)
    except ValueError:
        return None
    if payload.get("remark") and not payload.get("elements"):
        log(f"[sx/osm] {str(payload['remark'])[:100]}")
        return None
    return {"payload": payload, "sha256": f.sha256, "fetched_at": db.now_iso(), "path": f.path}


def _parts(points) -> list[list]:
    out, cur = [], []
    for p in points or []:
        if p and p.get("lon") is not None:
            cur.append([p["lon"], p["lat"]])
        elif cur:
            out.append(cur)
            cur = []
    if cur:
        out.append(cur)
    return [c for c in out if len(c) >= 2]


def ways_geometry(payload: dict, pattern: str, exclude: str | None = None) -> tuple[dict | None, dict]:
    """MultiLineString of the matching ways (minus names matching `exclude`) + {ways, km, status counts}."""
    pat = re.compile(pattern, re.I)
    neg = re.compile(exclude, re.I) if exclude else None
    parts, status, km = [], {"built": 0, "construction": 0, "proposed": 0}, 0.0
    for el in (payload or {}).get("elements", []):
        if el.get("type") != "way" or not el.get("geometry"):
            continue
        tags = el.get("tags") or {}
        hw = tags.get("highway") or ""
        if hw.endswith("_link"):
            continue
        names = " | ".join(str(tags.get(k) or "") for k in ("name", "name:en", "alt_name", "official_name", "old_name"))
        if not pat.search(names) or (neg and neg.search(names)):
            continue
        ps = _parts(el["geometry"])
        parts.extend(ps)
        status["construction" if hw == "construction" else "proposed" if hw == "proposed" else "built"] += 1
        km += sum(_km(p) for p in ps)
    if not parts:
        return None, {"ways": 0}
    return {"type": "MultiLineString", "coordinates": parts}, {"ways": sum(status.values()), "km": round(km, 1), **status}


def _km(line: list) -> float:
    from .rail_geo import haversine_km
    return sum(haversine_km(a, b) for a, b in zip(line, line[1:]))


def state_bboxes(engine) -> tuple[dict[str, list[float]], object]:
    from .nhai_datalake import load_snapshot, state_name
    with engine.connect() as conn:
        payload = load_snapshot(conn, "tbl_india_state_boundary")
    out, areas = {}, []
    for f in (payload or {}).get("features", []):
        name = state_name(f.get("properties") or {})
        bb = geo.bbox(f.get("geometry"), 3)
        if name and bb:
            out[name] = [bb[1], bb[0], bb[3], bb[2]]  # S, W, N, E
            areas.append((name, f.get("geometry")))
    return out, (geo.AreaIndex(areas) if areas else None)


def _finish(geom: dict, meta: dict) -> dict:
    raw = geo.count_points(geom)
    simp = geo.simplify_lines(geom, geo.DETAIL_TOLERANCE, geo.DETAIL_DECIMALS) if not meta.get("approximate") else geom
    return {**meta, "geometry": simp, "points_raw": raw, "points": geo.count_points(simp), "sha": geo.geom_sha(geom),
            "centroid": geo.line_midpoint(simp) if simp else None, "bbox": geo.bbox(simp) if simp else None}


def geometries(engine, rows: dict[str, dict], cfg: dict, *, run_id: str | None = None, offline: bool = False,
               log=print) -> dict[str, dict]:
    """rid -> {geometry, approximate, method, source, licence, osm, osm_status, points, centroid, bbox}."""
    from .rail_geo import approximate_line, geonames_station_index
    st = sc.settings(cfg)
    days = int(st.get("osm_cache_days", 30))
    boxes, states_index = state_bboxes(engine)
    by_rid = {sc.registry_id(e["agency"], e["id"]): e for e in sc.expressways(cfg)}
    out: dict[str, dict] = {}
    idx = None
    for rid, row in rows.items():
        e = by_rid.get(rid)
        if e is None or row.get("kind") != "expressway":
            continue
        if e.get("osm"):
            bb = e.get("osm_bbox")
            if not bb:
                bxs = [boxes[s] for s in e.get("states") or [] if s in boxes]
                bb = [min(b[0] for b in bxs), min(b[1] for b in bxs), max(b[2] for b in bxs), max(b[3] for b in bxs)] if bxs else None
            if bb:
                res = overpass(engine, query_for(e["osm"], bb), run_id, days=days, offline=offline, log=log)
                if res:
                    g, m = ways_geometry(res["payload"], e["osm"], e.get("osm_not"))
                    if g:
                        built = m.get("built", 0)
                        osm_status = "built" if built >= max(m.get("construction", 0), m.get("proposed", 0)) else (
                            "construction" if m.get("construction", 0) >= m.get("proposed", 0) else "proposed")
                        out[rid] = _finish(g, {"approximate": False, "method": "osm_ways", "source": "OpenStreetMap",
                                               "licence": LICENCE, "osm_status": osm_status,
                                               "osm": {"sha256": res["sha256"], "fetched_at": res["fetched_at"],
                                                       "path": res["path"], **m},
                                               "note": plain.t("geo.note.osm_route")})
                        continue
        if e.get("route_places") and states_index is not None:
            if idx is None:
                idx = geonames_station_index(states_index)
            if idx:
                g = approximate_line({"name": row["name"], "states": row.get("states") or e.get("states"),
                                      "length_km": row.get("length_km")}, idx, states_index,
                                     places=[p.lower() for p in e["route_places"]])
                if g:
                    out[rid] = _finish(g["geometry"], {"approximate": True, "method": "place_line",
                                                       "source": g["source"], "licence": g["licence"],
                                                       "places": [s["name"] for s in g["stations"]],
                                                       "note": plain.t("geo.note.agency_places")})
    n_exact = sum(1 for v in out.values() if not v["approximate"])
    log(f"[sx/osm] geometry for {len(out)} of {sum(1 for r in rows.values() if r.get('kind') == 'expressway')} "
        f"expressways ({n_exact} OpenStreetMap, {len(out) - n_exact} approximate)")
    return out
