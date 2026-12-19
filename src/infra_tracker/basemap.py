"""The detail basemap: OpenStreetMap's roads, railways, rivers, lakes and places over India, as vector tiles under
the site's map (owner, 19-Dec-2026: "can't we be drawing in actual maps so that user can zoom in and all", "so that
everything looks connected. Right now everything is disjointed").

    uv run --frozen --group geo tracker basemap build [--force] [--out app/public/data]

Reads the country's OpenStreetMap context (data/osm/national/context.json.gz, picture_context.py: made from the
India extract by `tracker corridors national-context`) and the Survey of India land layer of the site's own basemap
(app/public/geo/basemap.pmtiles, zoom 8). Writes, in the citizen export (so it travels with the daily data bundle to
the own server and to Cloudflare Pages):

    geo/detail.pmtiles   vector tiles, zoom 5 to 10 (the map overzooms the zoom-10 tiles, which hold the context's
                         full detail), one file of about 18 MiB, at most MAX_BYTES (Pages takes files up to 25 MiB)
    geo/detail.json      what was built from what: the inputs' sha256, the file's sha256, tiles and bytes per zoom

Layers (properties are short: they are in every tile):
    water   lakes, reservoirs and river banks of 8 ha and more (the larger from a lower zoom)
    river   rivers (waterway=river); a long river (all its pieces of one name) from a lower zoom
    rail    k 0 a railway in use, 1 being built
    road    k 0 expressway, 1 national highway, 2 state highway, 3 other main road (OSM primary), 4 other road
            (secondary); r the road's number ("48" for NH 48, "NE 4", "SH 17"), from zoom 8. Below zoom 8 the roads
            of a kind are merged into long lines without numbers (a fifth of the bytes)
    place   n the name, r 0 city | 1 town | 2 suburb | 3 village, and the name in hi bn mr te ta gu where
            OpenStreetMap has it (cities and towns); from zoom 9 (cities, towns) and 10 (the rest)

The boundary rule (app/MAP_NOTES.md): India's outline and the state lines come only from the site's basemap (Survey
of India outline, NHAI's state edges). Nothing here draws a boundary: OpenStreetMap's administrative boundaries are
never read, and every feature is clipped to the Survey of India land, widened by CLIP_KM so that a coastal road or a
port the 1:16M outline leaves in the sea still shows (what lies beyond a land border, in the extract's margin, does
not). Map data (c) OpenStreetMap contributors, ODbL 1.0.

tippecanoe makes the tiles (the local binary, else the docker image infra-tracker/tippecanoe:2.79.0, as for the
route tiles: citizen_export.py). Geometry work needs shapely and pmtiles (the `geo` dependency group). The daily run
calls `build --if-changed`: nothing happens unless the context, the land layer or this file's rules (VERSION)
changed, so the tiles are made again only after the context is refreshed (by hand, from a new extract).
"""
from __future__ import annotations

import collections
import gzip
import hashlib
import json
import math
import os
import re
import shutil
import subprocess
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

from . import config

VERSION = 1                      # the layers' rules: a change here makes the next run rebuild
CONTEXT = config.DATA_DIR / "osm" / "national" / "context.json.gz"
SOI_TILES = config.REPO_ROOT / "app" / "public" / "geo" / "basemap.pmtiles"
OUT_TILES = "geo/detail.pmtiles"
OUT_INFO = "geo/detail.json"
MAX_BYTES = 24 * 1024 * 1024     # Cloudflare Pages (the failover) refuses files over 25 MiB
MIN_ZOOM, LOW_MAX, MAX_ZOOM = 5, 9, 10
LAND_ZOOM = 8                    # the basemap's most detailed land (SoI outline, ~150 m)
CLIP_KM = 1.0
KM_PER_DEG = 111.32
E5 = 100_000
LANGS = ("hi", "bn", "mr", "te", "ta", "gu")
ATTRIBUTION = "© OpenStreetMap contributors"

