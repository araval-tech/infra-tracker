#!/usr/bin/env python3
"""Build the official-layers basemap for the infra-tracker site.

Rebuild (run from the infra-tracker repo root; downloads the Survey of India
outline, about 7.5 MB):

    uv run --no-project --python 3.13 \
        --with shapely==2.2.0 --with pyproj==3.8.0 --with pyshp==3.1.7 \
        --with pmtiles==3.8.1 --with mapbox-vector-tile==2.2.0 \
        python app/scripts/geo/build_basemap.py

Swap in the backend's own state boundaries later (no code changes):

    ... python app/scripts/geo/build_basemap.py \
        --states path/to/states.geojson --state-name-prop name \
        [--state-code-prop code] [--states-attribution "..."]

Offline: pass --outline-zip path/to/Outline_of_India.zip, or --offline to use
the derived outline GeoJSON from a Hisaab checkout (HISAAB_DIR, default: a sibling
folder named Hisaab).

Writes to app/public/geo/:
    basemap.pmtiles     PMTiles v3, gzip MVT, z2-z8, layers `land` + `states`
    india-lo.geojson    low-resolution fallback (layer = land | states)
    states.json         [{name, code, bbox, label}] for every state/UT
    geo-manifest.json   provenance, hashes and parameters

Legal rule: India's outer boundary and coastline come ONLY from the Survey of
India (SoI) outline. State boundaries are drawn only as edges shared by two
states, clipped to the SoI polygon shrunk inward by INWARD_BUFFER_M, so no
third-party line touches or duplicates the international boundary. Each line
feature carries the two states it separates (`a`, `b`).
"""

import argparse
import datetime
import gzip
import hashlib
import io
import json
import math
import os
import unicodedata
import urllib.request
import zipfile
from pathlib import Path

import numpy as np
import shapefile  # pyshp
import shapely
from mapbox_vector_tile import encode as mvt_encode
from mapbox_vector_tile.encoder import on_invalid_geometry_make_valid
from pmtiles.tile import Compression, TileType, zxy_to_tileid
from pmtiles.writer import write as pmtiles_write
from pyproj import CRS, Transformer
from shapely.geometry import MultiLineString, MultiPolygon, Point, box, mapping, shape
from shapely.ops import linemerge, polylabel, unary_union
from shapely.prepared import prep
from shapely.strtree import STRtree

APP = Path(__file__).resolve().parents[2]  # .../infra-tracker/app
# the Hisaab project (MIT; its derived SoI outline is the --offline fallback): HISAAB_DIR, else a sibling checkout
HISAAB = Path(os.environ.get("HISAAB_DIR") or APP.parents[1] / "Hisaab")  # read-only

# --- Sources -----------------------------------------------------------------
SOI_ZIP_URL = "https://surveyofindia.gov.in/documents/Outline_of_India.zip"
SOI_PAGE = "https://surveyofindia.gov.in/pages/outline-maps-of-india"
SOI_NOTICE = "https://www.surveyofindia.gov.in/documents/ibd-vectorformat.pdf"
SOI_USAGE = "website purposes; no commercial usage permitted by SOI notice"
SOI_USAGE_FULL = ("Individual, internal, educational, research and website purposes; "
                  "no commercial usage permitted by SOI notice")
# sha256 of Outline_of_India.zip as recorded in Hisaab/data/india-display-outline.json
SOI_ZIP_SHA256 = "bf48477f01fe8addd6384490fc6f8decc9643110331ffef2c3f17e5cccd53b88"
USER_AGENT = "infra-tracker/0.1"

DEFAULT_OUTLINE_GEOJSON = HISAAB / "public/geography/india-display.geojson"
DEFAULT_STATES = HISAAB / "public/geography/funding-states.geojson"

# SoI's own projection (Outline_of_India.prj, "LCC_WGS84"). All metre work happens in it.
SOI_LCC = ("+proj=lcc +lat_0=24 +lon_0=80 +lat_1=12.472944 +lat_2=35.172806 "
           "+x_0=4000000 +y_0=4000000 +datum=WGS84 +units=m +no_defs")
