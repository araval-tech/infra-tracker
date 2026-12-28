"""Place names to points, for the estimated maps of projects that are not built or not mapped yet.

A tender names its stretch ("Construction of 4.62 km Elevated Viaduct from Dudheshwar to Vadaj"); the end points are
looked up, in this order, and the first good answer is used:
  own       our own points: metro stations (geo/metro-stations.geojson) and GeoNames places (geo/places.geojson)
  cache     every earlier answer (table geocode_cache): a name is asked of a service once
            (never Nominatim: its robots.txt disallows /search for every agent, checked 09-Dec-2026; nor Wikidata or
            the GeoNames download server, which disallow automated use too)
  context   the national OpenStreetMap extract on this machine (picture_context.py, data/osm/national/context.json.gz):
            its towns, villages and suburbs, and its railway stations by any of their names; a name that several
            places far apart carry in the area is left to the next step rather than guessed
  overpass  OpenStreetMap via a public Overpass instance whose robots.txt allows it (config/news.toml [geocode]
            overpass, else OVERPASS): one query per area for all the names still missing, places and named junctions
            first; the last step (on 19-Dec-2026 both instances answered an error page: their database was down)
A name variant drops the words a tender adds to a place ("Dead End", "North", "West", "Circle", "Sports Complex"),
and a spelling variant is tried (Sawarkar / Savarkar, Tauru / Taoru). An answer is used only when its own name is
the place's name (not a shop or a building that contains it) and it lies in the area searched; for a story given
its states (a rail or road story; a metro story keeps its city's box), a GeoNames place, an answer of the national
extract or of Overpass only inside one of those states' outlines (geo/states.geojson): a wrong state's end is
worse than no map (owner, 19-Dec-2026). A name not found is reported, and the map leaves that end off and says so
(news_pictures.py).
Data from OpenStreetMap © OpenStreetMap contributors (ODbL); GeoNames (CC BY 4.0).
"""
from __future__ import annotations

import hashlib
import json
import math
import re
import unicodedata
from functools import lru_cache
from pathlib import Path

from . import config, db

# public Overpass instances whose robots.txt does not disallow the API (09-Dec-2026: overpass-api.de and its mirrors
# disallow /api/; overpass.openstreetmap.fr answers robots.txt with "only available to white-listed usages")
OVERPASS = ("https://overpass.kumi.systems/api/interpreter", "https://overpass.private.coffee/api/interpreter")
PLACE_KINDS = {"suburb", "neighbourhood", "quarter", "village", "hamlet", "locality", "town", "city_block",
               "isolated_dwelling", "borough", "residential"}
JUNCTION_WORDS = ("circle", "chowk", "chowkdi", "chokdi", "char rasta", "cross road", "crossroads", "junction")
SUFFIXES = ("dead end", "metro station", "station", "north", "south", "east", "west", "circle", "gam", "sports complex",
            "complex", "chowk", "junction", "cross roads", "char rasta")
SPELLINGS = (("sawarkar", "savarkar"), ("savarkar", "sawarkar"), ("faisal", "faisal"), ("nagar", " nagar"),
             ("tauru", "taoru"), ("taoru", "tauru"))
CONTEXT_HOW = "OpenStreetMap (national extract)"
CONTEXT_KIND = {0: "city", 1: "town", 2: "suburb", 3: "village"}
SAME_PLACE_KM = 3.0  # answers of one name closer than this are one place (a village's node and its station, say)


def norm(s: str | None) -> str:
    s = unicodedata.normalize("NFKD", str(s or ""))
    s = re.sub(r"[̀-ͯ]", "", s).lower()
    return re.sub(r"[^a-z0-9]+", " ", s).strip()


def variants(name: str) -> list[str]:
    """The name, without the words a tender adds, and with spelling variants; most specific first."""
    out = [norm(name)]
    m = re.match(r"\s*(.+?)\s*\((.+?)\)\s*$", str(name or ""))
    if m:  # "Nathupur (Kundli)": the name, then the place in brackets
        out += [norm(m.group(1)), norm(m.group(2))]
    base = out[0] if not m else norm(m.group(1))
    changed = True
    while changed:
        changed = False
        for suf in SUFFIXES:
            if base.endswith(" " + suf) and len(base) > len(suf) + 3:
                base = base[: -len(suf) - 1].strip()
                out.append(base)
                changed = True
    for a, b in SPELLINGS:
        for v in list(out):
            if a in v and a != b:
                out.append(v.replace(a, b))
    for v in list(out):  # "new faisal nagar" -> "faisal nagar"
        if v.startswith(("new ", "old ")):
            out.append(v[4:])
    seen, res = set(), []
    for v in out:
        v = re.sub(r"\s+", " ", v).strip()
        if v and v not in seen:
            seen.add(v)
            res.append(v)
    return res


