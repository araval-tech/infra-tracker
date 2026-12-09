"""Official alignments from GMRC's tender CAD drawings (`tracker corridors cad-extract <spec>`).

Some tender addenda link GMRC's CAD drawings (alignment plans, pier location plans). Where a drawing is in real map
coordinates, its track centre line and station positions replace our estimate for that package. Only coordinates are
taken (facts); the drawings themselves stay local (data/gmrc-drawings/, git-ignored) and are never republished.

The spec lists one [[official]] entry per drawing:

    [[official]]
    package = 1
    file = "data/gmrc-drawings/dxf/p1-alignment.dxf"      a DXF (convert a DWG first: LibreDWG `dwg2dxf -y -o out.dxf in.dwg`)
    drawing = "Thaltej_Godhavi MRTS_ALIGNMENT.dwg"         the file name as GMRC issued it
    source = "cad1"                                         a [[sources]] entry: where GMRC published it
    crs = "utm43n"                                          WGS84 / UTM zone 43N (EPSG:32643)
    line_layer = "Horiz Linear"                             the centre line
    pick = "middle"                                         of several parallel lines (centre + offsets); or "longest"
    station_layer = "Stations"                              labels "<name>\\nCH: <chainage>m"
    chainage_layer = "Major Stations"                       labels "-10+785.610" along the line: stations by chainage
    check_layers = { "Railway Track" = "rail" }             overlaid on OpenStreetMap to check the datum

and writes data/corridors/<id>-official.geojson: one feature per package with the centre line (lon/lat), its length,
the stations (name, chainage, position, how placed), the datum check and the source drawing. `tracker corridors
draw` uses it in place of the estimate. Reading DXF needs ezdxf: `uv run --frozen --group cad tracker corridors ...`.
"""
from __future__ import annotations

import json
import math
import re
import statistics
from pathlib import Path

from . import config

# ------------------------------------------------------------------------------------------------ coordinates
WGS84 = (6378137.0, 1 / 298.257223563)


def utm_to_lonlat(E: float, N: float, zone: int = 43, south: bool = False) -> tuple[float, float]:
    """Inverse transverse Mercator (WGS84), Snyder's series: sub-metre within a zone."""
    a, f = WGS84
    k0 = 0.9996
    e2 = f * (2 - f)
    ep2 = e2 / (1 - e2)
    x = E - 500_000.0
    y = N - (10_000_000.0 if south else 0.0)
    lon0 = math.radians((zone - 1) * 6 - 180 + 3)
    mu = y / k0 / (a * (1 - e2 / 4 - 3 * e2 ** 2 / 64 - 5 * e2 ** 3 / 256))
    e1 = (1 - math.sqrt(1 - e2)) / (1 + math.sqrt(1 - e2))
    p1 = (mu + (3 * e1 / 2 - 27 * e1 ** 3 / 32) * math.sin(2 * mu) + (21 * e1 ** 2 / 16 - 55 * e1 ** 4 / 32) * math.sin(4 * mu)
          + (151 * e1 ** 3 / 96) * math.sin(6 * mu) + (1097 * e1 ** 4 / 512) * math.sin(8 * mu))
    s, c, t = math.sin(p1), math.cos(p1), math.tan(p1)
    n1 = a / math.sqrt(1 - e2 * s * s)
    t1, c1 = t * t, ep2 * c * c
    r1 = a * (1 - e2) / (1 - e2 * s * s) ** 1.5
    d = x / (n1 * k0)
    lat = p1 - (n1 * t / r1) * (d ** 2 / 2 - (5 + 3 * t1 + 10 * c1 - 4 * c1 ** 2 - 9 * ep2) * d ** 4 / 24
                                + (61 + 90 * t1 + 298 * c1 + 45 * t1 ** 2 - 252 * ep2 - 3 * c1 ** 2) * d ** 6 / 720)
    lon = lon0 + (d - (1 + 2 * t1 + c1) * d ** 3 / 6
                  + (5 - 2 * c1 + 28 * t1 - 3 * c1 ** 2 + 8 * ep2 + 24 * t1 ** 2) * d ** 5 / 120) / c
    return math.degrees(lon), math.degrees(lat)


CRS = {"utm43n": lambda x, y: utm_to_lonlat(x, y, 43)}


# ------------------------------------------------------------------------------------------------ plane geometry
def length(line) -> float:
    return sum(math.dist(a, b) for a, b in zip(line, line[1:]))


