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
METRO_WORDS = ("metro", "mrts", "rrts", "namo bharat", "rapidx", "regional rapid", "monorail", "metrolite",
               "metro neo", "light rail", "subway")
METRO_KINDS = {"subway", "light_rail", "monorail"}
# the tags kept (and every name:*, the names in other languages): what the corridor drawings read, and what the metro
# step (sources/metro_osm.py) matches lines and names stations by
WAY_KEYS = ("name", "ref", "railway", "construction", "proposed", "construction:railway", "proposed:railway",
            "network", "operator", "colour", "layer", "bridge", "tunnel", "service", "usage", "start_date",
            "opening_date", "line", "description", "construction:name", "construction:ref", "route_name")
STATION_KEYS = ("name", "alt_name", "old_name", "official_name", "railway", "station", "public_transport",
                "construction", "proposed", "construction:railway", "proposed:railway", "construction:public_transport",
                "proposed:public_transport", "subway", "light_rail", "monorail", "train", "network", "operator", "ref",
                "note", "wikidata", "start_date")
RELATION_KEYS = ("name", "ref", "route", "route_master", "disused:route", "network", "operator", "colour", "state",
                 "type")
# lifecycle-prefixed station tags: a station being built or proposed mapped as `construction:railway=station` (or
# `proposed:...`) with no plain railway=* tag, as Namma Metro's stations under works are
LIFECYCLE_STATION = ("construction:railway", "proposed:railway", "planned:railway", "construction:public_transport",
                     "proposed:public_transport")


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
        # works of no stated kind are kept when named ("Tughlakabad to Domestic Airport (Phase-4)", the Golden
        # Line's underground stretch): a spec ties them to its line by name and position, never the scan
        return kind in METRO_KINDS or _metroish(tags) or (not kind and bool(tags.get("name") or tags.get("name:en")))
    return rw == "rail" and _metroish(tags)


def metro_relation(tags) -> bool:
    # a line whose service is suspended keeps its route as `disused:route` (Mumbai's monorail, 2026)
    route = tags.get("route") or tags.get("route_master") or tags.get("disused:route") or ""
    if route in METRO_KINDS:
        return True
    return route in ("train", "railway", "tracks", "construction", "proposed") and _metroish(tags)


def metro_station(tags) -> bool:
    rw, pt = tags.get("railway"), tags.get("public_transport")
    kind = tags.get("station") or tags.get("construction") or tags.get("proposed") or tags.get("construction:railway") or ""
    if rw in ("station", "halt", "stop") and (kind in METRO_KINDS or _metroish(tags)
                                              or any(tags.get(k) == "yes" for k in METRO_KINDS)):
        return True
    if rw in ("construction", "proposed") and (kind in ("station", "halt", "stop")
                                               or tags.get("construction:railway") == "station"):
        # a station (or its stop position, as Mumbai's lines under works are mapped) being built or proposed
        return True
    if not rw and any(tags.get(k) == "station" for k in LIFECYCLE_STATION):
        # a metro station under works or proposed, tagged with lifecycle prefixes only (never a suburban railway's:
        # those say train=yes and name no metro)
        return any(tags.get(k) == "yes" for k in METRO_KINDS) or _metroish(tags)
    return pt == "station" and (any(tags.get(k) == "yes" for k in METRO_KINDS) or _metroish(tags))


def _kept(tags, keys) -> dict:
    """The tags asked for, and every name:* (a station's Hindi name is its name:hi)."""
    return {t.k: t.v for t in tags if t.v and (t.k in keys or t.k.startswith("name:"))}


