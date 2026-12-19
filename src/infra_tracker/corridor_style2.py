"""Style v2 of a mapped line's pictures (owner, 9 December 2026: "Metro guy has better diagrams"): a street map
drawn from the line's committed street context (data/corridors/context/<metro line>.json, corridor_mapped.context):

  - land, parks and forests in green, water in blue, rivers; trunk roads orange, primary roads yellow, the rest
    white; locality names in capitals with their local-language names below; landmarks (hospitals, places of
    worship, colleges, sights, malls, bus and railway stations, the airport) with our own small icons;
  - the running metro lines in their colours, with their stations;
  - the line: solid wherever an agency drawing or OpenStreetMap's mapped works or track give it, dashed only where
    we estimated it; every station one roundel in the line's colour with a white "M" (ours), an estimated position
    the same roundel paler with a small "≈"; names large, bold and haloed;
  - little chrome: a small title chip (package and stretch) and a one-line credit; the caption carries the rest.

Labels are placed greedily, most important first, and never overlap (corridor_pictures.Labels' rule). Our own
design throughout; nothing is traced from anyone's map.
"""
from __future__ import annotations

import math
from pathlib import Path

from .corridor_pictures import FONT, View, _bbox, _grow, esc, line_colour, svg_to_png

C = dict(land="#f3efe6", green="#cfe5bf", green_edge="#b3d39f", water="#a9d4ea", water_edge="#8cc0dc",
         trunk="#f5b673", trunk_case="#d49450", primary="#fbe0a0", primary_case="#d9bb6e", road="#ffffff",
         road_case="#d2cbbd", minor="#ffffff", minor_case="#e3ddd0", ink="#17241a", muted="#5d5a52",
         halo="#ffffff", place="#6b665c", chip="#ffffff", chip_rule="#d8d2c4")
ROAD_W = {0: (9.0, 6.6), 1: (7.6, 5.4), 2: (6.0, 4.2), 3: (4.6, 3.0), 4: (2.6, 1.6)}
CAT = {  # colour, priority (lower first), what the icon is
    "hospital": ("#d8473c", 0), "sight": ("#8a5a2e", 1), "rail": ("#3b4a63", 1), "airport": ("#3b4a63", 1),
    "education": ("#2f6fb0", 2), "worship": ("#7c55b0", 3), "mall": ("#c1447e", 3), "bus": ("#2f7f8f", 4)}
LANDMARKS_SHOWN = 11
PLACES_SHOWN = 12


class Lab:
    """Collision-aware labels: a box is placed only where it overlaps nothing placed before it."""

    def __init__(self, w: int, h: int):
        self.w, self.h, self.boxes, self.soft = w, h, [], []

    def block(self, x, y, r):
        self.boxes.append((x - r, y - r, x + r, y + r))

    @staticmethod
    def _hit(b, boxes) -> bool:
        return any(not (b[2] < o[0] or b[0] > o[2] or b[3] < o[1] or b[1] > o[3]) for o in boxes)

    def free(self, b, soft: bool = True) -> bool:
        if b[0] < 6 or b[1] < 6 or b[2] > self.w - 6 or b[3] > self.h - 6:
            return False
        return not self._hit(b, self.boxes) and not (soft and self._hit(b, self.soft))

    def spot(self, x, y, w, h, gap, spots=None, allow_soft: bool = False):
        cands = spots or [(x + gap, y - h / 2, "start"), (x - gap - w, y - h / 2, "end"),
                          (x - w / 2, y - gap - h, "middle"), (x - w / 2, y + gap, "middle"),
                          (x + gap, y - gap - h + 4, "start"), (x + gap, y + gap - 4, "start"),
                          (x - gap - w, y - gap - h + 4, "end"), (x - gap - w, y + gap - 4, "end")]
        for soft in ((True, False) if allow_soft else (True,)):
            for bx, by, anchor in cands:
                if self.free((bx, by, bx + w, by + h), soft):
                    self.boxes.append((bx, by, bx + w, by + h))
                    return bx, by, anchor
        return None


def _tw(text: str, size: float, bold: bool = False, local: bool = False) -> float:
    """a text's width estimate (Barlow; Indian scripts run wider)"""
    return (0.74 if local else (0.6 if bold else 0.55)) * size * len(text)


def _text(x, y, text, size, weight, fill, anchor="start", halo=C["halo"], hw=4.0, extra="") -> str:
    return (f'<text x="{x:.1f}" y="{y:.1f}" text-anchor="{anchor}" font-size="{size}" font-weight="{weight}" '
            f'fill="{fill}" stroke="{halo}" stroke-width="{hw}" stroke-linejoin="round" paint-order="stroke"{extra}>'
            f'{esc(text)}</text>')