WGS84 = "EPSG:4326"
MERCATOR = "EPSG:3857"

# --- Parameters --------------------------------------------------------------
ZOOMS = range(2, 9)  # 2..8 inclusive; the source is 1:16M, the client overzooms z8
EXTENT = 4096
TILE_BUFFER = 64  # tile units (4 px at 256 px tiles) of overlap clipped into each tile
TOLERANCE_PX = {2: 0.5, 3: 0.5, 4: 0.5, 5: 0.5, 6: 0.5, 7: 0.5, 8: 0.25}  # z8 is overzoomed
INWARD_BUFFER_M = 2000  # state lines stop this far inside the SoI outline
EDGE_SNAP_M = 50  # two state outlines closer than this count as one shared edge
MIN_LINE_M = 500  # drop state-line slivers shorter than this (clip leftovers near coast/border)
LO_TOLERANCE_M = 2500  # india-lo.geojson simplification (Web Mercator metres, ~0.5 px at z5)
LO_DECIMALS = 3
JSON_DECIMALS = 4
LABEL_CLUSTER_M = 3000  # state pieces closer than this count as one region when placing labels
BOUNDS = (68.0, 6.5, 97.5, 37.2)  # w, s, e, n
CENTER = (82.75, 21.85, 4)  # lon, lat, zoom

WORLD_HALF = math.pi * 6378137.0  # Web Mercator half-width in metres

# Common English names (as NHAI writes them) -> current ISO 3166-2:IN code.
# ISO changed CT->CG, OR->OD, TG->TS and UT->UK on 2023-11-23.
STATES_AND_UTS = {
    "Andaman and Nicobar Islands": "IN-AN", "Andhra Pradesh": "IN-AP",
    "Arunachal Pradesh": "IN-AR", "Assam": "IN-AS", "Bihar": "IN-BR",
    "Chandigarh": "IN-CH", "Chhattisgarh": "IN-CG",
    "Dadra and Nagar Haveli and Daman and Diu": "IN-DH", "Delhi": "IN-DL",
    "Goa": "IN-GA", "Gujarat": "IN-GJ", "Haryana": "IN-HR", "Himachal Pradesh": "IN-HP",
    "Jammu and Kashmir": "IN-JK", "Jharkhand": "IN-JH", "Karnataka": "IN-KA",
    "Kerala": "IN-KL", "Ladakh": "IN-LA", "Lakshadweep": "IN-LD",
    "Madhya Pradesh": "IN-MP", "Maharashtra": "IN-MH", "Manipur": "IN-MN",
    "Meghalaya": "IN-ML", "Mizoram": "IN-MZ", "Nagaland": "IN-NL", "Odisha": "IN-OD",
    "Puducherry": "IN-PY", "Punjab": "IN-PB", "Rajasthan": "IN-RJ", "Sikkim": "IN-SK",
    "Tamil Nadu": "IN-TN", "Telangana": "IN-TS", "Tripura": "IN-TR",
    "Uttar Pradesh": "IN-UP", "Uttarakhand": "IN-UK", "West Bengal": "IN-WB",
}
NAME_ALIASES = {
    "orissa": "Odisha", "pondicherry": "Puducherry", "uttaranchal": "Uttarakhand",
    "nct of delhi": "Delhi", "national capital territory of delhi": "Delhi",
    "andaman and nicobar": "Andaman and Nicobar Islands", "telengana": "Telangana",
    "the dadra and nagar haveli and daman and diu": "Dadra and Nagar Haveli and Daman and Diu",
    "dadra and nagar haveli and daman diu": "Dadra and Nagar Haveli and Daman and Diu",
}


# --- Small helpers -------------------------------------------------------------
def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def reproject(geom, src, dst):
    t = Transformer.from_crs(src, dst, always_xy=True)
    return shapely.transform(geom, lambda c: np.column_stack(t.transform(c[:, 0], c[:, 1])))


def flatten(geom):
    if geom is None or geom.is_empty:
        return []
    if hasattr(geom, "geoms"):
        return [part for g in geom.geoms for part in flatten(g)]
    return [geom]


