"""Package lists read from NHAI's and NHIDCL's status lists (list_rosters.py, contract 2.25): only the rows' own words,
nothing listed that its record contradicts, and a package without a record is counted nowhere."""

import copy
import sqlite3

import pytest

from infra_tracker import list_rosters as L
from infra_tracker import package_roster as R

PAGE = "corridor-alpha-delta"
UI, BFA = "under_implementation", "balance_for_award"
COLS = ("url", "list_kind", "status_as_on", "project", "length_km", "loa_date", "contractor", "states", "km_from", "km_to",
        "quote", "entity_id", "entity_kind", "link_status", "unlinked_reason")


def row(project, entity=None, *, kind=UI, on="2026-11-01", km=None, extra="", **kw):
    r = {"url": f"https://example.gov.in/{kind}-{on}.pdf", "list_kind": kind, "status_as_on": on, "project": project,
         "length_km": None, "loa_date": None, "contractor": None, "states": '["Gujarat"]', "km_from": km and km[0],
         "km_to": km and km[1], "quote": f"7\n{project}\n{extra}", "entity_id": entity,
         "entity_kind": "project" if entity else None, "link_status": "accepted" if entity else "unlinked",
         "unlinked_reason": None, **kw}
    return tuple(r[c] for c in COLS)


def db(*rows):
    conn = sqlite3.connect(":memory:")
    conn.execute(f"create table award_rows ({', '.join(COLS)})")
    conn.executemany(f"insert into award_rows values ({','.join('?' * len(COLS))})", rows)
    return conn


def rec(i, name, km=None):
    return {"id": i, "name": name, "role": "works", "section": None, "km_from": km and km[0], "km_to": km and km[1],
            "length_km": km and km[1] - km[0], "status": "under_construction"}


def files(*recs, **kw):
    card = {"id": PAGE, "name": "Alpha–Delta", "aliases": ["Alpha-Delta"], "states": ["Gujarat"], "parent": None, "children": [],
            "packages": list(recs), "rollup": {"n": len(recs)}, **kw}
    return {f"projects/{PAGE}.json": card, **{f"projects/{r['id']}.json": {"id": r["id"]} for r in recs}}


def attach(fs, *rows, cfg=None):
    stats = L.attach(fs, db(*rows), cfg or {"source": [], "road": []})
    return fs[f"projects/{PAGE}.json"].get("package_roster"), stats


PKG1 = rec("p1", "4L of Alpha - Bravo (Pkg-I) from km 0.000 to km 20.000", (0.0, 20.0))


def test_a_linked_row_is_listed_by_its_name_of_the_work():
    name = "4L of Alpha - Bravo (Pkg-I) from km 0.000 to km 20.000"
    b, stats = attach(files(PKG1), row(name, "p1", km=(0.0, 20.0), extra="48 20.000 05-03-2024 Acme Infra Ltd. Gujarat",
                                       length_km=20.0, loa_date="2024-03-05", contractor="Acme Infra Ltd."))
    e = b["packages"][0]
    assert (e["state"], e["record"], e["km"], e["length_km"]) == ("record", "p1", [[0.0, 20.0]], 20.0)
    assert (e["awarded"], e["contractor"]) == (None, None)  # they are on the record's own page
    s = e["sources"][0]
    assert (s["publisher"], s["title"], s["date"], s["quote"]) == (
        "NHAI", "Under implementation, status as on 01-Nov-2026", "2026-11-01", name)
    assert (b["listed"], b["with_record"], b["no_total"], stats["no_list"]) == (1, 1, True, [])


def test_a_fact_the_row_does_not_print_is_left_out():
    project = "4L of Alpha-Delta Corridor (Pkg-II) from km 20.000 to km 40.000"
    kw = {"km": (20.0, 40.0), "length_km": 20.5, "loa_date": "2024-03-05", "contractor": "Acme Infra Ltd."}
    b, _ = attach(files(PKG1), row(project, **kw))
    e = b["packages"][0]
    assert (e["length_km"], e["awarded"], e["contractor"], e["km"]) == (None, None, None, [[20.0, 40.0]])
    b, _ = attach(files(PKG1), row(project, extra="48 20.5 05-03-2024 Acme Infra Ltd. Gujarat", **kw))
    e = b["packages"][0]
    assert (e["length_km"], e["awarded"], e["contractor"]) == (20.5, "2024-03-05", "Acme Infra Ltd.")