EXPRESSWAY, NATIONAL, STATE, MAJOR, OTHER = range(5)
ROAD_MINZOOM = {EXPRESSWAY: 5, NATIONAL: 6, STATE: 8, MAJOR: 9, OTHER: 10}
NUMBERS_FROM = 8                 # below this zoom the roads carry no number and are merged by kind
RAIL_MINZOOM = {0: 6, 1: 8}      # in use, being built (yards, sidings and proposed lines are not drawn)
PLACE_MINZOOM = {0: 9, 1: 9, 2: 10, 3: 10}
# tippecanoe's simplification (tile units of 4096): coarser below zoom 10, where a unit is a fraction of a pixel
SIMPLIFY = {"low": 6, "high": 2}

_REF = re.compile(r"^(NH|NE|SH)-?(\d{1,4}[A-Z]{0,3})$")


# ------------------------------------------------------------------------------------------------ the rules
def short_ref(ref: str) -> str:
    """The number a road's marker shows: 'NH 48' -> '48', 'NH48 / SH 5' -> '48', 'NE-4' -> 'NE 4', 'SH 17' ->
    'SH 17'; anything else (an MDR, a district road, a name) -> ''."""
    first = re.split(r"\s*/\s*|;", str(ref or ""))[0]
    m = _REF.match(first.upper().replace(" ", ""))
    if not m:
        return ""
    return m.group(2) if m.group(1) == "NH" else f"{m.group(1)} {m.group(2)}"


def road_kind(cls: int, ref: str, name: str) -> int:
    """OpenStreetMap's class (0 motorway / trunk, 1 primary, 2 secondary) and the road's numbers -> the map's kind.
    An expressway: a motorway-class road named so, or numbered NE; a national highway: any other motorway / trunk
    road, or one numbered NH; a state highway: numbered SH; then the other main and other roads."""
    refs = [r.upper().replace(" ", "").replace("-", "") for r in re.split(r"\s*/\s*|;", str(ref or "")) if r.strip()]
    if (cls == 0 and "expressway" in str(name or "").lower()) or any(r.startswith("NE") for r in refs):
        return EXPRESSWAY
    if cls == 0 or any(r.startswith("NH") for r in refs):
        return NATIONAL
    if any(r.startswith("SH") for r in refs):
        return STATE
    return MAJOR if cls == 1 else OTHER


def river_minzoom(total_km: float) -> int:
    """A river's pieces share its name: the whole river's length decides when it shows."""
    return 5 if total_km > 600 else 7 if total_km > 150 else 9 if total_km > 40 else 10


def water_minzoom(km2: float) -> int:
    return 5 if km2 > 100 else 7 if km2 > 15 else 9 if km2 > 2 else 10


def unflat(a) -> list[tuple[float, float]]:
    return [(a[i] / E5, a[i + 1] / E5) for i in range(0, len(a) - 1, 2)]


def ring_km2(ring) -> float:
    if len(ring) < 3:
        return 0.0
    lat0 = math.radians(sum(p[1] for p in ring) / len(ring))
    kx, ky = KM_PER_DEG * math.cos(lat0), KM_PER_DEG
    a = sum(x1 * kx * y2 * ky - x2 * kx * y1 * ky for (x1, y1), (x2, y2) in zip(ring, ring[1:] + ring[:1]))
    return abs(a) / 2


# ------------------------------------------------------------------------------------------------ the land
def _varint(b: bytes, i: int) -> tuple[int, int]:
    v = s = 0
    while True:
        c = b[i]
        i += 1
        v |= (c & 0x7F) << s
        if c < 0x80:
            return v, i
        s += 7


def _fields(b: bytes):
    """(field number, wire type, value) of one protocol-buffer message: varints as ints, the rest as bytes."""
    i = 0
    while i < len(b):
        key, i = _varint(b, i)
        f, w = key >> 3, key & 7
        if w == 0:
            v, i = _varint(b, i)
        elif w == 2:
            n, i = _varint(b, i)
            v, i = b[i:i + n], i + n
        elif w == 5:
            v, i = b[i:i + 4], i + 4
        elif w == 1:
            v, i = b[i:i + 8], i + 8
        else:
            raise ValueError(f"wire type {w}")
        yield f, w, v


