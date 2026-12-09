"""Owner-check pictures of drawn corridors (`tracker corridors draw`): one of the whole city area, one per corridor.

Drawn as SVG by code (no map tiles), then PNG through rsvg-convert, else headless Chrome:
  OpenStreetMap major roads in light grey, our existing metro lines and stations, each package in its own colour with
  its number and end stations labelled, station dots filled where placed on an existing station or a landmark and
  hollow where placed only on a locality or estimated, straight stretches (no road) dashed, and a legend with the
  credit "Map data © OpenStreetMap contributors".
"""
from __future__ import annotations

import html
import json
import math
import shutil
import subprocess
import tempfile
from pathlib import Path

PAL = dict(ground="#f5f2e4", ink="#243922", cap="#e2a400", late="#983d1f", open="#3e8651", ontime="#285994",
           muted="#5a6a4f", road="#d3cfbd", road_minor="#e4e0d0", metro="#6f7a69", panel="#fbfaf3", rule="#d9d4bf")
# package colours: the site palette first, then three more that read apart from it on the ground colour
PKG_COLOURS = {1: PAL["ontime"], 2: PAL["late"], 3: PAL["open"], 4: PAL["cap"], 5: "#7b4fa1", 6: "#0f8b8d",
               7: "#c2547e", 8: "#8a6d1d", 9: "#3f5fa8", 10: "#9c4a2e", 11: "#5d7a2a", 12: "#a34a8f"}
FONT = "Barlow, 'Noto Sans', 'Segoe UI', system-ui, sans-serif"
HOLLOW = ("locality", "estimate")   # "official" (GMRC's drawing), "exact" and "landmark" are filled
MAJOR = ("trunk", "trunk_link", "primary", "primary_link", "secondary", "secondary_link")


def esc(s) -> str:
    return html.escape(str(s if s is not None else ""), quote=True)


def parts_of(g: dict | None) -> list[list]:
    if not g or not g.get("coordinates"):
        return []
    return [g["coordinates"]] if g["type"] == "LineString" else list(g["coordinates"])


def colour(n: int) -> str:
    return PKG_COLOURS.get(n, PKG_COLOURS[(n - 1) % len(PKG_COLOURS) + 1])


class View:
    """Equirectangular view (x scaled by cos latitude) of a lon/lat box fitted into w x h pixels."""

    def __init__(self, box, w: int, h: int, pad: float = 0.06):
        x0, y0, x1, y1 = box
        self.k = math.cos(math.radians((y0 + y1) / 2))
        self.cx, self.cy = (x0 + x1) / 2, (y0 + y1) / 2
        sx, sy = (x1 - x0) * self.k * (1 + 2 * pad), (y1 - y0) * (1 + 2 * pad)
        self.s = min(w / sx, h / sy)
        self.w, self.h = w, h
        self.box = (self.cx - w / 2 / self.s / self.k, self.cy - h / 2 / self.s,
                    self.cx + w / 2 / self.s / self.k, self.cy + h / 2 / self.s)

    def P(self, p) -> tuple[float, float]:
        return (p[0] - self.cx) * self.k * self.s + self.w / 2, (self.cy - p[1]) * self.s + self.h / 2

    def path(self, line) -> str:
        return "M" + "L".join(f"{x:.1f},{y:.1f}" for x, y in (self.P(p) for p in line))

    def hits(self, line) -> bool:
        x0, y0, x1, y1 = self.box
        return any(x0 <= p[0] <= x1 and y0 <= p[1] <= y1 for p in line)

    def km_per_px(self) -> float:
        return 111.32 / self.s


def fit_height(box, w: int, pad: float = 0.06, lo: int = 520, hi: int = 1300) -> int:
    k = math.cos(math.radians((box[1] + box[3]) / 2))
    ratio = (box[3] - box[1]) / max(1e-9, (box[2] - box[0]) * k)
    return int(min(hi, max(lo, w * ratio)))


def _bbox(lines) -> tuple:
    xs = [p[0] for l in lines for p in l]
    ys = [p[1] for l in lines for p in l]
    return min(xs), min(ys), max(xs), max(ys)


def _grow(box, km: float) -> tuple:
    dy = km / 111.32
    dx = km / (111.32 * math.cos(math.radians((box[1] + box[3]) / 2)))
    return box[0] - dx, box[1] - dy, box[2] + dx, box[3] + dy


