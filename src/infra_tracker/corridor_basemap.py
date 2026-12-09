"""A street map's worth of OpenStreetMap around each mapped line (style v2 of the line pictures and the line page):
roads down to residential streets, parks, forests and water as areas, rivers and canals, landmarks (hospitals,
places of worship, colleges, sights, malls, bus and railway stations, the airport) and locality names, each name
with its local-language form where OpenStreetMap has one (`name:hi`, or the state's language).

    uv run --frozen tracker corridors basemap config/corridor_drawings/delhi-golden-line.toml [...]

reads the country extract once (node locations in a temporary file index, areas assembled from closed ways and
multipolygons) and writes data/osm/basemap/<metro line>.json.gz (git-ignored) for every mapped line of the specs:

    {source, made_at, bbox, lang, roads [[class 0-4, name, local, [[lon, lat]...]]],
     areas [[kind "green" | "water", [ring [[lon, lat]...]...]]], waterways [[name, [[lon, lat]...]]],
     landmarks [[category, name, local, lon, lat, weight]], places [[name, rank 0-2, lon, lat, local]]}

`tracker corridors draw` then writes the street context of each line (corridor_mapped.context) from it. Map data ©
OpenStreetMap contributors (ODbL). No network: the extract is downloaded by hand.
"""
from __future__ import annotations

import gzip
import json
import math
from datetime import datetime, timezone
from pathlib import Path

from . import config

OUT_DIR = config.DATA_DIR / "osm" / "basemap"
MARGIN_KM = 2.5

# the language of a city's local names: name:<lang> on OpenStreetMap (Hindi where the state's own is not mapped)
LANG = {"ncr": "hi", "rrts-panipat": "hi", "rrts-snb": "hi", "bengaluru": "kn", "mumbai": "mr", "pune": "mr",
        "nagpur": "mr", "nashik": "mr", "ahmedabad": "gu", "surat": "gu", "kolkata": "bn", "hyderabad": "te",
        "chennai": "ta", "bhubaneswar": "or", "lucknow": "hi", "kanpur": "hi", "patna": "hi", "gorakhpur": "hi",
        "bhopal": "hi", "jaipur": "hi", "jammu": "hi", "srinagar": "ur"}

ROAD_CLASS = {"motorway": 0, "trunk": 0, "primary": 1, "secondary": 2, "tertiary": 3, "motorway_link": 3,
              "trunk_link": 3, "primary_link": 3, "secondary_link": 3, "tertiary_link": 4, "unclassified": 4,
              "residential": 4, "living_street": 4}
GREEN = {("leisure", "park"), ("leisure", "garden"), ("leisure", "golf_course"), ("leisure", "nature_reserve"),
         ("landuse", "forest"), ("landuse", "grass"), ("landuse", "recreation_ground"), ("landuse", "meadow"),
         ("landuse", "village_green"), ("natural", "wood"), ("natural", "scrub"), ("natural", "grassland"),
         ("boundary", "protected_area")}
WATER = {("natural", "water"), ("waterway", "riverbank"), ("landuse", "reservoir"), ("landuse", "basin"),
         ("water", "river"), ("water", "lake"), ("water", "pond")}
SIGHTS = {"attraction", "museum", "zoo", "theme_park", "aquarium"}
HISTORIC = {"monument", "memorial", "fort", "castle", "ruins", "archaeological_site", "tomb", "city_gate"}
METRO_KINDS = {"subway", "light_rail", "monorail"}


def category(tags) -> str | None:
    """What kind of landmark a named object is, or None."""
    a = tags.get("amenity")
    if a == "hospital":
        return "hospital"
    if a == "place_of_worship":
        return "worship"
    if a in ("university", "college"):
        return "education"
    if a == "bus_station" or (tags.get("public_transport") == "station" and tags.get("bus") == "yes"):
        return "bus"
    if tags.get("aeroway") in ("aerodrome", "terminal"):
        return "airport"
    if tags.get("railway") in ("station", "halt"):
        metro = (tags.get("station") in METRO_KINDS or any(tags.get(k) == "yes" for k in METRO_KINDS)
                 or "metro" in (tags.get("network") or "").lower())
        return None if metro else "rail"
    if tags.get("shop") == "mall":
        return "mall"
    if tags.get("tourism") in SIGHTS or tags.get("historic") in HISTORIC or tags.get("leisure") == "stadium":
        return "sight"
    return None


