"""A local HTML preview of news drafts with their pictures, for the owner's review (nothing is published).

    uv run tracker news preview --story ID [--story ID ...] [--out DIR]

Writes DIR/index.html (every draft, then each article in full), DIR/<id>.html (one article per page) and
DIR/pictures/<id>-<kind>.svg. The pictures are drawn by news_pictures.py from our own data; the text is the latest
checked draft (news_articles); the owner's review box under each article shows the code check, the checker's verdict,
the research's conflicts and open questions.
"""
from __future__ import annotations

import base64
import html
import json
import math
import re
from datetime import date
from pathlib import Path

from . import config, news_ai, news_corridors, news_geocode, news_links, news_pictures as P
from .news_detect import LABEL, Ctx, date_text

SECTOR = {"road": "Highways", "metro": "Metro", "rail": "Rail"}
TIER_WORD = {"official": "Official", "court": "Court", "filing": "Company filing", "tracker": "Kaam Chalu Hai"}
LIVE = "https://kaamchaluhai.in"


def esc(s) -> str:
    return html.escape(str(s if s is not None else ""), quote=True)


def _fonts() -> str:
    base = config.REPO_ROOT / "app" / "node_modules" / "@fontsource"
    css = []
    for fam, sub, w in (("Barlow", "barlow", 400), ("Barlow", "barlow", 600), ("Barlow", "barlow", 700),
                        ("Barlow Condensed", "barlow-condensed", 700)):
        f = base / sub / "files" / f"{sub}-latin-{w}-normal.woff"
        if f.exists():
            b = base64.b64encode(f.read_bytes()).decode("ascii")
            css.append(f"@font-face{{font-family:'{fam}';font-weight:{w};src:url(data:font/woff;base64,{b}) format('woff')}}")
    return "\n".join(css)


CSS = """
:root{--ground:#f5f2e4;--surface:#fbfaf3;--ink:#243922;--muted:#5a6a4f;--line:#d9d6c3;--cap:#e2a400;--accent:#c2410c}
*{box-sizing:border-box}body{margin:0;background:var(--ground);color:var(--ink);font:18px/1.6 Barlow,'Noto Sans',system-ui,sans-serif}
header.site{background:#243922;color:#fff;padding:14px 20px;display:flex;gap:14px;align-items:baseline;flex-wrap:wrap}
header.site b{color:var(--cap);font-size:21px}header.site span{opacity:.85;font-size:15px}
main{max-width:820px;margin:0 auto;padding:18px 16px 60px}
.note{background:#fff7d6;border:1px solid #e9cf6b;border-radius:8px;padding:12px 16px;font-size:15px;margin:10px 0 22px}
.list a{color:inherit;text-decoration:none}.list li{list-style:none;border-bottom:1px solid var(--line);padding:14px 0}
.list ul{padding:0;margin:0}.kick{font-size:13px;font-weight:700;letter-spacing:.08em;text-transform:uppercase;color:var(--muted)}
.list h3{margin:4px 0 4px;font-size:21px;line-height:1.3}.list p{margin:0;color:var(--muted);font-size:16px}
article{background:var(--surface);border:1px solid var(--line);border-radius:12px;padding:22px 26px;margin:34px 0}
article h1{font:700 34px/1.18 'Barlow Condensed',Barlow,sans-serif;margin:6px 0 10px}
.dek{font-size:21px;line-height:1.45;color:#3c4a35;margin:0 0 10px}.dateline{font-size:14px;color:var(--muted);margin-bottom:16px}
figure{margin:18px -10px}figure svg{width:100%;height:auto;display:block;border-radius:8px}
figcaption{font-size:14px;color:var(--muted);padding:6px 10px 0}
.lede{font-size:20px}h2{font-size:22px;margin:28px 0 6px}
aside.facts{background:#eef0e2;border-radius:10px;padding:12px 18px;margin:20px 0}aside.facts h4{margin:0 0 6px;font-size:14px;letter-spacing:.08em;text-transform:uppercase;color:var(--muted)}
aside.facts dl{display:grid;grid-template-columns:minmax(120px,40%) 1fr;gap:4px 14px;margin:0;font-size:16px}aside.facts dt{color:var(--muted)}aside.facts dd{margin:0;font-weight:600}
.sources h4,.pages h4{margin:24px 0 4px;font-size:15px;letter-spacing:.06em;text-transform:uppercase;color:var(--muted)}
.sources li,.pages li{font-size:15px;margin:3px 0}.tier{font-size:12px;font-weight:700;border:1px solid var(--line);border-radius:4px;padding:0 5px;margin-left:6px;color:var(--muted)}
details.review{margin-top:22px;background:#f2efe2;border-radius:8px;padding:10px 14px;font-size:14px}details.review summary{cursor:pointer;font-weight:700}
.ok{color:#2f855a;font-weight:700}.bad{color:#a8231f;font-weight:700}
.note{font-size:14px;color:#6b6a5e;font-style:italic;margin:-4px 0 10px}.bul{margin:4px 0 12px;padding-left:22px}.bul li{margin:2px 0}
.tbl{overflow-x:auto;margin:8px 0 16px}.tbl table{border-collapse:collapse;font-size:16px;min-width:100%}
.tbl th,.tbl td{border-bottom:1px solid var(--line);padding:6px 10px;text-align:left;white-space:nowrap}
.tbl th{font-size:13px;text-transform:uppercase;letter-spacing:.05em;color:var(--muted)}
.signoff{font-style:italic;color:#3c4a35}
.dropped{background:#fbe3dc;border:1px solid #e3a08c;border-radius:8px;padding:10px 14px;font-size:15px;margin-bottom:14px}
@media (max-width:600px){body{font-size:17px}article{padding:16px 14px;border-radius:0;margin:22px -16px}article h1{font-size:28px}.dek{font-size:19px}figure{margin:14px -14px}}
"""