# ------------------------------------------------------------------------------------------------ layers
def _roads(v: View, roads: list[dict]) -> list[str]:
    minor, major = [], []
    for r in roads:
        if r["hw"] not in MAJOR and r["hw"] not in ("tertiary", "tertiary_link"):
            continue
        line = [(n[1], n[2]) for n in r["nodes"]]
        if not v.hits(line):
            continue
        (major if r["hw"] in MAJOR else minor).append(v.path(line))
    out = []
    if minor:
        out.append(f'<path d="{"".join(minor)}" fill="none" stroke="{PAL["road_minor"]}" stroke-width="1" '
                   f'stroke-linecap="round" stroke-linejoin="round"/>')
    if major:
        out.append(f'<path d="{"".join(major)}" fill="none" stroke="{PAL["road"]}" stroke-width="2" '
                   f'stroke-linecap="round" stroke-linejoin="round"/>')
    return out


def _metro(v: View, lines: list[list], stations: list[dict]) -> list[str]:
    out = []
    for l in lines:
        if v.hits(l):
            out.append(f'<path d="{v.path(l)}" fill="none" stroke="{PAL["panel"]}" stroke-width="7" stroke-linecap="round" '
                       f'stroke-linejoin="round"/><path d="{v.path(l)}" fill="none" stroke="{PAL["metro"]}" '
                       f'stroke-width="4" stroke-linecap="round" stroke-linejoin="round"/>')
    for s in stations:
        p = (s["lon"], s["lat"])
        if v.hits([p]):
            x, y = v.P(p)
            out.append(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="3" fill="{PAL["panel"]}" stroke="{PAL["metro"]}" '
                       f'stroke-width="1.5"/>')
    return out


DASH = {"estimate": "14 7", "fallback": "5 5", "straight": "1.5 7"}   # GMRC's drawing: solid


def _package(v: View, f: dict, width: float = 6.0) -> list[str]:
    """GMRC's own drawing solid; our estimate dashed (long dashes on wide roads, short on narrower roads, dots where
    it is a straight line)."""
    parts = parts_of(f.get("geometry"))
    if not parts:
        return []
    p = f["properties"]
    col = colour(p["package"])
    d = "".join(v.path(x) for x in parts)
    out = [f'<path d="{d}" fill="none" stroke="{PAL["panel"]}" stroke-width="{width + 4}" stroke-linecap="round" '
           f'stroke-linejoin="round" stroke-opacity="0.9"/>']
    if not p.get("estimated", True):
        out.append(f'<path d="{d}" fill="none" stroke="{col}" stroke-width="{width}" stroke-linecap="round" '
                   f'stroke-linejoin="round"/>')
        return out
    special = [(part, "straight") for part in p.get("straight") or []] + \
              [(part, "fallback") for part in p.get("fallback") or []]
    out.append(f'<path d="{d}" fill="none" stroke="{col}" stroke-width="{width}" stroke-dasharray="{DASH["estimate"]}" '
               f'stroke-linecap="butt" stroke-linejoin="round"/>')
    for part, kind in special:  # blank the long dashes there, then draw that stretch's own pattern
        dp = v.path(part)
        cap = "round" if kind == "straight" else "butt"
        out.append(f'<path d="{dp}" fill="none" stroke="{PAL["ground"]}" stroke-width="{width + 1}" '
                   f'stroke-linecap="butt"/><path d="{dp}" fill="none" stroke="{col}" stroke-width="{width}" '
                   f'stroke-dasharray="{DASH[kind]}" stroke-linecap="{cap}"/>')
    return out


def _dots(v: View, f: dict, r: float = 5.5) -> list[str]:
    p = f["properties"]
    col = colour(p["package"])
    out = []
    for s in p["stations"]:
        if not s["placed"]:
            continue
        x, y = v.P((s["lon"], s["lat"]))
        hollow = s["confidence"] in HOLLOW
        fill = PAL["panel"] if hollow else col
        stroke = col if hollow else PAL["panel"]
        out.append(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="{r}" fill="{fill}" stroke="{stroke}" '
                   f'stroke-width="{2.6 if hollow else 1.8}"/>')
    return out


