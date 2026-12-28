"""Traced lines for every project (owner, 20-Dec-2026: "Yes trace all the lines"): the checks every new line passes
(length against the official one, ends at the named places, no jumps, no zigzag), the names a record gives its ends,
a highway along its own NH between them, a railway between its stations, an expressway's packages cut from its own
mapped line by their chainage, and what the exports draw (a traced line, never a straight one)."""
from __future__ import annotations

import json

from sqlalchemy import create_engine

from infra_tracker import picture_context as PC
from infra_tracker import route_traces as RT

E5 = PC.E5


def _f(pts):
    return PC.flat(pts)


def _country() -> PC.Context:
    """NH 27 runs Alpha - Bravo along a bend (~27 km, two ways end to end); a straighter state road (SH 9) cuts across;
    a railway Alpha Jn - Delta (21 km) through Echo; villages and towns at the ends."""
    nh = [(80.00, 26.00), (80.05, 26.05), (80.10, 26.08), (80.15, 26.05), (80.20, 26.00)]
    return PC.Context({
        "places": [["Alpha", 1, round(80.0 * E5), round(26.004 * E5), {}],
                   ["Bravo", 1, round(80.2 * E5), round(25.996 * E5), {}],
                   ["Bravo", 3, round(84.2 * E5), round(22.0 * E5), {}],        # another Bravo, far away
                   ["Karimganj", 1, round(80.1 * E5), round(26.083 * E5), {}]],
        "roads": [[0, "NH27", "", _f(nh[:3])], [0, "NH 27", "", _f(nh[2:])],
                  [1, "SH9", "", _f([(80.00, 26.00), (80.10, 25.99), (80.20, 26.00)])]],
        "rail": {"edges": [[1, 2, 0, 10500, _f([(80.0, 25.95), (80.1, 25.95)])],
                           [2, 3, 0, 10500, _f([(80.1, 25.95), (80.2, 25.95)])]],
                 "stations": [["Alpha Jn", "", "ALJ", round(80.0 * E5), round(25.95 * E5), "station", 1],
                              ["Echo", "", "ECH", round(80.1 * E5), round(25.95 * E5), "halt", 2],
                              ["Godhra", "", "GDA", round(80.2 * E5), round(25.95 * E5), "station", 3]]}})


# ---------------------------------------------------------------------------------------------- the checks
def test_a_line_is_kept_only_within_twenty_percent_of_its_official_length():
    line = [[80.0, 26.0], [80.1, 26.0]]                 # ~10 km
    assert RT.check([line], 10.5).ok
    ck = RT.check([line], 14.0)
    assert not ck.ok and ck.reason.startswith("length") and "20%" in ck.reason
    assert RT.check([line], 8.6).ok and not RT.check([line], 7.0).ok


def test_its_ends_must_be_near_the_places_named():
    line = [[80.0, 26.0], [80.1, 26.0]]
    assert RT.check([line], None, [("Alpha", (80.0, 26.01)), ("Bravo", (80.1, 26.0))]).ok
    ck = RT.check([line], None, [("Alpha", (80.0, 26.2))])           # 22 km away
    assert not ck.ok and ck.reason.startswith("end") and "Alpha" in ck.reason


def test_a_jump_or_a_zigzag_is_rejected():
    a, b = [[80.0, 26.0], [80.05, 26.0]], [[80.08, 26.0], [80.12, 26.0]]   # a 3 km gap
    ck = RT.check([a, b], None)
    assert not ck.ok and ck.reason.startswith("jump")
    assert RT.check([a, b], None, pieces=True).ok                         # stretches a name gives apart: no jump
    zig = [[80.0, 26.0], [80.05, 26.0], [80.0, 26.0004], [80.05, 26.0008], [80.0, 26.0012]]
    ck = RT.check([zig], None)
    assert not ck.ok and ck.reason.startswith("zigzag")


def test_a_spike_at_an_end_is_cut_away():
    """A route that ran 2 km past its end and came back on the other track: the out-and-back goes."""
    line = [[80.0, 26.0], [80.1, 26.0], [80.12, 26.0], [80.1, 26.0001]]
    out = RT.despike(line)
    assert RT.line_km(out) < RT.line_km(line) - 3 and RT.retraces(out) == 0
    plain = [[80.0, 26.0], [80.1, 26.0]]
    assert RT.despike(plain) == plain