def project(line, p) -> tuple[float, float, tuple]:
    """(distance from p to the line, distance along the line of the nearest point, that point)."""
    best = (math.inf, 0.0, line[0])
    acc = 0.0
    for a, b in zip(line, line[1:]):
        dx, dy = b[0] - a[0], b[1] - a[1]
        L2 = dx * dx + dy * dy
        t = 0.0 if L2 == 0 else max(0.0, min(1.0, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / L2))
        q = (a[0] + t * dx, a[1] + t * dy)
        d = math.dist(p, q)
        if d < best[0]:
            best = (d, acc + t * math.sqrt(L2), q)
        acc += math.sqrt(L2)
    return best


def point_at(line, s: float) -> tuple:
    acc = 0.0
    for a, b in zip(line, line[1:]):
        L = math.dist(a, b)
        if acc + L >= s and L > 0:
            t = (s - acc) / L
            return (a[0] + t * (b[0] - a[0]), a[1] + t * (b[1] - a[1]))
        acc += L
    return tuple(line[-1])


def pick_line(lines: list, how: str = "middle") -> list:
    """The centre line among the layer's polylines: the longest, or (how="middle") the middle one of the parallel
    lines about as long as the longest (a centre line drawn with its offsets)."""
    if not lines:
        raise ValueError("no polyline on the line layer")
    top = max(length(l) for l in lines)
    if how == "longest":
        return max(lines, key=length)
    group = [l for l in lines if length(l) >= 0.98 * top]
    if len(group) == 1:
        return group[0]
    ref = group[0]
    # order the parallel lines by their signed offset from the first one (at its start)
    a, b = ref[0], ref[min(5, len(ref) - 1)]
    nx, ny = -(b[1] - a[1]), b[0] - a[0]
    n = math.hypot(nx, ny) or 1.0

    def offset(l):
        return ((l[0][0] - a[0]) * nx + (l[0][1] - a[1]) * ny) / n

    group.sort(key=offset)
    return group[len(group) // 2]


CH_RE = re.compile(r"CH\s*[:.]?\s*(\(\s*-\s*\)|-)?\s*([\d,]+(?:\.\d+)?)\s*m?", re.I)
KM_RE = re.compile(r"^\s*(-?)(\d+)\+(\d+(?:\.\d+)?)\s*$")


def tidy_name(s: str) -> str:
    """"ISRO BOPAL" -> "ISRO Bopal": words in capitals longer than four letters in title case."""
    return " ".join(w.capitalize() if w.isupper() and len(w) > 4 else w for w in s.split())


def parse_station_label(text: str) -> dict | None:
    """"6\\nCanal Road Station\\nCH: -3695.953m" -> {name: "Canal Road", ch: -3695.953}."""
    m = CH_RE.search(text or "")
    if not m:
        return None
    ch = float(m.group(2).replace(",", "")) * (-1 if m.group(1) else 1)
    names = [ln.strip() for ln in (text or "").splitlines()
             if ln.strip() and not CH_RE.search(ln) and not re.fullmatch(r"\d+", ln.strip())]
    if not names:
        return None
    name = re.sub(r"\s+(metro\s+)?station$", "", " ".join(names), flags=re.I).strip()
    return {"name": tidy_name(name), "ch": ch}


def parse_chainage(text: str) -> float | None:
    """"-10+785.610" -> -10785.61 (km + m)."""
    m = KM_RE.match((text or "").strip())
    if not m:
        return None
    v = int(m.group(2)) * 1000 + float(m.group(3))
    return -v if m.group(1) else v


# ------------------------------------------------------------------------------------------------ reading a drawing
def _ezdxf():
    try:
        import ezdxf  # noqa: F401
        from ezdxf import path as ezpath  # noqa: F401
    except ImportError as e:  # pragma: no cover
        raise SystemExit("reading CAD needs ezdxf: uv run --frozen --group cad tracker corridors cad-extract ...") from e
    import ezdxf
    from ezdxf import path as ezpath
    return ezdxf, ezpath


def _lines(msp, layer: str, ezpath, tol: float = 0.25) -> list[list[tuple]]:
    out = []
    for e in msp.query("LWPOLYLINE POLYLINE LINE ARC SPLINE"):
        if e.dxf.layer != layer:
            continue
        try:
            pts = [(v.x, v.y) for v in ezpath.make_path(e).flattening(tol)]
        except Exception:
            continue
        if len(pts) >= 2:
            out.append(pts)
    return out


def _texts(msp, layer: str) -> list[tuple[str, tuple]]:
    out = []
    for e in msp.query("MTEXT TEXT"):
        if e.dxf.layer != layer:
            continue
        txt = e.plain_text() if e.dxftype() == "MTEXT" else e.dxf.text
        out.append((txt, (e.dxf.insert[0], e.dxf.insert[1])))
    return out


def read_drawing(entry: dict, root: Path | None = None) -> dict:
    """The centre line (drawing units: metres) and its stations from one [[official]] entry."""
    ezdxf, ezpath = _ezdxf()
    path = Path(entry["file"])
    if not path.is_absolute():
        path = (root or config.REPO_ROOT) / path
    msp = ezdxf.readfile(str(path)).modelspace()
    line = pick_line(_lines(msp, entry["line_layer"], ezpath), entry.get("pick", "middle"))
    labels = []
    for txt, xy in _texts(msp, entry["station_layer"]):
        st = parse_station_label(txt)
        if st:
            labels.append({**st, "label_xy": xy})
    markers = [l for l in _lines(msp, entry["station_layer"], ezpath) if length(l) < 120]
    ticks = []
    if entry.get("chainage_layer"):
        for txt, xy in _texts(msp, entry["chainage_layer"]):
            ch = parse_chainage(txt)
            if ch is not None:
                ticks.append((ch, xy))
    checks = {}
    for layer in (entry.get("check_layers") or {}):
        checks[layer] = _lines(msp, layer, ezpath, tol=1.0)
    return {"line": line, "labels": labels, "markers": markers, "ticks": ticks, "check_lines": checks,
            "file": str(path)}


def stations_on_line(line: list, labels: list[dict], markers: list, ticks: list, max_label_m: float = 400.0) -> tuple[list, dict]:
    """Place each station label on the line: by chainage where the line's chainage labels give its start
    (ch0 = median of chainage - distance along), else at the station marker crossing the line, else at the label's
    nearest point. Labels far from the line (a schematic strip elsewhere on the sheet) are dropped; duplicates too.
    Returns (stations, {ch0, residual_m: how far marker / label positions sit from their chainage})."""
    ch0 = None
    if ticks:
        diffs = []
        for ch, xy in ticks:
            d, s, _q = project(line, xy)
            if d < 60:
                diffs.append(ch - s)
        if diffs:
            ch0 = statistics.median(diffs)
    out, seen = [], set()
    for lb in labels:
        d, s_label, _q = project(line, lb["label_xy"])
        if d > max_label_m or (lb["name"], lb["ch"]) in seen:
            continue
        seen.add((lb["name"], lb["ch"]))
        near = [m for m in markers if math.dist(((m[0][0] + m[-1][0]) / 2, (m[0][1] + m[-1][1]) / 2), lb["label_xy"]) < 120]
        if ch0 is not None:
            s, how = lb["ch"] - ch0, "chainage"
        elif near:
            m = min(near, key=lambda m: math.dist(((m[0][0] + m[-1][0]) / 2, (m[0][1] + m[-1][1]) / 2), lb["label_xy"]))
            _d, s, _q = project(line, ((m[0][0] + m[-1][0]) / 2, (m[0][1] + m[-1][1]) / 2))
            how = "station marker"
        else:
            s, how = s_label, "label"
        s = max(0.0, min(length(line), s))
        out.append({"name": lb["name"], "ch": lb["ch"], "s": s, "how": how})
    out.sort(key=lambda x: x["s"])
    info = {"ch0": None if ch0 is None else round(ch0, 3)}
    if ch0 is None and len(out) >= 2:  # chainage against position along the line: how consistent the drawing is
        diffs = {st["name"]: st["ch"] - st["s"] for st in out}
        med = statistics.median(diffs.values())
        info["start_chainage_m"] = round(med, 1)
        info["agree_within_m"] = round(max([abs(x - med) for x in diffs.values() if abs(x - med) <= 50] or [0.0]), 1)
        info["other_chainage_system"] = {k: round(v - med, 1) for k, v in diffs.items() if abs(v - med) > 50}
    return out, info


# ------------------------------------------------------------------------------------------------ datum check
def _local(lon, lat, lat0=23.0, lon0=72.5):
    return ((lon - lon0) * 111_320 * math.cos(math.radians(lat0)), (lat - lat0) * 110_574)


def datum_check(lines_xy: list, ref_lonlat: list, to_lonlat, max_m: float = 300.0, step: float = 50.0) -> dict | None:
    """Overlay a drawing layer on OpenStreetMap lines: the median and 90th-percentile distance and the mean offset
    (east, north) from the drawing to OSM, over samples every `step` metres that lie within max_m of OSM."""
    segs = []
    for l in ref_lonlat:
        pts = [_local(*p) for p in l]
        segs += list(zip(pts, pts[1:]))
    if not segs:
        return None
    ds, ex, ny = [], [], []
    for l in lines_xy:
        for a, b in zip(l, l[1:]):
            n = max(1, int(math.dist(a, b) // step))
            for k in range(n):
                p = _local(*to_lonlat(a[0] + (b[0] - a[0]) * k / n, a[1] + (b[1] - a[1]) * k / n))
                best = (math.inf, 0.0, 0.0)
                for u, v in segs:
                    dx, dy = v[0] - u[0], v[1] - u[1]
                    L2 = dx * dx + dy * dy
                    t = 0.0 if L2 == 0 else max(0.0, min(1.0, ((p[0] - u[0]) * dx + (p[1] - u[1]) * dy) / L2))
                    q = (u[0] + t * dx, u[1] + t * dy)
                    d = math.dist(p, q)
                    if d < best[0]:
                        best = (d, q[0] - p[0], q[1] - p[1])
                if best[0] < max_m:
                    ds.append(best[0])
                    ex.append(best[1])
                    ny.append(best[2])
    if not ds:
        return None
    ds.sort()
    return {"samples": len(ds), "median_m": round(statistics.median(ds), 1), "p90_m": round(ds[int(0.9 * len(ds))], 1),
            "mean_offset_east_m": round(statistics.mean(ex), 1), "mean_offset_north_m": round(statistics.mean(ny), 1)}


def reference_lines(osm: dict, kind: str, bbox: tuple) -> list:
    classes = {"rail": ("rail",), "road": ("trunk", "primary", "secondary")}[kind]
    w, s, e, n = bbox
    return [[(nd[1], nd[2]) for nd in r["nodes"]] for r in osm["roads"]
            if r["hw"] in classes and any(w <= nd[1] <= e and s <= nd[2] <= n for nd in r["nodes"])]


# ------------------------------------------------------------------------------------------------ the official file
def extract(spec: dict, osm: dict | None = None, root: Path | None = None) -> dict:
    """Every [[official]] entry of the spec -> a FeatureCollection of official centre lines (lon/lat)."""
    from . import corridor_viaduct as V
    feats = []
    for entry in spec.get("official", []):
        dr = read_drawing(entry, root)
        to_ll = CRS[entry.get("crs", "utm43n")]
        line = dr["line"]
        stations, info = stations_on_line(line, dr["labels"], dr["markers"], dr["ticks"])
        keep = V.simplify(line, 0.5)
        coords = [[round(c, 7) for c in to_ll(*line[i])] for i in keep]
        lonlats = [to_ll(*p) for p in line]
        bbox = (min(p[0] for p in lonlats) - 0.01, min(p[1] for p in lonlats) - 0.01,
                max(p[0] for p in lonlats) + 0.01, max(p[1] for p in lonlats) + 0.01)
        checks = {}
        for layer, kind in (entry.get("check_layers") or {}).items():
            if osm is not None and dr["check_lines"].get(layer):
                checks[layer] = {"against": f"OpenStreetMap {kind}",
                                 **(datum_check(dr["check_lines"][layer], reference_lines(osm, kind, bbox), to_ll) or {})}
        st_out = []
        for st in stations:
            lon, lat = to_ll(*point_at(line, st["s"]))
            st_out.append({"name": st["name"], "chainage_m": st["ch"], "lon": round(lon, 7), "lat": round(lat, 7),
                           "km_from_start": round(st["s"] / 1000, 3), "placed_by": st["how"]})
        props = {"package": entry["package"], "drawing": entry.get("drawing") or Path(dr["file"]).name,
                 "source": entry.get("source"), "layer": entry["line_layer"], "crs": entry.get("crs", "utm43n"),
                 "length_km": round(length(line) / 1000, 3), "stations": st_out, "chainage": info,
                 "datum_check": checks, "estimated": False,
                 "note": "coordinates taken from GMRC's tender drawing; the drawing itself is not reproduced"}
        feats.append({"type": "Feature", "geometry": {"type": "LineString", "coordinates": coords}, "properties": props})
    return {"type": "FeatureCollection", "name": f"{spec['id']}-official",
            "about": "Track centre lines and stations from GMRC's tender CAD drawings (tracker corridors cad-extract)",
            "features": feats}


def official_path(spec: dict) -> Path:
    return config.REPO_ROOT / (spec.get("official_out") or f"data/corridors/{spec['id']}-official.geojson")


def load_official(spec: dict) -> dict[int, dict]:
    """{package number: official feature} from the extracted file, if there is one."""
    p = official_path(spec)
    if not p.exists():
        return {}
    fc = json.loads(p.read_text(encoding="utf-8"))
    return {f["properties"]["package"]: f for f in fc.get("features") or []}


# ------------------------------------------------------------------------------------------------ a Civil 3D plan
# Some drawings (GMRC's Phase 2A plan and profile) are not drawn in map coordinates: the plan sits rotated and in
# millimetres in model space. Their alignment labels carry what is needed instead: chainage ticks along the centre
# line ("0+050", a tick every 10 m) and a curve table giving each curve's intersection point (HIP) in UTM with its
# chainage and tangent length. The ticks are fitted to the table's tangent points (a similarity transform: rotation,
# scale, shift), and the centre line taken from the ticks. Only coordinates are taken.

CURVE_RE = re.compile(r"Curve No\.\s*=\s*(\d+)\s*HIP\s*CH:\s*(-?\d+\+[\d.]+)\s*E\s*([\d.]+)\s*m\s*N\s*([\d.]+)\s*m.*?"
                      r"Ts\s*([\d.]+)\s*m", re.S)


def fit_similarity(src: list, dst: list) -> dict:
    """Least-squares rotation + uniform scale + shift taking src points to dst points (Umeyama): {scale, rotation_deg,
    residuals_m, apply}."""
    n = len(src)
    if n < 2:
        raise ValueError("a similarity fit needs at least two points")
    ax, ay = sum(p[0] for p in src) / n, sum(p[1] for p in src) / n
    bx, by = sum(p[0] for p in dst) / n, sum(p[1] for p in dst) / n
    sxx = sxy = syx = syy = var = 0.0
    for (x, y), (u, v) in zip(src, dst):
        x, y, u, v = x - ax, y - ay, u - bx, v - by
        sxx += x * u
        sxy += x * v
        syx += y * u
        syy += y * v
        var += x * x + y * y
    # rotation angle and scale maximising the fit (2-D closed form)
    a, b = sxx + syy, sxy - syx
    theta = math.atan2(b, a)
    scale = math.hypot(a, b) / var
    c, s = math.cos(theta), math.sin(theta)

    def apply(p):
        x, y = p[0] - ax, p[1] - ay
        return (bx + scale * (c * x - s * y), by + scale * (s * x + c * y))
    res = [math.dist(apply(p), q) for p, q in zip(src, dst)]
    return {"scale": scale, "rotation_deg": math.degrees(theta), "residuals_m": res, "apply": apply}


def _tick_chain(start: tuple, ticks: list, max_step: float) -> list:
    """the ticks in order along the line from `start`: nearest neighbour, stopping at a jump over max_step"""
    left = [t for t in ticks if t != start]
    out = [start]
    while left:
        j = min(range(len(left)), key=lambda k: math.dist(left[k], out[-1]))
        if math.dist(left[j], out[-1]) > max_step:
            break
        out.append(left.pop(j))
    return out


def alignment_from_ticks(dxf: Path, box: tuple, zone: int = 43, unit_m: float = 0.001, tick_m: float = 10.0,
                         major_layer: str = "C-ALIGN-LABEL_Major", minor_layer: str = "C-ALIGN-LABEL_Minor",
                         curve_layer: str = "C-ALIGN-LABEL_Geometry", chainage_layer: str = "C-TRACK-TEXT") -> dict:
    """The centre line of a Civil 3D alignment drawn out of map coordinates (see above), within `box` (x0, y0, x1, y1
    of model space: the plan, not the profile). Returns {line [[lon, lat]...], ch_start_m, ch_end_m, curves, fit,
    chainage_labels [[chainage m, lon, lat]] (the drawing's "CH:" labels, e.g. at stations)}."""
    ezdxf, _ = _ezdxf()
    msp = ezdxf.readfile(str(dxf)).modelspace()
    x0, y0, x1, y1 = box

    def inside(p):
        return x0 <= p[0] <= x1 and y0 <= p[1] <= y1
    majors, minors, labels, curves, ch_labels = [], [], [], [], []
    for e in msp.query("INSERT"):
        p = (e.dxf.insert[0], e.dxf.insert[1])
        if inside(p) and e.dxf.layer in (major_layer, minor_layer):
            (majors if e.dxf.layer == major_layer else minors).append(p)
    for e in msp.query("MTEXT TEXT"):
        p = (e.dxf.insert[0], e.dxf.insert[1])
        if not inside(p):
            continue
        txt = e.plain_text() if e.dxftype() == "MTEXT" else e.dxf.text
        if e.dxf.layer == major_layer and parse_chainage(txt) is not None:
            labels.append((parse_chainage(txt), p))
        elif e.dxf.layer == curve_layer and (m := CURVE_RE.search(txt)):
            curves.append({"no": int(m.group(1)), "ch_m": parse_chainage(m.group(2)), "E": float(m.group(3)),
                           "N": float(m.group(4)), "Ts_m": float(m.group(5))})
        elif e.dxf.layer == chainage_layer and txt.strip().upper().startswith("CH:"):
            v = parse_chainage(txt.strip()[3:])
            if v is not None:
                ch_labels.append((v, p))
    if len(labels) < 2 or len(curves) < 3:
        raise ValueError(f"{dxf}: {len(labels)} chainage labels and {len(curves)} curve table entries in the box")
    curves.sort(key=lambda c: c["no"])
    # each label's own tick, then every tick in order from the first label's
    lab = sorted(((ch, min(majors, key=lambda q: math.dist(q, p))) for ch, p in labels))
    chain = _tick_chain(lab[0][1], majors + minors, 3 * tick_m / unit_m)
    # chainage along the ticks from the first label (the line's ends need not fall on a round chainage)
    ch0 = lab[0][0]
    chs = [ch0]
    for a, b in zip(chain, chain[1:]):
        chs.append(chs[-1] + math.dist(a, b) * unit_m)

    def model_at(ch):
        i = next((k for k in range(len(chs) - 1) if chs[k + 1] >= ch), len(chs) - 2)
        t = (ch - chs[i]) / ((chs[i + 1] - chs[i]) or 1.0)
        a, b = chain[i], chain[i + 1]
        return (a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t)
    worst = max(math.dist(model_at(ch), q) * unit_m for ch, q in lab)
    if worst > 5.0:
        raise ValueError(f"{dxf}: the ticks do not follow the chainage labels (worst {worst:.1f} m)")
    # control points: each curve's tangent point before its HIP (TS: HIP less the tangent length, back toward the
    # previous HIP), at chainage HIP - Ts
    src, dst = [], []
    for prev, c in zip(curves, curves[1:]):
        dx, dy = c["E"] - prev["E"], c["N"] - prev["N"]
        L = math.hypot(dx, dy)
        src.append(model_at(c["ch_m"] - c["Ts_m"]))
        dst.append((c["E"] - c["Ts_m"] * dx / L, c["N"] - c["Ts_m"] * dy / L))
    fit = fit_similarity(src, dst)
    if abs(fit["scale"] / unit_m - 1) > 0.01 or max(fit["residuals_m"]) > 10.0:
        raise ValueError(f"{dxf}: the ticks do not fit the curve table (scale {fit['scale']:.6f}, residuals up to "
                         f"{max(fit['residuals_m']):.1f} m)")

    def lonlat(p):
        E, N = fit["apply"](p)
        lon, lat = utm_to_lonlat(E, N, zone)
        return [round(lon, 7), round(lat, 7)]
    return {"line": [lonlat(p) for p in chain], "ch_start_m": round(chs[0], 3), "ch_end_m": round(chs[-1], 3),
            "curves": curves,
            "chainage_labels": [[ch, *lonlat(p)] for ch, p in sorted(ch_labels)],
            "fit": {"scale": fit["scale"], "rotation_deg": round(fit["rotation_deg"], 4),
                    "control_points": len(src), "residual_max_m": round(max(fit["residuals_m"]), 1),
                    "residual_median_m": round(statistics.median(fit["residuals_m"]), 1)},
            "worst_label_tick_m": round(worst, 1)}
