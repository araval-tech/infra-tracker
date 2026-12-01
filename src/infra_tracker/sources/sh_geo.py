"""Geometry for the state & city roads layers from OpenStreetMap (© OpenStreetMap contributors, ODbL 1.0).

Overpass: overpass.openstreetmap.fr only (overpass-api.de's robots.txt disallows /api/), cached in the raw store
(source sh_osm, sha256) and reused for settings.osm_cache_days, like the sx Overpass cache.

State highways: one query per state for the SH numbers its rows name, `way["highway"]["ref"~"(^|;) *SH *-? *(n1|n2…)( *;|$)",i]`
inside the state's bounding box (NHAI's state polygons). Per row:
  osm_sh_whole    the row covers its whole state highway (OSM length within 25 % of the published length): the
                  mapped SH is drawn, `approximate: false`
  osm_sh_clipped  the SH's ways that lie between the two places the row's name gives ("from Magadi to Koratagere"),
                  kept when their length fits the published length: `approximate: true` (the cut is our reading)
  place_line      otherwise a straight line through those places (GeoNames towns, CC BY 4.0), only when both are
                  found in the row's state and the distance fits the length: `approximate: true`
  none            no line. Programmes are not drawn (their packages are).
City roads (layer city_road): the structure's own name on bridge / flyover ways (`name` or `bridge:name`) inside the
city's bounding box, else a place line; see city_road config `osm` patterns.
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
from . import sh_common as hc

HOST = "overpass.openstreetmap.fr"
ENDPOINT = "https://overpass.openstreetmap.fr/api/interpreter"
LICENCE = "ODbL 1.0"


def sh_query(numbers: list[str], bbox: list[float]) -> str:
    s, w, n, e = bbox
    alt = "|".join(sorted({re.sub(r"[^0-9A-Za-z]", "", x).upper() for x in numbers}))
    return (f'[out:json][timeout:180];way["highway"]["ref"~"(^|;) *([A-Z]{{1,3}} *)?S\\\\.?H\\\\.? *-? *0*({alt})( *;| *$)",i]'
            f'({s:.3f},{w:.3f},{n:.3f},{e:.3f});out geom qt;')


def name_query(pattern: str, bbox: list[float]) -> str:
    s, w, n, e = bbox
    pat = pattern.replace('"', "")
    b = f"({s:.3f},{w:.3f},{n:.3f},{e:.3f})"
    return (f'[out:json][timeout:120];(way["highway"]["name"~"{pat}",i]{b};way["highway"]["bridge:name"~"{pat}",i]{b};'
            f'way["man_made"="bridge"]["name"~"{pat}",i]{b};);out geom qt;')


def _url(q: str) -> str:
    return f"{ENDPOINT}?data={quote(q, safe='')}"


def cached(engine, q: str, days: int) -> dict | None:
    cutoff = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
    with engine.connect() as conn:
        r = conn.execute(select(db.fetches.c.path, db.fetches.c.sha256, db.fetches.c.fetched_at).where(
            db.fetches.c.source == hc.SRC_OSM, db.fetches.c.url == _url(q), db.fetches.c.status == 200,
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
        with hc.polite_client(hc.SRC_OSM, run_id, engine, hosts=(HOST,), timeout=200, max_retries=1) as client:
            f = client.get(_url(q), ext="json")
    except RobotsDisallowed:
        _DOWN[HOST] = "robots.txt"
        log(f"[sh/osm] robots.txt disallows {HOST}")
        return None
    except FetchError as exc:
        _DOWN[HOST] = str(exc)[:120]
        log(f"[sh/osm] {HOST}: {str(exc)[:100]}; not retried this run")
        return None
    try:
        payload = json.loads(f.content)
    except ValueError:
        return None
    if payload.get("remark") and not payload.get("elements"):
        log(f"[sh/osm] {str(payload['remark'])[:100]}")
        return None
    return {"payload": payload, "sha256": f.sha256, "fetched_at": db.now_iso(), "path": f.path}


def hav(a, b) -> float:
    lon1, lat1, lon2, lat2 = map(math.radians, (a[0], a[1], b[0], b[1]))
    h = math.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    return 2 * 6371.0 * math.asin(math.sqrt(h))


def _line_km(line) -> float:
    return sum(hav(a, b) for a, b in zip(line, line[1:]))


_REF_TOKEN = re.compile(r"(?:^|;)\s*(?:[A-Z]{1,3}\s*)?S\.?H\.?\s*-?\s*0*(\d{1,3}[A-Z]?)\s*(?=;|$)", re.I)


def ways_by_sh(payload: dict) -> dict[str, list[list]]:
    """SH number -> list of way polylines ([[lon, lat], ...]); `*_link` slip roads skipped."""
    out: dict[str, list[list]] = {}
    for el in (payload or {}).get("elements", []):
        if el.get("type") != "way" or not el.get("geometry"):
            continue
        tags = el.get("tags") or {}
        if (tags.get("highway") or "").endswith("_link"):
            continue
        line = [[p["lon"], p["lat"]] for p in el["geometry"] if p and p.get("lon") is not None]
        if len(line) < 2:
            continue
        for m in _REF_TOKEN.finditer(tags.get("ref") or ""):
            out.setdefault(m.group(1).upper(), []).append(line)
    return out


_FROM_TO = re.compile(r"\bfrom\s+(?P<a>.+?)\s+(?:to|upto|up\s+to|till)\s+(?P<b>.+?)(?=\s+(?:of|in|on|under|road|section|"
                      r"via|including|with|and|district|for)\b|[,(]|$)", re.I)
_DASH = re.compile(r"^(?:[A-Za-z .]+?\s)?(?P<a>[A-Z][a-z]+(?:\s[A-Z][a-z]+)?)\s*[-–]\s*(?P<b>[A-Z][a-z]+(?:\s[A-Z][a-z]+)?)\b")


_LEAD = re.compile(r"(?i)^(?:\(?[a-z]\)\s*)?(?:(?:re-?\s?)?construction|widening|strengthening|w/s|upgradation|improvement|"
                   r"reconstruction|rehabilitation|four\s+laning|4\s*-?\s*lan(?:e|ing)|two\s+laning|2\s*-?\s*lan(?:e|ing)|"
                   r"repair|renewal|development|and|&|of|the|road|work|works|\s)+(?:of\s+)?(?:the\s+)?(?:road\s+)?(?:work\s+)?")


def route_places(name: str) -> list[str]:
    """The end places a road work's name gives: 'Upgradation of the Road from Magadi NH-48 (Km.0+000) to Koratagere
    (Km 68+200)' -> ['Magadi', 'Koratagere']; 'Shimoga -Shikaripura - Anandapuram' -> ['Shimoga', 'Anandapuram']."""
    s = re.sub(r"\([^)]*\)", " ", name or "")
    s = re.sub(r"\b(?:NH|SH|MDR|ODR)\s*-?\s*\d+[A-Z]?\b", " ", s, flags=re.I)
    s = re.sub(r"\b(?:Km|Ch)\.?\s*[\d+./ ]+", " ", s, flags=re.I)
    s = " ".join(s.split())
    s = _LEAD.sub("", s)
    m = _FROM_TO.search(s)
    if m:
        a, b = m.group("a"), m.group("b")
    else:
        parts = [p.strip(" .") for p in re.split(r"\s*[-–]\s*|\s+to\s+", s) if p.strip(" .")]
        if len(parts) < 2:
            return []
        a, b = parts[0], parts[-1]
    clean = lambda x: re.sub(r"(?i)\b(?:junction|jn|bypass|border|near|town|city|village|limit|cross|circle|road)\b.*$", "", x).strip(" .,-")  # noqa: E731
    a, b = clean(a), clean(b)
    a = re.sub(r"(?i)^(?:the\s+)?(?:road\s+)?(?:from\s+)?", "", a).strip()
    out = [x for x in (a, b) if x and 3 <= len(x) <= 40 and re.match(r"[A-Za-z]", x)]
    return out if len(out) == 2 and out[0].lower() != out[1].lower() else []