def extract_metro(pbf: Path, out: Path | None = None, log=print) -> dict:
    """Every metro / light-rail / monorail / RRTS way, route relation and station in an extract (built, being built
    or proposed), read in place in four filtered passes (relations; ways; their nodes; station nodes) so a whole-
    country file needs no node index -> data/osm/metro-<extract>.json.gz:
        {source, bytes, made_at, osm_base, ways [{id, tags, coords}],
         relations [{id, tags, ways [ids], roles [each way's role]}],
         stations [{id ("node/<id>", or "way/<id>" for a station mapped as an area: the centre of its box), tags,
                    lon, lat}]}
    `osm_base` is the extract's own data timestamp (its header's replication timestamp). The metro step reads this
    file in place of an Overpass query (sources/metro_osm.py)."""
    import osmium

    pbf = Path(pbf)
    rels: list[dict] = []
    member_ways: set[int] = set()
    for r in osmium.FileProcessor(str(pbf), osmium.osm.RELATION).with_filter(osmium.filter.EmptyTagFilter()):
        tags = r.tags
        if metro_relation(tags):
            members = [(m.ref, m.role) for m in r.members if m.type == "w"]
            rels.append({"id": r.id, "tags": _kept(tags, RELATION_KEYS), "ways": [m[0] for m in members],
                         "roles": [m[1] for m in members]})
            member_ways.update(m[0] for m in members)
    log(f"metro scan: {len(rels)} route relations, {len(member_ways)} member ways")
    ways: list[dict] = []
    station_ways: list[dict] = []      # a station mapped as an area: placed at the centre of its box, as Overpass did
    need: set[int] = set()
    for w in osmium.FileProcessor(str(pbf), osmium.osm.WAY).with_filter(
            osmium.filter.KeyFilter("railway", "public_transport", *LIFECYCLE_STATION)):
        tags = w.tags
        if metro_way(tags) or w.id in member_ways:
            refs = [n.ref for n in w.nodes]
            ways.append({"id": w.id, "tags": _kept(tags, WAY_KEYS), "refs": refs})
            need.update(refs)
        elif metro_station(tags):
            refs = [n.ref for n in w.nodes]
            station_ways.append({"id": f"way/{w.id}", "tags": _kept(tags, STATION_KEYS), "refs": refs})
            need.update(refs)
    log(f"metro scan: {len(ways)} ways, {len(station_ways)} station areas, {len(need)} nodes to place")
    loc: dict[int, tuple[float, float]] = {}
    for n in osmium.FileProcessor(str(pbf), osmium.osm.NODE).with_filter(osmium.filter.IdFilter(need)):
        if n.location.valid():
            loc[n.id] = (round(n.location.lon, 7), round(n.location.lat, 7))
    stations: list[dict] = []
    for sw in station_ways:
        pts = [loc[r] for r in sw.pop("refs") if r in loc]
        if pts:
            sw["lon"] = round((min(p[0] for p in pts) + max(p[0] for p in pts)) / 2, 7)
            sw["lat"] = round((min(p[1] for p in pts) + max(p[1] for p in pts)) / 2, 7)
            stations.append(sw)
    for n in osmium.FileProcessor(str(pbf), osmium.osm.NODE).with_filter(osmium.filter.KeyFilter("railway", "public_transport",
                                                                                                  *LIFECYCLE_STATION)):
        tags = n.tags
        if n.location.valid() and metro_station(tags):
            stations.append({"id": f"node/{n.id}", "tags": _kept(tags, STATION_KEYS),
                             "lon": round(n.location.lon, 7), "lat": round(n.location.lat, 7)})
    for w in ways:
        w["coords"] = [list(loc[r]) for r in w.pop("refs") if r in loc]
    data = {"source": pbf.name, "bytes": pbf.stat().st_size,
            "made_at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "osm_base": extract_timestamp(pbf),
            "licence": "ODbL",
            "attribution": "Map data © OpenStreetMap contributors", "ways": ways, "relations": rels,
            "stations": stations}
    out = out or OSM_DIR / f"metro-{pbf.name.split('.')[0]}.json.gz"
    out.parent.mkdir(parents=True, exist_ok=True)
    with gzip.open(out, "wt", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, separators=(",", ":"))
    return {"out": str(out), "ways": len(ways), "relations": len(rels), "stations": len(stations)}


def extract_timestamp(pbf: Path) -> str | None:
    """The extract's data timestamp from its header (osmosis_replication_timestamp, e.g. "2026-12-08T21:21:32Z")."""
    import osmium

    reader = osmium.io.Reader(str(pbf), osmium.osm.osm_entity_bits.NOTHING)
    try:
        h = reader.header()
        return h.get("osmosis_replication_timestamp") or h.get("timestamp") or None
    finally:
        reader.close()


def load_metro(path: Path | None = None) -> dict:
    """The newest metro scan (extract_metro) in data/osm/."""
    if path is None:
        found = sorted(OSM_DIR.glob("metro-*.json.gz"), key=lambda p: p.stat().st_mtime)
        if not found:
            raise FileNotFoundError(f"no metro scan in {OSM_DIR}: run `tracker corridors osm-metro <india.osm.pbf>`")
        path = found[-1]
    with gzip.open(path, "rt", encoding="utf-8") as f:
        return json.load(f)


# ------------------------------------------------------------------------------------------------ many areas, one pass
MAJOR_ROADS = {"motorway", "motorway_link", "trunk", "trunk_link", "primary", "primary_link", "secondary",
               "secondary_link", "tertiary", "tertiary_link"}