# ------------------------------------------------------------------------------------------------ pictures
def _card_geom(ctx: Ctx, kind: str, pid: str):
    return ctx.geometry("corridor" if kind == "corridor" else kind, pid)


def _short_agency(s: str) -> str:
    m = re.search(r"\(([A-Z][A-Za-z&-]{1,10})\)", s or "")
    return m.group(1) if m else s


def _facts_for_panel(story: dict, article: dict) -> list[tuple[str, str]]:
    """The image's fact panel: the story's own facts (short, formatted by code), in the panel's order."""
    from .news_detect import FACT_LABEL, crore_text
    items = {}
    for it in story["facts"].get("items") or []:
        items.setdefault(it["k"], it)
    out = []
    for k in story.get("panel") or []:
        it = items.get(k)
        if not it or it.get("v") in (None, ""):
            continue
        t, v = it["t"], it["v"]
        if t == "inr":
            val = crore_text(v)
        elif t == "date":
            val = date_text(v)
        elif t == "pct":
            val = f"{'+' if v > 0 else ''}{v}%"
        elif t == "msg":
            val = (v or {}).get("text") or next((ln.split(": ", 1)[1] for ln in story["facts"]["lines"]
                                                 if ln.startswith("Status now: ") and k == "status_now"), None)
            val = val[:1].upper() + val[1:] if val else None
        elif k == "agency":
            val = _short_agency(str(v))
        else:
            val = str(v)
        if val:
            label = FACT_LABEL.get(k, k) + (f" ({it['note']})" if it.get("note") else "")
            if k == "date" and story["type"] in ("delayed", "cost_revised", "work_started") and len(str(v)) == 7:
                label = "Reported for"
            elif k == "date" and story["type"] in ("cancelled", "completed", "opened", "work_started", "delayed",
                                                   "cost_revised"):
                label = "Recorded on"
            elif k == "date" and story["type"] in ("award", "lowest_bidder"):
                label = "Announced"
            if story["type"] == "bids_closed":  # the stated estimates of all packages, and the last closing day
                n = sum(1 for ln in story["facts"]["lines"] if re.match(r"Package \d+ estimated cost", ln))
                label = {"tender_value": f"Estimated cost, {n} packages", "bids_due": "Bids closed by"}.get(k, label)
            out.append((label, val))
    if not out:
        out = [(k["label"], k["value"]) for k in (article.get("key_facts") or [])][:3]
    return out[:4]


