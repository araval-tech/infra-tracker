"""The traced map of a rail or road news story (owner, 19-Dec-2026: "Maps are bad" -> "I would prefer traced maps" ->
"Like with metro guy"), in the style of the metro stories' maps (style v2, route_pictures.picture over the national
OpenStreetMap context):

  - the story's road or railway where it runs (news_trace.py: the project's own line, the OpenStreetMap road or
    railway between the places the record names, or a line we traced from an official document, dashed), in the
    stories' orange; never a straight line between two ends;
  - the story's own places named first and largest, the road's number beside it, a small map of India with the
    picture's box and the state's name in a corner, the states' boundaries and names where two meet;
  - map only, drawn 600 px wide and shown at 1.5 times (900-960 px), so that it reads at a phone's width;
  - a share card for the link previews (1200 x 630): the same traced map beside the story's facts.

plan() works out what to draw (and says why when a line is not drawn); story_pictures() draws it. A story's stored
map (news_stories.map) may carry, besides the older keys (contract "news 2.3", docs/data-contract.md; news 2.4 adds
the site's live map of the same plan, live_map()):
  trace   {points [[lon, lat] ...], source, basis, url?, km?, kind "document" | "osm_road" | "osm_rail"}
  route   {kind road | rail, ref "NH 227A", ends [{name, lon?, lat?}], km, centre {name, lon, lat}?}
  places  [{name, lon, lat, kind town | station | point, sub?}]   places to name (their points given)
  today   [{label, colour, lines [[[lon, lat] ...] ...]}]   roads people use today between the places (traced
          from OpenStreetMap or our project lines), drawn thinner in their own colour with a legend line each
  title, sub, caption, legend, credit
Map data © OpenStreetMap contributors (ODbL); GeoNames (CC BY 4.0).
"""
from __future__ import annotations

import hashlib
import math
import re
from pathlib import Path

from . import news_geocode as G
from . import news_trace as T

STORY = "#c2410c"        # the stories' own orange (corridor_style2.STORY)
TODAY = "#2f5d9e"         # roads people use today, for comparison (blue)
OTHERS = "#7f8a86"       # the road's other packages: grey, as the metro maps' running lines
DRAW = {"portrait": (600, 750), "square": (640, 600)}
SHOW = 1.5               # drawn at 600 px, shown at 900: type a phone can read
SHARE = (1200, 630)
SHARE_MAP = (520, 420)   # drawing px of the share card's map (shown at 780 x 630)
NEAR_KM = 6.0            # a named place this close to the line is the story's (a city: CITY_KM)
CITY_KM = 20.0
_NOT_NAME = re.compile(r"(?i)\b(?:km|ch|chainage|design|existing|lane|lanes|package|pkg|phase|section|nh|road|highway|"
                       r"expressway|corridor|construction|widening|upgradation|rehabilitation|improvement|balance|"
                       r"work|works|paved|shoulder|shoulders|access|controlled|configuration|length|the|state|mode|"
                       r"epc|ham|bot|of|connector|line|station|yard|yards|junction|border|upto|up to)\b")


# ------------------------------------------------------------------------------------------------ names
def _clean_name(s: str) -> str | None:
    """A place's name out of a record's words: 'End of Falakata Bypass' -> 'Falakata', 'Dhulawat (HORC station)'
    stays (the geocoder tries the bracket too); chainages, numbers and road words -> None."""
    s = re.sub(r"(?i)\b(?:start|end|beginning)\s+of\s+(?:the\s+)?", "", str(s or ""))
    s = re.sub(r"(?i)\s+(?:bypass|section|town|village|city|upto|up to|till)\b.*$", "", s)
    s = re.sub(r"(?i)^\s*(?:near|at)\s+", "", s).strip(" .,;:-–")
    core = re.sub(r"\(.*?\)", "", s).strip()
    if not core or re.search(r"\d|/", core) or len(core.split()) > 4 or len(core) < 3:
        return None
    if _NOT_NAME.sub("", core).strip(" -–") != core.strip(" -–"):
        return None
    return s


_PAIR_PATTERNS = (
    re.compile(r"(?i)\bfrom\s+(.+?)\s+to\s+(.+?)(?=\s*\(|,|\s+(?:of|on|in|for|under|section|includ)\b|[.;]|$)"),
    re.compile(r"(?i)\bnear\s+(.+?)\s+to\s+(.+?)(?=\s+(?:in|of|on)\b|[.,;(]|$)"),
    re.compile(r"\(([A-Z][\w ]+?)\s+to\s+([A-Z][\w ]+?)\)"),
    re.compile(r"(?i)\bof\s+([A-Z][\w ]+?)\s+to\s+([A-Z][\w ]+?)\s+section\b"),
)
_CHAIN = re.compile(r"(\b[A-Z][\w.]*(?:\s+[A-Z][\w.]*){0,3}(?:\s*[-–]\s*[A-Z][\w.]*(?:\s+[A-Z][\w.]*){0,3})+)")