def polygonal(geom) -> MultiPolygon:
    return MultiPolygon([g for g in flatten(geom) if g.geom_type == "Polygon"])


def linear(geom) -> MultiLineString:
    return MultiLineString([g for g in flatten(geom) if g.geom_type in ("LineString", "LinearRing")])


def merged_lines(geom, min_length=0.0) -> MultiLineString:
    lines = linear(geom)
    if lines.is_empty:
        return lines
    return MultiLineString([g for g in flatten(linear(linemerge(lines))) if g.length >= min_length])


def english_name(raw: str) -> str:
    plain = "".join(c for c in unicodedata.normalize("NFKD", raw) if not unicodedata.combining(c))
    plain = " ".join(plain.replace("&", " and ").split())
    for canonical in STATES_AND_UTS:
        if canonical.casefold() == plain.casefold():
            return canonical
    return NAME_ALIASES.get(plain.casefold(), plain)


def round_coords(obj, ndigits):
    if isinstance(obj, (list, tuple)):
        if obj and isinstance(obj[0], (int, float)):
            return [round(v, ndigits) for v in obj]
        return [round_coords(v, ndigits) for v in obj]
    return obj


def mercator_px(z: int) -> float:
    return 2 * WORLD_HALF / (256 * 2 ** z)


def lonlat_to_tile(lon, lat, z):
    n = 2 ** z
    x = int((lon + 180) / 360 * n)
    y = int((1 - math.asinh(math.tan(math.radians(lat))) / math.pi) / 2 * n)
    return min(max(x, 0), n - 1), min(max(y, 0), n - 1)


def tile_bounds(z, x, y):
    size = 2 * WORLD_HALF / 2 ** z
    minx = -WORLD_HALF + x * size
    maxy = WORLD_HALF - y * size
    return minx, maxy - size, minx + size, maxy


# --- Inputs ------------------------------------------------------------------------
def load_outline(args):
    """SoI outline as a WGS84 MultiPolygon, plus a provenance record."""
    data, origin = None, None
    if args.outline_zip:
        data, origin = Path(args.outline_zip).read_bytes(), f"local copy ({Path(args.outline_zip).name}) of the Survey of India download"  # no local path in the manifest
    elif not args.offline:
        try:
            req = urllib.request.Request(SOI_ZIP_URL, headers={"User-Agent": USER_AGENT})
            with urllib.request.urlopen(req, timeout=180) as resp:
                data, origin = resp.read(), "downloaded " + datetime.date.today().isoformat()
        except Exception as exc:  # noqa: BLE001 - any failure falls back to the derived file
            print(f"warning: SoI download failed ({exc}); using derived outline {args.outline_geojson}")

    if data is not None:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            member = {Path(n).suffix.lower(): n for n in z.namelist()}
            reader = shapefile.Reader(shp=io.BytesIO(z.read(member[".shp"])),
                                      shx=io.BytesIO(z.read(member[".shx"])),
                                      dbf=io.BytesIO(z.read(member[".dbf"])))
            assert len(reader) == 1, "expected a single India outline shape"
            source_crs = CRS.from_wkt(z.read(member[".prj"]).decode())
            geom = shapely.make_valid(shape(reader.shape(0).__geo_interface__))
        geom = reproject(geom, source_crs, WGS84)
        digest = sha256(data)
        if digest != SOI_ZIP_SHA256:
            print(f"warning: Outline_of_India.zip sha256 {digest} differs from the recorded {SOI_ZIP_SHA256}")
        info = {"used": "original SoI shapefile (full resolution)", "origin": origin,
                "file": "Outline_of_India.zip", "bytes": len(data), "sha256": digest,
                "sha256_expected": SOI_ZIP_SHA256, "sha256_matches": digest == SOI_ZIP_SHA256,
                "source_crs": "LCC_WGS84 (from Outline_of_India.prj)"}
    else:
        raw = Path(args.outline_geojson).read_bytes()
        outline = [f for f in json.loads(raw)["features"] if f["properties"].get("role") == "outline"]
        assert len(outline) == 1, "derived GeoJSON must hold exactly one role=outline feature"
        geom = shapely.make_valid(shape(outline[0]["geometry"]))
        info = {"used": "derived outline (Hisaab india-display.geojson, SoI outline simplified 150 m)",
                "origin": f"local copy ({Path(args.outline_geojson).name})", "file": Path(args.outline_geojson).name,
                "bytes": len(raw), "sha256": sha256(raw),
                "derived_from_sha256": SOI_ZIP_SHA256}

    geom = polygonal(geom)
    w, s, e, n = geom.bounds
    assert BOUNDS[0] <= w and BOUNDS[1] <= s and e <= BOUNDS[2] and n <= BOUNDS[3], geom.bounds
    info.update({"source": "Survey of India, Outline of India (generalised 1:16M)",
                 "url": SOI_ZIP_URL, "page": SOI_PAGE, "permission_notice": SOI_NOTICE,
                 "usage": SOI_USAGE, "usage_notice_text": SOI_USAGE_FULL,
                 "bounds": [round(v, 4) for v in geom.bounds], "polygons": len(geom.geoms)})
    return geom, info