def pictures(ctx: Ctx, engine, story: dict, article: dict, *, log=print) -> dict[str, dict]:
    """{kind: {svg | png, caption, w?, h?}} for the story: line_map / map / estimated_map / chart / timeline (what the
    data allows). line_map, a metro story whose lines are drawn (data/corridors/), is the style-v2 map the line pages
    show (corridor_style2.story_picture, a PNG) and takes the place of the older map and estimated_map (owner,
    10-Dec-2026: "why is this old map"). A rail or road story's estimated_map is a PNG too, in the style-v2 regional
    style of the rail and highway project pages (_route_map), when the national OpenStreetMap context is on the
    machine; else, and for a metro story, the older SVG over the city's metro lines."""
    out: dict[str, dict] = {}
    lm = _line_map(ctx, story, article)
    if lm:
        out["line_map"] = lm
    ex = str(ctx.root)
    tag = f"{SECTOR.get(story['sector'], '')} · {LABEL.get(story['type'], story['type'])}"
    m = story.get("map") or {}
    projects = story.get("projects") or []
    facts = _facts_for_panel(story, article)
    title = article.get("headline") or ""
    # a map of the story's package / line against its neighbours
    mains = [] if lm else [p for p in projects if p["kind"] in ("highway", "metro", "rail")
                           and _card_geom(ctx, p["kind"], p["id"])]
    if mains:
        main = []
        for p in mains:
            c = ctx.card(p["kind"], p["id"]) or {}
            lab = ((c.get("corridor") or {}).get("package_label") or "").replace("Pkg ", "Package ")
            main.append({"label": lab or None, "status": (c.get("status") or {}).get("key"), "geometry": c.get("geometry")})
        neighbours = []
        corr = next((p for p in projects if p["kind"] == "corridor"), None)
        if corr is None and mains[0]["kind"] == "highway":
            cid = ((ctx.card("highway", mains[0]["id"]) or {}).get("corridor") or {}).get("id")
            corr = {"id": cid} if cid else None
        if corr:
            cc = ctx.card("corridor", corr["id"]) or {}
            ids = {p["id"] for p in mains}
            for pk in cc.get("packages") or []:
                if pk["id"] in ids:
                    continue
                g = ctx.geometry("highway", pk["id"])
                if g:
                    neighbours.append({"label": (pk.get("package_label") or "").replace("Pkg ", "Package "),
                                       "status": pk.get("status"), "geometry": g})
        context = ("nhai",)
        if mains[0]["kind"] == "metro":
            city = ((ctx.card("metro", mains[0]["id"]) or {}).get("facts") or {}).get("city")
            for f in P._geo(ex, "geo/metro.geojson"):
                pr = f.get("properties") or {}
                if pr.get("id") != mains[0]["id"] and pr.get("city") == city:
                    neighbours.append({"label": None, "status": {"fully_open": "fully_open", "partly_open": "partly_open"}
                                       .get(pr.get("status"), pr.get("status")), "geometry": f.get("geometry")})
            context = ()
        svg = P.package_map(export_dir=ex, main=main, neighbours=neighbours, tag=tag, facts=facts, title=title,
                            context=context)
        cap = ("Map: Kaam Chalu Hai. The story's work in orange; "
               + ("other packages of the same road in blue." if mains[0]["kind"] != "metro" else
                  "the city's other metro lines in blue."))
        out["map"] = {"svg": svg, "caption": cap}
    # a drawn corridor (data/corridors/): the agency's route from its tender drawings, our estimate for the rest
    cor = None if lm else news_corridors.for_story(story)
    if cor and not mains:
        ids = {p["id"] for p in projects}
        systems = {((ctx.card("metro", p["id"]) or {}).get("metro") or {}).get("system") for p in projects
                   if p["kind"] == "metro"} - {None}
        city_lines = [l for f in P._geo(ex, "geo/metro.geojson")
                      if (f.get("properties") or {}).get("system") in systems and (f.get("properties") or {}).get("id") not in ids
                      for l in P.lines_of(f.get("geometry"))]
        svg = P.corridor_map(export_dir=ex, features=cor["features"], tag=tag, facts=facts, title=title,
                             context_lines=city_lines)
        solid = [str((f.get("properties") or {}).get("package")) for f in cor["features"]
                 if (f.get("properties") or {}).get("estimated") is False]
        cap = (("Solid: " + ("Packages " + " and ".join(solid) if len(solid) > 1 else "Package " + solid[0])
                + ", the route from GMRC's tender drawings. Dashed: our estimate from the stations GMRC names, not the "
                  "official alignment. " if solid else "Dashed: our estimate from the stations the tenders name, not "
                  "the official alignment. ")
               + "Grey: metro lines running or being built. Map data © OpenStreetMap contributors.")
        out["estimated_map"] = {"svg": svg, "caption": cap, "found": {}}
    # an estimated map from the tenders' stretch names (or a metro line's two ends when it is not mapped yet)
    segs = [] if "estimated_map" in out or lm else m.get("segments") or []
    estimated = bool(m.get("estimated"))
    if not segs and not mains and "estimated_map" not in out and not lm:
        for p in projects:
            f = (ctx.card(p["kind"], p["id"]) or {}).get("facts") or {}
            ends = f.get("termini") or []
            if p["kind"] == "metro" and len(ends) >= 2 and "several" not in ends:
                segs.append({"label": "", "a": ends[0], "b": ends[-1], "pid": p["id"]})
        estimated = bool(segs)
    if segs and estimated:
        names = sorted({s["a"] for s in segs} | {s["b"] for s in segs})
        city_lines, stations = [], []
        systems = {((ctx.card("metro", s["pid"]) or {}).get("metro") or {}).get("system") for s in segs if s.get("pid")}
        for f in P._geo(ex, "geo/metro.geojson"):
            if (f.get("properties") or {}).get("system") in systems - {None}:
                city_lines += P.lines_of(f.get("geometry"))
        pts = [f["geometry"]["coordinates"] for f in P._geo(ex, "geo/metro-stations.geojson")
               if (f.get("properties") or {}).get("system") in systems - {None}]
        if city_lines:
            x0, y0, x1, y1 = P.bbox_of(city_lines)
            area = (round(y0 - 0.12, 3), round(x0 - 0.15, 3), round(y1 + 0.12, 3), round(x1 + 0.15, 3))
            stations = [p for p in pts if x0 - 0.02 <= p[0] <= x1 + 0.02 and y0 - 0.02 <= p[1] <= y1 + 0.02]
        else:  # the story's states (a village name recurs across the country), else India
            area = _states_area(ex, story.get("states") or []) or (6.5, 68.0, 37.2, 97.5)
        # an end that already carries its point (pa / pb, [lon, lat]: a story stored by hand, e.g. a port that the
        # geocoder's places do not hold) is used as it is; the others are looked up
        given = {s[k]: {"lon": s[p][0], "lat": s[p][1], "how": "given", "matched": s[k]}
                 for s in segs for k, p in (("a", "pa"), ("b", "pb")) if s.get(p)}
        # a rail or road story's ends only inside its states (a metro line may cross into the next state: its city's
        # box decides)
        found = news_geocode.resolve(engine, [n for n in names if n not in given], area, export_dir=ctx.root,
                                     cfg=ctx.cfg, states=None if city_lines else story.get("states") or None,
                                     log=log) if len(given) < len(names) else {}
        found = {**found, **given}
        segments = [{**s, "pa": [found[s["a"]]["lon"], found[s["a"]]["lat"]] if found.get(s["a"]) else None,
                     "pb": [found[s["b"]]["lon"], found[s["b"]]["lat"]] if found.get(s["b"]) else None} for s in segs]
        missing = [n for n in names if not found.get(n)]
        drawn = [s for s in segments if s["pa"] and s["pb"]]
        if not drawn:  # one end alone is no map
            log(f"preview: no estimated map for {story['id']} (no stretch with both ends found: {', '.join(missing)})")
        else:
            # a story whose ends do not come from tenders (an announced route, say) says where they come from itself
            cap = m.get("caption") or (f"Approximate route from the tenders' stretch names, not the official alignment"
                                       + (f" ({len(drawn)} of {len(segs)} packages)." if len(drawn) < len(segs) else "."))
            rm = None if city_lines or story.get("sector") == "metro" else \
                _route_map(ctx, story, segments, found, m, tag, title, log=log)
            if rm:
                if not m.get("caption"):
                    cap += " Map data © OpenStreetMap contributors."
                out["estimated_map"] = {**rm, "caption": cap, "found": found}
            else:
                svg = P.estimated_map(export_dir=ex, segments=segments, tag=tag, facts=facts, title=title,
                                      context_lines=city_lines, stations=stations, legend=m.get("legend"))
                out["estimated_map"] = {"svg": svg, "caption": cap, "found": found}
    ch = (story["facts"].get("chart") or {})
    if ch.get("bars"):
        out["chart"] = {"svg": P.chart(ch["bars"], title=ch["title"], unit=ch["unit"], total=ch.get("total")),
                        "caption": "Chart: Kaam Chalu Hai, from the tender notices."}
    tl = article.get("timeline") or []
    if len(tl) >= 3:
        out["timeline"] = {"svg": P.timeline(tl, title="How it got here"),
                           "caption": "Timeline: Kaam Chalu Hai, from the sources below."}
    return out


