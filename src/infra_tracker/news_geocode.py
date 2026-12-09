"""Place names to points, for the estimated maps of projects that are not built or not mapped yet.

A tender names its stretch ("Construction of 4.62 km Elevated Viaduct from Dudheshwar to Vadaj"); the end points are
looked up, in this order, and the first good answer is used:
  own       our own points: metro stations (geo/metro-stations.geojson) and GeoNames places (geo/places.geojson)
  cache     every earlier answer (table geocode_cache): a name is asked of a service once
  nominatim OpenStreetMap Nominatim (config/news.toml [geocode]): at most 1 request a second, the project's generic
            user agent, robots.txt respected. Its robots.txt disallows /search for every agent (checked 09-Dec-2026),
            so the polite client refuses and the step is skipped; answers found earlier by hand can be imported
            (`import_answers`)
  overpass  OpenStreetMap via a public Overpass instance whose robots.txt allows it (config/news.toml [geocode]
            overpass, else OVERPASS): one query per area for all the names still missing, places and named junctions
            first
A name variant drops the words a tender adds to a place ("Dead End", "North", "West", "Circle", "Sports Complex"),
and a spelling variant is tried (Sawarkar / Savarkar). An answer is used only when its own name is the place's name
(not a shop or a building that contains it) and it lies in the area searched. A name not found is reported, and the
map leaves that end off and says so (news_pictures.py).
Data from OpenStreetMap © OpenStreetMap contributors (ODbL); GeoNames (CC BY 4.0).
"""
from __future__ import annotations

import hashlib
import json
import re
import unicodedata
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
SPELLINGS = (("sawarkar", "savarkar"), ("savarkar", "sawarkar"), ("faisal", "faisal"), ("nagar", " nagar"))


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


def import_answers(engine, path: Path, area: tuple, provider: str = "nominatim") -> int:
    """Answers looked up earlier (a JSON file {name: [[display name, lat, lon, type], ...]}) into the cache, so they
    are never asked again."""
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    a = ",".join(str(x) for x in area)
    n = 0
    for name, rows in data.items():
        res = [{"name": r[0].split(",")[0].strip(), "display": r[0], "lat": float(r[1]), "lon": float(r[2]),
                "kind": r[3]} for r in rows]
        remember(engine, provider, norm(name), None, res)  # a name's answers hold for any area (checked when used)
        n += 1
    return n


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


def try_nominatim(engine, name: str, area: tuple, cfg: dict, log=print) -> list[dict] | None:
    """Nominatim, through the polite client (robots.txt respected). None when not asked."""
    hit = cached(engine, "nominatim", norm(name), None)
    if hit is not None:
        return hit
    from .http import FetchError, PoliteClient, RobotsDisallowed
    url = (cfg.get("geocode") or {}).get("url") or "https://nominatim.openstreetmap.org/search"
    s, w, n, e = area
    try:
        with PoliteClient("news_geocode", engine=engine) as c:
            f = c.get(url, params={"q": name, "format": "jsonv2", "limit": 5, "viewbox": f"{w},{n},{e},{s}",
                                   "bounded": 1})
            rows = json.loads(f.content.decode("utf-8"))
    except RobotsDisallowed:
        log("geocode: Nominatim's robots.txt disallows /search; not asked")
        return None
    except (FetchError, ValueError) as exc:
        log(f"geocode: Nominatim not read ({type(exc).__name__})")
        return None
    res = [{"name": r.get("name") or (r.get("display_name") or "").split(",")[0], "display": r.get("display_name"),
            "lat": float(r["lat"]), "lon": float(r["lon"]), "kind": r.get("type")} for r in rows]
    remember(engine, "nominatim", norm(name), None, res)
    return res


# ------------------------------------------------------------------------------------------------ resolve
def resolve(engine, names: list[str], area: tuple, *, export_dir: Path, cfg: dict | None = None,
            online: bool = True, log=print) -> dict[str, dict | None]:
    """{name: {lon, lat, how, matched} or None}."""
    cfg = cfg or {}
    pts = [p for p in own_points(export_dir) if _in(area, p["lat"], p["lon"])]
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
                for prov in ("nominatim", "overpass_name"):
                    hit = cached(engine, prov, v, None)
                    for ans in hit or []:
                        if _good(ans, v, area):
                            found = {"lon": ans["lon"], "lat": ans["lat"], "how": "OpenStreetMap (Nominatim, cached)"
                                     if prov == "nominatim" else "OpenStreetMap (Overpass)", "matched": ans["name"]}
                            break
                    if found:
                        break
                if found:
                    break
        out[nm] = found
        if found is None:
            missing.append(nm)
    if missing and online:
        for nm in missing:  # Nominatim first (refused while its robots.txt disallows /search)
            if try_nominatim(engine, nm, area, cfg, log=log) is None:
                break
        answers = fetch_overpass(engine, missing, area, cfg, log=log)
        for nm in missing:
            for v in variants(nm):
                cands = [x for x in answers if _good(x, v, area)]
                if cands:
                    cands.sort(key=lambda x: (0 if (x.get("kind") or "") in PLACE_KINDS else 1, x["name"]))
                    x = cands[0]
                    out[nm] = {"lon": x["lon"], "lat": x["lat"], "how": "OpenStreetMap (Overpass)",
                               "matched": x["name"], "osm": x.get("osm")}
                    remember(engine, "overpass_name", v, None, [x])
                    break
    return out