def _label2(lab: Lab, x, y, name, local, size, weight, fill, gap, force=False, caps=False, spacing=0.0,
            allow_soft=False, wfac: float = 1.0):
    """A name with its local-language form below it, in the first free spot around (x, y). `wfac` widens the
    estimate of the name's width (capitals run wider than _tw's average letter)."""
    name_t = name.upper() if caps else name
    w1 = _tw(name_t, size, weight >= 700) * wfac + spacing * len(name_t)
    s2 = size * 0.82
    w2 = _tw(local, s2, local=True) if local else 0
    w, h = max(w1, w2) + 6, size + 4 + (s2 + 3 if local else 0)
    got = lab.spot(x, y, w, h, gap, allow_soft=allow_soft or force)
    if not got:
        if not force:
            return ""
        got = (x + gap, y - h / 2, "start")
        lab.boxes.append((got[0], got[1], got[0] + w, got[1] + h))  # a forced name still keeps later labels off it
    bx, by, anchor = got
    tx = bx + 3 if anchor == "start" else bx + w - 3 if anchor == "end" else bx + w / 2
    ls = f' letter-spacing="{spacing}"' if spacing else ""
    out = _text(tx, by + size, name_t, size, weight, fill, anchor, extra=ls)
    if local:
        out += _text(tx, by + size + s2 + 3, local, s2, 500, fill, anchor, hw=3.5)
    return out


# ------------------------------------------------------------------------------------------------ the base map
def _areas(v: View, ctx: dict) -> list[str]:
    green, water = [], []
    for kind, rings in ctx.get("areas") or []:
        if not any(v.hits(r) for r in rings):
            continue
        d = "".join(v.path(r) + "Z" for r in rings)
        (green if kind == "green" else water).append(d)
    out = []
    if green:
        out.append(f'<path d="{"".join(green)}" fill="{C["green"]}" stroke="{C["green_edge"]}" stroke-width="0.8" '
                   f'fill-rule="evenodd"/>')
    if water:
        out.append(f'<path d="{"".join(water)}" fill="{C["water"]}" stroke="{C["water_edge"]}" stroke-width="0.8" '
                   f'fill-rule="evenodd"/>')
    rivers = [v.path(c) for _n, c in ctx.get("waterways") or [] if v.hits(c)]
    if rivers:
        out.append(f'<path d="{"".join(rivers)}" fill="none" stroke="{C["water"]}" stroke-width="3.2" '
                   f'stroke-linecap="round" stroke-linejoin="round"/>')
    return out


def _roads(v: View, ctx: dict) -> list[str]:
    by: dict[int, list[str]] = {}
    for cls, _name, coords, *_ in ctx.get("roads") or []:
        if v.hits(coords):
            by.setdefault(cls, []).append(v.path(coords))
    for _cls, _name, coords in ctx.get("roads_minor") or []:
        if v.hits(coords):
            by.setdefault(4, []).append(v.path(coords))
    fill = {0: C["trunk"], 1: C["primary"], 2: C["road"], 3: C["road"], 4: C["minor"]}
    case = {0: C["trunk_case"], 1: C["primary_case"], 2: C["road_case"], 3: C["road_case"], 4: C["minor_case"]}
    out = []
    for c in (4, 3, 2, 1, 0):
        if by.get(c):
            out.append(f'<path d="{"".join(by[c])}" fill="none" stroke="{case[c]}" stroke-width="{ROAD_W[c][0]}" '
                       f'stroke-linecap="round" stroke-linejoin="round"/>')
    for c in (4, 3, 2, 1, 0):
        if by.get(c):
            out.append(f'<path d="{"".join(by[c])}" fill="none" stroke="{fill[c]}" stroke-width="{ROAD_W[c][1]}" '
                       f'stroke-linecap="round" stroke-linejoin="round"/>')
    return out


def _road_names(v: View, ctx: dict, lab: Lab, limit: int = 5) -> list[str]:
    best: dict[str, tuple] = {}
    for cls, name, coords, *_ in ctx.get("roads") or []:
        if cls > 2 or not name:
            continue
        pts = [v.P(p) for p in coords if v.hits([p])]
        if len(pts) < 2:
            continue
        L = sum(math.dist(a, b) for a, b in zip(pts, pts[1:]))
        if L > best.get(name, (0,))[0]:
            best[name] = (L, pts)
    out = []
    for name, (L, pts) in sorted(best.items(), key=lambda kv: -kv[1][0])[:limit * 2]:
        if L < 200 or len(out) >= limit:
            continue
        mid = len(pts) // 2
        a, b = pts[max(0, mid - 1)], pts[min(len(pts) - 1, mid + 1)]
        ang = math.degrees(math.atan2(b[1] - a[1], b[0] - a[0]))
        ang = ang - 180 if ang > 90 else ang + 180 if ang < -90 else ang
        x, y = (a[0] + b[0]) / 2, (a[1] + b[1]) / 2
        w = _tw(name, 11.5)
        box = (x - w / 2 - 3, y - 9, x + w / 2 + 3, y + 9) if abs(ang) < 35 else (x - 10, y - w / 2, x + 10, y + w / 2)
        if not lab.free(box):
            continue
        lab.boxes.append(box)
        out.append(f'<text transform="translate({x:.1f},{y:.1f}) rotate({ang:.1f})" text-anchor="middle" dy="4" '
                   f'font-size="11.5" font-style="italic" fill="{C["muted"]}" stroke="{C["halo"]}" stroke-width="3" '
                   f'paint-order="stroke">{esc(name)}</text>')
    return out


