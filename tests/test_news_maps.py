"""Traced news maps (owner, 19-Dec-2026: "Maps are bad" -> "I would prefer traced maps" -> "Like with metro guy"):
routing along the road that carries the story's highway number (news_trace.RoadNet), the length check, a stretch
centred on its town, a railway between stations, a trace stored from a document; the names a record gives its
stretch; what a story's map draws (news_maps.plan) and the picture's phone-sized drawing (route_pictures.picture)."""
from __future__ import annotations

import json
import math
import re
from datetime import date
from pathlib import Path

from infra_tracker import news_detect as N, news_maps as M, news_trace as T, picture_context as PC
from infra_tracker import route_pictures as R
from infra_tracker.corridor_style2 import Lab

E5 = PC.E5


def _f(pts):
    return PC.flat(pts)


def _country() -> PC.Context:
    """NH 27 runs Alpha - Bravo along a bend (about 27 km); a straighter state road (SH 9) cuts across (about
    20 km); a village road joins NH 27 near Charlie; a railway Alpha - Delta; towns at both ends."""
    nh = [(80.00, 26.00), (80.05, 26.05), (80.10, 26.08), (80.15, 26.05), (80.20, 26.00)]
    return PC.Context({
        "places": [["Alpha", 1, round(80.0 * E5), round(26.004 * E5), {}],
                   ["Bravo", 1, round(80.2 * E5), round(25.996 * E5), {}],
                   ["Charlie", 3, round(80.1 * E5), round(26.09 * E5), {}]],
        # NH 27 in two ways that meet end to end; the state road shares the end nodes
        "roads": [[0, "NH27", "", _f(nh[:3])], [0, "NH 27", "", _f(nh[2:])],
                  [1, "SH9", "", _f([(80.00, 26.00), (80.10, 25.99), (80.20, 26.00)])],
                  # a road whose end meets NH 27 between its vertices (the shared node simplified away), 20 m off
                  [2, "", "Charlie Road", _f([(80.10, 26.0802), (80.10, 26.12)])]],
        "rail": {"edges": [[1, 2, 0, 10500, _f([(80.0, 25.95), (80.1, 25.95)])],
                           [2, 3, 0, 10500, _f([(80.1, 25.95), (80.2, 25.95)])]],
                 "stations": [["Alpha Jn", "", "ALJ", round(80.0 * E5), round(25.95 * E5), "station", 1],
                              ["Delta", "", "DLT", round(80.2 * E5), round(25.95 * E5), "station", 3]]}})


# ---------------------------------------------------------------------------------------------- tracing
def test_highway_numbers_read_the_way_signs_do():
    assert T.ref_keys("NH202 / 102A") == {"NH202", "NH102A"}
    assert T.ref_keys("NH-31D") == T.ref_keys("31D") == T.ref_keys("NH 31D") == {"NH31D"}
    assert T.ref_keys("NE-4") == {"NE4"} and T.ref_keys("716, 71") == {"NH716", "NH71"}
    assert T.ref_keys("130 CD") == {"NH130CD"} and T.ref_label("NH227A") == "NH 227A"


def test_a_widening_is_traced_along_its_own_highway():
    """The way along NH 27 (its own number), not the shorter state road; the trace keeps the ref's bend."""
    pc = _country()
    logs: list[str] = []
    tr = T.trace_road(pc, (80.0, 26.004), (80.2, 25.996), {"NH27"}, stated_km=25, log=logs.append)
    assert tr is not None and tr.basis == "osm_road" and tr.on_ref == 1.0 and not tr.dashed
    assert 26 < tr.km < 28 and max(p[1] for p in tr.coords) > 26.07          # over the bend, not across
    # the state road's number: the straighter way
    tr2 = T.trace_road(pc, (80.0, 26.004), (80.2, 25.996), {"SH9"}, log=logs.append)
    assert tr2 is not None and tr2.km < 22 and max(p[1] for p in tr2.coords) < 26.01


def test_a_trace_is_kept_only_when_its_length_agrees():
    pc = _country()
    logs: list[str] = []
    assert T.trace_road(pc, (80.0, 26.004), (80.2, 25.996), {"NH27"}, stated_km=12, log=logs.append) is None
    assert "outside 25%" in logs[-1] and "no line" in logs[-1]
    # an end far from the highway: no line either
    assert T.trace_road(pc, (80.0, 26.004), (80.6, 26.6), {"NH27"}, log=logs.append) is None
    assert "not near NH27" in logs[-1]
    # a highway no way of which joins the two ends
    assert T.trace_road(pc, (80.0, 26.004), (80.2, 25.996), {"NH99"}, log=logs.append) is None