# ---------------------------------------------------------------------------------------------- names
def test_the_ends_a_highway_record_names():
    assert RT.end_pairs("Widening/Improvement to 4-Lane with Paved Shoulder from km 0+800 (Kandulijan Gaon) to km "
                        "27+701 (Simen Chapori) of NH-515 in the State of Assam")[0] == ("Kandulijan Gaon", "Simen Chapori")
    assert ("Choithar", "Marrem Khullen") in RT.end_pairs(
        "Widening/Improvement to 2 lane with earthen shoulder of Choithar to Marrem Khullen section of NH-202")
    assert RT.end_pairs("Rehabilitation and upgradation to four lane road from km 70.500 to km 78.600 of NH- 92") == []
    # a state is not an end; a capital I read as l is mended
    assert all("Nagaland" not in p for p in RT.end_pairs("Construction of 2 laning of Akash bridge - Jessami section "
                                                         "of NH-202 in Nagaland- Manipur"))
    assert RT.end_pairs("Widening to 2 Lane of lmphal to Jiribam section of NH-37")[0][0] == "Imphal"


def test_a_place_found_under_another_spelling_near_the_road():
    gaz = RT.Gazetteer(_country(), None, geonames=False)
    cells = RT.line_cells([[[80.0, 26.0], [80.1, 26.08], [80.2, 26.0]]])
    assert [p.name for p in gaz.along("Karimgani", cells)] == ["Karimganj"]       # a typo in the record
    assert [p.name for p in gaz.along("Bravo", cells)] == ["Bravo"]                # not the far-away Bravo
    assert gaz.along("Zulu", cells) == []
    assert RT.similar("kayankulam", "kayamkulam") and not RT.similar("bahali", "bhadli")


def test_an_expressway_package_names_its_chainage_and_villages():
    got = RT.package_facts("| 1 | Chainage (-)0+790 to Chainage 49+700 (Gonda, district Chitrakoot to Manokhar, up to "
                           "district Banda) | 50.490 |")
    assert got == {"km": (0.79, 49.7), "places": ("Gonda", "Manokhar")}
    got = RT.package_facts("Package-12, from Km. 532.094 to Km. 577.739 in section-Village Pathare Kh. To Village Sonari")
    assert got["km"] == (532.094, 577.739) and got["places"] == ("Pathare Kh", "Sonari")


# ---------------------------------------------------------------------------------------------- tracing
def _hw_row(name, km=None, nh="27", states=None):
    return {"id": "morth:1", "public_id": "morth-1", "agency": "MoRTH", "name": name, "nh": nh, "length_km": km,
            "states": states or []}


def test_a_highway_is_traced_along_its_own_nh_between_its_named_places():
    pc = _country()
    hw = RT.Highways(pc, RT.Gazetteer(pc, None, geonames=False))
    res = hw.trace(_hw_row("4-laning of Alpha to Bravo section of NH-27", km=26.5), "morth")
    assert res.ok and res.basis == "osm_road" and res.via == "NH27"
    assert 25 < res.km < 29 and max(p[1] for p in res.lines[0]) > 26.07           # along the bend, not across
    assert [e["name"] for e in res.ends] == ["Alpha", "Bravo"]


def test_no_line_when_the_length_does_not_agree_or_the_record_names_no_places():
    pc = _country()
    hw = RT.Highways(pc, RT.Gazetteer(pc, None, geonames=False))
    res = hw.trace(_hw_row("4-laning of Alpha to Bravo section of NH-27", km=12.0), "morth")
    assert not res.ok and res.stage == "check" and res.lines == [] and "length" in res.reason
    res = hw.trace(_hw_row("Strengthening from km 10 to km 30 of NH-27", km=20.0), "morth")
    assert not res.ok and res.stage == "no_places"
    res = hw.trace(_hw_row("Bridge at km 12.300 of NH-27", km=0.2), "morth")
    assert not res.ok and res.stage == "structure"