def stretch_sections(text: str, chains: bool = True) -> list[list[str]]:
    """The stretches a record's text names, each [first place, ..., last place], cleaned: 'Hatibena - Badakumari
    Section from Km 146.50 ...' -> [['Hatibena', 'Badakumari']]; '... from TN/AP Border (...) to Puttur (...) & ...
    from Mallavaram to Renigunta' -> [['Puttur'], ['Mallavaram', 'Renigunta']] (a border is no place);
    'Pacharal-Mandangad-Mhapral-Rajewadi' -> one section of four."""
    text = str(text or "")
    out: list[list[str]] = []
    for rx in _PAIR_PATTERNS:
        for m in rx.finditer(text):
            sec = []
            for g in (m.group(1), m.group(2)):    # "from A-B-C upto ..." names a chain of places
                parts = re.split(r"(?<=[a-z])\s*[-–]\s*(?=[A-Z])", g)
                sec += [n for n in (_clean_name(x) for x in parts) if n]
            if sec and sec not in out:
                out.append(sec)
    if not out and chains:
        flat = re.sub(r"(?i)\b(?:start|end|beginning)\s+of\s+", "", re.sub(r"[()]", ", ", text))
        for m in _CHAIN.finditer(flat):
            parts = [_clean_name(p) for p in re.split(r"\s*[-–]\s*", m.group(1))]
            sec = [p for p in parts if p]
            if len(sec) >= 2 and sec not in out:
                out.append(sec)
    return out


def story_sections(ctx, story: dict) -> list[list[str]]:
    """The stretches the story's own records name: its stored map, its projects' names, its tender's title."""
    m = story.get("map") or {}
    secs: list[list[str]] = []
    r = m.get("route") or {}
    if r.get("ends"):     # a route stored with the story names its stretch: nothing else is guessed
        return [[e["name"] for e in r["ends"] if e.get("name")]]
    if m.get("places") or m.get("trace"):
        return []
    for s in m.get("segments") or []:
        if s.get("a") and s.get("b"):
            secs.append([s["a"], s["b"]])
    kinds = {p.get("kind") for p in story.get("projects") or []}
    for p in story.get("projects") or []:
        # a corridor's name ("Dalkhola - Islampur - Shiliguri - Salsalabari") names its far ends, not the story's
        # package's: only when the story has no package
        if p.get("kind") in ("highway", "rail") or (p.get("kind") == "corridor" and "highway" not in kinds):
            c = ctx.card(p["kind"], p["id"]) or {}
            for txt in (c.get("name"), c.get("package_name"), c.get("description")):
                for sec in stretch_sections(txt or ""):
                    if sec not in secs:
                        secs.append(sec)
    title = (story.get("tender") or {}).get("title")
    for sec in stretch_sections(title or "", chains=False):   # a tender's "A–B" names a power line as often
        if sec not in secs:
            secs.append(sec)
    return secs


# ------------------------------------------------------------------------------------------------ places
def find_places(ctx, pc, names: list[str], states: list[str], *, near: list | None = None,
                log=print) -> dict[str, dict | None]:
    """{name: {lon, lat, matched, how, rank} or None}: our GeoNames places, then the national context's towns,
    villages and stations, inside the story's states (news_geocode.in_states). A name several places carry is
    taken only when one of them lies near the story's line (`near`), or they are one place; a spelling variant
    (Sikriganj / Sikariganj) only when it is a town, or near the line."""
    from .news_preview import _states_area
    from .route_pictures import same_spelling
    shapes = G.state_shapes(Path(ctx.root), states or None)
    area = _states_area(str(ctx.root), states or []) if states else None
    if area is None and near:
        xs, ys = [p[0] for p in near], [p[1] for p in near]
        area = (min(ys) - 0.5, min(xs) - 0.5, max(ys) + 0.5, max(xs) + 0.5)
    if area is None:
        return {n: None for n in names}
    own = [p for p in G.own_points(Path(ctx.root)) if p["kind"] == "place" and G._in(area, p["lat"], p["lon"])
           and G.in_states(shapes, p["lat"], p["lon"])]
    idx = G.context_points(pc, area) if pc is not None else {}

    def dist(c):
        return T.nearest_on_line(near, (c["lon"], c["lat"]))[0] if near and len(near) > 1 else math.inf

    def tol(c):
        return CITY_KM if c.get("rank") == 0 else NEAR_KM
    out: dict[str, dict | None] = {}
    for nm in names:
        found = None
        for v in G.variants(nm):
            cands = [{"name": p["name"], "lon": p["lon"], "lat": p["lat"], "rank": 1, "how": "GeoNames"}
                     for p in own if G.norm(p["name"]) == v]
            cands += [{**c, "how": G.CONTEXT_HOW} for c in idx.get(v) or [] if G.in_states(shapes, c["lat"], c["lon"])]
            if not cands:
                continue
            if near:
                ok = [c for c in cands if dist(c) <= tol(c)]
                if ok:
                    found = min(ok, key=dist)
                    break
            pick = G.context_pick([{**c, "kind": c.get("kind") or "place"} for c in cands])
            if pick:
                found = pick
                break
        if found is None:   # a spelling variant: a town, or a place near the line
            key = G.norm(nm)
            fuzzy = [{**c, "how": G.CONTEXT_HOW} for k, cs in idx.items() if same_spelling(key, k) for c in cs
                     if G.in_states(shapes, c["lat"], c["lon"])]
            fuzzy = [c for c in fuzzy if (near and dist(c) <= NEAR_KM) or (not near and c["rank"] <= 1)]
            if len({(round(c["lon"], 2), round(c["lat"], 2)) for c in fuzzy}) == 1:
                found = fuzzy[0]
        out[nm] = ({"lon": round(found["lon"], 5), "lat": round(found["lat"], 5), "matched": found["name"],
                    "how": found["how"], "rank": found.get("rank", 1)} if found else None)
        if found is None:
            log(f"news map {nm!r}: not found in the story's states")
    return out