def test_a_road_end_meets_the_highway_its_node_simplified_away():
    net = T.RoadNet(_country(), (79.9, 25.9, 80.3, 26.2))
    a = net.nearest((80.10, 26.12), 0.1)
    b = net.nearest((80.0, 26.0), 0.1)
    got = net.route(a, b, {"NH27"})
    assert got is not None and got[1] > 10                     # Charlie Road -> NH 27 -> Alpha


def test_a_town_stretch_is_centred_on_its_town():
    """'2.88 km in Peren town': the highway either side of the point nearest the town, half the length each way."""
    pc = _country()
    tr = T.trace_centred(pc, (80.1, 26.09), {"NH27"}, 3.0)
    assert tr is not None and abs(tr.km - 3.0) < 0.15
    mid = tr.coords[len(tr.coords) // 2]
    assert T.km_between(mid, (80.10, 26.08)) < 1.2
    assert T.trace_centred(pc, (80.5, 26.5), {"NH27"}, 3.0, log=lambda *_: None) is None   # no highway by the town


def test_a_railway_is_traced_between_its_stations():
    pc = _country()
    tr = T.trace_rail(pc, (80.0, 25.951), (80.2, 25.951), stated_km=21)
    assert tr is not None and tr.basis == "osm_rail" and 20 < tr.km < 22
    assert T.trace_rail(pc, (80.0, 25.951), (80.2, 25.951), stated_km=60, log=lambda *_: None) is None


def test_a_trace_stored_from_a_document_is_dashed_and_checked():
    pts = [[76.97598, 28.235], [76.98194, 28.21788], [76.98317, 28.2066], [76.97744, 28.20287]]
    tr = T.stored({"points": pts, "source": "HRIDC's ESIA addendum (Feb 2025)", "kind": "document"})
    assert tr.dashed and tr.basis == "document" and 3.5 < tr.km < 4.5
    assert T.checked(tr, 4.61) is tr
    assert T.checked(tr, 9.0, log=lambda *_: None) is None
    assert T.stored({"points": [[1, 2]]}) is None and T.stored(None) is None
    # one we traced along OpenStreetMap is solid
    assert not T.stored({"points": pts, "kind": "osm_road"}).dashed


# ---------------------------------------------------------------------------------------------- names
def test_the_names_a_record_gives_its_stretch():
    S = M.stretch_sections
    assert S("6L of Hatibena - Badakumari Section from Km 146.50 to km 179.00 of NH-130-CD (Package – OD-2)") == \
        [["Hatibena", "Badakumari"]]
    assert S("Vadodara Mumbai Expressway (Jujuwa - Gandeva) from Km. 154.600 to Km. 190.000") == [["Jujuwa", "Gandeva"]]
    assert S("Dhupguri-End of Falakata Bypass (Pkg IIB)") == [["Dhupguri", "Falakata"]]
    assert S("Start of Kollam Bypass - Kadambattukonam") == [["Kollam", "Kadambattukonam"]]
    assert S("... of NH-227A near Sikriganj to Barhalganj in the State of UP on EPC Mode.")[0] == ["Sikriganj", "Barhalganj"]
    assert S("2 lane of Marrem Khullen to Jessami section of NH-202 of Imphal - Ukhrul - Jessami Economic Corridor "
             "from Design Chainage km 95.700 to km 140.180") == [["Marrem Khullen", "Jessami"]]
    assert S("for NH- 965DD from Pacharal-Mandangad-Mhapral-Rajewadi Upto Junction of NH-66 Ch-22700 to 75100 Km") == \
        [["Pacharal", "Mandangad", "Mhapral", "Rajewadi"]]
    # a border is no place; two stretches in one package
    assert S("4 Lane from TN/AP Border (Design Chainage Km 61+51) to Puttur (Design Chainage Km 81+540) of NH-716 & "
             "6 Lane with Paved Shoulders from Mallavaram to Renigunta") == [["Puttur"], ["Mallavaram", "Renigunta"]]
    assert S("6L Elevated Kona Expressway from Km. 0.145 to Km. 7.337 of NH-117") == []
    # a tender's "A–B" names a power line as often as a stretch: only its "from ... to ..."
    assert S("(a) 132 kV Simhachalam–Gajuwaka circuit-2", chains=False) == []


# ---------------------------------------------------------------------------------------------- the plan
def _ctx(tmp_path: Path, cards: dict | None = None) -> N.Ctx:
    for rel, card in (cards or {}).items():
        p = tmp_path / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(card))
    geo = tmp_path / "geo"
    geo.mkdir(exist_ok=True)
    ring = [[79.5, 25.5], [80.7, 25.5], [80.7, 26.6], [79.5, 26.6], [79.5, 25.5]]
    geo.joinpath("states.geojson").write_text(json.dumps({"type": "FeatureCollection", "features": [
        {"type": "Feature", "properties": {"slug": "uttar-pradesh", "name": "Uttar Pradesh"},
         "geometry": {"type": "Polygon", "coordinates": [ring]}}]}))
    return N.Ctx(tmp_path, None, date(2026, 12, 19), cfg={"detect": dict(N.DEFAULTS), "official_hosts": []})