def test_a_railway_is_traced_between_its_stations():
    pc = _country()
    rl = RT.Rail(pc, RT.Gazetteer(pc, None, geonames=False))
    row = {"id": "rail:1", "public_id": "rail-1", "name": "Alpha – Godhara doubling", "kind": "doubling",
           "length_km": 21.0, "states": [], "status_key": "under_construction", "geometry": None, "geometry_info": None}
    res = rl.trace(row)                                  # "Godhara" is Godhra: a spelling of a station's name
    assert res.ok and res.basis == "osm_rail" and 19.5 < res.km < 22.5
    assert {e["name"] for e in res.ends} == {"Alpha Jn", "Godhra"}
    assert [s["name"] for s in res.metrics["stations"]] == ["Alpha Jn", "Echo", "Godhra"]
    row["length_km"] = 40.0                              # the published length counts something else: no line
    res = rl.trace(row)
    assert not res.ok and res.stage == "check"


def test_an_expressway_is_cut_into_its_packages_by_chainage():
    """Both carriageways mapped (two lines 30 m apart), the packages' chainage published; chainage 0 at the start."""
    a = [[80.0 + 0.01 * i, 26.0] for i in range(31)]                  # ~30 km east-west
    b = [[x, y + 0.0003] for x, y in a]
    parent = {"id": "sx:x", "public_id": "sx-x", "length_km": 30.0, "states": [],
              "geometry": {"type": "MultiLineString", "coordinates": [a[:16], a[15:], b[::-1]]}}
    pkgs = [{"id": "sx:x/package-1", "public_id": "sx-x-package-1", "length_km": 10.0, "attrs": {"package_no": 1}},
            {"id": "sx:x/package-2", "public_id": "sx-x-package-2", "length_km": 20.0, "attrs": {"package_no": 2}}]
    facts = [{"project_key": "sx:x/package-1", "field": "package", "value": "sx:x/package-1",
              "evidence": "Chainage 0+000 to Chainage 10+000 (Bravo to Charlie)", "source_url": "https://agency.example"},
             {"project_key": "sx:x/package-2", "field": "package", "value": "sx:x/package-2",
              "evidence": "Chainage 10+000 to Chainage 30+000", "source_url": "https://agency.example"},
             {"project_key": "sx:x", "field": "start_point", "value": "Near village Bravo",
              "evidence": "Starting point: Near village Bravo", "source_url": "https://agency.example"}]
    pc = PC.Context({"places": [["Bravo", 3, round(80.3 * E5), round(26.001 * E5), {}],
                                ["Charlie", 3, round(80.2 * E5), round(26.001 * E5), {}]]})
    out = RT.Expressways(RT.Gazetteer(pc, None, geonames=False)).trace(parent, pkgs, facts)
    p1, p2 = out
    assert p1.ok and p2.ok and p1.basis == "project"
    assert abs(p1.km - 10) < 1 and abs(p2.km - 20) < 1.5
    assert p1.lines[0][0][0] > 80.29                                   # chainage 0 at Bravo, the east end
    assert p1.metrics["places_found"] == ["Bravo", "Charlie"]


# ---------------------------------------------------------------------------------------------- the exports
def _engine(tmp_path):
    from infra_tracker import enrich_store as es
    eng = create_engine(f"sqlite:///{tmp_path / 't.db'}")
    es.enrich_metadata.create_all(eng)
    RT.ensure_tables(eng)
    return eng


def _put(eng, **kw):
    row = {"registry_id": "x", "public_id": "x", "grp": "morth", "ok": True, "basis": "osm_road", "via": "NH27",
           "approximate": False, "geometry": None, "km": 10.0, "official_km": 10.0, "ends": None, "stage": None,
           "reason": None, "metrics": "{}", "context": "test", "version": RT.VERSION, "made_at": "2026-12-20"}
    row.update(kw)
    with eng.begin() as conn:
        conn.execute(RT.route_traces.insert().values(**row))