class Labels:
    """Greedy label placement: the first of eight spots around a point that overlaps nothing placed so far."""

    def __init__(self, w: int, h: int):
        self.boxes: list[tuple] = []
        self.w, self.h = w, h

    def block(self, x: float, y: float, r: float) -> None:
        self.boxes.append((x - r, y - r, x + r, y + r))

    def free(self, b) -> bool:
        if b[0] < 4 or b[1] < 4 or b[2] > self.w - 4 or b[3] > self.h - 4:
            return False
        return not any(not (b[2] < o[0] or b[0] > o[2] or b[3] < o[1] or b[1] > o[3]) for o in self.boxes)

    def place(self, x: float, y: float, text: str, size: int = 15, weight: int = 700, colour_: str = PAL["ink"],
              gap: float = 9, force: bool = True) -> str:
        w = 0.56 * size * len(text) + 4
        h = size + 4
        spots = [(x + gap, y - h / 2, "start"), (x - gap - w, y - h / 2, "end"), (x - w / 2, y - gap - h, "middle"),
                 (x - w / 2, y + gap, "middle"), (x + gap, y - gap - h, "start"), (x + gap, y + gap, "start"),
                 (x - gap - w, y - gap - h, "end"), (x - gap - w, y + gap, "end")]
        pick = next((sp for sp in spots if self.free((sp[0], sp[1], sp[0] + w, sp[1] + h))), None)
        if pick is None:
            if not force:
                return ""
            pick = spots[0]
        bx, by, anchor = pick
        self.boxes.append((bx, by, bx + w, by + h))
        tx = bx if anchor == "start" else bx + w if anchor == "end" else bx + w / 2
        return (f'<text x="{tx:.1f}" y="{by + h - 5:.1f}" text-anchor="{anchor}" font-size="{size}" '
                f'font-weight="{weight}" fill="{colour_}" stroke="{PAL["ground"]}" stroke-width="4" '
                f'paint-order="stroke">{esc(text)}</text>')


