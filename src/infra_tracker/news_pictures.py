"""Pictures for news articles, drawn by code from our own data (no third-party photos, no map tiles), as SVG.

  map            the story's package or line drawn from our geometry, coloured against its neighbours on the same
                 corridor (their status from the record), over state outlines (NHAI Data Lake boundaries, SoI outline
                 for the coast and border), national-highway project lines and GeoNames place labels, with a fact panel
  estimated map  for a project that is not built or not mapped yet: the end points the tenders name, looked up
                 (news_geocode.py), joined by straight dashed lines over the existing network, labelled plainly
                 "Approximate route from the tender's stretch names, not the official alignment"; an end not found
                 is left off and named in the caption. A rail or road story's is drawn in the rail and highway
                 pages' style instead where the national context is on the machine (news_preview._route_map)
  corridor map   a drawn corridor (data/corridors/, news_corridors.py): the agency's route from its tender drawings
                 solid, our estimate from the stations it names dashed, the city's metro lines in grey
  timeline       the article's dated events, oldest first
  chart          a bar chart when the story compares packages or bids

Every picture is 1200 px wide (the site shows it at the column's width; the text is sized for a phone at ~360 px).
"""
from __future__ import annotations

import html
import json
import math
import re
from functools import lru_cache
from pathlib import Path

C = dict(ground="#f5f2e4", land="#ebeedb", sea="#dfe8ea", state="#8a9478", ink="#243922", muted="#5a6a4f",
         cap="#e2a400", accent="#c2410c", late="#a8231f", open="#2f855a", building="#285994", done="#7c8b6f",
         cancelled="#a8231f", road="#c9ccb6", surface="#fbfaf3", metro="#6b46c1", panel="#243922", estimate="#c2410c")
STATUS_COLOR = {"completed": C["done"], "open_to_traffic": C["open"], "partly_open": C["open"],
                "fully_open": C["open"], "under_construction": C["building"], "terminated": C["cancelled"],
                "awarded_not_started": C["muted"], "approved_not_awarded": C["muted"]}
STATUS_WORD = {"completed": "Done", "open_to_traffic": "Open, some work left", "partly_open": "Partly open",
               "fully_open": "Open", "under_construction": "Being built", "terminated": "Contract cancelled",
               "awarded_not_started": "Builder chosen", "approved_not_awarded": "No builder yet"}
FONT = "Barlow, 'Noto Sans', 'Segoe UI', system-ui, sans-serif"
W = 1200


def esc(s) -> str:
    return html.escape(str(s if s is not None else ""), quote=True)


# ------------------------------------------------------------------------------------------------ geometry helpers
def lines_of(geom: dict | None) -> list[list]:
    if not geom:
        return []
    t, c = geom.get("type"), geom.get("coordinates")
    if t == "LineString":
        return [c]
    if t == "MultiLineString":
        return list(c)
    if t == "Polygon":
        return list(c)
    if t == "MultiPolygon":
        return [r for p in c for r in p]
    if t == "GeometryCollection":
        return [l for g in geom.get("geometries") or [] for l in lines_of(g)]
    return []


def bbox_of(lines) -> tuple[float, float, float, float]:
    xs = [p[0] for l in lines for p in l]
    ys = [p[1] for l in lines for p in l]
    return min(xs), min(ys), max(xs), max(ys)


@lru_cache(maxsize=4)
def _geo(export_dir: str, rel: str) -> list[dict]:
    p = Path(export_dir) / rel
    return json.loads(p.read_text(encoding="utf-8")).get("features") or [] if p.exists() else []


