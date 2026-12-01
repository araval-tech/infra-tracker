"""Stretch groups (stretch_groups.py, contract 2.22): kind of work, records of one stretch, the lead of a group.

The records are real NHAI Data Lake records (data/tracker.db, the fields the rules read), as plain dicts.
"""

import math

import pytest

from infra_tracker import citizen_export as cx
from infra_tracker import stretch_groups as sg

CURRENT = sg.load_current_numbers()


def _r(pid, name, nh, states, km, mode_raw, mode_key, ptype, cost, loa, status, **extra):
    return {"public_id": pid, "id": pid, "agency": extra.pop("agency", "NHAI"), "name": name, "nh": nh,
            "states": states, "length_km": km, "mode_raw": mode_raw, "mode_key": mode_key, "project_type": ptype,
            "cost_cr": cost, "loa_date": loa, "status": status, **extra}


CIVIL, MAINT = "Regular Civil Works", "Routine/Regular Maintenance Works"

# Ahmedabad-Godhra, NH-47 (old NH-59), km 4.2-122.42, and the next stretch, which states the renumbering
AHMEDABAD_GODHRA = [
    _r("nhai-n-04006-03001-gj", "4L of Ahmedabad-Godhra from km. 04.200 to km. 122.420 of NH-59", "59", ["Gujarat"],
       117.6, "BOT Toll", "bot_toll", CIVIL, 1158.6, "2010-01-11", "completed"),
    _r("nhai-n-04006-03002-gj", "Repair and Maintenance of Ahmedabad-Godhra section from Km. 04.200 to Km. 122.420 "
       "with overlay work at several locations of NH-47", "47", ["Gujarat"], 45.0, "Item Rate", "item_rate", MAINT,
       41.15, "2021-04-26", "completed"),
    _r("nhai-n-04006-03005-gj", "Annual Maintenance and Incident Management of Ahmedabad - Godhra Section from Km. "
       "4.200 to Km.122.420 on NH-47 in the State of Gujarat", "47", ["Gujarat"], 117.6, "Item Rate", "item_rate",
       MAINT, None, "2023-04-03", "completed"),
    _r("nhai-n-04006-03006-gj", "Repair work at risk and cost on Ahmedabad – Godhra section of NH-47 from Km.04.200 to "
       "122.420 in the state of Gujarat on item-rate contract", "NH-47", ["Gujarat"], 118.22, "Item Rate", "item_rate",
       MAINT, None, "2024-11-11", "completed"),
    _r("nhai-n-04006-04001-gj", "4L of Godhra to Gujarat/M.P. Border Section from Km. 129.000 to Km. 215.900 of NH-47 "
       "(Old NH-59)", "47", ["Gujarat"], 87.1, "BOT Toll", "bot_toll", CIVIL, 785.5, "2010-01-01", "completed"),
]