_PKG_REF = re.compile(r"^(.+?) tender reference:", re.I)
DEFAULT_LEGEND = "Approximate route from the tender’s stretch names, not the official alignment"
END_CREDIT = {"given": "the story's sources", "GeoNames": "GeoNames (CC BY 4.0)"}


def _states_area(export_dir: str, states: list[str], pad: float = 0.3) -> tuple | None:
    """(south, west, north, east) around the states' outlines (geo/states.geojson, by slug), or None."""
    pts = [p for f in P._geo(export_dir, "geo/states.geojson") if (f.get("properties") or {}).get("slug") in states
           for ring in P.lines_of(f.get("geometry")) for p in ring]
    if not pts:
        return None
    x0, y0, x1, y1 = P.bbox_of([pts])
    return round(y0 - pad, 3), round(x0 - pad, 3), round(y1 + pad, 3), round(x1 + pad, 3)


def _national_context():
    """The national OpenStreetMap context (picture_context.py), or None when it has not been made on this machine."""
    from . import picture_context
    return picture_context.load()


def _route_map(ctx: Ctx, story: dict, segments: list[dict], found: dict, m: dict, tag: str, headline: str, *,
               log=print) -> dict | None:
    """A rail or road story's estimated stretches in the style-v2 regional style of the rail and highway project
    pages (route_pictures.picture over the national OpenStreetMap context): a straight dashed line between each
    stretch's two ends, a rail stretch's ends as stations, a road's as end marks, its number on each when the story
    has several. {png, w, h}, or None with no national context or no SVG renderer on the machine (the older SVG
    estimated map stands in). The story's map may carry its own title, sub and credit for the picture."""
    from . import corridor_style2 as S2, route_pictures as R
    drawn = [s for s in segments if s.get("pa") and s.get("pb")]
    pc = _national_context() if drawn else None
    if pc is None:
        return None
    rail = story.get("sector") == "rail"
    col = R.RAIL if rail else R.HW
    own, stations, ends, seen = [], [], [], set()
    for s in drawn:
        a, b = [round(float(x), 5) for x in s["pa"][:2]], [round(float(x), 5) for x in s["pb"][:2]]
        mid = [round((a[0] + b[0]) / 2, 5), round((a[1] + b[1]) / 2, 5)]    # a number sits half-way
        own.append({"c": [a, mid, b], "dash": True, "label": (s.get("label") or None) if len(drawn) > 1 else None})
        k = math.cos(math.radians((a[1] + b[1]) / 2))
        for nm, p, q in ((s["a"], a, b), (s["b"], b, a)):
            if (nm, tuple(p)) in seen:
                continue
            seen.add((nm, tuple(p)))
            if rail:
                stations.append({"name": nm, "lon": p[0], "lat": p[1], "end": True})
            else:
                ends.append({"lon": p[0], "lat": p[1], "label": nm,
                             "ang": round(math.atan2(q[1] - p[1], (q[0] - p[0]) * k), 3)})
    if m.get("title"):
        title = m["title"]
    elif len(drawn) == 1:
        title = f"{drawn[0]['a']} – {drawn[0]['b']}"
    else:
        title = headline
    title = R._clip_title(title)
    sub = m.get("sub") or tag
    hows = [END_CREDIT.get(f["how"], "OpenStreetMap" if "OpenStreetMap" in f["how"] else f["how"])
            for nm in dict.fromkeys(n for s in drawn for n in (s["a"], s["b"])) if (f := found.get(nm))]
    credit = m.get("credit") or "end points: " + ", ".join(dict.fromkeys(hows))
    spec = {"kind": "rail" if rail else "road", "id": f"news-{story.get('id')}", "title": title, "sub": sub,
            "colour": col, "own": own, "others": [], "stations": stations, "ends": ends, "ticks": [], "own_nh": [],
            "lang": R.lang_for([ctx.state_name(x) for x in story.get("states") or []]), "credit": credit,
            "legend": [{"colour": col, "dash": True, "text": m.get("legend") or DEFAULT_LEGEND}],
            "chip_w": max(R._tw(title, 16, True), R._tw(sub, 13)) + 44}
    try:
        svg, w, h = R.picture(spec, pc)
    except Exception as exc:  # noqa: BLE001 - a picture is never worth a failed export: the older map stands in
        log(f"preview: no regional map for {story.get('id')} ({type(exc).__name__}: {exc})")
        return None
    import hashlib
    key = hashlib.sha256(svg.encode("utf-8")).hexdigest()[:32]
    S2.CACHE_DIR.mkdir(parents=True, exist_ok=True)
    png = S2.CACHE_DIR / f"{key}.png"
    if not png.exists() and not S2.to_png(svg, png):
        return None
    return {"png": png.read_bytes(), "w": w, "h": h}