def test_a_linked_row_its_record_contradicts_is_set_aside():
    b, stats = attach(files(PKG1), row("4L of Alpha - Bravo (Pkg-I) from km 60.000 to km 80.000", "p1", km=(60.0, 80.0)))
    assert b is None and stats["no_list"] == [PAGE]
    assert stats["set_aside"] == [f"{PAGE}: 4L of Alpha - Bravo (Pkg-I) from km 60.000 to km 80.000"]
    b, _ = attach(files(PKG1), row("4L of Alpha - Bravo (Pkg-II) from km 0.000 to km 20.000", "p1", km=(0.0, 20.0)))
    assert b is None


def test_the_newest_list_that_carries_a_record_is_the_one_cited():
    name = "4L of Alpha - Bravo (Pkg-I) from km 0.000 to km 20.000"
    b, _ = attach(files(PKG1), row(name, "p1", kind=BFA, on="2025-02-03", km=(0.0, 20.0)), row(name, "p1", km=(0.0, 20.0)))
    assert [s["date"] for e in b["packages"] for s in e["sources"]] == ["2026-11-01"]
    b, _ = attach(files(PKG1), row(name, "p1", kind=BFA, on="2025-02-03", km=(0.0, 20.0)), row("Another work", kind=BFA))
    assert [s["date"] for e in b["packages"] for s in e["sources"]] == ["2025-02-03"]


def test_a_numbered_row_that_names_the_corridor_is_listed_without_a_record():
    fs = files(PKG1)
    before = copy.deepcopy(fs)
    b, stats = attach(fs, row("4L of Alpha-Delta Corridor (Package-III) from km 40.000 to km 60.000", kind=BFA, km=(40.0, 60.0),
                              extra="Beta Consultants Pvt. Ltd.", contractor="Beta Consultants Pvt. Ltd."))
    e = b["packages"][0]
    assert (e["state"], e["record"], e["why"], e["listed"], e["listed_on"]) == (
        "listed", None, "none_found", "balance_for_award", "2026-11-01")
    assert e["contractor"] is None  # that column of the list is the consultant of the project report
    assert stats["without_record"] == [f"{PAGE}: {e['label']}"]
    fs[f"projects/{PAGE}.json"].pop("package_roster")
    assert fs == before


@pytest.mark.parametrize("kind,listed", [(UI, "under_implementation"), ("awarded_not_started", "awarded_not_started")])
def test_what_a_list_says_of_a_package_without_a_record(kind, listed):
    b, _ = attach(files(PKG1), row("Alpha-Delta Corridor (Package-III)", kind=kind))
    assert b["packages"][0]["listed"] == listed


@pytest.mark.parametrize("project,kw", [
    ("4L of Alpha-Delta Corridor from km 40.000 to km 60.000", {}),                          # no package number
    ("4L of Alpha-Delta Corridor (Package-III)", {"states": '["Bihar"]'}),                   # another state
    ("4L of Echo-Foxtrot (Package-III)", {}),                                                # another road
    ("Echo-Foxtrot (Package-III) from its junction with Alpha-Delta Corridor", {}),          # only meets it
    ("Construction of foot over bridge on Alpha-Delta Corridor (Package-III)", {}),          # a job on it
    ("Consultancy services for DPR of Alpha-Delta Corridor (Package-III)", {}),
    ("Routine maintenance of Alpha-Delta Corridor (Package-III)", {}),
    ("6L of Alpha-Delta Corridor (Package-III)", {"on": "2026-06-01"}),                      # gone from the newest list
])
def test_what_is_not_a_package_of_the_corridor(project, kw):
    b, _ = attach(files(PKG1), row("Some other work", on="2026-11-01"), row(project, **kw))
    assert b is None


def test_a_row_that_names_the_stretch_of_a_record_is_the_corridors():
    b, _ = attach(files(PKG1), row("4L of Alpha-Bravo section (Pkg-4)", kind=BFA))
    assert b["packages"][0]["why"] == "none_found"
    generic = rec("p1", "6L Access Controlled Greenfield Highway from Alpha to Bravo")
    b, _ = attach(files(generic), row("Access Controlled Greenfield Highway in the State (Pkg-4)", kind=BFA))
    assert b is None