# a terminated contract and its re-award: Southern Ludhiana bypass (same project section, same 25.24 km)
LUDHIANA = [
    _r("nhai-n-04011-04002-pb", "6L of Southern Ludhiana bypass connecting NE-5 and NH-44", "44 , NE-5", ["Punjab"],
       25.24, "HAM", "ham", CIVIL, 956.94, "2022-06-02", "terminated"),
    _r("nhai-n-04011-04005-pb", "Development of 6-lane Greenfield Southern Ludhiana Bypass from intersection with NH-44 "
       "near Village Rajgarh to intersection with Delhi Katra Expressway (NE-5) near Village Ballowal, km 0+000 to km "
       "25+240", "44, NE-5", ["Punjab"], 25.24, "HAM", "ham", CIVIL, 1424.55, "2025-03-13", "under_construction"),
]
# Jetpur-Gondal-Rajkot: the terminated 4-laning, the 6-laning being built, short-term maintenance
JETPUR = [
    _r("nhai-n-02014-02001-gj", "Four Laning of Jetpur - Gondal - Rajkot from km. 117.00 to km. 175.00 and Widening of "
       "Rajkot Bypass from km. 175.00 to km. 185.00", "27", ["Gujarat"], 68.0, "BOT Toll", "bot_toll", CIVIL, 1129.96,
       "2005-01-18", "terminated"),
    _r("nhai-n-02014-02006-gj", "Widening to 6L of Existing 4L Jetpur - Gondal - Rajkot Section from Km. 117.600 to Km. "
       "185.00 on NH-27", "27", ["Gujarat"], 67.4, "EPC", "epc", CIVIL, 2070.44, "2022-03-31", "under_construction"),
    _r("nhai-n-02014-02005-gj", "Short term Improvement and Routine Maintenance of 4L Jetpur –Gondal –Rajkot Section "
       "From Km.117.600 to Km. 185.000 of NH-27", "27", ["Gujarat"], 67.4, "Item Rate", "item_rate", MAINT, 30.61,
       "2021-12-29", "completed"),
]
# Rohtak-Hisar: terminated in 2013, re-awarded twice; none being built now, so the latest leads
ROHTAK_HISAR = [
    _r("nhai-n-04032-02001-hr", "4L of Rohtak - Hisar section from km. 87.00 to km. 170.00 on NH-10 including "
       "connecting link from km. 87.000 (NH-10) to km. 348.000 (NH-71)", "9", ["Haryana"], 98.81, "BOT Toll",
       "bot_toll", CIVIL, 1310.55, "2013-03-25", "terminated"),
    _r("nhai-n-04032-02002-hr", "Four laning of Rohtak to Hisar section of NH-10 (from km 87+000 to km 170+000) "
       "including connecting link from Km 87+000 (NH-10) to Km 348+000 (NH-71) on EPC mode under NHDP Phase III in the "
       "state of Haryana", "9", ["Haryana"], 98.82, "EPC", "epc", MAINT, None, "2022-04-21", "completed"),
    _r("nhai-n-04032-02004-hr", "4 laning of Rohtak-Hisar section of NH-9 (Old NH-10) from Km. 87.000 to Km.170.000 "
       "including connection link from Km 87.000 (NH-10) to Km 348.000 (NH-71)", "09", ["Haryana"], 98.81,
       "Item Rate", "item_rate", MAINT, None, "2024-02-20", "completed"),
]


def _groups(rows, **kw):
    return sg.build_groups(rows, current=CURRENT, cells={}, **kw)


def _group_of(groups, pid):
    return sg.by_record(groups).get(pid)


# ---------------------------------------------------------------------------------------------------- groups
def test_ahmedabad_godhra_is_one_group_led_by_the_4_laning():
    groups = _groups(AHMEDABAD_GODHRA)
    assert len(groups) == 1
    g = groups[0]
    assert set(g["members"]) == {"nhai-n-04006-03001-gj", "nhai-n-04006-03002-gj", "nhai-n-04006-03005-gj",
                                 "nhai-n-04006-03006-gj"}
    assert g["id"] == g["lead"] == "nhai-n-04006-03001-gj"
    assert g["classes"] == {"nhai-n-04006-03001-gj": "construction", "nhai-n-04006-03002-gj": "maintenance",
                            "nhai-n-04006-03005-gj": "maintenance", "nhai-n-04006-03006-gj": "maintenance"}
    # Godhra - MP border (km 129-215.9) is the next stretch of the same road, not this one
    assert _group_of(groups, "nhai-n-04006-04001-gj") is None


def test_old_nh_number_is_read_as_todays():
    """NH-59 runs in Odisha today; in Gujarat it is old NH-59, today's NH-47, as another record says."""
    renum = sg.renumbering(AHMEDABAD_GODHRA)
    assert renum[("Gujarat", "59")] == {"47"}
    assert "47" in sg.roads(AHMEDABAD_GODHRA[0], renum, CURRENT)
    assert "47" not in sg.roads(AHMEDABAD_GODHRA[0], {}, CURRENT)
    # without the record that states "NH-47 (Old NH-59)" the NH numbers differ, but both names give Ahmedabad and
    # Godhra and the same km range: still one stretch
    groups = _groups(AHMEDABAD_GODHRA[:4])
    assert len(groups) == 1 and groups[0]["lead"] == "nhai-n-04006-03001-gj" and len(groups[0]["members"]) == 4
    # with another range (and another project section, so not the same package re-listed) it is not
    moved = [{**AHMEDABAD_GODHRA[0], "public_id": "nhai-n-09999-01001-gj",
              "name": AHMEDABAD_GODHRA[0]["name"].replace("04.200", "10.000")}, *AHMEDABAD_GODHRA[1:4]]
    assert _group_of(_groups(moved), "nhai-n-09999-01001-gj") is None