def _line_map(ctx: Ctx, story: dict, article: dict) -> dict | None:
    """The style-v2 map of a metro story's drawn lines (corridor_style2.story_picture), or None."""
    lines = [p["id"].removeprefix("metro-") for p in story.get("projects") or [] if p.get("kind") == "metro"]
    if not lines:
        return None
    packages = {m.group(1).strip() for ln in (story.get("facts") or {}).get("lines") or []
                if (m := _PKG_REF.search(str(ln)))}
    from . import corridor_style2 as S2
    try:
        pic = S2.story_picture(lines, Path(ctx.root) / "metro" / "context", packages,
                               title=article.get("headline") and _system_name(ctx, story))
    except Exception:  # noqa: BLE001 - a picture is never worth a failed export: the older maps stand in
        return None
    if not pic:
        return None
    cap = ("Map: Kaam Chalu Hai. The story's lines in orange, as we mapped them station by station"
           + (" (dashed: our estimate, not the official alignment)" if pic["estimate"] else "")
           + "; the lines already running in grey. Map data © OpenStreetMap contributors.")
    return {"png": pic["png"], "w": pic["w"], "h": pic["h"], "caption": cap}


def _system_name(ctx: Ctx, story: dict) -> str | None:
    """'Ahmedabad Metro Phase 3' from the story's first line name ('Ahmedabad Metro Phase 3: Thaltej Gam – ...')."""
    for p in story.get("projects") or []:
        if p.get("kind") == "metro":
            return str(p.get("name") or "").split(":", 1)[0].strip() or None
    return None