def _packed(b: bytes) -> list[int]:
    out, i = [], 0
    while i < len(b):
        v, i = _varint(b, i)
        out.append(v)
    return out


def mvt_rings(tile: bytes, layer: str) -> tuple[int, list[list[tuple[int, int]]]]:
    """(extent, rings) of every polygon in one layer of a vector tile (Mapbox Vector Tile 2.x), in tile units with y
    down. Only what the land needs: polygon features, their rings in order (an outer ring, then its holes)."""
    for f, _w, lay in _fields(tile):
        if f != 3:
            continue
        name, extent, feats = None, 4096, []
        for g, _w2, v in _fields(lay):
            if g == 1:
                name = v.decode("utf-8")
            elif g == 5:
                extent = v
            elif g == 2:
                feats.append(v)
        if name != layer:
            continue
        rings = []
        for ft in feats:
            gtype, geom = 0, b""
            for g, _w2, v in _fields(ft):
                if g == 3:
                    gtype = v
                elif g == 4:
                    geom = v
            if gtype != 3:
                continue
            cmds, k, x, y, ring = _packed(geom), 0, 0, 0, []
            while k < len(cmds):
                cid, cnt = cmds[k] & 7, cmds[k] >> 3
                k += 1
                if cid == 7:
                    if len(ring) >= 3:
                        rings.append(ring + [ring[0]])
                    ring = []
                    continue
                for _ in range(cnt):
                    dx, dy = cmds[k], cmds[k + 1]
                    k += 2
                    x += (dx >> 1) ^ -(dx & 1)
                    y += (dy >> 1) ^ -(dy & 1)
                    if cid == 1:
                        ring = [(x, y)]
                    else:
                        ring.append((x, y))
        return extent, rings
    return 4096, []


def _signed_area(r) -> float:
    return sum(x1 * y2 - x2 * y1 for (x1, y1), (x2, y2) in zip(r, r[1:]))


def land(path: Path = SOI_TILES, zoom: int = LAND_ZOOM):
    """The Survey of India land of the site's basemap (its zoom-8 tiles, joined) as one shapely geometry in degrees."""
    import shapely
    from pmtiles.reader import MmapSource, Reader, all_tiles
    from shapely.geometry import Polygon

    polys = []
    n = 2 ** zoom
    with open(path, "rb") as fh:
        for (z, x, y), data in all_tiles(Reader(MmapSource(fh)).get_bytes):
            if z != zoom:
                continue
            raw = gzip.decompress(data) if data[:2] == b"\x1f\x8b" else data
            extent, rings = mvt_rings(raw, "land")

            def deg(r):
                out = []
                for px, py in r:
                    lon = (x + px / extent) / n * 360 - 180
                    lat = math.degrees(math.atan(math.sinh(math.pi * (1 - 2 * (y + py / extent) / n))))
                    out.append((lon, lat))
                return out
            outer, holes = None, []
            for r in rings:     # y down: an outer ring has a positive area (MVT 2.x)
                if _signed_area(r) > 0:
                    if outer:
                        polys.append(Polygon(deg(outer), [deg(h) for h in holes]))
                    outer, holes = r, []
                elif outer:
                    holes.append(r)
            if outer:
                polys.append(Polygon(deg(outer), [deg(h) for h in holes]))
    if not polys:
        raise RuntimeError(f"no land in {path} at zoom {zoom}")
    return shapely.union_all(shapely.make_valid(polys))