def _key(provider: str, query: str, area: str | None) -> str:
    return hashlib.sha1(f"{provider}|{query}|{area or ''}".encode("utf-8")).hexdigest()


def _in(area: tuple, lat: float, lon: float) -> bool:
    s, w, n, e = area
    return s <= lat <= n and w <= lon <= e


# ------------------------------------------------------------------------------------------------ the story's states
@lru_cache(maxsize=4)
def _state_features(path: str) -> dict[str, list]:
    """{state slug: [polygon [ring [[lon, lat] ...] ...] ...]} from geo/states.geojson (the outlines news_pictures
    draws)."""
    p = Path(path)
    if not p.exists():
        return {}
    out: dict[str, list] = {}
    for f in json.loads(p.read_text(encoding="utf-8")).get("features") or []:
        g = f.get("geometry") or {}
        sl = (f.get("properties") or {}).get("slug")
        polys = [g["coordinates"]] if g.get("type") == "Polygon" else list(g.get("coordinates") or []) \
            if g.get("type") == "MultiPolygon" else []
        if sl and polys:
            out.setdefault(sl, []).extend(polys)
    return out


def state_shapes(export_dir: Path, states: list[str] | None) -> list[tuple] | None:
    """[(bbox, polygon)] of the story's states, or None when its states are not known or their outlines are not in
    the export (then the area's box alone decides)."""
    if not states:
        return None
    feats = _state_features(str(Path(export_dir) / "geo" / "states.geojson"))
    polys = [poly for sl in states for poly in feats.get(sl) or []]
    out = []
    for poly in polys:
        xs = [p[0] for p in poly[0]]
        ys = [p[1] for p in poly[0]]
        out.append(((min(xs), min(ys), max(xs), max(ys)), poly))
    return out or None


def _in_ring(ring: list, x: float, y: float) -> bool:
    inside = False
    j = len(ring) - 1
    for i in range(len(ring)):
        xi, yi = ring[i][0], ring[i][1]
        xj, yj = ring[j][0], ring[j][1]
        if (yi > y) != (yj > y) and x < (xj - xi) * (y - yi) / (yj - yi) + xi:
            inside = not inside
        j = i
    return inside


def in_states(shapes: list[tuple] | None, lat: float, lon: float) -> bool:
    """The point lies inside one of the states' outlines (outside their holes); True when there are no outlines."""
    if shapes is None:
        return True
    for (x0, y0, x1, y1), poly in shapes:
        if x0 <= lon <= x1 and y0 <= lat <= y1 and _in_ring(poly[0], lon, lat) \
                and not any(_in_ring(h, lon, lat) for h in poly[1:]):
            return True
    return False


# ------------------------------------------------------------------------------------------------ our own points
def own_points(export_dir: Path) -> list[dict]:
    pts = []
    for rel, kind in (("geo/metro-stations.geojson", "metro station"), ("geo/places.geojson", "place")):
        p = Path(export_dir) / rel
        if not p.exists():
            continue
        for f in json.loads(p.read_text(encoding="utf-8")).get("features") or []:
            g = f.get("geometry") or {}
            if g.get("type") != "Point":
                continue
            pr = f.get("properties") or {}
            pts.append({"name": pr.get("name"), "lon": g["coordinates"][0], "lat": g["coordinates"][1], "kind": kind,
                        "source": "metro stations (OpenStreetMap)" if kind == "metro station" else "GeoNames"})
    return pts


# ------------------------------------------------------------------------------------------------ the cache
def cached(engine, provider: str, query: str, area: str | None) -> list[dict] | None:
    from sqlalchemy import select
    t = db.geocode_cache
    with engine.connect() as conn:
        r = conn.execute(select(t.c.results).where(t.c.id == _key(provider, query, area))).first()
    return json.loads(r[0]) if r and r[0] is not None else None


