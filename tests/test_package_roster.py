"""Package rosters (package_roster.py, contract 2.23): every fact stands in a quoted source, conservative matching, and
a package without a record is counted nowhere."""

import copy

import pytest

from infra_tracker import package_roster as R

PAGE = "corridor-x"
SOURCES = [
    {"id": "list", "kind": "nhai_list", "publisher": "NHAI", "url": "https://example.gov.in/a.pdf", "date": "2026-11-01"},
    {"id": "bfa", "kind": "nhai_list", "publisher": "NHAI", "url": "https://example.gov.in/b.pdf", "date": "2026-11-01",
     "list": "balance_for_award"},
    {"id": "old", "kind": "agency", "publisher": "Agency", "url": "https://example.gov.in/c.pdf", "date": "2021-07-31",
     "list": "progress_report"},
    {"id": "paper", "kind": "news", "publisher": "A paper", "url": "https://example.com/n", "date": "2024-01-02"},
]


def pkg(label, km=None, **kw):
    q = f"{label} from km {km[0]:.3f} to km {km[1]:.3f}" if km else f"{label} of the road"
    return {"label": label, **({"km": km} if km else {}), "source": "list", "quote": q, **kw}


def cfg(*packages, **road):
    return {"source": SOURCES, "road": [{"id": "x", "page": PAGE, "no_total": "none found", "packages": list(packages), **road}]}


def row(i, name, km=None, **kw):
    return {"id": i, "name": name, "role": "works", "section": None, "km_from": km[0] if km else None,
            "km_to": km[1] if km else None, "length_km": (km[1] - km[0]) if km else None, "status": "completed",
            "late": None, "cost_cr": 10.0, **kw}


def card(*rows, **kw):
    return {"id": PAGE, "packages": list(rows), "children": [], "length_km": 60.0,
            "rollup": {"n": len(rows), "completed": len(rows)}, **kw}


def match(c, crd, known=None):
    ids = known or {x["id"] for x in R.records_of(crd)}
    return R.match(c["road"][0], crd, ids, {})


# ---- validation

def test_the_published_rosters_are_valid():
    c = R.load()
    assert R.validate(c) == []
    assert {r["page"] for r in c["road"]} == {
        "corridor-delhi-mumbai-expressway", "corridor-delhi-amritsar-katra-expressway",
        "corridor-surat-nashik-ahmednagar-solapur-economic-corridor",
        "corridor-solapur-kurnool-chennai-economic-corridor", "msrdc-samruddhi-mahamarg", "upeida-ganga-expressway",
        "upeida-purvanchal-expressway"}


@pytest.mark.parametrize("key", ["source", "quote"])
def test_an_entry_without_a_source_or_a_quote_fails(key):
    p = pkg("Pkg-I", [0, 20])
    assert R.validate(cfg(p), []) == []
    for bad in ({k: v for k, v in p.items() if k != key}, {**p, key: " "}):
        assert any(f"missing {key}" in e for e in R.validate(cfg(bad), []))
    assert any("unknown source" in e for e in R.validate(cfg({**p, "source": "nope"}), []))


@pytest.mark.parametrize("key", ["kind", "publisher", "url"])
def test_a_source_needs_its_facts(key):
    c = cfg(pkg("Pkg-I", [0, 20]))
    c["source"] = [{k: v for k, v in s.items() if k != key or s["id"] != "list"} for s in SOURCES]
    assert any(f"missing {key}" in e for e in R.validate(c, []))


@pytest.mark.parametrize("extra", [
    {"label": "Pkg-II"}, {"km": [0, 21]}, {"length_km": 19.5}, {"contractor": "Some Builders Ltd."}, {"value_cr": 100.5},
    {"awarded": "2021-03-05"}, {"from": "Alpha", "to": "Beta"}])
def test_a_fact_no_quote_has_fails(extra):
    assert any("not in a quote" in e for e in R.validate(cfg({**pkg("Pkg-I", [0, 20]), **extra}), []))