# ------------------------------------------------------------------------------------------------ the layers
def layers(ctx: dict, keep, *, log=print) -> dict[str, list[dict]]:
    """{layer: [GeoJSON features with a `tippecanoe` member]} from the context. `keep(kind, geometry)` returns the
    shapely geometry clipped to the land (or None), kind being "line", "area" or "point"."""
    import shapely
    from shapely.errors import GEOSException
    from shapely.geometry import LineString, MultiLineString, Point, Polygon

    out: dict[str, list[dict]] = {k: [] for k in ("water", "river", "rail", "road", "place")}

    def feat(layer, geom, props, minzoom, maxzoom=None):
        tc = {"minzoom": minzoom, **({"maxzoom": maxzoom} if maxzoom is not None else {})}
        out[layer].append({"type": "Feature", "tippecanoe": tc, "properties": props,
                           "geometry": json.loads(shapely.to_geojson(shapely.set_precision(geom, 1e-5)))})

    def lines(g):
        if g is None or g.is_empty:
            return []
        if g.geom_type == "LineString":
            return [g]
        return [p for p in getattr(g, "geoms", []) if p.geom_type == "LineString" and len(p.coords) >= 2]

    # roads: merged by kind and number (long lines are fewer, smaller features)
    groups = collections.defaultdict(list)
    for cls, ref, name, co in ctx.get("roads") or []:
        pts = unflat(co)
        if len(pts) < 2:
            continue
        k = road_kind(cls, ref, name)
        for ln in lines(keep("line", LineString(pts))):
            groups[(k, short_ref(ref) if k <= STATE else "")].append(ln)
    by_kind = collections.defaultdict(list)
    for (k, r), ls in groups.items():
        by_kind[k] += ls
        merged = shapely.line_merge(MultiLineString(ls))
        for ln in lines(merged):
            feat("road", ln, {"k": k, **({"r": r} if r else {})}, max(ROAD_MINZOOM[k], NUMBERS_FROM))
    for k, ls in by_kind.items():
        if ROAD_MINZOOM[k] >= NUMBERS_FROM:
            continue
        for ln in lines(shapely.line_merge(MultiLineString(ls))):
            feat("road", ln, {"k": k}, ROAD_MINZOOM[k], NUMBERS_FROM - 1)
    log(f"basemap: roads {sum(len(v) for v in groups.values())} pieces -> {len(out['road'])} lines")

    # railways in use and being built (the context's edges run junction to junction: merged by kind)
    rails = collections.defaultdict(list)
    for _u, _v, kind, _m, co in (ctx.get("rail") or {}).get("edges") or []:
        if kind not in RAIL_MINZOOM:
            continue
        pts = unflat(co)
        if len(pts) >= 2:
            rails[kind] += lines(keep("line", LineString(pts)))
    for kind, ls in rails.items():
        for ln in lines(shapely.line_merge(MultiLineString(ls))):
            feat("rail", ln, {"k": kind}, RAIL_MINZOOM[kind])

    # rivers: a river's pieces share its name; the whole river's length says from which zoom it shows
    rivers = []
    total = collections.defaultdict(float)
    for name, co in ctx.get("rivers") or []:
        pts = unflat(co)
        if len(pts) < 2:
            continue
        km = sum(math.hypot((b[0] - a[0]) * math.cos(math.radians(a[1])), b[1] - a[1])
                 for a, b in zip(pts, pts[1:])) * KM_PER_DEG
        rivers.append((name, km, pts))
        if name:
            total[name.strip().lower()] += km
    for name, km, pts in rivers:
        z = river_minzoom(total.get(name.strip().lower(), km) if name else km)
        for ln in lines(keep("line", LineString(pts))):
            feat("river", ln, {}, z)

    # lakes, reservoirs, river banks (the context keeps those of 8 ha and more; forests are not drawn)
    for kind, rings in ctx.get("areas") or []:
        if kind != "water" or not rings or len(rings[0]) < 8:
            continue
        outer = unflat(rings[0])
        try:
            poly = shapely.make_valid(Polygon(outer, [unflat(r) for r in rings[1:] if len(r) >= 8]))
        except (ValueError, GEOSException):
            continue
        g = keep("area", poly)
        if g is None or g.is_empty:
            continue
        feat("water", g, {}, water_minzoom(ring_km2(outer)))

    # places: names only where the map can show them (the label layer places them, in the page's language)
    for name, rank, x, y, local in ctx.get("places") or []:
        if not name or rank not in PLACE_MINZOOM:
            continue
        if keep("point", Point(x / E5, y / E5)) is None:
            continue
        props = {"n": name, "r": rank}
        for lang in LANGS:
            if (local or {}).get(lang):
                props[lang] = local[lang]
        feat("place", Point(x / E5, y / E5), props, PLACE_MINZOOM[rank])
    log("basemap: " + ", ".join(f"{k} {len(v)}" for k, v in out.items()))
    return out