def remember(engine, provider: str, query: str, area: str | None, results: list[dict]) -> None:
    with engine.begin() as conn:
        db.upsert(conn, db.geocode_cache, {"id": _key(provider, query, area), "provider": provider, "query": query,
                                           "area": area, "results": json.dumps(results, ensure_ascii=False),
                                           "fetched_at": db.now_iso()}, ["id"], ["results", "fetched_at"])


def _good(answer: dict, variant: str, area: tuple) -> bool:
    """An answer whose own name is the place's name (a junction may add "Circle"), of a place kind, in the area."""
    if not _in(area, answer["lat"], answer["lon"]):
        return False
    own = norm(answer.get("name"))
    kind = (answer.get("kind") or "").lower()
    if own == variant and (kind in PLACE_KINDS or kind in ("primary", "secondary", "tertiary", "junction",
                                                           "station", "halt", "sports_centre", "stadium")):
        return True
    if own.startswith(variant + " ") and any(own.endswith(w) for w in JUNCTION_WORDS):
        return True
    return False


# ------------------------------------------------------------------------------------------------ the national extract
def _km(a: dict, b: dict) -> float:
    k = math.cos(math.radians((a["lat"] + b["lat"]) / 2))
    return math.hypot((a["lon"] - b["lon"]) * k, a["lat"] - b["lat"]) * 111.2


def context_points(pc, area: tuple) -> dict[str, list[dict]]:
    """{normalized name: [{name, lon, lat, kind, rank}]}: the national context's places (any rank) and railway
    stations (their name and every other name OpenStreetMap gives them) inside the area (south, west, north, east)."""
    from .picture_context import E5
    s, w, n, e = area
    box = (w, s, e, n)
    out: dict[str, list[dict]] = {}
    for nm, rank, lon, lat, _loc in pc.places_in(box):
        out.setdefault(norm(nm), []).append({"name": nm, "lon": lon, "lat": lat, "kind": CONTEXT_KIND.get(rank, "place"),
                                             "rank": rank})
    for st in pc.stations_in(box):
        nm, alts = st[0], st[1]
        for a in dict.fromkeys([nm, *(alts or "").split("|")]):
            if a:
                out.setdefault(norm(a), []).append({"name": a, "lon": st[3] / E5, "lat": st[4] / E5,
                                                    "kind": st[5] or "station", "rank": 1})
    return out


def context_pick(cands: list[dict]) -> dict | None:
    """One answer among the places of a name: all of them one place (within SAME_PLACE_KM), else the bigger places'
    (a town before villages of the same name) when those are one place; None when the name is ambiguous."""
    if not cands:
        return None
    for group in (cands, [c for c in cands if c["rank"] == min(x["rank"] for x in cands)]):
        if all(_km(group[0], c) <= SAME_PLACE_KM for c in group[1:]):
            # a station before the place of the same name (a rail stretch's end is its station)
            return sorted(group, key=lambda c: (c["kind"] not in ("station", "halt"), c["rank"]))[0]
    return None


# ------------------------------------------------------------------------------------------------ Overpass
def overpass_query(names: list[str], area: tuple) -> str:
    s, w, n, e = area
    words = sorted({v for nm in names for v in variants(nm)[1:] or variants(nm)}, key=len)
    rx = "|".join(re.escape(v) for v in words if len(v) >= 4)
    return (f'[out:json][timeout:60];\n(\n  nwr["name"~"{rx}",i]({s},{w},{n},{e});\n  '
            f'nwr["name:en"~"{rx}",i]({s},{w},{n},{e});\n);\nout center tags;\n')


def _overpass_answers(payload: dict) -> list[dict]:
    out = []
    for el in payload.get("elements") or []:
        t = el.get("tags") or {}
        lat = el.get("lat") or (el.get("center") or {}).get("lat")
        lon = el.get("lon") or (el.get("center") or {}).get("lon")
        if lat is None or lon is None:
            continue
        kind = t.get("place") or t.get("junction") and "junction" or t.get("highway") or t.get("railway") or \
            t.get("leisure") or t.get("amenity") or t.get("landuse") or t.get("building") or ""
        for nm in {t.get("name"), t.get("name:en")} - {None}:
            out.append({"name": nm, "lat": float(lat), "lon": float(lon), "kind": kind,
                        "osm": f"{el.get('type')}/{el.get('id')}"})
    return out