def test_facts_may_stand_in_another_quoted_source():
    p = pkg("Pkg-I", [0, 20], length_km=20.1, contractor="Some Builders Ltd.", awarded="2021-03-05", value_cr=1234.5,
            also=[{"source": "old", "quote": "20.1 05-03-2021 1,234.50 M/s Some Builders Ltd."}])
    assert R.validate(cfg(p), []) == []
    p["also"][0]["quote"] = ""
    assert any("also: missing quote" in e for e in R.validate(cfg(p), []))


def test_totals_need_a_source_a_quote_and_the_number():
    good = {"count": 10, "scope": "whole", "source": "list", "quote": "taken up in ten packages"}
    assert R.validate(cfg(pkg("Pkg-I"), totals=[good], no_total=""), []) == []
    for bad in ({**good, "count": 11}, {**good, "quote": ""}, {**good, "source": "nope"}):
        assert R.validate(cfg(pkg("Pkg-I"), totals=[bad], no_total=""), [])
    assert R.validate(cfg(pkg("Pkg-I"), no_total=""), [])  # no stated total and no reason


def test_duplicates_private_individuals_and_unknown_keys_fail():
    assert any("listed twice" in e for e in R.validate(cfg(pkg("Pkg-I", [0, 20]), pkg("Pkg-I", [0, 20])), []))
    p = pkg("Pkg-I", contractor="Ramesh Kumar")
    p["quote"] += " Ramesh Kumar"
    assert any("private individual" in e for e in R.validate(cfg(p), []))
    assert any("unknown key" in e for e in R.validate(cfg({**pkg("Pkg-I"), "status": "completed"}), []))


def undated(source_id):
    c = cfg(pkg("Pkg-I", [0, 20]))
    c["source"] = [{k: v for k, v in s.items() if k != "date" or s["id"] != source_id} for s in SOURCES]
    return c


def test_a_source_without_a_stated_date_has_none_but_a_status_list_needs_one():
    f = files()
    assert R.validate(undated("list"), []) == []
    R.attach(f, undated("list"), [])
    assert f[f"projects/{PAGE}.json"]["package_roster"]["packages"][0]["sources"][0]["date"] is None
    assert any("missing date" in e for e in R.validate(undated("bfa"), []))


def test_numbers_and_dates_are_read_as_written():
    assert {225.77, 260.86} <= R._numbers("Km 225+770 to km 260+860")
    assert -0.27 in R._numbers("Km (–)0+270")
    assert R._dates("05-03-2021 and 12/05/2021, 16.12.2021, 31-Jul-20") == {"2021-03-05", "2021-05-12", "2021-12-16", "2020-07-31"}
    assert [R._number(x) for x in ("Phase-II Pkg-XIV", "Package VII B", "Package – X", "Group-III", "Pkg 02", "Spur-I")] == [
        "14", "7B", "10", "3", "2", None]


# ---- matching

def test_number_and_stretch_match():
    c = cfg(pkg("Pkg-I", [0, 20]), pkg("Pkg-II", [20, 60]))
    crd = card(row("a", "Road (Pkg 01)", [0.0, 20.1]), row("b", "Road (Pkg 02)", [20.1, 60.0]))
    assert match(c, crd) == [("a", None), ("b", None)]


def test_a_number_that_repeats_needs_its_stretch():
    # two states number their packages from 1
    c = cfg(pkg("Pkg-I", [0, 20]), pkg("Pkg-I", [100, 130], source="list"))
    crd = card(row("a", "Road A (Pkg I)", [0.0, 20.0]), row("b", "Road B (Pkg I)", [100.0, 130.0]))
    assert match(c, crd) == [("a", None), ("b", None)]


def test_same_number_another_stretch_is_not_a_match():
    c = cfg(pkg("Pkg-XIII", [397.7, 423.5], length_km=38.8))
    assert match(c, card(row("a", "Road (Pkg-XIII) spur", None, length_km=12.35))) == [(None, "differs")]
    assert match(c, card(row("a", "Road (Pkg-XII)", [397.7, 423.5]))) == [(None, "none_found")]