def _road_story(**map_) -> dict:
    return {"id": "s9", "sector": "road", "type": "newly_late", "states": ["uttar-pradesh"], "projects": [],
            "facts": {"items": [], "lines": []}, "map": map_}


def test_a_story_s_road_is_traced_between_the_places_it_names(tmp_path):
    ctx = _ctx(tmp_path)
    story = _road_story(route={"kind": "road", "ref": "NH 27", "km": 25,
                               "ends": [{"name": "Alpha", "lon": 80.0, "lat": 26.004},
                                        {"name": "Bravo", "lon": 80.2, "lat": 25.996}]})
    p = M.plan(ctx, story, _country(), log=lambda *_: None)
    assert p["basis"] == "osm_road" and p["lines"] and not p["lines"][0]["dash"] and p["ref"] == "NH 27"
    assert [lb["name"] for lb in p["labels"]] == ["Alpha", "Bravo"] and len(p["ends"]) == 2
    assert "along NH 27 as OpenStreetMap maps it" in M.caption_of(p, story)
    # stated far shorter: no line, and why
    story["map"]["route"]["km"] = 10
    p = M.plan(ctx, story, _country(), log=lambda *_: None)
    assert p["lines"] == [] and p["basis"] == "places" and any("outside 25%" in w for w in p["why"])
    assert [lb["name"] for lb in p["labels"]] == ["Alpha", "Bravo"]        # the ends still named


def test_two_ends_without_a_road_are_named_not_joined(tmp_path):
    """No road number, no railway: the two places, no straight line between them (owner, 19-Dec-2026)."""
    ctx = _ctx(tmp_path)
    story = _road_story(places=[{"name": "Deesa", "lon": 80.0, "lat": 26.3, "sub": "Banaskantha district"},
                                {"name": "Pipavav Port", "lon": 80.4, "lat": 25.7}], caption="Route not yet published.")
    p = M.plan(ctx, story, _country(), log=lambda *_: None)
    assert p["lines"] == [] and [lb["name"] for lb in p["labels"]] == ["Deesa", "Pipavav Port"]
    assert M.caption_of(p, story) == "Route not yet published."


def test_a_package_s_ends_are_named_by_its_chainage(tmp_path):
    """'Hatibena - Badakumari ... from Km 146.50 to km 179.00': neither village is on the map, but the corridor's
    neighbouring packages say which end is km 146.5, so the first name goes there."""
    pkg = {"id": "p2", "name": "6L of Hatibena - Badakumari Section from Km 146.50 to km 179.00 of NH-130-CD",
           "facts": {"nh_numbers": ["130CD"], "length_km": 24},
           "corridor": {"id": "corridor-x", "km_from": 146.5, "km_to": 170.5, "chain_ref": "main"},
           "geometry": {"type": "LineString", "coordinates": [[80.0, 26.0], [80.1, 26.1], [80.2, 26.2]]}}
    prev = {"id": "p1", "geometry": {"type": "LineString", "coordinates": [[79.9, 25.9], [80.0, 26.0]]}}
    nxt = {"id": "p3", "geometry": {"type": "LineString", "coordinates": [[80.2, 26.2], [80.3, 26.3]]}}
    cor = {"id": "corridor-x", "packages": [{"id": "p1", "km_from": 120, "km_to": 146.5, "chain": "main"},
                                            {"id": "p2", "km_from": 146.5, "km_to": 170.5, "chain": "main"},
                                            {"id": "p3", "km_from": 170.5, "km_to": 200, "chain": "main"}]}
    ctx = _ctx(tmp_path, {"projects/p1.json": prev, "projects/p2.json": pkg, "projects/p3.json": nxt,
                          "projects/corridor-x.json": cor})
    story = {**_road_story(), "projects": [{"kind": "highway", "id": "p2"}, {"kind": "corridor", "id": "corridor-x"}]}
    p = M.plan(ctx, story, _country(), log=lambda *_: None)
    assert p["basis"] == "project" and p["ref"] == "NH 130CD" and p["others"]
    by = {lb["name"]: (lb["lon"], lb["lat"], lb["kind"]) for lb in p["labels"]}
    assert by["Hatibena"][:2] == (80.0, 26.0) and by["Badakumari"][:2] == (80.2, 26.2) and by["Hatibena"][2] == "end"
    assert M._title(p, story, {"headline": "h"}) == "Hatibena – Badakumari"