# ------------------------------------------------------------------------------------------------ the plan
def _stated_km(ctx, story: dict) -> float | None:
    m = story.get("map") or {}
    for v in ((m.get("route") or {}).get("km"), (m.get("trace") or {}).get("km")):
        if v:
            return float(v)
    for p in story.get("projects") or []:
        if p.get("kind") in ("highway", "rail"):
            v = ((ctx.card(p["kind"], p["id"]) or {}).get("facts") or {}).get("length_km")
            if v:
                return float(v)
    for it in (story.get("facts") or {}).get("items") or []:
        if it.get("k") == "length_km":
            mm = re.search(r"\d+(?:\.\d+)?", str(it.get("v")))
            if mm:
                return float(mm.group())
    return None


def _refs(ctx, story: dict) -> list[str]:
    """The story's highway numbers, in the record's order ('716, 71' -> ['NH716', 'NH71'])."""
    r = ((story.get("map") or {}).get("route") or {}).get("ref")
    if r:
        return sorted(T.ref_keys(r))
    out: list[str] = []
    for p in story.get("projects") or []:
        if p.get("kind") == "highway":
            f = (ctx.card("highway", p["id"]) or {}).get("facts") or {}
            for n in f.get("nh_numbers") or ([f["nh"]] if f.get("nh") else []):
                out += sorted(T.ref_keys(n if re.match(r"(?i)^(NH|NE)", str(n)) else f"NH{n}"))
    return [r for r in dict.fromkeys(out) if not r.endswith("TBD")]