def test_two_candidates_stay_unmatched():
    c = cfg(pkg("Pkg-I", [0, 20]))
    crd = card(row("a", "Road (Pkg I)", [0.0, 20.0]), row("b", "Road (Pkg-I) balance work", [0.0, 20.0]))
    assert match(c, crd) == [(None, "ambiguous")]


def test_one_record_is_never_two_packages():
    c = cfg(pkg("Pkg-I", [0, 20]), pkg("Pkg-1 (balance)", [0, 20]))
    assert match(c, card(row("a", "Road (Pkg I)", [0.0, 20.0]))) == [(None, "ambiguous"), (None, "ambiguous")]


def test_without_a_number_both_ends_must_agree():
    c = cfg(pkg("Spur", [24, 41]), pkg("Link", [41, 71]))
    crd = card(row("a", "Road spur", [24.0, 41.3]), row("b", "Road link", [41.0, 75.0]))
    assert match(c, crd) == [("a", None), (None, "none_found")]


def test_maintenance_contracts_are_no_packages():
    assert match(cfg(pkg("Pkg-I", [0, 20])), card(row("a", "Repair of Pkg I", [0.0, 20.0], role="om"))) == [(None, "none_found")]


def test_a_section_narrows_the_candidates():
    c = cfg(pkg("Pkg-I", [0, 20], section="s2"), sections={"s1": "corridor-x--1", "s2": "corridor-x--2"})
    crd = card(row("a", "Road (Pkg I)", [0.0, 20.0], section="corridor-x--1"),
               row("b", "Road (Pkg I)", [0.0, 20.0], section="corridor-x--2"))
    assert match(c, crd) == [("b", None)]


def test_expressway_packages_match_by_number_unless_contradicted():
    c = cfg(pkg("Group-I", None, length_km=129.7), pkg("Group-II", [137.6, 289.3]))
    sx = {"packages": [{"id": "g1", "name": "Way – Group 1", "length_km": None, "package_name": None},
                       {"id": "g2", "name": "Way – Group 2", "length_km": 40.0, "package_name": "A – B, km 1–41"}]}
    assert match(c, {"id": PAGE, "sx": sx}) == [("g1", None), (None, "differs")]


def test_a_reviewed_record_must_exist():
    c = cfg(pkg("Link", record="r1", record_why="filed elsewhere"))
    assert match(c, card(), known={"r1"}) == [("r1", None)]
    assert match(c, card(), known={"r2"}) == [(None, "record_missing")]


# ---- export: shown, never counted

def files():
    parent = card(row("a", "Road (Pkg I)", [0.0, 20.0], section="corridor-x--1"),
                  children=[{"id": "corridor-x--1"}], milestones={"steps": []})
    sec = {"id": "corridor-x--1", "packages": [row("a", "Road (Pkg I)", [0.0, 20.0])], "rollup": {"n": 1}}
    return {f"projects/{PAGE}.json": parent, "projects/corridor-x--1.json": sec, "projects/a.json": {"id": "a"},
            "corridors.min.json": {"rows": [{"id": PAGE, "n": 1, "late": 0}]}, "index.json": {"totals": {"projects": 1}}}