def test_a_section_s_far_ends_are_not_a_short_package_s(tmp_path):
    """'Haridwar – Nagina section' names the 50 km section a 3 km package is part of: Haridwar, found 17 km off,
    is not this package's end."""
    pkg = {"id": "h1", "name": "4L of Alpha – Bravo section (Design Ch. LME from km 13.829 to km 17.110)",
           "facts": {"nh_numbers": ["27"]},
           "geometry": {"type": "LineString", "coordinates": [[80.08, 26.10], [80.10, 26.12]]}}
    ctx = _ctx(tmp_path, {"projects/h1.json": pkg})
    story = {**_road_story(), "projects": [{"kind": "highway", "id": "h1"}]}
    p = M.plan(ctx, story, _country(), log=lambda *_: None)
    assert p["lines"] and not any(lb["name"] in ("Alpha", "Bravo") for lb in p["labels"])


# ---------------------------------------------------------------------------------------------- the picture
def test_the_news_map_is_drawn_for_a_phone(tmp_path):
    ctx = _ctx(tmp_path)
    story = _road_story(route={"kind": "road", "ref": "NH 27", "km": 25,
                               "ends": [{"name": "Alpha", "lon": 80.0, "lat": 26.004},
                                        {"name": "Bravo", "lon": 80.2, "lat": 25.996}]})
    pc = _country()
    p = M.plan(ctx, story, pc, log=lambda *_: None)
    spec = M.spec_for(ctx, story, {"headline": "h"}, p, size=M._size_for(p))
    svg, w, h = R.picture(spec, pc)
    assert (w, h) == (960, 900) and 'viewBox="0 0 640 600"' in svg            # near-square, shown 1.5 times
    assert ">Alpha<" in svg and ">Bravo<" in svg and ">NH 27<" in svg          # the story's places, its number
    assert ">UTTAR PRADESH<" in svg                                             # the locator's state
    assert 'stroke="#c2410c" stroke-width="2.2"' in svg                         # the locator's box
    # every text starts inside the frame
    for x, y in re.findall(r'<text x="([\d.-]+)" y="([\d.-]+)"', svg):
        assert 0 <= float(x) <= 640 and 0 <= float(y) <= 600


def _furniture_hits(svg: str, pts: list[tuple[float, float]]) -> list[tuple]:
    """the points that sit under the title chip, the legend or the scale drawn in the SVG"""
    boxes = []
    for x, y, bw, bh in re.findall(r'<rect x="([\d.]+)" y="([\d.]+)" width="([\d.]+)" height="([\d.]+)" '
                                   r'rx="(?:8|12|17|11)"', svg):
        boxes.append((float(x), float(y), float(x) + float(bw), float(y) + float(bh)))
    return [(p, b) for p in pts for b in boxes if b[0] - 8 < p[0] < b[2] + 8 and b[1] - 8 < p[1] < b[3] + 8]


