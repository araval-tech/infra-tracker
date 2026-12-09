"""Local OpenStreetMap for corridor drawing: one area's roads and named points, read from an extract on disk.

    uv run --frozen tracker corridors osm-extract data/osm/gujarat-latest.osm.pbf --area ahmedabad

writes data/osm/<area>.json.gz (git-ignored, rebuilt from the extract in about a minute):

    {source, bytes, sha256, bbox [w, s, e, n], made_at,
     roads  [{id, hw, name, ref, nodes [[osm node id, lon, lat], ...], lanes?, width?, oneway?, dual_carriageway?,
            bridge?}]  highway ways, the router's graph, and main railway lines (hw "rail")
     points [{id, name, names [other names], kind, tag, lon, lat}]          every named node / way in the box, and
            one point per locality an object's address names (kind "address": "Prakash Nagar, Ghodasar" on a
            hospital gives two), the weakest evidence the matcher uses}

The extract is downloaded by hand (Geofabrik and download.openstreetmap.fr disallow *.osm.pbf for robots); nothing
here touches the network: no Nominatim, Overpass or any other online geocoder or router.
Map data © OpenStreetMap contributors (ODbL).
"""
from __future__ import annotations

import gzip
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

from . import config

OSM_DIR = config.DATA_DIR / "osm"
# areas a drawing can ask for: [west, south, east, north]
AREAS = {
    "ahmedabad": (72.25, 22.80, 72.85, 23.30),
}
# roads kept for the router (it uses the major classes; the rest are a fallback and the "dead end" search)
ROAD_CLASSES = {"motorway", "motorway_link", "trunk", "trunk_link", "primary", "primary_link", "secondary",
                "secondary_link", "tertiary", "tertiary_link", "unclassified", "residential", "living_street",
                "service", "road"}
# railway=rail ways are kept too (class "rail"; "rail_freight" for freight corridors), for a stretch the spec says
# follows the railway
RAIL_SERVICE_SKIP = {"siding", "spur", "yard", "crossover"}
WIDTH_KEYS = ("lanes", "width", "oneway", "dual_carriageway", "bridge")
NAME_KEYS = ("name:en", "alt_name", "old_name", "official_name", "short_name", "loc_name", "alt_name:en")
# the tag that says what a named object is, most telling first
KIND_KEYS = ("place", "railway", "public_transport", "junction", "leisure", "amenity", "landuse", "highway",
             "building", "shop", "office", "tourism", "historic", "man_made", "natural", "waterway", "bridge")


def area_path(area: str) -> Path:
    return OSM_DIR / f"{area}.json.gz"


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _kind(tags) -> tuple[str, str]:
    for k in KIND_KEYS:
        v = tags.get(k)
        if v:
            return k, v
    return "", ""


ADDR_KEYS = ("addr:suburb", "addr:neighbourhood", "addr:quarter", "addr:place", "addr:city_district", "addr:full")
ADDR_SKIP = {"ahmedabad", "gujarat", "india", "amdavad", "gandhinagar"}


def address_parts(tags) -> list[tuple[str, str]]:
    """The locality names an address carries: [(name, key)], e.g. addr:full "Vishalnagar, Isanpur" -> Vishalnagar,
    Isanpur. Only short word-only parts (no house numbers, no "Opp. ..." descriptions)."""
    out, seen = [], set()
    for k in ADDR_KEYS:
        v = tags.get(k)
        if not v:
            continue
        for part in v.split(","):
            p = " ".join(part.split())
            low = p.lower()
            if (not p or any(ch.isdigit() for ch in p) or len(p) < 4 or len(p.split()) > 3 or low in ADDR_SKIP
                    or low.startswith(("opp", "near", "nr.", "b/h", "behind", "beside", "above", "below"))):
                continue
            if low not in seen:
                seen.add(low)
                out.append((p, k))
    return out