def plan(ctx, story: dict, pc, *, log=print) -> dict:
    """What a rail or road story's map draws:
    {basis project | osm_road | osm_rail | document | places, lines [{c, dash}], others [coords], labels
     [{name, lon, lat, kind, sub?}], ends [{lon, lat, ang}], ref "NH 31D" | None, km, stated_km, why [str]}."""
    m = story.get("map") or {}
    states = story.get("states") or []
    sid = story.get("id") or ""
    stated = _stated_km(ctx, story)
    ref_list = _refs(ctx, story)
    refs = set(ref_list)
    route = m.get("route") or {}
    kind = route.get("kind") or ("rail" if story.get("sector") == "rail" else "road")
    out = {"basis": "places", "lines": [], "others": [], "labels": [], "ends": [], "kind": kind,
           "ref": " / ".join(T.ref_label(r) for r in ref_list) if 0 < len(ref_list) <= 2 else None,
           "km": None, "stated_km": stated, "why": [], "end_names": {}, "sections": []}
    why = out["why"]

    def note(s):
        why.append(s)
        log(f"news map {sid}: {s}")
    # a. a trace stored with the story (one we traced from a document, or an earlier OpenStreetMap trace)
    tr = T.stored(m.get("trace"))
    if tr:
        tr = T.checked(tr, (m.get("trace") or {}).get("km") or stated, log=note, name=sid)
    # b. the project's own line
    proj = None
    if not tr:
        proj = _project_line(ctx, story, out)
    # c. a road or railway that is there, between the places the record names
    if not tr and not proj:
        tr = _osm_trace(ctx, story, pc, kind, refs, stated, route, out, log=note)
    if tr and route.get("dashed"):     # a stretch placed by assumption (centred on its town): dashed
        tr.dashed = True
    if tr:
        out.update(basis=tr.basis, km=tr.km)
        out["lines"] = [{"c": tr.coords, "dash": tr.dashed}]
        out["trace_note"] = tr.note
    line = [p for ln in out["lines"] for p in ln["c"]]
    # ends: a mark across a road at each end of the line (a railway's ends are its stations)
    if out["lines"] and not out["ends"] and kind == "road":
        out["ends"] = _end_marks(out["lines"])
    # the story's own places
    given = [p for p in m.get("places") or [] if p.get("lon") is not None]
    # ends stored by hand with their points (segments' pa / pb: a port the geocoder's places do not hold)
    for sg in m.get("segments") or []:
        for k, pk in (("a", "pa"), ("b", "pb")):
            if sg.get(k) and sg.get(pk) and not any(G.norm(g["name"]) == G.norm(sg[k]) for g in given):
                given.append({"name": sg[k], "lon": sg[pk][0], "lat": sg[pk][1],
                              "kind": "station" if kind == "rail" else "town"})
    for p in given:
        out["labels"].append({"name": p["name"], "lon": p["lon"], "lat": p["lat"], "kind": p.get("kind") or "town",
                              **({"sub": p["sub"]} if p.get("sub") else {})})
    named = {G.norm(p["name"]) for p in given}
    route_ends = [e for e in route.get("ends") or [] if e.get("lon") is not None]
    for e in route_ends:
        if G.norm(e["name"]) not in named:
            out["labels"].append({"name": e["name"], "lon": e["lon"], "lat": e["lat"],
                                  "kind": "station" if kind == "rail" else "town"})
            named.add(G.norm(e["name"]))
    secs = story_sections(ctx, story)
    out["sections"] = secs
    want = list(dict.fromkeys(n for sec in secs for n in sec if G.norm(n) not in named))
    found = find_places(ctx, pc, want, states, near=line or None, log=lambda s: None) if want else {}
    ends_xy = [(e["lon"], e["lat"]) for e in out["ends"]]
    span_km = out["km"] or (T.line_km(line) if line else 0)
    longer = set()    # names of a longer road than the story's stretch ("Haridwar – Nagina" for a 5 km package)
    for sec in secs:
        got = [found[n] for n in sec if found.get(n)]
        if line and len(got) >= 2 and T.km_between((got[0]["lon"], got[0]["lat"]),
                                                   (got[-1]["lon"], got[-1]["lat"])) > 2 * span_km + 10:
            longer |= set(sec)
        if not line and len(got) >= 2:   # no line to check them by: one stretch's places lie near each other
            limit = 1.5 * stated + 10 if stated else 80.0
            anchor = min(got, key=lambda f: (f["rank"] > 1, got.index(f)))
            for n in sec:
                f = found.get(n)
                d = T.km_between((f["lon"], f["lat"]), (anchor["lon"], anchor["lat"])) if f else 0.0
                if d > limit:
                    found[n] = None
                    note(f"{n!r}: the place of that name found is {d:.0f} km from {anchor['matched']}; left off")

    def near_tol(f):          # a city's centre may lie farther from its end of the road, but not for a short stretch
        t = CITY_KM if f["rank"] == 0 else NEAR_KM
        return min(t, max(3.0, 0.5 * span_km)) if line else t
    for nm in want:
        f = found.get(nm)
        if not f or nm in longer:
            continue
        if line and T.nearest_on_line(line, (f["lon"], f["lat"]))[0] > near_tol(f):
            continue          # not near the story's line: another place of the name, or the road's far end
        if G.norm(f["matched"]) in named or G.norm(nm) in named:
            continue
        # named as the record spells it (Maneguda, not OpenStreetMap's Manneguda)
        out["labels"].append({"name": _clean_name(nm) or nm, "lon": f["lon"], "lat": f["lat"],
                              "kind": "station" if kind == "rail" and not line else "town"})
        named |= {G.norm(f["matched"]), G.norm(nm)}
    # one named end found near one end of the line: the other name is the other end
    if len(ends_xy) == 2 and not out["end_names"]:
        for sec in secs:
            if len(sec) != 2 or sec[0] in longer:
                continue
            fa, fb = found.get(sec[0]), found.get(sec[1])
            if bool(fa) != bool(fb):
                f, other = (fa, sec[1]) if fa else (fb, sec[0])
                d = [T.km_between(e, (f["lon"], f["lat"])) for e in ends_xy]
                i = 0 if d[0] <= d[1] else 1
                if d[i] <= near_tol(f) and d[1 - i] > d[i] + 0.3 * span_km:
                    out["end_names"] = {1 - i: other}
            break
    # an end the records name but no map has: its name at the line's end when the chainage says which end it is
    for i, nm in out["end_names"].items():
        if G.norm(nm) in named or i >= len(out["ends"]):
            continue
        e = out["ends"][i]
        if any(T.km_between((e["lon"], e["lat"]), (lb["lon"], lb["lat"])) < 3 for lb in out["labels"]):
            continue
        out["labels"].append({"name": nm, "lon": e["lon"], "lat": e["lat"], "kind": "end"})
        named.add(G.norm(nm))
    missing = [n for n in want if not found.get(n) and G.norm(n) not in named]
    if missing:
        note("not on the map (no place of that name in the story's states): " + ", ".join(missing))
    if not out["lines"]:
        note("no line drawn: " + (out.get("no_line") or "nothing to trace it from"))
    return out