def _badge(v: View, f: dict, lab: Labels) -> str:
    parts = parts_of(f.get("geometry"))
    if not parts:
        return ""
    line = max(parts, key=len)
    # a point on the line as near halfway as leaves the station dots and other badges clear
    pts, total = [v.P(line[0])], 0.0
    acc = [0.0]
    for a, b in zip(line, line[1:]):
        pa, pb = v.P(a), v.P(b)
        seg = math.dist(pa, pb)
        for t in range(1, max(1, int(seg // 6)) + 1):  # every ~6 px
            u = t / max(1, int(seg // 6))
            pts.append((pa[0] + u * (pb[0] - pa[0]), pa[1] + u * (pb[1] - pa[1])))
            acc.append(total + u * seg)
        total += seg
    order = sorted(range(len(pts)), key=lambda i: abs(acc[i] - total / 2))
    k = next((i for i in order if lab.free((pts[i][0] - 16, pts[i][1] - 16, pts[i][0] + 16, pts[i][1] + 16))), order[0])
    x, y = pts[k]
    n = f["properties"]["package"]
    lab.block(x, y, 15)
    return (f'<circle cx="{x:.1f}" cy="{y:.1f}" r="14" fill="{colour(n)}" stroke="{PAL["panel"]}" stroke-width="2.5"/>'
            f'<text x="{x:.1f}" y="{y + 6:.1f}" text-anchor="middle" font-size="17" font-weight="800" '
            f'fill="#fff">{n}</text>')


def _scale(v: View, x: float, y: float) -> str:
    kmpp = v.km_per_px()
    nice = next((c for c in (0.5, 1, 2, 5, 10, 20) if c / kmpp >= 90), 20)
    px = nice / kmpp
    return (f'<g><rect x="{x - 8}" y="{y - 22}" width="{px + 64}" height="32" rx="4" fill="{PAL["panel"]}" '
            f'opacity="0.9"/><path d="M{x},{y}h{px:.1f}" stroke="{PAL["ink"]}" stroke-width="3"/>'
            f'<path d="M{x},{y - 5}v10M{x + px:.1f},{y - 5}v10" stroke="{PAL["ink"]}" stroke-width="2"/>'
            f'<text x="{x + px + 8:.1f}" y="{y + 5}" font-size="14" fill="{PAL["ink"]}">{nice:g} km</text></g>')


def _pct(p: dict) -> str:
    if p.get("drawn_km") and p.get("off_pct") is None:  # no official length on record
        where = "on OpenStreetMap" if p.get("basis") == "osm" else "estimated"
        return f"{p['drawn_km']:.2f} km {where} (no official length on record)"
    if p.get("off_pct") is None:
        return "not drawn"
    if not p.get("estimated", True):
        return f"{p['drawn_km']:.3f} km in GMRC's drawing ({p['off_pct']:+.1f}%)"
    if p.get("basis") == "osm":
        return f"{p['drawn_km']:.2f} km on OpenStreetMap ({p['off_pct']:+.0f}%)"
    s = f"{p['drawn_km']:.2f} km estimated ({p['off_pct']:+.0f}%)"
    if p.get("length_note"):
        s += ", set by length"
    return s


# ------------------------------------------------------------------------------------------------ the pictures
def picture(fc: dict, osm: dict, metro_lines: list[list], metro_stations: list[dict], *, only: str | None = None,
            title: str, w_map: int = 1300, w_panel: int = 470) -> str:
    """The SVG of all packages (only=None) or of one corridor (only=corridor id), with its legend panel."""
    feats = [f for f in fc["features"] if f.get("geometry") and (only is None or f["properties"]["corridor"] == only)]
    others = [f for f in fc["features"] if f.get("geometry") and f not in feats]
    pts = [c for f in feats for part in parts_of(f["geometry"]) for c in part]
    pts += [(s["lon"], s["lat"]) for f in feats for s in f["properties"]["stations"] if s["placed"]]
    box = _grow(_bbox([pts]), 1.2 if only else 1.0)
    h = fit_height(box, w_map)
    v = View(box, w_map, h)
    body = [f'<rect width="{w_map + w_panel}" height="{h}" fill="{PAL["ground"]}"/>',
            f'<defs><clipPath id="m"><rect width="{w_map}" height="{h}"/></clipPath></defs><g clip-path="url(#m)">']
    body += _roads(v, osm["roads"])
    body += _metro(v, metro_lines, metro_stations)
    for f in others:  # the other corridors, faint, for context
        for g in parts_of(f["geometry"]):
            if v.hits(g):
                body.append(f'<path d="{v.path(g)}" fill="none" stroke="{colour(f["properties"]["package"])}" '
                            f'stroke-width="3" stroke-opacity="0.35" stroke-linecap="round"/>')
    for f in feats:
        body += _package(v, f, width=6.5 if only else 6.0)
    lab = Labels(w_map, h)
    for f in feats:
        for s in f["properties"]["stations"]:
            if s["placed"]:
                lab.block(*v.P((s["lon"], s["lat"])), 7)
    for f in feats:
        body += _dots(v, f)
    badges = [_badge(v, f, lab) for f in feats]
    texts = []
    named = set()
    for f in feats:  # end stations of each package (all placed stations on a corridor picture)
        p = f["properties"]
        ends = [p["from"], p["to"]]
        if only:
            ends += [s for s in p["stations"] if s["placed"]]
        for e in ends:
            if e.get("lon") is None or e["name"] in named:
                continue
            named.add(e["name"])
            x, y = v.P((e["lon"], e["lat"]))
            nm = e["name"] + {"cut": " (split)", "estimate": " (estimate)"}.get(e.get("confidence"), "")
            texts.append(lab.place(x, y, nm, size=15 if only else 14, colour_=PAL["ink"]))
    body += texts + badges
    body.append("</g>")
    body.append(_scale(v, 24, h - 24))
    body += _panel(fc, feats, w_map, w_panel, h, title, only)
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{w_map + w_panel}" height="{h}" '
            f'viewBox="0 0 {w_map + w_panel} {h}" font-family="{FONT}"><title>{esc(title)}</title>'
            + "".join(body) + "</svg>")


def _panel(fc: dict, feats: list[dict], x0: int, w: int, h: int, title: str, only: str | None) -> list[str]:
    out = [f'<rect x="{x0}" y="0" width="{w}" height="{h}" fill="{PAL["panel"]}"/>',
           f'<path d="M{x0},0v{h}" stroke="{PAL["rule"]}" stroke-width="2"/>']
    x = x0 + 24
    y = 40
    for i, ln in enumerate(_wrap(title, 28)):
        out.append(f'<text x="{x}" y="{y + i * 28}" font-size="23" font-weight="800" fill="{PAL["ink"]}">{esc(ln)}</text>')
    y += 28 * len(_wrap(title, 28)) + 4
    official = [f for f in feats if not f["properties"].get("estimated", True)]
    osm = [f for f in feats if f["properties"].get("basis") == "osm"]
    ours = len(feats) - len(official) - len(osm)
    blurb = ("Solid: the agency's own tender drawing. " if official else "") + (
        "Dashed: our estimate, the agency's station names placed on OpenStreetMap and joined along wide roads. "
        if ours else "") + ("Dashed: the line as OpenStreetMap contributors propose it. " if osm else "")
    for ln in _wrap(blurb, 52):
        out.append(f'<text x="{x}" y="{y}" font-size="14" fill="{PAL["muted"]}">{esc(ln)}</text>')
        y += 19
    y += 14
    for f in feats:
        p = f["properties"]
        col = colour(p["package"])
        out.append(f'<circle cx="{x + 13}" cy="{y - 5}" r="13" fill="{col}"/><text x="{x + 13}" y="{y + 1}" '
                   f'text-anchor="middle" font-size="15" font-weight="800" fill="#fff">{p["package"]}</text>')
        name = p.get("name") or f'{p["from"]["name"]} – {p["to"]["name"]}'
        out.append(f'<text x="{x + 36}" y="{y - 4}" font-size="15" font-weight="700" fill="{PAL["ink"]}">'
                   f'{esc(name if len(name) <= 46 else name[:45] + "…")}</text>')
        ok = p.get("length_ok")
        mark = "" if ok is None else (" ✓" if ok else f" off by more than {p['tolerance_pct']:g}%")
        line2 = (f"tender {p['tender_km']:g} km · " if p.get("tender_km") else "") + f"{_pct(p)}{mark}"
        out.append(f'<text x="{x + 36}" y="{y + 15}" font-size="13" fill="{PAL["muted"]}">{esc(line2)}</text>')
        y += 44
        if only:
            st = [s for s in p["stations"]]
            for s in st:
                if y > h - 190:
                    break
                tag = ("not placed" if not s["placed"] else s["confidence"]) + (" · end" if s["role"] == "end" else "")
                dot_fill = PAL["panel"] if (not s["placed"] or s["confidence"] in HOLLOW) else col
                dash = ' stroke-dasharray="2 2"' if not s["placed"] else ""
                out.append(f'<circle cx="{x + 44}" cy="{y - 4}" r="4.5" fill="{dot_fill}" stroke="{col}" '
                           f'stroke-width="2"{dash}/><text x="{x + 56}" y="{y}" font-size="13" fill="{PAL["ink"]}">'
                           f'{esc(s["name"])}</text><text x="{x0 + w - 20}" y="{y}" text-anchor="end" font-size="12" '
                           f'fill="{PAL["muted"]}">{esc(tag)}</text>')
                y += 18
            y += 8
    # symbols
    rows = [("metro", "Existing metro lines (our data)"), ("road", "Major roads (OpenStreetMap)")]
    if official:
        rows.append(("solid", "GMRC's tender drawing (official)"))
    if ours:
        rows += [("estimate", "Estimate along wide roads"), ("fallback", "Estimate on narrower roads"),
                 ("straight", "Estimate as a straight line (river, no road)")]
    if osm:
        rows.append(("estimate", "OpenStreetMap contributors' line (works or proposal)"))
    rows += [("full", "Station: agency drawing, existing station or landmark"),
             ("hollow", "Station placed on a locality only, or estimated")]
    if any("(split)" in t for t in body_texts(feats)):
        rows.append(("split", "(split): package end not found, put by chainage"))
    y = max(y + 6, h - 24 - 22 * len(rows) - 10)
    for kind, text in rows:
        if kind == "metro":
            out.append(f'<path d="M{x},{y - 5}h34" stroke="{PAL["metro"]}" stroke-width="4"/>')
        elif kind == "road":
            out.append(f'<path d="M{x},{y - 5}h34" stroke="{PAL["road"]}" stroke-width="3"/>')
        elif kind == "solid":
            out.append(f'<path d="M{x},{y - 5}h34" stroke="{PAL["ink"]}" stroke-width="5"/>')
        elif kind in DASH:
            cap = "round" if kind == "straight" else "butt"
            out.append(f'<path d="M{x},{y - 5}h34" stroke="{PAL["ink"]}" stroke-width="5" '
                       f'stroke-dasharray="{DASH[kind]}" stroke-linecap="{cap}"/>')
        elif kind == "split":
            out.append(f'<text x="{x}" y="{y}" font-size="13" font-weight="700" fill="{PAL["ink"]}">( )</text>')
        elif kind == "full":
            out.append(f'<circle cx="{x + 17}" cy="{y - 5}" r="5.5" fill="{PAL["ink"]}"/>')
        else:
            out.append(f'<circle cx="{x + 17}" cy="{y - 5}" r="5.5" fill="{PAL["panel"]}" stroke="{PAL["ink"]}" '
                       f'stroke-width="2.4"/>')
        out.append(f'<text x="{x + 46}" y="{y}" font-size="13" fill="{PAL["ink"]}">{esc(text)}</text>')
        y += 22
    out.append(f'<text x="{x}" y="{h - 18}" font-size="13" font-weight="700" fill="{PAL["ink"]}">'
               f'{esc(fc.get("attribution") or "Map data © OpenStreetMap contributors")}</text>')
    return out


def body_texts(feats: list[dict]) -> list[str]:
    """The end labels a picture shows (to know which legend rows it needs)."""
    return [e["name"] + (" (split)" if e.get("confidence") == "cut" else "")
            for f in feats for e in (f["properties"]["from"], f["properties"]["to"])]


def _wrap(s: str, n: int) -> list[str]:
    out, cur = [], ""
    for wd in str(s).split():
        if cur and len(cur) + 1 + len(wd) > n:
            out.append(cur)
            cur = wd
        else:
            cur = (cur + " " + wd).strip()
    return out + ([cur] if cur else [])


def metro_layer(export_dir: Path | None, system: str) -> tuple[list[list], list[dict]]:
    """Our existing lines and stations of one system (geo/metro.geojson, geo/metro-stations.geojson)."""
    lines, stations = [], []
    if not export_dir:
        return lines, stations
    p = Path(export_dir) / "geo" / "metro.geojson"
    if p.exists():
        for f in json.loads(p.read_text(encoding="utf-8")).get("features") or []:
            if (f.get("properties") or {}).get("system") != system:
                continue
            g = f.get("geometry") or {}
            if g.get("type") == "LineString":
                lines.append(g["coordinates"])
            elif g.get("type") == "MultiLineString":
                lines += g["coordinates"]
    p = Path(export_dir) / "geo" / "metro-stations.geojson"
    if p.exists():
        for f in json.loads(p.read_text(encoding="utf-8")).get("features") or []:
            pr = f.get("properties") or {}
            g = f.get("geometry") or {}
            if pr.get("system") == system and g.get("type") == "Point":
                stations.append({"name": pr.get("name"), "lon": g["coordinates"][0], "lat": g["coordinates"][1]})
    return lines, stations


def svg_to_png(svg: str, out: Path) -> bool:
    """PNG through rsvg-convert, else headless Chrome / Chromium; False when neither is on the machine."""
    import re
    m = re.search(r'width="(\d+)" height="(\d+)"', svg)
    w, h = (int(m.group(1)), int(m.group(2))) if m else (1600, 1000)
    exe = shutil.which("rsvg-convert")
    if exe:
        p = subprocess.run([exe, "-w", str(w), "-o", str(out)], input=svg.encode("utf-8"), capture_output=True)
        return p.returncode == 0
    for name in ("google-chrome", "chromium", "chromium-browser"):
        exe = shutil.which(name)
        if not exe:
            continue
        with tempfile.TemporaryDirectory() as td:
            src = Path(td) / "map.svg"
            src.write_text(svg, encoding="utf-8")
            p = subprocess.run([exe, "--headless=new", "--disable-gpu", "--hide-scrollbars", f"--screenshot={out}",
                                f"--window-size={w},{h}", src.as_uri()], capture_output=True, timeout=120)
        return p.returncode == 0 and Path(out).exists()
    return False


def render_all(fc: dict, osm: dict, export_dir: Path | None, system: str, out_dir: Path, title: str) -> list[Path]:
    """The overview and one picture per corridor: PNG (and the SVG beside it)."""
    out_dir.mkdir(parents=True, exist_ok=True)
    lines, stations = metro_layer(export_dir, system)
    corridors = []
    for f in fc["features"]:
        c = f["properties"]["corridor"]
        if c not in corridors:
            corridors.append(c)
    jobs = [(fc["name"], None, title)]
    for c in corridors:
        name = next(f["properties"]["corridor_name"] for f in fc["features"] if f["properties"]["corridor"] == c)
        jobs.append((f'{fc["name"]}-{c}', c, f"{title.split(' (')[0]}: {name}"))
    written = []
    for stem, only, t in jobs:
        svg = picture(fc, osm, lines, stations, only=only, title=t)
        (out_dir / f"{stem}.svg").write_text(svg, encoding="utf-8")
        png = out_dir / f"{stem}.png"
        if svg_to_png(svg, png):
            written.append(png)
        else:
            written.append(out_dir / f"{stem}.svg")
    return written