def extract(pbf: Path, area: str, bbox: tuple[float, float, float, float] | None = None,
            out: Path | None = None) -> dict:
    """Read the extract once and keep what lies in the box; returns counts. Needs the `osmium` package (pyosmium)."""
    import osmium

    w, s, e, n = bbox or AREAS[area]

    def inside(lon: float, lat: float) -> bool:
        return w <= lon <= e and s <= lat <= n

    roads: list[dict] = []
    points: list[dict] = []

    def named(tags) -> tuple[str, list[str]] | None:
        nm = tags.get("name") or tags.get("name:en")
        if not nm:
            return None
        others = []
        for k in NAME_KEYS:
            v = tags.get(k)
            if v:
                others += [x.strip() for x in v.split(";") if x.strip() and x.strip() != nm]
        return nm, others

    def add(oid: str, tags, lon: float, lat: float) -> None:
        nn = named(tags)
        if nn:
            k, v = _kind(tags)
            points.append({"id": oid, "name": nn[0], "names": nn[1], "kind": k, "tag": f"{k}={v}" if k else "",
                           "lon": round(lon, 7), "lat": round(lat, 7)})
        for part, key in address_parts(tags):
            points.append({"id": oid, "name": part, "names": [], "kind": "address", "tag": key,
                           "lon": round(lon, 7), "lat": round(lat, 7)})

    class H(osmium.SimpleHandler):
        def node(self, o):
            if not o.location.valid():
                return
            lon, lat = o.location.lon, o.location.lat
            if inside(lon, lat):
                add(f"node/{o.id}", o.tags, lon, lat)

        def way(self, o):
            try:
                pts = [(nd.ref, nd.location.lon, nd.location.lat) for nd in o.nodes if nd.location.valid()]
            except osmium.InvalidLocationError:
                return
            if not pts or not any(inside(x, y) for _r, x, y in pts):
                return
            tags = o.tags
            hw = tags.get("highway")
            if hw in ROAD_CLASSES and tags.get("area") != "yes":
                rec = {"id": o.id, "hw": hw, "name": tags.get("name") or "", "ref": tags.get("ref") or "",
                       "nodes": [[r, round(x, 7), round(y, 7)] for r, x, y in pts]}
                for k in WIDTH_KEYS:  # how wide the road is, for the router's wide-road rule
                    if tags.get(k):
                        rec[k] = tags.get(k)
                roads.append(rec)
                return
            if tags.get("railway") == "rail" and tags.get("service") not in RAIL_SERVICE_SKIP:
                freight = tags.get("usage") == "freight" or "freight" in (tags.get("name") or "").lower()
                roads.append({"id": o.id, "hw": "rail_freight" if freight else "rail", "name": tags.get("name") or "",
                              "ref": tags.get("ref") or "",
                              "nodes": [[r, round(x, 7), round(y, 7)] for r, x, y in pts]})
                return
            if hw and tags.get("area") != "yes":
                return  # any other named highway (under construction, footway ...) is a line, not a point
            ring = pts[:-1] if len(pts) > 2 and pts[0][0] == pts[-1][0] else pts
            lon = sum(x for _r, x, _y in ring) / len(ring)
            lat = sum(y for _r, _x, y in ring) / len(ring)
            add(f"way/{o.id}", tags, lon, lat)

    H().apply_file(str(pbf), locations=True, idx="flex_mem", filters=[osmium.filter.EmptyTagFilter()])
    data = {"source": Path(pbf).name, "bytes": Path(pbf).stat().st_size, "sha256": _sha256(Path(pbf)),
            "bbox": [w, s, e, n], "made_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "licence": "ODbL", "attribution": "Map data © OpenStreetMap contributors",
            "roads": roads, "points": points}
    out = out or area_path(area)
    out.parent.mkdir(parents=True, exist_ok=True)
    with gzip.open(out, "wt", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, separators=(",", ":"))
    return {"out": str(out), "roads": len(roads), "points": len(points), "sha256": data["sha256"]}


def load(area: str, path: Path | None = None) -> dict:
    p = path or area_path(area)
    if not p.exists():
        raise FileNotFoundError(f"{p} missing: run `tracker corridors osm-extract <extract.osm.pbf> --area {area}`")
    with gzip.open(p, "rt", encoding="utf-8") as f:
        return json.load(f)


# ------------------------------------------------------------------------------------------------ metro lines, all India
METRO_WORDS = ("metro", "mrts", "rrts", "namo bharat", "regional rapid", "monorail", "metrolite", "metro neo",
               "light rail", "subway")
METRO_KINDS = {"subway", "light_rail", "monorail"}
WAY_KEYS = ("name", "name:en", "ref", "railway", "construction", "proposed", "construction:railway",
            "proposed:railway", "network", "operator", "colour", "layer", "bridge", "tunnel", "service", "usage",
            "start_date", "opening_date")
STATION_KEYS = ("name", "name:en", "railway", "station", "public_transport", "construction", "proposed",
                "construction:railway", "subway", "light_rail", "monorail", "network", "operator", "ref")


def _metroish(tags) -> bool:
    text = " ".join((tags.get(k) or "") for k in ("name", "name:en", "network", "operator", "description")).lower()
    return any(w in text for w in METRO_WORDS)


def metro_way(tags) -> bool:
    """A way of a metro, light-rail, monorail or regional rapid line: running, being built or proposed."""
    rw = tags.get("railway")
    if rw in METRO_KINDS:
        return True
    if rw in ("construction", "proposed", "planned", "abandoned_construction"):
        kind = tags.get("construction") or tags.get("proposed") or tags.get("construction:railway") or \
            tags.get("proposed:railway") or ""
        return kind in METRO_KINDS or _metroish(tags)
    return rw == "rail" and _metroish(tags)