def place_index(states_index, names: set[str], dest=None) -> dict[str, list[dict]]:
    """GeoNames populated places (CC BY 4.0, the dump `tracker places-fetch` stored) whose name is one we need, any
    population (towns >= 5,000 are 'town', the rest 'village'); state from NHAI's state polygons. Never downloads."""
    import io
    import zipfile
    from .. import places
    from .rail_geo import norm_station
    path = (dest or places.ORIGINALS) / "IN.zip"
    if not path.exists() or not names:
        return {}
    idx: dict[str, list[dict]] = {}
    with zipfile.ZipFile(path) as z, z.open("IN.txt") as fh:
        for line in io.TextIOWrapper(fh, encoding="utf-8"):
            p_ = line.rstrip("\n").split("\t")
            if len(p_) < 15 or p_[6] != "P" or p_[7] in ("PPLX", "PPLH", "PPLQ", "PPLW"):
                continue
            alts = [a for a in (p_[3] or "").split(",") if a and re.search(r"[A-Za-z]", a)][:12]
            keys = {norm_station(n) for n in (p_[1], p_[2], *alts)} & names
            if not keys:
                continue
            pt = [float(p_[5]), float(p_[4])]
            st = states_index.lookup(pt) if states_index else None
            rec = {"id": int(p_[0]), "name": p_[2] or p_[1], "lat": pt[1], "lon": pt[0], "ref": None, "state": st,
                   "kind": "town" if int(p_[14] or 0) >= 5000 else "village", "source": "geonames"}
            for k in keys:
                idx.setdefault(k, []).append(rec)
    return idx