def _icon(cat: str, x: float, y: float) -> str:
    """our own landmark icons: a coloured disc with a white glyph"""
    col = CAT[cat][0]
    g = {
        "hospital": f'<path d="M{x - 1.6},{y - 5}h3.2v3.4h3.4v3.2h-3.4v3.4h-3.2v-3.4h-3.4v-3.2h3.4z" fill="#fff"/>',
        "worship": f'<path d="M{x},{y - 5.5}l3.6,4.4v4.6h-7.2v-4.6z" fill="#fff"/>',
        "education": f'<path d="M{x - 5},{y - 1.5}l5,-3l5,3l-5,3z M{x - 3},{y + 0.6}v2.6c1.6,1.4 4.4,1.4 6,0v-2.6l-3,1.8z" fill="#fff"/>',
        "sight": "".join(f'{"M" if k == 0 else "L"}{x + 5.4 * math.sin(math.radians(36 * k)) * (1 if k % 2 == 0 else 0.42):.1f},'
                         f'{y - 5.4 * math.cos(math.radians(36 * k)) * (1 if k % 2 == 0 else 0.42):.1f}' for k in range(10)),
        "mall": f'<path d="M{x - 4},{y - 2}h8l-0.8,6.5h-6.4z" fill="#fff"/><path d="M{x - 2},{y - 2}v-1.5a2,2 0 0 1 4,0v1.5" '
                f'fill="none" stroke="#fff" stroke-width="1.3"/>',
        "bus": f'<rect x="{x - 4.2}" y="{y - 4.8}" width="8.4" height="8" rx="1.6" fill="#fff"/>'
               f'<rect x="{x - 3}" y="{y - 3.6}" width="6" height="2.6" fill="{col}"/>',
        "rail": f'<rect x="{x - 3.6}" y="{y - 5}" width="7.2" height="7.4" rx="1.8" fill="#fff"/>'
                f'<path d="M{x - 3},{y + 5}l1.4,-2.6M{x + 3},{y + 5}l-1.4,-2.6" stroke="#fff" stroke-width="1.2"/>'
                f'<rect x="{x - 2.4}" y="{y - 3.8}" width="4.8" height="2.4" fill="{col}"/>',
        "airport": f'<path d="M{x},{y - 5.5}l1,4l4.5,2v1.4l-4.5,-1l-0.4,3l1.6,1.2v1l-2.2,-0.6l-2.2,0.6v-1l1.6,-1.2l-0.4,-3l-4.5,1v-1.4l4.5,-2z" fill="#fff"/>',
    }[cat]
    if cat == "sight":
        g = f'<path d="{g}Z" fill="#fff"/>'
    return f'<circle cx="{x:.1f}" cy="{y:.1f}" r="8.5" fill="{col}" stroke="#fff" stroke-width="1.8"/>' + g


def _roundel(x, y, col, r=11.0, est=False, interchange=False) -> str:
    out = ""
    if interchange:
        out += f'<circle cx="{x:.1f}" cy="{y:.1f}" r="{r + 4.5}" fill="#fff" stroke="{C["ink"]}" stroke-width="2.4"/>'
    fill_op = 0.6 if est else 1.0
    if est:     # paler, on white: nothing under it shows through
        out += f'<circle cx="{x:.1f}" cy="{y:.1f}" r="{r}" fill="#fff"/>'
    out += (f'<circle cx="{x:.1f}" cy="{y:.1f}" r="{r}" fill="{col}" fill-opacity="{fill_op}" stroke="#fff" '
            f'stroke-width="2.6"/>'
            f'<text x="{x:.1f}" y="{y + r * 0.42:.1f}" text-anchor="middle" font-size="{r * 1.18:.1f}" '
            f'font-weight="800" fill="#fff">M</text>')
    if est:
        out += (f'<circle cx="{x + r * 0.86:.1f}" cy="{y - r * 0.86:.1f}" r="6" fill="#fff" stroke="{col}" '
                f'stroke-width="1.4"/><text x="{x + r * 0.86:.1f}" y="{y - r * 0.86 + 3.4:.1f}" text-anchor="middle" '
                f'font-size="9.5" font-weight="800" fill="{col}">≈</text>')
    return out


def _ramp_icon(x, y) -> str:
    return (f'<rect x="{x - 8}" y="{y - 8}" width="16" height="16" rx="3.5" fill="{C["ink"]}" stroke="#fff" '
            f'stroke-width="1.8"/><path d="M{x - 5},{y + 4.5}L{x + 5},{y - 4.5}V{y + 4.5}Z" fill="#fff"/>')


# ------------------------------------------------------------------------------------------------ the picture
STORY = "#c2410c"   # a news story's own lines (the news maps' "This story" orange, news_pictures.C["accent"])
MUTED = "#9aa09a"   # the running lines behind a news story: grey, so only the story stands out