def metro_relation(tags) -> bool:
    route = tags.get("route") or tags.get("route_master") or ""
    if route in METRO_KINDS:
        return True
    return route in ("train", "railway", "tracks", "construction", "proposed") and _metroish(tags)


def metro_station(tags) -> bool:
    rw, pt = tags.get("railway"), tags.get("public_transport")
    kind = tags.get("station") or tags.get("construction") or tags.get("proposed") or tags.get("construction:railway") or ""
    if rw in ("station", "halt", "stop") and (kind in METRO_KINDS or _metroish(tags)
                                              or any(tags.get(k) == "yes" for k in METRO_KINDS)):
        return True
    if rw in ("construction", "proposed") and (kind == "station" or tags.get("construction:railway") == "station"):
        return True
    return pt == "station" and (any(tags.get(k) == "yes" for k in METRO_KINDS) or _metroish(tags))


def extract_metro(pbf: Path, out: Path | None = None, log=print) -> dict:
    """Every metro / light-rail / monorail / RRTS way, route relation and station in an extract (built, being built
    or proposed), read in place in four filtered passes (relations; ways; their nodes; station nodes) so a whole-
    country file needs no node index -> data/osm/metro-<extract>.json.gz:
        {source, bytes, made_at, ways [{id, tags, coords}], relations [{id, tags, ways [ids]}],
         stations [{id, tags, lon, lat}]}"""
    import osmium

    pbf = Path(pbf)
    rels: list[dict] = []
    member_ways: set[int] = set()
    for r in osmium.FileProcessor(str(pbf), osmium.osm.RELATION).with_filter(osmium.filter.EmptyTagFilter()):
        tags = r.tags
        if metro_relation(tags):
            ways = [m.ref for m in r.members if m.type == "w"]
            rels.append({"id": r.id, "tags": {k: tags.get(k) for k in ("name", "name:en", "ref", "route", "network",
                                                                       "operator", "colour", "state", "type")
                                               if tags.get(k)}, "ways": ways})
            member_ways.update(ways)
    log(f"metro scan: {len(rels)} route relations, {len(member_ways)} member ways")
    ways: list[dict] = []
    need: set[int] = set()
    for w in osmium.FileProcessor(str(pbf), osmium.osm.WAY).with_filter(osmium.filter.KeyFilter("railway")):
        tags = w.tags
        if metro_way(tags) or w.id in member_ways:
            refs = [n.ref for n in w.nodes]
            ways.append({"id": w.id, "tags": {k: tags.get(k) for k in WAY_KEYS if tags.get(k)}, "refs": refs})
            need.update(refs)
    log(f"metro scan: {len(ways)} ways, {len(need)} nodes to place")
    loc: dict[int, tuple[float, float]] = {}
    for n in osmium.FileProcessor(str(pbf), osmium.osm.NODE).with_filter(osmium.filter.IdFilter(need)):
        if n.location.valid():
            loc[n.id] = (round(n.location.lon, 7), round(n.location.lat, 7))
    stations: list[dict] = []
    for n in osmium.FileProcessor(str(pbf), osmium.osm.NODE).with_filter(osmium.filter.KeyFilter("railway", "public_transport")):
        tags = n.tags
        if n.location.valid() and metro_station(tags):
            stations.append({"id": f"node/{n.id}", "tags": {k: tags.get(k) for k in STATION_KEYS if tags.get(k)},
                             "lon": round(n.location.lon, 7), "lat": round(n.location.lat, 7)})
    for w in ways:
        w["coords"] = [list(loc[r]) for r in w.pop("refs") if r in loc]
    data = {"source": pbf.name, "bytes": pbf.stat().st_size,
            "made_at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "licence": "ODbL",
            "attribution": "Map data © OpenStreetMap contributors", "ways": ways, "relations": rels,
            "stations": stations}
    out = out or OSM_DIR / f"metro-{pbf.name.split('.')[0]}.json.gz"
    out.parent.mkdir(parents=True, exist_ok=True)
    with gzip.open(out, "wt", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, separators=(",", ":"))
    return {"out": str(out), "ways": len(ways), "relations": len(rels), "stations": len(stations)}


def load_metro(path: Path | None = None) -> dict:
    """The newest metro scan (extract_metro) in data/osm/."""
    if path is None:
        found = sorted(OSM_DIR.glob("metro-*.json.gz"), key=lambda p: p.stat().st_mtime)
        if not found:
            raise FileNotFoundError(f"no metro scan in {OSM_DIR}: run `tracker corridors osm-metro <india.osm.pbf>`")
        path = found[-1]
    with gzip.open(path, "rt", encoding="utf-8") as f:
        return json.load(f)