class View:
    """An equirectangular view (x scaled by cos(latitude)) of a box, fitted into w x h pixels."""

    def __init__(self, lines, points=(), w: int = 780, h: int = 600, min_span: float = 0.3, pad: float = 1.35):
        allp = [p for l in lines for p in l] + list(points)
        x0, y0, x1, y1 = bbox_of([allp]) if allp else (68.1, 6.7, 97.4, 37.1)
        self.cx, self.cy = (x0 + x1) / 2, (y0 + y1) / 2
        self.k = math.cos(math.radians(self.cy))
        sx = max((x1 - x0) * self.k, min_span) * pad
        sy = max(y1 - y0, min_span * 0.75) * pad
        self.s = min(w / sx, h / sy)
        self.w, self.h = w, h
        self.box = (self.cx - w / 2 / self.s / self.k, self.cy - h / 2 / self.s,
                    self.cx + w / 2 / self.s / self.k, self.cy + h / 2 / self.s)

    def P(self, p) -> tuple[float, float]:
        return (p[0] - self.cx) * self.k * self.s + self.w / 2, (self.cy - p[1]) * self.s + self.h / 2

    def path(self, line, close: bool = False) -> str:
        pts = [self.P(p) for p in line]
        return "M" + "L".join(f"{x:.1f},{y:.1f}" for x, y in pts) + ("Z" if close else "")

    def hits(self, lines) -> bool:
        if not lines:
            return False
        bx0, by0, bx1, by1 = bbox_of(lines)
        x0, y0, x1, y1 = self.box
        return not (bx1 < x0 or bx0 > x1 or by1 < y0 or by0 > y1)

    def inside(self, p, margin: float = 0.0) -> bool:
        x, y = self.P(p)
        return margin <= x <= self.w - margin and margin <= y <= self.h - margin

    def km_per_px(self) -> float:
        return 111.32 / self.s


def _base(v: View, export_dir: str, clip: str, context: tuple = ("nhai",)) -> list[str]:
    """Land / states, context project lines, under everything else."""
    out = [f'<rect width="{v.w}" height="{v.h}" fill="{C["sea"]}"/>']
    for f in _geo(export_dir, "geo/states.geojson"):
        ls = lines_of(f.get("geometry"))
        if ls and v.hits(ls):
            d = "".join(v.path(l, True) for l in ls)
            out.append(f'<path d="{d}" fill="{C["land"]}" stroke="{C["state"]}" stroke-width="1.3" '
                       f'stroke-dasharray="7 5" stroke-linejoin="round"/>')
    for layer in context:
        for f in _geo(export_dir, f"geo/{layer}.geojson"):
            ls = lines_of(f.get("geometry"))
            if ls and v.hits(ls):
                col = "#b9a8d9" if layer == "metro" else C["road"]
                for l in ls:
                    out.append(f'<path d="{v.path(l)}" fill="none" stroke="{col}" stroke-width="3" '
                               f'stroke-linecap="round" stroke-linejoin="round"/>')
    return out


def _labels(v: View, export_dir: str, avoid: list[tuple[float, float]], n: int = 8, min_pop: int = 0) -> list[str]:
    """The biggest GeoNames places in view, no two labels overlapping, none on the story's own line."""
    places = []
    for f in _geo(export_dir, "geo/places.geojson"):
        pr = f.get("properties") or {}
        p = f["geometry"]["coordinates"]
        if v.inside(p, 30) and (pr.get("pop") or 0) >= min_pop:
            places.append((pr.get("pop") or 0, pr.get("name"), p))
    places.sort(key=lambda x: -x[0])
    out, boxes = [], []
    for _pop, name, p in places:
        x, y = v.P(p)
        bw, bh = 9.5 * len(name) + 14, 24
        box = (x + 8, y - 12, x + 8 + bw, y + 12)
        if box[2] > v.w - 6:
            box = (x - 8 - bw, y - 12, x - 8, y + 12)
        if any(not (box[2] < b[0] or box[0] > b[2] or box[3] < b[1] or box[1] > b[3]) for b in boxes):
            continue
        if any(box[0] - 6 <= ax <= box[2] + 6 and box[1] - 6 <= ay <= box[3] + 6 for ax, ay in avoid):
            continue
        boxes.append(box)
        anchor = "start" if box[0] > x else "end"
        tx = x + 9 if anchor == "start" else x - 9
        out.append(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="3.5" fill="{C["ink"]}"/>'
                   f'<text x="{tx:.1f}" y="{y + 6:.1f}" text-anchor="{anchor}" font-size="18" fill="{C["ink"]}" '
                   f'stroke="{C["land"]}" stroke-width="4" paint-order="stroke" font-weight="600">{esc(name)}</text>')
        if len(boxes) >= n:
            break
    return out