def _place(idx, name: str, states: set[str]):
    from .rail_geo import norm_station
    k = norm_station(name)
    found = [s for s in idx.get(k, []) if not states or s["state"] in states]
    found.sort(key=lambda s: ({"town": 0, "station": 1}.get(s["kind"], 2), str(s["id"])))
    if len({(round(f["lat"], 1), round(f["lon"], 1)) for f in found if f["kind"] == found[0]["kind"]}) > 1 and found[0]["kind"] == "village":
        return None  # two villages of that name in the state: not resolvable without a length check
    return found[0] if found else None


def clip(lines: list[list], a: list, b: list, km: float | None) -> list[list] | None:
    """The polylines whose points lie in the ellipse with foci a, b (sum of distances <= 1.15 x |ab| + 3 km)."""
    d = hav(a, b)
    if d < 2:
        return None
    lim = 1.15 * d + 3
    keep = []
    for ln in lines:
        seg = [p for p in ln if hav(p, a) + hav(p, b) <= lim]
        if len(seg) >= 2:
            keep.append(seg)
    if not keep:
        return None
    tot = sum(_line_km(x) for x in keep)
    if km and not (0.5 * km <= tot <= 1.8 * km + 3):
        return None
    if not km and tot < 0.6 * d:
        return None
    return keep


def _finish(geom: dict, meta: dict) -> dict:
    raw = geo.count_points(geom)
    simp = geo.simplify_lines(geom, geo.DETAIL_TOLERANCE, geo.DETAIL_DECIMALS)
    return {**meta, "geometry": simp, "points_raw": raw, "points": geo.count_points(simp), "sha": geo.geom_sha(geom),
            "centroid": geo.line_midpoint(simp) if simp else None, "bbox": geo.bbox(simp) if simp else None}