def hero_of(pics: dict, article: dict) -> str | None:
    """The picture an article leads with: a style-v2 map when there is one (owner, 10-Dec-2026: "why is this old
    map"), a metro story's line_map or a rail or road story's estimated_map drawn as a PNG (the writer may have chosen
    another picture when no map could be drawn yet); else the writer's choice."""
    if "line_map" in pics:
        return "line_map"
    if (pics.get("estimated_map") or {}).get("png"):
        return "estimated_map"
    k = (article.get("picture") or {}).get("kind")
    return k if k in pics else None


def figure(p: dict) -> str:
    """One picture for the review page: an SVG inline, a PNG as a data URI."""
    if p.get("png"):
        body = (f'<img alt="" style="width:100%;height:auto" src="data:image/png;base64,'
                f'{base64.b64encode(p["png"]).decode()}">')
    else:
        body = p["svg"]
    return f'<figure>{body}<figcaption>{esc(p["caption"])}</figcaption></figure>'


# ------------------------------------------------------------------------------------------------ html
SITE = "https://kaamchaluhai.in"


def article_html(story: dict, row: dict, research: dict | None, pics: dict, *, anchor: bool = True,
                 links: list[dict] | None = None) -> str:
    a = row["article"]
    seen: set[str] = set()

    def lk(text: str) -> str:
        """The text with its links to our pages (news_links.py), in reading order: the same ones the site shows."""
        return "".join(f'<a href="{esc(SITE + h)}">{esc(t)}</a>' if h else esc(t)
                       for t, h in news_links.segments(str(text), links or [], seen))
    kick = " · ".join(x for x in (SECTOR.get(story["sector"]), LABEL.get(story["type"]),
                                  ", ".join(s.replace("-", " ").title() for s in story.get("states") or [])) if x)
    hero_kind = (a.get("picture") or {}).get("kind")
    lead = hero_of(pics, a)
    order = [lead] if lead else []
    order += [k for k in ("estimated_map", "map", "chart") if k in pics and k not in order]
    hero = order[0] if order else None
    out = [f'<article id="{esc(story["id"]) if anchor else ""}">']
    if row["status"] != "ok":
        probs = (row.get("check") or {}).get("problems") or []
        out.append(f'<div class="dropped"><b>Not passed.</b> The checker still found {len(probs)} problem(s) after the '
                   f'rewrite, so the pipeline dropped this draft (it would not be published). It is shown so you can '
                   f'see how close it came; the problems are listed in the review notes below.</div>')
    out += [f'<div class="kick">{esc(kick)}</div>',
           f'<h1>{esc(a["headline"])}</h1>', f'<p class="dek">{esc(a["dek"])}</p>',
           f'<div class="dateline">Draft · {esc(date_text(story.get("event_date")) or "")} · Kaam Chalu Hai · '
           f'{esc(a.get("size", ""))} story · {sum(len(" ".join(s.get("paragraphs") or []).split()) for s in a.get("sections") or []) + len(a["lede"].split())} words</div>']
    if hero:
        cap = (a.get("picture") or {}).get("caption") if hero == hero_kind else None
        out.append(figure(pics[hero]))
    out.append(f'<p class="lede">{lk(a["lede"])}</p>')
    if a.get("key_facts"):
        out.append('<aside class="facts"><h4>Key facts</h4><dl>' + "".join(
            f"<dt>{esc(k['label'])}</dt><dd>{lk(k['value'])}</dd>" for k in a["key_facts"]) + "</dl></aside>")
    rest = [k for k in order[1:]]
    for i, s in enumerate(a.get("sections") or []):
        out.append(f"<h2>{esc(s['subhead'])}</h2>")
        if s.get("note"):
            out.append(f"<p class=\"note\">{esc(s['note'])}</p>")
        out += [f"<p>{lk(p)}</p>" for p in s.get("paragraphs") or []]
        if s.get("bullets"):
            out.append("<ul class=\"bul\">" + "".join(f"<li>{lk(b)}</li>" for b in s["bullets"]) + "</ul>")
        t = s.get("table") or {}
        if t.get("rows"):
            out.append('<div class="tbl"><table><thead><tr>' + "".join(f"<th>{esc(c)}</th>" for c in t.get("columns") or [])
                       + "</tr></thead><tbody>" + "".join("<tr>" + "".join(f"<td>{lk(c)}</td>" for c in r) + "</tr>"
                                                          for r in t["rows"]) + "</tbody></table></div>")
        if i == 0 and "timeline" in pics:
            out.append(figure(pics["timeline"]))
        if i == 0 and rest:
            k = rest.pop(0)
            out.append(figure(pics[k]))
    for k in rest:
        out.append(figure(pics[k]))
    from .news_detect import official_source
    # primary or official documents and our own pages only; a news site is never shown (owner, 09-Dec-2026)
    so = a.get("sign_off") or {}
    if so.get("text"):
        href = so.get("href") or next((p["href"] for p in story.get("projects") or [] if p.get("href")), None)
        txt = esc(so["text"])
        if href:
            txt = re.sub(r"(the .+? page on Kaam Chalu Hai)", lambda m: f'<a href="{LIVE}{esc(href)}" target="_blank" '
                         f'rel="noopener">{m.group(1)}</a>', txt, count=1)
        out.append(f'<p class="signoff">{txt}</p>')
    srcs = [x for x in a.get("sources") or [] if x.get("tier") in ("official", "court", "filing", "tracker")
            and (official_source(x.get("url"), "award") or "kaamchaluhai.in" in (x.get("url") or "")
                 or x.get("tier") in ("court", "filing"))]
    srcs = sorted(srcs, key=lambda s: ("official", "court", "filing", "tracker").index(s.get("tier")))
    out.append('<div class="sources"><h4>Sources</h4><ol>' + "".join(
        f'<li><a href="{esc(s["url"])}" rel="noopener noreferrer" target="_blank">{esc(s["name"])}</a>'
        f'{" · " + esc(date_text(s.get("date")) or s.get("date")) if s.get("date") else ""}'
        f'<span class="tier">{esc(TIER_WORD.get(s.get("tier"), s.get("tier")))}</span></li>' for s in srcs) + "</ol></div>")
    pages = [p for p in story.get("projects") or [] if p.get("href")]
    if pages:
        out.append('<div class="pages"><h4>On Kaam Chalu Hai</h4><ul>' + "".join(
            f'<li><a href="{LIVE}{esc(p["href"])}" target="_blank" rel="noopener">{esc(p["name"])}</a></li>' for p in pages)
            + "</ul></div>")
    chk = row.get("check") or {}
    mech = row.get("mech_check") or []
    rv = ['<details class="review"><summary>Review notes for the owner (not shown on the site)</summary>',
          f'<p>Story id <code>{esc(story["id"])}</code> · detected as <b>{esc(LABEL.get(story["type"]))}</b> · '
          f'draft attempt {row["attempt"]} · status <b>{esc(row["status"])}</b></p>',
          f'<p>Code check (numbers, dates, names): <span class="{"ok" if not mech else "bad"}">'
          f'{"passed" if not mech else f"{len(mech)} problem(s)"}</span>. Checker: <span class="'
          f'{"ok" if chk.get("ok") else "bad"}">{"ok" if chk.get("ok") else "not ok"}</span>.</p>']
    for p in (chk.get("problems") or [])[:10]:
        rv.append(f"<p>· {esc(p.get('text'))}: {esc(p.get('why'))}</p>")
    if research:
        nf = sum(1 for f in research.get("facts") or [] if f.get("tier") == "news" or f.get("unconfirmed"))
        rv.append(f"<p>Research: {len(research.get('facts') or [])} facts found, {nf} of them only in media reports "
                  f"(their outlets are kept in the research record, never shown).</p>")
        for c in news_ai.writer_input(story, research, "")["conflicts"]:
            vs = "; ".join(f"{v.get('source_name')}: {v.get('claim')}" for v in c.get("versions") or [])
            rv.append(f"<p>Conflict, {esc(c.get('about'))}: {esc(vs)}</p>")
        for q in research.get("open_questions") or []:
            rv.append(f"<p>Open question: {esc(q)}</p>")
    if "estimated_map" in pics:
        f = pics["estimated_map"].get("found") or {}
        rv.append("<p>Estimated map end points: " + esc("; ".join(
            f"{k}: {v['matched']} ({v['how']})" if v else f"{k}: not found" for k, v in f.items())) + "</p>")
    rv.append(f"<p>Approve: <code>uv run tracker news approve {esc(story['id'])}</code> · reject: "
              f"<code>uv run tracker news reject {esc(story['id'])} --why \"...\"</code></p></details>")
    out += rv
    out.append("</article>")
    return "\n".join(out)