def load_states(args):
    """[{name, code, geom (WGS84)}] merged by name, plus a provenance record."""
    path = Path(args.states)
    raw = path.read_bytes()
    by_name = {}
    for feature in json.loads(raw)["features"]:
        if not feature.get("geometry"):
            continue
        props = feature.get("properties") or {}
        name = english_name(str(props[args.state_name_prop]))
        geom = polygonal(shapely.make_valid(shape(feature["geometry"])))
        if args.state_code_prop:
            code = str(props[args.state_code_prop])
        else:
            code = STATES_AND_UTS.get(name, "")
        entry = by_name.setdefault(name, {"name": name, "code": code, "parts": []})
        entry["parts"].append(geom)
    states = [{"name": e["name"], "code": e["code"], "geom": polygonal(unary_union(e["parts"]))}
              for e in sorted(by_name.values(), key=lambda e: e["name"])]

    names = {s["name"] for s in states}
    missing = sorted(set(STATES_AND_UTS) - names)
    unknown = sorted(names - set(STATES_AND_UTS))
    for label, items in (("missing states/UTs", missing), ("unrecognised names", unknown)):
        if items:
            print(f"warning: {label}: {', '.join(items)}")

    info = {"file": path.name, "path": str(path), "bytes": len(raw), "sha256": sha256(raw),
            "name_property": args.state_name_prop,
            "code_property": args.state_code_prop or "(none: ISO 3166-2 looked up from the name)",
            "features": len(states), "missing": missing, "unrecognised": unknown,
            "role": "FIXTURE: internal state boundaries only; never used for the outer border or coast"}
    licence_file = path.with_name(path.stem + "-license.json")
    if licence_file.exists():
        lic = json.loads(licence_file.read_text())
        info.update({"source": "geoBoundaries IND ADM1 (gbOpen)", "url": lic.get("source"),
                     "metadata_url": lic.get("metadataSource"), "license": lic.get("license"),
                     "license_name": "CC BY 2.5 IN", "attribution": lic.get("attribution"),
                     "source_sha256": lic.get("sourceHash"), "limitations": lic.get("limitations")})
    if args.states_attribution:
        info["attribution"] = args.states_attribution
    return states, info