def test_the_line_s_ends_and_places_stay_clear_of_the_legend_and_chips(tmp_path):
    """19-Dec-2026, the Namo Shakti map: a line that runs to the bottom of the frame ended under the legend, its end
    mark hidden there and 'Pipavav Port' named with no mark beside it. The view now moves and widens until every
    end, end mark and place of the story is clear of the title chip, the legend, the scale and the locator; the
    labels stay with their marks."""
    ctx = _ctx(tmp_path)
    line = [[80.0 + 0.03 * i, 25.6 + 0.1 * i] for i in range(11)]          # Pipavav Port (SW) - Deesa (NE)
    story = _road_story(
        trace={"kind": "document", "points": line, "source": "the approved route"},
        places=[{"name": "Deesa", "lon": 80.3, "lat": 26.6, "sub": "Banaskantha district"},
                {"name": "Pipavav Port", "lon": 80.0, "lat": 25.6, "sub": "Amreli district"}],
        title="Namo Shakti Expressway", sub="410 km · approximate: official map not published",
        credit="line: Kaam Chalu Hai, through the towns reported on the approved route", approx=True)
    pc = _country()
    p = M.plan(ctx, story, pc, log=lambda *_: None)
    spec = M.spec_for(ctx, story, {"headline": "h"}, p, size=M._size_for(p))
    assert spec["keep_clear"] and spec["size"] == (600, 750) and spec["legend"]

    def drawn(svg):
        ends = [((float(a) + float(c)) / 2, (float(b) + float(d)) / 2) for a, b, c, d in re.findall(
            r'<path d="M([\d.-]+),([\d.-]+)L([\d.-]+),([\d.-]+)" stroke="#fff" stroke-width="7"', svg)]
        towns = [(float(x), float(y)) for x, y in re.findall(r'<circle cx="([\d.]+)" cy="([\d.]+)" r="6.0"', svg)]
        return ends, towns
    # as drawn before: the south end and its town under the legend
    old, *_ = R.picture({**spec, "keep_clear": False}, pc)
    ends, towns = drawn(old)
    assert len(ends) == 2 and len(towns) == 2 and _furniture_hits(old, ends + towns)
    # now: both ends, both marks and both towns in the clear, each name beside its mark
    svg, w, h = R.picture(spec, pc)
    ends, towns = drawn(svg)
    assert len(ends) == 2 and len(towns) == 2 and _furniture_hits(svg, ends + towns) == []
    assert all(0 < x < 600 and 0 < y < 750 for x, y in ends + towns)
    for name in ("Deesa", "Pipavav Port"):
        tx, ty = (float(v) for v in re.search(r'<text x="([\d.]+)" y="([\d.]+)"[^>]*>' + name + "<", svg).groups())
        assert min(math.dist((tx, ty), t) for t in towns) < 120, name
    # the share card's map (no legend, no locator): clear of the chip and the scale too
    share, *_ = R.picture(M.spec_for(ctx, story, {"headline": "h"}, p, size=M.SHARE_MAP, legend=False, locator=False),
                          pc)
    ends, towns = drawn(share)
    assert len(ends) == 2 and _furniture_hits(share, ends + towns) == []


def test_the_view_is_moved_only_as_far_as_the_furniture_needs():
    """A view with nothing under the chips is left as it is; one with a point under the legend is moved off it."""
    spec = {"own": [{"c": [[80.0, 26.0], [80.2, 26.4]]}], "ends": [], "labels": [], "chip_w": 200, "sub": None,
            "legend": [{"text": "This story", "colour": "#c2410c"}], "credit": "x", "size": (600, 750)}
    box = (79.9, 25.9, 80.3, 26.5)
    v = R.View(box, 600, 750, pad=0.04)
    assert not any(R._under(spec, v, 600, 750, 24).values())
    assert R._clear_view(spec, box, v, 600, 750, 24) is v
    low = R.View((79.95, 25.98, 80.35, 26.5), 600, 750, pad=0.04)            # the south end at the legend
    need = R._under(spec, low, 600, 750, 24)
    assert need["bottom"] > 0 and need["top"] == need["left"] == need["right"] == 0
    moved = R._clear_view(spec, (79.95, 25.98, 80.35, 26.5), low, 600, 750, 24)
    assert not any(R._under(spec, moved, 600, 750, 24).values())
    assert moved.s > low.s * 0.8                                                # moved, not shrunk to nothing


def test_a_story_label_stays_in_the_frame():
    lab = Lab(600, 750)
    lab.boxes.append((0, 0, 600, 750))       # nothing free anywhere: forced, but kept inside
    out = R._story_label(lab, 596, 745, "Kadambattukonam", "", 12)
    x, y = (float(v) for v in re.search(r'<text x="([\d.]+)" y="([\d.]+)"', out).groups())
    assert x + R._tw("Kadambattukonam", 17, True) <= 600 and y <= 750 - 5