def geometries(engine, rows: dict[str, dict], cfg: dict, *, layer: str = hc.SH, run_id: str | None = None,
               offline: bool = False, log=print) -> dict[str, dict]:
    from .rail_geo import approximate_line, geonames_station_index
    if layer == hc.CR:
        return city_geometries(engine, rows, cfg, run_id=run_id, offline=offline, log=log)
    from .state_expressway_geo import state_bboxes
    days = int(hc.settings(cfg).get("osm_cache_days", 30))
    boxes, states_index = state_bboxes(engine)
    out: dict[str, dict] = {}
    need: dict[str, set[str]] = {}
    for r in rows.values():
        if r["kind"] == "programme":
            continue
        for st in r.get("states") or []:
            for n in r.get("sh_numbers") or []:
                need.setdefault(st, set()).add(n)
    sh_ways: dict[str, dict[str, list]] = {}
    meta_of: dict[str, dict] = {}
    for st, nums in sorted(need.items()):
        bb = boxes.get(st)
        if not bb:
            continue
        res = overpass(engine, sh_query(sorted(nums), bb), run_id, days=days, offline=offline, log=log)
        if res:
            sh_ways[st] = ways_by_sh(res["payload"])
            meta_of[st] = {"sha256": res["sha256"], "fetched_at": res["fetched_at"], "path": res["path"]}
    from .rail_geo import norm_station
    want = {norm_station(p_) for r in rows.values() if r["kind"] != "programme"
            for p_ in route_places(r.get("package_name") or r.get("name") or "")}
    idx = place_index(states_index, want) if states_index is not None else {}
    if states_index is not None:  # towns and stations of the rail index too (stations name many towns)
        for k, v in geonames_station_index(states_index).items():
            if k in want:
                idx.setdefault(k, []).extend(x for x in v if x["id"] not in {y["id"] for y in idx.get(k, [])})
    for rid, r in rows.items():
        if r["kind"] == "programme":
            continue
        states = set(r.get("states") or [])
        name = r.get("package_name") or r.get("name") or ""
        places = route_places(name) if not re.search(r"\s–\s+SH-\d", r.get("name") or "") or r.get("package_name") else []
        km = r.get("length_km")
        for st in states:
            lines = [ln for n in r.get("sh_numbers") or [] for ln in (sh_ways.get(st) or {}).get(n.upper(), [])]
            if not lines:
                continue
            tot = sum(_line_km(ln) for ln in lines)
            meta = {"source": "OpenStreetMap", "licence": LICENCE, "osm": meta_of.get(st), "sh": r.get("sh_numbers"),
                    "osm_km": round(tot, 1)}
            if km and abs(tot - km) <= 0.25 * km:
                out[rid] = _finish({"type": "MultiLineString", "coordinates": lines},
                                   {**meta, "approximate": False, "method": "osm_sh_whole",
                                    "note": plain.t("geo.note.osm_sh")})
                break
            if len(places) == 2 and idx:
                pa, pb = _place(idx, places[0], states), _place(idx, places[1], states)
                if pa and pb:
                    kept = clip(lines, [pa["lon"], pa["lat"]], [pb["lon"], pb["lat"]], km)
                    if kept:
                        out[rid] = _finish({"type": "MultiLineString", "coordinates": kept},
                                           {**meta, "approximate": True, "method": "osm_sh_clipped", "places": places,
                                            "note": plain.t("geo.note.osm_sh_cut")})
                        break
        if rid not in out and len(places) != 2:
            # an SH-numbered work / subproject without places: the whole mapped SH it is on, marked approximate
            for st_ in states:
                lines = [ln for n in r.get("sh_numbers") or [] for ln in (sh_ways.get(st_) or {}).get(n.upper(), [])]
                tot = sum(_line_km(ln) for ln in lines)
                if lines and 5 <= tot <= 350 and (not km or km <= tot * 1.1):
                    out[rid] = _finish({"type": "MultiLineString", "coordinates": lines},
                                       {"source": "OpenStreetMap", "licence": LICENCE, "osm": meta_of.get(st_),
                                        "sh": r.get("sh_numbers"), "osm_km": round(tot, 1), "approximate": True,
                                        "method": "osm_sh_on", "note": plain.t("geo.note.osm_sh_on")})
                    break
        if rid in out or len(places) != 2 or not idx:
            continue
        g = approximate_line({"name": name, "states": list(states), "length_km": km}, idx, states_index, places=places,
                             max_km=250)
        if g:
            out[rid] = _finish(g["geometry"], {"approximate": True, "method": "place_line", "source": g["source"],
                                               "licence": g["licence"], "places": [s["name"] for s in g["stations"]],
                                               "note": plain.t("geo.note.place_line")})
    rest = {rid: {**r, "city": (r.get("districts") or [None])[0]} for rid, r in rows.items()
            if rid not in out and r["kind"] != "programme" and r.get("structure") and r.get("districts")}
    if rest:  # ROBs / bridges a state body lists by district: the structure's own name in OSM
        out.update(city_geometries(engine, rest, cfg, run_id=run_id, offline=offline, log=log, layer=layer))
    n_exact = sum(1 for v in out.values() if not v["approximate"])
    log(f"[{layer}/osm] geometry for {len(out)} of {sum(1 for r in rows.values() if r['kind'] != 'programme')} rows "
        f"({n_exact} OSM whole SH, {sum(1 for v in out.values() if v['method'] == 'osm_sh_clipped')} OSM clipped, "
        f"{sum(1 for v in out.values() if v['method'] == 'place_line')} place lines, "
        f"{sum(1 for v in out.values() if v['method'] == 'osm_sh_on')} whole SH approximate, "
        f"{sum(1 for v in out.values() if v['method'] == 'osm_named')} named structures)")
    return out


# ---------------------------------------------------------------------------
# city roads: the structure's own name in OSM
# ---------------------------------------------------------------------------