def test_a_number_current_in_the_state_is_not_reread():
    rows = [_r("a", "4L of X - Y from km 0 to km 50 of NH-48 (Old NH-4)", "48", ["Karnataka"], 50, "EPC", "epc", CIVIL,
               500, "2010-01-01", "completed"),
            _r("b", "Bangalore - Mangalore section of NH-75 (Old NH-48)", "75", ["Karnataka"], 50, "EPC", "epc", CIVIL,
               500, "2010-01-01", "completed")]
    renum = sg.renumbering(rows)
    assert renum[("Karnataka", "48")] == {"75"}
    assert sg.roads(rows[0], renum, CURRENT) == {"48"}  # Karnataka's NH-48 is a current NH


@pytest.mark.parametrize("rows, lead, others", [
    (LUDHIANA, "nhai-n-04011-04005-pb", {"nhai-n-04011-04002-pb"}),
    (JETPUR, "nhai-n-02014-02006-gj", {"nhai-n-02014-02001-gj", "nhai-n-02014-02005-gj"}),
    (ROHTAK_HISAR, "nhai-n-04032-02004-hr", {"nhai-n-04032-02001-hr", "nhai-n-04032-02002-hr"}),
])
def test_reaward_groups_with_the_terminated_contract_and_leads(rows, lead, others):
    groups = _groups(rows)
    assert len(groups) == 1
    g = groups[0]
    assert g["lead"] == lead and set(g["members"]) == {lead} | others
    assert g["members"][0] == lead
    assert g["members"][-1] != lead
    # a terminated contract never leads while another construction record covers the stretch
    assert all(next(r for r in rows if r["public_id"] == g["lead"])["status"] != "terminated" for g in groups)


def test_ludhiana_reaward_is_matched_by_its_project_section():
    sh = sg.pair_shares(LUDHIANA, current=CURRENT, cells={})
    assert sh[("nhai-n-04011-04002-pb", "nhai-n-04011-04005-pb")][2] == "upc"


def test_unrelated_records_on_the_same_nh_do_not_group():
    rows = [
        # NH-48 in Gujarat, km 108.7-192 and km 198-263: the same road, two stretches
        _r("nhai-n-02001-13001-gj", "Six laning of Vadodara-Bharuch Section from km 108.700 to km 192.000", "48",
           ["Gujarat"], 83.3, "BOT Toll", "bot_toll", CIVIL, 660.0, "2006-05-31", "completed"),
        _r("nhai-n-02001-14001-gj", "Bharuch - Surat from km. 198.00 to km. 263.00 (Package BOT -II)", "48",
           ["Gujarat"], 65.4, "BOT Toll", "bot_toll", CIVIL, 5.63, "2011-03-14", "completed"),
        # NH-47 in Madhya Pradesh: both Pkg-I from km 0, each with its own chainage; they share Harda only
        _r("nhai-n-04024-01002-mp", "Indore - Harda (Pkg-I) [Indore to Raghav Garh from km. 0.25 to km. 26.903]", "47",
           ["Madhya Pradesh"], 26.653, "EPC", "epc", CIVIL, 1011.29, "2022-03-30", "under_construction"),
        _r("nhai-n-04024-02002-mp", "4L of Harda - Betul (Pkg-I) from Km.0 to Km.30.20 [Harda - Temagaon]", "47",
           ["Madhya Pradesh"], 30.0, "HAM", "ham", CIVIL, 774.16, "2020-07-31", "completed"),
    ]
    assert _groups(rows) == []