CITY_AREAS = {  # [west, south, east, north]: the cities (and RRTS corridors) of the metro lines OSM routes miss
    "ncr": (76.70, 28.25, 77.60, 29.00), "rrts-panipat": (76.85, 28.55, 77.30, 29.75),
    "rrts-snb": (76.35, 27.85, 77.30, 28.70), "mumbai": (72.75, 18.85, 73.25, 19.35),
    "pune": (73.70, 18.40, 74.05, 18.70), "bengaluru": (77.40, 12.80, 77.80, 13.25),
    "kanpur": (80.20, 26.35, 80.45, 26.55), "bhopal": (77.30, 23.15, 77.50, 23.35),
    "patna": (84.95, 25.55, 85.25, 25.68), "jammu": (74.75, 32.62, 74.98, 32.80),
    "srinagar": (74.70, 34.00, 74.90, 34.15), "gorakhpur": (83.30, 26.70, 83.45, 26.82),
    "lucknow": (80.85, 26.75, 81.05, 26.95), "kolkata": (88.25, 22.40, 88.55, 22.85),
    "hyderabad": (78.25, 17.15, 78.70, 17.60), "jaipur": (75.65, 26.78, 75.95, 27.05),
    "nagpur": (78.85, 20.85, 79.32, 21.30), "nashik": (73.68, 19.90, 73.92, 20.10),
    "bhubaneswar": (85.70, 20.15, 85.95, 20.50), "surat": (72.72, 21.08, 72.98, 21.26),
    "agra": (77.90, 27.10, 78.12, 27.28), "chennai": (80.05, 12.78, 80.33, 13.22),
    "kochi": (76.22, 9.92, 76.45, 10.12),
}


def extract_areas(pbf: Path, areas: dict | None = None, classes=MAJOR_ROADS, log=print) -> dict:
    """Several areas of a large extract in one read (node locations in a temporary file index, so a whole country
    needs little memory): data/osm/<area>.json.gz each, as extract() writes, with the major roads only."""
    import tempfile
    import osmium

    areas = areas or CITY_AREAS
    roads = {a: [] for a in areas}
    points = {a: [] for a in areas}

    def where(lon, lat):
        return [a for a, (w, s, e, n) in areas.items() if w <= lon <= e and s <= lat <= n]

    def add(oid, tags, lon, lat):
        hit = where(lon, lat)
        if not hit:
            return
        nm = tags.get("name") or tags.get("name:en")
        recs = []
        if nm:
            others = [x.strip() for k in NAME_KEYS for x in (tags.get(k) or "").split(";") if x.strip() and x.strip() != nm]
            k, v = _kind(tags)
            recs.append({"id": oid, "name": nm, "names": others, "kind": k, "tag": f"{k}={v}" if k else "",
                         "lon": round(lon, 7), "lat": round(lat, 7)})
        for part, key in address_parts(tags):
            recs.append({"id": oid, "name": part, "names": [], "kind": "address", "tag": key,
                         "lon": round(lon, 7), "lat": round(lat, 7)})
        for a in hit:
            points[a].extend(recs)

    class H(osmium.SimpleHandler):
        def node(self, o):
            if o.location.valid() and (o.tags.get("name") or any(o.tags.get(k) for k in ADDR_KEYS)):
                add(f"node/{o.id}", o.tags, o.location.lon, o.location.lat)

        def way(self, o):
            tags = o.tags
            hw = tags.get("highway")
            rail = tags.get("railway") == "rail" and tags.get("service") not in RAIL_SERVICE_SKIP
            named = tags.get("name") and not hw
            if not (hw in classes or rail or named):
                return
            try:
                pts = [(nd.ref, nd.location.lon, nd.location.lat) for nd in o.nodes if nd.location.valid()]
            except osmium.InvalidLocationError:
                return
            if not pts:
                return
            hit = set()
            for _r, x, y in pts[:: max(1, len(pts) // 8)] + [pts[-1]]:
                hit.update(where(x, y))
            if not hit:
                return
            if hw in classes or rail:
                rec = {"id": o.id, "hw": hw if hw in classes else ("rail_freight" if tags.get("usage") == "freight" or
                                                                    "freight" in (tags.get("name") or "").lower() else "rail"),
                       "name": tags.get("name") or "", "ref": tags.get("ref") or "",
                       "nodes": [[r, round(x, 7), round(y, 7)] for r, x, y in pts]}
                for k in WIDTH_KEYS:
                    if tags.get(k):
                        rec[k] = tags.get(k)
                for a in hit:
                    roads[a].append(rec)
            elif named:
                ring = pts[:-1] if len(pts) > 2 and pts[0][0] == pts[-1][0] else pts
                add(f"way/{o.id}", tags, sum(p[1] for p in ring) / len(ring), sum(p[2] for p in ring) / len(ring))

    with tempfile.TemporaryDirectory() as td:
        H().apply_file(str(pbf), locations=True, idx=f"sparse_file_array,{td}/nodes.idx",
                       filters=[osmium.filter.EmptyTagFilter()])
    out = {}
    for a, box in areas.items():
        data = {"source": Path(pbf).name, "bytes": Path(pbf).stat().st_size, "sha256": None, "bbox": list(box),
                "made_at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "licence": "ODbL",
                "attribution": "Map data © OpenStreetMap contributors", "roads": roads[a], "points": points[a]}
        p = area_path(a)
        p.parent.mkdir(parents=True, exist_ok=True)
        with gzip.open(p, "wt", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, separators=(",", ":"))
        out[a] = {"roads": len(roads[a]), "points": len(points[a])}
        log(f"{a}: {out[a]}")
    return out