def _scale_bar(v: View, x: float, y: float) -> str:
    kmpp = v.km_per_px()
    target = 120 * kmpp
    nice = next((c for c in (1, 2, 5, 10, 20, 25, 50, 100, 200, 500) if c >= target * 0.6), 500)
    px = nice / kmpp
    return (f'<g font-family="{FONT}"><rect x="{x - 8}" y="{y - 24}" width="{px + 70}" height="34" rx="4" '
            f'fill="{C["surface"]}" opacity="0.85"/><path d="M{x},{y}h{px:.1f}" stroke="{C["ink"]}" stroke-width="3"/>'
            f'<path d="M{x},{y - 6}v12M{x + px:.1f},{y - 6}v12" stroke="{C["ink"]}" stroke-width="2"/>'
            f'<text x="{x + px + 8:.1f}" y="{y + 6}" font-size="16" fill="{C["ink"]}">{nice} km</text></g>')


def _panel(x: int, w: int, h: int, tag: str, facts: list[tuple[str, str]], foot: str) -> list[str]:
    out = [f'<rect x="{x}" y="0" width="{w}" height="{h}" fill="{C["panel"]}"/>',
           f'<text x="{x + 28}" y="52" font-size="17" font-weight="700" letter-spacing="1.5" fill="{C["cap"]}">'
           f'{esc(tag.upper())}</text>']
    y = 100
    for label, value in facts[:5]:
        out.append(f'<text x="{x + 28}" y="{y}" font-size="17" fill="#c9d1bd">{esc(label)}</text>')
        for i, ln in enumerate(_wrap(value, 22)[:2]):
            out.append(f'<text x="{x + 28}" y="{y + 32 + i * 30}" font-size="27" font-weight="700" '
                       f'fill="#ffffff">{esc(ln)}</text>')
        y += 72 + 30 * (min(2, len(_wrap(value, 22))) - 1)
    out.append(f'<text x="{x + 28}" y="{h - 30}" font-size="17" font-weight="700" fill="{C["cap"]}">{esc(foot)}</text>')
    return out


def _wrap(s: str, n: int) -> list[str]:
    words, lines, cur = str(s).split(), [], ""
    for wd in words:
        if cur and len(cur) + 1 + len(wd) > n:
            lines.append(cur)
            cur = wd
        else:
            cur = (cur + " " + wd).strip()
    if cur:
        lines.append(cur)
    return lines or [""]


def _svg(h: int, body: list[str], title: str) -> str:
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {h}" width="{W}" height="{h}" role="img" '
            f'aria-label="{esc(title)}" font-family="{FONT}"><title>{esc(title)}</title>' + "".join(body) + "</svg>")


