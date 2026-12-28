"""Style-v2 pictures of highway packages, highway corridors and rail projects (owner, 12 December 2026: "we need to
draw up all railway or highways similar to metro"), in the metro pictures' visual language (corridor_style2.py):

  - the work in its colour (highways blue, rail the site's rail purple) on a white casing, solid where the agency
    publishes the route (NHAI's alignment) or OpenStreetMap maps the railway, dashed where it is an approximate line;
  - a package's own stretch strong over the rest of its corridor, paler; the chainage of its two ends ("km 18.461")
    and km marks along it when the corridor's neighbouring packages say which end is which and the drawn length
    agrees with the chainage; a corridor's packages in two shades, numbered;
  - a rail project's stations along the line (OpenStreetMap), its two end stations large;
  - towns and villages (local-language names below the larger ones), national highways with their numbers where they
    cross or pass, rivers (named where they cross), lakes, forests, other railways, airports;
  - labels placed most important first and never overlapping (corridor_style2.Lab), a title chip, a scale bar and a
    credit line. Our own design throughout; nothing is traced from anyone's map.

The context is the national OpenStreetMap extract (picture_context.py). attach() is the citizen export's step: one
WebP per highway card (projects/<id>.webp), corridor card (projects/corridor-<slug>.webp) and rail card
(rail/projects/<id>.webp), named on the card as `picture` (contract 2.44): lossy, quality 85, about a third smaller
than the metro pictures' 256-colour PNG for no visible loss. A picture is cached by everything it is
drawn from (data/corridors/check/pictures-cache, git-ignored): a day redraws only what changed. Without the national
context on the machine, only cached pictures are attached.
"""
from __future__ import annotations

import hashlib
import json
import math
import re
from pathlib import Path

from . import corridor_style2 as S2
from .corridor_pictures import View, _grow, esc, FONT
from .corridor_style2 import C, Lab, _label2, _tw
from .rail_route import skeleton

STYLE = "hwrail-2"             # change to redraw every picture (2: WebP)
WEBP = {"quality": 85, "method": 6}
HW = "#1f5aa6"                 # a highway's own colour (the trunk roads under it are orange)
HW_ALT = "#6f9bd6"             # a corridor's every other package
RAIL = "#6a4ea3"               # the site's rail colour (globals.css --rail)
RAIL_CTX = "#7d776b"           # other railways
RIVER_INK = "#3b7fb0"
SHIELD_RULE = "#c98a3f"
STATE_INK = "#8b7fa3"          # state boundaries on a news story's map
PLACES_SHOWN = 16
STATE_LANG = {"Gujarat": "gu", "Maharashtra": "mr", "West Bengal": "bn", "Telangana": "te", "Andhra Pradesh": "te",
              "Tamil Nadu": "ta", "Karnataka": "kn", "Kerala": "ml", "Odisha": "or", "Punjab": "pa", "Assam": "as",
              "Goa": "kok", "Puducherry": "ta", "Tripura": "bn"}
HINDI = {"Uttar Pradesh", "Bihar", "Madhya Pradesh", "Rajasthan", "Haryana", "Delhi", "Uttarakhand", "Himachal Pradesh",
         "Jharkhand", "Chhattisgarh", "Chandigarh"}
EXT = ".webp"


# ------------------------------------------------------------------------------------------------ geometry helpers
def parts_of(geom: dict | None) -> list[list]:
    if not geom or not geom.get("coordinates"):
        return []
    if geom["type"] == "LineString":
        return [geom["coordinates"]]
    if geom["type"] == "MultiLineString":
        return [p for p in geom["coordinates"] if len(p) >= 2]
    return []


def _km(a, b) -> float:
    k = math.cos(math.radians((a[1] + b[1]) / 2))
    return math.hypot((a[0] - b[0]) * k, a[1] - b[1]) * 111.2


def length_km(parts: list[list]) -> float:
    return sum(_km(a, b) for p in parts for a, b in zip(p, p[1:]))


def extreme_ends(parts: list[list]) -> tuple | None:
    """The two ends of a drawn route: the pair of its parts' end points farthest apart."""
    ends = list(dict.fromkeys([tuple(p[0]) for p in parts] + [tuple(p[-1]) for p in parts]))
    if len(ends) < 2:
        return None
    if len(ends) <= 60:
        best = max(((a, b) for i, a in enumerate(ends) for b in ends[i + 1:]), key=lambda ab: _km(*ab))
    else:   # a route in hundreds of pieces: the farthest from any end, then the farthest from that (near enough)
        b = max(ends, key=lambda e: _km(e, ends[0]))
        best = (b, max(ends, key=lambda e: _km(e, b)))
    return best if _km(*best) > 0.05 else None


def chained(parts: list[list], start) -> list | None:
    """The parts joined into one line from `start`, nearest end first; None where two parts are over 1 km apart, or
    for a route in more than 120 pieces (some are digitised in thousands: no km marks on those)."""
    if len(parts) > 120:
        return None
    left = [list(map(tuple, p)) for p in parts]
    cur = None
    for i, p in enumerate(left):
        for end in (p[0], p[-1]):
            if cur is None or _km(end, start) < cur[0]:
                cur = (_km(end, start), i, end == p[-1])
    out: list = []
    while left:
        _d, i, rev = cur
        p = left.pop(i)
        out += p[::-1] if rev else p
        if not left:
            break
        tail = out[-1]
        cur = min(((_km(e, tail), j, e == q[-1]) for j, q in enumerate(left) for e in (q[0], q[-1])),
                  key=lambda t: t[0])
        if cur[0] > 1.0:
            return None
    return out


def point_along(line: list, km: float):
    """The point `km` along a line, and the direction there (radians, in lon/lat with x scaled)."""
    acc = 0.0
    for a, b in zip(line, line[1:]):
        d = _km(a, b)
        if acc + d >= km and d > 0:
            t = (km - acc) / d
            k = math.cos(math.radians(a[1]))
            return (a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t), math.atan2(b[1] - a[1], (b[0] - a[0]) * k)
        acc += d
    return None, 0.0


_CH = re.compile(r"(?:\bkm|\bch(?:ainage)?)(?![a-z])\.?\s*(?:km(?![a-z])\.?\s*)?[:.]?\s*"
                 r"(\d{1,4}(?:[.+/]\d{1,4})?)(?![\d/])", re.I)


def chainage_ends(name: str) -> tuple[float, float] | None:
    """The chainage of a package's two ends from its name ("Ch. 0+000 to Ch. 18+461" -> (0.0, 18.461)), only when the
    name gives exactly one range."""
    pts = [float(re.sub(r"[+/]", ".", m.group(1))) for m in _CH.finditer(name or "")]
    if len(pts) != 2 or pts[0] == pts[1]:
        return None
    return pts[0], pts[1]


def nh_label(ref: str) -> list[str]:
    """'NH48 / AH47' -> ['NH 48']; 'NE-4' -> ['NE 4']"""
    out = []
    for m in re.finditer(r"\b(NH|NE)\s*-?\s*(\d{1,4}[A-Z]{0,2})\b", (ref or "").upper()):
        lab = f"{m.group(1)} {m.group(2)}"
        if lab not in out:
            out.append(lab)
    return out


SAME_PLACE_KM = 2.0     # two labels of near-identical spelling closer than this are one place mapped twice


def same_spelling(a: str, b: str) -> bool:
    """Two spellings of one name ('Tauru' / 'Taoru', 'Swaroopganj' / 'Swarupganj'): the same consonants, the same
    first and last letter (a last vowel makes another name: Rampur / Rampura, Kheri / Khera) and at most about one
    letter in five different."""
    from difflib import SequenceMatcher
    ka, kb = re.sub(r"[^a-z]", "", a.lower()), re.sub(r"[^a-z]", "", b.lower())
    if ka == kb:
        return True
    if min(len(ka), len(kb)) < 4 or ka[0] != kb[0] or ka[-1] != kb[-1] or skeleton(ka) != skeleton(kb):
        return False
    return SequenceMatcher(None, ka, kb).ratio() >= 0.8


def lang_for(states: list[str]) -> str | None:
    for s in states or []:
        if s in STATE_LANG:
            return STATE_LANG[s]
        if s in HINDI:
            return "hi"
    return None


def fmt_km(x: float) -> str:
    return f"km {x:.3f}".rstrip("0").rstrip(".") if x % 1 else f"km {x:.0f}"


def _meets(v, coords) -> bool:
    """a line's box meets the picture's (View.hits looks only at the vertices, and a straight road may have none in
    view)"""
    x0, y0, x1, y1 = v.box
    xs = [p[0] for p in coords]
    ys = [p[1] for p in coords]
    return min(xs) <= x1 and max(xs) >= x0 and min(ys) <= y1 and max(ys) >= y0


def _thin(pts: list, eps: float) -> list:
    """screen points at least `eps` pixels apart (the last always kept): a road of a thousand vertices drawn at a
    state's scale needs a few dozen"""
    if len(pts) <= 2:
        return pts
    out = [pts[0]]
    for p in pts[1:-1]:
        if abs(p[0] - out[-1][0]) + abs(p[1] - out[-1][1]) >= eps:
            out.append(p)
    out.append(pts[-1])
    return out


def _px_path(pts: list) -> str:
    return "M" + "L".join(f"{x:.1f},{y:.1f}" for x, y in pts)


def _vpath(v, coords, eps: float = 1.2) -> str:
    return _px_path(_thin([v.P(p) for p in coords], eps))


def _dense(pts: list, step: float) -> list:
    """screen points every `step` pixels or closer (a long straight road has its vertices far apart)"""
    out = pts[:1]
    for a, b in zip(pts, pts[1:]):
        n = max(1, int(math.dist(a, b) / step))
        out += [(a[0] + (b[0] - a[0]) * i / n, a[1] + (b[1] - a[1]) * i / n) for i in range(1, n + 1)]
    return out