# --- Geometry -------------------------------------------------------------------------
def internal_state_lines(states_lcc, names, soi_inner_lcc):
    """Edges shared by two states, clipped well inside both the SoI outline and the states' own outer edge.
    Returns [(state a, state b, MultiLineString)] with a < b, one entry per pair of neighbours, so the map can
    pick out one state's internal edges (search highlight)."""
    tree = STRtree(states_lcc)
    pieces = {}
    for i, a in enumerate(states_lcc):
        for j in tree.query(a, predicate="dwithin", distance=EDGE_SNAP_M):
            if j > i:
                got = flatten(linear(a.boundary.intersection(states_lcc[j].buffer(EDGE_SNAP_M))))
                if got:
                    pieces.setdefault(tuple(sorted((names[i], names[j]))), []).extend(got)
    # Drop anything on the state layer's own outer edge (its coast/border version), then keep
    # only what lies at least INWARD_BUFFER_M inside the SoI outline.
    states_interior = unary_union([g.buffer(EDGE_SNAP_M) for g in states_lcc]).buffer(-3 * EDGE_SNAP_M)
    out = []
    for (na, nb), parts in sorted(pieces.items()):
        # A 1 m grid merges the copies of an edge that differ only by floating-point noise.
        edges = shapely.set_precision(unary_union(parts), 1.0)
        lines = merged_lines(edges.intersection(states_interior).intersection(soi_inner_lcc), MIN_LINE_M)
        if not lines.is_empty:
            out.append((na, nb, lines))
    return out


def clear_of_outline(lines, inner_m, land_drawn, tol, slack, min_length):
    """Re-clip simplified lines so they stay INWARD_BUFFER_M clear of the true SoI outline and of
    the outline as drawn at this scale, allowing for simplification (`tol`) and coordinate
    rounding (`slack`), both in Web Mercator metres."""
    true_inner = shapely.simplify(inner_m, tol, preserve_topology=True).buffer(-(tol + slack))
    drawn_inner = land_drawn.buffer(-(INWARD_BUFFER_M + slack))
    return merged_lines(lines.intersection(true_inner).intersection(drawn_inner), min_length)


def to_tile_coords(geom, minx, maxy, size):
    k = EXTENT / size
    return shapely.transform(geom, lambda c: np.column_stack(((c[:, 0] - minx) * k, (maxy - c[:, 1]) * k)))