def clipper(land_geom, km: float = CLIP_KM):
    """keep(kind, geometry): the geometry inside the land widened by `km` (a line cut where it leaves; an area kept
    when its middle is inside; a point when inside), or None."""
    import shapely

    mask = shapely.buffer(land_geom, km / KM_PER_DEG, quad_segs=4)
    shapely.prepare(mask)

    def keep(kind, g):
        if kind == "point":
            return g if shapely.contains(mask, g) else None
        if kind == "area":
            return g if shapely.contains(mask, g.representative_point()) else None
        if shapely.contains(mask, g):
            return g
        if not shapely.intersects(mask, g):
            return None
        return shapely.intersection(g, mask)
    return keep


# ------------------------------------------------------------------------------------------------ the tiles
def tippecanoe_cmd() -> list[str] | None:
    """How to run tippecanoe here: the local binary, else the docker image (no network), else None."""
    from .citizen_export import TIPPECANOE_IMAGE, tippecanoe_available
    if shutil.which("tippecanoe"):
        return []
    if tippecanoe_available():
        return ["docker", "run", "--rm", "--network", "none", "--user", f"{os.getuid()}:{os.getgid()}",
                "-v", "{work}:/work", TIPPECANOE_IMAGE]
    return None


def _run(prefix: list[str], work: Path, tool: str, args: list[str]) -> None:
    """tool with args, where "@:<name>" stands for the file <name> in the work folder (mounted as /work in docker)."""
    local = not prefix
    at = (lambda n: str(work / n)) if local else (lambda n: "/work/" + n)
    cmd = [tool] if local else [a.replace("{work}", str(work)) for a in prefix] + [tool]
    cmd += [re.sub(r"@:([\w.-]+)", lambda m: at(m.group(1)), a) for a in args]
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=3600)
    if r.returncode != 0:
        raise RuntimeError(f"{tool} failed: {(r.stderr or r.stdout or '')[-800:]}")


def tiles(feats: dict[str, list[dict]], out: Path, prefix: list[str], *, log=print) -> None:
    """Two passes of tippecanoe (zoom 5-9 simplified more, zoom 10 at the context's own detail) joined in one file."""
    work = Path(tempfile.mkdtemp(prefix="basemap-", dir=config.DATA_DIR))
    try:
        L = []
        for name, fs in feats.items():
            with open(work / f"{name}.ndjson", "w", encoding="utf-8") as fh:
                for f in fs:
                    fh.write(json.dumps(f, ensure_ascii=False, separators=(",", ":")) + "\n")
            L += ["-L", f"{name}:@:{name}.ndjson"]
        common = ["-q", "--force", "-r1", "--no-feature-limit", "--no-tile-size-limit", "--reorder", "--coalesce",
                  "--hilbert", "-n", "Kaam Chalu Hai detail basemap", "-A", ATTRIBUTION]
        t0 = time.time()
        _run(prefix, work, "tippecanoe", ["-o", "@:low.pmtiles", f"-Z{MIN_ZOOM}", f"-z{LOW_MAX}",
                                          f"--simplification={SIMPLIFY['low']}", *common, *L])
        _run(prefix, work, "tippecanoe", ["-o", "@:high.pmtiles", f"-Z{LOW_MAX + 1}", f"-z{MAX_ZOOM}",
                                          f"--simplification={SIMPLIFY['high']}", *common, *L])
        _run(prefix, work, "tile-join", ["-q", "-f", "--no-tile-size-limit", "-n", "Kaam Chalu Hai detail basemap",
                                         "-A", ATTRIBUTION, "-o", "@:detail.pmtiles", "@:low.pmtiles",
                                         "@:high.pmtiles"])
        log(f"basemap: tiles in {time.time() - t0:.0f} s")
        out.parent.mkdir(parents=True, exist_ok=True)
        tmp = out.with_suffix(".pmtiles.tmp")
        shutil.copyfile(work / "detail.pmtiles", tmp)
        os.replace(tmp, out)
    finally:
        shutil.rmtree(work, ignore_errors=True)