def test_a_row_is_matched_by_rule_and_one_to_one():
    b, _ = attach(files(PKG1), row("Alpha-Delta Corridor Pkg-I (Alpha - Bravo) from km 0.000 to km 20.000", km=(0.0, 20.0)))
    assert [(e["record"], e["state"]) for e in b["packages"]] == [("p1", "record")]
    b, _ = attach(files(PKG1), row("4L of Alpha - Bravo (Pkg-I) from km 0.000 to km 20.000", "p1", km=(0.0, 20.0)),
                  row("Alpha-Delta Corridor Pkg-I (Alpha - Bravo) from km 0.000 to km 20.000", kind=BFA, km=(0.0, 20.0)))
    assert b["listed"] == 1  # the same package on two lists
    b, _ = attach(files(PKG1), row("Alpha-Delta Corridor Pkg-II from km 5.000 to km 9.000", km=(5.0, 9.0)))
    assert b["packages"][0]["why"] == "overlaps"
    b, _ = attach(files(PKG1), row("Alpha-Delta Corridor Pkg-II", unlinked_reason="ambiguous: p1 (0.85), p2 (0.80)"))
    assert b["packages"][0]["why"] == "ambiguous"


def test_a_reviewed_row_joins_its_corridor():
    cfg = {"source": [], "road": [], "corridor": [{"page": PAGE, "rows": ["Charlie to Delta (Package 4"]}]}
    b, stats = attach(files(PKG1), row("Charlie to Delta (Package 4 of the same road)", "p1", kind=BFA), cfg=cfg)
    assert b["packages"][0]["record"] is None and stats["set_aside"] == []


def test_rows_that_name_a_person_are_not_quoted():
    b, _ = attach(files(PKG1), row("Alpha-Delta Corridor Pkg-II", contractor="Ramesh Kumar Sharma", extra="Ramesh Kumar Sharma"))
    assert b is None


def test_totals_come_from_the_config_and_hand_rosters_are_left_alone():
    src = {"id": "ls", "kind": "parliament", "publisher": "Lok Sabha", "url": "https://example.gov.in/q.pdf", "date": "2025-01-01"}
    cfg = {"source": [src], "road": [], "corridor": [{"page": PAGE, "totals": [
        {"count": 4, "scope": "whole", "source": "ls", "quote": "Alpha-Delta has been taken up in four packages"}]}]}
    name = "4L of Alpha - Bravo (Pkg-I) from km 0.000 to km 20.000"
    b, _ = attach(files(PKG1), row(name, "p1", km=(0.0, 20.0)), cfg=cfg)
    assert b["totals"][0]["count"] == 4 and b["no_total"] is False
    b, stats = attach(files(PKG1, package_roster={"listed": 9}), row(name, "p1", km=(0.0, 20.0)))
    assert b == {"listed": 9} and stats["by_hand"] == 1
    hand = {"source": [], "road": [{"page": "corridor-parent"}]}
    b, _ = attach(files(PKG1, parent={"id": "corridor-parent"}), row(name, "p1", km=(0.0, 20.0)), cfg=hand)
    assert b is None


def test_a_database_without_the_lists_gives_none():
    fs = files(PKG1)
    assert L.attach(fs, sqlite3.connect(":memory:"), {"source": [], "road": []})["no_list"] == [PAGE]


def test_a_long_row_is_cut_at_a_word():
    assert L._short("x" * 10) == "x" * 10
    cut = L._short("word " * 60)
    assert len(cut) <= L.MAX_LABEL + 2 and cut.endswith("word …")


@pytest.mark.parametrize("bad", [{"page": PAGE}, {"rows": ["a row long enough to be one"]}, {"page": PAGE, "rows": ["short"]},
                                 {"page": PAGE, "packages": [], "rows": ["a row long enough to be one"]},
                                 {"page": PAGE, "totals": [{"count": 3, "scope": "whole", "source": "ls", "quote": "in four packages"}]}])
def test_the_config_of_a_corridor_is_checked(bad):
    src = {"id": "ls", "kind": "parliament", "publisher": "Lok Sabha", "url": "https://example.gov.in/q.pdf", "date": "2025-01-01"}
    assert R.validate({"source": [src], "road": [], "corridor": [bad]}, [])


def test_reviewed_rows_of_the_published_config_are_one_corridors_each():
    rows = [R._norm(t) for x in R.load()["corridor"] for t in x.get("rows") or []]
    assert len(rows) == len(set(rows))