def area_kind(tags) -> str | None:
    for k, v in tags:
        if (k, v) in WATER:
            return "water"
    for k, v in tags:
        if (k, v) in GREEN:
            return "green"
    return None


def boxes_of(specs: list[Path], margin_km: float = MARGIN_KM) -> dict[str, dict]:
    """{metro line: {bbox, area}} for every mapped line of the specs, from their drawings (data/corridors/*.geojson)."""
    from . import corridor_draw as D
    out = {}
    for sp in specs:
        spec = D.load_spec(sp)
        path = config.REPO_ROOT / spec["out"]
        fc = json.loads(path.read_text(encoding="utf-8"))
        by: dict[str, list] = {}
        for f in fc.get("features") or []:
            pr = f.get("properties") or {}
            # a mapped line's pieces, or a drawn package's line (corridor_draw.py)
            if (pr.get("feature") in ("segment", None) and pr.get("metro_line")
                    and f["geometry"]["type"] == "LineString"):
                by.setdefault(pr["metro_line"], []).extend(f["geometry"]["coordinates"])
        for lid, pts in by.items():
            lons, lats = [p[0] for p in pts], [p[1] for p in pts]
            dlat = margin_km / 110.574
            dlon = margin_km / (111.320 * math.cos(math.radians(sum(lats) / len(lats))))
            out[lid] = {"bbox": (min(lons) - dlon, min(lats) - dlat, max(lons) + dlon, max(lats) + dlat),
                        "area": spec.get("area")}
    return out