def test_a_short_structure_does_not_join_the_long_stretch_around_it():
    rows = [_r("a", "4L of Alpha - Beta section from km 0.000 to km 120.000 of NH-99", "99", ["Bihar"], 120, "EPC",
               "epc", CIVIL, 1500, "2015-01-01", "completed"),
            _r("b", "Construction of ROB at Alpha - Beta section from km 50.000 to km 51.000 of NH-99", "99", ["Bihar"],
               1, "EPC", "epc", CIVIL, 60, "2024-01-01", "under_construction")]
    assert _groups(rows) == []
    # a repair of that kilometre is covered by the 4-laning and joins it
    rows.append(_r("c", "Repair of Alpha - Beta section from km 50.000 to km 51.000 of NH-99", "99", ["Bihar"], 1,
                   "Item Rate", "item_rate", MAINT, 0.5, "2024-01-01", "under_construction"))
    (g,) = _groups(rows)
    assert g["lead"] == "a" and g["members"] == ["a", "c"]


def test_a_corridor_does_not_chain_into_one_group():
    """Overlapping windows A 0-100, B 10-110, C 20-120 ... each the same stretch as its neighbours: every group is
    complete-linkage (each two construction members are the same stretch both ways), so A and E never meet."""
    rows = [_r(f"p{i}", f"4L of Alpha - Beta section from km {10 * i}.000 to km {10 * i + 100}.000 of NH-99", "99",
               ["Bihar"], 100, "EPC", "epc", CIVIL, 1500, f"201{i}-01-01", "completed") for i in range(6)]
    groups = _groups(rows)
    assert groups
    for g in groups:
        for a in g["members"]:
            for b in g["members"]:
                if a < b:
                    fa, fb, _how = sg.pair_shares([r for r in rows if r["public_id"] in (a, b)], current=CURRENT,
                                                  cells={})[(a, b)]
                    assert sg.same_stretch(fa, fb)
    assert all(not {"p0", "p5"} <= set(g["members"]) for g in groups)


def test_maintenance_alone_groups_only_with_maintenance_of_the_same_stretch():
    rows = [_r("m1", "Operation & Maintenance of Alpha - Beta section from km 0.000 to km 60.000 of NH-99", "99",
               ["Bihar"], 60, "OMT", "omt", MAINT, 30, "2018-01-01", "completed"),
            _r("m2", "Routine Maintenance and Incident Management of Alpha - Beta section from km 0.000 to km 60.000 of "
               "NH-99", "99", ["Bihar"], 60, "Item Rate", "item_rate", MAINT, 20, "2023-01-01", "under_construction")]
    (g,) = _groups(rows)
    assert g["lead"] == "m2"  # no construction record: the active one leads
    assert set(g["classes"].values()) == {"maintenance"}


# ---------------------------------------------------------------------------------------------------- geometry
def _line(lon0, lat0, km, dlat=0.0):
    """A west-east line of `km` kilometres starting at (lon0, lat0 + dlat)."""
    n = max(2, int(km * 2) + 1)
    step = km / 111.32 / math.cos(math.radians(lat0)) / (n - 1)
    return {"type": "LineString", "coordinates": [[lon0 + i * step, lat0 + dlat] for i in range(n)]}