def _project_line(ctx, story: dict, out: dict) -> bool:
    """a. the story's highway packages (or corridor) as the agency maps them, the corridor's other packages near
    them in grey; the chainage tells which end is which (route_pictures.highway_spec)."""
    from . import route_pictures as R
    cards = [(p, ctx.card("highway", p["id"])) for p in story.get("projects") or [] if p.get("kind") == "highway"]
    cards = [(p, c) for p, c in cards if c and R.parts_of(c.get("geometry"))]
    if not cards:
        cor = [ctx.card("corridor", p["id"]) for p in story.get("projects") or [] if p.get("kind") == "corridor"]
        cor = [c for c in cor if c and R.parts_of(c.get("geometry"))]
        if not cor:
            return False
        out["lines"] = [{"c": p, "dash": False} for p in R._round(R.parts_of(cor[0]["geometry"]))]
        out["basis"] = "project"
        out["km"] = round(R.length_km(R.parts_of(cor[0]["geometry"])), 1)
        return True
    lines, others, ends, end_names = [], [], [], {}
    for p, c in cards:
        cid = (c.get("corridor") or {}).get("id")
        corridor = ctx.card("corridor", cid) if cid else None
        spec = R.highway_spec(c, corridor, ctx.files)
        if not spec:
            continue
        lines += [{"c": o["c"], "dash": False} for o in spec["own"]]
        others += spec.get("others") or []
        if len(cards) == 1:
            ends = [{k: e[k] for k in ("lon", "lat", "ang")} for e in spec.get("ends") or []]
            # which end each named place is: the first name at the start of the chainage (km_from)
            secs = stretch_sections(c.get("name") or "") or stretch_sections(c.get("package_name") or "")
            cor = c.get("corridor") or {}
            kf = cor.get("km_from")
            if kf is None:
                ce = R.chainage_ends(c.get("name") or "")
                kf = ce[0] if ce else None
            labs = [e.get("label") for e in spec.get("ends") or []]
            if len(secs) == 1 and len(secs[0]) == 2 and kf is not None and R.fmt_km(kf) in labs:
                i = labs.index(R.fmt_km(kf))
                end_names = {i: secs[0][0], 1 - i: secs[0][1]}
    if not lines:
        return False
    out.update(basis="project", lines=lines, others=others, ends=ends, end_names=end_names,
               card_name=cards[0][1].get("name") if len(cards) == 1 else None,
               km=round(R.length_km([l["c"] for l in lines]), 1))
    return True


def _osm_trace(ctx, story, pc, kind, refs, stated, route, out, *, log):
    """c. along OpenStreetMap's road (or railway) between the two places the record names."""
    ends = [e for e in route.get("ends") or [] if e.get("lon") is not None]
    if route.get("centre") and refs and stated:
        c = route["centre"]
        return T.trace_centred(pc, (c["lon"], c["lat"]), refs, stated, log=log, name=story.get("id", ""))
    if len(ends) < 2:
        secs = story_sections(ctx, story)
        if len(secs) == 1 and len(secs[0]) >= 2:
            f = find_places(ctx, pc, [secs[0][0], secs[0][-1]], story.get("states") or [], log=lambda s: None)
            if all(f.values()):
                ends = [{"name": n, "lon": f[n]["lon"], "lat": f[n]["lat"]} for n in (secs[0][0], secs[0][-1])]
                route = {**route, "ends": ends}
        if len(ends) < 2:
            out["no_line"] = ("the record does not name both ends of the stretch as places we can find"
                              if secs else "the record names no stretch")
            return None
    a, b = (ends[0]["lon"], ends[0]["lat"]), (ends[-1]["lon"], ends[-1]["lat"])
    msgs: list[str] = []
    if kind == "rail":
        tr = T.trace_rail(pc, a, b, stated_km=stated, log=msgs.append, name=story.get("id", ""))
    elif refs:
        tr = T.trace_road(pc, a, b, refs, stated_km=stated, log=msgs.append, name=story.get("id", ""))
    else:
        tr = None
        msgs.append("no highway number to follow")
    if tr is None:
        out["no_line"] = "; ".join(msgs) or "no route"
    return tr


def _end_marks(lines: list[dict]) -> list[dict]:
    """A mark across the line at its two far ends, square to it."""
    from . import route_pictures as R
    parts = [l["c"] for l in lines]
    ee = R.extreme_ends(parts)
    if not ee:
        return []
    out = []
    for e in ee:
        ang = None
        for part in parts:
            if tuple(part[0]) == tuple(e) or tuple(part[-1]) == tuple(e):
                _q, ang = R.point_along(part if tuple(part[0]) == tuple(e) else part[::-1], 0.05)
                break
        out.append({"lon": e[0], "lat": e[1], "ang": ang})
    return out


# ------------------------------------------------------------------------------------------------ words
def _what(plan_: dict, story: dict) -> str:
    m = story.get("map") or {}
    tr = m.get("trace") or {}
    if plan_["basis"] == "document":
        return f"traced by Kaam Chalu Hai from {tr.get('source') or 'an official document'}"
    if plan_["basis"] == "project":
        return "route: NHAI Data Lake"
    if plan_["basis"] == "osm_road":
        return f"route: OpenStreetMap ({plan_['ref']})" if plan_.get("ref") else "route: OpenStreetMap"
    if plan_["basis"] == "osm_rail":
        return "route: OpenStreetMap's railway"
    return "places: OpenStreetMap, GeoNames"


def legend_of(plan_: dict, story: dict) -> list[dict]:
    m = story.get("map") or {}
    out = []
    if m.get("legend") and plan_["lines"] and _new_style(m):
        out.append({"colour": STORY, "dash": plan_["lines"][0]["dash"], "text": m["legend"]})
    elif plan_["lines"]:
        dash = plan_["lines"][0]["dash"]
        txt = {"project": "This story: the package", "osm_road": "This story: the stretch",
               "osm_rail": "This story: the line", "document": "This story: the new line, as we traced it"}
        out.append({"colour": STORY, "dash": dash, "text": txt.get(plan_["basis"], "This story")})
    if plan_["others"]:
        out.append({"colour": OTHERS, "opacity": 0.6, "width": 5, "text": "Other packages of the road"})
    if plan_.get("rail_building"):
        out.append({"colour": "#7d776b", "dash": True, "width": 2.6, "text": "Railway being built"})
    for t in _today(m):
        out.append({"colour": t.get("colour") or TODAY, "width": 5, "text": t["label"]})
    return out


