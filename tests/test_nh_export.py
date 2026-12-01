"""nh/index.json (contract 2.20): MoRTH's NH lists, one row per number, and the live tenders that name each NH."""

import json
from datetime import date

from infra_tracker import nh_export as X

LIST = {
    "source": {"title": "Details of National Highways (NHs) as on 31.03.2019", "publisher": "MoRTH",
               "url": "https://example.gov.in/2019.pdf", "as_of": "2019-03-31", "retrieved": "2026-11-25", "sha256": "a"},
    "supplement": {"title": "Annual Report 2024-25, Appendix-2", "publisher": "MoRTH",
                   "url": "https://example.gov.in/ar.pdf", "as_of": "2024-12-31", "retrieved": "2026-11-25", "sha256": "b"},
    "nh": [
        {"number": "3", "route": "The highway connecting Atari ... Leh in the State of Jammu and Kashmir.", "km": 883.18,
         "states": [{"state": "Punjab", "km": 170.62}, {"state": "Himachal Pradesh", "km": 542.56},
                    {"state": "Jammu and Kashmir", "km": 170.0}]},
        {"number": "48", "route": "Delhi ... Chennai", "km": 2807.0,
         "states": [{"state": "Gujarat", "km": 500.0}, {"state": "Maharashtra", "km": 300.0}]},
        {"number": "348BB", "route": "An old spur", "km": 12.5, "states": [{"state": "Maharashtra", "km": 12.5}]},
        {"number": "19", "route": "Delhi ... Kolkata", "km": 1400.0, "states": [{"state": "Uttar Pradesh", "km": 1400.0}],
         "states_without_length": ["Delhi"]},
    ],
    "supplement_state": [
        {"state": "Punjab", "km": 1.0, "nh": ["3"]},
        {"state": "Himachal Pradesh", "km": 1.0, "nh": ["3"]},
        {"state": "Ladakh", "km": 1.0, "nh": ["3"]},
        {"state": "Gujarat", "km": 1.0, "nh": ["48", "NE4"]},
        {"state": "Maharashtra", "km": 1.0, "nh": ["48", "NE4"]},
        {"state": "Arunachal Pradesh", "km": 1.0, "nh": ["913"]},
        {"state": "Assam", "km": 1.0, "nh": ["8"]},
        {"state": "Uttar Pradesh", "km": 1.0, "nh": ["19"]},
        {"state": "Delhi", "km": 1.0, "nh": ["19"]},
    ],
}


def tender(id, title, state, status="live", sector="road"):
    return {"id": id, "title": title, "state": state, "status": status, "sector": sector, "published": "2026-11-20"}


def test_rows_keep_each_list_as_it_is():
    o = X.official(LIST)
    assert list(o) == ["3", "8", "19", "48", "348BB", "913", "NE4"]  # numbered first, by number; NE last
    nh3 = o["3"]
    # states from the newer list (Ladakh apart), lengths as the 2019 list prints them (Jammu and Kashmir then)
    assert nh3["states"] == ["Punjab", "Himachal Pradesh", "Ladakh"] and nh3["states_source"] == X.NEW
    assert nh3["lengths"][-1] == {"state": "Jammu and Kashmir", "km": 170.0}
    assert nh3["km"] == 883.18 and nh3["km_source"] == X.OLD and nh3["route_source"] == X.OLD
    assert nh3["lists"] == [X.NEW, X.OLD]
    # declared after 2019: states only, no route, no length
    assert o["913"] == {"nh": "913", "lists": [X.NEW], "route": None, "route_source": None, "km": None,
                        "km_source": None, "lengths": [], "states": ["Arunachal Pradesh"], "states_source": X.NEW}
    # in the 2019 list only: its own states
    assert o["348BB"]["lists"] == [X.OLD] and o["348BB"]["states"] == ["Maharashtra"] and o["348BB"]["states_source"] == X.OLD
    # a state the 2019 list names without a length stays, with km null
    assert {"state": "Delhi", "km": None} in o["19"]["lengths"]


def test_tenders_that_name_an_nh():
    rows = [
        tender("a", "Construction of 2-lane with paved shoulders of NH-913 from km 10 to km 40", "Arunachal Pradesh"),
        tender("b", "Strengthening of NH 48 (Old NH-8) near Vadodara", "Gujarat"),
        tender("c", "Repair of NH-8 in Gujarat", "Gujarat"),  # old number: NH 8 is not a Gujarat road in the lists
        tender("d", "Bypass from the junction with NH-48 to Halol", "Gujarat"),  # a road it only meets
        tender("e", "Flyover on NH-913", "Arunachal Pradesh", status="closed"),
        tender("f", "Bus stand near NH 913", "Arunachal Pradesh", sector="other_transport"),
        tender("g", "Repairs on NH-913", None),  # state not known
        tender("h", "Upgradation of Atari - Amritsar section of NH-3", "Punjab"),
        tender("i", "O&M of NE-4 package 2", "Maharashtra"),
        tender("j", "Widening of NH-3 in Haryana", "Haryana"),  # not a state of NH 3
    ]
    hits = X.match_tenders(rows, X.official(LIST))
    assert hits == {"913": ["a"], "48": ["b"], "3": ["h"], "NE4": ["i"]}


def test_named_in():
    assert X.named_in("Widening of NH-27 (New NH-30) and NH 44") == {"30", "44"}
    assert X.named_in("One time imp. work for NH327AD from old Jn. of NH 327A to Ch. 1.260") == {"327AD"}
    assert X.named_in("Six-laning of NH-152D starting from NH-152 to Narnaul") == {"152D"}
    assert X.named_in("National Highway No. 7 bridge") == {"7"}
    assert X.named_in(None) == set()


def test_build_write_check(tmp_path):
    rows = [tender("cppp-2026-nhai-1-1", "Repair of NH-913 culverts", "Arunachal Pradesh")]
    files = X.build(LIST, rows, date(2026, 11, 30), "2026-11-30T01:00:00+00:00")
    ix = files[X.INDEX]
    assert set(ix["sources"]) == {X.OLD, X.NEW} and ix["sources"][X.OLD]["as_of"] == "2019-03-31"
    assert ix["totals"]["nhs"] == 7 and ix["totals"]["with_tenders"] == 1 and ix["totals"]["tenders"] == 1
    assert next(r for r in ix["rows"] if r["nh"] == "913")["tenders"] == ["cppp-2026-nhai-1-1"]
    assert all(set(X.ROW_KEYS) == set(r) for r in ix["rows"])
    # the tender ids must be live rows of tenders/
    (tmp_path / "tenders").mkdir()
    (tmp_path / "tenders" / "arunachal-pradesh.json").write_text(json.dumps({"rows": rows}))
    X.write(files, tmp_path)
    assert X.check(tmp_path) == []
    (tmp_path / "tenders" / "arunachal-pradesh.json").write_text(json.dumps({"rows": [{**rows[0], "id": "other"}]}))
    assert any("not live" in e for e in X.check(tmp_path))


def test_no_list_no_file():
    assert X.build({}, [], date(2026, 11, 30)) == {}


def test_the_repo_list_loads():
    o = X.official(X.load_list())
    assert len(o) > 600 and o["48"]["route"] and o["48"]["km"] > 2000 and "Gujarat" in o["48"]["states"]