def test_the_export_draws_traced_lines_and_never_a_straight_one(tmp_path):
    from infra_tracker import enrich_store as es
    eng = _engine(tmp_path)
    line = {"type": "LineString", "coordinates": [[80.0, 26.0], [80.05, 26.05], [80.1, 26.0]]}
    straight = {"type": "LineString", "coordinates": [[81.0, 26.0], [81.1, 26.0]]}
    with eng.begin() as conn:
        for rid, method, g in (("morth:straight", "endpoints_geonames", straight), ("morth:nn", "nh_network", line)):
            conn.execute(es.corridor_routes.insert().values(registry_id=rid, public_id=rid, method=method,
                                                            geometry=json.dumps(g), confidence=0.4, note="n",
                                                            inputs="{}", updated_at="2026-12-20"))
    with eng.connect() as conn:
        got = RT.highway_routes(conn)
    assert set(got) == {"morth:nn"}                     # nothing traced yet: the NH-map line stays, the straight goes
    _put(eng, registry_id="morth:t", public_id="morth-t", geometry=json.dumps(line),
         ends=json.dumps([{"name": "Alpha", "lon": 80.0, "lat": 26.0}, {"name": "Bravo", "lon": 80.1, "lat": 26.0}]))
    _put(eng, registry_id="morth:nn", public_id="morth-nn", ok=False, stage="check", reason="length 20 km against 10")
    with eng.connect() as conn:
        got = RT.highway_routes(conn)
    assert set(got) == {"morth:t"} and got["morth:t"]["traced"] is True        # a rejected record: no line at all
    assert "NH 27" in got["morth:t"]["note"] and "Alpha" in got["morth:t"]["note"]


def test_rail_rows_take_their_traced_line_and_lose_a_straight_one(tmp_path):
    eng = _engine(tmp_path)
    line = {"type": "LineString", "coordinates": [[80.0, 25.95], [80.1, 25.95], [80.2, 25.95]]}
    _put(eng, registry_id="rail:a", public_id="rail-a", grp="rail", basis="osm_rail", via="railway",
         geometry=json.dumps(line), metrics=json.dumps({"stations": [
             {"name": "Alpha Jn", "lon": 80.0, "lat": 25.95, "km": 0, "end": True},
             {"name": "Godhra", "lon": 80.2, "lat": 25.95, "km": 21, "end": True}]}))
    _put(eng, registry_id="rail:b", public_id="rail-b", grp="rail", ok=False, stage="route", reason="goes round")
    straight = json.dumps({"type": "LineString", "coordinates": [[81.0, 26.0], [81.2, 26.0]]})
    rows = [{"id": "rail:a", "geometry": straight, "geometry_info": {"approximate": True, "stations": []}},
            {"id": "rail:b", "geometry": straight,
             "geometry_info": {"approximate": True, "stations": [{"name": "P"}, {"name": "Q"}]}},
            {"id": "rail:c", "geometry": straight, "geometry_info": {"approximate": False}}]
    with eng.connect() as conn:
        n = RT.overlay_rail(conn, rows)
    assert n == {"traced": 1, "straight_dropped": 1, "ends": 1}
    assert json.loads(rows[0]["geometry"]) == line and rows[0]["geometry_info"]["method"] == "osm_route"
    assert rows[0]["geometry_info"]["approximate"] is False
    assert rows[1]["geometry"] is None and rows[1]["geometry_info"]["method"] == "ends"
    assert [e["name"] for e in rows[1]["geometry_info"]["ends"]] == ["P", "Q"]
    assert rows[2]["geometry"] == straight                               # an OpenStreetMap corridor of its own


def test_a_rail_picture_draws_the_traced_line_or_the_end_stations_alone():
    from infra_tracker import route_pictures as R
    card = {"id": "rail-a", "name": "Alpha – Godhra doubling", "facts": {"length_km": 21},
            "geometry": {"type": "LineString", "coordinates": [[80.0, 25.95], [80.2, 25.95]]},
            "geometry_info": {"method": "osm_route", "km": 21.0, "along": [
                {"name": "Alpha Jn", "lon": 80.0, "lat": 25.95, "km": 0, "end": True},
                {"name": "Godhra", "lon": 80.2, "lat": 25.95, "km": 21, "end": True}]}}
    rt = R.card_route(card)
    assert rt is not None and rt.km == 21.0 and rt.ends == ("Alpha Jn", "Godhra")
    spec = R.rail_spec(card, rt)
    assert spec["own"] and not spec["own"][0].get("dash")
    ends = {"id": "rail-b", "name": "P – Q new line", "facts": {}, "geometry": None,
            "geometry_info": {"method": "ends", "ends": [{"name": "P", "lon": 80.0, "lat": 26.0},
                                                         {"name": "Q", "lon": 80.3, "lat": 26.1}]}}
    spec = R.rail_spec(ends, None)
    assert spec["own"] == [] and len(spec["focus"]) == 2 and len(spec["stations"]) == 2
    svg, w, h = R.picture(spec, _country())
    assert "<path" in svg and ">P<" in svg.replace("</tspan>", "<") or "P" in svg