def package_picture(fc: dict, ctx: dict, line_id: str, package: str | None = None, w: int | None = None,
                    h: int | None = None, credit_names: str | None = None, colour: str | None = None,
                    muted_context: bool = False) -> str:
    """One style-v2 picture of a drawn line (or one package of it). For a news story (`muted_context`), the story's
    lines take `colour` and the running lines behind them are grey with a legend, so only the story stands out
    (owner, 10-Dec-2026: "when the news is talking about phase 3, why are other phases also highlighted")."""
    feats = [f for f in fc["features"] if f["properties"].get("line") == line_id]
    segs = [f for f in feats if f["properties"]["feature"] == "segment"]
    stations = [f for f in feats if f["properties"]["feature"] == "station"]
    marks = [f for f in feats if f["properties"]["feature"] == "mark"]
    pk = next((f for f in feats if f["properties"]["feature"] == "package" and f["properties"]["code"] == package),
              None) if package else None
    summary = next(s for s in fc["lines"] if s["id"] == line_id)
    col = colour or line_colour(summary.get("name"))
    focus = pk["geometry"]["coordinates"] if pk else [c for f in segs for c in f["geometry"]["coordinates"]]
    box = _grow(_bbox([focus]), 0.45 if pk else 0.9)
    # enough context to orient: the nearest running metro station (or the strongest landmark) within 2.5 km
    anchors = [(s[1], s[2]) for s in (ctx.get("metro") or {}).get("stations") or []]
    if not any(box[0] <= x <= box[2] and box[1] <= y <= box[3] for x, y in anchors):
        cx, cy = (box[0] + box[2]) / 2, (box[1] + box[3]) / 2
        k = math.cos(math.radians(cy))
        near = sorted(anchors, key=lambda p: math.hypot((p[0] - cx) * k, p[1] - cy))
        if near and math.hypot((near[0][0] - cx) * k, near[0][1] - cy) * 111 < 2.5:
            box = _grow(_bbox([focus, [near[0]]]), 0.3)
    if not (w and h):     # the picture's shape follows the stretch: a north-south package gets a tall picture
        k = math.cos(math.radians((box[1] + box[3]) / 2))
        tall = (box[3] - box[1]) / max(1e-9, (box[2] - box[0]) * k)
        w, h = (900, 1120) if tall > 1.25 else (1000, 940) if tall > 0.8 else (1200, 760)
    v = View(box, w, h, pad=0.05)
    lab = Lab(w, h)
    body = [f'<rect width="{w}" height="{h}" fill="{C["land"]}"/>']
    body += _areas(v, ctx)
    body += _roads(v, ctx)
    # running metro lines, in their colours, with their stations
    metro = ctx.get("metro") or {}
    for mcol, _name, coords in metro.get("lines") or []:
        if v.hits(coords) and muted_context:
            d = v.path(coords)
            body.append(f'<path d="{d}" fill="none" stroke="#fff" stroke-width="7" stroke-linecap="round" '
                        f'stroke-linejoin="round" opacity="0.8"/><path d="{d}" fill="none" stroke="{MUTED}" '
                        f'stroke-width="3.6" stroke-linecap="round" stroke-linejoin="round"/>')
        elif v.hits(coords):
            d = v.path(coords)
            body.append(f'<path d="{d}" fill="none" stroke="#fff" stroke-width="9" stroke-linecap="round" '
                        f'stroke-linejoin="round"/><path d="{d}" fill="none" stroke="#2b2f33" stroke-width="6.6" '
                        f'stroke-linecap="round" stroke-linejoin="round" opacity="0.7"/><path d="{d}" fill="none" '
                        f'stroke="{mcol}" stroke-width="4.6" stroke-linecap="round" stroke-linejoin="round"/>')
    # the line: solid where drawn or mapped, dashed where we estimated it; outside the package paler
    lo_op = 0.38 if pk else 1.0
    # every casing first, then every stroke: no white seams where two pieces meet
    for f in segs:
        body.append(f'<path d="{v.path(f["geometry"]["coordinates"])}" fill="none" stroke="#fff" stroke-width="12" '
                    f'stroke-linejoin="round" stroke-linecap="round" opacity="{lo_op}"/>')
    for f in segs:
        pr, d = f["properties"], v.path(f["geometry"]["coordinates"])
        dash = ' stroke-dasharray="12 8" stroke-linecap="butt"' if pr["kind"] == "estimate" else ' stroke-linecap="round"'
        body.append(f'<path d="{d}" fill="none" stroke="{col}" stroke-width="8" stroke-linejoin="round" '
                    f'opacity="{lo_op}"{dash}/>')
    if pk:
        d = v.path(pk["geometry"]["coordinates"])
        body.append(f'<path d="{d}" fill="none" stroke="{col}" stroke-width="22" stroke-linecap="round" '
                    f'stroke-linejoin="round" opacity="0.18"/>')
        own = [(f["properties"]["kind"], _clip(f["geometry"]["coordinates"], pk["geometry"]["coordinates"]))
               for f in segs]
        own = [(k, part) for k, part in own if part]
        for _k, part in own:   # the package's own stretch at full strength, each piece by its kind
            body.append(f'<path d="{v.path(part)}" fill="none" stroke="#fff" stroke-width="13" stroke-linejoin="round" '
                        f'stroke-linecap="round"/>')
        for k, part in own:
            dash = ' stroke-dasharray="12 8" stroke-linecap="butt"' if k == "estimate" else ' stroke-linecap="round"'
            body.append(f'<path d="{v.path(part)}" fill="none" stroke="{col}" stroke-width="9" '
                        f'stroke-linejoin="round"{dash}/>')
    # what labels keep off when they can: our line (sampled every ~10 px)
    for f in segs:
        pts = [v.P(c) for c in f["geometry"]["coordinates"]]
        for a, b in zip(pts, pts[1:]):
            n = max(1, int(math.dist(a, b) / 10))
            for i in range(n + 1):
                x, y = a[0] + (b[0] - a[0]) * i / n, a[1] + (b[1] - a[1]) * i / n
                if -10 <= x <= w + 10 and -10 <= y <= h + 10:
                    lab.soft.append((x - 6, y - 6, x + 6, y + 6))
    # what labels must not cover: our stations, the running stations, the ramp
    in_pkg = set(pk["properties"]["stations"]) | {pk["properties"]["from_name"], pk["properties"]["to_name"]} if pk else None
    shown = [f for f in stations if 0 <= v.P(f["geometry"]["coordinates"])[0] <= w
             and 0 <= v.P(f["geometry"]["coordinates"])[1] <= h]
    for f in shown:
        x, y = v.P(f["geometry"]["coordinates"])
        lab.block(x, y, 15)
    mst = []
    own = {f["properties"]["name"].lower() for f in stations}
    for nm, x0, y0 in metro.get("stations") or []:
        x, y = v.P((x0, y0))
        if 0 <= x <= w and 0 <= y <= h and not any(math.dist((x, y), v.P(f["geometry"]["coordinates"])) < 18 for f in shown):
            lab.block(x, y, 7)
            mst.append((nm, x, y))
    ramp = []
    for f in marks:
        pr = f["properties"]
        x, y = v.P(f["geometry"]["coordinates"])
        if pr["kind"] == "ramp" and 0 <= x <= w and 0 <= y <= h:
            lab.block(x, y, 11)
            ramp.append((pr["name"], x, y))
    lab.boxes.append((0, 0, 470, 58))                 # the title chip
    lab.boxes.append((0, h - 30, w, h))               # the credit strip
    lab.boxes.append((0, h - 58, 170, h))             # the scale
    if muted_context:
        lab.boxes.append((0, h - 120, 200, h - 50))   # the legend
    # labels, most important first: our stations, the ramp, the running stations, landmarks, places, roads
    names, dots = [], []
    for f in sorted(shown, key=lambda f: 0 if (in_pkg is None or f["properties"]["name"] in in_pkg) else 1):
        pr = f["properties"]
        x, y = v.P(f["geometry"]["coordinates"])
        strong = in_pkg is None or pr["name"] in in_pkg
        names.append(_label2(lab, x, y, pr["name"], "", 19 if strong else 15, 800 if strong else 650,
                             C["ink"] if strong else "#4b5148", 17, force=strong))
        dots.append(_roundel(x, y, col, 11.5 if strong else 9, est=pr.get("confidence") == "estimate",
                             interchange=bool(pr.get("interchange"))))
    for nm, x, y in ramp:
        dots.append(_ramp_icon(x, y))
        names.append(_label2(lab, x, y, nm, "", 13.5, 700, C["ink"], 13))
    mdots = []
    for nm, x, y in mst:
        if nm.lower() in own:
            continue
        ring = MUTED if muted_context else "#3b3f45"
        mdots.append(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="{4.6 if muted_context else 5.4}" fill="#fff" '
                     f'stroke="{ring}" stroke-width="2.2"/>')
        names.append(_label2(lab, x, y, nm, "", 12.5 if muted_context else 13, 600 if muted_context else 650,
                             "#6b706a" if muted_context else "#3b3f45", 9))
    icons = []
    local = (ctx.get("local_names") or {})
    marks_left = LANDMARKS_SHOWN
    line_px = [v.P(c) for f in segs for c in f["geometry"]["coordinates"][:: 3]]

    def off_line(x0, y0) -> float:
        q = v.P((x0, y0))
        return min(math.dist(q, a) for a in line_px) * v.km_per_px() if line_px else 0.0
    # near the line first (within 1.2 km), then by kind (hospitals, sights and stations before colleges and temples)
    cand = sorted(ctx.get("landmarks") or [], key=lambda r: (off_line(r[3], r[4]) > 1.2, CAT[r[0]][1], -r[5]))
    # a mix of kinds: at most three of one kind before the others have had their turn
    turn: dict[str, int] = {}
    ranked = []
    for r in cand:
        turn[r[0]] = turn.get(r[0], 0) + 1
        ranked.append(((turn[r[0]] - 1) // 3, len(ranked), r))
    cand = [r for _k, _i, r in sorted(ranked, key=lambda t: (t[0], t[1]))]
    for cat, nm, loc_nm, x0, y0, _wt in cand:
        if marks_left <= 0:
            break
        x, y = v.P((x0, y0))
        if not (20 <= x <= w - 20 and 20 <= y <= h - 40) or not lab.free((x - 9, y - 9, x + 9, y + 9)):
            continue
        lab.block(x, y, 9.5)
        t = _label2(lab, x, y, nm, loc_nm if loc_nm != nm else "", 12.5, 650, CAT[cat][0], 12)
        if not t:
            lab.boxes.pop()      # no room for its name: no icon either
            continue
        icons.append(_icon(cat, x, y))
        names.append(t)
        marks_left -= 1
    places_left = PLACES_SHOWN
    seen = {f["properties"]["name"].lower() for f in stations}
    for nm, rank, x0, y0, *rest in sorted(ctx.get("places") or [], key=lambda p: p[1]):
        if places_left <= 0 or rank > 1 or nm.lower() in seen:
            continue
        x, y = v.P((x0, y0))
        if not (0 <= x <= w and 0 <= y <= h):
            continue
        loc_nm = (rest[0] if rest and rest[0] else None) or (local.get("places") or {}).get(nm) or ""
        size = 14 if rank == 0 else 12.5
        t = _label2(lab, x, y, nm, loc_nm, size, 700 if rank == 0 else 600, C["place"], 0, caps=True, spacing=1.1)
        if t:
            seen.add(nm.lower())
            names.append(t)
            places_left -= 1
    roads = _road_names(v, ctx, lab)
    # the title chip and the credit
    title = (f'{pk["properties"]["code"]} · {pk["properties"]["from_name"]} – {pk["properties"]["to_name"]}' if pk
             else summary.get("name") or "")
    tw = _tw(title, 16, True) + 42
    chip = (f'<rect x="14" y="14" width="{tw:.0f}" height="34" rx="17" fill="{C["chip"]}" stroke="{C["chip_rule"]}"/>'
            f'<circle cx="32" cy="31" r="7" fill="{col}"/>'
            f'<text x="46" y="36.5" font-size="16" font-weight="800" fill="{C["ink"]}">{esc(title)}</text>')
    credit = (f'<rect x="0" y="{h - 24}" width="{w}" height="24" fill="#ffffff" opacity="0.82"/>'
              f'<text x="{w - 12}" y="{h - 8}" text-anchor="end" font-size="11.5" fill="{C["muted"]}">'
              f'Map data © OpenStreetMap contributors · station names: {esc(credit_names or fc.get("names_credit") or "official documents")}'
              f' · Kaam Chalu Hai</text>' + _scale2(v, 14, h - 38))
    legend = ""
    if muted_context:   # what the two colours mean, above the scale
        ly = h - 112
        legend = (f'<rect x="14" y="{ly}" width="178" height="58" rx="8" fill="{C["chip"]}" stroke="{C["chip_rule"]}"/>'
                  f'<path d="M28,{ly + 19}h30" stroke="{col}" stroke-width="7" stroke-linecap="round"/>'
                  f'<text x="68" y="{ly + 24}" font-size="14" font-weight="700" fill="{C["ink"]}">This story</text>'
                  f'<path d="M28,{ly + 41}h30" stroke="{MUTED}" stroke-width="4" stroke-linecap="round"/>'
                  f'<text x="68" y="{ly + 46}" font-size="14" fill="{C["ink"]}">Running lines</text>')
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}" '
            f'font-family="{FONT}">' + "".join(body) + "".join(mdots) + "".join(icons) + "".join(dots)
            + "".join(roads) + "".join(n for n in names if n) + chip + legend + credit + "</svg>")