def test_geometry_overlap_groups_across_agencies_and_respects_nh_numbers():
    base = _r("nhai-1", "2L PS of Bedma - Dahikhonga (Package - 3) Km 180.000 to Km 241.00 of Old NH-43", "30",
              ["Chhattisgarh"], 60, "EPC", "epc", CIVIL, 279, "2015-01-14", "completed", geometry=_line(81.0, 20.0, 60))
    twin = _r("morth-1", "Bedma to Dahikonda (km 180.0 to km 241.0 NH-43)", "30", ["Chhattisgarh"], 60, None,
              "unknown", None, None, None, "not_published", agency="MoRTH",
              geometry=_line(81.0, 20.0, 60, dlat=0.0005))  # ~55 m off: digitised apart
    elsewhere = _r("nhai-2", "4L of Other - Place from km 0 to km 60 of NH-30", "30", ["Chhattisgarh"], 60, "EPC",
                   "epc", CIVIL, 900, "2020-01-01", "completed", geometry=_line(81.0, 20.05, 60))  # ~5.5 km north
    other_nh = _r("nhai-3", "6L of Handia to Varanasi Section from Km 712.900 to Km 785.544", "19", ["Chhattisgarh"],
                  60, "EPC", "epc", CIVIL, 900, "2016-01-01", "completed", geometry=_line(81.0, 20.0, 60))
    rows = [base, twin, elsewhere, other_nh]
    groups = sg.build_groups(rows, current=CURRENT)
    (g,) = groups
    assert set(g["members"]) == {"nhai-1", "morth-1"} and g["lead"] == "nhai-1"  # dated, main works mode
    assert g["how"]["morth-1"] == "geometry"


def test_line_cells_length():
    cells, km = sg.line_cells(_line(77.0, 28.0, 10))
    assert abs(km - 10) < 0.1 and 90 <= len(cells) <= 160


# ---------------------------------------------------------------------------------------------------- work class
@pytest.mark.parametrize("name, fields, expected", [
    # construction
    ("4L of Ahmedabad-Godhra from km. 04.200 to km. 122.420 of NH-59",
     {"mode_key": "bot_toll", "project_type": CIVIL}, "construction"),
    ("Rehabilitation and upgradation of Mehkar-Ajispur section of NH-548C to 2L-PS", {}, "construction"),
    ("Construction of ROB in replacement of existing L Xing No.A-54/E-2 at Km. 198.050 at Ferozepur.", {},
     "construction"),
    ("Balance work of 4L of Muzaffarnagar - Haridwar [Package -III]", {"mode_key": "item_rate"}, "construction"),
    ("Strengthening and widening to 2 lane with paved shoulders from km 10 to km 40 of NH-99", {}, "construction"),
    ("Four laning of Rohtak to Hisar section of NH-10 (from km 87+000 to km 170+000) including routine maintenance",
     {}, "construction"),
    ("Balance work at risk and cost of the defaulting contractor of 2L PS of X - Y", {}, "construction"),
    ("Development, Maintenance, Management and Operation of Greenfield High-Speed Corridor from Mawlyngkhung", {},
     "construction"),
    ("Construction of 2 flyovers of 4- lanes at Chhatauni Chowk on NH-28 from km 440.00 to km 520.00(Under TOT)",
     {"mode_key": "epc", "mode_raw": "EPC"}, "construction"),
    # maintenance
    ("Annual Maintenance and Incident Management of Ahmedabad - Godhra Section from Km. 4.200 to Km.122.420", {},
     "maintenance"),
    ("Repair work at risk and cost on Ahmedabad – Godhra section of NH-47", {}, "maintenance"),
    ("O&M of 4L PS of Harike-Bypass from existing Km. 158.350 to Km. 166.925 of NH- 54", {"mode_key": "epc"},
     "maintenance"),
    ("Strengthening and Major Maintenance of “4L PS Divided Carriageway Road from Km. 205.00 to Km. 278.685”", {},
     "maintenance"),
    ("Strengthening of 2/4L of Kerala Border - Kollegal Section of Km 136.600 to Km 268.475 of Old NH-212", {},
     "maintenance"),
    ("Design & Construction using Thin White Topping (TWT) including routine maintenance & balance works", {},
     "maintenance"),
    ("IRQP from Km.0.00 to 46.00 of NH-330A", {}, "maintenance"),
    ("PBMC works of Four lane of Harike-Faridkot-Kotkapura-Bathinda section of NH-15", {}, "maintenance"),
    # safety
    ("Rectification of black spots TN-080 from Km 137/4 to Km 141/0 on NH 208", {}, "safety"),
    ("Widening of 6m culvert at Km 225.315(Jogni Mor) to remove black spot on CMM road on NH-21", {}, "safety"),
    ("Providing and erecting W Metal Beam Crash Barrier from km. 8 to 12 on NH 87E", {}, "safety"),
    ("Adoption of Safety measures on four lane Ahmedabad - Vadodara Expressway NE-1", {}, "safety"),
    # other
    ("Consultancy services for feasibility study and preparation of DPR for 2-lanning with paved shoulders", {},
     "other"),
    ("DPR: Joshimath-Malari", {}, "other"),
    ("Operations of Way Side Amenities at Km. 23.00 (RHS) of Ahmedabad - Vadodra Expressway", {"mode_key": "omt",
                                                                                           "mode_raw": "OMT"}, "other"),
    ("Construction of Toll Plaza at km 45 of NH-99", {}, "other"),
    ("The highway starting from its junction with NH-15 near Dibrugarh in the State of Assam", {}, "other"),
])
def test_work_class_from_the_name(name, fields, expected):
    assert sg.work_class({"name": name, **fields}) == expected