def _far_points(lines: list[list]) -> list[tuple[float, float]]:
    """The ends of these lines and their farthest points each way (kept clear of the frame's boxes)."""
    pts = [tuple(p[:2]) for ln in lines for p in ln]
    if not pts:
        return []
    out = {tuple(ln[0][:2]) for ln in lines} | {tuple(ln[-1][:2]) for ln in lines}
    out |= {min(pts), max(pts), min(pts, key=lambda p: p[1]), max(pts, key=lambda p: p[1])}
    return sorted(out)


def _today(m: dict) -> list[dict]:
    """The stored map's roads of today ({label, colour?, lines}) that have a label and a line."""
    return [t for t in m.get("today") or [] if t.get("label") and any(len(ln) >= 2 for ln in t.get("lines") or [])]


def _new_style(m: dict) -> bool:
    """A stored map written for the traced maps (its caption and legend are theirs), not for the older estimated
    map (whose words speak of a straight line)."""
    return bool(m.get("trace") or m.get("route") or m.get("places"))


def caption_of(plan_: dict, story: dict) -> str:
    m = story.get("map") or {}
    if m.get("caption") and _new_style(m):
        return m["caption"]
    osm = " Map data © OpenStreetMap contributors."
    b = plan_["basis"]
    km = plan_.get("km")
    st = plan_.get("stated_km")
    if b == "project":
        return ("Map: Kaam Chalu Hai. In orange, the story's package as NHAI's Data Lake maps it"
                + ("; in grey, the road's other packages" if plan_["others"] else "") + "." + osm)
    if b == "osm_road":
        return (f"Map: Kaam Chalu Hai. In orange, the stretch traced along {plan_.get('ref') or 'the road'} as "
                f"OpenStreetMap maps it" + (f" ({km:g} km; the record says {st:g} km)" if km and st else "") + "."
                + osm)
    if b == "osm_rail":
        return "Map: Kaam Chalu Hai. In orange, the line traced along the railway as OpenStreetMap maps it." + osm
    if b == "document":
        tr = m.get("trace") or {}
        src = tr.get("source") or "an official document"
        return (f"Map: Kaam Chalu Hai. Dashed orange: the line as we traced it from {src}"
                f", not a surveyed alignment." + osm)
    return ("Map: Kaam Chalu Hai. The places the record names; the route itself is not drawn: "
            + (plan_.get("no_line") or "nothing to trace it from") + "." + osm)


# ------------------------------------------------------------------------------------------------ drawing
def _states_layers(ctx, story: dict, box: tuple) -> tuple[list, dict | None]:
    """(state boundaries meeting the box, the locator's India) from the export's state outlines."""
    from . import news_pictures as P
    feats = P._geo(str(ctx.root), "geo/states.geojson")
    if not feats:
        return [], None
    x0, y0, x1, y1 = box
    near, india, hl = [], [], []
    mine = set(story.get("states") or [])
    for f in feats:
        pr = f.get("properties") or {}
        rings = [r for r in P.lines_of(f.get("geometry")) if len(r) > 3]
        xs = [p[0] for r in rings for p in r]
        ys = [p[1] for r in rings for p in r]
        if not xs:
            continue
        if not (max(xs) < x0 or min(xs) > x1 or max(ys) < y0 or min(ys) > y1):
            near.append({"name": pr.get("name") or "", "rings": rings})
        small = [_thin_ring(r, 0.12) for r in rings if _ring_span(r) > 0.25]
        india += [r for r in small if len(r) > 3]
        if pr.get("slug") in mine:
            hl += [r for r in small if len(r) > 3]
    names = [ctx.state_name(s) for s in story.get("states") or []]
    loc = {"rings": india, "hl": hl, "name": " · ".join(names[:2]) if names else ""}
    return near, loc


def _ring_span(r) -> float:
    xs, ys = [p[0] for p in r], [p[1] for p in r]
    return max(max(xs) - min(xs), max(ys) - min(ys))


def _thin_ring(r, tol: float) -> list:
    out = [r[0]]
    for p in r[1:]:
        if abs(p[0] - out[-1][0]) + abs(p[1] - out[-1][1]) >= tol:
            out.append(p)
    return out + [r[0]]