def _clip(coords: list, pkg: list) -> list:
    """the part of a drawn piece that lies on the package (points of the piece within 3 m of the package's line)"""
    from .corridor_mapped import project
    keep = [c for c in coords if project(pkg, c)[1] <= 3.0]
    return keep if len(keep) >= 2 else []


def _scale2(v: View, x: float, y: float) -> str:
    kmpp = v.km_per_px()
    nice = next((c for c in (0.25, 0.5, 1, 2, 5, 10, 20, 50, 100, 200) if c / kmpp >= 70), 200)
    px = nice / kmpp
    lab = f"{nice:g} km"
    return (f'<rect x="{x - 6}" y="{y - 14}" width="{px + 58:.1f}" height="22" rx="11" fill="#fff" opacity="0.85"/>'
            f'<path d="M{x},{y}h{px:.1f}" stroke="{C["ink"]}" stroke-width="2.4"/>'
            f'<path d="M{x},{y - 4}v4M{x + px:.1f},{y - 4}v4" stroke="{C["ink"]}" stroke-width="1.6"/>'
            f'<text x="{x + px + 6:.1f}" y="{y + 1}" font-size="11.5" fill="{C["ink"]}">{lab}</text>')


def to_png(svg: str, dest: Path) -> bool:
    """The picture as a PNG (corridor_pictures.svg_to_png), then down to a 256-colour palette (about a third of the
    bytes; a map's flat colours lose nothing visible)."""
    if not svg_to_png(svg, dest):
        return False
    try:
        from PIL import Image
        im = Image.open(dest).convert("RGB")
        im.quantize(colors=256, method=Image.Quantize.MEDIANCUT, dither=Image.Dither.NONE).save(dest, "PNG",
                                                                                                optimize=True)
    except Exception:   # noqa: BLE001 (no Pillow, or an odd file: the full-colour PNG stays)
        pass
    return True