# ------------------------------------------------------------------------------------------------ the pictures
def package_map(*, export_dir: str, main: list[dict], neighbours: list[dict], tag: str, facts: list[tuple[str, str]],
                title: str, context: tuple = ("nhai",), h: int = 640, reach: float = 0.3,
                neighbour_word: str = "Other packages of this road") -> str:
    """main / neighbours: [{label, status, geometry}]; the story's package in the accent colour, its neighbours in one
    neutral colour with their labels (a record's status can be out of date, so the map does not colour by it)."""
    mapw = 800
    main_lines = [l for m in main for l in lines_of(m.get("geometry"))]
    near = [n for n in neighbours if lines_of(n.get("geometry"))]
    mx0, my0, mx1, my1 = bbox_of(main_lines)
    frame = list(main_lines)
    for n in near:  # the neighbours next to it come into the frame (the story is often about a gap)
        nx0, ny0, nx1, ny1 = bbox_of(lines_of(n["geometry"]))
        gap = max(nx0 - mx1, mx0 - nx1, ny0 - my1, my0 - ny1, 0)
        if gap < reach:
            frame += lines_of(n["geometry"])
    v = View(frame, w=mapw, h=h, min_span=0.35, pad=1.25)
    body = ['<defs><clipPath id="mapclip"><rect width="%d" height="%d"/></clipPath></defs>' % (mapw, h),
            '<g clip-path="url(#mapclip)">', *_base(v, export_dir, "mapclip", context)]
    labels_at = []
    for n in near:
        ls = lines_of(n["geometry"])
        if not v.hits(ls):
            continue
        col = C["building"]
        dash = ""
        for l in ls:
            body.append(f'<path d="{v.path(l)}" fill="none" stroke="{C["surface"]}" stroke-width="12" stroke-linecap="round"/>')
            body.append(f'<path d="{v.path(l)}" fill="none" stroke="{col}" stroke-width="8" stroke-linecap="round"{dash}/>')
        labels_at.append((n, ls, col))
    for m in main:
        for l in lines_of(m["geometry"]):
            body.append(f'<path d="{v.path(l)}" fill="none" stroke="{C["surface"]}" stroke-width="20" '
                        f'stroke-linecap="round" stroke-linejoin="round"/>')
            body.append(f'<path d="{v.path(l)}" fill="none" stroke="{C["accent"]}" stroke-width="13" '
                        f'stroke-linecap="round" stroke-linejoin="round"/>')
        labels_at.append((m, lines_of(m["geometry"]), C["accent"]))
    avoid = [v.P(p) for l in main_lines for p in l[:: max(1, len(l) // 20)]]
    body += _labels(v, export_dir, avoid, n=7)
    for item, ls, col in labels_at:  # package labels at each line's middle
        if not item.get("label"):
            continue
        pts = [p for l in ls for p in l]
        mid = pts[len(pts) // 2]
        if not v.inside(mid, 20):
            continue
        x, y = v.P(mid)
        is_main = col == C["accent"]
        txt = esc(item["label"])
        wbox = 11 * len(item["label"]) + 18
        body.append(f'<g><rect x="{x + 14:.1f}" y="{y - 17:.1f}" width="{wbox}" height="30" rx="5" '
                    f'fill="{col if is_main else C["surface"]}" stroke="{col}" stroke-width="2"/>'
                    f'<text x="{x + 23:.1f}" y="{y + 5:.1f}" font-size="18" font-weight="700" '
                    f'fill="{"#fff" if is_main else col}">{txt}</text></g>')
    body.append("</g>")
    # legend
    shown = any(v.hits(lines_of(n["geometry"])) for n in near)
    rows = 2 if shown else 1
    ly = h - 26 - 26 * rows
    body.append(f'<rect x="14" y="{ly - 26}" width="{30 + 9 * max(len(neighbour_word), 12)}" height="{26 * rows + 20}" '
                f'rx="6" fill="{C["surface"]}" opacity="0.92"/>')
    body.append(f'<path d="M28,{ly - 6}h34" stroke="{C["accent"]}" stroke-width="10" stroke-linecap="round"/>'
                f'<text x="74" y="{ly}" font-size="16" fill="{C["ink"]}" font-weight="700">This story</text>')
    if shown:
        body.append(f'<path d="M28,{ly + 20}h34" stroke="{C["building"]}" stroke-width="7" stroke-linecap="round"/>'
                    f'<text x="74" y="{ly + 26}" font-size="16" fill="{C["ink"]}">{esc(neighbour_word)}</text>')
    body.append(_scale_bar(v, mapw - 200, h - 30))
    body += _panel(mapw, W - mapw, h, tag, facts, "kaamchaluhai.in")
    return _svg(h, [f'<rect width="{W}" height="{h}" fill="{C["ground"]}"/>', *body], title)


def estimated_map(*, export_dir: str, segments: list[dict], tag: str, facts: list[tuple[str, str]], title: str,
                  context_lines: list[list] = (), stations: list[list] = (), h: int = 680,
                  legend: str | None = None) -> str:
    """segments: [{label, a: name, b: name, pa: [lon, lat] | None, pb: ...}]; straight dashed lines between the ends
    that were found, a dot for an end found alone; context_lines: the city's existing metro lines (their key row only
    when there are some); legend: the dashed line's key when its ends do not come from tenders."""
    mapw = 800
    pts = [s["pa"] for s in segments if s.get("pa")] + [s["pb"] for s in segments if s.get("pb")]
    v = View([pts], w=mapw, h=h - 60, min_span=0.12, pad=1.45)
    body = ['<defs><clipPath id="emclip"><rect width="%d" height="%d"/></clipPath></defs>' % (mapw, h - 60),
            '<g clip-path="url(#emclip)">', *_base(v, export_dir, "emclip", context=("nhai",))]
    for l in context_lines:
        body.append(f'<path d="{v.path(l)}" fill="none" stroke="#9f8bd0" stroke-width="6" stroke-linecap="round" '
                    f'stroke-linejoin="round"/>')
    for p in stations:
        x, y = v.P(p)
        body.append(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="3.2" fill="{C["surface"]}" stroke="#6b46c1" stroke-width="1.6"/>')
    avoid = []
    for s in segments:
        if s.get("pa") and s.get("pb"):
            (x1, y1), (x2, y2) = v.P(s["pa"]), v.P(s["pb"])
            body.append(f'<path d="M{x1:.1f},{y1:.1f}L{x2:.1f},{y2:.1f}" stroke="{C["surface"]}" stroke-width="11" stroke-linecap="round"/>'
                        f'<path d="M{x1:.1f},{y1:.1f}L{x2:.1f},{y2:.1f}" stroke="{C["estimate"]}" stroke-width="6" '
                        f'stroke-dasharray="13 8" stroke-linecap="round"/>')
            avoid += [((x1 + x2) / 2, (y1 + y2) / 2)]
    body += _labels(v, export_dir, avoid, n=3, min_pop=200000)
    placed = []
    for s in segments:
        for key, nm in (("pa", s["a"]), ("pb", s["b"])):
            p = s.get(key)
            if not p:
                continue
            x, y = v.P(p)
            if any(abs(x - a) < 4 and abs(y - b) < 4 for a, b, _n in placed):
                continue
            placed.append((x, y, nm))
            body.append(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="7" fill="{C["surface"]}" stroke="{C["estimate"]}" stroke-width="3.5"/>')
    boxes = [(x - 9, y - 9, x + 9, y + 9) for x, y, _n in placed]  # the end points themselves
    for s in segments:  # and the package numbers
        if s.get("pa") and s.get("pb"):
            (x1, y1), (x2, y2) = v.P(s["pa"]), v.P(s["pb"])
            boxes.append(((x1 + x2) / 2 - 16, (y1 + y2) / 2 - 16, (x1 + x2) / 2 + 16, (y1 + y2) / 2 + 16))
    for x, y, nm in placed:
        wpx = 9.6 * len(nm) + 6
        tries = [("start", x + 12, y - 10), ("start", x + 12, y + 24), ("end", x - 12, y - 10), ("end", x - 12, y + 24),
                 ("middle", x, y - 16), ("middle", x, y + 32)]
        best = None
        for anchor, tx, ty in tries:
            bx0 = tx if anchor == "start" else tx - wpx if anchor == "end" else tx - wpx / 2
            box = (bx0, ty - 15, bx0 + wpx, ty + 4)
            if box[0] < 4 or box[2] > v.w - 4:
                continue
            if not any(not (box[2] < b[0] or box[0] > b[2] or box[3] < b[1] or box[1] > b[3]) for b in boxes):
                best = (anchor, tx, ty, box)
                break
        if best is None:
            anchor = "start" if x < v.w - 190 else "end"
            best = (anchor, x + 12 if anchor == "start" else x - 12, y - 10, (0, 0, 0, 0))
        anchor, tx, ty, box = best
        boxes.append(box)
        body.append(f'<text x="{tx:.1f}" y="{ty:.1f}" text-anchor="{anchor}" font-size="17" font-weight="700" '
                    f'fill="{C["ink"]}" stroke="{C["land"]}" stroke-width="4" paint-order="stroke">{esc(nm)}</text>')
    for s in segments:  # package numbers at the middle of each drawn segment
        if s.get("pa") and s.get("pb") and s.get("label"):
            (x1, y1), (x2, y2) = v.P(s["pa"]), v.P(s["pb"])
            mx, my = (x1 + x2) / 2, (y1 + y2) / 2
            body.append(f'<circle cx="{mx:.1f}" cy="{my:.1f}" r="15" fill="{C["estimate"]}"/>'
                        f'<text x="{mx:.1f}" y="{my + 6:.1f}" text-anchor="middle" font-size="17" font-weight="700" '
                        f'fill="#fff">{esc(s["label"])}</text>')
    body.append("</g>")
    body.append(_scale_bar(v, 30, h - 92))
    body.append(f'<rect x="0" y="{h - 60}" width="{mapw}" height="60" fill="{C["surface"]}"/>'
                f'<path d="M22,{h - 38}h40" stroke="{C["estimate"]}" stroke-width="6" stroke-dasharray="13 8"/>'
                f'<text x="74" y="{h - 32}" font-size="17" font-weight="700" fill="{C["estimate"]}">'
                f'{esc(legend or "Approximate route from the tender’s stretch names, not the official alignment")}</text>'
                + (f'<path d="M22,{h - 14}h40" stroke="#9f8bd0" stroke-width="6"/>'
                   f'<text x="74" y="{h - 8}" font-size="16" fill="{C["ink"]}">Metro lines running or being built '
                   f'(OpenStreetMap)</text>' if context_lines else ""))
    body += _panel(mapw, W - mapw, h, tag, facts, "kaamchaluhai.in")
    return _svg(h, [f'<rect width="{W}" height="{h}" fill="{C["ground"]}"/>', *body], title)


def corridor_map(*, export_dir: str, features: list[dict], tag: str, facts: list[tuple[str, str]], title: str,
                 context_lines: list[list] = (), h: int = 720) -> str:
    """A drawn corridor (news_corridors.py): GMRC's route from its tender drawings solid, our estimate dashed (one
    dashed style for every estimate), the city's metro lines running or being built in grey, a number on each
    package and the main stations named (each package's two ends first, then the others where they fit)."""
    mapw = 800
    lines = [lines_of(f.get("geometry")) for f in features]
    v = View([l for ls in lines for l in ls], w=mapw, h=h - 84, min_span=0.12, pad=1.12)
    body = ['<defs><clipPath id="cmclip"><rect width="%d" height="%d"/></clipPath></defs>' % (mapw, h - 84),
            '<g clip-path="url(#cmclip)">', *_base(v, export_dir, "cmclip", context=())]
    for l in context_lines:
        body.append(f'<path d="{v.path(l)}" fill="none" stroke="#9a9d92" stroke-width="5" stroke-linecap="round" '
                    f'stroke-linejoin="round"/>')
    boxes, ends, others = [], [], []
    for f, ls in zip(features, lines):
        p = f.get("properties") or {}
        dash = "" if p.get("estimated") is False else ' stroke-dasharray="13 8"'
        for l in ls:
            body.append(f'<path d="{v.path(l)}" fill="none" stroke="{C["surface"]}" stroke-width="11" '
                        f'stroke-linecap="round" stroke-linejoin="round"/>'
                        f'<path d="{v.path(l)}" fill="none" stroke="{C["estimate"]}" stroke-width="6"{dash} '
                        f'stroke-linecap="round" stroke-linejoin="round"/>')
        st = [s for s in (json.loads(p["stations"]) if isinstance(p.get("stations"), str) else p.get("stations") or [])
              if s.get("placed") and s.get("lon") is not None]
        st.sort(key=lambda s: (s.get("chainage_m") is None, s.get("chainage_m") or 0, s.get("order") or 0))
        xy = [v.P((s["lon"], s["lat"])) for s in st]
        for i, (s, (x, y)) in enumerate(zip(st, xy)):
            body.append(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="4.6" fill="{C["surface"]}" stroke="{C["estimate"]}" '
                        f'stroke-width="2.6"/>')
            boxes.append((x - 6, y - 6, x + 6, y + 6))
            a, b = xy[max(i - 1, 0)], xy[min(i + 1, len(xy) - 1)]
            flat = abs(b[0] - a[0]) > abs(b[1] - a[1])  # the line runs across here: slanted labels fit between stations
            (ends if i in (0, len(st) - 1) else others).append((x, y, s["name"], flat))
    # the package numbers, on the line in its middle half, where it is farthest from any station
    dots = [(b[0] + 6, b[1] + 6) for b in boxes]
    for f, ls in zip(features, lines):
        n = (f.get("properties") or {}).get("package")
        pts = [v.P(p) for l in ls[:1] for p in l]
        if n is None or len(pts) < 2:
            continue
        seg = [math.dist(pts[i], pts[i + 1]) for i in range(len(pts) - 1)]
        total, run, cands = sum(seg), 0.0, []
        for i, d in enumerate(seg):
            for j in range(max(1, int(d // 4))):
                at = run + d * j / max(1, int(d // 4))
                if total * 0.25 <= at <= total * 0.75:
                    t = j / max(1, int(d // 4))
                    q = (pts[i][0] + (pts[i + 1][0] - pts[i][0]) * t, pts[i][1] + (pts[i + 1][1] - pts[i][1]) * t)
                    cands.append((min((math.dist(q, o) for o in dots), default=99), q))
            run += d
        x, y = max(cands)[1] if cands else pts[len(pts) // 2]
        body.append(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="15" fill="{C["ink"]}" stroke="{C["surface"]}" '
                    f'stroke-width="2.5"/><text x="{x:.1f}" y="{y + 6:.1f}" text-anchor="middle" font-size="17" '
                    f'font-weight="700" fill="#fff">{esc(n)}</text>')
        boxes.append((x - 17, y - 17, x + 17, y + 17))

    def free(bs) -> bool:
        return all(4 <= b[0] and b[2] <= v.w - 4 and 4 <= b[1] and b[3] <= v.h - 4 for b in bs) and not any(
            not (b[2] < o[0] or b[0] > o[2] or b[3] < o[1] or b[1] > o[3]) for b in bs for o in boxes)

    seen = set()
    for x, y, nm, flat in [o for o in others if o[3]] + ends + [o for o in others if not o[3]]:
        if nm in seen:
            continue
        wpx = 8.4 * len(nm) + 6
        tries = []
        if flat and (x, y, nm, flat) in others:  # slanted up from the station, along a line that runs across
            for deg, anchor in ((-55, "start"), (-70, "start"), (55, "end")):
                r = math.radians(deg)
                ux, uy = math.cos(r), math.sin(r)
                ox, oy = x + 7 * ux + 4 * uy, y + 7 * uy - 4 * ux
                sgn = 1 if anchor == "start" else -1
                cells = [(ox + sgn * d * ux + 5 * uy - 4, oy + sgn * d * uy - 5 * ux - 4,
                          ox + sgn * d * ux + 5 * uy + 4, oy + sgn * d * uy - 5 * ux + 4)
                         for d in range(4, int(wpx), 6)]
                tries.append((cells, f'<text x="{ox:.1f}" y="{oy:.1f}" text-anchor="{anchor}" '
                                     f'transform="rotate({deg} {ox:.1f} {oy:.1f})"'))
        for anchor, tx, ty in (("start", x + 10, y + 6), ("end", x - 10, y + 6), ("middle", x, y - 12),
                               ("middle", x, y + 24)):
            bx0 = tx if anchor == "start" else tx - wpx if anchor == "end" else tx - wpx / 2
            tries.append(([(bx0, ty - 14, bx0 + wpx, ty + 4)], f'<text x="{tx:.1f}" y="{ty:.1f}" text-anchor="{anchor}"'))
        for cells, head in tries:
            if free(cells):
                boxes.extend(cells)
                seen.add(nm)
                body.append(f'{head} font-size="15" font-weight="600" fill="{C["ink"]}" stroke="{C["land"]}" '
                            f'stroke-width="4" paint-order="stroke">{esc(nm)}</text>')
                break
    body.append("</g>")
    body.append(_scale_bar(v, 30, h - 112))
    y0 = h - 84
    body.append(f'<rect x="0" y="{y0}" width="{mapw}" height="84" fill="{C["surface"]}"/>'
                f'<path d="M22,{y0 + 22}h40" stroke="{C["estimate"]}" stroke-width="6"/>'
                f'<text x="74" y="{y0 + 28}" font-size="16" font-weight="700" fill="{C["ink"]}">'
                f'Route from GMRC\'s tender drawings</text>'
                f'<path d="M22,{y0 + 48}h40" stroke="{C["estimate"]}" stroke-width="6" stroke-dasharray="13 8"/>'
                f'<text x="74" y="{y0 + 54}" font-size="16" font-weight="700" fill="{C["ink"]}">'
                f'Our estimate from the stations GMRC names, not the official alignment</text>'
                f'<path d="M22,{y0 + 72}h40" stroke="#9a9d92" stroke-width="5"/>'
                f'<text x="74" y="{y0 + 78}" font-size="15" fill="{C["ink"]}">Metro lines running or being built'
                f' · Map data © OpenStreetMap contributors</text>')
    body += _panel(mapw, W - mapw, h, tag, facts, "kaamchaluhai.in")
    return _svg(h, [f'<rect width="{W}" height="{h}" fill="{C["ground"]}"/>', *body], title)


def timeline(events: list[dict], *, title: str, highlight_last: bool = True) -> str:
    """events: [{date, event}] oldest first (as the article gives them)."""
    from .news_detect import date_text
    rows = []
    for e in events:
        lines = _wrap(e.get("event") or "", 70)
        d = str(e.get("date") or "")
        rows.append((date_text(d) or d if re.fullmatch(r"\d{4}-\d{2}(?:-\d{2})?", d) else d, lines))
    h = 70 + sum(30 * max(1, len(ls)) + 26 for _d, ls in rows) + 10
    body = [f'<rect width="{W}" height="{h}" fill="{C["surface"]}"/>',
            f'<text x="40" y="44" font-size="20" font-weight="700" letter-spacing="1.2" fill="{C["muted"]}">'
            f'{esc(title.upper())}</text>']
    y = 92
    x_line = 290
    first_y = y
    for i, (d, ls) in enumerate(rows):
        last = highlight_last and i == len(rows) - 1
        col = C["accent"] if last else C["building"]
        body.append(f'<text x="{x_line - 26}" y="{y + 6}" text-anchor="end" font-size="20" font-weight="700" '
                    f'fill="{C["ink"]}">{esc(d)}</text>')
        body.append(f'<circle cx="{x_line}" cy="{y}" r="{10 if last else 8}" fill="{col}" stroke="{C["surface"]}" stroke-width="3"/>')
        for j, ln in enumerate(ls):
            body.append(f'<text x="{x_line + 26}" y="{y + 7 + 30 * j}" font-size="21" fill="{C["ink"]}"'
                        f'{" font-weight=\"700\"" if last else ""}>{esc(ln)}</text>')
        y += 30 * max(1, len(ls)) + 26
    body.insert(2, f'<path d="M{x_line},{first_y}V{y - 56}" stroke="{C["state"]}" stroke-width="3"/>')
    return _svg(h, body, title)


def chart(bars: list[dict], *, title: str, unit: str, note: str = "", total: str | None = None) -> str:
    """bars: [{label, sub, value, text}] in the order to show (horizontal bars)."""
    n = len(bars)
    h = 110 + 64 * n + (40 if note else 10)
    vmax = max((b["value"] for b in bars), default=1) or 1
    x0, bw = 560, 470
    body = [f'<rect width="{W}" height="{h}" fill="{C["surface"]}"/>',
            f'<text x="40" y="44" font-size="20" font-weight="700" letter-spacing="1.2" fill="{C["muted"]}">'
            f'{esc(title.upper())}</text>',
            f'<text x="40" y="74" font-size="18" fill="{C["muted"]}">{esc(unit)}</text>']
    if total:
        body.append(f'<text x="{W - 40}" y="74" text-anchor="end" font-size="20" font-weight="700" fill="{C["ink"]}">'
                    f'{esc(total)}</text>')
    y = 110
    for b in bars:
        wpx = max(4, bw * b["value"] / vmax)
        body.append(f'<text x="40" y="{y + 20}" font-size="19" font-weight="700" fill="{C["ink"]}">'
                    f'{esc(b["label"] if len(b["label"]) <= 46 else b["label"][:45] + "…")}</text>')
        if b.get("sub"):
            body.append(f'<text x="40" y="{y + 44}" font-size="16" fill="{C["muted"]}">{esc(b["sub"])}</text>')
        body.append(f'<rect x="{x0}" y="{y + 4}" width="{wpx:.1f}" height="34" rx="3" fill="{b.get("color") or C["building"]}"/>')
        body.append(f'<text x="{x0 + wpx + 10:.1f}" y="{y + 28}" font-size="19" font-weight="700" fill="{C["ink"]}">'
                    f'{esc(b["text"])}</text>')
        y += 64
    if note:
        body.append(f'<text x="40" y="{h - 18}" font-size="16" fill="{C["muted"]}">{esc(note)}</text>')
    return _svg(h, body, title)


def svg_to_png(svg: str, out: Path, width: int = 1200) -> bool:
    """PNG for Open Graph (rsvg-convert when the machine has it); False when it cannot."""
    import shutil
    import subprocess
    exe = shutil.which("rsvg-convert")
    if not exe:
        return False
    p = subprocess.run([exe, "-w", str(width), "-o", str(out)], input=svg.encode("utf-8"), capture_output=True)
    return p.returncode == 0