def page(title: str, body: str) -> str:
    return (f'<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" '
            f'content="width=device-width,initial-scale=1"><meta name="robots" content="noindex"><title>{esc(title)}</title>'
            f"<style>{_fonts()}{CSS}</style></head><body><header class=\"site\"><b>Kaam Chalu Hai</b>"
            f"<span>News · drafts for review, not published</span></header><main>{body}</main></body></html>")


def render(engine, ctx: Ctx, stories: list[dict], out_dir: Path, *, notes: list[str] | None = None, log=print) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "pictures").mkdir(exist_ok=True)
    items, blocks = [], []
    for s in stories:
        row = news_ai.latest_article(engine, s["id"])
        if not row or not row.get("article"):
            log(f"preview: {s['id']} has no draft yet")
            continue
        research = news_ai.stored_research(engine, s["id"])
        pics = pictures(ctx, engine, s, row["article"], log=log)
        for k, v in pics.items():
            if v.get("png"):
                (out_dir / "pictures" / f"{s['id']}-{k}.png").write_bytes(v["png"])
            else:
                (out_dir / "pictures" / f"{s['id']}-{k}.svg").write_text(v["svg"], encoding="utf-8")
        block = article_html(s, row, research, pics, links=news_links.find(s, row["article"], files=ctx.files))
        blocks.append(block)
        (out_dir / f"{s['id']}.html").write_text(page(row["article"]["headline"], block), encoding="utf-8")
        a = row["article"]
        items.append(f'<li><a href="#{esc(s["id"])}"><div class="kick">{esc(SECTOR.get(s["sector"]))} · '
                     f'{esc(LABEL.get(s["type"]))}</div><h3>{esc(a["headline"])}</h3><p>{esc(a["dek"])}</p>'
                     f'<p>{esc(date_text(s.get("event_date")))} · '
                     f'{"checked, passed" if row["status"] == "ok" else "dropped by the checker (shown for review)"}'
                     f'</p></a></li>')
    note = ('<div class="note">Draft articles written by the pipeline from this week\'s tracker events: detected by '
            'rules, researched, written and checked by Claude Code, pictures drawn by code from our own data. Nothing '
            'here is published; each article waits for the owner\'s approval.</div>')
    if notes:
        note += ('<details class="review" open><summary>Notes on this run</summary><ul>' +
                 "".join(f"<li>{esc(n)}</li>" for n in notes) + "</ul></details>")
    body = note + '<h2>News</h2><div class="list"><ul>' + "".join(items) + "</ul></div>" + "".join(blocks)
    idx = out_dir / "index.html"
    idx.write_text(page("Kaam Chalu Hai news: drafts", body), encoding="utf-8")
    return idx