def spec_for(ctx, story: dict, article: dict, plan_: dict, *, size: tuple, scale: float = SHOW,
             legend: bool = True, locator: bool = True) -> dict:
    from . import route_pictures as R
    from .news_detect import LABEL
    m = story.get("map") or {}
    own = [{"c": l["c"], "dash": l["dash"], "colour": STORY} for l in plan_["lines"]]
    focus = [[lb["lon"], lb["lat"]] for lb in plan_["labels"]]
    title = R._clip_title((m.get("title") if _new_style(m) else None) or _title(plan_, story, article), 44)
    sub_bits = [plan_.get("ref") if plan_["lines"] else None,
                f"{plan_['km']:g} km traced" if plan_.get("km") and plan_["basis"] != "project" else
                (f"{plan_['stated_km']:g} km" if plan_.get("stated_km") else None),
                LABEL.get(story.get("type"), story.get("type"))]
    sub = (m.get("sub") if _new_style(m) else None) or " · ".join(x for x in sub_bits if x)
    pts = [p for o in own for p in o["c"]] + focus
    # today's roads are in the frame too (their ends and every ~20th point)
    focus = focus + [p for t in _today(m) for ln in t["lines"] for p in ln[::20] + ln[-1:]]
    pts = pts + [p for t in _today(m) for ln in t["lines"] for p in ln]
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    box = (min(xs) - 0.3, min(ys) - 0.3, max(xs) + 0.3, max(ys) + 0.3)
    states, loc = _states_layers(ctx, story, box)
    rail_building = bool(plan_.get("rail_building") or (m.get("trace") or {}).get("rail_building"))
    plan_["rail_building"] = rail_building
    spec = {"kind": plan_["kind"], "id": f"news-{story.get('id')}", "title": title, "sub": sub, "colour": STORY,
            "own": own, "others": plan_["others"], "others_colour": OTHERS, "stations": [], "ticks": [],
            "context": [{"c": ln, "colour": t.get("colour") or TODAY} for t in _today(m) for ln in t["lines"]],
            "keep_points": _far_points([ln for t in _today(m) for ln in t["lines"]]),
            # the road's own number is the story's shield on its line; with no line drawn, the map's own shields
            # show where the road runs
            "ends": plan_["ends"], "own_nh": plan_["ref"].split(" / ") if plan_.get("ref") and own else [],
            "focus": focus,
            "labels": plan_["labels"], "shield": plan_.get("ref") if plan_["lines"] else None,
            "states": states, "locator": loc if locator else None, "size": size, "scale": scale,
            "lang": R.lang_for([ctx.state_name(x) for x in story.get("states") or []]),
            "credit": (m.get("credit") if _new_style(m) else None) or _what(plan_, story),
            "legend": legend_of(plan_, story) if legend else [],
            "rail_kinds": (0, 1) if rail_building or plan_["kind"] == "rail" else (0,),
            "places_shown": 9, "villages_shown": 4, "keep_clear": True,
            "min_grow_km": (1.2 if (plan_.get("km") or 99) < 8 else 2.5) if own or len(focus) > 1 else
            max(12.0, (plan_.get("stated_km") or 0) / 2),
            "chip_w": max(R._tw(title, 16, True), R._tw(sub, 13)) + 44}
    return spec


def _title(plan_: dict, story: dict, article: dict) -> str:
    """The stretch as the record names it ('Chorma – Bairgania', its own order and spelling), else its two named
    places, else the headline."""
    secs = [sec for sec in plan_.get("sections") or [] if len(sec) >= 2]
    if len(secs) == 1:
        a, b = (re.sub(r"\s*\(.*?\)", "", n) for n in (secs[0][0], secs[0][-1]))
        return f"{a} – {b}"
    names = [lb["name"] for lb in plan_["labels"] if lb.get("kind") in ("town", "station", "end")]
    if len(names) >= 2:
        a, b = (re.sub(r"\s*\(.*?\)", "", n) for n in (names[0], names[-1]))
        return f"{a} – {b}"
    if plan_.get("card_name"):     # "6L Elevated Kona Expressway from Km. 0.145 ..." -> "Elevated Kona Expressway"
        from .route_pictures import short_name
        nm = re.sub(r"^\s*\d+\s*L\s+(?:of\s+)?", "", short_name(plan_["card_name"]))
        if nm and len(nm) <= 44:
            return nm
    return article.get("headline") or story.get("id") or ""


def _size_for(plan_: dict) -> tuple[int, int]:
    pts = [p for l in plan_["lines"] for p in l["c"]] + [[lb["lon"], lb["lat"]] for lb in plan_["labels"]]
    if not pts:
        return DRAW["square"]
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    k = math.cos(math.radians((min(ys) + max(ys)) / 2))
    tall = (max(ys) - min(ys)) / max(1e-9, (max(xs) - min(xs)) * k)
    return DRAW["portrait"] if tall > 1.0 else DRAW["square"]


def _png(svg: str) -> tuple[bytes, int, int] | None:
    from . import corridor_style2 as S2
    key = hashlib.sha256(svg.encode("utf-8")).hexdigest()[:32]
    S2.CACHE_DIR.mkdir(parents=True, exist_ok=True)
    png = S2.CACHE_DIR / f"{key}.png"
    if not png.exists() and not S2.to_png(svg, png):
        return None
    data = png.read_bytes()
    try:
        from .route_pictures import image_size
        w, h = image_size(data)
    except Exception:   # noqa: BLE001 - a stand-in PNG (tests): the SVG's own size
        mm = re.search(r'width="(\d+)" height="(\d+)"', svg)
        w, h = (int(mm.group(1)), int(mm.group(2))) if mm else (0, 0)
    return data, w, h