def test_attach_adds_the_block_and_changes_nothing_else():
    c = cfg(pkg("Pkg-I", [0, 20]), pkg("Pkg-II", [20, 60], source="bfa"), pkg("Pkg-III", [60, 80]),
            pkg("Pkg-IV", [80, 90], also=[{"source": "old", "quote": "Pkg-IV 99.5%"}]), sections={"s1": "corridor-x--1"})
    before, after = files(), files()
    stats = R.attach(after, c, [])
    assert stats["x"] == {"listed": 4, "with_record": 1, "without_record": 3, "not_in_roster": []}
    blocks = {k: v.pop("package_roster") for k, v in after.items() if isinstance(v, dict) and "package_roster" in v}
    assert after == before  # rollups, lengths, min rows, totals, package rows: untouched
    b = blocks[f"projects/{PAGE}.json"]
    assert [(e["state"], e["record"], e["why"], e["listed"]) for e in b["packages"]] == [
        ("record", "a", None, None), ("listed", None, "none_found", "balance_for_award"),
        ("none", None, "none_found", None), ("none", None, "none_found", "progress_report")]
    assert b["no_total"] and not b["totals_differ"]
    # the section's card lists its own package only
    assert [e["label"] for e in blocks["projects/corridor-x--1.json"]["packages"]] == ["Pkg-I"]


def test_a_package_without_a_record_carries_no_status():
    f = files()
    R.attach(f, cfg(pkg("Pkg-II", [20, 60], awarded=None)), [])
    e = f[f"projects/{PAGE}.json"]["package_roster"]["packages"][0]
    assert e["state"] == "none" and not {"status", "late", "late_by_days", "progress_pct"} & set(e)


def test_disagreeing_totals_are_shown_as_such():
    f = files()
    ts = [{"count": n, "scope": "whole", "source": "list", "quote": f"divided into {n} packages"} for n in (53, 48)]
    R.attach(f, cfg(pkg("Pkg-I", [0, 20]), totals=ts, no_total=""), [])
    b = f[f"projects/{PAGE}.json"]["package_roster"]
    assert b["totals_differ"] and [t["count"] for t in b["totals"]] == [53, 48] and not b["no_total"]


def test_a_section_total_is_a_part_of_the_road_and_the_whole_of_the_section():
    f = files()
    ts = [{"count": 3, "scope": "s1", "source": "list", "quote": "in 3 no. of packages"}]
    R.attach(f, cfg(pkg("Pkg-I", [0, 20]), totals=ts, sections={"s1": "corridor-x--1"}), [])
    assert [t["scope"] for t in f[f"projects/{PAGE}.json"]["package_roster"]["totals"]] == ["part"]
    assert [t["scope"] for t in f["projects/corridor-x--1.json"]["package_roster"]["totals"]] == ["whole"]
    assert f[f"projects/{PAGE}.json"]["package_roster"]["no_total"]


def test_a_news_source_is_marked():
    f = files()
    R.attach(f, cfg(pkg("Pkg-I", [0, 20], source="paper")), [])
    assert f[f"projects/{PAGE}.json"]["package_roster"]["packages"][0]["sources"][0]["news"] is True


def test_a_correction_entry_gives_its_own_facts_and_sources():
    corr = {"id": "c1", "entity": "way-package-1", "contractor": "Some Builders Ltd.",
            "package": {"no": "1", "stretch": "A – B (C district), km 0–31", "length_km": 31, "quote": "a 31-km stretch",
                        "source_url": "https://builder.example/p", "publisher": "Builder"},
            "sources": [{"url": "https://themetrorailguy.com/x", "publisher": "TMRG", "quote": "From Km. 0.000 to Km. 31.000"}]}
    c = cfg({"label": "Package 1", "correction": "c1"})
    c["specialist_hosts"] = ["themetrorailguy.com"]
    assert R.validate(c, [corr]) == []
    assert any("no package in corrections.toml" in e for e in R.validate(c, []))
    f = {f"projects/{PAGE}.json": {"id": PAGE, "sx": {"packages": []}}, "projects/way-package-1.json": {"id": "way-package-1"}}
    R.attach(f, c, [copy.deepcopy(corr)])
    e = f[f"projects/{PAGE}.json"]["package_roster"]["packages"][0]
    assert (e["place"], e["km"], e["state"], e["record"]) == ("A – B (C district)", [[0.0, 31.0]], "record", "way-package-1")
    assert [(s["publisher"], s["news"]) for s in e["sources"]] == [("Builder", False), ("TMRG", True)]