def test_the_share_card_nests_the_map_beside_the_facts():
    inner = ('<svg xmlns="http://www.w3.org/2000/svg" width="780" height="630" viewBox="0 0 520 420" '
             'font-family="x"><rect/></svg>')
    svg = M.share_svg(inner, tag="Highways · Work started", facts=[("Now", "Being built")], title="t")
    assert svg.startswith('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1200 630"')
    assert '<svg x="0" y="0" width="780" height="630" viewBox="0 0 520 420"' in svg
    assert ">HIGHWAYS · WORK STARTED<" in svg and ">Being built<" in svg


def test_the_roads_of_today_are_drawn_beside_the_planned_line(tmp_path):
    """Owner, 19 Dec 2026: the planned road and the old routes on one map. A stored map's `today` roads are drawn
    thinner in their own colour, each with a legend line, inside the frame and clear of its boxes."""
    ctx = _ctx(tmp_path)
    old = [[80.0, 26.004], [80.1, 26.08], [80.2, 25.996]]
    story = _road_story(route={"kind": "road", "ref": "NH 27", "km": 25,
                               "ends": [{"name": "Alpha", "lon": 80.0, "lat": 26.004},
                                        {"name": "Bravo", "lon": 80.2, "lat": 25.996}]},
                        today=[{"label": "Today: the old road (about 30 km)", "colour": "#7b4f9d", "lines": [old]},
                               {"label": "no line", "lines": []}])
    pc = _country()
    p = M.plan(ctx, story, pc, log=lambda *_: None)
    spec = M.spec_for(ctx, story, {"headline": "h"}, p, size=M._size_for(p))
    assert [c["colour"] for c in spec["context"]] == ["#7b4f9d"]
    assert [it["text"] for it in spec["legend"]][-1] == "Today: the old road (about 30 km)"
    assert (80.1, 26.08) in spec["keep_points"] and (80.0, 26.004) in spec["keep_points"]
    svg, *_ = R.picture(spec, pc)
    assert 'stroke="#7b4f9d" stroke-width="5"' in svg and "Today: the old road (about 30 km)" in svg


def test_the_live_map_carries_the_picture_s_plan(tmp_path):
    """News 2.4 (owner, 19 Dec 2026: "can't we be drawing in actual maps so that user can zoom in and all"): the plan
    the PNG is drawn from goes to the site as GeoJSON lines (today's roads under the story's own), the places, the
    legend and caption, and a box at least ~8 km across; nothing to draw gives no live map."""
    ctx = _ctx(tmp_path)
    old = [[80.0, 26.004], [80.1, 26.08], [80.2, 25.996]]
    story = _road_story(route={"kind": "road", "ref": "NH 27", "km": 25,
                               "ends": [{"name": "Alpha", "lon": 80.0, "lat": 26.004},
                                        {"name": "Bravo", "lon": 80.2, "lat": 25.996}]},
                        today=[{"label": "Today: the old road", "colour": "#7b4f9d", "lines": [old]}])
    pc = _country()
    p = M.plan(ctx, story, pc, log=lambda *_: None)
    live = M.live_map(p, story)
    roles = [f["properties"]["role"] for f in live["lines"]["features"]]
    assert roles == ["today", "story"]                       # drawn in this order: the story's line on top
    today = live["lines"]["features"][0]["properties"]
    assert today == {"role": "today", "colour": "#7b4f9d", "label": "Today: the old road"}
    assert live["lines"]["features"][1]["properties"]["colour"] == M.STORY
    assert {pl["name"] for pl in live["places"]} >= {"Alpha", "Bravo"}
    assert live["ref"] == "NH 27" and live["caption"] == M.caption_of(p, story)
    assert [it["text"] for it in live["legend"]] == [it["text"] for it in M.legend_of(p, story)]
    w, s_, e, n = live["bbox"]
    assert w <= 80.0 and e >= 80.2 and s_ <= 25.996 and n >= 26.08
    # a short stretch is framed with room around it, never at street level
    bare = {"basis": "osm_road", "kind": "road", "lines": [], "labels": [], "others": [], "ends": [], "ref": None}
    tiny = M.live_map({**bare, "lines": [{"c": [[80.0, 26.0], [80.001, 26.0]], "dash": False}]}, {})
    assert tiny["bbox"][3] - tiny["bbox"][1] >= 0.08 - 1e-9 and tiny["ref"] is None
    assert M.live_map(bare, {}) is None