def per_zoom(path: Path) -> dict[str, dict]:
    from pmtiles.reader import MmapSource, Reader, all_tiles
    zs: dict[int, list[int]] = collections.defaultdict(lambda: [0, 0, 0])
    with open(path, "rb") as fh:
        for (z, _x, _y), data in all_tiles(Reader(MmapSource(fh)).get_bytes):
            s = zs[z]
            s[0] += 1
            s[1] += len(data)
            s[2] = max(s[2], len(data))
    return {str(z): {"tiles": v[0], "bytes": v[1], "largest": v[2]} for z, v in sorted(zs.items())}


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def inputs(context: Path, soi: Path) -> dict:
    return {"version": VERSION, "context_sha256": sha256(context), "land_sha256": sha256(soi)}


def up_to_date(out_dir: Path, want: dict) -> bool:
    info, tiles_ = Path(out_dir) / OUT_INFO, Path(out_dir) / OUT_TILES
    if not info.exists() or not tiles_.exists():
        return False
    try:
        got = json.loads(info.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    return got.get("inputs") == want and got.get("bytes") == tiles_.stat().st_size


def build(out_dir: Path | None = None, *, context: Path = CONTEXT, soi: Path = SOI_TILES, force: bool = False,
          if_changed: bool = False, log=print) -> dict:
    """Make geo/detail.pmtiles + geo/detail.json in the export. Returns {state: built | unchanged | skipped, ...}."""
    out_dir = Path(out_dir or config.CITIZEN_OUT)
    if not context.exists():
        msg = f"no national context at {context} (tracker corridors national-context <extract.osm.pbf>)"
        if if_changed:
            log(f"basemap: skipped: {msg}")
            return {"state": "skipped", "why": msg}
        raise FileNotFoundError(msg)
    want = inputs(context, soi)
    if not force and up_to_date(out_dir, want):
        log("basemap: unchanged (same context, land and rules)")
        return {"state": "unchanged"}
    prefix = tippecanoe_cmd()
    if prefix is None:
        msg = ("tippecanoe is not here: neither the binary nor the docker image (docker build -t "
               "infra-tracker/tippecanoe:2.79.0 https://github.com/felt/tippecanoe.git#2.79.0)")
        if if_changed:
            log(f"basemap: skipped: {msg}")
            return {"state": "skipped", "why": msg}
        raise RuntimeError(msg)
    t0 = time.time()
    ctx = json.loads(gzip.open(context, "rb").read())
    keep = clipper(land(soi))
    feats = layers(ctx, keep, log=log)
    out = out_dir / OUT_TILES
    tiles(feats, out, prefix, log=log)
    size = out.stat().st_size
    if size > MAX_BYTES:
        out.unlink()
        raise RuntimeError(f"{OUT_TILES} came out at {size / 1048576:.1f} MiB, over {MAX_BYTES / 1048576:.0f} MiB: "
                           "raise SIMPLIFY or a layer's minimum zoom (Cloudflare Pages refuses files over 25 MiB)")
    info = {"format": 1, "inputs": want, "built_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "context_made_at": ctx.get("made_at"), "context_source": ctx.get("source"),
            "file": OUT_TILES, "bytes": size, "sha256": sha256(out), "zooms": [MIN_ZOOM, MAX_ZOOM],
            "per_zoom": per_zoom(out), "features": {k: len(v) for k, v in feats.items()},
            "clip_km": CLIP_KM, "attribution": ATTRIBUTION, "licence": "ODbL 1.0"}
    p = out_dir / OUT_INFO
    p.write_text(json.dumps(info, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    log(f"basemap: {out} {size / 1048576:.1f} MiB, zoom {MIN_ZOOM}-{MAX_ZOOM}, {time.time() - t0:.0f} s")
    return {"state": "built", **info}
