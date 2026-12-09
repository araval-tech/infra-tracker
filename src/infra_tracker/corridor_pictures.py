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
import re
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
        w = (0.62 if weight >= 700 else 0.6) * size * len(text) + 6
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
    x = min(x, v.w - px - 72)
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


# ------------------------------------------------------------------------------------------------ a mapped line's packages
# Pictures of a line mapped station by station (corridor_mapped.py) for news articles and the owner's check: one of
# the whole line and one per contract package, on a street basemap drawn from OpenStreetMap (roads, locality names),
# in the site's map colours. Stations are named in full; positions we estimated are dashed rings; interchanges have
# a second ring; the package's ends are marked and named.
SITE = dict(land="#e5e8d1", road="#fbfaf2", road_case="#c9cdb3", label="#3b4c37", muted="#6b7a62", halo="#e5e8d1",
            ink="#243922", panel="#fbfaf3", rule="#d6dbc1")
LINE_COLOURS = {"red": "#d6332e", "blue": "#2f6fc0", "yellow": "#d9a400", "green": "#2e9a4a", "violet": "#7d3fb8",
                "purple": "#86379d", "pink": "#e0558f", "magenta": "#b8317b", "orange": "#e57d25", "grey": "#8a8a8a",
                "aqua": "#1aa2bf", "brown": "#8b5a2b", "gold": "#b8902a", "golden": "#b8902a", "silver": "#9a9ea3"}
LEGEND_W = 390
KIND_DASH = {"official": None, "track": None, "osm": "16 6", "estimate": "8 6"}
KIND_LABEL = {"official": "Route from the agency's drawings", "track": "Track in place (OpenStreetMap)",
              "osm": "Works and proposal as mapped on OpenStreetMap", "estimate": "Our estimate"}


def line_colour(name: str | None) -> str:
    import re
    words = "red|blue|yellow|green|violet|purple|pink|magenta|orange|grey|aqua|brown|golden|gold|silver"
    # "Blue Line: ...", or Mumbai's "Line 5 (Orange): ..."
    m = re.search(rf"\b({words})\s+line\b", name or "", re.I) or re.search(rf"\(({words})\)", name or "", re.I)
    return LINE_COLOURS[m.group(1).lower()] if m else PAL["ontime"]


def _street_roads(v: View, roads: list[dict]) -> list[str]:
    widths = {0: (7.5, 5.5), 1: (6, 4.2), 2: (4.4, 3), 3: (2.8, 1.8)}
    cls_of = {"motorway": 0, "trunk": 0, "primary": 1, "secondary": 2, "tertiary": 3, "trunk_link": 3,
              "primary_link": 3, "secondary_link": 3, "motorway_link": 3, "tertiary_link": 3}
    by: dict[int, list[str]] = {}
    for r in roads:
        c = cls_of.get(r["hw"])
        if c is None:
            continue
        line = [(n[1], n[2]) for n in r["nodes"]]
        if v.hits(line):
            by.setdefault(c, []).append(v.path(line))
    out = []
    for c in (3, 2, 1, 0):
        if by.get(c):
            out.append(f'<path d="{"".join(by[c])}" fill="none" stroke="{SITE["road_case"]}" stroke-width="{widths[c][0]}" '
                       f'stroke-linecap="round" stroke-linejoin="round"/>')
    for c in (3, 2, 1, 0):
        if by.get(c):
            out.append(f'<path d="{"".join(by[c])}" fill="none" stroke="{SITE["road"]}" stroke-width="{widths[c][1]}" '
                       f'stroke-linecap="round" stroke-linejoin="round"/>')
    return out