@pytest.mark.parametrize("fields, expected, rule", [
    # the mode: an OMT / TOT contract operates and maintains, whatever the stretch's name says
    ({"name": "4L Tambaram to Tindivanam section of NH-32 (Old NH-45) from km 28.000 to km 121.000",
      "mode_raw": "OMT", "mode_key": "omt", "project_type": MAINT}, "maintenance", "mode"),
    ({"name": "Bamanbore - Garamore from 182.6 km. to 254.54 km. under TOT Bundle - 1", "mode_raw": "TOT",
      "mode_key": "tot", "project_type": MAINT}, "maintenance", "mode"),
    # NHAI maintenance type: cost per km decides
    ({"name": "Rehabilitation and Up-Gradation of 4L Zirakpur to Patiala Section from Km 0.000 to Km 50.000",
      "mode_raw": "Item Rate", "mode_key": "item_rate", "project_type": MAINT, "cost_cr": 16.2, "length_km": 50},
     "maintenance", "cost_per_km"),
    ({"name": "Jhansi - Lalitpur section 1/2 from km. 0.00 to km. 49.70 (Package - NS1/BOT/UP-2)",
      "mode_raw": "BOT Annuity", "mode_key": "bot_annuity", "project_type": MAINT, "cost_cr": 1120.78,
      "length_km": 49.7}, "construction", "nhai_type"),
    ({"name": "NH Connectivity to ICTT Vallarpadam", "mode_raw": "Item Rate", "mode_key": "item_rate",
      "project_type": MAINT, "length_km": 17.12}, "maintenance", "nhai_type"),
    ({"name": "Km 367.000 (Adloor Yellareddy) to Km 447.000 and Improvement, Operation & Maintenance of Km 447.000 "
              "to Km 464.000", "mode_raw": "BOT Annuity", "mode_key": "bot_annuity", "project_type": CIVIL,
      "cost_cr": 1952.39, "length_km": 103.0}, "construction", "cost_per_km"),
    # NHAI civil works type without a work word
    ({"name": "Dhule-Pimpalgaon Baswant", "mode_raw": "BOT Toll", "mode_key": "bot_toll", "project_type": CIVIL},
     "construction", "nhai_type"),
    # MoRTH / NHIDCL: the full description, then a lane configuration
    ({"name": "Sironcha -Mahadevpur", "description": "Rehabilitation and Up-gradation of Sironcha-Mahadevpur section "
      "to two lanes with paved shoulder", "agency": "MoRTH"}, "construction", "name"),
    ({"name": "Tuivai - Singgnat", "lanes_raw": "2L PS", "agency": "NHIDCL"}, "construction", "lanes"),
    ({"name": "NH 134", "agency": "NHIDCL"}, "other", "default"),
])
def test_work_class_rules(fields, expected, rule):
    assert sg.classify(fields) == (expected, rule)


def test_work_classes_are_the_four():
    assert sg.WORK_CLASSES == ("construction", "maintenance", "safety", "other")