def share_svg(map_svg: str, *, tag: str, facts: list[tuple[str, str]], title: str) -> str:
    """The link preview: the traced map (its drawing, nested) on the left, the story's facts on the right."""
    from . import news_pictures as P
    W, H = SHARE
    mw = round(SHARE_MAP[0] * SHARE[1] / SHARE_MAP[1])
    inner = re.sub(r'^<svg xmlns="http://www.w3.org/2000/svg" width="\d+" height="\d+"',
                   f'<svg x="0" y="0" width="{mw}" height="{H}"', map_svg, count=1)
    body = [inner] + P._panel(mw, W - mw, H, tag, facts, "kaamchaluhai.in")
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" width="{W}" height="{H}" role="img" '
            f'aria-label="{P.esc(title)}" font-family="{P.FONT}"><title>{P.esc(title)}</title>' + "".join(body)
            + "</svg>")


def live_map(plan_: dict, story: dict) -> dict | None:
    """The same map for the site's live map (news 2.4, owner 19-Dec-2026: "can't we be drawing in actual maps so that
    user can zoom in and all"): the lines as GeoJSON (the story's own, the road's other packages, the roads of today),
    the places to name, the end marks, the legend and caption the picture has, and the box to frame. The site draws it
    over its own basemap and tracked projects; the PNG stays for share cards and devices that get no live map. None
    when there is nothing to draw."""
    m = story.get("map") or {}
    feats: list[dict] = []

    def add(coords, **props):
        c = [[round(p[0], 5), round(p[1], 5)] for p in coords if p and len(p) >= 2]
        if len(c) >= 2:
            feats.append({"type": "Feature", "properties": props, "geometry": {"type": "LineString", "coordinates": c}})
    for t in _today(m):                     # under the story's own line, thinner, a colour each
        for ln in t["lines"]:
            add(ln, role="today", colour=t.get("colour") or TODAY, label=t["label"])
    for o in plan_.get("others") or []:     # the road's other packages, grey
        add(o, role="other", colour=OTHERS)
    for ln in plan_.get("lines") or []:
        add(ln["c"], role="story", colour=STORY, dash=bool(ln.get("dash")))
    places = [{"name": lb["name"], "lon": round(lb["lon"], 5), "lat": round(lb["lat"], 5), "kind": lb.get("kind") or "town",
               **({"sub": lb["sub"]} if lb.get("sub") else {})} for lb in plan_.get("labels") or []
              if lb.get("lon") is not None and lb.get("lat") is not None]
    if not feats and not places:
        return None
    pts = [c for f in feats if f["properties"]["role"] != "other" for c in f["geometry"]["coordinates"]]
    pts += [[p["lon"], p["lat"]] for p in places]
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    # at least ~8 km across: a 2 km stretch is framed with its town, not at street level
    cx, cy = (min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2
    hw = max((max(xs) - min(xs)) / 2, 0.04 / max(0.2, math.cos(math.radians(cy))))
    hh = max((max(ys) - min(ys)) / 2, 0.04)
    return {"v": 1, "kind": plan_.get("kind") or "road", "basis": plan_.get("basis"),
            "bbox": [round(cx - hw, 4), round(cy - hh, 4), round(cx + hw, 4), round(cy + hh, 4)],
            "lines": {"type": "FeatureCollection", "features": feats}, "places": places,
            "ends": [{k: round(e[k], 5) for k in ("lon", "lat", "ang") if e.get(k) is not None}
                     for e in plan_.get("ends") or []],
            "ref": plan_.get("ref") if plan_.get("lines") else None,
            "legend": legend_of(plan_, story), "caption": caption_of(plan_, story),
            "credit": (m.get("credit") if _new_style(m) else None) or _what(plan_, story)}


def story_pictures(ctx, story: dict, article: dict, pc, *, tag: str, facts: list[tuple[str, str]],
                   log=print) -> dict[str, dict]:
    """{route_map: {png, w, h, caption, lead, plan}, share: {png, w, h}} for a rail or road story, or {} when
    nothing could be drawn (no SVG renderer on the machine)."""
    from . import route_pictures as R
    p = plan(ctx, story, pc, log=log)
    if not p["lines"] and not p["labels"]:
        log(f"news map {story.get('id')}: nothing to draw ({'; '.join(p['why'])})")
        return {}
    try:
        svg, _w, _h = R.picture(spec_for(ctx, story, article, p, size=_size_for(p)), pc)
    except Exception as exc:  # noqa: BLE001 - a picture is never worth a failed export: the older maps stand in
        log(f"news map {story.get('id')}: not drawn ({type(exc).__name__}: {exc})")
        return {}
    got = _png(svg)
    if not got:
        return {}
    data, w, h = got
    # the map leads the article when it draws the route, or names the stretch's two ends
    lead = bool(p["lines"]) or sum(1 for lb in p["labels"] if lb.get("kind") != "point") >= 2
    out = {"route_map": {"png": data, "w": w, "h": h, "caption": caption_of(p, story), "lead": lead, "plan": p,
                         "live": live_map(p, story)}}
    try:
        ssvg, _w, _h = R.picture(spec_for(ctx, story, article, p, size=SHARE_MAP, legend=False, locator=False), pc)
        shot = _png(share_svg(ssvg, tag=tag, facts=facts, title=article.get("headline") or ""))
        if shot:
            out["share"] = {"png": shot[0], "w": shot[1], "h": shot[2]}
    except Exception as exc:  # noqa: BLE001 - the article's map is enough
        log(f"news map {story.get('id')}: no share card ({type(exc).__name__}: {exc})")
    return out