def _road_names(v: View, roads: list[dict], lab: "Labels", limit: int = 8) -> list[str]:
    """The longest named major roads in view, named once each along a straight stretch near the middle."""
    best: dict[str, tuple[float, list]] = {}
    for r in roads:
        if r["hw"] not in ("trunk", "primary", "secondary") or not r.get("name"):
            continue
        pts = [v.P((n[1], n[2])) for n in r["nodes"] if v.hits([(n[1], n[2])])]
        if len(pts) < 2:
            continue
        L = sum(math.dist(a, b) for a, b in zip(pts, pts[1:]))
        if L > best.get(r["name"], (0, None))[0]:
            best[r["name"]] = (L, pts)
    out = []
    for name, (L, pts) in sorted(best.items(), key=lambda kv: -kv[1][0])[:limit]:
        if L < 160:
            continue
        mid = len(pts) // 2
        a, b = pts[max(0, mid - 1)], pts[min(len(pts) - 1, mid + 1)]
        ang = math.degrees(math.atan2(b[1] - a[1], b[0] - a[0]))
        if ang > 90:
            ang -= 180
        if ang < -90:
            ang += 180
        x, y = (a[0] + b[0]) / 2, (a[1] + b[1]) / 2
        w = 0.5 * 12 * len(name)
        box = (x - w / 2 - 4, y - 10, x + w / 2 + 4, y + 10) if abs(ang) < 30 else (x - 12, y - w / 2, x + 12, y + w / 2)
        if not lab.free(box):
            continue
        lab.boxes.append(box)
        out.append(f'<text transform="translate({x:.1f},{y:.1f}) rotate({ang:.1f})" text-anchor="middle" dy="4" '
                   f'font-size="12" font-style="italic" fill="{SITE["muted"]}" stroke="{SITE["road"]}" stroke-width="3" '
                   f'paint-order="stroke">{esc(name)}</text>')
    return out


GENERIC_PLACE = re.compile(r"(?i)^(sector|pocket|block|phase|part|extension|ext\.?)\b|^[a-z]{1,2}[- ]?\d+[a-z]?$|^\d")


def _key(name: str) -> str:
    """a name as compared for repeats: "Chhattarpur" = "Chhatarpur" = "Chattarpur" """
    return re.sub(r"(.)\1+", r"\1", re.sub(r"[^a-z]", "", (name or "").lower()).replace("h", ""))


def _places(v: View, points: list[dict], lab: "Labels", near: list | None = None, max_rank: int = 2,
            within_km: float = 99.0, skip: set | None = None) -> list[str]:
    """Locality names, the bigger first, each where it does not cover what is placed; generic names ("Sector 3",
    "D-4") left off; with `near` (the line), only within within_km of it."""
    rank = {"place=suburb": 0, "place=town": 0, "place=quarter": 1, "place=neighbourhood": 1, "place=village": 1,
            "place=locality": 2}
    out, seen = [], set(skip or ())
    for p in sorted((p for p in points if rank.get(p.get("tag"), 9) <= max_rank), key=lambda p: rank[p["tag"]]):
        if _key(p["name"]) in seen or not v.hits([(p["lon"], p["lat"])]) or GENERIC_PLACE.search(p["name"]):
            continue
        if near and min(math.dist(v.P((p["lon"], p["lat"])), v.P(q)) for q in near) * v.km_per_px() > within_km:
            continue
        x, y = v.P((p["lon"], p["lat"]))
        size = 15 if rank[p["tag"]] == 0 else 13
        w = 0.55 * size * len(p["name"])
        box = (x - w / 2 - 3, y - size / 2 - 3, x + w / 2 + 3, y + size / 2 + 3)
        if not lab.free(box):
            continue
        seen.add(_key(p["name"]))
        lab.boxes.append(box)
        caps = rank[p["tag"]] == 0
        out.append(f'<text x="{x:.1f}" y="{y + size / 3:.1f}" text-anchor="middle" font-size="{size - (1 if caps else 0)}" '
                   f'font-weight="{600 if caps else 500}" letter-spacing="{0.6 if caps else 0}" fill="{SITE["muted"]}" '
                   f'stroke="{SITE["halo"]}" stroke-width="3.5" paint-order="stroke">'
                   f'{esc(p["name"].upper() if caps else p["name"])}</text>')
    return out


def _seg(v: View, coords: list, kind: str, col: str, width: float, opacity: float = 1.0) -> str:
    d = v.path(coords)
    dash = KIND_DASH.get(kind)
    return (f'<path d="{d}" fill="none" stroke="{SITE["panel"]}" stroke-width="{width + 4}" stroke-linecap="round" '
            f'stroke-linejoin="round" opacity="{opacity}"/>'
            f'<path d="{d}" fill="none" stroke="{col}" stroke-width="{width}" stroke-linejoin="round" '
            f'stroke-linecap="{"butt" if dash else "round"}"{f" stroke-dasharray={chr(34)}{dash}{chr(34)}" if dash else ""} '
            f'opacity="{opacity}"/>')