# ------------------------------------------------------------------------------------------------ the picture
def picture(spec: dict, ctx) -> tuple[str, int, int]:
    """One picture from a spec (highway_spec / corridor_spec / rail_spec, or a news story's, news_maps.py) over the
    national context -> (SVG, w, h). A news story's spec may add (none of these changes the other pictures):
      focus [[lon, lat] ...]   more points to frame (a map of named places with no line)
      size (w, h), scale       the drawing's size, and the factor it is shown at (w, h returned are the shown size:
                               a 600 px drawing at 1.5 reads on a phone, its type 1.5 times the line pages')
      labels [{name, lon, lat, kind end | town | station, sub}]   the story's own places, named first and largest
      shield "NH 31D"          the road's own number, beside it
      states [{name, rings}]   state boundaries in view, dashed, and the states' names when two meet in view
      locator {rings, hl, name} a small map of India (hl: the story's states) with the picture's box, in a corner
      context [{c, colour}]    other roads to compare (a news map's roads of today): thinner, under the work
      rail_kinds (0, 1)        railways being built too (dashed); others_colour; places_shown
      keep_clear True          the view moved and widened until the line's ends, its end marks and the story's
                               places are clear of the title chip, legend, scale, credit and locator"""
    own = spec["own"]
    focus = [c for o in own for c in o["c"]] + [list(p) for p in spec.get("focus") or []]
    xs, ys = [p[0] for p in focus], [p[1] for p in focus]
    box = (min(xs), min(ys), max(xs), max(ys))
    diag = _km((box[0], box[1]), (box[2], box[3]))
    box = _grow(box, max(spec.get("min_grow_km", 2.5), diag * 0.12))
    k = math.cos(math.radians((box[1] + box[3]) / 2))
    tall = (box[3] - box[1]) / max(1e-9, (box[2] - box[0]) * k)
    if spec.get("size"):
        w, h = spec["size"]
    else:
        w, h = (900, 1120) if tall > 1.25 else (1000, 940) if tall > 0.8 else (1200, 760)
    v = View(box, w, h, pad=spec.get("pad", 0.04))
    if spec.get("keep_clear"):
        v = _clear_view(spec, box, v, w, h,
                        24 + 15 * (len(_credit_lines(spec["credit"], w, wrap=bool(spec.get("size")))) - 1))
    kmpp = v.km_per_px()
    road_classes = (0, 1, 2) if kmpp < 0.08 else (0, 1) if kmpp < 0.45 else (0,)
    # villages at a district's scale, suburbs only at a city's, towns at a state's, else cities alone
    max_rank = 3 if kmpp < 0.1 else 1 if kmpp < 0.6 else 0
    suburbs = kmpp < 0.035
    cx = ctx.around(v.box, road_classes=road_classes, min_rank=max_rank, green=kmpp < 0.9)
    col = spec["colour"]
    lab = Lab(w, h)
    body = [f'<rect width="{w}" height="{h}" fill="{C["land"]}"/>']
    # areas: forests and protected areas, lakes and wide rivers; nothing smaller than a few pixels
    green, water = [], []
    for kind, rings in cx["areas"]:
        keep = []
        for r in rings:
            pts = [v.P(p) for p in r]
            bx = [p[0] for p in pts]
            by = [p[1] for p in pts]
            if (max(bx) - min(bx)) * (max(by) - min(by)) < 30 or max(bx) < 0 or min(bx) > w or max(by) < 0 or min(by) > h:
                continue
            keep.append(_px_path(_thin(pts, 1.2)) + "Z")
        (green if kind == "green" else water).extend(keep)
    if green:
        body.append(f'<path d="{"".join(green)}" fill="{C["green"]}" stroke="{C["green_edge"]}" stroke-width="0.8" '
                    f'fill-rule="evenodd"/>')
    if water:
        body.append(f'<path d="{"".join(water)}" fill="{C["water"]}" stroke="{C["water_edge"]}" stroke-width="0.8" '
                    f'fill-rule="evenodd"/>')
    river_w = 2.6 if kmpp < 0.1 else 1.8
    rivers = [_vpath(v, c) for nm, c in cx["waterways"] if _meets(v, c) and (nm or kmpp < 0.15)
              and (kmpp < 0.3 or length_km([c]) / kmpp > 60)]
    if rivers:
        body.append(f'<path d="{"".join(rivers)}" fill="none" stroke="{C["water"]}" stroke-width="{river_w}" '
                    f'stroke-linecap="round" stroke-linejoin="round"/>')
    # other railways: a dark thin line with white ticks (the classic sign)
    rails = [_vpath(v, c) for kind, c in cx["rail"] if kind == 0 and _meets(v, c)]
    if rails:
        d = "".join(rails)
        body.append(f'<path d="{d}" fill="none" stroke="{RAIL_CTX}" stroke-width="2.6" stroke-linejoin="round"/>'
                    f'<path d="{d}" fill="none" stroke="#fff" stroke-width="1.2" stroke-dasharray="5 7" '
                    f'stroke-linejoin="round"/>')
    building = [_vpath(v, c) for kind, c in cx["rail"] if kind == 1 and 1 in (spec.get("rail_kinds") or ())
                and _meets(v, c)]
    if building:     # a railway being built: the same ink, broken
        body.append(f'<path d="{"".join(building)}" fill="none" stroke="{RAIL_CTX}" stroke-width="2.6" '
                    f'stroke-dasharray="7 5" stroke-linejoin="round"/>')
    # state boundaries (a news story's map): dashed, under the roads
    for st in spec.get("states") or []:
        ds = [_vpath(v, r) for r in st.get("rings") or [] if len(r) > 1 and _meets(v, r)]
        if ds:
            body.append(f'<path d="{"".join(ds)}" fill="none" stroke="{STATE_INK}" stroke-width="1.6" '
                        f'stroke-dasharray="8 4 2 4" stroke-linejoin="round"/>')
    # roads: the trunk roads orange, primary yellow, secondary white; thinner the wider the view
    widths = ({0: (6.4, 4.4), 1: (5.0, 3.2), 2: (3.6, 2.0)} if kmpp < 0.12 else {0: (5.0, 3.3), 1: (3.6, 2.2)}
              if kmpp < 0.45 else {0: (3.4, 2.1)})
    fill = {0: C["trunk"], 1: C["primary"], 2: C["road"]}
    case = {0: C["trunk_case"], 1: C["primary_case"], 2: C["road_case"]}
    by: dict[int, list[str]] = {}
    for cls, _nm, coords, _ref in cx["roads"]:
        if cls in widths and _meets(v, coords):
            by.setdefault(cls, []).append(_vpath(v, coords))
    for c in (2, 1, 0):
        if by.get(c):
            body.append(f'<path d="{"".join(by[c])}" fill="none" stroke="{case[c]}" stroke-width="{widths[c][0]}" '
                        f'stroke-linecap="round" stroke-linejoin="round"/>')
    for c in (2, 1, 0):
        if by.get(c):
            body.append(f'<path d="{"".join(by[c])}" fill="none" stroke="{fill[c]}" stroke-width="{widths[c][1]}" '
                        f'stroke-linecap="round" stroke-linejoin="round"/>')
    # the rest of the corridor, paler; then the work itself (casings first: no seams)
    others_px: list = []
    ocol = spec.get("others_colour") or col
    for o in spec.get("others") or []:
        if _meets(v, o):
            d = _vpath(v, o)
            body.append(f'<path d="{d}" fill="none" stroke="#fff" stroke-width="10" stroke-linecap="round" '
                        f'stroke-linejoin="round" opacity="0.7"/><path d="{d}" fill="none" stroke="{ocol}" '
                        f'stroke-width="6" stroke-linecap="round" stroke-linejoin="round" opacity="0.5"/>')
            pts = [v.P(c) for c in o]
            for a, b in zip(pts, pts[1:]):
                n = max(1, int(math.dist(a, b) / 10))
                others_px.extend((a[0] + (b[0] - a[0]) * i / n, a[1] + (b[1] - a[1]) * i / n) for i in range(n + 1))
    for o in spec.get("context") or []:
        if _meets(v, o["c"]):
            d = _vpath(v, o["c"])
            body.append(f'<path d="{d}" fill="none" stroke="#fff" stroke-width="9" stroke-linecap="round" '
                        f'stroke-linejoin="round" opacity="0.85"/><path d="{d}" fill="none" stroke="{o["colour"]}" '
                        f'stroke-width="5" stroke-linecap="round" stroke-linejoin="round"/>')
    # one path per look (a route digitised in thousands of pieces stays one element)
    if own:
        body.append(f'<path d="{"".join(_vpath(v, o["c"], 0.8) for o in own)}" fill="none" stroke="#fff" '
                    f'stroke-width="13" stroke-linecap="round" stroke-linejoin="round"/>')
    looks: dict[tuple, list[str]] = {}
    for o in own:
        looks.setdefault((o.get("colour") or col, bool(o.get("dash"))), []).append(_vpath(v, o["c"], 0.8))
    for (c, dashed), ds in looks.items():
        dash = ' stroke-dasharray="14 9" stroke-linecap="butt"' if dashed else ' stroke-linecap="round"'
        body.append(f'<path d="{"".join(ds)}" fill="none" stroke="{c}" stroke-width="8" stroke-linejoin="round"{dash}/>')
    # labels keep off the line where they can (sampled every ~10 px)
    line_px = []
    for o in own:
        pts = [v.P(c) for c in o["c"]]
        for a, b in zip(pts, pts[1:]):
            n = max(1, int(math.dist(a, b) / 10))
            for i in range(n + 1):
                x, y = a[0] + (b[0] - a[0]) * i / n, a[1] + (b[1] - a[1]) * i / n
                if -10 <= x <= w + 10 and -10 <= y <= h + 10:
                    lab.soft.append((x - 6, y - 6, x + 6, y + 6))
                    line_px.append((x, y))
    grid: dict = {}
    for x, y in line_px:
        grid.setdefault((int(x // 60), int(y // 60)), []).append((x, y))

    ogrid: dict = {}
    for x, y in others_px:
        ogrid.setdefault((int(x // 60), int(y // 60)), []).append((x, y))

    def off_line(x, y, g=None, limit: float = 400.0) -> float:
        """pixels from the work (or `g`), up to about `limit` (farther: infinity)"""
        g = grid if g is None else g
        gx, gy = int(x // 60), int(y // 60)
        best = math.inf
        for r in range(0, int(limit // 60) + 2):
            for dx in range(-r, r + 1):
                for dy in ((-r, r) if abs(dx) != r else range(-r, r + 1)):
                    for q in g.get((gx + dx, gy + dy), ()):
                        best = min(best, math.dist((x, y), q))
            if best <= r * 60:
                break
        return best
    lab.boxes.append((0, 0, spec.get("chip_w", 0) + 30, 74 if spec.get("sub") else 58))   # the title chip
    credit_lines = _credit_lines(spec["credit"], w, wrap=bool(spec.get("size")))
    strip = 24 + 15 * (len(credit_lines) - 1)
    lab.boxes.append((0, h - strip - 6, w, h))                                           # the credit strip
    lab.boxes.append((0, h - strip - 34, 190, h))                                        # the scale
    legend = spec.get("legend") or []
    if legend:
        lw0 = max(_tw(x["text"], 13.5) for x in legend) + 86     # a news map's legend: its own width
        lab.boxes.append((0, h - strip - 46 - 24 * len(legend), lw0 + 20 if spec.get("size") else 330, h - strip - 26))
    names, dots, marks = [], [], []
    seen_names: set[str] = set()
    # 0. a news story's map: the locator's corner kept free, then the story's own places, named first and largest
    loc_box = _locator_box(spec, v, w, h, strip, line_px) if spec.get("locator") else None
    if loc_box and spec.get("keep_clear") and any(
            loc_box[0] - r < x < loc_box[2] + r and loc_box[1] - r < y < loc_box[3] + r
            for x, y, r in ((*v.P((lon, lat)), r) for lon, lat, r in _must_show(spec))):
        loc_box = None      # no room left for the inset off the story: none
    if loc_box:
        lab.boxes.append((loc_box[0] - 4, loc_box[1] - 4, loc_box[2] + 4, loc_box[3] + 4))
    for pl in spec.get("labels") or []:
        x, y = v.P((pl["lon"], pl["lat"]))
        if not (8 <= x <= w - 8 and 8 <= y <= h - 8):
            continue
        kind = pl.get("kind") or "town"
        r = {"station": 9.5, "town": 6.0, "end": 0.0, "point": 5.0}.get(kind, 6.0)
        if r:
            lab.block(x, y, r + 1)
        t = _story_label(lab, x, y, pl["name"], pl.get("sub") or "", r + 6 if r else 13)
        if kind == "station":
            dots.append(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="{r}" fill="#fff" stroke="{col}" stroke-width="3.6"/>'
                        f'<circle cx="{x:.1f}" cy="{y:.1f}" r="3.6" fill="{col}"/>')
        elif kind in ("town", "point"):
            dots.append(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="{r}" fill="#fff" stroke="{C["ink"]}" '
                        f'stroke-width="2.6"/>'
                        + (f'<circle cx="{x:.1f}" cy="{y:.1f}" r="2.2" fill="{C["ink"]}"/>' if kind == "town" else ""))
        names.append(t)
        seen_names.add(pl["name"].lower())
        for part in re.split(r"[\s(),]+", pl["name"].lower()):
            if len(part) >= 4:
                seen_names.add(part)
    # the road's own number, beside it (a news story's map), and never over the line's ends
    if spec.get("keep_clear"):
        for lon, lat in _line_ends(spec):
            lab.block(*v.P((lon, lat)), 12)
    if spec.get("shield"):
        marks.extend(_own_shields(lab, spec["shield"], line_px, w, h, col))
    # 1. the ends and the km marks; an end with no chainage is named by the place the name gives there
    end_names = _end_places(spec, ctx)
    for n, e in enumerate(spec.get("ends") or []):
        x, y = v.P((e["lon"], e["lat"]))
        if not e.get("label") and end_names.get(n):
            nm = end_names[n]
            seen_end = nm.lower()
            lab.block(x, y, 12)
            t = _label2(lab, x, y, nm, "", 15, 800, C["ink"], 14, force=True)
            names.append(t)
            seen_names.add(seen_end)
        ang = e.get("ang")
        if ang is not None:
            px, py = -math.sin(ang), -math.cos(ang)    # across the line (screen y grows downward)
            marks.append(f'<path d="M{x - px * 12:.1f},{y - py * 12:.1f}L{x + px * 12:.1f},{y + py * 12:.1f}" '
                         f'stroke="#fff" stroke-width="7" stroke-linecap="round"/><path d="M{x - px * 11:.1f},'
                         f'{y - py * 11:.1f}L{x + px * 11:.1f},{y + py * 11:.1f}" stroke="{C["ink"]}" stroke-width="3.4" '
                         f'stroke-linecap="round"/>')
        lab.block(x, y, 12)
        if e.get("label"):
            names.append(_label2(lab, x, y, e["label"], "", 15, 800, C["ink"], 14, force=True))
    for t in spec.get("ticks") or []:
        x, y = v.P((t["lon"], t["lat"]))
        if not (20 <= x <= w - 20 and 20 <= y <= h - 40):
            continue
        ang = t["ang"]
        px, py = -math.sin(ang), -math.cos(ang)
        txt = _label2(lab, x, y, t["label"], "", 12, 700, C["ink"], 10)
        if not txt:
            continue
        marks.append(f'<path d="M{x - px * 7:.1f},{y - py * 7:.1f}L{x + px * 7:.1f},{y + py * 7:.1f}" stroke="#fff" '
                     f'stroke-width="5" stroke-linecap="round"/><path d="M{x - px * 6:.1f},{y - py * 6:.1f}L'
                     f'{x + px * 6:.1f},{y + py * 6:.1f}" stroke="{C["ink"]}" stroke-width="2.2" stroke-linecap="round"/>')
        names.append(txt)
    # 2. a corridor's package numbers
    for o in own:
        if not o.get("label"):
            continue
        mid = o["c"][len(o["c"]) // 2]
        x, y = v.P(mid)
        if not (12 <= x <= w - 12 and 12 <= y <= h - 30):
            continue
        tw = _tw(o["label"], 12, True) + 10
        bx = (x - tw / 2, y - 10, x + tw / 2, y + 10)
        if not lab.free(bx, soft=False):
            continue
        lab.boxes.append(bx)
        marks.append(f'<rect x="{x - tw / 2:.1f}" y="{y - 10:.1f}" width="{tw:.1f}" height="20" rx="10" fill="#fff" '
                     f'stroke="{o.get("colour") or col}" stroke-width="2"/>'
                     f'<text x="{x:.1f}" y="{y + 4.3:.1f}" text-anchor="middle" font-size="12" font-weight="800" '
                     f'fill="{C["ink"]}">{esc(o["label"])}</text>')
    # 3. stations on the line (rail): the ends large and named first, the rest as room allows
    seen = seen_names
    for st in sorted(spec.get("stations") or [], key=lambda s: (not s.get("end"), s.get("km") or 0)):
        x, y = v.P((st["lon"], st["lat"]))
        if not (0 <= x <= w and 0 <= y <= h):
            continue
        big = bool(st.get("end"))
        r = 9.5 if big else 5.2
        if not big and not lab.free((x - r, y - r, x + r, y + r), soft=False):
            continue
        lab.block(x, y, r + 1)
        t = _label2(lab, x, y, st["name"], "", 17 if big else 12.5, 800 if big else 650,
                    C["ink"] if big else "#3b3f45", r + 5, force=big)
        if not t and not big:
            lab.boxes.pop()
            continue
        seen.add(st["name"].lower())
        dots.append(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="{r}" fill="#fff" stroke="{col if big else C["ink"]}" '
                    f'stroke-width="{3.6 if big else 2.2}"/>' + (f'<circle cx="{x:.1f}" cy="{y:.1f}" r="3.6" fill="{col}"/>'
                                                                if big else ""))
        names.append(t)
    # 4. national highway numbers: where one crosses the work (beside the crossing), else somewhere along it in view
    own_nh = set(spec.get("own_nh") or [])
    shields = []
    best: dict[str, tuple] = {}
    by_label: dict[str, list] = {}
    for cls, _nm, coords, ref in cx["roads"]:
        if cls > 1:
            continue
        labs = [x for x in nh_label(ref) if x not in own_nh]
        if labs and _meets(v, coords):
            by_label.setdefault(labs[0], []).append(coords)
    seen_roads = {}
    for lb, ways in by_label.items():
        vis = [p for c in ways for p in _dense(_thin([v.P(q) for q in c], 3), 20)
               if 30 <= p[0] <= w - 30 and 70 <= p[1] <= h - 60]
        if len(vis) >= 2:
            seen_roads[lb] = vis
    # at a state's scale hundreds of numbers are in view: the 24 longest in it are tried (7 are shown at most)
    for lb, vis in sorted(seen_roads.items(), key=lambda kv: -len(kv[1]))[:24]:
        cand = [(off_line(*p, None, 200), p) for p in vis[:: max(1, len(vis) // 60)]]
        # a road that runs along the work is the work itself (OpenStreetMap maps the new road too)
        along = sum(1 for c in cand if c[0] < 16 or (ogrid and off_line(*c[1], ogrid, 30) < 16))
        if along > 0.5 * len(cand):
            continue
        near = [c for c in cand if c[0] >= 28]
        if not near:
            continue
        near.sort(key=lambda c: c[0])
        d = near[0][0]
        # where to put it, best first: beside the crossing, then a little farther along (another label may be there)
        spots = [p for _d, p in near[:8]] if d <= 160 else [c[1] for c in cand[len(cand) // 3:: max(1, len(cand) // 8)]]
        best[lb] = ((d > 160, d), spots)
    shown = 0
    for lb, (_s, spots) in sorted(best.items(), key=lambda kv: kv[1][0]):
        if shown >= 7:
            break
        tw = _tw(lb, 11.5, True) + 12
        for x, y in spots:
            bx = (x - tw / 2, y - 9.5, x + tw / 2, y + 9.5)
            if lab.free(bx):
                break
        else:
            continue
        lab.boxes.append(bx)
        shown += 1
        shields.append(f'<rect x="{bx[0]:.1f}" y="{bx[1]:.1f}" width="{tw:.1f}" height="19" rx="4" fill="#fff" '
                       f'stroke="{SHIELD_RULE}" stroke-width="1.6"/><text x="{x:.1f}" y="{y + 4:.1f}" '
                       f'text-anchor="middle" font-size="11.5" font-weight="800" fill="{C["ink"]}">{esc(lb)}</text>')
    # 5. towns and villages: cities first, then the nearest the work; a dot each
    local_lang = spec.get("lang")
    places_left = spec.get("places_shown", PLACES_SHOWN)
    villages_left = spec.get("villages_shown", 10)
    cand = []
    for nm, rank, x0, y0, loc in cx["places"]:
        x, y = v.P((x0, y0))
        if not (24 <= x <= w - 24 and 24 <= y <= h - 40) or nm.lower() in seen or (rank == 2 and not suburbs):
            continue
        d = off_line(x, y)
        if rank == 3 and d > 300:
            continue
        cand.append(((min(rank, 2) if rank < 3 else 3, d if rank else 0), nm, rank, x, y, loc))
    placed: list[tuple[str, float, float]] = []
    for _key, nm, rank, x, y, loc in sorted(cand, key=lambda c: c[0]):
        if places_left <= 0 or nm.lower() in seen:
            continue
        if rank == 3 and villages_left <= 0:
            continue
        # one place mapped twice under two spellings (Tauru and Taoru, 800 m apart): its first label only
        if any(math.dist((x, y), (x2, y2)) * kmpp <= SAME_PLACE_KM and same_spelling(nm, n2) for n2, x2, y2 in placed):
            continue
        r = {0: 4.6, 1: 3.6, 2: 2.6, 3: 2.4}[rank]
        if not lab.free((x - r, y - r, x + r, y + r)):
            continue
        lab.block(x, y, r + 1)
        local = (loc or {}).get(local_lang, "") if (local_lang and rank <= 1) else ""
        size = {0: 15, 1: 13, 2: 11.5, 3: 11}[rank]
        t = _label2(lab, x, y, nm, local, size, 700 if rank <= 1 else 600, C["place"] if rank else C["ink"], r + 4,
                    caps=rank <= 1, spacing=0.8 if rank <= 1 else 0.0,
                    wfac=1.2 if rank <= 1 and spec.get("size") else 1.0)
        if not t:
            lab.boxes.pop()
            continue
        seen.add(nm.lower())
        placed.append((nm, x, y))
        dots.append(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="{r}" fill="{"#fff" if rank <= 1 else C["place"]}" '
                    f'stroke="{C["ink"] if rank <= 1 else "#fff"}" stroke-width="{1.8 if rank <= 1 else 1}"/>')
        names.append(t)
        places_left -= 1
        villages_left -= rank == 3
    # 6. rivers that cross the work, named along their course
    river_names = []
    done_r = set()
    for nm, coords in cx["waterways"]:
        if not nm or nm in done_r or len(river_names) >= 3:
            continue
        pts = [v.P(p) for p in coords]
        hit = [(off_line(*p, None, 30), i) for i, p in enumerate(pts) if 20 <= p[0] <= w - 20 and 70 <= p[1] <= h - 60]
        if not hit or min(hit)[0] > 25:
            continue
        i = min(hit)[1]
        for off in (6, -6, 10, -10, 3, -3):
            j = i + off
            if not (0 < j < len(pts) - 1):
                continue
            a, b = pts[j - 1], pts[j + 1]
            ang = math.degrees(math.atan2(b[1] - a[1], b[0] - a[0]))
            ang = ang - 180 if ang > 90 else ang + 180 if ang < -90 else ang
            x, y = pts[j]
            tw = _tw(nm, 12)
            bx = (x - tw / 2 - 3, y - 9, x + tw / 2 + 3, y + 9) if abs(ang) < 35 else (x - 10, y - tw / 2, x + 10, y + tw / 2)
            if lab.free(bx):
                lab.boxes.append(bx)
                done_r.add(nm)
                river_names.append(f'<text transform="translate({x:.1f},{y:.1f}) rotate({ang:.1f})" text-anchor="middle" '
                                   f'dy="4" font-size="12" font-style="italic" font-weight="600" fill="{RIVER_INK}" '
                                   f'stroke="{C["halo"]}" stroke-width="3" paint-order="stroke">{esc(nm)}</text>')
                break
    # 6b. the states' names where two meet in view (a news story's map)
    state_names = _state_names(spec.get("states") or [], v, lab, w, h, off_line) if spec.get("states") else []
    # 7. airports
    icons = []
    airports_left = 2 if kmpp > 0.3 else 4
    for nm, x0, y0 in cx["airports"]:
        if airports_left <= 0 or re.search(r"(?i)air ?strip|airfield|air force|air ?base|helipad|heliport|flying|"
                                           r"aero ?club|gliding|private", nm):
            continue
        x, y = v.P((x0, y0))
        if not (24 <= x <= w - 24 and 24 <= y <= h - 50) or not lab.free((x - 9, y - 9, x + 9, y + 9)):
            continue
        lab.block(x, y, 9.5)
        t = _label2(lab, x, y, nm, "", 12, 650, S2.CAT["airport"][0], 12)
        if not t:
            lab.boxes.pop()
            continue
        icons.append(S2._icon("airport", x, y))
        names.append(t)
        airports_left -= 1
    # the title chip, the legend, the credit
    title, sub = spec["title"], spec.get("sub")
    tw = max(_tw(title, 16, True), _tw(sub or "", 13)) + 44
    ch = 50 if sub else 34
    chip = (f'<rect x="14" y="14" width="{tw:.0f}" height="{ch}" rx="{17 if not sub else 12}" fill="{C["chip"]}" '
            f'stroke="{C["chip_rule"]}"/><circle cx="32" cy="31" r="7" fill="{col}"/>'
            f'<text x="46" y="36.5" font-size="16" font-weight="800" fill="{C["ink"]}">{esc(title)}</text>'
            + (f'<text x="46" y="55" font-size="13" fill="{C["muted"]}">{esc(sub)}</text>' if sub else ""))
    leg = ""
    if legend:
        lh = 24 * len(legend) + 12
        ly = h - strip - 38 - lh
        lw = max(_tw(x["text"], 13.5) for x in legend) + 86
        leg = f'<rect x="14" y="{ly}" width="{lw:.0f}" height="{lh}" rx="8" fill="{C["chip"]}" stroke="{C["chip_rule"]}"/>'
        for i, it in enumerate(legend):
            yy = ly + 20 + 24 * i
            dash = ' stroke-dasharray="9 6"' if it.get("dash") else ""
            if it.get("dot"):        # places with no line between them (a rail project's end stations)
                leg += (f'<circle cx="38" cy="{yy}" r="6" fill="#fff" stroke="{it["colour"]}" stroke-width="3"/>'
                        f'<circle cx="54" cy="{yy}" r="6" fill="#fff" stroke="{it["colour"]}" stroke-width="3"/>')
            elif it.get("colours"):    # two tones, half each
                leg += "".join(f'<path d="M{28 + 17 * k},{yy}h17" stroke="{c}" stroke-width="7"/>'
                               for k, c in enumerate(it["colours"]))
            else:
                leg += (f'<path d="M28,{yy}h34" stroke="{it["colour"]}" stroke-width="{it.get("width", 7)}" '
                        f'stroke-linecap="{"butt" if it.get("dash") else "round"}" opacity="{it.get("opacity", 1)}"'
                        f'{dash}/>')
            leg += f'<text x="72" y="{yy + 4.5}" font-size="13.5" fill="{C["ink"]}">{esc(it["text"])}</text>'
    credit = (f'<rect x="0" y="{h - strip}" width="{w}" height="{strip}" fill="#ffffff" opacity="0.82"/>'
              + "".join(f'<text x="{w - 12}" y="{h - 8 - 15 * (len(credit_lines) - 1 - i)}" text-anchor="end" '
                        f'font-size="11.5" fill="{C["muted"]}">{esc(t)}</text>' for i, t in enumerate(credit_lines))
              + S2._scale2(v, 14, h - strip - 14))
    inset = _locator(spec["locator"], v, loc_box) if loc_box else ""
    scale = float(spec.get("scale") or 1)
    sw, sh = (round(w * scale), round(h * scale)) if scale != 1 else (w, h)
    svg = (f'<svg xmlns="http://www.w3.org/2000/svg" width="{sw}" height="{sh}" viewBox="0 0 {w} {h}" '
           f'font-family="{FONT}">' + "".join(body) + "".join(marks) + "".join(icons) + "".join(dots) + "".join(shields)
           + "".join(river_names) + "".join(state_names) + "".join(n for n in names if n) + chip + leg + inset + credit
           + "</svg>")
    return svg, sw, sh


# ------------------------------------------------------------------------------------------------ a news story's map
def _credit_lines(credit: str, w: int, wrap: bool = False) -> list[str]:
    """The credit strip's text: one line, or (a news map, too long for its width) the map data's credit, then ours."""
    one = f"Map data © OpenStreetMap contributors · {credit} · Kaam Chalu Hai"
    if not wrap or _tw(one, 11.5) <= w - 24:
        return [one]
    return ["Map data © OpenStreetMap contributors · Kaam Chalu Hai", _clip_title(credit, int((w - 24) / 6.3))]


def _story_label(lab: Lab, x: float, y: float, name: str, sub: str, gap: float) -> str:
    """One of the story's own places: large and bold, in the first free spot around it (wider rings next), and
    always inside the frame: where nothing is free, beside it anyway, kept off the frame's edges."""
    size, s2 = 17.0, 12.5
    w1 = _tw(name, size, True) + 6
    w2 = _tw(sub, s2) + 6 if sub else 0
    bw, bh = max(w1, w2), size + 5 + (s2 + 3 if sub else 0)
    got = None
    for g in (gap, gap + 10, gap + 24):
        got = lab.spot(x, y, bw, bh, g, allow_soft=True)
        if got:
            break
    if not got:   # forced: the nearer side that stays in the frame
        bx = x + gap if x + gap + bw <= lab.w - 8 else x - gap - bw
        bx = max(8, min(lab.w - 8 - bw, bx))
        by = max(8, min(lab.h - 8 - bh, y - bh / 2))
        got = (bx, by, "start")
        lab.boxes.append((bx, by, bx + bw, by + bh))
    bx, by, anchor = got
    tx = bx + 3 if anchor == "start" else bx + bw - 3 if anchor == "end" else bx + bw / 2
    out = S2._text(tx, by + size, name, size, 800, C["ink"], anchor, hw=4.5)
    if sub:
        out += S2._text(tx, by + size + s2 + 3, sub, s2, 600, C["muted"], anchor, hw=3.5)
    return out


def _own_shields(lab: Lab, label: str, line_px: list, w: int, h: int, col: str) -> list[str]:
    """The road's own number in a shield beside its line, near the middle (else a third of the way along); up to two
    when the line is long."""
    if len(line_px) < 4:
        return []
    out = []
    tw = _tw(label, 13, True) + 16
    order = [0.5, 0.35, 0.65, 0.2, 0.8]
    placed: list[tuple] = []
    for frac in order:
        if len(out) >= (2 if len(line_px) > 90 and "/" not in label else 1):
            break
        i = int(frac * (len(line_px) - 1))
        x, y = line_px[i]
        a, b = line_px[max(0, i - 3)], line_px[min(len(line_px) - 1, i + 3)]
        ang = math.atan2(b[1] - a[1], b[0] - a[0])
        nx, ny = -math.sin(ang), math.cos(ang)          # across the line
        if any(math.dist((x, y), q) < 160 for q in placed):
            continue
        for soft, off in [(True, o) for o in (26, -26, 40, -40, 56, -56)] + [(False, o) for o in (26, -26)]:
            cx, cy = x + nx * off, y + ny * off
            bx = (cx - tw / 2, cy - 11.5, cx + tw / 2, cy + 11.5)
            if lab.free(bx, soft=soft):     # off the line where it can be (it bends), else beside it anyway
                lab.boxes.append(bx)
                placed.append((x, y))
                out.append(f'<rect x="{bx[0]:.1f}" y="{bx[1]:.1f}" width="{tw:.1f}" height="23" rx="5" fill="#fff" '
                           f'stroke="{col}" stroke-width="2.4"/><text x="{cx:.1f}" y="{cy + 4.8:.1f}" '
                           f'text-anchor="middle" font-size="13" font-weight="800" fill="{C["ink"]}">{esc(label)}</text>')
                break
    return out


def _state_names(states: list[dict], v: View, lab: Lab, w: int, h: int, off_line) -> list[str]:
    """The names of the states in view, where two or more are: each in a free spot well inside its own part of the
    picture, away from the story's line."""
    from .news_geocode import _in_ring
    inside: dict[str, list] = {}
    step = 36
    for st in states:
        rings = [r for r in st.get("rings") or [] if len(r) > 3]
        for gy in range(60, h - 60, step):
            for gx in range(40, w - 40, step):
                lon = v.cx + (gx - w / 2) / v.s / v.k
                lat = v.cy - (gy - h / 2) / v.s
                if any(_in_ring(r, lon, lat) for r in rings):
                    inside.setdefault(st["name"], []).append((gx, gy))
    if len(inside) < 2:
        return []
    out = []
    for name, pts in inside.items():
        txt = name.upper()
        tw = _tw(txt, 13, True) + 1.6 * len(txt)
        # well inside: the spot with the most of its own state's grid around it, then the farthest from the line
        own = set(pts)
        scored = sorted(pts, key=lambda p: (-sum((p[0] + dx * step, p[1] + dy * step) in own for dx in (-2, -1, 0, 1, 2)
                                                 for dy in (-1, 0, 1)), -min(off_line(*p), 300)))
        for x, y in scored[:40]:
            bx = (x - tw / 2, y - 10, x + tw / 2, y + 8)
            if lab.free(bx):
                lab.boxes.append(bx)
                out.append(f'<text x="{x:.1f}" y="{y + 4:.1f}" text-anchor="middle" font-size="13" font-weight="700" '
                           f'letter-spacing="1.6" fill="{STATE_INK}" stroke="{C["halo"]}" stroke-width="3.5" '
                           f'paint-order="stroke">{esc(txt)}</text>')
                break
    return out


LOC_W, LOC_H = 112, 128       # the locator inset (India), drawing pixels


def _locator_box(spec: dict, v: View, w: int, h: int, strip: int, line_px: list) -> tuple | None:
    """The corner for the locator inset: the top right unless the story's line or places run there, then the other
    corners (below the title chip on the left, above the legend), the one with the least of the story in it."""
    loc = spec["locator"]
    lw, lh = LOC_W, LOC_H + (16 if loc.get("name") else 0)
    chip_h = 74 if spec.get("sub") else 58
    legend = spec.get("legend") or []
    leg_top = h - strip - 46 - 24 * len(legend) if legend else h - strip - 40
    cands = [(w - lw - 12, 12), (w - lw - 12, h - strip - lh - 12), (12, chip_h + 10), (12, leg_top - lh - 10)]
    pts = line_px + [v.P((p["lon"], p["lat"])) for p in spec.get("labels") or []]

    def inside(c):
        x0, y0 = c
        return sum(1 for x, y in pts if x0 - 20 <= x <= x0 + lw + 20 and y0 - 20 <= y <= y0 + lh + 20)
    best = min(cands, key=lambda c: (inside(c), cands.index(c)))
    if best[1] < 0 or inside(best) > len(pts) * 0.15 + 2:
        return None
    return best[0], best[1], best[0] + lw, best[1] + lh


def _line_px(own: list, v: View, w: int, h: int) -> list:
    """the story's line every ~10 px, in the frame (as picture() samples it)"""
    out = []
    for o in own:
        pts = [v.P(c) for c in o["c"]]
        for a, b in zip(pts, pts[1:]):
            n = max(1, int(math.dist(a, b) / 10))
            for i in range(n + 1):
                x, y = a[0] + (b[0] - a[0]) * i / n, a[1] + (b[1] - a[1]) * i / n
                if -10 <= x <= w + 10 and -10 <= y <= h + 10:
                    out.append((x, y))
    return out


CLEAR_PX = 6     # room kept between the story's ends and places and the frame's chips and boxes


def _line_ends(spec: dict) -> list[tuple[float, float]]:
    """the story's line's two far ends, and its end marks"""
    return ([tuple(e[:2]) for e in extreme_ends([o["c"] for o in spec["own"]]) or ()]
            + [(e["lon"], e["lat"]) for e in spec.get("ends") or []])


def _must_show(spec: dict) -> list[tuple[float, float, float]]:
    """(lon, lat, radius px) of what a news map must not hide: the line's ends and end marks, and the story's own
    places."""
    out = [(lon, lat, 12.0) for lon, lat in _line_ends(spec)]
    out += [(pl["lon"], pl["lat"], {"station": 10.5, "town": 7.0, "point": 6.0}.get(pl.get("kind") or "town", 8.0))
            for pl in spec.get("labels") or []]
    out += [(lon, lat, 10.0) for lon, lat in spec.get("keep_points") or []]    # e.g. the far points of today's roads
    return out


def _furniture(spec: dict, v: View, w: int, h: int, strip: int) -> list[tuple[tuple, str, str]]:
    """The frame's boxes in drawing px, each with the ways a point under it gets out (the frame's inside): the title
    chip, the legend, the scale, the credit strip and the locator inset where it would go in this view."""
    out = [((0, 0, spec.get("chip_w", 0) + 30, 74 if spec.get("sub") else 58), "down", "right"),
           ((0, h - strip - 6, w, h), "up", ""),
           ((0, h - strip - 34, 190, h), "up", "right")]
    legend = spec.get("legend") or []
    if legend:
        lw0 = max(_tw(x["text"], 13.5) for x in legend) + 86
        out.append(((0, h - strip - 50 - 24 * len(legend), lw0 + 20, h - strip - 26), "up", "right"))
    if spec.get("locator"):
        lb = _locator_box(spec, v, w, h, strip, _line_px(spec["own"], v, w, h))
        if lb:
            out.append(((lb[0] - 4, lb[1] - 4, lb[2] + 4, lb[3] + 4), "down" if lb[1] < h / 2 else "up",
                        "right" if lb[0] < w / 2 else "left"))
    return out


def _under(spec: dict, v: View, w: int, h: int, strip: int) -> dict[str, float]:
    """How many px each side of the view must give (a side: the room to add there) for nothing the map must show to
    sit under the frame's boxes: per point, the shortest way out of the box it is under."""
    need = {"top": 0.0, "bottom": 0.0, "left": 0.0, "right": 0.0}
    side_of = {"up": "bottom", "down": "top", "right": "left", "left": "right"}
    boxes = _furniture(spec, v, w, h, strip)
    for lon, lat, r in _must_show(spec):
        x, y = v.P((lon, lat))
        for (x0, y0, x1, y1), *ways in boxes:
            m = r + CLEAR_PX
            if not (x0 - m < x < x1 + m and y0 - m < y < y1 + m):
                continue
            px = {"up": y - (y0 - m), "down": y1 + m - y, "right": x1 + m - x, "left": x - (x0 - m)}
            way = min((wy for wy in ways if wy), key=lambda wy: px[wy])
            need[side_of[way]] = max(need[side_of[way]], px[way])
    return need


def _clear_view(spec: dict, box: tuple, v: View, w: int, h: int, strip: int) -> View:
    """A news map's view moved and widened, a few steps at most, until the line's ends, its end marks and the story's
    places stay clear of the title chip, the legend, the scale, the credit and the locator (19-Dec-2026: the Namo
    Shakti line ended under the legend, its end label floating with no mark)."""
    pad = spec.get("pad", 0.04)
    for _step in range(12):
        need = _under(spec, v, w, h, strip)
        if not any(need.values()):
            break
        x0, y0, x1, y1 = box
        k = math.cos(math.radians((y0 + y1) / 2))
        by_height = h / max(1e-9, (y1 - y0) * (1 + 2 * pad)) <= w / max(1e-9, (x1 - x0) * k * (1 + 2 * pad))
        # px to degrees at this scale; the view is centred on the box, so the side that does not set the scale
        # moves by half of what it is given
        dy = (2 + need["top"] + need["bottom"]) / v.s * (1 if by_height else 2)
        dx = (2 + need["left"] + need["right"]) / v.s / k * (2 if by_height else 1)
        tot_y, tot_x = max(1e-9, need["top"] + need["bottom"]), max(1e-9, need["left"] + need["right"])
        box = (x0 - dx * need["left"] / tot_x, y0 - dy * need["bottom"] / tot_y,
               x1 + dx * need["right"] / tot_x, y1 + dy * need["top"] / tot_y)
        v = View(box, w, h, pad=pad)
    return v


def _locator(loc: dict, v: View, box: tuple) -> str:
    """A small map of India: every state's outline, the story's states darker, a red box where the picture is."""
    rings, hl = loc.get("rings") or [], loc.get("hl") or []
    allp = [p for r in rings for p in r]
    if not allp:
        return ""
    x0, y0 = min(p[0] for p in allp), min(p[1] for p in allp)
    x1, y1 = max(p[0] for p in allp), max(p[1] for p in allp)
    k = math.cos(math.radians((y0 + y1) / 2))
    bx0, by0, bx1, by1 = box
    pad = 6
    iw, ih = bx1 - bx0 - 2 * pad, LOC_H - 2 * pad
    s = min(iw / ((x1 - x0) * k), ih / (y1 - y0))
    ox = bx0 + pad + (iw - (x1 - x0) * k * s) / 2
    oy = by0 + pad + (ih - (y1 - y0) * s) / 2

    def P(p):
        return ox + (p[0] - x0) * k * s, oy + (y1 - p[1]) * s

    def path(rs):
        return "".join("M" + "L".join(f"{x:.1f},{y:.1f}" for x, y in (P(p) for p in r)) + "Z" for r in rs if len(r) > 2)
    out = [f'<rect x="{bx0:.1f}" y="{by0:.1f}" width="{bx1 - bx0:.1f}" height="{by1 - by0:.1f}" rx="8" fill="#fff" '
           f'fill-opacity="0.92" stroke="{C["chip_rule"]}"/>',
           f'<path d="{path(rings)}" fill="#ece6d6" stroke="#b9b09a" stroke-width="0.6" stroke-linejoin="round"/>']
    if hl:
        out.append(f'<path d="{path(hl)}" fill="#d9c7a3" stroke="#8a7a5a" stroke-width="0.8" stroke-linejoin="round"/>')
    vx0, vy0, vx1, vy1 = v.box
    (ax, ay), (bx_, by_) = P((vx0, vy1)), P((vx1, vy0))
    if bx_ - ax < 7:
        ax, bx_ = (ax + bx_) / 2 - 3.5, (ax + bx_) / 2 + 3.5
    if by_ - ay < 7:
        ay, by_ = (ay + by_) / 2 - 3.5, (ay + by_) / 2 + 3.5
    out.append(f'<rect x="{ax:.1f}" y="{ay:.1f}" width="{bx_ - ax:.1f}" height="{by_ - ay:.1f}" fill="none" '
               f'stroke="#fff" stroke-width="4"/><rect x="{ax:.1f}" y="{ay:.1f}" width="{bx_ - ax:.1f}" '
               f'height="{by_ - ay:.1f}" fill="none" stroke="#c2410c" stroke-width="2.2"/>')
    if loc.get("name"):
        out.append(f'<text x="{(bx0 + bx1) / 2:.1f}" y="{by1 - 6:.1f}" text-anchor="middle" font-size="11.5" '
                   f'font-weight="700" letter-spacing="0.6" fill="{C["ink"]}">{esc(loc["name"].upper())}</text>')
    return "".join(out)


# ------------------------------------------------------------------------------------------------ specs
_PARTS: dict = {}     # card id -> (rounded parts, their boxes): a corridor's packages are each other's neighbours


def _parts_of_card(cards: dict, pid) -> tuple[list, list]:
    if pid not in _PARTS:
        og = _round(parts_of((cards.get(f"projects/{pid}.json") or {}).get("geometry")))
        _PARTS[pid] = (og, [(min(x for x, _ in q), min(y for _, y in q), max(x for x, _ in q), max(y for _, y in q))
                            for q in og])
    return _PARTS[pid]


def _round(parts: list[list]) -> list[list]:
    return [[[round(x, 5), round(y, 5)] for x, y in p] for p in parts]


def _clip_title(s: str, n: int = 64) -> str:
    s = " ".join((s or "").split())
    return s if len(s) <= n else s[: n - 1].rsplit(" ", 1)[0].rstrip(" ,–-(") + "…"


_NOT_PLACE = re.compile(r"(?i)\b(?:\d+\s*/?\s*\d*\s*l|\d+[- ]?lan(?:e|ing)|(?:two|four|six|eight)[- ]?lan(?:e|ing)|"
                        r"lan(?:e|ing)|widening|upgradation|strengthening|rehabilitation|construction|improvement|"
                        r"section|stretch|road|bypass|of|and|the|from|to|km|ch|nh|near|at|pkg|package|phase)\b|\d+")


def _norm(s: str) -> str:
    return re.sub(r"[^a-z]", "", _NOT_PLACE.sub(" ", s or "").lower())


def _end_places(spec: dict, ctx) -> dict[int, str]:
    """{end number: place name} for ends with no chainage label: a place the package's name gives ('Bedma',
    'Dahikonda') within 8 km of that end, the nearer end first."""
    toks = [_norm(t) for t in spec.get("end_places") or []]
    toks = [t for t in toks if len(t) >= 3]
    ends = spec.get("ends") or []
    if len(toks) < 2 or not ends or all(e.get("label") for e in ends):
        return {}
    found = []
    for n, e in enumerate(ends):
        if e.get("label"):
            continue
        box = _grow((e["lon"], e["lat"], e["lon"], e["lat"]), 8)
        for nm, _rank, x0, y0, _loc in ctx.places_in(box):
            k = _norm(nm)
            for t in toks:
                if k == t or (len(t) >= 5 and len(k) >= 5 and (k.startswith(t) or t.startswith(k)
                                                               or skeleton(k) == skeleton(t))):
                    found.append((_km((e["lon"], e["lat"]), (x0, y0)), n, t, nm))
    out, used = {}, set()
    for _d, n, t, nm in sorted(found):
        if n not in out and t not in used:
            out[n] = nm
            used.add(t)
    return out


def short_name(name: str) -> str:
    """A package's name without its chainage and brackets: 'Bedma-Dahikonda' -> 'Bedma – Dahikonda'."""
    s = re.split(r"\s*[\[(]|\s+from\s+(?:km|ch)|\s+(?:km|ch)\.?\s*\d", name or "", maxsplit=1, flags=re.I)[0]
    s = re.sub(r"(?<=[a-z])\s*-\s*(?=[A-Z])", " – ", s)
    return _clip_title(s.strip(" ,-–"))


def highway_spec(card: dict, corridor: dict | None, cards: dict[str, dict]) -> dict | None:
    """A highway package's picture: its route (or approximate line) strong, its corridor's other packages paler,
    its chainage ends and km marks when they can be placed truthfully."""
    geom = card.get("geometry")
    approx = traced = False
    if not parts_of(geom):
        ra = card.get("route_approx") or {}
        geom = ra.get("geometry")
        traced = bool(ra.get("traced"))      # traced where the road runs (route_traces.py): drawn solid
        approx = not traced
    parts = _round(parts_of(geom))
    if not parts:
        return None
    facts = card.get("facts") or {}
    nhs = [f"NH {n}" for n in facts.get("nh_numbers") or ([facts["nh"]] if facts.get("nh") else [])]
    cor = card.get("corridor") or {}
    km_from, km_to = cor.get("km_from"), cor.get("km_to")
    if km_from is None or km_to is None:
        ce = chainage_ends(card.get("name") or "")
        km_from, km_to = ce if ce else (None, None)
    label = cor.get("package_label")
    if cor.get("name") and label:
        title = _clip_title(f'{cor["name"]} · {label}')
    else:
        nm = short_name(card.get("name") or card.get("package_name") or "")
        title = _clip_title((f"{nhs[0]} · " if nhs and nhs[0].replace(" ", "").lower() not in nm.replace(" ", "").replace("-", "").lower() else "") + nm)
    sub_bits = []
    if km_from is not None and km_to is not None:
        sub_bits.append(f"{fmt_km(min(km_from, km_to))} – {fmt_km(max(km_from, km_to)).replace('km ', '')}")
    if facts.get("length_km"):
        sub_bits.append(f'{facts["length_km"]:g} km')
    if approx:
        sub_bits.append("approximate line")
    # the corridor's other packages, and the neighbours that tell which end is which
    others, prev_g, next_g = [], None, None
    if corridor and not approx:
        xs = [c[0] for part in parts for c in part]
        ys = [c[1] for part in parts for c in part]
        near_box = _grow((min(xs), min(ys), max(xs), max(ys)),
                         5 + 0.4 * _km((min(xs), min(ys)), (max(xs), max(ys))))
        for p in corridor.get("packages") or []:
            if p.get("id") == card.get("id"):
                continue
            og, boxes = _parts_of_card(cards, p.get("id"))
            # only what the picture can show: the parts that come near this package
            others += [q for q, b in zip(og, boxes) if b[0] <= near_box[2] and b[2] >= near_box[0]
                       and b[1] <= near_box[3] and b[3] >= near_box[1]]
            if km_from is not None and p.get("chain") == cor.get("chain_ref") and og:
                if p.get("km_to") is not None and abs(p["km_to"] - km_from) <= 0.6:
                    prev_g = og
                if p.get("km_from") is not None and abs(p["km_from"] - km_to) <= 0.6:
                    next_g = og
    ends, ticks = [], []
    ee = extreme_ends(parts)
    start = None
    if ee and km_from is not None and km_to is not None and not approx:
        def near(g, p):
            return min(_km(p, q) for part in g for q in part[:: max(1, len(part) // 200)] + [part[-1]])
        votes = []
        for g, is_prev in ((prev_g, True), (next_g, False)):
            if not g:
                continue
            d0, d1 = near(g, ee[0]), near(g, ee[1])
            if min(d0, d1) <= 1.5 and abs(d0 - d1) > 1.0:
                closer = ee[0] if d0 < d1 else ee[1]
                other = ee[1] if closer == ee[0] else ee[0]
                votes.append(closer if is_prev else other)
        if votes and all(x == votes[0] for x in votes):
            start = votes[0]
    if ee:
        line = chained(parts, start or ee[0])
        for e, km in ((ee[0], None), (ee[1], None)):
            if start is not None:
                km = km_from if e == start else km_to
            ang = None
            for part in parts:    # the direction at the end, from the piece that ends there
                if tuple(part[0]) == e or tuple(part[-1]) == e:
                    q, ang = point_along(part if tuple(part[0]) == e else part[::-1], 0.05)
                    break
            ends.append({"lon": e[0], "lat": e[1], "ang": ang, "label": fmt_km(km) if km is not None else None})
        drawn = length_km([line]) if line else 0
        span = abs(km_to - km_from) if km_from is not None else 0
        if start is not None and line and span and 0.85 <= drawn / span <= 1.18:
            step = next((s for s in (1, 2, 5, 10, 20, 50, 100) if span / s <= 8), 100)
            first = math.floor(min(km_from, km_to) / step + 1) * step
            kk = first
            while kk < max(km_from, km_to) - step * 0.3:
                frac = abs(kk - km_from) / span
                p, ang = point_along(line, frac * drawn)
                if p:
                    ticks.append({"lon": round(p[0], 5), "lat": round(p[1], 5), "ang": round(ang, 3), "label": fmt_km(kk)})
                kk += step
    legend = []
    if others:
        legend = [{"colour": HW, "text": "This package"},
                  {"colour": HW, "opacity": 0.45, "width": 5, "text": "Other packages of the road"}]
    if approx:
        legend = [{"colour": HW, "dash": True, "text": "Approximate line, not the alignment"}]
    if traced:
        legend = [{"colour": HW, "text": "Traced along the road between the places its record names"}]
    states = (card.get("plain") or {}).get("where", {}).get("states") or card.get("states") or []
    src = "route: NHAI Data Lake" if not approx else "approximate line: ours"
    if traced:
        src = ("line: traced by us along NHAI's NH network map" if (card.get("route_approx") or {}).get("method")
               == "nh_network" else "line: traced by us along OpenStreetMap's road")
    if (card.get("source") or {}).get("key") == "state_expressways":
        sgi = (card.get("sx") or {}).get("geometry_info") or {}
        src = ("line: the expressway as OpenStreetMap maps it, cut at the package's published chainage"
               if sgi.get("method") == "parent_cut" else "route: OpenStreetMap" if not approx
               else "approximate line: ours")
    places = [x for x in re.split(r"\s+[–-]\s+|(?<=[a-z])-(?=[A-Z])", short_name(card.get("name") or "")) if x]
    return {"kind": "road", "id": card["id"], "title": title, "sub": " · ".join(sub_bits) or None, "colour": HW,
            "own": [{"c": p, "dash": approx} for p in parts], "others": others, "ends": ends, "ticks": ticks,
            "end_places": places[:4] if len(places) >= 2 else [],
            "own_nh": nhs, "lang": lang_for(states), "credit": src, "legend": legend,
            "chip_w": max(_tw(title, 16, True), _tw(" · ".join(sub_bits), 13)) + 44}


def corridor_spec(card: dict, cards: dict[str, dict]) -> dict | None:
    """A corridor's picture: each of its drawn packages in one of two shades, numbered."""
    own, n = [], 0
    for p in sorted(card.get("packages") or [], key=lambda p: (p.get("order") is None, p.get("order") or 0)):
        oc = cards.get(f'projects/{p.get("id")}.json')
        g = _round(parts_of((oc or {}).get("geometry")))
        if not g:
            continue
        n += 1
        lab = p.get("package_label") or ""
        m = re.search(r"(\d+[A-Z]?)\s*$", lab)
        short = ("P" + m.group(1).lstrip("0")) if m else None
        for i, part in enumerate(g):
            own.append({"c": part, "colour": HW if n % 2 else HW_ALT, "label": short if i == 0 else None})
    if not own:
        own = [{"c": p} for p in _round(parts_of(card.get("geometry")))]
    if not own:
        return None
    if sum(len(o["c"]) for o in own) > 6000:     # a long road: fewer points (the picture is ~1000 px wide)
        from .picture_context import simplify
        for o in own:
            o["c"] = [[round(x, 5), round(y, 5)] for x, y in simplify([tuple(c) for c in o["c"]], 60.0)]
    nh = [f"NH {x}" for x in card.get("nh") or []]
    ru = card.get("rollup") or {}
    sub = " · ".join(x for x in (f'{ru.get("length_km"):.0f} km' if ru.get("length_km") else None,
                                 f'{ru.get("packages")} packages' if ru.get("packages") else None) if x)
    title = _clip_title(card.get("name") or "")
    legend = [{"colours": [HW, HW_ALT], "text": f"Its {n} drawn packages, one shade and the next"}] if n > 1 else []
    return {"kind": "road", "id": card["id"], "title": title, "sub": sub or None, "colour": HW, "own": own,
            "others": [], "ends": [], "ticks": [], "own_nh": nh, "lang": lang_for(card.get("states") or []),
            "credit": "route: NHAI Data Lake", "legend": legend,
            "chip_w": max(_tw(title, 16, True), _tw(sub, 13)) + 44}


def card_route(card: dict):
    """The line the export traced for a rail card (route_traces.py; geometry_info method "osm_route") as a
    rail_route.Route, so its picture draws the same line as its map; None for any other card."""
    gi = card.get("geometry_info") or {}
    if gi.get("method") != "osm_route" or not parts_of(card.get("geometry")):
        return None
    from .rail_route import Route
    parts = parts_of(card.get("geometry"))
    along = [s for s in gi.get("along") or [] if s.get("lon") is not None]
    ends = tuple(s["name"] for s in along if s.get("end"))
    return Route(coords=parts[0] if len(parts) == 1 else parts, km=round(gi.get("km") or length_km(parts), 1),
                 stations=along, ends=ends, share_new=0.0)


def rail_spec(card: dict, route) -> dict | None:
    """A rail project's picture: along the railway (rail_route.Route) with its stations; with no line traced, its
    end stations alone (never a straight line between them: owner, 20-Dec-2026)."""
    facts = card.get("facts") or {}
    title = _clip_title(card.get("name") or "")
    sub_bits = [((facts.get("kind_label") or "").strip() or None)]
    gi = card.get("geometry_info") or {}
    if not route and gi.get("method") == "ends":
        ends = [e for e in gi.get("ends") or [] if e.get("lon") is not None and e.get("name")]
        if len(ends) < 2:
            return None
        stations = [{"name": e["name"], "lon": e["lon"], "lat": e["lat"], "end": True} for e in ends]
        if facts.get("length_km"):
            sub_bits.append(f'{facts["length_km"]:g} km published')
        sub = " · ".join(x for x in sub_bits if x)
        return {"kind": "rail", "id": card["id"], "title": title, "sub": sub or None, "colour": RAIL, "own": [],
                "focus": [[e["lon"], e["lat"]] for e in ends], "others": [], "stations": stations, "own_nh": [],
                "lang": lang_for(card.get("states") or []), "credit": "end stations: OpenStreetMap / GeoNames",
                "legend": [{"colour": RAIL, "dot": True, "text": "End stations only: the line is not traced"}],
                "chip_w": max(_tw(title, 16, True), _tw(sub, 13)) + 44}
    if route:
        lines = route.coords if route.coords and isinstance(route.coords[0][0], (list, tuple)) else [route.coords]
        own = [{"c": c} for c in lines]
        stations = route.stations
        sub_bits.append(f"{route.km:g} km along the railway")
        legend = []
        credit = "line and stations: OpenStreetMap"
    else:
        parts = _round(parts_of(card.get("geometry")))
        if not parts:
            return None
        own = [{"c": p, "dash": True} for p in parts]
        names = [s.get("name") for s in (card.get("geometry_info") or {}).get("stations") or []]
        stations = []
        coords = parts[0]
        if len(names) == len(coords):
            stations = [{"name": nm, "lon": c[0], "lat": c[1], "end": i in (0, len(coords) - 1)}
                        for i, (nm, c) in enumerate(zip(names, coords))]
        legend = [{"colour": RAIL, "dash": True, "text": "Straight line between the end stations, not the alignment"}]
        credit = "end stations: GeoNames (CC BY 4.0)"
    if facts.get("length_km"):
        sub_bits.append(f'{facts["length_km"]:g} km published')
    sub = " · ".join(x for x in sub_bits if x)
    return {"kind": "rail", "id": card["id"], "title": title, "sub": sub or None, "colour": RAIL, "own": own,
            "others": [], "stations": stations, "own_nh": [], "lang": lang_for(card.get("states") or []),
            "credit": credit, "legend": legend, "chip_w": max(_tw(title, 16, True), _tw(sub, 13)) + 44}


# ------------------------------------------------------------------------------------------------ in the export
CACHE_DIR = S2.CACHE_DIR


def _key(spec_or_inputs, ctx_key: str) -> str:
    raw = json.dumps([STYLE, ctx_key, spec_or_inputs], sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:32]


def image_size(data: bytes) -> tuple[int, int]:
    """width and height of an encoded picture (WebP or PNG)"""
    import io
    from PIL import Image
    with Image.open(io.BytesIO(data)) as im:
        return im.size


def render_webp(svg: str, dest: Path) -> bool:
    """The SVG as a lossy WebP (corridor_pictures.svg_to_png at full colour, then Pillow), or False when the machine
    has no renderer. The metro pictures keep their PNG (corridor_style2.to_png)."""
    import tempfile
    from PIL import Image
    from .corridor_pictures import svg_to_png
    with tempfile.TemporaryDirectory() as td:
        png = Path(td) / "p.png"
        if not svg_to_png(svg, png):
            return False
        with Image.open(png) as im:
            im.convert("RGB").save(dest, "WEBP", **WEBP)
    return True


def _ctx_key(path: Path | None = None) -> str | None:
    """The national context's identity without loading it: a digest of the file (a copy of the same file, made on
    another machine or moved, keeps every cached picture)."""
    from . import picture_context as PC
    p = Path(path or PC.OUT)
    if not p.exists():
        return None
    return hashlib.sha256(p.read_bytes()).hexdigest()[:24]


# The drawing processes, by memory (19 December 2026: 8 forked workers under a 5.9 GB export ran the 14 GB server out
# of memory). With the parent's objects frozen out of the collector (gc.freeze in attach), a worker writes only what it
# builds and the pages of the context it reads: measured on a 2.9 GB parent, 4 workers, real cards, 380-540 MB a
# worker for a few dozen pictures each, 850 MB at the most over two thousand (every object of the context touched and
# every grid layer built: 384 MB). Without the freeze each worker copied 1.5-1.7 GB of the 2.9 GB, about half the parent.
WORKER_MB = 1536     # one worker: the most measured (850 MB) with headroom
PARENT_MB = 2048     # left free for the export itself while the workers draw (it pickles the cards it sends them)


def _mem_available_mb(path: str = "/proc/meminfo") -> int | None:
    """MemAvailable in MB, or None where there is no /proc/meminfo (not Linux)"""
    try:
        with open(path, encoding="ascii") as f:
            for line in f:
                if line.startswith("MemAvailable:"):
                    return int(line.split()[1]) // 1024
    except (OSError, ValueError, IndexError):
        return None
    return None


def _pool_size(workers: int, jobs: int, available_mb: int | None) -> int:
    """How many processes draw `jobs` pictures: one per 20 pictures, at most `workers` and 8, and as many as
    `available_mb` holds after the parent's share; 1 (in the parent, one after another) when fewer than 2 fit.
    Unknown memory (not Linux): by the count alone."""
    procs = max(1, min(workers, 8, jobs // 20 or 1))
    if available_mb is not None:
        procs = min(procs, (available_mb - PARENT_MB) // WORKER_MB)
    return procs if procs >= 2 else 1


def attach(files: dict, *, context_path: Path | None = None, workers: int = 12, only: set[str] | None = None,
           log=print) -> dict:
    """The export step: a picture for every highway package, corridor and rail card in `files` that can be drawn.
    Adds files[<card path>.webp] = WebP bytes and card["picture"] = {path, w, h, basis}. Returns counts."""
    import time
    from concurrent.futures import ThreadPoolExecutor
    from . import picture_context as PC
    t0 = time.monotonic()
    ctx_key = _ctx_key(context_path)
    stats = {"highway": 0, "corridor": 0, "rail": 0, "rail_routed": 0, "cached": 0, "drawn": 0, "failed": 0,
             "no_route": 0, "no_context": 0}
    if not ctx_key:
        log("pictures: no national context (tracker pictures context <extract>): none drawn")
        return stats
    ctx = None

    def context():
        nonlocal ctx
        if ctx is None:
            ctx = PC.load(context_path)
        return ctx

    corridors = {c["id"]: c for rel, c in files.items() if rel.startswith("projects/corridor-") and isinstance(c, dict)}
    _PARTS.clear()
    jobs = []   # (card, png rel, basis, key, spec | None, rail inputs)
    for rel, card in list(files.items()):
        if not isinstance(card, dict) or not rel.endswith(".json"):
            continue
        if rel.startswith("projects/"):
            pid = rel[len("projects/"):-5]
            if only and pid not in only:
                continue
            if card.get("type") == "corridor":
                spec = corridor_spec(card, files)
                basis = "nhai"
            else:
                cid = (card.get("corridor") or {}).get("id")
                spec = highway_spec(card, corridors.get(cid), files)
                basis = "approximate" if spec and spec["own"][0].get("dash") else "nhai"
            if not spec:
                stats["no_route"] += 1
                continue
            jobs.append((card, f"projects/{pid}{EXT}", basis, _key(spec, ctx_key), spec))
        elif rel.startswith("rail/projects/"):
            pid = rel[len("rail/projects/"):-5]
            if only and pid not in only:
                continue
            inputs = {k: card.get(k) for k in ("name", "geometry", "states")}
            inputs["facts"] = {k: (card.get("facts") or {}).get(k) for k in ("kind", "kind_label", "length_km")}
            gi = card.get("geometry_info") or {}
            inputs["stations"] = [s.get("name") for s in gi.get("stations") or []]
            inputs["traced"] = [gi.get("method"), gi.get("along"), gi.get("ends")]
            jobs.append((card, f"rail/projects/{pid}{EXT}", None, _key(inputs, ctx_key), None))
    todo = []
    for card, pic_rel, basis, key, spec in jobs:
        cached = CACHE_DIR / f"{key}{EXT}"
        meta = CACHE_DIR / f"{key}.json"
        if cached.exists() and meta.exists():
            m = json.loads(meta.read_text(encoding="utf-8"))
            if m.get("basis") is None:      # a rail project nothing could be drawn for
                stats["no_route"] += 1
                continue
            _use(files, card, pic_rel, cached.read_bytes(), m["basis"], stats)
            stats["cached"] += 1
        elif meta.exists() and json.loads(meta.read_text(encoding="utf-8")).get("basis") is None:
            stats["no_route"] += 1
        else:
            todo.append((card, pic_rel, basis, key, spec))
    if todo:
        CACHE_DIR.mkdir(parents=True, exist_ok=True)
        global _CTX, _NET
        _CTX = context()
        if any(spec is None and not card_route(card) and (card.get("geometry_info") or {}).get("method") != "ends"
               for card, *_x, spec in todo):
            from . import rail_route as RR
            _NET = RR.Network(_CTX)
        # 1. draw: SVGs to disk, in forked processes that share the context loaded above (a few minutes for every
        #    picture of the country, seconds for a day's changes)
        work = [(card, key, spec) for card, _rel, _b, key, spec in todo]
        results: dict[str, tuple] = {}
        available = _mem_available_mb()
        procs = _pool_size(workers, len(work), available)
        log(f"pictures: drawing {len(work)} in {procs} process{'es' if procs > 1 else ''} "
            f"(MemAvailable {f'{available} MB' if available is not None else 'unknown'})")
        if procs > 1:
            import gc
            import multiprocessing as mp
            from concurrent.futures import ProcessPoolExecutor
            # the workers share the parent's pages until one side writes to them: a collection that walks the
            # parent's objects writes to every one, and each worker would copy the whole export (the freeze keeps
            # the collector, in the workers and in the parent, off everything made before the fork)
            gc.collect()
            gc.freeze()
            try:
                with ProcessPoolExecutor(max_workers=procs, mp_context=mp.get_context("fork")) as pp:
                    for n, res in enumerate(pp.map(_draw_job, work, chunksize=8)):
                        results[res[0]] = res
                        if n and n % 500 == 0:
                            log(f"pictures: {n} of {len(work)} drawn, {time.monotonic() - t0:.0f} s")
            finally:
                gc.unfreeze()
        else:
            for job in work:
                res = _draw_job(job)
                results[res[0]] = res
        _CTX = _NET = None
        # 2. render: each SVG to a WebP (headless renderers, in threads)

        def render(key):
            svg_path = CACHE_DIR / f"{key}.svg"
            ok = render_webp(svg_path.read_text(encoding="utf-8"), CACHE_DIR / f"{key}{EXT}")
            svg_path.unlink(missing_ok=True)
            return ok
        todo_img = []
        for card, pic_rel, basis, key, spec in todo:
            _k, got_basis, state, msg = results[key]
            if msg:
                log(f"pictures: {card.get('id')}: {msg}")
            if state == "none":
                (CACHE_DIR / f"{key}.json").write_text(json.dumps({"basis": None}), encoding="utf-8")
                stats["no_route"] += 1
            elif state == "failed":
                stats["failed"] += 1
            else:
                todo_img.append((card, pic_rel, got_basis or basis, key))
        with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
            done = list(pool.map(render, [t[3] for t in todo_img]))
        for ok, (card, pic_rel, basis, key) in zip(done, todo_img):
            if not ok:
                stats["failed"] += 1
                continue
            (CACHE_DIR / f"{key}.json").write_text(json.dumps({"basis": basis}), encoding="utf-8")
            _use(files, card, pic_rel, (CACHE_DIR / f"{key}{EXT}").read_bytes(), basis, stats)
            stats["drawn"] += 1
    log(f"pictures: {stats} in {time.monotonic() - t0:.1f} s")
    return stats


_CTX = None    # the national context and the railway graph while attach() draws (forked workers share them)
_NET = None


def _draw_job(job) -> tuple:
    """(key, basis, "ok" | "none" | "failed", message): one picture's SVG written to the cache folder. A rail card
    comes without a spec: it is routed here first."""
    card, key, spec = job
    basis = None
    try:
        if spec is None:
            from . import rail_route as RR
            route = card_route(card)
            gi = card.get("geometry_info") or {}
            if route is None and gi.get("method") not in ("ends",) and _NET is not None:
                try:
                    route = RR.route_card(_NET, card)
                except Exception:   # noqa: BLE001 (one odd project must not stop the export)
                    route = None
            spec = rail_spec(card, route)
            if not spec:
                return key, None, "none", None
            basis = "osm_rail" if route else "ends" if not spec["own"] else "straight"
        svg, _w, _h = picture(spec, _CTX)
        (CACHE_DIR / f"{key}.svg").write_text(svg, encoding="utf-8")
        return key, basis, "ok", None
    except Exception as exc:   # noqa: BLE001
        return key, basis, "failed", f"not drawn ({exc})"


def _use(files: dict, card: dict, pic_rel: str, data: bytes, basis: str, stats: dict) -> None:
    w, h = image_size(data)
    files[pic_rel] = data
    card["picture"] = {"path": pic_rel, "w": w, "h": h, "basis": basis}
    kind = "rail" if pic_rel.startswith("rail/") else "corridor" if card.get("type") == "corridor" else "highway"
    stats[kind] += 1
    stats["rail_routed"] += basis == "osm_rail"


def check(out_dir) -> list[str]:
    """Contract 2.44: every picture belongs to a card, and a card's picture is where it says, at the size it says."""
    out_dir = Path(out_dir)
    errs = []
    for folder in ("projects", "rail/projects"):
        d = out_dir / folder
        if not d.exists():
            continue
        pics = sorted(d.glob(f"*{EXT}"))
        orphans = [p.name for p in pics if not p.with_suffix(".json").exists()]
        if orphans:
            errs.append(f"{folder}: {len(orphans)} pictures without a card, e.g. {orphans[:3]}")
        for p in pics[:: max(1, len(pics) // 60)]:
            card = p.with_suffix(".json")
            if not card.exists():
                continue
            pic = json.loads(card.read_text(encoding="utf-8")).get("picture") or {}
            if pic.get("path") != f"{folder}/{p.name}":
                errs.append(f"{folder}/{card.name}: picture {pic.get('path')!r}, file {p.name}")
            elif (pic.get("w"), pic.get("h")) != image_size(p.read_bytes()):
                errs.append(f"{folder}/{p.name}: size differs from the card's")
    return errs