def build_tiles(land_m, pairs_m, inner_m, out_path):
    """pairs_m: [(state a, state b, MultiLineString in Web Mercator)]."""
    entries, per_zoom = [], {}
    for z in ZOOMS:
        tol = TOLERANCE_PX[z] * mercator_px(z)
        unit = mercator_px(z) * 256 / EXTENT  # one tile unit; rounding moves a vertex less than this
        land_z = polygonal(shapely.simplify(land_m, tol, preserve_topology=True))
        land_parts = list(land_z.geoms)
        line_parts, line_pair = [], []
        for k, (_, _, lines_m) in enumerate(pairs_m):
            lines_z = shapely.simplify(lines_m, tol, preserve_topology=True)
            lines_z = clear_of_outline(lines_z, inner_m, land_z, tol, unit, min_length=mercator_px(z))
            for g in lines_z.geoms:
                line_parts.append(g)
                line_pair.append(k)
        land_tree, line_tree = STRtree(land_parts), STRtree(line_parts)

        (x0, y0), (x1, y1) = lonlat_to_tile(BOUNDS[0], BOUNDS[3], z), lonlat_to_tile(BOUNDS[2], BOUNDS[1], z)
        count, nbytes = 0, 0
        for x in range(x0, x1 + 1):
            for y in range(y0, y1 + 1):
                minx, miny, maxx, maxy = tile_bounds(z, x, y)
                size = maxx - minx
                pad = size * TILE_BUFFER / EXTENT
                clip = box(minx - pad, miny - pad, maxx + pad, maxy + pad)
                land = MultiPolygon([p for i in land_tree.query(clip)
                                     for p in flatten(polygonal(land_parts[i].intersection(clip)))])
                by_pair = {}
                for i in line_tree.query(clip):
                    by_pair.setdefault(line_pair[i], []).extend(flatten(linear(line_parts[i].intersection(clip))))
                land = polygonal(shapely.set_precision(to_tile_coords(land, minx, maxy, size), 1.0))
                state_feats = []
                for k in sorted(by_pair):
                    lines = linear(shapely.set_precision(to_tile_coords(MultiLineString(by_pair[k]), minx, maxy, size), 1.0))
                    if not lines.is_empty:
                        a, b, _ = pairs_m[k]
                        state_feats.append({"geometry": lines, "properties": {"kind": "state", "a": a, "b": b}})
                layers = []
                if not land.is_empty:
                    layers.append({"name": "land", "features": [{"geometry": land, "properties": {}}]})
                if state_feats:
                    layers.append({"name": "states", "features": state_feats})
                if not layers:
                    continue
                pbf = mvt_encode(layers, default_options={
                    "extents": EXTENT, "y_coord_down": True,
                    "on_invalid_geometry": on_invalid_geometry_make_valid})
                data = gzip.compress(pbf, mtime=0)
                entries.append((zxy_to_tileid(z, x, y), data))
                count, nbytes = count + 1, nbytes + len(data)
        per_zoom[z] = {"tolerance_px": TOLERANCE_PX[z], "tolerance_m": round(tol, 1),
                       "tiles": count, "bytes": nbytes}
        print(f"  z{z}: {count} tiles, {nbytes / 1024:.0f} KB, tolerance {tol:.0f} m")

    entries.sort(key=lambda e: e[0])
    header = {
        "tile_type": TileType.MVT, "tile_compression": Compression.GZIP,
        "min_lon_e7": int(BOUNDS[0] * 1e7), "min_lat_e7": int(BOUNDS[1] * 1e7),
        "max_lon_e7": int(BOUNDS[2] * 1e7), "max_lat_e7": int(BOUNDS[3] * 1e7),
        "center_zoom": CENTER[2], "center_lon_e7": int(CENTER[0] * 1e7), "center_lat_e7": int(CENTER[1] * 1e7),
    }
    metadata = {
        "name": "infra-tracker basemap",
        "description": "Survey of India outline of India (land) and internal state boundaries (states).",
        "attribution": "Outline of India: Survey of India. State lines: geoBoundaries (CC BY 2.5 IN).",
        "version": "1", "type": "baselayer", "format": "pbf",
        "minzoom": min(ZOOMS), "maxzoom": max(ZOOMS),
        "bounds": list(BOUNDS), "center": list(CENTER),
        "vector_layers": [
            {"id": "land", "description": "Survey of India outline of India (polygons)",
             "fields": {}, "minzoom": min(ZOOMS), "maxzoom": max(ZOOMS)},
            {"id": "states", "description": "Internal state/UT boundaries, kept "
             f"{INWARD_BUFFER_M} m inside the SoI outline; one feature per pair of neighbouring states",
             "fields": {"kind": "String", "a": "String", "b": "String"},
             "minzoom": min(ZOOMS), "maxzoom": max(ZOOMS)},
        ],
        "provenance": "geo-manifest.json",
    }
    with pmtiles_write(str(out_path)) as writer:
        for tile_id, data in entries:
            writer.write_tile(tile_id, data)
        writer.finalize(header, metadata)
    return per_zoom


def write_lo_geojson(land_m, pairs_m, inner_m, out_path):
    land = polygonal(shapely.simplify(land_m, LO_TOLERANCE_M, preserve_topology=True))
    grid = 10 ** -LO_DECIMALS
    rounding_m = grid * 111_320 * 1.5  # worst-case shift from rounding to `grid` degrees, in Mercator metres
    features, n_lines = [], 0
    for a, b, lines_m in pairs_m:
        lines = shapely.simplify(lines_m, LO_TOLERANCE_M, preserve_topology=True)
        lines = clear_of_outline(lines, inner_m, land, LO_TOLERANCE_M, rounding_m, min_length=LO_TOLERANCE_M)
        lines = linear(shapely.set_precision(reproject(lines, MERCATOR, WGS84), grid))
        if lines.is_empty:
            continue
        n_lines += len(lines.geoms)
        features.append({"type": "Feature", "properties": {"layer": "states", "kind": "state", "a": a, "b": b},
                         "geometry": {"type": "MultiLineString",
                                      "coordinates": round_coords(mapping(lines)["coordinates"], LO_DECIMALS)}})
    land = shapely.orient_polygons(polygonal(shapely.set_precision(reproject(land, MERCATOR, WGS84), grid)))
    features.insert(0, {"type": "Feature", "properties": {"layer": "land"},
                        "geometry": {"type": "MultiPolygon",
                                     "coordinates": round_coords(mapping(land)["coordinates"], LO_DECIMALS)}})
    out_path.write_text(json.dumps({"type": "FeatureCollection", "features": features}, separators=(",", ":")))
    return {"tolerance_m": LO_TOLERANCE_M, "decimals": LO_DECIMALS, "land_polygons": len(land.geoms),
            "state_lines": n_lines, "state_pairs": len(features) - 1}