# ---------------------------------------------------------------------------------------------------- lead order
def test_lead_order_active_then_main_then_latest():
    def rec(pid, status, loa, mode="epc", name="4L of Alpha - Beta"):
        return {"public_id": pid, "name": name, "status": status, "loa_date": loa, "mode_key": mode}
    built = rec("a", "completed", "2010-01-01")
    being_built = rec("b", "under_construction", "2005-01-01")
    not_started = rec("c", "awarded_not_started", "2024-01-01")
    open_ = rec("d", "open_to_traffic", "2023-01-01")
    term = rec("e", "terminated", "2025-01-01")
    order = sorted([built, term, open_, not_started, being_built], key=sg.lead_key)
    assert [r["public_id"] for r in order] == ["b", "c", "d", "a", "e"]
    latest = rec("f", "completed", "2020-01-01")
    small = rec("g", "completed", "2024-01-01", mode="item_rate", name="Construction of culvert at km 5")
    assert [r["public_id"] for r in sorted([built, latest, small], key=sg.lead_key)] == ["f", "a", "g"]
    repair = {"public_id": "h", "name": "Repair of Alpha - Beta", "status": "under_construction"}
    assert sorted([repair, built], key=sg.lead_key)[0] is built  # maintenance leads only without construction


def test_year_of():
    assert sg.year_of({"loa_date": "2021-04-26", "scheduled_completion_date": "2022-02-07"}) == 2021
    assert sg.year_of({"scheduled_completion_date": "2022-02-07"}) == 2022
    assert sg.year_of({}) is None


# ---------------------------------------------------------------------------------------------------- export shape
def test_export_fields_on_rows_and_cards():
    rows = [{**r, "id": "nhai:" + r["public_id"]} for r in AHMEDABAD_GODHRA]
    cards = {r["id"]: {"status": {"key": r["status"]}} for r in rows}
    out = cx.stretch_fields(rows, cards)
    lead, rep = out["nhai:nhai-n-04006-03001-gj"], out["nhai:nhai-n-04006-03002-gj"]
    assert lead["wc"] == "construction" and lead["grp"] == "nhai-n-04006-03001-gj" and lead["lead"] is True
    assert rep["wc"] == "maintenance" and rep["grp"] == "nhai-n-04006-03001-gj" and rep["lead"] is False
    assert lead["stretch"]["lead"] is True
    others = {o["id"]: o for o in lead["stretch"]["others"]}
    assert set(others) == {"nhai-n-04006-03002-gj", "nhai-n-04006-03005-gj", "nhai-n-04006-03006-gj"}
    assert others["nhai-n-04006-03002-gj"] == {
        "id": "nhai-n-04006-03002-gj", "name": AHMEDABAD_GODHRA[1]["name"], "work_class": "maintenance",
        "status": "completed", "year": 2021, "agency": "NHAI"}
    assert rep["stretch"] == {"lead": False, "lead_id": "nhai-n-04006-03001-gj", "lead_name": AHMEDABAD_GODHRA[0]["name"],
                              "lead_work_class": "construction"}
    alone = out["nhai:nhai-n-04006-04001-gj"]
    assert alone == {"wc": "construction"}
    assert cx._stretch_min(rows[4], alone) == {"wc": "construction"}
    assert cx._stretch_min(rows[1], rep) == {"wc": "maintenance", "grp": "nhai-n-04006-03001-gj", "lead": False}


def test_stamp_work_class_for_rows_added_later():
    files = {"projects.min.json": {"rows": [{"id": "upeida-x", "agency": "UPEIDA"}, {"id": "n1", "wc": "maintenance"}]},
             "projects/upeida-x.json": {"id": "upeida-x"},
             "projects/corridor-c.json": {"packages": [{"id": "n1"}, {"id": "upeida-x"}]}}
    assert cx.stamp_work_class(files) == 1
    assert files["projects.min.json"]["rows"][0]["wc"] == "construction"
    assert files["projects/upeida-x.json"]["work_class"] == "construction"
    assert [p["work_class"] for p in files["projects/corridor-c.json"]["packages"]] == ["maintenance", "construction"]