def fetch_overpass(engine, names: list[str], area: tuple, cfg: dict | None = None, log=print) -> list[dict]:
    q = overpass_query(names, area)
    a = ",".join(str(x) for x in area)
    hit = cached(engine, "overpass", q, a)
    if hit is not None:
        return hit
    from .http import FetchError, PoliteClient, RobotsDisallowed
    for url in (((cfg or {}).get("geocode") or {}).get("overpass") or OVERPASS):
        try:
            with PoliteClient("news_geocode", engine=engine, timeout=90) as c:
                f = c.post(url, data={"data": q})
                answers = _overpass_answers(json.loads(f.content.decode("utf-8")))
        except (FetchError, RobotsDisallowed, ValueError) as exc:
            log(f"geocode: Overpass at {url.split('/')[2]} not read ({type(exc).__name__}: {str(exc)[:100]})")
            continue
        remember(engine, "overpass", q, a, answers)
        log(f"geocode: Overpass at {url.split('/')[2]} answered {len(answers)} named elements")
        return answers
    return []


# ------------------------------------------------------------------------------------------------ resolve
def resolve(engine, names: list[str], area: tuple, *, export_dir: Path, cfg: dict | None = None,
            online: bool = True, context=None, states: list[str] | None = None,
            log=print) -> dict[str, dict | None]:
    """{name: {lon, lat, how, matched} or None}. `context`: the national extract (picture_context.Context; default
    the one on this machine, none when it has not been made). `states`: the story's states (slugs); a GeoNames
    place and an answer of the national extract or of Overpass must lie inside one of them (metro stations keep the
    area's box; without the states' outlines in the export, the box alone decides)."""
    cfg = cfg or {}
    shapes = state_shapes(export_dir, states)
    pts = [p for p in own_points(export_dir) if _in(area, p["lat"], p["lon"])
           and (p["kind"] != "place" or in_states(shapes, p["lat"], p["lon"]))]
    by_name: dict[str, list[dict]] = {}
    for p in pts:
        by_name.setdefault(norm(p["name"]), []).append(p)
    a = ",".join(str(x) for x in area)
    out: dict[str, dict | None] = {}
    missing = []
    for nm in names:
        found = None
        for v in variants(nm):
            if v in by_name:
                p = by_name[v][0]
                found = {"lon": p["lon"], "lat": p["lat"], "how": p["source"], "matched": p["name"]}
                break
        if found is None:
            for v in variants(nm):
                for ans in cached(engine, "overpass_name", v, None) or []:
                    if _good(ans, v, area) and in_states(shapes, ans["lat"], ans["lon"]):
                        found = {"lon": ans["lon"], "lat": ans["lat"], "how": "OpenStreetMap (Overpass)",
                                 "matched": ans["name"]}
                        break
                if found:
                    break
        out[nm] = found
        if found is None:
            missing.append(nm)
    if missing:
        if context is None:
            from . import picture_context
            context = picture_context.load()
        idx = context_points(context, area) if context is not None else {}
        for nm in list(missing):
            for v in variants(nm):
                # the story's states first; then one place among those left, or none
                cands = [c for c in idx.get(v) or [] if in_states(shapes, c["lat"], c["lon"])]
                x = context_pick(cands)
                if x:
                    out[nm] = {"lon": x["lon"], "lat": x["lat"], "how": CONTEXT_HOW, "matched": x["name"]}
                    missing.remove(nm)
                    break
                if len(cands) > 1:
                    log(f"geocode: {nm!r}: {len(cands)} places named {v!r} in the area, too far apart to choose one")
    if missing and online:
        answers = fetch_overpass(engine, missing, area, cfg, log=log)
        for nm in missing:
            for v in variants(nm):
                cands = [x for x in answers if _good(x, v, area) and in_states(shapes, x["lat"], x["lon"])]
                if cands:
                    cands.sort(key=lambda x: (0 if (x.get("kind") or "") in PLACE_KINDS else 1, x["name"]))
                    x = cands[0]
                    out[nm] = {"lon": x["lon"], "lat": x["lat"], "how": "OpenStreetMap (Overpass)",
                               "matched": x["name"], "osm": x.get("osm")}
                    remember(engine, "overpass_name", v, None, [x])
                    break
    return out