def slug(code: str) -> str:
    """a package code as a file name: 2B-P2 -> 2b-p2, Package 1 -> package-1"""
    import re
    return re.sub(r"[^a-z0-9]+", "-", code.lower()).strip("-")


def render(fc: dict, ctx: dict, line_id: str, metro_line: str, out_dir: Path, codes: list[str | None]) -> list[Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    made = []
    for code in codes:
        svg = package_picture(fc, ctx, line_id, code)
        dest = out_dir / f"{metro_line}{'-' + slug(code) if code else ''}.png"
        dest.with_suffix(".svg").write_text(svg, encoding="utf-8")
        made.append(dest if to_png(svg, dest) else dest.with_suffix(".svg"))
    return made


def from_drawn(fc: dict) -> dict:
    """A corridor drawn package by package (corridor_draw.py: Ahmedabad Phase 3) in the shape of a line mapped station
    by station (corridor_mapped.py), for the pictures: per metro line its packages' lines (the agency's drawing or our
    estimate), their placed stations and the packages ("Package 1")."""
    feats, lines = [], {}
    for f in fc.get("features") or []:
        pr = f.get("properties") or {}
        ml = pr.get("metro_line")
        if not ml or f["geometry"]["type"] != "LineString":
            continue
        lines.setdefault(ml, {"id": ml, "metro_line": ml, "name": pr.get("corridor_name") or ml})
        kind = "official" if pr.get("basis") == "official" else "estimate"
        feats.append({"type": "Feature", "geometry": f["geometry"],
                      "properties": {"feature": "segment", "line": ml, "kind": kind, "metro_line": ml}})
        code = f"Package {pr.get('package')}"
        names = []
        for st in pr.get("stations") or []:
            if not st.get("placed") or st.get("role") not in (None, "station"):
                continue
            names.append(st["name"])
            conf = "official" if st.get("confidence") in ("official", "exact") else "estimate"
            feats.append({"type": "Feature", "geometry": {"type": "Point", "coordinates": [st["lon"], st["lat"]]},
                          "properties": {"feature": "station", "line": ml, "name": st["name"], "confidence": conf,
                                         "interchange": []}})
        # the package's own name ("Vishal Nagar West – Bapunagar North"); its drawn ends may be a neighbour's cut
        ends = (pr.get("name") or "").split(" – ")
        a, b = (ends + ["", ""])[:2] if len(ends) == 2 else ((pr.get("from") or {}).get("name") or "",
                                                             (pr.get("to") or {}).get("name") or "")
        feats.append({"type": "Feature", "geometry": f["geometry"],
                      "properties": {"feature": "package", "line": ml, "code": code, "stations": names,
                                     "from_name": a, "to_name": b}})
    # a station two packages share is drawn once
    seen, out = set(), []
    for f in feats:
        pr = f["properties"]
        if pr["feature"] == "station":
            k = (pr["line"], pr["name"])
            if k in seen:
                continue
            seen.add(k)
        out.append(f)
    return {"lines": list(lines.values()), "features": out, "names_credit": fc.get("names_credit") or "GMRC"}


# ------------------------------------------------------------------------------------------------ in the export
CACHE_DIR = Path(__file__).resolve().parents[2] / "data" / "corridors" / "check" / "pictures-cache"
PICTURES = "metro/pictures/{name}.png"


def drawings_by_line(directory: Path | None = None) -> dict[str, tuple[dict, str]]:
    """{metro line: (drawing in the mapped shape, its line id)} from the committed drawings (data/corridors/*.geojson):
    a line mapped station by station wins over an older drawing of it."""
    import json
    directory = Path(directory or CACHE_DIR.parents[1])
    out: dict[str, tuple[dict, str, bool]] = {}
    for p in sorted(directory.glob("*.geojson")):
        if p.name.endswith("-official.geojson"):
            continue
        fc = json.loads(p.read_text(encoding="utf-8"))
        mapped = fc.get("method") == "stations"
        if not mapped:
            fc = from_drawn(fc)
        for line in fc.get("lines") or []:
            ml = line.get("metro_line")
            if ml and (ml not in out or (mapped and not out[ml][2])):
                out[ml] = (fc, line["id"], mapped)
    return {k: (v[0], v[1]) for k, v in out.items()}


def export_pictures(line_ids: set[str], context_dir: Path, log=None) -> dict[str, dict[str, bytes]]:
    """One style-v2 picture per contract package of each given line that has a drawing and a street context:
    {metro line: {package code: PNG bytes}}. Only the committed drawings and street files are read; a picture whose
    SVG is unchanged comes from the cache (data/corridors/check/pictures-cache, git-ignored), so a daily export
    renders only what changed. Lines with no PNG renderer on the machine are skipped."""
    import hashlib
    import json
    import time
    if not line_ids:
        return {}
    t0 = time.monotonic()
    drawings = drawings_by_line()
    out: dict[str, dict[str, bytes]] = {}
    made = cached = 0
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    for ml in sorted(line_ids):
        if ml not in drawings or not (context_dir / f"{ml}.json").exists():
            continue
        fc, lid = drawings[ml]
        ctx = json.loads((context_dir / f"{ml}.json").read_text(encoding="utf-8"))
        codes = [f["properties"]["code"] for f in fc["features"]
                 if f["properties"].get("feature") == "package" and f["properties"].get("line") == lid]
        for code in codes:
            svg = package_picture(fc, ctx, lid, code)
            key = hashlib.sha256(svg.encode("utf-8")).hexdigest()[:32]
            png = CACHE_DIR / f"{key}.png"
            if png.exists():
                cached += 1
            elif to_png(svg, png):
                made += 1
            else:
                continue
            out.setdefault(ml, {})[code] = png.read_bytes()
    if log:
        log(f"metro pictures: {made} rendered, {cached} from the cache, {time.monotonic() - t0:.1f} s")
    return out


# ------------------------------------------------------------------------------------------------ in the news
def _merged_context(ctxs: list[dict]) -> dict:
    """One street context for several lines' pictures: the union of their areas, roads, places and landmarks."""
    import json
    m = dict(ctxs[0])
    m["bbox"] = [min(c["bbox"][0] for c in ctxs), min(c["bbox"][1] for c in ctxs),
                 max(c["bbox"][2] for c in ctxs), max(c["bbox"][3] for c in ctxs)]
    for k in ("places", "roads", "roads_minor", "areas", "waterways", "landmarks"):
        seen, acc = set(), []
        for c in ctxs:
            for x in c.get(k) or []:
                key = json.dumps(x, sort_keys=True)
                if key not in seen:
                    seen.add(key)
                    acc.append(x)
        m[k] = acc
    m["metro"] = {"lines": [x for c in ctxs for x in (c.get("metro") or {}).get("lines") or []],
                  "stations": [x for c in ctxs for x in (c.get("metro") or {}).get("stations") or []]}
    m["level"] = min(c.get("level", 0) for c in ctxs)
    return m


def story_picture(line_ids: list[str], context_dir: Path, packages: set[str] | None = None,
                  title: str | None = None) -> dict | None:
    """A style-v2 map for a news story about these metro lines (ids as in metro/context/, without "metro-"): the
    package's own picture (as on the line page) when the story names one drawn package, the line's when it is about
    one line, else one picture of all its drawn lines. {png (bytes), w, h, estimate (a stretch is our estimate)}, or
    None when none of the lines has a drawing and a street context. PNGs are cached by their SVG (CACHE_DIR)."""
    import hashlib
    import json
    drawings = drawings_by_line()
    have = [ml for ml in dict.fromkeys(line_ids) if ml in drawings and (Path(context_dir) / f"{ml}.json").exists()]
    if not have:
        return None
    ctx = {ml: json.loads((Path(context_dir) / f"{ml}.json").read_text(encoding="utf-8")) for ml in have}

    def own(ml: str) -> list[dict]:
        fc, lid = drawings[ml]
        return [f for f in fc["features"] if f["properties"].get("line") == lid]

    codes = [(ml, f["properties"]["code"]) for ml in have for f in own(ml)
             if f["properties"].get("feature") == "package" and f["properties"]["code"] in (packages or set())]
    if len(codes) == 1:
        ml, code = codes[0]
        feats = own(ml)
        svg = package_picture(drawings[ml][0], ctx[ml], drawings[ml][1], code, colour=STORY, muted_context=True)
    elif len(have) == 1:
        ml = have[0]
        feats = own(ml)
        svg = package_picture(drawings[ml][0], ctx[ml], drawings[ml][1], None, colour=STORY, muted_context=True)
    else:
        feats, named = [], set()
        for ml in have:
            for f in own(ml):
                g = json.loads(json.dumps(f))
                g["properties"]["line"] = "story"
                if g["properties"].get("feature") == "station":  # an interchange of two of its lines is drawn once
                    if g["properties"].get("name") in named:
                        continue
                    named.add(g["properties"].get("name"))
                feats.append(g)
        fc0 = drawings[have[0]][0]
        fc = {"lines": [{"id": "story", "metro_line": "story", "name": title or "The story's lines"}],
              "features": feats, "names_credit": fc0.get("names_credit")}
        svg = package_picture(fc, _merged_context([ctx[ml] for ml in have]), "story", None, colour=STORY,
                              muted_context=True)
    key = hashlib.sha256(svg.encode("utf-8")).hexdigest()[:32]
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    png = CACHE_DIR / f"{key}.png"
    if not png.exists() and not to_png(svg, png):
        return None
    from PIL import Image
    with Image.open(png) as im:
        w, h = im.size
    est = any(f["properties"].get("feature") == "segment" and f["properties"].get("kind") == "estimate" for f in feats)
    return {"png": png.read_bytes(), "w": w, "h": h, "estimate": est}