def write_states_json(states, land_m, soi_wgs, out_path):
    """bbox from the state clipped to SoI land; label = pole of inaccessibility of its largest part."""
    soi_prepared = prep(soi_wgs)
    land_ref = polygonal(shapely.simplify(land_m, 50, preserve_topology=True))
    rows = []
    for s in states:
        state_m = reproject(s["geom"], WGS84, MERCATOR)
        on_land = polygonal(state_m.intersection(land_ref))
        if on_land.is_empty:
            on_land = state_m
        # Pick the main region first (pieces within LABEL_CLUSTER_M merged): of the regions at least
        # half the size of the biggest, the one nearest the state's centroid. This keeps Puducherry's
        # label in Puducherry (not Karaikal) and Lakshadweep's mid-group (not on Minicoy).
        clusters = list(polygonal(on_land.simplify(200).buffer(LABEL_CLUSTER_M).buffer(-LABEL_CLUSTER_M)).geoms)
        if clusters:
            largest = max(c.area for c in clusters)
            main = min((c for c in clusters if c.area >= 0.5 * largest),
                       key=lambda c: c.distance(on_land.centroid))
        else:
            main = on_land
        biggest = max([p for p in on_land.geoms if p.intersects(main)] or list(on_land.geoms),
                      key=lambda p: p.area)
        label_m = polylabel(biggest, tolerance=max(10.0, min(1000.0, math.sqrt(biggest.area) / 50)))
        lng, lat = reproject(label_m, MERCATOR, WGS84).coords[0]
        label = [round(lng, JSON_DECIMALS), round(lat, JSON_DECIMALS)]
        if not (s["geom"].contains(Point(label)) and soi_prepared.contains(Point(label))):
            fallback = reproject(biggest.point_on_surface(), MERCATOR, WGS84).coords[0]
            label = [round(fallback[0], JSON_DECIMALS), round(fallback[1], JSON_DECIMALS)]
            print(f"warning: {s['name']}: polylabel point fell outside after rounding; used point_on_surface")
        w, so, e, n = reproject(on_land, MERCATOR, WGS84).bounds
        f = 10 ** JSON_DECIMALS
        bbox = [math.floor(w * f) / f, math.floor(so * f) / f, math.ceil(e * f) / f, math.ceil(n * f) / f]
        rows.append({"name": s["name"], "code": s["code"], "bbox": bbox, "label": label})
    out_path.write_text("[\n" + ",\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n]\n")
    return rows