def mapped_picture(fc: dict, osm: dict, line_id: str, package: str | None = None, w: int = 1200, h: int = 760,
                   title: str | None = None) -> str:
    feats = [f for f in fc["features"] if f["properties"].get("line") == line_id]
    segs = [f for f in feats if f["properties"]["feature"] == "segment"]
    stations = [f for f in feats if f["properties"]["feature"] == "station"]
    marks = [f for f in feats if f["properties"]["feature"] == "mark"]
    pkgs = [f for f in feats if f["properties"]["feature"] == "package"]
    summary = next(s for s in fc["lines"] if s["id"] == line_id)
    col = line_colour(summary.get("name"))
    pk = next((f for f in pkgs if f["properties"]["code"] == package), None) if package else None
    focus = pk["geometry"]["coordinates"] if pk else [c for f in segs for c in f["geometry"]["coordinates"]]
    box = _grow(_bbox([focus]), 0.9 if pk else 1.2)
    # room for the title block above and the legend below: the line keeps clear of both
    dy = box[3] - box[1]
    box = (box[0], box[1] - 0.22 * dy, box[2], box[3] + 0.26 * dy)
    v = View(box, w, h, pad=0.04)
    lab = Labels(w, h)
    # the title block and the legend keep their corners
    lab.boxes += [(0, 0, 560, 118), (0, h - 160, LEGEND_W + 24, h), (w - 560, h - 34, w, h)]
    body = [f'<rect width="{w}" height="{h}" fill="{SITE["land"]}"/>']
    body += _street_roads(v, osm.get("roads") or [])
    lo, hi = (pk["properties"]["from_km"], pk["properties"]["to_km"]) if pk else (None, None)
    # the line: outside the package faint, the package itself full strength
    line_parts = []
    for f in segs:
        pr = f["properties"]
        body.append(_seg(v, f["geometry"]["coordinates"], pr["kind"], col, 5 if not pk else 4, 1.0 if not pk else 0.35))
        line_parts.append(f["geometry"]["coordinates"])
    if pk:
        kinds = {f["properties"]["kind"] for f in segs}
        kind = "osm" if "osm" in kinds else next(iter(kinds))
        body.append(_seg(v, pk["geometry"]["coordinates"], kind, col, 7))
    # stations and marks: dots first (labels keep off them), then names
    dots, names = [], []
    in_pkg = set(pk["properties"]["stations"]) if pk else None
    for f in stations:
        x, y = v.P(f["geometry"]["coordinates"])
        lab.block(x, y, 9)
    for f in stations:
        pr = f["properties"]
        x, y = v.P(f["geometry"]["coordinates"])
        if not (0 <= x <= w and 0 <= y <= h):
            continue
        strong = in_pkg is None or pr["name"] in in_pkg or pr["name"] in (pk["properties"]["from_name"], pk["properties"]["to_name"])
        est = pr.get("confidence") == "estimate"
        if pr.get("interchange"):
            dots.append(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="11" fill="{SITE["panel"]}" stroke="{SITE["ink"]}" stroke-width="2"/>')
        dots.append(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="{6.5 if strong else 5}" fill="{SITE["panel"]}" stroke="{col}" '
                    f'stroke-width="3"{" stroke-dasharray=" + chr(34) + "3 2.4" + chr(34) if est else ""} '
                    f'opacity="{1 if strong else 0.6}"/>')
        if pk and pr["name"] in (pk["properties"]["from_name"], pk["properties"]["to_name"]):
            continue   # named by the package's end label
        names.append(lab.place(x, y, pr["name"], size=17 if strong else 14, weight=700 if strong else 500,
                               colour_=SITE["ink"] if strong else SITE["muted"], gap=13, force=strong))
    visible_marks: list[str] = []
    for f in marks:
        pr = f["properties"]
        x, y = v.P(f["geometry"]["coordinates"])
        if not (0 <= x <= w and 0 <= y <= h) or pr["kind"] not in ("ramp", "depot"):
            continue   # a package boundary at a chainage is drawn by the package's end tick
        if pr["kind"] == "ramp":
            dots.append(f'<rect x="{x - 5:.1f}" y="{y - 5:.1f}" width="10" height="10" transform="rotate(45 {x:.1f} {y:.1f})" '
                        f'fill="{SITE["ink"]}" stroke="{SITE["panel"]}" stroke-width="1.5"/>')
        else:
            dots.append(f'<rect x="{x - 7:.1f}" y="{y - 7:.1f}" width="14" height="14" rx="2" fill="{SITE["panel"]}" '
                        f'stroke="{SITE["ink"]}" stroke-width="2.4"/>')
        lab.block(x, y, 8)
        visible_marks.append(pr["kind"])
        if pk and pr["name"] in (pk["properties"]["from_name"], pk["properties"]["to_name"]):
            continue   # named by the package's end label
        names.append(lab.place(x, y, pr["name"], size=13, weight=600, colour_=SITE["ink"], gap=10, force=False))
    ends = []
    if pk:
        c = pk["geometry"]["coordinates"]
        for (p0, p1), word, nm in (((c[0], c[1]), "starts", pk["properties"]["from_name"]),
                                   ((c[-1], c[-2]), "ends", pk["properties"]["to_name"])):
            x, y = v.P(p0)
            x1, y1 = v.P(p1)
            ang = math.atan2(y1 - y, x1 - x) + math.pi / 2
            dx, dy = 13 * math.cos(ang), 13 * math.sin(ang)
            ends.append(f'<path d="M{x - dx:.1f},{y - dy:.1f}L{x + dx:.1f},{y + dy:.1f}" stroke="{SITE["ink"]}" '
                        f'stroke-width="4" stroke-linecap="round"/>')
            ends.append(lab.place(x, y, f"{package} {word}: {nm}", size=14, weight=700, colour_=SITE["ink"], gap=16))
    roads = _road_names(v, osm.get("roads") or [], lab)
    near = [c for part in line_parts for c in part[::4]]
    skip = {_key(f["properties"]["name"]) for f in stations}
    places = (_places(v, osm.get("points") or [], lab, near, max_rank=2, within_km=1.6, skip=skip) if pk else
              _places(v, osm.get("points") or [], lab, near, max_rank=1, within_km=2.0, skip=skip))
    # title block
    p = pk["properties"] if pk else None
    head = title or summary.get("name")
    lines = []
    if p:
        lines.append((f"Package {p['code']}: {p['from_name']} to {p['to_name']}", 22, 800))
        bits = [f"{p['drawn_km']:.1f} km as drawn" + (f" (our records: {p['record_km']:g} km)" if p.get('record_km') else ""),
                p.get("kind") or "", f"{len(p['stations'])} stations" if p.get("stations") else ""]
        lines.append((" · ".join(b for b in bits if b), 15, 500))
        if p.get("contractor"):
            lines.append((f"Contractor: {p['contractor']}", 15, 500))
    else:
        lines.append((head, 22, 800))
        versus = (f"{summary['official_km']:g} km official ({summary['diff_pct']:+.1f} %)"
                  if summary.get("official_km") else "no official length")
        lines.append((f"{summary['drawn_km']:.1f} km as drawn, {versus} · {len(stations)} stations", 15, 500))
    tb = [f'<rect x="12" y="12" width="540" height="{28 + 24 * len(lines) + (18 if p else 0)}" rx="8" fill="{SITE["panel"]}" '
          f'stroke="{SITE["rule"]}"/>']
    y = 40
    if p:
        tb.append(f'<text x="28" y="{y - 2}" font-size="13" font-weight="600" letter-spacing="0.6" fill="{SITE["muted"]}">'
                  f'{esc((head or "").upper())}</text>')
        y += 22
    for text, size, weight in lines:
        tb.append(f'<text x="28" y="{y}" font-size="{size}" font-weight="{weight}" fill="{SITE["ink"]}">{esc(text)}</text>')
        y += 24
    # legend
    kinds = []
    for f in segs:
        if f["properties"]["kind"] not in kinds:
            kinds.append(f["properties"]["kind"])
    def seen(f):
        x, y = v.P(f["geometry"]["coordinates"])
        return 0 <= x <= w and 0 <= y <= h
    shown = [f for f in stations if seen(f)]
    rows = [("line", k) for k in kinds]
    if any(f["properties"].get("confidence") != "estimate" for f in shown):
        rows.append(("dot", "station"))
    if any(f["properties"].get("confidence") == "estimate" for f in shown):
        rows.append(("dot", "estimate"))
    if any(f["properties"].get("interchange") for f in shown):
        rows.append(("dot", "interchange"))
    if "ramp" in visible_marks:
        rows.append(("mark", "ramp"))
    if "depot" in visible_marks:
        rows.append(("mark", "depot"))
    lh = 22
    ly = h - 16 - lh * len(rows) - 10
    lg = [f'<rect x="12" y="{ly}" width="{LEGEND_W}" height="{lh * len(rows) + 16}" rx="8" fill="{SITE["panel"]}" stroke="{SITE["rule"]}"/>']
    yy = ly + 20
    for kind, what in rows:
        if kind == "line":
            dash = KIND_DASH.get(what)
            lg.append(f'<path d="M26,{yy - 4}h40" stroke="{col}" stroke-width="5"{" stroke-dasharray=" + chr(34) + dash + chr(34) if dash else ""}/>')
            text = KIND_LABEL[what]
        elif what == "ramp":
            lg.append(f'<rect x="41" y="{yy - 9}" width="9" height="9" transform="rotate(45 45.5 {yy - 4.5})" fill="{SITE["ink"]}"/>')
            text = "Ramp (tunnel to viaduct)"
        elif what == "depot":
            lg.append(f'<rect x="39" y="{yy - 10}" width="12" height="12" rx="2" fill="{SITE["panel"]}" stroke="{SITE["ink"]}" stroke-width="2"/>')
            text = "Depot"
        else:
            ring = f'<circle cx="46" cy="{yy - 4}" r="10" fill="{SITE["panel"]}" stroke="{SITE["ink"]}" stroke-width="2"/>' if what == "interchange" else ""
            dash = ' stroke-dasharray="3 2.4"' if what == "estimate" else ""
            lg.append(f'{ring}<circle cx="46" cy="{yy - 4}" r="6" fill="{SITE["panel"]}" stroke="{col}" stroke-width="3"{dash}/>')
            placed = {f["properties"].get("confidence") for f in shown} - {"estimate"}
            where = ("Station (position from OpenStreetMap)" if placed == {"osm"} else
                     "Station (position from the agency's drawing)" if placed == {"official"} else
                     "Station (position from the agency's drawing or OpenStreetMap)")
            text = {"station": where, "estimate": "Station, position estimated",
                    "interchange": "Interchange with another line"}[what]
        lg.append(f'<text x="76" y="{yy + 1}" font-size="13.5" fill="{SITE["ink"]}">{esc(text)}</text>')
        yy += lh
    credit = (f'<text x="{w - 14}" y="{h - 14}" text-anchor="end" font-size="12" fill="{SITE["muted"]}">'
              f'Map data © OpenStreetMap contributors · station names: {esc(fc.get("names_credit") or "official documents")} · '
              f'Kaam Chalu Hai</text>')
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}" '
            f'font-family="{FONT}">' + "".join(body) + "".join(roads) + "".join(places) + "".join(dots) + "".join(ends)
            + "".join(n for n in names if n) + "".join(tb) + "".join(lg) + _scale(v, w - 190, h - 56) + credit + "</svg>")


def render_mapped(fc: dict, osm: dict, out_dir: Path, title: str) -> list[Path]:
    """The whole line and each of its packages (PNG, with the SVG beside it), for every line of a mapped spec."""
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    made = []
    for s in fc["lines"]:
        codes = [f["properties"]["code"] for f in fc["features"]
                 if f["properties"].get("line") == s["id"] and f["properties"]["feature"] == "package"]
        for code in [None] + codes:
            svg = mapped_picture(fc, osm, s["id"], code)
            name = f"{s.get('metro_line') or s['id']}{'-' + code.lower() if code else ''}.png"
            dest = out_dir / "packages" / name
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.with_suffix(".svg").write_text(svg, encoding="utf-8")
            made.append(dest if svg_to_png(svg, dest) else dest.with_suffix(".svg"))
    return made