def extract(pbf: Path, boxes: dict[str, dict], out_dir: Path | None = None, log=print) -> dict[str, Path]:
    """One pass over the extract for all boxes; one basemap file per box."""
    import tempfile
    import osmium

    out_dir = Path(out_dir or OUT_DIR)
    names = list(boxes)
    bb = [boxes[n]["bbox"] for n in names]
    lang = {n: LANG.get(boxes[n].get("area") or "", "hi") for n in names}
    data = {n: {"roads": [], "areas": [], "waterways": [], "landmarks": [], "places": []} for n in names}

    def where(lon, lat):
        return [i for i, (w, s, e, n) in enumerate(bb) if w <= lon <= e and s <= lat <= n]

    def where_any(pts):
        hit = set()
        for x, y in pts[:: max(1, len(pts) // 12)] + pts[-1:]:
            hit.update(where(x, y))
        return hit

    def local(tags, i):
        return tags.get(f"name:{lang[names[i]]}") or ""

    def add_point(tags, lon, lat, weight=0.0):
        nm = tags.get("name:en") or tags.get("name")
        if not nm:
            return
        hit = where(lon, lat)
        if not hit:
            return
        cat = category(tags)
        place = tags.get("place")
        w = weight + (1.0 if tags.get("wikidata") else 0.0)
        for i in hit:
            if cat:
                data[names[i]]["landmarks"].append([cat, nm, local(tags, i), round(lon, 6), round(lat, 6),
                                                    round(w, 2)])
            if place in ("suburb", "town", "city", "quarter", "neighbourhood", "village", "locality"):
                rank = {"city": 0, "town": 0, "suburb": 0, "quarter": 1, "neighbourhood": 1, "village": 1}.get(place, 2)
                data[names[i]]["places"].append([nm, rank, round(lon, 6), round(lat, 6), local(tags, i)])

    with tempfile.TemporaryDirectory() as td:
        # node locations for every node; only tagged objects with a key that matters reach Python (filters run in C++)
        keys = ("name", "name:en", "highway", "waterway", "leisure", "landuse", "natural", "water", "boundary",
                "amenity", "railway", "tourism", "historic", "shop", "aeroway", "place")
        fp = (osmium.FileProcessor(str(pbf))
              .with_locations(f"sparse_file_array,{td}/nodes.idx")
              .with_areas(osmium.filter.KeyFilter("leisure", "landuse", "natural", "water", "waterway", "boundary",
                                                  "amenity", "tourism", "historic", "shop", "aeroway", "place"))
              .with_filter(osmium.filter.EmptyTagFilter())
              .with_filter(osmium.filter.KeyFilter(*keys)))
        for o in fp:
            if o.is_node():
                if o.tags and (o.tags.get("name") or o.tags.get("name:en")) and o.location.valid():
                    add_point(o.tags, o.location.lon, o.location.lat)
            elif o.is_way():
                tags = o.tags
                hw, ww = tags.get("highway"), tags.get("waterway")
                cls = ROAD_CLASS.get(hw) if tags.get("area") != "yes" else None
                if cls is None and ww not in ("river", "canal"):
                    continue
                try:
                    pts = [(n.lon, n.lat) for n in o.nodes if n.location.valid()]
                except osmium.InvalidLocationError:
                    continue
                if len(pts) < 2:
                    continue
                hit = where_any(pts)
                for i in hit:
                    nm = tags.get("name:en") or tags.get("name") or ""
                    coords = [[round(x, 6), round(y, 6)] for x, y in pts]
                    if cls is not None:
                        data[names[i]]["roads"].append([cls, nm, local(tags, i), coords])
                    else:
                        data[names[i]]["waterways"].append([nm, coords])
            elif o.is_area():
                tags = o.tags
                kind = area_kind(tags)
                named = bool(tags.get("name") or tags.get("name:en"))
                cat = category(tags) if named else None
                place = named and tags.get("place")
                if not kind and not cat and not place:
                    continue
                rings = []
                try:
                    for outer in o.outer_rings():
                        rings.append([(n.lon, n.lat) for n in outer if n.location.valid()])
                except osmium.InvalidLocationError:
                    continue
                rings = [r for r in rings if len(r) >= 4]
                if not rings:
                    continue
                allpts = [p for r in rings for p in r]
                hit = where_any(allpts)
                if not hit:
                    continue
                if cat or place:
                    lon = sum(p[0] for p in rings[0]) / len(rings[0])
                    lat = sum(p[1] for p in rings[0]) / len(rings[0])
                    add_point(tags, lon, lat, weight=min(2.0, _area_ha(rings[0]) / 50.0))
                if kind:
                    ha = sum(_area_ha(r) for r in rings)
                    if ha < (1.0 if kind == "green" else 0.3):
                        continue
                    for i in hit:
                        data[names[i]]["areas"].append([kind, [[[round(x, 6), round(y, 6)] for x, y in r]
                                                               for r in rings]])
    made = {}
    out_dir.mkdir(parents=True, exist_ok=True)
    for i, n in enumerate(names):
        d = data[n]
        blob = {"source": Path(pbf).name, "made_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                "bbox": [round(x, 6) for x in bb[i]], "lang": lang[n], "licence": "ODbL",
                "attribution": "Map data © OpenStreetMap contributors", **d}
        p = out_dir / f"{n}.json.gz"
        with gzip.open(p, "wt", encoding="utf-8") as f:
            json.dump(blob, f, ensure_ascii=False, separators=(",", ":"))
        made[n] = p
        log(f"{n}: {len(d['roads'])} roads, {len(d['areas'])} areas, {len(d['waterways'])} waterways, "
            f"{len(d['landmarks'])} landmarks, {len(d['places'])} places")
    return made


def _area_ha(ring) -> float:
    """a ring's area in hectares (equirectangular, good enough for a size threshold)"""
    if len(ring) < 3:
        return 0.0
    lat0 = math.radians(sum(p[1] for p in ring) / len(ring))
    kx, ky = 111320.0 * math.cos(lat0), 110574.0
    a = 0.0
    for (x1, y1), (x2, y2) in zip(ring, ring[1:] + ring[:1]):
        a += (x1 * kx) * (y2 * ky) - (x2 * kx) * (y1 * ky)
    return abs(a) / 2 / 10000.0


def load(metro_line: str, directory: Path | None = None) -> dict | None:
    p = Path(directory or OUT_DIR) / f"{metro_line}.json.gz"
    if not p.exists():
        return None
    with gzip.open(p, "rt", encoding="utf-8") as f:
        return json.load(f)