# --- Main -----------------------------------------------------------------------------
def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--out", default=str(APP / "public/geo"), help="output folder")
    ap.add_argument("--outline-zip", help="local Outline_of_India.zip (skips the download)")
    ap.add_argument("--outline-geojson", default=str(DEFAULT_OUTLINE_GEOJSON),
                    help="derived SoI outline GeoJSON used if the zip is unavailable")
    ap.add_argument("--offline", action="store_true", help="do not download; use --outline-zip or the derived GeoJSON")
    ap.add_argument("--states", default=str(DEFAULT_STATES), help="state/UT polygons GeoJSON (internal lines only)")
    ap.add_argument("--state-name-prop", default="name", help="property holding the state/UT name")
    ap.add_argument("--state-code-prop", default=None,
                    help="property holding the state code (default: ISO 3166-2 looked up from the name)")
    ap.add_argument("--states-attribution", default=None, help="attribution text for a swapped-in states file")
    args = ap.parse_args()
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)

    print("loading inputs")
    soi_wgs, outline_info = load_outline(args)
    states, states_info = load_states(args)

    print("deriving internal state lines")
    soi_lcc = reproject(soi_wgs, WGS84, SOI_LCC)
    soi_inner_lcc = polygonal(soi_lcc.buffer(-INWARD_BUFFER_M))
    pairs_lcc = internal_state_lines([reproject(s["geom"], WGS84, SOI_LCC) for s in states],
                                     [s["name"] for s in states], soi_inner_lcc)

    land_m = reproject(soi_wgs, WGS84, MERCATOR)
    inner_m = polygonal(reproject(soi_inner_lcc, SOI_LCC, MERCATOR))
    pairs_m = [(a, b, merged_lines(reproject(g, SOI_LCC, MERCATOR))) for a, b, g in pairs_lcc]
    print(f"  {len(pairs_m)} pairs of neighbouring states")

    print("writing basemap.pmtiles")
    per_zoom = build_tiles(land_m, pairs_m, inner_m, out / "basemap.pmtiles")
    print("writing india-lo.geojson")
    lo_info = write_lo_geojson(land_m, pairs_m, inner_m, out / "india-lo.geojson")
    print("writing states.json")
    rows = write_states_json(states, land_m, soi_wgs, out / "states.json")

    def file_record(name, **extra):
        data = (out / name).read_bytes()
        return {"bytes": len(data), "sha256": sha256(data), **extra}

    manifest = {
        "generated": datetime.date.today().isoformat(),
        "generator": "app/scripts/geo/build_basemap.py",
        "legal_rule": ("India's outer boundary and coastline come only from the Survey of India outline "
                       "(layer `land`). State lines are edges shared by two states, clipped to the SoI "
                       f"polygon buffered inward by {INWARD_BUFFER_M} m; no third-party line depicts the "
                       "international boundary or coast."),
        "sources": {"outline": outline_info, "states": states_info},
        "parameters": {
            "zooms": [min(ZOOMS), max(ZOOMS)], "extent": EXTENT, "tile_buffer_units": TILE_BUFFER,
            "tile_projection": "EPSG:3857 (Web Mercator XYZ tiles)",
            "tolerance_per_zoom": per_zoom,
            "inward_buffer_m": INWARD_BUFFER_M, "inward_buffer_crs": "SoI LCC_WGS84 (metres)",
            "shared_edge_snap_m": EDGE_SNAP_M,
            "lo_geojson": lo_info, "states_json_decimals": JSON_DECIMALS,
            "label_method": ("polylabel (Web Mercator) on the largest piece of state ∩ SoI land inside its "
                             f"main region (pieces within {LABEL_CLUSTER_M} m merged)"),
            "bounds": list(BOUNDS), "center": list(CENTER),
        },
        "outputs": {
            "basemap.pmtiles": file_record(
                "basemap.pmtiles", format="PMTiles v3, MVT, gzip tiles",
                layers={"land": {"type": "polygon", "properties": {}},
                        "states": {"type": "line", "properties": {"kind": "state", "a": "state/UT name",
                                                                  "b": "its neighbour (a < b)"}}}),
            "india-lo.geojson": file_record(
                "india-lo.geojson", properties={"layer": ["land", "states"],
                                                "kind, a, b": "state; the two neighbouring states (states only)"}),
            "states.json": file_record("states.json", entries=len(rows)),
        },
        "attribution": {
            "outline": "Outline of India: Survey of India (" + SOI_USAGE + ")",
            "states": states_info.get("attribution", "see sources.states"),
        },
        "replace_states_with": ("The states layer is a FIXTURE (geoBoundaries IND ADM1). Swap in the backend's "
                                "own state export with: build_basemap.py --states <export.geojson> "
                                "--state-name-prop <prop> [--state-code-prop <prop>] [--states-attribution ...]. "
                                "The SoI outline and land layer stay as they are."),
    }
    (out / "geo-manifest.json").write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n")
    for name in ("basemap.pmtiles", "india-lo.geojson", "states.json", "geo-manifest.json"):
        print(f"  {name}: {(out / name).stat().st_size / 1024:.1f} KB")


if __name__ == "__main__":
    main()