_GENERIC = set("""flyover fly over bridge bridges rob rub railway road roads junction jn construction of the at on in to from
and lane lanes two four six way ways approach approaches near cum with over under pass underpass elevated corridor
circle chowk cross new old parallel package phase stage work works brts river creek nala across along between
level crossing lc no km city town east west north south main""".split())
_STRUCT_OSM = {"flyover": r"fly\s?-?over|elevated", "rob": r"\bROB\b|over\s?bridge|railway\s+over", "rub": r"\bRUB\b|under\s?(?:bridge|pass)",
               "bridge": r"bridge|setu|pul\b", "river_bridge": r"bridge|setu|pul\b", "ring_road": r"ring\s+road",
               "coastal_road": r"coastal|sea\s+link", "grade_separator": r"fly\s?-?over|under\s?pass|grade"}


def name_tokens(name: str) -> list[str]:
    """The distinctive words of a structure's name ('Changanassery Flyover' -> ['changanassery'])."""
    toks = re.findall(r"[A-Za-z]{4,}", re.sub(r"\([^)]*\)", " ", name or ""))
    return [t.lower() for t in toks if t.lower() not in _GENERIC][:3]


def city_geometries(engine, rows: dict[str, dict], cfg: dict, *, run_id=None, offline=False, log=print,
                    layer: str = hc.CR) -> dict[str, dict]:
    from .rail_geo import geonames_station_index
    from .state_expressway_geo import state_bboxes
    days = int(hc.settings(cfg).get("osm_cache_days", 30))
    from .rail_geo import norm_station
    _, states_index = state_bboxes(engine)
    idx = geonames_station_index(states_index) if states_index is not None else {}
    cities = {norm_station(r.get("city") or "") for r in rows.values() if r.get("city")}
    if states_index is not None:
        for k, v in place_index(states_index, cities - set(idx)).items():
            idx.setdefault(k, v)
    by_city: dict[tuple, list] = {}
    for rid, r in rows.items():
        sk = r.get("structure")
        toks = name_tokens(r.get("name") or "")
        if not sk or sk not in _STRUCT_OSM or not toks or not r.get("city"):
            continue
        by_city.setdefault((r["city"], tuple(r.get("states") or [])), []).append((rid, r, toks))
    out: dict[str, dict] = {}
    for (city, states), items in sorted(by_city.items()):
        c = _place(idx, city, set(states)) if idx else None
        if c is None:
            continue
        bb = [c["lat"] - 0.3, c["lon"] - 0.3, c["lat"] + 0.3, c["lon"] + 0.3]
        alt = "|".join(sorted({t for _, _, ts in items for t in ts}))
        res = overpass(engine, name_query(alt, bb), run_id, days=days, offline=offline, log=log)
        if not res:
            continue
        ways = []
        for el in res["payload"].get("elements", []):
            if el.get("type") != "way" or not el.get("geometry"):
                continue
            tags = el.get("tags") or {}
            nm = " | ".join(str(tags.get(k) or "") for k in ("name", "bridge:name", "name:en", "alt_name"))
            line = [[p_["lon"], p_["lat"]] for p_ in el["geometry"] if p_ and p_.get("lon") is not None]
            if len(line) >= 2:
                ways.append((nm, tags, line))
        for rid, r, toks in items:
            pat = _STRUCT_OSM[r["structure"]]
            hit = [(nm, ln) for nm, tags, ln in ways if all(t in nm.lower() for t in toks[:1]) and
                   (re.search(pat, nm, re.I) or (tags.get("bridge") and r["structure"] in ("bridge", "river_bridge", "rob")))]
            if not hit:
                continue
            km = sum(_line_km(ln) for _, ln in hit)
            if km < 0.05 or km > max(6.0, 3 * (r.get("length_km") or 2)):
                continue
            exact = any(re.sub(r"\W+", " ", nm.split(" | ")[0]).strip().lower() == re.sub(r"\W+", " ", r["name"]).strip().lower()
                        for nm, _ in hit)
            out[rid] = _finish({"type": "MultiLineString", "coordinates": [ln for _, ln in hit]},
                               {"approximate": not exact, "method": "osm_named", "source": "OpenStreetMap", "licence": LICENCE,
                                "osm": {"sha256": res["sha256"], "fetched_at": res["fetched_at"], "path": res["path"],
                                        "names": sorted({nm.split(' | ')[0] for nm, _ in hit})[:4], "km": round(km, 2)},
                                "note": plain.t("geo.note.osm_structure" if exact else "geo.note.osm_structure_place")})
    log(f"[{layer}/osm] named OSM structures for {len(out)} of {len(rows)} rows")
    return out
